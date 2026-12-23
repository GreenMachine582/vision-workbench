"""Projects kept wherever they are: made or added in the app, listed, and removed from the list."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vision_workbench.app import __main__, folders, new_pipeline
from vision_workbench.app.server import create_app
from vision_workbench.app.workspace import Workspace, digest

KEY = "the-secret-made-at-this-start"


@pytest.fixture(autouse=True)
def no_installs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(new_pipeline, "install", lambda project: "")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return tmp_path


def app(home: Path, folder: Path | None = None) -> TestClient:
    chosen = home / ".vision-workbench" / "folders.json"
    made = create_app(folder, KEY, label=True, chosen=chosen)
    return TestClient(made, base_url="http://127.0.0.1:8790")


def project(parent: Path, name: str, builds: str = "") -> Path:
    root = parent / name
    package = root / "src" / "demo"
    package.mkdir(parents=True)
    (root / "pyproject.toml").write_text(f'[project]\nname = "{builds or name}"\n')
    (package / "board.py").write_bytes(b"x = 1\n")
    return root


def send(client: TestClient, address: str, key: str = KEY, **data: str) -> tuple[int, str]:
    reply = client.post(address, data=data, headers={"X-VW-Key": key})
    return reply.status_code, reply.text


def save(client: TestClient, name: str) -> int:
    data = {"source": "x = 2\n", "file": "demo/board.py", "digest": digest(b"x = 1\n")}
    return send(client, f"/code/{name}/save", **data)[0]


def test_new_pipelines_go_where_asked_and_are_remembered(home: Path) -> None:
    (home / "one").mkdir()
    (home / "two").mkdir()
    client = app(home)
    assert str(home / "vision-pipelines") in client.get("/pipelines/new").text

    assert send(client, "/pipelines/new", name="first-one", location=str(home / "one"))[0] == 200
    assert send(client, "/pipelines/new", name="second-one", location=str(home / "two"))[0] == 200

    later = app(home)  # a restart
    page = later.get("/pipelines").text
    assert "/code/first-one" in page and "/code/second-one" in page
    assert f'value="{home / "two"}"' in later.get("/pipelines/new").text


def test_the_suggested_folder_is_made_on_first_use(home: Path) -> None:
    client = app(home)
    assert not (home / "vision-pipelines").exists()
    assert send(client, "/pipelines/new", name="mine")[0] == 200
    assert (home / "vision-pipelines" / "mine" / "pyproject.toml").is_file()


@pytest.mark.parametrize("location", ["relative/folder", "missing/parents"])
def test_a_location_that_cannot_be_used_writes_nothing(home: Path, location: str) -> None:
    where = str(home / location) if location.startswith("missing") else location
    assert send(app(home), "/pipelines/new", name="mine", location=where)[0] in (409, 422)
    assert not (home / "missing").exists() and not Path("relative").exists()


def test_an_added_project_can_be_edited_until_removed(home: Path) -> None:
    root = project(home / "elsewhere", "demo")
    client = app(home)
    assert save(client, "demo") == 404

    assert send(client, "/projects/add", folder=f'"{root}"')[0] == 200
    assert save(client, "demo") == 200
    assert (root / "src" / "demo" / "board.py").read_bytes() == b"x = 2\n"

    assert send(client, "/projects/demo/forget")[0] == 200
    assert save(client, "demo") == 404
    assert (root / "pyproject.toml").is_file()


@pytest.mark.parametrize("address", ["/projects/add", "/projects/demo/forget"])
def test_the_list_needs_the_key(home: Path, address: str) -> None:
    client = app(home)
    send(client, "/projects/add", folder=str(project(home, "demo")))
    saved = home / ".vision-workbench" / "projects.json"
    before = saved.read_bytes()
    assert send(client, address, "wrong", folder=str(project(home, "other")))[0] == 403
    assert saved.read_bytes() == before


def test_another_site_cannot_add_a_project(home: Path) -> None:
    reply = app(home).post(
        "/projects/add",
        data={"folder": str(project(home, "demo"))},
        headers={"X-VW-Key": KEY, "Origin": "http://elsewhere.example"},
    )
    assert reply.status_code == 403
    assert not (home / ".vision-workbench" / "projects.json").exists()


def test_only_a_project_is_added_and_names_do_not_clash(home: Path) -> None:
    client = app(home)
    assert send(client, "/projects/add", folder=str(home))[0] == 422
    assert send(client, "/projects/add", folder="demo")[0] == 422
    assert send(client, "/projects/add", folder=str(project(home / "a", "demo")))[0] == 200
    assert send(client, "/projects/add", folder=str(project(home / "b", "demo")))[0] == 422
    twin = project(home / "c", "twin", builds="demo")
    assert send(client, "/projects/add", folder=str(twin))[0] == 422


def test_a_link_put_where_a_project_was_is_not_followed(home: Path) -> None:
    root = project(home, "demo")
    other = project(home / "secret", "demo")
    workspace = Workspace(saved=home / "projects.json")
    workspace.add(root)
    root.rename(home / "moved")
    try:
        root.symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip("links can't be made here")
    assert workspace.projects() == {}


def test_the_folder_given_is_listed_beside_the_kept_ones(home: Path) -> None:
    project(home / "folder", "inside")
    send(app(home), "/projects/add", folder=str(project(home / "away", "outside")))
    page = app(home, home / "folder").get("/pipelines").text
    assert "/code/inside" in page and "/code/outside" in page
    assert "/projects/inside/forget" not in page
    assert json.loads((home / ".vision-workbench" / "projects.json").read_text())["projects"]


def test_a_hatch_file_stops_the_install(tmp_path: Path) -> None:
    made = new_pipeline.create(tmp_path, "mine")
    assert new_pipeline.installable(made)
    (made / "hatch.toml").write_text("")
    assert not new_pipeline.installable(made)


@pytest.mark.parametrize(("args", "writes"), [([], True), (["--host", "0.0.0.0"], False)])
def test_the_app_writes_only_on_this_machine(
    home: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], writes: bool
) -> None:
    served: list[TestClient] = []
    monkeypatch.setattr(
        "uvicorn.run",
        lambda made, **_: served.append(TestClient(made, base_url="http://127.0.0.1:8790")),
    )
    assert __main__.main(args) == 0
    client = served[0]
    assert (client.get("/key").status_code == 200) is writes
    assert ('hx-post="/pipelines/new"' in client.get("/pipelines/new").text) is writes
    assert ('hx-post="/projects/add"' in client.get("/pipelines/new").text) is writes


def test_a_pipelines_code_folder_can_be_set_and_changed(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(folders, "SHIPPED", ())  # as a person's own pipeline
    client = app(home)
    first = project(home / "a", "board", builds="tictactoe")
    second = project(home / "b", "board", builds="tictactoe")
    address = "/pipelines/tictactoe-board/code-folder"

    assert send(client, address, folder=str(project(home, "demo")))[0] == 422
    assert send(client, address, "wrong", folder=str(first))[0] == 403
    assert send(client, address, folder=str(first))[0] == 200
    assert str(first) in client.get("/pipelines").text
    assert send(client, address, folder=str(second))[0] == 200
    page = client.get("/pipelines").text
    assert str(second) in page and str(first) not in page


def test_the_pipelines_folder_is_set_in_settings_and_remembered(home: Path) -> None:
    kept = home / "kept"
    kept.mkdir()
    project(kept, "already-there")
    client = app(home)
    assert 'href="/settings"' in client.get("/pipelines").text
    assert "/code/already-there" not in client.get("/pipelines").text

    assert send(client, "/settings", folder=f'"{kept}"')[0] == 200

    later = app(home)  # a restart
    assert "/code/already-there" in later.get("/pipelines").text
    assert f'value="{kept}"' in later.get("/settings").text
    assert save(later, "already-there") == 200
    assert send(later, "/pipelines/new", name="made-there")[0] == 200
    assert (kept / "made-there" / "pyproject.toml").is_file()

    assert send(later, "/settings", folder="")[0] == 200
    listed = later.get("/pipelines").text
    assert "/code/already-there" not in listed
    assert "/code/made-there" in listed  # made in the app, so listed wherever it is


def test_settings_take_the_key_and_a_folder_that_exists(home: Path) -> None:
    client = app(home)
    assert send(client, "/settings", key="wrong", folder=str(home))[0] == 403
    for folder in ("relative", str(home / "nowhere")):
        assert send(client, "/settings", folder=folder)[0] == 422
    assert Workspace(None, home / ".vision-workbench" / "projects.json").folder is None


def test_a_pipelines_folder_that_has_gone_is_said_so(home: Path) -> None:
    gone = home / "gone"
    gone.mkdir()
    client = app(home)
    assert send(client, "/settings", folder=str(gone))[0] == 200
    gone.rmdir()

    assert client.get("/pipelines").status_code == 200
    assert "isn't there now" in client.get("/settings").text


def test_a_folder_given_at_start_wins_over_the_setting(home: Path) -> None:
    given = home / "given"
    given.mkdir()
    page = app(home, given).get("/settings").text
    assert str(given) in page and "Save</button>" not in page


def test_there_are_no_settings_beyond_this_computer() -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1:8790")
    assert client.get("/settings").status_code == 404
    assert 'href="/settings"' not in client.get("/pipelines").text
