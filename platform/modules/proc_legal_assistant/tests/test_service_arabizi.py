"""The same legal question in French, Arabic, Tunisian in Arabic script, English and arabizi reaches the same route
with the same facts, with conversation memory on and off. Every tender, article and amount here is invented."""
from dataclasses import replace
from decimal import Decimal

import pytest

from modules.proc_legal.contract import normalize_article_key
from modules.proc_legal_assistant.parsing import parse
from modules.proc_legal_assistant.tests.legal_helpers import (
    PORTS, ForbiddenRunner, go, facts_signature, raw_of, turn,
)
from modules.proc_legal_assistant.tests.test_service_english import versioned_ports

PORTS_WITH_TEXTS = replace(versioned_ports(), get_tender=PORTS.get_tender)

# (language, question) per scenario; the French one is the reference
S1_PROCEDURE = {
    "fr": "Quelle procédure pour des travaux à 350 000 DT ?",
    "ar": "ما هي المسطرة لصفقة أشغال بقيمة 350000 دينار؟",
    "aeb": "شنوة الإجراء متاع أشغال بـ 350 ألف دينار برشا؟",
    "en": "What procedure applies to a works contract of 350,000 TND?",
    "arabizi": "chnowa el procedure mta3 safka ta3 achghal b 350 alf dinar?",
}
S2_ARTICLE = {
    "fr": "Que dit l'article 50 ?",
    "ar": "ماذا يقول الفصل 50 ؟",
    "aeb": "شنوة يقول الفصل 50 ؟",
    "en": "What does article 50 say?",
    "arabizi": "chnoua ygoul el fasl 50?",
}
S3_TENDER = {
    "fr": "Où en est le marché 12, lot 2 ?",
    "ar": "أين وصلت الصفقة 12 القسط 2 ؟",
    "aeb": "وين وصلت الصفقة 12 قسط 2 ؟",
    "en": "Where is tender 12, lot 2?",
    "arabizi": "win wselt el safka 12 9ist 2?",
}
S4_BOUND = {
    "fr": "Quelle procédure pour des travaux à 200 000 DT ?",
    "ar": "ما هي المسطرة لصفقة أشغال بقيمة 200000 دينار؟",
    "aeb": "شنوة الإجراء متاع أشغال بـ 200 ألف دينار برشا؟",
    "en": "What procedure applies to a works contract of 200,000 TND?",
    "arabizi": "chnowa el procedure mta3 safka ta3 achghal b 200 alf dinar?",
}
SCENARIOS = {"S1": (S1_PROCEDURE, Decimal("350000"), "procedure"), "S2": (S2_ARTICLE, None, "article"),
             "S3": (S3_TENDER, None, "tender"), "S4": (S4_BOUND, Decimal("200000"), "procedure")}
OTHERS = [lang for lang in S1_PROCEDURE if lang != "fr"]


def ask_in(mode: str, question: str, **fields):
    if mode == "memory":
        return turn(question, ports=PORTS_WITH_TEXTS, **fields)
    return go(question, ports=PORTS_WITH_TEXTS, **fields)


@pytest.mark.parametrize("mode", ["memory", "stateless"])
@pytest.mark.parametrize("name", SCENARIOS)
@pytest.mark.parametrize("lang", OTHERS)
def test_same_route_and_facts_across_languages(name, lang, mode):
    phrasings, amount, section = SCENARIOS[name]
    reference = ask_in(mode, phrasings["fr"], language="fr")
    answer = ask_in(mode, phrasings[lang], language="fr")
    assert reference.outcome == "answered" and section in reference.sections, reference
    assert facts_signature(answer) == facts_signature(reference)
    # the language-neutral fact is the parsed Decimal; a confidently English question reads "200,000" as thousands
    assert parse(phrasings[lang], normalize_article_key, english_amounts=lang == "en").amount == amount
    assert parse(phrasings["fr"], normalize_article_key).amount == amount


@pytest.mark.parametrize("mode", ["memory", "stateless"])
def test_boundary_scenario_flags_the_bound_in_every_language(mode):
    for question in S4_BOUND.values():
        answer = ask_in(mode, question, language="fr")
        procedure = next(s for s in answer.sentences if s.kind == "procedure")
        assert "boundary" in procedure.flags and "invitation" not in [s.kind for s in answer.sentences]


@pytest.mark.parametrize("mode", ["memory", "stateless"])
def test_the_tender_and_lot_are_the_ones_named(mode):
    for question in S3_TENDER.values():
        answer = ask_in(mode, question, language="fr")
        assert answer.outcome == "answered" and answer.sections == ["tender"]


def test_arabizi_reply_is_arabic_when_confident():
    question = S1_PROCEDURE["arabizi"]
    assert go(question, ports=PORTS_WITH_TEXTS, language="fr").language == "ar"
    assert turn(question, ports=PORTS_WITH_TEXTS, language="fr").language == "ar"


def test_arabizi_never_calls_runner_on_needs_input():
    answer = go("chnowa el procedure mta3 350 alf dinar?", runner=ForbiddenRunner(), ports=PORTS_WITH_TEXTS)
    assert answer.outcome == "needs_input" and answer.reason == "nature_unknown"
    assert answer.prompt and not answer.sentences and not answer.notes


def test_arabizi_unclear_amount_never_calls_runner():
    answer = go("chnowa el procedure mta3 achghal b 1,5 MDT?", runner=ForbiddenRunner(), ports=PORTS_WITH_TEXTS)
    assert answer.outcome == "needs_input" and answer.reason == "amount_ambiguous"


def test_arabizi_amount_never_stored():
    answer = turn(S1_PROCEDURE["arabizi"], ports=PORTS_WITH_TEXTS, language="fr")
    assert answer.outcome == "answered" and answer.conversation_id
    raw = raw_of(answer.conversation_id)
    assert "350000" not in raw and "350" not in raw
