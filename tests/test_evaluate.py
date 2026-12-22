"""`vision evaluate`: which frames it runs and scores, and what the report says."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from pydantic import BaseModel

from vision_workbench import cli
from vision_workbench.contracts import Frame, Observation, Refusal, Result
from vision_workbench.scoring import Labels, Report

DOC = Path(__file__).resolve().parent.parent / "docs" / "datasets.md"


def test_the_docs_label_file_is_valid() -> None:
    blocks = re.findall(r"^```json\n(.*?)^```$", DOC.read_text(encoding="utf-8"), re.M | re.S)

    assert len(Labels.model_validate_json(blocks[-1]).observations) == 2


class Anything(BaseModel):
    pass


class Reader:
    """Sees one X with the key "a" on every frame, and refuses the frames it is told to."""

    contract = 0
    labels = ("X", "O")
    data_model = Anything
    config_model = Anything

    def __init__(self, refuse: set[str] | None = None) -> None:
        self.refuse = refuse or set()
        self.sessions: list[list[str]] = []

    def open(self, config: Any = None) -> "Reader":
        self.sessions.append([])
        return self

    def process(self, frame: Frame) -> Result:
        self.sessions[-1].append(frame.frame_id)
        if frame.frame_id in self.refuse:
            refusal = Refusal(code="dark", detail="")
            return Result(frame_id=frame.frame_id, status="refused", refusal=refusal)
        seen = Observation(key="a", kind="thing", label="X")
        return Result(frame_id=frame.frame_id, status="ok", observations=(seen,))

    def close(self) -> None:
        pass


# (path, session, split, review, what is labelled)
FRAMES = (
    ("1.png", "monday", "tune", "reviewed", ["X"]),
    ("2.png", "friday", "test", "reviewed", ["O"]),
    ("3.png", "monday", "tune", "unreviewed", ["O"]),
    ("4.png", "friday", "test", "reviewed", ["X"]),
)


def write_dataset(folder: Path, frames: Any = FRAMES) -> Path:
    entries = []
    for path, session, split, review, labelled in frames:
        image = folder / path
        Image.new("RGB", (4, 3)).save(image)
        truth = [{"key": "a", "label": label} for label in labelled]
        (folder / f"{path}.json").write_text(json.dumps({"observations": truth}), encoding="utf-8")
        entries.append(
            {
                "path": path,
                "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                "session": session,
                "split": split,
                "labels": f"{path}.json",
                "review": review,
            }
        )
    index = folder / "index.json"
    index.write_text(json.dumps({"version": 1, "entries": entries}), encoding="utf-8")
    return index


def evaluate(monkeypatch: pytest.MonkeyPatch, pipeline: Reader, *args: str | Path) -> int:
    monkeypatch.setattr(cli, "load_pipeline", lambda name: pipeline)
    return cli.main(["evaluate", "p", *map(str, args)])


def test_the_report_counts_each_split_and_label(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index, report = write_dataset(tmp_path), tmp_path / "report.json"
    pipeline = Reader(refuse={"4.png"})

    assert evaluate(monkeypatch, pipeline, index, report) == 0

    # The unreviewed frame runs, in its session's place, but isn't scored.
    assert pipeline.sessions == [["1.png", "3.png"], ["2.png", "4.png"]]
    found = json.loads(report.read_text(encoding="utf-8"))
    assert (found["left_out"], found["match"], found["threshold"]) == (1, "key", None)
    tune, test = found["splits"]["tune"], found["splits"]["test"]
    assert (tune["frames"], tune["total"]["correct"], tune["total"]["wrong"]) == (1, 1, 0)
    assert (test["frames"], test["refused"], test["labelled_on_refused"]) == (2, 1, 1)
    assert test["total"]["wrong"] == 1
    assert test["total"]["missed"] == 0
    assert list(test["labels"]) == ["O"]

    text = capsys.readouterr().out
    assert "left out, not reviewed: 1" in text
    assert "split test: 2 frames, 1 refused (with 1 labelled)" in text
    assert "  all          0      1       0      0          0      0.000   0.000" in text


def test_the_report_records_the_pipelines_version_and_the_datasets_hash(tmp_path: Path) -> None:
    index, report = write_dataset(tmp_path), tmp_path / "report.json"

    def digest() -> str:
        assert cli.main(["evaluate", "flat-boxes", str(index), str(report)]) == 0
        found = json.loads(report.read_text(encoding="utf-8"))
        assert found["package"] == "flat-boxes"
        assert found["pipeline_version"]
        return str(found["dataset_hash"])

    first = digest()
    # The index's layout doesn't matter, but what a label file says does.
    index.write_text(json.dumps(json.loads(index.read_text()), indent=4), encoding="utf-8")
    assert digest() == first
    (tmp_path / "1.png.json").write_text('{"observations": []}', encoding="utf-8")
    assert digest() != first


def test_every_count_can_be_traced_to_frames_and_items(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    index, report = write_dataset(tmp_path), tmp_path / "report.json"

    assert evaluate(monkeypatch, Reader(refuse={"4.png"}), index, report) == 0

    found = Report.model_validate_json(report.read_bytes())
    assert (found.version, found.unreviewed) == (2, ("3.png",))
    wrong, refused = found.splits["test"].per_frame
    assert (wrong.path, wrong.refusal) == ("2.png", None)
    (item,) = wrong.items
    assert (item.outcome, item.label) == ("wrong", "O")
    assert item.expected is not None and item.seen is not None
    assert (item.expected.label, item.seen.label, item.seen.key) == ("O", "X", "a")
    assert refused.path == "4.png"
    assert refused.refusal is not None and refused.refusal.code == "dark"
    assert [(each.outcome, each.seen) for each in refused.items] == [("refused", None)]


def test_a_version_1_report_can_still_be_read() -> None:
    counts = {"correct": 1, "wrong": 0, "missed": 0, "extra": 0, "abstained": 0}
    shares = {"precision": 1.0, "recall": 1.0}
    split = {"frames": 1, "refused": 0, "labelled_on_refused": 0}
    old = {
        "version": 1,
        "pipeline": "p",
        "package": None,
        "pipeline_version": None,
        "dataset_hash": "0",
        "match": "key",
        "threshold": None,
        "left_out": 0,
        "splits": {"test": {**split, "total": counts | shares, "labels": {}}},
    }

    found = Report.model_validate_json(json.dumps(old))

    assert found.splits["test"].total.precision == 1.0
    assert (found.unreviewed, found.splits["test"].per_frame) == ((), ())


@pytest.mark.parametrize(
    ("spoil", "said"),
    [
        ("{}", "isn't valid"),
        ('{"observations": [{"label": "X"}]}', "has no key"),
    ],
)
def test_a_bad_label_file_stops_before_the_pipeline_runs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    spoil: str,
    said: str,
) -> None:
    index, report = write_dataset(tmp_path), tmp_path / "report.json"
    (tmp_path / "2.png.json").write_text(spoil, encoding="utf-8")
    pipeline = Reader()

    assert evaluate(monkeypatch, pipeline, index, report) == 2

    err = capsys.readouterr().err
    assert "frame '2.png'" in err
    assert said in err
    assert pipeline.sessions == []
    assert not report.exists()


def test_nothing_runs_without_reviewed_labels_or_onto_the_dataset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index, pipeline = write_dataset(tmp_path), Reader()

    assert evaluate(monkeypatch, pipeline, index, tmp_path / "1.png.json") == 2
    write_dataset(tmp_path, [FRAMES[2]])
    assert evaluate(monkeypatch, pipeline, index, tmp_path / "report.json") == 2

    assert "no frame with reviewed labels" in capsys.readouterr().err
    assert pipeline.sessions == []


@pytest.mark.parametrize("value", ["0", "1.5", "nan"])
def test_a_threshold_must_be_above_zero_and_up_to_one(value: str) -> None:
    with pytest.raises(SystemExit):
        cli.main(["evaluate", "p", "i", "r", "--match", "box", "--threshold", value])
