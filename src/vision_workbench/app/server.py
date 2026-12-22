"""Build the app: its pages, its static files and its guard.

Given a folder of frames it runs the installed pipelines over them (`live.py`). Without one it shows
its components with made-up data.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import greentechhub_ui
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from greentechhub_ui.navigation import NavItem, build_nav_items
from greentechhub_ui.theme import brand_context

from vision_workbench import allowlist
from vision_workbench.app import forms, sample, sample_code, syntax
from vision_workbench.app.guard import LocalOnly
from vision_workbench.colors import label_colors

HERE = Path(__file__).parent

NAV: list[NavItem] = [{"label": "Pipelines", "url": "/pipelines", "icon": "diagram-3"}]


def create_app(frames: Path | None = None) -> FastAPI:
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
    for prefix, path in greentechhub_ui.static_dirs().items():
        app.mount(prefix, StaticFiles(directory=path), name=prefix.strip("/"))
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    templates = Jinja2Templates(directory=HERE / "templates")
    greentechhub_ui.install(
        templates.env, service_name="Vision Workbench", nav_items=build_nav_items(NAV)
    )
    # This repo stands on its own, so the navbar names it alone.
    templates.env.globals["brand"] = brand_context() | {"name": "Vision Workbench"}

    templates.env.globals["sample"] = live is None

    def page(request: Request, name: str, status: int = 200, **context: Any) -> HTMLResponse:
        context["current_path"] = request.url.path
        return templates.TemplateResponse(request, name, context, status_code=status)

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/pipelines")

    if live is None:
        _add_sample_pages(app, page)
    else:
        add_pages(app, page, live)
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
