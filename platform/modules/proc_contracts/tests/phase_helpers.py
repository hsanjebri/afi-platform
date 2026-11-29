"""Fixtures shared by the bids and committee-session tests (#68). Synthetic lots only."""
from datetime import date, timedelta

import pytest

from modules.audit import contract as audit
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import BidRecord, CommitteeSessionRecord
from modules.proc_contracts.tests.helpers import AS_OF, lot

OPENING_OFFSET = -5          # lots 1 and 2 opened five days before AS_OF; lot 3 has no opening date yet


def day(offset: int) -> date:
    return AS_OF + timedelta(days=offset)


def lots():
    return [lot(1, "opened", opening=OPENING_OFFSET), lot(2, "opened", lot_index=1, opening=OPENING_OFFSET),
            lot(2, "opened", lot_index=2, opening=OPENING_OFFSET), lot(3, "not_launched")]


def make_repo() -> InMemoryRepository:
    return InMemoryRepository(lots())


def bid(**over) -> BidRecord:
    data = dict(lot_id="1", bidder_ref="OFF-001", received_on=day(OPENING_OFFSET), recorded_by="u1", confirmed=True)
    return BidRecord(**(data | over))


def session(**over) -> CommitteeSessionRecord:
    data = dict(body="evaluation", number="2026/14", held_on=day(-1), lot_ids=["1"], recorded_by="u1", confirmed=True)
    return CommitteeSessionRecord(**(data | over))


@pytest.fixture
def repo():
    return make_repo()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    """Never write to the shared audit store; keep what would have been written."""
    written = []

    def record(event):
        audit.check_event(event)
        written.append(event)
        return event

    monkeypatch.setattr(audit, "record", record)
    return written
