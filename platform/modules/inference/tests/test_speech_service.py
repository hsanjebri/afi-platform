"""The speech call path of the service (`transcribe`, `speak`) over the in-process FakeAdapter registered as the
`azure` provider. Audio bytes and texts are generated here; fake values only, no network."""
import hashlib
import hmac
import io
import json
import logging
import time
import wave
from contextlib import contextmanager
from decimal import Decimal

import pytest
from pydantic import SecretStr

from kernel.config import InferenceSettings, Settings
from modules.inference import service
from modules.inference.adapters.azure_speech import AzureSpeechAdapter
from modules.inference.adapters.base import Budget, SpeakReply
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.adapters.http_client import GuardedHttpClient
from modules.inference.adapters.tapra_speech import TapraSpeechAdapter
from modules.inference.cache import MemoryCache
from modules.inference.contract import (
    NoModelAvailable,
    PolicyBlocked,
    SpeakRequest,
    TranscribeRequest,
    UnknownTask,
    speak,
    transcribe,
)
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.protection import Built, request_sources
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.fake_http_server import FakeHTTPServer, Respond
from modules.inference.tests.guards_double import TEST_KEY, MemoryGuards, SpyGuards
from modules.inference.tests.helpers import write_registry

AUDIO = b"RIFF-fake-audio-bytes-" + bytes(range(40))
SPOKEN = "Texte a dire SPOKEN-MARKER-77"
TRANSCRIPT = "TRANSCRIPT-MARKER-88"
DINAR_TEXT = "Le montant est 9999 DT"


def _models():
    return [
        {"id": "azure.stt", "provider": "azure", "name": "stt-name", "clearance": "internal",
         "operations": ["transcribe"], "enabled": True},
        {"id": "azure.tts", "provider": "azure", "name": "tts-name", "clearance": "internal",
         "operations": ["speak"], "enabled": True},
    ]


def _tasks():
    return [
        {"task": "voice.transcribe", "operation": "transcribe", "priority": "live", "model": "azure.stt"},
        {"task": "voice.speak", "operation": "speak", "priority": "live", "model": "azure.tts"},
    ]


class Speech:
    """A runtime for one test: the registry, the fake speech adapter, the guards, the meter sink."""

    def __init__(self, tmp_path, script, guards, cache, adapter, *, models=None, tasks=None, adapters=None,
                 **settings_kw):
        path = write_registry(tmp_path, models or _models(), tasks or _tasks())
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False, **settings_kw))
        self.adapter = adapter or FakeAdapter(script)
        self.guards = guards
        self.sink = MemorySink()
        self.rt = build_runtime(settings, adapters=adapters if adapters is not None else {"azure": self.adapter},
                                guards=guards, cache=cache, meter=AsyncMeter(self.sink, flush_interval_s=0.05))

    def rows(self):
        self.rt.meter.flush(2.0)
        return self.sink.rows


@contextmanager
def speech_runtime(tmp_path, *, script=None, guards=None, cache=None, adapter=None, models=None, tasks=None,
                   adapters=None, **settings_kw):
    world = Speech(tmp_path, script, guards or MemoryGuards(), cache, adapter, models=models, tasks=tasks,
                   adapters=adapters, **settings_kw)
    try:
        with use_runtime(world.rt):
            yield world
    finally:
        shutdown(world.rt, timeout_s=0.5)


def stt(level="internal", **kw):
    return TranscribeRequest(task="voice.transcribe", audio=AUDIO, mime_type="audio/wav", level=level, **kw)


def tts(level="internal", text=SPOKEN, **kw):
    return SpeakRequest(task="voice.speak", text=text, language="fr-FR", voice="fr-FR-FakeNeural", level=level, **kw)


def expected_audio_digest(mime="audio/wav"):
    canonical = json.dumps({"kind": "audio", "mime_type": mime, "bytes": len(AUDIO),
                            "sha256": hashlib.sha256(AUDIO).hexdigest()}, sort_keys=True)
    return hmac.new(TEST_KEY, canonical.encode("utf-8"), hashlib.sha256).hexdigest()


class OrderedAdapter(FakeAdapter):
    """Logs every send into the guards' event list, to prove the egress record came first."""

    def __init__(self, events, script=None):
        super().__init__(script)
        self.events = events

    def transcribe(self, call, budget):
        self.events.append("send")
        return super().transcribe(call, budget)

    def speak(self, call, budget):
        self.events.append("send")
        return super().speak(call, budget)


