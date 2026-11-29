"""dalila_tools models: every input, output, error and constant of the Dalila domain tools.

All models are frozen and refuse unknown fields. No output field name holds a digit. A count or a fact read from a
set of rows always carries a `CountSource`: the rows counted (1 to MAX_LISTED_ROWS) or a stated aggregate citation.
"""
import re
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from kernel.data_levels import DataLevel
from kernel.results import RuleKind, RuleStatus
from modules.dalila_data.contract import GeoPoint, GeometryStatus

TOOL_LEVEL: DataLevel = "internal"
MAX_LISTED_ROWS = 50
MAX_WEIGHT_PLACES = 4
DistanceKind = Literal["port", "airport", "station"]
DISTANCE_KINDS: tuple[str, ...] = ("port", "airport", "station")
GroupBy = Literal["zone", "governorate", "state_code", "nature_code", "step_code"]
GROUP_BY_VALUES: tuple[str, ...] = ("zone", "governorate", "state_code", "nature_code", "step_code")
SourceTable = Literal[
    "zones", "zone_outlines", "lots", "lot_footprints", "zone_services", "zone_amenities", "zone_documents",
    "zone_indicators",
]
CodeMeanings = Literal["undocumented"]
Criterion = Literal["area_fit", "port", "airport", "station"]


class DataNotImported(RuntimeError):
    """No Dalila import is recorded."""


class DataChanged(RuntimeError):
    """The data changed twice while a tool was reading."""


class SubjectNotFound(LookupError):
    """The zone or lot asked for cannot be answered; `reason` is a closed word."""

    REASONS = ("not_found", "zone_withheld", "zone_unknown", "zone_hidden")

    def __init__(self, reason: str, message: str | None = None):
        if reason not in self.REASONS:
            raise ValueError(f"reason must be one of {self.REASONS}")
        super().__init__(message or reason)
        self.reason = reason


class ConfigError(ValueError):
    """A configuration file is invalid; the message names the key, never a value from the data."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _at_most_four_places(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("weight must be finite")
    if value < 0:
        raise ValueError("weight must not be negative")
    if -value.as_tuple().exponent > MAX_WEIGHT_PLACES:
        raise ValueError(f"weight has more than {MAX_WEIGHT_PLACES} decimal places")
    return value


Weight = Annotated[Decimal, AfterValidator(_at_most_four_places)]


# ---- shared citations ------------------------------------------------------------------------------------------

class RowRef(_Model):
    table: SourceTable
    column: str
    value: str


class AggregateRef(_Model):
    """A stated aggregate citation, used instead of listing rows."""
    kind: Literal["aggregate"] = "aggregate"
    table: SourceTable
    filter: str  # plain words
    count: int = Field(ge=0)


class CountSource(_Model):
    """Citation of a count: the rows counted (1 to MAX_LISTED_ROWS), or an aggregate; exactly one of the two."""
    rows: list[RowRef] = Field(default_factory=list)
    aggregate: AggregateRef | None = None

    @model_validator(mode="after")
    def _exactly_one(self):
        if len(self.rows) > MAX_LISTED_ROWS:
            raise ValueError(f"at most {MAX_LISTED_ROWS} rows may be listed; cite an aggregate instead")
        if bool(self.rows) == (self.aggregate is not None):
            raise ValueError("a count cites either its rows or an aggregate, never neither nor both")
        return self


class FieldCitation(_Model):
    field: str
    source: CountSource


class DataVersion(_Model):
    run_id: str
    content_digest: str
    finished_at: datetime


class ConfigRef(_Model):
    file: str
    digest: str
    status: Literal["to_confirm", "confirmed"]


class Citation(_Model):
    text: str
    article: str
    version: str
    text_id: str | None = None
    quote: str | None = None


SECTOR_SLUG_MAX = 32
SECTOR_RESERVED = "other"
_SECTOR_SLUG_RE = re.compile(r"[a-z][a-z0-9_]*")


class SectorLabel(_Model):
    """One investor sector of the closed vocabulary: a slug written by a person, its French and Arabic labels, the
    kind of the cited rule and the citation of the text it comes from. `other` is reserved for the screen fallback."""
    slug: str
    label_fr: str
    label_ar: str
    label: RuleKind
    citation: Citation

    @field_validator("slug")
    @classmethod
    def _slug_well_formed(cls, value: str) -> str:
        if len(value) > SECTOR_SLUG_MAX or _SECTOR_SLUG_RE.fullmatch(value) is None:
            raise ValueError(f"a sector slug has at most {SECTOR_SLUG_MAX} characters of lowercase ASCII letters, "
                             "digits and underscores, starting with a letter")
        if value == SECTOR_RESERVED:
            raise ValueError(f"the sector slug {SECTOR_RESERVED!r} is reserved for the screen fallback")
        return value

    @field_validator("label_fr", "label_ar")
    @classmethod
    def _label_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a sector label (French and Arabic) must not be blank")
        return value


CitationProblemReason = Literal[
    "text_not_found", "version_not_found", "article_not_found", "quote_not_in_article", "label_mismatch",
    "fictitious_source", "no_repo_format_for_label",
]


class CitationProblem(_Model):
    """Why an entry's citation does not resolve against the source files; a diagnostic, never a tool output."""
    entry_id: str
    reason: CitationProblemReason


