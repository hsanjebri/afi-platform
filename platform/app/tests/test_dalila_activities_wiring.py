"""Wiring of the activity rules: routes through the real app, session actor, error mapping, store providers."""
import itertools
import os
from datetime import UTC, datetime

import pytest

from app.api import MODULES, app
from modules.audit import contract as audit
from modules.audit.contract import AuditWriteFailed
from modules.dalila_activities import service
from modules.dalila_activities.adapters import http as activities_http
from modules.dalila_activities.contract import (
    ACTION_ZONE_CONFIRMED, ExtractionRefused, ProposedRow, ZoneDocumentRef,
)
from modules.identity.testing import signed_in_client
from fastapi.testclient import TestClient

PAGE = "Les industries chimiques sont interdites dans la zone.\nLe textile est autorise sous reserve d'un avis."
Q_CHEM = "Les industries chimiques sont interdites dans la zone."
Q_TEXTILE = "Le textile est autorise sous reserve d'un avis."
_zones = itertools.count(9700)


class FakeDirectory:
    def __init__(self, zone):
        self.zone = zone

    def zone_exists(self, zone_code):
        return zone_code == self.zone

    def zone_documents(self, zone_code):
        return [ZoneDocumentRef(id=1, zone_code=self.zone, doc_type="cahier_charges", file_name="c.pdf")] \
            if zone_code == self.zone else []

    def all_documents(self):
        return self.zone_documents(self.zone)

    def lot_zone(self, lot_id):
        return self.zone if lot_id == 5 else None


@pytest.fixture
def zone(monkeypatch):
    service._reset_for_tests()
    code = next(_zones)
    doc = service.store().save_extraction(
        code, 1, "cahier.pdf", "a" * 64, [(1, "text_layer", PAGE)],
        [ProposedRow(kind="activity", activity_id="chemical", status="forbidden", page=1, quote=Q_CHEM)],
        datetime(2026, 1, 1, 9, 0, tzinfo=UTC))
    monkeypatch.setattr(service, "zone_directory", lambda: FakeDirectory(code))
    yield code, doc
    service._reset_for_tests()


def _admin(monkeypatch):
    return signed_in_client(app, monkeypatch, ["dalila_admin"])


def _confirm(client, code):
    fingerprint = client.get("/dalila/activities/zone", params={"zone_code": code}).json()["pending_fingerprint"]
    return client.post("/dalila/activities/zone/confirm", json={"zone_code": code, "expected_fingerprint": fingerprint})


def test_reviewer_sees_rows_labelled_a_valider_and_a_fingerprint(monkeypatch, zone):
    code, _ = zone
    client, _ = _admin(monkeypatch)
    body = client.get("/dalila/activities/zone", params={"zone_code": code}).json()
    assert body["label"] == "à valider" and body["pending_fingerprint"]
    assert [(r["label"], r["state"]) for r in body["rows"]] == [("à valider", "pending")]


def test_reader_reads_but_cannot_confirm_or_write(monkeypatch, zone):
    code, doc = zone
    client, _ = signed_in_client(app, monkeypatch, ["afi_agent"])
    assert client.get("/dalila/activities/zone", params={"zone_code": code}).status_code == 200
    assert client.get("/dalila/activities/check", params={"zone_code": code, "activity": "chimie"}).status_code == 200
    assert client.post("/dalila/activities/zone/confirm",
                       json={"zone_code": code, "expected_fingerprint": "x"}).status_code == 403
    assert client.post("/dalila/activities/rows/reject", json={"row_id": 1, "expected_version": 1}).status_code == 403
    assert service.store().active_confirmation(code) is None


def test_check_before_confirmation_is_not_confirmed(monkeypatch, zone):
    code, _ = zone
    client, _ = _admin(monkeypatch)
    body = client.get("/dalila/activities/check", params={"zone_code": code, "activity": "industrie chimique"}).json()
    assert (body["answer"], body["reason"]) == ("not_confirmed", "zone_not_confirmed")


