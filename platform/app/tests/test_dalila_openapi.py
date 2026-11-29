"""The public OpenAPI contract: Dalila's integrator routes only, with the refusal codes and the SSE content type.

The committed file is the contract the SDKs and the MCP server are built from. The last test is the drift guard:
the committed spec must equal the one the router produces today.
"""
import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SPEC_PATH = REPO_ROOT / "sdk" / "openapi" / "dalila-public.json"
SCRIPT = REPO_ROOT / "platform" / "scripts" / "export_dalila_openapi.py"


def load_export():
    spec = importlib.util.spec_from_file_location("export_dalila_openapi", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def committed() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def test_the_committed_spec_is_openapi_31_and_names_dalila():
    spec = committed()
    assert spec["openapi"] == "3.1.0"
    assert spec["info"]["title"] == "Dalila public API"


def test_the_bearer_scheme_is_described():
    scheme = committed()["components"]["securitySchemes"]["HTTPBearer"]
    assert scheme["type"] == "http" and scheme["scheme"] == "bearer"


def test_the_four_paths_and_their_refusals_are_described():
    paths = committed()["paths"]
    assert set(paths) == {
        "/v1/dalila/conversation", "/v1/dalila/conversation/resume",
        "/v1/dalila/conversation/{conversation_id}", "/v1/dalila/conversation/stream",
    }
    for path, operations in paths.items():
        for operation in operations.values():
            for code in ("401", "403", "422", "429"):
                assert code in operation["responses"], (path, code)
            assert operation["security"] == [{"HTTPBearer": []}]
    stream = paths["/v1/dalila/conversation/stream"]["post"]["responses"]["200"]
    assert "text/event-stream" in stream["content"]


def test_no_staff_path_leaks_into_the_public_contract():
    paths = committed()["paths"]
    assert all(path.startswith("/v1/dalila/") for path in paths)
    assert not any(path.startswith(("/tenders", "/alerts", "/auth", "/admin", "/audit", "/drafts"))
                   for path in paths)


def test_the_reply_schema_is_the_validated_one():
    schemas = committed()["components"]["schemas"]
    assert "conversation_id" in schemas["ConverseReply"]["properties"]
    assert "grounding_problems" in schemas["ConverseReply"]["properties"]


def test_the_committed_spec_is_not_stale():
    generated = load_export().render(load_export().generate())
    assert SPEC_PATH.read_text(encoding="utf-8") == generated, (
        "regenerate sdk/openapi/dalila-public.json with platform/scripts/export_dalila_openapi.py"
    )
