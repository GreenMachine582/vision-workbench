"""Saving edited code: who may, where it can write, and what stops it."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vision_workbench.app.server import create_app
from vision_workbench.app.workspace import Workspace, digest

KEY = "the-secret-made-at-this-start"
ORIGINAL = b"from .other import LIMIT\n\nx = LIMIT\n"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "pipelines"
    package = root / "demo" / "src" / "demo"
    package.mkdir(parents=True)
    (root / "demo" / "pyproject.toml").write_text('[project]\nname = "demo"\n')
    (package / "board.py").write_bytes(ORIGINAL)
    (package / "other.py").write_bytes(b"LIMIT = 1\n")
    return root


@pytest.fixture
def client(folder: Path) -> TestClient:
    return TestClient(create_app(folder, KEY), base_url="http://127.0.0.1:8790")


def board(folder: Path) -> Path:
    return folder / "demo" / "src" / "demo" / "board.py"


def save(
    client: TestClient,
    source: str,
    *,
    key: str = KEY,
    file: str = "demo/board.py",
    opened: str = digest(ORIGINAL),
    project: str = "demo",
) -> tuple[int, str]:
    reply = client.post(
        f"/code/{project}/save",
        data={"source": source, "file": file, "digest": opened},
        headers={"X-VW-Key": key},
    )
    return reply.status_code, reply.text


def test_the_folders_projects_and_files_are_listed(client: TestClient) -> None:
    assert "/code/demo" in client.get("/code").text
    page = client.get("/code/demo").text
    assert "made-up data" not in page
    assert "x = LIMIT" in page
    assert digest(ORIGINAL) in page
    assert KEY not in page


def test_a_pipeline_of_functions_is_told_how_to_fix_its_labels(tmp_path: Path) -> None:
    code = tmp_path / "demo" / "src" / "demo"
    code.mkdir(parents=True)
    entry = '[project.entry-points."vision.pipelines"]\ndemo = "demo.mine:pipeline"\n'
    (tmp_path / "demo" / "pyproject.toml").write_text('[project]\nname = "demo"\n' + entry)
    (code / "mine.py").write_text("")
    (code / "other.py").write_text("")
    client = TestClient(create_app(tmp_path, KEY), base_url="http://127.0.0.1:8790")

    def check(file: str, source: str) -> str:
        return client.post("/code/demo/check", data={"file": f"demo/{file}", "source": source}).text

    wrong = 'LABELS = ["cat"]\ndef run(image):\n    return found(label="dog")\n'
    reply = check("mine.py", wrong)
    assert "Line 3:" in reply and "Add it to LABELS" in reply
    assert "data-vw-fix" in reply and 'data-first="1"' in reply
    assert "data-vw-fix" not in check("mine.py", wrong.replace("dog", "cat"))
    # Another file is told of what is wrong with the pipeline's, with no button to change it here.
    beside = check("other.py", "x = 1\n")
    assert "<code>mine.py</code>" in beside and "data-vw-fix" not in beside


def test_a_save_writes_the_file(client: TestClient, folder: Path) -> None:
    status, text = save(client, "x = 2\r\n")  # a browser sends CRLF
    assert status == 200
    assert board(folder).read_bytes() == b"x = 2\n"
    assert f'data-vw-saved="{digest(b"x = 2" + bytes([10]))}"' in text
    assert not list(board(folder).parent.glob("*.tmp"))


def test_a_files_own_line_endings_are_kept(client: TestClient, folder: Path) -> None:
    board(folder).write_bytes(b"x = 1\r\n")
    assert save(client, "x = 2\n", opened=digest(b"x = 1\r\n"))[0] == 200
    assert board(folder).read_bytes() == b"x = 2\r\n"


@pytest.mark.parametrize("key", ["", "wrong", KEY[:-1]])
def test_saving_needs_the_key(client: TestClient, folder: Path, key: str) -> None:
    assert save(client, "x = 2\n", key=key)[0] == 403
    assert board(folder).read_bytes() == ORIGINAL


def test_a_file_changed_on_disk_is_not_overwritten(client: TestClient, folder: Path) -> None:
    board(folder).write_bytes(b"x = 3\n")
    status, text = save(client, "x = 2\n")
    assert status == 409
    assert "changed on disk" in text
    assert board(folder).read_bytes() == b"x = 3\n"


@pytest.mark.parametrize(
    "source",
    ["import os\n", "def (:\n", "# coding: utf-7\n# +AAo-import os\n"],
)
def test_what_is_not_allowed_is_not_saved(client: TestClient, folder: Path, source: str) -> None:
    status, text = save(client, source)
    assert status == 422
    assert "Not saved" in text
    assert board(folder).read_bytes() == ORIGINAL


def test_an_edit_that_breaks_another_file_is_not_saved(client: TestClient, folder: Path) -> None:
    status, text = save(client, "y = 1\n", file="demo/other.py", opened=digest(b"LIMIT = 1\n"))
    assert status == 422
    assert "board.py" in text


def test_a_fault_elsewhere_does_not_block_a_save(client: TestClient, folder: Path) -> None:
    (board(folder).parent / "bad.py").write_bytes(b"import os\n")
    assert save(client, "x = 2\n")[0] == 200


@pytest.mark.parametrize(
    "file",
    ["demo/new.py", "../pyproject.toml", "demo/../../pyproject.toml", "pyproject.toml", ""],
)
def test_only_a_listed_file_is_written(client: TestClient, folder: Path, file: str) -> None:
    status, _ = save(client, "x = 2\n", file=file)
    assert status == 409
    assert (folder / "demo" / "pyproject.toml").read_text().startswith("[project]")
    assert not (board(folder).parent / "new.py").exists()


def test_a_link_out_of_the_folder_is_not_followed(folder: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_bytes(b"x = 1\n")
    link = board(folder).parent / "link.py"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("this system won't make a symbolic link")
    assert "demo/link.py" not in Workspace(folder).projects()["demo"]


def test_without_a_folder_nothing_is_written(folder: Path) -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1:8790")
    assert "/code/demo" not in client.get("/pipelines").text
    assert save(client, "x = 2\n", key="")[0] == 404
    assert board(folder).read_bytes() == ORIGINAL


def test_another_site_cannot_save(client: TestClient, folder: Path) -> None:
    reply = client.post(
        "/code/demo/save",
        data={"source": "x = 2\n", "file": "demo/board.py", "digest": digest(ORIGINAL)},
        headers={"X-VW-Key": KEY, "Origin": "http://example.com"},
    )
    assert reply.status_code == 403
    assert board(folder).read_bytes() == ORIGINAL


def test_only_the_apps_own_scripts_may_run(client: TestClient) -> None:
    reply = client.get("/code/demo")
    policy = reply.headers["content-security-policy"]
    nonce = re.search(r"'nonce-([^']+)'", policy)
    assert nonce
    assert "script-src 'self' 'nonce-" in policy
    for tag in re.findall(r"<script[^>]*>", reply.text):
        assert f'nonce="{nonce[1]}"' in tag or 'src="/' in tag, tag


def test_source_is_shown_as_text(client: TestClient, folder: Path) -> None:
    board(folder).write_bytes(b"# </textarea><script>alert(1)</script>\n")
    assert "<script>alert(1)" not in client.get("/code/demo?file=demo/board.py").text


def test_an_init_with_nothing_to_edit_is_not_listed(client: TestClient, folder: Path) -> None:
    init = board(folder).parent / "__init__.py"
    init.write_bytes(b'"""The demo pipeline."""\n# nothing else\n')
    page = client.get("/code/demo").text
    assert "__init__.py" not in page
    assert "board.py" in page
    init.write_bytes(b"NAME = 1\n")
    assert "__init__.py" in client.get("/code/demo").text


def test_one_file_to_edit_is_shown_without_a_list(client: TestClient, folder: Path) -> None:
    (board(folder).parent / "other.py").unlink()
    (board(folder).parent / "__init__.py").write_bytes(b"")
    page = client.get("/code/demo").text
    assert "?file=" not in page
    assert "x = LIMIT" in page


def test_the_apps_pages_can_get_the_key(client: TestClient) -> None:
    reply = client.get("/key", headers={"Sec-Fetch-Site": "same-origin"})
    assert reply.text == KEY
    assert reply.headers["Cache-Control"] == "no-store"
    assert "access-control-allow-origin" not in reply.headers


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"},
        {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "no-cors"},
        {"Origin": "http://127.0.0.1:3000"},
        {"Origin": "https://example.com"},
        {"Origin": "null"},
        {"Host": "example.com:8790"},
    ],
)
def test_another_site_can_neither_get_the_key_nor_save(
    client: TestClient, folder: Path, headers: dict[str, str]
) -> None:
    assert client.get("/key", headers=headers).status_code == 403
    reply = client.post(
        "/code/demo/save",
        data={"source": "x = 2\n", "file": "demo/board.py", "digest": digest(ORIGINAL)},
        headers={**headers, "X-VW-Key": KEY},  # refused even if it had the key
    )
    assert reply.status_code == 403
    assert board(folder).read_bytes() == ORIGINAL


def test_there_is_no_key_to_get_when_nothing_is_written() -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1:8790")
    assert client.get("/key").status_code == 404
