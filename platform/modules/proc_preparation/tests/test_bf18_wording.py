"""BF18: the agent prepares, humans decide. No text offers to launch, publish, award, notify or send, and the module
exposes no function that does."""
import re

import pytest

from modules.proc_preparation import contract, sequence, service, steps, texts
from modules.proc_preparation.tests.preparation_helpers import JURY_FR, full_input
from modules.proc_preparation.contract import prepare

FORBIDDEN_FUNCTION = re.compile(r"(launch|publish|award|notify|send|sign|approve)", re.I)
# word stems of the verbs and nouns of the actions that stay with a person, in the three languages
ACTION_STEMS = ("publi", "lanc", "attribu", "notifi", "envo", "نشر", "اطلاق", "إطلاق", "اسناد", "إسناد", "اشعار", "إشعار",
                "publish", "launch", "award", "notif", "send")
ALLOWED = {"s_closing_human"}   # the sentence that says these are human decisions


def test_no_text_offers_an_action():
    offenders = []
    for key, by_language in texts.TEXTS.items():
        if key in ALLOWED:
            continue
        for language, text in by_language.items():
            if any(stem in text.lower() for stem in ACTION_STEMS):
                offenders.append((key, language))
    assert offenders == []


def test_the_allowed_sentence_names_the_actions_as_human_decisions():
    fr = texts.TEXTS["s_closing_human"]
    assert "décisions humaines" in fr["fr"] and "قرارات بشرية" in fr["ar"] and "human decisions" in fr["en"]
    assert fr["fr"].startswith("Rassed prépare")


@pytest.mark.parametrize("module", [contract, service, steps, sequence, texts])
def test_the_module_exposes_no_action_function(module):
    names = [n for n in dir(module) if callable(getattr(module, n)) and not n.startswith("_")
             and getattr(getattr(module, n), "__module__", "").startswith("modules.proc_preparation")]
    assert [n for n in names if FORBIDDEN_FUNCTION.search(n)] == []


@pytest.mark.parametrize("language", ["fr", "ar", "en"])
def test_a_prepared_answer_has_only_the_allowed_action_words(language):
    answer = prepare(full_input(language=language))
    own = [s for s in answer.sentences if s.kind in ("plan_check", "closing")]
    for sentence in own:
        if sentence.text == texts.TEXTS["s_closing_human"][language]:
            continue
        assert not any(stem in sentence.text.lower() for stem in ACTION_STEMS), sentence.text
    for item in answer.documents:
        assert not any(stem in item.title.lower() for stem in ACTION_STEMS), item.title


def test_the_first_question_is_a_question_not_an_offer():
    answer = prepare(full_input(estimated_ttc=None, question=JURY_FR))
    assert answer.question.missing == "amount" and answer.question.prompt.endswith("confidentiel.")
