"""The source files of the pipeline projects, and the one way the app writes to them.

A project is a folder with a `pyproject.toml` and its packages under `src/`. The app lists the ones
a person made or added in it, wherever they are, and those in the pipelines folder, if one is set
or given at start. Only the `.py` files at the top of a package are listed, and only a listed file
is ever written.
"""

import ast
import hashlib
import json
import re
import shutil
import tempfile
import threading
import tomllib
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from vision_workbench import allowlist, structure
from vision_workbench.runtime import ENTRY_POINT_GROUP


class Refused(Exception):
    """Why a file was not saved."""

    def __init__(self, message: str, violations: list[allowlist.Violation] | None = None) -> None:
        super().__init__(message)
        self.violations = violations or []


@dataclass(frozen=True)
class Source:
    text: str
    digest: str
    """Of the bytes on disk, to tell later whether they have changed."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Workspace:
    """`folder` is a folder, given at start, whose projects are all listed. `saved` is the file
    that keeps the projects made or added in the app, and the pipelines folder chosen in it; without
    it, neither can be. `examples` gives the examples' own projects, which are always listed.
    """

    def __init__(
        self,
        folder: Path | None = None,
        saved: Path | None = None,
        examples: Callable[[], list[Path]] = list,
    ) -> None:
        self.examples = examples
        self.started = folder.resolve(strict=True) if folder else None
        self.saved = saved
        self._saving = threading.Lock()
        self._keeping = threading.Lock()

    @property
    def folder(self) -> Path | None:
        """The folder whose projects are all listed: the one given at start, or else the one set
        in the app, while it is there.
        """
        if self.started:
            return self.started
        chosen = self.chosen_folder()
        if chosen is None:
            return None
        try:
            # Kept with its links followed. A link put there since would lead elsewhere.
            return chosen if chosen.resolve() == chosen and chosen.is_dir() else None
        except OSError:  # such as a drive that isn't there
            return None

    def chosen_folder(self) -> Path | None:
        """The pipelines folder set in the app, whether or not it is there now."""
        found = self._read().get("folder")
        return Path(found) if isinstance(found, str) else None

    def set_folder(self, directory: Path | None) -> None:
        """Keep `directory` as the pipelines folder, or none."""
        with self._keeping:
            self._write(folder=str(directory.resolve(strict=True)) if directory else None)

    def projects(self) -> dict[str, dict[str, Path]]:
        """Each project's files, by the project's folder name and then `package/file.py`."""
        return {name: files for name, (_, files) in self._found().items()}

    def directories(self) -> dict[str, Path]:
        """Each listed project's own folder."""
        return {name: directory for name, (directory, _) in self._found().items()}

    def _found(self) -> dict[str, tuple[Path, dict[str, Path]]]:
        """By name: each project's folder and files. Of two with one name, the first is listed."""
        found: dict[str, tuple[Path, dict[str, Path]]] = {}
        for project in self.examples():
            with suppress(OSError):
                if files := _files(project, project):
                    found[project.name] = (project, files)
        if folder := self.folder:
            inside: list[Path] = []
            with suppress(OSError):
                inside = sorted(folder.iterdir())
            for project in inside:
                with suppress(OSError):  # one that can't be read doesn't hide the others
                    if project.name not in found and (files := _files(project, folder)):
                        found[project.name] = (project, files)
        for kept in self._kept():
            project = Path(kept)
            if project.name in found:
                continue
            try:
                # Kept with its links followed. A link put there since would lead elsewhere.
                if project.resolve() != project:
                    continue
                if files := _files(project, project):
                    found[project.name] = (project, files)
            except OSError:  # such as a drive that isn't there
                continue
        return dict(sorted(found.items()))

    def read_only(self, project: str) -> bool:
        """Whether this is an example's project: its code is shown, and never saved."""
        directory = self.directories().get(project)
        return directory is not None and directory.resolve() in {
            each.resolve() for each in self.examples()
        }

    def project_of(self, distribution: str) -> str | None:
        """The name of the project that builds this distribution, if it is listed."""
        wanted = _normalised(distribution)
        for name, directory in self.directories().items():
            if _distribution(directory) == wanted:
                return name
        return None

    def suggested(self) -> Path:
        """Where to offer to make the next project."""
        last = self._read().get("last")
        if self.folder:
            return self.folder
        return Path(last) if isinstance(last, str) else Path.home() / "vision-pipelines"

    def add(self, directory: Path) -> str:
        """Keep the project in `directory`, so that it is listed and can be edited, and return its
        name. Raises `Refused` if it isn't a project, or clashes with a listed one.
        """
        project = directory.resolve()
        if not _files(project, project):
            raise Refused(
                "That isn't a pipeline project: it needs a pyproject.toml and .py files in a "
                "package under src."
            )
        listed = self.directories()
        if listed.get(project.name) not in (None, project):
            raise Refused(f"A project named {project.name!r} is already listed.")
        builds = _distribution(project)
        other = self.project_of(builds) if builds else None
        if other is not None and other != project.name:
            raise Refused(f"{other!r} is already listed, and builds {builds!r} too.")
        self._keep(project)
        return project.name

    def use(self, directory: Path, distribution: str) -> str:
        """As `add`, for the project that is to be `distribution`'s code, in place of the one that
        was.
        """
        project = directory.resolve()
        builds = _distribution(project)
        if builds != _normalised(distribution):
            raise Refused(f"That folder builds {builds or 'nothing'!r}, not {distribution!r}.")
        old = self.project_of(distribution)
        previous = self.directories().get(old) if old else None
        if old is None or previous is None or previous == project:
            return self.add(project)
        if not self.forget(old):
            raise Refused(f"{previous} is the code folder, as it is in the pipelines folder.")
        try:
            return self.add(project)
        except Refused:
            self._keep(previous)
            raise

    def remember(self, project: Path) -> None:
        """Keep a project the app has just made, and where it was made."""
        project = project.resolve()
        self._keep(project, last=project.parent)

    def moved(self, old: Path, new: Path) -> None:
        """Keep a project that was renamed under its new folder, if it was kept."""
        with self._keeping:
            kept = self._kept()
            if str(old) in kept:
                self._write(projects=[str(new) if each == str(old) else each for each in kept])

    def forget(self, name: str) -> bool:
        """Stop listing a project that was made or added. Its files are left alone. False if it
        isn't kept, as one that is only listed for being in the folder.
        """
        directory = self.directories().get(name)
        with self._keeping:
            kept = self._kept()
            if directory is None or str(directory) not in kept:
                return False
            self._write(projects=[each for each in kept if each != str(directory)])
        return True

    def _keep(self, project: Path, last: Path | None = None) -> None:
        with self._keeping:
            # An earlier one of this name that has since gone would otherwise hide this one.
            kept = [each for each in self._kept() if Path(each).name != project.name]
            self._write(projects=[*kept, str(project)], **({"last": str(last)} if last else {}))

    def _kept(self) -> list[str]:
        found = self._read().get("projects")
        return [each for each in found if isinstance(each, str)] if isinstance(found, list) else []

    def _read(self) -> dict[str, object]:
        if self.saved is None:
            return {}
        try:
            found = json.loads(self.saved.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}

    def _write(self, **changes: object) -> None:
        if self.saved is None:
            return
        self.saved.parent.mkdir(parents=True, exist_ok=True)
        kept = {"projects": [], "last": None, "folder": None} | self._read() | changes
        data = json.dumps(kept, indent=2) + "\n"
        if not self.saved.exists():
            self.saved.touch()
        _replace(self.saved, data.encode())

    def read(self, path: Path) -> Source | None:
        """A listed file, or None if it isn't UTF-8 text."""
        data = path.read_bytes()
        try:
            text = data.decode()
        except UnicodeDecodeError:
            return None
        return Source(text.replace("\r\n", "\n"), digest(data))

    def proposed(self, project: str, file: str, text: str) -> tuple[Path, bytes, bytes]:
        """The file's path, what it holds now, and what `text` would put there."""
        path = self.projects().get(project, {}).get(file)
        if path is None:
            raise Refused("There is no such file in your projects.")
        current = path.read_bytes()
        text = text.replace("\r\n", "\n")
        if b"\r\n" in current:  # keep the file's own line endings
            text = text.replace("\n", "\r\n")
        return path, current, text.encode()

    def violations(self, path: Path, data: bytes) -> list[allowlist.Violation]:
        """What stops `path`'s package from being run if that file held `data`: what the allowlist
        says, and what a pipeline written as functions still needs.
        """
        root = path.parents[2]  # the project's folder, above `src/package`
        package = {p.name: p.read_bytes() for p in path.parent.glob("*.py") if _inside(p, root)}
        package[path.name] = data
        found = allowlist.check(package, path.parent.name)
        for file, name in _entries(root, path.parent.name).items():
            if file in package:
                found += structure.check(package[file], file, name)
        return sorted(found)

    def save(self, project: str, file: str, text: str, opened: str) -> str:
        """Write `text` to the file, and return its new digest. `opened` is the digest it had when
        it was read. Raises `Refused` and writes nothing otherwise.
        """
        if self.read_only(project):
            raise Refused("An example's code is read-only.")
        with self._saving:
            path, current, data = self.proposed(project, file, text)
            if digest(current) != opened:
                raise Refused(
                    "The file changed on disk since you opened it, so it wasn't overwritten. "
                    "Copy your changes, then reload the page."
                )
            # Only what this edit is responsible for stops it: what is wrong in this file, and
            # what it breaks in others. Or two files with problems could never be fixed.
            before = set(self.violations(path, current))
            found = [
                each
                for each in self.violations(path, data)
                if each.file == path.name or each not in before
            ]
            if found:
                raise Refused("Put this right first:", found)
            _replace(path.resolve(), data)
            return digest(data)


