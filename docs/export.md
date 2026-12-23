[← Back to README](../README.md)

# 📦 Export a pipeline

`vision export` builds a pipeline's wheel for other projects to install, and writes it only if it
passes the pipeline's own checks.

```sh
vision export path/to/my-pipeline dist
```

The first folder is the pipeline's project, and the second is where the wheel goes. It needs `uv`
and `git`, so it doesn't run in the [command's container](standalone.md#use-a-container). The app has
an [Export button](app.md#exporting), which also works in the app's container.

## Say what it must pass

Each pipeline of the wheel needs a table in the project's `pyproject.toml`, named after its entry
point. A wheel with two pipelines needs two tables.

```toml
[tool.vision-workbench.export.my-pipeline]
dataset = "dataset/index.json"
expected = "dataset/expected.json"
min_precision = 0.95
min_recall = 0.9
```

| Setting | Means | Default |
|---|---|---|
| `dataset` | The [dataset's index](datasets.md) | required |
| `expected` | The results that `vision test ... --record` wrote | required |
| `min_precision` | The lowest precision that passes, from 0 to 1 | required |
| `min_recall` | The lowest recall that passes, from 0 to 1 | required |
| `split` | The split whose precision and recall count | `"test"` |
| `match` | How to pair observations with labels, `"key"` or `"box"` | `"key"` |
| `overlap` | The box overlap needed with `match = "box"` | `0.5` |
| `config` | A JSON file with the pipeline's settings, for both testing and scoring | none |

Paths are relative to the project's folder.

The minimums are for the split's totals. Refused frames and abstentions aren't mistakes, so they are
in neither number: a pipeline that answers rarely and well passes. The report that `vision export`
prints shows how often it did.

## What happens

1. **The repository must be clean.** Any edited, staged or untracked file anywhere in it stops the
   export. Ignored files don't.
2. **The wheel is built from the commit**, out of a fresh clone, so ignored files can't get into it.
3. **It is installed into a new environment**, with its dependencies and with vision-workbench.
4. **`vision validate`, `vision test` and `vision evaluate` run there**, for each pipeline. What
   is checked is the wheel, not the source: a file that the wheel leaves out is missed.
5. **The wheel is written** if all of them pass and no minimum is missed. It is the file that was
   checked, with [`vision.json`](#what-the-wheel-says-about-itself) added.

The dataset, the expected results and the config are read from the project's folder, so large
images can stay ignored by git. The index holds their hashes.

Put the wheel outside the repository, or in an ignored folder such as `dist/`. Anywhere else, it
counts as an untracked file the next time.

| Exit code | Meaning |
|---|---|
| 0 | The wheel was written |
| 1 | A check failed, or a minimum was missed. No wheel was written |
| 2 | Nothing was checked: uncommitted changes, a missing table, a failed build or install |

## Which vision-workbench checks it

The same one that runs the export, installed again from where it came: a clone, or a git commit. If
that can't be told, or the folder is gone, name one with `--workbench`, as a folder, a wheel or a
requirement.

## Use the wheel

Install it like any other wheel. Install vision-workbench first, because it isn't on PyPI:

```sh
uv pip install "vision-workbench @ git+https://github.com/GreenMachine582/vision-workbench"
uv pip install dist/my_pipeline-0.1.0-py3-none-any.whl
```

## What the wheel says about itself

An exported wheel holds `vision.json` in its metadata folder, `<name>-<version>.dist-info/`. Read it
without importing the pipeline, from the wheel as a zip file, or once it is installed:

```python
from importlib.metadata import distribution

facts = distribution("my-pipeline").read_text("vision.json")
```

| Field | Holds |
|---|---|
| `version` | The version of this file's layout, now 1 |
| `contract` | The contract major that the pipelines were checked with |
| `commit` | The git commit that the wheel was built from |
| `models` | The model files' checksums. Empty, because a pipeline can't declare a model file yet |
| `pipelines` | By pipeline name: `labels`, `data_schema`, `config_schema`, `minimums` and `evaluation` |

`evaluation` is the whole report of `vision evaluate`, so it names the dataset's images and their
labels. Don't name images with anything the wheel's users shouldn't see.

Only `vision export` writes this file. A wheel built by hand has none.
