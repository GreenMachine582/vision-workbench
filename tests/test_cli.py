from typing import Any

import pytest
from pydantic import BaseModel

from vision_workbench import cli, runtime
from vision_workbench.contracts import Frame, Observation, Refusal, Result
from vision_workbench.runtime import UnknownPipelineError


class Data(BaseModel):
    pass


class FakeSession:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome
        self.closed = False

    def process(self, frame: Frame) -> Any:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        if callable(self.outcome):
            return self.outcome(frame)
        return self.outcome

    def close(self) -> None:
        self.closed = True


class FakePipeline:
    contract = 0
    labels = ("red",)
    data_model = Data
    config_model = Data

    def __init__(self, outcome: Any) -> None:
        self.session = FakeSession(outcome)

    def open(self, config: Any = None) -> FakeSession:
        return self.session


def use(monkeypatch: pytest.MonkeyPatch, pipeline: Any) -> None:
    def load(name: str) -> Any:
        if isinstance(pipeline, BaseException):
            raise pipeline
        return pipeline

    monkeypatch.setattr(cli, "load_pipeline", load)


def ok(frame: Frame) -> Result:
    return Result(frame_id=frame.frame_id, status="ok")


def refused(frame: Frame) -> Result:
    return Result(
        frame_id=frame.frame_id, status="refused", refusal=Refusal(code="blank", detail="nothing")
    )


@pytest.mark.parametrize(
    ("outcome", "shown"),
    [(ok, "blank frame: ok, 0 observations"), (refused, "refused (blank: nothing)")],
)
def test_validate_passes_on_ok_and_on_refusal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], outcome: Any, shown: str
) -> None:
    pipeline = FakePipeline(outcome)
    use(monkeypatch, pipeline)
    assert cli.main(["validate", "p"]) == 0
    out = capsys.readouterr().out
    assert "load: ok" in out
    assert "schemas: ok" in out
    assert shown in out
    assert "p is valid" in out
    assert pipeline.session.closed


@pytest.mark.parametrize(
    ("pipeline", "step", "message"),
    [
        (
            UnknownPipelineError("no pipeline named 'p'"),
            "load",
            "UnknownPipelineError: no pipeline",
        ),
        (FakePipeline(RuntimeError("boom")), "blank frame", "RuntimeError: boom"),
        (FakePipeline("not a result"), "blank frame", "InvalidResultError: process returned str"),
        (
            FakePipeline(
                lambda frame: Result(
                    frame_id=frame.frame_id,
                    status="ok",
                    observations=(
                        Observation(
                            key="k",
                            kind="k",
                            label="pink",
                            score=1,
                            polygon=((0, 0), (1, 0), (0, 1)),
                        ),
                    ),
                )
            ),
            "blank frame",
            "undeclared label 'pink'",
        ),
    ],
)
def test_validate_fails_naming_the_step(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pipeline: Any,
    step: str,
    message: str,
) -> None:
    use(monkeypatch, pipeline)
    assert cli.main(["validate", "p"]) == 1
    captured = capsys.readouterr()
    assert f"{step}: FAILED: " in captured.err
    assert message in captured.err
    assert "is valid" not in captured.out
    if isinstance(pipeline, FakePipeline):
        assert pipeline.session.closed


class Dist:
    def __init__(self, name: str, version: str) -> None:
        self.name = name
        self.version = version


class Entry:
    def __init__(self, name: str, dist: Dist | None) -> None:
        self.name = name
        self.value = "pkg:pipeline"
        self.dist = dist

    def load(self) -> Any:
        raise AssertionError("listing must not import a pipeline")


def test_list_shows_packages_and_marks_duplicates(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = [
        Entry("boats", Dist("boats-one", "1.0")),
        Entry("boats", Dist("boats-two", "2.0")),
        Entry("boxes", Dist("flat-boxes", "0.1.0")),
        Entry("odd", None),
    ]
    monkeypatch.setattr(runtime, "entry_points", lambda group: entries)
    assert cli.main(["list"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "NAME   PACKAGE     VERSION",
        "boats  boats-one   1.0      duplicate",
        "boats  boats-two   2.0      duplicate",
        "boxes  flat-boxes  0.1.0",
        "odd    ?           ?",
    ]


def test_list_says_when_nothing_is_installed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runtime, "entry_points", lambda group: [])
    assert cli.main(["list"]) == 0
    assert capsys.readouterr().out == "no pipelines are installed\n"


def test_validate_fails_on_a_schema_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Broken(FakePipeline):
        data_model = None  # type: ignore[assignment]

    use(monkeypatch, Broken(ok))
    assert cli.main(["validate", "p"]) == 1
    assert "schemas: FAILED" in capsys.readouterr().err
