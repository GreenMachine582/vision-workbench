"""Expected results: what a pipeline said of a dataset's frames, and how to compare it with now."""

import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Self

import numpy as np
from pydantic import BaseModel, ConfigDict, model_validator

from vision_workbench.contracts import Name, Observation, Result, Space


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Recorded(_Model):
    """One frame's result, and the dataset session it was part of."""

    session: Name
    result: Result


class Expected(_Model):
    """The results of one run, in the order the frames were processed."""

    version: Literal[1]
    frames: tuple[Recorded, ...]

    @model_validator(mode="after")
    def _one_result_each(self) -> Self:
        seen: set[str] = set()
        for frame in self.frames:
            if frame.result.frame_id in seen:
                raise ValueError(f"frame {frame.result.frame_id!r} is recorded more than once")
            seen.add(frame.result.frame_id)
        return self


@dataclass(frozen=True)
class Tolerances:
    """How far a number may move before it counts as a difference."""

    score: float = 0.01
    pixels: float = 1.0
    """For each polygon point, and for where a space puts the image's corners."""
    data: float = 1e-6


def differences(
    was: Result, now: Result, size: tuple[int, int], tolerances: Tolerances
) -> Iterator[str]:
    """What changed between two results for a frame of `size`, as (width, height).

    A refusal's `detail` is for people, so only its `code` counts.
    """
    if was.status != now.status:
        yield f"status was {_status(was)}, now {_status(now)}"
        return
    if was.refusal is not None and now.refusal is not None and was.refusal.code != now.refusal.code:
        yield f"refusal code was {was.refusal.code!r}, now {now.refusal.code!r}"

    old_spaces = {space.name: space for space in was.spaces}
    new_spaces = {space.name: space for space in now.spaces}
    for name, old, new in _matched(old_spaces, new_spaces):
        if old is None or new is None:
            yield f"space {name!r}: {'is new' if old is None else 'is gone'}"
            continue
        moved = _moved(old, new, size)
        if moved > tolerances.pixels:
            yield f"space {name!r}: to_image moved by up to {moved:.3g} pixels"

    old_seen = {seen.key: seen for seen in was.observations}
    new_seen = {seen.key: seen for seen in now.observations}
    for key, first, second in _matched(old_seen, new_seen):
        if first is None or second is None:
            yield f"observation {key!r}: {'is new' if first is None else 'is gone'}"
            continue
        for difference in _observation(first, second, tolerances):
            yield f"observation {key!r}: {difference}"


def _status(result: Result) -> str:
    return "ok" if result.refusal is None else f"refused ({result.refusal.code})"


def _matched[T](
    was: Mapping[str, T], now: Mapping[str, T]
) -> Iterator[tuple[str, T | None, T | None]]:
    for name in sorted(was.keys() | now.keys()):
        yield name, was.get(name), now.get(name)


def _moved(was: Space, now: Space, size: tuple[int, int]) -> float:
    """How many pixels the new mapping moves what the old one put at the image's corners."""
    shift = np.array(now.to_image) @ np.linalg.inv(np.array(was.to_image))
    width, height = size
    furthest = 0.0
    for x, y in ((0, 0), (width, 0), (width, height), (0, height)):
        u, v, w = shift @ (x, y, 1)
        if abs(w) < 1e-12:
            return math.inf
        furthest = max(furthest, math.hypot(u / w - x, v / w - y))
    return furthest


def _observation(was: Observation, now: Observation, tolerances: Tolerances) -> Iterator[str]:
    if was.kind != now.kind:
        yield f"kind was {was.kind!r}, now {now.kind!r}"
    if was.label != now.label:
        yield f"label was {was.label!r}, now {now.label!r}"
    if was.score is None or now.score is None:
        if was.score != now.score:
            yield f"score was {was.score}, now {now.score}"
    elif abs(was.score - now.score) > tolerances.score:
        yield f"score was {was.score:.6g}, now {now.score:.6g}"
    if len(was.polygon) != len(now.polygon):
        yield f"polygon had {len(was.polygon)} points, now {len(now.polygon)}"
    else:
        moved = max(map(math.dist, was.polygon, now.polygon), default=0.0)
        if moved > tolerances.pixels:
            yield f"polygon moved by up to {moved:.3g} pixels"
    yield from _data("data", was.data, now.data, tolerances.data)


def _data(where: str, was: Any, now: Any, tolerance: float) -> Iterator[str]:
    """Compare two values read from JSON."""
    if isinstance(was, dict) and isinstance(now, dict):
        for name in sorted(was.keys() | now.keys()):
            path = f"{where}.{name}"
            if name not in was:
                yield f"{path} is new"
            elif name not in now:
                yield f"{path} is gone"
            else:
                yield from _data(path, was[name], now[name], tolerance)
    elif isinstance(was, list) and isinstance(now, list) and len(was) == len(now):
        for index, (old, new) in enumerate(zip(was, now, strict=True)):
            yield from _data(f"{where}[{index}]", old, new, tolerance)
    elif _is_number(was) and _is_number(now):
        if abs(was - now) > tolerance:
            yield f"{where} was {was}, now {now}"
    elif type(was) is not type(now) or was != now:
        yield f"{where} was {was!r}, now {now!r}"


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)
