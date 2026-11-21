"""Draw the real-document crops that `evaluate_crops.py` reads, and write their manifest.

The draw is seeded and its filter is part of the result, so both live here. Per stratum, in this
order and from one random generator (`SEED`): shuffle the source's rows, walk the shuffled list,
keep a row when its label and its image pass the filter, stop at the stratum's quota.

Label filter: one connected fragment, no `*` (R-group or attachment), parses in RDKit, 6 to 100
heavy atoms. Image filter: the source file is at most 450,000 bytes (so its base64 stays under the
tool's 800,000-character cap), decodes with Pillow, and has a short side of at least 32 and a long
side of at most 4096 pixels. Every kept image is re-encoded as an RGB PNG, nothing else is changed.

The manifest records the draw index (position in the shuffled list), the stratum's candidate and
rejected counts, and the SHA-256 of the source bytes and of the evaluated PNG. Needs `pyarrow`,
Pillow and RDKit, and the sources unpacked as

    <sources>/hf/USPTO10K_clean.parquet   docling-project/USPTO-30K, `clean` split
    <sources>/hf/USPTO.parquet            Keylab/OCSR-Benchmarks, USPTO config
    <sources>/hf/CLEF.parquet             Keylab/OCSR-Benchmarks, CLEF config
    <sources>/hdm/SMILES.tsv              DECIMER HDM, Zenodo 7617107
    <sources>/hdm/img/DECIMER_HDM_Dataset_Images/*.png

    uv run python servers/ocsr/scripts/select_real_crops.py \\
        --sources DIR --images OUT --manifest M.csv

The audit columns (`audit_class`, `audit_note`) of the committed manifest are added by hand after
the readings; this script leaves them empty.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import random
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq  # type: ignore[import-untyped]
from PIL import Image
from rdkit import Chem

SEED = 20261121
MAX_SOURCE_BYTES = 450_000
MIN_HEAVY, MAX_HEAVY = 6, 100
MIN_SHORT_SIDE, MAX_LONG_SIDE = 32, 4096
RETRIEVED = "2026-11-21"
USPTO_NOTE = (
    "US patent text and drawings are typically not subject to copyright restrictions, with limited "
    "exceptions (USPTO; 37 CFR 1.71(d)-(e) lets a patent carry a copyright notice)"
)
MANIFEST_FIELDS = (
    "id",
    "stratum",
    "file",
    "source_id",
    "draw_index",
    "stratum_candidates",
    "stratum_rejected_before_last_kept",
    "source_sha256",
    "image_sha256",
    "width",
    "height",
    "heavy_atoms",
    "hand_drawn",
    "doc_type",
    "source",
    "url",
    "dataset_revision",
    "retrieved",
    "licence",
    "licence_note",
    "attribution",
    "verification",
    "label_smiles",
    "audit_class",
    "audit_note",
)


@dataclass(frozen=True)
class Item:
    """One candidate row of a source: label, image bytes, and the source's own id."""

    smiles: str | None
    image: bytes
    source_id: str


@dataclass
class Stratum:
    """What a stratum is, how many to draw, and what to say about where it came from."""

    name: str
    quota: int
    hand_drawn: bool
    meta: dict[str, str]
    items: list[Item] = field(default_factory=list)


def canonical_label(smiles: str | None) -> str | None:
    """The canonical SMILES of a label that passes the filter, else None."""
    if not smiles or "*" in smiles or "." in smiles:
        return None
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None or not MIN_HEAVY <= molecule.GetNumHeavyAtoms() <= MAX_HEAVY:
        return None
    return str(Chem.MolToSmiles(molecule))


def open_image(data: bytes) -> Image.Image | None:
    """The decoded image if its file and size pass the filter, else None."""
    if len(data) > MAX_SOURCE_BYTES:
        return None
    try:
        picture = Image.open(io.BytesIO(data))
        picture.load()
    except OSError:
        return None
    if min(picture.size) < MIN_SHORT_SIDE or max(picture.size) > MAX_LONG_SIDE:
        return None
    return picture


def parquet_items(path: Path, label: str, image_id: str, *, from_molfile: bool) -> list[Item]:
    """Rows of a Hugging Face parquet file; `label` is a SMILES column or a MolFile column."""
    rows: list[dict[str, Any]] = pq.read_table(path).to_pylist()
    items: list[Item] = []
    for row in rows:
        smiles: str | None = row[label]
        if from_molfile:
            molecule = Chem.MolFromMolBlock(row[label])
            smiles = Chem.MolToSmiles(molecule) if molecule else None
        items.append(Item(smiles, row["image"]["bytes"], str(row[image_id])))
    return items


def hdm_items(root: Path) -> list[Item]:
    """The hand-drawn images that have a label in the dataset's TSV."""
    labels = dict(
        line.split("\t")
        for line in (root / "hdm/SMILES.tsv").read_text().splitlines()[1:]
        if "\t" in line
    )
    images = root / "hdm/img/DECIMER_HDM_Dataset_Images"
    return [
        Item(labels[path.stem], path.read_bytes(), path.stem)
        for path in sorted(images.glob("*.png"))
        if path.stem in labels
    ]


