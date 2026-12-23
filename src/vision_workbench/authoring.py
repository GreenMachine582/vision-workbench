"""Write a pipeline as functions. This makes the rest of it.

A file needs two things: `LABELS`, a list of every label it may give, and `run`, which is called
once for each image and returns what it found. The runtime finds them when the project's entry
point names something the file doesn't define, so there is nothing to register.

    from vision_workbench.authoring import Found, Image, bounds, box, foreground

    LABELS = ["target"]


    def run(image: Image):
        found = bounds(foreground(image))
        return [Found(label="target", outline=box(*found))] if found else []

`run` may also ask for `memory` and `show`, and every other parameter is a setting. A pipeline that
needs more than this, such as revising earlier results, can still implement
`vision_workbench.contracts` itself.
"""

import inspect
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from vision_workbench.contracts import (
    CONTRACT_MAJOR,
    Frame,
    Observation,
    Point,
    Refusal,
    Result,
    ShowStage,
    Space,
)
from vision_workbench.structure import GIVEN, check, stages

type Image = NDArray[np.uint8]
"""The image to look at: height x width x 3, RGB, and read-only."""
type Mask = NDArray[np.bool_]
"""One True or False for each pixel."""
type Picture = NDArray[np.uint8] | NDArray[np.bool_]
type Show = Callable[[str, Picture | Callable[[], Picture]], None]
"""`show("mask", mask)` keeps a picture of a step, for the app's Stages tab. It costs nothing when
nobody is looking. For a picture that takes work to draw, pass a function that draws it."""


class AuthoringError(Exception):
    """The pipeline's code needs changing. The message says what to write."""


class Refuse(Exception):
    """Raise this when an image can't be read: `raise Refuse("no_board", "no crossing lines")`.

    `code` is a short name that stays the same, and `detail` is for people.
    """

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


class _NotKept(KeyError):
    def __str__(self) -> str:
        return str(self.args[0])


class Memory(dict[str, Any]):
    """What `run` keeps from one image to the next. It starts empty in each session.

    `memory["board"] = board` keeps something, and `memory.get("board")` gives it back, or None if
    nothing has been kept under that name yet.
    """

    def __missing__(self, name: str) -> Any:
        raise _NotKept(
            f"nothing is in memory under {name!r} yet. memory.get({name!r}) gives None until "
            "something is"
        )


@dataclass(frozen=True)
class Found:
    """One thing that `run` found."""

    label: str | None
    """One of `LABELS`, or None when it is something you can't name."""
    outline: Sequence[tuple[float, float]] = ()
    """The corners round it, as (x, y) in pixels. `box` makes them. Empty for the whole image."""
    score: float | None = None
    """How sure you are, from 0 to 1, if you can say."""
    key: str = ""
    """A name for this one thing, different from the others'. Numbered for you if left out."""
    kind: str = ""
    """What sort of thing it is. The label, if left out."""
    data: Mapping[str, Any] = field(default_factory=dict)
    """Anything else worth keeping, such as {"row": 1}."""


@dataclass(frozen=True)
class Reading:
    """What `run` found, and any planes it found it on. A plain list does when there are none."""

    found: Sequence[Found]
    spaces: Sequence[Space] = ()


def setting(
    default: Any, *, low: float | None = None, high: float | None = None, help: str = ""
) -> Any:
    """A value of `run` that can be tuned in the app: `contrast: int = setting(60, low=0)`."""
    return Field(default=default, ge=low, le=high, description=help or None)


# --- helpers


def box(left: float, top: float, right: float, bottom: float) -> tuple[Point, ...]:
    """The four corners of an upright box, for `Found`'s `outline`."""
    return (left, top), (right, top), (right, bottom), (left, bottom)


def grid(
    name: str,
    sides: tuple[float, float, float, float],
    *,
    rows: int,
    columns: int,
    label: str,
) -> Reading:
    """Cut the box `sides` (left, top, right, bottom) into equal cells, each with its row and
    column in `data`. It also gives a plane called `name`, where one unit is one cell.
    """
    left, top, right, bottom = sides
    width, height = (right - left) / columns, (bottom - top) / rows
    cells = [
        Found(
            label=label,
            key=f"{label}:{row},{column}",
            outline=[
                (left + width * (column + x), top + height * (row + y)) for x, y in box(0, 0, 1, 1)
            ],
            data={"row": row, "column": column},
        )
        for row in range(rows)
        for column in range(columns)
    ]
    to_image = ((width, 0, left), (0, height, top), (0, 0, 1))
    return Reading(cells, [Space(name=name, to_image=to_image)])


