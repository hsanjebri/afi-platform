"""dalila_learning contract: the learning loop that turns what visitors typed and then resolved into synonyms
of existing concepts, behind automatic checks, with an audited undo.

Facts come from code: counts of distinct conversations, thresholds and consistency. No model writes or picks a
synonym; the only guards call is the local outbound scan, nothing leaves AFI. Publishing a synonym is not one of
the decisions reserved to a person (award, approval, signature, notification, payment: BF18); every publication,
rejection and undo is audited with its evidence.
"""
from datetime import date, datetime
from typing import Literal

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


def health() -> ModuleHealth:
    from modules.dalila_learning import service
    return service.health()
