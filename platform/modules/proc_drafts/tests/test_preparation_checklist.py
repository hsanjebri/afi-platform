"""The preparation checklist kind (#161) on the memory store: pending and labelled, computed fields refused, restricted
readers, and a Word document that dates nothing the catalogue does not hold."""
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from modules.audit import contract as audit
from modules.proc_drafts import documents, service
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, KIND_READERS, REQUIRED_FIELDS, SYNTHESIS_READER_ROLES, Actor, DraftRejected,
    may_read,
)

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
OFFICER = Actor(id="u-officer", name="Nom Affichable Fictif")
KIND = "preparation_checklist"


@pytest.fixture
def s():
    return MemoryDraftStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    written = []
    monkeypatch.setattr(audit, "record", lambda event: written.append(event) or event)
    return written


def steps():
    return [
        {"step": "publication", "due": None, "rule_id": "tender_publication_period", "label": "legal", "flags": ["to_confirm"],
         "reason_if_none": "no_uniform_period"},
        {"step": "commission_invitation", "due": "2026-12-17", "rule_id": "simplified_commission_invitation",
         "label": "legal", "flags": ["to_confirm"], "reason_if_none": None},
        {"step": "opening", "due": "2026-12-22", "rule_id": None, "label": "internal", "flags": [], "reason_if_none": None},
        {"step": "evaluation", "due": None, "rule_id": "evaluation_target", "label": "internal", "flags": ["inactive"],
         "reason_if_none": "inactive_until_afi_note"},
        {"step": "approval", "due": None, "rule_id": None, "label": "recommendation", "flags": [],
         "reason_if_none": "no_rule_in_catalogue"},
        {"step": "j120", "due": "2027-04-22", "rule_id": "offer_validity_j120", "label": "contractual",
         "flags": ["simulated"], "reason_if_none": None},
    ]


def fields(**over):
    base = {
        "object": "Acquisition de 50 ordinateurs", "nature": "supplies", "category": "it_telecom_studies_and_supplies",
        "estimated_ttc": "153456.789", "quantity": 50, "lots": None, "delivery_by": None,
        "planned_opening": "2026-12-22", "budget_line": None, "in_plan_declared": None,
        "plan_check": {"status": "not_found", "reason": "below_similarity"}, "procedure": "simplified",
        "committee": None, "steps": steps(),
        "documents": [{"doc": "avis_appel_offres", "title": "Avis d'appel d'offres", "article": None, "version": None,
                       "label": "recommendation", "flags": ["to_confirm"]}],
        "citations": [{"article": "50", "version": None, "label": "legal"}], "skipped": ["lots", "budget_line"],
        "as_of": "2026-11-28",
    }
    base.update(over)
    return base


def make(s, target="preparation:abc123", **over):
    return service.create_draft(KIND, target, "Préparation : 50 ordinateurs", fields(**over), created_by="u-officer",
                                now=NOW, store=s)


def text_of(draft):
    return documents.docx_text(documents.build_docx(draft))


def test_created_pending_with_label(s):
    d = make(s)
    assert (d.kind, d.status, d.label, d.version) == (KIND, "pending", "projet à valider", 1)
    assert KIND in DRAFT_KINDS and Decimal(d.fields["estimated_ttc"]) == Decimal("153456.789")
    assert "projet à valider" in text_of(d) and text_of(d).count(documents.BANNER_PENDING) == 2


def test_listed_by_kind(s):
    d = make(s)
    assert [x.id for x in service.list_drafts(kind=KIND, store=s)] == [d.id]
    assert service.list_drafts(kind="dg_synthesis", store=s) == []


def test_missing_required_field_refused(s):
    for name in REQUIRED_FIELDS[KIND]:
        broken = fields()
        del broken[name]
        with pytest.raises(DraftRejected):
            service.create_draft(KIND, f"preparation:{name}", "x", broken, created_by="u", now=NOW, store=s)


def test_edit_computed_field_refused(s):
    d = make(s)
    for name in ("estimated_ttc", "procedure", "steps", "committee", "planned_opening"):
        with pytest.raises(DraftRejected):
            service.edit_draft(d.id, {name: "1"}, OFFICER, now=NOW, store=s)
    assert service.get_draft(d.id, store=s).draft.fields["estimated_ttc"] == "153456.789"


def test_observations_editable(s):
    d = make(s)
    assert EDITABLE_FIELDS[KIND] == {"observations"}
    edited = service.edit_draft(d.id, {"observations": "À revoir avec le service financier."}, OFFICER, now=NOW, store=s)
    assert edited.version == 2 and "À revoir avec le service financier." in text_of(edited)
    assert edited.fields["estimated_ttc"] == "153456.789"


@pytest.mark.parametrize("role", ["finance", "technical", "evaluation_member", "legal_admin"])
def test_reader_roles_exclude_others(role):
    assert may_read(KIND, [role]) is False and may_read(KIND, []) is False
    assert KIND_READERS[KIND] == SYNTHESIS_READER_ROLES


@pytest.mark.parametrize("role", sorted(SYNTHESIS_READER_ROLES))
def test_reader_roles_include_the_three(role):
    assert may_read(KIND, [role]) is True


def test_document_has_label_and_no_invented_dates(s):
    text = text_of(make(s))
    assert "17/12/2026 (à confirmer)" in text                    # a date from a rule not confirmed yet says so
    assert "22/12/2026" in text and "22/04/2027" in text         # the other dates code computed
    assert "simulé" in text                                                              # the simulated J120
    lines = text.splitlines()
    for row in ("Publication", "Évaluation", "Approbation"):
        due = lines[lines.index(row) + 1]            # a table row is the step cell, then its due cell
        assert due.startswith("à confirmer (") and "/" not in due
    assert "aucun délai uniforme fixé par le texte" in text
    assert "règle interne inactive dans l'attente de la note de l'AFI" in text
    assert "aucune règle au catalogue" in text
    assert "Ce document ne lance, ne publie ni n'attribue aucun marché." in text
    assert "153 456,789 TND" in text.replace(" ", " ").replace(" ", " ")
    assert "Informations non renseignées : lots, budget_line" in text


def test_document_blanks_what_is_not_held(s):
    text = text_of(make(s, planned_opening=None, quantity=None))
    assert text.count(documents.BLANK) >= 4          # opening, quantity, lots, delivery, budget line


def test_same_target_returns_existing(s, trail):
    first = make(s)
    again = make(s, observations="autre")
    assert again.id == first.id and len(service.list_drafts(store=s)) == 1
    assert [e.action for e in trail] == ["proc_drafts.draft_created"]


def test_audit_never_holds_the_estimate(s, trail):
    make(s)
    assert "153456" not in repr([e.model_dump(mode="json") for e in trail])


def test_unknown_holidays_and_undetermined_procedure_are_shown(s):
    rows = steps()
    rows[1] = {**rows[1], "due": "2028-05-10", "flags": ["to_confirm", "holidays_unknown_for_year:2028"]}
    rows[2] = {**rows[2], "due": None, "reason_if_none": "procedure_to_confirm"}
    lines = text_of(make(s, steps=rows)).splitlines()
    assert "10/05/2028 (jours fériés de l'année non connus)" in lines
    assert lines[lines.index("Ouverture des plis") + 1] == "à confirmer (procédure à confirmer)"
