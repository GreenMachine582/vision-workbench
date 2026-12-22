"""What both pipelines need from an image. Pure numpy; knows nothing about boards or pieces."""

import numpy as np
from numpy.typing import NDArray

MIN_CONTRAST = 60
"""How far a colour must be from the background's, as a distance in RGB."""

type Mask = NDArray[np.bool_]


def foreground(pixels: NDArray[np.uint8]) -> Mask | None:
    """Which pixels stand out from the background, or None if the border isn't one plain colour."""
    border = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]])
    background = np.median(border, axis=0)
    mask: Mask = np.linalg.norm(pixels - background, axis=2) > MIN_CONTRAST
    edge = np.concatenate([mask[0], mask[-1], mask[:, 0], mask[:, -1]])
    return None if edge.mean() > 0.05 else mask


def runs(present: Mask) -> list[tuple[int, int]]:
    """The [start, stop) ranges of consecutive True values."""
    edges = np.flatnonzero(np.diff(present.astype(np.int8), prepend=0, append=0))
    return [(int(start), int(stop)) for start, stop in edges.reshape(-1, 2)]


def longest_run(present: Mask) -> tuple[int, int]:
    return max(runs(present), key=lambda run: run[1] - run[0], default=(0, 0))
