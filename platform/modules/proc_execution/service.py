"""proc_execution implementation: sample contracts, recorded deliveries, penalties, exposure, the penalty letter."""
from __future__ import annotations

import logging
import threading
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import yaml

from kernel.config import get_settings
from kernel.health import ModuleHealth
from modules.audit import contract as audit
from modules.proc_contracts import contract as tenders
from modules.proc_execution.contract import (
    MAX_NOTE_LENGTH, POST_AWARD_PHASES, SAMPLE_LABEL, SCHEMA, STATE_FR, Acceptance, Amendment, ContractNotFound,
    Delivery, DeliveryRejected, ExecutionContract, Exposure, FinalSettlement, Guarantee, Payment, PaymentStatement,
    PenaltyLine, PhaseRecord, PhaseRejected, ServiceOrder, SignedContract,
)
from modules.proc_rules import contract as rules
from modules.proc_rules.contract import Suspension

logger = logging.getLogger(__name__)

SAMPLE_FILE = Path(__file__).with_name("sample_contracts.yaml")
_memory = None
_phase_memory = None
_memory_lock = threading.Lock()


class DeliveryStore(Protocol):
    def add(self, delivery: Delivery) -> Delivery: ...
    def latest(self) -> dict[str, Delivery]: ...
    def history(self, ref: str) -> list[Delivery]: ...
    def ping(self) -> dict: ...


def _store_name() -> str:
    return get_settings().execution_store


def store() -> DeliveryStore:
    global _memory
    if _store_name() == "memory":
        with _memory_lock:
            if _memory is None:
                from modules.proc_execution.adapters.memory import MemoryDeliveryStore
                _memory = MemoryDeliveryStore()
            return _memory
    from modules.proc_execution.adapters.sql import SqlDeliveryStore
    return SqlDeliveryStore()


def _use(given: DeliveryStore | None) -> DeliveryStore:
    return given if given is not None else store()


class PhaseStore(Protocol):
    """The seven phases after the award (#68), append-only."""
    def add(self, record: PhaseRecord) -> PhaseRecord: ...
    def history(self, phase: str, contract_ref: str) -> list[PhaseRecord]: ...
    def ping(self) -> dict: ...


def phase_store() -> PhaseStore:
    """Chosen like `store()`: EXECUTION_STORE=memory or the database."""
    global _phase_memory
    if _store_name() == "memory":
        with _memory_lock:
            if _phase_memory is None:
                from modules.proc_execution.adapters.memory import MemoryPhaseStore
                _phase_memory = MemoryPhaseStore()
            return _phase_memory
    from modules.proc_execution.adapters.sql import SqlPhaseStore
    return SqlPhaseStore()


def _use_phases(given: PhaseStore | None) -> PhaseStore:
    return given if given is not None else phase_store()


def _reset_memory_store() -> None:
    global _memory, _phase_memory
    with _memory_lock:
        _memory = None
        _phase_memory = None


class SampleDataError(ValueError):
    """The sample file breaks a rule of #57 (label, payments, duplicates)."""


def _row_label(row: dict, where: str) -> str:
    if row.get("label") != SAMPLE_LABEL:
        raise SampleDataError(f"{where}: every sample row must carry label: {SAMPLE_LABEL}")
    return SAMPLE_LABEL


def parse_sample(data: dict) -> tuple[str, tuple[ExecutionContract, ...]]:
    """Check and build the sample contracts: every contract and payment labelled « simulé », payments in date
    order and never above the contract amount, unique refs."""
    contracts = []
    for c in data["contracts"]:
        _row_label(c, f"contract {c.get('ref')}")
        payments = [Payment(paid_on=p["paid_on"], amount_excl_vat=Decimal(str(p["amount_excl_vat"])),
                            label=_row_label(p, f"payment of {c['ref']}")) for p in c.get("payments") or []]
        if [p.paid_on for p in payments] != sorted(p.paid_on for p in payments):
            raise SampleDataError(f"contract {c['ref']}: payments must be in date order")
        amount = Decimal(str(c["amount_excl_vat"]))
        if sum((p.amount_excl_vat for p in payments), Decimal("0")) > amount:
            raise SampleDataError(f"contract {c['ref']}: payments exceed the contract amount")
        suspensions = [Suspension(start=x["start"], end=x["end"], document=x.get("document"),
                                  validated_by=x.get("validated_by"))
                       for x in c.get("suspensions") or [] if _row_label(x, f"suspension of {c['ref']}")]
        suspension_days = int(c.get("suspension_days") or 0)
        if suspensions and sum((x.end - x.start).days + 1 for x in suspensions if x.counts) != suspension_days:
            raise SampleDataError(f"contract {c['ref']}: suspension periods do not add up to suspension_days")
        if c.get("start") and c["start"] >= c["due"]:
            raise SampleDataError(f"contract {c['ref']}: start must be before due")
        progress = c.get("physical_progress")
        contracts.append(ExecutionContract(
            ref=c["ref"], tender_label=c["tender_label"], subject=c["subject"], amount_excl_vat=amount,
            daily_rate=str(c["daily_rate"]), due=c["due"], delivered=c.get("delivered"),
            delivered_source="sample" if c.get("delivered") else None,
            suspension_days=suspension_days, start=c.get("start"), suspensions=suspensions,
            physical_progress=None if progress is None else Decimal(str(progress)), payments=payments))
    refs = [c.ref for c in contracts]
    if len(refs) != len(set(refs)):
        raise SampleDataError("duplicate contract ref in sample_contracts.yaml")
    return str(data["source"]), tuple(contracts)


