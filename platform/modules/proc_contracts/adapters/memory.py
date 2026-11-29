"""In-memory store (tests, what-if scratch copies). Same interface as the SQL store."""
from collections.abc import Iterable

from modules.proc_contracts.contract import (
    AlertHistoryEntry, Bid, CommitteeSession, PhaseRejected, PlanItem, PlanLinkDecision, RecordedEntry, RecordedEvent,
    StoredAlert, TenderLocation, TenderLot,
)


class InMemoryRepository:
    def __init__(self, lots: Iterable[TenderLot], plan: Iterable[PlanItem] = ()):
        self.lots = {t.id: t for t in lots}
        self.plan = list(plan)
        self.events: list[RecordedEvent] = []
        self.alerts: dict[int, StoredAlert] = {}
        self.history: list[AlertHistoryEntry] = []
        self.locations: list[TenderLocation] = []
        self.plan_links: list[PlanLinkDecision] = []
        self.bids: list[Bid] = []
        self.sessions: list[CommitteeSession] = []
        self.entries: list[RecordedEntry] = []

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

    # ---- stored alerts ----
    def list_stored_alerts(self) -> list[StoredAlert]:
        return [self.alerts[k] for k in sorted(self.alerts)]

    def get_alert(self, alert_id: int) -> StoredAlert | None:
        return self.alerts.get(alert_id)

    def save_alerts(self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]]) -> list[StoredAlert]:
        return [a for a, _ in self.save_alerts_with_history(changes)]

    def save_alerts_with_history(
        self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]],
    ) -> list[tuple[StoredAlert, list[AlertHistoryEntry]]]:
        """Insert (id None) or replace each alert, then append its history entries.
        Returns each alert with the history rows inserted by this call."""
        saved = []
        for alert, entries in changes:
            if alert.id is None:
                if any(a.alert_key == alert.alert_key for a in self.alerts.values()):
                    raise ValueError(f"duplicate alert_key {alert.alert_key}")  # same rule as the unique index
                alert = alert.model_copy(update={"id": max(self.alerts, default=0) + 1})
            self.alerts[alert.id] = alert
            inserted = []
            for e in entries:
                row = e.model_copy(update={"id": len(self.history) + 1, "alert_id": alert.id})
                self.history.append(row)
                inserted.append(row)
            saved.append((alert, inserted))
        return saved

    def alert_history(self, alert_id: int) -> list[AlertHistoryEntry]:
        return [e for e in self.history if e.alert_id == alert_id]

    def append_alert_history(self, alert_id: int, entries: list[AlertHistoryEntry]) -> list[AlertHistoryEntry]:
        """History rows only: the alert itself is left as it is (notifications, #47)."""
        if alert_id not in self.alerts:
            raise LookupError(f"stored alert {alert_id} vanished")
        rows = [e.model_copy(update={"id": len(self.history) + 1 + i, "alert_id": alert_id})
                for i, e in enumerate(entries)]
        self.history.extend(rows)
        return rows

    def replace_all(self, lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, int]:
        """Same contract as the SQL store: lots and plan replaced, events and alerts kept."""
        self.lots = {t.id: t for t in lots}
        self.plan = list(plan)
        return {"tender_lots": len(lots), "plan_items": len(plan)}

    # ---- tender locations (#51): append-only ----
    def list_locations(self) -> list[TenderLocation]:
        return list(self.locations)

    def add_location(self, location: TenderLocation) -> TenderLocation:
        saved = location.model_copy(update={"id": len(self.locations) + 1})
        self.locations.append(saved)
        return saved

    # ---- plan links (#52): append-only ----
    def list_plan_links(self) -> list[PlanLinkDecision]:
        return list(self.plan_links)

    def add_plan_link(self, decision: PlanLinkDecision) -> PlanLinkDecision:
        saved = decision.model_copy(update={"id": len(self.plan_links) + 1})
        self.plan_links.append(saved)
        return saved

    # ---- bids and committee sessions (#68): append-only, kept by a re-import ----
    def add_bid(self, bid: Bid) -> Bid:
        saved = bid.model_copy(update={"id": len(self.bids) + 1})
        self.bids.append(saved)
        return saved

    def list_bids(self, lot_id: str) -> list[Bid]:
        return [b for b in self.bids if b.lot_id == lot_id]

    def add_committee_session(self, session: CommitteeSession) -> CommitteeSession:
        if any((s.body, s.number) == (session.body, session.number) for s in self.sessions):
            raise PhaseRejected(f"la séance {session.number} de cet organe est déjà enregistrée")  # the unique index
        saved = session.model_copy(update={"id": len(self.sessions) + 1})
        self.sessions.append(saved)
        return saved

    def list_committee_sessions(self, lot_id: str | None = None) -> list[CommitteeSession]:
        return [s for s in self.sessions if lot_id is None or lot_id in s.lot_ids]
    # ---- contract record entries (#56): append-only, a re-import never touches them ----
    def list_entries(self, lot_id: str | None = None) -> list[RecordedEntry]:
        return [e for e in self.entries if lot_id is None or e.entry.lot_id == lot_id]

    def add_entry(self, entry: RecordedEntry) -> RecordedEntry:
        saved = entry.model_copy(update={"id": len(self.entries) + 1})
        self.entries.append(saved)
        return saved
