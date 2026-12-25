"""
The bedhost MCP server: builds the MCPServer, its instructions, the single-agent
backend injection, the TTL cache, and every tool.

Tools call the same ``BedBaseAgent`` methods the REST routers call, and logic
both sides need (BED text search, region queries, export URLs) lives in
bedhost.core, so MCP and REST cannot drift. This module must not import the web
stack (fastapi/starlette/bedhost.routers/bedhost.main); it imports only bbconf,
bedhost.core, the pure bedhost.const, the MCP SDK, and the stdlib.
tests/mcp/test_layering.py enforces it.
"""

import contextvars
import difflib
import functools
import inspect
import os
import re
import subprocess
import threading
import time
from typing import Literal

# The MCP SDK ships only in the `mcp` extra; make its absence a clear message.
try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
    from mcp.types import CallToolResult, TextContent, ToolAnnotations
except ImportError as e:  # pragma: no cover - exercised via the missing-extra test
    raise ImportError(
        "The 'mcp' extra is not installed. Install bedhost with the 'mcp' extra "
        "(pip install 'bedhost[mcp]') to use the MCP server."
    ) from e

from bbconf.exceptions import (
    AnalysisFileNotFoundError,
    BedBaseConfError,
    BEDFileNotFoundError,
    BedSetNotFoundError,
    EmbeddingServerError,
    QdrantInstanceNotInitializedError,
    SnapshotNotFoundError,
    TokenizeFileNotExistError,
)
from bbconf.models.base_models import BedSnapshotResult, StatsReturn
from bbconf.models.bedset_models import BedSetMetadata
from pydantic import ValidationError
from qdrant_client.http.exceptions import ResponseHandlingException
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from bedhost import _LOGGER
from bedhost._version import __version__ as bedhost_version
from bedhost.const import (
    BIGBED_TIMEOUT_SECONDS,
    BULK_MESSAGE,
    BULK_NOTICE_ROWS,
    RETRY_AFTER_SECONDS,
)
from bedhost.core import (
    BaseListResponse,
    DatabaseBusy,
    MLUnavailable,
    RegionOutputTooLarge,
    SearchKind,
    build_exports_url,
    heavy_slot,
    query_was_cancelled,
    run_bigbed_to_bed,
)
from bedhost.core import search_bed as core_search_bed

from .errors import error_code, tool_error
from .paging import (
    LIST_PAGE_CAP,
    LIST_PAGE_DEFAULT,
    SEARCH_PAGE_CAP,
    SEARCH_PAGE_DEFAULT,
    clamp,
    decode,
    encode,
    filters_hash,
)
from .schemas import (
    MEMBERS_SHOWN,
    BedFull,
    BedHit,
    BedSetRow,
    BedSetSummary,
    BedSummary,
    Pagination,
    ToolPage,
    approx_tokens,
    compact_json,
    http_url,
)

# --------------------------------------------------------------------------- #
# Backend: exactly ONE bbconf BedBaseAgent per process (see package docstring). #
# --------------------------------------------------------------------------- #
_backend = None
# stdio mode runs sync tools in worker threads and handles requests at the same
# time, so two first calls could otherwise each build an agent.
_backend_lock = threading.Lock()


def set_backend(agent) -> None:
    """Inject the agent the process already has (HTTP mode: app.state.bbagent).

    Idempotent; call once at startup, before any tool can run, so backend() never
    lazily builds a second agent.
    """
    global _backend
    _backend = agent


def _init_ml_from_env() -> bool:
    return os.environ.get("BEDHOST_INIT_ML", "true").lower() not in ("0", "false", "no")


def backend():
    """Return the single BedBaseAgent for this process.

    Builds one lazily ONLY in stdio mode, where this process has no FastAPI app and
    nothing has injected an agent. In HTTP mode set_backend() has already run, so
    this returns that instance and never builds a second connection.
    """
    global _backend
    if _backend is not None:
        return _backend
    with _backend_lock:
        if _backend is None:
            from bbconf.bbagent import BedBaseAgent

            cfg = os.environ.get("BEDBASE_CONFIG")
            if not cfg:
                raise tool_error(
                    "unavailable",
                    "This server has no BEDbase database configured.",
                    "Set BEDBASE_CONFIG to a bedbase config file and restart the "
                    "server.",
                )
            _backend = BedBaseAgent(cfg, init_ml=_init_ml_from_env())
    return _backend


# --------------------------------------------------------------------------- #
# Cache for the slow whole-catalog tools (list_bed/list_genomes/list_assays/     #
# get_platform_stats). Process-local, TTL-based, lock-guarded (HTTP mode runs    #
# sync tools in a threadpool). BEDHOST_MCP_CACHE_TTL seconds; 0 disables.        #
# --------------------------------------------------------------------------- #
_CACHE_TTL = int(os.environ.get("BEDHOST_MCP_CACHE_TTL", "3600"))
_cache_lock = threading.Lock()
if _CACHE_TTL > 0:
    from cachetools import TTLCache

    _cache = TTLCache(maxsize=256, ttl=_CACHE_TTL)
