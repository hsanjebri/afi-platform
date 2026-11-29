"""The OpenAI adapter's five calls, against a stand-in for the HTTP client (no network): the delegated chat,
stream and embed paths, the multipart transcription, the speech request, and what must never leak."""
import json
import logging
from email.parser import BytesParser
from email.policy import HTTP

import pytest
from pydantic import SecretStr

from modules.inference.adapters.base import EmbedCall, ProviderError, SpeakCall, TranscribeCall
from modules.inference.adapters.openai import MAX_SPEAK_CHARS, OPENAI_VOICES, OpenAIAdapter
from modules.inference.tests.wire_helpers import (
    BODY_MARKER,
    KEY,
    PROMPT_MARKER,
    STATUS_BOUNDARIES,
    ScriptedHttp,
    ScriptedResponse,
    budget,
    chat_call,
)

BASE = "https://openai.example.test/v1"
AUDIO = b"RIFF-fake-audio-bytes-" + bytes(range(40))
TRANSCRIPT = "TRANSCRIPT-MARKER-88"


def adapter(http, *, key: str | None = KEY, base: str | None = BASE, require_key=True) -> OpenAIAdapter:
    return OpenAIAdapter(base, http, SecretStr(key) if key is not None else None, require_key=require_key)


def stt_call(**kw) -> TranscribeCall:
    base = dict(model_name="stt-model", audio=AUDIO, mime_type="audio/wav", language="fr", priority="live")
    base.update(kw)
    return TranscribeCall.model_construct(**base)


def tts_call(**kw) -> SpeakCall:
    base = dict(model_name="tts-model", text="Bonjour", language="fr-FR", voice="alloy", priority="live")
    base.update(kw)
    return SpeakCall.model_construct(**base)


def text_reply(text=TRANSCRIPT, **extra) -> ScriptedResponse:
    return ScriptedResponse(body=json.dumps({"text": text, **extra}).encode())


def audio_reply(audio=AUDIO) -> ScriptedResponse:
    response = ScriptedResponse(body=audio)
    response.content_type = "audio/wav"
    return response


def parts(sent):
    """The multipart fields of a recorded request, parsed by the standard library."""
    head = f"Content-Type: {sent['headers']['Content-Type']}\r\n\r\n".encode()
    message = BytesParser(policy=HTTP).parsebytes(head + sent["body"])
    return {p.get_param("name", header="content-disposition"): p for p in message.iter_parts()}


def chat_json(text="bonjour") -> bytes:
    return json.dumps({"choices": [{"message": {"content": text}}],
                       "usage": {"prompt_tokens": 7, "completion_tokens": 3}}).encode()


def embed_json(dimensions=3) -> bytes:
    return json.dumps({"data": [{"index": 0, "embedding": [0.5] * dimensions}],
                       "usage": {"prompt_tokens": 4}}).encode()


def test_chat_stream_and_embed_delegate_with_openai_paths_and_bearer():
    sse = (b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n'
           b'data: {"choices":[],"usage":{"prompt_tokens":2,"completion_tokens":1}}\n\ndata: [DONE]\n\n')
    http = ScriptedHttp(ScriptedResponse(body=chat_json("salut")), ScriptedResponse(chunks=[sse]),
                        ScriptedResponse(body=embed_json()))
    a = adapter(http)
    reply = a.chat(chat_call(), budget())
    events = list(a.chat_stream(chat_call(), budget(), stream_deadline=9.0))
    vectors = a.embed(EmbedCall(model_name="emb", texts=["x"], dimensions=3, priority="live"), budget())
    assert (reply.text, reply.input_tokens, reply.output_tokens) == ("salut", 7, 3)
    assert [e.text for e in events] == ["a", ""] and events[-1].done
    assert vectors.vectors == [[0.5, 0.5, 0.5]] and vectors.input_tokens == 4
    assert [c["url"] for c in http.calls] == [BASE + "/chat/completions", BASE + "/chat/completions",
                                              BASE + "/embeddings"]
    for call in http.calls:
        assert call["headers"]["Authorization"] == f"Bearer {KEY}"
        assert "x-api-key" not in call["headers"]


