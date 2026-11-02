"""The real model, where it is installed: a drawing read back into the molecule that was drawn.

Skipped unless the `model` extra is installed and `PYSTOW_HOME` holds the weights (the server's
image, or a checkout that ran `scripts/fetch_models.py`). The suite's stand-in proves the plumbing;
this proves the model behind it reads, and that the confidence the grading relies on is real.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from chemclaw_mcp_ocsr.engine import backend, readiness
from chemclaw_mcp_ocsr.engine.backend import MODEL_DIRECTORIES, DecimerRecogniser, ModelUnavailable
from chemclaw_mcp_ocsr.engine.image import decode_image
from chemclaw_mcp_ocsr.engine.recognise import read_structure
from rdkit import Chem

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("DECIMER") is None, reason="the `model` extra is not installed"
)


@pytest.fixture(scope="module")
def decimer() -> Iterator[DecimerRecogniser]:
    """One loaded model for the module; skipped where the weights are absent."""
    model = DecimerRecogniser()
    try:
        model.load()
    except ModelUnavailable as exc:
        pytest.skip(str(exc))
    yield model


@pytest.mark.parametrize(
    "smiles",
    [
        "CC(=O)Nc1ccc(O)cc1",
        "CC(C)Cc1ccc(cc1)[C@@H](C)C(=O)O",
        "CC(C)(C)OC(=O)N1CCC[C@H]1C(=O)O",
    ],
)
def test_a_clear_drawing_is_read_exactly(
    decimer: DecimerRecogniser, png_base64: Callable[..., str], smiles: str
) -> None:
    """Same InChIKey, stereo included, and confident enough not to be flagged."""
    reading = read_structure(
        decode_image(png_base64(smiles=smiles, size=(512, 512))),
        hand_drawn=False,
        recogniser=decimer,
    )
    expected = Chem.MolToInchiKey(Chem.MolFromSmiles(smiles))  # type: ignore[no-untyped-call]
    assert reading.inchikey == expected
    assert reading.needs_review is False
    assert reading.source.startswith("DECIMER 2.8")


def test_the_real_model_passes_the_readiness_probe(decimer: DecimerRecogniser) -> None:
    """The probe the pod runs, against the model the pod loads."""
    backend.use_recogniser(decimer)
    assert readiness.verified_model() == ()


def test_a_stale_marker_is_refused_before_decimer_can_delete_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the real library: a marker that is not its URL stops the load and leaves the files."""
    directory = tmp_path / "DECIMER-V2"
    (tmp_path / "README.md").write_text("baked\n", encoding="utf-8")
    for name in MODEL_DIRECTORIES:
        (directory / name).mkdir(parents=True)
        (directory / name / "saved_model.pb").write_bytes(b"\x08\x01")
        (directory / name / ".model_url").write_text("https://elsewhere.invalid/x.zip")
    monkeypatch.setenv("PYSTOW_HOME", str(tmp_path))
    with pytest.raises(ModelUnavailable, match="rebuild the image"):
        DecimerRecogniser().load()
    assert all((directory / name / "saved_model.pb").is_file() for name in MODEL_DIRECTORIES)
