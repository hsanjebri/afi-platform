# Inference module: task registry, LunaRoute adapter, fallback, cache, meter

- **Issue:** #5 (kata `yqew`)
- **Status:** Approved (two audit rounds, the cap; every blocker ruled on by the decision-maker)
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/inference`, `platform/kernel/config.py`, `platform/kernel/tests/test_config.py`, `platform/kernel/tests/test_migrations_all.py`, `platform/pyproject.toml`, `.env.example`
- **Plan item:** S1-04 (phase 1, wave 1)
- **Base:** `origin/main` at `c56590e`
- **Branch:** `issue-5-inference-registry-adapter-fallback`
- **Date:** 2026-11-27

## Context

Every model call in the platform must go through one module, by task name, so that the
data-protection rules hold in one place: confidential data never reaches an external model,
an unlabelled input counts as confidential, and a model is never trusted to produce a
deadline, a penalty, a threshold or a risk score. Issue #2 wrote the `inference` contract.
The service behind it is still a stub, so no product module can call a model yet.

This issue builds that service: a YAML task registry, an adapter for LunaRoute, typed
decisions with a probability per option, per-task fallback, a Redis cache that never sees
confidential or personal calls, a meter per task and model in the module's own schema, and
the live and background priority classes. It is done when a task changes model by editing
the registry only, and a simulated provider failure falls back without an error reaching
the caller.

The scope ruling on the issue bounds the work. No provider key, documentation or live call
exists where this is built. The LunaRoute adapter is written against an **OpenAI-compatible
HTTP shape, as a stated assumption**, exercised only against local fake servers on
`127.0.0.1`; a deterministic in-process provider serves the rest of the suite. Every model
in the shipped registry is `to_confirm`. Out of scope: `transcribe` and `speak` (#13),
pseudonymisation and the outbound scanner (#6), Anthropic and OpenAI adapters (#16), call
recording and replay (#21), concurrency caps and the cost dashboard (#23).

Rulings by the decision-maker, recorded on #5, bind this plan:

- **R1, locality is a property of the destination.** A provider may be cleared above
  `internal` only when the address it actually connects to is local: loopback, or a host in
  an explicit allow-list setting, empty by default. Anything else is capped at `internal`.
  The check is made on the resolved address at connection time; redirects are never
  followed; a misconfiguration fails closed.
- **R2, refusals and metering.** On the refusal path the calling thread performs no network
  I/O of any kind and waits on none, and no thread opens a connection to a model provider.
  The meter's writer runs on its own schedule and talks only to our own database; it is not
  part of the call. The row for a refused call is handed to the meter **after** the refusal
  has been raised (from the service wrapper's `except` path while the exception
  propagates). A meter write can neither delay a call beyond its bound nor make it fail; a
  lost measurement is counted and logged.
- **R3, the cache is inside the deadline.** Every cache read and write is bounded by a
  wall-clock limit the service itself enforces (not the Redis client's socket timeouts,
  which cover neither name resolution nor a trickling reply), counted against the call's
  bound. On expiry the call continues without the cache, and the cache is bypassed for a
  while.
- **R4, plain HTTP only to a verified loopback address.** A provider URL using `http` is
  used only when the address actually connected to is loopback, for every call whatever its
  level; otherwise the call is refused before the key is sent.
- **R5, known logging limit.** The module cannot control third-party logging configuration
  process-wide. Its own code path emits no payload, prompt or key; confidential and personal
  calls never touch the cache; operators must not enable `DEBUG` logging of the Redis client
  in production. This limit is written in the module README.

## Current state

Paths are relative to `platform/` unless they start with `.` or `docs/`.

- `modules/inference/contract.py:15-289`: the contract is real. `Message` :45, requests
  (`GenerateRequest` :51, `DecideRequest` :61 with an options validator at :66-72,
  `EmbedRequest` :78) compute `data_level()` with the kernel helpers; `Decision` :141
  validates choice and distribution; `TaskSpec` :178; `ModelSpec` :194 refuses a provider
  outside `LOCAL_PROVIDERS` cleared above `internal` (:202-206); `LOCAL_PROVIDERS =
  {"ollama"}` :38. Errors :209-228. Public functions lazy-import the service (:231-285);
  `health()` :288 returns `stub_health(...)`.
- `modules/inference/contract.py:45-75`: these models use default Pydantic errors, whose
  string and `errors()` carry the input. A missing role or duplicate options put prompt or
  option text into the exception (checked with the installed pydantic 2.14:
  `hide_input_in_errors` hides it from `str()` only; `errors()` still returns `input`).
- `modules/inference/contract.py:61-75`: `DecideRequest.data_level()` ignores the options,
  which are sent to the model.
- `modules/inference/tests/test_contract.py:152-161`: tests pin `LOCAL_PROVIDERS ==
  {"ollama"}`; `:33-41` pin the stub health and stub functions.
- `modules/inference/service.py:1-37`: every function raises `NotImplementedError`.
- `modules/inference/migrations/inference_0001_schema.py`: root revision, schema only.
- `kernel/data_levels.py:18-39`: `effective_level(None) == "confidential"`, `highest_level`,
  `clearance_allows`; `ModelClearance` has no `personal` (:12).
- `kernel/config.py:42` `RassedSettings`, `:65` `Settings`, `:68` `database_url`, `:70`
  `redis_url`, `:76` nested `rassed`, `:116-117` `@lru_cache get_settings()`. No `SecretStr`.
- `kernel/tests/test_config.py:48-52`: asserts the exact set of `Settings` fields.
- `.env.example:34-35`: an empty `LUNAROUTE_API_KEY=`; nothing reads it.
- `kernel/telemetry.py:10-17`: `get_logger(name)` returns a child of `afi`; no redaction.
  The caplog no-payload pattern is `app/tests/test_worker_events.py:200-206`.
- `kernel/events_redis.py:28-29,122`: Redis clients built inline with socket timeouts.
- `kernel/db.py:9-13`: `@lru_cache get_engine()`, `connect_timeout` 3 s, no statement
  timeout. Core tables with `MetaData(schema=SCHEMA)` are the pattern
  (`modules/proc_contracts/adapters/sql.py`; frozen-copy migration
  `modules/proc_contracts/migrations/proc_contracts_0002_alerts.py`).
- `kernel/tests/test_migrations_all.py:33-37`: `EXPECTED_RELATIONS`; `:70`
  `inventory_differences`; a round trip is tested.
- `kernel/testing.py:94` `guarded_engine`, `:125` `temporary_database`, `:165`
  `redis_available`; integration recipe in
  `modules/proc_contracts/tests/test_stored_alerts_sql.py:17-32`.
- `pyproject.toml:9-25` main dependencies (`uvicorn[standard]`, `pydantic>=2.7`,
  `pydantic-settings>=2.3`, `pyyaml`, `redis>=5.0`, `sqlalchemy`); `:30` `httpx` dev-only.
  `h11` is installed at runtime through `uvicorn` (0.16 in the test environment).
  Installed: pydantic 2.14, pydantic-settings 2.16, redis 8.2, OpenSSL 3.0.
  `:37-39` no package data; `:61` independence contract.
- `Dockerfile:10-16`: copies `platform/modules`, `pip install -e .`. The `python:3.12-slim`
  base ships the `openssl` command through `ca-certificates`.
- `docker-compose.yml:1-12`: services load `.env` (`required: false`).
- `.github/workflows/tests.yml:21-24`: CI has no PostgreSQL or Redis; `integration` and
  `redis` tests run in the image-test stage.
- `app/tests/test_api.py:15-18`: `/health/{name}` must answer `ok | degraded | down | stub`.

**What does not exist**

- No caller of `modules.inference` outside the module.
- No outbound HTTP client in runtime code; no local HTTP or TLS server pattern in tests; no
  `cryptography` package.
- No inference settings, registry, table, cache helper, timeout plugin or async tests.
- `guards` is contract only (`modules/guards/service.py` raises everywhere).
- No Ollama or LunaRoute service in `docker-compose.yml`.

## Approach

One call path, five stages, in `service.py` over `gate.py` and `runtime.py`:

1. **Policy gate** (`gate.py`), pure computation with no I/O: `UnknownTask`, then
   `OperationMismatch`, then the request's level, then the **eligible chain** (enabled,
   supports the operation, **effective clearance** admits the level). `PolicyBlocked` when
   the configured chain had models but none is cleared.
2. **Cache**: only for the G5 rule; every operation bounded by the service (R3).
3. **Router**: the registry, loaded once per process from YAML.
4. **Resilience**: `run_chain` within the task class's budget; the whole-call deadline starts
   when the call enters the service, so cache time counts.
5. **Meter**: `AsyncMeter.record` only enqueues; a writer thread writes to
   `inference.calls` on its own schedule (R2).

**Refusals (R2).** Each public service function wraps its body:
`try: ... except PolicyBlocked as exc: _hand_refusal_to_meter(exc, ...); raise`. The row is
built and enqueued (`put_nowait`) only in the `except` path, after the gate raised; the
refusal path calls neither the cache nor any adapter.

### The HTTP path: our own small client

Round 1 showed that a library which reads status lines and headers in its own loop can be
held by header trickling, and that `httpcore` logs raw response headers at `DEBUG`. The
adapter therefore runs on `adapters/http_client.py`, built on `socket`, `ssl`, `selectors`
and `h11` (an HTTP/1.1 state machine that does no I/O and no logging):

- **Resolution** in a daemon worker thread, awaited at most `min(connect_s, remaining)`.
- **Destination checks before any connection**, on the resolved addresses:
  - **R4**: when the URL scheme is `http`, every resolved address must be loopback, for every
    call whatever its level; otherwise `not_local`, and nothing is sent (no socket, so no key).
  - **R1**: when the call requires a local destination (`require_local`), the injected
    `is_local(host, addresses)` must hold; otherwise `not_local`.
  - The socket then connects to the **checked address** (no second resolution).
- **All socket I/O is non-blocking**, driven by `selectors` with the remaining time; the
  deadline is checked before every wait. This covers connect, the TLS handshake (driven step
  by step with `do_handshake()` and `SSLWantRead`/`SSLWantWrite`), sends, and every receive,
  whether status line, headers, `1xx` or body; `SSLSocket.pending()` is drained before
  waiting. A **watchdog** `threading.Timer` shuts down the socket **actually in use** (it is
  re-targeted to the `SSLSocket` right after wrapping, before the handshake) as a second line.
- **TLS**: `ssl.create_default_context()` (`CERT_REQUIRED`, `check_hostname=True`, minimum
  TLS 1.2), or an injected context that must keep both checks (refused otherwise). The TCP
  socket connected to the checked address is wrapped with
  `server_hostname=<host from the configured URL>`, so SNI carries the configured name and
  the certificate is verified against it (an IP-literal host is verified against the
  certificate's IP SAN). A verification failure is `tls`, before any request byte is sent.
- **Response head limit by our own count**: the bytes of each response head (status line to
  blank line, interim heads included) are measured in our buffer before `h11` sees them; a
  head longer than 64 KiB, or 64 KiB without its terminating blank line, is
  `invalid_response`. Body capped at 4 MiB.
- No redirects (a `3xx` is returned as a status, its `Location` never read), no proxies, no
  environment variables, `Connection: close` and no connection reuse.
- The client emits **no log record**. The adapter logs one `DEBUG` line per request with
  provider, model id, status code, error kind and latency.

Rejected: `httpx`/`httpcore` with logger levels forced to `WARNING` (global, undoable
configuration, and the library's header loop sits between our checks).

### Locality (R1)

`locality.py` (pure): `effective_clearance(declared, provider, base_url, local_hosts)`:
`fake` keeps its declared clearance; a provider in `LOCAL_PROVIDERS` keeps it only when the
configured host is a loopback IP literal, `localhost`, or in `local_hosts`; otherwise capped
at `internal`. `addresses_are_local(host, addresses, local_hosts)`: every address loopback,
or, for an allow-listed host, every address loopback or private (RFC 1918, `fc00::/7`) and
none link-local, unspecified, multicast or global. `require_local` is set by the gate to
true when the level is above `internal` and defaults to true in the port types.

Consequence of R4, stated so nobody is surprised: a model server reached by an allow-listed
Compose name must be served over `https`; over `http` it is refused because its address is
not loopback. Written in the README.

### Adapters, decisions, priority classes, guards

- `OpenAICompatAdapter` serves `lunaroute` and `ollama` (both OpenAI-compatible). The key is
  a `SecretStr` from `LUNAROUTE_API_KEY`; empty means absent. `FakeAdapter` (provider
  `fake`) is allowed only with `INFERENCE_ALLOW_FAKE`. Providers without an adapter may
  appear only disabled.
- **Decisions**: options labelled `A`..`Z`; `logprobs` models give a distribution computed by
  code; `verbalized` models must answer a JSON distribution, a bare label or the exact option
  text, else the answer is a model failure and falls back. The **choice is the arg max
  computed by code**, earliest on a tie. `Decision.method` names the path.
- **Priority classes**: `live` and `background` budgets from settings; header
  `X-AFI-Priority` (assumption to confirm).
- **Streams**: the per-attempt bound, and so the chance to fall back, holds until the first
  **complete event carrying text** (or the end of the stream) has been parsed; only then does
  the adapter move the response's deadline to the whole-call deadline.
- **Guards**: stub, not called; `personal` is refused by every clearance; #6 adds
  pseudonymisation and the outbound scan to stage 1.

Rejected for the gate: gating against the primary only (it makes a local fallback useless
for confidential calls and adds no safety).

### Contract changes (each one named; everything else in `contract.py` stays)

- **C1** `Provider` gains `"fake"`; `LOCAL_PROVIDERS = {"ollama", "fake"}` now means
  "providers that may be **declared** above `internal`"; the declared clearance is granted
  only for a local destination (R1). Module docstring updated; `test_contract.py:152-161`
  updated.
- **C2** `DecideRequest.options_level: DataLevel | None = None`; `data_level()` is
  `highest_level([*message levels, options_level])` (unlabelled options are confidential).
- **C3** `DecideRequest.options` gains `max_length=26`.
- **C4** `Decision.method: Literal["logprobs", "verbalized"] = "verbalized"`.
- **C5** New `OperationMismatch(InferenceError)`. `generate` and `stream` accept a task whose
  operation is `generate` or `stream`.
- **C6** New `StreamInterrupted(InferenceError)` (failure after the first chunk).
- **C7** `health()` delegates to `service.health()` (`ok` or `down`, never `stub`);
  `transcribe` and `speak` stay `NotImplementedError`, listed in `details["not_built"]`.
- **C8** Docstrings: generated text and decision probabilities are model output, never a
  deadline, penalty, amount, threshold or risk score; `Decision.choice` never stands in for a
  person's confirmation.
- **C9** Validation errors never carry the input. A private base class `_PrivateModel` for
  `Message`, the five request models, `GenerateResult`, `StreamChunk`, `Decision`,
  `EmbedResult`, `Transcription` and `Speech`: `ConfigDict(hide_input_in_errors=True)`, and
  `__init__`, `model_validate` and `model_validate_json` re-raise any `ValidationError` as
  `ValidationError.from_exception_data(<class name>, [...])` where each line keeps `loc` and
  becomes `{"type": PydanticCustomError(<original type>, <original msg>), "loc": <loc>,
  "input": "<hidden>"}`, raised `from None`. Messages of our own validators never quote the
  input (they already do not: "duplicate options", "options cannot be blank").

### Guarantees later modules rely on (each rule has its tests; these tests verify the fixes)

- **G1 Refusals do no network I/O (R2).** On a refusal (`UnknownTask`, `OperationMismatch`,
  `PolicyBlocked`), the calling thread performs no name resolution, no socket connect and no
  cache call, and waits on nothing; no thread opens a connection to a model provider; the
  `blocked` row is handed to the meter only while the `PolicyBlocked` exception is already
  propagating. An unconfigured provider fails with `not_configured` without resolving or
  connecting.
  Tests: `tests/test_guarantees.py::test_refusal_path_is_free_of_network_io`,
  `tests/test_service.py::test_blocked_row_is_handed_to_the_meter_after_the_raise`,
  `tests/test_service.py::test_refusal_waits_on_nothing`,
  `tests/test_gate.py::test_gate_does_no_io`,
  `tests/test_guarantees_sql.py::test_blocked_call_is_recorded_by_the_writer_thread`,
  `tests/test_guarantees.py::test_unconfigured_provider_makes_no_network_request`.
- **G2 Destinations (R1, R4).** Above `internal`, a model is used only when its destination
  is local (gate by configuration without I/O; client on resolved addresses before
  connecting). Over `http`, any call is sent only to a verified loopback address. Redirects
  are never followed.
  Tests: `tests/test_locality.py::test_effective_clearance_table`,
  `tests/test_locality.py::test_addresses_are_local_table`,
  `tests/test_http_client.py::test_require_local_refuses_before_connect`,
  `tests/test_http_client.py::test_plain_http_to_localhost_resolving_to_non_loopback_sends_nothing`,
  `tests/test_http_client.py::test_redirect_is_returned_not_followed`,
  `tests/test_gate.py::test_non_local_ollama_is_capped_at_internal`,
  `tests/test_guarantees.py::test_remote_ollama_never_receives_confidential_data`,
  `tests/test_guarantees.py::test_allow_listed_name_resolving_to_a_public_address_is_refused`,
  `tests/test_guarantees.py::test_http_localhost_resolving_to_a_remote_address_sends_nothing`,
  `tests/test_guarantees.py::test_redirect_is_never_followed`.
- **G3 TLS is verified against the configured name.** The certificate chain and host name
  are checked against the host of the configured URL (SNI carries it) while the TCP socket
  connects to the checked address; a failure sends no request byte.
  Tests: `tests/test_http_client_tls.py::test_certificate_verified_against_configured_name_and_sni_sent`,
  `::test_name_mismatch_is_refused_before_any_request_byte`,
  `::test_untrusted_certificate_is_refused`, `::test_ip_literal_host_checks_ip_san`,
  `::test_client_refuses_a_context_without_hostname_check`.
- **G4 Fallback without an error reaching the caller.** Any primary failure (refused, timeout,
  silence, trickling, 429, 5xx, 401, non-JSON, invalid decision answer, wrong embedding size,
  `not_local`, `tls`) followed by a cleared fallback that succeeds yields a normal result with
  `usage.fallback_used = True`; only when every eligible model fails does the caller see
  `NoModelAvailable`.
  Test: `tests/test_guarantees.py::test_provider_failure_falls_back_without_error`.
- **G5 A confidential or personal call is never cached.** Cache read and write only for level
  `public` or `internal` and `generate` at `temperature == 0`, `decide` or `embed`; never for
  `stream`; otherwise the cache object is not touched.
  Tests: `tests/test_cache.py::test_cacheable_boundaries`,
  `tests/test_service.py::test_confidential_call_never_touches_the_cache`,
  `tests/test_cache_redis.py::test_only_cacheable_calls_write_keys`.
- **G6 A decision is one of the allowed options, with probabilities that sum to one.** Keys
  equal the options, values in [0, 1], sum within 1e-9, choice is the arg max (earliest on a
  tie); an unmappable answer is a model failure.
  Tests: `tests/test_decisions.py::test_distribution_invariants_hold_for_random_inputs`,
  `tests/test_service.py::test_decide_keys_equal_the_options`.
- **G7 Time bounds.** A call returns or raises within its class's whole-call deadline plus
  1.0 s, whatever happens: slow resolver; connection never completing; stalled or trickled
  TLS handshake; silence; trickled status line, headers or body; a flood of `1xx`; an
  oversized head; a stream stalled after its first event; a Redis that blocks in resolution
  or trickles its reply (R3); a slow or down meter store.
  Tests: `tests/test_http_client.py::test_trickled_status_line_is_bounded`,
  `::test_trickled_headers_are_bounded`, `::test_interim_response_flood_is_bounded`,
  `::test_trickled_body_is_bounded`, `::test_silent_server_is_bounded`,
  `::test_slow_resolver_is_bounded`;
  `tests/test_http_client_tls.py::test_stalled_tls_handshake_is_bounded`,
  `::test_trickled_tls_handshake_is_bounded`;
  `tests/test_cache.py::test_bounded_cache_blocking_get_returns_miss_within_limit`,
  `::test_slow_redis_name_resolution_is_bounded`, `::test_trickling_redis_reply_is_bounded`;
  `tests/test_service.py::test_blocking_cache_does_not_extend_the_call_beyond_its_bound`,
  `::test_slow_meter_store_does_not_delay_the_call`;
  `tests/test_guarantees.py::test_provider_that_never_replies_is_bounded`,
  `::test_header_trickling_provider_is_bounded`, `::test_stalled_stream_is_bounded`.
- **G8 A stream can fall back until its first text event.** The per-attempt bound applies
  until the first complete event carrying text has been parsed; a provider trickling an
  incomplete first event is abandoned at the per-attempt deadline and the fallback serves
  the stream.
  Tests: `tests/test_openai_compat.py::test_stream_extends_the_deadline_only_after_the_first_text_event`,
  `tests/test_guarantees.py::test_stream_trickling_an_incomplete_first_event_falls_back`.
- **G9 No payload, prompt or key in this module's logs, errors or validation errors (R5).**
  Every record emitted by the module's loggers (the `afi.inference` tree), none from the
  HTTP path it owns (which emits none), the text of every exception raised to a caller, and
  every validation error of a contract model (string and structured form) carry no message
  content, option text, generated text, vectors, response header, API key or
  `Authorization` header.
  Tests: `tests/test_guarantees.py::test_no_payload_prompt_or_key_in_logs_or_errors`,
  `tests/test_http_client.py::test_client_emits_no_log_records`,
  `tests/test_validation_privacy.py::test_validation_errors_never_carry_input`.
- **G10 Metering never weakens a call (R2).** `record` never blocks or raises; a full queue
  drops rows, a failing store loses them; both counted, logged at `WARNING` by class name,
  shown in `health()`.
  Tests: `tests/test_meter.py::test_record_never_blocks`,
  `::test_full_queue_drops_and_counts`, `::test_failing_sink_counts_lost_and_logs`,
  `tests/test_service.py::test_slow_meter_store_does_not_delay_the_call`,
  `::test_meter_failure_does_not_reach_the_caller`,
  `tests/test_guarantees.py::test_database_down_does_not_delay_or_fail_calls`.
- **G11 A task changes model by configuration only** (Done when).
  Test: `tests/test_guarantees.py::test_task_changes_model_by_configuration_only`.
- **G12 Stream errors on the call itself.** `stream()` raises `UnknownTask`,
  `OperationMismatch`, `PolicyBlocked` or `NoModelAvailable` before iteration.
  Test: `tests/test_stream.py::test_stream_raises_on_the_call_itself`.
- **G13 The meter holds no payload.** Columns are exactly U9's list.
  Test: `tests/test_meter_sql.py::test_calls_table_columns_are_exactly_the_metered_fields`.

### Settings (in `kernel/config.py`)

`InferenceSettings(BaseSettings)`, `env_prefix="INFERENCE_"`, same style as
`RassedSettings`, nested as `Settings.inference`:

| Field | Env | Default |
| --- | --- | --- |
| `registry_file: Path \| None` | `INFERENCE_REGISTRY_FILE` | `None` = shipped `registry.yaml` |
| `lunaroute_base_url: str \| None` | `LUNAROUTE_BASE_URL` (alias) | `None` |
| `lunaroute_api_key: SecretStr \| None` | `LUNAROUTE_API_KEY` (alias) | `None` |
| `ollama_base_url: str \| None` | `OLLAMA_BASE_URL` (alias) | `None` |
| `local_hosts: str` | `INFERENCE_LOCAL_HOSTS`, comma-separated | `""`; property `local_host_names -> tuple[str, ...]` |
| `allow_fake: bool` | `INFERENCE_ALLOW_FAKE` | `False` |
| `cache_enabled`, `cache_ttl_s`, `cache_timeout_s`, `cache_breaker_s` | `INFERENCE_CACHE_*` | `True`, `86400`, `0.2`, `30.0` |
| `meter: Literal["sql", "memory", "off"]` | `INFERENCE_METER` | `"sql"` |
| `meter_queue_max`, `meter_flush_interval_s`, `meter_statement_timeout_ms` | `INFERENCE_METER_*` | `10000`, `1.0`, `2000` |
| `live_connect_s, live_read_s, live_attempt_s, live_call_s, live_max_attempts, live_backoff_s` | `INFERENCE_LIVE_*` | `3, 20, 25, 60, 2, 0.25` |
| `background_*` (same six) | `INFERENCE_BACKGROUND_*` | `5, 90, 120, 600, 3, 2.0` |

Validators: an empty or blank string becomes `None` for `registry_file`, both URLs and the
key; a URL must be `http` or `https` with a host and no user info, query or fragment (no
scheme-and-host coupling here: R4 is enforced on the resolved address at call time, so a
misconfiguration refuses calls instead of breaking every module's settings); every duration
`> 0`, `max_attempts >= 1`, `attempt_s <= call_s`. `local_hosts` is a plain string parsed by
a property (split on commas, stripped, lower-cased, trailing dots and empties dropped), so
no API newer than the declared `pydantic-settings>=2.3` is needed (`NoDecode` is not used).
`registry_path` property: `REPO_ROOT / "platform/modules/inference/registry.yaml"` when
`registry_file` is `None`, else `resolve(registry_file)`.

### Registry file (`modules/inference/registry.yaml`)

```yaml
version: 1
models:
  - id: lunaroute.chat
    provider: lunaroute
    name: to-confirm-chat         # provider-side name, to confirm with the key holder
    clearance: internal
    operations: [generate, stream, decide]
    decide_mode: logprobs
    price_in_per_mtok: 0.0        # USD per million tokens, to confirm
    price_out_per_mtok: 0.0
    to_confirm: true
  - id: lunaroute.embed
    provider: lunaroute
    name: to-confirm-embed
    clearance: internal
    operations: [embed]
    dimensions: 1024
    to_confirm: true
  - id: ollama.chat
    provider: ollama
    name: to-confirm-local-chat
    clearance: confidential       # granted only for a local destination (R1)
    operations: [generate, stream, decide]
    decide_mode: verbalized
    to_confirm: true
