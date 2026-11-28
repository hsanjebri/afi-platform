"""The legal turn with memory: references merged by the conversation contract, nothing else remembered."""
import logging
import typing
from dataclasses import replace

import pytest

from modules.proc_conversation import contract as conversation
from modules.proc_legal_assistant import models
from modules.proc_legal_assistant.models import AskRequest
from modules.proc_legal_assistant.notes import NONE_ROUTE
from modules.proc_legal_assistant.service import ask
from modules.proc_legal_assistant.tests.test_service import AS_OF, ForbiddenRunner, lot, make_ports, reply

OWNER = "user1"


class Always:
    """A runner that always picks no note."""
    def __call__(self, spec, request):
        return reply(NONE_ROUTE)


def ports_with_tenders():
    lots = {12: [lot(), lot(id="12.2", lot_index=2)], 5000: [lot(id="5000.1", n=5000)], 15: [lot(id="15.1", n=15)], 20: [lot(id="20.1", n=20)]}
    base, calls = make_ports()
    return replace(base, get_tender=lambda n: lots.get(n, [])), calls


PORTS = ports_with_tenders()[0]


def turn(question, cid=None, owner=OWNER, runner=None, ports=PORTS, **fields):
    return ask(AskRequest(question=question, conversation_id=cid, **fields), can_read_risk=False, as_of=AS_OF,
               ports=ports, runner=runner or Always(), owner_id=owner)


def state_of(cid, owner=OWNER):
    return conversation.begin("legal", owner, cid).state


def raw_of(cid):
    return state_of(cid).model_dump_json()


def start(question="Où en est le marché 12 ?", **fields):
    answer = turn(question, **fields)
    assert answer.outcome == "answered", answer
    assert answer.conversation_id
    return answer.conversation_id


def comparable(answer):
    return answer.model_dump(exclude={"conversation_id"})


def test_no_owner_means_no_memory():
    first = turn("Où en est le marché 12 ?", owner=None)
    assert first.conversation_id is None
    second = turn("Et ce même marché ?", owner=None)
    assert second.conversation_id is None
    assert second.outcome == "answered" and second.sections == ["search"]  # nothing bound
    assert comparable(second) == comparable(ask(AskRequest(question="Et ce même marché ?"), can_read_risk=False,
                                                as_of=AS_OF, ports=PORTS, runner=Always()))


def test_tender_anaphora_binds_stored_tender():
    cid = start()
    answer = turn("Et ce même marché, quel est son statut ?", cid)
    assert answer.outcome == "answered" and answer.sections == ["tender"]
    assert answer.conversation_id == cid
    assert any("12" in s.text or s.kind == "tender_status" for s in answer.sentences)
    assert state_of(cid).tender == 12


def test_tender_anaphora_without_state_asks_target_missing():
    answer = turn("Et ce même marché ?")
    assert answer.outcome == "needs_input" and answer.reason == "target_missing"
    assert answer.prompt == "Indiquez le numéro du marché concerné."
    assert not answer.sentences and answer.conversation_id
    assert state_of(answer.conversation_id) == conversation.ConversationState()
    assert turn("Et ce même marché ?", language="ar").prompt == "حدد رقم الصفقة المعنية."


def test_correction_replaces_tender_and_keeps_article():
    cid = start("Marché 12 : que dit l'article 50 ?")
    assert state_of(cid).article == "50" and state_of(cid).tender == 12
    answer = turn("Non, le marché 15.", cid)
    assert answer.outcome == "answered" and answer.sections == ["tender", "article"]
    state = state_of(cid)
    assert (state.tender, state.article, state.lot) == (15, "50", None)


def test_article_anaphora_binds_stored_article():
    cid = start("Que dit l'article 50 ?")
    assert state_of(cid).article == "50"
    answer = turn("Et pour cet article, quelle est la version en vigueur ?", cid)
    assert answer.outcome == "answered" and "article" in answer.sections
    assert state_of(cid).article == "50"


