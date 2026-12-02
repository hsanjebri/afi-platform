"""Validation of internal rules by a named, authorised person: validate, deactivate, undo, and the audit trail.

An internal rule (AFI's own, such as the 15-day evaluation target) is inactive until a person in an allowed role
validates the exact snapshot they reviewed. Nothing else switches it on: not the catalogue's status, not a relabel,
not a newer note, not an amendment, not a model, not the importer. Every decision is a row of the append-only log,
is audited from the row, and can be undone. No notification or award follows an activation (BF18)."""
import logging
from datetime import datetime
from typing import Any

from modules.audit import contract as audit
from modules.proc_rules import decisions
from modules.proc_rules.adapters.yaml_catalogue import Catalogue, get_catalogue
from modules.proc_rules.confirm import MACHINE_IDENTITIES, _is_person, _stored_name  # noqa: F401 - one rule for "a person"
from modules.proc_rules.decisions import INTERNAL_RULE_IDS, RuleDecision, is_gated  # noqa: F401
from modules.proc_rules.fingerprint_internal import read_snapshot

log = logging.getLogger(__name__)

MODULE = "proc_rules"
ACTIONS = {"validate": "proc_rules.internal_rule_validated", "deactivate": "proc_rules.internal_rule_deactivated",
           "undo": "proc_rules.internal_decision_undone"}
INTERNAL_ROLES = frozenset({"legal_admin", "director_general"})
NO_SNAPSHOT = "0" * 64


