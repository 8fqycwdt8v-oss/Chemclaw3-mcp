"""`ocsr` — a picture of one chemical structure read into SMILES by DECIMER, over MCP.

Layers, one-way: `engine/` (image bounds, the model seam, RDKit's check) <- `tools.py` <- `app.py`.
The model weights are baked into the image at build time and never fetched at request time. See
`README.md`.
"""
