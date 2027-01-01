import logging

from bbconf.bbagent import BedBaseAgent
from bbconf.exceptions import BedSetNotFoundError, BedSetTrackHubLimitError
from bbconf.models.bedset_models import (
    BedSetBedFiles,
    BedSetDistributions,
    BedSetListResult,
    BedSetMetadata,
    BedSetPlots,
    BedSetStats,
)
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from peppy.pephubclient.helpers import is_registry_path, unwrap_registry_path
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from ..const import (
    BEDSET_SUMMARY_SECONDS,
    BULK_DOCS_URL,
    EXAMPLE_BEDSET,
    MAX_LIST_LIMIT,
    PKG_NAME,
)
from ..core import page_notice
from ..data_models import CreateBEDsetRequest
from ..dependencies import get_bbagent, heavy
from ..helpers import count_requests, test_query_parameter
from ..tt import not_found as tt_not_found
from ..utils import zip_pep

router = APIRouter(prefix="/v1/bedset", tags=["bedset"])

_LOGGER = logging.getLogger(PKG_NAME)


@router.get(
    "/example",
    summary="Get metadata for an example BEDset record",
    response_model=BedSetMetadata,
    response_model_by_alias=False,
)
def get_example_bedset_record(
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BedSetMetadata:
    result = bbagent.bedset.get_ids_list(limit=1).results
    if result:
        return bbagent.bedset.get(result[0].id, full=True)
    raise HTTPException(status_code=404, detail="No records found")


@router.get(
    "/list",
    summary="Paged list of all BEDset records",
    tags=["search"],
    response_model=BedSetListResult,
    description=f"""\
List BEDsets, with an optional search, ordered by id.

**Want all of them? Do not page through this.** One file lists every BEDset, and
another says which BED files are in each: {BULK_DOCS_URL}
""",
)
@count_requests(event="bedset_search")
def list_bedsets(
    request: Request,
    query: str | None = None,
    limit: int = Query(
        1000,
        ge=1,
        le=MAX_LIST_LIMIT,
        description=f"Limit (1-{MAX_LIST_LIMIT}), default 1000",
    ),
    offset: int = Query(0, ge=0, description="Offset (>= 0)"),
    test_request: bool = test_query_parameter,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BedSetListResult:
    result = bbagent.bedset.get_ids_list(query=query, limit=limit, offset=offset)
    if result.results:  # the text for an empty page is about BED files
        result.notice = page_notice(len(result.results), offset)
    return result


@router.get(
    "/{bedset_id}/metadata",
    response_model=BedSetMetadata,
    summary="Get all metadata for a single BEDset record",
    description=f"Example\n bed_id: {EXAMPLE_BEDSET}",
    response_model_by_alias=False,
)
@count_requests(event="bedset_meta")
def get_bedset_metadata(
    request: Request,
    bedset_id: str,
    full: bool = True,
    test_request: bool = test_query_parameter,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BedSetMetadata:
    # TODO: fix error with not found
    try:
        return bbagent.bedset.get(bedset_id, full=full)
    except BedSetNotFoundError as _:
        tt_not_found("bedset", bedset_id)
        raise HTTPException(status_code=404, detail="No records found")


@router.get(
    "/{bedset_id}/pep",
    summary="Download PEP project for a single BEDset record",
    description=f"Example\n bed_id: {EXAMPLE_BEDSET}",
)
def get_bedset_pep(
    bedset_id: str,
    bbagent: BedBaseAgent = Depends(get_bbagent),
):
    try:
        return zip_pep(bbagent.bedset.get_bedset_pep(bedset_id))
    except BedSetNotFoundError as _:
        tt_not_found("bedset", bedset_id)
        raise HTTPException(status_code=404, detail="No records found")


@router.get(
    "/{bedset_id}/metadata/plots",
    response_model=BedSetPlots,
    summary="Get plots for single bedset record",
    description=f"Example\n bed_id: {EXAMPLE_BEDSET}",
)
def get_bedset_plots_handler(
    bedset_id: str,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BedSetPlots:
    """
    Returns metadata from selected columns for selected bedset
    """
    try:
        return bbagent.bedset.get_plots(bedset_id)
    except BedSetNotFoundError as _:
        tt_not_found("bedset", bedset_id)
        raise HTTPException(status_code=404, detail="No records found")


@router.get(
    "/{bedset_id}/metadata/stats",
    response_model=BedSetStats,
    summary="Get stats for a single BEDSET record",
    description=f"Example\n bed_id: {EXAMPLE_BEDSET}",
)
def get_bedset_stats_handler(
    bedset_id: str,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BedSetStats:
    try:
        return bbagent.bedset.get_statistics(bedset_id)
    except BedSetNotFoundError as _:
        tt_not_found("bedset", bedset_id)
        raise HTTPException(status_code=404, detail="No records found")


@router.get(
    "/{bedset_id}/metadata/distributions",
    response_model=BedSetDistributions,
    summary="Get distribution statistics for a single BEDSET record",
    description=f"Example\n bedset_id: {EXAMPLE_BEDSET}",
)
def get_bedset_distributions(
    bedset_id: str,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BedSetDistributions:
    """Distribution statistics aggregated across the bedset's BED files."""
    try:
        return bbagent.bedset.get_distributions(bedset_id)
    except BedSetNotFoundError as _:
        tt_not_found("bedset", bedset_id)
        raise HTTPException(status_code=404, detail="No records found")


@router.get(
    "/{bedset_id}/bedfiles",
    response_model=BedSetBedFiles,
    description=f"Example\n bed_id: {EXAMPLE_BEDSET}",
    response_model_by_alias=False,
)
def get_bedfiles_in_bedset(
    bedset_id: str,
    bbagent: BedBaseAgent = Depends(get_bbagent),
) -> BedSetBedFiles:
    return bbagent.bedset.get_bedset_bedfiles(bedset_id)


@router.head("/{bedset_id}/track_hub")
@router.get("/{bedset_id}/track_hub")
def get_track_hub_bedset(
    request: Request,
    bedset_id: str,
    bbagent: BedBaseAgent = Depends(get_bbagent),
):
    """
    Generate track hub files for the BED set
    """

    bbagent.bedset.get(bedset_id)

    hub_txt = (
        f"hub \t BEDBASE_{bedset_id}\n"
        f"shortLabel \t BEDBASE_{bedset_id}\n"
        f"longLabel\t BEDBASE {bedset_id} signal tracks\n"
        f"genomesFile\t {str(request.url_for('get_genomes_file_bedset', bedset_id=bedset_id)).replace('http', 'https', 1)}\n"
        "email\t bx2ur@virginia.edu\n"
        "descriptionUrl\t https://bedbase.org/"
    )

    return Response(hub_txt, media_type="text/plain")


@router.head("/{bedset_id}/track_hub_genome_file", include_in_schema=False)
@router.get("/{bedset_id}/track_hub_genome_file", include_in_schema=False)
def get_genomes_file_bedset(request: Request, bedset_id: str):
    """
    Generate genomes file for the BED set track hub
    """

    genome = "hg38"
    genome_txt = (
        f"genome\t {genome}\n"
        f"trackDb\t	{str(request.url_for('get_trackDb_file_bedset', bedset_id=bedset_id)).replace('http', 'https', 1)}"
    )

    return Response(genome_txt, media_type="text/plain")


@router.head("/{bedset_id}/track_hub_trackDb_file", include_in_schema=False)
@router.get("/{bedset_id}/track_hub_trackDb_file", include_in_schema=False)
def get_trackDb_file_bedset(
    bedset_id: str,
    bbagent: BedBaseAgent = Depends(get_bbagent),
):
    """
    Generate trackDb file for the BED set track hub
    """
    # Response should be this type:
    # trackDb_txt = (
    #     trackDb_txt + f"track\t {metadata.name}\n"
    #     "type\t bigBed\n"
    #     f"bigDataUrl\t {metadata.files.bigbed_file.access_methods[0].access_url.url} \n"
    #     f"shortLabel\t {metadata.name}\n"
    #     f"longLabel\t {metadata.description}\n"
    #     "visibility\t full\n\n"
    # )
    try:
        trackDb_txt = bbagent.bedset.get_track_hub_file(bedset_id)
    except BedSetTrackHubLimitError as _:
        raise HTTPException(
            status_code=400,
            detail="Track hub limit reached. Please try smaller BEDset.",
        )

    return Response(trackDb_txt, media_type="text/plain")


def _requested_project(
    bedset: CreateBEDsetRequest,
    bbagent: BedBaseAgent = Depends(get_bbagent),
):
    """The PEPhub project to make a BEDset of, if the caller may and it is new.

    A dependency, so that it is done before the route takes a slot: PEPhub can be
    slow to answer, and the slot is for the database.
    """
    # Validate the PEPhub project string
    if not is_registry_path(bedset.registry_path):
        raise HTTPException(status_code=406, detail="Invalid registry path")

    namespace = unwrap_registry_path(bedset.registry_path).namespace
    if namespace not in ["databio", "bedbase", "pepkit"]:
        raise HTTPException(status_code=403, detail="User is not in admin list")

    try:
        project = bbagent.config.phc.load_project(bedset.registry_path)
    except Exception as _:
        raise HTTPException(
            status_code=404, detail=f"Project: '{bedset.registry_path}' not found"
        )

    if bbagent.bedset.exists(identifier=project.name):
        raise HTTPException(
            status_code=409,
            detail=f"BEDset with identifier {project.name} already exists",
        )
    return project, namespace


@router.post(
    "/create",
    description=f"""\
Create a new bedset by providing registry path to the PEPhub project

The summary takes longer for a larger BEDset. If one of its queries needs more than
{BEDSET_SUMMARY_SECONDS} seconds (many thousand files), the answer is a 503 and nothing is saved. Use
`bedboss make-bedset` for such a BEDset.
""",
)
def create_bedset(
    requested=Depends(_requested_project),
    _slot: None = heavy(),
    bbagent: BedBaseAgent = Depends(get_bbagent),
):
    """
    Create a new bedset
    """
    project, namespace = requested
    bedfiles_list = [
        bedfile_id.get("record_identifier") or bedfile_id.sample_name
        for bedfile_id in project.samples
    ]

    try:
        bbagent.bedset.create(
            identifier=project.name,
            name=project.name,
            bedid_list=bedfiles_list,
            statistics=True,
            description=project.description,
            annotation={
                "source": project.config.get("source", ""),
                "author": project.config.get("author", namespace),
            },
            no_fail=False,
            overwrite=False,
            summary_seconds=BEDSET_SUMMARY_SECONDS,
        )
    except (OperationalError, PoolTimeoutError):
        raise  # answered like every database error (main.py)
    except Exception as err:
        raise HTTPException(
            status_code=400, detail=f"Unable to create bedset. Error: {err}"
        )

    return {"status": "success"}
