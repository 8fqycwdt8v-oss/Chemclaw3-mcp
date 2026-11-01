"""The model files and their markers are checked before anything loads, so a stale one is never a
download (and never the deletion `decimer` does before one)."""

from __future__ import annotations

from pathlib import Path

import pytest
from chemclaw_mcp_ocsr.engine import backend
from chemclaw_mcp_ocsr.engine.backend import (
    MODEL_DIRECTORIES,
    DecimerRecogniser,
    ModelUnavailable,
    check_markers,
    model_directory,
)
from mcp_server_kit import degradation

#: The shape of `decimer`'s `model_urls`, with a host that is not a real one.
URLS = {
    "DECIMER": "https://models.invalid/record/1/files/models.zip",
    "DECIMER_HandDrawn": "https://models.invalid/record/2/files/hand.zip",
}


def _bake(root: Path, markers: dict[str, str] | None = None) -> Path:
    """Model directories as the image bakes them: a SavedModel file and the source marker."""
    directory = root / "DECIMER-V2"
    directory.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text("baked\n", encoding="utf-8")
    for key, url in (markers or URLS).items():
        (directory / f"{key}_model").mkdir(parents=True)
        (directory / f"{key}_model" / "saved_model.pb").write_bytes(b"\x08\x01")
        (directory / f"{key}_model" / ".model_url").write_text(url, encoding="utf-8")
    return directory


def test_the_directories_are_the_ones_decimer_derives_from_its_urls() -> None:
    """`decimer` loads from `<key>_model`; the file check must look in the same places."""
    assert {f"{key}_model" for key in URLS} == set(MODEL_DIRECTORIES)


def test_the_model_directory_follows_pystow_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The image sets `PYSTOW_HOME`; DECIMER reads the same variable."""
    monkeypatch.setenv("PYSTOW_HOME", str(tmp_path))
    assert model_directory() == tmp_path / "DECIMER-V2"


def test_absent_files_are_refused_before_any_import(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without the check DECIMER would try Zenodo, and the egress guard would refuse mid-call."""
    monkeypatch.setenv("PYSTOW_HOME", str(tmp_path))
    with pytest.raises(ModelUnavailable, match="is absent"):
        DecimerRecogniser().load()


def test_a_missing_pystow_readme_is_named_before_pystow_tries_to_write_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The image's model tree is read-only; CI's image job failed on exactly this write."""
    _bake(tmp_path)
    (tmp_path / "README.md").unlink()
    monkeypatch.setenv("PYSTOW_HOME", str(tmp_path))
    with pytest.raises(ModelUnavailable, match=r"README\.md is absent"):
        DecimerRecogniser().load()


def test_matching_markers_pass(tmp_path: Path) -> None:
    """Equal to the library's URL, character for character."""
    check_markers(_bake(tmp_path), URLS)


@pytest.mark.parametrize(
    "marker",
    [
        "http://models.invalid/record/1/files/models.zip",
        "https://mirror.invalid/record/1/files/models.zip",
        "https://models.invalid/record/1/files/models.zip ",
        "",
    ],
)
def test_a_marker_that_is_not_exactly_the_library_s_url_is_a_stale_image(
    tmp_path: Path, marker: str
) -> None:
    """`decimer` compares with `!=` and deletes the directory on a mismatch; so must this, first.

    A trailing space is stripped on both sides, as `decimer` strips it, so it still matches.
    """
    directory = _bake(tmp_path, {**URLS, "DECIMER": marker})
    if marker.strip() == URLS["DECIMER"]:
        check_markers(directory, URLS)
        return
    with pytest.raises(ModelUnavailable, match="rebuild the image"):
        check_markers(directory, URLS)


def test_a_missing_marker_is_a_stale_image(tmp_path: Path) -> None:
    """No marker reads as an unknown release, which `decimer` would also re-download."""
    directory = _bake(tmp_path)
    (directory / "DECIMER_model" / ".model_url").unlink()
    with pytest.raises(ModelUnavailable, match="an unknown release"):
        check_markers(directory, URLS)


def test_present_files_without_the_library_say_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The workspace installs the server without its `model` extra; that is named, not crashed."""
    _bake(tmp_path)
    monkeypatch.setenv("PYSTOW_HOME", str(tmp_path))
    try:
        import DECIMER  # noqa: F401
    except ModuleNotFoundError:
        with pytest.raises(ModelUnavailable, match="not installed"):
            DecimerRecogniser().load()
    else:
        pytest.skip(
            "decimer is installed here; its URLs differ from the fakes, which is tested above"
        )


def test_an_unavailable_model_makes_the_pod_unready_not_degraded() -> None:
    """A restart cannot bake a file, so the probe answers 503 rather than 200 `degraded`."""
    assert degradation.classify(ModelUnavailable("x")) in degradation.PERMANENT_CAUSES


def test_the_seam_restores_decimer() -> None:
    """`use_recogniser(None)` hands the next caller the real model, not the last stand-in."""
    backend.use_recogniser(None)
    assert isinstance(backend.get_recogniser(), DecimerRecogniser)
