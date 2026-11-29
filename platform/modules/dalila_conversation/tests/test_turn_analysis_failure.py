"""A failed call stores nothing: None, never a row of `unknown` (that would hide the outage)."""
import pytest

from modules.dalila_conversation import contract, turn_analysis
from modules.dalila_conversation.tests.analysis_helpers import ALL_TASKS, FakeDecide
from modules.dalila_conversation.contract import INSIGHT_EVENTS, TURN_ANALYSED


@pytest.mark.parametrize("task", ALL_TASKS)
def test_model_failure_returns_none_not_unknown(monkeypatch, task):
    monkeypatch.setattr(turn_analysis.inference, "decide", FakeDecide(0.9, fail_task=task))
    assert contract.analyse_turn("je cherche un lot") is None


def test_a_failure_stops_the_remaining_calls(monkeypatch):
    fake = FakeDecide(0.9, fail_task=ALL_TASKS[1])
    monkeypatch.setattr(turn_analysis.inference, "decide", fake)
    contract.analyse_turn("je cherche un lot")
    assert fake.tasks == ALL_TASKS[:2]


def test_event_name_in_insight_events():
    assert TURN_ANALYSED == "dalila_conversation.turn_analysed"
    assert TURN_ANALYSED in INSIGHT_EVENTS
    assert len(set(INSIGHT_EVENTS)) == len(INSIGHT_EVENTS)
