# OpenTelemetry traces, logs and metrics per module

- **Issue:** #19 (kata `8asj`)
- **Status:** Draft, revised after audit round 1
- **Kind / product:** ops · platform
- **Modules touched:**
  - `platform/kernel/telemetry`, a new package replacing `kernel/telemetry.py`;
  - `platform/kernel/events.py` and `platform/kernel/config.py`;
  - `platform/app`: `__init__.py`, `api.py`, `voice.py` and `worker.py`;
  - `platform/conftest.py` and `platform/pyproject.toml`;
  - `platform/modules/agent/isolation.py` and `platform/modules/inference/protection.py`;
  - `docker-compose.yml`, `platform/ops_tests/test_compose.py`, `.env.example` and `docs/`.

  No `contract.py` is edited.
- **Plan item:** S2-01 Traces par module (`docs/PLAN.md:99`)
- **Date:** 2026-11-28
- **Base branch:** `origin/main` (head `49cfd8c`)
- **Worktree / branch:** `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-19-opentelemetry`, `issue-19-opentelemetry`
- **Unblocks:** #22, the per-module admin pages: last calls, errors, p95 latency and log level. This
  plan ships the read surface #22 needs; it does not plan #22.
- **Related, not planned here:** #20 (Langfuse) and #23 (concurrency and cost).

## Context

The platform is one modular monolith with three long-running entry points: the `api` and `voice`
FastAPI apps and the Celery `worker`. Its 28 modules talk only through `contract.py`.

Today a request leaves no trail:

- logs are plain text and carry no request id;
- half the modules log on `modules.*` loggers that have no handler of their own;
- no span or metric exists anywhere.

When a request crosses three modules and fails in the third, nobody can say which call it was, how
long each step took, or which log lines belong to it.

The issue asks for three things:

- a span named `module.operation` on every contract call;
- JSON logs carrying the module name and a request id;
- metrics tagged by module.

It is done when one request can be followed end to end across modules. Issue #22 is blocked on this
work, so #19 also ships the small in-process read surface #22 will display.

The hard part is privacy, not plumbing. Several modules already promise "no text in logs" and prove it
with sentinel tests. Telemetry must keep that promise everywhere:

- no prompt, reply, option, original value, personal data or key may reach a span attribute, a span
  name, a log line, a metric label or an exporter;
- metric labels and span names must stay bounded: no ids, no free text, no client-chosen strings;
- tests and CI must need no collector and no network.

## Current state

Evidence is from the worktree at `49cfd8c`. Paths are relative to `platform/` unless they start with
a repository folder.

### Logging and telemetry

- **The current module.** `kernel/telemetry.py:1` says "Logging and timing helpers shared by every
  module (OpenTelemetry can plug in here later)".
  - `get_logger(name)` (`:10-17`) attaches one plain-text `StreamHandler` to the `afi` logger at INFO
    and returns `afi.<name>`.
  - `timed()` (`:20-29`) has no call site.
  - The only test is `kernel/tests/test_events_telemetry.py::test_timed_records_duration`.
- **Logger naming is mixed.**
  - `get_logger` is used by `app/bus.py:22`, `app/worker.py:16`, `kernel/events.py:30`,
    `kernel/events_redis.py:20`, `modules/guards/service.py:17`, `modules/agent/graph.py:15`,
    `modules/inference/adapters/openai_compat.py:34` and the voice adapters.
  - About 40 files use `logging.getLogger(__name__)`, for example `modules/ocr/service.py:45` and
    `modules/inference/meter.py:27`.
  - No `basicConfig` or `dictConfig` exists in `platform/`.
- **Log arguments carry caller data today.**
  - `modules/ocr/service.py:122` and `:126-129` log `"ocr read ... reference=%s ..."` with
    `request.reference`, a value the caller supplies, as an argument.
  - A formatter that calls `record.getMessage()` would print it.
  - Only one non-test log call in `kernel/`, `modules/` and `app/` passes a non-constant message:
    `kernel/config.py:224` `log.warning(msg)`, a deprecation notice. This was found by grepping for
    f-strings, concatenation, `%` and bare variables as the first argument.
- **No request context.** No request id, `X-Request-ID`, `traceparent`, named `ContextVar` or ASGI
  middleware exists in `platform/` (grep).

### HTTP apps

- **The API app.** `app/api.py:62-64` builds a module-level
  `app = FastAPI(title=..., lifespan=lifespan, dependencies=[Depends(enforce_access)])`.
  - `:65` adds one exception handler, and `:71` includes 15 routers with no prefix.
  - Routes are path templates, for example `modules/proc_or/adapters/http.py:14`
    `@router.get("/tenders/{n}/risk")`.
  - `app/access.py:141` already reads `request.scope.get("route").path`.
- **Adapters bind contract names at import time.** For example, `modules/proc_or/adapters/http.py:6`
  does `from modules.proc_or.contract import (...)`. Anything that wraps contract attributes must do so
  before those imports run.
- **The voice app.** `app/voice.py:22` is `FastAPI(title="AFI platform voice", lifespan=lifespan)`,
  with a single `/health` route.
- **FastAPI's native telemetry is on by default.** The venv has fastapi 0.165.
  - `fastapi/applications.py:1040-1051` defaults `"tracing"`, `"metrics"`, `"logs"` and
    `"operation_spans"` to True, recording against the global OTel providers.
  - It writes `url.path` and the raw `url.query` (`fastapi/telemetry/_asgi.py:304-315`).
  - It keeps the request body in `TelemetryData.body` (`fastapi/telemetry/_api.py:104`).
  - It is inert today only because no global SDK provider is set.
  - `pyproject.toml:11` declares `fastapi>=0.115`. Per the audit, 0.115 accepts and ignores unknown
    constructor keywords.

### Processes

- **API launch.** `platform/Dockerfile:37` and `docker-compose.yml:86` run `uvicorn app.api:app` with
  uvicorn's default logging.
  - Its access logger prints the raw path and query string.
  - Its error logger prints exception messages and tracebacks through uvicorn's own handlers.
- **Worker.** It runs `celery -A app.worker worker -B ...` (`docker-compose.yml:106`).
  - `app/worker.py:22`: `celery = Celery("afi_platform", ...)` has no logging configuration, so Celery
    hijacks the root logger and redirects task stdout and stderr into log records.
  - Signals `worker_init` (`:51`), `worker_ready` (`:56`) and `worker_shutdown` (`:71`) wire only the
    event bus.
  - Tasks: `platform.ping` (`:82`), `proc_contracts.daily_alerts` (`:88`), `insights.nightly_summaries`
    (`:108`), `proc_watch.daily_run` (`:118`), `dalila_sources.read_sources` (`:129`). Beat starts
    them; the only other producer is `app/healthcheck.py:110`.
  - Celery logs a failing task's exception text.

### Event bus

- `kernel/events.py:35-36`: `Event` is a frozen dataclass with `name, payload, source, at, id`.
- `encode_event` (`:53`) writes six keys.
- `decode_event` (`:76-108`) requires the six keys, `v == 1` and a non-empty string `name`. It accepts
  any name and ignores unknown keys.
- `EventBus.deliver` (`:142`), `dispatch` (`:161`) and `publish` (`:165`). The Redis consumer calls
  `deliver` from its own thread (`kernel/events_redis.py:201`).
- No registry of event names exists (grep).

### Settings

`kernel/config.py:162` `Settings(BaseSettings)` uses an explicit `validation_alias` per field. An
invalid value raises at the first `get_settings()` (`:220`).

### Contracts

There are 28 `modules/*/contract.py` files with about 240 public functions. Most do a lazy
`from modules.X import service` and delegate. The shapes that matter for a wrapper:

- **Async:** `modules/voice/contract.py:315` `run_room` and `:322` `livekit_entrypoint`. The latter is
  passed to livekit at `app/voice_agent.py:39`.
- **`@contextmanager`:** `modules/insights/contract.py:357` `capture_store`.
- **Custom lazy iterator:** `modules/inference/contract.py:336` `stream` returns `_ChunkStream`
  (`modules/inference/service.py:509`, built at `:625`), which defines `__iter__`/`__next__`. Its
  docstring says `StreamInterrupted` is raised during iteration.
- **`lru_cache` re-export:** `get_voice_settings` (`modules/voice/settings.py`) is re-exported at
  `modules/voice/contract.py:20`. Settings caches are cleared in tests with `.cache_clear()`, for
  example `modules/identity/tests/test_contract.py:33`.
- **Re-exports from the module's own package:** `modules/proc_rules/contract.py:4-15`,
  `modules/grounding/contract.py:3-4`.
- **Kernel re-exports:** `modules/inference/contract.py:25`.
- **Monkeypatching:** about 129 tests monkeypatch contract attributes.
- **FastAPI dependency:** `identity.current_user` (`modules/proc_contracts/adapters/http.py:49`).
- **Name prefix trap:** `modules.proc_legal` is a string prefix of `modules.proc_legal_assistant`.

### Threads and context isolation

- **GuardRunner.** `modules/inference/protection.py:144-147` starts `GuardRunner` threads once.
  - `:195-201` hands each job's `fn` to them.
  - `:149-160` runs `job.fn()` on the thread without the caller's contextvars.
  - A guards call made for a model call therefore loses the request id and the trace.
- **Agent graph.** `modules/agent/isolation.py:21-23` `run_isolated` runs the graph in a fresh, empty
  `contextvars.Context()`.
  - `modules/agent/ports.py:24-31` copies the caller's context for model calls. The port is built in
    the caller's context at `modules/agent/service.py:13`.
  - Other graph nodes get no context.

### Compose checks

`ops_tests/test_compose.py` enforces:

- the service set must equal `LONG_RUNNING + ONE_SHOT` (`:10-11`, `test_compose_file_parses`);
- long-running services need full health checks (`:71-74`);
- external images are pinned by digest (`DIGEST`, `:105-111`);
- every published port must match
  `^\$\{AFI_BIND_ADDRESS:-127\.0\.0\.1\}:\$\{([A-Z_]+_HOST_PORT):-(\d+)\}:(\d+)$` (`PORT`, `:130-139`).

### Dependencies and tests

- **Packages.** The venv has `opentelemetry-api 1.45.2` (required by fastapi) and `protobuf 6.33.6`,
  with no SDK or exporter. CI installs `pip install -e ".[dev]"`.
