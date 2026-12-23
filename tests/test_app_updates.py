"""Updating the app in its container: who may, which release, and what the launcher does with it."""

import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import vision_workbench
from vision_workbench.app import launcher, updates
from vision_workbench.app.browse import listing
from vision_workbench.app.server import create_app
from vision_workbench.app.workspace import Refused, Workspace

KEY = "the-secret-made-at-this-start"
NOTES = {
    "tag": "v999.0.0",
    "date": "2026-12-23",
    "url": "https://github.com/GreenMachine582/vision-workbench/releases/tag/v999.0.0",
    "sections": [("Features", ["app: something <new>"])],
}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(updates, "latest_release", lambda: "v999.0.0")
    monkeypatch.setattr(updates, "releases", lambda: [NOTES])
    app = create_app(secret=KEY, chosen=tmp_path / "folders.json", updates=tmp_path)
    return TestClient(app, base_url="http://127.0.0.1:8790")


def finished() -> None:
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and thread.daemon:
            thread.join(10)


def test_the_newer_release_is_offered(client: TestClient) -> None:
    assert 'hx-get="/update"' in client.get("/settings").text
    found = client.get("/update").text
    assert f"v{vision_workbench.__version__}" in found
    assert "Update to v999.0.0" in found
    assert "Update available" in found
    assert "Go back" not in found


