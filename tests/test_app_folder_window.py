"""Browse opening the computer's own folder window: who may, and what the page is told."""

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vision_workbench.app import folder_window
from vision_workbench.app.server import create_app

KEY = "the-secret-made-at-this-start"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    app = create_app(secret=KEY, chosen=tmp_path / "folders.json")
    return TestClient(app, base_url="http://127.0.0.1:8790")


def press(client: TestClient, key: str = KEY, **headers: str) -> tuple[int, dict[str, str]]:
    reply = client.post(
        "/folder-window", data={"title": "t", "start": ""}, headers={"X-VW-Key": key} | headers
    )
    return reply.status_code, reply.json() if reply.status_code == 200 else {}


@pytest.mark.parametrize(("chosen", "status"), [("C:/pictures", "chosen"), ("", "cancelled")])
def test_the_page_is_told_what_was_chosen(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, chosen: str, status: str
) -> None:
    monkeypatch.setattr(folder_window, "ask", lambda title, start: chosen)
    found = press(client)[1]
    assert found["status"] == status
    assert found.get("path") == (str(Path(chosen)) if chosen else None)


def test_only_the_apps_own_pages_open_a_window(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def ask(title: str, start: str) -> str:
        asked.append(title)
        return ""

    monkeypatch.setattr(folder_window, "ask", ask)
    assert press(client, "wrong")[0] == 403
    assert press(client, Origin="http://elsewhere.example")[0] == 403
    assert asked == []


def test_a_second_click_opens_no_second_window(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown, close = threading.Event(), threading.Event()

    def ask(title: str, start: str) -> str:
        shown.set()
        close.wait(10)
        return ""

    monkeypatch.setattr(folder_window, "ask", ask)
    with client:  # one event loop for both requests
        first = threading.Thread(target=press, args=(client,))
        first.start()
        assert shown.wait(10)
        assert press(client)[1] == {"status": "open"}
        assert client.get("/pipelines/new").status_code == 200  # the app still answers
        close.set()
        first.join(10)
    assert press(client)[1] == {"status": "cancelled"}


def test_where_no_window_can_open_the_page_is_told(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    assert press(client)[1] == {"status": "unavailable"}


def test_the_window_starts_at_the_nearest_folder_there_is(tmp_path: Path) -> None:
    assert folder_window._nearest(str(tmp_path / "not" / "yet")) == str(tmp_path)
    assert folder_window._nearest("relative") == str(Path.home())