class CatalogueRef(_Model):
    entry_id: str
    label: RuleKind
    status: RuleStatus
    citation: Citation | None = None


class ExcludedCount(_Model):
    reason: str
    count: int = Field(ge=0)
    source: CountSource


# ---- lots ------------------------------------------------------------------------------------------------------

class LotFacts(_Model):
    lot_id: int
    zone_code: int | None = None
    zone_name_fr: str | None = None
    zone_name_ar: str | None = None
    lot_number: str | None = None
    area: int | None = None
    area_column: str
    area_subdivided: int | None = None
    area_staked: int | None = None
    area_sold: int | None = None
    state_code: int | None = None
    nature_code: int | None = None
    step_code: int | None = None
    valid_code: int | None = None
    footprint_status: GeometryStatus
    centroid: GeoPoint | None = None
    sources: list[RowRef] = Field(default_factory=list)


class LotSearchResult(_Model):
    lots: list[LotFacts]
    total: int = Field(ge=0)
    total_source: CountSource
    returned: int = Field(ge=0)
    excluded: list[ExcludedCount] = Field(default_factory=list)
    code_meanings: CodeMeanings = "undocumented"
    data_version: DataVersion
    config: ConfigRef


class LotGroup(_Model):
    key: int | None = None
    zone_name_fr: str | None = None
    zone_name_ar: str | None = None  # the zone's Arabic name as recorded (#219); None when the dump has none
    lot_count: int = Field(ge=0)
    area_sum: int
    area_missing: int = Field(ge=0)
    lot_ids: list[int]
    source: CountSource
    zone_source: RowRef | None = None


class LotGrouping(_Model):
    by: str
    groups: list[LotGroup]
    total_lots: int = Field(ge=0)
    excluded: list[ExcludedCount] = Field(default_factory=list)
    code_meanings: CodeMeanings = "undocumented"
    data_version: DataVersion
    config: ConfigRef


# ---- proximity -------------------------------------------------------------------------------------------------

class DistanceFact(_Model):
    status: Literal["known", "unknown"]
    km: Decimal | None = None
    method: Literal["as_recorded", "geodesic"] | None = None
    measured_from: Literal["zone_location", "lot_centroid"] | None = None  # geodesic only
    unknown_reason: str | None = None
    recorded_unit: str | None = None
    recorded_source: str | None = None
    recorded_manual: bool | None = None
    sources: list[RowRef] = Field(default_factory=list)


class FacilityDistance(_Model):
    amenity_id: int
    facility_name_fr: str | None = None
    facility_name_ar: str | None = None
    distance: DistanceFact


class KindProximity(_Model):
    kind: DistanceKind
    amenity_id: int | None = None
    facilities: list[FacilityDistance] = Field(default_factory=list)
    nearest_km: Decimal | None = None
    unknown_reason: str | None = None
    sources: list[RowRef] = Field(default_factory=list)
    absence_source: CountSource | None = None  # a stated zero aggregate when a mapped kind has no amenity row


class ProximityResult(_Model):
    subject_kind: Literal["zone", "lot"]
    subject_id: int
    zone_code: int
    scope: Literal["zone"] = "zone"
    kinds: list[KindProximity]
    data_version: DataVersion
    config: ConfigRef


# ---- ranking ---------------------------------------------------------------------------------------------------

class ScorePart(_Model):
    criterion: Criterion
    status: Literal["scored", "unknown", "not_requested"]
    raw_value: Decimal | None = None
    distance_method: Literal["as_recorded"] | None = None
    sub_score: Decimal = Field(ge=0, le=1)
    weight: Weight
    contribution: Decimal = Field(ge=0)
    sources: list[RowRef] = Field(default_factory=list)
    absence_source: CountSource | None = None  # the zero aggregate of a kind with no amenity row