def test_confirm_then_check_cites_the_clause_and_audits(monkeypatch, zone):
    code, _ = zone
    client, user = _admin(monkeypatch)
    done = _confirm(client, code)
    assert done.status_code == 200 and done.json()["confirmed_by_id"] == user.id
    body = client.get("/dalila/activities/check", params={"zone_code": code, "activity": "industrie chimique"}).json()
    assert body["answer"] == "forbidden" and body["citations"][0]["quote"] == Q_CHEM
    entries = [e for e in audit.list_events(f"zone:{code}", module="dalila_activities")
               if e.action == ACTION_ZONE_CONFIRMED]
    assert len(entries) == 1 and entries[0].validation is not None


def test_stale_fingerprint_is_409(monkeypatch, zone):
    code, _ = zone
    client, _ = _admin(monkeypatch)
    r = client.post("/dalila/activities/zone/confirm", json={"zone_code": code, "expected_fingerprint": "stale"})
    assert r.status_code == 409 and r.json()["detail"] == {"reason": "table_changed"}


def test_neighbour_check_without_source_is_undetermined(monkeypatch, zone):
    code, doc = zone
    client, _ = _admin(monkeypatch)
    adjacency = {"kind": "adjacency", "zone_code": code, "activity_id": "chemical", "status": "forbidden",
                 "other_activity_id": "textile_clothing", "quote": Q_CHEM, "page": 1, "document_id": doc.id}
    assert client.post("/dalila/activities/rows", json=adjacency).status_code == 200
    assert _confirm(client, code).status_code == 200
    body = client.get("/dalila/activities/neighbour-check",
                      params={"zone_code": code, "lot_id": 5, "activity": "industrie chimique"}).json()
    assert body["answer"] == "undetermined"


def test_actor_comes_from_the_session_not_the_body(monkeypatch, zone):
    code, doc = zone
    client, user = _admin(monkeypatch)
    row = {"kind": "activity", "zone_code": code, "activity_id": "textile_clothing", "status": "conditional",
           "condition": "sous reserve d'un avis", "quote": Q_TEXTILE, "page": 1, "document_id": doc.id}
    assert client.post("/dalila/activities/rows", json={**row, "actor": {"id": "x", "name": "y"}}).status_code == 422
    assert client.post("/dalila/activities/rows/reject",
                       json={"row_id": 1, "expected_version": 1, "actor": {"id": "x", "name": "y"}}).status_code == 422
    assert client.post("/dalila/activities/zone/confirm", json={
        "zone_code": code, "expected_fingerprint": "f", "actor": {"id": "x", "name": "y"}}).status_code == 422
    assert client.post("/dalila/activities/rows", json=row).status_code == 200
    added = [e for e in audit.list_events(module="dalila_activities", limit=500)
             if e.action == "dalila_activities.row.added" and e.details["zone_code"] == code]
    assert [e.actor for e in added] == [user.id]


def test_edit_actor_is_the_signed_in_user(monkeypatch, zone):
    code, _ = zone
    client, user = _admin(monkeypatch)
    seen = []
    monkeypatch.setattr(activities_http.contract, "reject_row",
                        lambda row_id, version, actor: seen.append(actor) or (_ for _ in ()).throw(ExtractionRefused("x")))
    client.post("/dalila/activities/rows/reject", json={"row_id": 1, "expected_version": 1})
    assert [(a.id, a.name) for a in seen] == [(user.id, user.display_name)]


