"""The server as Chemclaw3 meets it: a real socket, a real MCP handshake, a real 401.

Upstream applied its bearer check as a route dependency over a mounted MCP app, which a mount
bypasses; here it is ASGI middleware, and this proves it. Deterministic doubles are registered
first, so a tool call exercises session manager, auth, dispatch and the ensemble.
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
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp_server_kit.testing import assert_bearer_is_enforced, assert_manifest_matches

TOKEN = "test-token-for-rxnpredict"
MANIFEST = Path(__file__).resolve().parents[1] / "connector.yaml"


def _free_port() -> int:
    """An ephemeral loopback port, released immediately for uvicorn to claim."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture(scope="module")
def running_server() -> Iterator[str]:
    """The real app under uvicorn on loopback, with two forward doubles registered."""
    import os

    os.environ["CHEMCLAW_RXNPREDICT_TOKEN"] = TOKEN
    from chemclaw_mcp_rxnpredict.app import app
    from chemclaw_mcp_rxnpredict.engine import predictors as registry
    from chemclaw_mcp_rxnpredict.engine.base_doubles import FakeForwardPredictor

    saved = dict(registry._FORWARD)
    registry._FORWARD.clear()
    registry.register_forward(FakeForwardPredictor("fake_a", ["CC(=O)Nc1ccccc1", "CCOC(C)=O"]))
    registry.register_forward(FakeForwardPredictor("fake_b", ["CC(=O)Nc1ccccc1"]))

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
        pytest.fail("the rxnpredict server did not become ready within 30 s")
    yield base
    server.should_exit = True
    thread.join(timeout=10)
    registry._FORWARD.clear()
    registry._FORWARD.update(saved)


def test_healthz_answers_and_names_the_server(running_server: str) -> None:
    """Uvicorn accepts connections only after the lifespan ran, so a 200 means it did."""
    from chemclaw_mcp_rxnpredict.engine.config import DATA_DIR
    from chemclaw_mcp_rxnpredict.engine.meta.trust_priors import priors_dataset

    response = httpx.get(f"{running_server}/healthz", timeout=5.0)
    assert response.status_code == 200
    # "unknown" is the correct revision for a test process; that an image supplies a real one is
    # asserted fleet-wide.
    body = response.json()
    assert body["status"] == "ok"
    assert body["server"] == "rxnpredict"
    assert body["revision"] == "unknown"
    # Naming the priors dataset proves the readiness callable ran the load and checksum, so a
    # truncated or swapped `trust_priors.json` fails the probe instead of every prediction.
    dataset = priors_dataset(DATA_DIR)
    assert body["datasets"] == [f"{dataset.name}@{dataset.version}"]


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
    """An initialised MCP session carrying the bearer token on the real path."""
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"}) as http_client,
        streamable_http_client(f"{base}/mcp", http_client=http_client) as (rx, tx),
        ClientSession(rx, tx) as session,
    ):
        await session.initialize()
        yield session


async def test_a_real_mcp_session_lists_and_calls_a_tool(running_server: str) -> None:
    """The handshake plus an ensemble prediction — the shape of every turn through this server."""
    async with _session(running_server) as session:
        listed = await session.list_tools()
        names = sorted(tool.name for tool in listed.tools)
        assert "predict_forward_reaction" in names

        result = await session.call_tool(
            "predict_forward_reaction", {"reactants": "CC(=O)Cl.Nc1ccccc1", "top_k": 2}
        )
        assert result.is_error is False
        assert result.structured_content is not None
        consensus = result.structured_content["consensus"]
        assert consensus[0]["product_smiles"] == "CC(=O)Nc1ccccc1"
        assert consensus[0]["vote_count"] == 2

        # The manifest is a claim about this surface; this is where the claim is checked against
        # the server that is actually running.
        assert_manifest_matches(MANIFEST, listed.tools)


async def test_an_unknown_model_reaches_the_agent_as_a_usable_message(running_server: str) -> None:
    """A deliberately worded domain error passes through; an internal one would be replaced."""
    async with _session(running_server) as session:
        result = await session.call_tool(
            "predict_forward_single_model", {"model_name": "nope", "reactants": "CCO"}
        )
        assert result.is_error is True
        assert "fake_a" in str(result.content)
