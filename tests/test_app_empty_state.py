import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from vision_workbench.app.server import create_app


@pytest.mark.parametrize("path", ["/pipelines/new", "/code"])
def test_an_empty_screen_draws_its_icon_rather_than_naming_it(path: str) -> None:
    with TestClient(create_app(), base_url="http://127.0.0.1:8790") as client:
        page = client.get(path).text
    assert '<i class="bi bi-lock"></i>' in page
