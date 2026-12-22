"""Labelling frames in the app: what is written, who may, and what `vision evaluate` makes of it."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from tictactoe.generate import generate

from vision_workbench.app.__main__ import main
from vision_workbench.app.server import create_app
from vision_workbench.cli import main as vision
from vision_workbench.dataset import load_dataset

KEY = "the-secret-made-at-this-start"
PAGE = "/pipelines/tictactoe-board/label"
FRAME = "monday/board.png"
SQUARE = "[[1, 1], [9, 1], [9, 9], [1, 9]]"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "frames"
    (root / "monday").mkdir(parents=True)
    scene, truth = generate(1)
    assert truth.board is not None
    Image.fromarray(scene).save(root / FRAME)
    Image.fromarray(np.zeros((40, 60, 3), np.uint8)).save(root / "blank.png")
    return root


@pytest.fixture
def client(folder: Path) -> Iterator[TestClient]:
    app = create_app(secret=KEY, frames=folder, label=True)
    with TestClient(app, base_url="http://127.0.0.1:8790") as made:
        yield made


def opened(client: TestClient, frame: str = FRAME, **query: str) -> dict[str, Any]:
    """What the page's form would send back unchanged."""
    page = client.get(PAGE, params={"frame": frame, **query}).text
    form = page.split("<template>")[0]

    def hidden(name: str) -> str:
        found = re.search(f'name="{name}" value="([^"]*)"', form)
        assert found
        return found[1]

    items = re.findall(r'<li class="list-group-item">(.*?)</li>', form, re.DOTALL)
    chosen = [re.search(r'<option value="([^"]+)" selected', item) for item in items]
    return {
        "frame": frame,
        "image": hidden("image"),
        "digest": hidden("digest"),
        "key": [re.search(r'name="key" value="([^"]*)"', item)[1] for item in items],  # type: ignore[index]
        "label": [found[1] if found else "" for found in chosen],
        "polygon": re.findall(r"name=\"polygon\" value='([^']*)'", form),
    }


def save(
    client: TestClient, data: dict[str, Any], *, reviewed: bool = True, key: str = KEY
) -> tuple[int, str]:
    sent = data | ({"review": "reviewed", "looked": "yes"} if reviewed else {"review": "draft"})
    reply = client.post(PAGE, data=sent, headers={"X-VW-Key": key})
    return reply.status_code, reply.text


def entry(folder: Path, frame: str = FRAME) -> dict[str, Any]:
    index = json.loads((folder / "tictactoe-board.index.json").read_text())
    return dict(next(each for each in index["entries"] if each["path"] == frame))


def labels(folder: Path) -> list[dict[str, Any]]:
    path = folder / "labels" / "tictactoe-board" / f"{FRAME}.json"
    return list(json.loads(path.read_text())["observations"])


def written(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.rglob("*.json"))


def test_a_frame_starts_from_what_the_pipeline_saw(client: TestClient, folder: Path) -> None:
    data = opened(client)

    assert "cell:0,0" in data["key"] and "cell" in data["label"]
    assert data["digest"] == ""
    assert written(folder) == []  # looking writes nothing


def test_a_draft_stays_unreviewed_and_a_checked_frame_does_not(
    client: TestClient, folder: Path
) -> None:
    status, text = save(client, opened(client), reviewed=False)
    assert status == 200 and "draft" in text
    assert entry(folder)["review"] == "unreviewed"
    assert entry(folder)["session"] == "monday" and entry(folder)["split"] == "test"

    assert save(client, opened(client))[0] == 200
    assert entry(folder)["review"] == "reviewed"

    # Changing it again takes the review back, until the person gives it again.
    assert save(client, opened(client), reviewed=False)[0] == 200
    assert entry(folder)["review"] == "unreviewed"


def test_corrections_are_saved(client: TestClient, folder: Path) -> None:
    data = opened(client)
    for part in ("key", "label", "polygon"):
        data[part] = data[part][1:]  # one removed
    data["key"].append("added-1")
    data["label"].append("cell")
    data["polygon"].append(SQUARE)
    data["key"][0] = "renamed"

    assert save(client, data)[0] == 200

    found = labels(folder)
    assert len(found) == len(data["key"])
    assert found[0]["key"] == "renamed"
    assert found[-1] == {"label": "cell", "key": "added-1", "polygon": json.loads(SQUARE)}
    assert opened(client)["key"] == data["key"]  # the file is what opens next
    assert len(opened(client, start="pipeline")["key"]) != 0


def test_vision_evaluate_reads_what_was_saved(
    client: TestClient, folder: Path, tmp_path: Path
) -> None:
    save(client, opened(client))
    save(client, opened(client, "blank.png"), reviewed=False)
    index = folder / "tictactoe-board.index.json"
    load_dataset(index)  # hashes and label files are in order
    report = tmp_path / "report.json"

    assert vision(["evaluate", "tictactoe-board", str(index), str(report)]) == 0

    found = json.loads(report.read_text())
    assert found["left_out"] == 1
    assert found["splits"]["test"]["total"]["precision"] == 1.0


def test_a_frame_the_pipeline_refused_can_be_labelled(client: TestClient, folder: Path) -> None:
    data = opened(client, "blank.png")
    assert data["key"] == []

    assert save(client, data)[0] == 200

    saved = entry(folder, "blank.png")
    assert saved["review"] == "reviewed" and saved["session"] == "frames"


