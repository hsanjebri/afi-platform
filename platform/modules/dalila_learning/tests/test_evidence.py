"""Evidence rows: once per (term, conversation); observed_on follows the injected clock in Tunis."""
from datetime import datetime, timezone

import pytest

from modules.dalila_learning import contract, service, store as store_module

CONCEPT = contract.ConceptRef(kind="zone", code=3)
OTHER = contract.ConceptRef(kind="zone", code=4)


@pytest.fixture(autouse=True)
def _fresh_store():
    store_module.reset()
    yield
    contract.use_clock(None)
    store_module.reset()


def _evidence(term: str = "tounes"):
    found = [t for t in store_module.store().term_evidence() if t.term == term]
    return found[0] if found else None


def test_one_row_per_term_and_conversation():
    assert contract.record_evidence("tounes", CONCEPT, "a" * 32) is True
    assert contract.record_evidence("tounes", CONCEPT, "a" * 32) is False
    assert contract.record_evidence("tounes", OTHER, "a" * 32) is False
    assert _evidence().total_conversations == 1
    assert _evidence().by_concept == {CONCEPT: _evidence().by_concept[CONCEPT]}


def test_two_conversations_count_twice_and_another_term_is_separate():
    assert contract.record_evidence("tounes", CONCEPT, "a" * 32)
    assert contract.record_evidence("tounes", CONCEPT, "b" * 32)
    assert contract.record_evidence("autre", CONCEPT, "a" * 32)
    assert _evidence().total_conversations == 2
    assert _evidence("autre").total_conversations == 1


@pytest.mark.parametrize("instant,day", [
    (datetime(2026, 11, 29, 22, 59, 59, tzinfo=timezone.utc), 29),
    (datetime(2026, 11, 29, 23, 0, 0, tzinfo=timezone.utc), 30),
])
def test_observed_on_follows_the_tunis_midnight(instant, day):
    contract.use_clock(lambda: instant)
    assert contract.record_evidence("tounes", CONCEPT, "a" * 32)
    assert _dates() == {datetime(2026, 11, day).date()}


def _dates():
    return set(store_module.store()._evidence_dates()) if hasattr(store_module.store(), "_evidence_dates") else {
        on for (_, _, on) in store_module.store()._evidence.values()}


def test_two_days_across_the_tunis_midnight_count_as_two_dates():
    contract.use_clock(lambda: datetime(2026, 11, 29, 22, 59, 59, tzinfo=timezone.utc))
    contract.record_evidence("tounes", CONCEPT, "a" * 32)
    contract.use_clock(lambda: datetime(2026, 11, 29, 23, 0, 0, tzinfo=timezone.utc))
    contract.record_evidence("tounes", CONCEPT, "b" * 32)
    assert _evidence().by_concept[CONCEPT].dates == 2


def test_clock_context_manager_restores_the_previous_clock():
    fixed = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with service.use_clock(lambda: fixed):
        assert service._now() == fixed
    assert service._now() != fixed
