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
    env.install(f"vision-workbench[images] @ {REPO.as_uri()}")
    env.install("./brightness", REPO / "examples" / "flat-boxes")
    return env


def test_the_guides_pipeline_is_valid(demo: ConsumerEnv) -> None:
    assert "brightness is valid" in demo.run([demo.vision, "validate", "brightness"])


def shown(output: str) -> bool:
    return f"```text\n{output}```" in GUIDE.read_text(encoding="utf-8")


def test_the_guides_run_gives_the_output_it_shows(demo: ConsumerEnv) -> None:
    demo.run([demo.python, "make_frames.py"])
    printed = demo.run([demo.vision, "run", "brightness", "frames", "out"])
    assert len(printed.splitlines()) == 5
    assert shown(printed)

    written = {path.name for path in (demo.root / "out").iterdir()}
    assert written == {f"{name}.png.json" for name in ("day", "dusk", "night", "speck")}
    result = json.loads((demo.root / "out" / "dusk.png.json").read_text(encoding="utf-8"))
    assert result == json.loads(guide_blocks()["out/dusk.png.json"])


def test_the_guides_config_changes_the_outcome(demo: ConsumerEnv) -> None:
    demo.run([demo.python, "make_frames.py"])
    command: list[str | Path] = [demo.vision, "run", "brightness", "frames/night.png", "out-strict"]
    assert "abstained: 0" in demo.run(command)
    printed = demo.run([*command, "--config", "strict.json"])
    assert "abstained: 1" in printed
    assert shown(printed)


def test_the_guides_drawing_gets_an_overlay(demo: ConsumerEnv) -> None:
    demo.run([demo.python, "make_drawing.py"])
    command: list[str | Path] = [
        demo.vision,
        "run",
        "flat-boxes",
        "drawing.png",
        "out-boxes",
        "--overlays",
    ]
    assert "observations: 4, abstained: 1" in demo.run(command)
    assert (demo.root / "out-boxes" / "drawing.png.overlay.png").is_file()
    assert (GUIDE.parent / "images" / "overlay.png").is_file()
