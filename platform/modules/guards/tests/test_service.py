import hashlib
import hmac
import inspect
import logging
from datetime import datetime, timedelta, timezone

import pytest

from modules.guards import contract, service
from modules.guards.contract import (
    MAX_PAYLOAD_CHARS,
    MAX_TEXT_CHARS,
    EgressRecord,
    GuardsError,
    GuardsRefused,
    GuardsUnavailable,
    OutboundScanRequest,
    PseudonymiseRequest,
)
from modules.guards.detectors import Detection
from modules.guards.store import MemoryStore

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
MARKER = "Fakename Alpha 00000000 person@example.invalid"
FUNCTIONS = [
    "redact_personal_data", "pseudonymise", "restore", "scan_outbound", "record_egress", "list_egress",
    "wrap_untrusted", "label_document", "label_field", "label_fields", "payload_digest",
]


@pytest.fixture
def memory(monkeypatch):
    memory_store = MemoryStore()
    monkeypatch.setattr("modules.guards.service.store", lambda: memory_store)
    return memory_store


class DownStore:
    """A store that is unreachable for every call."""

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise GuardsUnavailable("guards store unavailable")
        return fail


@pytest.fixture
def down(monkeypatch):
    monkeypatch.setattr("modules.guards.service.store", lambda: DownStore())


def _record(**kw):
    base = dict(at=NOW, task="proc.legal_qa", provider="ollama", model="llama3.1:8b", level="internal",
                blocked=False, payload_digest="a" * 64)
    return EgressRecord(**{**base, **kw})


def _scan_request(**kw):
    base = dict(text="hello", task="proc.legal_qa", model="llama3.1:8b", clearance="internal")
    return OutboundScanRequest(**{**base, **kw})


def test_every_contract_function_is_built(memory):
    assert not hasattr(contract, "PLANNED")
    for name in FUNCTIONS:
        assert callable(getattr(service, name)), name
        assert callable(getattr(contract, name)), name
        assert "planned, not built" not in inspect.getsource(getattr(service, name)), name
    assert contract.label_document("offer") == "confidential"
    assert contract.redact_personal_data("plain text").removed == {}
    issued = contract.pseudonymise(PseudonymiseRequest(text="paid 1000 DT", scope="s"))
    assert contract.restore(issued.text, issued) == "paid 1000 DT"
    assert contract.scan_outbound(_scan_request()).allowed is False  # no declared level: confidential
    assert contract.record_egress(_record()).id is not None
    assert len(contract.list_egress()) == 1
    assert "UNTRUSTED_DATA" in contract.wrap_untrusted("x", "src")
    assert len(contract.payload_digest("x")) == 64
    assert contract.health().status == "ok"


def test_health_ok_with_store(memory):
    health = contract.health()
    assert health.module == "guards" and health.status == "ok" and health.db_schema == "guards"
    assert health.details == {}


def test_health_down_reports_type_only(monkeypatch):
    class Broken:
        def ping(self):
            raise OSError("secret connection string Fakename Alpha")

        def digest_key(self):
            return b"k" * 32

    monkeypatch.setattr("modules.guards.service.store", lambda: Broken())
    health = contract.health()
    assert health.status == "down" and health.details == {"error": "OSError"}
    assert "Fakename" not in health.model_dump_json()


def test_health_down_when_key_missing_or_store_not_built(monkeypatch, down):
    assert contract.health().details == {"error": "GuardsUnavailable"}

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr("modules.guards.service.store", boom)
    assert contract.health().status == "down"


def test_payload_digest_is_keyed(memory, monkeypatch):
    first = service.payload_digest("payload")
    assert first == service.payload_digest("payload")
    assert first == hmac.new(memory.digest_key(), b"payload", hashlib.sha256).hexdigest()
    assert first != hashlib.sha256(b"payload").hexdigest()
    assert len(first) == 64 and first == first.lower() and int(first, 16) >= 0
    other = MemoryStore()
    monkeypatch.setattr("modules.guards.service.store", lambda: other)
    assert service.payload_digest("payload") != first
    assert service.payload_digest("a" * MAX_PAYLOAD_CHARS)
    with pytest.raises(GuardsRefused):
        service.payload_digest("a" * (MAX_PAYLOAD_CHARS + 1))


