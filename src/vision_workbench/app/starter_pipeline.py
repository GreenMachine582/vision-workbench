"""Finds one thing in a frame.

This starts as the smallest pipeline that does something: it puts a box round everything that isn't
the colour of the top-left pixel. Replace `find` with your own, and list your labels in `LABELS`.
"""

from collections.abc import Collection
from typing import ClassVar

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from vision_workbench.contracts import CONTRACT_MAJOR, Frame, Observation, Result

LABELS = ("target",)


def find(pixels: NDArray[np.uint8], tolerance: int) -> tuple[int, int, int, int] | None:
    """The left, top, right and bottom of what differs from the top-left pixel, if anything does."""
    difference = np.abs(pixels.astype(int) - pixels[0, 0].astype(int))
    mask = difference.max(axis=2) > tolerance
    if not mask.any():
        return None
    columns = np.flatnonzero(mask.any(axis=0))
    rows = np.flatnonzero(mask.any(axis=1))
    return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


class Data(BaseModel):
    """What each observation carries besides its outline."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Config(BaseModel):
    """The settings that the app shows as a form."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    tolerance: int = Field(default=30, ge=0, le=255)
    """How far a pixel's colour must be from the top-left one's to count."""


class Pipeline:
    contract: ClassVar[int] = CONTRACT_MAJOR
    labels: ClassVar[Collection[str]] = LABELS
    data_model: ClassVar[type[BaseModel]] = Data
    config_model: ClassVar[type[BaseModel]] = Config

    def open(self, config: Config | None = None) -> "Session":
        return Session(config or Config())


class Session:
    def __init__(self, config: Config) -> None:
        self.config = config

    def process(self, frame: Frame) -> Result:
        box = find(frame.pixels, self.config.tolerance)
        if box is None:
            return Result(frame_id=frame.frame_id, status="ok")
        left, top, right, bottom = box
        seen = Observation(
            key="target",
            kind="target",
            label="target",
            polygon=((left, top), (right, top), (right, bottom), (left, bottom)),
        )
        return Result(frame_id=frame.frame_id, status="ok", observations=(seen,))

    def close(self) -> None:
        pass


pipeline = Pipeline()
