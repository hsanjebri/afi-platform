"""The Azure speech adapter, against a recording stand-in for the HTTP client (no network)."""
import io
import json
import logging
import socket
import wave

import pytest
from pydantic import SecretStr

from modules.inference.adapters.azure_speech import AZURE_STT_RATES, AzureSpeechAdapter
from modules.inference.adapters.base import Budget, ProviderError, SpeakCall, TranscribeCall

KEY = "azure-fake-key-0123456789"
TEXT_MARKER = "TEXT-MARKER-do-not-leak"
BUDGET = Budget(connect_s=1, read_s=1, deadline=10**12)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the adapter tests must not open a socket")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def wav(rate: int = 16000, channels: int = 1, width: int = 2, frames: int = 160) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(b"\x00" * (frames * channels * width))
    return buffer.getvalue()


class Response:
    def __init__(self, status: int = 200, body: bytes = b""):
        self.status = status
        self.content_type = None
        self._body = body
        self.closed = False

    def iter_bytes(self):
        yield self._body

    def read(self, max_bytes: int) -> bytes:
        return self._body[:max_bytes]

    def extend_deadline(self, deadline: float) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class Http:
    def __init__(self, *responses: Response, raises: Exception | None = None):
        self.responses = list(responses)
        self.raises = raises
        self.calls: list[dict] = []

    def post(self, url, headers, body, budget, *, require_local):
        self.calls.append({"url": url, "headers": headers, "body": body, "require_local": require_local})
        if self.raises is not None:
            raise self.raises
        return self.responses.pop(0)


def adapter(http: Http, region: str | None = "westeurope", key: str | None = KEY) -> AzureSpeechAdapter:
    return AzureSpeechAdapter(region, http, SecretStr(key) if key is not None else None)


def stt_call(audio: bytes | None = None, mime: str = "audio/wav", language: str | None = "fr-FR",
             require_local: bool = False) -> TranscribeCall:
    return TranscribeCall(model_name="short-audio-v1", audio=wav() if audio is None else audio,
                          mime_type=mime, language=language, priority="live", require_local=require_local)


def tts_call(text: str = "bonjour", language: str = "fr-FR", voice: str | None = "fr-FR-DeniseNeural") -> SpeakCall:
    return SpeakCall(model_name="neural-tts-v1", text=text, language=language, voice=voice,
                     priority="live", require_local=False)


def success(text: str = "bonjour", ticks: int = 12_000_000) -> Response:
    return Response(200, json.dumps({"RecognitionStatus": "Success", "DisplayText": text,
                                     "Duration": ticks}).encode())


def test_transcribe_builds_documented_request():
    audio = wav()
    http = Http(success())
    reply = adapter(http).transcribe(stt_call(audio), BUDGET)
    (sent,) = http.calls
    assert sent["url"] == ("https://westeurope.stt.speech.microsoft.com/speech/recognition/conversation/"
                           "cognitiveservices/v1?language=fr-FR&format=simple")
    assert sent["headers"] == {
        "Ocp-Apim-Subscription-Key": KEY,
        "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
        "Accept": "application/json",
    }
    assert sent["body"] == audio
    assert sent["require_local"] is False
    assert reply.text == "bonjour"
    assert reply.audio_ms == 1200


@pytest.mark.parametrize("rate", [8000, 16000])
def test_transcribe_declares_the_wav_rate(rate):
    assert rate in AZURE_STT_RATES
    http = Http(success())
    adapter(http).transcribe(stt_call(wav(rate=rate)), BUDGET)
    assert http.calls[0]["headers"]["Content-Type"].endswith(f"samplerate={rate}")


@pytest.mark.parametrize("case", ["rate24000", "rate48000", "rate7999", "rate16001", "stereo", "eight_bit",
                                  "mime", "non_riff", "empty", "bad_locale", "no_locale"])
def test_transcribe_refuses_unaccepted_rate_or_format_without_sending(case):
    http = Http(success())
    call = {
        "rate24000": lambda: stt_call(wav(rate=24000)),
        "rate48000": lambda: stt_call(wav(rate=48000)),
        "rate7999": lambda: stt_call(wav(rate=7999)),
        "rate16001": lambda: stt_call(wav(rate=16001)),
        "stereo": lambda: stt_call(wav(channels=2)),
        "eight_bit": lambda: stt_call(wav(width=1)),
        "mime": lambda: stt_call(mime="audio/ogg"),
        "non_riff": lambda: stt_call(b"OggS" + b"\x00" * 64),
        "empty": lambda: stt_call(b""),
        "bad_locale": lambda: stt_call(language="fr"),
        "no_locale": lambda: stt_call(language=None),
    }[case]()
    with pytest.raises(ProviderError) as exc:
        adapter(http).transcribe(call, BUDGET)
    assert exc.value.kind == "client"
    assert http.calls == []


