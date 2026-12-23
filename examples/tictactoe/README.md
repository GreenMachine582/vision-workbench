# tictactoe

Two example pipelines in one wheel, and the images to try them on. They use only numpy and
vision-workbench. Each pipeline is one file, with a `LABELS` list and a `run` function. For the smallest example, see `flat-boxes`.

| Pipeline | What it gives | When it won't say |
| --- | --- | --- |
| `tictactoe-board` | A `board` space, and nine cells with keys such as `cell:0,2` (row, column) | Refuses with `no_board`, or `no_background` when the border isn't plain |
| `tictactoe-pieces` | An outline round each X and O, wherever it is | No label when a shape is neither. Refuses with `no_background` |

Neither knows about the other. The images to try them on are saved in `example_frames`. The boards in them are
always upright, with plain backgrounds, so good results here say nothing about photos or real screens.

## Put the two results together

Which cell a piece is in is for the caller to work out. The `board` space has one unit per cell, so a
point's whole parts are its column and row.

`position.py`:

```python
from pathlib import Path

import numpy as np
import tictactoe

from vision_workbench.contracts import Frame, Result
from vision_workbench.images import read_image
from vision_workbench.runtime import load_pipeline, validate_result


def read(name: str, frame: Frame) -> Result:
    pipeline = load_pipeline(name)
    session = pipeline.open()
    try:
        return validate_result(pipeline, frame, session.process(frame))
    finally:
        session.close()


def position(board: Result, pieces: Result) -> list[str] | None:
    """The three rows, with . for an empty cell and ? for a piece with no label."""
    if board.status == "refused" or pieces.status == "refused":
        return None
    to_board = np.linalg.inv(board.spaces[0].to_image)
    cells = [["."] * 3 for _ in range(3)]
    for piece in pieces.observations:
        x, y = np.mean(piece.polygon, axis=0)
        across, down, scale = to_board @ (x, y, 1)
        column, row = int(across // scale), int(down // scale)
        if 0 <= row < 3 and 0 <= column < 3:
            cells[row][column] = piece.label or "?"
    return ["".join(row) for row in cells]


if __name__ == "__main__":
    image = Path(tictactoe.__file__).parent / "example_frames" / "game-1.png"
    frame = Frame(image.name, read_image(image))
    rows = position(read("tictactoe-board", frame), read("tictactoe-pieces", frame))
    print("\n".join(rows or ["no board"]))
```

In a clone of the repo, save that as `position.py` and run `uv run python position.py`. It prints:

```text
.X.
XX.
..O
```
