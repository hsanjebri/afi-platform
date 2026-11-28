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
