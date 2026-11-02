"""Fetch DECIMER's two models into the image, at build time, in a stage that is thrown away.

Runs only in a builder stage; its output is copied into a runtime image that arms the egress guard.
It imports the standard library alone, so the guard is not in this process: what makes the fetch
safe is the digest, not the network. `MCP_EGRESS_ALLOW` is required only as a tripwire against
running it anywhere but a build. Each archive is refused unless its SHA-256 equals the one pinned
here, then unpacked exactly as `decimer` would (`<PYSTOW_HOME>/DECIMER-V2/<name>_model/` plus
the `.model_url` marker it compares against), so the library finds the files and never reaches
for the network.

    MCP_EGRESS_ALLOW=zenodo.org PYSTOW_HOME=/opt/models python -I fetch_models.py
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

#: (directory `decimer` looks in, the URL it writes into `.model_url`, the archive's SHA-256).
#: The URLs are `decimer==2.8.1`'s own `model_urls`, character for character.
MODELS: tuple[tuple[str, str, str], ...] = (
    (
        "DECIMER_model",
        "https://zenodo.org/record/8300489/files/models.zip",
        "8ebc7db18fffac7e71a2cf8487708053620d124846bc9502eddac1283b431d2b",
    ),
    (
        "DECIMER_HandDrawn_model",
        "https://zenodo.org/records/10781330/files/DECIMER_HandDrawn_model.zip",
        "91c70fee79b7d64c09d433ff82e2216d16070e4d098b83da2c13d34c52439fde",
    ),
)

_CHUNK = 1 << 20


def _download(url: str, into: Path) -> str:
    """Stream `url` to `into` and return the file's SHA-256."""
    import urllib.request

    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=120) as response, into.open("wb") as out:  # noqa: S310 - a pinned https URL
        while chunk := response.read(_CHUNK):
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def _extract(archive: Path, into: Path) -> None:
    """Unpack `archive` under `into`, refusing any member that would land outside it."""
    root = into.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.namelist():
            target = (root / member).resolve()
            if not target.is_relative_to(root):
                raise RuntimeError(f"{archive.name} holds {member!r}, which escapes {root}")
        bundle.extractall(root)


def main() -> int:
    """Fetch, verify and unpack every model, or explain why not."""
    if not os.environ.get("MCP_EGRESS_ALLOW"):
        print(
            "refusing to run without MCP_EGRESS_ALLOW: this script is a build step, and running "
            "it inside a serving image is the thing the egress guard exists to prevent",
            file=sys.stderr,
        )
        return 2
    home = os.environ.get("PYSTOW_HOME")
    if not home:
        print("set PYSTOW_HOME to the directory the image reads its models from", file=sys.stderr)
        return 2
    target = Path(home) / "DECIMER-V2"
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        for name, url, pinned in MODELS:
            archive = Path(scratch) / f"{name}.zip"
            print(f"fetching {url}", flush=True)
            found = _download(url, archive)
            if found != pinned:
                print(
                    f"refusing {url}: its SHA-256 is {found}, not the pinned {pinned}",
                    file=sys.stderr,
                )
                return 1
            shutil.rmtree(target / name, ignore_errors=True)
            _extract(archive, target)
            if not (target / name / "saved_model.pb").is_file():
                print(f"{url} did not unpack to {target / name}/saved_model.pb", file=sys.stderr)
                return 1
            (target / name / ".model_url").write_text(url, encoding="utf-8")
            archive.unlink()
    # `pystow` writes this file into its home on every lookup unless it exists, and the image's
    # model tree is read-only at runtime: without it the first load fails with PermissionError.
    (Path(home) / "README.md").write_text(
        "DECIMER model weights, baked at image build time by "
        "servers/ocsr/scripts/fetch_models.py.\n",
        encoding="utf-8",
    )
    print(f"fetched {len(MODELS)} model(s) into {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
