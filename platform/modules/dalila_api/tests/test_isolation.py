"""Isolation: one integrator can neither resume nor forget another integrator's conversation."""
import uuid

import pytest

from modules.dalila_api import service
from modules.dalila_api.models import ConverseReply, ConverseRequest, ResumeRequest
from modules.dalila_api.tests.api_helpers import DEVICE, api_client


class FakeConversation:
    """A dialogue store keyed by the (already scoped) device id and the conversation id."""

    def __init__(self) -> None:
        self.states: dict[tuple[str, str], str] = {}

    @staticmethod
    def _reply(conversation_id: str) -> ConverseReply:
        return ConverseReply(conversation_id=conversation_id, step="governorate", text="Question.", language="fr",
                             outcome="question", model_written=False)

    def converse(self, request: ConverseRequest) -> ConverseReply:
        conversation_id = request.conversation_id or uuid.uuid4().hex
        self.states[(request.device_id, conversation_id)] = request.text or request.choice
        return self._reply(conversation_id)

    def resume(self, request: ResumeRequest) -> ConverseReply:
        known = (request.device_id, request.conversation_id) in self.states
        return self._reply(request.conversation_id if known else uuid.uuid4().hex)

    def forget(self, device_id: str, conversation_id: str) -> None:
        self.states.pop((device_id, conversation_id), None)


@pytest.fixture
def fake(monkeypatch) -> FakeConversation:
    fake = FakeConversation()
    monkeypatch.setattr(service.conversation, "converse", fake.converse)
    monkeypatch.setattr(service.conversation, "resume", fake.resume)
    monkeypatch.setattr(service.conversation, "forget", fake.forget)
    return fake


def test_the_same_device_id_scopes_differently_per_integrator():
    alpha, beta = api_client("a" * 12), api_client("b" * 12)
    assert service.scoped_device_id(alpha, DEVICE) != service.scoped_device_id(beta, DEVICE)
    assert service.scoped_device_id(alpha, DEVICE).startswith(alpha.id + "-")
    assert len(service.scoped_device_id(alpha, "x" * 64)) <= 64


def test_b_cannot_resume_a_conversation(fake):
    alpha, beta = api_client("a" * 12), api_client("b" * 12)
    opened = service.converse(alpha, ConverseRequest(device_id=DEVICE, text="bonjour"))
    assert (service.scoped_device_id(alpha, DEVICE), opened.conversation_id) in fake.states

    resumed = service.resume(beta, ResumeRequest(device_id=DEVICE, conversation_id=opened.conversation_id))
    assert resumed.conversation_id != opened.conversation_id  # a fresh state, never A's


def test_b_cannot_forget_a_conversation(fake):
    alpha, beta = api_client("a" * 12), api_client("b" * 12)
    opened = service.converse(alpha, ConverseRequest(device_id=DEVICE, text="bonjour"))
    service.forget(beta, DEVICE, opened.conversation_id)
    assert (service.scoped_device_id(alpha, DEVICE), opened.conversation_id) in fake.states

    resumed = service.resume(alpha, ResumeRequest(device_id=DEVICE, conversation_id=opened.conversation_id))
    assert resumed.conversation_id == opened.conversation_id


def test_a_forgets_only_its_own_state(fake):
    alpha = api_client("a" * 12)
    opened = service.converse(alpha, ConverseRequest(device_id=DEVICE, text="bonjour"))
    service.forget(alpha, DEVICE, opened.conversation_id)
    assert fake.states == {}