class RecordingAdapter(FakeAdapter):
    """Keeps the call objects the adapter received."""

    def __init__(self, script=None):
        super().__init__(script)
        self.received = []

    def transcribe(self, call, budget):
        self.received.append(call)
        return super().transcribe(call, budget)

    def speak(self, call, budget):
        self.received.append(call)
        return super().speak(call, budget)


# -- the happy paths -----------------------------------------------------------------------------


def test_transcribe_through_service_reaches_speech_adapter(tmp_path):
    adapter = RecordingAdapter()
    with speech_runtime(tmp_path, adapter=adapter) as world:
        transcribe(stt(language="ar-TN"))
    assert [(c[0], c[1]) for c in adapter.calls] == [("transcribe", "stt-name")]
    call = adapter.received[0]
    assert call.audio == AUDIO and call.mime_type == "audio/wav" and call.language == "ar-TN"
    assert call.priority == "live" and call.require_local is False  # internal audio, external engine
    assert len(world.guards.records) == 1


def test_builder_has_transcribe_branch_that_never_reads_messages(tmp_path, monkeypatch):
    class NoMessages:
        task = "voice.transcribe"

        @property
        def messages(self):
            raise AssertionError("the transcribe builder read messages")

    build = service._builder(NoMessages(), "transcribe")
    built = build(None, ())
    assert isinstance(built, Built) and built.outbound == [] and built.wire == ()

    def forbidden(*a, **k):
        raise AssertionError("a transcribe call entered the chat builder")

    monkeypatch.setattr(service, "_chat_builder", forbidden)
    adapter = FakeAdapter()
    with speech_runtime(tmp_path, adapter=adapter):
        transcribe(stt())
    assert len(adapter.calls) == 1


def test_transcribe_returns_transcription(tmp_path):
    with speech_runtime(tmp_path, script={"stt-name": [f"reply:{TRANSCRIPT}"]}) as world:
        result = transcribe(stt(language="fr-FR"))
        guards_seen = dict(world.guards.calls)
    assert result.task == "voice.transcribe" and result.text == TRANSCRIPT and result.language == "fr-FR"
    u = result.usage
    assert (u.provider, u.model, u.cached, u.fallback_used) == ("azure", "azure.stt", False, False)
    assert u.input_tokens == 0 and u.output_tokens == 0 and u.latency_ms >= 0 and len(u.trace_id) == 32
    assert guards_seen.get("redact", 0) == 0 and guards_seen.get("scan", 0) == 0  # audio is not scanned


def test_speak_returns_speech(tmp_path):
    adapter = RecordingAdapter()
    with speech_runtime(tmp_path, adapter=adapter):
        result = speak(tts())
    assert result.task == "voice.speak" and result.mime_type == "audio/wav" and result.audio[:4] == b"RIFF"
    assert result.usage.provider == "azure" and result.usage.model == "azure.tts" and not result.usage.cached
    call = adapter.received[0]
    assert (call.text, call.language, call.voice, call.priority) == (SPOKEN, "fr-FR", "fr-FR-FakeNeural", "live")


# -- the level gate ------------------------------------------------------------------------------


@pytest.mark.parametrize("operation", ["transcribe", "speak"])
def test_unlabelled_audio_never_reaches_external_engine(tmp_path, operation):
    request = stt(level=None) if operation == "transcribe" else tts(level=None)
    fn = transcribe if operation == "transcribe" else speak
    assert request.data_level() == "confidential"
    with speech_runtime(tmp_path) as world:
        with pytest.raises(PolicyBlocked) as err:
            fn(request)
        rows = world.rows()
    assert err.value.level == "confidential"
    assert world.adapter.calls == []  # before any adapter call
    assert world.guards.records == [] and dict(world.guards.calls) == {}
    assert [(r.operation, r.outcome, r.data_level) for r in rows] == [(operation, "blocked", "confidential")]


@pytest.mark.parametrize("operation", ["transcribe", "speak"])
@pytest.mark.parametrize("level,allowed", [("public", True), ("internal", True), ("confidential", False),
                                           ("personal", False)])
def test_speech_level_boundaries(tmp_path, operation, level, allowed):
    request = stt(level=level) if operation == "transcribe" else tts(level=level)
    fn = transcribe if operation == "transcribe" else speak
    with speech_runtime(tmp_path) as world:
        if allowed:
            fn(request)
            assert [c[0] for c in world.adapter.calls] == [operation]
        else:
            with pytest.raises(PolicyBlocked):
                fn(request)
            assert world.adapter.calls == []
            assert world.guards.records == []


