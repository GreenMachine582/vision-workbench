"""Made-up data for the component pages: a drawn tic-tac-toe board, and results about it.

The results are real contract objects, so the components take what a pipeline would give them.
The drawings, stages and scores are invented. Nothing outside this module and `pages/` knows
about the game.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vision_workbench.contracts import Observation, Refusal, Result

SIZE = (480, 360)
LABELS = ("cell", "o", "x")
BOARD = (90, 30, 300)  # left, top, side
MARKS = {(0, 0): "x", (0, 2): "o", (1, 1): "x", (2, 0): "o", (2, 2): "?"}

_CELL = BOARD[2] // 3


def _corners(row: int, column: int, inset: int) -> tuple[tuple[float, float], ...]:
    left, top = BOARD[0] + column * _CELL + inset, BOARD[1] + row * _CELL + inset
    side = _CELL - 2 * inset
    return ((left, top), (left + side, top), (left + side, top + side), (left, top + side))


def _results() -> dict[str, Result]:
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
    pieces = tuple(
        Observation(
            key=f"piece:{row},{column}",
            kind="piece",
            label=None if mark == "?" else mark,
            score=0.41 if mark == "?" else 0.93,
            polygon=_corners(row, column, 20),
        )
        for (row, column), mark in MARKS.items()
    )
    whole = Observation(key="board", kind="board", label=None, data={"pieces": len(pieces)})
    return {
        "game-001": Result(frame_id="game-001", status="ok", observations=(*cells, *pieces, whole)),
        "game-002": Result(
            frame_id="game-002",
            status="refused",
            refusal=Refusal(code="board-not-found", detail="No two pairs of lines cross."),
        ),
        "game-003": Result(frame_id="game-003", status="ok"),
    }


RESULTS = _results()


class Polarity(StrEnum):
    AUTO = "auto"
    DARK_ON_LIGHT = "dark-on-light"
    LIGHT_ON_DARK = "light-on-dark"


class SampleConfig(BaseModel):
    """A config with one setting for each kind of control."""

    model_config = ConfigDict(extra="forbid")

    threshold: float = Field(0.6, ge=0, le=1, description="Below this, a piece is not named.")
    min_side: int = Field(30, ge=1, description="The smallest board to look for, in pixels.")
    polarity: Polarity = Field(Polarity.AUTO, description="Which of ink and paper is darker.")
    denoise: bool = Field(True, description="Smooth the image first.")
    name_prefix: str = Field("piece", min_length=1)
    crop: list[int] = Field([0, 0, 480, 360], description="Left, top, right, bottom.")

    @model_validator(mode="after")
    def _crop_has_area(self) -> "SampleConfig":
        if len(self.crop) != 4 or self.crop[0] >= self.crop[2] or self.crop[1] >= self.crop[3]:
            raise ValueError("crop needs left < right and top < bottom")
        return self


STAGES = (  # name, title, note, how the sample board is drawn
    ("gray", "Grey", "The frame without colour.", "gray"),
    ("ink", "Foreground", "Pixels that differ from the background.", "ink"),
    ("lines", "Board lines", "The two pairs of lines that make the board.", "lines"),
    ("cells", "Cells", "The nine squares between them.", "lines"),
)

OUTCOMES = ("correct", "wrong", "missed", "extra", "abstained")
SCORES = (  # split, label, a count for each outcome
    ("test", "o", (38, 2, 1, 0, 3)),
    ("test", "x", (41, 0, 0, 1, 1)),
    ("train", "o", (160, 1, 2, 0, 4)),
    ("train", "x", (172, 0, 1, 0, 2)),
)
MISTAKES = (  # frame, observation, expected, got, outcome
    ("game-001", "piece:2,2", "o", None, "abstained"),
    ("game-014", "piece:0,1", "o", "x", "wrong"),
    ("game-022", "piece:1,2", "x", None, "missed"),
    ("game-031", "piece:2,1", None, "x", "extra"),
)
FRAMES_REFUSED = 2
FRAMES_UNREVIEWED = 5
