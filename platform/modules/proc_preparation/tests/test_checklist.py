"""The checklist draft: created only by an explicit call, only for a complete preparation, « projet à valider »."""
import io
from datetime import date
from decimal import Decimal

import pytest
from docx import Document

from modules.proc_drafts import contract as drafts
from modules.proc_preparation.contract import PreparationInput, create_checklist, prepare
from modules.proc_preparation.tests.preparation_helpers import ESTIMATE, ESTIMATE_PLAIN, JURY_FR, OPENING, full_input

AS_OF = date(2026, 11, 27)


@pytest.fixture(autouse=True)
def clean_store():
    drafts.reset_memory_store_for_tests()
    yield
    drafts.reset_memory_store_for_tests()


def make(req=None, *, by="u-officer"):
    return create_checklist(req or full_input(), created_by=by, as_of=AS_OF)


def test_incomplete_input_refused():
    with pytest.raises(ValueError, match="preparation_incomplete"):
        make(PreparationInput(question=JURY_FR))
    assert drafts.list_drafts(kind="preparation_checklist") == []


def test_input_with_a_date_that_breaks_a_rule_is_refused():
    with pytest.raises(ValueError, match="preparation_incomplete"):
        make(full_input(planned_opening=date(2026, 11, 26)))


def test_creates_pending_projet_a_valider():
    draft = make()
    assert draft.kind == "preparation_checklist" and draft.status == "pending"
    assert draft.label == "projet à valider" and draft.created_by == "u-officer" and draft.version == 1
    assert draft.title == "Préparation d'un marché de fournitures — 27/11/2026"
    assert "ordinateurs" not in draft.title and "153" not in draft.title        # no sentence of the person in the title


def test_listed_in_drafts_by_kind():
    draft = make()
    listed = drafts.list_drafts(kind="preparation_checklist")
    assert [d.id for d in listed] == [draft.id]
    assert drafts.list_drafts(kind="reminder_letter") == []


def test_same_preparation_returns_same_draft():
    first, second = make(), make()
    assert first.id == second.id and len(drafts.list_drafts(kind="preparation_checklist")) == 1


def test_another_person_or_nature_makes_another_draft():
    first = make()
    assert make(by="u-other").id != first.id
    assert make(full_input(nature="works")).id != first.id


def test_fields_match_prepared_answer():
    req = full_input()
    answer = prepare(req.model_copy(update={"language": "fr"}), as_of=AS_OF)
    f = make(req).fields
    assert Decimal(f["estimated_ttc"]) == ESTIMATE == answer.state.estimated_ttc and f["estimated_ttc"] == ESTIMATE_PLAIN
    assert [(s["step"], s["due"]) for s in f["steps"]] == [
        (s.step, s.due.isoformat() if s.due else None) for s in answer.steps]
    assert f["planned_opening"] == OPENING.isoformat() and f["delivery_by"] == "2027-03-15"
    assert [d["doc"] for d in f["documents"]] == [d.doc for d in answer.documents]
    assert f["procedure"] == answer.procedure == "simplified" and f["committee"] is None
    assert f["nature"] == "supplies" and f["category"] == "it_telecom_studies_and_supplies"
    assert f["quantity"] == 50 and f["lots"] == 1 and f["in_plan_declared"] is False and f["as_of"] == "2026-11-27"
    assert f["plan_check"]["status"] == answer.plan_check.status
    assert [c["article"] for c in f["citations"]] == [c.article for c in answer.citations]


def test_the_draft_is_written_in_french_whatever_the_screen_language():
    fr = make(full_input(language="ar")).fields
    assert fr["documents"][0]["title"] == "Avis d'appel d'offres"


def test_skipped_items_are_kept():
    f = make(full_input(budget_line=None, skipped=["budget_line"])).fields
    assert f["skipped"] == ["budget_line"] and f["budget_line"] is None


def test_the_word_document_says_nothing_is_launched():
    draft = make()
    name, data = drafts.render_document(draft.id)
    doc = Document(io.BytesIO(data))
    text = "\n".join([p.text for p in doc.sections[0].header.paragraphs] + [p.text for p in doc.paragraphs])
    assert "projet à valider" in text and "Ce document ne lance, ne publie ni n'attribue aucun marché." in text


def test_prepare_alone_creates_no_draft():
    prepare(full_input(), as_of=AS_OF)
    assert drafts.list_drafts(kind="preparation_checklist") == []


def test_the_audit_trail_holds_no_estimate(monkeypatch):
    from modules.audit import contract as audit
    written = []
    monkeypatch.setattr(audit, "record", lambda event: written.append(event) or event)
    make()
    assert written
    dump = " ".join(e.model_dump_json() for e in written)
    assert "153456" not in dump and "153 456" not in dump and "153 456" not in dump