def strata(root: Path) -> list[Stratum]:
    """The four strata, in the order they are drawn."""
    hf = root / "hf"
    keylab = "https://huggingface.co/datasets/Keylab/OCSR-Benchmarks"
    common = {"dataset_revision": "unknown (not recorded)", "retrieved": RETRIEVED}
    return [
        Stratum(
            "usptoclean",
            12,
            False,
            {
                **common,
                "doc_type": "US patent application drawing",
                "source": (
                    "USPTO-30K clean split (Morin et al. 2023, MolGrapher; "
                    "images and MolFiles from USPTO)"
                ),
                "url": "https://huggingface.co/datasets/docling-project/USPTO-30K",
                "licence": (
                    "CDLA-Permissive-1.0 (https://cdla.dev/permissive-1-0/) for the dataset"
                ),
                "licence_note": USPTO_NOTE,
                "attribution": (
                    "Morin et al., MolGrapher, ICCV 2023; dataset docling-project/USPTO-30K"
                ),
                "verification": "label = MolFile published by USPTO with the patent",
            },
            parquet_items(hf / "USPTO10K_clean.parquet", "mol", "filename", from_molfile=True),
        ),
        Stratum(
            "uspto",
            8,
            False,
            {
                **common,
                "doc_type": "US patent grant drawing",
                "source": (
                    "USPTO set of Rajan et al. 2020 (mirror: Keylab/OCSR-Benchmarks, USPTO config)"
                ),
                "url": keylab,
                "licence": "none stated for the mirror; primary source is the USPTO",
                "licence_note": USPTO_NOTE,
                "attribution": (
                    "Rajan et al., J Cheminform 12, 60 (2020), doi:10.1186/s13321-020-00465-0; "
                    "data repository github.com/Kohulan/OCSR_Review"
                ),
                "verification": "label = USPTO MolFile of the patent",
            },
            parquet_items(hf / "USPTO.parquet", "SMILES", "image_id", from_molfile=False),
        ),
        Stratum(
            "clef",
            6,
            False,
            {
                **common,
                "doc_type": (
                    "patent drawing (CLEF-IP 2012 test set; the six drawn ids are US applications)"
                ),
                "source": (
                    "CLEF-IP 2012 structure recognition test set "
                    "(mirror: Keylab/OCSR-Benchmarks, CLEF config)"
                ),
                "url": keylab,
                "licence": (
                    "unclear: no terms found for the CLEF-IP images and labels; "
                    "labels withheld from this manifest"
                ),
                "licence_note": (
                    "evaluation only; images are not redistributed; "
                    "the underlying US patents are a public record"
                ),
                "attribution": "CLEF-IP 2012 organisers; Rajan et al. 2020 benchmark collection",
                "verification": "label = CLEF-IP MolFile (kept locally, not in this manifest)",
            },
            parquet_items(hf / "CLEF.parquet", "SMILES", "image_id", from_molfile=False),
        ),
        Stratum(
            "hdm",
            8,
            True,
            {
                **common,
                "doc_type": "hand-drawn structure; molecules are CDK-depict stress cases",
                "source": "DECIMER - Hand-drawn molecule images dataset, Zenodo record 7617107",
                "url": "https://doi.org/10.5281/zenodo.7617107",
                "licence": "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)",
                "licence_note": (
                    "images re-encoded as RGB PNG, no other change; a random subset was selected"
                ),
                "attribution": (
                    "DECIMER - Hand-drawn molecule images dataset, Brinkhaus, Zielesny, "
                    "Steinbeck, Rajan et al. (authors as listed on the Zenodo record; "
                    "verify there), CC BY 4.0"
                ),
                "verification": (
                    "label = SMILES of the molecule the person was asked to draw (dataset TSV)"
                ),
            },
            hdm_items(root),
        ),
    ]


def draw(stratum: Stratum, rng: random.Random, images: Path) -> list[dict[str, object]]:
    """Shuffle, walk and keep rows until the quota is met; one manifest row per kept crop."""
    rng.shuffle(stratum.items)
    rows: list[dict[str, object]] = []
    rejected = 0
    for index, item in enumerate(stratum.items):
        if len(rows) >= stratum.quota:
            break
        label = canonical_label(item.smiles)
        picture = open_image(item.image) if label else None
        if label is None or picture is None:
            rejected += 1
            continue
        crop_id = f"{stratum.name}-{len(rows) + 1:02d}"
        buffer = io.BytesIO()
        picture.convert("RGB").save(buffer, format="PNG")
        (images / f"{crop_id}.png").write_bytes(buffer.getvalue())
        molecule = Chem.MolFromSmiles(label)
        rows.append(
            {
                "id": crop_id,
                "stratum": stratum.name,
                "file": f"{crop_id}.png",
                "source_id": item.source_id,
                "draw_index": index,
                "stratum_candidates": len(stratum.items),
                "source_sha256": hashlib.sha256(item.image).hexdigest(),
                "image_sha256": hashlib.sha256(buffer.getvalue()).hexdigest(),
                "width": picture.size[0],
                "height": picture.size[1],
                "heavy_atoms": molecule.GetNumHeavyAtoms(),
                "hand_drawn": stratum.hand_drawn,
                "label_smiles": label,
                **stratum.meta,
            }
        )
    for row in rows:
        row["stratum_rejected_before_last_kept"] = rejected
    return rows


def write_manifest(rows: Iterable[dict[str, object]], path: Path) -> None:
    """The manifest CSV, one row per crop, in `MANIFEST_FIELDS` order."""
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS, restval="")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    """Draw every stratum and write the images and the manifest."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else "")
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    args.images.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)  # noqa: S311  # a reproducible draw, not cryptography
    rows: list[dict[str, object]] = []
    for stratum in strata(args.sources):
        drawn = draw(stratum, rng, args.images)
        print(f"{stratum.name}: {len(drawn)} of {stratum.quota} from {len(stratum.items)} rows")
        rows.extend(drawn)
    write_manifest(rows, args.manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
