"""telltale wiring for bedhost: one Telltale instance plus the dead-end helpers.

telltale itself is vendored under bedhost/vendor/telltale (never edit it there;
update it with telltale's scripts/vendor.sh). It is off, and everything here is a
no-op, unless TELLTALE_DB_URL is set.

BEDbase has no sign-in, so intake is open: anyone may send a note or a browser
error report, within telltale's daily budgets. TELLTALE_OPEN_INTAKE=false closes it.
"""

import contextvars
import os

from ._version import __version__ as bedhost_version
from .vendor.telltale import ClientInfo, Config, Telltale
from .vendor.telltale.classify import mcp_client

# User-Agent prefixes of the lab's own BEDbase clients: bbclient (in geniml) and
# bedbaser (R). telltale has no built-in list, so they are named here;
# TELLTALE_OWN_CLIENTS replaces this list.
OWN_CLIENTS = ("bbclient/", "geniml/", "bedbaser/")
# The BEDbase web pages, so their requests are filed as the web app;
# TELLTALE_ALLOWED_ORIGINS replaces this list.
ALLOWED_ORIGINS = ("https://bedbase.org", "https://dev.bedbase.org")


def _config() -> Config:
    cfg = Config.from_env(app="bedbase", api_prefix="/v1")
    if not os.environ.get("TELLTALE_OWN_CLIENTS"):
        cfg.own_clients = OWN_CLIENTS
    if not os.environ.get("TELLTALE_ALLOWED_ORIGINS"):
        cfg.allowed_origins = ALLOWED_ORIGINS
    if not os.environ.get("TELLTALE_OPEN_INTAKE"):
        cfg.open_intake = True
    if not cfg.release:
        cfg.release = bedhost_version
    cfg.extra_detail_keys += ("top_score", "genome", "search_kind")
    return cfg


tt = Telltale(_config())


def enabled() -> bool:
    """Whether telltale is on: TELLTALE_DB_URL is set and its database works."""
    return tt.cfg.enabled


# Below this top score a semantic search counts as a weak match. It is a guess:
# local seeded data has no embeddings, so it could not be calibrated here.
SEARCH_WEAK_SCORE = float(os.environ.get("BEDHOST_SEARCH_WEAK_SCORE", "0.3"))


# Set by the MCP server for the duration of one tool call, so dead ends raised
# inside a tool are filed under that tool and the MCP client, not under the HTTP POST.
_mcp_call: contextvars.ContextVar = contextvars.ContextVar(
    "bedhost_tt_mcp", default=None
)


def begin_mcp_call(tool: str, client_info: dict | None) -> None:
    _mcp_call.set((tool, client_info))


def _dead_end(code: str, detail=None, entity=None) -> None:
    call = _mcp_call.get()
    if call is None:
        tt.dead_end(code, detail=detail, entity=entity)
        return
    tool, info = call
    client = mcp_client(info) or ClientInfo("agent", "unknown")
    detail = dict(detail or {}, tool=tool)
    tt.event(
        "dead_end",
        code,
        surface="mcp",
        method="TOOL",
        route=f"mcp:{tool}",
        client=client,
        detail=detail,
        entity=entity,
    )


def report_search(kind: str, query: str, results, genome: str | None = None) -> None:
    """Record a dead end when a search found nothing or only weak matches.

    kind: "semantic", "exact_id" or "accession" (the bedhost.core.SearchKind value).
    The query text is never recorded, only its length.
    """
    try:
        results = list(results or [])
        kind = getattr(kind, "value", kind)
        detail = {
            "query_len": len(query or ""),
            "result_count": len(results),
            "search_kind": str(kind),
        }
        if genome:
            detail["genome"] = genome[:32]
        if not results:
            _dead_end("search_empty", detail=detail)
            return
        if kind == "semantic":
            scores = [r.score for r in results if getattr(r, "score", None) is not None]
            if scores and max(scores) < SEARCH_WEAK_SCORE:
                detail["top_score"] = round(max(scores), 2)
                _dead_end("search_weak", detail=detail)
    except Exception:
        pass


def search_unavailable(reason: str) -> None:
    try:
        _dead_end("search_unavailable", detail={"search_kind": reason})
    except Exception:
        pass


def database_refusal(exc: Exception) -> None:
    """An MCP tool the database could not serve. The exception's class is the cause.

    A refused REST request answers 503, so telltale records it by itself; an MCP
    error is an HTTP 200.
    """
    try:
        cause = getattr(exc, "orig", None) or exc
        _dead_end("database_refusal", detail={"exception_type": type(cause).__name__})
    except Exception:
        pass


def not_found(kind: str, entity_id: str) -> None:
    """kind: "bed" or "bedset". Ids are public, so the id is recorded."""
    try:
        _dead_end(f"{kind}_not_found", entity=(kind, entity_id))
    except Exception:
        pass


def genome_unsupported(genome: str | None) -> None:
    try:
        _dead_end(
            "genome_unsupported",
            detail={"genome": (genome or "")[:32]},
            entity=("genome", (genome or "")[:64]),
        )
    except Exception:
        pass


def region_timeout(bed_id: str) -> None:
    try:
        _dead_end("region_timeout", entity=("bed", bed_id))
    except Exception:
        pass


def record_mcp(
    tool: str, ok: bool, code: str | None, ms: int, client_info: dict | None
) -> None:
    """Count one MCP tool call (a failed call becomes a dead end or server error)."""
    try:
        tt.mcp(tool, ok, code, ms, client_info)
    except Exception:
        pass


def handle_feedback(args: dict, client_info: dict | None) -> dict:
    from .vendor.telltale.mcp import handle_send_feedback

    return handle_send_feedback(tt, args, client_info)