def test_edit_builds_changes_only_from_sent_fields(monkeypatch, zone):
    code, doc = zone
    client, _ = _admin(monkeypatch)
    row = client.post("/dalila/activities/rows", json={
        "kind": "activity", "zone_code": code, "activity_id": "textile_clothing", "status": "conditional",
        "condition": "sous reserve d'un avis", "quote": Q_TEXTILE, "page": 1, "document_id": doc.id}).json()
    # a field the client omitted is never cleared
    r = client.post("/dalila/activities/rows/edit", json={
        "row_id": row["id"], "expected_version": row["version"], "changes": {"page": 1}})
    assert r.status_code == 200 and r.json()["condition"] == "sous reserve d'un avis"
    # an explicit null clears it (with the status change that allows it)
    again = client.post("/dalila/activities/rows/edit", json={
        "row_id": row["id"], "expected_version": r.json()["version"],
        "changes": {"status": "allowed", "condition": None}})
    assert again.status_code == 200 and again.json()["condition"] is None and again.json()["status"] == "allowed"
    # an unknown change field is refused
    assert client.post("/dalila/activities/rows/edit", json={
        "row_id": row["id"], "expected_version": 9, "changes": {"kind": "adjacency"}}).status_code == 422


def test_errors_map_to_statuses_with_reason_codes_and_no_text(monkeypatch, zone):
    code, doc = zone
    client, _ = _admin(monkeypatch)
    r = client.get("/dalila/activities/zone", params={"zone_code": code + 1})
    assert (r.status_code, r.json()["detail"]) == (404, {"reason": "zone_not_found"})
    r = client.post("/dalila/activities/rows/reject", json={"row_id": 999, "expected_version": 1})
    assert (r.status_code, r.json()["detail"]) == (404, {"reason": "row_not_found"})
    bad = {"kind": "activity", "zone_code": code, "activity_id": "chemical", "status": "forbidden",
           "quote": "citation inventee absente du texte", "page": 1, "document_id": doc.id}
    r = client.post("/dalila/activities/rows", json=bad)
    assert (r.status_code, r.json()["detail"]) == (409, {"reason": "quote_not_on_page"})
    r = client.get("/dalila/activities/check", params={"zone_code": code, "activity": "   "})
    assert (r.status_code, r.json()["detail"]) == (422, {"reason": "invalid_request"})
    r = client.post("/dalila/activities/rows", json={**bad, "quote": "court"})
    assert r.status_code == 422 and "court" not in r.text  # the validation error does not echo the quote


@pytest.mark.parametrize(("exc", "status", "detail"), [
    (ExtractionRefused("documents_dir_unset"), 409, {"reason": "documents_dir_unset"}),
    (AuditWriteFailed("act", "secret", "key", "OperationalError"), 503, {"reason": "audit_unavailable"}),
    (ValueError("quote: texte du document"), 422, {"reason": "invalid_request"}),
])
def test_other_errors_map_without_text(monkeypatch, exc, status, detail):
    def boom(*args, **kwargs):
        raise exc

    monkeypatch.setattr(activities_http.contract, "get_zone_table", boom)
    client, _ = _admin(monkeypatch)
    r = client.get("/dalila/activities/zone", params={"zone_code": 1})
    assert (r.status_code, r.json()["detail"]) == (status, detail)
    assert "secret" not in r.text and "document" not in r.text.replace("documents_dir_unset", "")


def test_routes_need_a_session():
    client = TestClient(app)
    assert client.get("/dalila/activities/zone", params={"zone_code": 1}).status_code == 401
    assert client.post("/dalila/activities/rows/reject", json={"row_id": 1, "expected_version": 1}).status_code == 401


def test_health_route_lists_module():
    assert "dalila_activities" in MODULES
    body = TestClient(app).get("/health/dalila_activities").json()
    assert body["module"] == "dalila_activities" and body["status"] == "ok"


def test_suite_runs_the_module_on_the_memory_store():
    assert os.environ["DALILA_ACTIVITIES_STORE"] == "memory"
    assert type(service.store()).__name__ == "MemoryStore"