def test_reviewing_asks_about_missed_items(client: TestClient, folder: Path) -> None:
    assert "anything missed" in client.get(PAGE).text
    reply = client.post(
        PAGE, data=opened(client) | {"review": "reviewed"}, headers={"X-VW-Key": KEY}
    )

    assert reply.status_code == 422 and "anything missed" in reply.text
    assert written(folder) == []


@pytest.mark.parametrize(
    ("part", "value", "why"),
    [
        ("label", "", "no label"),
        ("polygon", "[[1, 1]]", "outline"),
        ("polygon", "nonsense", "outline"),
        ("key", "cell:0,1", "same key"),
    ],
)
def test_bad_items_are_refused(
    client: TestClient, folder: Path, part: str, value: str, why: str
) -> None:
    data = opened(client)
    data[part][data["key"].index("cell:0,0")] = value

    status, text = save(client, data)

    assert status in (409, 422) and why in text
    assert written(folder) == []


@pytest.mark.parametrize("key", ["", "wrong", KEY[:-1]])
def test_saving_needs_the_key(client: TestClient, folder: Path, key: str) -> None:
    assert save(client, opened(client), key=key)[0] == 403
    assert written(folder) == []
    assert KEY not in client.get(PAGE).text


def test_another_site_cannot_save(client: TestClient, folder: Path) -> None:
    reply = client.post(
        PAGE, data=opened(client), headers={"X-VW-Key": KEY, "origin": "http://example.com"}
    )

    assert reply.status_code == 403
    assert written(folder) == []


@pytest.mark.parametrize("frame", ["../board.png", "nope.png"])
def test_only_the_folders_frames_can_be_labelled(
    client: TestClient, folder: Path, frame: str
) -> None:
    assert save(client, opened(client) | {"frame": frame})[0] == 404
    assert written(folder) == []


def test_changes_on_disk_are_not_overwritten(client: TestClient, folder: Path) -> None:
    data = opened(client)
    save(client, data)
    before = labels(folder)

    status, text = save(client, data)  # still says there was no label file

    assert status == 409 and "changed on disk" in text
    assert labels(folder) == before

    fresh = opened(client)
    Image.fromarray(np.zeros((40, 60, 3), np.uint8)).save(folder / FRAME)
    status, text = save(client, fresh)
    assert status == 409 and "image changed" in text


def test_an_index_edited_by_hand_keeps_its_split(client: TestClient, folder: Path) -> None:
    save(client, opened(client))
    index = folder / "tictactoe-board.index.json"
    index.write_text(index.read_text().replace('"test"', '"tune"'))
    (folder / "monday" / "second.png").write_bytes((folder / FRAME).read_bytes())
    client.post("/pipelines/tictactoe-board/reload")

    save(client, opened(client, "monday/second.png"))
    save(client, opened(client))

    assert entry(folder, "monday/second.png")["split"] == "tune"
    assert entry(folder)["split"] == "tune"


def test_a_broken_index_is_left_alone(client: TestClient, folder: Path) -> None:
    data = opened(client)
    index = folder / "tictactoe-board.index.json"
    index.write_text("not an index")

    status, text = save(client, data)

    assert status == 409 and "isn&#39;t a valid index" in text
    assert index.read_text() == "not an index"
    assert "isn&#39;t a valid index" in client.get(PAGE).text


def test_a_link_out_of_the_folder_is_not_written_through(
    client: TestClient, folder: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (folder / "labels").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this system won't make links")

    status, text = save(client, opened(client))

    assert status == 409 and "outside the folder" in text
    assert list(outside.iterdir()) == []
    assert written(folder) == []


def test_without_label_there_is_nothing_to_save_to(folder: Path) -> None:
    with TestClient(
        create_app(secret=KEY, frames=folder), base_url="http://127.0.0.1:8790"
    ) as made:
        assert made.get(PAGE).status_code == 404
        assert made.post(PAGE, headers={"X-VW-Key": KEY}).status_code == 404
        assert "Label this frame" not in made.get("/pipelines/tictactoe-board/frames").text


def test_labelling_needs_a_folder_on_this_machine(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for arguments, why in (
        (["--label"], "needs --frames"),
        (["--label", "--frames", str(folder / "blank.png")], "needs --frames"),
        (["--label", "--frames", str(folder), "--host", "0.0.0.0"], "only works on 127.0.0.1"),
    ):
        with pytest.raises(SystemExit):
            main(arguments)
        assert why in capsys.readouterr().err


def test_a_drawn_polygon_is_saved_and_scored_by_box(
    client: TestClient, folder: Path, tmp_path: Path
) -> None:
    """Each cell redrawn with a corner at the middle of every side: the same box, eight points."""
    data = opened(client)
    drawn = []
    for polygon in data["polygon"]:
        corners = json.loads(polygon)
        points = []
        for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1], strict=True):
            points += [[x1, y1], [(x1 + x2) / 2, (y1 + y2) / 2]]
        drawn.append(points)
    data["polygon"] = [json.dumps(points) for points in drawn]
    report = tmp_path / "report.json"

    assert save(client, data)[0] == 200
    index = str(folder / "tictactoe-board.index.json")
    assert vision(["evaluate", "tictactoe-board", index, str(report), "--match", "box"]) == 0

    assert [len(each["polygon"]) for each in labels(folder)] == [8] * len(drawn)
    total = json.loads(report.read_text())["splits"]["test"]["total"]
    assert total["precision"] == 1.0 and total["recall"] == 1.0
