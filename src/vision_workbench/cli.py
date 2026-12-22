"""The `vision` command."""

import argparse
import sys
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from io import TextIOWrapper
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from vision_workbench.contracts import Frame, Pipeline, Result
from vision_workbench.runtime import PipelineError, discover, load_pipeline, validate_result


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
        "write one JSON result for each image. One session handles them all, in name order.",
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
    args = parser.parse_args(argv)
    if args.command == "list":
        return _list()
    if args.command == "run":
        return _run(args.name, args.input, args.output, args.config, args.overlays)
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
    except Exception as error:  # the pipeline's own code runs here, and any exception is a failure
        print(f"{step}: FAILED: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(f"{name} is valid")
    return 0


def _run(name: str, source: Path, output: Path, config_file: Path | None, overlays: bool) -> int:
    # File names can hold characters that a Windows console or pipe can't show.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    try:
        from vision_workbench.images import ImageError, find_images, read_image
        from vision_workbench.overlay import overlay_png
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] != "PIL":
            raise
        return _fail(
            "reading images needs the optional extra `images`: install vision-workbench[images]", 2
        )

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
    read = refused = failed = 0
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
                if result.refusal is not None:
                    refused += 1
                else:
                    read += 1
                print(f"{image}: {_describe(result)}")
            step = "closing the session"
    except Exception as error:  # the pipeline's own code runs here, and any exception is a failure
        # The session may be broken, and it carries over from frame to frame, so don't go on.
        stopped = True
        failed += step in images
        _fail(f"{step}: stopped: {type(error).__name__}: {error}")

    summary = f"images: {len(images)}, read: {read}, refused: {refused}, failed: {failed}"
    not_run = len(images) - read - refused - failed
    print(f"{summary}, not run: {not_run}" if not_run else summary)
    return 1 if failed or stopped else 0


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
