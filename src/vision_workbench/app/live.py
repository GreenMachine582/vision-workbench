"""The app's pages for installed pipelines, each over its own folder of real frames.

Each pipeline runs in its own worker process, which refuses code outside the allowlist. A folder's
frames go through one session in `vision run`'s order, and the results are kept until a reload, so
that looking at them again can't change them.
"""

import secrets
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from numpy.typing import NDArray
from PIL import Image

from vision_workbench.app import forms, rename
from vision_workbench.app.folders import Folders, example_of, is_example
from vision_workbench.app.saved import SavedConfigs
from vision_workbench.app.workspace import Workspace, used_by, worth_showing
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
    revised: bool = False
    """Whether the pipeline changed the result after it had read the later frames."""


@dataclass(frozen=True)
class Run:
    """A pipeline over the folder. Without `info`, it didn't load and `error` says why."""

    info: PipelineInfo | None = None
    frames: dict[str, Shown] = field(default_factory=dict)
    error: str = ""
    traceback: str = ""
    unfinished: str = ""
    """Why the results are still the first ones, when `finish` failed."""


@dataclass(frozen=True)
class Stages:
    """The images a pipeline showed for one frame, as PNG by name, or why there are none."""

    images: dict[str, bytes] = field(default_factory=dict)
    error: str = ""
    traceback: str = ""


class _Pipeline:
    def __init__(self, name: str, config: dict[str, Any] | None = None) -> None:
        self.worker = Worker(name, config, checked=True)
        self.refused = ""
        """Why the saved settings aren't in use, when the pipeline wouldn't open with them."""
        self._refused_config: dict[str, Any] | None = None
        self.lock = threading.Lock()
        self.run: Run | None = None
        self._ran_on: Path | None = None
        # A second session draws the stages, so that looking at them can't change the results.
        self._drawing: Worker | None = None
        self._drawn: tuple[tuple[Path, str], Stages] | None = None  # the last frame's

    def stages(self, folder: Path, frame: str) -> Stages:
        with self.lock:
            if self._drawn is None or self._drawn[0] != (folder, frame):
                if self._drawing is None:
                    self._drawing = Worker(self.worker.name, self.worker.config, checked=True)
                self._drawn = (folder, frame), _stages(self._drawing, folder, frame)
            return self._drawn[1]

    def _forget_stages(self) -> None:
        drawing, self._drawing, self._drawn = self._drawing, None, None
        if drawing is not None:
            with suppress(WorkerError):
                drawing.close()

    def results(self, folder: Path | None) -> Run:
        with self.lock:
            if self.run is None or self._ran_on != folder:
                self._forget_stages()
                self._drop_refused_config()
                self.run = _run(self.worker, folder)
                self._ran_on = folder
            return self.run

    def _drop_refused_config(self) -> None:
        """Fall back to the defaults if the pipeline opens with them and not with its settings,
        as after a change to its config model. Without this there'd be no form to put it right.
        """
        if self.worker.config is None:
            return
        try:
            self.worker.start()
        except WorkerError as error:
            plain = Worker(self.worker.name, checked=True)
            try:
                plain.start()
            except WorkerError:  # it doesn't load at all, so the settings aren't to blame
                return
            self._refused_config = dict(self.worker.config)
            self.worker, self.refused = plain, str(error)

    def reload(self) -> None:
        with self.lock:
            with suppress(WorkerError):  # it is being thrown away, broken or not
                self.worker.close()
            if self.refused:  # the code may have changed, so try the settings again
                self.worker = Worker(self.worker.name, self._refused_config, checked=True)
                self.refused = ""
            self._forget_stages()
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
            self.refused = ""
            self._forget_stages()
            self.run = None
            return ""


class Live:
    def __init__(self, folders: Folders, saved: SavedConfigs | None = None) -> None:
        self.folders = folders
        self.saved = saved
        """Where settings are kept, or None if this app writes nothing."""
        self._pipelines: dict[str, _Pipeline] = {}
        self._lock = threading.Lock()

    def pipeline(self, name: str) -> _Pipeline:
        if name not in discover():
            raise HTTPException(404, f"no pipeline named {name!r}")
        with self._lock:
            if name not in self._pipelines:
                config = self.saved.read(name) if self.saved else None
                self._pipelines[name] = _Pipeline(name, config)
            return self._pipelines[name]

    def drop(self, name: str) -> None:
        """Stop a pipeline's workers and forget it, as when it is renamed."""
        with self._lock:
            pipeline = self._pipelines.pop(name, None)
        if pipeline:
            pipeline.reload()

    def close(self) -> None:
        for pipeline in self._pipelines.values():
            pipeline.reload()


