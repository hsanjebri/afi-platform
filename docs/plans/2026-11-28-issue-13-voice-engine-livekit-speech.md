# Voice engine: LiveKit agent, speech-to-text and text-to-speech adapters

- **Issue:** #13 (kata `92sx`)
- **Status:** Draft, revised after audit round 1
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/inference`, `platform/modules/voice`, `platform/app` (voice entry
  point), `platform/kernel/config.py` (two appended fields plus one validator field list), `platform/pyproject.toml`
  (one optional extra), `.env.example`, `README.md`
- **Plan item:** D1-11 (phase 1, wave 1)
- **Base:** `origin/main` at `dff4645`
- **Branch / worktree:** `issue-13-voice-engine-livekit-speech` in
  `/home/godsliker/AFI-wt/issue-13-voice-engine-livekit-speech`
- **Date:** 2026-11-28
- **Pull request wording:** "Part of #13" (ruling 13-2: someone holding the keys runs one spoken sentence end
  to end before the issue closes)

## Context

`docs/PLAN.md:124` (D1-11) asks for a LiveKit agent in the `voice` process: transcription per language, Azure
voices, recognised text shown before processing, consent, and no audio kept. The issue's `Done when` is "a
spoken sentence is transcribed, answered and spoken back through the engine". Today the `voice` module is a
stub, and the inference contract declares `transcribe` and `speak` without building them.

These rulings by the decision-maker bind the plan:

- **Scope rulings 13-1 to 13-10** (issue comment of 28 Nov):
  - 13-1: build on the language contract as it is on main.
  - 13-2: no live services here. Provider shapes are `to_confirm` assumptions, tested with fakes.
  - 13-3: speech goes through inference by task name, with the level gate on audio, and unlabelled audio is
    confidential.
  - 13-4: consent first.
  - 13-5: nothing kept.
  - 13-6: transcript before the answer step.
  - 13-7: an outside responder, and the engine never writes a number.
  - 13-8: the reply language comes from detection, with a text fallback.
  - 13-9: no audio file committed.
  - 13-10: telephony, product voice features and word-error-rate measurement are out of scope.
- **Audit rulings A1 to A9** (after audit round 1, recorded in the Design review):
  - A1: frames are judged synchronously on arrival.
  - A2: every grant and revocation is its own audit entry.
  - A3: a timed-out send is cancelled and confirmed before the next turn.
  - A4: transcription has its own builder branch.
  - A5: blank settings mean "not set".
  - A6: U2 owns every inference assertion it breaks.
  - A7: worker credentials are passed explicitly from settings.
  - A8: unit gates run only the unit's own tests.
  - A9: unit sizes.

The outcome is an engine whose every guarantee is pinned by a test that runs in CI without a network. Behind
it sit a thin LiveKit adapter and a thin Azure adapter, which only a key holder can exercise live.

The repository is public: this plan describes audio and text by shape only.

## Current state

**Voice module and entry point (stubs)**

- `platform/modules/voice/contract.py`:
  - `:7-8`: `SCHEMA = None`, `PLANNED = ['transcribe', 'synthesize']`.
  - `:11-14`: `Transcript(text, language: str, duration_s)`.
  - `:17-26`: `transcribe(audio, language)` and `synthesize(text, language) -> bytes` delegate to the service.
  - `:29-30`: health is `stub_health`.
- `platform/modules/voice/service.py:4-13`: both functions raise `NotImplementedError`.
- `platform/modules/voice/migrations/voice_0001_schema.py:13-14`: creates the empty `voice` schema only.
- `platform/modules/voice/tests/test_contract.py`: asserts `status == "stub"`, `planned == PLANNED`, and that
  `transcribe(b"")` raises.
- `platform/app/voice.py`:
  - `:1-5`: docstring "Will host the telephony / WebSocket audio loop".
  - `:15-18`: lifespan `with connected("voice", consume=True)`.
  - `:24-26`: `GET /health`.
  - There is no LiveKit code and no WebSocket route anywhere.
- `platform/app/tests/test_entry_points.py:7-9`: asserts voice `/health` reports `status == "stub"`.
- `platform/app/tests/test_entry_point_events.py:12,73-107`: parametrizes `[api_app, voice_app]`. The voice
  lifespan must keep `connected("voice", ...)`.
- The only importers of `modules.voice` are `app/voice.py:13`, its own tests, and the `MODULES` health route in
  `app/api.py`.
- `docker-compose.yml`: no voice service.

**Inference: speech types exist, the engine does not**

- `platform/modules/inference/contract.py`:
  - `:13-15`: "a transcription call is governed by the level its caller declares and the model's clearance
    (unlabelled audio is confidential and therefore blocked at every external engine)".
  - `:38`: `Operation` admits `transcribe` and `speak`.
  - `:41`: `Provider` admits `azure`.
  - `:45-46`: `LOCAL_PROVIDERS = {"ollama","fake"}`, `EXTERNAL_MAX_CLEARANCE = "internal"`.
  - `:155-164`: `TranscribeRequest(task, audio: bytes min_length 1, mime_type, language: str|None, level)`.
  - `:167-175`: `SpeakRequest(task, text, language: str, voice: str|None, level)`. `data_level()` maps `None`
    to confidential.
  - `:245`: `Transcription(task, text, language, usage)`.
  - `:250`: `Speech(task, audio, mime_type, usage)`.
  - `:358` and `:370`: sync `transcribe` and `speak`.
- `platform/modules/inference/service.py`:
  - `:59-60`, `:554-559`: `transcribe` and `speak` raise `NotImplementedError` via `_planned`.
  - `:158`: `_make_result` handles generate, decide and embed. Anything else falls through to `EmbedResult`.
  - `:225-239`: `_outbound`. A local destination sends the original. Otherwise it runs `prepare`, then
    `record_send` (egress record first), then sends.
  - `:311-312`: `_builder` returns the embed builder for `embed` and **the chat builder for everything else**.
    The chat builder reads `request.messages`.
  - `:326-333`: `_begin` builds `CallProtection` and **always calls `_builder(request, operation)`**, then the
    preflight. A `TranscribeRequest` therefore raises `AttributeError` here (confirmed by both reviewers'
    probes).
  - `:357-405`: `_serve`.
- `platform/modules/inference/protection.py`:
  - `:248-255`: `request_sources` reads `.texts` or `.messages`, so it raises for speech requests.
  - `:259-270`: `Built(outbound, wire, ...)`.
  - `:523-540`: `record_send` writes `EgressRecord(..., payload_digest=digest(canonical))`, fail-closed.
- `platform/modules/guards/contract.py:182-194`: `EgressRecord.payload_digest` is a 64-hex keyed digest of a
  `str`.
- `gate.py` (~:46) is pure. It drops candidates whose effective clearance is below `request.data_level()` and
  raises `PolicyBlocked` when none is left. Transcribe and speak pass the gate's operation check.
- `locality.py` (~:97): a non-local provider is capped at `internal`. `fake` keeps its declared clearance, so
  an external-engine test registers a fake adapter under the key `azure`.
- `platform/modules/inference/runtime.py`:
  - `:28`: `NOT_BUILT = ["transcribe", "speak"]` (surfaced at `:188`).
  - `:60`: `base_urls` holds lunaroute and ollama.
  - `:62-72`: default adapters. A caller-supplied `adapters` dict replaces them wholesale.
  - `:164-175`: `describe()`. `local_destinations` iterates only `("ollama",)`, and `providers_configured`
    lists lunaroute, ollama and fake.
- `platform/modules/inference/registry.py`:
  - `:30`: `DEFAULT_ADAPTER_PROVIDERS = {"lunaroute","ollama","fake"}`.
  - `:130-131`: `list_models` sorts by id.
- `platform/modules/inference/registry.yaml`: four models and eight tasks, none for speech.
- `cache.py` (~:24): `cacheable` is False for transcribe and speak (`tests/test_cache.py:33-34`).
- `meter.py:36`: `MeterRow` has no text or payload column.
- `platform/modules/inference/adapters/http_client.py`:
  - `:264`: `GuardedHttpClient` (own socket, ssl and h11, no logging, 4 MiB response cap).
  - `:280`: `post(url, headers, body: bytes, budget, *, require_local)`.
  - `:316-323`: keeps the query string.
- `adapters/base.py` (~:112): `Adapter` has chat, chat_stream, embed and close.
- `adapters/fake.py` (~:42): `FakeAdapter(script)` with steps `ok`, `fail:<kind>`, `reply:<text>`. It has no
  speech methods.
- Settings:
  - `platform/kernel/config.py:65-66`: `_blank_as_none`.
  - `:112-115`: `InferenceSettings._empty_as_none` normalises blanks for `registry_file`, `lunaroute_base_url`,
    `lunaroute_api_key` and `ollama_base_url` only.
  - `:98-110`: the live class is 3 s connect, 20 s read, 25 s per attempt, 60 s per call, and two attempts.
- **Existing inference assertions the speech change breaks** (re-derived from the code by grepping the
  inference, language, guards and app tests for adapters, `providers_configured`, models, `not_built`,
  `request_sources`, `_builder`, `_make_result`, transcribe and speak):
  - `tests/test_runtime.py:54`: `set(plain.adapters) == {"lunaroute", "ollama"}`.
  - `tests/test_runtime.py:58`: `providers_configured == {"lunaroute": False, "ollama": False, "fake": False}`.
  - `tests/test_runtime.py:113`: `not_built == ["transcribe","speak"]`.
  - `tests/test_runtime.py:115`: `models == 4`.
  - `tests/test_registry.py:16`: the exact model list.
  - `tests/test_contract.py:45`: `not_built`.
  - `tests/test_contract.py:50-52`: `test_transcribe_and_speak_are_not_built`.
- **Checked and not broken:**
  - `tests/test_protection.py:227-230`: `request_sources` cases for decide, generate and embed. New branches
    must keep them.
  - `tests/test_guards_wiring.py:977-992`: wraps `service._builder(request, operation)`. Keep that signature.
  - `tests/test_service.py:458`: Harness `list_models`.
  - `tests/test_registry.py:80-86`: the no-adapter test uses ollama.
  - `tests/test_cache.py:33-34`.
  - `modules/language/tests/test_registry_tasks.py`: subset checks.
- `tests/test_service.py:66-80`: `Harness.build()` always writes `_tasks()`, a hard-coded non-speech list, with
  no task override. Speech tests must not use it.

**Language (the #9 code on main)**

- `platform/modules/language/contract.py:112`: sync `detect(text, *, level=None, use_model=True) -> Detection`.
  `:20`: `LanguageCode = Literal["fr","ar","en","de","tr","aeb","arq","ayl"]`. Arabizi is `aeb` with script
  `Latn`.
- `platform/modules/language/inference_port.py:5`: `level=None` counts as confidential. The model step is
  bounded and never raises.

**Audit, logging, tests**

- `platform/modules/audit/contract.py`:
  - `:58-71`: `AuditEvent(dedupe_key, at, actor, actor_kind, module, action, target, sources, calculation,
    validation, details)`. `details` rejects personal keys (`:21`).
  - `:190`: `record(event) -> AuditEvent`.
  - `:202`: `list_events(target=None, *, module=None, limit=100)`, most recent first.
- `platform/modules/audit/adapters/memory.py:24-31`: on a repeated `dedupe_key`, `append` **returns the
  existing entry without appending**. That is why a reused consent key silently loses a renewed grant.
- `platform/kernel/telemetry.py:10-17`: `get_logger(name)` returns a child of `afi`.
- `platform/kernel/health.py:9-17`: `ModuleHealth`.
- `platform/kernel/pytest_skip_gate.py` (loaded at `platform/conftest.py:15`): with
  `AFI_TESTS_FORBID_SKIPS=1`, any skip not marked `afi_data` fails the run.
- `platform/pyproject.toml`:
  - `:14`: `pydantic-settings>=2.3`.
  - `:32-33`: the only extra is `dev`.
  - There is no pytest-asyncio.
  - `:59-81`: import-linter. Modules talk to each other only through `contract`.
- `platform/kernel/tests/test_config.py:47-52`: an exact top-level field set that already omits `drafts_store`
  and `execution_store`, so it is stale on this base and in the area of open pull requests #114 and #115.
  **No unit adds a top-level `Settings` field or edits this test.**
- `platform/modules/guards/tests/test_leaks.py:225-245`: the caplog "nothing in logs" pattern, with a minimum
  record count.

**What does not exist**

- No speech registry entries, speech adapter methods, Azure adapter or settings, or audio egress record.
- No voice engine, consent concept, retention setting, voice map, audio helpers, voice-activity detection,
  responder abstraction or room loop.
- No LiveKit dependency or code, no async test support, no audio generator, and no inference test fake that
  another module may import. Voice tests monkeypatch contract attributes.

## Approach

### Inference side

Speech becomes two ordinary inference tasks served by `_serve`: `voice.transcribe` (operation `transcribe`) and
`voice.speak` (operation `speak`). Both run on `azure.stt` and `azure.tts`, with clearance internal and
`to_confirm`, and no fallback.

- **Transcription** has its own builder branch, which never touches `messages`. It skips the text preflight,
  because the gate is the whole policy for audio. A send to a non-local engine writes a digest-only egress
  record first, fail-closed.
- **Speak text** goes through the existing text path: screening, scan, egress record.
- **Caching.** Neither operation is ever cached.
- **Adapter.** A new `AzureSpeechAdapter` speaks the documented Azure REST shapes over `GuardedHttpClient`.

### Voice side

Three layers:

1. **A sync engine** (`service.py`) owns:
   - sessions;
   - consent, held as an open/closed gate with an epoch and an audit sequence;
   - one turn, `handle_utterance`.

   **Before every output** of a turn, the engine checks that the gate epoch the turn started under is still
   current. If the epoch moved on, the turn stops with outcome `cancelled`. The outputs are:
   - publishing the transcript;
   - calling the responder;
   - publishing the reply;
   - each played audio frame.
2. **A room loop** (`room.py`) implements a **synchronous sink**: `on_audio`, `on_data`,
   `on_participant_left`.
   - The transport adapter calls the sink from its receive path. The sink never awaits, never blocks and
     never does I/O.
   - It judges each frame on arrival against the gate state (`CLOSED`, `RECORDING`, `OPEN`, `TURN`, `ENDED`).
     A frame is used only in `OPEN`; otherwise it is discarded on the spot.
   - Work runs in tasks and threads that the sink schedules but never waits on: consent recording,
     revocation audit, turns.
   - Control events reach the sink through their own callbacks, so they never queue behind audio or a turn.
   - Sends go through a bridge. It re-checks the gate on the loop thread, serialised with control callbacks,
     and cancels a timed-out send, waiting for confirmation.
3. **A thin LiveKit adapter** implements `RoomPort` with the rtc SDK. It is imported lazily, `to_confirm`, and
   untested in CI.

### One turn

`handle_utterance(session, clip)` runs these steps, each conditional on the one before it succeeding:

1. Check consent and bounds.
2. Build an in-memory WAV.
3. `inference.transcribe(...)` at the session level.
4. `language.detect(text, level=session level)`.
5. **Publish the transcript.**
6. Call the responder, with a timeout.
7. Pick the voice for the detected language. With no voice configured, send a text reply with a plain notice.
8. `inference.speak(...)` at the stricter of the session level and the reply's declared level.
9. Publish the reply text, then play the audio frame by frame.
10. Log one line with no text.

### Entry point

`app/voice_agent.py` starts the livekit-agents worker. It passes the URL, key and secret explicitly from
`VoiceSettings`.

### Rejected alternatives

| Alternative | Why not |
| --- | --- |
| livekit-agents STT/TTS plugins | They bypass inference and its gate (13-3). |
| A WebSocket route | It needs its own identity guard and client protocol, and D1-11 names LiveKit. |
| Azure multipart transcription with language identification | It needs a multipart helper, and `detect` decides the language anyway (13-8). |
| An async-iterator room port consumed by a loop that awaits work | Rejected in audit round 1: frames queue while the loop waits, so the consent gate and the half-duplex rule are judged late (A1). |
| `livekit-agents` in the main dependencies | It adds a heavy native package to every image and to CI, so it goes in a `voice` extra instead. |

### Guarantees

Each guarantee is one enforceable rule, with the named tests that fail when it is broken.

**G1 Consent gate on arrival.** The rule has four parts:

- **Arrival.** Each audio frame is judged inside `RoomSession.on_audio`, synchronously, at the moment the
  adapter delivers it. Unless the state is `OPEN` and the frame comes from the bound participant, it is
  discarded there. It is never buffered or queued for a later decision.
- **Opening.** The state becomes `OPEN` only after `record_consent` has returned a newly appended audit entry.
  Frames received during `RECORDING` are already gone.
- **Revocation and disconnect.** Both are handled synchronously in their own callbacks. They close the gate,
  discard the utterance being accumulated, and advance the epoch, so the running turn publishes and plays
  nothing further.
- **Direct callers.** `handle_utterance` refuses a session whose gate is closed, before any inference call.

Tests:

- `modules/voice/tests/test_room.py::test_frames_during_consent_recording_never_reach_transcription`
- `modules/voice/tests/test_room.py::test_frames_before_consent_are_discarded`
- `modules/voice/tests/test_room.py::test_frames_during_turn_never_become_an_utterance`
- `modules/voice/tests/test_room.py::test_revocation_during_turn_takes_effect_before_next_output`
- `modules/voice/tests/test_room.py::test_revocation_during_playback_stops_remaining_frames`
- `modules/voice/tests/test_room.py::test_control_events_are_not_delayed_by_a_running_turn`
- `modules/voice/tests/test_consent.py::test_no_audio_reaches_inference_before_consent`
- `modules/voice/tests/test_consent.py::test_revocation_during_recording_keeps_gate_closed`

**G2 Every grant and revocation is its own audit entry.**

- Each one carries a per-session sequence number in its dedupe key (`voice.consent:<session>:<seq>`) and a
  fresh nonce in `details`.
- The gate opens only if `audit.record` returned an entry whose action is the grant and whose nonce is this
  attempt's nonce.
- An existing entry returned, a sequence that moved on during recording, or an exception all leave the gate
  closed.

Tests:

- `modules/voice/tests/test_consent.py::test_grant_revoke_grant_history_has_three_entries_ending_with_grant`
- `modules/voice/tests/test_consent.py::test_existing_entry_returned_keeps_gate_closed`
- `modules/voice/tests/test_consent.py::test_failed_consent_record_keeps_gate_closed`

**G3 Nothing kept.**

- No audio and no transcript or reply text is written to a file, a database row, the cache or a log by voice
  or by the inference speech path.
- The session holds no audio or text once a turn returns.
- `VOICE_KEEP_AUDIO` defaults to false and refuses true.
- The only durable writes are the audit consent entries, which hold no text, plus inference's existing meter
  rows (no payload) and egress records (a digest).

Tests:

- `modules/voice/tests/test_guarantees.py::test_turn_writes_no_file`
- `modules/voice/tests/test_guarantees.py::test_session_holds_no_audio_or_text_after_turn`
- `modules/voice/tests/test_guarantees.py::test_audit_records_hold_no_transcript`
- `modules/voice/tests/test_contract.py::test_voice_owns_no_table`
- `modules/voice/tests/test_settings.py::test_keep_audio_cannot_be_enabled`
- `modules/inference/tests/test_speech_service.py::test_speech_never_touches_cache`
- `modules/inference/tests/test_speech_service.py::test_speech_logs_and_meter_hold_no_text`

**G4 Transcript first.**

- The responder is called only after `Publisher.publish_transcript` has returned without raising.
- In the room, that is after the transcript send coroutine has completed on the loop.
- If publishing fails or is cancelled, the turn ends (`publish_failed` or `cancelled`) and the responder is
  never called.

Tests:

- `modules/voice/tests/test_engine.py::test_transcript_published_before_responder_called`
- `modules/voice/tests/test_engine.py::test_publish_failure_stops_the_turn`
- `modules/voice/tests/test_room.py::test_transcript_sent_before_responder_runs`

**G5 Level gate on audio.** Every speech call carries a declared level.

- The session level comes only from server settings (`VOICE_DATA_LEVEL`, where blank or unset means
  confidential), never from client data.
- The speak level is the stricter of the session level and the reply's declared level. An undeclared reply
  level is confidential.
- Inference refuses a call above a provider's effective clearance before any byte is sent.
- Every audio send to a non-local engine writes its egress record (a digest) first, and sends nothing if that
  write fails.

Tests:

- `modules/inference/tests/test_speech_service.py::test_unlabelled_audio_never_reaches_external_engine`
- `modules/inference/tests/test_speech_service.py::test_speech_level_boundaries`
- `modules/inference/tests/test_speech_service.py::test_external_audio_send_writes_egress_record_first`
- `modules/inference/tests/test_speech_service.py::test_egress_record_failure_sends_no_audio`
- `modules/voice/tests/test_engine.py::test_speak_level_is_stricter_of_session_and_reply`
- `modules/voice/tests/test_room.py::test_client_data_cannot_raise_level`

**G6 Time bounds and cancelled sends.**

- An utterance is at most `VOICE_MAX_UTTERANCE_S` (default 30). The segmenter cuts at exactly that length, and
  the engine refuses a longer clip before inference.
- Each speech call is bounded by the inference `live` policy.
- The responder is abandoned after `VOICE_RESPONDER_TIMEOUT_S` (outcome `responder_timeout`, nothing spoken).
- **Cancelled sends.**
  - A room send or playback frame that has not completed within `VOICE_PUBLISH_TIMEOUT_S` is cancelled.
  - The engine reports the failure, and accepts the next turn, only after the cancellation is confirmed (the
    send coroutine has exited).
  - If the cancellation is not confirmed within `VOICE_CANCEL_GRACE_S`, the session is closed: the gate is
    closed for good, no further turn starts, and the room loop ends.
  - The rule as stated: **a timed-out send is cancelled before the next turn starts**.

Tests:

- `modules/voice/tests/test_audio.py::test_segmenter_cuts_at_max_utterance`
- `modules/voice/tests/test_engine.py::test_too_long_clip_refused_before_inference`
- `modules/voice/tests/test_engine.py::test_responder_timeout_ends_turn`
- `modules/voice/tests/test_room.py::test_timed_out_send_is_cancelled_before_next_turn`
- `modules/voice/tests/test_room.py::test_unconfirmed_cancellation_closes_the_session`
- `modules/inference/tests/test_speech_service.py::test_speech_uses_live_policy_bounds`

**G7 What a log may contain.**

- A voice log record may contain only the opaque session id, the outcome, a language code, durations in
  milliseconds, byte and frame counts, and exception class names.
- It never contains transcript or reply text, audio bytes, participant identity, the actor, or any credential.
- The worker command logs and prints no credential.

Tests:

- `modules/voice/tests/test_guarantees.py::test_turn_logs_no_text_or_audio`, which requires at least one
  `afi.voice` record.
- `app/tests/test_voice_agent.py::test_worker_gets_settings_credentials_and_logs_none`

**G8 The engine never writes a number.**

- The reply is the responder's text, verbatim.
- The engine's notices are fixed French and Arabic strings with no digit (Latin or Arabic-Indic).

Tests:

- `modules/voice/tests/test_engine.py::test_reply_spoken_verbatim`
- `modules/voice/tests/test_contract.py::test_notices_contain_no_digits`

**G9 Language.**

- The reply is spoken with the voice configured for `detect(...)`'s language.
- No configured voice, or no detected language, gives a text reply with notice `no_voice_for_language`.

Tests:

- `modules/voice/tests/test_engine.py::test_reply_spoken_in_detected_language`
- `modules/voice/tests/test_engine.py::test_language_without_voice_falls_back_to_text`

**G10 Blank settings mean "not set".**

- An empty value for any new setting is treated as unset, never as a validation error. The new settings are
  the Azure region and key, every `VOICE_*` variable, and `LIVEKIT_*`.
- Every settings class loads from an unmodified copy of `.env.example`.

Tests:

- `modules/inference/tests/test_speech_settings.py::test_blank_azure_values_are_unset`
- `modules/voice/tests/test_settings.py::test_blank_values_are_unset`
- `app/tests/test_env_template.py::test_settings_load_from_env_example`

## Work units

Shared rules for every unit:

- Run from `platform/` with the environment the dispatching session provides. Install nothing and start no
  service.
- Code is in English. Notices are in French and Arabic. No issue number goes in code or comments. Every
  provider-shape assumption carries `to_confirm`.
- No test may skip or use the network.
- Waiting in a test is only for a condition, through a bounded polling helper (at most 5 s, 10 ms steps).
  Never assert elapsed time.
- Async code is tested with `asyncio.run(...)` inside sync tests.
- Voice calls other modules only as `from modules.inference import contract as inference`,
  `from modules.language import contract as language` and `from modules.audit import contract as audit`, and
  calls them as module attributes, so that tests can monkeypatch them.
- **Each unit's gate is its own tests plus `lint-imports`.** The full suite with skips forbidden belongs to the
  dispatcher, after the last wave (A8).

### U1: Inference speech adapters and Azure settings

- **Module:** `platform/modules/inference` (adapters) and `platform/kernel/config.py`.
- **Depends on:** none.
- **Files (exhaustive):**
  - `platform/modules/inference/adapters/base.py` (append only)
  - `platform/modules/inference/adapters/fake.py`
  - `platform/modules/inference/adapters/azure_speech.py` (new)
  - `platform/kernel/config.py`
  - `platform/modules/inference/tests/test_azure_speech.py` (new)
  - `platform/modules/inference/tests/test_fake_speech.py` (new)
  - `platform/modules/inference/tests/test_speech_settings.py` (new)
- **Change:**
  1. **`base.py`**: append the following, in the style of `ChatCall`, with payloads `Field(repr=False)`:
     - `TranscribeCall(model_name, audio: bytes, mime_type, language: str|None, priority, require_local)`
     - `TranscribeReply(text, language: str|None, audio_ms: int = 0)`
     - `SpeakCall(model_name, text, language: str, voice: str|None, priority, require_local)`
     - `SpeakReply(audio: bytes, mime_type)`
     - a separate `SpeechAdapter(Protocol)` with `transcribe(call, budget) -> TranscribeReply`,
       `speak(call, budget) -> SpeakReply` and `close()`.

     The existing `Adapter` protocol and `openai_compat.py` are unchanged.
  2. **`fake.py`**: `FakeAdapter` gains `transcribe` and `speak`, using the same per-`model_name` script, and
     records each call in `self.calls`.
     - `transcribe`: `reply:<text>` returns that text. `ok` or no script returns `"fake transcript"`.
       `fail:<kind>` raises `ProviderError(kind)`.
     - `speak`: returns a valid in-memory WAV (stdlib `wave`, 16 kHz, 16-bit, mono, 100 ms of zeros,
       `"audio/wav"`), or raises on `fail:`.
     - No socket, no file.
  3. **`azure_speech.py`**: `AzureSpeechAdapter(region: str|None, http, api_key: SecretStr|None)` implements
     `SpeechAdapter`. These are documented-shape assumptions, each with a `to_confirm` comment.
     - **Validation before any send.**
       - A missing region or key raises `ProviderError("not_configured")`.
       - The region must match `^[a-z0-9]{2,32}$`.
       - The locale must match `^[a-z]{2,3}-[A-Z]{2}$`. A transcribe call with `language=None` or a bad
         locale raises `ProviderError("client")`.
       - The voice must match `^[a-z]{2,3}-[A-Z]{2}-[A-Za-z]+Neural$`. A bad voice raises
         `ProviderError("client")`.
     - **transcribe.**
       - Request: `POST https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1?language={locale}&format=simple`.
       - Headers: `Ocp-Apim-Subscription-Key`, `Content-Type: audio/wav; codecs=audio/pcm; samplerate=16000`,
         `Accept: application/json`. The body is the WAV.
       - Response: `RecognitionStatus == "Success"` returns `DisplayText`, with `Duration` (100 ns ticks)
         becoming `audio_ms`. `NoMatch`, `InitialSilenceTimeout` and `BabbleTimeout` return `""`. Anything
         else, or invalid JSON, raises `ProviderError("invalid_response")`.
     - **speak.**
       - Request: `POST https://{region}.tts.speech.microsoft.com/cognitiveservices/v1`.
       - Headers: the key, `Content-Type: application/ssml+xml`,
         `X-Microsoft-OutputFormat: riff-16khz-16bit-mono-pcm`, `User-Agent: afi-platform`.
       - Body: `<speak version='1.0' xml:lang='{locale}'><voice name='{voice}'>{escaped}</voice></speak>`, with
         the text escaped by `xml.sax.saxutils.escape`.
       - The response must start with `b"RIFF"`, otherwise it raises `invalid_response`.
     - **HTTP status mapping.** Reuse `openai_compat.py`'s module-level status mapping if one exists. Otherwise
       map locally: 401/403 `auth`, 429 `rate_limited`, 5xx `server`, other 4xx `client`.
     - **Hygiene.** Never log. Never put payload or key in an exception. Pass `budget` and `require_local` to
       `http.post` exactly as `openai_compat.py` does.
  4. **`kernel/config.py`**, all inside `InferenceSettings` only:
     - append, after its last field,
       `azure_speech_region: str | None = Field(None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_REGION", "AZURE_SPEECH_REGION"), pattern=r"^[a-z0-9]{2,32}$")`;
     - append `azure_speech_key: SecretStr | None = Field(None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_KEY", "AZURE_SPEECH_KEY"))`;
     - add `"azure_speech_region", "azure_speech_key"` to the field list of the existing
       `@field_validator(..., mode="before") _empty_as_none` at `:112`, so that blanks become `None` before the
       pattern runs.

     No other line changes, and no top-level `Settings` field is added.
