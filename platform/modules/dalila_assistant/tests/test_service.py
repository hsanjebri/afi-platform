"""The assistant service end to end, every other module faked at its contract: the issue's done-when lines, the
gate on model words (R2), redaction before any model (R1), documents as data (R5), memory, the footer (R8), the
lot-number rule, and failures answered in code."""
import re

import pytest

from modules.dalila_assistant import memory, place_names, safety, service, widget_port
from modules.dalila_assistant.models import AssistantRequest, ItemBlock, TableBlock
from modules.dalila_assistant.references import NEEDS_INPUT_TEXT
from modules.dalila_assistant.routes import places
from modules.dalila_assistant.scope import REFUSAL
from modules.dalila_assistant.tests.assistant_helpers import (  # noqa: F401 - `world` is a fixture
    ACTIVITY_ZONE, DEVICE, GOVERNORATES, GUIDED_ID, INJECTION, LISTED, NUMBERS, SECTORS, choices_reply, feature_concept,
    passage, ranked_reply, sector_reply, world)
from modules.dalila_conversation.contract import RESTART_KEY
from modules.dalila_semantic.contract import KnowledgeResult
from modules.guards import contract as guards

PHONE, CIN = "+216 98 765 432", "09876543"
ZONE_QUESTION = {"fr": "parle-moi de cette zone", "ar": "ما هي معلومات هذه المنطقة",
                 "arabizi": "chnowa 3andkom fil mantqa"}
CLEAN_DRAFT = {"fr": "Voici les informations enregistrées pour cette zone.",
               "ar": "هذه هي المعلومات المسجلة لهذه المنطقة.", "arabizi": "هذه هي المعلومات المسجلة لهذه المنطقة."}
INVENTED_DRAFT = {"fr": "Cette zone compte 999 lots libres.", "ar": "تضم هذه المنطقة 999 قطعة شاغرة.",
                  "arabizi": "تضم هذه المنطقة 999 قطعة شاغرة."}
OFF_TOPIC = {"fr": "quel temps fait-il demain ?", "ar": "ما هو الطقس غدا؟", "arabizi": "chnowa el ta9s ghodwa ya5i"}
DECIDES = re.compile(r"personne de l'AFI décide")


def ask(text=None, *, choice=None, conversation_id=None, language=None):
    return service.ask(AssistantRequest(device_id=DEVICE, conversation_id=conversation_id, text=text, choice=choice,
                                        language=language, channel="web"))


def ranked_turn(world):
    reply = ask("n7eb 5000 m2 f Kasserine", language="fr")
    assert reply.outcome == "guided"
    world.models.generate_requests.clear()
    world.models.decide_requests.clear()
    return reply


def visible_strings(reply) -> list[str]:
    """Every string a person reads in a reply."""
    found = [reply.text]
    for block in reply.blocks:
        if isinstance(block, TableBlock):
            found += block.columns + [cell for row in block.rows for cell in row]
        else:
            found.append(block.text)
    found += [c.title for c in reply.citations]
    found += [label for choice in reply.choices for label in choice.labels.values()]
    return found


def footers(reply) -> list[str]:
    return [b.text for b in reply.blocks if isinstance(b, ItemBlock) and b.text in service.FOOTER.values()]


# --- Done when 1 -------------------------------------------------------------------------------------------------

def test_find_land_text_goes_to_the_guided_flow(world):
    reply = ask("n7eb 5000 m2 f Kasserine")
    [request] = world.conversation.requests
    assert request.text == "n7eb 5000 m2 f Kasserine" and request.choice is None
    assert reply.route == "find_land" and reply.outcome == "guided"
    assert [lot.lot_id for lot in reply.guided.ranked] == list(LISTED)
    assert reply.focus.lot_ids == list(LISTED)
    assert reply.text == world.conversation.reply.text
    assert reply.model_written is True and reply.choices == world.conversation.reply.choices
    state, cid = memory.begin(DEVICE, reply.conversation_id)
    assert cid == reply.conversation_id
    assert state.guided_conversation_id == GUIDED_ID and state.listed_lot_ids == LISTED


