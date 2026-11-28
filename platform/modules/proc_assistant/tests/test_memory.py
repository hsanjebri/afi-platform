"""The briefing's conversation memory with a stub `ask`: it records the effective request and hands back a scripted
`AgentReply` (executed calls and facts) through `on_reply`. No model, no tool. Every number here is invented."""
import re
from datetime import date, datetime
from typing import get_args

import pytest

from kernel.config import get_settings
from modules.agent.contract import AgentReply, Fact, ToolCallRecord
from modules.proc_assistant import briefing, memory, service
from modules.proc_assistant.contract import BriefingReply, BriefingRequest, BriefingTopic
from modules.proc_contracts import contract as contracts
from modules.proc_conversation import contract as conversation
from modules.proc_conversation.contract import BriefingTopicRef, ConversationState
from modules.proc_drafts import contract as drafts

OWNER = "u-memory"
CID = "A" * 22
NEEDS_INPUT = briefing.TEXTS["needs_input"]["fr"]
UNCLEAR = memory.NUMBER_UNCLEAR["fr"]
TOOL = {"tender": "tender_status", "evaluation_max_days": "what_if_evaluation"}


class Agent:
    """A stub `ask`: records the effective requests; facts are the digit runs of the question it receives (one
    per distinct display, in order, as the real fact table does) unless `facts` is given; `bind` maps a tool
    parameter to the display of the fact it binds."""

    def __init__(self, route=None, bind=None, outcome="answered", facts=None):
        self.route, self.bind, self.outcome, self.facts = route, bind or {}, outcome, facts
        self.requests: list[BriefingRequest] = []

    def __call__(self, request, on_reply=None):
        self.requests.append(request)
        facts = self.facts
        if facts is None:
            displays = list(dict.fromkeys(re.findall(r"\d+", request.question or "")))
            facts = [Fact(token=f"⟦F{i}⟧", display=d, kind="number", source="user")
                     for i, d in enumerate(displays, start=1)]
        by_display = {f.display: f.token for f in facts}
        calls = [ToolCallRecord(tool=TOOL[param], arguments={param: by_display[display], "language": "context"},
                                ok=True) for param, display in self.bind.items()]
        if on_reply is not None:
            on_reply(AgentReply(text="t", outcome=self.outcome, route=self.route, facts=facts, tool_calls=calls))
        return BriefingReply(text="t", outcome=self.outcome, language=request.language or "fr", route=self.route,
                             model_written=False)

    @property
    def question(self):
        return self.requests[-1].question

    @property
    def topic(self):
        return self.requests[-1].topic


def remember(**fields) -> None:
    conversation.save("briefing", OWNER, CID, ConversationState(**fields))


def stored() -> ConversationState:
    turn = conversation.begin("briefing", OWNER, CID)
    assert turn.continued
    return turn.state


def turn(agent, question=None, **request):
    request.setdefault("conversation_id", CID)
    return memory.converse(BriefingRequest(question=question, **request), OWNER, agent)


# ---- what a follow-up inherits -------------------------------------------------------------------------------------
def test_inherited_tender_is_appended_as_digits():
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": "12"})
    reply = turn(agent, "Et concernant ce même marché, quelles sont les prochaines étapes ?")
    assert agent.question == "Et concernant ce même marché, quelles sont les prochaines étapes ? (12)"
    assert reply.conversation_id == CID and reply.outcome == "answered"
    assert stored().tender == 12


def test_correction_reuses_topic():
    remember(tender=12, topic="save_tender")
    agent = Agent("save_tender", {"tender": "15"})
    turn(agent, "Non, je voulais dire le marché 15.")
    assert agent.topic == "save_tender" and agent.question == "Non, je voulais dire le marché 15."
    assert stored().tender == 15 and stored().topic == "save_tender"


def test_explicit_topic_beats_stored_topic():
    remember(tender=12, topic="tender")
    agent = Agent("portfolio")
    turn(agent, "Non, autre chose", topic="portfolio")
    assert agent.topic == "portfolio"
    assert agent.question == "Non, autre chose"  # a route that needs no number gets no suffix
    assert stored().topic == "portfolio" and stored().tender == 12


