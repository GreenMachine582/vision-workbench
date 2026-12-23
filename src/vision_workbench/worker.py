"""Run a pipeline in its own process, so that a crash or a hang in it can't take the host down.

This is **not a sandbox**: the pipeline runs with all of the host's permissions.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import numpy as np
from numpy.typing import NDArray

from vision_workbench.contracts import Frame, Result
from vision_workbench.runtime import PipelineError
from vision_workbench.worker_child import PROTOCOL, receive, send

_POLL = 0.05  # how often to look whether the process has exited
_GRACE = 5.0  # for a process that should be exiting


class WorkerError(PipelineError):
    """The worker couldn't do what was asked. Its process has been stopped."""


class PipelineFailedError(WorkerError):
    """The pipeline raised, couldn't be loaded or returned an invalid result."""

    def __init__(self, message: str, traceback: str = "") -> None:
        super().__init__(message)
        self.traceback = traceback
        """The traceback from the worker, to show to whoever is writing the pipeline."""


class WorkerCrashedError(WorkerError):
    """The worker process ended without replying."""


class WorkerTimeoutError(WorkerError):
    """The pipeline took too long."""


@dataclass(frozen=True)
class PipelineInfo:
    """What a host needs to know about the pipeline without importing it."""

    contract: int
    labels: tuple[str, ...]
    config_schema: dict[str, Any]
    data_schema: dict[str, Any]
    package: str | None
    version: str | None
    stages: tuple[str, ...] = ()
    """The stages it can show, in order. Empty when it has none."""
    finishes: bool = False
    """Whether its session may revise earlier results, with `Worker.finish`."""


@dataclass(frozen=True, eq=False)
class StageImage:
    """What a pipeline showed at one stage. `pixels` is RGB, uint8, height x width x 3."""

    name: str
    pixels: NDArray[np.uint8]


def project_python(project: Path) -> Path:
    """The interpreter of the environment in `project`/.venv, as `uv sync` makes it."""
    names = ("Scripts", "python.exe") if sys.platform == "win32" else ("bin", "python")
    python = project.joinpath(".venv", *names)
    if not python.is_file():
        raise WorkerError(f"no environment in {project}; run `uv sync` there")
    return python.absolute()  # not resolved: following the link would leave the environment


