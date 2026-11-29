"""Done when: a synonym learned at night is understood the next day and can be undone.

Everything goes through the contracts of dalila_conversation and dalila_learning, with an injected Africa/Tunis
clock, the memory stores and a scripted evaluator that does not regress.
"""
from datetime import datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from modules.audit import contract as audit
from modules.dalila_conversation import memory
from modules.dalila_conversation.contract import ConverseRequest, converse
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_learning import contract as learning

TUNIS = ZoneInfo("Africa/Tunis")
TERM = "zbarra3"
GOVERNORATE = "governorate:10"
OTHER_GOVERNORATE = "governorate:20"
ACTIONS = {"published": "dalila_learning.synonym.published", "withdrawn": "dalila_learning.synonym.withdrawn"}


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=TUNIS)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    from modules.dalila_learning import store as learning_store
    memory.reset()
    learning_store.reset()
    stub_agent(monkeypatch)
    current = Clock(at(27, 10))
    learning.use_clock(current)
    with using(world()):
        yield current
    learning.use_clock(None)
    learning_store.reset()
    memory.reset()


def evaluate(view):
    return Fraction(3, 4)


def start(text: str):
    return converse(ConverseRequest(device_id=DEVICE, text=text))


def teach(choice: str, count: int) -> None:
    """`count` new conversations type the term (it restates), then click the button."""
    for _ in range(count):
        first = start(TERM)
        assert first.outcome == "restate"
        reply = converse(ConverseRequest(device_id=DEVICE, conversation_id=first.conversation_id, choice=choice))
        assert reply.step == "zone"


def events(kind: str) -> list[audit.AuditEvent]:
    return [e for e in audit.list_events(module="dalila_learning", limit=500) if e.action == ACTIONS[kind]]


def test_a_synonym_learned_at_night_is_understood_next_day_and_undone(clock):
    clock.now = at(27, 10)
    assert start(TERM).outcome == "restate"
    teach(GOVERNORATE, 3)
    clock.now = at(28, 15)
    teach(GOVERNORATE, 2)

    clock.now = at(28, 18)
    assert start(TERM).outcome == "restate"
    assert learning.published_synonyms() == {}

    clock.now = at(29, 3, 15)
    report = learning.run_night(evaluate=evaluate)
    assert (report.status, report.published, report.rejected) == ("completed", 1, 0)
    published = learning.list_synonyms("published")
    assert [(s.term, s.concept.key, s.conversations, s.dates) for s in published] == [(TERM, GOVERNORATE, 5, 2)]
    assert len(events("published")) == 1

    clock.now = at(29, 9)
    reply = start(TERM)
    assert reply.step == "zone" and reply.outcome == "question"
    assert [c.key for c in reply.choices][:2] == ["zone:1", "zone:2"]

    withdrawn = learning.undo(published[0].id, by="ops-test")
    assert withdrawn.status == "withdrawn"
    assert learning.published_synonyms() == {}
    assert start(TERM).outcome == "restate"
    assert len(events("withdrawn")) == 1 and events("withdrawn")[0].actor == "ops-test"

    clock.now = at(29, 9, 30)
    assert learning.run_night(evaluate=evaluate).status == "already_ran"

    clock.now = at(29, 14)
    teach(OTHER_GOVERNORATE, 5)
    clock.now = at(30, 3, 15)
    again = learning.run_night(evaluate=evaluate)
    assert again.published == 0
    assert learning.published_synonyms() == {}
    assert start(TERM).outcome == "restate"
    assert len(events("published")) == 1

    # no conversation id (and no reference) reaches the stored decisions or the audit trail
    dump = repr([s.model_dump(mode="json") for s in learning.list_synonyms(None, 100)])
    dump += repr([e.model_dump(mode="json") for e in audit.list_events(module="dalila_learning", limit=500)])
    assert "conversation_id" not in dump and "conversation_ref" not in dump


def test_one_day_of_evidence_is_not_enough(clock):
    clock.now = at(27, 10)
    teach(GOVERNORATE, 5)
    clock.now = at(28, 3, 15)
    report = learning.run_night(evaluate=evaluate)
    assert report.published == 0
    assert learning.published_synonyms() == {}
    assert start(TERM).outcome == "restate"
    assert events("published") == []
