"""proc_drafts implementation: store choice, the rules of the trust gate, audit entries, health."""
from __future__ import annotations

import logging
import threading
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any, Protocol

from kernel.config import get_settings
from kernel.health import ModuleHealth
from modules.audit import contract as audit
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, MAX_LIMIT, MAX_TEXT_LENGTH, REQUIRED_FIELDS, SCHEMA, Actor, Draft,
    DraftCalculation, DraftEvent, DraftKind, DraftNotFound, DraftRejected, DraftStatus, DraftStoreResetRefused,
    DraftWithHistory,
)

logger = logging.getLogger(__name__)

_memory = None
_memory_lock = threading.Lock()


class DraftStore(Protocol):
    def insert(self, draft: Draft, event: DraftEvent) -> tuple[Draft, bool]: ...
    def get(self, draft_id: int) -> Draft | None: ...
    def list(self, status: DraftStatus | None, kind: DraftKind | None, target: str | None,
             limit: int) -> list[Draft]: ...
    def save_change(self, updated: Draft, expected_version: int, event: DraftEvent) -> Draft | None: ...
    def events(self, draft_id: int) -> list[DraftEvent]: ...
    def ping(self) -> dict: ...


def _store_name() -> str:
    return get_settings().drafts_store


def store() -> DraftStore:
    global _memory
    if _store_name() == "memory":
        with _memory_lock:
            if _memory is None:
                from modules.proc_drafts.adapters.memory import MemoryDraftStore
                _memory = MemoryDraftStore()
            return _memory
    from modules.proc_drafts.adapters.sql import SqlDraftStore
    return SqlDraftStore()


def _use(given: DraftStore | None) -> DraftStore:
    return given if given is not None else store()


def _reset_memory_store() -> None:
    global _memory
    with _memory_lock:
        _memory = None


def reset_memory_store_for_tests() -> None:
    if _store_name() != "memory":
        raise DraftStoreResetRefused(
            "Réinitialisation refusée : le magasin de brouillons configuré n'est pas la mémoire.")
    _reset_memory_store()


def _now(now: datetime | None) -> datetime:
    moment = now or datetime.now(UTC)
    if moment.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return moment


def _clean_note(note: str | None) -> str | None:
    if note is None:
        return None
    note = note.strip()
    if len(note) > MAX_TEXT_LENGTH:
        raise DraftRejected(f"La note dépasse {MAX_TEXT_LENGTH} caractères.")
    return note or None


# ---- audit ------------------------------------------------------------------------------------


def _audit(draft: Draft, action: str, actor_id: str, actor_kind: str, at: datetime,
           decision: str | None = None) -> None:
    """One audit entry per change; no wording field and no note are copied into it (they can hold names)."""
    calc = draft.calculation
    event = audit.AuditEvent(
        dedupe_key=f"proc_drafts:{draft.id}:{action}:{draft.version}",
        at=at, actor=actor_id, actor_kind=actor_kind, module="proc_drafts",
        action=f"proc_drafts.draft_{action}", target=f"draft:{draft.id}",
        sources=[audit.SourceRef(kind="record", ref=draft.target)],
        calculation=None if calc is None else audit.Calculation(
            name=calc.name, version=calc.version, inputs=calc.inputs, output=calc.output),
        validation=None if decision is None else audit.Validation(by=actor_id, at=at, decision=decision),
        details={"kind": draft.kind, "version": draft.version, "status": draft.status},
    )
    audit.record(event)  # AuditWriteFailed propagates: the change is committed, the caller must know


# ---- the trust gate ---------------------------------------------------------------------------


def _check_fields(kind: DraftKind, fields: dict[str, Any]) -> None:
    missing = REQUIRED_FIELDS[kind] - fields.keys()
    if missing:
        raise DraftRejected(f"Champs calculés manquants : {', '.join(sorted(missing))}.")
    for key in EDITABLE_FIELDS[kind] & fields.keys():
        value = fields[key]
        if value is not None and (not isinstance(value, str) or len(value) > MAX_TEXT_LENGTH):
            raise DraftRejected(f"Le champ {key} doit être un texte de {MAX_TEXT_LENGTH} caractères au plus.")