class RankedLot(_Model):
    rank: int = Field(ge=1)
    lot: LotFacts
    score: Decimal
    max_score: Decimal
    parts: list[ScorePart]


class RankingResult(_Model):
    ranked: list[RankedLot]
    candidates: int = Field(ge=0)
    candidates_source: CountSource
    excluded: list[ExcludedCount] = Field(default_factory=list)
    tie_break: str
    code_meanings: CodeMeanings = "undocumented"
    data_version: DataVersion
    config: ConfigRef


# ---- sheets ----------------------------------------------------------------------------------------------------

class ServiceLine(_Model):
    category: str
    name: str | None = None
    known_category: bool
    recorded: DistanceFact
    straight_line: DistanceFact
    sources: list[RowRef] = Field(default_factory=list)


class AmenityLine(_Model):
    amenity_id: int
    kind: str | None = None
    label_fr: str | None = None
    label_ar: str | None = None
    distance: Decimal | None = None
    unit: str | None = None
    value: str | None = None
    sources: list[RowRef] = Field(default_factory=list)


class DocumentLine(_Model):
    doc_type: str
    original_name: str | None = None
    sources: list[RowRef] = Field(default_factory=list)


class CodeCount(_Model):
    code: int | None = None
    count: int = Field(ge=0)
    source: CountSource


class ZoneSheet(_Model):
    code: int
    name_fr: str | None = None
    name_ar: str | None = None
    governorate_id: int | None = None
    area_total: int | None = None
    area_to_develop: int | None = None
    unit_price: int | None = None
    private_price: Decimal | None = None
    price_rate: Decimal | None = None
    created_year: int | None = None
    sanitized: bool
    sanitation_year: int | None = None
    zone_type: int | None = None
    regional_development: int | None = None
    location_status: GeometryStatus
    has_outline: bool
    services: list[ServiceLine] = Field(default_factory=list)
    amenities: list[AmenityLine] = Field(default_factory=list)
    proximity: list[KindProximity] = Field(default_factory=list)
    documents: list[DocumentLine] = Field(default_factory=list)
    lot_count: int = Field(ge=0)
    lots_by_state: list[CodeCount] = Field(default_factory=list)
    outline_ok_count: int = Field(ge=0)
    direct_jobs: int | None = None
    code_meanings: CodeMeanings = "undocumented"
    citations: list[FieldCitation] = Field(default_factory=list)
    data_version: DataVersion
    config: ConfigRef


class LotSheet(_Model):
    lot: LotFacts
    zone: ZoneSheet
    services: list[ServiceLine] = Field(default_factory=list)
    data_version: DataVersion
    config: ConfigRef


# ---- map (#198) ------------------------------------------------------------------------------------------------

class MapShape(_Model):
    """One outline or footprint as AFI recorded it; the geometry is served only when the status is `ok`."""
    status: GeometryStatus
    geometry: dict | None = None  # GeoJSON
    sources: list[RowRef] = Field(default_factory=list)  # zone_outlines/zone_code or lot_footprints/lot_number


class ZoneMarker(_Model):
    code: int
    name_fr: str | None = None
    name_ar: str | None = None
    centre: GeoPoint | None = None  # Zone.location, only when centre_status == "ok"
    centre_status: GeometryStatus
    has_outline: bool
    sources: list[RowRef] = Field(default_factory=list)  # zones/code


class ZoneMarkers(_Model):
    zones: list[ZoneMarker]  # visible zones only, ordered by code
    data_version: DataVersion


class ZoneMap(_Model):
    outline: MapShape | None = None  # None = no outline row
    sheet: ZoneSheet
    data_version: DataVersion


class LotOnMap(_Model):
    lot_id: int
    lot_number: str | None = None
    state_code: int | None = None  # raw AFI code, uninterpreted
    code_meanings: CodeMeanings = "undocumented"
    footprint_status: GeometryStatus
    footprints: list[MapShape] = Field(default_factory=list)  # 0..n, matched on lot_id
    sources: list[RowRef] = Field(default_factory=list)  # lots/lot_id


class ZoneLots(_Model):
    zone_code: int
    lots: list[LotOnMap]
    unmatched_footprints: list[MapShape] = Field(default_factory=list)  # footprints with no lot_id
    data_version: DataVersion


class LotDetail(_Model):
    sheet: LotSheet
    proximity: ProximityResult  # the lot's zone's recorded distances (scope="zone")
    data_version: DataVersion


# ---- catalogue -------------------------------------------------------------------------------------------------

