# Voice engine: LiveKit agent, speech-to-text and text-to-speech adapters

- **Issue:** #13 (kata `92sx`)
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/inference`, `platform/modules/voice`, `platform/app` (voice entry point), `platform/kernel/config.py` (two appended fields), `platform/pyproject.toml` (one optional extra), `.env.example`, `README.md`
- **Plan item:** D1-11 (phase 1, wave 1)
- **Base:** `origin/main` at `dff4645`
- **Branch / worktree:** `issue-13-voice-engine-livekit-speech` in `/home/godsliker/AFI-wt/issue-13-voice-engine-livekit-speech`
- **Date:** 2026-11-28
- **Pull request wording:** "Part of #13" (ruling 13-2: someone holding the keys runs one spoken sentence end to end before the issue closes)

## Context

`docs/PLAN.md:124` (D1-11) asks for a LiveKit agent in the `voice` process: transcription per language,
Azure voices, recognised text shown before processing, consent, and no audio kept. The issue's `Done when` is
"a spoken sentence is transcribed, answered and spoken back through the engine". Today the `voice` module is
a stub, and the inference contract declares `transcribe` and `speak` without building them.

The decision-maker's rulings 13-1 to 13-10 (issue comment of 28 Nov) bind this plan:

- 13-1: build on the language contract as it is on main.
- 13-2: there is no LiveKit server, speech key or microphone here. Provider shapes are stated assumptions
  marked `to_confirm`, tested with fakes.
- 13-3: speech goes through inference by task name, with the level gate on audio. Unlabelled audio is
  confidential.
- 13-4: consent is recorded first.
- 13-5: nothing is kept.
- 13-6: the transcript is published before the answer step.
- 13-7: the responder is passed through the contract, and the engine never writes a number.
- 13-8: the reply language comes from language detection, with a text fallback.
- 13-9: no audio file is committed.
- 13-10: telephony, the product voice features and word-error-rate measurement are out of scope.

The outcome is a working engine whose every guarantee is pinned by a test that runs in CI without a network.
Behind it sit a thin LiveKit adapter and a thin Azure adapter, which only a key holder can exercise live.

The repository is public: this plan describes audio and text by shape only.

## Current state

**Voice module and entry point (stubs)**

- `platform/modules/voice/contract.py:7-8`: `SCHEMA = None`, `PLANNED = ['transcribe', 'synthesize']`.
  `:11-14` `Transcript(text, language: str, duration_s)`. `:17-26` `transcribe(audio: bytes, language)` and
  `synthesize(text, language) -> bytes` delegate to the service. `:29-30` health is `stub_health`.
- `platform/modules/voice/service.py:4-13`: both functions raise `NotImplementedError`.
- `platform/modules/voice/migrations/voice_0001_schema.py:13-14`: creates the empty `voice` schema only.
- `platform/modules/voice/tests/test_contract.py`: asserts `status == "stub"`, that `planned == PLANNED`, and
  that `transcribe(b"")` raises `NotImplementedError`. All of these break once the module is built.
- `platform/app/voice.py:1-5`: docstring "Will host the telephony / WebSocket audio loop".
  - `:15-18`: the lifespan is `with connected("voice", consume=True)`.
  - `:24-26`: `GET /health` returns `voice_health()`.
  - There is no LiveKit code and no WebSocket route anywhere in the repo.
- `platform/app/tests/test_entry_points.py:7-9`: asserts voice `/health` reports `status == "stub"`.
- `platform/app/tests/test_entry_point_events.py:12,73-107`: parametrizes `[api_app, voice_app]` for bus wiring.
  The voice lifespan must keep its `connected("voice", ...)` call.
- The only importers of `modules.voice` are `app/voice.py:13` and the module's own tests. `app/api.py` reaches
  voice health through its `MODULES` list.
- `docker-compose.yml`: no voice service (postgres :19, redis :36, migrate :45, api :53, worker :66).

**Inference: the speech types exist, the engine does not**

- `platform/modules/inference/contract.py`:
  - `:13-15`: the rule is already written: "a transcription call is governed by the level its caller declares
    and the model's clearance (unlabelled audio is confidential and therefore blocked at every external
    engine)".
  - `:38`: `Operation` admits `transcribe` and `speak`. `:41`: `Provider` admits `azure`.
    `:45-46`: `LOCAL_PROVIDERS = {"ollama","fake"}` and `EXTERNAL_MAX_CLEARANCE = "internal"`.
  - `:155-164`: `TranscribeRequest(task, audio: bytes min_length 1, mime_type, language: str|None,
    level: DataLevel|None)`.
  - `:167-175`: `SpeakRequest(task, text, language: str, voice: str|None, level)`. Both use
    `data_level() -> effective_level(level)`, so `None` means confidential.
  - `:245`: `Transcription(task, text, language, usage)`. `:250`: `Speech(task, audio, mime_type, usage)`.
  - `:358` and `:370`: the sync contract functions `transcribe` and `speak`.
- `platform/modules/inference/service.py`:
  - `:59-60` and `:554-559`: `transcribe` and `speak` call `_planned(...)` and raise `NotImplementedError`.
  - `:158`: `_make_result` branches only on generate, decide and embed. Anything else falls through to
    `EmbedResult`, which is a trap for speech.
  - `:225-239`: `_outbound`. A local destination sends the original. Otherwise it runs
    `protection.prepare`, then `protection.record_send` (egress record first), then sends.
  - `:318-323`: `_gate` records a blocked meter row and re-raises `PolicyBlocked`.
  - `:326-340`: `_begin` builds `CallProtection` and runs the preflight.
  - `:357-405`: `_serve` is the shared call path (gate, protection, cache, `run_chain`, meter, result).
- `platform/modules/inference/protection.py`:
  - `:248-255`: `request_sources` reads `.texts` or `.messages`. A `TranscribeRequest` or `SpeakRequest`
    would raise `AttributeError` in `CallProtection.__init__`.
  - `:259-270`: `Built(outbound, wire, ...)`.
  - `:523-540`: `record_send` writes `EgressRecord(..., payload_digest=digest(canonical))` and is fail-closed.
- `platform/modules/guards/contract.py:182-194`: `EgressRecord.payload_digest` is a 64-hex keyed digest of a
  `str`, "never the payload".
- `platform/modules/inference/gate.py` (~:46): `gate()` is pure. It keeps candidates whose `operations`
  contain the operation, then keeps those whose effective clearance allows `request.data_level()`, and
  raises `PolicyBlocked` if none is left. Operations other than generate and stream must equal the task's
  operation, so transcribe and speak pass the gate unchanged.
- `platform/modules/inference/locality.py` (~:97): a provider that is not in `LOCAL_PROVIDERS` is capped at
  `internal`. Provider `fake` keeps its declared clearance, so a fake cannot stand in for an external
  engine. An external test must register a fake adapter under the provider key `azure`.
- `platform/modules/inference/runtime.py`:
  - `:28`: `NOT_BUILT = ["transcribe", "speak"]`, surfaced at `:188` in `describe()`.
  - `:60`: `base_urls` holds only lunaroute and ollama.
  - `:62-72`: the default adapters are lunaroute, ollama and the optional fake. A caller-supplied `adapters`
    dict replaces them wholesale, which is the test injection point.
- `platform/modules/inference/registry.py:30`: `DEFAULT_ADAPTER_PROVIDERS = {"lunaroute","ollama","fake"}`.
  An enabled model with another provider is rejected at load.
- `platform/modules/inference/registry.yaml`: four models and eight tasks, none for speech. Task names must
  match `^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,63}$`.
- `platform/modules/inference/cache.py` (~:24): `cacheable` returns False for transcribe and speak, pinned by
  `tests/test_cache.py:33-34`.
- `platform/modules/inference/meter.py:36`: `MeterRow` has no text, bytes or payload column.
- `platform/modules/inference/adapters/http_client.py`:
  - `:264`: `GuardedHttpClient` is the module's own socket, ssl and h11 client, with no logging and a
    4 MiB response cap.
  - `:280`: its only method is `post(url, headers, body: bytes, budget, *, require_local)`.
  - `:316-323`: it keeps the query string in the request target.
- `platform/modules/inference/adapters/base.py` (~:112): the `Adapter` Protocol has `chat`, `chat_stream`,
  `embed` and `close`. There is no audio call.
- `platform/modules/inference/adapters/fake.py` (~:42): `FakeAdapter(script)` has steps `ok`, `fail:<kind>`
  and `reply:<text>`. It has no transcribe or speak.
- Time bounds (`platform/kernel/config.py:98-110`, `resilience.py`): the live class allows 3 s connect,
  20 s read, 25 s per attempt, 60 s per call, and two attempts.
- Tests that break when speech is built:
  - `tests/test_registry.py:15-19`: the exact model list.
  - `tests/test_runtime.py:113-118`: `not_built == ["transcribe","speak"]` and `models == 4`.
  - `tests/test_contract.py:45`: `not_built`.
  - `tests/test_contract.py:50-52`: `test_transcribe_and_speak_are_not_built`.

**Language (the #9 code on main)**

- `platform/modules/language/contract.py:112`:
  `detect(text, *, level: DataLevel|None = None, use_model=True) -> Detection`.
  - It is sync. Deterministic code runs first, and the model is used only when confidence is low.
  - `:20`: `LanguageCode = Literal["fr","ar","en","de","tr","aeb","arq","ayl"]`. Arabizi is `aeb` with
    script `Latn`.
- `platform/modules/language/inference_port.py:5`: `level=None` counts as confidential.
  - The model step is bounded at 3 s and never raises.
  - Language tests fake inference with `monkeypatch.setattr(inference, "decide", ...)`
    (`tests/test_inference_port.py:35`).

**Settings, audit, logging, tests**

- `platform/kernel/config.py`:
  - `:69-73`: `InferenceSettings` (prefix `INFERENCE_`, with aliases for unprefixed provider variables).
  - `:155-170`: `Settings`.
  - There is no voice, LiveKit or Azure field.
- `platform/kernel/tests/test_config.py:47-52`: asserts the exact set of top-level `Settings` fields. That set
  already omits `drafts_store` and `execution_store` (`config.py:166-167`), so it is stale on this base.
  Open pull requests #114 and #115 touch this area. **This plan adds no top-level `Settings` field and does
  not edit `test_config.py`.**
- `platform/modules/audit/contract.py:58-71`:
  `AuditEvent(dedupe_key, at, actor, actor_kind, module, action, target, sources, calculation, validation,
  details)`.
  - `module` and `action` are free strings.
  - `details` rejects personal keys (name, phone, email, cin, rne, message, comment and others, `:21`).
- `platform/kernel/telemetry.py:10-17`: `get_logger(name)` returns a child of `afi`.
- `platform/kernel/health.py:9-17`: `ModuleHealth(module, status, db_schema, details)`.
- `platform/kernel/pytest_skip_gate.py`, loaded at `platform/conftest.py:15`: under
  `AFI_TESTS_FORBID_SKIPS=1`, any skip not marked `afi_data` fails the run, including `importorskip`.
- `platform/pyproject.toml`:
  - `:33`: the only extra is `dev = [pytest, httpx, import-linter]`. There is no pytest-asyncio and no
    `asyncio_mode`.
  - `:59-81`: import-linter. Modules are independent except through `modules.*.contract`.
- `platform/app/tests/test_architecture.py:1-12`: runs `lint_imports` inside pytest.
- `platform/modules/guards/tests/test_leaks.py:225-245`: the established "nothing in logs" caplog pattern, which
  raises `afi` to DEBUG and asserts a minimum record count.

**What does not exist**

- No speech registry entries, no speech adapter methods, no Azure adapter, no Azure settings, no audio egress
  record.
- No voice engine, consent concept, retention setting, voice-per-language map, audio helpers, voice
  activity detection or responder abstraction.
- No LiveKit dependency or code, no async test support, and no audio generator in tests.
- No client channel for the recognised text other than what this plan adds: LiveKit data messages.
- No shared test fake of inference that another module may import. Voice tests monkeypatch
  `modules.inference.contract` attributes, as language does.

## Approach

**Shape.** The work splits into two halves:

- **Inference half.** Speech becomes two ordinary inference tasks, `voice.transcribe` (operation
  `transcribe`) and `voice.speak` (operation `speak`), served by `_serve` like every other call. A new
  `AzureSpeechAdapter` speaks the documented Azure Speech REST shapes over the existing `GuardedHttpClient`.
- **Voice half.** The voice module becomes a **sync, transport-free engine**:
  - `open_session`, `record_consent`, `handle_utterance` and friends, all in `service.py`.
  - A **pure async room loop** (`run_room`) over a small `RoomPort` protocol.
  - A **thin LiveKit adapter** that implements `RoomPort` with the LiveKit SDK, imported lazily.
- **Entry point.** `app/voice_agent.py` starts the LiveKit agents worker. `app/voice.py` keeps serving
  health.
- **Tests.** Everything except the two SDK adapters' wire calls is tested with fakes and generated audio.

**One turn**, in `handle_utterance(session, clip)`:

1. Check consent, then the clip bounds.
2. Wrap the PCM as an in-memory WAV.
3. Call `inference.transcribe(TranscribeRequest(task, audio, "audio/wav", language=session locale,
   level=session level))`.
4. Call `language.detect(text, level=session level)`.
5. **Publish the transcript to the client.**
6. Call the responder, bounded by a timeout.
7. Pick the voice for the detected language. With no voice configured, publish the reply as text only, with
   a plain notice.
8. Otherwise call `inference.speak(...)` at the stricter of the session level and the reply's declared level.
9. Publish the reply text, then play the audio.
10. Log one line without any text.

**Rejected alternatives**, in one line each:

- **The livekit-agents STT/TTS plugins** would send audio to providers outside inference and its level gate
  (13-3). We use the agents framework only for worker dispatch, and raw rtc audio primitives behind
  `RoomPort`.
- **A WebSocket audio route on the voice FastAPI app** would need its own identity guard and a client
  protocol. LiveKit is what D1-11 names.
- **The Azure "fast transcription" multipart API with auto language identification** needs a multipart
  helper and has no benefit while `detect` decides the language anyway (13-8). We use the short-audio REST
  endpoint (60 s limit, above our 30 s utterance cap).
- **Putting the `livekit-agents` dependency in the main list** would add a heavy native package to every
  image and to CI. It goes in a `voice` optional extra, and no test imports it.

### Guarantees (each one sentence, each with the test that fails if it is broken)

**G1 Consent first.** No audio frame is buffered, segmented, transcribed or sent to inference for a session
until `record_consent` has written its audit event successfully. Frames that arrive before consent, or after
a revocation, are dropped on arrival and never reach a later clip. Without consent, `handle_utterance`
returns `consent_required` and calls nothing.

- `modules/voice/tests/test_consent.py::test_no_audio_reaches_inference_before_consent`
- `modules/voice/tests/test_consent.py::test_failed_consent_record_keeps_session_closed`
- `modules/voice/tests/test_consent.py::test_revoked_consent_stops_processing`
- `modules/voice/tests/test_room.py::test_frames_before_consent_are_dropped_not_buffered`
- `modules/voice/tests/test_room.py::test_consent_with_wrong_notice_version_is_not_recorded`

**G2 Nothing kept.** No audio and no transcript or reply text is written to a file, a database row, the cache
or a log, by voice or by the inference speech path.

- The voice session object holds no audio or text once a turn returns.
- `VOICE_KEEP_AUDIO` exists, defaults to false, and refuses to load when set to true.
- The only durable writes are the audit consent events, which hold no text, and inference's existing meter
  rows and egress records, which hold no payload and a digest respectively.

Tests:

- `modules/voice/tests/test_guarantees.py::test_turn_writes_no_file`
- `modules/voice/tests/test_guarantees.py::test_session_holds_no_audio_or_text_after_turn`
- `modules/voice/tests/test_guarantees.py::test_audit_records_hold_no_transcript`
- `modules/voice/tests/test_contract.py::test_voice_owns_no_table`
- `modules/voice/tests/test_settings.py::test_keep_audio_cannot_be_enabled`
- `modules/inference/tests/test_speech_service.py::test_speech_never_touches_cache`
- `modules/inference/tests/test_speech_service.py::test_speech_logs_and_meter_hold_no_text`

**G3 Transcript first.** The responder is called only after `Publisher.publish_transcript` has returned
without error. In the room loop, that means after the LiveKit data send has completed. If publishing fails,
the turn ends with `publish_failed` and the responder is never called.

- `modules/voice/tests/test_engine.py::test_transcript_published_before_responder_called`
- `modules/voice/tests/test_engine.py::test_publish_failure_stops_the_turn`
- `modules/voice/tests/test_room.py::test_transcript_sent_before_responder_runs`

**G4 Level gate on audio.** Every speech call carries a declared level.

- The session level comes only from server settings (`VOICE_DATA_LEVEL`, unset means confidential), never
  from client data.
- The speak level is the stricter of the session level and the responder's declared reply level. A reply
  with no declared level is confidential.
- Inference refuses audio or text above a provider's effective clearance before any byte is sent.
- Every audio send to a non-local engine writes its egress record (a digest, never the audio) first, and
  sends nothing if that write fails.

Tests:

- `modules/inference/tests/test_speech_service.py::test_unlabelled_audio_never_reaches_external_engine`
- `modules/inference/tests/test_speech_service.py::test_speech_level_boundaries` (parametrized over the four
  levels by transcribe and speak)
- `modules/inference/tests/test_speech_service.py::test_external_audio_send_writes_egress_record_first`
- `modules/inference/tests/test_speech_service.py::test_egress_record_failure_sends_no_audio`
- `modules/voice/tests/test_engine.py::test_speak_level_is_stricter_of_session_and_reply`
- `modules/voice/tests/test_room.py::test_client_data_cannot_raise_level`

**G5 Time bounds.**

- An utterance is at most `VOICE_MAX_UTTERANCE_S` (default 30 s). The segmenter cuts at exactly that length,
  and the engine refuses a longer clip before any inference call.
- Each speech call is bounded by the inference `live` policy (60 s per call, two attempts).
- The responder is abandoned after `VOICE_RESPONDER_TIMEOUT_S` (default 20 s) with outcome
  `responder_timeout`, and nothing is spoken.
- Each publish from the room loop waits at most `VOICE_PUBLISH_TIMEOUT_S` (default 5 s).

Tests:

- `modules/voice/tests/test_audio.py::test_segmenter_cuts_at_max_utterance`
- `modules/voice/tests/test_engine.py::test_too_long_clip_refused_before_inference`
- `modules/voice/tests/test_engine.py::test_responder_timeout_ends_turn`
- `modules/voice/tests/test_room.py::test_publish_timeout_counts_as_publish_failure`
- `modules/inference/tests/test_speech_service.py::test_speech_uses_live_policy_bounds`

**G6 What a log may contain.** A voice log record may contain only the opaque session id, the outcome,
the language code, durations in milliseconds, byte counts and exception class names. It never contains
transcript or reply text, audio bytes, participant identity, or the actor.

- `modules/voice/tests/test_guarantees.py::test_turn_logs_no_text_or_audio`, which asserts that at least one
  `afi.voice` record exists, so it cannot pass on an empty log.

**G7 The engine never writes a number.** The reply sent to the client and to `speak` is the responder's text
verbatim. The engine's own notices are fixed French and Arabic strings that contain no digit, Latin or
Arabic-Indic.

- `modules/voice/tests/test_engine.py::test_reply_spoken_verbatim`
- `modules/voice/tests/test_contract.py::test_notices_contain_no_digits`

**G8 Language.** The reply is spoken with the voice configured for `detect(...)`'s language. A language with
no configured voice, or no detected language, gets the reply as text with the notice `no_voice_for_language`.

- `modules/voice/tests/test_engine.py::test_reply_spoken_in_detected_language`
- `modules/voice/tests/test_engine.py::test_language_without_voice_falls_back_to_text`

## Work units

Shared rules for every unit:

- Run commands from `platform/` with the environment the dispatching session provides. Install nothing and
  start no service.
- Identifiers and code are in English. User-facing notices are in French and Arabic. No issue number goes in
  code or comments.
- Every new provider-shape assumption carries a `to_confirm` comment or YAML key.
- No test may skip, use the network, sleep for timing, or depend on wall-clock assertions tighter than 5 s.
- Async code is tested with `asyncio.run(...)` inside a sync test, because there is no pytest-asyncio.
- Voice code calls other modules only as `from modules.inference import contract as inference` and
  `from modules.language import contract as language`, and calls them as module attributes
  (`inference.transcribe(...)`), so that tests can monkeypatch them.

### U1: Inference speech adapters and Azure settings

- **Module:** `platform/modules/inference` (adapters) and `platform/kernel/config.py`.
- **Depends on:** none.
- **Files (exhaustive):**
  - `platform/modules/inference/adapters/base.py` (append only)
  - `platform/modules/inference/adapters/fake.py`
  - `platform/modules/inference/adapters/azure_speech.py` (new)
  - `platform/kernel/config.py` (append two fields inside `InferenceSettings`, nothing else)
  - `platform/modules/inference/tests/test_azure_speech.py` (new)
  - `platform/modules/inference/tests/test_fake_speech.py` (new)
  - `platform/modules/inference/tests/test_speech_settings.py` (new)
- **Change:**
  1. **`base.py`** gets four models in the style of `ChatCall`. Payload fields use `Field(repr=False)`.
     - `TranscribeCall(model_name: str, audio: bytes, mime_type: str, language: str | None, priority,
       require_local: bool)`
     - `TranscribeReply(text: str, language: str | None, audio_ms: int = 0)`
     - `SpeakCall(model_name: str, text: str, language: str, voice: str | None, priority, require_local: bool)`
     - `SpeakReply(audio: bytes, mime_type: str)`

     Add a separate `SpeechAdapter(Protocol)` with `transcribe(call: TranscribeCall, budget: Budget) ->
     TranscribeReply`, `speak(call: SpeakCall, budget: Budget) -> SpeakReply` and `close()`. Do not change the
     existing `Adapter` protocol or `openai_compat.py`.
  2. **`fake.py`**: `FakeAdapter` gains `transcribe` and `speak`, using the same script mechanism (steps keyed
     by `model_name`), and records each call in `self.calls` as today.
     - `transcribe`: `reply:<text>` returns that text. `ok` or no script returns `"fake transcript"`.
       `fail:<kind>` raises `ProviderError(kind)`.
     - `speak`: `ok`, a `reply:` step or no script returns a valid in-memory WAV, built with the stdlib
       `wave` module: 16 kHz, 16-bit, mono, 100 ms of zero samples, `mime_type="audio/wav"`. `fail:<kind>`
       raises.
     - Still no socket and no file.
  3. **`azure_speech.py`**: `AzureSpeechAdapter(region: str | None, http: GuardedHttpClient, api_key:
     SecretStr | None)` implements `SpeechAdapter`. These are documented-shape assumptions, each with a
     `to_confirm` comment.
     - **Configuration and validation.** With `region` or `api_key` missing, both methods raise
       `ProviderError("not_configured")` before any send. The region must match `^[a-z0-9]{2,32}$`, and is
       validated again here. The locale must match `^[a-z]{2,3}-[A-Z]{2}$` and the voice
       `^[a-z]{2,3}-[A-Z]{2}-[A-Za-z]+Neural$`. A transcribe call with `language=None` or a bad locale, or a
       speak call with a bad voice, raises `ProviderError("client")` without sending.
     - **transcribe.**
       - Request: `POST https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1?language={locale}&format=simple`.
       - Headers: `Ocp-Apim-Subscription-Key: <key>`, `Content-Type: audio/wav; codecs=audio/pcm; samplerate=16000`,
         `Accept: application/json`. The body is the WAV bytes.
       - Response is JSON. `RecognitionStatus == "Success"` returns `DisplayText`, and `Duration` (in 100 ns
         ticks) becomes `audio_ms`. `NoMatch`, `InitialSilenceTimeout` and `BabbleTimeout` return `text=""`.
         Anything else, or JSON that does not parse, raises `ProviderError("invalid_response")`.
     - **speak.**
       - Request: `POST https://{region}.tts.speech.microsoft.com/cognitiveservices/v1`.
       - Headers: the key, `Content-Type: application/ssml+xml`,
         `X-Microsoft-OutputFormat: riff-16khz-16bit-mono-pcm`, `User-Agent: afi-platform`.
       - Body: `<speak version='1.0' xml:lang='{locale}'><voice name='{voice}'>{escaped text}</voice></speak>`,
         with the text escaped by `xml.sax.saxutils.escape`.
       - The response must start with `b"RIFF"`, otherwise it raises `ProviderError("invalid_response")`.
         It returns `SpeakReply(audio, "audio/wav")`.
     - **HTTP status mapping.** Reuse `openai_compat.py`'s status-to-kind mapping if it is a module-level
       function. Otherwise define the same mapping locally: 401/403 `auth`, 429 `rate_limited`, 5xx `server`,
       other 4xx `client`.
     - **Hygiene.** Never log and never put payload or key in an exception. Use the `budget` and
       `require_local` arguments exactly as `openai_compat.py` does when it calls `http.post`.
  4. **`kernel/config.py`**: append inside `InferenceSettings`, after its last field, using the same
     `AliasChoices` style as the lunaroute fields:
     - `azure_speech_region: str | None = Field(None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_REGION", "AZURE_SPEECH_REGION"), pattern=r"^[a-z0-9]{2,32}$")`
     - `azure_speech_key: SecretStr | None = Field(None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_KEY", "AZURE_SPEECH_KEY"))`

     Touch no other line, and add no top-level `Settings` field.
