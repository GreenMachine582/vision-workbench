"""Renaming a pipeline the app made: the files that move, and what stops it."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vision_workbench.app import new_pipeline, rename
from vision_workbench.app.folders import Folders
from vision_workbench.app.labels import LabelStore, NotSaved
from vision_workbench.app.server import create_app
from vision_workbench.app.workspace import Workspace
from vision_workbench.dataset import Entry, Index

KEY = "the-secret-made-at-this-start"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return new_pipeline.create(tmp_path, "old-one")


def test_the_folder_package_and_pyproject_take_the_new_name(project: Path) -> None:
    assert rename.blocker(project, "old-one") == ""

    target, undo = rename.move(project, "new-one")

    assert target == project.with_name("new-one") and not project.exists()
    assert (target / "src" / "new_one" / "pipeline.py").is_file()
    assert new_pipeline.installable(target)
    assert b"new-one" in (target / "src" / "new_one" / "__init__.py").read_bytes()

    undo()
    assert new_pipeline.installable(project) and (project / "src" / "old_one").is_dir()


def test_a_folder_already_there_is_left_alone(project: Path) -> None:
    project.with_name("new-one").mkdir()
    with pytest.raises(rename.CannotRename):
        rename.move(project, "new-one")
    assert new_pipeline.installable(project)


@pytest.mark.parametrize("line", ["import old_one.helpers", "from old_one import helpers"])
def test_an_import_by_the_old_name_stops_it(project: Path, line: str) -> None:
    (project / "src" / "old_one" / "extra.py").write_text(f"{line}\n", "utf-8")
    assert "by name" in rename.blocker(project, "old-one")


def test_only_the_apps_own_pyproject_can_be_renamed(project: Path) -> None:
    with (project / "pyproject.toml").open("a", encoding="utf-8") as file:
        file.write("# mine\n")
    assert rename.blocker(project, "old-one")


def test_labels_move_with_the_name(tmp_path: Path) -> None:
    (tmp_path / "labels" / "old-one").mkdir(parents=True)
    (tmp_path / "labels" / "old-one" / "a.png.json").write_text("{}", "utf-8")
    (tmp_path / "old-one.kept.json").write_text("{}", "utf-8")
    entry = Entry(
        path="a.png",
        sha256="0" * 64,
        session="s",
        split="test",
        labels="labels/old-one/a.png.json",
        review="reviewed",
    )
    index = Index(version=1, entries=(entry,))
    (tmp_path / "old-one.index.json").write_text(index.model_dump_json(), "utf-8")
    store = LabelStore(tmp_path)

    store.rename("old-one", "new-one")

    assert store.entries("new-one")[0].labels == "labels/new-one/a.png.json"
    assert (tmp_path / "labels" / "new-one" / "a.png.json").is_file()
    assert (tmp_path / "new-one.kept.json").is_file()
    assert not list(tmp_path.glob("old-one.*"))


def test_labels_are_never_overwritten(tmp_path: Path) -> None:
    for name in ("old-one", "new-one"):
        (tmp_path / f"{name}.kept.json").write_text(name, "utf-8")
    with pytest.raises(NotSaved):
        LabelStore(tmp_path).rename("old-one", "new-one")
    assert (tmp_path / "new-one.kept.json").read_text("utf-8") == "new-one"


def test_the_folder_choice_and_project_list_follow(tmp_path: Path, project: Path) -> None:
    folders = Folders(tmp_path / "folders.json")
    folders.choose("old-one", tmp_path)
    folders.rename("old-one", "new-one", tmp_path)
    assert folders.of("new-one") == tmp_path and folders.of("old-one") is None

    workspace = Workspace(None, tmp_path / "projects.json")
    workspace.remember(project)
    target, _ = rename.move(project.resolve(), "new-one")
    workspace.moved(project.resolve(), target)
    assert list(workspace.directories()) == ["new-one"]


def test_a_folder_inside_the_project_moves_with_it(tmp_path: Path) -> None:
    project, target = tmp_path / "old-one", tmp_path / "new-one"

    def moved(*parts: str) -> Path:
        return rename.moved_path(project.joinpath(*parts), project, target, "old-one", "new-one")

    assert moved("frames") == target / "frames"
    assert (
        moved("src", "old_one", "example_frames") == target / "src" / "new_one" / "example_frames"
    )
    other = tmp_path / "elsewhere"
    assert rename.moved_path(other, project, target, "old-one", "new-one") == other


def test_renaming_takes_the_key_and_leaves_the_examples(tmp_path: Path) -> None:
    app = create_app(None, KEY, label=True, chosen=tmp_path / "folders.json")
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    address = "/pipelines/flat-boxes/rename"
    data = {"new_name": "mine"}
    assert client.post(address, data=data).status_code == 403
    assert client.post(address, data=data, headers={"X-VW-Key": KEY}).status_code == 409