@lru_cache(maxsize=1)
def _sample() -> tuple[str, tuple[ExecutionContract, ...]]:
    return parse_sample(yaml.safe_load(SAMPLE_FILE.read_text(encoding="utf-8")))


def sample_source() -> str:
    return _sample()[0]


def list_contracts(store: DeliveryStore | None = None) -> list[ExecutionContract]:
    recorded = _use(store).latest()
    out = []
    for c in _sample()[1]:
        d = recorded.get(c.ref)
        out.append(c if d is None else c.model_copy(update={"delivered": d.delivered, "delivered_source": "recorded"}))
    return out


def _as_of(as_of: date | None) -> date:
    return as_of or get_settings().today()


def _fmt(value: Decimal) -> str:
    return f"{value:,.3f}".replace(",", " ").replace(".", ",")


def line_for(c: ExecutionContract, as_of: date) -> PenaltyLine:
    """Days late = calendar days from the due date to the delivery (or to as_of while undelivered), minus suspensions."""
    end = c.delivered if c.delivered is not None else as_of
    days_late = max(0, (end - c.due).days - c.suspension_days)
    if c.delivered is not None:
        state = "late_delivered" if days_late > 0 else "on_time"
    else:
        state = "late_ongoing" if days_late > 0 else "in_progress"
    r = rules.late_penalty(c.amount_excl_vat, c.daily_rate, days_late)
    penalty, uncapped, cap = Decimal(r.value), Decimal(r.details["uncapped"]), Decimal(r.details["cap"])
    formula = (f"{_fmt(c.amount_excl_vat)} × {c.daily_rate} × {days_late} jour{'s' if days_late > 1 else ''}"
               f" = {_fmt(uncapped)} TND ; plafond 5 % = {_fmt(cap)} TND")
    flags = list(r.flags) + ["sample_data"]
    if c.delivered is None and days_late > 0:
        flags.append("still_running")  # grows each day until a person records the delivery
    paid = c.paid(as_of)
    remaining = max(Decimal("0"), c.amount_excl_vat - paid)
    beyond = max(Decimal("0"), penalty - remaining)
    if beyond > 0:
        flags.append("penalty_exceeds_remaining_payments")
    return PenaltyLine(contract=c, as_of=as_of, state=state, state_label=STATE_FR[state], days_late=days_late,
                       penalty=penalty, uncapped=uncapped, cap=cap, capped=bool(r.details["capped"]),
                       paid=paid, remaining_to_pay=remaining, beyond_remaining=beyond, formula=formula, rule_id=r.rule_id, source=f"{r.source} ; {sample_source()}", flags=flags)


def penalty_lines(as_of: date | None = None, store: DeliveryStore | None = None) -> list[PenaltyLine]:
    day = _as_of(as_of)
    lines = [line_for(c, day) for c in list_contracts(store)]
    return sorted(lines, key=lambda x: (-x.penalty, -x.days_late, x.contract.ref))


def penalty_line(ref: str, as_of: date | None = None, store: DeliveryStore | None = None) -> PenaltyLine:
    c = next((c for c in list_contracts(store) if c.ref == ref), None)
    if c is None:
        raise ContractNotFound("Marché introuvable.")
    return line_for(c, _as_of(as_of))


