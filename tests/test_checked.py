"""The check the app's worker makes before it imports a pipeline."""

import textwrap
from pathlib import Path

import numpy as np
import pytest
from test_worker import write_pipeline

from vision_workbench.contracts import Frame
from vision_workbench.worker import PipelineFailedError, Worker

PIPELINE = """
from pydantic import BaseModel

from vision_workbench.contracts import CONTRACT_MAJOR, Result


class Data(BaseModel):
    pass


class Config(BaseModel):
    pass


class Session:
    def process(self, frame):
        return Result(frame_id=frame.frame_id, status="ok")

    def close(self):
        pass


class Pipeline:
    contract = CONTRACT_MAJOR
    labels = ()
    data_model = Data
    config_model = Config

    def open(self, config=None):
        return Session()


PIPELINE = Pipeline()
"""

FRAME = Frame("a", np.zeros((2, 2, 3), np.uint8))


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    return tmp_path


def package(folder: Path, files: dict[str, str]) -> Path:
    """A package called `made`, with its pipeline in `made.main`."""
    write_pipeline(folder, "made", "")
    (folder / "made.py").unlink()
    (folder / "made-1.0.dist-info" / "entry_points.txt").write_text(
        "[vision.pipelines]\nmade = made.main:PIPELINE\n"
    )
    for name, source in {"__init__.py": "", "main.py": PIPELINE, **files}.items():
        path = folder / "made" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return folder / "made"


def refused(message: str) -> None:
    with Worker("made", checked=True) as worker, pytest.raises(PipelineFailedError, match=message):
        worker.start()


@pytest.mark.parametrize("name", ["flat-boxes", "tictactoe-board", "tictactoe-pieces"])
def test_the_examples_pass_the_check(name: str) -> None:
    with Worker(name, checked=True) as worker:
        assert worker.process(FRAME).frame_id == "a"


def test_code_outside_the_allowlist_is_not_run(folder: Path) -> None:
    ran = folder / "ran"
    package(folder, {"main.py": f"import os\nos.mkdir({str(ran)!r})\n{PIPELINE}"})

    refused("main.py, line 1: `import os` isn't allowed")
    assert not ran.exists()

    with Worker("made") as unchecked:  # as `vision run` would
        unchecked.start()
    assert ran.exists()


def test_every_file_that_is_imported_is_checked(folder: Path) -> None:
    main = f"from made.helper import SIZE\n{PIPELINE}"
    made = package(folder, {"helper.py": "import os\nSIZE = 3\n", "main.py": main})

    refused("helper.py, line 1")

    (made / "helper.py").write_text("SIZE = 3\n")
    with Worker("made", checked=True) as worker:
        worker.start()


def test_a_file_that_nothing_imports_does_not_refuse_the_pipeline(folder: Path) -> None:
    package(folder, {"generate.py": "import os\n"})

    with Worker("made", checked=True) as worker:
        assert worker.process(FRAME).status == "ok"


def test_an_import_made_while_running_is_checked_too(folder: Path) -> None:
    late = textwrap.indent("from made.late import SIZE\n", " " * 8)
    before = "    def process(self, frame):\n"
    main = PIPELINE.replace(before, before + late)
    package(folder, {"main.py": main, "late.py": "import os\nSIZE = 3\n"})

    with Worker("made", checked=True) as worker:
        worker.start()
        with pytest.raises(PipelineFailedError, match="late.py, line 1"):
            worker.process(FRAME)


@pytest.mark.parametrize("name", ["helper.pyc", "helper.pyd", "helper.so"])
def test_compiled_code_is_refused(folder: Path, name: str) -> None:
    made = package(folder, {})
    (made / name).write_bytes(b"")

    refused(f"compiled code: {name}")


def test_a_reload_checks_the_code_as_it_is_now(folder: Path) -> None:
    made = package(folder, {})
    with Worker("made", checked=True) as worker:
        worker.start()
        (made / "main.py").write_text(f"import os\n{PIPELINE}", encoding="utf-8")
        with pytest.raises(PipelineFailedError, match="`import os`"):
            worker.reload()


def test_a_module_may_have_the_name_of_its_package(folder: Path) -> None:
    main = f"from made.made import SIZE\n{PIPELINE}"
    package(folder, {"made.py": "SIZE = 3\n", "main.py": main})

    with Worker("made", checked=True) as worker:
        worker.start()


def test_a_single_module_pipeline_is_checked(folder: Path) -> None:
    write_pipeline(folder, "made", f"import os\n{PIPELINE}")

    refused("made.py, line 1")
