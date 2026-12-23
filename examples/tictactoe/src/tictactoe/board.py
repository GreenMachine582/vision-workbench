"""The tictactoe-board pipeline: where the board is, and its nine cells."""

import numpy as np

from vision_workbench.authoring import (
    Image,
    Mask,
    Reading,
    Refuse,
    Show,
    foreground,
    grid,
    longest_run,
    runs,
    setting,
)

LABELS = ["cell"]


def run(
    image: Image,
    show: Show,
    min_side: int = setting(
        30, low=3, help="Boards with sides shorter than this many pixels are ignored."
    ),
) -> Reading:
    mask = foreground(image)
    if mask is None:
        raise Refuse("no_background", "the border is not one plain colour")
    show("foreground", mask)
    board = _find_board(mask, min_side, show)
    if board is None:
        raise Refuse("no_board", "no two pairs of crossing lines that make a board")
    return grid("board", board, rows=3, columns=3, label="cell")


def _find_board(mask: Mask, min_side: int, show: Show) -> tuple[int, int, int, int] | None:
    """The board as (left, top, right, bottom), if the longest lines in the image make one."""
    across, down = _line_pair(mask, min_side), _line_pair(mask.T, min_side)
    if across is None or down is None:
        return None
    (left, right), rows = across
    (top, bottom), columns = down

    def lines() -> Mask:  # only drawn when someone wants to see it
        drawn = np.zeros(mask.shape, np.bool_)
        for row in rows:
            drawn[int(row), left:right] = True
        for column in columns:
            drawn[top:bottom, int(column)] = True
        return drawn

    show("lines", lines)
    if not (_at_thirds(rows, top, bottom) and _at_thirds(columns, left, right)):
        return None
    return left, top, right, bottom


def _line_pair(mask: Mask, min_side: int) -> tuple[tuple[int, int], list[float]] | None:
    """Where the two longest horizontal lines start and stop, and the middle of each.

    None unless there are exactly two, one above the other.
    """
    spans = np.array([longest_run(row) for row in mask])
    lengths = spans[:, 1] - spans[:, 0]
    if lengths.max() < min_side:
        return None
    long = lengths > 0.9 * lengths.max()
    lines = runs(long)
    start, stop = np.median(spans[long], axis=0)
    if len(lines) != 2 or (np.abs(spans[long] - (start, stop)) > 2).any():
        return None
    return (int(start), int(stop)), [(first + last) / 2 for first, last in lines]


def _at_thirds(middles: list[float], start: int, stop: int) -> bool:
    side = stop - start
    return all(
        abs(middle - (start + side * third / 3)) <= 1 + 0.03 * side
        for third, middle in enumerate(middles, 1)
    )
