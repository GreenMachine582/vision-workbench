"""Made-up data for the app's pages: two pipelines that read drawn tic-tac-toe boards.

The results are real contract objects, so the components take what a pipeline would give them.
The drawings, stages, scores and source code are invented. Nothing outside this module,
`sample_code.py` and `pages/` knows about the game.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vision_workbench.app import sample_code
from vision_workbench.contracts import Observation, Refusal, Result

SIZE = (480, 360)
BOARD = (90, 30, 300)  # left, top, side
FRAMES: dict[str, dict[tuple[int, int], str] | None] = {  # the marks drawn, or None for no board
    "game-001": {(0, 0): "x", (0, 2): "o", (1, 1): "x", (2, 0): "o", (2, 2): "?"},
    "game-002": None,
    "game-003": {(0, 0): "o", (1, 1): "x"},
}

_CELL = BOARD[2] // 3


def _corners(row: int, column: int, inset: int) -> tuple[tuple[float, float], ...]:
    left, top = BOARD[0] + column * _CELL + inset, BOARD[1] + row * _CELL + inset
    side = _CELL - 2 * inset
    return ((left, top), (left + side, top), (left + side, top + side), (left, top + side))


def _board(frame_id: str) -> Result:
    if FRAMES[frame_id] is None:
        refusal = Refusal(code="board-not-found", detail="No two pairs of lines cross.")
        return Result(frame_id=frame_id, status="refused", refusal=refusal)
    cells = tuple(
        Observation(
            key=f"cell:{row},{column}",
            kind="cell",
            label="cell",
            score=0.99,
            polygon=_corners(row, column, 4),
            data={"row": row, "column": column},
        )
        for row in range(3)
        for column in range(3)
    )
    whole = Observation(key="board", kind="board", label=None, data={"cells": len(cells)})
    return Result(frame_id=frame_id, status="ok", observations=(*cells, whole))


def _pieces(frame_id: str) -> Result:
    seen = tuple(
        Observation(
            key=f"piece:{row},{column}",
            kind="piece",
            label=None if mark == "?" else mark,
            score=0.41 if mark == "?" else 0.93,
            polygon=_corners(row, column, 20),
        )
        for (row, column), mark in (FRAMES[frame_id] or {}).items()
    )
    return Result(frame_id=frame_id, status="ok", observations=seen)


class Polarity(StrEnum):
    AUTO = "auto"
    DARK_ON_LIGHT = "dark-on-light"
    LIGHT_ON_DARK = "light-on-dark"


class BoardConfig(BaseModel):
    """A pipeline with no settings."""

    model_config = ConfigDict(extra="forbid")


class PiecesConfig(BaseModel):
    """A config with one setting for each kind of control."""

    model_config = ConfigDict(extra="forbid")

    threshold: float = Field(0.6, ge=0, le=1, description="Below this, a piece is not named.")
    min_side: int = Field(30, ge=1, description="The smallest board to look for, in pixels.")
    polarity: Polarity = Field(Polarity.AUTO, description="Which of ink and paper is darker.")
    denoise: bool = Field(True, description="Smooth the image first.")
    name_prefix: str = Field("piece", min_length=1)
    crop: list[int] = Field([0, 0, 480, 360], description="Left, top, right, bottom.")

    @model_validator(mode="after")
    def _crop_has_area(self) -> "PiecesConfig":
        if len(self.crop) != 4 or self.crop[0] >= self.crop[2] or self.crop[1] >= self.crop[3]:
            raise ValueError("crop needs left < right and top < bottom")
        return self


OUTCOMES = ("correct", "wrong", "missed", "extra", "abstained")


@dataclass(frozen=True)
class Evaluation:
    scores: tuple[tuple[str, str, tuple[int, ...]], ...]  # split, label, a count for each outcome
    mistakes: tuple[tuple[str, str, str | None, str | None, str], ...]
    """Frame, observation, expected, got, outcome."""
    refused: int
    unreviewed: int


@dataclass(frozen=True)
class SamplePipeline:
    name: str
    package: str
    version: str
    summary: str
    labels: tuple[str, ...]
    config: type[BaseModel]
    results: Mapping[str, Result]
    files: Mapping[str, str]
    """Each source file's name and text."""
    stages: tuple[tuple[str, str, str, str], ...] = ()
    """Name, title, note, and how the sample board is drawn."""
    evaluation: Evaluation | None = field(default=None)


_PIPELINES = (
    SamplePipeline(
        name="tictactoe-board",
        package="tictactoe",
        version="0.1.0",
        summary="Where the board is, and its nine cells.",
        labels=("cell",),
        config=BoardConfig,
        results={frame: _board(frame) for frame in FRAMES},
        files=sample_code.BOARD_FILES,
        stages=(
            ("gray", "Grey", "The frame without colour.", "gray"),
            ("ink", "Foreground", "Pixels that differ from the background.", "ink"),
            ("lines", "Board lines", "The two pairs of lines that make the board.", "lines"),
            ("cells", "Cells", "The nine squares between them.", "lines"),
        ),
    ),
    SamplePipeline(
        name="tictactoe-pieces",
        package="tictactoe",
        version="0.1.0",
        summary="Each X and O, or an abstention when it can't tell.",
        labels=("o", "x"),
        config=PiecesConfig,
        results={frame: _pieces(frame) for frame in FRAMES},
        files=sample_code.PIECES_FILES,
        evaluation=Evaluation(
            scores=(
                ("test", "o", (38, 2, 1, 0, 3)),
                ("test", "x", (41, 0, 0, 1, 1)),
                ("train", "o", (160, 1, 2, 0, 4)),
                ("train", "x", (172, 0, 1, 0, 2)),
            ),
            mistakes=(
                ("game-001", "piece:2,2", "o", None, "abstained"),
                ("game-014", "piece:0,1", "o", "x", "wrong"),
                ("game-022", "piece:1,2", "x", None, "missed"),
                ("game-031", "piece:2,1", None, "x", "extra"),
            ),
            refused=2,
            unreviewed=5,
        ),
    ),
)

PIPELINES = {pipeline.name: pipeline for pipeline in _PIPELINES}
