"""Where a page sits under the pipeline list, for its breadcrumbs and Back button."""

from urllib.parse import quote

SECTIONS = {
    "config": "Config",
    "stages": "Stages",
    "evaluation": "Evaluation",
    "code": "Code",
    "label": "Label",
}


def trail(path: str, frame: str = "") -> list[dict[str, str]]:
    """The crumbs down to `path`, the last being the page itself. A pipeline's sections lead back
    to its frames, at `frame` if one was picked."""
    match path.strip("/").split("/"):
        case ["pipelines", "new"]:
            below = [("New pipeline", "")]
        case ["pipelines", name, "frames"]:
            below = [(name, "")]
        case ["pipelines", name, "evaluation", "compare"]:
            own = f"/pipelines/{quote(name, safe='')}"
            below = [(name, f"{own}/frames"), ("Evaluation", f"{own}/evaluation"), ("Compare", "")]
        case ["pipelines", name, section] if section in SECTIONS:
            at = f"?frame={quote(frame, safe='')}" if frame else ""
            frames = f"/pipelines/{quote(name, safe='')}/frames{at}"
            below = [(name, frames), (SECTIONS[section], "")]
        case ["code"]:
            below = [("Code", "")]
        case ["code", project]:
            below = [("Code", "/code"), (project, "")]
        case _:
            return []
    crumbs = [("Pipelines", "/pipelines"), *below]
    return [{"label": label, "url": url} for label, url in crumbs]
