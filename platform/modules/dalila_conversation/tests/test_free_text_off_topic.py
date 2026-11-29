"""An off-topic question is refused politely, with no tool call; an unknown one is restated (#297, #158's approach)."""
import pytest

from modules.dalila_conversation.route_free_text import _ROUTE_DESCRIPTIONS
from modules.dalila_conversation.free_texts import FREE_TEXTS
from modules.dalila_conversation.tests.conversation_helpers import stub_agent
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask, scripted_router


OFF_TOPIC = f"hors sujet : {_ROUTE_DESCRIPTIONS['hors sujet']}"


@pytest.mark.parametrize("language", ["fr", "ar", "en", "de", "tr"])
def test_off_topic_text_exists_in_every_language_and_states_no_figure(language):
    text = FREE_TEXTS["out_of_scope"][language]
    assert text.strip() and not any(ch.isdigit() for ch in text)


@pytest.mark.parametrize("step", list(STEPS))
def test_off_topic_is_refused_politely_without_a_tool_call(monkeypatch, step):
    calls = stub_agent(monkeypatch)
    scripted_router(monkeypatch, OFF_TOPIC, 0.95)
    reply, state = ask("quelle est la capitale du Japon ?", state=STEPS[step], language="fr")
    assert (reply.outcome, reply.step, reply.ranked) == ("out_of_scope", step, [])
    assert reply.text == FREE_TEXTS["out_of_scope"]["fr"] and not reply.model_written
    assert calls["count"] == 0
    assert (state.step, state.governorate_id, state.zone_code) == (STEPS[step].step, STEPS[step].governorate_id,
                                                                    STEPS[step].zone_code)


def test_the_refusal_keeps_the_guided_buttons_as_shortcuts(monkeypatch):
    scripted_router(monkeypatch, OFF_TOPIC, 0.95)
    reply, _ = ask("raconte-moi une blague", state=STEPS["zone"])
    assert any(option.key.startswith("zone:") for option in reply.choices)


@pytest.mark.parametrize("probability, outcome", [(0.5, "out_of_scope"), (0.49, "restate")])
def test_refusal_needs_a_confident_decision(monkeypatch, probability, outcome):
    scripted_router(monkeypatch, OFF_TOPIC, probability)
    reply, _ = ask("raconte-moi une blague", state=STEPS["zone"])
    assert reply.outcome == outcome


def test_with_the_model_down_an_unknown_sentence_is_restated_not_refused():
    reply, _ = ask("raconte-moi une blague", state=STEPS["zone"])
    assert reply.outcome == "restate"
