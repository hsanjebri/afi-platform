from datetime import datetime, timezone
from typing import get_args

import pytest
from pydantic import ValidationError

from kernel import data_levels
from modules.guards import contract
from modules.guards.contract import *  # noqa: F403

ARGS = {
    "redact_personal_data": ("x",),
    "pseudonymise": (None,),
    "restore": ("x", "m1"),
    "scan_outbound": (None,),
    "record_egress": (None,),
    "list_egress": (),
    "wrap_untrusted": ("x", "src"),
}
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
HASH = "a" * 64


def _egress(**kw):
    base = dict(at=NOW, task="t.x", provider="ollama", model="m", level="internal", blocked=False,
                payload_sha256=HASH)
    return EgressRecord(**{**base, **kw})  # noqa: F405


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
    assert len(PseudonymisedText(text="x", mapping_id="m", pseudonyms=[a, b]).pseudonyms) == 2  # noqa: F405
    with pytest.raises(ValidationError):
        PseudonymisedText(text="x", mapping_id="m", pseudonyms=[a, a])  # noqa: F405
    with pytest.raises(ValidationError):
        PseudonymiseRequest(text="x", scope="")  # noqa: F405
    assert PseudonymiseRequest(text="x", scope="T-1").known_bidders == []  # noqa: F405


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
    assert OutboundScan(allowed=False, level="confidential", reasons=["too sensitive"]).allowed is False  # noqa: F405
    assert OutboundScan(allowed=True, level="public").reasons == []  # noqa: F405


def test_scan_clearance_cannot_be_personal():
    with pytest.raises(ValidationError):
        _scan_request(clearance="personal")
    for clearance in ("public", "internal", "confidential"):
        assert _scan_request(clearance=clearance).clearance == clearance


def test_egress_hash_format():
    assert _egress(payload_sha256="0123456789abcdef" * 4).payload_sha256 == "0123456789abcdef" * 4
    with pytest.raises(ValidationError):
        _egress(payload_sha256="a" * 63)
    with pytest.raises(ValidationError):
        _egress(payload_sha256="a" * 65)
    with pytest.raises(ValidationError):
        _egress(payload_sha256="A" * 64)
    with pytest.raises(ValidationError):
        _egress(at=datetime(2030, 1, 1))


def test_data_levels_exposed():
    assert contract.DataLevel is data_levels.DataLevel
    assert contract.ModelClearance is data_levels.ModelClearance
    assert get_args(contract.DataLevel) == ("public", "internal", "confidential", "personal")
    assert get_args(contract.ModelClearance) == ("public", "internal", "confidential")
