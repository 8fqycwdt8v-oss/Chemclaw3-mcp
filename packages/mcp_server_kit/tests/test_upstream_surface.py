"""Every upstream shape this kit depends on, asserted in one place.

Private attributes the kit reads or wraps, and upstream behaviour it compensates for. Each
assertion names the first-party module that breaks if it fails. The kit's guards (caller binding,
the error sanitiser, counters, spans, the session ceiling) all sit on these names, and a guard
whose seam moved would otherwise be quietly off: `connector_app` refuses to start without the tool
manager, and these tests say what else to re-read.

**When one fails**, do not update the assertion and move on: read the module it names and decide
whether the dependency is still right.
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.mcpserver.tools import Tool, ToolManager
from mcp.server.mcpserver.utilities.func_metadata import FuncMetadata
from mcp.server.streamable_http import MCP_SESSION_ID_HEADER, StreamableHTTPServerTransport
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecurityMiddleware


def _probe() -> MCPServer:
    """A one-tool server, enough to exercise the tool manager and the handshake."""
    server = MCPServer("upstream-surface-probe")

    @server.tool()
    def echo(text: str) -> str:
        """Return what was passed in."""
        return text

    return server


def test_the_tool_manager_is_where_the_kit_wraps_every_call() -> None:
    """`app._tool_manager_of` and the four per-call wrappers replace `call_tool` on this object.

    The manager receives the call's `Context` as its third argument, which is where the wrappers
    read the request headers from; `MCPServer.call_tool` passes `convert_result=True`.
    """
    manager = _probe()._tool_manager
    assert isinstance(manager, ToolManager)
    assert callable(manager.get_tool)
    assert callable(manager.list_tools)
    parameters = list(inspect.signature(ToolManager.call_tool).parameters)
    assert parameters[:4] == ["self", "name", "arguments", "context"], (
        "ToolManager.call_tool changed its leading parameters; mcp_server_kit/app.py reads the "
        "context from position 2 and validation.py forwards name, arguments, context"
    )
    assert "convert_result" in parameters


async def test_a_call_without_a_context_still_runs_and_answers_a_structured_result() -> None:
    """`rpc.py` calls `MCPServer.call_tool` with no context and reads `structured_content`."""
    server = MCPServer("upstream-surface-structured")

    @server.tool()
    def numbers() -> dict[str, int]:
        """Two numbers."""
        return {"a": 1}

    answer: Any = await server.call_tool("numbers", {})
    assert answer.structured_content == {"a": 1}


async def test_a_tool_body_valueerror_arrives_as_an_unexpected_error_withholding_its_text() -> None:
    """The case `refusal.caller_text` exists for: the refusal's words are only on `__cause__`."""
    server = MCPServer("upstream-surface-refusal")

    @server.tool()
    def refuses() -> str:
        """Always refuses."""
        raise ValueError("unknown solvent 'unobtainium'")

    with pytest.raises(UnexpectedToolError) as raised:
        await server.call_tool("refuses", {})
    assert "unobtainium" not in str(raised.value), (
        "upstream now carries a tool's ValueError text in UnexpectedToolError; "
        "mcp_server_kit/refusal.py restores it and may now double it"
    )
    assert isinstance(raised.value.__cause__, ValueError)


async def test_an_unknown_tool_and_a_bad_argument_stay_plain_tool_errors() -> None:
    """`is_caller_safe` treats an unchained `ToolError`, or one chained to a ValueError, as safe."""
    server = _probe()
    with pytest.raises(ToolError) as unknown:
        await server.call_tool("nope", {})
    assert unknown.value.__cause__ is None
    assert not isinstance(unknown.value, UnexpectedToolError)
    with pytest.raises(ToolError) as invalid:
        await server.call_tool("echo", {"text": 3})
    assert isinstance(invalid.value.__cause__, ValueError)
    assert not isinstance(invalid.value, UnexpectedToolError)


def test_the_arguments_are_validated_through_the_tools_func_metadata() -> None:
    """`finite.py` replaces `arg_model`, and `validation.py` the whole `FuncMetadata`, per tool."""
    run = inspect.getsource(Tool.run)
    assert "self.fn_metadata.validate_arguments(" in run, (
        "Tool.run no longer validates through self.fn_metadata.validate_arguments; "
        "mcp_server_kit/validation.py's pre-validation hand-off and finite.py's argument model "
        "both rely on it"
    )
    assert {"arg_model", "output_schema"} <= set(FuncMetadata.model_fields)
    tool = _probe()._tool_manager.get_tool("echo")
    assert tool is not None
    tool.fn_metadata = tool.fn_metadata  # assignable, which is how both modules install theirs


def test_the_sdk_ships_its_own_spans_and_they_are_a_removable_middleware() -> None:
    """`app._drop_the_sdk_spans` removes upstream's OpenTelemetry middleware by class name.

    Its spans carry the caller's tool name and an exception's text, which `tracing.py`'s do not.
    """
    names = [type(m).__name__ for m in _probe().middleware]
    assert "OpenTelemetryMiddleware" in names, (
        "upstream no longer installs OpenTelemetryMiddleware by default (or renamed it); "
        "mcp_server_kit/app.py::_drop_the_sdk_spans needs re-reading"
    )


def test_the_revision_is_stamped_on_the_lowlevel_server() -> None:
    """`app._stamp_revision` assigns `_lowlevel_server.version`, which `MCPServer.version` reads."""
    server = _probe()
    server._lowlevel_server.version = "rev-123"
    assert server.version == "rev-123"


