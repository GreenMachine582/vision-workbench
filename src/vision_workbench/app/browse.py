"""The folders on this computer, for choosing one without typing its path. It names folders and
never files.
"""

import os
import secrets
import stat
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse

LIMIT = 500


def listing(path: str, roots: Sequence[Path] = ()) -> dict[str, Any]:
    """The folders in `path`, or the drives when it is empty, as greentechhub-ui's folder browser
    takes them. A folder that can't be read says why and offers the drives.

    With `roots`, those folders take the place of the drives, and nothing outside them is listed.
    """
    top = [{"name": str(root), "path": str(root), "hidden": False} for root in roots] or _roots()
    text = path.strip().strip('"').strip()
    if not text:
        return _found("", top)
    try:
        folder = Path(text).expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            return _found("", top, error=f"No such folder: {text}")
        if roots and not any(folder.resolve().is_relative_to(root.resolve()) for root in roots):
            return _found("", top, error=f"Only shared folders are listed, not {text}")
        inside = _inside(folder)
    except (OSError, RuntimeError, ValueError):
        return _found("", top, error=f"This folder can't be opened: {text}")
    return _found(str(folder), inside, roots=roots)


def _roots() -> list[dict[str, Any]]:
    drives = ["/"]
    if sys.platform == "win32":  # a statement, so that mypy on Linux passes over it
        drives = os.listdrives()
    return [{"name": drive, "path": drive, "hidden": False} for drive in drives]


def _inside(folder: Path) -> list[dict[str, Any]]:
    found = []
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                # Windows hides by an attribute, others by a leading dot.
                attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
            except OSError:
                continue
            hidden = entry.name.startswith(".") or bool(attributes & stat.FILE_ATTRIBUTE_HIDDEN)
            found.append({"name": entry.name, "path": entry.path, "hidden": hidden})
    return sorted(found, key=lambda each: str(each["name"]).lower())


def _found(
    path: str, entries: list[dict[str, Any]], error: str = "", roots: Sequence[Path] = ()
) -> dict[str, Any]:
    here = Path(path) if path else None
    crumbs = [*reversed(here.parents), here] if here else []
    parent = str(here.parent) if here and here.parent != here else ""
    if here and roots:  # nothing above a root
        crumbs = [each for each in crumbs if any(each.is_relative_to(root) for root in roots)]
        parent = "" if here in roots else parent
    return {
        "path": path,
        "parent": parent,
        "at_roots": not path,
        "breadcrumbs": [{"label": each.name or str(each), "path": str(each)} for each in crumbs],
        "entries": entries,
        "error": bool(error),
        "error_message": error,
    }


def add_browse_pages(
    app: FastAPI, page: Callable[..., HTMLResponse], secret: str, roots: Sequence[Path] = ()
) -> None:
    """It takes the key, as choosing a folder does, because it says what is on the disk."""

    @app.get("/folders")
    def folders(
        request: Request,
        path: str = "",
        hidden: str = "",
        target: str = "",
        x_vw_key: str = Header(""),
    ) -> HTMLResponse:
        if not secrets.compare_digest(x_vw_key.encode(), secret.encode()):
            raise HTTPException(403, "Reload the page, then try again.")
        found = listing(path, roots)
        shown = [each for each in found["entries"] if hidden or not each["hidden"]]
        found["hidden_count"] = sum(each["hidden"] for each in found["entries"])
        found["truncated"] = len(shown) > LIMIT
        found["entries"] = shown[:LIMIT]
        return page(
            request, "parts/folder_browser.html", listing=found, target=target, hidden=bool(hidden)
        )