def create_draft(kind: DraftKind, target: str, title: str, fields: dict[str, Any], *,
                 created_by: str = "system", calculation: DraftCalculation | None = None,
                 now: datetime | None = None, store: DraftStore | None = None) -> Draft:
    if kind not in DRAFT_KINDS:
        raise DraftRejected(f"Type de projet inconnu : {kind}.")
    _check_fields(kind, fields)
    at = _now(now)
    draft = Draft(kind=kind, target=target, title=title, fields=dict(fields), calculation=calculation,
                  created_by=created_by, created_at=at)
    event = DraftEvent(at=at, action="created", actor=None if created_by == "system" else created_by,
                       note="Projet préparé par Rassed, à valider.", version=1)
    target_store = _use(store)
    saved, created = target_store.insert(draft, event)
    if created:
        _audit(saved, "created", created_by, "system" if created_by == "system" else "user", at)
    return saved


def get_draft(draft_id: int, store: DraftStore | None = None) -> DraftWithHistory | None:
    target_store = _use(store)
    draft = target_store.get(draft_id)
    if draft is None:
        return None
    return DraftWithHistory(draft=draft, history=target_store.events(draft_id))


def list_drafts(status: DraftStatus | None = None, kind: DraftKind | None = None, target: str | None = None,
                limit: int = 100, store: DraftStore | None = None) -> list[Draft]:
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    return _use(store).list(status, kind, target, limit)


def _pending(draft_id: int, target_store: DraftStore) -> Draft:
    draft = target_store.get(draft_id)
    if draft is None:
        raise DraftNotFound("Projet introuvable.")
    if draft.status != "pending":
        raise DraftRejected("Ce projet est déjà décidé : il ne peut plus changer.")
    return draft


def edit_draft(draft_id: int, changes: dict[str, str], actor: Actor, *, note: str | None = None,
               now: datetime | None = None, store: DraftStore | None = None) -> Draft:
    target_store = _use(store)
    draft = _pending(draft_id, target_store)
    if not changes:
        raise DraftRejected("Aucune modification.")
    refused = set(changes) - EDITABLE_FIELDS[draft.kind]
    if refused:
        raise DraftRejected(
            "Ces champs sont calculés par Rassed et ne se modifient pas : " + ", ".join(sorted(refused)) + ".")
    fields = {**draft.fields, **{k: (v.strip() if isinstance(v, str) else v) for k, v in changes.items()}}
    _check_fields(draft.kind, fields)
    at = _now(now)
    updated = draft.model_copy(update={"fields": fields, "version": draft.version + 1})
    event = DraftEvent(at=at, action="edited", actor=actor.name,
                       note=_clean_note(note) or "Formulation modifiée : " + ", ".join(sorted(changes)) + ".",
                       version=updated.version)
    saved = target_store.save_change(updated, draft.version, event)
    if saved is None:
        raise DraftRejected("Le projet a changé entre-temps : rechargez-le.")
    _audit(saved, "edited", actor.id, "user", at)
    return saved


def decide(draft_id: int, decision: DraftStatus, actor: Actor, *, note: str | None = None,
           now: datetime | None = None, store: DraftStore | None = None) -> Draft:
    """Validate or discard. Validating sends nothing: the document is ready for a person to sign and send."""
    if decision not in ("validated", "discarded"):
        raise ValueError("decision must be validated or discarded")
    target_store = _use(store)
    draft = _pending(draft_id, target_store)
    at = _now(now)
    clean = _clean_note(note)
    updated = draft.model_copy(update={"status": decision, "version": draft.version + 1, "decided_by": actor.name,
                                       "decided_at": at, "decision_note": clean})
    default = ("Validé : prêt à être signé et envoyé par une personne." if decision == "validated"
               else "Écarté : ce projet ne sera pas utilisé.")
    event = DraftEvent(at=at, action=decision, actor=actor.name, note=clean or default, version=updated.version)
    saved = target_store.save_change(updated, draft.version, event)
    if saved is None:
        raise DraftRejected("Le projet a changé entre-temps : rechargez-le.")
    _audit(saved, decision, actor.id, "user", at, decision="confirmed" if decision == "validated" else "rejected")
    return saved


def render_document(draft_id: int, store: DraftStore | None = None) -> tuple[str, bytes]:
    from modules.proc_drafts import documents
    found = get_draft(draft_id, store)
    if found is None:
        raise DraftNotFound("Projet introuvable.")
    return documents.file_name(found.draft), documents.build_docx(found.draft)


# ---- drafts filled from other modules' facts -----------------------------------------------------

