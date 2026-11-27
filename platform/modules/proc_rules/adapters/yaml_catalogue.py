"""Load the YAML rule catalogue (data/rassed/rules/rules_draft.yaml)."""
from functools import lru_cache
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
    def thresholds(self) -> dict[str, Any]:
        return self.data["simplified_procedure_thresholds"]

    @property
    def penalty(self) -> dict[str, Any]:
        return self.data["late_penalty"]

    @property
    def alert_levels(self) -> dict[str, Any]:
        return self.data["alert_levels"]


@lru_cache
def get_catalogue() -> Catalogue:
    return Catalogue.load(get_settings().rules_path)
