"""Payment schedule inside the article 103 limits.

The limits (order of payment, special case, accountant) are never written here as figures:
they come from the rule catalogue through `proc_rules.contract.deadline_for`, with the status the
catalogue gives them (to_confirm stays to_confirm).
"""
from datetime import date
from decimal import Decimal

from modules.proc_execution.contract import ContractNotFound, PaymentStatement, phase_history
from modules.proc_or.contract import (
    PaymentScheduleRequest, PaymentScheduleResult, PaymentStep, PaymentToSchedule, ProposalReason, ScheduledPayment,
)
from modules.proc_rules.contract import deadline_for

ORDER_RULE = "payment_order"
PAYMENT_RULE = "payment_by_accountant"


def _step(rule_id: str, trigger: date, as_of: date, special_case: bool = False) -> PaymentStep:
    r = deadline_for(rule_id, trigger, special_case=special_case)
    flags = list(r.flags)
    if r.value is None:
        flags.append("no_legal_date")
    elif as_of > r.value:
        flags.append("overdue")
    return PaymentStep(rule_id=r.rule_id, source=r.source, kind=r.kind, status=r.status, trigger=trigger,
                       days=r.details.get("days"), due=r.value, formula=r.formula, flags=sorted(set(flags)))


def _schedule_one(p: PaymentToSchedule, as_of: date, reasons: list[ProposalReason]) -> ScheduledPayment:
    order = _step(ORDER_RULE, p.submitted_on, as_of, p.special_case)
    steps = [order]
    pay = _step(PAYMENT_RULE, order.due, as_of) if order.due is not None else None
    if pay is not None:
        steps.append(pay)
    payment_due = pay.due if pay is not None else None
    flags = []
    if payment_due is None:
        flags.append("no_legal_date")
        reasons.append(ProposalReason(item_id=p.statement_id, code="no_legal_date", text=(
            f"{p.statement_id} : le catalogue ne donne pas de date légale pour {ORDER_RULE if order.due is None else PAYMENT_RULE} "
            f"({order.source}), aucune date de paiement proposée.")))
    else:
        left = (payment_due - as_of).days
        if left < 0:
            flags.append("overdue")
        reasons.append(ProposalReason(item_id=p.statement_id, code="overdue" if left < 0 else "within_limit", text=(
            f"{p.statement_id} : ordre de paiement avant le {order.due.isoformat()} ({order.days} j, {order.source}), "
            f"paiement par le comptable avant le {payment_due.isoformat()} ({pay.days} j) ; "
            + (f"dépassé de {-left} j." if left < 0 else f"{left} j restants."))))
    return ScheduledPayment(
        statement_id=p.statement_id, amount_tnd=p.amount_tnd, submitted_on=p.submitted_on,
        order_due=order.due, payment_due=payment_due, proposed_payment_on=payment_due,
        days_left=None if payment_due is None else (payment_due - as_of).days, steps=steps, flags=flags)


def _unpaid_statements(contract_ref: str) -> list[PaymentToSchedule]:
    try:
        records = phase_history("payment_statements", contract_ref)
    except ContractNotFound as e:
        raise ValueError(f"contract {contract_ref!r} not found") from e
    return [PaymentToSchedule(statement_id=f"{contract_ref}:{r.id}", amount_tnd=r.amount_excl_vat,
                              submitted_on=r.submitted_on)
            for r in records if isinstance(r, PaymentStatement) and r.paid_on is None]


def schedule_payments(req: PaymentScheduleRequest) -> PaymentScheduleResult:
    statements = req.statements if req.statements is not None else _unpaid_statements(req.contract_ref)
    reasons: list[ProposalReason] = []
    payments = [_schedule_one(s, req.as_of, reasons) for s in statements]
    pending = sorted({(s.rule_id, s.source, s.status) for p in payments for s in p.steps if s.status != "active"})
    flags = []
    if pending:
        flags.append("rule_to_confirm")
        for rule_id, source, status in pending:
            reasons.append(ProposalReason(code="rule_to_confirm", text=(
                f"{source} : le délai « {rule_id} » est au statut « {status} » dans le catalogue, "
                "à confirmer avant tout usage juridique.")))
    if not payments:
        reasons.append(ProposalReason(code="no_statement", text="Aucun relevé non payé à planifier."))
    return PaymentScheduleResult(
        proposal_rule=("Art. 103 : ordre de paiement dans le délai du catalogue (cas spécial compris) après la "
                       "réception ou la régularisation du dossier, puis paiement par le comptable dans le délai du "
                       "catalogue ; "
                       "la date proposée est le dernier jour légal."),
        explanation=reasons,
        assumptions=["La date de l'ordre de paiement n'est pas enregistrée : elle est supposée tomber le dernier "
                     "jour légal.",
                     "Un relevé sans date de paiement enregistrée est supposé impayé ; à vérifier pour ne pas "
                     "payer deux fois.",
                     "Les montants sont ceux enregistrés sur les relevés (hors TVA pour la source contrat).",
                     "Proposition à valider par une personne : rien n'est ordonné ni payé par Rassed."],
        flags=flags, as_of=req.as_of, payments=payments,
        total_tnd=sum((p.amount_tnd for p in payments), Decimal("0")),
        overdue_count=sum(1 for p in payments if "overdue" in p.flags))