# -- the egress record ---------------------------------------------------------------------------


def test_external_audio_send_writes_egress_record_first(tmp_path):
    guards = SpyGuards()
    adapter = OrderedAdapter(guards.events)
    with speech_runtime(tmp_path, guards=guards, adapter=adapter):
        transcribe(stt(level="public"))
    assert guards.events == ["record", "send"]
    (record,) = guards.records
    assert record.payload_digest == expected_audio_digest()
    assert (record.task, record.provider, record.model, record.level) == ("voice.transcribe", "azure", "azure.stt",
                                                                          "public")
    assert record.mapping_id is None and record.findings == [] and record.blocked is False and record.replaced == 0
    dumped = record.model_dump_json()
    assert hashlib.sha256(AUDIO).hexdigest() not in dumped  # only the keyed digest is stored
    assert AUDIO.hex() not in dumped and "RIFF" not in dumped


@pytest.mark.parametrize("operation", ["transcribe", "speak"])
@pytest.mark.parametrize("switch", ["fail_record", "fail_digest"])
def test_egress_record_failure_sends_no_audio(tmp_path, operation, switch):
    guards = MemoryGuards()
    setattr(guards, switch, True)
    fn, request = (transcribe, stt()) if operation == "transcribe" else (speak, tts())
    with speech_runtime(tmp_path, guards=guards) as world:
        with pytest.raises(NoModelAvailable):
            fn(request)
    assert world.adapter.calls == [] and guards.records == []


def test_speak_text_is_scanned_and_recorded(tmp_path):
    guards = SpyGuards()
    adapter = OrderedAdapter(guards.events)
    with speech_runtime(tmp_path, guards=guards, adapter=adapter):
        speak(tts(level="internal"))
    assert SPOKEN in guards.scanned
    assert all(r.clearance == "internal" and r.level == "internal" and r.model == "azure.tts"
               for r in guards.scan_requests)
    assert guards.events[-2:] == ["record", "send"]
    (record,) = guards.records
    assert (record.provider, record.model, record.task) == ("azure", "azure.tts", "voice.speak")
    assert SPOKEN not in record.model_dump_json()


def test_speak_text_is_redacted_like_any_external_text(tmp_path):
    adapter = RecordingAdapter()
    with speech_runtime(tmp_path, adapter=adapter):
        speak(tts(text="Appelez le 00000000 demain"))
    assert "00000000" not in adapter.received[0].text  # the CIN-shaped value was removed before the send


def test_speak_scan_refusal_stops_the_send(tmp_path):
    guards = SpyGuards()
    with speech_runtime(tmp_path, guards=guards) as world:
        with pytest.raises(PolicyBlocked) as err:
            speak(tts(level="internal", text=DINAR_TEXT))  # an amount is confidential: above the clearance
        rows = world.rows()
    assert err.value.level == "confidential"
    assert world.adapter.calls == [] and guards.records == []
    assert any(DINAR_TEXT == t for t in guards.scanned)
    assert [r.outcome for r in rows] == ["failed", "blocked"] and rows[0].error_kind == "scan_refused"


# -- the cache -----------------------------------------------------------------------------------


@pytest.mark.parametrize("operation", ["transcribe", "speak"])
def test_speech_never_touches_cache(tmp_path, operation):
    class Spy(MemoryCache):
        def __init__(self):
            super().__init__()
            self.gets, self.sets = [], []

        def get(self, key, *, limit_s):
            self.gets.append(key)
            return super().get(key, limit_s=limit_s)

        def set(self, key, value, ttl_s, *, limit_s):
            self.sets.append(key)
            return super().set(key, value, ttl_s, limit_s=limit_s)

    cache = Spy()
    fn, request = (transcribe, stt(level="public")) if operation == "transcribe" else (speak, tts(level="public"))
    with speech_runtime(tmp_path, cache=cache) as world:
        first, second = fn(request), fn(request)
    assert cache.gets == [] and cache.sets == []
    assert len(world.adapter.calls) == 2 and not first.usage.cached and not second.usage.cached


# -- logs, errors and the meter ------------------------------------------------------------------


