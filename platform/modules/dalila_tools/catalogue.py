"""dalila_tools catalogue: incentives and project qualifications, evaluated against a project profile and a zone.

The catalogue file is read with `yaml.safe_load` and refused as a whole on any problem. An entry states its label
(legal / contractual / internal / recommendation) and its status; an active entry must carry a full citation. Code
evaluates each condition as met, not_met or unknown (a missing value is never guessed); no text of a rule is ever
produced here, only the text the file quotes from its source.
"""
import hashlib
import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError, field_validator, model_validator

from modules.dalila_data.contract import Zone
from modules.dalila_tools import provenance, service
from modules.dalila_tools.models import (
    CatalogueEntry, CatalogueRef, CatalogueResult, Citation, CitationProblem, CitationProblemReason, Condition,
    ConditionCheck, ConditionOutcome, ConfigError, ConfigRef, EntryEvaluation, ProjectProfileInput, RuleKind,
    SubjectNotFound, _Model,
)
from modules.proc_legal.contract import LegalSource, TEXT_ID_PATTERN, load_source_file, normalize_article_key

DEFAULT_PATH = Path(__file__).parent / "config" / "catalogue.yaml"
DEFAULT_TEXTS_DIR = Path(__file__).parent / "config" / "texts"
FILE_NAME = "config/catalogue.yaml"
EMPTY_REASON = "no_written_source"
_STATUSES = ("to_confirm", "confirmed")
_ORDERING_OPS = ("gte", "gt", "lte", "lt")
_LIST_OPS = ("in", "not_in")
# proc_legal has no `contractual` label and no rank that allows `internal`: no repo format exists for either.
_LABELS_WITHOUT_REPO_FORMAT = ("internal", "contractual")
# The codes of these two zone fields are uninterpreted: AFI has not written what each value means, so no rule may
# test them until a written mapping is cited and this guard is lifted (a conscious change, with its own issue).
_FIELDS_NEEDING_AFI_MAPPING = ("zone.regional_development", "zone.zone_type")
_TEXT_ID_RE = re.compile(TEXT_ID_PATTERN)
_SECTOR_SLUG_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
# Codes the conversation and the dashboard use for "none of the listed sectors" and "sector not asked".
_RESERVED_SECTORS = ("other", "not_asked")
_LABEL_MAX = 60
Kind = Literal["incentive", "qualification"]

# field -> value type
_FIELD_TYPES: dict[str, type] = {
    "project.sector": str,
    "project.investment_amount": Decimal,
    "project.direct_jobs": int,
    "project.area_needed": int,
    "zone.regional_development": int,
    "zone.governorate_id": int,
    "zone.zone_type": int,
}


def _parse_scalar(field: str, raw: Any) -> str | int | Decimal:
    """A condition value in the type of its field; anything else is refused (floats too: write decimals as strings)."""
    wanted = _FIELD_TYPES[field]
    if isinstance(raw, bool):
        raise ValueError(f"{field}: a value of type {wanted.__name__} is required")
    if wanted is str:
        if isinstance(raw, str) and raw.strip():
            return raw
        raise ValueError(f"{field}: a non-blank string is required")
    if wanted is int:
        if isinstance(raw, int):
            return raw
        raise ValueError(f"{field}: an integer is required")
    if isinstance(raw, (str, int)):
        try:
            value = Decimal(str(raw).strip())
        except InvalidOperation:
            raise ValueError(f"{field}: a decimal number is required") from None
        if not value.is_finite():
            raise ValueError(f"{field}: a finite number is required")
        return value
    raise ValueError(f"{field}: a decimal number written as a string or an integer is required")


