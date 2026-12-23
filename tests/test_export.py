"""`vision export`: what it refuses, and that it checks the built wheel, not the source."""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from consumer_env import REPO
from PIL import Image

from vision_workbench import cli
from vision_workbench.dataset import file_hash
from vision_workbench.export import ExportError, _installed_from, _read_checks

PYPROJECT = """\
[project]
name = "dark"
version = "1.0.0"
requires-python = ">=3.12"
dependencies = ["vision-workbench"]

[project.entry-points."vision.pipelines"]
dark = "dark.pipeline:pipeline"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/dark"]

[tool.vision-workbench.export.dark]
dataset = "dataset/index.json"
expected = "dataset/expected.json"
min_precision = 0.9
min_recall = 0.9
"""

PIPELINE = """\
from pydantic import BaseModel

from vision_workbench.contracts import CONTRACT_MAJOR, Frame, Observation, Result

from .rule import label


class Nothing(BaseModel):
    pass


class _Session:
    def process(self, frame: Frame) -> Result:
        seen = Observation(key="image", kind="brightness", label=label(frame.pixels.mean()))
        return Result(frame_id=frame.frame_id, status="ok", observations=(seen,))

    def close(self) -> None:
        pass


class _Pipeline:
    contract = CONTRACT_MAJOR
    labels = ("dark", "bright")
    data_model = Nothing
    config_model = Nothing

    def open(self, config: object = None) -> _Session:
        return _Session()


pipeline = _Pipeline()
"""

RULE = """\
def label(mean: float) -> str:
    return "dark" if mean < 128 else "bright"
"""