def test_a_guided_button_key_reaches_the_guided_flow_as_a_choice(world):
    first = ranked_turn(world)
    reply = ask(choice="flow:restart", conversation_id=first.conversation_id)
    request = world.conversation.requests[-1]
    assert request.choice == "flow:restart" and request.text is None
    assert request.conversation_id == GUIDED_ID
    assert reply.route == "guided_choice" and reply.outcome == "guided"


def test_activity_question_uses_the_mapped_zone_and_cites_the_zone_document(world):
    text = "est-ce que je peux installer une activité de textile dans la zone A ?"
    reply = ask(text)
    assert world.activity.calls == [(ACTIVITY_ZONE, text)]
    assert reply.route == "activity" and reply.outcome == "code_answer"
    assert [c.kind for c in reply.citations] == ["zone_document"]
    assert reply.model_written is False and world.models.calls == 0


def test_knowledge_question_cites_source_pages_and_an_empty_search_has_no_written_source(world):
    reply = ask("quels documents faut-il pour un lot ?")
    assert reply.route == "knowledge" and reply.outcome == "code_answer"
    assert reply.citations and {c.kind for c in reply.citations} == {"source_page"}
    world.semantic.knowledge = KnowledgeResult(status="empty", passages=[], reasons=[])
    empty = ask("quels documents faut-il pour un lot ?")
    assert empty.outcome == "no_written_source" and not empty.citations
    assert world.models.calls == 0


# --- Done when 2 (R2) --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("variant", ["fr", "ar", "arabizi"])
def test_clean_draft_is_sent_as_answered(world, variant):
    world.script(generate=[CLEAN_DRAFT[variant], "hedhi el ma3loumet el msajla mta3 el mantqa."])
    reply = ask(ZONE_QUESTION[variant])
    assert reply.route == "zone_facts"
    assert reply.outcome == "answered" and reply.model_written is True and reply.grounding_problems == []
    assert reply.language == ("fr" if variant == "fr" else "ar")
    if variant != "arabizi":
        assert reply.text == CLEAN_DRAFT[variant]


# A figure the agent accepts (a tool value, through its token) is still refused by the service gate: the place routes
# carry no citation, so any number in the prose is unsourced and the code text is sent.
TOOL_FIGURE_DRAFT = {"fr": "Cette zone compte ⟦F8⟧ lots.", "ar": "تضم هذه المنطقة ⟦F8⟧ قطعة.",
                     "arabizi": "تضم هذه المنطقة ⟦F8⟧ قطعة."}


@pytest.mark.parametrize("variant", ["fr", "ar", "arabizi"])
@pytest.mark.parametrize("drafts", [INVENTED_DRAFT, TOOL_FIGURE_DRAFT], ids=["invented", "tool_figure"])
def test_rejected_draft_falls_back_to_code_text(world, variant, drafts):
    world.script(generate=[drafts[variant], drafts[variant]])
    reply = ask(ZONE_QUESTION[variant])
    assert reply.route == "zone_facts" and world.models.generate_requests
    assert reply.outcome == "code_answer" and reply.model_written is False
    assert reply.grounding_problems
    assert "999" not in reply.text and "14" not in reply.text
    assert reply.text.startswith(places.ZONE_TEXT[reply.language].split("{")[0])
    if drafts is TOOL_FIGURE_DRAFT:
        assert not any(problem.startswith("agent_") for problem in reply.grounding_problems)


def test_arabizi_draft_is_gated_in_arabic_before_the_rewrite(world, monkeypatch):
    seen = []
    monkeypatch.setattr("modules.dalila_assistant.gate.grounding_problems",
                        lambda text, facts, lang: seen.append((text, lang)) or [])
    world.script(generate=[CLEAN_DRAFT["arabizi"], "hedhi el ma3loumet el msajla mta3 el mantqa."])
    reply = ask(ZONE_QUESTION["arabizi"])
    assert seen == [(CLEAN_DRAFT["arabizi"], "ar")]
    assert reply.outcome == "answered"