def foreground(image: Image, contrast: float = 60) -> Mask | None:
    """The pixels that stand out from the background, or None if the image's border isn't one
    plain colour. `contrast` is how far a colour must be from the background's.
    """
    border = np.concatenate([image[0], image[-1], image[:, 0], image[:, -1]])
    background = np.median(border, axis=0)
    mask: Mask = np.linalg.norm(image - background, axis=2) > contrast
    edge = np.concatenate([mask[0], mask[-1], mask[:, 0], mask[:, -1]])
    return None if edge.mean() > 0.05 else mask


def bounds(mask: Mask | None) -> tuple[int, int, int, int] | None:
    """The left, top, right and bottom of everything True in a mask, or None if nothing is."""
    if mask is None or not mask.any():
        return None
    columns, rows = np.flatnonzero(mask.any(axis=0)), np.flatnonzero(mask.any(axis=1))
    return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


def runs(present: Mask) -> list[tuple[int, int]]:
    """Where each stretch of True starts and stops in one row or column of a mask."""
    edges = np.flatnonzero(np.diff(present.astype(np.int8), prepend=0, append=0))
    return [(int(start), int(stop)) for start, stop in edges.reshape(-1, 2)]


def longest_run(present: Mask) -> tuple[int, int]:
    """Where the longest stretch of True starts and stops, or (0, 0) if there is none."""
    return max(runs(present), key=lambda run: run[1] - run[0], default=(0, 0))


def shapes(mask: Mask) -> list[tuple[int, int, Mask]]:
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
    found = []
    for group in groups.values():
        rows, starts, stops = zip(*group, strict=True)
        left, top = min(starts), min(rows)
        shape = np.zeros((max(rows) + 1 - top, max(stops) - left), np.bool_)
        for row, start, stop in group:
            shape[row - top, start - left : stop - left] = True
        found.append((left, top, shape))
    return sorted(found, key=lambda each: (each[1], each[0]))


# --- what makes the pipeline


