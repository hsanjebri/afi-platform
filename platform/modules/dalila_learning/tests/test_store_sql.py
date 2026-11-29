"""The learning store on PostgreSQL: the fencing, the cumulative cap, the outbox and the evidence keys."""
from datetime import UTC, date, datetime

import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_learning.adapters.sql import SqlLearningStore
from modules.dalila_learning.contract import ClaimLost, Evidence, MappingScore
from modules.dalila_learning.store import Candidate

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

NOW = datetime(2026, 11, 29, 3, 15, tzinfo=UTC)
DAY = date(2026, 11, 29)
BASELINE = MappingScore(unchanged=2, total=2, snapshot=(("a",), ("b",)))
ZONE = "https://example.org/zone/3"


@pytest.fixture
def s():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            yield SqlLearningStore(engine)
        finally:
            engine.dispose()


def evidence(term="lac2", conversation="c1", day=DAY) -> Evidence:
    return Evidence(term_normalized=term, concept_iri=ZONE, conversation_id=conversation, typed_date=day,
                    seen_at=NOW)


def candidates(*terms: str) -> list[Candidate]:
    return [Candidate(term=t, concept_iri=ZONE, conversations=5, dates=2) for t in terms]


def test_claim_increments_its_token(s):
    assert [s.claim(DAY), s.claim(DAY), s.claim(date(2026, 11, 30))] == [1, 2, 3]


def test_a_stale_token_promotes_nothing(s):
    old = s.claim(DAY)
    run = s.save_run(DAY, old, BASELINE, NOW)
    s.stage(run, old, DAY, candidates("lac2"), NOW)
    s.claim(DAY)                                                    # another worker takes over
    with pytest.raises(ClaimLost):
        s.promote(run, old, DAY, 10, NOW)
    with pytest.raises(ClaimLost):
        s.stage(run, old, DAY, candidates("lac3"), NOW)
    assert s.published() == {} and s.lookup("lac2", None) == []     # nothing was published by the old worker
    assert s.lookup("lac2", run) == [ZONE] and s.lookup("lac3", run) == []


def test_the_run_survives_a_takeover_with_its_baseline_and_staged_rows(s):
    old = s.claim(DAY)
    run = s.save_run(DAY, old, BASELINE, NOW)
    s.stage(run, old, DAY, candidates("lac2"), NOW)
    new = s.claim(DAY)
    s.adopt_run(run, new)
    saved = s.get_run(DAY)
    assert (saved.id, saved.token, saved.baseline) == (run, new, BASELINE)
    assert [d.term for d in s.promote(run, new, DAY, 10, NOW)] == ["lac2"]


def test_the_cap_counts_published_rows_of_the_date(s):
    token = s.claim(DAY)
    run = s.save_run(DAY, token, BASELINE, NOW)
    s.stage(run, token, DAY, candidates(*[f"t{i:02d}" for i in range(6)]), NOW)
    assert len(s.promote(run, token, DAY, 10, NOW)) == 6
    s.withdraw("t00", "chef", NOW)                                  # withdrawn rows still count
    assert s.count_published(DAY) == 6
    token = s.claim(DAY)
    run = s.save_run(DAY, token, BASELINE, NOW)
    s.stage(run, token, DAY, candidates(*[f"u{i:02d}" for i in range(6)]), NOW)
    assert len(s.promote(run, token, DAY, 10, NOW)) == 4 and s.count_published(DAY) == 10


def test_the_outbox_is_deduplicated(s):
    token = s.claim(DAY)
    run = s.save_run(DAY, token, BASELINE, NOW)
    s.stage(run, token, DAY, candidates("lac2", "lac3"), NOW)
    made = s.promote(run, token, DAY, 10, NOW)
    pending = s.unaudited()
    assert [d.id for d in pending] == [d.id for d in made] and not any(d.audited for d in pending)
    s.mark_audited([made[0].id])
    assert [d.id for d in s.unaudited()] == [made[1].id]
    s.mark_audited([made[0].id])                                    # marking twice changes nothing
    assert len(s.unaudited()) == 1


def test_evidence_is_unique_per_term_and_conversation(s):
    assert s.add_evidence(evidence()) is True
    assert s.add_evidence(evidence()) is False
    assert s.add_evidence(evidence(conversation="c2", day=date(2026, 11, 28))) is True
    counts = s.counts(["lac2"])["lac2"]
    assert (counts.conversations, counts.dates, counts.per_concept) == (2, 2, {ZONE: 2})
    assert s.purge_evidence(DAY) == 1 and s.evidence_terms() == ["lac2"]


def test_undo_blocks_the_term_for_new_evidence(s):
    token = s.claim(DAY)
    run = s.save_run(DAY, token, BASELINE, NOW)
    s.stage(run, token, DAY, candidates("lac2"), NOW)
    s.promote(run, token, DAY, 10, NOW)
    decision = s.withdraw("lac2", "chef", NOW)
    assert (decision.kind, decision.by) == ("withdrawn", "chef") and s.lookup("lac2", None) == []
    assert s.add_evidence(evidence()) is False and "lac2" in s.known_terms()
    assert s.withdraw("lac2", "chef", NOW) is None