- **Tests.** The Azure tests use a recording client double: `post(url, headers, body, budget, *,
  require_local)` returning an object shaped like `HttpResponse` (read `http_client.py:280-330`). No socket is
  opened.
  - `test_azure_speech.py`:
    - `test_transcribe_builds_documented_request`
    - `test_transcribe_success_returns_display_text`
    - `test_transcribe_no_match_returns_empty_text`, parametrized over the three statuses.
    - `test_transcribe_unknown_status_is_invalid_response`
    - `test_speak_escapes_text_in_ssml`
    - `test_speak_rejects_bad_voice_without_sending`
    - `test_speak_non_riff_body_is_invalid_response`
    - `test_missing_key_or_region_is_not_configured_without_sending`
    - `test_status_mapping`
    - `test_key_never_in_exception_text`
  - `test_fake_speech.py`:
    - `test_fake_transcribe_scripted_reply`
    - `test_fake_speak_returns_valid_wav`
    - `test_fake_speech_failure_step`
  - `test_speech_settings.py`:
    - `test_azure_settings_default_none`
    - `test_blank_azure_values_are_unset`: `AZURE_SPEECH_REGION=""` and `AZURE_SPEECH_KEY=""`, set through
      `monkeypatch.setenv` and through a temporary env file, load as `None`.
    - `test_azure_region_pattern_boundaries`: `ab` accepted, `a` rejected, 32 characters accepted, 33
      rejected, uppercase and `.` rejected.
    - `test_azure_key_is_secret`
    - `test_unprefixed_env_aliases`
