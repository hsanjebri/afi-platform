"""The Director General authorisation flag exists only while the internal rule is validated (#62)."""
from datetime import UTC, datetime, timedelta

from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import LifecycleEvent, snapshot_as_of
from modules.proc_contracts.service import record_event, with_derived_fields
from modules.proc_contracts.tests.dg_helpers import DG_RULE, validate_dg_rule
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_rules import contract as rules


def derived(evaluation_days: int):
    """A lot whose evaluation took exactly `evaluation_days` days, as of AS_OF."""
    t = lot(5, "evaluated", opening=-120, sent_for_evaluation=-evaluation_days - 1, evaluation_report=-1)
    return with_derived_fields(t, AS_OF)


def test_flag_is_absent_while_the_rule_is_inactive():
    for days in (1, 15, 16, 86):
        t = derived(days)
        assert t.evaluation_days == days and t.dg_authorization_needed is None


def test_flag_threshold_boundary_once_validated():
    validate_dg_rule()
    assert derived(15).dg_authorization_needed is False   # exactly the threshold: not late
    assert derived(16).dg_authorization_needed is True    # one day more: authorisation needed
    assert derived(0).dg_authorization_needed is False
    no_evaluation = with_derived_fields(lot(6, "under_evaluation", opening=-50), AS_OF)
    assert no_evaluation.evaluation_days is None and no_evaluation.dg_authorization_needed is None


def test_recording_an_event_follows_the_rule_state():
    repo = lambda: InMemoryRepository([lot(12, "under_evaluation", opening=-98, sent_for_evaluation=-86)])  # noqa: E731
    event = LifecycleEvent(lot_id="12", step="evaluation_report", on=AS_OF, recorded_by="Responsable achats",
                           confirmed=True)
    first = repo()
    record_event(event, AS_OF, first)
    assert first.lots["12"].evaluation_days == 86 and first.lots["12"].dg_authorization_needed is None
    validate_dg_rule()
    second = repo()
    record_event(event, AS_OF, second)
    assert second.lots["12"].dg_authorization_needed is True


def test_snapshot_of_a_past_day_uses_the_rule_as_it_stood_then():
    lots = [lot(12, "evaluated", opening=-98, tuneps_insertion=-110, sent_for_evaluation=-86, evaluation_report=-70)]
    day = AS_OF - timedelta(days=60)
    decision = validate_dg_rule()                       # committed now: after every past day
    assert decision.effective_at > datetime.combine(day, datetime.max.time(), tzinfo=UTC)
    (before,) = snapshot_as_of(lots, day)
    assert before.dg_authorization_needed is None       # the rule did not exist yet on that day
    (today,) = snapshot_as_of(lots, AS_OF + timedelta(days=400))  # a day that is not past: the rule as it is now
    assert today.dg_authorization_needed is True


def test_instant_of_a_backtest_day_is_the_end_of_that_day_in_tunis():
    today = datetime.now(UTC).astimezone(service.TIMEZONE).date()
    assert service._instant_for(today) is None                              # today and later: the rule as it is now
    assert service._instant_for(today + timedelta(days=1)) is None
    yesterday = service._instant_for(today - timedelta(days=1))
    assert yesterday.date() == today - timedelta(days=1) and (yesterday.hour, yesterday.minute) == (23, 59)
    assert yesterday.utcoffset() == service.TIMEZONE.utcoffset(yesterday.replace(tzinfo=None))


def test_deactivation_removes_the_flag_from_new_derivations_only():
    validate_dg_rule()
    kept = derived(30)
    assert kept.dg_authorization_needed is True
    rules.deactivate_internal_rule(DG_RULE, "Amel Ben Salah", "legal_admin", "Retrait fictif (invente)")
    assert derived(30).dg_authorization_needed is None
    assert kept.dg_authorization_needed is True         # the earlier result is not rewritten


def test_import_merge_reads_the_threshold_once(monkeypatch):
    calls = []
    real = service.dg_threshold
    monkeypatch.setattr(service, "dg_threshold", lambda at: calls.append(at) or real(at))
    snapshot_as_of([lot(n, "evaluated", opening=-98, tuneps_insertion=-110, sent_for_evaluation=-86,
                        evaluation_report=-70) for n in (1, 2, 3)], AS_OF + timedelta(days=400))
    assert len(calls) == 1