def _files(project: Path, root: Path) -> dict[str, Path]:
    """The project's files that may be edited: each still in `root` once its links are followed.
    Empty if this isn't a project.
    """
    if not (project / "pyproject.toml").is_file():
        return {}
    return {
        f"{path.parent.name}/{path.name}": path
        for path in sorted(project.glob("src/*/*.py"))
        if path.is_file() and _inside(path, root)
    }


def _inside(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root)


def _entries(project: Path, package: str) -> dict[str, str]:
    """The files of `package` that the project's pipelines are in, and the name each must define."""
    try:
        settings = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
        listed = settings["project"]["entry-points"][ENTRY_POINT_GROUP].values()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    found = {}
    for each in listed:
        module, _, name = str(each).partition(":")
        top, _, inside = module.strip().partition(".")
        if top == package and "." not in inside and name:
            found[f"{inside or '__init__'}.py"] = name.strip()
    return found


def _distribution(project: Path) -> str | None:
    """The name of what the project builds."""
    try:
        settings = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
        found = settings["project"]["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return _normalised(found) if isinstance(found, str) else None


def worth_showing(files: Iterable[str], paths: dict[str, Path]) -> list[str]:
    """`files` without each `__init__.py` that holds nothing to edit, unless that is all of them."""
    files = list(files)
    return [file for file in files if not _empty_init(paths[file])] or files


def _empty_init(path: Path) -> bool:
    """Whether this is an `__init__.py` with at most a docstring and comments."""
    if path.name != "__init__.py":
        return False
    try:
        body = ast.parse(path.read_bytes()).body
    except (OSError, SyntaxError, ValueError):
        return False
    return not body or (
        len(body) == 1
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    )


def used_by(files: dict[str, Path], module: str) -> list[str]:
    """Which of a project's files a module needs: its own first, then each one it imports, directly
    or through another. Empty if the module isn't one of them.
    """
    first = _file_of(files, module)
    found = [first] if first else []
    for file in found:  # grows as it goes
        package = file.rsplit("/", 1)[0]
        try:
            tree = ast.parse(files[file].read_bytes())
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            wanted: list[str] = []
            if isinstance(node, ast.Import):
                wanted = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = package if node.level == 1 else ""
                source = ".".join(part for part in (base, node.module) if part)
                for alias in node.names:
                    # `from package import name` may mean a module, or a name in `source`.
                    inner = f"{source}.{alias.name}"
                    wanted.append(inner if _file_of(files, inner) else source)
            for name in wanted:
                other = _file_of(files, name)
                if other and other not in found:
                    found.append(other)
    return found


def _file_of(files: dict[str, Path], module: str) -> str | None:
    """The listed file that `import module` would run."""
    path = module.replace(".", "/")
    return next((file for file in (f"{path}.py", f"{path}/__init__.py") if file in files), None)


def _normalised(distribution: str) -> str:
    return re.sub(r"[-_.]+", "-", distribution).lower()


def _replace(path: Path, data: bytes) -> None:
    """Swap in the new contents whole, so a failure leaves the old file as it was."""
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
        new = Path(handle.name)
    try:
        new.write_bytes(data)
        shutil.copymode(path, new)
        new.replace(path)
    finally:
        with suppress(FileNotFoundError):
            new.unlink()
