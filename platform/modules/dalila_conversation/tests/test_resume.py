"""Resuming a kept conversation: the current step is redrawn by code, never by the model."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import RANKED_TOP, DialogueState, ResumeRequest
from modules.dalila_conversation.render import ranked_views
from modules.dalila_conversation.tests.conversation_helpers import (
    ANOTHER_DEVICE, DEVICE, stub_agent, using, world,
)
from modules.dalila_conversation.texts import TEXTS
from modules.dalila_tools import contract as tools

CONVERSATION = "a" * 32


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def seed(state: DialogueState, conversation_id: str = CONVERSATION, device_id: str = DEVICE) -> None:
    memory.save(device_id, conversation_id, state)


def resume(conversation_id: str = CONVERSATION, *, device_id: str = DEVICE, language: str | None = None):
    with using(world()):
        return service.resume(ResumeRequest(device_id=device_id, conversation_id=conversation_id,
                                            language=language))


def stored(conversation_id: str = CONVERSATION, device_id: str = DEVICE) -> DialogueState:
    return memory.begin(device_id, conversation_id)[0]


def test_resume_at_area_returns_area_question(monkeypatch):
    stub_agent(monkeypatch)
    seed(DialogueState(step="area", governorate_id=10, zone_code=1, language="fr", script="latin"))
    reply = resume()
    assert (reply.step, reply.outcome) == ("area", "question")
    assert reply.conversation_id == CONVERSATION
    assert reply.text == TEXTS["question_area"]["fr"]


def test_resume_at_ranked_redraws_cards_without_model(monkeypatch):
    calls = stub_agent(monkeypatch)
    seed(DialogueState(step="ranked", governorate_id=10, zone_code=1, requested_area=5000,
                       shown_lot_ids=(1002, 1004, 1003), language="fr", script="latin"))
    reply = resume()
    with using(world()):
        expected = tools.rank_lots(zone_code=1, governorate_id=10, requested_area=5000, top=RANKED_TOP)
    assert calls["count"] == 0
    assert reply.model_written is False
    assert reply.candidates == expected.candidates
    assert len(reply.ranked) == len(expected.ranked) == RANKED_TOP
    for view, want in zip(reply.ranked, ranked_views(expected), strict=True):
        assert view.rank == want.rank
        assert view.lot_id == want.lot_id
        assert view.zone_code == want.zone_code
        assert view.zone_name_fr == want.zone_name_fr
        assert view.zone_name_ar == want.zone_name_ar
        assert view.area == want.area
        assert view.score == want.score
        assert view.max_score == want.max_score
    assert stored().shown_lot_ids == tuple(view.lot_id for view in ranked_views(expected))


def test_resume_at_done_keeps_chosen_lots(monkeypatch):
    stub_agent(monkeypatch)
    seed(DialogueState(step="done", governorate_id=10, zone_code=1, requested_area=5000,
                       shown_lot_ids=(1002, 1004, 1003), chosen_lot_ids=(1002,), language="fr", script="latin"))
    reply = resume()
    assert (reply.step, reply.outcome) == ("done", "question")
    assert reply.text == TEXTS["done"]["fr"]
    assert [tag.ref for tag in reply.tags if tag.kind == "CHOIX"] == [1002]
    assert stored().chosen_lot_ids == (1002,)


def test_resume_unknown_id_starts_fresh_with_new_id(monkeypatch):
    stub_agent(monkeypatch)
    unknown = "b" * 32
    reply = resume(unknown)
    assert reply.conversation_id != unknown
    assert (reply.step, reply.outcome) == ("governorate", "question")


def test_resume_other_device_starts_fresh(monkeypatch):
    stub_agent(monkeypatch)
    seed(DialogueState(step="area", governorate_id=10, zone_code=1))
    reply = resume(device_id=ANOTHER_DEVICE)
    assert reply.conversation_id != CONVERSATION
    assert reply.step == "governorate"


def test_resume_ar_language_gives_arabic_text(monkeypatch):
    stub_agent(monkeypatch)
    seed(DialogueState(step="area", governorate_id=10, zone_code=1, language="fr", script="latin"))
    reply = resume(language="ar")
    assert reply.text == TEXTS["question_area"]["ar"]
    assert stored().language == "ar"


def test_resume_store_failure_is_not_an_error(monkeypatch):
    class Broken:
        def get(self, key):
            raise ConnectionError("no redis")

        def put(self, key, value, ttl_s):
            raise ConnectionError("no redis")

        def delete(self, key):
            raise ConnectionError("no redis")

    monkeypatch.setattr(memory, "store", lambda: Broken())
    with using(world()):
        reply = service.resume(ResumeRequest(device_id=DEVICE, conversation_id=CONVERSATION))
    assert len(reply.conversation_id) == 32
    assert (reply.step, reply.outcome, reply.model_written) == ("governorate", "question", False)