def test_missing_tender_asks_without_agent():
    agent = Agent("tender", {"tender": "12"})
    reply = turn(agent, "Et pour ce même marché, quelles sont les étapes ?", conversation_id=None)
    assert agent.requests == []
    assert reply.outcome == "needs_input" and reply.text == NEEDS_INPUT and reply.conversation_id is not None


@pytest.mark.parametrize("question", ["Non, le 15", "Non, 5000"])
def test_bare_correction_asks_without_agent(question):
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": "12"})
    reply = turn(agent, question)
    assert agent.requests == []
    assert reply.outcome == "needs_input" and reply.text == UNCLEAR
    assert stored() == ConversationState(tender=12, topic="tender")


@pytest.mark.parametrize("question", ["Non, 5000 DT.", "Non, le marché 5000 DT."])
def test_amount_in_follow_up_asks_without_agent(question):
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": "5000"})
    reply = turn(agent, question)
    assert agent.requests == []
    assert reply.outcome == "needs_input" and reply.text == UNCLEAR
    assert stored() == ConversationState(tender=12, topic="tender")


def test_unclear_text_in_arabic():
    remember(tender=12, topic="tender")
    reply = turn(Agent(), "لا، 5000")
    assert reply.outcome == "needs_input" and reply.text == memory.NUMBER_UNCLEAR["ar"] and reply.language == "ar"


def test_fresh_amount_tender_leaves_state_unchanged():
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": "5000"})
    reply = turn(agent, "Quel est l'état du marché 5000 DT ?")
    assert len(agent.requests) == 1 and reply.outcome == "answered"
    assert stored() == ConversationState(tender=12, topic="tender")
    assert "5000" not in conversation.begin("briefing", OWNER, CID).state.model_dump_json()


def test_article_number_is_not_unclear():
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": "12"})
    reply = turn(agent, "Et pour ce même marché, que dit l'article 50 ?")
    assert len(agent.requests) == 1 and reply.text != UNCLEAR and reply.outcome == "answered"
    assert agent.question.endswith("? (12)")
    assert stored().tender == 12


def test_article_number_bound_as_tender_is_refused():
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": "50"})
    reply = turn(agent, "Et pour ce même marché, que dit l'article 50 ?")
    assert reply.outcome == "needs_input" and reply.text == UNCLEAR
    assert stored() == ConversationState(tender=12, topic="tender")


# ---- the suffix is the one digit run the guard can name ---------------------------------------------------------
QUESTION_COLLISION = "Et concernant ce marché, après 12 jours ou 20 jours ?"


@pytest.mark.parametrize("chosen", ["12", "20"])
def test_suffix_collision_never_misbinds(chosen):
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": chosen})
    reply = turn(agent, QUESTION_COLLISION)
    assert agent.question == QUESTION_COLLISION  # the question already holds 12: no suffix
    assert reply.outcome == "needs_input" and reply.text == UNCLEAR
    assert stored() == ConversationState(tender=12, topic="tender")


def test_suffix_collision_what_if_admitted_only_by_its_day_cue():
    remember(tender=12, topic="tender")
    agent = Agent("what_if", {"evaluation_max_days": "12"})
    reply = turn(agent, QUESTION_COLLISION)
    assert reply.outcome == "answered"
    assert stored().evaluation_max_days == 12 and stored().tender == 12 and stored().topic == "what_if"


def test_suffix_token_found_by_display_not_order():
    remember(tender=12, topic="tender")
    question = "Et pour ce même marché, que dit l'article 50 ?"
    facts = [Fact(token="⟦F1⟧", display="12", kind="number", source="user"),
             Fact(token="⟦F2⟧", display="50", kind="number", source="user")]  # the suffix is not the last fact
    agent = Agent("tender", {"tender": "12"}, facts=facts)
    assert turn(agent, question).outcome == "answered"
    assert stored().tender == 12
    other = Agent("tender", {"tender": "50"}, facts=facts)
    assert turn(other, question).outcome == "needs_input"
    assert stored().tender == 12


def test_suffix_fact_must_come_from_the_user():
    remember(tender=12, topic="tender")
    facts = [Fact(token="⟦F1⟧", display="12", kind="number", source="tool", tool="x", path="summary")]
    agent = Agent("tender", {"tender": "12"}, facts=facts)
    assert turn(agent, "Et pour ce même marché, quelles sont les étapes ?").outcome == "needs_input"


