"""What this server has to have loaded before it can answer — and the check that proves it.

Without this a pod whose model files were never baked would pass its probe and fail every call.
The check loads both models and reads a probe depiction drawn here by RDKit (aspirin) with each of
them, then holds every reading's InChIKey to the drawn molecule's: the path is run, not named, and
each model has paid TensorFlow's first-call cost before a caller does. Loading takes about a minute
and a half, so `warm_up` starts it when the server starts rather than at the first probe; probes
that arrive meanwhile wait on the same lock and time out on the client side. A success is
remembered; a failure is not, so a pod whose files appear later becomes ready without a restart.
"""

from __future__ import annotations

import asyncio
import io
import logging
import threading

import numpy as np
from mcp_server_kit import Dataset
from mcp_server_kit.limits import echo
from numpy.typing import NDArray
from PIL import Image
from rdkit import Chem
from rdkit.Chem import Draw

from chemclaw_mcp_ocsr.engine.backend import get_recogniser
from chemclaw_mcp_ocsr.engine.recognise import read_structure

__all__ = ["PROBE_SMILES", "forget", "probe_image", "verified_model", "warm_up"]

logger = logging.getLogger(__name__)

PROBE_SMILES = "CC(=O)Oc1ccccc1C(=O)O"

_verified = False
_lock = threading.Lock()


def probe_image() -> NDArray[np.uint8]:
    """Aspirin drawn by RDKit at 400 x 400 pixels, as RGB."""
    molecule = Chem.MolFromSmiles(PROBE_SMILES)
    buffer = io.BytesIO()
    drawn = Draw.MolToImage(molecule, size=(400, 400))  # type: ignore[no-untyped-call]
    drawn.save(buffer, format="PNG")
    buffer.seek(0)
    return np.asarray(Image.open(buffer).convert("RGB"), dtype=np.uint8)


def verified_model() -> tuple[Dataset, ...]:
    """Load the model and read the probe correctly, or raise naming what failed.

    Raises:
        ModelUnavailable: The model files are absent or stale, or the library is not installed.
        RuntimeError: The model ran and read the probe as something other than aspirin.
    """
    global _verified
    with _lock:
        if _verified:
            return ()
        expected = Chem.MolToInchiKey(Chem.MolFromSmiles(PROBE_SMILES))  # type: ignore[no-untyped-call]
        image = probe_image()
        for hand_drawn in (False, True):
            reading = read_structure(image, hand_drawn=hand_drawn, recogniser=get_recogniser())
            if reading.inchikey != expected:
                model = "hand-drawn" if hand_drawn else "printed"
                raise RuntimeError(
                    f"the {model} recognition model read the probe drawing of aspirin as "
                    f"{echo(reading.smiles)!r}; the model files load but do not read correctly, "
                    "so this pod would answer wrongly"
                )
        _verified = True
        return ()


def forget() -> None:
    """Drop the remembered success (tests)."""
    global _verified
    with _lock:
        _verified = False


async def warm_up() -> None:
    """Load and verify the models in a worker thread as the server starts (`on_start`).

    A failure is logged and left to `/healthz`, which runs the same check again and answers 503
    with the cause; nothing is answered here.
    """
    try:
        await asyncio.to_thread(verified_model)
    except (RuntimeError, OSError) as exc:
        logger.warning("ocsr warm-up did not finish; /healthz will report it: %s", exc)
