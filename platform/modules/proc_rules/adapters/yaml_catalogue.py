"""Load the YAML rule catalogue (data/rassed/rules/rules_draft.yaml)."""
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from kernel.config import get_settings
from kernel.results import RuleStatus


def normalize_status(raw: str | None) -> RuleStatus:
    if raw == "active":
        return "active"
    if raw and raw.startswith("inactive"):
        return "inactive"
    return "to_confirm"


def status_flags(status: RuleStatus) -> list[str]:
    return [] if status == "active" else [status]


PLACEHOLDER = "to_confirm"
ARTICLE_50_ID = "article_50_thresholds"
READING_VALUES = ("period", "ceiling")
_PROCEDURE_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
CORPUS_TEXT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")  # the corpus text id pattern (proc_legal)
VALID_KINDS = ("legal", "contractual", "internal")
INTEGRITY_KINDS = ("internal", "recommendation")
DOCUMENT_KINDS = (*VALID_KINDS, "recommendation")  # a preparation document may also be a recommendation
DOCUMENT_NATURES = ("works", "supplies", "services", "studies")


def _valid_reading(v: Any) -> bool:
    return isinstance(v, str) and v in READING_VALUES


def _valid_bounds(v: Any) -> bool:
    return isinstance(v, dict) and set(v) == {"lower", "upper"} and all(isinstance(x, bool) for x in v.values())


def _valid_procedure(v: Any) -> bool:
    return isinstance(v, str) and _PROCEDURE_ID.fullmatch(v) is not None


# decree field name -> validity check; the same names are checked on an article 50 block and on a route
DECREE_FIELDS = {
    "reading": _valid_reading,
    "bounds_inclusive": _valid_bounds,
    "procedure_below_min": _valid_procedure,
    "procedure_above_max": _valid_procedure,
    "procedure_in_range": _valid_procedure,
}
# fields an article 50 block must carry (a missing one is pending); a route must carry bounds_inclusive
_ARTICLE_50_REQUIRED = ("bounds_inclusive", "procedure_below_min", "procedure_above_max", "procedure_in_range")