def test_record_and_list_egress(memory):
    older = _record(at=NOW - timedelta(days=1), level="public")
    newer = _record(at=NOW, blocked=True, findings=["phone"], replaced=2)
    stored = service.record_egress(older)
    service.record_egress(newer)
    assert stored.id is not None and stored.payload_digest == "a" * 64
    listed = service.list_egress()
    assert [r.level for r in listed] == ["internal", "public"]
    assert listed[0].blocked and listed[0].replaced == 2 and listed[0].findings == ["phone"]
    assert [r.level for r in service.list_egress(since=NOW)] == ["internal"]  # since is inclusive
    assert len(service.list_egress(limit=1)) == 1
    with pytest.raises(GuardsRefused):
        service.list_egress(since=datetime(2030, 1, 1))  # naive datetime


def test_list_egress_limit_bounds(memory):
    for bad in (0, 1001, -1):
        with pytest.raises(GuardsRefused):
            service.list_egress(limit=bad)
    assert service.list_egress(limit=1) == []
    assert service.list_egress(limit=1000) == []


def test_record_egress_runs_detector_on_metadata(memory, monkeypatch):
    seen = {}

    def fake_detect(text, **kwargs):
        seen["text"] = text
        seen["kinds"] = kwargs["pattern_kinds"]
        return [Detection("person_name", 0, 3)]

    monkeypatch.setattr("modules.guards.service.detect", fake_detect)
    with pytest.raises(GuardsRefused) as caught:
        service.record_egress(_record())
    assert seen["text"] == "proc.legal_qa\nollama\nllama3.1:8b"
    assert "person_name" in seen["kinds"]
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    monkeypatch.undo()
    assert memory.list_egress(None, 10) == []


def test_record_egress_accepts_real_metadata(memory):
    for model in ("llama3.1:8b", "gpt-4o-2024-08-06"):
        assert service.record_egress(_record(model=model)).model == model


def test_only_guards_errors_escape(memory, monkeypatch):
    for exc in (RuntimeError("x " + MARKER), KeyError(MARKER), OSError(MARKER)):
        def boom(*args, _exc=exc, **kwargs):
            raise _exc

        with monkeypatch.context() as m:
            m.setattr("modules.guards.service.levels.label_document", boom)
            m.setattr("modules.guards.service.levels.label_field", boom)
            m.setattr("modules.guards.service.levels.label_fields", boom)
            m.setattr("modules.guards.service.scanner.redact", boom)
            m.setattr("modules.guards.service.pseudonyms.pseudonymise", boom)
            m.setattr("modules.guards.service.pseudonyms.restore", boom)
            m.setattr("modules.guards.service.untrusted.wrap", boom)
            m.setattr("modules.guards.service.detect", boom)
            m.setattr(MemoryStore, "list_egress", boom)
            m.setattr(MemoryStore, "digest_key", boom)
            calls = [
                lambda: service.label_document("x"),
                lambda: service.label_field("x", "y"),
                lambda: service.label_fields("x", ["y"]),
                lambda: service.redact_personal_data("x"),
                lambda: service.pseudonymise(PseudonymiseRequest(text="x", scope="s")),
                lambda: service.restore("x", _issued()),
                lambda: service.wrap_untrusted("x", "s"),
                lambda: service.record_egress(_record()),
                lambda: service.list_egress(),
                lambda: service.payload_digest("x"),
            ]
            for call in calls:
                with pytest.raises(GuardsError) as caught:
                    call()
                assert caught.value.__cause__ is None and caught.value.__context__ is None
                assert "Fakename" not in str(caught.value) and "00000000" not in repr(caught.value)
            m.setattr("modules.guards.service.scanner.scan", boom)
            scan = service.scan_outbound(_scan_request(level="internal"))
            assert scan.allowed is False and scan.reasons == ["scanner_error"]
            assert scan.level == "confidential"


def _issued():
    from modules.guards.contract import PseudonymisedText
    return PseudonymisedText(text="x", mapping_id="m", issue_id="1111aaaa-2222-3333-4444-555555555555")


