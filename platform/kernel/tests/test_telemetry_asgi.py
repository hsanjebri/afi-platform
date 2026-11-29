import asyncio
import json
import logging
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kernel.telemetry import asgi
from kernel.telemetry.asgi import TelemetryMiddleware
from kernel.telemetry.logs import JsonFormatter
from kernel.telemetry.testing import captured_telemetry, text_of_span

SENTINEL = "SENTINEL-request-0001"
HEX32 = re.compile(r"^[0-9a-f]{32}$")


class Boom(Exception):
    pass


def make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/items/{item_id}")
    def item(item_id: str) -> dict:
        return {"ok": True}

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/health/{name}")
    def health_name(name: str) -> dict:
        return {"ok": True}

    @app.get("/boom")
    def boom() -> dict:
        raise Boom("SENTINEL-exception-text")

    app.add_middleware(TelemetryMiddleware, service="test")
    return app


class LineCatcher(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.setFormatter(JsonFormatter())
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


@pytest.fixture
def lines():
    catcher = LineCatcher()
    logger = logging.getLogger("afi.http")
    old = logger.level
    logger.addHandler(catcher)
    logger.setLevel(logging.DEBUG)
    yield catcher.lines
    logger.removeHandler(catcher)
    logger.setLevel(old)


def everything(cap, lines) -> str:
    return "\n".join([text_of_span(s) for s in cap.spans()] + [repr(cap.points())] + lines)


def test_client_request_id_ignored(lines):
    with captured_telemetry() as cap:
        response = TestClient(make_app()).get("/items/abc", headers={"X-Request-ID": SENTINEL})
        returned = response.headers["x-request-id"]
        assert HEX32.match(returned) and returned != SENTINEL
        valid = "a" * 32
        other = TestClient(make_app()).get("/items/abc", headers={"X-Request-ID": valid})
        assert other.headers["x-request-id"] != valid
        assert SENTINEL not in everything(cap, lines)
        assert valid not in everything(cap, lines)
        span = cap.spans()[0]
        assert span.attributes["afi.request_id"] == returned


def test_incoming_traceparent_becomes_parent():
    trace_id, span_id = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
    with captured_telemetry() as cap:
        TestClient(make_app()).get("/items/abc", headers={"traceparent": f"00-{trace_id}-{span_id}-01"})
        TestClient(make_app()).get("/items/abc", headers={"traceparent": "00-" + "Z" * 32 + "-" + span_id + "-01"})
        good, bad = cap.spans()
        assert format(good.context.trace_id, "032x") == trace_id
        assert format(good.parent.span_id, "016x") == span_id
        assert bad.parent is None
        assert format(bad.context.trace_id, "032x") != "Z" * 32


def test_server_span_has_no_path_query_or_header_text(lines):
    with captured_telemetry() as cap:
        TestClient(make_app()).get(
            "/items/SENTINEL-path?q=SENTINEL-query", headers={"x-secret": "SENTINEL-header"}
        )
        span = cap.spans()[0]
        assert span.name == "HTTP GET /items/{item_id}"
        assert span.kind.name == "SERVER"
        assert dict(span.attributes)["http.route"] == "/items/{item_id}"
        assert "SENTINEL" not in everything(cap, lines)


def test_unmatched_route_label(lines):
    with captured_telemetry() as cap:
        response = TestClient(make_app()).get("/SENTINEL-nowhere?x=SENTINEL-q")
        assert response.status_code == 404
        assert cap.spans()[0].name == "HTTP GET unmatched"
        (_, attrs, _), *_ = [p for p in cap.points() if p[0] == "afi.http.server.requests"]
        assert attrs["http.route"] == "unmatched" and attrs["http.response.status_code"] == 404
        assert "SENTINEL" not in everything(cap, lines)


@pytest.mark.parametrize("method", ["PROPFIND", "SENTINELMETHOD"])
def test_method_bounded_everywhere(method, lines):
    with captured_telemetry() as cap:
        TestClient(make_app()).request(method, "/items/abc")
        span = cap.spans()[0]
        assert span.name == "HTTP OTHER /items/{item_id}"
        assert span.attributes["http.request.method"] == "OTHER"
        points = [p for p in cap.points() if p[0] == "afi.http.server.requests"]
        assert points and all(p[1]["http.request.method"] == "OTHER" for p in points)
        assert method not in everything(cap, lines)


def test_app_exception_gives_500_and_error_type(lines):
    with captured_telemetry() as cap:
        response = TestClient(make_app(), raise_server_exceptions=False).get("/boom")
        assert response.status_code == 500
        span = cap.spans()[0]
        assert span.attributes["http.response.status_code"] == 500
        assert span.attributes["afi.outcome"] == "error"
        assert span.status.status_code.name == "ERROR"
        assert "SENTINEL" not in everything(cap, lines)
    with captured_telemetry() as cap2:
        with pytest.raises(Boom):
            TestClient(make_app()).get("/boom")  # re-raised unchanged
        assert cap2.spans()[0].attributes["error.type"] == "Boom"


def test_health_access_line_is_debug(lines):
    with captured_telemetry():
        client = TestClient(make_app())
        for path in ("/health", "/health/anything"):
            client.get(path)
        client.get("/items/abc")
        levels = [json.loads(x)["level"] for x in lines]
        assert levels == ["DEBUG", "DEBUG", "INFO"]
        assert all(json.loads(x)["message"] == "request handled" for x in lines)


def test_non_http_scope_passes_through():
    seen = []

    async def inner(scope, receive, send):
        seen.append(scope["type"])

    with captured_telemetry() as cap:
        mw = TelemetryMiddleware(inner, service="test")
        asyncio.run(mw({"type": "lifespan"}, None, None))
        asyncio.run(mw({"type": "websocket"}, None, None))
        assert seen == ["lifespan", "websocket"]
        assert cap.spans() == ()
        assert cap.points() == []


def test_fastapi_kwargs_off_values():
    assert asgi.fastapi_kwargs()["telemetry"] == asgi.NATIVE_TELEMETRY_OFF
