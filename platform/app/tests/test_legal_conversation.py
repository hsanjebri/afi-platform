"""The legal assistant remembers a conversation through the real route, the real conversation module and the in-memory
store. Assertions are about what the tender port was asked for and what the store holds, not about the memory module's
own return values. Every tender, article, name and amount here is invented."""
from dataclasses import replace
from decimal import Decimal
from datetime import datetime

import pytest

from app.api import app
from modules.agent.contract import AgentReply
from modules.identity.testing import add_account, signed_in_client, use_memory_identity
from modules.proc_contracts.contract import TenderLot
from modules.proc_conversation import service as conversation_service
from modules.proc_conversation.contract import ConversationState
from modules.proc_conversation.store import MemoryConversationStore
from modules.proc_legal_assistant import service
from modules.proc_legal_assistant.ports import default_ports
from modules.proc_legal_assistant.texts import fmt_amount

URL = "/assistant/ask"
RESET = "/assistant/conversations/reset"
STATUS_FR = "Où en est le marché 12 ?"
FOLLOW_UP_FR = "Et pour ce même marché, que dit l'article 50 ?"
CORRECTION_FR = "Non, je voulais dire le marché 15."
STATUS_AR = "أين وصلت الصفقة 12 ؟"
FOLLOW_UP_AR = "وبالنسبة لنفس الصفقة، ماذا يقول الفصل 50 ؟"
CORRECTION_AR = "لا، قصدي الصفقة 15."
WORKS_FR = "Quelle procédure pour 350 000 DT, travaux ?"


class Risk:
    risk_display = "12 % (simulé)"


def _runner(spec, request):
    return AgentReply(text="x", outcome="unavailable")


def _lot(n):
    return TenderLot(id=f"{n}.1", n=n, lot_index=1, status="published", kind="works", opening=datetime(2026, 3, 2))


@pytest.fixture
def asked(monkeypatch):
    """Tenders 12, 15 and 5000 exist (5000 so that binding an amount would succeed); the tender port records every number it is asked for."""
    calls = []

    def get_tender(n):
        calls.append(n)
        return [_lot(n)] if n in (12, 15, 5000) else []

    ports = replace(default_ports(), list_texts=lambda: [], get_article=lambda *a, **k: None, get_tender=get_tender,
                    tender_risk=lambda n: Risk(), search=lambda *a, **k: [])
    monkeypatch.setattr(service, "default_ports", lambda: ports)
    monkeypatch.setattr(service, "DEFAULT_RUNNER", _runner)
    return calls


@pytest.fixture
def repo(monkeypatch):
    return use_memory_identity(monkeypatch)


def _signed_in(repo, roles=("procurement_officer",)):
    from fastapi.testclient import TestClient
    from modules.identity import contract as identity
    from modules.identity.contract import SESSION_COOKIE
    user, password = add_account(repo, list(roles))
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, identity.login(user.email, password).token)
    return client, user


