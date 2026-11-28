# Voice engine: LiveKit agent, speech-to-text and text-to-speech adapters

- **Issue:** #13 (kata `92sx`)
- **Status:** Draft, final after audit round 2 and the decision-maker's rulings R1 to R6. Not re-audited; see
  the Design review.
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/inference`, `platform/modules/voice`, `platform/app` (the voice entry
  point), `platform/kernel/config.py` (two appended fields and one validator field list),
  `platform/pyproject.toml` (one optional extra), `.env.example`, `README.md`
- **Plan item:** D1-11 (phase 1, wave 1)
- **Base:** `origin/main` at `dff4645`
- **Branch / worktree:** `issue-13-voice-engine-livekit-speech` in
  `/home/godsliker/AFI-wt/issue-13-voice-engine-livekit-speech`
- **Date:** 2026-11-28
- **Pull request wording:** "Part of #13". Ruling 13-2 requires someone holding the keys to run one spoken
  sentence end to end before the issue closes.

## Context

`docs/PLAN.md:124` (D1-11) asks for a LiveKit agent in the `voice` process, with:

- transcription per language;
- Azure voices;
- the recognised text shown before processing;
- consent;
- no audio kept.

The issue's `Done when` is "a spoken sentence is transcribed, answered and spoken back through the engine".
Today the `voice` module is a stub, and the inference contract declares `transcribe` and `speak` without
building them.

Three sets of rulings bind this plan.

**Scope rulings 13-1 to 13-10** (issue comment of 28 Nov):

- **13-1:** build on the language contract as it stands on main.
- **13-2:** no live services here. Provider shapes are `to_confirm` assumptions, tested with fakes.
- **13-3:** speech goes through inference by task name, with the level gate on audio. Unlabelled audio is
  confidential.
- **13-4:** consent first.
- **13-5:** nothing kept.
- **13-6:** the transcript is published before the answer step.
- **13-7:** the responder comes from outside, and the engine writes no number.
- **13-8:** the reply language comes from detection, with a text fallback.
- **13-9:** no audio file is committed.
- **13-10:** telephony, the product voice features and word-error-rate measurement are out of scope.

**Audit rulings A1 to A9** (round 1):

- **A1:** each frame is judged synchronously when it arrives.
- **A2:** superseded by R1 and R2.
- **A3:** a timed-out send is cancelled, and the cancellation confirmed, before the next turn.
- **A4:** transcription has its own builder branch.
- **A5:** a blank setting means "not set".
- **A6:** U2 owns every inference assertion it breaks.
- **A7:** worker credentials are passed explicitly from settings.
- **A8:** each unit's gate runs only that unit's tests.
- **A9:** the unit sizes are accepted.

**Final rulings R1 to R6** (round 2):

- **R1:** a session has at most one grant and at most one revocation, and `ENDED` is terminal.
- **R2:** consent history order.
- **R3:** ending a session closes the transport.
- **R4:** audio rates.
- **R5:** plain defects.
- **R6:** U2a's size is accepted.

The outcome is an engine whose every guarantee is pinned by a test that runs in CI without a network. Behind it
sit a thin LiveKit adapter and a thin Azure adapter, which only a key holder can exercise live.

The repository is public: this plan describes audio and text by their shape only.

## Current state

**Voice module and entry point (stubs)**

- `platform/modules/voice/contract.py`:
  - `:7-8`: `SCHEMA = None`, `PLANNED = ['transcribe', 'synthesize']`.
  - `:11-14`: `Transcript(text, language: str, duration_s)`.
  - `:17-26`: `transcribe` and `synthesize` delegate to the service.
  - `:29-30`: `stub_health`.
- `platform/modules/voice/service.py:4-13` raises `NotImplementedError`.
- `platform/modules/voice/migrations/voice_0001_schema.py:13-14` creates the empty `voice` schema only.
- `platform/modules/voice/tests/test_contract.py` asserts the stub status, `planned`, and `NotImplementedError`.
- `platform/app/voice.py`:
  - `:1-5`: docstring "Will host the telephony / WebSocket audio loop".
  - `:15-18`: lifespan `with connected("voice", consume=True)`.
  - `:24-26`: `GET /health`.
- There is no LiveKit code and no WebSocket route anywhere in the repository.
- `platform/app/tests/test_entry_points.py:7-9` asserts the voice health status is `stub`.
- `platform/app/tests/test_entry_point_events.py:12,73-107` parametrizes over `[api_app, voice_app]`.
- The only importers of `modules.voice` are `app/voice.py:13`, its own tests, and the `MODULES` health route in
  `app/api.py`.
- `docker-compose.yml` has no voice service.

**Inference: the speech types exist, the engine does not**

- `platform/modules/inference/contract.py`:
  - `:13-15`: "a transcription call is governed by the level its caller declares and the model's clearance
    (unlabelled audio is confidential and therefore blocked at every external engine)".
  - `:38`: `Operation` admits `transcribe` and `speak`.
  - `:41`: `Provider` admits `azure`.
  - `:45-46`: `LOCAL_PROVIDERS = {"ollama","fake"}`, `EXTERNAL_MAX_CLEARANCE = "internal"`.
  - `:155-164`: `TranscribeRequest`.
  - `:167-175`: `SpeakRequest`. `data_level()` treats `None` as confidential.
  - `:245`: `Transcription`.
  - `:250`: `Speech`.
  - `:358` and `:370`: sync `transcribe` and `speak`.
- `platform/modules/inference/service.py`:
  - `:59-60` and `:554-559`: `transcribe` and `speak` raise `NotImplementedError`.
  - `:158`: `_make_result` falls through to `EmbedResult`.
  - `:167-171`: `_adapter(rt, model)` looks the adapter up by provider.
  - `:225-239`: `_outbound`.
  - `:311-312`: `_builder` sends everything except embed to the chat builder, which reads `request.messages`.
  - `:326-333`: `_begin` always calls `_builder`, so a `TranscribeRequest` raises `AttributeError` there.
  - `:357-405`: `_serve`.
- `platform/modules/inference/protection.py`:
  - `:248-255`: `request_sources`.
  - `:259-270`: `Built`.
  - `:332-336`: `CallProtection.__init__` keeps `self._spec`, `self._gate_level`, `self._guards` and
    `self._runner`, and calls `request_sources`.
  - `:523-540`: `record_send` is fail-closed and runs through `self._run(work, budget.deadline)`.
- `platform/modules/guards/contract.py:182-194`: `EgressRecord.payload_digest` is 64 hex characters.
- `gate.py` (~:46) is pure and refuses with `PolicyBlocked`.
- `locality.py` (~:97): a non-local provider is capped at `internal`, while `fake` keeps its declared clearance.
- `platform/modules/inference/runtime.py`:
  - `:28`: `NOT_BUILT`.
  - `:60`: `base_urls`.
  - `:62-72`: in `build_runtime`, the default adapters are built from `inf = settings.inference` and `http`.
  - `:164-187`: `describe(rt)` binds **`s = rt.settings`**; there is no `inf` there. `local_destinations`
    iterates over `("ollama",)`. `providers_configured` is built from `rt.base_urls`, `s` and `rt.adapters`.
- `platform/modules/inference/registry.py`:
  - `:30`: `DEFAULT_ADAPTER_PROVIDERS`.
  - `:130-131`: `list_models` sorts by id.
- `platform/modules/inference/adapters/http_client.py`:
  - `:176-246`: `_Response`, with `.status` and `.read(max_bytes)`.
  - `:264`: `GuardedHttpClient`.
  - `:280`: `post(url, headers, body, budget, *, require_local)`.
  - `:316-323`: the query string is kept.
- `platform/modules/inference/adapters/openai_compat.py:53`: a module-level `_status_error(status)`.
- `adapters/base.py` (~:112) and `adapters/fake.py` (~:42) have no speech methods.
- `platform/kernel/config.py`:
  - `:65-66`: `_blank_as_none`.
  - `:112-115`: `_empty_as_none`, which covers four fields only.
  - `:98-110`: live bounds.
- **Existing inference assertions the change breaks**, re-derived from the code:
  - `tests/test_runtime.py:54`, `:58`, `:113` and `:115`;
  - `tests/test_registry.py:16`;
  - `tests/test_contract.py:45` and `:50-52`.
- **Checked and not broken:**
  - `tests/test_protection.py:227-230`;
  - `tests/test_guards_wiring.py:977-992`;
  - `tests/test_registry.py:80-86`;
  - `tests/test_service.py:458`;
  - `tests/test_cache.py:33-34`;
  - `modules/language/tests/test_registry_tasks.py`.
- `tests/test_service.py:66-80`: the `Harness` hard-codes non-speech tasks.

**Language (the #9 code on main)**

- `platform/modules/language/contract.py:112`: sync `detect(text, *, level=None, use_model=True) -> Detection`.
- `platform/modules/language/contract.py:20`: `LanguageCode`.
- `platform/modules/language/inference_port.py:5`: `level=None` counts as confidential.

**Audit, levels, logging, tests**

- `platform/modules/audit/contract.py`:
  - `:26`: `ActorKind = Literal["user","agent","api_client","system"]`.
  - `:58-71`: `AuditEvent`.
  - `:190`: `record`.
  - `:202`: `list_events(target=None, *, module=None, limit=100)`, most recent first.
- Audit stores:
  - `platform/modules/audit/adapters/memory.py:24-31`: a repeated `dedupe_key` returns the existing entry.
  - `platform/modules/audit/adapters/memory.py:41`: history comes back in reverse append order.
  - `platform/modules/audit/adapters/sql.py:91`: also ordered by insertion identity.
- `platform/kernel/data_levels.py`:
  - `DataLevel`, `DATA_LEVELS`, `effective_level`.
  - `highest_level(levels)`: the stricter level, with `None` treated as confidential.
- Shared kernel and test infrastructure:
  - `platform/kernel/telemetry.py:10-17`: `get_logger`.
  - `platform/kernel/health.py:9-17`: `ModuleHealth`.
  - The skip gate: `platform/kernel/pytest_skip_gate.py`, loaded at `platform/conftest.py:15`.
- `platform/pyproject.toml`:
  - `:14`: `pydantic-settings>=2.3`.
  - `:32-33`: the only extra is `dev`.
  - `:59-81`: the import-linter configuration.
- `platform/kernel/tests/test_config.py:47-52` is stale on this base, in the area of open pull requests #114
  and #115. **No unit touches it.**
- `platform/modules/guards/tests/test_leaks.py:225-245`: the caplog pattern.

**What does not exist**

- Speech registry entries, speech adapter methods, the Azure adapter and its settings, an audio egress record.
- A voice engine, consent, a retention setting, a voice map, audio helpers, voice-activity detection, a
  responder abstraction, a room loop.
- LiveKit code or the LiveKit dependency.
- Async test support, an audio generator, an importable inference test fake.

## Approach

### Inference side

Speech becomes two inference tasks served by `_serve`:

- `voice.transcribe` on `azure.stt`;
- `voice.speak` on `azure.tts`.

Both models have clearance internal, are marked `to_confirm`, and have no fallback.

How each operation is handled:

- **Transcription** has its own builder branch, which never touches `messages`, and skips the text preflight. A
  send to a non-local engine writes a digest-only egress record first, and the call fails closed if that write
  fails.
- **Speak text** goes through the existing text path: screening, scan, egress record.
- **Caching:** neither operation is ever cached.
- **The Azure adapter** (`AzureSpeechAdapter`) speaks the documented Azure REST shapes over `GuardedHttpClient`.
  It declares the sample rate read from the WAV's own header. It refuses any rate or format outside the
  documented shapes before sending.

### Voice side

Three layers.

1. **A synchronous engine** (`service.py`) owns sessions, consent and one turn (`handle_utterance`).
   - **Consent phases:** `awaiting` → `recording` → `granted` → `ended`. There is one grant attempt per
     session, and `ended` is terminal.
   - **Before every turn output,** the engine checks that the phase is still `granted`. Otherwise the turn stops
     with outcome `cancelled`. The outputs are the transcript publish, the responder call, the reply publish,
     and each audio frame.
2. **A room loop** (`room.py`) is a synchronous sink: `on_audio`, `on_data`, `on_participant_left`.
   - The transport adapter calls it from its receive path.
   - The sink judges each frame on arrival against the room state: `AWAITING`, `RECORDING`, `OPEN`, `TURN` or
     `ENDED`.
   - It schedules work and never waits on it.
   - It ends the session at once on revocation, disconnect, an unconfirmed cancellation or a fatal error.
     Ending means: the engine phase becomes `ended`, pending deliveries are cancelled, and the transport is
     closed.
3. **A thin LiveKit adapter** implements `RoomPort` with the rtc SDK. It is imported lazily, is marked
   `to_confirm`, and is untested in CI.

### One turn

Each step runs only if the one before it succeeded.

1. Check the phase, the bounds and the audio rate.
2. Build an in-memory WAV.
3. Call `inference.transcribe(...)` at the session level.
4. Call `language.detect(text, level=session level)`.
5. **Publish the transcript.**
6. Call the responder, under a timeout.
7. Pick the voice for the detected language. If none is configured, send a text reply with a plain notice.
8. Call `inference.speak(...)` at `highest_level([session level, reply level])`.
9. Publish the reply text, then play the audio frame by frame.
10. Log one line containing no text.

### Entry point

`app/voice_agent.py` starts the livekit-agents worker. It passes the URL, key and secret explicitly from
`VoiceSettings`.

### Rejected alternatives

| Alternative | Why it was rejected |
| --- | --- |
| livekit-agents STT/TTS plugins | They bypass inference (13-3). |
| A WebSocket route | It needs its own identity guard, and D1-11 names LiveKit. |
| Azure multipart language identification | `detect` decides the language (13-8). |
| An async-iterator room port | Frames would be judged late (A1). |
| Renewable consent within a session | Every blocker in both audit rounds came from that path (R1). |
| Resampling | Out of this issue (R4). |
| `livekit-agents` in the main dependencies | It would weigh on every image and on CI. |

### Guarantees

Each guarantee is an enforceable rule, followed by the named tests that fail when it is broken.

**G1 Consent gate on arrival, single grant, terminal end (A1, R1).**

- **Judged on arrival.** Each audio frame is judged inside `RoomSession.on_audio`, synchronously, at delivery. It
  is discarded there unless three conditions hold: the state is `OPEN`, the frame comes from the bound
  participant, and its rate is the segmenter's rate. A frame is never buffered or queued for a later decision.
- **One attempt.** A session has one consent attempt.
  - A second consent message while one is being recorded is ignored, not restarted.
  - A consent message in any state other than `AWAITING` is refused.
- **Opening.** A grant completion opens the gate (`OPEN`) only if two things hold: the state is still `RECORDING`
  for that same single attempt, and the engine returned a newly appended entry.
- **Ending.** These all move the state to `ENDED` synchronously: revocation, disconnect, a failed consent
  record, an unconfirmed send cancellation, a fatal error.
- **No way back.** No completion callback of any kind can move the state out of `ENDED`: not a grant
  completion, not a turn completion, not a revocation-audit completion.
- **Frames in `ENDED`** are discarded on arrival, including while an old turn is still unwinding.
- **Direct callers.** `handle_utterance` refuses any phase other than `granted`, before any inference call.

Tests:

- `modules/voice/tests/test_room.py::test_frames_during_consent_recording_never_reach_transcription`
- `modules/voice/tests/test_room.py::test_frames_before_consent_are_discarded`
- `modules/voice/tests/test_room.py::test_frames_during_turn_never_become_an_utterance`
- `modules/voice/tests/test_room.py::test_second_consent_while_recording_is_ignored`
- `modules/voice/tests/test_room.py::test_no_completion_moves_session_out_of_ended`
- `modules/voice/tests/test_room.py::test_frames_in_ended_discarded_while_old_turn_unwinds`
- `modules/voice/tests/test_room.py::test_consent_after_end_is_refused`
- `modules/voice/tests/test_room.py::test_revocation_during_turn_takes_effect_before_next_output`
- `modules/voice/tests/test_room.py::test_control_events_are_not_delayed_by_a_running_turn`
- `modules/voice/tests/test_consent.py::test_no_audio_reaches_inference_before_consent`
- `modules/voice/tests/test_consent.py::test_second_grant_on_a_session_is_refused`
- `modules/voice/tests/test_consent.py::test_grant_completing_after_end_does_not_open`

**G2 Consent history (R2).**

- A session's history in the audit store is exactly one of: nothing; one `voice.consent_granted`; or one
  `voice.consent_granted` followed by one `voice.consent_revoked`, in that store order.
- The revocation entry is written only after the grant write has resolved, whether it succeeded or failed. It
  is written only if the grant entry was appended.
- The gate closes immediately and never waits for either write.
- The gate opens only if `audit.record` returned the entry this attempt appended, recognised by its nonce.

Tests:

- `modules/voice/tests/test_consent.py::test_delayed_grant_then_immediate_revocation_history_order` (on the real
  memory audit store)
- `modules/voice/tests/test_consent.py::test_failed_grant_then_revocation_leaves_no_history`
- `modules/voice/tests/test_consent.py::test_existing_entry_returned_keeps_gate_closed`
- `modules/voice/tests/test_consent.py::test_revocation_before_any_consent_leaves_no_history`

**G3 Nothing kept.**

- No audio, transcript or reply text is written to a file, a database row, the cache or a log, either by voice
  or by the inference speech path.
- The session holds no audio or text after a turn.
- `VOICE_KEEP_AUDIO` refuses `true`.
- The only durable writes are: audit consent entries (no text), meter rows (no payload), and egress records
  (a digest).

Tests:

- `modules/voice/tests/test_guarantees.py::test_turn_writes_no_file`
- `modules/voice/tests/test_guarantees.py::test_session_holds_no_audio_or_text_after_turn`
- `modules/voice/tests/test_guarantees.py::test_audit_records_hold_no_transcript`
- `modules/voice/tests/test_contract.py::test_voice_owns_no_table`
- `modules/voice/tests/test_settings.py::test_keep_audio_cannot_be_enabled`
- `modules/inference/tests/test_speech_service.py::test_speech_never_touches_cache`
- `modules/inference/tests/test_speech_service.py::test_speech_logs_and_meter_hold_no_text`

**G4 Transcript first.**

- The responder is called only after `Publisher.publish_transcript` returned without raising. In the room, that
  means the send coroutine has completed.
- If publishing fails or is cancelled, the responder is never called.

Tests:

- `modules/voice/tests/test_engine.py::test_transcript_published_before_responder_called`
- `modules/voice/tests/test_engine.py::test_publish_failure_stops_the_turn`
- `modules/voice/tests/test_room.py::test_transcript_sent_before_responder_runs`

**G5 Level gate on audio.**

- The session level comes only from `VOICE_DATA_LEVEL`. Blank or unset means confidential.
- The speak level is `highest_level([session level, reply level])`. An undeclared reply level counts as
  confidential.
- Inference refuses a call above the provider's effective clearance before any byte is sent.
- Every non-local audio send writes its egress record first, and sends nothing if that write fails.

Tests:

- `modules/inference/tests/test_speech_service.py::test_unlabelled_audio_never_reaches_external_engine`
- `modules/inference/tests/test_speech_service.py::test_speech_level_boundaries`
- `modules/inference/tests/test_speech_service.py::test_external_audio_send_writes_egress_record_first`
- `modules/inference/tests/test_speech_service.py::test_egress_record_failure_sends_no_audio`
- `modules/voice/tests/test_engine.py::test_speak_level_is_stricter_of_session_and_reply`
- `modules/voice/tests/test_room.py::test_client_data_cannot_raise_level`

**G6 Time bounds, cancelled sends, closed transport (A3, R3).**

- **Utterance length.** At most `VOICE_MAX_UTTERANCE_S`. The segmenter cuts at exactly that length, and the
  engine refuses a longer clip before inference.
- **Speech calls** are bounded by the inference `live` policy.
- **The responder** is abandoned after `VOICE_RESPONDER_TIMEOUT_S`.
- **Timed-out sends.** A timed-out send is cancelled before the next turn starts.
  - The engine reports the failure, and keeps holding its turn lock, only once the cancellation is confirmed,
    meaning the send coroutine has exited.
  - If the cancellation is not confirmed within `VOICE_CANCEL_GRACE_S`, the session ends and the transport is
    closed.
- **A closed transport delivers nothing.**
  - `RoomPort.close()` makes the port refuse every later send and frame at once, before it disconnects.
  - The room calls it whenever a session ends.
  - Revocation also cancels every pending delivery of the running turn.

Tests:

- `modules/voice/tests/test_audio.py::test_segmenter_cuts_at_max_utterance`
- `modules/voice/tests/test_engine.py::test_too_long_clip_refused_before_inference`
- `modules/voice/tests/test_engine.py::test_responder_timeout_ends_turn`
- `modules/voice/tests/test_room.py::test_timed_out_send_is_cancelled_before_next_turn`
- `modules/voice/tests/test_room.py::test_unconfirmed_cancellation_closes_transport_and_nothing_is_delivered`:
  the send swallows the cancellation and tries to deliver after the close.
- `modules/voice/tests/test_room.py::test_revocation_cancels_pending_delivery_and_closes_transport`
- `modules/voice/tests/test_room.py::test_every_session_end_closes_the_transport`
- `modules/inference/tests/test_speech_service.py::test_speech_uses_live_policy_bounds`

**G7 What a log may contain.**

- **Allowed:** the opaque session id, the outcome, an end reason, a language code, durations, byte and frame
  counts, and exception class names.
- **Never:** text, audio, participant identity, the actor, or a credential.

Tests:

- `modules/voice/tests/test_guarantees.py::test_turn_logs_no_text_or_audio`
- `app/tests/test_voice_agent.py::test_worker_gets_settings_credentials_and_logs_none`

**G8 The engine never writes a number.**

- The reply is the responder's text, verbatim.
- Notices contain no digit, Latin or Arabic-Indic.

Tests:

- `modules/voice/tests/test_engine.py::test_reply_spoken_verbatim`
- `modules/voice/tests/test_contract.py::test_notices_contain_no_digits`

**G9 Language.**

- The reply is spoken in the voice configured for the detected language.
- If no voice is configured, or no language was detected, the reply is text with notice `no_voice_for_language`.

Tests:

- `modules/voice/tests/test_engine.py::test_reply_spoken_in_detected_language`
- `modules/voice/tests/test_engine.py::test_language_without_voice_falls_back_to_text`

**G10 Blank settings mean "not set" (A5).**

- An empty value for any new setting is treated as unset.
- Every settings class loads from an unmodified copy of `.env.example`.

Tests:

- `modules/inference/tests/test_speech_settings.py::test_blank_azure_values_are_unset`
- `modules/voice/tests/test_settings.py::test_blank_values_are_unset`
- `app/tests/test_env_template.py::test_settings_load_from_env_example`

**G11 The declared audio format is the clip's own (R4).**

- The sample rate declared to the speech provider is read from the WAV being sent, never a constant.
- A rate or format outside the provider's documented shapes is refused before any send: the voice engine
  returns outcome `unsupported_audio` with a plain notice, and the Azure adapter raises
  `ProviderError("client")`.
- The accepted rates are `{8000, 16000}` (`to_confirm`). There is no resampling.

Tests:

- `modules/voice/tests/test_engine.py::test_clip_rate_boundaries`: 8000 and 16000 are accepted; 24000 and 48000
  are refused before inference.
- `modules/inference/tests/test_azure_speech.py::test_transcribe_declares_the_wav_rate`: 8000 and 16000.
- `modules/inference/tests/test_azure_speech.py::test_transcribe_refuses_unaccepted_rate_or_format_without_sending`

## Work units

Shared rules for every unit:

- **Environment.** Run from `platform/`, using the environment the dispatching session provides. Install
  nothing and start no service.
- **Language and markers.** Code is in English, notices in French and Arabic. No issue number appears in code.
  Every provider-shape assumption carries `to_confirm`.
- **Tests.**
  - No skip and no network.
  - Waiting is only ever for a condition, through a bounded polling helper (5 s maximum, 10 ms steps). Never
    assert elapsed time.
  - Async code is tested with `asyncio.run(...)` inside sync tests.
- **Cross-module calls.** Voice calls other modules only through module attributes, for example
  `from modules.inference import contract as inference`. The same applies to `language` and `audit`.
- **Gates.** Each unit's gate is its own tests plus `lint-imports`. The full suite with skips forbidden is the
  dispatcher's, after the last wave (A8).
- **Snippets.** The code snippets in this plan were re-read against their target files (R5). If a name in a
  snippet does not exist where the snippet places it, the implementer uses the name that does exist and reports
  it.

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
  1. **`base.py`**: append four call and reply models, with payload fields marked `Field(repr=False)`:
     - `TranscribeCall(model_name, audio: bytes, mime_type, language: str|None, priority, require_local)`
     - `TranscribeReply(text, language: str|None, audio_ms: int = 0)`
     - `SpeakCall(model_name, text, language: str, voice: str|None, priority, require_local)`
     - `SpeakReply(audio: bytes, mime_type)`

     Add a separate `SpeechAdapter(Protocol)` with `transcribe(call, budget)`, `speak(call, budget)` and
     `close()`.
  2. **`fake.py`**: `FakeAdapter` gains `transcribe` and `speak`, driven by the same per-`model_name` script and
     recorded in `self.calls`.
     - `transcribe`: `reply:<text>` returns that text. `ok`, or no script, returns `"fake transcript"`.
       `fail:<kind>` raises `ProviderError(kind)`.
     - `speak`: returns an in-memory WAV (stdlib `wave`, 16 kHz, 16-bit, mono, 100 ms of zeros, `"audio/wav"`),
       or raises on `fail:`.
     - No socket and no file.
  3. **`azure_speech.py`**: `AzureSpeechAdapter(region: str|None, http, api_key: SecretStr|None)`. Every
     documented shape carries `to_confirm`.
     - **Checks before any send:**
       - A missing region or key raises `ProviderError("not_configured")`.
       - The region must match `^[a-z0-9]{2,32}$`.
       - **transcribe:** `mime_type` must be `"audio/wav"`. The WAV is parsed with stdlib `wave` from
         `io.BytesIO` and must be mono, 16-bit, and at a rate in `AZURE_STT_RATES = frozenset({8000, 16000})`
         (`to_confirm`). The locale must match `^[a-z]{2,3}-[A-Z]{2}$`. Anything else raises
         `ProviderError("client")`.
       - **speak:** the voice must match `^[a-z]{2,3}-[A-Z]{2}-[A-Za-z]+Neural$`, otherwise
         `ProviderError("client")`.
     - **transcribe request:**
       - `POST https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1?language={locale}&format=simple`
       - Headers:
         - `Ocp-Apim-Subscription-Key`
         - `Content-Type: audio/wav; codecs=audio/pcm; samplerate={rate read from the WAV header}`
         - `Accept: application/json`
       - The body is the WAV.
     - **transcribe response:**
       - `RecognitionStatus == "Success"` returns `DisplayText`, and `Duration` gives `audio_ms`.
       - `NoMatch`, `InitialSilenceTimeout` and `BabbleTimeout` return `""`.
       - Anything else, or invalid JSON, raises `ProviderError("invalid_response")`.
     - **speak request:**
       - `POST https://{region}.tts.speech.microsoft.com/cognitiveservices/v1`
       - Headers: the key, `Content-Type: application/ssml+xml`,
         `X-Microsoft-OutputFormat: riff-16khz-16bit-mono-pcm`, `User-Agent: afi-platform`.
       - Body: SSML `<speak version='1.0' xml:lang='{locale}'><voice name='{voice}'>{escaped}</voice></speak>`,
         with the text escaped by `xml.sax.saxutils.escape`.
       - The response must start with `b"RIFF"`, otherwise `invalid_response`.
     - **Statuses.** A non-2xx status goes through `openai_compat._status_error(status)` (`openai_compat.py:53`).
     - **Hygiene.** Never log. Never put the payload or the key in an exception. Read through
       `_Response.read(max_bytes)` (`http_client.py:237`).
  4. **`kernel/config.py`**, inside `InferenceSettings` only:
     - append
       `azure_speech_region: str | None = Field(None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_REGION", "AZURE_SPEECH_REGION"), pattern=r"^[a-z0-9]{2,32}$")`;
     - append
       `azure_speech_key: SecretStr | None = Field(None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_KEY", "AZURE_SPEECH_KEY"))`;
     - add both names to the field list of `_empty_as_none` at `:112`.

     Nothing else changes. In particular, no new field on `Settings`.
