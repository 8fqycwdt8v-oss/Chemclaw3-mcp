"""A predictor whose files are not here is unavailable, with the path, from the start.

Measured on a live bring-up: `list_available_models` said all three condition predictors were
ready, and every `predict_reaction_conditions` call then failed with `FileNotFoundError` from each
of them, because a predictor registered first and looked for its checkpoint on its first call.
"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import pytest
from chemclaw_mcp_rxnpredict.engine import predictors, readiness
from chemclaw_mcp_rxnpredict.engine.predictors.base import BaseConditionsPredictor
from chemclaw_mcp_rxnpredict.engine.schemas import ConditionsPrediction


class _NeedsFiles(BaseConditionsPredictor):
    name = "needs_files"
    description = "a stand-in that needs a checkpoint"
    asset: ClassVar[tuple[str, tuple[str, ...]] | None] = (
        "NEEDS_FILES_MODEL_PATH",
        ("needs_files",),
    )

    def load(self) -> None: ...

    def predict_sync(self, reactants: str, product: str, top_k: int) -> list[ConditionsPrediction]:
        return []


@pytest.fixture(autouse=True)
def _empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(predictors, "_CONDITIONS", {})
    monkeypatch.setattr(predictors, "_UNAVAILABLE", {})
    monkeypatch.delenv("NEEDS_FILES_MODEL_PATH", raising=False)


def test_a_predictor_without_its_files_is_listed_unavailable_with_the_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NEEDS_FILES_MODEL_PATH", str(tmp_path / "absent"))

    predictors.register_conditions(_NeedsFiles())

    assert predictors.list_conditions() == []
    entry = predictors.unavailable()["needs_files"]
    assert entry.kind == "conditions"
    assert str(tmp_path / "absent") in entry.reason
    assert "NEEDS_FILES_MODEL_PATH" in entry.reason


def test_a_predictor_with_its_files_registers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "ckpt").mkdir()
    monkeypatch.setenv("NEEDS_FILES_MODEL_PATH", str(tmp_path / "ckpt"))

    predictors.register_conditions(_NeedsFiles())

    assert [p.name for p in predictors.list_conditions()] == ["needs_files"]
    assert "needs_files" not in predictors.unavailable()


def test_missing_files_are_a_deployment_decision_so_the_pod_stays_ready(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A restart cannot supply a checkpoint, so this must not take the pod out of rotation."""
    monkeypatch.setenv("NEEDS_FILES_MODEL_PATH", str(tmp_path / "absent"))
    monkeypatch.setattr(predictors, "_FORWARD", {})

    predictors.register_conditions(_NeedsFiles())

    readiness.verify_predictors()  # raises RuntimeError if the pod would be refused


def test_every_shipped_predictor_that_needs_files_declares_where() -> None:
    """The ones that failed live: each must name its variable and a default under the model dir."""
    from chemclaw_mcp_rxnpredict.engine.predictors.conditions import (
        parrot,
        reagents_mt,
        rxn_insight,
        two_stage_dnn,
    )
    from chemclaw_mcp_rxnpredict.engine.predictors.forward import (
        chemformer,
        graphrxn,
        megan,
        molecular_transformer,
        t5chem,
    )

    for cls in (
        parrot.ParrotConditions,
        reagents_mt.ReagentsMTConditions,
        rxn_insight.RxnInsightConditions,
        two_stage_dnn.TwoStageDNNConditions,
        chemformer.ChemformerForward,
        graphrxn.GraphRxnForward,
        megan.MeganForward,
        molecular_transformer.MolecularTransformerForward,
        t5chem.T5ChemForward,
    ):
        assert cls.asset is not None, cls.name
        variable, parts = cls.asset
        assert variable.isupper() and parts, cls.name
