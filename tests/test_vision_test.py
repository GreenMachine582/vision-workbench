"""`vision test`: what it compares, in which order, and when it changes the expected results."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from pydantic import BaseModel

from vision_workbench import cli
from vision_workbench.contracts import Frame, Observation, Refusal, Result, Space
from vision_workbench.expected import Tolerances, differences

IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
SQUARE = ((0, 0), (10, 0), (10, 10))


class Anything(BaseModel):
    pass


def seen(**changes: Any) -> Observation:
    fields: dict[str, Any] = {
        "key": "a",
        "kind": "box",
        "label": "red",
        "score": 0.5,
        "polygon": SQUARE,
        "data": {"size": 4, "at": [1.0, 2.0], "name": "n", "on": True},
    }
    return Observation(**{**fields, **changes})


def ok(*observations: Observation, spaces: tuple[Space, ...] = (), frame: str = "f") -> Result:
    return Result(frame_id=frame, status="ok", spaces=spaces, observations=observations)


def refused(code: str, detail: str = "why", frame: str = "f") -> Result:
    refusal = Refusal(code=code, detail=detail)
    return Result(frame_id=frame, status="refused", refusal=refusal)


def compare(was: Result, now: Result) -> list[str]:
    return list(differences(was, now, (100, 50), Tolerances()))


# --- the comparison


def test_small_numeric_moves_are_not_differences() -> None:
    moved = seen(
        score=0.509,
        polygon=((0.6, 0.6), (10, 0), (10, 10)),
        data={"size": 4.0000001, "at": [1.0, 2.0], "name": "n", "on": True},
    )
    nudged = Space(name="s", to_image=((1, 0, 0.5), (0, 1, 0), (0, 0, 1)))
    # The same mapping, written at another scale.
    doubled = Space(name="s", to_image=((2, 0, 0), (0, 2, 0), (0, 0, 2)))
    was = ok(seen(), spaces=(Space(name="s", to_image=IDENTITY),))

    assert compare(was, ok(moved, spaces=(nudged,))) == []
    assert compare(was, ok(seen(), spaces=(doubled,))) == []
    assert compare(refused("no", "one"), refused("no", "two")) == []


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"kind": "disc"}, "kind was 'box', now 'disc'"),
        ({"label": "blue"}, "label was 'red', now 'blue'"),
        ({"label": None}, "label was 'red', now None"),
        ({"score": 0.52}, "score was 0.5, now 0.52"),
        ({"score": None}, "score was 0.5, now None"),
        ({"polygon": ((2, 0), (10, 0), (10, 10))}, "polygon moved by up to 2 pixels"),
        ({"polygon": ()}, "polygon had 3 points, now 0"),
    ],
)
def test_a_changed_observation_is_named(changes: dict[str, Any], said: str) -> None:
    assert compare(ok(seen()), ok(seen(**changes))) == [f"observation 'a': {said}"]


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"size": 5}, "data.size was 4, now 5"),
        ({"at": [1.0, 2.5]}, "data.at[1] was 2.0, now 2.5"),
        ({"at": [1.0]}, "data.at was [1.0, 2.0], now [1.0]"),
        ({"name": "m"}, "data.name was 'n', now 'm'"),
        ({"on": 1}, "data.on was True, now 1"),
        ({"more": 0}, "data.more is new"),
    ],
)
def test_changed_data_is_named(data: dict[str, Any], said: str) -> None:
    changed = seen(data={**seen().data, **data})

    assert compare(ok(seen()), ok(changed)) == [f"observation 'a': {said}"]


def test_changed_statuses_codes_spaces_and_keys_are_named() -> None:
    space = Space(name="s", to_image=IDENTITY)
    shifted = Space(name="s", to_image=((1, 0, 3), (0, 1, 4), (0, 0, 1)))

    assert compare(ok(), refused("dark")) == ["status was ok, now refused (dark)"]
    assert compare(refused("dark"), refused("blur")) == ["refusal code was 'dark', now 'blur'"]
    assert compare(ok(spaces=(space,)), ok(spaces=(shifted,))) == [
        "space 's': to_image moved by up to 5 pixels"
    ]
    assert compare(ok(spaces=(space,)), ok()) == ["space 's': is gone"]
    assert compare(ok(seen()), ok(seen(key="b"))) == [
        "observation 'a': is gone",
        "observation 'b': is new",
    ]


# --- the command


class Changing:
    """A pipeline whose label for each frame can be changed, and that notes its sessions."""

    contract = 0
    labels = ("red", "blue")
    data_model = Anything
    config_model = Anything

    def __init__(self) -> None:
        self.label: dict[str, str] = {}
        self.sessions: list[list[str]] = []
        self.error: Exception | None = None

    def open(self, config: Any = None) -> "Changing":
        self.sessions.append([])
        return self

    def process(self, frame: Frame) -> Result:
        if self.error:
            raise self.error
        self.sessions[-1].append(frame.frame_id)
        label = self.label.get(frame.frame_id, "red")
        return ok(seen(label=label, data={}), frame=frame.frame_id)

    def close(self) -> None:
        pass


def write_index(folder: Path, *frames: tuple[str, str]) -> Path:
    entries = []
    for path, session in frames:
        image = folder / path
        Image.new("RGB", (4, 3)).save(image)
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        entries.append(
            {
                "path": path,
                "sha256": digest,
                "session": session,
                "split": session,
                "review": "unreviewed",
            }
        )
    index = folder / "index.json"
    index.write_text(json.dumps({"version": 1, "entries": entries}), encoding="utf-8")
    return index


def vision_test(monkeypatch: pytest.MonkeyPatch, pipeline: Changing, *args: str | Path) -> int:
    monkeypatch.setattr(cli, "load_pipeline", lambda name: pipeline)
    return cli.main(["test", "p", *map(str, args)])


FRAMES = (("3.png", "monday"), ("1.png", "friday"), ("2.png", "monday"))
ORDER = [["3.png", "2.png"], ["1.png"]]


def test_recorded_results_are_replayed_in_their_recorded_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index, expected = write_index(tmp_path, *FRAMES), tmp_path / "expected.json"
    pipeline = Changing()

    assert vision_test(monkeypatch, pipeline, index, expected, "--record") == 0
    assert pipeline.sessions == ORDER

    # Listing the frames in another order doesn't change the order they are replayed in.
    write_index(tmp_path, *reversed(FRAMES))
    pipeline = Changing()
    assert vision_test(monkeypatch, pipeline, index, expected) == 0
    assert pipeline.sessions == ORDER
    assert "frames: 3, same: 3, different: 0" in capsys.readouterr().out


def test_a_difference_fails_and_leaves_the_expected_results_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index, expected = write_index(tmp_path, *FRAMES), tmp_path / "expected.json"
    pipeline = Changing()
    vision_test(monkeypatch, pipeline, index, expected, "--record")
    before = expected.read_bytes()
    pipeline.label["2.png"] = "blue"

    assert vision_test(monkeypatch, pipeline, index, expected) == 1

    out = capsys.readouterr().out
    assert "2.png: observation 'a': label was 'red', now 'blue'" in out
    assert "frames: 3, same: 2, different: 1" in out
    assert expected.read_bytes() == before

    assert vision_test(monkeypatch, pipeline, index, expected, "--record") == 0
    assert vision_test(monkeypatch, pipeline, index, expected) == 0


def test_frames_that_dont_match_the_index_stop_the_test(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index, expected = write_index(tmp_path, *FRAMES), tmp_path / "expected.json"
    pipeline = Changing()
    vision_test(monkeypatch, pipeline, index, expected, "--record")
    write_index(tmp_path, ("3.png", "monday"), ("1.png", "monday"), ("4.png", "monday"))
    pipeline.sessions.clear()

    assert vision_test(monkeypatch, pipeline, index, expected) == 2

    err = capsys.readouterr().err
    assert "'2.png' has an expected result, but isn't in the index" in err
    assert "'1.png' was recorded in session 'friday', and is now in 'monday'" in err
    assert "'4.png' has no expected result" in err
    assert pipeline.sessions == []


def test_nothing_is_recorded_or_compared_without_a_good_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index, expected = write_index(tmp_path, *FRAMES), tmp_path / "expected.json"
    pipeline = Changing()

    assert vision_test(monkeypatch, pipeline, index, expected) == 2
    assert "record them with --record" in capsys.readouterr().err
    assert vision_test(monkeypatch, pipeline, index, index, "--record") == 2
    assert vision_test(monkeypatch, pipeline, index, tmp_path / "1.png", "--record") == 2

    pipeline.error = RuntimeError("boom")
    assert vision_test(monkeypatch, pipeline, index, expected, "--record") == 1
    assert "3.png: stopped: RuntimeError: boom" in capsys.readouterr().err
    assert not expected.exists()

    expected.write_text("{}", encoding="utf-8")
    assert vision_test(monkeypatch, pipeline, index, expected) == 2
    (tmp_path / "1.png").write_bytes(b"changed")
    assert vision_test(monkeypatch, pipeline, index, expected) == 2
    assert "'1.png': the image has changed" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["-1", "nan", "inf"])
def test_a_tolerance_must_be_a_number_from_zero(value: str) -> None:
    with pytest.raises(SystemExit):
        cli.main(["test", "p", "i", "e", "--pixel-tolerance", value])


def test_a_real_pipeline_passes_against_its_own_results(tmp_path: Path) -> None:
    index, expected = write_index(tmp_path, *FRAMES), tmp_path / "expected.json"
    args = ["test", "flat-boxes", str(index), str(expected)]

    assert cli.main([*args, "--record"]) == 0
    assert cli.main(args) == 0
