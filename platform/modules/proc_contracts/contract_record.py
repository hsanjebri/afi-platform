"""The nine-phase contract record (#56): rules, flags, calculations and stage. Pure, no I/O.

Same idea as locations.py and plan_matching.py: service.py reads the store, this module decides. Every amount is
a Decimal quantised to the millime; the lot's float amount goes through `str` first so binary noise never enters
a total. Nothing here approves, pays, releases, sends or signs: it checks and labels facts a person recorded."""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from modules.proc_contracts.contract import (
    ENTRY_TRIGGERS, NOTE_MAX, OPTIONAL_PHASES, PHASES, Acceptance, Amendment, BidReceived, CommitteeSessionEntry,
    ContractRecord, ContractStage, EntryRejected, ExecutionEvent, GuaranteeLodged, GuaranteeReleased, PaymentStatement, Phase,
    PhaseStatus, PlanLine, RecordEntry, RecordedEntry, RecordedEvent, ServiceOrder, TenderLot,
)

MILLIME = Decimal("0.001")
ZERO = Decimal("0.000")

PHASE_OF: dict[str, Phase] = {
    "bid": "bids", "committee_session": "committee_sessions", "service_order": "service_orders",
    "payment_statement": "payment_statements", "amendment": "amendments", "acceptance": "acceptances",
    "guarantee": "guarantees", "guarantee_release": "guarantees", "execution_event": "payment_statements",
}
# a lot that did not succeed has no execution: bids, sessions and bid guarantees stay recordable
EXECUTION_KINDS = frozenset({"service_order", "payment_statement", "amendment", "acceptance", "execution_event"})
# event -> (kinds of the entry it concerns: None when it must have none)
_STATEMENTS = (("payment_statement", "interim"), ("payment_statement", "final"))
EVENT_TARGETS: dict[str, tuple[tuple[str, str], ...] | None] = {
    "delivery": None, "statement_accepted": _STATEMENTS,
    "payment_refused": _STATEMENTS + (("acceptance", "provisional"), ("acceptance", "final")),
    "file_regularized": _STATEMENTS, "payment_ordered": _STATEMENTS, "payment_order_received": _STATEMENTS,
    "payment_made": _STATEMENTS, "settlement_received": None, "settlement_reviewed": None,
}
# one logical answer per statement (checked on the resolved root); the last two are one per lot
ONCE_PER_STATEMENT = frozenset({"statement_accepted", "payment_ordered", "payment_order_received", "payment_made"})
ONCE_PER_LOT = frozenset({"settlement_received", "settlement_reviewed"})
LASTING_GUARANTEES = frozenset({"performance", "retention"})    # held until the final acceptance
# last phase a lot must have covered once it reached a stage (D6); a stage before planning requires none
REQUIRED_THROUGH: dict[ContractStage, Phase | None] = {
    "not_planned": None, "planned": "planning", "tendering": "bids", "awarded": "committee_sessions",
    "signed": "contract", "in_execution": "service_orders", "provisionally_accepted": "acceptances",
    "finally_accepted": "acceptances", "settled": "guarantees",
}


def quantise(value: Decimal) -> Decimal:
    return value.quantize(MILLIME, rounding=ROUND_HALF_UP)


def subkind_of(entry: RecordEntry) -> str | None:
    """The sub-type column of an entry: the order, statement, acceptance, guarantee or body."""
    if isinstance(entry, CommitteeSessionEntry):
        return entry.body
    if isinstance(entry, ServiceOrder):
        return entry.order
    if isinstance(entry, PaymentStatement):
        return entry.statement
    if isinstance(entry, Acceptance):
        return entry.acceptance
    if isinstance(entry, GuaranteeLodged):
        return entry.guarantee
    if isinstance(entry, ExecutionEvent):
        return entry.event
    return None


def phase_of(entry: RecordEntry) -> Phase:
    if isinstance(entry, ExecutionEvent) and entry.event == "delivery":
        return "acceptances"
    return PHASE_OF[entry.kind]


def trigger_of(entry: RecordEntry) -> str | None:
    return ENTRY_TRIGGERS.get((entry.kind, subkind_of(entry)))


def is_execution(entry: RecordEntry) -> bool:
    """An entry that only exists once the contract runs (R5, `before_signature`)."""
    if entry.kind in EXECUTION_KINDS:
        return True
    return isinstance(entry, GuaranteeLodged) and entry.guarantee != "bid"


