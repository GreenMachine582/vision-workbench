"""The process that runs one pipeline for a `vision_workbench.worker.Worker`.

Each message is the length of a JSON header, the header, and then as many raw bytes as the header's
`bytes` says. Requests come in on stdin and replies go out on stdout, which are kept from the
pipeline: what it prints goes to stderr instead.
"""

import json
import os
import struct
import sys
import traceback
from datetime import datetime
from io import TextIOWrapper
from pathlib import Path
from typing import IO, Any, cast

import numpy as np
from numpy.typing import NDArray

from vision_workbench.authoring import AuthoringError
from vision_workbench.checked import guard
from vision_workbench.contracts import Frame, Pipeline, Result, Session, StagedSession
from vision_workbench.runtime import (
    InvalidResultError,
    PipelineError,
    can_finish,
    declared_stages,
    discover,
    finish_session,
    load_pipeline,
    validate_result,
)

PROTOCOL = 1
_LENGTH = struct.Struct(">I")


def send(stream: IO[bytes], header: dict[str, Any], payload: bytes = b"") -> None:
    text = json.dumps({**header, "bytes": len(payload)}).encode()
    for part in (_LENGTH.pack(len(text)), text, payload):
        view = memoryview(part)
        while view:  # an unbuffered pipe may take only some of it
            view = view[stream.write(view) :]
    stream.flush()


def receive(stream: IO[bytes]) -> tuple[dict[str, Any], bytes]:
    """Read one message. EOFError when the other end has gone."""
    (length,) = _LENGTH.unpack(_read(stream, _LENGTH.size))
    header = json.loads(_read(stream, length))
    return header, _read(stream, header["bytes"])


