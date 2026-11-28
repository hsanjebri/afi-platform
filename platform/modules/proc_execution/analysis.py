"""Execution analysis: physical (and financial) progress versus time consumed (#159). Code only, no model.

All arithmetic is exact (fractions); the status compares exact values and figures are rounded for display only.
The projected delay is rounded down to whole days, so no penalty day is invented by rounding. The penalty goes
through the capped rule of proc_rules (5 %). Thresholds are internal (« interne », à valider par l'AFI).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from math import floor

from kernel.config import get_settings
from modules.proc_execution.contract import (
    PAYMENT_GAP_TOLERANCE, SAMPLE_LABEL, SIGNIFICANT_MAX_GAP, STATUS_LABEL_FR, WATCH_MAX_GAP, AnalysisInput,
    AnalysisRejected, ContractNotFound, ExecutionAnalysis, PenaltyExposure, Recommendation,
)
from modules.proc_rules import contract as rules
from modules.proc_rules.contract import Suspension

HUNDRED = Fraction(100)

RECOMMENDATIONS_FR: dict[str, str] = {
    "follow_up": "Poursuivre le suivi de l'avancement à chaque situation de travaux.",
    "site_meeting": "Organiser une réunion de chantier avec le titulaire pour comprendre l'écart.",
    "check_suspensions": "Vérifier au dossier les ordres d'arrêt et de reprise : seules les suspensions validées "
                         "prolongent le délai.",
    "recovery_schedule": "Demander au titulaire un planning de rattrapage daté.",
    "formal_notice": "Préparer un projet de mise en demeure, à valider par une personne avant tout envoi.",
    "check_payments": "Vérifier les décomptes avant le prochain paiement : le payé dépasse l'avancement physique.",
    "record_delivery": "Faire constater la réception et enregistrer la date de livraison.",
    "penalty_letter": "Préparer le courrier de pénalités de retard (projet à valider) pour le retard constaté.",
    "close_out": "Prestation livrée dans les délais : clôturer le suivi d'exécution.",
}


def _dec(x: Fraction, places: str) -> Decimal:
    return (Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal(places), ROUND_HALF_UP)


def _pct(x: Fraction) -> Decimal:
    return _dec(x, "0.1")


def _fmt_pct(x: Fraction) -> str:
    return f"{_pct(x)}".replace(".", ",") + " %"


def _check_pct(value: Decimal | None, question: str) -> Fraction | None:
    if value is None:
        return None
    if not Decimal("0") <= value <= Decimal("100"):
        raise AnalysisRejected(f"La valeur {value} % est hors de l'intervalle 0–100 %. {question}")
    return Fraction(str(value))


def _suspended_in(start: date, until: date, suspensions: list[Suspension]) -> int:
    """Days in (start, until] covered by a suspension that counts (dated document and validator, #46)."""
    counted = [s for s in suspensions if s.counts]
    days, d = 0, start
    while d < until:
        d += timedelta(days=1)
        if any(s.start <= d <= s.end for s in counted):
            days += 1
    return days


def _status(progress: Fraction, time: Fraction) -> tuple[str, str]:
    gap = time - progress
    if progress >= HUNDRED:
        return "on_track", "prestation réalisée à 100 %"
    if progress == 0 and time > 0:
        return "critical", f"aucun avancement alors que {_fmt_pct(time)} du délai est écoulé"
    if progress >= time:
        return "on_track", "avancement supérieur ou égal au délai consommé"
    if gap <= Fraction(str(WATCH_MAX_GAP)):
        return "watch", f"écart de 10 points au plus ({_fmt_pct(gap)[:-2]} points)"
    if gap <= Fraction(str(SIGNIFICANT_MAX_GAP)):
        return "significant_delay", f"écart de plus de 10 et d'au plus 25 points ({_fmt_pct(gap)[:-2]} points)"
    return "critical", f"écart de plus de 25 points ({_fmt_pct(gap)[:-2]} points)"


def _recommendations(status: str, late: bool, signal: str | None, finished: bool,
                     delivered: bool, delay: int | None) -> list[Recommendation]:
    if finished:
        codes = ["record_delivery"] if not delivered else ["penalty_letter"] if delay else ["close_out"]
        return [Recommendation(code=c, text=RECOMMENDATIONS_FR[c]) for c in codes]
    codes = {"on_track": ["follow_up"], "watch": ["site_meeting", "check_suspensions"],
             "significant_delay": ["recovery_schedule", "site_meeting", "check_suspensions"],
             "critical": ["recovery_schedule", "formal_notice", "check_suspensions"]}[status]
    if late and not finished and "formal_notice" not in codes:
        codes.append("formal_notice")
    if signal == "over_payment":
        codes.append("check_payments")
    return [Recommendation(code=c, text=RECOMMENDATIONS_FR[c]) for c in codes]


def _fmt_money(value: Decimal) -> str:
    return f"{value:,.3f}".replace(",", " ").replace(".", ",")


def _exposure(days: int | None, data: AnalysisInput, missing_days_reason: str | None) -> PenaltyExposure:
    missing = []
    if data.amount_excl_vat is None:
        missing.append("montant du marché")
    if data.daily_rate is None:
        missing.append("taux journalier de pénalité")
    if days is None and missing_days_reason:
        missing.append(missing_days_reason)
    if missing:
        return PenaltyExposure(days=days, missing=missing,
                               message="Pénalité plafonnée à 5 % du montant, montant non calculable : il manque "
                                       + ", ".join(missing) + ".")
    assert days is not None and data.amount_excl_vat is not None and data.daily_rate is not None
    r = rules.late_penalty(data.amount_excl_vat, data.daily_rate, days)
    penalty, uncapped, cap = Decimal(r.value), Decimal(r.details["uncapped"]), Decimal(r.details["cap"])
    capped = bool(r.details["capped"])
    formula = (f"{_fmt_money(data.amount_excl_vat)} × {data.daily_rate} × {days} jour{'s' if days > 1 else ''}"
               f" = {_fmt_money(uncapped)} TND ; plafond 5 % = {_fmt_money(cap)} TND")
    message = (f"Pénalité pour {days} jour{'s' if days > 1 else ''} de retard projeté : {_fmt_money(penalty)} TND"
               + (" (plafonnée à 5 %)." if capped else "."))
    return PenaltyExposure(days=days, penalty=penalty, uncapped=uncapped, cap=cap, capped=capped, formula=formula,
                           rule_id=r.rule_id, message=message)


def analyse(data: AnalysisInput, *, delivered: bool = False) -> ExecutionAnalysis:
    progress = _check_pct(data.physical_progress, "Quel est l'avancement physique réel du marché ?")
    assert progress is not None
    financial = _check_pct(data.financial_progress, "Quel pourcentage du montant a été payé ?")
    messages: list[str] = []
    flags: list[str] = []
    suspended = 0
    end: date | None = None
    as_of = data.as_of
    duration = data.duration_days
    if data.start is not None and duration is not None:
        as_of = as_of or get_settings().today()
        end_rule = rules.add_days(data.start, duration, "calendar", data.suspensions)
        end = end_rule.value
        flags += [f for f in end_rule.flags if f.startswith("suspension")]
        suspended = _suspended_in(data.start, as_of, data.suspensions)
        elapsed = max(0, (as_of - data.start).days - suspended)
        time = Fraction(elapsed, duration) * HUNDRED
        time_source = "dates"
        if data.time_consumed is not None:
            messages.append("Le délai consommé est calculé à partir des dates contractuelles, pas du pourcentage saisi.")
    elif data.time_consumed is not None:
        time = _check_pct(data.time_consumed, "Quel pourcentage du délai contractuel est écoulé ?")
        assert time is not None
        time_source = "typed"
    else:
        raise AnalysisRejected("Quel pourcentage du délai contractuel est écoulé ? (ou la date de début, "
                               "la durée contractuelle et la date du jour)")

    gap = time - progress
    finished = progress >= HUNDRED
    index = None
    if time == 0:
        messages.append("Aucun délai écoulé : l'indice d'avancement n'est pas calculable.")
    else:
        index = progress / time

    total = overrun = proj_days = None
    proj_end = None
    proj_delay: int | None = None
    if finished:
        messages.append("Prestation réalisée à 100 % : pas de projection.")
        proj_delay = 0 if time <= HUNDRED else None
    elif progress == 0:
        if time > 0:
            messages.append("Aucun avancement : pas d'extrapolation possible.")
    elif time > 0:
        total = time / progress * HUNDRED
        overrun = total - HUNDRED
        if duration is not None:
            proj_days = Fraction(duration) * time / progress
            proj_delay = max(0, floor(proj_days - duration))
            if data.start is not None:
                proj_end = rules.add_days(data.start, floor(proj_days), "calendar", data.suspensions).value
    else:
        proj_delay = 0

    late = time >= HUNDRED and not finished
    days_past = None
    if end is not None and as_of is not None:
        days_past = max(0, (as_of - end).days)
    elif time > HUNDRED and duration is not None:
        days_past = floor((time - HUNDRED) / HUNDRED * duration)
    if late:
        flags.append("contractual_late")
        messages.append("Délai contractuel dépassé : le retard court depuis la fin contractuelle.")
    if finished and time > HUNDRED:  # delivered after the end: the delay already happened
        proj_delay = days_past

    exposure_days = proj_delay if proj_delay is not None else (days_past if late else None)
    reason = None
    if exposure_days is None:
        reason = "durée contractuelle" if duration is None else "avancement physique non nul"
    exposure = _exposure(exposure_days, data, reason)

    fgap = signal = None
    if financial is not None:
        diff = financial - progress
        fgap = _pct(diff)
        tol = Fraction(str(PAYMENT_GAP_TOLERANCE))
        signal = "over_payment" if diff > tol else "under_payment" if diff < -tol else "aligned"

    status, rule = _status(progress, time)
    return ExecutionAnalysis(
        as_of=as_of, physical_progress=_pct(progress), financial_progress=None if financial is None else _pct(financial),
        time_consumed=_pct(time), time_source=time_source, gap_points=_pct(gap),
        progress_index=None if index is None else _dec(index, "0.01"),
        projected_total_pct=None if total is None else _pct(total),
        projected_overrun_pct=None if overrun is None else _pct(overrun),
        contractual_duration_days=duration, contractual_end=end,
        projected_duration_days=None if proj_days is None else _dec(proj_days, "0.1"), projected_end=proj_end,
        projected_delay_days=proj_delay, contractual_late=late, days_past_end=days_past, suspended_days=suspended,
        exposure=exposure, financial_gap_points=fgap, payment_signal=signal, status=status,
        status_label=STATUS_LABEL_FR[status], status_rule=rule,
        recommendations=_recommendations(status, late, signal, finished, delivered, proj_delay),
        messages=messages, flags=flags,
    )


def analyse_contract(ref: str, as_of: date | None = None) -> ExecutionAnalysis:
    from modules.proc_execution import service
    c = next((c for c in service.list_contracts() if c.ref == ref), None)
    if c is None:
        raise ContractNotFound("Marché introuvable.")
    if c.start is None or c.physical_progress is None:
        raise AnalysisRejected("Ce marché n'a pas de date de début ou d'avancement déclaré : quels sont-ils ?")
    day = as_of or get_settings().today()
    at = min(day, c.delivered) if c.delivered is not None else day
    paid = c.paid(day)
    progress = Decimal("100") if c.delivered is not None and c.delivered <= day else c.physical_progress
    result = analyse(AnalysisInput(
        physical_progress=progress, financial_progress=(paid / c.amount_excl_vat * 100),
        start=c.start, duration_days=(c.due - c.start).days, as_of=at, suspensions=c.suspensions,
        amount_excl_vat=c.amount_excl_vat, daily_rate=c.daily_rate), delivered=c.delivered is not None)
    return result.model_copy(update={"contract_ref": c.ref, "label": SAMPLE_LABEL,
                                     "flags": [*result.flags, "sample_data"]})
