"""Find image files and read them as 8-bit RGB. Needs the optional extra `images` (Pillow)."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageOps

IMAGE_SUFFIXES = frozenset({".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"})

# Modes that hold 8 bits or fewer for each channel, so converting them to RGB can't clip.
_EIGHT_BIT_MODES = frozenset(
    {"1", "L", "LA", "La", "P", "PA", "RGB", "RGBA", "RGBa", "RGBX", "CMYK", "YCbCr"}
)


class ImageError(Exception):
    """An image, or a folder of them, can't be read. The message says why."""


def find_images(source: Path) -> dict[str, Path]:
    """Return the images at `source` by name, in the order to process them.

    A folder is searched with its subfolders. A name is the path below the folder, with `/` on
    every system. Names are ordered part by part, by character code, so the order is the same on
    every system too. A single file is taken whatever its extension.
    """
    if source.is_file():
        return {source.name: source}
    if not source.is_dir():
        raise ImageError(f"no such file or folder: {source}")
    found = [
        path
        for path in source.rglob("*")
        if path.suffix.lower() in IMAGE_SUFFIXES and path.is_file()
    ]
    if not found:
        kinds = ", ".join(sorted(IMAGE_SUFFIXES))
        raise ImageError(f"no images in {source} (looked for {kinds})")
    # Compare plain strings: on Windows, paths themselves compare without regard to case.
    parts = sorted((path.relative_to(source).parts, path) for path in found)
    return {"/".join(names): path for names, path in parts}


def read_image(path: Path) -> NDArray[np.uint8]:
    """Read one image as height x width x 3, RGB, the right way up."""
    try:
        with Image.open(path) as image:
            # A phone's MPO holds the photo first, then extras such as a depth map.
            if getattr(image, "n_frames", 1) > 1 and image.format != "MPO":
                raise ImageError("it holds several images; save the one you want on its own")
            # Turning the image upright drops its format, so look at that first.
            if image.mode.startswith("I;16") and image.format == "PNG":
                return _grey16_to_rgb(ImageOps.exif_transpose(image))
            return _to_rgb(ImageOps.exif_transpose(image))
    except ImageError:
        raise
    except Exception as error:  # a damaged file can raise almost anything from a decoder
        raise ImageError(f"not a readable image: {error}") from error


def _grey16_to_rgb(image: Image.Image) -> NDArray[np.uint8]:
    """Keep the high byte, as Pillow does for 16-bit colour. Its own conversion would clip.

    Only for PNG, where 65535 always means white. In a TIFF the same type may hold 12-bit data.
    """
    if "transparency" in image.info:
        raise ImageError("16-bit greyscale with a transparent colour isn't supported")
    grey = (np.asarray(image) >> 8).astype(np.uint8)
    return np.repeat(grey[:, :, np.newaxis], 3, axis=2)


def _to_rgb(image: Image.Image) -> NDArray[np.uint8]:
    if image.mode not in _EIGHT_BIT_MODES:
        raise ImageError(
            f"its pixels are {image.mode}, not 8-bit; convert it to 8-bit first, "
            "choosing which values become black and white"
        )
    if image.has_transparency_data:
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, (0, 0, 0, 255)), image)
    return np.asarray(image.convert("RGB"))
