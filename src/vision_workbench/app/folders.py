"""Which folder of images each pipeline runs on.

With `saved`, a person chooses a folder for each pipeline, and the choices are kept in that file, so
that they outlast a restart. A pipeline without one runs on its own package's `example_frames`
folder, if it ships one, and otherwise on nothing: never on another's images. `shared` is then only
offered as a choice.

Vision Workbench's own examples run on the images they ship, whatever was chosen for them before:
their folders are fixed.

Without `saved` nothing can be chosen, and every pipeline runs on `shared`, or without that on its
own `example_frames`.
"""

import json
import tempfile
import threading
import tomllib
from contextlib import suppress
from importlib.util import find_spec
from pathlib import Path

from vision_workbench.images import ImageError, find_images
from vision_workbench.runtime import discover

EXAMPLES = "example_frames"
"""A folder of this name in a pipeline's package holds images to try it on."""

SHIPPED: tuple[str, ...] = ("flat-boxes", "tictactoe")
"""The packages of the examples that come with Vision Workbench."""


def parse(text: str) -> Path:
    """The folder a person typed or pasted. Raises `ImageError` if it can't be used."""
    text = text.strip().strip('"').strip()  # Explorer's "Copy as path" adds the quotes
    if not text:
        raise ImageError("type the path of a folder of images")
    try:
        folder = Path(text).expanduser()
        if not folder.is_absolute():
            raise ImageError(f"use the folder's full path, not {text!r}")
        if not folder.is_dir():
            raise ImageError(f"no such folder: {folder}")
        find_images(folder)
    except (OSError, RuntimeError, ValueError) as error:
        raise ImageError(f"can't read {text!r}: {error}") from error
    return folder


def example_of(pipeline: str) -> Path | None:
    """The images the pipeline's package ships, found without importing it."""
    entries = discover().get(pipeline)
    if not entries:
        return None
    try:
        spec = find_spec(entries[0].value.partition(":")[0].split(".")[0])
    except (ImportError, ValueError):
        return None
    for place in (spec and spec.submodule_search_locations) or ():
        folder = Path(place) / EXAMPLES
        if folder.is_dir():
            return folder
    return None


def is_example(pipeline: str) -> bool:
    """Whether this is one of Vision Workbench's own examples."""
    entries = discover().get(pipeline)
    dist = entries[0].dist if entries else None
    return dist is not None and dist.name in SHIPPED and example_of(pipeline) is not None


def example_projects() -> list[Path]:
    """The code folders of the installed examples: none for one installed without its source."""
    found: dict[Path, None] = {}
    for name, entries in discover().items():
        images = example_of(name) if is_example(name) else None
        if images is None:
            continue
        project = images.parents[2].resolve()  # above `src/package/example_frames`
        try:
            settings = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
        except (OSError, ValueError):
            continue
        dist = entries[0].dist
        if dist and settings.get("project", {}).get("name") == dist.name:
            found[project] = None
    return list(found)


class Folders:
    def __init__(self, saved: Path | None = None, shared: Path | None = None) -> None:
        self.saved = saved
        self.shared = shared
        self._saving = threading.Lock()

    @property
    def choosing(self) -> bool:
        return self.saved is not None

    def of(self, pipeline: str) -> Path | None:
        """The folder this pipeline runs on, or None if it has none yet."""
        if self.saved is None:
            return self.shared or example_of(pipeline)
        if is_example(pipeline):
            return example_of(pipeline)
        found = self._read().get(pipeline)
        return Path(found) if found else example_of(pipeline)

    def choose(self, pipeline: str, folder: Path | None) -> None:
        """Keep `folder` as this pipeline's, or forget the one it had. The pipeline's own example
        images aren't kept by path, so that they are found again wherever it is next installed.
        """
        assert self.saved is not None
        if folder is not None and folder == example_of(pipeline):
            folder = None
        with self._saving:
            chosen = self._read()
            if folder is None:
                if chosen.pop(pipeline, None) is None:
                    return
            else:
                chosen[pipeline] = str(folder)
            self.saved.parent.mkdir(parents=True, exist_ok=True)
            # Written whole and swapped in, so that a failure leaves the old choices.
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.saved.parent, suffix=".tmp", delete=False
            ) as handle:
                json.dump(chosen, handle, indent=2, sort_keys=True)
            new = Path(handle.name)
            try:
                new.replace(self.saved)
            finally:
                with suppress(FileNotFoundError):
                    new.unlink()

    def rename(self, old: str, new: str, folder: Path | None) -> None:
        """Move the choice made for `old` to `new`: `folder` is where its images are now. With none
        chosen, `new` has none either.
        """
        assert self.saved is not None
        self.choose(new, folder if self._read().get(old) else None)
        self.choose(old, None)

    def _read(self) -> dict[str, str]:
        assert self.saved is not None
        try:
            found = json.loads(self.saved.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(found, dict):
            return {}
        return {name: folder for name, folder in found.items() if isinstance(folder, str)}
