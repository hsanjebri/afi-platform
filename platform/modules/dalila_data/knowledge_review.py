"""The committed review of the dump's knowledge rows: a person's ruling plus reviewed ids and content hashes.

The file holds no text, raw or redacted: an id and a sha256 per reviewed row, and the ruling that admits them. A row
whose text changed after review has another hash, so it is held again (`changed_since_review`). Without a ruling every
active row stays `pending_review`.
"""
import json
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

REVIEW_FILE = Path(__file__).with_name("knowledge_review.json")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ReviewRuling(_Model):
    """Who admitted the reviewed rows, when, and on what reference; the reference is AFI's, not ours."""

    decided_on: date
    decided_by_role: str
    reference: str


class ReviewedRow(_Model):
    id: int
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class KnowledgeReview(_Model):
    ruling: ReviewRuling | None
    rows: list[ReviewedRow]

    @model_validator(mode="after")
    def _ids_are_unique(self) -> "KnowledgeReview":
        ids = [row.id for row in self.rows]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate id in the knowledge review file")
        return self

    def hashes(self) -> dict[int, str]:
        return {row.id: row.content_sha256 for row in self.rows}


def load_review(path: Path | None = None) -> KnowledgeReview:
    """Load and validate the review file; a missing or invalid file raises ValueError, never returns an open gate."""
    target = path or REVIEW_FILE
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"knowledge review file unreadable: {type(exc).__name__}") from None
    try:
        return KnowledgeReview.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(f"knowledge review file invalid: {exc.error_count()} error(s)") from None
