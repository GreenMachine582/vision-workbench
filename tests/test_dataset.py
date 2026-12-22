import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from vision_workbench.dataset import DatasetError, file_hash, load_dataset

DOC = Path(__file__).resolve().parent.parent / "docs" / "datasets.md"


def add_frame(folder: Path, path: str, **changes: Any) -> dict[str, Any]:
    """Write an image and its label file, and return an entry for them."""
    image = folder / path
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(path.encode())
    (folder / f"{path}.json").write_text("{}", encoding="utf-8")
    return {
        "path": path,
        "sha256": hashlib.sha256(path.encode()).hexdigest(),
        "session": "monday",
        "split": "tune",
        "labels": f"{path}.json",
        "review": "reviewed",
        **changes,
    }


def write_index(folder: Path, *entries: dict[str, Any], **changes: Any) -> Path:
    index = folder / "index.json"
    index.write_text(json.dumps({"version": 1, "entries": entries, **changes}), encoding="utf-8")
    return index


def refusal(index: Path) -> str:
    with pytest.raises(DatasetError) as error:
        load_dataset(index)
    return str(error.value)


def test_a_dataset_loads_with_its_frames_in_index_order(tmp_path: Path) -> None:
    index = write_index(
        tmp_path,
        add_frame(tmp_path, "monday/2.png"),
        add_frame(tmp_path, "monday/1.png", labels=None, review="unreviewed"),
        add_frame(tmp_path, "friday/1.png", session="friday", split="test"),
    )
    # Windows PowerShell's byte order mark is accepted.
    index.write_bytes(b"\xef\xbb\xbf" + index.read_bytes())

    dataset = load_dataset(index)

    assert [entry.path for entry in dataset.entries] == [
        "monday/2.png",
        "monday/1.png",
        "friday/1.png",
    ]
    assert dataset.entries[1].labels is None
    assert file_hash(tmp_path / "friday/1.png") == dataset.entries[2].sha256


def test_a_session_in_two_splits_is_refused(tmp_path: Path) -> None:
    index = write_index(
        tmp_path,
        add_frame(tmp_path, "1.png"),
        add_frame(tmp_path, "2.png", split="test"),
    )

    assert "session 'monday' is in the splits 'test', 'tune'" in refusal(index)


@pytest.mark.parametrize("again", ["a.png", "A.png"])
def test_a_frame_listed_twice_is_refused(tmp_path: Path, again: str) -> None:
    first = add_frame(tmp_path, "a.png")
    second = {**first, "path": again, "session": "friday", "split": "test"}

    assert f"frame '{again}' is listed more than once" in refusal(
        write_index(tmp_path, first, second)
    )


def test_every_missing_or_changed_file_is_named(tmp_path: Path) -> None:
    index = write_index(
        tmp_path,
        add_frame(tmp_path, "gone.png"),
        add_frame(tmp_path, "changed.png"),
        add_frame(tmp_path, "unlabelled.png"),
        add_frame(tmp_path, "fine.png"),
    )
    (tmp_path / "gone.png").unlink()
    (tmp_path / "changed.png").write_bytes(b"other bytes")
    (tmp_path / "unlabelled.png.json").unlink()

    lines = refusal(index).splitlines()

    assert len(lines) == 3
    assert lines[0].startswith("frame 'gone.png': can't read the image")
    assert lines[1].startswith("frame 'changed.png': the image has changed")
    assert lines[2] == "frame 'unlabelled.png': the label file 'unlabelled.png.json' is missing"


@pytest.mark.parametrize(
    "path",
    [
        "",
        ".",
        "../a.png",
        "a/../../a.png",
        "/a.png",
        "C:/a.png",
        "C:a.png",
        "a\\b.png",
        "./a.png",
        "a\0.png",
    ],
)
@pytest.mark.parametrize("field", ["path", "labels"])
def test_a_path_that_could_leave_the_dataset_is_refused(
    tmp_path: Path, field: str, path: str
) -> None:
    entry = {**add_frame(tmp_path, "a.png"), field: path}

    assert "must be a relative path" in refusal(write_index(tmp_path, entry))


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"sha256": "abc"}, "sha256"),
        ({"session": ""}, "session"),
        ({"split": ""}, "split"),
        ({"review": "maybe"}, "review"),
        ({"labels": None}, "needs a label file"),
        ({"note": "extra"}, "note"),
    ],
)
def test_a_bad_entry_is_refused(tmp_path: Path, changes: dict[str, Any], said: str) -> None:
    entry = add_frame(tmp_path, "a.png", **changes)

    assert said in refusal(write_index(tmp_path, entry))


def test_an_unknown_version_or_no_index_is_refused(tmp_path: Path) -> None:
    assert "version" in refusal(write_index(tmp_path, version=2))
    assert "can't read the index" in refusal(tmp_path / "nothing.json")


def test_the_docs_examples_make_an_index_and_load_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocks = re.findall(r"^```python\n(.*?)^```$", DOC.read_text(encoding="utf-8"), re.M | re.S)
    load, make = blocks
    for name in ("monday/1.png", "friday/1.png"):
        add_frame(tmp_path, f"frames/{name}")
    monkeypatch.chdir(tmp_path)

    names: dict[str, Any] = {}
    exec(make, names)
    exec(load, names)

    assert [(entry.session, entry.split) for entry in names["dataset"].entries] == [
        ("friday", "test"),
        ("monday", "tune"),
    ]
