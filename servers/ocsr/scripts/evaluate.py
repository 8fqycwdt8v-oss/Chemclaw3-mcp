"""Measure the recogniser: exact and skeleton matches, seconds per image, and the review threshold.

Draws 30 drugs and process intermediates with RDKit in three styles, reads each through the
server's own engine (`decode_image` -> `read_structure` with the real DECIMER model), and prints one
JSON line per image and a summary, including how many wrong readings each candidate threshold would
flag. Needs the `model` extra and the weights under `PYSTOW_HOME`. The numbers in the README and
beside `REVIEW_BELOW` come from this script.

    PYSTOW_HOME=/path/with/weights uv run python servers/ocsr/scripts/evaluate.py
"""

from __future__ import annotations

import base64
import io
import json
import statistics
import time
from collections.abc import Callable

import numpy as np
from chemclaw_mcp_ocsr.engine.backend import DecimerRecogniser
from chemclaw_mcp_ocsr.engine.image import decode_image
from chemclaw_mcp_ocsr.engine.recognise import read_structure
from PIL import Image, ImageFilter
from rdkit import Chem
from rdkit.Chem import Draw
from rdkit.Chem.Draw import rdMolDraw2D

MOLECULES: dict[str, str] = {
    "aspirin": "CC(=O)Oc1ccccc1C(=O)O",
    "paracetamol": "CC(=O)Nc1ccc(O)cc1",
    "ibuprofen": "CC(C)Cc1ccc(cc1)[C@@H](C)C(=O)O",
    "caffeine": "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
    "metformin": "CN(C)C(=N)N=C(N)N",
    "sertraline": "CN[C@H]1CC[C@@H](c2ccc(Cl)c(Cl)c2)c2ccccc21",
    "atorvastatin": (
        "CC(C)c1c(C(=O)Nc2ccccc2)c(-c2ccccc2)c(-c2ccc(F)cc2)n1CC[C@@H](O)C[C@@H](O)CC(=O)O"
    ),
    "imatinib": "Cc1ccc(NC(=O)c2ccc(CN3CCN(C)CC3)cc2)cc1Nc1nccc(-c2cccnc2)n1",
    "sildenafil": "CCCc1nn(C)c2c(=O)[nH]c(-c3cc(S(=O)(=O)N4CCN(C)CC4)ccc3OCC)nc12",
    "omeprazole": "COc1ccc2[nH]c(S(=O)Cc3ncc(C)c(OC)c3C)nc2c1",
    "losartan": "CCCCc1nc(Cl)c(CO)n1Cc1ccc(-c2ccccc2-c2nn[nH]n2)cc1",
    "clopidogrel": "COC(=O)[C@H](c1ccccc1Cl)N1CCc2sccc2C1",
    "sitagliptin": "N[C@@H](CC(=O)N1CCn2c(nnc2C(F)(F)F)C1)Cc1cc(F)c(F)cc1F",
    "oseltamivir": "CCOC(=O)C1=C[C@@H](OC(CC)CC)[C@H](NC(C)=O)[C@@H](N)C1",
    "celecoxib": "Cc1ccc(-c2cc(C(F)(F)F)nn2-c2ccc(S(N)(=O)=O)cc2)cc1",
    "fluoxetine": "CNCCC(Oc1ccc(C(F)(F)F)cc1)c1ccccc1",
    "diazepam": "CN1C(=O)CN=C(c2ccccc2)c2cc(Cl)ccc21",
    "ciprofloxacin": "O=C(O)c1cn(C2CC2)c2cc(N3CCNCC3)c(F)cc2c1=O",
    "warfarin": "CC(=O)CC(c1ccccc1)c1c(O)c2ccccc2oc1=O",
    "naproxen": "COc1ccc2cc([C@H](C)C(=O)O)ccc2c1",
    "boc_proline": "CC(C)(C)OC(=O)N1CCC[C@H]1C(=O)O",
    "fmoc_glycine": "O=C(O)CNC(=O)OCC1c2ccccc2-c2ccccc21",
    "pinacol_boronate": "CC1(C)OB(c2ccc(C=O)cc2)OC1(C)C",
    "suzuki_product": "COc1ccc(-c2ccc(C(=O)OC)cc2)cc1",
    "buchwald_product": "Cc1ccc(N2CCOCC2)cc1",
    "tosylate": "Cc1ccc(S(=O)(=O)OCC2CCCO2)cc1",
    "ndma": "CN(C)N=O",
    "tbs_ether": "CC(C)(C)[Si](C)(C)OCc1ccccc1",
    "apixaban": "COc1ccc(-n2nc(C(N)=O)c3c2C(=O)N(c2ccc(N4CCCCC4=O)cc2)CC3)cc1",
    "tofacitinib": "C[C@@H]1CCN(C(=O)CC#N)C[C@@H]1N(C)c1ncnc2[nH]ccc12",
}

