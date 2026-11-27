import inspect
import re
import typing
from datetime import datetime, timezone
from typing import get_args

import pytest
from pydantic import ValidationError

from kernel import data_levels
from modules.guards import contract
from modules.guards.contract import *  # noqa: F403
from modules.inference.contract import TASK_NAME_PATTERN

ARGS = {
    "redact_personal_data": ("x",),
    "pseudonymise": (None,),
    "restore": ("x", None),
    "scan_outbound": (None,),
    "record_egress": (None,),
    "list_egress": (),
    "wrap_untrusted": ("x", "src"),
    "label_document": ("x",),
    "label_field": ("x", "y"),
    "label_fields": ("x", ["y"]),
    "payload_digest": ("x",),
}
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
HASH = "a" * 64
MARKER = "Fakename Alpha 00000000 person@example.invalid"
ISSUE = "1111aaaa-2222-3333-4444-555555555555"


def _egress(**kw):
    base = dict(at=NOW, task="t.x", provider="ollama", model="m", level="internal", blocked=False,
                payload_digest=HASH)
    return EgressRecord(**{**base, **kw})  # noqa: F405


def _issued(**kw):
    base = dict(text="x", mapping_id="m", issue_id=ISSUE)
    return PseudonymisedText(**{**base, **kw})  # noqa: F405


def _scan_request(**kw):
    base = dict(text="x", task="t.x", model="m", clearance="internal")
    return OutboundScanRequest(**{**base, **kw})  # noqa: F405


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "guards" and h.status == "stub" and h.db_schema == "guards"
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


@pytest.mark.parametrize("fn", contract.PLANNED)
def test_every_planned_function_is_a_stub(fn):
    assert set(ARGS) == set(contract.PLANNED)
    with pytest.raises(NotImplementedError):
        getattr(contract, fn)(*ARGS[fn])


def test_pseudonyms_never_carry_the_original():
    assert set(Pseudonym.model_fields) == {"placeholder", "kind"}  # noqa: F405
    assert not {"text", "value", "match", "original"} & set(ScanFinding.model_fields)  # noqa: F405
    assert not {"text", "payload"} & set(EgressRecord.model_fields)  # noqa: F405


def test_pseudonym_placeholders_unique():
    a = {"placeholder": "Bidder A", "kind": "bidder"}
    b = {"placeholder": "Bidder B", "kind": "bidder"}
    assert len(_issued(pseudonyms=[a, b]).pseudonyms) == 2  # noqa: F405
    with pytest.raises(ValidationError):
        _issued(pseudonyms=[a, a])  # noqa: F405
    with pytest.raises(ValidationError):
        PseudonymiseRequest(text="x", scope="")  # noqa: F405
    request = PseudonymiseRequest(text="x", scope="T-1")  # noqa: F405
    assert request.known_bidders == [] and request.known_persons == [] and request.known_references == []


def test_finding_span_boundaries():
    assert ScanFinding(kind="amount", start=0, end=1).end == 1  # noqa: F405
    with pytest.raises(ValidationError):
        ScanFinding(kind="amount", start=3, end=3)  # noqa: F405
    with pytest.raises(ValidationError):
        ScanFinding(kind="amount", start=4, end=3)  # noqa: F405
    with pytest.raises(ValidationError):
        ScanFinding(kind="amount", start=-1, end=1)  # noqa: F405


def test_refusal_must_say_why():
    with pytest.raises(ValidationError):
        OutboundScan(allowed=False, level="confidential")  # noqa: F405
    assert OutboundScan(allowed=False, level="confidential", reasons=["level_above_clearance"]).allowed is False  # noqa: F405
    assert OutboundScan(allowed=True, level="public").reasons == []  # noqa: F405


def test_scan_clearance_cannot_be_personal():
    with pytest.raises(ValidationError):
        _scan_request(clearance="personal")
    for clearance in ("public", "internal", "confidential"):
        assert _scan_request(clearance=clearance).clearance == clearance


def test_egress_hash_format():
    assert _egress(payload_digest="0123456789abcdef" * 4).payload_digest == "0123456789abcdef" * 4
    with pytest.raises(ValidationError):
        _egress(payload_digest="a" * 63)
    with pytest.raises(ValidationError):
        _egress(payload_digest="a" * 65)
    with pytest.raises(ValidationError):
        _egress(payload_digest="A" * 64)
    with pytest.raises(ValidationError):
        _egress(at=datetime(2030, 1, 1))


def test_data_levels_exposed():
    assert contract.DataLevel is data_levels.DataLevel
    assert contract.ModelClearance is data_levels.ModelClearance
    assert get_args(contract.DataLevel) == ("public", "internal", "confidential", "personal")
    assert get_args(contract.ModelClearance) == ("public", "internal", "confidential")


