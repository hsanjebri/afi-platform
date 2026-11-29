"""proc_rules public contract: rule calculations returning kernel.results.RuleResult."""
from kernel.health import ModuleHealth
from kernel.results import RuleResult
from modules.proc_rules.adapters.yaml_catalogue import catalogue_problems, get_catalogue
from modules.proc_rules.citations import CitationState, citation_state, effective_status
from modules.proc_rules.confirm import ConfirmationRefused, confirm_rule, list_rule_states, repair_confirmation_audit
from modules.proc_rules.confirmations import RuleConfirmation
from modules.proc_rules.integrity import (
    IntegrityCheck, IntegrityEvidence, IntegrityMember, IntegrityPurchase, IntegritySignal, NotEvaluated,
    OfferAmounts, OfferCount, abnormally_low_offer_check, integrity_parameters, single_offer_check,
    split_purchase_check,
)
from modules.proc_rules.models import (
    AlertLevel, AlertPolicy, DayType, DeadlineRule, DeadlineType, EvaluationScreening, PreparationDocument,
    Suspension,
)
from modules.proc_rules.procedure import article_50_check, select_procedure
from modules.proc_rules.routing import CommitteeCase, route_committee
from modules.proc_rules.service import (
    add_days, alert_level, alert_policy, days_left, deadline_for, evaluation_target,
    get_deadline, is_working_day, j120_milestones, late_penalty, legal_offer_validity, parse_rate,
    evaluation_screening, preparation_documents, rules_for_trigger,
)

SCHEMA = "proc_rules"  # reserved: the catalogue is YAML for now

__all__ = ["SCHEMA", "AlertLevel", "AlertPolicy", "CitationState", "CommitteeCase", "ConfirmationRefused", "DayType", "DeadlineRule",
           "DeadlineType", "EvaluationScreening", "IntegrityCheck", "IntegrityEvidence", "IntegrityMember", "IntegrityPurchase", "IntegritySignal",
           "ModuleHealth", "NotEvaluated", "OfferAmounts", "OfferCount", "abnormally_low_offer_check",
           "integrity_parameters", "single_offer_check", "split_purchase_check", "PreparationDocument", "RuleConfirmation", "RuleResult", "Suspension", "add_days", "alert_level", "alert_policy",
           "article_50_check", "catalogue_problems", "citation_state", "confirm_rule", "days_left", "deadline_for", "effective_status",
           "evaluation_screening", "evaluation_target", "get_catalogue", "get_deadline", "health", "is_working_day", "j120_milestones", "late_penalty",
           "legal_offer_validity", "list_rule_states", "parse_rate", "preparation_documents", "repair_confirmation_audit",
           "route_committee", "rules_for_trigger", "select_procedure"]


def health() -> ModuleHealth:
    from modules.proc_rules.service import health as _health
    return _health(SCHEMA)