def exposure(as_of: date | None = None, store: DeliveryStore | None = None) -> Exposure:
    lines = penalty_lines(as_of, store)
    by_state: dict[str, Decimal] = {}
    for x in lines:
        by_state[x.state] = by_state.get(x.state, Decimal("0")) + x.penalty
    return Exposure(as_of=_as_of(as_of), total=sum((x.penalty for x in lines), Decimal("0")),
                    by_state=by_state, paid=sum((x.paid for x in lines), Decimal("0")),
                    remaining_to_pay=sum((x.remaining_to_pay for x in lines), Decimal("0")),
                    beyond_remaining=sum((x.beyond_remaining for x in lines), Decimal("0")),
                    late_contracts=sum(1 for x in lines if x.days_late > 0),
                    capped_contracts=sum(1 for x in lines if x.capped), contracts=len(lines))


def record_delivery(ref: str, delivered: date, *, user_id: str, user_name: str, confirmed: bool,
                    note: str | None = None, as_of: date | None = None, now: datetime | None = None,
                    store: DeliveryStore | None = None) -> Delivery:
    if not confirmed:
        raise DeliveryRejected("La date de livraison doit être confirmée par une personne (confirmed: true).")
    contract = next((c for c in _sample()[1] if c.ref == ref), None)
    if contract is None:
        raise ContractNotFound("Marché introuvable.")
    if delivered > _as_of(as_of):
        raise DeliveryRejected("La date de livraison ne peut pas être dans le futur.")
    note = (note or "").strip() or None
    if note is not None and len(note) > MAX_NOTE_LENGTH:
        raise DeliveryRejected(f"La note dépasse {MAX_NOTE_LENGTH} caractères.")
    at = now or datetime.now(UTC)
    saved = _use(store).add(Delivery(contract_ref=ref, delivered=delivered, recorded_by=user_id,
                                     recorded_by_name=user_name, recorded_at=at, note=note))
    line = line_for(contract.model_copy(update={"delivered": delivered, "delivered_source": "recorded"}),
                    _as_of(as_of))
    audit.record(audit.AuditEvent(
        dedupe_key=f"proc_execution:delivery:{saved.id}", at=at, actor=user_id, actor_kind="user",
        module="proc_execution", action="proc_execution.delivery_recorded", target=f"contract:{ref}",
        sources=[audit.SourceRef(kind="rule", ref=line.rule_id)],
        calculation=audit.Calculation(name="late_penalty", version="sample",
                                      inputs={"days_late": line.days_late, "daily_rate": contract.daily_rate},
                                      output=str(line.penalty)),
        validation=audit.Validation(by=user_id, at=at, decision="confirmed"),
        details={"delivered": delivered.isoformat(), "sample": True},
    ))
    return saved


def deliveries(ref: str, store: DeliveryStore | None = None) -> list[Delivery]:
    if not any(c.ref == ref for c in _sample()[1]):
        raise ContractNotFound("Marché introuvable.")
    return _use(store).history(ref)


# ---- the seven phases after the award (#68) -------------------------------------------------------------------------
# Facts come from code: every date, amount and sequence below is checked here, never by a model. The over-amount check is
# arithmetic and labelled « interne »: no legal threshold is applied (articles 101 to 104 are R2-02).
def _dates(record: PhaseRecord) -> list[tuple[str, date]]:
    """The dates a record states, each of which must have happened already."""
    match record:
        case SignedContract() | Amendment():
            return [("signature", record.signed_on)]
        case ServiceOrder():
            return [("ordre de service", record.issued_on)]
        case PaymentStatement():
            return [("décompte", record.submitted_on)] + ([("paiement", record.paid_on)] if record.paid_on else [])
        case Acceptance():
            return [("réception", record.on)]
        case Guarantee():
            return [("émission", record.issued_on)] + ([("mainlevée", record.released_on)] if record.released_on else [])
        case FinalSettlement():
            return [("règlement définitif", record.settled_on)]


def _recorded_contract(ref: str, ps: PhaseStore) -> SignedContract | None:
    found = ps.history("contract", ref)
    return found[0] if found else None


def _contract_amount(ref: str, ps: PhaseStore) -> Decimal:
    recorded = _recorded_contract(ref, ps)
    if recorded is not None:
        return recorded.amount_excl_vat
    return next(c.amount_excl_vat for c in _sample()[1] if c.ref == ref)


def _check_lot(lot_id: str) -> None:
    """The lot exists in the tracking table (through proc_contracts' contract, the only door)."""
    if not any(t.id == lot_id for t in tenders.get_tender(int(lot_id.split(".")[0]))):
        raise PhaseRejected(f"Lot inconnu : {lot_id}.")


