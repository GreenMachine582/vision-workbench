"""Each pipeline's own folder of images: who may choose it, and what it runs on."""

import json
import re
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from tictactoe_images import generate

from vision_workbench.app import folders, new_pipeline
from vision_workbench.app.__main__ import main
from vision_workbench.app.folders import example_of
from vision_workbench.app.server import create_app

KEY = "the-secret-made-at-this-start"
BOARD = "/pipelines/tictactoe-board"
PIECES = "/pipelines/tictactoe-pieces"


def images(root: Path, name: str, *seeds: int) -> Path:
    folder = root / name
    folder.mkdir()
    for seed in seeds:
        Image.fromarray(generate(seed)[0]).save(folder / f"{name}-{seed}.png")
    return folder


@pytest.fixture(autouse=True)
def no_examples(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests are about pipelines that ship no images, as a person's own don't."""
    if "examples" not in request.node.name:
        monkeypatch.setattr(folders, "example_of", lambda pipeline: None)


@pytest.fixture
def boards(tmp_path: Path) -> Path:
    return images(tmp_path, "boards", 1)


@pytest.fixture
def pieces(tmp_path: Path) -> Path:
    return images(tmp_path, "pieces", 2)


@pytest.fixture
def chosen(tmp_path: Path) -> Path:
    return tmp_path / "state" / "folders.json"


def start(chosen: Path, shared: Path | None = None, *, label: bool = False) -> TestClient:
    app = create_app(secret=KEY, frames=shared, label=label, chosen=chosen)
    return TestClient(app, base_url="http://127.0.0.1:8790")


@pytest.fixture
def client(chosen: Path) -> Iterator[TestClient]:
    with start(chosen) as made:
        yield made


def choose(
    client: TestClient, pipeline: str, folder: object, key: str = KEY, **headers: str
) -> tuple[int, str]:
    reply = client.post(
        f"{pipeline}/folder", data={"folder": str(folder)}, headers={"X-VW-Key": key, **headers}
    )
    return reply.status_code, reply.text


def test_a_pipeline_without_a_folder_says_so_and_runs_on_nothing(
    chosen: Path, boards: Path
) -> None:
    with start(chosen, shared=boards) as client:  # --frames is only offered
        page = client.get(f"{BOARD}/frames").text

        assert "No image folder yet" in page and "boards-1.png" not in page
        assert f'value="{boards}"' in page
        image = {"frame": "boards-1.png", "pipeline": "tictactoe-board"}
        assert client.get("/frame-image", params=image).status_code == 404
    assert not chosen.exists()


def test_each_pipeline_runs_on_its_own_folder_and_it_is_remembered(
    client: TestClient, chosen: Path, boards: Path, pieces: Path
) -> None:
    assert choose(client, BOARD, f'"{boards}"')[0] == 200  # as Explorer copies a path
    assert choose(client, PIECES, pieces)[0] == 200

    for each in (client, start(chosen)):  # and after a restart
        board_page = each.get(f"{BOARD}/frames").text
        assert "boards-1.png" in board_page and "pieces-2.png" not in board_page
        pieces_page = each.get(f"{PIECES}/frames").text
        assert "pieces-2.png" in pieces_page and "boards-1.png" not in pieces_page

    image = {"frame": "boards-1.png", "pipeline": "tictactoe-board"}
    reply = client.get("/frame-image", params=image)
    assert Image.open(BytesIO(reply.content)).format == "PNG"
    other = {"frame": "boards-1.png", "pipeline": "tictactoe-pieces"}
    assert client.get("/frame-image", params=other).status_code == 404


def test_another_folder_replaces_what_was_shown(
    client: TestClient, boards: Path, pieces: Path
) -> None:
    choose(client, BOARD, boards)
    assert "boards-1.png" in client.get(f"{BOARD}/frames").text

    choose(client, BOARD, pieces)

    page = client.get(f"{BOARD}/frames").text
    assert "pieces-2.png" in page and "boards-1.png" not in page


def test_only_the_apps_own_pages_may_choose(client: TestClient, chosen: Path, boards: Path) -> None:
    assert choose(client, BOARD, boards, key="")[0] == 403
    assert choose(client, BOARD, boards, key="guess")[0] == 403
    assert choose(client, BOARD, boards, origin="http://example.com")[0] == 403
    assert choose(client, BOARD, boards, **{"sec-fetch-site": "cross-site"})[0] == 403
    assert choose(client, BOARD, boards, host="example.com:8790")[0] == 403
    assert not chosen.exists()


@pytest.mark.parametrize("folder", ["", "relative/folder", "~nobody-here/x", "a\0b"])
def test_a_path_that_cannot_be_used_is_refused(
    client: TestClient, chosen: Path, folder: str
) -> None:
    assert choose(client, BOARD, folder)[0] == 422
    assert not chosen.exists()


def test_a_missing_or_empty_folder_is_refused(client: TestClient, tmp_path: Path) -> None:
    assert choose(client, BOARD, tmp_path / "nope")[0] == 422
    status, text = choose(client, BOARD, tmp_path)
    assert status == 422 and "no images" in text
    assert choose(client, "/pipelines/nope", tmp_path)[0] == 404


def test_a_folder_that_has_gone_is_reported(client: TestClient, boards: Path) -> None:
    choose(client, BOARD, boards)
    for each in boards.iterdir():
        each.unlink()
    boards.rmdir()

    page = client.get(f"{BOARD}/frames").text

    assert "no such file or folder" in page and "Change image folder" in page


def test_labels_stay_in_the_folder_of_their_images(
    chosen: Path, boards: Path, pieces: Path
) -> None:
    with start(chosen, label=True) as client:
        assert "no image folder yet" in client.get(f"{BOARD}/label").text
        choose(client, BOARD, boards)
        page = client.get(f"{BOARD}/label").text.split("<template>")[0]
        hidden = dict(re.findall(r'name="(image|digest)" value="([^"]*)"', page))
        draft = {"frame": "boards-1.png", "review": "draft"} | hidden
        saved = client.post(f"{BOARD}/label", data=draft, headers={"X-VW-Key": KEY})

        assert saved.status_code == 200
        assert (boards / "tictactoe-board.index.json").is_file()

        choose(client, BOARD, pieces)
        assert "0 of 1 frames reviewed" in client.get(f"{BOARD}/label").text
        # A page still open on the old folder's frame writes nothing in the new one.
        late = client.post(f"{BOARD}/label", data=draft, headers={"X-VW-Key": KEY})
        assert late.status_code == 404
        assert list(pieces.glob("*.json")) == []


def test_a_new_pipeline_may_be_given_its_folder(
    tmp_path: Path, chosen: Path, boards: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(new_pipeline, "install", lambda project: "")
    projects = tmp_path / "projects"
    projects.mkdir()
    chosen.parent.mkdir()
    chosen.write_text(json.dumps({"fresh": "left behind by an old one"}))
    app = create_app(projects, KEY, chosen=chosen)
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    key = {"X-VW-Key": KEY}

    assert 'name="frames"' in client.get("/pipelines/new").text
    bad = client.post("/pipelines/new", data={"name": "seen", "frames": "nope"}, headers=key)
    assert bad.status_code == 422 and not (projects / "seen").exists()

    given = {"name": "seen", "frames": str(boards)}
    assert client.post("/pipelines/new", data=given, headers=key).status_code == 200
    assert client.post("/pipelines/new", data={"name": "fresh"}, headers=key).status_code == 200
    assert json.loads(chosen.read_text()) == {"seen": str(boards)}


def test_frames_must_be_a_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    Image.fromarray(generate(1)[0]).save(tmp_path / "one.png")
    with pytest.raises(SystemExit):
        main(["--frames", str(tmp_path / "one.png")])
    assert "--frames needs a folder" in capsys.readouterr().err


def test_stages_and_scores_use_the_pipelines_own_folder(
    client: TestClient, boards: Path, pieces: Path
) -> None:
    choose(client, PIECES, pieces)
    choose(client, BOARD, boards)

    stages = client.get(f"{BOARD}/stages", params={"frame": "boards-1.png"})
    assert stages.status_code == 200
    other = client.get(f"{BOARD}/stages", params={"frame": "pieces-2.png"})
    assert other.status_code == 404

    scores = client.get(f"{PIECES}/evaluation").text
    assert "pieces" in scores and "boards-1.png" not in scores


def test_scores_wait_for_a_folder(client: TestClient) -> None:
    assert client.get(f"{BOARD}/evaluation").status_code == 200


@pytest.mark.parametrize("name", ["flat-boxes", "tictactoe-board", "tictactoe-pieces"])
def test_the_examples_run_on_their_own_images(client: TestClient, name: str) -> None:
    folder = example_of(name)
    assert folder

    page = client.get(f"/pipelines/{name}/frames").text

    assert 'aria-label="Example pipeline:' in page and "No image folder yet" not in page
    assert f'title="{folder}">Vision Workbench</span>' in page
    assert "Change image folder" not in page and "Set code folder" not in page
    assert "<polygon" in page and "No result for this frame" not in page


def test_the_examples_folders_cannot_be_changed(
    client: TestClient, boards: Path, chosen: Path
) -> None:
    # A choice made before examples were fixed is no longer used.
    chosen.parent.mkdir(parents=True, exist_ok=True)
    chosen.write_text(json.dumps({"tictactoe-board": str(boards)}), "utf-8")
    page = client.get(f"{BOARD}/frames").text
    assert "game-1.png" in page and "boards-1.png" not in page

    for address in (f"{BOARD}/folder", f"{BOARD}/code-folder"):
        reply = client.post(address, data={"folder": str(boards)}, headers={"X-VW-Key": KEY})
        assert reply.status_code == 409


def test_the_examples_list_their_own_code(client: TestClient) -> None:
    listed = client.get("/pipelines").text
    assert "/code/tictactoe" in listed and "/code/flat-boxes" in listed
    assert 'aria-label="Code of flat-boxes"' in listed
    assert "def " in client.get("/code/flat-boxes").text
    assert 'hx-post="/projects/flat-boxes/forget"' not in listed


def test_images_a_pipeline_ships_give_way_to_a_chosen_folder_examples(
    client: TestClient, boards: Path, chosen: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(folders, "SHIPPED", ())  # as a person's own pipeline that ships some
    choose(client, BOARD, boards)
    page = client.get(f"{BOARD}/frames").text

    assert "boards-1.png" in page and "game-1.png" not in page
    assert "Use the example images" in page
    choose(client, BOARD, example_of("tictactoe-board"))
    assert "tictactoe-board" not in json.loads(chosen.read_text("utf-8"))


def test_browsing_lists_folders_and_never_files(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "pictures").mkdir()
    (tmp_path / ".secret").mkdir()
    (tmp_path / "notes.txt").write_text("x", "utf-8")
    key = {"X-VW-Key": KEY}

    page = client.get("/folders", params={"path": str(tmp_path)}, headers=key).text

    assert "pictures" in page and "notes.txt" not in page and ".secret" not in page
    assert "1 hidden folder not shown" in page
    shown = client.get("/folders", params={"path": str(tmp_path), "hidden": "1"}, headers=key)
    assert ".secret" in shown.text
    missing = client.get("/folders", params={"path": str(tmp_path / "nope")}, headers=key)
    assert "No such folder" in missing.text


def test_only_the_apps_own_pages_may_browse(client: TestClient, tmp_path: Path) -> None:
    assert client.get("/folders").status_code == 403
    assert client.get("/folders", headers={"X-VW-Key": "guess"}).status_code == 403
    other = {"X-VW-Key": KEY, "host": "evil.example"}
    assert client.get("/folders", headers=other).status_code == 403
