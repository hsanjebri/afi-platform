"""Undo through the contract: effect, audit, permanence, and the actor bounds."""
from datetime import date, datetime, timedelta, timezone

import pytest

from modules.audit import contract as audit
from modules.dalila_learning import contract, outbox, store as store_module
from modules.dalila_learning.store import Decision, NewRecord

CONCEPT = contract.ConceptRef(kind="zone", code=3)
OTHER = contract.ConceptRef(kind="governorate", code=7)
AT = datetime(2026, 11, 29, 3, 15, tzinfo=timezone.utc)


class Trail:
    def __init__(self):
        self.entries: dict[str, audit.AuditEvent] = {}
        self.fail = False

    def __call__(self, event):
        audit.check_event(event)
        if self.fail:
            raise RuntimeError("audit down")
        self.entries.setdefault(event.dedupe_key, event)
        return event


@pytest.fixture
def trail(monkeypatch):
    t = Trail()
    monkeypatch.setattr(audit, "record", t)
    monkeypatch.setattr(outbox, "flush", _flush_with(t))
    return t


def _flush_with(t):
    real = outbox.flush
    return lambda store, record=None: real(store, t)


@pytest.fixture(autouse=True)
def _fresh_store():
    store_module.reset()
    yield
    store_module.reset()


def _publish(term="tounes", concept=CONCEPT) -> int:
    learning = store_module.store()
    claim = learning.claim(date(2026, 11, 29), AT, timedelta(minutes=60))
    learning.stage(claim, [NewRecord(term, concept, 5, 2, "5/5")], [], [], "1/1")
    learning.settle(claim, True, 10, [])
    learning.release(claim)
    return learning.published()[term].id


def _stage_only(term="tounes") -> int:
    learning = store_module.store()
    claim = learning.claim(date(2026, 11, 29), AT, timedelta(minutes=60))
    learning.stage(claim, [NewRecord(term, CONCEPT, 5, 2, "5/5")], [], [], "1/1")
    return learning.live()[term].id


def test_undo_withdraws_and_lookup_drops_it_at_once(trail):
    sid = _publish()
    assert contract.published_synonyms() == {"tounes": CONCEPT}
    result = contract.undo(sid, by="sami", now=AT)
    assert result.status == "withdrawn" and result.withdrawn_by == "sami" and result.withdrawn_at == AT
    assert contract.published_synonyms() == {}


def test_undo_is_audited_with_the_actor(trail):
    sid = _publish()
    contract.undo(sid, by="  sami  ", now=AT)
    event = trail.entries[f"dalila_learning:withdrawn:{sid}"]
    assert (event.actor, event.actor_kind, event.action) == ("sami", "user", "dalila_learning.synonym.withdrawn")
    assert event.target == f"synonym:{sid}" and event.at == AT


def test_withdrawn_term_never_staged_again_for_any_concept(trail):
    sid = _publish()
    contract.undo(sid, by="sami")
    assert contract.record_evidence("tounes", OTHER, "b" * 32) is False
    assert contract.record_evidence("tounes", CONCEPT, "c" * 32) is False
    assert "tounes" in store_module.store().blocked_terms()


def test_unknown_id(trail):
    with pytest.raises(contract.SynonymNotFound):
        contract.undo(999, by="sami")


def test_staged_is_refused(trail):
    sid = _stage_only()
    with pytest.raises(contract.NotPublished):
        contract.undo(sid, by="sami")
    assert store_module.store().get(sid).status == "staged"


def test_rejected_is_refused(trail):
    learning = store_module.store()
    claim = learning.claim(date(2026, 11, 29), AT, timedelta(minutes=60))
    learning.stage(claim, [], [NewRecord("xyz", CONCEPT, 5, 2, "5/5", reason="label_collision")], [], "1/1")
    sid = learning.list_records("rejected", 1)[0].id
    with pytest.raises(contract.NotPublished):
        contract.undo(sid, by="sami")


def test_undo_twice_gives_one_audit_entry(trail):
    sid = _publish()
    first = contract.undo(sid, by="sami", now=AT)
    second = contract.undo(sid, by="other", now=AT + timedelta(hours=1))
    assert first.id == second.id and second.withdrawn_by == "sami"
    assert list(trail.entries) == [f"dalila_learning:withdrawn:{sid}"]


def test_audit_down_raises_pending_withdrawal_stands_and_a_later_flush_audits(trail):
    sid = _publish()
    trail.fail = True
    with pytest.raises(contract.AuditPending):
        contract.undo(sid, by="sami", now=AT)
    assert contract.published_synonyms() == {}
    assert trail.entries == {}
    trail.fail = False
    assert outbox.flush(store_module.store(), trail) == (1, 0)
    assert list(trail.entries) == [f"dalila_learning:withdrawn:{sid}"]


def test_repeat_call_after_audit_failure_audits_it(trail):
    sid = _publish()
    trail.fail = True
    with pytest.raises(contract.AuditPending):
        contract.undo(sid, by="sami", now=AT)
    trail.fail = False
    assert contract.undo(sid, by="sami").status == "withdrawn"
    assert list(trail.entries) == [f"dalila_learning:withdrawn:{sid}"]


@pytest.mark.parametrize("by", ["", "   ", "a\nb", "a\x00b", "\tsami\n\x07", "x" * 101, " " + "x" * 101 + " "])
def test_invalid_actor(trail, by):
    sid = _publish()
    with pytest.raises(contract.InvalidActor):
        contract.undo(sid, by=by)
    assert contract.published_synonyms() == {"tounes": CONCEPT}


@pytest.mark.parametrize("by", ["x", "x" * 100, "  " + "x" * 100 + "  "])
def test_valid_actor_boundaries(trail, by):
    sid = _publish()
    assert contract.undo(sid, by=by).withdrawn_by == by.strip()


def test_staged_synonym_is_not_looked_up(trail):
    _stage_only()
    assert contract.published_synonyms() == {}