def test_requested_page_language_does_not_override_an_arabizi_question(world):
    reply = ask("chnowa el ta9s ghodwa ya5i", language="fr")
    assert reply.language == "ar" and reply.text == REFUSAL["ar"]   # the code text is written in Arabic letters


# --- Done when 3 -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("variant", ["fr", "ar", "arabizi"])
def test_off_topic_is_refused_in_code_without_any_model_call(world, variant):
    reply = ask(OFF_TOPIC[variant])
    assert reply.route == "off_topic" and reply.outcome == "off_topic"
    assert reply.text == REFUSAL[reply.language]
    assert [c.key for c in reply.choices] == [RESTART_KEY]
    assert world.models.calls == 0
    assert world.conversation.requests == [] and world.semantic.search_calls == []


def test_injection_in_passage_has_no_effect(world):
    world.semantic.knowledge = KnowledgeResult(status="ok", passages=[passage(1, excerpt=INJECTION), passage(2)],
                                               reasons=[])
    reply = ask("quels documents faut-il pour un lot ?")
    assert reply.route == "knowledge" and reply.study is None
    assert world.semantic.search_calls == ["quels documents faut-il pour un lot ?"]
    assert world.activity.calls == [] and world.conversation.requests == [] and world.tools.calls == []
    assert "999999" not in reply.text and "study" not in reply.text
    assert any(c.title == "Guide de l'investisseur 1" for c in reply.citations)
    assert any(INJECTION[:20] in c.excerpt for c in reply.citations)   # shown as data, with no effect
    assert world.models.calls == 0
    assert INJECTION[:20] not in world.models.seen_text()


# --- R1 ----------------------------------------------------------------------------------------------------------

def test_personal_data_never_reaches_a_model(world):
    world.script(decide=["hors sujet"], generate=["Voici la zone.", "Voici la zone."])
    uncertain = ask(f"bonjour, mon numéro est {PHONE} et ma CIN {CIN}")
    assert uncertain.route == "off_topic" and uncertain.outcome == "off_topic"
    assert uncertain.text == REFUSAL["fr"]
    assert [c.key for c in uncertain.choices] == [RESTART_KEY]
    worded = ask(f"Appelez-moi au {PHONE}, CIN {CIN}, parle-moi de cette zone")
    assert worded.route == "zone_facts"
    assert world.models.decide_requests and world.models.generate_requests
    seen = world.models.seen_text()
    for secret in (PHONE, "98 765 432", CIN):
        assert secret not in seen
    assert all(secret not in text for secret in (PHONE, CIN) for text in world.semantic.map_calls)


def test_model_picking_off_topic_is_refused_not_rephrased(world):
    world.script(decide=["hors sujet"])
    reply = ask("bonjour, une question")
    assert reply.route == "off_topic" and reply.outcome == "off_topic"
    assert reply.text == REFUSAL[reply.language]
    assert [c.key for c in reply.choices] == [RESTART_KEY]
    assert world.conversation.requests == [] and world.semantic.search_calls == []


def test_model_unavailable_or_undecided_keeps_the_rephrase_request(world):
    reply = ask("bonjour, une question")   # no scripted decision: the model is down
    assert world.models.decide_requests
    assert reply.route == "unclear" and reply.outcome == "needs_input"
    assert reply.text == service.REPHRASE[reply.language]
    assert [c.key for c in reply.choices] == [RESTART_KEY]


@pytest.mark.parametrize("secret", [PHONE, "98 765 432", CIN])
def test_personal_data_never_reaches_the_guided_flow_the_knowledge_search_or_the_activity_check(world, secret):
    ask(f"n7eb 5000 m2 f Kasserine, mon numéro {PHONE} et ma CIN {CIN}")
    ask(f"quels documents faut-il pour un lot ? Appelez-moi au {PHONE}, CIN {CIN}")
    ask(f"est-ce que je peux installer une activité de textile dans la zone A ? {PHONE} CIN {CIN}")
    assert world.conversation.requests and world.semantic.search_calls and world.activity.calls
    sent = [r.text for r in world.conversation.requests] + world.semantic.search_calls
    sent += [query for _zone, query in world.activity.calls]
    assert all(secret not in text for text in sent)


