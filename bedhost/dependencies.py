import threading
from statistics import StatisticsError

from bbconf.bbagent import BedBaseAgent
from bbconf.models.base_models import BinValues, FileStats, GEOStatistics
from bedboss.refgenome_validator.main import ReferenceValidator
from fastapi import HTTPException, Request

from . import _LOGGER


def get_bbagent(request: Request) -> BedBaseAgent:
    return request.app.state.bbagent


# def get_usage_data(request: Request) -> UsageModel:
#     return request.app.state.usage_data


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