- **Tests** (fail before, pass after). The Azure tests use a recording double of the client: a class with
  `post(url, headers, body, budget, *, require_local)` returning an object shaped like the client's
  `HttpResponse` (read `http_client.py:280-330`). No socket is opened.
  - `test_azure_speech.py`:
    - `test_transcribe_builds_documented_request`: the URL, including region and `language` query, the
      headers, and the body equal to the WAV.
    - `test_transcribe_success_returns_display_text`
    - `test_transcribe_no_match_returns_empty_text`, parametrized over the three statuses.
    - `test_transcribe_unknown_status_is_invalid_response`
    - `test_speak_escapes_text_in_ssml`: text containing `<`, `&` and a quote.
    - `test_speak_rejects_bad_voice_without_sending`
    - `test_speak_non_riff_body_is_invalid_response`
    - `test_missing_key_or_region_is_not_configured_without_sending`
    - `test_status_mapping`: 401, 403, 429, 500 and 400.
    - `test_key_never_in_exception_text`
  - `test_fake_speech.py`:
    - `test_fake_transcribe_scripted_reply`
    - `test_fake_speak_returns_valid_wav`: the stdlib `wave` module reads it back as 16 kHz mono 16-bit.
    - `test_fake_speech_failure_step`
  - `test_speech_settings.py`:
    - `test_azure_settings_default_none`
    - `test_azure_region_pattern_boundaries`: `ab` accepted, `a` rejected, 32 characters accepted, 33
      rejected, uppercase and `.` rejected.
    - `test_azure_key_is_secret`: not in `repr`.
    - `test_unprefixed_env_aliases`
