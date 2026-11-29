"""Integrity alerts over HTTP: the JSON shapes the web codes against, the two-role restriction (route and history),
synthetic values only, memory store."""
import logging
from datetime import timedelta

import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import integrity as integrity_module
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import Alert, IntegrityRun
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_rules.contract import IntegrityEvidence, IntegrityMember

ALERT_KEYS = {
    "id", "alert_key", "lot_id", "n", "milestone", "level", "due", "days_left", "rule_id", "kind", "rule_status",
    "source", "message", "audience", "flags", "legal_reference", "family", "evidence", "status", "first_raised_at",
    "last_seen_at", "resolved_at",
}
EVIDENCE_KEYS = {
    "signal", "threshold_name", "threshold_value", "compared_value", "category", "members", "estimate",
    "offer_source", "threshold_rule_id", "article", "version", "formula",
}
MEMBER_KEYS = {"ref", "ref_kind", "n", "amount"}
COVERAGE_KEYS = {"rule_id", "kind", "status", "evaluated", "signals", "not_evaluated"}
VIEW_KEYS = {"alerts", "coverage", "as_of"}


def integrity_alert() -> Alert:
    members = [IntegrityMember(ref=f"tender-{i}", ref_kind="plan_line", n=i, amount="100000") for i in (1, 2)]
    ev = IntegrityEvidence(
        signal="split_purchase", threshold_name="article_50_min", threshold_value="150000", compared_value="200000",
        category="works", members=members, threshold_rule_id="article_50_thresholds",
        formula="somme des lignes comparée au seuil")
    return Alert(lot_id="consultation-1234", n=7, lot_label="Plan, ligne 7", milestone="integrity_split_min",
                 due=AS_OF + timedelta(days=0), days_left=0, level="reminder", rule_id="integrity_split_purchase",
                 kind="recommendation", rule_status="to_confirm", source="proposition de l'équipe",
                 audience=["director_general"], message="Signal à examiner.", flags=["to_confirm"],
                 family="integrity", evidence=ev)


@pytest.fixture
def repo(monkeypatch):
    r = InMemoryRepository([lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100)])
    monkeypatch.setattr(service, "repository", lambda: r)
    with monkeypatch.context() as m:   # the sync stores what the builder returns
        m.setattr(integrity_module, "integrity_run", lambda as_of, repo: IntegrityRun(alerts=[integrity_alert()], coverage=[]))
        service.sync_alerts(AS_OF, r)
    return r


def ids(repo):
    rows = repo.list_stored_alerts()
    return ([a.id for a in rows if a.family == "integrity"][0], [a.id for a in rows if a.family == "deadline"][0])


def test_response_keys_match_plan(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    body = client.get("/alerts/integrity", params={"as_of": AS_OF.isoformat()}).json()
    assert set(body) == VIEW_KEYS
    assert body["alerts"], "the seeded integrity row is returned"
    row = body["alerts"][0]
    assert set(row) == ALERT_KEYS
    assert set(row["evidence"]) == EVIDENCE_KEYS
    assert all(set(m) == MEMBER_KEYS for m in row["evidence"]["members"])
    assert body["coverage"], "one coverage entry per rule"
    assert all(set(c) == COVERAGE_KEYS for c in body["coverage"])
    assert set(client.get("/alerts/stored").json()[0]) == ALERT_KEYS


def test_integrity_route_returns_alerts_with_evidence_and_coverage(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    body = client.get("/alerts/integrity", params={"as_of": AS_OF.isoformat()}).json()
    assert [(a["family"], a["milestone"], a["n"]) for a in body["alerts"]] == [("integrity", "integrity_split_min", 7)]
    assert body["alerts"][0]["evidence"]["compared_value"] == "200000"
    assert {c["rule_id"] for c in body["coverage"]} == {
        "integrity_split_purchase", "integrity_single_offer", "integrity_abnormally_low_offer"}
    officer, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    assert officer.get("/alerts/integrity").status_code == 200


def test_integrity_route_is_restricted(monkeypatch, repo):
    member, _ = signed_in_client(app, monkeypatch, ["evaluation_member"])
    assert member.get("/alerts/integrity").status_code == 403
    from fastapi.testclient import TestClient
    assert TestClient(app).get("/alerts/integrity").status_code == 401


def test_integrity_route_answers_503_without_detail_when_the_builder_fails(monkeypatch, repo, caplog):
    def boom(as_of, repo):
        raise RuntimeError("secret-detail")
    monkeypatch.setattr(integrity_module, "integrity_run", boom)
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    with caplog.at_level(logging.ERROR):
        r = client.get("/alerts/integrity")
    assert r.status_code == 503 and "secret-detail" not in r.text
    assert "secret-detail" not in caplog.text and "RuntimeError" in caplog.text


def test_history_of_integrity_alert_hidden_from_other_roles(monkeypatch, repo):
    integrity_id, deadline_id = ids(repo)
    member, _ = signed_in_client(app, monkeypatch, ["evaluation_member"])
    assert member.get(f"/alerts/{integrity_id}/history").status_code == 404
    assert member.get(f"/alerts/{deadline_id}/history").status_code == 200
    director, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert director.get(f"/alerts/{integrity_id}/history").status_code == 200
    assert director.get(f"/alerts/{deadline_id}/history").status_code == 200
    officer, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    assert officer.get(f"/alerts/{integrity_id}/history").status_code == 200
    assert officer.get("/alerts/99999/history").status_code == 404


def test_stored_alerts_return_no_integrity_row_and_ignore_family(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    for params in ({}, {"family": "integrity"}):
        body = client.get("/alerts/stored", params=params).json()
        assert body and {a["family"] for a in body} == {"deadline"}