- **Done when:**
  `cd platform && pytest modules/inference/tests/test_azure_speech.py modules/inference/tests/test_fake_speech.py modules/inference/tests/test_speech_settings.py modules/inference/tests/test_settings.py modules/inference/tests/test_fake_adapter.py -rs && lint-imports`
  is green.

### U2a: Inference speech registry and runtime wiring, with every baseline assertion they break

- **Module:** `platform/modules/inference`.
- **Depends on:** U1 (`AzureSpeechAdapter`, settings fields).
- **Files (exhaustive):**
  - `platform/modules/inference/registry.py`
  - `platform/modules/inference/registry.yaml`
  - `platform/modules/inference/runtime.py`
  - `platform/modules/inference/README.md`
  - `platform/modules/inference/tests/test_registry.py`
  - `platform/modules/inference/tests/test_runtime.py`
  - `platform/modules/inference/tests/test_contract.py`
- **Change:**
  1. **`registry.yaml`**: append the models
     `{id: azure.stt, provider: azure, name: short-audio-v1, clearance: internal, operations: [transcribe], enabled: true, to_confirm: true}`
     and
     `{id: azure.tts, provider: azure, name: neural-tts-v1, clearance: internal, operations: [speak], enabled: true, to_confirm: true}`,
     then the tasks
     `{task: voice.transcribe, operation: transcribe, priority: live, model: azure.stt, fallbacks: []}` and
     `{task: voice.speak, operation: speak, priority: live, model: azure.tts, fallbacks: []}`.
  2. **`registry.py`**: add `"azure"` to `DEFAULT_ADAPTER_PROVIDERS`.
  3. **`runtime.py`**:
     - In the `adapters is None` branch, add
       `adapters["azure"] = AzureSpeechAdapter(inf.azure_speech_region, http, inf.azure_speech_key)`.
     - Add `"azure": None` to `base_urls`.
     - `NOT_BUILT = []`.
     - In `describe()`'s `providers_configured`, add
       `"azure": bool(inf.azure_speech_region and inf.azure_speech_key)`.
     - `local_destinations` is unchanged.
  4. **`README.md`** (inference): replace the "La parole n'est pas construite" sentences (`:10`, `:218`) with one
     French sentence. Speech goes through `voice.transcribe` and `voice.speak` on Azure (`to_confirm`). Audio is
     governed by its declared level and is never cached.
  5. **Every assertion this change breaks** (listed in Current state). The implementer re-runs the three files
     below and fixes any further assertion they find broken by these edits, reporting it by name.
     - `test_runtime.py:54`: `{"lunaroute", "ollama", "azure"}`.
     - `test_runtime.py:58`: add `"azure": False`, and add `test_azure_configured_needs_region_and_key`, which
       checks region only (False), key only (False), and both (True).
     - `test_runtime.py:113`: `not_built == []`.
     - `test_runtime.py:115`: `models == 6`.
     - `test_registry.py:16`:
       `["azure.stt", "azure.tts", "lunaroute.chat", "lunaroute.embed", "ollama.bge-m3", "ollama.chat"]`, and
       add `voice.transcribe` and `voice.speak` to the subset check at `:17`.
     - `test_contract.py:45`: `not_built == []`. Delete `test_transcribe_and_speak_are_not_built` (`:50-52`):
       U2b proves they are served.
- **Tests:** the edited assertions above, plus `test_runtime.py::test_azure_configured_needs_region_and_key`.
  The existing `test_shipped_registry_loads_and_every_model_is_to_confirm` covers the new models being
  `to_confirm`.
- **Done when:**
  `cd platform && pytest modules/inference/tests/test_registry.py modules/inference/tests/test_runtime.py modules/inference/tests/test_contract.py modules/inference/tests/test_cache.py -rs && lint-imports`
  is green.

### U2b: Inference speech call path

- **Module:** `platform/modules/inference`.
- **Depends on:** U1 (call and reply models, fake speech) and U2a (`azure` accepted by `load_registry`, and the
  runtime wiring).
