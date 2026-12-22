"""The colour of each label, shared by overlays and the app. Stdlib only."""

import colorsys
from collections.abc import Collection

type Color = tuple[int, int, int]


def label_colors(labels: Collection[str]) -> dict[str, Color]:
    """Give each label a colour that depends only on the pipeline's own list of labels."""
    colors: dict[str, Color] = {}
    for index, label in enumerate(sorted(labels)):
        hue = (0.6 + index * 0.618034) % 1  # golden-ratio steps keep neighbours far apart
        saturation, value = ((0.9, 1.0), (0.5, 1.0), (0.9, 0.7))[index // 8 % 3]
        red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
        colors[label] = (round(red * 255), round(green * 255), round(blue * 255))
    return colors
