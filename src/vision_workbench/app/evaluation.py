"""The evaluation page on real frames: the saved labels against what a pipeline saw on them.

It scores the results the app has, so the numbers match the frames page, and a reload or a new
config changes both. Nothing is run again. The scoring itself is `vision evaluate`'s, so every
number on the page is a count of the items listed under it. The one thing written is an evaluation
the person keeps, to compare later ones with.
"""

import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Form, Header, Request
from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from vision_workbench.app.compare import VERDICTS, Kept, compare
from vision_workbench.app.labels import LabelStore, NotSaved
from vision_workbench.app.live import Live, Run
from vision_workbench.dataset import file_hash
from vision_workbench.images import ImageError, find_images
from vision_workbench.scoring import (
    FrameReport,
    Item,
    Labels,
    Match,
    SplitReport,
    missing_for,
    score_by_box,
    score_by_key,
    score_refused,
    split_report,
)

SHOWN = 50
"""The most items listed at once, so that a large folder stays quick to draw."""

MISTAKES = ("wrong", "missed", "extra")


@dataclass
class Scored:
    """A pipeline's labelled frames, scored, and the frames that couldn't be."""

    splits: dict[str, SplitReport] = field(default_factory=dict)
    unreviewed: list[str] = field(default_factory=list)
    """In the folder, without reviewed labels."""
    left_out: list[tuple[str, str]] = field(default_factory=list)
    """Reviewed frames that aren't scored, and why."""
    images: dict[str, str] = field(default_factory=dict)
    """The hash of each scored frame's image."""


def score(run: Run, folder: Path, store: LabelStore, pipeline: str, match: Match) -> Scored:
    """Raises `NotSaved` when the index or a label file can't be read."""
    entries = {entry.path: entry for entry in store.entries(pipeline)}
    images = find_images(folder)
    found = Scored()
    frames: dict[str, list[FrameReport]] = {}
    for name in sorted({*run.frames, *entries}):
        entry = entries.get(name)
        if entry is None or entry.review != "reviewed":
            if name in run.frames:
                found.unreviewed.append(name)
            continue
        shown = run.frames.get(name)
        if shown is None or name not in images:
            found.left_out.append((name, "it is no longer in the folder"))
            continue
        if file_hash(images[name]) != entry.sha256:
            found.left_out.append((name, "the image changed since it was labelled"))
            continue
        if shown.result is None:
            found.left_out.append((name, "the pipeline failed on it"))
            continue
        labels = store.load(pipeline, name).labels or Labels(observations=())
        if problem := missing_for(match, labels):
            raise NotSaved(f"Frame {name}: {problem}.")
        found.images[name] = entry.sha256
        result = shown.result
        if result.refusal is not None:
            items = score_refused(labels.observations)
        elif match == "key":
            items = score_by_key(labels.observations, result.observations)
        else:
            items = score_by_box(labels.observations, result.observations)
        report = FrameReport(path=name, refusal=result.refusal, items=tuple(items))
        frames.setdefault(entry.split, []).append(report)
    found.splits = {split: split_report(frames[split]) for split in sorted(frames)}
    return found


@dataclass(frozen=True)
class Filter:
    """Which items the page lists. None means any."""

    outcome: str | None = None
    """An outcome, or "mistakes" or "named-wrongly" for more than one."""
    label: str | None = None
    truth: str | None = None
    """What was expected, "" for nothing."""
    said: str | None = None
    """What was seen, "" for no label."""

    def takes(self, item: Item) -> bool:
        groups = {"mistakes": MISTAKES, "named-wrongly": ("wrong", "extra")}
        if self.outcome is not None and item.outcome not in groups.get(
            self.outcome, (self.outcome,)
        ):
            return False
        if self.label is not None and item.label != self.label:
            return False
        truth, said = pair(item)
        if self.truth is not None and truth != self.truth:
            return False
        if self.said is not None and said != self.said:
            return False
        # With nothing chosen, the list is what there is to review.
        return self.chosen or item.outcome != "correct"

    @property
    def chosen(self) -> bool:
        return any(value is not None for value in (self.outcome, self.label, self.truth, self.said))


def pair(item: Item) -> tuple[str, str]:
    """What was expected and what was said, each "" when there is nothing."""
    truth = item.expected.label if item.expected else ""
    said = item.seen.label if item.seen and item.seen.label is not None else ""
    return truth, said


@dataclass(frozen=True)
class Row:
    """One item of the list. A refused frame with nothing labelled on it has no item."""

    frame: FrameReport
    item: Item | None
    size: tuple[int, int]
    view: str
    """The SVG viewBox that shows the item with some of what is round it."""


