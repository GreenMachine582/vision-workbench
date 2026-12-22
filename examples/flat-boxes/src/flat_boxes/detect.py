"""Find flat-coloured boxes in an RGB image. Pure numpy; knows nothing about the contract."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

type Color = tuple[int, int, int]

MAX_COLORS = 64


@dataclass(frozen=True)
class Box:
    color: Color
    top: int
    left: int
    bottom: int  # exclusive
    right: int  # exclusive
    filled: int  # pixels of `color` inside the box

    @property
    def area(self) -> int:
        return (self.bottom - self.top) * (self.right - self.left)


def count_colors(pixels: NDArray[np.uint8]) -> int:
    return len(np.unique(pixels.reshape(-1, 3), axis=0))


def border_color(pixels: NDArray[np.uint8]) -> Color | None:
    """The colour of every border pixel, or None if they differ."""
    border = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]])
    if (border != border[0]).any():
        return None
    return _color(border[0])


def find_boxes(pixels: NDArray[np.uint8], background: Color) -> list[Box]:
    """Every box of non-background colour, in reading order (top, then left)."""
    boxes: list[Box] = []
    for color in np.unique(pixels.reshape(-1, 3), axis=0):
        if _color(color) == background:
            continue
        mask: NDArray[np.bool_] = (pixels == color).all(axis=2)
        for top, left, bottom, right in _cut(mask, 0, 0):
            filled = int(mask[top:bottom, left:right].sum())
            boxes.append(Box(_color(color), top, left, bottom, right, filled))
    return sorted(boxes, key=lambda box: (box.top, box.left))


def _cut(mask: NDArray[np.bool_], top: int, left: int) -> list[tuple[int, int, int, int]]:
    """Split `mask` at empty rows, then at empty columns, until each part is one blob.

    Returns (top, left, bottom, right) for each part, in image coordinates.
    """
    row_runs = _runs(mask.any(axis=1))
    if len(row_runs) > 1:
        return [part for a, b in row_runs for part in _cut(mask[a:b], top + a, left)]
    col_runs = _runs(mask.any(axis=0))
    if len(col_runs) > 1:
        return [part for a, b in col_runs for part in _cut(mask[:, a:b], top, left + a)]
    if not row_runs:
        return []
    (r0, r1), (c0, c1) = row_runs[0], col_runs[0]
    return [(top + r0, left + c0, top + r1, left + c1)]


def _runs(present: NDArray[np.bool_]) -> list[tuple[int, int]]:
    """The [start, stop) ranges of consecutive True values."""
    indices = np.flatnonzero(present)
    groups = np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1)
    return [(int(g[0]), int(g[-1]) + 1) for g in groups if g.size]


def _color(values: NDArray[np.uint8]) -> Color:
    return int(values[0]), int(values[1]), int(values[2])