- **Tests.** The client is a recording double whose `post(...)` returns an object with `.status` and
  `.read(max_bytes)`, shaped like `_Response`.
  - `test_azure_speech.py`:
    - `test_transcribe_builds_documented_request`
    - `test_transcribe_declares_the_wav_rate`, parametrized over 8000 and 16000.
    - `test_transcribe_refuses_unaccepted_rate_or_format_without_sending`: 24000 Hz, stereo, 8-bit, `audio/ogg`,
      and non-RIFF input.
    - `test_transcribe_success_returns_display_text`
    - `test_transcribe_no_match_returns_empty_text`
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
    - `test_blank_azure_values_are_unset`
    - `test_azure_region_pattern_boundaries`
    - `test_azure_key_is_secret`
    - `test_unprefixed_env_aliases`
- **Done when:**
  `cd platform && pytest modules/inference/tests/test_azure_speech.py modules/inference/tests/test_fake_speech.py modules/inference/tests/test_speech_settings.py modules/inference/tests/test_settings.py modules/inference/tests/test_fake_adapter.py -rs && lint-imports`
  passes.

### U2a: Inference speech registry and runtime wiring, with every baseline assertion they break

- **Module:** `platform/modules/inference`. Its seven files are accepted by R6.
- **Depends on:** U1.
- **Files (exhaustive):**
  - `platform/modules/inference/registry.py`
  - `platform/modules/inference/registry.yaml`
  - `platform/modules/inference/runtime.py`
  - `platform/modules/inference/README.md`
  - `platform/modules/inference/tests/test_registry.py`
  - `platform/modules/inference/tests/test_runtime.py`
  - `platform/modules/inference/tests/test_contract.py`
