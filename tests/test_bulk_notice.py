"""Callers who page far are pointed to the ready-made file; ordinary use is not.

No running services needed.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("bedboss")
pytest.importorskip("bbconf")

from bbconf.models.bed_models import (  # noqa: E402
    BedListResult,
    BedListSearchResult,
    QdrantSearchResult,
)
from fastapi.testclient import TestClient  # noqa: E402

from bedhost.core import (  # noqa: E402
    BULK_NOTICE,
    NO_MATCH_NOTICE,
    page_notice,
    refusal_body,
)
from bedhost.dependencies import get_bbagent  # noqa: E402


@pytest.mark.parametrize(
    "page, expected",
    [
        ({"rows": 100, "offset": 0}, None),
        ({"rows": 100, "offset": 100}, None),
        ({"rows": 0, "offset": 100}, None),
        ({"rows": 27, "offset": 200}, BULK_NOTICE),
        ({"rows": 10, "offset": 0, "after": "a" * 32}, BULK_NOTICE),
        ({"rows": 10, "offset": 0, "cut_off": True}, BULK_NOTICE),
        ({"rows": 0, "offset": 0}, NO_MATCH_NOTICE),
    ],
)
def test_page_notice(page, expected):
    assert page_notice(**page) is expected


@pytest.fixture
def client():
    """The real app; its agent finds 300 files for genome dm6 and none for others."""
    from bedhost.main import app

    def rows(genome, limit, offset):
        return min(limit, 300 - offset) if genome == "dm6" else 0

    def sql_search(query, genome, assay, limit, offset):
        hit = QdrantSearchResult(id="a" * 32, score=1)
        return BedListSearchResult(
            count=300,
            limit=limit,
            offset=offset,
            results=[hit] * rows(genome, limit, offset),
        )

    def get_ids_list(limit, offset, genome, **_):
        hit = {"id": "a" * 32, "name": "", "bed_compliance": "bed3+0"}
        return BedListResult(
            limit=limit, offset=offset, results=[hit] * rows(genome, limit, offset)
        )

    agent = SimpleNamespace(
        bed=SimpleNamespace(
            sql_search=sql_search,
            get_ids_list=get_ids_list,
            search_is_cached=lambda *_: False,
        ),
        get_reference_genomes=MagicMock(return_value={}),
    )
    app.dependency_overrides[get_bbagent] = lambda: agent
    yield TestClient(app)
    app.dependency_overrides.pop(get_bbagent)


@pytest.mark.parametrize(
    "path, expected",
    [
        ("search/exact?query=&genome=DM6&limit=100", None),
        ("search/exact?query=&genome=dm6&limit=100&offset=200", BULK_NOTICE),
        ("search/exact?query=&genome=nosuch", NO_MATCH_NOTICE),
        ("list?genome=DM6&limit=100", None),
        ("list?genome=dm6", BULK_NOTICE),
    ],
)
def test_routes_send_the_notice(client, path, expected):
    res = client.get(f"/v1/bed/{path}")
    assert res.status_code == 200, res.text
    assert res.json()["notice"] == (expected and expected.model_dump())


def test_refused_offset_has_the_reason_and_the_notice(client):
    res = client.get("/v1/bed/list?offset=10001")
    assert res.status_code == 422
    body = res.json()
    assert body["detail"][0]["loc"] == ["query", "offset"]
    assert body == refusal_body(body["detail"])


def test_other_422_answers_stay_plain(client):
    res = client.get("/v1/bed/list?offset=-1")
    assert res.status_code == 422
    assert set(res.json()) == {"detail"}