# ---- stored = used -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("chosen, outcome, tender", [("20", "needs_input", 12), ("15", "answered", 15)])
def test_stored_tender_is_the_one_the_tool_used(chosen, outcome, tender):
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": chosen})
    reply = turn(agent, "Non, marché 15, pour 20 jours")
    assert reply.outcome == outcome
    assert stored().tender == tender != 20


@pytest.mark.parametrize("chosen, tender", [("12", 12), ("20", None)])
def test_tender_and_duration_in_one_question(chosen, tender):
    remember(tender=7, topic="tender")
    agent = Agent("tender", {"tender": chosen})
    turn(agent, "Quel est l'état du marché 12 dans 20 jours ?")
    assert stored().tender == tender and stored().topic == "tender"


def test_uncued_number_is_not_stored():
    remember(tender=7, topic="tender")
    agent = Agent("tender", {"tender": "12"})
    reply = turn(agent, "Quel est l'état du 12 ?")
    assert reply.outcome == "answered"
    assert stored().tender is None and stored().lot is None
    fresh = turn(Agent("tender", {"tender": "12"}), "Quel est l'état du 12 ?", conversation_id=None)
    assert fresh.conversation_id != CID


def test_stored_tender_clears_its_lot_when_it_changes():
    remember(tender=12, lot=2, topic="tender")
    turn(Agent("tender", {"tender": "15"}), "Quel est l'état du marché 15 ?")
    assert stored().tender == 15 and stored().lot is None


def test_correction_on_what_if_keeps_duration():
    remember(tender=12, evaluation_max_days=30, topic="what_if")
    agent = Agent("what_if", {"evaluation_max_days": "30"})
    reply = turn(agent, "Non")
    assert agent.topic == "what_if" and agent.question == "Non (30)"
    assert reply.outcome == "answered" and stored().evaluation_max_days == 30 and stored().tender == 12


def test_inherited_tender_bound_as_duration_is_refused():
    remember(tender=12, evaluation_max_days=30, topic="tender")
    agent = Agent("what_if", {"evaluation_max_days": "12"})  # the model routes to what_if and binds the suffix
    reply = turn(agent, "Et concernant ce marché, que se passerait-il ?")
    assert agent.question.endswith("? (12)")
    assert reply.outcome == "needs_input" and reply.text == UNCLEAR
    assert stored() == ConversationState(tender=12, evaluation_max_days=30, topic="tender")


def test_inherited_duration_bound_as_tender_is_refused():
    remember(tender=12, evaluation_max_days=30, topic="what_if")
    agent = Agent("tender", {"tender": "30"})
    reply = turn(agent, "Non")
    assert agent.question == "Non (30)" and reply.outcome == "needs_input"
    assert stored() == ConversationState(tender=12, evaluation_max_days=30, topic="what_if")


def test_one_inherited_number_per_turn():
    remember(tender=12, evaluation_max_days=30, topic="what_if")
    agent = Agent("what_if", {"evaluation_max_days": "30"})
    turn(agent, "Non")
    assert agent.question == "Non (30)"
    agent = Agent("tender")
    turn(agent, "Non", topic="tender")
    assert agent.question == "Non (12)" and agent.topic == "tender"
    agent = Agent("alerts")
    turn(agent, "Et ensuite ?")  # a model-routed turn: the tender only, never a duration
    assert agent.question == "Et ensuite ? (12)" and agent.topic is None


def test_no_suffix_when_the_question_names_its_own_tender():
    remember(tender=12, topic="tender")
    agent = Agent("tender", {"tender": "15"})
    turn(agent, "Et le marché 15 ?")
    assert agent.question == "Et le marché 15 ?"
    assert stored().tender == 15


def test_failed_outcome_keeps_previous_state():
    remember(tender=12, topic="tender")
    for outcome in ("needs_input", "tool_failed", "unavailable", "refused"):
        reply = turn(Agent("save_all", {}, outcome=outcome), "Quels marchés sauver ?")
        assert reply.outcome == outcome
        assert stored() == ConversationState(tender=12, topic="tender")


def test_other_route_keeps_tender_and_duration():
    remember(tender=12, evaluation_max_days=30, topic="tender")
    turn(Agent("alerts"), "Quelles sont les alertes ?")
    assert stored() == ConversationState(tender=12, evaluation_max_days=30, topic="alerts")


