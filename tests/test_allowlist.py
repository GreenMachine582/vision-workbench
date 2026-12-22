"""What the allowlist lets through, and the ways around it that it must refuse."""

from pathlib import Path

import numpy as np
import pytest
from pydantic import BaseModel

from vision_workbench import allowlist
from vision_workbench.app import sample_code

REPO = Path(__file__).resolve().parent.parent
PIPELINE_FILES = ("__init__.py", "board.py", "pieces.py", "pixels.py")


def tictactoe() -> dict[str, str | bytes]:
    source = REPO / "examples" / "tictactoe" / "src" / "tictactoe"
    return {name: (source / name).read_bytes() for name in PIPELINE_FILES}


def refused(source: str | bytes, **others: str) -> list[str]:
    files: dict[str, str | bytes] = {"mine.py": source}
    files |= {f"{name}.py": text for name, text in others.items()}
    return [found.message for found in allowlist.check(files, "pkg")]


def test_the_tictactoe_pipelines_are_allowed() -> None:
    assert allowlist.check(tictactoe(), "tictactoe") == []


@pytest.mark.parametrize(
    "files",
    [
        {"pipeline.py": sample_code.NEW_PIPELINE},
        sample_code.BOARD_FILES,
        sample_code.PIECES_FILES,
    ],
)
def test_the_source_the_app_shows_is_allowed(files: dict[str, str]) -> None:
    assert allowlist.check(dict(files), "tictactoe") == []


@pytest.mark.parametrize(
    "source",
    [
        "import cv2\nimport numpy as np\ndef f(a: np.uint8):\n    return cv2.Canny(a, 1, 2)",
        "from dataclasses import dataclass\n@dataclass\nclass A:\n    x: int = 0",
        "try:\n    raise ValueError('no')\nexcept ValueError as error:\n    pass",
        "class A:\n    def make(self) -> 'A':\n        return A()",
    ],
)
def test_ordinary_code_is_allowed(source: str) -> None:
    assert refused(source) == []


@pytest.mark.parametrize(
    "source",
    [
        # imports
        "import os",
        "import numpy.ctypeslib",
        "from numpy import load",
        "from os import path",
        "from . import missing",
        "from . import mine",
        "from pkg import mine",
        "import numpy as __builtins__",
        "try:\n    pass\nexcept Exception as __builtins__:\n    pass",
        "from .. import mine",
        "from pydantic import BaseModel as __x",
        "import numpy as np\nfrom .mine import np",
        # builtins and dunders
        "open('f')",
        "eval('1')",
        "x = getattr",
        "x = ().__class__",
        "x = __builtins__",
        "def __reduce__(self):\n    pass",
        "def f(type):\n    return type('A', (), {})\nx = type",
        # libraries: only what is listed, and never by another name
        "import numpy as np\nnp.load('f', allow_pickle=True)",
        "import numpy as np\nnp.ctypeslib.ctypes",
        "import numpy as np\nx = np",
        "import numpy as np\nnp.abs = 1",
        "import cv2\ncv2.imread('f')",
        "import cv2\ncv2.imwrite('f', 1)",
        "import cv2\ncv2.VideoCapture(0)",
        "import cv2\ncv2.dnn.readNet('f')",
        # members, even when the file defines the same name
        "import numpy as np\nnp.zeros(1).tofile('f')",
        "def tofile():\n    pass\nx = [].tofile",
        "x = '{0.a}'.format(1)",
        "from pydantic import BaseModel\ndef parse_file():\n    pass\nBaseModel.parse_file('f')",
        # type hints, which pydantic evaluates
        "from pydantic import BaseModel\nclass M(BaseModel):\n    x: \"open('f')\" = 0",
        "from pydantic import BaseModel\ny = 'open(1)'\nclass M(BaseModel):\n    x: y = 0",
        "from pydantic import BaseModel\nclass M(BaseModel):\n    s = 'open(1)'\n    x: M.s = 0",
        "from pydantic import BaseModel\nclass M(BaseModel):\n    x: str('a') = 0",
        "class A:\n    pass\nA = 'open(1)'\ndef f(a: A):\n    pass",
        "class A:\n    pass\ndef f(a: list['A | open(1)']):\n    pass",
        # syntax
        "class A(metaclass=int):\n    pass",
        "def f():\n    global x",
        "def f():\n    yield 1",
        "async def f():\n    pass",
        "(x := 1)",
    ],
)
def test_ways_around_it_are_refused(source: str) -> None:
    assert refused(source), source


def test_text_from_another_file_cannot_be_a_type_hint() -> None:
    hint = "from pydantic import BaseModel\nfrom .other import y\nclass M(BaseModel):\n    x: y = 0"
    assert refused(hint, other="y = 'open(1)'")


def test_a_module_cannot_be_reached_through_another_file() -> None:
    other = "import numpy as np\ndef f():\n    pass"
    assert refused("from .other import np", other=other)
    assert refused("from . import other\nother.f()", other=other)


def test_nothing_arrays_or_models_have_comes_with_a_name_a_project_defines() -> None:
    had = {name for kind in (np.ndarray, BaseModel) for name in dir(kind)}
    listed = allowlist.NEVER | allowlist.Rules().members | {"model_config"}
    assert {name for name in had - listed if not name.startswith("__")} == set()


def test_a_coding_comment_is_read_as_python_reads_it() -> None:
    # In UTF-7, "+AAo-" is a line break: what looks like one comment is a second line.
    assert refused(b"# coding: utf-7\n# +AAo-import os\n")


def test_it_says_where() -> None:
    assert allowlist.check({"a.py": "x = 1\nimport os\n"}, "pkg") == [
        allowlist.Violation("a.py", 2, "`import os` isn't allowed")
    ]


def test_a_syntax_error_is_reported() -> None:
    assert allowlist.check({"a.py": "def (:"}, "pkg")[0].line == 1


def test_a_library_can_be_added() -> None:
    rules = allowlist.Rules(modules={"math": frozenset({"sqrt"})})
    assert allowlist.check({"a.py": "import math\nmath.sqrt(4)"}, "pkg", rules) == []
