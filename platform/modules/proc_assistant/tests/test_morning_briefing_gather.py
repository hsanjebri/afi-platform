"""Fact gathering (#88) over the memory store and the real proc_or: yesterday is a snapshot, one seed."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from modules.proc_assistant import morning_briefing as mb
from modules.proc_contracts import contract as contracts
from modules.proc_or import contract as or_contract

AS_OF = date(2026, 12, 1)
SETTINGS = or_contract.ORSettings(n_runs=200, seed=42)


def make_lot(n: int, opening_offset: int) -> contracts.TenderLot:
    opening = datetime.combine(AS_OF + timedelta(days=opening_offset), datetime.min.time())
    return contracts.TenderLot(id=f"{n}.1", n=n, lot_index=1, status="published", opening=opening,
                               j60=opening + timedelta(days=61), j120_minus_45=opening + timedelta(days=76),
                               j90=opening + timedelta(days=91), j120=opening + timedelta(days=121))


@pytest.fixture
def world(monkeypatch):
    tenders = [make_lot(1, -120), make_lot(2, -118)]
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: tenders)
    monkeypatch.setattr(contracts, "alerts_changed_on", lambda as_of: [])
    monkeypatch.setattr(or_contract, "save_all", lambda *a, **k: [])
    calls = []
    original = or_contract.lot_risks_and_steps

    def spy(lot_ids, settings=None, lots=None, as_of=None):
        calls.append(SimpleNamespace(lot_ids=list(lot_ids), lots=lots, as_of=as_of, settings=settings))
        return original(lot_ids, settings, lots=lots, as_of=as_of)

    monkeypatch.setattr(or_contract, "lot_risks_and_steps", spy)
    return SimpleNamespace(tenders=tenders, calls=calls)


def test_yesterday_uses_snapshot_and_as_of_minus_one(world):
    mb.gather_briefing_facts(AS_OF, settings=SETTINGS)
    today, yesterday = world.calls
    assert today.as_of == AS_OF and today.lots is world.tenders
    assert yesterday.as_of == AS_OF - timedelta(days=1)
    assert yesterday.lots == contracts.snapshot_as_of(world.tenders, AS_OF - timedelta(days=1))


def test_same_seed_both_days(world):
    mb.gather_briefing_facts(AS_OF, settings=SETTINGS)
    today, yesterday = world.calls
    assert today.settings.seed == yesterday.settings.seed == 42
