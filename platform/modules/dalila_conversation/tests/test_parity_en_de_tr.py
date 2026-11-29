"""Done when (#268): a question in English, German or Turkish gets the same ranked lots and facts as in French."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import RANKED_TOP, ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_conversation.texts import TEXTS

LANGUAGES = ["fr", "en", "de", "tr"]
INTROS = {
    "fr": "Voici les lots les plus proches de votre demande.",
    "en": "Here are the lots closest to your request.",
    "de": "Hier sind die Grundstücke, die Ihrer Anfrage am nächsten kommen.",
    "tr": "İşte isteğinize en yakın parseller.",
}
# (governorate, zone, candidates): the edges of RANKED_TOP are 0, 1, 2, 3 and more
CASES = [(20, 4, 0), (10, 2, 2), (20, 3, 3), (10, 1, 4)]


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def journey(language: str, governorate: int, zone: int):
    """Buttons, buttons, typed surface. A zone without lot has no button: its state is seeded at the surface step."""
    if (governorate, zone) == (20, 4):
        memory.save(DEVICE, "d" * 32, DialogueState(step="area", governorate_id=governorate, zone_code=zone))
        with using(world()):
            third = service.converse(ConverseRequest(device_id=DEVICE, conversation_id="d" * 32, text="5000",
                                                     language=language))
        return None, None, third
    with using(world()):
        first = service.converse(ConverseRequest(device_id=DEVICE, choice=f"governorate:{governorate}",
                                                 language=language))
        cid = first.conversation_id
        second = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=cid, choice=f"zone:{zone}",
                                                  language=language))
        third = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=cid, text="5000",
                                                 language=language))
    return first, second, third


def facts(reply):
    return (reply.step, reply.outcome, reply.candidates, reply.ranked, reply.tags,
            [option.key for option in reply.choices], reply.model_written)


@pytest.mark.parametrize(("governorate", "zone", "count"), CASES)
@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_the_same_journey_gives_the_same_facts_as_french(monkeypatch, language, governorate, zone, count):
    calls = stub_agent(monkeypatch, text=INTROS[language])
    memory.reset()
    french = journey("fr", governorate, zone)
    stub_calls_fr = calls["count"]
    memory.reset()
    other = journey(language, governorate, zone)

    assert [r.language for r in other if r] == [language] * len([r for r in other if r])
    for left, right in zip(french, other, strict=True):
        if left is not None:
            assert facts(left) == facts(right)
    ranked_fr, ranked_other = french[2], other[2]
    assert ranked_other.candidates == count and len(ranked_other.ranked) == min(count, RANKED_TOP)
    assert [v.lot_id for v in ranked_other.ranked] == [v.lot_id for v in ranked_fr.ranked]
    # only the words change
    if count < RANKED_TOP:   # the text is code-written (no model call): it is the language's own
        assert ranked_other.text != ranked_fr.text
    if other[0] is not None:
        assert other[0].text == TEXTS["question_zone"][language] != french[0].text
        assert other[1].text == TEXTS["question_area"][language] != french[1].text
        # the buttons are the same keys with the same recorded names
        assert [o.labels["fr"] for o in other[0].choices] == [o.labels["fr"] for o in french[0].choices]
    assert calls["count"] == 2 * stub_calls_fr


@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_a_full_ranking_carries_the_model_introduction_in_the_language(monkeypatch, language):
    stub_agent(monkeypatch, text=INTROS[language], language=language)
    third = journey(language, 10, 1)[2]
    assert third.text == INTROS[language] and third.model_written is True
    assert third.grounding_problems == []


@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_a_thin_zone_counts_in_the_language(monkeypatch, language):
    stub_agent(monkeypatch)
    third = journey(language, 10, 2)[2]
    assert third.text == TEXTS["fewer_than_three"][language].format(n=2)
    assert third.outcome == "fewer_than_three"


@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_an_empty_zone_says_none_found_in_the_language(monkeypatch, language):
    stub_agent(monkeypatch)
    third = journey(language, 20, 4)[2]
    assert third.text == TEXTS["none_found"][language]
    assert third.outcome == "none_found"