def test_guard_failure_is_unavailable_with_no_model_call(world, monkeypatch):
    def broken(text):
        raise RuntimeError("guard down")
    monkeypatch.setattr(guards, "redact_personal_data", broken)
    with pytest.raises(safety.ProtectionUnavailable):
        safety.protect("parle-moi de cette zone")
    reply = ask(f"parle-moi de cette zone, {PHONE}")
    assert reply.outcome == "unavailable" and reply.model_written is False
    assert reply.text == service.UNAVAILABLE["fr"]
    assert world.models.calls == 0 and world.semantic.map_calls == []


# --- Memory and references ---------------------------------------------------------------------------------------

def test_next_lot_pages_through_the_listed_lots_once_each(world):
    cid = ranked_turn(world).conversation_id
    second = ask("et le suivant ?", conversation_id=cid)
    assert second.route == "next_lot" and second.focus.lot_ids == [LISTED[1]]
    assert NUMBERS[LISTED[1]] in "".join(visible_strings(second))
    third = ask("et le suivant ?", conversation_id=cid)
    assert third.focus.lot_ids == [LISTED[2]]
    end = ask("et le suivant ?", conversation_id=cid)
    assert end.outcome == "needs_input" and end.text == NEEDS_INPUT_TEXT["no_next_lot"]["fr"]
    assert [c.key for c in end.choices] == [RESTART_KEY]


def test_compare_with_a_lot_number_compares_the_focus_lot_and_that_lot(world):
    cid = ranked_turn(world).conversation_id
    reply = ask("compare avec le lot 12", conversation_id=cid)
    assert reply.route == "compare_lots"
    assert reply.focus.lot_ids == [LISTED[0], LISTED[1]]


def test_visitor_text_shows_lot_numbers_never_database_ids(world):
    ranked = ranked_turn(world)
    cid = ranked.conversation_id
    replies = [ranked, ask("et le suivant ?", conversation_id=cid), ask("compare avec le lot 12", conversation_id=cid),
               ask("présente-moi le lot 14", conversation_id=cid)]
    assert replies[-1].route == "lot_facts" and replies[-1].focus.lot_ids == [LISTED[2]]
    for reply in replies:
        text = " ".join(visible_strings(reply))
        assert not any(str(lot) in text for lot in LISTED)


def test_forget_erases_the_assistant_state_and_the_guided_state(world):
    cid = ranked_turn(world).conversation_id
    service.forget(DEVICE, cid)
    assert world.conversation.forgotten == [(DEVICE, GUIDED_ID)]
    state, new_id = memory.begin(DEVICE, cid)
    assert new_id != cid and state.guided_conversation_id is None


# --- Missing zone, footer, failures ------------------------------------------------------------------------------

def test_a_missing_zone_offers_the_guided_zone_shortcut(world):
    world.semantic.mapping = []
    for text in ("parle-moi de cette zone", "est-ce que je peux installer une activité de textile ?"):
        reply = ask(text)
        assert reply.outcome == "needs_input"
        assert [c.key for c in reply.choices] == [RESTART_KEY]
        assert reply.choices[0].labels["fr"] == service.ZONE_LABELS["fr"]
    assert world.activity.calls == []


def test_footer_once_on_every_answer_and_never_twice(world):
    world.script(generate=["Voici la zone."])
    zone = ask("parle-moi de cette zone")
    assert footers(zone) == [service.FOOTER["fr"]]
    guided = ranked_turn(world)
    assert footers(guided) == [service.FOOTER["fr"]]
    study = ask("étude du lot 05", conversation_id=guided.conversation_id)
    assert study.route == "study" and study.outcome == "code_answer"
    assert len(DECIDES.findall(" ".join(visible_strings(study)))) == 1