LEVEL_LABEL = {"reminder": "rappel", "due": "échéance", "overdue": "dépassé", "escalation": "escalade"}
MILESTONE_LABEL = {
    "j60": "J60 (point de contrôle)", "j90": "J90 (point de contrôle)", "j120_minus_45": "J120 − 45 (point de contrôle)",
    "j120": "J120 (fin de validité des offres)",
    "control_commission_opinion": "avis de la commission de contrôle (art. 72)",
    "works_statement_acceptance": "acceptation du décompte provisoire (art. 101)",
    "supplies_services_acceptance": "réception des fournitures ou services livrés (art. 101)",
    "payment_refusal_notice": "notification d'un refus de paiement (art. 102)",
    "payment_order": "ordonnancement du paiement (art. 103)",
    "payment_by_accountant": "paiement par le comptable public (art. 103)",
    "final_settlement_submission": "établissement du décompte définitif (art. 104)",
    "final_settlement_review": "examen du décompte définitif par la commission (art. 104)",
}
RULE_KIND_LABEL = {"legal": "légal", "contractual": "contractuel", "internal": "interne",
                   "recommendation": "recommandation"}


def reminder_from_alert(alert_id: int, *, created_by: str = "system", store: DraftStore | None = None) -> Draft:
    from modules.proc_contracts import contract as contracts
    alert = next((a for a in contracts.list_stored_alerts() if a.id == alert_id), None)
    if alert is None:
        raise DraftNotFound("Alerte introuvable.")
    if alert.status == "resolved":
        raise DraftRejected("Cette alerte est close : aucune relance à préparer.")
    label = f"AO {alert.n}" + (f", lot {alert.lot_id.split('.', 1)[1]}" if "." in alert.lot_id else "")
    legal = alert.legal_reference
    fields = {
        "tender_label": label,
        "milestone_label": MILESTONE_LABEL.get(alert.milestone, alert.milestone),
        "due": alert.due.isoformat(),
        "days_left": alert.days_left,
        "level_label": LEVEL_LABEL[alert.level],
        "rule_kind": RULE_KIND_LABEL[alert.kind] + (", à confirmer" if alert.rule_status == "to_confirm" else ""),
        "source": alert.source,
        "legal_reference": None if legal is None else f"art. {legal.article}, {legal.version}",
        "recipient": "Service des marchés",
        "subject": f"Relance : {label}, échéance {MILESTONE_LABEL.get(alert.milestone, alert.milestone)}",
        "extra_paragraph": "",
    }
    calc = DraftCalculation(name=alert.rule_id, version=alert.rule_status,
                            inputs={"alert_id": alert.id, "milestone": alert.milestone},
                            output={"due": alert.due.isoformat(), "days_left": alert.days_left})
    title = f"Relance {label} : {fields['milestone_label']} le {alert.due.strftime('%d/%m/%Y')}"
    return create_draft("reminder_letter", f"alert:{alert.id}", title, fields, created_by=created_by,
                        calculation=calc, store=store)


# ---- opening checklist and minutes --------------------------------------------------------------

AFI_TZ = timezone(timedelta(hours=1))  # Tunisia, UTC+1 all year, no daylight saving time (fixed offset, no tzdata)

INVITATION_RULE = {"simplified": "simplified_commission_invitation", "ordinary": "opening_commission_invitation"}
MISSING_DOCUMENTS_RULE = "missing_documents_period"


def _local(moment: datetime) -> datetime:
    """A naive opening is AFI local time; an aware one is converted to it."""
    return moment.replace(tzinfo=AFI_TZ) if moment.tzinfo is None else moment.astimezone(AFI_TZ)


def _held_time(moment: datetime | None) -> str | None:
    """HH:MM of an opening, or None when it is date only (midnight)."""
    if moment is None:
        return None
    local = _local(moment)
    return None if (local.hour, local.minute) == (0, 0) else local.strftime("%H:%M")


def _session_started(opening: datetime, now: datetime) -> bool:
    """With a held time the datetimes are compared, without one the dates, both in AFI time."""
    local = _local(opening)
    if _held_time(opening) is not None:
        return local <= now
    return local.date() <= now.astimezone(AFI_TZ).date()


