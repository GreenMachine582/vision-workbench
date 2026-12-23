"""The `vision` command."""

import argparse
import math
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import closing
from datetime import UTC, datetime
from io import TextIOWrapper
from itertools import groupby
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ValidationError

from vision_workbench.contracts import Frame, Pipeline, Result
from vision_workbench.dataset import DatasetError, Entry, dataset_hash, load_dataset
from vision_workbench.expected import Expected, Recorded, Tolerances, differences
from vision_workbench.runtime import (
    PipelineError,
    can_finish,
    discover,
    finish_session,
    load_pipeline,
    validate_result,
)
from vision_workbench.scoring import (
    FrameReport,
    Labels,
    Match,
    Report,
    as_text,
    missing_for,
    score_by_box,
    score_by_key,
    score_refused,
    split_report,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vision", description="Work with vision pipelines.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "list",
        help="show the installed pipelines",
        description="Show each installed pipeline and the package it comes from. "
        "Nothing is imported, so a broken pipeline is listed too.",
    )
    validate = commands.add_parser(
        "validate",
        help="check that an installed pipeline keeps to the contract",
        description="Load a pipeline, check its schemas and run it on a blank frame. "
        "Refusing the frame is fine; raising is not.",
    )
    validate.add_argument("name", help="the pipeline's entry point name")
    run = commands.add_parser(
        "run",
        help="run a pipeline on an image or a folder of images",
        description="Run a pipeline on an image, or on a folder of images and its subfolders, and "
        "write one JSON result for each image. One session handles them all, in name order. A "
        "pipeline that revises earlier results rewrites their files at the end.",
        epilog="Exit codes: 0, every image was read or refused; 1, an image or the pipeline "
        "failed; 2, nothing was run.",
    )
    run.add_argument("name", help="the pipeline's entry point name")
    run.add_argument("input", type=Path, help="an image, or a folder of images")
    run.add_argument("output", type=Path, help="the folder for the results; made if missing")
    run.add_argument(
        "--config", type=Path, metavar="FILE", help="a JSON file with the pipeline's settings"
    )
    run.add_argument(
        "--overlays", action="store_true", help="also write each image with its result drawn on it"
    )
    test = commands.add_parser(
        "test",
        help="compare a pipeline's results on a dataset with the expected ones",
        description="Run a pipeline on every frame of a dataset and compare each result with the "
        "recorded one, in the recorded order. Each dataset session gets its own pipeline session.",
        epilog="Exit codes: 0, nothing differs, or the results were recorded; 1, a result differs "
        "or the pipeline failed; 2, nothing was compared.",
    )
    test.add_argument("name", help="the pipeline's entry point name")
    test.add_argument("index", type=Path, help="the dataset's index file")
    test.add_argument("expected", type=Path, help="the file of expected results")
    test.add_argument(
        "--record",
        action="store_true",
        help="write the expected results from this run, instead of comparing with them",
    )
    test.add_argument(
        "--config", type=Path, metavar="FILE", help="a JSON file with the pipeline's settings"
    )
    defaults = Tolerances()
    for option, default, what in (
        ("--score-tolerance", defaults.score, "a score"),
        ("--pixel-tolerance", defaults.pixels, "a polygon point or a space, in pixels,"),
        ("--data-tolerance", defaults.data, "a number in an observation's data"),
    ):
        test.add_argument(
            option,
            type=_tolerance,
            default=default,
            metavar="N",
            help=f"how far {what} may move (default: {default:g})",
        )
    evaluate = commands.add_parser(
        "evaluate",
        help="report how accurate a pipeline is on a dataset",
        description="Run a pipeline on a dataset, score what it saw against the reviewed labels, "
        "and write a report for each split. Each dataset session gets its own pipeline session.",
        epilog="Exit codes: 0, the report was written; 1, an image or the pipeline failed; 2, "
        "nothing was run.",
    )
    evaluate.add_argument("name", help="the pipeline's entry point name")
    evaluate.add_argument("index", type=Path, help="the dataset's index file")
    evaluate.add_argument("report", type=Path, help="where to write the report, as JSON")
    evaluate.add_argument(
        "--match",
        choices=("key", "box"),
        default="key",
        help="how to pair observations with labels (default: key)",
    )
    evaluate.add_argument(
        "--threshold",
        type=_threshold,
        default=0.5,
        metavar="N",
        help="the box overlap needed with --match box, above 0 and up to 1 (default: 0.5)",
    )
    evaluate.add_argument(
        "--config", type=Path, metavar="FILE", help="a JSON file with the pipeline's settings"
    )
    export = commands.add_parser(
        "export",
        help="build a pipeline's wheel, if it passes its checks",
        description="Build a wheel from the commit that is checked out, install it in a new "
        "environment, and run validate, test and evaluate there. The wheel is written only if "
        "every pipeline in it passes. Needs uv and git.",
        epilog="Exit codes: 0, the wheel was written; 1, a check failed; 2, nothing was checked.",
    )
    export.add_argument("project", type=Path, help="the pipeline project's folder")
    export.add_argument("output", type=Path, help="the folder for the wheel; made if missing")
    export.add_argument(
        "--workbench",
        metavar="SOURCE",
        help="the vision-workbench to check with: a folder, a wheel or a requirement "
        "(default: where this one was installed from)",
    )
    args = parser.parse_args(argv)
    if args.command == "list":
        return _list()
    if args.command == "export":
        return _export(args.project, args.output, args.workbench)
    if args.command == "run":
        return _run(args.name, args.input, args.output, args.config, args.overlays)
    if args.command == "test":
        tolerances = Tolerances(args.score_tolerance, args.pixel_tolerance, args.data_tolerance)
        return _test(args.name, args.index, args.expected, args.record, args.config, tolerances)
    if args.command == "evaluate":
        return _evaluate(
            args.name, args.index, args.report, args.match, args.threshold, args.config
        )
    return _validate(args.name)


