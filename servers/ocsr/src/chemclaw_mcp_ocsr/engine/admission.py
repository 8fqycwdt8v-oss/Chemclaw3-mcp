"""How many image readings this server runs at once — one past the ceiling is refused, not held.

A reading is one TensorFlow forward pass (EfficientNet-V2 encoder, then a transformer decoding one
token at a time). TensorFlow's thread pools are process-wide and pinned to the pod's two CPUs
(`engine/backend.TENSORFLOW_THREADS`, the image's `TF_NUM_INTRAOP_THREADS`), so the process spends
the same threads however many readings are admitted, and admitted readings share them rather than
adding throughput: N in flight each take about N times as long. The ceiling is therefore derived
from the caller's budget, as `servers/kinetics` derives its own: N serialised worst-case readings
must finish inside half of `connector.yaml`'s `request_timeout` (`tests/test_admission.py` holds
this against the manifest).

Admission control, not a clock: cancelling the awaiting coroutine does not stop the worker thread,
while refusing before work starts orphans nothing. A refusal is a `ValueError`, which
`connector_app` passes to the caller verbatim.
"""

from __future__ import annotations

from mcp_server_kit.limits import ADMISSION_MARKER as KIT_ADMISSION_MARKER
from mcp_server_kit.limits import Admission as KitAdmission

__all__ = [
    "ADMISSION_MARKER",
    "DEFAULT_MAX_CONCURRENT_READINGS",
    "VARIABLE",
    "WORST_READING_SECONDS",
    "Admission",
]

# The marker `admission_gate` stamps on a gated tool; the kit owns it, re-exported for the tests.
ADMISSION_MARKER = KIT_ADMISSION_MARKER

#: The environment variable the ceiling is read from, in `tools.py`.
VARIABLE = "CHEMCLAW_OCSR_MAX_CONCURRENT_READINGS"

#: The slowest single reading, in seconds, on the pod. Measured 2026-11-01 on an Apple M-series Mac
#: with TensorFlow pinned to 2 threads: median 1.9 s, slowest 2.9 s; doubled because the pod is
#: guaranteed 1 CPU (`requests.cpu`) and may be throttled to it under node contention.
WORST_READING_SECONDS = 6.0

#: How many readings may be in flight: `floor(request_timeout / (2 * WORST_READING_SECONDS))` at a
#: 30 s budget. Overridable with `VARIABLE`, read in `tools.py`.
DEFAULT_MAX_CONCURRENT_READINGS = 2


class Admission(KitAdmission):
    """A count of readings allowed in flight at once, refused rather than queued past it.

    The counter and lock are `mcp_server_kit.limits.Admission`'s; this class supplies the wording.
    """

    unit = "reading"
    server = "ocsr"

    def acquire(self, what: str) -> int:
        """Take a slot, or refuse in terms the caller can act on.

        Args:
            what: The tool being asked for, named in the refusal.

        Returns:
            The slot taken, for `Admission.admit` to give back when the work ends.

        Raises:
            AtCapacityError: the ceiling is already reached.
        """
        charged = self.take().charged
        if charged is None:
            raise self.refuse(
                f"this server is already reading {self.limit} images, which is its configured "
                f"ceiling, so {what} was refused rather than queued: every reading shares the "
                "pod's cores, so a queued one would come back after the caller had stopped "
                f"waiting for it. Retry once one finishes. Raising {VARIABLE} will not help — it "
                "admits more readings onto the same cores; this server scales by replicas."
            )
        return charged
