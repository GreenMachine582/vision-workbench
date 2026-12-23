"""Check that pipeline source uses only what is listed here, without running any of it.

This is a guard rail against mistakes and obvious misuse, **not a security boundary**. Python
offers too many routes for reading the source to close them all.

It is for code edited in the app, on Save and again when a pipeline is loaded. It needs only the
standard library. Hand it the same bytes that will be run, so that both read any coding comment
the same way. It judges `.py` files only: whoever loads a project must refuse other code in it,
such as a compiled module that would be imported in a `.py` file's place, as `checked.py` does.

To allow another library, add its name to `Rules.modules` (`import name`) or `Rules.from_imports`.
"""

import ast
import builtins
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import PurePosixPath


def _names(text: str) -> frozenset[str]:
    return frozenset(text.split())


NUMPY = _names("""
    abs arange argsort array clip concatenate diff flatnonzero hypot isfinite linalg.norm median
    ndindex where zeros bool_ float64 inf int8 uint8
""")

# Image processing only, by name. Nothing that reads or writes a file, opens a window or a camera,
# or loads a model.
OPENCV = _names("""
    GaussianBlur medianBlur blur bilateralFilter filter2D Sobel Scharr Laplacian Canny
    cvtColor resize inRange threshold adaptiveThreshold equalizeHist normalize calcHist split merge
    erode dilate morphologyEx getStructuringElement
    findContours drawContours fillPoly contourArea arcLength approxPolyDP boundingRect minAreaRect
    boxPoints convexHull isContourConvex pointPolygonTest minEnclosingCircle fitEllipse fitLine
    moments matchShapes connectedComponents connectedComponentsWithStats distanceTransform
    HoughLines HoughLinesP HoughCircles matchTemplate minMaxLoc countNonZero findNonZero
    getPerspectiveTransform warpPerspective getAffineTransform getRotationMatrix2D warpAffine
    perspectiveTransform findHomography bitwise_and bitwise_or bitwise_not bitwise_xor absdiff
    addWeighted

    COLOR_RGB2GRAY COLOR_RGB2HSV COLOR_RGB2LAB COLOR_GRAY2RGB THRESH_BINARY THRESH_BINARY_INV
    THRESH_OTSU ADAPTIVE_THRESH_MEAN_C ADAPTIVE_THRESH_GAUSSIAN_C RETR_EXTERNAL RETR_LIST
    RETR_TREE CHAIN_APPROX_SIMPLE CHAIN_APPROX_NONE MORPH_RECT MORPH_ELLIPSE MORPH_CROSS
    MORPH_OPEN MORPH_CLOSE MORPH_GRADIENT INTER_NEAREST INTER_LINEAR INTER_AREA INTER_CUBIC
    TM_CCOEFF_NORMED TM_CCORR_NORMED TM_SQDIFF_NORMED CV_8U CV_32F CV_64F HOUGH_GRADIENT RANSAC
    NORM_MINMAX BORDER_CONSTANT BORDER_REPLICATE FILLED CC_STAT_LEFT CC_STAT_TOP CC_STAT_WIDTH
    CC_STAT_HEIGHT CC_STAT_AREA DIST_L2
""")

NEVER = _names("""
    _abc_impl _calculate_keys _copy_and_set_values _get_value _iter _set_dtype _set_shape
    _setattr_handler ag_frame all argmin argpartition argsort base byteswap choose clip compress
    conj conjugate construct copy cr_frame ctypes ctypeslib cumprod cumsum data device diagonal
    dict dot dtype dump dumps f_back f_builtins f_globals f_locals fill flags flatten format
    format_map from_orm fromfile getfield gi_frame imag item itemsize json load loads mT min
    model_computed_fields model_construct model_copy model_dump_json model_extra model_fields
    model_fields_set model_json_schema model_parametrized_name model_post_init model_rebuild
    model_validate model_validate_json model_validate_strings mro nbytes ndim nonzero parse_file
    parse_obj parse_raw partition prod put ravel real repeat resize round save savez schema
    schema_json searchsorted setfield setflags sort squeeze std strides swapaxes take tb_frame
    to_device tobytes tofile tolist trace transpose update_forward_refs validate var view
""")
"""Members refused even when a file defines something with the same name. A name a project defines
is allowed on any object, so these are what arrays and pydantic models already have, which would
otherwise come with it (`tofile`, `parse_file`), and a few on strings, types and frames."""


