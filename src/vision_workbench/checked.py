"""Import a pipeline's package only as far as the allowlist lets it. Used by the worker for the app.

The package's `.py` files are read once, all checked together, and then compiled from those same
bytes, so what was checked is what runs. A file with something outside the allowlist in it can't be
imported. One that nothing imports, such as a test's image generator, is only checked.

Like the allowlist, this is a guard rail against mistakes, **not a sandbox**.
"""

import sys
from collections.abc import Mapping, Sequence
from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import ModuleSpec
from importlib.util import find_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

from vision_workbench.allowlist import check
from vision_workbench.runtime import PipelineError, discover
from vision_workbench.structure import check as check_structure

_COMPILED = frozenset({".pyc", ".pyd", ".so"})


class CodeRefusedError(PipelineError, ImportError):
    """The pipeline's code is outside what the app will run. The message says where."""


class _Checked(MetaPathFinder, Loader):
    def __init__(
        self,
        package: str,
        root: Path,
        files: dict[str, bytes],
        single: bool,
        entry: Mapping[str, str],
    ) -> None:
        self.package = package
        self.single = single
        """Whether the pipeline is one module, `root`/`package`.py, and not a folder."""
        self.root = root
        self.files = files
        self.violations = check(files, package)
        for file, name in entry.items():  # what the entry point asks which file for
            if file in files:
                self.violations += check_structure(files[file], file, name)

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        top, *parts = fullname.split(".")
        if top != self.package:
            return None
        if self.single:
            if parts:
                raise ModuleNotFoundError(f"{top!r} isn't a package", name=fullname)
            return spec_from_file_location(fullname, self.root / f"{top}.py", loader=self)
        folder = self.root.joinpath(*parts)
        module = "/".join(parts) + ".py"
        if "/".join([*parts, "__init__.py"]) not in self.files:
            if parts and module in self.files:
                return spec_from_file_location(fullname, self.root / module, loader=self)
            if not folder.is_dir():
                # Never leave it to another finder, which would load something unchecked.
                raise ModuleNotFoundError(f"no checked module named {fullname!r}", name=fullname)
        return spec_from_file_location(
            fullname,
            folder / "__init__.py",
            loader=self,
            submodule_search_locations=[str(folder)],
        )

    def exec_module(self, module: ModuleType) -> None:
        assert module.__spec__ is not None and module.__spec__.origin is not None
        path = Path(module.__spec__.origin)
        name = path.relative_to(self.root).as_posix()
        refused = [each for each in self.violations if each.file == name]
        if refused:
            listed = "\n".join(str(each) for each in refused)
            raise CodeRefusedError(f"the app won't run this code:\n{listed}")
        source = self.files.get(name)
        if source is not None:  # a folder without __init__.py has nothing to run
            exec(compile(source, str(path), "exec", dont_inherit=True), module.__dict__)


def guard(name: str) -> None:
    """Make the package of the pipeline called `name` importable only through the check."""
    entries = discover().get(name, ())
    if len(entries) != 1:
        return  # `load_pipeline` says what is wrong
    package = entries[0].module.split(".")[0]
    if package in sys.modules:
        raise CodeRefusedError(f"{package!r} is already imported, so it can't be checked")
    spec = find_spec(package)
    if spec is None:
        return  # `load_pipeline` says what is wrong
    places = list(spec.submodule_search_locations or ())
    single = not places
    if len(places) == 1:
        root = Path(places[0])
        files = _sources(root)
    elif single and spec.origin and spec.origin.endswith(".py"):
        root = Path(spec.origin).parent
        files = {f"{package}.py": Path(spec.origin).read_bytes()}
    else:
        raise CodeRefusedError(f"{package!r} isn't one folder or file of Python source")
    inside = entries[0].module.split(".")[1:]
    file = f"{package}.py" if single else "/".join(inside) + ".py" if inside else "__init__.py"
    asked = {file: entries[0].attr} if entries[0].attr else {}
    sys.meta_path.insert(0, _Checked(package, root, files, single, asked))


def _sources(root: Path) -> dict[str, bytes]:
    """Every `.py` file of a package. Compiled code is refused, as it can't be read and checked."""
    files: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        inside = path.relative_to(root)
        if "__pycache__" in inside.parts:  # never read: everything is compiled from source
            continue
        if path.suffix.lower() in _COMPILED:
            raise CodeRefusedError(f"the app won't run compiled code: {inside.as_posix()}")
        if path.suffix == ".py" and path.is_file():
            files[inside.as_posix()] = path.read_bytes()
    return files
