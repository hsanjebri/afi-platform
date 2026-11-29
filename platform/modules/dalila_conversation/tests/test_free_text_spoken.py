"""A spoken free-text question gets the same answer as typed text, spoken from the exact written text (#297)."""
import base64

import pytest

from modules.dalila_conversation import answers, memory
from modules.dalila_conversation.contract import SpokenRequest
from modules.dalila_conversation.tests.free_text_helpers import CONVERSATION, STEPS, free_world, passage
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, using
from modules.dalila_semantic import contract as semantic
from modules.voice import contract as voice

QUESTION = "quels documents faut-il pour un lot ?"


@pytest.fixture(autouse=True)
def knowledge(monkeypatch):
    monkeypatch.setattr(answers.semantic, "search_knowledge",
                        lambda q, *, k=5: semantic.KnowledgeResult(status="ok", passages=[passage()], reasons=[]))


def _turn(language="fr"):
    memory.reset()
    memory.save(DEVICE, CONVERSATION, STEPS["zone"])
    with using(free_world()):
        return service_spoken(language)


def service_spoken(language):
    from modules.dalila_conversation import contract
    return contract.converse_spoken(SpokenRequest(device_id=DEVICE, conversation_id=CONVERSATION,
                                                  transcript=QUESTION, language=language))


def test_the_spoken_text_is_the_written_text(monkeypatch):
    said = []

    def synthesize(text, language, *, level=None, settings=None, product=None):
        said.append((text, language, level))
        return voice.Synthesis(audio=b"RIFF", mime_type="audio/wav", voice_locale="fr-FR")

    monkeypatch.setattr(voice, "synthesize", synthesize)
    result = _turn()
    assert result.reply.route == "knowledge" and result.reply.outcome == "answered"
    assert said == [(result.reply.text, "fr", "public")]
    assert result.spoken and base64.b64decode(result.audio_b64) == b"RIFF"
    assert result.reply.citations


def test_a_refused_synthesis_keeps_the_text_answer(monkeypatch):
    monkeypatch.setattr(voice, "synthesize", lambda *a, **k: None)
    result = _turn()
    assert (result.spoken, result.audio_b64) == (False, None)
    assert result.reply.outcome == "answered" and result.reply.text


def test_a_failing_synthesis_keeps_the_text_answer(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(voice, "synthesize", boom)
    result = _turn()
    assert result.spoken is False and result.reply.citations
