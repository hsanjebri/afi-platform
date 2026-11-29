"""The widget channel goes to the installed port, the legacy channel always to the deterministic answerer; the new
optional fields keep the old script working; a spoken turn reaches only a port that can answer it."""
import pytest
from pydantic import ValidationError

from modules.dalila_widget import service
from modules.dalila_widget.models import (
    ConversationAnswer, ConversationRequest, LegacyChatRequest, SpokenConversationAnswer, SpokenConversationRequest,
    WidgetRequest)

CID = "0123456789abcdef0123456789abcdef"


class SpyPort:
    def __init__(self, name):
        self.name = name
        self.requests = []

    def answer(self, request):
        self.requests.append(request)
        return ConversationAnswer(text=self.name, language="fr", provisional=False, answerer=self.name,
                                  conversation_id=request.conversation_id)


class SpokenSpyPort(SpyPort):
    def answer_spoken(self, request):
        self.requests.append(request)
        return SpokenConversationAnswer(answer=ConversationAnswer(text="parlé", language="fr", provisional=False,
                                                                  answerer=self.name))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("DALILA_WIDGET_STORE", "memory")
    monkeypatch.setenv("DALILA_WIDGET_LIMITER", "memory")
    service._reset_for_tests()
    yield
    service._reset_for_tests()


@pytest.fixture
def ports(monkeypatch):
    installed, deterministic = SpyPort("installed"), SpyPort("deterministic")
    monkeypatch.setattr(service, "_default_port", lambda: deterministic)
    service.use_conversation_port(installed)
    return installed, deterministic


def test_widget_channel_goes_to_the_installed_port(ports):
    installed, deterministic = ports
    answer = service.ask(ConversationRequest(question="la zone", context={}, channel="widget", conversation_id=CID))
    assert answer.answerer == "installed" and answer.conversation_id == CID
    assert installed.requests[0].conversation_id == CID and deterministic.requests == []


def test_legacy_channel_always_goes_to_the_deterministic_port(ports):
    installed, deterministic = ports
    service.answer_legacy(LegacyChatRequest(question="la zone"))
    service.ask(ConversationRequest(question="la zone", context={}, channel="legacy"))
    assert installed.requests == [] and len(deterministic.requests) == 2


def test_legacy_answer_is_the_real_deterministic_answerer_with_an_assistant_installed():
    service.use_conversation_port(SpyPort("installed"))
    assert service._default_port().__class__.__name__ == "DeterministicAnswerer"


def test_request_without_conversation_id_still_validates():
    body = WidgetRequest.model_validate({"question": "Quelles zones ?", "context": {"language": "ar"}})
    assert body.conversation_id is None
    old_answer = ConversationAnswer.model_validate(
        {"text": "t", "language": "fr", "provisional": True, "answerer": "deterministic-v1"})
    assert old_answer.conversation_id is None and old_answer.citations == []


@pytest.mark.parametrize("body", [
    {"question": "q", "unknown": 1},
    {"question": "q", "conversation_id": "not-an-id"},
    {"question": "q", "conversation_id": CID.upper()},
])
def test_unknown_field_or_bad_conversation_id_refused(body):
    with pytest.raises(ValidationError):
        WidgetRequest.model_validate(body)


def test_citation_fields_are_closed():
    with pytest.raises(ValidationError):
        ConversationAnswer.model_validate({"text": "t", "language": "fr", "provisional": False, "answerer": "a",
                                           "citations": [{"title": "t", "excerpt": "e", "label": "other"}]})


def test_spoken_turn_needs_a_spoken_port():
    service.use_conversation_port(SpyPort("installed"))
    request = SpokenConversationRequest(transcript="la zone", consent_version="v1")
    assert service.ask_spoken(request) is None
    service.use_conversation_port(None)
    assert service.ask_spoken(request) is None


def test_spoken_port_sees_the_redacted_transcript():
    port = SpokenSpyPort("spoken")
    service.use_conversation_port(port)
    answer = service.ask_spoken(SpokenConversationRequest(
        transcript="appelez le 20 123 456 pour la zone", conversation_id=CID, consent_version="v1"))
    assert answer.answer.text == "parlé"
    seen = port.requests[0]
    assert "123 456" not in seen.transcript and "zone" in seen.transcript
    assert seen.conversation_id == CID and seen.consent_version == "v1"


def test_page_context_may_carry_a_zone_name_but_no_other_unknown_field():
    body = WidgetRequest.model_validate({"question": "q", "context": {"zone_name": "Zone synthétique A"}})
    assert body.context.zone_name == "Zone synthétique A" and body.context.zone_code is None
    with pytest.raises(ValidationError):
        WidgetRequest.model_validate({"question": "q", "context": {"zone_name": "x" * 101}})
    with pytest.raises(ValidationError):
        WidgetRequest.model_validate({"question": "q", "context": {"zone": "A"}})
