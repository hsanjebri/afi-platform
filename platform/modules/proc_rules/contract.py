"""proc_rules public contract: rule calculations returning kernel.results.RuleResult."""
from kernel.results import RuleResult
from modules.proc_rules.service import (
    article_50_check, days_left, evaluation_target, j120_milestones, late_penalty, parse_rate,
)

__all__ = ["RuleResult", "article_50_check", "days_left", "evaluation_target",
           "j120_milestones", "late_penalty", "parse_rate"]
