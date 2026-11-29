from datetime import timedelta

import pytest

from modules.audit import contract as audit
from modules.dalila_learning import store
from modules.dalila_learning.tests.learning_helpers import (
    TONIGHT,
    FakeProbe,
    feed,
    install_zones,
    night,
)


@pytest.fixture(autouse=True)
def _zones(monkeypatch):
    install_zones(monkeypatch)


def broken_audit(monkeypatch):
    def refuse(event):
        raise RuntimeError("audit store down: postgresql://user:secret@host/db")
    monkeypatch.setattr("modules.audit.contract.record", refuse)


def events(term: str):
    return audit.list_events(f"synonym:{term}", module="dalila_learning")


def test_a_publication_is_audited_with_its_evidence():
    feed("auda", 3, 5)
    night(FakeProbe())
    (event,) = events("auda")
    assert event.action == "dalila_learning.synonym_published" and event.actor_kind == "system"
    assert event.details == {"term": "auda", "concept_iri": "https://afi-platform.invalid/dalila/id/zone/3",
                             "conversations": 5, "dates": 2, "reason": "evidence"}
    assert store.store().unaudited() == []


def test_an_unaudited_decision_is_audited_on_any_date(monkeypatch):
    feed("audb", 3, 5)
    with monkeypatch.context() as broken:
        broken_audit(broken)
        night(FakeProbe())
    assert len(store.store().unaudited()) == 1 and events("audb") == []
    night(FakeProbe(), TONIGHT + timedelta(days=3))          # another date flushes the older decision
    assert len(events("audb")) == 1 and store.store().unaudited() == []


def test_a_completed_date_still_flushes_the_outbox(monkeypatch):
    feed("audc", 3, 5)
    with monkeypatch.context() as broken:
        broken_audit(broken)
        night(FakeProbe())
    assert night(FakeProbe()).state == "already_completed"
    assert len(events("audc")) == 1 and store.store().unaudited() == []


def test_a_crash_between_promotion_and_audit_keeps_the_evidence(monkeypatch, caplog):
    feed("audd", 3, 5)
    with monkeypatch.context() as broken:
        broken_audit(broken)
        report = night(FakeProbe())
    assert (report.state, report.published) == ("completed", 1)      # the promotion is kept
    assert "secret" not in caplog.text
    (decision,) = store.store().unaudited()
    assert decision.term == "audd"
    night(FakeProbe(), TONIGHT + timedelta(days=1))
    night(FakeProbe(), TONIGHT + timedelta(days=2))
    assert len(events("audd")) == 1                                   # audited once, never twice


def test_a_decision_already_in_the_trail_is_not_recorded_twice(monkeypatch):
    feed("aude", 3, 5)
    current = store.store()
    night(FakeProbe())
    (decision,) = current.decisions
    current.decisions[0] = decision.model_copy(update={"audited": False})    # the mark was lost after the record
    night(FakeProbe(), TONIGHT + timedelta(days=1))
    assert len(events("aude")) == 1 and current.unaudited() == []
