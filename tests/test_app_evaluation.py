"""The evaluation page on real frames: its numbers, and what each of them leads to."""

import json
import re
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from tictactoe.generate import generate

from vision_workbench.app.server import create_app
from vision_workbench.dataset import file_hash

PAGE = "/pipelines/tictactoe-board/evaluation"
FRAME = "board.png"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    scene, _ = generate(1)
    Image.fromarray(scene).save(tmp_path / FRAME)
    Image.fromarray(np.zeros((40, 60, 3), np.uint8)).save(tmp_path / "blank.png")
    return tmp_path


def label(folder: Path, frame: str, observations: list[dict[str, object]]) -> None:
    """Write a reviewed label file, as the labelling page would."""
    index_file = folder / "tictactoe-board.index.json"
    entries = json.loads(index_file.read_text())["entries"] if index_file.exists() else []
    (folder / f"{frame}.json").write_text(json.dumps({"observations": observations}))
    entries.append(
        {
            "path": frame,
            "sha256": file_hash(folder / frame),
            "session": "s",
            "split": "test",
            "labels": f"{frame}.json",
            "review": "reviewed",
        }
    )
    index_file.write_text(json.dumps({"version": 1, "entries": entries}))


@pytest.fixture
def client(folder: Path) -> Iterator[TestClient]:
    with TestClient(create_app(frames=folder), base_url="http://127.0.0.1:8790") as made:
        yield made


def text(client: TestClient, **query: str) -> str:
    reply = client.get(PAGE, params=query)
    assert reply.status_code == 200
    return " ".join(reply.text.split())


def listed(page: str) -> int:
    found = re.search(r'id="vw-listed">.*?\((\d+)\)', page)
    assert found
    return int(found[1])


def test_without_reviewed_labels_it_says_how_to_get_a_score(client: TestClient) -> None:
    page = text(client)

    assert "none of these frames has reviewed labels" in page
    assert "for want of reviewed labels: 2" in page


def test_each_number_leads_to_its_items(client: TestClient, folder: Path) -> None:
    # The pipeline sees nine cells. One label is another, one is made up and seven are left out.
    label(
        folder,
        FRAME,
        [
            {"key": "cell:0,0", "label": "cell"},
            {"key": "cell:0,1", "label": "other"},
            {"key": "gone", "label": "cell"},
        ],
    )

    page = text(client)
    assert "1 of 9 named were right" in page and "1 of 3." in page
    assert listed(page) == 9  # everything but the one that is right
    assert listed(text(client, outcome="wrong")) == 1
    assert listed(text(client, outcome="missed")) == 1
    assert listed(text(client, outcome="extra")) == 7
    assert listed(text(client, outcome="correct", label="cell")) == 1
    assert listed(text(client, truth="other", said="cell")) == 1
    assert listed(text(client, truth="cell", said="")) == 1
    assert "Back to all to review" in text(client, label="other")


def test_labels_that_share_no_key_point_to_matching_by_box(
    client: TestClient, folder: Path
) -> None:
    label(folder, FRAME, [{"key": "added-1", "label": "cell"}])

    assert "so nothing was paired" in text(client)


def test_refused_frames_are_listed_and_changed_ones_left_out(
    client: TestClient, folder: Path
) -> None:
    label(folder, "blank.png", [])
    label(folder, FRAME, [])
    Image.fromarray(np.zeros((10, 10, 3), np.uint8)).save(folder / FRAME)

    page = text(client, outcome="refused")

    assert listed(page) == 1 and "Refused:" in page
    assert f"{FRAME}: the image changed since it was labelled" in page


def test_matching_that_the_labels_cant_do_is_explained(client: TestClient, folder: Path) -> None:
    label(folder, FRAME, [{"key": "cell:0,0", "label": "cell"}])

    page = text(client, match="box")

    assert "polygon" in page and "Match by key instead" in page


def test_a_broken_index_is_reported_and_nothing_is_written(
    client: TestClient, folder: Path
) -> None:
    index = folder / "tictactoe-board.index.json"
    index.write_text("{")

    assert "isn&#39;t a valid index" in text(client)
    assert index.read_text() == "{"
