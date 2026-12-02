"""A read at a past instant never changes after the fact, whatever is decided later."""
from datetime import timedelta

from modules.proc_rules.tests.internal_helpers import deactivate, note_received, state, undo, validate

MICRO = timedelta(microseconds=1)


def test_state_at_each_decision_instant_is_stable_after_later_decisions():
    note_received()
    v = validate()
    before = state(at=v.effective_at - MICRO)
    at_v = state(at=v.effective_at)
    d = deactivate()
    u = undo()
    assert (before.status, at_v.status) == ("inactive", "active")        # the instant of the commit counts
    # the same reads, after two more decisions, give the same answers
    assert state(at=v.effective_at - MICRO).status == "inactive"
    assert state(at=v.effective_at).status == "active"
    assert state(at=d.effective_at - MICRO).status == "active"
    assert state(at=d.effective_at).status == "inactive"
    assert state(at=u.effective_at - MICRO).status == "inactive"
    assert state(at=u.effective_at).status == "active"
    assert state().status == "active"


def test_read_between_decisions_sees_only_the_earlier_ones():
    note_received()
    v = validate()
    mid = v.effective_at + MICRO
    deactivate()
    assert state(at=mid).status == "active" and state().status == "inactive"
    assert state(at=mid).decision == v