def test_transcribe_success_returns_display_text():
    reply = adapter(Http(success("Où est l'appel d'offres ?", 5_000_000))).transcribe(stt_call(), BUDGET)
    assert reply.text == "Où est l'appel d'offres ?"
    assert reply.language == "fr-FR"
    assert reply.audio_ms == 500


@pytest.mark.parametrize("status", ["NoMatch", "InitialSilenceTimeout", "BabbleTimeout"])
def test_transcribe_no_match_returns_empty_text(status):
    body = json.dumps({"RecognitionStatus": status}).encode()
    assert adapter(Http(Response(200, body))).transcribe(stt_call(), BUDGET).text == ""


@pytest.mark.parametrize("body", [
    json.dumps({"RecognitionStatus": "Error"}).encode(),
    json.dumps({"RecognitionStatus": "Success"}).encode(),
    json.dumps({"RecognitionStatus": "Success", "DisplayText": 3}).encode(),
    json.dumps({"RecognitionStatus": "Success", "DisplayText": "x", "Duration": -1}).encode(),
    json.dumps({}).encode(),
    json.dumps([1]).encode(),
    b"not json",
    b"\xff\xfe",
])
def test_transcribe_unknown_status_is_invalid_response(body):
    with pytest.raises(ProviderError) as exc:
        adapter(Http(Response(200, body))).transcribe(stt_call(), BUDGET)
    assert exc.value.kind == "invalid_response"


def test_speak_escapes_text_in_ssml():
    http = Http(Response(200, b"RIFF....WAVE"))
    reply = adapter(http).speak(tts_call(text="a < b & c </voice><x>"), BUDGET)
    (sent,) = http.calls
    assert sent["url"] == "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1"
    assert sent["body"].decode() == (
        "<speak version='1.0' xml:lang='fr-FR'><voice name='fr-FR-DeniseNeural'>"
        "a &lt; b &amp; c &lt;/voice&gt;&lt;x&gt;</voice></speak>")
    assert sent["headers"] == {
        "Ocp-Apim-Subscription-Key": KEY,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm",
        "User-Agent": "afi-platform",
    }
    assert reply.audio == b"RIFF....WAVE"
    assert reply.mime_type == "audio/wav"


@pytest.mark.parametrize("voice,language", [
    (None, "fr-FR"), ("", "fr-FR"), ("fr-FR-Denise", "fr-FR"), ("fr-FR-DeniseNeural'><x/>", "fr-FR"),
    ("fr-FR-Denise Neural", "fr-FR"), ("FR-fr-DeniseNeural", "fr-FR"),
    ("fr-FR-DeniseNeural", "fr-FR' x='"), ("fr-FR-DeniseNeural", "fr"),
])
def test_speak_rejects_bad_voice_without_sending(voice, language):
    http = Http(Response(200, b"RIFF"))
    with pytest.raises(ProviderError) as exc:
        adapter(http).speak(tts_call(voice=voice, language=language), BUDGET)
    assert exc.value.kind == "client"
    assert http.calls == []


def test_speak_non_riff_body_is_invalid_response():
    with pytest.raises(ProviderError) as exc:
        adapter(Http(Response(200, b"ID3 not a wav"))).speak(tts_call(), BUDGET)
    assert exc.value.kind == "invalid_response"


@pytest.mark.parametrize("region,key", [(None, KEY), ("westeurope", None), ("", KEY), ("westeurope", "  "),
                                        ("westeurope", "k\nx")])
def test_missing_key_or_region_is_not_configured_without_sending(region, key):
    http = Http(success())
    a = AzureSpeechAdapter(region, http, SecretStr(key) if key is not None else None)
    for run in (lambda: a.transcribe(stt_call(), BUDGET), lambda: a.speak(tts_call(), BUDGET)):
        with pytest.raises(ProviderError) as exc:
            run()
        assert exc.value.kind == "not_configured"
    assert http.calls == []