tasks:
  - {task: proc.legal_qa, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: proc.summarise, operation: generate, priority: background, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: dalila.route, operation: decide, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: proc.embed, operation: embed, priority: background, model: lunaroute.embed}
```

Model entries reuse `ModelSpec`; the extras (`decide_mode`, `dimensions`, prices,
`to_confirm`) stay internal to the registry.

## Work units

Paths are relative to `platform/` unless they start with `.env`. No unit installs anything.
U2 declares `h11` (already installed through `uvicorn`); no unit uses `httpx` at runtime.
Every unit's Done when includes `lint-imports` green.

### U1: Contract changes and the adapter port

- **Module:** `modules/inference`
- **Depends on:** none
- **Files:** `modules/inference/contract.py`, `modules/inference/adapters/__init__.py` (new,
  empty), `modules/inference/adapters/base.py` (new), `modules/inference/tests/test_contract.py`,
  `modules/inference/tests/test_validation_privacy.py` (new).
- **Change:**
  - `contract.py`: C1 to C6, C8 and C9 exactly as written. Do not change `health()` (U12).
  - `adapters/base.py`: `ErrorKind = Literal["not_configured", "not_local", "tls",
    "connect", "timeout", "deadline", "rate_limited", "server", "auth", "client",
    "invalid_response", "unexpected"]`; `RETRYABLE = frozenset({"connect", "timeout",
    "rate_limited", "server"})`. `ProviderError(kind, status=None)` with `retryable`;
    `__str__` is `kind` or `f"{kind} status={status}"`; no free-text message.
    `Budget(connect_s, read_s, deadline)` frozen dataclass with `remaining(now=None)` (never
    negative) and `expired(now=None)`. Pydantic models `ChatMessage(role, content)`,
    `ChatCall(model_name, messages, max_tokens, temperature, top_logprobs=None, priority,
    require_local=True)`, `ChatReply(text, input_tokens=0, output_tokens=0,
    top_logprobs=None)`, `StreamEvent(text="", done=False, input_tokens=None,
    output_tokens=None)`, `EmbedCall(model_name, texts, dimensions, priority,
    require_local=True)`, `EmbedReply(vectors, input_tokens=0)`.
    `Adapter(Protocol)`: `chat(call, budget)`, `chat_stream(call, budget, *, stream_deadline:
    float) -> Iterator[StreamEvent]`, `embed(call, budget)`, `close()`.
    `HttpResponse(Protocol)`: `status`, `content_type`, `iter_bytes()`, `read(max_bytes)`,
    `extend_deadline(deadline)` (later only, never earlier), `close()`, context manager.
    `HttpClient(Protocol)`: `post(url, headers, body, budget, *, require_local) -> HttpResponse`.
- **Tests:** `test_contract.py`: replace :152 with the same test over providers not in
  `LOCAL_PROVIDERS`; replace :160 with `LOCAL_PROVIDERS == {"ollama", "fake"}` and both
  declared `confidential`; add `test_decide_unlabelled_options_make_the_call_confidential`,
  `test_decide_refuses_27_options_accepts_26`, `test_decision_method_defaults_to_verbalized`,
  `test_operation_mismatch_and_stream_interrupted_are_inference_errors`; keep the two stub
  tests. `test_validation_privacy.py`:
  `test_validation_errors_never_carry_input` (parametrised over `Message` with no role,
  `GenerateRequest` with a bad role and an empty message list, `DecideRequest` with
  duplicate options, a blank option and 27 options, `EmbedRequest` with a bad task name;
  each through the constructor, `model_validate` and `model_validate_json`, with a sentinel
  in every text field; the sentinel is absent from `str(e)`, `repr(e)`, `e.json()`,
  `json.dumps(e.errors(), default=str)` and `e.errors(include_input=True)`),
  `test_error_locations_and_types_are_kept`, `test_valid_requests_still_construct`.
- **Done when:** `cd platform && pytest modules/inference -rs` green.

### U2: Settings, dependency, environment template

- **Module:** `kernel/config.py`
- **Depends on:** none
- **Files:** `kernel/config.py`, `kernel/tests/test_config.py`, `pyproject.toml`,
  `../.env.example`, `modules/inference/tests/test_settings.py` (new).
- **Change:** `InferenceSettings` per the Settings section, nested as `Settings.inference`,
  with `registry_path` and `local_host_names`. `kernel/tests/test_config.py`: add
  `"inference"` to the field set at :49-51, nothing else. `pyproject.toml`, **minimal
  additive edits only** (open pull request #93 edits marker text in this file): add
  `"h11>=0.14",` to `[project].dependencies` and a `[tool.setuptools.package-data]` table
  with `"modules.inference" = ["registry.yaml"]`. `.env.example`: after
  `LUNAROUTE_API_KEY=`, empty `LUNAROUTE_BASE_URL=`, `OLLAMA_BASE_URL=`,
  `INFERENCE_LOCAL_HOSTS=`, and a commented `# INFERENCE_REGISTRY_FILE=`.
