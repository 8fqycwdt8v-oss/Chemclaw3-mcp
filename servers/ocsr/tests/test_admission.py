"""The reading ceiling, and the offload without which a ceiling means nothing.

`engine/admission.py` has the measurement. A full pod refuses promptly, the slot outlives a caller
that gave up, the one tool is gated, and the ceiling fits the manifest's budget.
"""

from __future__ import annotations

import asyncio
import inspect
import math
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from chemclaw_mcp_ocsr import tools
from chemclaw_mcp_ocsr.engine.admission import (
    ADMISSION_MARKER,
    DEFAULT_MAX_CONCURRENT_READINGS,
    VARIABLE,
    WORST_READING_SECONDS,
    Admission,
)
from mcp_server_kit.testing import reimported

MANIFEST = Path(__file__).resolve().parents[1] / "connector.yaml"


async def _settle() -> None:
    """Let the shielded task's done-callback run, which is what gives a slot back."""
    for _ in range(20):
        await asyncio.sleep(0)


@pytest.fixture
def one_slot(monkeypatch: pytest.MonkeyPatch) -> Iterator[Admission]:
    """Run the server's gate at a ceiling of one, so "full" is one reading."""
    gate = Admission(1)
    monkeypatch.setattr(tools, "_admission", gate)
    yield gate


async def test_a_full_pod_refuses_the_next_reading_before_starting_it(
    one_slot: Admission, fake: Any, png_base64: Callable[..., str]
) -> None:
    """One reading in flight, the next refused promptly and never reaching the model."""
    fake.block = True
    image = png_base64()
    running = asyncio.ensure_future(tools.structure_from_image(image))
    await asyncio.to_thread(fake.started.wait, 30)
    assert one_slot.in_flight == 1

    started = time.perf_counter()
    with pytest.raises(ValueError, match="already reading 1 images") as refused:
        await tools.structure_from_image(image)
    assert time.perf_counter() - started < 0.5, "a slow refusal is a queue"
    assert str(refused.value).startswith("[ocsr-at-capacity]")
    assert "this server scales by replicas" in str(refused.value)

    fake.finish.set()
    await running
    await _settle()
    assert one_slot.in_flight == 0
    assert len(fake.calls) == 1, "a refused call reached the model anyway"


async def test_the_slot_is_held_until_the_reading_finishes_not_until_the_caller_gives_up(
    one_slot: Admission, fake: Any, png_base64: Callable[..., str]
) -> None:
    """Releasing on cancellation would admit a retry beside a forward pass still running."""
    fake.block = True
    running = asyncio.ensure_future(tools.structure_from_image(png_base64()))
    await asyncio.to_thread(fake.started.wait, 30)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    await _settle()
    assert one_slot.in_flight == 1, "the slot came back while the worker thread was still running"
    fake.finish.set()
    for _ in range(300):
        await asyncio.sleep(0.01)
        if one_slot.in_flight == 0:
            break
    assert one_slot.in_flight == 0


async def test_a_call_its_signature_refuses_costs_no_slot(one_slot: Admission) -> None:
    """The work is built before the charge, so a `TypeError` cannot leak a slot."""
    with pytest.raises(TypeError):
        await tools.structure_from_image(not_an_argument=1)  # type: ignore[call-arg]
    assert one_slot.in_flight == 0


def test_the_one_tool_is_gated_and_asynchronous() -> None:
    """Derived from the served surface, so a heavy tool added later is gated or this fails."""
    served = {tool.name: tool.fn for tool in tools.server._tool_manager.list_tools()}
    gated = {name for name, fn in served.items() if getattr(fn, ADMISSION_MARKER, False)}
    assert gated == set(served) == {"structure_from_image"}
    assert inspect.iscoroutinefunction(served["structure_from_image"])


def test_the_ceiling_fits_inside_the_callers_budget() -> None:
    """N serialised worst cases must finish inside half of the manifest's `request_timeout`."""
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    budget = float(manifest["endpoint"]["request_timeout"])
    assert math.floor(budget / (2 * WORST_READING_SECONDS)) == DEFAULT_MAX_CONCURRENT_READINGS


def test_the_ceiling_is_an_environment_variable_and_the_shipped_gate_uses_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read off the module under two environments, so the served gate is the one under test."""
    monkeypatch.delenv(VARIABLE, raising=False)
    assert reimported(tools)._admission.limit == DEFAULT_MAX_CONCURRENT_READINGS
    monkeypatch.setenv(VARIABLE, "1")
    assert reimported(tools)._admission.limit == 1
    monkeypatch.setenv(VARIABLE, "0")
    with pytest.raises(ValueError, match=VARIABLE):
        reimported(tools)
