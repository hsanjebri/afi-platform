"""Every decision is audited from its stored row; an audit failure rolls the rule back to inactive."""
import pytest

from modules.audit import contract as audit
from modules.proc_rules import internal
from modules.proc_rules.internal import InternalDecisionNotAudited
from modules.proc_rules.tests.internal_helpers import PERSON, RULE, deactivate, log, note_received, state, undo, validate


def test_each_decision_writes_one_entry_derived_from_the_row():
    note_received()
    v, d, u = validate(role="director_general"), deactivate(), undo()
    events = {e.dedupe_key: e for e in audit.list_events(target=f"rule:{RULE}", module="proc_rules")}
    assert len(events) == 3
    ev = events[internal.audit_key(v)]
    assert (ev.actor, ev.actor_kind, ev.action, ev.at) == (PERSON, "user", "proc_rules.internal_rule_validated",
                                                           v.effective_at)
    assert ev.validation.by == PERSON and ev.validation.decision == "confirmed"
    assert ev.details["role"] == "director_general" and ev.details["fingerprint"] == v.fingerprint
    assert [s.kind for s in ev.sources] == ["rule", "document"] and ev.details["repaired"] is False
    assert events[internal.audit_key(d)].action == "proc_rules.internal_rule_deactivated"
    assert events[internal.audit_key(u)].details["undoes"] == d.decision_id


def test_a_refused_decision_writes_no_audit_entry():
    note_received()
    with pytest.raises(internal.InternalDecisionRefused):
        validate(role="finance")
    assert audit.list_events(module="proc_rules") == []


def test_audit_failure_rolls_the_decision_back_and_repair_completes_the_trail(monkeypatch):
    note_received()
    monkeypatch.setattr(audit, "record", lambda e: (_ for _ in ()).throw(audit.AuditWriteFailed("down")))
    with pytest.raises(InternalDecisionNotAudited) as exc:
        validate()
    assert exc.value.decision.action == "validate"
    assert state().status == "inactive"                              # never active without its audit entry
    rows = log()
    assert [r.action for r in rows] == ["validate", "deactivate"] and "audit_write_failed" in rows[1].reason
    monkeypatch.undo()
    assert internal.repair_decision_audit() == 2                     # the trail now holds both rows
    keys = {internal.audit_key(r) for r in rows}
    assert audit.existing_keys(list(keys)) == keys
    assert internal.repair_decision_audit() == 0                     # idempotent
    assert all(e.details["repaired"] for e in audit.list_events(module="proc_rules"))


def test_audit_failure_on_undo_fails_closed_too(monkeypatch):
    note_received()
    validate()
    deactivate()
    monkeypatch.setattr(audit, "record", lambda e: (_ for _ in ()).throw(audit.AuditWriteFailed("down")))
    with pytest.raises(InternalDecisionNotAudited):
        undo()                                                       # would have re-activated the rule
    assert state().status == "inactive"
