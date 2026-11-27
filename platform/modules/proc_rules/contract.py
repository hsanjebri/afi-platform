"""proc_rules public contract: rule calculations returning kernel.results.RuleResult."""
from kernel.health import ModuleHealth
from kernel.results import RuleResult
from modules.proc_rules.service import (
    article_50_check, days_left, evaluation_target, j120_milestones, late_penalty, parse_rate,
)

SCHEMA = "proc_rules"  # reserved: the catalogue is YAML for now

__all__ = ["SCHEMA", "ModuleHealth", "RuleResult", "article_50_check", "days_left",
           "evaluation_target", "health", "j120_milestones", "late_penalty", "parse_rate"]


def health() -> ModuleHealth:
    from modules.proc_rules.service import health as _health
    return _health(SCHEMA)
