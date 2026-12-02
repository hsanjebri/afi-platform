"""#43 end to end: typed turns posted to the Dalila route are analysed in the background (fake local decision),
become coded events, are captured on a real PostgreSQL, and `investor_journey_signals` releases a cell from five
sessions. Real `converse()`, real HMAC, real runner; no route is added by #43."""
import json
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api import app
from kernel import migrations
from kernel.db import db_available
from kernel.events import bus
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_conversation import analysis_runner, memory, turn_analysis
from modules.dalila_conversation.analysis_runner import AnalysisRunner
from modules.dalila_conversation.contract import INSIGHT_EVENTS
from modules.dalila_conversation.tests.analysis_helpers import FakeDecide
from modules.dalila_conversation.tests.conversation_helpers import stub_agent, using, world
from modules.identity.settings import get_session_ref_settings
from modules.insights import contract as insights
from modules.insights import service as insights_service
from modules.insights import store as insights_store
from modules.insights.store import SqlCaptureStore

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

KEY = "k" * 40  # fake test key
URL = "/dalila/conversation"
SENTINEL = "SENTINEL-TEXT-6620"


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def fake(monkeypatch):
    fake = FakeDecide(0.9)
    monkeypatch.setattr(turn_analysis.inference, "decide", fake)
    return fake


@pytest.fixture(autouse=True)
def wired(monkeypatch, engine, fake):
    monkeypatch.setenv("SESSION_REF_KEY", KEY)
    get_session_ref_settings.cache_clear()
    memory.reset()
    analysis_runner.reset(AnalysisRunner())
    stub_agent(monkeypatch)
    with insights.capture_store(SqlCaptureStore(engine)):
        for name in INSIGHT_EVENTS:
            bus.subscribe(name, insights.capture)
        try:
            with using(world()):
                yield
        finally:
            analysis_runner.runner().wait_idle()
            for name in INSIGHT_EVENTS:
                bus.unsubscribe(name, insights.capture)
    analysis_runner.reset()
    memory.reset()
    get_session_ref_settings.cache_clear()


@pytest.fixture
def client():
    return TestClient(app)


def device(i: int) -> str:
    return f"device-{i:016x}"


def type_a_message(client, i: int, text: str = "bonjour je cherche un terrain pour mon entreprise") -> str:
    response = client.post(URL, json={"device_id": device(i), "text": text})
    assert response.status_code == 200
    return response.json()["conversation_id"]


def window(engine) -> tuple[date, date]:
    today = insights_store.tunis_date(engine, datetime.now(UTC))
    return today - timedelta(days=1), today + timedelta(days=1)


def signals(engine):
    assert analysis_runner.runner().wait_idle()
    day_from, day_to = window(engine)
    insights_service.rebuild_summaries(day_from, day_to, engine)
    return insights_service.investor_journey_signals(day_from, day_to, engine)


def test_five_visitors_release_the_journey_cells(client, engine):
    for i in range(5):
        type_a_message(client, i)
    cells = {(c.dimension, c.value): c.n_sessions for c in signals(engine)}
    assert cells == {("profile", "individual"): 5, ("intent", "browse_lots"): 5,
                     ("stage", "discovering"): 5, ("sentiment", "positive"): 5}


def test_four_visitors_release_nothing(client, engine):
    for i in range(4):
        type_a_message(client, i)
    assert signals(engine) == []


def test_one_visitor_typing_many_turns_is_one_session(client, engine):
    for i in range(4):
        type_a_message(client, i)
    cid = type_a_message(client, 4)
    for _ in range(3):
        assert client.post(URL, json={"device_id": device(4), "conversation_id": cid,
                                      "text": "encore une question sur les prix"}).status_code == 200
    cells = {(c.dimension, c.value): c.n_sessions for c in signals(engine)}
    assert set(cells.values()) == {5}                       # 8 analysed turns, 5 sessions


def test_stored_events_hold_codes_and_the_keyed_reference_only(client, engine):
    cid = type_a_message(client, 0, f"{SENTINEL} je cherche un terrain, écrivez à ali.ben@example.tn")
    assert analysis_runner.runner().wait_idle()
    import sqlalchemy
    with engine.connect() as conn:
        rows = conn.execute(sqlalchemy.text(
            "SELECT target_id, session_ref, attrs FROM insights.events WHERE name = :n"),
            {"n": "dalila_conversation.turn_analysed"}).all()
    assert len(rows) == 1
    target, ref, attrs = rows[0]
    assert target is None and len(ref) == 64
    assert set(attrs) == {"profile", "intent", "stage", "sentiment"}
    stored = json.dumps([target, ref, attrs])
    assert SENTINEL not in stored and "ali.ben" not in stored and cid not in stored


def test_the_model_never_saw_the_address(client, fake):
    type_a_message(client, 0, "écrivez à ali.ben@example.tn pour un terrain")
    assert analysis_runner.runner().wait_idle()
    assert len(fake.requests) == 4
    assert all("ali.ben" not in m.content for r in fake.requests for m in r.messages)
