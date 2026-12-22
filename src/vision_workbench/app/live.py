"""The app's pages for installed pipelines and a folder of real frames.

Each pipeline runs in its own worker process, which refuses code outside the allowlist. A folder's
frames go through one session in `vision run`'s order, and the results are kept until a reload, so
that looking at them again can't change them.
"""

import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from PIL import Image

from vision_workbench.colors import label_colors
from vision_workbench.contracts import Frame, Result
from vision_workbench.images import ImageError, find_images, read_image
from vision_workbench.runtime import discover
from vision_workbench.worker import PipelineInfo, Worker, WorkerError

# After this many worker failures in a row the rest of the folder isn't tried: a pipeline that
# hangs on every frame would otherwise hold the page for the time limit times the frames.
GIVE_UP = 3


@dataclass(frozen=True)
class Shown:
    """What became of one frame: a result, or why there isn't one."""

    result: Result | None = None
    size: tuple[int, int] | None = None
    """Width and height, when the image could be read."""
    error: str = ""
    traceback: str = ""


@dataclass(frozen=True)
class Run:
    """A pipeline over the folder. Without `info`, it didn't load and `error` says why."""

    info: PipelineInfo | None = None
    frames: dict[str, Shown] = field(default_factory=dict)
    error: str = ""
    traceback: str = ""


class _Pipeline:
    def __init__(self, name: str) -> None:
        self.worker = Worker(name, checked=True)
        self.lock = threading.Lock()
        self.run: Run | None = None

    def results(self, folder: Path) -> Run:
        with self.lock:
            if self.run is None:
                self.run = _run(self.worker, folder)
            return self.run

    def reload(self) -> None:
        with self.lock:
            with suppress(WorkerError):  # it is being thrown away, broken or not
                self.worker.close()
            self.run = None


class Live:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._pipelines: dict[str, _Pipeline] = {}
        self._lock = threading.Lock()

    def pipeline(self, name: str) -> _Pipeline:
        if name not in discover():
            raise HTTPException(404, f"no pipeline named {name!r}")
        with self._lock:
            if name not in self._pipelines:
                self._pipelines[name] = _Pipeline(name)
            return self._pipelines[name]

    def close(self) -> None:
        for pipeline in self._pipelines.values():
            pipeline.reload()


def _run(worker: Worker, folder: Path) -> Run:
    try:
        info = worker.start()
        images = find_images(folder)
    except (WorkerError, ImageError) as error:
        return Run(error=str(error), traceback=getattr(error, "traceback", ""))
    frames: dict[str, Shown] = {}
    failures = 0
    for name, path in images.items():
        if failures == GIVE_UP:
            frames[name] = Shown(error=f"Not run: the {GIVE_UP} frames before it failed.")
            continue
        try:
            pixels = read_image(path)
        except ImageError as error:
            frames[name] = Shown(error=str(error))
            continue
        size = (pixels.shape[1], pixels.shape[0])
        try:
            frames[name] = Shown(result=worker.process(Frame(name, pixels)), size=size)
            failures = 0
        except WorkerError as error:
            trace = getattr(error, "traceback", "")
            frames[name] = Shown(size=size, error=str(error), traceback=trace)
            failures += 1
    return Run(info=info, frames=frames)


def add_pages(app: FastAPI, page: Callable[..., HTMLResponse], live: Live) -> None:
    @app.get("/pipelines")
    def pipelines(request: Request) -> HTMLResponse:
        found = [
            (name, [entry.dist for entry in entries if entry.dist])
            for name, entries in discover().items()
        ]
        return page(request, "pages/live_pipelines.html", pipelines=found, folder=live.folder)

    @app.get("/pipelines/{name}")
    def pipeline_home(name: str) -> RedirectResponse:
        live.pipeline(name)
        return RedirectResponse(f"/pipelines/{name}/frames")

    @app.get("/pipelines/{name}/frames")
    def frames(request: Request, name: str, frame: str = "") -> HTMLResponse:
        run = live.pipeline(name).results(live.folder)
        context: dict[str, Any] = {"pipeline": name, "run": run, "folder": live.folder}
        if run.frames:
            if frame not in run.frames:
                frame = next(iter(run.frames))
            assert run.info is not None
            context["current"] = frame
            context["shown"] = run.frames[frame]
            context["results"] = {each: shown.result for each, shown in run.frames.items()}
            context["colors"] = {
                label: "#{:02x}{:02x}{:02x}".format(*color)
                for label, color in label_colors(run.info.labels).items()
            }
        return page(request, "pages/live_frames.html", **context)

    @app.post("/pipelines/{name}/reload")
    def reload(name: str) -> RedirectResponse:
        live.pipeline(name).reload()
        return RedirectResponse(f"/pipelines/{name}/frames", status_code=303)

    @app.get("/frame-image")
    def frame_image(frame: str) -> Response:
        """The pixels as the pipeline gets them, so outlines sit where it put them."""
        try:
            path = find_images(live.folder)[frame]  # only ever a file that was found there
            pixels = read_image(path)
        except (KeyError, ImageError) as error:
            raise HTTPException(404, "no such frame") from error
        buffer = BytesIO()
        Image.fromarray(pixels).save(buffer, "PNG")
        headers = {"Cache-Control": "no-store"}
        return Response(buffer.getvalue(), media_type="image/png", headers=headers)
