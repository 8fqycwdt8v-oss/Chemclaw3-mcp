"""Measure the recogniser on real document crops listed in a manifest, and summarise the result.

`evaluate.py` draws its own pictures with RDKit; this reads image files cut from patents, papers and
hand drawings, each with a labelled structure, through the server's own engine (`decode_image` ->
`read_structure`, real DECIMER). It writes one CSV row per crop. Exact means the same full
InChIKey, stereo included, as `evaluate.py`.

Two modes. Reading (needs the `model` extra and the weights): the manifest
(`servers/ocsr/data/real_crops_manifest.csv`) needs `id`, `stratum`, `file`, `label_smiles` and
`hand_drawn` (True/False: which model). Labels the manifest withholds come from `--labels`, a CSV
with `id,label_smiles`. The images are not in the repository; `--images` is the folder holding
`file`. `--withhold-reading STRATUM` blanks `read_smiles` for that stratum in the written CSV.

    PYSTOW_HOME=/path/with/weights uv run python servers/ocsr/scripts/evaluate_crops.py \\
        --manifest servers/ocsr/data/real_crops_manifest.csv --labels labels.csv \\
        --images /path/to/images --out results.csv

Summarising (nothing but the committed files): per-stratum exact rates with Wilson intervals, the
audit-adjusted rates, the `needs_review` threshold sweep, the AUROC of the model's least token
confidence as a detector of wrong readings, and its rank correlation with molecule size.

    uv run python servers/ocsr/scripts/evaluate_crops.py \\
        --summarise servers/ocsr/data/real_crops_results.csv \\
        --manifest servers/ocsr/data/real_crops_manifest.csv
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import math
import statistics
import time
from collections import defaultdict
from pathlib import Path

FIELDS = (
    "id",
    "stratum",
    "hand_drawn_used",
    "read_smiles",
    "exact",
    "skeleton",
    "min_conf",
    "needs_review",
    "seconds",
)
THRESHOLDS = (0.5, 0.6, 0.7, 0.8, 0.9)
Row = dict[str, object]


def wilson(hits: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """The Wilson score interval of a proportion, as fractions."""
    if total == 0:
        return (0.0, 0.0)
    p = hits / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (centre - half, centre + half)


def read_all(
    manifest: Path, images: Path, labels: Path | None, *, force_hand_drawn: bool | None
) -> list[Row]:
    """Read every crop of the manifest once; `force_hand_drawn` overrides the manifest column."""
    from chemclaw_mcp_ocsr.engine.backend import DecimerRecogniser
    from chemclaw_mcp_ocsr.engine.image import decode_image
    from chemclaw_mcp_ocsr.engine.recognise import read_structure
    from rdkit import Chem

    extra = {}
    if labels is not None:
        with labels.open(newline="") as handle:
            extra = {row["id"]: row["label_smiles"] for row in csv.DictReader(handle)}
    model = DecimerRecogniser()
    model.load()
    rows: list[Row] = []
    with manifest.open(newline="") as handle:
        for entry in csv.DictReader(handle):
            hand = entry["hand_drawn"].strip().lower() == "true"
            if force_hand_drawn is not None:
                hand = force_hand_drawn
            label = Chem.MolFromSmiles(entry["label_smiles"] or extra[entry["id"]])
            expected = Chem.MolToInchiKey(label)  # type: ignore[no-untyped-call]
            encoded = base64.b64encode((images / entry["file"]).read_bytes()).decode("ascii")
            started = time.perf_counter()
            reading = read_structure(decode_image(encoded), hand_drawn=hand, recogniser=model)
            rows.append(
                {
                    "id": entry["id"],
                    "stratum": entry["stratum"],
                    "hand_drawn_used": hand,
                    "read_smiles": reading.canonical_smiles or reading.smiles,
                    "exact": reading.inchikey == expected,
                    "skeleton": (reading.inchikey or "")[:14] == expected[:14],
                    "min_conf": round(reading.min_token_confidence, 3),
                    "needs_review": reading.needs_review,
                    "seconds": round(time.perf_counter() - started, 2),
                }
            )
            print(json.dumps(rows[-1]), flush=True)
    return rows


def load_results(path: Path) -> list[Row]:
    """A results CSV with its booleans and numbers restored."""
    with path.open(newline="") as handle:
        return [
            {
                **entry,
                "exact": entry["exact"] == "True",
                "skeleton": entry["skeleton"] == "True",
                "needs_review": entry["needs_review"] == "True",
                "min_conf": float(entry["min_conf"]),
                "seconds": float(entry["seconds"]),
            }
            for entry in csv.DictReader(handle)
        ]


def summarise(rows: list[Row]) -> list[Row]:
    """Per stratum and overall: counts, Wilson interval, how many wrong reads were flagged."""
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[str(row["stratum"])].append(row)
        groups["ALL"].append(row)
    out: list[Row] = []
    for name, mine in groups.items():
        exact = sum(bool(row["exact"]) for row in mine)
        low, high = wilson(exact, len(mine))
        wrong = [row for row in mine if not row["exact"]]
        out.append(
            {
                "stratum": name,
                "crops": len(mine),
                "exact": exact,
                "exact_pct": round(100 * exact / len(mine), 1),
                "ci95_pct": [round(100 * low, 1), round(100 * high, 1)],
                "skeleton": sum(bool(row["skeleton"]) for row in mine),
                "wrong": len(wrong),
                "wrong_flagged": sum(bool(row["needs_review"]) for row in wrong),
                "right_flagged": sum(bool(row["needs_review"]) for row in mine if row["exact"]),
                "median_seconds": statistics.median(float(str(row["seconds"])) for row in mine),
            }
        )
    return out


def adjusted(rows: list[Row], audit: dict[str, str]) -> list[Row]:
    """Exact rates with the crops the audit calls label error, bad crop or out of scope left out."""
    keep: dict[str, set[str]] = {
        "all crops": set(),
        "without label_error": {"label_error"},
        "without label_error and bad_crop": {"label_error", "bad_crop"},
        "without label_error, bad_crop and out_of_scope": {
            "label_error",
            "bad_crop",
            "out_of_scope",
        },
    }
    out: list[Row] = []
    for name, dropped in keep.items():
        mine = [row for row in rows if audit.get(str(row["id"]), "") not in dropped]
        exact = sum(bool(row["exact"]) for row in mine)
        low, high = wilson(exact, len(mine))
        out.append(
            {
                "set": name,
                "crops": len(mine),
                "exact": exact,
                "exact_pct": round(100 * exact / len(mine), 1),
                "ci95_pct": [round(100 * low, 1), round(100 * high, 1)],
                "wrong_flagged": sum(bool(row["needs_review"]) for row in mine if not row["exact"]),
                "wrong": sum(not row["exact"] for row in mine),
            }
        )
    patents = [row for row in rows if str(row["stratum"]) != "hdm"]
    hits = sum(bool(row["exact"]) for row in patents)
    out.append({"set": "patent strata only", "crops": len(patents), "exact": hits})
    return out


def sweep(rows: list[Row]) -> list[Row]:
    """For each candidate threshold: sensitivity for wrong readings, precision and flag rate."""
    wrong = [row for row in rows if not row["exact"]]
    out: list[Row] = []
    for threshold in THRESHOLDS:
        flagged = [row for row in rows if float(str(row["min_conf"])) < threshold]
        caught = sum(not row["exact"] for row in flagged)
        out.append(
            {
                "threshold": threshold,
                "flagged": len(flagged),
                "flag_rate_pct": round(100 * len(flagged) / len(rows), 1),
                "wrong_flagged": caught,
                "wrong": len(wrong),
                "right_flagged": len(flagged) - caught,
                "precision_pct": round(100 * caught / len(flagged), 1) if flagged else None,
            }
        )
    return out


def auroc(rows: list[Row]) -> float:
    """How well a low least-token confidence separates wrong from right (ties count half)."""
    wrong = [float(str(row["min_conf"])) for row in rows if not row["exact"]]
    right = [float(str(row["min_conf"])) for row in rows if row["exact"]]
    if not wrong or not right:
        return float("nan")
    wins = sum((r > w) + 0.5 * (r == w) for w in wrong for r in right)
    return wins / (len(wrong) * len(right))


def ranks(values: list[float]) -> list[float]:
    """Average ranks, 1-based, ties shared."""
    order = sorted(range(len(values)), key=values.__getitem__)
    out = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for position in range(start, end + 1):
            out[order[position]] = (start + end) / 2 + 1
        start = end + 1
    return out


def spearman(left: list[float], right: list[float]) -> float:
    """Spearman's rank correlation."""
    a, b = ranks(left), ranks(right)
    return statistics.correlation(a, b)


