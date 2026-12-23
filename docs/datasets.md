[← Back to README](../README.md)

# 🗂️ Datasets

A dataset is a folder of saved frames, their label files, and an index that lists them. It is what
`vision test` checks a pipeline against, and what `vision evaluate` scores it on.

## The index

A JSON file at the top of the folder, usually `index.json`:

```json
{
  "version": 1,
  "entries": [
    {
      "path": "frames/monday/1.png",
      "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
      "session": "monday",
      "split": "tune",
      "labels": "labels/monday/1.json",
      "review": "reviewed"
    }
  ]
}
```

| Field | Means |
|---|---|
| `path` | The image. It is also the frame's name |
| `sha256` | The hash of the image file, so a changed image is noticed |
| `session` | Frames captured together, such as one run of a camera |
| `split` | What the frame is used for, such as `tune` or `test` |
| `labels` | The [label file](#label-files), or `null` |
| `review` | `reviewed` once someone has checked the labels, else `unreviewed` |

Paths are relative to the index's folder and use `/` on every system.

**A session belongs to exactly one split.** Frames from one session look nearly the same, so putting
some in `tune` and others in `test` would test a pipeline on what it was tuned on.

## Loading it

`load_dataset` reads the index and checks every file it lists:

```python
from pathlib import Path

from vision_workbench.dataset import load_dataset

dataset = load_dataset(Path("index.json"))
```

It raises `DatasetError` if the index breaks a rule above, or if a file is missing or an image has
changed. The message names each such frame.

## Making one

`file_hash` gives the hash that an entry needs. This lists the images in `frames/`, with one folder
for each session:

```python
from pathlib import Path

from vision_workbench.dataset import Entry, Index, file_hash

SPLITS = {"monday": "tune", "friday": "test"}  # by session

entries = [
    Entry(
        path=image.as_posix(),
        sha256=file_hash(image),
        session=image.parent.name,
        split=SPLITS[image.parent.name],
        review="unreviewed",
    )
    for image in sorted(Path("frames").glob("*/*.png"))
]
index = Index(version=1, entries=tuple(entries))
Path("index.json").write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
```

[The app](app.md#labelling-frames) can write a dataset for you, from your corrections to what a pipeline saw.

## Testing against saved results

`vision test` tells you when a change to a pipeline changes what it says. It needs the `images`
extra. Record the results once, then compare:

```sh
vision test flat-boxes frames/index.json frames/expected.json --record
vision test flat-boxes frames/index.json frames/expected.json
```

A difference names the frame, the observation and what changed:

```text
monday/1.png: observation 'box-0': label was 'red', now 'blue'
frames: 2, same: 1, different: 1
```

The expected results change only with `--record`. Record again after adding, removing or moving a
frame: a test stops before comparing anything if the two files don't list the same frames in the
same sessions.

Frames are replayed in the order they were recorded in, with one pipeline session for each dataset
session, so what a pipeline keeps between frames is the same both times. Use the same `--config` for
both too.

A pipeline that [revises earlier results](architecture.md#revising-earlier-results) is asked to at the end of each
dataset session, and both `vision test` and `vision evaluate` use the revised results.

| Compared | Allowed to differ by |
|---|---|
| Status, refusal code, kind, label, observation keys, space names, text in `data` | Nothing |
| `score` | `--score-tolerance`, 0.01 |
| Polygon points, and where a space puts the image's corners | `--pixel-tolerance`, 1 pixel |
| Numbers in `data` | `--data-tolerance`, 0.000001 |

A refusal's `detail` is for people, so it isn't compared.

Exit codes: 0, nothing differs, or the results were recorded; 1, a result differs or the pipeline
failed; 2, nothing was compared.

## Label files

A label file lists everything that is really on one frame. An empty list says there is nothing.

```json
{
  "observations": [
    {"key": "cell:0,0", "label": "cell"},
    {"label": "X", "polygon": [[20, 20], [60, 20], [60, 60], [20, 60]]}
  ]
}
```

| Field | Means |
|---|---|
| `label` | What it is, in the pipeline's words |
| `key` | What the pipeline should call it. Needed to match by key |
| `polygon` | Its outline in image pixels. Needed to match by box |

## Measuring accuracy

`vision evaluate` runs a pipeline on a dataset and writes a report. It needs the `images` extra.

```sh
vision evaluate tictactoe-board frames/index.json report.json
vision evaluate tictactoe-pieces frames/index.json report.json --match box --threshold 0.5
```

It writes the report as JSON and prints it for reading:

```text
split test: 2 frames, 0 refused (with 0 labelled)
  label  correct  wrong  missed  extra  abstained  precision  recall
  O            1      0       0      0          0      1.000   1.000
  X            1      1       0      0          0      0.500   0.500
  all          2      1       0      0          0      0.667   0.667
```

**Matching** pairs what the pipeline saw with what is labelled. `--match key`, the default, pairs
them by key. `--match box` pairs those whose boxes (the upright rectangles round their outlines)
overlap by at least `--threshold`, as intersection over union, taking the best overlaps first.

| Outcome | Means |
|---|---|
| Correct | Paired, with the right label |
| Wrong | Paired, with another label |
| Missed | Labelled, and not seen |
| Extra | Seen, and not labelled |
| Abstained | Seen, but the pipeline wouldn't name it |

Precision is correct out of correct, wrong and extra. Recall is correct out of correct, wrong and
missed. Abstentions are in neither, and nor are refused frames. The report counts both, so a
pipeline that rarely answers shows it.

Only frames whose labels are `reviewed` are scored, and the report says how many were left out.
The others still run, because a pipeline may keep what it saw on them. The report also records the
pipeline's package and version, and one hash for the index and its label files, so two reports can
be told apart.

**Behind the counts**, each split's `per_frame` lists its reviewed frames in the order they ran:
the image's `path`, its `refusal` if the pipeline refused it, and its `items`. An item has an
`outcome`, the `label` it counts under, what was `expected` (the labelled thing, or null) and what
was `seen` (the observation's key, kind, label, score and polygon, or null). Each count is the
number of items with that outcome and label. The things labelled on a refused frame have the
outcome `refused`, and are in no count. `unreviewed` names the frames that were left out.

This is version 2 of the report. It keeps every field of version 1, and adds `per_frame` and
`unreviewed`.

Exit codes: 0, the report was written; 1, an image or the pipeline failed; 2, nothing was run.
