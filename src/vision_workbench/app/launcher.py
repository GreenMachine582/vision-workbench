"""Start the app in its container, on the release it was last updated to.

The image copies this file to `/opt/launcher.py` and runs it with the system Python, so it uses the
standard library only. It stays as it is while the app updates: only a new image changes it, so
what it shares with the app, `state.json`, must stay readable by both.

A release the app has downloaded waits in `state.json` as `pending`. The launcher starts it,
keeps it if it answers, and otherwise starts the one that ran before.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from types import FrameType
from typing import Any
from urllib.parse import urlsplit

DATA = "VW_UPDATES"
"""The variable that names the folder of installed releases, for this file and for the app."""
IMAGE = "image"
"""What `state.json` calls the version that came in the image."""
_WAIT = 90  # seconds for a new version to answer


def read_state(data: Path) -> dict[str, Any]:
    state: dict[str, Any] = {
        "current": IMAGE,
        "previous": None,
        "pending": None,
        "image_version": "",
        "failed": "",
        "problems": [],
    }
    with suppress(OSError, ValueError):
        found = json.loads((data / "state.json").read_text("utf-8"))
        if isinstance(found, dict):
            state |= found
    return state


def write_state(data: Path, state: dict[str, Any]) -> None:
    _write(data / "state.json", state)


def venv_of(data: Path, version: str, image: Path) -> Path:
    return image if version == IMAGE else data / "versions" / version / "venv"


def editable_projects(venv: Path) -> dict[str, str]:
    """Each pipeline installed from a folder of its code: its distribution and that folder."""
    found = {}
    for record in venv.glob("lib/python*/site-packages/*.dist-info/direct_url.json"):
        try:
            direct = json.loads(record.read_text("utf-8"))
            if not direct["dir_info"]["editable"]:
                continue
            folder = urllib.request.url2pathname(urlsplit(direct["url"]).path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        found[record.parent.name.removesuffix(".dist-info").rsplit("-", 1)[0]] = folder
    return found


class Launcher:
    def __init__(self, data: Path, image: Path, arguments: Sequence[str]) -> None:
        self.data = data
        self.image = image
        self.arguments = list(arguments)
        self.child: subprocess.Popen[bytes] | None = None
        self.stopping = False
        # Ones that couldn't be installed in the version that is running, to try again in the next.
        self.missing: dict[str, str] = {}

    def run(self) -> int:
        self.data.mkdir(parents=True, exist_ok=True)
        self._adopt_image()
        while True:
            state = read_state(self.data)
            pending = state["pending"]
            version = pending or state["current"]
            if not venv_of(self.data, version, self.image).is_dir():
                if version == IMAGE:
                    print(f"{self.image} is missing", file=sys.stderr)
                    return 1
                self._failed(state, f"{version} isn't installed.")
                continue
            problems = self._restore_pipelines(version)
            self._start(version)
            if not self._answers():
                self._stop()
                if self.stopping:
                    return 0
                if pending:
                    self._failed(state, f"{pending} didn't start, so the one before it is back.")
                    continue
                if version != IMAGE:
                    self._failed(state, f"{version} didn't start.")
                    continue
                return 1
            state = read_state(self.data) | {"problems": problems}
            if pending:
                back = pending == state["previous"]
                state |= {
                    "current": pending,
                    "previous": None if back else state["current"],
                    "pending": None,
                    "failed": "",
                }
            write_state(self.data, state)
            self._prune(state)
            code = self._watch(version)
            self._remember(version)
            if self.stopping or not read_state(self.data)["pending"]:
                return 0 if self.stopping else code

    def stop(self, *_: int | FrameType | None) -> None:
        self.stopping = True
        if self.child:
            self.child.terminate()

    def _adopt_image(self) -> None:
        """A rebuilt image with another version is what the person now wants to run."""
        state = read_state(self.data)
        found = subprocess.run(
            [
                str(self.image / "bin" / "python"),
                "-c",
                "import vision_workbench as v; print(v.__version__)",
            ],
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout.strip()
        if state["image_version"] != found:
            if state["image_version"]:
                state |= {"current": IMAGE, "previous": None, "pending": None, "failed": ""}
            state["image_version"] = found
            write_state(self.data, state)

    def _failed(self, state: dict[str, Any], why: str) -> None:
        """Give up on the version being started, for the one before it."""
        print(why, file=sys.stderr, flush=True)
        if not state["pending"]:
            state["current"] = state["previous"] or IMAGE
            state["previous"] = None
        write_state(self.data, state | {"pending": None, "failed": why})

    def _start(self, version: str) -> None:
        python = venv_of(self.data, version, self.image) / "bin" / "python"
        environment = os.environ | {
            DATA: str(self.data),
            "PATH": f"{python.parent}{os.pathsep}{os.environ.get('PATH', '')}",
            "PIP_PYTHON": str(python),
        }
        self.child = subprocess.Popen(
            [str(python), "-m", "vision_workbench.app", *self.arguments], env=environment
        )

    def _answers(self) -> bool:
        assert self.child
        port = "8790"
        for name, value in zip(self.arguments, [*self.arguments[1:], ""], strict=True):
            if name == "--port":
                port = value
            elif name.startswith("--port="):
                port = name.removeprefix("--port=")
        until = time.monotonic() + _WAIT
        while time.monotonic() < until and self.child.poll() is None and not self.stopping:
            url = f"http://127.0.0.1:{port}/pipelines"
            with suppress(OSError), urllib.request.urlopen(url, timeout=5):
                return True
            time.sleep(0.5)
        return False

    def _watch(self, version: str) -> int:
        """Wait for the app to end, noting what is installed as it changes: a container that is
        replaced loses the image's environment.
        """
        assert self.child
        while True:
            try:
                return self.child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._remember(version)

    def _stop(self) -> None:
        assert self.child
        self.child.terminate()
        try:
            self.child.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()

    def _remember(self, version: str) -> None:
        found = editable_projects(venv_of(self.data, version, self.image))
        _write(self.data / "pipelines.json", self.missing | found)

    def _restore_pipelines(self, version: str) -> list[str]:
        """Install in this version each pipeline the last one had. Returns those that failed."""
        venv = venv_of(self.data, version, self.image)
        wanted: dict[str, str] = {}
        with suppress(OSError, ValueError):
            wanted = dict(json.loads((self.data / "pipelines.json").read_text("utf-8")))
        downloaded = venv.parent / "examples"
        image_examples = Path(os.environ.get("VW_EXAMPLES", "/opt/examples"))
        wanted |= _example_copies(
            downloaded if version != IMAGE and downloaded.is_dir() else image_examples
        )
        here = editable_projects(venv)
        self.missing = {}
        for name, folder in sorted(wanted.items()):
            if here.get(name) == folder or not Path(folder, "pyproject.toml").is_file():
                continue
            done = subprocess.run(
                ["uv", "pip", "install", "--python", str(venv / "bin" / "python")]
                + ["--no-deps", "-e", folder]
            )
            if done.returncode != 0:
                self.missing[name] = folder
        return sorted(self.missing)

    def _prune(self, state: dict[str, Any]) -> None:
        """Delete the releases that are neither running nor there to go back to."""
        for folder in (self.data / "versions").glob("*"):
            if folder.name not in (state["current"], state["previous"]):
                shutil.rmtree(folder, ignore_errors=True)


def _example_copies(source: Path) -> dict[str, str]:
    """The examples' code in the shared folder, to be installed from there so that the app can show
    it. It is the running version's: copied again at each start, over any change made to it. Other
    files there, such as labels, are left.
    """
    shared = os.environ.get("VW_FOLDERS", "").split(os.pathsep)[0]
    if not shared or not source.is_dir():
        return {}
    found = {}
    for example in sorted(source.iterdir()):
        copy = Path(shared, "pipelines", example.name)
        try:
            for old in copy.glob("src/*/*.py"):
                if not (example / old.relative_to(copy)).exists():
                    old.unlink()
            shutil.copytree(example, copy, dirs_exist_ok=True)
        except OSError as error:
            print(f"couldn't copy the {example.name} example: {error}", file=sys.stderr)
            continue
        found[example.name.replace("-", "_")] = str(copy)
    return found


def _write(path: Path, value: object) -> None:
    new = path.with_suffix(".tmp")
    new.write_text(json.dumps(value, indent=2) + "\n", "utf-8")
    new.replace(path)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    image = Path(os.environ.get("VW_IMAGE_VENV", "/opt/venv"))
    data = os.environ.get(DATA)
    if not data:  # no updates: as if the app were started directly
        python = str(image / "bin" / "python")
        os.execv(python, [python, "-m", "vision_workbench.app", *arguments])
    launcher = Launcher(Path(data), image, arguments)
    signal.signal(signal.SIGTERM, launcher.stop)
    signal.signal(signal.SIGINT, launcher.stop)
    return launcher.run()


if __name__ == "__main__":
    sys.exit(main())
