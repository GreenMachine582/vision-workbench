"""Build the app: its pages, its static files and its guard."""

from pathlib import Path
from typing import Any

import greentechhub_ui
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from greentechhub_ui.navigation import NavItem, build_nav_items
from greentechhub_ui.theme import brand_context

from vision_workbench.app import forms, sample
from vision_workbench.app.guard import LocalOnly
from vision_workbench.colors import label_colors

HERE = Path(__file__).parent

NAV: list[NavItem] = [
    {"label": "Frames", "url": "/frames", "icon": "images"},
    {"label": "Config", "url": "/config", "icon": "sliders"},
    {"label": "Stages", "url": "/stages", "icon": "layers"},
    {"label": "Evaluation", "url": "/evaluation", "icon": "clipboard-check"},
]


def create_app() -> FastAPI:
    app = FastAPI(title="Vision Workbench", docs_url=None, redoc_url=None, openapi_url=None)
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

    def page(request: Request, name: str, status: int = 200, **context: Any) -> HTMLResponse:
        context["current_path"] = request.url.path
        return templates.TemplateResponse(request, name, context, status_code=status)

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/frames")

    @app.get("/frames")
    def frames(request: Request, frame: str = "game-001") -> HTMLResponse:
        if frame not in sample.RESULTS:
            frame = "game-001"
        colors = {
            label: "#{:02x}{:02x}{:02x}".format(*color)
            for label, color in label_colors(sample.LABELS).items()
        }
        return page(
            request,
            "pages/frames.html",
            results=sample.RESULTS,
            result=sample.RESULTS[frame],
            colors=colors,
            size=sample.SIZE,
            board=sample.BOARD,
            marks=sample.MARKS,
        )

    @app.get("/config")
    def config(request: Request) -> HTMLResponse:
        fields = forms.fields(sample.SampleConfig)
        return page(request, "pages/config.html", fields=fields, errors={}, saved=None)

    @app.post("/config")
    async def apply_config(request: Request) -> HTMLResponse:
        posted = {name: str(value) for name, value in (await request.form()).items()}
        values, errors = forms.read(sample.SampleConfig, posted)
        return page(
            request,
            "parts/config_form.html",
            status=422 if errors else 200,
            fields=forms.fields(sample.SampleConfig, values),
            errors=errors,
            saved=None if errors else values,
        )

    @app.get("/stages")
    def stages(request: Request, stage: str = "gray") -> HTMLResponse:
        names = [each[0] for each in sample.STAGES]
        return page(
            request,
            "pages/stages.html",
            stages=sample.STAGES,
            index=names.index(stage) if stage in names else 0,
            size=sample.SIZE,
            board=sample.BOARD,
            marks=sample.MARKS,
        )

    @app.get("/evaluation")
    def evaluation(request: Request, split: str = "test", outcome: str = "") -> HTMLResponse:
        splits = sorted({name for name, _, _ in sample.SCORES})
        if split not in splits:
            split = splits[0]
        rows = [(label, counts) for name, label, counts in sample.SCORES if name == split]
        return page(
            request,
            "pages/evaluation.html",
            split=split,
            splits=splits,
            outcome=outcome,
            outcomes=sample.OUTCOMES,
            rows=rows,
            totals=[sum(column) for column in zip(*(counts for _, counts in rows), strict=True)],
            mistakes=[row for row in sample.MISTAKES if outcome in ("", row[4])],
            frames=sample.RESULTS,
            refused=sample.FRAMES_REFUSED,
            unreviewed=sample.FRAMES_UNREVIEWED,
        )

    return app