def _normalise(condition: Condition) -> Condition:
    field, op, raw = condition.field, condition.op, condition.value
    numeric = _FIELD_TYPES[field] is not str
    if op in _ORDERING_OPS and not numeric:
        raise ValueError(f"{field}: operator {op} needs a numeric field")
    if op in _LIST_OPS:
        if not isinstance(raw, list) or not raw:
            raise ValueError(f"{field}: operator {op} needs a non-empty list")
        value: Any = [_parse_scalar(field, item) for item in raw]
    else:
        if isinstance(raw, list):
            raise ValueError(f"{field}: operator {op} needs a single value")
        value = _parse_scalar(field, raw)
    return Condition(field=field, op=op, value=value)


class SectorLabels(_Model):
    fr: str
    ar: str
    # The slug and both labels are read from a written source: when the catalogue quotes it, the kind of the cited
    # rule and the citation travel with the label and are resolved against `config/texts/` like an entry's citation.
    label: RuleKind | None = None
    citation: Citation | None = None

    @field_validator("fr", "ar")
    @classmethod
    def _label_well_formed(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= _LABEL_MAX:
            raise ValueError(f"a sector label is 1 to {_LABEL_MAX} characters once stripped")
        return value

    @model_validator(mode="after")
    def _citation_carries_its_label(self):
        if (self.citation is None) != (self.label is None):
            raise ValueError("sector_labels: a citation and the label of the cited rule go together")
        return self


class Catalogue(_Model):
    status: str
    # The closed sector vocabulary: slugs written by a person from the sector list of the cited text, in file order.
    sectors: list[str] = []
    # The French and Arabic label of every sector slug, written by the same person; shown as buttons by the conversation.
    sector_labels: dict[str, SectorLabels] = {}
    # The unit of every amount written in a condition; required as soon as a condition tests the investment amount.
    amount_unit: Literal["TND"] | None = None
    entries: list[CatalogueEntry] = []

    @field_validator("status")
    @classmethod
    def _status_known(cls, value: str) -> str:
        if value not in _STATUSES:
            raise ValueError(f"status must be one of {_STATUSES}")
        return value

    @field_validator("sectors")
    @classmethod
    def _sectors_well_formed(cls, value: list[str]) -> list[str]:
        if any(_SECTOR_SLUG_RE.fullmatch(slug) is None for slug in value):
            raise ValueError("each sector must be a slug of at most 32 lowercase ASCII letters, digits and "
                             "underscores, starting with a letter")
        if len(set(value)) != len(value):
            raise ValueError("sectors must be unique")
        return value

    @model_validator(mode="after")
    def _sector_labels_match(self):
        if any(slug in _RESERVED_SECTORS for slug in self.sectors):
            raise ValueError(f"sectors: {' and '.join(_RESERVED_SECTORS)} are reserved slugs")
        if any(slug not in self.sector_labels for slug in self.sectors):
            raise ValueError("sector_labels: every sector needs a French and an Arabic label")
        if any(slug not in self.sectors for slug in self.sector_labels):
            raise ValueError("sector_labels: a label is given for a slug that is not in sectors")
        return self

    @model_validator(mode="before")
    @classmethod
    def _no_bool_or_float_value(cls, data: Any) -> Any:
        """Pydantic would coerce True to 1 and 5.0 to a decimal: look at the raw YAML values first."""
        entries = data.get("entries") if isinstance(data, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            conditions = entry.get("conditions") if isinstance(entry, dict) else None
            for cond in conditions if isinstance(conditions, list) else []:
                value = cond.get("value") if isinstance(cond, dict) else None
                for item in value if isinstance(value, list) else [value]:
                    if isinstance(item, (bool, float)):
                        raise ValueError(f"entries.{entry.get('id')}.conditions: a boolean or a float is not a valid "
                                         "value; write decimals as strings")
        return data

    @model_validator(mode="after")
    def _entries_valid(self):
        seen: set[str] = set()
        normalised = []
        for entry in self.entries:
            if entry.id in seen:
                raise ValueError(f"entries: duplicate id {entry.id}")
            seen.add(entry.id)
            if entry.kind == "qualification" and (entry.benefit_fr is not None or entry.benefit_ar is not None):
                raise ValueError(f"entries.{entry.id}: a qualification entry has no benefit; benefits are for incentives")
            if entry.status == "active":
                cite = entry.citation
                if cite is None or not (cite.text.strip() and cite.article.strip() and cite.version.strip()):
                    raise ValueError(f"entries.{entry.id}: an active entry needs a citation with text, article, version")
                if cite.text_id is None or not cite.text_id.strip() or _TEXT_ID_RE.fullmatch(cite.text_id) is None:
                    raise ValueError(f"entries.{entry.id}: an active entry needs a citation text_id")
                if cite.quote is None or not cite.quote.strip():
                    raise ValueError(f"entries.{entry.id}: an active entry needs a citation quote")
                if normalize_article_key(cite.article) is None:
                    raise ValueError(f"entries.{entry.id}: citation article is not a canonical article key")
            if entry.status != "inactive" and not entry.conditions:
                raise ValueError(f"entries.{entry.id}: an entry needs at least one condition")
            if entry.status != "inactive":
                for cond in entry.conditions:
                    if cond.field in _FIELDS_NEEDING_AFI_MAPPING:
                        raise ValueError(f"entries.{entry.id}.conditions: {cond.field} holds codes whose meaning AFI "
                                         "has not written; a rule cannot test it yet")
            try:
                conditions = [_normalise(c) for c in entry.conditions]
            except ValueError as exc:
                raise ValueError(f"entries.{entry.id}.conditions: {exc}") from None
            for cond in conditions:
                if cond.field == "project.sector":
                    values = cond.value if isinstance(cond.value, list) else [cond.value]
                    if any(value not in self.sectors for value in values):
                        raise ValueError(f"entries.{entry.id}.conditions: a sector value is outside the sectors "
                                         "vocabulary of the catalogue")
            if self.amount_unit is None and any(c.field == "project.investment_amount" for c in conditions):
                raise ValueError(f"entries.{entry.id}.conditions: a condition on the investment amount needs "
                                 "amount_unit: TND at the top of the catalogue")
            normalised.append(entry.model_copy(update={"conditions": conditions}))
        object.__setattr__(self, "entries", normalised)
        return self


def _describe(error: ValidationError) -> str:
    """One line per problem: the key path and the message; never the offending input."""
    parts = []
    for item in error.errors(include_input=False, include_url=False):
        key = ".".join(str(p) for p in item["loc"]) or "(root)"
        parts.append(f"{key}: {item['msg']}")
    return "; ".join(parts)


def load_catalogue(path: Path | str = DEFAULT_PATH) -> tuple[Catalogue, ConfigRef]:
    """Load, validate and fingerprint the catalogue; any problem refuses the whole file with ConfigError."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"{FILE_NAME}: cannot read the file ({type(exc).__name__})") from exc
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{FILE_NAME}: not valid YAML") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{FILE_NAME}: the top level must be a mapping")
    try:
        catalogue = Catalogue.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"{FILE_NAME}: {_describe(exc)}") from exc
    ref = ConfigRef(file=FILE_NAME, digest=hashlib.sha256(raw).hexdigest(), status=catalogue.status)  # type: ignore[arg-type]
    return catalogue, ref


# ---- citations resolved against the texts committed beside the catalogue ---------------------------------------

def load_texts(texts_dir: Path | str = DEFAULT_TEXTS_DIR) -> list[LegalSource]:
    """Every source file of `texts_dir` in file-name order (one file per text, version and language); none when the
    directory is empty or absent."""
    return [load_source_file(path)[0] for path in sorted(Path(texts_dir).glob("*.yaml"))]


def _fold(text: str) -> str:
    """NFC and whitespace collapsed, nothing else: loosening apostrophes or diacritics would let an invented quote in."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def _problem(entry: CatalogueEntry | SectorLabels, cite: Citation, texts: list[LegalSource],
             allow_fictitious: bool) -> CitationProblemReason | None:
    if entry.label in _LABELS_WITHOUT_REPO_FORMAT:
        return "no_repo_format_for_label"
    matching = [source for source in texts if source.text_id == (cite.text_id or "")]
    if not matching:
        return "text_not_found"
    versions = [source for source in matching if source.version == cite.version]
    if not versions:
        return "version_not_found"
    if not allow_fictitious and any(source.fictitious for source in versions):
        return "fictitious_source"
    if any(source.label != entry.label for source in versions):
        return "label_mismatch"
    key = normalize_article_key(cite.article)
    articles = [article for source in versions for article in source.articles if article.key == key]
    if not articles:
        return "article_not_found"
    quote = _fold(cite.quote or "")
    if not quote or not any(quote in _fold(article.text) for article in articles):
        return "quote_not_in_article"
    return None


def verify_citations(catalogue: Catalogue, texts_dir: Path | str = DEFAULT_TEXTS_DIR, *,
                     allow_fictitious: bool = False) -> list[CitationProblem]:
    """Resolve every non-inactive entry that carries a citation against the source files, in check order.

    A to_confirm entry is checked too, for its reviewers, but only an active entry is refused at runtime. Every
    sector label is checked as well, under the id `sector:<slug>`; a sector has no status, so none is skipped.
    """
    texts = load_texts(texts_dir)
    problems = []
    for entry in catalogue.entries:
        if entry.status == "inactive" or entry.citation is None:
            continue
        reason = _problem(entry, entry.citation, texts, allow_fictitious)
        if reason is not None:
            problems.append(CitationProblem(entry_id=entry.id, reason=reason))
    for slug, labels in catalogue.sector_labels.items():
        if labels.citation is None:
            continue
        reason = _problem(labels, labels.citation, texts, allow_fictitious)
        if reason is not None:
            problems.append(CitationProblem(entry_id=f"sector:{slug}", reason=reason))
    return problems


# ---- the catalogue seam (loaded once, substitutable in tests) --------------------------------------------------

_loaded: tuple[Catalogue, ConfigRef] | None = None


def current() -> tuple[Catalogue, ConfigRef]:
    """The shipped catalogue, its citations resolved against `config/texts/`; any unresolved active citation is a
    ConfigError (fail closed). Only entry ids and reasons are echoed, never a quote or an article text."""
    global _loaded
    if _loaded is None:
        loaded, ref = load_catalogue(DEFAULT_PATH)
        active = {entry.id for entry in loaded.entries if entry.status == "active"}
        problems = [p for p in verify_citations(loaded, DEFAULT_TEXTS_DIR)
                    if p.entry_id in active or p.entry_id.startswith("sector:")]
        if problems:
            reasons = "; ".join(f"{p.entry_id}:{p.reason}" for p in problems)
            raise ConfigError(f"{FILE_NAME}: citation does not resolve: {reasons}")
        _loaded = (loaded, ref)
    return _loaded


@contextmanager
def use_catalogue(cat: Catalogue, ref: ConfigRef) -> Iterator[tuple[Catalogue, ConfigRef]]:
    global _loaded
    previous = _loaded
    _loaded = (cat, ref)
    try:
        yield _loaded
    finally:
        _loaded = previous


# ---- evaluation (pure) -----------------------------------------------------------------------------------------

def _fold_sector(raw: str) -> str:
    return unicodedata.normalize("NFC", raw).strip().casefold()


def _actual(field: str, profile: ProjectProfileInput, zone: Zone | None,
            sectors: list[str]) -> str | int | Decimal | None:
    """The profile or zone value of `field`, or None when it is missing. A profile sector is folded (NFC, trimmed,
    case-folded) and read as None when it is outside the vocabulary: an unknown sector is never "not this sector"."""
    scope, name = field.split(".")
    value = getattr(profile if scope == "project" else zone, name, None) if (scope == "project" or zone) else None
    if field == "project.sector" and isinstance(value, str):
        folded = _fold_sector(value)
        return folded if folded in sectors else None
    if isinstance(value, Decimal) and not value.is_finite():
        return None
    return value


def _compare(op: str, actual: Any, expected: Any) -> bool:
    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "in":
        return actual in expected
    if op == "not_in":
        return actual not in expected
    if op == "gte":
        return actual >= expected
    if op == "gt":
        return actual > expected
    if op == "lte":
        return actual <= expected
    return actual < expected


def _text(value: Any) -> str:
    return ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)