else:
    _cache = None


def _cached(key, producer):
    """
    Memoize ``producer()`` under ``key`` with the module TTL cache.

    The DB call runs outside the lock; a concurrent miss may compute twice, which
    is fine for idempotent reads.
    """
    if _cache is None:
        return producer()
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    value = producer()
    with _cache_lock:
        _cache[key] = value
    return value


# --------------------------------------------------------------------------- #
# Server + instructions: the usual call order, the id format, and paging.        #
# --------------------------------------------------------------------------- #
INSTRUCTIONS = """\
BEDbase is a catalog of genomic interval datasets (BED files) and curated
collections (BEDsets). Start with search_bed(query=...); then get_bed(id) for a
file's record and download links, or get_bed_neighbours(id) for similar files.
search_bedset(query=...) + get_bedset(id) cover collections. list_bed() browses
by genome; list_genomes()/list_assays() show valid filter values.
For hundreds of files, or a question about the whole catalog, do not page:
list_exports() links one file that lists every BED file and its metadata.
A BED id is a 32-character digest and a BEDset id is a short slug; pass ids as
returned (bedbase.org URLs also work). Each page opens with a summary; pass
pagination.next_page_token back as token for more. Every tool is read-only.
"""

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

# tool name -> its declared parameter names, for the unknown-argument guard.
_PARAMS: dict[str, tuple[str, ...]] = {}


def _drop_patterns(schema):
    """Remove every ``pattern`` from an output schema.

    bbconf validates bed_compliance with a Python-only regex (a possessive
    ``?+``). JavaScript clients such as Claude Code compile output schemas and
    reject the whole tool ("Invalid regular expression: nothing to repeat"),
    so get_bed failed on every call there. Output patterns only help a client
    check our own output, so dropping them loses nothing.
    """
    if isinstance(schema, dict):
        return {k: _drop_patterns(v) for k, v in schema.items() if k != "pattern"}
    if isinstance(schema, list):
        return [_drop_patterns(v) for v in schema]
    return schema


# Set by bedhost.main to the bedhost.tt module (telltale hooks). It stays None
# in stdio mode so this module keeps off the web stack (see the docstring above).
telemetry = None


def set_telemetry(module) -> None:
    """Wire in telltale. The send_feedback tool is offered only while notes are taken."""
    global telemetry
    telemetry = module
    takes_notes = module.enabled() and module.tt.cfg.open_intake
    if takes_notes and "send_feedback" not in _PARAMS:
        _PARAMS["send_feedback"] = tuple(inspect.signature(send_feedback).parameters)
        mcp.add_tool(
            send_feedback,
            name="send_feedback",
            description=(send_feedback.__doc__ or "").strip(),
            annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False),
        )


_client_var: contextvars.ContextVar = contextvars.ContextVar(
    "bedhost_mcp_client", default=None
)


def _client_info(context) -> dict | None:
    """The MCP client's name and version from the session handshake, if known."""
    try:
        params = context.request_context.session.client_params
        info = params.client_info
        return {"name": info.name, "version": info.version}
    except Exception:
        return None


# Tools that count over a whole table, unless the agent has the counts in memory. A
# page of list_bed itself is at most 100 rows, read by key.
HEAVY_TOOLS = {
    "search_bed": lambda agent: agent.genomes_are_cached(),
    "get_bed_neighbours": lambda agent: agent.genomes_are_cached(),
    "list_bed": lambda agent: agent.genomes_are_cached(),
    "list_genomes": lambda agent: agent.genomes_are_cached(),
    "list_assays": lambda agent: agent.assays_are_cached(),
}


