"""The tictactoe-pieces pipeline: every X and O, wherever it is. It knows nothing of the board."""

import numpy as np
from numpy.typing import NDArray

from vision_workbench.authoring import (
    Found,
    Image,
    Mask,
    Refuse,
    Show,
    box,
    foreground,
    longest_run,
    setting,
    shapes,
)

LABELS = ["X", "O"]


def run(
    image: Image,
    show: Show,
    min_size: int = setting(
        8, low=3, help="Shapes narrower or lower than this many pixels are ignored."
    ),
    min_score: float = setting(
        0.6, low=0, high=1, help="Below this, the piece is reported with no label."
    ),
) -> list[Found]:
    mask = foreground(image)
    if mask is None:
        raise Refuse("no_background", "the border is not one plain colour")
    show("foreground", mask)

    kept = np.zeros(mask.shape, np.bool_)
    found: list[Found] = []
    for left, top, shape in shapes(mask):
        height, width = shape.shape
        if min(height, width) < min_size or _is_ruled(shape):
            continue
        kept[top : top + height, left : left + width] |= shape
        scores = _scores(shape)
        label = max(scores, key=lambda mark: scores[mark])
        found.append(
            Found(
                label=label if scores[label] >= min_score else None,
                score=scores[label],
                outline=box(left, top, left + width, top + height),
                key=f"piece-{len(found)}",
                kind="piece",
            )
        )
    show("shapes", kept)
    return found


def _is_ruled(shape: Mask) -> bool:
    """Whether it is made of thin, straight lines along the image's edges, as a grid is."""
    height, width = shape.shape
    if max(height, width) > 2 * min(height, width):
        return True
    start, stop = longest_run(shape[shape.sum(axis=1).argmax()])
    return bool(shape.mean() < 0.3 and stop - start > 0.9 * width)


def _scores(shape: Mask) -> dict[str, float]:
    """How well a shape matches an X and an O that fill the same box with the same number of pixels.

    1 is a perfect match, and 0 is no better than chance.
    """
    height, width = shape.shape
    v = np.abs((np.arange(height) + 0.5) * 2 / height - 1)[:, None]
    u = np.abs((np.arange(width) + 0.5) * 2 / width - 1)[None, :]
    off_diagonal = np.abs(u - v)
    radius = np.hypot(u, v)
    from_ring = np.abs(radius - radius[shape].mean())
    return {
        "X": _match(shape, np.where(off_diagonal <= 0.6, off_diagonal, np.inf)),
        "O": _match(shape, np.where(radius >= 0.5, from_ring, np.inf)),
    }


def _match(shape: Mask, distance: NDArray[np.float64]) -> float:
    """Compare a shape with the same number of pixels taken in order of `distance`."""
    count = int(shape.sum())
    if count == shape.size:
        return 0.0
    nearest = np.argsort(distance, axis=None, kind="stable")[:count]
    ideal = nearest[np.isfinite(distance.flat[nearest])]
    share, chance = shape.flat[ideal].sum() / count, count / shape.size
    return float(np.clip((share - chance) / (1 - chance), 0, 1))
