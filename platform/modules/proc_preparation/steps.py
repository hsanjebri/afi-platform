"""The dated step plan. Only rules the catalogue holds are dated; every other step has no date and says why.
The anchor is the planned opening date the person gave: without it nothing is dated."""
from datetime import date

from kernel.results import RuleResult
from modules.proc_preparation.models import PlannedStep, StepName
from modules.proc_rules import contract as rules

SIMPLIFIED = "simplified"


def _flags(result: RuleResult) -> list[str]:
    """The rule's own flags plus `to_confirm` whenever the rule or the holiday calendar is not confirmed."""
    flags = list(result.flags)
    if result.status != "active" and "to_confirm" not in flags:
        flags.append("to_confirm")
    return sorted(set(flags))


def _no_date(step: StepName, reason: str, *, label: str = "recommendation", rule_id: str | None = None,
             flags: list[str] | None = None) -> PlannedStep:
    return PlannedStep(step=step, due=None, rule_id=rule_id, label=label, flags=flags or ["to_confirm"],  # type: ignore[arg-type]
                       reason_if_none=reason)


def _from_rule(step: StepName, rule_id: str, opening: date | None) -> PlannedStep:
    """A step dated by one catalogue deadline rule from the opening date; none when the rule has no uniform period."""
    rule = rules.get_deadline(rule_id)
    if opening is None:
        return _no_date(step, "planned_opening_unknown", label=rule.kind, rule_id=rule_id,
                        flags=["to_confirm"] if rule.status != "active" else [])
    result = rules.deadline_for(rule_id, opening)
    if result.value is None:
        reason = "no_uniform_period" if "no_uniform_period" in result.flags else "no_rule_in_catalogue"
        return _no_date(step, reason, label=result.kind, rule_id=rule_id, flags=_flags(result))
    return PlannedStep(step=step, due=result.value, rule_id=rule_id, label=result.kind,  # type: ignore[arg-type]
                       flags=_flags(result))


def build_steps(opening: date | None, procedure: str | None) -> list[PlannedStep]:
    """The nine steps in time order. `procedure` is the selected procedure id (None while it is to be confirmed)."""
    steps = [_from_rule("publication", "tender_publication_period", opening)]
    if procedure is None:
        steps.append(_no_date("commission_invitation", "procedure_to_confirm"))
    else:
        rule_id = "simplified_commission_invitation" if procedure == SIMPLIFIED else "opening_commission_invitation"
        steps.append(_from_rule("commission_invitation", rule_id, opening))
    steps.append(PlannedStep(step="opening", due=opening, rule_id=None, label="internal", flags=[],
                             reason_if_none=None if opening else "planned_opening_unknown"))
    evaluation = rules.get_deadline("evaluation_target")
    steps.append(_no_date("evaluation", "inactive_until_afi_note" if evaluation.status != "active"
                          else "evaluation_start_unknown", label="internal", rule_id="evaluation_target",
                          flags=["inactive"] if evaluation.status != "active" else ["to_confirm"]))
    steps.append(_no_date("approval", "no_rule_in_catalogue"))
    steps.append(_no_date("notification", "no_rule_in_catalogue"))
    if opening is None:
        steps += [_no_date(name, "planned_opening_unknown", label="contractual", rule_id="offer_validity_j120", flags=[])  # type: ignore[arg-type]
                  for name in ("j60", "j90", "j120")]
    else:
        milestones = rules.j120_milestones(opening)
        flags = _flags(milestones)
        for name in ("j60", "j90", "j120"):
            steps.append(PlannedStep(step=name, due=milestones.value[name], rule_id=milestones.rule_id,  # type: ignore[arg-type]
                                     label=milestones.kind, flags=flags))  # type: ignore[arg-type]
    if opening is None:
        return [step.model_copy(update={"reason_if_none": "planned_opening_unknown"}) for step in steps]
    return steps
