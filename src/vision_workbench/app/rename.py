"""Rename a pipeline the app made: its project, its install and what was kept under its name.

A name is in the project's folder, its package, its `pyproject.toml` and the files of the labels and
settings saved for it. Only a project the app made can be renamed, while its `pyproject.toml` is
still the one the app writes: any other could hold the name in places the app wouldn't change.
"""

import ast
from collections.abc import Callable
from pathlib import Path

from vision_workbench.app import new_pipeline


class CannotRename(Exception):
    """Why this pipeline can't be renamed."""


def blocker(project: Path, name: str) -> str:
    """Why the pipeline `name`, whose code is `project`, can't be renamed, or ""."""
    if project.name != name or not new_pipeline.installable(project):
        return (
            "Only a pipeline made in the app, with its pyproject.toml unchanged, can be renamed "
            "here."
        )
    package = new_pipeline.package_of(name)
    for path in sorted((project / "src" / package).rglob("*.py")):
        try:
            tree = ast.parse(path.read_bytes())
        except (OSError, SyntaxError, ValueError):
            return f"{path.name} can't be read as Python. Fix it first."
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                modules = [node.module or ""]
            if any(module.split(".")[0] == package for module in modules):
                return (
                    f"{path.name} imports {package!r} by name. Use a relative import, such as "
                    "`from .helpers import ...`, then rename."
                )
    return ""


def move(project: Path, new: str) -> tuple[Path, Callable[[], None]]:
    """Rename the project's folder and files to `new`. Returns the new folder, and what puts it all
    back. Raises `OSError`, with nothing changed, if it can't.
    """
    old = project.name
    target = project.with_name(new)
    if target.exists():
        raise CannotRename(f"There is already a folder named {new!r} beside this one.")
    done: list[Callable[[], object]] = []

    def undo() -> None:
        while done:
            done.pop()()

    def renamed(source: Path, to: Path) -> None:
        source.rename(to)
        done.append(lambda: to.rename(source))

    def rewritten(path: Path, data: bytes) -> None:
        before = path.read_bytes()
        path.write_bytes(data)
        done.append(lambda: path.write_bytes(before))

    try:
        renamed(project, target)
        package = target / "src" / new_pipeline.package_of(new)
        renamed(target / "src" / new_pipeline.package_of(old), package)
        rewritten(target / "pyproject.toml", new_pipeline.pyproject(new))
        init = package / "__init__.py"
        written = new_pipeline.docstring(old)
        if init.is_file() and init.read_bytes().replace(b"\r\n", b"\n") == written:
            rewritten(init, new_pipeline.docstring(new))
    except BaseException:
        undo()
        raise
    return target, undo


def moved_path(path: Path, project: Path, target: Path, old: str, new: str) -> Path:
    """Where `path` is once `project` has become `target`. One outside the project stays."""
    if not path.is_relative_to(project):
        return path
    parts = list(path.relative_to(project).parts)
    if parts[:2] == ["src", new_pipeline.package_of(old)]:
        parts[1] = new_pipeline.package_of(new)
    return target.joinpath(*parts)
