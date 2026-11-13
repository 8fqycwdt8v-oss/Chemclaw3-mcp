# D-2026-11-13-the-fleet-serves-on-mcp-2-and-chemclaw3-stays-a-1x-client — The fleet serves on mcp 2, and Chemclaw3 stays a 1.x client

**Status:** accepted · **Date:** 2026-11-13

## Context

Renovate proposed `mcp` 2.3 for `packages/mcp_server_kit`. `CLAUDE.md` said the SDK stays on 1.x "matching
Chemclaw3", and the hold in `renovate-runner/config.js` recorded 289 `mypy --strict` errors against 2.3
(`FastMCP` is `MCPServer`, `request_ctx` and `_mcp_server` are gone, the transport arguments moved to
`streamable_http_app()`, `UnexpectedToolError` carries no text). The owner's rule is to fix our code and
never to lower another package.

Chemclaw3 is the only client of this fleet and pins `mcp>=1.2.0,<2` (its `pyproject.toml` at
`5d59eee0`), locked at 1.30.0 (re-read 2026-11-13). So the question is whether an mcp 2 server answers an
mcp 1 client, not whether the client moves.

Measured 2026-11-13 on mcp 2.3.0: after the migration `mypy --strict` over the workspace reports no error
that is not about the macOS-only `os.sched_getaffinity`; the suite passes; and a real mcp 1.30.0 client
in its own `uv` environment handshakes with a running `props` server over streamable HTTP with the
bearer, lists its tools, makes a good call, a refused call and an unknown-tool call, and meets a 401
without the bearer (`tests/test_mcp1_client_interop.py`).

## Options

1. **Hold mcp at 1.x** — no work; the dependency ages, and the 1.x line stops getting fixes.
2. **Move the fleet to mcp 2, keep Chemclaw3 on 1.x** — the wire is the MCP protocol; one test holds it.
3. **Move both** — a change in another repository, not needed while option 2 holds.

## Decision

Option 2. What changed in our code, by what the SDK changed:

- **Per-call guards stay on the tool manager, fail closed.** Caller binding, trace, sanitiser and counters
  still wrap `_tool_manager.call_tool`, but read the headers from the call's `Context`
  (`request_context.request`), and `connector_app` refuses to start if the manager is missing.
- **A refusal is restored.** A tool's `ValueError` now arrives as `UnexpectedToolError` with the text
  withheld; `refusal.caller_text` restores it, so a refusal still reaches the model and a fault still does not.
- **Upstream's own spans are removed** (they name the caller's tool and record an exception's text);
  `tracing.py` stays the one span source.
- **Large-call validation is hoisted in front of the manager** (upstream validates inside `Tool.run`, so
  a `FuncMetadata` subclass can no longer move it) and handed back so a call validates once.
- The session manager is wrapped at `asgi_app` (the entry the mount calls), the DNS-rebinding settings are
  passed to `streamable_http_app(transport_security=...)`, `schema_cache` is deleted (upstream no longer
  calls `jsonschema.validate` on the server side), and `httpx2` and `httpcore2`, the SDK's new client, join
  the banned modules.

## Consequences

- The fleet and Chemclaw3 run different SDK majors. A change in the wire the 2.x server speaks that a 1.x
  client cannot read turns the interop test red; a new 1.x release is not tested until Chemclaw3 locks it.
- Synchronous tool bodies now run in a worker thread (anyio), not on the loop; every server's async
  offloads stay as they are.
- `mcp>=2.3,<3`; a 3.x needs this record read again.

**Revisit when:** Chemclaw3 moves to mcp 2 (then the interop test becomes a same-major test), or the
interop test fails on a 1.x release Chemclaw3 locks.

## What keeps it true

- `tests/test_mcp1_client_interop.py::test_an_mcp1_client_handshakes_lists_calls_and_is_refused_like_chemclaw3_would`
- `packages/mcp_server_kit/tests/test_upstream_surface.py`
- `packages/mcp_server_kit/tests/test_connector_app.py`
