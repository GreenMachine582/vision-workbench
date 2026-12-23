"""The worker process: what it passes on, how it fails and how it reloads."""

import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from consumer_env import REPO, ConsumerEnv

from vision_workbench.contracts import Frame
from vision_workbench.worker import (
    PipelineFailedError,
    Worker,
    WorkerCrashedError,
    WorkerError,
    WorkerTimeoutError,
    project_python,
)

# A pipeline that does what the frame's name says.
MODULE = """
import os
import subprocess
import sys
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from vision_workbench.contracts import Observation, Result


class Data(BaseModel):
    seen: int
    total: int
    captured: str
    greeting: str


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    greeting: str = "hello"
    open_seconds: float = 0
    close_fails: bool = False


def _beat() -> None:
    while True:  # so that a test can see whether this process is still running
        with Path(os.environ["BEATS"]).open("a") as beats:
            beats.write(".")
        time.sleep(0.02)


class Session:
    def __init__(self, config):
        self.config = config
        self.seen = 0

    def process(self, frame):
        self.seen += 1
        match frame.frame_id:
            case "hang":
                _beat()
            case "exit":
                os._exit(7)
            case "abort":
                os.abort()
            case "raise":
                raise RuntimeError("no luck")
            case "quit":
                sys.exit(3)
            case "print":
                print("printed \\u2713")
                os.write(1, b"written to the descriptor\\n")
                subprocess.run([sys.executable, "-c", "print('from a child')"], check=True)
                assert sys.stdin.read() == ""
            case "orphan":
                subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
                os._exit(7)
        label = "nope" if frame.frame_id == "undeclared" else "thing"
        data = Data(
            seen=self.seen,
            total=int(frame.pixels.sum()),
            captured=str(frame.captured_at),
            greeting=self.config.greeting,
        )
        seen = Observation(key="1", kind="thing", label=label, data=data.model_dump())
        return Result(frame_id=frame.frame_id, status="ok", observations=(seen,))

    def close(self):
        if self.config.close_fails:
            raise RuntimeError("stuck open")


class Pipeline:
    contract = 0
    labels = ("thing",)
    data_model = Data
    config_model = Config

    def open(self, config=None):
        config = config or Config()
        time.sleep(config.open_seconds)
        return Session(config)


PIPELINE = Pipeline()
"""


def write_pipeline(folder: Path, module: str, source: str) -> None:
    """A module and just enough metadata for its entry point to be found."""
    (folder / f"{module}.py").write_text(source, encoding="utf-8")
    info = folder / f"{module}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {module}\nVersion: 1.0\n")
    (info / "entry_points.txt").write_text(f"[vision.pipelines]\n{module} = {module}:PIPELINE\n")


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    write_pipeline(tmp_path, "scripted", MODULE)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("BEATS", str(tmp_path / "beats"))
    return tmp_path


@pytest.fixture
def worker(installed: Path) -> Iterator[Worker]:
    with Worker("scripted") as made:
        yield made


def frame(name: str, height: int = 2, width: int = 3) -> Frame:
    return Frame(name, np.ones((height, width, 3), np.uint8))


def data(worker: Worker, name: str = "a") -> dict[str, object]:
    return worker.process(frame(name)).observations[0].data


def test_a_frame_goes_to_the_session_and_its_result_comes_back(worker: Worker) -> None:
    when = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    large = Frame("large", np.full((2160, 3840, 3), 2, np.uint8), when)

    result = worker.process(large)

    assert result.frame_id == "large"
    assert result.observations[0].data == {
        "seen": 1,
        "total": 2 * 2160 * 3840 * 3,
        "captured": str(when),
        "greeting": "hello",
    }
    assert data(worker)["seen"] == 2  # the same session


def test_it_describes_the_pipeline(worker: Worker) -> None:
    info = worker.start()

    assert (info.contract, info.labels) == (0, ("thing",))
    assert (info.package, info.version) == ("scripted", "1.0")
    assert "greeting" in info.config_schema["properties"]
    assert "total" in info.data_schema["properties"]


def test_config_is_checked_and_reloading_picks_up_a_new_one(worker: Worker) -> None:
    assert data(worker)["greeting"] == "hello"
    worker.config = {"greeting": "good day"}
    worker.reload()
    assert data(worker)["greeting"] == "good day"

    worker.config = {"volume": 11}
    with pytest.raises(PipelineFailedError, match="volume"):
        worker.reload()


