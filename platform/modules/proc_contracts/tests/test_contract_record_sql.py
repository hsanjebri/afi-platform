"""The contract record on PostgreSQL (#56): migrated temporary database, synthetic lots and amounts only."""
from decimal import Decimal

import pytest
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts import service
from modules.proc_contracts.adapters.sql import SqlRepository
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import (
    LOT, amendment, bid, fill_settled, guarantee, order, record, release, session, signed_lot, statement,
)

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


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
def repo(engine):
    r = SqlRepository(engine)
    r.replace_all([signed_lot()], [])
    return r


def test_amounts_round_trip_exactly_as_decimals(repo):
    saved = record(repo, statement(amount="12345.678"))
    (back,) = SqlRepository(repo.engine).list_entries(LOT)
    assert back.entry.amount_excl_vat == Decimal("12345.678") and isinstance(back.entry.amount_excl_vat, Decimal)
    assert back.id == saved.id and back.recorded_at.tzinfo is not None and back.lot_label == "Lot 1"


def test_every_kind_survives_a_round_trip(repo):
    fill_settled(repo)
    stored = SqlRepository(repo.engine).list_entries(LOT)
    assert len(stored) == 13
    assert {e.entry.kind for e in stored} == {"bid", "committee_session", "service_order", "payment_statement",
                                              "amendment", "acceptance", "guarantee", "guarantee_release"}
    assert [e.model_dump() for e in stored] == [e.model_dump() for e in repo.list_entries(LOT)]


def test_the_record_computed_from_sql_matches_the_done_when(repo):
    fill_settled(repo)
    rec = service.contract_record(LOT, AS_OF, SqlRepository(repo.engine))
    assert rec.stage == "settled" and rec.total_paid == Decimal("105000.500")
    assert rec.current_amount == Decimal("105000.500") and rec.current_days == 210


def test_a_correction_keeps_both_rows(repo):
    first = record(repo, statement(amount="1000.000"))
    fixed = record(repo, statement(amount="1500.000", correction=True, corrects=first.id, note="montant saisi à tort"))
    with repo.engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM proc_contracts.record_entries")).scalar() == 2
    listed = {e.id: e for e in service.list_entries(LOT, SqlRepository(repo.engine))}
    assert listed[first.id].superseded_by == fixed.id and listed[fixed.id].superseded_by is None


def test_entries_are_append_only_no_foreign_key_to_the_lots(repo):
    record(repo, order(on=-90))
    repo.replace_all([], [])                                              # the lot vanishes from the file
    assert len(SqlRepository(repo.engine).list_entries(LOT)) == 1
    with repo.engine.connect() as c:
        fks = c.execute(text("SELECT count(*) FROM information_schema.table_constraints WHERE "
                             "table_schema='proc_contracts' AND table_name='record_entries' "
                             "AND constraint_type='FOREIGN KEY'")).scalar()
    assert fks == 0


def test_other_lots_are_not_returned(repo):
    repo.replace_all([signed_lot(), signed_lot().model_copy(update={"id": "12"})], [])
    record(repo, bid())
    assert SqlRepository(repo.engine).list_entries("12") == []


def test_guarantee_release_links_to_the_lodged_entry(repo):
    held = record(repo, guarantee())
    rel = record(repo, release(held.id))
    assert SqlRepository(repo.engine).list_entries(LOT)[-1].entry.of_entry == held.id == rel.entry.of_entry


def test_session_and_bid_details_round_trip(repo):
    record(repo, bid(bidder="Entreprise é", amount="1.000"))
    record(repo, session(opinion="reserved"))
    got = {e.entry.kind: e.entry for e in SqlRepository(repo.engine).list_entries(LOT)}
    assert got["bid"].bidder == "Entreprise é" and got["committee_session"].opinion == "reserved"


def test_amendment_days_and_amount_round_trip(repo):
    record(repo, amendment(amount_delta="-250.125", days_delta=-5))
    (e,) = SqlRepository(repo.engine).list_entries(LOT)
    assert (e.entry.amount_delta, e.entry.days_delta) == (Decimal("-250.125"), -5)