def _check(condition: Condition, profile: ProjectProfileInput, zone: Zone | None,
           sectors: list[str]) -> ConditionCheck:
    actual = _actual(condition.field, profile, zone, sectors)
    outcome: ConditionOutcome
    if actual is None:
        outcome = "unknown"
    else:
        outcome = "met" if _compare(condition.op, actual, condition.value) else "not_met"
    return ConditionCheck(field=condition.field, op=condition.op, expected=_text(condition.value),
                          actual=None if actual is None else str(actual), outcome=outcome)


def evaluate(profile: ProjectProfileInput, kind: Kind, catalogue: Catalogue,
             zone: Zone | None = None) -> list[EntryEvaluation]:
    """Evaluate every non-inactive entry of `kind` (ordered by id): any not_met gives does_not_apply, else any
    unknown gives undetermined, else applies. Only an active entry is presented as a cited rule, and only a cited
    rule carries a benefit text: an entry marked to_confirm is not a rule."""
    evaluations = []
    for entry in sorted(catalogue.entries, key=lambda e: e.id):
        if entry.kind != kind or entry.status == "inactive":
            continue
        checks = [_check(c, profile, zone, catalogue.sectors) for c in entry.conditions]
        outcomes = {c.outcome for c in checks}
        outcome = "does_not_apply" if "not_met" in outcomes else "undetermined" if "unknown" in outcomes else "applies"
        presented_as = "cited_rule" if entry.status == "active" and entry.citation is not None else "to_confirm"
        cited = presented_as == "cited_rule"
        evaluations.append(EntryEvaluation(
            entry=CatalogueRef(entry_id=entry.id, label=entry.label, status=entry.status,
                               citation=entry.citation if cited else None),
            title_fr=entry.title_fr, title_ar=entry.title_ar,
            benefit_fr=entry.benefit_fr if cited else None, benefit_ar=entry.benefit_ar if cited else None,
            outcome=outcome, presented_as=presented_as, checks=checks))
    return evaluations


