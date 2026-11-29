"""Concept mapping: an exact pass, a semantic shortlist and a closed decision, all on one ontology version."""
import logging
from dataclasses import dataclass, field

from pydantic import ValidationError

from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE, Concept, OntologyChanged, OntologyError, OntologyVersion
from modules.dalila_semantic import catalogue, decision, textprep
from modules.dalila_semantic.contract import (
    CONCEPT_COLLECTION, MAX_SUGGESTIONS, MAX_TEXT_CHARS, SHORTLIST_HITS, SHORTLIST_SIZE, ConceptMapping,
    InputRefused, MappedConcept, Reason, Suggestion,
)
from modules.dalila_semantic.ports import Ports, StateUnavailable
from modules.inference.contract import InferenceError
from modules.language.contract import VarietyCode
from modules.retrieval.contract import RetrievalError

logger = logging.getLogger(__name__)


class _Stop(Exception):
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class _Query:
    text: str | None  # prepared (redacted, bounded) text, None when redaction failed
    cut: bool


@dataclass
class _Read:
    version: OntologyVersion
    catalogue: dict[str, Concept]
    exact: list[Concept]
    shortlist: list[Concept]
    reasons: list[Reason] = field(default_factory=list)


def _prepare_query(text: str, ports: Ports) -> _Query:
    try:
        prepared, cut = textprep.for_model(text, ports.redact)
    except textprep.PrepFailed as exc:
        if exc.reason == "blank":
            raise InputRefused("blank") from exc
        return _Query(None, False)
    return _Query(prepared, cut)


def _learned(gram: str, staged_run: str | None, ports: Ports) -> list[str]:
    """IRIs of the synonyms learned for this word; a failure of the overlay never breaks the mapping."""
    try:
        return sorted(ports.learning_lookup(gram, staged_run=staged_run))
    except Exception as exc:
        logger.warning("learned synonyms unavailable: %s", type(exc).__name__)
        return []


def _exact(cleaned: str, cat: dict[str, Concept], ports: Ports,
           staged_run: str | None = None) -> tuple[list[Concept], bool]:
    grams, capped = textprep.ngrams(textprep.words(cleaned))
    found: list[Concept] = []
    seen: set[str] = set()
    for gram in grams:
        matches = sorted(ports.match_label(gram), key=lambda item: item.iri)
        for item in matches:
            if item.iri in seen or item.iri not in cat:
                continue
            seen.add(item.iri)
            found.append(cat[item.iri])
        for iri in _learned(gram, staged_run, ports):   # the overlay: synonyms learned from visitors
            if iri in seen or iri not in cat:
                continue
            seen.add(iri)
            found.append(cat[iri])
    return found, capped


def _iri_of(hit, cat: dict[str, Concept]) -> str | None:
    cited = hit.citation.get("iri") if isinstance(hit.citation, dict) else None
    if isinstance(cited, str) and cited in cat:
        return cited
    if hit.document_id in cat:
        return hit.document_id
    base = hit.document_id.rsplit("@", 1)[0]
    candidate = NAMESPACE + base[len("class/"):] if base.startswith("class/") else INDIVIDUALS + base
    return candidate if candidate in cat else None


def _semantic(version: OntologyVersion, cat: dict[str, Concept], exact: list[Concept], query: _Query,
              ports: Ports) -> tuple[list[Reason], list[Concept]]:
    unredacted: list[Reason] = ["redaction_failed"] if query.text is None else []
    try:
        stored = ports.state.read()
    except StateUnavailable:
        return ["index_unavailable", *unredacted], []
    if stored is None or stored.version != version.sha256:
        return ["concept_index_stale", *unredacted], []
    if query.text is None:
        return unredacted, []
    reasons: list[Reason] = ["text_truncated"] if query.cut else []
    try:
        hits = ports.search(query.text, CONCEPT_COLLECTION, k=SHORTLIST_HITS, filters={"version": version.sha256},
                            level="confidential")
    except InferenceError:
        return reasons + ["embedding_unavailable"], []
    except RetrievalError:
        return reasons + ["index_unavailable"], []
    except ValidationError:
        return reasons + ["query_refused"], []
    taken = {concept.iri for concept in exact}
    shortlist: list[Concept] = []
    for item in hits:
        iri = _iri_of(item, cat)
        if iri is None or iri in taken:
            continue
        taken.add(iri)
        shortlist.append(cat[iri])
        if len(shortlist) >= SHORTLIST_SIZE:
            break
    return reasons, shortlist