def test_speech_logs_and_meter_hold_no_text(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    guards = MemoryGuards()
    markers = [SPOKEN, TRANSCRIPT, AUDIO.hex(), "RIFF-fake", "SPOKEN-MARKER", "TRANSCRIPT-MARKER"]
    errors = []
    with speech_runtime(tmp_path, guards=guards, script={"stt-name": [f"reply:{TRANSCRIPT}"]}) as world:
        transcribe(stt())
        speak(tts())
        for call in (lambda: transcribe(stt(level=None)), lambda: speak(tts(level=None)),
                     lambda: speak(tts(text=DINAR_TEXT + " SPOKEN-MARKER"))):
            with pytest.raises(PolicyBlocked) as err:
                call()
            errors.append(repr(err.value) + str(err.value))
        guards.fail_record = True
        for call in (lambda: transcribe(stt()), lambda: speak(tts())):
            with pytest.raises(NoModelAvailable) as err:
                call()
            errors.append(repr(err.value) + str(err.value))
        rows = world.rows()
    blob = "\n".join([caplog.text, *errors, *(r.model_dump_json() for r in rows)])
    assert len(rows) >= 7 and caplog.text
    for marker in markers:
        assert marker not in blob
    assert all(r.input_tokens == 0 and r.output_tokens == 0 for r in rows)


def test_speech_uses_live_policy_bounds(tmp_path):
    with speech_runtime(tmp_path, script={"stt-name": ["fail:timeout", "ok"]}, live_connect_s=1.5, live_read_s=2.5,
                        live_attempt_s=4.0, live_call_s=9.0, live_max_attempts=2, live_backoff_s=0.01) as world:
        before = time.monotonic()
        transcribe(stt())
        speak(tts())
        after = time.monotonic()
    budgets = [c[2] for c in world.adapter.calls]
    assert [c[0] for c in world.adapter.calls] == ["transcribe", "transcribe", "speak"]  # the retry is bounded too
    for b in budgets:
        assert isinstance(b, Budget) and b.connect_s == 1.5 and b.read_s == 2.5
        assert before < b.deadline <= after + 4.0


def test_unconfigured_azure_is_no_model_available(tmp_path):
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=write_registry(tmp_path, _models(), _tasks()), allow_fake=False,
        meter="memory", cache_enabled=False))
    rt = build_runtime(settings, guards=MemoryGuards())  # the real azure adapter: no region, no key
    try:
        with use_runtime(rt):
            with pytest.raises(NoModelAvailable) as err:
                transcribe(stt())
            with pytest.raises(NoModelAvailable):
                speak(tts())
            assert "not_configured" in str(err.value)
    finally:
        shutdown(rt, timeout_s=0.5)


def test_unknown_speech_task_is_refused(tmp_path):
    with speech_runtime(tmp_path):
        with pytest.raises(UnknownTask):
            transcribe(TranscribeRequest(task="voice.nothing", audio=AUDIO, mime_type="audio/wav", level="public"))


# -- pure helpers --------------------------------------------------------------------------------


def test_make_result_rejects_unknown_operation():
    with pytest.raises(ValueError):
        service._make_result("translate", "voice.transcribe", {}, None)


def test_request_sources_speech_branches():
    assert request_sources(stt()) == ()
    assert request_sources(tts()) == (SPOKEN,)


# -- Cohere first, Azure ar-TN as fallback (#196) --------------------------------------------------


def _cohere_world(tmp_path, cohere_http, azure_adapter, quota=None):
    from modules.inference.adapters.cohere_speech import CohereTranscribeAdapter
    from pydantic import SecretStr

    models = [
        {"id": "cohere.transcribe_ar", "provider": "cohere", "name": "cohere-transcribe-arabic-07-2026",
         "clearance": "internal", "operations": ["transcribe"], "enabled": True},
        *_models(),
    ]
    tasks = [{"task": "voice.transcribe", "operation": "transcribe", "priority": "live",
              "model": "cohere.transcribe_ar", "fallbacks": ["azure.stt"]}]
    path = write_registry(tmp_path, models, tasks)
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
        live_backoff_s=0.01))
    cohere = CohereTranscribeAdapter(cohere_http, SecretStr("cohere-fake-key-0123456789"), quota)
    guards = SpyGuards()
    sink = MemorySink()
    rt = build_runtime(settings, adapters={"cohere": cohere, "azure": azure_adapter}, guards=guards,
                       meter=AsyncMeter(sink, flush_interval_s=0.05))
    return rt, guards, sink


def _wav():
    from modules.inference.tests.test_azure_speech import wav
    return wav()