- **Done when:**
  `cd platform && pytest modules/inference/tests/test_azure_speech.py modules/inference/tests/test_fake_speech.py modules/inference/tests/test_speech_settings.py modules/inference/tests/test_settings.py modules/inference/tests/test_fake_adapter.py -rs && lint-imports`
  is green.

### U2: Inference speech service, registry tasks and runtime wiring

- **Module:** `platform/modules/inference`.
- **Depends on:** U1 (call/reply models, `FakeAdapter.transcribe`/`speak`, `AzureSpeechAdapter`, settings fields).
- **Files (exhaustive):**
  - `platform/modules/inference/service.py`
  - `platform/modules/inference/protection.py`
  - `platform/modules/inference/runtime.py`
  - `platform/modules/inference/registry.py`
  - `platform/modules/inference/registry.yaml`
  - `platform/modules/inference/README.md`
  - `platform/modules/inference/tests/test_speech_service.py` (new)
  - `platform/modules/inference/tests/test_registry.py` (edit `:15-19` only)
  - `platform/modules/inference/tests/test_runtime.py` (edit `:113-118` only)
  - `platform/modules/inference/tests/test_contract.py` (edit `:45` and replace `:50-52` only)

  This unit touches more than five files because the registry counts, `NOT_BUILT` and the service are
  coupled. The edits outside `service.py` and `protection.py` are a few lines each.