ConditionField = Literal[
    "project.sector", "project.investment_amount", "project.direct_jobs", "project.area_needed",
    "zone.regional_development", "zone.governorate_id", "zone.zone_type",
]
ConditionOp = Literal["eq", "ne", "in", "not_in", "gte", "gt", "lte", "lt"]
ConditionOutcome = Literal["met", "not_met", "unknown"]
ConditionValue = int | Decimal | str


class Condition(_Model):
    field: ConditionField
    op: ConditionOp
    value: ConditionValue | list[ConditionValue]


class CatalogueEntry(_Model):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["incentive", "qualification"]
    label: RuleKind
    status: RuleStatus
    citation: Citation | None = None
    title_fr: str
    title_ar: str
    benefit_fr: str | None = None
    benefit_ar: str | None = None
    conditions: list[Condition] = Field(default_factory=list)


class ConditionCheck(_Model):
    field: ConditionField
    op: ConditionOp
    expected: str
    actual: str | None = None
    outcome: ConditionOutcome


class EntryEvaluation(_Model):
    entry: CatalogueRef
    title_fr: str
    title_ar: str
    benefit_fr: str | None = None
    benefit_ar: str | None = None
    outcome: Literal["applies", "does_not_apply", "undetermined"]
    presented_as: Literal["cited_rule", "to_confirm"]
    checks: list[ConditionCheck] = Field(default_factory=list)


class CatalogueResult(_Model):
    kind: Literal["incentive", "qualification"]
    evaluations: list[EntryEvaluation] = Field(default_factory=list)
    empty_reason: str | None = None
    catalogue: ConfigRef
    data_version: DataVersion | None = None
    sources: list[RowRef] = Field(default_factory=list)


# ---- inputs (at most 8 fields; int, Decimal or str only, so the agent can bind them) ----------------------------

class _Input(_Model):
    """A tool input: numbers are strict (a boolean or a string is refused where an int or a Decimal is expected);
    the annotations stay plain int, Decimal and str so the agent can bind them."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

class LotSearchInput(_Input):
    zone_code: int | None = None
    governorate_id: int | None = None
    state_code: int | None = None
    nature_code: int | None = None
    step_code: int | None = None
    min_area: int | None = None
    max_area: int | None = None
    limit: int | None = None

    @field_validator("limit")
    @classmethod
    def _limit_positive(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("limit must be at least 1")
        return value


class LotGroupInput(_Input):
    zone_code: int | None = None
    governorate_id: int | None = None
    state_code: int | None = None
    nature_code: int | None = None
    step_code: int | None = None
    min_area: int | None = None
    max_area: int | None = None
    by: str

    @field_validator("by")
    @classmethod
    def _by_known(cls, value: str) -> str:
        if value not in GROUP_BY_VALUES:
            raise ValueError(f"by must be one of {GROUP_BY_VALUES}")
        return value


def _kind_known(value: str | None) -> str | None:
    if value is not None and value not in DISTANCE_KINDS:
        raise ValueError(f"kind must be one of {DISTANCE_KINDS}")
    return value


class ZoneProximityInput(_Input):
    zone_code: int
    kind: str | None = None

    @field_validator("kind")
    @classmethod
    def _kind_ok(cls, value: str | None) -> str | None:
        return _kind_known(value)


class LotProximityInput(_Input):
    lot_id: int
    kind: str | None = None

    @field_validator("kind")
    @classmethod
    def _kind_ok(cls, value: str | None) -> str | None:
        return _kind_known(value)


class RankingInput(_Input):
    zone_code: int | None = None
    governorate_id: int | None = None
    state_code: int | None = None
    nature_code: int | None = None
    min_area: int | None = None
    max_area: int | None = None
    requested_area: int | None = None
    top: int | None = None

    @field_validator("requested_area")
    @classmethod
    def _area_positive(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("requested_area must be positive")
        return value

    @field_validator("top")
    @classmethod
    def _top_positive(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("top must be at least 1")
        return value


class ZoneSheetInput(_Input):
    zone_code: int


class LotSheetInput(_Input):
    lot_id: int


class ProjectProfileInput(_Input):
    sector: str | None = None
    investment_amount: Decimal | None = Field(
        None, ge=0, description="Montant total de l'investissement en dinars tunisiens (TND), "
                                "pas en milliers ni en millions")
    direct_jobs: int | None = Field(None, ge=0)
    area_needed: int | None = Field(None, ge=0)
    zone_code: int | None = None


class ToolDescriptor(_Model):
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    func: Callable
