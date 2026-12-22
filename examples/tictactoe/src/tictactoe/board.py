"""The tictactoe-board pipeline: where the board is, and its nine cells."""

from collections.abc import Collection
from typing import ClassVar

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from tictactoe.pixels import Mask, foreground, longest_run, runs
from vision_workbench.contracts import (
    CONTRACT_MAJOR,
    Frame,
    Observation,
    Refusal,
    Result,
    ShowStage,
    Space,
)

MIN_SIDE = 30
"""The smallest board it looks for, in pixels."""


class CellData(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    row: int = Field(ge=0, le=2)
    column: int = Field(ge=0, le=2)


class NoConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BoardPipeline:
    contract: ClassVar[int] = CONTRACT_MAJOR
    stages: ClassVar[tuple[str, ...]] = ("foreground", "lines")
    labels: ClassVar[Collection[str]] = ("cell",)
    data_model: ClassVar[type[BaseModel]] = CellData
    config_model: ClassVar[type[BaseModel]] = NoConfig

    def open(self, config: NoConfig | None = None) -> "_Session":
        return _Session()


class _Session:
    def process(self, frame: Frame) -> Result:
        return self.process_stages(frame, None)

    def process_stages(self, frame: Frame, show: ShowStage | None) -> Result:
        mask = foreground(frame.pixels)
        if mask is None:
            return _refuse(frame, "no_background", "the border is not one plain colour")
        if show:
            show("foreground", mask)
        board = _find_board(mask, show)
        if board is None:
            return _refuse(frame, "no_board", "no two pairs of crossing lines that make a board")
        left, top, right, bottom = board
        width, height = (right - left) / 3, (bottom - top) / 3
        cells = tuple(
            Observation(
                key=f"cell:{row},{column}",
                kind="cell",
                label="cell",
                polygon=tuple(
                    (left + width * (column + x), top + height * (row + y))
                    for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))
                ),
                data=CellData(row=row, column=column).model_dump(),
            )
            for row, column in np.ndindex(3, 3)
        )
        # One unit is one cell, so a point's whole parts are its column and row.
        space = Space(name="board", to_image=((width, 0, left), (0, height, top), (0, 0, 1)))
        return Result(frame_id=frame.frame_id, status="ok", spaces=(space,), observations=cells)

    def close(self) -> None:
        pass


def _find_board(mask: Mask, show: ShowStage | None) -> tuple[int, int, int, int] | None:
    """The board as (left, top, right, bottom), if the longest lines in the image make one."""
    across, down = _line_pair(mask), _line_pair(mask.T)
    if across is None or down is None:
        return None
    (left, right), rows = across
    (top, bottom), columns = down
    if show:  # only now, so that nothing is drawn unless someone wants to see it
        lines = np.zeros(mask.shape, np.bool_)
        for row in rows:
            lines[int(row), left:right] = True
        for column in columns:
            lines[top:bottom, int(column)] = True
        show("lines", lines)
    if not (_at_thirds(rows, top, bottom) and _at_thirds(columns, left, right)):
        return None
    return left, top, right, bottom


def _line_pair(mask: Mask) -> tuple[tuple[int, int], list[float]] | None:
    """Where the two longest horizontal lines start and stop, and the middle of each.

    None unless there are exactly two, one above the other.
    """
    spans = np.array([longest_run(row) for row in mask])
    lengths = spans[:, 1] - spans[:, 0]
    if lengths.max() < MIN_SIDE:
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


def _refuse(frame: Frame, code: str, detail: str) -> Result:
    return Result(
        frame_id=frame.frame_id, status="refused", refusal=Refusal(code=code, detail=detail)
    )


pipeline = BoardPipeline()