- **Skips.** `kernel/pytest_skip_gate.py` fails the CI session on unmarked skips.
- **Sentinel pattern.** `modules/guards/tests/test_leaks.py:225`, `modules/voice/tests/test_guarantees.py:63`
  and `modules/ocr/tests/test_guarantees.py:122-150`.
- **Conftest.** `conftest.py:57-58` imports `kernel.config` and `modules.proc_importers.contract` in
  `pytest_configure`.
- **Timing bounds.**
  - `modules/language/tests/timing.py:31-40`: relative to a large-text reference measured in
    milliseconds, 12x.
  - `modules/inference/tests/test_guards_wiring.py:55`: seconds.
  - `app/tests/test_worker_events.py:125-137`: seconds.

**What does not exist**

- No OpenTelemetry SDK, exporter, span, metric, propagator or provider in our code.
- No request id, trace context, middleware, JSON formatter or logging filter.
- No Celery header propagation, `setup_logging` receiver or event-name registry.
- No trace field in the event envelope.
- No contract wrapper or import hook.
- No telemetry settings, compose service, observability doc, telemetry test helper or logging-reset
  fixture.

## Approach

### Kernel ownership

One kernel package, `kernel/telemetry/`, owns every telemetry decision. It replaces
`kernel/telemetry.py` and keeps `get_logger` and `timed`.

- It builds its own `TracerProvider` and `MeterProvider` and never sets an OTel global provider. That
  keeps fastapi's native telemetry, langsmith and redis's optional OTel hooks inert.
- Propagation uses the OTel context API and an explicit W3C `TraceContextTextMapPropagator`, never the
  global propagator, which by default also carries baggage.

### Contract tracing without editing contracts

`kernel/telemetry/contracts.py` provides two functions:

- `trace_contract(module_name)` wraps, in place, every eligible public attribute of an imported
  `modules.<m>.contract` module.
- `install_contract_tracing()` installs a `sys.meta_path` finder. For any module named
  `modules.<m>.contract`, its loader runs the real `exec_module`, then calls `trace_contract` the moment
  the body finishes. That is before any other module can bind a name from it, whatever the import
  order. It also wraps any matching module already in `sys.modules`. It is idempotent.

Tracing is registered once, in two places:

- **`app/__init__.py`.** It runs before the body of every entry point: `app.api`, `app.worker`,
  `app.voice`, `app.cli`, `app.voice_agent`, `app.load_data` and `app.healthcheck`. Nothing in `app`
  can bind a contract name before it.
- **`platform/conftest.py`**, as its first non-stdlib statement, so tests see production wrapping.

A subprocess test imports each entry point fresh. It asserts that every contract is wrapped and that
no module outside a contract's own package holds an unwrapped original. That covers the bound names in
adapters.

A public attribute `obj` of `modules.<m>.contract` is eligible when all of these hold:

- `callable(obj)`;
- it is not a class (`isinstance(obj, type)`);
- it is not a typing construct: a `typing.NewType` instance, a `TypeAliasType`, or an object whose
  type's module is `typing` or `typing_extensions`;
- `getattr(obj, "__module__", None)` is `modules.<m>` or starts with `modules.<m>.`. This is a segment
  match, so `proc_legal` never captures `proc_legal_assistant`;
- it is not already marked `__afi_traced__`.

The wrapper depends on the attribute's shape:

| Shape | Wrapper |
| --- | --- |
| Plain function | Sync wrapper (`functools.wraps`) |
| Coroutine function | `async def` wrapper |
| `@contextmanager` function (its `__wrapped__` is a generator function) | Context-manager wrapper whose span covers `__enter__` to `__exit__` |
| Any other callable (`lru_cache` wrapper, callable instance) | Function wrapper that forwards the original's public attributes, so `contract.get_voice_settings.cache_clear()` clears the same cache |

The wrapper also inspects what the call returns:

- **A generator** is returned as a wrapping generator whose span stays open across iteration.
- **A non-builtin iterator** (its type defines `__next__` and its module is not `builtins`, for example
  `_ChunkStream`) is returned as a `_TracedIterator` proxy. The proxy:
  - delegates `__iter__`, `__next__`, `close`, `__enter__`/`__exit__` and `__getattr__`;
  - reports the inner class through `__class__`, so `isinstance` still holds;
  - activates the span only while the inner `__next__` runs;
  - ends the span on exhaustion, `close()`, error or garbage collection.
- **Everything else**, including containers and Pydantic models, is returned unchanged. Lists, dicts
  and models are iterable, but iterating them runs no contract code after the return, and proxying them
  would change the type of most contract results.

### Span rules

- Every span start and every activation passes `record_exception=False` and
  `set_status_on_exception=False`. This covers `start_as_current_span`, `start_span` and
  `trace.use_span`.
- On an error a span gets `Status(StatusCode.ERROR)` with no description, and `error.type`, which is
  the exception class's `__qualname__` only.
- `StopIteration`, `StopAsyncIteration` and `GeneratorExit` are not errors.
- The outcome is `ok`, `error` (an `Exception`) or `cancelled` (any other `BaseException`).
- An outcome set explicitly during the span is never overwritten on normal exit.
- One helper, `operation_span`, enforces all of this together with the attribute allowlist (G2). Every
  span in this plan goes through it, or through the private helper it shares with the iterator proxy.

### HTTP edge

A pure ASGI middleware, `kernel/telemetry/asgi.py`, runs on both FastAPI apps. For each request it:

- always mints the request id server side, ignoring any client `X-Request-ID`;
- accepts an incoming `traceparent` only in the strict W3C hex form;
- opens a SERVER span, renamed `HTTP <bounded method> <route template>` after routing;
- echoes only the minted id in `x-request-id`;
- records HTTP metrics;
- writes one access line on `afi.http`, with a constant template and no fields.

Two values are bounded everywhere they appear (span name, attribute, metric):

- the method is one of `GET HEAD POST PUT PATCH DELETE OPTIONS`, otherwise `OTHER`;
- the route is the matched template, otherwise `unmatched`.

Both apps pass `telemetry={...all False...}` to `FastAPI(...)`, but only when the installed FastAPI's
constructor has a `telemetry` parameter (capability check). The floor stays `fastapi>=0.115`.

### Logs

Each record becomes one JSON line on stderr, with exactly these keys:

| Key | Content |
| --- | --- |
| `ts` | ISO 8601 UTC with milliseconds |
| `level` | level name |
| `logger` | logger name |
| `module` | from the logger name: `modules.<m>...` → `<m>`, `afi.<first>...` → `<first>`, `app.*` → `app`, `kernel.*` → `kernel`, otherwise the first dotted segment |
| `service` | configured service, or null |
| `event` | `"<record.filename>:<record.lineno>"`, the identity of the log statement |
| `message` | the template: `record.msg` when it is a `str`, otherwise `"<" + type(record.msg).__name__ + ">"` |
| `request_id`, `trace_id`, `span_id` | null when absent |
| `error_type` | only with `exc_info`: the exception class `__qualname__` |

The formatter never calls `record.getMessage()`. It never writes `record.args`, `exc_text`, a stack,
locals or any `extra=` attribute.

Three measures keep templates from carrying data:

- a test requires every log call in `kernel/`, `modules/` and `app/` to pass a constant string as its
  message;
- `kernel/config.py:224` is fixed to use a constant template;
- Celery's stdout redirection is turned off, and `logging.captureWarnings(False)` is kept.

`configure_logging(service)` does three things:

- it installs one marked handler on the root logger, with the root at WARNING and `afi`, `app`,
  `kernel` and `modules` at `AFI_LOG_LEVEL`;
- for `api` and `voice`, it removes uvicorn's own handlers from `uvicorn`, `uvicorn.error` and
  `uvicorn.access`, lets `uvicorn` and `uvicorn.error` propagate to the JSON handler, and disables
  `uvicorn.access`. Uvicorn can then print neither an exception message nor a raw query;
- `get_logger` keeps its lazy behaviour: if no AFI handler exists, it attaches the JSON handler to
  `afi` at INFO, where the old one sat. It reads no settings and never changes the levels of
  `modules`, `app` or `kernel`.

### Worker

- A `setup_logging` receiver calls `configure_logging("worker")`, which stops Celery's root hijack.
- `worker_redirect_stdouts` is set to `False`.
- `worker_init` and `worker_process_init` call `configure_telemetry("worker")`.
- `before_task_publish` writes the carrier into the task headers.
- `task_prerun` restores the carrier or mints a fresh request id, and opens `task <bounded task name>`.
- `task_postrun` closes that span. It keeps an explicit `error` outcome when the state is not
  `SUCCESS`.

### Event bus

- `Event` gains `trace: Mapping[str, str]`, default empty and excluded from equality.
- `publish` fills it from the current carrier.
- `encode_event` writes a `"trace"` key only when the carrier is non-empty, so envelopes published
  outside a request are unchanged.
- `decode_event` keeps a valid carrier and silently drops an invalid one.
- `deliver` runs the handlers inside the restored carrier and an `event deliver` span.
- `afi.event` is the event name only when this bus has an exact-name subscription for it (the
  registered set, from code). Otherwise it is `unknown`.

### Carriers across threads and isolation

- A carrier holds only `afi_request_id` and `traceparent`.
- A carried request id must match `^[0-9a-f]{32}$` (the minted form); otherwise a fresh one is minted.
- `GuardRunner` wraps each job's `fn` in `contextvars.copy_context().run` at submit time.
- `run_isolated` restores the carrier inside its fresh, empty context. Foreign context variables stay
  invisible.

### Metrics

Instruments come from the kernel-owned meter:

| Instrument | Unit | Attributes |
| --- | --- | --- |
| `afi.contract.calls`, `afi.contract.duration` | `{call}`, `ms` | `afi.module`, `afi.operation`, `afi.outcome` |
| `afi.http.server.requests`, `afi.http.server.duration` | `{request}`, `ms` | `http.request.method`, `http.route`, `http.response.status_code` |
| `afi.task.runs`, `afi.task.duration` | `{run}`, `ms` | `afi.task`, `afi.outcome` |

Every value comes from a bounded set:

