"""Build the app: its pages, its static files and its guard.

Given a folder of frames it runs the installed pipelines over them (`live.py`). Without one it shows
its components with made-up data.
"""

import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import greentechhub_ui
from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from greentechhub_ui.navigation import NavItem, build_nav_items
from greentechhub_ui.theme import brand_context

from vision_workbench import allowlist
from vision_workbench.app import forms, sample, sample_code, syntax
from vision_workbench.app.guard import ContentPolicy, LocalOnly
from vision_workbench.app.workspace import Refused, Workspace
from vision_workbench.colors import label_colors

HERE = Path(__file__).parent

NAV: list[NavItem] = [{"label": "Pipelines", "url": "/pipelines", "icon": "diagram-3"}]


def create_app(
    folder: Path | None = None,
    secret: str = "",
    *,
    frames: Path | None = None,
    label: bool = False,
) -> FastAPI:
    """`folder` is a folder of pipeline projects whose source may be edited, by whoever sends
    `secret`. `frames` is a folder of images to run the installed pipelines on; without it the
    pipeline pages show made-up data. With `label` as well, labels may be saved in that folder,
    again by whoever sends `secret`. Without one of these two, the app writes nothing.
    """
    workspace = Workspace(folder) if folder and secret else None
    nav = [*NAV]
    if workspace:
        nav.append({"label": "Code", "url": "/code", "icon": "code-slash"})
    live = None
    if frames is not None:
        from vision_workbench.app.live import Live, add_pages  # needs Pillow

        live = Live(frames)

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
        context["csp_nonce"] = request.state.csp_nonce
        return templates.TemplateResponse(request, name, context, status_code=status)

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/pipelines")

    if live is None:
        _add_sample_pages(app, page)
    else:
        add_pages(app, page, live)
        if label and secret:
            from vision_workbench.app.label_pages import add_label_pages
            from vision_workbench.app.labels import LabelStore

            add_label_pages(app, page, live, LabelStore(live.folder), secret)
    _add_code_pages(app, page, workspace, secret, live.close if live else lambda: None)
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

    @app.get("/pipelines/new")
    def new_pipeline(request: Request) -> HTMLResponse:
        return page(request, "pages/new.html", source=sample_code.NEW_PIPELINE)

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
            projects=workspace.projects() if workspace else {},
        )

    @app.get("/code/{project}")
    def project_code(request: Request, project: str, file: str = "") -> HTMLResponse:
        files = project_files(project)
        assert workspace
        if file not in files:
            file = next(iter(files))
        return page(
            request,
            "pages/project.html",
            project=project,
            files=list(files),
            file=file,
            path=files[file],
            source=workspace.read(files[file]),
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
            context["message"] = (
                "Not saved. Open the address the app printed when it started, then try again."
            )
        elif problem := syntax.check(source):
            status = 422
            context["message"] = f"Not saved. Line {problem.line or 1}: {problem.message}"
            context["line"] = problem.line
        else:
            try:
                context["saved"] = workspace.save(project, file, source, digest)
                context["message"] = f"Saved {path}. The app hasn't run it."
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
