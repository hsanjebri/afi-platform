# OpenTelemetry traces, logs and metrics per module

- **Issue:** #19 (kata `8asj`)
- **Status:** Draft
- **Kind / product:** ops · platform
- **Modules touched:** `platform/kernel/telemetry` (new package replacing `kernel/telemetry.py`), `platform/kernel/events.py`, `platform/kernel/config.py`, `platform/app` (`api.py`, `voice.py`, `worker.py`), `platform/conftest.py`, `platform/pyproject.toml`, one line at the end of each of the 28 `platform/modules/*/contract.py`, `platform/modules/agent/isolation.py`, `docker-compose.yml`, `.env.example`, `docs/`
- **Plan item:** S2-01 Traces par module (`docs/PLAN.md:99`)
- **Date:** 2026-11-28
- **Base branch:** `origin/main` (head `59cc8fe`)
- **Worktree / branch:** `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-19-opentelemetry`, `issue-19-opentelemetry`
- **Unblocks:** #22 (per-module admin pages: last calls, errors, p95 latency, log level). Related: #20 (Langfuse), #23 (concurrency and cost). Neither of those is planned here; the read surface #22 needs is.

## Context

The platform is one modular monolith with three long-running entry points (the `api` and `voice`
FastAPI apps and the Celery `worker`). Its 28 modules talk only through `contract.py`. Today a
request leaves no trail: logs are plain text, carry no request id, and half the modules log on
`modules.*` loggers that have no handler of their own. No span or metric exists anywhere. When a
request crosses three modules and fails in the third, nobody can say which call it was, how long
each step took, or which log lines belong to it.

The issue asks for three things: a span named `module.operation` on every contract call, JSON logs
carrying the module name and a request id, and metrics tagged by module. It is done when one request
can be followed end to end across modules. Issue #22 (admin pages showing each module's last calls,
errors and p95 latency) is blocked on this work, so #19 also ships the small in-process read surface
#22 will display.

The hard part is privacy, not plumbing. Several modules already promise "no text in logs" and prove it
with sentinel tests. Telemetry must keep that promise everywhere: no prompt, reply, option, original
value, personal data or key may reach a span attribute, a log line, a metric label or an exporter.
Metric labels must stay bounded (no ids, no free text). And tests and CI must need no collector and no
network.

## Current state

Evidence is from the worktree at `59cc8fe`. Paths are relative to `platform/` unless they start with
a repository folder.

- `kernel/telemetry.py:1`: "Logging and timing helpers shared by every module (OpenTelemetry can plug
  in here later)". `get_logger(name)` (`:10-17`) attaches one plain-text `StreamHandler`
  (`_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"`, `:7`) to the `afi` logger at INFO and
  returns `afi.<name>`. `timed()` (`:20-29`) logs "took N ms"; it has no call site. Its only test is
  `kernel/tests/test_events_telemetry.py::test_timed_records_duration`.
- Logger naming is mixed. `get_logger` is used by `app/bus.py:22`, `app/worker.py:16`,
  `kernel/events.py:30` (`get_logger("kernel.events")`), `kernel/events_redis.py:20`,
  `modules/guards/service.py:17`, `modules/agent/graph.py:15`, `modules/inference/adapters/openai_compat.py:34`
  and the voice adapters. About 40 other files use `logging.getLogger(__name__)` (for example
  `modules/inference/meter.py:27`, `modules/proc_or/service.py:26`, `app/api.py:52`). Those `modules.*`
  and `app.*` loggers have no handler, so their INFO lines reach nothing outside uvicorn's or Celery's
  root setup. No `basicConfig` or `dictConfig` exists in `platform/`.
- No request id, no `X-Request-ID`, no `traceparent`, no named `ContextVar` and no ASGI middleware exist
  anywhere in `platform/` (grep over `platform/` for each term).
- `app/api.py:62-64`: a module-level `app = FastAPI(title=..., lifespan=lifespan, dependencies=[Depends(enforce_access)])`.
  `:65` adds only the `RequestValidationError` handler. `:71` includes the 15 module routers with no prefix.
  Routes are `APIRouter` path templates, for example `modules/proc_or/adapters/http.py:14`
  `@router.get("/tenders/{n}/risk")`. `app/access.py:141` already reads `request.scope.get("route").path`,
  so the matched template is available in the scope.
- `app/voice.py:22`: `FastAPI(title="AFI platform voice", lifespan=lifespan)`, a single `/health` route.
- **FastAPI's native telemetry is on by default.** The venv has fastapi 0.165, which depends on
  `opentelemetry-api>=1.44.0` and builds its config at `fastapi/applications.py:1040-1051` with
  `"tracing": True, "metrics": True, "logs": True, "operation_spans": True`. It records against the
  **global** OTel providers. It writes `url.path` and the raw `url.query` (`fastapi/telemetry/_asgi.py:304-315`)
  and keeps the request body in `TelemetryData.body` (`fastapi/telemetry/_api.py:104`, `routing.py:519`).
  It does nothing today only because no global SDK provider is set. `pyproject.toml:11` declares `fastapi>=0.115`,
  a version that has no `telemetry` argument.
- Process launch: `platform/Dockerfile:37` and `docker-compose.yml:86` run
  `uvicorn app.api:app --host 0.0.0.0 --port 8000` with uvicorn's default access log, which prints
  the raw path and query string (routes take query parameters, for example `/or/backtest?as_of=...`).
  The worker runs `celery -A app.worker worker -B ...` (`docker-compose.yml:106`), beat inside it.
  Voice runs `uvicorn app.voice:app` (`docker-compose.yml:123`).
- `app/worker.py:22`: `celery = Celery("afi_platform", ...)` with no logging configuration, so Celery
  hijacks the root logger. Signals `worker_init` (`:51`), `worker_ready` (`:56`) and `worker_shutdown`
  (`:71`) only wire the event bus. The tasks are `platform.ping` (`:82`), `proc_contracts.daily_alerts`
  (`:88`), `insights.nightly_summaries` (`:108`), `proc_watch.daily_run` (`:118`) and
  `dalila_sources.read_sources` (`:129`). Beat starts them all. The only producer outside beat is
  `app/healthcheck.py:110` (`send_task("platform.ping")`), and no HTTP route enqueues a task.
- Event bus, `kernel/events.py`: `Event` is a frozen dataclass (`:35-36`) with `name, payload, source,
  at, id` and no metadata field. `encode_event` (`:53`) writes `{"v","id","name","source","at","payload"}`.
  `decode_event` (`:76`) requires those keys and `v == 1` (`:91`), and ignores unknown keys.
  `EventBus.deliver` (`:142`) runs the handlers and logs a failure as name, id, handler and exception
  type only. `dispatch` (`:161`) calls `deliver`. `publish` (`:165`) dispatches synchronously in
  memory mode, or only sends with a transport. The Redis consumer calls `deliver` from its own thread
  (`kernel/events_redis.py:201`), so no request context reaches handlers in another process.
- Settings: `kernel/config.py:162` `Settings(BaseSettings)` with explicit `validation_alias` per field
  (for example `:169` `events_transport ... validation_alias="EVENTS_TRANSPORT"`). An invalid value
  raises at the first `get_settings()` (`:220`, cached).
- Contracts: 28 `modules/*/contract.py`, about 240 public functions. Almost all are sync delegations of
  the form `from modules.X import service; return service.f(...)`. The exceptions that matter for a
  wrapper are:
  - two `async def` functions, `modules/voice/contract.py:311` `run_room` and `:318` `livekit_entrypoint`;
  - one `@contextmanager` function, `modules/insights/contract.py:357` `capture_store`;
  - one function returning a lazy generator, `modules/inference/contract.py:336` `stream`. Its docstring
    says `StreamInterrupted` is raised "during iteration";
  - re-exports defined in the module's own package, for example `modules/proc_rules/contract.py:4-15`,
    `modules/grounding/contract.py:3-4` and `modules/proc_legal_assistant/contract.py:7`;
  - re-exports of kernel names such as `modules/inference/contract.py:25` (`kernel.data_levels`).
  No contract has a module-level `__getattr__`, an `@lru_cache`'d function of its own, or an async
  generator. About 129 tests do `monkeypatch.setattr(<contract>, "f", ...)`, for example
  `modules/identity/tests/test_http.py:240`. `identity.current_user` (`modules/identity/contract.py:178`)
  is used as a FastAPI dependency (`modules/proc_contracts/adapters/http.py:49`). The prefix
  `modules.proc_legal` is also a prefix of `modules.proc_legal_assistant`.
