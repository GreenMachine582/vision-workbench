"""The pictures of `vision run --overlays`, on synthetic frames."""

import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from vision_workbench import cli, overlay
from vision_workbench.colors import label_colors
from vision_workbench.contracts import Frame, Observation, Refusal, Result
from vision_workbench.overlay import draw_overlay

GREY = 90
LABELS = ("cat", "dog")


def frame(width: int = 600, height: int = 100) -> Frame:
    return Frame("f", np.full((height, width, 3), GREY, np.uint8))


def box(key: str, left: float, top: float, size: float, **changes: Any) -> Observation:
    right, bottom = left + size, top + size
    fields: dict[str, Any] = {
        "key": key,
        "kind": "box",
        "label": "cat",
        "polygon": ((left, top), (right, top), (right, bottom), (left, bottom)),
    }
    return Observation(**{**fields, **changes})


def result(*observations: Observation, **changes: Any) -> Result:
    return Result(**{"frame_id": "f", "status": "ok", "observations": observations, **changes})


def draw(*observations: Observation, on: Frame | None = None) -> np.ndarray[Any, Any]:
    return np.asarray(draw_overlay(on or frame(), result(*observations), LABELS))


@pytest.fixture
def panel(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The text of the panel's rows, as they are drawn."""
    rows: list[str] = []
    original = overlay._panel

    def spy(*args: Any) -> Any:
        for row in original(*args):
            rows.append(row[0])
            yield row

    monkeypatch.setattr(overlay, "_panel", spy)
    return rows


def test_an_outline_is_drawn_just_inside_and_the_rest_is_untouched() -> None:
    drawn = draw(box("a", 10, 20, 12))[:100, :600]
    cat = label_colors(LABELS)["cat"]
    for x, y in ((11, 21), (21, 21), (21, 31), (11, 31), (16, 21)):
        assert tuple(drawn[y, x]) == cat
    drawn = drawn.copy()
    drawn[21:32, 11:22] = GREY
    assert (drawn == GREY).all()


@pytest.mark.parametrize("size", [6, 20, 40])
@pytest.mark.parametrize("backwards", [False, True])
def test_touching_neighbours_keep_all_four_sides(size: int, backwards: bool) -> None:
    cells = [
        box(f"{row}-{column}", 10 + column * size, 10 + row * size, size, label=label)
        for row, labels in enumerate((("cat", "dog", "cat"), ("dog", "cat", "dog")))
        for column, label in enumerate(labels)
    ]
    if backwards:  # corners listed anticlockwise
        cells = [seen.model_copy(update={"polygon": seen.polygon[::-1]}) for seen in cells]
    drawn = draw(*cells)
    colors = label_colors(LABELS)
    for seen in cells:
        left, top = (int(min(values)) for values in zip(*seen.polygon, strict=True))
        inside = drawn[top : top + size + 1, left : left + size + 1]
        assert seen.label is not None
        own = (inside == colors[seen.label]).all(axis=2)
        middle, half = size // 2, size // 2
        assert own[:half, middle].any() and own[-half:, middle].any()
        assert own[middle, :half].any() and own[middle, -half:].any()


def test_an_inset_never_leaves_a_thin_or_sharp_shape() -> None:
    sliver = [(0.0, 0.0), (100.0, 0.0), (100.0, 1.0), (0.0, 1.0)]
    assert all(0 < y < 1 for _, y in overlay._inset(sliver, 1.5))
    spike = [(0.0, 0.0), (100.0, 5.0), (0.0, 10.0)]
    assert all(0 < x < 100 and 0 < y < 10 for x, y in overlay._inset(spike, 1.5))
    flat = [(0.0, 0.0), (5.0, 5.0), (9.0, 9.0)]
    assert overlay._inset(flat, 1.5) == flat


def test_colours_depend_only_on_the_pipelines_labels() -> None:
    labels = [f"label-{n}" for n in range(24)]
    colors = label_colors(labels)
    assert colors == label_colors(set(reversed(labels)))
    assert len(set(colors.values())) == 24
    assert overlay.WHITE not in colors.values()


def test_an_abstention_is_dashed_in_black_and_white() -> None:
    drawn = draw(box("a", 10, 20, 12, label=None))
    top = {tuple(int(v) for v in pixel) for pixel in drawn[21, 11:22]}
    assert top == {overlay.BLACK, overlay.WHITE}


def test_text_is_written_only_where_it_fits(panel: list[str]) -> None:
    blank = draw(box("a", 10, 10, 60, label="cat"))[13:68, 13:68]
    assert (blank == 255).any(axis=2).any()
    small = draw(box("a", 10, 10, 12), box("b", 30, 10, 12, score=0.5))
    assert (small[12:21, 12:21] == GREY).all()
    assert "no room for all the text: 2 (it is in the JSON result)" in panel


def test_text_never_hides_most_of_an_outline(panel: list[str]) -> None:
    # A flat diamond: the text would fit its bounding box, but cover most of what is inside.
    diamond = ((20, 30), (40, 40), (20, 50), (0, 40))
    drawn = draw(box("a", 0, 0, 1, polygon=diamond))
    assert (drawn[36:45, 13:28] == GREY).all()
    assert "no room for all the text: 1 (it is in the JSON result)" in panel


def test_a_dropped_score_is_counted(panel: list[str]) -> None:
    draw(box("a", 10, 10, 36, score=0.5))
    assert "no room for all the text: 1 (it is in the JSON result)" in panel


def test_the_score_is_dropped_before_the_label() -> None:
    seen = box("a", 0, 0, 10, score=0.914)
    assert overlay._texts(seen) == ["cat 0.91", "cat"]
    assert overlay._texts(box("a", 0, 0, 10, label=None)) == ["?"]


def test_the_panel_accounts_for_everything(panel: list[str]) -> None:
    unplaced = [box(f"n{n}", 0, 0, 1, polygon=(), label="dog", score=0.5) for n in range(42)]
    draw(box("a", 10, 10, 60), box("b", 700, 10, 60), box("c", 80, 10, 60, label=None), *unplaced)
    assert panel[:6] == [
        "f: ok, 45 seen",
        "cat: 2",
        "dog: 42",
        "abstained (dashed): 1",
        "outside the picture, not drawn: 1",
        "no outline: 42",
    ]
    assert panel[6] == "  n0 = dog 0.50"
    assert panel[-1] == "  and 2 more, in the JSON result"
    assert len(panel) == 6 + 40 + 1


def test_a_refused_frame_shows_its_code_and_wraps_the_detail(panel: list[str]) -> None:
    refusal = Refusal(code="too_dark", detail="no light\nat all 猫 " + "x" * 300)
    refused = result(status="refused", refusal=refusal)
    picture = draw_overlay(frame(50, 20), refused, LABELS)
    text = "".join(panel[1:])
    assert text.startswith("REFUSED too_dark: no light\\nat all \\u732b")
    assert text.count("x") == 300
    assert len(panel) > 2
    assert picture.width == 480
    panel_pixels = np.asarray(picture)[20:]
    assert (panel_pixels[:, -8:] == overlay._PANEL).all()  # nothing runs off the edge


def test_a_wild_polygon_is_survivable() -> None:
    wild = box("a", 0, 0, 1, polygon=((-1e300, -1e300), (1e300, 10), (10, 1e300)), label=None)
    line = box("b", 10, 10, 0)
    assert draw(wild, line).shape[1] == 600


def test_a_thousand_small_cells_are_all_drawn_quickly(panel: list[str]) -> None:
    cells = [
        box(f"{row}-{column}", column * 30 + 5, row * 30 + 5, 20, label=LABELS[column % 2])
        for row in range(28)
        for column in range(40)
    ]
    started = time.perf_counter()
    drawn = draw(*cells, on=frame(1210, 850))
    assert time.perf_counter() - started < 5
    colors = label_colors(LABELS)
    for index, cell in enumerate(cells):
        x, y = cell.polygon[0]
        assert tuple(drawn[int(y) + 1, int(x) + 1]) == colors[LABELS[index % 40 % 2]]
    assert "cat: 560" in panel


# --- through the command


class Corner:
    """Outlines the top-left quarter of what it is given."""

    contract = 0
    labels = LABELS
    data_model = config_model = Observation

    def open(self, config: Any = None) -> "Corner":
        return self

    def process(self, frame: Frame) -> Result:
        height, width = frame.pixels.shape[:2]
        w, h = width // 2, height // 2
        polygon = ((0, 0), (w, 0), (w, h), (0, h))
        seen = Observation(key="a", kind="k", label="cat", polygon=polygon, data=DATA)
        return Result(frame_id=frame.frame_id, status="ok", observations=(seen,))

    def close(self) -> None:
        pass


DATA = {"key": "a", "kind": "k", "label": None}


def test_the_option_writes_pictures_and_clears_stale_ones(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "load_pipeline", lambda name: Corner())
    frames, out = tmp_path / "frames", tmp_path / "out"
    (frames / "a").mkdir(parents=True)
    # Two names that would collide if a picture were named after the stem.
    Image.new("RGB", (40, 20), (9, 9, 9)).save(frames / "a" / "cat.png")
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (40, 20), (9, 9, 9)).save(frames / "a" / "cat.jpg", exif=exif)

    def written() -> list[str]:
        return sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())

    results = ["a/cat.jpg.json", "a/cat.png.json"]
    assert cli.main(["run", "p", str(frames), str(out)]) == 0
    plain = capsys.readouterr().out
    assert written() == results
    before = [(out / name).read_bytes() for name in results]

    assert cli.main(["run", "p", str(frames), str(out), "--overlays"]) == 0
    assert capsys.readouterr().out == plain
    assert written() == sorted([*results, "a/cat.jpg.overlay.png", "a/cat.png.overlay.png"])
    assert [(out / name).read_bytes() for name in results] == before

    # The photo is stored lying down. The outline must follow the upright pixels: 20 wide, 40 high.
    with Image.open(out / "a" / "cat.jpg.overlay.png") as picture:
        drawn = np.asarray(picture)
    cat = label_colors(LABELS)["cat"]
    assert tuple(drawn[19, 5]) == tuple(drawn[10, 9]) == cat
    assert drawn[30, 15].max() < 20  # the photo itself, not the panel

    # Without the option, a picture from the last run would no longer match its result.
    assert cli.main(["run", "p", str(frames), str(out)]) == 0
    assert written() == results
