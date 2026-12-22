"""Draw tic-tac-toe images from a seed, with the exact truth. Neither pipeline may import this."""

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

type Kind = Literal["mixed", "empty", "full", "no board"]
type Mark = Literal["X", "O"]
type Cell = tuple[int, int]
"""(row, column), from the top left."""
type Box = tuple[float, float, float, float]
"""(left, top, right, bottom), in image pixels."""


@dataclass(frozen=True)
class Truth:
    board: Box | None
    cells: dict[Cell, Box]
    """All nine, or none when there is no board."""
    pieces: dict[Cell, tuple[Mark, Box]]
    """By where they were put. Without a board, that is where its cells would have been."""


def generate(seed: int, kind: Kind = "mixed") -> tuple[NDArray[np.uint8], Truth]:
    """An RGB image and what is in it. The same arguments always give the same answer.

    "no board" leaves out at least one of the board's four lines, and may keep the pieces.
    """
    rng = np.random.default_rng(seed)
    size = int(rng.integers(28, 71))  # of a cell
    thickness = int(rng.integers(1, size // 10 + 1))
    left, top, right, bottom = (int(margin) for margin in rng.integers(12, 81, 4))
    background = rng.integers(0, 256, 3)
    canvas = np.full((top + 3 * size + bottom, left + 3 * size + right, 3), background, float)

    color = _contrasting(rng, background)
    lines = 4 if kind != "no board" else int(rng.integers(0, 4))
    for line in rng.permutation(4)[:lines]:
        middle = size * (1 + int(line) % 2) - thickness // 2
        across = slice(middle, middle + thickness)
        board = canvas[top : top + 3 * size, left : left + 3 * size]
        board[across if line < 2 else slice(None), across if line >= 2 else slice(None)] = color

    pieces: dict[Cell, tuple[Mark, Box]] = {}
    colors = {"X": _contrasting(rng, background), "O": _contrasting(rng, background)}
    filled = {"empty": 0.0, "full": 1.0}.get(kind, 0.5)
    for row, column in np.ndindex(3, 3):
        if rng.random() >= filled:
            continue
        mark: Mark = "X" if rng.random() < 0.5 else "O"
        room = size / 2 - thickness - 3
        reach = room * rng.uniform(0.6, 1)
        x = left + size * (column + 0.5) + rng.uniform(-1, 1) * (room - reach)
        y = top + size * (row + 0.5) + rng.uniform(-1, 1) * (room - reach)
        _draw(canvas, mark, x, y, reach, reach * rng.uniform(0.16, 0.3), colors[mark])
        pieces[row, column] = (mark, (x - reach, y - reach, x + reach, y + reach))

    canvas += rng.normal(0, rng.uniform(0, 6), canvas.shape)
    pixels = np.clip(np.rint(canvas), 0, 255).astype(np.uint8)
    if kind == "no board":
        return pixels, Truth(None, {}, pieces)
    cells: dict[Cell, Box] = {
        (row, column): (
            left + column * size,
            top + row * size,
            left + (column + 1) * size,
            top + (row + 1) * size,
        )
        for row, column in np.ndindex(3, 3)
    }
    return pixels, Truth((left, top, left + 3 * size, top + 3 * size), cells, pieces)


def _contrasting(rng: np.random.Generator, background: NDArray[np.int64]) -> NDArray[np.int64]:
    while True:
        color = rng.integers(0, 256, 3)
        if np.linalg.norm(color - background) >= 120:
            return color


def _draw(
    canvas: NDArray[np.float64],
    mark: Mark,
    x: float,
    y: float,
    reach: float,
    stroke: float,
    color: NDArray[np.int64],
) -> None:
    """Blend a piece into `canvas`, reaching `reach` pixels from its centre, with smooth edges."""
    rows, columns = np.indices(canvas.shape[:2]) + 0.5
    u, v = np.abs(columns - x), np.abs(rows - y)
    middle = reach - stroke / 2  # of the stroke, at its furthest from the centre
    if mark == "O":
        distance = np.abs(np.hypot(u, v) - middle)
    else:  # by symmetry, one arm from the centre to (middle, middle)
        along = np.clip((u + v) / 2, 0, middle)
        distance = np.hypot(u - along, v - along)
    cover = np.clip(stroke / 2 + 0.5 - distance, 0, 1)[..., None]
    canvas += cover * (color - canvas)
