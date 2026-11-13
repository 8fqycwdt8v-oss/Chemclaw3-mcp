"""`admission_gate`: the one decorator every gated server uses instead of its own copy.

Properties: the tool keeps its signature (MCPServer builds its schema from it), the marker the fleet
tests look for is stamped, the gate and the charge are looked up per call (so a test that swaps a
server's gate is obeyed), the charge names the tool, and a call its signature refuses costs no slot.
"""

from __future__ import annotations

import asyncio
import inspect

import pytest
from mcp_server_kit.limits import ADMISSION_MARKER, Admission, AtCapacityError, admission_gate


class _Gate(Admission):
    unit = "probe"
    server = "probe"

    def acquire(self, what: str, cost: int = 1) -> int:
        taken = self.take(cost)
        if taken.charged is None:
            raise self.refuse(f"{what} refused")
        return taken.charged


def test_the_wrapped_tool_keeps_its_signature_and_carries_the_marker() -> None:
    gate = _Gate(1)

    @admission_gate(lambda: gate, lambda name: gate.acquire(name))
    async def read(image: str, hand_drawn: bool = False) -> str:
        """Doc."""
        return image

    assert list(inspect.signature(read).parameters) == ["image", "hand_drawn"]
    assert read.__name__ == "read" and read.__doc__ == "Doc."
    assert getattr(read, ADMISSION_MARKER) is True


def test_the_gate_and_the_charge_are_looked_up_on_every_call() -> None:
    """A server's `_admission` replaced after decoration is the gate the next call uses."""
    gates = {"current": _Gate(1)}
    charged: list[tuple[str, int]] = []

    def charge(name: str) -> int:
        charged.append((name, 2))
        return gates["current"].acquire(name, 2)

    @admission_gate(lambda: gates["current"], charge)
    async def tool() -> int:
        return gates["current"].in_flight

    gates["current"] = _Gate(3)
    assert asyncio.run(tool()) == 2
    assert charged == [("tool", 2)]
    assert gates["current"].in_flight == 0


def test_a_full_gate_refuses_before_the_work_runs() -> None:
    gate = _Gate(1)
    ran: list[bool] = []

    @admission_gate(lambda: gate, lambda name: gate.acquire(name))
    async def tool() -> None:
        ran.append(True)

    gate.take()
    with pytest.raises(AtCapacityError, match="tool refused"):
        asyncio.run(tool())
    assert ran == []


def test_a_call_its_signature_refuses_costs_no_slot() -> None:
    gate = _Gate(1)

    @admission_gate(lambda: gate, lambda name: gate.acquire(name))
    async def tool(x: int) -> int:
        return x

    with pytest.raises(TypeError):
        asyncio.run(tool(not_an_argument=1))  # type: ignore[call-arg]
    assert gate.in_flight == 0