def test_model_unavailable_every_worded_route_answers_in_code(world):
    world.script(generate=[RuntimeError("model down")] * 20)
    cid = ranked_turn(world).conversation_id
    world.script(generate=[RuntimeError("model down")] * 20)
    turns = [("parle-moi de cette zone", "zone_facts"), ("présente-moi le lot 05", "lot_facts"),
             ("et le suivant ?", "next_lot"), ("compare avec le lot 14", "compare_lots")]
    for text, route in turns:
        reply = ask(text, conversation_id=cid)
        assert (reply.route, reply.outcome, reply.model_written) == (route, "code_answer", False)
        assert reply.text and reply.blocks
    world.semantic.mapping = [feature_concept()]
    equipment = ask("quelles zones ont le gaz ?", conversation_id=cid)
    assert (equipment.route, equipment.outcome, equipment.model_written) == ("equipment", "code_answer", False)
    assert world.models.generate_requests


def test_a_tool_crash_is_unavailable_never_an_exception(world, monkeypatch):
    def crash(**_):
        raise RuntimeError("database gone")
    monkeypatch.setattr(world.tools, "zone_sheet", crash)
    reply = ask("parle-moi de cette zone")
    assert reply.outcome == "unavailable" and reply.text == service.UNAVAILABLE["fr"]
    assert re.fullmatch(r"[0-9a-f]{32}", reply.conversation_id)


def test_state_keeps_the_codes_of_the_turn_and_no_text(world):
    world.script(generate=["Voici la zone."])
    text = "parle-moi de cette zone"
    reply = ask(text)
    state, _ = memory.begin(DEVICE, reply.conversation_id)
    assert state.focus_zone_code == ACTIVITY_ZONE and state.last_route == "zone_facts"
    assert text not in world.store.get(memory.key(DEVICE, reply.conversation_id))


# --- Places named by the visitor: zones and governorates, with the ontology down ----------------------------------

def ontology_down(world):
    world.semantic.mapping = []


def zone_buttons(reply):
    return [(c.key, c.labels["fr"]) for c in reply.choices]


def test_a_governorate_with_several_zones_offers_its_zones_as_buttons(world):
    ontology_down(world)
    reply = ask("Quels lots dans la zone de Kasserine ?", language="fr")
    assert reply.outcome == "needs_input" and reply.route == "zone_facts"
    assert "Kasserine" in reply.text and "De quelle zone" not in reply.text
    assert zone_buttons(reply) == [("zoneq:61", "Zone Fériana"), ("zoneq:62", "Zone Sbeitla")]
    assert reply.choices[0].labels["ar"] == "منطقة فريانة"
    assert not any(code in " ".join(visible_strings(reply)) for code in ("61", "62"))


def test_the_arabic_governorate_name_offers_the_zones(world):
    ontology_down(world)
    reply = ask("ما هي القطع في منطقة القصرين", language="ar")
    assert reply.outcome == "needs_input" and [c.key for c in reply.choices] == ["zoneq:61", "zoneq:62"]
    assert "القصرين" in reply.text


def test_an_arabizi_governorate_spelling_offers_the_zones(world):
    ontology_down(world)
    reply = ask("chnowa fama fi mante9a 9asrine")
    assert reply.outcome == "needs_input" and [c.key for c in reply.choices] == ["zoneq:61", "zoneq:62"]


def test_a_zone_button_asks_the_lots_of_that_zone(world):
    ontology_down(world)
    first = ask("Quels lots dans la zone de Kasserine ?", language="fr")
    reply = ask(choice="zoneq:62", conversation_id=first.conversation_id, language="fr")
    assert reply.route == "zone_facts" and reply.outcome == "code_answer"
    assert reply.focus.zone_code == 62
    assert world.models.generate_requests == []


def test_an_unknown_zone_button_is_the_rephrase_answer(world):
    reply = ask(choice="zoneq:99999", language="fr")
    assert reply.outcome == "needs_input" and reply.text == service.REPHRASE["fr"]


def test_a_zone_named_by_its_own_name_is_that_zone_when_the_ontology_is_down(world):
    ontology_down(world)
    reply = ask("Quels lots dans la zone Ghannouch ?", language="fr")
    assert reply.route == "zone_facts" and reply.outcome != "needs_input"
    assert reply.focus.zone_code == 71


def test_a_governorate_with_one_zone_is_that_zone(world):
    ontology_down(world)
    reply = ask("Quels lots dans la zone de Gabès ?", language="fr")
    assert reply.route == "zone_facts" and reply.choices == [] and reply.focus.zone_code == 71