class _StrictMCP(MCPServer):
    """Five changes to the SDK's tools.

    1. Drop regex patterns from output schemas (see _drop_patterns).
    2. Refuse arguments a tool doesn't declare (the SDK silently drops them;
       tests/mcp/test_mcp.py checks that it still does).
    3. Keep error text pure JSON. The SDK prefixes a tool's error with
       "Error executing tool <name>: ", reports a wrong argument type as free
       text, and a crash as bare "Error executing tool <name>"; all three come
       back as coded errors (a crash as "internal", with no detail).
    4. Write the text block as compact JSON without null fields. The SDK
       pretty-prints the full model, which costs a chatbot 30-50% more tokens
       for the same data. structuredContent is left as the SDK built it.
    5. Let tools that scan the database (HEAVY_TOOLS) share the REST API's limit
       on scans at the same time.
    """

    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            if tool.output_schema:
                tool.output_schema = _drop_patterns(tool.output_schema)
        return tools

    async def call_tool(self, name, arguments, context=None):
        """Run the tool and count the call in telltale (when it is wired in)."""
        start = time.perf_counter()
        code, ok = None, True
        _client_var.set(_client_info(context))
        if telemetry is not None:
            telemetry.begin_mcp_call(name, _client_var.get())
        try:
            result = await self._call_checked(name, arguments, context)
            if isinstance(result, CallToolResult) and result.is_error:
                ok, code = False, "tool_error"
            return result
        except ToolError as exc:
            ok, code = False, error_code(exc) or "tool_error"
            raise
        except Exception as exc:
            ok, code = False, f"exception:{type(exc).__name__}"
            raise
        finally:
            if telemetry is not None:
                telemetry.record_mcp(
                    name,
                    ok,
                    code,
                    int((time.perf_counter() - start) * 1000),
                    _client_info(context),
                )

    async def _run(self, name, arguments, context):
        """The SDK's call_tool, inside a heavy slot when the tool needs one."""
        is_cached = HEAVY_TOOLS.get(name)
        if is_cached is None or (_backend is not None and is_cached(_backend)):
            return await super().call_tool(name, arguments, context)
        try:
            async with heavy_slot():
                return await super().call_tool(name, arguments, context)
        except DatabaseBusy as exc:
            _LOGGER.warning(f"database_refusal code=busy TOOL {name}")
            if telemetry is not None:
                telemetry.database_refusal(exc)
            raise tool_error(
                "unavailable",
                "BEDbase is already running as many large queries as it can.",
                f"Call {name} again in {RETRY_AFTER_SECONDS} seconds, or use "
                "list_exports() for the whole list as one file.",
            ) from None

    async def _call_checked(self, name, arguments, context=None):
        params = _PARAMS.get(name)
        if params is not None and (unknown := sorted(set(arguments) - set(params))):
            hint = None
            for a in unknown:
                if close := difflib.get_close_matches(a, params, n=1):
                    hint = f"Did you mean '{close[0]}'?"
            _LOGGER.info(f"mcp tool={name} error=invalid_input unknown={unknown}")
            raise tool_error(
                "invalid_input",
                f"{name} has no argument {', '.join(map(repr, unknown))}.",
                hint,
                valid=list(params),
            )
        try:
            result = await self._run(name, arguments, context)
        except UnexpectedToolError as exc:
            # The SDK logs nothing for a crash it hands back to us, so log the
            # traceback here; the chatbot gets only the code.
            _LOGGER.error(f"mcp tool={name} crashed", exc_info=exc.__cause__)
            raise tool_error(
                "internal",
                f"{name} failed inside the server.",
                "Not a problem with the arguments; retrying will not help.",
            ) from None
        except ToolError as exc:
            cause = exc.__cause__
            if isinstance(cause, ToolError) and error_code(cause):
                raise cause from None
            if isinstance(cause, ValidationError):
                # Only argument validation reaches here as a ToolError; a
                # ValidationError inside a tool is an UnexpectedToolError.
                problems = "; ".join(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                    for e in cause.errors()
                )
                _LOGGER.info(f"mcp tool={name} error=invalid_input {problems}")
                raise tool_error(
                    "invalid_input", f"Bad arguments to {name}: {problems}."
                ) from None
            raise
        if isinstance(result, CallToolResult) and not result.is_error:
            data = result.structured_content
            if isinstance(data, dict) and set(data) == {"result"}:
                data = data["result"]  # the SDK wraps non-object returns
            if data is not None and not isinstance(data, str):
                result.content = [TextContent(type="text", text=compact_json(data))]
        return result


mcp = _StrictMCP("bedbase", version=bedhost_version, instructions=INSTRUCTIONS)


# --------------------------------------------------------------------------- #
# Registration decorator: record params, log each call, and turn expected       #
# failures into coded tool errors whose hint names the exact call that fixes    #
# the problem (e.g. search_bed for a bad id), never one that starts over.       #
# --------------------------------------------------------------------------- #
_NOT_FOUND_HINTS: tuple[tuple[type[Exception], str], ...] = (
    (
        BEDFileNotFoundError,
        'search_bed(query="...") or list_bed() return valid 32-character BED ids.',
    ),
    (BedSetNotFoundError, 'search_bedset(query="...") returns valid BEDset ids.'),
    (TokenizeFileNotExistError, None),
    (SnapshotNotFoundError, "list_exports() shows the available snapshots."),
    (AnalysisFileNotFoundError, None),
)
_NOT_FOUND = tuple(t for t, _ in _NOT_FOUND_HINTS)


def _log_args(bound: dict) -> str:
    """key=value for each argument given; text values cut to 100 characters."""
    return " ".join(
        f"{k}={v[:100]!r}" if isinstance(v, str) else f"{k}={v}"
        for k, v in bound.items()
        if v is not None
    )


