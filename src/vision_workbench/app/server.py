"""Build the app: its pages, its static files and its guard.

It runs each installed pipeline over its folder of images (`live.py`).
"""

import secrets
import threading
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any
from urllib.parse import quote

import greentechhub_ui
from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from greentechhub_ui.navigation import NavItem, build_nav_items
from greentechhub_ui.theme import brand_context

import vision_workbench
from vision_workbench import allowlist
from vision_workbench.app import new_pipeline, rename, syntax
from vision_workbench.app.browse import add_browse_pages
from vision_workbench.app.folder_window import add_folder_window
from vision_workbench.app.folders import Folders, example_projects, is_example, parse
from vision_workbench.app.guard import ContentPolicy, Fresh, LocalOnly
from vision_workbench.app.saved import SavedConfigs
from vision_workbench.app.trail import trail
from vision_workbench.app.updates import Updates, add_update_pages
from vision_workbench.app.workspace import Refused, Workspace, worth_showing
from vision_workbench.images import ImageError
from vision_workbench.runtime import discover

HERE = Path(__file__).parent

NAV: list[NavItem] = [{"label": "Pipelines", "url": "/pipelines", "icon": "diagram-3"}]
SETTINGS: NavItem = {"label": "Settings", "url": "/settings", "icon": "gear"}


def create_app(
    folder: Path | None = None,
    secret: str = "",
    *,
    frames: Path | None = None,
    label: bool = False,
    chosen: Path | None = None,
    roots: Sequence[Path] = (),
    updates: Path | None = None,
) -> FastAPI:
    """`folder` is a folder of pipeline projects whose source may be edited, by whoever sends
    `secret`. With `chosen` and `secret`, projects may also be made or added anywhere, and are kept
    in `projects.json` beside that file.

    `frames` is a folder of images to run the installed pipelines on. With `chosen` as well as
    `secret`, whoever sends it may give each pipeline its own folder instead: the choices are kept
    in the file `chosen`, and `frames` is only offered as one. Without either, each pipeline runs on
    the images it ships.

    With `chosen` and `secret`, settings may be saved too, in a `configs` folder beside that file.
    With `label`, labels may be saved in a pipeline's folder, again by whoever sends `secret`.
    Without one of these, the app writes nothing.

    `roots` keeps the list of folders to those folders. `updates` is where releases are installed,
    in a container: the Settings page then offers to update.
    """
    kept = chosen.parent / "projects.json" if chosen else None
    workspace = None
    if secret and (folder or kept):
        workspace = Workspace(folder, kept, example_projects if kept else list)
    if workspace and kept and roots and not kept.exists():
        _start_shared(workspace, roots[0])
    folders = Folders(chosen if secret else None, frames)
    from vision_workbench.app.live import Live, add_pages  # needs Pillow

    # Settings are kept beside the folder choices, and only by an app that may write.
    live = Live(folders, SavedConfigs(chosen.parent / "configs") if chosen and secret else None)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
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
    app.add_middleware(Fresh)
    for prefix, path in greentechhub_ui.static_dirs().items():
        app.mount(prefix, StaticFiles(directory=path), name=prefix.strip("/"))
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    templates = Jinja2Templates(directory=HERE / "templates")
    # Settings are only for an app that may keep them.
    nav = [*NAV, SETTINGS] if workspace and workspace.saved else NAV
    greentechhub_ui.install(
        templates.env, service_name="Vision Workbench", nav_items=build_nav_items(nav)
    )
    # A new address for each version, so that nothing kept from an earlier one is used.
    version = vision_workbench.__version__
    for name, url in list(templates.env.globals.items()):
        if name.endswith(("_css_url", "_js_url")) and isinstance(url, str):
            templates.env.globals[name] = f"{url}?v={version}"
    templates.env.globals["app_version"] = version
    # This repo stands on its own, so the navbar names it alone.
    templates.env.globals["brand"] = brand_context() | {"name": "Vision Workbench"}

    templates.env.globals["labelling"] = bool(label and secret)

    def page(request: Request, name: str, status: int = 200, **context: Any) -> HTMLResponse:
        context["current_path"] = request.url.path
        frame = context.get("current") or request.query_params.get("frame", "")
        crumbs = trail(request.url.path, str(frame))
        context["nav_breadcrumbs"] = lambda _: crumbs  # over greentechhub-ui's, from the nav
        context["csp_nonce"] = request.state.csp_nonce
        context["update_notices"] = getattr(app.state, "update_notices", False)
        return templates.TemplateResponse(request, name, context, status_code=status)

    if secret:

        @app.get("/key")
        def key() -> PlainTextResponse:
            """For the app's own pages: `LocalOnly` and the same-origin rule keep others out."""
            return PlainTextResponse(secret, headers={"Cache-Control": "no-store"})

    @app.get("/version")
    def running() -> PlainTextResponse:
        """For an open page to see that the app is back, and whether it is still the same one."""
        return PlainTextResponse(version, headers={"Cache-Control": "no-store"})

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/pipelines")

    # Before /pipelines/{name}. `live.close` so that frames are run again, with new code.
    busy = threading.Lock()  # one install at a time
    _add_new_pipeline_pages(app, page, workspace, secret, live.close, folders, busy)
    add_pages(app, page, live, workspace, secret)
    from vision_workbench.app.evaluation import add_evaluation_pages
    from vision_workbench.app.labels import LabelStore

    stores: dict[Path, LabelStore] = {}

    def store_of(folder: Path) -> LabelStore:
        """One for each folder of frames, so that two saves in it take turns."""
        root = folder.resolve(strict=True)
        return stores.setdefault(root, LabelStore(root))

    add_evaluation_pages(app, page, live, store_of, secret)
    if workspace and workspace.saved and folders.choosing:
        _add_rename_page(app, page, workspace, live, folders, store_of, secret, busy)
    if folders.choosing:
        _add_folder_pages(app, page, live.pipeline, folders, secret)
        add_browse_pages(app, page, secret, roots)
        add_folder_window(app, secret)
    if label and secret:
        from vision_workbench.app.label_pages import add_label_pages

        add_label_pages(app, page, live, store_of, secret)
    _add_code_pages(app, page, workspace, secret, live.close)
    templates.env.globals["exporting"] = workspace is not None
    if workspace:
        from vision_workbench.app.exporting import Exports, add_export_pages

        exports = Exports(container=updates is not None)
        add_export_pages(app, page, workspace, secret, exports)
    if workspace and workspace.saved:
        _add_settings_pages(app, page, workspace, secret, live.close, updates is not None)
        if updates:
            add_update_pages(app, page, Updates(updates), secret)
    return app


