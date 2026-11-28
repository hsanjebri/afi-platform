"""Tests for the briefing DG out-of-scope early exit (issue #158).

Guarantees:
- An off-topic question returns outcome="out_of_scope" immediately.
- Neither agent.run nor any tool function is called.
- Neither any drafts function is called.
- The reply language matches the detected question language.
- An in-scope question still reaches agent.run normally.
"""
import pytest

from modules.agent import contract as agent
from modules.proc_assistant import briefing, grounding, service, tools
from modules.proc_assistant.contract import BriefingRequest
from modules.proc_drafts import contract as drafts

# reuse the stub helper pattern from test_service.py
def _stub_run(monkeypatch):
    """Replace agent.run with a spy that records calls and returns a minimal answered reply."""
    from modules.agent.contract import AgentReply
    calls = []

    def run(spec, request):
        calls.append((spec, request))
        from modules.proc_assistant.tests.test_service import FACTS, CLEAN, TRACE
        return AgentReply(text=CLEAN, outcome="answered", route="at_risk",
                          facts=FACTS, trace=TRACE)

    monkeypatch.setattr(agent, "run", run)
    return calls


def _spy_tools(monkeypatch):
    """Record any call to the tool layer; must remain empty on off-topic questions."""
    calls = []
    for name in ("lots_at_risk", "tender_status", "save_tender_options",
                 "save_all_options", "commission_schedule",
                 "what_if_evaluation", "current_alerts", "open_portfolio"):
        monkeypatch.setattr(tools, name, lambda *a, _n=name, **k: calls.append(_n))
    return calls


def _spy_drafts(monkeypatch):
    calls = []
    for name in ("reminder_from_alert", "create_draft", "edit_draft",
                 "validate_draft", "discard_draft"):
        monkeypatch.setattr(drafts, name, lambda *a, _n=name, **k: calls.append(_n))
    return calls


def ask(question, **kw):
    return service.brief(
        BriefingRequest(question=question, **kw),
        actor_id="u1", actor_roles=frozenset({"finance"}),
    )


# ---------------------------------------------------------------------------
# Off-topic → immediate refusal, no agent.run, no tool, no draft
# ---------------------------------------------------------------------------

OFF_TOPIC_CASES = [
    # (question, expected_reply_language)
    ("Peux-tu résoudre 2x + 5 = 15 ?", "fr"),
    ("Quelle est la météo à Tunis ?", "fr"),
    ("Donne-moi une recette de couscous.", "fr"),
    ("Écris-moi un poème sur le printemps.", "fr"),
    ("Quel est le résultat du match de foot ?", "fr"),
    ("هل يمكنك حل المعادلة x + 5 = 15 ؟", "ar"),
    ("ما هو طقس تونس غداً ؟", "ar"),
    ("Can you solve 2x + 5 = 15?", "fr"),   # English falls back to French
    ("What is the weather in Tunis?", "fr"),
]


@pytest.mark.parametrize("question, expected_lang", OFF_TOPIC_CASES)
def test_off_topic_returns_out_of_scope_outcome(monkeypatch, question, expected_lang):
    run_calls = _stub_run(monkeypatch)
    reply = ask(question)
    assert reply.outcome == "out_of_scope"
    assert reply.model_written is False
    assert reply.language == expected_lang
    assert reply.route is None
    assert run_calls == [], "agent.run must not be called for off-topic questions"


@pytest.mark.parametrize("question, _lang", OFF_TOPIC_CASES)
def test_off_topic_calls_no_tool(monkeypatch, question, _lang):
    _stub_run(monkeypatch)
    tool_calls = _spy_tools(monkeypatch)
    ask(question)
    assert tool_calls == [], f"tool called for off-topic question: {question!r}"


@pytest.mark.parametrize("question, _lang", OFF_TOPIC_CASES)
def test_off_topic_calls_no_draft_function(monkeypatch, question, _lang):
    _stub_run(monkeypatch)
    draft_calls = _spy_drafts(monkeypatch)
    ask(question)
    assert draft_calls == [], f"draft function called for off-topic question: {question!r}"


@pytest.mark.parametrize("question, _lang", OFF_TOPIC_CASES)
def test_off_topic_refusal_text_passes_grounding_check(monkeypatch, question, _lang):
    _stub_run(monkeypatch)
    reply = ask(question)
    assert grounding.grounding_problems(reply.text, []) == []


def test_off_topic_arabic_uses_arabic_text(monkeypatch):
    _stub_run(monkeypatch)
    reply = ask("ما هو طقس تونس غداً ؟")
    assert reply.language == "ar"
    # The refusal text must contain Arabic characters
    assert any("\u0600" <= ch <= "\u06ff" for ch in reply.text)


def test_off_topic_with_explicit_language_override(monkeypatch):
    """An explicit language override is respected even on an off-topic question."""
    _stub_run(monkeypatch)
    reply = ask("What is the weather in Tunis?", language="ar")
    assert reply.outcome == "out_of_scope"
    assert reply.language == "ar"


# ---------------------------------------------------------------------------
# In-scope boundary cases — agent.run must still be called
# ---------------------------------------------------------------------------

IN_SCOPE_CASES = [
    "Calcule la pénalité pour 10 jours de retard sur un marché de 200 000 dinars.",
    "Combien de jours reste-t-il avant le J120 du marché 12 ?",
    "Quel article fixe le délai de 15 jours ?",
    "Quels marchés sont à risque ?",
    "ما هي الصفقات المعرضة للخطر ؟",
]


@pytest.mark.parametrize("question", IN_SCOPE_CASES)
def test_in_scope_question_reaches_agent_run(monkeypatch, question):
    from modules.proc_assistant.tests.test_service import FACTS, OUTPUT
    monkeypatch.setattr(tools, "lots_at_risk", lambda language: OUTPUT)
    run_calls = _stub_run(monkeypatch)
    reply = ask(question)
    assert reply.outcome != "out_of_scope", (
        f"in-scope question was wrongly refused: {question!r}"
    )
    assert run_calls, "agent.run must be called for in-scope questions"