- **Tests (`test_settings.py`, `Settings(_env_file=None)` under monkeypatched env):**
  `test_key_is_secret_and_absent_from_repr_and_dump`, `test_empty_values_count_as_absent`
  (key, both URLs and registry file `""` give `None`; the `.env.example` values parse),
  `test_base_url_rejects_userinfo_query_fragment_and_other_schemes`,
  `test_http_urls_are_accepted_by_settings` (enforcement is at call time),
  `test_local_hosts_parse_from_commas` (`""` gives `()`; `" Models , llm. ,"` gives
  `("models", "llm")`), `test_attempt_deadline_cannot_exceed_call_deadline`,
  `test_default_registry_path_points_at_the_shipped_file`.
- **Done when:** `cd platform && pytest kernel modules/inference/tests/test_settings.py -rs` green.

### U3: Registry loader and the shipped registry

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/registry.py` (new), `modules/inference/registry.yaml` (new),
  `modules/inference/tests/helpers.py` (new), `modules/inference/tests/test_registry.py` (new).
- **Change:** `RegistryError(InferenceError)`. `ModelEntry(BaseModel, extra="forbid")`:
  `spec: ModelSpec`, `decide_mode`, `dimensions` (> 0), `price_in_per_mtok`,
  `price_out_per_mtok` (>= 0), `to_confirm: bool = True`; properties `id`, `provider`,
  `name`, `clearance`. `Registry`: `task(name)` (contract `UnknownTask`), `chain(name)`,
  `fingerprint(name)` (sha256 of the canonical JSON of the task and every chain entry),
  `list_tasks()`, `list_models()` (sorted). `load_registry(path, *, allow_fake,
  adapter_providers=frozenset({"lunaroute", "ollama", "fake"}))`: `yaml.safe_load`,
  `extra="forbid"` at every level, then `RegistryError` (ids only, never content) for:
  `version != 1`; duplicate model id or task; unknown model or fallback; a chain model
  lacking the task's operation; an embed chain without `dimensions` or with two values; a
  decide chain model without `decide_mode`; `fake` without `allow_fake`; an enabled model
  without an adapter. `registry.yaml` exactly as in the Approach. `tests/helpers.py`:
  `write_registry(tmp_path, models, tasks) -> Path`; `fake_model(id, name=None,
  clearance="confidential", operations=("generate", "stream", "decide", "embed"),
  decide_mode="logprobs", dimensions=8, **extra)`; `http_model(id, provider="lunaroute",
  name=None, clearance="internal", **extra)`.
- **Tests (`test_registry.py`):** `test_shipped_registry_loads_and_every_model_is_to_confirm`,
  `test_shipped_registry_has_no_fake_model`, `test_refuses_unknown_fallback`,
  `test_refuses_duplicate_task`, `test_refuses_operation_not_supported_by_chain_model`,
  `test_refuses_embed_chain_with_mixed_dimensions`, `test_refuses_decide_model_without_mode`,
  `test_refuses_fake_unless_allowed`, `test_refuses_enabled_model_without_adapter`,
  `test_refuses_lunaroute_declared_confidential`, `test_refuses_unknown_field`,
  `test_refuses_wrong_version`, `test_fingerprint_changes_when_model_changes`,
  `test_unknown_task_raises_unknown_task`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_registry.py -rs` green.

