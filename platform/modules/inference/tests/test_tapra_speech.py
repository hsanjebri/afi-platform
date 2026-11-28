"""The Tapra speech adapter: checks before any byte, the documented multipart body, status mapping,
the WAV rule, and the two dinar headers. The network tests use a local fake server only."""
import io
import logging
import re
import time
import wave
from decimal import Decimal

import pytest
from pydantic import SecretStr

from modules.inference.adapters.base import Budget, ProviderError, SpeakCall, TranscribeCall
from modules.inference.adapters.http_client import GuardedHttpClient
from modules.inference.adapters.tapra_speech import (
    TAPRA_MAX_INPUT_CHARS,
    TAPRA_VOICES,
    TapraSpeechAdapter,
    parse_retry_after,
    parse_tnd,
)
from modules.inference.tests.fake_http_server import FakeHTTPServer, Hang, Respond
from modules.inference.tests.netaudit import NetworkAudit

KEY = "tapra_sk_live_fake_0123456789"
TEXT = "Aslema, chnawiya el marché elli fi khatar?"
VOICE = "youssef"
LIVE_BASE = "https://api.tapra.tn"


def budget(deadline_s: float = 5.0, read_s: float = 1.0) -> Budget:
    return Budget(connect_s=1.0, read_s=read_s, deadline=time.monotonic() + deadline_s)


def wav(rate: int = 16000, channels: int = 1, width: int = 2, frames: int = 160) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(b"\x00" * (frames * channels * width))
    return buffer.getvalue()


def http() -> GuardedHttpClient:
    return GuardedHttpClient(is_local=lambda host, addresses: True)


def adapter(server: FakeHTTPServer | None = None, *, key: str | None = KEY,
            base_url: str | None = None) -> TapraSpeechAdapter:
    secret = SecretStr(key) if key is not None else None
    return TapraSpeechAdapter(secret, http(), base_url=base_url or (server.url if server else LIVE_BASE))


def speak_call(text: str = TEXT, language: str = "ar-TN", voice: str | None = VOICE,
               model: str = "tapra-speak-v1") -> SpeakCall:
    return SpeakCall(model_name=model, text=text, language=language, voice=voice, priority="live",
                     require_local=False)


def fields_of(request) -> dict[str, str]:
    boundary = request.headers["content-type"].split("boundary=", 1)[1]
    delimiter = b"--" + boundary.encode("ascii")
    fields: dict[str, str] = {}
    for part in request.body.split(delimiter):
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        head, _, value = part.partition(b"\r\n\r\n")
        name = re.search(rb'name="([^"]+)"', head)
        assert name is not None
        fields[name.group(1).decode("ascii")] = value.decode("utf-8")
    return fields


# -- the documented request ----------------------------------------------------------------------


def test_sends_documented_multipart_fields():
    with FakeHTTPServer(Respond(200, body=wav())) as server:
        adapter(server).speak(speak_call(), budget())
    assert fields_of(server.requests[0]) == {
        "input": TEXT,
        "model": "tapra-speak-v1",
        "voice": VOICE,
        "language": "aeb",
        "numbers": "derja",
        "response_format": "wav",
        "sample_rate": "16000",
    }


def test_bearer_header_and_url_path():
    with FakeHTTPServer(Respond(200, body=wav())) as server:
        adapter(server).speak(speak_call(), budget())
    request = server.requests[0]
    assert request.method == "POST" and request.path == "/v1/audio/speech"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["user-agent"] == "afi-platform"
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")


def test_success_returns_wav_and_parsed_cost_and_balance():
    audio = wav()
    headers = [("X-Tapra-Cost-Tnd", "0.034"), ("X-Tapra-Balance-Tnd", "1.966")]
    with FakeHTTPServer(Respond(200, headers, audio)) as server:
        reply = adapter(server).speak(speak_call(), budget())
    assert reply.audio == audio and reply.mime_type == "audio/wav"
    assert reply.cost_tnd == Decimal("0.034")
    assert reply.balance_tnd == Decimal("1.966")


def test_missing_cost_and_balance_headers_are_none():
    with FakeHTTPServer(Respond(200, body=wav())) as server:
        reply = adapter(server).speak(speak_call(), budget())
    assert reply.cost_tnd is None and reply.balance_tnd is None