- `afi.module` and `afi.operation` match `^[a-z_][a-z0-9_]{0,63}$`, otherwise `invalid`;
- the method is from the bounded set, otherwise `OTHER`;
- the route is the matched template, otherwise `unmatched`;
- the task is a registered task name, otherwise `unregistered`;
- the outcome is `ok`, `error` or `cancelled`.

Histogram buckets: 1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000 and 30000 ms.

### Exporters

Exporters are off by default:

| Variable | Values | Default |
| --- | --- | --- |
| `AFI_TELEMETRY_TRACES` | `none`, `console`, `otlp` | `none` |
| `AFI_TELEMETRY_METRICS` | `none`, `console`, `otlp` | `none` |
| `AFI_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` |

- `otlp` uses `opentelemetry-exporter-otlp-proto-http`, behind a `BatchSpanProcessor` (bounded queue,
  drops when full) or a `PeriodicExportingMetricReader` (60 s).
- The exporter reads `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_EXPORTER_OTLP_HEADERS` itself; AFI never
  reads or logs them.
- With `none`, the tracer has no processor and an `ALWAYS_OFF` root sampler. The SDK still mints valid
  ids, so logs correlate.
- The `Resource` holds only `service.name` (`afi-<service>`), `service.namespace` and `service.version`.
- Compose gains a digest-pinned `jaeger` service under `profiles: [observability]`. The default
  `docker compose up`, the smoke script and the fresh-machine path are unchanged.

### Read surface for #22

`kernel/telemetry/recent.py` keeps the last 200 contract calls per module, per process. It exposes:

- `recent_calls(module=None, limit=50)`;
- `module_stats(module)`, which returns calls, errors and the nearest-rank p95;
- `traced_modules()`;
- `clear_recent_calls()`.

#22 owns cross-process aggregation and the runtime log level. The logger namespaces `modules.<m>` and
`afi.<m>` are documented.

### Rejected alternatives

- **One line at the end of each `contract.py`:** 28 edits, and the ruling forbids it.
- **A loop at the top of `app/api.py` that imports and wraps contracts in order:** a contract whose own
  body imports a submodule (for example `dalila_tools` or `proc_rules`) could let that submodule bind
  another contract's name before that contract is wrapped. The import hook wraps each contract the
  moment it finishes loading.
- **`opentelemetry-instrumentation-fastapi` or `-celery`, or fastapi's native telemetry:** they record
  raw URLs, query strings or bodies.
- **SQLAlchemy, Redis or httpx auto-instrumentation:** SQL text and URLs carry values.
- **OTLP log export.**

### Guarantees

Each rule has a test that fails if the rule is broken.

- **G1 Coverage.**
  - For each of `app.api`, `app.worker`, `app.voice` and `app.cli`, imported in a fresh interpreter,
    every eligible public attribute of every `modules/*/contract.py` is wrapped, with span name
    `<m>.<attr>`.
  - No module outside the contract's own package `modules.<m>` holds the unwrapped original of a
    wrapped attribute.
  - Tests: `app/tests/test_contract_tracing.py::test_entry_points_trace_every_contract` and
    `::test_no_foreign_module_binds_an_unwrapped_original`.
- **G2 Span content.** A span carries only allowlisted attributes:

  | Span kind | Attributes |
  | --- | --- |
  | contract | `afi.module`, `afi.operation`, `afi.outcome`, `error.type` |
  | server | `http.request.method`, `http.route`, `http.response.status_code`, `afi.request_id`, `afi.outcome`, `error.type` |
  | task | `afi.task`, `afi.request_id`, `afi.outcome`, `error.type` |
  | event | `afi.event`, `afi.outcome`, `error.type` |

  - A span never has events or a status description.
  - Every start and activation passes `record_exception=False, set_status_on_exception=False`.
  - Span names are built only from bounded parts.
  - Tests put sentinels in arguments, results and exception text, including exceptions raised inside
    generator and iterator iteration and inside async calls:
    `kernel/tests/test_telemetry_config.py::test_operation_span_error_records_class_only`,
    `kernel/tests/test_telemetry_contracts.py::test_span_carries_no_argument_result_or_exception_text`,
    `::test_iteration_error_records_class_only` and
    `kernel/tests/test_telemetry_asgi.py::test_server_span_has_no_path_query_or_header_text`.
- **G3 Log content.**
  - A JSON line has exactly the keys above.
  - `message` is the template, never the formatted message.
  - No argument, exception text, stack or `extra` value is ever written.
  - Every platform log call uses a constant string template.
  - Uvicorn's error and access output and Celery's failure output contain no exception text.
  - Tests: `kernel/tests/test_telemetry_logs.py::test_line_is_template_only`,
    `::test_uvicorn_error_handler_replaced`,
    `app/tests/test_worker_telemetry.py::test_celery_failure_text_never_logged`,
    `app/tests/test_log_privacy.py::test_ocr_reference_never_logged` and
    `::test_log_calls_use_constant_templates`.
- **G4 Bounded names and labels.**
  - Method, route, event name, task name, module and operation follow the bounded sets above, in span
    names, attributes, metric attributes and log fields.
  - Tests: `kernel/tests/test_telemetry_config.py::test_record_measure_bounds_values`,
    `kernel/tests/test_telemetry_asgi.py::test_method_bounded_everywhere`,
    `kernel/tests/test_events_trace.py::test_unregistered_event_name_is_unknown` and
    `app/tests/test_worker_telemetry.py::test_unknown_task_name_bounded`.
- **G5 Server-minted request ids.**
  - A client `X-Request-ID` never enters telemetry. Every request gets a fresh 32-hex id, echoed in
    `x-request-id`.
  - A carried id (task headers, event envelope, isolation) is kept only if it matches
    `^[0-9a-f]{32}$`.
  - Tests: `kernel/tests/test_telemetry_asgi.py::test_client_request_id_ignored` (a valid-looking
    sentinel such as `SENTINEL-request-0001` appears nowhere) and
    `kernel/tests/test_telemetry_context.py::test_carried_request_id_boundaries`.
- **G6 No globals.**
  - `configure_telemetry` never sets a global OTel provider.
  - Where the installed FastAPI supports `telemetry=`, its native telemetry records nothing, even under
    a global SDK provider.
  - Tests: `kernel/tests/test_telemetry_config.py::test_configure_never_sets_global_providers` and
    `app/tests/test_request_telemetry.py::test_fastapi_native_telemetry_records_nothing` (subprocess).
- **G7 The call is unchanged.**
  - A wrapped call returns the same value and raises the same exception object.
  - It stays a coroutine function when the original is one.
  - It behaves as the same context manager.
  - Its iterator satisfies `isinstance` with the inner class.
  - All of this holds even when telemetry recording raises.
  - Tests: `kernel/tests/test_telemetry_contracts.py`.
- **G8 Export never blocks a call.** With an OTLP endpoint on a closed loopback port, 500 spans take
  under 2 s. Test: `kernel/tests/test_telemetry_config.py::test_unreachable_otlp_endpoint_does_not_slow_calls`.
- **G9 Off by default.** No exporter or reader is attached by default, and Jaeger is opt-in. Tests:
  `kernel/tests/test_telemetry_config.py::test_defaults_attach_no_exporter` and
  `ops_tests/test_compose_observability.py::test_observability_is_opt_in`.
- **G10 Bad carriers are dropped, not dead-lettered.** Test:
  `kernel/tests/test_events_trace.py::test_malformed_trace_is_dropped_not_rejected`.
- **G11 Window and p95.** The window is the last 200 calls per module and process. p95 is nearest
  rank: `None` with 0 calls, that call's duration with 1. Test: `kernel/tests/test_telemetry_recent.py`.
- **G12 Sticky outcome.** An explicit `error` outcome survives a normal exit. Tests:
  `kernel/tests/test_telemetry_config.py::test_explicit_error_outcome_not_overwritten`,
  `kernel/tests/test_events_trace.py::test_deliver_span_marks_error_when_a_handler_fails` and
  `app/tests/test_worker_telemetry.py::test_failed_task_outcome_error`.
- **G13 Context crosses threads and isolation.** A guards call made through `GuardRunner`, and a graph
  node run through `run_isolated`, see the caller's request id and trace id. Tests:
  `modules/inference/tests/test_protection_context.py::test_guard_thread_sees_request_and_trace` and
  `modules/agent/tests/test_isolation_telemetry.py::test_request_id_and_trace_reach_graph_nodes`.
- **G14 End to end.**
  - One HTTP request crossing two modules yields one trace and one request id.
  - The server span, `proc_or.tender_risk` and the `proc_contracts.*` spans share the trace id.
  - The access line carries the minted request id.
  - An event published during the request is delivered under the same ids.
  - Test: `app/tests/test_request_trace_end_to_end.py`.

## Work units

Common rules for every unit:

- Run from `platform/` in the venv the dispatching session provides. Never install anything.
- Never print an env file.
- Use synthetic sentinels (`"SENTINEL-7f3a"`), never AFI data.
- Put no issue numbers in code or comments.
- Every test that inspects logs or spans first asserts that something was captured.

### U0: Dependencies

- **Module:** `platform/pyproject.toml`
- **Depends on:** none
- **Files:** `platform/pyproject.toml`
- **Change:**
  - Add to `[project] dependencies`, with an inline comment "kernel-owned providers, exporters off by
    default":
    - `"opentelemetry-api>=1.45.2,<2"`
    - `"opentelemetry-sdk>=1.45.2,<2"`
    - `"opentelemetry-exporter-otlp-proto-http>=1.45.2,<2"`
  - Keep `fastapi>=0.115` unchanged.
- **Tests:** none.
- **Done when:** `cd platform && python -m pytest ops_tests -q` is green. The dispatching session then
  reinstalls (`pip install -e ".[dev]"`) and checks that
  `python -c "import opentelemetry.sdk, opentelemetry.exporter.otlp.proto.http"` succeeds before
  wave 2.

### U1: Request context and JSON logs

- **Module:** `platform/kernel/telemetry`
- **Depends on:** none. It needs only `opentelemetry-api`, which is already installed.
- **Files:**
  - delete `platform/kernel/telemetry.py`;
  - create `platform/kernel/telemetry/__init__.py`, `platform/kernel/telemetry/context.py` and
    `platform/kernel/telemetry/logs.py`;
  - create `platform/kernel/tests/test_telemetry_context.py` and `platform/kernel/tests/test_telemetry_logs.py`.
