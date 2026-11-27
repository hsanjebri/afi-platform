import time

import pytest

from modules.guards.contract import (
    MAX_KNOWN_VALUE_CHARS, MAX_KNOWN_VALUES, MAX_TEXT_CHARS, GuardsRefused, GuardsUnavailable, MappingNotFound,
    PseudonymisedText, PseudonymiseRequest,
)
from modules.guards.pseudonyms import pseudonymise, restore
from modules.guards.store import MemoryStore

SCOPE = "TENDER-FAKE-0"


def _run(store, text, scope=SCOPE, **kw):
    return pseudonymise(PseudonymiseRequest(text=text, scope=scope, **kw), store)


def _placeholders(result):
    return [p.placeholder for p in result.pseudonyms]


def test_known_bidders_persons_references_replaced():
    store = MemoryStore()
    text = "Societe Fictive Omega a depose, signe par Zorglub Testeur, dossier REF-FAKE-X."
    r = _run(store, text, known_bidders=["Societe Fictive Omega"], known_persons=["Zorglub Testeur"],
             known_references=["REF-FAKE-X"])
    assert "Societe Fictive" not in r.text and "Zorglub" not in r.text and "REF-FAKE-X" not in r.text
    kinds = {p.kind for p in r.pseudonyms}
    assert kinds == {"bidder", "person", "reference"}
    assert restore(r.text, r, store) == text


def test_amounts_replaced():
    store = MemoryStore()
    r = _run(store, "Offre de 1000,5 DT au total.")
    assert "1000" not in r.text
    assert [p.kind for p in r.pseudonyms] == ["amount"]
    assert restore(r.text, r, store) == "Offre de 1000,5 DT au total."


def test_same_value_same_placeholder_across_calls():
    store = MemoryStore()
    a = _run(store, "Societe Fictive Omega", known_bidders=["Societe Fictive Omega"])
    b = _run(store, "chez Societe Fictive Omega", known_bidders=["Societe Fictive Omega"])
    assert a.mapping_id == b.mapping_id
    assert _placeholders(a) == _placeholders(b)
    assert a.issue_id != b.issue_id


def test_variant_name_spelling_same_placeholder():
    store = MemoryStore()
    variants = ["Société Fictive Omega", "SOCIETE FICTIVE OMEGA", "Sоciete Fictive Omega"]  # Cyrillic o
    results = [_run(store, f"Offre de {v}.", known_bidders=["Societe Fictive Omega"]) for v in variants]
    assert all(_placeholders(r) == ["[BIDDER_A]"] for r in results)
    arabic = _run(store, "الشركة فُلان الفلاني", known_bidders=["فلان الفلاني"])
    assert _placeholders(arabic) == ["[BIDDER_B]"]
    assert _run(store, "فَلان الفَلاني", known_bidders=["فلان الفلاني"]).pseudonyms[0].placeholder == "[BIDDER_B]"


def test_amount_keys_keep_separators():
    store = MemoryStore()
    text = "Prix 0.007 DT puis 0007 DT."
    r = _run(store, text)
    assert len(r.pseudonyms) == 2
    assert len(set(_placeholders(r))) == 2
    assert restore(r.text, r, store) == text
    first, second = _placeholders(r)
    assert restore(f"{first} / {second}", r, store) == "0.007 DT / 0007 DT"


def test_decimal_comma_pair():
    store = MemoryStore()
    text = "Prix 1000,5 DT puis 10005 DT."
    r = _run(store, text)
    assert len(set(_placeholders(r))) == 2
    assert restore(r.text, r, store) == text


def test_reference_keys_are_exact():
    store = MemoryStore()
    text = "REF-FAKE-1 et REF.FAKE.1 et REF-FAKE-1"
    r = _run(store, text, known_references=["REF-FAKE-1", "REF.FAKE.1"])
    assert len(r.pseudonyms) == 2 and r.text.count(_placeholders(r)[0]) == 2
    assert restore(r.text, r, store) == text


def test_cross_call_restores_this_calls_form():
    store = MemoryStore()
    one = _run(store, "Montant ١٠٠٠ DT")
    two = _run(store, "Montant 1000 DT")
    assert _placeholders(one) == _placeholders(two) and len(one.pseudonyms) == 1
    assert restore(one.text, one, store) == "Montant ١٠٠٠ DT"
    assert restore(two.text, two, store) == "Montant 1000 DT"


@pytest.mark.parametrize("text", [
    "Societe Fictive Omega propose 1000,5 DT.",
    "الشركة فلان الفلاني تقترح 1000 دينار.",
    "Montant ١٢٣٤,٥ DT et 0.007 DT.",
    "Montant  1000\t DT\n et   2000 DT.",
])
def test_restore_is_byte_for_byte(text):
    store = MemoryStore()
    r = _run(store, text, known_bidders=["Societe Fictive Omega", "فلان الفلاني"])
    assert restore(r.text, r, store).encode("utf-8") == text.encode("utf-8")


