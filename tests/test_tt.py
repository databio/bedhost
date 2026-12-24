"""telltale dead-end helpers (bedhost/tt.py). No database or server needed."""

from types import SimpleNamespace

import pytest

from bedhost import tt as ttmod


@pytest.fixture
def events(monkeypatch):
    seen = []
    monkeypatch.setattr(
        ttmod.tt,
        "dead_end",
        lambda code, detail=None, entity=None, message=None: seen.append(
            (code, detail)
        ),
    )
    return seen


def hits(*scores):
    return [SimpleNamespace(score=s) for s in scores]


def test_weak_semantic_score_is_a_dead_end(events):
    ttmod.report_search("semantic", "liver atac", hits(0.12, 0.05))
    assert events == [
        (
            "search_weak",
            {
                "query_len": 10,
                "result_count": 2,
                "search_kind": "semantic",
                "top_score": 0.12,
            },
        )
    ]


def test_strong_semantic_score_is_quiet(events):
    ttmod.report_search("semantic", "liver atac", hits(0.8, 0.5))
    assert events == []


def test_empty_results_are_search_empty_and_never_carry_the_query(events):
    ttmod.report_search("exact_id", "secret words", [])
    assert events[0][0] == "search_empty"
    assert "secret" not in str(events)


def test_not_found_records_entity(monkeypatch):
    seen = []
    monkeypatch.setattr(
        ttmod.tt,
        "dead_end",
        lambda code, detail=None, entity=None, message=None: seen.append(
            (code, entity)
        ),
    )
    ttmod.not_found("bedset", "bs1")
    assert seen == [("bedset_not_found", ("bedset", "bs1"))]


def test_anyone_may_send_a_note_unless_intake_is_closed(monkeypatch):
    # BEDbase has no sign-in, so telltale's default (signed-in callers only)
    # would refuse every note.
    monkeypatch.delenv("TELLTALE_OPEN_INTAKE", raising=False)
    assert ttmod._config().open_intake is True
    monkeypatch.setenv("TELLTALE_OPEN_INTAKE", "false")
    assert ttmod._config().open_intake is False