def rows(split: SplitReport, chosen: Filter, run: Run) -> list[Row]:
    listed: list[Row] = []
    for frame in split.per_frame:
        size = run.frames[frame.path].size or (1, 1)
        for item in frame.items:
            if chosen.takes(item):
                listed.append(Row(frame, item, size, _view(item, size)))
        if frame.refusal and not frame.items and chosen.outcome == "refused":
            listed.append(Row(frame, None, size, _view(None, size)))
    return listed


def _view(item: Item | None, size: tuple[int, int]) -> str:
    points: list[tuple[float, float]] = []
    if item and item.expected:
        points += item.expected.polygon
    if item and item.seen:
        points += item.seen.polygon
    if not points:
        return f"-0.5 -0.5 {size[0]} {size[1]}"
    across, down = zip(*points, strict=True)
    side = max(max(across) - min(across), max(down) - min(down), 8) * 1.6
    left = (max(across) + min(across) - side) / 2
    top = (max(down) + min(down) - side) / 2
    return f"{left:g} {top:g} {side:g} {side:g}"


def matrix(split: SplitReport, labels: list[str]) -> list[tuple[str, list[tuple[str, int]]]]:
    """For each thing expected, how often each thing was said. "" is nothing."""
    tally: dict[tuple[str, str], int] = {}
    for frame in split.per_frame:
        for item in frame.items:
            if item.outcome != "refused":
                tally[pair(item)] = tally.get(pair(item), 0) + 1
    return [
        (truth, [(said, tally.get((truth, said), 0)) for said in [*labels, ""]])
        for truth in [*labels, ""]
    ]


def labels_of(split: SplitReport) -> list[str]:
    """Every label that was expected or said."""
    found = {name for frame in split.per_frame for item in frame.items for name in pair(item)}
    return sorted(found - {""})


def percent(share: float | None) -> str:
    """Rounded down, so that only no mistakes at all reads as 100%."""
    return "–" if share is None else f"{int(share * 100 + 1e-9)}%"


def _kept(store: LabelStore, pipeline: str) -> Kept | None:
    """Raises `NotSaved` when the file isn't a kept evaluation."""
    try:
        data = store.read_kept(pipeline)
        return None if data is None else Kept.model_validate_json(data)
    except (OSError, ValidationError) as error:
        raise NotSaved(
            f"{pipeline}.kept.json can't be read. Keep an evaluation again to replace it."
        ) from error


def _figures(before: SplitReport, now: SplitReport) -> list[tuple[str, str, str, float]]:
    """Each score then and now, and a number above 0 where it got better."""

    def share(title: str, old: float | None, new: float | None) -> tuple[str, str, str, float]:
        step = 0.0 if old is None or new is None else new - old
        return title, percent(old), percent(new), step

    def fewer(title: str, old: int, new: int) -> tuple[str, str, str, float]:
        return title, str(old), str(new), old - new

    return [
        share("Right when it names something", before.total.precision, now.total.precision),
        share("Of what is there, named right", before.total.recall, now.total.recall),
        fewer("Times it would not guess", before.total.abstained, now.total.abstained),
        fewer("Frames it refused", before.refused, now.refused),
    ]


def _settings(
    schema: Mapping[str, Any], then: Mapping[str, Any] | None, now: Mapping[str, Any] | None
) -> list[tuple[str, Any, Any]]:
    """The settings that differ. One that isn't set is at the default in `schema`."""
    defaults = {
        name: each.get("default", "default") for name, each in schema.get("properties", {}).items()
    }
    old, new = defaults | dict(then or {}), defaults | dict(now or {})
    return [
        (name, old.get(name, "default"), new.get(name, "default"))
        for name in sorted(old.keys() | new.keys())
        if old.get(name, "default") != new.get(name, "default")
    ]


