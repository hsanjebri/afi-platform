import builtins
import json
import logging
import os

from modules.audit import contract as audit
from modules.inference import contract as inference
from modules.voice import contract as voice
from modules.voice import service
from modules.voice.tests.audio_gen import tone
from modules.voice.tests.fakes import (
    REPLY_TEXT,
    TRANSCRIPT_TEXT,
    FixedResponder,
    make_session,
    patch_detect,
    patch_inference,
)

PCM = tone(600)


def test_turn_writes_no_file(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, _ = make_session()
    opened = []
    real_open, real_os_open = builtins.open, os.open

    def spy_open(file, mode="r", *args, **kwargs):
        opened.append((str(file), mode))
        return real_open(file, mode, *args, **kwargs)

    def spy_os_open(path, flags, *args, **kwargs):
        opened.append((str(path), flags))
        return real_os_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(os, "open", spy_os_open)
    assert voice.handle_utterance(session, voice.AudioClip(pcm=PCM)).outcome == "spoken"
    writes = [entry for entry in opened if (isinstance(entry[1], str) and set(entry[1]) & set("wax+"))
              or (isinstance(entry[1], int) and entry[1] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND))]
    assert writes == []


def test_session_holds_no_audio_or_text_after_turn(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, publisher = make_session()
    assert voice.handle_utterance(session, voice.AudioClip(pcm=PCM)).outcome == "spoken"
    assert not hasattr(session, "__dict__")  # only declared slots
    for name in service.VoiceSession.__slots__:
        value = getattr(session, name)
        if name in ("responder", "publisher"):
            continue  # the collaborators belong to the caller; the test publisher records for its assertions
        assert not isinstance(value, (bytes, bytearray)), name
        text = repr(value)
        assert TRANSCRIPT_TEXT not in text and REPLY_TEXT not in text and repr(PCM[:16]) not in text, name
    assert not any(word in name for name in service.VoiceSession.__slots__
                   for word in ("audio", "text", "transcript", "reply", "pcm"))


def test_turn_logs_no_text_or_audio(monkeypatch, caplog):
    patch_detect(monkeypatch)
    caplog.set_level(logging.DEBUG)
    secret_actor = "actor-secret-xyz"
    clip = voice.AudioClip(pcm=PCM)

    patch_inference(monkeypatch)
    session, _ = make_session(actor=secret_actor, session_id="s-log")
    voice.handle_utterance(session, clip)  # spoken

    def broken(request):
        raise RuntimeError(f"{TRANSCRIPT_TEXT} {REPLY_TEXT}")

    failing, _ = make_session(actor=secret_actor, session_id="s-log-2", responder=broken)
    voice.handle_utterance(failing, clip)  # responder failure whose exception text holds the words

    patch_inference(monkeypatch, speak_error=inference.NoModelAvailable(REPLY_TEXT),
                    transcribe_error=None)
    voice.handle_utterance(make_session(actor=secret_actor, session_id="s-log-3")[0], clip)  # speech failure

    patch_inference(monkeypatch, transcribe_error=RuntimeError(TRANSCRIPT_TEXT))
    voice.handle_utterance(make_session(actor=secret_actor, session_id="s-log-4")[0], clip)  # stt failure

    patch_detect(monkeypatch, "de")
    patch_inference(monkeypatch)
    voice.handle_utterance(make_session(actor=secret_actor, session_id="s-log-5")[0], clip)  # text only
    voice.revoke_consent(session)

    logged = caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    assert "outcome=spoken" in logged and "outcome=responder_failed" in logged  # the lines exist
    for forbidden in (TRANSCRIPT_TEXT, REPLY_TEXT, secret_actor, repr(PCM[:20]), str(PCM[:8])):
        assert forbidden not in logged
    for record in caplog.records:
        assert record.exc_info is None or TRANSCRIPT_TEXT not in str(record.exc_info[1])


def test_audit_records_hold_no_transcript(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, _ = make_session(responder=FixedResponder(), session_id="s-aud")
    voice.handle_utterance(session, voice.AudioClip(pcm=PCM))
    voice.revoke_consent(session)
    events = audit.list_events()
    assert [e.action for e in reversed(events)] == ["voice.consent_granted", "voice.consent_revoked"]
    dump = json.dumps([e.model_dump(mode="json") for e in events]) + " ".join(e.line for e in events
                                                                             if hasattr(e, "line"))
    assert TRANSCRIPT_TEXT not in dump and REPLY_TEXT not in dump