- **Change:**
  1. **`registry.yaml`**: append these models and tasks.
     - Models:
       - `{id: azure.stt, provider: azure, name: short-audio-v1, clearance: internal, operations: [transcribe], enabled: true, to_confirm: true}`
       - `{id: azure.tts, provider: azure, name: neural-tts-v1, clearance: internal, operations: [speak], enabled: true, to_confirm: true}`
     - Tasks:
       - `{task: voice.transcribe, operation: transcribe, priority: live, model: azure.stt, fallbacks: []}`
       - `{task: voice.speak, operation: speak, priority: live, model: azure.tts, fallbacks: []}`
  2. **`registry.py`**: add `"azure"` to `DEFAULT_ADAPTER_PROVIDERS`.
  3. **`runtime.py`**:
     - In `build_runtime`, inside the `adapters is None` branch where `inf` and `http` are bound (`:62-72`), add
       `adapters["azure"] = AzureSpeechAdapter(inf.azure_speech_region, http, inf.azure_speech_key)`.
     - Add `"azure": None` to `base_urls` (`:60`).
     - Set `NOT_BUILT = []`.
     - In `describe(rt)`, where the settings are bound as `s = rt.settings`, add
       `"azure": bool(s.azure_speech_region and s.azure_speech_key and s.azure_speech_key.get_secret_value().strip())`
       to `providers_configured`.
     - Leave `local_destinations` unchanged.
  4. **`README.md`** (inference): replace the two speech sentences at `:10` and `:218` with one French sentence.
     It says speech goes through `voice.transcribe` and `voice.speak` on Azure (`to_confirm`), that audio is
     governed by its declared level, and that it is never cached.
  5. **Broken assertions.** Update each assertion these edits break. The implementer re-runs the edited files,
     fixes any further break they reveal, and reports it by name.
     - `test_runtime.py:54`: `{"lunaroute", "ollama", "azure"}`.
     - `test_runtime.py:58`: add `"azure": False`, plus a new test, `test_azure_configured_needs_region_and_key`.
     - `test_runtime.py:113`: `not_built == []`.
     - `test_runtime.py:115`: `models == 6`.
     - `test_registry.py:16`:
       `["azure.stt", "azure.tts", "lunaroute.chat", "lunaroute.embed", "ollama.bge-m3", "ollama.chat"]`. Add the
       two speech tasks to the subset check at `:17`.
     - `test_contract.py:45`: `not_built == []`.
     - `test_contract.py:50-52`: delete.
