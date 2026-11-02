"""Readiness runs the model on a probe drawing; a model that loads but misreads is not ready."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from chemclaw_mcp_ocsr.engine import backend, readiness
from chemclaw_mcp_ocsr.engine.backend import ModelUnavailable


def test_a_correct_probe_reading_is_ready_and_remembered(fake: Any) -> None:
    """Both models read the probe once; the second probe does not run them again."""
    assert readiness.verified_model() == ()
    assert readiness.verified_model() == ()
    assert [call[1] for call in fake.calls] == [False, True]


async def test_warm_up_loads_at_start_and_leaves_a_failure_to_the_probe(
    fake: Any, recogniser_class: Any
) -> None:
    """`on_start` runs the check in a thread; a failure is logged, never raised at start-up."""
    await readiness.warm_up()
    assert len(fake.calls) == 2
    readiness.forget()
    backend.use_recogniser(recogniser_class(smiles="c1ccccc1"))
    await readiness.warm_up()
    with pytest.raises(RuntimeError, match="aspirin"):
        readiness.verified_model()


def test_the_probe_is_a_real_drawing(fake: Any) -> None:
    """The model sees RDKit's 400 x 400 aspirin, not an empty array."""
    readiness.verified_model()
    assert fake.calls[0][0] == (400, 400, 3)
    assert int(np.min(readiness.probe_image())) < 128, "the probe drawing has no ink"


def test_a_model_that_misreads_the_probe_is_not_ready(recogniser_class: Any) -> None:
    """Loading is not the property; reading correctly is."""
    backend.use_recogniser(recogniser_class(smiles="c1ccccc1"))
    with pytest.raises(RuntimeError, match="model read the probe drawing of aspirin as 'c1ccccc1'"):
        readiness.verified_model()


def test_a_failure_is_not_remembered(recogniser_class: Any) -> None:
    """A pod whose files appear later becomes ready without a restart."""

    class Missing:
        name = "missing"
        version = "0"

        def predict(self, image: Any, *, hand_drawn: bool) -> Any:
            raise ModelUnavailable("the DECIMER model file is absent")

    backend.use_recogniser(Missing())
    with pytest.raises(ModelUnavailable):
        readiness.verified_model()
    backend.use_recogniser(recogniser_class())
    assert readiness.verified_model() == ()
