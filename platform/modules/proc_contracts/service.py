"""proc_contracts implementation: store choice, life-cycle events, alerts."""
from collections.abc import Sequence
import logging
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Protocol
from zoneinfo import ZoneInfo

from kernel.config import get_settings
from kernel.events import Event, bus
from kernel.health import ModuleHealth
from modules.proc_contracts.contract import (
    EVENT_ORDER, SCHEMA, SEVERITY, STEPS, Alert, AlertChange, AlertFamily, AlertHistoryEntry, AlertLevel, AlertNotFound,
    AlertRejected, AlertStatus, AlertSyncReport, AuditRepairReport, Bid, BidRecord, CommitteeSession,
    CommitteeSessionRecord, ContractRecord, IntegrityView, EntryRejected, EventRejected, LegalReference, LifecycleEvent,
    LocationChange, LocationRejected, LocationStatus, PhaseRejected, PlanItem, PlanLine, PlanLineCheck,
    PlanLinkChange, PlanLinkDecision, PlanLinkRejected, PlanMatch, PlanMatchReport, RecordEntry, RecordedEntry,
    RecordedEvent, StepGap, UnmatchedPlanLine, ReplaceReport, StepConflict, StoredAlert, TenderLocation, TenderLot,
    TenderStatus,
)
from modules.audit import contract as audit
from modules.audit.contract import ActorKind
from modules.identity.contract import SessionRef
from modules.proc_contracts import audit_trail
from modules.proc_contracts import contract_record as cr
from modules.proc_contracts import plan_matching as pm
from modules.proc_contracts.locations import locate, normalise_field
from modules.proc_rules import contract as rules

log = logging.getLogger(__name__)


class Repository(Protocol):
    def list_lots(self) -> list[TenderLot]: ...
    def list_plan(self) -> list[PlanItem]: ...
    def replace_all(self, lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, int]: ...
    def apply_event(self, lot: TenderLot, record: RecordedEvent) -> RecordedEvent: ...
    def list_events(self, lot_id: str | None = None) -> list[RecordedEvent]: ...
    def list_stored_alerts(self) -> list[StoredAlert]: ...
    def get_alert(self, alert_id: int) -> StoredAlert | None: ...
    def save_alerts(self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]]) -> list[StoredAlert]: ...
    def save_alerts_with_history(
        self, changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]],
    ) -> list[tuple[StoredAlert, list[AlertHistoryEntry]]]: ...
    def alert_history(self, alert_id: int) -> list[AlertHistoryEntry]: ...
    def append_alert_history(self, alert_id: int, entries: list[AlertHistoryEntry]) -> list[AlertHistoryEntry]: ...
    def list_locations(self) -> list[TenderLocation]: ...
    def add_location(self, location: TenderLocation) -> TenderLocation: ...
    def list_plan_links(self) -> list[PlanLinkDecision]: ...
    def add_plan_link(self, decision: PlanLinkDecision) -> PlanLinkDecision: ...
    def add_bid(self, bid: Bid) -> Bid: ...
    def list_bids(self, lot_id: str) -> list[Bid]: ...
    def add_committee_session(self, session: CommitteeSession) -> CommitteeSession: ...
    def list_committee_sessions(self, lot_id: str | None = None) -> list[CommitteeSession]: ...
    def list_entries(self, lot_id: str | None = None) -> list[RecordedEntry]: ...
    def add_entry(self, entry: RecordedEntry) -> RecordedEntry: ...


def repository() -> Repository:
    if get_settings().tender_source == "json":
        from modules.proc_contracts.adapters.json_files import JsonRepository
        return JsonRepository()
    from modules.proc_contracts.adapters.sql import SqlRepository
    return SqlRepository()


def replace_all(lots: list[TenderLot], plan: list[PlanItem], repo: Repository | None = None,
                as_of: date | None = None) -> ReplaceReport:
    """Re-import: recorded step dates are put back on the imported lots before they are written (#65)."""
    if repo is None:
        from modules.proc_contracts.adapters.sql import SqlRepository
        repo = SqlRepository()
    merged, reapplied, conflicts, orphans = reapply_recorded_steps(
        lots, repo.list_events(), as_of or get_settings().today())
    orphan_entries = sorted({e.entry.lot_id for e in repo.list_entries()} - {t.id for t in lots})
    counts = repo.replace_all(merged, plan)         # never touches the events or the record entries
    return ReplaceReport(**counts, reapplied_steps=reapplied, conflicts=conflicts, orphan_events=orphans,
                         orphan_entries=orphan_entries)


def reapply_recorded_steps(lots: list[TenderLot], events: list[RecordedEvent], as_of: date
                           ) -> tuple[list[TenderLot], int, list[StepConflict], list[str]]:
    """Pure. For each (lot, step) the latest recorded event (corrections come later) wins over the
    imported date; lots that change get their status and derived fields recomputed."""
    latest: dict[tuple[str, str], RecordedEvent] = {}
    for e in sorted(events, key=lambda e: e.id or 0):
        latest[(e.lot_id, e.step)] = e
    by_id = {t.id: t for t in lots}
    changed: set[str] = set()
    reapplied = 0
    conflicts: list[StepConflict] = []
    orphans: set[str] = set()
    for (lot_id, step), e in latest.items():
        lot = by_id.get(lot_id)
        if lot is None:
            orphans.add(lot_id)
            continue
        current = getattr(lot, step)
        if current is not None and current.date() == e.on:
            continue  # the file already holds the recorded date
        if current is not None:
            conflicts.append(StepConflict(lot_id=lot_id, step=step, imported=current.date(), recorded=e.on))
        by_id[lot_id] = lot.model_copy(update=_step_update(step, e.on))
        changed.add(lot_id)
        reapplied += 1
    threshold = dg_threshold(None)  # read once for the whole import
    merged = [with_derived_fields(by_id[t.id], as_of, threshold) if t.id in changed else t for t in lots]
    return merged, reapplied, sorted(conflicts, key=lambda c: (c.lot_id, c.step)), sorted(orphans)


def _step_update(step: str, on: date) -> dict:
    """Field updates for one step date; the J-milestones follow the opening date."""
    upd = {step: _midnight(on)}
    if step == "opening":
        upd |= {k: _midnight(v) for k, v in rules.j120_milestones(on).value.items()}
    return upd


# ---- status ---------------------------------------------------------------------
def _midnight(d: date) -> datetime:
    return datetime.combine(d, time.min)


def derive_status(lot: TenderLot, as_of: date) -> TenderStatus:
    """Same rules as AFI's tracking-sheet importer (furthest step reached wins)."""
    if lot.status == "unsuccessful":          # "غير مثمر" in the sheet; never derived from dates
        return "unsuccessful"
    if lot.signature_date:
        return "signed"
    if lot.board_date:
        return "approved_waiting_signature"
    if lot.commission_submission:
        return "at_commission"
    if lot.evaluation_report:
        return "evaluated"
    if lot.sent_for_evaluation:
        return "under_evaluation"
    if lot.opening:
        return "opened" if lot.opening <= _midnight(as_of) else "published"
    return "not_launched"


