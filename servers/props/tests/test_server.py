"""The server as Chemclaw3 meets it: a real socket, a real MCP handshake, a real 401.

Runs uvicorn on loopback and talks to it the way the agent will, so a session manager nobody
ran, an unchecked bearer credential, or a manifest that disagrees with the served surface fails
here.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import httpx2
import pytest
import uvicorn
from chemclaw_mcp_props.engine import records
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp_server_kit.testing import assert_bearer_is_enforced, assert_manifest_matches

TOKEN = "test-token-for-props"
MANIFEST = Path(__file__).resolve().parents[1] / "connector.yaml"


def _free_port() -> int:
    """An ephemeral loopback port, released immediately for uvicorn to claim."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture(scope="module")
def running_server() -> Iterator[str]:
    """Run the real app under uvicorn on loopback, and yield its base URL.

    Module-scoped because the server start is the expensive part. The bearer token is set in the
    environment as a deployment sets it, so the auth path under test is the deployed one.
    """
    import os

    os.environ["CHEMCLAW_PROPS_TOKEN"] = TOKEN
    from chemclaw_mcp_props.app import app

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/healthz", timeout=1.0).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:  # pragma: no cover - only reached if the app never becomes ready
        pytest.fail("the props server did not become ready within 30 s")
    yield base
    server.should_exit = True
    thread.join(timeout=10)


def test_healthz_answers_and_names_the_server(running_server: str) -> None:
    """Uvicorn accepts connections only after the lifespan ran, so a 200 here means it did."""
    response = httpx.get(f"{running_server}/healthz", timeout=5.0)
    assert response.status_code == 200
    # "unknown" is the correct revision for a test process; that an image supplies a real one is
    # asserted fleet-wide.
    from chemclaw_mcp_props.engine import records

    corpus = records.dataset()
    body = response.json()
    assert body["status"] == "ok"
    assert body["server"] == "props"
    assert body["revision"] == "unknown"
    # The corpora this pod verified, by name and version, so `/healthz` reports whether the server
    # can answer and an operator can confirm which table it serves.
    assert body["datasets"] == [f"{corpus.name}@{corpus.version}"]


def test_metrics_are_exposed_unauthenticated(running_server: str) -> None:
    """A Prometheus scrape has no identity, and the exposition carries nothing about a request.

    The no-caller/session/argument rule is asserted over the live exposition for every server in
    `packages/mcp_server_kit/tests/test_connector_app.py`.
    """
    response = httpx.get(f"{running_server}/metrics", timeout=5.0)
    assert response.status_code == 200


async def test_the_bearer_credential_is_enforced_on_the_mounted_mcp_surface(
    running_server: str,
) -> None:
    """The bearer credential is enforced on the mounted MCP surface, against the running server.

    `/mcp` is mounted, and a mount bypasses the enclosing app's dependencies, so this cannot be read
    off the source. `assert_bearer_is_enforced` drives every arm (anonymous, wrong token, wrong
    scheme, valid credential, variable unset) once for the whole fleet.
    """
    await assert_bearer_is_enforced(running_server, MANIFEST, token=TOKEN)


@asynccontextmanager
async def _session(base: str) -> AsyncIterator[ClientSession]:
    """An initialised MCP session against the running server, carrying the bearer token.

    The token rides on a caller-supplied httpx client, so the credential is exercised on the real
    path rather than injected past it.
    """
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"}) as http_client,
        streamable_http_client(f"{base}/mcp", http_client=http_client) as (rx, tx),
        ClientSession(rx, tx) as session,
    ):
        await session.initialize()
        yield session


async def test_a_real_mcp_session_lists_and_calls_a_tool(running_server: str) -> None:
    """The handshake plus a tool call — the shape of every turn Chemclaw3 will run through here."""
    async with _session(running_server) as session:
        listed = await session.list_tools()
        names = sorted(tool.name for tool in listed.tools)
        assert "solvent_properties" in names

        result = await session.call_tool("solvent_properties", {"name": "2-MeTHF"})
        assert result.is_error is False
        assert result.structured_content is not None
        assert result.structured_content["boiling_point_c"] == 80.2

        # The manifest is a claim about this surface; here is where the claim is checked against
        # the server that is actually running.
        assert_manifest_matches(MANIFEST, listed.tools)


async def test_a_bad_argument_reaches_the_agent_as_a_usable_message(running_server: str) -> None:
    """A deliberately worded domain error passes through; an internal one would not."""
    async with _session(running_server) as session:
        result = await session.call_tool("solvent_properties", {"name": "unobtainium"})
        assert result.is_error is True
        assert "vendored solvent table" in str(result.content)


async def test_a_comparison_longer_than_the_table_is_refused_at_the_transport(
    running_server: str,
) -> None:
    """The comparison bound is enforced at the transport, which is what the caller meets.

    `@server.tool()` returns the undecorated function, so a direct call skips argument validation
    and the bound is only real over the wire. Unbounded, a huge list cost seconds of synchronous
    work and stalled `/healthz` behind it.
    """
    async with _session(running_server) as session:
        listed = await session.list_tools()
        tool = next(t for t in listed.tools if t.name == "compare_solvent_properties")
        # Advertised, so the model can size the request rather than discover the limit by failing.
        assert tool.input_schema["properties"]["names"]["maxItems"] == len(records.all_solvents())

        result = await session.call_tool("compare_solvent_properties", {"names": ["dcm"] * 100_000})
        assert result.is_error is True
        # A pydantic ValidationError is a ValueError, so the kit's sanitiser lets it through: the
        # agent is told the bound instead of "an internal error occurred".
        assert "at most" in str(result.content)

        # And the legitimate request the bound is sized for still answers.
        every = [solvent.name for solvent in records.all_solvents()]
        ok = await session.call_tool("compare_solvent_properties", {"names": every})
        assert ok.is_error is False
        assert ok.structured_content is not None
        assert len(ok.structured_content["rows"]) == len(every)
