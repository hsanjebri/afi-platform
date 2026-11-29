"""dalila_learning public contract: synonyms learned from typed words that a visitor then resolved with a button.

Evidence is collected anonymously, checked in code, published by a nightly run and undoable at once. No model
writes or picks a synonym. Only governorates and zones can gain a synonym. Implementations are imported lazily.
"""
from collections.abc import Callable, Mapping
from datetime import date, datetime
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from kernel.health import ModuleHealth

SCHEMA = "dalila_learning"

ConceptKind = Literal["governorate", "zone"]
SynonymStatus = Literal["staged", "published", "rejected", "withdrawn"]
RunStatus = Literal["completed", "already_ran", "skipped_running", "deferred", "failed"]

MIN_TERM_CHARS = 2
MAX_TERM_CHARS = 40
MAX_TERM_WORDS = 4
MAX_TERM_DIGITS = 3
SCAN_TASK = "dalila_learning.term_scan"    # names the module for the outbound scan (EGRESS_TASK_PATTERN)
SCAN_MODEL = "dalila-learning-local"       # no model is called; the scan only needs a well-formed name
CONVERSATION_REF_CHARS = 32


class ConceptRef(BaseModel):
    """A learnable concept: a governorate or a zone, by code."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ConceptKind
    code: int = Field(ge=1)

    @property
    def key(self) -> str:
        """The choice key of the button: `governorate:10`, `zone:1`."""
        return f"{self.kind}:{self.code}"

    @classmethod
    def from_choice_key(cls, key: str) -> "ConceptRef | None":
        """The concept of a button key; None for `zone:any`, lots, restart and malformed keys."""
        kind, separator, code = key.partition(":")
        if not separator or kind not in ("governorate", "zone"):
            return None
        if not (code.isascii() and code.isdigit()) or int(code) < 1:
            return None
        return cls(kind=kind, code=int(code))


class Synonym(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    term: str
    concept: ConceptRef
    status: SynonymStatus
    reason: str | None = None
    conversations: int
    dates: int
    consistency: str                     # "num/den"
    run_date: date
    published_on: date | None = None
    decided_at: datetime | None = None
    withdrawn_at: datetime | None = None
    withdrawn_by: str | None = None


class NightReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_date: date
    status: RunStatus
    published: int = 0
    rejected: int = 0
    deferred: int = 0
    purged: int = 0
    audited: int = 0
    reasons: dict[str, int] = Field(default_factory=dict)


SynonymView = Mapping[str, ConceptRef]
EvaluationPort = Callable[[SynonymView], Fraction | None]


class LearningError(Exception):
    """Base of the errors of this module."""


class Fenced(LearningError):
    """A run tried to write after another run took over the claim."""


class SynonymNotFound(LearningError):
    """No synonym has this id."""


class NotPublished(LearningError):
    """The synonym is not published, so there is nothing to undo."""


class InvalidActor(LearningError):
    """`by` is blank or not a well-formed actor."""


class AuditPending(LearningError):
    """The decision is stored but its audit event could not be written yet; the next run replays it."""


def normalize_term(text: str) -> str:
    """The normal form of a typed term (accents, case, Arabic letter variants, separators)."""
    from modules.dalila_learning import terms
    return terms.normalize_term(text)


def capture_term(raw: str) -> str | None:
    """The normalized term when the typed text may be kept, else None; never raises, keeps nothing."""
    from modules.dalila_learning import terms
    return terms.capture_term(raw)


def record_evidence(term: str, concept: ConceptRef, conversation_ref: str) -> bool:
    """Keep one (term, concept) pair seen in a conversation; True when it counted (once per term per conversation)."""
    from modules.dalila_learning import service
    return service.record_evidence(term, concept, conversation_ref)


def published_synonyms() -> dict[str, ConceptRef]:
    """Published synonyms by normalized term; staged ones are never included."""
    from modules.dalila_learning import service
    return service.published_synonyms()


def list_synonyms(status: SynonymStatus | None = None, limit: int = 100) -> list[Synonym]:
    from modules.dalila_learning import service
    return service.list_synonyms(status, limit)


def undo(synonym_id: int, *, by: str, now: datetime | None = None) -> Synonym:
    """Withdraw a published synonym at once and block its term for every concept; audited."""
    from modules.dalila_learning import service
    return service.undo(synonym_id, by=by, now=now)


def use_clock(clock: Callable[[], datetime] | None) -> None:
    """Replace (or with None restore) the clock; the clock is Africa/Tunis."""
    from modules.dalila_learning import service
    service.use_clock(clock)


def health() -> ModuleHealth:
    from modules.dalila_learning import service
    return service.health()


def run_night(*, evaluate: EvaluationPort, now: datetime | None = None) -> NightReport:
    """The nightly run: stage, evaluate, promote. `evaluate` is required: no publication without an evaluation."""
    from modules.dalila_learning import night
    return night.run_night(evaluate=evaluate, now=now)


def night_schedule() -> tuple[int, int]:
    """The (hour, minute) of the nightly run on the Africa/Tunis clock."""
    from modules.dalila_learning.settings import get_dalila_learning_settings
    settings = get_dalila_learning_settings()
    return settings.night_hour, settings.night_minute
