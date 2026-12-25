import datetime
from platform import python_version
from typing import Literal

from bbconf import __version__ as bbconf_version
from bbconf.bbagent import BedBaseAgent
from bbconf.models.base_models import (
    AnalysisFileListResult,
    BedSnapshotListResult,
    FileStats,
    StatsReturn,
    UsageResponse,
    UsageStats,
)
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from geniml import __version__ as geniml_version
from sqlalchemy import text

from .. import _LOGGER
from .._version import __version__ as bedhost_version
from ..const import EXPORTS_URL_BASE, MAX_LIST_LIMIT
from ..core import BaseListResponse, build_exports_url
from ..data_models import (
    ComponentVersions,
    EmbeddingModels,
    Organization,
    ServiceInfoResponse,
    Type,
)
from ..dependencies import fetch_detailed_stats, get_bbagent, heavy
from ..helpers import (
    count_requests,
    get_openapi_version,
    test_query_parameter,
)
from ..tt import enabled as tt_enabled
from ..tt import tt

router = APIRouter(prefix="/v1", tags=["base"])

packages_versions = {}


@router.get("/ready", include_in_schema=False)
def readiness(bbagent: BedBaseAgent = Depends(get_bbagent)):
    """
    Readiness probe. Takes a connection out of the SQLAlchemy pool and runs
    ``SELECT 1``. It has to go through the pool, because the pool is what
    wedges when the database host reboots without closing its sockets; a
    check that opens its own connection would report healthy while every
    real request timed out.
    """
    try:
        with bbagent.config.db_engine.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        _LOGGER.warning(f"Readiness check failed: {e}")
        raise HTTPException(status_code=503, detail="database unavailable")
    return {"status": "ok"}