def test_transcribe_sends_multipart_file_and_model():
    http = ScriptedHttp(text_reply("  " + TRANSCRIPT + "  "))
    reply = adapter(http).transcribe(stt_call(priority="background", require_local=False), budget())
    (sent,) = http.calls
    assert sent["url"] == BASE + "/audio/transcriptions"
    assert sent["headers"]["Authorization"] == f"Bearer {KEY}"
    assert sent["headers"]["X-AFI-Priority"] == "background" and sent["headers"]["Accept"] == "application/json"
    assert sent["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert sent["require_local"] is False
    fields = parts(sent)
    assert set(fields) == {"file", "model", "language"}
    assert fields["model"].get_content() == "stt-model"
    assert fields["file"].get_filename() == "audio.wav" and fields["file"].get_content_type() == "audio/wav"
    assert fields["file"].get_payload(decode=True) == AUDIO
    assert (reply.text, reply.language) == (TRANSCRIPT, "fr")


@pytest.mark.parametrize("mime,filename", [
    ("audio/wav", "audio.wav"), ("audio/x-wav", "audio.wav"), ("audio/mpeg", "audio.mp3"),
    ("audio/webm", "audio.webm"), ("audio/webm;codecs=opus", "audio.webm"), ("audio/ogg", "audio.ogg"),
    ("audio/mp4", "audio.m4a"), ("audio/flac", "audio.bin"), ("application/octet-stream", "audio.bin"),
])
def test_transcribe_file_name_follows_the_mime_type(mime, filename):
    http = ScriptedHttp(text_reply())
    adapter(http).transcribe(stt_call(mime_type=mime), budget())
    file_part = parts(http.calls[0])["file"]
    assert file_part.get_filename() == filename
    assert file_part.get_content_type() == mime.split(";")[0]


@pytest.mark.parametrize("language,sent", [
    ("fr", "fr"), ("ar", "ar"), ("fr-FR", None), ("ar-TN", None), ("FR", None), ("fra", None), ("f", None),
    ("", None), (None, None),
])
def test_transcribe_language_boundary(language, sent):
    http = ScriptedHttp(text_reply())
    adapter(http).transcribe(stt_call(language=language), budget())
    fields = parts(http.calls[0])
    if sent is None:
        assert "language" not in fields
    else:
        assert fields["language"].get_content() == sent


def test_transcribe_reply_language_is_taken_from_the_provider_when_it_is_a_string():
    assert adapter(ScriptedHttp(text_reply(language="french"))).transcribe(
        stt_call(language=None), budget()).language == "french"
    assert adapter(ScriptedHttp(text_reply(language=3))).transcribe(
        stt_call(language="fr"), budget()).language == "fr"


def test_transcribe_empty_audio_refused_before_io():
    http = ScriptedHttp(text_reply())
    with pytest.raises(ProviderError) as info:
        adapter(http).transcribe(stt_call(audio=b""), budget())
    assert info.value.kind == "client" and http.calls == []
    adapter(http).transcribe(stt_call(audio=b"\x00"), budget())  # one byte goes through
    assert len(http.calls) == 1


@pytest.mark.parametrize("body", [b"", b"not json " + BODY_MARKER.encode(), b"[]", b"{}", b'{"text": 5}',
                                  b'{"text": null}', b'{"text": ["a"]}'])
def test_transcribe_rejects_malformed_reply(body):
    response = ScriptedResponse(body=body)
    with pytest.raises(ProviderError) as info:
        adapter(ScriptedHttp(response)).transcribe(stt_call(), budget())
    assert info.value.kind == "invalid_response" and BODY_MARKER not in str(info.value)
    assert response.closed


def test_speak_sends_json_and_returns_wav():
    http = ScriptedHttp(audio_reply())
    reply = adapter(http).speak(tts_call(priority="background", require_local=False), budget())
    (sent,) = http.calls
    assert sent["url"] == BASE + "/audio/speech"
    assert json.loads(sent["body"]) == {"model": "tts-model", "input": "Bonjour", "voice": "alloy",
                                        "response_format": "wav"}
    assert sent["headers"] == {"Content-Type": "application/json", "Accept": "audio/wav",
                               "X-AFI-Priority": "background", "Authorization": f"Bearer {KEY}"}
    assert sent["require_local"] is False
    assert (reply.audio, reply.mime_type, reply.cost_tnd, reply.balance_tnd) == (AUDIO, "audio/wav", None, None)


@pytest.mark.parametrize("length,accepted", [(1, True), (4095, True), (4096, True), (4097, False), (0, False)])
def test_speak_text_length_boundary(length, accepted):
    assert MAX_SPEAK_CHARS == 4096
    http = ScriptedHttp(audio_reply())
    call = tts_call(text="é" * length)  # characters, not bytes
    if accepted:
        adapter(http).speak(call, budget())
        assert len(http.calls) == 1 and len(json.loads(http.calls[0]["body"])["input"]) == length
    else:
        with pytest.raises(ProviderError) as info:
            adapter(http).speak(call, budget())
        assert info.value.kind == "client" and http.calls == []


@pytest.mark.parametrize("voice", sorted(OPENAI_VOICES))
def test_speak_accepts_every_listed_voice(voice):
    http = ScriptedHttp(audio_reply())
    adapter(http).speak(tts_call(voice=voice), budget())
    assert json.loads(http.calls[0]["body"])["voice"] == voice


@pytest.mark.parametrize("voice", [None, "", "Alloy", "fr-FR-DeniseNeural", "alloy ", "unknown"])
def test_speak_refuses_unknown_voice_and_none_before_io(voice):
    http = ScriptedHttp(audio_reply())
    a = adapter(http)
    for run in (lambda: a.check_speak("fr-FR", voice), lambda: a.speak(tts_call(voice=voice), budget())):
        with pytest.raises(ProviderError) as info:
            run()
        assert info.value.kind == "client"
    assert http.calls == []


def test_speak_check_accepts_a_listed_voice_for_any_language():
    adapter(ScriptedHttp()).check_speak("ar-TN", "alloy")


def test_speak_empty_audio_reply_fails():
    response = ScriptedResponse(body=b"")
    with pytest.raises(ProviderError) as info:
        adapter(ScriptedHttp(response)).speak(tts_call(), budget())
    assert info.value.kind == "invalid_response" and response.closed


@pytest.mark.parametrize("status,kind", STATUS_BOUNDARIES)
def test_status_boundaries_on_speech_endpoints(status, kind):
    runs = (lambda r: adapter(ScriptedHttp(r)).transcribe(stt_call(), budget()),
            lambda r: adapter(ScriptedHttp(r)).speak(tts_call(), budget()))
    bodies = (json.dumps({"text": "x"}).encode(), AUDIO)
    for run, body in zip(runs, bodies, strict=True):
        response = ScriptedResponse(status=status, body=body)
        if kind is None:
            run(response)
            continue
        with pytest.raises(ProviderError) as info:
            run(response)
        assert (info.value.kind, info.value.status) == (kind, status)
        assert response.closed


def test_transport_errors_pass_through_and_other_exceptions_become_unexpected():
    class Raises:
        def __init__(self, exc):
            self.exc = exc

        def post(self, *args, **kwargs):
            raise self.exc

    for run in (lambda h: adapter(h).transcribe(stt_call(), budget()), lambda h: adapter(h).speak(tts_call(), budget())):
        with pytest.raises(ProviderError) as info:
            run(Raises(ProviderError("not_local")))
        assert info.value.kind == "not_local"
        with pytest.raises(ProviderError) as info:
            run(Raises(RuntimeError(BODY_MARKER)))
        assert info.value.kind == "unexpected" and BODY_MARKER not in str(info.value)


@pytest.mark.parametrize("base,key", [
    (None, KEY), ("", KEY), ("   ", KEY), (BASE, None), (BASE, ""), (BASE, "   "), (None, None),
    (BASE, "sk-fake\r\nX-Evil: 1"),
])
def test_unconfigured_never_calls_http(base, key):
    http = ScriptedHttp(ScriptedResponse(body=chat_json()), ScriptedResponse(body=chat_json()))
    a = adapter(http, key=key, base=base)
    ecall = EmbedCall(model_name="e", texts=["x"], dimensions=1, priority="live")
    for run in (lambda: a.chat(chat_call(), budget()),
                lambda: list(a.chat_stream(chat_call(), budget(), stream_deadline=1.0)),
                lambda: a.embed(ecall, budget()),
                lambda: a.transcribe(stt_call(), budget()),
                lambda: a.speak(tts_call(), budget())):
        with pytest.raises(ProviderError) as info:
            run()
        assert info.value.kind == "not_configured"
    assert http.calls == []


def test_a_key_is_optional_when_the_provider_does_not_require_one():
    http = ScriptedHttp(text_reply(), audio_reply())
    a = adapter(http, key=None, require_key=False)
    a.transcribe(stt_call(), budget())
    a.speak(tts_call(), budget())
    assert all("Authorization" not in c["headers"] for c in http.calls)


@pytest.mark.parametrize("require_local", [True, False])
def test_require_local_is_passed_to_all_five_calls(require_local):
    sse = b'data: {"choices":[{"delta":{"content":"a"}}]}\n\ndata: [DONE]\n\n'
    http = ScriptedHttp(ScriptedResponse(body=chat_json()), ScriptedResponse(chunks=[sse]),
                        ScriptedResponse(body=embed_json(1)), text_reply(), audio_reply())
    a = adapter(http)
    a.chat(chat_call(require_local=require_local), budget())
    list(a.chat_stream(chat_call(require_local=require_local), budget(), stream_deadline=1.0))
    a.embed(EmbedCall(model_name="e", texts=["x"], dimensions=1, priority="live", require_local=require_local),
            budget())
    a.transcribe(stt_call(require_local=require_local), budget())
    a.speak(tts_call(require_local=require_local), budget())
    assert [c["require_local"] for c in http.calls] == [require_local] * 5


def test_multipart_refuses_crlf_in_mime():
    http = ScriptedHttp(text_reply())
    for mime in ("audio/wav\r\nX-Evil: 1", "audio/wav\nX-Evil: 1", "audio/wav\r"):
        with pytest.raises(ProviderError) as info:
            adapter(http).transcribe(stt_call(mime_type=mime), budget())
        assert info.value.kind == "client"
    with pytest.raises(ProviderError) as info:
        adapter(http).transcribe(stt_call(model_name="m\r\nX-Evil: 1"), budget())
    assert info.value.kind == "client"
    assert http.calls == []


def test_key_never_in_repr_errors_or_logs(caplog):
    caplog.set_level(logging.DEBUG, logger="afi")
    tainted = (BODY_MARKER + " " + KEY).encode()
    texts: list[str] = []
    audio = stt_call(audio=PROMPT_MARKER.encode())
    cases = [
        lambda: adapter(ScriptedHttp(ScriptedResponse(status=500, body=tainted))).transcribe(audio, budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(status=401, body=tainted))).speak(
            tts_call(text=PROMPT_MARKER), budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(body=tainted))).transcribe(audio, budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(status=500, body=tainted))).chat(chat_call(), budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(body=tainted))).chat(chat_call(), budget()),
        lambda: adapter(ScriptedHttp(ScriptedResponse(body=b""))).speak(tts_call(text=PROMPT_MARKER), budget()),
        lambda: adapter(ScriptedHttp(), key=None).speak(tts_call(text=PROMPT_MARKER), budget()),
    ]
    for run in cases:
        with pytest.raises(ProviderError) as info:
            run()
        texts += [str(info.value), repr(info.value), repr(info.value.args)]
    ok = ScriptedHttp(ScriptedResponse(body=chat_json("reply-text-marker")))
    adapter(ok).chat(chat_call(), budget())
    texts += [repr(adapter(ok)), repr(stt_call(audio=PROMPT_MARKER.encode())), repr(tts_call(text=PROMPT_MARKER))]
    texts += [r.getMessage() for r in caplog.records] + [str(r.args) for r in caplog.records]
    assert any("provider=openai" in t for t in texts)  # the DEBUG line exists
    joined = "\n".join(texts)
    for secret in (KEY, BODY_MARKER, PROMPT_MARKER, "reply-text-marker", "Bearer", BASE):
        assert secret not in joined
    assert repr(adapter(ok)) == "OpenAIAdapter()"