def _read_zone(zone_code: int):
    zone = service.reads().get_zone(zone_code)
    if zone is None:
        raise SubjectNotFound("not_found")
    if not zone.visible:
        raise SubjectNotFound("zone_hidden")
    return zone


def _run(query: ProjectProfileInput, kind: Kind) -> CatalogueResult:
    catalogue, ref = current()
    zone = version = None
    sources = []
    if query.zone_code is not None:
        zone, version = provenance.read_consistently(lambda: _read_zone(query.zone_code))
        sources = [provenance.row_ref("zones", "code", zone.code)]
    empty = not any(e.kind == kind and e.status == "active" for e in catalogue.entries)
    evaluations = evaluate(query, kind, catalogue, zone)
    return CatalogueResult(kind=kind, evaluations=evaluations, empty_reason=EMPTY_REASON if empty else None,
                           catalogue=ref, data_version=version, sources=sources)


def check_incentives(query: ProjectProfileInput) -> CatalogueResult:
    """Which incentives of the catalogue apply to the project; an empty catalogue answers `no_written_source`."""
    return _run(query, "incentive")


def qualify_project(query: ProjectProfileInput) -> CatalogueResult:
    """Which qualifications of the catalogue the project meets; an empty catalogue answers `no_written_source`."""
    return _run(query, "qualification")
