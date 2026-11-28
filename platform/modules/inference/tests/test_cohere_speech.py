"""The Cohere transcription adapter, against a recording stand-in for the HTTP client (no network)."""
import json
import socket
from email.parser import BytesParser
from email.policy import HTTP

import pytest
from pydantic import SecretStr

from modules.inference.adapters.base import Budget, ProviderError, TranscribeCall
from modules.inference.adapters.cohere_speech import (
    COHERE_TRANSCRIBE_URL,
    MAX_AUDIO_BYTES,
    CohereTranscribeAdapter,
    iso_language,
)
from modules.inference.quota import MemoryCounter, MonthlyQuota
from modules.inference.tests.test_azure_speech import Http, Response, wav

KEY = "cohere-fake-key-0123456789"
MODEL = "cohere-transcribe-arabic-07-2026"
BUDGET = Budget(connect_s=1, read_s=1, deadline=10**12)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the adapter tests must not open a socket")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def adapter(http, key=KEY, quota=None):
    return CohereTranscribeAdapter(http, SecretStr(key) if key is not None else None, quota)


def call(audio=None, mime="audio/wav", language="ar-TN", model=MODEL, require_local=False):
    return TranscribeCall(model_name=model, audio=wav() if audio is None else audio, mime_type=mime,
                          language=language, priority="live", require_local=require_local)


def ok(text="  شنوة الأراضي المتوفرة في صفاقس  "):
    return Response(200, json.dumps({"text": text}).encode())


def parts(sent):
    """The multipart fields of a recorded request, parsed by the standard library."""
    head = f"Content-Type: {sent['headers']['Content-Type']}\r\n\r\n".encode()
    message = BytesParser(policy=HTTP).parsebytes(head + sent["body"])
    return {p.get_param("name", header="content-disposition"): p for p in message.iter_parts()}


def test_transcribe_builds_documented_request():
    audio = wav()
    http = Http(ok())
    reply = adapter(http).transcribe(call(audio), BUDGET)
    (sent,) = http.calls
    assert sent["url"] == COHERE_TRANSCRIBE_URL == "https://api.cohere.com/v2/audio/transcriptions"
    assert sent["headers"]["Authorization"] == f"Bearer {KEY}"
    assert sent["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert sent["require_local"] is False
    fields = parts(sent)
    assert set(fields) == {"model", "language", "file"}
    assert fields["model"].get_content() == MODEL
    assert fields["language"].get_content() == "ar"  # ISO 639-1, from the ar-TN locale
    assert fields["file"].get_filename() == "audio.wav" and fields["file"].get_content_type() == "audio/wav"
    assert fields["file"].get_payload(decode=True) == audio
    assert reply.text == "شنوة الأراضي المتوفرة في صفاقس" and reply.language == "ar-TN"


@pytest.mark.parametrize("locale,iso", [("ar-TN", "ar"), ("ar", "ar"), ("en-US", "en"), ("AR-tn", "ar"),
                                        ("aeb", None), ("", None), (None, None), ("1a-TN", None)])
def test_iso_language(locale, iso):
    assert iso_language(locale) == iso


@pytest.mark.parametrize("language", ["fr-FR", "de-DE", "aeb", None])
def test_language_the_model_does_not_cover_is_refused_before_sending(language):
    http = Http(ok())
    with pytest.raises(ProviderError) as err:
        adapter(http).transcribe(call(language=language), BUDGET)
    assert err.value.kind == "client" and http.calls == []


def test_other_model_takes_any_two_letter_language():
    http = Http(ok("bonjour"))
    adapter(http).transcribe(call(language="fr-FR", model="cohere-transcribe-03-2026"), BUDGET)
    assert parts(http.calls[0])["language"].get_content() == "fr"


@pytest.mark.parametrize("key", [None, "", "   ", "bad\nkey"])
def test_no_key_is_not_configured_and_sends_nothing(key):
    http = Http(ok())
    with pytest.raises(ProviderError) as err:
        adapter(http, key=key).transcribe(call(), BUDGET)
    assert err.value.kind == "not_configured" and http.calls == []


@pytest.mark.parametrize("audio,mime", [(b"", "audio/wav"), (b"x" * (MAX_AUDIO_BYTES + 1), "audio/wav"),
                                        (b"RIFF", "audio/L16"), (b"RIFF", "text/plain")])
def test_bad_audio_refused_before_sending(audio, mime):
    http = Http(ok())
    with pytest.raises(ProviderError) as err:
        adapter(http).transcribe(call(audio=audio, mime=mime), BUDGET)
    assert err.value.kind == "client" and http.calls == []


def test_largest_accepted_file_is_sent():
    http = Http(ok())
    adapter(http).transcribe(call(audio=b"x" * MAX_AUDIO_BYTES), BUDGET)
    assert len(http.calls) == 1


@pytest.mark.parametrize("status,kind,retryable", [(429, "quota", False), (402, "quota", False),
                                                   (401, "auth", False), (403, "auth", False),
                                                   (400, "client", False), (498, "client", False),
                                                   (500, "server", True), (503, "server", True)])
def test_status_errors(status, kind, retryable):
    response = Response(status, b'{"message": "You are using a Trial key"}')
    with pytest.raises(ProviderError) as err:
        adapter(Http(response)).transcribe(call(), BUDGET)
    assert (err.value.kind, err.value.status, err.value.retryable) == (kind, status, retryable)
    assert response.closed
    assert "Trial" not in str(err.value) and KEY not in str(err.value)


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"text": 3}', b'{"transcript": "x"}'])
def test_unexpected_reply_is_invalid(body):
    with pytest.raises(ProviderError) as err:
        adapter(Http(Response(200, body))).transcribe(call(), BUDGET)
    assert err.value.kind == "invalid_response"


def test_transport_failure_is_unexpected_without_detail():
    with pytest.raises(ProviderError) as err:
        adapter(Http(raises=RuntimeError(KEY))).transcribe(call(), BUDGET)
    assert err.value.kind == "unexpected" and KEY not in str(err.value)


def test_quota_spent_refuses_before_sending_and_is_not_retried():
    q = MonthlyQuota("cohere", 2, 1, False, MemoryCounter())
    http = Http(ok(), ok())
    a = adapter(http, quota=q)
    a.transcribe(call(), BUDGET)
    with pytest.raises(ProviderError) as err:
        a.transcribe(call(), BUDGET)
    assert err.value.kind == "quota" and not err.value.retryable
    assert len(http.calls) == 1 and q.used() == 1


def test_refused_call_does_not_spend_quota():
    q = MonthlyQuota("cohere", 5, 0, False, MemoryCounter())
    with pytest.raises(ProviderError):
        adapter(Http(ok()), quota=q).transcribe(call(language="fr-FR"), BUDGET)
    assert q.used() == 0


def test_repr_hides_the_key():
    assert KEY not in repr(adapter(Http()))
