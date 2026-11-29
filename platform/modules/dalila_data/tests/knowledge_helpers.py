"""Shared fixtures of the knowledge export tests: invented rows, review files, and redactors (a recording fake, the real one)."""
from datetime import date, datetime, UTC

from modules.dalila_data.contract import KNOWLEDGE_REDACTION_SCHEME
from modules.dalila_data.knowledge import KnowledgeRow, content_sha256
from modules.dalila_data.knowledge_review import KnowledgeReview, ReviewedRow, ReviewRuling
from modules.guards.contract import RedactionResult
from modules.guards.contract import redact_personal_data as guards_redact

FAKE_PHONE = "98 123 456"
FAKE_CIN = "01234567"
FAKE_RNE = "1234567A"
FAKE_EMAIL = "a.b@example.com"
UPDATED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
RULING = ReviewRuling(decided_on=date(2026, 12, 1), decided_by_role="test reviewer", reference="test ruling")


def row(**overrides) -> KnowledgeRow:
    values = dict(id=1, question="Quelle est la surface minimale ?", answer="Elle est de 500 m2.",
                  keywords="surface, minimum", lang="fr", active=True, updated_at=UPDATED)
    values.update(overrides)
    return KnowledgeRow(**values)


def digest(r: KnowledgeRow, scheme: str = KNOWLEDGE_REDACTION_SCHEME) -> str:
    """The hash of a row the fake redactor leaves unchanged."""
    return content_sha256(scheme=scheme, lang=r.lang, question=r.question, answer=r.answer, keywords=r.keywords)


def review(*pairs: tuple[int, str], ruling: bool = True) -> KnowledgeReview:
    return KnowledgeReview(ruling=RULING if ruling else None,
                           rows=[ReviewedRow(id=i, content_sha256=sha) for i, sha in pairs])


class FakeRedactor:
    """Leaves text unchanged, records every call, and fails on a marker or on a text longer than `limit`."""

    def __init__(self, *, fail_on: str | None = None, limit: int | None = None, removed: dict | None = None):
        self.calls: list[tuple[str, list[str] | None]] = []
        self._fail_on, self._limit, self._removed = fail_on, limit, removed or {}

    def __call__(self, text: str, known_names: list[str] | None = None) -> RedactionResult:
        self.calls.append((text, known_names))
        if self._fail_on is not None and self._fail_on in text:
            raise RuntimeError("redactor failed")
        if self._limit is not None and len(text) > self._limit:
            raise RuntimeError("too long")
        return RedactionResult(text=text, removed=dict(self._removed))


def real_redactor(known: list[str] | None = None):
    """The guards redactor with fixed known names, so tests do not depend on a database."""
    def redact(text: str, known_names: list[str] | None = None) -> RedactionResult:
        return guards_redact(text, known_names if known_names is not None else known)
    return redact
