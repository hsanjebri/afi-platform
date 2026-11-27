"""proc_contracts implementation: store choice, life-cycle events, alerts."""
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from kernel.config import get_settings
from kernel.events import Event, bus
from kernel.health import ModuleHealth
from modules.proc_contracts.contract import (
    SCHEMA, SEVERITY, STEPS, Alert, AlertLevel, EventRejected, LegalReference, LifecycleEvent, PlanItem,
    RecordedEvent, TenderLot, TenderStatus,
)
from modules.proc_rules import contract as rules


class Repository(Protocol):
    def list_lots(self) -> list[TenderLot]: ...
    def list_plan(self) -> list[PlanItem]: ...
    def apply_event(self, lot: TenderLot, record: RecordedEvent) -> RecordedEvent: ...
    def list_events(self, lot_id: str | None = None) -> list[RecordedEvent]: ...


def repository() -> Repository:
    if get_settings().tender_source == "json":
        from modules.proc_contracts.adapters.json_files import JsonRepository
        return JsonRepository()
    from modules.proc_contracts.adapters.sql import SqlRepository
    return SqlRepository()


def replace_all(lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, int]:
    from modules.proc_contracts.adapters.sql import SqlRepository
    return SqlRepository().replace_all(lots, plan)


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

    idx = STEPS.index(event.step)
    flags = []
    earlier = [getattr(lot, s).date() for s in STEPS[:idx] if getattr(lot, s)]
    if earlier and event.on < max(earlier):
        flags.append("before_previous_step")
    if any(getattr(lot, s) and getattr(lot, s).date() < event.on for s in STEPS[idx + 1:]):
        flags.append("after_next_step")
    missing = [s for s in STEPS[:idx] if getattr(lot, s) is None]
    if missing:
        flags.append("missing_earlier_steps:" + ",".join(missing))
    if event.correction and prev_date is None:
        flags.append("correction_without_previous_date")

    upd = {event.step: _midnight(event.on)}
    if event.step == "opening":  # J-milestones follow the opening date
        upd |= {k: _midnight(v) for k, v in rules.j120_milestones(event.on).value.items()}
    new = with_derived_fields(lot.model_copy(update=upd), as_of)
    record = RecordedEvent(lot_id=lot.id, step=event.step, on=event.on, previous=prev_date,
                           recorded_by=who, recorded_at=now, correction=event.correction, note=note,
                           status_before=lot.status, status_after=new.status, flags=flags)
    return new, record


