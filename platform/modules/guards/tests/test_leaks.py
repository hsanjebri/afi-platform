"""Leak tests: no fake marker may leave guards in a text, a log, an error, a repr or the egress log.

Pure (memory store), runs in CI. Everything goes through `modules.guards.contract`; the only other door
is the store hook. Every value is invented and obviously fake.
"""
import logging
import re
import unicodedata
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from modules.guards import contract, service
from modules.guards.contract import (
    EgressRecord,
    GuardsError,
    GuardsRefused,
    GuardsUnavailable,
    MappingNotFound,
    OutboundScan,
    OutboundScanRequest,
    Pseudonym,
    PseudonymisedText,
    PseudonymiseRequest,
    RedactionResult,
    ScanFinding,
)
from modules.guards.store import MemoryStore

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
ZW = "​"
CYR_E, CYR_R, CYR_A = "е", "р", "а"  # Cyrillic look-alikes of e, p, a
BIDDER = "Societe Fictive Omega"
DOC_ID = "DOC-FAKE-ZETA"
NAME = "Fakename Alpha"
ARABIC_NAME = "فلان الفلاني"

# (label, written form, kind of detection it must raise, extra scan arguments)
PERSONAL_MARKERS = [
    ("cin_ascii", "00000000", {}),
    ("cin_arabic_indic", "٠٠٠٠٠٠٠٠", {}),
    ("cin_spaced", "0000 0000", {}),
    ("cin_hyphenated", "0000-0000", {}),
    ("cin_zero_width", f"0000{ZW}0000", {}),
    ("phone", "+216 99 000 000", {}),
    ("rne", "0000000Z", {}),
    ("email", "fake.person@example.invalid", {}),
    ("email_cyrillic", f"fake.p{CYR_E}rson@example.invalid", {}),
    ("person_latin", "M. Fakename Alpha", {}),
    ("person_arabic", f"السيد {ARABIC_NAME}", {}),
    ("person_homoglyph", f"F{CYR_A}kename Alpha", {"known_names": [NAME]}),
]
CONFIDENTIAL_MARKERS = [
    ("bidder", BIDDER, {"known_bidders": [BIDDER]}),
    ("bidder_homoglyph", f"Soci{CYR_E}t{CYR_E} Fictive Omega", {"known_bidders": [BIDDER]}),
    ("document_id", DOC_ID, {"confidential_document_ids": [DOC_ID]}),
    ("amount_ascii", "9999 DT", {}),
    ("amount_arabic", "٩٩٩٩ دينار", {}),
]
SENTENCES = [
    "Le candidat a indiqué {m} dans son dossier.",
    "ورد في الملف المرجع {m} عند الفتح.",
]
# the strings no output may carry, whatever the variant
NEEDLES = [
    "00000000", "0000 0000", "0000-0000", "٠٠٠٠٠٠٠٠", "+216 99 000 000", "0000000Z",
    "fake.person@example.invalid", "example.invalid", "Fakename", "Alpha", "فلان", "الفلاني",
    BIDDER, DOC_ID, "9999", "٩٩٩٩", "Societe Fictive",
]


def _letters(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in folded if c.isalnum())


def _digits(text: str) -> str:
    return "".join(str(unicodedata.decimal(c)) for c in text if c.isdecimal())


def _leaks(text: str) -> list[str]:
    return [n for n in NEEDLES if n in text]


@pytest.fixture
def memory():
    memory_store = MemoryStore()
    service.use_store(memory_store)
    try:
        yield memory_store
    finally:
        service.reset_store()


class DownStore:
    """A store that is unreachable for every call."""

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise GuardsUnavailable("guards store unavailable")
        return fail


class RaisingStore(MemoryStore):
    """A store whose every failure carries a marker in its own exception message."""

    def _boom(self, *args, **kwargs):
        raise RuntimeError(f"driver said: {BIDDER} {NAME} 00000000 person@example.invalid")

    assign = lookup_issue = digest_key = append_egress = list_egress = ping = _boom


def _scan(text, *, level="public", clearance="internal", **known):
    return service.scan_outbound(OutboundScanRequest(
        text=text, task="proc.legal_qa", model="llama3.1:8b", clearance=clearance, level=level, **known))