def _ar(level="internal"):
    return TranscribeRequest(task="voice.transcribe", audio=_wav(), mime_type="audio/wav", language="ar-TN",
                             level=level)


def test_cohere_answers_first(tmp_path):
    from modules.inference.tests.test_azure_speech import Http, Response
    azure = RecordingAdapter()
    http = Http(Response(200, json.dumps({"text": "TRANSCRIPT-COHERE"}).encode()))
    rt, guards, _ = _cohere_world(tmp_path, http, azure)
    try:
        with use_runtime(rt):
            result = transcribe(_ar())
    finally:
        shutdown(rt, timeout_s=0.5)
    assert result.text == "TRANSCRIPT-COHERE" and result.language == "ar-TN"
    assert (result.usage.provider, result.usage.model, result.usage.fallback_used) == (
        "cohere", "cohere.transcribe_ar", False)
    assert azure.received == [] and len(http.calls) == 1
    assert [(r.provider, r.model) for r in guards.records] == [("cohere", "cohere.transcribe_ar")]


@pytest.mark.parametrize("status", [429, 402])
def test_cohere_limit_goes_straight_to_azure(tmp_path, status):
    from modules.inference.tests.test_azure_speech import Http, Response
    azure = RecordingAdapter(script={"stt-name": ["reply:TRANSCRIPT-AZURE"]})
    http = Http(Response(status, b"{}"), Response(200, b'{"text": "never"}'))
    rt, guards, sink = _cohere_world(tmp_path, http, azure)
    try:
        with use_runtime(rt):
            result = transcribe(_ar())
        rt.meter.flush(2.0)
    finally:
        shutdown(rt, timeout_s=0.5)
    assert result.text == "TRANSCRIPT-AZURE" and result.usage.provider == "azure" and result.usage.fallback_used
    assert len(http.calls) == 1  # not retried
    assert azure.received[0].language == "ar-TN"  # Azure keeps the full locale
    assert [(r.provider, r.model) for r in guards.records] == [("cohere", "cohere.transcribe_ar"),
                                                               ("azure", "azure.stt")]
    failed = [(r.model, r.error_kind) for r in sink.rows if r.outcome == "failed"]
    assert failed == [("cohere.transcribe_ar", "quota")]


def test_spent_monthly_quota_sends_nothing_to_cohere(tmp_path):
    from modules.inference.quota import MemoryCounter, MonthlyQuota
    from modules.inference.tests.test_azure_speech import Http
    azure = RecordingAdapter(script={"stt-name": ["reply:TRANSCRIPT-AZURE"]})
    http = Http()
    rt, _, _ = _cohere_world(tmp_path, http, azure, quota=MonthlyQuota("cohere", 10, 10, False, MemoryCounter()))
    try:
        with use_runtime(rt):
            result = transcribe(_ar())
    finally:
        shutdown(rt, timeout_s=0.5)
    assert result.usage.provider == "azure" and http.calls == []


def test_unconfigured_cohere_falls_back_to_azure(tmp_path):
    from modules.inference.adapters.cohere_speech import CohereTranscribeAdapter
    from modules.inference.tests.test_azure_speech import Http
    azure = RecordingAdapter(script={"stt-name": ["reply:TRANSCRIPT-AZURE"]})
    http = Http()
    rt, _, _ = _cohere_world(tmp_path, http, azure)
    rt.adapters["cohere"] = CohereTranscribeAdapter(http, None)
    try:
        with use_runtime(rt):
            result = transcribe(_ar())
    finally:
        shutdown(rt, timeout_s=0.5)
    assert result.usage.provider == "azure" and http.calls == []


def test_unlabelled_audio_reaches_neither_engine(tmp_path):
    from modules.inference.tests.test_azure_speech import Http
    azure = RecordingAdapter()
    http = Http()
    rt, guards, _ = _cohere_world(tmp_path, http, azure)
    try:
        with use_runtime(rt), pytest.raises(PolicyBlocked):
            transcribe(_ar(level=None))
    finally:
        shutdown(rt, timeout_s=0.5)
    assert http.calls == [] and azure.received == [] and guards.records == []
# -- the Tapra derja fallback (#197) -------------------------------------------------------------

TAPRA_KEY = "tapra_sk_live_fake_0123456789"
DERJA = "Aslema, el marché elli fi khatar hedha houwa."


def _fallback_models(name: str = "tapra-name"):
    return [*_models(), {"id": "tapra.tts", "provider": "tapra", "name": name, "clearance": "internal",
                         "operations": ["speak"], "enabled": True}]


