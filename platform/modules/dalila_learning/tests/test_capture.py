"""record_evidence: what it refuses, through the contract."""
import pytest

from modules.dalila_learning import contract, store as store_module

CONCEPT = contract.ConceptRef(kind="zone", code=3)
REF = "a" * 32


@pytest.fixture(autouse=True)
def _fresh_store():
    store_module.reset()
    yield
    store_module.reset()


def _rows() -> int:
    return sum(sum(e.conversations for e in t.by_concept.values()) for t in store_module.store().term_evidence())


def test_a_clean_normalized_term_is_kept():
    assert contract.record_evidence("tounes", CONCEPT, REF) is True
    assert _rows() == 1


@pytest.mark.parametrize("term", ["Tounes", "tûnes", "tou-nes", " tounes", "تونس "])
def test_unnormalized_term_is_refused(term):
    assert contract.record_evidence(term, CONCEPT, REF) is False
    assert _rows() == 0


@pytest.mark.parametrize("term", ["a", "x" * 41, "a b c d e", "tounes تونس", "12", "5dt", "alice@example.test"])
def test_out_of_bounds_or_charged_term_is_refused(term):
    assert contract.record_evidence(term, CONCEPT, REF) is False
    assert _rows() == 0


@pytest.mark.parametrize("term", ["a.b", '"alice"@example.test', "5dt"])
def test_direct_capture_applies_the_full_capture_checks(term):
    assert contract.record_evidence(term, CONCEPT, REF) is False
    assert _rows() == 0


def test_term_with_personal_data_is_refused(monkeypatch):
    from modules.dalila_learning import terms
    monkeypatch.setattr(terms, "guards_problem", lambda text: "guards_finding")
    assert contract.record_evidence("tounes", CONCEPT, REF) is False
    assert _rows() == 0


@pytest.mark.parametrize("ref", ["", "a" * 31, "a" * 33, "A" * 32, "g" * 32, "a" * 31 + "\n", "conv-1"])
def test_bad_conversation_ref_is_refused(ref):
    assert contract.record_evidence("tounes", CONCEPT, ref) is False
    assert _rows() == 0


def test_conversation_ref_boundary_is_32_lowercase_hex():
    assert contract.record_evidence("tounes", CONCEPT, "0123456789abcdef" * 2) is True


def test_blocked_term_is_refused():
    from datetime import datetime, timezone
    from modules.dalila_learning.store import NewRecord
    learning = store_module.store()
    claim = learning.claim(datetime(2026, 11, 29).date(), datetime(2026, 11, 29, tzinfo=timezone.utc),
                           __import__("datetime").timedelta(minutes=60))
    learning.stage(claim, [NewRecord("tounes", CONCEPT, 5, 2, "5/5")], [], [], "1/1")
    learning.settle(claim, True, 10, [])
    contract.undo(1, by="sami")
    assert contract.record_evidence("tounes", CONCEPT, REF) is False
    assert contract.record_evidence("tounes", contract.ConceptRef(kind="governorate", code=1), REF) is False