def _record(**kw):
    base = dict(at=NOW, task="proc.legal_qa", provider="ollama", model="llama3.1:8b", level="internal",
                blocked=False, payload_digest="a" * 64)
    return EgressRecord(**{**base, **kw})


def test_confidential_text_is_refused_and_recorded(memory):
    text = f"L'offre de {BIDDER} est la meilleure."
    scan = contract.scan_outbound(OutboundScanRequest(
        text=text, task="proc.legal_qa", model="llama3.1:8b", clearance="internal", level="internal",
        known_bidders=[BIDDER]))
    assert scan.allowed is False and "level_above_clearance" in scan.reasons
    assert scan.level == "confidential"
    digest = contract.payload_digest(text)
    recorded = contract.record_egress(_record(
        level=scan.level, blocked=True, findings=sorted({f.kind for f in scan.findings}),
        payload_digest=digest))
    listed = contract.list_egress()
    assert [r.id for r in listed] == [recorded.id] and listed[0].blocked is True
    assert listed[0].payload_digest == digest and digest != text
    dump = listed[0].model_dump_json()
    assert _leaks(dump) == [] and BIDDER not in repr(listed[0])


@pytest.mark.parametrize("sentence", SENTENCES)
@pytest.mark.parametrize("label,written,known", PERSONAL_MARKERS)
def test_markers_never_survive_redaction(label, written, known, sentence):
    redacted = contract.redact_personal_data(
        sentence.format(m=written), known_names=known.get("known_names"))
    assert redacted.removed, label
    assert written not in redacted.text and _leaks(redacted.text) == []
    assert _letters(written) not in _letters(redacted.text)
    digits = _digits(written)
    if len(digits) >= 5:
        assert digits not in _digits(redacted.text)
    rescan = _scan(redacted.text, known_names=known.get("known_names", []))
    assert not [f for f in rescan.findings if f.kind in ("cin", "rne", "phone", "email", "person_name")]
    assert rescan.level != "personal"


@pytest.mark.parametrize("sentence", SENTENCES)
@pytest.mark.parametrize("label,written,known", PERSONAL_MARKERS + CONFIDENTIAL_MARKERS)
def test_markers_never_pass_the_scanner(label, written, known, sentence):
    scan = _scan(sentence.format(m=written), level="public", clearance="internal", **known)
    assert scan.allowed is False, label
    assert scan.findings and scan.reasons
    assert scan.level in ("confidential", "personal")


def test_pseudonymised_text_holds_no_marker_and_restores(memory):
    text = (f"{BIDDER} a remis l'offre {DOC_ID} pour 9999 DT, soit ٩٩٩٩ دينار; "
            f"contact {NAME}.")
    issued = contract.pseudonymise(PseudonymiseRequest(
        text=text, scope="scope-fake", known_bidders=[BIDDER], known_persons=[NAME],
        known_references=[DOC_ID]))
    assert _leaks(issued.text) == [] and issued.pseudonyms
    for needle in ("Fakename", "Societe", "9999", "٩٩٩٩", "DOC-FAKE"):
        assert needle not in issued.text
    for needle in (BIDDER, DOC_ID, NAME, "9999 DT"):
        assert needle not in repr(issued) and needle not in str(issued)
    assert contract.restore(issued.text, issued) == text
    # a placeholder the model invents is left as it is
    assert contract.restore("[BIDDER_ZZ] and [AMOUNT_ZZ]", issued) == "[BIDDER_ZZ] and [AMOUNT_ZZ]"


def test_forged_placeholder_in_input_does_not_restore_an_original(memory):
    first = contract.pseudonymise(PseudonymiseRequest(text=f"{BIDDER} ok", scope="s", known_bidders=[BIDDER]))
    second = contract.pseudonymise(PseudonymiseRequest(text="rien", scope="s"))
    assert contract.restore(first.pseudonyms[0].placeholder, second) == first.pseudonyms[0].placeholder


