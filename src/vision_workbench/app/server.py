"""Build the app: its pages, its static files and its guard.

Given a folder of frames it runs the installed pipelines over them (`live.py`). Without one it shows
its components with made-up data.
"""

import secrets
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import greentechhub_ui
from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from greentechhub_ui.navigation import NavItem, build_nav_items
from greentechhub_ui.theme import brand_context

from vision_workbench import allowlist
from vision_workbench.app import forms, new_pipeline, sample, syntax
from vision_workbench.app.browse import add_browse_pages
from vision_workbench.app.folders import Folders, parse
from vision_workbench.app.guard import ContentPolicy, LocalOnly
from vision_workbench.app.saved import SavedConfigs
from vision_workbench.app.trail import trail
from vision_workbench.app.workspace import Refused, Workspace, worth_showing
from vision_workbench.colors import label_colors
from vision_workbench.images import ImageError
from vision_workbench.runtime import discover

HERE = Path(__file__).parent

NAV: list[NavItem] = [{"label": "Pipelines", "url": "/pipelines", "icon": "diagram-3"}]


def create_app(
    folder: Path | None = None,
    secret: str = "",
    *,
    frames: Path | None = None,
    label: bool = False,
    chosen: Path | None = None,
    installed: bool = False,
) -> FastAPI:
    """`folder` is a folder of pipeline projects whose source may be edited, by whoever sends
    `secret`. `frames` is a folder of images to run the installed pipelines on. With `chosen` as
    well as `secret`, whoever sends it may give each pipeline its own folder instead: the choices
    are kept in the file `chosen`, and `frames` is only offered as one. With `installed`, the
    installed pipelines are run even with neither, each on the images it ships; without it, the
    pipeline pages then show made-up data. With `chosen` and `secret`, settings may be saved too,
    in a `configs` folder beside that file. With `label`, labels may be saved in a pipeline's
    folder, again by whoever sends `secret`. Without one of these, the app writes nothing.
    """
    workspace = Workspace(folder) if folder and secret else None
    nav = [*NAV]
    if workspace:
        nav.append({"label": "Code", "url": "/code", "icon": "code-slash"})
    live = None
    folders = Folders(chosen if secret else None, frames)
    if frames is not None or folders.choosing or installed:
        from vision_workbench.app.live import Live, add_pages  # needs Pillow

        # Settings are kept beside the folder choices, and only by an app that may write.
        live = Live(folders, SavedConfigs(chosen.parent / "configs") if chosen and secret else None)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if live is not None:
            live.close()  # or the workers would outlive the app

    app = FastAPI(
        title="Vision Workbench",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(LocalOnly)
    app.add_middleware(ContentPolicy)
    for prefix, path in greentechhub_ui.static_dirs().items():
        app.mount(prefix, StaticFiles(directory=path), name=prefix.strip("/"))
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    templates = Jinja2Templates(directory=HERE / "templates")
    greentechhub_ui.install(
        templates.env, service_name="Vision Workbench", nav_items=build_nav_items(nav)
    )
    # This repo stands on its own, so the navbar names it alone.
    templates.env.globals["brand"] = brand_context() | {"name": "Vision Workbench"}

    templates.env.globals["sample"] = live is None
    templates.env.globals["labelling"] = bool(live and label and secret)

    def page(request: Request, name: str, status: int = 200, **context: Any) -> HTMLResponse:
        context["current_path"] = request.url.path
        frame = context.get("current") or request.query_params.get("frame", "")
        crumbs = trail(request.url.path, str(frame))
        context["nav_breadcrumbs"] = lambda _: crumbs  # over greentechhub-ui's, from the nav
        context["csp_nonce"] = request.state.csp_nonce
        return templates.TemplateResponse(request, name, context, status_code=status)

    if secret:

        @app.get("/key")
        def key() -> PlainTextResponse:
            """For the app's own pages: `LocalOnly` and the same-origin rule keep others out."""
            return PlainTextResponse(secret, headers={"Cache-Control": "no-store"})

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/pipelines")

    ran = live.close if live else lambda: None  # so that frames are run again, with new code
    _add_new_pipeline_pages(app, page, workspace, secret, ran, folders)  # before /pipelines/{name}
    if live is None:
        _add_sample_pages(app, page)
    else:
        add_pages(app, page, live, workspace, secret)
        from vision_workbench.app.evaluation import add_evaluation_pages
        from vision_workbench.app.labels import LabelStore

        stores: dict[Path, LabelStore] = {}

        def store_of(folder: Path) -> LabelStore:
            """One for each folder of frames, so that two saves in it take turns."""
            root = folder.resolve(strict=True)
            return stores.setdefault(root, LabelStore(root))

        add_evaluation_pages(app, page, live, store_of)  # reads the labels, and writes nothing
        if folders.choosing:
            _add_folder_pages(app, page, live.pipeline, folders, secret)
            add_browse_pages(app, page, secret)
        if label and secret:
            from vision_workbench.app.label_pages import add_label_pages

            add_label_pages(app, page, live, store_of, secret)
    _add_code_pages(app, page, workspace, secret, ran)
    return app


def _add_sample_pages(app: FastAPI, page: Callable[..., HTMLResponse]) -> None:
    def find(name: str) -> sample.SamplePipeline:
        if name not in sample.PIPELINES:
            raise HTTPException(404, f"no pipeline named {name!r}")
        return sample.PIPELINES[name]

    def tab(request: Request, name: str, which: str, **context: Any) -> HTMLResponse:
        return page(request, f"pages/{which}.html", pipeline=find(name), tab=which, **context)

    @app.get("/pipelines")
    def pipelines(request: Request) -> HTMLResponse:
        return page(request, "pages/pipelines.html", pipelines=sample.PIPELINES.values())

    @app.get("/pipelines/{name}")
    def pipeline_home(name: str) -> RedirectResponse:
        return RedirectResponse(f"/pipelines/{find(name).name}/frames")

    @app.get("/pipelines/{name}/frames")
    def frames(request: Request, name: str, frame: str = "game-001") -> HTMLResponse:
        pipeline = find(name)
        if frame not in pipeline.results:
            frame = "game-001"
        colors = {
            label: "#{:02x}{:02x}{:02x}".format(*color)
            for label, color in label_colors(pipeline.labels).items()
        }
        return tab(
            request,
            name,
            "frames",
            result=pipeline.results[frame],
            colors=colors,
            size=sample.SIZE,
            board=sample.BOARD,
            marks=sample.FRAMES[frame],
        )

    @app.get("/pipelines/{name}/config")
    def config(request: Request, name: str) -> HTMLResponse:
        fields = forms.fields(find(name).config)
        return tab(request, name, "config", fields=fields, errors={}, saved=None)

    @app.post("/pipelines/{name}/config")
    async def apply_config(request: Request, name: str) -> HTMLResponse:
        model = find(name).config
        posted = {key: str(value) for key, value in (await request.form()).items()}
        values, errors = forms.read(model, posted)
        return page(
            request,
            "parts/config_form.html",
            status=422 if errors else 200,
            pipeline=find(name),
            fields=forms.fields(model, values),
            errors=errors,
            saved=None if errors else values,
        )

    @app.get("/pipelines/{name}/stages")
    def stages(request: Request, name: str, stage: str = "") -> HTMLResponse:
        names = [each[0] for each in find(name).stages]
        return tab(
            request,
            name,
            "stages",
            index=names.index(stage) if stage in names else 0,
            size=sample.SIZE,
            board=sample.BOARD,
            marks=sample.FRAMES["game-001"],
        )

    @app.get("/pipelines/{name}/evaluation")
    def evaluation(
        request: Request, name: str, split: str = "test", outcome: str = ""
    ) -> HTMLResponse:
        pipeline = find(name)
        report = pipeline.evaluation
        if report is None:
            return tab(request, name, "evaluation", report=None)
        splits = sorted({each for each, _, _ in report.scores})
        if split not in splits:
            split = splits[0]
        rows = [(label, counts) for each, label, counts in report.scores if each == split]
        return tab(
            request,
            name,
            "evaluation",
            report=report,
            split=split,
            splits=splits,
            outcome=outcome,
            outcomes=sample.OUTCOMES,
            rows=rows,
            totals=[sum(column) for column in zip(*(counts for _, counts in rows), strict=True)],
            mistakes=[row for row in report.mistakes if outcome in ("", row[4])],
        )

    @app.get("/pipelines/{name}/code")
    def code(request: Request, name: str, file: str = "") -> HTMLResponse:
        files = find(name).files
        if file not in files:
            file = next(iter(files))
        return tab(request, name, "code", file=file, source=files[file])

    @app.post("/check")
    def check(
        request: Request,
        source: str = Form(""),
        pipeline: str = Form(""),
        file: str = Form("pipeline.py"),
    ) -> HTMLResponse:
        """Parse what is in the editor against the allowlist. Nothing is saved or run."""
        problem = syntax.check(source)
        found: list[allowlist.Violation] = []
        if problem is None:
            # The pipeline's other files say what this one may import from them.
            files = dict(find(pipeline).files) if pipeline else {}
            files[file] = source
            found = allowlist.check(files, "tictactoe")
        return page(
            request, "parts/check_result.html", problem=problem, violations=found, file=file
        )


def _add_folder_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    pipeline: Callable[[str], Any],
    folders: Folders,
    secret: str,
) -> None:
    """Give a pipeline its folder of images. It takes the key, as saving does, because it says
    which files the app reads and serves.
    """

    @app.post("/pipelines/{name}/folder")
    def choose(
        request: Request, name: str, folder: str = Form(""), x_vw_key: str = Header("")
    ) -> HTMLResponse:
        def answer(status: int, message: str) -> HTMLResponse:
            return page(request, "parts/folder_result.html", status, message=message)

        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            return answer(
                403,
                "Not changed. Reload the page, then try again.",
            )
        running = pipeline(name)  # 404 unless it is installed
        try:
            folders.choose(name, parse(folder))
        except ImageError as error:
            return answer(422, f"Not changed: {error}.")
        except OSError as error:
            return answer(409, f"Not changed. The choice couldn't be saved: {error.strerror}.")
        running.reload()
        response = answer(200, "Folder chosen.")
        response.headers["HX-Redirect"] = f"/pipelines/{name}/frames"
        return response