### U4: Guarded HTTP client, fake HTTP and TLS servers

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/adapters/http_client.py` (new),
  `modules/inference/tests/fake_http_server.py` (new), `modules/inference/tests/tls_certs.py`
  (new), `modules/inference/tests/test_http_client.py` (new),
  `modules/inference/tests/test_http_client_tls.py` (new).
- **Change:**
  - `GuardedHttpClient(*, is_local: Callable[[str, list[str]], bool],
    resolver=socket.getaddrinfo, ssl_context: ssl.SSLContext | None = None,
    max_head_bytes=65_536, max_body_bytes=4_194_304)`; the constructor raises `ValueError` if
    the context has `check_hostname` false or `verify_mode != CERT_REQUIRED`. `post` follows
    "The HTTP path" in the Approach, in this order:
    1. parse the URL (`http`/`https` only, else `client`); `deadline` if expired;
    2. resolve in a daemon thread awaited `min(connect_s, remaining)` (`timeout` if late,
       `connect` on `OSError`);
    3. if the scheme is `http` and not every address is loopback (own `ipaddress` check,
       IPv4-mapped handled): `not_local`; if `require_local` and not `is_local(host,
       addresses)`: `not_local`; no socket is created in either case;
    4. non-blocking connect to each checked address in turn, waiting with `selectors` up to
       `min(connect_s, remaining)`; `connect` if none succeeds;
    5. start the watchdog (`threading.Timer(remaining, shutdown)`, `shutdown` sets a flag and
       calls `shutdown(SHUT_RDWR)` on the current socket, ignoring `OSError`);
    6. for `https`: `ctx.wrap_socket(sock, server_hostname=<URL host>,
       do_handshake_on_connect=False)`, re-target the watchdog to the wrapped socket, then
       loop `do_handshake()`, waiting on `SSLWantReadError`/`SSLWantWriteError` with
       `selectors` up to the remaining time; `ssl.SSLCertVerificationError` and other
       `ssl.SSLError` give `tls`;
    7. send `POST` with `h11` (`Host`, `Content-Length`, `Connection: close`, the given
       headers, the body) with non-blocking sends bounded the same way;
    8. receive until `h11.Response`: before every wait raise `deadline` if expired; wait
       readable up to `min(read_s, remaining)` (after draining `pending()` on TLS); `recv`;
       measure each head in our own buffer (refuse over `max_head_bytes` or without
       terminator past it) before feeding `h11`; skip `InformationalResponse`;
       `h11.RemoteProtocolError` gives `invalid_response`;
    9. the returned response's `iter_bytes()` continues the same loop for `Data` until
       `EndOfMessage`, capping the body; `extend_deadline` restarts the watchdog later;
       `close()` cancels it and closes the socket.
    A wait that ends after the deadline, or any error after the watchdog fired, is
    `deadline`; other timeouts `timeout`; `OSError` `connect`. Every raise uses `from None`.
    The client never logs and never reads `Location`.
  - `tests/fake_http_server.py`: `FakeHTTPServer(handler, *, tls: tuple[Path, Path] | None =
    None)`, a raw-socket threaded server on `127.0.0.1`, ephemeral port, daemon threads,
    `stop()` returning within 1 s; with `tls` it wraps accepted sockets server-side and
    records the SNI name (`sni_callback`) in `sni_names`. It records
    `RecordedRequest(method, path, headers, body, json)` and plays the handler's behaviour:
    `Respond(status, headers=(), body=b"", chunked=False)`, `Hang()`, `TrickleStatus()`,
    `TrickleHeaders()`, `InterimFlood()`, `TrickleBody()`, `Close()`,
    `Sse(events, then: "done" | "stall" | "break")`, `SseTrickle(prefix: bytes)` (headers,
    then the bytes of an incomplete first event one per 50 ms), `Raw(data)`,
    `BigHead(size)`, and server modes `StallHandshake()` (accept TCP, never answer) and
    `TrickleHandshake()` (one byte every 50 ms). Trickles run until stopped.
  - `tests/tls_certs.py`: `make_cert(tmp_path, *, dns=(), ips=()) -> (certfile, keyfile)`
    generating a throwaway self-signed certificate with the `openssl` command (`req -x509
    -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 1 -subj /CN=test
    -addext subjectAltName=...`); fails with a clear message, not a skip, if `openssl` is
    missing. No key or certificate is committed.
- **Tests (`test_http_client.py`; budgets connect 0.3 s, read 0.3 s, deadline 0.6 s;
  `is_local` permissive unless stated):** `test_posts_body_and_headers_and_reads_response`,
  `test_chunked_body_is_decoded`, `test_trickled_status_line_is_bounded`,
  `test_trickled_headers_are_bounded`, `test_interim_response_flood_is_bounded`,
  `test_trickled_body_is_bounded`, `test_silent_server_is_bounded` (each `deadline` or
  `timeout`, elapsed under deadline plus 0.5 s), `test_slow_resolver_is_bounded`,
  `test_require_local_refuses_before_connect` (a spy on socket creation is never called; the
  server records nothing), `test_plain_http_to_localhost_resolving_to_non_loopback_sends_nothing`
  (URL `http://localhost:<port>`, resolver returns a public address, `require_local=False`:
  `not_local`, no socket created, the key header never leaves the process),
  `test_plain_http_to_loopback_is_allowed`, `test_connects_to_the_checked_address`,
  `test_response_head_over_64_kib_is_invalid_response` (a 70,048-byte head),
  `test_response_head_boundary` (65,536 bytes accepted, 65,537 refused; a 60 KiB head
  followed by a 1 MiB body accepted), `test_body_over_cap_is_invalid_response`,
  `test_redirect_is_returned_not_followed`, `test_connection_refused_is_connect`,
  `test_early_close_is_connect`, `test_invalid_status_line_is_invalid_response`,
  `test_extend_deadline_lets_a_slow_body_finish`, `test_client_emits_no_log_records` (root
  logger at `DEBUG` across all cases: no record), `test_error_text_has_kind_and_status_only`.
  `test_http_client_tls.py` (each uses `make_cert` and a context trusting it, resolver maps
  test names to `127.0.0.1`): `test_certificate_verified_against_configured_name_and_sni_sent`
  (cert for `models.test`, URL `https://models.test:<port>`: success, `sni_names ==
  ["models.test"]`), `test_name_mismatch_is_refused_before_any_request_byte` (cert for
  `other.test`: `tls`, no `RecordedRequest`), `test_untrusted_certificate_is_refused` (default
  context: `tls`), `test_ip_literal_host_checks_ip_san` (`https://127.0.0.1:<port>` with
  an IP SAN succeeds, without it `tls`), `test_client_refuses_a_context_without_hostname_check`,
  `test_stalled_tls_handshake_is_bounded`, `test_trickled_tls_handshake_is_bounded` (both
  `deadline`, elapsed under deadline plus 0.5 s).
- **Done when:** `cd platform && pytest modules/inference/tests/test_http_client.py modules/inference/tests/test_http_client_tls.py -rs` green.

### U5: OpenAI-compatible adapter

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/adapters/openai_compat.py` (new),
  `modules/inference/tests/test_openai_compat.py` (new).
- **Change:** `OpenAICompatAdapter(provider, base_url, http: HttpClient, api_key=None, *,
  require_key)`: `not_configured` without calling `http` when `base_url` is `None` or a
  required key is missing. Headers `Authorization: Bearer <key>` (when set),
  `Content-Type`, `Accept`, `X-AFI-Priority`; `require_local` passed through.
  `chat`: `POST {base}/chat/completions` (`model`, `messages`, `max_tokens`, `temperature`,
  `stream: false`, plus `logprobs`/`top_logprobs` when asked); parse content, usage and
  `choices[0].logprobs.content[0].top_logprobs`. `chat_stream`: `stream: true`,
  `stream_options.include_usage`; parse SSE `data:` lines incrementally; events with empty
  text are not yielded; **after the first complete event carrying text (or `[DONE]`) has
  been parsed, call `response.extend_deadline(stream_deadline)`, then yield it**; final
  `StreamEvent(done=True, ...)`; close in `finally`. `embed`: `POST {base}/embeddings`;
  order by `index`; check count and `dimensions`, finite floats. Status: 2xx parse; 3xx
  `client`; 401/403 `auth`; 408 `timeout`; 429 `rate_limited`; 5xx `server`; other `client`;
  JSON or shape error `invalid_response`. Never a body, header value or key in an exception
  or log line. `get_logger("inference.http")`: one `DEBUG` line per request (provider, model
  name, status, kind, latency).
- **Tests (`ScriptedHttp` stub defined in the test file):**
  `test_chat_builds_the_request_and_parses_text_and_usage`,
  `test_sends_bearer_key_priority_header_and_require_local`,
  `test_top_logprobs_requested_and_parsed`, `test_stream_yields_deltas_then_usage`,
  `test_stream_extends_the_deadline_only_after_the_first_text_event` (no extension after the
  head, nor after an empty role-only event; one extension right before the first text event
  is yielded), `test_stream_closes_the_response_when_abandoned`,
  `test_embed_orders_by_index_and_checks_dimensions`, `test_status_codes_map_to_error_kinds`
  (301, 307, 400, 401, 403, 408, 429, 500, 503),
  `test_malformed_json_and_missing_fields_are_invalid_response`,
  `test_unconfigured_adapter_never_calls_http`,
  `test_error_text_and_logs_never_contain_key_or_body`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_openai_compat.py -rs` green.

