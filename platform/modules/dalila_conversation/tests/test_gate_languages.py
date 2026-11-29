"""The gate refuses a number written in words in German and Turkish, and passes a clean introduction."""
import pytest

from modules.agent.contract import AgentReply
from modules.dalila_conversation import gate, memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_conversation.texts import TEXTS
from modules.dalila_tools import contract as tools

CONTEXT = {"zone_code": 1, "governorate_id": 10, "state_code": None, "nature_code": None, "min_area": None,
           "max_area": None, "requested_area": 5000, "top": 3}
CLEAN = {"en": "Here are the lots closest to your request.",
         "de": "Hier sind die Grundstücke, die Ihrer Anfrage am nächsten kommen.",
         "tr": "İşte isteğinize en yakın parseller."}
SPELLED = {"de": "Drei passende Grundstücke", "tr": "Üç parsel"}


@pytest.fixture
def ranking():
    with using(world()):
        return tools.rank_lots(**CONTEXT)


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_a_clean_introduction_is_accepted(ranking, language):
    reply = AgentReply(text=CLEAN[language], outcome="answered", route="rank", facts=[])
    assert gate.gate_problems(CLEAN[language], reply, ranking, ranking, language) == []


@pytest.mark.parametrize("language", ["de", "tr"])
def test_a_spelled_number_is_refused_in_its_language(ranking, language):
    text = SPELLED[language]
    reply = AgentReply(text=text, outcome="answered", route="rank", facts=[])
    assert "number_word" in gate.gate_problems(text, reply, ranking, ranking, language)


@pytest.mark.parametrize("language", ["de", "tr"])
def test_a_spelled_number_reaching_the_service_falls_back_to_the_code_text(monkeypatch, language):
    stub_agent(monkeypatch, text=SPELLED[language])
    memory.save(DEVICE, "c" * 32, DialogueState(step="area", governorate_id=10, zone_code=1))
    with using(world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id="c" * 32, text="5000",
                                                 language=language))
    assert reply.text == TEXTS["intro_fallback"][language]
    assert (reply.model_written, reply.outcome) == (False, "fallback")
    assert "number_word" in reply.grounding_problems
