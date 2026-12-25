"""The Qdrant-backed BED routes return 503, not 500, when vector search is off.

bbconf leaves ``qdrant_file_backend`` unset when bedhost starts with
``BEDHOST_INIT_ML=false`` or cannot reach Qdrant. No running services needed.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("bedboss")
pytest.importorskip("bbconf")

from bbconf.exceptions import (  # noqa: E402
    EmbeddingInputError,
    QdrantInstanceNotInitializedError,
)
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from qdrant_client.http.exceptions import ResponseHandlingException  # noqa: E402

from bedhost.dependencies import get_bbagent  # noqa: E402
from bedhost.routers import bed_api  # noqa: E402

BED_ID = "a" * 32
ROUTES = [f"/v1/bed/{BED_ID}/neighbours", f"/v1/bed/{BED_ID}/embedding"]


def _client(agent) -> TestClient:
    app = FastAPI()
    app.include_router(bed_api.router)
    app.dependency_overrides[get_bbagent] = lambda: agent
    return TestClient(app)


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("unset", ["none", "missing"])
def test_ml_disabled_neighbours_and_embedding_return_503(route, unset):
    config = (
        SimpleNamespace()
        if unset == "missing"
        else SimpleNamespace(qdrant_file_backend=None)
    )
    agent = SimpleNamespace(
        bed=MagicMock(), config=config, genomes_are_cached=lambda: True
    )
    res = _client(agent).get(route)
    assert res.status_code == 503, res.text
    assert not agent.bed.get_neighbours.called
    assert not agent.bed.get_embedding.called


@pytest.fixture
def main_app():
    from bedhost.main import app

    yield app
    app.dependency_overrides.pop(get_bbagent, None)


@pytest.mark.parametrize("route", ROUTES)
def test_qdrant_not_initialized_maps_to_503(main_app, route):
    """A bbconf QdrantInstanceNotInitializedError from any path becomes a 503."""
    bed = MagicMock()
    err = QdrantInstanceNotInitializedError("Qdrant file backend is not available.")
    bed.get_neighbours.side_effect = err
    bed.get_embedding.side_effect = err
    agent = SimpleNamespace(
        bed=bed,
        config=SimpleNamespace(qdrant_file_backend=object()),
        genomes_are_cached=lambda: True,
    )
    main_app.dependency_overrides[get_bbagent] = lambda: agent
    res = TestClient(main_app).get(route)
    assert res.status_code == 503, res.text
    assert res.json() == {"detail": "Vector search unavailable"}


def test_qdrant_unreachable_text_search_is_503(main_app):
    """A Qdrant connection error becomes a 503 that does not leak the host."""
    bed = MagicMock()
    bed.hybrid_search.side_effect = ResponseHandlingException(OSError("secret-host"))
    agent = SimpleNamespace(
        bed=bed,
        config=SimpleNamespace(dense_encoder=object()),
        genomes_are_cached=lambda: True,
    )
    main_app.dependency_overrides[get_bbagent] = lambda: agent
    res = TestClient(main_app).get("/v1/bed/search/text?query=liver&test_request=true")
    assert res.status_code == 503, res.text
    assert "secret" not in res.text


REASON = (
    "region 1 (chr1:0-248956422) overlaps 70000 universe regions; the limit is 65536"
)


@pytest.mark.parametrize(
    "route, status, expected",
    [
        ("/v1/bed/embed", 422, 422),
        ("/v1/bed/umap?cloud=true", 400, 422),
        ("/v1/bed/search/bed", 413, 413),
    ],
)
def test_refused_upload_returns_the_reason_not_503(main_app, route, status, expected):
    """A file the embedding server refuses will never work: 422 or 413 with its reason."""
    err = EmbeddingInputError(REASON, status=status)
    bed = MagicMock()
    bed._embed_file.side_effect = err
    bed.bed_to_bed_search.side_effect = err
    b2b = MagicMock()
    b2b.query_search.side_effect = err
    config = SimpleNamespace(
        qdrant_file_backend=object(), r2v_encoder=object(), b2b_search_interface=b2b
    )
    main_app.dependency_overrides[get_bbagent] = lambda: SimpleNamespace(
        bed=bed, config=config
    )
    res = TestClient(main_app).post(
        route, files={"file": ("a.bed", b"chr1\t100\t5000\n", "text/plain")}
    )
    assert res.status_code == expected, res.text
    assert res.json() == {"detail": REASON}