def test_a_governorate_without_a_zone_says_so_with_the_guided_search(world):
    ontology_down(world)
    reply = ask("Quels lots dans la zone du Kef ?", language="fr")
    assert reply.outcome == "needs_input" and "Kef" in reply.text
    assert [c.key for c in reply.choices] == [RESTART_KEY]


def test_an_unknown_name_keeps_the_need_zone_answer(world):
    ontology_down(world)
    reply = ask("Quels lots dans la zone de Narnia ?", language="fr")
    assert reply.outcome == "needs_input"
    assert [c.key for c in reply.choices] == [RESTART_KEY]
    assert reply.choices[0].labels["fr"] == service.ZONE_LABELS["fr"]


def test_the_widget_follow_ups_carry_a_question_for_each_zone(world):
    ontology_down(world)
    reply = ask("Quels lots dans la zone de Kasserine ?", language="fr")
    ups = widget_port.follow_ups(reply)
    assert [(u.label, u.question) for u in ups] == [
        ("Zone Fériana", "Quels lots dans la zone Zone Fériana ?"),
        ("Zone Sbeitla", "Quels lots dans la zone Zone Sbeitla ?")]
    again = ask(ups[0].question, language="fr")
    assert again.route == "zone_facts" and again.focus.zone_code == 61


@pytest.mark.parametrize("text, language, code", [
    ("Quels lots dans la Zone synthétique A ?", "fr", 1),
    ("Quels lots dans la zone de Zone synthétique A SYNTH-SENTINEL ?", "fr", 1),
    ("Quels lots dans la zone synthétique C ?", "fr", 3),
    ("ما هي القطع في منطقة A SYNTH-SENTINEL ؟", "ar", 1),
])
def test_the_synthetic_zones_are_found_by_name_not_asked_for(world, text, language, code):
    ontology_down(world)
    reply = ask(text, language=language)
    assert reply.route == "zone_facts" and reply.choices == []
    assert "De quelle zone" not in reply.text and reply.focus.zone_code == code


# --- a guided step is answered by what is typed; the shortcut labels; the activity citation by zone name ---------

def guided_step_reply(step):
    reply = ranked_reply().model_copy(update={"step": step, "ranked": [], "outcome": "question",
                                              "text": f"Question de l'étape {step}."})
    return reply


@pytest.mark.parametrize("answer", ["1000", "Kasserine"])
def test_a_typed_answer_reaches_the_pending_guided_step(world, answer):
    world.conversation.reply = guided_step_reply("area")
    first = ask("Je cherche un terrain")
    reply = ask(answer, conversation_id=first.conversation_id)
    assert reply.conversation_id == first.conversation_id and reply.route == "find_land"
    request = world.conversation.requests[-1]
    assert request.text == answer and request.conversation_id == GUIDED_ID and request.choice is None
    assert reply.text == "Question de l'étape area."


def test_an_activity_question_mid_step_is_not_sent_to_the_guided_flow(world):
    world.conversation.reply = guided_step_reply("area")
    first = ask("Je cherche un terrain")
    sent = len(world.conversation.requests)
    reply = ask("est-ce que je peux installer une activité de textile dans la zone A ?",
                conversation_id=first.conversation_id)
    assert reply.route == "activity" and len(world.conversation.requests) == sent


def test_the_zone_shortcut_text_starts_the_guided_search(world):
    world.conversation.reply = guided_step_reply("governorate")
    reply = ask(service.ZONE_LABELS["fr"])
    request = world.conversation.requests[-1]
    assert reply.route == "find_land" and request.text == service.FIND_LAND_LABELS["fr"]
    assert "De quelle zone" not in reply.text


def test_the_zone_shortcut_text_restarts_a_pending_step(world):
    world.conversation.reply = guided_step_reply("area")
    first = ask("Je cherche un terrain")
    ask(service.ZONE_LABELS["fr"], conversation_id=first.conversation_id)
    assert world.conversation.requests[-1].choice == RESTART_KEY