def _installed(workspace: Workspace, project: str) -> bool:
    """Whether a pipeline of this project is installed beside the app."""
    return any(
        entry.dist is not None and workspace.project_of(entry.dist.name) == project
        for entries in discover().values()
        for entry in entries
    )


def _add_new_pipeline_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    workspace: Workspace | None,
    secret: str,
    installed: Callable[[], None],
    folders: Folders,
) -> None:
    """Make a pipeline project in the workspace, and install one the app made. `installed` is
    called after each install."""
    busy = threading.Lock()
    no_key = "Reload the page, then try again."

    def keyed(sent: str) -> bool:
        return secrets.compare_digest(sent.encode(), secret.encode())

    def result(request: Request, status: int, message: str, **context: Any) -> HTMLResponse:
        context = {"project": None, "command": "", "output": ""} | context
        return page(request, "parts/new_result.html", status, message=message, **context)

    def install(request: Request, project: Path, file: str, done: str) -> HTMLResponse:
        """Install, then open the editor. If that fails, say how to do it by hand."""
        if problem := new_pipeline.install(project):
            return result(
                request,
                200,
                f"{done}, but installing it failed. Run this in a terminal, then reload.",
                project=project.name,
                command=new_pipeline.shown_command(project),
                output=problem,
            )
        installed()
        response = result(request, 200, f"{done} and installed it.", project=project.name)
        response.headers["HX-Redirect"] = f"/code/{project.name}{file}"
        return response

    @app.get("/pipelines/new")
    def new_page(request: Request) -> HTMLResponse:
        return page(
            request,
            "pages/new.html",
            folder=workspace and workspace.root,
            choosing=folders.choosing,
            suggested=folders.shared,
        )

    @app.post("/pipelines/new")
    def create(
        request: Request,
        name: str = Form(""),
        frames: str = Form(""),
        x_vw_key: str = Header(""),
    ) -> HTMLResponse:
        if workspace is None:
            raise HTTPException(404, "the app wasn't started with --pipelines")
        if not keyed(x_vw_key):
            return result(request, 403, f"Not created. {no_key}")
        images = None
        if folders.choosing and frames.strip():
            try:
                images = parse(frames)  # before anything is written
            except ImageError as error:
                return result(request, 422, f"Not created. Image folder: {error}.")
        with busy:
            try:
                if workspace.project_of(name) is not None:
                    raise new_pipeline.BadName(f"A project here already builds {name!r}.")
                project = new_pipeline.create(workspace.root, name)
            except new_pipeline.BadName as error:
                return result(request, 422, f"Not created. {error}")
            except FileExistsError:
                return result(request, 409, f"Not created. {name!r} is already in the folder.")
            except OSError as error:
                return result(request, 409, f"Not created: {error.strerror}.")
            if folders.choosing:
                # With none given, forget what an earlier pipeline of this name had.
                with suppress(OSError):  # the page then asks for a folder, or shows the old one
                    folders.choose(name, images)
            file = f"?file={new_pipeline.main_file(name)}"
            return install(request, project, file, f"Created {name}")

    @app.post("/code/{project}/install")
    def install_project(request: Request, project: str, x_vw_key: str = Header("")) -> HTMLResponse:
        if workspace is None or project not in workspace.projects():
            raise HTTPException(404, f"no project named {project!r}")
        if not keyed(x_vw_key):
            return result(request, 403, f"Not installed. {no_key}")
        path = workspace.root / project
        if not new_pipeline.installable(path):
            return result(
                request,
                409,
                "The app only installs a project it made and whose pyproject.toml is unchanged. "
                "Run this in a terminal instead.",
                command=new_pipeline.shown_command(path),
            )
        with busy:
            return install(request, path, "", f"Found {project}")