def git(folder: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    subprocess.run(["git", "-C", str(folder), *identity, *arguments], check=True)


def commit(folder: Path) -> None:
    git(folder, "add", "--all")
    git(folder, "commit", "--quiet", "--no-gpg-sign", "--message", "change")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A committed pipeline project with a dataset of two generated images."""
    root = tmp_path / "dark"
    package = root / "src" / "dark"
    package.mkdir(parents=True)
    (root / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "pipeline.py").write_text(PIPELINE, encoding="utf-8")
    (package / "rule.py").write_text(RULE, encoding="utf-8")

    data = root / "dataset"
    data.mkdir()
    entries = []
    for name, grey in (("night", 10), ("day", 240)):
        Image.new("RGB", (16, 16), (grey, grey, grey)).save(data / f"{name}.png")
        label = "dark" if grey < 128 else "bright"
        truth = f'{{"observations": [{{"key": "image", "label": "{label}"}}]}}'
        (data / f"{name}.json").write_text(truth, encoding="utf-8")
        digest = file_hash(data / f"{name}.png")
        entries.append(
            f'{{"path": "{name}.png", "sha256": "{digest}", "session": "s", "split": "test",'
            f' "labels": "{name}.json", "review": "reviewed"}}'
        )
    index = f'{{"version": 1, "entries": [{", ".join(entries)}]}}'
    (data / "index.json").write_text(index, encoding="utf-8")
    results = ", ".join(
        f'{{"session": "s", "result": {{"frame_id": "{name}.png", "status": "ok",'
        f' "observations": [{{"key": "image", "kind": "brightness", "label": "{label}"}}]}}}}'
        for name, label in (("night", "dark"), ("day", "bright"))
    )
    (data / "expected.json").write_text(
        f'{{"version": 1, "frames": [{results}]}}', encoding="utf-8"
    )

    git(root, "init", "--quiet")
    git(root, "config", "core.autocrlf", "false")
    commit(root)
    return root


def export(project: Path, output: Path) -> int:
    return cli.main(["export", str(project), str(output), "--workbench", str(REPO)])


def test_a_pipeline_that_passes_is_written(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "out"

    code = export(project, output)

    printed = capsys.readouterr()
    assert code == 0, printed.out + printed.err
    assert [path.name for path in output.iterdir()] == ["dark-1.0.0-py3-none-any.whl"]
    assert "frames: 2, same: 2, different: 0" in printed.out
    assert "dark: recall 1.0000, at least 0.9 needed" in printed.out


def test_the_wheel_says_what_it_is(project: Path, tmp_path: Path) -> None:
    output = tmp_path / "out"

    assert export(project, output) == 0

    head = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, check=True
    )
    with zipfile.ZipFile(output / "dark-1.0.0-py3-none-any.whl") as wheel:
        content = wheel.read("dark-1.0.0.dist-info/vision.json")
        record = wheel.read("dark-1.0.0.dist-info/RECORD").decode()
    facts = json.loads(content)
    assert facts["version"] == 1
    assert facts["contract"] == 0
    assert facts["commit"] == head.stdout.decode().strip()
    assert facts["models"] == []
    dark = facts["pipelines"]["dark"]
    assert dark["labels"] == ["dark", "bright"]
    assert dark["data_schema"]["title"] == "Nothing"
    assert dark["config_schema"]["title"] == "Nothing"
    assert dark["minimums"] == {"split": "test", "precision": 0.9, "recall": 0.9}
    assert dark["evaluation"]["splits"]["test"]["total"]["precision"] == 1.0
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
    assert f"dark-1.0.0.dist-info/vision.json,sha256={digest},{len(content)}" in record


def test_the_wheel_is_checked_not_the_source(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The source still has rule.py, so the pipeline works there. The wheel leaves it out.
    with (project / "pyproject.toml").open("a", encoding="utf-8") as file:
        file.write('\n[tool.hatch.build]\nexclude = ["rule.py"]\n')
    commit(project)

    code = export(project, tmp_path / "out")

    printed = capsys.readouterr()
    assert code == 1, printed.out + printed.err
    assert "`vision validate` failed" in printed.err
    assert "dark.rule" in printed.err
    assert not (tmp_path / "out").exists()


def test_accuracy_under_the_minimum_writes_nothing(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The night frame is now labelled bright, so half the answers are wrong.
    night = project / "dataset" / "night.json"
    night.write_text(night.read_text().replace('"dark"', '"bright"'), encoding="utf-8")
    commit(project)

    code = export(project, tmp_path / "out")

    printed = capsys.readouterr()
    assert code == 1, printed.out + printed.err
    assert "precision on 'test' is 0.5000, under its minimum of 0.9" in printed.err
    assert not (tmp_path / "out").exists()


def test_a_changed_result_writes_nothing(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rule = project / "src" / "dark" / "rule.py"
    rule.write_text(RULE.replace("< 128", "< 5"), encoding="utf-8")
    commit(project)

    code = export(project, tmp_path / "out")

    assert code == 1
    assert "`vision test` failed" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("change", ["edited", "untracked", "staged"])
def test_uncommitted_changes_are_refused(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str
) -> None:
    if change == "edited":
        (project / "src" / "dark" / "rule.py").write_text(RULE + "\n", encoding="utf-8")
    else:
        (project / "new.py").write_text("", encoding="utf-8")
        if change == "staged":
            git(project, "add", "new.py")

    code = export(project, tmp_path / "out")

    assert code == 2
    assert "uncommitted changes" in capsys.readouterr().err


def test_a_folder_outside_git_is_refused(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    loose = tmp_path / "loose"
    shutil.copytree(project, loose, ignore=shutil.ignore_patterns(".git"))
    # Keeps git from finding a repository above the temporary folder.
    os.environ["GIT_CEILING_DIRECTORIES"] = str(tmp_path)
    try:
        code = export(loose, tmp_path / "out")
    finally:
        del os.environ["GIT_CEILING_DIRECTORIES"]

    assert code == 2
    assert "isn't in a git repository" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ("", "add [tool.vision-workbench.export.dark]"),
        ('dataset = "d"\nexpected = "e"\nmin_recall = 1', "min_precision"),
        ('dataset = "d"\nexpected = "e"\nmin_recall = 1\nmin_precision = 90', "less than or equal"),
    ],
)
def test_every_pipeline_needs_its_own_checks(tmp_path: Path, settings: str, message: str) -> None:
    pyproject = tmp_path / "pyproject.toml"
    table = f"[tool.vision-workbench.export.dark]\n{settings}" if settings else ""
    pyproject.write_text(table, encoding="utf-8")

    with pytest.raises(ExportError) as error:
        _read_checks(pyproject, ["dark"])

    assert message in str(error.value)


def test_checks_for_an_unknown_pipeline_are_refused(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT, encoding="utf-8")

    with pytest.raises(ExportError, match="add .*light"):
        _read_checks(pyproject, ["light"])


def test_an_editable_install_is_found() -> None:
    assert _installed_from() == f"vision-workbench[images] @ {REPO.as_uri()}"
