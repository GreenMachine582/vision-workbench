"""The app's pages over a folder of real frames, run through the examples in worker processes."""

import re
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from tictactoe.generate import generate

from vision_workbench.app.__main__ import main
from vision_workbench.app.server import create_app

BOARD = "/pipelines/tictactoe-board/frames"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    scene, truth = generate(1)
    assert truth.board is not None
    Image.fromarray(scene).save(tmp_path / "a board.png")
    Image.fromarray(np.zeros((40, 60, 3), np.uint8)).save(tmp_path / "blank.png")
    (tmp_path / "broken.png").write_bytes(b"not a picture")
    return tmp_path


@pytest.fixture
def client(folder: Path) -> Iterator[TestClient]:
    with TestClient(create_app(frames=folder), base_url="http://127.0.0.1:8790") as made:
        yield made


def test_it_lists_the_installed_pipelines(client: TestClient) -> None:
    page = client.get("/pipelines").text

    for name in ("flat-boxes", "tictactoe-board", "tictactoe-pieces"):
        assert f'href="/pipelines/{name}"' in page
    assert "made-up data" not in page


def test_frames_are_drawn_with_their_observations(client: TestClient) -> None:
    page = client.get(BOARD).text

    assert "/frame-image?frame=a%20board.png" in page
    assert "<polygon" in page and "cell:0,0" in page


def test_refused_and_unreadable_frames_say_so(client: TestClient) -> None:
    assert "Refused:" in client.get(f"{BOARD}?frame=blank.png").text

    page = client.get(f"{BOARD}?frame=broken.png").text
    assert "No result for this frame." in page
    assert "not a readable image" in page


def test_only_the_folders_frames_are_served(client: TestClient, folder: Path) -> None:
    image = client.get("/frame-image", params={"frame": "blank.png"})
    assert Image.open(BytesIO(image.content)).size == (60, 40)

    for frame in ("../secret.png", str(folder / "blank.png"), "broken.png", "nope"):
        assert client.get("/frame-image", params={"frame": frame}).status_code == 404


def test_results_are_kept_until_a_reload(client: TestClient, folder: Path) -> None:
    assert "new.png" not in client.get(BOARD).text
    (folder / "new.png").write_bytes((folder / "blank.png").read_bytes())
    assert "new.png" not in client.get(BOARD).text

    reloaded = client.post("/pipelines/tictactoe-board/reload")

    assert "new.png" in reloaded.text


def test_another_site_cannot_reload_or_read_frames(client: TestClient) -> None:
    other = {"origin": "http://example.com"}
    assert client.post("/pipelines/tictactoe-board/reload", headers=other).status_code == 403
    cross = {"sec-fetch-site": "cross-site"}
    assert client.get("/frame-image?frame=blank.png", headers=cross).status_code == 403


def test_the_sample_pages_are_not_there(client: TestClient) -> None:
    assert client.get("/pipelines/tictactoe-board/code").status_code == 404
    assert client.post("/check").status_code == 404
    assert client.get("/pipelines/nope/frames").status_code == 404


def test_installed_pipelines_run_on_their_own_images_where_none_can_be_chosen() -> None:
    """As in a container: no --frames, and no choosing."""
    with TestClient(create_app(installed=True), base_url="http://127.0.0.1:8790") as made:
        page = made.get(BOARD).text

    assert "game-1.png" in page
    assert "Change folder" not in page


def test_a_missing_folder_is_reported_at_start(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--frames", str(tmp_path / "nope")]) == 2
    assert "no such file or folder" in capsys.readouterr().err


def test_a_save_runs_the_frames_again(
    folder: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    projects = tmp_path_factory.mktemp("projects")
    package = projects / "demo" / "src" / "demo"
    package.mkdir(parents=True)
    (projects / "demo" / "pyproject.toml").write_text("[project]\nname = 'demo'\n")
    (package / "__init__.py").write_text("SIZE = 1\n")
    app = create_app(projects, "key", frames=folder)
    with TestClient(app, base_url="http://127.0.0.1:8790") as client:
        client.get(BOARD)
        (folder / "new.png").write_bytes((folder / "blank.png").read_bytes())
        page = client.get("/code/demo").text
        digest = re.search(r'name="digest" value="([^"]+)"', page)
        assert digest
        saved = client.post(
            "/code/demo/save",
            data={"file": "demo/__init__.py", "source": "SIZE = 2\n", "digest": digest[1]},
            headers={"x-vw-key": "key"},
        )

        assert saved.status_code == 200
        assert "new.png" in client.get(BOARD).text


def test_saving_is_only_for_this_machine(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(["--pipelines", str(tmp_path), "--host", "0.0.0.0"])
    assert "only works on 127.0.0.1" in capsys.readouterr().err
