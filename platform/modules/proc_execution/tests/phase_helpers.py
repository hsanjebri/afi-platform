"""Fixtures shared by the nine-phase tests of proc_execution (#68): a memory store, one sample contract, a helper."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from modules.audit import contract as audit
from modules.proc_execution import service
from modules.proc_execution.adapters.memory import MemoryPhaseStore

AS_OF = date(2026, 11, 27)
NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
REF = "S-01"                      # a labelled sample contract (« simulé »), 1 200 000 TND excluding VAT
SAMPLE_AMOUNT = Decimal("1200000")
NEW_REF = "NEW-1"                 # a contract recorded through the signed-contract phase


def day(offset: int) -> date:
    return AS_OF + timedelta(days=offset)


@pytest.fixture
def store():
    return MemoryPhaseStore()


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


@pytest.fixture(autouse=True)
def known_lots(monkeypatch):
    """The tender lookup of the signed-contract phase: lots 11 and 12.1 exist, nothing else."""
    from modules.proc_contracts import contract as tenders
    from modules.proc_contracts.contract import TenderLot

    def get_tender(n):
        return {11: [TenderLot(id="11", n=11, status="signed")],
                12: [TenderLot(id="12.1", n=12, lot_index=1, status="signed")]}.get(n, [])

    monkeypatch.setattr(tenders, "get_tender", get_tender)


def record(rec, store, *, as_of=AS_OF, confirmed=True, user_id="u1", user_name="Service technique"):
    """One confirmed recording through the service, on the memory store."""
    return service.record_phase(rec, user_id=user_id, user_name=user_name, confirmed=confirmed,
                                as_of=as_of, now=NOW, store=store)
