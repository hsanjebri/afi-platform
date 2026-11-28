"""Committed SPARQL templates and the zones_for step. No model writes or edits SPARQL; only these files run."""
from collections.abc import Mapping
from importlib import resources

from modules.dalila_ontology.contract import INDIVIDUALS, OntologyError
from modules.dalila_semantic.contract import MAX_FEATURES, InputRefused, SemanticUnavailable, ZoneSelection
from modules.dalila_semantic.ports import Ports

_FEATURE_PREFIXES = (INDIVIDUALS + "kind/", INDIVIDUALS + "service/")


def _load(name: str) -> str:
    return resources.files("modules.dalila_semantic").joinpath("queries", name).read_text(encoding="utf-8")


TEMPLATES: Mapping[str, str] = {"zones_with_concept": _load("zones_with_concept.rq")}


def _code(row: dict) -> int:
    term = row.get("code")
    if term is None or term.kind != "literal":
        raise SemanticUnavailable("bad_row")
    try:
        return int(term.value)
    except ValueError:
        raise SemanticUnavailable("bad_row") from None


def zones_for(features: list[str], ports: Ports) -> ZoneSelection:
    if not features:
        raise InputRefused("empty")
    for feature in features:
        if not isinstance(feature, str) or not feature.startswith(_FEATURE_PREFIXES):
            raise InputRefused("feature")
    unique = list(dict.fromkeys(features))
    if len(unique) > MAX_FEATURES:
        raise InputRefused("too_many")
    try:
        first = ports.version()
        if first is None:
            raise SemanticUnavailable("ontology_not_loaded")
        codes: set[int] | None = None
        truncated = False
        for feature in unique:
            result = ports.select(TEMPLATES["zones_with_concept"], bindings={"concept": feature})
            found = {_code(row) for row in result.rows}
            codes = found if codes is None else codes & found
            truncated = truncated or result.truncated
        second = ports.version()
    except OntologyError as error:
        raise SemanticUnavailable(error.reason) from None
    if second is None or second.sha256 != first.sha256:
        raise SemanticUnavailable("ontology_changed")
    return ZoneSelection(version=first.sha256, features=unique, zone_codes=sorted(codes or set()),
                         truncated=truncated)