def _add_code_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    workspace: Workspace | None,
    secret: str,
    saved: Callable[[], None],
) -> None:
    """The source of the projects in the workspace. `saved` is called after each save."""

    def project_files(project: str) -> dict[str, Path]:
        files = workspace.projects().get(project) if workspace else None
        if files is None:
            raise HTTPException(404, f"no project named {project!r}")
        return files

    @app.get("/code")
    def projects(request: Request) -> HTMLResponse:
        return page(
            request,
            "pages/projects.html",
            folder=workspace and workspace.root,
            projects={
                name: worth_showing(files, files)
                for name, files in (workspace.projects() if workspace else {}).items()
            },
        )

    @app.get("/code/{project}")
    def project_code(request: Request, project: str, file: str = "") -> HTMLResponse:
        files = project_files(project)
        assert workspace
        shown = worth_showing(files, files)
        if file not in files:
            file = shown[0]
        elif file not in shown:  # asked for by its address
            shown = [*shown, file]
        return page(
            request,
            "pages/project.html",
            project=project,
            files=shown,
            file=file,
            path=files[file],
            source=workspace.read(files[file]),
            installed=_installed(workspace, project),
            installable=new_pipeline.installable(workspace.root / project),
            command=new_pipeline.shown_command(workspace.root / project),
        )

    @app.post("/code/{project}/check")
    def check_project(
        request: Request, project: str, source: str = Form(""), file: str = Form("")
    ) -> HTMLResponse:
        """As `/check`, beside the files that are on disk. Nothing is saved or run."""
        path = project_files(project).get(file)
        assert workspace
        if path is None:
            raise HTTPException(404, f"no file named {file!r}")
        problem = syntax.check(source)
        found: list[allowlist.Violation] = []
        if problem is None:
            found = workspace.violations(*(workspace.proposed(project, file, source)[::2]))
        return page(
            request,
            "parts/check_result.html",
            problem=problem,
            violations=found,
            file=path.name,
        )

    @app.post("/code/{project}/save")
    def save(
        request: Request,
        project: str,
        source: str = Form(""),
        file: str = Form(""),
        digest: str = Form(""),
        x_vw_key: str = Header(""),
    ) -> HTMLResponse:
        path = project_files(project).get(file)
        assert workspace
        context: dict[str, Any] = {"saved": None, "violations": [], "file": ""}
        status = 200
        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            status = 403
            context["message"] = "Not saved. Copy your changes, reload the page, then try again."
        elif problem := syntax.check(source):
            status = 422
            context["message"] = f"Not saved. Line {problem.line or 1}: {problem.message}"
            context["line"] = problem.line
        else:
            try:
                context["saved"] = workspace.save(project, file, source, digest)
                context["message"] = f"Saved {path}."
                saved()  # so that the frames are run again, with this code
            except Refused as refused:
                status = 422 if refused.violations else 409
                context["message"] = f"Not saved. {refused}"
                context["violations"] = refused.violations
                context["file"] = path.name if path else ""
            except OSError as error:
                status = 409
                context["message"] = f"Not saved: {error.strerror}."
        return page(request, "parts/save_result.html", status, **context)
