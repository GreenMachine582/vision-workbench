"""Find installed pipelines, load them and check what they return."""

import sys
from collections.abc import Collection, Sequence
from importlib.metadata import EntryPoint, entry_points
from typing import cast

from pydantic import BaseModel, ValidationError

from vision_workbench.contracts import (
    CONTRACT_MAJOR,
    Frame,
    Pipeline,
    Result,
    RevisingSession,
    Session,
)

ENTRY_POINT_GROUP = "vision.pipelines"


class PipelineError(Exception):
    """A pipeline can't be used. The message says why."""


class UnknownPipelineError(PipelineError):
    """No installed package offers a pipeline with this name."""


class DuplicatePipelineError(PipelineError):
    """Several installed packages offer a pipeline with this name."""


class UnsupportedContractError(PipelineError):
    """The pipeline was written for another contract version."""


class InvalidPipelineError(PipelineError):
    """The entry point doesn't load, or isn't a pipeline."""


class InvalidResultError(PipelineError):
    """A session returned something its pipeline didn't declare."""


def discover() -> dict[str, tuple[EntryPoint, ...]]:
    """Return the installed pipelines by name, without importing them.

    A name with more than one entry point is a duplicate, which only `load_pipeline` refuses: one
    clash must not hide the other pipelines.
    """
    found: dict[str, tuple[EntryPoint, ...]] = {}
    for entry in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: (e.name, e.value)):
        found[entry.name] = (*found.get(entry.name, ()), entry)
    return found


def load_pipeline(name: str) -> Pipeline:
    """Import the pipeline called `name` and check that this runtime can use it."""
    found = discover()
    entries = found.get(name, ())
    if not entries:
        installed = ", ".join(found) or "none"
        raise UnknownPipelineError(f"no pipeline named {name!r}; installed: {installed}")
    if len(entries) > 1:
        sources = ", ".join(_describe(entry) for entry in entries)
        raise DuplicatePipelineError(f"{len(entries)} pipelines are named {name!r}: {sources}")
    try:
        loaded = _load(entries[0])
    except Exception as error:  # importing runs the pipeline's own code, which can raise anything
        raise InvalidPipelineError(
            f"{name!r} ({_describe(entries[0])}) failed to load: {type(error).__name__}: {error}"
        ) from error
    _check_pipeline(name, loaded)
    return cast(Pipeline, loaded)


def declared_stages(pipeline: Pipeline) -> tuple[str, ...]:
    """The names of the stages `pipeline` can show, in order. Empty when it has none."""
    return tuple(getattr(pipeline, "stages", ()))


def validate_result(pipeline: Pipeline, frame: Frame, result: object) -> Result:
    """Return `result` if it answers `frame` with only what `pipeline` declares, else raise."""
    if not isinstance(result, Result):
        raise InvalidResultError(f"process returned {type(result).__name__}, not a Result")
    if result.frame_id != frame.frame_id:
        raise InvalidResultError(
            f"the result is for frame {result.frame_id!r}, not {frame.frame_id!r}"
        )
    _check_observations(pipeline, result)
    return result


def can_finish(session: Session) -> bool:
    """Whether `session` is a `RevisingSession`, which may revise results at the end."""
    return callable(getattr(session, "finish", None))


def finish_session(
    pipeline: Pipeline, session: Session, frame_ids: Collection[str]
) -> tuple[Result, ...]:
    """End `session` and return the results it revises, once they have been checked.

    `frame_ids` are the frames it has returned a result for. Empty for a session that can't finish.
    Only `close` may follow.
    """
    if not can_finish(session):
        return ()
    revised = cast(RevisingSession, session).finish()
    if not isinstance(revised, Sequence):
        raise InvalidResultError(f"finish returned {type(revised).__name__}, not a sequence")
    seen: set[str] = set()
    for result in revised:
        if not isinstance(result, Result):
            raise InvalidResultError(f"finish returned a {type(result).__name__}, not a Result")
        if result.frame_id not in frame_ids:
            raise InvalidResultError(
                f"finish revised frame {result.frame_id!r}, which has no result to replace"
            )
        if result.frame_id in seen:
            raise InvalidResultError(f"finish revised frame {result.frame_id!r} twice")
        seen.add(result.frame_id)
        _check_observations(pipeline, result)
    return tuple(revised)


def _check_observations(pipeline: Pipeline, result: Result) -> None:
    for seen in result.observations:
        if seen.label is not None and seen.label not in pipeline.labels:
            raise InvalidResultError(f"observation {seen.key!r}: undeclared label {seen.label!r}")
        try:
            pipeline.data_model.model_validate(seen.data)
        except ValidationError as error:
            raise InvalidResultError(
                f"observation {seen.key!r}: data doesn't match "
                f"{pipeline.data_model.__name__}: {error}"
            ) from error


def _load(entry: EntryPoint) -> object:
    """The object an entry point names, or if its module doesn't define that but is written as
    functions, the pipeline made from them.
    """
    try:
        return entry.load()
    except AttributeError:
        module = sys.modules.get(entry.module)  # not there if the error came from importing it
        if hasattr(module, entry.attr) or not (hasattr(module, "run") or hasattr(module, "LABELS")):
            raise
    from vision_workbench.authoring import wrap

    assert module is not None
    return wrap(module)


def _describe(entry: EntryPoint) -> str:
    return f"{entry.value} from {entry.dist.name}" if entry.dist else entry.value


def _check_pipeline(name: str, loaded: object) -> None:
    if isinstance(loaded, type):
        raise InvalidPipelineError(
            f"{name!r} names the class {loaded.__name__}; its entry point must name an instance"
        )
    # The version goes first: another contract may not have the other members at all.
    contract = getattr(loaded, "contract", None)
    if type(contract) is not int:
        raise InvalidPipelineError(f"{name!r} has no integer `contract`")
    if contract != CONTRACT_MAJOR:
        raise UnsupportedContractError(
            f"{name!r} needs contract {contract}; this runtime supports {CONTRACT_MAJOR}"
        )
    labels = getattr(loaded, "labels", None)
    if (
        isinstance(labels, str)
        or not isinstance(labels, Collection)
        or not all(isinstance(label, str) and label for label in labels)
    ):
        raise InvalidPipelineError(f"{name!r}: `labels` must be a collection of non-empty strings")
    stages = getattr(loaded, "stages", ())
    if (
        isinstance(stages, str)
        or not isinstance(stages, Sequence)
        or not all(isinstance(stage, str) and stage for stage in stages)
        or len(set(stages)) != len(stages)
    ):
        raise InvalidPipelineError(f"{name!r}: `stages` must be a sequence of different names")
    for member in ("data_model", "config_model"):
        model = getattr(loaded, member, None)
        if not (isinstance(model, type) and issubclass(model, BaseModel)):
            raise InvalidPipelineError(f"{name!r}: `{member}` must be a pydantic model class")
    if not callable(getattr(loaded, "open", None)):
        raise InvalidPipelineError(f"{name!r} has no `open` method")