- **Tests:** the edited assertions above, plus `test_runtime.py::test_azure_configured_needs_region_and_key`.
- **Done when:**
  `cd platform && pytest modules/inference/tests/test_registry.py modules/inference/tests/test_runtime.py modules/inference/tests/test_contract.py modules/inference/tests/test_cache.py -rs && lint-imports`
  passes.

### U2b: Inference speech call path

- **Module:** `platform/modules/inference`.
- **Depends on:** U1 and U2a.
- **Files (exhaustive):**
  - `platform/modules/inference/service.py`
  - `platform/modules/inference/protection.py`
  - `platform/modules/inference/tests/test_speech_service.py` (new)
- **Change:**
  1. **`protection.py`**:
     - In `request_sources`, ahead of the existing branches:
       - `isinstance(request, TranscribeRequest)` returns `()`;
       - `isinstance(request, SpeakRequest)` returns `(request.text,)`.
     - Add `CallProtection.record_audio_send(entry, request, budget) -> None`, mirroring `record_send`. It runs
       through `self._run(work, budget.deadline)` and fails closed.
       - The canonical string is
         `json.dumps({"kind": "audio", "mime_type": request.mime_type, "bytes": len(request.audio), "sha256": hashlib.sha256(request.audio).hexdigest()}, sort_keys=True)`.
       - It writes
         `EgressRecord(at=now, task=self._spec.task, provider=entry.provider, model=entry.id, level=self._gate_level, mapping_id=None, findings=[], blocked=False, replaced=0, payload_digest=self._guards.digest(canonical))`.
  2. **`service.py`**:
     - **`_builder(request, operation)`.** The signature is unchanged. The branches become:
       - `"transcribe"` → `_audio_builder()`, which returns `Built(outbound=[], wire=())` and never reads
         `messages`;
       - `"speak"` → `_speak_builder()`, which returns `Built(outbound=[sources[0]], wire=(sources[0],))`;
       - `"embed"` → the embed builder, as before;
       - anything else → the chat builder.
     - **`_begin`.** For `"transcribe"`, set `pre = None` instead of calling `protection.preflight`.
     - **`_serve`.** Compute a cache key only when `operation not in ("transcribe", "speak")`.
     - **`_transcribe_attempt`.**
       - If `is_local_destination(rt, model)`, set `require_local = gated.require_local or model.provider != "fake"`.
       - Otherwise, call `protection.record_audio_send(model, request, budget)` first, then set
         `require_local = gated.require_local`.
       - Then call
         `_adapter(rt, model).transcribe(TranscribeCall.model_construct(model_name=model.name, audio=request.audio, mime_type=request.mime_type, language=request.language, priority=spec.priority, require_local=require_local), budget)`
         and return `_Done({"text": reply.text, "language": reply.language}, 0, 0)`.
     - **`_speak_attempt`.**
       - `out = _outbound(rt, protection, gated, request, model, budget, build)`.
       - Then
         `reply = _adapter(rt, model).speak(SpeakCall.model_construct(model_name=model.name, text=out.outbound[0], language=request.language, voice=request.voice, priority=spec.priority, require_local=out.require_local), budget)`.
       - Return `_Done({"audio": reply.audio, "mime_type": reply.mime_type}, 0, 0)`.
     - **Wiring.** Register both attempts in `_ATTEMPTS`. `transcribe` and `speak` call
       `_serve(request, "transcribe")` and `_serve(request, "speak")`. `_make_result` gets explicit
       `transcribe` and `speak` branches, and raises `ValueError` on an unknown operation.
- **Tests** (`test_speech_service.py`). They use a local helper,
  `speech_runtime(tmp_path, *, script=None, guards=None, cache=None)`, not the `Harness`:
  1. Write a registry with `tests/helpers.py::write_registry`, using inline `provider: azure` models and the
     `voice.*` tasks.
  2. Build
     `Settings(_env_file=None, inference=InferenceSettings(_env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False))`.
  3. Call
     `build_runtime(settings, adapters={"azure": FakeAdapter(script)}, guards=guards or MemoryGuards(), cache=cache, meter=AsyncMeter(MemorySink(), flush_interval_s=0.05))`.
  4. Run under `use_runtime`, then `shutdown`.

  The tests:
  - `test_transcribe_through_service_reaches_speech_adapter`
  - `test_builder_has_transcribe_branch_that_never_reads_messages`
  - `test_transcribe_returns_transcription`
  - `test_speak_returns_speech`
  - `test_unlabelled_audio_never_reaches_external_engine`
  - `test_speech_level_boundaries` (four levels × two operations)
  - `test_external_audio_send_writes_egress_record_first`
  - `test_egress_record_failure_sends_no_audio`
  - `test_speak_text_is_scanned_and_recorded`
  - `test_speech_never_touches_cache`
  - `test_speech_logs_and_meter_hold_no_text`
  - `test_speech_uses_live_policy_bounds`
  - `test_unconfigured_azure_is_no_model_available`
  - `test_make_result_rejects_unknown_operation`
  - `test_request_sources_speech_branches`
- **Done when:**
  `cd platform && pytest modules/inference/tests/test_speech_service.py modules/inference/tests/test_protection.py modules/inference/tests/test_guards_wiring.py modules/inference/tests/test_service.py modules/inference/tests/test_gate.py -rs && lint-imports`
  passes.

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
  1. **`audio.py`** (numpy and stdlib only; PCM is signed 16-bit little-endian mono):
     - `SPEECH_RATES = frozenset({8000, 16000})`: the rates the speech provider's documented shapes accept
       (`to_confirm`). No resampling.
     - Conversions:
       - `pcm_to_wav(pcm, sample_rate) -> bytes` writes the rate into the header;
       - `wav_to_pcm(data) -> (pcm, rate)` validates RIFF, mono and 16-bit, with a rate in
         {8000, 16000, 24000, 48000};
       - `duration_ms(pcm, rate)`;
       - `split_frames(pcm, rate, frame_ms=20)`.
     - `UtteranceSegmenter(sample_rate=16000, frame_ms=20, energy_threshold=500, min_speech_ms=300, end_silence_ms=700, max_utterance_ms=30000)`:
       - exposes `.sample_rate`, `push(pcm) -> list[bytes]` and `reset()`;
       - is pure and cheap enough for the receive path;
       - carries partial frames over between pushes;
       - raises `ValueError` on odd-length input.
     - Segmenter semantics:
       - A frame is voiced when its RMS is at least `energy_threshold`.
       - An utterance starts at the first voiced frame.
       - It ends when the unvoiced run reaches `end_silence_ms` (`>=`), and that silence is included.
       - It is discarded if it holds less than `min_speech_ms` of voice.
       - It is emitted the moment it reaches `max_utterance_ms`.
       - Leading silence is never buffered.
  2. **`voices.yaml`**: `version: 1`, `to_confirm: true`, and these voices:

     | Language | Locale | Voice |
     | --- | --- | --- |
     | `fr` | `fr-FR` | `fr-FR-DeniseNeural` |
     | `ar` | `ar-SA` | `ar-SA-ZariyahNeural` |
     | `aeb` | `ar-TN` | `ar-TN-ReemNeural` |
     | `en` | `en-US` | `en-US-JennyNeural` |

     `de`, `tr`, `arq` and `ayl` are absent on purpose.
  3. **`voices.py`**:
     - `VoiceChoice(locale, voice)`;
     - `load_voices(path)`;
     - `voice_for(language, voices)`.

     `LanguageCode` comes from the language contract.
  4. **`settings.py`**: `VoiceSettings(BaseSettings)` with `env_prefix="VOICE_"`, `env_file=REPO_ROOT / ".env"`,
     `extra="ignore"` and `populate_by_name=True`.
     - **Blank values.** A `model_validator(mode="before")` drops every input string that is blank after
       `strip()`.
     - **Retention and level:**
       - `keep_audio: bool = False`. A validator rejects `true`.
       - `data_level: DataLevel | None = None`.
     - **Recognition and segmentation:**
       - `recognition_locale = "ar-TN"`, checked against the locale pattern.
       - `max_utterance_s = 30`, with `0.5 < x <= 55`.
       - `min_speech_ms = 300`, `end_silence_ms = 700`, `energy_threshold = 500`.
     - **Timeouts:**
       - `responder_timeout_s = 20`, with `0 < x <= 120`.
       - `publish_timeout_s = 5`, with `0 < x <= 30`.
       - `cancel_grace_s = 2`, with `0 < x <= 10`.
     - **Reply and tasks:**
       - `max_reply_chars = 600`, in 1..4000.
       - `stt_task = "voice.transcribe"`, `tts_task = "voice.speak"`.
     - **Consent and voices:**
       - `consent_notice_version = "v1"`.
       - `voices_file`.
     - **LiveKit:**
       - `livekit_url: str | None`;
       - `livekit_api_key: SecretStr | None`;
       - `livekit_api_secret: SecretStr | None`.

       Each also accepts the unprefixed name through `AliasChoices`: `LIVEKIT_URL`, `LIVEKIT_API_KEY`,
       `LIVEKIT_API_SECRET`.
     - **Accessor:** `get_voice_settings()`, wrapped in `lru_cache`.
  5. **`tests/audio_gen.py`**:
     - `tone(ms, freq=300, amplitude=8000, sample_rate=16000)`
     - `silence(ms, sample_rate=16000)`
     - `utterance(speech_ms=600, trailing_silence_ms=800, sample_rate=16000)`
- **Tests:**
  - `test_audio.py`:
    - `test_wav_round_trip_keeps_rate` (all four rates)
    - `test_wav_to_pcm_rejects_stereo_8bit_bad_rate_and_non_riff`
    - `test_speech_rates_are_8k_and_16k`
    - `test_split_frames_lengths`
    - `test_segmenter_emits_one_utterance`
    - `test_segmenter_min_speech_boundary`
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
    - `test_blank_values_are_unset`
    - `test_defaults`
    - `test_max_utterance_bounds`
    - `test_cancel_grace_bounds`
    - `test_livekit_secrets_not_in_repr`
    - `test_unprefixed_livekit_aliases`
- **Done when:**
  `cd platform && pytest modules/voice/tests/test_audio.py modules/voice/tests/test_voices.py modules/voice/tests/test_settings.py -rs && lint-imports`
  passes.

### U4: Voice engine: contract, sessions, single-grant consent, one turn