- **Change, `context.py`:**
  - `MINTED_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")`.
  - `TRACEPARENT_PATTERN = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")`. All-zero trace
    or span ids are rejected.
  - `new_request_id() -> str` returns `uuid4().hex`.
  - `current_request_id() -> str | None` reads a private `ContextVar`.
  - `request_scope()` is a context manager that always sets a fresh minted id and resets it on exit.
    It takes no parameter: no API accepts an outside id.
  - `current_ids() -> tuple[str | None, str | None]` returns the current span's trace and span ids in
    hex, or `(None, None)`.
  - `capture() -> dict[str, str]` returns `{"afi_request_id": ..., "traceparent": ...}`, each key only
    when valid. `traceparent` is injected through an explicit `TraceContextTextMapPropagator()`.
  - `clean_carrier(value: object) -> dict[str, str]` keeps only those two keys, with `str` values
    matching their patterns. For anything else it returns `{}`. It never raises.
  - `restored(carrier)` is a context manager. It runs `clean_carrier`, attaches the extracted span
    context with `opentelemetry.context.attach`, and sets the carried request id or a fresh mint. It
    detaches and resets on exit.
- **Change, `logs.py`:**
  - `JsonFormatter` writes exactly the keys of the Approach table:
    - `message` is `record.msg` if it is a `str`, else `"<" + type(record.msg).__name__ + ">"`;
    - `event` is `f"{record.filename}:{record.lineno}"`;
    - `error_type` appears only when `exc_info` is set.

    It never calls `getMessage()` and never reads `args`, `exc_text`, `stack_info` or the traceback.
    It writes no other attribute. Output uses `ensure_ascii=False` and is one compact line.
  - `configure_logging(service: str, *, level: str = "INFO", stream=None)`:
    - removes marked handlers (`_afi_telemetry = True`) from the root and `afi` loggers;
    - adds one marked `StreamHandler(stream or sys.stderr)` with the formatter to the root;
    - sets the root to WARNING, and `afi`, `app`, `kernel` and `modules` to `level`;
    - calls `logging.captureWarnings(False)`;
    - for `service in {"api", "voice"}`: removes every handler from `uvicorn`, `uvicorn.error` and
      `uvicorn.access`, sets `propagate = True` on them, then sets
      `logging.getLogger("uvicorn.access").disabled = True`;
    - is idempotent.
  - `get_logger(name)`: if no marked handler exists on the root or on `afi`, it attaches one to `afi`
    at INFO. It returns `logging.getLogger("afi").getChild(name)`.
  - `timed` is unchanged.
- **Change, `__init__.py`:** a three-line docstring stating the rules G2 to G5. It re-exports
  `get_logger`, `timed`, `configure_logging`, `JsonFormatter`, `new_request_id`, `current_request_id`,
  `request_scope`, `current_ids`, `capture`, `restored`, `clean_carrier` and `MINTED_ID_PATTERN`.
- **Tests:** each test file has a local fixture that snapshots and restores the handlers, levels,
  `disabled` and `propagate` of root, `afi`, `app`, `kernel`, `modules`, `uvicorn`, `uvicorn.error` and
  `uvicorn.access`.
  - `test_telemetry_context.py`:
    - `test_request_scope_mints_and_resets`.
    - `test_carried_request_id_boundaries`: 32 lowercase hex is kept. 31 or 33 characters, uppercase,
      the non-hex `SENTINEL-request-0001`, CR/LF, empty and non-`str` are each replaced by a fresh mint.
    - `test_traceparent_validation`.
    - `test_capture_restore_round_trip_across_threads`.
    - `test_capture_never_carries_baggage`.
  - `test_telemetry_logs.py`:
    - `test_line_is_template_only`: `log.info("ocr read reference=%s", SENTINEL)` gives
      `message == "ocr read reference=%s"`, and the sentinel is absent.
    - `test_exception_text_and_extra_never_written`: `logger.exception("failed")` under
      `ValueError(SENTINEL)` with `extra={"prompt": SENTINEL}` gives `error_type == "ValueError"`, and
      the sentinel is absent.
    - `test_non_str_message_is_type_name`: `log.error(ValueError(SENTINEL))` gives
      `message == "<ValueError>"`.
    - `test_exact_key_set`.
    - `test_module_field_from_logger_name`.
    - `test_event_is_file_and_line`.
    - `test_request_and_trace_ids_in_line`.
    - `test_root_stays_warning_and_third_party_info_is_dropped`.
    - `test_uvicorn_error_handler_replaced`: apply `logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)`
      first, then `configure_logging("api", stream=buf)`. A `uvicorn.error` exception record carrying
      `RuntimeError(SENTINEL)` reaches `buf` as the template plus the class only. A `uvicorn.access`
      record with a query-string sentinel writes nothing. For `worker`, the uvicorn loggers are
      untouched.
    - `test_get_logger_lazy_handler_is_single`.
    - `test_configure_logging_is_idempotent`.
  - The existing `kernel/tests/test_events_telemetry.py` stays green.
- **Done when:** `cd platform && python -m pytest kernel -q && lint-imports` is green.

### U7a: Opt-in Jaeger in Compose, with its checks

- **Module:** repository root and `platform/ops_tests`
- **Depends on:** none.
- **Input from the dispatching session:** the digest of `jaegertracing/jaeger:2.1.0`, resolved before
  wave 1 with `docker buildx imagetools inspect jaegertracing/jaeger:2.1.0`, or with `docker pull` and
  `docker inspect --format '{{index .RepoDigests 0}}'`. If no digest can be resolved, U7a adds only the
  four environment defaults and the `.env.example` block. It skips the `jaeger` service and the
  `test_compose.py` rule changes, and says so in its report. U7b then documents the console exporter
  only.
- **Files:** `docker-compose.yml`, `platform/ops_tests/test_compose.py`,
  `platform/ops_tests/test_compose_observability.py` (new), `.env.example`.
- **Change:**
  - `docker-compose.yml`, `&platform-env`: add
    - `AFI_LOG_LEVEL: ${AFI_LOG_LEVEL:-INFO}`
    - `AFI_TELEMETRY_TRACES: ${AFI_TELEMETRY_TRACES:-none}`
    - `AFI_TELEMETRY_METRICS: ${AFI_TELEMETRY_METRICS:-none}`
    - `OTEL_EXPORTER_OTLP_ENDPOINT: ${OTEL_EXPORTER_OTLP_ENDPOINT:-http://jaeger:4318}`
  - `docker-compose.yml`: a new `jaeger` service with
    - `image: jaegertracing/jaeger:2.1.0@sha256:<digest>`
    - `profiles: [observability]`
    - `ports: ["${AFI_BIND_ADDRESS:-127.0.0.1}:${JAEGER_UI_HOST_PORT:-16686}:16686"]`
    - `restart: "no"`
    - no volume, and no `depends_on` from or to it.
  - `ops_tests/test_compose.py`:
    - add `OPT_IN = {"jaeger": ["observability"]}`;
    - `test_compose_file_parses` accepts `LONG_RUNNING + ONE_SHOT + list(OPT_IN)`;
    - `check_one_shot` does not flag an `OPT_IN` service as unknown;
    - a new `check_opt_in(compose)` requires each `OPT_IN` service to have exactly its listed
      `profiles` and no service depending on it, with no health-check requirement. It is tested on a
      bad fixture (profile removed; a `depends_on: [jaeger]` added) and on the real file, in the
      existing checker style;
    - `check_external_images` and `check_ports` stay unchanged and must pass for `jaeger`, so the image
      is pinned by digest and the port uses the `${AFI_BIND_ADDRESS}` form;
    - `check_ci_defaults` is unchanged.
  - `.env.example`: a French-commented block with the four variables plus `JAEGER_UI_HOST_PORT`,
    commented out at their defaults. Keep #199's new lines intact.
- **Tests:** `ops_tests/test_compose_observability.py`:
  - `test_observability_is_opt_in`: the platform env defaults for traces and metrics are `none`.
  - `test_otlp_endpoint_default_targets_jaeger`.
  - `test_env_example_lists_telemetry_variables`.
- **Done when:** `cd platform && python -m pytest ops_tests -q` is green, including every existing
  compose checker and `test_watch_env_example.py`.

### U2: Providers, settings, span and metric helpers, test helper

- **Module:** `platform/kernel/telemetry`, `platform/kernel/config.py`
- **Depends on:** U0, U1
- **Files:** `platform/kernel/telemetry/tracing.py` (new), `platform/kernel/telemetry/testing.py` (new),
  `platform/kernel/telemetry/__init__.py`, `platform/kernel/config.py`,
  `platform/kernel/tests/test_telemetry_config.py` (new).
- **Change, `kernel/config.py`:**
  - Add three fields to `Settings`, each with `validation_alias`:
    - `log_level: Literal["DEBUG","INFO","WARNING","ERROR"]`, default `"INFO"`, alias `AFI_LOG_LEVEL`;
    - `telemetry_traces: Literal["none","console","otlp"]`, default `"none"`, alias `AFI_TELEMETRY_TRACES`;
    - `telemetry_metrics: Literal["none","console","otlp"]`, default `"none"`, alias `AFI_TELEMETRY_METRICS`.
  - Change `:224` `log.warning(msg)` to a constant template with `%s` arguments, keeping the wording.
