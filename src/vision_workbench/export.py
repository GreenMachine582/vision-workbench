"""Build a pipeline's wheel, and keep it only if it passes the pipeline's own checks.

The wheel is built from the commit that is checked out, installed into a new environment, and
checked there with `vision validate`, `vision test` and `vision evaluate`. A wheel that passes
gets a `vision.json` in its metadata folder, which says what it is and how it scored.
"""

import base64
import configparser
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vision_workbench.runtime import ENTRY_POINT_GROUP
from vision_workbench.scoring import Match

SETTINGS = "tool.vision-workbench.export"
FACTS = "vision.json"

# Run by the new environment's Python, as the pipeline can only be asked where it is installed.
_DESCRIBE = """
import json, sys
from vision_workbench.runtime import load_pipeline

pipeline = load_pipeline(sys.argv[1])
facts = {
    "contract": pipeline.contract,
    "labels": list(pipeline.labels),
    "data_schema": pipeline.data_model.model_json_schema(),
    "config_schema": pipeline.config_model.model_json_schema(),
}
with open(sys.argv[2], "w", encoding="utf-8") as file:
    json.dump(facts, file)
"""

type Share = Annotated[float, Field(ge=0, le=1)]


class ExportError(Exception):
    """Nothing could be checked. The message says why."""


class CheckFailed(Exception):
    """The wheel didn't pass. The message says which check."""


class Checks(BaseModel):
    """What one pipeline must pass, from its project's pyproject.toml.

    Paths are relative to the project's folder.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset: str
    """The dataset's index."""
    expected: str
    """The expected results that `vision test --record` wrote."""
    min_precision: Share
    min_recall: Share
    split: str = "test"
    """The split whose precision and recall count."""
    match: Match = "key"
    overlap: Annotated[float, Field(gt=0, le=1)] = 0.5
    """The box overlap needed with `match = "box"`."""
    config: str | None = None
    """A JSON file with the pipeline's settings."""


def export(project: Path, output: Path, workbench: str | None = None) -> Path:
    """Write the wheel of the pipeline project at `project` into `output`, and return it.

    `workbench` is the vision-workbench to check it with: a folder, a wheel or a requirement.
    It defaults to where the running one was installed from.
    """
    project = project.resolve()
    if not (project / "pyproject.toml").is_file():
        raise ExportError(f"{project} has no pyproject.toml")
    uv = os.environ.get("UV") or shutil.which("uv")
    git = shutil.which("git")
    if not uv or not git:
        raise ExportError("exporting needs uv and git on PATH")
    requirement = _requirement(workbench) if workbench else _installed_from()
    repository, commit = _clean_commit(git, project)

    with tempfile.TemporaryDirectory(prefix="vision-export-", ignore_cleanup_errors=True) as temp:
        work = Path(temp)
        # A clone holds what is committed and nothing else, so ignored files can't get in.
        source = work / "source"
        _must([git, "clone", "--quiet", "--no-checkout", repository, source])
        _must([git, "-C", source, "checkout", "--quiet", "--detach", commit])
        _say(f"building from commit {commit}")
        built = source / project.relative_to(repository)
        _must([uv, "build", "--wheel", "--out-dir", work / "dist", built])
        wheels = list((work / "dist").glob("*.whl"))
        if len(wheels) != 1:
            raise ExportError(f"the build made {len(wheels)} wheels, not one")
        wheel = wheels[0]

        checks = _read_checks(built / "pyproject.toml", _pipelines(wheel))

        env = work / "env"
        _must([uv, "venv", "--quiet", "--python", sys.executable, env])
        scripts = env / ("Scripts" if sys.platform == "win32" else "bin")
        python = scripts / ("python.exe" if sys.platform == "win32" else "python")
        _say("installing the wheel into a new environment")
        # Refreshed, or uv may reuse an older build of a vision-workbench folder.
        refresh = ["--refresh-package", "vision-workbench"]
        _must([uv, "pip", "install", "--quiet", "--python", python, *refresh, wheel, requirement])

        vision = scripts / ("vision.exe" if sys.platform == "win32" else "vision")
        pipelines = {}
        for name, check in checks.items():
            report = _check(vision, name, check, project, work)
            described = work / f"{name}.facts.json"
            _must([python, "-c", _DESCRIBE, name, described], cwd=work)
            facts = json.loads(described.read_bytes())
            contract = facts.pop("contract")
            pipelines[name] = {
                **facts,
                "minimums": {
                    "split": check.split,
                    "precision": check.min_precision,
                    "recall": check.min_recall,
                },
                "evaluation": report,
            }
        wheel = _add_facts(
            wheel,
            work / "stamped",
            {
                "version": 1,
                "contract": contract,
                "commit": commit,
                # No pipeline can declare a model file yet.
                "models": [],
                "pipelines": pipelines,
            },
        )

        output.mkdir(parents=True, exist_ok=True)
        partial = output / f"{wheel.name}.partial"
        try:
            shutil.copyfile(wheel, partial)
            partial.replace(output / wheel.name)
        finally:
            partial.unlink(missing_ok=True)
        return output / wheel.name


