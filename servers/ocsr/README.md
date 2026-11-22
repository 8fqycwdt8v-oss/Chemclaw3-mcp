# `ocsr` — a picture of one chemical structure read into SMILES

Optical chemical structure recognition (OCSR) with [DECIMER](https://github.com/Kohulan/DECIMER-Image_Transformer)
(MIT), the model behind decimer.ai. A chemist often has a structure only as a picture: a screenshot
from a paper, patent or slide, a cropped scan, a photo of a whiteboard sketch. This server turns one
such picture into a structure the rest of the fleet can work with, and says how far to trust it.

Chemclaw3 refuses a scanned PDF because it has no OCR (`ingest/documents/parse.py`), and no server
here read images until this one. It reads **structures**, not text: it is not that OCR.

## Tools

| Tool | What it answers |
| --- | --- |
| `structure_from_image(image_base64, hand_drawn=False)` | The model's SMILES for one structure, RDKit's check of it (canonical SMILES, InChIKey, formula, molecular weight in g/mol, fragments), the model's least and mean token confidence (0-1), and `needs_review` with its reason. |

The image is base64 inside the JSON-RPC call (PNG, JPEG, GIF, BMP, TIFF or WebP; at most 800,000
base64 characters, about 600 kB, inside the kit's 1 MB request cap; at most 4096 x 4096 pixels; at
least 32 on the short side). Every bound is checked from the header before a pixel is decoded
(`engine/image.py`).

## How a picture reaches this tool — not yet from a chemist's upload

The tool takes the image's bytes as a base64 argument. **Chemclaw3 cannot fill that argument from
a chemist's upload today**: its attachment parser refuses image formats ("Spectra and image formats
need OCR/vision ingestion", `ingest/documents/parse.py`), and no connector code turns an attachment
into bytes for a tool call. A model cannot type tens of kB of base64 for a picture it sees only as
pixels. So the server is callable over MCP (tests, scripts, another client) but not yet useful in a
Chemclaw3 conversation. What closes it is on Chemclaw3's side: accept image uploads and pass an
attachment's bytes (or a handle this server resolves) into the call. Queued in `docs/BACKLOG.md`
(2b, other repository).

## What a reading is, and is not

- **A machine transcription of a picture**, not an identification of a compound. A wrong reading
  looks as plausible as a right one, so the answer is never only the string.
- **`needs_review`** is true when RDKit cannot parse the reading, or the model's least certain
  token is below `REVIEW_BELOW` (0.7, measured below). An unparseable reading is reported with
  `parsed: false` and never repaired.
- **One structure per image.** A page, a reaction scheme, a table or several molecules side by side
  are read badly or as one jumbled molecule. Cropping is the caller's job in this version; finding
  structures on a page (DECIMER-Segmentation) is not served — see "Not here" below.
- **Not read:** R-groups and variable attachment points (Markush structures), polymers, reaction
  arrows and conditions, text. Stereochemistry is read from wedges and can be dropped or invented.

## Measured (2026-11-01)

`scripts/evaluate.py`: 30 drugs and process intermediates (aspirin to atorvastatin, a Boc-proline,
a pinacol boronate, NDMA), each drawn by RDKit in three styles — clean 512 px; small (260 px), noisy
and JPEG-compressed; 700 x 500 with heavy bonds and CIP labels — 90 images, read by DECIMER 2.8.1 on
TensorFlow 2.21 (the same counts as on 2.20), CPU, Apple M-series:

| | clean | small, noisy | stereo labels | all |
| --- | --- | --- | --- | --- |
| same InChIKey (stereo included) | 28 / 30 | 30 / 30 | 28 / 30 | **86 / 90** |
| same skeleton (first InChIKey block) | 29 / 30 | 30 / 30 | 29 / 30 | 88 / 90 |
| median / slowest seconds per image | 0.86 / 1.94 | 0.69 / 2.60 | 0.58 / 1.42 | |

The four misreadings: atorvastatin twice (the anilide lost, the fluorine read as methyl or iodine)
and omeprazole twice (an invented sulfoxide stereocentre on a racemic drug). Their least certain
tokens were 0.52-0.63; at a threshold of 0.7 all four are flagged and 6 of the 86 right readings are
flagged too. **RDKit depictions are the easy case** — DECIMER was trained on rendered depictions —
so scans, photos and journal artwork will do worse; the numbers bound the plumbing and the
threshold, not the accuracy on a chemist's documents.

The server end to end on the Mac (`uvicorn`, models on an external SSD, real MCP calls, loading from
start-up): `/healthz` turned 200 57 s after the process started, a reading took about 1 s with
either model, and the omeprazole misreading came back with `needs_review: true` at 0.52.

**Memory and speed in Linux** (python:3.11-slim, arm64, 2 CPUs, `TF_NUM_INTRAOP_THREADS=2`): both
models load in 18 s and hold **4.27 GB** resident, peaking at **4.52 GB** after a reading with each;
a reading took 2.9-4.4 s. Hence the pod's 5 Gi request and 6 Gi limit; at 4 Gi it is killed.

## Measured on real document crops (2026-11-21)

`scripts/evaluate_crops.py` reads 34 crops of single structures through the server's own engine
(DECIMER 2.8.1, TensorFlow 2.21, CPU). Each crop comes from a real patent drawing or a real hand
drawing and carries a label its data publisher produced, not DECIMER: the MolFile that went with the
patent drawing, or the SMILES of the molecule a person was asked to draw. Provenance, licence, label
origin, hashes and audit of every crop are in [`data/real_crops_manifest.csv`](data/real_crops_manifest.csv),
per-crop readings in [`data/real_crops_results.csv`](data/real_crops_results.csv) (and, with
`hand_drawn=False` for every crop, [`data/real_crops_results_hand_drawn_off.csv`](data/real_crops_results_hand_drawn_off.csv); see
[`data/NOTICE.md`](data/NOTICE.md) for what may be reused). The images are not in the repository.
Every number below regenerates with `evaluate_crops.py --summarise` from those two files; the draw
and its filter are in `scripts/select_real_crops.py` (seed 20261121; one connected fragment, no
R-group, 6-100 heavy atoms, source file at most 450 kB, short side at least 32 px).

**Headline: point estimate 73.5 % exact (25 of 34); the 95 % Wilson interval, 57-85 %, includes the
80 % bar.** The crops do not show the reader is below 80 %; they show it is not clearly above, and
clearly worse than on its own drawings. Read the rate as a description of this set, not of a
population: the strata were fixed by plan, 26 of 34 crops are US patent drawings, there are no journal
figures, and some crops share a patent (`uspto-02` and `-03`; `clef-01` and `-05`), so the interval
is, if anything, too narrow. The comparison with 86 of 90 (95.6 %) on RDKit drawings is confounded:
30 drug and intermediate molecules in three drawing styles against larger patent molecules and
CDK-depict stress cases (the hand-drawn set), drawn by different people and renderers.

| Stratum | Document | Crops | Exact (full InChIKey) | 95 % interval | Same skeleton | Wrong, flagged |
| --- | --- | --- | --- | --- | --- | --- |
| usptoclean | US patent application drawings | 12 | 9 (75 %) | 47-91 % | 9 | 3 of 3 |
| uspto | US patent grant drawings | 8 | 6 (75 %) | 41-93 % | 6 | 2 of 2 |
| clef | patent drawings, CLEF-IP 2012 | 6 | 4 (67 %) | 30-90 % | 5 | 2 of 2 |
| hdm | hand-drawn, hand-drawn model | 8 | 6 (75 %) | 41-93 % | 6 | 1 of 2 |
| **All** | | **34** | **25 (73.5 %)** | **57-85 %** | 26 | **8 of 9** |

Other ways to count the same readings (every one is below 80 % except the last, which leaves out
every crop the audit questions and so is the most favourable cut, not the result):

| Cut | Exact | Rate | 95 % interval |
| --- | --- | --- | --- |
| all crops, model chosen by the manifest | 25 / 34 | 73.5 % | 57-85 % |
| the default `hand_drawn=False` for every crop | 24 / 34 | 70.6 % | 54-83 % |
| patent strata only | 19 / 26 | 73.1 % | |
| without the probable label error (`clef-06`) | 25 / 33 | 75.8 % | 59-87 % |
| also without the cut-off crop (`usptoclean-06`) | 25 / 32 | 78.1 % | 61-89 % |
| also without the out-of-scope drawing (`hdm-07`, arguable) | 25 / 31 | 80.6 % | 64-91 % |

**The `needs_review` flag** (least token confidence below 0.7) catches 8 of the 9 wrong readings (7
of 8 if `clef-06` is a label error), but flags 17 of the 34 crops, so only 8 of 17 flags are right
(7 of 17 without `clef-06`): high recall, low precision, and half of all crops would go to a person.
The model's least token confidence separates wrong from right readings with an AUROC of 0.83 (9
wrong readings: a wide uncertainty). The sweep on these crops:

