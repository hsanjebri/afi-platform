"""The Dalila conversation routes: public, 422 on a bad model, never 500 for an agent failure."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.dalila_conversation import memory
from modules.dalila_conversation.contract import DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world

URL = "/dalila/conversation"
KEYS = {"conversation_id", "step", "text", "tags", "choices", "ranked", "candidates", "outcome", "model_written",
        "grounding_problems", "simulated"}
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