def entry_payload(rec: RecordedEntry) -> dict:
    """What the bus carries: no bidder, no amount, no note, no name (they are confidential or personal)."""
    return {"id": rec.id, "lot_id": rec.entry.lot_id, "kind": rec.entry.kind, "subkind": subkind_of(rec.entry),
            "on": rec.entry.on.isoformat(), "phase": rec.phase, "trigger": rec.trigger, "label": rec.entry.label}


# ---- rejections ----------------------------------------------------------------------------
def check_entry_request(entry: RecordEntry, as_of: date) -> None:
    """R1 to R3, R6 (note), R7, R8, R10: checks that need no data, run before touching the store."""
    if not entry.confirmed:
        raise EntryRejected("confirmation humaine requise (BF18) : confirmed doit valoir true")
    if not entry.recorded_by.strip():
        raise EntryRejected("recorded_by est obligatoire : qui enregistre ce fait ?")
    if entry.on > as_of:
        raise EntryRejected(f"date future ({entry.on}) : seuls les faits survenus s'enregistrent")
    if entry.note is not None and len(entry.note) > NOTE_MAX:
        raise EntryRejected(f"note trop longue : au plus {NOTE_MAX} caractères")
    if entry.corrects is not None and not entry.correction:
        raise EntryRejected("corrects n'est admis qu'avec correction=true")
    if entry.correction:
        if not (entry.note or "").strip():
            raise EntryRejected("une correction exige une note expliquant le changement")
        if entry.corrects is None:
            raise EntryRejected("une correction doit indiquer l'entrée remplacée (corrects)")
    if isinstance(entry, Amendment) and entry.amount_delta == 0 and entry.days_delta == 0:
        raise EntryRejected("un avenant sans incidence sur le montant ni sur le délai n'est pas enregistré")


# ---- current entries -----------------------------------------------------------------------
def superseded_ids(entries: list[RecordedEntry]) -> dict[int, int]:
    """Entry id -> id of the entry that replaces it (a correction names what it replaces)."""
    out: dict[int, int] = {}
    for rec in sorted(entries, key=lambda r: r.id or 0):
        if rec.entry.correction and rec.entry.corrects is not None and rec.id is not None:
            out[rec.entry.corrects] = rec.id
    return out


def resolve_entry_id(entries: list[RecordedEntry], entry_id: int) -> int:
    """The id of the current entry that replaced `entry_id`, following every correction; `entry_id` itself
    when it is current or unknown."""
    gone = superseded_ids(entries)
    seen = {entry_id}
    while entry_id in gone and gone[entry_id] not in seen:
        entry_id = gone[entry_id]
        seen.add(entry_id)
    return entry_id


def current_entries(entries: list[RecordedEntry]) -> list[RecordedEntry]:
    """Entries no later correction replaces, by date then id. Both rows stay in the store."""
    gone = superseded_ids(entries)
    return sorted((r for r in entries if r.id not in gone), key=lambda r: (r.entry.on, r.id or 0))


def with_superseded(entries: list[RecordedEntry]) -> list[RecordedEntry]:
    gone = superseded_ids(entries)
    return [r.model_copy(update={"superseded_by": gone.get(r.id)}) if r.id in gone else r for r in entries]


def _of(entries: list[RecordedEntry], cls: type) -> list[RecordedEntry]:
    return [r for r in entries if isinstance(r.entry, cls)]


# ---- calculations (Decimal, never float) -------------------------------------------------------
def original_amount(lot: TenderLot) -> Decimal | None:
    """The lot's amount to the millime. `str` first: Decimal(100000.0) would carry binary noise."""
    return None if lot.amount_tnd is None else quantise(Decimal(str(lot.amount_tnd)))


def amount_delta_sum(entries: list[RecordedEntry]) -> Decimal:
    return sum((r.entry.amount_delta for r in _of(entries, Amendment)), Decimal("0"))


def current_amount(original: Decimal | None, current: list[RecordedEntry]) -> Decimal | None:
    return None if original is None else quantise(original + amount_delta_sum(current))


def total_paid(current: list[RecordedEntry]) -> Decimal:
    return quantise(sum((r.entry.amount_excl_vat for r in _of(current, PaymentStatement)), Decimal("0")))