# -- status mapping ------------------------------------------------------------------------------


@pytest.mark.parametrize("status,kind", [(401, "auth"), (403, "auth"), (402, "quota"), (413, "client"),
                                         (400, "client"), (404, "client"), (500, "server"), (503, "server")])
def test_status_mapping(status, kind):
    with FakeHTTPServer(Respond(status, body=b'{"error": {"type": "x", "message": "y"}}')) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert (exc.value.kind, exc.value.status) == (kind, status)
    assert exc.value.retry_after_s is None


def test_429_is_rate_limited_with_retry_after_seconds():
    with FakeHTTPServer(Respond(429, [("Retry-After", "7")])) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert (exc.value.kind, exc.value.status, exc.value.retry_after_s) == ("rate_limited", 429, 7.0)


def test_429_with_http_date_retry_after_has_none():
    with FakeHTTPServer(Respond(429, [("Retry-After", "Wed, 21 Oct 2026 07:28:00 GMT")])) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert exc.value.kind == "rate_limited" and exc.value.retry_after_s is None


def test_timeout_is_timeout():
    with FakeHTTPServer(Hang()) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget(deadline_s=2.0, read_s=0.2))
    assert exc.value.kind == "timeout"


# -- checks before any byte ----------------------------------------------------------------------


def _refused_without_network(call: SpeakCall, key: str | None = KEY, kind: str = "client") -> ProviderError:
    with NetworkAudit() as audit:
        with pytest.raises(ProviderError) as exc:
            adapter(key=key).speak(call, budget())
    audit.assert_no_network()
    assert exc.value.kind == kind
    return exc.value


def test_5000_chars_is_sent():
    text = "ا" * TAPRA_MAX_INPUT_CHARS
    with FakeHTTPServer(Respond(200, body=wav())) as server:
        adapter(server).speak(speak_call(text=text), budget())
    assert fields_of(server.requests[0])["input"] == text


def test_5001_chars_refused_without_socket():
    _refused_without_network(speak_call(text="a" * (TAPRA_MAX_INPUT_CHARS + 1)))


def test_empty_text_refused():
    _refused_without_network(speak_call(text=""))


@pytest.mark.parametrize("voice", ["hedi", "Youssef"])
def test_unknown_voice_refused_without_socket(voice):
    _refused_without_network(speak_call(voice=voice))


def test_azure_voice_name_refused_without_socket():
    _refused_without_network(speak_call(voice="ar-TN-HediNeural"))


@pytest.mark.parametrize("language", ["fr-FR", "ar-SA", "en-US", "ar-tn"])
def test_non_aeb_locale_refused_without_socket(language):
    _refused_without_network(speak_call(language=language))


def test_unknown_model_name_refused():
    _refused_without_network(speak_call(model="tapra-speak-v2"))


@pytest.mark.parametrize("key", [None, "", "   "])
def test_missing_or_blank_key_is_not_configured(key):
    _refused_without_network(speak_call(), key=key, kind="not_configured")


def test_key_with_newline_is_not_configured():
    _refused_without_network(speak_call(), key="tapra_sk_live_ok\nInjected: 1", kind="not_configured")


# -- the reply must be a 16 kHz mono WAV ---------------------------------------------------------


def test_non_wav_200_is_invalid_response():
    with FakeHTTPServer(Respond(200, body=b"ID3 not a wav")) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert exc.value.kind == "invalid_response"


@pytest.mark.parametrize("body", [b"RIFF not a wav", wav(frames=0), wav()[:44 + 80 * 2]])
def test_paid_2xx_with_unusable_audio_keeps_charged_amounts(body):
    # Tapra bills the 2xx whatever the body is: the two headers must reach the caller with the error.
    headers = [("X-Tapra-Cost-Tnd", "0.034"), ("X-Tapra-Balance-Tnd", "1.966")]
    with FakeHTTPServer(Respond(200, headers, body)) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert exc.value.kind == "invalid_response"
    assert (exc.value.cost_tnd, exc.value.balance_tnd) == (Decimal("0.034"), Decimal("1.966"))


def test_wrong_sample_rate_is_invalid_response():
    with FakeHTTPServer(Respond(200, body=wav(rate=8000))) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert exc.value.kind == "invalid_response"


