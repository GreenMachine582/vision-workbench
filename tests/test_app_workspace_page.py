"""The pipeline page over real frames: switching frames, settings and the code beside them."""

import shutil
from collections.abc import Iterator
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from tictactoe_images import generate

from vision_workbench import allowlist, structure
from vision_workbench.app.server import create_app
from vision_workbench.app.workspace import used_by

PIECES = "/pipelines/tictactoe-pieces"
EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture
def frames(tmp_path: Path) -> Path:
    folder = tmp_path / "frames"
    folder.mkdir()
    for seed in (1, 2):
        Image.fromarray(generate(seed)[0]).save(folder / f"{seed}.png")
    return folder


@pytest.fixture
def client(frames: Path, tmp_path: Path) -> Iterator[TestClient]:
    projects = tmp_path / "projects"
    shutil.copytree(EXAMPLES / "tictactoe", projects / "tictactoe")
    app = create_app(projects, "key", frames=frames)
    with TestClient(app, base_url="http://127.0.0.1:8790") as made:
        yield made


def test_picking_a_frame_replaces_the_view_alone(client: TestClient) -> None:
    page = client.get(f"{PIECES}/frames").text

    assert 'id="vw-view"' in page and 'hx-select="#vw-view"' in page
    assert f'rel="next" href="{PIECES}/frames?frame=2.png"' in page
    assert f'rel="prev" href="{PIECES}/frames?frame=2.png"' in page  # it wraps round


def test_only_the_pipelines_own_files_are_shown(client: TestClient) -> None:
    page = client.get(f"{PIECES}/frames").text

    assert 'data-vw-source="tictactoe/pieces.py"' in page
    for unrelated in ("board.py", "__init__.py"):
        assert f'data-vw-source="tictactoe/{unrelated}"' not in page
    assert 'hx-post="/code/tictactoe/save"' in page


def test_without_a_pipeline_folder_no_code_is_shown(frames: Path) -> None:
    with TestClient(create_app(frames=frames), base_url="http://127.0.0.1:8790") as client:
        page = client.get(f"{PIECES}/frames").text

    assert "data-vw-source=" not in page and "Editing is off" in page


def test_settings_are_described_applied_and_reset(client: TestClient) -> None:
    page = client.get(f"{PIECES}/frames").text
    assert "Below this, the piece is reported with no label." in page
    assert "abstained" not in page

    applied = client.post(f"{PIECES}/config", data={"min_size": "8", "min_score": "1"})

    assert applied.status_code == 200 and "data-vw-rerun" in applied.text
    assert "abstained" in client.get(f"{PIECES}/frames").text

    client.post(f"{PIECES}/config", data={"reset": "1"})
    assert "abstained" not in client.get(f"{PIECES}/frames").text


@pytest.mark.parametrize("score", ["7", "high"])
def test_a_refused_setting_changes_nothing(client: TestClient, score: str) -> None:
    refused = client.post(f"{PIECES}/config", data={"min_size": "8", "min_score": score})

    assert refused.status_code == 422 and "data-vw-rerun" not in refused.text
    assert f'value="{score}' in refused.text
    assert "vision run --config" not in client.get(f"{PIECES}/frames").text


def test_another_site_cannot_change_settings(client: TestClient) -> None:
    other = {"origin": "http://example.com"}
    assert client.post(f"{PIECES}/config", data={}, headers=other).status_code == 403


def test_used_files_follow_every_way_of_importing(tmp_path: Path) -> None:
    sources = {
        "pkg/__init__.py": "NAME = 1",
        "pkg/main.py": "from pkg import helper\nfrom .other import thing\nimport numpy",
        "pkg/helper.py": "import pkg.deep",
        "pkg/other.py": "from pkg import NAME",
        "pkg/deep.py": "def broken(",
        "pkg/unused.py": "",
    }
    (tmp_path / "pkg").mkdir()
    for name, source in sources.items():
        (tmp_path / name).write_text(source)
    files = {name: tmp_path / name for name in sources}

    used = used_by(files, "pkg.main")

    assert used[0] == "pkg/main.py"
    assert set(used) == set(sources) - {"pkg/unused.py"}
    assert used_by(files, "pkg.sub.module") == []


def test_a_pipeline_without_stages_is_shown_code_that_passes_the_check(client: TestClient) -> None:
    page = client.get("/pipelines/flat-boxes/frames").text
    sample = unescape(page.split("data-vw-python>")[1].split("</pre>")[0])

    assert "This pipeline has none yet" in page and "process_stages" not in page
    source = f'{sample}\n\nLABELS = ["target"]\n'
    assert allowlist.check({"mine.py": source}, "mine") == []
    assert structure.check(source, "mine.py") == []
    assert structure.stages(source) == ("mask",)


def test_the_stages_of_a_frame_are_drawn_on_request(client: TestClient) -> None:
    page = client.get(f"{PIECES}/frames").text
    assert "data-vw-stages" in page and "This pipeline has none" not in page

    drawn = client.get(f"{PIECES}/stages?frame=2.png&stage=shapes").text
    image = client.get(f"{PIECES}/stage-image?frame=2.png&stage=shapes")

    assert "stage-image?frame=2.png&amp;stage=foreground" in drawn
    assert 'alt="Stage shapes of 2.png"' in drawn
    assert image.headers["content-type"] == "image/png" and image.content.startswith(b"\x89PNG")


@pytest.mark.parametrize(
    "path",
    ["stages?frame=nope.png", "stage-image?frame=1.png&stage=nope"],
)
def test_an_unknown_frame_or_stage_is_not_found(client: TestClient, path: str) -> None:
    assert client.get(f"{PIECES}/{path}").status_code == 404


def test_stages_follow_the_settings(client: TestClient) -> None:
    image = f"{PIECES}/stage-image?frame=1.png&stage=shapes"
    before = client.get(image).content

    client.post(f"{PIECES}/config", data={"min_size": "500", "min_score": "0.6"})

    assert client.get(image).content != before