| Threshold | Crops flagged | Wrong flagged (of 9) | Right flagged | Precision |
| --- | --- | --- | --- | --- |
| 0.5 | 3 (9 %) | 2 | 1 | 67 % |
| 0.6 | 7 (21 %) | 5 | 2 | 71 % |
| **0.7 (shipped)** | 17 (50 %) | 8 | 9 | 47 % |
| 0.8 | 24 (71 %) | 8 | 16 | 33 % |
| 0.9 | 27 (79 %) | 8 | 19 | 30 % |

The one wrong reading that 0.7 misses, `hdm-08`, is a confident error (0.93): a hand-drawn vinyl bond
read as an ethylene link, and a threshold that catches it flags at least 30 of the 34 crops. A
`needs_review` of false is still not proof of correctness. The 0.7 threshold was set on RDKit
drawings and was not re-tuned on these crops (34 crops are too few to tune a threshold). A bias of
the least token confidence with molecule size, which one would expect, is weak here: Spearman
-0.06 against heavy-atom count.

**The nine wrong readings**, each looked at against its picture by one rater (the audit is
single-rater; classes are in the manifest): `usptoclean-04` a zinc atom invented next to aniline
(0.21, model error); `usptoclean-06` a tritium invented on a methoxy group whose picture is cut off
(0.58, bad crop); `usptoclean-11` fluorine and chlorine swapped (0.60, model error); `uspto-07` a
benzene ring read as cyclohexadiene (0.44, model error); `uspto-08` a lost C=C (0.53, model error);
`clef-02` a lost E configuration (0.54, same skeleton, model error); `clef-06` a reading that matches
the picture but not the label (0.66, a probable label error, unconfirmed: the picture shows four
methyl-ester arms, the label has three and an acetoxymethyl arm); `hdm-07` a hand drawing of an
iodine chain (0.62, out of scope, arguable); `hdm-08` the confident vinyl error above.