@dataclass(frozen=True)
class Rules:
    modules: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: {"numpy": NUMPY, "cv2": OPENCV}
    )
    """Libraries imported whole, and what may be reached through each."""
    from_imports: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: {
            "numpy.typing": _names("NDArray"),
            "pydantic": _names("BaseModel ConfigDict Field field_validator model_validator"),
            "typing": _names("ClassVar"),
            "collections.abc": _names("Collection"),
            "dataclasses": _names("dataclass"),
            "vision_workbench.authoring": _names("""
                Found Image Mask Memory Reading Refuse Show bounds box foreground grid
                longest_run runs setting shapes
            """),
            "vision_workbench.contracts": _names(
                "CONTRACT_MAJOR Frame Observation Refusal Result ShowStage Space"
            ),
        }
    )
    members: frozenset[str] = _names("""
        T any argmax astype flat max mean reshape shape size sum append get setdefault values
        model_dump frame_id pixels
    """)
    """Attributes and methods of objects, besides those the project's own files define."""
    builtins: frozenset[str] = _names("""
        abs all bool enumerate float int len list max min range sorted str tuple zip
        property staticmethod classmethod
        ArithmeticError Exception IndexError KeyError RuntimeError TypeError ValueError
        ZeroDivisionError
    """)
    annotation_builtins: frozenset[str] = _names("dict set type")
    """Builtins that may appear in a type hint only."""


_SYNTAX = tuple(
    getattr(ast, name)
    for name in [
        "Module",
        "FunctionDef",
        "ClassDef",
        "Return",
        "Assign",
        "AugAssign",
        "AnnAssign",
        "TypeAlias",
        "For",
        "While",
        "If",
        "With",
        "withitem",
        "Raise",
        "Try",
        "ExceptHandler",
        "Pass",
        "Break",
        "Continue",
        "Import",
        "ImportFrom",
        "alias",
        "Expr",
        "BoolOp",
        "BinOp",
        "UnaryOp",
        "Lambda",
        "IfExp",
        "Dict",
        "Set",
        "ListComp",
        "SetComp",
        "DictComp",
        "GeneratorExp",
        "comprehension",
        "Compare",
        "Call",
        "keyword",
        "FormattedValue",
        "JoinedStr",
        "Constant",
        "Attribute",
        "Subscript",
        "Starred",
        "Name",
        "List",
        "Tuple",
        "Slice",
        "arguments",
        "arg",
        "expr_context",
        "boolop",
        "operator",
        "unaryop",
        "cmpop",
    ]
)


@dataclass(frozen=True)
class Fix:
    """A change to a file that puts a violation right: `text` in place of its lines `first` to
    `last`, counted from 1. When `last` is before `first`, `text` goes in above line `first`.
    """

    title: str
    first: int
    last: int
    text: str


@dataclass(frozen=True, order=True)
class Violation:
    file: str
    line: int
    message: str
    hint: str = field(default="", compare=False)
    """What to write instead, when there is something to say."""
    fixes: tuple[Fix, ...] = field(default=(), compare=False)

    def __str__(self) -> str:
        return f"{self.file}, line {self.line}: {self.message}" + (
            f". {self.hint}" if self.hint else ""
        )


def check(
    files: Mapping[str, str | bytes], package: str, rules: Rules | None = None
) -> list[Violation]:
    """Everything in a pipeline project's source files that isn't allowed.

    `files` maps each file's name in the package, such as `board.py`, to its contents. `package`
    is the name they are imported under.
    """
    rules = rules or Rules()
    found: list[Violation] = []
    trees: dict[str, ast.Module] = {}
    for name, source in files.items():
        try:
            trees[name] = ast.parse(source)
        except SyntaxError as error:
            found.append(Violation(name, error.lineno or 1, error.msg))
        except (ValueError, RecursionError, MemoryError) as error:
            found.append(Violation(name, 1, f"Python can't parse this: {type(error).__name__}"))
    project = _Project.of(trees, package)
    for name, tree in trees.items():
        try:
            found += _File(name, tree, project, rules).violations()
        except RecursionError:
            found.append(Violation(name, 1, "nested too deeply to check"))
    return sorted(set(found))


