"""The concept catalogue of one ontology version, cached, plus the label and class-name helpers."""
import threading

from modules.dalila_ontology.contract import Concept, OntologyChanged, OntologyVersion
from modules.dalila_semantic.ports import Ports

_lock = threading.Lock()
_cached: tuple[str, dict[str, Concept]] | None = None


def reset() -> None:
    """Forget the cached catalogue (tests)."""
    global _cached
    with _lock:
        _cached = None


def get(version: OntologyVersion, ports: Ports) -> dict[str, Concept]:
    """Concepts of `version` keyed by IRI. A miss reads the catalogue, then the version again: a change raises."""
    global _cached
    with _lock:
        if _cached is not None and _cached[0] == version.sha256:
            return _cached[1]
    concepts = ports.concepts()
    again = ports.version()
    if again is None or again.sha256 != version.sha256:
        raise OntologyChanged("ontology_changed")
    catalogue = {concept.iri: concept for concept in concepts}
    with _lock:
        _cached = (version.sha256, catalogue)
    return catalogue


def local_name(iri: str) -> str:
    return iri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def class_name(concept: Concept) -> str:
    """Local name of the concept's class, or of the concept itself for a class."""
    return local_name(concept.class_iri if concept.class_iri else concept.iri)


def smallest_label(concept: Concept) -> str | None:
    """The smallest preferred label, else the smallest alternative label, else None."""
    if concept.pref_labels:
        return min(concept.pref_labels.values())
    if concept.alt_labels:
        return min(label.text for label in concept.alt_labels)
    return None


def french_label(concept: Concept) -> str:
    """French preferred label, else the smallest label, else the IRI's local name."""
    return concept.pref_labels.get("fr") or smallest_label(concept) or local_name(concept.iri)


def label_for(concept: Concept, variety: str | None) -> str:
    """Label in the visitor's variety, else French, else the smallest label, else the IRI's local name."""
    if variety and concept.pref_labels.get(variety):
        return concept.pref_labels[variety]
    return french_label(concept)