def test_inherited_tender_that_no_longer_exists_is_target_unknown():
    cid = start("Où en est le marché 12 ?")
    gone = replace(PORTS, get_tender=lambda n: [])
    answer = turn("Et ce même marché ?", cid, ports=gone)
    assert answer.outcome == "needs_input" and answer.reason == "target_unknown"
    assert state_of(cid).tender == 12


def test_screen_fields_beat_stored_tender():
    cid = start("Où en est le marché 12 ?")
    answer = turn("Et ce même marché ?", cid, tender=20)
    assert answer.outcome == "answered" and answer.sections == ["tender"]
    assert state_of(cid).tender == 20


@pytest.mark.parametrize("question", ["Non, le 15", "Non, 5000"])
def test_bare_correction_asks_number_unclear(question):
    cid = start("Marché 12 : que dit l'article 50 ?")
    before = state_of(cid)
    answer = turn(question, cid)
    assert answer.outcome == "needs_input" and answer.reason == "number_unclear"
    assert "procedure" not in answer.sections and not answer.sentences
    assert state_of(cid) == before


def test_amount_correction_keeps_tender_and_stores_no_amount():
    cid = start("Marché 12 : que dit l'article 50 ?")
    answer = turn("Non, 5000 DT.", cid)
    assert answer.outcome == "answered"  # tender 12 is a works tender: its nature is known
    assert "procedure" in answer.sections
    state = state_of(cid)
    assert state.tender == 12
    assert "5000" not in raw_of(cid)


@pytest.mark.parametrize("question", ["Non, le marché 5000 DT.", "marché 5000 dinars", "الصفقة 5000 دينار",
                                      "el safka 5000 dt"])
def test_amount_tender_is_answered_statelessly(question):
    cid = start()
    before = state_of(cid)
    answer = turn(question, cid)
    assert comparable(answer) == comparable(turn(question, owner=None))
    assert answer.conversation_id == cid
    assert state_of(cid) == before and state_of(cid).tender == 12
    assert "5000" not in raw_of(cid)


@pytest.mark.parametrize("question", ["No, tender 5000 dinars.", "tender 5000 TND", "Non, le marché 5000 DT.",
                                      "lot 300 dinars"])
def test_currency_filtered_reference_is_stateless_en_fr(question):
    cid = start()
    before = state_of(cid)
    sections_before = before.sections
    answer = turn(question, cid)
    assert comparable(answer) == comparable(turn(question, owner=None))
    assert answer.conversation_id == cid
    assert state_of(cid) == before and state_of(cid).tender == 12
    assert state_of(cid).sections == sections_before
    assert "5000" not in raw_of(cid) and "300" not in raw_of(cid)


def test_arabizi_correction_has_no_amount_problem():
    cid = start()
    answer = turn("la, 9asdi el safka 15", cid)
    assert answer.outcome == "answered", answer
    assert answer.reason is None and answer.sections == ["tender"]
    assert state_of(cid).tender == 15


def test_in_word_digits_do_not_clear_a_real_amount():
    cid = start("Quelle procédure pour 350 000 DT, travaux ?")
    answer = turn("9asdi 300 000 dt", cid)
    assert answer.outcome == "answered", answer
    assert "procedure" in answer.sections
    assert any(s.kind == "amount" and "300" in s.text for s in answer.sentences)
    assert "300" not in raw_of(cid)


def test_article_follow_up_is_not_unclear():
    cid = start()
    answer = turn("Et pour ce même marché, que dit l'article 50 ?", cid)
    assert answer.outcome == "answered" and answer.sections == ["tender", "article"]
    state = state_of(cid)
    assert (state.tender, state.article) == (12, "50")


def test_two_named_targets_stay_ambiguous():
    cid = start("Où en est le marché 20 ?")
    before = state_of(cid)
    answer = turn("Non, marché 12 et marché 15", cid)
    assert answer.outcome == "needs_input" and answer.reason == "target_ambiguous"
    assert state_of(cid) == before


