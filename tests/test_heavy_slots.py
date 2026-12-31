"""At most HEAVY_SLOTS database scans run at once, whatever the callers do.

Uses the whole app, because its middleware is part of what can break. No
running services needed.
"""

import asyncio
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

pytest.importorskip("bedboss")
pytest.importorskip("mcp")

from sqlalchemy.exc import OperationalError  # noqa: E402

from bedhost import core  # noqa: E402
from bedhost.const import HEAVY_SLOTS  # noqa: E402
from bedhost.main import app  # noqa: E402
from bedhost.mcp import tools  # noqa: E402
from tests.fakes import VALID_BED_ID, FakeAgent  # noqa: E402

SEARCH = "/v1/bed/search/exact?query=x"
HEAVY_GETS = (
    SEARCH,
    "/v1/bed/list",
    "/v1/bed/missing_plots?plot_id=x",
    "/v1/genomes",
    "/v1/assays",
    "/v1/stats",
    "/v1/detailed-stats?concise=true",
    "/v1/detailed-usage",
    # These need the number of all files, which is a scan once an hour.
    "/v1/bed/search/text?query=x&test_request=true",
    f"/v1/bed/{VALID_BED_ID}/neighbours",
)


@pytest.fixture
def db(monkeypatch):
    """An app whose exact searches block until ``db.release`` is set."""
    agent = FakeAgent()
    agent.config.db_engine = MagicMock()
    db = SimpleNamespace(
        agent=agent, release=threading.Event(), running=0, most=0, calls=0
    )
    answer, lock = agent.bed.sql_search, threading.Lock()

    def sql_search(**kwargs):
        with lock:
            db.calls += 1
            db.running += 1
            db.most = max(db.most, db.running)
        db.release.wait(20)
        with lock:
            db.running -= 1
        return answer(**kwargs)

    monkeypatch.setattr(agent.bed, "sql_search", sql_search)
    monkeypatch.setattr(core, "HEAVY_WAIT_SECONDS", 0.3)
    monkeypatch.setattr(app.state, "bbagent", agent, raising=False)
    monkeypatch.setattr(app.state, "detailed_stats", {}, raising=False)
    monkeypatch.setattr(tools, "_backend", agent)
    yield db
    db.release.set()
    if tools._cache is not None:
        tools._cache.clear()


def client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test", timeout=30)


async def fill_slots(db, c) -> list[asyncio.Task]:
    tasks = [asyncio.create_task(c.get(SEARCH)) for _ in range(HEAVY_SLOTS)]
    while db.running < HEAVY_SLOTS:
        await asyncio.sleep(0.01)
    return tasks


def check_refusal(res: httpx.Response, code: str) -> None:
    body = res.json()
    assert (res.status_code, body["code"]) == (503, code), res.text
    assert int(res.headers["retry-after"]) > 0
    assert body["notice"]["url"] in body["detail"]


def test_scans_wait_in_line_and_light_requests_pass(db):
    async def run():
        async with client() as c:
            slow = await fill_slots(db, c)

            ids = {"ids": [VALID_BED_ID]}
            refused = [c.get(HEAVY_GETS[i % len(HEAVY_GETS)]) for i in range(70)]
            refused.append(c.post("/v1/bed/collection/stats", json=ids))
            line = asyncio.gather(*refused)

            async def quick(path):
                started = time.monotonic()
                assert (await c.get(path)).status_code == 200, path
                assert time.monotonic() - started < 0.2, path

            # While 71 requests wait: a light one, and answers that are in memory.
            await quick("/health/ready")
            await quick(f"/v1/bed/{VALID_BED_ID}/metadata?test_request=true")
            db.agent.cached = True
            await quick("/v1/genomes")
            await quick("/v1/assays")
            await quick("/v1/stats")
            assert await tools.mcp.call_tool("list_bed", {})
            db.agent.cached = False

            for res in await line:
                check_refusal(res, "busy")
            assert (db.most, db.calls) == (HEAVY_SLOTS, HEAVY_SLOTS)

            with pytest.raises(tools.ToolError) as err:
                await tools.mcp.call_tool("list_genomes", {})
            assert json.loads(str(err.value))["error"] == "unavailable"

            db.release.set()
            assert {r.status_code for r in await asyncio.gather(*slow)} == {200}
            assert (await c.get(SEARCH)).status_code == 200

    asyncio.run(run())


def test_the_example_record_never_counts_the_table(db, monkeypatch):
    """It has no slot, and bbconf counts every file for a first page."""
    answer = db.agent.bed.get_ids_list

    def get_ids_list(**kwargs):
        assert kwargs.get("offset") or kwargs.get("after") is not None
        return answer(**kwargs)

    monkeypatch.setattr(db.agent.bed, "get_ids_list", get_ids_list)

    async def run():
        async with client() as c:
            assert (await c.get("/v1/bed/example")).status_code == 200

    asyncio.run(run())


def test_a_caller_who_left_the_line_never_reaches_the_database(db, monkeypatch):
    monkeypatch.setattr(core, "HEAVY_WAIT_SECONDS", 5)

    async def run():
        async with client() as c:
            slow = await fill_slots(db, c)

            messages = iter(
                [
                    {"type": "http.request", "body": b"", "more_body": False},
                    {"type": "http.disconnect"},
                ]
            )
            sent = []

            async def receive():
                return next(messages, {"type": "http.disconnect"})

            async def send(message):
                sent.append(message)

            path, _, query = SEARCH.partition("?")
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "query_string": query.encode(),
                "root_path": "",
                "headers": [(b"host", b"test")],
                "client": ("127.0.0.1", 1),
                "server": ("test", 80),
            }
            gone = asyncio.create_task(app(scope, receive, send))
            await asyncio.sleep(0.1)
            db.release.set()
            await asyncio.gather(*slow, gone)
            assert [m["status"] for m in sent if "status" in m] == [499]
            assert db.calls == HEAVY_SLOTS

    asyncio.run(run())


@pytest.mark.parametrize(
    "sqlstate, code", [("57014", "query_timeout"), (None, "database_unavailable")]
)
def test_a_database_error_is_a_plain_503_and_frees_its_slot(
    db, monkeypatch, sqlstate, code
):
    def sql_search(**_):
        cause = Exception("secret driver text")
        cause.sqlstate = sqlstate
        raise OperationalError("SELECT secret", {}, cause)

    monkeypatch.setattr(db.agent.bed, "sql_search", sql_search)

    async def run():
        async with client() as c:
            for _ in range(HEAVY_SLOTS + 1):
                res = await c.get(SEARCH)
                check_refusal(res, code)
                assert "secret" not in res.text

    asyncio.run(run())