# ---- life-cycle events ----------------------------------------------------------
def check_request(event: LifecycleEvent, as_of: date) -> None:
    """Checks that need no data: run before touching the store."""
    if not event.confirmed:
        raise EventRejected("confirmation humaine requise (BF18) : confirmed doit valoir true")
    if not event.recorded_by.strip():
        raise EventRejected("recorded_by est obligatoire : qui confirme cette étape ?")
    if event.on > as_of:
        raise EventRejected(f"date future ({event.on}) : seules les étapes réalisées s'enregistrent")


def apply_event(lot: TenderLot, event: LifecycleEvent, as_of: date,
                now: datetime) -> tuple[TenderLot, RecordedEvent]:
    """Validate and apply one event to a lot (pure). Raises EventRejected."""
    check_request(event, as_of)
    who = event.recorded_by.strip()
    if lot.status == "unsuccessful":
        raise EventRejected(f"{lot.id} est infructueux : aucune étape à enregistrer")
    note = (event.note or "").strip() or None
    prev = getattr(lot, event.step)
    prev_date = prev.date() if prev else None
    if prev_date == event.on:
        raise EventRejected(f"{event.step} est déjà enregistrée au {event.on}")
    if prev_date and not event.correction:
        raise EventRejected(f"{event.step} est déjà enregistrée au {prev_date} : "
                            "envoyer correction=true avec une note pour la remplacer")
    if event.correction and not note:
        raise EventRejected("une correction exige une note expliquant le changement")

    idx = EVENT_ORDER.index(event.step)
    flags = []
    earlier = [getattr(lot, s).date() for s in EVENT_ORDER[:idx] if getattr(lot, s)]
    if earlier and event.on < max(earlier):
        flags.append("before_previous_step")
    if any(getattr(lot, s) and getattr(lot, s).date() < event.on for s in EVENT_ORDER[idx + 1:]):
        flags.append("after_next_step")
    missing = [s for s in EVENT_ORDER[:idx] if s in STEPS and getattr(lot, s) is None]
    if missing:
        flags.append("missing_earlier_steps:" + ",".join(missing))
    if event.correction and prev_date is None:
        flags.append("correction_without_previous_date")

    new = with_derived_fields(lot.model_copy(update=_step_update(event.step, event.on)), as_of)
    record = RecordedEvent(lot_id=lot.id, step=event.step, on=event.on, previous=prev_date,
                           recorded_by=who, recorded_at=now, correction=event.correction, note=note,
                           status_before=lot.status, status_after=new.status, flags=flags)
    return new, record


DG_RULE = "dg_authorization_if_late_evaluation"
_UNREAD = object()
TIMEZONE = ZoneInfo("Africa/Tunis")


def dg_threshold(at: datetime | None) -> int | None:
    """The evaluation days above which the Director General's authorisation is needed, from the internal rule
    (proc_rules): None while a person has not validated it. Never a literal here, never a default."""
    return rules.internal_rule_days(DG_RULE, at)


def _instant_for(as_of: date) -> datetime | None:
    """The instant a backtest day stands for: the end of that day in Tunis, or None (now) for today and later."""
    if as_of >= datetime.now(UTC).astimezone(TIMEZONE).date():
        return None
    return datetime.combine(as_of, time.max, tzinfo=TIMEZONE)


def with_derived_fields(lot: TenderLot, as_of: date, threshold: int | None | object = _UNREAD) -> TenderLot:
    """Status and the fields AFI's sheet computes from dates, as of a day.

    `dg_authorization_needed` is None while the internal rule that sets its threshold is inactive; callers that
    derive many lots read the threshold once (`dg_threshold`) and pass it in."""
    status = derive_status(lot, as_of)
    se, er = lot.sent_for_evaluation, lot.evaluation_report
    eval_days = ((er.date() if er else as_of) - se.date()).days if se else None
    limit = dg_threshold(None) if threshold is _UNREAD else threshold
    return lot.model_copy(update={
        "status": status,
        "days_left_to_j120": (lot.j120.date() - as_of).days
        if lot.j120 and status not in ("signed", "unsuccessful") else None,
        "evaluation_days": eval_days,
        "dg_authorization_needed": eval_days > limit if eval_days is not None and limit is not None else None,
        "board_after_j120": bool(lot.board_date and lot.j120 and lot.board_date > lot.j120),
    })


# ---- snapshot (backtests: only what was known on a past day) -------------------------
LINKED = {  # fields learnt together with a step
    "commission_submission": ("commission_number", "commission_opinion"),
    "board_date": ("board_number", "board_opinion", "awardee", "amount_tnd"),
    "signature_date": ("registration_date",),
}
MILESTONES = ("j60", "j90", "j120", "j120_minus_45")


def snapshot_as_of(lots: list[TenderLot], as_of: date) -> list[TenderLot]:
    """Copies of the lots as they were known on `as_of` (no look-ahead). The Director General flag follows the
    internal rule as it stood at the end of a past `as_of` day, so a later validation never rewrites it."""
    out = []
    threshold = dg_threshold(_instant_for(as_of))
    for t in lots:
        if t.tuneps_insertion is None or t.tuneps_insertion.date() > as_of:
            blank = {s: None for s in (*EVENT_ORDER, *MILESTONES, *(f for fs in LINKED.values() for f in fs))}
            out.append(t.model_copy(update=blank | {
                "status": "not_launched", "days_left_to_j120": None, "evaluation_days": None,
                "dg_authorization_needed": None, "board_after_j120": False}))
            continue
        upd = {}
        for step in EVENT_ORDER:
            when = getattr(t, step)
            # the opening date is announced on TUNEPS in advance: known once inserted
            if when is not None and when.date() > as_of and step != "opening":
                upd[step] = None
                upd |= {f: None for f in LINKED.get(step, ())}
        decided = any(d is not None and d.date() <= as_of for d in (t.board_date, t.commission_submission))
        # "unsuccessful" is only known once the commission or the board has decided
        upd["status"] = "unsuccessful" if t.status == "unsuccessful" and decided else "not_launched"
        out.append(with_derived_fields(t.model_copy(update=upd), as_of, threshold))
    return out


def _session_keys(session: SessionRef | None, actor_kind: ActorKind) -> dict:
    return {"session_ref": session.ref if session else None,
            "session_key_fp": session.key_fp if session else None, "actor_kind": actor_kind}


def record_event(event: LifecycleEvent, as_of: date | None = None,
                 repo: Repository | None = None, *, session: SessionRef | None = None,
                 actor_kind: ActorKind = "user") -> RecordedEvent:
    as_of = as_of or get_settings().today()
    check_request(event, as_of)
    repo = repo or repository()
    lot = next((t for t in repo.list_lots() if t.id == event.lot_id), None)
    if lot is None:
        raise EventRejected(f"lot inconnu : {event.lot_id}")
    new, record = apply_event(lot, event, as_of, datetime.now(UTC))
    saved = repo.apply_event(new, record)       # ReadOnlyStore on the JSON store
    bus.publish(Event("proc_contracts.step_recorded",
                      saved.model_dump(mode="json") | _session_keys(session, actor_kind), "proc_contracts"))
    repair_audit_trail(repo, alert_ids=[], event_ids=[saved.id], entry_ids=[])
    return saved


