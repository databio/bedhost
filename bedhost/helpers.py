import datetime
import inspect
import os
from collections.abc import Callable
from functools import wraps
from typing import Literal

from bbconf.bbagent import BedBaseAgent
from bbconf.models.base_models import UsageModel
from fastapi import FastAPI, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from . import _LOGGER
from .exceptions import BedHostException


def serve_file(
    path: str, remote: bool | None = None
) -> FileResponse | RedirectResponse:
    """
    Serve a local or remote file.

    Args:
        path: Relative path to serve.
        remote: Whether to redirect to a remote source or serve local.

    Raises:
        FileNotFoundError: If file not found.
    """
    remote = remote or True
    if remote:
        _LOGGER.info(f"Redirecting to: {path}")
        return RedirectResponse(path)
    _LOGGER.info(f"Returning local: {path}")
    if os.path.isfile(path):
        return FileResponse(
            path,
            headers={
                "Content-Disposition": f"inline; filename={os.path.basename(path)}"
            },
        )
    else:
        msg = f"File not found on server: {path}"
        _LOGGER.warning(msg)
        raise FileNotFoundError(msg)


def get_openapi_version(app: FastAPI) -> str:
    """
    Get the OpenAPI version from the OpenAPI description JSON.

    Args:
        app: App object.

    Returns:
        OpenAPI version in use.
    """
    try:
        return app.openapi()["openapi"]
    except Exception:
        return "3.0.2"


def attach_routers(app: FastAPI) -> FastAPI:
    _LOGGER.info("Mounting routers...")

    # importing routers here avoids circular imports
    from .routers import base_api, bed_api, bedset_api, objects_api
    from .vendor.vitals.routes import Health, database_check

    # GET /health/live (the process) and /health/ready (the database), public,
    # the lab's MicroProfile Health shape. Ready takes a connection out of the
    # SQLAlchemy pool, because the pool is what wedges when the database host
    # reboots without closing its sockets; a check with its own connection would
    # report UP while every real request timed out.
    health = Health()
    health.add_ready(
        "database",
        lambda: database_check(app.state.bbagent.config.db_engine.engine)(),
    )
    app.include_router(health.router())
    app.include_router(base_api.router)
    app.include_router(bed_api.router)
    app.include_router(bedset_api.router)
    app.include_router(objects_api.router)

    return app


def configure(bbconf_file_path: str) -> BedBaseAgent:
    # Respect BEDHOST_INIT_ML for CI/smoke deployments that don't need the
    # ML models (dense/sparse encoders, region2vec, UMAP if set) loaded. Default
    # is to initialize them (unchanged behavior for production).
    init_ml_env = os.environ.get("BEDHOST_INIT_ML", "true").lower()
    init_ml = init_ml_env not in ("0", "false", "no")
    try:
        # bbconf_file_path = os.environ.get("BEDBASE_CONFIG") or None
        _LOGGER.info(f"Loading config: '{bbconf_file_path}' (init_ml={init_ml})")
        bbc = BedBaseAgent(bbconf_file_path, init_ml=init_ml)
    except Exception as e:
        raise BedHostException(f"Bedbase config was not provided or is incorrect: {e}")
    return bbc


def drs_response(status_code: int, msg: str) -> JSONResponse:
    """Helper function to make quick DRS responses"""
    content = {"status_code": status_code, "msg": msg}
    return JSONResponse(status_code=status_code, content=content)


test_query_parameter = Query(
    False,
    description="Internal parameter for testing purposes. If true, the request will not be counted.",
    include_in_schema=False,
)


def count_requests(
    event: Literal["bed_search", "bedset_search", "bed_meta", "bedset_meta", "files"],
) -> Callable:
    """
    Decorator to count requests for different events.

    The wrapped endpoint must accept ``request: Request``; the usage data model
    is read from ``request.app.state.usage_data`` per-request.

    Args:
        event: Event type.
    """

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):

            # The wrapper is always async (FastAPI sees it as the route handler),
            # but the wrapped endpoint may be a plain ``def``. Plain ``def``
            # endpoints must run in a worker thread so their blocking work does
            # not stall the event loop; awaiting one directly would also raise a
            # TypeError. Dispatch accordingly.
            if inspect.iscoroutinefunction(func):
                function_result = await func(*args, **kwargs)
            else:
                function_result = await run_in_threadpool(func, *args, **kwargs)
            if "test_request" in kwargs and kwargs["test_request"]:
                _LOGGER.debug(
                    f"Test request executed for '{event}' event. No results saved."
                )
                return function_result
            request = kwargs.get("request")
            if request is None:
                raise RuntimeError(
                    f"count_requests decorator requires the wrapped endpoint "
                    f"'{func.__name__}' to accept a 'request: Request' parameter."
                )
            usage_data: UsageModel = request.app.state.usage_data
            if event == "files":
                file_path = kwargs.get("file_path")
                if "bed" in file_path or "bigbed" in file_path.lower():
                    if file_path in usage_data.files:
                        usage_data.files[file_path] += 1
                    else:
                        usage_data.files[file_path] = 1
            elif event == "bed_search":
                raw_query = kwargs.get("query")
                # /v1/bedset/list accepts query=None; skip usage tracking in
                # that case rather than crashing on ``None.strip()``.
                if raw_query is not None:
                    query = raw_query.strip()
                    if query in usage_data.bed_search:
                        usage_data.bed_search[query] += 1
                    else:
                        usage_data.bed_search[query] = 1
            elif event == "bedset_search":
                raw_query = kwargs.get("query")
                if raw_query is not None:
                    query = raw_query.strip()
                    if query in usage_data.bedset_search:
                        usage_data.bedset_search[query] += 1
                    else:
                        usage_data.bedset_search[query] = 1
            elif event == "bed_meta":
                bed_id = kwargs.get("bed_id")
                if bed_id in usage_data.bed_meta:
                    usage_data.bed_meta[bed_id] += 1
                else:
                    usage_data.bed_meta[bed_id] = 1

            elif event == "bedset_meta":
                bedset_id = kwargs.get("bedset_id")
                if bedset_id in usage_data.bedset_meta:
                    usage_data.bedset_meta[bedset_id] += 1
                else:
                    usage_data.bedset_meta[bedset_id] = 1
            else:
                raise ValueError(f"Unknown event type: {event}")
            return function_result

        return wrapper

    return decorator


def init_model_usage() -> UsageModel:
    return UsageModel(
        bed_meta={},
        bedset_meta={},
        bed_search={},
        bedset_search={},
        files={},
        date_from=datetime.datetime.now(),
    )


def upload_usage(bbagent: BedBaseAgent, usage_data: UsageModel) -> None:
    """
    Upload usage data to the database and reset the usage data in place.

    If the database is down or too slow, the counts stay for the next time.

    Args:
        bbagent: The bbconf agent used to persist usage records.
        usage_data: The live usage model to flush and reset.
    """
    from .const import USAGE_RECORD_DAYS

    _LOGGER.info("Running uploading of the usage")
    usage_data.date_to = datetime.datetime.now() + datetime.timedelta(
        days=USAGE_RECORD_DAYS
    )
    try:
        bbagent.add_usage(usage_data)
    except (OperationalError, PoolTimeoutError) as e:
        _LOGGER.error(f"Usage data not saved, trying again next time: {e}")
        return
    except Exception as e:
        _LOGGER.error(f"Error while uploading usage data: {e}")

    usage_data.bed_meta = {}
    usage_data.bedset_meta = {}
    usage_data.bed_search = {}
    usage_data.bedset_search = {}
    usage_data.files = {}
    usage_data.date_from = datetime.datetime.now()
    usage_data.date_to = None
