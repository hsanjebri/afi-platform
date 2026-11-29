"""#36 done-when: real Dalila conversations leave coded events, the nightly summary releases a zone from five
sessions, and the dashboard shows it; four sessions show nothing. Real PostgreSQL, real `converse()`, real HMAC."""
import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.events import bus
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import INSIGHT_EVENTS, ConverseRequest
from modules.dalila_conversation.tests.conversation_helpers import stub_agent, using, world
from modules.identity.settings import get_session_ref_settings
from modules.insights import contract as insights
from modules.insights import service as insights_service
from modules.insights import store as insights_store
from modules.insights.store import SqlCaptureStore

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

KEY = "k" * 40  # fake test key
SENTINEL = "SENTINEL-TEXT-5519"
ZONE, GOVERNORATE = 1, 10


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture(autouse=True)
def conversations(monkeypatch, engine):
    """Real events flow from converse() into the real capture on this database, exactly as the worker wires them."""
    monkeypatch.setenv("SESSION_REF_KEY", KEY)
    get_session_ref_settings.cache_clear()
    memory.reset()
    stub_agent(monkeypatch)
    with insights.capture_store(SqlCaptureStore(engine)):
        for name in INSIGHT_EVENTS:
            bus.subscribe(name, insights.capture)
        try:
            with using(world()):
                yield
        finally:
            for name in INSIGHT_EVENTS:
                bus.unsubscribe(name, insights.capture)
    memory.reset()
    get_session_ref_settings.cache_clear()


def device(i: int) -> str:
    return f"device-{i:016x}"


def search_to_the_ranking(i: int, area: str = "5000", zone: int = ZONE) -> str:
    """One visitor: governorate, zone, surface. Returns the conversation id."""
    first = service.converse(ConverseRequest(device_id=device(i), choice=f"governorate:{GOVERNORATE}"))
    cid = first.conversation_id
    service.converse(ConverseRequest(device_id=device(i), conversation_id=cid, choice=f"zone:{zone}"))
    reply = service.converse(ConverseRequest(device_id=device(i), conversation_id=cid, text=area))
    assert reply.step == "ranked"
    return cid


def window(engine) -> tuple[date, date]:
    today = insights_store.tunis_date(engine, datetime.now(UTC))
    return today - timedelta(days=1), today + timedelta(days=1)       # a run across midnight stays inside


def nightly(engine):
    day_from, day_to = window(engine)
    insights_service.rebuild_summaries(day_from, day_to, engine)
    return insights_service.dalila_dashboard(day_from, day_to, engine)


def zone_row(dash, code=ZONE):
    return next(r for r in dash.demand_supply.rows if r.zone_code == code)


def test_five_real_conversations_release_a_zone(engine):
    for i in range(5):
        search_to_the_ranking(i)
    dash = nightly(engine)
    assert zone_row(dash).demand_searches == 5 and zone_row(dash).released_days >= 1
    (cell,) = dash.governorate_trends.cells
    assert (cell.value, cell.n_events, cell.n_sessions) == (str(GOVERNORATE), 5, 5)
    assert dash.min_sessions == 5
    # the same five conversations released the turn total: 15 turns, but still 5 sessions
    raw = {(r.dimension, r.value): r for r in insights_service.breakdowns(*window(engine), engine=engine)
           if r.event_name == "dalila_conversation.turn_completed"}
    assert (raw[("all", "")].n_events, raw[("all", "")].n_sessions) == (15, 5)


def test_four_real_conversations_release_nothing(engine):
    for i in range(4):
        search_to_the_ranking(i)
    dash = nightly(engine)
    assert zone_row(dash).demand_searches is None and zone_row(dash).released_days == 0
    assert dash.governorate_trends.cells == [] and dash.unanswered.days == []
    assert dash.unmet_demand.daily_total == []


def test_one_conversation_many_turns_counts_one_session(engine):
    cid = search_to_the_ranking(0)
    for _ in range(5):
        service.converse(ConverseRequest(device_id=device(0), conversation_id=cid, choice="flow:restart"))
        service.converse(ConverseRequest(device_id=device(0), conversation_id=cid, text=SENTINEL))
    day_from, day_to = window(engine)
    insights_service.rebuild_summaries(day_from, day_to, engine)
    with engine.connect() as conn:
        n_events, n_sessions = conn.execute(text(
            "SELECT n_events, n_sessions FROM insights.daily_summary "
            "WHERE event_name = 'dalila_conversation.turn_completed' AND dimension = 'all'")).one()
    assert n_events == 13 and n_sessions == 1
    assert insights_service.dalila_dashboard(day_from, day_to, engine).unanswered.days == []


def test_four_sessions_with_hundreds_of_events_stay_hidden(engine):
    for i in range(4):
        cid = search_to_the_ranking(i)
        for _ in range(30):
            service.converse(ConverseRequest(device_id=device(i), conversation_id=cid, text=SENTINEL))
    assert nightly(engine).unanswered.days == []


def test_a_fifth_session_releases_the_same_day(engine):
    for i in range(4):
        search_to_the_ranking(i)
    assert zone_row(nightly(engine)).demand_searches is None
    search_to_the_ranking(4)
    assert zone_row(nightly(engine)).demand_searches == 5


def test_unmet_demand_flows_from_a_thin_zone(engine):
    for i in range(5):
        search_to_the_ranking(i, zone=2)         # zone 2 holds two lots: "fewer than three"
    dash = nightly(engine)
    assert [(c.value, c.n_events, c.n_sessions) for c in dash.unmet_demand.by_zone] == [("2", 5, 5)]
    assert [(c.value) for c in dash.unmet_demand.by_outcome] == ["fewer_than_three"]
    assert [c.value for c in dash.unmet_demand.by_area_band] == ["5000_19999"]
    assert zone_row(dash, 2).demand_searches == 5


def test_stored_event_rows_hold_no_text(engine):
    cids = []
    for i in range(5):
        cids.append(search_to_the_ranking(i, area="4321"))
        service.converse(ConverseRequest(device_id=device(i), conversation_id=cids[-1], text=SENTINEL))
    with engine.connect() as conn:
        stored = [dict(r._mapping) for r in conn.execute(text("SELECT * FROM insights.events"))]
        summary = [tuple(r) for r in conn.execute(text("SELECT * FROM insights.daily_summary"))]
    assert len(stored) == 5 * (4 + 1)          # per visitor: four turns and one search
    # no datetime values and no hex fingerprints in the dump: a microsecond or a hash could contain "4321" by chance
    hexed = {"session_ref", "session_key_fp", "event_id"}  # random uuid4 hex: could hold "4321" by chance
    plain = [{k: v for k, v in row.items() if k not in hexed and not isinstance(v, datetime)} for row in stored]
    summary = [tuple(v for v in row if not isinstance(v, (datetime, date))) for row in summary]
    dump = json.dumps([plain, summary], default=str)
    for forbidden in [SENTINEL, "4321", *[device(i) for i in range(5)], *cids]:
        assert forbidden not in dump
    assert all(row["session_ref"] and row["session_key_fp"] for row in stored)
    assert {row["module"] for row in stored} == {"dalila_conversation"}