def test_two_named_targets_with_screen_stay_ambiguous():
    cid = start("Où en est le marché 20 ?")
    answer = turn("Non, marché 12", cid, tender=15)
    assert answer.reason == "target_ambiguous"
    assert state_of(cid).tender == 20


def test_lot_only_takes_stored_tender():
    cid = start("Où en est le marché 12 ?")
    answer = turn("Et pour le lot 2 ?", cid)
    assert answer.outcome == "answered" and answer.sections == ["tender"]
    state = state_of(cid)
    assert (state.tender, state.lot) == (12, 2)


def test_lot_only_without_stored_tender_is_incomplete():
    answer = turn("Et pour le lot 2 ?")
    assert answer.outcome == "needs_input" and answer.reason == "target_incomplete"


@pytest.mark.parametrize("fields", [{"tender": 10000}, {"tender": 12, "lot": 100}])
def test_out_of_bounds_screen_values_answer_and_store_nothing(fields, caplog):
    cid = start()
    before = state_of(cid)
    with caplog.at_level(logging.WARNING):
        answer = turn("Et ce même marché ?", cid, **fields)
    today = ask(AskRequest(question="Et ce même marché ?", **fields), can_read_risk=False, as_of=AS_OF, ports=PORTS,
                runner=Always())
    assert comparable(answer) == comparable(today)
    assert answer.outcome == "needs_input" and answer.reason == "target_unknown"
    assert state_of(cid) == before
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "10000" not in warnings[0].getMessage() and "100" not in warnings[0].getMessage().replace("10000", "")


def test_nature_is_inherited_for_a_new_amount():
    cid = start("Quelle procédure pour 350 000 DT, travaux ?")
    assert state_of(cid).nature == "works" and state_of(cid).sections == ("procedure",)
    answer = turn("Et pour 90 000 DT ?", cid)
    assert answer.outcome == "answered" and answer.sections == ["procedure"]
    assert any("travaux" in s.text for s in answer.sentences if s.kind == "category")
    assert any("conversation" in r for r in answer.remarks)
    assert "90" not in raw_of(cid)


def test_follow_up_without_amount_asks_amount_missing():
    cid = start("Quelle procédure pour 350 000 DT, travaux ?")
    answer = turn("Et pour des études ?", cid)
    assert answer.outcome == "needs_input" and answer.reason == "amount_missing"
    assert answer.prompt == "Indiquez le montant estimé du marché, toutes taxes comprises."


def test_corrected_nature_is_stored_when_amount_is_asked():
    cid = start("Quelle procédure pour 350 000 DT, travaux ?")
    asked = turn("Et pour des fournitures non informatiques ?", cid)
    assert asked.reason == "amount_missing"
    state = state_of(cid)
    assert (state.nature, state.category) == ("supplies", "other_supplies_and_services")
    assert state.sections == ("procedure",)
    answer = turn("Et pour 90 000 DT ?", cid)
    assert answer.outcome == "answered" and answer.sections == ["procedure"]
    assert any("autres fournitures" in s.text for s in answer.sentences if s.kind == "category")
    assert "90" not in raw_of(cid)


def test_tender_correction_keeps_procedure_section():
    cid = start("Marché 12 : quelle procédure pour 350 000 DT ?")
    assert state_of(cid).sections == ("tender", "procedure")
    answer = turn("Non, le marché 15.", cid)
    assert answer.outcome == "needs_input" and answer.reason == "amount_missing"
    state = state_of(cid)
    assert state.sections == ("tender", "procedure") and state.tender == 15


def test_nature_correction_keeps_article_and_procedure():
    cid = start("Quelle procédure pour 350 000 DT, fournitures informatiques, et que dit l'article 50 ?")
    assert state_of(cid).sections == ("article", "procedure")
    answer = turn("Non, des travaux.", cid)
    assert answer.outcome == "needs_input" and answer.reason == "amount_missing"
    state = state_of(cid)
    assert state.sections == ("article", "procedure")
    assert (state.nature, state.category, state.article) == ("works", "works", "50")