def list_events(lot_id: str | None = None, repo: Repository | None = None) -> list[RecordedEvent]:
    return (repo or repository()).list_events(lot_id)


# ---- bids and committee sessions (#68) ---------------------------------------------
def _check_phase_request(confirmed: bool, recorded_by: str, on: date, as_of: date, what: str) -> str:
    """Checks that need no data: run before touching the store. Returns the stripped name of the person."""
    if not confirmed:
        raise PhaseRejected("confirmation humaine requise (BF18) : confirmed doit valoir true")
    who = recorded_by.strip()
    if not who:
        raise PhaseRejected("recorded_by est obligatoire : qui confirme cet enregistrement ?")
    if on > as_of:
        raise PhaseRejected(f"date future ({on}) : la {what} ne peut pas être dans le futur")
    return who


def _known_lots(repo: Repository) -> dict[str, TenderLot]:
    return {t.id: t for t in repo.list_lots()}


def record_bid(record: BidRecord, as_of: date | None = None, repo: Repository | None = None, *,
               session: SessionRef | None = None, actor_kind: ActorKind = "user",
               now: datetime | None = None) -> Bid:
    """Human action (BF18): stores one offer, then writes an audit entry that holds no offer data."""
    as_of = as_of or get_settings().today()
    who = _check_phase_request(record.confirmed, record.recorded_by, record.received_on, as_of, "date de réception")
    repo = repo or repository()
    lot = _known_lots(repo).get(record.lot_id)
    if lot is None:
        raise PhaseRejected(f"lot inconnu : {record.lot_id}")
    if lot.opening is None:
        raise PhaseRejected(f"la date d'ouverture de {lot.id} n'est pas enregistrée : "
                            "une offre se reçoit avant l'ouverture des plis")
    if record.received_on > lot.opening.date():
        raise PhaseRejected(f"offre reçue le {record.received_on}, après l'ouverture du {lot.opening.date()}")
    row = Bid(lot_id=lot.id, bidder_ref=record.bidder_ref, received_on=record.received_on,
              amount_tnd=record.amount_tnd, recorded_by=who, recorded_at=now or datetime.now(UTC),
              note=(record.note or "").strip() or None)
    saved = repo.add_bid(row)                       # ReadOnlyStore on the JSON store
    audit_trail.write(audit_trail.bid_event(saved, actor_kind))
    return saved


def list_bids(lot_id: str, repo: Repository | None = None) -> list[Bid]:
    return sorted((repo or repository()).list_bids(lot_id), key=lambda b: b.id or 0)


def record_committee_session(record: CommitteeSessionRecord, as_of: date | None = None,
                             repo: Repository | None = None, *, session: SessionRef | None = None,
                             actor_kind: ActorKind = "user", now: datetime | None = None) -> CommitteeSession:
    """Human action (BF18): stores one committee session, then writes its audit entry."""
    as_of = as_of or get_settings().today()
    who = _check_phase_request(record.confirmed, record.recorded_by, record.held_on, as_of, "date de la séance")
    repo = repo or repository()
    known = _known_lots(repo)
    unknown = [i for i in record.lot_ids if i not in known]
    if unknown:
        raise PhaseRejected("lot inconnu : " + ", ".join(unknown))
    if any((s.body, s.number) == (record.body, record.number) for s in repo.list_committee_sessions()):
        raise PhaseRejected(f"la séance {record.number} de cet organe est déjà enregistrée")
    row = CommitteeSession(body=record.body, number=record.number, held_on=record.held_on,
                           lot_ids=list(record.lot_ids), recorded_by=who, recorded_at=now or datetime.now(UTC),
                           note=(record.note or "").strip() or None)
    saved = repo.add_committee_session(row)         # ReadOnlyStore on the JSON store
    audit_trail.write(audit_trail.committee_session_event(saved, actor_kind))
    return saved


def list_committee_sessions(lot_id: str | None = None, repo: Repository | None = None) -> list[CommitteeSession]:
    return sorted((repo or repository()).list_committee_sessions(lot_id), key=lambda s: s.id or 0)
# ---- the nine-phase contract record (#56) ------------------------------------------------
def record_entry(entry: RecordEntry, as_of: date | None = None, repo: Repository | None = None, *,
                 session: SessionRef | None = None, actor_kind: ActorKind = "user") -> RecordedEntry:
    """Record a fact of the contract. Human-confirmed, append-only; nothing is sent, paid or approved (BF18)."""
    as_of = as_of or get_settings().today()
    cr.check_entry_request(entry, as_of)
    repo = repo or repository()
    lot = next((t for t in repo.list_lots() if t.id == entry.lot_id), None)
    if lot is None:
        raise EntryRejected(f"lot inconnu : {entry.lot_id}")
    record = cr.apply_entry(lot, entry, repo.list_entries(lot.id), as_of, datetime.now(UTC))
    saved = repo.add_entry(record)              # ReadOnlyStore on the JSON store
    bus.publish(Event("proc_contracts.entry_recorded",
                      cr.entry_payload(saved) | _session_keys(session, actor_kind), "proc_contracts"))
    repair_audit_trail(repo, alert_ids=[], event_ids=[], location_ids=[], plan_link_ids=[], entry_ids=[saved.id])
    return saved


def list_entries(lot_id: str | None = None, repo: Repository | None = None) -> list[RecordedEntry]:
    return cr.with_superseded(sorted((repo or repository()).list_entries(lot_id), key=lambda r: r.id or 0))


def plan_line_of(lot: TenderLot, repo: Repository) -> PlanLine:
    """The plan line the lot's tender carries out (a person's decision, else code's proposal), read-only."""
    match = next((m for m in match_plan(repo).tenders if m.n == lot.n), None)
    if match is None or match.plan_n is None:
        return PlanLine(plan_n=None, status="unmatched")
    line = next((p for p in repo.list_plan() if p.kind == "tender" and p.n == match.plan_n), None)
    return PlanLine(plan_n=match.plan_n, status=match.status, object=line.object if line else None)


def contract_record(lot_id: str, as_of: date | None = None, repo: Repository | None = None) -> ContractRecord:
    as_of = as_of or get_settings().today()
    repo = repo or repository()
    lot = next((t for t in repo.list_lots() if t.id == lot_id), None)
    if lot is None:
        raise EntryRejected(f"lot inconnu : {lot_id}")
    return cr.build_record(lot, repo.list_entries(lot_id), repo.list_events(lot_id), plan_line_of(lot, repo), as_of)


# ---- tender location (#51) ---------------------------------------------------------
LOCATION_NOTE_MAX = 500


def latest_locations(rows: list[TenderLocation]) -> dict[int, TenderLocation]:
    """The current location of each validated tender: its latest row (highest id)."""
    out: dict[int, TenderLocation] = {}
    for row in sorted(rows, key=lambda r: r.id or 0):
        out[row.n] = row
    return out


