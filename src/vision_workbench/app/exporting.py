"""The Export button: run `vision export` on a pipeline's project, and offer the wheel to download.

The export runs as a command of its own, as it would in a terminal, so what it refuses is refused
here in the same words. The wheel is kept in a temporary folder until the next export or until the
app stops, and reaches the person through their browser: in a container, a path would be no use.
"""

import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

import vision_workbench
from vision_workbench.app.folders import is_example
from vision_workbench.app.updates import REPOSITORY
from vision_workbench.app.workspace import Workspace
from vision_workbench.export import ExportError, _installed_from
from vision_workbench.runtime import discover
from vision_workbench.worker import Worker, WorkerError

_LIMIT = 1800  # seconds for one export
_COMMAND = "import sys; from vision_workbench.cli import main; sys.exit(main())"
# Git's settings for an export in a container: the shared folder belongs to another user, and a
# repository made on Windows may have CRLF line endings, which would otherwise look like changes.
# It takes a file, because Git doesn't hand settings from the environment to what serves a clone.
CONTAINER_GIT = "[safe]\n\tdirectory = *\n[core]\n\tautocrlf = input\n"


@dataclass(frozen=True)
class Export:
    """One export of a project: under way, refused with a reason, or a wheel to download."""

    running: bool = False
    wheel: Path | None = None
    commit: str = ""
    refused: str = ""
    log: str = ""


def workbench_source() -> str:
    """The vision-workbench to check the wheel with: the running one, or else its release."""
    try:
        return _installed_from()
    except ExportError:  # as in the container, whose source is gone once the image is built
        version = vision_workbench.__version__
        return f"vision-workbench[images] @ git+https://github.com/{REPOSITORY}@v{version}"


def unchecked(project_package: str) -> str:
    """Why the app won't run this package's pipelines, or "". It loads each one as the app does,
    refusing code outside the allowlist, because an export runs them without that check.
    """
    for name, entries in discover().items():
        if entries[0].dist is None or entries[0].dist.name != project_package:
            continue
        worker = Worker(name, checked=True)
        try:
            worker.start()
        except WorkerError as error:
            return f"{name} didn't load: {error}"
        finally:
            worker.close()
    return ""


def run_export(project: Path, output: Path, env: Mapping[str, str]) -> Export:
    """`vision export`, and what came of it."""
    command = [sys.executable, "-I", "-c", _COMMAND, "export", str(project), str(output)]
    try:
        done = subprocess.run(
            [*command, "--workbench", workbench_source()],
            cwd=output,
            env=os.environ | dict(env) | {"PYTHONIOENCODING": "utf-8:backslashreplace"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=_LIMIT,
        )
    except subprocess.TimeoutExpired:
        return Export(refused=f"It took more than {_LIMIT // 60} minutes, so it was stopped.")
    log = done.stdout.strip()
    wheels = list(output.glob("*.whl"))
    if done.returncode == 0 and len(wheels) == 1:
        commit = re.search(r"^building from commit (\w+)", log, re.MULTILINE)
        return Export(wheel=wheels[0], commit=commit[1] if commit else "", log=log)
    _, found, reason = f"\n{log}".rpartition("\nerror: ")
    return Export(refused=reason if found else "The export failed. The log says why.", log=log)


class Exports:
    def __init__(self, container: bool) -> None:
        self._made: dict[Path, Export] = {}
        self._lock = threading.Lock()
        self._folder = tempfile.TemporaryDirectory(
            prefix="vision-app-export-", ignore_cleanup_errors=True
        )
        self.env: dict[str, str] = {}
        if container:
            settings = Path(self._folder.name, "gitconfig")
            settings.write_text(CONTAINER_GIT, encoding="utf-8")
            self.env["GIT_CONFIG_GLOBAL"] = str(settings)

    def of(self, project: Path) -> Export | None:
        return self._made.get(project)

    def start(self, project: Path, package: str) -> None:
        """Start an export of `project`, unless one of it is under way."""
        with self._lock:
            last = self._made.get(project)
            if last and last.running:
                return
            self._made[project] = Export(running=True)
        if last and last.wheel:
            last.wheel.unlink(missing_ok=True)
        threading.Thread(target=self._run, args=(project, package), daemon=True).start()

    def _run(self, project: Path, package: str) -> None:
        made = Export(refused="It failed. The app's log says why.")
        try:
            if problem := unchecked(package):
                made = Export(refused=problem)
            else:
                output = Path(tempfile.mkdtemp(dir=self._folder.name))
                made = run_export(project, output, self.env)
        except OSError as error:
            made = Export(refused=f"It couldn't be run: {error}")
        finally:
            self._made[project] = made


def add_export_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    workspace: Workspace,
    secret: str,
    exports: Exports,
) -> None:
    """Exporting takes the key, as saving does: it runs the project's build and its code."""

    def found(name: str) -> tuple[Path | None, str]:
        """The pipeline's project, if its code folder is known, and its distribution."""
        entries = discover().get(name)
        if not entries:
            raise HTTPException(404, f"no pipeline named {name!r}")
        package = entries[0].dist.name if entries[0].dist else ""
        listed = workspace.project_of(package) if package else None
        return (workspace.directories()[listed] if listed else None), package

    def fragment(request: Request, name: str, project: Path | None) -> HTMLResponse:
        export = exports.of(project) if project else None
        return page(request, "parts/export.html", pipeline=name, project=project, export=export)

    @app.get("/pipelines/{name}/export")
    def show(request: Request, name: str) -> HTMLResponse:
        project, _ = found(name)
        if is_example(name):
            return HTMLResponse("")
        return fragment(request, name, project)

    @app.post("/pipelines/{name}/export")
    def start(request: Request, name: str, x_vw_key: str = Header("")) -> HTMLResponse:
        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            raise HTTPException(403, "Reload the page, then try again.")
        project, package = found(name)
        if project is None or is_example(name):
            raise HTTPException(409, "This pipeline can't be exported.")
        exports.start(project, package)
        return fragment(request, name, project)

    @app.get("/pipelines/{name}/export/file")
    def download(name: str) -> FileResponse:
        project, _ = found(name)
        export = exports.of(project) if project else None
        if export is None or export.wheel is None or not export.wheel.is_file():
            raise HTTPException(404, "there is no exported wheel; export again")
        return FileResponse(
            export.wheel, media_type="application/octet-stream", filename=export.wheel.name
        )
