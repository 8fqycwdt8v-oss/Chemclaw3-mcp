"""The `ocsr` MCP tool surface: one tool that reads a chemical structure drawing into SMILES.

The tool docstring is the prompt. The reading is a TensorFlow forward pass, so it runs in a worker
thread behind the admission gate in `engine/admission.py`; the image is decoded and bounded first,
inside the same thread, so a refused image costs a slot only for the milliseconds of its refusal.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, ParamSpec, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp_server_kit.limits import admission_gate, env_bound
from pydantic import Field

from chemclaw_mcp_ocsr.engine.admission import (
    DEFAULT_MAX_CONCURRENT_READINGS,
    VARIABLE,
    Admission,
)
from chemclaw_mcp_ocsr.engine.backend import get_recogniser
from chemclaw_mcp_ocsr.engine.image import MAX_ENCODED_CHARACTERS, decode_image
from chemclaw_mcp_ocsr.engine.recognise import Reading, read_structure

server = MCPServer("ocsr")

# The pod's ceiling on concurrent readings, built at import; a test that needs a different ceiling
# replaces this attribute. `env_bound` so a value below one fails naming the variable.
_admission = Admission(
    env_bound(
        VARIABLE,
        default=DEFAULT_MAX_CONCURRENT_READINGS,
        minimum=1,
        consequence="this pod would refuse every image it is asked to read",
    )
)

_P = ParamSpec("_P")
_T = TypeVar("_T")


# The admission decorators: `mcp_server_kit.limits.admission_gate` builds the work before it
# charges, holds the slots until the worker finishes and stamps `ADMISSION_MARKER`. The gate and
# the charge are looked up at call time, so a test that swaps `_admission` is the gate used.
_admitted = admission_gate(lambda: _admission, lambda name: _admission.acquire(name))


def _read(image_base64: str, hand_drawn: bool) -> Reading:
    """Decode, bound and read one image; runs in a worker thread."""
    return read_structure(
        decode_image(image_base64), hand_drawn=hand_drawn, recogniser=get_recogniser()
    )


@server.tool()
@_admitted
async def structure_from_image(
    image_base64: Annotated[
        str,
        Field(
            max_length=MAX_ENCODED_CHARACTERS + 64,
            description=(
                "The image file (PNG, JPEG, GIF, BMP, TIFF or WebP), base64-encoded; a "
                "`data:image/...;base64,` prefix is accepted. At most about 600 kB of image and "
                "4096 x 4096 pixels."
            ),
        ),
    ],
    hand_drawn: Annotated[
        bool,
        Field(description="True for a hand-drawn sketch (a different model); default printed."),
    ] = False,
) -> Reading:
    """Read a picture of ONE chemical structure into SMILES (optical structure recognition).

    Use this when a chemist gives you a structure only as a picture — a screenshot from a paper,
    patent or slide, a scanned page cropped to one molecule, a photo of a whiteboard sketch — and
    you need it as a structure to search, calculate or name. The image must show **one** molecule,
    cropped tightly; a whole page, a reaction scheme with arrows, a table, or several molecules side
    by side are read badly or as one jumbled molecule.

    The answer is the model's `smiles`, RDKit's check of it (`parsed`, `canonical_smiles`,
    `inchikey`, `formula`, `molecular_weight` in g/mol), and the model's own certainty
    (`min_token_confidence`, 0-1). **Treat `needs_review: true` as "probably wrong somewhere"**:
    say so and show the structure for the chemist to check against the image. A `needs_review:
    false` reading is usually right on clear printed structures, but it is still a machine reading,
    not an identification of the compound and not evidence of what was in the flask.

    Not read: R-groups and variable attachment points (Markush structures), polymers, reaction
    arrows and conditions, text and tables. Stereochemistry is read from wedges and may be dropped
    or invented on unclear drawings. An unparseable reading is reported as such and never repaired.

    Costs about a second of CPU per image; a full pod refuses with `[ocsr-at-capacity]`, retry.

    Args:
        image_base64: The image file, base64-encoded.
        hand_drawn: Use the model trained on hand-drawn structures.

    Returns:
        `smiles`, `parsed`, `canonical_smiles`, `inchikey`, `formula`, `molecular_weight`,
        `heavy_atoms`, `fragments`, `min_token_confidence`, `mean_token_confidence`,
        `needs_review` with `review_reason`, `hand_drawn_model`, `image_pixels`, `source` (model
        and version) and `caveat`.
    """
    return await asyncio.to_thread(_read, image_base64, hand_drawn)