### U6: Locality rules and the network audit helper

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/locality.py` (new), `modules/inference/tests/test_locality.py`
  (new), `modules/inference/tests/netaudit.py` (new), `modules/inference/tests/test_netaudit.py` (new).
- **Change:** `locality.py` (pure): `host_is_local_by_name(host, local_hosts)`,
  `effective_clearance(declared, provider, base_url, local_hosts)`,
  `addresses_are_local(host, addresses, local_hosts)` as in the Approach (`ipaddress`;
  IPv4-mapped first; empty or unparsable is not local). `tests/netaudit.py`: `NetworkAudit`
  context manager; the first use installs one process audit hook (`sys.addaudithook`) that,
  while an audit is active, records `AuditEvent(event, thread_id, address)` for
  `socket.getaddrinfo`, `socket.gethostbyname`, `socket.connect`, `socket.connect_ex`;
  helpers `on_thread(thread_id)` and `connects_to(port)`. Docstring: libpq connects outside
  Python's `socket` module; database connections are observed with a SQLAlchemy
  `do_connect` listener.
- **Tests:** `test_locality.py::test_effective_clearance_table` (`fake` keeps
  `confidential` without a URL; `ollama` at `127.0.0.1`, `[::1]`, `localhost` keeps it; at
  `models.example.org` gets `internal`; at `models` gets `internal` unless allow-listed; no
  URL gets `internal`; `lunaroute` stays `internal`; `public` is never raised),
  `test_locality.py::test_addresses_are_local_table` (`127.0.0.1`, `127.255.0.1`, `::1`,
  `::ffff:127.0.0.1` local for any host; `10.0.0.5`, `172.18.0.3`, `192.168.1.2`, `fd00::1`
  only for an allow-listed name; `169.254.169.254`, `0.0.0.0`, `224.0.0.1`,
  `93.184.216.34`, `2001:db8::1` never; a loopback plus public mix is not local; empty is
  not local). `test_netaudit.py::test_records_connect_with_thread_and_address`,
  `::test_records_nothing_outside_the_block`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_locality.py modules/inference/tests/test_netaudit.py -rs` green.

### U7: Decision maths and the in-process fake provider

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/decisions.py` (new), `modules/inference/adapters/fake.py`
  (new), `modules/inference/tests/test_decisions.py` (new),
  `modules/inference/tests/test_fake_adapter.py` (new).
- **Change:** `decisions.py` (pure): `InvalidDecision(ValueError)` (never quotes output);
  `labels(n)`; `instruction(options, mode)` (code-owned English text); `from_logprobs(top,
  labels)` (strip and upper-case tokens; log-sum-exp duplicates; absent labels 0; no label
  or only non-finite gives `InvalidDecision`; max-subtraction normalisation);
  `from_verbalized(text, labels, options)` (one code fence stripped; JSON object with label
  keys, finite values `>= 0`, positive sum, missing labels 0, renormalised; else bare label
  or exact option text one-hot; anything else `InvalidDecision`); `choose(dist, labels,
  options) -> (choice, dist_by_option)` (arg max, earliest on a tie, sum within 1e-9).
  `adapters/fake.py`: `FakeAdapter(script=None)`, provider `fake`; per model name the next
  scripted behaviour (`ok`, `fail:<ErrorKind>`, `reply:<text>`; last repeats; default `ok`);
  deterministic text, logprobs and embeddings from sha256 of the call; `chat_stream` yields
  three text parts then done; `calls` records `(operation, model_name, budget, require_local)`.
  No sleeping, no I/O.
- **Tests:** `test_decisions.py::test_logprobs_two_labels_known_values`,
  `::test_logprobs_combines_space_prefixed_tokens`, `::test_logprobs_without_any_label_is_invalid`,
  `::test_logprobs_extreme_values_do_not_underflow`, `::test_verbalized_json_is_renormalised`,
  `::test_verbalized_bare_label_and_exact_option_are_one_hot`,
  `::test_verbalized_rejects_unknown_key_negative_nan_zero_sum_and_prose`,
  `::test_tie_goes_to_the_earliest_option`, `::test_labels_boundary_26_and_27`,
  `::test_distribution_invariants_hold_for_random_inputs` (seeded, 2000 cases, both paths,
  2 to 26 options). `test_fake_adapter.py::test_ok_is_deterministic`,
  `::test_script_is_consumed_in_order_then_repeats`,
  `::test_fail_raises_provider_error_of_that_kind`, `::test_embed_has_requested_dimensions`,
  `::test_calls_are_recorded`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_decisions.py modules/inference/tests/test_fake_adapter.py -rs` green.

### U8: Cache, bounded by the service

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/cache.py` (new), `modules/inference/tests/test_cache.py`
  (new), `modules/inference/tests/test_cache_redis.py` (new).
- **Change:** `cacheable(operation, level, *, temperature)` is **the** G5 rule.
  `cache_key(*, operation, fingerprint, request_json)` (sha256 hex; no text). `Cache(Protocol)`:
  `get(key)`, `set(key, value, ttl_s)`. `RedisCache(url, *, prefix="afi:inference:v1:",
  socket_timeout_s=0.2)` raises on any Redis error (no swallowing here). `MemoryCache`
  (injectable clock, `gets`/`sets` counters), `NullCache`.
  `BoundedCache(inner, *, breaker_s, clock=time.monotonic)` (R3): one daemon worker thread
  runs `inner` operations; `get(key, *, limit_s)` and `set(key, value, ttl_s, *, limit_s)`
  submit the operation and wait at most `limit_s` (the service passes
  `min(cache_timeout_s, remaining)`); a timeout or an exception is a miss or a skipped write,
  opens the breaker for `breaker_s` and logs once at `WARNING` (`"inference cache bypassed:
  <ClassName or 'timeout'>"`); while the breaker is open, or while the worker is still busy
  with an earlier operation, `inner` is not called at all. Counters `timeouts`, `errors`,
  `bypassed`.
- **Tests:** `test_cache.py::test_cacheable_boundaries` (every level times `generate` at
  temperature 0 and 0.01, `decide`, `embed`, `stream`), `::test_key_has_no_request_text`,
  `::test_key_changes_with_fingerprint`, `::test_memory_cache_expires`,
  `::test_bounded_cache_blocking_get_returns_miss_within_limit` (inner sleeps 5 s; `get`
  returns `None` within `limit_s` plus 0.1 s), `::test_bounded_cache_opens_breaker_and_bypasses`,
  `::test_bounded_cache_busy_worker_bypasses`, `::test_bounded_cache_error_is_a_miss_logged_by_class_name`,
  `::test_slow_redis_name_resolution_is_bounded` (`RedisCache("redis://slow.test:6379/0")`
  with `socket.getaddrinfo` monkeypatched to sleep 2 s, inside `BoundedCache` with limit
  0.2 s: returns within 0.5 s), `::test_trickling_redis_reply_is_bounded` (a local raw socket
  server that answers any command with one byte of `$5\r\nhello\r\n` every 50 ms: returns
  within 0.5 s). `test_cache_redis.py` (`redis` marker, skip without `redis_available()`,
  keys under `afi_test:inference:<uuid>:` deleted in `finally`):
  `::test_round_trip_and_ttl`, `::test_only_cacheable_calls_write_keys`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_cache.py modules/inference/tests/test_cache_redis.py -rs` green with `REDIS_URL` on a live Redis.

### U9: Meter, its writer thread and its table

- **Module:** `modules/inference`, `kernel/tests`
- **Depends on:** U1
- **Files:** `modules/inference/meter.py` (new),
  `modules/inference/migrations/inference_0002_calls.py` (new),
  `kernel/tests/test_migrations_all.py`, `modules/inference/tests/test_meter.py` (new),
  `modules/inference/tests/test_meter_sql.py` (new).
- **Change:** `Outcome = Literal["ok", "failed", "cached", "blocked", "no_model",
  "interrupted"]`; `MeterRow` (`trace_id`, `task`, `operation`, `priority`, `data_level`,
  `provider | None`, `model | None`, `outcome`, `error_kind | None`, `attempt`,
  `input_tokens`, `output_tokens`, `cost_usd`, `latency_ms`, `fallback_used`); `MeterTotal`
  (`task`, `model`, `calls`, `failures`, `input_tokens`, `output_tokens`, `cost_usd`,
  `mean_latency_ms`); `cost_usd(...)` (tokens times price / 1 000 000, 6 places);
  `MeterSink(Protocol)` (`write(rows)`, `totals()`); `MemorySink`; `SqlSink(engine=None, *,
  statement_timeout_ms=2000)` with its own engine when none is given
  (`connect_args={"connect_timeout": 2, "options": f"-c statement_timeout={ms}"}`,
  `pool_size=1`, `pool_timeout=2`), one batched `insert` per `write`.
  `AsyncMeter(sink, *, queue_max=10_000, flush_interval_s=1.0, batch_max=500)`: `record`
  uses `put_nowait`, never blocks or raises, full queue adds to `dropped`; a daemon writer
  started on first use drains every `flush_interval_s` (or when `batch_max` rows wait) and
  calls `sink.write`; an exception adds the batch to `lost` and logs at `WARNING` the class
  name and the count (rate-limited, one per 60 s per counter); `flush(timeout_s)` (also on
  `atexit`, bounded at 2 s); `stats()` (`queued`, `written`, `dropped`, `lost`); `totals()`.
  `NullMeter`. Migration `inference_0002` (down `inference_0001`): table `calls` in schema
  `inference` with `id` BigInteger PK, `recorded_at` timestamptz default `now()`,
  `trace_id` String(32), `task` String(100), `operation` String(16), `priority` String(16),
  `data_level` String(16), `provider` String(16) null, `model` String(100) null, `outcome`
  String(16), `error_kind` String(32) null, `attempt`, `input_tokens`, `output_tokens`,
  `latency_ms` Integer, `cost_usd` Numeric(14, 6), `fallback_used` Boolean; index
  `ix_inference_calls_task_model_recorded_at`; `downgrade()` drops both. Frozen copy of the
  table in `meter.py`. `kernel/tests/test_migrations_all.py`: add
  `"inference": {"alembic_version", "calls"},` to `EXPECTED_RELATIONS`, nothing else.
- **Tests:** `test_meter.py::test_cost_is_computed_by_code`,
  `::test_totals_group_by_task_and_model`, `::test_failures_count_failed_no_model_and_interrupted`,
  `::test_record_never_blocks` (sink sleeping 5 s; 1000 `record` calls within 0.2 s),
  `::test_full_queue_drops_and_counts`, `::test_failing_sink_counts_lost_and_logs`.
  `test_meter_sql.py` (`integration`, `db_available()` skip, temporary migrated database):
  `::test_rows_round_trip_and_totals`, `::test_calls_table_columns_are_exactly_the_metered_fields`,
  `::test_statement_timeout_is_applied`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_meter.py modules/inference/tests/test_meter_sql.py kernel/tests/test_migrations_all.py -rs` green with `DATABASE_URL` on a live PostgreSQL.

