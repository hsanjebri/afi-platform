"""The sector step through the service: asked after the governorate only while the vocabulary lists sectors."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import RESTART_KEY, ConverseRequest, DialogueState, ResumeRequest
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, with_sectors, world
from modules.dalila_conversation.texts import TEXTS

CID = "e" * 32


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def seed(state: DialogueState) -> None:
    memory.save(DEVICE, CID, state)


def stored() -> DialogueState:
    return memory.begin(DEVICE, CID)[0]


def ask(*, text: str | None = None, choice: str | None = None):
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, text=text, choice=choice))


def at_governorate() -> None:
    seed(DialogueState(language="fr", script="latin"))


def at_sector(**extra) -> None:
    seed(DialogueState(step="sector", governorate_id=10, language="fr", script="latin", **extra))


def test_empty_vocabulary_goes_governorate_to_zone():
    at_governorate()
    reply = ask(choice="governorate:10")
    assert reply.step == "zone"
    assert reply.text == TEXTS["question_zone"]["fr"]
    assert not any(option.key.startswith("sector:") for option in reply.choices)
    assert stored().sector_code is None


def test_governorate_then_sector_question_and_buttons(monkeypatch):
    with_sectors(monkeypatch, "sector_a", "sector_b")
    at_governorate()
    reply = ask(choice="governorate:10")
    assert (reply.step, reply.outcome) == ("sector", "question")
    assert reply.text == TEXTS["question_sector"]["fr"]
    keys = [option.key for option in reply.choices]
    assert keys[:3] == ["sector:sector_a", "sector:sector_b", "sector:other"]
    assert len(keys) == 4
    assert stored().step == "sector"


def test_sector_button_stores_code_and_asks_zone(monkeypatch):
    with_sectors(monkeypatch, "sector_a", "sector_b")
    at_sector()
    reply = ask(choice="sector:sector_b")
    assert (reply.step, reply.text) == ("zone", TEXTS["question_zone"]["fr"])
    after = stored()
    assert (after.step, after.sector_code, after.governorate_id) == ("zone", "sector_b", 10)


def test_other_button_stores_other(monkeypatch):
    with_sectors(monkeypatch, "sector_a")
    at_sector()
    ask(choice="sector:other")
    assert stored().sector_code == "other"


def test_sector_key_not_offered_is_refused(monkeypatch):
    with_sectors(monkeypatch, "sector_a")
    at_sector()
    reply = ask(choice="sector:sector_z")
    assert (reply.outcome, reply.step) == ("restate", "sector")
    assert stored().step == "sector" and stored().sector_code is None


def test_typed_text_at_sector_step_is_restate_and_state_unchanged(monkeypatch):
    with_sectors(monkeypatch, "sector_a")
    at_sector()
    before = stored()
    reply = ask(text="sector_a")
    assert (reply.outcome, reply.step) == ("restate", "sector")
    assert stored() == before
    assert stored().sector_code is None


def test_sector_question_is_not_model_written(monkeypatch):
    calls = stub_agent(monkeypatch)
    with_sectors(monkeypatch, "sector_a")
    at_governorate()
    reply = ask(choice="governorate:10")
    assert reply.model_written is False
    assert calls["count"] == 0
    assert TEXTS["question_sector"]["ar"]


def test_restart_from_sector_step_clears_sector(monkeypatch):
    with_sectors(monkeypatch, "sector_a")
    seed(DialogueState(step="sector", governorate_id=10, sector_code="sector_a", language="fr", script="latin"))
    reply = ask(choice=RESTART_KEY)
    after = stored()
    assert (reply.step, after.step, after.sector_code, after.governorate_id) == ("governorate", "governorate", None, None)


def test_old_sector_button_after_vocabulary_emptied_is_answered_at_zone():
    at_sector()
    reply = ask(choice="sector:sector_a")
    assert reply.step == "zone"
    assert reply.text == TEXTS["question_zone"]["fr"]
    assert {option.key for option in reply.choices if option.key.startswith("zone:")}
    assert stored().step == "zone"


def test_resume_of_stale_sector_state_shows_zone_buttons():
    at_sector()
    with using(world()):
        reply = service.resume(ResumeRequest(device_id=DEVICE, conversation_id=CID))
    assert reply.step == "zone"
    assert {option.key for option in reply.choices if option.key.startswith("zone:")}
    assert stored().step == "zone"
