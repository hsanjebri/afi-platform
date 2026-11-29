"""The formal notice (« mise en demeure ») drafted from the execution analysis of a sample contract (#165).

Facts, dates, the penalty and the eligibility gate come from code only (no model call). The penalty is the one the
analysis already computed through proc_rules (5 % cap): nothing is recomputed here. The draft waits in the trust gate
as « projet à valider »; created only on an explicit request, never sent, signed or deducted.
"""
from __future__ import annotations

from datetime import date

from kernel.config import get_settings
from modules.proc_execution.contract import (
    FORMAL_NOTICE_STATUSES, ContractNotFound, DeliveryRejected, ExecutionAnalysis, FormalNoticeEligibility,
)

DELIVERED_REASON = "Exécution constatée : préparez le courrier de pénalités."
SOURCE = "Analyse d'exécution (#159), données d'exemple"
# the computed facts of the analysis a letter states (every value comes from ExecutionAnalysis as is)
FACT_KEYS = ("contract_ref", "as_of", "time_consumed", "physical_progress", "gap_points", "status",
             "status_label", "status_rule", "threshold_kind", "threshold_note", "projected_delay_days",
             "projected_end", "contractual_end", "contractual_late", "days_past_end", "exposure", "recommendations")


def eligibility(analysis: ExecutionAnalysis, *, delivered: bool) -> FormalNoticeEligibility:
    recommended = any(r.code == "formal_notice" for r in analysis.recommendations)
    if delivered:
        return FormalNoticeEligibility(allowed=False, recommended=recommended, reason=DELIVERED_REASON)
    if analysis.status in FORMAL_NOTICE_STATUSES or analysis.contractual_late:
        why = ("délai contractuel dépassé, travaux non terminés" if analysis.contractual_late
               else f"situation « {analysis.status_label} »")
        return FormalNoticeEligibility(allowed=True, recommended=recommended,
                                       reason=f"Mise en demeure possible : {why} (règle interne).")
    return FormalNoticeEligibility(
        allowed=False, recommended=recommended,
        reason=f"Marché {analysis.status_label} : pas de mise en demeure à préparer (règle interne).")


def formal_notice(ref: str, *, created_by: str, as_of: date | None = None):
    from modules.proc_drafts import contract as drafts
    from modules.proc_execution import analysis as analyser
    from modules.proc_execution import service
    day = as_of or get_settings().today()                      # resolved once: analysis and target agree
    c = next((c for c in service.list_contracts() if c.ref == ref), None)
    if c is None:
        raise ContractNotFound("Marché introuvable.")
    if c.delivered is not None:
        raise DeliveryRejected(DELIVERED_REASON)
    analysis = analyser.analyse_contract(ref, day)
    gate = eligibility(analysis, delivered=False)
    if not gate.allowed:
        raise DeliveryRejected(gate.reason)
    dumped = analysis.model_dump(mode="json")                 # Decimals as strings: JSON-safe and hashable
    facts = {**{k: dumped[k] for k in FACT_KEYS}, "tender_label": c.tender_label}   # the label is the contract's
    facts["recommended"] = gate.recommended
    target = f"contract:{ref}:{day.isoformat()}:{drafts.fingerprint(facts)}"   # facts only: wording is excluded
    fields = {**facts, "source": SOURCE, "sample": True, "recipient": "Service des marchés",
              "supplier": f"Titulaire du marché {ref}", "subject": f"Mise en demeure, marché {ref}",
              "extra_paragraph": ""}
    delay = analysis.projected_delay_days
    title = (f"Mise en demeure {ref} : {analysis.status_label}, retard projeté "
             f"{'non calculable' if delay is None else f'{delay} jours'} (simulé)")
    calc = drafts.DraftCalculation(
        name="execution_analysis", version="1",
        inputs={"contract": ref, "as_of": day.isoformat(), "time_consumed": dumped["time_consumed"],
                "physical_progress": dumped["physical_progress"]},
        output={"status": analysis.status, "gap_points": dumped["gap_points"], "projected_delay_days": delay,
                "penalty": dumped["exposure"]["penalty"]})
    return drafts.create_draft("formal_notice", target, title, fields, created_by=created_by, calculation=calc)
