"""Tunisian public holidays (data/rassed/rules/holidays_tn.yaml), for working-day counts (#46)."""
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from kernel.config import get_settings

_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}


@dataclass(frozen=True)
class HolidayCalendar:
    weekend: frozenset[int]                 # date.weekday() values
    fixed: dict[tuple[int, int], str]       # (month, day) -> name
    lunar: dict[date, tuple[str, bool]]     # date -> (name, estimated)
    years: frozenset[int]                   # years whose lunar holidays are listed
    source: str
    status: str

    @classmethod
    def load(cls, path: Path) -> "HolidayCalendar":
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        fixed = {}
        for h in raw.get("fixed", []):
            month, day = (int(x) for x in str(h["date"]).split("-"))
            fixed[(month, day)] = h["name"]
        lunar = {(h["date"] if isinstance(h["date"], date) else date.fromisoformat(str(h["date"]))):
                 (h["name"], bool(h.get("estimated", False))) for h in raw.get("lunar", [])}
        return cls(weekend=frozenset(_WEEKDAYS[w] for w in raw.get("weekend", ["saturday", "sunday"])),
                   fixed=fixed, lunar=lunar, years=frozenset(raw.get("years", [])),
                   source=raw.get("source", path.name), status=raw.get("status", "to_confirm"))

    def holiday(self, d: date) -> tuple[str, bool] | None:
        """(name, estimated) when d is a public holiday, else None."""
        if (d.month, d.day) in self.fixed:
            return self.fixed[(d.month, d.day)], False
        return self.lunar.get(d)

    def is_working_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend and self.holiday(d) is None

    def covers(self, year: int) -> bool:
        return year in self.years


def holidays_path() -> Path:
    return get_settings().rules_path.parent / "holidays_tn.yaml"


@lru_cache
def get_holidays() -> HolidayCalendar:
    return HolidayCalendar.load(holidays_path())
