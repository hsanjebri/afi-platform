"""dalila_tools configuration: `config/tools.yaml` loaded with `yaml.safe_load`, validated, refused as a whole on error."""
import hashlib
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from modules.dalila_data.contract import AreaColumn
from modules.dalila_tools.models import MAX_WEIGHT_PLACES, ConfigError, ConfigRef, Weight

DEFAULT_PATH = Path(__file__).parent / "config" / "tools.yaml"
FILE_NAME = "config/tools.yaml"
_KIND = re.compile(r"^[a-z][a-z_]*$")
_STATUSES = ("to_confirm", "confirmed")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _exact_decimal(value: Any) -> Any:
    """Weights and bounds are strings (or integers) in YAML so they parse exactly; a float is refused."""
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("must be written as a string, for example \"0.2\"")
    if isinstance(value, (str, int)):
        try:
            return Decimal(str(value).strip())
        except InvalidOperation:
            raise ValueError("must be a number") from None
    raise ValueError("must be a number")


def _check_status(value: str) -> str:
    if value not in _STATUSES:
        raise ValueError(f"status must be one of {_STATUSES}")
    return value


class LotsConfig(_Model):
    area_column: AreaColumn


class SearchConfig(_Model):
    default_limit: int
    max_limit: int

    @model_validator(mode="after")
    def _limits(self):
        if not 0 < self.default_limit <= self.max_limit:
            raise ValueError("search: need 0 < default_limit <= max_limit")
        return self


class AmenitiesConfig(_Model):
    status: str
    kinds: dict[int, str]
    distance_unit: str

    _status = field_validator("status")(_check_status)

    @field_validator("kinds")
    @classmethod
    def _kinds(cls, value: dict[int, str]) -> dict[int, str]:
        for amenity_id, kind in value.items():
            if amenity_id <= 0:
                raise ValueError("amenities.kinds: amenity ids must be positive integers")
            if not _KIND.match(kind):
                raise ValueError("amenities.kinds: a kind must match ^[a-z][a-z_]*$")
        if len(set(value.values())) != len(value):
            raise ValueError("amenities.kinds: a kind is given to two amenity ids")
        return value

    @field_validator("distance_unit")
    @classmethod
    def _unit(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("amenities.distance_unit must not be blank")
        return value.strip()

    def amenity_id_for(self, kind: str) -> int | None:
        """The amenity id whose configured kind is `kind`, or None (a missing mapping means `no_mapping`)."""
        for amenity_id, configured in self.kinds.items():
            if configured == kind:
                return amenity_id
        return None


class PlausibilityBox(_Model):
    min_lon: float
    max_lon: float
    min_lat: float
    max_lat: float

    @model_validator(mode="after")
    def _box(self):
        if not (-180 <= self.min_lon < self.max_lon <= 180):
            raise ValueError("services.plausibility_box: longitudes need -180 <= min_lon < max_lon <= 180")
        if not (-90 <= self.min_lat < self.max_lat <= 90):
            raise ValueError("services.plausibility_box: latitudes need -90 <= min_lat < max_lat <= 90")
        return self


class ServicesConfig(_Model):
    source_meaning: str
    categories: list[str]
    plausibility_box: PlausibilityBox

    @field_validator("categories")
    @classmethod
    def _categories(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("services.categories must not be empty")
        if len(set(value)) != len(value):
            raise ValueError("services.categories must not repeat a category")
        return value


class AreaFitCriterion(_Model):
    weight: Weight

    _exact = field_validator("weight", mode="before")(_exact_decimal)


class DistanceCriterion(_Model):
    weight: Weight
    max_km: Decimal

    _exact = field_validator("weight", "max_km", mode="before")(_exact_decimal)

    @field_validator("max_km")
    @classmethod
    def _positive(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise ValueError("max_km must be a finite number above 0")
        return value


class Criteria(_Model):
    area_fit: AreaFitCriterion
    port: DistanceCriterion
    airport: DistanceCriterion
    station: DistanceCriterion


class RankingConfig(_Model):
    default_top: int
    max_top: int
    criteria: Criteria

    @model_validator(mode="after")
    def _ranking(self):
        if not 0 < self.default_top <= self.max_top:
            raise ValueError("ranking: need 0 < default_top <= max_top")
        total = sum((c.weight for c in (self.criteria.area_fit, self.criteria.port, self.criteria.airport,
                                        self.criteria.station)), Decimal(0))
        if total <= 0:
            raise ValueError("ranking.criteria: the weights must have a positive sum")
        return self


class ToolsConfig(_Model):
    status: str
    source: str
    lots: LotsConfig
    search: SearchConfig
    amenities: AmenitiesConfig
    services: ServicesConfig
    ranking: RankingConfig

    _status = field_validator("status")(_check_status)


def _describe(error: ValidationError) -> str:
    """One line per problem: the key path and the message; never the offending input."""
    parts = []
    for item in error.errors(include_input=False, include_url=False):
        key = ".".join(str(p) for p in item["loc"]) or "(root)"
        parts.append(f"{key}: {item['msg']}")
    return "; ".join(parts)


def load_config(path: Path | str = DEFAULT_PATH) -> tuple[ToolsConfig, ConfigRef]:
    """Load, validate and fingerprint a configuration file; any problem refuses the whole file with ConfigError."""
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
        cfg = ToolsConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"{FILE_NAME}: {_describe(exc)}") from exc
    ref = ConfigRef(file=FILE_NAME, digest=hashlib.sha256(raw).hexdigest(), status=cfg.status)  # type: ignore[arg-type]
    return cfg, ref
