# Inference module: task registry, LunaRoute adapter, fallback, cache, meter

- **Issue:** #5 (kata `yqew`)
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/inference`, `platform/kernel/config.py`, `platform/kernel/tests/test_migrations_all.py`, `platform/pyproject.toml`, `.env.example`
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

## Current state

Paths are relative to `platform/` unless they start with `.` or `docs/`.

- `modules/inference/contract.py:15-289`: the contract is real. Requests (`GenerateRequest`
  :51, `DecideRequest` :61, `EmbedRequest` :78) compute `data_level()` with the kernel
  helpers; `Decision` :141 validates that the choice is in the distribution, every
  probability is in [0, 1] and the sum is 1 within 1e-6; `TaskSpec` :178 has `operation`,
  `priority` (`live` | `background`), `model`, `fallbacks`; `ModelSpec` :194 refuses an
  external provider cleared above `internal` (:202-206). `LOCAL_PROVIDERS = {"ollama"}` :38.
  Errors: `InferenceError` :209, `UnknownTask` :213, `NoModelAvailable` :217,
  `PolicyBlocked(task, level, clearance)` :221. Each public function lazy-imports the
  service (:231-285). `health()` :288 returns `stub_health(...)`.
- `modules/inference/contract.py:61-75`: `DecideRequest.data_level()` looks only at the
  messages. The `options` are sent to the model too but carry no level.
- `modules/inference/service.py:1-37`: every function raises `NotImplementedError`.
- `modules/inference/migrations/inference_0001_schema.py`: root revision, creates the schema
  only; its docstring says tables come as `inference_0002` and later.
- `kernel/data_levels.py:18-39`: `effective_level(None) == "confidential"`,
  `highest_level`, `clearance_allows`. `ModelClearance` has no `personal` value (:12), so a
  personal call is refused by every model.
- `kernel/config.py:42` `RassedSettings` (prefix `RASSED_`), `:65` `Settings`, `:68`
  `database_url`, `:70` `redis_url` (aliases `REDIS_URL`), `:76` nested `rassed`,
  `:116-117` `@lru_cache get_settings()`. No `SecretStr` anywhere in the repo.
- `.env.example:34-35`: `# Inference gateway ...` and an empty `LUNAROUTE_API_KEY=`; no
  Python code reads it.
- `kernel/telemetry.py:10-17`: `get_logger(name)` returns a child of the `afi` logger. No
  redaction and no trace-id helper: "no payload in logs" is a convention
  (`kernel/events_redis.py` docstring) and is tested by caplog in
  `app/tests/test_worker_events.py:200-206`.
- `kernel/events_redis.py:28-29,122`: Redis clients are built inline with
  `redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)`; there is no
  shared client factory.
- `kernel/db.py:9-10` `@lru_cache get_engine()`; schema-qualified SQLAlchemy Core tables are
  the pattern (`modules/proc_contracts/adapters/sql.py`, `MetaData(schema=SCHEMA)`; its
  migration `modules/proc_contracts/migrations/proc_contracts_0002_alerts.py` is a frozen
  copy of the table definitions).
- `kernel/tests/test_migrations_all.py:33-37`: `EXPECTED_RELATIONS` gives every owner
  `{"alembic_version"}` and lists extra tables per schema; `inventory_differences` (:70)
  fails on any unexpected or missing relation. A full downgrade/upgrade round trip is
  tested, so a new revision needs a working `downgrade()`.
- `kernel/testing.py:94` `guarded_engine`, `:125` `temporary_database`, `:165`
  `redis_available`. Integration tests follow
  `modules/proc_contracts/tests/test_stored_alerts_sql.py:17-32` (marker, `db_available`
  skip, `temporary_database` + `migrations.upgrade(engine=...)`).
- `pyproject.toml:9-25` main dependencies include `pyyaml`, `redis`, `pydantic-settings`,
  `sqlalchemy`; `:30` `httpx` is dev-only. `:37-39` package discovery has no package data.
  `:61` `modules.inference` is in the independence contract (modules import each other only
  through `contract.py`).
- `Dockerfile:10-16`: copies `platform/modules` and runs `pip install -e .`, so a YAML file
  next to the module code is present at runtime in the image.
- `docker-compose.yml:1-12`: the platform services load `.env` (`required: false`), so a new
  variable set there reaches the containers without a compose edit.
- `.github/workflows/tests.yml:21-24`: CI runs `pip install -e ".[dev]"`, `lint-imports`,
  `pytest -rs`, with no PostgreSQL or Redis service: `integration` and `redis` tests skip in
  CI and run in the image-test stage.
- `app/tests/test_api.py:15-18`: every module's `/health/{name}` must answer with a status in
  `ok | degraded | down | stub`.

**What does not exist**

- No caller of `modules.inference` anywhere outside the module (scout, confirmed by grep): no
  consumer breaks when the service becomes real.
- No outbound HTTP client in runtime code; every `adapters/http.py` in the repo is a FastAPI
  router. No local HTTP server pattern in any test, no `respx`, no `MockTransport`.
- No inference settings (no base URL, no registry path, no cache or timeout setting).
- No YAML registry, no table in the `inference` schema, no `inference_0002`.
- No Redis cache helper; no generic Redis key-prefix test helper (only `temporary_stream`).
- No pytest timeout plugin and no async test support: time bounds are asserted with
  `time.monotonic()`.
- `guards` (`modules/guards/contract.py:126-162`: `redact_personal_data`, `pseudonymise`,
  `scan_outbound`, `wrap_untrusted`) is contract only; `modules/guards/service.py` raises
  `NotImplementedError` everywhere. Calling it would break every inference call.
- No Ollama or LunaRoute service in `docker-compose.yml`.

## Approach

One call path, five stages in this order, in `service.py`:

1. **Policy gate** (before anything that can reach a network or a cache). Resolve the task
   (`UnknownTask` otherwise), check the operation (`OperationMismatch`), compute the
   request's level with the kernel helpers, and build the **eligible chain**: primary then
   fallbacks, keeping only models that are enabled, support the operation, and whose
   clearance admits the level. If the configured chain had models but none is cleared,
   raise `PolicyBlocked(task, level, highest clearance in the chain)`. Uncleared models are
   never contacted.
2. **Cache**: only when the rule below allows it; Redis, keyed by a hash, never holding a
   confidential or personal call.
3. **Router**: the registry, loaded once per process from YAML, gives the chain and each
   model's provider, provider-side name, decide mode, price and embedding size.
4. **Resilience**: `run_chain` tries each eligible model in order with the time budget of
   the task's priority class, retries retryable failures on the same model with backoff,
   then falls back. Only when every model failed does the caller see `NoModelAvailable`.
5. **Meter**: one row per model contacted (and one per blocked, cached or failed call) in
   `inference.calls`, with counts, cost, latency and outcome, never a payload. A meter or
   cache failure is logged by class name and never reaches the caller.

**Adapters.** One `OpenAICompatAdapter` (httpx, sync) serves both `lunaroute` and `ollama`,
which both expose the OpenAI-compatible shape (`POST {base}/chat/completions`,
`POST {base}/embeddings`, SSE streaming, `logprobs`/`top_logprobs`). Base URLs and the key
come from settings; the key is a `SecretStr` read from `LUNAROUTE_API_KEY`. An in-process
`FakeAdapter` (provider `fake`, deterministic, scriptable) serves tests and is refused by
the registry loader unless `INFERENCE_ALLOW_FAKE` is true. Providers without an adapter
(`anthropic`, `openai`, `azure`, `cohere`) may appear in the registry only with
`enabled: false`.

**Typed decisions.** `decide` labels the options `A`, `B`, ... and adds a code-owned system
instruction. A model whose `decide_mode` is `logprobs` is asked for one token with
`top_logprobs`; the distribution is computed by code (log-sum-exp over the label tokens,
renormalised). A model whose `decide_mode` is `verbalized` (one that only generates text)
must answer either a JSON object mapping labels to non-negative numbers, or a bare label or
the exact option text; anything else is an invalid answer, which counts as a model failure
and falls back. In both paths the **choice is the arg max computed by code**, ties going to
the earliest option. `Decision.method` says which path produced the numbers.

