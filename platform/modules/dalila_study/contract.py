"""dalila_study: the project study of a lot or a zone, as a PDF in French, Arabic or English.

The study is composed by code only, from the `dalila_tools` and `dalila_data` contracts, into a language-neutral
`Study`, then rendered. No model call is made here. Only zone names, lot numbers and incentive titles are copied from the data, and
only after a publication filter; every other string comes from the module's own label table. The output is
byte-deterministic. Results from synthetic data or unconfirmed weights are labelled "simulé".

Reason codes (str):
- `StudyUnavailable.reason`: `not_imported`, `data_changed`, `not_migrated`, `guards_unavailable`.
- `StudyNotFound`: the subject is missing, hidden, withheld or in an unknown zone; one error for all of them.
"""
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kernel.health import ModuleHealth
from modules.dalila_data.contract import ImportReport, Lot, Zone
from modules.dalila_tools.contract import CatalogueResult, LotSheet, RankingResult, ZoneSheet

SCHEMA = None  # the module owns no table

StudyLanguage = Literal["fr", "ar", "en"]
LANGUAGES: tuple[str, ...] = ("fr", "ar", "en")
MAX_LOT_ID = 2_147_483_647  # lot ids are Integer
MAX_ZONE_CODE = 9_223_372_036_854_775_807  # zone codes are BigInteger


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class StudyRequest(_Model):
    lot_id: int | None = Field(default=None, ge=0, le=MAX_LOT_ID)
    zone_code: int | None = Field(default=None, ge=0, le=MAX_ZONE_CODE)
    lang: StudyLanguage
    requested_area: int | None = Field(default=None, ge=1, le=MAX_LOT_ID)

    @model_validator(mode="after")
    def _exactly_one_subject(self) -> "StudyRequest":
        if (self.lot_id is None) == (self.zone_code is None):
            raise ValueError("exactly one of lot_id and zone_code is required")
        return self


class StudyZone(_Model):
    code: int
    name_fr: str | None = None
    name_ar: str | None = None
    name_masked: bool
    area_total: int | None = None
    area_to_develop: int | None = None
    created_year: int | None = None
    sanitized: bool
    sanitation_year: int | None = None
    lot_count: int = Field(ge=0)
    direct_jobs: int | None = None


class StudyLot(_Model):
    lot_id: int
    lot_number: str | None = None
    number_masked: bool
    area: int | None = None


class StudyDistance(_Model):
    key: str
    known: bool
    km: Decimal | None = None
    basis: Literal["recorded", "straight_line", "unknown"]


class StudyRankRow(_Model):
    rank: int
    lot_id: int
    lot_number: str | None = None
    number_masked: bool
    zone_code: int | None = None
    zone_name_fr: str | None = None
    zone_name_ar: str | None = None
    zone_name_masked: bool
    area: int | None = None
    score: Decimal
    max_score: Decimal


class StudyRanking(_Model):
    scope: Literal["governorate", "zone"]
    requested_area: int | None = None
    candidates: int = Field(ge=0)
    rows: list[StudyRankRow] = Field(default_factory=list, max_length=5)
    subject_rank: int | None = None
    subject_in_top: bool | None = None
    weights_to_confirm: bool


class StudyIncentive(_Model):
    title_fr: str | None = None
    title_ar: str | None = None
    title_masked: bool = False
    to_confirm: bool


class StudyIncentives(_Model):
    entries: list[StudyIncentive] = Field(default_factory=list)
    empty: bool


class Study(_Model):
    subject: Literal["lot", "zone"]
    zone: StudyZone
    lot: StudyLot | None = None
    proximity: list[StudyDistance] = Field(default_factory=list)
    services: list[StudyDistance] = Field(default_factory=list)
    amenities: list[str] = Field(default_factory=list)  # the known kind slugs present
    ranking: StudyRanking
    incentives: StudyIncentives
    synthetic_data: bool

    @property
    def footer_simulated(self) -> bool:
        return self.synthetic_data

    @property
    def ranking_simulated(self) -> bool:
        return self.synthetic_data or self.ranking.weights_to_confirm


class StudyFile(_Model):
    file_name: str
    media_type: Literal["application/pdf"]
    content: bytes
    simulated: bool


class StudyError(Exception):
    """Base of the errors of this module."""


class StudyNotFound(StudyError, LookupError):
    """The subject does not exist or is not visible; the cause is never told."""


class StudyUnavailable(StudyError, RuntimeError):
    def __init__(self, reason: Literal["not_imported", "data_changed", "not_migrated", "guards_unavailable"]) -> None:
        super().__init__(reason)
        self.reason = reason


class StudySource(Protocol):
    """The reads the composition needs; the default implementation calls the `dalila_data` and `dalila_tools` contracts."""

    def last_import(self) -> ImportReport | None: ...
    def list_zones(self, *, visible_only: bool) -> list[Zone]: ...
    def get_lot(self, lot_id: int) -> Lot | None: ...
    def zone_sheet(self, zone_code: int) -> ZoneSheet: ...
    def lot_sheet(self, lot_id: int) -> LotSheet: ...
    def rank_lots(self, **filters: object) -> RankingResult: ...
    def check_incentives(self, **profile: object) -> CatalogueResult: ...
    def amenity_kinds(self) -> dict[int, str]: ...


def compose_study(request: StudyRequest) -> Study:
    """Build the language-neutral study of a lot or a zone from one data import."""
    from modules.dalila_study import service
    return service.compose_study(request)


def render_study(study: Study, lang: StudyLanguage) -> bytes:
    """Render a composed study as a deterministic PDF."""
    from modules.dalila_study import render
    return render.render_study(study, lang)


def study_pdf(request: StudyRequest) -> StudyFile:
    """The project study of a lot or a zone, as a PDF in the requested language."""
    study = compose_study(request)
    content = render_study(study, request.lang)
    subject_id = request.lot_id if request.lot_id is not None else request.zone_code
    return StudyFile(
        file_name=f"etude-projet-{study.subject}-{subject_id}-{request.lang}.pdf",
        media_type="application/pdf", content=content, simulated=study.footer_simulated or study.ranking_simulated)


def health() -> ModuleHealth:
    from modules.dalila_study import render
    return render.health()
