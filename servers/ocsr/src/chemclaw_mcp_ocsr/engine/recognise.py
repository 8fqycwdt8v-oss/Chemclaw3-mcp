"""One depiction read into a structure, checked by RDKit and graded for review.

The model always answers with *some* SMILES, and a wrong one looks as plausible as a right one. So
the answer is never only the string: RDKit must parse it (an unparseable reading is reported, never
repaired), and the lowest per-token confidence decides `needs_review`. The threshold is measured,
not chosen: see `REVIEW_BELOW` and the README's evaluation. A reading is a machine transcription of
a picture, not an identification of a compound; the docstring of the tool says so to the model.
"""

from __future__ import annotations

from typing import Final

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, Field
from rdkit import Chem, RDLogger
from rdkit.Chem import Descriptors, rdMolDescriptors

from chemclaw_mcp_ocsr.engine.backend import Recogniser

__all__ = ["CAVEAT", "REVIEW_BELOW", "Reading", "read_structure"]

RDLogger.DisableLog("rdApp.*")  # type: ignore[attr-defined]

#: A reading whose least certain token is below this is flagged `needs_review`. Measured
#: (2026-11-01, `scripts/evaluate.py`, 90 RDKit depictions of 30 drugs and intermediates in three
#: styles): the 4 wrong readings had a lowest token of 0.52-0.63; at 0.7 all 4 are flagged and 6 of
#: the 86 right ones are too. At 0.5 none of the wrong ones would be.
#: Not re-tuned since: on 34 real patent and hand-drawn crops (README, "Measured on real document
#: crops") 0.7 flags 8 of 9 wrong readings and 9 of 25 right ones; 34 crops are too few to
#: move it.
REVIEW_BELOW: Final = 0.7

CAVEAT: Final = (
    "A machine reading of a picture by an image-recognition model, not an identification: it can "
    "drop or invent atoms, misplace a substituent or miss stereochemistry while looking plausible. "
    "R-groups, variable attachment (Markush) drawings, reaction arrows and several structures in "
    "one image are outside what it reads. Check the structure against the image before relying on "
    "it."
)


class Reading(BaseModel):
    """What the model read from one image, and how far to trust it."""

    smiles: str = Field(description="The SMILES exactly as the model produced it.")
    parsed: bool = Field(description="Whether RDKit could read `smiles` as a valid molecule.")
    canonical_smiles: str | None = Field(
        default=None, description="RDKit's canonical SMILES of the reading, with stereo."
    )
    inchikey: str | None = Field(default=None, description="Standard InChIKey of the reading.")
    formula: str | None = Field(default=None, description="Molecular formula of the reading.")
    molecular_weight: float | None = Field(
        default=None, description="Average molecular weight of the reading, g/mol."
    )
    heavy_atoms: int | None = Field(default=None, description="Non-hydrogen atoms in the reading.")
    fragments: int | None = Field(
        default=None,
        description="Disconnected parts in the reading; more than one may be a salt or a misread.",
    )
    min_token_confidence: float = Field(
        description="The model's confidence (0-1) in its least certain SMILES token."
    )
    mean_token_confidence: float = Field(
        description="The model's mean confidence (0-1) over all SMILES tokens."
    )
    needs_review: bool = Field(
        description=(
            "True when the reading did not parse or a token's confidence is below "
            f"{REVIEW_BELOW}. A False is not proof of correctness."
        )
    )
    review_reason: str | None = Field(default=None, description="Why `needs_review` is true.")
    hand_drawn_model: bool = Field(description="Whether the hand-drawn model was used.")
    image_pixels: tuple[int, int] = Field(description="The image's width and height, pixels.")
    source: str = Field(description="The model and its version that produced the reading.")
    caveat: str = Field(default=CAVEAT, description="What a reading is and is not.")


def read_structure(
    image: NDArray[np.uint8], *, hand_drawn: bool, recogniser: Recogniser
) -> Reading:
    """Read `image` with `recogniser`, then check and grade the result.

    Args:
        image: RGB pixels, height x width x 3, from `engine.image.decode_image`.
        hand_drawn: Use the model trained on hand-drawn structures.
        recogniser: The model; `engine.backend.get_recogniser()` in the server.
    """
    prediction = recogniser.predict(image, hand_drawn=hand_drawn)
    confidences = prediction.token_confidences or (0.0,)
    lowest = min(confidences)
    mean = sum(confidences) / len(confidences)
    height, width = int(image.shape[0]), int(image.shape[1])
    common = {
        "smiles": prediction.smiles,
        "min_token_confidence": round(lowest, 4),
        "mean_token_confidence": round(mean, 4),
        "hand_drawn_model": hand_drawn,
        "image_pixels": (width, height),
        "source": f"{recogniser.name} {recogniser.version}",
    }
    molecule = Chem.MolFromSmiles(prediction.smiles) if prediction.smiles else None
    if molecule is None or molecule.GetNumAtoms() == 0:
        return Reading(
            **common,  # type: ignore[arg-type]
            parsed=False,
            needs_review=True,
            review_reason=(
                "the model's SMILES is not a valid molecule, so nothing was read; try a tighter "
                "crop, a higher-resolution image, or hand_drawn for a sketch"
            ),
        )
    reason = None
    if lowest < REVIEW_BELOW:
        reason = (
            f"the model's least certain token has confidence {lowest:.2f}, below {REVIEW_BELOW}; "
            "compare the structure with the image"
        )
    return Reading(
        **common,  # type: ignore[arg-type]
        parsed=True,
        canonical_smiles=Chem.MolToSmiles(molecule),
        inchikey=Chem.MolToInchiKey(molecule) or None,  # type: ignore[no-untyped-call]
        formula=rdMolDescriptors.CalcMolFormula(molecule),
        molecular_weight=round(Descriptors.MolWt(molecule), 3),  # type: ignore[attr-defined]
        heavy_atoms=molecule.GetNumHeavyAtoms(),
        fragments=len(Chem.GetMolFrags(molecule)),
        needs_review=reason is not None,
        review_reason=reason,
    )