def _tool(fn):
    """Register fn as a read-only tool, with per-call logging and coded errors."""
    sig = inspect.signature(fn)
    _PARAMS[fn.__name__] = tuple(sig.parameters)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        outcome = "error=unexpected"
        try:
            result = fn(*args, **kwargs)
            outcome = (
                f"rows={len(result.rows)}" if isinstance(result, ToolPage) else "ok"
            )
            return result
        except ToolError as e:
            outcome = f"error={error_code(e)}"
            raise
        except _NOT_FOUND as e:
            outcome = "error=not_found"
            if telemetry is not None and (kwargs.get("id") or args):
                kind = "bedset" if isinstance(e, BedSetNotFoundError) else "bed"
                telemetry.not_found(kind, str(kwargs.get("id") or args[0])[:100])
            hint = next((h for t, h in _NOT_FOUND_HINTS if isinstance(e, t)), None)
            raise tool_error("not_found", str(e), hint) from e
        except ValidationError:
            # A pydantic ValidationError is a ValueError, but here it means a
            # stored record didn't fit our models, not a bad argument. Let it
            # crash; call_tool reports it as "internal".
            outcome = "error=internal"
            raise
        except (
            EmbeddingServerError,
            QdrantInstanceNotInitializedError,
            ResponseHandlingException,
        ) as e:
            # An embedding server or the Qdrant vector index is down or refused
            # us: not the caller's fault. The detail goes to the log only, as in
            # the REST API.
            outcome = "error=unavailable"
            if telemetry is not None:
                telemetry.search_unavailable(
                    "embedding_server_down"
                    if isinstance(e, EmbeddingServerError)
                    else "vector_index_down"
                )
            _LOGGER.error(f"mcp tool={fn.__name__} search unavailable: {e}")
            raise tool_error(
                "unavailable",
                "Search is unavailable right now.",
                "Try again later, or call search_bed with a GEO/ENCODE accession "
                "or a 32-character BED id, which need neither text nor vector "
                "search.",
            ) from e
        except (OperationalError, PoolTimeoutError) as e:
            # Stopped by the database time limit, or no database to ask.
            stopped = query_was_cancelled(e)
            code = "timeout" if stopped else "unavailable"
            outcome = f"error={code}"
            if telemetry is not None:
                telemetry.database_refusal(e)
            _LOGGER.error(f"mcp tool={fn.__name__} database error: {e}")
            raise tool_error(
                code,
                "The query took too long and was stopped."
                if stopped
                else "The database is unavailable right now.",
                "Narrow the request, or use list_exports() for bulk data."
                if stopped
                else "Try again in a minute.",
            ) from e
        except (BedBaseConfError, ValueError) as e:
            outcome = "error=invalid_input"
            raise tool_error("invalid_input", str(e)) from e
        finally:
            ms = (time.perf_counter() - start) * 1000
            try:
                bound = sig.bind_partial(*args, **kwargs).arguments
            except TypeError:
                bound = kwargs
            _LOGGER.info(
                f"mcp tool={fn.__name__} {_log_args(bound)} {outcome} ms={ms:.0f}"
            )

    return mcp.tool(annotations=READ)(wrapper)


# --------------------------------------------------------------------------- #
# Small shared helpers                                                          #
# --------------------------------------------------------------------------- #
_BEDBASE_URL = re.compile(
    r"^https?://(?:www\.)?bedbase\.org/(bed|bedset)/([^/?#]+)/?(?:[?#].*)?$",
    re.IGNORECASE,
)


def _id_from(value: str, kind: Literal["bed", "bedset"]) -> str:
    """Accept a bare id or a bedbase.org page URL for it; return the bare id."""
    cleaned = (value or "").strip()
    if m := _BEDBASE_URL.match(cleaned):
        url_kind, cleaned = m.group(1).lower(), m.group(2)
        if url_kind != kind:
            right = "get_bed" if url_kind == "bed" else "get_bedset"
            raise tool_error(
                "invalid_input",
                f"That is a bedbase.org {url_kind} URL, not a {kind} URL.",
                f'{right}(id="{cleaned}")',
            )
    return cleaned


def _require_bed_id(value: str) -> str:
    """Return a bare BED id from an id or URL; reject an obviously wrong one early."""
    bed_id = _id_from(value, "bed")
    if len(bed_id) != 32:
        raise tool_error(
            "invalid_input",
            "A BED id is a 32-character digest, not a name.",
            'search_bed(query="...") or list_bed() return valid BED ids.',
        )
    return bed_id


def _page(
    rows,
    summary,
    page_size,
    clamped,
    offset,
    fh,
    total=None,
    hint=None,
    search_mode=None,
    fetched=None,
):
    """Build a ToolPage for offset-paged results.

    ``fetched`` is how many rows the backend returned before any were dropped
    (default len(rows)); a full backend page means there may be more, even when
    a row was dropped from this one.
    """
    full = (len(rows) if fetched is None else fetched) == page_size
    next_token = encode(offset + page_size, fh) if full else None
    return ToolPage(
        summary=summary,
        search_mode=search_mode,
        rows=rows,
        pagination=Pagination(
            page_size=page_size,
            next_page_token=next_token,
            total=total,
            limit_applied=page_size if clamped else None,
        ),
        hint=hint,
    )