def _start_shared(workspace: Workspace, shared: Path) -> None:
    """In a container, on its first start: the shared folder gets a folder for pipelines, set as
    the pipelines folder, and one for images. Anything made elsewhere isn't seen outside.
    """
    with suppress(OSError):  # such as nothing shared, or shared read-only
        for name in ("pipelines", "images"):
            (shared / name).mkdir(exist_ok=True)
        workspace.set_folder(shared / "pipelines")


def _add_settings_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    workspace: Workspace,
    secret: str,
    saved: Callable[[], None],
    updating: bool,
) -> None:
    """What is kept for the app as a whole. Saving takes the key: the pipelines folder says which
    files may be edited.
    """

    @app.get("/settings")
    def settings(request: Request) -> HTMLResponse:
        assert workspace.saved
        chosen = workspace.chosen_folder()
        return page(
            request,
            "pages/settings.html",
            folder=str(chosen or ""),
            missing=bool(chosen and not workspace.started and workspace.folder is None),
            started=workspace.started,
            suggested=workspace.suggested(),
            kept_in=workspace.saved.parent,
            updating=updating,
        )

    @app.post("/settings")
    def save_settings(
        request: Request, folder: str = Form(""), x_vw_key: str = Header("")
    ) -> HTMLResponse:
        def answer(status: int, message: str) -> HTMLResponse:
            return page(request, "parts/folder_result.html", status, message=message)

        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            return answer(403, "Not saved. Reload the page, then try again.")
        text = folder.strip().strip('"').strip()
        try:
            directory = Path(text).expanduser() if text else None
            if directory and not (directory.is_absolute() and directory.is_dir()):
                return answer(422, "Not saved. Give the full path of a folder that exists.")
            workspace.set_folder(directory)
        except (OSError, RuntimeError, ValueError) as error:
            return answer(409, f"Not saved: {error}.")
        saved()  # a pipeline's page may now show its code, or no longer
        return answer(200, "Saved.")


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
        if is_example(name):
            return answer(409, "Not changed. An example's folders are fixed.")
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


def _location(workspace: Workspace, text: str) -> Path:
    """Where to make a project: the folder a person gave, or else the suggested one."""
    text = text.strip().strip('"').strip()
    if not text or workspace.saved is None:  # with nowhere to keep it, only in the folder
        return workspace.suggested()
    try:
        parent = Path(text).expanduser()
        if not parent.is_absolute():
            raise new_pipeline.BadName(f"Use the folder's full path, not {text!r}.")
        return parent.resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise new_pipeline.BadName(f"Can't use the folder {text!r}: {error}.") from error