def _list() -> int:
    rows = []
    for name, entries in discover().items():
        note = "duplicate" if len(entries) > 1 else ""
        for entry in entries:
            package, version = (entry.dist.name, entry.dist.version) if entry.dist else ("?", "?")
            rows.append((name, package, version, note))
    if not rows:
        print("no pipelines are installed")
        return 0
    rows.insert(0, ("NAME", "PACKAGE", "VERSION", ""))
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    for *cells, note in rows:
        line = "  ".join(cell.ljust(width) for cell, width in zip(cells, widths, strict=True))
        print(f"{line}  {note}".rstrip())
    return 0


def _export(project: Path, output: Path, workbench: str | None) -> int:
    from vision_workbench.export import CheckFailed, ExportError, export

    _show_any_name()
    try:
        wheel = export(project, output, workbench)
    except CheckFailed as error:
        return _fail(f"{error}; no wheel was written")
    except (ExportError, OSError) as error:
        return _fail(str(error), 2)
    print(f"wrote {wheel}")
    return 0


def _validate(name: str) -> int:
    step = "load"
    try:
        pipeline = load_pipeline(name)
        print(f"load: ok, contract {pipeline.contract}, {len(pipeline.labels)} labels")

        step = "schemas"
        pipeline.data_model.model_json_schema()
        pipeline.config_model.model_json_schema()
        print("schemas: ok")

        step = "blank frame"
        frame = Frame("blank", np.zeros((480, 640, 3), np.uint8), datetime.now(UTC))
        with closing(pipeline.open()) as session:
            result = validate_result(pipeline, frame, session.process(frame))
            if result.refusal is not None:
                print(f"blank frame: ok, refused ({result.refusal.code}: {result.refusal.detail})")
            else:
                print(f"blank frame: ok, {len(result.observations)} observations")
            if can_finish(session):
                step = "finish"
                revised = finish_session(pipeline, session, [frame.frame_id])
                print(f"finish: ok, {len(revised)} revised")
    except Exception as error:  # the pipeline's own code runs here, and any exception is a failure
        print(f"{step}: FAILED: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(f"{name} is valid")
    return 0


def _run(name: str, source: Path, output: Path, config_file: Path | None, overlays: bool) -> int:
    _show_any_name()
    try:
        from vision_workbench.images import ImageError, find_images, read_image
        from vision_workbench.overlay import overlay_png
    except ModuleNotFoundError as error:
        return _without_pillow(error)

    try:
        images = find_images(source)
        if source.is_dir() and output.resolve().is_relative_to(source.resolve()):
            return _fail(f"the output folder {output} is inside the input folder {source}", 2)
        pipeline = load_pipeline(name)
        config = _read_config(pipeline, config_file)
        output.mkdir(parents=True, exist_ok=True)
        session = pipeline.open(config)
    except (ImageError, PipelineError, OSError) as error:
        return _fail(str(error), 2)
    except Exception as error:  # opening runs the pipeline's own code, which can raise anything
        return _fail(f"{name} didn't open: {type(error).__name__}: {error}", 2)

    # The whole name goes in, extension and subfolder too, so no two images share a result file.
    targets = {image: output / f"{image}.json" for image in images}
    pictures = {image: output / f"{image}.overlay.png" for image in images}
    results: dict[str, Result] = {}
    failed = revised = 0
    stopped = False
    step = "clearing old results"
    try:
        with closing(session):
            # Files left from an earlier run must not pass for ones from this run.
            for target in (*targets.values(), *pictures.values()):
                target.unlink(missing_ok=True)
            for image, path in images.items():
                step = image
                try:
                    pixels = read_image(path)
                except ImageError as error:
                    failed += 1
                    _fail(f"{image}: {error}")
                    continue
                frame = Frame(image, pixels)
                result = validate_result(pipeline, frame, session.process(frame))
                _write(targets[image], (result.model_dump_json(indent=2) + "\n").encode())
                if overlays:
                    _write(pictures[image], overlay_png(frame, result, pipeline.labels))
                results[image] = result
                print(f"{image}: {_describe(result)}")
            step = "finishing"
            for result in finish_session(pipeline, session, results):
                image = result.frame_id
                if result == results[image]:
                    continue
                _write(targets[image], (result.model_dump_json(indent=2) + "\n").encode())
                if overlays:
                    frame = Frame(image, read_image(images[image]))
                    _write(pictures[image], overlay_png(frame, result, pipeline.labels))
                results[image] = result
                revised += 1
                print(f"{image}: revised: {_describe(result)}")
            step = "closing the session"
    except Exception as error:  # the pipeline's own code runs here, and any exception is a failure
        # The session may be broken, and it carries over from frame to frame, so don't go on.
        stopped = True
        failed += step in images
        _fail(f"{step}: stopped: {type(error).__name__}: {error}")

    refused = sum(result.refusal is not None for result in results.values())
    read = len(results) - refused
    summary = f"images: {len(images)}, read: {read}, refused: {refused}, failed: {failed}"
    if revised:
        summary += f", revised: {revised}"
    not_run = len(images) - read - refused - failed
    print(f"{summary}, not run: {not_run}" if not_run else summary)
    return 1 if failed or stopped else 0


def _test(
    name: str,
    index_file: Path,
    expected_file: Path,
    record: bool,
    config_file: Path | None,
    tolerances: Tolerances,
) -> int:
    _show_any_name()
    try:
        from vision_workbench.images import ImageError, read_image
    except ModuleNotFoundError as error:
        return _without_pillow(error)

    folder = index_file.parent
    try:
        entries = {entry.path: entry for entry in load_dataset(index_file).entries}
        if not entries:
            return _fail(f"{index_file} lists no frames", 2)
        if record:
            if _in_dataset(expected_file, index_file, entries.values()):
                return _fail(f"{expected_file} is part of the dataset", 2)
            order = _by_session(entries.values())
            recorded: dict[str, Result] = {}
        else:
            recorded = {}
            expected = _read_expected(expected_file)
            for item in expected.frames:
                recorded[item.result.frame_id] = item.result
            problems = _mismatches(expected, entries)
            if problems:
                for problem in problems:
                    _fail(problem)
                return _fail("nothing was compared; record the results again with --record", 2)
            order = [entries[item.result.frame_id] for item in expected.frames]
        pipeline = load_pipeline(name)
        config = _read_config(pipeline, config_file)
    except (DatasetError, PipelineError, OSError) as error:
        return _fail(str(error), 2)

    results: list[Recorded] = []
    changed = 0
    try:
        for entry, size, result in _replay(pipeline, config, folder, order, read_image):
            # Through JSON, so it is compared as it would be stored.
            result = Result.model_validate_json(result.model_dump_json())
            results.append(Recorded(session=entry.session, result=result))
            if not record:
                found = list(differences(recorded[entry.path], result, size, tolerances))
                changed += bool(found)
                for difference in found:
                    print(f"{entry.path}: {difference}")
    except (_Stopped, ImageError) as error:
        return _fail(str(error))

    if not record:
        print(f"frames: {len(results)}, same: {len(results) - changed}, different: {changed}")
        return 1 if changed else 0
    try:
        text = Expected(version=1, frames=tuple(results)).model_dump_json(indent=2)
        _write(expected_file, (text + "\n").encode())
    except OSError as error:
        return _fail(str(error))
    print(f"recorded {len(results)} frames in {expected_file}")
    return 0


def _evaluate(
    name: str,
    index_file: Path,
    report_file: Path,
    match: Match,
    threshold: float,
    config_file: Path | None,
) -> int:
    _show_any_name()
    try:
        from vision_workbench.images import ImageError, read_image
    except ModuleNotFoundError as error:
        return _without_pillow(error)

    folder = index_file.parent
    try:
        index = load_dataset(index_file)
        if _in_dataset(report_file, index_file, index.entries):
            return _fail(f"{report_file} is part of the dataset", 2)
        # Every label file is read first, so a bad one stops the run before it starts.
        truths = {
            entry.path: _read_labels(folder, entry, match)
            for entry in index.entries
            if entry.review == "reviewed"
        }
        if not truths:
            return _fail(f"{index_file} has no frame with reviewed labels", 2)
        digest = dataset_hash(index_file, index)
        pipeline = load_pipeline(name)
        config = _read_config(pipeline, config_file)
    except (DatasetError, PipelineError, OSError) as error:
        return _fail(str(error), 2)

    splits = dict.fromkeys(sorted(entry.split for entry in index.entries if entry.path in truths))
    per_frame: dict[str, list[FrameReport]] = {split: [] for split in splits}
    try:
        # Frames without reviewed labels run too: a session may carry what it saw on them.
        order = _by_session(index.entries)
        for entry, _, result in _replay(pipeline, config, folder, order, read_image):
            labels = truths.get(entry.path)
            if labels is None:
                continue
            if result.refusal is not None:
                items = score_refused(labels.observations)
            elif match == "key":
                items = score_by_key(labels.observations, result.observations)
            else:
                items = score_by_box(labels.observations, result.observations, threshold)
            per_frame[entry.split].append(
                FrameReport(path=entry.path, refusal=result.refusal, items=tuple(items))
            )
    except (_Stopped, ImageError) as error:
        return _fail(str(error))

    entry_point = discover().get(name)
    dist = entry_point[0].dist if entry_point else None
    report = Report(
        version=2,
        pipeline=name,
        package=dist.name if dist else None,
        pipeline_version=dist.version if dist else None,
        dataset_hash=digest,
        match=match,
        threshold=threshold if match == "box" else None,
        left_out=len(index.entries) - len(truths),
        unreviewed=tuple(entry.path for entry in order if entry.path not in truths),
        splits={split: split_report(per_frame[split]) for split in splits},
    )
    try:
        _write(report_file, (report.model_dump_json(indent=2) + "\n").encode())
    except OSError as error:
        return _fail(str(error))
    print(as_text(report))
    return 0


def _read_labels(folder: Path, entry: Entry, match: Match) -> Labels:
    what = f"frame {entry.path!r}: the label file {entry.labels!r}"
    try:
        text = (folder / str(entry.labels)).read_text(encoding="utf-8-sig")
        labels = Labels.model_validate_json(text)
    except (UnicodeDecodeError, ValidationError) as error:
        raise DatasetError(f"{what} isn't valid: {error}") from error
    missing = missing_for(match, labels)
    if missing:
        raise DatasetError(f"{what}: {missing}")
    return labels


def _by_session(entries: Iterable[Entry]) -> list[Entry]:
    """Sessions in the order the index first names them, and each one's frames together."""
    entries = list(entries)
    sessions = list(dict.fromkeys(entry.session for entry in entries))
    return sorted(entries, key=lambda entry: sessions.index(entry.session))


def _in_dataset(target: Path, index_file: Path, entries: Iterable[Entry]) -> bool:
    """Whether writing `target` would overwrite a file of the dataset."""
    used = [index_file]
    for entry in entries:
        used.append(index_file.parent / entry.path)
        if entry.labels:
            used.append(index_file.parent / entry.labels)
    return target.resolve() in {path.resolve() for path in used}


class _Stopped(Exception):
    """A pipeline failed partway through a dataset. The message says where."""


def _replay(
    pipeline: Pipeline,
    config: BaseModel | None,
    folder: Path,
    entries: Iterable[Entry],
    read: Callable[[Path], NDArray[np.uint8]],
) -> Iterator[tuple[Entry, tuple[int, int], Result]]:
    """Run the frames in this order, with one pipeline session for each dataset session.

    Yields each frame's entry, width and height, and final result. A session that can finish has
    its frames yielded together, after it has revised them.
    """
    step = "opening the pipeline"
    try:
        for _, group in groupby(entries, key=lambda entry: entry.session):
            step = "opening the pipeline"
            with closing(pipeline.open(config)) as session:
                held: list[tuple[Entry, tuple[int, int], Result]] = []
                revising = can_finish(session)
                for entry in group:
                    step = entry.path
                    frame = Frame(entry.path, read(folder / entry.path))
                    result = validate_result(pipeline, frame, session.process(frame))
                    size = (frame.pixels.shape[1], frame.pixels.shape[0])
                    if revising:
                        held.append((entry, size, result))
                    else:
                        yield entry, size, result
                if revising:
                    step = "finishing"
                    frame_ids = {entry.path for entry, _, _ in held}
                    revised = finish_session(pipeline, session, frame_ids)
                    changed = {result.frame_id: result for result in revised}
                    for entry, size, result in held:
                        yield entry, size, changed.get(entry.path, result)
                step = "closing the session"
    except Exception as error:  # the pipeline's own code runs here, and any exception is a failure
        raise _Stopped(f"{step}: stopped: {type(error).__name__}: {error}") from error


def _read_expected(path: Path) -> Expected:
    if not path.is_file():
        raise DatasetError(f"no expected results at {path}; record them with --record")
    try:
        return Expected.model_validate_json(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, ValidationError) as error:
        raise DatasetError(f"{path} isn't a file of expected results: {error}") from error


def _mismatches(expected: Expected, entries: dict[str, Entry]) -> list[str]:
    """Frames that the index and the expected results don't agree on."""
    problems = []
    for frame in expected.frames:
        path = frame.result.frame_id
        if path not in entries:
            problems.append(f"frame {path!r} has an expected result, but isn't in the index")
        elif entries[path].session != frame.session:
            problems.append(
                f"frame {path!r} was recorded in session {frame.session!r}, "
                f"and is now in {entries[path].session!r}"
            )
    known = {frame.result.frame_id for frame in expected.frames}
    problems += [f"frame {path!r} has no expected result" for path in entries if path not in known]
    return problems


def _threshold(text: str) -> float:
    value = float(text)
    if not 0 < value <= 1:
        raise argparse.ArgumentTypeError(f"{text} isn't above 0 and up to 1")
    return value


def _tolerance(text: str) -> float:
    value = float(text)
    if not 0 <= value < math.inf:
        raise argparse.ArgumentTypeError(f"{text} isn't 0 or more")
    return value


def _show_any_name() -> None:
    """File names can hold characters that a Windows console or pipe can't show."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")


def _without_pillow(error: ModuleNotFoundError) -> int:
    if (error.name or "").split(".")[0] != "PIL":
        raise error
    return _fail(
        "reading images needs the optional extra `images`: install vision-workbench[images]", 2
    )


def _fail(message: str, code: int = 1) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def _read_config(pipeline: Pipeline, path: Path | None) -> BaseModel | None:
    if path is None:
        return None
    try:
        # utf-8-sig: Windows PowerShell puts a byte order mark at the start of UTF-8 files.
        return pipeline.config_model.model_validate_json(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:  # bad UTF-8, bad JSON or settings the model refuses
        raise PipelineError(f"{path} isn't a valid config: {error}") from error


def _describe(result: Result) -> str:
    if result.refusal is not None:
        return f"refused, {result.refusal.code}: {result.refusal.detail}"
    abstained = sum(seen.label is None for seen in result.observations)
    return f"ok, observations: {len(result.observations)}, abstained: {abstained}"


def _write(target: Path, data: bytes) -> None:
    """Write through a temporary file, so a crash never leaves half a file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.partial")
    try:
        partial.write_bytes(data)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
