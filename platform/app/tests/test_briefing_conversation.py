"""The briefing remembers a conversation, through the real inference contract, gate and meter with the in-process
fake model, the agent graph and the briefing tools. Assertions are about what the `proc_or` port was called with,
not about what the memory module returned. Every tender, name and amount here is invented."""
import re

import pytest
from fastapi.testclient import TestClient

from app.api import app
from app.tests.test_briefing_end_to_end import (  # noqa: F401  (fixtures reused as they are)
    AMOUNT, AWARDEE, DECISION_INSTRUCTION, OBJECT, ROUTE_LETTER, agent_messages, ask, clean_tracing, harness, risk_of,
    scripted, world,
)
from modules.identity import contract as identity
from modules.identity.contract import SESSION_COOKIE
from modules.identity.testing import add_account, use_memory_identity
from modules.inference.runtime import use_runtime
from modules.proc_conversation import service as conversation_service
from modules.proc_conversation.contract import ConversationState
from modules.proc_conversation.store import MemoryConversationStore
from modules.proc_or import contract as or_contract

ACTOR = "u-e2e"  # the actor the shared `ask` helper uses
DRAFT = "reply:Voici la situation.\n⟦F2⟧\n⟦F3⟧\nÀ suivre."
DRAFT_AR = "reply:هذه هي الوضعية.\n⟦F2⟧\n⟦F3⟧\nمع المتابعة."
FOLLOW_UP_FR = "Et concernant ce même marché, quelles sont les prochaines étapes ?"
CORRECTION_FR = "Non, je voulais dire le marché 15."
STATUS_FR = "Quel est l'état du marché 12 ?"
STATUS_AR = "ما هي وضعية الصفقة 12 ؟"
FOLLOW_UP_AR = "وبالنسبة لنفس الصفقة، ما هي الخطوات القادمة ؟"
CORRECTION_AR = "لا، قصدي الصفقة 15."


@pytest.fixture(autouse=True)
def tenders_12_and_15(world, monkeypatch):
    """Tenders 12 and 15 join the invented world; the port records every tender it is asked for."""
    world.risks += [risk_of(12, 0.4), risk_of(15, 0.7)]
    world.asked = []
    real = world.tender

    def recording(n, settings=None):
        world.asked.append(n)
        return real(n, settings)
    monkeypatch.setattr(or_contract, "tender_risk", recording)
    return world


def stored_raw(cid, actor=ACTOR):
    return conversation_service.store().get(conversation_service.key("briefing", actor, cid))


def stored_state(cid, actor=ACTOR):
    return ConversationState.model_validate_json(stored_raw(cid, actor))


def three_turns(rt, questions):
    cid, replies = None, []
    for question in questions:
        reply = ask(rt, question, conversation_id=cid)
        cid = reply.conversation_id
        replies.append(reply)
    return replies


# ---- the dialogues ---------------------------------------------------------------------------------------------------
def dialogue(harness, world, language, questions, draft):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", draft, f"reply:{ROUTE_LETTER['tender']}", draft, draft)
    first, second, third = three_turns(rt, questions)
    assert world.asked == [12, 12, 15]  # the port was called with 12, again with 12, then with 15
    for reply in (first, second, third):
        assert reply.outcome == "answered" and reply.route == "tender" and reply.language == language
    assert first.conversation_id == second.conversation_id == third.conversation_id
    assert stored_state(third.conversation_id) == ConversationState(tender=15, topic="tender")


def test_three_turn_dialogue_fr(harness, world):
    dialogue(harness, world, "fr", (STATUS_FR, FOLLOW_UP_FR, CORRECTION_FR), DRAFT)


def test_three_turn_dialogue_ar(harness, world):
    dialogue(harness, world, "ar", (STATUS_AR, FOLLOW_UP_AR, CORRECTION_AR), DRAFT_AR)


def test_follow_up_calls_the_tool_again(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT, f"reply:{ROUTE_LETTER['tender']}", DRAFT)
    first, second = three_turns(rt, (STATUS_FR, FOLLOW_UP_FR))
    assert world.asked == [12, 12]
    assert first.outcome == second.outcome == "answered"
    rt.meter.flush(2.0)
    assert len(rt.test_sink.rows) == 4  # route and draft, twice: nothing is cached from the first turn


def test_follow_up_without_stored_tender_asks(harness, world):
    rt = scripted(harness)
    reply = ask(rt, FOLLOW_UP_FR)
    assert reply.outcome == "needs_input" and reply.route is None and reply.conversation_id is not None
    assert world.asked == [] and rt.test_adapter.sent == []  # no tool and no model


def test_new_conversation_starts_empty(harness, world):
    rt = scripted(harness)
    foreign = "B" * 22
    reply = ask(rt, FOLLOW_UP_FR, conversation_id=foreign)
    assert reply.outcome == "needs_input" and reply.conversation_id not in (None, foreign)
    assert world.asked == [] and rt.test_adapter.sent == []