def test_check_again_asks_github_though_the_answer_is_fresh(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "Update available" in client.get("/update").text
    current = f"v{vision_workbench.__version__}"
    monkeypatch.setattr(updates, "latest_release", lambda: current)
    assert "Update available" in client.get("/update").text  # remembered
    found = client.post("/update/check", headers={"X-VW-Key": KEY}).text
    assert "Up to date" in found
    assert "Update to" not in found


def test_a_check_that_fails_says_so(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def latest() -> str:
        raise updates.Failed("no network")

    monkeypatch.setattr(updates, "latest_release", latest)
    found = client.get("/update").text
    assert "Check failed" in found
    assert "no network" in found
    assert "Check again" in found


def test_the_release_notes_are_listed_as_text(client: TestClient) -> None:
    found = client.get("/update").text
    assert "app: something &lt;new&gt;" in found
    assert "All releases on GitHub" in found


def test_notes_keep_their_headings_and_drop_their_links() -> None:
    body = (
        "## [1.0.0](https://x) (2026-01-01)\n\n### Features\n\n"
        "* **app:** a [thing](https://x) ([#1](https://x)) ([abc123](https://x))\n"
    )
    assert updates.sections(body) == [("Features", ["app: a thing"])]


def test_a_newer_release_is_announced_once(client: TestClient) -> None:
    assert 'hx-get="/update/notice"' in client.get("/settings").text
    first = client.get("/update/notice")
    assert first.status_code == 204
    assert "v999.0.0 is out." in first.headers["HX-Trigger"]
    assert "HX-Trigger" not in client.get("/update/notice").headers


def test_nothing_is_offered_without_a_folder_for_releases(tmp_path: Path) -> None:
    app = create_app(secret=KEY, chosen=tmp_path / "folders.json")
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    assert "/update" not in client.get("/settings").text
    assert client.get("/update/notice").status_code == 404
    assert client.post("/update", headers={"X-VW-Key": KEY}).status_code == 404


@pytest.mark.parametrize("path", ["/update", "/update/back", "/update/check"])
def test_only_the_apps_own_pages_change_the_version(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    ran: list[str] = []
    monkeypatch.setattr(updates.Updates, "_run", lambda *_: ran.append("ran"))
    assert client.post(path).status_code == 403
    assert client.post(path, headers={"X-VW-Key": "wrong"}).status_code == 403
    other = {"X-VW-Key": KEY, "Origin": "http://elsewhere.example"}
    assert client.post(path, headers=other).status_code == 403
    assert client.post(path, headers={"X-VW-Key": KEY, "Host": "app:8790"}).status_code == 403
    assert ran == []


def test_an_update_installs_and_hands_over_to_the_launcher(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    installed: list[str] = []
    restarted: list[bool] = []
    monkeypatch.setattr(updates, "install_release", lambda data, tag: installed.append(tag))
    monkeypatch.setattr(updates, "restart", lambda: restarted.append(True))
    assert client.post("/update", headers={"X-VW-Key": KEY}).status_code == 200
    finished()
    assert installed == ["v999.0.0"]
    assert restarted == [True]
    assert launcher.read_state(tmp_path)["pending"] == "v999.0.0"


def test_a_release_that_wont_install_changes_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def install(data: Path, tag: str) -> None:
        raise updates.Failed("no network")

    monkeypatch.setattr(updates, "install_release", install)
    client.post("/update", headers={"X-VW-Key": KEY})
    finished()
    assert "no network" in client.get("/update").text
    assert launcher.read_state(tmp_path)["pending"] is None


@pytest.mark.parametrize("tag", ["main", "v1.2", "v1.2.3/../..", "v1.2.3-rc1"])
def test_only_a_releases_tag_is_installed(tmp_path: Path, tag: str) -> None:
    with pytest.raises(updates.Failed):
        updates.install_release(tmp_path, tag)
    assert not (tmp_path / "versions").exists()


def image_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> launcher.Launcher:
    """A launcher whose processes are stood in for: versions named in `broken` don't answer."""
    data, image = tmp_path / "data", tmp_path / "image"
    image.mkdir()
    made = launcher.Launcher(data, image, [])
    monkeypatch.setattr(launcher.Launcher, "_adopt_image", lambda self: None)
    monkeypatch.setattr(launcher.Launcher, "_stop", lambda self: None)
    monkeypatch.setattr(launcher.Launcher, "_watch", lambda self, version: 0)
    (data / "versions" / "v2.0.0" / "venv").mkdir(parents=True)
    return made


def started(
    monkeypatch: pytest.MonkeyPatch, made: launcher.Launcher, broken: tuple[str, ...]
) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(made, "_start", seen.append)
    monkeypatch.setattr(made, "_answers", lambda: seen[-1] not in broken)
    assert made.run() == 0
    return seen


def test_the_launcher_keeps_a_release_that_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = image_at(tmp_path, monkeypatch)
    launcher.write_state(made.data, launcher.read_state(made.data) | {"pending": "v2.0.0"})
    assert started(monkeypatch, made, ()) == ["v2.0.0"]
    state = launcher.read_state(made.data)
    assert (state["current"], state["previous"], state["pending"]) == ("v2.0.0", "image", None)


def test_the_launcher_returns_from_a_release_that_doesnt_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = image_at(tmp_path, monkeypatch)
    launcher.write_state(made.data, launcher.read_state(made.data) | {"pending": "v2.0.0"})
    assert started(monkeypatch, made, ("v2.0.0",)) == ["v2.0.0", "image"]
    state = launcher.read_state(made.data)
    assert (state["current"], state["pending"]) == ("image", None)
    assert "didn't start" in state["failed"]


def test_going_back_leaves_nothing_to_go_back_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = image_at(tmp_path, monkeypatch)
    state = {"current": "v2.0.0", "previous": "image", "pending": "image"}
    launcher.write_state(made.data, launcher.read_state(made.data) | state)
    assert started(monkeypatch, made, ()) == ["image"]
    assert launcher.read_state(made.data)["previous"] is None
    assert not (made.data / "versions" / "v2.0.0").exists()


def test_the_launcher_knows_which_pipelines_were_installed(tmp_path: Path) -> None:
    packages = tmp_path / "lib" / "python3.12" / "site-packages"
    project = tmp_path / "my-pipeline"
    for name, editable in (("mine-0.0.0", True), ("other-1.0", False)):
        (packages / f"{name}.dist-info").mkdir(parents=True)
        record = {"url": project.as_uri(), "dir_info": {"editable": editable}}
        (packages / f"{name}.dist-info" / "direct_url.json").write_text(json.dumps(record))
    assert launcher.editable_projects(tmp_path) == {"mine": str(project)}


def test_a_container_starts_with_its_shared_pipelines_folder(tmp_path: Path) -> None:
    shared, chosen = tmp_path / "shared", tmp_path / "home" / "folders.json"
    shared.mkdir()
    create_app(secret=KEY, chosen=chosen, roots=[shared])
    assert (shared / "images").is_dir()
    assert json.loads((chosen.parent / "projects.json").read_text())["folder"] == str(
        (shared / "pipelines").resolve()
    )


def test_the_examples_code_is_copied_afresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, shared = tmp_path / "examples", tmp_path / "shared"
    package = Path("flat-boxes", "src", "flat_boxes")
    (source / package).mkdir(parents=True)
    (source / package / "pipeline.py").write_text("shipped")
    monkeypatch.setenv("VW_FOLDERS", str(shared))
    copy = shared / "pipelines" / package
    assert launcher._example_copies(source) == {"flat_boxes": str(shared / "pipelines/flat-boxes")}
    (copy / "pipeline.py").write_text("edited")
    (copy / "gone.py").write_text("from an earlier version")
    (copy / "labels.json").write_text("kept")
    launcher._example_copies(source)
    assert (copy / "pipeline.py").read_text() == "shipped"
    assert not (copy / "gone.py").exists()
    assert (copy / "labels.json").exists()


def test_an_examples_code_is_never_saved(tmp_path: Path) -> None:
    project = tmp_path / "example"
    (project / "src" / "pkg").mkdir(parents=True)
    (project / "pyproject.toml").write_text('[project]\nname = "example"\n')
    (project / "src" / "pkg" / "pipeline.py").write_text("x = 1\n")
    workspace = Workspace(saved=tmp_path / "projects.json", examples=lambda: [project])
    opened = workspace.read(project / "src" / "pkg" / "pipeline.py")
    assert opened and workspace.read_only("example")
    with pytest.raises(Refused, match="read-only"):
        workspace.save("example", "pkg/pipeline.py", "x = 2\n", opened.digest)
    assert (project / "src" / "pkg" / "pipeline.py").read_text() == "x = 1\n"


def test_the_folder_list_stays_inside_the_shared_folders(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    (shared / "images").mkdir(parents=True)
    assert [each["path"] for each in listing("", [shared])["entries"]] == [str(shared)]
    assert listing(str(shared), [shared])["parent"] == ""
    assert listing(str(shared / "images"), [shared])["parent"] == str(shared)
    outside = listing(str(shared / ".."), [shared])
    assert outside["error"] and outside["path"] == ""