def with_location(lot: TenderLot, validated: TenderLocation | None) -> TenderLot:
    """Pure. A person's validation wins as a whole (an empty field stays empty); otherwise the proposal
    read from the object; the directorate is never proposed."""
    if validated is not None:
        return lot.model_copy(update={"zone": validated.zone, "governorate": validated.governorate,
                                      "directorate": validated.directorate, "location_status": "validated"})
    hint = locate(lot.object)
    status = "proposed" if hint.zone or hint.governorate else "none"
    return lot.model_copy(update={"zone": hint.zone, "governorate": hint.governorate, "directorate": None,
                                  "location_status": status})


def list_tenders(status: str | None = None, zone: str | None = None, governorate: str | None = None,
                 directorate: str | None = None, location_status: LocationStatus | None = None,
                 repo: Repository | None = None) -> list[TenderLot]:
    repo = repo or repository()
    validated = latest_locations(repo.list_locations())
    lots = [with_location(t, validated.get(t.n)) for t in repo.list_lots()]
    wanted = {"status": status, "zone": zone, "governorate": governorate, "directorate": directorate,
              "location_status": location_status}
    return [t for t in lots if all(v is None or getattr(t, k) == v for k, v in wanted.items())]


def set_tender_location(change: LocationChange, repo: Repository | None = None,
                        now: datetime | None = None) -> TenderLocation:
    """Human action (BF18): appends one validation row, then writes its audit entry."""
    if not change.confirmed:
        raise LocationRejected("confirmed doit être vrai : une personne valide la localisation (BF18)")
    who = (change.by or "").strip()
    if not who:
        raise LocationRejected("by est obligatoire : qui valide cette localisation ?")
    if change.note is not None and len(change.note) > LOCATION_NOTE_MAX:
        raise LocationRejected(f"note trop longue : au plus {LOCATION_NOTE_MAX} caractères")
    try:
        zone, governorate, directorate = (normalise_field(v) for v in
                                          (change.zone, change.governorate, change.directorate))
    except ValueError as e:
        raise LocationRejected(f"valeur trop longue : {e}") from None
    note = (change.note or "").strip() or None
    repo = repo or repository()
    lots = [t for t in repo.list_lots() if t.n == change.n]
    if not lots:
        raise LocationRejected(f"appel d'offres inconnu : {change.n}")
    hint = locate(lots[0].object)
    current = latest_locations(repo.list_locations()).get(change.n)
    if current is None and not (zone or governorate or directorate):
        raise LocationRejected("rien à valider : indiquer au moins la zone, le gouvernorat ou la direction")
    row = TenderLocation(n=change.n, zone=zone, governorate=governorate, directorate=directorate,
                         proposed_zone=hint.zone, proposed_governorate=hint.governorate,
                         validated_by=who, validated_at=now or datetime.now(UTC), note=note)
    saved = repo.add_location(row)                 # ReadOnlyStore on the JSON store
    repair_audit_trail(repo, alert_ids=[], event_ids=[], location_ids=[saved.id], plan_link_ids=[], entry_ids=[])
    return saved


def location_history(n: int, repo: Repository | None = None) -> list[TenderLocation]:
    return sorted((r for r in (repo or repository()).list_locations() if r.n == n), key=lambda r: r.id or 0)


# ---- annual plan vs tracking table (#52) -------------------------------------------
PLAN_STEPS = ("prepare_specifications", "publish", "open_offers", "purchasing_commission",
              "send_to_markets_commission", "markets_commission_answer", "publish_results", "notify", "start_works")


def latest_plan_links(rows: list[PlanLinkDecision]) -> dict[int, PlanLinkDecision]:
    out: dict[int, PlanLinkDecision] = {}
    for row in sorted(rows, key=lambda r: r.id or 0):
        out[row.n] = row
    return out


def _tracked(lots: list[TenderLot]) -> list[pm.Tracked]:
    """One entry per tender: the first lot's object and zone, the lots' amounts summed."""
    by_n: dict[int, list[TenderLot]] = {}
    for lot in lots:
        by_n.setdefault(lot.n, []).append(lot)
    out = []
    for n, group in sorted(by_n.items()):
        first = group[0]
        amounts = [x.amount_tnd for x in group if x.amount_tnd]
        out.append(pm.Tracked(n=n, object=first.object or "", kind=first.kind or pm.purchase_kind(first.object),
                              zone=first.zone, amount_tnd=sum(amounts) if amounts else None))
    return out


def _lines(plan: list[PlanItem]) -> list[pm.Line]:
    return [pm.Line(n=p.n, object=p.object, kind=pm.purchase_kind(p.object), zone=locate(p.object).zone,
                    estimate_kdt=p.estimated_cost_kdt) for p in plan if p.kind == "tender"]


def find_plan_line(object_text: str, nature: str, estimate_ttc: Decimal | None = None,
                   repo: Repository | None = None) -> PlanLineCheck:
    """The plan line a purchase not yet tracked would carry out (see plan_matching.lookup)."""
    plan = (repo or repository()).list_plan()
    found = pm.lookup(_lines(plan), object_text, nature, float(estimate_ttc) if estimate_ttc is not None else None)
    return PlanLineCheck(status=found.status, reason=found.reason, plan_n=found.plan, plan_label=found.label,  # type: ignore[arg-type]
                         score=found.score, amount_gap=found.gap)


def step_gaps(item: PlanItem, lots: list[TenderLot]) -> list[StepGap]:
    """Every plan step with its planned month; the actual month where the tracking table dates the step
    (earliest date among the tender's lots)."""
    out = []
    for step in PLAN_STEPS:
        tracked = pm.PLAN_STEP_TO_TRACKED.get(step)
        dates = [getattr(x, tracked) for x in lots if tracked and getattr(x, tracked) is not None]
        actual = pm.month_of(min(dates)) if dates else None
        planned = (item.planned or {}).get(step)
        out.append(StepGap(step=step, tracked_step=tracked, planned=planned, actual=actual,
                           months_late=pm.months_between(planned, actual)))
    return out


def match_plan(repo: Repository | None = None) -> PlanMatchReport:
    repo = repo or repository()
    lots = list_tenders(repo=repo)                       # with zones validated by people (#51)
    plan = repo.list_plan()
    lines = _lines(plan)
    items = {p.n: p for p in plan if p.kind == "tender"}
    tracked = _tracked(lots)
    decisions = latest_plan_links(repo.list_plan_links())
    objects = {t.n: t.object for t in tracked}
    taken: dict[int, list[str]] = {}
    for n, d in decisions.items():
        if d.plan_n is not None and n in objects:
            taken.setdefault(d.plan_n, []).append(objects[n])
    proposals = pm.propose([t for t in tracked if t.n not in decisions], lines, taken)

    lots_of: dict[int, list[TenderLot]] = {}
    for lot in lots:
        lots_of.setdefault(lot.n, []).append(lot)
    out: list[PlanMatch] = []
    for t in tracked:
        d = decisions.get(t.n)
        common = {"n": t.n, "kind": t.kind, "zone": t.zone}
        if d is not None:
            if d.plan_n is None:
                out.append(PlanMatch(**common, plan_n=None, status="unmatched", decided_by_person=True,
                                     reason="no_plan_line_confirmed"))
            else:
                steps = step_gaps(items[d.plan_n], lots_of[t.n]) if d.plan_n in items else []
                out.append(PlanMatch(**common, plan_n=d.plan_n, status="confirmed", decided_by_person=True,
                                     steps=steps))
            continue
        pr = proposals[t.n]
        if pr.plan is None:
            out.append(PlanMatch(**common, plan_n=None, status="unmatched", decided_by_person=False, reason=pr.reason))
        else:
            out.append(PlanMatch(**common, plan_n=pr.plan, status="proposed", decided_by_person=False,
                                 score=pr.score, steps=step_gaps(items[pr.plan], lots_of[t.n])))
    used = {m.plan_n for m in out if m.plan_n is not None}
    unmatched_lines = [UnmatchedPlanLine(plan_n=ln.n, object=ln.object, kind=ln.kind, zone=ln.zone)
                       for ln in lines if ln.n not in used]
    return PlanMatchReport(
        tenders=out, unmatched_plan_lines=unmatched_lines,
        consultations_excluded=sum(1 for p in plan if p.kind == "consultation"),
        to_decide=sum(1 for m in out if not m.decided_by_person))