def _check_order(record: ServiceOrder, history: list[ServiceOrder]) -> None:
    """start, then stop and resume in turn; no order dated before the previous one."""
    if not history:
        if record.kind != "start":
            raise PhaseRejected("Le premier ordre de service doit être un ordre de démarrage.")
        return
    last = history[-1]
    if record.kind == "start":
        raise PhaseRejected("Le marché a déjà un ordre de démarrage.")
    running = last.kind in ("start", "resume")
    if record.kind == "stop" and not running:
        raise PhaseRejected("Le marché est déjà à l'arrêt : un ordre de reprise doit précéder un nouvel arrêt.")
    if record.kind == "resume" and running:
        raise PhaseRejected("Le marché n'est pas à l'arrêt : il n'y a rien à reprendre.")
    if record.issued_on < last.issued_on:
        raise PhaseRejected(f"L'ordre est daté du {record.issued_on}, avant le précédent ({last.issued_on}).")


def _check_statement(record: PaymentStatement, history: list[PaymentStatement], allowed: Decimal) -> None:
    if record.paid_on is not None and record.paid_on < record.submitted_on:
        raise PhaseRejected(f"Le paiement ({record.paid_on}) précède le décompte ({record.submitted_on}).")
    if record.kind == "final" and any(p.kind == "final" for p in history):
        raise PhaseRejected("Le décompte final est déjà enregistré.")
    total = sum((p.amount_excl_vat for p in history), Decimal("0")) + record.amount_excl_vat
    if total > allowed:
        raise PhaseRejected(f"Contrôle interne : les décomptes ({_fmt(total)} TND HT) dépassent le montant du marché "
                            f"avec ses avenants ({_fmt(allowed)} TND HT).")


def _check_amendment(record: Amendment, signed: SignedContract | None) -> None:
    if record.amount_delta == 0 and record.days_delta == 0:
        raise PhaseRejected("Un avenant change le montant ou le délai : les deux écarts sont nuls.")
    if signed is not None and record.signed_on < signed.signed_on:
        raise PhaseRejected(f"L'avenant ({record.signed_on}) précède la signature du marché ({signed.signed_on}).")


def _check_acceptance(record: Acceptance, history: list[Acceptance]) -> None:
    if any(a.kind == record.kind for a in history):
        raise PhaseRejected("La réception " + ("provisoire" if record.kind == "provisional" else "définitive")
                            + " est déjà enregistrée.")
    if record.kind == "final":
        provisional = next((a for a in history if a.kind == "provisional"), None)
        if provisional is None:
            raise PhaseRejected("La réception définitive suppose une réception provisoire enregistrée.")
        if record.on < provisional.on:
            raise PhaseRejected(f"La réception définitive ({record.on}) précède la provisoire ({provisional.on}).")


def _check_guarantee(record: Guarantee, history: list[Guarantee]) -> None:
    if record.released_on is None:
        return
    if record.released_on < record.issued_on:
        raise PhaseRejected(f"La mainlevée ({record.released_on}) précède l'émission ({record.issued_on}).")
    if not any(g.kind == record.kind and g.released_on is None for g in history):
        raise PhaseRejected(f"Aucune garantie de ce type ({record.kind}) n'a été émise : rien à libérer.")


def _check_settlement(record: FinalSettlement, history: list[FinalSettlement], acceptances: list[Acceptance]) -> None:
    if history:
        raise PhaseRejected("Le règlement définitif est déjà enregistré.")
    final = next((a for a in acceptances if a.kind == "final"), None)
    if final is None:
        raise PhaseRejected("Le règlement définitif suppose une réception définitive enregistrée.")
    if record.settled_on < final.on:
        raise PhaseRejected(f"Le règlement ({record.settled_on}) précède la réception définitive ({final.on}).")


def _known_contract(ref: str, ps: PhaseStore) -> None:
    if not (any(c.ref == ref for c in _sample()[1]) or _recorded_contract(ref, ps) is not None):
        raise ContractNotFound("Marché introuvable.")


