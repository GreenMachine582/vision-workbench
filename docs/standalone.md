[← Back to README](../README.md)

# 🚀 Use Vision Workbench on its own

This guide needs nothing but this repo. You will install Vision Workbench, check the example
pipeline, write a pipeline of your own, run it on images, and then do the same in a container.

**Pipelines are code you trust.** Loading one runs its Python with your permissions. Installing one
is like installing any other package. A container is a tidy way to ship a pipeline, not a reason to
run one from someone you don't trust.

What exists today is the contract, the Python API, and the commands `vision list`, `vision validate`
and `vision run`. The [roadmap](roadmap.md) says what comes next.

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and git. The commands are the
same in Windows PowerShell and a Linux shell, except where the guide says otherwise.

### Without cloning

```sh
mkdir vision-demo
cd vision-demo
uv venv --python 3.12
uv pip install "vision-workbench[images] @ git+https://github.com/GreenMachine582/vision-workbench"
uv run vision --help
```

`[images]` is an optional extra that adds Pillow, which `vision run` needs to read image files.
Without it you get only numpy and pydantic, which is enough for everything else.

That installs the newest commit on `main`. For repeatable installs, add `@` and a commit, or a
release tag from the [releases page](https://github.com/GreenMachine582/vision-workbench/releases)
once there is one: `...vision-workbench@v0.1.0`.

The package isn't on PyPI, so always install it from git or a clone, and before any pipeline that
depends on it. A plain `pip install vision-workbench` would not get this project.

### From a clone

```sh
git clone https://github.com/GreenMachine582/vision-workbench
cd vision-workbench
uv sync
uv run vision validate flat-boxes
```

A clone also installs the example, so you can skip the next step.

## Check the example pipeline

`flat-boxes` finds flat-coloured boxes on a plain background. In `vision-demo`:

```sh
uv pip install "flat-boxes @ git+https://github.com/GreenMachine582/vision-workbench#subdirectory=examples/flat-boxes"
uv run vision validate flat-boxes
```

```text
load: ok, contract 0, 3 labels
schemas: ok
blank frame: ok, 0 observations
flat-boxes is valid
```

`vision validate` loads the pipeline, checks its schemas and runs it on one blank frame. It exits
with 0 when the pipeline is valid and 1 when it isn't. It doesn't tell you whether the pipeline is
any good at its job.

`vision list` shows what is installed, without importing it:

```sh
uv run vision list
```

```text
NAME        PACKAGE     VERSION
flat-boxes  flat-boxes  0.0.0
```

Two packages that offer the same name are both listed and marked `duplicate`. Neither can be used
until you uninstall one.

## Write your own pipeline

A pipeline is a normal Python package with an entry point. This one, `brightness`, labels a whole
image as dark or bright. Make these three files inside `vision-demo`.

`brightness/pyproject.toml`

```toml
[project]
name = "brightness"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["numpy>=2", "vision-workbench"]

[project.entry-points."vision.pipelines"]
brightness = "brightness:pipeline"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/brightness"]
```

`brightness/src/brightness/__init__.py`

```python
"""Label a whole image as dark or bright."""

from pydantic import BaseModel, ConfigDict

from vision_workbench.contracts import Frame, Observation, Refusal, Result


class Data(BaseModel):
    """What each observation's `data` holds."""

    model_config = ConfigDict(extra="forbid")

    mean: float


class Config(BaseModel):
    """What `open` accepts."""

    model_config = ConfigDict(extra="forbid")

    dark_below: float = 85
    bright_above: float = 170


class Session:
    def __init__(self, config: Config) -> None:
        self.config = config

    def process(self, frame: Frame) -> Result:
        height, width, _ = frame.pixels.shape
        if height < 8 or width < 8:
            refusal = Refusal(code="too_small", detail=f"{width}x{height} is under 8x8")
            return Result(frame_id=frame.frame_id, status="refused", refusal=refusal)

        mean = float(frame.pixels.mean())
        label = None  # in between: abstain rather than guess
        if mean < self.config.dark_below:
            label = "dark"
        elif mean > self.config.bright_above:
            label = "bright"
        seen = Observation(key="image", kind="brightness", label=label, data={"mean": mean})
        return Result(frame_id=frame.frame_id, status="ok", observations=(seen,))

    def close(self) -> None:
        pass


class Pipeline:
    contract = 0
    labels = ("dark", "bright")
    data_model = Data
    config_model = Config

    def open(self, config: Config | None = None) -> Session:
        return Session(config or Config())


pipeline = Pipeline()
```

`brightness/Dockerfile` (only needed for the container section)

```dockerfile
FROM vision-workbench
USER root
COPY . /tmp/pipeline
RUN pip install --no-cache-dir "vision-workbench[images]" /tmp/pipeline && rm -rf /tmp/pipeline
USER vision
```

Install it and check it:

```sh
uv pip install ./brightness
uv run vision validate brightness
```

After you change the code, install it again with
`uv pip install --reinstall-package brightness ./brightness`. Or use
`uv pip install -e ./brightness` once, and your edits take effect straight away.

## Run it on images

`make_frames.py` makes four small test images. Skip it if you have images of your own.

```python
from pathlib import Path

from PIL import Image

folder = Path("frames")
folder.mkdir(exist_ok=True)
Image.new("RGB", (64, 48), (10, 10, 10)).save(folder / "night.png")
Image.new("RGB", (64, 48), (240, 240, 240)).save(folder / "day.png")
Image.new("RGB", (64, 48), (128, 128, 128)).save(folder / "dusk.png")
Image.new("RGB", (4, 4), (10, 10, 10)).save(folder / "speck.png")
```

`vision run` takes a pipeline, an image or a folder, and a folder for the results:

```sh
uv run python make_frames.py
uv run vision run brightness frames out
```

```text
day.png: ok, observations: 1, abstained: 0
dusk.png: ok, observations: 1, abstained: 1
night.png: ok, observations: 1, abstained: 0
speck.png: refused, too_small: 4x4 is under 8x8
images: 4, read: 3, refused: 1, failed: 0
```

**Which images.** A folder is searched with its subfolders for `.bmp`, `.jpg`, `.jpeg`, `.png`,
`.tif`, `.tiff` and `.webp` files. Other files are ignored.

**Order.** One session handles every image, and a session may remember things between frames, such
as a calibration, so the order can matter. Images go in name order, folder by folder, compared
character by character. It is the same on Windows and Linux. Capitals come before small letters, and
`frame10.png` comes before `frame2.png`, so pad numbers with zeros: `frame02.png`.

**Results.** Each image gets one JSON file, named after the whole file name: `frames/a/cat.png`
gives `out/a/cat.png.json`. The images' old results and overlays are deleted at the start of a run, so
what you find for one of them is always from the last run. Results for images you have since removed
stay. The results folder can't be inside the folder of images.

**Colour.** Images are turned upright using their EXIF data and converted to 8-bit RGB. Transparent
areas are laid over black. 16-bit PNGs keep the top 8 bits. Other 16-bit greyscale files, and
floating-point ones, fail with a message, because nothing in them says which value is white. Colour
profiles are ignored.

**When something goes wrong.** An image that can't be read is reported, counted as failed and
skipped, and the run goes on. If the pipeline raises, or returns an invalid result, the run stops
there, because its session may be broken. The results already written are kept.

| Exit code | Meaning |
|---|---|
| 0 | Every image was read or refused |
| 1 | At least one image, or the pipeline, failed |
| 2 | Nothing was run: a missing path, no images, an unknown pipeline, a bad config or a missing extra |

### See the results

Add `--overlays` to also get each image with its result drawn on it, as `a/cat.png.overlay.png`
next to `a/cat.png.json`. `flat-boxes` shows it best, on a drawing.

`make_drawing.py` makes one:

```python
from PIL import Image

drawing = Image.new("RGB", (480, 160), "white")
drawing.paste((255, 0, 0), (20, 20, 160, 90))
drawing.paste((0, 0, 255), (200, 40, 300, 140))
drawing.paste((128, 128, 128), (340, 20, 440, 80))
drawing.paste((0, 255, 0), (30, 120, 42, 132))
drawing.save("drawing.png")
```

```sh
uv run python make_drawing.py
uv run vision run flat-boxes drawing.png out-boxes --overlays
```

![The drawing with an outline round each box, and a legend underneath](images/overlay.png)

- **Colours** belong to labels. They are the same for every image, as long as the pipeline's list
  of labels doesn't change.
- **Outlines** are drawn just inside each polygon, so touching ones don't cover each other.
- **Abstentions** have a black and white dashed outline and a `?`.
- **Text** is left out where it would hide what is inside the outline. The panel underneath says how
  often.
- **The panel** also shows a refusal's code, and lists what has no outline to draw, such as a label
  for the whole image. Past 40 of those it gives the number of the rest.

### Change the settings

Put them in a JSON file. They are checked against the pipeline's `config_model`.

`strict.json` calls an image dark only when it is almost black:

```json
{
  "dark_below": 5
}
```

```sh
uv run vision run brightness frames/night.png out-strict --config strict.json
```

```text
night.png: ok, observations: 1, abstained: 1
images: 1, read: 1, refused: 0, failed: 0
```

## Read a result

`out/dusk.png.json` holds this:

```json
{
  "frame_id": "dusk.png",
  "status": "ok",
  "spaces": [],
  "observations": [
    {
      "key": "image",
      "kind": "brightness",
      "label": null,
      "score": null,
      "polygon": [],
      "data": {
        "mean": 128.0
      }
    }
  ],
  "refusal": null
}
```

| Outcome | How it looks | What it means |
|---|---|---|
| Named | `status` is `ok`, and the observation has a `label` | The pipeline saw it and named it |
| Abstained | `status` is `ok`, and `label` is `null` | It saw something but won't guess what |
| Nothing found | `status` is `ok`, and `observations` is empty | It read the frame and saw nothing |
| Refused | `status` is `refused`, and `refusal` has a `code` and `detail` | It couldn't read the frame, so nothing is known about it |

Treat a refusal and an empty result differently: only the empty one says there was nothing there. An
exception is neither. It is a bug in the pipeline.

`score` and `polygon` are optional. `polygon` is in image pixels, as (x, y). `spaces` holds named
planes, such as a page or a board, each with a 3x3 matrix that maps its points to image pixels.
[Architecture](architecture.md) has the full rules.

A pipeline may [revise earlier results](architecture.md#revising-earlier-results) after the last image. `vision run`
then overwrites those files and prints a `revised:` line for each.

## Common errors

| Message | What to do |
|---|---|
| `no pipeline named 'x'; installed: ...` | Install the pipeline into this environment, or fix the name: `vision list` shows them. The name is the entry point's, not the package's |
| `2 pipelines are named 'x': ...` | Uninstall one of the two packages it lists |
| `'x' needs contract 1; this runtime supports 0` | Use versions of the pipeline and Vision Workbench that share a contract |
| `'x' names the class Pipeline; its entry point must name an instance` | Point the entry point at an object, such as `pipeline = Pipeline()` |
| `'x' (...) failed to load: ModuleNotFoundError: ...` | Add the missing package to the pipeline's `dependencies` and install it again |
| `undeclared label 'x'` | Add the label to the pipeline's `labels` |
| `data doesn't match ...` | Make the observation's `data` fit the pipeline's `data_model` |
| `reading images needs the optional extra` ... | Install `vision-workbench[images]`, from git as above |
| `no such file or folder: ...` or `no images in ...` | Check the path. In a container, check the `-v` mounts too |
| `... not a readable image: ...` | The file is damaged, or isn't really an image |
| `... its pixels are I;16, not 8-bit` ... | Convert the image to 8-bit yourself, choosing which value is white |

## Use a container

You need Docker, with Linux containers. Build the image from a clone of this repo. In the clone:

```sh
docker build -t vision-workbench .
docker build -t flat-boxes examples/flat-boxes
docker run --rm flat-boxes validate flat-boxes
```

Each [release](https://github.com/GreenMachine582/vision-workbench/releases) also publishes the first
of those images, for amd64 and arm64. If that page lists no release yet, there is nothing to pull.
Otherwise, put a release's version in place of `VERSION`, without the `v`:

```sh
docker pull ghcr.io/greenmachine582/vision-workbench:VERSION
docker tag ghcr.io/greenmachine582/vision-workbench:VERSION vision-workbench
```

The second line gives it the name that the Dockerfiles here build on. `latest` is the newest release
that isn't a prerelease. If the pull is denied, the package hasn't been made public: build from a
clone instead.

The `vision-workbench` image holds the `vision` command and nothing to run it on. Each pipeline gets
an image of its own on top, like the `brightness/Dockerfile` above. It installs as root, then goes
back to the `vision` user that the image runs as. Back in `vision-demo`:

```sh
docker build -t brightness ./brightness
docker run --rm brightness validate brightness
```

`vision-workbench[images]` in that Dockerfile adds the extra that reads images. The base image doesn't
have it. The package itself is already there, so pip only adds Pillow. The line works only in an
image built on `vision-workbench`: anywhere else, pip would look for the package on PyPI.

To run it on images, mount the frames read-only and an output folder. In PowerShell:

```powershell
mkdir -Force out
docker run --rm -v "${PWD}/frames:/work/frames:ro" -v "${PWD}/out:/work/out" brightness run brightness frames out
```

On Linux, also run as yourself, so the container can write to your folder and you own the results:

```sh
mkdir -p out
docker run --rm --user "$(id -u):$(id -g)" -v "${PWD}/frames:/work/frames:ro" -v "${PWD}/out:/work/out" brightness run brightness frames out
```

Create `out` first: otherwise Docker on Linux creates it as root, and nothing can be written to it.
The container needs no network to run, so you can add `--network none`.
