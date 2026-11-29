"""The nine-phase contract record over HTTP (#56): synthetic lots and invented amounts, memory store."""
import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import LOT, day, repo_with, signed_lot

URL = f"/lots/{LOT}/record/entries"


def iso(k: int) -> str:
    return day(k).isoformat()


def order_body(**kw):
    return {"kind": "service_order", "order": "start", "on": iso(-90), "confirmed": True} | kw


def statement_body(**kw):
    return {"kind": "payment_statement", "statement": "interim", "number": 1, "amount_excl_vat": "60000.000",
            "on": iso(-60), "confirmed": True} | kw


@pytest.fixture
def repo(monkeypatch):
    r = repo_with(signed_lot(), plan_link=3)
    monkeypatch.setattr(service, "repository", lambda: r)
    return r


def officer(monkeypatch):
    return signed_in_client(app, monkeypatch, ["procurement_officer"])


def test_officer_records_and_the_actor_is_the_session_user(monkeypatch, repo):
    client, user = officer(monkeypatch)
    r = client.post(URL, json=order_body(note="OS n°1"))
    assert r.status_code == 201
    body = r.json()
    assert body["entry"]["recorded_by"] == user.id and body["entry"]["label"] == "recorded"
    assert (body["phase"], body["n"], body["lot_label"]) == ("service_orders", 11, "Lot 1")
    assert [e["id"] for e in client.get(URL).json()] == [body["id"]]


def test_unconfirmed_entry_is_refused_and_nothing_is_written(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    assert client.post(URL, json=order_body(confirmed=False)).status_code == 422
    assert client.post(URL, json={k: v for k, v in order_body().items() if k != "confirmed"}).status_code == 422
    assert repo.list_entries() == []


def test_body_cannot_choose_the_actor_the_lot_or_the_label(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    for extra in ({"recorded_by": "someone"}, {"label": "simulé"}, {"lot_id": "99"}):
        assert client.post(URL, json=order_body(**extra)).status_code == 422, extra
    assert repo.list_entries() == []


def test_missing_or_unknown_kind_is_a_clear_422(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    no_kind = {k: v for k, v in order_body().items() if k != "kind"}
    r = client.post(URL, json=no_kind)
    assert r.status_code == 422 and r.json()["detail"][0]["type"] == "union_tag_not_found"
    r = client.post(URL, json=order_body(kind="payment"))
    assert r.status_code == 422 and r.json()["detail"][0]["type"] == "union_tag_invalid"


def test_amount_rules_over_http(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    assert client.post(URL, json=statement_body(amount_excl_vat="0")).status_code == 422
    assert client.post(URL, json=statement_body(amount_excl_vat="-5.000")).status_code == 422
    assert client.post(URL, json=statement_body(amount_excl_vat="10.0005")).status_code == 422   # R14
    assert client.post(URL, json=statement_body(amount_excl_vat="10.001")).status_code == 201


def test_domain_rules_surface_as_422_and_unknown_lot_too(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    assert client.post(URL, json=order_body(on=iso(+5))).status_code == 422               # future date (R3)
    assert client.post("/lots/99/record/entries", json=order_body()).status_code == 422   # unknown lot (R4)
    assert client.post(URL, json=order_body()).status_code == 201
    assert client.post(URL, json=order_body(on=iso(-80))).status_code == 422              # second start order (R11)


def test_json_store_is_read_only_409(monkeypatch):
    class OneLot(JsonRepository):
        def list_lots(self):
            return [signed_lot()]
    store = OneLot()
    monkeypatch.setattr(service, "repository", lambda: store)
    client, _ = officer(monkeypatch)
    assert client.post(URL, json=order_body()).status_code == 409


def test_record_read_returns_exact_figures(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    assert client.post(URL, json=order_body()).status_code == 201
    assert client.post(URL, json=statement_body(amount_excl_vat="60000.250")).status_code == 201
    assert client.post(URL, json={"kind": "amendment", "number": 1, "amount_delta": "5000.500", "days_delta": 30,
                                  "on": iso(-50), "confirmed": True}).status_code == 201
    r = client.get(f"/lots/{LOT}/record", params={"as_of": AS_OF.isoformat()})
    assert r.status_code == 200
    rec = r.json()
    assert rec["stage"] == "in_execution"
    assert (rec["original_amount"], rec["current_amount"], rec["total_paid"]) == ("100000.000", "105000.500",
                                                                                  "60000.250")
    assert (rec["contract_days"], rec["current_days"]) == (180, 210)
    assert [p["phase"] for p in rec["phases"]][:2] == ["planning", "bids"]
    assert rec["missing_phases"] == ["bids"] and rec["simulated"] is False
    assert (rec["plan_line"]["plan_n"], rec["plan_line"]["status"]) == (3, "confirmed")


def test_unknown_lot_record_is_404(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    assert client.get("/lots/99/record").status_code == 404


def test_correction_over_http_keeps_both_rows(monkeypatch, repo):
    client, _ = officer(monkeypatch)
    first = client.post(URL, json=statement_body(amount_excl_vat="1000.000")).json()
    r = client.post(URL, json=statement_body(amount_excl_vat="1500.000", correction=True, corrects=first["id"],
                                             note="montant saisi à tort"))
    assert r.status_code == 201
    rows = client.get(URL).json()
    assert [(x["id"], x["superseded_by"]) for x in rows] == [(first["id"], r.json()["id"]), (r.json()["id"], None)]
    assert client.get(f"/lots/{LOT}/record", params={"as_of": AS_OF.isoformat()}).json()["total_paid"] == "1500.000"


def test_only_the_officer_writes_and_only_steering_roles_read(monkeypatch, repo):
    for roles in (["director_general"], ["committee_secretariat"], ["finance"], ["technical"], ["evaluation_member"]):
        client, _ = signed_in_client(app, monkeypatch, roles)
        assert client.post(URL, json=order_body()).status_code == 403, roles
    assert repo.list_entries() == []
    for roles, status in ((["director_general"], 200), (["committee_secretariat"], 200),
                          (["evaluation_member"], 403), (["technical"], 403), (["finance"], 403)):
        client, _ = signed_in_client(app, monkeypatch, roles)
        assert client.get(f"/lots/{LOT}/record").status_code == status, roles
        assert client.get(URL).status_code == status, roles