def _fallback_tasks():
    return [{"task": "voice.transcribe", "operation": "transcribe", "priority": "live", "model": "azure.stt"},
            {"task": "voice.speak", "operation": "speak", "priority": "live", "model": "azure.tts",
             "fallbacks": ["tapra.tts"]}]


def derja_tts(**kw):
    """A derja reply: the Azure voice for the primary model, the Tapra voice for the fallback."""
    kw.setdefault("language", "ar-TN")
    kw.setdefault("voice", "ar-TN-HediNeural")
    kw.setdefault("provider_voices", {"tapra": "youssef"})
    kw.setdefault("level", "internal")
    kw.setdefault("text", DERJA)
    return SpeakRequest(task="voice.speak", **kw)


def azure_down() -> FakeAdapter:
    return FakeAdapter({"tts-name": ["fail:not_configured"]})


def silent_wav() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


def multipart_fields(request) -> dict[str, str]:
    boundary = request.headers["content-type"].split("boundary=", 1)[1]
    fields: dict[str, str] = {}
    for part in request.body.split(b"--" + boundary.encode("ascii")):
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        head, _, value = part.partition(b"\r\n\r\n")
        name = head.split(b'name="', 1)[1].split(b'"', 1)[0].decode("ascii")
        fields[name] = value.decode("utf-8")
    return fields


class CostlyTapra(FakeAdapter):
    """The fake Tapra adapter, reporting the two dinar headers as the real one does."""

    def speak(self, call, budget):
        base = super().speak(call, budget)
        return base.model_copy(update={"cost_tnd": Decimal("0.034"), "balance_tnd": Decimal("1.966")})


def test_azure_unconfigured_is_served_by_tapra_with_fallback_used(tmp_path):
    tapra = RecordingAdapter()
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(),
                        adapters={"azure": azure_down(), "tapra": tapra}) as world:
        result = speak(derja_tts())
        rows = world.rows()
    assert result.usage.provider == "tapra" and result.usage.model == "tapra.tts"
    assert result.usage.fallback_used is True
    assert [c[0] for c in tapra.calls] == ["speak"]
    assert [(r.model, r.outcome, r.error_kind) for r in rows] == [
        ("azure.tts", "failed", "not_configured"), ("tapra.tts", "ok", None)]


def test_tapra_attempt_writes_egress_record(tmp_path):
    guards = SpyGuards()
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(), guards=guards,
                        adapters={"azure": azure_down(), "tapra": RecordingAdapter()}):
        speak(derja_tts())
    tapra_records = [r for r in guards.records if r.model == "tapra.tts"]
    assert len(tapra_records) == 1
    (record,) = tapra_records
    assert (record.provider, record.task, record.level) == ("tapra", "voice.speak", "internal")
    assert DERJA not in record.model_dump_json()


def test_tapra_receives_provider_voice_not_azure_name(tmp_path):
    tapra = RecordingAdapter()
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(),
                        adapters={"azure": azure_down(), "tapra": tapra}):
        speak(derja_tts(provider_voices={"tapra": "zeineb"}))
    call = tapra.received[0]
    assert (call.text, call.language, call.voice) == (DERJA, "ar-TN", "zeineb")


def test_azure_still_receives_azure_voice(tmp_path):
    azure = RecordingAdapter()
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(),
                        adapters={"azure": azure, "tapra": RecordingAdapter()}):
        speak(tts())
    assert [(c.text, c.language, c.voice) for c in azure.received] == [(SPOKEN, "fr-FR", "fr-FR-FakeNeural")]


class NoHttp:
    """An HTTP client that would fail the test if the adapter reached it."""

    def __init__(self):
        self.calls = []

    def post(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError("the Tapra adapter sent a request")


def test_check_speak_refusal_writes_no_egress_and_no_send(tmp_path):
    guards = SpyGuards()
    http = NoHttp()
    tapra = TapraSpeechAdapter(SecretStr(TAPRA_KEY), http)
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(), guards=guards,
                        adapters={"azure": azure_down(), "tapra": tapra}) as world:
        with pytest.raises(NoModelAvailable) as err:
            speak(tts(provider_voices={"tapra": "youssef"}))
        rows = world.rows()
    assert http.calls == [] and tapra  # no Tapra send
    assert [r.model for r in guards.records] == ["azure.tts"]  # the failed Azure attempt only
    failed = [r for r in rows if r.outcome == "failed"]
    assert [(r.model, r.error_kind) for r in failed] == [("azure.tts", "not_configured"), ("tapra.tts", "client")]
    assert "client" in str(err.value)


