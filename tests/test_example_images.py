"""The images the examples ship, which the app shows and these tests read: one set for both."""

from pathlib import Path

import numpy as np
import pytest
from tictactoe.generate import Kind, generate

from vision_workbench.app.folders import example_of
from vision_workbench.contracts import Frame
from vision_workbench.images import find_images, read_image
from vision_workbench.runtime import load_pipeline

# What `generate` was given for each tic-tac-toe image. To add one, list it here and save it.
GAMES: dict[str, tuple[int, Kind]] = {
    "game-1.png": (1, "mixed"),
    "game-2.png": (2, "mixed"),
    "game-3.png": (7, "full"),
    "game-4.png": (4, "no board"),
}


def shipped(pipeline: str) -> dict[str, Path]:
    folder = example_of(pipeline)
    assert folder
    return find_images(folder)


def seen(pipeline: str) -> dict[str, list[str | None]]:
    """The labels the pipeline gives on each of its images, in one session."""
    session = load_pipeline(pipeline).open()
    try:
        return {
            name: [
                each.label for each in session.process(Frame(name, read_image(path))).observations
            ]
            for name, path in shipped(pipeline).items()
        }
    finally:
        session.close()


def test_the_games_are_what_the_generator_draws() -> None:
    found = shipped("tictactoe-board")

    assert sorted(found) == sorted(GAMES)
    for name, (seed, kind) in GAMES.items():
        np.testing.assert_array_equal(read_image(found[name]), generate(seed, kind)[0])


def test_the_pieces_on_every_game_are_read() -> None:
    labels = seen("tictactoe-pieces")

    for name, (seed, kind) in GAMES.items():
        truth = generate(seed, kind)[1]
        assert sorted(map(str, labels[name])) == sorted(mark for mark, _ in truth.pieces.values())


@pytest.mark.parametrize(
    ("name", "labels"),
    [
        ("boxes-1.png", ["red", "green", "blue"]),
        ("boxes-2.png", ["blue", None, "red"]),
        ("boxes-3.png", ["green", "green", "red"]),
    ],
)
def test_the_boxes_are_found(name: str, labels: list[str | None]) -> None:
    assert seen("flat-boxes")[name] == labels
