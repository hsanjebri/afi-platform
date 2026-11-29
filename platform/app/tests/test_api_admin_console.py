"""Admin console routes: super_admin only, status and level through HTTP, bounded errors."""
import logging
from datetime import UTC, datetime

import pytest

from app.api import app
from kernel.telemetry import clear_recent_calls
from kernel.telemetry import logs as logs_module
from kernel.telemetry.recent import ContractCall, record_call
from modules.identity.contract import ROLES
from modules.identity.testing import signed_in_client

def seed(module, *, ok=0, errors=0):
    for outcome, count in (("ok", ok), ("error", errors)):
        for index in range(count):
            record_call(ContractCall(module=module, operation=f"op_{index}", outcome=outcome,
                                     error_type="ValueError" if outcome == "error" else None,
                                     duration_ms=1.0, ended_at=datetime.now(UTC)))


ROUTES = [
    ("GET", "/admin/modules"),
    ("GET", "/admin/modules/proc_or"),
    ("PUT", "/admin/modules/proc_or/log-level"),
]


@pytest.fixture(autouse=True)
def _clean_state():
    clear_recent_calls()
    saved = dict(logs_module._level_overrides)
    names = [f"{ns}.proc_or" for ns in ("modules", "afi")]
    levels = {n: logging.getLogger(n).level for n in names}
    yield
    clear_recent_calls()
    logs_module._level_overrides.clear()
    logs_module._level_overrides.update(saved)
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)


def _call(client, method, path):
    return client.request(method, path, json={"level": "DEBUG"}) if method == "PUT" else client.request(method, path)


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_list_requires_session_401(method, path):
    from fastapi.testclient import TestClient
    assert _call(TestClient(app, base_url="https://testserver"), method, path).status_code == 401


@pytest.mark.parametrize("role", sorted(set(ROLES) - {"super_admin"}))
def test_non_super_admin_roles_403(monkeypatch, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    for method, path in ROUTES:
        assert _call(client, method, path).status_code == 403, (role, method, path)


def test_super_admin_200(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    seed("proc_or", ok=3, errors=3)
    listing = client.get("/admin/modules")
    assert listing.status_code == 200
    body = listing.json()
    assert body["scope"] == "api_process"
    assert body["rows"][0]["module"] == "proc_or" and body["rows"][0]["status"] == "failing"
    detail = client.get("/admin/modules/proc_or", params={"limit": 2}).json()
    assert len(detail["recent"]) == 2 and detail["row"]["calls"] == 6
    assert set(detail["recent"][0]) == {"module", "operation", "outcome", "error_type", "duration_ms",
                                        "ended_at", "request_id", "trace_id"}


def test_put_level_changes_effective_level(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    response = client.put("/admin/modules/proc_or/log-level", json={"level": "ERROR"})
    assert response.status_code == 200 and response.json()["log_level"] == "ERROR"
    assert logging.getLogger("modules.proc_or").level == logging.ERROR
    assert logging.getLogger("afi.proc_or").level == logging.ERROR


@pytest.mark.parametrize("level", ["CRITICAL", "debug", ""])
def test_put_invalid_level_422(monkeypatch, level):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    assert client.put("/admin/modules/proc_or/log-level", json={"level": level}).status_code == 422


def test_unknown_module_404(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    assert client.get("/admin/modules/nope").status_code == 404
    assert client.put("/admin/modules/nope/log-level", json={"level": "INFO"}).status_code == 404


@pytest.mark.parametrize("limit", [0, 201])
def test_limit_out_of_bounds_422(monkeypatch, limit):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    assert client.get("/admin/modules/proc_or", params={"limit": limit}).status_code == 422