### U10: Resilience (retry, backoff, deadlines, fallback)

- **Module:** `modules/inference`
- **Depends on:** U1, U2
- **Files:** `modules/inference/resilience.py` (new), `modules/inference/tests/test_resilience.py` (new).
- **Change:** `ClassPolicy(connect_s, read_s, attempt_s, call_s, max_attempts, backoff_s)`;
  `policy_for(priority, settings)`; `Attempt(model_id, provider, attempt, ok, error_kind,
  latency_ms)`; `ChainOutcome[T](value, served_by, attempts)`.
  `run_chain(models, call, policy, *, started_at, model_id, provider, clock=time.monotonic,
  sleep=time.sleep)`: whole-call deadline `started_at + call_s`; per model and attempt: stop
  when no time remains; `Budget(min(connect_s, rem), min(read_s, rem), now + min(attempt_s,
  rem))`; success returns; `ProviderError` recorded, non-retryable goes to the next model,
  retryable with attempts left sleeps `min(backoff_s * 2 ** (attempt - 1), rem)`; any other
  exception is `unexpected` (class name, `WARNING`) and goes to the next model. One `DEBUG`
  line per attempt (model id, attempt, ok, kind, latency).
- **Tests (fake clock):** `::test_first_model_success_makes_one_attempt`,
  `::test_retryable_error_retries_then_succeeds`,
  `::test_non_retryable_error_goes_straight_to_next_model` (auth, client, invalid_response,
  not_configured, not_local, tls), `::test_backoff_doubles_and_is_capped_by_remaining_time`,
  `::test_max_attempts_one_means_no_retry`, `::test_whole_call_deadline_stops_the_chain`,
  `::test_deadline_counts_from_started_at`, `::test_attempt_budget_never_exceeds_remaining_call_time`,
  `::test_unexpected_exception_falls_back`, `::test_all_failed_returns_none_with_every_attempt`,
  `::test_policy_for_reads_live_and_background_settings`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_resilience.py -rs` green.

### U11: Runtime wiring and the policy gate

- **Module:** `modules/inference`
- **Depends on:** U1, U2, U3, U4, U5, U6, U7, U8, U9
- **Files:** `modules/inference/runtime.py` (new), `modules/inference/gate.py` (new),
  `modules/inference/tests/test_runtime.py` (new), `modules/inference/tests/test_gate.py` (new).
- **Change:**
  - `runtime.py`: `Runtime` dataclass (`registry`, `adapters`, `cache: BoundedCache |
    NullCache`, `meter: AsyncMeter | NullMeter`, `settings`, `base_urls: dict[str, str |
    None]`, `clock`, `sleep`). `runtime()` builds the default once (lock-protected) **with no
    I/O**: registry from `registry_path` with `allow_fake`; one `GuardedHttpClient(is_local=
    lambda h, a: addresses_are_local(h, a, settings.local_host_names))`; adapters `lunaroute`
    (`require_key=True`), `ollama` (`require_key=False`), `fake` only with `allow_fake`;
    `BoundedCache(RedisCache(redis_url, socket_timeout_s=cache_timeout_s), breaker_s=...)`
    when `cache_enabled`, else `NullCache`; `AsyncMeter(SqlSink(...))`,
    `AsyncMeter(MemorySink())` or `NullMeter` per `settings.meter`. `use_runtime(rt)` context
    manager. `describe(rt) -> dict` for health: task and model counts,
    `providers_configured`, `local_destinations` per local-capable provider, `cache`,
    `meter`, `meter_stats`, `not_built`; never a URL or key.
  - `gate.py`: `GateResult(task, level, eligible: list[ModelEntry], require_local: bool)`.
    `gate(rt, request, operation) -> GateResult`, pure: `UnknownTask`; then
    `OperationMismatch`; level from `request.data_level()`; eligible = chain models enabled,
    supporting the operation, with `clearance_allows(effective_clearance(...), level)`;
    `PolicyBlocked(task, level, highest effective clearance)` when the configured chain is
    non-empty and none is cleared; `NoModelAvailable` when none is enabled for the
    operation; `require_local = level not in ("public", "internal")`.
- **Tests:** `test_runtime.py::test_runtime_build_does_no_io` (inside `NetworkAudit`:
  `runtime()` and `describe()` record no event), `::test_adapters_follow_settings` (fake only
  with `allow_fake`; LunaRoute requires a key), `::test_use_runtime_restores_previous`,
  `::test_describe_never_contains_url_or_key`. `test_gate.py::test_check_order_unknown_then_mismatch_then_policy`,
  `::test_policy_boundaries` (levels public, internal, confidential, personal, unlabelled
  against clearances public, internal, confidential: eligible exactly when
  `clearance_allows`), `::test_non_local_ollama_is_capped_at_internal`
  (`https://models.example.org` not eligible for confidential; `http://127.0.0.1:1` is),
  `::test_uncleared_primary_is_skipped_for_cleared_fallback`, `::test_disabled_primary_is_skipped`,
  `::test_no_enabled_model_is_no_model_available`, `::test_require_local_follows_the_level`,
  `::test_gate_does_no_io` (inside `NetworkAudit`, for allowed and refused requests).
- **Done when:** `cd platform && pytest modules/inference/tests/test_runtime.py modules/inference/tests/test_gate.py -rs` green.

### U12: Service calls and health

- **Module:** `modules/inference`
- **Depends on:** U1 to U11
- **Files:** `modules/inference/service.py`, `modules/inference/contract.py` (`health()` only,
  C7), `modules/inference/tests/test_contract.py` (the two stub tests only),
  `modules/inference/tests/test_service.py` (new), `modules/inference/tests/test_stream.py` (new).
- **Change:** `generate`, `stream`, `decide`, `embed`: record `started_at`; `gate(...)`;
  **refusal wrapper** `except PolicyBlocked as exc: _hand_refusal_to_meter(...); raise`
  (builds a `blocked` row and calls `meter.record` only there, R2); cache step per G5 with
  `cache.get(key, limit_s=min(cache_timeout_s, remaining))` and the same for `set`; a hit
  returns the stored result with `usage.cached=True`, zero tokens and cost, stored provider
  and model, a `cached` row. Routing via `run_chain(..., started_at=started_at)` with
  `policy_for(task.priority)`; `ChatCall`/`EmbedCall` carry `require_local` from the gate;
  `usage.fallback_used = served_by != task.model`; cost from the serving model's prices;
  one row per attempt plus `no_model`; `uuid4().hex` trace id. `decide`: the caller's
  messages, then the code-owned `instruction(...)` as the **last** message (role `user`), as
  amended under "Build amendments" (A1 to A3); `InvalidDecision` becomes
  `ProviderError("invalid_response")`; `Decision(..., method=<mode used for this call>)`. `embed`:
  `dimensions` from the chain. `stream`: not a generator function; gates, then `run_chain`
  with a per-model call that opens `chat_stream(..., stream_deadline=started_at + call_s)`
  and pulls the first event within the attempt budget; returns a generator of
  `StreamChunk`s ending with `done=True` and `usage`; a later `ProviderError` or deadline
  raises `StreamInterrupted` (task and kind only) with an `interrupted` row;
  `GeneratorExit` closes the provider stream and records the row. Never cached.
  `list_tasks`/`list_models` from the registry; `transcribe`/`speak` stay
  `NotImplementedError`. `health()`: `ok` with `describe(runtime())`, `down` with the class
  name on any exception; `contract.health()` calls it. Docstrings repeat C8.
- **Tests (`use_runtime` over `FakeAdapter`, `MemoryCache` inside `BoundedCache`,
  `AsyncMeter(MemorySink())`, registries from `tests/helpers.py`):**
  `test_contract.py::test_health_is_ok_and_lists_not_built`,
  `::test_transcribe_and_speak_are_not_built`.
  `test_service.py::test_generate_returns_text_usage_and_trace`,
  `::test_blocked_row_is_handed_to_the_meter_after_the_raise` (a meter spy records
  `sys.exc_info()[0]` when `record` is called: it is `PolicyBlocked`; the caller receives
  the exception; the spy saw exactly one `blocked` row),
  `::test_refusal_waits_on_nothing` (a sink sleeping 5 s and a cache that blocks: a refused
  call returns in under 0.2 s and the cache was not called),
  `::test_fallback_on_retryable_and_non_retryable_failures`,
  `::test_all_models_fail_raises_no_model_available_with_no_payload_in_text`,
  `::test_confidential_call_never_touches_the_cache` (`gets == sets == 0` for confidential,
  unlabelled and a public stream), `::test_public_call_is_served_from_cache_the_second_time`,
  `::test_temperature_above_zero_is_not_cached`, `::test_configuration_change_invalidates_cache`,
  `::test_blocking_cache_does_not_extend_the_call_beyond_its_bound` (inner cache whose `get`
  and `set` block 5 s; `call_s` 1.0: the call returns within `call_s + 1.0`, in practice
  under 0.6 s; a second call within the breaker does not call the inner cache),
  `::test_decide_keys_equal_the_options` (both modes), `::test_invalid_decision_answer_falls_back`,
  `::test_embed_wrong_dimensions_falls_back`, `::test_cost_comes_from_registry_prices`,
  `::test_meter_rows_per_attempt_and_per_outcome` (after `flush()`),
  `::test_slow_meter_store_does_not_delay_the_call` (sink sleeping 3 s: under 0.5 s),
  `::test_meter_failure_does_not_reach_the_caller` (sink raising: success, `lost` grows),
  `::test_list_tasks_and_list_models_come_from_the_registry`,
  `::test_priority_class_selects_the_budget`, `::test_require_local_reaches_the_adapter`.
  `test_stream.py::test_stream_raises_on_the_call_itself`,
  `::test_stream_chunks_then_usage_on_last_chunk`, `::test_stream_falls_back_before_first_chunk`,
  `::test_stream_failure_after_first_chunk_is_interrupted`, `::test_early_close_records_the_call`.