- **Files (exhaustive):**
  - `platform/modules/inference/service.py`
  - `platform/modules/inference/protection.py`
  - `platform/modules/inference/tests/test_speech_service.py` (new)
- **Change:**
  1. **`protection.py`**:
     - In `request_sources`, before the existing branches, add `isinstance(request, TranscribeRequest)`
       returning `()` and `isinstance(request, SpeakRequest)` returning `(request.text,)`, importing both from
       the inference contract. The existing cases (`tests/test_protection.py:227-230`) are unchanged.
     - Add `CallProtection.record_audio_send(entry, request, budget) -> None`, mirroring `record_send`. It runs
       through `self._run(work, budget.deadline)` and is fail-closed.
       - The canonical string is `json.dumps({"kind": "audio", "mime_type": ..., "bytes": len(audio), "sha256":
         hashlib.sha256(audio).hexdigest()}, sort_keys=True)`.
       - It writes `EgressRecord(at=now, task, provider, model=entry.id, level=gate level, mapping_id=None,
         findings=[], blocked=False, replaced=0, payload_digest=self._guards.digest(canonical))`.
  2. **`service.py`**:
     - **`_builder(request, operation)`** (keep this signature, which `test_guards_wiring.py:977-989` wraps)
       gets explicit branches:
       - `"transcribe"` returns `_audio_builder()`. Its `build(model, sources)` returns
         `Built(outbound=[], wire=())` and never reads `request.messages`.
       - `"speak"` returns `_speak_builder()`. Its `build(model, sources)` returns
         `Built(outbound=[sources[0]], wire=(sources[0],))`.
       - `"embed"` keeps the embed builder, and only `generate`, `stream` and `decide` reach the chat builder.
     - **`_begin`**: for `"transcribe"`, skip `protection.preflight` (`pre = None`, chain unchanged).
     - **`_serve`**: compute a cache key only when `operation not in ("transcribe", "speak")`.
     - **`_transcribe_attempt`**:
       - If `is_local_destination(rt, model)`, then
         `require_local = gated.require_local or model.provider != "fake"`.
       - Otherwise call `protection.record_audio_send(model, request, budget)` first, then
         `require_local = gated.require_local`.
       - Call `_adapter(rt, model).transcribe(TranscribeCall.model_construct(...), budget)` and return
         `_Done({"text", "language"}, 0, 0)`.
     - **`_speak_attempt`**: go through the existing `_outbound(...)` with the speak builder, so the text is
       screened, scanned and egress-recorded like generate text. Then call `adapter.speak(SpeakCall(text=
       out.outbound[0], ...))` and return `_Done({"audio", "mime_type"}, 0, 0)`.
     - Register both in `_ATTEMPTS`. `transcribe(request)` returns `_serve(request, "transcribe")`, and
       `speak(request)` returns `_serve(request, "speak")`.
     - `_make_result` gets explicit `transcribe` (returns `Transcription`) and `speak` (returns `Speech`)
       branches, and raises `ValueError` on an unknown operation.
- **Tests** in `test_speech_service.py`. Do not use `test_service.py`'s `Harness`: it hard-codes non-speech tasks
  (`:66-80`). Use a local `speech_runtime(tmp_path, *, script=None, guards=None, cache=None, models=None,
  tasks=None)` helper that does the following:
  - writes a registry with `tests/helpers.py::write_registry`, with inline `provider: azure` models
    (operations `[transcribe]` and `[speak]`) and the tasks `voice.transcribe` and `voice.speak`;
  - builds `Settings(_env_file=None, inference=InferenceSettings(_env_file=None, registry_file=path,
    allow_fake=True, meter="memory", cache_enabled=False))`;
  - calls `build_runtime(settings, adapters={"azure": FakeAdapter(script)}, guards=guards or MemoryGuards(),
    cache=cache, meter=AsyncMeter(MemorySink(), flush_interval_s=0.05))`, then `use_runtime`, then `shutdown`.

  The tests:
  - `test_transcribe_through_service_reaches_speech_adapter`: exactly one `TranscribeCall` on the fake, with
    the same audio bytes. Fails before the change on `NotImplementedError`, and fails if `_builder` sends
    transcribe to the chat builder (`AttributeError`).
  - `test_builder_has_transcribe_branch_that_never_reads_messages`: `_builder(TranscribeRequest(...),
    "transcribe")` builds without touching `messages`.
  - `test_transcribe_returns_transcription` and `test_speak_returns_speech`: types and fields, with
    `usage.provider == "azure"`.
  - `test_unlabelled_audio_never_reaches_external_engine`: `level=None` raises `PolicyBlocked`, the fake
    records zero calls, and one blocked meter row is written.
  - `test_speech_level_boundaries`: parametrized over the four levels by transcribe and speak. Public and
    internal are served. Confidential and personal raise `PolicyBlocked` with zero calls.
  - `test_external_audio_send_writes_egress_record_first`: one ordered log across guards and adapter. The
    record comes before the call, and its digest is 64 hex characters.
  - `test_egress_record_failure_sends_no_audio`: guards `record` raises. Zero adapter calls, and the call fails.
  - `test_speak_text_is_scanned_and_recorded`
  - `test_speech_never_touches_cache`: a spy cache at level public sees zero get and zero set.
  - `test_speech_logs_and_meter_hold_no_text`: sentinels absent from caplog (`afi` at DEBUG, at least one
    `afi.inference` record) and from meter rows.
  - `test_speech_uses_live_policy_bounds`: two `fail:timeout` steps give exactly `max_attempts` attempts, then
    `NoModelAvailable`.
  - `test_unconfigured_azure_is_no_model_available`: the real `AzureSpeechAdapter(None, dummy_http, None)`
    sends nothing.
  - `test_make_result_rejects_unknown_operation`
  - `test_request_sources_speech_branches`: transcribe gives `()` and speak gives `(text,)`, and the existing
    request shapes are unchanged.
- **Done when:**
  `cd platform && pytest modules/inference/tests/test_speech_service.py modules/inference/tests/test_protection.py modules/inference/tests/test_guards_wiring.py modules/inference/tests/test_service.py modules/inference/tests/test_gate.py -rs && lint-imports`
  is green.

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
  1. **`audio.py`** (numpy and stdlib). PCM is signed 16-bit little-endian mono.
     - `pcm_to_wav(pcm, sample_rate) -> bytes` uses `wave` into `io.BytesIO`.
     - `wav_to_pcm(data) -> (pcm, rate)` validates RIFF, mono, 16-bit, and a rate in {8000, 16000, 24000,
       48000}, raising `ValueError` otherwise.
     - `duration_ms(pcm, rate)`.
     - `split_frames(pcm, rate, frame_ms=20) -> list[bytes]`.
     - `UtteranceSegmenter(sample_rate=16000, frame_ms=20, energy_threshold=500, min_speech_ms=300,
       end_silence_ms=700, max_utterance_ms=30000)`:
       - `push(pcm) -> list[bytes]` returns finished utterances.
       - `reset()` drops everything.
       - It is pure, never blocks, and is cheap enough to call in the receive path.
       - Partial frames are carried over. Odd-length PCM raises `ValueError`.
     - Semantics:
       - A frame is voiced when its RMS is `>= energy_threshold`.
       - An utterance starts at the first voiced frame. It ends when the trailing unvoiced run reaches
         `end_silence_ms` (`>=`), and it includes that silence.
       - It is discarded when its voiced time is `< min_speech_ms`.
       - It is emitted and reset the moment its length reaches `max_utterance_ms`, so it never exceeds it.
       - Leading silence is never buffered.
  2. **`voices.yaml`**:
     - `version: 1`, `to_confirm: true`.
     - `voices:` maps `fr` (`fr-FR`, `fr-FR-DeniseNeural`), `ar` (`ar-SA`, `ar-SA-ZariyahNeural`), `aeb`
       (`ar-TN`, `ar-TN-ReemNeural`) and `en` (`en-US`, `en-US-JennyNeural`).
     - `de`, `tr`, `arq` and `ayl` are absent on purpose, so they take the text fallback.
  3. **`voices.py`**:
     - `VoiceChoice(BaseModel, frozen)` with `locale` and `voice`, using the U1 patterns.
     - `load_voices(path) -> dict[LanguageCode, VoiceChoice]`. Unknown keys, codes or `version` raise
       `ValueError`.
     - `voice_for(language | None, voices) -> VoiceChoice | None`.
  4. **`settings.py`**: `VoiceSettings(BaseSettings)` with `env_prefix="VOICE_"`, `env_file=REPO_ROOT / ".env"`
     (`REPO_ROOT` from `kernel.config`), `extra="ignore"` and `populate_by_name=True`.
     - **Blanks mean unset.** A `model_validator(mode="before")` removes every input key whose value is a string
       that is empty after `strip()`, so defaults and `None` apply. This class is never added to
       `kernel.config.Settings`.
     - **Retention and level:**
       - `keep_audio: bool = False`. A validator raises when it is true.
       - `data_level: DataLevel | None = None`. Unset or blank counts as confidential.
     - **Recognition and segmentation:**
       - `recognition_locale = "ar-TN"`, using the locale pattern.
       - `max_utterance_s: float = 30`, with `0.5 < x <= 55`.
       - `min_speech_ms = 300`, `end_silence_ms = 700`, `energy_threshold = 500` (1 to 32767).
     - **Time bounds:**
       - `responder_timeout_s = 20`, with `0 < x <= 120`.
       - `publish_timeout_s = 5`, with `0 < x <= 30`.
       - `cancel_grace_s = 2`, with `0 < x <= 10`.
     - **Reply and tasks:**
       - `max_reply_chars = 600` (1 to 4000).
       - `stt_task = "voice.transcribe"`, `tts_task = "voice.speak"`.
     - **Consent and voices:**
       - `consent_notice_version = "v1"`, pattern `^[a-z0-9._-]{1,32}$`.
       - `voices_file: Path`, defaulting to the module's `voices.yaml`.
     - **LiveKit:** `livekit_url: str | None`, `livekit_api_key: SecretStr | None` and
       `livekit_api_secret: SecretStr | None`. Each uses `AliasChoices` and also accepts the unprefixed
       `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET`.
     - Also `get_voice_settings()`, `lru_cache`d.
  5. **`tests/audio_gen.py`**: `tone(ms, freq=300, amplitude=8000, sample_rate=16000)`, `silence(ms,
     sample_rate=16000)` and `utterance(speech_ms=600, trailing_silence_ms=800)`, all numpy-generated.
- **Tests:**
  - `test_audio.py`:
    - `test_wav_round_trip`
    - `test_wav_to_pcm_rejects_stereo_8bit_bad_rate_and_non_riff`
    - `test_split_frames_lengths`
    - `test_segmenter_emits_one_utterance`
    - `test_segmenter_min_speech_boundary`: exact is kept, 20 ms less is dropped.
    - `test_segmenter_end_silence_boundary`
    - `test_segmenter_cuts_at_max_utterance`
    - `test_segmenter_ignores_leading_silence`
    - `test_segmenter_handles_partial_frames`
    - `test_reset_drops_buffer`
    - `test_no_file_opened`
  - `test_voices.py`:
    - `test_shipped_voices_load_and_are_to_confirm`
    - `test_unconfigured_languages_return_none`
    - `test_bad_language_key_rejected`
    - `test_bad_voice_pattern_rejected`
  - `test_settings.py`:
    - `test_keep_audio_cannot_be_enabled`
    - `test_blank_values_are_unset`: every `VOICE_*` variable and every `LIVEKIT_*` variable set to `""`
      through `monkeypatch.setenv` and through a temporary env file. The class loads, gives the defaults or
      `None`, and `data_level is None`.
    - `test_defaults`
    - `test_max_utterance_bounds`
    - `test_cancel_grace_bounds`
    - `test_livekit_secrets_not_in_repr`
    - `test_unprefixed_livekit_aliases`
