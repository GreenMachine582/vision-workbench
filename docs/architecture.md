[← Back to README](../README.md)

# 🏗️ Architecture

vision-workbench runs computer vision pipelines that are installed as ordinary Python wheels. It has
thirteen modules in one package.

## Modules

- `vision_workbench.contracts`: the types a pipeline and its host agree on. It may import only the
  standard library, numpy and pydantic.
- `vision_workbench.authoring`: makes a pipeline from [a file of functions](#writing-a-pipeline), and has helpers for
  writing one. It may import only the standard library, numpy, pydantic, `contracts` and `structure`.
- `vision_workbench.structure`: reads such a file without running it, and says what is missing or wrong and what to
  write instead. It may import only the standard library and `allowlist`.
- `vision_workbench.runtime`: finds, loads and checks pipelines. It may import only the standard
  library, pydantic, `contracts` and `authoring`.
- `vision_workbench.worker`: runs a pipeline [in its own process](#running-a-pipeline-in-a-worker). It and
  `vision_workbench.worker_child`, which is that process, may import only the standard library, numpy, `contracts`,
  `runtime` and each other.
- `vision_workbench.dataset`: reads a [dataset's index](datasets.md) and checks its files. It may
  import only the standard library and pydantic.
- `vision_workbench.expected`: recorded results, and how to compare them with new ones. It may
  import only the standard library, numpy, pydantic and `vision_workbench.contracts`.
- `vision_workbench.scoring`: matches observations with labels, counts them and lays out the report.
  It may import only the standard library, pydantic and `vision_workbench.contracts`.
- `vision_workbench.export`: builds a pipeline's wheel and [checks it](export.md) in a new environment. It may import
  only the standard library, pydantic, `runtime` and `scoring`.
- `vision_workbench.images`: finds image files and reads them as RGB arrays.
- `vision_workbench.overlay`: draws a result over its frame. It and `images` are the only modules
  that import Pillow, which comes with the optional extra `images`.
- `vision_workbench.allowlist`: what pipeline code edited in the app may use, checked without running it. A guard rail,
  not a security boundary. Standard library only.
- `vision_workbench.checked`: makes a pipeline's package importable only through that check. The worker uses it for
  the app.
- `vision_workbench.colors`: the colour of each label, shared by overlays and the app. Standard library only.
- `vision_workbench.app`: the browser app, in the `app` extra. Nothing else imports it. See [app.md](app.md).
- `vision_workbench.cli`: the `vision` command. It may import the others, and loads `images`
  and `overlay` only for the commands that read images: `run`, `test` and
  `evaluate`.

A pipeline depends on the package but should import only `authoring` or `contracts`. Importing `contracts` or
`runtime` never loads `cli`, `images`, `overlay` or `app`. `tests/test_import_boundary.py` checks this.

## How a pipeline is found, loaded, run and validated

1. **Found.** A pipeline's wheel declares an entry point in the `vision.pipelines` group. The entry
   point name is the pipeline's name. `discover()` and `vision list` list them without importing
   anything.
2. **Loaded.** `load_pipeline(name)` imports the object the entry point names and checks it. The
   object must be an instance, not a class. Its `contract` is checked first, so a pipeline written
   for another contract is reported as unsupported even if it lacks the other members. Then
   `labels`, `data_model`, `config_model` and `open` are checked.
3. **Run.** `pipeline.open(config)` starts a `Session`. `session.process(frame)` returns a `Result`
   for each `Frame`. `session.close()` ends the session. `vision run` does this for image files.
   A session may also [revise earlier results](#revising-earlier-results) just before it closes.
   A session may also [revise earlier results](#revising-earlier-results) just before it closes.
4. **Validated.** `validate_result(pipeline, frame, result)` checks that the result is a `Result`,
   is for that frame, uses only declared labels, and that each observation's `data` fits the
   pipeline's `data_model`. `vision validate <name>` does all of this on a blank frame.

Errors are subclasses of `PipelineError`: unknown, duplicate, unsupported contract, invalid
pipeline, invalid result. A duplicate name only fails when that name is loaded; other pipelines
still load.

## Revising earlier results

Some frames can only be read once later ones have been seen, such as one that can't be placed until the camera's
surroundings are known. A session may add `finish()`, which returns a new `Result` for each earlier frame that it now
reads differently (`RevisingSession` in `contracts`). A session without it is run as before.

```python
def finish(self) -> list[Result]:
    return [
        self.read(name, pixels) for name, pixels in self.unread.items() if self.can_place(pixels)
    ]
```

- **Replacing.** A revised result replaces the whole of the one returned for the same `frame_id`. A frame left out
  keeps its first result. Any status may change. Revising a frame that has no result, or one frame twice, is an error.
- **Once, at the end.** `finish` is called at most once, after the last frame, and only `close` follows. It isn't
  called after `process` has raised.
- **Live use.** While frames keep coming there is no end, so nothing is revised: each result from `process` must be
  usable on its own. A caller that wants revisions ends a session where its work has a natural break, such as the end
  of a recording, calls `finish` and `close`, and opens another session, which starts without what the first learned.
  Until then, a caller that acts on results should expect that a later revision can't undo what it has done.
- **Memory.** `frame.pixels` may belong to a buffer the caller reuses, so a session that keeps frames copies them. A
  session may live for a long time without finishing, so it should keep a bounded number.

The `vision` commands all use the final results. `vision run` writes each result as it goes, then overwrites the
files (and overlays) of revised frames and prints a `revised:` line for each. If `finish` fails, the first results stay
and the command exits with 1. `vision test` and `vision evaluate` call `finish` at the end of each dataset session.
`vision validate` calls it after its blank frame.

## Running a pipeline in a worker

A host that must outlive the pipeline, such as the app, runs it through a `Worker`: one process for one pipeline,
holding one session. The `vision` commands don't use it; they load the pipeline directly. With `checked=True`, as the
app has it, the worker refuses code outside the allowlist.

```python
from pathlib import Path

from vision_workbench.worker import Worker, WorkerError, project_python

with Worker("my-pipeline", python=project_python(Path("my-project")), timeout=10) as worker:
    try:
        result = worker.process(frame)
    except WorkerError as error:
        print(error)  # the next call starts a new process
    worker.reload()  # after editing the code
```

After the last frame, `worker.finish()` returns the [revised results](#revising-earlier-results) and closes the
session, so the next call starts a new one. It returns nothing for a session without `finish`, which stays open, and
for a worker whose process has gone: what a failed session had seen is lost. It may take as long as `timeout` for every
frame the session has read.

- **Its own environment.** `python` is the interpreter the pipeline is installed for. `project_python` gives the one
  in a project's `.venv`, so two projects whose dependencies conflict can both be used. That environment needs a
  vision-workbench with the same worker protocol as the host. Without `python`, the host's own environment is used.
- **Failures.** `PipelineFailedError` (it raised, didn't load or returned an invalid result; `traceback` says where),
  `WorkerCrashedError` (the process ended) and `WorkerTimeoutError`. Each stops the process, so what the session had
  learned is lost, and the next call starts a new one.
- **Time limits.** `timeout` covers one frame, and `start_timeout` covers importing and opening.
- **Reload** replaces the process, so every module is imported again. The project must be installed as editable, as
  `uv sync` does it, for edited source to be used. A change to its dependencies or entry points needs `uv sync` too.
- **Output.** What the pipeline prints goes to the host's stderr. It gets no input.

### Stages

A pipeline may offer the images it works from. One written as functions asks for `show` in `run` and calls
`show(name, image)` as it goes. One written as classes names them in order in `stages`, and its sessions add
`process_stages(frame, show)`, which makes the same calls (`StagedPipeline` and `StagedSession` in `contracts`). An image is a mask (bool) or grey or RGB (uint8). A host that wants them asks the worker:

```python
# images: StageImage(name, pixels), in the declared order
result, images = worker.process_stages(frame)
```

`worker.start().stages` has the names before any frame is run. A frame may reach only some of them, and a pipeline
without stages has none. Each image is RGB, and they are only made by this call.

**A worker is not a sandbox.** The pipeline runs as you, with your files and your network. The worker only keeps a
crash or a hang away from the host. It also stops only its own process: processes that the pipeline started may be
left running, and so may a hung worker whose host is killed outright.

## Result statuses

- `ok`: the frame was read. There may be no observations. A pipeline may set an observation's
  `label` to `None` when it sees something but won't name it.
- `refused`: the pipeline would not read the frame. The `refusal` has a stable `code` and a
  `detail` for people. Refusing is a normal outcome; raising is a failure.

Observation keys are unique within a result, and so are space names.

Some fields are optional, so nothing has to be invented: a frame's `captured_at` (saved images may
have no known time), and an observation's `score` (a rule may have no measure of confidence) and
`polygon` (a label for the whole frame has no outline).

## Writing a pipeline

Write a file with two things in it, and name it in the project's entry point as `my_package.pipeline:pipeline`:

```python
from vision_workbench.authoring import Found, Image, bounds, box, foreground

LABELS = ["target"]


def run(image: Image):
    found = bounds(foreground(image))
    return [Found(label="target", outline=box(*found))] if found else []
```

- **`LABELS`** lists every label it may give, written out so that it can be read without running the code.
- **`run`** is called once for each image. It returns a list of `Found`, or `[]` when there is nothing. `grid` gives a
  whole board of cells, and a named plane, in one go.
- **`memory`**, if `run` asks for it, keeps things from one image to the next: `memory["board"] = board`, then
  `memory.get("board")`. It starts empty in each session.
- **`show`**, if `run` asks for it, gives a picture of a step to the [stages](#stages): `show("mask", mask)`. The names
  are found by reading the code. If they are worked out while it runs, or `show` is called from another file, list them
  in `STAGES`.
- **Any other parameter** is a setting: `contrast: int = setting(60, low=0, high=255, help="...")`.
- **`raise Refuse("no_board", "why")`** refuses an image.
- **`Data`**, a pydantic model, is optional. It says what each `Found`'s `data` holds.

The file doesn't define `pipeline`. When the runtime finds that name missing, and `run` or `LABELS` there, it makes the
pipeline from them. The examples are all written this way, each in one file, and
`examples/tictactoe` has two pipelines in one wheel.

### With classes

The contract itself is still there for a pipeline that needs more, such as `finish`. It needs a package with:

- an entry point in `[project.entry-points."vision.pipelines"]` naming an instance;
- an object with `contract`, `labels`, `data_model`, `config_model` and `open`;
- a session class with `process` and `close`.

Check it with `uv run vision validate <name>`.
