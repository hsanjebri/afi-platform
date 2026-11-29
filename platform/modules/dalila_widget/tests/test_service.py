import logging
from datetime import UTC, datetime

import pytest

from modules.dalila_widget import phrases, service
from modules.dalila_widget.answerer import ANSWERER_NAME
from modules.dalila_widget.models import ConversationAnswer, LegacyChatRequest
from modules.dalila_widget.models import ConversationRequest

QUESTION = "Contactez moi au 20 123 456 ou a jean.dupont@example.com pour la zone"


class SpyPort:
    def __init__(self, provisional=True, language="fr"):
        self.requests = []
        self.provisional = provisional
        self.language = language

    def answer(self, request: ConversationRequest) -> ConversationAnswer:
        self.requests.append(request)
        return ConversationAnswer(text="reponse", language=self.language, provisional=self.provisional, answerer="spy")


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("DALILA_WIDGET_STORE", "memory")
    monkeypatch.setenv("DALILA_WIDGET_LIMITER", "memory")
    service._reset_for_tests()
    yield
    service._reset_for_tests()


def test_port_receives_redacted_question():
    spy = SpyPort()
    service.use_conversation_port(spy)
    service.ask(ConversationRequest(question=QUESTION, context={}, channel="widget"))
    seen = spy.requests[0].question
    assert "123 456" not in seen and "jean.dupont" not in seen and "example.com" not in seen
    assert "zone" in seen


def test_question_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    service.use_conversation_port(SpyPort())
    service.ask(ConversationRequest(question=QUESTION, context={}, channel="widget"))
    service.answer_legacy(LegacyChatRequest(question=QUESTION))
    for part in ("123 456", "jean.dupont", "Contactez"):
        assert part not in caplog.text


def test_use_conversation_port_and_restore():
    spy = SpyPort()
    service.use_conversation_port(spy)
    assert service.conversation_port() is spy
    service.use_conversation_port(None)
    assert service.conversation_port().__class__.__name__ == "DeterministicAnswerer"
    assert ANSWERER_NAME == "deterministic-v1"


@pytest.mark.parametrize("lang", ["fr", "ar", "en"])
def test_legacy_prefix_per_language(lang, monkeypatch):
    monkeypatch.setattr(service, "_default_port", lambda: SpyPort(language=lang))
    response = service.answer_legacy(LegacyChatRequest(question="q", lang=lang, session_id="s1"))
    assert response.answer == phrases.PROVISIONAL_PREFIX[lang] + "reponse"
    assert response.lang == lang and response.session_id == "s1" and response.success is True


def test_legacy_no_prefix_when_not_provisional(monkeypatch):
    monkeypatch.setattr(service, "_default_port", lambda: SpyPort(provisional=False))
    assert service.answer_legacy(LegacyChatRequest(question="q")).answer == "reponse"


def test_legacy_lang_fallback(monkeypatch):
    spy = SpyPort()
    monkeypatch.setattr(service, "_default_port", lambda: spy)
    service.answer_legacy(LegacyChatRequest(question="q", lang="de"))
    request = spy.requests[0]
    assert request.context.language == "fr" and request.channel == "legacy"


def test_issue_list_revoke_roundtrip(monkeypatch):
    events = []
    monkeypatch.setattr(service.audit, "record", lambda event: events.append(event))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    issued = service.issue_site_key(site="S", allowed_origins=["https://a.example"], issued_by="admin", now=now)
    assert [k.key_id for k in service.list_site_keys()] == [issued.record.key_id]
    assert issued.key not in repr(service.list_site_keys())
    service.revoke_site_key(key_id=issued.record.key_id, revoked_by="admin", now=now)
    assert [e.action for e in events] == ["dalila_widget.key.issued", "dalila_widget.key.revoked"]
    assert issued.key not in repr(events)
    assert service.health().status == "ok"