class Worker:
    """One pipeline, open in one session, in its own process.

    The process starts when it is first needed. After any `WorkerError` it is gone, along with what
    the session had learned, and the next call starts a new one. Calls from several threads wait
    their turn.
    """

    def __init__(
        self,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        python: Path | str = sys.executable,
        timeout: float = 10.0,
        start_timeout: float = 60.0,
        checked: bool = False,
    ) -> None:
        """`config` is the pipeline's settings as JSON values. `python` is the interpreter of the
        environment the pipeline is installed in, which needs vision-workbench too. `timeout` is
        the seconds allowed for a frame, and `start_timeout` for importing and opening. With
        `checked`, code outside the allowlist is refused instead of imported.
        """
        self.name = name
        self.config = config
        """Read when the process starts, so call `reload` after changing it."""
        self.python = str(python)
        self.timeout = timeout
        self.start_timeout = start_timeout
        self.checked = checked
        self._process: subprocess.Popen[bytes] | None = None
        self._talking: threading.Thread | None = None
        self._info: PipelineInfo | None = None
        self._frames = 0  # how many the session has read
        self._lock = threading.RLock()

    def start(self) -> PipelineInfo:
        """Start the process and open the pipeline, unless that is done already."""
        with self._lock:
            if self._process is not None and self._info is not None:
                return self._info
            config = None if self.config is None else dict(self.config)
            try:
                json.dumps(config)
            except (TypeError, ValueError) as error:
                raise WorkerError(f"the config isn't made of JSON values: {error}") from error
            environment = dict(os.environ)
            if self.python != sys.executable:  # the host's paths don't belong in another one
                for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
                    environment.pop(name, None)
            # -P: don't import from the folder the host happens to be in.
            command = [self.python, "-P", "-m", "vision_workbench.worker_child"]
            command += ["--checked", self.name] if self.checked else [self.name]
            try:
                self._process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    bufsize=0,
                    env=environment,
                )
            except OSError as error:
                raise WorkerError(f"can't start {self.python}: {error}") from error
            try:
                reply, _ = self._exchange({"op": "open", "config": config}, b"", self.start_timeout)
            except WorkerCrashedError as error:
                raise WorkerCrashedError(
                    f"{error} while starting; see its output, and check that vision-workbench is "
                    f"installed for {self.python}"
                ) from error
            if reply["protocol"] != PROTOCOL:
                self._kill()
                raise WorkerError(
                    f"the pipeline's environment speaks worker protocol {reply['protocol']}, and "
                    f"this one speaks {PROTOCOL}; install the same vision-workbench in both"
                )
            self._frames = 0
            self._info = PipelineInfo(
                contract=reply["contract"],
                labels=tuple(reply["labels"]),
                config_schema=reply["config_schema"],
                data_schema=reply["data_schema"],
                package=reply["package"],
                version=reply["version"],
                stages=tuple(reply.get("stages", ())),  # an older worker says nothing of them
                finishes=reply.get("finishes", False),  # nor of this
            )
            return self._info

    def process(self, frame: Frame) -> Result:
        """Run one frame, and return the result once it has been checked against the pipeline."""
        return self._process_frame(frame, stages=False)[0]

    def process_stages(self, frame: Frame) -> tuple[Result, tuple[StageImage, ...]]:
        """Like `process`, and also return the image of each stage the pipeline reached.

        A pipeline with no stages is run as usual and returns none.
        """
        return self._process_frame(frame, stages=True)

    def _process_frame(
        self, frame: Frame, *, stages: bool
    ) -> tuple[Result, tuple[StageImage, ...]]:
        with self._lock:
            self.start()
            request = {
                "op": "process",
                "frame_id": frame.frame_id,
                "shape": frame.pixels.shape,
                "captured_at": frame.captured_at and frame.captured_at.isoformat(),
                "stages": stages,
            }
            reply, payload = self._exchange(request, frame.pixels.tobytes(), self.timeout)
            self._frames += 1
            images, start = [], 0
            for name, shape in reply.get("stages", ()):
                size = shape[0] * shape[1] * shape[2]
                pixels = np.frombuffer(payload, np.uint8, size, start).reshape(shape)
                images.append(StageImage(name, pixels))
                start += size
            return Result.model_validate_json(reply["result"]), tuple(images)

    def finish(self) -> tuple[Result, ...]:
        """End the session and return the results it revises, each replacing an earlier one.

        The worker is then closed, and the next call starts a new session. When the session can't
        finish, or no process is running, nothing happens and nothing is returned. It may take as
        long as `timeout` for every frame the session has read.
        """
        with self._lock:
            if self._process is None or self._info is None or not self._info.finishes:
                return ()
            limit = self.timeout * max(1, self._frames)
            reply, _ = self._exchange({"op": "finish"}, b"", limit)
            revised = tuple(Result.model_validate_json(each) for each in reply["results"])
            with suppress(WorkerError):  # the results are here, whatever closing does
                self.close()
            return revised

    def reload(self) -> PipelineInfo:
        """Replace the process, so that changed code and config are picked up."""
        with self._lock:
            with suppress(WorkerError):  # the old code is being thrown away, broken or not
                self.close()
            return self.start()

    def close(self) -> None:
        """Close the session and end the process. The worker can be used again afterwards."""
        with self._lock:
            if self._process is None:
                return
            if self._process.poll() is None:
                self._exchange({"op": "close"}, b"", self.timeout)
                # It may not exit: a thread of the pipeline's can still be running.
                with suppress(subprocess.TimeoutExpired):
                    self._process.wait(_GRACE)
            self._kill()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            self.close()
        except WorkerError:
            if error is None:  # don't hide the error that is already on its way
                raise

    def _exchange(
        self, request: dict[str, Any], payload: bytes, timeout: float
    ) -> tuple[dict[str, Any], bytes]:
        """Send a request and wait for its reply. Any failure stops the process."""
        process = self._process
        assert process is not None and process.stdin and process.stdout
        stdin, stdout = process.stdin, process.stdout
        box: queue.SimpleQueue[tuple[dict[str, Any], bytes] | None] = queue.SimpleQueue()

        def talk() -> None:
            try:
                send(stdin, request, payload)
                box.put(receive(stdout))
            except (OSError, EOFError, ValueError):
                box.put(None)

        # On a thread, because a pipe can't be read or written with a time limit on Windows.
        self._talking = threading.Thread(target=talk, daemon=True)
        try:
            self._talking.start()
            deadline = time.monotonic() + timeout
            while True:
                try:
                    reply = box.get(timeout=_POLL)
                    break
                except queue.Empty:
                    pass
                if process.poll() is not None:
                    # A process that the pipeline started can hold the pipes open after it.
                    try:
                        reply = box.get(timeout=1)
                    except queue.Empty:
                        reply = None
                    break
                if time.monotonic() > deadline:
                    raise WorkerTimeoutError(f"{self.name!r} took more than {timeout:g} seconds")
            if reply is None:
                try:
                    code: int | None = process.wait(_GRACE)
                except subprocess.TimeoutExpired:
                    code = None
                how = "stopped replying" if code is None else f"ended with exit code {code}"
                raise WorkerCrashedError(f"the worker for {self.name!r} {how}")
            header, received = reply
            if not header["ok"]:
                raise PipelineFailedError(header["error"], header["traceback"])
        except BaseException:  # an interrupt too: the process is in the middle of a request
            self._kill()
            raise
        return header, received

    def _kill(self) -> None:
        process, self._process, self._info = self._process, None, None
        if process is None:
            return
        process.kill()
        process.wait()
        if self._talking is not None:
            self._talking.join(1)
            if self._talking.is_alive():  # closing a pipe that is being read would wait for it
                return
        for pipe in (process.stdin, process.stdout):
            if pipe is not None:
                pipe.close()