- **Done when:**
  `cd platform && pytest modules/voice/tests/test_audio.py modules/voice/tests/test_voices.py modules/voice/tests/test_settings.py -rs && lint-imports`
  is green.

### U4: Voice engine: contract, sessions, consent gate, one turn

- **Module:** `platform/modules/voice`.
- **Depends on:** U3. It uses only the inference contract's existing request types, `transcribe`, `speak`,
  `PolicyBlocked` and `InferenceError`, monkeypatched in tests, so it does not depend on U2a or U2b.
- **Files (exhaustive):**
  - `platform/modules/voice/contract.py` (rewrite)
  - `platform/modules/voice/service.py` (rewrite)
  - `platform/modules/voice/notices.py` (new)
  - `platform/modules/voice/tests/fakes.py` (new)
  - `platform/modules/voice/tests/test_contract.py` (rewrite)
  - `platform/modules/voice/tests/test_engine.py` (new)
  - `platform/modules/voice/tests/test_consent.py` (new)
  - `platform/modules/voice/tests/test_guarantees.py` (new)
- **Contract** (all text and audio fields are `Field(repr=False)`):
  - **Constants:** `SCHEMA = None`, `PLANNED: list[str] = []`, and `FUNCTIONS`.
  - **Re-exports:** `VoiceSettings`, `get_voice_settings` and `VoiceChoice` from U3.
  - **Models:**
    - `AudioClip(frozen)`: `pcm: bytes` (`min_length=2`) and `sample_rate: Literal[8000, 16000, 24000,
      48000] = 16000`, with a `duration_ms` property.
    - `SessionConfig(frozen, extra="forbid")`:
      - `session_id`, pattern `^[A-Za-z0-9_-]{8,64}$`;
      - `level: DataLevel | None = None`;
      - `recognition_locale`;
      - `actor`, pattern `^[A-Za-z0-9:_-]{1,80}$`;
      - `actor_kind: Literal["user", "api_client", "system"]`.
    - `Consent(frozen)`: `notice_version` and `given_at: AwareDatetime`.
    - `Transcript`: `text`, `language: LanguageCode | None`, `script`, `duration_ms`.
    - `ResponderInput(frozen)`: `session_id`, `text`, `language`, `script`, `level`.
    - `ResponderReply(frozen)`: `text` (1 to 4000 characters) and `level: DataLevel | None = None`, where
      `None` means confidential.
    - `TranscriptMessage`: `session_id`, `text`, `language`, `script`.
    - `ReplyMessage`: `session_id`, `text`, `language`, `spoken`, `notice: NoticeCode | None`.
    - `TurnResult`: `outcome`, `language`, `spoken`, `timings_ms`. No text.
  - **Literals:**
    - `TurnOutcome = Literal["consent_required", "busy", "session_closed", "empty_audio", "too_long",
      "voice_not_allowed", "stt_unavailable", "nothing_heard", "publish_failed", "cancelled",
      "responder_failed", "responder_timeout", "spoken", "text_only"]`.
    - `NoticeCode = Literal["consent_required", "too_long", "voice_not_allowed", "stt_unavailable",
      "nothing_heard", "responder_failed", "responder_timeout", "no_voice_for_language",
      "too_long_to_speak", "speech_unavailable"]`.
  - **Protocols:**
    - `Responder = Callable[[ResponderInput], ResponderReply]`.
    - `StillOpen = Callable[[], bool]`.
    - `Publisher(Protocol)`:
      - `publish_transcript(msg, *, still_open: StillOpen) -> None`
      - `publish_reply(msg, *, still_open) -> None`
      - `play(audio: bytes, mime_type: str, *, still_open) -> None`

      Each method must call `still_open()` immediately before each delivery, as the room bridge does on the
      loop thread. On cancellation it raises `TurnCancelled`, on failure `PublishFailed`, and when the session
      must close `SessionClosed`.
    - `RoomSink(Protocol)`: `on_audio(participant: str, pcm: bytes, sample_rate: int) -> None`,
      `on_data(participant: str, topic: str, payload: bytes) -> None` and
      `on_participant_left(participant: str) -> None`. All three are sync and must never block or await.
    - `RoomPort(Protocol)`:
      - `attach(sink: RoomSink) -> None`: the adapter calls the sink synchronously from its receive path, on
        the event loop thread.
      - `discard_buffered_audio() -> None`
      - `async send_data(topic: str, payload: bytes) -> None`
      - `async play_frame(pcm: bytes, sample_rate: int) -> None`: one frame of at most 20 ms.
      - `async wait_closed() -> None`
  - **Errors:** `VoiceError`, `ConsentNotRecorded`, `TurnCancelled`, `PublishFailed` and `SessionClosed`, each
    a `VoiceError`.
  - **Functions:**
    - `open_session(config, *, responder, publisher, settings=None) -> VoiceSession`
    - `record_consent(session, consent) -> None`
    - `close_consent(session) -> int`: sync, in memory, no I/O. Returns the revocation sequence.
    - `record_revocation(session, seq) -> bool`
    - `revoke_consent(session) -> None`: `close_consent` then `record_revocation`.
    - `close_session(session) -> None`
    - `has_consent(session) -> bool`
    - `handle_utterance(session, clip) -> TurnResult`
    - `transcribe(clip, *, locale, level=None, settings=None) -> Transcript`
    - `synthesize(text, language, *, level=None, settings=None) -> bytes | None`
    - `voice_for(language) -> VoiceChoice | None`
    - `placeholder_responder(inp) -> ResponderReply`
    - `notice_text(code, language: Literal["fr", "ar"]) -> str`
    - `async run_room(room: RoomPort, *, responder=None, settings=None) -> None`: a lazy delegate to
      `modules.voice.room` (U5).
    - `async livekit_entrypoint(ctx) -> None`: a lazy delegate to `modules.voice.livekit_adapter` (U5).
    - `health() -> ModuleHealth`: `status="ok"`, `db_schema=None`, and `details` with `keep_audio`, `voices`,
      `livekit_configured` and `speech_tasks`.
    - Importing the contract never imports `livekit`.
- **`notices.py`**: fixed `dict[NoticeCode, {"fr": str, "ar": str}]` with no digit.
  `notice_language(language, locale)` returns `"ar"` for `ar`, `aeb`, `arq` and `ayl`. When the language is
  `None`, it returns `"ar"` if the locale starts with `ar-`. Otherwise it returns `"fr"`.
- **`service.py`:**
  - **`VoiceSession`** (a class with `__slots__`) holds:
    - the config and settings;
    - the loaded voices;
    - the responder and the publisher;
    - `_state = threading.Lock()`, held only for field updates and never across I/O;
    - `_turn = threading.Lock()`;
    - `open: bool`, `epoch: int`, `seq: int`, `closed: bool`.

    It never holds audio or text.
  - **`record_consent`:**
    1. Under `_state`: if `closed`, raise `ConsentNotRecorded`. A `notice_version` other than
       `settings.consent_notice_version` also raises. Then `seq += 1`, `my_seq = seq`,
       `nonce = uuid4().hex`.
    2. Outside the lock, call `stored = audit.record(AuditEvent(dedupe_key=f"voice.consent:{session_id}:{my_seq}",
       at=given_at, actor=config.actor, actor_kind=config.actor_kind, module="voice",
       action="voice.consent_granted", target=f"voice_session:{session_id}", details={"seq": my_seq,
       "nonce": nonce, "notice_version": ..., "level": config.level or "unset"}))`. Any exception becomes
       `ConsentNotRecorded`.
    3. If `stored.action != "voice.consent_granted"` or `stored.details.get("nonce") != nonce`, raise
       `ConsentNotRecorded`: an existing entry came back, so nothing was appended.
    4. Under `_state`: if `closed` or `seq != my_seq`, raise `ConsentNotRecorded`, because a revocation or
       another grant happened meanwhile. Otherwise set `open = True` and `epoch += 1`.
  - **`close_consent`**: under `_state`, set `open = False`, `epoch += 1`, `seq += 1`, and return `seq`.
  - **`record_revocation(session, seq)`**: audit `voice.consent_revoked` with key
    `voice.consent:{session_id}:{seq}` and a nonce. Returns True only if the returned entry carries that
    nonce. A failure is logged by class name only and returns False. The gate stays closed either way.
  - **`close_session`**: under `_state`, set `closed = True`, then `close_consent`.
  - **`handle_utterance`:**
    1. Non-blocking acquire of `_turn`. If it fails: `busy`.
    2. Under `_state`: if `closed`: `session_closed`. If not `open`: publish the notice and return
       `consent_required`. Otherwise `turn_epoch = epoch`.
    3. `still_open = lambda: session.open and not session.closed and session.epoch == turn_epoch`, read under
       `_state`.
    4. Bounds:
       - `clip.duration_ms > max_utterance_s * 1000` gives `too_long`.
       - `< min_speech_ms` gives `empty_audio`.
    5. Transcription:
       - `wav = pcm_to_wav(...)`, then `inference.transcribe(inference.TranscribeRequest(task=stt_task,
         audio=wav, mime_type="audio/wav", language=recognition_locale, level=config.level))`.
       - `PolicyBlocked` gives `voice_not_allowed`. Another `InferenceError` gives `stt_unavailable`.
       - Delete `wav` in a `finally`.
    6. An empty `text.strip()` gives `nothing_heard`.
    7. `det = language.detect(text, level=config.level)`.
    8. If `not still_open()`: `cancelled`. Then `publisher.publish_transcript(msg, still_open=still_open)`:
       - `TurnCancelled` gives `cancelled`;
       - `SessionClosed` gives `close_session` then `session_closed`;
       - any other exception gives `publish_failed`.

       In all three cases the responder is not called.
    9. If `not still_open()`: `cancelled`. Otherwise call the responder in a daemon thread and wait
       `responder_timeout_s`:
       - a timeout gives `responder_timeout`, and the late result is ignored;
       - an exception, or a value that is not a `ResponderReply`, gives `responder_failed`.
    10. Choose the voice:
        - `choice = voice_for(det.language)`. If it is `None`, the text reply goes out with notice
          `no_voice_for_language`, outcome `text_only`.
        - If `len(reply.text) > max_reply_chars`, the same with notice `too_long_to_speak`.
    11. `level = stricter(config.level, reply.level)`, with `None` counting as confidential and the order from
        `kernel.data_levels`. Then `inference.speak(...)`. A failure gives the text reply with notice
        `speech_unavailable`, outcome `text_only`.
    12. Deliver the reply:
        - `publish_reply(ReplyMessage(text=reply.text, spoken=True), still_open=...)`, then
          `play(speech.audio, speech.mime_type, still_open=...)`. That gives `spoken`.
        - The exceptions map as in step 8.
    13. Release `_turn`. Log exactly one INFO line on `get_logger("voice")`:
        `session=%s outcome=%s language=%s audio_ms=%d stt_ms=%d responder_ms=%d tts_ms=%d`.
  - The reply text reaches the publisher and `speak` verbatim.
  - Notices go out through `publish_reply(ReplyMessage(text=notice_text(...), spoken=False, notice=code),
    still_open=...)`, and only while `still_open()`. A failure while sending a notice is swallowed, logged by
    class name, and does not change the outcome.
  - **`placeholder_responder`**: a fixed sentence, in French or in Arabic, saying the answer service is not
    connected yet, with `level="public"` and no digit.
- **`tests/fakes.py`**:
  - `RecordingPublisher`: a shared ordered `log`. It honours `still_open`, raising `TurnCancelled` when it is
    False, and can fail on demand.
  - `FixedResponder(text, level="public")` and `BlockingResponder(release: threading.Event)`, each logging
    into the same `log`.
  - `patch_inference(monkeypatch, transcript=..., raise_on=...)` and `patch_detect(monkeypatch, language=...)`:
    recorders installed with `monkeypatch.setattr` on `modules.inference.contract` and
    `modules.language.contract`.
  - `make_session(...)`, with `VoiceSettings(_env_file=None, responder_timeout_s=0.2)`.
  - `until(pred, timeout=5.0)`, a bounded polling helper for threads.
  - The audit store is memory (`platform/conftest.py`), reset per test by `_fresh_audit_store`. History is read
    with `audit.list_events(target=f"voice_session:{sid}")`.