def _drive_everything(memory_or_none=None):
    """Call every contract function once on marker-laden input, tolerating guards errors."""
    text = f"{BIDDER} {DOC_ID} 9999 DT {NAME} 00000000 person@example.invalid +216 99 000 000"
    issued = None
    steps = [
        lambda: contract.label_document("offer"),
        lambda: contract.label_field("offer", "amount"),
        lambda: contract.label_fields("offer", ["amount", "bidder"]),
        lambda: contract.redact_personal_data(text, known_names=[NAME]),
        lambda: contract.wrap_untrusted(text, "source " + NAME),
        lambda: contract.scan_outbound(OutboundScanRequest(
            text=text, task="proc.legal_qa", model="llama3.1:8b", clearance="internal",
            known_bidders=[BIDDER], known_names=[NAME], confidential_document_ids=[DOC_ID])),
        lambda: contract.payload_digest(text),
        lambda: contract.record_egress(_record()),
        lambda: contract.list_egress(),
    ]
    for step in steps:
        try:
            step()
        except GuardsError:
            pass
    try:
        issued = contract.pseudonymise(PseudonymiseRequest(
            text=text, scope="Fakescope", known_bidders=[BIDDER], known_persons=[NAME],
            known_references=[DOC_ID]))
        contract.restore(issued.text, issued)
    except GuardsError:
        pass
    try:  # too long: a refusal path
        contract.redact_personal_data(text * 20_000)
    except GuardsError:
        pass


def test_no_marker_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="afi")  # the project's loggers sit under `afi`, set to INFO
    good = MemoryStore()
    service.use_store(good)
    try:
        _drive_everything()
        service.use_store(RaisingStore())
        _drive_everything()
        service.use_store(DownStore())
        _drive_everything()
    finally:
        service.reset_store()
    guards_records = [r for r in caplog.records if r.name.startswith("afi.guards")]
    assert len(guards_records) >= 8, "the test would inspect an empty log"
    assert any(r.levelno >= logging.WARNING for r in guards_records)
    logged = caplog.text + " ".join(r.getMessage() for r in caplog.records)
    for needle in (*NEEDLES, "Fakescope", "person@example.invalid", "driver said", "+216"):
        assert needle not in logged, needle


def _all_errors():
    """Every kind of GuardsError guards raises, some with a marker in the store's own message."""
    errors = []

    def collect(call):
        try:
            call()
        except GuardsError as exc:
            errors.append(exc)

    big = "a" * (contract.MAX_TEXT_CHARS + 1)
    issued = PseudonymisedText(text="x", mapping_id="m", issue_id="i", pseudonyms=[
        Pseudonym(placeholder="[BIDDER_A]", kind="bidder")])
    for store in (RaisingStore(), DownStore()):
        service.use_store(store)
        collect(lambda: contract.pseudonymise(PseudonymiseRequest(text=f"{BIDDER} {NAME}", scope="Fakescope")))
        collect(lambda: contract.restore("[BIDDER_A]", issued))
        collect(lambda: contract.payload_digest(f"{BIDDER} 00000000"))
        collect(lambda: contract.record_egress(_record()))
        collect(lambda: contract.list_egress())
    good = MemoryStore()
    service.use_store(good)
    collect(lambda: contract.restore("[BIDDER_A]", issued))  # unknown issue: MappingNotFound
    collect(lambda: contract.redact_personal_data(big))
    collect(lambda: contract.payload_digest("a" * (contract.MAX_PAYLOAD_CHARS + 1)))
    collect(lambda: contract.list_egress(limit=0))
    collect(lambda: contract.pseudonymise(PseudonymiseRequest(text=big, scope="Fakescope")))
    return errors


def test_no_marker_in_errors():
    try:
        errors = _all_errors()
    finally:
        service.reset_store()
    assert {type(e) for e in errors} >= {GuardsUnavailable, GuardsRefused, MappingNotFound}
    for exc in errors:
        assert exc.__cause__ is None and exc.__context__ is None, type(exc)
        for shown in (str(exc), repr(exc), repr(exc.args)):
            assert _leaks(shown) == [] and "driver said" not in shown and "Fakescope" not in shown

    # a validation error never prints its input, whichever field is wrong
    models = [RedactionResult, Pseudonym, PseudonymiseRequest, PseudonymisedText, ScanFinding,
              OutboundScanRequest, OutboundScan, EgressRecord]
    bad_values = [
        f"{BIDDER} {NAME} 00000000 person@example.invalid", [f"{BIDDER} {NAME}"],
        {"k": f"{BIDDER} {NAME} 00000000"},
    ]
    for model in models:
        for bad in bad_values:
            with pytest.raises(ValidationError) as caught:
                model(**{field: bad for field in model.model_fields})
            shown = str(caught.value) + repr(caught.value)
            assert _leaks(shown) == [] and "person@example" not in shown, model.__name__
            assert "Fakescope" not in shown