def test_label_functions_delegate_to_rules():
    assert service.label_document("legal_text") == "public"
    assert service.label_document("offer") == "confidential"
    assert service.label_document("unknown_type") == "confidential"
    assert service.label_field("tender_lot", "reference") == "internal"
    assert service.label_field("tender_lot", "amount_tnd") == "confidential"
    assert service.label_fields("tender_lot", ["reference", "status"]) == "internal"
    assert service.label_fields("tender_lot", []) == "confidential"
    assert service.label_fields("nope", ["x"]) == "confidential"


def test_store_down_fails_closed_for_store_functions(down):
    issued = _issued()
    for call in (
        lambda: service.payload_digest("x"),
        lambda: service.pseudonymise(PseudonymiseRequest(text="x", scope="s")),
        lambda: service.restore("x", issued),
        lambda: service.record_egress(_record()),
        lambda: service.list_egress(),
    ):
        with pytest.raises(GuardsUnavailable):
            call()


def test_store_down_keeps_storeless_functions_working(down):
    assert service.label_document("offer") == "confidential"
    assert service.redact_personal_data("plain text").text == "plain text"
    assert service.scan_outbound(_scan_request(level="public", clearance="public")).allowed is True
    assert "UNTRUSTED_DATA" in service.wrap_untrusted("x", "src")


def test_store_is_built_lazily_and_can_be_substituted_and_reset(monkeypatch):
    built = []

    class Fake(MemoryStore):
        def __init__(self):
            super().__init__()
            built.append(self)

    monkeypatch.setattr("modules.guards.service.SqlStore", Fake)
    service.reset_store()
    try:
        assert built == []
        first = service.store()
        assert service.store() is first and len(built) == 1
        replacement = MemoryStore()
        service.use_store(replacement)
        assert service.store() is replacement
        service.reset_store()
        assert service.store() is not first and len(built) == 2

        def unbuildable():
            raise RuntimeError("no database url Fakename")

        monkeypatch.setattr("modules.guards.service.SqlStore", unbuildable)
        service.reset_store()
        with pytest.raises(GuardsUnavailable) as caught:
            service.store()
        assert caught.value.__cause__ is None and "Fakename" not in str(caught.value)
    finally:
        service.reset_store()


def test_logs_carry_no_original(memory, caplog):
    caplog.set_level(logging.DEBUG, logger="afi")
    caplog.set_level(logging.DEBUG)
    text = f"{MARKER} 1234.5 DT"
    red = service.redact_personal_data(text, known_names=["Fakename Alpha"])
    issued = service.pseudonymise(PseudonymiseRequest(text=text, scope="Fakescope"))
    service.restore(issued.text, issued)
    service.scan_outbound(_scan_request(text=text))
    service.record_egress(_record())
    service.payload_digest(text)
    assert red.removed
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert caplog.records
    for leaked in ("Fakename", "00000000", "example.invalid", "1234.5", "Fakescope"):
        assert leaked not in logged, leaked


def test_documented_order_sends_nothing_when_recording_fails(down):
    sent = []

    def send(payload):
        sent.append(payload)

    def call_model(text):
        redacted = service.redact_personal_data(text).text
        scan = service.scan_outbound(
            _scan_request(text=redacted, level="public", clearance="public")
        )
        digest = service.payload_digest(redacted)  # needs the store: fails closed first
        service.record_egress(_record(blocked=not scan.allowed, payload_digest=digest))
        if scan.allowed:
            send(redacted)

    with pytest.raises(GuardsUnavailable):
        call_model("a harmless sentence")
    assert sent == []


def test_documented_order_sends_when_recording_succeeds(memory):
    sent = []
    text = "a harmless sentence"
    scan = service.scan_outbound(_scan_request(text=text, level="public", clearance="public"))
    digest = service.payload_digest(text)
    service.record_egress(_record(blocked=not scan.allowed, payload_digest=digest))
    if scan.allowed:
        sent.append(text)
    assert sent == [text] and service.list_egress()[0].payload_digest == digest


def test_text_limits_refuse(memory):
    big = "a" * (MAX_TEXT_CHARS + 1)
    with pytest.raises(GuardsRefused):
        service.redact_personal_data(big)
    with pytest.raises(GuardsRefused):
        service.restore(big, _issued())
    assert service.scan_outbound(_scan_request(text=big)).reasons == ["input_too_large"]
