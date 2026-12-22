"""Score a pipeline's observations against labels, and put the results in a report.

An observation counts as correct, wrong, missed, extra or abstained. Naming nothing isn't a
mistake, so abstentions are counted apart, and so are the frames a pipeline refuses.

The report keeps every item behind its counts, and each count is made from those items.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, computed_field, field_validator, model_validator

from vision_workbench.contracts import Name, Observation, Point, Refusal

type Match = Literal["key", "box"]
type Outcome = Literal["correct", "wrong", "missed", "extra", "abstained", "refused"]
"""`refused` is something labelled on a frame the pipeline refused. It is in none of the counts."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Truth(_Model):
    """One thing that is really on a frame."""

    label: Name
    key: Name | None = None
    """What the pipeline should call it. Needed to match by key."""
    polygon: tuple[Point, ...] = ()
    """Its outline in image pixels. Needed to match by box."""

    @field_validator("polygon")
    @classmethod
    def _an_outline_or_nothing(cls, value: tuple[Point, ...]) -> tuple[Point, ...]:
        if 0 < len(value) < 3:
            raise ValueError("polygon must be empty or have at least 3 points")
        return value


class Labels(_Model):
    """A label file: everything that is on one frame."""

    observations: tuple[Truth, ...]

    @model_validator(mode="after")
    def _keys_are_unique(self) -> Self:
        keys = [truth.key for truth in self.observations if truth.key is not None]
        if len(keys) != len(set(keys)):
            raise ValueError("two observations have the same key")
        return self


class Seen(_Model):
    """What an observation said, without its pipeline-specific `data`."""

    key: Name
    kind: Name
    label: str | None
    score: float | None
    polygon: tuple[Point, ...]


class Item(_Model):
    """One labelled thing, one observation, or the two that were paired."""

    outcome: Outcome
    label: str | None
    """The label it counts under: the expected one if there is one, else the one seen. None for
    an abstention that matched nothing, which is only in a split's `total`."""
    expected: Truth | None
    seen: Seen | None


class FrameReport(_Model):
    """One reviewed frame, and everything on it that was labelled or seen."""

    path: str
    """The frame's image, as the dataset's index names it."""
    refusal: Refusal | None = None
    items: tuple[Item, ...]


def missing_for(match: Match, labels: Labels) -> str | None:
    """What `labels` lacks to be matched this way, or None."""
    if match == "key" and any(truth.key is None for truth in labels.observations):
        return "an observation has no key, which matching by key needs"
    if match == "box" and any(not truth.polygon for truth in labels.observations):
        return "an observation has no polygon, which matching by box needs"
    return None


def score_by_key(truths: Sequence[Truth], seen: Sequence[Observation]) -> list[Item]:
    """Match each truth to the observation with its key."""
    by_key = {observation.key: observation for observation in seen}
    pairs = [(truth, by_key.pop(truth.key or "", None)) for truth in truths]
    return _outcomes(pairs, by_key.values())


def score_by_box(
    truths: Sequence[Truth], seen: Sequence[Observation], threshold: float = 0.5
) -> list[Item]:
    """Match by how far the boxes round two outlines overlap: intersection over union.

    The best overlaps are matched first, and each side is used once. Between equal overlaps the
    one with the right label wins. A pair below `threshold` doesn't match.
    """
    overlaps = []
    for t, truth in enumerate(truths):
        for s, observation in enumerate(seen):
            if not truth.polygon or not observation.polygon:
                continue
            overlap = box_overlap(truth.polygon, observation.polygon)
            if overlap >= threshold:
                overlaps.append((-overlap, truth.label != observation.label, t, s))
    matched: dict[int, int] = {}
    used: set[int] = set()
    for *_, t, s in sorted(overlaps):
        if t not in matched and s not in used:
            matched[t] = s
            used.add(s)
    pairs = [(truth, seen[matched[t]] if t in matched else None) for t, truth in enumerate(truths)]
    return _outcomes(pairs, (observation for s, observation in enumerate(seen) if s not in used))


def box_overlap(first: Sequence[Point], second: Sequence[Point]) -> float:
    """Intersection over union of the upright boxes round two outlines."""
    a, b = _box(first), _box(second)
    shared = _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))
    union = _area(a) + _area(b) - shared
    return shared / union if union else 0.0


def _box(polygon: Sequence[Point]) -> tuple[float, float, float, float]:
    across, down = zip(*polygon, strict=True)
    return min(across), min(down), max(across), max(down)


def _area(box: tuple[float, float, float, float]) -> float:
    return max(box[2] - box[0], 0) * max(box[3] - box[1], 0)


def score_refused(truths: Sequence[Truth]) -> list[Item]:
    """What was labelled on a frame that the pipeline refused."""
    return [_item("refused", truth, None) for truth in truths]