def decide_plan_link(change: PlanLinkChange, repo: Repository | None = None,
                     now: datetime | None = None) -> PlanLinkDecision:
    """Human action (BF18): appends one decision, then writes its audit entry."""
    if not change.confirmed:
        raise PlanLinkRejected("confirmed doit être vrai : une personne décide du lien avec le plan (BF18)")
    who = (change.by or "").strip()
    if not who:
        raise PlanLinkRejected("by est obligatoire : qui décide de ce lien ?")
    if change.note is not None and len(change.note) > LOCATION_NOTE_MAX:
        raise PlanLinkRejected(f"note trop longue : au plus {LOCATION_NOTE_MAX} caractères")
    repo = repo or repository()
    if not any(t.n == change.n for t in repo.list_lots()):
        raise PlanLinkRejected(f"appel d'offres inconnu : {change.n}")
    tender_lines = {p.n for p in repo.list_plan() if p.kind == "tender"}
    if change.plan_n is not None and change.plan_n not in tender_lines:
        raise PlanLinkRejected(f"ligne du plan inconnue (appels d'offres) : {change.plan_n}")
    current = next((m for m in match_plan(repo).tenders if m.n == change.n), None)
    row = PlanLinkDecision(n=change.n, plan_n=change.plan_n,
                           proposed_plan_n=current.plan_n if current and current.status == "proposed" else None,
                           decided_by=who, decided_at=now or datetime.now(UTC),
                           note=(change.note or "").strip() or None)
    saved = repo.add_plan_link(row)                 # ReadOnlyStore on the JSON store
    repair_audit_trail(repo, alert_ids=[], event_ids=[], location_ids=[], plan_link_ids=[saved.id], entry_ids=[])
    return saved


def plan_link_history(n: int, repo: Repository | None = None) -> list[PlanLinkDecision]:
    return sorted((r for r in (repo or repository()).list_plan_links() if r.n == n), key=lambda r: r.id or 0)


# ---- alerts -----------------------------------------------------------------------
CLOSED = ("signed", "unsuccessful", "not_launched")
WHAT = {"j60": "J60", "j120_minus_45": "J120 − 45", "j90": "J90", "j120": "J120",
        "control_commission_opinion": "l'avis de la commission de contrôle (art. 72, 20 jours)",
        "works_statement_acceptance": "acceptation du décompte provisoire (art. 101)",
        "supplies_services_acceptance": "réception des fournitures ou services livrés (art. 101)",
        "payment_refusal_notice": "notification d'un refus de paiement (art. 102)",
        "payment_order": "ordonnancement du paiement (art. 103)",
        "payment_by_accountant": "paiement par le comptable public (art. 103)",
        "final_settlement_submission": "établissement du décompte définitif (art. 104)",
        "final_settlement_review": "examen du décompte définitif par la commission (art. 104)"}
EXECUTION_MILESTONES = ("works_statement_acceptance", "supplies_services_acceptance", "payment_refusal_notice",
                        "payment_order", "payment_by_accountant", "final_settlement_submission",
                        "final_settlement_review")   # the CLOSERS keys of execution_deadlines
AUDIENCE = {"reminder": ["procurement_officer"], "due": ["procurement_officer"],
            "overdue": ["procurement_officer", "director_general"], "escalation": ["director_general"]}


def lot_label(lot: TenderLot) -> str:
    return f"AO {lot.n}, lot {lot.lot_index}" if lot.lot_index else f"AO {lot.n}"


def _plural(k: int, word: str) -> str:
    return f"{k} {word}{'s' if k > 1 else ''}"


def _message(label: str, milestone: str, level: str, d: int, due: date,
             legal: LegalReference | None = None, note: str | None = None) -> str:
    when = due.strftime("%d/%m/%Y")
    if legal is not None and milestone == "j120":
        when += f" ; 120 jours légaux, art. {legal.article}, {legal.version} : {legal.due.strftime('%d/%m/%Y')}"
    if milestone == "j120" and d < 0:
        text = (f"{label} : validité des offres expirée depuis {_plural(-d, 'jour')} "
                f"(J120 le {when}), contrat non signé")
    elif d > 0:
        text = f"{label} : {WHAT.get(milestone, milestone)} dans {_plural(d, 'jour')} ({when})"
    elif d == 0:
        text = f"{label} : {WHAT.get(milestone, milestone)} aujourd'hui ({when})"
    else:
        text = f"{label} : {WHAT.get(milestone, milestone)} dépassé de {_plural(-d, 'jour')} ({when})"
    if note:
        text += f" ({note})"
    if milestone == "j120" and d >= 0:
        text += ", fin de validité des offres"
    return text + (" — à remonter à la Direction générale." if level == "escalation" else ".")


def lot_alerts(lot: TenderLot, as_of: date, policy: rules.AlertPolicy | None = None) -> list[Alert]:
    if lot.status in CLOSED or lot.opening is None:
        return []
    policy = policy or rules.alert_policy()
    label, out = lot_label(lot), []

    legal = rules.legal_offer_validity(lot.opening)  # shown only once cited (article and version)
    legal_ref = LegalReference(
        rule_id=legal.rule_id, due=legal.value, kind=legal.kind, rule_status=legal.status,
        source=legal.source, article=legal.details["article"], version=legal.details["version"],
        flags=legal.flags) if legal.details["citable"] else None

    def add(milestone, due, level_result, rule_id, kind, status, source, flags, legal_reference=None, note=None):
        d = level_result.details["days_left"]
        out.append(Alert(
            lot_id=lot.id, n=lot.n, lot_label=label, milestone=milestone, due=due, days_left=d,
            level=level_result.value, rule_id=rule_id, kind=kind, rule_status=status, source=source,
            audience=AUDIENCE[level_result.value], message=_message(label, milestone, level_result.value, d, due, legal_reference, note),
            flags=sorted(set(flags + level_result.flags)), legal_reference=legal_reference))

    ms = rules.j120_milestones(lot.opening)  # offer validity: J60, J120-45, J90 checkpoints; J120 deadline
    for milestone, due in ms.value.items():
        r = rules.alert_level(due, as_of, deadline_type="deadline" if milestone == "j120" else "checkpoint",
                              policy=policy)
        if r.value:
            add(milestone, due, r, ms.rule_id, ms.kind, ms.status, ms.source, list(ms.flags),
                legal_ref if milestone == "j120" else None)

    # art. 72: commission opinion within 20 days of the complete file received (#69). Until a person
    # validates that date, the submission date stands in and the alert says so.
    filed = lot.commission_file_complete or lot.commission_submission
    if filed and not lot.commission_opinion and not lot.board_date:
        rule = rules.get_deadline("control_commission_opinion")
        due = rules.deadline_for(rule.id, filed).value  # complete file (#69), rule's day type (#79)
        r = rules.alert_level(due, as_of, policy=policy)
        if r.value:
            if lot.commission_file_complete:
                flags, note = [rule.status, "trigger_is_complete_file"], None
            else:
                flags = [rule.status, "trigger_is_commission_submission", "complete_file_not_validated"]
                note = "compté depuis le dépôt, dossier complet non validé"
            add(rule.id, due, r, rule.id, rule.kind, rule.status, rule.source, flags, note=note)
    return out