def test_header_only_wav_is_invalid_response():
    # 44 bytes of header, zero frames: a WAV that is valid metadata and pure silence.
    body = wav(frames=0)
    assert len(body) == 44
    with FakeHTTPServer(Respond(200, body=body)) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert exc.value.kind == "invalid_response"


def test_truncated_wav_is_invalid_response():
    # The header still declares 160 frames; the body stops after 80.
    body = wav()[:44 + 80 * 2]
    assert len(body) < len(wav())
    with FakeHTTPServer(Respond(200, body=body)) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget())
    assert exc.value.kind == "invalid_response"


def test_oversize_body_is_invalid_response():
    body = b"RIFF" + b"\x00" * (4_194_304 + 8)
    with FakeHTTPServer(Respond(200, body=body)) as server:
        with pytest.raises(ProviderError) as exc:
            adapter(server).speak(speak_call(), budget(deadline_s=10.0))
    assert exc.value.kind == "invalid_response"


# -- the two headers' parsers --------------------------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    ("0", Decimal("0")), ("0.003", Decimal("0.003")), ("1234567.123", Decimal("1234567.123")),
    ("1.2345", None), ("12345678", None), ("-1", None), ("1e3", None), ("abc", None), ("", None), (None, None),
])
def test_parse_tnd_boundaries(value, expected):
    assert parse_tnd(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("0", 0.0), ("99999", 99999.0), ("100000", None), ("1.5", None), ("", None), (None, None),
    ("Wed, 21 Oct 2026 07:28:00 GMT", None),
])
def test_parse_retry_after_boundaries(value, expected):
    assert parse_retry_after(value) == expected


def test_voice_table_is_the_documented_eleven():
    assert TAPRA_VOICES == {"youssef", "karim", "anis", "hamza", "mehdi", "walid",
                            "zeineb", "sarra", "rim", "mariem", "ines"}


# -- nothing private in texts, logs or reprs -----------------------------------------------------


def test_key_never_in_exception_text():
    failures = []
    for status in (401, 402, 429, 500, 400):
        with FakeHTTPServer(Respond(status, [("X-Tapra-Cost-Tnd", KEY)], (KEY + TEXT).encode())) as server:
            with pytest.raises(ProviderError) as exc:
                adapter(server).speak(speak_call(), budget())
            failures.append(exc.value)
    with NetworkAudit():
        for call in (speak_call(text="a" * (TAPRA_MAX_INPUT_CHARS + 1)),
                     speak_call(voice="ar-TN-HediNeural"), speak_call(language="fr-FR")):
            with pytest.raises(ProviderError) as exc:
                adapter().speak(call, budget())
            failures.append(exc.value)
    assert KEY not in repr(adapter())
    for error in failures:
        for text in (str(error), repr(error), repr(error.args)):
            assert KEY not in text and TEXT not in text


def test_no_text_key_or_header_in_any_log_record(caplog):
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    headers = [("X-Tapra-Cost-Tnd", "0.034"), ("X-Tapra-Balance-Tnd", "1.966")]
    with FakeHTTPServer(Respond(200, headers, wav())) as server:
        adapter(server).speak(speak_call(), budget())
    with FakeHTTPServer(Respond(429, [("Retry-After", "7")])) as server:
        with pytest.raises(ProviderError):
            adapter(server).speak(speak_call(), budget())
    with FakeHTTPServer(Respond(200, body=b"not a wav")) as server:
        with pytest.raises(ProviderError):
            adapter(server).speak(speak_call(), budget())
    rendered = "\n".join(record.getMessage() + repr(record.args) for record in caplog.records)
    for forbidden in (KEY, TEXT, "x-tapra", "0.034", "1.966", "Bearer"):
        assert forbidden not in rendered


def test_payload_fields_not_in_repr():
    call = speak_call()
    assert TEXT not in repr(call)
    assert repr(adapter()) == "TapraSpeechAdapter()"
    assert KEY not in repr(adapter())


def test_transcribe_is_client():
    with NetworkAudit() as audit:
        with pytest.raises(ProviderError) as exc:
            adapter().transcribe(TranscribeCall(model_name="tapra-speak-v1", audio=wav(),
                                                mime_type="audio/wav", language="ar-TN", priority="live"),
                                 budget())
    assert exc.value.kind == "client"
    audit.assert_no_network()