def summarise_files(results: Path, manifest: Path | None) -> None:
    """Print every number the README quotes, from the committed files alone."""
    rows = load_results(results)
    print(json.dumps({"results": results.name, "crops": len(rows)}))
    for line in summarise(rows):
        print(json.dumps(line))
    print(json.dumps({"auroc_min_token_confidence": round(auroc(rows), 3)}))
    for line in sweep(rows):
        print(json.dumps(line))
    if manifest is None:
        return
    with manifest.open(newline="") as handle:
        entries = {entry["id"]: entry for entry in csv.DictReader(handle)}
    audit = {key: entry["audit_class"] for key, entry in entries.items()}
    for line in adjusted(rows, audit):
        print(json.dumps(line))
    sizes = [float(entries[str(row["id"])]["heavy_atoms"]) for row in rows]
    confidences = [float(str(row["min_conf"])) for row in rows]
    print(json.dumps({"spearman_min_conf_vs_heavy_atoms": round(spearman(confidences, sizes), 3)}))


def main() -> int:
    """Read the crops or summarise a results file."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--summarise", type=Path, help="a results CSV to summarise, no reading")
    parser.add_argument("--images", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--withhold-reading", action="append", default=[], metavar="STRATUM")
    parser.add_argument(
        "--hand-drawn",
        choices=("manifest", "yes", "no"),
        default="manifest",
        help="which model: as the manifest says (default), or one model for every crop",
    )
    args = parser.parse_args()
    if args.summarise is not None:
        summarise_files(args.summarise, args.manifest)
        return 0
    if args.images is None or args.out is None:
        parser.error("reading needs --images and --out")
    force = {"manifest": None, "yes": True, "no": False}[args.hand_drawn]
    rows = read_all(args.manifest, args.images, args.labels, force_hand_drawn=force)
    for row in rows:
        if row["stratum"] in args.withhold_reading:
            row["read_smiles"] = ""
    with args.out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    for line in summarise(rows):
        print(json.dumps(line))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