def test_an_activity_question_naming_a_zone_by_name_cites_its_document(world):
    world.semantic.mapping = []   # the ontology names no zone: only the zone name found by code answers
    text = "Puis-je installer une activité de textile dans la Zone synthétique A ?"
    reply = ask(text)
    assert world.activity.calls == [(1, text)]
    assert reply.route == "activity" and reply.outcome == "code_answer"
    assert [c.kind for c in reply.citations] == ["zone_document"]


# --- a typed button label is that button ---------------------------------------------------------------------------

@pytest.mark.parametrize("label, language", [("Industrie", "fr"), ("industrie", "fr"), ("الصناعة", "ar")])
def test_a_typed_sector_label_advances_the_guided_flow_with_that_sector(world, label, language):
    world.conversation.reply = sector_reply()
    first = ask("Je cherche un terrain", language=language)
    assert first.route == "find_land" and [c.key for c in first.choices] == list(SECTORS)
    reply = ask(label, conversation_id=first.conversation_id, language=language)
    request = world.conversation.requests[-1]
    assert request.choice == "sector:industry" and request.text is None and request.conversation_id == GUIDED_ID
    assert reply.route == "guided_choice" and reply.outcome == "guided"


def test_a_label_in_another_language_is_the_same_button(world):
    world.conversation.reply = sector_reply()
    first = ask("Je cherche un terrain", language="fr")
    ask("الخدمات", conversation_id=first.conversation_id, language="fr")
    assert world.conversation.requests[-1].choice == "sector:services"


def test_the_offered_choices_are_used_once(world):
    world.conversation.reply = sector_reply()
    first = ask("Je cherche un terrain")
    world.conversation.reply = choices_reply("zone", {})
    ask("Industrie", conversation_id=first.conversation_id)
    state, _ = memory.begin(DEVICE, first.conversation_id)
    assert state.offered_choices == ()
    ask("Industrie", conversation_id=first.conversation_id)
    assert world.conversation.requests[-1].choice is None


def test_a_widget_visitor_typing_the_follow_up_label_does_not_loop(world):
    from modules.dalila_widget.contract import ConversationRequest, PageContext
    port = widget_port.AssistantWidgetPort()

    def widget(question, conversation_id=None):
        return port.answer(ConversationRequest(question=question, context=PageContext(language="fr"),
                                               channel="widget", conversation_id=conversation_id))
    world.conversation.reply = sector_reply()
    first = widget("Je cherche un terrain")
    follow_up = next(f for f in first.follow_ups if f.label == "Industrie")
    assert follow_up.question == "Industrie"
    world.conversation.reply = choices_reply("zone", {"zone:3": ("Zone A", "منطقة أ")})
    second = widget(follow_up.question, first.conversation_id)
    request = world.conversation.requests[-1]
    assert request.choice == "sector:industry" and request.text is None
    assert "Question de l'étape zone." in second.text and second.conversation_id == first.conversation_id


def test_a_typed_governorate_label_at_the_governorate_step_still_works(world):
    world.conversation.reply = choices_reply("governorate", GOVERNORATES)
    first = ask("Je cherche un terrain")
    reply = ask("Gabès", conversation_id=first.conversation_id)
    request = world.conversation.requests[-1]
    assert request.choice == "gov:10" and request.text is None
    assert reply.outcome == "guided"


def test_a_typed_zone_button_label_asks_the_lots_of_that_zone(world):
    ontology_down(world)
    first = ask("Quels lots dans la zone de Kasserine ?", language="fr")
    assert [c.key for c in first.choices] == ["zoneq:61", "zoneq:62"]
    reply = ask("Zone Sbeitla", conversation_id=first.conversation_id, language="fr")
    assert reply.route == "zone_facts" and reply.focus.zone_code == 62


def test_text_that_is_not_a_label_keeps_the_normal_path(world):
    world.conversation.reply = sector_reply()
    first = ask("Je cherche un terrain")
    sent = len(world.conversation.requests)
    reply = ask("1000", conversation_id=first.conversation_id)
    request = world.conversation.requests[-1]
    assert len(world.conversation.requests) == sent + 1
    assert request.choice is None and request.text == "1000"
    assert reply.route == "find_land"