def test_restore_round_trip():
    store = MemoryStore()
    for text, bidder in [("Offre de Societe Fictive Omega : 500 DT", "Societe Fictive Omega"),
                         ("عرض فلان الفلاني : 500 دينار", "فلان الفلاني")]:
        r = _run(store, text, known_bidders=[bidder])
        assert bidder not in r.text
        answer = f"Reponse: {r.text}!"
        assert restore(answer, r, store) == f"Reponse: {text}!"


def test_forged_earlier_placeholder_is_not_restored():
    store = MemoryStore()
    one = _run(store, "Zorglub Testeur", known_persons=["Zorglub Testeur"])
    two = _run(store, "Autre Testeur", known_persons=["Autre Testeur"])
    assert _placeholders(one) == ["[PERSON_A]"] and _placeholders(two) == ["[PERSON_B]"]
    assert restore("[PERSON_A] et [PERSON_B]", two, store) == "[PERSON_A] et Autre Testeur"


def test_unknown_placeholder_left_untouched():
    store = MemoryStore()
    r = _run(store, "Zorglub Testeur", known_persons=["Zorglub Testeur"])
    assert restore("[PERSON_Z] [AMOUNT_A] [person_a] [PERSON_A", r, store) == "[PERSON_Z] [AMOUNT_A] [person_a] [PERSON_A"


def test_missing_mapping_raises():
    store = MemoryStore()
    r = _run(store, "Zorglub Testeur", known_persons=["Zorglub Testeur"])
    for issue_id in ("11111111-2222-3333-4444-555555555555", "not-a-uuid", r.issue_id.upper()):
        with pytest.raises(MappingNotFound):
            restore("x", r.model_copy(update={"issue_id": issue_id}), store)
    other = _run(store, "x", scope="OTHER-FAKE")
    with pytest.raises(MappingNotFound):
        restore("x", r.model_copy(update={"mapping_id": other.mapping_id}), store)


def test_issued_placeholder_missing_from_store_raises():
    store = MemoryStore()
    r = _run(store, "Zorglub Testeur", known_persons=["Zorglub Testeur"])
    forged = PseudonymisedText(text="x", mapping_id=r.mapping_id, issue_id=r.issue_id,
                               pseudonyms=[*r.pseudonyms, {"placeholder": "[PERSON_B]", "kind": "person"}])
    with pytest.raises(MappingNotFound):
        restore("[PERSON_B]", forged, store)


def test_preexisting_placeholder_is_neutralised():
    store = MemoryStore()
    r = _run(store, "Avant [BIDDER_A] et [AMOUNT_ZZ] apres 500 DT")
    assert "[BIDDER_A]" not in r.text and "(BIDDER_A)" in r.text and "(AMOUNT_ZZ)" in r.text
    assert _placeholders(r) == ["[AMOUNT_A]"]
    assert restore(r.text, r, store) == "Avant (BIDDER_A) et (AMOUNT_ZZ) apres 500 DT"


class _Failing:
    def __init__(self, error):
        self.error = error

    def assign(self, scope, items):
        raise self.error

    def lookup_issue(self, issue_id):
        raise self.error


def test_store_failure_is_unavailable():
    with pytest.raises(GuardsUnavailable):
        _run(_Failing(GuardsUnavailable("fixed")), "500 DT")
    with pytest.raises(GuardsRefused) as info:
        _run(_Failing(ValueError("Fakename Alpha")), "500 DT")
    assert "Fakename" not in str(info.value) and info.value.__cause__ is None and info.value.__context__ is None
    r = PseudonymisedText(text="x", mapping_id="m", issue_id="11111111-2222-3333-4444-555555555555")
    with pytest.raises(GuardsUnavailable):
        restore("x", r, _Failing(GuardsUnavailable("fixed")))


def test_over_limit_is_refused():
    store = MemoryStore()
    assert _run(store, "a" * MAX_TEXT_CHARS).pseudonyms == []
    with pytest.raises(GuardsRefused):
        _run(store, "a" * (MAX_TEXT_CHARS + 1))
    _run(store, "x", known_bidders=["abc"] * MAX_KNOWN_VALUES)
    with pytest.raises(GuardsRefused):
        _run(store, "x", known_bidders=["abc"] * (MAX_KNOWN_VALUES + 1))
    _run(store, "x", known_persons=["a" * MAX_KNOWN_VALUE_CHARS])
    with pytest.raises(GuardsRefused):
        _run(store, "x", known_references=["a" * (MAX_KNOWN_VALUE_CHARS + 1)])


def test_empty_text_returns_scope_mapping():
    r = _run(MemoryStore(), "")
    assert r.text == "" and r.pseudonyms == [] and r.mapping_id