- **Done when:** `cd platform && pytest modules/inference -rs` green.

### U13: End-to-end guarantees over real sockets, and the module documentation

- **Module:** `modules/inference`
- **Depends on:** U3, U4, U5, U6, U8, U9, U11, U12
- **Files:** `modules/inference/tests/openai_fixtures.py` (new),
  `modules/inference/tests/test_guarantees.py` (new),
  `modules/inference/tests/test_guarantees_sql.py` (new), `modules/inference/README.md` (new, French).
- **Change:** tests and documentation only. `openai_fixtures.py`: `openai_handler(behaviours,
  *, reply_header=None)` (a `FakeHTTPServer` handler answering chat, stream and embeddings by
  the JSON `model` field: `ok`, `reply:<text>`, `logprobs:<json>`, `wrong_dims`, or any U4
  behaviour object) and `build_runtime(registry_path, servers, *, local_hosts="",
  meter=None, cache=None, resolver=None, budgets=...)` wiring real `OpenAICompatAdapter`s over
  a real `GuardedHttpClient` (connect 0.3 s, read 0.3 s, attempt 0.6 s, call 1.5 s, one
  attempt, a made-up key). `README.md`: the five stages; changing a model (edit
  `registry.yaml`, restart); settings and env variables; locality, R4 and its consequence for
  Compose model servers; the cache rule and its bound; the meter and its counters; G1 to
  G13; the OpenAI-compatible assumption and the follow-up check for the key holder (shape,
  `logprobs`, streaming with usage, embeddings, priority header, model names, prices); and,
  per R5, the known logging limit: third-party logging configuration is out of the module's
  control, confidential and personal calls never touch the cache, and operators must not
  enable `DEBUG` logging of the Redis client in production.
- **Tests (`test_guarantees.py`):**
  - `test_task_changes_model_by_configuration_only` (G11).
  - `test_provider_failure_falls_back_without_error` (G4): primary 500, 503, 429, 401,
    non-JSON, `Close()`, `Hang()`, `TrickleHeaders()`, `TrickleBody()`, a refused port,
    `reply:maybe` for decide, `wrong_dims` for embed.
  - `test_refusal_path_is_free_of_network_io` (G1): `PolicyBlocked` (confidential,
    unlabelled, personal, decide with unlabelled options on a `lunaroute` task),
    `UnknownTask`, `OperationMismatch`; inside a `NetworkAudit`: no event on the calling
    thread; no `socket.connect` to any fake provider's port from any thread; the servers
    record no request; a recording cache was not called.
  - `test_unconfigured_provider_makes_no_network_request` (G1).
  - `test_remote_ollama_never_receives_confidential_data` (G2).
  - `test_allow_listed_name_resolving_to_a_public_address_is_refused` (G2).
  - `test_http_localhost_resolving_to_a_remote_address_sends_nothing` (G2, R4): LunaRoute at
    `http://localhost:<port>` with a key; the injected resolver maps `localhost` to a public
    address; a public-level call: no `socket.connect` from any thread, the fake server
    (listening on that port of `127.0.0.1`) records nothing; the result is the fallback or
    `NoModelAvailable`; with the resolver mapping to `127.0.0.1` the call succeeds.
  - `test_redirect_is_never_followed` (G2).
  - `test_provider_that_never_replies_is_bounded`, `test_header_trickling_provider_is_bounded`,
    `test_stalled_stream_is_bounded` (G7): under `call_s + 1.0`.
  - `test_stream_trickling_an_incomplete_first_event_falls_back` (G8): primary
    `SseTrickle(b'data: {"choices": [')`, fallback `Sse(...)`: the stream is served by the
    fallback, `fallback_used` true, elapsed under `call_s + 1.0`.
  - `test_no_payload_prompt_or_key_in_logs_or_errors` (G9): root logger at `DEBUG`;
    sentinels in a message, an option, the key, the reply body, a reflected response header
    and an invalid status line; success, fallback, total failure, stream, decide and embed;
    no sentinel in any captured record's message, args or `exc_text`, nor in `str()` or the
    formatted traceback of any exception raised to the test.
  - `test_stream_over_http_with_fallback_before_first_chunk`.
  - `test_database_down_does_not_delay_or_fail_calls` (G10; no service needed, so it runs
    in CI): `SqlSink` at `postgresql+psycopg://x:y@127.0.0.1:1/z`; ten calls return within
    their bound; after `flush()`, `lost >= 10` and a `WARNING` was logged.
  `test_guarantees_sql.py` (`integration`):
  `test_blocked_call_is_recorded_by_the_writer_thread` (real `SqlSink` on a temporary
  migrated database with a `do_connect` listener recording the thread: after `flush()` one
  `blocked` row exists, and no connect happened on the calling thread).
- **Done when:** `cd platform && pytest modules/inference -rs` green with PostgreSQL and Redis
  up; `test_guarantees.py` under 60 s.

## Build amendments (after waves 1 and 2)

Decided by the planner from the implementers' reports; no audit round follows. They bind U12
and U13 and override earlier wording where they differ.

- **A1 Decisions over more than 20 options.** OpenAI-compatible APIs cap `top_logprobs` at
  20. The service asks for `top_logprobs = min(20, number of options)`, and a call with
  more than 20 options on a `logprobs` model uses the **verbalized** path for that call
  (`max_tokens=200, temperature=0`); `Decision.method` reports the path actually used.
  Tests (U12, `test_service.py`): `test_decide_with_20_options_uses_logprobs`,
  `test_decide_over_20_options_uses_verbalized_on_a_logprobs_model`.
- **A2 Which token position.** `ChatReply.top_logprobs` is one `dict[str, float]` per
  generated token. The service passes to `from_logprobs` the **first position whose dict
  holds at least one label** (tokens compared after `strip()` and upper-casing); if no
  position holds one, the answer is invalid (`invalid_response`, fallback). The request
  still uses `max_tokens=1`. Tests: `test_decide_uses_the_first_position_with_a_label`,
  `test_decide_without_a_label_at_any_position_falls_back`.
- **A3 Instruction placement.** The `decisions.instruction(...)` text is the **last**
  message, role `user`, after the caller's messages (the fake adapter reads the options
  from the last message). Test: `test_decide_puts_the_instruction_last`.
- **A4 `run_chain` never raises.** When `value` is `None` (every attempt failed, budget spent,
  or empty chain), the service raises the contract's `NoModelAvailable` with the task name,
  the number of attempts and the error kinds only, and records the `no_model` row. Covered
  by `test_all_models_fail_raises_no_model_available_with_no_payload_in_text`.
- **A5 Cache calls.** `BoundedCache.get/set` always receive `limit_s=min(cache_timeout_s,
  time left in the call)`; if that is `<= 0` the cache is skipped. `cacheable(...)` gets the
  request's `temperature` for `generate` and `None` for `decide` and `embed`. Values are
  JSON strings (`{"provider", "model", "payload"}`), parsed back on a hit; an unparsable
  value is a miss.
- **A6 Meter.** `error_kind` is `ProviderError.kind`, or `unexpected`, never exception text.
  Every test that builds an `AsyncMeter` calls `close()` in a `finally` or fixture.
- **A7 Registry and gate.** The single registry instance lives in `runtime()` (U11). Chains
  include disabled models; the gate filters them.
- **A8 HTTP facts the service and tests rely on.** No `Retry-After` reaches adapters
  (backoff comes from settings). Silence may surface as `timeout` or `deadline`; tests
  accept either. A missing usage counts 0 tokens; a stream ending without `[DONE]` is
  `invalid_response` (before the first chunk: fallback; after it: `StreamInterrupted`).
  Test (U12, `test_stream.py`): `test_stream_ending_without_done_after_first_chunk_is_interrupted`.
- **A9 Image-test stage.** Nothing new is needed beyond the `openssl` command inside the
  platform image (shipped by `python:3.12-slim` through `ca-certificates`); the stage should
  confirm it once with `docker run --rm afi-platform:dev openssl version`.
- **A10 CI coverage of U13.** `test_guarantees.py` needs neither PostgreSQL nor Redis (fake
  servers, `MemoryCache`, `MemorySink`, and an unreachable database URL for the
  database-down test), so it runs in today's CI; only `test_guarantees_sql.py` is
  `integration`.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; contract and port vs kernel settings, dependency, env template; no shared file |
| 2 | U3, U4, U5, U6, U7, U8, U9, U10 | Each depends only on wave 1; file lists disjoint |
| 3 | U11 | Runtime and gate need U3 to U9 |
| 4 | U12 | Service needs U11 and U10; edits `contract.py` and `test_contract.py` after U1 |
| 5 | U13 | End-to-end tests over everything |

## Test strategy

- Three points of truth: R1 to R5, G1 to G13 and C1 to C9 here; the named tests; the code.
  The G-tests are the verification of the audit fixes: they assert at the contract boundary
  what the caller sees, what the fake servers received, what the audit hook and the connect
  listener saw, and what the logs hold.
- From `platform/`: `lint-imports`; `pytest modules/inference kernel -rs`; then `pytest -rs`.
- No test calls a real provider or real DNS: fake servers on `127.0.0.1`, injected
  resolvers for any other name, throwaway certificates made with `openssl` in `tmp_path`.
- Socket-level bounds use real sockets and `time.monotonic()` with margins of at least
  0.5 s; resilience logic uses a fake clock.
- `redis` and `integration` tests skip in CI (no services) and run in the image-test stage.
  Implementers use `DATABASE_URL=postgresql+psycopg://afi:afi_local@localhost:5460/afi` and
  `REDIS_URL=redis://localhost:6390/0`. Nothing needs AFI's data.
- Not covered here: the real LunaRoute shape, `logprobs` support, priority header, model
  names and prices (follow-up check); public CA trust (the default context is used, local
  tests use a trusted throwaway CA).

## Edge cases

- Decide with public messages and unlabelled options: confidential (C2). 26 options
  accepted, 27 refused (C3); a tie goes to the first option.
- Logprobs: space-prefixed and lower-case labels, a missing label (0), no label (invalid),
  extreme negatives. Verbalized: missing label (0), unknown key, negative, NaN, zero sum,
  prose (invalid), a code fence (stripped).
- Locality and transport: `localhost` resolving elsewhere (refused at every level over
  `http`; refused above `internal` over `https`); an allow-listed name resolving to private
  plus public addresses (refused above `internal`); IPv4-mapped loopback (local); the
  metadata address (never local); an allow-listed Compose name over `http` (refused, R4).
