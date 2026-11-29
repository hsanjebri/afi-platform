"""The formal notice kind of the trust gate (#165): fields, audit, and the Word document built by code."""
from datetime import timedelta

import pytest

from modules.proc_drafts import contract as drafts
from modules.proc_drafts import documents, service, synthesis
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, REQUIRED_FIELDS, Actor, DraftCalculation, DraftRejected, fingerprint,
)
from modules.proc_drafts.documents import BANNER_PENDING, BLANK, build_docx, docx_text
from modules.proc_drafts.tests.formal_notice_helpers import NOW, UNCOMPUTABLE_EXPOSURE, notice_draft, notice_fields
from modules.proc_drafts.tests.test_service import OFFICER, make, s, trail  # noqa: F401  (fixtures)

KIND = "formal_notice"


def create(store, **over):
    return service.create_draft(KIND, "contract:S-05:2026-11-28:abc", "Mise en demeure S-05", notice_fields(**over),
                                created_by="u-officer", now=NOW, store=store,
                                calculation=DraftCalculation(name="execution_analysis", version="1",
                                                             inputs={"contract": "S-05"}, output={"status": "critical"}))


def text_of(**over) -> str:
    return docx_text(build_docx(notice_draft(**over)))


def test_formal_notice_is_a_draft_kind_with_wording_fields_only():
    assert KIND in DRAFT_KINDS
    assert EDITABLE_FIELDS[KIND] == {"recipient", "supplier", "subject", "extra_paragraph"}
    assert not EDITABLE_FIELDS[KIND] & REQUIRED_FIELDS[KIND]
    assert set(notice_fields()) == REQUIRED_FIELDS[KIND] | EDITABLE_FIELDS[KIND]


@pytest.mark.parametrize("field", sorted(REQUIRED_FIELDS[KIND]))
def test_missing_required_field_is_refused(s, field):  # noqa: F811
    fields = notice_fields()
    del fields[field]
    with pytest.raises(DraftRejected, match=field):
        service.create_draft(KIND, "contract:S-05:x", "t", fields, now=NOW, store=s)


@pytest.mark.parametrize("field", ["gap_points", "exposure", "projected_delay_days", "recommended"])
def test_computed_fields_refused_on_edit(s, field):  # noqa: F811
    d = create(s)
    with pytest.raises(DraftRejected, match="calculés"):
        service.edit_draft(d.id, {field: "0"}, OFFICER, now=NOW, store=s)
    assert service.get_draft(d.id, store=s).draft.version == 1
    edited = service.edit_draft(d.id, {"subject": "Mise en demeure, marché S-05 (v2)"}, OFFICER,
                                now=NOW + timedelta(minutes=1), store=s)
    assert edited.version == 2 and edited.fields["subject"].endswith("(v2)")
    assert edited.fields["gap_points"] == "25.0"


def test_creation_writes_one_audit_entry_and_stays_pending(s, trail):  # noqa: F811
    d = create(s)
    assert (d.kind, d.status, d.label, d.version) == (KIND, "pending", "projet à valider", 1)
    assert [e.action for e in trail] == ["proc_drafts.draft_created"]
    again = create(s)
    assert again.id == d.id
    assert [e.action for e in trail] == ["proc_drafts.draft_created"]   # the duplicate is not audited
    assert len(service.list_drafts(store=s)) == 1


def test_docx_banner_twice_and_nothing_sent():
    text = text_of()
    assert text.count(BANNER_PENDING) == 2
    assert "Rassed n'envoie rien" in text


@pytest.mark.parametrize("over", [{}, {"extra_paragraph": "Merci de répondre."}, {"recommended": False},
                                  {"exposure": UNCOMPUTABLE_EXPOSURE, "projected_delay_days": None}])
def test_docx_never_announces_a_deduction(over):
    text = text_of(**over)
    for phrase in ("sera retenu", "est retenu", "retenue sera"):
        assert phrase not in text
    if over.get("exposure") is None:
        assert "n'opère aucune retenue" in text


def test_docx_uncomputable_exposure_is_not_zero():
    text = text_of(exposure=UNCOMPUTABLE_EXPOSURE, projected_delay_days=None, projected_end=None)
    assert "non calculable" in text
    assert "0,000 TND" not in text and "0.000" not in text


def test_docx_capped_exposure_shows_cap():
    text = text_of()
    assert "4 750,000" in text
    assert "plafonnée" in text
    assert "116 jours" in text


def test_docx_uncapped_exposure_is_not_labelled_capped():
    exposure = {**notice_fields()["exposure"], "penalty": "1520.000", "capped": False, "days": 2,
                "formula": "760 000,000 × 1/1000 × 2 jours"}
    text = text_of(exposure=exposure, projected_delay_days=2)
    assert "1 520,000" in text
    assert "(plafonnée à 5 %)" not in text


def test_docx_labels_simulated_and_contractual_basis_no_article():
    text = text_of()
    assert "simulé" in text and "contractuel" in text
    assert "article" not in text.lower()
    assert "interne" in text.lower()


def test_docx_response_delay_is_a_blank_never_a_number():
    text = text_of()
    assert f"dans un délai de {BLANK} jours" in text


def test_docx_recommended_vs_requested_wording():
    yes, no = text_of(recommended=True), text_of(recommended=False)
    assert documents.FORMAL_NOTICE_RECOMMENDED in yes and documents.FORMAL_NOTICE_REQUESTED not in yes
    assert documents.FORMAL_NOTICE_REQUESTED in no and documents.FORMAL_NOTICE_RECOMMENDED not in no


def test_docx_facts_and_labelled_recommendations():
    text = text_of(contractual_late=True, days_past_end=18)
    for expected in ("28/11/2026", "65,0 %", "40,0 %", "25,0 points", "critique", "31/01/2027", "04/06/2027",
                     "dépassée de 18 jours"):
        assert expected in text
    assert text.count("(recommandation)") == 2


def test_docx_same_draft_same_bytes():
    assert build_docx(notice_draft()) == build_docx(notice_draft())


def test_fingerprint_contract_delegate_matches_synthesis():
    facts = {"a": 1, "b": ["x", {"c": None}]}
    assert fingerprint(facts) == synthesis.fingerprint(facts) == drafts.fingerprint(facts)
    assert fingerprint({**facts, "a": 2}) != fingerprint(facts)
    assert len(fingerprint(facts)) == 12


def test_formal_notice_is_readable_by_every_draft_reader():
    assert all(drafts.may_read(KIND, [role]) for role in ("finance", "technical", "procurement_officer"))


def test_renderer_makes_no_model_call_and_computes_no_penalty():
    from pathlib import Path
    source = Path(documents.__file__).read_text(encoding="utf-8")
    assert "inference" not in source and "late_penalty" not in source


def test_docx_contractual_end_not_passed_is_explicit():
    text = text_of(contractual_late=False, days_past_end=0)
    assert "non dépassée" in text
