"""proc_drafts implementation: store choice, the rules of the trust gate, audit entries, health."""
from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any, Protocol

from kernel.config import get_settings
from kernel.health import ModuleHealth
from modules.audit import contract as audit
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, MAX_LIMIT, MAX_TEXT_LENGTH, REQUIRED_FIELDS, SCHEMA, Actor, Draft,
    DraftCalculation, DraftEvent, DraftKind, DraftNotFound, DraftRejected, DraftStatus, DraftWithHistory,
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
        "rule_kind": RULE_KIND_LABEL[alert.kind],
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


def health(store: DraftStore | None = None) -> ModuleHealth:
    name = _store_name()
    try:
        details = {"store": name, **{k: v for k, v in _use(store).ping().items() if k != "store"}}
        return ModuleHealth(module="proc_drafts", status="ok", db_schema=SCHEMA, details=details)
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="proc_drafts", status="down", db_schema=SCHEMA,
                            details={"store": name, "error": type(e).__name__})
