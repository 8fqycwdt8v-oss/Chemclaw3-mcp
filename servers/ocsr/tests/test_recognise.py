"""A reading is checked by RDKit and graded; nothing the model says is repaired."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from chemclaw_mcp_ocsr.engine.recognise import CAVEAT, REVIEW_BELOW, read_structure
from rdkit import Chem

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


PIXELS = np.full((120, 200, 3), 255, dtype=np.uint8)


def test_a_confident_valid_reading_is_described_and_not_flagged(recogniser_class: Any) -> None:
    """Canonical SMILES, InChIKey, formula and weight come from RDKit, not from the model."""
    reading = read_structure(PIXELS, hand_drawn=False, recogniser=recogniser_class())
    assert reading.parsed is True
    expected = Chem.MolToInchiKey(Chem.MolFromSmiles(ASPIRIN))  # type: ignore[no-untyped-call]
    assert reading.inchikey == expected
    assert reading.formula == "C9H8O4"
    assert reading.molecular_weight == pytest.approx(180.159, abs=0.01)
    assert reading.heavy_atoms == 13
    assert reading.fragments == 1
    assert reading.needs_review is False and reading.review_reason is None
    assert reading.image_pixels == (200, 120)
    assert reading.source == "fake 0"
    assert reading.caveat == CAVEAT


def test_a_low_confidence_token_flags_the_reading_for_review(recogniser_class: Any) -> None:
    """One uncertain token is enough: the measured misreads were confident elsewhere."""
    recogniser = recogniser_class(confidences=(0.99, REVIEW_BELOW - 0.01, 0.99))
    reading = read_structure(PIXELS, hand_drawn=False, recogniser=recogniser)
    assert reading.parsed is True
    assert reading.needs_review is True
    assert reading.review_reason is not None and "compare the structure" in reading.review_reason
    assert reading.min_token_confidence == pytest.approx(REVIEW_BELOW - 0.01)


def test_at_the_threshold_a_reading_is_not_flagged(recogniser_class: Any) -> None:
    """The bound is `below`, so exactly the threshold passes."""
    recogniser = recogniser_class(confidences=(REVIEW_BELOW,))
    assert read_structure(PIXELS, hand_drawn=False, recogniser=recogniser).needs_review is False


@pytest.mark.parametrize("smiles", ["C1CC", "not a smiles", ""])
def test_an_unparseable_reading_is_reported_and_never_repaired(
    smiles: str, recogniser_class: Any
) -> None:
    """The raw string comes back with `parsed: false` and no derived fields."""
    reading = read_structure(PIXELS, hand_drawn=False, recogniser=recogniser_class(smiles=smiles))
    assert reading.smiles == smiles
    assert reading.parsed is False
    assert reading.canonical_smiles is None and reading.inchikey is None
    assert reading.needs_review is True
    assert reading.review_reason is not None and "not a valid molecule" in reading.review_reason


def test_no_confidences_counts_as_no_confidence(recogniser_class: Any) -> None:
    """An empty token list is not a perfect score."""
    reading = read_structure(PIXELS, hand_drawn=False, recogniser=recogniser_class(confidences=()))
    assert reading.min_token_confidence == 0.0
    assert reading.needs_review is True


def test_a_salt_is_read_as_two_fragments(recogniser_class: Any) -> None:
    """Reported, not split: whether the counter-ion belongs is the chemist's call."""
    recogniser = recogniser_class(smiles="CC(=O)[O-].[Na+]")
    assert read_structure(PIXELS, hand_drawn=False, recogniser=recogniser).fragments == 2


def test_the_hand_drawn_choice_reaches_the_model_and_the_answer(recogniser_class: Any) -> None:
    """The flag selects the model; the answer says which one read it."""
    recogniser = recogniser_class()
    reading = read_structure(PIXELS, hand_drawn=True, recogniser=recogniser)
    assert recogniser.calls[-1][1] is True
    assert reading.hand_drawn_model is True
