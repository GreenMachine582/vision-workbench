"""The flat-boxes pipeline: flat-coloured boxes on a plain background."""

import numpy as np

from vision_workbench.authoring import (
    Found,
    Image,
    Mask,
    Memory,
    Reading,
    Refuse,
    box,
    runs,
    setting,
)
from vision_workbench.contracts import Space

type Color = tuple[int, int, int]

LABELS = ["red", "green", "blue"]
COLORS: dict[Color, str] = {(255, 0, 0): "red", (0, 255, 0): "green", (0, 0, 255): "blue"}

MAX_COLORS = 64
"""An image with more colours than this isn't flat."""


def run(
    image: Image,
    memory: Memory,
    min_area: int = setting(
        16, low=1, help="Boxes with fewer filled pixels than this are ignored."
    ),
) -> Reading:
    colors = _colors(image)
    if len(colors) > MAX_COLORS:
        raise Refuse("not_flat", f"more than {MAX_COLORS} distinct colours")
    if memory.get("background") is None:  # the first image that can be read sets it for the rest
        memory["background"] = _border_color(image)

    boxes = []
    for color in colors:
        if color == memory["background"]:
            continue
        mask = (image != color).sum(axis=2) == 0
        for top, left, bottom, right in _cut(mask, 0, 0):
            filled = int(mask[top:bottom, left:right].sum())
            if filled >= min_area:
                boxes.append((top, left, bottom, right, filled, color))

    found: list[Found] = []
    for top, left, bottom, right, filled, color in sorted(boxes):  # from top to bottom
        width, height = right - left, bottom - top
        found.append(
            Found(
                label=COLORS.get(color),  # None, so no label, for any other colour
                score=filled / (width * height),
                outline=box(left, top, right, bottom),
                key=f"box-{len(found)}",
                kind="box",
                data={"color": color, "width": width, "height": height},
            )
        )
    height, width = image.shape[:2]
    whole = Space(name="frame", to_image=((width, 0, 0), (0, height, 0), (0, 0, 1)))
    return Reading(found, [whole])


def _border_color(image: Image) -> Color:
    border = np.concatenate([image[0], image[-1], image[:, 0], image[:, -1]])
    if (border != border[0]).any():
        raise Refuse("no_background", "the border is not one colour")
    return int(border[0][0]), int(border[0][1]), int(border[0][2])


def _colors(image: Image) -> list[Color]:
    """Each colour in the image once, in order of red, then green, then blue."""
    flat = image.reshape(-1, 3)
    codes = flat[:, 0].astype(int) * 65536 + flat[:, 1].astype(int) * 256 + flat[:, 2]
    codes = codes[np.argsort(codes)]
    once = np.concatenate([codes[:1], codes[1:][np.diff(codes) != 0]])
    return [(int(c) // 65536, int(c) // 256 % 256, int(c) % 256) for c in once]


def _cut(mask: Mask, top: int, left: int) -> list[tuple[int, int, int, int]]:
    """Split `mask` at empty rows, then at empty columns, until each part is one blob.

    Returns (top, left, bottom, right) for each part, in the whole image's pixels.
    """
    rows = runs(mask.any(axis=1))
    if len(rows) > 1:
        return [part for a, b in rows for part in _cut(mask[a:b], top + a, left)]
    columns = runs(mask.any(axis=0))
    if len(columns) > 1:
        return [part for a, b in columns for part in _cut(mask[:, a:b], top, left + a)]
    if not rows:
        return []
    return [(top + rows[0][0], left + columns[0][0], top + rows[0][1], left + columns[0][1])]
