"""Confirmation of a legal rule by a named person: checked against the corpus, stored as a row, audited from the row.

The stored row is the committed fact; the audit entry is derived from it and can be re-emitted at any time, so it
can never name another person or time than the row. No model is involved; nothing here runs on its own."""
import logging
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from modules.audit import contract as audit
from modules.proc_rules import citations, confirmations
from modules.proc_rules.adapters.yaml_catalogue import ARTICLE_50_ID, Catalogue, get_catalogue, kind_is_valid
from modules.proc_rules.citations import CitationState, citation_state
from modules.proc_rules.confirmations import RuleConfirmation

log = logging.getLogger(__name__)

MODULE = "proc_rules"
ACTION = "proc_rules.rule_confirmed"
MACHINE_IDENTITIES = frozenset({
    "system", "agent", "model", "llm", "assistant", "claude", "rassed", "bot", "api", "auto", "automatic", "cron",
    "worker", "test", "root", "admin", "administrator", "ci", "cd", "robot", "gpt", "chatgpt", "ai", "ia", "modele",
    "systeme", "service", "script", "automation", "job", "scheduler"})
FUTURE_TOLERANCE = timedelta(minutes=1)
_WORD = re.compile(r"[^\W\d_]+")


def _clean_name(raw: str) -> str:
    """The name with every invisible character (category Cf) removed and every separator or control read as a blank."""
    out = []
    for ch in raw:
        cat = unicodedata.category(ch)
        if cat == "Cf":
            continue
        out.append(" " if cat in ("Zs", "Zl", "Zp", "Cc") else ch)
    return "".join(out)


def _is_person(raw: str) -> bool:
    """At least two letters, one word of two letters or more, and no word that is a machine identity."""
    cleaned = unicodedata.normalize("NFKC", _clean_name(raw))
    letters = [c for c in cleaned if unicodedata.category(c).startswith("L")]
    if len(letters) < 2 or not any(sum(unicodedata.category(c).startswith("L") for c in w) >= 2
                                   for w in cleaned.split()):
        return False
    for word in _WORD.findall(cleaned):
        plain = "".join(c for c in unicodedata.normalize("NFKD", word.casefold()) if unicodedata.category(c) != "Mn")
        if plain in MACHINE_IDENTITIES:
            return False
    return True


def _stored_name(raw: str) -> str:
    """The name as typed, stripped of outer whitespace and invisible characters."""
    chars = list(raw)
    blank = lambda c: c.isspace() or unicodedata.category(c) in ("Cf", "Zs", "Zl", "Zp", "Cc")  # noqa: E731
    while chars and blank(chars[0]):
        chars.pop(0)
    while chars and blank(chars[-1]):
        chars.pop()
    return "".join(chars)