def _add_new_pipeline_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    workspace: Workspace | None,
    secret: str,
    installed: Callable[[], None],
    folders: Folders,
    busy: threading.Lock,
) -> None:
    """Make a pipeline project in the workspace, and install one the app made. `installed` is
    called after each install."""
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
            creating=workspace is not None,
            location=workspace and workspace.suggested(),
            fixed=bool(workspace and workspace.saved is None),
            choosing=folders.choosing,
            suggested=folders.shared,
        )

    @app.post("/pipelines/new")
    def create(
        request: Request,
        name: str = Form(""),
        frames: str = Form(""),
        location: str = Form(""),
        x_vw_key: str = Header(""),
    ) -> HTMLResponse:
        if workspace is None:
            raise HTTPException(404, "creating is off")
        if not keyed(x_vw_key):
            return result(request, 403, f"Not created. {no_key}")

        def refused(status: int, field: str, why: str) -> HTMLResponse:
            """The form again, with `why` beside `field`, or above it all if none is at fault."""
            response = page(
                request,
                "parts/new_form.html",
                status,
                fixed=workspace.saved is None,
                location=workspace.suggested(),
                choosing=folders.choosing,
                suggested=folders.shared,
                values={"name": name, "frames": frames}
                | ({"location": location} if location else {}),
                errors={field: [why]} if field else {},
                message=f"Not created. {why}" if not field else "Not created. Fix what is marked.",
            )
            response.headers["HX-Retarget"] = "#vw-new-form"
            response.headers["HX-Reswap"] = "outerHTML"
            return response

        images = None
        if folders.choosing and frames.strip():
            try:
                images = parse(frames)  # before anything is written
            except ImageError as error:
                return refused(422, "frames", f"Image folder: {error}.")
        with busy:
            try:
                parent = _location(workspace, location)
                if name in workspace.directories() or workspace.project_of(name) is not None:
                    raise new_pipeline.BadName(f"You already have a project named {name!r}.")
                new_pipeline.check_name(name)  # before any folder is made
                parent.mkdir(exist_ok=True)  # its last part only, such as the suggested folder
                project = new_pipeline.create(parent, name)
                workspace.remember(project)
            except new_pipeline.BadName as error:
                return refused(422, "name", str(error))
            except FileExistsError:
                return refused(409, "name", f"{name!r} is already in that folder.")
            except OSError as error:
                return refused(409, "", f"{error.strerror}.")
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
        path = workspace.directories()[project]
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


def _add_rename_page(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    workspace: Workspace,
    live: Any,
    folders: Folders,
    store_of: Callable[[Path], Any],
    secret: str,
    busy: threading.Lock,
) -> None:
    """Rename one of your own pipelines. It takes the key, as saving does: it moves files."""
    from vision_workbench.app.labels import NotSaved

    @app.post("/pipelines/{name}/rename")
    def rename_pipeline(
        request: Request, name: str, new_name: str = Form(""), x_vw_key: str = Header("")
    ) -> HTMLResponse:
        def answer(status: int, message: str) -> HTMLResponse:
            return page(request, "parts/folder_result.html", status, message=message)

        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            return answer(403, "Not renamed. Reload the page, then try again.")
        live.pipeline(name)  # 404 unless it is installed
        if is_example(name):
            return answer(409, "Not renamed. An example's name is fixed.")
        new = new_name.strip()
        with busy:
            entries = discover()[name]
            built_by = entries[0].dist
            listed = workspace.project_of(built_by.name) if built_by else None
            if listed is None:
                return answer(409, "Not renamed. Set the pipeline's code folder first.")
            project = workspace.directories()[listed]
            if problem := rename.blocker(project, name):
                return answer(409, f"Not renamed. {problem}")
            try:
                new_pipeline.check_name(new)
                if new in workspace.directories():
                    raise new_pipeline.BadName(f"You already have a project named {new!r}.")
                images = folders.of(name)
                # One inside the project moves with it, so it is looked at where it is now.
                if images and (found := store_of(images).in_the_way(name, new)):
                    return answer(409, f"Not renamed. {found} is already in the image folder.")
                live.drop(name)  # or its worker could hold the folder
                target, undo = rename.move(project, new)
            except new_pipeline.BadName as error:
                return answer(422, f"Not renamed. {error}")
            except (rename.CannotRename, NotSaved) as error:
                return answer(409, f"Not renamed. {error}")
            except OSError as error:
                return answer(
                    409, f"Not renamed: {error.strerror}. Close whatever has the folder open."
                )
            if problem := new_pipeline.install(target):
                undo()
                return answer(409, f"Not renamed, because installing it failed: {problem}")

            left: list[str] = []
            if problem := new_pipeline.uninstall(name):
                left.append(f"uninstalling {name} ({problem})")
            moved = rename.moved_path(images, project, target, name, new) if images else None
            steps: list[tuple[str, Callable[[], object]]] = [
                ("the list of projects", lambda: workspace.moved(project, target)),
                ("its image folder", lambda: folders.rename(name, new, moved)),
                ("its saved settings", lambda: _move_config(live.saved, name, new)),
            ]
            if moved:
                steps.append(("its labels", lambda: store_of(moved).rename(name, new)))
            for what, step in steps:
                try:
                    step()
                except (OSError, NotSaved) as error:
                    left.append(f"moving {what} ({error})")
            live.close()
        if left:
            return answer(200, f"Renamed to {new}, but these failed: {'; '.join(left)}.")
        response = answer(200, f"Renamed to {new}.")
        response.headers["HX-Redirect"] = f"/pipelines/{new}/frames"
        return response


