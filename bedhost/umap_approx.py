"""Place a BED file on the website's 2D map without running a UMAP model.

This is the ``umap-approx`` method. The website draws published positions, one
per BED file. A new file goes to the middle of the largest group among its
nearest neighbours in the BED-to-BED vector search, so it always lands on the
map users see.
"""

import threading
from collections.abc import Sequence
from typing import NamedTuple

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import requests

from . import _LOGGER

# Must name the same file as UMAP_PARQUET_URL in ui/src/const.ts, the map the
# website draws. Positions from any other map put uploads in the wrong place.
UMAP_POSITIONS_URL: str = "https://huggingface.co/databio/bedbase-umap/resolve/main/hg38_umap_all_3_13.parquet"
NEIGHBOURS_USED: int = 10
MIN_NEIGHBOURS: int = 3
# Neighbours this close on the map (in map units; the map is about 32 wide)
# count as one group.
GROUP_RADIUS: float = 1.0
# The website draws an upload as a cloud: one Gaussian on each match, with this
# width (sigma, in map units) times the spread of the group, and at least the
# minimum. The spread is the median distance from the point to the matches in
# its group. The website shades the area that holds 90% of the cloud. For 400
# files already on the map, that area held the file's own position 91% of the
# time.
CLOUD_WIDTH_PER_SPREAD: float = 0.5
CLOUD_MIN_WIDTH: float = 0.02
DOWNLOAD_TIMEOUT: tuple[int, int] = (5, 30)  # seconds to connect, to read


class PositionsUnavailable(Exception):
    """The published map positions could not be downloaded or read."""


class TooFewNeighbours(Exception):
    """Too few of the neighbours are on the map to place the file."""


class MapPositions(NamedTuple):
    """Published positions, as two arrays in the same order (about 17 MB)."""

    ids: np.ndarray  # BED ids, sorted, dtype S32
    xy: np.ndarray  # float32, shape (n, 2)


class Placement(NamedTuple):
    """Where a file goes on the map, and the matches that put it there."""

    point: np.ndarray  # shape (2,): the file's [x, y]
    matches: np.ndarray  # shape (k, 2): the matches used, nearest first
    group: np.ndarray  # bool, shape (k,): the matches in the chosen group


_positions: MapPositions | None = None
_lock = threading.Lock()


def _download_positions() -> MapPositions:
    try:
        response = requests.get(UMAP_POSITIONS_URL, timeout=DOWNLOAD_TIMEOUT)
        response.raise_for_status()
        table = pq.ParquetFile(pa.BufferReader(response.content)).read(
            columns=["id", "x", "y"], use_threads=False
        )
        # Fixed-width bytes straight from Arrow: no Python string per id.
        # Raises ArrowInvalid if any id is not 32 characters.
        id_column = table["id"].cast(pa.binary()).cast(pa.binary(32)).combine_chunks()
        xy = np.column_stack([table["x"], table["y"]]).astype(np.float32)
    except (requests.RequestException, pa.ArrowException, KeyError) as e:
        raise PositionsUnavailable(f"{UMAP_POSITIONS_URL}: {e}") from e
    ids = np.frombuffer(
        id_column.buffers()[1],
        dtype="S32",
        count=len(id_column),
        offset=id_column.offset * 32,
    )
    order = np.argsort(ids)
    return MapPositions(ids=ids[order], xy=xy[order])


def get_positions() -> MapPositions:
    """Return the map positions, downloading them on the first call.

    They are kept for the life of the process. A failed download is not
    remembered, so the next call tries again.

    Raises:
        PositionsUnavailable: If the positions cannot be downloaded or read.
    """
    global _positions
    if _positions is None:
        with _lock:
            if _positions is None:
                _positions = _download_positions()
                # Arrow keeps freed memory for reuse, but bedhost reads this
                # file only once. This (and use_threads=False) saves about 40 MB.
                pa.default_memory_pool().release_unused()
                _LOGGER.info(f"Loaded {len(_positions.ids)} UMAP positions")
    return _positions


def place(positions: MapPositions, neighbour_ids: Sequence[str]) -> Placement:
    """Place a file with these neighbours on the map.

    Uses the nearest ``NEIGHBOURS_USED`` that are on the map. The neighbour with
    the most others within ``GROUP_RADIUS`` (the nearer one on a tie) defines the
    group, and the answer is the group's median. A median of all of them could
    land in the empty space between two groups.

    Args:
        positions: The published map positions.
        neighbour_ids: BED ids of the neighbours, nearest first. Those not on
            the map are skipped.

    Raises:
        TooFewNeighbours: If fewer than ``MIN_NEIGHBOURS`` are on the map.
    """
    wanted = np.array(neighbour_ids, dtype="S32")
    rows = np.searchsorted(positions.ids, wanted)
    rows = np.minimum(rows, len(positions.ids) - 1)
    rows = rows[positions.ids[rows] == wanted][:NEIGHBOURS_USED]
    if len(rows) < MIN_NEIGHBOURS:
        raise TooFewNeighbours(
            f"{len(rows)} of {len(wanted)} neighbours are on the map, "
            f"need {MIN_NEIGHBOURS}"
        )
    xy = positions.xy[rows]
    distances = np.linalg.norm(xy[:, None] - xy[None], axis=2)
    close = distances < GROUP_RADIUS
    group = close[int(np.argmax(close.sum(axis=1)))]
    return Placement(point=np.median(xy[group], axis=0), matches=xy, group=group)


def cloud_width(placement: Placement) -> float:
    """Width (sigma, in map units) of each Gaussian in the website's cloud.

    Matches that sit close together give a tight cloud. See ``CLOUD_WIDTH_PER_SPREAD``.
    """
    spread = np.median(
        np.linalg.norm(placement.matches[placement.group] - placement.point, axis=1)
    )
    return max(CLOUD_MIN_WIDTH, CLOUD_WIDTH_PER_SPREAD * float(spread))