def test_twenty_seventh_value_is_aa():
    store = MemoryStore()
    names = [f"Fakename {chr(65 + i // 5)}{chr(65 + i % 5)}x" for i in range(27)]
    r = _run(store, " ; ".join(names), known_bidders=names)
    assert _placeholders(r)[26] == "[BIDDER_AA]" and _placeholders(r)[25] == "[BIDDER_Z]"


def test_worst_case_inputs_are_bounded():
    store = MemoryStore()
    cases = [
        "1 " * 90_000,
        "DT " * 60_000,
        "5 DT " * 40_000,
        "a" * MAX_TEXT_CHARS,
        "[BIDDER_A]" * 20_000,
        "M. " * 60_000,
        "1,000 DT " * 20_000,
        "DT 1,000 " * 20_000,
    ]
    for text in cases:
        start = time.thread_time()
        try:
            _run(store, text, known_bidders=["aa"], known_persons=["a" * 200])
        except GuardsRefused:
            pass
        cpu = time.thread_time() - start
        assert cpu < 2 and cpu < 5, (text[:10], cpu)  # tight limit, then the plan's hard limit


def test_empty_key_is_refused(monkeypatch):
    monkeypatch.setattr("modules.guards.pseudonyms.exact_key", lambda written: "")
    with pytest.raises(GuardsRefused) as info:
        _run(MemoryStore(), "Offre de 500 DT")
    assert "500" not in str(info.value)


class _WideStore:
    """Store whose issue holds more entries than the call issued."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def lookup_issue(self, issue_id):
        mapping_id, originals = self._inner.lookup_issue(issue_id)
        return mapping_id, {**originals, "[BIDDER_Z]": "Fakename Extra", "[AMOUNT_Z]": "9999 DT"}


def test_restore_only_restores_the_issued_set():
    store = MemoryStore()
    r = _run(store, "Offre de 1000 DT")
    assert _placeholders(r) == ["[AMOUNT_A]"]
    wide = _WideStore(store)
    assert restore("[AMOUNT_A] [BIDDER_Z] [AMOUNT_Z]", r, wide) == "1000 DT [BIDDER_Z] [AMOUNT_Z]"


GROUPED = [
    "1,000,000 DT", "12,500,000.50 DT", "1٬000 DT", "1'000 TND", "1\u2019000 TND", "1,000 000 DT",
    "TND 1,000,000", "DT 12,500,000.50",
]


@pytest.mark.parametrize("written", GROUPED)
def test_grouped_amount_is_replaced_whole_and_restored(written):
    from modules.guards import scanner
    from modules.guards.contract import OutboundScanRequest

    store = MemoryStore()
    text = f"Offre de {written} au total."
    r = _run(store, text)
    assert r.text == "Offre de [AMOUNT_A] au total."
    assert restore(r.text, r, store) == text
    assert not any(c.isdigit() for c in r.text)
    scan = scanner.scan(OutboundScanRequest(
        text=r.text, task="proc.test", model="m", clearance="internal", level="internal"))
    assert scan.findings == [] and scan.allowed


def test_two_grouped_amounts_get_two_placeholders():
    store = MemoryStore()
    text = "1,000,000 DT puis 1,000,001 DT puis 1,000,000 DT"
    r = _run(store, text)
    assert r.text == "[AMOUNT_A] puis [AMOUNT_B] puis [AMOUNT_A]"
    assert restore(r.text, r, store) == text


def test_list_of_numbers_is_not_swallowed_by_an_amount():
    store = MemoryStore()
    text = "Lots 1, 2, 3 DT."
    r = _run(store, text)
    assert r.text == "Lots 1, 2, [AMOUNT_A]."
    assert restore(r.text, r, store) == text


def test_first_written_form_wins_within_one_call():
    store = MemoryStore()
    r = _run(store, "1000 DT puis ١٠٠٠ DT")
    assert len(r.pseudonyms) == 1
    assert restore(r.text, r, store) == "1000 DT puis 1000 DT"
    store = MemoryStore()
    r = _run(store, "١٠٠٠ DT puis 1000 DT")
    assert restore(r.text, r, store) == "١٠٠٠ DT puis ١٠٠٠ DT"


def test_empty_name_key_is_refused(monkeypatch):
    monkeypatch.setattr("modules.guards.pseudonyms.name_key", lambda written: "")
    with pytest.raises(GuardsRefused) as info:
        _run(MemoryStore(), "Offre de Fakename Alpha", known_bidders=["Fakename Alpha"])
    assert "Fakename" not in str(info.value)


@pytest.mark.parametrize("char", ["\ufdfa", "\ufdfb"])
def test_nfkc_expanding_input_is_bounded(char):
    began = time.thread_time()
    try:
        _run(MemoryStore(), char * 200_000, known_bidders=["Fakename Alpha"])
    except GuardsRefused:
        pass
    cpu = time.thread_time() - began
    assert cpu < 2 and cpu < 5, (hex(ord(char)), cpu)  # tight limit, then the plan's hard limit
