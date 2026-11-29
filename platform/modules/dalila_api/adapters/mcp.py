"""MCP server for Dalila: three read/conversation tools, all behind the same `authorize` as REST.

No write tool exists: the API never awards, approves, signs, notifies or pays (BF18). The key is `DALILA_API_KEY`
on stdio, or the `Authorization: Bearer` header on HTTP; both go through `contract.authorize`, so the domain,
scope and rate rules and the rate bucket are the same as the REST routes.
"""
import os
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError

from modules.dalila_api import contract
from modules.dalila_api.contract import AccessRefusal
from modules.dalila_api.models import ConverseRequest, ResumeRequest

READ_ONLY = "Reads and converses only: no award, approval, signature, notification or payment (BF18)."


def _headers(ctx: Context | None) -> dict[str, str]:
    try:
        found = ctx.headers if ctx is not None else None
    except Exception:  # stdio, or no active request: no header, never an error
        return {}
    return {str(key).lower(): str(value) for key, value in (found or {}).items()}


def _key_from(ctx: Context | None) -> str | None:
    value = _headers(ctx).get("authorization", "")
    return value[7:].strip() if value.lower().startswith("bearer ") else None


def _origin_from(ctx: Context | None) -> str | None:
    return _headers(ctx).get("origin") or None


def build_server(*, api_key: str | None = None, origin: str | None = None) -> MCPServer:
    """The MCP server. `api_key`/`origin` are test and stdio conveniences; HTTP uses the request headers."""
    configured_key = api_key or os.environ.get("DALILA_API_KEY", "")

    def client(ctx: Context | None):
        try:
            return contract.authorize(configured_key or _key_from(ctx), origin or _origin_from(ctx))
        except AccessRefusal as refusal:
            raise ToolError(refusal.code) from None

    server = MCPServer(name="dalila", version="1.0.0", instructions=READ_ONLY)

    @server.tool(name="dalila_converse", description="One turn of Dalila's guided conversation. " + READ_ONLY)
    def dalila_converse(ctx: Context, device_id: str, text: str | None = None, choice: str | None = None,
                        conversation_id: str | None = None, language: str | None = None) -> dict[str, Any]:
        request = ConverseRequest(device_id=device_id, text=text, choice=choice,
                                  conversation_id=conversation_id, language=language)
        return contract.converse(client(ctx), request).model_dump(mode="json")

    @server.tool(name="dalila_resume", description="The current step of a kept conversation; never calls a model. "
                 + READ_ONLY)
    def dalila_resume(ctx: Context, device_id: str, conversation_id: str,
                      language: str | None = None) -> dict[str, Any]:
        request = ResumeRequest(device_id=device_id, conversation_id=conversation_id, language=language)
        return contract.resume(client(ctx), request).model_dump(mode="json")

    @server.tool(name="dalila_forget", description="Erase one of this integrator's conversations. " + READ_ONLY)
    def dalila_forget(ctx: Context, device_id: str, conversation_id: str) -> dict[str, Any]:
        contract.forget(client(ctx), device_id, conversation_id)
        return {"forgotten": True}

    _refuse_extra_arguments(server)
    return server


def _refuse_extra_arguments(server: MCPServer) -> None:
    """The MCP SDK drops unknown keys; this contract refuses them, as the REST bodies do (`extra="forbid"`).

    The SDK exposes no per-tool argument policy, so the generated argument model and its published schema are
    tightened in place before the server is handed out.
    """
    for tool in server._tool_manager.list_tools():  # no public accessor returns the registered Tool objects
        arg_model = tool.fn_metadata.arg_model
        arg_model.model_config["extra"] = "forbid"
        arg_model.model_rebuild(force=True)
        tool.parameters = {**tool.parameters, "additionalProperties": False}
