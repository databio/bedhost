"""
Logic shared by the REST routers and the MCP server.

Must not import fastapi, starlette, or any other bedhost module except const.
The MCP package imports this module, and the MCP package has to work without
the web stack installed (tests/mcp/test_layering.py checks both rules).
"""

import asyncio
import logging
import subprocess
import tempfile
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum

from bbconf.exceptions import BEDFileNotFoundError
from bbconf.helpers import parse_accession
from bbconf.models.base_models import Notice
from bbconf.models.bed_models import BedListSearchResult, QdrantSearchResult
from pydantic import BaseModel

from .const import (
    BULK_FILE_URL,
    BULK_MESSAGE,
    BULK_NOTICE_ROWS,
    EXPORTS_URL_BASE,
    HEAVY_SLOTS,
    HEAVY_WAIT_SECONDS,
    NO_MATCH_MESSAGE,
    PKG_NAME,
)

_LOGGER = logging.getLogger(PKG_NAME)


class BaseListResponse(BaseModel):
    count: int
    limit: int
    offset: int
    results: list


# --------------------------------------------------------------------------- #
# Pointing heavy callers to the ready-made file                                 #
# --------------------------------------------------------------------------- #
BULK_NOTICE = Notice(message=BULK_MESSAGE, url=BULK_FILE_URL)
NO_MATCH_NOTICE = Notice(message=NO_MATCH_MESSAGE, url=BULK_FILE_URL)


def page_notice(
    rows: int, offset: int, after: str | None = None, cut_off: bool = False
) -> Notice | None:
    """The notice for one page of BED files, or None for ordinary use.

    Args:
        rows: Rows on the page.
        offset: Rows skipped before the page.
        after: The id the page starts after, if the caller pages by id.
        cut_off: More files match than can be paged through.
    """
    if after is not None or cut_off or offset + rows > BULK_NOTICE_ROWS:
        return BULK_NOTICE
    if rows == 0 and offset == 0:
        return NO_MATCH_NOTICE
    return None


def refusal_body(detail: str | list) -> dict:
    """The JSON body of a refusal that should point to the ready-made file.

    Some clients show only `detail` on an error, so a text detail names the file
    too. FastAPI's own 422 detail is a list and stays as it is.
    """
    if isinstance(detail, str):
        detail = f"{detail} The whole list is a ready-made file: {BULK_FILE_URL}"
    return {"detail": detail, "notice": BULK_NOTICE.model_dump()}


# --------------------------------------------------------------------------- #
# Heavy database queries: a few at a time                                       #
# --------------------------------------------------------------------------- #
class DatabaseBusy(Exception):
    """Every heavy slot stayed taken for the whole wait."""


# (event loop, semaphore). A semaphore belongs to one loop; the server has one,
# the tests have many.
_heavy: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None


@asynccontextmanager
async def heavy_slot() -> AsyncIterator[bool]:
    """Hold one of ``const.HEAVY_SLOTS`` while a database scan runs.

    Waiting happens on the event loop, so it takes no worker thread and no
    database connection. Yields whether the caller had to wait.

    Raises:
        DatabaseBusy: No slot came free within ``const.HEAVY_WAIT_SECONDS``.
    """
    global _heavy
    loop = asyncio.get_running_loop()
    if _heavy is None or _heavy[0] is not loop:
        _heavy = (loop, asyncio.Semaphore(HEAVY_SLOTS))
    slots = _heavy[1]
    waited = slots.locked()
    try:
        await asyncio.wait_for(slots.acquire(), HEAVY_WAIT_SECONDS)
    except asyncio.TimeoutError:
        raise DatabaseBusy from None
    try:
        yield waited
    finally:
        slots.release()


def query_was_cancelled(exc: Exception) -> bool:
    """True if Postgres stopped the statement (time limit; SQLSTATE 57014)."""
    return getattr(getattr(exc, "orig", None), "sqlstate", None) == "57014"


# --------------------------------------------------------------------------- #
# Region queries (bigBedToBed)                                                  #
# --------------------------------------------------------------------------- #
class RegionOutputTooLarge(Exception):
    """bigBedToBed produced more output than the allowed ceiling."""


def run_bigbed_to_bed(cmd: list[str], timeout: int, max_bytes: int) -> str:
    """Run bigBedToBed, wait for it, return only the first 3 BED columns.

    Output is read line by line and trimmed as it arrives, so memory is bounded
    by ``max_bytes`` rather than by the size of the bigBed file.

    Args:
        cmd: Full argv for the ``bigBedToBed`` invocation (no shell).
        timeout: Wall-clock timeout in seconds.
        max_bytes: Ceiling on the trimmed output size.

    Returns:
        The first three tab-separated columns of each output line,
        newline-terminated. Empty string if there is no output.

    Raises:
        FileNotFoundError: If the binary is missing.
        RegionOutputTooLarge: If the output exceeds ``max_bytes``. The child is
            killed before this is raised.
        subprocess.TimeoutExpired: If the process exceeds ``timeout``. The
            child is killed before this is raised.
        subprocess.CalledProcessError: If the process exits non-zero.
    """
    timed_out = threading.Event()
    rows: list[str] = []
    total = 0
    # stderr goes to a file so a chatty child can never block on a full pipe.
    with (
        tempfile.TemporaryFile() as err,
        subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True) as proc,
    ):

        def _kill_on_timeout():
            timed_out.set()
            proc.kill()

        timer = threading.Timer(timeout, _kill_on_timeout)
        timer.start()
        try:
            for line in proc.stdout:
                row = "\t".join(line.rstrip("\n").split("\t", 3)[:3]) + "\n"
                total += len(row)
                if total > max_bytes:
                    proc.kill()
                    raise RegionOutputTooLarge(
                        f"bigBedToBed output exceeded {max_bytes} bytes"
                    )
                rows.append(row)
            proc.wait()
        finally:
            timer.cancel()

        if timed_out.is_set():
            raise subprocess.TimeoutExpired(cmd, timeout)
        if proc.returncode != 0:
            err.seek(0)
            raise subprocess.CalledProcessError(
                proc.returncode, cmd, stderr=err.read().decode(errors="replace")
            )
    return "".join(rows)


