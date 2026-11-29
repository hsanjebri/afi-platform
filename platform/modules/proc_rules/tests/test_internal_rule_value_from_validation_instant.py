"""Validation changes the computations that use the rule from that moment only; earlier results are not rewritten."""
from datetime import date, timedelta

from modules.proc_rules import service
from modules.proc_rules.contract import internal_rule_active, internal_rule_days
from modules.proc_rules.tests.helpers import real_catalogue
from modules.proc_rules.tests.internal_helpers import DG_RULE, RULE, deactivate, note_received, undo, validate

MICRO = timedelta(microseconds=1)
SENT, END, ASOF = date(2026, 1, 1), date(2026, 1, 17), date(2026, 11, 27)  # 16 elapsed days


def target(at=None):
    return service.evaluation_target(SENT, ASOF, END, at=at)


def test_values_change_from_the_validation_instant_only():
    note_received()
    produced_before = target()                                  # computed while inactive
    assert produced_before.value is None and produced_before.details["over_target"] is None
    v = validate()
    assert target().details["over_target"] is True and target().value == date(2026, 1, 16)
    # reading the past again gives what was true then, not what is true now
    assert target(at=v.effective_at - MICRO) == produced_before
    assert target(at=v.effective_at).value == date(2026, 1, 16)


def test_the_stored_result_object_is_not_rewritten_by_a_later_validation():
    note_received()
    before = target()
    snapshot = before.model_dump()
    validate()
    assert before.model_dump() == snapshot and before.value is None


def test_deactivation_removes_the_value_from_that_instant():
    note_received()
    validate()
    d = deactivate()
    assert target().value is None and target(at=d.effective_at - MICRO).value == date(2026, 1, 16)


def test_days_come_from_the_catalogue_only_while_active():
    note_received()
    assert internal_rule_days(RULE) is None and internal_rule_active(RULE) is False
    v = validate()
    assert internal_rule_days(RULE) == 15 and internal_rule_active(RULE) is True
    assert internal_rule_days(RULE, at=v.effective_at - MICRO) is None
    assert internal_rule_days(DG_RULE) is None                  # the DG rule is validated on its own
    cat = real_catalogue()
    cat.rule(RULE)["days"] = 16                                 # edited after validation: review needed, no value
    assert internal_rule_days(RULE, cat=cat) is None and not internal_rule_active(RULE, cat=cat)
    undo()
    assert internal_rule_days(RULE) is None


def test_review_flag_is_carried_on_the_result():
    note_received()
    validate()
    cat = real_catalogue()
    cat.rule(RULE)["days"] = 16
    r = service.evaluation_target(SENT, ASOF, END, cat=cat)
    assert r.value is None and "review_needed" in r.flags and r.status == "inactive"
