"""Pipelines written as functions: what is made from them, and what they are told when wrong."""

from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest

from vision_workbench import allowlist, structure
from vision_workbench.authoring import AuthoringError, wrap
from vision_workbench.contracts import Frame, Pipeline, Result
from vision_workbench.runtime import declared_stages, validate_result

IMPORTS = """\
from vision_workbench.authoring import (
    Found, Image, Memory, Reading, Refuse, Show, bounds, box, foreground, grid, setting
)

"""
IMAGE = np.zeros((20, 30, 3), np.uint8)


def pipeline(tmp_path: Path, code: str) -> Pipeline:
    source = IMPORTS + code
    assert allowlist.check({"mine.py": source}, "mine") == []
    path = tmp_path / "mine.py"
    path.write_text(source, "utf-8")
    module = ModuleType("mine")
    module.__file__ = str(path)
    exec(compile(source, str(path), "exec"), module.__dict__)
    return wrap(module)


def read(made: Pipeline, frame_id: str = "f", pixels: Any = IMAGE) -> Result:
    frame = Frame(frame_id, pixels)
    return validate_result(made, frame, made.open().process(frame))


def fixed(source: str) -> str:
    """`source` with the last fix on offer applied, as the editor's button does it."""
    fix = next(each.fixes for each in structure.check(source, "mine.py") if each.fixes)[-1]
    lines = source.splitlines(keepends=True)
    return "".join([*lines[: fix.first - 1], fix.text, *lines[fix.last :]])


# --- what is made


def test_memory_lasts_for_one_session(tmp_path: Path) -> None:
    made = pipeline(
        tmp_path,
        """
LABELS = ["seen"]
def run(image, memory: Memory):
    memory["count"] = (memory.get("count") or 0) + 1
    return [Found(label="seen", data={"count": memory["count"]})]
""",
    )
    session = made.open()
    counts = [session.process(Frame(f"{n}", IMAGE)).observations[0].data["count"] for n in range(3)]
    assert counts == [1, 2, 3]
    assert read(made).observations[0].data == {"count": 1}


def test_an_image_kept_in_memory_outlives_the_hosts_buffer(tmp_path: Path) -> None:
    made = pipeline(
        tmp_path,
        """
LABELS = ["changed"]
def run(image, memory):
    before = memory.get("image")
    memory["image"] = image
    return [] if before is None or not (before != image).any() else [Found(label="changed")]
""",
    )
    buffer, session = IMAGE.copy(), made.open()
    session.process(Frame("a", buffer))
    buffer[:] = 9
    assert session.process(Frame("b", buffer)).observations


def test_parameters_with_a_value_are_settings(tmp_path: Path) -> None:
    made = pipeline(
        tmp_path,
        """
LABELS = ["n"]
def run(image, size: int = setting(3, low=1, high=9, help="How big"), quick=True):
    return Found(label="n", data={"size": size, "quick": quick})
""",
    )
    schema = made.config_model.model_json_schema()["properties"]
    assert schema["size"] | {"title": ""} == {
        "default": 3,
        "description": "How big",
        "maximum": 9,
        "minimum": 1,
        "title": "",
        "type": "integer",
    }
    assert schema["quick"]["type"] == "boolean"
    with pytest.raises(ValueError):
        made.config_model(size=10)
    config = made.config_model(size=5)
    assert made.open(config).process(Frame("f", IMAGE)).observations[0].data["size"] == 5
    assert read(made).observations[0].data == {"size": 3, "quick": True}


def test_stages_come_from_the_calls_of_show_in_the_order_run_reaches_them(tmp_path: Path) -> None:
    made = pipeline(
        tmp_path,
        """
LABELS = ["a"]
def later(image, show):
    show("second", lambda: image)
def run(image, show: Show):
    show("first", image)
    later(image, show)
    return []
""",
    )
    assert declared_stages(made) == ("first", "second")
    shown: list[str] = []
    session: Any = made.open()
    session.process_stages(Frame("f", IMAGE), lambda name, picture: shown.append(name))
    assert shown == ["first", "second"]


def test_a_picture_is_only_drawn_when_someone_looks(tmp_path: Path) -> None:
    made = pipeline(
        tmp_path,
        """
LABELS = ["a"]
def draw():
    raise ValueError("drawn")
def run(image, show):
    show("drawing", draw)
    return []
""",
    )
    assert read(made).status == "ok"
    session: Any = made.open()
    with pytest.raises(ValueError, match="drawn"):
        session.process_stages(Frame("f", IMAGE), lambda name, picture: None)


def test_refusing_and_abstaining(tmp_path: Path) -> None:
    made = pipeline(
        tmp_path,
        """
LABELS = ["a"]
def run(image):
    if image.max() > 0:
        raise Refuse("bright", "too bright")
    return [Found(label=None), Found(label="a"), Found(label="a")]
""",
    )
    refusal = read(made, pixels=IMAGE + 1).refusal
    assert refusal is not None and refusal.code == "bright"
    assert [each.key for each in read(made).observations] == ["unknown:1", "a:1", "a:2"]