- **Module:** `platform/modules/voice`.
- **Depends on:** U3. It uses only the existing inference contract shapes, which the tests monkeypatch.
- **Files (exhaustive):**
  - `platform/modules/voice/contract.py` (rewrite)
  - `platform/modules/voice/service.py` (rewrite)
  - `platform/modules/voice/notices.py` (new)
  - `platform/modules/voice/tests/fakes.py` (new)
  - `platform/modules/voice/tests/test_contract.py` (rewrite)
  - `platform/modules/voice/tests/test_engine.py` (new)
  - `platform/modules/voice/tests/test_consent.py` (new)
  - `platform/modules/voice/tests/test_guarantees.py` (new)
- **Contract.** Every text and audio field is `Field(repr=False)`.
  - **Module constants and re-exports:**
    - `SCHEMA = None`, `PLANNED: list[str] = []`, `FUNCTIONS`.
    - Re-exports `VoiceSettings`, `get_voice_settings`, `VoiceChoice` and `SPEECH_RATES`.
  - **Models:**
    - `AudioClip(frozen)`: `pcm`, `sample_rate: Literal[8000, 16000, 24000, 48000] = 16000`, and a
      `duration_ms` property.
    - `SessionConfig(frozen, extra="forbid")`: `session_id`, `level: DataLevel | None`, `recognition_locale`,
      `actor`, `actor_kind: Literal["user", "api_client", "system"]`.
    - `Consent(frozen)`: `notice_version`, `given_at`.
    - `Transcript`, `ResponderInput`, `TranscriptMessage`.
    - `ResponderReply(text, level: DataLevel | None = None)`.
    - `ReplyMessage(..., notice: NoticeCode | None)`.
    - `TurnResult(outcome, language, spoken, timings_ms)`.
  - **Literals:**
    - `Phase = Literal["awaiting", "recording", "granted", "ended"]`.
    - `EndReason = Literal["revoked", "participant_left", "consent_failed", "send_unconfirmed", "fatal"]`.
    - `TurnOutcome` adds `"unsupported_audio"` to the earlier outcomes. The full list:
      - `"consent_required"`, `"busy"`, `"session_closed"`;
      - `"empty_audio"`, `"too_long"`, `"unsupported_audio"`;
      - `"voice_not_allowed"`, `"stt_unavailable"`, `"nothing_heard"`;
      - `"publish_failed"`, `"cancelled"`, `"responder_failed"`, `"responder_timeout"`;
      - `"spoken"`, `"text_only"`.
    - `NoticeCode` adds `"session_ended"` and `"unsupported_audio"` to the earlier codes. The full list:
      - `"consent_required"`, `"session_ended"`;
      - `"too_long"`, `"unsupported_audio"`;
      - `"voice_not_allowed"`, `"stt_unavailable"`, `"nothing_heard"`;
      - `"responder_failed"`, `"responder_timeout"`;
      - `"no_voice_for_language"`, `"too_long_to_speak"`, `"speech_unavailable"`.
  - **Protocols:**
    - `Responder`.
    - `StillOpen = Callable[[], bool]`.
    - `Publisher(Protocol)`: `publish_transcript(msg, *, still_open)`, `publish_reply(msg, *, still_open)` and
      `play(audio, mime_type, *, still_open)`. Each method checks `still_open()` immediately before each
      delivery, and raises `TurnCancelled`, `PublishFailed` or `SessionClosed`.
    - `RoomSink(Protocol)`: `on_audio(participant, pcm, sample_rate)`, `on_data(participant, topic, payload)`,
      `on_participant_left(participant)`. All three are sync, never block, and never await.
    - `RoomPort(Protocol)`:
      - `attach(sink) -> None`;
      - `discard_buffered_audio() -> None`;
      - `async send_data(topic, payload) -> None`;
      - `async play_frame(pcm, sample_rate) -> None`;
      - `close(final: tuple[str, bytes] | None = None) -> None`. It is sync and idempotent. From the moment
        it is called, the port refuses every later `send_data` and `play_frame` (raising `TransportClosed`)
        and discards any delivery a pending send attempts. It then delivers the optional final message once,
        and disconnects.
      - `async wait_closed() -> None`.
  - **Errors:**
    - `VoiceError`;
    - `ConsentNotRecorded`;
    - `SessionEnded(VoiceError)`, which carries `notice = "session_ended"`;
    - `TurnCancelled`, `PublishFailed`, `SessionClosed`, `TransportClosed`.
  - **Functions:**
    - `open_session(config, *, responder, publisher, settings=None) -> VoiceSession`.
    - `record_consent(session, consent) -> None`.
    - `end_session(session, reason: EndReason) -> None`: sync, in memory, no I/O, idempotent.
    - `record_revocation(session) -> bool`.
    - `revoke_consent(session) -> bool`: `end_session(session, "revoked")`, then `record_revocation`.
    - `phase(session) -> Phase` and `has_consent(session) -> bool`.
    - `handle_utterance(session, clip) -> TurnResult`.
    - `transcribe(...)`, `synthesize(...)`, `voice_for(...)`, `placeholder_responder(...)`,
      `notice_text(code, language)`.
    - `async run_room(room, *, responder=None, settings=None)` and `async livekit_entrypoint(ctx)`: lazy
      delegates to `modules.voice.room` and `modules.voice.livekit_adapter`.
    - `health()`.

    Importing the contract never imports `livekit`.
- **`notices.py`:** a fixed `dict[NoticeCode, {"fr": str, "ar": str}]` containing no digit.
  - `session_ended`, in French: "Cette session vocale est terminée ; ouvrez une nouvelle session pour parler à
    nouveau."
  - `unsupported_audio`: says the audio format is not accepted.
  - `notice_language(language, locale)`: as in the earlier revision.
- **`service.py`:**
  - **`VoiceSession`** (with `__slots__`) holds:
    - the config, settings, voices, responder and publisher;
    - `_state = threading.Lock()`, held only for field updates and never across I/O;
    - `_turn = threading.Lock()`;
    - `phase: Phase = "awaiting"` and `end_reason: EndReason | None`;
    - `grant_appended: bool = False`, `grant_resolved = threading.Event()`,
      `revocation_written: bool = False`.

    It never holds audio or text, and has **no consent sequence and no epoch** (R1).
  - **`record_consent(session, consent)`:**
    1. Under `_state`:
       - if `phase == "ended"`, raise `SessionEnded`;
       - if `phase != "awaiting"`, raise `ConsentNotRecorded` (one attempt only);
       - if `notice_version` differs from the setting, end the session (`consent_failed`) and raise
         `ConsentNotRecorded`;
       - otherwise set `phase = "recording"` and `nonce = uuid4().hex`.
    2. Outside the lock, write the grant:
       `audit.record(AuditEvent(dedupe_key=f"voice.consent:{session_id}:granted", at=given_at, actor=config.actor, actor_kind=config.actor_kind, module="voice", action="voice.consent_granted", target=f"voice_session:{session_id}", details={"nonce": nonce, "notice_version": ..., "level": config.level or "unset"}))`.
       - If the returned entry carries this nonce, set `grant_appended = True`.
       - An exception, or another nonce (meaning an existing entry), counts as not appended.
       - In a `finally`, call `grant_resolved.set()`.
    3. Under `_state`:
       - if `grant_appended and phase == "recording"`, set `phase = "granted"` and return;
       - otherwise, if the phase is not already `ended`, end it (`consent_failed`), then raise
         `ConsentNotRecorded`.

       A completion can never move `ended` to anything else.
  - **`end_session(session, reason)`:** under `_state`:
    1. If the phase is already `ended`, return.
    2. If the phase is `awaiting`, call `grant_resolved.set()`, since no grant will ever be written.
    3. Set `phase = "ended"` and `end_reason = reason`.

    No I/O and no wait.
  - **`record_revocation(session) -> bool`:**
    1. Wait on `grant_resolved.wait()`. This runs only in a background thread, never on the gate path.
    2. If `not grant_appended` or `revocation_written`, return False.
    3. Otherwise write `voice.consent_revoked` with key `voice.consent:{session_id}:revoked` and
       `details={"nonce", "reason": end_reason}`.
    4. Set `revocation_written` only if the returned nonce matches.
    5. On failure, log the exception class name and return False.

    The revocation is therefore always appended after the grant (R2).
  - **`handle_utterance(session, clip)`:**
    1. Acquire `_turn` without blocking. If it is held, return `busy`.
    2. Under `_state`: if `ended`, return `session_closed`. If any other phase but `granted`, publish the notice
       and return `consent_required`.
    3. Define `still_open = lambda: session.phase == "granted"`, read under `_state`.
    4. If `clip.sample_rate not in SPEECH_RATES`, return `unsupported_audio` with its notice, before inference.
       Then check the duration bounds (`too_long`, `empty_audio`) as before.
    5. Transcribe and detect, as before.
    6. If `not still_open()`, return `cancelled`. Then call `publish_transcript(msg, still_open=still_open)`:
       - `TurnCancelled` → `cancelled`;
       - `SessionClosed` → `end_session(session, "send_unconfirmed")`, then `session_closed`;
       - any other exception → `publish_failed`.

       In none of these cases is the responder called.
    7. If `not still_open()`, return `cancelled`. Then call the responder in a daemon thread under the timeout,
       as before.
    8. Pick the voice and check the reply length. Compute `level = highest_level([config.level, reply.level])`,
       then call `inference.speak(...)`. Failures fall back to text, as before.
    9. Call `publish_reply(..., still_open=...)`, then `play(..., still_open=...)`. Exceptions map as in step 6.
    10. Release `_turn`. Log one INFO line:
        `session=%s outcome=%s language=%s audio_ms=%d stt_ms=%d responder_ms=%d tts_ms=%d`.
  - **Reply text** reaches the publisher and `speak` verbatim.
  - **Notices** are sent only while `still_open()`, except `consent_required`, which is sent before consent. A
    notice whose send fails is swallowed, and only the exception class name is logged.
  - **`placeholder_responder`:** a fixed sentence in French or Arabic, at `level="public"`, with no digit.
- **`tests/fakes.py`:**
  - `RecordingPublisher`, which honours `still_open`.
  - `FixedResponder` and `BlockingResponder(release)`.
  - `patch_inference` and `patch_detect`.
  - `make_session`, built with `VoiceSettings(_env_file=None, responder_timeout_s=0.2)`.
  - `until(pred, timeout=5.0)`.
  - `delayed_audit(monkeypatch, block_action="voice.consent_granted")`: wraps the **real** `audit.record`. A call
    for that action blocks on a returned `threading.Event`, then calls through to the real store.
  - History is read through `audit.list_events(target=f"voice_session:{sid}")`, reversed into append order.
