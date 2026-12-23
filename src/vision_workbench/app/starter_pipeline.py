"""Finds one thing in an image.

It already works: it puts a box round whatever stands out from a plain background. Change it a step
at a time, and press Check code when you want to know that it still fits together.

LABELS  every label this pipeline may give. Add yours here first.
run     called once for each image. It returns a list of what it found, or [] for nothing.

`run` can also take `memory`, to keep something for the next image: `memory["last"] = found`, then
`memory.get("last")`. Any other parameter is a setting, which the Config tab shows as a form.
"""

from vision_workbench.authoring import Found, Image, Mask, Show, bounds, box, foreground, setting

LABELS = ["target"]


def run(
    image: Image,
    show: Show,
    contrast: int = setting(60, low=0, high=255, help="How far a colour is from the background's"),
) -> list[Found]:
    # Step 1: which pixels matter? `show` puts a picture of a step in the Stages tab.
    mask = foreground(image, contrast)
    if mask is None:
        return []
    show("mask", mask)

    # Step 2: where is the thing you're looking for?
    found = find(mask)
    if found is None:
        return []

    # Step 3: say what it is, and where.
    return [Found(label="target", outline=box(*found))]


def find(mask: Mask) -> tuple[int, int, int, int] | None:
    """The left, top, right and bottom of the thing. Replace this with your own."""
    return bounds(mask)
