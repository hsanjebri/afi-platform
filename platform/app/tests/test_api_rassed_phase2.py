"""The phase 2 route: four charts, the committee solver kept apart, access by role, filters on the zone map only."""
from decimal import Decimal

from fastapi.testclient import TestClient

from app.api import app
from modules.identity.testing import signed_in_client
from modules.insights.tests.dashboard_helpers import AS_OF, lot, session_load
from modules.insights.tests.test_dashboard_committee_load import result
from modules.proc_contracts import contract as tenders
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_or import contract as proc_or

ROUTE = "/dashboard/rassed/phase-two"


def _client(monkeypatch, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    return client


def _setup(monkeypatch, lots=None):
    lots = lots if lots is not None else [
        lot(1, "opened", opening=-10, zone="Z1", governorate="تونس", location_status="validated"),
        lot(2, "signed", opening=-100, signature_date=-20, zone="Z2", governorate="بنزرت", location_status="proposed"),
        lot(3, "opened", opening=-10)]
    monkeypatch.setattr(service, "repository", lambda: InMemoryRepository(lots))
    # the location comes from the lot as built: the repository would replace it with the validated rows
    monkeypatch.setattr(tenders, "list_tenders", lambda *a, **kw: lots)
    monkeypatch.setattr(proc_or, "schedule", lambda request: result(
        [session_load("commission", 7, 5, 5), session_load("board", 14, 3, 1)]))


def test_reader_gets_four_charts_with_numbers(monkeypatch):
    _setup(monkeypatch)
    r = _client(monkeypatch, ["director_general"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["as_of"] == AS_OF.isoformat() and body["committee_load_status"] == "computed"
    load = body["committee_load"]
    assert [(p["kind"], p["used"], p["capacity"], p["full"]) for p in load["optimised"]] == [
        ("commission", 5, 5, True), ("board", 1, 3, False)]
    assert load["full_sessions"] == 1 and load["label"] == "simulé" and load["filters_apply"] is False
    bars = {bar["ref"]: bar for bar in body["penalties"]["bars"]}
    # S-03: 66 days late at 1/400 a day is 16.5 % of the contract, held at its own cap of 5 %
    assert (Decimal(bars["S-03"]["penalty_pct"]), Decimal(bars["S-03"]["uncapped_pct"]), Decimal(bars["S-03"]["cap_pct"]),
            bars["S-03"]["capped"]) == (Decimal("5"), Decimal("16.5"), Decimal("5"), True)
    # S-04: 27 days late stays under the cap of 5 %
    assert (Decimal(bars["S-04"]["penalty_pct"]), Decimal(bars["S-04"]["cap_pct"]), bars["S-04"]["capped"]) == (
        Decimal("2.7"), Decimal("5"), False)
    penalties = body["penalties"]
    assert penalties["label"] == "simulé" and penalties["basis"] == "sample"
    assert (penalties["contracts"], penalties["late_contracts"], penalties["not_computable"]) == (6, 4, 0)
    budget = body["budget"]
    assert (Decimal(budget["committed_total"]), Decimal(budget["paid_total"])) == (Decimal("5085000"), Decimal("3332000"))
    assert (Decimal(budget["points"][-1]["committed_cum"]), Decimal(budget["points"][-1]["paid_cum"])) == (
        Decimal("5085000"), Decimal("3332000"))
    zones = body["zones"]
    assert zones["basis"] == "tracking" and "label" not in zones and zones["unlocated"] == 1
    assert (zones["validated"], zones["proposed"]) == (1, 1)
    assert {g["governorate"]: g["lots"] for g in zones["governorates"]} == {"تونس": 1, "بنزرت": 1}


def test_restricted_role_gets_committee_load_none(monkeypatch):
    _setup(monkeypatch)

    def refuse(request):
        raise AssertionError("a restricted reader must not run the solver")
    monkeypatch.setattr(proc_or, "schedule", refuse)
    body = _client(monkeypatch, ["finance"]).get(ROUTE).json()
    assert body["committee_load"] is None and body["committee_load_status"] == "restricted"
    assert body["penalties"]["bars"] and body["budget"]["points"] and body["zones"]["governorates"]


def test_zone_filter_changes_only_the_zone_map(monkeypatch):
    _setup(monkeypatch)
    client = _client(monkeypatch, ["director_general"])
    plain = client.get(ROUTE).json()
    filtered = client.get(ROUTE, params={"zone": "Z1"}).json()
    assert filtered["penalties"] == plain["penalties"] and filtered["budget"] == plain["budget"]
    assert filtered["committee_load"] == plain["committee_load"]
    assert filtered["zones"]["applied"]["lots_selected"] == 1 and plain["zones"]["applied"]["lots_selected"] == 3


def test_unsolved_schedule_is_unavailable_through_the_route(monkeypatch):
    _setup(monkeypatch)
    monkeypatch.setattr(proc_or, "schedule", lambda request: result(
        [session_load("commission", 7, 5, 0)], status="UNKNOWN"))
    body = _client(monkeypatch, ["director_general"]).get(ROUTE).json()
    assert body["committee_load"] is None and body["committee_load_status"] == "unavailable"


def test_unauthenticated_is_401():
    assert TestClient(app, base_url="https://testserver").get(ROUTE).status_code == 401


def test_role_outside_read_tenders_is_403(monkeypatch):
    assert _client(monkeypatch, ["legal_admin"]).get(ROUTE).status_code == 403


def test_bad_month_is_422(monkeypatch):
    _setup(monkeypatch)
    client = _client(monkeypatch, ["director_general"])
    assert client.get(ROUTE, params={"start": "2026-13"}).status_code == 422
    assert client.get(ROUTE, params={"start": "2026-06", "end": "2026-03"}).status_code == 422
    assert client.get(ROUTE, params={"zone": "x" * 101}).status_code == 422


def test_phase_one_route_does_not_run_the_solver_for_the_charts(monkeypatch):
    """Phase 1 stays fast: loading it never calls the committee scheduler."""
    _setup(monkeypatch)
    calls = []
    monkeypatch.setattr(proc_or, "schedule", lambda request: calls.append(1) or result([]))
    assert _client(monkeypatch, ["director_general"]).get("/dashboard/rassed").status_code == 200
    assert calls == []