class InternalDecisionRefused(ValueError):
    """Refused before anything is stored or audited; `reason` is a stable code."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class InternalDecisionNotAudited(RuntimeError):
    """The audit entry could not be written. The decision was rolled back: a compensating `deactivate` row was
    appended (the log is append-only), so the rule is inactive; repair_decision_audit completes the trail."""

    def __init__(self, decision: RuleDecision):
        self.decision = decision
        super().__init__(f"Décision {decision.decision_id} non auditée : la règle est désactivée")


def _check_actor(role: str, decided_by: str, allowed_roles: frozenset[str] | None, reason: str) -> str:
    allowed = INTERNAL_ROLES if allowed_roles is None else INTERNAL_ROLES & frozenset(allowed_roles)
    if not isinstance(role, str) or role not in allowed:
        raise InternalDecisionRefused("role_not_allowed")
    if not isinstance(decided_by, str) or not _is_person(decided_by):
        raise InternalDecisionRefused("machine_identity")
    if not isinstance(reason, str) or not reason.strip():
        raise InternalDecisionRefused("reason_required")
    return _stored_name(decided_by)


def _entry(rule_id: str, cat: Catalogue) -> dict[str, Any]:
    try:
        return cat.rule(rule_id)
    except KeyError:
        raise InternalDecisionRefused("unknown_rule") from None


def _commit(row: RuleDecision) -> RuleDecision:
    stored = decisions.store().append(row)
    try:
        repair_decision_audit(fresh_ids=frozenset({stored.decision_id}))
    except Exception as exc:  # noqa: BLE001 - whatever the audit failure, the rule must not stay changed
        log.error("audit of decision %s failed: %s", stored.decision_id, type(exc).__name__)
        try:
            decisions.store().append(row.model_copy(update={
                "action": "deactivate", "undoes": None, "note_ref": stored.note_ref,
                "reason": f"audit_write_failed: decision {stored.decision_id} rolled back"}))
        except Exception as inner:  # noqa: BLE001
            log.error("rollback of decision %s failed: %s", stored.decision_id, type(inner).__name__)
        raise InternalDecisionNotAudited(stored) from None
    return stored


def validate_internal_rule(rule_id: str, decided_by: str, role: str, fingerprint: str, note_ref: str | None,
                           reason: str, *, allowed_roles: frozenset[str] | None = None,
                           cat: Catalogue | None = None) -> RuleDecision:
    """Activate an internal rule: the person names the fingerprint of the snapshot they reviewed.

    Raises InternalDecisionRefused(reason): unknown_rule, role_not_allowed, machine_identity, reason_required,
    not_an_internal_rule, note_not_received, fingerprint_mismatch. Raises InternalDecisionNotAudited (rolled back)."""
    cat = cat or get_catalogue()
    entry = _entry(rule_id, cat)
    person = _check_actor(role, decided_by, allowed_roles, reason)
    if not is_gated(rule_id, entry):
        raise InternalDecisionRefused("not_an_internal_rule")
    if entry.get("kind") != "internal":
        raise InternalDecisionRefused("not_an_internal_rule")  # relabelled: an authorised person fixes the catalogue first
    snap = read_snapshot(rule_id, entry)
    if snap.note_status != "received":
        raise InternalDecisionRefused("note_not_received")
    if note_ref is not None and note_ref != snap.note_id:
        raise InternalDecisionRefused("fingerprint_mismatch")
    if fingerprint != snap.fingerprint:
        raise InternalDecisionRefused("fingerprint_mismatch")
    return _commit(RuleDecision(rule_id=rule_id, action="validate", kind_pinned=snap.kind,
                                fingerprint=snap.fingerprint, decided_by=person, role=role, note_ref=snap.note_id,
                                reason=reason.strip()))


def _current_fingerprint(rule_id: str, entry: dict[str, Any]) -> tuple[str, str | None]:
    try:
        snap = read_snapshot(rule_id, entry)
        return snap.fingerprint, snap.note_id
    except Exception:  # noqa: BLE001 - turning a rule off must work even when the note cannot be read
        return NO_SNAPSHOT, entry.get("internal_note") if isinstance(entry.get("internal_note"), str) else None


def deactivate_internal_rule(rule_id: str, decided_by: str, role: str, reason: str, *,
                             allowed_roles: frozenset[str] | None = None, cat: Catalogue | None = None
                             ) -> RuleDecision:
    cat = cat or get_catalogue()
    entry = _entry(rule_id, cat)
    person = _check_actor(role, decided_by, allowed_roles, reason)
    if not is_gated(rule_id, entry):
        raise InternalDecisionRefused("not_an_internal_rule")
    fp, note_id = _current_fingerprint(rule_id, entry)
    kind = entry.get("kind") if isinstance(entry.get("kind"), str) and entry.get("kind") in (
        "legal", "contractual", "internal", "recommendation") else "internal"
    return _commit(RuleDecision(rule_id=rule_id, action="deactivate", kind_pinned=kind, fingerprint=fp,
                                decided_by=person, role=role, note_ref=note_id, reason=reason.strip()))


def undo_internal_decision(rule_id: str, decided_by: str, role: str, reason: str, *,
                           allowed_roles: frozenset[str] | None = None, cat: Catalogue | None = None
                           ) -> RuleDecision:
    """Undo the last decision that took effect (never an undo, never a neighbouring row): the one before returns."""
    cat = cat or get_catalogue()
    entry = _entry(rule_id, cat)
    person = _check_actor(role, decided_by, allowed_roles, reason)
    rows = decisions.store().list(rule_id)
    target = decisions.last_effective(rows)
    if target is None:
        if not is_gated(rule_id, entry):
            raise InternalDecisionRefused("not_an_internal_rule")
        raise InternalDecisionRefused("nothing_to_undo")
    fp, note_id = _current_fingerprint(rule_id, entry)
    return _commit(RuleDecision(rule_id=rule_id, action="undo", kind_pinned=target.kind_pinned, fingerprint=fp,
                                decided_by=person, role=role, note_ref=note_id, reason=reason.strip(),
                                undoes=target.decision_id))


# ---- audit, derived from the stored row ---------------------------------------------
def audit_key(row: RuleDecision) -> str:
    return f"{MODULE}:rule_decision:{row.decision_id}"


def decision_event(row: RuleDecision, repaired: bool) -> audit.AuditEvent:
    """The audit entry of a stored decision, built from the row alone: its person, role and time."""
    details: dict[str, Any] = {"decision_id": row.decision_id, "action": row.action, "role": row.role,
                               "kind_pinned": row.kind_pinned, "fingerprint": row.fingerprint,
                               "note_id": row.note_ref, "undoes": row.undoes, "reason": row.reason,
                               "repaired": repaired}
    sources = [audit.SourceRef(kind="rule", ref=row.rule_id)]
    if row.note_ref:
        sources.append(audit.SourceRef(kind="document", ref=row.note_ref))
    return audit.AuditEvent(
        dedupe_key=audit_key(row), at=row.effective_at, actor=row.decided_by, actor_kind="user", module=MODULE,
        action=ACTIONS[row.action], target=f"rule:{row.rule_id}", sources=sources,
        validation=audit.Validation(by=row.decided_by, at=row.effective_at, decision="confirmed"), details=details)


def repair_decision_audit(fresh_ids: frozenset[int] | set[int] = frozenset()) -> int:
    """Write the audit entries missing for stored decisions, in id order; returns how many were written."""
    rows = [r for r in decisions.store().list() if r.decision_id is not None]
    if not rows:
        return 0
    existing = audit.existing_keys([audit_key(r) for r in rows])
    written = 0
    for row in rows:
        if audit_key(row) in existing:
            continue
        audit.record(decision_event(row, repaired=row.decision_id not in fresh_ids))
        written += 1
    return written


# ---- reads used by the computations -------------------------------------------------
def internal_rule_active(rule_id: str, at: datetime | None = None, cat: Catalogue | None = None) -> bool:
    from modules.proc_rules.citations import citation_state
    try:
        return citation_state(rule_id, cat, at).status == "active"
    except Exception as exc:  # noqa: BLE001 - fail closed
        log.warning("internal rule %s unreadable: %s", rule_id, type(exc).__name__)
        return False


def internal_rule_days(rule_id: str, at: datetime | None = None, cat: Catalogue | None = None) -> int | None:
    """The number of days of an internal rule, or None while it is inactive (never a default value)."""
    cat = cat or get_catalogue()
    if not internal_rule_active(rule_id, at, cat):
        return None
    days = cat.rule(rule_id).get("days")
    return days if isinstance(days, int) and not isinstance(days, bool) else None
