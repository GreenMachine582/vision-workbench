"""Check the shape of a pipeline that is written as functions, by reading it and not running it.

Such a file has a `LABELS` list and a `run` function, and `vision_workbench.authoring` makes the
pipeline from them. Everything found here says what to write instead, for the person whose code it
is, and where it can, holds the change that puts it right. A file that makes its own pipeline
object is left alone. It needs only the standard library.
"""

import ast
import json
from collections.abc import Iterator, Sequence
from difflib import get_close_matches

from vision_workbench.allowlist import Fix, Violation

GIVEN = ("image", "memory", "show")
"""What `run` is handed for each image. Every other parameter is a setting."""

_RUN = """

def run(image):
    # Look at the image here, and return a list of what you found.
    return []
"""


def defines(source: str | bytes, name: str) -> bool:
    """Whether the file gives `name` a value itself, so that it isn't written as functions."""
    return name in _bound(ast.parse(source))


def check(source: str | bytes, file: str, name: str = "pipeline") -> list[Violation]:
    """What stops `file` from being a pipeline written as functions, in the order of its lines.

    `name` is the object that the project's entry point asks the file for. Empty if the file
    defines that itself, or isn't valid Python, which others report.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    if name in _bound(tree):
        return []
    text = source if isinstance(source, str) else source.decode(errors="replace")
    checker = _Checker(tree, text.splitlines(), file)
    checker.labels()
    checker.run()
    return sorted(checker.found)


def stages(source: str | bytes) -> tuple[str, ...]:
    """The names given to `show`, in the order that `run` gets to them. `STAGES` overrides them."""
    tree = ast.parse(source)
    listed = _assigned(tree, "STAGES")
    if listed is not None:
        return tuple(_texts(listed.value) or ())
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    found: dict[str, None] = {}
    seen: set[str] = set()

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Name) and node.id in functions and node.id not in seen:
            seen.add(node.id)
            visit(functions[node.id])
        if (stage := _stage(node)) is not None and isinstance(stage, ast.Constant):
            found.setdefault(str(stage.value))
        for child in ast.iter_child_nodes(node):
            visit(child)

    if "run" in functions:
        seen.add("run")
        visit(functions["run"])
    return tuple(found)


class _Checker:
    def __init__(self, tree: ast.Module, lines: Sequence[str], file: str) -> None:
        self.tree, self.lines, self.file = tree, lines, file
        self.found: list[Violation] = []

    def add(self, line: int, message: str, hint: str, *fixes: Fix) -> None:
        self.found.append(Violation(self.file, line, message, hint, fixes))

    def labels(self) -> None:
        used = list(_labels_used(self.tree))
        given = _assigned(self.tree, "LABELS")
        if given is None:
            names = list(dict.fromkeys(str(label.value) for label in used)) or ["target"]
            line = self._after_imports()
            text = f"\nLABELS = {_listed(names)}\n"
            self.add(
                line,
                "LABELS is missing",
                "List every label this pipeline may give, near the top of the file: "
                f"LABELS = {_listed(names)}",
                Fix("Insert LABELS", line, line - 1, text),
            )
            return
        listed = _texts(given.value)
        if not listed:
            self.add(
                given.lineno,
                "LABELS must be a plain list of text",
                'Write each label out, as in LABELS = ["cat", "dog"], so that it can be read '
                "without running the code.",
            )
            return
        for label in used:
            value = str(label.value)
            if value in listed:
                continue
            near = get_close_matches(value, listed, 1)
            self.add(
                label.lineno,
                f"label {_quoted(value)} isn't in LABELS",
                (f"Did you mean {_quoted(near[0])}? If not, add" if near else "Add")
                + " it to LABELS, or use one that is there: "
                + ", ".join(map(_quoted, listed))
                + ".",
                *([self._respell(label, near[0])] if near else []),
                *self._add_label(given, [*listed, value]),
            )

    def _add_label(self, given: ast.Assign | ast.AnnAssign, labels: list[str]) -> list[Fix]:
        assert given.value is not None and given.end_lineno is not None
        first, last = given.lineno, given.end_lineno
        before = self.lines[first - 1].encode()[: given.value.col_offset].decode()
        after = self.lines[last - 1].encode()[given.value.end_col_offset :].decode()
        if last > first and any("#" in line for line in self.lines[first - 1 : last]):
            return []  # a comment would be lost
        text = f"{before}{_listed(labels)}{after}\n"
        if last > first or len(text) > 100:
            items = "".join(f"    {_quoted(label)},\n" for label in labels)
            text = f"{before}[\n{items}]{after}\n"
        return [Fix(f"Add {_quoted(labels[-1])} to LABELS", first, last, text)]

    def _respell(self, label: ast.Constant, right: str) -> Fix:
        line, end = self.lines[label.lineno - 1].encode(), label.end_col_offset
        text = (line[: label.col_offset] + _quoted(right).encode() + line[end:]).decode() + "\n"
        return Fix(f"Change it to {_quoted(right)}", label.lineno, label.lineno, text)

    def run(self) -> None:
        run = next(
            (n for n in self.tree.body if isinstance(n, ast.FunctionDef) and n.name == "run"),
            None,
        )
        if run is None:
            end = len(self.lines) + 1
            self.add(
                end,
                "run is missing",
                "Add a function named run. It is called once for each image, and returns a list of "
                "what it found.",
                Fix("Insert run", end, end - 1, _RUN),
            )
            return
        self._parameters(run)
        returns = [n for n in _inside(run) if isinstance(n, ast.Return) and n.value]
        if not returns and not any(isinstance(n, ast.Raise) for n in _inside(run)):
            self.add(
                run.lineno,
                "run never returns anything",
                "End it with a list of what it found, such as return [Found(label=...)]. When "
                "there is nothing to find, return [].",
            )
        if _assigned(self.tree, "STAGES") is None:
            for node in ast.walk(self.tree):
                stage = _stage(node)
                if stage is not None and not isinstance(stage, ast.Constant):
                    self.add(
                        stage.lineno,
                        "the name given to show must be plain text",
                        'Write it out, as in show("mask", mask). If it has to be worked out, list '
                        'every name near the top of the file: STAGES = ["first", "second"]',
                    )

    def _parameters(self, run: ast.FunctionDef) -> None:
        given = run.args
        names = [each.arg for each in (*given.posonlyargs, *given.args, *given.kwonlyargs)]
        if given.vararg or given.kwarg or given.posonlyargs:
            self.add(
                run.lineno,
                "run can't use *, ** or / in its parameters",
                "Name each one: image, then memory and show if you need them, then your settings.",
            )
            return
        if "image" not in names:
            self.add(
                run.lineno,
                "run has no image parameter",
                "Start it with def run(image: Image): the image is what it looks at.",
            )
        plain = len(given.args) - len(given.defaults)
        required = [each.arg for each in given.args[:plain]]
        required += [
            each.arg
            for each, default in zip(given.kwonlyargs, given.kw_defaults, strict=True)
            if default is None
        ]
        for name in required:
            if name in GIVEN:
                continue
            near = get_close_matches(name, GIVEN, 1)
            self.add(
                run.lineno,
                f"run can't be given {name!r}",
                (f"Did you mean {near[0]}? " if near else "")
                + "It can take image, memory and show. Anything else is a setting, which needs a "
                f"value to start from: {name}: int = setting(10)",
            )
        for name in names:
            if name in GIVEN and name not in required:
                self.add(
                    run.lineno,
                    f"{name} can't have a value of its own in run",
                    f"Write just {name}. It is filled in for each image.",
                )
        bound = {n.id for n in _inside(run) if isinstance(n, ast.Name) and _stores(n)}
        for name in ("memory", "show"):
            if name in names or name in bound or name in _bound(self.tree):
                continue
            use = next((n for n in _inside(run) if isinstance(n, ast.Name) and n.id == name), None)
            if use is not None:
                self.add(
                    use.lineno,
                    f"run uses {name} but doesn't ask for it",
                    f"Add it to the parameters: def run({', '.join(_ordered([*names, name]))})",
                )

    def _after_imports(self) -> int:
        """The line after the last import at the top, or after the docstring."""
        line = 0
        for index, node in enumerate(self.tree.body):
            docstring = index == 0 and isinstance(node, ast.Expr)
            if docstring or isinstance(node, ast.Import | ast.ImportFrom):
                line = node.end_lineno or line
        return line + 1


def _ordered(names: list[str]) -> list[str]:
    given = [name for name in GIVEN if name in names]
    return [*given, *(["..."] if len(names) > len(given) else [])]


def _stores(node: ast.Name) -> bool:
    return isinstance(node.ctx, ast.Store)


def _inside(function: ast.FunctionDef) -> Iterator[ast.AST]:
    """Everything in a function but not in one defined within it."""
    waiting: list[ast.AST] = list(function.body)
    while waiting:
        node = waiting.pop(0)
        yield node
        if not isinstance(node, ast.FunctionDef | ast.Lambda | ast.ClassDef):
            waiting.extend(ast.iter_child_nodes(node))


def _bound(tree: ast.Module) -> set[str]:
    """The names given a value at the top of the file."""
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            found.add(node.name)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            found.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        else:
            found.update(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and _stores(n))
    return found


def _assigned(tree: ast.Module, name: str) -> ast.Assign | ast.AnnAssign | None:
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        if isinstance(node, ast.AnnAssign) and node.value:
            targets = [node.target]
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            assert isinstance(node, ast.Assign | ast.AnnAssign)
            return node
    return None


def _texts(value: ast.expr | None) -> list[str] | None:
    """The items of a list or tuple that holds only written-out, non-empty text."""
    if not isinstance(value, ast.List | ast.Tuple):
        return None
    found = [
        n.value for n in value.elts if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    return found if len(found) == len(value.elts) and all(found) else None


def _labels_used(tree: ast.Module) -> Iterator[ast.Constant]:
    """Each label that is written out, as in `label="cat"` or `label="cat" if small else "dog"`."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        waiting = [keyword.value for keyword in node.keywords if keyword.arg == "label"]
        while waiting:
            value = waiting.pop(0)
            if isinstance(value, ast.IfExp):
                waiting += [value.body, value.orelse]
            elif isinstance(value, ast.Constant) and isinstance(value.value, str):
                yield value


def _stage(node: ast.AST) -> ast.expr | None:
    """The name given in a call of `show`, if this is one."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "show"
        and node.args
    ):
        return node.args[0]
    return None


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _listed(names: Sequence[str]) -> str:
    return "[" + ", ".join(map(_quoted, names)) + "]"
