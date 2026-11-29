"""The annual plan check: what proc_contracts finds is shown as it is; a contradiction with the person's answer is said."""
import pytest

from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import PlanLineCheck
from modules.proc_preparation import service
from modules.proc_preparation.contract import prepare
from modules.proc_preparation.tests.preparation_helpers import full_input


NOT_GIVEN = dict(in_plan=None, skipped=["in_plan"])  # the person skipped the question


def plan_sentences(answer):
    return [s for s in answer.sentences if s.kind == "plan_check"]


@pytest.fixture
def fake_check(monkeypatch):
    def install(check: PlanLineCheck):
        monkeypatch.setattr(service.contracts, "find_plan_line", lambda *a, **k: check)
    return install


def test_computers_are_not_found_on_the_synthetic_plan():
    answer = prepare(full_input(**NOT_GIVEN))
    assert answer.plan_check.status == "not_found"
    [sentence] = plan_sentences(answer)
    assert sentence.label == "internal" and "aucune ligne" in sentence.text and sentence.flags == []


def test_the_estimate_is_only_compared_with_the_plan_not_stored():
    check = contracts.find_plan_line("Acquisition de 50 ordinateurs", "supplies", full_input().estimated_ttc)
    assert check.status == "not_found" and "153456" not in check.model_dump_json()


def test_plan_not_loaded_is_said_and_to_confirm(fake_check):
    fake_check(PlanLineCheck(status="plan_not_loaded", reason="plan_empty"))
    answer = prepare(full_input(**NOT_GIVEN))
    [sentence] = plan_sentences(answer)
    assert answer.plan_check.status == "plan_not_loaded"
    assert "pas chargé" in sentence.text and sentence.flags == ["to_confirm"]


def test_several_close_lines_are_left_to_a_person(fake_check):
    fake_check(PlanLineCheck(status="to_decide", reason="several_close_lines"))
    [sentence] = plan_sentences(prepare(full_input(**NOT_GIVEN)))
    assert "trancher" in sentence.text and sentence.flags == ["to_confirm"]


def test_found_line_is_named(fake_check):
    fake_check(PlanLineCheck(status="found", reason="matched", plan_n=7, plan_label="Ordinateurs portables", score=0.9))
    [sentence] = plan_sentences(prepare(full_input(in_plan=True)))
    assert "7" in sentence.text and "Ordinateurs portables" in sentence.text


def test_contradiction_sentence_when_the_person_says_in_plan_and_none_is_found():
    answer = prepare(full_input(in_plan=True))
    first, second = plan_sentences(answer)
    assert "« Oui »" in second.text and "aucune ligne trouvée" in second.text
    assert second.label == "internal" and second.flags == ["to_confirm"]


def test_contradiction_sentence_when_the_person_says_not_in_plan_and_a_line_is_found(fake_check):
    fake_check(PlanLineCheck(status="found", reason="matched", plan_n=7, plan_label="Ordinateurs"))
    sentences = plan_sentences(prepare(full_input(in_plan=False)))
    assert len(sentences) == 2 and "« Non »" in sentences[1].text and "ligne trouvée" in sentences[1].text


@pytest.mark.parametrize("declared", [None, False])
def test_no_contradiction_when_the_answers_agree_or_are_missing(declared):
    given = NOT_GIVEN if declared is None else dict(in_plan=declared)
    assert len(plan_sentences(prepare(full_input(**given)))) == 1


@pytest.mark.parametrize("status,reason", [("plan_not_loaded", "plan_empty"), ("to_decide", "several_close_lines")])
def test_no_contradiction_when_the_plan_cannot_say(fake_check, status, reason):
    fake_check(PlanLineCheck(status=status, reason=reason))
    assert len(plan_sentences(prepare(full_input(in_plan=True)))) == 1
