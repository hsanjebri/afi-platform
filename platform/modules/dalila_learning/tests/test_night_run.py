"""The night run end to end on the memory store: order, staging, promotion, fencing, caps and audit."""
import hashlib
import subprocess
import sys
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from modules.audit import contract as audit
from modules.dalila_learning import contract, night, outbox, service, store as store_module
from modules.dalila_learning.night import NightPorts

TUNIS = ZoneInfo("Africa/Tunis")
NOW = datetime(2026, 11, 29, 3, 15, tzinfo=TUNIS)
DAY = date(2026, 11, 29)
G1 = contract.ConceptRef(kind="governorate", code=1)
G2 = contract.ConceptRef(kind="governorate", code=2)
Z3 = contract.ConceptRef(kind="zone", code=3)
LABELS = {G1: ["Ariana"], G2: ["Bizerte"], Z3: ["Tunis Centre"]}
PORTS = NightPorts(labels=lambda: LABELS, ontology_match=lambda term: [], zone_iri=lambda code: None)
GOOD = Fraction(3, 4)


class Trail:
    def __init__(self):
        self.entries: dict[str, audit.AuditEvent] = {}
        self.calls = 0
        self.fail = False

    def __call__(self, event):
        audit.check_event(event)
        self.calls += 1
        if self.fail:
            raise RuntimeError("audit down")
        self.entries.setdefault(event.dedupe_key, event)
        return event


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    store_module.reset()
    t = Trail()
    real = outbox.flush
    monkeypatch.setattr(outbox, "flush", lambda store, record=None: real(store, t))
    yield t
    contract.use_clock(None)
    store_module.reset()


def _learning():
    return store_module.store()


def _ref(term: str, i: int) -> str:
    return hashlib.md5(f"{term}{i}".encode()).hexdigest()


def seed(term: str, concept=G1, n: int = 5, days=(DAY - timedelta(days=2), DAY - timedelta(days=1)),
         at: datetime | None = None) -> None:
    """n conversations for the term, spread over the given Tunis dates."""
    for i in range(n):
        day = days[i % len(days)]
        moment = at or datetime(day.year, day.month, day.day, 12, 0, tzinfo=TUNIS)
        assert _learning().add_evidence(term, concept, _ref(term, i), moment, day)