- **Tests:**
  - `test_contract.py`:
    - `test_health_reports_ok_and_no_schema`
    - `test_contract_exports_functions`
    - `test_contract_import_does_not_import_livekit`
    - `test_voice_owns_no_table`: `SCHEMA is None`, and only `voice_0001_schema.py` sits in `migrations/`.
    - `test_notices_contain_no_digits`: no `[0-9٠-٩۰-۹]`, and every code has `fr` and `ar`.
    - `test_placeholder_responder_has_no_digit_and_is_public`
  - `test_consent.py`:
    - `test_no_audio_reaches_inference_before_consent`
    - `test_grant_revoke_grant_history_has_three_entries_ending_with_grant`: three distinct keys, actions in
      the order granted, revoked, granted, and the gate open.
    - `test_existing_entry_returned_keeps_gate_closed`: `audit.record` is patched to return a previously stored
      entry.
    - `test_failed_consent_record_keeps_gate_closed`
    - `test_revocation_during_recording_keeps_gate_closed`: `audit.record` blocks on an `Event` in a thread,
      `close_consent` runs meanwhile, then the event is released. `ConsentNotRecorded` is raised, and the gate
      is closed.
    - `test_wrong_notice_version_rejected`
    - `test_consent_entry_holds_no_personal_data`
  - `test_engine.py`:
    - `test_full_turn_transcribes_answers_and_speaks`
    - `test_transcript_published_before_responder_called`
    - `test_publish_failure_stops_the_turn`
    - `test_revocation_during_responder_cancels_turn_before_reply`: a `BlockingResponder`, with `close_consent`
      called from the test thread before release. The outcome is `cancelled`, and there is no reply or play
      entry after the responder entry.
    - `test_session_closed_by_publisher_closes_session`
    - `test_too_long_clip_refused_before_inference`: exactly the max is accepted, max plus 20 ms is refused.
    - `test_empty_audio_boundary`
    - `test_unlabelled_session_gets_voice_not_allowed`
    - `test_stt_unavailable`
    - `test_nothing_heard`
    - `test_responder_timeout_ends_turn`
    - `test_responder_failure`
    - `test_reply_spoken_verbatim`
    - `test_reply_spoken_in_detected_language`
    - `test_language_without_voice_falls_back_to_text`
    - `test_no_detected_language_falls_back_to_text`
    - `test_reply_length_boundary`
    - `test_speak_level_is_stricter_of_session_and_reply`, parametrized:
      - (public, public) gives public;
      - (internal, public) gives internal;
      - (public, internal) gives internal;
      - (internal, None) gives confidential;
      - (None, public) gives confidential.
    - `test_speech_failure_falls_back_to_text`
    - `test_concurrent_turn_is_busy`
  - `test_guarantees.py`:
    - `test_turn_writes_no_file`: `builtins.open`, `io.open`, `os.open`, `tempfile.mkstemp` and
      `NamedTemporaryFile` are recorded during a full turn, and none is called.
    - `test_session_holds_no_audio_or_text_after_turn`
    - `test_turn_logs_no_text_or_audio`
    - `test_audit_records_hold_no_transcript`
- **Done when:** `cd platform && pytest modules/voice/tests/test_contract.py modules/voice/tests/test_engine.py modules/voice/tests/test_consent.py modules/voice/tests/test_guarantees.py -rs && lint-imports`
  is green.

### U5: Room loop with an on-arrival consent gate, and the thin LiveKit adapter

- **Module:** `platform/modules/voice`.
- **Depends on:** U4 (contract, engine, fakes) and U3 (segmenter, `split_frames`, `wav_to_pcm`).
- **Files (exhaustive):**
  - `platform/modules/voice/room.py` (new)
  - `platform/modules/voice/livekit_adapter.py` (new)
  - `platform/modules/voice/tests/fake_room.py` (new)
  - `platform/modules/voice/tests/test_room.py` (new)
- **Change:**
  1. **`room.py`**: `RoomSession(RoomSink)` and `async run_room(room, *, responder=None, settings=None)`.
     - **Client protocol** (in the module docstring, `to_confirm`):
       - in: `afi.voice.consent`, `{"consent": true, "notice_version": "<v>"}`;
       - in: `afi.voice.revoke`, `{}`;
       - out: `afi.voice.transcript`, `{"type": "transcript", "text", "language", "script"}`;
       - out: `afi.voice.reply`, `{"type": "reply", "text", "language", "spoken", "notice"}`;
       - out: `afi.voice.status`, `{"type": "status", "state", "outcome"?}`.
     - **Data payloads.** Strict Pydantic (`extra="forbid"`, at most 1024 bytes). Anything else is ignored, and
       logged only as `ignored_data topic=<allowed topic or "other">`. Client data never sets the level,
       locale, actor or tasks.
     - **Session.** One per room, bound to the first remote participant that sends consent or audio. Other
       participants are ignored. The config is:
       - `session_id = uuid4().hex`;
       - `level = settings.data_level`;
       - `recognition_locale = settings.recognition_locale`;
       - `actor = "livekit:" + sha256(identity).hexdigest()[:16]`;
       - `actor_kind = "user"`.

       The responder is the given one, or `placeholder_responder`.
     - **State machine.** `state ∈ {CLOSED, RECORDING, OPEN, TURN, ENDED}`. It is mutated only on the event loop
       thread: inside sink callbacks, or in done-callbacks of scheduled work.
     - **`on_audio`:**
       - If the participant is not the bound one, or the state is not `OPEN`, increment a drop counter and
         return. The frame is discarded here and kept nowhere.
       - Otherwise `utterances = segmenter.push(pcm)`. If there is one:
         1. `state = TURN`;
         2. take the first utterance and `segmenter.reset()`;
         3. schedule `loop.create_task(self._turn(clip))`;
         4. return without awaiting.
     - **`on_data(consent)`:**
       - Only from `CLOSED`: `state = RECORDING`, then schedule
         `task = asyncio.to_thread(voice.record_consent, ...)`.
       - Its completion runs on the loop. On success, while the state is still `RECORDING`: `state = OPEN`,
         `segmenter.reset()`, `room.discard_buffered_audio()`, and send status `consent_recorded`.
       - On failure, while the state is still `RECORDING`: `state = CLOSED`, and send status
         `consent_not_recorded`.
     - **`on_data(revoke)`**, synchronous:
       1. `seq = voice.close_consent(session)`;
       2. `state = CLOSED`;
       3. `segmenter.reset()`;
       4. schedule `asyncio.to_thread(voice.record_revocation, session, seq)`.
     - **`on_participant_left(bound)`**, synchronous: `voice.close_session(session)`, `state = ENDED`,
       `segmenter.reset()`, then set the `ended` event.
     - **`_turn(clip)`:**
       1. `result = await asyncio.to_thread(voice.handle_utterance, session, clip)`.
       2. Then, on the loop: if the state is still `TURN`: `state = OPEN`, `segmenter.reset()`,
          `room.discard_buffered_audio()`.
       3. If the result is `session_closed`: `state = ENDED` and set `ended`.
     - **`RoomPublisher(Publisher)`**, called from the engine thread. Each delivery goes through `_send(make_coro,
       still_open)`:
       1. Build `done = threading.Event()` and an `async runner()` that does
          `try: if not still_open(): raise TurnCancelled; await make_coro() finally: done.set()`. The
          `still_open` re-check runs on the loop thread, serialised with the control callbacks.
       2. `fut = asyncio.run_coroutine_threadsafe(runner(), loop)`, then `fut.result(timeout=publish_timeout_s)`.
       3. On `concurrent.futures.TimeoutError`: `fut.cancel()`. Then, if `done.wait(cancel_grace_s)` is true,
          raise `PublishFailed`: the cancellation is confirmed, and only now does the engine report it and
          release its turn lock. Otherwise call `voice.close_session(session)`, schedule
          `loop.call_soon_threadsafe(self._end)`, and raise `SessionClosed`.
       4. A `TurnCancelled` coming out of the runner is re-raised as is.

       The methods map onto `_send` as follows:
       - `publish_transcript` and `publish_reply`: one `_send` of `room.send_data(topic, json_bytes)`.
       - `play`: `wav_to_pcm`, then `split_frames(pcm, rate, 20)`, then one `_send` per frame of
         `room.play_frame`. Revocation therefore stops playback at the next frame.
     - **`run_room`**: `room.attach(session_sink)`, then
       `await asyncio.wait({ended, room.wait_closed()}, return_when=FIRST_COMPLETED)`, then
       `voice.close_session` on exit.
  2. **`livekit_adapter.py`**: lazy imports only (`livekit.rtc`, `livekit.agents`), `to_confirm`, and untested in
     CI.
     - `LiveKitRoom(RoomPort)`:
       - **Audio.** `attach` registers `track_subscribed`. For an audio track, it starts a reader task over
         `rtc.AudioStream(track, sample_rate=16000, num_channels=1)` whose loop body is only
         `sink.on_audio(identity, bytes(frame.data), 16000)`. The reader awaits nothing but the stream.
       - **Control.** `data_received` calls `sink.on_data(identity, packet.topic, packet.data)` synchronously,
         and `participant_disconnected` calls `sink.on_participant_left(identity)`.
       - **Buffered audio.** `discard_buffered_audio()` closes and recreates the audio streams, dropping any
         frames the SDK queued internally.
       - **Output.** `send_data` is `publish_data(payload, reliable=True, topic=topic)`. `play_frame` lazily
         publishes an `rtc.AudioSource(16000, 1)` track, then `capture_frame` one `rtc.AudioFrame`.
     - `async entrypoint(ctx)`: `await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)`, then
       `await run_room(LiveKitRoom(ctx.room))`.
     - A missing SDK raises `VoiceError("livekit-agents is not installed: pip install -e '.[voice]'")`.
  3. **`tests/fake_room.py`**: `FakeRoom(RoomPort)`.
     - `deliver_audio(participant, pcm)`, `deliver_data(...)` and `leave(...)` call the attached sink
       synchronously, as the adapter does.
     - Each `send_data` and `play_frame` call takes a configurable behaviour:
       - complete;
       - raise;
       - wait on an `asyncio.Event` (cancellable);
       - wait while swallowing `CancelledError` until a release event.

       It records `("sent", topic)`, `("cancelled", topic)` and `("frame", n)` in order.
     - It counts `discard_buffered_audio` calls.
