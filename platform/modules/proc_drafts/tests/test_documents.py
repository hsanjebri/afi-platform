"""Word documents built by code (#50): the banner, the wording per case, and the same bytes for the same draft."""
from datetime import UTC, datetime

import pytest

from modules.proc_drafts import documents
from modules.proc_drafts.contract import Draft
from modules.proc_drafts.tests.test_service import reminder_fields

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)


def reminder(**over) -> Draft:
    return Draft(id=3, kind="reminder_letter", target="alert:1", title="Relance AO 12",
                 fields=reminder_fields(**over), created_by="system", created_at=NOW)


def penalty(**over) -> Draft:
    fields = {"contract_ref": "S-01", "tender_label": "AO 4", "due": "2026-06-30", "delivered": "2026-07-20",
              "days_late": 20, "amount_excl_vat": 1200000, "daily_rate": "1/1000", "penalty": 24000,
              "cap": 60000, "capped": False, "formula": "1 200 000 × 1/1000 × 20 jours",
              "source": "CCAP du marché, article pénalités (exemple)", "sample": True,
              "recipient": "Service des marchés", "supplier": "Titulaire S-01", "subject": "Pénalités de retard",
              "extra_paragraph": ""}
    fields.update(over)
    return Draft(id=9, kind="penalty_letter", target="contract:S-01", title="Pénalités S-01", fields=fields,
                 created_by="system", created_at=NOW)


def text_of(draft: Draft) -> str:
    return documents.docx_text(documents.build_docx(draft))


def test_pending_draft_carries_the_banner_twice():
    text = text_of(reminder())
    assert text.count(documents.BANNER_PENDING) == 2
    assert "projet à valider" in text


def test_validated_draft_says_who_and_that_a_person_sends_it():
    d = reminder().model_copy(update={"status": "validated", "decided_by": "Directeur général",
                                      "decided_at": NOW})
    text = text_of(d)
    assert documents.BANNER_PENDING not in text
    assert "Validé par Directeur général le 28/11/2026 08:00" in text
    assert "à signer et envoyer par une personne" in text


def test_discarded_draft_is_marked():
    assert "PROJET ÉCARTÉ" in text_of(reminder().model_copy(update={"status": "discarded"}))


@pytest.mark.parametrize(("days", "expected"), [
    (7, "arrive à échéance le 05/12/2026, dans 7 jours"),
    (1, "dans 1 jour."),
    (0, "arrive à échéance aujourd'hui, le 05/12/2026"),
    (-1, "est dépassée depuis le 05/12/2026 (1 jour)"),
    (-12, "(12 jours)"),
])
def test_reminder_timing_wording(days, expected):
    assert expected in text_of(reminder(days_left=days))


def test_reminder_rule_legal_reference_and_extra_paragraph():
    text = text_of(reminder(legal_reference="art. 66, décret 2014-1039 consolidé 2018",
                            extra_paragraph="Merci de confirmer la date de la commission."))
    assert "Règle appliquée : contractuel — Tracking sheet" in text
    assert "(art. 66, décret 2014-1039 consolidé 2018)" in text
    assert "Merci de confirmer la date de la commission." in text


def test_penalty_letter_table_and_sample_label():
    text = text_of(penalty())
    assert "20 jours de retard" in text and "30/06/2026" in text and "20/07/2026" in text
    assert "1 200 000,000 TND" in text and "24 000,000 TND" in text
    assert "(plafonnée)" not in text
    assert "Données d'exécution d'exemple (simulé)" in text
    assert "Titulaire S-01" in text


def test_penalty_letter_shows_paid_and_remaining_when_given():
    assert "Reste à payer" not in text_of(penalty())  # older drafts without payments still build
    text = text_of(penalty(paid="1080000", remaining_to_pay="120000", beyond_remaining="0"))
    assert "Déjà payé" in text and "1 080 000,000 TND" in text and "120 000,000 TND" in text


def test_capped_penalty_is_marked():
    assert "60 000,000 TND (plafonnée)" in text_of(penalty(penalty=60000, capped=True))


def test_same_draft_same_bytes_and_file_names():
    assert documents.build_docx(reminder()) == documents.build_docx(reminder())
    assert documents.file_name(reminder()) == "reminder_letter-3-v1-projet.docx"
    validated = penalty().model_copy(update={"status": "validated", "version": 2})
    assert documents.file_name(validated) == "penalty_letter-9-v2-valide.docx"


WEEKLY_SECTIONS = ("Offres qui expirent cette semaine", "Offres expirées la semaine passée",
                   "Lots critiques (risque simulé : simulé)", "Séances de la semaine (calendrier supposé, simulé)",
                   "Pénalités et budget (contrats d'exemple, simulé)", "Observations")


