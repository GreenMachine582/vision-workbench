"""Make a new pipeline project in a chosen folder, and install it so the app can run it.

Only a checked name comes from whoever asks: every file is a fixed template, and nothing that exists
is overwritten. Installing builds the project, so the app only installs a `pyproject.toml` that is
still exactly the one it writes.
"""

import keyword
import os
import re
import shutil
import subprocess
import sys
from contextlib import suppress
from importlib.metadata import PackageNotFoundError, distribution
from importlib.util import find_spec
from pathlib import Path

from vision_workbench.runtime import discover

STARTER = Path(__file__).with_name("starter_pipeline.py")

NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
LONGEST = 40
# "new" is the page's own address. The others can't be folder names on Windows.
RESERVED = frozenset(
    ["new", "con", "prn", "aux", "nul"]
    + [f"{device}{number}" for device in ("com", "lpt") for number in range(10)]
)
_INSTALL_LIMIT = 180  # seconds; the first build may have to download hatchling

_PYPROJECT = """\
[project]
name = "{name}"
version = "0.0.0"
description = "A vision pipeline"
requires-python = ">=3.12"
dependencies = ["numpy>=2", "vision-workbench"]

[project.entry-points."vision.pipelines"]
{name} = "{package}.pipeline:pipeline"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/{package}"]
"""


class BadName(Exception):
    """Why this can't be a pipeline's name."""


def package_of(name: str) -> str:
    return name.replace("-", "_")


def pyproject(name: str) -> bytes:
    """The `pyproject.toml` the app writes for a pipeline of this name."""
    return _PYPROJECT.format(name=name, package=package_of(name)).encode()


def docstring(name: str) -> bytes:
    """What the app writes in a new package's `__init__.py`."""
    return f'"""The {name} pipeline."""\n'.encode()


def check_name(name: str) -> None:
    if len(name) > LONGEST or not NAME.fullmatch(name):
        raise BadName(
            f"Use up to {LONGEST} lower-case letters and digits, with single hyphens between "
            "words, starting with a letter."
        )
    package = package_of(name)
    if name in RESERVED or keyword.iskeyword(package) or package in sys.stdlib_module_names:
        raise BadName(f"{name!r} is taken by Python or the system. Choose another.")
    # Installing under the name of something installed would replace it.
    with suppress(PackageNotFoundError):
        distribution(name)
        raise BadName(f"A package named {name!r} is already installed. Choose another.")
    if name in discover() or find_spec(package) is not None:
        raise BadName(f"{name!r} is already in use. Choose another.")


def create(root: Path, name: str) -> Path:
    """Write the project `root`/`name` and return it. Raises `BadName`, or `FileExistsError` if
    anything is there already.
    """
    check_name(name)
    project = root / name
    project.mkdir()  # fails if it exists, so nothing below can overwrite
    try:
        package = project / "src" / package_of(name)
        package.mkdir(parents=True)
        for path, data in (
            (package / "__init__.py", docstring(name)),
            (package / "py.typed", b""),
            (package / "pipeline.py", STARTER.read_bytes().replace(b"\r\n", b"\n")),
            (project / "pyproject.toml", pyproject(name)),  # last: it is what lists a project
        ):
            path.write_bytes(data)
    except BaseException:
        shutil.rmtree(project, ignore_errors=True)  # only what this call made
        raise
    return project


def main_file(name: str) -> str:
    """The file to open first, as the workspace lists it."""
    return f"{package_of(name)}/pipeline.py"


def installable(project: Path) -> bool:
    """Whether the app may build this project: its `pyproject.toml` is the one `create` writes."""
    # hatchling reads a `hatch.toml` too, which can name code to run while building.
    if not NAME.fullmatch(project.name) or (project / "hatch.toml").exists():
        return False
    try:
        found = (project / "pyproject.toml").read_bytes()
    except OSError:
        return False
    return found.replace(b"\r\n", b"\n") == pyproject(project.name)


def install_command(project: Path) -> list[str]:
    # --no-deps: numpy and vision-workbench are here already, and the latter isn't on PyPI, so
    # resolving it could fetch something else of that name.
    uv = os.environ.get("UV") or shutil.which("uv") or "uv"
    return [uv, "pip", "install", "--python", sys.executable, "--no-deps", "-e", str(project)]


def shown_command(project: Path) -> str:
    """`install_command` to copy into a terminal."""
    words = ["uv", *install_command(project)[1:]]
    return " ".join(f'"{word}"' if " " in word or "\\" in word else word for word in words)


def install(project: Path) -> str:
    """Install the project into the app's environment. Returns why it failed, or ""."""
    return _run(install_command(project))


def uninstall(name: str) -> str:
    """Take the distribution out of the app's environment. Returns why it failed, or ""."""
    return _run([install_command(Path())[0], "pip", "uninstall", "--python", sys.executable, name])


def _run(command: list[str]) -> str:
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_INSTALL_LIMIT,
        )
    except FileNotFoundError:
        return "uv isn't on PATH."
    except (OSError, subprocess.TimeoutExpired) as error:
        return str(error)
    return "" if done.returncode == 0 else done.stderr.strip()[-2000:]
