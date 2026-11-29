"""Bids and committee sessions on PostgreSQL: the migration matches the adapter, a round trip, a re-import (#68)."""
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import inspect

from kernel.db import db_available
from kernel.migrations import upgrade
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts import service
from modules.proc_contracts.adapters import sql
from modules.proc_contracts.contract import SCHEMA, PhaseRejected, phase_tables, PRE_AWARD_PHASES
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.phase_helpers import OPENING_OFFSET, bid, day, lots, session, trail  # noqa: F401
from modules.proc_contracts.tests.test_baseline_migration import table_differences

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def test_phase_tables_match_migration(engine):
    for table in (sql.bids, sql.committee_sessions):
        assert table_differences(engine, table) == []
    assert set(phase_tables().values()) == {f"{SCHEMA}.{t}" for t in PRE_AWARD_PHASES.values()}
    assert {"bids", "committee_sessions"} <= set(inspect(engine).get_table_names(schema=SCHEMA))


def test_bid_and_session_round_trip(engine):
    repo = sql.SqlRepository(engine)
    repo.replace_all(lots(), [])
    saved = service.record_bid(bid(amount_tnd=Decimal("125000.500"), note="déposée"), AS_OF, repo, now=NOW)
    again = service.record_bid(bid(bidder_ref="OFF-002", amount_tnd=None), AS_OF, repo, now=NOW)
    held = service.record_committee_session(session(lot_ids=["1", "2.1"], held_on=day(-1)), AS_OF, repo, now=NOW)
    assert (saved.id, again.id) == (1, 2)
    assert service.list_bids("1", repo) == [saved, again]
    assert saved.amount_tnd == Decimal("125000.500") and saved.received_on == day(OPENING_OFFSET)
    assert service.list_bids("2.1", repo) == []
    assert service.list_committee_sessions("2.1", repo) == [held]
    assert service.list_committee_sessions("2.2", repo) == []
    assert service.list_committee_sessions(None, repo)[0].lot_ids == ["1", "2.1"]
    # the unique index stands behind the service check: a second writer cannot duplicate (body, number)
    with pytest.raises(PhaseRejected, match="déjà enregistrée"):
        repo.add_committee_session(held.model_copy(update={"id": None}))
    # a re-import replaces the lots and plan only
    repo.replace_all(lots(), [])
    assert service.list_bids("1", repo) == [saved, again]
    assert service.list_committee_sessions(None, repo) == [held]
