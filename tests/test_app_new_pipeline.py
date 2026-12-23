"""Making a pipeline project from the app: who may, what it writes, and how it gets installed."""

import tomllib
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from vision_workbench import allowlist, structure
from vision_workbench.app import new_pipeline, starter_pipeline
from vision_workbench.app.server import create_app
from vision_workbench.authoring import wrap
from vision_workbench.contracts import Frame
from vision_workbench.runtime import validate_result

KEY = "the-secret-made-at-this-start"


@pytest.fixture
def installs(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The projects that would have been installed. The tests' own environment is left alone."""
    asked: list[Path] = []

    def install(project: Path) -> str:
        asked.append(project)
        return ""

    monkeypatch.setattr(new_pipeline, "install", install)
    return asked


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "pipelines"
    root.mkdir()
    return root


@pytest.fixture
def client(folder: Path) -> TestClient:
    return TestClient(create_app(folder, KEY), base_url="http://127.0.0.1:8790")


def create(client: TestClient, name: str, key: str = KEY) -> tuple[int, str, str]:
    reply = client.post("/pipelines/new", data={"name": name}, headers={"X-VW-Key": key})
    return reply.status_code, reply.text, reply.headers.get("HX-Redirect", "")


def contents(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def test_an_empty_folder_offers_a_new_pipeline(client: TestClient) -> None:
    for address in ("/code", "/pipelines"):  # one list
        assert 'href="/pipelines/new"' in client.get(address).text
    assert 'hx-post="/pipelines/new"' in client.get("/pipelines/new").text


def test_without_a_folder_the_page_says_how_to_turn_it_on() -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1:8790")
    assert "Adding is off" in client.get("/pipelines/new").text
    assert create(client, "my-pipeline")[0] == 404


def test_a_new_pipeline_is_written_installed_and_opened(
    client: TestClient, folder: Path, installs: list[Path]
) -> None:
    status, _, opened = create(client, "my-pieces")
    assert status == 200
    assert opened == "/code/my-pieces?file=my_pieces/pipeline.py"
    assert installs == [folder.resolve() / "my-pieces"]
    assert contents(folder) == [
        "my-pieces",
        "my-pieces/pyproject.toml",
        "my-pieces/src",
        "my-pieces/src/my_pieces",
        "my-pieces/src/my_pieces/__init__.py",
        "my-pieces/src/my_pieces/pipeline.py",
        "my-pieces/src/my_pieces/py.typed",
    ]
    settings = tomllib.loads((folder / "my-pieces" / "pyproject.toml").read_text("utf-8"))
    assert settings["project"]["name"] == "my-pieces"
    assert settings["project"]["entry-points"]["vision.pipelines"] == {
        "my-pieces": "my_pieces.pipeline:pipeline"
    }
    source = folder / "my-pieces" / "src" / "my_pieces"
    files = {path.name: path.read_bytes() for path in source.glob("*.py")}
    assert allowlist.check(files, "my_pieces") == []
    assert structure.check(files["pipeline.py"], "pipeline.py") == []
    assert "def find(" in client.get(opened).text


@pytest.mark.parametrize("colour", [0, 200])
def test_the_starting_code_keeps_to_the_contract(colour: int) -> None:
    pixels = np.zeros((20, 30, 3), np.uint8)
    pixels[5:9, 10:16] = colour
    frame = Frame("f", pixels, datetime.now(UTC))
    pipeline = wrap(starter_pipeline)
    result = validate_result(pipeline, frame, pipeline.open().process(frame))
    boxes = [seen.polygon for seen in result.observations]
    assert boxes == ([((10, 5), (16, 5), (16, 9), (10, 9))] if colour else [])


@pytest.mark.parametrize("key", ["", "wrong", KEY[:-1]])
def test_creating_needs_the_key(
    client: TestClient, folder: Path, installs: list[Path], key: str
) -> None:
    assert create(client, "my-pipeline", key)[0] == 403
    assert contents(folder) == [] and installs == []


@pytest.mark.parametrize(
    "name",
    [
        "",
        "../outside",
        "a/b",
        "a\\b",
        "Upper",
        "1st",
        "two--hyphens",
        "trailing-",
        "under_score",
        "a" * 41,
        "new",
        "con",
        "class",
        "json",
        "numpy",
        "vision-workbench",
        "tictactoe",
        "tictactoe-board",
        'x"\n[tool]',
    ],
)
def test_a_name_that_is_unsafe_or_taken_writes_nothing(
    client: TestClient, folder: Path, installs: list[Path], name: str
) -> None:
    status, text, _ = create(client, name)
    assert status == 422 and "Not created" in text
    assert contents(folder) == [] and installs == []
    assert not (folder.parent / "outside").exists()


@pytest.mark.parametrize("kind", ["folder", "file"])
def test_nothing_that_exists_is_overwritten(
    client: TestClient, folder: Path, installs: list[Path], kind: str
) -> None:
    there = folder / "mine"
    if kind == "folder":
        there.mkdir()
    else:
        there.write_text("keep")
    before = contents(folder)
    assert create(client, "mine")[0] == 409
    assert contents(folder) == before and installs == []


def test_a_failed_install_says_how_to_do_it(
    client: TestClient, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(new_pipeline, "install", lambda project: "no network")
    status, text, opened = create(client, "my-pipeline")
    assert status == 200 and opened == ""
    assert "uv pip install" in text and "--no-deps" in text and "no network" in text
    assert (folder / "my-pipeline" / "pyproject.toml").is_file()
    page = client.get("/code/my-pipeline").text
    assert 'hx-post="/code/my-pipeline/install"' in page


def test_only_an_unchanged_project_of_the_apps_is_installed(
    client: TestClient, folder: Path, installs: list[Path]
) -> None:
    create(client, "my-pipeline")
    installs.clear()

    def press(key: str = KEY) -> int:
        address = "/code/my-pipeline/install"
        return client.post(address, headers={"X-VW-Key": key}).status_code

    assert press("wrong") == 403
    assert press() == 200 and len(installs) == 1
    pyproject = folder / "my-pipeline" / "pyproject.toml"
    pyproject.write_bytes(pyproject.read_bytes() + b"\n[tool.hatch.build.hooks.custom]\n")
    assert press() == 409 and len(installs) == 1
    assert "/install" not in client.get("/code/my-pipeline").text


def test_the_install_adds_no_dependencies(tmp_path: Path) -> None:
    command = new_pipeline.install_command(tmp_path)
    assert command[1:3] == ["pip", "install"]
    assert "--no-deps" in command and command[-2:] == ["-e", str(tmp_path)]
