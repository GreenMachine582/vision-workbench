"""`finish`: a session may revise earlier results, and every host takes the revised ones."""

import hashlib
import json
from collections.abc import Collection, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from vision_workbench import cli
from vision_workbench.app.server import create_app
from vision_workbench.contracts import Frame
from vision_workbench.runtime import (
    InvalidResultError,
    finish_session,
    load_pipeline,
    validate_result,
)
from vision_workbench.worker import PipelineFailedError, Worker

# Refuses a frame named "early..." until the end. Other names choose what `finish` does wrong.
MODULE = """
from pydantic import BaseModel

from vision_workbench.contracts import Observation, Refusal, Result


class Data(BaseModel):
    pass


class Config(BaseModel):
    pass


class Session:
    def __init__(self):
        self.seen = []

    def process(self, frame):
        self.seen.append(frame.frame_id)
        if frame.frame_id[:5] == "early":
            refusal = Refusal(code="not-yet", detail="needs a later frame")
            return Result(frame_id=frame.frame_id, status="refused", refusal=refusal)
        return Result(frame_id=frame.frame_id, status="ok")

    def finish(self):
        if "raise.png" in self.seen:
            raise RuntimeError("no luck")
        found = (Observation(key="1", kind="thing", label="thing"),)
        if "undeclared.png" in self.seen:
            found = (Observation(key="1", kind="thing", label="nope"),)
        names = [name for name in self.seen if name[:5] == "early"]
        if "stranger.png" in self.seen:
            names = ["never-seen.png"]
        if "twice.png" in self.seen:
            names = names * 2
        revised = [Result(frame_id=name, status="ok", observations=found) for name in names]
        return None if "nothing.png" in self.seen else revised

    def close(self):
        pass


class Pipeline:
    contract = 0
    labels = ("thing",)
    data_model = Data
    config_model = Config

    def open(self, config=None):
        return Session()


PIPELINE = Pipeline()
"""


@pytest.fixture(autouse=True)
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "installed"
    folder.mkdir()
    (folder / "revising.py").write_text(MODULE, encoding="utf-8")
    info = folder / "revising-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: revising\nVersion: 1.0\n")
    (info / "entry_points.txt").write_text("[vision.pipelines]\nrevising = revising:PIPELINE\n")
    monkeypatch.syspath_prepend(str(folder))
    monkeypatch.setenv("PYTHONPATH", str(folder))


def images(folder: Path, *names: str) -> Path:
    folder.mkdir(exist_ok=True)
    for name in names:
        Image.new("RGB", (8, 6)).save(folder / name)
    return folder


def frame(name: str) -> Frame:
    return Frame(name, np.zeros((6, 8, 3), np.uint8))


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def finished(*names: str, known: Collection[str] | None = None) -> list[str]:
    pipeline = load_pipeline("revising")
    with closing(pipeline.open()) as session:
        for name in names:
            validate_result(pipeline, frame(name), session.process(frame(name)))
        return [each.frame_id for each in finish_session(pipeline, session, known or names)]


def test_only_the_revised_frames_come_back() -> None:
    assert finished("early.png", "later.png") == ["early.png"]


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("undeclared.png", "undeclared label"),
        ("stranger.png", "no result to replace"),
        ("twice.png", "twice"),
        ("nothing.png", "not a sequence"),
    ],
)
def test_a_wrong_revision_is_refused(name: str, message: str) -> None:
    with pytest.raises(InvalidResultError, match=message):
        finished("early.png", name)


def test_run_rewrites_the_revised_results_and_their_overlays(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    frames = images(tmp_path / "frames", "early.png", "later.png")
    out = tmp_path / "out"

    assert cli.main(["run", "revising", str(frames), str(out), "--overlays"]) == 0

    printed = capsys.readouterr().out
    assert "early.png: refused, not-yet" in printed
    assert "early.png: revised: ok, observations: 1" in printed
    assert "images: 2, read: 2, refused: 0, failed: 0, revised: 1" in printed
    assert read(out / "early.png.json")["status"] == "ok"
    assert (out / "early.png.overlay.png").is_file()


def test_run_keeps_the_first_results_when_finish_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    frames = images(tmp_path / "frames", "early.png", "raise.png")

    assert cli.main(["run", "revising", str(frames), str(tmp_path / "out")]) == 1

    assert "finishing: stopped: RuntimeError: no luck" in capsys.readouterr().err
    assert read(tmp_path / "out" / "early.png.json")["status"] == "refused"


def test_validate_calls_finish(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["validate", "revising"]) == 0
    assert "finish: ok, 0 revised" in capsys.readouterr().out


def test_a_dataset_is_recorded_and_scored_on_the_final_results(tmp_path: Path) -> None:
    images(tmp_path, "early.png", "later.png")
    label = {"observations": [{"key": "1", "label": "thing"}]}
    (tmp_path / "early.json").write_text(json.dumps(label), encoding="utf-8")
    entries = [
        {
            "path": name,
            "sha256": hashlib.sha256((tmp_path / name).read_bytes()).hexdigest(),
            "session": "s",
            "split": "test",
            "review": "unreviewed",
        }
        for name in ("early.png", "later.png")
    ]
    entries[0] |= {"labels": "early.json", "review": "reviewed"}
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"version": 1, "entries": entries}), encoding="utf-8")
    expected, report = tmp_path / "expected.json", tmp_path / "report.json"

    assert cli.main(["test", "revising", str(index), str(expected), "--record"]) == 0
    assert cli.main(["test", "revising", str(index), str(expected)]) == 0
    assert cli.main(["evaluate", "revising", str(index), str(report)]) == 0

    results = [each["result"] for each in read(expected)["frames"]]
    assert [each["status"] for each in results] == ["ok", "ok"]
    assert read(report)["splits"]["test"]["total"]["correct"] == 1


def test_a_worker_ends_the_session_when_it_finishes() -> None:
    with Worker("revising") as worker:
        assert worker.finish() == ()  # nothing is running
        assert worker.start().finishes
        worker.process(frame("early.png"))

        assert [each.status for each in worker.finish()] == ["ok"]
        assert worker.finish() == ()

        worker.process(frame("later.png"))  # in a new session, which has not seen "early.png"
        assert worker.finish() == ()


def test_a_worker_reports_a_finish_that_fails() -> None:
    with Worker("revising") as worker:
        worker.process(frame("raise.png"))
        with pytest.raises(PipelineFailedError, match="no luck"):
            worker.finish()


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    folder = images(tmp_path / "frames", "early.png", "later.png")
    with TestClient(create_app(frames=folder), base_url="http://127.0.0.1:8790") as made:
        yield made


def test_the_app_shows_the_revised_result_and_says_so(client: TestClient) -> None:
    page = client.get("/pipelines/revising/frames?frame=early.png").text
    assert "revised after the last frame" in page
    assert "Refused:" not in page

    other = client.get("/pipelines/revising/frames?frame=later.png").text
    assert "revised after the last frame" not in other


def test_the_app_keeps_first_results_and_warns_when_finish_fails(
    client: TestClient, tmp_path: Path
) -> None:
    images(tmp_path / "frames", "raise.png")

    page = client.get("/pipelines/revising/frames?frame=early.png").text

    assert "These are first results." in page and "no luck" in page
    assert "Refused:" in page
