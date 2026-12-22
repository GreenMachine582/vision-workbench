"""The tictactoe-pieces pipeline: every X and O, wherever it is. It knows nothing of the board."""

from collections.abc import Collection
from typing import ClassVar

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from tictactoe.pixels import Mask, foreground, longest_run, runs
from vision_workbench.contracts import (
    CONTRACT_MAJOR,
    Frame,
    Observation,
    Refusal,
    Result,
    ShowStage,
)


class NoData(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PiecesConfig(BaseModel):
    """What counts as a piece, and how sure to be before naming one."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    min_size: int = Field(default=8, ge=3)
    """Shapes narrower or lower than this many pixels are ignored."""
    min_score: float = Field(default=0.6, ge=0, le=1)
    """Below this, the piece is reported with no label."""


class PiecesPipeline:
    contract: ClassVar[int] = CONTRACT_MAJOR
    stages: ClassVar[tuple[str, ...]] = ("foreground", "shapes")
    labels: ClassVar[Collection[str]] = ("X", "O")
    data_model: ClassVar[type[BaseModel]] = NoData
    config_model: ClassVar[type[BaseModel]] = PiecesConfig

    def open(self, config: PiecesConfig | None = None) -> "_Session":
        return _Session(config or PiecesConfig())


class _Session:
    def __init__(self, config: PiecesConfig) -> None:
        self._config = config

    def process(self, frame: Frame) -> Result:
        return self.process_stages(frame, None)

    def process_stages(self, frame: Frame, show: ShowStage | None) -> Result:
        mask = foreground(frame.pixels)
        if mask is None:
            refusal = Refusal(code="no_background", detail="the border is not one plain colour")
            return Result(frame_id=frame.frame_id, status="refused", refusal=refusal)
        if show:
            show("foreground", mask)
        kept = np.zeros(mask.shape, np.bool_) if show else None
        seen: list[Observation] = []
        for left, top, shape in _shapes(mask):
            height, width = shape.shape
            if min(height, width) < self._config.min_size or _is_ruled(shape):
                continue
            if kept is not None:
                kept[top : top + height, left : left + width] |= shape
            scores = _scores(shape)
            label = max(scores, key=lambda mark: scores[mark])
            seen.append(
                Observation(
                    key=f"piece-{len(seen)}",
                    kind="piece",
                    label=label if scores[label] >= self._config.min_score else None,
                    score=scores[label],
                    polygon=(
                        (left, top),
                        (left + width, top),
                        (left + width, top + height),
                        (left, top + height),
                    ),
                )
            )
        if show and kept is not None:
            show("shapes", kept)
        return Result(frame_id=frame.frame_id, status="ok", observations=tuple(seen))

    def close(self) -> None:
        pass


def _shapes(mask: Mask) -> list[tuple[int, int, Mask]]:
    """Each group of touching pixels as (left, top, its own pixels), in reading order."""
    parts: list[tuple[int, int, int]] = []  # each run of pixels, as (row, start, stop)
    parent: list[int] = []  # another run of the same group, or itself

    def root(part: int) -> int:
        while parent[part] != part:
            part = parent[part]
        return part

    above = range(0)
    for row, present in enumerate(mask):
        first = len(parts)
        for start, stop in runs(present):
            parent.append(len(parts))
            for other in above:
                if parts[other][1] <= stop and start <= parts[other][2]:  # corners touch too
                    parent[root(other)] = root(len(parts))
            parts.append((row, start, stop))
        above = range(first, len(parts))

    groups: dict[int, list[tuple[int, int, int]]] = {}
    for index, part in enumerate(parts):
        groups.setdefault(root(index), []).append(part)
    shapes = []
    for group in groups.values():
        rows, starts, stops = zip(*group, strict=True)
        left, top = min(starts), min(rows)
        shape = np.zeros((max(rows) + 1 - top, max(stops) - left), np.bool_)
        for row, start, stop in group:
            shape[row - top, start - left : stop - left] = True
        shapes.append((left, top, shape))
    return sorted(shapes, key=lambda found: (found[1], found[0]))


def _is_ruled(shape: Mask) -> bool:
    """Whether it is made of thin, straight lines along the image's edges, as a grid is."""
    height, width = shape.shape
    if max(height, width) > 2 * min(height, width):
        return True
    start, stop = longest_run(shape[shape.sum(axis=1).argmax()])
    return bool(shape.mean() < 0.3 and stop - start > 0.9 * width)


def _scores(shape: Mask) -> dict[str, float]:
    """How well a shape matches an X and an O that fill the same box with the same number of pixels.

    1 is a perfect match, and 0 is no better than chance.
    """
    height, width = shape.shape
    v = np.abs((np.arange(height) + 0.5) * 2 / height - 1)[:, None]
    u = np.abs((np.arange(width) + 0.5) * 2 / width - 1)[None, :]
    off_diagonal = np.abs(u - v)
    radius = np.hypot(u, v)
    from_ring = np.abs(radius - radius[shape].mean())
    return {
        "X": _match(shape, np.where(off_diagonal <= 0.6, off_diagonal, np.inf)),
        "O": _match(shape, np.where(radius >= 0.5, from_ring, np.inf)),
    }


def _match(shape: Mask, distance: NDArray[np.float64]) -> float:
    """Compare a shape with the same number of pixels taken in order of `distance`."""
    count = int(shape.sum())
    if count == shape.size:
        return 0.0
    nearest = np.argsort(distance, axis=None, kind="stable")[:count]
    ideal = nearest[np.isfinite(distance.flat[nearest])]
    share, chance = shape.flat[ideal].sum() / count, count / shape.size
    return float(np.clip((share - chance) / (1 - chance), 0, 1))


pipeline = PiecesPipeline()
