"""The path of a person on invented data: files in a folder, extraction, review and confirmation over HTTP, checks, audit.

Every file, zone and clause here is invented. The document records are written by the test (real extensions), not read
from the synthetic Dalila import, whose stored names have no extension.
"""
import json

import pytest

from app.api import app
from modules.audit import contract as audit
from modules.dalila_activities import service
from modules.dalila_activities.contract import ACTION_ZONE_CONFIRMED, ZoneDocumentRef
from modules.dalila_activities.tests.pdf_factory import make_pdf
from modules.identity.testing import signed_in_client

ZONE = 9811
CHEMICAL = "Les industries chimiques sont interdites dans la zone."
TEXTILE = "Le textile est autorise sous reserve d'un avis de l'agence."
PDF_PAGE_1 = f"{CHEMICAL}\n\n{TEXTILE}"
PDF_PAGE_2 = "Les abattoirs sont autorises dans la zone."
JPEG = b"\xff\xd8\xff\xe0" + b"invented scan bytes" * 4
SECOND_PDF_PAGE = "Les carrieres sont interdites dans la zone."


class WrittenDirectory:
    """Document records written by the test, with real extensions."""

    def __init__(self, refs):
        self.refs = refs

    def zone_exists(self, zone_code):
        return zone_code == ZONE

    def zone_documents(self, zone_code):
        return [r for r in self.refs if r.zone_code == zone_code]

    def all_documents(self):
        return list(self.refs)

    def lot_zone(self, lot_id):
        return None


def _ref(doc_id, name):
    return ZoneDocumentRef(id=doc_id, zone_code=ZONE, doc_type="cahier_charges", file_name=f"invented/zone/{name}")


@pytest.fixture
def folder(tmp_path, monkeypatch):
    (tmp_path / "spec.pdf").write_bytes(make_pdf([PDF_PAGE_1, PDF_PAGE_2]))
    (tmp_path / "scan.jpg").write_bytes(JPEG)
    (tmp_path / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0 invented word file")
    monkeypatch.setenv("DALILA_ACTIVITIES_STORE", "memory")
    monkeypatch.setenv("DALILA_ACTIVITIES_DOCUMENTS_DIR", str(tmp_path))
    service._reset_for_tests()
    directory = WrittenDirectory([_ref(1, "spec.pdf"), _ref(2, "scan.jpg"), _ref(3, "old.doc")])
    monkeypatch.setattr(service, "zone_directory", lambda: directory)
    yield tmp_path, directory
    service._reset_for_tests()


def _check(client, activity):
    response = client.get("/dalila/activities/check", params={"zone_code": ZONE, "activity": activity})
    assert response.status_code == 200
    return response.json()


def test_invented_documents_end_to_end(monkeypatch, folder):
    tmp_path, directory = folder
    client, reviewer = signed_in_client(app, monkeypatch, ["dalila_admin"])

    # extraction: PDF read, JPEG stored unread (no OCR engine ships), DOC refused
    report = service.extract_zone(ZONE)
    outcomes = {d.file_name.rsplit("/", 1)[1]: d for d in report.documents}
    assert {name: d.outcome for name, d in outcomes.items()} == {
        "spec.pdf": "read", "scan.jpg": "read", "old.doc": "unsupported_format"}
    assert (outcomes["spec.pdf"].pages, outcomes["spec.pdf"].unread_pages) == (2, 0)
    assert (outcomes["scan.jpg"].pages, outcomes["scan.jpg"].ocr_pages, outcomes["scan.jpg"].unread_pages) == (1, 0, 1)
    assert service.store().get_page(2, 1).source == "unread"

    # review: the proposed rows are « à valider » and quote their page
    table = client.get("/dalila/activities/zone", params={"zone_code": ZONE}).json()
    assert table["label"] == "à valider" and table["pending_fingerprint"]
    rows = table["rows"]
    assert {(r["activity_id"], r["status"]) for r in rows} >= {("chemical", "forbidden")}
    assert all(r["label"] == "à valider" and r["state"] == "pending" and r["document_id"] == 1 for r in rows)
    chemical = next(r for r in rows if r["activity_id"] == "chemical")
    assert chemical["page"] == 1 and chemical["quote"] == CHEMICAL
    assert all(r["quote"] in (PDF_PAGE_1, PDF_PAGE_2)[r["page"] - 1] for r in rows)
    assert table["unread_pages"] == 1

    # before confirmation the check does not answer from the rows
    before = _check(client, "industrie chimique")
    assert (before["answer"], before["reason"]) == ("not_confirmed", "zone_not_confirmed")
    assert before["citations"] == []

    # a person confirms, knowing a page is unread
    refused = client.post("/dalila/activities/zone/confirm",
                          json={"zone_code": ZONE, "expected_fingerprint": table["pending_fingerprint"]})
    assert refused.status_code == 409 and refused.json()["detail"]["reason"].startswith("incomplete:")
    done = client.post("/dalila/activities/zone/confirm", json={
        "zone_code": ZONE, "expected_fingerprint": table["pending_fingerprint"], "accept_incomplete": True})
    assert done.status_code == 200
    assert done.json()["confirmed_by_id"] == reviewer.id and done.json()["accepted_incomplete"] is True

    after = _check(client, "industrie chimique")
    assert after["answer"] == "forbidden"
    citation = after["citations"][0]
    assert (citation["quote"], citation["page"], citation["rule_kind"]) == (CHEMICAL, 1, "contractual")
    assert citation["file_name"] == "invented/zone/spec.pdf"
    assert _check(client, "textile")["answer"] == "conditional"

    # the audit entry names the reviewer as actor and validator, and holds no document text
    entries = [e for e in audit.list_events(f"zone:{ZONE}", module="dalila_activities")
               if e.action == ACTION_ZONE_CONFIRMED]
    assert len(entries) == 1
    entry = entries[0]
    assert entry.actor == reviewer.id and entry.validation is not None
    assert entry.validation.by == reviewer.id and entry.validation.decision == "confirmed"
    dumped = json.dumps(entry.model_dump(mode="json"), ensure_ascii=False)
    for text in (CHEMICAL, TEXTILE, PDF_PAGE_2, "chimiques", "textile est"):
        assert text not in dumped

    # reading a new document for the zone afterwards makes the confirmation stale
    (tmp_path / "addendum.pdf").write_bytes(make_pdf([SECOND_PDF_PAGE]))
    directory.refs.append(_ref(4, "addendum.pdf"))
    assert service.extract_zone(ZONE, document_id=4).documents[0].outcome == "read"
    stale = _check(client, "industrie chimique")
    assert (stale["answer"], stale["reason"], stale["stale_because"]) == (
        "not_confirmed", "confirmation_stale", "document_changed")
    assert stale["citations"] == []
