"""Undo restores the last decision that took effect, never a refused or neighbouring row."""
import pytest

from modules.proc_rules.internal import InternalDecisionRefused
from modules.proc_rules.tests.helpers import real_catalogue
from modules.proc_rules.tests.internal_helpers import OTHER, deactivate, log, note_received, state, undo, validate


def undo_refused(**kw) -> str:
    with pytest.raises(InternalDecisionRefused) as exc:
        undo(**kw)
    return exc.value.reason


def test_undo_of_the_only_validation_returns_to_inactive():
    note_received()
    v = validate()
    u = undo()
    assert (u.action, u.undoes) == ("undo", v.decision_id)
    assert state().status == "inactive" and state().decision is None


def test_undo_of_a_deactivation_restores_the_validation():
    note_received()
    v = validate()
    d = deactivate()
    assert state().status == "inactive"
    assert undo().undoes == d.decision_id
    assert state().status == "active" and state().decision == v


def test_a_refused_attempt_between_is_never_the_one_undone():
    note_received()
    v1 = validate()
    with pytest.raises(InternalDecisionRefused):
        validate(fingerprint="0" * 64)                  # refused: nothing stored
    with pytest.raises(InternalDecisionRefused):
        validate(role="finance")                        # refused: nothing stored
    assert [r.decision_id for r in log()] == [1]
    assert undo().undoes == v1.decision_id


def test_a_stale_validation_is_still_the_last_one_that_took_effect():
    note_received()
    v1 = validate()
    cat = real_catalogue()
    cat.rule("evaluation_target")["days"] = 16          # the snapshot moved on: the rule reads review_needed
    assert state(cat).review_needed and state(cat).status == "inactive"
    v2 = validate(cat)                                  # a new person decision on the new snapshot
    assert state(cat).status == "active"
    assert undo(cat).undoes == v2.decision_id
    assert state(cat).decision == v1 and state(cat).review_needed and state(cat).status == "inactive"


def test_double_undo_walks_back_then_runs_out():
    note_received()
    v1 = validate()
    d1 = deactivate()
    assert undo().undoes == d1.decision_id              # back to the validation
    assert undo().undoes == v1.decision_id              # then the validation itself
    assert undo_refused() == "nothing_to_undo"
    assert state().status == "inactive"


def test_undo_never_targets_an_undo():
    note_received()
    validate()
    u = undo()
    assert undo_refused() == "nothing_to_undo"
    assert all(r.undoes != u.decision_id for r in log())


def test_undo_refusals():
    note_received()
    assert undo_refused() == "nothing_to_undo"          # an internal rule nobody decided on
    assert undo_refused(rule_id="offer_validity_legal_120") == "not_an_internal_rule"
    assert undo_refused(rule_id="no_such_rule") == "unknown_rule"
    validate()
    assert undo_refused(role="finance") == "role_not_allowed"
    assert undo_refused(by="system") == "machine_identity"
    assert undo_refused(reason="") == "reason_required"
    assert [r.action for r in log()] == ["validate"]


def test_another_authorised_person_may_undo():
    note_received()
    validate()
    assert undo(by=OTHER, role="director_general").decided_by == OTHER
