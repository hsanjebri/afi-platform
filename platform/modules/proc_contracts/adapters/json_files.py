"""Read-only storage straight from data/rassed/clean (tests, demo without Docker)."""
import json
from pathlib import Path

from kernel.config import get_settings
from modules.proc_contracts.contract import (
    AlertHistoryEntry, Bid, CommitteeSession, PlanItem, PlanLinkDecision, ReadOnlyStore, RecordedEntry, RecordedEvent,
    StoredAlert,
    TenderLocation, TenderLot,
)


class JsonRepository:
    """Read-only, straight from data/rassed/clean (tests, demo without Docker)."""

    def __init__(self, clean_dir: Path | None = None):
        self.clean_dir = clean_dir or get_settings().clean_dir

    def list_lots(self) -> list[TenderLot]:
        rows = json.loads((self.clean_dir / "tenders_2026.json").read_text(encoding="utf-8"))
        return TenderLot.from_clean_rows(rows)

    def list_plan(self) -> list[PlanItem]:
        data = json.loads((self.clean_dir / "plan_2026.json").read_text(encoding="utf-8"))
        return PlanItem.from_clean(data)

    def apply_event(self, lot: TenderLot, record: RecordedEvent) -> RecordedEvent:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "enregistrer les étapes avec la base (RASSED_TENDER_SOURCE=db)")

    def list_events(self, lot_id: str | None = None) -> list[RecordedEvent]:
        return []  # no events without a database

    # ---- stored alerts: nothing is stored without a database ----
    def list_stored_alerts(self) -> list[StoredAlert]:
        return []

    def get_alert(self, alert_id: int) -> StoredAlert | None:
        return None

    def save_alerts(self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]]) -> list[StoredAlert]:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "les alertes ne sont enregistrées qu'avec la base (RASSED_TENDER_SOURCE=db)")

    def save_alerts_with_history(
        self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]],
    ) -> list[tuple[StoredAlert, list[AlertHistoryEntry]]]:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "les alertes ne sont enregistrées qu'avec la base (RASSED_TENDER_SOURCE=db)")

    def alert_history(self, alert_id: int) -> list[AlertHistoryEntry]:
        return []

    def append_alert_history(self, alert_id: int, entries: list[AlertHistoryEntry]) -> list[AlertHistoryEntry]:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "les alertes ne sont enregistrées qu'avec la base (RASSED_TENDER_SOURCE=db)")

    # ---- tender locations: proposals only, nothing validated without a database ----
    def list_locations(self) -> list[TenderLocation]:
        return []

    def add_location(self, location: TenderLocation) -> TenderLocation:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "valider une localisation avec la base (RASSED_TENDER_SOURCE=db)")

    # ---- plan links: proposals only, nothing decided without a database ----
    def list_plan_links(self) -> list[PlanLinkDecision]:
        return []

    def add_plan_link(self, decision: PlanLinkDecision) -> PlanLinkDecision:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "décider d'un lien avec le plan avec la base (RASSED_TENDER_SOURCE=db)")

    # ---- bids and committee sessions: nothing is recorded without a database ----
    def add_bid(self, bid: Bid) -> Bid:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "enregistrer une offre avec la base (RASSED_TENDER_SOURCE=db)")

    def list_bids(self, lot_id: str) -> list[Bid]:
        return []

    def add_committee_session(self, session: CommitteeSession) -> CommitteeSession:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "enregistrer une séance avec la base (RASSED_TENDER_SOURCE=db)")

    def list_committee_sessions(self, lot_id: str | None = None) -> list[CommitteeSession]:
        return []
    # ---- contract record: nothing is recorded without a database ----
    def list_entries(self, lot_id: str | None = None) -> list[RecordedEntry]:
        return []

    def add_entry(self, entry: RecordedEntry) -> RecordedEntry:
        raise ReadOnlyStore("RASSED_TENDER_SOURCE=json est en lecture seule : "
                            "enregistrer le dossier du marché avec la base (RASSED_TENDER_SOURCE=db)")
