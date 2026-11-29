import logging

from modules.dalila_learning import checks, contract, store
from modules.dalila_learning.contract import concept_for_zone
from modules.dalila_learning.tests.learning_helpers import DAY1, typed
from modules.dalila_ontology.contract import NAMESPACE


def test_a_clean_term_is_stored_normalized():
    assert typed("Lac2", 3, "c1") == contract.CaptureResult(stored=True, reason="ok")
    (row,) = store.store().evidence.values()
    assert row.term_normalized == "lac2"
    assert row.concept_iri == concept_for_zone(3)


def test_the_raw_text_is_never_stored():
    typed("Lac2", 3, "c1")
    for row in store.store().evidence.values():
        assert "Lac2" not in repr(row.model_dump())


def test_an_email_with_quotes_is_never_captured():
    assert typed('"alice"@example.test', 3, "c1").reason == "charset"
    assert not store.store().evidence


def test_an_email_is_never_captured():
    assert typed("alice@example.test", 3, "c1").reason == "charset"
    assert not store.store().evidence


def test_a_phone_normalization_would_join_is_never_captured():
    assert typed("+216 99 000 000", 3, "c1").reason == "charset"
    assert typed("zone 99 000 000", 3, "c2").reason == "charset"
    assert not store.store().evidence


def test_a_leading_digit_is_refused():
    assert typed("5dt", 3, "c1").reason == "charset"


def test_an_arabizi_digit_inside_a_word_is_accepted():
    assert typed("lac2", 3, "c1").stored
    assert typed("bardo2", 3, "c2").stored


def test_a_digit_run_longer_than_four_is_refused():
    assert typed("lac1234", 3, "c1").stored          # boundary: four digits
    assert typed("lac12345", 3, "c2").reason == "charset"


def test_term_bounds_are_checked_before_normalization():
    assert checks.reject_term("a" * contract.MAX_TERM_CHARS) is None
    assert checks.reject_term("a" * (contract.MAX_TERM_CHARS + 1)) == "too_long"
    assert checks.reject_term("un deux trois quatre") is None
    assert checks.reject_term("un deux trois quatre cinq") == "too_long"
    assert checks.reject_term("a") == "charset"          # fewer than two letters
    assert checks.reject_term("lac\n2") == "charset"
    assert checks.reject_term("sidi-salem l'aouina") is None
    assert checks.reject_term("-lac") == "charset"
    assert checks.reject_term("أرض") is None


def test_a_spoken_turn_is_not_evidence():
    result = contract.capture(term_raw="lac2", concept_iri=concept_for_zone(3), conversation_id="c1", typed=False,
                              now=DAY1)
    assert result == contract.CaptureResult(stored=False, reason="not_typed")
    assert not store.store().evidence


def test_one_conversation_counts_once_per_term():
    typed("lac2", 3, "c1")
    typed("lac2", 3, "c1")
    assert store.store().counts(["lac2"])["lac2"].conversations == 1


def test_a_non_zone_concept_is_refused():
    result = contract.capture(term_raw="lac2", concept_iri=NAMESPACE + "Lot", conversation_id="c1", typed=True,
                              now=DAY1)
    assert result.reason == "concept" and not result.stored


def test_the_guards_scan_runs_on_the_raw_text(monkeypatch):
    seen: list[str] = []

    def scan(request):
        from modules.guards.contract import OutboundScan
        seen.append(request.text)
        return OutboundScan(allowed=True, level="public")

    monkeypatch.setattr("modules.guards.contract.scan_outbound", scan)
    assert typed("Lac2", 3, "c1").stored
    assert seen == ["Lac2", "lac2"]


def test_guards_findings_on_the_normalized_term_store_nothing(monkeypatch):
    from modules.guards.contract import OutboundScan, ScanFinding

    def scan(request):
        if request.text == "lac2 bardo":     # only the normalized form is flagged
            return OutboundScan(allowed=True, level="public", findings=[ScanFinding(kind="phone", start=0, end=3)])
        return OutboundScan(allowed=True, level="public")

    monkeypatch.setattr("modules.guards.contract.scan_outbound", scan)
    assert typed("Lac2 Bardo", 3, "c1").reason == "guards"
    assert not store.store().evidence


def test_a_refused_scan_stores_nothing(monkeypatch):
    from modules.guards.contract import OutboundScan
    monkeypatch.setattr("modules.guards.contract.scan_outbound",
                        lambda request: OutboundScan(allowed=False, level="public", reasons=["scanner_error"]))
    assert typed("lac2", 3, "c1").reason == "guards"
    assert not store.store().evidence


def test_a_store_failure_is_not_an_exception(monkeypatch, caplog):
    class Broken:
        def add_evidence(self, evidence):
            raise RuntimeError("postgresql://user:secret@host/db")

    monkeypatch.setattr(store, "store", lambda: Broken())
    with caplog.at_level(logging.WARNING):
        result = typed("lac2", 3, "c1")
    assert result == contract.CaptureResult(stored=False, reason="store_unavailable")
    assert "secret" not in caplog.text and "RuntimeError" in caplog.text


def test_a_term_is_capturable_only_when_it_would_be_stored(monkeypatch):
    assert contract.is_capturable("lac2") is True
    assert contract.is_capturable("alice@example.test") is False
    assert contract.is_capturable("x" * 65) is False
    monkeypatch.setattr("modules.guards.contract.scan_outbound", lambda request: (_ for _ in ()).throw(OSError()))
    assert contract.is_capturable("lac2") is False        # never raises