**Hand drawings.** With the hand-drawn model 6 of 8 are exact; the printed-structure model
(`hand_drawn=False`, the default a caller gets) reads 5 of 8 and flags all three misreadings
(0.43-0.52). Eight crops cannot rank the two models. The hand-drawn molecules are CDK-depict stress
cases (unusual elements, charges, hypervalent atoms), not what a chemist draws.

**Limits.** The patent crops are clean, pre-cropped benchmark images, not a chemist's screenshot of a
page, so they probably flatter the result. USPTO-style images were part of DECIMER's training data,
so the patent strata may be optimistic; whether any crop is in the training set was not checked.
There are no journal-figure crops. Finding structures on a page is still not served.

Sources, licences and attribution (the manifest repeats this per crop; where a primary licence is not
known the manifest says so rather than guess):

| Stratum | Source | Licence / status |
| --- | --- | --- |
| usptoclean | USPTO-30K, `docling-project/USPTO-30K` (Morin et al., MolGrapher, ICCV 2023) | CDLA-Permissive-1.0 ([text](https://cdla.dev/permissive-1-0/)) for the dataset; US patent text and drawings are typically not subject to copyright restrictions, with limited exceptions (USPTO) |
| uspto | USPTO set of Rajan et al., J Cheminform 12, 60 (2020), [doi:10.1186/s13321-020-00465-0](https://doi.org/10.1186/s13321-020-00465-0); read from the Hugging Face mirror `Keylab/OCSR-Benchmarks` | the mirror states no licence; same USPTO caveat for the drawings |
| clef | CLEF-IP 2012 test set, via the same mirror | no terms found: the manifest withholds these six labels and readings, keeps `source_id` and hashes; evaluation only, images not redistributed |
| hdm | "DECIMER - Hand-drawn molecule images dataset", [Zenodo 7617107](https://doi.org/10.5281/zenodo.7617107) | CC BY 4.0 ([text](https://creativecommons.org/licenses/by/4.0/)); authors as listed on the record; images re-encoded as RGB PNG and a random subset used, no other change |

Dataset revisions were not recorded (`unknown` in the manifest); all four were retrieved on
2026-11-21. Excluded on purpose: the UOB set (scans of a commercial catalogue), the ACS set
(publisher copyright), JPO (licence unknown), Indigo, ChemDraw and Staker (synthetic), and the
MolMiner journal set (no labels).

## The model

| | |
| --- | --- |
| Library | `decimer==2.8.1` (MIT), `tensorflow` 2.21 CPU, the server's `model` extra |
| Weights | two TensorFlow SavedModels from Zenodo — printed structures (record 8300489, `models.zip`) and hand-drawn (record 10781330); each archive's SHA-256 is pinned in `scripts/fetch_models.py` |
| Where | `$PYSTOW_HOME/DECIMER-V2/` = `/opt/models/DECIMER-V2/` in the image, read-only |
| Refresh | change the URLs and checksums in `scripts/fetch_models.py` together with the `decimer` pin and `MODEL_RELEASES` in `engine/backend.py`, rebuild, and rerun `scripts/evaluate.py` |

DECIMER downloads missing weights on first use, deleting the model directory first when its
`.model_url` marker differs from the URL it expects. Here the files are fetched once in a throwaway
build stage by a standard-library script run with `python -I`: the egress guard is not loaded there
and nothing limits which hosts the download reaches, so the protection is the pinned SHA-256 of each
archive (`MCP_EGRESS_ALLOW` is only the script's tripwire against running outside a build). At
runtime `engine/backend.py` checks the files before importing TensorFlow and each marker against
the library's own URL before loading, so an absent or stale model is a named `ModelUnavailable` and
a 503 from `/healthz`, never a deletion or a download attempt.

## Not here

- **Finding structures on a page** (`decimer-segmentation`, Mask R-CNN). It pins TensorFlow
  ≤ 2.15.1, which needs numpy < 2 and protobuf < 5; this workspace's single lock holds numpy 2 and
  protobuf 7 (`servers/calc` requires numpy ≥ 2). It would need its own image outside the lock, or
  a port to current TensorFlow. Queued in `docs/BACKLOG.md`.
- **Structure to name** (DECIMER's sibling STOUT): an ML guess at an IUPAC name is the wrong
  direction for a fleet whose `nomenclature` server is planned on OPSIN's rule-based parse.

## Running it

```sh
uv sync --extra model --package chemclaw-mcp-ocsr     # TensorFlow, ~1.6 GB
PYSTOW_HOME=/path/with/weights make run-ocsr          # 127.0.0.1:8866
curl -s localhost:8866/healthz                        # 503 until both models are loaded and the probe reads aspirin
```

Without the `model` extra the server starts and `/healthz` answers 503 naming the missing library;
the workspace suite runs against a stand-in model (`tests/conftest.py`) and `tests/test_decimer_model.py`
runs the real one only where it is installed.

```sh
docker build -f servers/ocsr/Containerfile --build-arg CHEMCLAW_REVISION=$(git rev-parse HEAD) \
  -t chemclaw-mcp-ocsr .                               # needs network to zenodo.org at build time
```

## Operating it

Build, deploy, wiring and the fleet-wide variables are in
[`docs/operations.md`](../../docs/operations.md); what is particular to this server:

| | |
| --- | --- |
| Port / Service | 8866 / `chemclaw-mcp-ocsr` |
| Token | `CHEMCLAW_OCSR_TOKEN` |
| Chemclaw3 | connector `ocsr`, manifest installed from `chemclaw-contracts`, **off** until a deployment names it in `CHEMCLAW_CONNECTORS_ENABLED` (`default_enabled: false`); the tool is `queued`, so a full pod is a short wait in Chemclaw3's queue |
| Pod | requests 1 CPU / 5Gi, limits 2 CPU / 6Gi; 2 → 4 replicas, KEDA on gate occupancy where enabled. TensorFlow and both models resident: 4.5 GB peak, measured in Linux. The load starts at server start (`warm_up`), so `readyDelay` is 15 s and the pod turns ready when the load finishes. TensorFlow's threads are pinned to 2 (`TF_NUM_INTRAOP_THREADS`). |
| Own knobs | `CHEMCLAW_OCSR_MAX_CONCURRENT_READINGS` (default 2, floor 1); `PYSTOW_HOME` (image: `/opt/models`), not to be moved in a deployment |
| Readiness | `/healthz` loads both models and reads an RDKit drawing of aspirin with each; anything but aspirin's InChIKey is a 503. A success is remembered; a failure is retried, so files that appear later need no restart. |
| Admission | `engine/admission.py`: `floor(request_timeout / (2 x WORST_READING_SECONDS))` = 2 at 30 s and 6 s, refused with `[ocsr-at-capacity]` rather than queued in the pod |
