from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from pydantic import BaseModel

from vision_workbench import runtime
from vision_workbench.contracts import Frame, Observation, Result
from vision_workbench.runtime import (
    DuplicatePipelineError,
    InvalidPipelineError,
    InvalidResultError,
    UnknownPipelineError,
    UnsupportedContractError,
    discover,
    load_pipeline,
    validate_result,
)

FRAME = Frame("f", np.zeros((2, 2, 3), np.uint8), datetime(2026, 1, 1, tzinfo=UTC))


class Data(BaseModel):
    n: int


class Config(BaseModel):
    pass


class Good:
    contract = 0
    labels: Collection[str] = ("red",)
    data_model = Data
    config_model = Config

    def open(self, config: Any = None) -> Any:
        raise NotImplementedError


class FakeDist:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeEntryPoint:
    def __init__(self, name: str, loaded: Any, value: str = "pkg:pipeline", dist: str = "pkg"):
        self.name = name
        self.value = value
        self.dist = FakeDist(dist)
        self._loaded = loaded

    def load(self) -> Any:
        if isinstance(self._loaded, BaseException):
            raise self._loaded
        return self._loaded


def install(monkeypatch: pytest.MonkeyPatch, *entries: FakeEntryPoint) -> None:
    def fake(*, group: str) -> list[FakeEntryPoint]:
        assert group == "vision.pipelines"
        return list(entries)

    monkeypatch.setattr(runtime, "entry_points", fake)


def test_discover_groups_by_name_without_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    boom = FakeEntryPoint("b", RuntimeError("must not load"))
    install(
        monkeypatch, boom, FakeEntryPoint("a", Good(), "x:a"), FakeEntryPoint("a", Good(), "y:a")
    )
    found = discover()
    assert list(found) == ["a", "b"]
    assert [e.value for e in found["a"]] == ["x:a", "y:a"]


def test_load_returns_the_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    pipeline = Good()
    install(monkeypatch, FakeEntryPoint("a", pipeline))
    assert load_pipeline("a") is pipeline


def test_unknown_lists_what_is_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEntryPoint("a", Good()), FakeEntryPoint("b", Good()))
    with pytest.raises(UnknownPipelineError, match=r"'zzz'; installed: a, b"):
        load_pipeline("zzz")


def test_unknown_with_nothing_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch)
    with pytest.raises(UnknownPipelineError, match="installed: none"):
        load_pipeline("a")


def test_duplicate_names_both_sources_and_spares_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = Good()
    install(
        monkeypatch,
        FakeEntryPoint("dup", Good(), "p1:x", "one"),
        FakeEntryPoint("dup", Good(), "p2:x", "two"),
        FakeEntryPoint("fine", other),
    )
    with pytest.raises(DuplicatePipelineError, match=r"2 pipelines.*p1:x from one.*p2:x from two"):
        load_pipeline("dup")
    assert load_pipeline("fine") is other


def test_import_error_is_reported_with_its_cause(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEntryPoint("a", ImportError("no module named zed")))
    with pytest.raises(
        InvalidPipelineError, match="failed to load: ImportError: no module named zed"
    ):
        load_pipeline("a")


def test_a_class_is_not_an_instance(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEntryPoint("a", Good))
    with pytest.raises(InvalidPipelineError, match="names the class Good"):
        load_pipeline("a")


def test_wrong_contract_beats_missing_members(monkeypatch: pytest.MonkeyPatch) -> None:
    class Future:
        contract = 7

    install(monkeypatch, FakeEntryPoint("a", Future()))
    with pytest.raises(UnsupportedContractError, match="needs contract 7; this runtime supports 0"):
        load_pipeline("a")


class NoContract(Good):
    contract = None  # type: ignore[assignment]


class BoolContract(Good):
    contract = True


class StrLabels(Good):
    labels = "red"


class IntLabels(Good):
    labels = [1]  # type: ignore[list-item]


class EmptyLabel(Good):
    labels = ["red", ""]


class NotLabels(Good):
    labels = None  # type: ignore[assignment]


class StagesAsText(Good):
    stages = "ab"


class RepeatedStage(Good):
    stages = ("a", "a")


class BadData(Good):
    data_model = dict  # type: ignore[assignment]


class BadConfig(Good):
    config_model = Config()  # type: ignore[assignment]


class NoOpen(Good):
    open = None  # type: ignore[assignment]


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (NoContract, "no integer `contract`"),
        (StagesAsText, "`stages` must be"),
        (RepeatedStage, "`stages` must be"),
        (BoolContract, "no integer `contract`"),
        (StrLabels, "`labels` must be a collection of non-empty strings"),
        (IntLabels, "`labels` must be a collection of non-empty strings"),
        (EmptyLabel, "`labels` must be a collection of non-empty strings"),
        (NotLabels, "`labels` must be a collection of non-empty strings"),
        (BadData, "`data_model` must be a pydantic model class"),
        (BadConfig, "`config_model` must be a pydantic model class"),
        (NoOpen, "no `open` method"),
    ],
)
def test_every_bad_member_is_named(
    monkeypatch: pytest.MonkeyPatch, bad: type[Good], message: str
) -> None:
    install(monkeypatch, FakeEntryPoint("a", bad()))
    with pytest.raises(InvalidPipelineError, match=message):
        load_pipeline("a")


def result(**changes: Any) -> Result:
    seen = Observation(
        key="o", kind="k", label="red", score=1, polygon=((0, 0), (1, 0), (0, 1)), data={"n": 1}
    )
    fields: dict[str, Any] = {"frame_id": "f", "status": "ok", "observations": (seen,)}
    return Result(**{**fields, **changes})


def observation(**changes: Any) -> Observation:
    fields: dict[str, Any] = {
        "key": "o",
        "kind": "k",
        "label": "red",
        "score": 1,
        "polygon": ((0, 0), (1, 0), (0, 1)),
        "data": {"n": 1},
    }
    return Observation(**{**fields, **changes})


def test_valid_result_is_returned() -> None:
    ok = result()
    assert validate_result(Good(), FRAME, ok) is ok


def test_abstaining_label_is_valid() -> None:
    ok = result(observations=(observation(label=None),))
    assert validate_result(Good(), FRAME, ok) is ok


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ("text", "process returned str, not a Result"),
        (result(frame_id="other"), "result is for frame 'other', not 'f'"),
        (result(observations=(observation(label="pink"),)), "'o': undeclared label 'pink'"),
        (result(observations=(observation(data={"n": "x"}),)), "'o': data doesn't match Data"),
        (result(observations=(observation(data={}),)), "'o': data doesn't match Data"),
    ],
)
def test_invalid_results(bad: object, message: str) -> None:
    with pytest.raises(InvalidResultError, match=message):
        validate_result(Good(), FRAME, bad)