def current_days(lot: TenderLot, current: list[RecordedEntry]) -> int | None:
    if lot.contract_days is None:
        return None
    return lot.contract_days + sum(r.entry.days_delta for r in _of(current, Amendment))


def released_ids(current: list[RecordedEntry]) -> set[int]:
    return {r.entry.of_entry for r in _of(current, GuaranteeReleased)}


def outstanding_guarantees(current: list[RecordedEntry]) -> Decimal:
    done = released_ids(current)
    return quantise(sum((r.entry.amount for r in _of(current, GuaranteeLodged) if r.id not in done), Decimal("0")))


# ---- applying one entry ------------------------------------------------------------------------
def apply_entry(lot: TenderLot, entry: RecordEntry, existing: list[RecordedEntry], as_of: date,
                now: datetime) -> RecordedEntry:
    """Validate one entry against its lot and the lot's existing entries (R4 is the caller's: the lot is
    given). Returns the entry to store, with its flags. Raises EntryRejected; nothing is written here."""
    check_entry_request(entry, as_of)
    if lot.status == "unsuccessful" and is_execution(entry):
        raise EntryRejected(f"{lot.id} est infructueux : aucune entrée d'exécution à enregistrer")
    current = current_entries(existing)
    if entry.correction:
        target = next((r for r in existing if r.id == entry.corrects), None)
        if target is None:
            raise EntryRejected(f"entrée à corriger introuvable pour ce lot : {entry.corrects}")
        if target.entry.kind != entry.kind:
            raise EntryRejected(f"une correction remplace une entrée du même genre ({target.entry.kind}, "
                                f"pas {entry.kind})")
        if target.id not in {r.id for r in current}:
            raise EntryRejected(f"l'entrée {entry.corrects} a déjà été corrigée")
        if isinstance(target.entry, GuaranteeLodged) and target.id in released_ids(current):
            raise EntryRejected(f"la caution {entry.corrects} a une mainlevée enregistrée : corriger d'abord "
                                "la mainlevée")
    others = [r for r in current if r.id != entry.corrects]         # what stands once the correction applies
    _check_single_occurrence(entry, others)
    if isinstance(entry, GuaranteeReleased):
        _check_release(entry, others)
    if isinstance(entry, ExecutionEvent):
        _check_event(entry, others, existing)
    if isinstance(entry, Amendment):
        original = original_amount(lot)
        if original is not None and quantise(original + amount_delta_sum(others) + entry.amount_delta) <= 0:
            raise EntryRejected("cet avenant ramènerait le montant du marché à zéro ou moins")
    entry = entry.model_copy(update={
        "recorded_by": entry.recorded_by.strip(), "note": (entry.note or "").strip() or None})
    return RecordedEntry(entry=entry, n=lot.n, lot_label=lot.lot, phase=phase_of(entry),
                         trigger=trigger_of(entry), recorded_at=now, flags=entry_flags(lot, entry, others))


def _check_single_occurrence(entry: RecordEntry, others: list[RecordedEntry]) -> None:
    """R11: one start order, one provisional and one final acceptance, one final statement, and a number
    used once per lot for statements and for amendments. A correction replaces its target, so it is absent
    from `others`."""
    if isinstance(entry, ServiceOrder) and entry.order == "start":
        if any(r.entry.order == "start" for r in _of(others, ServiceOrder)):
            raise EntryRejected("l'ordre de service de démarrage est déjà enregistré : corriger l'entrée existante")
    if isinstance(entry, Acceptance):
        if any(r.entry.acceptance == entry.acceptance for r in _of(others, Acceptance)):
            raise EntryRejected(f"la réception {entry.acceptance} est déjà enregistrée : corriger l'entrée existante")
    if isinstance(entry, PaymentStatement):
        if entry.statement == "final" and any(r.entry.statement == "final" for r in _of(others, PaymentStatement)):
            raise EntryRejected("le décompte final est déjà enregistré : corriger l'entrée existante")
        if any(r.entry.number == entry.number for r in _of(others, PaymentStatement)):
            raise EntryRejected(f"le décompte n° {entry.number} existe déjà pour ce lot")
    if isinstance(entry, Amendment):
        if any(r.entry.number == entry.number for r in _of(others, Amendment)):
            raise EntryRejected(f"l'avenant n° {entry.number} existe déjà pour ce lot")