def execution_alerts(lot: TenderLot, entries: list[RecordedEntry], as_of: date,
                     policy: rules.AlertPolicy | None = None) -> list[Alert]:
    """Alerts for the deadlines of articles 101 to 104 that the lot's recorded entries started, whatever the lot
    status (a signed lot is where they live). An act deadline alerts while open or overdue, a window only while
    open. Information only: nothing is ordered, paid or notified."""
    from modules.proc_contracts.execution_deadlines import execution_deadlines
    policy = policy or rules.alert_policy()
    label, out = lot_label(lot), []
    for dl in execution_deadlines(lot, entries, as_of):
        if dl.due is None or dl.state not in (("open", "overdue") if dl.obligation == "act" else ("open",)):
            continue
        r = rules.alert_level(dl.due, as_of, policy=policy)
        if not r.value:
            continue
        d = r.details["days_left"]
        legal = None
        if dl.article and dl.version:
            legal = LegalReference(rule_id=dl.rule_id, due=dl.due, kind=dl.kind, rule_status=dl.rule_status,
                                   source=dl.source, article=dl.article, version=dl.version, flags=dl.flags)
        out.append(Alert(
            lot_id=lot.id, n=lot.n, lot_label=label, milestone=dl.rule_id, due=dl.due, days_left=d,
            level=r.value, rule_id=dl.rule_id, kind=dl.kind, rule_status=dl.rule_status, source=dl.source,
            audience=AUDIENCE[r.value], message=_message(label, dl.rule_id, r.value, d, dl.due),
            flags=sorted(set(dl.flags + r.flags)), legal_reference=legal, trigger_entry=dl.trigger_entry))
    return out


def _alerts_for(repo: Repository, as_of: date, policy: rules.AlertPolicy, lots: list[TenderLot] | None = None,
                ) -> list[Alert]:
    """Tender alerts and execution alerts of every lot (entries read once)."""
    by_lot: dict[str, list[RecordedEntry]] = {}
    for rec in repo.list_entries():
        by_lot.setdefault(rec.entry.lot_id, []).append(rec)
    return [a for t in (repo.list_lots() if lots is None else lots)
            for a in lot_alerts(t, as_of, policy) + execution_alerts(t, by_lot.get(t.id, []), as_of, policy)]


def list_alerts(as_of: date | None = None, levels: list[AlertLevel] | None = None, n: int | None = None,
                repo: Repository | None = None) -> list[Alert]:
    as_of = as_of or get_settings().today()
    policy = rules.alert_policy()
    repo = repo or repository()
    alerts = [a for a in _alerts_for(repo, as_of, policy, [t for t in repo.list_lots() if n is None or t.n == n])
              if levels is None or a.level in levels]
    return sorted(alerts, key=lambda a: (SEVERITY[a.level], a.days_left, a.n, a.lot_id))


# ---- stored alerts (#47, #66) ---------------------------------------------------------
LEVEL_FR = {"reminder": "rappel", "due": "échéance", "overdue": "retard", "escalation": "escalade"}
STATUS_ORDER = {"new": 0, "acknowledged": 1, "resolved": 2}
_ALERT_FIELDS = ("lot_id", "n", "milestone", "level", "due", "days_left", "rule_id", "kind", "rule_status",
                 "source", "message", "audience", "flags", "legal_reference", "family", "evidence")


def alert_key(alert: Alert) -> str:
    """Stable identity of an alert: the lot and the milestone (the level moves inside the row); an execution
    alert adds the entry that started it, so two deadlines of one rule on one lot stay apart."""
    key = f"{alert.lot_id}:{alert.milestone}"
    return key if alert.trigger_entry is None else f"{key}:e{alert.trigger_entry}"


def _day_stamp(as_of: date) -> datetime:
    """System history is stamped with the day the sync describes, so a rerun that day is a no-op."""
    return datetime.combine(as_of, time.min, tzinfo=UTC)


def _resolution_note(alert: StoredAlert, lot: TenderLot | None) -> str:
    if alert.family == "integrity":
        return "Signal d'intégrité plus constaté : clos."
    if lot is None:
        return "Lot absent des données : alerte close."
    if alert.milestone in EXECUTION_MILESTONES:
        return f"Échéance {WHAT.get(alert.milestone, alert.milestone)} respectée ou levée : alerte close."
    if lot.status == "signed":
        return "Contrat signé : alerte close."
    if lot.status == "unsuccessful":
        return "Lot infructueux : alerte close."
    if alert.milestone == "control_commission_opinion":
        return "Avis de la commission ou séance du CA enregistré : alerte close."
    if alert.milestone != "j120":
        return f"Jalon {WHAT.get(alert.milestone, alert.milestone)} passé : alerte close."
    return "Alerte plus active : close."


def _alert_payload(a: StoredAlert) -> dict:
    return {"alert_id": a.id, "lot_id": a.lot_id, "milestone": a.milestone, "level": a.level}