- `modules/agent/isolation.py:21-23`: `run_isolated` runs the LangGraph graph in a fresh, empty
  `contextvars.Context()`, so a request id or the current span would not reach graph nodes.
  `modules/agent/ports.py:24-31` captures the caller's context when `InferenceModels()` is built
  (`modules/agent/service.py:13`, in the caller's context, before isolation) and runs each model call
  in a copy of it. Model calls therefore already inherit the caller's telemetry context; other graph
  nodes do not.
- Privacy prior art to copy:
  - `modules/inference/meter.py:1-7, 36-51`: one row per call holding only enums, counts and latency;
    `trace_id` is an inference-local id, not an OTel id.
  - `modules/guards/contract.py:182-194` `EgressRecord`: a digest, never the payload.
  - `modules/proc_contracts/adapters/telegram.py:53-69`: a masking `logging.Filter` on `httpx`/`httpcore`.
  - Sentinel tests: `modules/guards/tests/test_leaks.py:225`, `modules/voice/tests/test_guarantees.py:63`
    (inspects `str(record.__dict__)` and `exc_info`), `modules/ocr/tests/test_guarantees.py:122-150`.
    All three first assert that the log is not empty.
- Dependencies: the venv has `opentelemetry-api 1.45.2` (pulled by fastapi) and `protobuf 6.33.6`.
  `opentelemetry-sdk`, the exporters and `livekit-agents` are not installed. CI installs `pip install -e ".[dev]"`
  only, so the voice extra is absent in CI. Pin style is lower bounds, with an upper major bound for a
  few packages (`langgraph>=1.2.24,<2`).
- Tests: `kernel/pytest_skip_gate.py` fails the CI session on any skip not marked `afi_data` or
  `dalila_dump`, so `pytest.importorskip` is not an option. Sharding (`scripts/shard_tests.py`,
  `scripts/test_durations.json`) needs no entry for a new file. `conftest.py:101-139` has autouse
  fixtures for stores and none for logging. `ops_tests/test_compose.py` holds Docker-free compose checkers
  (`check_healthchecks` `:48`, `check_one_shot` `:61`, `check_image_tags` `:79`, ...). The only `profiles:`
  use in compose is the `load` service (`profiles: [tools]`).
- `scripts/docker/smoke.sh:319-329` greps the whole compose log for forbidden secret literals only. It
  does not parse the log format, and no test or script asserts on the plain-text layout (grep for
  `asctime|levelname|_FORMAT` hits only `kernel/telemetry.py:7`).
- Timing-sensitive tests: `modules/language/tests/timing.py:31-40` (relative, against a large-text
  reference workload measured in milliseconds, 12x), `modules/inference/tests/test_guards_wiring.py:55`
  (seconds) and `app/tests/test_worker_events.py:125-137` (seconds). A wrapper overhead of a few
  microseconds per call is far below all of them.

**What does not exist**

- No OpenTelemetry SDK, exporter, span, metric, propagator or provider anywhere in our code.
- No request id, trace context, middleware, JSON formatter, or log filter adding module or request id.
- No Celery header propagation (no `before_task_publish`, `task_prerun` or `task_postrun` receivers),
  and no `setup_logging` receiver.
- No trace field in the event envelope.
- No wrapper, decorator or registry over contract functions, and no list of contracts in code.
- No telemetry settings, no collector or trace backend in compose, no observability doc, and no
  telemetry test helper or logging-reset fixture.

## Approach

**One kernel package, `kernel/telemetry/`, owns every telemetry decision, and AFI code never touches an
OTel global.** It replaces `kernel/telemetry.py`, and `get_logger` and `timed` keep their signatures.
It builds its own `TracerProvider` and `MeterProvider` and never calls `trace.set_tracer_provider` or
`metrics.set_meter_provider`. This keeps fastapi's native telemetry, langsmith and redis's optional OTel
hooks inert, and lets tests swap providers freely. Context propagation uses the OTel context API (a
contextvar) and an explicit W3C `TraceContextTextMapPropagator`, never the global propagator, which by
default also carries baggage.

**Spans per contract call, by one line per contract.** Every `modules/<m>/contract.py` ends with
`trace_contract(__name__)`. At import time this replaces each public plain function whose `__module__`
is `modules.<m>` or starts with `modules.<m>.` by a `functools.wraps` wrapper that opens a span
`<m>.<function name>`. The replacement runs at the end of the module body, so every
`from modules.<m>.contract import f` elsewhere binds the wrapper. Monkeypatching `contract.f` still
works. An explicit line was chosen over an import hook on `modules/__init__.py` because it is
greppable, has no import-system magic, and a guard test proves no contract forgot it.

The wrapper handles four shapes:

- sync functions get a sync wrapper;
- coroutine functions get an `async def` wrapper, so FastAPI and livekit still see a coroutine function;
- `@contextmanager` functions get a context-manager wrapper whose span covers the `with` body;
- a call whose result is a generator object gets a wrapping generator. Its span stays open across
  iteration and makes itself current only while the inner generator runs. It ends on exhaustion, error
  or `close()`.

**HTTP edge.** A pure ASGI middleware, `kernel/telemetry/asgi.py`, is added to both FastAPI apps. For
each request it:

- accepts an incoming `X-Request-ID` only if it matches `^[A-Za-z0-9_-]{8,64}$`, and otherwise mints
  `uuid4().hex`;
- accepts an incoming W3C `traceparent` only if it matches the strict W3C pattern;
- opens a SERVER span, renamed `HTTP <METHOD> <route template>` once routing has matched;
- echoes `x-request-id` on the response;
- records the HTTP metrics;
- writes one access line on logger `afi.http`.

Health and readiness routes log their access line at DEBUG. Both apps pass `telemetry={...all False...}`
to `FastAPI(...)`, so fastapi's own instrumentation, which records raw paths, query strings and bodies,
stays off even if some library later sets a global provider. `configure_logging` silences
`uvicorn.access` for the `api` and `voice` services, which removes today's raw-query access log.

**Worker.**

- A `setup_logging` receiver stops Celery from hijacking the root logger.
- `worker_init` and `worker_process_init` call `configure_telemetry("worker")`. The second exists
  because prefork children must rebuild exporter threads after the fork.
- `before_task_publish` writes the carrier into the task headers `afi_request_id` and `traceparent`.
- `task_prerun` restores the carrier, or mints a new request id for beat runs, and opens a span
  `task <task name>`. `task_postrun` closes it, keyed by task id.

**Event bus.** `Event` gains `trace: Mapping[str, str]` (default empty, excluded from equality).
`publish` fills it from the current carrier. `encode_event` writes a `"trace"` key only when the carrier
is non-empty, so envelopes published outside any request are byte-for-byte unchanged. `decode_event`
keeps a valid carrier and silently drops an invalid one; it never raises for it. `deliver` runs the
handlers inside the restored carrier and an `event deliver` span. A request that publishes an event
handled in the worker therefore keeps one trace id and one request id across both processes.

**Agent isolation.** `run_isolated` still runs the graph in a fresh, empty context, but first restores
the AFI carrier (request id and traceparent, ids only) inside it. Foreign context variables, such as
LangChain's tracing variables, stay invisible.

**Logs.** One JSON line per record on stderr, with exactly these keys:

- `ts`, `level`, `logger`, `module`, `service`, `message`;
- `request_id`, `trace_id`, `span_id`, each null when absent;
- on an exception, `error_type` and `stack`.

`module` is derived from the logger name:

| Logger name | `module` |
| --- | --- |
| `modules.<m>...` | `<m>` |
| `afi.<first>...` | `<first>` |
| `app.*` | `app` |
| `kernel.*` | `kernel` |
| anything else | its first dotted segment |

`message` is `record.getMessage()`. That text remains the emitting code's responsibility, as the existing
sentinel tests already enforce. The formatter never writes the exception message, `record.args`
separately, locals, or any `extra=` attribute.

`configure_logging` installs one handler on the root logger with the root level WARNING, and sets the
`afi`, `app`, `kernel` and `modules` loggers to `AFI_LOG_LEVEL` (default INFO). Third-party INFO chatter,
including `httpx` request URLs, stays as quiet as today. `get_logger` keeps its lazy behaviour: if no
AFI handler exists it attaches the JSON handler to the `afi` logger at INFO, exactly where the old one
sat. It reads no settings, and it never touches the `modules`, `app` or `kernel` levels, so existing
DEBUG caplog tests behave as before.

**Metrics.** Instruments are created by the kernel-owned meter. Every attribute value comes from a bounded set:

| Instrument | Unit | Attributes |
| --- | --- | --- |
| `afi.contract.calls` (counter) | `{call}` | `afi.module`, `afi.operation`, `afi.outcome` |
| `afi.contract.duration` (histogram) | `ms` | `afi.module`, `afi.operation`, `afi.outcome` |
| `afi.http.server.requests` (counter) | `{request}` | `http.request.method`, `http.route`, `http.response.status_code` |
| `afi.http.server.duration` (histogram) | `ms` | `http.request.method`, `http.route`, `http.response.status_code` |
| `afi.task.runs` (counter) | `{run}` | `afi.task`, `afi.outcome` |
| `afi.task.duration` (histogram) | `ms` | `afi.task`, `afi.outcome` |

The bounded sets are:

- `afi.outcome` ∈ {`ok`, `error`, `cancelled`};
- `afi.module` and `afi.operation` match `^[a-z_][a-z0-9_]{0,63}$`, otherwise the value is `invalid`;
- the method is one of the nine standard methods, otherwise `_OTHER`;
- the route is the matched template, otherwise `unmatched`;
- `afi.task` is a registered task name, otherwise `unregistered`.

Histogram buckets are 1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000 and 30000 ms.

**Exporters are off by default.** Settings in `kernel/config.py`:

| Variable | Values | Default |
| --- | --- | --- |
| `AFI_TELEMETRY_TRACES` | `none`, `console`, `otlp` | `none` |
| `AFI_TELEMETRY_METRICS` | `none`, `console`, `otlp` | `none` |
| `AFI_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` |

An invalid value fails at startup, like every other setting. `otlp` uses
`opentelemetry-exporter-otlp-proto-http` behind a `BatchSpanProcessor` (bounded queue, drop when full)
or a `PeriodicExportingMetricReader` (60 s). It reads the standard `OTEL_EXPORTER_OTLP_ENDPOINT` and
`OTEL_EXPORTER_OTLP_HEADERS` itself; AFI never reads or logs them.

With `none`, the tracer provider has no processor and an `ALWAYS_OFF` root sampler. The SDK still mints
valid trace and span ids, so logs correlate, at the cost of a non-recording span. The `Resource` is built
with `Resource({...})`, not `Resource.create()`, and holds only `service.name` (`afi-<service>`),
`service.namespace` (`afi`) and `service.version`. Compose gains a `jaeger` service under
`profiles: [observability]`, so the default `docker compose up`, the smoke script and the fresh-machine
path are unchanged.

**Read surface for #22.** `kernel/telemetry/recent.py` keeps, per module and per process, the last 200
contract calls. Each record holds module, operation, outcome, error type, duration, end time, request id
and trace id. The module exposes:

- `recent_calls(module=None, limit=50)`, newest first;
- `module_stats(module)`, giving calls, errors and nearest-rank p95 over the window;
- `traced_modules()`;
- `clear_recent_calls()`.

#22 decides how to aggregate across processes and how to change log levels. The logger namespaces are
`modules.<m>` and `afi.<m>`, and are documented.

Rejected alternatives:

- `opentelemetry-instrumentation-fastapi` and `-celery`, and fastapi's native telemetry: they record
  raw URLs, query strings, client addresses or bodies under an attribute set we do not control.
- SQLAlchemy, Redis and httpx auto-instrumentation: SQL text and URLs carry values.
- OTLP log export: the Python logs SDK is still experimental, and stdout JSON with trace ids already
  correlates in any backend.

### Guarantees (each one is a rule with a test that fails if it is broken)

- **G1 Coverage.** Every public plain function defined in a module's own package and exposed by its
  `contract.py` is traced, under the span name `<module>.<attribute name>`.
  `app/tests/test_contract_tracing.py::test_every_contract_function_is_traced`.
- **G2 Span content.** A span carries only allowlisted attributes, and its name and status carry no
  argument, return value, exception message, path value, query string or header. There are no span
  events (exceptions are never recorded) and the status description is empty. The allowlist is
  enforced in one place, `kernel/telemetry/tracing.py::operation_span`:

  | Span kind | Attributes |
  | --- | --- |
  | contract | `afi.module`, `afi.operation`, `afi.outcome`, `error.type` |
  | server | `http.request.method`, `http.route`, `http.response.status_code`, `afi.request_id`, `afi.outcome`, `error.type` |
  | task | `afi.task`, `afi.request_id`, `afi.outcome`, `error.type` |
  | event | `afi.event`, `afi.outcome`, `error.type` |

  Tests: `kernel/tests/test_telemetry_contracts.py::test_span_carries_no_argument_result_or_exception_text`,
  `kernel/tests/test_telemetry_asgi.py::test_server_span_has_no_path_query_or_header_text`,
  `kernel/tests/test_telemetry_config.py::test_operation_span_drops_unlisted_attributes`.
- **G3 Log content.** A JSON log line has exactly the listed keys. It never contains an exception
  message, an `extra=` attribute or local variables. `kernel/tests/test_telemetry_logs.py::test_json_line_has_only_allowlisted_keys`,
  `::test_exception_message_and_extra_never_written`.
- **G4 Bounded labels.** Every metric attribute key is in the per-instrument allowlist and every value
  is in its bounded set. `kernel/tests/test_telemetry_contracts.py::test_metric_attributes_are_bounded`,
  `kernel/tests/test_telemetry_asgi.py::test_http_metric_attributes_are_bounded`.
- **G5 Request id input.** An incoming `X-Request-ID` is kept if and only if it matches
  `^[A-Za-z0-9_-]{8,64}$`. Otherwise a fresh 32-hex id replaces it, and the response always carries
  `x-request-id`. `kernel/tests/test_telemetry_context.py::test_request_id_boundaries` (7, 8, 64 and 65
  characters, space, `@`, CR/LF, non-ASCII), `kernel/tests/test_telemetry_asgi.py::test_response_echoes_request_id`.
- **G6 No globals.** `configure_telemetry` never sets a global OTel provider, and fastapi's native
  telemetry records nothing even when a global SDK provider exists.
  `kernel/tests/test_telemetry_config.py::test_configure_never_sets_global_providers`,
  `app/tests/test_request_telemetry.py::test_fastapi_native_telemetry_records_nothing`, which runs in a
  subprocess because a global provider can be set only once per process.
- **G7 Never changes the call.** A traced call returns the same value and raises the same exception
  object as the untraced function, even when telemetry recording itself raises.
  `kernel/tests/test_telemetry_contracts.py::test_recorder_failure_does_not_change_result`,
  `::test_same_exception_object_reraised`.
- **G8 Export never blocks a call.** With `AFI_TELEMETRY_TRACES=otlp` pointed at a closed local port,
  500 traced calls complete in under 2 s. `kernel/tests/test_telemetry_config.py::test_unreachable_otlp_endpoint_does_not_slow_calls`.
  It uses `http://127.0.0.1:9`, a loopback port with nothing listening, so it needs no network.
- **G9 Off by default.** With no telemetry variable set, no exporter or reader is attached.
  `kernel/tests/test_telemetry_config.py::test_defaults_attach_no_exporter`, and
  `ops_tests/test_compose_observability.py::test_observability_is_opt_in`.
- **G10 Bad carriers are dropped, not dead-lettered.** An envelope whose `trace` is malformed decodes
  to an event with an empty carrier and is delivered. `kernel/tests/test_events_trace.py::test_malformed_trace_is_dropped_not_rejected`.
- **G11 Window and p95.** `module_stats` uses the last 200 calls of the module in this process, with
  nearest-rank p95 (`sorted[ceil(0.95*n) - 1]`). For 0 calls p95 is `None`; for 1 call it is that
  call's duration. `kernel/tests/test_telemetry_recent.py`.
- **G12 No raw access log.** For `api` and `voice`, `uvicorn.access` emits nothing.
  `kernel/tests/test_telemetry_logs.py::test_access_logger_silenced_for_http_services`.
- **G13 End to end.** One HTTP request crossing two modules yields one trace and one request id. It
  holds the server span, `proc_or.tender_risk` under it, and `proc_contracts.*` spans under that, all
  with the same trace id. The access log line carries the request id, and an event published during
  the request is delivered under the same trace and request id. `app/tests/test_request_trace_end_to_end.py`.

## Work units

Common rules for every unit:

- Run from `platform/` in the venv the dispatching session provides. Never install anything.
- Never print an env file.
- Tests use synthetic sentinels such as `"SENTINEL-7f3a"`, never AFI data.
- No issue numbers in code or comments.
- Each test file that inspects logs first asserts the log is not empty.

### U0: Dependencies

- **Module:** `platform/pyproject.toml`
- **Depends on:** none
- **Files:** `platform/pyproject.toml`
- **Change:** in `[project] dependencies`, raise the floor to `"fastapi>=0.165"`, with an inline comment
  that the `telemetry=` argument used to switch native telemetry off exists from 0.165. Add
  `"opentelemetry-api>=1.45.2,<2"`, `"opentelemetry-sdk>=1.45.2,<2"` and
  `"opentelemetry-exporter-otlp-proto-http>=1.45.2,<2"`, with an inline comment: kernel-owned providers,
  exporters off by default. Nothing else changes.
- **Tests:** none of its own. `ops_tests` must stay green.
- **Done when:** `cd platform && python -m pytest ops_tests -q` is green. The dispatching session then
  reinstalls the venv with `pip install -e ".[dev]"`, and `python -c "import opentelemetry.sdk, opentelemetry.exporter.otlp.proto.http"`
  succeeds before wave 2 starts.

### U1: Kernel telemetry package: request context and JSON logs

- **Module:** `platform/kernel/telemetry`
- **Depends on:** none. It uses only `opentelemetry-api`, already installed through fastapi.
- **Files:** delete `platform/kernel/telemetry.py`. Create `platform/kernel/telemetry/__init__.py`,
  `platform/kernel/telemetry/context.py`, `platform/kernel/telemetry/logs.py`,
  `platform/kernel/tests/test_telemetry_context.py` and `platform/kernel/tests/test_telemetry_logs.py`.
- **Change:**
  - `context.py`:
    - `REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")` and `TRACEPARENT_PATTERN = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")`.
      All-zero trace or span ids are invalid.
    - `new_request_id() -> str` returns `uuid4().hex`.
    - `accept_request_id(value: str | None) -> str` returns the value if it matches, otherwise a new one.
    - `current_request_id() -> str | None` reads a private `ContextVar`.
    - `request_scope(request_id: str | None = None)` is a context manager that sets the var to
      `accept_request_id(request_id)` and resets it on exit.
    - `current_ids() -> tuple[str | None, str | None]` returns the current span's trace id (32 hex) and
      span id (16 hex), or `(None, None)` when the span context is invalid.
    - `capture() -> dict[str, str]` returns `{"afi_request_id": ..., "traceparent": ...}`, each key
      present only when valid. `traceparent` is injected with an explicit
      `TraceContextTextMapPropagator()`, never `opentelemetry.propagate`'s global one.
    - `restored(carrier: Mapping[str, str] | None)` is a context manager. It validates each value
      against its pattern (ignoring anything else, any other key, and non-str values), attaches the
      extracted span context with `opentelemetry.context.attach`, sets the request id (minting one if
      absent), and detaches and resets on exit.
    - `clean_carrier(value: object) -> dict[str, str]` returns only the valid entries of a mapping, or
      `{}` for anything else. It never raises.
  - `logs.py`:
    - `JsonFormatter` writes one compact JSON object per record (`ensure_ascii=False`) with the keys of
      G3:
      - `ts` is ISO 8601 UTC with milliseconds;
      - `module` follows the logger-name rule in the Approach;
      - `service` is the configured service, or null;
      - `request_id`, `trace_id` and `span_id` are read at format time from `context.py`;
      - on `exc_info`, `error_type` is `type(exc).__qualname__` and `stack` is a list of at most 30
        `"<file basename>:<lineno>:<function>"` strings from the traceback, innermost last.
      It never writes `str(exc)`, `record.args`, `exc_text`, locals or extra attributes.
    - `configure_logging(service: str, *, level: str = "INFO", stream=None)`:
      - removes every handler carrying the marker attribute `_afi_telemetry` from the root and `afi`
        loggers;
      - adds one marked `StreamHandler(stream or sys.stderr)` with `JsonFormatter` to the root;
      - sets the root level to WARNING and `afi`, `app`, `kernel` and `modules` to `level`;
      - for `service in {"api", "voice"}`, sets `logging.getLogger("uvicorn.access").disabled = True`.
      It is idempotent.
    - `get_logger(name)` keeps its signature. If no marked handler exists on the root or the `afi`
      logger, it attaches a marked JSON handler to `afi` at INFO, as the old one did. It returns
      `logging.getLogger("afi").getChild(name)`.
    - `timed(name, logger=None)` keeps its signature and behaviour.
  - `__init__.py`: a docstring stating the privacy rules (G2, G3, G4) in three lines. It re-exports
    `get_logger`, `timed`, `configure_logging`, `JsonFormatter`, `new_request_id`, `accept_request_id`,
    `current_request_id`, `request_scope`, `current_ids`, `capture`, `restored`, `clean_carrier` and
    `REQUEST_ID_PATTERN`. Existing `from kernel.telemetry import get_logger` imports keep working.
- **Tests:** every test restores logging state, by snapshotting and restoring the handlers and levels
  of root, `afi`, `app`, `kernel`, `modules` and `uvicorn.access` in a local fixture.
  - `test_telemetry_context.py`:
    - `test_request_id_boundaries`: 7 characters rejected; 8 and 64 kept; 65 rejected; space, `@`,
      `\r\n`, `é` and empty rejected; `None` gives a new 32-hex id.
    - `test_request_scope_resets`: nested scopes restore the outer id, and the id is `None` outside.
    - `test_capture_restore_round_trip_across_threads`: capture in one thread, restore in another, and
      the same request id and trace id are seen.
    - `test_restored_ignores_invalid_and_extra_entries`: a bad traceparent, an all-zero trace id, a
      non-str value, an unknown key and a 10 kB value each lead to a fresh request id and no parent.
    - `test_capture_never_carries_baggage`: baggage set in the context does not appear in the carrier.
  - `test_telemetry_logs.py`:
    - `test_json_line_has_only_allowlisted_keys`.
    - `test_exception_message_and_extra_never_written`: `logger.exception` with `ValueError(SENTINEL)`
      and `extra={"prompt": SENTINEL}`. The sentinel is absent from the line; `error_type == "ValueError"`
      and `stack` is non-empty.
    - `test_module_field_from_logger_name`: covers `modules.proc_or.service`, `afi.guards`,
      `afi.app.worker`, `app.api`, `kernel.events` and `sqlalchemy.engine`.
    - `test_request_and_trace_ids_in_line`: inside `request_scope("abcdefgh-1")` and an active span.
    - `test_root_stays_warning_and_third_party_info_is_dropped`: an `httpx` INFO record yields no line.
    - `test_access_logger_silenced_for_http_services`: for `api` and `voice`, `uvicorn.access` with a
      query-string sentinel yields no line; for `worker` it is untouched.
    - `test_get_logger_lazy_handler_is_single`: calling it twice and then `configure_logging` leaves
      exactly one marked handler.
    - `test_configure_logging_is_idempotent`.
  - The existing `kernel/tests/test_events_telemetry.py` stays green unchanged.
- **Done when:** `cd platform && python -m pytest kernel -q && lint-imports` is green.

### U7: Compose, environment example and documentation

- **Module:** repository root and `docs/`
- **Depends on:** none. It uses only the names fixed in this plan.
- **Files:** `docker-compose.yml`, `.env.example`, `docs/docker.md`, `docs/observability.md` (new),
  `platform/ops_tests/test_compose_observability.py` (new).
- **Change:**
  - `docker-compose.yml`, the `&platform-env` block: add
    - `AFI_LOG_LEVEL: ${AFI_LOG_LEVEL:-INFO}`
    - `AFI_TELEMETRY_TRACES: ${AFI_TELEMETRY_TRACES:-none}`
    - `AFI_TELEMETRY_METRICS: ${AFI_TELEMETRY_METRICS:-none}`
    - `OTEL_EXPORTER_OTLP_ENDPOINT: ${OTEL_EXPORTER_OTLP_ENDPOINT:-http://jaeger:4318}`
  - `docker-compose.yml`, a new `jaeger` service:
    - `image: jaegertracing/jaeger:2.1.0`
    - `profiles: [observability]`
    - `ports: ["127.0.0.1:${JAEGER_UI_PORT:-16686}:16686"]`, bound to loopback only
    - no volume and no dependency from any other service
    - it must pass every checker in `ops_tests/test_compose.py`: read them first, and add a
      `healthcheck` if `check_healthchecks` requires one for this kind of service.
  - `.env.example`: a French-commented block with the four variables, commented out at their defaults.
  - `docs/docker.md`: four rows in the Variables table, and one paragraph "Observabilité" pointing to
    the new page.
  - `docs/observability.md`, in French:
    - what is traced: contract spans, HTTP, tasks, events;
    - the privacy rules G2 to G4 in plain words;
    - how to follow a request: send `X-Request-ID`, read the `request_id` key in the logs, or set
      `AFI_TELEMETRY_TRACES=console`, or run
      `AFI_TELEMETRY_TRACES=otlp docker compose --profile observability up -d` and open
      `http://localhost:16686`;
    - the metric names and their attributes;
    - the #22 read surface (`recent_calls`, `module_stats`, per process) and the logger namespaces
      `modules.<m>` / `afi.<m>`;
    - the limits (per-process window, CLI and the livekit agent process not configured, no SQL or HTTP
      client spans).
- **Tests:** `ops_tests/test_compose_observability.py`:
  - `test_observability_is_opt_in`: the `jaeger` service has `profiles == ["observability"]`, and the
    platform env default for `AFI_TELEMETRY_TRACES` and `AFI_TELEMETRY_METRICS` is `none`.
  - `test_jaeger_ui_bound_to_loopback`.
  - `test_no_service_depends_on_jaeger`.
  - It reuses `load_compose` / `services` from `ops_tests/test_compose.py`.
- **Done when:** `cd platform && python -m pytest ops_tests -q` is green. That includes the existing
  compose checkers and `test_watch_env_example.py`.

### U2: Providers, settings, span and metric helpers, test helper

- **Module:** `platform/kernel/telemetry`, `platform/kernel/config.py`, `platform/conftest.py`
- **Depends on:** U0 (SDK installed), U1 (package and context)
- **Files:** `platform/kernel/telemetry/tracing.py` (new), `platform/kernel/telemetry/testing.py` (new),
  `platform/kernel/telemetry/__init__.py` (add re-exports), `platform/kernel/config.py`,
  `platform/conftest.py`, `platform/kernel/tests/test_telemetry_config.py` (new).
- **Change:**
  - `kernel/config.py` `Settings`: add three fields.
    - `log_level: Literal["DEBUG","INFO","WARNING","ERROR"] = Field("INFO", validation_alias="AFI_LOG_LEVEL")`
    - `telemetry_traces: Literal["none","console","otlp"] = Field("none", validation_alias="AFI_TELEMETRY_TRACES")`
    - `telemetry_metrics: Literal["none","console","otlp"] = Field("none", validation_alias="AFI_TELEMETRY_METRICS")`
  - `tracing.py`:
    - `configure_telemetry(service: str, *, settings=None, span_exporter=None, metric_reader=None) -> None`.
      `service` must match `^[a-z][a-z0-9-]{0,31}$`, otherwise it raises `ValueError`. It:
      - builds a new `TracerProvider` with `Resource({"service.name": f"afi-{service}", "service.namespace": "afi", "service.version": <package version or "0">})`;
      - adds a processor for `span_exporter` if one is given (a `SimpleSpanProcessor`, for tests).
        Otherwise it adds `BatchSpanProcessor(OTLPSpanExporter())` for `otlp` and
        `BatchSpanProcessor(ConsoleSpanExporter())` for `console`, with the exporters imported lazily
        inside the branch;
      - uses `ParentBased(ALWAYS_ON)` when any processor exists, else `ParentBased(ALWAYS_OFF)`;
      - builds a `MeterProvider` with `metric_reader`, or a `PeriodicExportingMetricReader` over
        `OTLPMetricExporter()` or `ConsoleMetricExporter()` at 60 s, or no reader for `none`;
      - creates the six instruments of the Approach, with explicit bucket boundaries through a `View`;
      - calls `configure_logging(service, level=settings.log_level)`;
      - shuts down any previous kernel providers (flush timeout 2 s);
      - registers `shutdown_telemetry` with `atexit` once;
      - never calls `trace.set_tracer_provider`, `metrics.set_meter_provider` or
        `_logs.set_logger_provider`.

      Before any configure call, the module holds a default `TracerProvider` with no processor and
      `ALWAYS_OFF`, and a `MeterProvider` with no reader. A traced call in a unit test therefore mints
      ids and records nothing.
    - `shutdown_telemetry(timeout_s: float = 5.0) -> None` flushes and shuts down. Every exception is
      swallowed.
    - `operation_span(name: str, *, kind: SpanKind, attributes: Mapping[str, str | int])` is a context
      manager yielding a small handle with `set(key, value)`.
      - It filters attributes and later `set` calls against `SPAN_ATTRIBUTE_ALLOWLIST`, the union of
        the G2 table, and drops other keys silently.
      - It starts the span with `record_exception=False, set_status_on_exception=False` and makes it
        current.
      - On exit it sets `afi.outcome`: `ok`; `error` for an `Exception`; `cancelled` for any other
        `BaseException`.
      - On an error it sets `error.type = type(exc).__qualname__` and `Status(StatusCode.ERROR)` with no
        description, then re-raises the same exception.
      - All of its own telemetry calls are wrapped so that a failure inside telemetry never escapes.
    - `record_measure(family: Literal["contract","http","task"], duration_ms: float, attributes: Mapping[str, str | int]) -> None`
      adds to the family's counter and histogram. It keeps only the family's allowlisted keys (see the
      metrics table) and bounds each value as described in the Approach. It never raises.
    - `bounded_name(value: str) -> str` returns the value if it matches `^[a-z_][a-z0-9_]{0,63}$`, else
      `"invalid"`.
    - `bounded_method(value: str) -> str` returns one of the nine standard methods or `"_OTHER"`.
  - `testing.py`:
    - `captured_telemetry()` is a context manager. It calls `configure_telemetry("test", span_exporter=InMemorySpanExporter(), metric_reader=InMemoryMetricReader())`
      and yields an object with `.spans()` (finished spans), `.points()` (a list of
      `(instrument name, attributes dict, value)` flattened from the reader) and `.clear()`. On exit it
      restores the previous kernel providers and the logging state.
    - `preserved_logging()` snapshots and restores the handlers, level, `disabled` and `propagate` of
      root, `afi`, `app`, `kernel`, `modules`, `uvicorn.access`, `uvicorn.error` and `celery`.
    - `text_of_span(span) -> str` renders name, attributes, events, status description, links and
      resource into one string for sentinel checks.
  - `conftest.py`: one autouse fixture `_preserved_telemetry` that wraps each test in
    `preserved_logging()` and restores the kernel providers to the default (no exporter) afterwards. A
    test entering an app lifespan, which calls `configure_telemetry`, then cannot change logging for
    later tests in the shard.
  - `__init__.py`: re-export `configure_telemetry`, `shutdown_telemetry`, `operation_span`,
    `record_measure`, `bounded_name` and `bounded_method`. Testing helpers stay in
    `kernel.telemetry.testing` and are not re-exported.
- **Tests:** `test_telemetry_config.py`:
  - `test_defaults_attach_no_exporter`: with no telemetry env set, `configure_telemetry("api")` leaves
    the tracer provider with no span processor and an `ALWAYS_OFF` root sampler (a started root span
    has `is_recording() is False` but a valid trace id), and the meter provider with no reader. Read
    these from the state object `tracing.py` keeps; do not reach into SDK private attributes.
  - `test_invalid_setting_fails` with `AFI_TELEMETRY_TRACES=jaeger`.
  - `test_configure_never_sets_global_providers`: after configure, `trace.get_tracer_provider()` and
    `metrics.get_meter_provider()` are not the kernel's providers.
  - `test_operation_span_drops_unlisted_attributes`.
  - `test_operation_span_error_records_type_only`: a raised `ValueError(SENTINEL)`. The span has no
    events and an empty status description, `error.type == "ValueError"`, and the sentinel is absent
    from `text_of_span`.
  - `test_cancelled_outcome` with `KeyboardInterrupt`.
  - `test_record_measure_bounds_values`: `afi.module="Bad Name!"` becomes `invalid`; an unknown key is
    dropped; method `PROPFIND` becomes `_OTHER`.
  - `test_service_name_validation`: `"api"` is accepted; `"API"`, `""` and 33 characters are rejected.
  - `test_unreachable_otlp_endpoint_does_not_slow_calls` (G8): `AFI_TELEMETRY_TRACES=otlp`,
    `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:9` and `OTEL_EXPORTER_OTLP_TIMEOUT=1`. 500
    `operation_span` enter/exit pairs take under 2.0 s of wall time, and `shutdown_telemetry(timeout_s=2)`
    is not asserted on.
  - `test_resource_has_only_three_keys`.
  - `test_logs_carry_trace_id_of_current_span` with default settings (non-recording span).
- **Done when:** `cd platform && python -m pytest kernel -q && lint-imports` is green, and a full
  `python -m pytest -q -x --co` collects without import errors.

### U3: Contract wrapper and recent-calls store

- **Module:** `platform/kernel/telemetry`
- **Depends on:** U2
- **Files:** `platform/kernel/telemetry/contracts.py` (new), `platform/kernel/telemetry/recent.py` (new),
  `platform/kernel/telemetry/__init__.py` (add re-exports),
  `platform/kernel/tests/test_telemetry_contracts.py` (new), `platform/kernel/tests/test_telemetry_recent.py` (new).
- **Change:**
  - `recent.py`:
    - `WINDOW = 200`.
    - `class ContractCall(BaseModel)`, frozen, with `module: str`, `operation: str`,
      `outcome: Literal["ok","error","cancelled"]`, `error_type: str | None`, `duration_ms: float`,
      `ended_at: datetime` (UTC), `request_id: str | None` and `trace_id: str | None`.
    - `class ModuleStats(BaseModel)` with `module`, `calls: int` (in window), `errors: int`,
      `p95_ms: float | None` and `window: int = WINDOW`.
    - `record_call(call)` appends to a per-module `deque(maxlen=WINDOW)` under a `threading.Lock`.
    - `recent_calls(module: str | None = None, limit: int = 50) -> list[ContractCall]` returns newest
      first; `limit` is clamped to 1..WINDOW, and with no module it merges across modules by `ended_at`.
    - `module_stats(module) -> ModuleStats` uses nearest-rank p95 (`sorted(d)[ceil(0.95*n)-1]`).
    - `traced_modules() -> list[str]` is sorted.
    - `clear_recent_calls()`.
  - `contracts.py`:
    - `trace_contract(module_name: str) -> None`. `module_name` must match `^modules\.([a-z_][a-z0-9_]*)\.contract$`,
      otherwise it raises `ValueError`. Let `m` be the captured group and `pkg = "modules." + m`.
    - For each `(attr, obj)` in `vars(sys.modules[module_name]).items()`, wrap when all of these hold:
      - `attr` does not start with `_`;
      - `inspect.isfunction(obj)`;
      - `obj.__module__ == pkg` or `obj.__module__.startswith(pkg + ".")`. This is an exact segment
        match, so `proc_legal` never captures `proc_legal_assistant`;
      - the object is not already marked `__afi_traced__`.
      Then `setattr` the wrapper on the module.
    - Each wrapper uses `functools.wraps(obj)` and sets `__afi_traced__ = True` and
      `__afi_span__ = f"{m}.{attr}"`. It does this:
      - starts `perf_counter_ns`;
      - enters `operation_span(f"{m}.{attr}", kind=INTERNAL, attributes={"afi.module": m, "afi.operation": attr})`;
      - calls the function;
      - on exit calls `record_measure("contract", ...)` and `recent.record_call(...)`, inside a
        `try/except Exception: pass`.
    - Shapes:
      - `inspect.iscoroutinefunction(obj)` gives an `async def` wrapper that awaits inside the span.
      - `inspect.isgeneratorfunction(getattr(obj, "__wrapped__", None))`, which is how `@contextmanager`
        functions look, gives a wrapper returning a `contextlib.contextmanager` whose span covers
        `__enter__` to `__exit__`.
      - For a sync function, if the result `inspect.isgenerator(result)`, the span is not ended at
        return. The wrapper returns a generator that does `with trace.use_span(span, end_on_exit=False): item = next(inner)`
        per step, forwards `close()`, and ends the span and records once:
        - `ok` on `StopIteration` or on `GeneratorExit` (the consumer stopped);
        - `error` with the type on an exception from the inner generator, re-raised unchanged.
        Implement this with `tracer.start_span` plus manual end, not `operation_span`, while applying
        the same allowlist and outcome rules through a shared private helper.
      - Every other result type is returned as is.
    - The same exception object always propagates with its traceback.
  - `__init__.py`: re-export `trace_contract`, `ContractCall`, `ModuleStats`, `recent_calls`,
    `module_stats`, `traced_modules`, `clear_recent_calls` and `WINDOW`.
- **Tests:** each test builds throw-away modules registered in `sys.modules` under names like
  `modules.fake_mod.contract` and `modules.fake_mod.service`, with plain functions, an `async def`, a
  `@contextmanager`, a generator-returning function, a class, a private `_helper`, a kernel re-export and
  a function from `modules.fake_mod_assistant.service`. Clean them up after.
  - `test_telemetry_contracts.py`:
    - `test_wraps_only_own_public_functions`: classes, `_helper`, the kernel function and the
      `fake_mod_assistant` function are untouched.
    - `test_span_name_and_parenting`: an outer contract calling an inner one gives a child span.
    - `test_async_wrapper_stays_coroutine_function`: also asserts
      `inspect.signature(wrapper) == inspect.signature(original)`.
    - `test_contextmanager_span_covers_with_body`: a span opened inside the body is a child.
    - `test_generator_span_covers_iteration`: the span's end time is after the last `next`, an
      exception raised mid-iteration gives `error`, and an early `close()` gives `ok`.
    - `test_span_carries_no_argument_result_or_exception_text`: the sentinel appears in args, kwargs,
      return value and exception message, and is absent from every span through `text_of_span`.
    - `test_same_exception_object_reraised`.
    - `test_recorder_failure_does_not_change_result`: monkeypatch `recent.record_call` and
      `record_measure` to raise; the value is still returned.
    - `test_metric_attributes_are_bounded`: the point attribute keys are exactly `{afi.module, afi.operation, afi.outcome}`.
    - `test_double_trace_is_noop`.
    - `test_rejects_non_contract_module_name`.
    - `test_monkeypatch_on_contract_attribute_still_wins`.
    - `test_overhead_is_small`: 2000 calls of a traced no-op inside `captured_telemetry()` average
      under 0.5 ms each. Expect about 0.02 ms.
  - `test_telemetry_recent.py`:
    - `test_p95_empty_is_none`.
    - `test_p95_single_call`.
    - `test_p95_twenty_calls_is_nineteenth` (durations 1..20 give 19).
    - `test_p95_hundred_calls` (1..100 gives 95).
    - `test_window_evicts_oldest_at_201`.
    - `test_errors_counted_in_window`.
    - `test_recent_calls_newest_first_and_limit_clamped` (limits 0, 1, 200 and 500).
    - `test_records_hold_request_and_trace_id`.
    - `test_record_holds_no_argument_text`.
    - `test_thread_safety_smoke`: 8 threads × 100 calls give a window of exactly 200 and no exception.
- **Done when:** `cd platform && python -m pytest kernel -q && lint-imports` is green.

### U4: Event bus carries the trace

- **Module:** `platform/kernel` (events)
- **Depends on:** U2 (`operation_span`, carrier helpers)
- **Files:** `platform/kernel/events.py`, `platform/kernel/tests/test_events_trace.py` (new).
- **Change:**
  - `Event` gains a last field `trace: Mapping[str, str] = field(default_factory=dict, compare=False, repr=False)`.
  - `EventBus.publish`: if `event.trace` is empty, `event = dataclasses.replace(event, trace=capture())`
    before encoding and dispatching.
  - `encode_event` adds `"trace": dict(event.trace)` only when it is non-empty. `v` stays 1.
  - `decode_event` reads the optional `"trace"` through `clean_carrier` (never raises for it) and passes
    it to `Event`.
  - `EventBus.deliver` wraps the existing loop in `with restored(event.trace): with operation_span("event deliver", kind=CONSUMER, attributes={"afi.event": bounded_event(event.name)}) as span:`.
    `bounded_event` keeps the name if it matches `^[a-z][a-z0-9_.]{0,63}$`, otherwise it uses `invalid`.
    When `failed > 0`, set `afi.outcome` to `error` through the handle; a failed handler never raises
    out of `deliver`. The existing log line is unchanged.
- **Tests:** `test_events_trace.py`:
  - `test_envelope_unchanged_outside_any_request`: the encoded keys are exactly the six of today.
  - `test_publish_inside_request_carries_trace`: in memory mode, the handler sees the publisher's
    request id and trace id.
  - `test_encode_decode_round_trip_keeps_carrier`.
  - `test_malformed_trace_is_dropped_not_rejected` (G10): a non-dict, an extra key, a bad traceparent,
    a 10 kB value and a CR/LF value each give an event decoded with `trace == {}` and no
    `EventDecodeError`.
  - `test_deliver_from_another_thread_restores_request_id`: this simulates the Redis consumer thread.
  - `test_deliver_span_marks_error_when_a_handler_fails`.
  - `test_event_equality_ignores_trace`.
  - The existing `kernel/tests/test_events_codec.py`, `test_events_redis*.py`, `app/tests/test_bus.py`,
    `test_entry_point_events.py` and `test_worker_events.py` must stay green unchanged. If one asserts
    the exact envelope keys of an event published inside a request scope, report it rather than
    editing it.
- **Done when:** `cd platform && python -m pytest kernel app/tests/test_bus.py app/tests/test_entry_point_events.py app/tests/test_worker_events.py -q`
  is green. Redis-marked tests run when CI's Redis is up.

### U5: HTTP middleware on the api and voice apps

- **Module:** `platform/kernel/telemetry`, `platform/app`
- **Depends on:** U2
- **Files:** `platform/kernel/telemetry/asgi.py` (new), `platform/app/api.py`, `platform/app/voice.py`,
  `platform/kernel/tests/test_telemetry_asgi.py` (new), `platform/app/tests/test_request_telemetry.py` (new).
- **Change:**
  - `asgi.py`: `class TelemetryMiddleware` as pure ASGI (`__init__(self, app, *, service: str)`,
    `async __call__(scope, receive, send)`). Non-`http` scopes are passed through untouched. For `http`
    it does the following:
    - reads `x-request-id` and `traceparent` from `scope["headers"]` (latin-1);
    - builds a carrier from those two values and enters `restored(...)`, which applies the G5
      acceptance rule;
    - opens `operation_span(f"HTTP {method}", kind=SERVER, attributes={"http.request.method": bounded_method(method), "afi.request_id": current_request_id()})`;
    - wraps `send` to add `(b"x-request-id", id)` to `http.response.start` headers and to record the
      status;
    - after the app returns or raises, reads `scope.get("route")`. When it has a `.path`, the route is
      that template and the span is renamed `HTTP {method} {template}`; otherwise the route is
      `unmatched`;
    - sets `http.route` and `http.response.status_code` (500 if the app raised before sending);
    - calls `record_measure("http", ...)`;
    - writes one line on `get_logger("http")`, at INFO (DEBUG when the template is `/health`, `/ready`,
      `/health/{module}` or `/`), with exactly
      `"request method=%s route=%s status=%d duration_ms=%.1f"`. It never logs the path, the query or
      a header.
    - re-raises the app's exception unchanged.
  - `app/api.py`:
    - pass `telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False, "auto_configure": False}`
      to `FastAPI(...)`;
    - `app.add_middleware(TelemetryMiddleware, service="api")`;
    - make `configure_telemetry("api")` the first statement of `lifespan`.
  - `app/voice.py`: the same, with `service="voice"`.
- **Tests:**
  - `kernel/tests/test_telemetry_asgi.py`, on a minimal FastAPI app built in the test with a route
    `/items/{item_id}`, a route raising `ValueError(SENTINEL)` and a `/health` route, inside
    `captured_telemetry()`:
    - `test_response_echoes_request_id`: a valid header is echoed; an invalid one (65 characters) is
      replaced by a 32-hex id.
    - `test_incoming_traceparent_becomes_parent`.
    - `test_server_span_has_no_path_query_or_header_text`: `GET /items/SENTINEL?q=SENTINEL` with header
      `x-custom: SENTINEL` and cookie `SENTINEL`. The sentinel is absent from spans, metric points and
      the formatted log lines; `http.route == "/items/{item_id}"`.
    - `test_unmatched_route_label`: a 404 path gives `unmatched`.
    - `test_http_metric_attributes_are_bounded`: method `PROPFIND` gives `_OTHER`.
    - `test_app_exception_gives_500_and_error_type`.
    - `test_health_access_line_is_debug`.
    - `test_non_http_scope_passes_through`.
  - `app/tests/test_request_telemetry.py`:
    - `test_api_and_voice_have_middleware_and_native_telemetry_off`.
    - `test_fastapi_native_telemetry_records_nothing` (G6). In a `subprocess.run([sys.executable, "-c", ...], timeout=60)`
      with `cwd=platform`: set a global SDK `TracerProvider` with an in-memory exporter and
      `FASTAPI_OTEL_AUTO_CONFIGURE=true`, call `/health` on `app.voice:app` through `TestClient` without
      a lifespan, and print the number of finished spans from the global exporter. Assert `0`.
    - `test_request_id_on_real_api_route`: `signed_in_client(app, monkeypatch, ["procurement_officer"])`,
      `GET /tenders/106/risk` with `X-Request-ID: abcdefgh-19`; the response header is equal.
- **Done when:** `cd platform && python -m pytest kernel app/tests/test_request_telemetry.py app/tests/test_api.py app/tests/test_access.py -q && lint-imports`
  is green.

### U6: Worker: logging, providers and task spans

- **Module:** `platform/app`
- **Depends on:** U2
- **Files:** `platform/app/worker.py`, `platform/app/tests/test_worker_telemetry.py` (new).
- **Change:** in `app/worker.py`:
  - `@setup_logging.connect` → `configure_logging("worker", level=get_settings().log_level)`. Connecting
    any receiver stops Celery configuring the root logger.
  - `@worker_init.connect` (a new receiver; the bus one is unchanged) and `@worker_process_init.connect`
    → `configure_telemetry("worker")`.
  - `@before_task_publish.connect(headers=None, **_)` → `headers.update(capture())` when `headers` is
    a dict.
  - `@task_prerun.connect(task_id, task, **_)`:
    - read `afi_request_id` and `traceparent` from `task.request` (Celery exposes custom headers as
      request attributes; fall back to `getattr(task.request, "headers", None) or {}`);
    - enter `restored(...)` and `operation_span(f"task {bounded task name}", kind=CONSUMER, attributes={"afi.task": name, "afi.request_id": current_request_id()})`
      through an `ExitStack`;
    - store the stack and `perf_counter_ns` in a module dict keyed by `task_id`.
  - `@task_postrun.connect(task_id, state, **_)`: pop the entry; if `state` is not `SUCCESS`, set
    outcome `error`; close the stack; `record_measure("task", ...)`.
  - The task name is bounded to the names registered on `celery.tasks` that do not start with `celery.`,
    otherwise `unregistered`.
  - Every receiver body is wrapped so that it can never fail a task.
- **Tests:** `app/tests/test_worker_telemetry.py`, with no broker. Call the receivers directly, or run
  `ping.apply()` (eager, local) inside `captured_telemetry()`.
  - `test_task_run_has_span_and_request_id`: one span `task platform.ping` and a 32-hex
    `afi.request_id`.
  - `test_publish_headers_carry_request_and_trace`: call the `before_task_publish` receiver inside
    `request_scope("abcdefgh-19")` with a headers dict.
  - `test_prerun_restores_carried_ids`.
  - `test_failed_task_outcome_error`: a throw-away task raising `ValueError(SENTINEL)`; the sentinel is
    absent from spans.
  - `test_unknown_task_name_bounded`.
  - `test_setup_logging_receiver_installs_json_handler`.
  - `test_task_metric_attributes_are_bounded`.
- **Done when:** `cd platform && python -m pytest app/tests/test_worker_telemetry.py app/tests/test_worker_events.py -q && lint-imports`
  is green.

### U10: Agent isolation keeps the AFI carrier

- **Module:** `platform/modules/agent`
- **Depends on:** U1 (`capture`, `restored`)
- **Files:** `platform/modules/agent/isolation.py`, `platform/modules/agent/tests/test_isolation_telemetry.py` (new).
- **Change:** `run_isolated(fn, *args, **kwargs)` does
  `carrier = capture()` and then `return contextvars.Context().run(_call_with_carrier, carrier, fn, args, kwargs)`,
  where `_call_with_carrier` enters `restored(carrier)` and calls `fn`. Update the docstring: fresh
  empty context, plus the AFI telemetry carrier (request id and traceparent, ids only). No other
  context variable is inherited. `ports.py` is unchanged, because `InferenceModels` already captures
  the caller's context at `modules/agent/service.py:13`.
- **Tests:** `test_isolation_telemetry.py`:
  - `test_request_id_and_trace_reach_graph_nodes`: inside `request_scope` and an open span,
    `run_isolated(fn)` sees the same request id and trace id.
  - `test_foreign_contextvar_still_invisible`: a test-local `ContextVar` set outside is unset inside.
    This is the existing guarantee.
  - `test_no_carrier_outside_request`: the request id inside is a fresh one or `None`, per `restored`'s
    rule. Assert it is never the outer foreign value.
  - All of `modules/agent/tests` stay green unchanged. If `test_isolation.py` asserts a completely empty
    context (`len(copy_context()) == 0`), stop and report rather than weakening it.
- **Done when:** `cd platform && python -m pytest modules/agent -q && lint-imports` is green.

### U8a: Trace the shared modules' contracts

- **Module:** `platform/modules/{agent,audit,grounding,guards,identity,inference,insights,language,ocr,retrieval,voice}`
- **Depends on:** U3
- **Files:** the 11 `platform/modules/<m>/contract.py` files for the modules listed. These are
  mechanical one-line edits; no other file may change.
- **Change:** append, as the last two statements of each file, `from kernel.telemetry import trace_contract`
  and `trace_contract(__name__)`. They come after every definition and re-export, with
  `# noqa: E402` on the import if a linter flags it. Do not reorder anything else.
- **Tests:** none new. Run the existing suites. Watch especially:
  - `modules/voice/tests` (async `run_room` and `livekit_entrypoint`);
  - `modules/insights` and `app/tests/test_insights_wiring.py` (`capture_store`);
  - `modules/inference/tests` (`stream` and `test_guards_wiring.py` time bounds);
  - `modules/identity/tests` (`current_user` as a FastAPI dependency, `monkeypatch.setattr(contract, ...)`);
  - `modules/language/tests` (timing bounds);
  - `modules/guards/tests/test_contract.py:253` (`__all__` iteration).
  A failure that needs more than the one line means the wrapper (U3) is wrong. Report it; do not patch
  the module.
- **Done when:** `cd platform && python -m pytest modules/agent modules/audit modules/grounding modules/guards modules/identity modules/inference modules/insights modules/language modules/ocr modules/retrieval modules/voice app/tests/test_insights_wiring.py app/tests/test_voice_agent.py -q`
  is green.

### U8b: Trace the Rassed modules' contracts

- **Module:** `platform/modules/{proc_assistant,proc_contracts,proc_conversation,proc_drafts,proc_execution,proc_importers,proc_legal,proc_legal_assistant,proc_or,proc_rules,proc_watch}`
- **Depends on:** U3
- **Files:** the 11 `contract.py` files of those modules.
- **Change:** the same two final lines as U8a.
- **Tests:** existing suites, plus `app/tests/test_api.py`, `app/tests/test_api_or_v2.py` and the
  `app/tests/test_briefing_*.py` files, which monkeypatch `or_contract.tender_risk`.
- **Done when:** `cd platform && python -m pytest modules/proc_assistant modules/proc_contracts modules/proc_conversation modules/proc_drafts modules/proc_execution modules/proc_importers modules/proc_legal modules/proc_legal_assistant modules/proc_or modules/proc_rules modules/proc_watch app/tests -q`
  is green.

### U8c: Trace the Dalila modules' contracts

- **Module:** `platform/modules/{dalila_activities,dalila_data,dalila_ontology,dalila_semantic,dalila_sources,dalila_tools}`
- **Depends on:** U3
- **Files:** the 6 `contract.py` files of those modules.
- **Change:** the same two final lines as U8a.
- **Tests:** existing suites. `dalila_dump`-marked tests skip without the dump, as today.
- **Done when:** `cd platform && python -m pytest modules/dalila_activities modules/dalila_data modules/dalila_ontology modules/dalila_semantic modules/dalila_sources modules/dalila_tools -q`
  is green.

### U9: Coverage guard and end-to-end trace

- **Module:** `platform/app/tests`
- **Depends on:** U4, U5, U8a, U8b, U8c, U10
- **Files:** `platform/app/tests/test_contract_tracing.py` (new),
  `platform/app/tests/test_request_trace_end_to_end.py` (new).
- **Change:** tests only.
- **Tests:**
  - `test_contract_tracing.py::test_every_contract_function_is_traced` (G1) globs
    `platform/modules/*/contract.py`, imports each `modules.<m>.contract` and asserts:
    - every public `inspect.isfunction` attribute whose `__module__` is in the package has
      `__afi_traced__` and `__afi_span__ == f"{m}.{attr}"`;
    - at least one function per contract is traced, which catches a missing line in a module with
      functions;
    - the number of contract files found equals the number of directories under `modules/` that hold
      a `contract.py`, which is 28 today. Do not hard-code 28; compare the two counts.
  - `test_contract_tracing.py::test_trace_line_is_last_statement` parses each `contract.py` with `ast`
    and asserts the last statement is `trace_contract(__name__)`.
  - `test_request_trace_end_to_end.py`, inside `captured_telemetry()` and with the memory bus:
    - `test_one_request_one_trace_across_modules` (G13): `signed_in_client(app, monkeypatch, ["procurement_officer"])`,
      then `GET /tenders/106/risk` with `X-Request-ID: e2e-request-0001`. Assert:
      - the response header is equal;
      - there is exactly one SERVER span, `HTTP GET /tenders/{n}/risk`;
      - a `proc_or.tender_risk` span is its child;
      - at least one `proc_contracts.list_tenders` or `proc_contracts.list_plan` span descends from it;
      - all of them share one trace id;
      - the formatted `afi.http` access line, captured with a `JsonFormatter` handler, has
        `request_id == "e2e-request-0001"` and that trace id;
      - `recent_calls("proc_or")[0]` has the same request id and trace id.
    - `test_event_published_in_request_keeps_trace`: inside the same kind of request (or a
      `request_scope` with an open server span), publish an `Event` on a fresh `EventBus` and deliver
      it through `encode_event`/`decode_event`, then `deliver` from another thread. The handler sees
      the same request id and trace id.
    - `test_end_to_end_privacy`: `GET /or/backtest?as_of=SENTINEL...` (or any query route), plus an
      `X-Request-ID` holding the sentinel. The sentinel is absent from all spans, all metric points and
      all formatted log lines.
- **Done when:** `cd platform && python -m pytest -q && lint-imports` is green over the whole suite.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U0, U1, U7 | No dependency. Disjoint files: `pyproject.toml`; the new `kernel/telemetry/` package with its two tests; compose, env example, docs and one ops test. |
| (env) | none | The dispatching session reinstalls the venv (`pip install -e ".[dev]"`) to pick up U0's packages. |
| 2 | U2 | Needs U0's SDK and U1's package. Alone, because it edits `kernel/telemetry/__init__.py`, `kernel/config.py` and `conftest.py`. |
| 3 | U3, U4, U5, U6, U10 | All need only U1 and U2. Only U3 touches `kernel/telemetry/__init__.py`. U5's middleware lives in its own `asgi.py`, imported directly by the apps. U4 owns `kernel/events.py`, U6 `app/worker.py`, U10 `modules/agent/isolation.py`. Test files are distinct. |
| 4 | U8a, U8b, U8c | Need U3's `trace_contract`. Disjoint sets of `contract.py` files. |
| 5 | U9 | Needs U4, U5, U8a, U8b, U8c and U10. |

## Test strategy

The three points of truth line up like this:

- The Approach states each guarantee as a rule (G1 to G13).
- Each rule names a test that asserts behaviour, not implementation shape: sentinel absence across
  every exported field, attribute key sets, header values, parent links and window arithmetic.
- The code is checked against those tests.

Sentinel tests follow the house pattern:

- assert the captured telemetry is not empty before asserting absence;
- put the sentinel in arguments, return values, exception messages, path segments, query strings,
  headers and cookies;
- inspect everything a span carries through `text_of_span` (name, attributes, events, status, links
  and resource), plus every metric point and every formatted JSON line.

No test needs a collector or the network. Exporters default to `none`, tests use the SDK's
`InMemorySpanExporter` and `InMemoryMetricReader`, and the single OTLP test targets a closed loopback
port. No test skips: the SDK is a declared dependency, so there is no `importorskip`.

Timing bounds have headroom. G8 allows 2 s for 500 span pairs (expected well under 0.1 s), and the
overhead test allows 0.5 ms per call (expected about 0.02 ms).

The global-provider check (G6) runs in a subprocess, because OTel allows one global provider per
process.

Commands, from `platform/`: `lint-imports`, `python -m pytest -q`, and `python -m pytest ops_tests -q`
for compose. CI runs the same suite in 4 shards. New test files need no entry in
`scripts/test_durations.json`.

No test here needs AFI's data files. The end-to-end test uses the synthetic tenders that `conftest.py`
already writes (`RASSED_TENDER_SOURCE=json`).

Not covered automatically: viewing a trace in Jaeger, and the `otlp` path against a real collector.
Both are manual, under Verification.

## Edge cases

- **First run, no configure:**
  - spans are non-recording but carry valid ids, so logs still correlate;
  - `get_logger` attaches its JSON handler lazily;
  - metrics have no reader (a no-op).
- **Duplicate handlers:** `get_logger` first, `configure_logging` later, or `configure_telemetry` called
  twice by `worker_init` and then `worker_process_init`. Marked-handler replacement leaves exactly one
  handler; previous providers are shut down.
- **Request id input:** exactly 8 and 64 characters are kept; 7 and 65 are replaced. An empty header,
  a repeated header (use the first), CR/LF and non-ASCII are replaced.
- **`traceparent`:** version other than `00`, uppercase hex, all-zero ids and the wrong length are
  ignored.
- **Window edges:** the window at exactly 200 and at 201 calls. p95 with 0, 1, 20 and 100 calls.
  `recent_calls` limits 0, 1, 200 and 500.
- **Outcomes:** `KeyboardInterrupt` and `asyncio.CancelledError` are `cancelled`, not `error`. A
  `GeneratorExit` from an early `close()` on a traced stream is `ok`.
- **Event bus:** an event published outside any request envelopes exactly as today. A carrier holding
  only a request id (no span) still restores the request id. A carrier from an older publisher (no
  `trace` key) decodes as today.
- **Unmatched routes and errors:** a 404 is labelled `unmatched`, never the raw path. An app exception
  before `http.response.start` gives status 500, and the exception still propagates to Starlette's
  `ServerErrorMiddleware`. That 500 response is built outside our middleware, so it carries no
  `x-request-id`; this is documented.
- **Contracts:** a contract whose only functions are re-exports (`grounding`, `proc_rules`) is still
  traced, because their `__module__` is in the package. Kernel re-exports (`inference/contract.py:25`)
  are not. `proc_legal` never captures `proc_legal_assistant`.
- **Monkeypatching:** `monkeypatch.setattr(contract, "f", fake)` replaces the wrapper. Calls through
  the module attribute reach the fake, and the fake is untraced, which is fine for tests.

## Project rules

- **Numbers from code.** Not touched. No deadline, penalty, threshold or score changes. Durations and
  p95 are computed in code.
- **Humans decide.** Not touched. Telemetry observes and never triggers an action.
- **Data protection.** This change is mostly about this rule.
  - Spans, logs and metric labels carry only allowlisted, bounded, non-textual values (G2 to G4).
  - Exception messages, arguments, results, paths, query strings, headers and cookies never leave
    the process through telemetry.
  - Exporters are off by default and only ever export to an endpoint the operator sets. Nothing is
    sent to any model.
  - The uvicorn raw access log, which today prints query strings, is silenced (G12).
  - FastAPI's native telemetry, which would record raw paths, queries and bodies, is switched off (G6).
  - The meter and egress log of `inference` and `guards` are untouched.
- **Model calls through `inference`.** Not touched. `inference` contract calls get a span like any
  other contract, with no task text.
- **No cross-module import outside `contract.py`.** The only new imports are:
  - `kernel.telemetry` from each `contract.py`, from `modules/agent/isolation.py`, and from `app/*`
    (all allowed);
  - `kernel.telemetry` imports `opentelemetry` and `starlette`, which are external and not linted.
  `kernel` still imports no module and no `app` (import-linter contract 2, `pyproject.toml:98`). The
  coverage guard lives in `app/tests`, which may import modules.
- **Secrets.** No key in the repository. `OTEL_EXPORTER_OTLP_HEADERS`, which may hold a token, is read
  only by the exporter from the environment and never logged.
- **Languages.** No user-facing text. The doc is in French, code in English.
- **Citations.** Not touched.

## Interaction surface

- **`kernel.telemetry` importers:** `get_logger` and `timed` keep their signatures. Importers are
  `kernel/events.py:30`, `kernel/events_redis.py:20`, `app/bus.py:22`, `app/worker.py:16`,
  `modules/guards/service.py:17`, `modules/agent/graph.py:15`,
  `modules/inference/adapters/openai_compat.py:34` and the voice adapters. Their output changes from
  plain text to JSON lines, and nothing parses the old format (grep, above).
- **Every contract function:** about 240 functions are now wrappers.
  - Callers are unaffected: values, exceptions, signatures (`functools.wraps`), coroutine-ness and
    context-manager behaviour are preserved.
  - The FastAPI dependency `identity.current_user` (`modules/proc_contracts/adapters/http.py:49,82,121,161`,
    `modules/proc_conversation/adapters/http.py:14`, `modules/proc_legal_assistant/adapters/http.py:14`)
    keeps its signature through `__wrapped__`.
  - livekit's `entrypoint_fnc=voice.livekit_entrypoint` (`app/voice_agent.py:39`) stays a coroutine
    function.
  - About 129 test monkeypatches of contract attributes keep working.
- **Hot paths that gain a span per call:**
  - `j120_milestones` per tender row in the importer (`modules/proc_importers/adapters/tracking_xlsx.py:167,279`);
  - `rules.*` per lot in the alert builder (`modules/proc_contracts/service.py:497-511`);
  - `guards.redact_personal_data` per text piece in Dalila indexing (`modules/dalila_sources/indexing.py:126,141,160`).

  With exporters off this costs a non-recording span, a no-op metric and a deque append, a few
  microseconds each. With `otlp` on, the batch queue drops beyond its bound rather than blocking.
- **Event envelope:** `kernel/events.py` gains an optional key. Consumers are the api, voice and worker
  groups (`app/bus.py`). A consumer running the old code ignores the key (`decode_event` reads only
  known keys, per the explorer's read of `:76-108`), so a rolling deploy is safe.
- **Entry points:** the `api` and `voice` lifespans call `configure_telemetry` first. The worker gains
  six signal receivers next to its three existing ones. `app/healthcheck.py:110`'s `send_task` gains
  trace headers.
- **Tests:** a new autouse fixture in `conftest.py` restores logging and the telemetry providers after
  every test. `app/tests/test_entry_point_events.py`, which enters the api and voice lifespans, now also
  configures telemetry, and the fixture undoes it.
- **Schema:** none. No table, no migration.
- **Roles:** none. No new route; `x-request-id` is a response header on every route.
- **Events and jobs:** covered above (U4, U6).
- **Screens:** none. #22 builds the admin page on `recent_calls` and `module_stats`.
- **Docker:** a `jaeger` service under a non-default profile, and four env defaults. `scripts/docker/smoke.sh`,
  the `images` CI job and the fresh-machine path start no new service. The image gains three pure
  Python packages: `opentelemetry-sdk`, the OTLP HTTP exporter and `opentelemetry-proto`, which
  depends on `protobuf`, already present.
- **Related issues:**
  - #20 (Langfuse) can read `current_ids()` to link a model call to the request's trace, and can point a
    second exporter at Langfuse later. Nothing here sends prompts anywhere.
  - #22 reads `recent_calls`, `module_stats` and `traced_modules`, and sets levels on the `modules.<m>`
    and `afi.<m>` loggers.
  - #23 is unaffected: costs stay in the inference meter.

## Risks and open questions

- No BLOCKING question.
- Non-blocking, U0: `opentelemetry-exporter-otlp-proto-http` 1.45.x must accept the installed
  `protobuf 6.33.6`. Expected, because the 1.4x series supports protobuf 6. If the reinstall after wave
  1 reports a conflict, the dispatching session stops before wave 2 and reports it. The fallback is to
  keep the API and SDK and move the exporter to an optional extra `otel`, with `otlp` failing clearly at
  startup when it is not installed.
- Non-blocking, U7: the tag `jaegertracing/jaeger:2.1.0` is assumed to exist and to default to an
  all-in-one memory store with OTLP on 4317/4318 and the UI on 16686. It is only pulled under the
  opt-in profile, so a wrong tag cannot break CI. The `images` job does not start it, and the
  dispatching session checks it when running `/dockerize-local` with the profile.
- Non-blocking, U10: if an existing agent test asserts a fully empty context, U10 stops and reports.
  The decision would then be whether the agent's isolation promise means "no foreign variable" (this
  plan's reading) or "no variable at all".
- Non-blocking, per-process window: the #22 surface is per process. The api process does not see the
  worker's calls. #22 owns any aggregation, for example a periodic snapshot through Redis.
- Non-blocking, log volume: `modules.*` INFO lines that went nowhere before now reach stderr in JSON.
  This is intended (it is the issue), but log volume rises. The existing sentinel tests already cover
  what those lines say.
- Open blocker issues: none. #2 (contracts rewrite) is closed.

## Verification

1. Quality gates, from `platform/`: `lint-imports`, `python -m pytest -q` (the whole suite, as CI does
   in 4 shards) and `python -m pytest ops_tests -q`.
2. Real path, no Docker: `AFI_TELEMETRY_TRACES=console uvicorn app.api:app --port 8000`. Sign in and
   `curl -H 'X-Request-ID: demo-request-01' https://.../tenders/<n>/risk`. Stdout then shows one trace:
   the server span, `proc_or.tender_risk`, and `proc_contracts.*` children with one trace id. Stderr
   shows JSON lines with `request_id: "demo-request-01"` and the same `trace_id`, and no line holds the
   query string.
3. With Docker: `AFI_TELEMETRY_TRACES=otlp docker compose --profile observability up -d`. Make the same
   request, then open `http://localhost:16686`, service `afi-api`, and find the trace by its
   `afi.request_id`. `scripts/docker/smoke.sh` without the profile behaves as before.
4. Regressions to watch after merge:
   - a JSON line containing a value (the sentinel tests guard this);
   - a span name not of the form `<module>.<function>`, `HTTP ...`, `task ...` or `event deliver`;
   - `uvicorn.access` lines reappearing;
   - contract call latency rising, visible in `module_stats` p95.

## Out of scope

- Langfuse and prompt-level tracing (#20).
- Admin pages, runtime log-level control and cross-process aggregation (#22).
- Concurrency limits and cost views (#23).
- OTLP log export, which stays stdout JSON.
- Auto-instrumentation of SQLAlchemy, Redis or httpx (SQL text and URLs carry values).
- Tracing WebSocket scopes.
- Configuring the CLI (`app/cli.py`) and the livekit agent process (`app/voice_agent.py`). They keep
  the lazy JSON handler from `get_logger` and get no exporter.
- Exemplars and sampling ratios.

## Design review

To be filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).
