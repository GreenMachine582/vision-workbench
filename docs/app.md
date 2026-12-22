[← Back to README](../README.md)

# 🖥️ The app

The browser app is at an early stage. It shows its components with **made-up data**, to settle how they look and
behave. It doesn't load or run a pipeline yet. The real screens come with the app phase of the
[roadmap](roadmap.md).

## Run it

In a clone of this repo:

```sh
uv sync
uv run python -m vision_workbench.app
```

Then open <http://127.0.0.1:8790>. `--port` picks another port.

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

On the Frames tab, selecting an outline or a row selects both. The up and down arrows step through the list, and
Escape clears the selection.

## Editing code

The editor shows made-up source. **Check code** parses it and compares it with the allowlist, without running it. **Save** is off: nothing you type is
kept, written to disk or run.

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

Saved code will go straight to the files of pipeline projects in a folder you point the app at, so your own editor and
git see it.

Running edited code means that a web page can run code on your computer, with all your permissions. A worker process
keeps a crash or a hang from stopping the app, but it is **not a sandbox**. So these come first:

- Editing is allowed only when the app is started with a pipeline folder, and is refused when it listens beyond
  127.0.0.1.
- A secret made at each start, part of the address the app prints, is needed to save or run. The checks on other sites
  don't stop other programs or users on the same machine.
- It writes only inside that folder, after following links, and refuses to overwrite a file that changed on disk since
  it was opened. Pipelines installed from anywhere else are read-only.
- A Content-Security-Policy stops text that came from a pipeline running as script in the page, which could then save
  code.
- Each pipeline runs in its own [worker process](architecture.md#running-a-pipeline-in-a-worker), with a time limit.
  The worker exists, and the app doesn't use it yet, so it runs no edited code.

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

A component knows nothing about any one pipeline or page, so that it can move to a shared package later. Their styles
and script are in [`app/static/components`](../src/vision_workbench/app/static/components). Keep made-up data in
`app/sample.py` and in the pages.