def _read(cleaned: str, query: _Query, ports: Ports, staged_run: str | None = None) -> _Read | None:
    """One bracketed attempt; None when the ontology changed during it."""
    try:
        start = ports.version()
        if start is None:
            raise _Stop("ontology_not_loaded")
        cat = catalogue.get(start, ports)
        exact, capped = _exact(cleaned, cat, ports, staged_run)
        reasons: list[Reason] = ["lookups_capped"] if capped else []
        semantic_reasons, shortlist = _semantic(start, cat, exact, query, ports)
        end = ports.version()
    except OntologyChanged:
        return None
    except OntologyError as exc:
        raise _Stop("ontology_unavailable") from exc
    if end is None or end.sha256 != start.sha256:
        return None
    return _Read(start, cat, exact, shortlist, reasons + semantic_reasons)


def _mapped(concept: Concept, variety: str | None, how: str, probability: float | None) -> MappedConcept:
    return MappedConcept(
        iri=concept.iri, kind=concept.kind, class_iri=concept.class_iri, class_name=catalogue.class_name(concept),
        label=catalogue.label_for(concept, variety), labels=dict(concept.pref_labels), how=how,
        probability=probability, zone_code=concept.zone_code, tool_kind=concept.tool_kind,
        service_category=concept.service_category, amenity_ids=list(concept.amenity_ids),
    )


def _suggestion(concept: Concept, variety: str | None) -> Suggestion:
    return Suggestion(
        iri=concept.iri, kind=concept.kind, class_iri=concept.class_iri, class_name=catalogue.class_name(concept),
        label=catalogue.label_for(concept, variety), labels=dict(concept.pref_labels),
    )


def _unavailable(reason: Reason) -> ConceptMapping:
    return ConceptMapping(status="unavailable", version=None, matched=[], suggestions=[], reasons=[reason])


def map_concepts(text: str, variety: VarietyCode | None, ports: Ports,
                 staged_run: str | None = None) -> ConceptMapping:
    if len(text) > MAX_TEXT_CHARS:
        raise InputRefused("too_long")
    cleaned = textprep.clean(text)
    if not cleaned.strip():
        raise InputRefused("blank")
    query = _prepare_query(text, ports)
    result: _Read | None = None
    try:
        for _ in range(2):
            result = _read(cleaned, query, ports, staged_run)
            if result is not None:
                break
    except _Stop as stop:
        logger.info("map_concepts unavailable reason=%s", stop.reason)
        return _unavailable(stop.reason)
    if result is None:
        logger.info("map_concepts unavailable reason=ontology_changed")
        return _unavailable("ontology_changed")

    reasons = list(result.reasons)
    matched = [_mapped(concept, variety, "exact", None) for concept in result.exact]
    suggestions: list[Suggestion] = []
    if result.shortlist and query.text is not None:
        accepted, remaining, reason = decision.decide_rounds(query.text, result.shortlist, ports)
        matched += [_mapped(concept, variety, "decided", probability) for concept, probability in accepted]
        if reason is not None:
            reasons.append(reason)
            suggestions = [_suggestion(concept, variety) for concept in remaining[:MAX_SUGGESTIONS]]
    reasons = list(dict.fromkeys(reasons))
    status = "degraded" if reasons else "ok"
    logger.info("map_concepts status=%s matched=%d suggestions=%d reasons=%s", status, len(matched),
                len(suggestions), ",".join(reasons))
    return ConceptMapping(status=status, version=result.version.sha256, matched=matched, suggestions=suggestions,
                          reasons=reasons)
