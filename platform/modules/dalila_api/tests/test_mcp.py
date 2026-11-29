"""The MCP server: three read-only tools, the same authorization and rate bucket as REST, no parallel write path."""
import asyncio

from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from kernel.ratelimit import MemoryLimiter
from modules.dalila_api import service
from modules.dalila_api.adapters import mcp
from modules.dalila_api.contract import AccessRefusal
from modules.dalila_api.tests.api_helpers import DEVICE, HOST, api_client, api_key, install_identity

START = 1_800_000_000 - (1_800_000_000 % 60)


class Clock:
    def __call__(self) -> float:
        return START


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    service._reset_for_tests()
    monkeypatch.delenv("DALILA_API_KEY", raising=False)
    yield
    service._reset_for_tests()


def run(server, name: str, arguments: dict):
    return asyncio.run(server.call_tool(name, arguments))


def test_tools_list_is_exactly_the_three_read_only_tools():
    tools = asyncio.run(mcp.build_server(api_key="dik_" + "a" * 12 + "_" + "s" * 43).list_tools())
    assert [tool.name for tool in tools] == ["dalila_converse", "dalila_resume", "dalila_forget"]
    for tool in tools:
        assert tool.input_schema.get("additionalProperties") is False
        assert "erases" in tool.description or "Erase" in tool.description or "converse" in tool.description.lower()


def test_a_valid_key_converses(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)
    server = mcp.build_server(api_key=api_key(client), origin=f"https://{HOST}")
    result = run(server, "dalila_converse", {"device_id": DEVICE, "text": "bonjour"})
    reply = result.structured_content
    assert reply["step"] == "governorate" and len(reply["conversation_id"]) == 32


def test_the_key_can_come_from_the_environment(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)
    monkeypatch.setenv("DALILA_API_KEY", api_key(client))
    result = run(mcp.build_server(origin=f"https://{HOST}"), "dalila_converse",
                 {"device_id": DEVICE, "text": "bonjour"})
    assert result.structured_content["step"] == "governorate"


def test_without_a_key_the_call_is_refused():
    with pytest.raises(ToolError) as caught:
        run(mcp.build_server(), "dalila_converse", {"device_id": DEVICE, "text": "bonjour"})
    assert "no_key" in str(caught.value)


def test_a_bad_key_is_refused_without_echoing_it(monkeypatch):
    install_identity(monkeypatch, api_client())
    key = "dik_" + "b" * 12 + "_" + "s" * 43
    with pytest.raises(ToolError) as caught:
        run(mcp.build_server(api_key=key), "dalila_converse", {"device_id": DEVICE, "text": "bonjour"})
    assert "bad_key" in str(caught.value) and key not in str(caught.value)


def test_a_revoked_key_is_refused(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)
    monkeypatch.setattr("modules.identity.contract.authenticate_api_key", _refuse_all)
    with pytest.raises(ToolError) as caught:
        run(mcp.build_server(api_key=api_key(client), origin=f"https://{HOST}"), "dalila_converse",
            {"device_id": DEVICE, "text": "bonjour"})
    assert "bad_key" in str(caught.value)


def _refuse_all(key, *, repo=None):
    from modules.identity.contract import NotAuthenticated
    raise NotAuthenticated("Clé d'intégrateur invalide.")


def test_a_wrong_origin_is_refused(monkeypatch):
    client = api_client(domains=("afi.tn",))
    install_identity(monkeypatch, client)
    server = mcp.build_server(api_key=api_key(client), origin="https://evil.example")
    with pytest.raises(ToolError) as caught:
        run(server, "dalila_converse", {"device_id": DEVICE, "text": "bonjour"})
    assert "wrong_domain" in str(caught.value)


def test_the_rate_bucket_is_shared_with_rest(monkeypatch):
    client = api_client(rate_per_minute=1)
    install_identity(monkeypatch, client)
    limiter = MemoryLimiter(Clock())
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    server = mcp.build_server(api_key=api_key(client), origin=f"https://{HOST}")
    assert run(server, "dalila_converse", {"device_id": DEVICE, "text": "bonjour"}).structured_content
    with pytest.raises(AccessRefusal) as caught:
        service.authorize(api_key(client), f"https://{HOST}")
    assert caught.value.code == "rate_limited"


def test_extra_arguments_are_refused(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)
    server = mcp.build_server(api_key=api_key(client), origin=f"https://{HOST}")
    with pytest.raises(ToolError) as caught:
        run(server, "dalila_converse", {"device_id": DEVICE, "text": "bonjour", "extra": 1})
    assert "Extra inputs are not permitted" in str(caught.value)


def test_the_http_header_carries_the_key():
    fake = SimpleNamespace(headers={"Authorization": "Bearer dik_" + "a" * 12 + "_" + "s" * 43,
                                    "Origin": f"https://{HOST}"})
    assert mcp._key_from(fake).startswith("dik_")
    assert mcp._origin_from(fake) == f"https://{HOST}"


def test_forget_returns_no_conversation_content(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)
    server = mcp.build_server(api_key=api_key(client), origin=f"https://{HOST}")
    result = run(server, "dalila_forget", {"device_id": DEVICE, "conversation_id": "a" * 32})
    assert result.structured_content == {"forgotten": True}


def test_the_command_rejects_an_unknown_transport():
    from modules.dalila_api import __main__ as command
    assert command.main(["mcp", "--transport", "carrier-pigeon"]) == 2
