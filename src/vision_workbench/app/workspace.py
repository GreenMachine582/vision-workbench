"""The source files of the pipeline projects in one folder, and the one way the app writes to them.

The folder holds pipeline projects, each with a `pyproject.toml` and its packages under `src/`. Only
the `.py` files at the top of a package are listed, and only a listed file is ever written.
"""

import ast
import hashlib
import re
import shutil
import tempfile
import threading
import tomllib
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from vision_workbench import allowlist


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
    def __init__(self, root: Path) -> None:
        self.root = root.resolve(strict=True)
        self._saving = threading.Lock()

    def projects(self) -> dict[str, dict[str, Path]]:
        """Each project's files, by the project's folder name and then `package/file.py`."""
        found = {}
        for project in sorted(self.root.iterdir()):
            if not (project / "pyproject.toml").is_file():
                continue
            files = {
                f"{path.parent.name}/{path.name}": path
                for path in sorted(project.glob("src/*/*.py"))
                if path.is_file() and self._inside(path)
            }
            if files:
                found[project.name] = files
        return found

    def project_of(self, distribution: str) -> str | None:
        """The folder of the project that builds this distribution, if it is here."""
        wanted = _normalised(distribution)
        for name in self.projects():
            try:
                settings = tomllib.loads((self.root / name / "pyproject.toml").read_text("utf-8"))
                found = settings["project"]["name"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if isinstance(found, str) and _normalised(found) == wanted:
                return name
        return None

    def _inside(self, path: Path) -> bool:
        """Whether `path` is still in the folder once every link in it is followed."""
        return path.resolve().is_relative_to(self.root)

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
            raise Refused("There is no such file in the pipeline folder.")
        current = path.read_bytes()
        text = text.replace("\r\n", "\n")
        if b"\r\n" in current:  # keep the file's own line endings
            text = text.replace("\n", "\r\n")
        return path, current, text.encode()

    def violations(self, path: Path, data: bytes) -> list[allowlist.Violation]:
        """What the allowlist says of `path`'s package if that file held `data`."""
        package = {p.name: p.read_bytes() for p in path.parent.glob("*.py") if self._inside(p)}
        package[path.name] = data
        return allowlist.check(package, path.parent.name)

    def save(self, project: str, file: str, text: str, opened: str) -> str:
        """Write `text` to the file, and return its new digest. `opened` is the digest it had when
        it was read. Raises `Refused` and writes nothing otherwise.
        """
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
                raise Refused("This uses what pipeline code may not.", found)
            _replace(path.resolve(), data)
            return digest(data)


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
