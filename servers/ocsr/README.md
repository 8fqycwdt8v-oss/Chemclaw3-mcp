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
