import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from statistics import StatisticsError

from bbconf.bbagent import BedBaseAgent
from bbconf.models.base_models import BinValues, FileStats, GEOStatistics
from bedboss.refgenome_validator.main import ReferenceValidator
from fastapi import Depends, HTTPException, Request
from fastapi.params import Depends as DependsParam

from . import _LOGGER
from .core import heavy_slot


def get_bbagent(request: Request) -> BedBaseAgent:
    return request.app.state.bbagent


# def get_usage_data(request: Request) -> UsageModel:
#     return request.app.state.usage_data


async def _client_gone(request: Request) -> bool:
    """Whether the caller has hung up.

    Not ``request.is_disconnected()``: behind an ``app.middleware("http")``
    function (upload_size_guard) it always answers False. The caller's (empty)
    body comes first, then the disconnect, so read until one or the other.
    """

    async def until_disconnect():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    try:
        await asyncio.wait_for(until_disconnect(), 0.02)
    except asyncio.TimeoutError:
        return False
    return True


def heavy(
    is_cached: Callable[[Request, BedBaseAgent], bool] | None = None,
) -> DependsParam:
    """For routes that scan the database: ``dependencies=[heavy()]``.

    The request holds a slot (see ``core.heavy_slot``) until the handler's thread
    is done, even if the caller hangs up: the query is still running then, and a
    caller who resends has to wait like everyone else.

    Args:
        is_cached: Says that the answer is in memory, so the request needs no slot
            and never waits behind a slow query. It runs on the event loop: it must
            not wait for a lock or the database.
    """

    async def slot(
        request: Request, bbagent: BedBaseAgent = Depends(get_bbagent)
    ) -> AsyncIterator[None]:
        if is_cached is not None and is_cached(request, bbagent):
            yield
            return
        async with heavy_slot() as waited:
            if waited and await _client_gone(request):
                raise HTTPException(status_code=499, detail="Client closed the request")
            yield

    # scope="function" gives the slot back when the answer is built, not when a
    # slow client has finished downloading it.
    return Depends(slot, scope="function")


_REF_VALIDATOR_LOCK = threading.Lock()


def get_ref_validator(request: Request) -> ReferenceValidator | None:
    """The reference genome validator, or None when BEDHOST_INIT_ML is off.

    Built on first use: it holds about 130 MB, and only /v1/bed/analyze-genome
    needs it. A failed build is tried again on the next request.
    """
    state = request.app.state
    if not getattr(state, "ref_validator_enabled", False):
        return None
    with _REF_VALIDATOR_LOCK:
        if state.ref_validator is None:
            _LOGGER.info("Initializing reference genome validator...")
            try:
                state.ref_validator = ReferenceValidator()
            except Exception as e:
                _LOGGER.error(f"Reference genome validator failed to load: {e}")
                raise HTTPException(
                    status_code=503,
                    detail="Reference validator unavailable. Please try again later.",
                )
    return state.ref_validator


def _empty_bin_values() -> BinValues:
    return BinValues(bins=[], counts=[], mean=0.0, median=0.0)


def _empty_file_stats() -> FileStats:
    """Return a well-formed FileStats with zeroed-out bins.

    Used as a fallback when the underlying database has no bed records, in
    which case bbconf's ``statistics.mean`` call on an empty list raises
    ``StatisticsError``.
    """
    empty_bins = _empty_bin_values()
    return FileStats(
        bed_compliance={},
        data_format={},
        file_genome={},
        file_organism={},
        file_assay={},
        cell_line={},
        geo_status={},
        bed_comments={},
        mean_region_width=empty_bins,
        file_size=empty_bins,
        number_of_regions=empty_bins,
        geo=GEOStatistics(
            number_of_files={},
            cumulative_number_of_files={},
            file_sizes=empty_bins,
        ),
    )


def fetch_detailed_stats(
    request: Request, bbagent: BedBaseAgent, concise: bool = False
) -> FileStats:
    """
    Fetch detailed file statistics from the BedBaseAgent.
    """

    if concise not in request.app.state.detailed_stats:
        _LOGGER.info("Stats are not cached, fetching...")
        try:
            request.app.state.detailed_stats[concise] = bbagent.get_detailed_stats(
                concise=concise
            )
        except StatisticsError:
            request.app.state.detailed_stats[concise] = _empty_file_stats()
    return request.app.state.detailed_stats[concise]