def test_the_session_manager_still_serves_through_asgi_app_and_the_two_attributes_it_reads() -> (
    None
):
    """`sessions.py` wraps `session_manager.asgi_app` and sets two attributes on the manager.

    The mounted app calls `session_manager.asgi_app`, not `handle_request`, so that is the entry to
    wrap. A session takes the idle timeout and ceiling from the manager when it is minted.
    """
    assert "self.session_manager.asgi_app(" in inspect.getsource(StreamableHTTPASGIApp.__call__), (
        "the mounted ASGI app no longer calls session_manager.asgi_app; "
        "mcp_server_kit/sessions.py wraps exactly that attribute"
    )
    source = inspect.getsource(StreamableHTTPSessionManager._admit_session)
    assert "idle_timeout=self.session_idle_timeout" in source, (
        "a new session no longer takes its idle timeout from the manager at mint; "
        "mcp_server_kit/sessions.py assigns session_idle_timeout after construction"
    )
    assert "self.max_sessions" in source, (
        "the manager no longer reads its own ceiling at mint; mcp_server_kit/sessions.py turns it "
        "off after construction so the kit's ceiling is the only one"
    )


def test_a_request_in_flight_suspends_the_sessions_idle_deadline() -> None:
    """Upstream holds a session open while any request on it is in flight, a GET stream included.

    Without it a four-hour CREST search would be reaped mid-stream with no error written.
    `test_sessions.py` drives it end to end.
    """
    source = inspect.getsource(StreamableHTTPServerTransport.handle_request)
    assert "self._requests_in_flight += 1" in source
    assert "self.idle_scope.deadline = math.inf" in source, (
        "the transport no longer suspends its idle deadline while a request is in flight; "
        "a long tool call can be reaped as idle again"
    )


def test_a_live_session_is_reachable_by_id_through_the_managers_instance_map() -> None:
    """The private names `sessions.py` reads a session through, and the header it starts from."""
    server = _probe()
    server.streamable_http_app()
    assert isinstance(server.session_manager._server_instances, dict)
    transport = StreamableHTTPServerTransport(mcp_session_id=None)
    assert hasattr(transport, "idle_scope")
    assert hasattr(transport, "is_terminated")
    assert callable(transport.terminate)
    assert MCP_SESSION_ID_HEADER == "mcp-session-id"


def test_a_session_is_minted_exactly_when_the_session_id_header_is_absent() -> None:
    """Upstream mints a session exactly when the session-id header is absent.

    `apply_session_ceiling` decides on the header alone, as `_handle_stateful_request` does. Read
    from source because the condition is what must not drift: minting on `initialize` instead would
    pass every behavioural test while the ceiling gated the wrong requests.
    """
    source = inspect.getsource(StreamableHTTPSessionManager._handle_stateful_request)
    assert "request_mcp_session_id = request.headers.get(MCP_SESSION_ID_HEADER)" in source
    assert "if request_mcp_session_id is None:" in source, (
        "upstream no longer decides to mint a session on the absence of the session-id header; "
        "`mcp_server_kit.sessions._would_mint_a_session` mirrors that branch and has to be "
        "re-derived from whatever replaced it"
    )
    admit = inspect.getsource(StreamableHTTPSessionManager._admit_session)
    assert "self._server_instances[session_id] = http_transport" in admit


def test_a_session_is_recorded_in_a_second_map_only_for_an_authenticated_scope_user() -> None:
    """Upstream records a session owner only for an authenticated requestor.

    `_drop_terminated_sessions` sweeps `_server_instances` but not `_session_owners`. That is sound
    only while `BearerAuthMiddleware` sets no authenticated requestor; if upstream records owners
    unconditionally, or the kit adopts upstream's bearer middleware, deleted sessions leak there.
    """
    source = inspect.getsource(StreamableHTTPSessionManager._admit_session)
    assert "if requestor is not None:" in source, (
        "upstream no longer guards `_session_owners` on an authenticated requestor; "
        "mcp_server_kit/sessions.py sweeps `_server_instances` only, on the grounds that the "
        "other map stays empty in this fleet"
    )
    assert "self._session_owners[session_id] = requestor" in source


def test_the_request_the_wrappers_read_headers_from_is_on_the_context() -> None:
    """`ServerRequestContext.request` is the HTTP request; a context outside a request raises."""
    from mcp.server.context import ServerRequestContext
    from mcp.server.mcpserver import Context

    assert "request" in {f for f in ServerRequestContext.__dataclass_fields__}, (
        "ServerRequestContext lost its `request`; app._request_headers and validation read it"
    )
    outside = Context(mcp_server=_probe())
    with pytest.raises(ValueError):
        outside.request_context  # noqa: B018 - the access is the assertion


def test_the_transport_guard_still_has_the_shape_rpc_calls() -> None:
    """`rpc.py` runs the guard `/mcp` runs: `validate_request(request, is_post=True)`."""
    assert {"request", "is_post"} <= set(
        inspect.signature(TransportSecurityMiddleware.validate_request).parameters
    ), "TransportSecurityMiddleware.validate_request changed; mcp_server_kit/rpc.py runs it"


def test_upstream_guards_loopback_by_default_and_not_a_wide_host() -> None:
    """Why `connector_app` passes its own settings: upstream's default is off for any other host."""
    loopback = _probe()
    loopback.streamable_http_app(host="127.0.0.1")
    assert loopback.session_manager.security_settings is not None
    wide = _probe()
    wide.streamable_http_app(host="0.0.0.0")
    assert wide.session_manager.security_settings is None
