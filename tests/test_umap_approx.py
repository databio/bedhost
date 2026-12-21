"""Placing an uploaded BED file on the website's UMAP (bedhost/umap_approx.py)."""

import re
from pathlib import Path

import numpy as np
import pytest

from bedhost.umap_approx import (
    UMAP_POSITIONS_URL,
    MapPositions,
    TooFewNeighbours,
    place,
)

UI_CONST = Path(__file__).parent.parent / "ui" / "src" / "const.ts"


def _id(n: int) -> str:
    return f"{n:032x}"


def _map(points: dict[int, tuple[float, float]]) -> MapPositions:
    numbers = sorted(points)
    return MapPositions(
        ids=np.array([_id(n) for n in numbers], dtype="S32"),
        xy=np.array([points[n] for n in numbers], dtype=np.float32),
    )


def test_same_map_as_website():
    """Positions from another map would silently put uploads in the wrong place."""
    declared = re.findall(
        r"^export const UMAP_PARQUET_URL\s*=\s*['\"]([^'\"]+)['\"]",
        UI_CONST.read_text(),
        flags=re.MULTILINE,
    )
    assert declared == [UMAP_POSITIONS_URL]


def test_place():
    left = {n: (n / 10, 0.0) for n in range(1, 5)}  # 4 files near (0.25, 0)
    right = {n: (20 + n / 10, 5.0) for n in range(5, 11)}  # 6 near (20.75, 5)
    positions = _map({**left, **right, 11: (0.3, 0.0), 12: (0.3, 0.0), 13: (0.3, 0.0)})

    # Two groups: the larger one wins, even when the smaller one is nearer. A
    # plain median would land between them. Files not on the map (99, 0) are
    # skipped, and 11-13 come after the first 10, so they must not count.
    order = [99, 1, 2, 3, 4, 0, 5, 6, 7, 8, 9, 10, 11, 12, 13]
    assert place(positions, [_id(n) for n in order]) == pytest.approx([20.75, 5.0])

    # Groups of equal size: the one with the nearer neighbour wins.
    order = [6, 1, 2, 3, 5, 7]
    assert place(positions, [_id(n) for n in order]) == pytest.approx([20.6, 5.0])
    order = [1, 6, 2, 3, 5, 7]
    assert place(positions, [_id(n) for n in order]) == pytest.approx([0.2, 0.0])

    with pytest.raises(TooFewNeighbours):
        place(positions, [_id(n) for n in (99, 1, 2)])
    with pytest.raises(TooFewNeighbours):
        place(positions, [])
