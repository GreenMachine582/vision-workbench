"""The app's pages, its guard against other sites and its code check."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vision_workbench.app import syntax
from vision_workbench.app.server import create_app
from vision_workbench.app.trail import trail

BOARD = "/pipelines/tictactoe-board"
PIECES = "/pipelines/tictactoe-pieces"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app(), base_url="http://127.0.0.1:8790") as made:
        yield made


@pytest.mark.parametrize(
    "path", ["/pipelines", "/pipelines/new", f"{BOARD}/frames", f"{PIECES}/evaluation"]
)
def test_every_page_renders(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert "made-up data" not in response.text
    assert 'src="http' not in response.text and 'href="http' not in response.text


def test_the_static_files_are_served(client: TestClient) -> None:
    for path in (
        "/static/components/components.css",
        "/static/components/viewer.js",
        "/static/components/zoom.js",
        "/static/components/editor.js",
        "/gth-static/theme.css",
    ):
        assert client.get(path).status_code == 200


@pytest.mark.parametrize(
    "path", ["/pipelines/nope", "/pipelines/nope/frames", "/pipelines/nope/code"]
)
def test_an_unknown_pipeline_is_not_found(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    "headers",
    [
        {"host": "evil.example"},
        {"host": "127.0.0.1.evil.example"},
        {"origin": "http://evil.example"},
        {"origin": "null"},
        {"sec-fetch-site": "cross-site", "sec-fetch-mode": "cors"},
        {"sec-fetch-site": "same-site", "sec-fetch-mode": "no-cors"},
    ],
)
def test_other_sites_are_refused(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/pipelines", headers=headers).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {"host": "localhost:8790"},
        {"host": "[::1]:8790"},
        {"sec-fetch-site": "same-origin", "sec-fetch-mode": "cors"},
        {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"},  # a link to the app
    ],
)
def test_this_machine_is_let_in(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/pipelines", headers=headers).status_code == 200


@pytest.mark.parametrize("path", ["/projects/add", f"{PIECES}/config"])
def test_another_site_cannot_post(client: TestClient, path: str) -> None:
    headers = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}
    assert client.post(path, headers=headers).status_code == 403


def test_websockets_are_closed(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/pipelines"):
        pass


def test_the_syntax_check_runs_nothing() -> None:
    text = "raise SystemExit('ran')"
    assert syntax.check(text) is None


@pytest.mark.parametrize(
    ("source", "line"),
    [("x = 1\ndef (:\n", 2), ("\0", None), ("x" * (syntax.LIMIT + 1), None)],
)
def test_the_syntax_check_names_the_problem(source: str, line: int | None) -> None:
    problem = syntax.check(source)
    assert problem is not None
    assert problem.line == line


def test_a_page_below_the_list_leads_back_to_its_parent() -> None:
    assert [c["url"] for c in trail("/pipelines/tictactoe-board/label", "board 04.png")] == [
        "/pipelines",
        "/pipelines/tictactoe-board/frames?frame=board%2004.png",
        "",
    ]
    assert [c["label"] for c in trail("/code/flat-boxes")] == ["Pipelines", "flat-boxes code"]
    assert [c["label"] for c in trail("/pipelines")] == ["Pipelines"]