def test_refusal_reasons_are_codes():
    with pytest.raises(ValidationError):
        OutboundScan(allowed=False, level="confidential", reasons=["too sensitive"])  # noqa: F405
    codes = get_args(RefusalReason)  # noqa: F405
    assert set(codes) == {
        "level_above_clearance", "personal_data_found", "input_too_large", "known_values_over_limit",
        "input_too_complex", "scanner_error",
    }
    for code in codes:
        assert OutboundScan(allowed=False, level="confidential", reasons=[code]).reasons == [code]  # noqa: F405


ACCEPTED_TASKS = ["proc.legal_qa", "dalila.answer", "t.x"]
REJECTED_TASKS = ["Proc.x", "proc", "proc.legal qa", "a" * 33 + ".x", "p." + "a" * 65, "x@example.invalid.y", ""]
ACCEPTED_MODELS = ["llama3.1:8b", "gpt-4o-2024-08-06", "m", "org/model-1.5"]
REJECTED_MODELS = [
    "person@example.invalid", "a b", "12345", "model-12345678", "x" * 129, "", "-m", "m\n",
]


def test_egress_metadata_shapes():
    for task in ACCEPTED_TASKS:
        assert _egress(task=task).task == task
    for task in REJECTED_TASKS:
        with pytest.raises(ValidationError):
            _egress(task=task)
    for model in ACCEPTED_MODELS:
        assert _egress(model=model).model == model
    for model in REJECTED_MODELS:
        with pytest.raises(ValidationError):
            _egress(model=model)
    assert _egress(model="m1234").model == "m1234"  # four digits are fine
    for provider in ("lunaroute", "ollama", "fake", "a1_b"):
        assert _egress(provider=provider).provider == provider
    for provider in ("Fake", "a b", "a" * 33, "", "1a", "person@example.invalid"):
        with pytest.raises(ValidationError):
            _egress(provider=provider)
    assert _egress(mapping_id=ISSUE).mapping_id == ISSUE
    assert _egress(mapping_id=None).mapping_id is None
    for bad in ("m1", ISSUE.upper(), ISSUE + "0", "Fakename Alpha"):
        with pytest.raises(ValidationError):
            _egress(mapping_id=bad)


def test_scan_request_task_and_model_shapes():
    for task in ACCEPTED_TASKS:
        assert _scan_request(task=task).task == task
    for task in REJECTED_TASKS:
        with pytest.raises(ValidationError):
            _scan_request(task=task)
    for model in ACCEPTED_MODELS:
        assert _scan_request(model=model).model == model
    for model in REJECTED_MODELS:
        with pytest.raises(ValidationError):
            _scan_request(model=model)


def test_task_pattern_matches_inference():
    for name in ("proc.legal_qa", "dalila.answer", "Proc.x", "proc", "proc.legal qa"):
        ours = re.fullmatch(EGRESS_TASK_PATTERN, name) is not None  # noqa: F405
        theirs = re.fullmatch(TASK_NAME_PATTERN, name) is not None
        assert ours == theirs, name


def test_replaced_is_non_negative():
    assert _egress().replaced == 0
    assert _egress(replaced=3).replaced == 3
    with pytest.raises(ValidationError):
        _egress(replaced=-1)


def test_undeclared_level_defaults_to_none():
    assert _scan_request().level is None
    assert _scan_request(level="internal").level == "internal"
    assert _scan_request().known_names == []
    with pytest.raises(ValidationError):
        _scan_request(level="secret")


def test_constants():
    assert MAX_TEXT_CHARS == 200_000 and MAX_PAYLOAD_CHARS == 1_000_000  # noqa: F405
    assert MAX_KNOWN_VALUES == 500 and MAX_KNOWN_VALUE_CHARS == 200  # noqa: F405
    assert MAX_MATCH_CANDIDATES == 20_000 and MAX_REDACTION_PASSES == 3  # noqa: F405
    assert re.fullmatch(PLACEHOLDER_PATTERN, "[BIDDER_A]") and re.fullmatch(PLACEHOLDER_PATTERN, "[REF_AB]")  # noqa: F405
    assert not re.fullmatch(PLACEHOLDER_PATTERN, "[BIDDER_a]")  # noqa: F405
    assert not re.fullmatch(PLACEHOLDER_PATTERN, "[BIDDER_ABCDE]")  # noqa: F405
    assert not re.fullmatch(PLACEHOLDER_PATTERN, "[OTHER_A]")  # noqa: F405