def _check(vision: Path, name: str, check: Checks, project: Path, work: Path) -> dict[str, object]:
    """Run the three checks on one installed pipeline, and return its evaluation report."""
    dataset = project / check.dataset
    config: list[str | Path] = ["--config", project / check.config] if check.config else []
    report = work / f"{name}.report.json"
    scoring: list[str | Path] = ["--match", check.match, "--threshold", str(check.overlap)]
    steps: dict[str, list[str | Path]] = {
        "validate": ["validate", name],
        "test": ["test", name, dataset, project / check.expected, *config],
        "evaluate": ["evaluate", name, dataset, report, *scoring, *config],
    }
    for step, arguments in steps.items():
        _say(f"\n{name}: {step}")
        done = _run([vision, *arguments], cwd=work)
        _say(done.stdout.rstrip())
        if done.returncode:
            _say(done.stderr.rstrip(), error=True)
            raise CheckFailed(f"{name}: `vision {step}` failed")

    evaluation: dict[str, Any] = json.loads(report.read_bytes())
    scored = evaluation["splits"].get(check.split)
    if scored is None:
        raise CheckFailed(f"{name}: the split {check.split!r} has no reviewed frames")
    for what, value, needed in (
        ("precision", scored["total"]["precision"], check.min_precision),
        ("recall", scored["total"]["recall"], check.min_recall),
    ):
        if value is None:
            raise CheckFailed(f"{name}: {what} on {check.split!r} can't be measured: no answers")
        if value < needed:
            raise CheckFailed(
                f"{name}: {what} on {check.split!r} is {value:.4f}, under its minimum of {needed:g}"
            )
        _say(f"{name}: {what} {value:.4f}, at least {needed:g} needed")
    return evaluation


def _add_facts(wheel: Path, folder: Path, facts: dict[str, object]) -> Path:
    """A copy of `wheel` in `folder` with `facts` as its vision.json, listed in its RECORD."""
    content = (json.dumps(facts, indent=2, sort_keys=True) + "\n").encode()
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
    folder.mkdir()
    stamped = folder / wheel.name
    with zipfile.ZipFile(wheel) as source, zipfile.ZipFile(stamped, "w") as target:
        records = [
            entry
            for entry in source.infolist()
            if entry.filename.endswith(".dist-info/RECORD") and entry.filename.count("/") == 1
        ]
        if len(records) != 1:
            raise ExportError("the wheel has no single RECORD")
        metadata = records[0].filename.partition("/")[0]
        added = f"{metadata}/{FACTS}"
        if added in source.namelist():
            raise ExportError(f"the wheel already has a {added}; only `vision export` writes it")
        for entry in source.infolist():
            data = source.read(entry)
            if entry is records[0]:
                line = f"{added},sha256={digest},{len(content)}\n".encode()
                data = data.rstrip(b"\r\n") + b"\n" + line
            target.writestr(entry, data)
        # Dated as the RECORD is, so that the same commit and results give the same file.
        entry = zipfile.ZipInfo(added, date_time=records[0].date_time)
        entry.external_attr = records[0].external_attr
        entry.compress_type = records[0].compress_type
        target.writestr(entry, content)
    return stamped


