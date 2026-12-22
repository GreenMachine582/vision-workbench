"""`vision run`: which images it takes, how it reads them, what it writes and how it exits."""

import json
import struct
import zlib
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from pydantic import BaseModel, ConfigDict

from vision_workbench import cli
from vision_workbench.contracts import Frame, Refusal, Result
from vision_workbench.images import ImageError, find_images, read_image

RED, BLUE = (255, 0, 0), (0, 0, 255)


class Data(BaseModel):
    pass


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = 1


class Recorder:
    """A pipeline that notes what it is given, and does what `outcomes` says for a frame."""

    contract = 0
    labels = ("red",)
    data_model = Data
    config_model = Config

    def __init__(self, outcomes: dict[str, Any] | None = None) -> None:
        self.outcomes = outcomes or {}
        self.seen: list[str] = []
        self.configs: list[Any] = []
        self.closed = 0
        self.close_error: Exception | None = None

    def open(self, config: Any = None) -> "Recorder":
        self.configs.append(config)
        return self

    def process(self, frame: Frame) -> Any:
        self.seen.append(frame.frame_id)
        outcome = self.outcomes.get(frame.frame_id)
        if isinstance(outcome, Exception):
            raise outcome
        if outcome == "refuse":
            refusal = Refusal(code="no", detail="not today")
            return Result(frame_id=frame.frame_id, status="refused", refusal=refusal)
        return outcome or Result(frame_id=frame.frame_id, status="ok")

    def close(self) -> None:
        self.closed += 1
        if self.close_error:
            raise self.close_error


@pytest.fixture
def frames(tmp_path: Path) -> Path:
    folder = tmp_path / "frames"
    folder.mkdir()
    return folder


def save(path: Path, color: tuple[int, int, int] = RED) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (3, 2), color).save(path)


def run(monkeypatch: pytest.MonkeyPatch, pipeline: Recorder, *args: str | Path) -> int:
    monkeypatch.setattr(cli, "load_pipeline", lambda name: pipeline)
    return cli.main(["run", "p", *map(str, args)])


def written(output: Path) -> list[str]:
    return sorted(p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file())


# --- which images, in which order


def test_a_folder_is_read_in_a_fixed_order_and_nothing_collides(
    monkeypatch: pytest.MonkeyPatch, frames: Path, tmp_path: Path
) -> None:
    # By part, so folder `a` comes before `a-b` although "-" sorts before "/".
    order = ["B.png", "a/b.png", "a/c/d.PNG", "a-b/z.png", "a.jpg", "a.png"]
    order += ["frame10.png", "frame2.png"]
    for name in reversed(order):
        save(frames / name)
    (frames / "notes.txt").write_text("not an image", encoding="utf-8")
    pipeline = Recorder()
    assert run(monkeypatch, pipeline, frames, tmp_path / "out") == 0
    assert pipeline.seen == order
    assert written(tmp_path / "out") == sorted(f"{name}.json" for name in order)
    assert len(pipeline.configs) == pipeline.closed == 1


def test_a_single_image_may_have_any_extension(frames: Path) -> None:
    Image.new("RGB", (1, 1)).save(frames / "shot.data", "PNG")
    assert list(find_images(frames / "shot.data")) == ["shot.data"]


# --- reading