- **Change:**
  1. **`registry.yaml`**: append two models and two tasks.
     - Models:
       - `{id: azure.stt, provider: azure, name: short-audio-v1, clearance: internal, operations: [transcribe], enabled: true, to_confirm: true}`
       - `{id: azure.tts, provider: azure, name: neural-tts-v1, clearance: internal, operations: [speak], enabled: true, to_confirm: true}`
     - Tasks:
       - `{task: voice.transcribe, operation: transcribe, priority: live, model: azure.stt, fallbacks: []}`
       - `{task: voice.speak, operation: speak, priority: live, model: azure.tts, fallbacks: []}`
     - There is no local speech engine, so there is no fallback. An unconfigured Azure gives
       `NoModelAvailable`, and voice falls back to text.
  2. **`registry.py`**: add `"azure"` to `DEFAULT_ADAPTER_PROVIDERS`. No other change.
  3. **`runtime.py`**:
     - When `adapters is None`, also build
       `adapters["azure"] = AzureSpeechAdapter(inf.azure_speech_region, http, inf.azure_speech_key)`.
     - Add `"azure": None` to `base_urls`, so external clearance stays capped.
     - Set `NOT_BUILT = []`.
     - In `describe()`'s configured map, add
       `"azure": bool(inf.azure_speech_region and inf.azure_speech_key)`.
  4. **`protection.py`**:
     - `request_sources` returns `()` for a request with an `audio` attribute, and `(request.text,)` for a
       request with a `text: str` attribute (`SpeakRequest`), before the existing branches.
     - Add `CallProtection.record_audio_send(entry, request, budget) -> None`. It mirrors `record_send`: it
       runs through `self._run(work, budget.deadline)` and is fail-closed.
       - The canonical string is `json.dumps({"kind": "audio", "mime_type": request.mime_type, "bytes":
         len(request.audio), "sha256": hashlib.sha256(request.audio).hexdigest()}, sort_keys=True)`.
       - It writes `EgressRecord(at=now, task, provider=entry.provider, model=entry.id, level=gate level,
         mapping_id=None, findings=[], blocked=False, replaced=0, payload_digest=self._guards.digest(canonical))`.
  5. **`service.py`**:
     - `transcribe(request)` returns `_serve(request, "transcribe")`, and `speak(request)` returns
       `_serve(request, "speak")`.
     - **In `_serve` and `_begin`, for `transcribe`:** skip `protection.preflight` (`pre = None`, chain
       unchanged). There is no text to screen: the gate is the whole policy for audio (contract `:13-15`).
       The cache stays unused because `cacheable` already returns False. Assert it rather than relying on it:
       compute `key` only when `operation not in ("transcribe", "speak")`.
     - **`_transcribe_attempt`:**
       - If `is_local_destination(rt, model)`, then `require_local = gated.require_local or
         model.provider != "fake"`.
       - Otherwise call `protection.record_audio_send(model, request, budget)` first, then
         `require_local = gated.require_local`.
       - Then call `_adapter(rt, model).transcribe(TranscribeCall.model_construct(...), budget)` and return
         `_Done({"text": reply.text, "language": reply.language}, 0, 0)`.
     - **`_speak_attempt`:** go through the existing `_outbound(...)` with a new `_speak_builder()`. The
       builder's `build(model, sources)` returns `Built(outbound=[sources[0]], wire=(sources[0],))`, so the
       text is screened, scanned and egress-recorded exactly like generate text. Then call
       `adapter.speak(SpeakCall.model_construct(text=out.outbound[0], language=request.language,
       voice=request.voice, ...))` and return `_Done({"audio": reply.audio, "mime_type": reply.mime_type}, 0, 0)`.
     - Register both attempts in `_ATTEMPTS`, and add `"speak"` to `_builder`.
     - `_make_result` gains explicit `transcribe` (returns `Transcription`) and `speak` (returns `Speech`)
       branches, and raises `ValueError` for an unknown operation instead of falling through to `EmbedResult`.
  6. **`README.md`**: replace the French "La parole n'est pas construite" sentences (`:10`, `:218`) with one
     sentence saying speech goes through `voice.transcribe` and `voice.speak` on Azure (`to_confirm`). Audio
     is governed by its declared level and is never cached.
  7. **Existing tests:**
     - `test_registry.py:15-19`: the exact model list becomes
       `["azure.stt", "azure.tts", "lunaroute.chat", "lunaroute.embed", "ollama.bge-m3", "ollama.chat"]`.
       `list_models` sorts by id (`registry.py:130-131`).
     - `test_runtime.py:113-118`: `not_built == []`, `models == 6`. Keep the rest.
       `local_destinations` stays `{"ollama": True}`, because `describe()` only iterates `("ollama",)`
       (`runtime.py:167-171`).
     - `test_contract.py:45`: `not_built == []`.
     - Replace `test_transcribe_and_speak_are_not_built` (`:50-52`) with
       `test_transcribe_and_speak_are_served`, which uses the module's `Harness` and fake.
- **Tests** in `test_speech_service.py`. Build the runtime the way `test_gate.py`'s `make_rt` and
  `test_service.py`'s `Harness` do:
  - a temporary registry from `tests/helpers.py::write_registry`;
  - a model with `provider: azure` declared inline in the test, because `fake_model` has no audio operations;
  - `build_runtime(settings, adapters={"azure": FakeAdapter(script)}, guards=MemoryGuards(), meter=memory)`,
    then `use_runtime`, then `shutdown`.

  The tests:
  - `test_unlabelled_audio_never_reaches_external_engine`: `level=None` raises `PolicyBlocked`, the fake
    `calls` is empty, and one blocked meter row is written.
  - `test_speech_level_boundaries`: parametrized over `public`, `internal`, `confidential` and `personal`,
    for both transcribe and speak. Public and internal are served. Confidential and personal raise
    `PolicyBlocked` with zero adapter calls.
  - `test_external_audio_send_writes_egress_record_first`: a guards double records the order of events
    against the adapter. The record comes before the call, and its digest is 64 hex characters that differ
    from any substring of the audio.
  - `test_egress_record_failure_sends_no_audio`: a guards double whose `record` raises. Zero adapter calls,
    and the call fails.
  - `test_speak_text_is_scanned_and_recorded`: a guards spy sees the speak text in `scan` and one egress
    record.
  - `test_speech_never_touches_cache`: a spy cache with `get` and `set` counters, at level `public`. Both
    stay at zero.
  - `test_speech_logs_and_meter_hold_no_text`: a sentinel transcript and sentinel speak text. Caplog on
    `afi` at DEBUG, with at least one `afi.inference` record, and the sentinel is absent from logs and from
    meter rows.
  - `test_transcribe_returns_transcription` and `test_speak_returns_speech`: the result types and fields.
    `usage.provider == "azure"`.
  - `test_speech_uses_live_policy_bounds`: a fake step `fail:timeout` twice. Exactly `max_attempts` attempts
    are recorded, then `NoModelAvailable`.
  - `test_unconfigured_azure_is_no_model_available`: the real `AzureSpeechAdapter(None, ...)` with a dummy
    client raises `NoModelAvailable`, and nothing is sent.
  - `test_make_result_rejects_unknown_operation`
- **Done when:** `cd platform && pytest modules/inference -rs && lint-imports` is green.

### U3: Voice foundations: audio helpers, segmenter, voice map, settings

- **Module:** `platform/modules/voice`.
- **Depends on:** none.
- **Files (exhaustive):**
  - `platform/modules/voice/audio.py` (new)
  - `platform/modules/voice/voices.py` (new)
  - `platform/modules/voice/voices.yaml` (new)
  - `platform/modules/voice/settings.py` (new)
  - `platform/modules/voice/tests/audio_gen.py` (new)
  - `platform/modules/voice/tests/test_audio.py` (new)
  - `platform/modules/voice/tests/test_voices.py` (new)
  - `platform/modules/voice/tests/test_settings.py` (new)
- **Change:**
  1. **`audio.py`** (numpy and stdlib only). PCM is always signed 16-bit little-endian mono.
     - `pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes` uses `wave` into `io.BytesIO`, never a file.
     - `wav_to_pcm(data: bytes) -> tuple[bytes, int]` validates RIFF, mono, 16-bit, and a rate in
       {8000, 16000, 24000, 48000}, and raises `ValueError` otherwise.
     - `duration_ms(pcm, sample_rate) -> int`.
     - `UtteranceSegmenter(sample_rate=16000, frame_ms=20, energy_threshold=500, min_speech_ms=300,
       end_silence_ms=700, max_utterance_ms=30000)`:
       - `push(pcm: bytes) -> list[bytes]` returns zero or more finished utterances, as PCM bytes.
       - `reset()` drops everything buffered.
       - Partial frames are carried over. Odd-length PCM raises `ValueError`.
     - Semantics:
       - A frame is voiced when its RMS is `>= energy_threshold`.
       - An utterance starts at the first voiced frame. It ends when the trailing run of unvoiced frames
         reaches `end_silence_ms` (`>=`), and it then includes that silence.
       - It is discarded when its voiced time is `< min_speech_ms`.
       - It is emitted and reset the moment its length reaches `max_utterance_ms`, so it never exceeds it.
       - Leading silence is never buffered.
  2. **`voices.yaml`**:
     - `version: 1`, `to_confirm: true`.
     - `voices:` maps a `LanguageCode` to `{locale, voice}` for `fr` (`fr-FR`, `fr-FR-DeniseNeural`),
       `ar` (`ar-SA`, `ar-SA-ZariyahNeural`), `aeb` (`ar-TN`, `ar-TN-ReemNeural`) and `en` (`en-US`,
       `en-US-JennyNeural`).
     - `de`, `tr`, `arq` and `ayl` are deliberately absent: they take the text fallback.
  3. **`voices.py`**:
     - `VoiceChoice(BaseModel, frozen)` with `locale` and `voice`, validated with the patterns from U1.
     - `load_voices(path) -> dict[LanguageCode, VoiceChoice]`. Unknown keys, an unknown language code or a
       wrong `version` raise `ValueError`. `LanguageCode` comes from `modules.language.contract`.
     - `voice_for(language: LanguageCode | None, voices) -> VoiceChoice | None`.
  4. **`settings.py`**: `VoiceSettings(BaseSettings)` with `env_prefix="VOICE_"`,
     `env_file=REPO_ROOT / ".env"` (import `REPO_ROOT` from `kernel.config`), `extra="ignore"`, and these
     fields:
     - `keep_audio: bool = False`. A validator raises `ValueError` when it is true, because keeping audio is
       not supported.
     - `data_level: DataLevel | None = None` (`kernel.data_levels`). Unset counts as confidential.
     - `recognition_locale: str = "ar-TN"`, pattern `^[a-z]{2,3}-[A-Z]{2}$`.
     - `max_utterance_s: float = 30`, with `0.5 < x <= 55`.
     - `min_speech_ms: int = 300`, `end_silence_ms: int = 700`, `energy_threshold: int = 500` (1 to 32767).
     - `responder_timeout_s: float = 20`, with `0 < x <= 120`.
     - `publish_timeout_s: float = 5`, with `0 < x <= 30`.
     - `max_reply_chars: int = 600`, with `1..4000`.
     - `stt_task: str = "voice.transcribe"`, `tts_task: str = "voice.speak"`.
     - `consent_notice_version: str = "v1"`, pattern `^[a-z0-9._-]{1,32}$`.
     - `voices_file: Path` defaults to the module's `voices.yaml`.
     - `livekit_url: str | None`, `livekit_api_key: SecretStr | None`, `livekit_api_secret: SecretStr | None`,
       each with an `AliasChoices` that also accepts the unprefixed `LIVEKIT_URL`, `LIVEKIT_API_KEY` and
       `LIVEKIT_API_SECRET`, which the LiveKit SDK itself reads. These are read only to report "configured".

     Also `get_voice_settings()`, `lru_cache`d. This class is **not** added to `kernel.config.Settings`.
  5. **`tests/audio_gen.py`** (test helper, importable as `modules.voice.tests.audio_gen`):
     - `tone(ms, freq=300, amplitude=8000, sample_rate=16000) -> bytes` and `silence(ms, sample_rate=16000)
       -> bytes`, both numpy-generated.
     - `utterance(speech_ms=600, trailing_silence_ms=800) -> bytes`.
