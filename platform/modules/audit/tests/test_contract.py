from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from modules.audit import contract
from modules.audit.contract import (
    AuditEvent, AuditRejected, AuditWriteFailed, Calculation, SourceRef, Validation,
    check_event, requires_validation)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _event(**kw):
    base = dict(at=NOW, actor="u1", actor_kind="user", module="m", action="a", target="t:1",
                dedupe_key="k1")
    base.update(kw)
    return AuditEvent(**base)


def test_human_confirmation():
    def val(decision):
        return Validation(by="u1", at=NOW, decision=decision)

    assert _event().human_confirmed is False
    assert _event(validation=val("confirmed")).human_confirmed is True
    assert _event(validation=val("rejected")).human_confirmed is False
    with pytest.raises(ValidationError):
        val("approved")


def test_event_records_sources_and_calculation():
    event = _event(
        sources=[SourceRef(kind="article", ref="art. 1", version="2014")],
        calculation=Calculation(name="penalty", version="1.0", inputs={"days": 3}, output=1.5),
    )
    assert AuditEvent.model_validate(event.model_dump()) == event


def test_article_sources_carry_a_version():
    with pytest.raises(ValidationError):
        SourceRef(kind="article", ref="art. 1")
    with pytest.raises(ValidationError):
        SourceRef(kind="article", ref="art. 1", version=None)
    for bad in ("", "  "):
        with pytest.raises(ValidationError):
            SourceRef(kind="article", ref="art. 1", version=bad)
    assert SourceRef(kind="article", ref="art. 1", version="2014").version == "2014"
    assert SourceRef(kind="document", ref="d1").version is None
    with pytest.raises(ValidationError):
        SourceRef(kind="document", ref="d1", version="")
    with pytest.raises(ValidationError):
        SourceRef(kind="document", ref="d1", version="  ")


def test_event_required_fields():
    with pytest.raises(ValidationError):
        _event(actor="")
    with pytest.raises(ValidationError):
        _event(action="")
    with pytest.raises(ValidationError):
        _event(actor_kind="robot")
    with pytest.raises(ValidationError):
        _event(at=datetime(2026, 1, 1, 12, 0))
    with pytest.raises(ValidationError):
        Calculation(name="x", version="")


def test_dedupe_key_required_and_bounded():
    base = dict(at=NOW, actor="u1", actor_kind="user", module="m", action="a", target="t:1")
    with pytest.raises(ValidationError):
        AuditEvent(**base)
    with pytest.raises(ValidationError):
        _event(dedupe_key="")
    with pytest.raises(ValidationError):
        _event(dedupe_key="k" * 201)
    assert _event(dedupe_key="k" * 200).dedupe_key == "k" * 200


def test_target_must_not_be_empty():
    with pytest.raises(ValidationError):
        _event(target="")


@pytest.mark.parametrize("action, expected", [
    ("proc_contracts.step_recorded", True),
    ("human.confirmed", True),
    ("x.approved", True),
    ("x.paid", True),
    ("approved", True),
    ("x.approval_prepared", False),
    ("proc_contracts.alert_acknowledged", False),
    ("x.confirmed_draft", False),
    ("proc_importers.import_run", False),
])
def test_requires_validation_boundaries(action, expected):
    assert requires_validation(action) is expected


def test_check_event_refuses_bf18_without_validation_and_accepts_rejected_validation():
    with pytest.raises(AuditRejected):
        check_event(_event(action="x.signed"))
    check_event(_event(action="x.approval_prepared"))
    rejected = Validation(by="u1", at=NOW, decision="rejected")
    check_event(_event(action="x.signed", validation=rejected))
    assert issubclass(AuditRejected, ValueError)


@pytest.mark.parametrize("details", [
    {"Name": "x"},
    {"x": {"phone": "1"}},
    {"items": [{"cin": "1"}]},
])
def test_forbidden_detail_keys_nested_and_case_insensitive(details):
    with pytest.raises(AuditRejected):
        check_event(_event(details=details))


def test_allowed_detail_keys():
    check_event(_event(details={"lot_id": 1}))
    check_event(_event(details={"system_note": "x", "has_note": True}))


def test_audit_write_failed_message_holds_only_its_four_fields():
    exc = AuditWriteFailed("a.b", "tender:1", "key-1", "OperationalError")
    assert (exc.action, exc.target, exc.dedupe_key, exc.error_type) == (
        "a.b", "tender:1", "key-1", "OperationalError")
    assert str(exc) == ("audit write failed: action=a.b target=tender:1 "
                        "dedupe_key=key-1 error=OperationalError")
    assert isinstance(exc, RuntimeError)
