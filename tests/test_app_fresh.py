"""What an open page needs to notice that the app under it was updated."""

from pathlib import Path

from fastapi.testclient import TestClient

import vision_workbench
from vision_workbench.app.server import create_app

VERSION = vision_workbench.__version__


def test_replies_say_what_an_update_is_doing(tmp_path: Path) -> None:
    app = create_app(secret="key", chosen=tmp_path / "folders.json", updates=tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    assert "X-VW-Updating" not in client.get("/version").headers
    app.state.updating = lambda: "Installing v9.0.0"
    assert client.get("/version").headers["X-VW-Updating"] == "Installing v9.0.0"


def test_replies_name_the_version_and_are_checked_again(tmp_path: Path) -> None:
    app = create_app(secret="key", chosen=tmp_path / "folders.json")
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    assert client.get("/version").text == VERSION
    page = client.get("/pipelines")
    assert f'connection.js?v={VERSION}" data-version="{VERSION}"' in page.text
    assert f"theme.css?v={VERSION}" in page.text
    for path in ("/pipelines", "/static/components/components.css"):
        headers = client.get(path).headers
        assert headers["X-VW-Version"] == VERSION
        assert headers["Cache-Control"] == "no-cache"
