"""The redacted, reviewed projection of the dump's knowledge table: pure logic, no database, no model.

A row is read, redacted with guards, hashed, then kept only when a person listed its id and that hash in the committed
review file. Nothing here returns the raw text: the exported entry and the reviewer's listing carry the redacted
fields only. Hashes and counts are computed by code.

The hash covers the redaction scheme, the language and the three redacted fields, so changing the redactor or the known
names changes every hash and each row must be reviewed again.
"""
import hashlib
import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime

from modules.dalila_data.contract import (
    KNOWLEDGE_REDACTION_SCHEME, KnowledgeEntry, KnowledgeExport, KnowledgeHold,
)
from modules.dalila_data.knowledge_review import KnowledgeReview
from modules.guards.contract import PersonalDataKind, RedactionResult, redact_personal_data

log = logging.getLogger("afi.dalila_data")

_PLACEHOLDER = re.compile(r"\[(?:PHONE|CIN|RNE|EMAIL|NAME)\]")  # what guards leaves in place of a removed value

Redactor = Callable[[str, list[str] | None], RedactionResult]


class RowRefused(Exception):
    """The row cannot be redacted safely (guards refused, or nothing usable is left); the row is held, never exported."""


@dataclass(frozen=True)
class KnowledgeRow:
    """One row of `dalila_data.chatbot_knowledge`, limited to the columns this module may read."""

    id: int
    question: str
    answer: str
    keywords: str | None
    lang: str
    active: bool
    updated_at: datetime | None


@dataclass(frozen=True)
class RedactedRow:
    """A row after redaction: the three fields, the per-kind counts and the hash a reviewer signs."""

    id: int
    lang: str
    question: str
    answer: str
    keywords: str | None
    updated_at: datetime | None
    content_sha256: str
    removed: dict[PersonalDataKind, int]


@dataclass(frozen=True)
class PendingRow:
    """An active row still waiting for a person: redacted text, its hash and the reason it is held."""

    id: int
    reason: KnowledgeHold
    content_sha256: str
    removed: dict[PersonalDataKind, int]
    question: str
    answer: str
    keywords: str | None


@dataclass(frozen=True)
class Classification:
    """The three outcomes of one pass: exported entries, rows awaiting a person, and counts by hold reason."""

    entries: list[KnowledgeEntry] = field(default_factory=list)
    pending: list[PendingRow] = field(default_factory=list)
    held: dict[KnowledgeHold, int] = field(default_factory=dict)


def content_sha256(*, scheme: str, lang: str, question: str, answer: str, keywords: str | None) -> str:
    """Deterministic digest of the redaction scheme and the redacted fields a reviewer approves."""
    payload = json.dumps([scheme, lang, question, answer, keywords], separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def _has_content(text: str) -> bool:
    """True when something other than guards' placeholders, spaces and punctuation is left (R4)."""
    return re.search(r"\w", _PLACEHOLDER.sub("", text)) is not None


def _redact_once(text: str, known_names: list[str], redact: Redactor) -> RedactionResult:
    try:
        return redact(text, known_names)
    except Exception:  # noqa: BLE001 - guards refusal or an internal failure: the same hold, fail closed
        raise RowRefused("redaction refused") from None


def _counts(*results: RedactionResult) -> dict[PersonalDataKind, int]:
    total: Counter[PersonalDataKind] = Counter()
    for result in results:
        total.update(result.removed)
    return {kind: count for kind, count in total.items() if count}


def redact_row(row: KnowledgeRow, *, known_names: Iterable[str], redact: Redactor,
               scheme: str = KNOWLEDGE_REDACTION_SCHEME) -> RedactedRow:
    """Redact the three free-text fields with the same known names, hash the result, refuse when nothing usable is left."""
    names = list(known_names)
    question = _redact_once(row.question, names, redact)
    answer = _redact_once(row.answer, names, redact)
    keywords = _redact_once(row.keywords, names, redact) if row.keywords is not None else None
    if not _has_content(question.text) or not _has_content(answer.text):
        raise RowRefused("blank after redaction")
    kept_keywords = keywords.text if keywords is not None and _has_content(keywords.text) else None
    results = [question, answer] + ([keywords] if keywords is not None else [])
    return RedactedRow(
        id=row.id, lang=row.lang, question=question.text, answer=answer.text, keywords=kept_keywords,
        updated_at=row.updated_at,
        content_sha256=content_sha256(scheme=scheme, lang=row.lang, question=question.text, answer=answer.text,
                                     keywords=kept_keywords),
        removed=_counts(*results),
    )


def _hold_reason(row: RedactedRow, review: KnowledgeReview) -> KnowledgeHold | None:
    """None when the row may be exported; otherwise the reason it is held (R5; no ruling holds every row)."""
    if review.ruling is None:
        return "pending_review"
    reviewed = review.hashes().get(row.id)
    if reviewed is None:
        return "pending_review"
    if reviewed != row.content_sha256:
        return "changed_since_review"
    return None


def classify(rows: Iterable[KnowledgeRow], *, known_names: Iterable[str], review: KnowledgeReview,
             redact: Redactor = redact_personal_data,
             scheme: str = KNOWLEDGE_REDACTION_SCHEME) -> Classification:
    """Redact and gate every row once; the export and the reviewer's listing both come from here."""
    names = list(known_names)
    entries: list[KnowledgeEntry] = []
    pending: list[PendingRow] = []
    held: Counter[KnowledgeHold] = Counter()
    for row in rows:
        if not row.active:  # R1: before any redaction
            held["inactive"] += 1
            continue
        try:
            redacted = redact_row(row, known_names=names, redact=redact, scheme=scheme)
        except RowRefused:
            held["refused"] += 1
            continue
        reason = _hold_reason(redacted, review)
        if reason is not None:
            held[reason] += 1
            pending.append(PendingRow(
                id=redacted.id, reason=reason, content_sha256=redacted.content_sha256, removed=redacted.removed,
                question=redacted.question, answer=redacted.answer, keywords=redacted.keywords,
            ))
            continue
        entries.append(KnowledgeEntry(
            id=redacted.id, lang=redacted.lang, question=redacted.question, answer=redacted.answer,
            keywords=redacted.keywords, updated_at=redacted.updated_at, content_sha256=redacted.content_sha256,
            removed=redacted.removed, reviewed_on=review.ruling.decided_on,
        ))
    kept = {reason: count for reason, count in held.items() if count}
    log.info("knowledge rows classified: exported=%d pending=%d held=%s", len(entries), len(pending), kept)
    return Classification(entries=entries, pending=pending, held=kept)


def build_export(rows: Iterable[KnowledgeRow], *, known_names: Iterable[str], review: KnowledgeReview,
                 import_run_id: str | None, redact: Redactor = redact_personal_data,
                 scheme: str = KNOWLEDGE_REDACTION_SCHEME) -> KnowledgeExport:
    """The typed export a consumer may index: reviewed rows only, with the counts of the rows left out."""
    result = classify(rows, known_names=known_names, review=review, redact=redact, scheme=scheme)
    return KnowledgeExport(import_run_id=import_run_id, entries=result.entries, held=result.held)
