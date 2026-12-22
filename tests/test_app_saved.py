"""Saving a pipeline's settings, so that they outlast a restart and `vision run` can take them."""

import json
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from vision_workbench.app.saved import SavedConfigs
from vision_workbench.app.server import create_app
from vision_workbench.cli import main as vision

KEY = "the-secret-made-at-this-start"
PIECES = "/pipelines/tictactoe-pieces"
DEFAULTS = {"min_size": "8", "min_score": "0.6"}


@pytest.fixture
def images(tmp_path: Path) -> Path:
    folder = tmp_path / "images"
    folder.mkdir()
    Image.fromarray(np.zeros((40, 60, 3), np.uint8)).save(folder / "blank.png")
    return folder


@pytest.fixture
def chosen(tmp_path: Path, images: Path) -> Path:
    path = tmp_path / "home" / "folders.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"tictactoe-pieces": str(images)}))
    return path


@pytest.fixture
def file(chosen: Path) -> Path:
    return chosen.parent / "configs" / "tictactoe-pieces.json"


def start(chosen: Path) -> TestClient:
    return TestClient(create_app(secret=KEY, chosen=chosen), base_url="http://127.0.0.1:8790")


@pytest.fixture
def client(chosen: Path) -> Iterator[TestClient]:
    with start(chosen) as made:
        yield made


def post(client: TestClient, values: dict[str, str], *, save: bool = True, key: str = KEY) -> str:
    data = values | ({"vw-save": "1"} if save else {})
    return client.post(f"{PIECES}/config", data=data, headers={"X-VW-Key": key}).text


def state(page: str) -> str:
    return page.partition('data-vw-config-state="')[2].partition('"')[0]


def test_applying_is_unsaved_and_saving_outlasts_a_restart(
    client: TestClient, chosen: Path, file: Path, tmp_path: Path, images: Path
) -> None:
    assert state(client.get(f"{PIECES}/frames").text) == "defaults"
    changed = DEFAULTS | {"min_size": "12"}
    assert state(post(client, changed, save=False)) == "unsaved"
    assert not file.exists()

    page = post(client, changed)
    assert state(page) == "saved"
    assert str(file) in page
    assert json.loads(file.read_text()) == {"min_size": 12, "min_score": 0.6}

    with start(chosen) as again:
        page = again.get(f"{PIECES}/frames").text
    assert state(page) == "saved"
    assert 'value="12"' in page

    out = str(tmp_path / "out")
    assert vision(["run", "tictactoe-pieces", str(images), out, "--config", str(file)]) == 0


def test_saving_the_defaults_forgets_the_saved_settings(client: TestClient, file: Path) -> None:
    post(client, DEFAULTS | {"min_size": "12"})

    reset = client.post(f"{PIECES}/config", data={"reset": "1"}).text
    assert state(reset) == "unsaved"
    assert file.exists()

    assert state(post(client, DEFAULTS)) == "defaults"
    assert not file.exists()


def test_refused_values_are_not_saved(client: TestClient, file: Path) -> None:
    post(client, DEFAULTS | {"min_size": "1"})

    assert not file.exists()


def test_only_the_apps_own_pages_may_save(client: TestClient, file: Path) -> None:
    post(client, DEFAULTS | {"min_size": "12"}, key="guessed")

    assert not file.exists()


def test_settings_the_pipeline_refuses_fall_back_to_the_defaults(chosen: Path, file: Path) -> None:
    file.parent.mkdir()
    file.write_text('{"gone": 1}')

    with start(chosen) as client:
        page = client.get(f"{PIECES}/frames").text

    assert "didn&#39;t open with the saved settings" in page
    assert state(page) == "unsaved"
    assert file.read_text() == '{"gone": 1}'


def test_without_the_key_nothing_is_offered(images: Path) -> None:
    app = create_app(frames=images)
    with TestClient(app, base_url="http://127.0.0.1:8790") as client:
        assert "vw-save" not in client.get(f"{PIECES}/frames").text


def test_a_name_with_a_path_in_it_is_not_a_file(tmp_path: Path) -> None:
    assert SavedConfigs(tmp_path).path("../elsewhere") is None


def test_the_containers_view_only_app_saves_nothing() -> None:
    app = create_app(installed=True)  # as `--host 0.0.0.0 --installed` makes it
    with TestClient(app, base_url="http://127.0.0.1:8790") as client:
        assert "vw-save" not in client.get(f"{PIECES}/frames").text
        data = DEFAULTS | {"vw-save": "1"}
        refused = client.post(f"{PIECES}/config", data=data, headers={"X-VW-Key": ""})
        assert refused.status_code == 403
