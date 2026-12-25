import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import logmuse
import markdown
import uvicorn
from apscheduler.schedulers.background import BackgroundScheduler
from bbconf.exceptions import (
    BEDFileNotFoundError,
    BedSetNotFoundError,
    EmbeddingInputError,
    EmbeddingServerError,
    MissingObjectError,
    MissingThumbnailError,
    QdrantInstanceNotInitializedError,
)
from cachetools import TTLCache
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from qdrant_client.http.exceptions import ResponseHandlingException
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from . import _LOGGER
from . import tt as tt_module
from ._version import __version__ as bedhost_version
from .cli import build_parser
from .const import (
    BULK_FILE_URL,
    BULK_MESSAGE,
    PKG_NAME,
    RETRY_AFTER_SECONDS,
    STATIC_PATH,
    USAGE_SAVE_HOURS,
)
from .core import DatabaseBusy, query_was_cancelled, refusal_body
from .helpers import (
    attach_routers,
    configure,
    drs_response,
    init_model_usage,
    upload_usage,
)
from .tt import search_unavailable as tt_search_unavailable
from .tt import tt
from .uploads import upload_size_guard

# The MCP server ships in the optional `mcp` extra. When it's installed we mount it
# over Streamable HTTP at /mcp (wired in the lifespan); when absent the REST API runs
# unchanged. The import also pulls the shared tool set so MCP and REST use one agent.
try:
    from mcp.server.transport_security import TransportSecuritySettings

    from .mcp.tools import mcp as mcp_server
    from .mcp.tools import set_backend as mcp_set_backend
    from .mcp.tools import set_telemetry as mcp_set_telemetry

    _MCP_AVAILABLE = True
except ImportError:
    _MCP_AVAILABLE = False

# This module is the application entry point (uvicorn loads `bedhost.main:app`),
# so it is where logging gets configured. Don't move this into `__init__.py`.
LOG_LEVEL = os.environ.get("BEDHOST_LOG_LEVEL", "INFO").upper()
logmuse.init_logger(PKG_NAME, level=LOG_LEVEL)
for name in ("bbconf", "geniml"):
    logging.getLogger(name).setLevel(LOG_LEVEL)

