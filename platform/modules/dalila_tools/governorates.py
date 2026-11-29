"""Governorate names for the dump's codes (#218): `config/governorates.yaml`, validated whole, refused on error.

The dump has no governorate table; the mapping is inferred from the zones of each code and stays `to_confirm`
until AFI confirms it. A code missing from the file has no name: callers fall back to the code itself.
"""
import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from modules.dalila_tools.models import ConfigError

DEFAULT_PATH = Path(__file__).parent / "config" / "governorates.yaml"
_ARABIC = re.compile(r"^[؀-ۿ ]+$")


class GovernorateName(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: int = Field(ge=1)
    name_fr: str = Field(min_length=1)
    name_ar: str = Field(min_length=1)
    status: str


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: int = Field(ge=1)
    fr: str = Field(min_length=1)
    ar: str = Field(min_length=1)
    evidence: list[str] = Field(min_length=1)

    @field_validator("ar")
    @classmethod
    def _arabic(cls, value: str) -> str:
        if not _ARABIC.fullmatch(value):
            raise ValueError("the Arabic name must be written in Arabic script")
        return value


class _File(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int
    status: str
    governorates: list[_Entry] = Field(min_length=1)


def load(path: Path | None = None) -> dict[int, GovernorateName]:
    try:
        raw = yaml.safe_load(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))
        parsed = _File.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as error:
        raise ConfigError(f"governorates file refused: {type(error).__name__}") from None
    if parsed.version != 1 or parsed.status not in ("to_confirm", "confirmed"):
        raise ConfigError("governorates file refused: version or status")
    names: dict[int, GovernorateName] = {}
    for entry in parsed.governorates:
        if entry.code in names:
            raise ConfigError(f"governorates file refused: code {entry.code} twice")
        names[entry.code] = GovernorateName(code=entry.code, name_fr=entry.fr.strip(), name_ar=entry.ar.strip(),
                                            status=parsed.status)
    return names


@lru_cache(maxsize=1)
def shipped() -> dict[int, GovernorateName]:
    return load()