class ConfirmationRefused(ValueError):
    """The confirmation is refused before anything is stored or audited; `reason` is a stable code."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _rule_ids(cat: Catalogue) -> list[str]:
    data = cat.data
    ids = [d["id"] for d in data.get("deadlines") or [] if isinstance(d, dict) and "id" in d]
    thresholds = data.get("simplified_procedure_thresholds")
    if isinstance(thresholds, dict):
        ids.append(thresholds.get("id", ARTICLE_50_ID))
    ids += [r["id"] for r in data.get("committee_routing") or [] if isinstance(r, dict) and "id" in r]
    ids += list(cat.integrity)
    if isinstance(data.get("late_penalty"), dict):
        ids.append("late_penalty")
    return ids


def list_rule_states(cat: Catalogue | None = None) -> list[CitationState]:
    """Every rule's effective state: deadlines in file order, article 50, committee routing, integrity, then late_penalty.

    A rule that cannot be read is left out (the catalogue problems name it); this never raises."""
    states: list[CitationState] = []
    try:
        cat = cat or get_catalogue()
        ids = _rule_ids(cat)
    except Exception as exc:  # noqa: BLE001 - the listing reports, it does not raise
        log.warning("rule listing unavailable: %s", type(exc).__name__)
        return states
    for rule_id in ids:
        try:
            states.append(citation_state(rule_id, cat))
        except Exception as exc:  # noqa: BLE001 - one bad rule must not hide the others
            log.warning("rule %s unreadable: %s", rule_id, type(exc).__name__)
    return states


def confirm_rule(rule_id: str, text_id: str, version: str, confirmed_by: str, *, attested: bool = False,
                 at: datetime | None = None, cat: Catalogue | None = None) -> tuple[RuleConfirmation, CitationState]:
    """Record that a named person read the rule's cited article in this corpus version.

    Raises ConfirmationRefused(reason) with nothing stored and nothing audited. A storage error propagates with
    nothing stored; an audit error propagates with the row kept (repair_confirmation_audit completes it)."""
    cat = cat or get_catalogue()
    try:
        state = citation_state(rule_id, cat)
    except KeyError:
        raise ConfirmationRefused("unknown_rule") from None
    if state.kind != "legal" or rule_id not in cat.legal_rules():
        raise ConfirmationRefused("not_a_legal_rule")
    if state.catalogue_status == "inactive":
        raise ConfirmationRefused("rule_inactive")
    if not kind_is_valid(cat.rule(rule_id)):
        raise ConfirmationRefused("kind_invalid")
    if state.article is None:
        raise ConfirmationRefused("citation_article_missing")
    if state.pending_fields:
        raise ConfirmationRefused("pending_fields:" + ",".join(state.pending_fields))
    bound = cat.corpus_text_id(state.text)
    if bound is None:
        raise ConfirmationRefused("citation_text_unbound")
    if attested is not True:
        raise ConfirmationRefused("attestation_missing")
    if not isinstance(confirmed_by, str) or not _is_person(confirmed_by):
        raise ConfirmationRefused("confirmer_not_a_person")
    person = _stored_name(confirmed_by)
    if text_id != bound:
        raise ConfirmationRefused("wrong_text")
    now = datetime.now(UTC)
    if at is not None and (at.tzinfo is None or at > now + FUTURE_TOLERANCE):
        raise ConfirmationRefused("at_in_future" if at.tzinfo is not None else "at_not_aware")
    outcome, found = citations.resolve(text_id, state.article, version)
    if outcome != "ok":
        raise ConfirmationRefused(outcome)
    when = at or now
    if found is not None and found.effective_date is not None and when.astimezone(UTC).date() < found.effective_date:
        raise ConfirmationRefused("at_before_effective_date")
    row = confirmations.store().add(RuleConfirmation(
        rule_id=rule_id, fingerprint=state.fingerprint, text_id=text_id, article=state.article, version=version,
        confirmed_by=person, confirmed_at=when))
    citations.clear_cache()
    repair_confirmation_audit(fresh_ids=frozenset({row.id}) if row.id is not None else frozenset())
    return row, citation_state(rule_id, cat)


def audit_key(row: RuleConfirmation) -> str:
    return f"{MODULE}:rule_confirmation:{row.id}"


def confirmation_event(row: RuleConfirmation, repaired: bool) -> audit.AuditEvent:
    """The audit entry of a stored confirmation, built from the row alone: its person, time and cited article."""
    details: dict[str, Any] = {"confirmation_id": row.id, "fingerprint": row.fingerprint, "text_id": row.text_id,
                               "article": row.article, "version": row.version, "repaired": repaired}
    return audit.AuditEvent(
        dedupe_key=audit_key(row), at=row.confirmed_at, actor=row.confirmed_by, actor_kind="user", module=MODULE,
        action=ACTION, target=f"rule:{row.rule_id}",
        sources=[audit.SourceRef(kind="article", ref=f"{row.text_id} art. {row.article}", version=row.version),
                 audit.SourceRef(kind="rule", ref=row.rule_id)],
        validation=audit.Validation(by=row.confirmed_by, at=row.confirmed_at, decision="confirmed"),
        details=details)


def repair_confirmation_audit(fresh_ids: frozenset[int] | set[int] = frozenset()) -> int:
    """Write the audit entries missing for stored confirmations, in id order; returns how many were written.

    An entry is `repaired: false` only when its row id is in `fresh_ids` (written by the call that stored it)."""
    rows = sorted((r for r in confirmations.store().list() if r.id is not None), key=lambda r: r.id)
    if not rows:
        return 0
    existing = audit.existing_keys([audit_key(r) for r in rows])
    written = 0
    for row in rows:
        if audit_key(row) in existing:
            continue
        audit.record(confirmation_event(row, repaired=row.id not in fresh_ids))
        written += 1
    return written
