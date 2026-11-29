"""dalila_learning contract: the learning loop that turns what visitors typed and then resolved into synonyms
of existing concepts, behind automatic checks, with an audited undo.

Facts come from code: counts of distinct conversations, thresholds and consistency. No model writes or picks a
synonym; the only guards call is the local outbound scan, nothing leaves AFI. Publishing a synonym is not one of
the decisions reserved to a person (award, approval, signature, notification, payment: BF18); every publication,
rejection and undo is audited with its evidence.
"""
from datetime import date, datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from kernel.health import ModuleHealth
from modules.dalila_ontology.contract import INDIVIDUALS

SCHEMA = "dalila_learning"

MIN_CONVERSATIONS = 5          # internal rule, `recommendation` (anti-poisoning)
MIN_DATES = 2                  # idem: at least 2 distinct Tunis days
MAX_PUBLICATIONS_PER_NIGHT = 10
CONSISTENCY_NUM, CONSISTENCY_DEN = 2, 3   # share of a term's conversations that name the same concept
MAX_TERM_CHARS = 64
MAX_TERM_WORDS = 4
MAX_DIGIT_RUN = 4              # a phone fragment is refused before normalization
EVIDENCE_RETENTION_DAYS = 90
PROBE_MIN_ITEMS = 1
ZONE_IRI_PREFIX = INDIVIDUALS + "zone/"
TUNIS = "Africa/Tunis"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Evidence(_Model):
    term_normalized: str
    concept_iri: str
    conversation_id: str
    typed_date: date
    seen_at: datetime


class TermCounts(_Model):
    conversations: int          # distinct conversations for the term, across all concepts
    dates: int                  # distinct Tunis dates of those conversations
    per_concept: dict[str, int]  # distinct conversations per concept


CaptureReason = Literal["ok", "not_typed", "charset", "guards", "too_long", "concept", "store_unavailable"]


class CaptureResult(_Model):
    stored: bool
    reason: CaptureReason


class MappingScore(_Model):
    """How much of the evaluation probe still maps as before."""
    unchanged: int             # probe items whose mapping does not change
    total: int
    snapshot: tuple[tuple[str, ...], ...] = ()   # IRIs of the reference mapping, baseline only


class MappingProbe(Protocol):
    """The evaluator the night run requires: the Dalila evaluation set (#18) seen through the matcher."""

    def baseline(self) -> MappingScore: ...

    def score(self, snapshot: tuple[tuple[str, ...], ...], *, staged_run: str) -> MappingScore:
        """Score with the staged synonyms of `staged_run` visible to the matcher, and to it alone."""
        ...


class ProbeUnavailable(Exception):
    """The evaluator cannot run: the night defers and publishes nothing."""


class ClaimLost(Exception):
    """The night's claim was taken over by a newer run: nothing more is written."""


class UnknownTerm(Exception):
    """No published (or staged) synonym has this term."""


class Decision(_Model):
    id: int
    kind: Literal["published", "rejected", "withdrawn"]
    term: str
    concept_iri: str
    at: datetime
    by: str
    reason: str
    conversations: int
    dates: int
    audited: bool


class NightReport(_Model):
    date: date
    state: Literal["completed", "already_completed", "deferred"]
    published: int
    rejected: int
    staged: int
    deferred_reason: str | None = None
    token: int | None = None


def concept_for_zone(zone_code: int) -> str:
    """The IRI of the zone individual a `zone:<code>` button designates."""
    return ZONE_IRI_PREFIX + str(zone_code)


def capture(*, term_raw: str, concept_iri: str, conversation_id: str, typed: bool,
            now: datetime | None = None) -> CaptureResult:
    """Keep one piece of evidence: a typed term the visitor then resolved by choosing a button.

    The raw text is checked (character set, full guards scan), normalized, checked again, and only the normalized
    form is stored. Never raises: a refusal or a store failure is a `CaptureResult`.
    """
    from modules.dalila_learning import service
    return service.capture(term_raw=term_raw, concept_iri=concept_iri, conversation_id=conversation_id,
                           typed=typed, now=now)


def lookup(term: str, *, staged_run: str | None = None) -> list[str]:
    """IRIs of the concepts a learned synonym gives this term (sorted); `staged_run` is for the night's probe only.

    Never raises: a store failure gives no synonym.
    """
    from modules.dalila_learning import service
    return service.lookup(term, staged_run=staged_run)


def undo(term: str, *, by: str) -> Decision:
    """Withdraw a learned synonym at once and block the term for every concept, audited with its author.

    Raises `UnknownTerm` when no published (or staged) synonym has this term. Final: lifting the block is out of
    scope (admin console, #39).
    """
    from modules.dalila_learning import service
    return service.undo(term, by=by)


def run_night(*, evaluator: MappingProbe, on_date: date | None = None, now: datetime | None = None) -> NightReport:
    """Propose, check, stage, evaluate and publish the night's synonyms; safe to run twice.

    The evaluator is required: without it nothing is published. Order of every call: flush the audit outbox, purge
    expired evidence, then the date and claim checks.
    """
    from modules.dalila_learning import night
    return night.run_night(evaluator=evaluator, on_date=on_date, now=now)


def is_capturable(term_raw: str) -> bool:
    """True when the raw text would pass the character set and the guards scan: a caller that must hold the text
    for a few minutes (a pending term) keeps nothing else. Never raises."""
    from modules.dalila_learning import service
    return service.is_capturable(term_raw)


def health() -> ModuleHealth:
    from modules.dalila_learning import service
    return service.health()
