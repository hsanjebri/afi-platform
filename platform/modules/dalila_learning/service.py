"""dalila_learning service: evidence capture, the published lookup, listing and undo.

No model is called. Evidence is refused unless the term is already in its normal form and passes the bounds and the
full outbound scan; the conversation is referenced by a 32-hex digest only. Lookup reads the store on every call (no
cache), so an undo takes effect on the next turn.
"""
import re
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date, datetime
from zoneinfo import ZoneInfo

from kernel.health import ModuleHealth
from modules.dalila_learning import outbox, terms
from modules.dalila_learning.contract import (
    SCHEMA, AuditPending, ConceptRef, InvalidActor, NotPublished, Synonym, SynonymNotFound, SynonymStatus,
)
from modules.dalila_learning.store import store

TUNIS = ZoneInfo("Africa/Tunis")
MAX_ACTOR_CHARS = 100
_CONVERSATION_REF = re.compile(r"[0-9a-f]{32}")

_clock: Callable[[], datetime] | None = None


def _now() -> datetime:
    return _clock() if _clock is not None else datetime.now(TUNIS)


def _tunis_date(moment: datetime) -> date:
    return moment.astimezone(TUNIS).date()


def use_clock(clock: Callable[[], datetime] | None):
    """Swaps the clock at once; the returned context manager restores the previous one on exit."""
    global _clock
    previous = _clock
    _clock = clock

    @contextmanager
    def restore():
        try:
            yield
        finally:
            globals()["_clock"] = previous

    return restore()


def record_evidence(term: str, concept: ConceptRef, conversation_ref: str) -> bool:
    if not isinstance(term, str) or not isinstance(conversation_ref, str):
        return False
    if not _CONVERSATION_REF.fullmatch(conversation_ref):
        return False
    if terms.capture_term(term) != term:                  # charset, raw scan, normal form, bounds, normalized scan
        return False
    learning = store()
    if term in learning.blocked_terms():
        return False
    moment = _now()
    counted = learning.add_evidence(term, concept, conversation_ref, observed_at=moment,
                                    observed_on=_tunis_date(moment))
    if counted:
        outbox.flush(learning)
    return counted


def published_synonyms() -> dict[str, ConceptRef]:
    return {term: record.concept for term, record in store().published().items()}


def list_synonyms(status: SynonymStatus | None = None, limit: int = 100) -> list[Synonym]:
    return store().list_records(status, max(1, limit))


def _clean_actor(by: object) -> str:
    if not isinstance(by, str):
        raise InvalidActor("by must be text")
    actor = by.strip()
    if not 1 <= len(actor) <= MAX_ACTOR_CHARS:
        raise InvalidActor(f"by must hold 1 to {MAX_ACTOR_CHARS} characters")
    if any(unicodedata.category(ch).startswith("C") for ch in actor):
        raise InvalidActor("by must not hold control characters")
    return actor


def undo(synonym_id: int, *, by: str, now: datetime | None = None) -> Synonym:
    actor = _clean_actor(by)
    learning = store()
    record = learning.get(synonym_id)
    if record is None:
        raise SynonymNotFound(str(synonym_id))
    if record.status in ("staged", "rejected"):
        raise NotPublished(str(synonym_id))
    moment = now if now is not None else _now()
    if record.status == "published":
        record = learning.withdraw(synonym_id, actor, moment, outbox.withdrawn(record, actor, moment))
    outbox.flush(learning)
    key = f"dalila_learning:withdrawn:{synonym_id}"
    if any(d.dedupe_key == key for d in learning.unaudited_decisions()):
        raise AuditPending(str(synonym_id))
    return record


def health() -> ModuleHealth:
    try:
        store().blocked_terms()
    except Exception as e:
        return ModuleHealth(module="dalila_learning", status="degraded", db_schema=SCHEMA,
                            details={"error": type(e).__name__})
    return ModuleHealth(module="dalila_learning", status="ok", db_schema=SCHEMA, details={})
