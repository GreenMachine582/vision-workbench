"""Update the app in its container to the newest published release, or go back to the one before.

Only a published release is offered, by its tag, never a branch. Its source is downloaded and
installed with the dependencies its lock file names, into a folder of its own. The app then stops,
and `launcher.py` starts the new version.
"""

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from greentechhub_ui import toast

import vision_workbench
from vision_workbench.app import launcher

REPOSITORY = "GreenMachine582/vision-workbench"
# Whoever runs the container may point these elsewhere, to try an update before it is released.
LATEST = "VW_LATEST_URL"
RELEASES = "VW_RELEASES_URL"
ARCHIVE = "VW_ARCHIVE_URL"
_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_INSTALL_LIMIT = 900  # seconds
_CHECK_AGAIN = 300  # seconds that the newest release is remembered


class Failed(Exception):
    """Why a release wasn't installed."""


def numbers(version: str) -> tuple[int, int, int]:
    found = _TAG.fullmatch(version if version.startswith("v") else f"v{version}")
    if not found:
        raise Failed(f"{version!r} isn't a release's version.")
    return int(found[1]), int(found[2]), int(found[3])


def latest_release() -> str:
    """The tag of the newest published release, which GitHub keeps apart from drafts."""
    url = os.environ.get(LATEST) or f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
    request = urllib.request.Request(url, headers={"User-Agent": "vision-workbench"})
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            tag = json.load(reply)["tag_name"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Failed(f"Couldn't ask GitHub for the newest release: {error}") from error
    numbers(str(tag))
    return str(tag)


def releases() -> list[dict[str, Any]]:
    """The last few published releases and what each one's notes list, newest first."""
    url = os.environ.get(RELEASES) or (
        f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=5"
    )
    request = urllib.request.Request(url, headers={"User-Agent": "vision-workbench"})
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            return [
                _release(found)
                for found in json.load(reply)
                if not (found["draft"] or found["prerelease"])
                and _TAG.fullmatch(str(found["tag_name"]))
            ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Failed(f"Couldn't load the release notes: {error}") from error


def _release(found: Mapping[str, Any]) -> dict[str, Any]:
    tag = str(found["tag_name"])
    return {
        "tag": tag,
        "date": str(found["published_at"] or "")[:10],
        "url": f"https://github.com/{REPOSITORY}/releases/tag/{tag}",
        "sections": sections(str(found["body"] or "")),
    }


def sections(notes: str) -> list[tuple[str, list[str]]]:
    """The headings and bullets of a release's notes, as plain text: no links or HTML of theirs."""
    found: list[tuple[str, list[str]]] = []
    for line in notes.splitlines():
        if line.startswith("### "):
            found.append((line[4:].strip(), []))
        elif line.startswith(("* ", "- ")):
            text = re.sub(r"\s*\(\[[^\]]*\]\([^)]*\)\)", "", line[2:])  # its PR and commit
            text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("**", "").replace("`", "")
            if not found:
                found.append(("Changes", []))
            found[-1][1].append(text.strip())
    return [(heading, items) for heading, items in found if items]


def install_release(data: Path, tag: str) -> None:
    """Put the release `tag` in `data/versions/tag`, ready for the launcher to start."""
    numbers(tag)
    template = os.environ.get(ARCHIVE) or (
        f"https://github.com/{REPOSITORY}/archive/refs/tags/{{tag}}.tar.gz"
    )
    target = data / "versions" / tag
    shutil.rmtree(target, ignore_errors=True)  # what an attempt that was cut off left
    target.mkdir(parents=True)
    try:
        with tempfile.TemporaryDirectory(dir=data) as scratch:
            archive = Path(scratch) / "source.tar.gz"
            url = template.format(tag=tag)
            with urllib.request.urlopen(url, timeout=60) as reply, archive.open("wb") as file:
                shutil.copyfileobj(reply, file)
            with tarfile.open(archive) as packed:
                packed.extractall(Path(scratch) / "source", filter="data")
            (source,) = (Path(scratch) / "source").iterdir()
            _sync(source, target / "venv")
            if (source / "examples").is_dir():  # for the launcher to show their code
                shutil.copytree(source / "examples", target / "examples")
    except (OSError, ValueError, tarfile.TarError, subprocess.TimeoutExpired) as error:
        shutil.rmtree(target, ignore_errors=True)
        raise Failed(f"Couldn't install {tag}: {error}") from error
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def _sync(source: Path, venv: Path) -> None:
    """The same install as the image's own, from the release's lock file."""
    done = subprocess.run(
        ["uv", "sync", "--locked", "--no-dev", "--no-editable", "--all-packages", "--extra", "app"],
        cwd=source,
        env=os.environ | {"UV_PROJECT_ENVIRONMENT": str(venv)},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=_INSTALL_LIMIT,
    )
    if done.returncode != 0:
        raise Failed(f"Installing failed: {done.stderr.strip()[-1500:]}")


def restart() -> None:
    """End the app, a moment after its reply has gone, for the launcher to start the next."""
    threading.Timer(1, os.kill, (os.getpid(), signal.SIGTERM)).start()


class Updates:
    def __init__(self, data: Path) -> None:
        self.data = data
        self.working = ""
        """What is being done, while something is."""
        self.error = ""
        self._busy = threading.Lock()
        self._latest = ("", 0.0)
        self._releases: tuple[list[dict[str, Any]], float] = ([], 0.0)
        self._told = ""  # the newer release that has been announced

    def latest(self, again: bool = False) -> str:
        """The newest release, as last asked unless that was a while ago, or `again` is asked."""
        tag, when = self._latest
        if again or not tag or time.monotonic() - when > _CHECK_AGAIN:
            tag = latest_release()
            self._latest = (tag, time.monotonic())
        return tag

    def releases(self, again: bool = False) -> list[dict[str, Any]]:
        found, when = self._releases
        if again or not found or time.monotonic() - when > _CHECK_AGAIN:
            found = releases()
            self._releases = (found, time.monotonic())
        return found

    def news(self) -> str:
        """The newer release's tag the first time it is found, and nothing after that."""
        try:
            newest = self.latest()
        except Failed:
            return ""
        if newest == self._told or numbers(newest) <= numbers(vision_workbench.__version__):
            return ""
        self._told = newest
        return newest

    def shown(self, again: bool = False) -> dict[str, Any]:
        """What the Settings page says."""
        state = launcher.read_state(self.data)
        image = f"v{state['image_version']}"
        previous, pending = (
            image if version == launcher.IMAGE else version
            for version in (state["previous"], state["pending"])
        )
        newest, unknown = "", ""
        try:
            newest = self.latest(again)
        except Failed as failed:
            unknown = str(failed)
        minutes = int((time.monotonic() - self._latest[1]) // 60)
        checked = f"{minutes} min ago" if minutes else "just now"
        current = vision_workbench.__version__
        notes, unread = [], ""
        try:
            notes = [
                release
                | {
                    "installed": numbers(release["tag"]) == numbers(current),
                    "new": numbers(release["tag"]) > numbers(current),
                }
                for release in self.releases(again)
            ]
        except Failed as failed:
            unread = str(failed)
        return {
            "releases": notes,
            "unread": unread,
            "repository": f"https://github.com/{REPOSITORY}",
            "current": f"v{current}",
            "newest": newest,
            "newer": bool(newest) and numbers(newest) > numbers(current),
            "notes": f"https://github.com/{REPOSITORY}/releases/tag/{newest}" if newest else "",
            "checked": checked if newest else "",
            "unknown": unknown,
            "previous": previous,
            "working": self.working or (f"Starting {pending}" if pending else ""),
            "error": self.error or state["failed"],
            "problems": state["problems"],
        }

    def update(self) -> bool:
        """Start installing the newest release. False if something is already under way."""
        return self._run("Installing the new release", self._update)

    def go_back(self) -> bool:
        return self._run("Going back", self._back)

    def _run(self, doing: str, work: Callable[[], None]) -> bool:
        if not self._busy.acquire(blocking=False):
            return False
        self.working, self.error = doing, ""

        def run() -> None:
            try:
                work()
            except Failed as failed:
                self.error, self.working = str(failed), ""
                self._busy.release()
            except BaseException:
                self.error, self.working = "It failed. The container's log says why.", ""
                self._busy.release()
                raise
            # Otherwise the app is stopping, and nothing else may start.

        threading.Thread(target=run, daemon=True).start()
        return True

    def _update(self) -> None:
        tag = latest_release()
        if numbers(tag) <= numbers(vision_workbench.__version__):
            raise Failed("There is no newer release.")
        self.working = f"Installing {tag}"
        state = launcher.read_state(self.data)
        # The one to go back to, or the image's own, is there already.
        if tag != state["previous"]:
            install_release(self.data, tag)
        self._switch(tag)

    def _back(self) -> None:
        previous = launcher.read_state(self.data)["previous"]
        if not previous:
            raise Failed("There is no earlier version to go back to.")
        self._switch(previous)

    def _switch(self, version: str) -> None:
        state = launcher.read_state(self.data)
        launcher.write_state(self.data, state | {"pending": version, "failed": ""})
        restart()


def add_update_pages(
    app: FastAPI, page: Callable[..., HTMLResponse], updates: Updates, secret: str
) -> None:
    """Every post takes the key, as saving does: only the app's own pages may make them."""

    def fragment(request: Request, again: bool = False) -> HTMLResponse:
        return page(request, "parts/update.html", 200, update=updates.shown(again))

    def announce(response: Response) -> Response:
        if tag := updates.news():
            response.headers["HX-Trigger"] = toast(
                f"{tag} is out.",
                "info",
                title="New release",
                action={"label": "Open Settings", "url": "/settings"},
                duration=0,
            )
        return response

    app.state.update_notices = True
    app.state.updating = lambda: updates.working

    @app.get("/update/notice")
    def notice() -> Response:
        return announce(Response(status_code=204))

    def keyed(sent: str) -> None:
        if not secrets.compare_digest(sent.encode(), secret.encode()):
            raise HTTPException(403, "Reload the page, then try again.")

    @app.get("/update")
    def show(request: Request) -> HTMLResponse:
        return fragment(request)

    @app.post("/update/check")
    def check(request: Request, x_vw_key: str = Header("")) -> HTMLResponse:
        keyed(x_vw_key)
        found = fragment(request, again=True)
        announce(found)
        return found

    @app.post("/update")
    def update(request: Request, x_vw_key: str = Header("")) -> HTMLResponse:
        keyed(x_vw_key)
        updates.update()
        return fragment(request)

    @app.post("/update/back")
    def back(request: Request, x_vw_key: str = Header("")) -> HTMLResponse:
        keyed(x_vw_key)
        updates.go_back()
        return fragment(request)