- **Change, `tracing.py`:**
  - `configure_telemetry(service, *, settings=None, span_exporter=None, metric_reader=None)`.
    `service` must match `^[a-z][a-z0-9-]{0,31}$`. It:
    - builds a `TracerProvider` with `Resource({...three keys...})`;
    - uses `SimpleSpanProcessor(span_exporter)` when one is passed (tests). Otherwise it uses a
      `BatchSpanProcessor` over `OTLPSpanExporter()` or `ConsoleSpanExporter()` per the settings, with
      lazy imports;
    - samples with `ParentBased(ALWAYS_ON)` when a processor exists, else `ParentBased(ALWAYS_OFF)`;
    - builds a `MeterProvider` with `metric_reader`, or a 60 s `PeriodicExportingMetricReader` over the
      OTLP or console exporter, or no reader;
    - creates the six instruments, with buckets set through a `View`;
    - calls `configure_logging(service, level=settings.log_level)`;
    - shuts down the previous kernel providers (2 s);
    - registers `atexit` once;
    - never sets a global provider.

    Before any configure call, the module holds a no-processor `ALWAYS_OFF` tracer provider and a
    no-reader meter provider.
  - `shutdown_telemetry(timeout_s=5.0)` swallows every exception.
  - `operation_span(name, *, kind, attributes)` is a context manager yielding a handle with
    `set(key, value)` and `set_outcome(outcome)`.
    - It filters keys against `SPAN_ATTRIBUTE_ALLOWLIST`, the union of the G2 table.
    - It starts with `tracer.start_as_current_span(name, kind=kind, attributes=..., record_exception=False, set_status_on_exception=False)`.
    - On exit it applies the outcome rules of the Approach:
      - stop and exit exceptions are not errors;
      - other `BaseException`s are `cancelled`;
      - an explicit `error` is never overwritten;
      - `error.type` is the class `__qualname__`;
      - the status is ERROR with no description.
    - It re-raises the same exception.
    - Its own telemetry calls never raise.

    A private `_finish_span(span, outcome, exc)` helper is exported for the iterator proxy (U3a).
  - `record_measure(family, duration_ms, attributes)` keeps the family's allowlisted keys and bounds
    each value. It never raises.
  - `bounded_name(value)` returns the value or `"invalid"`.
  - `bounded_method(value)` returns one of `GET HEAD POST PUT PATCH DELETE OPTIONS`, else `"OTHER"`.
- **Change, `testing.py`:**
  - `captured_telemetry()` configures with an `InMemorySpanExporter` and an `InMemoryMetricReader`. It
    yields an object with `.spans()`, `.points()` (flattened `(name, attributes, value)`) and
    `.clear()`. On exit it restores the previous providers and the logging state.
  - `preserved_logging()` restores the loggers listed in U1 plus `celery`.
  - `text_of_span(span)` renders the name, attributes, events, status description, links and resource.
- **Change, `__init__.py`:** re-export `configure_telemetry`, `shutdown_telemetry`, `operation_span`,
  `record_measure`, `bounded_name` and `bounded_method`.
- **Tests:** `test_telemetry_config.py`:
  - `test_defaults_attach_no_exporter`, reading the state object that `tracing.py` keeps;
  - `test_invalid_setting_fails`;
  - `test_configure_never_sets_global_providers`;
  - `test_operation_span_drops_unlisted_attributes`;
  - `test_operation_span_error_records_class_only`: with `ValueError(SENTINEL)` there are no events
    and an empty status description, and the sentinel is absent from `text_of_span`;
  - `test_stop_iteration_and_generator_exit_are_not_errors`;
  - `test_cancelled_outcome`;
  - `test_explicit_error_outcome_not_overwritten`;
  - `test_record_measure_bounds_values`: `PROPFIND` becomes `OTHER`, `"Bad Name!"` becomes `invalid`,
    and unknown keys are dropped;
  - `test_service_name_validation`;
  - `test_unreachable_otlp_endpoint_does_not_slow_calls`: endpoint `http://127.0.0.1:9`, timeout 1 s,
    500 spans in under 2.0 s;
  - `test_resource_has_only_three_keys`;
  - `test_logs_carry_trace_id_of_current_span`.
- **Done when:** `cd platform && python -m pytest kernel -q && lint-imports` is green.

### U3b: Recent-calls store

- **Module:** `platform/kernel/telemetry`
- **Depends on:** U1
- **Files:** `platform/kernel/telemetry/recent.py` (new), `platform/kernel/tests/test_telemetry_recent.py` (new).
- **Change:**
  - `WINDOW = 200`.
  - A frozen Pydantic `ContractCall` with `module`, `operation`, `outcome: Literal["ok","error","cancelled"]`,
    `error_type: str | None`, `duration_ms: float`, `ended_at: datetime` (UTC),
    `request_id: str | None` and `trace_id: str | None`.
  - `ModuleStats` with `module`, `calls`, `errors`, `p95_ms: float | None` and `window`.
  - `record_call` appends to a per-module `deque(maxlen=WINDOW)` under a lock.
  - `recent_calls(module=None, limit=50)` returns newest first, with `limit` clamped to 1..WINDOW.
  - `module_stats` uses the nearest rank, `sorted(d)[ceil(0.95*n)-1]`.
  - `traced_modules()` and `clear_recent_calls()`.
  - `__init__.py` is not touched; U3a re-exports these names.
- **Tests:**
  - `test_p95_empty_is_none`;
  - `test_p95_single_call`;
  - `test_p95_twenty_calls_is_nineteenth`;
  - `test_p95_hundred_calls`;
  - `test_window_evicts_oldest_at_201`;
  - `test_errors_counted_in_window`;
  - `test_recent_calls_newest_first_and_limit_clamped` (limits 0, 1, 200 and 500);
  - `test_thread_safety_smoke` (8 threads × 100 calls leave exactly 200 in the window).
- **Done when:** `cd platform && python -m pytest kernel/tests/test_telemetry_recent.py -q` is green.

### U10: Agent isolation keeps the carrier

- **Module:** `platform/modules/agent`
- **Depends on:** U1
- **Files:** `platform/modules/agent/isolation.py`, `platform/modules/agent/tests/test_isolation_telemetry.py` (new).
- **Change:**
  - `run_isolated` captures the carrier and runs `fn` inside `restored(carrier)`, within the fresh
    `contextvars.Context()`.
  - Update its docstring: a fresh, empty context plus the AFI carrier (ids only).
  - `ports.py` is unchanged.
- **Tests:**
  - `test_request_id_and_trace_reach_graph_nodes`.
  - `test_foreign_contextvar_still_invisible`.
  - All of `modules/agent/tests` stay green. If `test_isolation.py` asserts a fully empty context,
    stop and report.
- **Done when:** `cd platform && python -m pytest modules/agent -q && lint-imports` is green.

### U3a: Contract wrapper and import hook

- **Module:** `platform/kernel/telemetry`, `platform/conftest.py`
- **Depends on:** U2, U3b
- **Files:** `platform/kernel/telemetry/contracts.py` (new), `platform/kernel/telemetry/__init__.py`,
  `platform/kernel/tests/test_telemetry_contracts.py` (new), `platform/conftest.py`.
- **Change, `contracts.py`:**
  - `trace_contract(module_name)` applies the eligibility and shape rules of the Approach.
    `module_name` must match `^modules\.([a-z_][a-z0-9_]*)\.contract$`.
  - Each wrapper:
    - carries `__afi_traced__ = True` and `__afi_span__ = f"{m}.{attr}"`;
    - enters `operation_span(f"{m}.{attr}", kind=INTERNAL, attributes={"afi.module": m, "afi.operation": attr})`;
    - on exit calls `record_measure("contract", ...)` and `recent.record_call(...)`, inside
      `try/except Exception: pass`.
  - Non-function callables are wrapped by a `def` wrapper through `functools.update_wrapper`. Each
    public attribute of the original that the wrapper lacks (for example `cache_clear`, `cache_info` or
    `cache_parameters`) is then set on the wrapper as the original's bound attribute.
  - Generator results become a wrapping generator:
    - each step runs `with trace.use_span(span, end_on_exit=False, record_exception=False, set_status_on_exception=False): item = next(inner)`;
    - it forwards `send`, `throw` and `close`;
    - it ends the span through `_finish_span`.
  - `_TracedIterator` wraps non-builtin iterators, as described in the Approach:
    - `__getattr__` forwards;
    - `__class__` is a property returning `type(inner)`;
    - `__enter__` and `__exit__` forward, returning the proxy when the inner returns itself;
    - `close()` forwards when the inner has it, then ends the span as `ok`;
    - `__del__` ends the span if it is still open.
  - `install_contract_tracing()` adds the meta path finder once.
    - The finder's `find_spec` handles only names matching the contract pattern. It gets the spec from
      `importlib.machinery.PathFinder.find_spec(fullname, path)` and wraps its loader.
    - The wrapping loader delegates `create_module`. Its `exec_module` runs the real `exec_module`, then
      `trace_contract(module.__name__)`.
    - It also traces every matching module already in `sys.modules`.
- **Change, `__init__.py`:** re-export `trace_contract`, `install_contract_tracing`, and the `recent`
  names `ContractCall`, `ModuleStats`, `recent_calls`, `module_stats`, `traced_modules`,
  `clear_recent_calls` and `WINDOW`.
- **Change, `conftest.py`:**
  - The first non-stdlib lines are `from kernel.telemetry import install_contract_tracing` and
    `install_contract_tracing()`. Nothing may import a module before them.
  - One autouse fixture `_preserved_telemetry` runs each test inside `preserved_logging()`, then resets
    the kernel providers to the default (no exporter).
- **Tests:** `test_telemetry_contracts.py`. Throw-away packages in `sys.modules`
  (`modules.fake_mod.contract`, `modules.fake_mod.service` and a fake
  `modules.fake_mod_assistant.service`) are cleaned up after each test.
  - `test_wraps_own_public_callables_only`: classes, a `NewType`, `_helper`, a kernel function and the
    `fake_mod_assistant` function are untouched.
  - `test_lru_cache_wrapper_traced_and_cache_clear_forwarded`.
  - `test_hook_wraps_on_import_before_binding`: a fake package's contract imported through the hook,
    and an adapter doing `from ... contract import f`, binds the wrapper.
  - `test_span_name_and_parenting`.
  - `test_async_wrapper_stays_coroutine_function`.
  - `test_contextmanager_span_covers_with_body`.
  - `test_generator_span_covers_iteration`.
  - `test_custom_iterator_proxied_keeps_isinstance_and_close`: a fake `_ChunkStream`-like class with
    `__next__` and `close`.
  - `test_iteration_error_records_class_only`: an iterator raises `RuntimeError(SENTINEL)` on the
    second `next`.
  - `test_builtin_iterables_returned_unchanged`: a list, a dict and a Pydantic model.
  - `test_span_carries_no_argument_result_or_exception_text`.
  - `test_same_exception_object_reraised`.
  - `test_recorder_failure_does_not_change_result`.
  - `test_metric_attributes_are_bounded`.
  - `test_double_trace_is_noop`.
  - `test_monkeypatch_on_contract_attribute_still_wins`.
  - `test_overhead_is_small`: 2000 calls average under 0.5 ms.
