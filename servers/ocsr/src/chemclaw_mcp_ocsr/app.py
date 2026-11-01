"""The `ocsr` server's FastAPI app.

    uvicorn chemclaw_mcp_ocsr.app:app --host 127.0.0.1 --port 8866

`mcp_server_kit.connector_app` owns the shape. Bearer auth on `CHEMCLAW_OCSR_TOKEN`, as
`connector.yaml` declares, enforced even on loopback; an unset token fails closed with 401.
"""

from fastapi import FastAPI
from mcp_server_kit import connector_app

from chemclaw_mcp_ocsr.engine.readiness import verified_model, warm_up
from chemclaw_mcp_ocsr.tools import server

app: FastAPI = connector_app(
    server,
    name="ocsr",
    token_env="CHEMCLAW_OCSR_TOKEN",  # noqa: S106 - an environment variable's *name*, never a credential
    # A pod without its baked model would fail every call; `engine/readiness.py` loads it and reads
    # a probe drawing, so a missing or wrong model is the probe's answer. The load starts with the
    # server (`warm_up`), not with the first probe, so `readyDelay` does not add to it.
    readiness=verified_model,
    on_start=warm_up,
)
