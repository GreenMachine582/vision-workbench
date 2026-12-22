"""Draw a result over its frame. Needs the optional extra `images` (Pillow).

The frame keeps its size, so outlines sit exactly where the pipeline put them. Everything that
can't be drawn on it is said in a panel underneath.
"""

import colorsys
from collections import Counter
from collections.abc import Collection, Iterator, Sequence
from io import BytesIO
from math import dist

from PIL import Image, ImageDraw, ImageFont

from vision_workbench.contracts import Frame, Observation, Result

type Color = tuple[int, int, int]
type XY = tuple[float, float]

BLACK, WHITE = (0, 0, 0), (255, 255, 255)
_PANEL, _TEXT, _ALERT = (32, 32, 32), (235, 235, 235), (255, 120, 120)
_FONT = ImageFont.load_default(12)
_ROW = 18
_MARGIN = 8
_SWATCH = 14
_MIN_WIDTH = 480
_MAX_LISTED = 40
_SMALL = 24  # px: an outline narrower than this gets a thin line, to leave its inside visible
_FAR = 100_000.0  # px: points further out are pulled in, so a wild one can't stall the drawing


def label_colors(labels: Collection[str]) -> dict[str, Color]:
    """Give each label a colour that depends only on the pipeline's own list of labels."""
    colors: dict[str, Color] = {}
    for index, label in enumerate(sorted(labels)):
        hue = (0.6 + index * 0.618034) % 1  # golden-ratio steps keep neighbours far apart
        saturation, value = ((0.9, 1.0), (0.5, 1.0), (0.9, 0.7))[index // 8 % 3]
        red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
        colors[label] = (round(red * 255), round(green * 255), round(blue * 255))
    return colors


def draw_overlay(frame: Frame, result: Result, labels: Collection[str]) -> Image.Image:
    """Return the frame with `result` drawn on it and a panel underneath."""
    height, width = frame.pixels.shape[:2]
    colors = label_colors(labels)
    picture = Image.fromarray(frame.pixels)
    draw = ImageDraw.Draw(picture)

    unlisted: list[Observation] = []
    texts: list[tuple[XY, str]] = []
    outside = without_text = 0
    for seen in result.observations:
        if not seen.polygon:
            unlisted.append(seen)
            continue
        xs, ys = [x for x, _ in seen.polygon], [y for _, y in seen.polygon]
        if max(xs) < 0 or max(ys) < 0 or min(xs) >= width or min(ys) >= height:
            outside += 1
            continue
        box = (max(xs) - min(xs), max(ys) - min(ys))
        points = [(_near(x), _near(y)) for x, y in seen.polygon]
        line = 1 if min(box) < _SMALL else 2
        color = None if seen.label is None else colors[seen.label]
        _outline(draw, _inset(points, (line + 1) / 2), color, line)
        wanted, area = _texts(seen), abs(_signed_area(points))
        text = next((t for t in wanted if _fits(t, box, area)), None)
        without_text += text != wanted[0]
        if text is not None:
            texts.append((((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), text))
    for center, text in texts:  # last, so no outline crosses them
        draw.rectangle(draw.textbbox(center, text, _FONT, anchor="mm"), fill=BLACK)
        draw.text(center, text, WHITE, _FONT, anchor="mm")

    rows = list(_panel(result, colors, unlisted, outside, without_text, max(width, _MIN_WIDTH)))
    canvas = Image.new(
        "RGB", (max(width, _MIN_WIDTH), height + len(rows) * _ROW + 2 * _MARGIN), _PANEL
    )
    canvas.paste(picture, (0, 0))
    draw = ImageDraw.Draw(canvas)
    for index, (text, color, swatch) in enumerate(rows):
        x, y = _MARGIN, height + _MARGIN + index * _ROW
        if swatch is not None:
            corners = [(x, y + 2), (x + 13, y + 2), (x + 13, y + 14), (x, y + 14)]
            _outline(draw, corners, None if swatch == WHITE else swatch, 2)
            x += _SWATCH + _MARGIN
        draw.text((x, y + _ROW / 2), text, color, _FONT, anchor="lm")
    return canvas


def overlay_png(frame: Frame, result: Result, labels: Collection[str]) -> bytes:
    buffer = BytesIO()
    draw_overlay(frame, result, labels).save(buffer, "PNG")
    return buffer.getvalue()


def _panel(
    result: Result,
    colors: dict[str, Color],
    unlisted: list[Observation],
    outside: int,
    without_text: int,
    width: int,
) -> Iterator[tuple[str, Color, Color | None]]:
    """Yield the panel's rows: text, its colour, and a swatch. A white swatch is an abstention."""

    def wrapped(text: str, color: Color = _TEXT) -> Iterator[tuple[str, Color, None]]:
        for line in _wrap(text, width - 2 * _MARGIN):
            yield line, color, None

    yield from wrapped(f"{result.frame_id}: {result.status}, {len(result.observations)} seen")
    if result.refusal is not None:
        yield from wrapped(f"REFUSED {result.refusal.code}: {result.refusal.detail}", _ALERT)

    legend_width = width - 3 * _MARGIN - _SWATCH
    counts = Counter(seen.label for seen in result.observations)
    for label in sorted(label for label in counts if label is not None):
        first, *rest = _wrap(f"{label}: {counts[label]}", legend_width)
        yield first, _TEXT, colors[label]
        for line in rest:
            yield line, _TEXT, None
    if counts[None]:
        yield f"abstained (dashed): {counts[None]}", _TEXT, WHITE

    if without_text:
        yield from wrapped(f"no room for all the text: {without_text} (it is in the JSON result)")
    if outside:
        yield from wrapped(f"outside the picture, not drawn: {outside}")
    if unlisted:
        yield from wrapped(f"no outline: {len(unlisted)}")
        for seen in unlisted[:_MAX_LISTED]:
            yield from wrapped(f"  {seen.key} = {_texts(seen)[0]}")
        if len(unlisted) > _MAX_LISTED:
            more = len(unlisted) - _MAX_LISTED
            yield from wrapped(f"  and {more} more, in the JSON result")


def _outline(
    draw: ImageDraw.ImageDraw, points: Sequence[XY], color: Color | None, width: int
) -> None:
    """Draw a closed outline: solid in `color`, or black and white dashes for an abstention."""
    closed = [*points, points[0]]
    if color is not None:
        draw.line(closed, color, width)
        return
    draw.line(closed, BLACK, width)
    for (x0, y0), (x1, y1) in zip(closed, closed[1:], strict=False):
        length = max(abs(x1 - x0), abs(y1 - y0))
        for start in range(0, int(length), 6):
            a, b = start / length, min(start + 3, length) / length
            dash = [(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t) for t in (a, b)]
            draw.line(dash, WHITE, width)


def _inset(points: Sequence[XY], by: float) -> list[XY]:
    """Move an outline inwards, so that it and a touching neighbour's don't cover each other.

    Tiny and thin shapes move less, so that they don't turn inside out.
    """
    corners = [p for p, before in zip(points, [points[-1], *points], strict=False) if p != before]
    around = [*corners[1:], *corners[:1]]
    area = _signed_area(corners)
    if area == 0:
        return list(points)
    by = min(by, abs(area) / sum(map(dist, corners, around)))
    side = by if area > 0 else -by
    # Each edge's unit normal, pointing inwards and `by` long.
    normals = [
        (-(y1 - y0) * side / dist((x0, y0), (x1, y1)), (x1 - x0) * side / dist((x0, y0), (x1, y1)))
        for (x0, y0), (x1, y1) in zip(corners, around, strict=True)
    ]
    moved = []
    for (x, y), (x1, y1), (x2, y2) in zip(corners, [normals[-1], *normals], normals, strict=False):
        # Where the two moved edges meet. The limit keeps a sharp corner from shooting off.
        reach = 1 / max(1 + (x1 * x2 + y1 * y2) / side**2, 0.25)
        moved.append((x + (x1 + x2) * reach, y + (y1 + y2) * reach))
    return moved


def _texts(seen: Observation) -> list[str]:
    """What to write for an observation, the fullest first."""
    name = "?" if seen.label is None else _plain(seen.label)
    return [name] if seen.score is None else [f"{name} {seen.score:.2f}", name]


def _fits(text: str, box: tuple[float, float], area: float) -> bool:
    """Whether `text` leaves most of an outline's inside visible."""
    left, top, right, bottom = _FONT.getbbox(text, anchor="mm")
    width, height = right - left, bottom - top
    return width + 6 <= box[0] and height + 6 <= box[1] and width * height <= area / 4


def _signed_area(points: Sequence[XY]) -> float:
    pairs = zip(points, [*points[1:], *points[:1]], strict=True)
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairs) / 2


def _wrap(text: str, width: int) -> list[str]:
    """Break `text` into lines that fit `width`, inside a word if need be."""
    lines = [""]
    for char in _plain(text):
        if _FONT.getlength(lines[-1] + char) > width:
            head, space, tail = lines[-1].rpartition(" ")
            if space and head.strip():
                lines[-1:] = [head, tail]
            else:
                lines.append("")
        lines[-1] += char
    return lines


def _plain(text: str) -> str:
    """Escape what the built-in font can't show, so that it doesn't become an empty box."""
    return "".join(
        char if char.isprintable() and ord(char) < 0x180 else char.encode("unicode_escape").decode()
        for char in text
    )


def _near(value: float) -> float:
    return min(max(value, -_FAR), _FAR)
