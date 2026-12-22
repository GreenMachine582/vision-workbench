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

| Page | Shows |
|---|---|
| Frames | A folder's frames, one with its outlines, and its observations. `game-002` is refused and `game-003` is empty |
| Config | A form made from a config model's schema, with the model's own errors. Try a threshold of 2 |
| Stages | The named intermediate images a pipeline may offer |
| Evaluation | Counts by label and split, and the frames that weren't right |

On the Frames page, selecting an outline or a row selects both. The up and down arrows step through the list, and
Escape clears the selection.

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
| `vw_filter_links` | A one-of-many filter, each choice with its own address |

A component knows nothing about any one pipeline or page, so that it can move to a shared package later. Their styles
and script are in [`app/static/components`](../src/vision_workbench/app/static/components). Keep made-up data in
`app/sample.py` and in the pages.
