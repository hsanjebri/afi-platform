"""One request, one trace: the ids link every path, and no sentinel reaches a span, a metric, a log line or the recent-calls store."""
import io
import json
import logging
import threading
import time
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import app.worker as worker
from app.api import app
from kernel.events import Event, EventBus, decode_event
from kernel.telemetry import (
    MINTED_ID_PATTERN,
    capture,
    clear_recent_calls,
    configure_logging,
    current_request_id,
    operation_span,
    recent_calls,
    request_scope,
)
from kernel.telemetry.asgi import TelemetryMiddleware, fastapi_kwargs
from kernel.telemetry.testing import captured_telemetry, text_of_span
from modules.guards import contract as guards
from modules.identity.testing import signed_in_client
from modules.inference.protection import GuardRunner
from modules.proc_contracts import contract as contracts
from modules.proc_contracts import service as contracts_service
from modules.proc_contracts.contract import TenderLot

SENTINEL = "SENTINEL-7f3a"
CARRIED_ID = "cd" * 16  # a valid client-supplied X-Request-ID: it must never be adopted
CARRIED_TRACEPARENT_TRACE = "3" * 32


@worker.celery.task(name="test_request_trace.fail")
def _fail() -> None:
    raise ValueError(SENTINEL)


class _Repo:
    def __init__(self, lots: list[TenderLot]) -> None:
        self._lots = lots

    def list_lots(self) -> list[TenderLot]:
        return self._lots

    def list_plan(self) -> list:
        return []

    def list_locations(self) -> list:
        return []


def _hex(value: int) -> str:
    return format(value, "032x")


def _descends(spans, child, ancestor) -> bool:
    by_id = {s.context.span_id: s for s in spans}
    current = child
    while current is not None and current.parent is not None:
        if current.parent.span_id == ancestor.context.span_id:
            return True
        current = by_id.get(current.parent.span_id)
    return False