def add_evaluation_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    live: Live,
    store_of: Callable[[Path], LabelStore],
    secret: str = "",
) -> None:
    """Without a `secret`, no evaluation can be kept."""

    @app.get("/pipelines/{name}/evaluation")
    def evaluation(
        request: Request,
        name: str,
        match: str = "",
        split: str = "",
        outcome: str | None = None,
        label: str | None = None,
        truth: str | None = None,
        said: str | None = None,
    ) -> HTMLResponse:
        pipeline = live.pipeline(name)
        folder = live.folders.of(name)
        run = pipeline.results(folder)
        context: dict[str, Any] = {"pipeline": name, "run": run, "folder": folder}
        if not run.info or folder is None:
            return page(request, "pages/live_evaluation.html", **context)
        base = f"/pipelines/{quote(name)}/evaluation"
        matching: Match = "box" if match == "box" else "key"
        try:
            scored = score(run, folder, store_of(folder), name, matching)
        except (NotSaved, ImageError, OSError) as error:
            other = "box" if matching == "key" else "key"
            return page(
                request,
                "pages/live_evaluation.html",
                problem=str(error),
                other=(other, f"{base}?match={other}"),
                **context,
            )
        if split not in scored.splits:
            split = "test" if "test" in scored.splits else next(iter(scored.splits), "")

        def url(**filters: str | None) -> str:
            query = {"match": matching, "split": split} | filters
            return f"{base}?{urlencode({k: v for k, v in query.items() if v is not None})}"

        context |= {"scored": scored, "match": matching, "split": split, "url": url}
        context["can_keep"] = bool(secret)
        try:
            kept = _kept(store_of(folder), name)
            context["kept_at"] = kept and kept.kept_at
        except NotSaved as error:
            context["message"] = str(error)
        if split:
            report = scored.splits[split]
            chosen = Filter(outcome, label, truth, said)
            listed = rows(report, chosen, run)
            names = labels_of(report)
            context |= {
                "report": report,
                "chosen": chosen,
                "rows": listed[:SHOWN],
                "found": len(listed),
                "labels": names,
                "matrix": matrix(report, names),
                "percent": percent,
            }
        return page(request, "pages/live_evaluation.html", **context)

    @app.post("/pipelines/{name}/evaluation/keep")
    def keep(
        request: Request, name: str, match: str = Form("key"), x_vw_key: str = Header("")
    ) -> HTMLResponse:
        def answer(status: int, message: str = "", kept_at: datetime | None = None) -> HTMLResponse:
            return page(
                request,
                "parts/kept.html",
                status,
                pipeline=name,
                match=match,
                message=message,
                kept_at=kept_at,
                can_keep=bool(secret),
            )

        if not secret or not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            return answer(403, "Not kept. Reload the page, then try again.")
        pipeline = live.pipeline(name)
        folder = live.folders.of(name)
        run = pipeline.results(folder)
        if not run.info or folder is None:
            return answer(409, "Not kept. The pipeline has no results.")
        if run.unfinished:
            return answer(409, f"Not kept. The pipeline failed while revising: {run.unfinished}")
        matching: Match = "box" if match == "box" else "key"
        try:
            store = store_of(folder)
            scored = score(run, folder, store, name, matching)
            if not scored.splits:
                return answer(409, "Not kept. No frame is scored.")
            config = pipeline.worker.config
            kept = Kept(
                version=1,
                kept_at=datetime.now(UTC),
                pipeline_version=run.info.version,
                config=None if config is None else dict(config),
                match=matching,
                images=scored.images,
                splits=scored.splits,
            )
            store.write_kept(name, (kept.model_dump_json() + "\n").encode())
        except (NotSaved, ImageError, OSError) as error:
            return answer(409, f"Not kept. {error}")
        return answer(200, kept_at=kept.kept_at)

    @app.get("/pipelines/{name}/evaluation/compare")
    def comparison(request: Request, name: str, split: str = "", show: str = "") -> HTMLResponse:
        pipeline = live.pipeline(name)
        folder = live.folders.of(name)
        run = pipeline.results(folder)
        context: dict[str, Any] = {"pipeline": name, "kept": None, "problem": ""}
        context["can_keep"] = bool(secret)

        def answer(**more: Any) -> HTMLResponse:
            return page(request, "pages/evaluation_compare.html", **(context | more))

        if not run.info or folder is None:
            return answer(problem=run.error or "This pipeline has no image folder.")
        try:
            store = store_of(folder)
            kept = context["kept"] = _kept(store, name)
            if kept is None:
                return answer()
            scored = score(run, folder, store, name, kept.match)
        except (NotSaved, ImageError, OSError) as error:
            return answer(problem=str(error))
        splits = sorted({*kept.splits, *scored.splits})
        if split not in splits:
            split = "test" if "test" in splits else splits[0]
        found = compare(
            kept.splits.get(split),
            kept.images,
            scored.splits.get(split),
            scored.images,
            dict(scored.left_out) | dict.fromkeys(scored.unreviewed, "its labels aren't reviewed"),
        )
        listed = [change for change in found.changes if show in ("", change.verdict)]
        shown = listed[:SHOWN]
        sizes = {change.frame: run.frames[change.frame].size or (1, 1) for change in shown}
        numbers = {
            verdict: sum(change.verdict == verdict for change in found.changes)
            for verdict in VERDICTS
        }
        return answer(
            splits=splits,
            split=split,
            show=show,
            found=found,
            figures=_figures(found.before, found.now),
            settings=_settings(run.info.config_schema, kept.config, pipeline.worker.config),
            choices=[("", "All changes", len(found.changes))]
            + [(verdict, verdict.capitalize(), numbers[verdict]) for verdict in VERDICTS],
            changes=shown,
            total=len(listed),
            sizes=sizes,
            views=[_view(change.item, sizes[change.frame]) for change in shown],
        )