- **Done when:** `cd platform && python -m pytest -q && lint-imports` is green. The conftest hook now
  traces every contract in every test, so the whole suite is the check.

### U4: Event bus carries the trace

- **Module:** `platform/kernel` (events)
- **Depends on:** U2
- **Files:** `platform/kernel/events.py`, `platform/kernel/tests/test_events_trace.py` (new).
- **Change:**
  - Add the `Event.trace` field.
  - `publish` fills it from `capture()` when it is empty.
  - `encode_event` writes `"trace"` only when it is non-empty.
  - `decode_event` reads it through `clean_carrier`.
  - Add `EventBus.registered_names() -> frozenset[str]`, the exact-name subscriptions excluding `"*"`.
  - `deliver` wraps its loop in
    `with restored(event.trace), operation_span("event deliver", kind=CONSUMER, attributes={"afi.event": name if name in self.registered_names() else "unknown"}) as span:`.
    It calls `span.set_outcome("error")` when `failed > 0`. The existing log line keeps its constant
    template.
- **Tests:**
  - `test_envelope_unchanged_outside_any_request`.
  - `test_publish_inside_request_carries_trace`.
  - `test_encode_decode_round_trip_keeps_carrier`.
  - `test_malformed_trace_is_dropped_not_rejected`.
  - `test_deliver_from_another_thread_restores_request_id`.
  - `test_deliver_span_marks_error_when_a_handler_fails`: the outcome stays `error` (G12).
  - `test_unregistered_event_name_is_unknown`: an event name holding a sentinel.
  - `test_event_equality_ignores_trace`.
  - The existing event tests stay green unchanged. If one breaks, report it rather than editing it.
- **Done when:** `cd platform && python -m pytest kernel app/tests/test_bus.py app/tests/test_entry_point_events.py app/tests/test_worker_events.py -q`
  is green.

### U5: HTTP middleware on the api and voice apps

- **Module:** `platform/kernel/telemetry`, `platform/app`
- **Depends on:** U2
- **Files:** `platform/kernel/telemetry/asgi.py` (new), `platform/app/api.py`, `platform/app/voice.py`,
  `platform/kernel/tests/test_telemetry_asgi.py` (new), `platform/app/tests/test_request_telemetry.py` (new).
- **Change, `asgi.py`:** a pure ASGI `TelemetryMiddleware(app, *, service)`. Non-`http` scopes pass
  through. For `http`:
  - The carrier holds only an incoming `traceparent`. `X-Request-ID` is never read.
  - Enter `restored(carrier)`, which mints the request id.
  - `m = bounded_method(scope["method"])`.
  - Open `operation_span(f"HTTP {m}", kind=SERVER, attributes={"http.request.method": m, "afi.request_id": current_request_id()})`.
  - Wrap `send`: add the minted `x-request-id` to `http.response.start` and capture the status.
  - After the app, take the route template from `scope.get("route")`, else `unmatched`. Rename the span
    to `HTTP {m} {template}`.
  - Set the status code, or 500 if the app raised first.
  - Call `record_measure("http", ...)`.
  - Log `get_logger("http").info("request handled")`, at DEBUG for `/health`, `/ready`,
    `/health/{module}` and `/`. The line carries no fields.
  - Re-raise the app's exception unchanged.
- **Change, `app/api.py` and `app/voice.py`:**
  - In `asgi.py`, define `NATIVE_TELEMETRY_OFF = {"tracing": False, "metrics": False, "logs": False, "operation_spans": False, "auto_configure": False}`.
  - In `asgi.py`, add a helper `fastapi_kwargs()` that returns `{"telemetry": NATIVE_TELEMETRY_OFF}`
    when `"telemetry" in inspect.signature(FastAPI.__init__).parameters`, else `{}`.
  - Pass `**fastapi_kwargs()` to `FastAPI(...)`.
  - Call `app.add_middleware(TelemetryMiddleware, service=...)`.
  - Make `configure_telemetry("api")` (or `"voice"`) the first statement of `lifespan`.
- **Tests:**
  - `kernel/tests/test_telemetry_asgi.py`, on a minimal app inside `captured_telemetry()`:
    - `test_client_request_id_ignored`: `X-Request-ID: SENTINEL-request-0001` gets back a different
      32-hex id, and the sentinel is absent from spans, points and log lines.
    - `test_incoming_traceparent_becomes_parent`.
    - `test_server_span_has_no_path_query_or_header_text`.
    - `test_unmatched_route_label`.
    - `test_method_bounded_everywhere`: `PROPFIND` and `SENTINELMETHOD` give `OTHER` in the span name,
      the attribute and the metric point, and appear nowhere else.
    - `test_app_exception_gives_500_and_error_type`: no sentinel from the exception anywhere.
    - `test_health_access_line_is_debug`.
    - `test_non_http_scope_passes_through`.
  - `app/tests/test_request_telemetry.py`:
    - `test_api_and_voice_have_middleware`.
    - `test_fastapi_native_telemetry_records_nothing` (G6): a subprocess with a global in-memory SDK
      provider and `FASTAPI_OTEL_AUTO_CONFIGURE=true` hits `app.voice:app` `/health` and reports 0
      finished global spans.
    - `test_fastapi_kwargs_capability_check`: with a stand-in class lacking `telemetry`, the result is
      `{}`.
- **Done when:** `cd platform && python -m pytest kernel app/tests/test_request_telemetry.py app/tests/test_api.py app/tests/test_access.py -q && lint-imports`
  is green.

### U6: Worker logging, providers and task spans

- **Module:** `platform/app`
- **Depends on:** U2
- **Files:** `platform/app/worker.py`, `platform/app/tests/test_worker_telemetry.py` (new).
- **Change:**
  - Set `celery.conf.worker_redirect_stdouts = False`.
  - Add receivers:
    - `setup_logging` → `configure_logging("worker", level=get_settings().log_level)`;
    - a new `worker_init` receiver and a `worker_process_init` receiver → `configure_telemetry("worker")`;
    - `before_task_publish(headers=...)` → `headers.update(capture())`;
    - `task_prerun`: read `afi_request_id` and `traceparent` from `task.request` (or
      `task.request.headers`). Enter `restored(...)` and
      `operation_span(f"task {bounded}", kind=CONSUMER, attributes={"afi.task": bounded, "afi.request_id": current_request_id()})`
      in an `ExitStack` stored by `task_id`;
    - `task_postrun(state=...)`: call `set_outcome("error")` when `state != "SUCCESS"`, close the
      stack, and call `record_measure("task", ...)`.
  - The bounded task name is a name registered on `celery.tasks` that does not start with `celery.`;
    otherwise it is `unregistered`.
  - Every receiver body is wrapped so that it never fails a task.
- **Tests:**
  - `test_task_run_has_span_and_minted_request_id`, using `ping.apply()`.
  - `test_publish_headers_carry_request_and_trace`.
  - `test_prerun_restores_carried_ids`.
  - `test_failed_task_outcome_error`: a throw-away task raising `ValueError(SENTINEL)`. The outcome is
    `error` and the sentinel is absent from the spans.
  - `test_celery_failure_text_never_logged` (G3):
    - route `setup_logging`'s handler to a buffer and run the failing task eagerly;
    - also emit a record on `celery.app.trace` with Celery's real failure template
      (`celery.app.trace.LOG_FAILURE`), dict args holding the sentinel, and `exc_info`;
    - assert that a record was captured, then that the sentinel is absent from the buffer and from
      every span.
  - `test_unknown_task_name_bounded`.
  - `test_setup_logging_receiver_installs_json_handler`.
  - `test_stdout_redirect_disabled`.
- **Done when:** `cd platform && python -m pytest app/tests/test_worker_telemetry.py app/tests/test_worker_events.py -q && lint-imports`
  is green.

### U11: Guard threads carry the caller's context

- **Module:** `platform/modules/inference`
- **Depends on:** U2. The tests use spans.
- **Files:** `platform/modules/inference/protection.py`, `platform/modules/inference/tests/test_protection_context.py` (new).
- **Change:**
  - In `GuardRunner._submit_and_wait` (`protection.py:195`), build the job as
    `_Job(functools.partial(contextvars.copy_context().run, fn))`. The worker thread then runs it in
    the submitter's context.
  - Nothing else changes. The refusal handling at `:149-160` stays as is.
- **Tests:**
  - `test_guard_thread_sees_request_and_trace`: inside `request_scope()` and an open `operation_span`,
    `GuardRunner.run(fn, call_deadline=...)` with an `fn` that reads `current_request_id()` and
    `current_ids()` returns the caller's values.
  - `test_guards_call_span_is_child`: when `fn` opens an `operation_span`, its parent is the caller's
    span.
  - All of `modules/inference/tests` stay green, including `test_guards_wiring.py` and its time bounds.
- **Done when:** `cd platform && python -m pytest modules/inference -q && lint-imports` is green.

### U12: Register tracing at every entry point

- **Module:** `platform/app`
- **Depends on:** U3a
- **Files:** `platform/app/__init__.py`, `platform/app/tests/test_contract_tracing.py` (new).
- **Change:** `app/__init__.py` holds a one-line docstring and
  `from kernel.telemetry import install_contract_tracing; install_contract_tracing()`. It runs before
  the body of every `app.*` entry point module.
- **Tests:**
  - A helper runs `subprocess.run([sys.executable, "-c", script], cwd=platform, env=os.environ.copy(), timeout=120)`
    for each entry in `("app.api", "app.worker", "app.voice", "app.cli")`.
  - The script imports the entry, then imports every `modules.<m>.contract` found by globbing
    `modules/*/contract.py`. It prints JSON with three things:
    - the eligible attributes that are not traced;
    - every `(holder module, attribute)` where a loaded module outside `modules.<m>` holds an object
      that `is` the `__wrapped__` original of a wrapped contract attribute;
    - the contract count.
  - `test_entry_points_trace_every_contract`: both lists are empty for each entry.
  - `test_no_foreign_module_binds_an_unwrapped_original`: also checks
    `modules.proc_or.adapters.http` and `modules.proc_contracts.adapters.http` by name.
  - `test_contract_count_matches_directories`: the count is not hard-coded.
- **Done when:** `cd platform && python -m pytest app/tests/test_contract_tracing.py -q && lint-imports`
  is green.

### U9: End-to-end trace and log privacy

