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
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from PIL import Image

from vision_workbench.app import forms
from vision_workbench.app.workspace import Workspace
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

    def configure(self, config: dict[str, Any] | None) -> str:
        """Run with these settings from now on, or say why the pipeline won't open with them."""
        with self.lock:
            new = Worker(self.worker.name, config, checked=True)
            try:
                new.start()
            except WorkerError as error:
                with suppress(WorkerError):
                    new.close()
                return str(error)
            with suppress(WorkerError):
                self.worker.close()
            self.worker = new
            self.run = None
            return ""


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


def add_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    live: Live,
    workspace: Workspace | None = None,
) -> None:
    def source(name: str, info: PipelineInfo) -> dict[str, Any]:
        """The pipeline's project in the workspace, to edit beside its frames."""
        project = workspace.project_of(info.package) if workspace and info.package else None
        if workspace is None or project is None:
            return {"project": None, "sources": []}
        files = workspace.projects()[project]
        # The module the pipeline is loaded from comes first, and so is the one that shows.
        module = discover()[name][0].value.partition(":")[0].replace(".", "/") + ".py"
        order = sorted(files, key=lambda file: file != module)
        return {
            "project": project,
            "sources": [(file, workspace.read(files[file])) for file in order],
        }

    def settings(name: str, info: PipelineInfo, **context: Any) -> dict[str, Any]:
        config = live.pipeline(name).worker.config
        return {
            "pipeline": name,
            "about": info.config_schema.get("description"),
            "fields": forms.schema_fields(info.config_schema, config),
            "config": config,
            "errors": {},
            "applied": False,
        } | context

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
        if run.info:
            context |= settings(name, run.info) | source(name, run.info)
            context["has_workspace"] = workspace is not None
        if run.frames:
            if frame not in run.frames:
                frame = next(iter(run.frames))
            assert run.info is not None
            names = list(run.frames)
            at = names.index(frame)
            context["previous"] = names[at - 1]
            context["next"] = names[(at + 1) % len(names)]
            context["position"] = f"{at + 1} of {len(names)}"
            context["current"] = frame
            context["shown"] = run.frames[frame]
            context["results"] = {each: shown.result for each, shown in run.frames.items()}
            context["colors"] = {
                label: "#{:02x}{:02x}{:02x}".format(*color)
                for label, color in label_colors(run.info.labels).items()
            }
        return page(request, "pages/live_frames.html", **context)

    @app.post("/pipelines/{name}/config")
    async def configure(request: Request, name: str) -> HTMLResponse:
        pipeline = live.pipeline(name)
        posted = {key: str(value) for key, value in (await request.form()).items()}
        run = await run_in_threadpool(pipeline.results, live.folder)
        if run.info is None:
            raise HTTPException(409, "the pipeline didn't run")
        schema = run.info.config_schema
        config: dict[str, Any] | None = None
        errors: dict[str, str] = {}
        if "reset" not in posted:
            config, errors = forms.parse(schema, posted)
        if not errors:
            problem = await run_in_threadpool(pipeline.configure, config)
            errors = {"": problem} if problem else {}
        context = settings(name, run.info, errors=errors, applied=not errors)
        if errors:  # show what was typed, not what is in use
            context["fields"] = forms.schema_fields(schema, config)
        return page(request, "parts/live_config.html", 422 if errors else 200, **context)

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