def record_phase(record: PhaseRecord, *, user_id: str, user_name: str, confirmed: bool, as_of: date | None = None,
                 now: datetime | None = None, store: PhaseStore | None = None) -> PhaseRecord:
    """Human action (BF18): checks, stores one record of a phase, then writes its audit entry."""
    if not confirmed:
        raise PhaseRejected("L'enregistrement doit être confirmé par une personne (confirmed: true).")
    if not user_id.strip():
        raise PhaseRejected("Une personne nommée doit confirmer l'enregistrement.")
    today = _as_of(as_of)
    for label, when in _dates(record):
        if when > today:
            raise PhaseRejected(f"La date de {label} ne peut pas être dans le futur.")
    ps = _use_phases(store)
    ref, phase = record.contract_ref, record.phase
    if isinstance(record, SignedContract):
        if any(c.ref == ref for c in _sample()[1]) or _recorded_contract(ref, ps) is not None:
            raise PhaseRejected("Ce marché existe déjà : une référence ne se réutilise pas.")
        if record.lot_id is not None:
            _check_lot(record.lot_id)
    else:
        _known_contract(ref, ps)
        history = ps.history(phase, ref)
        match record:
            case ServiceOrder():
                _check_order(record, history)
            case PaymentStatement():
                deltas = sum((a.amount_delta for a in ps.history("amendments", ref)), Decimal("0"))
                _check_statement(record, history, _contract_amount(ref, ps) + deltas)
            case Amendment():
                _check_amendment(record, _recorded_contract(ref, ps))
            case Acceptance():
                _check_acceptance(record, history)
            case Guarantee():
                _check_guarantee(record, history)
            case FinalSettlement():
                _check_settlement(record, history, ps.history("acceptances", ref))
    at = now or datetime.now(UTC)
    saved = ps.add(record.model_copy(update={
        "id": None, "recorded_by": user_id.strip(), "recorded_by_name": user_name.strip(), "recorded_at": at,
        "note": (record.note or "").strip() or None}))
    audit.record(audit.AuditEvent(
        dedupe_key=f"proc_execution:{phase}:{saved.id}", at=at, actor=user_id.strip(), actor_kind="user",
        module="proc_execution", action=f"proc_execution.{phase}_recorded", target=f"contract:{ref}",
        sources=[audit.SourceRef(kind="record", ref=f"contract:{ref}")],
        validation=audit.Validation(by=user_id.strip(), at=at, decision="confirmed"),
        details={"phase": phase, "record_id": saved.id, "has_note": bool(saved.note)}))
    return saved


def phase_history(phase: str, contract_ref: str, store: PhaseStore | None = None) -> list[PhaseRecord]:
    if phase not in POST_AWARD_PHASES:
        raise PhaseRejected(f"Phase inconnue : {phase}.")
    ps = _use_phases(store)
    _known_contract(contract_ref, ps)
    return ps.history(phase, contract_ref)


def penalty_letter(ref: str, *, created_by: str, as_of: date | None = None, store: DeliveryStore | None = None):
    from modules.proc_drafts import contract as drafts
    line = penalty_line(ref, as_of, store)
    if line.days_late == 0:
        raise DeliveryRejected("Aucun retard : pas de courrier de pénalités à préparer.")
    c = line.contract
    fields = {
        "contract_ref": c.ref, "tender_label": c.tender_label, "due": c.due.isoformat(),
        "delivered": (c.delivered or line.as_of).isoformat(), "days_late": line.days_late,
        "amount_excl_vat": str(c.amount_excl_vat), "daily_rate": c.daily_rate, "penalty": str(line.penalty),
        "cap": str(line.cap), "capped": line.capped, "formula": line.formula, "source": line.source,
        "paid": str(line.paid), "remaining_to_pay": str(line.remaining_to_pay),
        "beyond_remaining": str(line.beyond_remaining),
        "sample": True, "recipient": "Service des marchés", "supplier": f"Titulaire du marché {c.ref}",
        "subject": f"Pénalités de retard, marché {c.ref}", "extra_paragraph": "",
    }
    notes = []
    if c.delivered is None:
        notes.append(f"L'exécution n'est pas encore constatée : retard compté jusqu'au "
                     f"{line.as_of.strftime('%d/%m/%Y')}.")
    if line.beyond_remaining > 0:
        notes.append(f"Le reste à payer ({_fmt(line.remaining_to_pay)} TND) ne couvre pas la pénalité : "
                     f"{_fmt(line.beyond_remaining)} TND restent à recouvrer, à décider par l'AFI.")
    fields["extra_paragraph"] = " ".join(notes)
    calc = drafts.DraftCalculation(name="late_penalty", version="sample",
                                   inputs={"contract": c.ref, "days_late": line.days_late,
                                           "daily_rate": c.daily_rate},
                                   output={"penalty": str(line.penalty), "capped": line.capped})
    title = f"Pénalités {c.ref} : {line.days_late} jours de retard, {_fmt(line.penalty)} TND (simulé)"
    return drafts.create_draft("penalty_letter", f"contract:{c.ref}", title, fields, created_by=created_by,
                               calculation=calc)


def health(store: DeliveryStore | None = None) -> ModuleHealth:
    name = _store_name()
    try:
        details = {"store": name, "sample_contracts": len(_sample()[1]),
                   **{k: v for k, v in _use(store).ping().items() if k != "store"}}
        return ModuleHealth(module="proc_execution", status="ok", db_schema=SCHEMA, details=details)
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="proc_execution", status="down", db_schema=SCHEMA,
                            details={"store": name, "error": type(e).__name__})
