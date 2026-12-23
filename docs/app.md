[← Back to README](../README.md)

# 🖥️ The app

The browser app is at an early stage. It runs each installed pipeline on a folder of images and draws what it sees, you can [label frames](#labelling-frames) by correcting it, and it can
[edit and save the source](#editing-code) of your pipeline projects, and see a pipeline's
[scores](#evaluation) on your labels.
The rest comes with the app phase of the [roadmap](roadmap.md).

## Run it

In a clone of this repo:

```sh
uv sync
uv run python -m vision_workbench.app
```

Then open the address it prints. That is all it needs: you can [add pipelines](#adding-pipelines), choose their
[folders](#two-folders), edit their code and label their frames. Outside a clone, install `vision-workbench[app]` next to
your pipelines.

The options are extras:

| Option | What it does |
|---|---|
| `--port` | Picks another port |
| `--frames FOLDER` | Offers this as an image folder: the form starts with it filled in |
| `--pipelines FOLDER` | Also lists every pipeline project in this folder, and suggests it for new ones |
| `--host` | Listens on another address, where [nothing can be saved](#look-without-saving) |
| `--installed` | Accepted so that older commands still start. It isn't needed |

There is no login, so it listens on 127.0.0.1 unless `--host` says otherwise. It also refuses requests that name
another host, and requests that other sites make your browser send. Neither check stops someone who can reach another
address you listen on, so only use `--host` behind something that limits who can. With another address than 127.0.0.1
the app only shows: it can't be combined with `--pipelines`, and no folder can be chosen.

## Run it in Docker

[`compose.yaml`](../compose.yaml) runs the app with saving and updating on. From a clone of this repo:

```sh
docker compose up -d --build
```

Then open `http://127.0.0.1:8790/pipelines`. It starts again with Docker.

The container sees one folder of yours, `VisionWorkbench` in your user folder, as `/shared`. Keep pipeline code in its
`pipelines` folder and images in `images`; **Browse…** lists only what is shared. To share another folder, put
`VW_SHARED=D:/my/folder` in a `.env` file beside `compose.yaml`. Settings, and the versions you updated to, are kept in
the `data` volume.

It keeps the two examples' code in `pipelines` too, so that it can be read. The app won't save to it, and each start
puts the running version's code back over any other change. Labels saved on their images are kept.

### Updating

**Settings** shows the version in use and the newest [release](https://github.com/GreenMachine582/vision-workbench/releases).
It asks GitHub when the page is opened, and keeps the answer for five minutes; **Check again** asks at once.
The last few releases' notes are listed under it. When a page is opened and a newer release is found, a message says
so, once for each release until the app restarts.
**Update** downloads that release's source, installs it with the dependencies its lock file names, installs your
pipelines into it and restarts on it. If it doesn't start, the version before it comes back. **Go back** returns to
that version by hand, once.

Only a published release is installed, and whatever it contains runs: you are trusting this repository's releases. The
build tool it needs, hatchling, comes from PyPI unlocked. Python and the launcher that switches versions come from the
image, so an update that needs newer ones fails; `docker compose up -d --build` on a newer clone replaces the image,
and the app then runs the image's version.

Open pages say that an update is under way, rather than that the connection was lost. When the new version answers they
reload themselves; one with unsaved work says so instead, and waits for you to reload it.

### What can reach it

**The app has no login**, and here whoever reaches it can add code and run it, and can change the shared folder.

- The port is published on 127.0.0.1 only. Keep it so: `"8790:8790"` would offer the app to your whole network.
- It still refuses other sites in your browser, and requests that name another host, as when a domain is pointed at
  127.0.0.1. Updating takes the same key as saving.
- **Any program on your computer can use it**, including other containers, which can reach a published port through
  `host.docker.internal`, and containers you join to its network.
- A pipeline's code runs in the container with all of the app's rights there.

`VW_WRITABLE=1` is what turns saving on while the app listens on `0.0.0.0`. Set it only with such a port.

## Look, without saving

The same image without those settings only shows: you can't add pipelines, edit code, label, choose a folder or update.

```sh
docker build --target app -t vision-workbench-app .
docker run --rm -p 127.0.0.1:8790:8790 vision-workbench-app
```

To run every pipeline on your own images, mount their folder read-only and name it:

```sh
docker run --rm -p 127.0.0.1:8790:8790 -v "${PWD}/my-frames:/frames:ro" vision-workbench-app --frames /frames
```

For another port, change both numbers and tell the app: `-p 127.0.0.1:9000:9000 vision-workbench-app --port 9000`.

Evaluation can still read reviewed labels from a mounted folder. Settings configured on a pipeline's page persist only
for the lifetime of the container. To use a custom pipeline, install it in an image built `FROM vision-workbench-app`,
as demonstrated for `vision` in the [standalone guide](standalone.md#use-a-container).

## Two folders

Each pipeline has two folders, and they hold different things:

| Folder | What is in it | Where to set it |
|---|---|---|
| **Code folder** | The pipeline's Python and its `pyproject.toml`. You edit it in the app or your own editor, and keep it in git | **Add pipeline**, or **Set code folder** in the pipeline's **Config** tab |
| **Image folder** | The pictures the pipeline runs on, with any labels you save for them | **Add pipeline**, or **Change image folder** in the pipeline's **Config** tab |

**Pipelines** lists every pipeline with both folders, and links to its frames, labels, evaluation and code.

**Settings** holds the **pipelines folder**: new pipelines are made in it, and every pipeline project in it is listed.
It is kept across restarts. `--pipelines` does the same for one run, and overrides it.

The examples that come with Vision Workbench are marked with a mortarboard. Their code and image folders are their own
and can't be changed. Their code is read-only in the app.

On a pipeline's page, both folders are in the **Config** tab, above its tuning settings.

The **Config** tab also renames a pipeline you made in the app, while its `pyproject.toml` is unchanged. That renames
its code folder and package, installs it again, and moves its saved settings, its image folder choice and its labels in
that folder. Labels in a folder you used for it earlier keep the old name.

## Your frames

**Each pipeline has its own folder of images.** On a pipeline's page, choose **Browse…**, which on Windows opens the normal folder window, or paste the folder's full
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

A frame's page has **Label this frame**. It lists what the pipeline saw, or what you saved before:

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
- **Code and settings** below folds away. **Code** edits the pipeline's project, once it has a
  [code folder](#two-folders). It lists the module the pipeline is loaded from and the files that imports. **Code** in the
  pipeline list has every file. A save runs the frames again.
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
  frame and to its labels.
- **Match by key** and **Match by box** pair labels with observations as `vision evaluate`'s `--match` does.
- **Keep this evaluation**, then change the code or the settings and reload: **Compare with the kept one** shows each
  score then and now, and lists what got worse, what got better and what only changed, with links to the frames. It is
  written to `<pipeline>.kept.json` in the image folder, one for each pipeline, and keeping again replaces it.
- A frame is compared only if its image and labels are the same both times. The others are named, with why, and are
  in none of the numbers.
- It scores the results the frames page shows, run in one session. `vision evaluate` gives each session of the
  dataset its own, so a pipeline that remembers earlier frames may score a little differently there.

## Exporting

A pipeline's **Evaluation** page has an **Export** button, once its code folder is set. It runs [`vision export`](export.md)
on that folder and, if every check passes, offers the wheel as a download. Otherwise it says why not, with what the
export printed. The examples have no button.

The app doesn't make what an export needs, so the project needs these first:

- a git repository with everything committed
- a `[tool.vision-workbench.export.<name>]` table for each pipeline, [as described here](export.md#say-what-it-must-pass)
- a dataset index, which saving labels writes as `<name>.index.json` in the image folder
- expected results, from `vision test <name> <index> <expected> --record`. In Docker, put
  `docker exec vision-workbench` before it, and use the container's paths under `/shared`

The export runs the project's build and code as your user. The app first loads each of its pipelines as it does to show
frames, so code [it may not use](#what-the-code-may-use) stops it. The wheel is kept until the next export, or until
the app stops. In Docker it also needs the internet, to install vision-workbench at the running release.

## Pages

| Page | Shows |
|---|---|
| Pipelines | Every pipeline, its code folder and image folder, and links to the rest |
| Add pipeline | [Makes a new one, or adds one you have](#adding-pipelines) |
| Frames | An image folder's frames, one with its outlines, its observations, and below them code, config and stages |
| Label | One frame's items to correct, and which frames are reviewed |
| Evaluation | Scores on your reviewed labels, and the items behind them |
| Code | Every file of a code folder, in an editor with a check of the code |

On the Frames page, selecting an outline or a row selects both. The up and down arrows step through the list, and
Escape clears the selection.

## Adding pipelines

**Add pipeline** has two ways in.

**Make a new one** asks for a name and a code folder, suggested for you and remembered for next time. It makes
`<folder>/<name>/`: a `pyproject.toml` and, under `src/`, a `pipeline.py` that already works. It puts a box labelled
`target` round whatever stands out from a plain background, for you to replace. It is a `LABELS` list and a `run`
function, as [writing a pipeline](architecture.md#writing-a-pipeline) describes. A pipeline looks for one
thing, and may give it several labels. Add helper files beside `pipeline.py` in your own editor. Keep the folder in git,
which is where the history of your code lives.

**Add one you already have** takes the folder that holds its `pyproject.toml`. **Set code folder** in a pipeline's **Config** tab
does the same for a pipeline that is already installed.

The app remembers the projects you made or added, wherever they are, in `.vision-workbench/projects.json` in your home
folder. **Remove** in the list takes one off without touching its files.

The app then installs the project into its own environment with `uv pip install --no-deps -e`, and opens the editor.
If that fails, the page shows the command to run yourself. The first install may need the network, to fetch the build
tool. `uv sync` in the app's environment removes the pipeline again; its page under **Code** then has an **Install**
button. That button only builds a project whose `pyproject.toml` is still the one the app wrote, with no `hatch.toml`.
To get rid of a pipeline, delete its folder and run `uv pip uninstall <name>`.

Creating and installing have the same guards as saving. A name that is in use, or already installed, is
refused, and nothing that exists is overwritten. Of a code folder that doesn't exist yet, only the last part is made.

## Editing code

**Check code** reads what is in the editor, without running it. It says whether the app may run the code, and for a
pipeline written as functions, whether `LABELS` and `run` are there and fit together. Each thing to put right has its
line, what is wrong and what to write instead. Some have a button that makes the change in the editor and checks again,
such as **Add "cat" to LABELS**. Nothing is saved until you press **Save**, which makes the same checks.

A label that the code only works out while it runs can't be checked this way. It is checked on each frame. A frame that
fails says why, and which line of your code it was.

**Code** shows a project's files: the `.py` files of its packages under `src/`. The files are listed only when there is more than one to choose from: an `__init__.py` with
nothing but a docstring isn't counted. The code is coloured as PyCharm does it, in light and dark. **Save** writes straight to the file, so your own editor and git see it. It keeps the file's
line endings. A pipeline's page edits its project the same way.

Save writes nothing unless all of this holds:

- The app listens on 127.0.0.1.
- The project is one you made or added in the app, or is in the `--pipelines` folder.
- The request comes from one of the app's own pages. It carries a key that the page asks the app for just before
  saving, so a page left open across a restart still works. Another website can't read that key or send it, and the
  app refuses requests that name another host. **Any other program or user on the same computer can get the key**, and
  so can add a folder and save code, which then runs as you. Don't run the app on a computer you share.
- The file is one the page lists: a `.py` file at the top of a package, still inside the folder after following
  links. Save never writes `pyproject.toml` or creates a file.
- Adding and removing a project need the same key.
- The file on disk is as it was when you opened it.
- The code keeps to the allowlist. A fault already in another file doesn't stop you; one your edit causes there does.

A Content-Security-Policy lets only the app's own scripts run, so that text from a pipeline can't act as one and save
code.

### What the code may use

Anything not listed in [`allowlist.py`](../src/vision_workbench/allowlist.py) is refused:

- **Imports:** `numpy` and `cv2` (each function by name, none that reads or writes a file), a few names from
  `pydantic`, `typing`, `numpy.typing`, `collections.abc`, `dataclasses`, `vision_workbench.authoring` and `vision_workbench.contracts`, and names
  from the pipeline's own files.
- **Built-ins and attributes:** the listed ones, such as `len` and `.shape`, plus names the pipeline defines. A
  pipeline may not reuse a name that arrays or pydantic models already have, such as `copy` or `data`.
- **Syntax:** ordinary functions, classes, loops, `try`, `with`, `raise` and decorators. No `async`, `global`, `del`,
  `yield` or `match`.

To allow more, add the name to that file. Passing the check does **not** make code safe to run: it is a guard rail
against mistakes and obvious misuse. `vision run` in a terminal doesn't use it.

The app's worker makes the same check each time it loads a pipeline, so code edited in your own editor is covered. It
reads the package's `.py` files once and runs those bytes. A file with something refused in it can't be imported; one
that nothing imports doesn't stop the pipeline. Compiled modules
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
| `vw_code_editor` | An editor with line numbers, Python colours and a check of the code |
| `vw_filter_links` | A one-of-many filter, each choice with its own address |
| `workspace_panel.html` | The foldable Code and Config section under the frames |
| `vw_label_editor`, `vw_label_state` | A frame's items to correct, with boxes drawn by dragging; a frame's review state |

The files of your code folders are read and written by `app/workspace.py`, and labels by `app/labels.py`.

A component knows nothing about any one pipeline or page, so that it can move to a shared package later. Their styles
and script are in [`app/static/components`](../src/vision_workbench/app/static/components). The pipeline pages are in
`app/live.py`.
