from datetime import timedelta

import pytest

from modules.audit import contract as audit
from modules.dalila_learning import store
from modules.dalila_learning.contract import UnknownTerm, concept_for_zone, lookup, undo
from modules.dalila_learning.tests.learning_helpers import (
    TONIGHT, FakeProbe, feed, install_zones, night, typed,
)


@pytest.fixture(autouse=True)
def _zones(monkeypatch):
    install_zones(monkeypatch)


def learned(term: str = "lac2") -> None:
    feed(term, 3, 5)
    assert night(FakeProbe()).published == 1


def test_undo_withdraws_at_once():
    learned()
    decision = undo("lac2", by="chef de service")
    assert (decision.kind, decision.term, decision.concept_iri, decision.by) == (
        "withdrawn", "lac2", concept_for_zone(3), "chef de service")
    assert lookup("lac2") == []


def test_a_withdrawn_term_is_blocked_for_every_concept():
    learned()
    undo("lac2", by="chef de service")
    assert not any(typed("lac2", 4, f"later-{i}").stored for i in range(5))   # ignored, whatever the concept
    later = night(FakeProbe(), TONIGHT + timedelta(days=1))
    assert (later.published, later.staged) == (0, 0)
    assert lookup("lac2") == []


def test_new_evidence_for_a_blocked_term_is_ignored():
    learned()
    undo("lac2", by="chef de service")
    assert typed("lac2", 3, "fresh-1").stored is False
    assert store.store().counts(["lac2"])["lac2"].conversations == 5      # the five before the undo, none added


def test_undo_of_an_unknown_term_raises_unknown_term():
    with pytest.raises(UnknownTerm):
        undo("never-learned", by="chef de service")


def test_undo_twice_raises_unknown_term():
    learned()
    undo("lac2", by="chef de service")
    with pytest.raises(UnknownTerm):
        undo("lac2", by="chef de service")


def test_undo_needs_its_author():
    learned()
    with pytest.raises(ValueError):
        undo("lac2", by="  ")
    assert lookup("lac2") == [concept_for_zone(3)]


def test_undo_is_audited_with_its_author():
    learned("undoa")
    undo("undoa", by="chef de service")
    events = audit.list_events("synonym:undoa", module="dalila_learning")
    withdrawn = [e for e in events if e.action == "dalila_learning.synonym_withdrawn"]
    assert len(withdrawn) == 1 and withdrawn[0].actor == "chef de service" and withdrawn[0].actor_kind == "user"
    assert store.store().unaudited() == []


def test_undo_between_stage_and_promote_publishes_nothing():
    feed("lac2", 3, 5)
    feed("bardo2", 4, 5)
    seen = {}

    def veto(run_id):
        seen["decision"] = undo("lac2", by="chef de service")      # the term is staged, not yet understood

    report = night(FakeProbe(on_score=veto))
    assert report.published == 1
    assert lookup("lac2") == [] and lookup("bardo2") == [concept_for_zone(4)]
    assert store.store().synonyms["lac2"].state == "withdrawn"


def test_promote_re_reads_the_blocked_terms():
    feed("lac2", 3, 5)
    current = store.store()
    night(FakeProbe(on_score=lambda run: current.blocked.add("lac2")))   # a block that left no synonym row behind
    assert lookup("lac2") == []
