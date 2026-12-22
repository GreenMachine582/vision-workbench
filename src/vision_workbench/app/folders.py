"""Which folder of images each pipeline runs on.

With `saved`, a person chooses a folder for each pipeline, and the choices are kept in that file, so
that they outlast a restart. A pipeline without one runs on its own package's `example_frames`
folder, if it ships one, and otherwise on nothing: never on another's images. `shared` is then only
offered as a choice.

Without `saved` nothing can be chosen, and every pipeline runs on `shared`, or without that on its
own `example_frames`.
"""

import json
import tempfile
import threading
from contextlib import suppress
from importlib.util import find_spec
from pathlib import Path

from vision_workbench.images import ImageError, find_images
from vision_workbench.runtime import discover

EXAMPLES = "example_frames"
"""A folder of this name in a pipeline's package holds images to try it on."""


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
        found = self._read().get(pipeline)
        return Path(found) if found else example_of(pipeline)

    def choose(self, pipeline: str, folder: Path | None) -> None:
        """Keep `folder` as this pipeline's, or forget the one it had."""
        assert self.saved is not None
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

    def _read(self) -> dict[str, str]:
        assert self.saved is not None
        try:
            found = json.loads(self.saved.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(found, dict):
            return {}
        return {name: folder for name, folder in found.items() if isinstance(folder, str)}
