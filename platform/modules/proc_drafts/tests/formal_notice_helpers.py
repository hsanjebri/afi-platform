"""Shared fixtures for the formal-notice tests (#165): the fields code fills, as proc_execution builds them."""
from datetime import UTC, datetime

from modules.proc_drafts.contract import Draft

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)

CAPPED_EXPOSURE = {"days": 116, "penalty": "4750.000", "uncapped": "6106.667", "cap": "4750.000", "capped": True,
                   "formula": "95 000,000 × 1/600 × 116 jours = 18 366,667 TND ; plafond 5 % = 4 750,000 TND",
                   "rule_id": "late_penalty", "missing": [],
                   "message": "Pénalité pour 116 jours de retard projeté : 4 750,000 TND (plafonnée à 5 %)."}
UNCOMPUTABLE_EXPOSURE = {"days": None, "penalty": None, "uncapped": None, "cap": None, "capped": None,
                         "formula": None, "rule_id": "late_penalty", "missing": ["taux journalier de pénalité"],
                         "message": "Pénalité plafonnée à 5 % du montant, montant non calculable : il manque "
                                    "taux journalier de pénalité."}
RECOMMENDATIONS = [
    {"code": "recovery_schedule", "text": "Demander au titulaire un planning de rattrapage daté.",
     "label": "recommandation"},
    {"code": "formal_notice", "text": "Préparer un projet de mise en demeure, à valider par une personne avant "
                                      "tout envoi.", "label": "recommandation"},
]


def notice_fields(**over) -> dict:
    fields = {
        "contract_ref": "S-05", "tender_label": "AO exemple 5", "as_of": "2026-11-28",
        "time_consumed": "65.0", "physical_progress": "40.0", "gap_points": "25.0", "status": "critical",
        "status_label": "critique", "status_rule": "écart de plus de 25 points (25,1 points)",
        "threshold_kind": "interne", "threshold_note": "Seuils internes, à valider par l'AFI : ils ne sont pas une "
                                                      "règle légale.",
        "projected_delay_days": 116, "projected_end": "2027-06-04", "contractual_end": "2027-01-31",
        "contractual_late": False, "days_past_end": 0, "exposure": dict(CAPPED_EXPOSURE),
        "recommendations": [dict(r) for r in RECOMMENDATIONS], "recommended": True,
        "source": "Analyse d'exécution (#159), données d'exemple", "sample": True,
        "recipient": "Service des marchés", "supplier": "Titulaire du marché S-05",
        "subject": "Mise en demeure, marché S-05", "extra_paragraph": "",
    }
    fields.update(over)
    return fields


def notice_draft(**over) -> Draft:
    return Draft(id=11, kind="formal_notice", target="contract:S-05:2026-11-28:abc", title="Mise en demeure S-05",
                 fields=notice_fields(**over), created_by="u-officer", created_at=NOW)
