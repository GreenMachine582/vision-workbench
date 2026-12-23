"""The two tictactoe pipelines against the generator's truth, together and on their own."""

import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from math import dist
from pathlib import Path
from typing import Any, get_args

import numpy as np
import pytest
from consumer_env import REPO
from guide import FILE_BLOCK
from numpy.typing import NDArray
from PIL import Image
from tictactoe_images import Box, Kind, Truth, generate

from vision_workbench import cli
from vision_workbench.contracts import Frame, Observation, Result
from vision_workbench.runtime import declared_stages, discover, load_pipeline, validate_result
from vision_workbench.worker import Worker

README = REPO / "examples" / "tictactoe" / "README.md"
KINDS: tuple[Kind, ...] = get_args(Kind.__value__)
SEEDS = range(40)


def read(name: str, pixels: NDArray[np.uint8]) -> Result:
    pipeline, frame = load_pipeline(name), Frame("f", pixels)
    return validate_result(pipeline, frame, pipeline.open().process(frame))


def seen_at(seen: Sequence[Observation], box: Box) -> Observation:
    """The observation whose outline starts nearest to the box."""
    return min(seen, key=lambda o: dist(o.polygon[0], box[:2]))


def rows(truth: Truth) -> list[str] | None:
    if truth.board is None:
        return None
    return [
        "".join(
            truth.pieces[row, column][0] if (row, column) in truth.pieces else "."
            for column in range(3)
        )
        for row in range(3)
    ]


@pytest.fixture(scope="module")
def position() -> Callable[[Result, Result], list[str] | None]:
    """The function that the example's README shows."""
    code = dict(FILE_BLOCK.findall(README.read_text(encoding="utf-8")))["position.py"]
    names: dict[str, Any] = {"__name__": "position"}
    exec(compile(code, "position.py", "exec"), names)
    found: Callable[[Result, Result], list[str] | None] = names["position"]
    return found


# --- the generator


def test_a_seed_always_gives_the_same_image_and_truth() -> None:
    for kind in KINDS:
        (first, truth), (again, same) = generate(7, kind), generate(7, kind)
        assert (first == again).all() and truth == same
    assert generate(7)[0].shape != generate(8)[0].shape


def test_each_kind_holds_what_it_says() -> None:
    for seed in SEEDS:
        assert len(generate(seed, "full")[1].pieces) == 9
        assert generate(seed, "empty")[1].pieces == {}
        truth = generate(seed, "no board")[1]
        assert truth.board is None and truth.cells == {}
    assert any(generate(seed, "no board")[1].pieces for seed in SEEDS)


# --- against the truth


@pytest.mark.parametrize("kind", KINDS)
def test_both_pipelines_together_rebuild_the_position(
    kind: Kind, position: Callable[[Result, Result], list[str] | None]
) -> None:
    for seed in SEEDS:
        pixels, truth = generate(seed, kind)
        found = position(read("tictactoe-board", pixels), read("tictactoe-pieces", pixels))
        assert found == rows(truth), f"seed {seed}"


def test_the_board_and_its_cells_are_where_they_were_drawn() -> None:
    for seed in SEEDS:
        pixels, truth = generate(seed)
        result = read("tictactoe-board", pixels)
        assert truth.board is not None
        left, top, right, bottom = truth.board
        (space,) = result.spaces
        assert space.name == "board"
        corners = np.array(space.to_image) @ np.array([[0, 0, 1], [3, 3, 1]]).T
        assert np.abs(corners[:2].T - [[left, top], [right, bottom]]).max() <= 2
        assert [o.key for o in result.observations] == [f"cell:{r},{c}" for r, c in truth.cells]
        for seen, (x0, y0, x1, y1) in zip(result.observations, truth.cells.values(), strict=True):
            assert np.array(seen.polygon) == pytest.approx(
                np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), abs=2
            )


def test_a_board_smaller_than_min_side_is_refused() -> None:
    pixels, truth = generate(1)
    assert truth.board is not None
    side = truth.board[2] - truth.board[0]
    pipeline = load_pipeline("tictactoe-board")

    def status(min_side: int) -> str:
        session = pipeline.open(pipeline.config_model(min_side=min_side))
        return session.process(Frame("f", pixels)).status

    assert (status(int(side) - 5), status(int(side) + 5)) == ("ok", "refused")


def test_pieces_are_found_and_outlined_without_a_board() -> None:
    for seed in SEEDS:
        pixels, truth = generate(seed, "no board")
        seen = read("tictactoe-pieces", pixels).observations
        assert len(seen) == len(truth.pieces)
        for mark, box in truth.pieces.values():
            corners = np.array([*seen_at(seen, box).polygon[0], *seen_at(seen, box).polygon[2]])
            assert np.abs(corners - box).max() <= 2
            assert seen_at(seen, box).label == mark


