[← Back to README](../README.md)

# 🖥️ The app

The browser app is at an early stage. The pipeline pages show its components with **made-up data**, to settle how
they look and behave. It doesn't run a pipeline yet. The one real thing it does is
[edit and save source](#editing-code). The other screens come with the app phase of the [roadmap](roadmap.md).

## Run it

In a clone of this repo:

```sh
uv sync
uv run python -m vision_workbench.app
```

Then open <http://127.0.0.1:8790>. `--port` picks another port.

To edit the source of your own pipelines, name the folder that holds their projects:

```sh
uv run python -m vision_workbench.app --pipelines path/to/folder
```

Then open the address it prints, which carries the key that saving needs.

There is no login, so it listens on 127.0.0.1 only. It also refuses requests that name another host, and requests that
other sites make your browser send.

## Pages

The app manages every installed pipeline. The list is the home page, and each pipeline has its own tabs, because
config, stages, scores and source belong to one pipeline.

| Page | Shows |
|---|---|
| Pipelines | Each pipeline, its package and labels, and whether it has been scored |
| New pipeline | A name, and the source a new pipeline starts from. Nothing is created yet |
| Frames | A folder's frames, one with its outlines, and its observations. Try `game-002` on each pipeline |
| Config | A form made from that pipeline's config model. On `tictactoe-pieces`, try a threshold of 2 |
| Stages | The named intermediate images a pipeline may offer. `tictactoe-pieces` offers none |
| Evaluation | Counts by label and split, and the frames that weren't right. `tictactoe-board` has no report |
| Code | A pipeline's source files in an editor, with a check of the code |
| Code (top bar) | With `--pipelines`, the projects in your folder, to edit and save |

On the Frames tab, selecting an outline or a row selects both. The up and down arrows step through the list, and
Escape clears the selection.

## Editing code

**Check code** parses what is in the editor and compares it with the allowlist, without running it.

With `--pipelines`, **Code** in the top bar lists each project in that folder: one with a `pyproject.toml` and its
packages under `src/`. **Save** writes straight to the file, so your own editor and git see it. It keeps the file's
line endings. The pipeline pages still show made-up source, and can't save it.

Save writes nothing unless all of this holds:

- The app was started with a pipeline folder. It only listens on 127.0.0.1.
- The request carries the key made at this start. It is printed after the `#` of the address, which the browser keeps
  to itself, and the page remembers it for that address. The checks on other sites don't stop other programs or users
  on the same machine. They can still read the source.
- The file is one the page lists: a `.py` file at the top of a package, still inside the folder after following
  links. `pyproject.toml` is never written, and no file is created.
- The file on disk is as it was when you opened it.
- The code keeps to the allowlist. A fault already in another file doesn't stop you; one your edit causes there does.

A Content-Security-Policy lets only the app's own scripts run, so that text from a pipeline can't act as one and save
code.

### What the code may use

Anything not listed in [`allowlist.py`](../src/vision_workbench/allowlist.py) is refused:

- **Imports:** `numpy` and `cv2` (each function by name, none that reads or writes a file), a few names from
  `pydantic`, `typing`, `numpy.typing`, `collections.abc`, `dataclasses` and `vision_workbench.contracts`, and names
  from the pipeline's own files.
- **Built-ins and attributes:** the listed ones, such as `len` and `.shape`, plus names the pipeline defines. A
  pipeline may not reuse a name that arrays or pydantic models already have, such as `copy` or `data`.
- **Syntax:** ordinary functions, classes, loops, `try`, `with`, `raise` and decorators. No `async`, `global`, `del`,
  `yield` or `match`.

To allow more, add the name to that file. Passing the check does **not** make code safe to run: it is a guard rail
against mistakes and obvious misuse. It judges `.py` files only, and `vision run` in a terminal doesn't use it.
`cv2` is allowed here, but the workbench doesn't install it: a pipeline that imports it must depend on it.

Saved code runs with all your permissions when something runs it, such as `vision run`. The app itself doesn't run
it yet. It will use a [worker process](architecture.md#running-a-pipeline-in-a-worker), which keeps a crash or a hang
from stopping the app but is **not a sandbox**.

## Components

The pages are thin: they hand data to the macros in
[`app/templates/components`](../src/vision_workbench/app/templates/components). Everything else comes from
[greentechhub-ui](https://github.com/GreenMachine582/greentechhub-ui).

| Macro | Draws |
|---|---|
| `vw_frame_view` | A frame with a result's outlines, and the overlay, opacity and zoom controls |
| `vw_observation_list` | A result's observations, with their data |
| `vw_frame_list`, `vw_result_badge` | Frames, each marked ok, abstained, refused or nothing seen |
| `vw_schema_form` | A form for the fields that `app/forms.py` reads from a schema |
| `vw_stage_strip` | Numbered thumbnails of stages |
| `vw_pipeline_tabs` | The sections of one pipeline, as links |
| `vw_code_editor` | A plain editor with line numbers and a check of the code, without highlighting |
| `vw_filter_links` | A one-of-many filter, each choice with its own address |

The files of your folder are read and written by `app/workspace.py`.

A component knows nothing about any one pipeline or page, so that it can move to a shared package later. Their styles
and script are in [`app/static/components`](../src/vision_workbench/app/static/components). Keep made-up data in
`app/sample.py` and in the pages.