@dataclass(frozen=True)
class _Project:
    """What the project's own files define."""

    package: str
    names: Mapping[str, frozenset[str]]  # by module: defined at its top, so others may import them
    members: frozenset[str]  # may be reached as attributes
    types: frozenset[str]  # classes and type aliases
    assigned: frozenset[str]  # given a value somewhere, other than by a `type` statement

    @classmethod
    def of(cls, trees: Mapping[str, ast.Module], package: str) -> "_Project":
        names: dict[str, frozenset[str]] = {}
        members: set[str] = set()
        types: set[str] = set()
        assigned: set[str] = set()
        for name, tree in trees.items():
            names[PurePosixPath(name).stem] = frozenset(
                defined for statement in tree.body for defined in _defines(statement)
            )
            aliases = {node.name for node in ast.walk(tree) if isinstance(node, ast.TypeAlias)}
            assigned.update(
                node.id
                for node in ast.walk(tree)
                if isinstance(node, ast.Name)
                and isinstance(node.ctx, ast.Store)
                and node not in aliases
            )
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    members.add(node.name)
                elif isinstance(node, ast.ClassDef):
                    types.add(node.name)
                    members.add(node.name)
                    members.update(n for item in node.body for n in _defines(item))
                elif isinstance(node, ast.TypeAlias):
                    types.add(node.name.id)
                elif (
                    isinstance(node, ast.Attribute)
                    and isinstance(node.ctx, ast.Store)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "self"
                ):
                    members.add(node.attr)
        return cls(
            package,
            names,
            frozenset(members),
            frozenset(types),
            frozenset(assigned),
        )


def _defines(node: ast.stmt) -> Iterator[str]:
    """The names a statement binds, not counting imports."""
    if isinstance(node, ast.FunctionDef | ast.ClassDef):
        yield node.name
    elif isinstance(node, ast.TypeAlias):
        yield node.name.id
    elif isinstance(node, ast.Assign | ast.AnnAssign):
        for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
            if isinstance(target, ast.Name):
                yield target.id