def png16(color_type: int, *samples: int, extra: tuple[bytes, bytes] | None = None) -> bytes:
    """A 16-bit PNG, one pixel high. Pillow can't write 16-bit colour."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data)
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    width = len(samples) // (3 if color_type == 2 else 1)
    row = b"\0" + struct.pack(f">{len(samples)}H", *samples)
    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            chunk(b"IHDR", struct.pack(">IIBBBBB", width, 1, 16, color_type, 0, 0, 0)),
            chunk(*extra) if extra else b"",
            chunk(b"IDAT", zlib.compress(row)),
            chunk(b"IEND", b""),
        ]
    )


def test_greyscale_palette_and_bilevel_become_rgb(frames: Path) -> None:
    Image.new("L", (1, 1), 77).save(frames / "grey.png")
    colour = Image.new("RGB", (1, 1), (9, 8, 7))
    colour.convert("P", palette=Image.Palette.ADAPTIVE).save(frames / "palette.png")
    Image.new("1", (1, 1), 1).save(frames / "bilevel.png")
    assert read_image(frames / "grey.png").tolist() == [[[77, 77, 77]]]
    assert read_image(frames / "palette.png").tolist() == [[[9, 8, 7]]]
    assert read_image(frames / "bilevel.png").tolist() == [[[255, 255, 255]]]


def test_transparent_areas_are_laid_over_black(frames: Path) -> None:
    image = Image.new("RGBA", (3, 1), (200, 100, 50, 255))
    image.putpixel((1, 0), (200, 100, 50, 0))
    image.putpixel((2, 0), (200, 100, 50, 128))
    image.save(frames / "alpha.png")
    solid, clear, half = read_image(frames / "alpha.png")[0].tolist()
    assert solid == [200, 100, 50]
    assert clear == [0, 0, 0]
    assert half == pytest.approx([100, 50, 25], abs=1)

    Image.new("RGB", (1, 1), RED).save(frames / "keyed.png", transparency=RED)
    assert read_image(frames / "keyed.png").tolist() == [[[0, 0, 0]]]


def test_a_phone_photo_is_turned_upright(frames: Path) -> None:
    image = Image.new("RGB", (32, 16), RED)
    image.paste(BLUE, (16, 0, 32, 16))
    exif = Image.Exif()
    exif[0x0112] = 6  # turn it a quarter clockwise to see it upright
    image.save(frames / "phone.jpg", exif=exif, quality=95)
    pixels = read_image(frames / "phone.jpg")
    assert pixels.shape == (32, 16, 3)
    assert pixels[2, 8].tolist() == pytest.approx(RED, abs=3)
    assert pixels[-3, 8].tolist() == pytest.approx(BLUE, abs=3)


def test_16_bit_png_is_scaled_not_clipped(frames: Path) -> None:
    (frames / "grey.png").write_bytes(png16(0, 0, 256, 0x80FF, 65535))
    grey = read_image(frames / "grey.png")
    assert grey.dtype == np.uint8
    assert grey[0].tolist() == [[v] * 3 for v in (0, 1, 128, 255)]
    (frames / "colour.png").write_bytes(png16(2, 0x1234, 0x80FF, 65535))
    assert read_image(frames / "colour.png").tolist() == [[[0x12, 0x80, 255]]]


def test_images_with_no_known_white_are_refused(frames: Path) -> None:
    Image.fromarray(np.full((1, 1), 4095, np.uint16)).save(frames / "scan.tif")
    Image.fromarray(np.full((1, 1), 0.5, np.float32)).save(frames / "float.tif")
    for name in ("scan.tif", "float.tif"):
        with pytest.raises(ImageError, match="not 8-bit"):
            read_image(frames / name)
    keyed = png16(0, 5, extra=(b"tRNS", struct.pack(">H", 5)))
    (frames / "keyed.png").write_bytes(keyed)
    with pytest.raises(ImageError, match="transparent colour"):
        read_image(frames / "keyed.png")


def test_a_file_with_several_images_is_refused(frames: Path) -> None:
    pages = [Image.new("RGB", (1, 1), color) for color in (RED, BLUE)]
    pages[0].save(frames / "pages.tif", save_all=True, append_images=pages[1:])
    with pytest.raises(ImageError, match="several images"):
        read_image(frames / "pages.tif")


# --- outcomes and exit codes


def test_refusals_dont_fail_the_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], frames: Path
) -> None:
    save(frames / "a.png")
    save(frames / "b.png")
    out = frames.parent / "out"
    assert run(monkeypatch, Recorder({"b.png": "refuse"}), frames, out) == 0
    assert capsys.readouterr().out.splitlines() == [
        "a.png: ok, observations: 0, abstained: 0",
        "b.png: refused, no: not today",
        "images: 2, read: 1, refused: 1, failed: 0",
    ]
    assert json.loads((out / "b.png.json").read_text(encoding="utf-8"))["status"] == "refused"


def test_a_damaged_image_fails_but_the_rest_still_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], frames: Path
) -> None:
    save(frames / "a.png")
    (frames / "b.png").write_bytes((frames / "a.png").read_bytes()[:40])
    (frames / "c.png").write_text("hello", encoding="utf-8")
    save(frames / "d.png")
    out = frames.parent / "out"
    out.mkdir()
    (out / "b.png.json").write_text("from an earlier run", encoding="utf-8")
    (out / "mine.txt").write_text("keep", encoding="utf-8")
    pipeline = Recorder()
    assert run(monkeypatch, pipeline, frames, out) == 1
    assert pipeline.seen == ["a.png", "d.png"]
    captured = capsys.readouterr()
    assert "error: b.png: not a readable image" in captured.err
    assert "error: c.png: not a readable image" in captured.err
    assert captured.out.splitlines()[-1] == "images: 4, read: 2, refused: 0, failed: 2"
    assert written(out) == ["a.png.json", "d.png.json", "mine.txt"]


@pytest.mark.parametrize(
    ("outcome", "message"),
    [
        (RuntimeError("boom"), "error: b.png: stopped: RuntimeError: boom"),
        ("not a result", "error: b.png: stopped: InvalidResultError: process returned str"),
    ],
)
def test_a_pipeline_failure_stops_the_run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    frames: Path,
    outcome: Any,
    message: str,
) -> None:
    for name in ("a.png", "b.png", "c.png", "d.png"):
        save(frames / name)
    out = frames.parent / "out"
    pipeline = Recorder({"b.png": outcome})
    assert run(monkeypatch, pipeline, frames, out) == 1
    assert pipeline.seen == ["a.png", "b.png"]
    assert pipeline.closed == 1
    captured = capsys.readouterr()
    assert message in captured.err
    summary = "images: 4, read: 1, refused: 0, failed: 1, not run: 2"
    assert captured.out.splitlines()[-1] == summary
    assert written(out) == ["a.png.json"]


def test_a_failure_to_close_fails_the_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], frames: Path
) -> None:
    save(frames / "a.png")
    pipeline = Recorder()
    pipeline.close_error = RuntimeError("stuck")
    assert run(monkeypatch, pipeline, frames, frames.parent / "out") == 1
    captured = capsys.readouterr()
    assert "closing the session: stopped: RuntimeError: stuck" in captured.err
    assert captured.out.splitlines()[-1] == "images: 1, read: 1, refused: 0, failed: 0"


def test_a_failed_write_leaves_no_partial_file(
    monkeypatch: pytest.MonkeyPatch, frames: Path
) -> None:
    save(frames / "a.png")

    def broken(self: Path, target: Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", broken)
    assert run(monkeypatch, Recorder(), frames, frames.parent / "out") == 1
    assert written(frames.parent / "out") == []


# --- nothing is run


def test_bad_input_and_output_paths(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], frames: Path
) -> None:
    pipeline = Recorder()
    out = frames.parent / "out"
    assert run(monkeypatch, pipeline, frames.parent / "nope", out) == 2
    assert "no such file or folder" in capsys.readouterr().err
    assert run(monkeypatch, pipeline, frames, out) == 2
    assert "no images in" in capsys.readouterr().err
    save(frames / "a.png")
    for inside in (frames, frames / "results"):
        assert run(monkeypatch, pipeline, frames, inside) == 2
        assert "is inside the input folder" in capsys.readouterr().err
    assert run(monkeypatch, pipeline, frames / "a.png", frames / "a.png") == 2
    assert pipeline.configs == []
    assert not out.exists()
    assert written(frames) == ["a.png"]


def test_an_unknown_pipeline(capsys: pytest.CaptureFixture[str], frames: Path) -> None:
    save(frames / "a.png")
    out = frames.parent / "out"
    assert cli.main(["run", "nope", str(frames), str(out)]) == 2
    assert "no pipeline named 'nope'" in capsys.readouterr().err
    assert not out.exists()


def test_config_is_checked_and_passed_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], frames: Path
) -> None:
    save(frames / "a.png")
    out = frames.parent / "out"
    config = frames.parent / "config.json"
    pipeline = Recorder()
    config.write_text('{"limit": 5}', encoding="utf-8-sig")  # as Windows PowerShell writes it
    assert run(monkeypatch, pipeline, frames, out, "--config", config) == 0
    assert run(monkeypatch, pipeline, frames, out) == 0
    assert pipeline.configs == [Config(limit=5), None]
    capsys.readouterr()
    for bad in ('{"limit": "x"}', '{"other": 1}', "{"):
        config.write_text(bad, encoding="utf-8")
        assert run(monkeypatch, pipeline, frames, out, "--config", config) == 2
        assert "isn't a valid config" in capsys.readouterr().err
    assert run(monkeypatch, pipeline, frames, out, "--config", frames / "none.json") == 2
    assert len(pipeline.configs) == 2


def test_a_pipeline_that_wont_open(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], frames: Path
) -> None:
    class Shut(Recorder):
        def open(self, config: Any = None) -> Recorder:
            raise RuntimeError("no camera")

    save(frames / "a.png")
    assert run(monkeypatch, Shut(), frames, frames.parent / "out") == 2
    assert "p didn't open: RuntimeError: no camera" in capsys.readouterr().err