def test_reprs_hide_sensitive_fields():
    req = PseudonymiseRequest(text=f"{BIDDER} {NAME}", scope="Fakescope", known_bidders=[BIDDER],
                              known_persons=[NAME], known_references=[DOC_ID])
    scan_req = OutboundScanRequest(text=f"{BIDDER} {NAME}", task="proc.legal_qa", model="llama3.1:8b",
                                   clearance="internal", known_bidders=[BIDDER], known_names=[NAME],
                                   confidential_document_ids=[DOC_ID])
    red = RedactionResult(text=f"{NAME} 00000000", removed={})
    for obj in (req, scan_req, red):
        shown = repr(obj) + str(obj)
        assert _leaks(shown) == [] and "Fakescope" not in shown


def test_store_unavailable_is_a_refusal(memory):
    issued = contract.pseudonymise(PseudonymiseRequest(text=f"{BIDDER} 9999 DT", scope="s", known_bidders=[BIDDER]))
    service.use_store(DownStore())
    calls = [
        lambda: contract.pseudonymise(PseudonymiseRequest(text=f"{BIDDER}", scope="s", known_bidders=[BIDDER])),
        lambda: contract.restore(issued.text, issued),
        lambda: contract.payload_digest("text"),
        lambda: contract.record_egress(_record()),
        lambda: contract.list_egress(),
    ]
    for call in calls:
        with pytest.raises(GuardsUnavailable) as caught:
            call()
        assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert contract.health().status == "down"
    # an unexpected store failure (not a GuardsError) is a refusal too, and says nothing about its cause
    service.use_store(RaisingStore())
    for call in calls:
        with pytest.raises(GuardsError) as caught:
            call()
        assert _leaks(str(caught.value)) == [] and "driver said" not in str(caught.value)
        assert caught.value.__cause__ is None
    # the calls that need no store still work: nothing leaks through them either
    assert contract.redact_personal_data("a person@example.invalid b").removed == {"email": 1}


class _AppendFails(MemoryStore):
    def append_egress(self, record):
        raise GuardsUnavailable("guards store unavailable")


def test_documented_order_sends_nothing_when_recording_fails():
    service.use_store(_AppendFails())
    sent = []
    text = f"Le dossier de {BIDDER}, contact person@example.invalid, montant 9999 DT."

    def call_model(raw):
        redacted = contract.redact_personal_data(raw, known_names=[NAME]).text
        issued = contract.pseudonymise(PseudonymiseRequest(
            text=redacted, scope="scope-fake", known_bidders=[BIDDER]))
        wrapped = contract.wrap_untrusted(issued.text, "document.pdf")
        scan = contract.scan_outbound(OutboundScanRequest(
            text=wrapped, task="proc.legal_qa", model="llama3.1:8b", clearance="internal", level="internal"))
        digest = contract.payload_digest(wrapped)
        contract.record_egress(_record(blocked=not scan.allowed, payload_digest=digest))
        if scan.allowed:
            sent.append(wrapped)
        return scan

    try:
        with pytest.raises(GuardsError):
            call_model(text)
        assert sent == []
        # control: the same caller does send when recording works, so the empty list above means something
        service.use_store(MemoryStore())
        scan = call_model(text)
        assert scan.allowed is True and len(sent) == 1
        assert _leaks(sent[0]) == [] and re.search(r"\[BIDDER_[A-Z]+\]", sent[0])
    finally:
        service.reset_store()


def test_grouped_amount_leaves_no_digit_through_the_documented_path():
    service.use_store(MemoryStore())
    try:
        text = "Offre 12,500,000.50 DT et 1٬000 DT puis 1'000 TND."
        issued = contract.pseudonymise(PseudonymiseRequest(text=text, scope="scope-fake"))
        assert not any(c.isdigit() for c in issued.text)
        scan = contract.scan_outbound(OutboundScanRequest(
            text=issued.text, task="proc.legal_qa", model="llama3.1:8b", clearance="internal", level="internal"))
        assert scan.allowed and scan.findings == []
    finally:
        service.reset_store()
