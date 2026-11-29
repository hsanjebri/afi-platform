"""The Director General synthesis draft: critical lots ranked by risk, J120, blocking step, active alerts and the
recommended actions, all filled by code from the `proc_or` and `proc_contracts` contracts.

The selection and the order follow the briefing's rule (same threshold, same cap, same sort), reimplemented through
contracts so that the figures of the synthesis equal the figures the briefing and the dashboard show. Risks are
simulated by the platform: every figure is labelled as such. The only way to create this draft is the contract
function; nothing here is sent, and no wording is left to be completed by anything but code.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from kernel import clock
from modules.proc_drafts import service
from modules.proc_drafts.contract import Draft, DraftCalculation, DraftRejected
from modules.proc_or import contract as or_contract

if TYPE_CHECKING:
    from modules.proc_or.contract import ORSettings

OR_SETTINGS: ORSettings | None = None   # passed to every proc_or call; tests lower `n_runs`
CRITICAL_THRESHOLD = or_contract.CRITICAL_THRESHOLD   # the one rule, from proc_or; default of `save_all` too
MAX_LINES = 10                          # critical lots listed (the briefing's cap)
MAX_UNCOMPUTED = 10                     # non-computable lot labels listed
MAX_ALERTS = 10                         # alerts listed
URGENT_LEVELS = frozenset({"escalation", "overdue"})   # the dashboard's urgent levels
UNAVAILABLE = "Les données des marchés sont indisponibles : synthèse non préparée."
RECOMMENDATIONS_NOT_COMPUTED = "Recommandations non calculées."
RECOMMENDATION_LABEL = "recommandation"

# French copies of the briefing's step and milestone labels (pinned equal by a test across modules)
STEP_FR = {
    "tuneps_insertion": "insertion sur TUNEPS",
    "opening": "ouverture des offres",
    "sent_for_evaluation": "envoi pour évaluation",
    "evaluation_report": "évaluation des offres",
    "commission_submission": "passage en commission",
    "commission_file_complete": "dossier complet reçu par la commission",
    "board_date": "conseil d'administration",
    "signature_date": "signature",
}
STEP_UNDETERMINED_FR = "étape non déterminée"
MILESTONE_FR = {
    "j60": "J60",
    "j120_minus_45": "J120 moins 45 jours",
    "j90": "J90",
    "j120": "J120",
    "control_commission_opinion": "avis de la commission de contrôle",
    "works_statement_acceptance": "acceptation du décompte provisoire (art. 101)",
    "supplies_services_acceptance": "réception des fournitures ou services livrés (art. 101)",
    "payment_refusal_notice": "notification d'un refus de paiement (art. 102)",
    "payment_order": "ordonnancement du paiement (art. 103)",
    "payment_by_accountant": "paiement par le comptable public (art. 103)",
    "final_settlement_submission": "établissement du décompte définitif (art. 104)",
    "final_settlement_review": "examen du décompte définitif par la commission (art. 104)",
}
RULE_KIND_FR = {"legal": "légal", "contractual": "contractuel", "internal": "interne",
                "recommendation": "recommandation"}
# Every flag the alert code of proc_contracts and the proc_rules results it uses can emit. A status flag says nothing
# more than the rule status already shown, so it adds no words. A flag missing here is shown as « qualification : … ».
ALERT_FLAG_FR: dict[str, str] = {
    "active": "",
    "inactive": "",
    "to_confirm": "règle à confirmer",
    "complete_file_not_validated": "dossier complet non validé",
    "trigger_is_commission_submission": "compté depuis le dépôt en commission",
    "trigger_is_complete_file": "compté depuis la réception du dossier complet",
    "validity_to_confirm_per_tender": "validité des offres à confirmer pour chaque appel d'offres",
    "escalation_after_days_assumed": "délai d'escalade supposé",
    "citation_missing": "citation juridique manquante",
    "legal_reading_pending": "lecture juridique en attente",
    "legal_reading:period": "lecture juridique : délai",
    "legal_reading:ceiling": "lecture juridique : plafond",
    "day_type_unspecified": "type de jours non précisé",
    "holidays_to_confirm": "jours fériés à confirmer",
    "estimated_holiday_in_window": "jour férié estimé dans la période",
    "deadline_on_closed_day": "échéance un jour non ouvré",
}
SAVE_STATUS_FR = {
    "already_safe": "déjà sous le seuil : aucune action",
    "cannot_save": "aucune option suffisante",
    "expired": "offres expirées : aucune action possible",
    "not_open": "lot non ouvert : aucune action",
    "missing_dates": "dates manquantes : risque non calculable, aucune action",
}


def _label(n: int, lot_id: str) -> str:
    return f"AO {n}" + (f", lot {lot_id.split('.', 1)[1]}" if "." in lot_id else "")


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _lot_sort_key(lot_id: str) -> tuple[int, int]:
    head, _, tail = lot_id.partition(".")
    return (int(head) if head.isdigit() else 0, int(tail) if tail.isdigit() else 0)


def _open_lots(or_contract, tenders, as_of: date | None = None) -> list[tuple[str, int, Any, str | None]]:
    """(lot id, tender n, LotRisk or None, blocking step) for every open lot, from one `proc_or` call per chunk of
    at most MAX_LOTS_PER_CALL lots, in the briefing's order. A None risk marks a lot whose risk cannot be computed:
    a failing lot, or a failing chunk, affects only the lots it holds. All chunks share one portfolio and one date."""
    tender_of: dict[str, int] = {}
    for lot in tenders:
        if lot.status in or_contract.OPEN_STATUSES:
            tender_of.setdefault(lot.id, lot.n)
    ids = sorted(tender_of, key=or_contract.lot_sort_key)
    opened: list[tuple[str, int, Any, str | None]] = []
    for start in range(0, len(ids), or_contract.MAX_LOTS_PER_CALL):
        chunk = ids[start:start + or_contract.MAX_LOTS_PER_CALL]
        answered: dict[str, Any] = {}
        try:
            batch = or_contract.lot_risks_and_steps(chunk, OR_SETTINGS, lots=tenders, as_of=as_of)
            answered = {x.lot_id: x for x in batch.lots}
            if as_of is None:
                as_of = batch.run_info.as_of
        except Exception:
            pass                       # the chunk's lots are non-computable; no retry
        for lot_id in chunk:
            found = answered.get(lot_id)
            if found is not None and found.risk.risk is not None:
                path = found.critical_path
                step = path.remaining_bottleneck_step if path is not None and path.remaining_bottleneck_step else None
                opened.append((lot_id, tender_of[lot_id], found.risk, step or found.risk.current_step or None))
            else:
                opened.append((lot_id, tender_of[lot_id], None, None))
    return opened


def _is_critical(risk) -> bool:
    return or_contract.is_critical(risk, CRITICAL_THRESHOLD)


def _step_text(step: str | None) -> str:
    return STEP_FR.get(step, step.replace("_", " ")) if step else STEP_UNDETERMINED_FR


def _qualifications(flags: list[str]) -> list[str]:
    words = []
    for flag in flags:
        text = ALERT_FLAG_FR.get(flag, f"qualification : {flag}")
        if text and text not in words:
            words.append(text)
    return words


def _alert_entry(alert) -> dict[str, Any]:
    legal = alert.legal_reference
    kind = RULE_KIND_FR.get(alert.kind, alert.kind)
    to_confirm = alert.rule_status == "to_confirm"
    return {
        "lot": alert.lot_label,
        "milestone": MILESTONE_FR.get(alert.milestone, alert.milestone),
        "due": alert.due.isoformat(),
        "days_left": alert.days_left,
        "level": alert.level,
        "kind_label": kind + (" (à confirmer)" if to_confirm else ""),
        "to_confirm": to_confirm,
        "message": alert.message,
        "qualifications": _qualifications(list(alert.flags)),
        "article": None if legal is None else legal.article,
        "version": None if legal is None else legal.version,
    }


def _recommendation(result, lot: str) -> dict[str, Any]:
    entry: dict[str, Any] = {"lot": lot, "status": result.status, "label": RECOMMENDATION_LABEL, "text": "",
                             "risk_display": None, "alternatives": []}
    if result.status == "saved" and result.options:
        option = result.options[0]
        entry["text"] = " ; ".join(a.description for a in option.actions)
        entry["risk_display"] = f"risque après les actions : {option.risk_display}"
    elif result.status == "cannot_save":
        entry["text"] = SAVE_STATUS_FR["cannot_save"]
        if result.options:
            entry["risk_display"] = f"risque après le meilleur essai : {result.options[0].risk_display}"
        entry["alternatives"] = list(result.alternatives)
    else:
        entry["text"] = SAVE_STATUS_FR.get(result.status, result.status)
    return entry


def build_fields(as_of: date) -> dict[str, Any]:
    """Every field of the draft, from the contracts. Raises DraftRejected when the tender data is unavailable."""
    from modules.proc_contracts import contract as contracts
    from modules.proc_or import contract as or_contract
    try:
        tenders = contracts.list_tenders()
    except Exception:
        raise DraftRejected(UNAVAILABLE) from None
    opened = _open_lots(or_contract, tenders, as_of)
    open_total = len(opened)
    step_of = {lot_id: step for lot_id, _, risk, step in opened if risk is not None}
    computed = [risk for _, _, risk, _ in opened if risk is not None]
    uncomputed = sorted(((lot_id, n) for lot_id, n, risk, _ in opened if risk is None),
                        key=lambda item: or_contract.lot_sort_key(item[0]))
    critical = or_contract.rank_critical(computed, CRITICAL_THRESHOLD)
    shown = critical[:MAX_LINES]
    listed = [{"lot_id": r.lot_id, "lot": _label(r.n, r.lot_id), "risk_display": r.risk_display,
               "simulated": r.simulated, "expired": "expired" in r.flags, "j120": _iso(r.j120),
               "days_left": r.days_left, "step": _step_text(step_of.get(r.lot_id))} for r in shown]
    try:
        alerts = contracts.list_alerts(as_of)
    except Exception:
        raise DraftRejected(UNAVAILABLE) from None
    recommendations: list[dict[str, Any]] = []
    note = ""
    if shown:
        try:
            saved = {s.lot_id: s for s in or_contract.save_all(CRITICAL_THRESHOLD, OR_SETTINGS, as_of=as_of)}
            recommendations = [_recommendation(saved[r.lot_id], _label(r.n, r.lot_id))
                               for r in shown if r.lot_id in saved]
        except Exception:
            note = RECOMMENDATIONS_NOT_COMPUTED
    return {
        "as_of": as_of.isoformat(),
        "open_lots": open_total,
        "critical_total": len(critical),
        "critical": listed,
        "not_listed": len(critical) - len(listed),
        "uncomputed_total": len(uncomputed),
        "uncomputed": [_label(n, lot_id) for lot_id, n in uncomputed[:MAX_UNCOMPUTED]],
        "alerts_total": len(alerts),
        "alerts_urgent": sum(1 for a in alerts if a.level in URGENT_LEVELS),
        "alerts": [_alert_entry(a) for a in alerts[:MAX_ALERTS]],
        "recommendations": recommendations,
        "recommendations_note": note,
        "observations": "",
    }


def fingerprint(fields: dict[str, Any]) -> str:
    """First 12 hex characters of the SHA-256 of the canonical JSON of the fields."""
    canonical = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def dg_synthesis(created_by: str = "system", now: datetime | None = None, store=None) -> Draft:
    from modules.proc_or import contract as or_contract
    at = service._now(now)
    as_of = clock.tunis_date(at)   # the facts date: the Africa/Tunis day of `now`, not the server's
    fields = build_fields(as_of)
    settings = OR_SETTINGS or or_contract.ORSettings()
    calculation = DraftCalculation(
        name="dg_synthesis", version="1",
        inputs={"as_of": as_of.isoformat(), "threshold": CRITICAL_THRESHOLD, "max_lines": MAX_LINES,
                "n_runs": settings.n_runs, "seed": settings.seed},
        output={"open_lots": fields["open_lots"], "critical_total": fields["critical_total"],
                "alerts_total": fields["alerts_total"]})
    target = f"portfolio:{as_of.isoformat()}:{fingerprint(fields)}"
    title = f"Synthèse pour la Direction générale du {as_of.strftime('%d/%m/%Y')} (risques simulés)"
    draft = service.create_draft("dg_synthesis", target, title, fields, created_by=created_by,
                                 calculation=calculation, now=at, store=store)
    # a creation that committed but whose audit write failed must be repaired on the next click: the dedupe key
    # makes this call a no-op when the entry exists
    first = draft.model_copy(update={"version": 1, "status": "pending"})
    service._audit(first, "created", draft.created_by, "system" if draft.created_by == "system" else "user",
                   draft.created_at)
    return draft
