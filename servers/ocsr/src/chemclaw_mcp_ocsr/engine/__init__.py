"""The `ocsr` engine: image decoding, the recognition model and RDKit's check, with no transport.

Imports no FastAPI, MCP or network client; `tests/test_no_egress.py` checks it. Import direction:
`image` and `backend` <- `recognise` <- `readiness`; `admission` stands alone.

- `image` — base64 to RGB pixels, every bound checked before a pixel is decoded.
- `backend` — the DECIMER model behind a seam, its files checked before TensorFlow is imported.
- `recognise` — one reading, parsed by RDKit and graded for review.
- `admission` — how many readings run at once.
- `readiness` — the model loaded and a probe drawing read correctly.
"""