- **Tests:**
  - `test_contract.py`:
    - `test_health_reports_ok_and_no_schema`
    - `test_contract_exports_functions`
    - `test_contract_import_does_not_import_livekit`
    - `test_voice_owns_no_table`
    - `test_notices_contain_no_digits`, which also checks that every code has both `fr` and `ar`
    - `test_placeholder_responder_has_no_digit_and_is_public`
  - `test_consent.py`:
    - `test_no_audio_reaches_inference_before_consent`
    - `test_second_grant_on_a_session_is_refused`: after a grant, a second `record_consent` raises
      `ConsentNotRecorded`, and only one grant entry exists.
    - `test_consent_after_end_raises_session_ended_with_notice`
    - `test_grant_completing_after_end_does_not_open`: `delayed_audit` blocks the grant, `end_session` runs, then
      the grant is released. Expect `ConsentNotRecorded`, phase `ended`, and `has_consent` False.
    - `test_delayed_grant_then_immediate_revocation_history_order`, on the real memory store:
      1. Block the grant.
      2. Call `end_session("revoked")` and assert the phase is `ended` immediately.
      3. Run `record_revocation` in a thread, and assert no revocation entry exists yet.
      4. Release the grant.
      5. Wait with `until`, then assert the history is exactly
         `[voice.consent_granted, voice.consent_revoked]` in append order.
    - `test_failed_grant_then_revocation_leaves_no_history`
    - `test_revocation_before_any_consent_leaves_no_history`
    - `test_existing_entry_returned_keeps_gate_closed`
    - `test_wrong_notice_version_ends_session`
    - `test_consent_entry_holds_no_personal_data`
  - `test_engine.py`:
    - `test_full_turn_transcribes_answers_and_speaks`
    - `test_transcript_published_before_responder_called`
    - `test_publish_failure_stops_the_turn`
    - `test_end_during_responder_cancels_turn_before_reply`
    - `test_session_closed_by_publisher_ends_session`
    - `test_clip_rate_boundaries`: at 8000 and 16000, `transcribe` receives a WAV whose header rate equals the
      clip's rate. At 24000 and 48000, the outcome is `unsupported_audio` with zero transcribe calls.
    - `test_too_long_clip_refused_before_inference`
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
    - `test_speak_level_is_stricter_of_session_and_reply`
    - `test_speech_failure_falls_back_to_text`
    - `test_concurrent_turn_is_busy`
  - `test_guarantees.py`:
    - `test_turn_writes_no_file`
    - `test_session_holds_no_audio_or_text_after_turn`
    - `test_turn_logs_no_text_or_audio`
    - `test_audit_records_hold_no_transcript`
- **Done when:**
  `cd platform && pytest modules/voice/tests/test_contract.py modules/voice/tests/test_engine.py modules/voice/tests/test_consent.py modules/voice/tests/test_guarantees.py -rs && lint-imports`
  passes.

### U5: Room loop with an on-arrival gate, terminal end and transport close; the thin LiveKit adapter

- **Module:** `platform/modules/voice`.
- **Depends on:** U4 and U3.
- **Files (exhaustive):**
  - `platform/modules/voice/room.py` (new)
  - `platform/modules/voice/livekit_adapter.py` (new)
  - `platform/modules/voice/tests/fake_room.py` (new)
  - `platform/modules/voice/tests/test_room.py` (new)
- **Change:**
  1. **`room.py`**: `RoomSession(RoomSink)` and `async run_room(room, *, responder=None, settings=None)`.
     - **Client protocol** (documented in the module docstring, `to_confirm`):
       - in `afi.voice.consent`: `{"consent": true, "notice_version": "<v>"}`;
       - in `afi.voice.revoke`: `{}`;
       - out `afi.voice.transcript` and `afi.voice.reply`;
       - out `afi.voice.status`: `{"type": "status", "state", "outcome"?, "notice"?, "text"?}`.

       Payloads are parsed strictly (`extra="forbid"`, at most 1024 bytes). Anything else is ignored, and only
       its topic is logged. Client data never sets the level, locale, actor or tasks.
     - **Session.** Bound to the first remote participant that sends consent or audio:
       - `session_id = uuid4().hex`;
       - `level = settings.data_level`;
       - `recognition_locale = settings.recognition_locale`;
       - `actor = "livekit:" + sha256(identity).hexdigest()[:16]`;
       - `actor_kind = "user"`.
     - **State.** `state ∈ {AWAITING, RECORDING, OPEN, TURN, ENDED}`. It is mutated only on the loop thread, by
       the sink callbacks and by done-callbacks.
       - Every done-callback starts with `if self.state is ENDED: return`. This single guard makes `ENDED`
         terminal (R1a).
       - The room holds one `self._attempt` object for the single consent attempt, and a set
         `self._pending: set[asyncio.Task]` of delivery tasks.
     - **`on_audio(participant, pcm, rate)`:**
       - Discard the frame unless the participant is bound, `state is OPEN`, and `rate == segmenter.sample_rate`.
         Count each discard and keep nothing; this includes `ENDED` (R1c).
       - Otherwise call `segmenter.push(pcm)`. On the first finished utterance:
         1. set `state = TURN` and call `segmenter.reset()`;
         2. schedule `loop.create_task(self._turn(AudioClip(pcm=u, sample_rate=rate)))`;
         3. return.
     - **`on_data(consent)`:**
       - **In `AWAITING`:** set `state = RECORDING` and `self._attempt = object()`. Schedule
         `asyncio.to_thread(voice.record_consent, ...)` with a done-callback bound to that attempt.
       - **In `RECORDING`:** ignore the message (R1b).
       - **In `OPEN`, `TURN` or `ENDED`:** refuse it. The engine would raise `SessionEnded` or
         `ConsentNotRecorded`, and the room sends nothing new. In `ENDED`, the farewell notice (below) has
         already told the client.
       - **The done-callback:**
         - if `ENDED`, return;
         - if `self.state is RECORDING and attempt is self._attempt and the task succeeded`: set `state = OPEN`,
           call `segmenter.reset()` and `room.discard_buffered_audio()`, and send status `consent_recorded`;
         - otherwise call `self._end("consent_failed")`.
     - **`on_data(revoke)`:** `self._end("revoked")`.
     - **`on_participant_left(bound)`:** `self._end("participant_left")`.
     - **`_end(reason)`** is synchronous and idempotent:
       1. If `ENDED`, return.
       2. Call `voice.end_session(session, reason)` and set `state = ENDED`.
       3. Call `segmenter.reset()`.
       4. Cancel every task in `self._pending`.
       5. Call `room.close(final=None if reason == "participant_left" else ("afi.voice.status", farewell_bytes))`,
          where `farewell_bytes` encodes
          `{"type": "status", "state": "ended", "notice": "session_ended", "text": notice_text("session_ended", lang)}`.
       6. Schedule `asyncio.to_thread(voice.record_revocation, session)`.
       7. Set `self._ended`.
     - **`_turn(clip)`:**
       1. `result = await asyncio.to_thread(voice.handle_utterance, session, clip)`.
       2. Then: if `ENDED`, return.
       3. If `result.outcome == "session_closed"`, call `self._end("send_unconfirmed")`.
       4. Otherwise, if still `TURN`, set `state = OPEN`, then call `segmenter.reset()` and
          `room.discard_buffered_audio()`.
       5. Any exception from the turn calls `self._end("fatal")`.
     - **`RoomPublisher(Publisher)`**, called from the engine thread. `_send(make_coro, still_open)` works as
       follows:
       1. Create `done = threading.Event()`.
       2. Define `async runner()`. It adds `asyncio.current_task()` to `self._pending`, then
          `try: if not still_open(): raise TurnCancelled; await make_coro()`. Its `finally` discards the task
          from `_pending` and sets `done`.
       3. Submit it: `fut = asyncio.run_coroutine_threadsafe(runner(), loop)`.
       4. Wait: `fut.result(timeout=publish_timeout_s)`. A `concurrent.futures.CancelledError` (a revocation
          cancelled it) or a `TransportClosed` raises `TurnCancelled`.
       5. On `TimeoutError`, call `fut.cancel()`.
          - If `done.wait(cancel_grace_s)` returns True, raise `PublishFailed`: the cancellation is confirmed.
          - Otherwise:
            1. Create `closed = threading.Event()`.
            2. Call `loop.call_soon_threadsafe(lambda: (self._end("send_unconfirmed"), closed.set()))`.
            3. Call `closed.wait(cancel_grace_s)`.
            4. Raise `SessionClosed`. The transport is closed, so the stuck send can deliver nothing (R3).

       `publish_transcript` and `publish_reply` each do one `room.send_data`. `play` runs `wav_to_pcm`, then
       `split_frames(pcm, rate, 20)`, then one `room.play_frame` per frame.
     - **`run_room`** follows this shape (R5: it waits on tasks, never on an Event or a bare coroutine):

       ```python
       room.attach(sink)
       ended = asyncio.create_task(sink._ended.wait())
       closed = asyncio.create_task(room.wait_closed())
       await asyncio.wait({ended, closed}, return_when=asyncio.FIRST_COMPLETED)
       ```

       It then cancels whichever of the two is still pending. If the transport closed first, it calls
       `sink._end("participant_left")`.
  2. **`livekit_adapter.py`**: lazy imports only, `to_confirm`, untested in CI.
     - `LiveKitRoom(RoomPort)`:
       - **Audio in.** `attach` registers `track_subscribed`. Its reader task runs over
         `rtc.AudioStream(track, sample_rate=16000, num_channels=1)` and only calls
         `sink.on_audio(identity, bytes(frame.data), 16000)`.
       - **Control in.** `data_received` calls `sink.on_data(...)` synchronously, and `participant_disconnected`
         calls `sink.on_participant_left(...)`.
       - **Discarding buffered audio.** `discard_buffered_audio` recreates the streams.
       - **Output.**
         - `send_data` checks `self._closed` before calling `publish_data(payload, reliable=True, topic=topic)`,
           and raises `TransportClosed` if the port is closed.
         - `play_frame` checks the same before `capture_frame`. It uses an `rtc.AudioSource`, created lazily at
           the frame's rate and published on first use.
       - **`close(final)`.** Sets `self._closed = True` at once. It then schedules one task that:
         1. publishes `final` through the SDK directly, if there is one (bounded at 2 s);
         2. runs `await room.disconnect()`;
         3. sets the closed event.
       - **`wait_closed`** awaits the room's disconnected event.
     - `async entrypoint(ctx)`: `await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)`, then
       `await run_room(LiveKitRoom(ctx.room))`.
     - If the SDK is missing, raise `VoiceError` naming the `.[voice]` extra.
  3. **`tests/fake_room.py`**: `FakeRoom(RoomPort)`.
     - `deliver_audio`, `deliver_data` and `leave` call the sink synchronously.
     - Each `send_data` and `play_frame` call is configurable. It can complete, raise, wait cancellably on an
       `asyncio.Event`, or swallow `CancelledError` and keep waiting for a release event.
     - **Delivery** means appending to `self.delivered`. Every send attempts its delivery only at the end, and
       the fake **refuses that delivery if `close` has been called**, recording `("refused_after_close", topic)`.
     - `close(final)` sets `closed`, delivers `final` once, and resolves `wait_closed`.
     - It records `("cancelled", topic)` and `("closed",)` in one ordered `events` list, and counts calls to
       `discard_buffered_audio`.
