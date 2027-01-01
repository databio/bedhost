"""The two health routes for a FastAPI app.

    from vitals.routes import Health, database_check

    health = Health()
    health.add_ready("database", database_check(engine))
    app.include_router(health.router())
    # later, e.g. once a scheduler starts:
    health.add_ready("scheduler", scheduler.is_running)

``GET /health/live``: the process is up. It runs only the live checks, which
must read in-process state and never touch the database, the network or a
lock held across I/O. With none it answers UP. Its handler is ``async`` so a
full thread pool cannot starve it.

``GET /health/ready``: the app can do its work. It runs the ready checks
(the database, and anything else the app cannot run without).

A check is a callable with no arguments returning a truthy value for UP. It
may be ``async``. A sync ready check runs in this module's own two threads,
not the app's pool. A check that raises, returns falsy, or runs past its
timeout is DOWN; why goes to the log, never into the reply. Replies carry only
each check's name and status (no ``data``), and ``Cache-Control: no-store``.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

logger = logging.getLogger("vitals")

UP, DOWN = "UP", "DOWN"
NO_STORE = {"Cache-Control": "no-store"}

# Ready checks get their own threads: a busy app pool must not make the app
# look down, and a hung database call ties up at most these two.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vitals")


@dataclass(frozen=True)
class Check:
    name: str
    fn: Callable[[], Any]
    timeout: float


class Health:
    """Holds the checks and builds the router. ``timeout`` is per check, in seconds."""

    def __init__(self, *, timeout: float = 2.0) -> None:
        self.timeout = timeout
        self.live: list[Check] = []
        self.ready: list[Check] = []

    def add_live(self, name: str, fn: Callable[[], Any], *, timeout: float | None = None) -> None:
        """A sync live check runs on the event loop, so it must be instant."""
        self.live.append(Check(name, fn, self.timeout if timeout is None else timeout))

    def add_ready(self, name: str, fn: Callable[[], Any], *, timeout: float | None = None) -> None:
        self.ready.append(Check(name, fn, self.timeout if timeout is None else timeout))

    def router(self) -> APIRouter:
        router = APIRouter(tags=["health"])

        @router.get("/health/live", include_in_schema=False)
        async def health_live() -> JSONResponse:
            return await _respond(self.live, in_thread=False)

        @router.get("/health/ready", include_in_schema=False)
        async def health_ready() -> JSONResponse:
            return await _respond(self.ready, in_thread=True)

        return router


async def _respond(checks: list[Check], *, in_thread: bool) -> JSONResponse:
    try:
        results = [await _run(c, in_thread) for c in list(checks)]
    except Exception:  # a fault here, not in a check: the answer is unknown
        logger.exception("health: could not run the checks")
        return JSONResponse({"status": DOWN, "checks": []}, status_code=500, headers=NO_STORE)
    ok = all(status == UP for _, status in results)
    body = {
        "status": UP if ok else DOWN,
        "checks": [{"name": name, "status": status} for name, status in results],
    }
    return JSONResponse(body, status_code=200 if ok else 503, headers=NO_STORE)


async def _run(check: Check, in_thread: bool) -> tuple[str, str]:
    try:
        if inspect.iscoroutinefunction(check.fn):
            result = await asyncio.wait_for(check.fn(), check.timeout)
        elif in_thread:
            loop = asyncio.get_running_loop()
            result = await asyncio.wait_for(
                loop.run_in_executor(_executor, check.fn), check.timeout
            )
        else:
            result = check.fn()
    except asyncio.TimeoutError:
        logger.warning("health: %s took longer than %ss", check.name, check.timeout)
        return check.name, DOWN
    except Exception as exc:
        logger.warning("health: %s failed: %s: %s", check.name, type(exc).__name__, exc)
        return check.name, DOWN
    if not result:
        logger.warning("health: %s is down", check.name)
    return check.name, UP if result else DOWN


def database_check(engine: Any, *, statement_timeout_ms: int = 2000) -> Callable[[], bool]:
    """``SELECT 1`` on a SQLAlchemy engine, with a statement timeout on Postgres."""
    from sqlalchemy import text

    def check() -> bool:
        with engine.connect() as conn, conn.begin():
            if conn.dialect.name == "postgresql":
                conn.execute(text(f"SET LOCAL statement_timeout = {int(statement_timeout_ms)}"))
            conn.execute(text("SELECT 1"))
        return True

    return check