def test_db_store_is_built_on_the_modules_own_engine(monkeypatch):
    built = []
    marker = object()
    monkeypatch.setenv("DALILA_ACTIVITIES_STORE", "db")
    service._reset_for_tests()
    monkeypatch.setattr("modules.dalila_activities.adapters.sql.make_engine", lambda *a, **k: built.append(1) or marker)
    monkeypatch.setattr("modules.dalila_activities.adapters.sql.SqlStore", lambda engine: ("sql", engine))
    try:
        assert service.store() == ("sql", marker)
        assert service.store() == ("sql", marker) and built == [1]  # one engine, reused
    finally:
        monkeypatch.undo()
        service._reset_for_tests()


@pytest.fixture
def vocabulary_file(monkeypatch, tmp_path, zone):
    from modules.dalila_activities.settings import PACKAGED_CONFIG
    import yaml

    data = yaml.safe_load(PACKAGED_CONFIG.read_text(encoding="utf-8"))
    chemical = next(entry for entry in data["entries"] if entry["id"] == "chemical")
    textile = next(entry for entry in data["entries"] if entry["id"] == "textile_clothing")
    chemical["terms"].append("plasturgie fictive")
    path = tmp_path / "vocabulary.yaml"

    def write():
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    write()
    monkeypatch.setenv("DALILA_ACTIVITIES_CONFIG_FILE", str(path))
    service.get_settings.cache_clear()
    yield path, chemical, textile, write
    service.get_settings.cache_clear()


def test_http_vocabulary_change_stales_both_checks_and_zone_until_reconfirmed(monkeypatch, zone, vocabulary_file):
    code, doc = zone
    path, chemical, textile, write = vocabulary_file
    client, _ = _admin(monkeypatch)
    row = {"kind": "activity", "zone_code": code, "activity_id": "textile_clothing", "status": "allowed",
           "quote": Q_TEXTILE, "page": 1, "document_id": doc.id}
    assert client.post("/dalila/activities/rows", json=row).status_code == 200
    adjacency = {**row, "kind": "adjacency", "activity_id": "chemical", "other_activity_id": "textile_clothing",
                 "status": "forbidden", "quote": Q_CHEM}
    assert client.post("/dalila/activities/rows", json=adjacency).status_code == 200
    assert _confirm(client, code).status_code == 200
    params = {"zone_code": code, "activity": "plasturgie fictive"}
    before = client.get("/dalila/activities/check", params=params).json()
    assert before["answer"] == "forbidden" and before["citations"][0]["quote"] == Q_CHEM
    chemical["terms"].remove("plasturgie fictive")
    textile["terms"].append("plasturgie fictive")
    write()
    for route, query in [("check", params), ("neighbour-check", {**params, "lot_id": 5})]:
        result = client.get(f"/dalila/activities/{route}", params=query)
        assert result.status_code == 200
        body = result.json()
        assert (body["answer"], body["reason"], body["stale_because"]) == (
            "not_confirmed", "confirmation_stale", "vocabulary_changed")
        assert not body.get("citations") and not body.get("findings")
    table = client.get("/dalila/activities/zone", params={"zone_code": code}).json()
    assert table["confirmation_current"] is False
    assert table["pending_fingerprint"] != table["confirmation"]["fingerprint"]
    assert _confirm(client, code).status_code == 200
    after = client.get("/dalila/activities/check", params=params).json()
    assert after["answer"] == "allowed" and after["citations"][0]["quote"] == Q_TEXTILE


def test_http_invalid_vocabulary_fails_closed_without_echoing_content(monkeypatch, zone, vocabulary_file):
    code, _ = zone
    path, _, _, _ = vocabulary_file
    client, _ = _admin(monkeypatch)
    assert _confirm(client, code).status_code == 200
    path.write_text("secret-marker: [invalid\n", encoding="utf-8")
    response = client.get("/dalila/activities/check", params={"zone_code": code, "activity": "plasturgie fictive"})
    assert (response.status_code, response.json()["detail"]) == (422, {"reason": "invalid_request"})
    assert "secret-marker" not in response.text
