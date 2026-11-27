# Inference module: task registry, LunaRoute adapter, fallback, cache, meter

- **Issue:** #5 (kata `yqew`)
- **Status:** Draft (revised after Codex round 1)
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
deadline, a penalty, a threshold or a risk score. Issue #2 wrote the `inference` contract
(task names, data levels, clearances, typed results, the registry models and the errors).
The service behind it is still a stub, so no product module can call a model yet.

This issue builds that service: a YAML task registry, an adapter for LunaRoute, typed
decisions with a probability per option, per-task fallback, a Redis cache that never sees
confidential or personal calls, a meter per task and model in the module's own schema, and
the live and background priority classes. It is done when a task changes model by editing
the registry only, and a simulated provider failure falls back without an error reaching
the caller.

The scope ruling on the issue (comment of 2026-11-27) bounds the work. No provider key,
no provider documentation and no live call exist where this is built. The LunaRoute
adapter is written against an **OpenAI-compatible HTTP shape, as a stated assumption**,
exercised only against a local fake HTTP server on `127.0.0.1`; a deterministic in-process
provider serves the rest of the suite. Every model in the shipped registry is marked
`to_confirm`. Out of scope: `transcribe` and `speak` (#13), pseudonymisation and the
outbound scanner (#6), the Anthropic and OpenAI adapters (#16), call recording and replay
(#21), concurrency caps and the cost dashboard (#23).

Two rulings by the decision-maker, recorded on #5 after the first audit, bind this plan:

- **R1, locality is a property of the destination.** A provider may be cleared above
  `internal` only when the address it actually connects to is local: the loopback interface,
  or a host named in an explicit allow-list setting, empty by default. Anything else is
  external and capped at `internal`, whatever its name. The check is made on the resolved
  address at connection time, not only on the configured URL; redirects are never followed;
  a misconfiguration fails closed (refused, not sent).
- **R2, metering never weakens a guarantee.** Refusing a call opens no connection of any
  kind, database included, before the refusal reaches the caller. A meter write can neither
  delay a call beyond its time bound nor make it fail; a slow or down meter store loses the
  measurement, which is counted and logged. Blocked calls are still recorded, after the
  refusal is returned.

## Current state

Paths are relative to `platform/` unless they start with `.` or `docs/`.

- `modules/inference/contract.py:15-289`: the contract is real. Requests (`GenerateRequest`
  :51, `DecideRequest` :61, `EmbedRequest` :78) compute `data_level()` with the kernel
  helpers; `Decision` :141 validates that the choice is in the distribution, every
  probability is in [0, 1] and the sum is 1 within 1e-6; `TaskSpec` :178 has `operation`,
  `priority` (`live` | `background`), `model`, `fallbacks`; `ModelSpec` :194 refuses a
  provider outside `LOCAL_PROVIDERS` cleared above `internal` (:202-206).
  `LOCAL_PROVIDERS = {"ollama"}` :38, so today "local" is a provider name, which R1 rejects.
  Errors: `InferenceError` :209, `UnknownTask` :213, `NoModelAvailable` :217,
  `PolicyBlocked(task, level, clearance)` :221. Each public function lazy-imports the
  service (:231-285). `health()` :288 returns `stub_health(...)`.
- `modules/inference/contract.py:61-75`: `DecideRequest.data_level()` looks only at the
  messages. The `options` are sent to the model too but carry no level.
- `modules/inference/tests/test_contract.py:152-161`: two existing tests pin the provider
  rule: every provider except `ollama` is refused above `internal`, and
  `LOCAL_PROVIDERS == {"ollama"}`. They change with C1.
- `modules/inference/tests/test_contract.py:33-41`: `test_health_reports_stub` and
  `test_every_planned_function_is_a_stub` change with C7.
- `modules/inference/service.py:1-37`: every function raises `NotImplementedError`.
- `modules/inference/migrations/inference_0001_schema.py`: root revision, creates the schema
  only; its docstring says tables come as `inference_0002` and later.
- `kernel/data_levels.py:18-39`: `effective_level(None) == "confidential"`,
  `highest_level`, `clearance_allows`. `ModelClearance` has no `personal` value (:12), so a
  personal call is refused by every model.
- `kernel/config.py:42` `RassedSettings` (prefix `RASSED_`), `:65` `Settings`, `:68`
  `database_url`, `:70` `redis_url`, `:76` nested `rassed`, `:116-117`
  `@lru_cache get_settings()`. No `SecretStr` anywhere in the repo.
- `kernel/tests/test_config.py:48-52`: `test_shared_settings_have_no_product_prefix` asserts
  the exact set of `Settings` fields; adding `inference` changes it.
- `.env.example:34-35`: `# Inference gateway ...` and an empty `LUNAROUTE_API_KEY=`; no
  Python code reads it.
- `kernel/telemetry.py:10-17`: `get_logger(name)` returns a child of the `afi` logger. No
  redaction: "no payload in logs" is a convention, tested by caplog in
  `app/tests/test_worker_events.py:200-206`.
- `kernel/events_redis.py:28-29,122`: Redis clients are built inline with
  `redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)`.
- `kernel/db.py:9-13`: `@lru_cache get_engine()` with `connect_timeout` 3 s only, no
  statement timeout. Schema-qualified SQLAlchemy Core tables are the pattern
  (`modules/proc_contracts/adapters/sql.py`, `MetaData(schema=SCHEMA)`); its migration
  `modules/proc_contracts/migrations/proc_contracts_0002_alerts.py` is a frozen copy of the
  table definitions.
- `kernel/tests/test_migrations_all.py:33-37`: `EXPECTED_RELATIONS` gives every owner
  `{"alembic_version"}` and lists extra tables per schema; `inventory_differences` (:70)
  fails on any unexpected or missing relation; a downgrade/upgrade round trip is tested.
- `kernel/testing.py:94` `guarded_engine`, `:125` `temporary_database`, `:165`
  `redis_available`. Integration tests follow
  `modules/proc_contracts/tests/test_stored_alerts_sql.py:17-32`.
- `pyproject.toml:9-25` main dependencies include `uvicorn[standard]`, `pyyaml`, `redis`,
  `pydantic-settings`, `sqlalchemy`; `:30` `httpx` is dev-only. `h11` is already installed
  at runtime as a dependency of `uvicorn` (the test environment holds `h11` 0.16).
  `:37-39` package discovery has no package data. `:61` `modules.inference` is in the
  independence contract.
- `Dockerfile:10-16`: copies `platform/modules` and runs `pip install -e .`, so a YAML file
  next to the module code is present at runtime in the image.
- `docker-compose.yml:1-12`: the platform services load `.env` (`required: false`).
- `.github/workflows/tests.yml:21-24`: CI runs `pip install -e ".[dev]"`, `lint-imports`,
  `pytest -rs`, with no PostgreSQL or Redis: `integration` and `redis` tests skip in CI and
  run in the image-test stage.
- `app/tests/test_api.py:15-18`: every module's `/health/{name}` must answer with a status in
  `ok | degraded | down | stub`.

**What does not exist**

- No caller of `modules.inference` anywhere outside the module: no consumer breaks.
- No outbound HTTP client in runtime code; every `adapters/http.py` in the repo is a FastAPI
  router. No local HTTP server pattern in any test.
- No inference settings, no YAML registry, no table in the `inference` schema.
- No Redis cache helper, no generic Redis key-prefix test helper.
- No pytest timeout plugin and no async test support: time bounds are asserted with
  `time.monotonic()`.
- `guards` is contract only; `modules/guards/service.py` raises `NotImplementedError`
  everywhere. Calling it would break every inference call.
- No Ollama or LunaRoute service in `docker-compose.yml`.

## Approach

One call path, five stages in this order, in `service.py`:

1. **Policy gate**, pure computation, no I/O of any kind. Resolve the task (`UnknownTask`),
   check the operation (`OperationMismatch`), compute the request's level with the kernel
   helpers, and build the **eligible chain**: primary then fallbacks, keeping only models
   that are enabled, support the operation, and whose **effective clearance** (R1, below)
   admits the level. If the configured chain had models but none is cleared, raise
   `PolicyBlocked(task, level, highest effective clearance in the chain)`.
2. **Cache**: only when the G3 rule allows it; Redis, keyed by a hash, every operation
   bounded at 0.2 s, skipped for 30 s after a failure.
3. **Router**: the registry, loaded once per process from YAML, gives the chain and each
   model's provider, provider-side name, decide mode, prices and embedding size.
4. **Resilience**: `run_chain` tries each eligible model in order within the task class's
   budget, retries retryable failures on the same model with backoff, then falls back.
   Only when every model failed does the caller see `NoModelAvailable`.
5. **Meter**: rows are handed to an in-process bounded queue (`put_nowait`, never blocks); a
   background writer thread inserts them into `inference.calls` with its own engine and a
   statement timeout. A full queue or a failing store drops rows, counts them and logs a
   warning; the call never waits for and never fails because of the meter (R2).

### The HTTP path: our own small client, no HTTP library on the call path

Round 1 showed that an HTTP library which reads status lines and headers in its own loop
can be kept busy by a provider that trickles header bytes, so deadline checks placed after
the library returns cannot bound a call; and that `httpcore` logs raw response headers at
`DEBUG`, so a provider that reflects a prompt or key into a header leaks it into logs. Both
are properties of the library, not of our code. The adapter therefore runs on a small client
of our own (`adapters/http_client.py`) built on `socket`, `ssl` and `h11` (a pure HTTP/1.1
state machine that performs no I/O and has no logging; already installed through `uvicorn`):

- **Name resolution** runs in a daemon worker thread and is awaited for at most
  `min(connect_s, remaining)`; a slow resolver gives `timeout`.
- **Destination check (R1)** on the resolved addresses, before any connection, when the
  call requires a local destination; the socket then connects to the **checked address**
  itself (no second resolution, so no rebinding between check and connect).
- **Every blocking socket operation** (connect, TLS handshake, send, receive) gets
  `timeout = min(its own timeout, remaining time to the deadline)`, and the deadline is
  checked **before every receive**, whether the bytes are a status line, a header, an interim
  `1xx` response or body. Because `h11` does no I/O, control returns to our loop after
  every `recv`, so trickling cannot hold it.
- A **watchdog** `threading.Timer` shuts the socket down (`SHUT_RDWR`) when the deadline
  passes, which unblocks any operation still waiting in the kernel (a slow TLS handshake
  included). A shut-down socket gives `deadline`.
- Header block capped at 64 KiB (`h11` `max_incomplete_event_size`), body capped at 4 MiB.
- No redirects (a `3xx` is a `client` error and its `Location` is never read), no proxies,
  no environment variables, no connection reuse (`Connection: close`; one connection per
  request, so every connection is checked).
- The client emits **no log record at all**. The adapter above it logs one `DEBUG` line per
  request with provider, model id, status code, error kind and latency.

Rejected alternative: `httpx`/`httpcore` with a custom network backend and the `httpcore`
loggers set to `WARNING`. Logger levels are global, mutable configuration that any later
`logging.config` call can undo, so they cannot carry a guarantee; and the library's own
header loop would still sit between our deadline checks.

### Locality (R1)

`locality.py` holds two pure functions, one used by the gate and one by the client:

- `effective_clearance(declared, provider, base_url, local_hosts)`: provider `fake` (in
  process, nothing leaves it) keeps its declared clearance; a provider in `LOCAL_PROVIDERS`
  keeps it only when the configured URL's host is a loopback IP literal, `localhost`, or a
  name in `local_hosts`; every other case is capped at `internal`. No resolution happens
  here, so the gate stays free of I/O. A remote Ollama URL therefore never receives a
  confidential call.
- `addresses_are_local(host, addresses, local_hosts)`: true only when **every** resolved
  address is loopback (IPv4 `127.0.0.0/8`, `::1`, IPv4-mapped loopback), or, when `host` is
  in `local_hosts`, every address is loopback or private (RFC 1918, `fc00::/7`) and none is
  link-local, unspecified, multicast or global.

Every request carries `require_local`, set by the service to true when the call's level is
above `internal`, **and defaulting to true** in the port types (fail closed). When it is
true and the resolved addresses are not local, the client raises `not_local` before any
connection. `not_local` is not retryable; the chain moves to the next model.

`INFERENCE_LOCAL_HOSTS` (comma-separated, empty by default) is the allow-list, for example
the Compose service name of a model server in the same stack.

### Adapters

`OpenAICompatAdapter` serves both `lunaroute` and `ollama`, which both expose the
OpenAI-compatible shape (`POST {base}/chat/completions`, `POST {base}/embeddings`, SSE
streaming, `logprobs`/`top_logprobs`). Base URLs and the key come from settings; the key is
a `SecretStr` read from `LUNAROUTE_API_KEY`. An empty value in `.env` counts as absent.
An in-process `FakeAdapter` (provider `fake`, deterministic, scriptable) serves tests and is
refused by the registry loader unless `INFERENCE_ALLOW_FAKE` is true. Providers without an
adapter (`anthropic`, `openai`, `azure`, `cohere`) may appear in the registry only with
`enabled: false`.

### Typed decisions

`decide` labels the options `A`, `B`, ... and adds a code-owned system instruction. A model
whose `decide_mode` is `logprobs` is asked for one token with `top_logprobs`; the
distribution is computed by code (log-sum-exp over the label tokens, renormalised). A model
whose `decide_mode` is `verbalized` (one that only generates text) must answer a JSON object
mapping labels to non-negative numbers, or a bare label, or the exact option text; anything
else is an invalid answer, which counts as a model failure and falls back. In both paths the
**choice is the arg max computed by code**, ties going to the earliest option.
`Decision.method` says which path produced the numbers.

### Priority classes

`live` and `background` each have their own budget (connect timeout, read timeout,
per-attempt deadline, whole-call deadline, attempts per model, backoff), from settings. The
adapter also sends `X-AFI-Priority: live|background` (assumption to confirm with LunaRoute).
Concurrency caps are #23.

### Guards

The `guards` service is a stub, so this module does not call it; the level gate alone
applies, and a `personal` call is always refused because no clearance admits it. #6 inserts
pseudonymisation and the outbound scan into stage 1.

Rejected alternative for the gate: gating against the primary model only. It makes a local
fallback useless for confidential calls and adds no safety, since the eligible chain never
contains an uncleared model either way.

### Contract changes (each one named; everything else in `contract.py` stays)

- **C1** `Provider` gains `"fake"`; `LOCAL_PROVIDERS` becomes `{"ollama", "fake"}` and its
  meaning changes to "providers that may be **declared** above `internal` in the registry";
  the declared clearance is granted only when the destination is local (R1, `locality.py`).
  The module docstring states this. `ModelSpec`'s validator is unchanged in code.
  `test_contract.py:152-161` is updated accordingly.
- **C2** `DecideRequest.options_level: DataLevel | None = None`, and `data_level()` returns
  `highest_level([*message levels, options_level])`. The options are sent to the model;
  unlabelled options count as confidential (fail closed).
- **C3** `DecideRequest.options` gains `max_length=26` (one label letter per option).
- **C4** `Decision.method: Literal["logprobs", "verbalized"] = "verbalized"`.
- **C5** New `OperationMismatch(InferenceError)`: the task exists but its operation does not
  match the function called. `generate` and `stream` both accept a task whose operation is
  `generate` or `stream`.
- **C6** New `StreamInterrupted(InferenceError)`: raised from the iterator when a provider
  fails after the first chunk was delivered (a transparent fallback would repeat text).
- **C7** `health()` delegates to `service.health()` (status `ok` or `down`, never `stub`).
  `PLANNED` is unchanged; `transcribe` and `speak` still raise `NotImplementedError` and are
  listed in `details["not_built"]`.
- **C8** Docstrings on `GenerateResult`, `StreamChunk`, `Decision` and the module: generated
  text and decision probabilities are model output. A caller never parses a deadline,
  penalty, amount, threshold or risk score out of them, and never treats `Decision.choice`
  as an award, approval or any act that needs a person's confirmation.

### Guarantees later modules rely on (each rule has a test that fails if it is broken)

- **G1 Fail closed before any connection of any kind.** A refused call (`UnknownTask`,
  `OperationMismatch`, `PolicyBlocked`, a request that fails validation) resolves no name and
  opens no socket or database connection, in any thread, before the refusal reaches the
  caller; its meter row is written afterwards by the writer thread. An unconfigured provider
  (no base URL, or LunaRoute without a key) fails with `not_configured` without resolving or
  connecting. Unlabelled counts as confidential; personal is always refused.
  Tests: `tests/test_guarantees.py::test_refused_call_opens_no_connection_of_any_kind`
  (a `NetworkAudit` over all threads sees no `socket.getaddrinfo` or `socket.connect`, and the
  meter sink is not called, until the exception is caught; after `flush()` the `blocked` row
  is there), `tests/test_guarantees_sql.py::test_blocked_call_is_recorded_after_the_refusal`
  (`integration`: a SQLAlchemy `do_connect` listener on the meter engine fires only after the
  refusal), `tests/test_guarantees.py::test_unconfigured_provider_makes_no_network_request`.
- **G2 Locality (R1).** A model is used above `internal` only when its destination is local:
  the gate caps a non-local configured host at `internal` without I/O, and the client refuses
  with `not_local`, before connecting, any call above `internal` whose resolved addresses are
  not all local. Redirects are never followed.
  Tests: `tests/test_locality.py::test_effective_clearance_table`,
  `::test_addresses_are_local_table`,
  `tests/test_http_client.py::test_require_local_refuses_before_connect`,
  `tests/test_guarantees.py::test_remote_ollama_never_receives_confidential_data`,
  `::test_allow_listed_name_resolving_to_a_public_address_is_refused`,
  `::test_redirect_is_never_followed`.
- **G3 Fallback without an error reaching the caller.** When the primary fails in any way
  (connection refused, timeout, never replies, trickles, 429, 5xx, 401, non-JSON body, an
  invalid decision answer, a wrong embedding size, `not_local`), a cleared fallback that
  succeeds returns a normal result with `usage.fallback_used = True`. Only when every
  eligible model fails does the caller see `NoModelAvailable`.
  Test: `tests/test_guarantees.py::test_provider_failure_falls_back_without_error`.
- **G4 A confidential or personal call is never cached.** The cache is read and written only
  when the request's level is `public` or `internal` and the operation is `generate` with
  `temperature == 0`, `decide` or `embed`; never for `stream`. For any other call the cache
  object is not touched at all.
  Tests: `tests/test_cache.py::test_cacheable_boundaries`,
  `tests/test_service.py::test_confidential_call_never_touches_the_cache`,
  `tests/test_cache_redis.py::test_only_cacheable_calls_write_keys` (`redis`).
- **G5 A decision is always one of the allowed options, with probabilities that sum to
  one.** The keys of `Decision.probabilities` equal the request's options exactly, every value
  is in [0, 1], the sum is 1 within 1e-9, and the choice is the arg max (earliest on a tie).
  An answer that cannot be mapped onto the options is a model failure, never a result.
  Tests: `tests/test_decisions.py::test_distribution_invariants_hold_for_random_inputs`,
  `tests/test_service.py::test_decide_keys_equal_the_options`.
- **G6 Time bounds.** The whole-call deadline starts when the call enters the service. A call
  returns or raises within its class's whole-call deadline plus 1.0 s, whatever the provider
  or the infrastructure does: a slow resolver, a connection that never completes, a server
  that accepts and never replies, trickles the status line or header bytes, floods interim
  `1xx` responses, trickles the body, or stalls a stream; a slow or down Redis; a slow or down
  meter store.
  Tests: `tests/test_http_client.py::test_trickled_status_line_is_bounded`,
  `::test_trickled_headers_are_bounded`, `::test_interim_response_flood_is_bounded`,
  `::test_trickled_body_is_bounded`, `::test_silent_server_is_bounded`,
  `::test_slow_resolver_is_bounded`; `tests/test_guarantees.py::test_provider_that_never_replies_is_bounded`,
  `::test_header_trickling_provider_is_bounded`, `::test_stalled_stream_is_bounded`;
  `tests/test_service.py::test_slow_meter_store_does_not_delay_the_call`.
- **G7 No payload, prompt or key in any log record or error text.** Every log record emitted
  during a call, by any logger at `DEBUG` and above, and the text of every exception raised
  to the caller, carry only task, model id, provider, status code, error kind, counts and
  latency; never message content, option text, generated text, vectors, response headers,
  the API key or the `Authorization` header.
  Test: `tests/test_guarantees.py::test_no_payload_prompt_or_key_in_logs_or_errors` (the root
  logger at `DEBUG`; sentinels in a message, an option, the key, the reply body, a reflected
  response header and an invalid status line; success, fallback, total failure, stream,
  decide and embed).
- **G8 Metering never weakens a guarantee (R2).** `record` never blocks and never raises; a
  full queue drops rows and a failing or slow store loses them; both are counted
  (`dropped`, `lost`), logged at `WARNING` by class name, and shown in `health()`.
  Tests: `tests/test_meter.py::test_full_queue_drops_and_counts`,
  `::test_failing_sink_counts_lost_and_logs`, `::test_record_never_blocks`,
  `tests/test_service.py::test_slow_meter_store_does_not_delay_the_call`,
  `::test_meter_failure_does_not_reach_the_caller`.
- **G9 A task changes model by configuration only** (the issue's Done when).
  Test: `tests/test_guarantees.py::test_task_changes_model_by_configuration_only`.
- **G10 Stream errors on the call itself.** `stream()` raises `UnknownTask`,
  `OperationMismatch`, `PolicyBlocked` or `NoModelAvailable` when called, before the caller
  iterates; fallback is possible until the first chunk is delivered.
  Test: `tests/test_stream.py::test_stream_raises_on_the_call_itself`.
- **G11 The meter holds no payload.** The `inference.calls` columns are exactly the list in
  U9. Test: `tests/test_meter_sql.py::test_calls_table_columns_are_exactly_the_metered_fields`.

### Settings (in `kernel/config.py`, the repo's one settings file)

A new `InferenceSettings(BaseSettings)` with `env_prefix="INFERENCE_"`, same
`SettingsConfigDict` style as `RassedSettings`, nested in `Settings` as
`inference: InferenceSettings = Field(default_factory=InferenceSettings)`:

| Field | Env | Default |
| --- | --- | --- |
| `registry_file: Path \| None` | `INFERENCE_REGISTRY_FILE` | `None` = the shipped `modules/inference/registry.yaml`; relative resolves against `REPO_ROOT` |
| `lunaroute_base_url: str \| None` | `LUNAROUTE_BASE_URL` (alias) | `None` |
| `lunaroute_api_key: SecretStr \| None` | `LUNAROUTE_API_KEY` (alias) | `None` |
| `ollama_base_url: str \| None` | `OLLAMA_BASE_URL` (alias) | `None` |
| `local_hosts: list[str]` | `INFERENCE_LOCAL_HOSTS`, comma-separated | `[]` |
| `allow_fake: bool` | `INFERENCE_ALLOW_FAKE` | `False` |
| `cache_enabled: bool`, `cache_ttl_s: int` | `INFERENCE_CACHE_ENABLED`, `INFERENCE_CACHE_TTL_S` | `True`, `86400` |
| `meter: Literal["sql", "memory", "off"]` | `INFERENCE_METER` | `"sql"` |
| `meter_queue_max`, `meter_flush_interval_s`, `meter_statement_timeout_ms` | `INFERENCE_METER_*` | `10000`, `1.0`, `2000` |
| `live_connect_s, live_read_s, live_attempt_s, live_call_s, live_max_attempts, live_backoff_s` | `INFERENCE_LIVE_*` | `3, 20, 25, 60, 2, 0.25` |
| `background_connect_s, ..._read_s, ..._attempt_s, ..._call_s, ..._max_attempts, ..._backoff_s` | `INFERENCE_BACKGROUND_*` | `5, 90, 120, 600, 3, 2.0` |

Validators: an empty or blank string becomes `None` for `registry_file`, both base URLs and
the key (so the empty placeholders in `.env.example` mean "not configured"); a base URL must
be `http` or `https` with a host and no user info, query or fragment; the LunaRoute URL must
be `https` unless its host is a loopback IP literal or `localhost` (the key is never sent in
clear); `local_hosts` is split on commas, stripped, lower-cased, empties dropped (use
`NoDecode` so pydantic-settings does not try JSON); every duration `> 0`,
`max_attempts >= 1`, `attempt_s <= call_s`.

### Registry file (`modules/inference/registry.yaml`)

```yaml
version: 1
models:
  - id: lunaroute.chat            # registry id, what tasks and the meter name
    provider: lunaroute
    name: to-confirm-chat         # provider-side model name, to confirm with the key holder
    clearance: internal
    operations: [generate, stream, decide]
    decide_mode: logprobs         # logprobs | verbalized; required for a decide-capable model
    price_in_per_mtok: 0.0        # USD per million tokens, to confirm
    price_out_per_mtok: 0.0
    to_confirm: true
  - id: lunaroute.embed
    provider: lunaroute
    name: to-confirm-embed
    clearance: internal
    operations: [embed]
    dimensions: 1024              # to confirm; required for an embed-capable model
    to_confirm: true
  - id: ollama.chat
    provider: ollama
    name: to-confirm-local-chat
    clearance: confidential       # granted only when OLLAMA_BASE_URL is local (R1)
    operations: [generate, stream, decide]
    decide_mode: verbalized
    to_confirm: true
tasks:
  - {task: proc.legal_qa, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: proc.summarise, operation: generate, priority: background, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: dalila.route, operation: decide, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: proc.embed, operation: embed, priority: background, model: lunaroute.embed}
```

Later modules add their tasks by editing this file. Model entries reuse `ModelSpec` (so the
contract's validator applies); the extras (`decide_mode`, `dimensions`, prices,
`to_confirm`) are held internally by the registry and not exposed by `list_models`.

## Work units

Every path below is relative to `platform/` unless it starts with `.env` or `docs/`. No unit
installs anything; the test environment is provided by the dispatching session. U2 declares
`h11` as a main dependency; it is already installed through `uvicorn`, so nothing new is
needed, but the session may reinstall after wave 1 as usual. No unit uses `httpx` at runtime.

### U1: Contract changes and the adapter port

- **Module:** `modules/inference`
- **Depends on:** none
- **Files:** `modules/inference/contract.py`, `modules/inference/adapters/__init__.py` (new,
  empty), `modules/inference/adapters/base.py` (new), `modules/inference/tests/test_contract.py`.
- **Change:**
  - `contract.py`: apply C1 to C6 and C8 exactly as written in the Approach. Do **not**
    change `health()` (U11 does). Keep the lazy `from modules.inference import service`.
  - `adapters/base.py` (internal port, imported only inside the module):
    - `ErrorKind = Literal["not_configured", "not_local", "connect", "timeout", "deadline",
      "rate_limited", "server", "auth", "client", "invalid_response", "unexpected"]`;
      `RETRYABLE = frozenset({"connect", "timeout", "rate_limited", "server"})`.
    - `class ProviderError(Exception)`: `kind`, `status: int | None`, `retryable` property;
      `__str__` returns `kind` or `f"{kind} status={status}"` and nothing else; the
      constructor takes no free-text message.
    - `@dataclass(frozen=True) class Budget`: `connect_s`, `read_s`, `deadline` (a
      `time.monotonic()` instant); `remaining(now=None) -> float` (never negative);
      `expired(now=None) -> bool`.
    - Pydantic models: `ChatMessage(role, content)`; `ChatCall(model_name, messages,
      max_tokens, temperature, top_logprobs: int | None = None, priority: Priority,
      require_local: bool = True)`; `ChatReply(text, input_tokens=0, output_tokens=0,
      top_logprobs: list[tuple[str, float]] | None = None)`; `StreamEvent(text="",
      done=False, input_tokens: int | None = None, output_tokens: int | None = None)`;
      `EmbedCall(model_name, texts, dimensions: int, priority, require_local: bool = True)`;
      `EmbedReply(vectors, input_tokens=0)`.
    - `class Adapter(Protocol)`: `chat(call, budget) -> ChatReply`;
      `chat_stream(call, budget, *, stream_deadline: float) -> Iterator[StreamEvent]` (the
      budget bounds the wait for the response head; once it has arrived the adapter moves the
      response's deadline to `stream_deadline`, the whole-call deadline, so a long answer is
      not cut at the per-attempt deadline); `embed(call, budget) -> EmbedReply`;
      `close() -> None`.
    - `class HttpResponse(Protocol)`: `status: int`, `content_type: str | None`,
      `iter_bytes() -> Iterator[bytes]`, `read(max_bytes: int) -> bytes` (raises
      `ProviderError("invalid_response")` above the cap), `extend_deadline(deadline: float)`
      (moves the deadline and the watchdog later, never earlier), `close()`; usable as a
      context manager. `class HttpClient(Protocol)`: `post(url: str, headers: list[tuple[str, str]],
      body: bytes, budget: Budget, *, require_local: bool) -> HttpResponse`. U4 implements
      it; U5 consumes it.
- **Tests (`test_contract.py`):** replace `test_external_models_never_cleared_for_confidential`
  (:152) with the same test over `[p for p in get_args(Provider) if p not in LOCAL_PROVIDERS]`
  and replace `test_local_models_can_be_cleared_for_confidential` (:160) with
  `assert LOCAL_PROVIDERS == {"ollama", "fake"}` plus both providers declared
  `confidential`. Add `test_decide_unlabelled_options_make_the_call_confidential`,
  `test_decide_refuses_27_options_accepts_26`, `test_decision_method_defaults_to_verbalized`,
  `test_operation_mismatch_and_stream_interrupted_are_inference_errors`. Keep the two stub
  tests (U11 replaces them).
- **Done when:** `cd platform && pytest modules/inference -rs` green and `lint-imports` green.

### U2: Settings, dependency, environment template

- **Module:** `kernel/config.py`
- **Depends on:** none
- **Files:** `kernel/config.py`, `kernel/tests/test_config.py`, `pyproject.toml`,
  `../.env.example`, `modules/inference/tests/test_settings.py` (new).
- **Change:**
  - `kernel/config.py`: add `InferenceSettings` per the Settings table and its validators,
    nested as `Settings.inference`. Add a `registry_path` property returning
    `REPO_ROOT / "platform/modules/inference/registry.yaml"` when `registry_file` is `None`
    (the kernel must not import `modules`), else `resolve(registry_file)`.
  - `kernel/tests/test_config.py`: add `"inference"` to the field set asserted at :49-51.
    Nothing else.
  - `pyproject.toml`, **minimal additive edits only** (the open pull request #93 changes
    pytest marker text in this file): add `"h11>=0.14",` to `[project].dependencies`, and add
    a `[tool.setuptools.package-data]` table with `"modules.inference" = ["registry.yaml"]`.
    Touch no other line.
  - `.env.example`: after `LUNAROUTE_API_KEY=`, add empty `LUNAROUTE_BASE_URL=`,
    `OLLAMA_BASE_URL=`, `INFERENCE_LOCAL_HOSTS=`, and a commented `# INFERENCE_REGISTRY_FILE=`.
- **Tests (`test_settings.py`, building `Settings(_env_file=None)` under monkeypatched env):**
  `test_key_is_secret_and_absent_from_repr_and_dump`,
  `test_empty_values_count_as_absent` (`LUNAROUTE_API_KEY=""`, `LUNAROUTE_BASE_URL=""`,
  `OLLAMA_BASE_URL=""`, `INFERENCE_REGISTRY_FILE=""` all give `None`; the `.env.example`
  values parse without error), `test_lunaroute_url_must_be_https_except_loopback`,
  `test_base_url_rejects_userinfo_query_fragment_and_other_schemes`,
  `test_local_hosts_parse_from_commas` (`""` gives `[]`, `" Models , llm "` gives
  `["models", "llm"]`), `test_attempt_deadline_cannot_exceed_call_deadline`,
  `test_default_registry_path_points_at_the_shipped_file`.
- **Done when:** `cd platform && pytest kernel modules/inference/tests/test_settings.py -rs` green.

### U3: Registry loader and the shipped registry

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/registry.py` (new), `modules/inference/registry.yaml` (new),
  `modules/inference/tests/helpers.py` (new), `modules/inference/tests/test_registry.py` (new).
- **Change:**
  - `registry.py`: `class RegistryError(InferenceError)` (from the module's own `contract`).
    `class ModelEntry(BaseModel, extra="forbid")`: `spec: ModelSpec`,
    `decide_mode: Literal["logprobs", "verbalized"] | None`, `dimensions: int | None` (> 0),
    `price_in_per_mtok: float = 0` (>= 0), `price_out_per_mtok: float = 0` (>= 0),
    `to_confirm: bool = True`; properties `id`, `provider`, `name`, `clearance`. The YAML
    entry is flat; the loader splits it. `class Registry`: `tasks`, `models`, `version`;
    `task(name)` (raises the contract's `UnknownTask`), `chain(name)` (primary then
    fallbacks), `fingerprint(name)` (sha256 hex of the canonical JSON of the task spec and
    every chain entry), `list_tasks()`, `list_models()` (sorted).
    `load_registry(path, *, allow_fake, adapter_providers=frozenset({"lunaroute", "ollama", "fake"}))`:
    `yaml.safe_load`, Pydantic validation with `extra="forbid"` at every level, then refuse
    with `RegistryError` (naming ids only, never file content) when: `version != 1`;
    duplicate model id or task name; unknown model or fallback; a chain model lacks the
    task's operation; an embed chain has a model without `dimensions` or two different
    `dimensions`; a decide chain has a model without `decide_mode`; provider `fake` while
    `allow_fake` is false; an enabled model whose provider is not in `adapter_providers`.
  - `registry.yaml`: exactly the file in the Approach.
  - `tests/helpers.py`: `write_registry(tmp_path, models, tasks) -> Path`;
    `fake_model(id, name=None, clearance="confidential", operations=("generate", "stream",
    "decide", "embed"), decide_mode="logprobs", dimensions=8, **extra) -> dict`;
    `http_model(id, provider="lunaroute", name=None, clearance="internal", **extra) -> dict`.
    Used by U11 and U12.
- **Tests (`test_registry.py`):** `test_shipped_registry_loads_and_every_model_is_to_confirm`,
  `test_shipped_registry_has_no_fake_model`, one refusal test per rule
  (`test_refuses_unknown_fallback`, `test_refuses_duplicate_task`,
  `test_refuses_operation_not_supported_by_chain_model`,
  `test_refuses_embed_chain_with_mixed_dimensions`, `test_refuses_decide_model_without_mode`,
  `test_refuses_fake_unless_allowed`, `test_refuses_enabled_model_without_adapter` (and the
  same entry with `enabled: false` loads), `test_refuses_lunaroute_declared_confidential`,
  `test_refuses_unknown_field` (an `api_key:` field), `test_refuses_wrong_version`),
  `test_fingerprint_changes_when_model_changes`, `test_unknown_task_raises_unknown_task`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_registry.py -rs` green.

### U4: Guarded HTTP client and the fake HTTP server

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/adapters/http_client.py` (new),
  `modules/inference/tests/fake_http_server.py` (new),
  `modules/inference/tests/test_http_client.py` (new).
- **Change:**
  - `GuardedHttpClient(*, is_local: Callable[[str, list[str]], bool], resolver=socket.getaddrinfo,
    max_header_bytes=65_536, max_body_bytes=4_194_304)`, implementing `HttpClient` from U1
    exactly as described under "The HTTP path" in the Approach. Steps of `post`:
    1. parse the URL (`http` or `https` only, else `client`); `deadline` if the budget has
       expired;
    2. resolve `host, port` with `resolver` in a daemon thread, awaited for
       `min(budget.connect_s, remaining)` (`timeout` if it does not return, `connect` on
       `OSError`); keep the addresses in resolver order;
    3. if `require_local` and not `is_local(host, addresses)`: raise `not_local`; no socket
       is created;
    4. connect to each address in turn with `socket.create_connection((ip, port),
       timeout=min(connect_s, remaining))`; `connect` if none succeeds;
    5. start the watchdog `threading.Timer(remaining, shutdown)`; `shutdown` sets a flag and
       calls `sock.shutdown(socket.SHUT_RDWR)`, ignoring `OSError`;
    6. for `https`: `ssl.create_default_context().wrap_socket(sock, server_hostname=host)`
       with `settimeout(min(connect_s, remaining))` (certificate checks stay on);
    7. send with `h11.Connection(h11.CLIENT, max_incomplete_event_size=max_header_bytes)`:
       `POST`, target path plus query, headers `Host`, `Content-Length`,
       `Connection: close`, then the given headers, then the body;
    8. receive until an `h11.Response`: before every `recv`, raise `deadline` if expired; set
       `settimeout(min(read_s, remaining))`; `recv(65_536)`; feed `h11`; skip
       `InformationalResponse` events; an `h11.RemoteProtocolError` (including a header block
       over the cap) gives `invalid_response`;
    9. return a response object whose `iter_bytes()` continues the same guarded loop for
       `Data` events until `EndOfMessage`, counts bytes against `max_body_bytes`, and gives
       `connect` on an early close; `extend_deadline` cancels and restarts the watchdog at the
       later instant and the receive loop uses the new deadline; `close()` cancels the
       watchdog and closes the socket.
    Mapping: a socket timeout after the deadline, or any error after the watchdog fired, is
    `deadline`; other socket timeouts are `timeout`; `OSError` and `ssl.SSLError` are
    `connect`. Every raise uses `from None`. The client never logs and never reads or returns
    a `Location` header; `3xx` is returned as a status for the adapter to classify.
  - `tests/fake_http_server.py`: `FakeHTTPServer(handler)`, a raw-socket threaded server on
    `127.0.0.1` with an ephemeral port (`base_url` = `http://127.0.0.1:<port>`), daemon
    threads, a stop event, and `stop()` returning within 1 s even with hanging handlers. It
    reads each request (head plus `Content-Length` body), records `RecordedRequest(method,
    path, headers, body, json)` in `requests`, then plays the behaviour returned by
    `handler(request)`: `Respond(status, headers=(), body=b"", chunked=False)`, `Hang()`,
    `TrickleStatus()` (one byte of `HTTP/1.1 200 OK` every 50 ms, forever),
    `TrickleHeaders()` (a full status line, then header bytes every 50 ms, forever),
    `InterimFlood()` (`HTTP/1.1 100 Continue` blocks every 50 ms, forever), `TrickleBody()`
    (headers with a large `Content-Length`, then one body byte every 50 ms), `Close()`,
    `Sse(events: list[bytes], then: Literal["done", "stall", "break"])`, `Raw(data: bytes)`
    (arbitrary bytes, for an invalid status line). `handler` defaults to `Respond(200)`.
- **Tests (`test_http_client.py`, against `FakeHTTPServer`, `is_local` permissive unless
  stated, budgets connect 0.3 s, read 0.3 s, deadline 0.6 s):**
  `test_posts_body_and_headers_and_reads_json_response`, `test_chunked_body_is_decoded`,
  `test_trickled_status_line_is_bounded`, `test_trickled_headers_are_bounded`,
  `test_interim_response_flood_is_bounded`, `test_trickled_body_is_bounded`,
  `test_silent_server_is_bounded` (each: `deadline` or `timeout`, elapsed under deadline
  plus 0.5 s), `test_slow_resolver_is_bounded` (a resolver that sleeps 5 s gives `timeout`
  within connect plus 0.5 s), `test_require_local_refuses_before_connect` (a resolver
  returning a public address and `is_local` false: `not_local`, the server records zero
  requests, a spy `create_connection` is never called),
  `test_connects_to_the_checked_address` (the resolver is called once; the connection goes to
  the address it returned), `test_header_block_over_cap_is_invalid_response`,
  `test_body_over_cap_is_invalid_response`, `test_redirect_is_returned_not_followed` (a
  307 to a second server: status 307, the second server records nothing),
  `test_connection_refused_is_connect`, `test_early_close_is_connect`,
  `test_extend_deadline_lets_a_slow_body_finish` (deadline 0.6 s extended to 2 s after the
  head; a body trickled over 1 s completes; a second extension to an earlier instant is
  ignored),
  `test_invalid_status_line_is_invalid_response`,
  `test_client_emits_no_log_records` (caplog at `DEBUG` on the root logger over all the
  cases above sees no record), `test_error_text_has_kind_and_status_only`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_http_client.py -rs` green.

### U5: OpenAI-compatible adapter

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/adapters/openai_compat.py` (new),
  `modules/inference/tests/test_openai_compat.py` (new).
- **Change:**
  - `OpenAICompatAdapter(provider: str, base_url: str | None, http: HttpClient,
    api_key: SecretStr | None = None, *, require_key: bool)`. If `base_url` is `None`, or
    `require_key` and the key is `None`, every method raises `not_configured` without
    calling `http`. LunaRoute is built with `require_key=True`, Ollama with `False`.
  - Headers: `Authorization: Bearer <key>` when a key is set, `Content-Type:
    application/json`, `Accept`, `X-AFI-Priority: <priority>`. `require_local` is passed
    through from the call.
  - `chat`: `POST {base_url}/chat/completions` with `{"model", "messages", "max_tokens",
    "temperature", "stream": false}` plus `"logprobs": true, "top_logprobs": n` when asked;
    parse `choices[0].message.content`, `usage.prompt_tokens`, `usage.completion_tokens`, and
    `choices[0].logprobs.content[0].top_logprobs[*].{token, logprob}`.
  - `chat_stream`: `"stream": true, "stream_options": {"include_usage": true}`; parse SSE
    `data:` lines incrementally from `iter_bytes()` after calling
    `response.extend_deadline(stream_deadline)`, stop at `data: [DONE]`, yield
    `StreamEvent(text=delta)` per content delta and a final `StreamEvent(done=True, ...)`;
    close the response in a `finally`.
  - `embed`: `POST {base_url}/embeddings` with `{"model", "input"}`; order by `index`; check
    the count and `call.dimensions` finite floats, else `invalid_response`.
  - Status mapping: 2xx parse; 3xx `client` (redirects are never followed); 401 and 403
    `auth`; 408 `timeout`; 429 `rate_limited`; 5xx `server`; other `client`; a JSON or shape
    error `invalid_response`. Never put a body, a header value or the key into an exception
    or a log line.
  - Logging: `get_logger("inference.http")`, one `DEBUG` line per request: provider, model
    name, status, error kind, latency in ms.
- **Tests (`test_openai_compat.py`, with a `ScriptedHttp` stub implementing `HttpClient`,
  defined in the test file, that records calls and returns scripted statuses and bodies):**
  `test_chat_builds_the_request_and_parses_text_and_usage`,
  `test_sends_bearer_key_and_priority_header_and_require_local`,
  `test_top_logprobs_requested_and_parsed`, `test_stream_yields_deltas_then_usage`,
  `test_stream_closes_the_response_when_abandoned`, `test_stream_extends_the_deadline_after_the_head`, `test_embed_orders_by_index_and_checks_dimensions`,
  `test_status_codes_map_to_error_kinds` (parametrised 301, 307, 400, 401, 403, 408, 429,
  500, 503), `test_malformed_json_and_missing_fields_are_invalid_response`,
  `test_unconfigured_adapter_never_calls_http` (no base URL; LunaRoute without a key),
  `test_error_text_and_logs_never_contain_key_or_body` (caplog at `DEBUG`).
- **Done when:** `cd platform && pytest modules/inference/tests/test_openai_compat.py -rs` green.

### U6: Locality rules and the network audit helper

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/locality.py` (new), `modules/inference/tests/test_locality.py`
  (new), `modules/inference/tests/netaudit.py` (new), `modules/inference/tests/test_netaudit.py` (new).
- **Change:**
  - `locality.py` (pure, no I/O): `host_is_local_by_name(host, local_hosts) -> bool`
    (loopback IP literal, `localhost`, or a name in `local_hosts`, compared lower-cased
    without a trailing dot); `effective_clearance(declared, provider, base_url, local_hosts)
    -> ModelClearance` and `addresses_are_local(host, addresses, local_hosts) -> bool`
    exactly as in the Approach (use `ipaddress`; map IPv4-mapped IPv6 to IPv4 first; an
    empty address list is not local; an unparsable address is not local).
  - `tests/netaudit.py`: `NetworkAudit` context manager. The first use installs one process
    audit hook (`sys.addaudithook`) that, while any audit is active, records
    `(event, thread name)` for `socket.getaddrinfo`, `socket.gethostbyname`,
    `socket.connect` and `socket.connect_ex`. `events` lists what was seen inside the block.
    Its docstring notes that libpq (PostgreSQL) connects outside Python's `socket` module,
    so database connections are observed with a SQLAlchemy `do_connect` listener instead.
- **Tests:** `test_locality.py`: `test_effective_clearance_table` (parametrised: `fake`
  keeps `confidential` without a URL; `ollama` on `http://127.0.0.1:11434`, `http://[::1]:1`,
  `http://localhost:1` keeps it; on `https://models.example.org` gets `internal`; on
  `http://models:11434` gets `internal` unless `models` is in `local_hosts`; on no URL gets
  `internal`; `lunaroute` declared `internal` stays `internal`; a declared `public` is never
  raised), `test_addresses_are_local_table` (`127.0.0.1`, `127.255.0.1`, `::1`,
  `::ffff:127.0.0.1` local for any host; `10.0.0.5`, `172.18.0.3`, `192.168.1.2`,
  `fd00::1` local only for an allow-listed name; `169.254.169.254`, `0.0.0.0`, `224.0.0.1`,
  `93.184.216.34`, `2001:db8::1` never; a mix of one loopback and one public address is not
  local; an empty list is not local). `test_netaudit.py`:
  `test_records_connect_from_another_thread`, `test_records_nothing_outside_the_block`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_locality.py modules/inference/tests/test_netaudit.py -rs` green.

### U7: Decision maths and the in-process fake provider

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/decisions.py` (new), `modules/inference/adapters/fake.py`
  (new), `modules/inference/tests/test_decisions.py` (new),
  `modules/inference/tests/test_fake_adapter.py` (new).
- **Change:**
  - `decisions.py` (pure): `class InvalidDecision(ValueError)` (message never contains model
    output); `labels(n)` (`A`..`Z`, `ValueError` above 26); `instruction(options, mode)`
    (code-owned English system text listing `A. <option>` lines; `logprobs`: "answer with the
    single letter only"; `verbalized`: "answer only with a JSON object mapping every letter
    to a probability"); `from_logprobs(top, labels)` (match tokens after `strip()` and
    upper-casing; combine duplicates with log-sum-exp; absent labels get 0; no label, or a
    non-finite logprob only, gives `InvalidDecision`; normalise with max subtraction);
    `from_verbalized(text, labels, options)` (strip one code fence; a JSON object with label
    keys (case-insensitive), finite values `>= 0`, positive sum, missing labels at 0,
    renormalised; else a bare label or the exact text of one option (case-folded, stripped)
    gives one-hot; anything else, unknown keys, negatives, NaN or a zero sum gives
    `InvalidDecision`); `choose(dist_by_label, labels, options) -> (choice, dist_by_option)`
    (arg max, earliest on a tie, re-normalised so the sum is within 1e-9 of 1).
  - `adapters/fake.py`: `FakeAdapter(script: dict[str, list[str]] | None = None)`,
    `provider = "fake"`. Keyed by `call.model_name`, the next scripted behaviour is consumed
    (the last repeats; default `ok`): `ok`, `fail:<ErrorKind>`, `reply:<text>`. `ok` replies
    are deterministic (text `"fake:<model_name>:" + sha256(canonical call JSON)[:12]`;
    logprobs per letter from the same hash; embeddings of `call.dimensions` floats in
    [-1, 1] from the hash of each text; usage `chars // 4`). `chat_stream` yields the text in
    3 parts then a done event. `calls` records `(operation, model_name, budget)`. No sleeping,
    no I/O.
- **Tests:** `test_decisions.py`: `test_logprobs_two_labels_known_values` (`ln 0.75`,
  `ln 0.25`), `test_logprobs_combines_space_prefixed_tokens`,
  `test_logprobs_without_any_label_is_invalid`, `test_logprobs_extreme_values_do_not_underflow`
  (`-1000`, `-1001`), `test_verbalized_json_is_renormalised`,
  `test_verbalized_bare_label_and_exact_option_are_one_hot`,
  `test_verbalized_rejects_unknown_key_negative_nan_zero_sum_and_prose`,
  `test_tie_goes_to_the_earliest_option`, `test_labels_boundary_26_and_27`,
  `test_distribution_invariants_hold_for_random_inputs` (seeded `random.Random(7)`, 2000
  cases, both paths, 2 to 26 options). `test_fake_adapter.py`: `test_ok_is_deterministic`,
  `test_script_is_consumed_in_order_then_repeats`, `test_fail_raises_provider_error_of_that_kind`,
  `test_embed_has_requested_dimensions`, `test_calls_are_recorded`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_decisions.py modules/inference/tests/test_fake_adapter.py -rs` green.

### U8: Cache

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/cache.py` (new), `modules/inference/tests/test_cache.py`
  (new), `modules/inference/tests/test_cache_redis.py` (new).
- **Change:** `cacheable(operation, level, *, temperature) -> bool` is **the** G4 rule.
  `cache_key(*, operation, fingerprint, request_json) -> str` (sha256 hex of the three joined
  with `\x1f`; no request text in the key). `class Cache(Protocol)`: `get(key) -> bytes | None`,
  `set(key, value, ttl_s) -> None`. `RedisCache(url, *, prefix="afi:inference:v1:",
  timeout_s=0.2, breaker_s=30.0, clock=time.monotonic)`: client built lazily with
  `socket_connect_timeout` and `socket_timeout` at `timeout_s`; any Redis error is a miss or
  a skipped write, logged once at `WARNING` as `"inference cache unavailable: <ClassName>"`,
  and opens the breaker: no Redis operation at all for `breaker_s`. `MemoryCache` (expiry
  from an injectable clock, `gets` and `sets` counters) and `NullCache`.
- **Tests:** `test_cache.py`: `test_cacheable_boundaries` (every level times `generate` at
  temperature 0 and 0.01, `decide`, `embed`, `stream`), `test_key_has_no_request_text`,
  `test_key_changes_with_fingerprint`, `test_memory_cache_expires`,
  `test_unreachable_redis_is_a_fast_miss` (`redis://127.0.0.1:1/0`; get and set return within
  0.6 s, nothing raised), `test_breaker_skips_redis_after_a_failure` (a second get within
  `breaker_s` makes no connection attempt; after it, one attempt). `test_cache_redis.py`
  (`redis` marker, skip without `redis_available()`, keys under `afi_test:inference:<uuid>:`
  deleted in a `finally`): `test_round_trip_and_ttl`, `test_only_cacheable_calls_write_keys`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_cache.py modules/inference/tests/test_cache_redis.py -rs` green with `REDIS_URL` pointing at a live Redis.

### U9: Meter, its writer thread and its table

- **Module:** `modules/inference`, `kernel/tests`
- **Depends on:** U1
- **Files:** `modules/inference/meter.py` (new),
  `modules/inference/migrations/inference_0002_calls.py` (new),
  `kernel/tests/test_migrations_all.py`, `modules/inference/tests/test_meter.py` (new),
  `modules/inference/tests/test_meter_sql.py` (new).
- **Change:**
  - `meter.py`: `Outcome = Literal["ok", "failed", "cached", "blocked", "no_model",
    "interrupted"]`. `MeterRow(BaseModel)`: `trace_id`, `task`, `operation`, `priority`,
    `data_level`, `provider | None`, `model | None`, `outcome`, `error_kind | None`,
    `attempt`, `input_tokens`, `output_tokens`, `cost_usd`, `latency_ms`, `fallback_used`.
    `MeterTotal(BaseModel)`: `task`, `model`, `calls`, `failures` (`failed`, `no_model`,
    `interrupted`), `input_tokens`, `output_tokens`, `cost_usd`, `mean_latency_ms`.
    `cost_usd(input_tokens, output_tokens, price_in_per_mtok, price_out_per_mtok)` (tokens
    times price divided by 1 000 000, rounded to 6 places).
    `class MeterSink(Protocol)`: `write(rows) -> None`, `totals() -> list[MeterTotal]`.
    `MemorySink`; `SqlSink(engine: Engine | None = None, *, statement_timeout_ms=2000)` with a
    Core `Table("calls", MetaData(schema=SCHEMA), ...)`; when no engine is given it builds its
    **own** engine from `get_settings().database_url` with `connect_args={"connect_timeout":
    2, "options": f"-c statement_timeout={statement_timeout_ms}"}`, `pool_size=1`,
    `pool_timeout=2`; `write` is one `insert` of the batch in `engine.begin()`.
    `class AsyncMeter(sink, *, queue_max=10_000, flush_interval_s=1.0, batch_max=500)`:
    `record(rows)` uses `queue.put_nowait` and never blocks or raises; a full queue drops the
    rows and adds them to `dropped`; a daemon writer thread, started on first use, wakes every
    `flush_interval_s` (not on enqueue), drains up to `batch_max` rows and calls
    `sink.write`; any exception adds the batch to `lost` and logs at `WARNING` the class name
    and the count. Warnings are rate-limited to one per 60 s per counter. `flush(timeout_s)`
    drains synchronously for tests and shutdown (registered with `atexit`, bounded at 2 s);
    `stats() -> dict` with `queued`, `written`, `dropped`, `lost`; `totals()` delegates.
    `NullMeter` (counts nothing, writes nothing).
  - `inference_0002_calls.py`: `revision = "inference_0002"`, `down_revision =
    "inference_0001"`; `op.create_table("calls", ..., schema="inference")` with `id`
    (BigInteger, PK, autoincrement), `recorded_at` (timestamptz, server default `now()`),
    `trace_id` String(32), `task` String(100), `operation` String(16), `priority` String(16),
    `data_level` String(16), `provider` String(16) nullable, `model` String(100) nullable,
    `outcome` String(16), `error_kind` String(32) nullable, `attempt` Integer,
    `input_tokens` Integer, `output_tokens` Integer, `cost_usd` Numeric(14, 6), `latency_ms`
    Integer, `fallback_used` Boolean; index `ix_inference_calls_task_model_recorded_at`.
    `downgrade()` drops the index and the table. A frozen copy of `meter.py`'s table.
  - `kernel/tests/test_migrations_all.py`: add `"inference": {"alembic_version", "calls"},`
    to `EXPECTED_RELATIONS`. Nothing else.
- **Tests:** `test_meter.py`: `test_cost_is_computed_by_code`,
  `test_totals_group_by_task_and_model`, `test_failures_count_failed_no_model_and_interrupted`,
  `test_record_never_blocks` (a sink that sleeps 5 s; 1000 `record` calls return within
  0.2 s), `test_full_queue_drops_and_counts` (`queue_max=3`), `test_failing_sink_counts_lost_and_logs`
  (WARNING with class name and count, no row content), `test_writer_does_not_wake_on_enqueue`
  (with `flush_interval_s=60`, a recording sink is not called within 0.3 s of `record`;
  `flush()` then writes). `test_meter_sql.py` (`integration`, `db_available()` skip,
  `temporary_database` + `guarded_engine` + `migrations.upgrade(engine=...)`):
  `test_rows_round_trip_and_totals`, `test_calls_table_columns_are_exactly_the_metered_fields`,
  `test_statement_timeout_is_applied` (`SHOW statement_timeout` on the sink's engine gives
  the configured value).
- **Done when:** `cd platform && pytest modules/inference/tests/test_meter.py modules/inference/tests/test_meter_sql.py kernel/tests/test_migrations_all.py -rs` green with `DATABASE_URL` pointing at a live PostgreSQL.

### U10: Resilience (retry, backoff, deadlines, fallback)

- **Module:** `modules/inference`
- **Depends on:** U1, U2
- **Files:** `modules/inference/resilience.py` (new), `modules/inference/tests/test_resilience.py` (new).
- **Change:** `@dataclass(frozen=True) class ClassPolicy`: `connect_s`, `read_s`,
  `attempt_s`, `call_s`, `max_attempts`, `backoff_s`. `policy_for(priority, settings:
  InferenceSettings)`. `Attempt` (`model_id`, `provider`, `attempt`, `ok`, `error_kind`,
  `latency_ms`); `ChainOutcome[T]` (`value`, `served_by`, `attempts`).
  `run_chain(models, call, policy, *, started_at, model_id, provider, clock=time.monotonic,
  sleep=time.sleep)`: the whole-call deadline is `started_at + call_s` (`started_at` is when
  the service received the call, so cache time counts); for each model and each attempt up to
  `max_attempts`: stop if the remaining whole-call time is `<= 0`; build
  `Budget(connect_s=min(connect_s, rem), read_s=min(read_s, rem), deadline=now +
  min(attempt_s, rem))`; call; return on success. On `ProviderError`: record; not retryable
  goes to the next model; retryable with attempts left sleeps
  `min(backoff_s * 2 ** (attempt - 1), rem)` then retries. Any other exception is recorded as
  `unexpected` (class name only, `WARNING`) and goes to the next model. One `DEBUG` line per
  attempt with model id, attempt, ok, error kind, latency.
- **Tests (fake clock, recorded sleeps):** `test_first_model_success_makes_one_attempt`,
  `test_retryable_error_retries_then_succeeds`,
  `test_non_retryable_error_goes_straight_to_next_model` (auth, client, invalid_response,
  not_configured, not_local), `test_backoff_doubles_and_is_capped_by_remaining_time`,
  `test_max_attempts_one_means_no_retry`, `test_whole_call_deadline_stops_the_chain`,
  `test_deadline_counts_from_started_at`, `test_attempt_budget_never_exceeds_remaining_call_time`,
  `test_unexpected_exception_falls_back`, `test_all_failed_returns_none_with_every_attempt`,
  `test_policy_for_reads_live_and_background_settings`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_resilience.py -rs` green.

### U11: Service pipeline and health

- **Module:** `modules/inference`
- **Depends on:** U1 to U10
- **Files:** `modules/inference/service.py`, `modules/inference/contract.py` (`health()` only,
  C7), `modules/inference/tests/test_contract.py` (replace the two stub tests only),
  `modules/inference/tests/test_service.py` (new), `modules/inference/tests/test_stream.py` (new).
- **Change:**
  - `@dataclass class Runtime`: `registry`, `adapters: dict[str, Adapter]`, `cache`, `meter:
    AsyncMeter | NullMeter`, `settings: InferenceSettings`, `clock`, `sleep`. `runtime()`
    builds the default once (lock-protected), **without any I/O**: registry from
    `registry_path` with `allow_fake`; one `GuardedHttpClient(is_local=lambda host, addrs:
    addresses_are_local(host, addrs, settings.local_hosts))`; adapters `lunaroute`
    (`require_key=True`), `ollama` (`require_key=False`), `fake` only when `allow_fake`;
    `RedisCache` when `cache_enabled` else `NullCache`; `AsyncMeter(SqlSink())` for `sql`,
    `AsyncMeter(MemorySink())` for `memory`, `NullMeter` for `off`. `use_runtime(rt)` swaps it
    for tests and restores the previous one.
  - `generate`, `stream`, `decide`, `embed` follow the five stages. `_gate(request, operation)`
    is pure: `UnknownTask`, then `OperationMismatch`, then the eligible chain using
    `effective_clearance(model.clearance, model.provider, base_url_of(provider),
    settings.local_hosts)`; `PolicyBlocked` when the configured chain is non-empty and none is
    cleared; `NoModelAvailable` when none is enabled for the operation. On a refusal, the
    `blocked` row is handed to `meter.record` (which only enqueues) and the exception is
    raised; nothing else runs. `require_local` on every call is `level not in ("public",
    "internal")`. Cache step per G4 with key from `registry.fingerprint(task)` and
    `request.model_dump_json()`; a hit returns the stored result with `usage.cached=True`,
    zero tokens and cost, the stored provider and model, and a `cached` row. Routing through
    `run_chain(..., started_at=<entry time>)` with `policy_for(task.priority)`;
    `usage.fallback_used = served_by != task.model`; cost from `meter.cost_usd` and the
    serving model's prices; one row per attempt plus `no_model` when all failed; a fresh
    `uuid4().hex` trace id per call.
  - `decide`: labels and `instruction(...)` as the first system message, then the caller's
    messages; `top_logprobs=20, max_tokens=1, temperature=0` for `logprobs` models,
    `max_tokens=200, temperature=0` for `verbalized`. The per-model call parses the reply and
    raises `ProviderError("invalid_response")` on `InvalidDecision`. Build `Decision(...,
    method=decide_mode)`.
  - `embed`: `EmbedCall(dimensions=<chain's dimensions>)`.
  - `stream`: not a generator function. It gates, then runs `run_chain` with a per-model call
    that opens `chat_stream(..., stream_deadline=started_at + call_s)` and pulls the first
    event, then returns a generator yielding
    `StreamChunk`s and a last chunk with `done=True` and `usage`. Inside the generator a
    `ProviderError` or a passed whole-call deadline raises `StreamInterrupted` (task and error
    kind only) and records an `interrupted` row; `GeneratorExit` closes the provider stream
    and records the row. Streams are never cached.
  - `list_tasks()` / `list_models()` delegate to the registry. `transcribe` and `speak` keep
    raising `NotImplementedError`.
  - Cache calls are wrapped: any exception is logged at `WARNING` by class name and the call
    carries on. `meter.record` cannot raise (U9), but is wrapped the same way.
  - `health() -> ModuleHealth` (no I/O): `status="ok"`, `details={"tasks", "models",
    "providers_configured": {"lunaroute": bool, "ollama": bool}, "local_destinations":
    {"ollama": bool}, "cache": "redis" | "off", "meter": settings.meter, "meter_stats":
    stats(), "not_built": ["transcribe", "speak"]}`; on any exception `status="down"`,
    `details={"error": ClassName}`. Never a URL or a key. `contract.health()` calls it.
  - Docstrings on `generate`, `decide`, `stream` repeat C8.
- **Tests (with `use_runtime` over `FakeAdapter`, `MemoryCache`, `AsyncMeter(MemorySink())`
  and registries from `tests/helpers.py`):** `test_contract.py`:
  `test_health_is_ok_and_lists_not_built`, `test_transcribe_and_speak_are_not_built`.
  `test_service.py`: `test_generate_returns_text_usage_and_trace`,
  `test_unknown_task_raises_before_any_adapter_call`, `test_decide_on_generate_task_is_operation_mismatch`,
  `test_policy_boundaries` (levels public, internal, confidential, personal, unlabelled
  against clearances public, internal, confidential: allowed exactly when
  `clearance_allows`; a blocked call makes zero adapter calls and enqueues a `blocked` row),
  `test_non_local_ollama_is_capped_at_internal` (an `ollama` model declared `confidential`
  with base URL `https://models.example.org` is not eligible for a confidential call; with
  `http://127.0.0.1:1` it is), `test_require_local_follows_the_level` (the call object seen
  by the adapter has `require_local` false for public and internal, true for confidential),
  `test_uncleared_primary_is_skipped_for_cleared_fallback`, `test_disabled_primary_is_skipped`,
  `test_fallback_on_retryable_and_non_retryable_failures`,
  `test_all_models_fail_raises_no_model_available_with_no_payload_in_text`,
  `test_confidential_call_never_touches_the_cache` (`gets == sets == 0` for confidential,
  unlabelled and a public stream), `test_public_call_is_served_from_cache_the_second_time`,
  `test_temperature_above_zero_is_not_cached`, `test_configuration_change_invalidates_cache`,
  `test_decide_keys_equal_the_options` (both modes), `test_invalid_decision_answer_falls_back`,
  `test_embed_wrong_dimensions_falls_back`, `test_cost_comes_from_registry_prices`,
  `test_meter_rows_per_attempt_and_per_outcome` (after `flush()`),
  `test_slow_meter_store_does_not_delay_the_call` (a sink sleeping 3 s: the call returns in
  under 0.5 s), `test_meter_failure_does_not_reach_the_caller` (a sink that raises: the
  call succeeds and `lost` grows), `test_cache_failure_does_not_reach_the_caller`,
  `test_list_tasks_and_list_models_come_from_the_registry`,
  `test_priority_class_selects_the_budget` (via the `Budget` recorded by `FakeAdapter`),
  `test_runtime_build_does_no_io` (inside a `NetworkAudit`, `runtime()` and `health()` record
  no event). `test_stream.py`: `test_stream_raises_on_the_call_itself`,
  `test_stream_chunks_then_usage_on_last_chunk`, `test_stream_falls_back_before_first_chunk`,
  `test_stream_failure_after_first_chunk_is_interrupted`, `test_early_close_records_the_call`.
- **Done when:** `cd platform && pytest modules/inference -rs` green and `lint-imports` green.

### U12: End-to-end guarantees over real sockets, and the module documentation

- **Module:** `modules/inference`
- **Depends on:** U3, U4, U5, U6, U9, U11
- **Files:** `modules/inference/tests/openai_fixtures.py` (new),
  `modules/inference/tests/test_guarantees.py` (new),
  `modules/inference/tests/test_guarantees_sql.py` (new), `modules/inference/README.md` (new, in French).
- **Change:** tests and documentation only.
  - `openai_fixtures.py`: `openai_handler(behaviours: dict[str, object], *, reply_header=None)`
    returning a `FakeHTTPServer` handler that answers OpenAI-compatible chat, stream and
    embeddings requests by the JSON `model` field (`ok`, `reply:<text>`, `logprobs:<json>`,
    `wrong_dims`, or any U4 behaviour object such as `Hang()` or `TrickleHeaders()`), and
    `build_runtime(registry_path, servers, *, local_hosts=(), meter=None, resolver=None,
    budgets=...)` that wires real `OpenAICompatAdapter`s over a real `GuardedHttpClient` to
    the servers, with `MemoryCache` and an `AsyncMeter` (flush interval 60 s unless given),
    small budgets (connect 0.3 s, read 0.3 s, attempt 0.6 s, call 1.5 s, one attempt), and a
    made-up key.
  - `README.md` (French): the five stages; adding a task or changing a model (edit
    `registry.yaml`, restart); the settings and env variables, including
    `INFERENCE_LOCAL_HOSTS`; the locality rule; the cache rule; the meter table and its
    counters; the guarantees G1 to G11; the assumption that LunaRoute speaks the
    OpenAI-compatible shape; and the **follow-up check for the key holder**: request and
    response shape, `logprobs` support, streaming with usage, embeddings, the priority
    header, real model names and prices.
- **Tests (`test_guarantees.py`):**
  - `test_task_changes_model_by_configuration_only` (G9).
  - `test_provider_failure_falls_back_without_error` (G3): primary behaviours 500, 503, 429,
    401, non-JSON, `Close()`, `Hang()`, `TrickleHeaders()`, `TrickleBody()`, a refused port,
    `reply:maybe` for decide, `wrong_dims` for embed; the fallback answers; normal result,
    `fallback_used` true, no exception.
  - `test_refused_call_opens_no_connection_of_any_kind` (G1): for `PolicyBlocked`
    (confidential, unlabelled, personal, decide with unlabelled options on a `lunaroute`
    task), `UnknownTask` and `OperationMismatch`: inside a `NetworkAudit`, with a recording
    sink behind the `AsyncMeter` and a cache that records calls, no audit event, no sink
    write and no cache call until the exception is caught; servers record zero requests;
    after `flush()` the `blocked` row is in the sink.
  - `test_unconfigured_provider_makes_no_network_request` (G1).
  - `test_remote_ollama_never_receives_confidential_data` (G2): an `ollama` model declared
    `confidential` with a base URL whose host is a non-allow-listed name: a confidential call
    is `PolicyBlocked` with no audit event; an internal call reaches it.
  - `test_allow_listed_name_resolving_to_a_public_address_is_refused` (G2): host `models` in
    `local_hosts`, an injected resolver mapping it to a public address: a confidential call
    fails with `not_local` (then `NoModelAvailable` or the fallback), no `socket.connect` to
    that address; mapped to `127.0.0.1` the call succeeds against the fake server.
  - `test_redirect_is_never_followed` (G2): a 307 to a second server; the second server
    records nothing; the caller gets the fallback or `NoModelAvailable`.
  - `test_provider_that_never_replies_is_bounded`, `test_header_trickling_provider_is_bounded`,
    `test_stalled_stream_is_bounded` (G6): with a fallback, the result arrives; without one,
    `NoModelAvailable` or `StreamInterrupted`; elapsed under `call_s + 1.0` in every case.
  - `test_no_payload_prompt_or_key_in_logs_or_errors` (G7): `caplog.set_level(logging.DEBUG)`
    on the root logger; sentinels in a message, an option, the key, the reply body, a
    response header (`reply_header`) and an invalid status line (`Raw(b"HTTP/1.1 2<sentinel>\r\n")`);
    runs success, fallback, total failure, stream, decide and embed; asserts no sentinel in any
    `record.getMessage()`, `record.args`, `record.exc_text`, nor in `str()` or the formatted
    traceback of any exception raised to the test.
  - `test_stream_over_http_with_fallback_before_first_chunk`.
- **Tests (`test_guarantees_sql.py`, `integration`):**
  `test_blocked_call_is_recorded_after_the_refusal` (G1, R2: real `SqlSink` on a temporary
  migrated database with a `do_connect` listener; no connect before the exception is caught;
  after `flush()` one `blocked` row), `test_database_down_does_not_delay_or_fail_calls`
  (G8: `SqlSink` on an unreachable URL `postgresql+psycopg://x:y@127.0.0.1:1/z`; ten calls
  return within their bound; after `flush()` `lost` is 10 or more and a WARNING was logged).
- **Done when:** `cd platform && pytest modules/inference -rs` green with PostgreSQL and Redis
  up; `test_guarantees.py` runs in under 60 s.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; U1 is the module's contract and port, U2 is the kernel settings, dependency and env template; no shared file |
| 2 | U3, U4, U5, U6, U7, U8, U9, U10 | Each depends only on wave 1; file lists are disjoint (registry; HTTP client and fake server; OpenAI adapter; locality and audit helper; decisions and fake adapter; cache; meter and migration; resilience) |
| 3 | U11 | Wires U3 to U10; edits `contract.py` and `test_contract.py`, which U1 edited in wave 1 |
| 4 | U12 | End-to-end tests over U3, U4, U5, U6, U9 and U11 |

## Test strategy

- Three points of truth: the rulings R1 and R2, the guarantees G1 to G11 and the contract
  changes C1 to C8 in this plan; the named tests; the code. G-tests assert behaviour at the
  contract boundary (what the caller sees, what the fake servers received, what the audit
  hook and the connect listener saw, what the logs hold), not internal shapes.
- Commands, from `platform/`: `lint-imports`; `pytest modules/inference kernel -rs`; then the
  full `pytest -rs`.
- No test calls a real provider. The HTTP path is exercised only against `FakeHTTPServer` on
  `127.0.0.1` with an ephemeral port; resolution of other names is always an injected
  resolver, never real DNS.
- Socket-level time bounds (U4, U12) use real sockets and `time.monotonic()` with margins of
  at least 0.5 s; resilience logic is tested with a fake clock (U10). The header-trickling
  server sends the status line and headers byte by byte, which is the case round 1 showed
  defeats checks placed after a library call.
- `redis` and `integration` tests skip in CI, which has no services
  (`.github/workflows/tests.yml:21-24`), and run in the image-test stage with PostgreSQL and
  Redis up. Implementers use `DATABASE_URL=postgresql+psycopg://afi:afi_local@localhost:5460/afi`
  and `REDIS_URL=redis://localhost:6390/0`. Nothing needs AFI's data files.
- What cannot be covered here: the real LunaRoute shape, `logprobs` support, the priority
  header, real model names and prices; TLS against a real certificate (the client uses the
  standard library's default context, untested here beyond construction). They are the
  follow-up check in the README and the pull request.

## Edge cases

- A decide request whose messages are public and whose options are unlabelled:
  confidential (C2), refused on an external model.
- 26 options accepted, 27 refused (C3); 2 options with a tie: the first wins.
- Logprobs: label tokens with a leading space, lower-case labels, a label missing from the
  top list (0), no label at all (invalid, falls back), very negative logprobs.
- Verbalized: a missing label (0), an unknown key, a negative or NaN value, a zero sum, prose
  around the answer (all invalid), a code fence (stripped).
- Locality: `localhost` resolving to a non-loopback address (refused for a confidential
  call); an allow-listed name resolving to a mix of private and public addresses (refused);
  IPv4-mapped loopback (local); link-local metadata address (never local); Ollama URL unset
  (the model is unavailable: `not_configured`).
- Primary disabled; primary uncleared but fallback cleared; every model uncleared
  (`PolicyBlocked`); every model disabled (`NoModelAvailable`); a chain of one.
- `max_attempts = 1`; the whole-call deadline exhausted before the fallback; backoff longer
  than the remaining time; time spent on a slow cache counts against the deadline.
- A cache hit after the registry changed the task's model: a miss (fingerprint in the key).
- `temperature` exactly 0 cached, 0.01 not.
- A stream whose caller stops after one chunk; a stream that fails after one chunk.
- Redis down: calls succeed, uncached, the breaker avoids repeated waits. PostgreSQL down or
  slow: calls succeed within their bound; rows are counted as `lost`.
- Empty values in `.env` for the key and both URLs: not configured, no network.

## Project rules

- **Numbers from code.** Cost is computed from token counts and registry prices; decision
  probabilities are computed by code from logprobs or validated and renormalised from the
  model's JSON; the choice is the arg max computed by code. C8 says generated text and
  decision probabilities are model output, never a deadline, penalty, threshold, amount or
  risk score. This module produces no business number.
- **Humans decide.** Not touched: inference performs no award, approval, signature,
  notification or payment. C8 states that a `Decision` never stands in for a person's
  confirmation.
- **Data protection.** The gate refuses, with no I/O, a call above the effective clearance of
  every model in its chain; effective clearance above `internal` requires a local destination
  by configuration and is re-checked on the resolved address at connection time (R1);
  unlabelled counts as confidential (messages, embed texts, decide options); personal is
  always refused; confidential and personal calls never reach Redis (G4); logs and errors
  carry no payload (G7); the meter has no payload column (G11). Pseudonymisation and the
  outbound scan arrive with #6.
- **Every model call through `inference` by task name.** Requests name a task, never a model.
- **No cross-module import.** `inference` imports only `kernel.*` and its own files; it does
  not call `guards` (stub). `lint-imports` is in the Done when of U1 and U11.
- **No API key in the repository.** The key is read from `LUNAROUTE_API_KEY` as a
  `SecretStr`; `.env.example` keeps an empty value; the registry schema forbids unknown
  fields; tests use a made-up key against `127.0.0.1` only.
- **Documents and web pages are data.** This module fetches no page and follows no redirect.
  Callers place document text in messages with its level; `guards.wrap_untrusted` (#6) will
  mark it. `decide`'s answer is constrained to the option set.
- **Citations, languages.** Not touched: no legal statement, no user-facing text. The module
  README is in French.

## Interaction surface

- **Other consumers:** none today. No file outside `modules/inference` imports it;
  `app/api.py`, `app/voice.py`, `modules/guards/contract.py` and
  `modules/language/contract.py` only mention it in text.
- **Health route:** `app/tests/test_api.py:15-18` calls `/health/inference` and accepts `ok`.
  `service.health()` builds the runtime without I/O (tested) and reports no URL or key.
- **Module boundaries:** `modules.inference` stays in the independence contract
  (`pyproject.toml:61`); new imports are `h11`, `redis`, `yaml`, `sqlalchemy`, the standard
  library and `kernel.*` only.
- **Schema:** new table `inference.calls` by `inference_0002`; `EXPECTED_RELATIONS` gains
  `"inference": {"alembic_version", "calls"}`; no cross-schema key.
- **Settings and env:** `Settings.inference` is new; `kernel/tests/test_config.py:49-51` is
  updated for it. Containers get the new variables through `.env`.
- **Threads:** `AsyncMeter` starts one daemon writer thread per process on first use (api and
  worker each have their own); the HTTP client starts short-lived resolver and watchdog
  threads per request.
- **Events and jobs, roles and screens:** none.
- **Concurrent work (#93, branch `issue-72-data-dependent-tests-ci`):** the only file both
  change is `platform/pyproject.toml` (#93: pytest marker text; this plan: one dependency line
  and a new `package-data` table, different hunks). `kernel/tests/test_config.py` is not
  touched by #93. This plan does not touch `platform/conftest.py`, `kernel/testing.py`,
  `README.md` or any test directory #93 edits. Whichever pull request merges second rebases.
  Once #93's skip gate is on main, `AFI_TESTS_FORBID_SKIPS=1` makes the `redis` and
  `integration` tests here fail rather than skip when services are missing.

## Risks and open questions

- No `BLOCKING` question: the scope ruling and R1, R2 settle what would otherwise block.
- Non-blocking, to confirm with the key holder (follow-up check in the pull request): the
  OpenAI-compatible shape at `LUNAROUTE_BASE_URL` (assumed to end in `/v1`); `logprobs`
  support (if absent, set `decide_mode: verbalized`, no code change); streaming with
  `stream_options.include_usage`; the embeddings endpoint and dimension; the priority header;
  real model names and prices (all `to_confirm`, prices 0, so `cost_usd` is 0 for now).
- Risk: the client speaks HTTP/1.1 only. OpenAI-compatible gateways accept it; HTTP/2 is not
  needed for this traffic.
- Risk: the client opens one connection per request (no reuse), adding a TCP and TLS
  handshake per call. Acceptable at this volume; reuse would need a per-connection locality
  record and is left out on purpose.
- Non-blocking: no proxy support. If AFI's network needs one to reach LunaRoute, add an
  explicit setting later; the environment is never read implicitly.
- Risk: the whole-call deadlines are guesses (60 s live, 600 s background). They are settings.
- Open blocker issues: none. #2 (contracts) is closed.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs`, with PostgreSQL and Redis up for the
   `integration` and `redis` tests (no skip in `modules/inference` with services up).
2. Real path without a key: `docker compose up -d`; `curl localhost:8000/health/inference`
   shows `status: ok`, the task and model counts, `providers_configured` all false and the
   meter counters; `python -m kernel.migrations upgrade` creates `inference.calls`. A call on
   `proc.legal_qa` with a public message from a Python shell in the api container raises
   `NoModelAvailable` without any outbound connection, and rows with outcome `failed`, kind
   `not_configured`, appear in `inference.calls` within a couple of seconds.
3. With a key (follow-up, by the key holder): set `LUNAROUTE_BASE_URL` and
   `LUNAROUTE_API_KEY` in `.env`, run one `generate`, `stream`, `decide` and `embed` on public
   test text, and check the shapes listed under Risks.
4. Regression signals after merge: any test in `test_guarantees.py` failing; `health` status
   `down`; a `lost` or `dropped` counter growing in `health`; an `inference.calls` row with a
   provider for a blocked call.

## Out of scope

- `transcribe` and `speak` (#13): still `NotImplementedError`.
- Pseudonymisation, `redact_personal_data` and the outbound scanner (#6).
- Anthropic and OpenAI adapters (#16): the registry accepts those providers only disabled.
- Call recording and replay (#21), concurrency caps and the cost dashboard (#23): the meter
  stores rows; reading totals through the contract is left to #23.
- An Ollama service in `docker-compose.yml`, and the allow-list value for it.
- Evaluation sets (tracked under ops).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `739c5af`.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Rulings received:** R1 (locality is a property of the destination) and R2 (metering never
  weakens a guarantee), recorded on #5 and copied into Context.

**Raised and fixed**

- *Remote Ollama bypassed clearance* (audit blocker, red team blocker). Clearance above
  `internal` was granted by provider name, and `OLLAMA_BASE_URL` was unrestricted. Now (R1):
  C1 redefines `LOCAL_PROVIDERS` as "may be declared above internal"; the gate grants the
  declared clearance only for a loopback, `localhost` or allow-listed configured host (U6
  `effective_clearance`, no I/O); the client re-checks every resolved address before
  connecting and connects to the checked address (U4, U6); redirects are never followed; new
  setting `INFERENCE_LOCAL_HOSTS`, empty by default. New guarantee G2 with tests in U4, U6,
  U11, U12.
- *Body checks could not enforce HTTP deadlines; header trickling defeats them* (audit
  blocker, red team blocker). Accepted in full. The adapter no longer sits on `httpx`; it uses
  a small client of our own on `socket`, `ssl` and `h11` (U4) where the deadline is checked
  before every `recv` of status, headers, `1xx` and body, every blocking operation's timeout
  is capped by the remaining time, resolution runs in a bounded thread, and a watchdog shuts
  the socket down at the deadline. The fake server now trickles the status line and the
  header bytes and floods `1xx` responses (U4 tests, U12 `test_header_trickling_provider_is_bounded`).
- *Library logging defeats G6* (audit major, red team major). Accepted. No HTTP library runs
  on the call path any more; `h11`, `ssl` and `socket` emit no log records; the client emits
  none (`test_client_emits_no_log_records`); G7's test now covers a reflected response header
  and an invalid status line, with the root logger at `DEBUG`. Rejected the alternative of
  setting the `httpcore` loggers to `WARNING`: a logger level is global mutable configuration,
  not a guarantee.
- *SQL metering contradicted G1 and G5* (audit major, red team major; R2). The meter is now an
  `AsyncMeter`: `record` only enqueues (`put_nowait`), a writer thread that wakes on an
  interval (not on enqueue) writes through a dedicated engine with a 2 s connect timeout and a
  statement timeout; a full queue or failing store is counted (`dropped`, `lost`), logged, and
  shown in `health()`. G1 is now "no connection of any kind" and is tested with a process audit
  hook over all threads and, for PostgreSQL (libpq bypasses Python's `socket`), a SQLAlchemy
  `do_connect` listener; G8 states R2 with its own tests, including a slow and a down store.
- *Required regression edits missing* (audit major, red team minor). U1 now updates
  `test_contract.py:152-161`; U2 lists `kernel/tests/test_config.py` and updates the field set
  at :49-51.
- *Empty URL placeholders* (audit major, red team major). Every optional setting (`registry_file`,
  both base URLs, the key) turns an empty or blank value into `None`; named test
  `test_empty_values_count_as_absent`, which also parses the `.env.example` values.
- *U1 exceeded the unit size* (audit minor). Split into U1 (contract and port, 4 files) and U2
  (settings, dependency, env template, 5 files), both in wave 1 with disjoint files. The HTTP
  work is split too: U4 (client and fake server), U5 (adapter, tested against a stub client),
  U6 (locality and audit helper), so no unit exceeds five files.

**Raised and rejected:** none.

**Could not be checked:** Codex's socket-free reproduction of header trickling was run
against `httpcore`, which this plan no longer uses on the call path; the new client's bound is
asserted by U4's real-socket tests rather than by that reproduction. One re-audit follows.
