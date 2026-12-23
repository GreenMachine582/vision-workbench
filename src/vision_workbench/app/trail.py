"""Where a page sits under the pipeline list, for its breadcrumbs and Back button."""

from urllib.parse import quote

SECTIONS = {
    "evaluation": "Evaluation",
    "label": "Label",
}


ICONS = {"Pipelines": "diagram-3", "Settings": "gear", "Add pipeline": "plus-lg"}


def _crumb(label: str, url: str) -> dict[str, str]:
    return {"label": label, "url": url, "icon": ICONS.get(label, "")}


def trail(path: str, frame: str = "") -> list[dict[str, str]]:
    """The crumbs down to `path`, the last being the page itself. A pipeline's sections lead back
    to its frames, at `frame` if one was picked."""
    match path.strip("/").split("/"):
        case ["settings"]:
            return [_crumb("Pipelines", "/pipelines"), _crumb("Settings", "")]
        case ["pipelines"]:
            return [_crumb("Pipelines", "")]
        case ["pipelines", "new"]:
            below = [("Add pipeline", "")]
        case ["pipelines", name, "frames"]:
            below = [(name, "")]
        case ["pipelines", name, "evaluation", "compare"]:
            own = f"/pipelines/{quote(name, safe='')}"
            below = [(name, f"{own}/frames"), ("Evaluation", f"{own}/evaluation"), ("Compare", "")]
        case ["pipelines", name, section] if section in SECTIONS:
            at = f"?frame={quote(frame, safe='')}" if frame else ""
            frames = f"/pipelines/{quote(name, safe='')}/frames{at}"
            below = [(name, frames), (SECTIONS[section], "")]
        case ["code", project]:
            below = [(f"{project} code", "")]
        case _:
            return []
    crumbs = [("Pipelines", "/pipelines"), *below]
    return [_crumb(label, url) for label, url in crumbs]
