"""Fixtures for the Langfuse export tests (#20): a fake Langfuse server, settings, and direct meter rows."""
import json
from datetime import datetime, timezone

import sqlalchemy as sa

from kernel.config import Settings, TraceSettings
from modules.inference import trace_export
from modules.inference.tests.fake_http_server import FakeHTTPServer, Respond
from modules.inference.trace_transport import LangfuseTransport

PUBLIC_KEY = "pk-lf-fakekey-0000"
SECRET_KEY = "sk-lf-fakekey-1111"
NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)


class FakeLangfuse:
    """Records every ingestion batch. `fail_ids` are named as errors in a 207; `status` overrides the answer."""

    def __init__(self) -> None:
        self.batches: list[list[dict]] = []
        self.requests = []
        self.status = 207
        self.fail_event_ids: set[str] = set()
        self.server = FakeHTTPServer(self._handle)

    def _handle(self, request):
        self.requests.append(request)
        if self.status != 207:
            return Respond(self.status, body=b"{}")
        batch = request.json["batch"]
        self.batches.append(batch)
        ok = [{"id": e["id"], "status": 201} for e in batch if e["id"] not in self.fail_event_ids]
        bad = [{"id": e["id"], "status": 400, "message": "bad"} for e in batch if e["id"] in self.fail_event_ids]
        return Respond(207, body=json.dumps({"successes": ok, "errors": bad}).encode(),
                       headers=(("content-type", "application/json"),))

    def __enter__(self):
        self.server.__enter__()
        return self

    def __exit__(self, *exc):
        self.server.__exit__(*exc)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.port}"

    def transport(self, **kw) -> LangfuseTransport:
        from pydantic import SecretStr
        return LangfuseTransport(self.url, SecretStr(PUBLIC_KEY), SecretStr(SECRET_KEY), **kw)

    @property
    def events(self) -> list[dict]:
        return [e for batch in self.batches for e in batch]

    def generations(self) -> list[dict]:
        return [e["body"] for e in self.events if e["type"] == "generation-create"]


def enable(monkeypatch, host="http://127.0.0.1:1", **kw) -> TraceSettings:
    trace = TraceSettings(_env_file=None, enabled=True, host=host, public_key=PUBLIC_KEY, secret_key=SECRET_KEY, **kw)
    monkeypatch.setattr(trace_export, "get_settings", lambda: Settings(_env_file=None, trace=trace))
    monkeypatch.setattr(trace_export, "meter_counters", lambda: (0, 0))
    return trace


def add_call(engine, *, recorded_at=NOW, task="proc.legal_qa", outcome="ok", payload=None, created_at=None) -> int:
    """One meter row inserted directly; `payload` = (input, output, status) goes to trace_payloads."""
    with engine.begin() as conn:
        call_id = conn.execute(sa.text(
            "INSERT INTO inference.calls (recorded_at, trace_id, task, operation, priority, data_level, provider, "
            "model, outcome, attempt, input_tokens, output_tokens, latency_ms, cost_usd, fallback_used) "
            "VALUES (:at, :tid, :task, 'generate', 'live', 'internal', 'lunaroute', 'lunaroute.chat', :outcome, "
            "1, 10, 5, 100, 0.000525, false) RETURNING id"),
            {"at": recorded_at, "tid": "a" * 32, "task": task, "outcome": outcome}).scalar_one()
        if payload is not None:
            conn.execute(sa.text(
                "INSERT INTO inference.trace_payloads (call_id, input_text, output_text, text_status, created_at) "
                "VALUES (:id, :i, :o, :s, COALESCE(:c, now()))"),
                {"id": call_id, "i": payload[0], "o": payload[1], "s": payload[2], "c": created_at})
    return call_id


def delivered(engine) -> set[int]:
    with engine.connect() as conn:
        return set(conn.execute(sa.text("SELECT call_id FROM inference.trace_deliveries")).scalars())


def payload_ids(engine) -> set[int]:
    with engine.connect() as conn:
        return set(conn.execute(sa.text("SELECT call_id FROM inference.trace_payloads")).scalars())
