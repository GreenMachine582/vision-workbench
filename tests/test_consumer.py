"""Build real wheels and use them from a clean venv, as a consumer of vision-workbench would."""

import json
from pathlib import Path

import pytest
from consumer_env import REPO, ConsumerEnv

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


def write_package(root: Path, name: str, label: str) -> Path:
    package = root / name
    (package / "src" / name).mkdir(parents=True)
    (package / "pyproject.toml").write_text(PYPROJECT.format(name=name), encoding="utf-8")
    (package / "src" / name / "__init__.py").write_text("", encoding="utf-8")
    (package / "src" / name / "detector.py").write_text(f"LABEL = {label!r}\n", encoding="utf-8")
    (package / "src" / name / "pipeline.py").write_text(PIPELINE, encoding="utf-8")
    return package


@pytest.fixture(scope="module")
def consumer(tmp_path_factory: pytest.TempPathFactory) -> ConsumerEnv:
    env = ConsumerEnv(tmp_path_factory.mktemp("consumer"))
    wheels = env.root / "wheels"
    for source in (
        REPO,
        write_package(env.root, "pipe_one", "one"),
        write_package(env.root, "pipe_two", "two"),
    ):
        env.run([env.uv, "build", "--wheel", "--out-dir", wheels, source])
    env.install(*sorted(wheels.glob("*.whl")))
    return env


def test_two_pipelines_with_the_same_internal_module_coexist(consumer: ConsumerEnv) -> None:
    report = json.loads(consumer.run([consumer.python, "-I", "-c", CHILD]))
    installed_from = Path(report["file"]).resolve()
    assert Path(report["prefix"]).resolve() in installed_from.parents
    assert REPO / "src" not in installed_from.parents
    assert report["labels"] == {"pipe_one": "one", "pipe_two": "two"}


def test_the_installed_command_lists_the_packages(consumer: ConsumerEnv) -> None:
    rows = [line.split() for line in consumer.run([consumer.vision, "list"]).splitlines()]
    assert rows == [
        ["NAME", "PACKAGE", "VERSION"],
        ["pipe_one", "pipe_one", "0.0.0"],
        ["pipe_two", "pipe_two", "0.0.0"],
    ]


@pytest.mark.parametrize("name", ["pipe_one", "pipe_two"])
def test_the_installed_command_validates(consumer: ConsumerEnv, name: str) -> None:
    assert f"{name} is valid" in consumer.run([consumer.vision, "validate", name])


def test_run_names_the_extra_that_the_base_install_lacks(consumer: ConsumerEnv) -> None:
    error = consumer.run([consumer.vision, "run", "pipe_one", ".", "out"], expect=2)
    assert "vision-workbench[images]" in error
    assert not (consumer.root / "out").exists()
