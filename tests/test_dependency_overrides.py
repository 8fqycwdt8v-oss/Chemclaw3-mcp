"""An `override-dependencies` entry outranks a library's own declared cap, so it must be argued.

The override makes the resolver ignore what a dependency says about another package. That is a
claim of ours ("these work together"), and a claim needs a record and a measurement (the
`D-2026-11-13-*` records).
These checks are offline: whether the cap is still needed is a question for the library's release.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORDS = sorted((ROOT / "docs" / "decisions").glob("D-2026-11-13-*.md"))


def _overrides() -> list[str]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return [str(row) for row in config["tool"]["uv"]["override-dependencies"]]


def _name(requirement: str) -> str:
    match = re.match(r"[A-Za-z0-9_.-]+", requirement)
    assert match, requirement
    return match.group(0).lower().replace("_", "-")


def _locked() -> dict[str, set[str]]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    versions: dict[str, set[str]] = {}
    for entry in lock["package"]:
        versions.setdefault(str(entry["name"]), set()).add(str(entry["version"]))
    return versions


def test_every_override_is_argued_in_a_record() -> None:
    """An override nobody wrote down is a pin nobody can lift."""
    text = "\n".join(path.read_text(encoding="utf-8") for path in RECORDS).lower()
    unargued = [row for row in _overrides() if _name(row) not in text]
    assert not unargued, f"override-dependencies rows with no argument in a record: {unargued}"


def test_the_lock_holds_what_the_override_allows() -> None:
    """The override exists to hold these versions; a lock that fell back means it did nothing."""
    locked = _locked()
    assert any(v.startswith("2.21.") for v in locked["tensorflow"]), locked["tensorflow"]
    assert any(int(v.split(".")[1]) >= 15 for v in locked["h5py"]), locked["h5py"]
    assert all(not v.startswith("2.2.") for v in locked["torch"]), locked["torch"]
    assert any(v.startswith("3.") for v in locked["opennmt-py"]), locked["opennmt-py"]


def test_the_ocsr_image_does_not_let_pip_resolve_the_override() -> None:
    """The lock is the resolution: pip would refuse decimer's cap against the locked TensorFlow."""
    containerfile = (ROOT / "servers" / "ocsr" / "Containerfile").read_text(encoding="utf-8")
    assert "--no-deps --require-hashes -r /build/requirements.txt" in containerfile
    assert "--no-index --no-deps /wheels/*.whl" in containerfile