@pytest.mark.parametrize(
    ("name", "error", "message"),
    [
        ("exit", WorkerCrashedError, "exit code 7"),
        ("abort", WorkerCrashedError, "exit code"),
        ("quit", WorkerCrashedError, "exit code 3"),
        ("orphan", WorkerCrashedError, "exit code 7"),
        ("raise", PipelineFailedError, "RuntimeError: no luck"),
        ("undeclared", PipelineFailedError, "undeclared label 'nope'"),
    ],
)
def test_a_failure_is_reported_and_the_next_frame_runs_in_a_new_worker(
    worker: Worker, name: str, error: type[WorkerError], message: str
) -> None:
    assert data(worker)["seen"] == 1

    with pytest.raises(error, match=message):
        worker.process(frame(name))

    assert data(worker)["seen"] == 1  # a new session


def test_a_traceback_comes_with_a_pipeline_error(worker: Worker) -> None:
    with pytest.raises(PipelineFailedError) as caught:
        worker.process(frame("raise"))

    assert "scripted.py" in caught.value.traceback
    assert "\nat scripted.py, line " in str(caught.value)
    assert str(caught.value).endswith(': raise RuntimeError("no luck")')


def test_a_hang_is_stopped_and_the_next_frame_runs(installed: Path) -> None:
    beats = installed / "beats"
    with Worker("scripted", timeout=1) as worker:
        worker.start()
        with pytest.raises(WorkerTimeoutError, match="more than 1 seconds"):
            worker.process(frame("hang"))

        # The process itself is gone, not only the launcher that a Windows environment starts it by.
        time.sleep(0.2)
        before = beats.stat().st_size
        time.sleep(0.3)
        assert before == beats.stat().st_size > 0

        assert data(worker)["seen"] == 1


def test_a_hang_while_opening_is_stopped(installed: Path) -> None:
    worker = Worker("scripted", {"open_seconds": 60}, start_timeout=2)
    with worker, pytest.raises(WorkerTimeoutError):
        worker.start()


def test_a_config_that_cannot_be_sent_is_reported(installed: Path) -> None:
    with pytest.raises(WorkerError, match="JSON values"):
        Worker("scripted", {"greeting": object()}).start()


def test_what_a_pipeline_prints_goes_to_stderr(
    worker: Worker, capfd: pytest.CaptureFixture[str]
) -> None:
    assert data(worker, "print")["seen"] == 1
    assert data(worker)["seen"] == 2  # the protocol is unharmed

    out, err = capfd.readouterr()
    assert out == ""
    for line in ("printed", "written to the descriptor", "from a child"):
        assert line in err