- **Tests** (`test_room.py`, each an `asyncio.run` of an async scenario; inference, detect and audit are patched
  from `tests/fakes.py`; thread-side suspension uses `threading.Event`s, and loop-side waiting uses the bounded
  `until`):
  - `test_frames_during_consent_recording_never_reach_transcription`:
    1. `audit.record` blocks.
    2. Deliver consent, then a whole utterance plus silence, while recording is suspended.
    3. Release. Deliver silence.
    4. Assert zero transcribe calls.
    5. Deliver a new utterance. Assert the single transcribed PCM equals only that utterance.
  - `test_frames_before_consent_are_discarded`
  - `test_frames_during_turn_never_become_an_utterance`:
    1. `BlockingResponder`.
    2. During the turn, deliver a full utterance plus silence.
    3. Release. Deliver silence.
    4. Assert exactly one transcribe call.
  - `test_revocation_during_turn_takes_effect_before_next_output`:
    1. `BlockingResponder`.
    2. `deliver_data(revoke)`.
    3. Assert the state is `CLOSED` synchronously, right after the call.
    4. Release. Assert no reply send and no frame after the revocation, the outcome is `cancelled`, and the
       audit history ends with a revocation entry.
  - `test_revocation_during_playback_stops_remaining_frames`: the second `play_frame` waits. Revoke, then
    release. No third frame.
  - `test_control_events_are_not_delayed_by_a_running_turn`: with a turn blocked in its thread, revoke and
    leave are applied before `deliver_*` returns.
  - `test_transcript_sent_before_responder_runs`
  - `test_timed_out_send_is_cancelled_before_next_turn`:
    1. The transcript send waits, cancellably. `publish_timeout_s=0.2`.
    2. Assert `("cancelled", transcript)` is recorded before the outcome `publish_failed` is returned.
    3. Assert the responder is never called.
    4. A following utterance is processed, and its `sent` entry comes after the `cancelled` entry.
  - `test_unconfirmed_cancellation_closes_the_session`:
    1. The send swallows cancellation. `cancel_grace_s=0.2`.
    2. The outcome is `session_closed`, `run_room` returns, and a later utterance is not transcribed.
    3. After the release event, no further `sent` entry appears.
  - `test_consent_with_wrong_notice_version_is_not_recorded`
  - `test_malformed_or_oversized_consent_ignored`
  - `test_client_data_cannot_raise_level`
  - `test_second_participant_ignored`
  - `test_participant_left_ends_loop`
  - `test_buffered_audio_discarded_when_gate_opens_and_after_turn`: the `discard_buffered_audio` count.
  - `test_reply_audio_played_frame_by_frame`
  - `test_livekit_adapter_import_without_sdk`
- **Done when:** `cd platform && pytest modules/voice/tests/test_room.py -rs && lint-imports` is green.

### U6: Voice entry point, worker command with explicit credentials, template, end-to-end test

- **Module:** `platform/app` plus shared files.
- **Depends on:** U2b (the real inference speech path, with U2a and U1 transitively), U4 (voice contract) and
  U3 (`VoiceSettings`). It does not depend on U5: `livekit_entrypoint` is only referenced, never called, in
  U6's tests.
- **Files (exhaustive):**
  - `platform/app/voice.py`
  - `platform/app/voice_agent.py` (new)
  - `platform/app/tests/test_entry_points.py` (edit `:7-9` only)
  - `platform/app/tests/test_voice_end_to_end.py` (new)
  - `platform/app/tests/test_voice_agent.py` (new)
  - `platform/app/tests/test_env_template.py` (new)
  - `platform/pyproject.toml` (one appended extra)
  - `.env.example` (one appended block)
  - `README.md` (`:80` and `:239` only)
- **Change:**
  1. **`app/voice.py`**: update the docstring (health here, agent through `python -m app.voice_agent start`, no
     audio kept). The lifespan `connected("voice", consume=True)` and `/health` are unchanged.
  2. **`app/voice_agent.py`**: `main(settings: VoiceSettings | None = None) -> None`.
     - `settings = settings or voice.get_voice_settings()`, with `voice = modules.voice.contract`.
     - If the URL, key or secret is missing, print one line to stderr naming only the missing **variable
       names**, and `sys.exit(2)`.
     - Lazily `from livekit.agents import WorkerOptions, cli`. On `ImportError`, print a one-line message naming
       the `.[voice]` extra and exit 2.
     - Run
       `cli.run_app(WorkerOptions(entrypoint_fnc=voice.livekit_entrypoint, ws_url=settings.livekit_url, api_key=settings.livekit_api_key.get_secret_value(), api_secret=settings.livekit_api_secret.get_secret_value()))`.
       The credentials come from the settings object, never from ambient environment variables
       (`WorkerOptions` parameter names are `to_confirm`).
     - Log nothing about credentials.
     - Add an `if __name__ == "__main__": main()` guard.
  3. **`pyproject.toml`**: add `voice = ["livekit-agents>=1.0,<2"]` under `[project.optional-dependencies]`,
     after `dev` (`to_confirm`).
  4. **`.env.example`**: append a commented French block with empty values: `# Voix (LiveKit + Azure Speech, à
     confirmer)`, then `LIVEKIT_URL=`, `LIVEKIT_API_KEY=`, `LIVEKIT_API_SECRET=`, `AZURE_SPEECH_REGION=`,
     `AZURE_SPEECH_KEY=` and `VOICE_DATA_LEVEL=`. The last carries a comment saying that empty means
     confidential, and that voice is then refused.
  5. **`README.md`**:
     - `:80`: replace "Voix (ébauche)" with a short French description, the agent command and the `.[voice]`
       extra, saying live speech is to be confirmed with keys.
     - `:239`: remove `voice` and `inference` from the stub row.
  6. **`test_entry_points.py:7-9`**: `status == "ok"`.
- **Tests:**
  - `test_voice_end_to_end.py`, in process with fakes:
    - Setup:
      - a real inference runtime from a temporary registry (azure models and `voice.*` tasks), built with
        `build_runtime(settings, adapters={"azure": FakeAdapter(script)}, guards=MemoryGuards(), meter=memory)`
        and `use_runtime`, importing `modules.inference.runtime`, `modules.inference.adapters.fake` and
        `modules.inference.tests.guards_double` (the app may import module internals);
      - a real voice session with `level="internal"` and `FixedResponder(level="public")`;
      - the utterance from `modules.voice.tests.audio_gen.utterance()`;
      - a registry with no `language.detect` task, so detection runs on code only.
    - `test_spoken_sentence_is_transcribed_answered_and_spoken_back`:
      - the outcome is `spoken`;
      - the log order is transcript, responder, reply, play;
      - the played bytes are RIFF;
      - exactly one transcribe and one speak call;
      - two egress records, digests only.
    - `test_unlabelled_session_reaches_no_engine`: the outcome is `voice_not_allowed`, with zero adapter calls.
  - `test_voice_agent.py`:
    - `test_worker_gets_settings_credentials_and_logs_none`:
      - install fake `livekit` and `livekit.agents` modules in `sys.modules` whose `WorkerOptions` records
        its keyword arguments and whose `cli.run_app` records its argument;
      - clear the `LIVEKIT_*` variables from the environment;
      - call `main(VoiceSettings(_env_file=None, livekit_url=..., livekit_api_key=..., livekit_api_secret=...))`;
      - assert `ws_url`, `api_key` and `api_secret` equal the settings' values, `entrypoint_fnc` is the
        contract's `livekit_entrypoint`, and neither key nor secret appears in caplog, stdout or stderr.
    - `test_missing_credentials_exit_2_naming_variables_only`
    - `test_agent_main_without_sdk_exits_with_message`
    - `test_importing_agent_module_does_not_import_livekit`
  - `test_env_template.py::test_settings_load_from_env_example`:
    - copy the repository `.env.example` to `tmp_path`;
    - with every variable it names removed from the environment (`monkeypatch.delenv(..., raising=False)`),
      construct `Settings(_env_file=copy)`, `InferenceSettings(_env_file=copy)`, `RassedSettings(_env_file=copy)`
      and `VoiceSettings(_env_file=copy)`;
    - all succeed. `azure_speech_region is None`, `data_level is None`, `livekit_url is None`.
- **Done when:**
  `cd platform && pytest app/tests/test_entry_points.py app/tests/test_voice_end_to_end.py app/tests/test_voice_agent.py app/tests/test_env_template.py app/tests/test_entry_point_events.py app/tests/test_architecture.py app/tests/test_api.py -rs && lint-imports`
  is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U3 | No dependency. U1 owns the inference adapter files, its new tests and `kernel/config.py`. U3 owns new voice files. No shared file. |
| 2 | U2a, U4 | U2a needs U1 and owns registry, runtime, inference README, and `test_registry`, `test_runtime` and `test_contract` (inference). U4 needs U3 and owns the voice contract, service, notices and its tests. No shared file. |
| 3 | U2b, U5 | U2b needs U1 and U2a, and owns `service.py`, `protection.py` and `test_speech_service.py`. U5 needs U4 and U3, and owns `room.py`, `livekit_adapter.py`, `fake_room.py` and `test_room.py`. No shared file. |
| 4 | U6 | Needs U2b (and through it U2a and U1), U4 and U3. Its gate runs only its own tests. |

Each shared file is edited in exactly one unit:

- `kernel/config.py` in U1;
- `pyproject.toml`, `.env.example` and the root `README.md` in U6;
- the inference tests that count models and adapters in U2a.