def _defaults(schema: Mapping[str, Any]) -> dict[str, Any]:
    return {each.name: each.default for each in forms.schema_fields(schema)}


def _state(
    schema: Mapping[str, Any], used: Mapping[str, Any] | None, saved: Mapping[str, Any] | None
) -> str:
    """Whether the settings in use are the "saved" ones, the "defaults", or "unsaved"."""
    defaults = _defaults(schema)
    if defaults | dict(used or {}) != defaults | dict(saved or {}):
        return "unsaved"
    return "defaults" if saved is None else "saved"


def _run(worker: Worker, folder: Path | None) -> Run:
    """Without a folder the pipeline is loaded, for its settings and code, and runs on nothing."""
    try:
        info = worker.start()
        images = find_images(folder) if folder else {}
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
    unfinished = ""
    try:
        for result in worker.finish():
            shown = frames[result.frame_id]
            if result != shown.result:
                frames[result.frame_id] = replace(shown, result=result, revised=True)
    except WorkerError as error:
        unfinished = str(error)
    return Run(info=info, frames=frames, unfinished=unfinished)


def _png(pixels: NDArray[np.uint8]) -> bytes:
    buffer = BytesIO()
    Image.fromarray(pixels).save(buffer, "PNG")
    return buffer.getvalue()


def _stages(worker: Worker, folder: Path, frame: str) -> Stages:
    try:
        pixels = read_image(find_images(folder)[frame])
        _, images = worker.process_stages(Frame(frame, pixels))
    except KeyError:
        return Stages(error="The frame is no longer in the folder. Reload the page.")
    except (WorkerError, ImageError) as error:
        return Stages(error=str(error), traceback=getattr(error, "traceback", ""))
    return Stages({image.name: _png(image.pixels) for image in images})