def build_exports_url(file_path: str) -> str:
    """
    Build a public HTTPS CDN URL for an export / analysis-file S3 key.

    Uses explicit string concatenation rather than ``os.path.join``: the latter
    is a filesystem operation and, given an absolute ``file_path`` (leading
    ``/``), silently discards the base URL entirely — dropping the scheme and
    host. Stripping a trailing slash off the base and a leading slash off the
    key guarantees exactly one separator and always preserves the host.

    Args:
        file_path: The S3 key (relative or absolute) of the artifact.

    Returns:
        The absolute ``https://data2.bedbase.org/...`` URL for the artifact.
    """
    return f"{EXPORTS_URL_BASE.rstrip('/')}/{file_path.lstrip('/')}"


# --------------------------------------------------------------------------- #
# BED text search                                                               #
# --------------------------------------------------------------------------- #
class SearchKind(str, Enum):
    """Which path search_bed took to answer a query."""

    EXACT_ID = "exact_id"
    ACCESSION = "accession"
    SEMANTIC = "semantic"


class MLUnavailable(Exception):
    """Semantic search was needed but the dense encoder is not loaded."""


@dataclass
class BedSearchOutcome:
    kind: SearchKind
    result: BedListSearchResult
    # ACCESSION only, and only when the genome/assay filters removed every file:
    # how many files the accession has. Lets callers explain an empty page.
    filtered_out: int = 0


def _exact_id_result(agent, bed_id: str, limit: int, offset: int):
    """The file itself first, then its nearest neighbours; None if no such file.

    The file takes slot 0, so a page at ``offset`` holds neighbours starting at
    ``offset - 1``. If the vector index is not loaded or the neighbour lookup
    fails, the result is just the file.

    ``count`` does not depend on ``limit`` or ``offset``: when neighbours can be
    ranked it is bbconf's neighbour count (the catalog size, the same number
    /bed/{id}/neighbours reports); when they cannot, it is 1.
    """
    try:
        meta = agent.bed.get(bed_id)
    except BEDFileNotFoundError:
        return None
    hit = QdrantSearchResult(id=bed_id, payload={}, score=1.0, metadata=meta)
    first = [hit] if offset == 0 else []

    def result(count, rows):
        return BedListSearchResult(
            count=count, limit=limit, offset=offset, results=rows
        )

    if getattr(agent.config, "qdrant_file_backend", None) is None:
        return result(1, first)

    n_limit = limit - 1 if offset == 0 else limit
    n_offset = 0 if offset == 0 else offset - 1
    try:
        # At limit 1, offset 0 the page is just the file, but still look up one
        # neighbour so the count matches every other page size.
        neighbours = agent.bed.get_neighbours(
            bed_id, limit=max(n_limit, 1), offset=n_offset
        )
    except Exception as e:  # the file exists; neighbours are a bonus
        _LOGGER.warning(f"Neighbour lookup failed for {bed_id}: {e}")
        return result(1, first)
    rows = list(neighbours.results or [])[:n_limit]
    # A page past the last neighbour is empty but the count stays the same.
    return result(max(neighbours.count, 1), first + rows)


def search_bed(
    agent,
    query: str,
    genome: str | None = None,
    assay: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> BedSearchOutcome:
    """Exact BED id -> GEO/ENCODE accession -> hybrid semantic search.

    The first two paths need no ML models. Only the semantic path needs the
    dense encoder; without it this raises MLUnavailable.

    Args:
        agent: The bbconf BedBaseAgent.
        query: Free text, a GEO/ENCODE accession, or a 32-character BED id.
        genome: Genome filter (e.g. "hg38") for accession and semantic search,
            in upper or lower case. Ignored when query is a BED id: that file is
            always returned.
        assay: Assay filter (e.g. "ATAC-seq") for accession and semantic
            search. Ignored when query is a BED id.
        limit: Rows to return.
        offset: Rows to skip.

    Raises:
        MLUnavailable: If the query needs semantic search and ML is off.
    """
    genome = genome.lower() if genome else None  # stored in lower case
    spaceless = query.replace(" ", "")
    if len(spaceless) == 32 and spaceless == query:
        result = _exact_id_result(agent, query, limit, offset)
        if result is not None:
            return BedSearchOutcome(SearchKind.EXACT_ID, result)

    if parse_accession(query):
        _LOGGER.info(f"Searching for accession {query}")
        found = agent.bed.sql_search(
            query, genome=genome, assay=assay, limit=limit, offset=offset
        )
        # A GEO series or ENCODE experiment can hold files from several genomes
        # and assays. If the filters remove them all, the answer is still "this
        # accession, nothing matching": semantic search on an accession string
        # would only return noise.
        filtered_out = 0
        if not found.count and (genome or assay):
            filtered_out = agent.bed.sql_search(query, limit=1).count
        if found.count or filtered_out:
            return BedSearchOutcome(SearchKind.ACCESSION, found, filtered_out)

    if getattr(agent.config, "dense_encoder", None) is None:
        raise MLUnavailable("Text search unavailable (ML models disabled)")
    result = agent.bed.hybrid_search(
        query,
        genome_alias=genome or "",
        assay=assay or "",
        limit=limit,
        offset=offset,
    )
    return BedSearchOutcome(SearchKind.SEMANTIC, result)
