"""The decision log is append-only and numbers decisions in commit order."""
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from modules.proc_rules import decisions
from modules.proc_rules.decisions import RuleDecision

FP = "c" * 64


def row(rule_id="regle_interne_fictive", action="validate", **kw):
    base = dict(rule_id=rule_id, action=action, kind_pinned="internal", fingerprint=FP, decided_by="Amel Ben Salah",
                role="legal_admin", note_ref="note-fictive-1", reason="Note fictive relue (invente)")
    return RuleDecision(**{**base, **kw})


def test_ids_and_commit_stamps_are_set_by_the_store_and_increase():
    s = decisions.store()
    a, b = s.append(row()), s.append(row(action="deactivate"))
    assert (a.decision_id, b.decision_id) == (1, 2)
    assert a.effective_at is not None and b.effective_at > a.effective_at  # strictly: commit order is time order


def test_caller_clock_is_ignored():
    stored = decisions.store().append(row(effective_at=datetime(2001, 1, 1, tzinfo=UTC)))
    assert stored.effective_at.year >= 2026


def test_store_has_no_update_or_delete():
    s = decisions.store()
    assert not any(hasattr(s, n) for n in ("update", "delete", "remove", "clear", "replace"))


def test_rows_are_immutable():
    stored = decisions.store().append(row())
    with pytest.raises(ValidationError):
        stored.action = "deactivate"


def test_list_filters_by_rule_and_keeps_order():
    s = decisions.store()
    s.append(row()), s.append(row(rule_id="autre_regle")), s.append(row(action="deactivate"))
    assert [r.decision_id for r in s.list("regle_interne_fictive")] == [1, 3]
    assert [r.decision_id for r in s.list()] == [1, 2, 3]


def test_fold_reads_the_last_effective_decision_only():
    a = row(decision_id=1, effective_at=datetime(2026, 1, 1, tzinfo=UTC))
    b = row(decision_id=2, action="deactivate", effective_at=datetime(2026, 1, 2, tzinfo=UTC))
    assert decisions.fold([a, b], "internal", FP)[0] == "inactive"
    assert decisions.fold([a], "internal", FP)[0] == "active"
    assert decisions.fold([], "internal", FP)[0] == "inactive"
    assert decisions.fold([a], "internal", "d" * 64) [0:1] == ("review_needed",)
    assert decisions.fold([a], "contractual", FP)[2] == ["review_needed", "kind_changed"]
    assert decisions.fold([a], "internal", None)[0] == "review_needed"
