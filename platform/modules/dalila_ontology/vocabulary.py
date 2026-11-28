"""The curated vocabulary: the committed T-box and the generic labels, validated on load."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import rdflib
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from modules.dalila_ontology.contract import CLASSES, NAMESPACE, VARIETIES, OntologyError
from modules.dalila_ontology.normalize import normalize_label

_ALT_REQUIRED_FOR_INDIVIDUALS = ("fr", "ar", "en", "aeb-Latn")
_SECTIONS = ("classes", "properties", "individuals")
_CLASS_NAMES = tuple(iri.removeprefix(NAMESPACE) for iri in CLASSES)


class VocabularyError(OntologyError):
    """A curated entry breaks a rule; names the entry key and the rule, never the label text."""

    def __init__(self, key: str, rule: str) -> None:
        super().__init__(f"{key}: {rule}")
        self.key = key
        self.rule = rule
        self.reason = rule


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class Entry(_Model):
    """A curated resource: one preferred label per variety, any number of alternative labels."""

    pref: dict[str, str]
    alt: dict[str, list[str]]


class IndividualEntry(Entry):
    class_name: str = Field(alias="class")
    tool_kind: str | None
    service_category: str | None


class Vocabulary(_Model):
    classes: dict[str, Entry]
    properties: dict[str, Entry]
    individuals: dict[str, IndividualEntry]


def _fail(key: str, rule: str) -> VocabularyError:
    return VocabularyError(key, rule)


def _labels(raw: Any, key: str, field: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise _fail(key, f"{field}_not_a_mapping")
    return raw


def _parse_entry(key: str, raw: Any, *, individual: bool) -> Entry | IndividualEntry:
    if not isinstance(raw, dict):
        raise _fail(key, "entry_not_a_mapping")
    extra = {"class", "tool_kind", "service_category"} if individual else set()
    if set(raw) - {"pref", "alt"} - extra:
        raise _fail(key, "unknown_field")
    raw_pref = _labels(raw.get("pref"), key, "pref")
    raw_alt = _labels(raw.get("alt"), key, "alt")
    for variety in (*raw_pref, *raw_alt):
        if variety not in VARIETIES:
            raise _fail(key, "unknown_variety")
    pref: dict[str, str] = {}
    for variety, value in raw_pref.items():
        if isinstance(value, list):
            if len(value) > 1:
                raise _fail(key, "two_pref_same_language")
            value = value[0] if value else None
        if not isinstance(value, str):
            raise _fail(key, "label_not_a_string")
        pref[variety] = value
    alt: dict[str, list[str]] = {}
    for variety, values in raw_alt.items():
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise _fail(key, "label_not_a_string")
        alt[variety] = list(values)
    try:
        if individual:
            return IndividualEntry(
                pref=pref, alt=alt, tool_kind=raw.get("tool_kind"), service_category=raw.get("service_category"),
                **{"class": raw.get("class")},
            )
        return Entry(pref=pref, alt=alt)
    except ValidationError:
        raise _fail(key, "invalid_entry") from None


def _check_entry(key: str, entry: Entry, claimed: dict[tuple[str, str], str]) -> None:
    for text in entry.pref.values():
        if not normalize_label(text):
            raise _fail(key, "label_empty_after_normalization")
    for values in entry.alt.values():
        if any(not normalize_label(v) for v in values):
            raise _fail(key, "label_empty_after_normalization")
    own: set[tuple[str, str]] = set()
    for variety, text in entry.pref.items():
        own.add((variety, normalize_label(text)))
    seen_alt: set[tuple[str, str]] = set()
    for variety, values in entry.alt.items():
        for text in values:
            pair = (variety, normalize_label(text))
            if pair in own:
                raise _fail(key, "pref_and_alt_same_label")
            if pair in seen_alt:
                raise _fail(key, "duplicate_alt_label")
            seen_alt.add(pair)
    for pair in own | seen_alt:
        owner = claimed.setdefault(pair, key)
        if owner != key:
            raise _fail(key, "same_normalized_label_on_two_resources")


def _check_coverage(vocabulary: Vocabulary) -> None:
    if set(vocabulary.classes) != set(_CLASS_NAMES):
        raise _fail("classes", "class_set_differs_from_contract")
    for key, entry in vocabulary.classes.items():
        for variety in VARIETIES:
            if variety not in entry.pref:
                raise _fail(key, "pref_missing_in_a_variety")
            if not entry.alt.get(variety):
                raise _fail(key, "alt_missing_in_a_variety")
    for key, entry in vocabulary.individuals.items():
        if entry.class_name not in _CLASS_NAMES:
            raise _fail(key, "unknown_class")
        if entry.class_name in ("Infrastructure", "Utility"):
            if not entry.tool_kind or entry.service_category:
                raise _fail(key, "tool_kind_required")
        elif entry.class_name == "Service":
            if not entry.service_category or entry.tool_kind:
                raise _fail(key, "service_category_required")
        else:
            raise _fail(key, "class_takes_no_curated_individual")
        for variety in VARIETIES:
            if variety not in entry.pref:
                raise _fail(key, "pref_missing_in_a_variety")
        for variety in _ALT_REQUIRED_FOR_INDIVIDUALS:
            if not entry.alt.get(variety):
                raise _fail(key, "alt_missing_in_fr_ar_en_arabizi")
    for key, entry in vocabulary.properties.items():
        if not entry.pref:
            raise _fail(key, "pref_missing")


def _parse(raw: Any) -> Vocabulary:
    if not isinstance(raw, dict):
        raise _fail("labels", "not_a_mapping")
    if set(raw) - set(_SECTIONS):
        raise _fail("labels", "unknown_section")
    sections: dict[str, dict[str, Any]] = {}
    claimed: dict[tuple[str, str], str] = {}
    for section in _SECTIONS:
        body = raw.get(section) or {}
        if not isinstance(body, dict):
            raise _fail(section, "section_not_a_mapping")
        parsed: dict[str, Any] = {}
        for name, value in body.items():
            key = f"{section}.{name}"
            entry = _parse_entry(key, value, individual=section == "individuals")
            _check_entry(key, entry, claimed)
            parsed[str(name)] = entry
        sections[section] = parsed
    vocabulary = Vocabulary(**sections)
    _check_coverage(vocabulary)
    return vocabulary


def load_vocabulary(labels_path: Path | None = None) -> Vocabulary:
    """Read and validate labels.yaml (the shipped file unless a path is given)."""
    path = labels_path or Path(__file__).with_name("vocabulary") / "labels.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        raise _fail("labels", "unreadable") from None
    return _parse(raw)


def tbox_graph() -> rdflib.Graph:
    """A fresh graph holding the committed T-box."""
    graph = rdflib.Graph()
    graph.parse(Path(__file__).with_name("vocabulary") / "tbox.ttl", format="turtle")
    return graph