class _AnyData(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")


class _Pipeline:
    contract = CONTRACT_MAJOR

    def __init__(self, module: ModuleType, stages: tuple[str, ...]) -> None:
        self.run: Callable[..., object] = module.run
        self.labels = tuple(module.LABELS)
        self.stages = stages
        data = getattr(module, "Data", None)
        typed = isinstance(data, type) and issubclass(data, BaseModel)
        self.data_model: type[BaseModel] = data if typed and data else _AnyData
        parameters = inspect.signature(self.run, eval_str=True).parameters
        self.given = frozenset(parameters) & frozenset(GIVEN)
        settings: dict[str, Any] = {
            name: (_type_of(each), each.default)
            for name, each in parameters.items()
            if name not in self.given
        }
        config = ConfigDict(frozen=True, extra="forbid")
        self.config_model: type[BaseModel] = create_model("Settings", __config__=config, **settings)

    def open(self, config: BaseModel | None = None) -> "_Session":
        return _Session(self, config or self.config_model())


class _Session:
    def __init__(self, pipeline: _Pipeline, config: BaseModel) -> None:
        self._pipeline = pipeline
        self._settings = {name: getattr(config, name) for name in type(config).model_fields}
        self._memory = Memory()

    def process(self, frame: Frame) -> Result:
        return self.process_stages(frame, None)

    def process_stages(self, frame: Frame, show: ShowStage | None) -> Result:
        given: dict[str, object] = {"image": frame.pixels, "memory": self._memory}
        if "memory" in self._pipeline.given:
            # The host may use the frame's buffer again, and `run` may keep any part of the image.
            given["image"] = frame.pixels.copy()
            given["image"].flags.writeable = False  # type: ignore[attr-defined]
        given["show"] = self._shower(show)
        asked = {name: given[name] for name in self._pipeline.given}
        try:
            made = self._pipeline.run(**asked, **self._settings)
        except Refuse as refused:
            refusal = Refusal(code=refused.code, detail=refused.detail)
            return Result(frame_id=frame.frame_id, status="refused", refusal=refusal)
        reading = _reading(made)
        return Result(
            frame_id=frame.frame_id,
            status="ok",
            spaces=tuple(reading.spaces),
            observations=self._observations(reading.found),
        )

    def close(self) -> None:
        self._memory.clear()

    def _shower(self, show: ShowStage | None) -> Show:
        shown: set[str] = set()

        def shower(name: str, picture: Picture | Callable[[], Picture]) -> None:
            if name not in self._pipeline.stages:
                raise AuthoringError(
                    f"show was given {name!r}, which wasn't found by reading the code. List every "
                    "name near the top of the file that has run, as in "
                    f"STAGES = {[*self._pipeline.stages, name]}"
                )
            if name in shown:
                raise AuthoringError(
                    f"show was given {name!r} twice for one image. Give each picture its own name."
                )
            shown.add(name)
            if show is not None:
                show(name, picture() if callable(picture) else picture)

        return shower

    def _observations(self, found: Sequence[Found]) -> tuple[Observation, ...]:
        counts: Counter[str] = Counter()
        keys: set[str] = set()
        made = []
        for position, each in enumerate(found, 1):
            if not isinstance(each, Found):
                raise AuthoringError(
                    f"item {position} that run returned is {_a(each)}. Each must be a Found, such "
                    f'as Found(label="{self._pipeline.labels[0]}")'
                )
            if each.label is not None and each.label not in self._pipeline.labels:
                raise AuthoringError(
                    f"label {each.label!r} isn't in LABELS, which has "
                    f"{', '.join(map(repr, self._pipeline.labels))}. Add it there, or fix the "
                    "spelling."
                )
            kind = each.kind or each.label or "unknown"
            counts[kind] += 1
            key = each.key or f"{kind}:{counts[kind]}"
            if key in keys:
                raise AuthoringError(
                    f"two things have the key {key!r}. Give each its own, or leave key out to "
                    "have them numbered."
                )
            keys.add(key)
            try:
                made.append(
                    Observation(
                        key=key,
                        kind=kind,
                        label=each.label,
                        score=None if each.score is None else float(each.score),
                        polygon=tuple((float(x), float(y)) for x, y in each.outline),
                        data={name: _plain(value) for name, value in each.data.items()},
                    )
                )
            except (ValidationError, TypeError, ValueError) as error:
                why = (
                    "; ".join(f"{e['loc'][0]}: {e['msg']}" for e in error.errors())
                    if isinstance(error, ValidationError)
                    else str(error)
                )
                raise AuthoringError(
                    f"item {position} that run returned, {key!r}, isn't right. {why}. An outline "
                    "is at least 3 (x, y) corners, which box(left, top, right, bottom) makes, and "
                    "a score is from 0 to 1."
                ) from error
        return tuple(made)


def wrap(module: ModuleType) -> _Pipeline:
    """The pipeline that a module's `LABELS` and `run` describe. The runtime calls this."""
    if not module.__file__:
        raise AuthoringError(f"{module.__name__} has no source to read")
    source = Path(module.__file__).read_bytes()
    problems = check(source, Path(module.__file__).name)
    if problems:
        raise AuthoringError("\n".join(str(each) for each in problems))
    return _Pipeline(module, stages(source))


def _type_of(parameter: inspect.Parameter) -> Any:
    if parameter.annotation is not inspect.Parameter.empty:
        return parameter.annotation
    default = parameter.default
    return type(getattr(default, "default", default))


def _reading(made: object) -> Reading:
    if isinstance(made, Reading):
        return made
    if isinstance(made, Found):
        return Reading([made])
    if isinstance(made, list | tuple):
        return Reading(made)
    if made is None:
        raise AuthoringError(
            "run ended without returning anything. Return a list of what it found, or [] when "
            "there is nothing."
        )
    raise AuthoringError(
        f"run returned {_a(made)}. Return a list, such as [Found(label=...)], or [] when there "
        "is nothing."
    )


def _a(value: object) -> str:
    name = type(value).__name__
    return f"{'an' if name[0].lower() in 'aeiou' else 'a'} {name}"


def _plain(value: Any) -> Any:
    """numpy's numbers and arrays as Python's own, which can be saved as JSON."""
    return value.tolist() if isinstance(value, np.generic | np.ndarray) else value
