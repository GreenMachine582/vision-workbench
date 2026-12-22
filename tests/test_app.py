"""The app's pages, its guard against other sites, its config form and its code check."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vision_workbench.app import forms, sample, sample_code, syntax
from vision_workbench.app.server import create_app
from vision_workbench.contracts import Frame
from vision_workbench.runtime import validate_result

BOARD = "/pipelines/tictactoe-board"
PIECES = "/pipelines/tictactoe-pieces"
PAGES = [
    "/pipelines",
    "/pipelines/new",
    *(
        f"{base}/{section}"
        for base in (BOARD, PIECES)
        for section in ("frames", "config", "stages", "evaluation", "code")
    ),
    f"{BOARD}/frames?frame=game-002",
    f"{BOARD}/frames?frame=nope",
    f"{BOARD}/stages?stage=cells",
    f"{BOARD}/code?file=pixels.py",
    f"{BOARD}/code?file=../server.py",
    f"{PIECES}/frames?frame=game-002",
    f"{PIECES}/evaluation?split=train&outcome=extra",
    f"{PIECES}/evaluation?split=nope",
]


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8790")


@pytest.mark.parametrize("path", PAGES)
def test_every_page_renders(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert "made-up data" in response.text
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


def test_a_refused_frame_shows_its_code(client: TestClient) -> None:
    assert "board-not-found" in client.get(f"{BOARD}/frames?frame=game-002").text


def test_only_a_pipelines_own_files_are_shown(client: TestClient) -> None:
    assert "LocalOnly" not in client.get(f"{BOARD}/code?file=../server.py").text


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


@pytest.mark.parametrize("path", ["/check", f"{PIECES}/config"])
def test_another_site_cannot_post(client: TestClient, path: str) -> None:
    headers = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}
    assert client.post(path, headers=headers).status_code == 403


def test_websockets_are_closed(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/pipelines"):
        pass


def posted(**changes: str) -> dict[str, str]:
    form = {
        "threshold": "0.5",
        "min_side": "40",
        "polarity": "auto",
        "name_prefix": "p",
        "crop": "[0, 0, 10, 10]",
    }
    return form | changes


def test_the_form_has_a_control_for_each_setting() -> None:
    controls = {field.name: field.control for field in forms.fields(sample.PiecesConfig)}
    assert controls == {
        "threshold": "number",
        "min_side": "number",
        "polarity": "select",
        "denoise": "switch",
        "name_prefix": "text",
        "crop": "json",
    }


def test_a_posted_form_becomes_the_config(client: TestClient) -> None:
    values, errors = forms.read(sample.PiecesConfig, posted(denoise="on"))
    assert not errors
    assert sample.PiecesConfig.model_validate(values).min_side == 40
    assert values["denoise"] is True
    assert client.post(f"{PIECES}/config", data=posted()).status_code == 200


@pytest.mark.parametrize(
    ("field", "text", "error_under"),
    [
        ("threshold", "2", "threshold"),
        ("min_side", "many", "min_side"),
        ("crop", "[oops", "crop"),
        ("crop", "[10, 0, 0, 10]", ""),  # about the settings together
    ],
)
def test_the_models_errors_are_shown(
    client: TestClient, field: str, text: str, error_under: str
) -> None:
    _, errors = forms.read(sample.PiecesConfig, posted(**{field: text}))
    assert list(errors) == [error_under]
    response = client.post(f"{PIECES}/config", data=posted(**{field: text}))
    assert response.status_code == 422
    assert f'value="{text}"' in response.text  # what was typed is kept


def test_a_pipeline_with_no_settings_says_so(client: TestClient) -> None:
    assert forms.fields(sample.BoardConfig) == []
    assert "no settings" in client.get(f"{BOARD}/config").text


def test_the_syntax_check_runs_nothing(client: TestClient) -> None:
    text = "raise SystemExit('ran')"
    assert syntax.check(text) is None
    assert "may not" in client.post("/check", data={"source": text}).text


@pytest.mark.parametrize(
    ("source", "line"),
    [("x = 1\ndef (:\n", 2), ("\0", None), ("x" * (syntax.LIMIT + 1), None)],
)
def test_the_syntax_check_names_the_problem(source: str, line: int | None) -> None:
    problem = syntax.check(source)
    assert problem is not None
    assert problem.line == line


def test_the_source_shown_parses() -> None:
    files = [*sample_code.BOARD_FILES.values(), *sample_code.PIECES_FILES.values()]
    for source in (sample_code.NEW_PIPELINE, *files):
        assert syntax.check(source) is None


def test_a_new_pipeline_starts_out_valid() -> None:
    namespace: dict[str, object] = {"__name__": "new_pipeline"}
    exec(sample_code.NEW_PIPELINE, namespace)  # our own text, not anything posted
    pipeline = namespace["pipeline"]
    frame = Frame("f", np.zeros((4, 4, 3), np.uint8))
    result = pipeline.open().process(frame)  # type: ignore[attr-defined]
    validate_result(pipeline, frame, result)  # type: ignore[arg-type]


def test_the_check_reads_a_file_with_the_pipelines_others(client: TestClient) -> None:
    data = {"pipeline": "tictactoe-pieces", "file": "pieces.py"}
    good = client.post("/check", data=data | {"source": "from .pixels import foreground\n"})
    assert "keeps to the allowlist" in good.text
    bad = client.post("/check", data=data | {"source": "x = 1\nimport os\n"})
    assert "line 2" in bad.text
    assert 'data-vw-line="2"' in bad.text
