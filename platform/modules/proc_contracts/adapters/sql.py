"""PostgreSQL storage for proc_contracts (schema proc_contracts)."""
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, Date, DateTime, Engine, Float, ForeignKey, Identity, Index, Integer, MetaData,
    Numeric, String, Table, Text, delete, insert, select, update,
)
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from kernel.db import get_engine
from modules.proc_contracts.contract import (
    SCHEMA, Acceptance, AlertHistoryEntry, Amendment, Bid, BidReceived, CommitteeSession, CommitteeSessionEntry,
    EventRejected, ExecutionEvent, GuaranteeLodged, GuaranteeReleased, PaymentStatement, PhaseRejected, PlanItem, PlanLinkDecision,
    RecordedEntry, RecordedEvent, ServiceOrder, StoredAlert, TenderLocation, TenderLot,
)
from modules.proc_contracts.contract_record import subkind_of

metadata = MetaData(schema=SCHEMA)

_DATES = ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
          "commission_submission", "board_date", "signature_date", "registration_date",
          "j60", "j90", "j120", "j120_minus_45")
_TEXTS = ("lot", "reference", "kind", "nature", "commission_number", "commission_opinion",
          "board_number", "board_opinion", "awardee", "status")
# filled in on read from the object and tender_locations (#51), never stored on the lot
_LOCATION_FIELDS = {"zone", "governorate", "directorate", "location_status"}

tender_lots = Table(
    "tender_lots", metadata,
    Column("id", String(16), primary_key=True),
    Column("n", Integer, nullable=False, index=True),
    Column("lot_index", Integer),
    Column("row", Integer),
    Column("object", Text),
    Column("contract_days", Integer),
    Column("amount_tnd", Float),
    Column("evaluation_days", Integer),
    Column("days_left_to_j120", Integer),
    Column("dg_authorization_needed", Boolean),
    Column("board_after_j120", Boolean, nullable=False, default=False),
    Column("commission_file_complete", DateTime),  # proc_contracts_0003 (#69)
    *[Column(c, DateTime) for c in _DATES],
    *[Column(c, Text) for c in _TEXTS],
)

plan_items = Table(
    "plan_items", metadata,
    Column("id", String(32), primary_key=True),
    Column("n", Integer, nullable=False),
    Column("kind", String(16), nullable=False),
    Column("object", Text, nullable=False),
    Column("estimated_cost_kdt", Float),
    Column("duration_days", Integer),
    Column("method", Text),
    Column("procedure", Text),
    Column("funding", Text),
    Column("planned", JSON().with_variant(JSONB(), "postgresql")),
)

