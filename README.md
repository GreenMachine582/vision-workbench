# 👁️ vision-workbench

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg?logo=opensourceinitiative&logoColor=white)](LICENSE)
[![Status: Pre-alpha](https://img.shields.io/badge/Status-Pre--alpha-orange.svg)](docs/roadmap.md)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12+-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-DE5FE9.svg?logo=uv&logoColor=white)](https://docs.astral.sh/uv/)
[![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF.svg?logo=githubactions&logoColor=white)](https://github.com/GreenMachine582/vision-workbench/actions/workflows/ci.yml)
[![pytest](https://img.shields.io/badge/pytest-0A9EDC.svg?logo=pytest&logoColor=white)](https://docs.pytest.org/)
[![Docker](https://img.shields.io/badge/Docker-2496ED.svg?logo=docker&logoColor=white)](docs/standalone.md#use-a-container)

## 🎯 Objective

Write a computer vision pipeline once, as an ordinary Python wheel, and use the same tools to check it and run it,
whatever it looks at.

A pipeline takes an image and says what it saw. vision-workbench finds the pipelines you have installed, runs them, and
checks what they return against a small contract. That contract lets a pipeline say "I don't know": it can leave
something unnamed, or refuse a frame it can't read, instead of guessing.

> [!NOTE]
> **Status: pre-alpha.** Listing, checking, running, testing, scoring and exporting pipelines work today, natively and in a container you build
> yourself. An early [app](docs/app.md) shows pipelines' results on a folder of images. The contract is at major 0, so it
> may change in any release. The rest of the app is planned: see the [roadmap](docs/roadmap.md).

## 🧩 Scope

| Part | What it gives you | Where |
|---|---|---|
| Contract | **What a pipeline and its host agree on:** frames in; observations, abstentions or a refusal out | `vision_workbench.contracts` |
| Runtime | **Pipelines found by name.** Each is checked when it loads, and so is every result | `vision_workbench.runtime` |
| Commands | **The same tools for every pipeline**, from a terminal or a container | `vision` |
| Example | **A small pipeline to copy from**, in a wheel of its own | [examples/flat-boxes](examples/flat-boxes) |
| Two together | **Two pipelines on one image**, and how to combine their results | [examples/tictactoe](examples/tictactoe) |

**Not goals:** detection algorithms, which belong in pipelines; application state, or deciding what to do about what was seen;
running pipelines you don't trust. Loading a pipeline runs its code, and a container doesn't change that.

## 🚀 Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and git. The commands are the same in PowerShell
and a Linux shell. This installs vision-workbench and the example pipeline into a new folder:

```sh
mkdir vision-demo
cd vision-demo
uv venv --python 3.12
uv pip install "vision-workbench[images] @ git+https://github.com/GreenMachine582/vision-workbench"
uv pip install "flat-boxes @ git+https://github.com/GreenMachine582/vision-workbench#subdirectory=examples/flat-boxes"
uv run vision list
uv run vision validate flat-boxes
```

Put some images in a folder called `frames`, and run the example on them:

```sh
uv run vision run flat-boxes frames out
```

Each image gets a JSON result in `out`. `flat-boxes` only understands plain drawings, so expect it to refuse a photo.
The [standalone guide](docs/standalone.md) goes on from here: write your own pipeline, read its results, and run it in
a container.

### Developing vision-workbench

```sh
git clone https://github.com/GreenMachine582/vision-workbench
cd vision-workbench
uv sync
uv run pytest
```

## ⌨️ Commands

| Command | Does |
|---|---|
| `vision list` | Show the installed pipelines and the packages they come from, without importing them |
| `vision validate <name>` | Load a pipeline, check its schemas, and run it on a blank frame |
| `vision run <name> <input> <output>` | Run a pipeline on an image or a folder, and write one JSON result for each image. Needs the `images` extra |
| `vision run ... --overlays` | Also write each image with its result drawn on it |
| `vision run ... --config <file>` | Use settings from a JSON file |
| `vision test <name> <index> <expected>` | Compare the results on a [dataset](docs/datasets.md) with recorded ones. `--record` records them |
| `vision evaluate <name> <index> <report>` | Score a pipeline on a dataset's reviewed labels, and write an accuracy report |
| `vision export <project> <output>` | Build a pipeline's wheel, only if it passes its [checks](docs/export.md) |

`vision <command> --help` has the details, and the guide lists the
[exit codes](docs/standalone.md#run-it-on-images).

## 📚 Docs

| Doc | Covers |
|---|---|
| [docs/standalone.md](docs/standalone.md) | 🚀 From an empty folder to a result: install, write a pipeline, run it, read the results, use Docker |
| [docs/app.md](docs/app.md) | 🖥️ The browser app: see pipelines' results on your images, and what isn't built yet |
| [docs/datasets.md](docs/datasets.md) | 🗂️ The index of a dataset: saved frames, their labels, and the split each session is in |
| [docs/export.md](docs/export.md) | 📦 Build a pipeline's wheel, once it passes its checks |
| [docs/architecture.md](docs/architecture.md) | 🏗️ The modules, what may import what, and how a pipeline is found, loaded, run and checked |
| [docs/decisions.md](docs/decisions.md) | ⚖️ Why it is built this way, and what was rejected |
| [docs/roadmap.md](docs/roadmap.md) | 🗺️ The phases, why they come in this order, and how each one is known to be finished |

## 🗺️ Status & Roadmap

Open work is in [TODO.md](TODO.md), and the reasons for its order are in the [roadmap](docs/roadmap.md). Releases will
be on the [Releases page](https://github.com/GreenMachine582/vision-workbench/releases). Branches, PRs and releasing are
in [CONTRIBUTING.md](CONTRIBUTING.md).

## 📄 Licence

[MIT](LICENSE) © 2026 Matthew Johnson
