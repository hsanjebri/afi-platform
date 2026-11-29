"""dalila_learning implementation: capture, lookup, health; the night run lives in `night.py`."""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from kernel.health import ModuleHealth
from modules.dalila_learning import checks, store
from modules.dalila_learning.contract import (
    SCHEMA,
    TUNIS,
    ZONE_IRI_PREFIX,
    CaptureResult,
    Decision,
    UnknownTerm,
    Evidence,
)

log = logging.getLogger("dalila_learning")


def _tunis(moment: datetime | None) -> datetime:
    moment = moment or datetime.now(ZoneInfo(TUNIS))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo(TUNIS))
    return moment.astimezone(ZoneInfo(TUNIS))


def capture(*, term_raw: str, concept_iri: str, conversation_id: str, typed: bool,
            now: datetime | None = None) -> CaptureResult:
    from modules.dalila_ontology.contract import normalize_label
    if not typed:
        return CaptureResult(stored=False, reason="not_typed")
    refused = checks.reject_term(term_raw)
    if refused is not None:
        return CaptureResult(stored=False, reason=refused)
    try:
        if not checks.scan_clean(term_raw):
            return CaptureResult(stored=False, reason="guards")
        term = normalize_label(term_raw)
        if not term or not checks.scan_clean(term):
            return CaptureResult(stored=False, reason="guards")
    except Exception as exc:  # a scanner or normalizer failure stores nothing
        log.warning("capture scan failed: %s", type(exc).__name__)
        return CaptureResult(stored=False, reason="guards")
    if not concept_iri.startswith(ZONE_IRI_PREFIX):
        return CaptureResult(stored=False, reason="concept")
    seen = _tunis(now)
    try:
        added = store.store().add_evidence(Evidence(term_normalized=term, concept_iri=concept_iri,
                                            conversation_id=conversation_id, typed_date=seen.date(), seen_at=seen))
    except Exception as exc:  # class name only: a store message can carry connection details
        log.warning("capture store failed: %s", type(exc).__name__)
        return CaptureResult(stored=False, reason="store_unavailable")
    return CaptureResult(stored=added, reason="ok")


def is_capturable(term_raw: str) -> bool:
    try:
        return checks.reject_term(term_raw) is None and checks.scan_clean(term_raw)
    except Exception as exc:
        log.warning("capturable check failed: %s", type(exc).__name__)
        return False


def lookup(term: str, *, staged_run: str | None = None) -> list[str]:
    from modules.dalila_ontology.contract import normalize_label
    try:
        return sorted(store.store().lookup(normalize_label(term), staged_run))
    except Exception as exc:  # the overlay falls back to no synonym; the class name is the only trace
        log.warning("lookup store failed: %s", type(exc).__name__)
        return []


def undo(term: str, *, by: str) -> Decision:
    from modules.dalila_learning import night
    from modules.dalila_ontology.contract import normalize_label
    if not by.strip():
        raise ValueError("undo needs the identifier of its author")
    decision = store.store().withdraw(normalize_label(term), by.strip(), _tunis(None))
    if decision is None:
        raise UnknownTerm()
    night.flush_outbox()      # the decision is already stored; a failed audit stays in the outbox
    return decision


def health() -> ModuleHealth:
    try:
        store.store().ping()
    except Exception as exc:
        log.warning("health store failed: %s", type(exc).__name__)
        return ModuleHealth(module=SCHEMA, status="degraded", db_schema=SCHEMA, details={"error": "store_unavailable"})
    return ModuleHealth(module=SCHEMA, status="ok", db_schema=SCHEMA, details={"store": "ready"})