def sync_alerts(as_of: date | None = None, repo: Repository | None = None, *,
                extra: Sequence[Alert] = (), keep_integrity: bool = False) -> AlertSyncReport:
    """`extra`: further computed alerts (integrity signals) merged into today's active set. `keep_integrity`:
    leave every stored integrity row, and any integrity alert in `extra`, out of this run (update and resolution)."""
    as_of = as_of or get_settings().today()
    repo = repo or repository()
    stored = {s.alert_key: s for s in repo.list_stored_alerts()}
    last = max((s.last_seen_at.date() for s in stored.values()), default=None)
    if last is not None and as_of < last:
        raise ValueError(f"alertes déjà synchronisées au {last} : une synchronisation au {as_of} "
                         "réécrirait l'historique à l'envers")
    integrity_error: str | None = None
    if not keep_integrity:
        from modules.proc_contracts import integrity    # imported here: integrity itself calls service.match_plan
        try:
            extra = [*extra, *integrity.integrity_run(as_of, repo).alerts]
        except Exception as e:  # noqa: BLE001 - an integrity failure never blocks or resolves anything
            integrity_error = type(e).__name__
            log.exception("integrity run failed: integrity rows left as they were")
            keep_integrity = True
    if keep_integrity:
        stored = {k: s for k, s in stored.items() if s.family != "integrity"}
        extra = [a for a in extra if a.family != "integrity"]
    lots = {t.id: t for t in repo.list_lots()}
    policy = rules.alert_policy()
    deadline_active = _alerts_for(repo, as_of, policy, list(lots.values()))
    active = deadline_active + list(extra)
    stamp = _day_stamp(as_of)
    entry = lambda action, note: AlertHistoryEntry(at=stamp, action=action, by=None, note=note)

    changes: list[tuple[StoredAlert, list[AlertHistoryEntry]]] = []
    publish: dict[str, str] = {}            # alert_key -> change published on the bus
    resolved_keys: set[str] = set()         # alert_keys resolved in this run
    counts = {"raised": 0, "level_changed": 0, "seen_again": 0, "resolved": 0, "unchanged": 0}
    for a in active:
        key = alert_key(a)
        fields = {f: getattr(a, f) for f in _ALERT_FIELDS}
        old = stored.get(key)
        if old is None:
            changes.append((StoredAlert(alert_key=key, **fields, status="new", first_raised_at=stamp,
                                        last_seen_at=stamp),
                            [entry("raised", f"Alerte levée au niveau {LEVEL_FR[a.level]}.")]))
            publish[key], counts["raised"] = "raised", counts["raised"] + 1
        elif old.status == "resolved":
            changes.append((old.model_copy(update=fields | {"status": "new", "resolved_at": None,
                                                            "last_seen_at": stamp}),
                            [entry("seen_again", f"Alerte de nouveau active au niveau {LEVEL_FR[a.level]}.")]))
            publish[key], counts["seen_again"] = "seen_again", counts["seen_again"] + 1
        else:
            new = old.model_copy(update=fields | {"last_seen_at": stamp})
            entries = []
            if a.family == "integrity" and old.evidence != a.evidence:   # same level, other substance
                note = "Éléments du signal modifiés."
                if old.status == "acknowledged":
                    new = new.model_copy(update={"status": "new"})
                    note += " Le signal avait été pris en compte : il redevient nouveau."
                entries.append(entry("evidence_changed", note))
            if old.level != a.level:
                note = f"Niveau {LEVEL_FR[old.level]} → {LEVEL_FR[a.level]}."
                if old.status == "acknowledged":  # a new level needs fresh attention
                    new = new.model_copy(update={"status": "new"})
                    note += " L'alerte avait été prise en compte : elle redevient nouvelle."
                entries.append(entry("level_changed", note))
                publish[key], counts["level_changed"] = "level_changed", counts["level_changed"] + 1
            elif not entries:
                counts["unchanged"] += 1
            if new != old:
                changes.append((new, entries))
    active_keys = {alert_key(a) for a in active}
    for key, old in stored.items():
        if key not in active_keys and old.status != "resolved":
            changes.append((old.model_copy(update={"status": "resolved", "resolved_at": stamp}),
                            [entry("resolved", _resolution_note(old, lots.get(old.lot_id)))]))
            resolved_keys.add(key)
            counts["resolved"] += 1

    result = repo.save_alerts_with_history(changes) if changes else []
    saved = [a for a, _ in result]
    fresh = frozenset(r.id for _, rows in result for r in rows)
    published = 0
    for s in saved:
        if s.family == "integrity":     # nothing about integrity reaches the bus
            continue
        if s.alert_key in publish:
            bus.publish(Event("proc_contracts.alert_raised",
                              s.model_dump(mode="json") | {"change": publish[s.alert_key]} | _session_keys(None, "system"),
                              "proc_contracts"))
            published += 1
        if s.alert_key in resolved_keys:
            bus.publish(Event("proc_contracts.alert_resolved", _alert_payload(s) | _session_keys(None, "system"),
                              "proc_contracts"))
    repair_audit_trail(repo, fresh_history_ids=fresh)
    by_level: dict[str, int] = {}
    for a in deadline_active:
        by_level[a.level] = by_level.get(a.level, 0) + 1
    return AlertSyncReport(as_of=as_of, active=len(deadline_active), published=published, by_level=by_level,
                           integrity_active=len(extra), integrity_error=integrity_error, **counts)


STATUS_WORDS = ("active", "to_confirm", "inactive")


def _alert_label(alert: StoredAlert) -> str:
    """The lot label the stored message opens with (the row keeps no separate label)."""
    head, sep, _ = alert.message.partition(" : ")
    return head if sep else f"AO {alert.n}"


def _current_view(alert: StoredAlert) -> StoredAlert:
    """The alert as the rules read now: a legal reference or an `active` legal status stored earlier is shown
    only while the rule still reads active and citable. Fails closed; nothing is written."""
    update: dict = {}
    ev = alert.evidence
    if alert.family == "integrity" and ev is not None and ev.threshold_rule_id is not None:
        try:
            cited = rules.effective_status(ev.threshold_rule_id) == "active"
        except Exception:  # noqa: BLE001 - store, corpus or catalogue error: no article
            cited = False
        if not cited:
            if ev.article is not None or ev.version is not None:
                update["evidence"] = ev.model_copy(update={"article": None, "version": None})
            if alert.rule_status == "active":
                update["rule_status"] = "to_confirm"
            if "to_confirm" not in alert.flags:
                update["flags"] = sorted({*alert.flags, "to_confirm"})
    ref = alert.legal_reference
    if ref is not None:
        try:
            state = rules.citation_state(ref.rule_id)
            readings = (None, "period") if alert.milestone in EXECUTION_MILESTONES else ("period",)
            keep = (state.status == "active" and state.reading in readings
                    and state.article == ref.article and state.version == ref.version)
        except Exception:  # noqa: BLE001 - store, corpus or catalogue error: no reference
            keep = False
        if not keep:
            update["legal_reference"] = None
            update["message"] = _message(_alert_label(alert), alert.milestone, alert.level, alert.days_left, alert.due)
    if alert.kind == "legal":
        try:
            status = rules.effective_status(alert.rule_id)
        except Exception:  # noqa: BLE001
            status = "to_confirm"
        if status != alert.rule_status:
            update["rule_status"] = status
        update["flags"] = sorted({status if f in STATUS_WORDS else f for f in alert.flags})
    return alert.model_copy(update=update) if update else alert


def list_stored_alerts(status: AlertStatus | None = None, level: AlertLevel | None = None,
                       n: int | None = None, repo: Repository | None = None, *,
                       family: AlertFamily = "deadline") -> list[StoredAlert]:
    found = [_current_view(a) for a in (repo or repository()).list_stored_alerts()
             if a.family == family and (status is None or a.status == status) and (level is None or a.level == level)
             and (n is None or a.n == n)]
    return sorted(found, key=lambda a: (STATUS_ORDER[a.status], SEVERITY[a.level], a.days_left, a.n, a.lot_id))