def _span(offset: int, n: int) -> str:
    return f"rows {offset + 1}-{offset + n}" if n else "no rows"


def _hits(result) -> list[BedHit]:
    return [
        BedHit.from_metadata(r.metadata, score=r.score)
        for r in (result.results or [])
        if r.metadata is not None
    ]


def _next_get_bed(rows: list[BedHit]) -> str | None:
    if not rows:
        return None
    return (
        f'get_bed(id="{rows[0].id}") for a file\'s record and download links; '
        "get_bed_neighbours(id=...) for files like it."
    )


# =========================================================================== #
# Search and inspect                                                           #
# =========================================================================== #
@_tool
def search_bed(
    query: str,
    genome: str | None = None,
    assay: str | None = None,
    page_size: int = SEARCH_PAGE_DEFAULT,
    token: str | None = None,
) -> ToolPage[BedHit]:
    """
    Search BEDbase BED files by description (the main way to find files).

    Also takes a GEO/ENCODE accession ("GSM5258952", "ENCFF522FNJ") or a BED id,
    which need no ML. A page of 10 rows is about 1K tokens; summary says which
    search ran. Next: get_bed(id) on a hit for its record and download links, or
    get_bed_neighbours(id) for more like it.

    Args:
        query: Free text ("ATAC-seq peaks in liver"), a GEO/ENCODE accession, or a BED id.
        genome: Optional genome filter, e.g. "hg38". list_genomes() shows valid
            values. Ignored when query is a BED id.
        assay: Optional assay filter, e.g. "ATAC-seq". list_assays() shows valid
            values. Ignored when query is a BED id.
        page_size: Rows per page, default 10, at most 50.
        token: pagination.next_page_token from a previous call for the same query.
    """
    page_size, clamped = clamp(page_size, SEARCH_PAGE_DEFAULT, SEARCH_PAGE_CAP)
    fh = filters_hash("search_bed", query=query, genome=genome, assay=assay)
    offset, _ = decode(token, fh)
    try:
        outcome = core_search_bed(
            backend(), query, genome=genome, assay=assay, limit=page_size, offset=offset
        )
    except MLUnavailable:
        if telemetry is not None:
            telemetry.search_unavailable("ml_disabled")
        return _page(
            [],
            "Semantic search is off on this server (no ML models), so nothing "
            "was searched.",
            page_size,
            clamped,
            offset,
            fh,
            hint=(
                "Query by a GEO/ENCODE accession or a 32-character BED id (no ML "
                "needed), or browse with list_bed(genome=...)."
            ),
            search_mode=SearchKind.SEMANTIC,
        )

    rows = _hits(outcome.result)
    if telemetry is not None and offset == 0:
        telemetry.report_search(outcome.kind, query, outcome.result.results, genome)
    total = None
    where = "".join(f" {k}={v}" for k, v in (("genome", genome), ("assay", assay)) if v)
    hint = _next_get_bed(rows)
    if outcome.kind is SearchKind.EXACT_ID:
        similar = len(rows) - 1 if offset == 0 else len(rows)
        summary = (
            f"Exact id match, followed by {similar} similar files."
            if offset == 0
            else f"Files similar to {query}: {_span(offset - 1, len(rows))}."
        )
        if where:
            summary = summary[:-1] + " (filters ignored for an exact id)."
    elif outcome.kind is SearchKind.ACCESSION:
        total = outcome.result.count
        if total == 0 and outcome.filtered_out:
            summary = (
                f"Accession {query} matched {outcome.filtered_out} files, but none "
                f"with{where}."
            )
            hint = f'search_bed(query="{query}") without the genome/assay filter.'
        else:
            summary = (
                f"Accession {query}{where}: {_span(offset, len(rows))} of {total} "
                "matching files."
            )
    else:
        # bbconf's count for semantic search is the catalog size, not a hit
        # count (every file gets a score), so it is not reported as a total.
        summary = (
            f"Semantic search for '{query}'{where}: {_span(offset, len(rows))}, "
            "ranked by similarity."
            if rows
            else f"Semantic search for '{query}'{where}: no matches."
        )
    if not rows and offset == 0 and outcome.kind is not SearchKind.ACCESSION:
        hint = (
            "Try a tissue, assay, or cell-line term, drop the genome/assay filter, "
            "or query by a GEO/ENCODE accession."
        )
    if offset + len(rows) > BULK_NOTICE_ROWS:
        hint = BULK_MESSAGE
    return _page(
        rows,
        summary,
        page_size,
        clamped,
        offset,
        fh,
        total=total,
        hint=hint,
        search_mode=outcome.kind,
        fetched=len(outcome.result.results or []),
    )