- TLS: certificate for another name, untrusted certificate, IP-literal host, stalled or
  trickled handshake.
- Head exactly 65,536 bytes (accepted) and 65,537 (refused); a large body after a large head.
- Primary disabled or uncleared; every model uncleared (`PolicyBlocked`) or disabled
  (`NoModelAvailable`); a chain of one; `max_attempts = 1`; deadline spent before the
  fallback; time spent in the cache counts against the deadline.
- Cache hit after a registry change: a miss. `temperature` 0 cached, 0.01 not.
- A stream whose first event trickles (falls back); a stream stopped by its caller; a
  stream failing after one chunk (`StreamInterrupted`).
- Redis blocking or down: calls continue uncached, the breaker bypasses it. PostgreSQL down
  or slow: calls unaffected, rows counted as `lost`.
- Empty `.env` values for the key and URLs: not configured, no network.

## Project rules

- **Numbers from code.** Cost from tokens and registry prices; probabilities from logprobs or
  validated and renormalised JSON; the choice is the arg max computed by code. C8 forbids
  treating generated text or probabilities as a deadline, penalty, threshold, amount or risk
  score. No business number is produced here.
- **Humans decide.** Not touched: no award, approval, signature, notification or payment.
  C8: a `Decision` never stands in for a person's confirmation.
- **Data protection.** The gate refuses with no I/O; clearance above `internal` needs a local
  destination by configuration and by resolved address (R1); `http` only to verified
  loopback (R4); TLS verified against the configured name; unlabelled counts as confidential
  (messages, embed texts, decide options); personal always refused; confidential and personal
  never reach Redis (G5); no payload in this module's logs, errors or validation errors (G9,
  R5); the meter holds no payload (G13). Pseudonymisation and the outbound scan arrive with #6.
- **Every model call through `inference` by task name.** Requests never name a model.
- **No cross-module import.** `inference` imports only `kernel.*`, its own files, the standard
  library, `h11`, `redis`, `yaml`, `sqlalchemy`, `pydantic`; it does not call `guards`.
- **No API key in the repository.** `LUNAROUTE_API_KEY` as `SecretStr`; empty in
  `.env.example`; the registry forbids unknown fields; tests use a made-up key and throwaway
  certificates generated at test time; nothing secret is committed.
- **Documents and web pages are data.** No page fetched, no redirect followed; callers put
  document text in labelled messages; `decide` is constrained to the options.
- **Citations, languages.** Not touched; the module README is in French.

## Interaction surface

- **Other consumers:** none; nothing outside `modules/inference` imports it.
- **Validation errors (C9):** contract models now raise sanitised `ValidationError`s; no
  caller depends on the input in them. A future FastAPI route that takes these models as a
  body validates through FastAPI's own adapter, not through the overridden constructors; its
  author must not echo the request in a 422 (noted in the README).
- **Health route:** `app/tests/test_api.py:15-18` accepts `ok`; health does no I/O.
- **Module boundaries:** `pyproject.toml:61` independence contract unchanged.
- **Schema:** new table `inference.calls` (`inference_0002`); `EXPECTED_RELATIONS` updated.
- **Settings and env:** `Settings.inference` new; `kernel/tests/test_config.py:49-51` updated.
- **Threads:** per process, one meter writer and one cache worker (daemon); per HTTP request,
  a resolver thread and a watchdog timer.
- **Events, jobs, roles, screens:** none.
- **Concurrent work (#93, branch `issue-72-data-dependent-tests-ci`):** the only shared file
  is `platform/pyproject.toml` (#93: marker text; here: one dependency line and a new
  `package-data` table). `kernel/tests/test_config.py` is not touched by #93. This plan does
  not touch `platform/conftest.py`, `kernel/testing.py`, the root `README.md` or #93's test
  directories. The second pull request to merge rebases.

## Risks and open questions

- No `BLOCKING` question: the scope ruling and R1 to R5 settle the blockers.
- Non-blocking, for the key holder (follow-up check in the pull request): the
  OpenAI-compatible shape at `LUNAROUTE_BASE_URL` (assumed to end in `/v1`), `logprobs`
  (else `decide_mode: verbalized`, no code change), streaming with usage, embeddings and
  their dimension, the priority header, model names and prices (`to_confirm`, prices 0).
- Consequence of R4: a model server reached by a Compose name must use `https`.
- Risk: HTTP/1.1 only, one connection per request (no reuse, so every connection is
  checked). Acceptable at this volume.
- Risk: our own HTTP client is new code on a security boundary; it is kept small, does no
  parsing itself (`h11` parses), and is covered by U4's socket-level tests.
- Non-blocking: no proxy support; add an explicit setting if AFI's network needs one.
- Risk: the whole-call deadlines are guesses; they are settings.
- Open blocker issues: none (#2 is closed).

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` with PostgreSQL and Redis up.
2. Without a key: `docker compose up -d`; `curl localhost:8000/health/inference` shows `ok`,
   counts, `providers_configured` false and meter counters; `python -m kernel.migrations
   upgrade` creates `inference.calls`; a public `proc.legal_qa` call from a shell in the api
   container raises `NoModelAvailable` with no outbound connection, and `failed` rows with
   kind `not_configured` appear in `inference.calls` within a couple of seconds.
3. With a key (follow-up): set `LUNAROUTE_BASE_URL` and `LUNAROUTE_API_KEY`, run one call of
   each operation on public test text, check the shapes listed under Risks.
4. Regression signals: a `test_guarantees.py` failure; health `down`; `lost` or `dropped`
   growing; a provider in a `blocked` row.

## Out of scope

- `transcribe` and `speak` (#13); pseudonymisation and the outbound scanner (#6); Anthropic
  and OpenAI adapters (#16, registry accepts them only disabled); recording and replay (#21);
  concurrency caps, cost dashboard and a contract read of meter totals (#23); an Ollama
  service in Compose and its allow-list value; evaluation sets (ops).

## Design review

Two rounds by Codex `gpt-6.1-sol` at effort `max`, read-only. Two rounds is the project's
cap; this is the final record. The build is verified by the tests named under each guarantee.

### Round 1 (on `739c5af`)

- **Audit verdict:** DO NOT IMPLEMENT. **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:** a remote Ollama bypassed clearance (R1: destination-based clearance,
  resolved-address check, `INFERENCE_LOCAL_HOSTS`); deadlines checked only after body chunks
  were defeated by header trickling (own client with a guarded I/O loop); `httpcore` `DEBUG`
  logs leaked response headers (no HTTP library on the call path); SQL metering contradicted
  the refusal and time-bound guarantees (async meter with its own engine and statement
  timeout); regression edits to `test_contract.py:152-161` and `kernel/tests/test_config.py`
  were missing (now in U1 and U2); empty URL placeholders were unhandled (blank becomes
  `None`); U1 was too large (split).
- **Raised and rejected:** none. Alternative rejected by the planner: forcing `httpcore`
  loggers to `WARNING` (global, undoable configuration).

### Round 2 (on `20d3300`), the last round

- **Audit verdict:** DO NOT IMPLEMENT. **Red team verdict:** DO NOT IMPLEMENT.
- **Rulings applied:** R2 (refusals and metering, restated), R3 (cache inside the deadline),
  R4 (`http` only to verified loopback), R5 (known logging limit), and the ordered fixes.
- **Raised and fixed:**
  - *Metering could precede the refusal* (audit and red team blockers; R2). The `blocked` row
    is built and enqueued only in the service wrapper's `except` path while `PolicyBlocked`
    propagates. G1 now asserts on the calling thread and on provider connections, not on the
    writer's database connection: `test_refusal_path_is_free_of_network_io`,
    `test_blocked_row_is_handed_to_the_meter_after_the_raise`, `test_refusal_waits_on_nothing`,
    `test_blocked_call_is_recorded_by_the_writer_thread`. The "writer does not wake on
    enqueue" claim was dropped.
  - *Redis escaped the deadline* (blockers; R3). `BoundedCache` runs every cache operation on
    a worker thread and waits at most `min(cache_timeout_s, remaining)`, then bypasses the
    cache for `cache_breaker_s`; time spent counts against the call. Tests:
    `test_blocking_cache_does_not_extend_the_call_beyond_its_bound`,
    `test_slow_redis_name_resolution_is_bounded`, `test_trickling_redis_reply_is_bounded`.
  - *The `localhost` exception could expose the key* (major; R4). The client refuses any
    `http` request whose resolved addresses are not all loopback, at every level, before a
    socket exists; the settings no longer couple scheme and host. Tests:
    `test_plain_http_to_localhost_resolving_to_non_loopback_sends_nothing`,
    `test_http_localhost_resolving_to_a_remote_address_sends_nothing`.
  - *The 64 KiB head limit was not enforced by `h11`* (major). The client measures each head
    in its own buffer. Tests: `test_response_head_over_64_kib_is_invalid_response` (70,048
    bytes), `test_response_head_boundary`.
  - *The watchdog missed the TLS handshake* (major). The handshake is driven non-blocking
    with `selectors` under the deadline, and the watchdog is re-targeted to the wrapped
    socket before it starts. Tests: `test_stalled_tls_handshake_is_bounded`,
    `test_trickled_tls_handshake_is_bounded`.
  - *TLS verification against a checked address was deferred* (coordinator). The socket
    connects to the checked address and is wrapped with `server_hostname` = the configured
    host, under a context that must keep `CERT_REQUIRED` and `check_hostname`. Tests in
    `test_http_client_tls.py` with throwaway certificates generated by `openssl`.
  - *A stream could spend the fallback budget before its first event* (major). The adapter
    extends the deadline only after the first complete event carrying text. Tests:
    `test_stream_extends_the_deadline_only_after_the_first_text_event`,
    `test_stream_trickling_an_incomplete_first_event_falls_back`.
  - *Validation errors exposed prompts and options* (audit major, red team major). C9
    sanitises the string and the structured errors of every contract model. Test:
    `test_validation_errors_never_carry_input` (string, `repr`, JSON and `errors()` with input).
  - *Redis logs raw protocol content at `DEBUG`* (audit major; R5). Recorded as a known limit
    in the README; G9 is restated to this module's own loggers and HTTP path, errors and
    validation errors; confidential and personal calls never reach the cache.
  - *`NoDecode` exceeded the declared `pydantic-settings>=2.3`* (minor). Not used:
    `INFERENCE_LOCAL_HOSTS` is a plain string parsed by a property.
  - *U11 exceeded the read budget* (minor). Split into U11 (runtime and gate) and U12
    (service calls), with the end-to-end tests now U13.
- **Raised and rejected:** none.
- **Could not be checked:** behaviour against the real LunaRoute service, and public CA trust
  (left to the follow-up check with the key holder).
