"""The server as Chemclaw3 meets it: a real socket, a real MCP handshake, a real 401.

Runs uvicorn on loopback so a session manager nobody ran, an unchecked bearer credential, or a
manifest that disagrees with the served surface fails here. Specific to `ocsr`: an image goes over
the wire as base64 inside the kit's request cap, the reading arrives as structured content, and a
refused image arrives as a readable message rather than an internal error. The model is the suite's
stand-in (`conftest.py`), installed afresh for every test and reached from every thread.
"""

from __future__ import annotations

import base64
import io
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import httpx2
import numpy as np
import pytest
import uvicorn
from chemclaw_mcp_ocsr.engine import backend
from chemclaw_mcp_ocsr.engine.image import MAX_ENCODED_CHARACTERS
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp_server_kit.testing import assert_bearer_is_enforced, assert_manifest_matches
from PIL import Image

TOKEN = "test-token-for-ocsr"
MANIFEST = Path(__file__).resolve().parents[1] / "connector.yaml"


def _free_port() -> int:
    """An ephemeral loopback port, released immediately for uvicorn to claim."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture(scope="module")
def running_server(recogniser_class: type[Any]) -> Iterator[str]:
    """Run the real app under uvicorn on loopback, and yield its base URL.

    Module-scoped because the server start is the expensive part. The bearer token is set in the
    environment as a deployment sets it, so the auth path under test is the deployed one.
    """
    import os

    os.environ["CHEMCLAW_OCSR_TOKEN"] = TOKEN
    # The per-test stand-in is installed after a module fixture, so one is installed here for the
    # readiness wait; every test then gets its own from `conftest.py`.
    backend.use_recogniser(recogniser_class())
    from chemclaw_mcp_ocsr.app import app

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
        pytest.fail("the ocsr server did not become ready within 30 s")
    yield base
    server.should_exit = True
    thread.join(timeout=10)


def test_healthz_answers_once_the_probe_drawing_is_read(running_server: str) -> None:
    """Uvicorn accepts connections only after the lifespan ran, so a 200 here means it did."""
    response = httpx.get(f"{running_server}/healthz", timeout=5.0)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["server"] == "ocsr"
    assert body["datasets"] == []


def test_metrics_are_exposed_unauthenticated(running_server: str) -> None:
    """A Prometheus scrape has no identity, and the exposition carries nothing about a request."""
    assert httpx.get(f"{running_server}/metrics", timeout=5.0).status_code == 200


async def test_the_bearer_credential_is_enforced_on_the_mounted_mcp_surface(
    running_server: str,
) -> None:
    """Every arm of the credential, against the running server (a mount bypasses dependencies)."""
    await assert_bearer_is_enforced(running_server, MANIFEST, token=TOKEN)


@asynccontextmanager
async def _session(base: str) -> AsyncIterator[ClientSession]:
    """An initialised MCP session against the running server, carrying the bearer token."""
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"}) as http_client,
        streamable_http_client(f"{base}/mcp", http_client=http_client) as (rx, tx),
        ClientSession(rx, tx) as session,
    ):
        await session.initialize()
        yield session


async def test_a_real_mcp_session_lists_and_reads_an_image(
    running_server: str, png_base64: Callable[..., str]
) -> None:
    """The handshake plus a reading, the manifest checked against what is served."""
    async with _session(running_server) as session:
        listed = await session.list_tools()
        assert [tool.name for tool in listed.tools] == ["structure_from_image"]
        assert_manifest_matches(MANIFEST, listed.tools)

        result = await session.call_tool("structure_from_image", {"image_base64": png_base64()})
        assert result.is_error is False
        assert result.structured_content is not None
        assert result.structured_content["formula"] == "C9H8O4"
        assert result.structured_content["needs_review"] is False
        assert "not an identification" in result.structured_content["caveat"]


async def test_the_largest_accepted_image_fits_the_request_cap(running_server: str) -> None:
    """An image just under `MAX_ENCODED_CHARACTERS` travels inside the kit's 1 MB body limit.

    Noise does not compress, so the PNG is about as large as its pixels: 440 x 440 x 3 bytes is
    within 5 % of the bound once encoded.
    """
    noise = np.random.default_rng(1).integers(0, 256, (440, 440, 3), dtype=np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(noise).save(buffer, format="PNG", compress_level=0)
    image = base64.b64encode(buffer.getvalue()).decode("ascii")
    assert 0.95 * MAX_ENCODED_CHARACTERS < len(image) <= MAX_ENCODED_CHARACTERS
    async with _session(running_server) as session:
        result = await session.call_tool("structure_from_image", {"image_base64": image})
        assert result.is_error is False


async def test_a_refused_image_reaches_the_agent_as_a_usable_message(running_server: str) -> None:
    """A `ValueError` passes through `connector_app`; anything else would be an opaque error id."""
    async with _session(running_server) as session:
        result = await session.call_tool("structure_from_image", {"image_base64": "%%%"})
        assert result.is_error is True
        assert "not valid base64" in str(result.content)
