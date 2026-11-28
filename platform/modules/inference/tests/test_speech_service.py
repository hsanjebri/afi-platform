"""The speech call path of the service (`transcribe`, `speak`) over the in-process FakeAdapter registered as the
`azure` provider. Audio bytes and texts are generated here; fake values only, no network."""
import hashlib
import hmac
import json
import logging
import time
from contextlib import contextmanager

import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference import service
from modules.inference.adapters.base import Budget
from modules.inference.adapters.fake import FakeAdapter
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

    def __init__(self, tmp_path, script, guards, cache, adapter, **settings_kw):
        path = write_registry(tmp_path, _models(), _tasks())
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False, **settings_kw))
        self.adapter = adapter or FakeAdapter(script)
        self.guards = guards
        self.sink = MemorySink()
        self.rt = build_runtime(settings, adapters={"azure": self.adapter}, guards=guards, cache=cache,
                                meter=AsyncMeter(self.sink, flush_interval_s=0.05))

    def rows(self):
        self.rt.meter.flush(2.0)
        return self.sink.rows


@contextmanager
def speech_runtime(tmp_path, *, script=None, guards=None, cache=None, adapter=None, **settings_kw):
    world = Speech(tmp_path, script, guards or MemoryGuards(), cache, adapter, **settings_kw)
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
