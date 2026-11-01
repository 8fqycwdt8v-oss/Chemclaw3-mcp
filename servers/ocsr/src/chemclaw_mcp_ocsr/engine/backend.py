"""The one recognition model this server runs, behind a seam the tests can replace.

DECIMER (MIT; EfficientNet-V2 encoder and transformer decoder, TensorFlow SavedModels) downloads its
weights from Zenodo, deleting the directory first, unless `$PYSTOW_HOME/DECIMER-V2/<name>_model/`
holds `saved_model.pb` and a `.model_url` equal to the URL it expects. The image bakes them there at
build time. This module checks the files before importing TensorFlow and the markers against the
library's own URLs before loading, so a missing or stale model is a named `ModelUnavailable`, never
a deletion and a download attempt. TensorFlow's thread pools are process-wide and sized from the
node's cores, so they are pinned to `TENSORFLOW_THREADS` before the import.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Protocol

import numpy as np
from numpy.typing import NDArray

__all__ = [
    "MODEL_DIRECTORIES",
    "TENSORFLOW_THREADS",
    "DecimerRecogniser",
    "ModelUnavailable",
    "Prediction",
    "Recogniser",
    "check_markers",
    "get_recogniser",
    "model_directory",
    "use_recogniser",
]

#: The directories `decimer` 2.8.1 loads from: the key of its `model_urls` plus `_model`.
MODEL_DIRECTORIES: Final = ("DECIMER_model", "DECIMER_HandDrawn_model")

#: TensorFlow's intra-op pool, shared by every reading in the process: the pod's `limits.cpu`
#: (`tests/test_threads.py` holds the two equal). Measured 2026-11-01, Apple M-series, 512 px
#: drug drawings: median 1.9 s and slowest 2.9 s per reading at 2 threads, 2.9 s / 4.4 s at 1.
TENSORFLOW_THREADS: Final = 2


class ModelUnavailable(RuntimeError):
    """The model files are absent or stale, or the library is not installed; names which."""


@dataclass(frozen=True)
class Prediction:
    """What the model read: its SMILES and one confidence (0-1) per decoded token."""

    smiles: str
    token_confidences: tuple[float, ...]


class Recogniser(Protocol):
    """Reads one depiction. `hand_drawn` selects the model trained on hand-drawn structures."""

    name: str
    version: str

    def predict(self, image: NDArray[np.uint8], *, hand_drawn: bool) -> Prediction:
        """Return the model's reading of `image` (RGB, height x width x 3)."""
        ...


def model_directory() -> Path:
    """Where the weights live: `$PYSTOW_HOME/DECIMER-V2`, pystow's default when unset."""
    home = os.environ.get("PYSTOW_HOME") or os.path.join(os.path.expanduser("~"), ".data")
    return Path(home) / "DECIMER-V2"


def _check_files(directory: Path) -> None:
    """Refuse unless every model directory holds a SavedModel; runs before TensorFlow loads.

    Also `README.md` in the pystow home: `pystow` writes it on every lookup unless it exists, which
    on the image's read-only model tree is a `PermissionError` in the middle of a load.
    """
    readme = directory.parent / "README.md"
    if not readme.is_file():
        raise ModelUnavailable(
            f"{readme} is absent; pystow would try to write it into the read-only model tree. "
            "servers/ocsr/scripts/fetch_models.py writes it at build time; rebuild the image"
        )
    for name in MODEL_DIRECTORIES:
        saved = directory / name / "saved_model.pb"
        if not saved.is_file():
            raise ModelUnavailable(
                f"the DECIMER model file {saved} is absent; the image bakes it at build time "
                "(servers/ocsr/scripts/fetch_models.py), and it is never downloaded at request time"
            )


def check_markers(directory: Path, expected: Mapping[str, str]) -> None:
    """Refuse unless each `.model_url` equals the library's URL exactly, as `decimer` compares it.

    Args:
        directory: The `DECIMER-V2` directory.
        expected: `decimer`'s `model_urls` (`DECIMER` -> URL, `DECIMER_HandDrawn` -> URL).

    Raises:
        ModelUnavailable: A marker is absent or differs, which `decimer` would answer by deleting
            the directory and downloading.
    """
    for key, url in expected.items():
        marker = directory / f"{key}_model" / ".model_url"
        found = marker.read_text(encoding="utf-8").strip() if marker.is_file() else ""
        if found != url:
            raise ModelUnavailable(
                f"the DECIMER model in {marker.parent} is from {found or 'an unknown release'}, "
                f"not {url}, which the installed decimer expects; rebuild the image"
            )


class DecimerRecogniser:
    """DECIMER 2.8.1's printed and hand-drawn models, loaded once and shared by every call."""

    name = "DECIMER"

    def __init__(self) -> None:
        """Nothing is loaded here; `predict` or `load` does it under a lock."""
        self._lock = threading.Lock()
        self._module: Any = None
        self.version = "unloaded"

    def load(self) -> None:
        """Verify the files, import DECIMER and TensorFlow, verify the markers, load both models.

        Raises:
            ModelUnavailable: A file is absent or stale, or `decimer` is not installed.
        """
        with self._lock:
            if self._module is not None:
                return
            directory = model_directory()
            _check_files(directory)
            os.environ.setdefault("PYSTOW_HOME", str(directory.parent))
            os.environ.setdefault("TF_NUM_INTRAOP_THREADS", str(TENSORFLOW_THREADS))
            os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")
            try:
                import DECIMER  # TensorFlow is imported only when a model is needed
                from DECIMER import decimer as module
            except ModuleNotFoundError as exc:
                raise ModelUnavailable(
                    "the `decimer` library is not installed in this environment; the server's "
                    "image installs it with the `model` extra"
                ) from exc
            check_markers(directory, module.model_urls)
            DECIMER.load_models(printed=True, hand_drawn=True)
            self._module = module
            self.version = str(getattr(DECIMER, "__version__", "unknown"))

    def predict(self, image: NDArray[np.uint8], *, hand_drawn: bool) -> Prediction:
        """Run one forward pass. Thread-safe: TensorFlow's SavedModel call is.

        Raises:
            ModelUnavailable: As `load`.
        """
        self.load()
        smiles, confidences = self._module.predict_SMILES(
            image, confidence=True, hand_drawn=hand_drawn
        )
        return Prediction(smiles=str(smiles), token_confidences=_confidences(confidences))


def _confidences(pairs: Sequence[tuple[str, Any]]) -> tuple[float, ...]:
    """DECIMER's (token, confidence) pairs as plain floats, the end-of-sequence token dropped."""
    return tuple(float(value) for token, value in pairs if token not in ("<end>", ""))


_current: Recogniser | None = None
_current_lock = threading.Lock()


def get_recogniser() -> Recogniser:
    """The process's recogniser, DECIMER unless a test installed another."""
    global _current
    with _current_lock:
        if _current is None:
            _current = DecimerRecogniser()
        return _current


def use_recogniser(recogniser: Recogniser | None) -> None:
    """Replace the process's recogniser (tests); `None` restores DECIMER on next use."""
    global _current
    with _current_lock:
        _current = recogniser
