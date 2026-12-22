"""Build real wheels and use them from a clean venv, as a consumer of vision-workbench would."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

PYPROJECT = """\
[project]
name = "{name}"
version = "0.0.0"
requires-python = ">=3.12"
dependencies = ["vision-workbench"]

[project.entry-points."vision.pipelines"]
{name} = "{name}.pipeline:pipeline"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/{name}"]
"""

PIPELINE = """\
from pydantic import BaseModel

from vision_workbench.contracts import CONTRACT_MAJOR, Frame, Observation, Result

from .detector import LABEL


class Nothing(BaseModel):
    pass


class _Session:
    def process(self, frame: Frame) -> Result:
        seen = Observation(
            key="o", kind="thing", label=LABEL, score=1, polygon=((0, 0), (1, 0), (0, 1))
        )
        return Result(frame_id=frame.frame_id, status="ok", observations=(seen,))

    def close(self) -> None:
        pass


class _Pipeline:
    contract = CONTRACT_MAJOR
    labels = (LABEL,)
    data_model = Nothing
    config_model = Nothing

    def open(self, config: object = None) -> _Session:
        return _Session()


pipeline = _Pipeline()
"""

CHILD = """
import json, sys
from datetime import UTC, datetime
import numpy as np
import vision_workbench
from vision_workbench.contracts import Frame
from vision_workbench.runtime import load_pipeline, validate_result

frame = Frame("f", np.zeros((4, 4, 3), np.uint8), datetime.now(UTC))
labels = {}
for name in ("pipe_one", "pipe_two"):
    pipeline = load_pipeline(name)
    result = validate_result(pipeline, frame, pipeline.open().process(frame))
    labels[name] = result.observations[0].label
print(json.dumps({"file": vision_workbench.__file__, "labels": labels, "prefix": sys.prefix}))
"""


def run(command: list[str | Path], cwd: Path, env: dict[str, str]) -> str:
    done = subprocess.run(
        [str(part) for part in command], cwd=cwd, env=env, capture_output=True, text=True
    )
    assert done.returncode == 0, (
        f"{command} exited {done.returncode}\nstdout:\n{done.stdout}\nstderr:\n{done.stderr}"
    )
    return done.stdout


def write_package(root: Path, name: str, label: str) -> Path:
    package = root / name
    (package / "src" / name).mkdir(parents=True)
    (package / "pyproject.toml").write_text(PYPROJECT.format(name=name), encoding="utf-8")
    (package / "src" / name / "__init__.py").write_text("", encoding="utf-8")
    (package / "src" / name / "detector.py").write_text(f"LABEL = {label!r}\n", encoding="utf-8")
    (package / "src" / name / "pipeline.py").write_text(PIPELINE, encoding="utf-8")
    return package


@pytest.fixture(scope="module")
def consumer(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, dict[str, str], Path]:
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        pytest.fail("uv is required by this test but was not found (set UV or put it on PATH)")
    root = tmp_path_factory.mktemp("consumer")
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "VIRTUAL_ENV"}}
    wheels = root / "wheels"
    for source in (
        REPO,
        write_package(root, "pipe_one", "one"),
        write_package(root, "pipe_two", "two"),
    ):
        run([uv, "build", "--wheel", "--out-dir", wheels, source], root, env)
    venv = root / "venv"
    run([uv, "venv", "--python", sys.executable, venv], root, env)
    bin_dir = venv / ("Scripts" if sys.platform == "win32" else "bin")
    python = bin_dir / ("python.exe" if sys.platform == "win32" else "python")
    run([uv, "pip", "install", "--python", python, *sorted(wheels.glob("*.whl"))], root, env)
    return python, bin_dir / "vision", env, root


def test_two_pipelines_with_the_same_internal_module_coexist(
    consumer: tuple[Path, Path, dict[str, str], Path],
) -> None:
    python, _, env, root = consumer
    report = json.loads(run([python, "-I", "-c", CHILD], root, env))
    installed_from = Path(report["file"]).resolve()
    assert Path(report["prefix"]).resolve() in installed_from.parents
    assert REPO / "src" not in installed_from.parents
    assert report["labels"] == {"pipe_one": "one", "pipe_two": "two"}


@pytest.mark.parametrize("name", ["pipe_one", "pipe_two"])
def test_the_installed_command_validates(
    consumer: tuple[Path, Path, dict[str, str], Path], name: str
) -> None:
    _, vision, env, root = consumer
    assert f"{name} is valid" in run([vision, "validate", name], root, env)
