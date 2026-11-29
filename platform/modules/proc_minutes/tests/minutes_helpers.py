"""Shared fixtures of the proc_minutes tests. Everything here is invented and labelled « simulé »: lot 12 and the
sample transcript come from no AFI recording."""
import io
from datetime import UTC, date, datetime

import pytest
from docx import Document

from modules.audit import contract as audit
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import contract as drafts
from modules.proc_drafts.contract import Actor

HELD_ON = date(2026, 11, 26)
TODAY = date(2026, 11, 27)
NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
PERSON = Actor(id="u-officer", name="Nom Affichable Fictif")
LOT = "12"

# SAMPLE « simulé »: a WEBVTT excerpt of an invented commission session
SAMPLE = """WEBVTT

00:00:05.000 --> 00:00:09.000
Séance de la commission d'évaluation, exemple simulé.

00:01:10.000 --> 00:01:20.000
Le rapport d'évaluation du lot 12 a été remis le 25 novembre 2026.

00:02:30.000 --> 00:02:40.000
La commission rend un avis favorable avec réserves sur le lot 12.

00:03:00.000 --> 00:03:08.000
L'ouverture des plis du lot 12 a eu lieu le 01/09/2026.

00:04:00.000 --> 00:04:06.000
Prochaine séance le 15 décembre 2026.
"""


class FakeLifecycle:
    """Stands in for proc_contracts.record_event at the contract door: keeps what a person confirmed."""

    def __init__(self):
        self.events: list[contracts.LifecycleEvent] = []

    def record_event(self, event, **_kw):
        if not event.confirmed or not event.recorded_by.strip():
            raise contracts.EventRejected("confirmation humaine requise")
        self.events.append(event)
        return contracts.RecordedEvent(id=len(self.events), lot_id=event.lot_id, step=event.step, on=event.on,
                                       previous=None, recorded_by=event.recorded_by, recorded_at=NOW,
                                       correction=False, note=event.note, status_before="under_evaluation",
                                       status_after="evaluated")


@pytest.fixture
def world(monkeypatch):
    """Memory drafts store, an audit log that is kept, and a life cycle that records only what reaches record_event."""
    drafts.reset_memory_store_for_tests()
    life = FakeLifecycle()
    monkeypatch.setattr(contracts, "record_event", life.record_event)
    written: list[audit.AuditEvent] = []

    def record(event):
        audit.check_event(event)
        written.append(event)
        return event

    monkeypatch.setattr(audit, "record", record)
    return type("World", (), {"life": life, "audit": written})


def draft(lot_ids=(LOT,), transcript=SAMPLE, **kw):
    from modules.proc_minutes import contract
    return contract.draft_minutes_from_transcript(list(lot_ids), transcript, "evaluation", HELD_ON,
                                                  created_by=PERSON.id, today=kw.pop("today", TODAY), **kw)


def docx_text(data: bytes) -> str:
    """Header, paragraph and table text of a .docx."""
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.sections[0].header.paragraphs] + [p.text for p in doc.paragraphs]
    for table in doc.tables:
        parts += [cell.text for row in table.rows for cell in row.cells]
    return "\n".join(parts)