# append-only trace of every human-confirmed step (never deleted by a re-import)
lifecycle_events = Table(
    "lifecycle_events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("lot_id", String(16), nullable=False, index=True),
    Column("step", String(32), nullable=False),
    Column("on_date", Date, nullable=False),
    Column("previous", Date),
    Column("recorded_by", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("correction", Boolean, nullable=False, default=False),
    Column("note", Text),
    Column("status_before", Text, nullable=False),
    Column("status_after", Text, nullable=False),
    Column("flags", JSON().with_variant(JSONB(), "postgresql")),
)


# stored alerts (#47, #66): one row per (subject, milestone), level changes go to alert_history
alerts = Table(
    "alerts", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("alert_key", String(64), nullable=False, unique=True, index=True),  # unique index
    Column("lot_id", String(32), nullable=False, index=True),   # a lot id or a plan-line id
    Column("n", Integer, nullable=False),
    Column("milestone", String(40), nullable=False),
    Column("level", String(16), nullable=False),
    Column("due", Date, nullable=False),
    Column("days_left", Integer, nullable=False),
    Column("rule_id", String(64), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("rule_status", String(16), nullable=False),
    Column("source", Text, nullable=False),
    Column("message", Text, nullable=False),
    Column("audience", JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    Column("flags", JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    Column("legal_reference", JSON().with_variant(JSONB(), "postgresql")),
    Column("family", String(16), nullable=False, server_default="deadline"),
    Column("evidence", JSON().with_variant(JSONB(), "postgresql")),
    Column("status", String(16), nullable=False, index=True),
    Column("first_raised_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
    Column("resolved_at", DateTime(timezone=True)),
)

alert_history = Table(
    "alert_history", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("alert_id", Integer, ForeignKey(f"{SCHEMA}.alerts.id"), nullable=False, index=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("action", String(16), nullable=False),
    Column("by", Text),
    Column("note", Text),
)


# where a tender is, as validated by a person (#51): append-only, the latest row per tender wins
tender_locations = Table(
    "tender_locations", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("n", Integer, nullable=False, index=True),
    Column("zone", Text),
    Column("governorate", Text),
    Column("directorate", Text),
    Column("proposed_zone", Text),
    Column("proposed_governorate", Text),
    Column("validated_by", Text, nullable=False),
    Column("validated_at", DateTime(timezone=True), nullable=False),
    Column("note", Text),
)


# which annual-plan line a tender carries out, as decided by a person (#52): append-only, latest per tender wins
plan_links = Table(
    "plan_links", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("n", Integer, nullable=False, index=True),
    Column("plan_n", Integer),                      # None: the person said the tender has no plan line
    Column("proposed_plan_n", Integer),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", DateTime(timezone=True), nullable=False),
    Column("note", Text),
)


# the two phases before the award (#68), append-only: a re-import of the tracking sheet never touches them
bids = Table(
    "bids", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("lot_id", Text, nullable=False),
    Column("bidder_ref", Text, nullable=False),          # an opaque offer code, never a name, CIN or RNE
    Column("received_on", Date, nullable=False),
    Column("amount_tnd", Numeric(14, 3)),
    Column("recorded_by", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("note", Text),
    Index("ix_proc_contracts_bids_lot_id", "lot_id"),
)

committee_sessions = Table(
    "committee_sessions", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("body", Text, nullable=False),
    Column("number", Text, nullable=False),
    Column("held_on", Date, nullable=False),
    Column("lot_ids", ARRAY(Text), nullable=False),
    Column("recorded_by", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("note", Text),
    Index("ux_proc_contracts_committee_sessions_body_number", "body", "number", unique=True),
)


# the nine-phase contract record (#56): append-only, no foreign key (a re-import deletes the lots, not these)
record_entries = Table(
    "record_entries", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("lot_id", String(16), nullable=False, index=True),
    Column("n", Integer, nullable=False),                       # tender number when recorded
    Column("lot_label", Text),                                  # lot label as written by AFI when recorded
    Column("kind", String(24), nullable=False),
    Column("subkind", String(24)),                              # body, order, statement, acceptance, guarantee
    Column("phase", String(24), nullable=False),
    Column("on_date", Date, nullable=False),
    Column("amount", Numeric(18, 3)),                           # bid or statement amount, amendment delta, guarantee
    Column("days_delta", Integer),
    Column("number", Text),
    Column("of_entry", Integer),
    Column("details", JSON().with_variant(JSONB(), "postgresql")),   # bidder, opinion, with_reserves, reference
    Column("trigger", String(48)),
    Column("label", String(12), nullable=False),
    Column("recorded_by", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("correction", Boolean, nullable=False, default=False),
    Column("corrects", Integer),
    Column("note", Text),
    Column("flags", JSON().with_variant(JSONB(), "postgresql")),
)


def _entry_to_row(rec: RecordedEntry) -> dict:
    """One RecordedEntry as a table row. Amounts stay Decimal; the kind-specific text goes to `details`."""
    e = rec.entry
    amount = next((getattr(e, f) for f in ("amount_excl_vat", "amount", "amount_delta") if hasattr(e, f)), None)
    details = {k: v for k, v in {
        "bidder": getattr(e, "bidder", None), "opinion": getattr(e, "opinion", None),
        "with_reserves": getattr(e, "with_reserves", None), "reference": getattr(e, "reference", None),
    }.items() if v is not None}
    number = getattr(e, "number", None)
    return {"lot_id": e.lot_id, "n": rec.n, "lot_label": rec.lot_label, "kind": e.kind, "subkind": subkind_of(e),
            "phase": rec.phase, "on_date": e.on, "amount": amount, "days_delta": getattr(e, "days_delta", None),
            "number": None if number is None else str(number), "of_entry": getattr(e, "of_entry", None),
            "details": details or None, "trigger": rec.trigger, "label": e.label, "recorded_by": e.recorded_by,
            "recorded_at": rec.recorded_at, "correction": e.correction, "corrects": e.corrects, "note": e.note,
            "flags": list(rec.flags)}


def _row_to_entry(row) -> RecordedEntry:
    """The inverse of _entry_to_row: the typed model of the row's kind."""
    d = row["details"] or {}
    common = {"lot_id": row["lot_id"], "on": row["on_date"], "recorded_by": row["recorded_by"], "confirmed": True,
              "correction": row["correction"], "corrects": row["corrects"], "note": row["note"],
              "label": row["label"]}
    kind, sub, amount, number = row["kind"], row["subkind"], row["amount"], row["number"]
    if kind == "bid":
        entry = BidReceived(**common, bidder=d["bidder"], amount_excl_vat=amount)
    elif kind == "committee_session":
        entry = CommitteeSessionEntry(**common, body=sub, number=number, opinion=d.get("opinion"))
    elif kind == "service_order":
        entry = ServiceOrder(**common, order=sub, number=number)
    elif kind == "payment_statement":
        entry = PaymentStatement(**common, statement=sub, number=int(number), amount_excl_vat=amount)
    elif kind == "amendment":
        entry = Amendment(**common, number=int(number), amount_delta=amount, days_delta=row["days_delta"] or 0)
    elif kind == "acceptance":
        entry = Acceptance(**common, acceptance=sub, with_reserves=bool(d.get("with_reserves", False)))
    elif kind == "guarantee":
        entry = GuaranteeLodged(**common, guarantee=sub, amount=amount, reference=d.get("reference"))
    elif kind == "guarantee_release":
        entry = GuaranteeReleased(**common, of_entry=row["of_entry"])
    elif kind == "execution_event":
        entry = ExecutionEvent(**common, event=sub, of_entry=row["of_entry"])
    else:
        raise ValueError(f"unknown record entry kind: {kind}")
    return RecordedEntry(id=row["id"], entry=entry, n=row["n"], lot_label=row["lot_label"], phase=row["phase"],
                         trigger=row["trigger"], recorded_at=row["recorded_at"], flags=row["flags"] or [])


class SchemaNotMigrated(RuntimeError):
    """The proc_contracts tables do not exist: the migrations were not run."""


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise SchemaNotMigrated(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade"
            ) from exc
        raise


class SqlRepository:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def replace_all(self, lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, int]:
        with _migrated(), self.engine.begin() as conn:
            conn.execute(delete(tender_lots))
            conn.execute(delete(plan_items))
            if lots:
                conn.execute(insert(tender_lots), [t.model_dump(exclude=_LOCATION_FIELDS) for t in lots])
            if plan:
                conn.execute(insert(plan_items), [p.model_dump() for p in plan])
        return {"tender_lots": len(lots), "plan_items": len(plan)}

    def list_lots(self) -> list[TenderLot]:
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(select(tender_lots).order_by(tender_lots.c.row)).mappings()
            return [TenderLot(**r) for r in rows]

    def list_plan(self) -> list[PlanItem]:
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(select(plan_items).order_by(plan_items.c.id)).mappings()
            return [PlanItem(**r) for r in rows]

    def apply_event(self, lot: TenderLot, record: RecordedEvent) -> RecordedEvent:
        """Update the lot and append the event in one transaction."""
        row = record.model_dump(exclude={"id"})
        row["on_date"] = row.pop("on")
        with _migrated(), self.engine.begin() as conn:
            res = conn.execute(update(tender_lots).where(tender_lots.c.id == lot.id)
                               .values(**lot.model_dump(exclude={"id", *_LOCATION_FIELDS})))
            if res.rowcount != 1:
                raise EventRejected(f"lot inconnu en base : {lot.id}")
            new_id = conn.execute(insert(lifecycle_events).values(**row)
                                  .returning(lifecycle_events.c.id)).scalar_one()
        return record.model_copy(update={"id": new_id})

    def list_events(self, lot_id: str | None = None) -> list[RecordedEvent]:
        q = select(lifecycle_events).order_by(lifecycle_events.c.id)
        if lot_id is not None:
            q = q.where(lifecycle_events.c.lot_id == lot_id)
        with _migrated(), self.engine.connect() as conn:
            return [RecordedEvent(on=r["on_date"], **{k: v for k, v in r.items() if k != "on_date"})
                    for r in conn.execute(q).mappings()]

    # ---- stored alerts ----
    def list_stored_alerts(self) -> list[StoredAlert]:
        with _migrated(), self.engine.connect() as conn:
            return [StoredAlert(**r) for r in conn.execute(select(alerts).order_by(alerts.c.id)).mappings()]

    def get_alert(self, alert_id: int) -> StoredAlert | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(alerts).where(alerts.c.id == alert_id)).mappings().first()
        return StoredAlert(**row) if row else None

    def save_alerts(self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]]) -> list[StoredAlert]:
        return [a for a, _ in self.save_alerts_with_history(changes)]

    def save_alerts_with_history(
        self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]],
    ) -> list[tuple[StoredAlert, list[AlertHistoryEntry]]]:
        """Insert (id None) or update each alert and append its history, all in one transaction.
        Returns each alert with the history rows inserted by this call (ids set)."""
        saved = []
        with _migrated(), self.engine.begin() as conn:
            for alert, entries in changes:
                row = alert.model_dump(mode="json", exclude={"id"})
                # keep real date / datetime objects for the typed columns
                row |= {k: getattr(alert, k) for k in ("due", "first_raised_at", "last_seen_at", "resolved_at")}
                if alert.id is None:
                    new_id = conn.execute(insert(alerts).values(**row).returning(alerts.c.id)).scalar_one()
                    alert = alert.model_copy(update={"id": new_id})
                else:
                    res = conn.execute(update(alerts).where(alerts.c.id == alert.id).values(**row))
                    if res.rowcount != 1:
                        raise LookupError(f"stored alert {alert.id} vanished")
                inserted = []
                for e in entries:
                    values = e.model_dump(exclude={"id"}) | {"alert_id": alert.id}
                    new_hid = conn.execute(
                        insert(alert_history).values(**values).returning(alert_history.c.id)).scalar_one()
                    inserted.append(e.model_copy(update={"id": new_hid, "alert_id": alert.id}))
                saved.append((alert, inserted))
        return saved

    def append_alert_history(self, alert_id: int, entries: list[AlertHistoryEntry]) -> list[AlertHistoryEntry]:
        """History rows only, in one transaction: the alert row is not rewritten, so an acknowledgement
        made meanwhile is kept (notifications, #47)."""
        rows = []
        with _migrated(), self.engine.begin() as conn:
            for e in entries:
                values = e.model_dump(exclude={"id"}) | {"alert_id": alert_id}
                new_id = conn.execute(insert(alert_history).values(**values).returning(alert_history.c.id)).scalar_one()
                rows.append(e.model_copy(update={"id": new_id, "alert_id": alert_id}))
        return rows

    def alert_history(self, alert_id: int) -> list[AlertHistoryEntry]:
        q = select(alert_history).where(alert_history.c.alert_id == alert_id).order_by(alert_history.c.id)
        with _migrated(), self.engine.connect() as conn:
            return [AlertHistoryEntry(**r) for r in conn.execute(q).mappings()]

    # ---- tender locations (#51) ----
    def list_locations(self) -> list[TenderLocation]:
        with _migrated(), self.engine.connect() as conn:
            q = select(tender_locations).order_by(tender_locations.c.id)
            return [TenderLocation(**r) for r in conn.execute(q).mappings()]

    def add_location(self, location: TenderLocation) -> TenderLocation:
        with _migrated(), self.engine.begin() as conn:
            new_id = conn.execute(insert(tender_locations).values(**location.model_dump(exclude={"id"}))
                                  .returning(tender_locations.c.id)).scalar_one()
        return location.model_copy(update={"id": new_id})

    # ---- plan links (#52) ----
    def list_plan_links(self) -> list[PlanLinkDecision]:
        with _migrated(), self.engine.connect() as conn:
            q = select(plan_links).order_by(plan_links.c.id)
            return [PlanLinkDecision(**r) for r in conn.execute(q).mappings()]

    def add_plan_link(self, decision: PlanLinkDecision) -> PlanLinkDecision:
        with _migrated(), self.engine.begin() as conn:
            new_id = conn.execute(insert(plan_links).values(**decision.model_dump(exclude={"id"}))
                                  .returning(plan_links.c.id)).scalar_one()
        return decision.model_copy(update={"id": new_id})

    # ---- bids and committee sessions (#68): append-only ----
    def add_bid(self, bid: Bid) -> Bid:
        values = bid.model_dump(exclude={"id", "confidential"})
        with _migrated(), self.engine.begin() as conn:
            new_id = conn.execute(insert(bids).values(**values).returning(bids.c.id)).scalar_one()
        return bid.model_copy(update={"id": new_id})

    def list_bids(self, lot_id: str) -> list[Bid]:
        q = select(bids).where(bids.c.lot_id == lot_id).order_by(bids.c.id)
        with _migrated(), self.engine.connect() as conn:
            return [Bid(**r) for r in conn.execute(q).mappings()]

    def add_committee_session(self, session: CommitteeSession) -> CommitteeSession:
        try:
            with _migrated(), self.engine.begin() as conn:
                new_id = conn.execute(insert(committee_sessions).values(**session.model_dump(exclude={"id"}))
                                      .returning(committee_sessions.c.id)).scalar_one()
        except IntegrityError as exc:       # the unique index: another person recorded this session first
            if isinstance(exc.orig, psycopg.errors.UniqueViolation):
                raise PhaseRejected(f"la séance {session.number} de cet organe est déjà enregistrée") from None
            raise
        return session.model_copy(update={"id": new_id})

    def list_committee_sessions(self, lot_id: str | None = None) -> list[CommitteeSession]:
        q = select(committee_sessions).order_by(committee_sessions.c.id)
        if lot_id is not None:
            q = q.where(committee_sessions.c.lot_ids.contains([lot_id]))
        with _migrated(), self.engine.connect() as conn:
            return [CommitteeSession(**r) for r in conn.execute(q).mappings()]
    # ---- contract record entries (#56) ----
    def list_entries(self, lot_id: str | None = None) -> list[RecordedEntry]:
        q = select(record_entries).order_by(record_entries.c.id)
        if lot_id is not None:
            q = q.where(record_entries.c.lot_id == lot_id)
        with _migrated(), self.engine.connect() as conn:
            return [_row_to_entry(r) for r in conn.execute(q).mappings()]

    def add_entry(self, entry: RecordedEntry) -> RecordedEntry:
        with _migrated(), self.engine.begin() as conn:
            new_id = conn.execute(insert(record_entries).values(**_entry_to_row(entry))
                                  .returning(record_entries.c.id)).scalar_one()
        return entry.model_copy(update={"id": new_id})