- **Module:** `platform/app/tests`
- **Depends on:** U3a, U4, U5, U6, U10, U11, U12
- **Files:** `platform/app/tests/test_request_trace_end_to_end.py` (new), `platform/app/tests/test_log_privacy.py` (new).
- **Tests, `test_request_trace_end_to_end.py`:** inside `captured_telemetry()`, with the memory bus.
  - `test_one_request_one_trace_across_modules` (G14): `signed_in_client(app, monkeypatch, ["procurement_officer"])`,
    `GET /tenders/106/risk`, read the minted `x-request-id`. Assert:
    - there is exactly one SERVER span, `HTTP GET /tenders/{n}/risk`;
    - `proc_or.tender_risk` is its child;
    - a `proc_contracts.list_tenders` or `proc_contracts.list_plan` span descends from it;
    - all of these share one trace id;
    - the `afi.http` JSON line, captured with a `JsonFormatter` handler on a buffer, carries the minted
      request id and that trace id;
    - `recent_calls("proc_or")[0]` matches both.
  - `test_event_published_in_request_keeps_trace`: encode, decode, then deliver from another thread.
  - `test_end_to_end_privacy`: sentinels go in the query string, the path, the headers (including
    `X-Request-ID`) and a cookie. Each sentinel is absent from every span, point and line.
- **Tests, `test_log_privacy.py`:**
  - `test_ocr_reference_never_logged` (G3):
    - `configure_logging("api", stream=buf)`;
    - drive a refused OCR read whose `reference` holds the sentinel, using the refusal path from
      `modules/ocr/tests/test_guarantees.py` (no tesseract needed);
    - the buffer holds the `ocr read refused reference=%s ...` template and not the sentinel.
  - `test_log_calls_use_constant_templates`:
    - parse every `.py` under `kernel/`, `modules/` and `app/` with `ast`, excluding `tests/`
      directories;
    - match calls whose attribute is one of `debug info warning error exception critical` and whose
      receiver name contains `log` (`log`, `logger`, `_log`, `LOG`, `self._log`, `self.log`);
    - require their first positional argument to be a `str` `ast.Constant`. For `.log(level, msg, ...)`
      calls, check the second argument.
- **Done when:** `cd platform && python -m pytest -q && lint-imports` is green over the whole suite.

### U7b: Documentation

- **Module:** `docs/`
- **Depends on:** U7a, U9. It documents the final interfaces.
- **Files:** `docs/docker.md`, `docs/observability.md` (new).
- **Change:**
  - `docs/docker.md`: rows for the variables, and an "Observabilité" paragraph.
  - `docs/observability.md`, in French:
    - what is traced;
    - the rules G2 to G5 in plain words: templates only, minted ids, bounded names, no exception text;
    - how to follow a request:
      - read `x-request-id` in the response and find it in the logs;
      - or set `AFI_TELEMETRY_TRACES=console`;
      - or run `AFI_TELEMETRY_TRACES=otlp docker compose --profile observability up -d` and open
        `http://localhost:16686`;
    - metric names and attributes;
    - the #22 read surface and the logger namespaces;
    - the limits:
      - the window is per process;
      - threads other than GuardRunner produce orphan spans;
      - there are no SQL or HTTP client spans;
      - the 500 page built by Starlette outside the middleware carries no `x-request-id`.
- **Tests:** none.
- **Done when:** the files exist and `python -m pytest ops_tests -q` stays green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| (pre) | none | The dispatching session resolves the Jaeger digest for U7a. |
| 1 | U0, U1, U7a | No dependency. Disjoint files: `pyproject.toml`; the new `kernel/telemetry/` package and its tests; the compose files, the ops tests and `.env.example`. |
| (env) | none | The dispatching session reinstalls the venv for U0's packages. |
| 2 | U2, U3b, U10 | U2 needs U0 and U1; U3b and U10 need U1. Only U2 touches `kernel/telemetry/__init__.py` and `kernel/config.py`. U3b owns only `recent.py` and its test. U10 owns only the agent files. |
| 3 | U3a, U4, U5, U6, U11 | All need U2, and U3a also needs U3b. U3a owns `contracts.py`, `__init__.py`, `conftest.py` and its test. U4 owns `events.py`. U5 owns `asgi.py`, `api.py` and `voice.py`. U6 owns `worker.py`. U11 owns `protection.py`. |
| 4 | U12 | Needs U3a. |
| 5 | U9 | Needs U3a, U4, U5, U6, U10, U11 and U12. |
| 6 | U7b | Documents the final interfaces. |

## Test strategy

The three points of truth line up: each rule in the Approach (G1 to G14) names a test that asserts
the behaviour, and the code is checked against those tests.

- **Sentinel tests** follow the house pattern:
  - assert that something was captured first;
  - put sentinels in arguments, results, exception text (including exceptions raised during iteration
    and in async calls), paths, queries, headers, cookies, client request ids, event names and log
    arguments;
  - inspect the whole span (`text_of_span`), every metric point and every formatted line.
- **No network:** exporters default to `none`, tests use the SDK's in-memory exporter and reader, and
  the one OTLP test targets a closed loopback port.
- **No skips.**
- **Subprocesses** are used where a fresh interpreter is required: G1 (import order) and G6 (global
  provider).
- **Timing bounds** have wide margins: 2 s for 500 spans, and 0.5 ms per call against an expected
  0.02 ms.
- **The whole suite runs under the conftest hook,** so every existing test of every module exercises
  wrapped contracts. That is why U3a's done-when is the full suite.
- **Commands,** from `platform/`: `lint-imports`, `python -m pytest -q` and `python -m pytest ops_tests -q`.
- **No AFI data** is needed.
- **Manual only:** the Jaeger view and a real collector.

## Edge cases

- **Before any configure:** spans are non-recording but carry valid ids. `get_logger` attaches lazily.
  Metrics are a no-op.
- **Repeated configuration:** `worker_init` followed by `worker_process_init`, or `get_logger` followed
  by `configure_logging`. Marked handlers are replaced and the previous providers are shut down.
- **Carried request ids:** exactly 32 lowercase hex characters are kept. 31, 33, uppercase and non-hex
  are replaced. A client header is never read.
- **`traceparent`:** version `ff`, uppercase, zero ids and the wrong length are ignored.
- **Window:** 200 versus 201 calls. p95 with 0, 1, 20 and 100 calls. Limits 0, 1, 200 and 500.
- **Outcomes:** `StopIteration` and `GeneratorExit` give `ok`. `KeyboardInterrupt` and
  `CancelledError` give `cancelled`. An explicit `error` stays.
- **Iterator proxy:**
  - a proxy that is never iterated, then garbage collected, ends its span;
  - `close()` before exhaustion gives `ok`;
  - an error on the second `next` gives `error`.
- **Events:** a name with no exact subscription gives `unknown`. An envelope without `trace` decodes as
  it does today.
- **HTTP:** a 404 gives `unmatched`. A 500 built by Starlette's `ServerErrorMiddleware` has no
  `x-request-id`; this is documented.
- **Contracts:**
  - contracts made only of re-exports (`grounding`, `proc_rules`) are traced, but kernel re-exports are
    not;
  - `proc_legal` never captures `proc_legal_assistant`;
  - an `lru_cache` re-export keeps `cache_clear`;
  - a monkeypatched contract attribute replaces the wrapper.
- **Uvicorn reconfiguring later:** if uvicorn reconfigured logging after the lifespan (it does not
  today), `test_uvicorn_error_handler_replaced` pins the current behaviour.

## Project rules

- **Numbers from code.** Not touched. Durations and p95 are computed in code.
- **Humans decide.** Not touched. Telemetry only observes.
- **Data protection.** This is the core of the change:
  - logs carry templates only (G3);
  - spans carry bounded, allowlisted, non-textual values and never exception text (G2, G4);
  - request ids are minted by the server (G5);
  - uvicorn's raw access and error output is replaced (G3);
  - FastAPI's native telemetry is off (G6);
  - exporters are off by default and send only to an endpoint the operator sets. Nothing reaches a
    model.
- **Model calls through `inference`.** Not touched. Their contract calls get spans with no task text.
- **No cross-module import outside `contract.py`.** There is no new cross-module import.
  - `kernel.telemetry` is imported by `app`, `conftest.py`, `modules/agent/isolation.py` and
    `modules/inference/protection.py`. The last one uses only `contextvars`.
  - The import hook matches module names as strings and imports no module, so import-linter contract 2
    (`pyproject.toml:98`) holds.
- **Secrets.** The OTLP headers are read only by the exporter, from the environment.
- **Languages.** The doc is in French and the code in English. There is no user-facing text.
- **Citations.** Not touched.

## Interaction surface

- **`kernel.telemetry` importers:** `get_logger` and `timed` keep their signatures. The callers are
  listed in Current state. Output becomes template-only JSON lines. Nothing parses the old format.
- **Every contract attribute** becomes a wrapper at import time, through the hook. These are
  preserved:
  - signatures (`__wrapped__`);
  - coroutine-ness;
  - context-manager behaviour;
  - iterator `isinstance`;
  - `lru_cache` methods;
  - monkeypatching;
  - the FastAPI dependency `identity.current_user` (`modules/proc_contracts/adapters/http.py:49`);
  - livekit's `entrypoint_fnc` (`app/voice_agent.py:39`);
  - `modules/guards/tests/test_contract.py:253` (`inspect.isfunction` over `__all__`). The full suite
    under the hook (U3a) checks it.
- **Hot paths** each gain a span: `j120_milestones` per row
  (`modules/proc_importers/adapters/tracking_xlsx.py:167,279`), `rules.*` per lot
  (`modules/proc_contracts/service.py:497-511`) and `guards.redact_personal_data` per piece
  (`modules/dalila_sources/indexing.py:126,141,160`). That costs a few microseconds with exporters off.
- **Event envelope:** an optional key, ignored by older consumers.
- **Entry points:**
  - `app/__init__.py` gains an import-time side effect: it installs the hook.
  - The api and voice lifespans configure telemetry first.
  - The worker gains six receivers and no longer redirects stdout.
  - `app/healthcheck.py:110`'s `send_task` gains trace headers.
- **Tests:** a conftest hook and an autouse restore fixture. Tests that enter app lifespans now
  configure telemetry, and the fixture undoes it.