def add_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    live: Live,
    workspace: Workspace | None = None,
    secret: str = "",
) -> None:
    def source(name: str, info: PipelineInfo) -> dict[str, Any]:
        """The pipeline's project in the workspace, to edit beside its frames."""
        project = workspace.project_of(info.package) if workspace and info.package else None
        if workspace is None or project is None:
            return {"project": None, "sources": []}
        files = workspace.projects()[project]
        module = discover()[name][0].value.partition(":")[0]
        # A module that isn't listed, as in a subpackage, leaves no way to tell: show them all.
        used = worth_showing(used_by(files, module) or files, files)
        sources = [(file, workspace.read(files[file])) for file in used]
        return {"project": project, "sources": sources}

    def settings(name: str, info: PipelineInfo, **context: Any) -> dict[str, Any]:
        pipeline = live.pipeline(name)
        config = pipeline.worker.config
        kept = None
        if live.saved:
            found = live.saved.read(name)
            kept = {
                "state": _state(info.config_schema, config, found),
                "path": live.saved.path(name) if found is not None else None,
                "refused": pipeline.refused,
            }
        return {
            "kept": kept,
            "pipeline": name,
            "about": info.config_schema.get("description"),
            "fields": forms.schema_fields(info.config_schema, config),
            "config": config,
            "errors": {},
            "applied": False,
        } | context

    @app.get("/pipelines")
    def pipelines(request: Request) -> HTMLResponse:
        directories = workspace.directories() if workspace else {}
        rows, shown = [], set()
        for name, entries in discover().items():
            dists = [entry.dist for entry in entries if entry.dist]
            project = workspace.project_of(dists[0].name) if workspace and dists else None
            shown.add(project)
            rows.append(
                {
                    "name": name,
                    "dists": dists,
                    "project": project,
                    "images": live.folders.of(name),
                    "example": is_example(name),
                    "installed": True,
                }
            )
        # Code folders whose pipeline isn't installed beside the app, so it can't be run yet.
        rows += [
            {"name": project, "project": project, "installed": False}
            for project in directories
            if project not in shown
        ]
        for row in rows:
            directory = directories.get(str(row["project"]))
            row["code"] = directory
            # One that is only there for being in the --pipelines folder can't be taken off.
            row["removable"] = bool(
                directory
                and workspace
                and workspace.saved
                and directory.parent != workspace.folder
                and directory not in workspace.examples()
            )
        return page(
            request, "pages/live_pipelines.html", pipelines=rows, choosing=live.folders.choosing
        )

    @app.get("/pipelines/{name}")
    def pipeline_home(name: str) -> RedirectResponse:
        live.pipeline(name)
        return RedirectResponse(f"/pipelines/{name}/frames")

    @app.get("/pipelines/{name}/frames")
    def frames(request: Request, name: str, frame: str = "") -> HTMLResponse:
        pipeline = live.pipeline(name)
        folder = live.folders.of(name)
        run = pipeline.results(folder)
        builds = discover()[name][0].dist
        project = workspace.project_of(builds.name) if workspace and builds else None
        context: dict[str, Any] = {
            "code_folder": workspace.directories()[project] if workspace and project else None,
            "setting_code": bool(workspace and workspace.saved),
            "pipeline": name,
            "run": run,
            "folder": folder,
            "choosing": live.folders.choosing,
            "suggested": live.folders.shared,
            "example": is_example(name),
            "own_images": example_of(name),
        }
        directory = context["code_folder"]
        if directory and context["setting_code"] and not context["example"]:
            context["renaming"] = True
            context["rename_blocker"] = rename.blocker(directory, name)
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
        saving = posted.pop("vw-save", None) is not None
        if saving:  # it writes a file, so it takes the key, as other saving does
            sent = request.headers.get("x-vw-key", "")
            if live.saved is None or not secrets.compare_digest(sent.encode(), secret.encode()):
                raise HTTPException(403, "not saved: reload the page, then try again")
        run = await run_in_threadpool(pipeline.results, live.folders.of(name))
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
        applied, status = not errors, 422 if errors else 200
        if saving and applied:
            assert live.saved is not None and config is not None
            defaults = _defaults(schema)
            try:
                live.saved.write(name, None if defaults | config == defaults else config)
            except OSError as error:
                errors, status = {"": f"Applied, but not saved: {error.strerror}."}, 409
        context = settings(name, run.info, errors=errors, applied=applied)
        if errors and not applied:  # show what was typed, not what is in use
            context["fields"] = forms.schema_fields(schema, config)
        return page(request, "parts/live_config.html", status, **context)

    @app.post("/pipelines/{name}/reload")
    def reload(name: str) -> RedirectResponse:
        live.pipeline(name).reload()
        return RedirectResponse(f"/pipelines/{name}/frames", status_code=303)

    def image_response(png: bytes) -> Response:
        return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})

    def stages_of(name: str, frame: str) -> tuple[tuple[str, ...], Stages]:
        pipeline = live.pipeline(name)
        folder = live.folders.of(name)
        run = pipeline.results(folder)
        if folder is None or run.info is None or frame not in run.frames:
            raise HTTPException(404, "no such frame")
        if not run.info.stages:
            return (), Stages()
        return run.info.stages, pipeline.stages(folder, frame)

    @app.get("/pipelines/{name}/stages")
    def stages(request: Request, name: str, frame: str, stage: str = "") -> HTMLResponse:
        names, drawn = stages_of(name, frame)
        if stage not in names:
            stage = next((each for each in names if each in drawn.images), "")
        return page(
            request,
            "parts/live_stages.html",
            pipeline=name,
            frame=frame,
            names=names,
            stage=stage,
            drawn=drawn,
        )

    @app.get("/pipelines/{name}/stage-image")
    def stage_image(name: str, frame: str, stage: str) -> Response:
        png = stages_of(name, frame)[1].images.get(stage)
        if png is None:
            raise HTTPException(404, "no such stage")
        return image_response(png)

    @app.get("/frame-image")
    def frame_image(frame: str, pipeline: str = "") -> Response:
        """The pixels as the pipeline gets them, so outlines sit where it put them."""
        folder = live.folders.of(pipeline)
        if folder is None:
            raise HTTPException(404, "no such frame")
        try:
            path = find_images(folder)[frame]  # only ever a file that was found there
            pixels = read_image(path)
        except (KeyError, ImageError) as error:
            raise HTTPException(404, "no such frame") from error
        return image_response(_png(pixels))
