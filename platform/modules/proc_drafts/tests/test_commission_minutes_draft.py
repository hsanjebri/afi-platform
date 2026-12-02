"""The commission_minutes draft kind (#89): registered, blanks never invented, the « projet à valider » banner,
confidential readers only, and the one status change a proposed step accepts. Sample data is invented (« simulé »)."""
from datetime import UTC, datetime

import pytest

from modules.audit import contract as audit
from modules.proc_drafts import documents, service
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, KIND_READERS, REQUIRED_FIELDS, SYNTHESIS_READER_ROLES, Actor, DraftRejected,
    may_read,
)
from modules.proc_drafts.minutes import mark_proposed_step

KIND = "commission_minutes"
NOW = datetime(2030, 6, 20, 12, 0, tzinfo=UTC)
PERSON = Actor(id="u-officer", name="Nom Affichable Fictif")


@pytest.fixture
def s():
    return MemoryDraftStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    written: dict[str, audit.AuditEvent] = {}

    def record(event):
        audit.check_event(event)
        return written.setdefault(event.dedupe_key, event)

    monkeypatch.setattr(audit, "record", record)
    return written


def fields(**over):
    base = {"session_body": "evaluation", "held_on": "2030-06-18", "lot_ids": ["7.1"],
            "statements": [{"at": "00:01:10", "text": "La commission rend un avis favorable avec réserves."}],
            "proposed_steps": [{"lot_id": "7.1", "step": "evaluation_report", "on": "2030-06-17",
                                "evidence": "rapport remis le 17 juin 2030", "evidence_span": [10, 40],
                                "status": "proposed"}],
            "observations": ""}
    return base | over


def make(s, **over):
    return service.create_draft(KIND, "minutes:2030-06-18:7.1", "PV (simulé)", fields(**over), now=NOW, store=s)


def test_kind_registered():
    assert KIND in DRAFT_KINDS
    assert EDITABLE_FIELDS[KIND] == {"observations"}      # statements and dates are never reworded by hand
    assert {"statements", "proposed_steps", "held_on", "lot_ids", "session_body"} <= REQUIRED_FIELDS[KIND]


def test_blank_placeholders_not_invented(s):
    draft = make(s, statements=[], proposed_steps=[], session_body=None, held_on=None, lot_ids=[])
    text = documents.docx_text(documents.build_docx(draft))
    assert text.count(documents.BLANK) >= 5             # body, date, lots, present members, statements, signatures
    assert "Aucune date proposée." in text
    assert "None" not in text


def test_banner_projet_a_valider(s):
    draft = make(s)
    text = documents.docx_text(documents.build_docx(draft))
    assert documents.BANNER_PENDING in text
    assert "« La commission rend un avis favorable avec réserves. »" in text   # quoted as is
    assert "17/06/2030" in text and "proposée, en attente d'une personne" in text


def test_confidential_reader_only():
    assert KIND_READERS[KIND] == SYNTHESIS_READER_ROLES
    assert may_read(KIND, ["director_general"]) is True
    for role in ("finance", "technical", "evaluation_member", "legal_admin", "dalila_admin"):
        assert may_read(KIND, [role]) is False


def test_mark_proposed_step_only_changes_that_status(s):
    draft = make(s)
    done = mark_proposed_step(draft.id, 0, "confirmed", PERSON, NOW, s)
    assert done.fields["proposed_steps"][0]["status"] == "confirmed"
    assert done.fields["statements"] == draft.fields["statements"]
    assert done.version == draft.version + 1
    with pytest.raises(DraftRejected):                  # decided once
        mark_proposed_step(draft.id, 0, "rejected", PERSON, NOW, s)
    with pytest.raises(DraftRejected):                  # no such entry
        mark_proposed_step(draft.id, 1, "rejected", PERSON, NOW, s)


def test_mark_refused_on_a_decided_draft(s):
    draft = make(s)
    service.decide(draft.id, "discarded", PERSON, now=NOW, store=s)
    with pytest.raises(DraftRejected):
        mark_proposed_step(draft.id, 0, "confirmed", PERSON, NOW, s)