def weekly(**over) -> Draft:
    fields = {"as_of": "2026-11-27", "week_start": "2026-11-23", "week_end": "2026-11-29", "iso_week": "2026-W48",
              "expiring_this_week": [{"lot_id": "5.1", "lot": "AO 5, lot 1", "j120": "2026-11-25"}],
              "expiring_total": 12,
              "expired_last_week": [], "expired_last_week_total": 0,
              "critical_total": 1, "critical": [{"lot": "AO 9", "risk_display": "62 %", "expired": False,
                                                 "j120": "2026-12-01", "step": "passage en commission"}],
              "alerts_total": 3, "alerts_urgent": 1,
              "sessions_this_week": [{"kind": "commission", "date": "2026-11-24", "used": 5, "capacity": 5,
                                      "full": True}],
              "committee_load_status": "computed", "uncomputed_total": 0, "uncomputed": [],
              "penalty_contracts": 7, "penalty_late_contracts": 3, "penalty_capped_contracts": 1,
              "penalty_not_computable": 2,
              "committed_total": "5085000", "paid_total": "3332000", "budget_undated": 0,
              "sample_label": "simulé", "simulated_label": "simulé", "observations": ""}
    fields.update(over)
    return Draft(id=11, kind="weekly_brief", target="weekly:2026-11-23:abc", title="Note du lundi", fields=fields,
                 created_by="system", created_at=NOW)


def test_weekly_brief_renders_every_section_and_blanks():
    text = text_of(weekly())
    for title in WEEKLY_SECTIONS:
        assert title in text
    assert text.count(documents.BANNER_PENDING) == 2
    assert "Semaine 2026-W48 : du 23/11/2026 au 29/11/2026" in text
    assert "AO 5, lot 1" in text and "25/11/2026" in text and "+ 11 autres" in text     # 12 expiring, 1 shown
    assert "Aucune offre n'a expiré la semaine passée." in text
    assert "commission le 24/11/2026 : 5 dossier(s) pour une capacité de 5 — complète" in text
    assert all(documents._money(value) in text for value in ("5085000", "3332000"))
    blank = text_of(weekly(committed_total=None, paid_total=None, budget_undated=None,
                           committee_load_status="unavailable", sessions_this_week=[], expiring_this_week=[],
                           expiring_total=0, critical=[], critical_total=None))
    assert "Engagé : —" in blank
    assert "Charge des séances non calculée." in blank and "Aucune offre n'expire cette semaine." in blank
    assert "Aucun lot critique." not in blank


def test_weekly_brief_document_is_deterministic_and_shows_observations():
    assert documents.build_docx(weekly()) == documents.build_docx(weekly())
    assert "À suivre lundi." in text_of(weekly(observations="À suivre lundi."))


NO_CRITICAL = "Aucun lot critique."
UNCOMPUTED = "Risque non calculable (données manquantes)"


def test_no_critical_lot_only_when_all_risks_computed():
    def case(critical_total, uncomputed_total):
        return text_of(weekly(critical=[], critical_total=critical_total, uncomputed_total=uncomputed_total,
                              uncomputed=["AO 1, lot 1"] * (uncomputed_total or 0)))
    assert NO_CRITICAL in case(0, 0)
    assert NO_CRITICAL not in case(0, 1)
    assert NO_CRITICAL not in case(0, 3)
    assert NO_CRITICAL not in case(None, 0)


def test_uncomputed_count_is_written():
    text = text_of(weekly(critical=[], critical_total=0, uncomputed_total=3,
                          uncomputed=["AO 4, lot 1", "AO 4, lot 2"]))
    assert f"{UNCOMPUTED} : AO 4, lot 1, AO 4, lot 2 + 1 autre" in text
    assert UNCOMPUTED not in text_of(weekly())


def test_missing_uncomputed_key_writes_dash():
    fields = weekly(critical=[], critical_total=0).fields
    del fields["uncomputed_total"], fields["uncomputed"]
    text = text_of(Draft(id=11, kind="weekly_brief", target="weekly:2026-11-23:abc", title="Note du lundi",
                         fields=fields, created_by="system", created_at=NOW))
    assert f"{UNCOMPUTED} : —" in text
    assert NO_CRITICAL not in text


def test_penalty_line_has_counts_and_no_money():
    text = text_of(weekly(penalty_total="9000.000"))
    line = ("Pénalités de retard (contrats d'exemple, simulé) : 3 contrat(s) en retard sur 7, dont 1 au plafond ; "
            "2 non calculable(s).")
    assert line in text
    assert "TND" not in line and "9000" not in text and documents._money("9000.000") not in text
    assert "Pénalités de retard (contrats d'exemple, simulé) : — contrat(s)" in text_of(
        weekly(penalty_late_contracts=None))
