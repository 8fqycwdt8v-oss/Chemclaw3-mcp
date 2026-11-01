"""Turn a caller's base64 image into the pixel array the recogniser reads, or refuse it by name.

The image is untrusted bytes, so every bound is checked before Pillow decodes a pixel: the encoded
length (the fleet's request cap is 1 MB, so a bigger image never reaches here), the format (the
raster formats a chemist exports or screenshots, never a vector or a document), and the pixel count
read from the header (a decompression bomb is a few kB that decodes to gigabytes). A phone photo is
turned upright from its EXIF orientation, a 16- or 32-bit greyscale scan is scaled into 8 bits
rather than clipped to white, and transparency is flattened onto white, because a structure drawn
on a transparent background is black-on-nothing.
"""

from __future__ import annotations

import base64
import binascii
import io
from typing import Final

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageOps, UnidentifiedImageError

__all__ = [
    "ACCEPTED_FORMATS",
    "MAX_ENCODED_CHARACTERS",
    "MAX_PIXELS",
    "MIN_SIDE_PIXELS",
    "ImageRefused",
    "decode_image",
]

#: Base64 characters accepted, about 600 kB of image: inside the kit's 1 MB request cap with room
#: for the JSON-RPC envelope, and far above a cropped structure (a 1000 px PNG is 20-80 kB).
MAX_ENCODED_CHARACTERS: Final = 800_000

#: Pixels accepted, read from the header before decoding. The model resizes every image to
#: 512 x 512, so a larger picture adds decode cost and no information; 4096 x 4096 is a full page
#: at 350 dpi.
MAX_PIXELS: Final = 4096 * 4096

#: The shorter side below which no bond or atom label can be resolved.
MIN_SIDE_PIXELS: Final = 32

#: Pillow format names accepted. Raster only: a PDF or SVG is a document, not a depiction. `MPO` is
#: what Pillow calls a JPEG that carries a second image (a phone's preview or depth map).
ACCEPTED_FORMATS: Final = frozenset({"PNG", "JPEG", "MPO", "GIF", "BMP", "TIFF", "WEBP"})

#: Pillow modes holding more than 8 bits per pixel, which `convert` would clip rather than scale.
_WIDE_GREY_MODES: Final = frozenset({"I", "I;16", "I;16B", "I;16L", "I;16N", "F"})


class ImageRefused(ValueError):
    """An image this server will not read, with a message saying what it accepts."""


def decode_image(image_base64: str) -> NDArray[np.uint8]:
    """Decode, bound and flatten one image to an RGB array of shape (height, width, 3).

    Args:
        image_base64: The image file's bytes, base64-encoded; a `data:image/...;base64,` prefix is
            tolerated, because that is how a browser hands an image over.

    Raises:
        ImageRefused: Not base64, too large, not a raster image, a format not accepted, too many
            pixels, or too small to hold a structure.
    """
    text = image_base64.strip()
    if text.startswith("data:"):
        _, _, text = text.partition(",")
    # MIME and PEM base64 wrap lines at 64 or 76 characters; the line breaks are not data.
    text = "".join(text.split())
    if not text:
        raise ImageRefused("the image is empty; pass the image file's bytes, base64-encoded")
    if len(text) > MAX_ENCODED_CHARACTERS:
        raise ImageRefused(
            f"the image is {len(text):,} base64 characters, above this server's "
            f"{MAX_ENCODED_CHARACTERS:,}; crop it to the one structure, or save it as PNG"
        )
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageRefused("the image is not valid base64; pass the file's bytes, encoded") from exc
    try:
        picture = Image.open(io.BytesIO(raw))
        fmt = picture.format or "unknown"
        if fmt not in ACCEPTED_FORMATS:
            raise ImageRefused(
                f"the image is {fmt}, which this server does not read; send one of "
                f"{', '.join(sorted(ACCEPTED_FORMATS))} "
                "(a PDF page must be cropped to an image)"
            )
        width, height = picture.size
        if width * height > MAX_PIXELS:
            raise ImageRefused(
                f"the image is {width} x {height} pixels, above this server's {MAX_PIXELS:,}; "
                "crop it to the one structure"
            )
        if min(width, height) < MIN_SIDE_PIXELS:
            raise ImageRefused(
                f"the image is {width} x {height} pixels; below {MIN_SIDE_PIXELS} pixels on a "
                "side no bond or atom label can be read"
            )
        picture.seek(0)
        upright = ImageOps.exif_transpose(picture) or picture
        rgba = _eight_bit(upright).convert("RGBA")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ImageRefused(
            "the bytes are not an image this server can read; send a PNG or JPEG of the structure"
        ) from exc
    flattened = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    flattened.alpha_composite(rgba)
    return np.asarray(flattened.convert("RGB"), dtype=np.uint8)


def _eight_bit(picture: Image.Image) -> Image.Image:
    """`picture` itself, or a wide greyscale one scaled into 8 bits (`convert` would clip it).

    A value range that fits 8 bits is kept, one that fits 16 bits is divided by 257 (65535 -> 255),
    and anything wider is stretched from its own minimum to its maximum.
    """
    if picture.mode not in _WIDE_GREY_MODES:
        return picture
    values = np.asarray(picture, dtype=np.float64)
    low, high = float(np.min(values)), float(np.max(values))
    if picture.mode == "F" and high <= 1.0 and low >= 0.0:
        scaled = values * 255.0
    elif low >= 0.0 and high <= 255.0:
        scaled = values
    elif low >= 0.0 and high <= 65535.0:
        scaled = values / 257.0
    else:
        scaled = (values - low) / ((high - low) or 1.0) * 255.0
    return Image.fromarray(np.clip(np.rint(scaled), 0, 255).astype(np.uint8))
