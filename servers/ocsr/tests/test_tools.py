"""The tool as the agent calls it: decoded, read off the event loop, and refused readably."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest
from chemclaw_mcp_ocsr import tools
from chemclaw_mcp_ocsr.engine.image import ImageRefused


async def test_a_drawing_is_read_into_a_checked_structure(
    fake: Any, png_base64: Callable[..., str]
) -> None:
    """The stand-in answers aspirin; the tool's answer carries RDKit's description of it."""
    reading = await tools.structure_from_image(png_base64())
    assert reading.parsed is True
    assert reading.formula == "C9H8O4"
    assert fake.calls[-1][0] == (300, 300, 3)
    assert fake.calls[-1][1] is False


async def test_the_reading_runs_off_the_event_loop(
    fake: Any, png_base64: Callable[..., str]
) -> None:
    """A forward pass on the loop would stall every other request and the readiness probe."""
    await tools.structure_from_image(png_base64())
    assert fake.calls[-1][2] != threading.get_ident()


async def test_hand_drawn_is_passed_to_the_model(fake: Any, png_base64: Callable[..., str]) -> None:
    """The second model is selected by the argument and named in the answer."""
    reading = await tools.structure_from_image(png_base64(), hand_drawn=True)
    assert fake.calls[-1][1] is True
    assert reading.hand_drawn_model is True


async def test_a_bad_image_is_refused_before_the_model_is_asked(fake: Any) -> None:
    """The model never sees bytes that are not an image."""
    with pytest.raises(ImageRefused, match="not valid base64"):
        await tools.structure_from_image("%%%")
    assert fake.calls == []


def test_the_tool_docstring_says_what_a_reading_is_not() -> None:
    """The docstring is the prompt: one structure, review flag, and not an identification."""
    doc = tools.structure_from_image.__doc__ or ""
    for phrase in ("ONE chemical structure", "needs_review", "not an identification", "Markush"):
        assert phrase in doc