- **Tests** (`test_room.py`). Each one is an `asyncio.run` scenario, with inference, detect and audit faked from
  `tests/fakes.py`.
  - `test_frames_during_consent_recording_never_reach_transcription`
  - `test_frames_before_consent_are_discarded`
  - `test_frames_during_turn_never_become_an_utterance`
  - `test_second_consent_while_recording_is_ignored`: two consent messages give one `record_consent` call and one
    grant entry.
  - `test_no_completion_moves_session_out_of_ended`, parametrized. The state stays `ENDED` in every case:
    - a delayed successful grant completes after `_end`;
    - a turn is released after a revocation;
    - a revocation audit completes.
  - `test_frames_in_ended_discarded_while_old_turn_unwinds`: revoke during a blocked turn, deliver an utterance,
    then release the turn. There are zero further transcribe calls.
  - `test_consent_after_end_is_refused`: no second grant entry. The only status the client received after the
    end is the farewell `session_ended` notice.
  - `test_revocation_during_turn_takes_effect_before_next_output`
  - `test_control_events_are_not_delayed_by_a_running_turn`
  - `test_transcript_sent_before_responder_runs`
  - `test_timed_out_send_is_cancelled_before_next_turn`
  - `test_unconfirmed_cancellation_closes_transport_and_nothing_is_delivered`:
    1. The transcript send swallows cancellation, with `publish_timeout_s=0.2` and `cancel_grace_s=0.2`.
    2. Expect outcome `session_closed`, then `("closed",)` in `events`, then `run_room` returns.
    3. Release the swallowing send. It attempts delivery and is recorded as `refused_after_close`.
    4. `delivered` holds nothing except the farewell.
  - `test_revocation_cancels_pending_delivery_and_closes_transport`: a reply send waits cancellably. On revoke,
    expect `("cancelled", reply)` and `("closed",)`, and nothing from the turn is delivered afterwards.
  - `test_every_session_end_closes_the_transport`, parametrized over revoke, leave, consent failure, unconfirmed
    cancellation and a fatal error in the turn.
  - `test_run_room_returns_when_transport_closes`
  - `test_client_data_cannot_raise_level`
  - `test_second_participant_ignored`
  - `test_frame_at_other_rate_discarded`
  - `test_buffered_audio_discarded_when_gate_opens_and_after_turn`
  - `test_reply_audio_played_frame_by_frame`
  - `test_livekit_adapter_import_without_sdk`
- **Done when:** `cd platform && pytest modules/voice/tests/test_room.py -rs && lint-imports` passes.

### U6: Voice entry point, worker command with explicit credentials, template, end-to-end test

- **Module:** `platform/app` plus shared files.
- **Depends on:** U2b (and through it U2a and U1), U4 and U3. Not U5.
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
  1. **`app/voice.py`**: update the docstring. The lifespan and `/health` are unchanged.
  2. **`app/voice_agent.py`**: `main(settings: VoiceSettings | None = None)`.
     - If a credential is missing, print the missing variable names only, and exit with code 2.
     - Import `WorkerOptions` and `cli` from `livekit.agents` lazily. If the import fails, print the `.[voice]`
       extra message and exit with code 2.
     - Then call
       `cli.run_app(WorkerOptions(entrypoint_fnc=voice.livekit_entrypoint, ws_url=settings.livekit_url, api_key=settings.livekit_api_key.get_secret_value(), api_secret=settings.livekit_api_secret.get_secret_value()))`.
       The parameter names are `to_confirm`.
     - Log no credential.
  3. **`pyproject.toml`**: add `voice = ["livekit-agents>=1.0,<2"]` after `dev` (`to_confirm`).
  4. **`.env.example`**: append a French comment block with empty values: `LIVEKIT_URL=`, `LIVEKIT_API_KEY=`,
     `LIVEKIT_API_SECRET=`, `AZURE_SPEECH_REGION=`, `AZURE_SPEECH_KEY=` and `VOICE_DATA_LEVEL=`. The comment says
     that an empty level means confidential, so voice is refused.
  5. **`README.md`**:
     - `:80`: the voice line gains the agent command and the extra, and says that live speech is still to be
       confirmed.
     - `:239`: remove `voice` and `inference` from the stub row.
  6. **`test_entry_points.py:7-9`**: assert `status == "ok"`.
- **Tests:**
  - `test_voice_end_to_end.py`:
    - `test_spoken_sentence_is_transcribed_answered_and_spoken_back`.
      - **Setup:** a real inference runtime with `adapters={"azure": FakeAdapter(script)}` and
        `guards=MemoryGuards()`; a real voice session at level `"internal"`; `FixedResponder(level="public")`;
        a 16 kHz utterance from `audio_gen`.
      - **Expect:**
        - outcome `spoken`;
        - the order transcript, responder, reply, play;
        - RIFF bytes played;
        - exactly one transcribe and one speak;
        - two digest egress records.
    - `test_unlabelled_session_reaches_no_engine`
  - `test_voice_agent.py`:
    - `test_worker_gets_settings_credentials_and_logs_none`.
      - **Setup:** fake `livekit` and `livekit.agents` modules in `sys.modules`, with a recording
        `WorkerOptions` and `cli.run_app`, and the `LIVEKIT_*` environment cleared.
      - **Expect:**
        - `ws_url`, `api_key` and `api_secret` equal the settings' values;
        - `entrypoint_fnc` is the contract's `livekit_entrypoint`;
        - neither secret appears in caplog, stdout or stderr.
    - `test_missing_credentials_exit_2_naming_variables_only`
    - `test_agent_main_without_sdk_exits_with_message`
    - `test_importing_agent_module_does_not_import_livekit`
  - `test_env_template.py::test_settings_load_from_env_example`:
    1. Copy `.env.example`.
    2. Clear from the environment every variable it names.
    3. Construct `Settings`, `InferenceSettings`, `RassedSettings` and `VoiceSettings`, each with
       `_env_file=copy`.
    4. Assert `azure_speech_region is None`, `data_level is None` and `livekit_url is None`.
- **Done when:**
  `cd platform && pytest app/tests/test_entry_points.py app/tests/test_voice_end_to_end.py app/tests/test_voice_agent.py app/tests/test_env_template.py app/tests/test_entry_point_events.py app/tests/test_architecture.py app/tests/test_api.py -rs && lint-imports`
  passes.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U3 | No dependency and no shared file. U1 owns the inference adapters, its new tests and `kernel/config.py`; U3 owns new voice files. |
| 2 | U2a, U4 | U2a needs U1; U4 needs U3. No shared file. |
| 3 | U2b, U5 | U2b needs U1 and U2a; U5 needs U4 and U3. No shared file. |
| 4 | U6 | Needs U2b, U4 and U3. Its gate runs only its own tests. |

The rulings changed no file list, so the waves are unchanged from round 1.

Each shared file is edited by exactly one unit:

- `kernel/config.py`: U1.
- `pyproject.toml`, `.env.example` and the root `README.md`: U6.
- The inference tests that count models and adapters: U2a.

No unit touches `kernel/tests/test_config.py`, `docker-compose.yml`, or anything belonging to #25.

After wave 4, the dispatcher runs `cd platform && lint-imports && AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.

## Test strategy

- **Three points of truth.** G1 to G11 are rules. Each has named tests that drive a public surface (the voice
  contract, the inference contract, the room sink) and observe the effect at a boundary the code cannot fake:
  - a fake adapter's `calls`;
  - a guards double's records;
  - the real memory audit store's history;
  - the ordered publisher and fake-room logs, including deliveries refused after close;
  - caplog;
  - patched `open`.
- **Concurrency.**
  - Threads are suspended with `BlockingResponder` and with `delayed_audit` over the real store.
  - The loop side is suspended with `FakeRoom`'s configurable sends.
  - Tests assert order, never durations. Timeouts are 0.2 s against waits that never finish on their own.
- **Boundaries covered:**
  - the utterance maximum;
  - minimum speech and end of silence;
  - reply length;
  - the four levels, for both operations;
  - the stricter-level table;
  - the region pattern;
  - the settings bounds;
  - blank values;
  - each accepted rate and the refused rates.
- **No network, no SDK, no audio file, no AFI data.** The worker test injects fake modules.
- **Flaky area (#111).** No test uses the language subprocess wiring or timing bounds.
- **Untested in CI:**
  - the LiveKit SDK calls: `AudioStream`, `publish_data`, `AudioSource`, `capture_frame`, `ctx.connect`,
    `room.disconnect` inside `close`, and stream recreation;
  - the real worker CLI and the `WorkerOptions` parameter names;
  - the real Azure endpoints, accepted rates and voice names, and derja quality;
  - client rendering.

  The guarantees hold at the `RoomSink`/`RoomPort` boundary and at the inference contract. The key holder's live
  check (13-2) covers the rest.

## Edge cases

- **Consent:**
  - Consent arrives mid-speech: frames during `RECORDING` are discarded.
  - A second consent while one is being recorded is ignored. A consent after a grant, or after the end, is
    refused, and the session must be reopened.
  - Revocation while the grant write is in flight: the gate closes at once, and the grant completion cannot open
    it. The revocation entry is written after the grant resolves, and only if the grant was appended.
  - The grant write fails: the session ends with the farewell notice, and the history is empty.
- **Ending a session:**
  - Revocation during a turn: pending deliveries are cancelled, the transport closes, and the turn delivers
    nothing more.
  - Disconnect: the same, without a farewell.
- **Sends:**
  - A send that completes only after the timeout is cancelled, and the cancellation confirmed, before the next
    turn.
  - A send that swallows cancellation ends the session and closes the transport, and its late delivery is
    refused.
  - A delivery already on the wire before the cancellation cannot be recalled, which is why the turn is reported
    failed.
- **Audio:**
  - Audio at an unaccepted rate gives `unsupported_audio`.
  - Room frames at a rate other than the segmenter's are discarded.
  - Audio during a turn, or in `ENDED`, is discarded.
- **Transcription and language:**
  - `NoMatch` gives `nothing_heard`.
  - Arabizi is detected as `aeb`, so it is spoken with the `ar-TN` voice.
  - No voice for the language gives a text reply.
- **Reply:**
  - A reply over 600 characters is sent as text only.
  - Guards redaction may change the spoken text.
- **Configuration:**
  - Azure not configured gives `stt_unavailable`, or a text reply.
  - Blank template values load as unset.
  - `VOICE_KEEP_AUDIO=true` refuses to load.

## Project rules

- **Numbers from code.** The engine computes no figure and never edits the reply. Notices contain no digit (G8).
- **Humans decide.** The engine prepares and speaks a reply, and records only consent, which is the user's own
  act. Nothing is awarded, approved, signed, notified or paid.
- **Data protection:**
  - Speech goes through `inference` by task name.
  - Levels are declared, and unset means confidential (G5).
  - Speak text goes through the guards path. Audio gets a digest-only egress record.
  - Consent entries hold a pseudonymous actor, a nonce, the notice version, the level and the end reason.
- **Documents are data.** Client data is parsed strictly. Transcripts are treated as user input.
- **Citations.** Not touched.
- **Languages.** Notices are in French and Arabic.
- **No API key in the repo:**
  - Secrets come from settings objects.
  - Blank values are unset (G10).
  - The worker's credentials are passed explicitly (A7).
- **Module boundaries.** Voice imports only the contracts of inference, language and audit, plus kernel.
  `lint-imports` runs in every gate.

## Interaction surface

- **Inference speech:**
  - No consumer outside the inference tests.
  - U2a updates the assertions listed in Current state.
  - U2b keeps `test_protection.py:227-230` and `test_guards_wiring.py:977-992` passing.
- **Voice contract:**
  - Consumed by `app/voice.py:13` and the `MODULES` health route. The health status becomes `ok`, which
    `app/tests/test_api.py:21` allows.
  - `test_access.py:169` is unchanged, since no route is added.
- **Events and jobs:** the voice lifespan is unchanged. No bus event and no Celery job.
- **Schema:** none.
- **Settings:**
  - `InferenceSettings` gains two fields and one validator entry.
  - `VoiceSettings` is separate.
  - No top-level `Settings` field is added.
  - Every settings class loads from the template, which covers processes that do not use voice.
- **Audit:**
  - New actions: `voice.consent_granted` and `voice.consent_revoked`.
  - Target: `voice_session:<id>`.
  - Keys: `voice.consent:<id>:granted` and `voice.consent:<id>:revoked`.
  - The audit contract is unchanged. Its history in insertion order (`adapters/memory.py:41`,
    `adapters/sql.py:91`) is relied on, and R2's write ordering makes that order correct.
- **Evaluation, roles, screens:** unaffected. The client protocol is documented in `room.py`.
- **Parallel work (#25):** only the append-only edits listed above.

## Risks and open questions

- **BLOCKING:** none. Each of R1 to R6 can be built as stated. How R1's plain notice and R3's transport close
  fit together is explained in the Design review.
- **Open blocker issues:**
  - #9 is open, but its code is on main. The plan assumes `detect` and `LanguageCode` as they are there.
  - #12 is open. The plan assumes only the `Responder` callable.
- **Non-blocking:**
  - Token issuance and a client screen: follow-up.
  - A self-hosted LiveKit for levels above `public`: to confirm.
  - Azure voice names, accepted rates and derja quality: `to_confirm`.
  - Speech metering: follow-up.
  - A Compose voice service: follow-up.
  - Responders must declare a reply level.
- **Residual SDK risks**, left for the live check:
  - audio the SDK buffers before our reader sees it, mitigated by `discard_buffered_audio`;
  - whether a `publish_data` already handed to the SDK at close can still leave, mitigated by
    `room.disconnect()`.
- **Pre-existing:** `kernel/tests/test_config.py:49-52` is stale on main, and is left to pull requests #114 and
  #115.

## Verification

1. **Gates.** Each unit runs its own gate. The dispatcher's final gate is
   `lint-imports && AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