# --- refusing and abstaining


@pytest.mark.parametrize("shape", ["square", "disc", "triangle"])
def test_a_shape_that_is_neither_gets_no_label(
    shape: str, position: Callable[[Result, Result], list[str] | None]
) -> None:
    pixels, truth = generate(5, "empty")
    x0, y0, x1, y1 = (int(value) for value in truth.cells[1, 2])
    size = (x1 - x0) // 2
    v, u = np.indices((size, size)) / (size - 1) * 2 - 1
    inside = {"square": v < 2, "disc": np.hypot(u, v) <= 1, "triangle": np.abs(u) <= (v + 1) / 2}
    patch = pixels[y0 + size // 2 :, x0 + size // 2 :][:size, :size]
    patch[inside[shape]] = 255 - pixels[0, 0] // 128 * 255  # black or white, whichever stands out
    result = read("tictactoe-pieces", pixels)
    assert [o.label for o in result.observations] == [None]
    assert position(read("tictactoe-board", pixels), result) == ["...", "..?", "..."]


@pytest.mark.parametrize("name", ["tictactoe-board", "tictactoe-pieces"])
def test_an_image_without_a_plain_border_is_refused(name: str) -> None:
    noise = np.random.default_rng(1).integers(0, 256, (60, 80, 3), np.uint8)
    refusal = read(name, noise).refusal
    assert refusal is not None and refusal.code == "no_background"


# --- as pipelines


def test_one_wheel_offers_both_pipelines() -> None:
    entries = [discover()[name] for name in ("tictactoe-board", "tictactoe-pieces")]
    assert [[e.dist.name for e in found if e.dist] for found in entries] == [["tictactoe"]] * 2


@pytest.mark.parametrize(
    ("module", "others"),
    [("board", {"pieces"}), ("pieces", {"board"})],
)
def test_neither_pipeline_loads_the_other(module: str, others: set[str]) -> None:
    code = f"import sys, tictactoe.{module}; print(*sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = set(done.stdout.split())
    assert f"tictactoe.{module}" in loaded
    assert not loaded & {f"tictactoe.{other}" for other in others}


@pytest.mark.parametrize("name", ["tictactoe-board", "tictactoe-pieces"])
def test_the_order_of_images_makes_no_difference(name: str) -> None:
    frames = [
        Frame(f"{seed}-{kind}", generate(seed, kind)[0]) for seed in range(5) for kind in KINDS
    ]

    def results(order: list[Frame]) -> dict[str, Result]:
        session = load_pipeline(name).open()
        return {frame.frame_id: session.process(frame) for frame in order}

    assert results(frames) == results(frames[::-1])


@pytest.mark.parametrize("name", ["tictactoe-board", "tictactoe-pieces"])
def test_both_pass_validate_and_run_on_image_files(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["validate", name]) == 0
    frames, out = tmp_path / "frames", tmp_path / "out"
    frames.mkdir()
    for kind in KINDS:
        Image.fromarray(generate(2, kind)[0]).save(frames / f"{kind}.png")
    assert cli.main(["run", name, str(frames), str(out), "--overlays"]) == 0
    refused = {
        kind: json.loads((out / f"{kind}.png.json").read_text(encoding="utf-8"))["status"]
        == "refused"
        for kind in KINDS
    }
    assert refused == {kind: name == "tictactoe-board" and kind == "no board" for kind in KINDS}
    assert len(list(out.glob("*.overlay.png"))) == len(KINDS)


def test_the_readmes_program_prints_what_it_says(tmp_path: Path) -> None:
    text = README.read_text(encoding="utf-8")
    script = tmp_path / "position.py"
    script.write_text(dict(FILE_BLOCK.findall(text))["position.py"], encoding="utf-8")
    done = subprocess.run([sys.executable, script], capture_output=True, text=True, check=True)
    assert f"```text\n{done.stdout}```" in text


@pytest.mark.parametrize("name", ["tictactoe-board", "tictactoe-pieces"])
def test_showing_the_stages_changes_nothing_in_the_result(name: str) -> None:
    pipeline = load_pipeline(name)
    frame = Frame("f", generate(1)[0])
    with Worker(name, checked=True) as worker:
        result, images = worker.process_stages(frame)

    assert result == pipeline.open().process(frame)
    assert tuple(image.name for image in images) == declared_stages(pipeline)
    assert all(image.pixels.any() for image in images)
