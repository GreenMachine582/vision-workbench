import ast
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "vision_workbench"
STDLIB = set(sys.stdlib_module_names)


def loaded_after(statement: str) -> list[str]:
    """The vision_workbench and Pillow modules that `statement` loads in a fresh interpreter."""
    show = (
        "print(*sorted(m for m in sys.modules if m.split('.')[0] in ('vision_workbench', 'PIL')))"
    )
    code = f"import sys; {statement}; {show}"
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


def test_contracts_loads_no_other_submodule() -> None:
    assert set(loaded_after("import vision_workbench.contracts")) <= {
        "vision_workbench",
        "vision_workbench.contracts",
    }


def test_runtime_loads_neither_cli_nor_app() -> None:
    modules = loaded_after("import vision_workbench.runtime")
    assert "vision_workbench.runtime" in modules
    assert "vision_workbench.cli" not in modules
    assert not [m for m in modules if m.startswith("vision_workbench.app")]


@pytest.mark.parametrize("module", ["contracts", "runtime", "cli", "worker"])
def test_only_reading_images_loads_pillow(module: str) -> None:
    assert "PIL" not in loaded_after(f"import vision_workbench.{module}")
    assert "PIL" in loaded_after("import vision_workbench.images")  # so the check can fail


def disallowed_imports(source: str, allowed_exact: set[str], allowed_top: set[str]) -> list[str]:
    """Every import, at any depth, that isn't allowed."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append("." * node.level + (node.module or ""))
                continue
            names = [node.module or ""]
        else:
            continue
        found += [
            name
            for name in names
            if name not in allowed_exact and name.split(".")[0] not in allowed_top
        ]
    return found


CONTRACTS_ALLOWED: tuple[set[str], set[str]] = (set(), STDLIB | {"numpy", "pydantic"})
RUNTIME_ALLOWED: tuple[set[str], set[str]] = (
    {"vision_workbench.contracts", "vision_workbench.authoring"},
    STDLIB | {"pydantic"},
)
STRUCTURE_ALLOWED: tuple[set[str], set[str]] = ({"vision_workbench.allowlist"}, STDLIB)
AUTHORING_ALLOWED: tuple[set[str], set[str]] = (
    {"vision_workbench.contracts", "vision_workbench.structure"},
    STDLIB | {"numpy", "pydantic"},
)
DATASET_ALLOWED: tuple[set[str], set[str]] = (set(), STDLIB | {"pydantic"})
ALLOWLIST_ALLOWED: tuple[set[str], set[str]] = (set(), STDLIB)
SCORING_ALLOWED: tuple[set[str], set[str]] = (
    {"vision_workbench.contracts"},
    STDLIB | {"pydantic"},
)
EXPECTED_ALLOWED: tuple[set[str], set[str]] = (
    {"vision_workbench.contracts"},
    STDLIB | {"numpy", "pydantic"},
)

EXPORT_ALLOWED: tuple[set[str], set[str]] = (
    {"vision_workbench.runtime", "vision_workbench.scoring"},
    STDLIB | {"pydantic"},
)


WORKER_ALLOWED: tuple[set[str], set[str]] = (
    {
        f"vision_workbench.{name}"
        for name in (
            "allowlist",
            "authoring",
            "checked",
            "contracts",
            "runtime",
            "structure",
            "worker_child",
        )
    },
    STDLIB | {"numpy"},
)


@pytest.mark.parametrize(
    ("file", "allowed"),
    [
        ("contracts.py", CONTRACTS_ALLOWED),
        ("runtime.py", RUNTIME_ALLOWED),
        ("structure.py", STRUCTURE_ALLOWED),
        ("authoring.py", AUTHORING_ALLOWED),
        ("dataset.py", DATASET_ALLOWED),
        ("expected.py", EXPECTED_ALLOWED),
        ("allowlist.py", ALLOWLIST_ALLOWED),
        ("scoring.py", SCORING_ALLOWED),
        ("export.py", EXPORT_ALLOWED),
        ("checked.py", WORKER_ALLOWED),
        ("worker.py", WORKER_ALLOWED),
        ("worker_child.py", WORKER_ALLOWED),
    ],
)
def test_modules_import_only_what_is_allowed(file: str, allowed: tuple[set[str], set[str]]) -> None:
    assert disallowed_imports((SRC / file).read_text(encoding="utf-8"), *allowed) == []


@pytest.mark.parametrize(
    ("source", "bad"),
    [
        ("import os, requests", ["requests"]),
        ("def f():\n    import requests", ["requests"]),
        ("def f():\n    from requests.auth import x", ["requests.auth"]),
        ("from . import cli", ["."]),
        ("class A:\n    def f(self):\n        from .cli import main", [".cli"]),
        ("from vision_workbench import cli", ["vision_workbench"]),
        ("import vision_workbench.cli", ["vision_workbench.cli"]),
        ("import os\nfrom vision_workbench.contracts import Frame", []),
    ],
)
def test_the_import_check_catches_hidden_imports(source: str, bad: list[str]) -> None:
    assert disallowed_imports(source, *RUNTIME_ALLOWED) == bad