def _outcomes(
    pairs: Iterable[tuple[Truth, Observation | None]], unmatched: Iterable[Observation]
) -> list[Item]:
    items: list[Item] = []
    for truth, observation in pairs:
        if observation is None:
            items.append(_item("missed", truth, None))
        elif observation.label is None:
            items.append(_item("abstained", truth, observation))
        else:
            outcome: Outcome = "correct" if observation.label == truth.label else "wrong"
            items.append(_item(outcome, truth, observation))
    for observation in unmatched:
        outcome = "abstained" if observation.label is None else "extra"
        items.append(_item(outcome, None, observation))
    return items


def _item(outcome: Outcome, truth: Truth | None, observation: Observation | None) -> Item:
    seen = None
    label = None
    if observation is not None:
        label = observation.label
        seen = Seen(
            key=observation.key,
            kind=observation.kind,
            label=observation.label,
            score=observation.score,
            polygon=observation.polygon,
        )
    if truth is not None:
        label = truth.label
    return Item(outcome=outcome, label=label, expected=truth, seen=seen)


class Counts(_Model):
    correct: int = 0
    wrong: int = 0
    missed: int = 0
    extra: int = 0
    abstained: int = 0

    @model_validator(mode="before")
    @classmethod
    def _shares_are_worked_out_again(cls, value: object) -> object:
        """A written report holds precision and recall, so reading one back has to drop them."""
        if isinstance(value, dict):
            return {k: v for k, v in value.items() if k not in ("precision", "recall")}
        return value

    @computed_field  # type: ignore[prop-decorator]
    @property
    def precision(self) -> float | None:
        """How much of what it named was right."""
        return _share(self.correct, self.correct + self.wrong + self.extra)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def recall(self) -> float | None:
        """How much of what it could have named right it did, leaving out abstentions."""
        return _share(self.correct, self.correct + self.wrong + self.missed)


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def count(items: Iterable[Item]) -> Counts:
    """How many items there are of each outcome. Refused ones aren't counted."""
    totals = Counter(item.outcome for item in items if item.outcome != "refused")
    return Counts.model_validate(totals)


class SplitReport(_Model):
    frames: int
    """How many reviewed frames there were, refused ones too."""
    refused: int
    labelled_on_refused: int
    """What was on the refused frames. It is in none of the counts."""
    total: Counts
    labels: dict[str, Counts]
    per_frame: tuple[FrameReport, ...] = ()
    """The reviewed frames, in the order they ran. Empty in a version 1 report."""


def split_report(per_frame: Sequence[FrameReport]) -> SplitReport:
    refused = [frame for frame in per_frame if frame.refusal is not None]
    scored = [item for frame in per_frame if frame.refusal is None for item in frame.items]
    names = sorted({item.label for item in scored if item.label is not None})
    return SplitReport(
        frames=len(per_frame),
        refused=len(refused),
        labelled_on_refused=sum(len(frame.items) for frame in refused),
        total=count(scored),
        labels={name: count(item for item in scored if item.label == name) for name in names},
        per_frame=tuple(per_frame),
    )


class Report(_Model):
    version: Literal[1, 2]
    """2 is written now. It adds `unreviewed` and each split's `per_frame` to version 1."""
    pipeline: str
    package: str | None
    pipeline_version: str | None
    dataset_hash: str
    match: Match
    threshold: float | None
    """The box overlap needed, when matching by box."""
    left_out: int
    """Frames whose labels aren't reviewed."""
    unreviewed: tuple[str, ...] = ()
    """Those frames' images. They ran, but aren't scored."""
    splits: dict[str, SplitReport]


def as_text(report: Report) -> str:
    """The report for people to read."""
    how = (
        "by key" if report.threshold is None else f"by box overlap of {report.threshold:g} or more"
    )
    source = f"{report.package or '?'} {report.pipeline_version or '?'}"
    lines = [
        f"pipeline: {report.pipeline} ({source})",
        f"dataset: {report.dataset_hash}",
        f"matched {how}",
        f"left out, not reviewed: {report.left_out}",
    ]
    columns = ("correct", "wrong", "missed", "extra", "abstained", "precision", "recall")
    for name, split in report.splits.items():
        lines += [
            "",
            f"split {name}: {split.frames} frames, {split.refused} refused "
            f"(with {split.labelled_on_refused} labelled)",
        ]
        rows: list[Sequence[str]] = [("label", *columns)]
        for label, counts in [*split.labels.items(), ("all", split.total)]:
            values = (getattr(counts, column) for column in columns)
            rows.append((label, *map(_cell, values)))
        widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
        for first, *rest in rows:
            cells = [first.ljust(widths[0])]
            cells += [cell.rjust(width) for cell, width in zip(rest, widths[1:], strict=True)]
            lines.append("  " + "  ".join(cells))
    return "\n".join(lines)


def _cell(value: int | float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.3f}" if isinstance(value, float) else str(value)