def _tender_facts(lots: list) -> dict[str, Any]:
    """The facts both opening documents share, read from an allow-list of lot attributes only."""
    ordered = sorted(lots, key=lambda lot: lot.id)
    first = ordered[0]
    entries = []
    for lot in ordered:
        local = None if lot.opening is None else _local(lot.opening)
        entries.append({"id": lot.id, "label": lot.lot,
                        "opening": None if local is None else local.date().isoformat(),
                        "opening_time": _held_time(lot.opening)})
    held = {(e["opening"], e["opening_time"]) for e in entries if e["opening"] is not None}
    complete = all(e["opening"] is not None for e in entries)
    dates = {e["opening"] for e in entries}
    times = {e["opening_time"] for e in entries}
    opening = next(iter(dates)) if complete and len(dates) == 1 else None
    opening_time = next(iter(times)) if opening is not None and len(times) == 1 else None
    return {
        "tender_n": first.n,
        "tender_label": f"AO {first.n}",
        "reference": first.reference,
        "object": first.object,
        "nature": first.nature,
        "opening": opening,
        "opening_time": opening_time,
        "opening_varies": len(held) > 1,
        "lots": entries,
    }


def _rule_item(rule_id: str | None, trigger: date | None) -> dict[str, Any]:
    """A rule as Rassed holds it. With no trigger there is no due date, but the rule identity is still shown."""
    from modules.proc_rules import contract as rules
    if rule_id is None:
        return {"rule_id": None, "kind": None, "status": None, "source": None, "due": None}
    if trigger is None:
        rule = rules.get_deadline(rule_id)
        return {"rule_id": rule.id, "kind": rule.kind, "status": rule.status, "source": rule.source, "due": None}
    result = rules.deadline_for(rule_id, trigger)
    return {"rule_id": result.rule_id, "kind": result.kind, "status": result.status, "source": result.source,
            "due": None if result.value is None else result.value.isoformat()}


def _opening_fields(tender_n: int) -> dict[str, Any]:
    from modules.proc_contracts import contract as contracts
    lots = contracts.get_tender(tender_n)
    if not lots:
        raise DraftNotFound("Appel d'offres inconnu.")
    facts = _tender_facts(lots)
    trigger = None if facts["opening"] is None else date.fromisoformat(facts["opening"])
    facts["missing_documents"] = _rule_item(MISSING_DOCUMENTS_RULE, trigger)
    facts["observations"] = ""
    facts["_lots"] = lots
    return facts


def _opening_draft(kind: DraftKind, title: str, name: str, facts: dict[str, Any], created_by: str,
                   at: datetime, store: DraftStore | None) -> Draft:
    checks = facts.get("checks", [])
    items = [i for i in [*checks, facts["missing_documents"]] if i["rule_id"]]
    invitation = checks[0]["due"] if checks else None
    calc = DraftCalculation(
        name=name, version="1",
        inputs={"tender_n": facts["tender_n"], "lot_ids": [lot["id"] for lot in facts["lots"]],
                "opening": facts["opening"], "opening_time": facts["opening_time"]},
        output={"rule_ids": [i["rule_id"] for i in items], "rule_statuses": [i["status"] for i in items],
                "invitation_due": invitation})
    return create_draft(kind, f"tender:{facts['tender_n']}", title, facts, created_by=created_by,
                        calculation=calc, now=at, store=store)


def opening_checklist_from_tender(tender_n: int, *, created_by: str = "system", now: datetime | None = None,
                                  store: DraftStore | None = None) -> Draft:
    at = _now(now)
    facts = _opening_fields(tender_n)
    facts.pop("_lots")
    trigger = None if facts["opening"] is None else date.fromisoformat(facts["opening"])
    facts["checks"] = [_rule_item(INVITATION_RULE.get(facts["nature"]), trigger)]
    title = f"Liste de contrôle d'ouverture des plis — AO {tender_n}"
    return _opening_draft("opening_checklist", title, "opening_checklist", facts, created_by, at, store)


def opening_minutes_from_tender(tender_n: int, *, created_by: str = "system", now: datetime | None = None,
                                store: DraftStore | None = None) -> Draft:
    at = _now(now)
    facts = _opening_fields(tender_n)
    lots = facts.pop("_lots")
    if any(lot.opening is not None and not _session_started(lot.opening, at) for lot in lots):
        raise DraftRejected("La séance d'ouverture n'a pas encore eu lieu.")
    title = f"Procès-verbal d'ouverture des plis — AO {tender_n}"
    return _opening_draft("opening_minutes", title, "opening_minutes", facts, created_by, at, store)


def health(store: DraftStore | None = None) -> ModuleHealth:
    name = _store_name()
    try:
        details = {"store": name, **{k: v for k, v in _use(store).ping().items() if k != "store"}}
        return ModuleHealth(module="proc_drafts", status="ok", db_schema=SCHEMA, details=details)
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="proc_drafts", status="down", db_schema=SCHEMA,
                            details={"store": name, "error": type(e).__name__})
