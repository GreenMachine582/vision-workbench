"""The app's pages, its guard against other sites, and its config form."""

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from vision_workbench.app import forms, sample
from vision_workbench.app.server import NAV, create_app

PAGES = [
    "/frames",
    "/frames?frame=game-002",
    "/frames?frame=game-003",
    "/frames?frame=nope",
    "/config",
    "/stages",
    "/stages?stage=cells",
    "/evaluation",
    "/evaluation?split=train&outcome=extra",
    "/evaluation?split=nope",
]


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8790")


@pytest.mark.parametrize("path", PAGES)
def test_every_page_renders(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert "made-up data" in response.text


def test_the_pages_ask_for_nothing_from_elsewhere(client: TestClient) -> None:
    for item in NAV:
        page = client.get(item["url"]).text
        assert 'src="http' not in page and 'href="http' not in page
    for path in (
        "/static/components/components.css",
        "/static/components/viewer.js",
        "/gth-static/theme.css",
    ):
        assert client.get(path).status_code == 200


def test_a_refused_frame_shows_its_code(client: TestClient) -> None:
    assert "board-not-found" in client.get("/frames?frame=game-002").text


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
    assert client.get("/frames", headers=headers).status_code == 403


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
    assert client.get("/frames", headers=headers).status_code == 200


def test_another_site_cannot_post(client: TestClient) -> None:
    headers = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}
    assert client.post("/config", headers=headers).status_code == 403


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
    controls = {field.name: field.control for field in forms.fields(sample.SampleConfig)}
    assert controls == {
        "threshold": "number",
        "min_side": "number",
        "polarity": "select",
        "denoise": "switch",
        "name_prefix": "text",
        "crop": "json",
    }


def test_a_posted_form_becomes_the_config(client: TestClient) -> None:
    values, errors = forms.read(sample.SampleConfig, posted(denoise="on"))
    assert not errors
    assert sample.SampleConfig.model_validate(values).min_side == 40
    assert values["denoise"] is True
    assert client.post("/config", data=posted()).status_code == 200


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
    _, errors = forms.read(sample.SampleConfig, posted(**{field: text}))
    assert list(errors) == [error_under]
    response = client.post("/config", data=posted(**{field: text}))
    assert response.status_code == 422
    assert f'value="{text}"' in response.text  # what was typed is kept


def test_a_config_with_no_settings_has_no_fields() -> None:
    class Nothing(BaseModel):
        pass

    assert forms.fields(Nothing) == []
    assert forms.read(Nothing, {}) == ({}, {})
