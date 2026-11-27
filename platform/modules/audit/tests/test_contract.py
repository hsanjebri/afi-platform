from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from modules.audit import contract
from modules.audit.contract import AuditEvent, Calculation, SourceRef, Validation

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _event(**kw):
    base = dict(at=NOW, actor="u1", actor_kind="user", module="m", action="a", target="t:1")
    base.update(kw)
    return AuditEvent(**base)


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "audit" and h.status == "stub" and h.db_schema == 'audit'
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


@pytest.mark.parametrize("call", [
    lambda: contract.record(_event()),
    lambda: contract.get_event("e1"),
    lambda: contract.list_events(),
])
def test_every_planned_function_is_a_stub(call):
    with pytest.raises(NotImplementedError):
        call()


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
