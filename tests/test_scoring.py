"""The matching rules, worked by hand."""

from typing import Any

import pytest

from vision_workbench.contracts import Observation, Refusal
from vision_workbench.scoring import (
    Counts,
    FrameReport,
    Item,
    Labels,
    Truth,
    box_overlap,
    count,
    missing_for,
    score_by_box,
    score_by_key,
    score_refused,
    split_report,
)


def scores(items: list[Item]) -> list[tuple[str, str | None]]:
    return [(item.outcome, item.label) for item in items]


def square(left: float, top: float = 0, size: float = 10) -> tuple[tuple[float, float], ...]:
    right, bottom = left + size, top + size
    return ((left, top), (right, top), (right, bottom), (left, bottom))


def seen(key: str, label: str | None, **changes: Any) -> Observation:
    return Observation(key=key, kind="thing", label=label, **changes)


def test_matching_by_key_gives_each_outcome_once() -> None:
    truths = [Truth(key=key, label="X") for key in ("right", "other", "unnamed", "gone")]
    observations = [
        seen("unnamed", None),
        seen("right", "X"),
        seen("other", "O"),
        seen("spare", "O"),
        seen("shrug", None),
    ]

    assert sorted(scores(score_by_key(truths, observations)), key=str) == sorted(
        [
            ("correct", "X"),
            ("wrong", "X"),
            ("abstained", "X"),
            ("missed", "X"),
            ("extra", "O"),
            ("abstained", None),
        ],
        key=str,
    )


@pytest.mark.parametrize(
    ("other", "overlap"),
    [
        (square(0), 1.0),
        (square(5), 50 / 150),
        (square(0, size=5), 25 / 100),
        (square(10), 0.0),
        (square(30, 30), 0.0),
    ],
)
def test_box_overlap_is_intersection_over_union(
    other: tuple[tuple[float, float], ...], overlap: float
) -> None:
    assert box_overlap(square(0), other) == pytest.approx(overlap)


def test_the_threshold_decides_whether_boxes_match() -> None:
    # The two share 8 of the 12 columns they cover, so their overlap is two thirds.
    truths = [Truth(label="X", polygon=square(0))]
    observations = [seen("a", "X", polygon=square(2))]

    assert scores(score_by_box(truths, observations, 0.6)) == [("correct", "X")]
    assert scores(score_by_box(truths, observations, 0.7)) == [("missed", "X"), ("extra", "X")]


def test_the_best_overlap_is_matched_first_and_each_side_once() -> None:
    truths = [Truth(label="X", polygon=square(0)), Truth(label="O", polygon=square(3))]
    # `near` overlaps both truths, the second one better. `far` only reaches the first.
    near, far = seen("near", "O", polygon=square(2)), seen("far", "X", polygon=square(-1))

    assert scores(score_by_box(truths, [near, far])) == [("correct", "X"), ("correct", "O")]
    assert scores(score_by_box(truths, [near])) == [("missed", "X"), ("correct", "O")]


def test_between_equal_overlaps_the_right_label_wins() -> None:
    truths = [Truth(label="X", polygon=square(0))]
    observations = [seen("a", "O", polygon=square(0)), seen("b", "X", polygon=square(0))]

    assert scores(score_by_box(truths, observations)) == [("correct", "X"), ("extra", "O")]


def test_an_observation_without_an_outline_matches_no_box() -> None:
    truths = [Truth(label="X", polygon=square(0))]

    assert scores(score_by_box(truths, [seen("a", "X")])) == [("missed", "X"), ("extra", "X")]


def test_precision_and_recall_leave_abstentions_out() -> None:
    scored = score_by_key(
        [Truth(key=str(i), label="X") for i in range(5)],
        [seen("0", "X"), seen("1", "X"), seen("2", "O"), seen("3", None), seen("9", "X")],
    )
    counts = count(scored)

    assert counts == Counts(correct=2, wrong=1, missed=1, extra=1, abstained=1)
    assert counts.precision == 2 / 4
    assert counts.recall == 2 / 4
    assert Counts(abstained=3).precision is None
    assert Counts(abstained=3).recall is None


def test_a_split_counts_each_label_and_refusals_apart() -> None:
    scored = score_by_key(
        [Truth(key="a", label="X")], [seen("a", "X"), seen("b", "O"), seen("c", None)]
    )
    dark = Refusal(code="dark", detail="")
    refused = score_refused([Truth(label="X"), Truth(label="Z")])
    report = split_report(
        [
            FrameReport(path="1.png", items=tuple(scored)),
            FrameReport(path="2.png", refusal=dark, items=tuple(refused)),
            FrameReport(path="3.png", refusal=dark, items=()),
        ]
    )

    assert (report.frames, report.refused, report.labelled_on_refused) == (3, 2, 2)
    assert report.total == Counts(correct=1, extra=1, abstained=1)
    assert report.labels == {"O": Counts(extra=1), "X": Counts(correct=1)}


def test_labels_say_what_a_way_of_matching_lacks() -> None:
    keyed = Labels(observations=(Truth(key="a", label="X"),))
    boxed = Labels(observations=(Truth(label="X", polygon=square(0)),))

    assert missing_for("key", keyed) is None
    assert missing_for("box", boxed) is None
    assert "polygon" in str(missing_for("box", keyed))
    assert "key" in str(missing_for("key", boxed))
    with pytest.raises(ValueError, match="same key"):
        Labels(observations=(Truth(key="a", label="X"), Truth(key="a", label="O")))
    with pytest.raises(ValueError, match="at least 3 points"):
        Truth(label="X", polygon=((0, 0), (1, 1)))