def _move_config(saved: SavedConfigs | None, old: str, new: str) -> None:
    if saved and (config := saved.read(old)) is not None:
        saved.write(new, config)
        saved.write(old, None)


def _add_code_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    workspace: Workspace | None,
    secret: str,
    saved: Callable[[], None],
) -> None:
    """The source of the projects in the workspace, and the list of them. `saved` is called after
    each save. Adding and removing take the key, as saving does: they say which files may be saved.
    """

    def project_files(project: str) -> dict[str, Path]:
        files = workspace.projects().get(project) if workspace else None
        if files is None:
            raise HTTPException(404, f"no project named {project!r}")
        return files

    def keyed(sent: str) -> bool:
        return secrets.compare_digest(sent.encode(), secret.encode())

    def listed(request: Request, status: int, message: str, to: str = "") -> HTMLResponse:
        response = page(request, "parts/folder_result.html", status, message=message)
        if to:
            response.headers["HX-Redirect"] = to
        return response

    def take(request: Request, folder: str, sent: str, builds: str = "") -> HTMLResponse | str:
        """Keep the code folder a person gave, as the one that builds `builds` if given. The name
        it is listed under, or why not.
        """
        if workspace is None or workspace.saved is None:
            raise HTTPException(404, "code folders can't be set")
        if not keyed(sent):
            return listed(request, 403, "Not changed. Reload the page, then try again.")
        text = folder.strip().strip('"').strip()
        try:
            directory = Path(text).expanduser()
            if not text or not directory.is_absolute() or not directory.is_dir():
                return listed(request, 422, "Not changed. Give the code folder's full path.")
            name = workspace.use(directory, builds) if builds else workspace.add(directory)
        except Refused as refused:
            return listed(request, 422, f"Not changed. {refused}")
        except (OSError, RuntimeError, ValueError) as error:
            return listed(request, 409, f"Not changed: {error}.")
        saved()  # a pipeline's page may now show its code
        return name

    @app.get("/code")
    def projects() -> RedirectResponse:
        return RedirectResponse("/pipelines")  # the one list of them

    @app.post("/projects/add")
    def add_project(
        request: Request, folder: str = Form(""), x_vw_key: str = Header("")
    ) -> HTMLResponse:
        name = take(request, folder, x_vw_key)
        if not isinstance(name, str):
            return name
        return listed(request, 200, f"Added {name}.", to=f"/code/{quote(name)}")

    @app.post("/pipelines/{name}/code-folder")
    def set_code_folder(
        request: Request, name: str, folder: str = Form(""), x_vw_key: str = Header("")
    ) -> HTMLResponse:
        entries = discover().get(name)
        if not entries or entries[0].dist is None:
            raise HTTPException(404, f"no pipeline named {name!r}")
        if is_example(name):
            return listed(request, 409, "Not changed. An example's folders are fixed.")
        taken = take(request, folder, x_vw_key, entries[0].dist.name)
        if not isinstance(taken, str):
            return taken
        return listed(request, 200, "Code folder set.", to=f"/pipelines/{quote(name)}/frames")

    @app.post("/projects/{project}/forget")
    def forget_project(request: Request, project: str, x_vw_key: str = Header("")) -> HTMLResponse:
        if workspace is None:
            raise HTTPException(404, "projects can't be removed")
        if not keyed(x_vw_key):
            return listed(request, 403, "Not removed. Reload the page, then try again.")
        try:
            if not workspace.forget(project):
                raise HTTPException(404, f"no project named {project!r} to remove")
        except OSError as error:
            return listed(request, 409, f"Not removed: {error.strerror}.")
        return listed(request, 200, f"Removed {project} from the list.", to="/pipelines")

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
            read_only=workspace.read_only(project),
            installed=_installed(workspace, project),
            installable=new_pipeline.installable(workspace.directories()[project]),
            command=new_pipeline.shown_command(workspace.directories()[project]),
        )

    @app.post("/code/{project}/check")
    def check_project(
        request: Request, project: str, source: str = Form(""), file: str = Form("")
    ) -> HTMLResponse:
        """Check what is in the editor beside the files on disk. Nothing is saved or run."""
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