THRESHOLDS = (0.5, 0.6, 0.7, 0.8, 0.9)


def _encode(picture: Image.Image, fmt: str = "PNG", **options: int) -> str:
    """`picture` as the base64 file the tool receives."""
    buffer = io.BytesIO()
    picture.convert("RGB").save(buffer, format=fmt, **options)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _clean(molecule: Chem.Mol) -> str:
    """RDKit's default depiction, 512 px."""
    return _encode(Draw.MolToImage(molecule, size=(512, 512)))  # type: ignore[no-untyped-call]


def _small_noisy(molecule: Chem.Mol) -> str:
    """260 px, Gaussian noise, a slight blur and JPEG quality 35: a poor screenshot."""
    drawn = Draw.MolToImage(molecule, size=(260, 260))  # type: ignore[no-untyped-call]
    grey = np.asarray(drawn.convert("L"), dtype=np.float64)
    noisy = grey + np.random.default_rng(0).normal(0.0, 18.0, grey.shape)
    picture = Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8))
    return _encode(picture.filter(ImageFilter.GaussianBlur(0.6)), "JPEG", quality=35)


def _stereo_labels(molecule: Chem.Mol) -> str:
    """700 x 500, heavy bonds, CIP labels drawn beside the stereocentres."""
    drawer = rdMolDraw2D.MolDraw2DCairo(700, 500)
    options = drawer.drawOptions()
    options.addStereoAnnotation = True  # type: ignore[assignment]
    options.bondLineWidth = 3  # type: ignore[assignment]
    rdMolDraw2D.PrepareAndDrawMolecule(drawer, molecule)
    drawer.FinishDrawing()
    return _encode(Image.open(io.BytesIO(drawer.GetDrawingText())))


STYLES: dict[str, Callable[[Chem.Mol], str]] = {
    "clean": _clean,
    "small_noisy": _small_noisy,
    "stereo_labels": _stereo_labels,
}


def main() -> int:
    """Read every image, print a line per image and the summary."""
    model = DecimerRecogniser()
    started = time.perf_counter()
    model.load()
    print(json.dumps({"load_seconds": round(time.perf_counter() - started, 1)}))
    rows: list[dict[str, object]] = []
    for style, draw in STYLES.items():
        for name, smiles in MOLECULES.items():
            molecule = Chem.MolFromSmiles(smiles)
            pixels = decode_image(draw(molecule))
            started = time.perf_counter()
            reading = read_structure(pixels, hand_drawn=False, recogniser=model)
            expected = Chem.MolToInchiKey(molecule)  # type: ignore[no-untyped-call]
            row: dict[str, object] = {
                "name": name,
                "style": style,
                "smiles": reading.smiles,
                "exact": reading.inchikey == expected,
                "skeleton": (reading.inchikey or "")[:14] == expected[:14],
                "min_conf": reading.min_token_confidence,
                "seconds": round(time.perf_counter() - started, 3),
            }
            rows.append(row)
            print(json.dumps(row), flush=True)
    _summarise(rows)
    return 0


def _summarise(rows: list[dict[str, object]]) -> None:
    """Per style: matches and seconds; per threshold: wrong readings flagged and right ones too."""
    for style in STYLES:
        mine = [row for row in rows if row["style"] == style]
        seconds = [float(str(row["seconds"])) for row in mine]
        print(
            json.dumps(
                {
                    "style": style,
                    "images": len(mine),
                    "exact": sum(bool(row["exact"]) for row in mine),
                    "skeleton": sum(bool(row["skeleton"]) for row in mine),
                    "median_seconds": round(statistics.median(seconds), 2),
                    "slowest_seconds": round(max(seconds), 2),
                }
            )
        )
    for threshold in THRESHOLDS:
        flagged = [row for row in rows if float(str(row["min_conf"])) < threshold]
        print(
            json.dumps(
                {
                    "threshold": threshold,
                    "wrong": sum(not row["exact"] for row in rows),
                    "wrong_flagged": sum(not row["exact"] for row in flagged),
                    "right_flagged": sum(bool(row["exact"]) for row in flagged),
                }
            )
        )


if __name__ == "__main__":
    raise SystemExit(main())