**Priority classes.** `live` and `background` each have their own budget (connect timeout,
read timeout, per-attempt deadline, whole-call deadline, attempts per model, backoff), from
settings. The adapter also sends `X-AFI-Priority: live|background` (assumption to confirm
with LunaRoute). Concurrency caps are #23.

**Rejected alternative.** Gating against the primary model only (refuse a confidential call
whenever the primary is external, even with a cleared local fallback) was rejected: it makes
an Ollama fallback useless for confidential calls and gives no extra safety, since the
eligible chain never contains an uncleared model either way.

**Guards.** The `guards` service is a stub, so this module does not call it; the level gate
alone applies, and a `personal` call is always refused because no clearance admits it. #6
inserts pseudonymisation and the outbound scan into stage 1.

### Contract changes (each one named; everything else in `contract.py` stays)

- **C1** `Provider` gains `"fake"`; `LOCAL_PROVIDERS` becomes `{"ollama", "fake"}` (it runs
  in-process, nothing leaves the process). Needed for the deterministic provider the scope
  ruling asks for.
- **C2** `DecideRequest.options_level: DataLevel | None = None`, and `data_level()` returns
  `highest_level([*message levels, options_level])`. The options are sent to the model; until
  this change they were sent unlabelled but not counted. Unlabelled options count as
  confidential (fail closed), so a caller sending a decision to an external model must label
  its options.
- **C3** `DecideRequest.options` gains `max_length=26` (one label letter per option). A
  decision over more than 26 options is refused by validation, before any call.
- **C4** `Decision.method: Literal["logprobs", "verbalized"] = "verbalized"` (default keeps
  existing constructions valid and is the weaker claim).
- **C5** New `OperationMismatch(InferenceError)`: the task exists but its operation does not
  match the function called (for example `decide` on a `generate` task). `generate` and
  `stream` both accept a task whose operation is `generate` or `stream`.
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

- **G1 Fail closed before any network activity.** A call whose level exceeds the clearance
  of every model in its chain raises `PolicyBlocked`, and an unconfigured provider (no base
  URL, or LunaRoute without a key) fails with `not_configured`, both without opening a
  socket. Unlabelled counts as confidential; personal is always refused.
  Test: `tests/test_guarantees.py::test_blocked_call_makes_no_network_request`,
  `::test_unconfigured_provider_makes_no_network_request` (the fake HTTP server records zero
  requests).
- **G2 Fallback without an error reaching the caller.** When the primary fails in any way
  (connection refused, timeout, never replies, trickles, 429, 5xx, 401, non-JSON body, an
  invalid decision answer, a wrong embedding size), a cleared fallback that succeeds returns
  a normal result with `usage.fallback_used = True`. Only when every eligible model fails
  does the caller see `NoModelAvailable`.
  Test: `tests/test_guarantees.py::test_provider_failure_falls_back_without_error`
  (parametrised over the failure kinds).
- **G3 A confidential or personal call is never cached.** The cache is read and written only
  when the request's level is `public` or `internal`, the operation is `generate` with
  `temperature == 0`, `decide` or `embed`; never for `stream`. For any other call the cache
  object is not touched at all.
  Test: `tests/test_cache.py::test_cacheable_boundaries`,
  `tests/test_service.py::test_confidential_call_never_touches_the_cache`,
  `tests/test_cache_redis.py::test_confidential_call_writes_no_key` (`redis` marker).
- **G4 A decision is always one of the allowed options, with probabilities that sum to
  one.** The keys of `Decision.probabilities` equal the request's options exactly, every
  value is in [0, 1], the sum is 1 within 1e-9, and the choice is the arg max (earliest on a
  tie). An answer that cannot be mapped onto the options is a model failure, never a result.
  Test: `tests/test_decisions.py::test_distribution_invariants_hold_for_random_inputs`,
  `tests/test_service.py::test_decide_keys_equal_the_options`.
- **G5 Time bounds.** A call returns or raises within its class's whole-call deadline plus
  0.5 s, whatever the provider does: accepts and never replies, sends headers then trickles
  bytes, or streams then stalls. Each attempt is bounded by its per-attempt deadline, so a
  hanging primary leaves time for the fallback.
  Test: `tests/test_guarantees.py::test_provider_that_never_replies_is_bounded`,
  `::test_trickling_provider_is_bounded`, `::test_stalled_stream_is_bounded`.
- **G6 No payload, prompt or key in any log line or error text.** Log records (any logger,
  `DEBUG` and up, including `httpx` and `httpcore`) and the text of every exception raised
  to the caller carry task, model id, provider, status code, error kind, counts and latency
  only, never message content, option text, generated text, vectors, the API key or the
  `Authorization` header.
  Test: `tests/test_guarantees.py::test_no_payload_prompt_or_key_in_logs_or_errors`.
