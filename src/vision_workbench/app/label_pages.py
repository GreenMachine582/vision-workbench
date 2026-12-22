"""Label a frame by correcting what a pipeline saw on it.

The page starts from the saved labels, or else from the pipeline's observations. Saving needs the
key made at this start, and the labels stay unreviewed until the person says they have looked over
the whole frame for anything missed.
"""

import json
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from vision_workbench.app.labels import LabelStore, NotSaved
from vision_workbench.app.live import Live
from vision_workbench.colors import label_colors
from vision_workbench.dataset import file_hash
from vision_workbench.images import ImageError, find_images
from vision_workbench.scoring import Truth


def add_label_pages(
    app: FastAPI,
    page: Callable[..., HTMLResponse],
    live: Live,
    secret: str,
) -> None:
    stores: dict[Path, LabelStore] = {}

    def store_of(folder: Path) -> LabelStore:
        """One for each folder, so that two saves in it take turns."""
        root = folder.resolve(strict=True)
        return stores.setdefault(root, LabelStore(root))

    @app.get("/pipelines/{name}/label")
    def label(request: Request, name: str, frame: str = "", start: str = "") -> HTMLResponse:
        pipeline = live.pipeline(name)
        folder = live.folders.of(name)
        run = pipeline.results(folder)
        context: dict[str, Any] = {"pipeline": name, "run": run, "folder": folder}
        if folder and run.frames:
            assert run.info is not None
            if frame not in run.frames:
                frame = next(iter(run.frames))
            shown = run.frames[frame]
            context.update(current=frame, shown=shown, problem="", items=[], states={})
            try:
                store = store_of(folder)
                context["states"] = store.reviewed(name)
                stored = store.load(name, frame)
                if shown.size:
                    context["image_hash"] = file_hash(find_images(folder)[frame])
            except (NotSaved, ImageError, KeyError, OSError) as error:
                context["problem"] = str(error)
            else:
                context["digest"] = stored.digest
                context["from_file"] = stored.labels is not None and start != "pipeline"
                seen: Any = shown.result.observations if shown.result else ()
                if stored.labels is not None and start != "pipeline":
                    seen = stored.labels.observations
                context["items"] = [
                    {"key": each.key or "", "label": each.label or "", "polygon": each.polygon}
                    for each in seen
                ]
            # A label in the file that the pipeline doesn't have must not be lost by saving.
            extra = {item["label"] for item in context["items"]} - set(run.info.labels) - {""}
            context["labels"] = [*sorted(run.info.labels), *sorted(extra)]
            context["colors"] = {
                each: "#{:02x}{:02x}{:02x}".format(*color)
                for each, color in label_colors(context["labels"]).items()
            }
        return page(request, "pages/label.html", **context)

    @app.post("/pipelines/{name}/label")
    async def save(request: Request, name: str, x_vw_key: str = Header("")) -> HTMLResponse:
        def answer(status: int, message: str, **context: Any) -> HTMLResponse:
            context.setdefault("saved", None)
            return page(request, "parts/label_result.html", status, message=message, **context)

        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            return answer(
                403, "Not saved. Open the address the app printed when it started, then try again."
            )
        live.pipeline(name)  # 404 unless it is installed
        form = await request.form()
        frame = str(form.get("frame", ""))
        reviewed = form.get("review") == "reviewed"
        folder = live.folders.of(name)
        try:
            if folder is None:
                raise KeyError(frame)
            image = find_images(folder)[frame]  # only ever a file that was found there
            store = store_of(folder)
        except (KeyError, ImageError, OSError):
            return answer(404, "Not saved. That frame isn't in the folder.")
        if reviewed and form.get("looked") != "yes":
            return answer(
                422,
                "Not saved. Look over the whole frame for anything missed, then tick the box "
                "that says you did.",
            )
        keys, chosen, polygons = (form.getlist(part) for part in ("key", "label", "polygon"))
        if not len(keys) == len(chosen) == len(polygons):
            return answer(422, "Not saved. The list of items arrived incomplete.")
        truths = []
        for number, (key, each, polygon) in enumerate(
            zip(keys, chosen, polygons, strict=True), start=1
        ):
            if not each:
                return answer(
                    422, f"Not saved. Item {number} has no label: choose one or remove it."
                )
            try:
                truths.append(
                    Truth(
                        key=str(key).strip() or None,
                        label=str(each),
                        polygon=json.loads(str(polygon)),
                    )
                )
            except (ValueError, ValidationError):
                return answer(422, f"Not saved. Item {number} has an outline that isn't valid.")
        try:
            saved = store.save(
                name,
                frame,
                image,
                seen=str(form.get("image", "")),
                opened=str(form.get("digest", "")),
                truths=truths,
                reviewed=reviewed,
            )
        except NotSaved as error:
            return answer(409, f"Not saved. {error}")
        kind = "reviewed" if reviewed else "a draft, which vision evaluate doesn't count"
        return answer(200, f"Saved as {kind}.", saved=saved, reviewed=reviewed)
