"""This server's own code holds no way to call out.

The scan covers the whole package. A loopback address in `app.py`'s docstring is exempt by
design. `engine/backend.py` names the Zenodo records its model files came from by path only, so the
scan needs no exemption.
"""

from __future__ import annotations

from pathlib import Path

import chemclaw_mcp_ocsr
from mcp_server_kit.no_egress import assert_no_egress_sources

PACKAGE = Path(chemclaw_mcp_ocsr.__file__).parent


def test_no_module_can_reach_the_network() -> None:
    """No HTTP client imported, no remote host named — checked by AST, not by grep."""
    assert_no_egress_sources(PACKAGE)
