"""What a vision pipeline and its host agree on.

This module needs only pydantic and numpy, so a pipeline wheel can depend on it without pulling in
anything that runs or displays pipelines.
"""

from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, Protocol, Self

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator, model_validator

CONTRACT_MAJOR = 0
"""The contract version this package implements. Major 0 may still change in any release."""

type Point = tuple[FiniteFloat, FiniteFloat]
type Row = tuple[FiniteFloat, FiniteFloat, FiniteFloat]
type Homography = tuple[Row, Row, Row]
type Name = Annotated[str, Field(min_length=1)]
type ShowStage = Callable[[str, NDArray[np.uint8] | NDArray[np.bool_]], None]
"""Takes a stage's name and its image: RGB or grey as uint8, or a mask as bool, of any size."""


@dataclass(frozen=True, eq=False)
class Frame:
    """One captured image. `pixels` is always RGB, uint8, height x width x 3."""

    frame_id: str
    pixels: NDArray[np.uint8]
    captured_at: datetime | None = None
    """When it was captured, with a timezone. None when unknown, as for a saved image."""

    def __post_init__(self) -> None:
        if not self.frame_id:
            raise ValueError("frame_id must not be empty")
        if not isinstance(self.pixels, np.ndarray):
            raise TypeError(f"pixels must be a numpy array, not {type(self.pixels).__name__}")
        if self.pixels.dtype != np.uint8:
            raise ValueError(f"pixels must be uint8, not {self.pixels.dtype}")
        if self.pixels.ndim != 3 or self.pixels.shape[2] != 3 or 0 in self.pixels.shape:
            raise ValueError(f"pixels must be a non-empty HxWx3 array, not {self.pixels.shape}")
        if self.captured_at is not None and self.captured_at.utcoffset() is None:
            raise ValueError("captured_at must have a timezone")
        # A read-only view: a pipeline can't change the frame that others also read.
        view = self.pixels.view()
        view.flags.writeable = False
        object.__setattr__(self, "pixels", view)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Space(_Model):
    """A named plane in the scene. `to_image` maps its points to image pixels."""

    name: Name
    to_image: Homography

    @field_validator("to_image")
    @classmethod
    def _invertible(cls, value: Homography) -> Homography:
        if np.linalg.matrix_rank(np.array(value)) < 3:
            raise ValueError("to_image must be invertible")
        return value


class Observation(_Model):
    """One thing a pipeline saw. `label` is None when the pipeline abstains from naming it."""

    key: Name
    kind: Name
    label: str | None
    score: Annotated[float, Field(ge=0, le=1)] | None = None
    """How sure the pipeline is, or None when it has no measure of that."""
    polygon: tuple[Point, ...] = ()
    """The outline, as (x, y) in image pixels. Empty when there is none, as for a whole frame."""
    data: dict[str, Any] = Field(default_factory=dict)
    """Pipeline-specific detail, matching the pipeline's `data_model`."""

    @field_validator("polygon")
    @classmethod
    def _an_outline_or_nothing(cls, value: tuple[Point, ...]) -> tuple[Point, ...]:
        if 0 < len(value) < 3:
            raise ValueError("polygon must be empty or have at least 3 points")
        return value


class Refusal(_Model):
    """Why a pipeline would not read a frame: a stable `code` and a `detail` for people."""

    code: Name
    detail: str


class Result(_Model):
    """What a session made of one frame."""

    frame_id: Name
    status: Literal["ok", "refused"]
    spaces: tuple[Space, ...] = ()
    observations: tuple[Observation, ...] = ()
    refusal: Refusal | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.status == "refused") != (self.refusal is not None):
            raise ValueError('a refusal is required when status is "refused", and only then')
        _require_unique("space name", [space.name for space in self.spaces])
        _require_unique("observation key", [seen.key for seen in self.observations])
        return self


def _require_unique(what: str, values: list[str]) -> None:
    repeated = sorted(value for value, count in Counter(values).items() if count > 1)
    if repeated:
        raise ValueError(f"repeated {what}: {', '.join(repeated)}")


class Session(Protocol):
    """A running pipeline. It may keep perception state, such as camera calibration, between frames.

    It never keeps application state: what the observations mean over time is the caller's business.
    """

    def process(self, frame: Frame) -> Result: ...

    def close(self) -> None: ...


class RevisingSession(Session, Protocol):
    """A session that may read an earlier frame differently once it has seen later ones.

    Optional: a host looks for `finish` on the session, and a session without it is run as usual.
    """

    def finish(self) -> Sequence[Result]:
        """Return a new result for each earlier frame that is now read differently.

        A host calls this at most once, after the last frame, and then only `close`. Each result
        replaces, as a whole, the one returned for the same `frame_id`. A frame left out keeps its
        first result. A frame that `process` never returned a result for can't be given one.

        A host that has no last frame may never call this, so each result from `process` must be
        usable on its own. A session that keeps pixels for later must copy them, and should keep a
        bounded number.
        """
        ...


class Pipeline(Protocol):
    """What a `vision.pipelines` entry point must name: an object, not a class."""

    @property
    def contract(self) -> int:
        """The contract major it was written for."""
        ...

    @property
    def labels(self) -> Collection[str]:
        """Every label its observations may carry."""
        ...

    @property
    def data_model(self) -> type[BaseModel]:
        """The shape of `Observation.data`."""
        ...

    @property
    def config_model(self) -> type[BaseModel]:
        """The shape of the config that `open` takes."""
        ...

    # Any: each pipeline takes its own config_model, which a shared parameter type can't express.
    def open(self, config: Any = None) -> Session:
        """Start a session. `config` is a `config_model` instance, or None for the defaults."""
        ...


class StagedSession(Session, Protocol):
    """A session that can also show the images it works from. Optional, with `StagedPipeline`."""

    def process_stages(self, frame: Frame, show: ShowStage) -> Result:
        """Do what `process` does, and call `show` with the image of each stage it reaches.

        A host calls this in place of `process` when it wants the images. The host copies each
        image at once, so the pipeline may go on to change it.
        """
        ...


class StagedPipeline(Pipeline, Protocol):
    """A pipeline whose sessions are `StagedSession`s. A pipeline with no stages leaves this out."""

    @property
    def stages(self) -> Sequence[str]:
        """The name of every stage, in order. A frame may stop before reaching them all."""
        ...
