"""The Rassed dashboard route: access, disclosure of risk, filters, and records with missing data."""
import json
from datetime import UTC, datetime
from time import perf_counter

import pytest

from app import access
from app.api import app
from modules.identity.testing import signed_in_client
from modules.insights.contract import RISK_READERS
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import STEPS, PlanItem, PlanLinkDecision
from modules.proc_contracts.tests.helpers import lot

ROUTE = "/dashboard/rassed"
RISK_KEYS = {"signature_p10", "signature_p50", "signature_p90"}
CONFIDENTIAL_KEYS = {"amount_tnd", "awardee", "object", "estimated_cost_kdt", "amount"}


def _client(monkeypatch, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    return client


def _use(monkeypatch, lots, plan=()):
    repo = InMemoryRepository(lots, plan)
    monkeypatch.setattr(service, "repository", lambda: repo)
    return repo


def _keys(value) -> set[str]:
    """Every key name found anywhere in a JSON value."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def _row(body: dict, lot_id: str) -> dict:
    return next(r for r in body["timeline"]["rows"] if r["lot_id"] == lot_id)


def test_planning_user_sees_risk(monkeypatch):
    r = _client(monkeypatch, ["procurement_officer"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["risk_access"] == "full"
    assert body["summary"]["lots"] == 21
    on_j120 = _row(body, "107")
    assert on_j120["days_left"] == 0 and on_j120["expired"] is False and on_j120["overrun_days"] == 0
    expired = _row(body, "108")
    assert expired["expired"] is True and expired["overrun_days"] == 3 and expired["band"] is None
    bands = [row["band"] for row in body["timeline"]["rows"] if row["band"]]
    assert bands and all(b["label"] == "simulé" for b in bands)
    assert body["simulation"]["seed"] == 42 and body["simulation"]["n_runs"] == 10000
    assert body["simulation"]["label"] == "simulé"
    assert body["summary"]["j120_expired"] == sum(row["expired"] for row in body["timeline"]["rows"])
    watch = body["watchlist"]["rows"]
    computed = [row for row in watch if row["risk_status"] == "computed"]
    assert computed and all(row["blocking_step"] in STEPS for row in computed)
    assert all(row["blocking_step"] is None for row in watch if row["risk_status"] == "expired")


def test_non_planning_reader_gets_no_risk_field(monkeypatch):
    full = _client(monkeypatch, ["procurement_officer"]).get(ROUTE).json()
    r = _client(monkeypatch, ["evaluation_member"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["risk_access"] == "restricted" and body["simulation"] is None
    assert body["summary"]["risk_not_computed"] is None
    assert body["timeline"]["rows"] and all(row["band"] is None and row["risk"] is None
                                            for row in body["timeline"]["rows"])
    assert body["watchlist"]["rows"] and all(row["blocking_step"] is None for row in body["watchlist"]["rows"])
    assert not RISK_KEYS & _keys(body)
    ids = [(row["lot_id"], row["opening"], row["j120"]) for row in body["timeline"]["rows"]]
    assert ids == [(row["lot_id"], row["opening"], row["j120"]) for row in full["timeline"]["rows"]]


def test_risk_readers_equal_planning_policy():
    assert RISK_READERS == access.PLANNING


def test_lots_without_dates_do_not_break_the_route(monkeypatch):
    _use(monkeypatch, [
        lot(1, "opened", opening=-30),
        lot(2, "under_evaluation", opening=-60, sent_for_evaluation=-40),
        lot(3, "opened", opening=-130),                       # J120 = -9: expired, overrun 9
        lot(4, "published", tuneps_insertion=-20),            # no opening, no J120
        lot(5, "under_evaluation"),                           # no dates at all
    ])
    r = _client(monkeypatch, ["procurement_officer"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert _row(body, "1")["band"] is not None and _row(body, "2")["band"] is not None
    expired = _row(body, "3")
    assert expired["expired"] and expired["overrun_days"] == 9 and expired["band"] is None
    for part in (body["timeline"], body["watchlist"]):
        assert sorted(u["lot_id"] for u in part["undated"]) == ["4", "5"]
        assert all(u["reason"] == "missing_dates" for u in part["undated"])
    assert body["summary"]["missing_dates"] == 2 and body["summary"]["risk_not_computed"] == 2


def test_response_carries_no_confidential_field(monkeypatch):
    body = _client(monkeypatch, ["director_general"]).get(ROUTE).json()
    assert not CONFIDENTIAL_KEYS & _keys(body)
    assert "estimated_cost_kdt" not in json.dumps(body)


def test_empty_portfolio_through_the_route(monkeypatch):
    _use(monkeypatch, [])
    r = _client(monkeypatch, ["procurement_officer"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["lots"] == 0 and body["filters"]["lots_total"] == 0
    assert body["timeline"]["rows"] == [] and body["timeline"]["heading"]["key"] == "timeline.empty"
    assert body["watchlist"]["rows"] == [] and body["watchlist"]["heading"]["key"] == "watchlist.empty"
    assert body["signed"]["heading"]["key"] == "signed.empty"
    assert body["durations"]["heading"]["key"] == "durations.empty"
    assert all(step["rows"] == [] and step["heading"]["key"] == "planGap.empty"
               for step in body["plan_gaps"]["steps"])


def test_period_with_no_lot_keeps_planned_line_through_the_route(monkeypatch):
    # two lots launched in March, one plan line published and notified in June: the June period selects no lot
    _use(monkeypatch,
         [lot(1, "opened", tuneps_insertion=-262, opening=-250), lot(2, "opened", tuneps_insertion=-255, opening=-245)],
         [PlanItem(id="tender-1", n=1, kind="tender", object="Plan line 1",
                   planned={"publish": "2026-06", "notify": "2026-06"})])
    r = _client(monkeypatch, ["procurement_officer"]).get(ROUTE, params={"start": "2026-06", "end": "2026-06"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["filters"]["lots_total"] == 2 and body["filters"]["lots_selected"] == 0
    assert body["summary"]["lots"] == 0
    assert body["timeline"]["rows"] == [] and body["watchlist"]["rows"] == []
    assert body["timeline"]["heading"]["key"] == "timeline.empty"
    assert all(step["rows"] == [] for step in body["plan_gaps"]["steps"])
    assert all(s["cases"] == 0 for s in body["durations"]["steps"])
    signed = body["signed"]
    assert [(m["month"], m["planned"], m["approved"], m["signed"]) for m in signed["months"]] == [("2026-06", 1, 0, 0)]
    assert signed["reference_month"] == "2026-06"
    assert signed["heading"]["key"] == "signed.noTrackedLots"
    assert signed["heading"]["params"]["plannedToDate"] == 1


def test_partial_records_do_not_break_the_route(monkeypatch):
    repo = _use(
        monkeypatch,
        [lot(1, "opened", opening=-30, nature="ordinary", tuneps_insertion=-40, plan_month=-45).model_copy(
            update={"j60": None, "j90": None, "j120_minus_45": None}),
         lot(2, "opened", opening=-20, tuneps_insertion=-30),   # no plan_month, no nature, no zone, no board date
         lot(3, "approved_waiting_signature", opening=-90, board_date=-5, nature="ordinary")],
        [PlanItem(id="tender-7", n=7, kind="tender", object="Plan line 7",
                  planned={"publish": "2026-01", "open_offers": None})])
    repo.add_plan_link(PlanLinkDecision(n=1, plan_n=7, decided_by="synthetic", decided_at=datetime.now(UTC)))
    r = _client(monkeypatch, ["procurement_officer"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    one = next(w for w in body["watchlist"]["rows"] if w["lot_id"] == "1")
    assert one["band"] == "unknown" and all(m["date"] is None for m in one["milestones"] if m["key"] != "j120")
    assert {row["lot_id"] for row in body["timeline"]["rows"]} == {"1", "2", "3"}
    open_offers = next(s for s in body["plan_gaps"]["steps"] if s["step"] == "open_offers")
    assert [(row["n"], row["reason"], row["planned_month"]) for row in open_offers["rows"]] == [
        (1, "no_planned_month", None)]
    launch = next(s for s in body["plan_gaps"]["steps"] if s["step"] == "launch")
    assert {row["n"] for row in launch["rows"]} == {1, 2, 3}
    assert next(row for row in launch["rows"] if row["n"] == 2)["reason"] == "no_planned_month"
    assert body["signed"]["approved_without_signature"] == 1
    assert {"value": "unset", "count": 1} in body["options"]["procedures"]
    assert {"value": "unset", "count": 3} in body["options"]["zones"]


def test_invalid_period_is_refused(monkeypatch):
    client = _client(monkeypatch, ["procurement_officer"])
    assert client.get(ROUTE, params={"start": "2026-13"}).status_code == 422
    assert client.get(ROUTE, params={"start": "2026-06", "end": "2026-03"}).status_code == 422
    assert client.get(ROUTE, params={"zone": "x" * 101}).status_code == 422


def test_procedure_unset_returns_the_lots_without_nature(monkeypatch):
    _use(monkeypatch, [lot(1, "opened", opening=-30, nature="ordinary"), lot(2, "opened", opening=-30),
                       lot(3, "opened", opening=-30)])
    client = _client(monkeypatch, ["procurement_officer"])
    body = client.get(ROUTE, params={"procedure": "unset"}).json()
    assert sorted(row["lot_id"] for row in body["timeline"]["rows"]) == ["2", "3"]
    assert body["summary"]["lots"] == 2 and body["filters"]["lots_total"] == 3
    assert client.get(ROUTE, params={"procedure": "no-such-value"}).json()["summary"]["lots"] == 0


def test_access_by_role_and_session(monkeypatch):
    assert _client(monkeypatch, ["legal_admin"]).get(ROUTE).status_code == 403
    from fastapi.testclient import TestClient
    assert TestClient(app, base_url="https://testserver").get(ROUTE).status_code == 401


def test_band_is_identical_with_and_without_a_filter(monkeypatch):
    _use(monkeypatch, [lot(1, "opened", opening=-30, sent_for_evaluation=-10), lot(2, "opened", opening=-50, nature="ordinary")])
    client = _client(monkeypatch, ["procurement_officer"])
    plain = _row(client.get(ROUTE).json(), "1")
    filtered = client.get(ROUTE, params={"procedure": "unset"}).json()
    assert [row["lot_id"] for row in filtered["timeline"]["rows"]] == ["1"]
    assert plain["band"] is not None and _row(filtered, "1")["band"] == plain["band"]


def test_dashboard_on_300_lots_is_fast(monkeypatch):
    _use(monkeypatch, [lot(n, "opened", opening=-(n % 100)) for n in range(1, 301)])
    client = _client(monkeypatch, ["procurement_officer"])
    started = perf_counter()
    r = client.get(ROUTE)
    assert r.status_code == 200, r.text
    assert perf_counter() - started < 20
    assert r.json()["summary"]["lots"] == 300


@pytest.mark.parametrize("role", ["procurement_officer", "evaluation_member"])
def test_the_route_is_read_only(monkeypatch, role):
    assert _client(monkeypatch, [role]).post(ROUTE).status_code in (404, 405)
