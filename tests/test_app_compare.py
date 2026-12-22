"""Keeping an evaluation, and what the app says got better or worse since."""

import json
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from tictactoe.generate import generate

from vision_workbench.app.compare import compare
from vision_workbench.app.evaluation import _settings
from vision_workbench.app.server import create_app
from vision_workbench.contracts import Observation
from vision_workbench.dataset import file_hash
from vision_workbench.scoring import FrameReport, Truth, score_by_key, split_report

KEY = "the-secret-made-at-this-start"
PAGE = "/pipelines/tictactoe-board/evaluation"
FRAME = "board.png"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    scene, _ = generate(1)
    Image.fromarray(scene).save(tmp_path / FRAME)
    Image.fromarray(np.zeros((40, 60, 3), np.uint8)).save(tmp_path / "blank.png")
    return tmp_path


@pytest.fixture
def client(folder: Path) -> Iterator[TestClient]:
    app = create_app(secret=KEY, frames=folder)
    with TestClient(app, base_url="http://127.0.0.1:8790") as made:
        yield made


def label(folder: Path, observations: list[dict[str, object]]) -> None:
    """Make these the reviewed labels of the one frame."""
    (folder / "board.json").write_text(json.dumps({"observations": observations}))
    entry = {
        "path": FRAME,
        "sha256": file_hash(folder / FRAME),
        "session": "s",
        "split": "test",
        "labels": "board.json",
        "review": "reviewed",
    }
    index = {"version": 1, "entries": [entry]}
    (folder / "tictactoe-board.index.json").write_text(json.dumps(index))


def keep(client: TestClient, key: str = KEY) -> tuple[int, str]:
    reply = client.post(f"{PAGE}/keep", data={"match": "key"}, headers={"X-VW-Key": key})
    return reply.status_code, reply.text


def compared(client: TestClient, **query: str) -> str:
    reply = client.get(f"{PAGE}/compare", params=query)
    assert reply.status_code == 200
    return " ".join(reply.text.split())


def test_only_the_apps_own_pages_may_keep(client: TestClient, folder: Path) -> None:
    label(folder, [{"key": "cell:0,0", "label": "cell"}])

    assert keep(client, "guessed")[0] == 403
    assert not (folder / "tictactoe-board.kept.json").exists()
    assert "Nothing is kept yet" in compared(client)


def test_an_app_that_others_can_reach_keeps_nothing(folder: Path) -> None:
    """As in a container, which listens on 0.0.0.0 and so has no key."""
    label(folder, [{"key": "cell:0,0", "label": "cell"}])
    app = create_app(frames=folder, installed=True)
    with TestClient(app, base_url="http://127.0.0.1:8790") as client:
        assert "Keep this evaluation" not in client.get(PAGE).text
        assert keep(client, "")[0] == 403
        assert "keep anything" in compared(client)
    assert not (folder / "tictactoe-board.kept.json").exists()


def test_a_kept_evaluation_is_compared_with_the_current_one(
    client: TestClient, folder: Path
) -> None:
    label(folder, [{"key": "cell:0,0", "label": "cell"}])
    assert "Keep this evaluation" in client.get(PAGE).text

    status, text = keep(client)

    assert status == 200 and "Compare with the kept one" in text
    assert "Compare with the kept one" in client.get(PAGE).text
    page = compared(client)
    assert "All changes (0)" in page and "The settings are the same" in page


def test_changed_labels_are_not_compared(client: TestClient, folder: Path) -> None:
    label(folder, [{"key": "cell:0,0", "label": "cell"}])
    keep(client)
    label(folder, [{"key": "cell:0,0", "label": "other"}])

    page = compared(client)

    assert f"{FRAME}</a>: its labels changed" in page
    assert "there is nothing to compare" in page


def test_a_changed_image_is_not_compared(client: TestClient, folder: Path) -> None:
    label(folder, [{"key": "cell:0,0", "label": "cell"}])
    keep(client)
    Image.fromarray(generate(2)[0]).save(folder / FRAME)
    client.post("/pipelines/tictactoe-board/reload")

    assert "the image changed since it was labelled" in compared(client)


def test_a_kept_file_that_cant_be_read_says_so_and_can_be_replaced(
    client: TestClient, folder: Path
) -> None:
    label(folder, [{"key": "cell:0,0", "label": "cell"}])
    (folder / "tictactoe-board.kept.json").write_text("{")

    assert "can&#39;t be read" in compared(client)
    assert "can&#39;t be read" in client.get(PAGE).text
    assert keep(client)[0] == 200
    assert "All changes (0)" in compared(client)


def test_only_settings_that_differ_from_the_kept_ones_are_named() -> None:
    schema = {"properties": {"size": {"default": 8}, "score": {"default": 0.6}}}

    assert _settings(schema, None, {"size": 8, "score": 0.9}) == [("score", 0.6, 0.9)]


def frame(labels: dict[str, str], seen: dict[str, str | None]) -> FrameReport:
    """`labels` and `seen` map a key to a label."""
    truths = [Truth(key=key, label=each) for key, each in labels.items()]
    observations = [Observation(key=key, kind="k", label=each) for key, each in seen.items()]
    return FrameReport(path=FRAME, items=tuple(score_by_key(truths, observations)))


def test_each_change_is_better_worse_or_neither() -> None:
    labels = {"fixed": "X", "broke": "X", "quiet": "X", "other": "X", "same": "X"}
    before = frame(
        labels,
        {"fixed": "O", "broke": "X", "quiet": "O", "other": "O", "same": "X", "old": "X"},
    )
    now = frame(
        labels,
        {"fixed": "X", "broke": "O", "quiet": None, "other": "Z", "same": "X", "new": "O"},
    )
    images = {FRAME: "a"}

    found = compare(split_report([before]), images, split_report([now]), images, {})

    changes = sorted(
        (change.verdict, change.item.seen.key if change.item.seen else "")
        for change in found.changes
    )
    assert changes == [
        ("better", "fixed"),
        ("better", "old"),
        ("better", "quiet"),
        ("changed", "other"),
        ("worse", "broke"),
        ("worse", "new"),
    ]
    assert (found.before.total.correct, found.now.total.correct) == (2, 2)
    assert found.apart == []