tags_metadata = [
    {
        "name": "home",
        "description": "General landing page and service info",
    },
    {
        "name": "base",
        "description": "Basic endpoints for the service and statistics.",
    },
    {
        "name": "objects",
        "description": "Download BED files or BEDSET files via [GA4GH DRS standard](https://ga4gh.github.io/data-repository-service-schemas/). For details, see [BEDbase Developer Guide](/docs/guide).",
    },
    {
        "name": "bed",
        "description": "Endpoints for retrieving metadata for BED records",
    },
    {
        "name": "bedset",
        "description": "Endpoints for retrieving metadata for BEDSET records",
    },
    {
        "name": "search",
        "description": "Discovery-oriented endpoints for finding records of interest",
    },
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Application lifespan handler.

    Startup:
      - Read BEDBASE_CONFIG from env (raise EnvironmentError if missing).
      - Build the BedBaseAgent and UsageModel.
      - Stash them on app.state for dependency injection.
      - Start the BackgroundScheduler that periodically flushes usage data.

    Shutdown:
      - Stop the scheduler so it does not leak across reloads.
    """
    bbconf_file_path = os.environ.get("BEDBASE_CONFIG")
    if not bbconf_file_path:
        raise EnvironmentError(
            "No BEDBASE_CONFIG found. Can't configure server. "
            "Check documentation to create config file"
        )

    _LOGGER.info(f"Running {PKG_NAME} app...")
    app.state.bbagent = configure(bbconf_file_path)
    app.state.usage_data = init_model_usage()

    app.state.detailed_stats: TTLCache = TTLCache(maxsize=2, ttl=14 * 24 * 60 * 60)

    # The reference genome validator is built on first use (see
    # get_ref_validator). BEDHOST_INIT_ML=false turns it off, for CI/smoke
    # deployments.
    init_ml_env = os.environ.get("BEDHOST_INIT_ML", "true").lower()
    app.state.ref_validator = None
    app.state.ref_validator_enabled = init_ml_env not in ("0", "false", "no")
    if not app.state.ref_validator_enabled:
        _LOGGER.info("BEDHOST_INIT_ML=false; reference genome validator is off.")

    # Read-only guard: when BEDHOST_DISABLE_USAGE_SCHEDULER is truthy, do NOT
    # start the hourly usage-flush job (which writes to the DB). Default (unset)
    # keeps the scheduler ON so normal/prod deployments are unaffected.
    if os.environ.get("BEDHOST_DISABLE_USAGE_SCHEDULER", "").lower() not in (
        "1",
        "true",
        "yes",
    ):
        scheduler = BackgroundScheduler()
        scheduler.add_job(
            upload_usage,
            "interval",
            hours=USAGE_SAVE_HOURS,
            args=(app.state.bbagent, app.state.usage_data),
        )
        scheduler.start()
        app.state.scheduler = scheduler
    else:
        app.state.scheduler = None
        _LOGGER.info(
            "BEDHOST_DISABLE_USAGE_SCHEDULER set; usage flush scheduler NOT "
            "started (read-only mode)."
        )

    # Mount the MCP server over Streamable HTTP at /mcp, sharing the ONE agent built
    # above (set_backend before any request can run a tool, so the MCP tools never
    # build a second BedBaseAgent / DB connection).
    app.state.mcp_session_manager = None
    if _MCP_AVAILABLE:
        _LOGGER.info("Mounting MCP server at /mcp ...")
        mcp_set_backend(app.state.bbagent)
        mcp_set_telemetry(tt_module)
        mcp_app = mcp_server.streamable_http_app(
            # api.bedbase.org is a public host behind a TLS-terminating proxy; the
            # default DNS-rebinding Host-header guard would 421 it. Disable it here
            # (keep it on for any loopback-only local HTTP server).
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=False
            ),
        )
        app.state.mcp_session_manager = mcp_server.session_manager
        # Add the routes directly (mounting the sub-app would serve it at /mcp/mcp).
        app.router.routes.extend(mcp_app.routes)
    else:
        _LOGGER.info("MCP extra not installed; /mcp not mounted.")

    try:
        _LOGGER.info("Starting app ...")
        # The Streamable HTTP session manager's task group must run for the life of
        # the app, or every /mcp request fails with "Task group is not initialized".
        if app.state.mcp_session_manager is not None:
            async with app.state.mcp_session_manager.run():
                yield
        else:
            yield
    finally:
        if app.state.scheduler is not None:
            app.state.scheduler.shutdown(wait=False)


app = FastAPI(
    title=PKG_NAME,
    description=(
        f"{BULK_MESSAGE}\n\n"
        "BED file/sets statistics and image server API\n\n"
        "**HTTP methods:** Every `GET` endpoint also answers `HEAD` (identical "
        "headers, no body) for health and existence checks. HEAD operations are "
        "omitted from this reference to avoid duplicating every GET."
    ),
    version=bedhost_version,
    docs_url="/v1/docs",
    openapi_url="/v1/openapi.json",
    openapi_tags=tags_metadata,
    lifespan=lifespan,
)

origins = [
    "http://localhost",
    "http://localhost:8000",
    "http://localhost:5173",
    "https://bedbase.org",
    "*",  # allow cross-origin resource sharing, since this is a public API
]

# Registered before CORSMiddleware so CORS runs outside it and its 411/413
# responses still carry CORS headers for browser clients.
app.middleware("http")(upload_size_guard)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# telltale goes in after CORS so it is the outermost middleware and sees every
# response (including the 411/413 from upload_size_guard). It never changes one.
tt.install(app)

app.mount(
    "/static",
    StaticFiles(directory=str(Path(__file__).parent / "static")),
    name="static",
)

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.autoescape = False


@app.get("/v1", summary="API intro page", tags=["home"])
def index(request: Request):
    """
    Display the index UI page
    """
    return render_markdown("index.md", request)


@app.get(
    "/v1/docs/changelog",
    summary="Release notes",
    response_class=HTMLResponse,
    tags=["home"],
)
def changelog(request: Request):
    return render_markdown("changelog.md", request)


@app.get("/")
def landing_page():
    return RedirectResponse(url="v1/")


ROBOTS_TXT = f"""\
# Want the whole catalog? Please don't call this API once per file. One file
# lists every BED file, with its metadata and a download address:
# {BULK_FILE_URL}
# Web page: https://bedbase.org/downloads

User-agent: *
Allow: /
"""


@app.get("/robots.txt", include_in_schema=False, response_class=PlainTextResponse)
def robots_txt() -> str:
    return ROBOTS_TXT


def render_markdown(filename: str, request: Request) -> Response:
    path = os.path.join(STATIC_PATH, filename)
    try:
        with open(path, "r", encoding="utf-8") as input_file:
            text = input_file.read()
    except FileNotFoundError:
        # e.g. docs/changelog.md was removed from the repo in 2024 but the
        # route is still registered. Return 404 rather than a 500.
        raise HTTPException(status_code=404, detail=f"{filename} not found")
    content = markdown.markdown(text)
    return templates.TemplateResponse(request, "page.html", {"content": content})


@app.exception_handler(RequestValidationError)
async def exc_handler_validation(req: Request, exc: RequestValidationError):
    """FastAPI's own 422 body, plus the notice when the caller asked for too many rows."""
    errors = jsonable_encoder(exc.errors())
    too_many = any(
        e["type"] == "less_than_equal" and e["loc"][-1] in ("limit", "offset")
        for e in errors
    )
    content = refusal_body(errors) if too_many else {"detail": errors}
    return JSONResponse(status_code=422, content=content)


@app.exception_handler(MissingThumbnailError)
async def exc_handler_MissingThumbnailError(req: Request, exc: MissingThumbnailError):
    return drs_response(404, "No thumbnail for this object.")


@app.exception_handler(BEDFileNotFoundError)
async def exc_handler_BEDFileNotFoundError(req: Request, exc: BEDFileNotFoundError):
    return drs_response(404, "BED file not found.")


@app.exception_handler(BedSetNotFoundError)
async def exc_handler_BedSetNotFoundError(req: Request, exc: BedSetNotFoundError):
    return drs_response(404, "Bedset not found.")


@app.exception_handler(MissingObjectError)
async def exc_handler_MissingObjectError(req: Request, exc: MissingObjectError):
    return drs_response(404, "Object not found.")


@app.exception_handler(EmbeddingServerError)
async def exc_handler_EmbeddingServerError(req: Request, exc: EmbeddingServerError):
    """An embedding server is down or rejected a request. The detail goes to the log only."""
    _LOGGER.error(f"Embedding server error on {req.url.path}: {exc}")
    tt_search_unavailable("embedding_server_down")
    return JSONResponse(
        status_code=503, content={"detail": "Embedding service unavailable"}
    )


@app.exception_handler(EmbeddingInputError)
async def exc_handler_EmbeddingInputError(req: Request, exc: EmbeddingInputError):
    """The embedding server refused the uploaded input: the caller's problem, not an outage."""
    _LOGGER.warning(
        f"Embedding server refused the input on {req.url.path}: {exc.status} {exc.reason}"
    )
    return JSONResponse(
        status_code=413 if exc.status == 413 else 422,
        content={"detail": exc.reason},
    )


@app.exception_handler(QdrantInstanceNotInitializedError)
@app.exception_handler(ResponseHandlingException)
async def exc_handler_vector_search_unavailable(req: Request, exc: Exception):
    """Qdrant is off, or can not be reached. The detail goes to the log only."""
    _LOGGER.error(f"Vector search unavailable on {req.url.path}: {exc}")
    tt_search_unavailable("vector_index_down")
    return JSONResponse(
        status_code=503, content={"detail": "Vector search unavailable"}
    )


def _database_refusal(req: Request, code: str, detail: str) -> JSONResponse:
    """The one answer for a request the database cannot serve now.

    Always 503, never 504: Cloudflare replaces the body of a 502 or 504 with its
    own error page, and the caller would never see the text.
    """
    _LOGGER.warning(f"database_refusal code={code} {req.method} {req.url.path}")
    return JSONResponse(
        status_code=503,
        content={**refusal_body(detail), "code": code},
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
    )


@app.exception_handler(DatabaseBusy)
async def exc_handler_DatabaseBusy(req: Request, exc: DatabaseBusy):
    tt.note_error(exc)
    return _database_refusal(
        req,
        "busy",
        "BEDbase is already running as many large queries as it can. "
        f"Try again in {RETRY_AFTER_SECONDS} seconds.",
    )


@app.exception_handler(OperationalError)
@app.exception_handler(PoolTimeoutError)
async def exc_handler_database(req: Request, exc: Exception):
    """A cancelled query, or no database. The driver's text goes to the log only."""
    tt.note_error(getattr(exc, "orig", None) or exc)
    if query_was_cancelled(exc):
        return _database_refusal(
            req,
            "query_timeout",
            "This query took too long and was stopped. Ask for less: add a "
            "filter, use a smaller limit, or send fewer files.",
        )
    _LOGGER.error(f"Database error on {req.url.path}: {exc}")
    return _database_refusal(
        req, "database_unavailable", "The database is unavailable. Try again shortly."
    )


# Router endpoints use Depends() to resolve bbagent/usage_data/ref_validator
# from app.state at request time, so attaching at module import is safe
# regardless of lifespan ordering.
attach_routers(app)


def _answer_head_wherever_we_answer_get(routes) -> None:
    """
    Starlette's plain `Route` adds HEAD alongside GET automatically; FastAPI's
    `APIRoute` does not, so uptime monitors that send HEAD (UptimeRobot's basic
    monitor, for one) get a 405. Adding the method makes Starlette run the GET
    handler and drop the body.

    FastAPI 0.141 stopped flattening included routers into `app.routes` and
    keeps a wrapper object holding the original router instead, so recurse
    through those as well. Must run before the first request: the wrapper
    caches an effective view of its routes on first match.
    """
    for route in routes:
        if isinstance(route, APIRoute) and "GET" in route.methods:
            route.methods.add("HEAD")
        included = getattr(route, "original_router", None)
        if included is not None:
            _answer_head_wherever_we_answer_get(included.routes)


_answer_head_wherever_we_answer_get(app.routes)


def custom_openapi() -> dict:
    """
    `_answer_head_wherever_we_answer_get` adds HEAD to every GET route so uptime
    monitors work. FastAPI's schema generator emits one operation per method, so
    those HEAD ops otherwise appear on every path in the docs, mirroring GET with
    no added information. Strip them here and document the convention once in the
    app description instead.
    """
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        tags=tags_metadata,
    )
    for path_item in schema.get("paths", {}).values():
        path_item.pop("head", None)
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        print("No subcommand given")
        sys.exit(1)

    if args.command == "serve":
        bbconf_file_path = args.config or os.environ.get("BEDBASE_CONFIG") or None
        if bbconf_file_path:
            os.environ["BEDBASE_CONFIG"] = bbconf_file_path

        # Load config once just to pull host/port out. Lifespan will rebuild
        # the agent in the uvicorn worker process.
        bbagent = configure(bbconf_file_path)
        host = bbagent.config.config.server.host
        port = bbagent.config.config.server.port

        _LOGGER.info(f"Running {PKG_NAME} app on {host}:{port}...")
        uvicorn.run(
            "bedhost.main:app",
            host=host,
            port=port,
        )