def with_derived_fields(lot: TenderLot, as_of: date) -> TenderLot:
    """Status and the fields AFI's sheet computes from dates, as of a day."""
    status = derive_status(lot, as_of)
    se, er = lot.sent_for_evaluation, lot.evaluation_report
    eval_days = ((er.date() if er else as_of) - se.date()).days if se else None
    return lot.model_copy(update={
        "status": status,
        "days_left_to_j120": (lot.j120.date() - as_of).days
        if lot.j120 and status not in ("signed", "unsuccessful") else None,
        "evaluation_days": eval_days,
        "dg_authorization_needed": eval_days > 15 if eval_days is not None else None,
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
    """Copies of the lots as they were known on `as_of` (no look-ahead)."""
    out = []
    for t in lots:
        if t.tuneps_insertion is None or t.tuneps_insertion.date() > as_of:
            blank = {s: None for s in (*STEPS, *MILESTONES, *(f for fs in LINKED.values() for f in fs))}
            out.append(t.model_copy(update=blank | {
                "status": "not_launched", "days_left_to_j120": None, "evaluation_days": None,
                "dg_authorization_needed": None, "board_after_j120": False}))
            continue
        upd = {}
        for step in STEPS:
            when = getattr(t, step)
            # the opening date is announced on TUNEPS in advance: known once inserted
            if when is not None and when.date() > as_of and step != "opening":
                upd[step] = None
                upd |= {f: None for f in LINKED.get(step, ())}
        decided = any(d is not None and d.date() <= as_of for d in (t.board_date, t.commission_submission))
        # "unsuccessful" is only known once the commission or the board has decided
        upd["status"] = "unsuccessful" if t.status == "unsuccessful" and decided else "not_launched"
        out.append(with_derived_fields(t.model_copy(update=upd), as_of))
    return out


def record_event(event: LifecycleEvent, as_of: date | None = None,
                 repo: Repository | None = None) -> RecordedEvent:
    as_of = as_of or get_settings().today()
    check_request(event, as_of)
    repo = repo or repository()
    lot = next((t for t in repo.list_lots() if t.id == event.lot_id), None)
    if lot is None:
        raise EventRejected(f"lot inconnu : {event.lot_id}")
    new, record = apply_event(lot, event, as_of, datetime.now(UTC))
    saved = repo.apply_event(new, record)       # ReadOnlyStore on the JSON store
    bus.publish(Event("proc_contracts.step_recorded", saved.model_dump(mode="json"), "proc_contracts"))
    return saved


def list_events(lot_id: str | None = None, repo: Repository | None = None) -> list[RecordedEvent]:
    return (repo or repository()).list_events(lot_id)


# ---- alerts -----------------------------------------------------------------------
CLOSED = ("signed", "unsuccessful", "not_launched")
WHAT = {"j60": "J60", "j120_minus_45": "J120 − 45", "j90": "J90", "j120": "J120",
        "control_commission_opinion": "l'avis de la commission de contrôle (art. 72, 20 jours)"}
AUDIENCE = {"reminder": ["procurement_officer"], "due": ["procurement_officer"],
            "overdue": ["procurement_officer", "director_general"], "escalation": ["director_general"]}


def lot_label(lot: TenderLot) -> str:
    return f"AO {lot.n}, lot {lot.lot_index}" if lot.lot_index else f"AO {lot.n}"


def _plural(k: int, word: str) -> str:
    return f"{k} {word}{'s' if k > 1 else ''}"


def _message(label: str, milestone: str, level: str, d: int, due: date,
             legal: LegalReference | None = None) -> str:
    when = due.strftime("%d/%m/%Y")
    if legal is not None and milestone == "j120":
        when += f" ; 120 jours légaux, art. {legal.article}, {legal.version} : {legal.due.strftime('%d/%m/%Y')}"
    if milestone == "j120" and d < 0:
        text = (f"{label} : validité des offres expirée depuis {_plural(-d, 'jour')} "
                f"(J120 le {when}), contrat non signé")
    elif d > 0:
        text = f"{label} : {WHAT[milestone]} dans {_plural(d, 'jour')} ({when})"
    elif d == 0:
        text = f"{label} : {WHAT[milestone]} aujourd'hui ({when})"
    else:
        text = f"{label} : {WHAT[milestone]} dépassé de {_plural(-d, 'jour')} ({when})"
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

    def add(milestone, due, level_result, rule_id, kind, status, source, flags, legal_reference=None):
        d = level_result.details["days_left"]
        out.append(Alert(
            lot_id=lot.id, n=lot.n, lot_label=label, milestone=milestone, due=due, days_left=d,
            level=level_result.value, rule_id=rule_id, kind=kind, rule_status=status, source=source,
            audience=AUDIENCE[level_result.value], message=_message(label, milestone, level_result.value, d, due, legal_reference),
            flags=sorted(set(flags + level_result.flags)), legal_reference=legal_reference))

    ms = rules.j120_milestones(lot.opening)  # offer validity: J60, J120-45, J90 checkpoints; J120 deadline
    for milestone, due in ms.value.items():
        r = rules.alert_level(due, as_of, deadline_type="deadline" if milestone == "j120" else "checkpoint",
                              policy=policy)
        if r.value:
            add(milestone, due, r, ms.rule_id, ms.kind, ms.status, ms.source, list(ms.flags),
                legal_ref if milestone == "j120" else None)

    # art. 72: commission opinion within 20 days of the complete file (submission date stands in)
    if lot.commission_submission and not lot.commission_opinion and not lot.board_date:
        rule = rules.get_deadline("control_commission_opinion")
        due = lot.commission_submission.date() + timedelta(days=rule.days)
        r = rules.alert_level(due, as_of, policy=policy)
        if r.value:
            add(rule.id, due, r, rule.id, rule.kind, rule.status, rule.source,
                [rule.status, "trigger_is_commission_submission"])
    return out


def list_alerts(as_of: date | None = None, levels: list[AlertLevel] | None = None, n: int | None = None,
                repo: Repository | None = None) -> list[Alert]:
    as_of = as_of or get_settings().today()
    policy = rules.alert_policy()
    alerts = [a for t in (repo or repository()).list_lots() if n is None or t.n == n
              for a in lot_alerts(t, as_of, policy) if levels is None or a.level in levels]
    return sorted(alerts, key=lambda a: (SEVERITY[a.level], a.days_left, a.n, a.lot_id))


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