2. **User path in process:** `pytest app/tests/test_voice_end_to_end.py -rs`.
3. **Live check by a key holder** (13-2):
   1. Run `pip install -e ".[voice]"`.
   2. Fill in `.env`, with `VOICE_DATA_LEVEL=public`.
   3. Run `python -m app.voice_agent start`.
   4. In the sandbox room:
      1. Speak before consenting. Expect nothing.
      2. Consent and say one sentence. Expect the transcript, then the reply, then the spoken placeholder.
      3. Revoke during the reply. Expect playback to stop, the farewell notice, and the agent to leave the room.
      4. Check that a new session is needed to speak again.
   5. Confirm that no file appeared, that the logs hold only summaries, and that every `to_confirm` shape behaved
      as stated. Note any difference on the issue.
4. **Regression signals:**
   - voice `/health` is not `ok`;
   - `not_built` is not empty;
   - free text appears in `afi.voice` logs;
   - an adapter is called while the level is unset;
   - a consent history is out of order;
   - a delivery happens after close.

## Out of scope

- Telephony, the hands-free and briefing features, and the DG voice mode (13-10).
- Word-error-rate measurement and the provider benchmark (13-10).
- Turning on audio retention (13-5).
- Renewed consent within one session (R1).
- Resampling (R4).
- Token issuance, a client screen, a Compose voice service, LiveKit hosting.
- Cohere or local speech engines, and speech metering.
- Product responders (#30, #61, #88, #91), and #12.

## Design review

### Round 1

Codex `gpt-6.1-sol` at effort `max`, read-only.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.

**Raised and fixed in round 1** (rulings A1 to A9):

1. **Queued audio defeated the consent gate and half duplex.**
   - Fix: a synchronous `RoomSink`, frames judged on arrival, control events on their own path, and epoch checks
     before each output.
   - Tested with suspended consent recording and suspended turns.
2. **Renewed consent was lost in the audit.** Fixed with a sequence key and a nonce. **Superseded in round 2 by R1
   and R2.**
3. **A publish timeout allowed late delivery.** Fixed by cancelling and waiting for confirmation, or ending the
   session. **Completed in round 2 by R3.**
4. **Transcription entered the chat builder.** Fixed with an explicit `transcribe` builder branch.
5. **Blank template values broke startup.** Fixed by adding the fields to the `_empty_as_none` list and having
   `VoiceSettings` drop blank values. Pinned by the template test under G10.
6. **U2 missed existing assertions.** The list was re-derived (adding `test_runtime.py:54,58`), and U2 was split
   into U2a and U2b.
7. **Worker credentials came from the ambient environment.** They are now passed explicitly to `WorkerOptions`.
8. **U6's gate was the full suite.** Each unit's gate now runs only its own tests.

**Accepted in round 1:** U1, U3, U4 and U6 have more than five files (A9).

### Round 2

Codex `gpt-6.1-sol` at effort `max`, read-only. This was the last round under the cap of two.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.

The decision-maker ruled R1 to R6. This revision applies them.

**Raised in round 2, and how each ruling is applied:**

1. **Blocker: a stale or obsolete grant completion could reopen the gate** (both reports). A completion checked
   only `state == RECORDING`, so after grant, revoke, grant, an old completion could open the newer attempt. The
   red team also showed renewed consent admitting audio during an active turn.
   - **R1:** one grant per session, and revocation or disconnect ends the session for good.
   - **Now:**
     - The room makes a single consent attempt.
     - Every done-callback begins with `if state is ENDED: return`.
     - A grant completion also requires `attempt is self._attempt`.
     - The engine has no consent sequence and no epoch. `ended` is terminal and checked under its lock.
     - A second consent while recording is ignored. Later ones are refused.
   - **Tests:**
     - `test_no_completion_moves_session_out_of_ended`
     - `test_second_consent_while_recording_is_ignored`
     - `test_frames_in_ended_discarded_while_old_turn_unwinds`
     - `test_grant_completing_after_end_does_not_open`
     - `test_second_grant_on_a_session_is_refused`
2. **Blocker: closing the session left pending sends alive** (both reports).
   - **R3:** ending a session closes the transport.
   - **Now:**
     - `RoomPort.close(final=None)` refuses every later send and frame at once, delivers at most one final
       message, then disconnects.
     - `_end` calls it for every end reason, after cancelling all pending delivery tasks.
     - An unconfirmed cancellation ends the session through `_end`. The engine waits for the close before
       reporting `SessionClosed`.
     - G6 is reworded as R3 states it.
   - **Tests:**
     - `test_unconfirmed_cancellation_closes_transport_and_nothing_is_delivered`: the swallowing send attempts
       delivery after the close and is refused.
     - `test_revocation_cancels_pending_delivery_and_closes_transport`
     - `test_every_session_end_closes_the_transport`
3. **Major: consent history could end with the wrong action** (both reports).
   - **R2:** the revocation is written only after the grant write resolves, and the gate never waits.
   - **Now:** `record_revocation` waits on `grant_resolved` in a background thread, and writes only if the grant
     was appended. The store order is therefore grant, then revocation.
   - **Test:** `test_delayed_grant_then_immediate_revocation_history_order`, on the real memory store.
4. **Major: `asyncio.wait` was given an Event and a coroutine** (audit, R5). `run_room` now wraps both in tasks.
5. **Major: `inf` was used inside `describe()`** (audit, R5). Corrected to `s`, which is the name bound at
   `runtime.py:166`.
6. **Major: the accepted rates contradicted the declared 16 kHz** (audit, R4).
   - **Now:** the adapter declares the WAV header's own rate and accepts only `{8000, 16000}` (`to_confirm`). The
     engine refuses any other rate with `unsupported_audio`, before inference. There is no resampling.
   - **Tests:**
     - `test_clip_rate_boundaries`
     - `test_transcribe_declares_the_wav_rate`
     - `test_transcribe_refuses_unaccepted_rate_or_format_without_sending`
7. **R5 re-read of every snippet against its target file.**
   - Corrected:
     - the HTTP response is `_Response` (`http_client.py:176-246`);
     - the status mapping is `openai_compat._status_error` (`:53`);
     - the gate level attribute is `self._gate_level` (`protection.py:332-336`);
     - the stricter level is `kernel.data_levels.highest_level`;
     - `ActorKind` is at `audit/contract.py:26`.
   - Checked and right: `MemoryGuards()` (`guards_double.py:45-48`), `inf` and `http` inside `build_runtime`
     (`runtime.py:62-72`), and `_adapter` (`service.py:167-171`).
8. **Minor: U2a has seven files.** Accepted by R6.

**How R1 and R3 fit together.** R1 asks for a later consent to be "refused with a plain notice". R3 closes the
transport at every end.

- **Over the room,** the plain notice is the farewell `session_ended` status that `close(final=...)` delivers
  once. It tells the client to open a new session.
- **A late consent message** that still reaches an ended session before the disconnect completes is refused: the
  engine raises `SessionEnded`, which carries the notice. No further send is possible.
- **Direct callers of the contract** get the refusal as `SessionEnded` with `notice = "session_ended"`.
- **A disconnect** sends no farewell, because nobody is there to receive it.

**Accepted risk.** This revised plan is not re-audited. The cap of two rounds is reached, and the decision-maker
ruled on the remaining blockers. The R1 to R6 changes therefore go to the build without an independent review.
What stands in for a third round is the named tests above, and `/implement-plan`'s spec audit of the built code
against this plan.

**Could not be checked in either round:**

- live LiveKit and Azure behaviour;
- SDK-internal buffering;
- whether data the SDK already holds at close can still leave;
- speech quality;
- client rendering.

All of these are left to the key holder's live check (13-2).