- **Tests:**
  - `test_audio.py`:
    - `test_wav_round_trip`
    - `test_wav_to_pcm_rejects_stereo_8bit_bad_rate_and_non_riff`
    - `test_segmenter_emits_one_utterance`
    - `test_segmenter_min_speech_boundary`: exactly `min_speech_ms` is kept, 20 ms less is dropped.
    - `test_segmenter_end_silence_boundary`: `end_silence_ms - 20` does not end, exactly `end_silence_ms` ends.
    - `test_segmenter_cuts_at_max_utterance`: continuous tone gives a first clip of exactly `max_utterance_ms`.
    - `test_segmenter_ignores_leading_silence`
    - `test_segmenter_handles_partial_frames`
    - `test_reset_drops_buffer`
    - `test_no_file_opened`: monkeypatch `builtins.open` to raise.
  - `test_voices.py`:
    - `test_shipped_voices_load_and_are_to_confirm`
    - `test_unconfigured_languages_return_none`
    - `test_bad_language_key_rejected`
    - `test_bad_voice_pattern_rejected`
  - `test_settings.py`:
    - `test_keep_audio_cannot_be_enabled`: `VOICE_KEEP_AUDIO=true` raises a validation error.
    - `test_defaults`
    - `test_max_utterance_bounds`: 55 is accepted, 55.01 and 0.5 are rejected.
    - `test_data_level_unset_is_none`
    - `test_livekit_secrets_not_in_repr`
    - `test_unprefixed_livekit_aliases`
  - All settings tests use `VoiceSettings(_env_file=None)` with `monkeypatch.setenv`.
- **Done when:**
  `cd platform && pytest modules/voice/tests/test_audio.py modules/voice/tests/test_voices.py modules/voice/tests/test_settings.py -rs && lint-imports`
  is green.

### U4: Voice engine: contract, sessions, consent, one turn

- **Module:** `platform/modules/voice`.
- **Depends on:** U3 (`audio`, `voices`, `settings`). It does not depend on U2: it uses only the
  inference contract's existing `TranscribeRequest`, `SpeakRequest`, `transcribe`, `speak`, `PolicyBlocked`
  and `InferenceError`, which are monkeypatched in tests.
- **Files (exhaustive):**
  - `platform/modules/voice/contract.py` (rewrite)
  - `platform/modules/voice/service.py` (rewrite)
  - `platform/modules/voice/notices.py` (new)
  - `platform/modules/voice/tests/fakes.py` (new)
  - `platform/modules/voice/tests/test_contract.py` (rewrite)
  - `platform/modules/voice/tests/test_engine.py` (new)
  - `platform/modules/voice/tests/test_consent.py` (new)
  - `platform/modules/voice/tests/test_guarantees.py` (new)
