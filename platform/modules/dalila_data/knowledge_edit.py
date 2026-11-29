"""Corrections of knowledge entries by a person: pure rules plus the store and the audit outbox. No model is called.

An edit is refused, never silently cleaned, when the guards redactor would change its text (personal data). Audit
details carry ids and lengths only. An edit by an authenticated human is the review of the overlay (see the plan of
issue 39): `service.list_knowledge_redacted` exports the latest edit not undone in place of the original text.
"""
import logging
import unicodedata
import uuid
from collections import Counter
from datetime import datetime

from modules.audit import contract as audit
from modules.dalila_data.contract import (
    MAX_ACTOR_CHARS, MAX_ANSWER_CHARS, MAX_KEYWORD_CHARS, MAX_KEYWORDS, MAX_QUESTION_CHARS, KnowledgeEdit,
    KnowledgeEditAuditPending, KnowledgeEditRefused, KnowledgeEntry, KnowledgeHold,
)
from modules.dalila_data.knowledge import Classification, KnowledgeRow, content_sha256
from modules.dalila_data.knowledge_edit_store import AuditItem, store
from modules.guards import contract as guards

MODULE = "dalila_data"
ACTION_PROPOSED = "dalila_data.knowledge_edit.proposed"
ACTION_UNDONE = "dalila_data.knowledge_edit.undone"
MAX_LIST = 200

log = logging.getLogger("afi.dalila_data")


def _actor(by: object) -> str:
    if not isinstance(by, str):
        raise KnowledgeEditRefused("invalid_actor")
    actor = by.strip()
    if not 1 <= len(actor) <= MAX_ACTOR_CHARS or any(unicodedata.category(c).startswith("C") for c in actor):
        raise KnowledgeEditRefused("invalid_actor")
    return actor


def _text(value: object, maximum: int) -> str:
    if not isinstance(value, str):
        raise KnowledgeEditRefused("empty")
    text = value.strip()
    if not text:
        raise KnowledgeEditRefused("empty")
    if len(text) > maximum:
        raise KnowledgeEditRefused("too_long")
    return text


def _keywords(values: object) -> list[str]:
    if not isinstance(values, list):
        raise KnowledgeEditRefused("empty")
    if len(values) > MAX_KEYWORDS:
        raise KnowledgeEditRefused("too_long")
    return [_text(v, MAX_KEYWORD_CHARS) for v in values]


def _entry_ids() -> set[str]:
    from modules.dalila_data.adapters.knowledge import KnowledgeSchemaSource
    return {str(row.id) for row in KnowledgeSchemaSource().rows()}


def _clean(text: str) -> bool:
    """True when guards would leave the text unchanged. A redaction failure counts as unclean (fail closed)."""
    try:
        return guards.redact_personal_data(text, None).text == text
    except Exception:  # noqa: BLE001 - refusal or internal failure: refuse the edit
        return False


def _flush(edit_store) -> bool:
    """Replay every unaudited event, oldest first. Returns True when none is left; never raises."""
    ok = True
    for item in edit_store.unaudited():
        try:
            audit.record(audit.AuditEvent(dedupe_key=item.dedupe_key, at=item.at, actor=item.actor, actor_kind="user",
                                          module=MODULE, action=item.action, target=item.target,
                                          details=dict(item.details)))
            edit_store.mark_audited(item.dedupe_key)
        except Exception as e:  # noqa: BLE001 - the type only; the event stays in the outbox
            log.warning("knowledge edit audit pending: error=%s", type(e).__name__)
            ok = False
    return ok


def propose(entry_id: str, question: str, answer: str, keywords: list[str], *, by: str,
            now: datetime) -> KnowledgeEdit:
    actor = _actor(by)
    entry = entry_id.strip() if isinstance(entry_id, str) else ""
    q, a, kws = _text(question, MAX_QUESTION_CHARS), _text(answer, MAX_ANSWER_CHARS), _keywords(keywords)
    if not (entry.isascii() and entry.isdigit()) or entry not in _entry_ids():
        raise KnowledgeEditRefused("unknown_entry")
    if not all(_clean(t) for t in (q, a, *kws)):
        raise KnowledgeEditRefused("personal_data")
    edit_id = uuid.uuid4().hex
    edit = KnowledgeEdit(edit_id=edit_id, entry_id=entry, question=q, answer=a, keywords=kws, by=actor, at=now)
    item = AuditItem(dedupe_key=f"{MODULE}:knowledge_edit:proposed:{edit_id}", action=ACTION_PROPOSED, at=now,
                     actor=actor, target=f"knowledge:{entry}",
                     details={"edit_id": edit_id, "question_chars": len(q), "answer_chars": len(a),
                              "keywords": len(kws)})
    edit_store = store()
    edit_store.add(edit, item)
    if not _flush(edit_store):
        raise KnowledgeEditAuditPending(edit_id)
    return edit


def list_edits(entry_id: str | None = None, limit: int = 50) -> list[KnowledgeEdit]:
    return store().list_edits(entry_id, min(max(1, limit), MAX_LIST))


def undo(edit_id: str, *, by: str, now: datetime) -> KnowledgeEdit:
    actor = _actor(by)
    edit_store = store()
    current = edit_store.get(edit_id) if isinstance(edit_id, str) else None
    if current is None:
        raise KnowledgeEditRefused("unknown_edit")
    item = AuditItem(dedupe_key=f"{MODULE}:knowledge_edit:undone:{edit_id}", action=ACTION_UNDONE, at=now,
                     actor=actor, target=f"knowledge:{current.entry_id}", details={"edit_id": edit_id})
    done = edit_store.undo(edit_id, actor, now, item)
    if not _flush(edit_store):
        raise KnowledgeEditAuditPending(edit_id)
    return done


def apply_overlay(result: Classification, rows: list[KnowledgeRow], active: dict[str, KnowledgeEdit], *,
                  scheme: str) -> tuple[list[KnowledgeEntry], dict[KnowledgeHold, int]]:
    """Entries with each active edit in place of the original text, and the hold counts without the rescued rows.

    The language comes from the original row. An inactive row is never exported by an edit; an edit for an id that is
    no longer in the table is ignored.
    """
    by_id = {entry.id: entry for entry in result.entries}
    pending = {row.id: row.reason for row in result.pending}
    held: Counter[KnowledgeHold] = Counter(result.held)
    for row in rows:
        edit = active.get(str(row.id))
        if edit is None or not row.active:
            continue
        previous = by_id.get(row.id)
        if previous is None:
            reason = pending.get(row.id, "refused")  # a row neither exported nor pending was refused by redaction
            held[reason] -= 1
        keywords = ", ".join(edit.keywords) if edit.keywords else None
        by_id[row.id] = KnowledgeEntry(
            id=row.id, lang=row.lang, question=edit.question, answer=edit.answer, keywords=keywords,
            updated_at=edit.at,
            content_sha256=content_sha256(scheme=scheme, lang=row.lang, question=edit.question, answer=edit.answer,
                                          keywords=keywords),
            removed={}, reviewed_on=edit.at.date())
    return ([by_id[i] for i in sorted(by_id)], {reason: n for reason, n in held.items() if n > 0})