def _check_release(entry: GuaranteeReleased, others: list[RecordedEntry]) -> None:
    """R12: a release points at a current guarantee of this lot that is not released yet."""
    lodged = {r.id for r in _of(others, GuaranteeLodged)}
    if entry.of_entry not in lodged:
        raise EntryRejected(f"la mainlevée doit viser une caution enregistrée pour ce lot : {entry.of_entry}")
    if entry.of_entry in released_ids(others):
        raise EntryRejected(f"la caution {entry.of_entry} a déjà une mainlevée enregistrée")


def _check_event(entry: ExecutionEvent, others: list[RecordedEntry], existing: list[RecordedEntry]) -> None:
    """An event points at a current statement (or acceptance) of this lot when it needs one, and a chain step
    happens once per statement: the root is followed through corrections, so a correction opens no second chain."""
    allowed = EVENT_TARGETS[entry.event]
    if allowed is None:
        if entry.of_entry is not None:
            raise EntryRejected(f"l'événement {entry.event} ne vise aucune entrée : of_entry doit rester vide")
    else:
        if entry.of_entry is None:
            raise EntryRejected(f"l'événement {entry.event} doit viser un décompte ou une réception (of_entry)")
        target = next((r for r in others if r.id == entry.of_entry), None)
        if target is None:
            raise EntryRejected("of_entry doit être une entrée courante de ce lot : introuvable, corrigée ou "
                                "d'un autre lot")
        if (target.entry.kind, subkind_of(target.entry)) not in allowed:
            raise EntryRejected(f"l'événement {entry.event} ne peut pas viser ce genre d'entrée")
    if entry.event in ONCE_PER_LOT:
        if any(r.entry.event == entry.event for r in _of(others, ExecutionEvent)):
            raise EntryRejected(f"l'événement {entry.event} est déjà enregistré : corriger l'entrée existante")
    elif entry.event in ONCE_PER_STATEMENT:
        root = entry.of_entry
        if any(r.entry.event == entry.event and r.entry.of_entry is not None
               and resolve_entry_id(existing, r.entry.of_entry) == root for r in _of(others, ExecutionEvent)):
            raise EntryRejected(f"l'événement {entry.event} est déjà enregistré pour ce décompte : corriger "
                                "l'entrée existante")


# ---- flags (an entry out of the usual order is kept and labelled, never blocked) ----------------
def entry_flags(lot: TenderLot, entry: RecordEntry, others: list[RecordedEntry]) -> list[str]:
    flags: list[str] = []
    if isinstance(entry, BidReceived) and lot.opening is not None and entry.on > lot.opening.date():
        flags.append("bid_after_opening")
    if is_execution(entry):
        if lot.signature_date is None:
            flags.append("no_signature_recorded")
        elif entry.on < lot.signature_date.date():
            flags.append("before_signature")
    if isinstance(entry, PaymentStatement) and entry.statement != "advance":
        start = next((r for r in _of(others, ServiceOrder) if r.entry.order == "start"), None)
        if start is None or entry.on < start.entry.on:
            flags.append("statement_before_start_order")
    if isinstance(entry, Acceptance) and entry.acceptance == "final":
        provisional = next((r for r in _of(others, Acceptance) if r.entry.acceptance == "provisional"), None)
        if provisional is None or entry.on < provisional.entry.on:
            flags.append("final_acceptance_before_provisional")
    if isinstance(entry, GuaranteeReleased):
        target = next((r for r in _of(others, GuaranteeLodged) if r.id == entry.of_entry), None)
        if target is not None and target.entry.guarantee in LASTING_GUARANTEES:
            final = next((r for r in _of(others, Acceptance) if r.entry.acceptance == "final"), None)
            if final is None or entry.on < final.entry.on:
                flags.append("guarantee_released_before_final_acceptance")
    if isinstance(entry, ExecutionEvent) and entry.of_entry is not None:
        target = next((r for r in others if r.id == entry.of_entry), None)
        if target is not None and entry.on < target.entry.on:
            flags.append("event_before_its_entry")
    if isinstance(entry, ServiceOrder) and entry.order == "resume":
        stopped = False
        for r in sorted(_of(others, ServiceOrder), key=lambda r: (r.entry.on, r.id or 0)):
            if r.entry.on > entry.on:
                break
            if r.entry.order == "stop":
                stopped = True
            elif r.entry.order == "resume":
                stopped = False
        if not stopped:
            flags.append("resume_without_stop")
    return flags