def fingerprint(entry: dict[str, Any]) -> str:
    """SHA-256 of the entry without its status: a confirmation covers exactly the values that were read."""
    body = {k: v for k, v in entry.items() if k != "status"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def citation(entry: dict[str, Any]) -> tuple[str | None, str | None]:
    """(text key, article) of an entry's citation; article stripped, None when blank or absent."""
    c = entry.get("citation")
    if not isinstance(c, dict):
        return None, None
    text, article = c.get("text"), c.get("article")
    text = text.strip() or None if isinstance(text, str) else None
    if isinstance(article, (str, int)) and not isinstance(article, bool):
        article = str(article).strip() or None
    else:
        article = None
    return text, article


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _ratio(v: Any) -> bool:
    return _number(v) and 0 < v <= 1


def _count(minimum: int):
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= minimum


def _mapping(v: Any) -> bool:
    return isinstance(v, dict) and bool(v)


def _names(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x for x in v)


# parameters each integrity rule needs, with their validity check
INTEGRITY_PARAMETERS = {
    "integrity_split_purchase": {
        "min_members": _count(2), "same_nature_min_similarity": _ratio, "category_by_purchase_kind": _mapping,
    },
    "integrity_single_offer": {"competitive_natures": _names, "max_offers": _count(1)},
    "integrity_abnormally_low_offer": {"min_ratio_to_estimate": _ratio},
}


def integrity_entry_problems(entry: dict[str, Any]) -> list[str]:
    """Defects of one integrity entry: a kind outside internal / recommendation, a citation, a missing or
    out-of-range parameter. An entry with any defect is never evaluated."""
    rule_id = entry.get("id")
    label = rule_id if isinstance(rule_id, str) and rule_id else "integrity"
    problems = []
    kind = entry.get("kind")
    if not (isinstance(kind, str) and kind in INTEGRITY_KINDS):
        problems.append(f"{label}: kind = {kind!r} is not one of {', '.join(INTEGRITY_KINDS)}")
    if "citation" in entry:
        problems.append(f"{label}: an integrity rule carries no citation")
    for name, valid in INTEGRITY_PARAMETERS.get(rule_id if isinstance(rule_id, str) else "", {}).items():
        value = entry.get(name)
        if not valid(value):
            problems.append(f"{label}: {name} = {value!r} is not valid")
    return problems


def kind_is_valid(entry: dict[str, Any]) -> bool:
    kind = entry.get("kind")
    return isinstance(kind, str) and kind in VALID_KINDS


def is_legal_entry(entry: dict[str, Any]) -> bool:
    """A deadline is legal when its kind says so (even misspelt: "Legal", "legal ") or when it carries a citation,
    whatever its spelled kind."""
    kind = entry.get("kind")
    return "citation" in entry or (isinstance(kind, str) and kind.strip().casefold() == "legal")


_ABSENT = object()


def _decree_field_states(entry: dict[str, Any], prefix: str = "") -> list[tuple[str, Any, bool]]:
    """(path, value, valid) for each decree field of the entry (and of its routes); value is _ABSENT if missing."""
    out: list[tuple[str, Any, bool]] = []
    required = set()
    if "categories" in entry:
        required.update(_ARTICLE_50_REQUIRED)
    for name, valid in DECREE_FIELDS.items():
        if name in entry or name in required:
            v = entry.get(name, _ABSENT)
            out.append((f"{prefix}{name}", v, v is not _ABSENT and valid(v)))
    routes = entry.get("routes")
    if isinstance(routes, list):
        for i, route in enumerate(routes):
            if isinstance(route, dict):
                v = route.get("bounds_inclusive", _ABSENT)
                out.append((f"{prefix}routes.{i}.bounds_inclusive", v, v is not _ABSENT and _valid_bounds(v)))
    return out


def _placeholder_paths(node: Any, path: str = "", top: bool = True) -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if top and k == "status":
                continue
            found += _placeholder_paths(v, f"{path}{k}" if not path else f"{path}.{k}", False)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            found += _placeholder_paths(v, f"{path}.{i}", False)
    elif node == PLACEHOLDER:
        found.append(path)
    return found


def pending_fields(entry: dict[str, Any]) -> list[str]:
    """Sorted dotted paths still waiting for the decree: a decree field whose value is not valid (placeholder,
    null, misspelling, or missing on an article 50 block / route), plus any field equal to "to_confirm"."""
    paths = {p for p, _, ok in _decree_field_states(entry) if not ok}
    paths.update(_placeholder_paths(entry))
    return sorted(paths)


def _entry_problems(rule_id: str, entry: dict[str, Any]) -> list[str]:
    problems = []
    for path, v, ok in _decree_field_states(entry):
        if not ok and v is not _ABSENT and v != PLACEHOLDER:
            problems.append(f"{rule_id}: {path} = {v!r} is not valid")
    cats = entry.get("categories")
    if isinstance(cats, dict):
        for name, c in cats.items():
            if isinstance(c, dict) and _inverted(c.get("min"), c.get("max")):
                problems.append(f"{rule_id}: categories.{name} has min >= max")
    routes = entry.get("routes")
    if isinstance(routes, list):
        for i, r in enumerate(routes):
            if isinstance(r, dict) and _inverted(r.get("min_ttc"), r.get("max_ttc")):
                problems.append(f"{rule_id}: routes.{i} has min_ttc >= max_ttc")
    return problems


def _inverted(low: Any, high: Any) -> bool:
    try:
        return low is not None and high is not None and low >= high
    except TypeError:
        return False


class Catalogue:
    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.deadlines = {d["id"]: d for d in data.get("deadlines", [])}

    @classmethod
    def load(cls, path: Path) -> "Catalogue":
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")))

    def deadline(self, rule_id: str) -> dict[str, Any]:
        return self.deadlines[rule_id]

    @property
    def citation_texts(self) -> dict[str, Any]:
        value = self.data.get("citation_texts")
        return value if isinstance(value, dict) else {}

    def corpus_text_id(self, text_key: str | None) -> str | None:
        """The corpus text id a citation text key is bound to; None while pending, absent or not a valid id."""
        value = self.citation_texts.get(text_key) if isinstance(text_key, str) else None
        return value if isinstance(value, str) and CORPUS_TEXT_ID.fullmatch(value) else None

    @property
    def preparation_documents(self) -> dict[str, Any]:
        """The documents-to-prepare section; empty when the catalogue has none."""
        value = self.data.get("preparation_documents")
        return value if isinstance(value, dict) else {}

    @property
    def integrity(self) -> dict[str, dict[str, Any]]:
        """The integrity section by rule id; an item with no string id is left out (catalogue_problems names it)."""
        value = self.data.get("integrity")
        items = value if isinstance(value, list) else []
        return {e["id"]: e for e in items if isinstance(e, dict) and isinstance(e.get("id"), str)}

    @property
    def evaluation_screening(self) -> dict[str, Any]:
        """The offer-screening section; empty when the catalogue has none."""
        value = self.data.get("evaluation_screening")
        return value if isinstance(value, dict) else {}

    @property
    def committee_routing(self) -> list[dict[str, Any]]:
        return list(self.data.get("committee_routing") or [])

    def _entries(self) -> list[tuple[str, dict[str, Any], bool]]:
        """(id, entry, is_legal) for every rule; ValueError on a duplicate id."""
        entries: list[tuple[str, dict[str, Any], bool]] = []
        for d in self.data.get("deadlines", []):
            entries.append((d["id"], d, is_legal_entry(d)))
        th = self.data.get("simplified_procedure_thresholds")
        if th is not None:
            entries.append((th.get("id", ARTICLE_50_ID), th, True))
        for r in self.committee_routing:
            entries.append((r["id"], r, True))
        for i in self.data.get("integrity") if isinstance(self.data.get("integrity"), list) else []:
            if isinstance(i, dict) and isinstance(i.get("id"), str):
                entries.append((i["id"], i, is_legal_entry(i)))  # never forced to non-legal (fail closed)
        seen: set[str] = set()
        for rule_id, _, _ in entries:
            if rule_id in seen:
                raise ValueError(f"duplicate rule id in the catalogue: {rule_id}")
            seen.add(rule_id)
        return entries

    def legal_rules(self) -> dict[str, dict[str, Any]]:
        """Legal deadlines, the article 50 block and the committee routing entries, by id."""
        return {i: e for i, e, legal in self._entries() if legal}

    def rule(self, rule_id: str) -> dict[str, Any]:
        """Any rule (deadline, article 50 block, routing entry, late_penalty); KeyError if unknown."""
        for i, e, _ in self._entries():
            if i == rule_id:
                return e
        if rule_id == "late_penalty" and "late_penalty" in self.data:
            return self.data["late_penalty"]
        raise KeyError(rule_id)

    @property
    def thresholds(self) -> dict[str, Any]:
        return self.data["simplified_procedure_thresholds"]

    @property
    def penalty(self) -> dict[str, Any]:
        return self.data["late_penalty"]

    @property
    def alert_levels(self) -> dict[str, Any]:
        return self.data["alert_levels"]


def document_problems(section: dict[str, Any]) -> list[str]:
    """Invalid documents of the preparation section: no name, unknown nature or kind, a legal one without article."""
    problems: list[str] = []
    documents = section.get("documents")
    if not isinstance(documents, list):
        return ["preparation_documents: documents is not a list"] if section else []
    for i, item in enumerate(documents):
        if not isinstance(item, dict):
            problems.append(f"preparation_documents.{i}: not a mapping")
            continue
        name = item.get("doc")
        label = f"preparation_documents.{name if isinstance(name, str) and name else i}"
        if not isinstance(name, str) or not name.strip():
            problems.append(f"{label}: doc is missing")
        natures = item.get("natures")
        if not isinstance(natures, list) or not natures or any(n not in DOCUMENT_NATURES for n in natures):
            problems.append(f"{label}: natures = {natures!r} is not a list of {', '.join(DOCUMENT_NATURES)}")
        kind = item.get("kind", section.get("kind"))
        if kind not in DOCUMENT_KINDS:
            problems.append(f"{label}: kind = {kind!r} is not one of {', '.join(DOCUMENT_KINDS)}")
        if kind == "legal" and citation(item)[1] is None:
            problems.append(f"{label}: a legal document needs an article")
    return problems


def screening_problems(section: dict[str, Any]) -> list[str]:
    """Invalid values of the evaluation_screening section: ratios, minimum offers, kind, legal without article."""
    if not section:
        return []
    problems: list[str] = []
    ratios: dict[str, Decimal] = {}
    for key in ("low_ratio", "high_ratio"):
        try:
            value = section.get(key)
            if value is None or isinstance(value, bool):
                raise InvalidOperation
            ratios[key] = Decimal(str(value))
            if not ratios[key].is_finite():
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            problems.append(f"evaluation_screening.{key} = {section.get(key)!r} is not a decimal")
    low, high = ratios.get("low_ratio"), ratios.get("high_ratio")
    if low is not None and not Decimal(0) < low < Decimal(1):
        problems.append(f"evaluation_screening.low_ratio = {section.get('low_ratio')!r} is not in (0, 1)")
    if high is not None and not high > Decimal(1):
        problems.append(f"evaluation_screening.high_ratio = {section.get('high_ratio')!r} is not > 1")
    n = section.get("min_offers")
    if isinstance(n, bool) or not isinstance(n, int) or n < 3:
        problems.append(f"evaluation_screening.min_offers = {n!r} is not an int >= 3")
    kind = section.get("kind")
    if kind not in DOCUMENT_KINDS:
        problems.append(f"evaluation_screening.kind = {kind!r} is not one of {', '.join(DOCUMENT_KINDS)}")
    if kind == "legal" and citation(section)[1] is None:
        problems.append("evaluation_screening: a legal rule needs an article")
    return problems


def catalogue_problems(cat: Catalogue) -> list[str]:
    """Invalid (neither valid nor the placeholder) decree values and inverted bounds; never raises."""
    try:
        entries = cat._entries()
    except Exception as exc:  # noqa: BLE001 - a broken catalogue is reported, not raised
        return [f"catalogue: {exc}"]
    problems: list[str] = []
    mapping = cat.data.get("citation_texts")
    if mapping is not None and not isinstance(mapping, dict):
        problems.append(f"citation_texts = {mapping!r} is not a mapping")
    for key, value in (mapping.items() if isinstance(mapping, dict) else []):
        if value != PLACEHOLDER and not (isinstance(value, str) and CORPUS_TEXT_ID.fullmatch(value)):
            problems.append(f"citation_texts.{key} = {value!r} is not a valid corpus text id")
    integrity_ids = {id(e) for e in cat.integrity.values()}
    section = cat.data.get("integrity")
    if section is not None and not isinstance(section, list):
        problems.append(f"integrity = {section!r} is not a list")
    for i, item in enumerate(section if isinstance(section, list) else []):
        if not (isinstance(item, dict) and isinstance(item.get("id"), str)):
            problems.append(f"integrity.{i}: not a mapping with an id")
    for rule_id, entry, legal in entries:
        if id(entry) in integrity_ids:
            problems += integrity_entry_problems(entry)
        elif not kind_is_valid(entry):
            problems.append(f"{rule_id}: kind = {entry.get('kind')!r} is not one of {', '.join(VALID_KINDS)}")
        if legal:
            try:
                problems += _entry_problems(rule_id, entry)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{rule_id}: unreadable entry ({exc})")
    problems += document_problems(cat.preparation_documents)
    problems += screening_problems(cat.evaluation_screening)
    return problems


_cache: dict[str, Any] = {"key": None, "catalogue": None}


def get_catalogue() -> Catalogue:
    """The catalogue, reloaded when the file's path, modification time or size changes."""
    path = get_settings().rules_path
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        _cache["catalogue"] = Catalogue.load(path)
        _cache["key"] = key
    return _cache["catalogue"]