- **Change.** The contract lists the following; all fields that hold text or audio are `Field(repr=False)`.
  - **Constants:**
    - `SCHEMA = None`. `PLANNED: list[str] = []`.
    - `FUNCTIONS`, the list of the public function names below.
  - **Models:**
    - `AudioClip(BaseModel, frozen)`: `pcm: bytes` with `min_length=2`, and
      `sample_rate: Literal[8000, 16000, 24000, 48000] = 16000`. It has a `duration_ms` property.
    - `SessionConfig(BaseModel, frozen, extra="forbid")`:
      - `session_id`, pattern `^[A-Za-z0-9_-]{8,64}$`;
      - `level: DataLevel | None = None`;
      - `recognition_locale: str`, with the locale pattern;
      - `actor: str`, an opaque id, pattern `^[A-Za-z0-9:_-]{1,80}$`;
      - `actor_kind: Literal["user", "api_client", "system"]`.
    - `Consent(BaseModel, frozen)`: `notice_version: str` and `given_at: AwareDatetime`.
    - `Transcript(BaseModel)`: `text`, `language: LanguageCode | None`,
      `script: Literal["Arab", "Latn"] | None`, `duration_ms: int`.
    - `ResponderInput(BaseModel, frozen)`: `session_id`, `text`, `language`, `script`, `level`.
    - `ResponderReply(BaseModel, frozen)`: `text: str` (length 1 to 4000) and `level: DataLevel | None = None`.
      `None` means confidential, so the reply is never spoken by an external engine.
    - `TranscriptMessage(BaseModel)`: `session_id`, `text`, `language`, `script`.
    - `ReplyMessage(BaseModel)`: `session_id`, `text`, `language`, `spoken: bool`,
      `notice: NoticeCode | None`.
    - `TurnResult(BaseModel)`: `outcome: TurnOutcome`, `language: LanguageCode | None = None`,
      `spoken: bool = False`, `timings_ms: dict[str, int] = {}`. It has no text field.
    - `RoomEvent(BaseModel, frozen)`: `kind: Literal["audio", "data", "participant_left"]`, `participant: str`,
      `pcm: bytes | None`, `sample_rate: int | None`, `topic: str | None`, `payload: bytes | None`.
  - **Literals:**
    - `TurnOutcome = Literal["consent_required", "busy", "empty_audio", "too_long", "voice_not_allowed",
      "stt_unavailable", "nothing_heard", "publish_failed", "responder_failed", "responder_timeout",
      "spoken", "text_only"]`.
    - `NoticeCode = Literal["consent_required", "too_long", "voice_not_allowed", "stt_unavailable",
      "nothing_heard", "responder_failed", "responder_timeout", "no_voice_for_language",
      "too_long_to_speak", "speech_unavailable"]`.
  - **Protocols:**
    - `Responder = Callable[[ResponderInput], ResponderReply]`.
    - `Publisher(Protocol)`: `publish_transcript(msg: TranscriptMessage) -> None`,
      `publish_reply(msg: ReplyMessage) -> None`, `play(audio: bytes, mime_type: str) -> None`. A raise
      means "not delivered".
    - `RoomPort(Protocol)`: `events() -> AsyncIterator[RoomEvent]`,
      `async send_data(topic: str, payload: bytes) -> None`, `async play(pcm: bytes, sample_rate: int) -> None`.
  - **Errors:** `VoiceError(Exception)` and `ConsentNotRecorded(VoiceError)`.
  - **Functions:**
    - `open_session(config, *, responder, publisher, settings: VoiceSettings | None = None) -> VoiceSession`.
      `VoiceSession` is an opaque handle class defined in the service and re-exported.
    - `record_consent(session, consent) -> None`
    - `revoke_consent(session) -> None`
    - `has_consent(session) -> bool`
    - `handle_utterance(session, clip) -> TurnResult`
    - `transcribe(clip, *, locale, level=None, settings=None) -> Transcript` (STT plus detect, no publish)
    - `synthesize(text, language, *, level=None, settings=None) -> bytes | None` (returns `None` when no
      voice is configured)
    - `voice_for(language) -> VoiceChoice | None` (re-exports U3's `VoiceChoice`)
    - `placeholder_responder(inp: ResponderInput) -> ResponderReply`
    - `notice_text(code: NoticeCode, language: Literal["fr", "ar"]) -> str`
    - `async run_room(room: RoomPort, *, responder: Responder | None = None, settings: VoiceSettings | None = None) -> None`,
      a lazy delegate to `modules.voice.room.run_room`, which U5 implements.
    - `async livekit_entrypoint(ctx) -> None`, a lazy delegate to
      `modules.voice.livekit_adapter.entrypoint`, which U5 implements.
    - `health() -> ModuleHealth`: `status="ok"`, `db_schema=None`, and `details` with
      `{"keep_audio": False, "voices": [configured language codes], "livekit_configured": bool,
      "speech_tasks": [stt_task, tts_task]}`.
    - Importing the contract never imports `livekit`.
- **`notices.py`**: a fixed `dict[NoticeCode, dict["fr" | "ar", str]]`. It has short, plain sentences with
  no digit, in French and in Arabic (`no_voice_for_language` in French: "Aucune voix n'est disponible pour
  cette langue ; voici la réponse écrite.").
  - `notice_language(language, locale)` returns `"ar"` for `ar`, `aeb`, `arq` and `ayl`. When the language
    is `None`, it returns `"ar"` if the locale starts with `ar-`. Otherwise it returns `"fr"`.
- **`service.py`**:
  - **`VoiceSession`** (a plain class, `__slots__`) holds only:
    - the config;
    - the consent (`Consent | None`);
    - the responder and the publisher;
    - the settings and the loaded voices;
    - a `threading.Lock` for one turn at a time.

    It never holds audio or text.
  - **`record_consent`:**
    - Reject a `notice_version` that differs from `settings.consent_notice_version` by raising
      `ConsentNotRecorded`.
    - Call `audit.record(AuditEvent(dedupe_key=f"voice.consent:{session_id}:{notice_version}",
      at=given_at, actor=config.actor, actor_kind=config.actor_kind, module="voice",
      action="voice.consent_recorded", target=f"voice_session:{session_id}",
      details={"notice_version": ..., "level": config.level or "unset"}))` through
      `modules.audit.contract`.
    - Only after it returns, set `session.consent`. Any exception becomes `ConsentNotRecorded`, and the
      session stays without consent.
  - **`revoke_consent`** clears the consent first, then records `voice.consent_revoked` best-effort. A
    failure there is logged by class name only.
  - **`handle_utterance` order** (outcomes and notices in brackets):
    1. Non-blocking acquire of the lock [`busy`, no notice].
    2. No consent: publish the `consent_required` notice and return [`consent_required`]. Inference and
       language are never called.
    3. `clip.duration_ms > max_utterance_s * 1000` [`too_long`]. `clip.duration_ms < min_speech_ms`
       [`empty_audio`, no notice]. Both are checked before any inference call.
    4. `wav = pcm_to_wav(...)`. Then call
       `inference.transcribe(inference.TranscribeRequest(task=settings.stt_task, audio=wav,
       mime_type="audio/wav", language=config.recognition_locale, level=config.level))`.
       `inference.PolicyBlocked` gives [`voice_not_allowed`]. Any other `inference.InferenceError` gives
       [`stt_unavailable`]. Drop `wav` in a `finally`.
    5. If `text.strip()` is empty: [`nothing_heard`].
    6. `det = language.detect(text, level=config.level)`.
    7. Call `publisher.publish_transcript(TranscriptMessage(...))`. Any exception gives [`publish_failed`, no
       notice], and **the responder is not called**.
    8. Call the responder in a daemon `threading.Thread`, with the result handed back through a holder and an
       `Event`, waiting `settings.responder_timeout_s`.
       - Timeout gives [`responder_timeout`]. The thread is abandoned and its late result is ignored.
       - An exception, or a value that is not a `ResponderReply`, gives [`responder_failed`].
    9. `choice = voice_for(det.language)`. If it is `None`, publish the reply as text with notice
       `no_voice_for_language` [`text_only`]. If `len(reply.text) > settings.max_reply_chars`, do the same
       with notice `too_long_to_speak` [`text_only`].
    10. `level = stricter(config.level, reply.level)`, where `None` counts as confidential, using the order
        in `kernel.data_levels`. Then call
        `inference.speak(inference.SpeakRequest(task=settings.tts_task, text=reply.text,
        language=choice.locale, voice=choice.voice, level=level))`.
        `PolicyBlocked` or `InferenceError` gives the text reply with notice `speech_unavailable`
        [`text_only`].
    11. Call `publisher.publish_reply(ReplyMessage(text=reply.text, spoken=True, notice=None))`, then
        `publisher.play(speech.audio, speech.mime_type)` [`spoken`].
    12. Release the lock. Log exactly one INFO line on `get_logger("voice")`:
        `session=%s outcome=%s language=%s audio_ms=%d stt_ms=%d responder_ms=%d tts_ms=%d`.
  - The reply text is passed to the publisher and to `speak` **verbatim**. The engine never rewrites,
    formats or translates it.
  - Every notice is delivered through `publish_reply(ReplyMessage(text=notice_text(...), spoken=False,
    notice=code))`. A publish failure while sending a notice is swallowed, logged by class name only, and
    does not change the outcome.
  - **`placeholder_responder`** returns a fixed sentence saying the answer service is not connected yet, in
    French, or in Arabic for Arabic-family languages, with `level="public"`. It is used by the room loop
    until the product agents plug in, and contains no digit.
- **`tests/fakes.py`**:
  - `RecordingPublisher`: appends `("transcript", msg)`, `("reply", msg)` and `("play", n_bytes)` to a shared
    `log` list. It can fail on demand.
  - `FixedResponder(text, level="public")`: appends `("responder", input)` to the same log.
  - `SlowResponder`: blocks on an `Event` that is never set.
  - `patch_inference(monkeypatch, transcript=..., raise_on=...)` and `patch_detect(monkeypatch, language=...)`:
    monkeypatch `modules.inference.contract.transcribe` and `speak`, and `modules.language.contract.detect`,
    with recorders.
  - `make_session(...)`: builds a session with `VoiceSettings(_env_file=None, responder_timeout_s=0.2)`.
  - The audit store is the memory one (`AUDIT_STORE=memory` in `platform/conftest.py`, reset by its autouse
    `_fresh_audit_store`). Read records back with `modules.audit.contract.list_events(module="voice")`
    (`audit/contract.py:202`). Failure tests monkeypatch `modules.audit.contract.record` to raise.
- **Tests:**
  - `test_contract.py`:
    - `test_health_reports_ok_and_no_schema`
    - `test_contract_exports_functions`
    - `test_contract_import_does_not_import_livekit`: in a fresh `sys.modules` check, `livekit` stays absent.
    - `test_voice_owns_no_table`: `SCHEMA is None`, and `migrations/` holds only `voice_0001_schema.py`.
    - `test_notices_contain_no_digits`: no `[0-9٠-٩۰-۹]` in any notice, and every code has both `fr` and `ar`.
    - `test_placeholder_responder_has_no_digit_and_is_public`
  - `test_consent.py`:
    - `test_no_audio_reaches_inference_before_consent`: zero transcribe and zero detect calls, outcome
      `consent_required`.
    - `test_consent_recorded_in_audit_without_personal_data`
    - `test_failed_consent_record_keeps_session_closed`: the audit record raises, `ConsentNotRecorded` is
      raised, and a following turn still gives `consent_required`.
    - `test_wrong_notice_version_rejected`
    - `test_revoked_consent_stops_processing`
  - `test_engine.py`:
    - `test_full_turn_transcribes_answers_and_speaks`: the order is transcript, responder, reply, play.
    - `test_transcript_published_before_responder_called`
    - `test_publish_failure_stops_the_turn`: zero responder calls.
    - `test_too_long_clip_refused_before_inference`: a boundary at exactly the max is accepted, max plus
      20 ms is refused.
    - `test_empty_audio_boundary`
    - `test_unlabelled_session_gets_voice_not_allowed`: the inference fake raises `PolicyBlocked` when
      `level` is `None`.
    - `test_stt_unavailable`
    - `test_nothing_heard`
    - `test_responder_timeout_ends_turn`: `SlowResponder`, outcome `responder_timeout`, no `speak` call.
    - `test_responder_failure`
    - `test_reply_spoken_verbatim`: a reply containing digits and punctuation reaches `speak` and
      `publish_reply` byte-identical.
    - `test_reply_spoken_in_detected_language`: `detect` gives `aeb`, so `speak` gets `ar-TN` and the
      configured voice.
    - `test_language_without_voice_falls_back_to_text`: `de`, so there is no `speak` call and the notice is
      `no_voice_for_language`.
    - `test_no_detected_language_falls_back_to_text`
    - `test_reply_length_boundary`: `max_reply_chars` is spoken, plus one gives `text_only`.
    - `test_speak_level_is_stricter_of_session_and_reply`, parametrized:
      - (`public`, `public`) gives `public`;
      - (`internal`, `public`) gives `internal`;
      - (`public`, `internal`) gives `internal`;
      - (`internal`, `None`) gives `confidential`;
      - (`None`, `public`) gives `confidential`.
    - `test_speech_failure_falls_back_to_text`
    - `test_concurrent_turn_is_busy`
  - `test_guarantees.py`:
    - `test_turn_writes_no_file`: during a full turn, `builtins.open`, `io.open`, `os.open` and
      `tempfile.mkstemp`/`NamedTemporaryFile` are monkeypatched to record calls, and the test asserts none
      was made.
    - `test_session_holds_no_audio_or_text_after_turn`: no slot of the session holds `bytes` or contains the
      sentinel text.
    - `test_turn_logs_no_text_or_audio`: caplog on `afi` at DEBUG, at least one `afi.voice` record, and the
      sentinel transcript, the sentinel reply, the actor and a `repr` of the PCM bytes are all absent from
      the log text.
    - `test_audit_records_hold_no_transcript`
- **Done when:** `cd platform && pytest modules/voice -rs && lint-imports` is green.

### U5: LiveKit room loop and thin LiveKit adapter

- **Module:** `platform/modules/voice`.
- **Depends on:** U4 (contract models, protocols and the engine functions) and U3 (segmenter, `wav_to_pcm`).
- **Files (exhaustive):**
  - `platform/modules/voice/room.py` (new)
  - `platform/modules/voice/livekit_adapter.py` (new)
  - `platform/modules/voice/tests/fake_room.py` (new)
  - `platform/modules/voice/tests/test_room.py` (new)
- **Change:**
  1. **`room.py`**: `async run_room(room, *, responder=None, settings=None)`.
     - **Data topics** (documented in the module docstring as the client protocol, `to_confirm`):
       - in: `afi.voice.consent`, payload `{"consent": true, "notice_version": "<v>"}`;
       - in: `afi.voice.revoke`, payload `{}`;
       - out: `afi.voice.transcript`, `{"type": "transcript", "text", "language", "script"}`;
       - out: `afi.voice.reply`, `{"type": "reply", "text", "language", "spoken", "notice"}`;
       - out: `afi.voice.status`, `{"type": "status", "state": "consent_recorded" | "consent_not_recorded" | "turn", "outcome"?}`.
     - **Consent and data payloads.** Payloads are parsed with strict Pydantic models (`extra="forbid"`, at
       most 1024 bytes). Anything else is ignored, logged as `ignored_data topic=<allowed topic or "other">`,
       and never echoed. Client data can never set or change the level, locale, actor or tasks.
     - **Session.** One session per room, bound to the first remote participant that sends audio or
       consent. Other participants' events are dropped. The config is built as follows:
       - `session_id=uuid4().hex`;
       - `level=settings.data_level`;
       - `recognition_locale=settings.recognition_locale`;
       - `actor="livekit:" + sha256(identity).hexdigest()[:16]`;
       - `actor_kind="user"`.

       The responder is the given one, or `placeholder_responder`.
     - **Audio.**
       - Without consent, an audio event is dropped on arrival. Only a counter is incremented, and
         nothing reaches the segmenter.
       - While a turn is running, audio is dropped (half duplex, which also avoids hearing our own reply).
       - Otherwise it goes to `UtteranceSegmenter.push`. Each finished utterance is run as
         `await asyncio.to_thread(handle_utterance, session, AudioClip(...))`.
       - Revocation calls `revoke_consent` and `segmenter.reset()`.
       - `participant_left` for the bound participant ends the loop and drops everything.
     - **`RoomPublisher(Publisher)`** bridges the sync engine thread to the loop.
       - Each method is `asyncio.run_coroutine_threadsafe(room.send_data(topic, json_bytes), loop)
         .result(timeout=settings.publish_timeout_s)`. A timeout or error raises, so the engine sees
         "not delivered".
       - `play(audio, mime_type)` converts with `wav_to_pcm` and awaits `room.play(pcm, rate)` the same way.
       - `record_consent` also runs via `asyncio.to_thread`.
  2. **`livekit_adapter.py`**: lazy imports only, inside functions, of `livekit.rtc` and `livekit.agents`.
     These are documented-shape assumptions, `to_confirm`, and untested in CI.
     - `LiveKitRoom(RoomPort)` wraps an `rtc.Room`:
       - On `track_subscribed` with an audio track, it reads
         `rtc.AudioStream(track, sample_rate=16000, num_channels=1)` and turns each frame into a
         `RoomEvent(kind="audio", pcm=bytes(frame.data), sample_rate=16000)` on an `asyncio.Queue`.
       - `data_received` becomes a data event (packet topic, data, participant identity), and
         `participant_disconnected` becomes `participant_left`.
       - `send_data` is `await room.local_participant.publish_data(payload, reliable=True, topic=topic)`.
       - `play` lazily creates and publishes an `rtc.AudioSource(16000, 1)` track, then captures 20 ms
         `rtc.AudioFrame`s.
     - `async entrypoint(ctx)` is
       `await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)` followed by
       `await run_room(LiveKitRoom(ctx.room))`.
     - A missing SDK raises `VoiceError("livekit-agents is not installed: pip install -e '.[voice]'")`.
  3. **`tests/fake_room.py`**: `FakeRoom(RoomPort)` takes a scripted list of events, possibly with `await`
     points via an `asyncio.Event` hook. It records `send_data` and `play` calls, with timestamps from a
     counter rather than a clock, and can be told to make `send_data` fail or hang.
- **Tests** (`test_room.py`, each driven by `asyncio.run`; inference and detect are monkeypatched with
  `tests/fakes.py` from U4):
  - `test_frames_before_consent_are_dropped_not_buffered`: the transcribed WAV's PCM length equals only the
    post-consent utterance.
  - `test_consent_with_wrong_notice_version_is_not_recorded`
  - `test_malformed_or_oversized_consent_ignored`
  - `test_transcript_sent_before_responder_runs`: the order in the room's record shows the `transcript`
    data send completed before the responder entry.
  - `test_publish_timeout_counts_as_publish_failure`: `send_data` hangs and `publish_timeout_s=0.2`, so the
    outcome is `publish_failed` and the responder is not called.
  - `test_client_data_cannot_raise_level`: a data message with a `level` key is ignored, and `transcribe`
    receives `level=None` when `VOICE_DATA_LEVEL` is unset.
  - `test_audio_during_turn_dropped`
  - `test_second_participant_ignored`
  - `test_participant_left_ends_loop`
  - `test_revoke_resets_segmenter`
  - `test_reply_audio_played_through_room`
  - `test_livekit_adapter_import_without_sdk`: importing `modules.voice.livekit_adapter` succeeds with
    `sys.modules["livekit"] = None`, and calling `entrypoint` raises `VoiceError`.
- **Done when:** `cd platform && pytest modules/voice -rs && lint-imports` is green.

### U6: Voice entry point, agent command, optional dependency, end-to-end test

- **Module:** `platform/app` plus shared files.
- **Depends on:** U2 (real inference speech path) and U4 (voice contract). `app/voice_agent.py` refers to
  `livekit_entrypoint` lazily, so U5 is not imported by these tests.
- **Files (exhaustive):**
  - `platform/app/voice.py`
  - `platform/app/voice_agent.py` (new)
  - `platform/app/tests/test_entry_points.py` (edit `:7-9` only)
  - `platform/app/tests/test_voice_end_to_end.py` (new)
  - `platform/app/tests/test_voice_agent.py` (new)
  - `platform/pyproject.toml` (one appended line under `[project.optional-dependencies]`)
  - `.env.example` (append one block at the end)
  - `README.md` (the voice lines at `:80` and `:239` only)
- **Change:**
  1. **`app/voice.py`**: update the docstring. The process serves health. The LiveKit agent runs with
     `python -m app.voice_agent start`, and no audio is kept. Keep the lifespan's `connected("voice",
     consume=True)` unchanged, and keep `/health`, which now reports the voice module's real health.
  2. **`app/voice_agent.py`**: `main()` lazily imports `from livekit.agents import WorkerOptions, cli`. On
     `ImportError` it prints a clear one-line message to stderr, naming the `voice` extra, and exits with
     status 2. Otherwise it runs `cli.run_app(WorkerOptions(entrypoint_fnc=voice.livekit_entrypoint))`,
     with `voice` being `modules.voice.contract`. It also has an `if __name__ == "__main__": main()` guard.
     The worker's CLI subcommand `start` and its use of the `LIVEKIT_*` variables are `to_confirm`.
  3. **`pyproject.toml`**: add `voice = ["livekit-agents>=1.0,<2"]` under the optional dependencies, next to
     `dev` (`to_confirm` on the version). It goes in no other list. CI installs `.[dev]` only, and no test
     imports it.
  4. **`.env.example`**: append a commented French block with no values:
     `# Voix (LiveKit + Azure Speech, à confirmer)`, `LIVEKIT_URL=`, `LIVEKIT_API_KEY=`,
     `LIVEKIT_API_SECRET=`, `AZURE_SPEECH_REGION=`, `AZURE_SPEECH_KEY=`, and `VOICE_DATA_LEVEL=` with a
     comment saying that unset counts as confidential and the voice is then refused.
  5. **`README.md`**: change the voice line at `:80` from "Voix (ébauche)" to a short French description.
     The command stays. Add the agent command and the `.[voice]` extra, and say that live speech is to be
     confirmed with keys. At `:239`, remove `voice` and `inference` from the stub row: inference's speech
     is built by U2, and this README edit is owned here so that only one unit edits `README.md`.
  6. **`test_entry_points.py:7-9`**: assert `body["module"] == "voice"` and `body["status"] == "ok"`.
- **Tests:**
  - `test_voice_end_to_end.py` covers the issue's `Done when`, in process, with fakes.
    - Setup:
      - Build a real inference runtime from a temporary registry with `voice.transcribe` and `voice.speak`
        on `provider: azure` models. Use `build_runtime(settings, adapters={"azure": FakeAdapter(script)},
        guards=MemoryGuards(), meter=...)` from `modules.inference.runtime`, the adapters and
        `modules.inference.tests.guards_double`, then `use_runtime`. The app may import module internals
        and tests; modules may not.
      - Open a real voice session with `level="internal"` and a `FixedResponder(level="public")`. The
        utterance is generated by `modules.voice.tests.audio_gen.utterance()`.
      - The registry has no `language.detect` task, so detection runs on code only.
    - `test_spoken_sentence_is_transcribed_answered_and_spoken_back`: outcome `spoken`. The publisher log
      order is transcript, responder, reply, play. The played bytes are a RIFF WAV. The fake adapter calls
      are exactly one transcribe and one speak. The guards double holds two egress records, digests only.
    - `test_unlabelled_session_reaches_no_engine`: session `level=None`, so the outcome is
      `voice_not_allowed` and the fake adapter has zero calls.
  - `test_voice_agent.py`:
    - `test_agent_main_without_sdk_exits_with_message`: `monkeypatch.setitem(sys.modules,
      "livekit", None)` and `"livekit.agents"`. Expect `SystemExit` code 2, with the message naming
      `.[voice]`.
    - `test_importing_agent_module_does_not_import_livekit`
- **Done when:**
  `cd platform && pytest app/tests/test_entry_points.py app/tests/test_voice_end_to_end.py app/tests/test_voice_agent.py app/tests/test_entry_point_events.py app/tests/test_architecture.py app/tests/test_api.py -rs && lint-imports`
  is green, then the full gate `cd platform && AFI_TESTS_FORBID_SKIPS=1 pytest -rs` passes. The only
  allowed failures are pre-existing ones that are unrelated to this plan and already failing on
  `origin/main`, such as `kernel/tests/test_config.py::test_shared_settings_have_no_product_prefix`;
  report any such failure by name.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U3 | No dependency. U1 owns inference adapters, the U1 tests and `kernel/config.py`. U3 owns new voice files only. No shared file. |
| 2 | U2, U4 | U2 needs U1 and owns inference service, protection, runtime, registry, README and three existing inference tests. U4 needs U3 and owns the voice contract, service, notices and voice tests. No shared file. |
| 3 | U5, U6 | U5 needs U4 and owns `room.py`, `livekit_adapter.py` and two new tests. U6 needs U2 and U4 and owns app files, `pyproject.toml`, `.env.example` and `README.md`. No shared file. |

Shared files, each edited in exactly one unit:

- `platform/kernel/config.py` in U1;
- `platform/pyproject.toml`, `.env.example` and `README.md` in U6;
- `platform/modules/inference/tests/test_registry.py`, `test_runtime.py` and `test_contract.py` (the tests
  that count the registry) in U2.

`kernel/tests/test_config.py`, `docker-compose.yml` and anything Dalila-related (#25) are touched by no unit.

## Test strategy

- **Three points of truth.**
  - This plan states G1 to G8 as rules.
  - Each rule has a named test that drives the public function (voice contract, inference contract, room
    loop) and observes the effect at a boundary the code cannot fake for itself: a fake adapter's `calls`,
    a guards double's records, a publisher's ordered log, caplog, monkeypatched `open`.
  - The code is written to the contract signatures above.

  The tests assert behaviour, not structure: for example "zero adapter calls", not "the gate function was
  called".
- **Boundaries covered:**
  - utterance max (equal accepted, plus 20 ms refused);
  - minimum speech;
  - end-of-silence;
  - reply length;
  - the four data levels by both operations;
  - the stricter-level table;
  - the Azure region pattern lengths;
  - the `max_utterance_s` settings bounds.
- **Without network or SDK.** Azure is exercised through a recording client double, and LiveKit through
  `FakeRoom`. Audio is generated with numpy (`tests/audio_gen.py`), and no audio file is committed. No test
  imports `livekit`, so the skip gate is never triggered.
- **Flaky area (#111).** No test here uses the language subprocess wiring or processor-time bounds.
  - The voice end-to-end test calls `language.detect` in process, against a registry without a language
    task.
  - Timeouts are tested with `Event`s that are never set and short configured timeouts (0.2 s), asserting
    the outcome, not elapsed time.
- **Commands.** Each unit's `Done when` is listed above. The final gate is
  `cd platform && lint-imports && AFI_TESTS_FORBID_SKIPS=1 pytest -rs`. No test needs AFI's data files.
- **Untested in CI, stated plainly:**
  - **LiveKit SDK calls.** `livekit_adapter.py`'s `LiveKitRoom` and `entrypoint`: `AudioStream`,
    `publish_data`, `AudioSource`, `capture_frame`, `ctx.connect`.
  - **Agent worker.** The agents worker CLI in `app/voice_agent.py`.
  - **Azure endpoints.** The real Azure endpoints and the voice names.
  - **Speech quality.** Derja recognition quality with the `ar-TN` locale.
  - **Rendering on the client.** Whether a client actually renders the transcript before the answer: the
    guarantee holds up to a successful LiveKit send.

  Ruling 13-2 covers all of these with one manual spoken sentence by a key holder (see Verification).

## Edge cases

- Consent arrives mid-utterance: frames before the consent are dropped, and the segmenter starts empty.
- Consent is revoked during a turn: the running turn completes, because its audio was consented when it was
  captured, and the next frames are dropped.
- Silence only, or a tone shorter than `min_speech_ms`: no utterance is produced.
- A clip exactly at `max_utterance_s` is accepted. One frame more is cut by the segmenter, or refused by the
  engine when the clip comes straight from the contract.
- Azure returns `NoMatch`: the empty transcript gives `nothing_heard`.
- The transcript is in Latin script (Arabizi): `detect` gives `aeb` with `Latn`, and the voice is chosen by
  language, so `ar-TN`.
- `detect` returns `language=None` (digits or symbols only): text fallback.
- A reply in a language with no voice (`de`, `tr`, `arq`, `ayl`): text fallback with a plain notice.
- A reply over 600 characters: text only, so the TTS response stays well below the client's 4 MiB cap
  (16 kHz 16-bit PCM is about 32 KB/s).
- The guards scan redacts personal data from speak text: the spoken audio may differ from the shown text
  where personal data was replaced. That is the intended protection.
- Azure is not configured: `NoModelAvailable`, so `stt_unavailable` or a text reply, and health shows
  `azure: false`.
- The responder raises or hangs, or two utterances overlap (`busy`).
- `VOICE_KEEP_AUDIO=true`: the voice process refuses to load its settings.

## Project rules

- **Numbers from code.** The engine computes no figure and never edits the reply. Notices contain no digit.
  Deadlines and penalties stay with the responders that later plug in (G7).
- **Humans decide.** The engine prepares and speaks a reply. It awards, approves, signs, notifies and pays
  nothing, and it records only consent, the user's own act. Nothing is sent outside the LiveKit room.
- **Data protection.**
  - Every speech call goes through `inference` by task name (`voice.transcribe`, `voice.speak`).
  - Audio and reply text carry declared levels, with unset meaning confidential, so the external Azure
    engine (capped at `internal`) refuses them (G4).
  - Speak text goes through the guards screening, scan and egress record like any outbound text.
  - Audio gets a digest-only egress record.
  - The audit consent event holds no personal data: a pseudonymous actor, a notice version, a level.
- **Documents are data.** Client data messages are parsed strictly and never change configuration.
  Transcripts are user input to the responder.
- **Citations.** Not touched: the engine gives no legal answer of its own.
- **Languages.** Code is in English. Notices are in French and Arabic. RTL rendering is the client's
  concern, and no screen is changed here.
- **No API key in the repo.** Azure and LiveKit secrets are read from the environment only, and
  `.env.example` lists empty names.
- **Module boundaries.** Voice imports only `modules.inference.contract`, `modules.language.contract`,
  `modules.audit.contract` and kernel. Inference imports nothing new across modules. `lint-imports` runs in
  every unit's gate.

## Interaction surface

- **Inference contract consumers of `transcribe`/`speak`:** none outside inference's own tests (scout and
  explorer grep). `health().details["not_built"]` is read only by `tests/test_runtime.py:113` and
  `tests/test_contract.py:45`, both updated in U2. The new registry entries change `describe()["models"]`,
  read by `tests/test_runtime.py:117`, which U2 updates.
  `modules/language/tests/test_registry_tasks.py` uses subset checks only, so it is unaffected.
- **Voice contract consumers:** `app/voice.py:13` (health) and `app/api.py`'s `MODULES` health route. The
  status changes from `stub` to `ok`, which `app/tests/test_api.py:21` allows. `app/tests/test_access.py:169`
  lists voice in `_HEALTH`, and its route matrix is unchanged because no API route is added.
- **Events and jobs:** the voice lifespan keeps `connected("voice", consume=True)`
  (`app/tests/test_entry_point_events.py:73-107` still applies). The engine publishes no bus event and adds
  no Celery job.
- **Schema:** no table and no migration. `voice_0001` is unchanged, and `test_voice_owns_no_table` pins this.
- **Settings:** two fields appended in `InferenceSettings`, plus a separate `VoiceSettings` in the voice
  module. There is no top-level `Settings` field, so `kernel/tests/test_config.py` and the areas of open
  pull requests #114 and #115 are untouched.
- **Evaluation:** `app/evaluation/*` handles `speech_transcription` items with its own adapters, and calls
  neither the voice nor inference speech. It is unchanged.
- **Roles:** room access is governed by LiveKit tokens, whose issuance is out of scope. There is no new API
  route, so no `enforce_access` entry is needed.
- **Screens:** none. The data topics in `room.py`'s docstring are the client protocol for a later voice
  screen.
- **Parallel work (#25):** no shared file beyond the append-only edits listed. `docker-compose.yml` is
  untouched.

## Risks and open questions

- **BLOCKING:** none. Rulings 13-1 to 13-10 settle scope, blockers, gating, retention, ordering, responder
  and language.
- **Open blocker issues:**
  - #9 is still open, with its code on main (PR #108). This plan assumes `detect(text, *, level,
    use_model) -> Detection` with `language`, `script` and `LanguageCode` as at
    `modules/language/contract.py:20,112`.
  - #12, the agent skeleton, is open. This plan assumes nothing from it beyond the `Responder` callable
    defined here.
- **Non-blocking, with the assumption taken:**
  - **Room dispatch and client tokens.** The livekit-agents worker gets one job per room. Issuing room
    tokens to clients, and a client screen, are not built here: follow-up issue "Voice: room token issuance
    and client screen".
  - **Transport for confidential audio.** Audio travels through the LiveKit server, which is transport and
    not a model. A self-hosted LiveKit is assumed for anything above `public`. To confirm with the
    decision-maker before Rassed staff use voice.
  - **Azure voice names and derja quality** (`ar-TN-ReemNeural`, `ar-SA-ZariyahNeural` and the others) are
    `to_confirm`, measured later by ops word-error-rate work (13-10).
  - **Metering.** Speech meter rows carry zero tokens and zero cost, because `CallUsage` has no
    audio-seconds field. Follow-up: "Inference: meter speech by audio seconds and characters".
  - **Packaging.** There is no Compose voice service and no voice image extra install. Follow-up: "Voice:
    Compose service and image with the voice extra" (PLAN S1-12).
  - **Responder level.** `placeholder_responder` declares `public`. Product responders must declare their
    reply level, and an undeclared level means the reply is shown but never spoken by Azure.
- **Pre-existing failure.** `kernel/tests/test_config.py:49-52` omits `drafts_store`/`execution_store` and is
  likely already failing on main. Not fixed here, to stay clear of pull requests #114 and #115.

## Verification

1. **Gates**, from `platform/`: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
2. **In-process user path:** `pytest app/tests/test_voice_end_to_end.py -rs` proves "transcribed, answered
   and spoken back through the engine", with fakes.
3. **Live check by a key holder**, required by 13-2 before the issue closes:
   1. `pip install -e ".[voice]"`.
   2. Set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `AZURE_SPEECH_REGION`, `AZURE_SPEECH_KEY`
      and `VOICE_DATA_LEVEL=public` in `.env`.
   3. Run `python -m app.voice_agent start` from `platform/`.
   4. Join a room with the LiveKit sandbox client. Send `{"consent": true, "notice_version": "v1"}` on
      `afi.voice.consent`, and say one sentence in derja or French.
   5. Expect, in this order: a `afi.voice.transcript` data message, an `afi.voice.reply` message, and the
      placeholder sentence spoken back.
   6. Confirm that no file appeared, that the logs show only the one-line turn summary, and that every
      `to_confirm` shape behaved as stated, or note the difference on the issue.
4. **Regression signals after merge:**
   - voice `/health` not `ok`;
   - `inference.health().details["not_built"]` non-empty;
   - any log line under `afi.voice` with free text;
   - the end-to-end test calling the fake adapter while the session level is unset.

## Out of scope

- Telephony, the hands-free and briefing features, and the DG voice mode (R2-09) (13-10).
- Word-error-rate measurement and the provider benchmark (ops, 13-10).
- Turning on audio retention: the setting exists and refuses true (13-5).
- Token issuance, a client voice screen, a Compose voice service and LiveKit server hosting (follow-ups
  above).
- Cohere or local speech engines, and speech metering by duration.
- Product responders (#30, #61, #88, #91) and the agent skeleton (#12).

## Design review

To be filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).
