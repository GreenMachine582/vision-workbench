"""A kept evaluation, and what got better or worse since it was kept.

Only frames with the same image and the same labels both times are compared, so that a difference
comes from the pipeline. The others are named, with why.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from vision_workbench.scoring import FrameReport, Item, Match, SplitReport, split_report


class Kept(BaseModel):
    """An evaluation as it was, in `<pipeline>.kept.json` beside the frames."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Literal[1]
    kept_at: datetime
    pipeline_version: str | None
    config: dict[str, Any] | None
    """The settings it ran with, or None for the pipeline's defaults."""
    match: Match
    images: dict[str, str]
    """The hash of each scored frame's image."""
    splits: dict[str, SplitReport]


# Lower is better. A wrong name is worse than seeing nothing, and saying nothing is no mistake.
_RANK = {"correct": 0, "abstained": 1, "refused": 1, "missed": 2, "wrong": 3, "extra": 3}

type Verdict = Literal["worse", "better", "changed"]
VERDICTS: tuple[Verdict, ...] = ("worse", "better", "changed")


@dataclass(frozen=True)
class Change:
    """One labelled thing, or one extra, that came out differently. None is where there was
    no extra."""

    verdict: Verdict
    frame: str
    before: Item | None
    now: Item | None

    @property
    def item(self) -> Item:
        item = self.now or self.before
        assert item is not None
        return item


@dataclass
class Comparison:
    before: SplitReport
    now: SplitReport
    """Both count only the frames that are compared."""
    changes: list[Change] = field(default_factory=list)
    apart: list[tuple[str, str]] = field(default_factory=list)
    """Frames that aren't compared, and why."""


def compare(
    before: SplitReport | None,
    before_images: Mapping[str, str],
    now: SplitReport | None,
    now_images: Mapping[str, str],
    unscored: Mapping[str, str],
) -> Comparison:
    """`unscored` says why frames that are reviewed aren't scored now."""
    old = {frame.path: frame for frame in before.per_frame} if before else {}
    new = {frame.path: frame for frame in now.per_frame} if now else {}
    pairs: list[tuple[FrameReport, FrameReport]] = []
    apart: list[tuple[str, str]] = []
    for name in sorted(old.keys() | new.keys()):
        if name not in new:
            apart.append((name, unscored.get(name, "it isn't scored now")))
        elif name not in old:
            apart.append((name, "it wasn't scored then"))
        elif before_images.get(name) != now_images.get(name):
            apart.append((name, "its image changed"))
        elif _labels(old[name]) != _labels(new[name]):
            apart.append((name, "its labels changed"))
        else:
            pairs.append((old[name], new[name]))
    changes = [change for first, second in pairs for change in _changes(first, second)]
    changes.sort(key=lambda change: VERDICTS.index(change.verdict))
    return Comparison(
        before=split_report([first for first, _ in pairs]),
        now=split_report([second for _, second in pairs]),
        changes=changes,
        apart=apart,
    )


def _labels(frame: FrameReport) -> Counter[str]:
    return Counter(item.expected.model_dump_json() for item in frame.items if item.expected)


def _changes(before: FrameReport, now: FrameReport) -> list[Change]:
    name = now.path
    found: list[Change] = []

    # Each labelled thing is in both, once. Two with the same label and no key are told apart by
    # their outlines.
    was = {item.expected.model_dump_json(): item for item in before.items if item.expected}
    for item in now.items:
        if item.expected is None:
            continue
        old = was[item.expected.model_dump_json()]
        said = (old.seen and old.seen.label, item.seen and item.seen.label)
        if old.outcome == item.outcome and said[0] == said[1]:
            continue
        step = _RANK[item.outcome] - _RANK[old.outcome]
        verdict: Verdict = "worse" if step > 0 else "better" if step < 0 else "changed"
        found.append(Change(verdict, name, old, item))

    # Extras have no label to know them by, so they are paired by what was said.
    left = [item for item in before.items if item.outcome == "extra"]
    for item in (each for each in now.items if each.outcome == "extra"):
        same = next((old for old in left if old.label == item.label), None)
        if same is None:
            found.append(Change("worse", name, None, item))
        else:
            left.remove(same)
    found += [Change("better", name, item, None) for item in left]
    return found
