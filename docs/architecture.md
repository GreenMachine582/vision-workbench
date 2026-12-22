[← Back to README](../README.md)

# 🏗️ Architecture

vision-workbench runs computer vision pipelines that are installed as ordinary Python wheels. It has
eight modules in one package.

## Modules

- `vision_workbench.contracts`: the types a pipeline and its host agree on. It may import only the
  standard library, numpy and pydantic.
- `vision_workbench.runtime`: finds, loads and checks pipelines. It may import only the standard
  library, pydantic and `vision_workbench.contracts`.
- `vision_workbench.dataset`: reads a [dataset's index](datasets.md) and checks its files. It may
  import only the standard library and pydantic.
- `vision_workbench.expected`: recorded results, and how to compare them with new ones. It may
  import only the standard library, numpy, pydantic and `vision_workbench.contracts`.
- `vision_workbench.scoring`: matches observations with labels, counts them and lays out the report.
  It may import only the standard library, pydantic and `vision_workbench.contracts`.
- `vision_workbench.images`: finds image files and reads them as RGB arrays.
- `vision_workbench.overlay`: draws a result over its frame. It and `images` are the only modules
  that import Pillow, which comes with the optional extra `images`.
- `vision_workbench.allowlist`: what pipeline code edited in the app may use, checked without running it. A guard rail,
  not a security boundary. Standard library only.
- `vision_workbench.colors`: the colour of each label, shared by overlays and the app. Standard library only.
- `vision_workbench.app`: the browser app, in the `app` extra. Nothing else imports it. See [app.md](app.md).
- `vision_workbench.cli`: the `vision` command. It may import the others, and loads `images`
  and `overlay` only for the commands that read images: `run`, `test` and
  `evaluate`.

A pipeline depends on the package but should import only `contracts`. Importing `contracts` or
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
4. **Validated.** `validate_result(pipeline, frame, result)` checks that the result is a `Result`,
   is for that frame, uses only declared labels, and that each observation's `data` fits the
   pipeline's `data_model`. `vision validate <name>` does all of this on a blank frame.

Errors are subclasses of `PipelineError`: unknown, duplicate, unsupported contract, invalid
pipeline, invalid result. A duplicate name only fails when that name is loaded; other pipelines
still load.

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

Start from `examples/flat-boxes`. `examples/tictactoe` shows two pipelines in one wheel. A pipeline needs a package with:

- an entry point in `[project.entry-points."vision.pipelines"]` naming an instance;
- an object with `contract`, `labels`, `data_model`, `config_model` and `open`;
- a session class with `process` and `close`.

Check it with `uv run vision validate <name>`.
