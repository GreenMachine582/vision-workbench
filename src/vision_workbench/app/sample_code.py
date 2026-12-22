"""Source text for the code pages: what a new pipeline starts from, and two made-up ones.

It is only ever shown and checked for syntax, never imported or run.
"""

NEW_PIPELINE = '''"""A new pipeline. It sees nothing yet."""

from pydantic import BaseModel

from vision_workbench.contracts import CONTRACT_MAJOR, Frame, Result


class Config(BaseModel):
    """Its settings. Each field becomes a control on the Config tab."""


class Data(BaseModel):
    """What each observation carries in `data`."""


class Session:
    def __init__(self, config: Config) -> None:
        self.config = config

    def process(self, frame: Frame) -> Result:
        return Result(frame_id=frame.frame_id, status="ok", observations=())

    def close(self) -> None:
        pass


class Pipeline:
    contract = CONTRACT_MAJOR
    labels = ("thing",)
    data_model = Data
    config_model = Config

    def open(self, config: Config | None = None) -> Session:
        return Session(config or Config())


pipeline = Pipeline()
'''

_PIXELS = '''"""What both pipelines share."""

import numpy as np
from numpy.typing import NDArray


def foreground(pixels: NDArray[np.uint8]) -> NDArray[np.bool_]:
    """The pixels that differ from the frame's border."""
    gray = pixels.mean(axis=2)
    return np.abs(gray - np.median(gray[0])) > 64
'''

BOARD_FILES = {
    "board.py": '''"""Where the board is, and its nine cells."""

from vision_workbench.contracts import Frame, Refusal, Result

from .pixels import foreground

MIN_SIDE = 30


class Session:
    def process(self, frame: Frame) -> Result:
        mask = foreground(frame.pixels)
        if min(mask.shape) < MIN_SIDE or not mask.any():
            refusal = Refusal(code="board-not-found", detail="No lines.")
            return Result(frame_id=frame.frame_id, status="refused", refusal=refusal)
        return Result(frame_id=frame.frame_id, status="ok")
''',
    "pixels.py": _PIXELS,
}

PIECES_FILES = {
    "pieces.py": '''"""Each X and O, or an abstention when it can't tell."""

from vision_workbench.contracts import Frame, Result

from .pixels import foreground


class Session:
    def __init__(self, threshold: float = 0.6) -> None:
        self.threshold = threshold

    def process(self, frame: Frame) -> Result:
        mask = foreground(frame.pixels)
        return Result(frame_id=frame.frame_id, status="ok")
''',
    "pixels.py": _PIXELS,
}