- **G7 A task changes model by configuration only** (the issue's Done when). Two registry
  files that differ only in the task's `model` line send the same request to different
  provider-side model names.
  Test: `tests/test_guarantees.py::test_task_changes_model_by_configuration_only`.
- **G8 Stream errors on the call itself.** `stream()` raises `UnknownTask`,
  `OperationMismatch`, `PolicyBlocked` or `NoModelAvailable` when called, before the caller
  iterates; fallback is possible until the first chunk is delivered.
  Test: `tests/test_service.py::test_stream_raises_on_the_call_itself`.
- **G9 The meter holds no payload.** The `inference.calls` columns are exactly the list in
  U6; no column can hold text, options or vectors.
  Test: `tests/test_meter_sql.py::test_calls_table_columns_are_exactly_the_metered_fields`.

### Settings (in `kernel/config.py`, the repo's one settings file)

A new `InferenceSettings(BaseSettings)` with `env_prefix="INFERENCE_"`, same
`SettingsConfigDict` style as `RassedSettings`, nested in `Settings` as
`inference: InferenceSettings = Field(default_factory=InferenceSettings)`:

| Field | Env | Default |
| --- | --- | --- |
| `registry_file: Path \| None` | `INFERENCE_REGISTRY_FILE` | `None` = the shipped `modules/inference/registry.yaml`; a relative path resolves against `REPO_ROOT` |
| `lunaroute_base_url: str \| None` | `LUNAROUTE_BASE_URL` (alias) | `None` |
| `lunaroute_api_key: SecretStr \| None` | `LUNAROUTE_API_KEY` (alias) | `None` |
| `ollama_base_url: str \| None` | `OLLAMA_BASE_URL` (alias) | `None` |
| `allow_fake: bool` | `INFERENCE_ALLOW_FAKE` | `False` |
| `cache_enabled: bool`, `cache_ttl_s: int` | `INFERENCE_CACHE_ENABLED`, `INFERENCE_CACHE_TTL_S` | `True`, `86400` |
| `meter: Literal["sql", "memory", "off"]` | `INFERENCE_METER` | `"sql"` |
| `live_connect_s, live_read_s, live_attempt_s, live_call_s, live_max_attempts, live_backoff_s` | `INFERENCE_LIVE_*` | `3, 20, 25, 60, 2, 0.25` |
| `background_connect_s, ..._read_s, ..._attempt_s, ..._call_s, ..._max_attempts, ..._backoff_s` | `INFERENCE_BACKGROUND_*` | `5, 90, 120, 600, 3, 2.0` |

Validators: every duration `> 0`, `max_attempts >= 1`, `attempt_s <= call_s`; a LunaRoute
base URL must be `https://` unless its host is `localhost` or `127.0.0.1` (the key is never
sent in clear).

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
    clearance: confidential
    operations: [generate, stream, decide]
    decide_mode: verbalized
    to_confirm: true
tasks:
  - {task: proc.legal_qa, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: proc.summarise, operation: generate, priority: background, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: dalila.route, operation: decide, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: proc.embed, operation: embed, priority: background, model: lunaroute.embed}
```

Later modules add their tasks by editing this file. Model entries reuse `ModelSpec`
(so the external clearance cap applies); the extras (`decide_mode`, `dimensions`, prices,
`to_confirm`) are held internally by the registry and not exposed by `list_models`.

## Work units

Every path below is relative to `platform/` unless it starts with `.env` or `docs/`.
"Module files" means `platform/modules/inference/`. No unit installs anything; the test
environment is provided by the dispatching session, which reinstalls between waves (U1 adds
`httpx` to the main dependencies; U3 imports it in wave 2).

### U1: Contract changes, adapter port, settings, dependency

- **Module:** `modules/inference` (contract), `kernel/config.py`
- **Depends on:** none
- **Files:** `modules/inference/contract.py`, `modules/inference/adapters/__init__.py` (new,
  empty), `modules/inference/adapters/base.py` (new), `kernel/config.py`, `pyproject.toml`,
  `../.env.example`, `modules/inference/tests/test_contract.py`,
  `modules/inference/tests/test_settings.py` (new).
- **Change:**
  - `contract.py`: apply C1 to C6 and C8 exactly as written in the Approach. Do **not**
    change `health()` (U8 does). Keep `from modules.inference import service` lazy imports.
  - `adapters/base.py` (internal port, imported only inside the module):
    - `ErrorKind = Literal["not_configured", "connect", "timeout", "deadline",
      "rate_limited", "server", "auth", "client", "invalid_response", "unexpected"]`;
      `RETRYABLE = frozenset({"connect", "timeout", "rate_limited", "server"})`.
    - `class ProviderError(Exception)` with `kind: ErrorKind`, `status: int | None`,
      `retryable` property (`kind in RETRYABLE`); `__str__` returns `f"{kind}"` or
      `f"{kind} status={status}"` and nothing else. Constructor takes no free-text message.
    - `@dataclass(frozen=True) class Budget`: `connect_s: float`, `read_s: float`,
      `deadline: float` (a `time.monotonic()` instant); `remaining(now=None) -> float`
      (never negative); `expired(now=None) -> bool`.
    - Pydantic models: `ChatMessage(role, content)`; `ChatCall(model_name: str,
      messages: list[ChatMessage], max_tokens: int, temperature: float,
      top_logprobs: int | None = None, priority: Priority)`;
      `ChatReply(text: str, input_tokens: int = 0, output_tokens: int = 0,
      top_logprobs: list[tuple[str, float]] | None = None)`;
      `StreamEvent(text: str = "", done: bool = False, input_tokens: int | None = None,
      output_tokens: int | None = None)`; `EmbedCall(model_name, texts: list[str],
      dimensions: int, priority)`; `EmbedReply(vectors: list[list[float]],
      input_tokens: int = 0)`.
    - `class Adapter(Protocol)`: `chat(call, budget) -> ChatReply`;
      `chat_stream(call, budget) -> Iterator[StreamEvent]`;
      `embed(call, budget) -> EmbedReply`; `close() -> None`.
  - `kernel/config.py`: add `InferenceSettings` per the Settings table (aliases with
    `AliasChoices`, `SecretStr` for the key, the validators), nested as
    `Settings.inference`. Add a `registry_path` property that returns the shipped file when
    `registry_file` is `None` (compute it as
    `REPO_ROOT / "platform/modules/inference/registry.yaml"`; the kernel must not import
    `modules`), else `resolve(registry_file)`.
  - `pyproject.toml`: **minimal additive edits only** (this file is also changed by the open
    pull request #93, marker text only): add `"httpx>=0.27",` to `[project].dependencies`
    (keep it in `dev` too), and add a `[tool.setuptools.package-data]` table with
    `"modules.inference" = ["registry.yaml"]` so a non-editable install ships the registry.
    Touch no other line.
  - `.env.example`: under the existing `# Inference gateway` comment, after
    `LUNAROUTE_API_KEY=`, add empty `LUNAROUTE_BASE_URL=`, `OLLAMA_BASE_URL=`, and a
    commented `# INFERENCE_REGISTRY_FILE=` line. No value.
- **Tests:**
  - `test_contract.py`: add `test_fake_provider_is_local_and_may_be_cleared_confidential`,
    `test_decide_unlabelled_options_make_the_call_confidential` (messages `public`, options
    unlabelled gives `confidential`; options `internal` gives `internal`),
    `test_decide_refuses_27_options_accepts_26`, `test_decision_method_defaults_to_verbalized`,
    `test_operation_mismatch_and_stream_interrupted_are_inference_errors`. Keep the two stub
    tests as they are (U8 replaces them).
  - `test_settings.py`: `test_key_is_secret_and_absent_from_repr` (set `LUNAROUTE_API_KEY`
    via monkeypatch, build `Settings(_env_file=None)`, assert the value is absent from
    `repr` and `str` and from `model_dump_json()`), `test_lunaroute_url_must_be_https_except_localhost`
    (`http://localhost:1/v1` and `http://127.0.0.1:1/v1` accepted, `http://example.org/v1`
    refused), `test_attempt_deadline_cannot_exceed_call_deadline`,
    `test_empty_key_counts_as_absent` (`LUNAROUTE_API_KEY=""` gives `None`; a validator does it),
    `test_default_registry_path_points_at_the_shipped_file`.
- **Done when:** `cd platform && pytest modules/inference kernel -rs` green and `lint-imports` green.

### U2: Registry loader and the shipped registry

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/registry.py` (new), `modules/inference/registry.yaml` (new),
  `modules/inference/tests/helpers.py` (new), `modules/inference/tests/test_registry.py` (new).
- **Change:**
  - `registry.py`: `class RegistryError(InferenceError)` (import `InferenceError` from the
    module's own `contract`). `class ModelEntry(BaseModel, extra="forbid")` with
    `spec: ModelSpec`, `decide_mode: Literal["logprobs", "verbalized"] | None`,
    `dimensions: int | None` (> 0), `price_in_per_mtok: float = 0` (>= 0),
    `price_out_per_mtok: float = 0` (>= 0), `to_confirm: bool = True`; properties `id`,
    `provider`, `name`, `clearance`. The YAML model entry is flat (as in the Approach); the
    loader splits it into `ModelSpec` fields and extras. `class Registry` with
    `tasks: dict[str, TaskSpec]`, `models: dict[str, ModelEntry]`, `version: int`;
    methods `task(name) -> TaskSpec` (raises the contract's `UnknownTask`),
    `chain(name) -> list[ModelEntry]` (primary then fallbacks, configured order),
    `fingerprint(name) -> str` (sha256 hex of the canonical JSON of the task spec and every
    chain entry, so a configuration change changes every cache key of that task),
    `list_tasks() -> list[TaskSpec]` and `list_models() -> list[ModelSpec]` (sorted by name
    and id). `load_registry(path: Path, *, allow_fake: bool,
    adapter_providers: frozenset[str] = frozenset({"lunaroute", "ollama", "fake"})) -> Registry`:
    `yaml.safe_load`, Pydantic validation with `extra="forbid"` at every level, then refuse
    (raise `RegistryError` naming the offending id, never file content beyond ids) when:
    `version != 1`; duplicate model id or task name; a task's model or fallback is unknown;
    a chain model does not list the task's operation (a `generate` task accepts models with
    `generate`, a `stream` task models with `stream`); an embed task's chain has a model with
    no `dimensions` or two different `dimensions`; a decide task's chain has a model with no
    `decide_mode`; provider `fake` while `allow_fake` is false; a model whose provider is not
    in `adapter_providers` has `enabled: true`. `ModelSpec`'s own validator refuses an
    external model cleared above `internal`.
  - `registry.yaml`: exactly the file in the Approach. No key, URL or secret field is
    possible (`extra="forbid"`).
  - `tests/helpers.py`: `write_registry(tmp_path, models: list[dict], tasks: list[dict]) -> Path`
    (dumps YAML with `version: 1`), and `fake_model(id, name=None, clearance="confidential",
    operations=("generate", "stream", "decide", "embed"), decide_mode="logprobs",
    dimensions=8, **extra) -> dict`, `http_model(id, provider="lunaroute", name=..., clearance="internal", ...)`.
    Used by U8 and U9.
- **Tests (`test_registry.py`):** `test_shipped_registry_loads_and_every_model_is_to_confirm`,
  `test_shipped_registry_has_no_fake_model`, and one refusal test per rule above
  (`test_refuses_unknown_fallback`, `test_refuses_duplicate_task`,
  `test_refuses_operation_not_supported_by_chain_model`,
  `test_refuses_embed_chain_with_mixed_dimensions`, `test_refuses_decide_model_without_mode`,
  `test_refuses_fake_unless_allowed`, `test_refuses_enabled_model_without_adapter`
  (an `anthropic` model with `enabled: true`; the same with `enabled: false` loads),
  `test_refuses_external_model_cleared_confidential`, `test_refuses_unknown_field`
  (an `api_key:` field), `test_refuses_wrong_version`); `test_fingerprint_changes_when_model_changes`;
  `test_unknown_task_raises_unknown_task`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_registry.py -rs` green.

### U3: OpenAI-compatible HTTP adapter and the fake HTTP server

- **Module:** `modules/inference`
- **Depends on:** U1 (port types, `httpx` in main dependencies)
- **Files:** `modules/inference/adapters/openai_compat.py` (new),
  `modules/inference/tests/fake_openai_server.py` (new),
  `modules/inference/tests/test_openai_compat.py` (new).
- **Change:**
  - `OpenAICompatAdapter(provider: str, base_url: str | None, api_key: SecretStr | None = None,
    *, require_key: bool, max_body_bytes: int = 4_194_304)`. One `httpx.Client` per adapter,
    `follow_redirects=False`, `trust_env=False` (no proxy or netrc from the environment).
    If `base_url` is `None`, or `require_key` and `api_key` is `None`, every method raises
    `ProviderError("not_configured")` **before creating any connection**.
    LunaRoute is built with `require_key=True`, Ollama with `require_key=False`.
  - Headers: `Authorization: Bearer <key>` when a key is set, `Content-Type: application/json`,
    `X-AFI-Priority: <priority>`.
  - `chat`: `POST {base_url}/chat/completions` with `{"model", "messages", "max_tokens",
    "temperature", "stream": false}` plus `"logprobs": true, "top_logprobs": n` when asked.
    Parse `choices[0].message.content`, `usage.prompt_tokens`, `usage.completion_tokens`,
    and `choices[0].logprobs.content[0].top_logprobs[*].{token, logprob}`.
  - `chat_stream`: same body with `"stream": true, "stream_options": {"include_usage": true}`;
    parse SSE `data:` lines, stop at `data: [DONE]`, yield `StreamEvent(text=delta)` per
    content delta and a final `StreamEvent(done=True, input_tokens, output_tokens)`.
  - `embed`: `POST {base_url}/embeddings` with `{"model", "input": texts}`; order
    `data[*].embedding` by `index`; check the count equals `len(texts)`, every vector has
    `call.dimensions` finite floats, else `invalid_response`.
  - **Time bounds:** every request is made with `client.stream(...)` and
    `httpx.Timeout(connect=min(budget.connect_s, rem), read=min(budget.read_s, rem),
    write=min(budget.read_s, rem), pool=min(budget.connect_s, rem))`; the body is read chunk by
    chunk, checking `budget.expired()` after every chunk (raise `deadline`) and the running
    size against `max_body_bytes` (raise `invalid_response`). The response is always closed.
  - Error mapping: `httpx.ConnectError` and `ConnectTimeout` give `connect` /`timeout`;
    `ReadTimeout`, `WriteTimeout`, `PoolTimeout` give `timeout`; other `httpx.TransportError`
    gives `connect`; 401 and 403 give `auth`; 408 gives `timeout`; 429 gives `rate_limited`;
    5xx gives `server`; any other non-2xx gives `client`; a JSON or shape error gives
    `invalid_response`. Raise with `from None` so no httpx message (which may carry the
    URL) is chained into the caller's traceback text; never put a response body into an
    exception or a log line.
  - Logging: `get_logger("inference.http")`, one `DEBUG` line per request with provider,
    model name, status, error kind and latency in ms. Nothing else.
  - `tests/fake_openai_server.py`: `FakeOpenAIServer` context manager over
    `http.server.ThreadingHTTPServer(("127.0.0.1", 0), ...)` with daemon handler threads, a
    `stop` event, and `base_url` = `http://127.0.0.1:<port>/v1`. It records every request
    (`path`, `headers`, parsed JSON body) in `requests`. Behaviour is chosen by the request's
    `model` field through `behaviours: dict[str, str]` (default `ok`): `ok` (deterministic
    text `"reply:<model>"`, usage 3/5 tokens, `top_logprobs` built from a configurable
    `logprobs: dict[str, float]`), `status:<code>`, `garbage` (200, non-JSON body), `hang`
    (read the request, then wait on the stop event without replying), `trickle` (send 200
    headers, then one byte every 50 ms until stopped), `close` (close the socket without a
    response), `stream_ok` (SSE: two content deltas, a usage event, `[DONE]`),
    `stream_stall` (one delta, then wait), `stream_break` (one delta, then close),
    `wrong_dims` (embedding of the wrong length), `reply:<text>` (fixed content, for decide
    answers), and a `sentinel` hook so a test can make the reply contain a given string.
    `stop()` returns within 1 s even while handlers hang.
- **Tests (`test_openai_compat.py`, all against `FakeOpenAIServer`):**
  `test_chat_parses_text_and_usage`, `test_chat_sends_bearer_key_and_priority_header`,
  `test_chat_requests_top_logprobs_and_parses_them`, `test_stream_yields_deltas_then_usage`,
  `test_embed_orders_by_index_and_checks_dimensions`,
  `test_status_codes_map_to_error_kinds` (parametrised 400, 401, 403, 408, 429, 500, 503),
  `test_garbage_body_is_invalid_response`, `test_closed_socket_is_connect_error`,
  `test_connection_refused_is_connect_error` (a port bound then closed),
  `test_hang_raises_timeout_within_read_timeout` (read 0.3 s, elapsed < 1 s),
  `test_trickle_raises_deadline_within_budget` (deadline 0.5 s, elapsed < 1.2 s),
  `test_oversized_body_is_invalid_response`, `test_unconfigured_adapter_opens_no_connection`
  (no base URL; LunaRoute without key: server records zero requests),
  `test_error_text_never_contains_key_or_body` (key and a body sentinel absent from
  `str(exc)`, `repr(exc)` and the formatted traceback).
- **Done when:** `cd platform && pytest modules/inference/tests/test_openai_compat.py -rs` green.

### U4: Decision maths and the in-process fake provider

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/decisions.py` (new), `modules/inference/adapters/fake.py`
  (new), `modules/inference/tests/test_decisions.py` (new),
  `modules/inference/tests/test_fake_adapter.py` (new).
- **Change:**
  - `decisions.py` (pure functions, no I/O): `class InvalidDecision(ValueError)` (message
    never contains model output); `labels(n) -> list[str]` (`A`..`Z`, `ValueError` above 26);
    `instruction(options, mode) -> str` (code-owned English system text listing
    `A. <option>` lines; for `logprobs`: "answer with the single letter only"; for
    `verbalized`: "answer only with a JSON object mapping every letter to a probability");
    `from_logprobs(top: list[tuple[str, float]], labels) -> dict[str, float]` (match tokens
    after `strip()` and upper-casing to a label; combine duplicate matches with log-sum-exp;
    absent labels get 0; no label present or a non-finite logprob only gives
    `InvalidDecision`; normalise with the max-subtraction trick);
    `from_verbalized(text, labels, options) -> dict[str, float]` (strip one surrounding code
    fence; a JSON object whose keys are labels (case-insensitive) and values finite numbers
    `>= 0` with a positive sum, missing labels at 0, renormalised; else a bare label, or the
    exact text of one option compared case-folded and stripped, gives a one-hot
    distribution; anything else, unknown keys, negatives, NaN or a zero sum gives
    `InvalidDecision`); `choose(dist_by_label, labels, options) -> tuple[str, dict[str, float]]`
    returning the chosen option text (arg max, earliest label on a tie) and the
    distribution keyed by option text, re-normalised so the sum is within 1e-9 of 1.
  - `adapters/fake.py`: `FakeAdapter(script: dict[str, list[str]] | None = None)`,
    `provider = "fake"`. Keyed by `call.model_name`: the next scripted behaviour is consumed
    (the last one repeats; default `ok`). Behaviours: `ok`; `fail:<ErrorKind>` (raise
    `ProviderError(kind)`); `reply:<text>`. `ok` replies are deterministic: text
    `"fake:<model_name>:" + sha256(canonical call JSON)[:12]`; when `top_logprobs` is asked,
    a deterministic logprob per letter `A`..`Z` derived from the same hash; embeddings of
    `call.dimensions` floats in [-1, 1] derived from the hash of each text; usage
    `input_tokens = total characters // 4`, `output_tokens = len(text) // 4`.
    `chat_stream` yields the `ok` text in 3 parts then a done event. `calls: list[tuple[str, str]]`
    records `(operation, model_name)`. No sleeping, no network.
- **Tests:** `test_decisions.py`: `test_logprobs_two_labels_known_values` (logprobs
  `ln 0.75`, `ln 0.25` give 0.75 / 0.25), `test_logprobs_combines_space_prefixed_tokens`,
  `test_logprobs_without_any_label_is_invalid`, `test_logprobs_extreme_values_do_not_underflow`
  (`-1000` and `-1001`), `test_verbalized_json_is_renormalised`,
  `test_verbalized_bare_label_and_exact_option_are_one_hot`,
  `test_verbalized_rejects_unknown_key_negative_nan_zero_sum_and_prose`,
  `test_tie_goes_to_the_earliest_option`, `test_labels_boundary_26_and_27`,
  `test_distribution_invariants_hold_for_random_inputs` (seeded `random.Random(7)`, 2000
  cases over both paths and 2 to 26 options: keys equal the options, values in [0, 1], sum
  within 1e-9, choice is the arg max). `test_fake_adapter.py`:
  `test_ok_is_deterministic`, `test_script_is_consumed_in_order_then_repeats`,
  `test_fail_raises_provider_error_of_that_kind`, `test_embed_has_requested_dimensions`,
  `test_calls_are_recorded`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_decisions.py modules/inference/tests/test_fake_adapter.py -rs` green.

### U5: Cache

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/cache.py` (new), `modules/inference/tests/test_cache.py`
  (new), `modules/inference/tests/test_cache_redis.py` (new).
- **Change:** `cacheable(operation: str, level: DataLevel, *, temperature: float | None) -> bool`
  is **the** G3 rule: true only for `level in ("public", "internal")` and
  (`operation == "generate" and temperature == 0`, or `operation in ("decide", "embed")`);
  false for `stream`, `confidential`, `personal`, and anything else.
  `cache_key(*, operation, fingerprint, request_json: str) -> str` returns the sha256 hex of
  the three joined with `\x1f` (the key never contains request text). `class Cache(Protocol)`:
  `get(key) -> bytes | None`, `set(key, value: bytes, ttl_s: int) -> None`.
  `RedisCache(url, *, prefix="afi:inference:v1:", timeout_s=0.25)` builds its client with
  `redis.Redis.from_url(url, socket_connect_timeout=timeout_s, socket_timeout=timeout_s)`
  lazily; every Redis error is caught, logged once per call as
  `"inference cache unavailable: <ExceptionClassName>"` at WARNING, and treated as a miss or a
  skipped write. `MemoryCache` (dict with expiry from an injectable clock, and `gets`/`sets`
  counters for tests) and `NullCache` (always miss).
- **Tests:** `test_cache.py`: `test_cacheable_boundaries` (parametrised table: every level
  times `generate` at temperature 0 and 0.01, `decide`, `embed`, `stream`; only public and
  internal with the allowed operations are true), `test_key_has_no_request_text`,
  `test_key_changes_with_fingerprint`, `test_memory_cache_expires`,
  `test_redis_cache_unreachable_is_a_miss_and_fast` (URL `redis://127.0.0.1:1/0`, get
  returns `None` and set returns, both within 1 s, nothing raised).
  `test_cache_redis.py` (`pytestmark = pytest.mark.redis`, skip when `redis_available()` is
  false, keys under `afi_test:inference:<uuid>:` deleted in a `finally`):
  `test_round_trip_and_ttl`, `test_confidential_call_writes_no_key` (simulates the service
  decision: only writes when `cacheable(...)`; asserts `SCAN` on the prefix finds nothing
  after a confidential and a personal attempt and one key after a public one).
- **Done when:** `cd platform && pytest modules/inference/tests/test_cache.py modules/inference/tests/test_cache_redis.py -rs` green (the Redis file runs with `REDIS_URL` pointing at a live Redis).

### U6: Meter and its table

- **Module:** `modules/inference`, `kernel/tests`
- **Depends on:** U1
- **Files:** `modules/inference/meter.py` (new),
  `modules/inference/migrations/inference_0002_calls.py` (new),
  `kernel/tests/test_migrations_all.py`, `modules/inference/tests/test_meter.py` (new),
  `modules/inference/tests/test_meter_sql.py` (new).
- **Change:**
  - `meter.py`: `Outcome = Literal["ok", "failed", "cached", "blocked", "no_model",
    "interrupted"]`. `class MeterRow(BaseModel)`: `trace_id: str`, `task: str`,
    `operation: str`, `priority: str`, `data_level: str`, `provider: str | None`,
    `model: str | None`, `outcome: Outcome`, `error_kind: str | None`, `attempt: int`,
    `input_tokens: int`, `output_tokens: int`, `cost_usd: float`, `latency_ms: int`,
    `fallback_used: bool`. `class MeterTotal(BaseModel)`: `task`, `model`, `calls`,
    `failures` (outcome `failed`, `no_model` or `interrupted`), `input_tokens`,
    `output_tokens`, `cost_usd`, `mean_latency_ms`. `cost_usd(input_tokens, output_tokens,
    price_in_per_mtok, price_out_per_mtok) -> float` (tokens times price divided by
    1 000 000, rounded to 6 places). `class Meter(Protocol)`: `record(rows: list[MeterRow])`,
    `totals() -> list[MeterTotal]` (grouped by task and model, sorted).
    `MemoryMeter`, `NullMeter`, and `SqlMeter(engine: Engine | None = None)` using a Core
    `Table("calls", MetaData(schema=SCHEMA), ...)` with the columns below, `get_engine()` by
    default, one `insert` per `record` in `engine.begin()`, and the `_migrated()` pattern of
    `modules/proc_contracts/adapters/sql.py` mapping an undefined table to a clear
    `RuntimeError` subclass. `SqlMeter` does not swallow errors; the service does (U8).
  - `inference_0002_calls.py`: `revision = "inference_0002"`, `down_revision =
    "inference_0001"`; `op.create_table("calls", ..., schema="inference")` with columns
    `id` (BigInteger, PK, autoincrement), `recorded_at` (timestamptz, server default now()),
    `trace_id` String(32), `task` String(100), `operation` String(16), `priority` String(16),
    `data_level` String(16), `provider` String(16) nullable, `model` String(100) nullable,
    `outcome` String(16), `error_kind` String(32) nullable, `attempt` Integer,
    `input_tokens` Integer, `output_tokens` Integer, `cost_usd` Numeric(14, 6),
    `latency_ms` Integer, `fallback_used` Boolean; index
    `ix_inference_calls_task_model_recorded_at` on (`task`, `model`, `recorded_at`).
    `downgrade()` drops the index and the table. A frozen copy of `meter.py`'s table.
  - `kernel/tests/test_migrations_all.py`: add `"inference": {"alembic_version", "calls"},`
    to `EXPECTED_RELATIONS` (one line, nothing else).
- **Tests:** `test_meter.py`: `test_cost_is_computed_by_code` (known values, zero price gives
  0, a million tokens at 1.0 gives 1.0), `test_memory_meter_totals_group_by_task_and_model`,
  `test_failures_count_failed_no_model_and_interrupted`. `test_meter_sql.py`
  (`integration` marker, `db_available()` skip, `temporary_database` + `guarded_engine` +
  `migrations.upgrade(engine=...)` like `test_stored_alerts_sql.py`):
  `test_rows_round_trip_and_totals`,
  `test_calls_table_columns_are_exactly_the_metered_fields` (G9: reflect the table and
  compare the column-name set with the list above).
- **Done when:** `cd platform && pytest modules/inference/tests/test_meter.py modules/inference/tests/test_meter_sql.py kernel/tests/test_migrations_all.py -rs` green with `DATABASE_URL` pointing at a live PostgreSQL.

### U7: Resilience (retry, backoff, deadlines, fallback)

- **Module:** `modules/inference`
- **Depends on:** U1
- **Files:** `modules/inference/resilience.py` (new), `modules/inference/tests/test_resilience.py` (new).
- **Change:** `@dataclass(frozen=True) class ClassPolicy`: `connect_s`, `read_s`,
  `attempt_s`, `call_s`, `max_attempts`, `backoff_s`. `policy_for(priority, settings:
  InferenceSettings) -> ClassPolicy`. `@dataclass class Attempt`: `model_id`, `provider`,
  `attempt` (1-based), `ok: bool`, `error_kind: str | None`, `latency_ms: int`.
  `@dataclass class ChainOutcome(Generic[T])`: `value: T | None`, `served_by: str | None`,
  `attempts: list[Attempt]`. `run_chain(models: Sequence[M], call: Callable[[M, Budget], T],
  policy, *, model_id: Callable[[M], str], provider: Callable[[M], str],
  clock=time.monotonic, sleep=time.sleep) -> ChainOutcome[T]`:
  the whole-call deadline is `start + call_s`; for each model in order and each attempt up to
  `max_attempts`: stop everything if the remaining whole-call time is `<= 0`; build
  `Budget(connect_s=min(connect_s, rem), read_s=min(read_s, rem),
  deadline=now + min(attempt_s, rem))`; call; on success return. On `ProviderError`: record
  the attempt; if not retryable, go to the next model; if retryable and attempts remain,
  sleep `min(backoff_s * 2 ** (attempt - 1), rem)` then retry. Any other exception is
  recorded as kind `unexpected` (class name only, logged at WARNING) and moves to the next
  model. Returns `value=None` when every model failed. Logging: one DEBUG line per attempt
  with model id, attempt, ok, error kind, latency.
- **Tests (fake clock and recorded sleeps, no real waiting):**
  `test_first_model_success_makes_one_attempt`, `test_retryable_error_retries_then_succeeds`,
  `test_non_retryable_error_goes_straight_to_next_model` (auth, client, invalid_response,
  not_configured), `test_backoff_doubles_and_is_capped_by_remaining_time`,
  `test_max_attempts_one_means_no_retry`, `test_whole_call_deadline_stops_the_chain`,
  `test_attempt_budget_never_exceeds_remaining_call_time`,
  `test_unexpected_exception_falls_back`, `test_all_failed_returns_none_with_every_attempt`,
  `test_policy_for_reads_live_and_background_settings`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_resilience.py -rs` green.

### U8: Service pipeline and health

- **Module:** `modules/inference`
- **Depends on:** U1, U2, U3, U4, U5, U6, U7
- **Files:** `modules/inference/service.py`, `modules/inference/contract.py` (`health()` only,
  C7), `modules/inference/tests/test_contract.py` (replace the two stub tests only),
  `modules/inference/tests/test_service.py` (new), `modules/inference/tests/test_stream.py` (new).
- **Change:**
  - `@dataclass class Runtime`: `registry`, `adapters: dict[str, Adapter]`, `cache: Cache`,
    `meter: Meter`, `settings: InferenceSettings`, `clock`, `sleep`. `runtime()` builds the
    default once (module-level, lock-protected): registry from
    `get_settings().inference.registry_path` with `allow_fake`; adapters `lunaroute`
    (`OpenAICompatAdapter(..., require_key=True)`), `ollama` (`require_key=False`), and
    `fake` only when `allow_fake`; `RedisCache(get_settings().redis_url)` when
    `cache_enabled` else `NullCache`; meter per `settings.meter`. `use_runtime(rt)` is a
    context manager for tests that swaps it and restores the previous one.
  - `generate`, `stream`, `decide`, `embed` follow the five stages in order. Shared helpers:
    `_gate(request, operation) -> (TaskSpec, level, eligible: list[ModelEntry])` (G1:
    `UnknownTask`, then `OperationMismatch`, then `PolicyBlocked` when the configured chain
    is non-empty and no model is cleared, `NoModelAvailable` when no model is enabled for the
    operation; a `blocked` meter row is recorded for `PolicyBlocked`); the cache step (G3:
    only when `cacheable(...)`; key from `registry.fingerprint(task)` and
    `request.model_dump_json()`; a hit returns the stored result with `usage.cached=True`,
    zero tokens and cost, the stored provider and model, `fallback_used=False`, and a
    `cached` meter row); routing through `run_chain` with `policy_for(task.priority)`;
    `usage.fallback_used = served_by != task.model`; `cost_usd` from `meter.cost_usd` and the
    serving model's prices; one meter row per attempt plus `no_model` when all failed; a
    fresh `uuid4().hex` trace id per call.
  - `decide`: labels and `instruction(...)` from `decisions.py` as the first system message,
    then the caller's messages; `top_logprobs=20, max_tokens=1, temperature=0` for a
    `logprobs` model, `max_tokens=200, temperature=0` for `verbalized`. The per-model call
    function parses the reply with `from_logprobs` / `from_verbalized` and raises
    `ProviderError("invalid_response")` on `InvalidDecision`, so an unusable answer falls back
    (G2, G4). Build `Decision(choice, probabilities keyed by option, method=decide_mode)`.
  - `embed`: `EmbedCall(dimensions=<chain's dimensions>)`; a wrong count or size from an
    adapter is `invalid_response`.
  - `stream`: not a generator function. It gates, then runs `run_chain` with a per-model call
    that opens `chat_stream` and pulls the first event, then returns a generator that yields
    `StreamChunk(index=i, text=...)` (the first event included), and a last chunk with
    `done=True` and `usage`. Inside the generator, a `ProviderError` or a passed whole-call
    deadline raises `StreamInterrupted` (text: task and error kind only) and records an
    `interrupted` row; a caller that stops early (`GeneratorExit`) closes the provider
    stream and records the row with outcome `ok`. Streams are never cached.
  - `list_tasks()` / `list_models()` delegate to the registry. `transcribe` and `speak` keep
    raising `NotImplementedError` (out of scope).
  - Meter and cache calls are wrapped: any exception is logged at WARNING by class name only
    and the call carries on.
  - `health() -> ModuleHealth`: loads the runtime; `status="ok"`, `details={"tasks": n,
    "models": n, "providers_configured": {"lunaroute": bool, "ollama": bool}, "cache":
    "redis" | "off", "meter": settings.meter, "not_built": ["transcribe", "speak"]}`; on any
    exception `status="down"`, `details={"error": ExceptionClassName}`. It opens no network
    connection and never reports a URL or a key. `contract.health()` calls it (C7).
  - Docstrings on `generate`, `decide`, `stream` repeat C8.
- **Tests (all with `use_runtime` over `FakeAdapter`, `MemoryCache`, `MemoryMeter` and a
  registry from `tests/helpers.py`):**
  `test_contract.py`: `test_health_is_ok_and_lists_not_built` (replaces
  `test_health_reports_stub`), `test_transcribe_and_speak_are_not_built` (replaces
  `test_every_planned_function_is_a_stub`, parametrised over the two).
  `test_service.py`: `test_generate_returns_text_usage_and_trace`,
  `test_unknown_task_raises_before_any_adapter_call`,
  `test_decide_on_generate_task_is_operation_mismatch`,
  `test_policy_boundaries` (parametrised: levels public, internal, confidential, personal,
  unlabelled against clearances public, internal, confidential: allowed exactly when
  `clearance_allows`; a blocked call makes zero adapter calls and records a `blocked` row),
  `test_uncleared_primary_is_skipped_for_cleared_fallback` (confidential call, external
  primary, local fake fallback: served by the fallback, `fallback_used` true, primary never
  called), `test_disabled_primary_is_skipped`,
  `test_fallback_on_retryable_and_non_retryable_failures`,
  `test_all_models_fail_raises_no_model_available_with_no_payload_in_text`,
  `test_confidential_call_never_touches_the_cache` (G3: `MemoryCache.gets == sets == 0`
  for confidential, unlabelled, and a public stream; personal is blocked earlier),
  `test_public_call_is_served_from_cache_the_second_time` (second call `cached` true, the
  adapter called once), `test_temperature_above_zero_is_not_cached`,
  `test_configuration_change_invalidates_cache` (a new registry with another model: miss),
  `test_decide_keys_equal_the_options` (G4: logprobs and verbalized fake models),
  `test_invalid_decision_answer_falls_back` (fake script `reply:maybe` on the primary),
  `test_embed_wrong_dimensions_falls_back`, `test_cost_comes_from_registry_prices`,
  `test_meter_rows_per_attempt_and_per_outcome`,
  `test_meter_failure_does_not_reach_caller` (a meter whose `record` raises),
  `test_cache_failure_does_not_reach_caller` (a cache whose `get`/`set` raise),
  `test_list_tasks_and_list_models_come_from_the_registry`,
  `test_priority_class_selects_the_budget` (live and background tasks get the respective
  `ClassPolicy`, observed through the `Budget` the fake adapter receives).
  `test_stream.py`: `test_stream_raises_on_the_call_itself` (G8: `UnknownTask`,
  `OperationMismatch`, `PolicyBlocked`, `NoModelAvailable` raised by `stream(...)` without
  calling `next`), `test_stream_chunks_then_usage_on_last_chunk`,
  `test_stream_falls_back_before_first_chunk`, `test_stream_failure_after_first_chunk_is_interrupted`,
  `test_early_close_records_the_call`.
- **Done when:** `cd platform && pytest modules/inference -rs` green and `lint-imports` green.

### U9: End-to-end guarantees over HTTP, and the module documentation

- **Module:** `modules/inference`
- **Depends on:** U3, U8
- **Files:** `modules/inference/tests/test_guarantees.py` (new),
  `modules/inference/README.md` (new, in French).
- **Change:** tests only, plus documentation. Each test builds a `Runtime` with real
  `OpenAICompatAdapter`s pointed at one or two `FakeOpenAIServer`s (`provider: lunaroute`,
  `base_url` on 127.0.0.1, a test key), a registry from `tests/helpers.py`, `MemoryCache`,
  `MemoryMeter`, and small budgets (connect 0.3 s, read 0.3 s, attempt 0.5 s, call 1.5 s,
  max attempts 1 unless stated). The `README.md` documents in French: the five stages, how to
  add a task or change a model (edit `registry.yaml`, restart), the settings and env
  variables, the cache rule, the meter table, the guarantees G1 to G9, the assumption that
  LunaRoute speaks the OpenAI-compatible shape, and the **follow-up check for the key
  holder**: request and response shape, `logprobs` support for decisions, streaming with
  usage, embeddings, the priority header and the real model names and prices.
- **Tests (`test_guarantees.py`):**
  - `test_task_changes_model_by_configuration_only` (G7): the same request through two
    registries that differ only in the task's `model`; the server records the two provider-side
    names; no code changed between the calls.
  - `test_provider_failure_falls_back_without_error` (G2): parametrised primary behaviours
    `status:500`, `status:503`, `status:429`, `status:401`, `garbage`, `close`, `hang`,
    `trickle`, a refused port, and for decide `reply:maybe`; the fallback server answers;
    the caller gets a normal result with `fallback_used` true and no exception.
  - `test_blocked_call_makes_no_network_request` (G1): confidential, unlabelled, personal and
    decide-with-unlabelled-options requests on a `lunaroute` task: `PolicyBlocked`, server
    request count 0.
  - `test_unconfigured_provider_makes_no_network_request` (G1): base URL set but no key on a
    LunaRoute model: `NoModelAvailable` (or the fallback), zero requests to that server.
  - `test_provider_that_never_replies_is_bounded` (G5): primary `hang`, fallback `ok`: result
    from the fallback, elapsed `< call_s + 0.5`; both `hang`: `NoModelAvailable`, elapsed
    `< call_s + 0.5`.
  - `test_trickling_provider_is_bounded` (G5), `test_stalled_stream_is_bounded` (G5:
    `stream_stall` after the first chunk ends in `StreamInterrupted` within the bound).
  - `test_no_payload_prompt_or_key_in_logs_or_errors` (G6): `caplog.set_level(logging.DEBUG)`
    on the root logger and on `afi`, `httpx`, `httpcore`; sentinel strings in a message,
    an option, the API key and the server's reply; runs a success, a fallback, a total
    failure, a stream, a decide and an embed; asserts no sentinel in any
    `record.getMessage()`, `record.args`, `record.exc_text`, nor in `str()` of any exception
    raised to the test.
  - `test_stream_over_http_with_fallback_before_first_chunk`.
- **Done when:** `cd platform && pytest modules/inference -rs` green, elapsed for
  `test_guarantees.py` under 30 s.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, port types, settings and the `httpx` dependency that every other unit imports; the session reinstalls after this wave |
| 2 | U2, U3, U4, U5, U6, U7 | Each depends only on U1; their file lists are disjoint (registry, HTTP adapter, decisions and fake adapter, cache, meter and migration, resilience) |
| 3 | U8 | Wires U2 to U7; edits `contract.py` and `test_contract.py`, which U1 edited in wave 1 |
| 4 | U9 | End-to-end tests need U8's service and U3's adapter and fake server |

## Test strategy

- Three points of truth: the guarantees G1 to G9 and the contract changes C1 to C8 in this
  plan, the named tests, and the code. G-tests assert behaviour at the contract boundary
  (what the caller sees, what the fake server received, what the logs hold), not internal
  shapes.
- Commands, from `platform/`: `lint-imports`; `pytest modules/inference kernel -rs`; then the
  full `pytest -rs`.
- No test calls a real provider. The OpenAI-compatible adapter is exercised only against
  `FakeOpenAIServer` on `127.0.0.1` with an ephemeral port; the rest uses `FakeAdapter`.
- `test_cache_redis.py` (`redis`) and `test_meter_sql.py` plus
  `kernel/tests/test_migrations_all.py` (`integration`) skip in CI, which has no services
  (`.github/workflows/tests.yml:21-24`), and run in the image-test stage with PostgreSQL and
  Redis up. Implementers use `DATABASE_URL=postgresql+psycopg://afi:afi_local@localhost:5460/afi`
  and `REDIS_URL=redis://localhost:6390/0`. Nothing needs AFI's data files.
- Time-bound tests use real sockets and `time.monotonic()` with margins of at least 0.5 s;
  resilience logic itself is tested with a fake clock (U7), so only U3 and U9 wait for real.
- What cannot be covered here: the real LunaRoute request and response shape, `logprobs`
  support, the priority header, real model names and prices. They are the follow-up check
  listed in the README and in the pull request.

## Edge cases

- A decide request whose messages are public but whose options are unlabelled: confidential
  (C2), refused on an external model.
- 26 options accepted, 27 refused (C3); 2 options (the minimum) with a tie: the first wins.
- Logprobs: label tokens with a leading space, lower-case labels, a label missing from the
  top list (probability 0), no label at all (invalid, falls back), very negative logprobs.
- Verbalized: a JSON with a missing label (0), an unknown key, a negative or NaN value, a zero
  sum, prose around the answer (all invalid), a code fence (stripped).
- Primary disabled; primary uncleared but fallback cleared; every model uncleared
  (`PolicyBlocked`); every model disabled (`NoModelAvailable`); a chain of one.
- `max_attempts = 1` (no retry); the whole-call deadline exhausted before the fallback is
  tried; backoff longer than the remaining time.
- A cache hit for a public call after the registry changed the task's model: a miss (the
  fingerprint is in the key).
- `temperature` exactly 0 cached, 0.01 not.
- A stream whose caller stops after one chunk; a stream that fails after one chunk.
- Redis down: calls succeed, uncached; PostgreSQL down: calls succeed, unmetered, one
  WARNING by class name each.
- An empty LunaRoute key in `.env` (`LUNAROUTE_API_KEY=`): treat an empty `SecretStr` as
  absent, so the adapter is `not_configured` (test in U1's `test_settings.py` as
  `test_empty_key_counts_as_absent`; the `InferenceSettings` validator turns `""` into `None`).

## Project rules

- **Numbers from code.** Cost is computed from token counts and registry prices; decision
  probabilities are computed by code from logprobs or validated and renormalised from the
  model's JSON; the choice is the arg max computed by code. C8's docstrings say generated
  text and decision probabilities are model output that a caller never treats as a deadline,
  penalty, threshold, amount or risk score. This module produces no business number.
- **Humans decide.** Not touched by any action here: inference performs no award, approval,
  signature, notification or payment. C8 states that a `Decision` is a suggestion and never
  stands in for a person's confirmation.
- **Data protection.** The gate refuses before any network activity a call above the
  clearance of every model in its chain; unlabelled counts as confidential (messages, embed
  texts and now decide options); personal is always refused; no external provider can be
  cleared above `internal` (contract validator, and the registry test
  `test_refuses_external_model_cleared_confidential`); confidential and personal calls never
  reach Redis (G3); logs and errors carry no payload (G6); the meter has no payload column
  (G9). Pseudonymisation and the outbound scan arrive with #6.
- **Every model call through `inference` by task name.** Requests name a task, never a model;
  the registry is the only place a model is chosen.
- **No cross-module import.** `inference` imports only `kernel.*` and its own files; it does
  not call `guards` (stub). `lint-imports` is part of every unit's Done when.
- **No API key in the repository.** The key is read from `LUNAROUTE_API_KEY` as a `SecretStr`;
  `.env.example` keeps an empty value; the registry schema forbids unknown fields, so a key
  cannot be put into `registry.yaml`; tests use a made-up key against `127.0.0.1` only.
- **Documents and web pages are data.** This module fetches no page and follows no redirect
  (`follow_redirects=False`). Callers place document text in messages with its level;
  `guards.wrap_untrusted` (#6) will mark it. `decide`'s answer is constrained to the option
  set, so injected text cannot widen it.
- **Citations, languages.** Not touched: no legal statement, no user-facing text. The module
  README is in French.

## Interaction surface

- **Other consumers:** none today. No file outside `modules/inference` imports it (scout grep
  over `platform/`); `app/api.py`, `app/voice.py`, `modules/guards/contract.py` and
  `modules/language/contract.py` only mention it in text.
- **Health route:** `app/tests/test_api.py:15-18` calls `/health/inference` and accepts
  `ok`. `service.health()` must not open a network connection or fail when Redis or
  PostgreSQL is down; it loads the shipped registry only.
- **Module boundaries:** `modules.inference` stays in the independence contract
  (`pyproject.toml:61`); new imports are `httpx`, `redis`, `yaml`, `sqlalchemy` and
  `kernel.*` only.
- **Schema:** new table `inference.calls` by `inference_0002`; `EXPECTED_RELATIONS` gains
  `"inference": {"alembic_version", "calls"}`; no cross-schema key. The `migrate` service in
  `docker-compose.yml` applies it with every other history.
- **Settings and env:** `Settings.inference` is new; no existing field changes. Containers get
  the new variables through `.env` (`docker-compose.yml:6-8`).
- **Events and jobs:** none. Nothing is published on the bus; the daily job does not call a
  model yet.
- **Roles and screens:** none. No route other than health, no screen.
- **Concurrent work (#93, branch `issue-72-data-dependent-tests-ci`):** the only file both
  change is `platform/pyproject.toml` (#93: pytest marker text; this plan: one dependency
  line and a new `package-data` table, different hunks). This plan does not touch
  `platform/conftest.py`, `kernel/testing.py`, `README.md` or any test directory #93
  edits. Whichever of the two pull requests merges second rebases; the conflict, if any, is
  mechanical. Once #93's skip gate is on main, `AFI_TESTS_FORBID_SKIPS=1` makes the
  `redis` and `integration` tests here fail rather than skip when services are missing,
  which is the intended behaviour in the image-test stage.

## Risks and open questions

- No `BLOCKING` question: the scope ruling on the issue settles what would otherwise block.
- Non-blocking, to confirm with the key holder (follow-up check in the pull request): that
  LunaRoute accepts the OpenAI-compatible request and response shape at
  `LUNAROUTE_BASE_URL` (assumed to end in `/v1`); `logprobs` and `top_logprobs` support
  (if absent, set `decide_mode: verbalized` in the registry, no code change); streaming with
  `stream_options.include_usage`; the embeddings endpoint and dimension; the priority header
  name and values; real model names and prices (all `to_confirm`, prices 0 until then, so
  `cost_usd` is 0 for now).
- Non-blocking: whether Ollama's OpenAI-compatible endpoint returns `logprobs` in the version
  AFI runs; the shipped registry uses `verbalized` for it, which needs nothing from Ollama.
- Non-blocking: `trust_env=False` ignores `HTTP(S)_PROXY`. If AFI's network needs a proxy to
  reach LunaRoute, add an explicit `INFERENCE_HTTP_PROXY` setting later rather than reading
  the environment implicitly.
- Risk: the whole-call deadlines are guesses (60 s live, 600 s background). They are settings.
- Open blocker issues: none. #2 (contracts) is closed.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs`, with PostgreSQL and Redis up for the
   `integration` and `redis` tests (no skip in `modules/inference` with services up).
2. Real path without a key: `docker compose up -d`, then `curl localhost:8000/health/inference`
   shows `status: ok`, the task and model counts and `providers_configured` all false;
   `python -m kernel.migrations upgrade` creates `inference.calls`. A call from a Python shell
   inside the api container on `proc.legal_qa` with a public message raises
   `NoModelAvailable` without any outbound connection (nothing configured), and one row with
   outcome `failed`, kind `not_configured`, appears per model in `inference.calls`.
3. With a key (follow-up, by the key holder): set `LUNAROUTE_BASE_URL` and `LUNAROUTE_API_KEY`
   in `.env`, run one `generate`, one `stream`, one `decide` and one `embed` on public test
   text, and check the shapes listed under Risks.
4. Regression signals after merge: any test in `test_guarantees.py` failing; a `health`
   status `down`; an `inference.calls` row with a provider for a blocked call.

## Out of scope

- `transcribe` and `speak` (#13): still `NotImplementedError`.
- Pseudonymisation, `redact_personal_data` and the outbound scanner (#6): the gate is the
  level check alone until then.
- Anthropic and OpenAI adapters (#16): the registry accepts those providers only disabled.
- Call recording and replay (#21), concurrency caps and the cost dashboard (#23): the meter
  stores the rows; reading totals through the contract is left to #23.
- An Ollama service in `docker-compose.yml`: the adapter is ready; wiring a container is a
  delivery decision.
- Evaluation sets (tracked under ops).

## Design review

To be filled in by the planner after the Codex audit and red team.
