"""Behavioural cases of the learning store, shared by the memory and SQL adapters: each takes a fresh store."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from modules.dalila_learning.contract import ConceptRef, Fenced, NotPublished, SynonymNotFound
from modules.dalila_learning.store import Claim, Decision, NewRecord

TUNIS = ZoneInfo("Africa/Tunis")
NOW = datetime(2026, 11, 29, 3, 15, tzinfo=TUNIS)
DAY = date(2026, 11, 29)
STALE = timedelta(minutes=60)
A = ConceptRef(kind="governorate", code=10)
B = ConceptRef(kind="zone", code=1)


def _ref(i: int) -> str:
    return f"{i:032x}"


def _decision(target: str, action: str = "published", key: str | None = None) -> Decision:
    return Decision(action=action, at=NOW, actor="dalila_learning", actor_kind="system",
                    dedupe_key=key or f"{action}:{target}", target=target, details={"term": target})


def _new(term: str, concept: ConceptRef = A, conversations: int = 5, reason: str | None = None) -> NewRecord:
    return NewRecord(term=term, concept=concept, conversations=conversations, dates=2, consistency="1/1",
                     reason=reason)


def _stage(store, claim: Claim, *terms: str, baseline: str = "3/4", conversations: int = 5) -> int:
    return store.stage(claim, [_new(t, conversations=conversations) for t in terms], [],
                       [_decision(t, "staged") for t in terms], baseline)


def _publish(store, terms: list[str], run_date: date = DAY, at: datetime = NOW) -> Claim:
    claim = store.claim(run_date, at, STALE)
    assert claim is not None
    _stage(store, claim, *terms)
    store.settle(claim, True, 10, [_decision(t) for t in terms])
    store.release(claim)
    return claim


def case_conversation_counts_once_per_term(store):
    assert store.add_evidence("sfa9s", A, _ref(1), NOW, DAY) is True
    assert store.add_evidence("sfa9s", B, _ref(1), NOW, DAY) is False
    (evidence,) = store.term_evidence()
    assert evidence.total_conversations == 1
    assert evidence.by_concept[A].conversations == 1
    assert B not in evidence.by_concept


def case_overlapping_conversations(store):
    # the same conversation resolves the term to A then B, a second one to B only
    store.add_evidence("sfa9s", A, _ref(1), NOW, DAY)
    store.add_evidence("sfa9s", B, _ref(1), NOW, DAY)
    store.add_evidence("sfa9s", B, _ref(2), NOW, DAY)
    (evidence,) = store.term_evidence()
    assert evidence.total_conversations == 2
    assert evidence.by_concept[A].conversations == 1
    assert evidence.by_concept[B].conversations == 1


def case_disjoint_conversations(store):
    for i in range(4):
        store.add_evidence("sfa9s", A, _ref(i), NOW, DAY)
    for i in range(4, 6):
        store.add_evidence("sfa9s", B, _ref(i), NOW, DAY)
    (evidence,) = store.term_evidence()
    assert evidence.total_conversations == 6
    assert evidence.by_concept[A].conversations == 4
    assert evidence.by_concept[B].conversations == 2


def case_dates_per_concept(store):
    store.add_evidence("sfa9s", A, _ref(1), NOW, DAY)
    store.add_evidence("sfa9s", A, _ref(2), NOW, DAY)
    store.add_evidence("sfa9s", A, _ref(3), NOW, DAY + timedelta(days=1))
    store.add_evidence("sfa9s", B, _ref(4), NOW, DAY)
    (evidence,) = store.term_evidence()
    assert (evidence.by_concept[A].conversations, evidence.by_concept[A].dates) == (3, 2)
    assert (evidence.by_concept[B].conversations, evidence.by_concept[B].dates) == (1, 1)


def case_blocked_term_evidence_refused(store):
    _publish(store, ["sfa9s"])
    (record,) = store.list_records("published", 10)
    store.withdraw(record.id, "alice", NOW, _decision("sfa9s", "withdrawn"))
    assert store.blocked_terms() == {"sfa9s"}
    assert store.add_evidence("sfa9s", B, _ref(1), NOW, DAY) is False      # any concept
    assert store.add_evidence("sfa9s", A, _ref(2), NOW, DAY) is False
    assert store.add_evidence("other", A, _ref(1), NOW, DAY) is True
    assert all(e.term != "sfa9s" for e in store.term_evidence())


def case_one_live_concept_per_term(store):
    claim = store.claim(DAY, NOW, STALE)
    assert store.stage(claim, [_new("sfa9s", A), _new("sfa9s", B)], [], [_decision("sfa9s", "staged")], "1/2") == 1
    assert list(store.live()) == ["sfa9s"]
    assert store.live()["sfa9s"].concept == A
    store.settle(claim, True, 10, [_decision("sfa9s")])
    store.release(claim)
    claim = store.claim(DAY, NOW + timedelta(hours=2), STALE)
    assert store.stage(claim, [_new("sfa9s", B)], [], [], "1/2") == 0       # already published
    assert store.live()["sfa9s"].concept == A


def case_rejected_record_kept(store):
    claim = store.claim(DAY, NOW, STALE)
    store.stage(claim, [], [_new("x", A, reason="label_collision")], [_decision("x", "rejected")], "1/2")
    record = store.record_for("x", A)
    assert (record.status, record.reason) == ("rejected", "label_collision")
    assert store.record_for("x", B) is None
    assert store.live() == {} and store.published() == {}
    assert store.blocked_terms() == set()


def case_purge_boundary(store):
    before = NOW - timedelta(days=30)
    store.add_evidence("edge", A, _ref(1), before, DAY)
    store.add_evidence("old", A, _ref(2), before - timedelta(seconds=1), DAY)
    assert store.purge_evidence(before) == 1
    assert [e.term for e in store.term_evidence()] == ["edge"]
    assert store.purge_evidence(before) == 0


def case_claim_and_stale_takeover(store):
    first = store.claim(DAY, NOW, STALE)
    assert first is not None
    assert store.claim(DAY, NOW + timedelta(minutes=1), STALE) is None
    assert store.claim(DAY, NOW + STALE, STALE) is None                       # exactly stale_after: still live
    second = store.claim(DAY, NOW + STALE + timedelta(seconds=1), STALE)
    assert second is not None and second.token > first.token and second.run_id != first.run_id


def case_release_allows_a_new_claim_with_a_larger_token(store):
    first = store.claim(DAY, NOW, STALE)
    store.release(first)
    second = store.claim(DAY, NOW + timedelta(seconds=1), STALE)
    assert second is not None and second.token > first.token
    with pytest.raises(Fenced):
        store.release(first)


def case_fenced_write_refused(store):
    old = store.claim(DAY, NOW, STALE)
    _stage(store, old, "kept")
    new = store.claim(DAY, NOW + STALE + timedelta(seconds=1), STALE)
    assert new.token > old.token
    calls = [
        lambda: store.adopt_staged(old),
        lambda: store.stage(old, [_new("late")], [_new("rej", reason="bounds")], [_decision("late", "staged")], "1/1"),
        lambda: store.staged_view(old),
        lambda: store.settle(old, True, 10, [_decision("kept")]),
        lambda: store.add_decision(old, _decision("kept", "run", key="run:old")),
        lambda: store.finish(old, "completed", "{}", NOW),
        lambda: store.release(old),
    ]
    for call in calls:
        with pytest.raises(Fenced):
            call()
    # nothing changed: the old run's staged row is still staged, nothing else was written
    assert [(r.term, r.status) for r in store.list_records(None, 10)] == [("kept", "staged")]
    assert [d.dedupe_key for d in store.unaudited_decisions()] == ["staged:kept"]
    assert store.completed_report(DAY) is None
    # the new claim still works, so release by the old one did not free the lock
    assert store.claim(DAY, NOW + STALE + timedelta(seconds=2), STALE) is None
    assert store.adopt_staged(new) == "3/4"


def case_staged_view_excludes_other_runs(store):
    old = store.claim(DAY, NOW, STALE)
    _stage(store, old, "mine")
    store.release(old)
    other = store.claim(DAY, NOW + timedelta(hours=1), STALE)
    _stage(store, other, "theirs")
    assert store.staged_view(other) == {"theirs": A}
    assert store.live().keys() == {"mine", "theirs"}                          # live holds both, the view only one
    assert store.published() == {}


def case_adopt_staged_retags_and_returns_baseline(store):
    old = store.claim(DAY, NOW, STALE)
    _stage(store, old, "orphan", baseline="7/9")
    new = store.claim(DAY, NOW + STALE + timedelta(seconds=1), STALE)
    assert store.staged_view(new) == {}
    assert store.adopt_staged(new) == "7/9"
    assert store.staged_view(new) == {"orphan": A}
    assert store.adopt_staged(new) is None                                   # already mine: nothing to adopt


def case_adopt_without_orphans_returns_none(store):
    claim = store.claim(DAY, NOW, STALE)
    assert store.adopt_staged(claim) is None


def case_settle_room(store):
    claim = store.claim(DAY, NOW, STALE)
    store.stage(claim, [_new("a", conversations=9), _new("b", conversations=7), _new("c", conversations=7),
                        _new("d", conversations=5)], [], [], "1/2")
    decisions = [_decision(t) for t in "abcd"]
    assert store.settle(claim, True, 2, decisions) == (2, 2)
    assert sorted(store.published()) == ["a", "b"]                            # n descending, then term ascending
    assert store.live().keys() == {"a", "b"}
    assert store.record_for("c", A) is None                                   # trimmed rows are deleted
    assert sorted(d.target for d in store.unaudited_decisions()) == ["a", "b"]
    assert store.published_on(DAY) == 2


def case_settle_room_boundaries(store):
    claim = store.claim(DAY, NOW, STALE)
    _stage(store, claim, "a", "b")
    assert store.settle(claim, True, 0, [_decision("a"), _decision("b")]) == (0, 2)
    assert store.published() == {}
    store.release(claim)
    claim2 = store.claim(DAY, NOW + timedelta(hours=1), STALE)
    _stage(store, claim2, "a", "b")
    assert store.settle(claim2, True, 2, [_decision("a"), _decision("b")]) == (2, 0)
    assert store.published_on(DAY) == 2


def case_settle_regressed_rejects_this_runs_rows(store):
    old = store.claim(DAY, NOW, STALE)
    _stage(store, old, "theirs")
    store.release(old)
    claim = store.claim(DAY, NOW + timedelta(hours=1), STALE)
    _stage(store, claim, "mine")
    assert store.settle(claim, False, 10, [_decision("mine", "rejected")]) == (1, 0)
    record = store.record_for("mine", A)
    assert (record.status, record.reason) == ("rejected", "evaluation_regressed")
    assert store.record_for("theirs", A).status == "staged"                   # another run's row untouched
    assert store.published() == {}


def case_published_on_counts_by_tunis_date(store):
    _publish(store, ["a", "b"], DAY, NOW)
    _publish(store, ["c"], DAY + timedelta(days=1), NOW + timedelta(days=1))
    assert store.published_on(DAY) == 2
    assert store.published_on(DAY + timedelta(days=1)) == 1
    assert store.published_on(DAY + timedelta(days=2)) == 0
    assert store.published()["a"].published_on == DAY


def case_withdraw_blocks_term(store):
    _publish(store, ["sfa9s"])
    record = store.published()["sfa9s"]
    later = NOW + timedelta(hours=5)
    withdrawn = store.withdraw(record.id, "alice", later, _decision("sfa9s", "withdrawn"))
    assert (withdrawn.status, withdrawn.withdrawn_by, withdrawn.withdrawn_at) == ("withdrawn", "alice", later)
    assert store.published() == {} and store.live() == {}
    assert store.blocked_terms() == {"sfa9s"}
    assert store.get(record.id).status == "withdrawn"
    assert "withdrawn:sfa9s" in [d.dedupe_key for d in store.unaudited_decisions()]
    with pytest.raises(NotPublished):
        store.withdraw(record.id, "alice", later, _decision("sfa9s", "withdrawn", key="again"))
    with pytest.raises(SynonymNotFound):
        store.withdraw(9999, "alice", later, _decision("zzz", "withdrawn", key="none"))
    assert "again" not in [d.dedupe_key for d in store.unaudited_decisions()]
    # a withdrawn term is never staged again, for any concept
    claim = store.claim(DAY + timedelta(days=1), NOW + timedelta(days=1), STALE)
    assert store.stage(claim, [_new("sfa9s", A), _new("sfa9s", B)], [], [], "1/1") == 0


def case_unaudited_decisions_across_dates(store):
    _publish(store, ["a"], DAY, NOW)
    _publish(store, ["b"], DAY + timedelta(days=1), NOW + timedelta(days=1))
    pending = store.unaudited_decisions()
    ids = [d.id for d in pending]
    assert ids == sorted(ids) and len(ids) == 4                               # staged and published, two dates
    assert all(not d.audited for d in pending)
    store.mark_audited(ids[0])
    assert [d.id for d in store.unaudited_decisions()] == ids[1:]
    store.mark_audited(ids[0])                                                # idempotent
    assert [d.id for d in store.unaudited_decisions()] == ids[1:]


def case_published_on_is_cumulative_after_withdraw(store):
    _publish(store, ["a", "b"])
    assert store.published_on(DAY) == 2
    record = store.record_for("a", A)
    store.withdraw(record.id, "alice", NOW, _decision("a", "withdrawn"))
    assert store.get(record.id).status == "withdrawn"
    assert store.published_on(DAY) == 2


def case_decision_dedupe_key_stored_once(store):
    claim = store.claim(DAY, NOW, STALE)
    first = store.add_decision(claim, _decision("x", "run", key="run:1"))
    second = store.add_decision(claim, _decision("x", "run", key="run:1"))
    assert first.id == second.id
    assert len(store.unaudited_decisions()) == 1


def case_finish_and_completed_report(store):
    assert store.completed_report(DAY) is None
    claim = store.claim(DAY, NOW, STALE)
    store.finish(claim, "deferred", '{"status": "deferred"}', NOW)
    assert store.completed_report(DAY) is None
    store.release(claim)
    claim = store.claim(DAY, NOW + timedelta(hours=1), STALE)
    store.finish(claim, "completed", '{"status": "completed", "published": 2}', NOW)
    store.release(claim)
    assert store.completed_report(DAY) == {"status": "completed", "published": 2}
    assert store.completed_report(DAY + timedelta(days=1)) is None


def case_list_records_filters_and_limits(store):
    _publish(store, ["a", "b", "c"])
    assert len(store.list_records(None, 2)) == 2
    assert {r.term for r in store.list_records("published", 10)} == {"a", "b", "c"}
    assert store.list_records("rejected", 10) == []
    assert store.get(9999) is None


ALL_CASES = [
    case_conversation_counts_once_per_term,
    case_overlapping_conversations,
    case_disjoint_conversations,
    case_dates_per_concept,
    case_blocked_term_evidence_refused,
    case_one_live_concept_per_term,
    case_rejected_record_kept,
    case_purge_boundary,
    case_claim_and_stale_takeover,
    case_release_allows_a_new_claim_with_a_larger_token,
    case_fenced_write_refused,
    case_staged_view_excludes_other_runs,
    case_adopt_staged_retags_and_returns_baseline,
    case_adopt_without_orphans_returns_none,
    case_settle_room,
    case_settle_room_boundaries,
    case_settle_regressed_rejects_this_runs_rows,
    case_published_on_counts_by_tunis_date,
    case_published_on_is_cumulative_after_withdraw,
    case_withdraw_blocks_term,
    case_unaudited_decisions_across_dates,
    case_decision_dedupe_key_stored_once,
    case_finish_and_completed_report,
    case_list_records_filters_and_limits,
]
