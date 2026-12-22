"""The flat-boxes pipeline: what a `vision.pipelines` entry point has to provide."""

from collections.abc import Collection
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from flat_boxes.detect import MAX_COLORS, Color, border_color, count_colors, find_boxes
from vision_workbench.contracts import (
    CONTRACT_MAJOR,
    Frame,
    Observation,
    Refusal,
    Result,
    Space,
)

COLOR_LABELS: dict[Color, str] = {(255, 0, 0): "red", (0, 255, 0): "green", (0, 0, 255): "blue"}


class BoxData(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    color: tuple[int, int, int]
    width: int
    height: int


class BoxConfig(BaseModel):
    """Which filled areas count as boxes."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    min_area: int = Field(default=16, ge=1)
    """Boxes with fewer filled pixels than this are ignored."""


class FlatBoxes:
    contract: ClassVar[int] = CONTRACT_MAJOR
    labels: ClassVar[Collection[str]] = tuple(COLOR_LABELS.values())
    data_model: ClassVar[type[BaseModel]] = BoxData
    config_model: ClassVar[type[BaseModel]] = BoxConfig

    def open(self, config: BoxConfig | None = None) -> "_Session":
        return _Session(config or BoxConfig())


class _Session:
    def __init__(self, config: BoxConfig) -> None:
        self._config = config
        self._background: Color | None = None  # perception state: set by the first readable frame
        self._closed = False

    def process(self, frame: Frame) -> Result:
        if self._closed:
            raise RuntimeError("the session is closed")
        pixels = frame.pixels
        if count_colors(pixels) > MAX_COLORS:
            return _refuse(frame, "not_flat", f"more than {MAX_COLORS} distinct colours")
        if self._background is None:
            self._background = border_color(pixels)
            if self._background is None:
                return _refuse(frame, "no_background", "the border is not one colour")

        height, width = pixels.shape[:2]
        observations = tuple(
            Observation(
                key=f"box-{index}",
                kind="box",
                label=COLOR_LABELS[box.color] if box.color in COLOR_LABELS else None,  # noqa: SIM401
                score=box.filled / box.area,
                polygon=(
                    (box.left, box.top),
                    (box.right, box.top),
                    (box.right, box.bottom),
                    (box.left, box.bottom),
                ),
                data=BoxData(
                    color=box.color, width=box.right - box.left, height=box.bottom - box.top
                ).model_dump(),
            )
            for index, box in enumerate(
                b for b in find_boxes(pixels, self._background) if b.filled >= self._config.min_area
            )
        )
        space = Space(name="frame", to_image=((width, 0, 0), (0, height, 0), (0, 0, 1)))
        return Result(
            frame_id=frame.frame_id, status="ok", spaces=(space,), observations=observations
        )

    def close(self) -> None:
        self._closed = True


def _refuse(frame: Frame, code: str, detail: str) -> Result:
    return Result(
        frame_id=frame.frame_id, status="refused", refusal=Refusal(code=code, detail=detail)
    )


pipeline = FlatBoxes()
