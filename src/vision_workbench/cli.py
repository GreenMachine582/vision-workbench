"""The `vision` command."""

import argparse
import sys
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime

import numpy as np

from vision_workbench.contracts import Frame
from vision_workbench.runtime import load_pipeline, validate_result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vision", description="Work with vision pipelines.")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser(
        "validate",
        help="check that an installed pipeline keeps to the contract",
        description="Load a pipeline, check its schemas and run it on a blank frame. "
        "Refusing the frame is fine; raising is not.",
    )
    validate.add_argument("name", help="the pipeline's entry point name")
    args = parser.parse_args(argv)
    return _validate(args.name)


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
