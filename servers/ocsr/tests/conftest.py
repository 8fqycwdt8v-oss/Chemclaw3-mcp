"""A stand-in recogniser, so the suite runs without TensorFlow or the 340 MB of weights.

It answers with a fixed reading per call and records what it was given. The real model is
exercised by `test_decimer_model.py`, which runs only where the `model` extra and the weights are
installed.
"""

from __future__ import annotations

import base64
import io
import threading
from collections.abc import Callable, Iterator

import numpy as np
import pytest
from chemclaw_mcp_ocsr.engine import backend, readiness
from chemclaw_mcp_ocsr.engine.backend import Prediction
from numpy.typing import NDArray
from PIL import Image
from rdkit import Chem
from rdkit.Chem import Draw

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


class FakeRecogniser:
    """Answers `smiles` with `confidences`, optionally blocking until released."""

    name = "fake"
    version = "0"

    def __init__(
        self, smiles: str = ASPIRIN, confidences: tuple[float, ...] = (0.99, 0.98, 0.97)
    ) -> None:
        """A fixed answer, and the calls it saw."""
        self.smiles = smiles
        self.confidences = confidences
        self.calls: list[tuple[tuple[int, ...], bool, int]] = []
        self.block = False
        self.started = threading.Event()
        self.finish = threading.Event()

    def predict(self, image: NDArray[np.uint8], *, hand_drawn: bool) -> Prediction:
        """Record the image shape, the model choice and the thread, then answer."""
        self.calls.append((tuple(image.shape), hand_drawn, threading.get_ident()))
        self.started.set()
        if self.block:
            self.finish.wait(30)
        return Prediction(smiles=self.smiles, token_confidences=self.confidences)


@pytest.fixture(autouse=True)
def fake() -> Iterator[FakeRecogniser]:
    """Every test runs against a fresh stand-in unless it installs another."""
    stand_in = FakeRecogniser()
    backend.use_recogniser(stand_in)
    readiness.forget()
    yield stand_in
    backend.use_recogniser(None)
    readiness.forget()


def _png_base64(smiles: str = ASPIRIN, size: tuple[int, int] = (300, 300), fmt: str = "PNG") -> str:
    """`smiles` drawn by RDKit, encoded as the tool expects."""
    picture = Draw.MolToImage(Chem.MolFromSmiles(smiles), size=size)  # type: ignore[no-untyped-call]
    buffer = io.BytesIO()
    picture.convert("RGB").save(buffer, format=fmt)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _blank_base64(width: int, height: int, fmt: str = "PNG", mode: str = "RGB") -> str:
    """A plain image of the given size and format."""
    buffer = io.BytesIO()
    Image.new(mode, (width, height), "white").save(buffer, format=fmt)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.fixture
def png_base64() -> Callable[..., str]:
    """`png_base64(smiles=..., size=..., fmt=...)`: a molecule drawn by RDKit, base64-encoded."""
    return _png_base64


@pytest.fixture
def blank_base64() -> Callable[..., str]:
    """`blank_base64(width, height, fmt=..., mode=...)`: a plain image, base64-encoded."""
    return _blank_base64


@pytest.fixture(scope="session")
def recogniser_class() -> type[FakeRecogniser]:
    """The stand-in's class, for a test that needs one with a different answer."""
    return FakeRecogniser
