from datetime import date, timedelta

import pytest

from modules.dalila_learning import candidate, contract, store
from modules.dalila_learning.adapters.memory import _Synonym
from modules.dalila_learning.contract import concept_for_zone, lookup, run_night
from modules.dalila_learning.settings import get_learning_settings
from modules.dalila_learning.tests.learning_helpers import (
    TONIGHT,
    FakeProbe,
    candidate_terms,
    feed,
    install_zones,
    night,
    unavailable,
)

TODAY = date(2026, 11, 29)


@pytest.fixture(autouse=True)
def _zones(monkeypatch):
    install_zones(monkeypatch)


def seed_published(count: int, run_date: date = TODAY) -> None:
    current = store.store()
    for index in range(count):
        current.synonyms[f"seed{index}"] = _Synonym(f"seed{index}", concept_for_zone(4), "published", "old", 1,
                                                    run_date, 5, 2)


def test_a_synonym_learned_tonight_is_published():
    feed("lac2", 3, 5)
    report = night(FakeProbe())
    assert (report.state, report.published, report.rejected, report.date) == ("completed", 1, 0, TODAY)
    assert lookup("lac2") == [concept_for_zone(3)]


def test_the_evaluator_is_required():
    with pytest.raises(TypeError):
        run_night(now=TONIGHT)  # type: ignore[call-arg]


def test_a_probe_failure_defers_and_completes_nothing():
    feed("lac2", 3, 5)
    report = night(FakeProbe(baseline_error=unavailable()))
    assert (report.state, report.deferred_reason, report.published) == ("deferred", "probe_unavailable", 0)
    assert store.store().get_run(TODAY) is None and lookup("lac2") == []
    again = night(FakeProbe())          # the date is not completed: the next call retries
    assert (again.state, again.published) == ("completed", 1)


def test_an_empty_probe_defers_instead_of_opening_the_gate():
    feed("lac2", 3, 5)
    assert night(FakeProbe(total=0)).deferred_reason == "probe_empty"
    assert night(FakeProbe(total=3, snapshot=((), (), ()))).deferred_reason == "probe_empty"
    assert lookup("lac2") == []


def test_an_unreachable_ontology_defers(monkeypatch):
    feed("lac2", 3, 5)

    def down():
        raise RuntimeError("fuseki down")

    monkeypatch.setattr("modules.dalila_ontology.contract.concepts", down)
    report = night(FakeProbe())
    assert (report.state, report.deferred_reason) == ("deferred", "ontology_unavailable")
    assert lookup("lac2") == []


def test_a_regression_rejects_the_batch():
    terms = candidate_terms(2)
    report = night(FakeProbe(regress=True))
    assert (report.state, report.published, report.rejected) == ("completed", 0, 2)
    assert all(lookup(term) == [] for term in terms)
    assert {s.state for s in store.store().synonyms.values()} == {"rejected"}
    assert [d.kind for d in store.store().decisions] == ["rejected", "rejected"]


def test_no_regression_at_equal_score_publishes():
    feed("lac2", 3, 5)
    assert night(FakeProbe(regress=False)).published == 1


def test_a_rejected_term_is_not_proposed_again():
    feed("lac2", 3, 5)
    night(FakeProbe(regress=True))
    later = night(FakeProbe(), TONIGHT + timedelta(days=1))
    assert (later.state, later.published, later.staged) == ("completed", 0, 0)
    assert lookup("lac2") == []


def test_the_night_is_safe_to_run_twice():
    feed("lac2", 3, 5)
    probe = FakeProbe()
    assert night(probe).published == 1
    second = night(probe)
    assert (second.state, second.published) == ("already_completed", 1)
    assert probe.baseline_calls == 1 and len(store.store().decisions) == 1


def test_ten_publications_block_the_eleventh():
    seed_published(9)
    candidate_terms(2)
    assert night(FakeProbe()).published == 1


def test_ten_publications_leave_nothing_to_publish():
    seed_published(10)
    candidate_terms(2)
    report = night(FakeProbe())
    assert (report.state, report.published, report.staged) == ("completed", 0, 0)


def test_eleven_candidates_publish_ten():
    candidate_terms(11)
    assert night(FakeProbe()).published == 10


def test_the_cap_is_cumulative_after_a_crash_and_retry(monkeypatch):
    first = candidate_terms(6)
    current = store.store()
    real = current.complete_run
    monkeypatch.setattr(current, "complete_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash")))
    with pytest.raises(RuntimeError):
        night(FakeProbe())
    monkeypatch.setattr(current, "complete_run", real)
    assert sum(1 for s in current.synonyms.values() if s.state == "published") == 6
    for index in range(6):                      # six more candidates reach the persisted run
        feed(f"autre{'abcdef'[index]}", 3, 5)
    labels = {}
    more = candidate.propose(current.counts(current.evidence_terms()), published=current.published(),
                             live_labels=labels, settings=get_learning_settings(), excluded=current.known_terms())
    run = current.get_run(TODAY)
    current.stage(run.id, current.claim_row[0], TODAY, more, TONIGHT)
    retry = night(FakeProbe())
    assert retry.published == 4
    assert sum(1 for s in current.synonyms.values() if s.state == "published") == 10
    assert len(first) == 6


def test_resume_promotes_the_persisted_staged_run():
    feed("lac2", 3, 5)
    broken = FakeProbe(score_error=unavailable())
    assert night(broken).deferred_reason == "probe_unavailable"
    run = store.store().get_run(TODAY)
    assert run.state == "deferred" and run.baseline.snapshot
    healthy = FakeProbe()
    report = night(healthy)
    assert (report.state, report.published) == ("completed", 1)
    assert healthy.baseline_calls == 0 and healthy.runs == [run.id]     # baseline read back, not recomputed


def test_a_staged_synonym_is_not_matched_by_the_overlay():
    feed("lac2", 3, 5)
    seen = {}

    def during(run_id):
        seen["plain"] = lookup("lac2")
        seen["other_run"] = lookup("lac2", staged_run="another-run")
        seen["own_run"] = lookup("lac2", staged_run=run_id)

    night(FakeProbe(on_score=during))
    assert seen == {"plain": [], "other_run": [], "own_run": [concept_for_zone(3)]}
    assert lookup("lac2") == [concept_for_zone(3)]


def test_evidence_older_than_retention_is_purged():
    today = TODAY
    old = today - timedelta(days=contract.EVIDENCE_RETENTION_DAYS + 1)
    feed_at(old, "lac2", "old")
    night(FakeProbe())
    assert "lac2" not in store.store().counts(["lac2"])


def test_evidence_at_the_retention_boundary_stays():
    edge = TODAY - timedelta(days=contract.EVIDENCE_RETENTION_DAYS)
    feed_at(edge, "lac2", "edge")
    night(FakeProbe())
    assert store.store().counts(["lac2"])["lac2"].conversations == 1


def feed_at(day: date, term: str, conversation: str) -> None:
    from datetime import datetime

    from modules.dalila_learning.tests.learning_helpers import TUNIS, typed
    assert typed(term, 3, conversation, datetime(day.year, day.month, day.day, 12, 0, tzinfo=TUNIS)).stored
