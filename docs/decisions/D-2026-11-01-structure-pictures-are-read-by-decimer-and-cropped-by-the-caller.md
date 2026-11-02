# D-2026-11-01-structure-pictures-are-read-by-decimer-and-cropped-by-the-caller — Structure pictures are read by DECIMER, and cropped by the caller

**Status:** accepted · **Date:** 2026-11-01

## Context

A chemist often has a structure only as a picture, and nothing in Chemclaw3 or this fleet reads one:
Chemclaw3 refuses a scanned PDF by name (`ingest/documents/parse.py`). The owner asked for a module
built on decimer.ai's approach and code. decimer.ai is three MIT-licensed parts: page segmentation
(`decimer-segmentation`, Mask R-CNN), a "is this a structure" classifier (no licence file in its
repository, so not usable), and recognition (`decimer`, EfficientNet-V2 + transformer, structure
picture to SMILES). Both usable parts run on TensorFlow; the fleet's other models run on torch.

Measured 2026-11-01: `decimer` 2.8.1 accepts TensorFlow up to 2.20, which resolves inside this
workspace's lock with numpy 2.5 and protobuf 7 and changes no existing pin (33 packages added).
`decimer-segmentation` 1.6.0 pins TensorFlow ≤ 2.15.1, which requires numpy < 2 and protobuf < 5 and
cannot share the lock with `servers/calc` (`numpy>=2.0`). On 90 RDKit depictions in three styles,
recognition read 86 exactly (88 with the right skeleton) at 0.6-0.9 s per image on CPU; the four
misreadings all had a token confidence below 0.7.

## Options

1. **Recognition only, in the lock, the caller crops** — `servers/ocsr` with one tool; TensorFlow
   as an optional extra so the dev install and CI stay light; segmentation deferred.
2. **Recognition and segmentation in one image outside the lock** — whole pages in, structures out;
   a second resolution and audit path (`make deps-audit` reads `uv.lock`), and a request cap far
   above the kit's 1 MB for page images.
3. **A torch model instead (MolScribe, MIT)** — one ML stack for the fleet; not evaluated here, and
   still no page segmentation.
4. **Decline** — a picture stays unreadable; the agent says so.

## Decision

Option 1. It delivers the capability now inside every existing gate (hashed lock, audit, egress
guard, admission, readiness that runs the model), and the measurement says the recognition is good
enough on clean depictions to be worth serving with a review flag. Segmentation is the larger and
riskier half and does not fit the lock; leaving it to the caller (a chemist's crop, or a later
server) costs a step but no correctness. A second ML stack is acceptable because a server is its own
image and dependency closure.

## Consequences

- **Chemclaw3 cannot yet hand the tool a chemist's picture**: it refuses image uploads and has no
  path from an attachment to a tool argument, so until it does the server is reachable over MCP but
  not from a conversation (found in review, 2026-11-01; `servers/ocsr/README.md`).
- The tool reads one cropped structure; a page or scheme is read badly, and the docstring says so.
- Every reading carries the model's lowest token confidence and `needs_review` below 0.7, measured
  rather than chosen, and RDKit must parse the SMILES; nothing is repaired.
- The image is about 1.6 GB larger than a light server's (TensorFlow) plus 600 MB of weights, fetched
  from Zenodo at build time and checked against pinned SHA-256s; a pod holds both models at 4.5 GB
  peak (measured in Linux), so it requests 5 Gi, the fleet's largest.
- The threshold and accuracy are measured on rendered depictions, the easy case; real scans are
  unmeasured.

**Revisit when:** `decimer-segmentation` publishes a release allowing TensorFlow ≥ 2.16 (then add a
page tool to this server), or a measurement on real document crops puts exact readings below 80 %
(then evaluate option 3), or `servers/ocsr/scripts/evaluate.py` shows a wrong reading with a lowest
token at or above `REVIEW_BELOW`.

## What keeps it true

- `servers/ocsr/tests/test_recognise.py::test_a_low_confidence_token_flags_the_reading_for_review`
- `servers/ocsr/tests/test_recognise.py::test_an_unparseable_reading_is_reported_and_never_repaired`
- `servers/ocsr/tests/test_backend.py::test_absent_files_are_refused_before_any_import`
- `servers/ocsr/tests/test_readiness.py::test_a_model_that_misreads_the_probe_is_not_ready`
- `servers/ocsr/tests/test_decimer_model.py::test_a_clear_drawing_is_read_exactly` (where the model
  is installed)
