"""The Dalila conversation routes: public, 422 on a bad model, never 500 for an agent failure."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.dalila_conversation import memory
from modules.dalila_conversation.contract import DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world

URL = "/dalila/conversation"
KEYS = {"conversation_id", "step", "text", "language", "tags", "choices", "ranked", "candidates", "outcome", "model_written",
        "grounding_problems", "simulated", "citations", "route"}
VIEW_KEYS = {"rank", "lot_id", "zone_code", "zone_name_fr", "zone_name_ar", "area", "score", "max_score"}
AREA_STATE = DialogueState(step="area", governorate_id=10, zone_code=1)


@pytest.fixture(autouse=True)
def fresh():
    memory.reset()
    yield
    memory.reset()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def world_used(monkeypatch):
    stub_agent(monkeypatch)
    with using(world()):
        yield


def test_post_without_session_allowed(client, world_used):
    response = client.post(URL, json={"device_id": DEVICE, "choice": "governorate:10"})
    assert response.status_code == 200
    body = response.json()
    assert body["step"] == "zone" and body["outcome"] == "question"
    assert [option["key"] for option in body["choices"]] == ["zone:1", "zone:2", "zone:any", "flow:restart"]
    assert len(body["conversation_id"]) == 32


@pytest.mark.parametrize("device_id", ["short", "d" * 65, "has space and dots..", ""])
def test_bad_device_id_422(client, device_id):
    assert client.post(URL, json={"device_id": device_id, "choice": "flow:restart"}).status_code == 422


def test_both_text_and_choice_422(client):
    response = client.post(URL, json={"device_id": DEVICE, "text": "5000", "choice": "flow:restart"})
    assert response.status_code == 422 and "5000" not in response.text


def test_neither_text_nor_choice_422(client):
    assert client.post(URL, json={"device_id": DEVICE}).status_code == 422


@pytest.mark.parametrize("size, expected", [(500, 200), (501, 422)])
def test_text_length(client, world_used, size, expected):
    memory.save(DEVICE, "a" * 32, AREA_STATE)
    response = client.post(URL, json={"device_id": DEVICE, "conversation_id": "a" * 32, "text": "1" * size})
    assert response.status_code == expected


def test_delete_forgets(client, world_used):
    created = client.post(URL, json={"device_id": DEVICE, "choice": "governorate:10"}).json()
    conversation_id = created["conversation_id"]
    assert memory.begin(DEVICE, conversation_id)[0].step == "zone"
    assert client.delete(f"{URL}/{conversation_id}", headers={"X-Device-Id": DEVICE}).status_code == 204
    assert memory.begin(DEVICE, conversation_id)[0].step == "governorate"


def test_delete_needs_a_device_header(client):
    assert client.delete(f"{URL}/{'a' * 32}").status_code == 422


def test_delete_refuses_a_bad_conversation_id(client):
    assert client.delete(f"{URL}/not-hex", headers={"X-Device-Id": DEVICE}).status_code == 422


def test_reply_shape_matches_contract(client, world_used):
    memory.save(DEVICE, "b" * 32, AREA_STATE)
    body = client.post(URL, json={"device_id": DEVICE, "conversation_id": "b" * 32, "text": "5000"}).json()
    assert set(body) == KEYS
    assert len(body["ranked"]) == 3 and body["candidates"] == 4
    assert set(body["ranked"][0]) == VIEW_KEYS
    assert "price" not in body and "price" not in body["ranked"][0]


def test_an_agent_failure_is_not_a_500(client, monkeypatch):
    def run(spec, request):
        raise RuntimeError("model down")

    monkeypatch.setattr("modules.dalila_conversation.service.agent.run", run)
    memory.save(DEVICE, "c" * 32, AREA_STATE)
    with using(world()):
        response = client.post(URL, json={"device_id": DEVICE, "conversation_id": "c" * 32, "text": "5000"})
    assert response.status_code == 200 and response.json()["model_written"] is False


RESUME = f"{URL}/resume"


def test_post_with_language_ar_returns_arabic_text(client, world_used):
    response = client.post(URL, json={"device_id": DEVICE, "choice": "governorate:10", "language": "ar"})
    assert response.status_code == 200
    assert response.json()["text"] == "في أي منطقة صناعية ؟"


@pytest.mark.parametrize("language", ["ja", "FR", "fr-FR", ""])
def test_post_with_unknown_language_422(client, world_used, language):
    response = client.post(URL, json={"device_id": DEVICE, "choice": "flow:restart", "language": language})
    assert response.status_code == 422


@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_post_in_en_de_tr_answers_in_that_language(client, world_used, language):
    from modules.dalila_conversation.texts import TEXTS
    response = client.post(URL, json={"device_id": DEVICE, "choice": "governorate:10", "language": language})
    assert response.status_code == 200
    body = response.json()
    assert body["language"] == language and body["text"] == TEXTS["question_zone"][language]
    assert set(body["choices"][0]["labels"]) == {"fr", "ar", "en", "de", "tr"}


def test_en_de_tr_give_the_same_ranked_lots_as_french(client, world_used):
    def ranked(language):
        first = client.post(URL, json={"device_id": DEVICE, "choice": "governorate:10", "language": language}).json()
        cid = first["conversation_id"]
        client.post(URL, json={"device_id": DEVICE, "conversation_id": cid, "choice": "zone:1",
                               "language": language})
        last = client.post(URL, json={"device_id": DEVICE, "conversation_id": cid, "text": "5000",
                                      "language": language}).json()
        return last["language"], last["ranked"], last["candidates"], last["tags"], last["outcome"]

    memory.reset()
    french = ranked("fr")
    for language in ("en", "de", "tr"):
        memory.reset()
        got = ranked(language)
        assert got[0] == language and got[1:] == french[1:]
        assert french[2] == 4 and len(french[1]) == 3


def test_resume_without_session_allowed(client, world_used):
    response = client.post(RESUME, json={"device_id": DEVICE, "conversation_id": "a" * 32})
    assert response.status_code == 200
    body = response.json()
    assert body["step"] == "governorate" and body["conversation_id"] != "a" * 32


def test_resume_continues_at_area(client, world_used):
    first = client.post(URL, json={"device_id": DEVICE, "choice": "governorate:10"}).json()
    conversation_id = first["conversation_id"]
    second = client.post(URL, json={"device_id": DEVICE, "conversation_id": conversation_id,
                                    "choice": "zone:1"}).json()
    assert second["step"] == "area"
    resumed = client.post(RESUME, json={"device_id": DEVICE, "conversation_id": conversation_id})
    assert resumed.status_code == 200
    assert resumed.json()["step"] == "area"
    assert resumed.json()["conversation_id"] == conversation_id


@pytest.mark.parametrize("body", [
    {"device_id": "d" * 15, "conversation_id": "a" * 32},
    {"device_id": "d" * 65, "conversation_id": "a" * 32},
    {"device_id": DEVICE, "conversation_id": "not-hex"},
])
def test_resume_bad_ids_422(client, body):
    assert client.post(RESUME, json=body).status_code == 422


def test_resume_agent_failure_is_not_500(client, monkeypatch):
    def run(spec, request):
        raise RuntimeError("model down")

    monkeypatch.setattr("modules.dalila_conversation.service.agent.run", run)
    memory.save(DEVICE, "d" * 32, DialogueState(step="ranked", governorate_id=10, zone_code=1,
                                                requested_area=5000, shown_lot_ids=(1002, 1004, 1003)))
    with using(world()):
        response = client.post(RESUME, json={"device_id": DEVICE, "conversation_id": "d" * 32})
    assert response.status_code == 200 and response.json()["model_written"] is False


@pytest.mark.parametrize("raw", ["https://x.test/?utm=1", "Web", "desktop", ""])
def test_invalid_channel_422(client, raw):
    response = client.post(URL, json={"device_id": DEVICE, "choice": "flow:restart", "channel": raw})
    assert response.status_code == 422


def test_channel_is_optional_for_an_old_client(client, world_used):
    response = client.post(URL, json={"device_id": DEVICE, "choice": "flow:restart"})
    assert response.status_code == 200


def test_a_free_text_answer_carries_its_route_and_citations(client, world_used, monkeypatch):
    from modules.dalila_conversation import answers
    from modules.dalila_conversation.tests.free_text_helpers import passage
    from modules.dalila_semantic import contract as semantic

    monkeypatch.setattr(answers.semantic, "search_knowledge",
                        lambda q, *, k=5: semantic.KnowledgeResult(status="ok", passages=[passage()], reasons=[]))
    memory.save(DEVICE, "a" * 32, DialogueState(step="zone", governorate_id=10))
    response = client.post(URL, json={"device_id": DEVICE, "conversation_id": "a" * 32,
                                      "text": "quels documents faut-il pour un lot ?", "language": "fr"})
    body = response.json()
    assert response.status_code == 200
    assert (body["route"], body["outcome"]) == ("knowledge", "answered")
    assert set(body["citations"][0]) == {"document", "page", "quote", "rule_kind", "version", "stale"}