@pytest.mark.parametrize("region", ["Westeurope", "w", "a" * 33, "west.europe", "west/europe", "we-st"])
def test_bad_region_is_refused_without_sending(region):
    http = Http(success())
    with pytest.raises(ProviderError) as exc:
        adapter(http, region=region).transcribe(stt_call(), BUDGET)
    assert exc.value.kind == "client"
    assert http.calls == []


@pytest.mark.parametrize("status,kind", [
    (401, "auth"), (403, "auth"), (408, "timeout"), (429, "rate_limited"), (500, "server"),
    (503, "server"), (400, "client"), (404, "client"),
])
def test_status_mapping(status, kind):
    for run in (lambda a: a.transcribe(stt_call(), BUDGET), lambda a: a.speak(tts_call(), BUDGET)):
        response = Response(status, b"body")
        with pytest.raises(ProviderError) as exc:
            run(adapter(Http(response)))
        assert (exc.value.kind, exc.value.status) == (kind, status)
        assert response.closed


def test_key_never_in_exception_text():
    failures = []
    for status in (401, 429, 500, 400):
        for run in (lambda a: a.transcribe(stt_call(), BUDGET), lambda a: a.speak(tts_call(text=TEXT_MARKER), BUDGET)):
            with pytest.raises(ProviderError) as exc:
                run(adapter(Http(Response(status, KEY.encode()))))
            failures.append(exc.value)
    for raises in (RuntimeError(KEY + TEXT_MARKER), ProviderError("connect")):
        with pytest.raises(ProviderError) as exc:
            adapter(Http(raises=raises)).transcribe(stt_call(), BUDGET)
        failures.append(exc.value)
    with pytest.raises(ProviderError) as exc:
        adapter(Http(Response(200, b"nope" + KEY.encode()))).transcribe(stt_call(), BUDGET)
    failures.append(exc.value)
    with pytest.raises(ProviderError) as exc:
        adapter(Http(Response(200, KEY.encode()))).speak(tts_call(), BUDGET)
    failures.append(exc.value)
    for error in failures:
        for text in (str(error), repr(error), repr(error.args)):
            assert KEY not in text
            assert TEXT_MARKER not in text
    assert KEY not in repr(adapter(Http()))


def test_unexpected_client_failure_becomes_unexpected_kind():
    with pytest.raises(ProviderError) as exc:
        adapter(Http(raises=RuntimeError("boom"))).speak(tts_call(), BUDGET)
    assert exc.value.kind == "unexpected"


def test_no_audio_text_key_or_header_in_any_log_record(caplog):
    caplog.set_level(logging.DEBUG)
    a = adapter(Http(success(TEXT_MARKER), Response(200, b"RIFF" + b"\x01" * 8), Response(500, b"x"),
                     Response(200, b"garbage")))
    a.transcribe(stt_call(), BUDGET)
    a.speak(tts_call(text=TEXT_MARKER), BUDGET)
    with pytest.raises(ProviderError):
        a.speak(tts_call(text=TEXT_MARKER), BUDGET)
    with pytest.raises(ProviderError):
        a.speak(tts_call(text=TEXT_MARKER), BUDGET)
    with pytest.raises(ProviderError):
        a.transcribe(stt_call(wav(rate=24000)), BUDGET)
    rendered = "\n".join(r.getMessage() + repr(r.args) for r in caplog.records)
    for forbidden in (KEY, TEXT_MARKER, "Ocp-Apim", "RIFF"):
        assert forbidden not in rendered


def test_payload_fields_are_not_in_model_repr():
    call = stt_call()
    assert "RIFF" not in repr(call)
    assert TEXT_MARKER not in repr(tts_call(text=TEXT_MARKER))


# -- the pre-send check (#197) -------------------------------------------------------------------


@pytest.mark.parametrize("voice,language", [
    (None, "ar-TN"), ("", "ar-TN"), ("Hedi", "ar-TN"), ("ar-TN-HediNeural", "ar-tn"),
    ("ar-TN-HediNeural", "fr"),
])
def test_check_speak_rejects_bad_voice_without_io(voice, language):
    http = Http(Response(200, b"RIFF"))
    with pytest.raises(ProviderError) as exc:
        adapter(http).check_speak(language, voice)
    assert exc.value.kind == "client"
    assert http.calls == []


def test_check_speak_accepts_neural_voice():
    http = Http()
    adapter(http).check_speak("ar-TN", "ar-TN-HediNeural")  # no raise, no I/O
    assert http.calls == []
