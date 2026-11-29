"""dalila_ontology contract: the Dalila concept graph (nine classes, labels in every variety) for the semantic module.

Facts come from the imported data and the committed vocabulary; no model is called and no query or label text is
ever written to a log or an error message.
"""
import typing
from typing import Literal

from pydantic import BaseModel, ConfigDict

from kernel.health import ModuleHealth
from modules.language.contract import VarietyCode

SCHEMA = None  # owns no tables; the graph lives in Fuseki

NAMESPACE = "https://afi-platform.invalid/dalila/ontology#"
INDIVIDUALS = "https://afi-platform.invalid/dalila/id/"  # zone/<code>, kind/<slug>, service/<code>
GRAPH_IRI = "https://afi-platform.invalid/dalila/graph/ontology"
CLASSES: tuple[str, ...] = tuple(
    NAMESPACE + name for name in (
        "Zone", "Lot", "Governorate", "Infrastructure", "Utility", "Service", "ActivitySector", "Incentive",
        "Procedure",
    )
)
VARIETIES: tuple[str, ...] = typing.get_args(VarietyCode)
MAX_ROWS = 1000


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Label(_Model):
    text: str
    lang: str | None


class Concept(_Model):
    iri: str
    kind: Literal["class", "individual"]
    class_iri: str | None  # class of an individual
    pref_labels: dict[str, str]
    alt_labels: list[Label]
    zone_code: int | None
    tool_kind: str | None
    service_category: str | None
    amenity_ids: list[int]


class ConceptMatch(_Model):
    iri: str
    kind: Literal["class", "individual"]
    class_iri: str | None


class Term(_Model):
    kind: Literal["iri", "literal", "bnode"]
    value: str
    lang: str | None
    datatype: str | None


class SelectResult(_Model):
    variables: list[str]
    rows: list[dict[str, Term]]
    truncated: bool


class AskResult(_Model):
    value: bool


class OntologyVersion(_Model):
    sha256: str
    source_import_run: str | None


class ConsistencyReport(_Model):
    consistent: bool
    reasoner: Literal["hermit"]
    seconds: float


class LoadReport(_Model):
    version: str
    triples: int
    zones: int
    zones_unnamed: int
    labels_generated: int
    labels_skipped: int
    amenity_ids_unmapped: int
    service_categories_unmapped: int
    consistency: ConsistencyReport
    loaded: bool


class OntologyError(Exception):
    """Base error; carries a reason code, never text from data or queries."""

    def __init__(self, reason: str = "ontology_error") -> None:
        super().__init__(reason)
        self.reason = reason


class OntologyInconsistent(OntologyError):
    """HermiT says the graph is inconsistent."""


class ReasonerUnavailable(OntologyError):
    """No java, crash or timeout."""


class StoreUnavailable(OntologyError):
    """Fuseki unreachable, non-2xx, oversized or timed out."""


class QueryRefused(OntologyError):
    """The query guard refused the query."""


class ImportChanged(OntologyError):
    """An import committed while the facts were read, twice in a row."""


class OntologyChanged(OntologyError):
    """The loaded graph changed while the concepts were enumerated, twice in a row."""


def normalize_label(text: str) -> str:
    """The fold the matcher applies to a label: Arabizi, French, English and Arabic spellings compare equal."""
    from modules.dalila_ontology import normalize
    return normalize.normalize_label(text)


def rebuild() -> LoadReport:
    """Build the graph, check it with HermiT, then replace the stored graph with one PUT."""
    from modules.dalila_ontology import service

    return service.rebuild()


def check() -> ConsistencyReport:
    """Build the graph and run HermiT; nothing is written."""
    from modules.dalila_ontology import service

    return service.check()


def version() -> OntologyVersion | None:
    """The loaded graph's version, or None when nothing is loaded."""
    from modules.dalila_ontology import service

    return service.version()


def concepts() -> list[Concept]:
    """The nine classes and every individual with all their labels, complete."""
    from modules.dalila_ontology import service

    return service.concepts()


def match_label(text: str) -> list[ConceptMatch]:
    """Concepts whose normalized hidden label equals the normalized text, sorted by IRI."""
    from modules.dalila_ontology import service

    return service.match_label(text)


def select(query: str, bindings: dict[str, str | int] | None = None) -> SelectResult | AskResult:
    """Run a guarded read-only SPARQL SELECT or ASK; bindings are appended as a VALUES clause."""
    from modules.dalila_ontology import service

    return service.select(query, bindings)


def health() -> ModuleHealth:
    """`ok` when the store answers (loaded or not), `degraded` otherwise."""
    from modules.dalila_ontology import service

    return service.health()