def _ask(client, question, cid=None, language=None):
    body = {"question": question}
    if language is not None:
        body["language"] = language
    if cid is not None:
        body["conversation_id"] = cid
    r = client.post(URL, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _raw(cid, user):
    return conversation_service.store().get(conversation_service.key("legal", user.id, cid))


def _state(cid, user):
    return ConversationState.model_validate_json(_raw(cid, user))


def _dialogue(repo, asked, questions, language=None):
    client, user = _signed_in(repo)
    cid, replies = None, []
    for question in questions:
        reply = _ask(client, question, cid, language)
        cid = reply["conversation_id"]
        replies.append(reply)
    return replies, cid, user


# ---- the dialogues ---------------------------------------------------------------------------------------------------
def test_three_turn_dialogue_fr(repo, asked):
    (first, second, third), cid, user = _dialogue(repo, asked, (STATUS_FR, FOLLOW_UP_FR, CORRECTION_FR))
    assert first["sections"] == ["tender"] and second["sections"] == ["tender", "article"]
    assert third["sections"] == ["tender", "article"]
    assert all(r["outcome"] == "answered" and r["language"] == "fr" for r in (first, second, third))
    assert first["conversation_id"] == second["conversation_id"] == third["conversation_id"]
    assert asked == [12, 12, 15]  # the tender port was called with 12, again with 12, then with 15
    assert _state(cid, user) == ConversationState(tender=15, article="50", sections=("tender", "article"))


def test_three_turn_dialogue_ar(repo, asked):
    (first, second, third), cid, user = _dialogue(repo, asked, (STATUS_AR, FOLLOW_UP_AR, CORRECTION_AR), "ar")
    assert first["sections"] == ["tender"] and second["sections"] == ["tender", "article"]
    assert third["sections"] == ["tender", "article"]
    assert all(r["outcome"] == "answered" and r["language"] == "ar" for r in (first, second, third))
    assert asked == [12, 12, 15]
    assert _state(cid, user) == ConversationState(tender=15, article="50", sections=("tender", "article"))


def test_arabizi_procedure_question_through_api(repo, asked):
    """An arabizi question reaches the procedure route with the exact amount and is answered in Arabic."""
    client, _ = _signed_in(repo)
    reply = _ask(client, "chnowa el procedure mta3 safka ta3 achghal b 350 alf dinar?", language="fr")
    assert reply["outcome"] == "answered" and "procedure" in reply["sections"] and reply["language"] == "ar"
    amount = next(s for s in reply["sentences"] if s["kind"] == "amount")
    assert fmt_amount(Decimal("350000"), "ar") in amount["text"]
    assert asked == []  # 350 and 350000 are amounts: no tender was looked up


def test_nature_dialogue_fr(repo, asked):
    client, user = _signed_in(repo)
    first = _ask(client, WORKS_FR)
    cid = first["conversation_id"]
    assert first["outcome"] == "answered" and first["sections"] == ["procedure"]
    second = _ask(client, "Et pour 90 000 DT ?", cid)
    assert second["outcome"] == "answered" and second["sections"] == ["procedure"]
    assert any("travaux" in s["text"] for s in second["sentences"] if s["kind"] == "category")  # works inherited
    third = _ask(client, "Et pour des fournitures ?", cid)
    assert third["outcome"] == "needs_input" and third["reason"] == "amount_missing"
    assert third["conversation_id"] == cid
    assert asked == []  # no tender was involved


def test_follow_up_without_stored_tender_asks(repo, asked):
    client, user = _signed_in(repo)
    reply = _ask(client, "Et ce même marché ?")
    assert reply["outcome"] == "needs_input" and reply["reason"] == "target_missing"
    assert reply["conversation_id"] and asked == []
    assert _state(reply["conversation_id"], user) == ConversationState()


def test_follow_up_recomputes_tender_facts(repo, asked):
    client, _ = _signed_in(repo)
    first = _ask(client, STATUS_FR)
    second = _ask(client, "Et ce même marché, quel est son statut ?", first["conversation_id"])
    assert second["outcome"] == "answered" and second["sections"] == ["tender"]
    assert asked == [12, 12]  # the port is asked again; nothing is replayed from the first turn
    assert {"tender_status", "tender_j120"} <= {s["kind"] for s in second["sentences"]}
    assert "tender_risk" in {s["kind"] for s in second["sentences"]}


# ---- isolation, reset, expiry ------------------------------------------------------------------------------------------
def test_other_users_id_starts_empty(repo, asked):
    alice, _ = _signed_in(repo)
    mallory, mallory_user = _signed_in(repo)
    cid = _ask(alice, STATUS_FR)["conversation_id"]
    stolen = _ask(mallory, "Et ce même marché ?", cid)
    assert stolen["outcome"] == "needs_input" and stolen["reason"] == "target_missing"
    assert stolen["conversation_id"] != cid  # never echoed
    assert asked == [12]  # only alice's own first question reached the port
    assert _raw(cid, mallory_user) is None


def test_reset_then_follow_up_asks(repo, asked):
    client, user = _signed_in(repo)
    cid = _ask(client, STATUS_FR)["conversation_id"]
    assert _raw(cid, user) is not None
    r = client.post(RESET, json={"assistant": "legal", "conversation_id": cid})
    assert r.status_code == 204 and r.content == b""
    assert _raw(cid, user) is None
    after = _ask(client, "Et ce même marché ?", cid)
    assert after["outcome"] == "needs_input" and after["reason"] == "target_missing"
    assert after["conversation_id"] != cid and asked == [12]


def test_expired_conversation_behaves_like_new(repo, asked, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(conversation_service, "_memory_store", MemoryConversationStore(lambda: now[0]))
    client, _ = _signed_in(repo)
    cid = _ask(client, STATUS_FR)["conversation_id"]
    now[0] += 30 * 60 - 1  # one second before the idle expiry: alive
    alive = _ask(client, "Et ce même marché ?", cid)
    assert alive["outcome"] == "answered" and alive["conversation_id"] == cid and asked == [12, 12]
    now[0] += 30 * 60  # idle for the whole TTL: gone
    gone = _ask(client, "Et ce même marché ?", cid)
    assert gone["outcome"] == "needs_input" and gone["conversation_id"] != cid and asked == [12, 12]


def test_malformed_conversation_id_is_422(repo, asked):
    client, _ = _signed_in(repo)
    r = client.post(URL, json={"question": STATUS_FR, "conversation_id": "bad:id"})
    assert r.status_code == 422 and asked == []


# ---- an amount never becomes a tender --------------------------------------------------------------------------------
@pytest.mark.parametrize("question", ["Non, 5000 DT.", "Non, 5000", "Non, le marché 5000 DT.", "marché 5000 dinars",
                                      "الصفقة 5000 دينار", "el safka 5000 dt"])
def test_amount_correction_never_becomes_tender(repo, asked, question):
    client, user = _signed_in(repo)
    cid = _ask(client, STATUS_FR)["conversation_id"]
    reply = _ask(client, question, cid)
    state = _state(cid, user)
    assert state.tender == 12 and state.lot is None
    assert "5000" not in _raw(cid, user)
    if question == "Non, 5000":
        assert reply["outcome"] == "needs_input" and reply["reason"] == "number_unclear"
        assert asked == [12]
    elif question == "Non, 5000 DT.":
        assert asked == [12, 12]  # the stored tender answers the procedure for that amount; 5000 is never a tender
    else:
        # today's parser reads the tender cue: the turn is answered statelessly, so the stored 12 is what remains,
        # and 5000 is never inherited into a later turn
        assert reply["conversation_id"] == cid
        later = _ask(client, "Et ce même marché ?", cid)
        assert later["outcome"] == "answered" and asked[-1] == 12 and asked.count(5000) <= 1


# ---- what is stored --------------------------------------------------------------------------------------------------
def test_stored_state_holds_no_text_or_amount(repo, asked):
    client, user = _signed_in(repo)
    question = ("Marché 12 : société Zéphyr Mobilier SA, pupitres, estimation 7 654 321 DT, travaux, "
                "que dit l'article 50 ? ref REF-ZX-0042")
    cid = _ask(client, question)["conversation_id"]
    raw = _raw(cid, user)
    assert ConversationState.model_validate_json(raw).tender == 12
    for fragment in ("Zéphyr", "Mobilier", "pupitres", "7654321", "7 654", "654", "REF-ZX", "estimation"):
        assert fragment not in raw