def test_guards_errors_hierarchy():
    assert issubclass(GuardsError, RuntimeError)  # noqa: F405
    for sub in (GuardsUnavailable, MappingNotFound, GuardsRefused):  # noqa: F405
        assert issubclass(sub, GuardsError)  # noqa: F405
    assert not issubclass(GuardsUnavailable, GuardsRefused)  # noqa: F405


HIDDEN_FIELDS = {
    "RedactionResult": ("text",),
    "PseudonymiseRequest": ("text", "scope", "known_bidders", "known_persons", "known_references"),
    "PseudonymisedText": ("text",),
    "OutboundScanRequest": ("text", "known_bidders", "known_names", "confidential_document_ids"),
}


def _build(model_name, **overrides):
    makers = {
        "RedactionResult": lambda: RedactionResult(text="x", removed={}),  # noqa: F405
        "PseudonymiseRequest": lambda: PseudonymiseRequest(text="x", scope="s"),  # noqa: F405
        "PseudonymisedText": lambda: _issued(),
        "OutboundScanRequest": lambda: _scan_request(),
    }
    cls = type(makers[model_name]())
    base = makers[model_name]().model_dump()
    return cls(**{**base, **overrides})


@pytest.mark.parametrize("model_name,field", [(m, f) for m, fs in HIDDEN_FIELDS.items() for f in fs])
def test_sensitive_fields_hidden_everywhere(model_name, field):
    default = getattr(_build(model_name), field)
    value = [MARKER] if isinstance(default, list) else MARKER
    obj = _build(model_name, **{field: value})
    assert MARKER not in repr(obj) and MARKER not in str(obj)


def test_validation_errors_hide_input():
    cases = [
        lambda: RedactionResult(text=MARKER, removed={"bogus": 1}),  # noqa: F405
        lambda: PseudonymiseRequest(text=MARKER, scope=MARKER, known_bidders=[MARKER, 1]),  # noqa: F405
        lambda: PseudonymiseRequest(text=MARKER, scope=""),  # noqa: F405
        lambda: PseudonymisedText(text=MARKER, mapping_id="", issue_id=MARKER),  # noqa: F405
        lambda: _issued(text=MARKER, pseudonyms=[{"placeholder": MARKER, "kind": "bad"}]),
        lambda: Pseudonym(placeholder=MARKER, kind=MARKER),  # noqa: F405
        lambda: ScanFinding(kind=MARKER, start=0, end=1),  # noqa: F405
        lambda: OutboundScanRequest(text=MARKER, task=MARKER, model=MARKER, clearance=MARKER),  # noqa: F405
        lambda: _scan_request(text=MARKER, known_names=[MARKER, 1], clearance="personal"),
        lambda: _scan_request(model="person@example.invalid"),
        lambda: _scan_request(model="model-12345678"),
        lambda: OutboundScan(allowed=False, level=MARKER, reasons=[MARKER]),  # noqa: F405
        lambda: _egress(model="person@example.invalid"),
        lambda: _egress(model=MARKER, task=MARKER, provider=MARKER, mapping_id=MARKER),
        lambda: _egress(model="model-12345678", level=MARKER),
    ]
    for case in cases:
        with pytest.raises(ValidationError) as caught:
            case()
        text = str(caught.value)
        for leaked in ("Fakename", "00000000", "example.invalid", "12345678"):
            assert leaked not in text, leaked
        assert "input_value" not in text


def test_no_function_returns_the_mapping():
    public = {
        name for name in contract.__all__
        if inspect.isfunction(getattr(contract, name))
    }
    assert public == set(contract.PLANNED) | {"health"}
    expected = {
        "redact_personal_data": RedactionResult,  # noqa: F405
        "pseudonymise": PseudonymisedText,  # noqa: F405
        "restore": str,
        "scan_outbound": OutboundScan,  # noqa: F405
        "record_egress": EgressRecord,  # noqa: F405
        "list_egress": list[EgressRecord],  # noqa: F405
        "wrap_untrusted": str,
        "label_document": DataLevel,  # noqa: F405
        "label_field": DataLevel,  # noqa: F405
        "label_fields": DataLevel,  # noqa: F405
        "payload_digest": str,
        "health": contract.ModuleHealth,
    }
    assert set(expected) == public
    for name, annotation in expected.items():
        assert typing.get_type_hints(getattr(contract, name))["return"] == annotation, name
    # a mapping, an entry list or a key never appears in a public return type
    for name in public:
        ret = typing.get_type_hints(getattr(contract, name))["return"]
        assert not typing.get_origin(ret) is dict and ret not in (dict, bytes), name