def trigger_row(history: list[AlertHistoryEntry], as_of: date) -> AlertHistoryEntry | None:
    """The day's system row that calls for a message, if any (the latest one). One rule for `notify` and the
    morning briefing."""
    from modules.proc_contracts.notify import TRIGGERS
    rows = [h for h in history if h.by is None and h.action in TRIGGERS and h.at.date() == as_of]
    return max(rows, key=lambda h: h.id or 0, default=None)


def alerts_changed_on(as_of: date, repo: Repository | None = None, *,
                      family: AlertFamily = "deadline") -> list[AlertChange]:
    """Unresolved stored alerts raised or moved to a new level by the day's sync, latest row per alert,
    most severe first, then due date, then lot id."""
    repo = repo or repository()
    changes: list[AlertChange] = []
    for raw in repo.list_stored_alerts():
        if raw.family != family:
            continue
        alert = _current_view(raw)
        if alert.status == "resolved" or alert.id is None:
            continue
        row = trigger_row(repo.alert_history(alert.id), as_of)
        if row is not None:
            changes.append(AlertChange(alert=alert, action=row.action, at=row.at))
    return sorted(changes, key=lambda c: (SEVERITY[c.alert.level], c.alert.due, c.alert.lot_id))


def integrity_view(as_of: date | None = None, repo: Repository | None = None) -> IntegrityView:
    """Stored integrity rows (unresolved first, then those resolved in the last 30 days) and the coverage computed
    now. Read only: nothing is written, nothing is sent."""
    from modules.proc_contracts import integrity
    as_of = as_of or get_settings().today()
    repo = repo or repository()
    since = _day_stamp(as_of - timedelta(days=30))
    rows = [a for a in list_stored_alerts(family="integrity", repo=repo)
            if a.status != "resolved" or (a.resolved_at is not None and a.resolved_at >= since)]
    return IntegrityView(alerts=rows, coverage=integrity.integrity_run(as_of, repo).coverage, as_of=as_of)


def alert_family(alert_id: int, repo: Repository | None = None) -> AlertFamily:
    alert = (repo or repository()).get_alert(alert_id)
    if alert is None:
        raise AlertNotFound(f"alerte inconnue : {alert_id}")
    return alert.family


def get_alert_history(alert_id: int, repo: Repository | None = None) -> list[AlertHistoryEntry]:
    repo = repo or repository()
    if repo.get_alert(alert_id) is None:
        raise AlertNotFound(f"alerte inconnue : {alert_id}")
    return repo.alert_history(alert_id)


def acknowledge_alert(alert_id: int, by: str, note: str | None = None, repo: Repository | None = None,
                      now: datetime | None = None, *, session: SessionRef | None = None,
                      actor_kind: ActorKind = "user") -> StoredAlert:
    """Human action: status and history only. Nothing is sent, notified or approved (BF18)."""
    who = (by or "").strip()
    if not who:
        raise AlertRejected("by est obligatoire : qui prend en compte cette alerte ?")
    repo = repo or repository()
    alert = repo.get_alert(alert_id)
    if alert is None:
        raise AlertNotFound(f"alerte inconnue : {alert_id}")
    if alert.status == "resolved":
        raise AlertRejected(f"l'alerte {alert_id} est close : rien à prendre en compte")
    if alert.status == "acknowledged":
        raise AlertRejected(f"l'alerte {alert_id} est déjà prise en compte")
    entry = AlertHistoryEntry(at=now or datetime.now(UTC), action="acknowledged", by=who,
                              note=(note or "").strip() or None)
    [(saved, rows)] = repo.save_alerts_with_history([(alert.model_copy(update={"status": "acknowledged"}), [entry])])
    if saved.family != "integrity":     # nothing about integrity reaches the bus
        bus.publish(Event("proc_contracts.alert_acknowledged",
                          _alert_payload(saved) | _session_keys(session, actor_kind), "proc_contracts"))
    repair_audit_trail(repo, alert_ids=[saved.id], event_ids=[], entry_ids=[],
                       fresh_history_ids=frozenset(r.id for r in rows))
    return _current_view(saved)


# ---- audit trail ----------------------------------------------------------------------
def repair_audit_trail(repo: Repository | None = None, *, alert_ids: list[int] | None = None,
                       event_ids: list[int] | None = None, location_ids: list[int] | None = None,
                       plan_link_ids: list[int] | None = None, entry_ids: list[int] | None = None,
                       fresh_history_ids: frozenset[int] | set[int] = frozenset()) -> AuditRepairReport:
    """Write the audit entries missing for committed history rows and recorded steps (None = all).

    A history row is `repaired: false` only when its id is in `fresh_history_ids`, i.e. written by the call that
    inserted it; every other row is read from the alert as it is now. Entries are built from the alert's current
    view (what the API returns), so a reference or status the rules no longer hold is never written."""
    repo = repo or repository()
    candidates: list[tuple[str, object]] = []        # (dedupe key, builder)
    for alert in repo.list_stored_alerts():
        if alert_ids is not None and alert.id not in alert_ids:
            continue
        for row in sorted(repo.alert_history(alert.id), key=lambda r: r.id):
            candidates.append((audit_trail.alert_history_key(row.id),
                               lambda alert=alert, row=row: audit_trail.alert_history_event(
                                   _current_view(alert), row, repaired=row.id not in fresh_history_ids)))
    for rec in sorted(repo.list_events(), key=lambda r: r.id or 0):
        if rec.id is None or (event_ids is not None and rec.id not in event_ids):
            continue
        candidates.append((audit_trail.step_key(rec.id), lambda rec=rec: audit_trail.step_event(rec)))
    for loc in sorted(repo.list_locations(), key=lambda r: r.id or 0):
        if loc.id is None or (location_ids is not None and loc.id not in location_ids):
            continue
        candidates.append((audit_trail.location_key(loc.id), lambda loc=loc: audit_trail.location_event(loc)))
    for link in sorted(repo.list_plan_links(), key=lambda r: r.id or 0):
        if link.id is None or (plan_link_ids is not None and link.id not in plan_link_ids):
            continue
        candidates.append((audit_trail.plan_link_key(link.id), lambda link=link: audit_trail.plan_link_event(link)))
    for rec in sorted(repo.list_entries(), key=lambda r: r.id or 0):
        if rec.id is None or (entry_ids is not None and rec.id not in entry_ids):
            continue
        candidates.append((audit_trail.entry_key(rec.id), lambda rec=rec: audit_trail.entry_event(rec)))
    existing = audit.existing_keys([k for k, _ in candidates]) if candidates else set()
    written = 0
    for key, build in candidates:
        if key not in existing:
            audit_trail.write(build())
            written += 1
    return AuditRepairReport(checked=len(candidates), written=written)


# ---- health -----------------------------------------------------------------------
def health() -> ModuleHealth:
    source = get_settings().tender_source
    try:
        lots = repository().list_lots()
        return ModuleHealth(module="proc_contracts", status="ok", db_schema=SCHEMA,
                            details={"source": source, "tender_lots": len(lots)})
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="proc_contracts", status="down", db_schema=SCHEMA,
                            details={"source": source, "error": type(e).__name__})