def _clean_commit(git: str, project: Path) -> tuple[Path, str]:
    """The repository that holds `project` and its commit, if nothing in it is uncommitted."""
    top = _run([git, "-C", project, "rev-parse", "--show-toplevel"])
    if top.returncode:
        raise ExportError(f"{project} isn't in a git repository")
    repository = Path(top.stdout.strip()).resolve()
    head = _run([git, "-C", repository, "rev-parse", "--verify", "--quiet", "HEAD"])
    if head.returncode:
        raise ExportError(f"{repository} has no commit")
    look: list[str | Path] = [git, "-C", repository, "status", "--porcelain"]
    status = _must([*look, "--untracked-files=all", "--ignore-submodules=none"])
    if status:
        raise ExportError(f"{repository} has uncommitted changes:\n{status.rstrip()}")
    return repository, head.stdout.strip()


def _pipelines(wheel: Path) -> list[str]:
    """The names of the pipelines that a wheel offers, read without installing it."""
    parser = configparser.ConfigParser(delimiters=("=",), interpolation=None)
    parser.optionxform = str  # type: ignore[assignment, method-assign]  # keep names as written
    with zipfile.ZipFile(wheel) as archive:
        for member in archive.namelist():
            folder, _, file = member.partition("/")
            if folder.endswith(".dist-info") and file == "entry_points.txt":
                parser.read_string(archive.read(member).decode("utf-8"))
    names = list(parser[ENTRY_POINT_GROUP]) if parser.has_section(ENTRY_POINT_GROUP) else []
    if not names:
        raise ExportError(f"the wheel offers no {ENTRY_POINT_GROUP} entry point")
    return sorted(names)


def _read_checks(pyproject: Path, names: Sequence[str]) -> dict[str, Checks]:
    """The checks for each pipeline of the wheel. Every one needs them, and no others."""
    tables = tomllib.loads(pyproject.read_text(encoding="utf-8-sig"))
    for key in SETTINGS.split("."):
        tables = tables.get(key, {})
    missing = [name for name in names if name not in tables]
    if missing:
        wanted = ", ".join(f"[{SETTINGS}.{name}]" for name in missing)
        raise ExportError(f"pyproject.toml has no checks for every pipeline; add {wanted}")
    unknown = sorted(set(tables) - set(names))
    if unknown:
        raise ExportError(f"[{SETTINGS}] names no pipeline of the wheel: {', '.join(unknown)}")
    checks = {}
    for name in names:
        try:
            checks[name] = Checks.model_validate(tables[name])
        except ValidationError as error:
            raise ExportError(f"[{SETTINGS}.{name}] isn't valid: {error}") from error
    return checks


def _installed_from() -> str:
    """A requirement for the vision-workbench that is running, from what its installer recorded."""
    try:
        recorded = distribution("vision-workbench").read_text("direct_url.json")
    except PackageNotFoundError:
        recorded = None
    if recorded:
        origin = json.loads(recorded)
        url: str = origin["url"]
        if "vcs_info" in origin:
            url = f"{origin['vcs_info']['vcs']}+{url}@{origin['vcs_info']['commit_id']}"
        if "subdirectory" in origin:
            url = f"{url}#subdirectory={origin['subdirectory']}"
        parts = urlsplit(url)
        if parts.scheme != "file" or Path(url2pathname(parts.path)).exists():
            return f"vision-workbench[images] @ {url}"
    raise ExportError(
        "can't tell where this vision-workbench was installed from; give it with --workbench"
    )


def _requirement(workbench: str) -> str:
    path = Path(workbench)
    if path.exists():
        return f"vision-workbench[images] @ {path.resolve().as_uri()}"
    return workbench


def _run(
    command: Sequence[str | Path], cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a command that sees nothing of this environment's Python or an outer git command."""
    leave_out = {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "GIT_DIR", "GIT_WORK_TREE"}
    env = {key: value for key, value in os.environ.items() if key not in leave_out}
    env.pop("GIT_INDEX_FILE", None)
    env["PYTHONIOENCODING"] = "utf-8:backslashreplace"
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


def _must(command: Sequence[str | Path], cwd: Path | None = None) -> str:
    """Run a step that isn't a check, and return its output."""
    done = _run(command, cwd)
    if done.returncode:
        step = " ".join(
            Path(str(part)).name if i == 0 else str(part) for i, part in enumerate(command)
        )
        raise ExportError(f"`{step}` failed:\n{done.stderr.rstrip()}")
    return done.stdout


def _say(text: str, error: bool = False) -> None:
    if text:
        print(text, file=sys.stderr if error else sys.stdout, flush=True)