def test_language_request_is_sticky():
    agent = Agent("alerts")
    first = turn(agent, "Quelles sont les alertes ?", conversation_id=None, language="ar")
    assert agent.requests[-1].language == "ar"
    cid = first.conversation_id
    second = turn(agent, "Quelles sont les alertes ?", conversation_id=cid)  # a fresh question: language only
    assert agent.requests[-1].language == "ar" and second.conversation_id == cid
    assert agent.question == "Quelles sont les alertes ?"
    assert conversation.begin("briefing", OWNER, cid).state.language == "ar"


def test_language_in_the_question_is_stored():
    first = turn(Agent("alerts"), "Les alertes, en arabe", conversation_id=None)
    assert conversation.begin("briefing", OWNER, first.conversation_id).state.language == "ar"


def test_store_holds_references_only():
    reply = turn(Agent("tender", {"tender": "12"}), "Quel est l'état du marché 12 ? Société Zéphyr, 7654321 DT",
                 conversation_id=None)
    raw = conversation.begin("briefing", OWNER, reply.conversation_id).state.model_dump_json()
    assert ConversationState.model_validate_json(raw) == ConversationState(tender=12, topic="tender")
    assert "Zéphyr" not in raw and "7654321" not in raw


# ---- helpers -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("display, value", [
    ("12", 12), ("١٢", 12), ("12.", 12), ("12:", 12), ("012", 12), ("9999", 9999), ("12345", None),
    ("1,5", None), ("", None), ("abc", None), ("AO 12", None), ("-12", None)])
def test_int_of_display(display, value):
    assert memory._int_of_display(display) == value


def test_topic_only_question_is_built_with_the_suffix():
    request = BriefingRequest(topic="tender")
    effective, appended = memory._with_suffix(request, "tender", "fr", "12")
    assert appended and effective.question == f"{briefing.TOPIC_QUESTIONS['tender']['fr']} (12)"
    effective, appended = memory._with_suffix(request, "tender", "aeb", "12")
    assert appended and effective.question == f"{briefing.TOPIC_QUESTIONS['tender']['ar']} (12)"
    effective, appended = memory._with_suffix(request, "tender", "fr", None)
    assert not appended and effective.question is None


def test_suffix_is_skipped_when_the_question_is_at_the_limit():
    request = BriefingRequest(question="x" * memory.MAX_QUESTION_CHARS)
    effective, appended = memory._with_suffix(request, None, None, "12")
    assert not appended and effective.question == request.question


def test_topic_literals_match_conversation_refs():
    assert get_args(BriefingTopic) == get_args(BriefingTopicRef)


# ---- the reminder path -----------------------------------------------------------------------------------------------
def test_reminder_path_has_no_conversation(monkeypatch):
    now = datetime(2026, 11, 28, 9, 0)
    alert = contracts.StoredAlert(
        id=7100, alert_key="901.1:j120", lot_id="901.1", n=901, milestone="j120", level="overdue",
        due=date(2026, 11, 20), days_left=-8, rule_id="offer_validity_j120", kind="contractual",
        rule_status="active", source="Tracking sheet: opening + 1 + 120 days", message="invented",
        audience=["procurement_officer"], status="new", first_raised_at=now, last_seen_at=now)
    monkeypatch.setenv("DRAFTS_STORE", "memory")
    get_settings.cache_clear()
    drafts.reset_memory_store_for_tests()
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [alert])
    monkeypatch.setattr(memory, "converse", lambda *a, **k: pytest.fail("a reminder carries no conversation"))
    try:
        reply = service.brief(BriefingRequest(reminder_alert_id=7100), actor_id=OWNER,
                              actor_roles=frozenset({"director_general"}))
    finally:
        drafts.reset_memory_store_for_tests()
        get_settings.cache_clear()
    assert reply.outcome == "draft_prepared" and reply.conversation_id is None


def test_request_rejects_a_malformed_conversation_id():
    for bad in ("short", "A" * 21, "A" * 23, "A:" + "B" * 20):
        with pytest.raises(ValueError):
            BriefingRequest(question="Et ensuite ?", conversation_id=bad)