@_tool
def get_bed(
    id: str, view: Literal["record", "full"] = "record"
) -> BedSummary | BedFull:
    """
    Get one BEDbase BED file. The default record (~0.2K tokens) has its
    annotation, region count, BEDsets, download URLs, and file sizes.
    view="full" (~1-5K tokens; see sizes.full_record) adds QC stats,
    genomic-context distributions, plot files, every access method, and
    reference-genome fit. Next: download from downloads.bed_file, or
    get_regions(id, chrom) to read intervals.

    Args:
        id: The 32-character BED id from search_bed or list_bed, or its
            https://bedbase.org/bed/<id> URL.
        view: "record" (default) or "full".
    """
    bed_id = _require_bed_id(id)
    agent = backend()
    full = agent.bed.get(bed_id, full=True)
    try:
        validation = agent.bed.get_reference_validation(bed_id)
    except BedBaseConfError:
        validation = None
    record = BedFull(**dict(full), reference_validation=validation)
    if view == "full":
        return record
    # The default record still reads the full one, so it can state its size.
    return BedSummary.from_full(full, full_tokens=approx_tokens(record))


@_tool
def get_bed_neighbours(
    id: str,
    page_size: int = SEARCH_PAGE_DEFAULT,
    token: str | None = None,
) -> ToolPage[BedHit]:
    """
    Get BEDbase BED files most similar to one file (nearest neighbours by
    region content). Same rows as search_bed, ~1K tokens per 10. Next:
    get_bed(id) on a row.

    Args:
        id: The 32-character BED id, or its https://bedbase.org/bed/<id> URL.
        page_size: Rows per page, default 10, at most 50.
        token: pagination.next_page_token from a previous call for the same id.
    """
    bed_id = _require_bed_id(id)
    page_size, clamped = clamp(page_size, SEARCH_PAGE_DEFAULT, SEARCH_PAGE_CAP)
    fh = filters_hash("get_bed_neighbours", id=bed_id)
    offset, _ = decode(token, fh)
    agent = backend()
    if getattr(agent.config, "qdrant_file_backend", None) is None:
        raise tool_error(
            "unavailable",
            "Similar-file search is off on this server (no ML models).",
            f'search_bed(query="{bed_id}") still returns the file itself.',
        )
    result = agent.bed.get_neighbours(bed_id, limit=page_size, offset=offset)
    rows = _hits(result)
    return _page(
        rows,
        f"Files most similar to {bed_id}: {_span(offset, len(rows))}."
        if rows
        else f"No more files similar to {bed_id}.",
        page_size,
        clamped,
        offset,
        fh,
        hint=_next_get_bed(rows),
        fetched=len(result.results or []),
    )


@_tool
def search_bedset(
    query: str | None = None,
    page_size: int = SEARCH_PAGE_DEFAULT,
    token: str | None = None,
) -> ToolPage[BedSetRow]:
    """
    Search BEDbase BEDsets (curated collections of BED files) by words in their
    name or description, or list them all when query is omitted. About 0.1K
    tokens per row. Next: get_bedset(id) for a collection's members.

    Args:
        query: Optional text to match in BEDset names/descriptions (substring match).
        page_size: Rows per page, default 10, at most 50.
        token: pagination.next_page_token from a previous call for the same query.
    """
    page_size, clamped = clamp(page_size, SEARCH_PAGE_DEFAULT, SEARCH_PAGE_CAP)
    fh = filters_hash("search_bedset", query=query)
    offset, _ = decode(token, fh)
    result = backend().bedset.get_ids_list(query=query, limit=page_size, offset=offset)
    rows = [BedSetRow.from_metadata(r) for r in result.results]
    what = f"BEDsets matching '{query}'" if query else "BEDsets"
    summary = (
        f"{what}: {_span(offset, len(rows))} of {result.count}."
        if rows
        else f"No {what}."
    )
    hint = (
        f'get_bedset(id="{rows[0].id}") for its members and statistics.'
        if rows
        else None
    )
    if not rows and offset == 0:
        hint = "Try a broader word, or omit query to list all BEDsets."
    return _page(
        rows, summary, page_size, clamped, offset, fh, total=result.count, hint=hint
    )


@_tool
def get_bedset(
    id: str, view: Literal["record", "full"] = "record"
) -> BedSetSummary | BedSetMetadata:
    """
    Get one BEDbase BEDset: description, aggregate statistics, and members.
    The default record (~0.3-0.6K tokens) names the first 20 members (id and
    name) and gives members_total. view="full" lists every member id, but no
    names; for large sets that is over 100K tokens (see
    full_record.approx_tokens first). Next: get_bed(id) on a member.

    Args:
        id: The BEDset id (a short slug) from search_bedset, or its
            https://bedbase.org/bedset/<id> URL.
        view: "record" (default) or "full".
    """
    bedset_id = _id_from(id, "bedset")
    agent = backend()
    full = agent.bedset.get(bedset_id, full=True)
    if view == "full":
        return full
    # One query for the shown members' names. get_batch skips ids it can't
    # find, so a stale member is still listed, just without a name.
    shown = (full.bed_ids or [])[:MEMBERS_SHOWN]
    found = agent.bed.get_batch(shown).results if shown else []
    return BedSetSummary.from_full(full, {r.id: r.name for r in found})


