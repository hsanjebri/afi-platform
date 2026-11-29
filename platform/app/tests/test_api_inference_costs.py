"""GET /inference/costs: shape, `since`, access and Decimal serialisation (#23)."""
from datetime import UTC, datetime, timedelta

import pytest

from app.api import app
from kernel.config import InferenceSettings, Settings
from modules.identity.testing import signed_in_client
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.meter import AsyncMeter, MemorySink, MeterRow
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry

TASKS = [{"task": "proc.a", "operation": "generate", "priority": "live", "model": "m.paid"}]
T0 = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)


def _row(**kw):
    base = dict(trace_id="a" * 32, task="proc.a", operation="generate", priority="live", data_level="internal",
                provider="fake", model="m.paid", outcome="ok")
    return MeterRow(**{**base, **kw})


@pytest.fixture
def runtime_with_rows(tmp_path):
    path = write_registry(tmp_path, [fake_model("m.paid", price_in_per_mtok=3.0, price_out_per_mtok=15.0,
                                                to_confirm=False)], TASKS)
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
        limiter_redis_enabled=False))
    clock = [T0]
    sink = MemorySink(now=lambda: clock[0])
    rt = build_runtime(settings, adapters={"fake": FakeAdapter()}, meter=AsyncMeter(sink, flush_interval_s=0.05))
    sink.write([_row(input_tokens=1000, output_tokens=2000, cost_usd=0.033)])
    clock[0] = T0 + timedelta(hours=2)
    sink.write([_row(cost_usd=0.5), _row(outcome="busy", error_kind="busy", attempt=0)])
    with use_runtime(rt):
        yield rt
    shutdown(rt, timeout_s=0.5)


def _client(monkeypatch, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    return client


def test_returns_the_lines_with_decimals_as_strings(monkeypatch, runtime_with_rows):
    response = _client(monkeypatch, ["director_general"]).get("/inference/costs")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"lines", "total_usd", "generated_at", "since"}
    assert body["total_usd"] == "0.533000" and body["since"] is None
    line = body["lines"][0]
    assert line["task"] == "proc.a" and line["model"] == "m.paid"
    assert (line["calls"], line["busy"], line["failures"]) == (2, 1, 0)
    assert (line["tokens_in"], line["tokens_out"]) == (1000, 2000)
    assert line["cost_usd"] == "0.533000" and isinstance(line["cost_usd"], str)
    assert line["price_confirmed"] is True and line["price_note"] is None


def test_since_keeps_only_later_rows_and_includes_the_boundary(monkeypatch, runtime_with_rows):
    client = _client(monkeypatch, ["super_admin"])
    boundary = (T0 + timedelta(hours=2)).isoformat()
    body = client.get("/inference/costs", params={"since": boundary}).json()
    assert body["total_usd"] == "0.500000" and body["lines"][0]["calls"] == 1 and body["lines"][0]["busy"] == 1
    after = (T0 + timedelta(hours=2, microseconds=1)).isoformat()
    assert client.get("/inference/costs", params={"since": after}).json()["lines"] == []


def test_an_unparsable_since_is_refused(monkeypatch, runtime_with_rows):
    assert _client(monkeypatch, ["director_general"]).get("/inference/costs", params={"since": "hier"}
                                                          ).status_code == 422


def test_unauthenticated_is_refused(runtime_with_rows):
    from fastapi.testclient import TestClient

    assert TestClient(app).get("/inference/costs").status_code == 401


@pytest.mark.parametrize("role", ["procurement_officer", "finance", "dalila_admin", "afi_agent", "legal_admin"])
def test_other_roles_are_refused(monkeypatch, runtime_with_rows, role):
    assert _client(monkeypatch, [role]).get("/inference/costs").status_code == 403


def test_the_route_is_read_only(monkeypatch, runtime_with_rows):
    client = _client(monkeypatch, ["director_general"])
    assert client.post("/inference/costs").status_code == 405
    assert client.delete("/inference/costs").status_code == 405
