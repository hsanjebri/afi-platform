"""audit on PostgreSQL: the service cases on a migrated temporary database, and the append-only triggers."""
import threading
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.audit import service
from modules.audit.adapters.sql import SqlAuditStore
from modules.audit.contract import AuditEvent, AuditRejected, Calculation, SourceRef, Validation

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def make(key="k1", **over) -> AuditEvent:
    data = dict(dedupe_key=key, at=NOW, actor="system", actor_kind="system", module="proc_contracts",
                action="proc_contracts.alert_raised", target="tender:1")
    data.update(over)
    return AuditEvent(**data)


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
def s(engine):
    return SqlAuditStore(engine)


def test_ids_are_decimal_strings_and_recorded_at_is_aware(s):
    first = service.record(make("a"), store=s)
    second = service.record(make("b"), store=s)
    assert (int(second.id) - int(first.id)) == 1 and first.id.isdigit()
    assert first.recorded_at is not None and first.recorded_at.utcoffset() is not None
    assert service.get_event(first.id, store=s) == first


def test_full_event_round_trips(s):
    event = make("a", sources=[SourceRef(kind="article", ref="art 72", version="2014")],
                 calculation=Calculation(name="j120", version="1", inputs={"d": 1}, output=121),
                 action="human.confirmed",
                 validation=Validation(by="u1", at=NOW, decision="confirmed"),
                 details={"day": date(2026, 11, 27), "n": [1, {"k": "v"}]})
    stored = service.record(event, store=s)
    assert stored.details == {"day": "2026-11-27", "n": [1, {"k": "v"}]}
    got = service.get_event(stored.id, store=s)
    assert got == stored
    assert got.sources == event.sources and got.calculation == event.calculation
    assert got.validation == event.validation
    assert got.at == NOW and got.human_confirmed


def test_same_key_returns_existing_entry(s):
    first = service.record(make("a", details={"x": 1}), store=s)
    again = service.record(make("a", details={"x": 2}, target="tender:9"), store=s)
    assert again == first
    assert len(service.list_events(store=s)) == 1
    assert service.existing_keys(["a"], store=s) == {"a"}


def test_bf18_action_without_validation_is_refused_and_not_stored(s):
    with pytest.raises(AuditRejected):
        service.record(make("a", action="proc_or.awarded"), store=s)
    assert service.list_events(store=s) == []
    assert service.existing_keys(["a"], store=s) == set()


def test_list_order_filters_and_limit_bounds(s):
    service.record(make("a", target="tender:1", module="m1"), store=s)
    service.record(make("b", target="tender:2", module="m1"), store=s)
    service.record(make("c", target="tender:1", module="m2", at=datetime(2020, 1, 1, tzinfo=UTC)), store=s)
    assert [e.dedupe_key for e in service.list_events(store=s)] == ["c", "b", "a"]  # by id, not by at
    assert [e.dedupe_key for e in service.list_events("tender:1", store=s)] == ["c", "a"]
    assert [e.dedupe_key for e in service.list_events(module="m1", store=s)] == ["b", "a"]
    assert [e.dedupe_key for e in service.list_events("tender:1", module="m1", store=s)] == ["a"]
    assert len(service.list_events(limit=2, store=s)) == 2
    for bad in (0, 1001, -1):
        with pytest.raises(ValueError):
            service.list_events(limit=bad, store=s)
    assert len(service.list_events(limit=1, store=s)) == 1
    assert len(service.list_events(limit=1000, store=s)) == 3


def test_get_event_bad_ids(s):
    service.record(make("a"), store=s)
    for bad in ("abc", "0", "-1", "", "01", "9223372036854775808"):
        assert service.get_event(bad, store=s) is None
    assert service.get_event("9223372036854775807", store=s) is None
    assert service.get_event(service.list_events(store=s)[0].id, store=s) is not None


def test_existing_keys_empty_partial_and_chunked(s):
    service.record(make("a"), store=s)
    assert service.existing_keys([], store=s) == set()
    assert service.existing_keys(["a", "zz"], store=s) == {"a"}
    many = [f"missing-{i}" for i in range(2500)] + ["a"]
    assert s.existing(many) == {"a"}


def test_health_ok(s):
    service.record(make("a"), store=s)
    h = service.health(store=s)
    assert h.status == "ok" and h.db_schema == "audit"  # the reported name comes from the setting (memory here)
    assert s.ping() == {"store": "db"}


def test_concurrent_same_key_stores_one_row(engine):
    stores = [SqlAuditStore(engine), SqlAuditStore(engine)]
    barrier = threading.Barrier(2)
    results, errors = [], []

    def work(store):
        try:
            barrier.wait()
            results.append(service.record(make("same"), store=store))
        except Exception as e:  # collected for the assertion below
            errors.append(type(e).__name__)

    threads = [threading.Thread(target=work, args=(st,)) for st in stores]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert results[0] == results[1]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit.events")).scalar_one() == 1


def _refused(engine, sql):
    with pytest.raises(DBAPIError) as info:
        with engine.begin() as conn:
            conn.execute(text(sql))
    assert info.value.orig.sqlstate == "42501"


def test_update_delete_truncate_are_refused(engine, s):
    stored = service.record(make("a"), store=s)
    for sql in ("UPDATE audit.events SET actor = 'x'",
                "DELETE FROM audit.events",
                "TRUNCATE audit.events",
                "UPDATE audit.events SET actor = 'x' WHERE id = -1"):
        _refused(engine, sql)
    assert service.list_events(store=s) == [stored]


def test_downgrade_then_upgrade_round_trip(engine):
    migrations.downgrade(engine=engine)
    migrations.upgrade(engine=engine)
    s = SqlAuditStore(engine)
    service.record(make("a"), store=s)
    _refused(engine, "DELETE FROM audit.events")
    _refused(engine, "TRUNCATE audit.events")
    assert service.existing_keys(["a"], store=s) == {"a"}


def test_unmigrated_database_gives_clear_error():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            with pytest.raises(RuntimeError, match="kernel.migrations upgrade"):
                SqlAuditStore(eng).list(None, None, 10)
        finally:
            eng.dispose()
