"""The database time limit and the limit on scans, with a real Postgres.

The test config sets ``statement_timeout_seconds: 2``.
"""

import time
from contextlib import asynccontextmanager

from bbconf.db_utils import BaseEngine
from sqlalchemy import func, select, text

from bedhost import core, dependencies


def test_slow_query_is_stopped_and_its_connection_still_works(test_client, monkeypatch):
    agent = test_client.app.state.bbagent
    db = agent.config.db_engine
    monkeypatch.setattr(
        agent.bed,
        "sql_search",
        lambda **_: db.session_execute(select(func.pg_sleep(30))),
    )
    started = time.monotonic()
    res = test_client.get("/v1/bed/search/exact?query=x")
    assert (res.status_code, res.json()["code"]) == (503, "query_timeout")
    assert time.monotonic() - started < 10
    assert test_client.get("/health/ready").status_code == 200
    assert db.engine.pool.checkedout() == 0

    # bedboss and the loader build their engine without the setting: no limit.
    unlimited = BaseEngine(dsn=db.engine.url)
    with unlimited.engine.connect() as conn:
        assert conn.scalar(text("SHOW statement_timeout")) == "0"
        running = "state = 'active' AND query LIKE 'SELECT pg_sleep%'"
        count = f"SELECT count(*) FROM pg_stat_activity WHERE {running}"
        assert conn.scalar(text(count)) == 0
    unlimited.engine.dispose()


def test_an_answer_in_memory_does_not_wait_for_a_slot(
    test_client, seeded_db, monkeypatch
):
    paths = (
        "/v1/bed/search/exact?query=CTCF&genome=HG38&assay=ChIP-seq",
        "/v1/genomes",
        "/v1/assays",
        "/v1/detailed-stats?concise=TRUE",
    )
    for path in paths:
        assert test_client.get(path).status_code == 200, path

    @asynccontextmanager
    async def every_slot_is_taken():
        raise core.DatabaseBusy
        yield

    monkeypatch.setattr(dependencies, "heavy_slot", every_slot_is_taken)
    for path in paths:
        assert test_client.get(path).status_code == 200, path
    for path in ("/v1/bed/search/exact?query=CTCF", "/v1/detailed-stats"):
        assert test_client.get(path).json()["code"] == "busy", path
