"""Follow docs/standalone.md with the files it shows, so the guide can't drift from the code."""

import json
from pathlib import Path

import pytest
from consumer_env import REPO, ConsumerEnv
from guide import GUIDE, guide_blocks, write_guide_files


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> ConsumerEnv:
    env = ConsumerEnv(tmp_path_factory.mktemp("vision-demo"))
    write_guide_files(env.root)
    env.install(REPO)
    env.install("./brightness", "pillow")
    return env


def test_the_guides_pipeline_is_valid(demo: ConsumerEnv) -> None:
    assert "brightness is valid" in demo.run([demo.vision, "validate", "brightness"])


def test_the_guides_scripts_give_the_output_it_shows(demo: ConsumerEnv) -> None:
    demo.run([demo.python, "make_frames.py"])
    printed = demo.run([demo.python, "run_images.py", "brightness", "frames", "out"])
    assert len(printed.splitlines()) == 4
    assert f"```text\n{printed}```" in GUIDE.read_text(encoding="utf-8")

    written = {path.stem for path in Path(demo.root / "out").glob("*.json")}
    assert written == {"day", "dusk", "night", "speck"}
    shown = json.loads(guide_blocks()["out/dusk.json"])
    assert json.loads((demo.root / "out" / "dusk.json").read_text(encoding="utf-8")) == shown