class _File:
    def __init__(self, name: str, tree: ast.Module, project: _Project, rules: Rules) -> None:
        self.name, self.tree, self.project, self.rules = name, tree, project, rules
        self.found: list[Violation] = []
        self.libraries: dict[str, frozenset[str]] = {}  # the name each one is imported as
        self.imported: set[str] = set()
        self.external: set[str] = set()  # imported from outside the project

    def refuse(self, node: ast.AST, message: str, hint: str = "") -> None:
        self.found.append(Violation(self.name, getattr(node, "lineno", 1), message, hint))

    def violations(self) -> list[Violation]:
        nodes = list(ast.walk(self.tree))
        for node in nodes:
            if isinstance(node, ast.Import):
                self.plain_import(node)
            elif isinstance(node, ast.ImportFrom):
                self.from_import(node)
        roots: set[ast.AST] = set()  # library names used as `library.something`
        inner: set[ast.AST] = set()  # parts of a longer library chain, judged with the whole
        hinted: set[ast.AST] = set()
        for hint in _hints(nodes):
            hinted.update(ast.walk(hint))
            self.hint(hint)

        for node in nodes:
            if not isinstance(node, _SYNTAX):
                self.refuse(node, f"{type(node).__name__} isn't allowed")
            elif isinstance(node, ast.Attribute) and node not in inner:
                self.attribute(node, roots, inner)
            elif isinstance(node, ast.ClassDef) and node.keywords:
                self.refuse(node, "class keywords such as metaclass aren't allowed")
            if isinstance(node, ast.FunctionDef | ast.ClassDef):
                self.binding(node, node.name)
            elif isinstance(node, ast.arg):
                self.binding(node, node.arg)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                self.binding(node, node.name)
        for node in nodes:
            if isinstance(node, ast.Name) and node not in roots:
                self.plain_name(node, node in hinted)
        return self.found

    def hint(self, node: ast.expr) -> None:
        """A type hint may be evaluated, as pydantic does, even from inside quotes. So it may only
        be made of names that can't stand for text of someone's choosing."""
        if isinstance(node, ast.Name):
            known = (
                self.rules.builtins
                | self.rules.annotation_builtins
                | self.external
                | self.project.types
                | self.libraries.keys()
            )
            if node.id not in known or node.id in self.project.assigned:
                self.refuse(node, f"{node.id!r} can't be used as a type hint")
        elif isinstance(node, ast.Constant):
            quoted = self.project.types - self.project.assigned
            if node.value not in (None, Ellipsis) and node.value not in quoted:
                self.refuse(node, "a quoted type hint may only name a class of this project")
        elif isinstance(node, ast.Attribute):
            base: ast.expr = node
            while isinstance(base, ast.Attribute):
                base = base.value
            if not (isinstance(base, ast.Name) and base.id in self.libraries):
                self.refuse(node, "a type hint can't read an attribute")
        elif isinstance(node, ast.Subscript):
            self.hint(node.value)
            self.hint(node.slice)
        elif isinstance(node, ast.Tuple | ast.List):
            for item in node.elts:
                self.hint(item)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            self.hint(node.left)
            self.hint(node.right)
        else:
            self.refuse(node, f"{type(node).__name__} can't be used as a type hint")

    def binding(self, node: ast.AST, name: str) -> None:
        if name.startswith("__") and name != "__init__":
            self.refuse(node, f"{name!r} isn't allowed")
        if name in self.libraries or name in self.imported:
            self.refuse(node, f"{name!r} is already an import")

    def plain_import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name not in self.rules.modules:
                libraries = " and ".join(sorted(self.rules.modules))
                self.refuse(
                    node,
                    f"`import {alias.name}` isn't allowed",
                    f"The libraries you can import are {libraries}.",
                )
                continue
            if alias.asname and alias.asname.startswith("__"):
                self.refuse(node, f"{alias.asname!r} isn't allowed")
            self.libraries[alias.asname or alias.name] = self.rules.modules[alias.name]

    def from_import(self, node: ast.ImportFrom) -> None:
        module, project = node.module or "", self.project
        if node.level == 1:
            own = module
        elif node.level == 0 and module == project.package:
            own = ""
        elif node.level == 0 and module.startswith(project.package + "."):
            own = module.removeprefix(project.package + ".")
        else:
            own = None
        for alias in node.names:
            if own is None:
                allowed = node.level == 0 and alias.name in self.rules.from_imports.get(module, ())
            else:  # a name from one of the project's files, never a module itself
                allowed = alias.name in project.names.get(own, ())
            if not allowed:
                names = self.rules.from_imports.get(module, ()) if own is None else ()
                self.refuse(
                    node,
                    f"importing {alias.name!r} from {'.' * node.level}{module} isn't allowed",
                    f"From there you can import {', '.join(sorted(names))}." if names else "",
                )
            if alias.asname and (own is not None or alias.asname.startswith("__")):
                self.refuse(node, "this import can't be renamed")
            self.imported.add(alias.asname or alias.name)
            if own is None:
                self.external.add(alias.asname or alias.name)

    def attribute(self, node: ast.Attribute, roots: set[ast.AST], inner: set[ast.AST]) -> None:
        parts, base = [node.attr], node.value
        chain: list[ast.AST] = []
        while isinstance(base, ast.Attribute):
            chain.append(base)
            parts.append(base.attr)
            base = base.value
        if isinstance(base, ast.Name) and base.id in self.libraries:
            roots.add(base)
            inner.update(chain)
            path = ".".join(reversed(parts))
            if path not in self.libraries[base.id]:
                near = get_close_matches(path, self.libraries[base.id], 3)
                self.refuse(
                    node,
                    f"`{base.id}.{path}` isn't allowed",
                    f"Close to it: {', '.join(f'{base.id}.{each}' for each in near)}."
                    if near
                    else "",
                )
            elif not isinstance(node.ctx, ast.Load):
                self.refuse(node, f"`{base.id}.{path}` can't be changed")
            return
        allowed = self.rules.members | self.project.members
        if node.attr.startswith("__") or node.attr in NEVER or node.attr not in allowed:
            self.refuse(node, f"`.{node.attr}` isn't allowed")

    def plain_name(self, node: ast.Name, in_hint: bool) -> None:
        name = node.id
        if name.startswith("__"):
            self.refuse(node, f"{name!r} isn't allowed")
        elif name in self.libraries:
            self.refuse(node, f"{name!r} may only be used as `{name}.something`")
        elif isinstance(node.ctx, ast.Store) and name in self.imported:
            self.refuse(node, f"{name!r} is already an import")
        elif (
            hasattr(builtins, name)
            and name not in self.rules.builtins
            and not (in_hint and name in self.rules.annotation_builtins)
            and name not in ("None", "True", "False")
        ):
            self.refuse(node, f"{name!r} isn't allowed", _INSTEAD.get(name, ""))


_INSTEAD = {
    "print": 'To look at a step, call show("name", image), and see it in the Stages tab.',
    "open": "A pipeline gets each image from the app, and can't read or write files.",
}


def _hints(nodes: list[ast.AST]) -> Iterator[ast.expr]:
    """Every expression that is read as a type."""
    for node in nodes:
        if isinstance(node, ast.arg) and node.annotation:
            yield node.annotation
        elif isinstance(node, ast.FunctionDef) and node.returns:
            yield node.returns
        elif isinstance(node, ast.AnnAssign):
            yield node.annotation
        elif isinstance(node, ast.TypeAlias):
            yield node.value