No unit touches `kernel/tests/test_config.py`, `docker-compose.yml` or anything belonging to #25. After wave 4,
the dispatcher runs `cd platform && lint-imports && AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.

## Test strategy

- **Three points of truth.** This plan states G1 to G10 as rules. Each has named tests that drive a public
  surface and observe the effect at a boundary the code cannot fake for itself:
  - the voice contract, the inference contract, the room sink;
  - a fake adapter's `calls`, a guards double's records, the publisher's or fake room's ordered log, the audit
    history, caplog, and patched `open`.
- **Concurrency tests.** Thread-side suspension uses `threading.Event`s (`BlockingResponder`, a blocking
  `audit.record`). Loop-side behaviour uses `FakeRoom` events that wait. Orders are asserted, never durations.
  Timeouts are 0.2 s against waits that never finish on their own.
- **Boundaries:**
  - the utterance maximum (equal and plus 20 ms);
  - minimum speech and end of silence;
  - reply length;
  - four levels by two operations;
  - the stricter-level table;
  - the region pattern lengths;
  - the settings bounds;
  - blank values.
- **No network, no SDK, no audio file.** Azure goes through a recording client double, LiveKit through
  `FakeRoom`, and audio is numpy-generated. No test imports `livekit` (the worker test injects fake modules),
  so the skip gate never fires. No AFI data is needed.
- **Flaky area (#111).** No test uses the language subprocess wiring or processor-time bounds. The end-to-end
  test runs `detect` in process, against a registry with no language task.
- **Untested in CI, stated plainly:**
  - the LiveKit SDK calls in `livekit_adapter.py`: `AudioStream`, `publish_data`, `AudioSource`,
    `capture_frame`, `ctx.connect`, recreating streams in `discard_buffered_audio`;
  - the real agents worker CLI and the real `WorkerOptions` parameter names;
  - the real Azure endpoints and voice names, and derja recognition quality;
  - client rendering.

  The guarantees hold at the `RoomSink`/`RoomPort` boundary and at the inference contract. Ruling 13-2's
  manual sentence covers the rest.

## Edge cases

- **Consent timing.**
  - Consent arrives mid-speech: frames during `RECORDING` are discarded, and the segmenter starts empty when
    the gate opens.
  - A second consent message while `RECORDING` or `OPEN` is ignored.
  - Grant, revoke, grant: three audit entries, and the gate reopens only on a newly appended entry.
  - Revocation arrives while a consent record is in flight: the sequence check keeps the gate closed.
- **Revocation and disconnect.**
  - Revocation during a turn: the next output is suppressed and the outcome is `cancelled`.
  - Revocation during playback: playback stops at the next frame.
  - Disconnect during a turn: the session closes, so the turn produces no output and the loop ends.
- **Sends.**
  - A send that completes only after the timeout is cancelled and confirmed before the next turn.
  - A send that cannot be cancelled closes the session.
  - A send that reached the network before cancellation may still be delivered. That is why the turn is
    reported failed and the session is never left to deliver late.
- **Audio.**
  - Audio during a turn is discarded (half duplex, which also avoids hearing our own reply).
  - Silence only, or speech shorter than `min_speech_ms`: no utterance.
  - A clip exactly at the maximum is accepted.
- **Transcription and language.**
  - Azure `NoMatch` gives `nothing_heard`.
  - Arabizi gives `aeb` with `Latn`, and the voice `ar-TN`.
  - No detected language, or a language with no voice, gives text.
- **Reply.**
  - A reply over 600 characters is text only, so the TTS response stays well below the 4 MiB cap.
  - The guards scan may redact personal data from speak text, so the spoken audio can differ from the shown
    text.
- **Configuration.**
  - Azure not configured gives `stt_unavailable` or a text reply.
  - Blank template values load as unset.
  - `VOICE_KEEP_AUDIO=true` refuses to load.

## Project rules

- **Numbers from code.** The engine computes no figure and never edits the reply. Notices have no digit (G8).
- **Humans decide.** The engine prepares and speaks a reply, and records only consent, the user's own act.
  Nothing is awarded, approved, signed, notified or paid. Nothing leaves the LiveKit room except the speech
  calls through inference.
- **Data protection.**
  - Every speech call goes through `inference` by task name.
  - Audio and reply text carry declared levels, with unset meaning confidential, so Azure (capped at internal)
    refuses them (G5).
  - Speak text goes through the guards path. Audio gets a digest-only egress record.
  - Consent entries hold a pseudonymous actor, a sequence, a nonce, a notice version and a level: no personal
    data.
- **Documents are data.** Client data is parsed strictly and never changes configuration. Transcripts are user
  input.
- **Citations.** Not touched.
- **Languages.** Code is in English, notices in French and Arabic. No screen is changed.
- **No API key in the repo.** Secrets come from the environment through settings objects. `.env.example` lists
  empty names, and blanks load as unset (G10).
- **Module boundaries.** Voice imports only the inference, language and audit contracts and kernel.
  `lint-imports` is in every unit's gate.

## Interaction surface

- **Inference contract `transcribe` and `speak`:** no consumer outside inference tests.
  - `not_built` is read at `tests/test_runtime.py:113` and `tests/test_contract.py:45`.
  - The default adapter set is read at `tests/test_runtime.py:54`, and `providers_configured` at `:58`.
  - The models count is read at `:115` and in `tests/test_registry.py:16`.
  - All of these are updated in U2a.
  - `tests/test_protection.py:227-230` and `tests/test_guards_wiring.py:977-992` are kept passing by U2b's
    additive branches and unchanged signature.
  - Language's registry test is subset-only.
- **Voice contract:**
  - `app/voice.py:13` and the `MODULES` health route. The status becomes `ok`, which `app/tests/test_api.py:21`
    allows.
  - `app/tests/test_access.py:169` keeps working: no new API route.
- **Events and jobs:** the voice lifespan is unchanged (`app/tests/test_entry_point_events.py:73-107`). No bus
  event and no Celery job.
- **Schema:** none, pinned by `test_voice_owns_no_table`.
- **Settings:**
  - `InferenceSettings` gains two fields, plus a blank-normalising validator entry.
  - `VoiceSettings` is separate.
  - There is no top-level `Settings` field, so `kernel/tests/test_config.py` and the areas of pull requests #114
    and #115 are untouched.
  - Every settings class must load from `.env.example` (G10). That covers processes that do not use voice,
    since `InferenceSettings` is loaded everywhere.
- **Audit:**
  - New actions `voice.consent_granted` and `voice.consent_revoked`, with target `voice_session:<id>`.
  - The audit contract is unchanged, and the dedupe behaviour (`adapters/memory.py:24-31`) is relied on as
    documented.
- **Evaluation:** `app/evaluation/*` is unaffected.
- **Roles:** room access goes through LiveKit tokens. Issuing them is out of scope.
- **Screens:** none. The client protocol is documented in `room.py`.
- **Parallel work (#25):** only the append-only edits listed above.

## Risks and open questions

- **BLOCKING:** none.
- **Open blocker issues:**
  - #9 is open with its code on main. The plan assumes `detect(text, *, level, use_model) -> Detection` and
    `LanguageCode` as at `modules/language/contract.py:20,112`.
  - #12 is open. Nothing is assumed beyond the `Responder` callable defined here.
- **Non-blocking, with the assumption taken:**
  - **Room tokens and a client screen.** Not built. Follow-up: "Voice: room token issuance and client screen".
  - **Transport for confidential audio.** A self-hosted LiveKit is assumed for any level above public. To
    confirm with the decision-maker before Rassed staff use voice.
  - **Azure voice names and derja quality** are `to_confirm`, to be measured by the ops word-error-rate work.
  - **Speech metering.** Speech meter rows carry zero tokens and zero cost. Follow-up: "Inference: meter
    speech by audio seconds and characters".
  - **Packaging.** No Compose voice service and no image with the extra. Follow-up: "Voice: Compose service
    and image with the voice extra" (PLAN S1-12).
  - **Reply levels.** Product responders must declare their reply level; an undeclared level is shown but
    never spoken.
  - **SDK-internal audio queues.** The adapter's reader does nothing but forward each frame to the sink, and
    `discard_buffered_audio` recreates the streams when the gate opens and after each turn. The on-arrival rule
    is therefore enforced at our receive path. What the SDK buffers before our reader sees a frame is outside
    our code: `to_confirm` in the live check.
- **Pre-existing, not fixed here:** `kernel/tests/test_config.py:49-52` is stale on main, and left alone for
  pull requests #114 and #115. The dispatcher's full run should report it by name if it fails.

## Verification

1. **Per-unit gates** as listed. The dispatcher's final gate, from `platform/`:
   `lint-imports && AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
2. **In-process user path:** `pytest app/tests/test_voice_end_to_end.py -rs`.
3. **Live check by a key holder** (13-2), before the issue closes:
   1. `pip install -e ".[voice]"`.
   2. Fill `LIVEKIT_*`, `AZURE_SPEECH_*` and `VOICE_DATA_LEVEL=public` in `.env`.
   3. From `platform/`, run `python -m app.voice_agent start`.
   4. In a LiveKit sandbox room:
      1. Speak before consenting. Expect nothing.
      2. Send `{"consent": true, "notice_version": "v1"}` on `afi.voice.consent`, then say one sentence.
         Expect, in order, `afi.voice.transcript`, `afi.voice.reply`, and the placeholder sentence spoken.
      3. Revoke during the reply. Expect playback to stop.
   5. Confirm that no file appeared, that the logs hold only turn summaries, and that every `to_confirm` shape
      behaved as stated. Note any difference on the issue.
4. **Regression signals:**
   - voice `/health` not `ok`;
   - `not_built` non-empty;
   - free text in `afi.voice` logs;
   - an adapter call while the session level is unset;
   - a consent history that does not end with the gate state.

## Out of scope

- Telephony, the hands-free and briefing features, and the DG voice mode (13-10).
- Word-error-rate measurement and the provider benchmark (13-10).
- Turning on audio retention (13-5).
- Token issuance, a client screen, a Compose voice service, and LiveKit hosting.
- Cohere or local speech engines, and speech metering by duration.
- Product responders (#30, #61, #88, #91) and the agent skeleton (#12).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, read-only. Both reports came back **DO NOT IMPLEMENT** on the same
blocker. The decision-maker ruled A1 to A9 on the findings, and this revision applies them.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.

**Raised and fixed:**

1. **Blocker: queued audio defeats consent and half duplex** (audit and red team; ruling A1).
   - **Was:** the room loop consumed an async iterator of events and awaited consent recording and whole turns,
     so the SDK queued frames that were then judged with the gate already open. Control events waited behind
     that work.
   - **Now:**
     - `RoomPort.attach(RoomSink)`. The adapter calls `on_audio`, `on_data` and `on_participant_left`
       synchronously from its receive path.
     - The sink judges each frame on arrival against `CLOSED`, `RECORDING`, `OPEN`, `TURN` and `ENDED`, and
       never awaits. Work is scheduled, never awaited, inside the sink.
     - Revocation and disconnect close the gate synchronously, reset the segmenter and advance the session
       epoch.
     - Every turn output checks the epoch, again on the loop thread inside the send bridge.
     - The adapter also discards SDK-buffered audio when the gate opens and after each turn.
     - New tests use suspended consent recording and turns: `test_frames_during_consent_recording_never_reach_transcription`,
       `test_frames_during_turn_never_become_an_utterance`, `test_revocation_during_turn_takes_effect_before_next_output`,
       `test_revocation_during_playback_stops_remaining_frames` and `test_control_events_are_not_delayed_by_a_running_turn`.
2. **Renewed consent lost in the audit** (red team; ruling A2).
   - **Was:** a single key per session and notice version, which the audit store deduplicated (memory adapter
     `:24-31`).
   - **Now:**
     - A per-session sequence in the key and a nonce in the details.
     - The gate opens only if the returned entry carries this attempt's nonce, and the sequence did not move
       during recording.
     - Revocations are their own entries.
     - Tests: `test_grant_revoke_grant_history_has_three_entries_ending_with_grant`,
       `test_existing_entry_returned_keeps_gate_closed` and `test_revocation_during_recording_keeps_gate_closed`.
3. **Publish timeout allowed late delivery** (red team; ruling A3).
   - **Was:** `Future.result(timeout)` without cancellation.
   - **Now:**
     - The bridge cancels the timed-out send and waits for the runner's `finally` (`done` event) up to
       `VOICE_CANCEL_GRACE_S`.
     - Only then does it report `PublishFailed`, while the engine still holds its turn lock.
     - An unconfirmed cancellation closes the session.
     - G6 is reworded to "a timed-out send is cancelled before the next turn starts".
     - Tests: `test_timed_out_send_is_cancelled_before_next_turn` and
       `test_unconfirmed_cancellation_closes_the_session`.
4. **Transcription entered the chat builder** (audit and red team; ruling A4). `_builder` now has an explicit
   `transcribe` branch returning an audio builder that never reads `messages`, and only generate, stream and
   decide reach the chat builder. Tests: `test_transcribe_through_service_reaches_speech_adapter` and
   `test_builder_has_transcribe_branch_that_never_reads_messages`.
5. **Blank template values broke startup** (audit and red team; ruling A5).
   - The Azure fields join `InferenceSettings._empty_as_none` (`config.py:112`).
   - `VoiceSettings` drops blank inputs before validation.
   - G10 added.
   - Tests: `test_blank_azure_values_are_unset`, `test_blank_values_are_unset` and the new
     `app/tests/test_env_template.py::test_settings_load_from_env_example`, which loads every settings class
     from a copy of the template.
6. **U2 missed existing assertions** (audit and red team; ruling A6).
   - I re-derived the list from the code. It adds `test_runtime.py:54` and `:58` to `:113`, `:115`,
     `test_registry.py:16` and `test_contract.py:45,50-52`, and records what was checked and is not broken
     (`test_protection.py:227-230`, `test_guards_wiring.py:977-992`, `test_registry.py:80-86`,
     `test_service.py:458`).
   - The Harness limitation (`test_service.py:66-80`) is handled with a local `speech_runtime` helper in
     `test_speech_service.py`. The not-built contract test is deleted rather than rewritten on the Harness.
   - U2 is split along the registry and runtime against call-path seam: U2a then U2b, with a dependency edge.
     That keeps each under about 15 files read.
7. **Worker credentials did not reach the worker** (audit; ruling A7). `main()` passes `ws_url`, `api_key` and
   `api_secret` from `VoiceSettings` explicitly to `WorkerOptions`, and exits 2 naming only the missing variable
   names. Test: `test_worker_gets_settings_credentials_and_logs_none`, which uses fake modules, a cleared
   environment and caplog plus capsys.
8. **U6's gate was the full suite, so it depended on U5 in the same wave** (audit; ruling A8). Every unit's gate
   is now its own tests plus `lint-imports`, and the full run belongs to the dispatcher after wave 4. U6 now sits
   in wave 4 and declares no dependency on U5.

**Raised and rejected or accepted as is:**

- **Unit sizes over the five-file guideline** (audit, minor). Accepted by ruling A9 for U1, U3, U4 and U6: their
  files are new and belong together. U2, the one flagged as too large, was split.

**Could not be checked by either reviewer:** live LiveKit and Azure behaviour, SDK-internal buffering, speech
quality and client rendering. These are left to the key holder's live check (13-2), with the residual SDK
buffering risk named under Risks.