def test_expired_conversation_behaves_like_new(harness, world, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(conversation_service, "_memory_store", MemoryConversationStore(lambda: now[0]))
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT, f"reply:{ROUTE_LETTER['tender']}", DRAFT)
    first = ask(rt, STATUS_FR)
    cid = first.conversation_id
    now[0] += 30 * 60 - 1  # one second before the idle expiry: alive
    alive = ask(rt, FOLLOW_UP_FR, conversation_id=cid)
    assert alive.outcome == "answered" and alive.conversation_id == cid and world.asked == [12, 12]
    now[0] += 30 * 60  # idle for the whole TTL: gone
    gone = ask(rt, FOLLOW_UP_FR, conversation_id=cid)
    assert gone.outcome == "needs_input" and gone.conversation_id != cid and world.asked == [12, 12]


# ---- an amount never becomes a tender --------------------------------------------------------------------------------
@pytest.mark.parametrize("question", ["Non, 5000 DT.", "Non, 5000", "Non, le marché 5000 DT."])
def test_amount_correction_never_binds(harness, world, question):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT)
    cid = ask(rt, STATUS_FR).conversation_id
    sent = len(rt.test_adapter.sent)
    reply = ask(rt, question, conversation_id=cid)
    assert reply.outcome == "needs_input" and reply.conversation_id == cid
    assert world.asked == [12] and len(rt.test_adapter.sent) == sent  # no port and no model call for 5000
    assert stored_state(cid) == ConversationState(tender=12, topic="tender")
    assert "5000" not in stored_raw(cid)


def test_fresh_amount_question_leaves_state_unchanged(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT, f"reply:{ROUTE_LETTER['tender']}", DRAFT)
    cid = ask(rt, STATUS_FR).conversation_id
    ask(rt, "Quel est l'état du marché 5000 dinars ?", conversation_id=cid)
    assert world.asked == [12, 5000]  # answered as today
    assert stored_state(cid) == ConversationState(tender=12, topic="tender")
    assert "5000" not in stored_raw(cid)


# ---- what is stored and what a model sees ----------------------------------------------------------------------------
def test_stored_state_holds_no_text(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT)
    question = f"Quel est l'état du marché 12 ? {AWARDEE}, {OBJECT}, estimé à {AMOUNT} DT, ref REF-ZX-0042"
    cid = ask(rt, question).conversation_id
    raw = stored_raw(cid)
    assert ConversationState.model_validate_json(raw) == ConversationState(tender=12, topic="tender")
    for fragment in (AWARDEE, "Zéphyr", OBJECT, "pupitres", AMOUNT, "7654321", "REF-ZX", "estimé"):
        assert fragment not in raw


def test_prompts_carry_no_inherited_digit(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT, f"reply:{ROUTE_LETTER['tender']}", DRAFT, DRAFT)
    three_turns(rt, (STATUS_FR, FOLLOW_UP_FR, CORRECTION_FR))
    assert len(rt.test_adapter.sent) >= 5 and world.asked == [12, 12, 15]
    raw = "\n".join(text for call in rt.test_adapter.sent for text in call)
    blob = "\n".join(agent_messages(rt))
    outside = re.sub("⟦F[1-9][0-9]{0,2}⟧", "", blob)
    assert not any(ch.isdigit() or ch.isnumeric() for ch in outside)
    assert "12" not in raw.replace("⟦F12⟧", "") and "15" not in raw
    assert DECISION_INSTRUCTION in raw


# ---- through the route ------------------------------------------------------------------------------------------------
def signed_in(repo, roles=("director_general",)):
    user, password = add_account(repo, list(roles))
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, identity.login(user.email, password).token)
    return client, user


def test_route_returns_and_accepts_conversation_id(harness, world, monkeypatch):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT, f"reply:{ROUTE_LETTER['tender']}", DRAFT)
    client, user = signed_in(use_memory_identity(monkeypatch))
    with use_runtime(rt):
        first = client.post("/assistant/briefing", json={"question": STATUS_FR})
        cid = first.json()["conversation_id"]
        second = client.post("/assistant/briefing", json={"question": FOLLOW_UP_FR, "conversation_id": cid})
        malformed = client.post("/assistant/briefing", json={"question": FOLLOW_UP_FR, "conversation_id": "bad:id"})
    assert first.status_code == 200 and re.fullmatch(r"[A-Za-z0-9_-]{22}", cid)
    assert second.status_code == 200 and second.json()["conversation_id"] == cid
    assert second.json()["outcome"] == "answered" and world.asked == [12, 12]
    assert malformed.status_code == 422
    assert stored_state(cid, user.id) == ConversationState(tender=12, topic="tender")


def test_other_users_id_starts_empty(harness, world, monkeypatch):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", DRAFT)
    repo = use_memory_identity(monkeypatch)
    alice, _ = signed_in(repo)
    mallory, mallory_user = signed_in(repo)
    with use_runtime(rt):
        cid = alice.post("/assistant/briefing", json={"question": STATUS_FR}).json()["conversation_id"]
        stolen = mallory.post("/assistant/briefing", json={"question": FOLLOW_UP_FR, "conversation_id": cid})
    body = stolen.json()
    assert stolen.status_code == 200 and body["outcome"] == "needs_input"
    assert body["conversation_id"] != cid  # never echoed
    assert world.asked == [12]  # only alice's own first question reached the port
    assert stored_raw(cid, mallory_user.id) is None  # nothing under the other user's key for that id