def test_confidential_level_is_policy_blocked_no_tapra_send(tmp_path):
    guards = SpyGuards()
    tapra = RecordingAdapter()
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(), guards=guards,
                        adapters={"azure": azure_down(), "tapra": tapra}):
        with pytest.raises(PolicyBlocked) as err:
            speak(derja_tts(level="confidential"))
    assert err.value.level == "confidential"
    assert tapra.calls == [] and guards.records == []


def test_unlabelled_level_follows_effective_level(tmp_path):
    tapra = RecordingAdapter()
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(),
                        adapters={"azure": azure_down(), "tapra": tapra}):
        with pytest.raises(PolicyBlocked) as err:
            speak(derja_tts(level=None))
    assert err.value.level == "confidential" and tapra.calls == []


def test_amount_in_reply_scan_refused_on_both_models_no_send(tmp_path):
    guards = SpyGuards()
    tapra = RecordingAdapter()
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(), guards=guards,
                        adapters={"azure": azure_down(), "tapra": tapra}):
        with pytest.raises(PolicyBlocked) as err:
            speak(derja_tts(text=DINAR_TEXT))
    assert err.value.level == "confidential"
    assert DINAR_TEXT in guards.scanned and tapra.calls == [] and guards.records == []


def test_speak_cost_metric_logged_as_numbers_without_text(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger="modules.inference.metrics")
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(),
                        adapters={"azure": azure_down(), "tapra": CostlyTapra()}):
        speak(derja_tts())
    metrics = [r.getMessage() for r in caplog.records if r.name == "modules.inference.metrics"]
    assert len(metrics) == 1
    (line,) = metrics
    assert line.startswith("speak_cost task=voice.speak model=tapra.tts")
    assert "cost_tnd=0.034" in line and "balance_tnd=1.966" in line
    assert DERJA not in line and "youssef" not in line


def test_speak_cost_metric_reaches_stderr_with_no_logging_configured(tmp_path, capsys):
    """api and worker configure no logging: the root stays at WARNING with no handler, so the metric
    channel itself must emit the line; no test-installed handler may be what makes it visible."""
    root = logging.getLogger()
    previous_level = root.level
    root.setLevel(logging.WARNING)  # the interpreter default, which nothing overrides in api or worker
    try:
        with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(),
                            adapters={"azure": azure_down(), "tapra": CostlyTapra()}):
            speak(derja_tts())
    finally:
        root.setLevel(previous_level)
    err = capsys.readouterr().err
    assert "speak_cost task=voice.speak model=tapra.tts" in err
    assert "cost_tnd=0.034" in err and "balance_tnd=1.966" in err


def test_charged_unusable_wav_still_logs_the_cost_metric(tmp_path, caplog):
    """Tapra bills a 2xx even when the WAV is malformed: the cost line must survive the failure."""
    caplog.set_level(logging.DEBUG, logger="modules.inference.metrics")
    headers = [("X-Tapra-Cost-Tnd", "0.034"), ("X-Tapra-Balance-Tnd", "1.966")]
    with FakeHTTPServer(Respond(200, headers, b"RIFF not a wav")) as server:
        http = GuardedHttpClient(is_local=lambda host, addresses: True)
        tapra = TapraSpeechAdapter(SecretStr(TAPRA_KEY), http, base_url=server.url)
        with speech_runtime(tmp_path, models=_fallback_models("tapra-speak-v1"), tasks=_fallback_tasks(),
                            adapters={"azure": azure_down(), "tapra": tapra}) as world:
            with pytest.raises(NoModelAvailable):
                speak(derja_tts())
            rows = world.rows()
    lines = [r.getMessage() for r in caplog.records if r.name == "modules.inference.metrics"]
    assert any("speak_cost task=voice.speak model=tapra.tts" in line and "cost_tnd=0.034" in line
               and "balance_tnd=1.966" in line for line in lines)
    assert [r.error_kind for r in rows if r.outcome == "failed"] == ["not_configured", "invalid_response"]