def _json_lines(buf: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


def test_one_request_one_trace_across_modules(monkeypatch):
    lot = TenderLot(id="106.1", n=106, lot_index=1, status="under_evaluation",
                    opening="2026-10-28T00:00:00", sent_for_evaluation="2026-11-17T00:00:00",
                    j120="2027-02-26T00:00:00")
    with captured_telemetry() as cap:
        buf = io.StringIO()
        configure_logging("api", stream=buf)
        clear_recent_calls()
        client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
        monkeypatch.setattr(contracts_service, "repository", lambda: _Repo([lot]))
        cap.clear()
        response = client.get("/tenders/106/risk", params={"n_runs": 100})
        assert response.status_code == 200
        request_id = response.headers["x-request-id"]
        assert MINTED_ID_PATTERN.fullmatch(request_id)

        spans = cap.spans()
        assert spans
        servers = [s for s in spans if s.kind.name == "SERVER"]
        assert [s.name for s in servers] == ["HTTP GET /tenders/{n}/risk"]
        server = servers[0]
        risk = [s for s in spans if s.name == "proc_or.tender_risk"]
        assert len(risk) == 1 and _descends(spans, risk[0], server)
        reads = [s for s in spans if s.name in ("proc_contracts.list_tenders", "proc_contracts.list_plan")]
        assert reads and all(_descends(spans, s, server) for s in reads)
        trace_id = _hex(server.context.trace_id)
        assert dict(server.attributes)["afi.request_id"] == request_id
        for span in [risk[0], *reads]:
            assert span.context.trace_id == server.context.trace_id

        http_lines = [line for line in _json_lines(buf) if line["logger"] == "afi.http"]
        assert len(http_lines) == 1
        assert http_lines[0]["request_id"] == request_id
        assert http_lines[0]["trace_id"] == trace_id

        calls = recent_calls("proc_or")
        assert calls
        assert calls[0].request_id == request_id
        assert calls[0].trace_id == trace_id


def _drive_event(transport_log: list[str], seen: dict) -> None:
    """Deliver the published envelope on another thread, as a consumer process would."""
    bus = EventBus()

    def good(event: Event) -> None:
        seen["request_id"] = current_request_id()
        seen["carrier"] = capture()

    def bad(event: Event) -> None:
        raise ValueError(SENTINEL)

    bus.subscribe("*", good)
    bus.subscribe("*", bad)
    event = decode_event(transport_log[0])
    thread = threading.Thread(target=lambda: seen.update(delivery=bus.deliver(event)))
    thread.start()
    thread.join(10)
    assert not thread.is_alive()


def test_event_published_in_request_keeps_trace():
    published: list[str] = []
    seen: dict = {}
    bus = EventBus()
    bus.use_transport(SimpleNamespace(send=published.append))
    with captured_telemetry() as cap:
        configure_logging("worker", stream=io.StringIO())
        with request_scope() as request_id, operation_span("publisher"):
            bus.publish(Event(name=f"{SENTINEL}.fact", payload={"v": SENTINEL}, source="proc_contracts"))
        assert len(published) == 1
        _drive_event(published, seen)
        spans = cap.spans()
        assert spans
        delivered = [s for s in spans if s.name == "event deliver"]
        assert len(delivered) == 1
        publisher_span = [s for s in spans if s.name == "publisher"][0]
        assert delivered[0].context.trace_id == publisher_span.context.trace_id
        assert delivered[0].parent is not None and delivered[0].parent.span_id == publisher_span.context.span_id
        assert dict(delivered[0].attributes)["afi.event"] == "unknown"
        assert dict(delivered[0].attributes)["afi.outcome"] == "error"
        assert seen["request_id"] == request_id
        assert seen["delivery"].failed == 1 and seen["delivery"].ok == 1
        assert all(SENTINEL not in text_of_span(s) for s in spans)


def _probe_app(trace: dict) -> FastAPI:
    local = FastAPI(**fastapi_kwargs())
    local.add_middleware(TelemetryMiddleware, service="api")
    runner = GuardRunner(1, 5.0, 5.0)
    trace["runner"] = runner
    transport: list[str] = []
    bus = EventBus()
    bus.use_transport(SimpleNamespace(send=transport.append))

    @local.api_route("/probe/{item}", methods=["GET", "POST"])
    async def probe(item: str, request: Request) -> dict:
        await request.body()
        return _work(item)

    def _work(item: str) -> dict:
        trace["request_id"] = current_request_id()
        try:
            contracts.list_tenders()  # patched below to raise the sentinel
        except ValueError:
            pass
        bus.publish(Event(name=f"{SENTINEL}.fact", payload={"v": SENTINEL}, source="proc_contracts"))
        trace["envelope"] = transport[0]
        _fail.apply(headers=capture())
        guards.payload_digest(SENTINEL)
        runner.run(lambda: guards.redact_personal_data(SENTINEL), call_deadline=time.monotonic() + 30)
        for name in ("uvicorn.error", "uvicorn", "celery.app.trace", "celery.worker"):
            try:
                raise ValueError(SENTINEL)
            except ValueError:
                logging.getLogger(name).error("third party %s", SENTINEL, exc_info=True)
        logging.getLogger("uvicorn.access").info('"%s" 200', SENTINEL)
        return {"ok": True}

    return local


def _raising(*_a, **_k):
    raise ValueError(SENTINEL)


def test_end_to_end_privacy(monkeypatch):
    monkeypatch.setattr(contracts_service, "list_tenders", _raising)
    trace: dict = {}
    seen: dict = {}
    with captured_telemetry() as cap:
        buf = io.StringIO()
        configure_logging("api", stream=buf)
        clear_recent_calls()
        local = _probe_app(trace)
        try:
            client = TestClient(local, base_url="https://testserver")
            headers = {
                "X-Request-ID": CARRIED_ID,
                "traceparent": f"00-{CARRIED_TRACEPARENT_TRACE}-{'4' * 16}-01",
                "Authorization": f"Bearer {SENTINEL}",
                "User-Agent": SENTINEL,
                "Referer": f"https://example.invalid/{SENTINEL}",
                "X-Custom": SENTINEL,
            }
            client.cookies.set("session", SENTINEL)
            response = client.post(f"/probe/{SENTINEL}", params={"q": SENTINEL}, json={"v": SENTINEL}, headers=headers)
            assert response.status_code == 200
        finally:
            trace["runner"].close()
        request_id = response.headers["x-request-id"]
        assert MINTED_ID_PATTERN.fullmatch(request_id) and request_id != CARRIED_ID
        assert trace["request_id"] == request_id

        _drive_event([trace["envelope"]], seen)
        spans = cap.spans()
        assert spans
        server = [s for s in spans if s.kind.name == "SERVER"]
        assert [s.name for s in server] == ["HTTP POST /probe/{item}"]
        trace_ids = {s.context.trace_id for s in spans}
        assert trace_ids == {server[0].context.trace_id}  # the carried traceparent is adopted
        names = {s.name for s in spans}
        assert {"event deliver", "task test_request_trace.fail", "guards.payload_digest",
                "guards.redact_personal_data", "proc_contracts.list_tenders"} <= names
        assert dict(server[0].attributes)["afi.request_id"] == request_id
        task = [s for s in spans if s.name == "task test_request_trace.fail"][0]
        assert dict(task.attributes)["afi.request_id"] == request_id
        assert dict(task.attributes)["afi.outcome"] == "error"
        assert seen["request_id"] == request_id

        calls = recent_calls()
        assert {c.operation for c in calls} >= {"list_tenders", "payload_digest", "redact_personal_data"}
        assert {c.request_id for c in calls} == {request_id}
        assert {c.trace_id for c in calls} == {_hex(server[0].context.trace_id)}
        assert [c for c in calls if c.operation == "list_tenders"][0].outcome == "error"

        lines = _json_lines(buf)
        assert lines
        third = [line for line in lines if line["logger"].split(".")[0] in ("uvicorn", "celery")]
        assert {line["logger"] for line in third} >= {"uvicorn.error", "uvicorn", "celery.app.trace"}
        assert all(line["message"] is None for line in third)
        assert not [line for line in lines if line["logger"] == "uvicorn.access"]
        http = [line for line in lines if line["logger"] == "afi.http"]
        assert len(http) == 1 and http[0]["request_id"] == request_id

        points = cap.points()
        assert points
        everything = [
            *(text_of_span(s) for s in spans),
            repr(points),
            buf.getvalue(),
            repr([c.model_dump() for c in calls]),
        ]
        for text in everything:
            assert SENTINEL not in text
            assert CARRIED_ID not in text  # the client's request id is never adopted or echoed
        assert ("afi.http.server.requests", {
            "http.request.method": "POST", "http.route": "/probe/{item}", "http.response.status_code": 200,
        }, 1) in points


def test_sentinel_method_never_recorded():
    local = FastAPI(**fastapi_kwargs())
    local.add_middleware(TelemetryMiddleware, service="api")
    with captured_telemetry() as cap:
        buf = io.StringIO()
        configure_logging("api", stream=buf)
        client = TestClient(local)
        response = client.request("SENTINEL-7F3A", f"/{SENTINEL}?q={SENTINEL}")
        assert response.status_code in (404, 405)
        spans = cap.spans()
        assert spans and cap.points() and buf.getvalue()
        assert [s.name for s in spans] == ["HTTP OTHER unmatched"]
        for text in (*(text_of_span(s) for s in spans), repr(cap.points()), buf.getvalue()):
            assert SENTINEL not in text and "SENTINEL-7F3A" not in text