def test_calls_from_several_threads_take_turns(worker: Worker) -> None:
    seen: list[object] = []
    threads = [threading.Thread(target=lambda: seen.append(data(worker)["seen"])) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    assert sorted(seen, key=str) == [1, 2, 3, 4, 5, 6, 7, 8]


def test_a_failure_to_close_is_reported_but_does_not_stop_a_reload(installed: Path) -> None:
    worker = Worker("scripted", {"close_fails": True})
    worker.start()
    worker.reload()

    with pytest.raises(PipelineFailedError, match="stuck open"):
        worker.close()
    worker.close()  # there is nothing left to close


def test_an_unknown_pipeline_is_reported(installed: Path) -> None:
    with pytest.raises(PipelineFailedError, match="UnknownPipelineError"):
        Worker("nothing").start()


def test_an_interpreter_that_is_not_there_is_reported(tmp_path: Path) -> None:
    with pytest.raises(WorkerError, match="can't start"):
        Worker("scripted", python=tmp_path / "python").start()
    with pytest.raises(WorkerError, match="uv sync"):
        project_python(tmp_path)


def test_an_environment_without_vision_workbench_is_reported(tmp_path: Path) -> None:
    ConsumerEnv(tmp_path, ".venv")

    with pytest.raises(WorkerCrashedError, match="check that vision-workbench is installed"):
        Worker("scripted", python=project_python(tmp_path)).start()


def test_reload_picks_up_changed_code_in_a_projects_own_environment(tmp_path: Path) -> None:
    project = tmp_path / "project"
    source = project / "src" / "own.py"
    source.parent.mkdir(parents=True)
    source.write_text(MODULE, encoding="utf-8")
    (project / "pyproject.toml").write_text(
        textwrap.dedent("""
            [project]
            name = "own"
            version = "1.0"

            [project.entry-points."vision.pipelines"]
            own = "own:PIPELINE"

            [build-system]
            requires = ["hatchling"]
            build-backend = "hatchling.build"

            [tool.hatch.build.targets.wheel]
            packages = ["src/own.py"]
            sources = ["src"]
        """),
        encoding="utf-8",
    )
    env = ConsumerEnv(project, ".venv")
    env.install(REPO, "-e", project)
    python = project_python(project)
    assert python != Path(sys.executable)

    with Worker("own", python=python) as worker:
        assert data(worker)["greeting"] == "hello"

        # The same size, and likely within the same second as the last load.
        source.write_text(MODULE.replace('= "hello"', '= "howdy"'), encoding="utf-8")
        assert data(worker)["greeting"] == "hello"  # nothing changes until a reload
        worker.reload()
        assert data(worker)["greeting"] == "howdy"

        source.write_text("def broken(:", encoding="utf-8")
        with pytest.raises(PipelineFailedError, match="SyntaxError"):
            worker.reload()
        source.write_text(MODULE, encoding="utf-8")
        assert data(worker)["greeting"] == "hello"


def test_the_process_ends_when_the_host_has_gone(worker: Worker) -> None:
    worker.start()
    process = worker._process
    assert process is not None and process.stdin is not None

    process.stdin.close()  # as the operating system does for a host that dies

    assert process.wait(10) == 0


# The same pipeline with stages: the frame's name says what it shows.
STAGED = (
    MODULE
    + """
import numpy as np


class Staged(Session):
    def process_stages(self, frame, show):
        image = frame.pixels.copy()
        match frame.frame_id:
            case "unknown":
                show("other", image)
            case "twice":
                show("colour", image)
                show("colour", image)
            case "floats":
                show("colour", image / 2)
            case "early":
                show("mask", image[:, :, 0] > 0)
            case _:
                show("grey", image[:1, :2, 0])
                show("colour", image)
                image[:] = 9  # after it was shown, so the host doesn't see this
                show("mask", image[:, :, 0] > 0)
        return self.process(frame)


class StagedPipeline(Pipeline):
    stages = ("colour", "grey", "mask")

    def open(self, config=None):
        return Staged(config or Config())


PIPELINE = StagedPipeline()
"""
)


@pytest.fixture
def staged(installed: Path) -> Iterator[Worker]:
    write_pipeline(installed, "staged", STAGED)
    with Worker("staged") as made:
        yield made


def test_stages_come_back_as_rgb_in_the_declared_order(staged: Worker) -> None:
    assert staged.start().stages == ("colour", "grey", "mask")

    result, images = staged.process_stages(frame("a"))

    assert result.frame_id == "a"
    assert [image.name for image in images] == ["colour", "grey", "mask"]
    assert [image.pixels.shape for image in images] == [(2, 3, 3), (1, 2, 3), (2, 3, 3)]
    assert [np.unique(image.pixels).tolist() for image in images] == [[1], [1], [255]]
    assert staged.process(frame("b")).observations[0].data["seen"] == 2  # the same session


def test_a_frame_may_reach_only_some_stages(staged: Worker) -> None:
    assert [image.name for image in staged.process_stages(frame("early"))[1]] == ["mask"]


def test_stages_are_not_shown_unless_asked_for(staged: Worker) -> None:
    assert staged.process(frame("unknown")).status == "ok"  # `process_stages` wasn't called


def test_a_pipeline_without_stages_has_none_to_show(worker: Worker) -> None:
    assert worker.start().stages == ()
    result, images = worker.process_stages(frame("a"))
    assert result.status == "ok" and images == ()


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("unknown", "stage 'other' is not declared"),
        ("twice", "stage 'colour' is shown twice"),
        ("floats", "not float64"),
    ],
)
def test_a_wrong_stage_is_reported(staged: Worker, name: str, message: str) -> None:
    with pytest.raises(PipelineFailedError, match=message):
        staged.process_stages(frame(name))
