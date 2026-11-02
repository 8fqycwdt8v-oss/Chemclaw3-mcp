"""The image boundary: every bound refused by name before a pixel is decoded."""

from __future__ import annotations

import base64
import io
from collections.abc import Callable

import numpy as np
import pytest
from chemclaw_mcp_ocsr.engine.image import (
    MAX_ENCODED_CHARACTERS,
    MAX_PIXELS,
    MIN_SIDE_PIXELS,
    ImageRefused,
    decode_image,
)
from PIL import Image


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "BMP", "TIFF", "WEBP", "GIF"])
def test_each_accepted_raster_format_decodes_to_rgb(
    fmt: str, png_base64: Callable[..., str]
) -> None:
    """Height x width x 3, uint8, whatever the container."""
    pixels = decode_image(png_base64(size=(200, 120), fmt=fmt))
    assert pixels.shape == (120, 200, 3)
    assert pixels.dtype == np.uint8


def test_a_data_url_prefix_is_accepted(png_base64: Callable[..., str]) -> None:
    """A browser hands an image over as a data URL."""
    pixels = decode_image("data:image/png;base64," + png_base64())
    assert pixels.shape == (300, 300, 3)


def test_transparency_is_flattened_onto_white() -> None:
    """Black-on-transparent must not become black-on-black."""
    buffer = io.BytesIO()
    Image.new("RGBA", (64, 64), (0, 0, 0, 0)).save(buffer, format="PNG")
    pixels = decode_image(base64.b64encode(buffer.getvalue()).decode())
    assert int(np.min(pixels)) == 255


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("not base64 at all!", "not valid base64"),
        (base64.b64encode(b"%PDF-1.7 not an image").decode(), "not an image"),
        ("A" * (MAX_ENCODED_CHARACTERS + 4), "base64 characters"),
    ],
)
def test_bad_payloads_are_refused_by_name(payload: str, message: str) -> None:
    """Each refusal says what was wrong, so the model can fix the call."""
    with pytest.raises(ImageRefused, match=message):
        decode_image(payload)


def test_a_format_outside_the_raster_set_is_refused(
    blank_base64: Callable[..., str],
) -> None:
    """An ICO is an image Pillow reads, but not one a chemist sends a structure as."""
    with pytest.raises(ImageRefused, match="does not read"):
        decode_image(blank_base64(64, 64, fmt="ICO"))


def test_too_many_pixels_is_refused_from_the_header(blank_base64: Callable[..., str]) -> None:
    """A large canvas compresses to a few kB; the bound is on pixels, not bytes."""
    side = int(MAX_PIXELS**0.5) + 16
    payload = blank_base64(side, side, mode="1")
    assert len(payload) < MAX_ENCODED_CHARACTERS
    with pytest.raises(ImageRefused, match="pixels, above"):
        decode_image(payload)


def test_an_image_too_small_to_hold_a_structure_is_refused(
    blank_base64: Callable[..., str],
) -> None:
    """Below the floor nothing can be read, so the model is never asked."""
    with pytest.raises(ImageRefused, match=f"below {MIN_SIDE_PIXELS} pixels"):
        decode_image(blank_base64(MIN_SIDE_PIXELS - 1, 200))


def test_a_refusal_is_a_value_error_so_it_reaches_the_model_verbatim() -> None:
    """`connector_app` passes a `ValueError` through and replaces anything else."""
    assert issubclass(ImageRefused, ValueError)


def test_base64_wrapped_at_76_characters_is_read(png_base64: Callable[..., str]) -> None:
    """MIME and PEM tools wrap lines; the breaks are not data (review 2026-11-01)."""
    flat = png_base64()
    wrapped = "\n".join(flat[i : i + 76] for i in range(0, len(flat), 76))
    assert decode_image(wrapped).shape == (300, 300, 3)


def test_a_phone_jpeg_with_a_second_embedded_image_is_read() -> None:
    """Pillow reports such a JPEG as `MPO`; refusing it told the caller to send a JPEG."""
    first = Image.new("RGB", (120, 80), "white")
    buffer = io.BytesIO()
    first.save(buffer, format="MPO", save_all=True, append_images=[Image.new("RGB", (60, 40))])
    assert Image.open(io.BytesIO(buffer.getvalue())).format == "MPO"
    pixels = decode_image(base64.b64encode(buffer.getvalue()).decode())
    assert pixels.shape == (80, 120, 3)
    assert int(np.min(pixels)) == 255, "the first frame was not the one read"


def test_a_photo_is_turned_upright_from_its_exif_orientation() -> None:
    """Orientation 6 (rotate 90 clockwise to display): stored 200 x 100, shown 100 x 200."""
    stored = Image.new("RGB", (200, 100), "white")
    exif = Image.Exif()
    exif[0x0112] = 6
    buffer = io.BytesIO()
    stored.save(buffer, format="JPEG", exif=exif)
    assert decode_image(base64.b64encode(buffer.getvalue()).decode()).shape == (200, 100, 3)


@pytest.mark.parametrize(("mode", "fmt"), [("I;16", "PNG"), ("I", "TIFF")])
def test_a_16_bit_greyscale_scan_is_scaled_not_clipped_to_white(mode: str, fmt: str) -> None:
    """Paper at 60000 and ink at 3000 must stay light and dark, not both become 255."""
    values = np.full((64, 64), 60000, dtype=np.uint16)
    values[20:40, 10:50] = 3000
    picture = Image.fromarray(values)
    assert picture.mode == "I;16"
    if mode == "I":
        picture = picture.convert("I")
    buffer = io.BytesIO()
    picture.save(buffer, format=fmt)
    pixels = decode_image(base64.b64encode(buffer.getvalue()).decode())
    assert int(pixels[30, 30, 0]) == round(3000 / 257)
    assert int(pixels[5, 5, 0]) == round(60000 / 257)
