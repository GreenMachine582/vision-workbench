"""The settings saved for each pipeline, so that they outlast a restart.

Each pipeline has its own JSON file, which `vision run --config` and `vision evaluate --config`
take as it is. Defaults aren't written: saving them removes the file, so a pipeline that changes a
default later isn't held to the old one.
"""

import json
import re
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

# A pipeline's name becomes a file name, so one with a path in it is never used.
_PLAIN = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


class SavedConfigs:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def path(self, pipeline: str) -> Path | None:
        return self.folder / f"{pipeline}.json" if _PLAIN.fullmatch(pipeline) else None

    def read(self, pipeline: str) -> dict[str, Any] | None:
        """The saved settings, or None if there are none that can be read."""
        path = self.path(pipeline)
        if path is None:
            return None
        try:
            found = json.loads(path.read_text("utf-8-sig"))
        except (OSError, ValueError):
            return None
        return found if isinstance(found, dict) else None

    def write(self, pipeline: str, config: Mapping[str, Any] | None) -> None:
        """Keep `config` as this pipeline's, or with None forget what was kept."""
        path = self.path(pipeline)
        if path is None:
            raise OSError(0, f"{pipeline!r} can't be used as a file name")
        if config is None:
            path.unlink(missing_ok=True)
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        # Written whole and swapped in, so that a failure leaves the old settings.
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.folder, suffix=".tmp", delete=False
        ) as handle:
            json.dump(dict(config), handle, indent=2)
        new = Path(handle.name)
        try:
            new.replace(path)
        finally:
            with suppress(FileNotFoundError):
                new.unlink()
