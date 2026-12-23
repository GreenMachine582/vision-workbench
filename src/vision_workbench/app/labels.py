"""The labels a person saves for a folder of frames, as a dataset that `vision evaluate` reads.

Each pipeline has its own, because labels say what one kind of pipeline should see on a frame. In
the folder of frames, `<pipeline>.index.json` is the index, `labels/<pipeline>/` holds the label
files and `<pipeline>.kept.json` an evaluation kept to compare with. Nothing else in the folder is
written, and nothing outside it.
"""

import re
import tempfile
import threading
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from pydantic import ValidationError

from vision_workbench.app.workspace import digest
from vision_workbench.dataset import Entry, Index, file_hash
from vision_workbench.scoring import Labels, Truth

# The split of a session that the index doesn't have yet.
NEW_SPLIT = "test"


class NotSaved(Exception):
    """Why labels weren't read or saved."""


@dataclass(frozen=True)
class Stored:
    """What the folder holds for one frame."""

    labels: Labels | None = None
    reviewed: bool = False
    digest: str = ""
    """Of the label file, to tell later whether it has changed. Empty without one."""


class LabelStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve(strict=True)
        self._saving = threading.Lock()

    def reviewed(self, pipeline: str) -> dict[str, bool]:
        """Each frame that has labels, and whether they are reviewed."""
        index = self._index(self._index_file(pipeline))
        return {e.path: e.review == "reviewed" for e in index.entries if e.labels is not None}

    def entries(self, pipeline: str) -> tuple[Entry, ...]:
        """Every frame the pipeline's index lists."""
        return self._index(self._index_file(pipeline)).entries

    def read_kept(self, pipeline: str) -> bytes | None:
        """The pipeline's kept evaluation, as it was written."""
        try:
            return self._file(pipeline, "kept.json").read_bytes()
        except FileNotFoundError:
            return None

    def write_kept(self, pipeline: str, data: bytes) -> None:
        with self._saving:
            _replace(self._file(pipeline, "kept.json"), data)

    def in_the_way(self, old: str, new: str) -> str:
        """The first of `new`'s files that moving `old`'s labels would have to overwrite, or ""."""
        for mine, theirs in zip(self._own(old), self._own(new), strict=True):
            if mine.exists() and theirs.exists():
                return theirs.relative_to(self.root).as_posix()
        return ""

    def rename(self, old: str, new: str) -> None:
        """Move a pipeline's index, labels and kept evaluation to its new name."""
        with self._saving:
            if found := self.in_the_way(old, new):
                raise NotSaved(f"{found} is already in the folder.")
            index_file, labels, kept = self._own(old)
            new_index, new_labels, new_kept = self._own(new)
            index = self._index(index_file)
            if labels.is_dir():
                labels.rename(new_labels)
            if index_file.exists():
                prefix = f"labels/{old}/"
                entries = tuple(
                    each.model_copy(
                        update={"labels": f"labels/{new}/{each.labels.removeprefix(prefix)}"}
                    )
                    if each.labels and each.labels.startswith(prefix)
                    else each
                    for each in index.entries
                )
                _write(new_index, Index(version=1, entries=entries))
                index_file.unlink()
            if kept.exists():
                kept.rename(new_kept)

    def _own(self, pipeline: str) -> tuple[Path, Path, Path]:
        """The index, the label files' folder and the kept evaluation."""
        return (
            self._index_file(pipeline),
            self._inside(f"labels/{pipeline}"),
            self._file(pipeline, "kept.json"),
        )

    def load(self, pipeline: str, frame: str) -> Stored:
        entry = _entry(self._index(self._index_file(pipeline)), frame)
        if entry is None or entry.labels is None:
            return Stored()
        path = self._inside(entry.labels)
        try:
            data = path.read_bytes()
            labels = Labels.model_validate_json(data.decode("utf-8-sig"))
        except FileNotFoundError:
            return Stored()
        except (OSError, UnicodeDecodeError, ValidationError) as error:
            raise NotSaved(f"The label file {entry.labels} can't be read: {error}") from error
        return Stored(labels, entry.review == "reviewed", digest(data))

    def save(
        self,
        pipeline: str,
        frame: str,
        image: Path,
        *,
        seen: str,
        opened: str,
        truths: Sequence[Truth],
        reviewed: bool,
    ) -> str:
        """Write a frame's labels and list it in the index, and return the label file's digest.

        `seen` is the hash the image had when it was shown, and `opened` the label file's digest
        then. Raises `NotSaved` and writes nothing if either has changed.
        """
        with self._saving:
            index_file = self._index_file(pipeline)
            index = self._index(index_file)
            old = _entry(index, frame)
            name = (old and old.labels) or f"labels/{pipeline}/{frame}.json"
            if not name.endswith(".json"):
                raise NotSaved(f"The index names {name} as a label file, which isn't a .json file.")
            path = self._inside(name)
            session = old.session if old else self._session(frame)
            try:
                if file_hash(image) != seen:
                    raise NotSaved("The image changed since you opened it. Reload the page.")
                current = digest(path.read_bytes()) if path.exists() else ""
                if current != opened:
                    raise NotSaved(
                        "The labels changed on disk since you opened them, so they weren't "
                        "overwritten. Reload the page."
                    )
                labels = Labels(observations=tuple(truths))
                new = Entry(
                    path=frame,
                    sha256=seen,
                    session=session,
                    split=old.split if old else _split(index, session),
                    labels=name,
                    review="reviewed" if reviewed else "unreviewed",
                )
                entries = [new if each is old else each for each in index.entries]
                if old is None:
                    entries.append(new)
                # Checked before anything is written.
                updated = Index(version=1, entries=tuple(entries))
                if old is not None and old.review == "reviewed":
                    # The index must stop saying "reviewed" before the labels change under it.
                    unsure = old.model_copy(update={"review": "unreviewed"})
                    before = tuple(unsure if each is old else each for each in index.entries)
                    _write(index_file, Index(version=1, entries=before))
                data = (labels.model_dump_json(indent=2, exclude_defaults=True) + "\n").encode()
                path.parent.mkdir(parents=True, exist_ok=True)
                _replace(path, data)
                # Last, so the index never names a label file that isn't there.
                _write(index_file, updated)
            except ValidationError as error:
                raise NotSaved(f"{error.errors()[0]['msg']}.") from error
            except OSError as error:
                raise NotSaved(f"Couldn't write: {error.strerror}.") from error
            return digest(data)

    def _index_file(self, pipeline: str) -> Path:
        return self._file(pipeline, "index.json")

    def _file(self, pipeline: str, ending: str) -> Path:
        """A file of the pipeline's own at the top of the folder."""
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", pipeline):
            raise NotSaved(f"The pipeline name {pipeline!r} can't be used in a file name.")
        return self._inside(f"{pipeline}.{ending}")

    def _inside(self, name: str) -> Path:
        """The file `name` in the folder, once every link in it is followed."""
        path = (self.root / name).resolve()
        if not path.is_relative_to(self.root):
            raise NotSaved(f"{name} leads outside the folder of frames.")
        return path

    def _index(self, path: Path) -> Index:
        # Not `load_dataset`: another frame that has changed mustn't stop this one being labelled.
        try:
            return Index.model_validate_json(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return Index(version=1, entries=())
        except (OSError, UnicodeDecodeError, ValidationError) as error:
            raise NotSaved(f"{path.name} isn't a valid index: {error}") from error

    def _session(self, frame: str) -> str:
        """The frame's subfolder, or else the folder itself: frames captured together."""
        parent = PurePosixPath(frame).parent.as_posix()
        return parent if parent != "." else self.root.name or "frames"


def _entry(index: Index, frame: str) -> Entry | None:
    return next((entry for entry in index.entries if entry.path == frame), None)


def _split(index: Index, session: str) -> str:
    return next((each.split for each in index.entries if each.session == session), NEW_SPLIT)


def _write(path: Path, index: Index) -> None:
    _replace(path, (index.model_dump_json(indent=2) + "\n").encode())


def _replace(path: Path, data: bytes) -> None:
    """Put a file in place whole, so a failure leaves what was there."""
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
        new = Path(handle.name)
    try:
        new.write_bytes(data)
        new.replace(path)
    finally:
        with suppress(FileNotFoundError):
            new.unlink()
