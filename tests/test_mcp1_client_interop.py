"""A fleet server on mcp 2 answers the mcp 1.x client Chemclaw3 is built on.

Chemclaw3 pins `mcp>=1.2.0,<2` (its `pyproject.toml`); this fleet serves on mcp 2. The wire is the
MCP protocol, but "the same protocol" is a claim between two SDK majors, so it is driven: a real
mcp 1.30 client (the version Chemclaw3 locks) in its own `uv` environment handshakes with a running
`props` server over streamable HTTP with the bearer, lists its tools, makes a good call, a refused
call and an unknown-tool call, and meets a 401 without the bearer.

Needs the network once, to install the client; where it cannot be installed the test is skipped and
named as skipped (the `offline` lane runs without a network). It runs in the `check` job.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

CLIENT = Path(__file__).parent / "interop" / "mcp1_client.py"
#: The newest 1.x, which is what Chemclaw3's lock holds.
CLIENT_PIN = "mcp==1.30.0"
TOKEN = "interop-token-for-the-mcp1-client"


def _client_command(*args: str) -> list[str]:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH, so the mcp 1.x client environment cannot be built")
    return [uv, "run", "--isolated", "--no-project", "--with", CLIENT_PIN, "--with", "httpx", *args]


@pytest.fixture(scope="module")
def running_props() -> Iterator[str]:
    """The `props` server in its own process (its app is a singleton the other tests also use)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "CHEMCLAW_PROPS_TOKEN": TOKEN}
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "chemclaw_mcp_props.app:app", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{base}/healthz", timeout=1.0).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:  # pragma: no cover - only reached if the app never becomes ready
            pytest.fail("the props server did not become ready within 60 s")
        yield base
    finally:
        server.terminate()
        server.wait(timeout=15)


def test_an_mcp1_client_handshakes_lists_calls_and_is_refused_like_chemclaw3_would(
    running_props: str,
) -> None:
    probe = subprocess.run(
        _client_command("python", "-c", "import mcp"),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip(f"{CLIENT_PIN} cannot be installed here (offline?): {probe.stderr[-300:]}")
    done = subprocess.run(
        _client_command("python", str(CLIENT), running_props, TOKEN),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, f"the mcp 1.x client failed:\n{done.stderr[-2000:]}"
    answer = json.loads(done.stdout.strip().splitlines()[-1])

    assert answer["server_name"] == "props"
    assert "solvent_properties" in answer["tools"]
    assert answer["good_is_error"] is False
    assert answer["good_boiling_point_c"] == 80.2
    assert answer["refusal_is_error"] is True
    assert "vendored solvent table" in answer["refusal_text"]
    assert "internal error" not in answer["refusal_text"]
    assert answer["unknown_is_error"] is True
    assert answer["no_bearer_status"] == 401