def name(i: int) -> str:
    """A letters-only term, ordered like i."""
    return "t" + chr(97 + i // 26) + chr(97 + i % 26)


def run(evaluate=lambda view: GOOD, now=NOW, ports=PORTS, store=None):
    return night.run_night(evaluate=evaluate, now=now, ports=ports, store=store)


def statuses() -> dict[str, str]:
    return {r.term: r.status for r in _learning().list_records(None, 100)}


class Recorder:
    """An evaluator that records the views it scored and answers from a script."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.views: list[dict] = []

    def __call__(self, view):
        self.views.append(dict(view))
        return self.answers.pop(0) if self.answers else GOOD


class FlakyStore:
    """Proxies the memory store and raises on the named methods until healed (a crash at that point)."""

    def __init__(self, inner, *failing):
        self._inner, self.failing = inner, set(failing)

    def __getattr__(self, name):
        target = getattr(self._inner, name)
        if name not in self.failing:
            return target

        def boom(*args, **kwargs):
            raise RuntimeError(f"crash in {name}")
        return boom


# -- required evaluator, deferral

def test_run_night_requires_an_evaluator():
    with pytest.raises(TypeError):
        night.run_night(now=NOW)                              # type: ignore[call-arg]
    with pytest.raises(TypeError):
        contract.run_night(now=NOW)                           # type: ignore[call-arg]
    with pytest.raises(TypeError):
        night.run_night(lambda view: GOOD)                    # type: ignore[misc]


def test_unavailable_evaluator_defers_and_retries():
    seed("sfa9s")
    first = run(lambda view: None)
    assert first.status == "deferred" and first.published == 0
    assert statuses() == {} and _learning().completed_report(DAY) is None
    assert contract.published_synonyms() == {}
    again = run()
    assert again.status == "completed" and again.published == 1
    assert contract.published_synonyms() == {"sfa9s": G1}


def test_evaluator_that_raises_defers():
    seed("sfa9s")

    def broken(view):
        raise RuntimeError("model down")
    assert run(broken).status == "deferred"
    assert statuses() == {}


def test_after_score_none_leaves_staged_and_next_call_adopts_with_the_persisted_baseline():
    seed("sfa9s")
    first = run(Recorder(GOOD, None))
    assert first.status == "deferred"
    assert statuses() == {"sfa9s": "staged"} and contract.published_synonyms() == {}
    later = Recorder(GOOD)
    report = run(later, now=NOW + timedelta(days=1))
    assert report.status == "completed" and report.published == 1
    assert len(later.views) == 1                              # only the after-score: the baseline is not re-scored
    assert later.views[0] == {"sfa9s": G1}
    assert statuses() == {"sfa9s": "published"}
    assert _learning().published()["sfa9s"].published_on == DAY + timedelta(days=1)


def test_adopted_rows_are_judged_against_the_persisted_baseline():
    seed("sfa9s")
    run(Recorder(Fraction(3, 4), None))
    report = run(Recorder(Fraction(1, 2)), now=NOW + timedelta(days=1))
    assert report.rejected == 1 and report.reasons["evaluation_regressed"] == 1
    assert statuses() == {"sfa9s": "rejected"}


# -- promotion

def test_after_equal_to_baseline_publishes():
    seed("sfa9s")
    report = run(Recorder(Fraction(3, 4), Fraction(3, 4)))
    assert (report.status, report.published, report.rejected) == ("completed", 1, 0)
    assert statuses() == {"sfa9s": "published"}


def test_after_below_baseline_rejects_this_runs_staged_rows():
    seed("sfa9s")
    seed("sfa9s2")
    report = run(Recorder(Fraction(3, 4), Fraction(74, 100)))
    assert (report.published, report.rejected) == (0, 2)
    assert statuses() == {"sfa9s": "rejected", "sfa9s2": "rejected"}
    assert {r.reason for r in _learning().list_records(None, 10)} == {"evaluation_regressed"}
    assert contract.published_synonyms() == {}


def test_second_score_sees_exactly_published_plus_this_runs_staged_rows():
    seed("old")
    run()                                                      # published earlier
    seed("sfa9s")
    seed("zzz", Z3)
    evaluator = Recorder()
    run(evaluator, now=NOW + timedelta(days=1))
    assert evaluator.views[0] == {"old": G1}                   # baseline: published only
    assert evaluator.views[1] == {"old": G1, "sfa9s": G1, "zzz": Z3}


def test_staged_synonym_invisible_to_visitors():
    seed("sfa9s")
    seen = []

    def evaluator(view):
        seen.append((dict(view), contract.published_synonyms()))
        return GOOD
    run(evaluator)
    assert seen[1][0] == {"sfa9s": G1}                         # the evaluator sees it
    assert seen[1][1] == {}                                    # visitors do not
    assert contract.published_synonyms() == {"sfa9s": G1}


def test_blocked_term_with_enough_evidence_is_never_staged():
    seed("sfa9s")
    run()
    record = _learning().published()["sfa9s"]
    contract.undo(record.id, by="agent", now=NOW)
    again = run(now=NOW + timedelta(days=1))
    assert again.published == 0
    assert statuses() == {"sfa9s": "withdrawn"}
    assert contract.published_synonyms() == {}


def test_rejected_candidate_is_recorded_audited_and_not_retried(trail):
    seed("bizerte")                                            # a label of another governorate
    report = run()
    assert report.rejected == 1 and report.reasons == {"label_collision": 1}
    assert statuses() == {"bizerte": "rejected"}
    assert _learning().list_records(None, 1)[0].reason == "label_collision"
    again = run(now=NOW + timedelta(days=1))
    assert again.rejected == 0 and len(_learning().list_records(None, 10)) == 1
    actions = [e.action for e in trail.entries.values()]
    assert actions.count(outbox.ACTION_REJECTED) == 1
    assert all("bizerte" not in str(e.details) and "bizerte" not in e.target for e in trail.entries.values())


def test_unavailable_evaluator_with_nothing_to_stage_completes_without_calling_it():
    seed("bizerte")                                            # rejected: a label of another governorate
    seed("sfa9s", n=4)                                         # below the conversation threshold
    calls = []

    def evaluator(view):
        calls.append(dict(view))
        return None
    report = run(evaluator)
    assert report.status == "completed" and report.published == 0 and report.rejected == 1
    assert calls == []
    assert statuses() == {"bizerte": "rejected"} and contract.published_synonyms() == {}


def test_below_threshold_keeps_collecting():
    seed("sfa9s", n=4)
    report = run()
    assert report.status == "completed" and report.published == 0
    assert statuses() == {}


# -- cap

@pytest.mark.parametrize("count,published,deferred", [(10, 10, 0), (11, 10, 1)])
def test_publication_cap_boundary(count, published, deferred):
    for i in range(count):
        seed(name(i), n=6 if i == 5 else 5)                # one term leads by conversations
    report = run()
    assert (report.published, report.deferred) == (published, deferred)
    assert len(_learning().published()) == published
    assert _learning().published_on(DAY) == published
    if deferred:
        assert name(5) in _learning().published()
        assert name(10) not in _learning().published()            # lowest by conversations then term goes last
        assert name(10) not in statuses()                         # deferred: no record


def test_each_tunis_date_has_its_own_cap_and_a_completed_date_is_not_rerun():
    for i in range(7):
        seed(name(i) + "a")
    run()
    assert len(_learning().published()) == 7
    # the date is completed: a second call is a no-op, and the next date has its own cap
    for i in range(5):
        seed(name(i) + "b")
    later = run(now=NOW + timedelta(days=1))
    assert later.published == 5


def test_undo_then_same_date_retry_never_exceeds_the_cap():
    for i in range(10):
        seed(name(i))
    assert run().published == 10
    contract.undo(_learning().published()[name(0)].id, by="agent", now=NOW)
    assert _learning().published_on(DAY) == 10                # a withdrawn synonym still counts that day
    for i in range(10, 13):
        seed(name(i))
    retry = run(now=NOW + timedelta(hours=1))                 # same Tunis date
    assert retry.status == "already_ran"                        # the stored report of the date, nothing new
    assert len(_learning().published()) == 9 and _learning().published_on(DAY) == 10
    assert all(name(i) not in statuses() for i in range(10, 13))


def test_crash_after_promotion_never_exceeds_the_cap():
    for i in range(11):
        seed(name(i))
    flaky = FlakyStore(_learning(), "finish")
    crashed = run(store=flaky)
    assert crashed.status == "failed"
    assert len(_learning().published()) == 10 and _learning().published_on(DAY) == 10
    retry = run()                                              # same Tunis date, healed store
    assert retry.status == "completed" and retry.published == 0
    assert len(_learning().published()) == 10 and _learning().published_on(DAY) == 10
    nxt = run(now=NOW + timedelta(days=1))
    assert nxt.published == 1
    assert len(_learning().published()) == 11 and _learning().published_on(DAY + timedelta(days=1)) == 1


# -- idempotence and order

def test_second_run_same_tunis_date_writes_nothing():
    seed("sfa9s")
    first = run()
    snapshot = (statuses(), [d.dedupe_key for d in _learning().unaudited_decisions()])
    seed("another")
    evaluator = Recorder()
    second = run(evaluator, now=NOW + timedelta(hours=5))
    assert second.status == "already_ran" and second.published == first.published
    assert evaluator.views == []
    assert (statuses(), [d.dedupe_key for d in _learning().unaudited_decisions()]) == snapshot
    assert "another" not in statuses()


def test_same_instant_across_tunis_midnight_is_two_dates():
    seed("sfa9s")
    late = datetime(2026, 11, 29, 22, 59, tzinfo=ZoneInfo("UTC"))
    assert run(now=late).status == "completed"
    seed("another")
    assert run(now=datetime(2026, 11, 29, 23, 1, tzinfo=ZoneInfo("UTC"))).status == "completed"
    assert "another" in statuses()


def test_call_order_flush_purge_date_then_claim(monkeypatch):
    order = []
    monkeypatch.setattr(outbox, "flush", lambda store, record=None: (order.append("flush"), (0, 0))[1])
    inner = _learning()

    class Spy:
        def __getattr__(self, name):
            target = getattr(inner, name)
            if name in ("purge_evidence", "completed_report", "claim"):
                def call(*a, **k):
                    order.append(name)
                    return target(*a, **k)
                return call
            return target
    run(store=Spy())
    assert order[:4] == ["flush", "purge_evidence", "completed_report", "claim"]


def test_completed_date_still_flushes_the_outbox(trail):
    seed("sfa9s")
    run()
    record = _learning().published()["sfa9s"]
    trail.fail = True
    with pytest.raises(contract.AuditPending):
        contract.undo(record.id, by="agent", now=NOW)
    key = f"dalila_learning:withdrawn:{record.id}"
    assert key not in trail.entries
    trail.fail = False
    report = run(now=NOW + timedelta(hours=1))                 # same Tunis date, already completed
    assert report.status == "already_ran" and report.audited >= 1
    assert key in trail.entries
    assert _learning().unaudited_decisions() == []


def test_completed_date_still_purges():
    seed("sfa9s")
    run()
    seed("old", n=1, at=NOW - timedelta(days=31), days=(DAY - timedelta(days=31),))
    report = run(now=NOW + timedelta(hours=1))
    assert report.status == "already_ran" and report.purged == 1


def test_resume_still_purges():
    seed("sfa9s")
    day1 = run(Recorder(GOOD, None))
    assert day1.status == "deferred"
    for offset in (1, 2, 3):
        moment = NOW + timedelta(days=offset)
        seed("old" + "xyz"[offset - 1], n=1, at=moment - timedelta(days=30, minutes=1), days=(DAY - timedelta(days=40),))
        report = run(lambda view: None, now=moment)            # resumes the staged row and defers again
        assert report.status == "deferred" and report.purged == 1
    assert statuses() == {"sfa9s": "staged"}


def test_retention_boundary():
    seed("edge", n=1, at=NOW - timedelta(days=30), days=(DAY - timedelta(days=30),))
    seed("over", n=1, at=NOW - timedelta(days=30, seconds=1), days=(DAY - timedelta(days=30),))
    report = run()
    assert report.purged == 1
    left = {t.term for t in _learning().term_evidence()}
    assert left == {"edge"}


# -- claim and fencing

def test_overlapping_runners():
    seed("sfa9s")
    inner: list = []
    views: list = []

    def first_evaluator(view):
        views.append(dict(view))
        if len(views) == 2:                                    # staged and claimed: a second runner arrives now
            second = Recorder()
            inner.append((run(second, now=NOW + timedelta(minutes=1)), second, statuses()))
        return GOOD
    report = run(first_evaluator)
    skipped, second_eval, seen_statuses = inner[0]
    assert skipped.status == "skipped_running" and skipped.published == 0
    assert second_eval.views == [] and seen_statuses == {"sfa9s": "staged"}
    assert views[1] == {"sfa9s": G1}
    assert report.status == "completed" and report.published == 1
    assert statuses() == {"sfa9s": "published"}


def test_stale_worker_after_takeover_writes_nothing(trail):
    seed("sfa9s")
    outcome: dict = {}
    calls = []

    def first_evaluator(view):
        calls.append(dict(view))
        if len(calls) == 2:                                    # the first run stalls past the stale limit
            late = NOW + timedelta(minutes=61)
            outcome["second"] = run(Recorder(), now=late)
            outcome["rows"] = [(r.id, r.term, r.status, r.published_on) for r in _learning().list_records(None, 10)]
            outcome["decisions"] = sorted(trail.entries)
        return GOOD
    first = run(first_evaluator)
    assert outcome["second"].status == "completed" and outcome["second"].published == 1
    assert first.status == "failed" and first.reasons == {"fenced": 1} and first.published == 0
    rows = [(r.id, r.term, r.status, r.published_on) for r in _learning().list_records(None, 10)]
    assert rows == outcome["rows"] and [r[2] for r in rows] == ["published"]
    assert sorted(trail.entries) == outcome["decisions"]
    assert _learning().unaudited_decisions() == []
    assert len(rows) == 1


def test_date_completed_between_the_check_and_the_claim_is_already_ran():
    seed("sfa9s")
    inner = _learning()
    done: list = []

    class Spy:
        def __getattr__(self, attr):
            target = getattr(inner, attr)
            if attr != "claim":
                return target

            def claim(*a, **k):
                done.append(run(now=NOW + timedelta(minutes=1)))      # another run completes the date first
                return target(*a, **k)
            return claim
    evaluator = Recorder()
    report = run(evaluator, store=Spy())
    assert done[0].status == "completed" and done[0].published == 1
    assert report.status == "already_ran" and report.published == 1
    assert evaluator.views == []
    assert statuses() == {"sfa9s": "published"}
    assert inner.claim(DAY, NOW + timedelta(minutes=2), timedelta(minutes=60)) is not None    # claim was released


def test_live_claim_blocks_a_second_run_without_evaluating():
    claim = _learning().claim(DAY, NOW, timedelta(minutes=60))
    evaluator = Recorder()
    assert claim is not None
    report = run(evaluator, now=NOW + timedelta(minutes=59))
    assert report.status == "skipped_running" and evaluator.views == []
    assert run(evaluator, now=NOW + timedelta(minutes=61)).status == "completed"


# -- crashes

def test_crash_after_staging_resumes_without_duplicates(trail):
    seed("sfa9s")
    seed("bizerte")
    crashed = run(store=FlakyStore(_learning(), "settle"))
    assert crashed.status == "failed"
    assert statuses() == {"sfa9s": "staged", "bizerte": "rejected"}
    assert contract.published_synonyms() == {}
    report = run(now=NOW + timedelta(days=1))
    assert report.status == "completed" and report.published == 1
    assert statuses() == {"sfa9s": "published", "bizerte": "rejected"}
    assert len(_learning().list_records(None, 10)) == 2
    assert _learning().unaudited_decisions() == []
    actions = sorted(e.action for e in trail.entries.values())
    assert actions == sorted([outbox.ACTION_PUBLISHED, outbox.ACTION_REJECTED, outbox.ACTION_NIGHT_RUN])


def test_every_decision_audited_once(trail):
    seed("sfa9s")
    seed("bizerte")
    report = run()
    assert report.status == "completed"
    assert _learning().unaudited_decisions() == []
    assert len(trail.entries) == 3 and trail.calls == 3        # published, rejected, night run: once each
    run(now=NOW + timedelta(days=1))
    assert trail.calls == 4                                    # the next night adds only its own summary
    assert len({e.dedupe_key for e in trail.entries.values()}) == len(trail.entries)


def test_audit_down_during_the_run_is_replayed_by_the_next_call(trail):
    seed("sfa9s")
    trail.fail = True
    report = run()
    assert report.status == "completed" and trail.entries == {}
    assert len(_learning().unaudited_decisions()) == 2
    trail.fail = False
    run(now=NOW + timedelta(days=1))
    assert _learning().unaudited_decisions() == []
    assert sorted(e.action for e in trail.entries.values()) == sorted(
        [outbox.ACTION_PUBLISHED, outbox.ACTION_NIGHT_RUN, outbox.ACTION_NIGHT_RUN])


def test_ports_unavailable_defer_candidates_without_records():
    seed("sfa9s")

    def down():
        raise RuntimeError("labels down")
    report = run(ports=NightPorts(labels=down, ontology_match=lambda t: [], zone_iri=lambda c: None))
    assert report.status == "completed" and report.published == 0
    assert report.deferred == 1 and report.reasons == {"labels_unavailable": 1}
    assert statuses() == {}
    assert run(now=NOW + timedelta(days=1)).published == 1


# -- no model

def test_no_model_module_imported():
    code = ("import sys; import modules.dalila_learning.night, modules.dalila_learning.service;"
            "print([m for m in sys.modules if m.startswith('modules.inference')])")
    root = Path(__file__).resolve().parents[3]
    result = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=120,
                            env={"PATH": "/usr/bin", "PYTHONPATH": str(root), "DALILA_LEARNING_STORE": "memory"})
    assert result.stdout.strip() == "[]", result.stderr
