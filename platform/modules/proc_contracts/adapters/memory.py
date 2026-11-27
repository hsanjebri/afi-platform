"""In-memory store (tests, what-if scratch copies). Same interface as the SQL store."""
from collections.abc import Iterable

from modules.proc_contracts.contract import PlanItem, RecordedEvent, TenderLot


class InMemoryRepository:
    def __init__(self, lots: Iterable[TenderLot], plan: Iterable[PlanItem] = ()):
        self.lots = {t.id: t for t in lots}
        self.plan = list(plan)
        self.events: list[RecordedEvent] = []

    def list_lots(self) -> list[TenderLot]:
        return list(self.lots.values())

    def list_plan(self) -> list[PlanItem]:
        return list(self.plan)

    def apply_event(self, lot: TenderLot, record: RecordedEvent) -> RecordedEvent:
        saved = record.model_copy(update={"id": len(self.events) + 1})
        self.lots[lot.id] = lot
        self.events.append(saved)
        return saved

    def list_events(self, lot_id: str | None = None) -> list[RecordedEvent]:
        return [e for e in self.events if lot_id is None or e.lot_id == lot_id]
