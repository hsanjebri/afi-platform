"""proc_rules public contract: rule calculations returning kernel.results.RuleResult."""
from kernel.health import ModuleHealth
from kernel.results import RuleResult
from modules.proc_rules.adapters.yaml_catalogue import catalogue_problems, get_catalogue
from modules.proc_rules.citations import CitationState, citation_state, effective_status
from modules.proc_rules.confirm import ConfirmationRefused, confirm_rule, list_rule_states, repair_confirmation_audit
from modules.proc_rules.confirmations import RuleConfirmation
from modules.proc_rules.decisions import INTERNAL_RULE_IDS, RuleDecision
from modules.proc_rules.internal import (
    INTERNAL_ROLES, InternalDecisionNotAudited, InternalDecisionRefused, deactivate_internal_rule, internal_rule_active,
    internal_rule_days, repair_decision_audit, undo_internal_decision, validate_internal_rule,
)
from modules.proc_rules.models import (
    AlertLevel, AlertPolicy, DayType, DeadlineRule, DeadlineType, PreparationDocument, Suspension,
)
from modules.proc_rules.procedure import article_50_check, select_procedure
from modules.proc_rules.routing import CommitteeCase, route_committee
from modules.proc_rules.service import (
    add_days, alert_level, alert_policy, days_left, deadline_for, evaluation_target,
    get_deadline, is_working_day, j120_milestones, late_penalty, legal_offer_validity, parse_rate,
    preparation_documents,
)

SCHEMA = "proc_rules"  # reserved: the catalogue is YAML for now


def list_rule_decisions(rule_id: str | None = None) -> list[RuleDecision]:
    """The append-only decision log (of one internal rule when given), in commit order."""
    from modules.proc_rules import decisions
    return decisions.store().list(rule_id)


__all__ = ["INTERNAL_ROLES", "INTERNAL_RULE_IDS", "InternalDecisionNotAudited", "InternalDecisionRefused", "RuleDecision", "SCHEMA",
           "deactivate_internal_rule", "internal_rule_active", "internal_rule_days", "list_rule_decisions",
           "repair_decision_audit", "undo_internal_decision", "validate_internal_rule", "AlertLevel", "AlertPolicy", "CitationState", "CommitteeCase", "ConfirmationRefused", "DayType", "DeadlineRule",
           "DeadlineType", "ModuleHealth", "PreparationDocument", "RuleConfirmation", "RuleResult", "Suspension", "add_days", "alert_level", "alert_policy",
           "article_50_check", "catalogue_problems", "citation_state", "confirm_rule", "days_left", "deadline_for", "effective_status",
           "evaluation_target", "get_catalogue", "get_deadline", "health", "is_working_day", "j120_milestones", "late_penalty",
           "legal_offer_validity", "list_rule_states", "parse_rate", "preparation_documents", "repair_confirmation_audit",
           "route_committee", "select_procedure"]


def health() -> ModuleHealth:
    from modules.proc_rules.service import health as _health
    return _health(SCHEMA)
