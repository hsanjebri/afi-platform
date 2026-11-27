"""proc_rules public contract: rule calculations returning kernel.results.RuleResult."""
from kernel.health import ModuleHealth
from kernel.results import RuleResult
from modules.proc_rules.models import AlertLevel, AlertPolicy, DeadlineRule, DeadlineType
from modules.proc_rules.service import (
    alert_level, alert_policy, article_50_check, days_left, evaluation_target, get_deadline,
    j120_milestones, late_penalty, legal_offer_validity, parse_rate,
)

SCHEMA = "proc_rules"  # reserved: the catalogue is YAML for now

__all__ = ["SCHEMA", "AlertLevel", "AlertPolicy", "DeadlineRule", "DeadlineType", "ModuleHealth",
           "RuleResult", "alert_level", "alert_policy", "article_50_check", "days_left",
           "evaluation_target", "get_deadline", "health", "j120_milestones", "late_penalty",
           "legal_offer_validity", "parse_rate"]


def health() -> ModuleHealth:
    from modules.proc_rules.service import health as _health
    return _health(SCHEMA)