def test_tapra_quota_with_azure_down_is_no_model_available(tmp_path):
    tapra = FakeAdapter({"tapra-name": ["fail:quota"]})
    with speech_runtime(tmp_path, models=_fallback_models(), tasks=_fallback_tasks(),
                        adapters={"azure": azure_down(), "tapra": tapra}) as world:
        with pytest.raises(NoModelAvailable) as err:
            speak(derja_tts())
        rows = world.rows()
    assert "quota" in str(err.value)
    assert [r.error_kind for r in rows if r.outcome == "failed"] == ["not_configured", "quota"]


def test_done_when_derja_reply_spoken_by_tapra_with_azure_off(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger="modules.inference.metrics")
    audio = silent_wav()
    headers = [("X-Tapra-Cost-Tnd", "0.034"), ("X-Tapra-Balance-Tnd", "1.966")]
    guards = MemoryGuards()
    with FakeHTTPServer(Respond(200, headers, audio)) as server:
        http = GuardedHttpClient(is_local=lambda host, addresses: True)
        azure = AzureSpeechAdapter(None, http, None)  # no region, no key: Azure is off
        tapra = TapraSpeechAdapter(SecretStr(TAPRA_KEY), http, base_url=server.url)
        with speech_runtime(tmp_path, models=_fallback_models("tapra-speak-v1"), tasks=_fallback_tasks(),
                            guards=guards, adapters={"azure": azure, "tapra": tapra}):
            result = speak(derja_tts())
    assert result.audio == audio and result.mime_type == "audio/wav"
    assert (result.usage.provider, result.usage.model, result.usage.fallback_used) == ("tapra", "tapra.tts", True)
    fields = multipart_fields(server.requests[0])
    assert (fields["voice"], fields["language"], fields["model"], fields["input"]) == (
        "youssef", "aeb", "tapra-speak-v1", DERJA)
    tapra_records = [r for r in guards.records if r.model == "tapra.tts"]
    assert len(tapra_records) == 1 and tapra_records[0].provider == "tapra"
    lines = [r.getMessage() for r in caplog.records if r.name == "modules.inference.metrics"]
    assert any("speak_cost" in line and "cost_tnd=0.034" in line and "balance_tnd=1.966" in line
               for line in lines)


def test_openai_transcribe_and_speak_through_the_service_contract(tmp_path):
    """The OpenAI adapter behind the real service: guards, egress record and meter, a fake server for the wire."""
    from modules.inference.adapters.openai import OpenAIAdapter

    audio_out = silent_wav()

    def handler(request):
        if request.path == "/v1/audio/transcriptions":
            return Respond(200, [("Content-Type", "application/json")], json.dumps({"text": TRANSCRIPT}).encode())
        if request.path == "/v1/audio/speech":
            return Respond(200, [("Content-Type", "audio/wav")], audio_out)
        return Respond(404)

    models = [
        {"id": "openai.stt", "provider": "openai", "name": "stt-name", "clearance": "internal",
         "operations": ["transcribe"], "enabled": True},
        {"id": "openai.tts", "provider": "openai", "name": "tts-name", "clearance": "internal",
         "operations": ["speak"], "enabled": True},
    ]
    tasks = [
        {"task": "voice.transcribe", "operation": "transcribe", "priority": "live", "model": "openai.stt"},
        {"task": "voice.speak", "operation": "speak", "priority": "live", "model": "openai.tts"},
    ]
    guards = MemoryGuards()
    with FakeHTTPServer(handler) as server:
        http = GuardedHttpClient(is_local=lambda host, addresses: True)
        openai = OpenAIAdapter(server.url + "/v1", http, SecretStr("sk-fake-test-key-0123456789"))
        with speech_runtime(tmp_path, models=models, tasks=tasks, guards=guards,
                            adapters={"openai": openai}) as world:
            heard = transcribe(stt())
            said = speak(SpeakRequest(task="voice.speak", text=SPOKEN, language="fr-FR", voice="alloy",
                                      level="internal"))
            rows = world.rows()
    assert heard.text == TRANSCRIPT
    assert said.audio == audio_out and said.mime_type == "audio/wav"
    assert (said.usage.provider, said.usage.model, said.usage.fallback_used) == ("openai", "openai.tts", False)
    assert [r.path for r in server.requests] == ["/v1/audio/transcriptions", "/v1/audio/speech"]
    assert json.loads(server.requests[1].body)["voice"] == "alloy"
    assert server.requests[0].headers["authorization"] == "Bearer sk-fake-test-key-0123456789"
    assert {r.model for r in guards.records} == {"openai.stt", "openai.tts"}
    assert [r.outcome for r in rows] == ["ok", "ok"]
