[← Back to README](../README.md)

# 🗂️ Datasets

A dataset is a folder of saved frames, their label files, and an index that lists them. It is what
a pipeline will be tested and scored on. No `vision` command reads one yet.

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
| `labels` | The label file, or `null`. What goes in it isn't defined yet |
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
