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
from typing import IO, Any

import numpy as np

from vision_workbench.checked import guard
from vision_workbench.contracts import Frame, Pipeline, Session
from vision_workbench.runtime import discover, load_pipeline, validate_result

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


class _Running:
    def __init__(self, name: str, checked: bool) -> None:
        self.name = name
        self.checked = checked
        self.pipeline: Pipeline | None = None
        self.session: Session | None = None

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
        }
        self.pipeline, self.session = pipeline, pipeline.open(model)
        return info

    def process(self, request: dict[str, Any], pixels: bytes) -> dict[str, Any]:
        assert self.pipeline is not None and self.session is not None
        captured = request["captured_at"]
        frame = Frame(
            request["frame_id"],
            np.frombuffer(pixels, np.uint8).reshape(request["shape"]),
            None if captured is None else datetime.fromisoformat(captured),
        )
        result = validate_result(self.pipeline, frame, self.session.process(frame))
        return {"result": result.model_dump_json()}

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
            if op == "open":
                reply = running.open(request["config"])
            elif op == "process":
                reply = running.process(request, payload)
            else:
                running.close()
            send(replies, {"ok": True, **reply})
        except Exception as error:  # the pipeline's own code runs here, and can raise anything
            message = f"{type(error).__name__}: {error}"
            send(replies, {"ok": False, "error": message, "traceback": traceback.format_exc()})


if __name__ == "__main__":
    main()