# =========================================================================== #
# Browse, filter values, and bulk exports. list_bed, list_genomes, list_assays, #
# and get_platform_stats are cached; see _cached.                              #
# =========================================================================== #
@_tool
def list_bed(
    genome: str | None = None,
    bed_compliance: str | None = None,
    page_size: int = LIST_PAGE_DEFAULT,
    token: str | None = None,
) -> ToolPage[BedHit]:
    """List BEDbase BED files without a search query, optionally filtered by
    genome or BED type, ordered by id. Same rows as search_bed, ~2K tokens per
    20. For finding files by topic use search_bed instead. Next: get_bed(id).

    Args:
        genome: Optional genome filter, e.g. "hg38". list_genomes() shows valid values.
        bed_compliance: Optional BED-type filter, e.g. "bed6+4".
        page_size: Rows per page, default 20, at most 100.
        token: pagination.next_page_token from a previous call for the same filters.
    """
    genome = genome.lower() if genome else None  # stored in lower case
    page_size, clamped = clamp(page_size, LIST_PAGE_DEFAULT, LIST_PAGE_CAP)
    fh = filters_hash(
        "list_bed", genome=genome, bed_compliance=bed_compliance, page_size=page_size
    )
    offset, after = decode(token, fh)
    if offset != 0:
        # list_bed only issues keyset tokens (offset 0). A token with an offset
        # was built by hand, and a large one would make Postgres scan and drop
        # that many rows.
        raise tool_error(
            "bad_token",
            "This token is not one this server issued.",
            "Call again with the same arguments and no token to get the first page.",
        )

    def produce():
        return backend().bed.get_ids_list(
            limit=page_size,
            offset=0,
            genome=genome,
            bed_compliance=bed_compliance,
            after=after,
        )

    result = _cached(("list_bed", genome, bed_compliance, page_size, after), produce)
    rows = [BedHit.from_metadata(r) for r in result.results]
    if telemetry is not None and genome and not rows and offset == 0 and after is None:
        if genome not in set(backend().get_reference_genomes().values()):
            telemetry.genome_unsupported(genome)
    # Keyset paging: the next page continues after the last id we returned.
    next_token = encode(0, fh, after=rows[-1].id) if len(rows) == page_size else None
    where = "".join(
        f" {k}={v}"
        for k, v in (("genome", genome), ("bed_compliance", bed_compliance))
        if v
    )
    of_total = f" of {result.count}" if result.count is not None else ""
    return ToolPage(
        summary=(
            f"BED files{where}, ordered by id: {len(rows)}{of_total}."
            if rows
            else f"No BED files{where}."
        ),
        rows=rows,
        pagination=Pagination(
            page_size=page_size,
            next_page_token=next_token,
            total=result.count,
            limit_applied=page_size if clamped else None,
        ),
        hint=_next_get_bed(rows) if after is None else BULK_MESSAGE,
    )


@_tool
def list_genomes() -> BaseListResponse:
    """List the genome assemblies in BEDbase (valid values for the genome=
    filter on search_bed and list_bed). Under 0.1K tokens."""
    genomes = _cached("list_genomes", backend().get_list_genomes)
    return BaseListResponse(
        count=len(genomes), limit=len(genomes), offset=0, results=genomes
    )


@_tool
def list_assays() -> BaseListResponse:
    """List the assay types in BEDbase (valid values for the assay= filter on
    search_bed). Under 0.2K tokens."""
    assays = _cached("list_assays", backend().get_list_assays)
    return BaseListResponse(
        count=len(assays), limit=len(assays), offset=0, results=assays
    )


@_tool
def get_platform_stats() -> StatsReturn:
    """Get BEDbase totals: number of BED files, BEDsets, and genomes. Under 0.1K
    tokens."""
    return _cached("get_platform_stats", backend().get_stats)


@_tool
def list_exports(
    page_size: int = LIST_PAGE_DEFAULT, token: str | None = None
) -> ToolPage[BedSnapshotResult]:
    """List BEDbase's ready-made download files, newest first. A new set comes
    out every month. The metadata file lists every BED file with its metadata.
    From 2027 on there is also metadata_tsv, the same as gzipped TSV, and both
    have a bed_url column: the address to download each BED file from. ~0.1K
    tokens per row; each row's file_path is an HTTPS download URL.

    Args:
        page_size: Rows per page, default 20, at most 100.
        token: pagination.next_page_token from a previous call.
    """
    page_size, clamped = clamp(page_size, LIST_PAGE_DEFAULT, LIST_PAGE_CAP)
    fh = filters_hash("list_exports", page_size=page_size)
    offset, _ = decode(token, fh)
    result = backend().snapshot.list(limit=page_size, offset=offset)
    rows = [
        row.model_copy(update={"file_path": build_exports_url(row.file_path)})
        for row in result.results
    ]
    total = getattr(result, "count", None)
    of_total = f" of {total}" if total is not None else ""
    return _page(
        rows,
        f"Export snapshots, newest first: {_span(offset, len(rows))}{of_total}."
        if rows
        else "No export snapshots.",
        page_size,
        clamped,
        offset,
        fh,
        total=total,
        hint=BULK_MESSAGE,
    )