def _read(stream: IO[bytes], size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        part = stream.read(size - len(data))
        if not part:
            raise EOFError
        data += part
    return bytes(data)


def _take_over_stdio() -> tuple[IO[bytes], IO[bytes]]:
    """Keep the pipes for the protocol, and give the pipeline no input and stderr as its output."""
    requests = os.fdopen(os.dup(0), "rb")
    replies = os.fdopen(os.dup(1), "wb")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    os.dup2(2, 1)  # for native code, which writes to the descriptor and not to sys.stdout
    if isinstance(sys.stderr, TextIOWrapper):
        sys.stderr.reconfigure(errors="backslashreplace", line_buffering=True)
    sys.stdout = sys.stderr
    return requests, replies


def _stage_image(image: object) -> NDArray[np.uint8]:
    """A copy of a stage's image as RGB, so that what the pipeline does next can't change it."""
    if isinstance(image, np.ndarray) and image.size:
        if image.dtype == np.bool_:
            image = image.astype(np.uint8) * 255
        if image.dtype == np.uint8 and image.ndim == 2:
            return np.repeat(image[:, :, None], 3, axis=2)
        if image.dtype == np.uint8 and image.ndim == 3 and image.shape[2] == 3:
            return np.array(image)
    what = f"{image.dtype} {image.shape}" if isinstance(image, np.ndarray) else type(image).__name__
    raise InvalidResultError(f"a stage's image must be a mask, or grey or RGB uint8, not {what}")


class _Running:
    def __init__(self, name: str, checked: bool) -> None:
        self.name = name
        self.checked = checked
        self.pipeline: Pipeline | None = None
        self.session: Session | None = None
        self.seen: set[str] = set()
        """The frames the session has returned a result for."""

    def open(self, config: dict[str, Any] | None) -> dict[str, Any]:
        if self.checked:
            guard(self.name)
        pipeline = load_pipeline(self.name)
        model = None
        if config is not None:
            # As JSON, so that a config means the same here as in a `--config` file.
            model = pipeline.config_model.model_validate_json(json.dumps(config))
        dist = discover()[self.name][0].dist
        info = {
            "protocol": PROTOCOL,
            "contract": pipeline.contract,
            "labels": list(pipeline.labels),
            "config_schema": pipeline.config_model.model_json_schema(),
            "data_schema": pipeline.data_model.model_json_schema(),
            "package": dist.name if dist else None,
            "version": dist.version if dist else None,
            "stages": declared_stages(pipeline),
        }
        self.pipeline, self.session = pipeline, pipeline.open(model)
        # Only the session can say, as `finish` is its method and not the pipeline's.
        return info | {"finishes": can_finish(self.session)}

    def process(self, request: dict[str, Any], pixels: bytes) -> tuple[dict[str, Any], bytes]:
        assert self.pipeline is not None and self.session is not None
        captured = request["captured_at"]
        frame = Frame(
            request["frame_id"],
            np.frombuffer(pixels, np.uint8).reshape(request["shape"]),
            None if captured is None else datetime.fromisoformat(captured),
        )
        declared = declared_stages(self.pipeline) if request.get("stages") else ()
        images: dict[str, NDArray[np.uint8]] = {}

        def show(name: str, image: object) -> None:
            if name not in declared or name in images:
                why = "shown twice" if name in images else "not declared"
                raise InvalidResultError(f"stage {name!r} is {why}")
            images[name] = _stage_image(image)

        made: Result
        if declared:
            made = cast(StagedSession, self.session).process_stages(frame, show)
        else:
            made = self.session.process(frame)
        result = validate_result(self.pipeline, frame, made)
        self.seen.add(frame.frame_id)
        ordered = [(name, images[name]) for name in declared if name in images]
        reply = {
            "result": result.model_dump_json(),
            "stages": [(name, image.shape) for name, image in ordered],
        }
        return reply, b"".join(image.tobytes() for _, image in ordered)

    def finish(self) -> dict[str, Any]:
        assert self.pipeline is not None and self.session is not None
        revised = finish_session(self.pipeline, self.session, self.seen)
        return {"results": [result.model_dump_json() for result in revised]}

    def place(self, error: Exception) -> str:
        """Which line of the pipeline's own code raised, to add to the message."""
        if self.pipeline is None or isinstance(error, PipelineError):
            return ""  # those already say where, or aren't about a line
        package = discover()[self.name][0].module.split(".")[0]
        module = sys.modules.get(package)
        places = list(getattr(module, "__path__", ())) or [getattr(module, "__file__", None) or ""]
        for each in reversed(traceback.extract_tb(error.__traceback__)):
            path = Path(each.filename)
            for place in places:
                if place and path.is_relative_to(place):
                    file = path.name if path == Path(place) else path.relative_to(place).as_posix()
                    return f"\nat {file}, line {each.lineno}: {each.line}"
        return ""

    def close(self) -> None:
        session, self.session = self.session, None
        if session is not None:
            session.close()


def main() -> None:
    if sys.platform == "win32":
        import msvcrt

        # A crash must end the process, not wait behind an error dialog.
        msvcrt.SetErrorMode(msvcrt.SEM_FAILCRITICALERRORS | msvcrt.SEM_NOGPFAULTERRORBOX)
    requests, replies = _take_over_stdio()
    # Python tells a stale .pyc by the source's size and its time in whole seconds. An edit can keep
    # both, so never leave one behind for the reload to find.
    sys.dont_write_bytecode = True
    # `[--checked] NAME`. A worker too old to know `--checked` takes it for a name, and fails.
    running = _Running(sys.argv[-1], checked="--checked" in sys.argv[1:-1])
    op = None
    while op != "close":
        try:
            request, payload = receive(requests)
        except EOFError:  # the host has gone
            running.close()
            return
        op = request["op"]
        try:
            reply: dict[str, Any] = {}
            images = b""
            if op == "open":
                reply = running.open(request["config"])
            elif op == "process":
                reply, images = running.process(request, payload)
            elif op == "finish":
                reply = running.finish()
            else:
                running.close()
            send(replies, {"ok": True, **reply}, images)
        except Exception as error:  # the pipeline's own code runs here, and can raise anything
            # An AuthoringError is written to be read by itself.
            known = isinstance(error, AuthoringError)
            message = str(error) if known else f"{type(error).__name__}: {error}"
            message += running.place(error)
            send(replies, {"ok": False, "error": message, "traceback": traceback.format_exc()})


if __name__ == "__main__":
    main()
