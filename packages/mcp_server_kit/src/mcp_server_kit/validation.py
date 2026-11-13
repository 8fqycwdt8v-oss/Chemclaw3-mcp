"""Validate a large `tools/call`'s arguments in a worker thread, and bound a failure there.

Upstream's `Tool.run` validates on the event loop and formats a failure whole into its message
before `connector_app`'s sanitiser cuts it: a ~600 KB batch of empty items is 300,000 errors and a
47 MB string. `offload_large_argument_validation` wraps the tool manager's `call_tool`: when the MCP
request carrying the call is over `INLINE_VALIDATION_MAX_BYTES` or declares no length, the
arguments are validated in a worker thread first, a failure is raised as a `ToolError` holding
`refusal.validation_message`'s bounded text, and a success is handed to upstream so the call is
validated once. A smaller call runs upstream's validation itself.

The worker still holds the GIL through each pydantic call, so the loop stalls for the longest single
one, not for none. A `/rpc` call carries no MCP request: its route validated the body against the
contract model already, off the loop when large, and this validates it again inline.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.utilities.func_metadata import FuncMetadata
from pydantic import ValidationError

from mcp_server_kit.refusal import validation_message

__all__ = ["INLINE_VALIDATION_MAX_BYTES", "offload_large_argument_validation"]

#: Bodies up to this size are validated on the event loop, where it costs microseconds. A larger one
#: is validated in a worker thread: a hostile body is hundreds of thousands of validation errors,
#: seconds of work that would stall `/livez` if the loop did it.
INLINE_VALIDATION_MAX_BYTES = 65_536

#: The raw arguments a worker thread validated for this call, and what that produced. Upstream
#: validates inside `Tool.run`, synchronously; `_PrevalidatedMetadata` hands it this result when the
#: arguments are the very object that was validated, so a large valid call is validated once.
_PREVALIDATED: ContextVar[tuple[dict[str, Any], dict[str, Any]] | None] = ContextVar(
    "mcp_server_kit_prevalidated", default=None
)


def _carried_by_a_large_request(context: Any) -> bool:
    """Whether the MCP request serving this call is over `INLINE_VALIDATION_MAX_BYTES`.

    A request declaring no length (chunked) counts as large, since nothing says it is small. Outside
    an MCP request (a direct call, or `/rpc`, which passes no context) it is `False`.
    """
    try:
        request = context.request_context.request if context is not None else None
    except ValueError:  # a `Context` built outside a request
        return False
    headers = getattr(request, "headers", None)
    if headers is None:
        return False
    try:
        return int(headers.get("content-length", "")) > INLINE_VALIDATION_MAX_BYTES
    except ValueError:
        return True


def _validated(metadata: FuncMetadata, arguments: dict[str, Any]) -> dict[str, Any]:
    """Upstream's validation, for the worker thread; a failure leaves already bounded.

    Raises:
        ValueError: the arguments are invalid; the message is `validation_message`'s, built here so
            neither the validation nor its formatting runs on the event loop.
    """
    try:
        return metadata.validate_arguments(arguments)
    except ValidationError as exc:
        raise ValueError(validation_message(exc)) from None


class _PrevalidatedMetadata(FuncMetadata):
    """A tool's `FuncMetadata` that reuses the worker thread's validation of the same arguments."""

    def validate_arguments(self, arguments_to_validate: dict[str, Any]) -> dict[str, Any]:
        """The pre-validated kwargs when `arguments_to_validate` is the validated object."""
        held = _PREVALIDATED.get()
        if held is not None and held[0] is arguments_to_validate:
            return held[1]
        return super().validate_arguments(arguments_to_validate)


def offload_large_argument_validation(server: MCPServer) -> None:
    """Validate a large call's arguments in a worker thread, in front of upstream's own validation.

    Every field of each tool's `FuncMetadata` is copied into a `_PrevalidatedMetadata`, so the
    argument model `finite.refuse_non_finite_arguments` installed is the one validated, whichever
    ran first. The tool manager's `call_tool` is wrapped (innermost, below the sanitiser): a large
    call is validated off the loop and a failure is raised as the bounded refusal upstream would
    have raised for it (a `ToolError` chained from a `ValueError`).
    """
    manager: Any = server._tool_manager
    for tool in manager.list_tools():
        metadata = tool.fn_metadata
        tool.fn_metadata = _PrevalidatedMetadata.model_construct(
            **{name: getattr(metadata, name) for name in type(metadata).model_fields}
        )
    wrapped = manager.call_tool

    async def call_tool(
        name: str, arguments: dict[str, Any], context: Any = None, convert_result: bool = False
    ) -> Any:
        tool = manager.get_tool(name)
        if tool is None or not _carried_by_a_large_request(context):
            return await wrapped(name, arguments, context, convert_result=convert_result)
        try:
            kwargs = await asyncio.to_thread(_validated, tool.fn_metadata, arguments)
        except ValueError as exc:
            raise ToolError(f"Error executing tool {tool.name}: {exc}") from exc
        token = _PREVALIDATED.set((arguments, kwargs))
        try:
            return await wrapped(name, arguments, context, convert_result=convert_result)
        finally:
            _PREVALIDATED.reset(token)

    manager.call_tool = call_tool
