[← Back to README](../README.md)

# 🖥️ The app

The browser app is at an early stage. It runs each installed pipeline on a folder of images and draws what it sees, you can [label frames](#labelling-frames) by correcting it, and it can
[edit and save the source](#editing-code) of your pipeline projects, and see a pipeline's
[scores](#evaluation) on your labels. Started with no options, the app shows its pages with **made-up data**.
The rest comes with the app phase of the [roadmap](roadmap.md).

## Run it

In a clone of this repo:

```sh
uv sync
uv run python -m vision_workbench.app --frames my-frames
```

Then open the address it prints, and [give each pipeline its folder](#your-frames). `--port` picks another port. With
no options at all, you get the preview with made-up data. `--installed` runs the installed pipelines
though no folder is given.
Outside a clone, install `vision-workbench[app]` next to your pipelines.

To edit the source of your own pipelines, name the folder that holds their projects:

```sh
uv run python -m vision_workbench.app --pipelines path/to/folder
```

Then open the address it prints.

To label frames, add `--label`:

```sh
uv run python -m vision_workbench.app --frames my-frames --label
```

The options work together. `--frames` is optional with either of the others.

There is no login, so it listens on 127.0.0.1 unless `--host` says otherwise. It also refuses requests that name
another host, and requests that other sites make your browser send. Neither check stops someone who can reach another
address you listen on, so only use `--host` behind something that limits who can. It can't be combined with `--pipelines`
or `--label`.

## Run it in a container

The image for this has the app and the example pipelines, which run on their own images. From a clone of this repo:

```sh
docker build --target app -t vision-workbench-app .
docker run --rm -p 127.0.0.1:8790:8790 vision-workbench-app
```

Then open `http://127.0.0.1:8790/pipelines`. To run every pipeline on your own images instead, mount their folder
read-only and name it:

```sh
docker run --rm -p 127.0.0.1:8790:8790 -v "${PWD}/my-frames:/frames:ro" vision-workbench-app --frames /frames
```

For another port, change both numbers and tell the app: `-p 127.0.0.1:9000:9000 vision-workbench-app --port 9000`.

**Always start the published port with `127.0.0.1:`.** The app has no login. Inside the container it has to listen on
`0.0.0.0` to be reached at all, so what limits who can use it is how the port is published. `-p 8790:8790` would offer
it to your whole network. Other containers on the same Docker network can reach it however it is published.

**In a container, you can inspect but not save.** The `--label` and `--pipelines` options are unavailable, and you cannot choose an image folder, because these operations require the app to listen on `127.0.0.1`.
Labelling, code editing, creating pipelines, choosing saved folders, and retaining evaluations therefore require [running the app directly](#run-it).
Evaluation can still read reviewed labels from a mounted folder. Settings configured on a pipeline's page persist only for the lifetime of the container.
To use a custom pipeline, install it in an image built `FROM vision-workbench-app`, as demonstrated for `vision` in the [standalone guide](standalone.md#use-a-container).

## Your frames

**Each pipeline has its own folder of images.** On a pipeline's page, choose **Browse…**, or paste the folder's full
path (in Explorer, **Copy as path** gives it), then **Use this folder**. A new pipeline can be given its folder as you create it. A
pipeline without one says so and runs on nothing.

**The examples come with images**, and are marked **Example** in the
list, to show what a pipeline looks like. Their images are in the `example_frames` folder of their package, such as
`examples/tictactoe/src/tictactoe/example_frames`. They run on those until you choose another folder, and **Use the
example images** goes back. Any pipeline can ship such a folder. Labels you save there are ignored by git here.

- The choices are remembered after a restart, by the pipeline's name, in `.vision-workbench/folders.json` in your
  home folder.
- `--frames` only offers a folder: the form starts with it filled in, and nothing runs on it until you choose it.
- Choosing a folder has the same guards as [saving code](#editing-code), because it says which files the app reads
  and shows. With `--host` set to another address nothing can be chosen, and every pipeline runs on `--frames`, or
  without it on its example images.

The list shows each installed pipeline and its folder. Opening one runs it over every image in the folder and its
subfolders, in the same order and in one session, as [`vision run`](standalone.md) does, with the pipeline's saved settings, or else its defaults. Frames are
drawn with their outlines, abstentions and refusals.

- **Reload** starts a new worker and runs the folder again, so that it sees code and images you have changed. Until
  then the results are kept.
- Each pipeline runs in its own [worker process](architecture.md#running-a-pipeline-in-a-worker), with a limit of 10
  seconds a frame. A frame that crashes or hangs is marked failed, and the next one runs in a new worker, with a new
  session. After 3 failures in a row the rest of the folder isn't run.
- The first visit waits for the whole folder, so point it at a sample of a very large one.
- A pipeline that uses something outside [the allowlist](#what-the-code-may-use) isn't run, and the page says where.
  `vision run` in a terminal still runs it.

## Labelling frames

With `--label`, a frame's page has **Label this frame**. It lists what the pipeline saw, or what you saved before:

- Fix a wrong label or key, and untick an item that isn't there.
- Zoom with the mouse wheel or the buttons. Drag with **Pan**, or with the middle button under any tool, to move about.
- **Polygon** draws an odd shape: click each corner, then click the first again, double-click or press Enter.
  `vision evaluate --match box` compares the upright boxes round the two outlines, not the outlines themselves.
- With **Box**, drag on the frame to add a missed item with a box round it, or **Add without outline**. An added item gets a key such
  as `added-1`. Change it to the key the pipeline would use, if you match [by key](datasets.md#measuring-accuracy).
- An item the pipeline wouldn't name needs a label, or removing.

**Save draft** keeps the labels `unreviewed`, so what a pipeline guessed never counts as truth. **Mark reviewed** is
accepted only once you tick that you looked over the whole frame for anything missed. Saving a draft of a reviewed
frame makes it `unreviewed` again.

Each pipeline has its own [dataset](datasets.md) in its folder of images: `<pipeline>.index.json`, with label files
under `labels/<pipeline>/`. Labels stay with their images: choose another folder and you see that folder's labels, and
choose the first one again to get its labels back. Score a dataset with:

```sh
vision evaluate tictactoe-pieces my-frames/tictactoe-pieces.index.json report.json --match box
```

The index lists only the frames you have saved. A frame's session is its subfolder, or else the folder's name, and a
new session goes in the split `test`. Edit the index to change a split.

Saving writes only those files, and has the same guards as [saving code](#editing-code). It is
refused if the image or the label file changed on disk since the page was opened.

## The pipeline page

A pipeline has one page.

- **Frames** on the left and **observations** on the right each fold away. **Focus frame** folds both, and **Show panels** brings them back.
- **Zoom** with the mouse wheel, or −, +, Fit, 200% and Actual pixels, and drag the frame to move around it. The level
  shown is relative to Fit, which is 100%. The zoom and the place you're looking at carry over to the next frame.
- A pipeline that [revises earlier results](architecture.md#revising-earlier-results) does so once the folder's last
  frame has run. The pages show and score the revised results, and a revised frame says so beside its position. If
  revising fails, the pages keep the first results and warn.
- **Previous**, **Next** and the list change the frame without reloading the page, so unsaved code stays.
- **Code and settings** below folds away. **Code** edits the pipeline's project, when the app was also started with
  `--pipelines` and that folder holds it. It lists the module the pipeline is loaded from and the files that imports.
  The top bar's **Code** page has every file. A save runs the frames again.
- **Config** shows each setting of the pipeline's config model, with what its docstring says (the model needs
  `use_attribute_docstrings=True`). **Apply** runs the frames with those values. **Save** also keeps them,
  for this app after a restart and for the command line. The tab says whether what is in use is saved, unsaved or the
  defaults, and **Reset to defaults** then **Save** forgets the saved ones. See [saved settings](#saved-settings).
- **Stages** shows the [images a pipeline works from](architecture.md#stages) on the frame on show. A second session
  runs that frame on its own, so the results above don't change, and a stage that depends on earlier frames can
  differ. For a pipeline with no stages it says how to add them.

## Saved settings

Each pipeline's saved settings are a JSON file, `.vision-workbench/configs/<pipeline>.json` in your home folder. The
tab shows its full path. `vision run` and `vision evaluate` use it only when you name it:

```sh
vision run tictactoe-board frames results --config ~/.vision-workbench/configs/tictactoe-board.json
```

Saving has the same guards as [saving code](#editing-code), so with `--host` set to another address there is no **Save**
and saved settings aren't read. If a pipeline no longer opens with its saved settings, the app runs it with its defaults
and says why, and leaves the file as it is.

## Evaluation

**Evaluation** on a pipeline's page scores it against the reviewed [labels](#labelling-frames) in
that folder. No report file is needed, and nothing is written.

- It shows precision, recall, abstentions and refusals, a bar for each label, and a table of what was said instead
  of what you labelled. Every number, bar and box lists the items behind it.
- Each item shows a cut-out of the frame, with your label dashed and what the pipeline saw solid, and links to the
  frame and, with `--label`, to its labels.
- **Match by key** and **Match by box** pair labels with observations as `vision evaluate`'s `--match` does.
- **Keep this evaluation**, then change the code or the settings and reload: **Compare with the kept one** shows each
  score then and now, and lists what got worse, what got better and what only changed, with links to the frames. It is
  written to `<pipeline>.kept.json` in the image folder, one for each pipeline, and keeping again replaces it.
- A frame is compared only if its image and labels are the same both times. The others are named, with why, and are
  in none of the numbers.
- It scores the results the frames page shows, run in one session. `vision evaluate` gives each session of the
  dataset its own, so a pipeline that remembers earlier frames may score a little differently there.

## Pages

Each pipeline has that page, Evaluation and Label. The preview without it has these.

The app manages every installed pipeline. The list is the home page, and each pipeline has its own tabs, because
config, stages, scores and source belong to one pipeline.

| Page | Shows |
|---|---|
| Pipelines | Each pipeline, its package and labels, and whether it has been scored |
| New pipeline | With `--pipelines`, [makes a project](#new-pipelines) from a name |
| Frames | A folder's frames, one with its outlines, and its observations. Try `game-002` on each pipeline |
| Label | With `--label`, one frame's items to correct, and which frames are reviewed |
| Config | A form made from that pipeline's config model. On `tictactoe-pieces`, try a threshold of 2 |
| Stages | The named intermediate images a pipeline may offer. `tictactoe-pieces` offers none |
| Evaluation | Counts by label and split, and the frames that weren't right. `tictactoe-board` has no report |
| Code | A pipeline's source files in an editor, with a check of the code |
| Code (top bar) | With `--pipelines`, the projects in your folder, to edit and save |

On the Frames tab, selecting an outline or a row selects both. The up and down arrows step through the list, and
Escape clears the selection.

## New pipelines

With `--pipelines`, **New pipeline** asks for a name and makes `<folder>/<name>/`: a `pyproject.toml` and, under
`src/`, a `pipeline.py` that already works. It puts a box labelled `target` round whatever differs from the colour of the
top-left pixel, for you to replace. A pipeline looks for one thing, and may give it several labels. Add helper files
beside `pipeline.py` in your own editor. Keep the folder in git, which is where the history of your code lives.

The app then installs the project into its own environment with `uv pip install --no-deps -e`, and opens the editor.
If that fails, the page shows the command to run yourself. The first install may need the network, to fetch the build
tool. `uv sync` in the app's environment removes the pipeline again; its page under **Code** then has an **Install**
button. That button only builds a project whose `pyproject.toml` is still the one the app wrote. To get rid of a
pipeline, delete its folder and run `uv pip uninstall <name>`.

Creating and installing have the same guards as saving. A name that is in use, or already installed, is
refused, and nothing that exists is overwritten. An empty folder is fine; the folder itself must exist.

## Editing code

**Check code** parses what is in the editor and compares it with the allowlist, without running it.

With `--pipelines`, **Code** in the top bar lists each project in that folder: one with a `pyproject.toml` and its
packages under `src/`. The files are listed only when there is more than one to choose from: an `__init__.py` with
nothing but a docstring isn't counted. The code is coloured as PyCharm does it, in light and dark. **Save** writes straight to the file, so your own editor and git see it. It keeps the file's
line endings. A pipeline's page over real frames edits its project the same way. The Code tab of the preview shows made-up source and can't save it.

Save writes nothing unless all of this holds:

- The app was started with a pipeline folder, and listens on 127.0.0.1.
- The request comes from one of the app's own pages. It carries a key that the page asks the app for just before
  saving, so a page left open across a restart still works. Another website can't read that key or send it, and the
  app refuses requests that name another host. **Any other program or user on the same computer can get the key**, and
  so can save code, which then runs as you. Don't use `--pipelines` on a computer you share.
- The file is one the page lists: a `.py` file at the top of a package, still inside the folder after following
  links. Save never writes `pyproject.toml` or creates a file.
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
against mistakes and obvious misuse. `vision run` in a terminal doesn't use it.

The app's worker makes the same check each time it loads a pipeline, so code edited in your own editor is covered. It
reads the package's `.py` files once and runs those bytes. A file with something refused in it can't be imported; one
that nothing imports, such as `generate.py` in the tic-tac-toe example, doesn't stop the pipeline. Compiled modules
(`.pyc` outside `__pycache__`, `.pyd`, `.so`) are refused.
`cv2` is allowed here, but the workbench doesn't install it: a pipeline that imports it must depend on it.

Saved code runs with all your permissions when something runs it: `vision run`, or the app's frames pages. A save
drops the kept results, so the next visit to a pipeline's frames runs the new code, if the pipeline is installed from
that folder (`uv pip install -e`). Its [worker process](architecture.md#running-a-pipeline-in-a-worker) keeps a crash
or a hang from stopping the app, but is **not a sandbox**.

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
| `vw_code_editor` | An editor with line numbers, Python colours and a check of the code |
| `vw_filter_links` | A one-of-many filter, each choice with its own address |
| `workspace_panel.html` | The foldable Code and Config section under the frames |
| `vw_label_editor`, `vw_label_state` | A frame's items to correct, with boxes drawn by dragging; a frame's review state |

The files of your folder are read and written by `app/workspace.py`, and labels by `app/labels.py`.

A component knows nothing about any one pipeline or page, so that it can move to a shared package later. Their styles
and script are in [`app/static/components`](../src/vision_workbench/app/static/components). Keep made-up data in
`app/sample.py` and in its pages. The pages for real frames are in `app/live.py`.
