"""An mcp 1.x client talking to a fleet server, run in its own environment.

Chemclaw3 (the client) pins `mcp>=1.2.0,<2`, while the fleet serves on mcp 2. The two cannot share a
Python environment, so `tests/test_mcp1_client_interop.py` runs this file under
`uv run --isolated --with mcp==<pin>` and reads the one JSON line it prints.

    python mcp1_client.py <base-url> <bearer-token>
"""

# mypy: ignore-errors
# (this file exercises the mcp 1.x client API, which is not the API the workspace types against)
from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def run(base: str, token: str) -> dict[str, Any]:
    """Handshake, list, a good call, a refusal, an unknown tool, and a call with no bearer."""
    out: dict[str, Any] = {}
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        streamablehttp_client(f"{base}/mcp", headers=headers) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        init = await session.initialize()
        out["server_name"] = init.serverInfo.name
        out["protocol"] = str(init.protocolVersion)
        listed = await session.list_tools()
        out["tools"] = sorted(tool.name for tool in listed.tools)
        good = await session.call_tool("solvent_properties", {"name": "2-MeTHF"})
        out["good_is_error"] = good.isError
        out["good_boiling_point_c"] = (good.structuredContent or {}).get("boiling_point_c")
        refused = await session.call_tool("solvent_properties", {"name": "unobtainium"})
        out["refusal_is_error"] = refused.isError
        out["refusal_text"] = "".join(getattr(block, "text", "") for block in refused.content)
        unknown = await session.call_tool("no_such_tool", {})
        out["unknown_is_error"] = unknown.isError
    async with httpx.AsyncClient(timeout=10.0) as http:
        anonymous = await http.post(
            f"{base}/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    out["no_bearer_status"] = anonymous.status_code
    return out


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run(sys.argv[1], sys.argv[2]))))
