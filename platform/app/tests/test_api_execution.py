"""Penalties over HTTP (#58): exposure, recording a delivery, the penalty letter in the trust gate, roles."""
from decimal import Decimal

import pytest

from app.api import app
from modules.audit import service as audit_service
from modules.identity.testing import signed_in_client
from modules.proc_drafts import documents
from modules.proc_drafts import service as drafts_service
from modules.proc_execution import service as execution_service


@pytest.fixture(autouse=True)
def stores():
    for reset in (drafts_service._reset_memory_store, audit_service._reset_memory_store,
                  execution_service._reset_memory_store):
        reset()
    yield
    for reset in (drafts_service._reset_memory_store, audit_service._reset_memory_store,
                  execution_service._reset_memory_store):
        reset()


def test_exposure_and_lines_are_labelled_simulated(monkeypatch):
    finance, _ = signed_in_client(app, monkeypatch, ["finance"])
    e = finance.get("/execution/exposure").json()
    assert Decimal(e["total"]) == Decimal("102020") and e["label"] == "simulé"
    lines = finance.get("/execution/penalties").json()
    assert lines[0]["contract"]["ref"] == "S-04" and all(x["label"] == "simulé" for x in lines)


def test_technical_service_records_a_delivery(monkeypatch):
    technical, user = signed_in_client(app, monkeypatch, ["technical"])
    r = technical.post("/execution/contracts/S-04/deliveries", json={"delivered": "2026-11-12", "confirmed": True})
    assert r.status_code == 201
    assert (r.json()["days_late"], Decimal(r.json()["penalty"])) == (12, Decimal("30000"))
    history = technical.get("/execution/contracts/S-04/deliveries").json()
    assert [(h["delivered"], h["recorded_by"]) for h in history] == [("2026-11-12", user.id)]
    refused = technical.post("/execution/contracts/S-04/deliveries", json={"delivered": "2026-11-12",
                                                                          "confirmed": False})
    assert refused.status_code == 409
    assert technical.post("/execution/contracts/S-04/deliveries",
                          json={"delivered": "2026-11-12", "confirmed": True, "by": "x"}).status_code == 422
    assert technical.post("/execution/contracts/S-99/deliveries",
                          json={"delivered": "2026-11-12", "confirmed": True}).status_code == 404


def test_penalty_letter_waits_in_the_trust_gate(monkeypatch):
    officer, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    r = officer.post("/execution/contracts/S-03/penalty-letter")
    assert r.status_code == 201
    d = r.json()
    assert (d["kind"], d["status"], d["label"]) == ("penalty_letter", "pending", "projet à valider")
    text = documents.docx_text(officer.get(f"/drafts/{d['id']}/document").content)
    assert documents.BANNER_PENDING in text and "(plafonnée)" in text and "simulé" in text
    assert officer.post("/execution/contracts/S-02/penalty-letter").status_code == 409   # no delay
    assert officer.post("/execution/contracts/S-99/penalty-letter").status_code == 404


def test_formal_notice_waits_in_the_trust_gate(monkeypatch):
    officer, user = signed_in_client(app, monkeypatch, ["procurement_officer"])
    r = officer.post("/execution/contracts/S-05/formal-notice")
    assert r.status_code == 201
    d = r.json()
    assert (d["kind"], d["status"], d["label"], d["created_by"]) == ("formal_notice", "pending", "projet à valider",
                                                                     user.id)
    assert d["fields"]["projected_delay_days"] == 116 and Decimal(d["fields"]["exposure"]["penalty"]) == Decimal("4750")
    text = documents.docx_text(officer.get(f"/drafts/{d['id']}/document").content)
    assert text.count(documents.BANNER_PENDING) == 2
    assert "simulé" in text and "plafonnée" in text and "sera retenu" not in text
    assert officer.post("/execution/contracts/S-05/formal-notice").json()["id"] == d["id"]   # same facts, same draft
    assert [x["kind"] for x in officer.get("/drafts").json()].count("formal_notice") == 1
    refused = officer.post("/execution/contracts/S-02/formal-notice")
    assert refused.status_code == 409 and "courrier de pénalités" in refused.json()["detail"]
    assert officer.post("/execution/contracts/S-99/formal-notice").status_code == 404
    assert officer.get("/execution/contracts/S-05/formal-notice").status_code == 405   # a GET never creates one


def test_formal_notice_missing_data_is_a_question(monkeypatch):
    officer, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    c = next(c for c in execution_service.list_contracts() if c.ref == "S-05")
    monkeypatch.setattr(execution_service, "list_contracts",
                        lambda *a, **k: [c.model_copy(update={"physical_progress": None})])
    r = officer.post("/execution/contracts/S-05/formal-notice")
    assert r.status_code == 422 and "avancement" in r.json()["detail"]


def test_roles(monkeypatch):
    finance, _ = signed_in_client(app, monkeypatch, ["finance"])
    assert finance.post("/execution/contracts/S-04/deliveries",
                        json={"delivered": "2026-11-12", "confirmed": True}).status_code == 403
    assert finance.post("/execution/contracts/S-03/penalty-letter").status_code == 403
    assert finance.post("/execution/contracts/S-05/formal-notice").status_code == 403
    legal, _ = signed_in_client(app, monkeypatch, ["legal_admin"])
    assert legal.get("/execution/exposure").status_code == 200


def test_access_table_matches_the_module_roles():
    from app.access import DELIVERY_RECORDERS
    from modules.proc_execution.contract import RECORDER_ROLES
    assert DELIVERY_RECORDERS == RECORDER_ROLES


# --- execution analysis (#159) ----------------------------------------------------------------------------------
def test_analysis_of_the_jury_question(monkeypatch):
    finance, _ = signed_in_client(app, monkeypatch, ["finance"])
    r = finance.post("/execution/analysis", json={"physical_progress": 40, "time_consumed": 65})
    assert r.status_code == 200
    a = r.json()
    assert (a["gap_points"], a["progress_index"], a["projected_total_pct"]) == ("25.0", "0.62", "162.5")
    assert (a["status"], a["threshold_kind"]) == ("significant_delay", "interne")
    assert all(x["label"] == "recommandation" for x in a["recommendations"])


def test_analysis_refuses_out_of_range_with_a_question(monkeypatch):
    finance, _ = signed_in_client(app, monkeypatch, ["finance"])
    r = finance.post("/execution/analysis", json={"physical_progress": 140, "time_consumed": 65})
    assert r.status_code == 422 and "?" in r.json()["detail"]
    r = finance.post("/execution/analysis", json={"physical_progress": 40, "time_consumed": 65,
                                                  "duration_days": 100, "amount_excl_vat": 1000, "daily_rate": "x"})
    assert r.status_code == 422 and "taux" in r.json()["detail"]
    assert finance.post("/execution/analysis", json={"physical_progress": 40, "model_text": "x"}).status_code == 422


def test_analysis_of_a_sample_contract_is_simulated(monkeypatch):
    finance, _ = signed_in_client(app, monkeypatch, ["finance"])
    a = finance.get("/execution/contracts/S-06/analysis", params={"as_of": "2026-11-27"}).json()
    assert (a["contract_ref"], a["label"], a["suspended_days"], a["time_source"]) == ("S-06", "simulé", 5, "dates")
    assert finance.get("/execution/contracts/S-99/analysis").status_code == 404