# ---- the record --------------------------------------------------------------------------------
def _known(moment: datetime | None, as_of: date) -> date | None:
    """The date of a step of the lot, only once it is known on `as_of`."""
    return moment.date() if moment is not None and moment.date() <= as_of else None


def stage_of(lot: TenderLot, current: list[RecordedEntry], plan_line: PlanLine, as_of: date) -> ContractStage:
    """The furthest stage reached wins, like derive_status."""
    kinds = {(r.entry.kind, subkind_of(r.entry)) for r in current}
    if ("acceptance", "final") in kinds and ("payment_statement", "final") in kinds:
        return "settled"
    if ("acceptance", "final") in kinds:
        return "finally_accepted"
    if ("acceptance", "provisional") in kinds:
        return "provisionally_accepted"
    if ("service_order", "start") in kinds:
        return "in_execution"
    if _known(lot.signature_date, as_of):
        return "signed"
    if _known(lot.board_date, as_of):
        return "awarded"
    if _known(lot.opening, as_of) is not None or any(k[0] in ("bid", "committee_session") for k in kinds):
        return "tendering"
    if plan_line.status != "unmatched":
        return "planned"
    return "not_planned"


def build_record(lot: TenderLot, all_entries: list[RecordedEntry], lifecycle: list[RecordedEvent],
                 plan_line: PlanLine, as_of: date) -> ContractRecord:
    """The read model of one lot as known on `as_of`: entries dated later are left out."""
    entries = [r for r in all_entries if r.entry.on <= as_of]
    lifecycle = [e for e in lifecycle if e.on <= as_of]
    current = current_entries(entries)
    original = original_amount(lot)
    amount_now = current_amount(original, current)
    paid = total_paid(current)
    stage = stage_of(lot, current, plan_line, as_of)

    by_phase: dict[str, int] = {}
    for r in current:
        if r.entry.kind == "execution_event":       # an event never covers a phase on its own
            continue
        by_phase[r.phase] = by_phase.get(r.phase, 0) + 1
    signed_by_person = any(e.step == "signature_date" for e in lifecycle)
    phases: list[PhaseStatus] = []
    for phase in PHASES:
        count = by_phase.get(phase, 0)
        if phase == "planning":
            covered, source = plan_line.status != "unmatched", "plan_link"
        elif phase == "contract":
            covered, source = _known(lot.signature_date, as_of) is not None, "recorded" if signed_by_person else "import"
        elif phase == "committee_sessions" and not count:
            covered = _known(lot.commission_submission, as_of) is not None or _known(lot.board_date, as_of) is not None
            source = "import"
        else:
            covered, source = count > 0, "recorded"
        phases.append(PhaseStatus(phase=phase, covered=covered, source=source if covered else "none", entries=count))
    last = REQUIRED_THROUGH[stage]
    required = PHASES[:PHASES.index(last) + 1] if last else ()
    covered_phases = {p.phase for p in phases if p.covered}
    missing = [p for p in required if p not in covered_phases and p not in OPTIONAL_PHASES]

    flags: list[str] = []
    if amount_now is not None and paid > amount_now:
        flags.append("paid_exceeds_contract")
    if original is None:
        flags.append("contract_amount_unknown")
    moved = [str(r.id) for r in current if (r.n, r.lot_label) != (lot.n, lot.lot)]
    if moved:
        flags.append("lot_changed_since_recording:" + ",".join(moved))
    if any(r.entry.label == "simulé" for r in entries):
        flags.append("simulated_entries")
    from modules.proc_contracts.execution_deadlines import execution_deadlines   # it imports this module
    return ContractRecord(
        lot_id=lot.id, n=lot.n, plan_line=plan_line, stage=stage, phases=phases, missing_phases=missing,
        timeline=current, lifecycle=sorted(lifecycle, key=lambda e: (e.on, e.id or 0)),
        original_amount=original, current_amount=amount_now, total_paid=paid, contract_days=lot.contract_days,
        current_days=current_days(lot, current), outstanding_guarantees=outstanding_guarantees(current),
        flags=flags, simulated="simulated_entries" in flags,
        deadlines=execution_deadlines(lot, entries, as_of))
