"""`investor_journey_signals` over the real summary: one visitor with many analysed turns is one session."""
from datetime import UTC, date, datetime

import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.events import Event
from kernel.testing import guarded_engine, temporary_database
from modules.insights import service
from modules.insights.store import SqlCaptureStore

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

DAY = date(2026, 11, 20)
AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
FP = "a" * 8


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def analysed(i: int, turn: int, profile: str = "company") -> Event:
    payload = {"profile": profile, "intent": "browse_lots", "stage": "comparing", "sentiment": "neutral",
               "session_ref": f"{i:064x}", "session_key_fp": FP, "actor_kind": "user"}
    return Event(name="dalila_conversation.turn_analysed", payload=payload, source="dalila_conversation", at=AT,
                 id=f"e-{i}-{turn}")


def read(engine, events):
    store = SqlCaptureStore(engine)
    for event in events:
        assert service.capture(event, store=store) == "stored"
    service.rebuild_summaries(DAY, DAY, engine)
    return service.investor_journey_signals(DAY, DAY, engine)


def test_same_session_counted_once(engine):
    four_sessions_many_turns = [analysed(i, t) for i in range(4) for t in range(6)]    # 24 events, 4 sessions
    assert read(engine, four_sessions_many_turns) == []


def test_fifth_session_releases_the_cell(engine):
    events = [analysed(i, t) for i in range(5) for t in range(2)]
    out = read(engine, events)
    assert {(c.dimension, c.value, c.n_sessions) for c in out} == {
        ("profile", "company", 5), ("intent", "browse_lots", 5), ("stage", "comparing", 5),
        ("sentiment", "neutral", 5)}