- **Schema, roles, screens:** none.
- **Docker:** an opt-in `jaeger` service and env defaults. The smoke script, the `images` job and the
  fresh-machine path start no new service.
- **Related issues:**
  - #20 can read `current_ids()`.
  - #22 reads `recent_calls`, `module_stats`, `traced_modules` and the logger namespaces.
  - #23 is unaffected.

## Risks and open questions

- No BLOCKING question.
- **Non-blocking, U0:** the OTLP exporter 1.45.x with `protobuf 6.33.6` is checked at the reinstall.
  If they conflict, the dispatching session stops before wave 2. The fallback is to move the exporter
  to an `otel` extra and have `otlp` fail clearly at startup.
- **Non-blocking, U7a:** the dispatching session resolves the Jaeger digest. Without it, the service is
  omitted, and the console exporter is the documented way to view traces.
- **Non-blocking, U10:** if an agent test asserts a fully empty context, stop and report.
- **Non-blocking, other threads:** threads other than `GuardRunner` that start without a context copy
  produce orphan root spans. This is a correlation gap, not a privacy one, and it is documented.
- **Non-blocking, log detail:** templates without arguments lose the counts and ids that some lines
  carried in their arguments. Spans, metrics and the recent-calls store carry the numbers instead. Log
  volume rises, because `modules.*` INFO lines now reach stderr.
- **Open blocker issues:** none. #2 is closed.

## Verification

1. **Gates,** from `platform/`: `lint-imports`, `python -m pytest -q` and `python -m pytest ops_tests -q`.
2. **Without Docker:** run `AFI_TELEMETRY_TRACES=console uvicorn app.api:app --port 8000`, sign in and
   request a tender's risk.
   - The response has `x-request-id`.
   - Stdout shows one trace: the server span, then `proc_or.tender_risk`, then `proc_contracts.*`.
   - Stderr shows JSON lines with that `request_id` and `trace_id`, templates only, and no query
     string.
   - Sending your own `X-Request-ID` changes nothing.
3. **With Docker:** run `AFI_TELEMETRY_TRACES=otlp docker compose --profile observability up -d`, make
   the same request, and open `http://localhost:16686`, service `afi-api`. `scripts/docker/smoke.sh`
   without the profile is unchanged.
4. **Regressions to watch:**
   - a log line that holds a value;
   - a span name outside `<module>.<function>`, `HTTP <method> <template>`, `task <name>` and
     `event deliver`;
   - uvicorn printing its own lines;
   - p95 rising.

## Out of scope

- Langfuse (#20).
- Admin pages, the runtime log level and cross-process aggregation (#22).
- Concurrency and cost (#23).
- OTLP log export.
- SQL, Redis and HTTP client instrumentation.
- WebSocket scopes.
- Context propagation into threads other than `GuardRunner`.
- Exemplars and sampling ratios.

## Design review

Round 1: Codex `gpt-6.1-sol` at effort `max`. The rulings 19-B1 to 19-B7 come from the coordinator.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT

### Raised and fixed

- **Logs printed formatted messages (19-B1).**
  - Raised:
    - the draft used `record.getMessage()` (draft Plan:224);
    - that would print `request.reference` from `modules/ocr/service.py:122,126-129`, and Celery's
      exception text;
    - uvicorn's own error handler (draft Plan:416) would print exception messages.
  - Fixed:
    - lines now carry the template (`record.msg`) only: no args, exception text, stack or extra, and
      `event` is the file and line;
    - a constant-template rule over all platform log calls is enforced by an AST test, and
      `kernel/config.py:224` is fixed;
    - uvicorn's three loggers lose their handlers and the access log is disabled;
    - Celery's stdout redirect is off;
    - new tests cover the OCR reference sentinel (U9), the Celery failure sentinel (U6) and the uvicorn
      error handler (U1).
- **Exceptions recorded during generator activation (19-B2).**
  - Raised: `trace.use_span` (draft Plan:638) records exceptions by default.
  - Fixed: every start and activation now passes `record_exception=False, set_status_on_exception=False`.
    Status is ERROR with no description and the class only. `StopIteration` and `GeneratorExit` are not
    errors. Sentinel tests cover iteration errors.
- **Untrusted names (19-B3).**
  - Raised:
    - a client-chosen `X-Request-ID` passed the draft regex (draft Plan:175, :912);
    - the raw HTTP method reached span names and messages (draft Plan:732);
    - arbitrary event names reached spans (draft Plan:698; `kernel/events.py:98-99` accepts any
      non-empty name).
  - Fixed:
    - ids are now minted server side, and carried ids must be 32 lowercase hex;
    - the method is bounded to seven values or `OTHER` everywhere;
    - event names are used only when exactly subscribed, otherwise `unknown`.
- **Coverage gaps (19-B4).**
  - Raised:
    - a custom iterator was missed (draft Plan:637; `_ChunkStream` at `modules/inference/service.py:509,625`);
    - `lru_cache` re-exports such as `get_voice_settings` were missed;
    - GuardRunner threads lose the caller's context (`modules/inference/protection.py:149-160,195`).
  - Fixed:
    - `_ChunkStream` and other custom iterators are now proxied, keeping iteration time and failures in
      the span;
    - eligibility is now `callable()` minus classes and typing constructs, with `cache_clear` forwarded;
    - U11 copies the context per guard job, with a test that the request id and trace id survive into
      a guards call.
- **`ok` overwrote `error` (19-B5, draft Plan:542).** The outcome is now sticky (`set_outcome`), with
  tests in U2, U4 and U6.
- **28 contract edits, and registration had to precede bound imports (19-B6).**
  - Raised: adapters bind contract names at import (`modules/proc_or/adapters/http.py:6`,
    `modules/proc_contracts/adapters/http.py:13`).
  - Fixed:
    - U8a, U8b and U8c are removed;
    - tracing is registered once, by an import hook installed in `app/__init__.py` (U12) and at the
      top of `conftest.py` (U3a);
    - a subprocess test per entry point asserts that every contract is wrapped and that no foreign
      module, adapters included, holds an unwrapped original.
- **FastAPI floor bump (19-B7).** The floor stays `>=0.115`. `telemetry=` is passed only after a
  capability check, which has its own test.
- **Jaeger failed five compose checks (draft Plan:470; `ops_tests/test_compose.py:71`, `:263`).**
  - U7a now owns `test_compose.py` and adds an `OPT_IN` rule set: an allowed profile, no dependants and
    no health-check requirement.
  - The digest pin and the `${AFI_BIND_ADDRESS}` port form stay under the existing checkers.
  - The digest comes from the dispatching session.
- **Units over five files.** U7 is split into U7a (compose) and U7b (docs). `conftest.py` moved from U2
  to U3a. U3 is split into U3a (wrapper and hook) and U3b (store). The waves are re-derived.

### Applied as an interpretation

- **19-B4, "iterator/iterable".**
  - Applied: generators and non-builtin iterators (anything with `__next__`, like `_ChunkStream`) are
    wrapped.
  - Not wrapped: iterables that are not iterators (lists, dicts, and Pydantic models, which all define
    `__iter__`) are returned unchanged.
  - Why: proxying them would change the type of most contract results, and iterating them runs no
    contract code after the call returns.
  - Pinned by `test_builtin_iterables_returned_unchanged`.
- **19-B6, placement.**
  - The ruling lists `app/api.py`, `app/worker.py`, `app/voice.py` and the CLI entries. The single
    registration lives in `app/__init__.py` instead.
  - Why: Python runs the package `__init__` before the body of each of those modules, so no adapter or
    router import can precede it, and a future entry point cannot forget it.
  - Proof: U12's subprocess test checks the ordering for `app.api`, `app.worker`, `app.voice` and
    `app.cli`.
  - If the coordinator prefers explicit calls, adding `install_contract_tracing()` as the first
    statement of each of those four files is a drop-in change. The call is idempotent, and U12's test
    does not change.

### Raised and rejected

- None.

### Could not be checked

- The Jaeger image digest and its default configuration. The dispatching session resolves them before
  wave 1.

### Decision-maker rulings after audit round 2 (final; these win over older text)

- **R2-1 (both, blocker): third-party log records carry no text at all.** Template-only output is kept for the platform's own loggers (`modules.*`, `kernel.*`, `app.*`), where the AST test guarantees constant templates. For every other logger (uvicorn, starlette, celery, kombu, sqlalchemy, httpx, any library), the JSON line carries only the logger name, level, and the exception class when there is one: never `record.msg`, never args, never a traceback. Tests: a Uvicorn lifespan failure whose exception holds a sentinel, and Celery's control shutdown message with a sentinel, never reach stderr or an exporter. Also own `platform/modules/ocr/service.py` and change its log calls at :122/:134 to pass no caller-supplied value (a count or a reason code instead), so no record object holds the reference.
- **R2-2 (both, major): install the hook from `platform/modules/__init__.py`.** The `modules` package initialiser runs before any `modules.<m>` import on every launch path (app entry points, `python -m modules.<m>` command lines, Celery, scripts, tests), so `install_contract_tracing()` goes there (the kernel is importable from modules; the import rules allow it). `app/__init__.py` and conftest no longer need it, or keep it as an idempotent second call. U12's test runs fresh interpreters for the four app entry points AND for each `modules/*/__main__.py` command line (import only, `--help` or equivalent), asserting every loaded contract is wrapped.
- **R2-3 (audit, major): Compose profile rule.** U7a also updates the profile check at `ops_tests/test_compose.py:192` to allow exactly the `observability` profile on exactly the `jaeger` service (digest-pinned `docker.io/jaegertracing/jaeger:2.1.0@sha256:778b0f45d1cb4f94abcfdb86e5ad83155e16c0bce86d5fc2b6bb1cbd5b7386bc`), keeping `load`'s rule unchanged.
- **R2-4 (audit, major): stronger privacy probes.** Add a valid 32-hex client `X-Request-ID` (must still be ignored and replaced by a minted id) and a probe of FastAPI's native telemetry covering logs, metrics and a request-body sentinel on a POST route, not only spans on `/health`.
- **R2-5 (audit, minor): healthcheck propagation claim removed.** The standalone healthcheck producer is out of scope; the plan no longer claims it propagates trace headers.
- **R2-6 (audit, minor):** split U1 so no unit touches more than five paths.