@router.get(
    "/stats",
    dependencies=[heavy(lambda _, bbagent: bbagent.stats_are_cached())],
    summary="Get summary statistics for BEDbase platform",
    response_model=StatsReturn,
)
def get_bedbase_db_stats(
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> StatsReturn:
    """
    Returns statistics
    """
    return bbagent.get_stats()


def _stats_are_cached(request: Request, _: BedBaseAgent) -> bool:
    concise = request.query_params.get("concise", "").lower()
    concise = concise in ("true", "t", "yes", "y", "on", "1")  # as FastAPI reads it
    return concise in request.app.state.detailed_stats


@router.get(
    "/detailed-stats",
    dependencies=[heavy(_stats_are_cached)],
    summary="Get detailed statistics for BEDbase platform, including number of files for each genome",
    response_model=FileStats,
)
def get_detailed_stats(
    request: Request,
    concise: bool = False,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> FileStats:
    """
    Returns detailed statistics
    """
    return fetch_detailed_stats(request, bbagent=bbagent, concise=concise)


@router.get(
    "/detailed-usage",
    dependencies=[heavy()],
    summary="Get detailed usage statistics for BEDbase platform",
    response_model=UsageStats,
)
def get_detailed_usage(
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> UsageStats:
    """
    Returns detailed usage statistics
    """
    return bbagent.get_detailed_usage()


@router.get(
    "/genomes",
    dependencies=[heavy(lambda _, bbagent: bbagent.genomes_are_cached())],
    summary="Get available genomes",
    response_model=BaseListResponse,
)
def get_genomes_list(
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BaseListResponse:
    """
    Returns available genomes
    """
    genomes = bbagent.get_list_genomes()
    return BaseListResponse(
        count=len(genomes),
        limit=100,
        offset=0,
        results=genomes,
    )


@router.get(
    "/assays",
    dependencies=[heavy(lambda _, bbagent: bbagent.assays_are_cached())],
    summary="Get available assays",
    response_model=BaseListResponse,
)
def get_assays_list(
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BaseListResponse:
    """
    Returns available assays
    """
    genomes = bbagent.get_list_assays()
    return BaseListResponse(
        count=len(genomes),
        limit=100,
        offset=0,
        results=genomes,
    )


@router.get(
    "/exports",
    summary="Index of published bulk metadata exports (newest first)",
    response_model=BedSnapshotListResult,
)
def get_bed_exports(
    bbagent: BedBaseAgent = Depends(get_bbagent),
    limit: int = Query(
        1000,
        ge=1,
        le=MAX_LIST_LIMIT,
        description=f"Limit (1-{MAX_LIST_LIMIT}), default 1000",
    ),
    offset: int = Query(0, ge=0, description="Offset (>= 0)"),
) -> BedSnapshotListResult:
    """
    Return the index of bulk metadata export artifacts published to S3, newest
    first. ``file_path`` is rewritten to the absolute HTTPS CDN URL. Each file is
    dated and never changes, so a result made from it can be cited and repeated.

    Declared ``def`` (not ``async def``) so the blocking database query runs in a
    threadpool instead of stalling the event loop.
    """
    result = bbagent.snapshot.list(limit=limit, offset=offset)
    result.results = [
        row.model_copy(update={"file_path": build_exports_url(row.file_path)})
        for row in result.results
    ]
    return result


@router.get(
    "/files",
    summary="Index of standalone analysis files (newest first)",
    response_model=AnalysisFileListResult,
)
def get_analysis_files(
    bbagent: BedBaseAgent = Depends(get_bbagent),
    file_type: str | None = Query(None, description="Filter by file type"),
    genome: str | None = Query(None, description="Filter by genome/assembly"),
    tag: str | None = Query(None, description="Filter by a single tag"),
    limit: int = Query(
        1000,
        ge=1,
        le=MAX_LIST_LIMIT,
        description=f"Limit (1-{MAX_LIST_LIMIT}), default 1000",
    ),
    offset: int = Query(0, ge=0, description="Offset (>= 0)"),
) -> AnalysisFileListResult:
    """
    Return the index of standalone analysis files (openSignalMatrix, models,
    other analysis inputs) stored in S3, newest first. These files are global;
    they are not tied to any bed file or bedset. ``file_path`` is rewritten to
    the absolute HTTPS CDN URL.

    Declared ``def`` (not ``async def``) so the blocking database query runs in a
    threadpool instead of stalling the event loop.
    """
    result = bbagent.analysis_files.list(
        file_type=file_type,
        genome=genome,
        tag=tag,
        limit=limit,
        offset=offset,
    )
    result.results = [
        row.model_copy(update={"file_path": build_exports_url(row.file_path)})
        for row in result.results
    ]
    return result


@router.get(
    "/service-info", summary="GA4GH service info", response_model=ServiceInfoResponse
)
def service_info(
    request: Request,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> ServiceInfoResponse:
    """
    Returns information about this service, such as versions, name, etc.
    """
    all_versions = ComponentVersions(
        bedhost_version=bedhost_version,
        bbconf_version=bbconf_version,
        geniml_version=geniml_version,
        python_version=python_version(),
        openapi_version=get_openapi_version(request.app),
    )

    return ServiceInfoResponse(
        id="org.bedbase.api",
        name="BEDbase API",
        type=Type(
            group="org.databio",
            artifact="bedbase",
            version=bedhost_version,
        ),
        description="An API providing genomic interval data and metadata",
        organization=Organization(name="Databio Lab", url="https://databio.org"),
        contactUrl="https://github.com/databio/bedbase/issues",
        documentationUrl="https://docs.bedbase.org",
        updatedAt="2024-09-26T00:00:00Z",
        environment="main",
        version=bedhost_version,
        component_versions=all_versions,
        embedding_models=EmbeddingModels(
            region2vec=bbagent.config.config.path.region2vec,
            text2vec=bbagent.config.config.path.text2vec,
        ),
        feedback=tt_enabled() and tt.cfg.open_intake,
    )


@router.get("/files/{file_path:path}")
@count_requests(event="files")
def redirect_to_download(
    file_path: str,
    request: Request,
    test_request: bool = test_query_parameter,
):
    download_url = f"{EXPORTS_URL_BASE}{file_path}"
    return RedirectResponse(url=download_url)


@router.get(
    "/usage",
    summary="Get per-key usage counts for one event type, optionally by date range",
    response_model=UsageResponse,
)
def get_usage(
    type: Literal["files", "bed_meta", "bedset_meta", "bed_search", "bedset_search"],
    date_from: datetime.datetime | None = None,
    date_to: datetime.datetime | None = None,
    limit: int = Query(
        1000,
        ge=1,
        le=MAX_LIST_LIMIT,
        description=f"Limit (1-{MAX_LIST_LIMIT}), default 1000",
    ),
    offset: int = Query(0, ge=0, description="Offset (>= 0)"),
    bbagent: BedBaseAgent = Depends(get_bbagent),
):
    """
    Returns per-key usage counts for a single event type
    (files | bed_meta | bedset_meta | bed_search | bedset_search), grouped by key
    and summed over the time-bucketed rows whose window overlaps the requested
    [date_from, date_to] range. Both date bounds are optional; limit/offset
    paginate the keys by count (default limit 1000, max 10000).
    """
    return bbagent.get_usage(
        event_type=type,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