def test_numpy_numbers_are_saved_as_plain_ones(tmp_path: Path) -> None:
    made = pipeline(
        tmp_path,
        """
import numpy as np
LABELS = ["a"]
def run(image):
    sizes = np.array([4, 5])
    return [Found(label="a", outline=box(0, 0, sizes[0], sizes[1]), data={"size": sizes[0]})]
""",
    )
    seen = read(made)
    assert Result.model_validate_json(seen.model_dump_json()) == seen


@pytest.mark.parametrize(
    ("body", "says"),
    [
        ("return None if image.max() < 1 else []", "Return a list of what it found, or []"),
        ("return 3", "run returned an int"),
        ("return ['a']", "item 1 that run returned is a str"),
        ("name = 'b'\n    return [Found(label=name)]", "'b' isn't in LABELS, which has 'a'"),
        ("return [Found(label='a', key='k')] * 2", "two things have the key 'k'"),
        ("return [Found(label='a', score=2)]", "score: Input should be less than"),
        ("return [Found(label='a', outline=[(1, 2)])]", "at least 3"),
        ("return [memory['last']]", "nothing is in memory under 'last' yet"),
        ("show('x', image)\n    show('x', image)\n    return []", "twice for one image"),
    ],
)
def test_a_mistake_while_running_says_what_to_write(tmp_path: Path, body: str, says: str) -> None:
    made = pipeline(tmp_path, f"LABELS = ['a']\ndef run(image, memory, show):\n    {body}\n")
    with pytest.raises((AuthoringError, KeyError)) as raised:
        read(made)
    assert says in str(raised.value)


# --- what is wrong before it runs


GOOD = 'LABELS = ["cell"]\n\n\ndef run(image):\n    return [Found(label="cell")]\n'


def test_a_file_that_makes_its_own_pipeline_is_left_alone() -> None:
    assert structure.check("pipeline = Pipeline()", "mine.py") == []
    assert structure.check(GOOD, "mine.py") == []
    assert structure.check("def (", "mine.py") == []  # the syntax check says so


@pytest.mark.parametrize(
    ("source", "line", "message", "hint"),
    [
        (GOOD.replace('"cell")', '"cel")'), 5, '"cel" isn\'t in LABELS', 'Did you mean "cell"?'),
        (GOOD.replace('["cell"]', "[]"), 1, "plain list of text", "Write each label out"),
        (GOOD.replace('["cell"]', "names()"), 1, "plain list of text", "Write each label out"),
        (GOOD.replace("(image)", "(img)"), 4, "no image parameter", "def run(image: Image)"),
        (GOOD.replace("(image)", "(image, shwo)"), 4, "can't be given 'shwo'", "mean show?"),
        (GOOD.replace("(image)", "(image, size)"), 4, "can't be given 'size'", "size: int = "),
        (GOOD.replace("(image)", "(image, *rest)"), 4, "can't use *", "Name each one"),
        (GOOD.replace("(image)", "(image, show=1)"), 4, "show can't have a value", "just show"),
        (GOOD.replace("return ", "show('a', image)\n    return "), 5, "uses show", "image, show)"),
        (GOOD.replace("    return", "    x ="), 4, "never returns", "return []"),
        (
            GOOD.replace("(image)", "(image, show)").replace("return ", "show(n, 1)\n    return "),
            5,
            "must be plain text",
            "STAGES",
        ),
    ],
)
def test_a_mistake_in_the_structure_says_where_and_what_to_write(
    source: str, line: int, message: str, hint: str
) -> None:
    problems = structure.check(source, "mine.py")
    assert any(p.line == line and message in p.message and hint in p.hint for p in problems), (
        problems
    )


@pytest.mark.parametrize(
    ("source", "after"),
    [
        (GOOD.replace('LABELS = ["cell"]', "import numpy as np"), 'LABELS = ["cell"]'),
        ('"""About it."""', 'LABELS = ["target"]'),
        (GOOD.replace('label="cell"', 'label="dog" if image else "cell"'), '["cell", "dog"]'),
        (GOOD.replace('["cell"]', '[\n    "cell",\n]  ').replace("l=", 'l="dog" if 1 else'), "dog"),
        (GOOD[: GOOD.index("def")], "def run(image):"),
        (GOOD[: GOOD.index("def")].rstrip(), "def run(image):"),
    ],
)
def test_a_fix_puts_it_right(source: str, after: str) -> None:
    done = fixed(source)
    assert after in done
    if "def run" in done:
        assert structure.check(done, "mine.py") == []


def test_a_misspelt_label_can_be_respelt() -> None:
    (problem,) = structure.check(GOOD.replace('"cell")', '"cel")'), "mine.py")
    respell, add = problem.fixes
    assert respell.text == '    return [Found(label="cell")]\n' and (
        respell.first,
        respell.last,
    ) == (5, 5)
    assert add.text == 'LABELS = ["cell", "cel"]\n'


def test_a_fix_never_loses_a_comment() -> None:
    source = 'LABELS = [\n    "cell",  # why\n]\n\ndef run(image):\n    return Found(label="b")\n'
    (problem,) = structure.check(source, "mine.py")
    assert problem.fixes == () and "Add it to LABELS" in problem.hint
