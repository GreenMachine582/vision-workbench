import dataclasses
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from pydantic import BaseModel, ValidationError

from vision_workbench.contracts import Frame, Observation, Refusal, Result, Space

NOW = datetime(2026, 1, 1, tzinfo=UTC)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
TRIANGLE = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))


def pixels() -> Any:
    return np.zeros((2, 3, 3), np.uint8)


def observation(**changes: Any) -> Observation:
    fields: dict[str, Any] = {
        "key": "a",
        "kind": "box",
        "label": "red",
        "score": 0.5,
        "polygon": TRIANGLE,
    }
    return Observation(**{**fields, **changes})


def space(name: str = "frame") -> Space:
    return Space(name=name, to_image=IDENTITY)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"pixels": np.zeros((2, 3, 3), np.float32)}, ValueError),
        ({"pixels": np.zeros((2, 3), np.uint8)}, ValueError),
        ({"pixels": np.zeros((2, 3, 4), np.uint8)}, ValueError),
        ({"pixels": np.zeros((0, 3, 3), np.uint8)}, ValueError),
        ({"pixels": np.zeros((2, 0, 3), np.uint8)}, ValueError),
        ({"pixels": [[[0, 0, 0]]]}, TypeError),
        ({"frame_id": ""}, ValueError),
        ({"captured_at": datetime(2026, 1, 1)}, ValueError),
    ],
)
def test_frame_rejects(changes: dict[str, Any], error: type[Exception]) -> None:
    fields: dict[str, Any] = {"frame_id": "f", "pixels": pixels(), "captured_at": NOW}
    with pytest.raises(error):
        Frame(**{**fields, **changes})


def test_frame_capture_time_may_be_unknown() -> None:
    assert Frame("f", pixels()).captured_at is None


def test_frame_is_frozen_and_its_pixels_are_a_read_only_view() -> None:
    mine = pixels()
    frame = Frame("f", mine, NOW)
    with pytest.raises(dataclasses.FrozenInstanceError):
        frame.frame_id = "g"  # type: ignore[misc]
    with pytest.raises(ValueError, match="read-only"):
        frame.pixels[0, 0, 0] = 1
    assert mine.flags.writeable
    mine[0, 0, 0] = 7
    assert frame.pixels[0, 0, 0] == 7  # a view, not a copy


@pytest.mark.parametrize(
    "make",
    [
        lambda: space(),
        lambda: observation(),
        lambda: Refusal(code="c", detail="d"),
        lambda: Result(frame_id="f", status="ok"),
    ],
)
def test_models_forbid_extra_fields_and_mutation(make: Any) -> None:
    model: BaseModel = make()
    with pytest.raises(ValidationError):
        type(model)(**{**dict(model), "extra": 1})
    with pytest.raises(ValidationError):
        setattr(model, next(iter(type(model).model_fields)), None)


@pytest.mark.parametrize(
    "matrix",
    [
        ((1.0, 2.0, 3.0), (2.0, 4.0, 6.0), (0.0, 0.0, 1.0)),
        ((0.0, 0.0, 0.0),) * 3,
        ((float("nan"), 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        ((float("inf"), 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    ],
)
def test_space_rejects_singular_and_non_finite(matrix: Any) -> None:
    with pytest.raises(ValidationError):
        Space(name="frame", to_image=matrix)


def test_space_needs_a_name() -> None:
    with pytest.raises(ValidationError):
        Space(name="", to_image=IDENTITY)


def test_observation_needs_no_score_or_outline() -> None:
    seen = Observation(key="frame", kind="scene", label="menu")
    assert seen.score is None
    assert seen.polygon == ()


def test_observation_may_abstain_from_a_label() -> None:
    assert observation(label=None).label is None


@pytest.mark.parametrize("score", [-0.01, 1.01])
def test_observation_score_is_a_probability(score: float) -> None:
    with pytest.raises(ValidationError):
        observation(score=score)


@pytest.mark.parametrize("score", [0, 1])
def test_observation_score_bounds_are_allowed(score: float) -> None:
    assert observation(score=score).score == score


@pytest.mark.parametrize("count", [1, 2])
def test_observation_polygon_with_one_or_two_points_is_rejected(count: int) -> None:
    with pytest.raises(ValidationError, match="empty or have at least 3 points"):
        observation(polygon=TRIANGLE[:count])


@pytest.mark.parametrize("polygon", [(), TRIANGLE])
def test_observation_polygon_may_be_empty_or_an_outline(polygon: Any) -> None:
    assert observation(polygon=polygon).polygon == polygon


@pytest.mark.parametrize(
    ("status", "refusal"), [("refused", None), ("ok", Refusal(code="c", detail="d"))]
)
def test_result_refusal_rule(status: str, refusal: Refusal | None) -> None:
    with pytest.raises(ValidationError, match="refusal"):
        Result(frame_id="f", status=status, refusal=refusal)  # type: ignore[arg-type]


def test_result_accepts_matching_refusal() -> None:
    assert Result(frame_id="f", status="refused", refusal=Refusal(code="c", detail="d"))
    assert Result(frame_id="f", status="ok")


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"observations": (observation(), observation())}, "repeated observation key: a"),
        ({"spaces": (space("p"), space("p"))}, "repeated space name: p"),
    ],
)
def test_result_names_must_be_unique(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Result(frame_id="f", status="ok", **fields)
