"""The index of a dataset: its saved frames, their labels, and which split each one is in.

A dataset is a folder that holds the images, their label files and an index that lists them.
"""

import hashlib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)


class DatasetError(Exception):
    """A dataset can't be used. The message says why."""


def _below_the_index(value: str) -> str:
    """Accept only paths that mean the same file on every system, inside the dataset's folder."""
    path = PurePosixPath(value)
    if (
        "\\" in value
        or "\0" in value
        or path.as_posix() != value
        or not path.parts
        or ".." in path.parts
        or path.is_absolute()
        or PureWindowsPath(value).drive
    ):
        raise ValueError(f"{value!r} must be a relative path with / separators, and without ..")
    return value


type RelativePath = Annotated[str, AfterValidator(_below_the_index)]
type Name = Annotated[str, Field(min_length=1)]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Entry(_Model):
    """One saved frame. Its paths are relative to the folder that holds the index."""

    path: RelativePath
    """The image. It is also the frame's name."""
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    """The hash of the image file, as `file_hash` gives it."""
    session: Name
    """Frames captured together, such as one run of a camera. They look alike."""
    split: Name
    """What the frame is used for, such as "tune" or "test"."""
    labels: RelativePath | None = None
    """The label file, or None for a frame that has none yet."""
    review: Literal["unreviewed", "reviewed"]
    """Whether someone has checked the labels."""

    @model_validator(mode="after")
    def _reviewed_labels_exist(self) -> Self:
        if self.review == "reviewed" and self.labels is None:
            raise ValueError(f"frame {self.path!r} is reviewed, so it needs a label file")
        return self


class Index(_Model):
    """Every frame of a dataset. Each session is in exactly one split."""

    version: Literal[1]
    entries: tuple[Entry, ...]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        # Ignoring case: on Windows and macOS, two such paths are usually one file.
        paths: set[str] = set()
        splits: dict[str, set[str]] = {}
        for entry in self.entries:
            if entry.path.casefold() in paths:
                raise ValueError(f"frame {entry.path!r} is listed more than once")
            paths.add(entry.path.casefold())
            splits.setdefault(entry.session, set()).add(entry.split)
        # Frames of one session look alike, so a pipeline would be tested on what it was tuned on.
        shared = [
            f"session {session!r} is in the splits {', '.join(sorted(map(repr, names)))}"
            for session, names in sorted(splits.items())
            if len(names) > 1
        ]
        if shared:
            raise ValueError("; ".join(shared))
        return self


def file_hash(path: Path) -> str:
    """The SHA-256 of a file's bytes, in hexadecimal."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def dataset_hash(index_file: Path, index: Index) -> str:
    """One SHA-256 for what `index` lists and what its label files hold.

    It changes when a frame, a label or an entry does, and not with the index file's layout.
    """
    digest = hashlib.sha256(index.model_dump_json().encode())
    for entry in index.entries:
        if entry.labels is not None:
            digest.update(file_hash(index_file.parent / entry.labels).encode())
    return digest.hexdigest()


def load_dataset(index_file: Path) -> Index:
    """Read an index and check every frame it lists against the files beside it."""
    try:
        # utf-8-sig: Windows PowerShell puts a byte order mark at the start of UTF-8 files.
        index = Index.model_validate_json(index_file.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise DatasetError(f"can't read the index: {error}") from error
    except (UnicodeDecodeError, ValidationError) as error:
        raise DatasetError(f"{index_file} isn't a valid index: {error}") from error
    problems = list(_problems(index_file.parent, index.entries))
    if problems:
        raise DatasetError("\n".join(problems))
    return index


def _problems(folder: Path, entries: tuple[Entry, ...]) -> Iterable[str]:
    for entry in entries:
        frame = f"frame {entry.path!r}"
        try:
            found = file_hash(folder / entry.path)
        except OSError as error:
            yield f"{frame}: can't read the image: {error.strerror}"
        else:
            if found != entry.sha256:
                yield f"{frame}: the image has changed: its hash is {found}, not {entry.sha256}"
        if entry.labels is not None and not (folder / entry.labels).is_file():
            yield f"{frame}: the label file {entry.labels!r} is missing"