def test_amount_is_never_stored():
    cid = start("Quelle procédure pour 350 000 DT, travaux ?")
    for question in ("Non, 5000 DT.", "Et pour 90 000 DT ?", "Non, 12500 dinars", "Et 1 500 000 DT ?"):
        turn(question, cid)
        raw = raw_of(cid)
        for fragment in ("350", "5000", "90", "12500", "1500", "000"):
            assert fragment not in raw


def test_needs_input_keeps_previous_state():
    cid = start("Marché 12 : que dit l'article 50 ?")
    before = state_of(cid)
    for question, reason in (("Non, le 15", "number_unclear"), ("Non, marché 12 et marché 15", "target_ambiguous"),
                             ("Non, le marché 99.", "target_unknown")):
        answer = turn(question, cid)
        assert answer.outcome == "needs_input" and answer.reason == reason
        assert state_of(cid) == before


def test_other_owner_starts_empty():
    cid = start()
    answer = turn("Et ce même marché ?", cid, owner="user2")
    assert answer.reason == "target_missing"
    assert answer.conversation_id != cid


def test_stored_state_holds_no_free_text():
    cid = start("Marché 12 : société Exemple SA, estimation 350 000 DT, travaux, que dit l'article 50 ?")
    raw = raw_of(cid)
    assert "Exemple" not in raw and "350" not in raw
    assert conversation.ConversationState.model_validate_json(raw) == state_of(cid)


def test_section_literals_match_conversation_refs():
    assert set(typing.get_args(models.Section)) == set(typing.get_args(conversation.LegalSectionRef))
    assert set(typing.get_args(models.Nature)) == set(typing.get_args(conversation.NatureRef))
    assert set(typing.get_args(models.Category)) == set(typing.get_args(conversation.CategoryRef))


def test_continuation_naming_a_tender_does_not_require_procedure():
    cid = start("Quelle procédure pour 350 000 DT, fournitures informatiques, et que dit l'article 50 ?")
    assert state_of(cid).sections == ("article", "procedure")
    answer = turn("Et pour le marché 15 ?", cid)
    assert answer.outcome == "answered", answer
    assert "procedure" not in answer.sections
    assert state_of(cid).tender == 15


def test_continuation_naming_an_article_does_not_require_procedure():
    cid = start("Marché 12 : quelle procédure pour 350 000 DT ?")
    assert state_of(cid).sections == ("tender", "procedure")
    answer = turn("Et l'article 50 ?", cid)
    assert answer.outcome == "answered", answer
    assert "procedure" not in answer.sections
    assert state_of(cid).article == "50"


def test_explicit_english_is_remembered_for_a_french_looking_follow_up():
    cid = start("Où en est le marché 12 ? in English please")
    assert state_of(cid).language == "en"
    follow_up = turn("Et ce même marché ?", cid)
    assert follow_up.outcome == "answered" and follow_up.language == "en"


@pytest.mark.parametrize("cue", ["en tunisien", "bel tounsi"])
def test_tunisian_request_is_answered_in_arabic(cue):
    answer = turn(f"Où en est le marché 12 ? {cue}", language="fr")
    assert answer.outcome == "answered" and answer.language == "ar"


def test_english_services_nature_is_inherited_for_a_new_amount():
    cid = start("What procedure applies to services for 80,000 TND?")
    assert state_of(cid).nature == "services"
    follow_up = turn("And what about the same case for 90,000 TND?", cid)
    assert follow_up.outcome == "answered" and follow_up.sections == ["procedure"] and follow_up.language == "en"
    assert any("services" in s.text.lower() or "other supplies" in s.text.lower() for s in follow_up.sentences)
    assert "90" not in raw_of(cid)
