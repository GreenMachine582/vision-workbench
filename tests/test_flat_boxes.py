from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from flat_boxes.pipeline import BoxConfig, BoxData, FlatBoxes, pipeline
from numpy.typing import NDArray
from pydantic import ValidationError

from vision_workbench.contracts import Frame, Result
from vision_workbench.runtime import load_pipeline, validate_result

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
GREY = (90, 90, 90)


def image(*boxes: tuple[tuple[int, int, int], int, int, int, int], size: int = 40) -> Any:
    """A white image with boxes given as (colour, top, left, bottom, right)."""
    pixels = np.full((size, size, 3), 255, np.uint8)
    for color, top, left, bottom, right in boxes:
        pixels[top:bottom, left:right] = color
    return pixels


def frame(pixels: NDArray[np.uint8], frame_id: str = "f") -> Frame:
    return Frame(frame_id, pixels, datetime(2026, 1, 1, tzinfo=UTC))


def run(pixels: NDArray[np.uint8], config: BoxConfig | None = None) -> Result:
    session = pipeline.open(config)
    try:
        return session.process(frame(pixels))
    finally:
        session.close()


@pytest.mark.parametrize(("color", "label"), [(RED, "red"), (GREEN, "green"), (BLUE, "blue")])
def test_a_box_gets_its_colour_label(color: tuple[int, int, int], label: str) -> None:
    result = run(image((color, 5, 10, 15, 30)))
    assert result.status == "ok"
    (seen,) = result.observations
    assert (seen.key, seen.kind, seen.label, seen.score) == ("box-0", "box", label, 1.0)
    assert seen.polygon == ((10, 5), (30, 5), (30, 15), (10, 15))
    assert BoxData.model_validate(seen.data) == BoxData(color=color, width=20, height=10)


def test_other_colours_abstain() -> None:
    (seen,) = run(image((GREY, 5, 5, 15, 15))).observations
    assert seen.label is None


def test_score_is_the_share_of_the_bounding_box_filled() -> None:
    pixels = image((RED, 2, 2, 12, 12), (BLUE, 4, 4, 7, 7))  # a hole of 9 pixels in 100
    reds = [o for o in run(pixels).observations if o.label == "red"]
    assert [o.score for o in reds] == [pytest.approx(0.91)]


def test_boxes_are_keyed_in_reading_order() -> None:
    result = run(image((RED, 20, 2, 25, 8), (GREEN, 2, 30, 8, 38), (BLUE, 2, 2, 8, 8)))
    assert [(o.key, o.label) for o in result.observations] == [
        ("box-0", "blue"),
        ("box-1", "green"),
        ("box-2", "red"),
    ]


def test_same_coloured_boxes_are_separate() -> None:
    result = run(image((RED, 2, 2, 10, 10), (RED, 2, 20, 10, 30), (RED, 25, 2, 35, 12)))
    assert [o.polygon[0] for o in result.observations] == [(2, 2), (20, 2), (2, 25)]


def test_diagonal_same_coloured_boxes_are_separate() -> None:
    result = run(image((RED, 2, 2, 10, 10), (RED, 15, 15, 25, 25)))
    assert len(result.observations) == 2


def test_min_area_drops_small_boxes() -> None:
    pixels = image((RED, 1, 1, 4, 4), (GREEN, 10, 10, 20, 20))
    assert len(run(pixels, BoxConfig(min_area=10)).observations) == 1
    assert len(run(pixels, BoxConfig(min_area=9)).observations) == 2


def test_config_rejects_a_zero_min_area() -> None:
    with pytest.raises(ValidationError):
        BoxConfig(min_area=0)


def test_blank_frame_is_ok_with_the_frame_space() -> None:
    result = run(image(size=20))
    assert result.status == "ok"
    assert result.observations == ()
    (space,) = result.spaces
    assert space.name == "frame"
    assert space.to_image == ((20, 0, 0), (0, 20, 0), (0, 0, 1))


def test_space_uses_width_and_height() -> None:
    (space,) = run(np.full((10, 30, 3), 255, np.uint8)).spaces
    assert space.to_image == ((30, 0, 0), (0, 10, 0), (0, 0, 1))


def test_refuses_without_a_uniform_border_and_stays_uncalibrated() -> None:
    session = pipeline.open()
    crossing = image((RED, 0, 0, 10, 10))
    first = session.process(frame(crossing))
    assert first.status == "refused"
    assert first.refusal is not None
    assert first.refusal.code == "no_background"
    second = session.process(frame(image((RED, 10, 10, 20, 20))))
    assert second.status == "ok"
    assert len(second.observations) == 1


@pytest.mark.parametrize(("extra_colors", "code"), [(63, None), (64, "not_flat")])
def test_more_than_64_colours_is_not_flat(extra_colors: int, code: str | None) -> None:
    pixels = image()
    for index in range(extra_colors):  # plus the white background
        pixels[1 + index // 30, 1 + index % 30] = (index, 1, 1)
    result = run(pixels)
    assert (result.refusal.code if result.refusal else None) == code


def test_background_is_calibrated_by_the_first_frame_and_kept() -> None:
    session = pipeline.open()
    assert session.process(frame(image(size=30))).observations == ()
    # The border is now covered by a box, so only the remembered white says what is background.
    covered = image((RED, 0, 0, 30, 30))
    covered[10:20, 10:20] = 255
    result = session.process(frame(covered))
    assert [o.label for o in result.observations] == ["red"]


def test_a_new_session_calibrates_again() -> None:
    first, second = pipeline.open(), pipeline.open()
    first.process(frame(image(size=30)))
    covered = image((RED, 0, 0, 30, 30))
    assert first.process(frame(covered)).status == "ok"
    assert second.process(frame(covered)).refusal is not None


def test_process_after_close_raises() -> None:
    session = pipeline.open()
    session.close()
    with pytest.raises(RuntimeError, match="closed"):
        session.process(frame(image()))


def test_the_installed_entry_point_loads_and_validates() -> None:
    loaded = load_pipeline("flat-boxes")
    assert isinstance(loaded, FlatBoxes)
    pixels = image((RED, 5, 5, 15, 15), (GREY, 20, 20, 30, 30))
    session = loaded.open()
    sent = frame(pixels, "check")
    validated = validate_result(loaded, sent, session.process(sent))
    assert len(validated.observations) == 2
