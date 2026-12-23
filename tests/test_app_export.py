"""The Export button: what it refuses, and the wheel it hands to the browser."""

import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from consumer_env import REPO
from fastapi.testclient import TestClient

from vision_workbench.app import exporting, server
from vision_workbench.app.server import create_app
from vision_workbench.export import ExportError

KEY = "the-secret-made-at-this-start"
PAGE = "/pipelines/tictactoe-board/export"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """An app with a copy of an example as a person's own project, outside any git repository."""
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(REPO / "examples" / "tictactoe", tmp_path / "mine" / "tictactoe", ignore=ignore)
    monkeypatch.setattr(exporting, "is_example", lambda name: False)
    monkeypatch.setattr(server, "example_projects", list)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    app = create_app(tmp_path / "mine", KEY, chosen=tmp_path / "kept" / "folders.json")
    with TestClient(app, base_url="http://127.0.0.1:8790") as made:
        yield made


def finished(client: TestClient) -> str:
    """Press Export and wait for what comes of it."""
    assert client.post(PAGE, headers={"X-VW-Key": KEY}).status_code == 200
    until = time.monotonic() + 120
    while "Building and checking" in (page := client.get(PAGE).text):
        assert time.monotonic() < until
        time.sleep(0.2)
    return page


def test_the_evaluation_page_offers_it(client: TestClient) -> None:
    page = client.get("/pipelines/tictactoe-board/evaluation").text

    assert f'hx-get="{PAGE}"' in page
    assert ">Export</button>" in client.get(PAGE).text


def test_a_refusal_says_why_and_offers_no_file(client: TestClient) -> None:
    page = finished(client)

    assert "Not exported." in page
    assert "isn&#39;t in a git repository" in page
    assert client.get(f"{PAGE}/file").status_code == 404


def test_a_passing_wheel_is_downloaded(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command: list[str], **settings: object) -> object:
        Path(command[6], "mine-1.0-py3-none-any.whl").write_bytes(b"a wheel")
        return subprocess.CompletedProcess(command, 0, "building from commit abc123\n")

    monkeypatch.setattr(exporting, "unchecked", lambda package: "")
    monkeypatch.setattr(subprocess, "run", run)

    page = finished(client)

    assert "built from commit <code>abc123</code>" in page
    reply = client.get(f"{PAGE}/file")
    assert reply.content == b"a wheel"
    assert 'filename="mine-1.0-py3-none-any.whl"' in reply.headers["content-disposition"]


def test_starting_one_takes_the_key(client: TestClient) -> None:
    assert client.post(PAGE).status_code == 403


def test_code_the_app_wont_run_is_not_exported(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exporting, "unchecked", lambda package: "board uses what it may not")
    monkeypatch.setattr(exporting, "run_export", lambda *_: sys.exit("it ran"))

    assert "board uses what it may not" in finished(client)


def test_the_release_checks_it_when_the_source_is_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    def gone() -> str:
        raise ExportError("gone")

    monkeypatch.setattr(exporting, "_installed_from", gone)

    assert "git+https://github.com/GreenMachine582/vision-workbench@v" in (
        exporting.workbench_source()
    )


def test_every_page_can_copy_its_code(client: TestClient) -> None:
    assert 'src="/static/components/copy.js?v=' in client.get("/").text
    assert "data-vw-copy" in client.get("/static/components/copy.js").text
