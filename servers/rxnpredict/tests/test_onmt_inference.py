"""The OpenNMT-py 3 helper's own logic, against a stand-in engine.

The real engine needs OpenNMT-py and a checkpoint, neither of which the workspace suite installs
(the measurement against a trained model is in
`docs/decisions/D-2026-11-13-opennmt-py-3-runs-on-the-locked-torch.md`). What can be pinned offline
is what the helper adds: the beam never falls below OpenNMT's default, grows with `top_k`, and the
scores and hypotheses come back as plain lists for the one source sentence.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from chemclaw_mcp_rxnpredict.engine.predictors.onmt_inference import BEAM_SIZE, translate


class _Engine:
    """Stands in for `InferenceEnginePY`: returns `n_best` hypotheses per source sentence."""

    def __init__(self) -> None:
        self.translator = SimpleNamespace(beam_size=BEAM_SIZE, n_best=1)
        self.seen: list[tuple[int, int, list[str]]] = []

    def infer_list(self, src: list[str]) -> tuple[list[list[float]], list[list[str]]]:
        n_best = self.translator.n_best
        self.seen.append((self.translator.beam_size, n_best, list(src)))
        return (
            [[-float(rank) for rank in range(n_best)] for _ in src],
            [[f"C C {rank}" for rank in range(n_best)] for _ in src],
        )


@pytest.mark.parametrize(("top_k", "beam"), [(1, BEAM_SIZE), (BEAM_SIZE, BEAM_SIZE), (12, 12)])
def test_the_beam_covers_the_request_and_never_shrinks_below_the_default(
    top_k: int, beam: int
) -> None:
    engine = _Engine()

    scores, predictions = translate(engine, "C C O", top_k)

    assert engine.seen == [(beam, top_k, ["C C O"])]
    assert len(scores) == len(predictions) == top_k
    assert predictions[0] == "C C 0"
