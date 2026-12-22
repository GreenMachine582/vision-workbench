# Use Vision Workbench on its own

This guide needs nothing but this repo. You will install Vision Workbench, check the example
pipeline, write a pipeline of your own, run it on images from Python, and then do the same in a
container.

**Pipelines are code you trust.** Loading one runs its Python with your permissions. Installing one
is like installing any other package. A container is a tidy way to ship a pipeline, not a reason to
run one from someone you don't trust.

What exists today is the contract, the Python API, `vision list` and `vision validate`. There is no command that
runs a pipeline on images yet, so this guide uses a short script. The [roadmap](roadmap.md) says
what comes next.

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and git. The commands are the
same in Windows PowerShell and a Linux shell, except where the guide says otherwise.

### Without cloning

```sh
mkdir vision-demo
cd vision-demo
uv venv --python 3.12
uv pip install "vision-workbench @ git+https://github.com/GreenMachine582/vision-workbench"
uv run vision --help
```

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
RUN pip install --no-cache-dir /tmp/pipeline pillow && rm -rf /tmp/pipeline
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

Vision Workbench doesn't read image files itself. A `Frame` takes a numpy array: `uint8`, height x
width x 3, in RGB order. Pillow can make one:

```sh
uv pip install pillow
```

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

`run_images.py` runs a pipeline on every PNG in a folder and writes one JSON file for each.

```python
import sys
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image

from vision_workbench.contracts import Frame
from vision_workbench.runtime import load_pipeline, validate_result

name, frames, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
pipeline = load_pipeline(name)
with closing(pipeline.open()) as session:
    for path in sorted(frames.glob("*.png")):
        with Image.open(path) as image:
            frame = Frame(path.stem, np.asarray(image.convert("RGB")))
        result = validate_result(pipeline, frame, session.process(frame))
        (out / f"{path.stem}.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
        if result.refusal is not None:
            print(f"{path.stem}: refused, {result.refusal.code}: {result.refusal.detail}")
        for seen in result.observations:
            print(f"{path.stem}: {seen.key} = {seen.label or '(abstained)'}")
```

```sh
uv run python make_frames.py
uv run python run_images.py brightness frames out
```

```text
day: image = bright
dusk: image = (abstained)
night: image = dark
speck: refused, too_small: 4x4 is under 8x8
```

To change the settings, build the pipeline's own config and pass it to `open`:
`pipeline.open(pipeline.config_model(dark_below=20))`.

One session handles all the frames here. A session may remember things between frames, such as a
calibration, so the order can matter. Open a new session to start afresh.

## Read a result

`out/dusk.json` holds this:

```json
{
  "frame_id": "dusk",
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
planes, such as a game board, each with a 3x3 matrix that maps its points to image pixels.
[Architecture](architecture.md) has the full rules.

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
| `pixels must be uint8, not ...` or `pixels must be a non-empty HxWx3 array, not ...` | Convert the image to 8-bit RGB first, as `image.convert("RGB")` does above |

## Use a container

You need Docker, with Linux containers. No image is published yet, so build it from a clone. In the
clone:

```sh
docker build -t vision-workbench .
docker build -t flat-boxes examples/flat-boxes
docker run --rm flat-boxes validate flat-boxes
```

The `vision-workbench` image holds the `vision` command and nothing to run it on. Each pipeline gets
an image of its own on top, like the `brightness/Dockerfile` above. It installs as root, then goes
back to the `vision` user that the image runs as. Back in `vision-demo`:

```sh
docker build -t brightness ./brightness
docker run --rm brightness validate brightness
```

To run it on images, mount the frames read-only and an output folder. The image's command is
`vision`, so running a script needs `--entrypoint python`. In PowerShell:

```powershell
mkdir -Force out
docker run --rm --entrypoint python -v "${PWD}/run_images.py:/work/run_images.py:ro" -v "${PWD}/frames:/work/frames:ro" -v "${PWD}/out:/work/out" brightness run_images.py brightness frames out
```

On Linux, also run as yourself, so the container can write to your folder and you own the results:

```sh
mkdir -p out
docker run --rm --user "$(id -u):$(id -g)" --entrypoint python -v "${PWD}/run_images.py:/work/run_images.py:ro" -v "${PWD}/frames:/work/frames:ro" -v "${PWD}/out:/work/out" brightness run_images.py brightness frames out
```

Create `out` first: otherwise Docker on Linux creates it as root, and nothing can be written to it.
The container needs no network to run, so you can add `--network none`.
