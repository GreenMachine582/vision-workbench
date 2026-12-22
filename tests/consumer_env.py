"""A clean virtual environment, as someone who installs vision-workbench would have."""

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


class ConsumerEnv:
    def __init__(self, root: Path, folder: str = "venv") -> None:
        uv = os.environ.get("UV") or shutil.which("uv")
        if not uv:
            pytest.fail("uv is required by this test but was not found (set UV or put it on PATH)")
        self.uv = uv
        self.root = root
        self._env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "VIRTUAL_ENV"}}
        venv = root / folder
        self.run([uv, "venv", "--python", sys.executable, venv])
        scripts = venv / ("Scripts" if sys.platform == "win32" else "bin")
        self.python = scripts / ("python.exe" if sys.platform == "win32" else "python")
        self.vision = scripts / "vision"

    def install(self, *packages: str | Path) -> None:
        self.run([self.uv, "pip", "install", "--python", self.python, *packages])

    def run(self, command: Sequence[str | Path], expect: int = 0) -> str:
        """Run `command` in `root` and return its output, or its errors if it is meant to fail.

        Any other exit code fails the test and shows everything it printed.
        """
        done = subprocess.run(
            [str(part) for part in command],
            cwd=self.root,
            env=self._env,
            capture_output=True,
            text=True,
        )
        assert done.returncode == expect, (
            f"{command} exited {done.returncode}\nstdout:\n{done.stdout}\nstderr:\n{done.stderr}"
        )
        return done.stderr if expect else done.stdout