# A chatbot reads region text in its context, so cap it near 20K tokens. The
# REST route allows far more (MAX_REGIONS_OUTPUT_BYTES) for programs.
MCP_REGIONS_MAX_BYTES = 80_000


@_tool
def get_regions(
    id: str,
    chrom: str,
    start: int | None = None,
    end: int | None = None,
) -> str:
    """
    Read the intervals of one BEDbase BED file on a chromosome, optionally
    within a range, as BED text (chrom, start, end per line). At most ~20K
    tokens (about 4,000 regions); a bigger answer is a too_large error, so pass
    start and end for dense files. For a whole chromosome or file, give the
    user get_bed's downloads.bed_file link instead. Needs the file's bigBed.

    Args:
        id: The 32-character BED id, or its https://bedbase.org/bed/<id> URL.
        chrom: Chromosome name, e.g. "chr1".
        start: Optional 0-based start of the range.
        end: Optional end of the range (must be > start).
    """
    bed_id = _require_bed_id(id)
    if (start is not None and start < 0) or (end is not None and end < 0):
        raise tool_error(
            "invalid_input", "start and end must be 0 or more (0-based coordinates)."
        )
    if start is not None and end is not None and end <= start:
        raise tool_error("invalid_input", "end must be greater than start.")

    files = backend().bed.get_files(bed_id)
    # Every failure below points at the whole file. Giving the link itself, not
    # the get_bed call that has it, matters: after too_large, Haiku named
    # "the link from get_bed" in 3 of 5 runs without ever fetching it.
    link = http_url(files.bed_file) if files.bed_file else None
    whole_file = (
        f"The whole file downloads from {link}"
        if link
        else f'get_bed(id="{bed_id}") has the download link for the whole file'
    )
    bigbed = files.bigbed_file
    if not bigbed:
        raise tool_error(
            "unavailable",
            "This BED file has no bigBed, so its regions can't be queried.",
            f"{whole_file}.",
        )
    path = build_exports_url(bigbed.path)

    cmd = ["bigBedToBed", f"-chrom={chrom}"]
    if start is not None:
        cmd.append(f"-start={start}")
    if end is not None:
        cmd.append(f"-end={end}")
    cmd.extend([path, "stdout"])

    try:
        return run_bigbed_to_bed(cmd, BIGBED_TIMEOUT_SECONDS, MCP_REGIONS_MAX_BYTES)
    except RegionOutputTooLarge:
        raise tool_error(
            "too_large",
            f"More than {MCP_REGIONS_MAX_BYTES // 1000} KB of regions in that range.",
            f"Too many to list in a chat: give the user the file. {whole_file}. "
            "To read part of it here, call again with a narrower start and end.",
        ) from None
    except FileNotFoundError:
        raise tool_error(
            "unavailable",
            "Region queries are off on this server (bigBedToBed is not installed).",
            f"{whole_file}.",
        ) from None
    except subprocess.TimeoutExpired:
        if telemetry is not None:
            telemetry.region_timeout(id)
        raise tool_error(
            "timeout",
            "The region query timed out.",
            "Call again with a narrower start and end.",
        ) from None
    except subprocess.CalledProcessError:
        raise tool_error(
            "unavailable",
            "Reading the bigBed file failed.",
            f"{whole_file}.",
        ) from None


# --------------------------------------------------------------------------- #
# send_feedback: the one tool that writes (telltale feedback note). Registered   #
# by set_telemetry, not with @_tool, so it is not marked read-only and is not   #
# offered while telltale is off.                                                #
# --------------------------------------------------------------------------- #
_FEEDBACK_CATEGORIES = Literal["bug", "idea", "question", "other"]


def send_feedback(
    text: str,
    category: _FEEDBACK_CATEGORIES | None = None,
    context: str | None = None,
) -> dict:
    """Tell the BEDbase maintainers about a problem, a missing feature, or a
    confusing result. Use it when a tool did not do what you needed. No secrets
    or personal data in the text.

    Args:
        text: What happened or what you need (at most 4000 characters).
        category: bug, idea, question or other.
        context: Which tool or query this is about.
    """
    if telemetry is None or not telemetry.enabled():
        raise tool_error("unavailable", "Feedback is not enabled on this server.")
    if not text.strip():
        raise tool_error("invalid_input", "text is required.")
    result = telemetry.handle_feedback(
        {"text": text, "category": category, "context": context}, _client_var.get()
    )
    if "error" in result:  # over the rate limit, or the note could not be stored
        raise tool_error("unavailable", result["error"])
    return result
