# Wire guards into the inference pipeline: redaction, outbound scan and egress log on every external call

- **Issue:** #98 (kata `bbr5`)
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/inference`, `platform/kernel/config.py` (three settings). `platform/modules/guards` is called through `modules.guards.contract` only and is not edited.
- **Plan item:** `docs/PLAN.md` wave 1, "socle minimal" (`inference` + `guards`); S1-04 follow-up
- **Date:** 2026-11-27
- **Base branch:** `origin/issue-6-data-protection-guards-module` (pull request #101, open, itself rebased on `origin/main` at f5fa918). This branch, `issue-98-wire-guards-into-inference`, is **stacked on #101**. Its pull request targets `main` once #101 is merged, or is rebased onto `main` then. It must not be merged before #101.
- **Worktree:** `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-98-wire-guards-into-inference`

## Context

`inference` is the only door to a model, and `guards` is the only code that knows how to remove personal data, recognise confidential values, pseudonymise and keep the egress log. The two were built at the same time (#5 and #6) and never joined. Today, a public or internal call to an external provider sends the caller's text exactly as given. If that text holds a national ID number or a dinar amount, nothing removes it, and nothing records that anything left AFI.

This issue joins them inside the inference service. Every call to a destination that is not local now goes through four steps before sending:

1. Personal data is redacted.
2. Values are optionally pseudonymised.
3. The outbound scan runs on the exact strings that will be sent.
4. An egress record is written. Nothing is sent if the record cannot be written.

A scan refusal removes that destination, the way a model without the clearance is removed. The chain can then fall back to a local model, and otherwise the call is refused. Calls to a local destination are neither scanned nor recorded, because nothing leaves AFI. The plan makes that "local" claim hold at connection time, not only in configuration.

The repository is public. Every test value in this plan is an obviously fake marker. Data is described by its shape only.

## Rulings taken before planning (decisions, not open questions)

1. The wiring lives in `inference`. It calls guards only through `modules.guards.contract`, and guards' code changes only for a real defect. None was found (see Risks).
2. Every call whose destination is not local goes through redaction, the scan on the exact outbound text, and an egress record written before sending. A scan refusal is handled like a non-eligible model. If the egress record fails, nothing is sent to that destination. Local destinations are neither scanned nor recorded.
3. G1 to G13 of inference still hold, and their tests still pass. One whole-call deadline covers guards' work and its database writes.
4. Pseudonymisation is off by default and switched on per task in the registry. A pseudonymised text never declares a level below `internal`, the scan still runs on it, and `personal` is always refused. `stream` on a pseudonymising task is refused with a clear error.
5. Done when: a leak test through the fake provider server, on generate, decide, embed and stream, shows that no marker reaches the provider. It also shows that the egress log has exactly one record for a call that left, carrying provider, level and replaced count, never the payload.
6. Embed texts are scanned like any other outbound text.
7. A redacted or pseudonymised call never reads or writes a cache entry keyed on text other than what was sent. Confidential and personal data are never cached.

## Current state

**The inference call path** (`platform/modules/inference/service.py`):
- `_serve` (`service.py:247-292`) does the following, in order:
  - runs `gate` (`:251`);
  - checks cacheability and computes the cache key from `request.model_dump_json()` (`:258-263`);
  - calls `run_chain` with a per-operation attempt factory (`:277-279`);
  - records the attempts (`:281`);
  - writes the cache (`:290-291`).
- The attempt factories build the `ChatCall` / `EmbedCall` from the caller's request and call the adapter directly. Nothing runs between building the call and sending it.
  - `_generate_attempt` is at `:173-181`.
  - `_decide_attempt` is at `:184-215`. It appends the `instruction(options, mode)` message at `:194`, parses at `:200-209`, and `from_verbalized` receives the options at `:208`.
  - `_embed_attempt` is at `:218-230`.
- `stream` (`service.py:397-430`) has its own inline attempt that builds the `ChatCall` (`:409-421`).
- Nothing in `platform/modules/inference` imports guards. The only mention is the docstring at `contract.py:9`.

**The gate** (`gate.py:41-54`) is pure. It returns the eligible chain and `require_local = level not in ("public", "internal")` (`gate.py:54`).
- Effective clearance comes from `locality.effective_clearance` (`locality.py:98-114`): `fake` keeps its declared clearance (`:107`), a provider outside `LOCAL_PROVIDERS` is capped at `internal` (`:109-110`), and a local provider keeps its clearance only for a host local by name (`:111-113`).
- `LOCAL_PROVIDERS = frozenset({"ollama","fake"})` (`contract.py:44`).

**`require_local` is the only connection-time locality check.**
- `GuardedHttpClient.post` resolves the host and then calls `_check_destination` (`adapters/http_client.py:280-288`, `:376-387`). That raises `ProviderError("not_local")` before connecting when `require_local` is true and the resolved addresses are not local.
- For a public or internal call, `require_local` is false today (`gate.py:54`). An `ollama` host that is local by name but resolves elsewhere is therefore not checked for such a call.

**What goes on the wire.**
- Caller-controlled text is only `messages[].content` and the embed `input` texts (`adapters/openai_compat.py:194-203` for chat, `:230-243` for stream, `:330` for embed).
- Roles are the contract literal (`contract.py:94-97`), and the model name comes from the registry.
- Decide options reach the wire only inside the instruction message (`decisions.py:31-43`).
- The adapter serialises once per attempt and never retries (`openai_compat.py` `_post`).

**Retry and fallback** live in `run_chain` (`resilience.py:70-125`).
- A non-retryable kind goes straight to the next model (`:119-120`).
- `RETRYABLE = {connect, timeout, rate_limited, server}` (`adapters/base.py:20`).
- `ErrorKind` is a closed literal (`adapters/base.py:16-19`).

**The cache.**
- The key is a sha256 over operation, registry fingerprint and the request JSON (`cache.py:35-42`).
- `cacheable` admits only public and internal (`cache.py:25-32`).
- The fingerprint covers the TaskSpec and the chain's ModelEntries (`registry.py:113-120`).

**The meter.**
- `MeterRow.error_kind` is a free `str | None` (`meter.py:45`).
- The SQL column is `String(32)` with no CHECK constraint (`migrations/inference_0002_calls.py:34-55`).
- `Outcome` is a closed literal (`meter.py:25`).

**The registry.**
- A task entry is `_RawTask(TaskSpec)` with `extra="forbid"` (`registry.py:77-78`), rebuilt as `TaskSpec(**t.model_dump())` (`registry.py:206`).
- `TaskSpec` has `task, operation, priority, model, fallbacks` (`contract.py:239-252`).

**Request models.**
- `GenerateRequest` (`contract.py:100-107`), `DecideRequest` (`:110-125`) and `EmbedRequest` (`:128-134`) derive from `_PrivateModel` (`:60-91`), which hides input in validation errors.
- `PolicyBlocked(task, level, clearance)` has a fixed message (`contract.py:290-297`).

**Guards: the functions this issue calls.**
- `redact_personal_data` replaces personal kinds only (`[CIN] [RNE] [PHONE] [EMAIL] [NAME]`). It never touches amounts or bidder names (`guards/scanner.py:90-134`), and it raises `GuardsRefused` when it does not converge within 3 passes.
- `scan_outbound` is pure CPU and never raises (`guards/service.py:159-178`).
  - The resulting level is the highest of the declared level and each finding. Personal kinds (cin, rne, phone, email, person_name) make the level `personal`. Amount, bidder_name and confidential_document_id make it `confidential` (`guards/scanner.py:75-87`, `guards/detectors.py:26-27`).
  - Bidder names, person names and document ids are recognised only when given in the known lists. Amounts and identifier patterns are recognised without them.
- `pseudonymise` makes one store transaction of 6 statements and needs a non-empty `scope`. It neutralises placeholder-shaped input (`guards/pseudonyms.py:27-29`, `:35-87`).
- `restore` makes one store transaction and only puts back the issue's own placeholders. It raises `MappingNotFound` on a mismatch (`guards/pseudonyms.py:89-95`).
- `payload_digest` reads the key from the store on every call, with no in-memory cache, and refuses input over 1,000,000 characters (`guards/service.py:110-117`).
- `record_egress` runs the identifier detector over `task`, `provider` and `model`, then makes one insert (`guards/service.py:181-191`).
- `EgressRecord` (`guards/contract.py:182-194`):
  - `model` must match `EGRESS_MODEL_PATTERN` and contain no run of 5 or more digits (`:46`, `:79-87`);
  - `task` must match `EGRESS_TASK_PATTERN` (`:44`);
  - `mapping_id` must be a canonical UUID or None;
  - `at` must be timezone-aware.
- Every store method is bounded at **18 s** worst case (guards README "Borne de temps de la base"). Guards has no deadline parameter and no asynchronous API, and its functions block the calling thread.
- Guards' plan, R15, says to record before sending and to send nothing when recording fails. It says enforcing this "belongs to #98" (`docs/plans/2026-11-27-issue-6-data-protection-guards-module.md` R15). The level a pseudonymised text may declare is left to this issue (same plan, notes for #98).

**Test infrastructure.**
- `FakeHTTPServer` records every request with headers, body and parsed JSON (`inference/tests/fake_http_server.py:24`, `:114`, `:198`).
- `openai_fixtures.build_runtime` builds real adapters over the fake servers (`inference/tests/openai_fixtures.py:118-143`). `test_guarantees.World.runtime` uses it (`test_guarantees.py:76-79`).
- The fake server listens on `127.0.0.1`. Provider `lunaroute` is outside `LOCAL_PROVIDERS`, so a `lunaroute` model pointed at it is external, and an `ollama` model pointed at it is local.
- `NetworkAudit` watches `socket.getaddrinfo` and `connect`. It does not see libpq (`inference/tests/netaudit.py` docstring).
- Deadline tests use the real clock with `BUDGETS = {attempt_s 0.6, call_s 1.5}` and `BOUND = call_s + 1.0` (`test_guarantees.py:100-108`, `:365-385`).
- `test_service.py:471-477` asserts that the fake adapter receives `require_local` `[False, False, True]` for public, internal and confidential. `test_gate.py:128-133` asserts the same for the gate.

**Import rules.**
- Contract 1 in `platform/pyproject.toml:56-82` allows `modules.** -> modules.*.contract` only.
- Test packages are inside the module trees, so an inference test **cannot** import `modules.guards.service`, `use_store` or `MemoryStore`.
- `lint-imports` also runs from `app/tests/test_architecture.py:4-12`.
- No caller of `modules.inference.contract` or of `modules.guards.contract` exists outside these two modules. The only exception is `guards/tests/test_contract.py:13`, which imports `TASK_NAME_PATTERN`.

**What does not exist:**
- No outbound-text hook between `ChatCall` / `EmbedCall` and `json.dumps`. Chat and stream bodies are built separately (`openai_compat.py:194`, `:233`).
- No per-task flag in `TaskSpec` and no `INFERENCE_GUARDS_*` setting.
- No way for an inference test to substitute guards' store. Guards' `use_store` and `MemoryStore` sit outside the contract.
- No error kind for a guard refusal, no leak test in inference, no egress assertion helper.
- No field on the request models that carries known bidder names, person names or references. The scanner cannot recognise a bidder name it is not given.
- No length cap on message contents or embed texts in the inference contract. Guards caps each scan input at 200,000 characters.

## Approach

### A. Where a destination is "local" (one predicate, checked twice)

`is_local_destination(rt, entry)` is true exactly when `effective_clearance("confidential", entry.provider, rt.base_urls.get(entry.provider), local_hosts) == "confidential"`. This is the predicate `runtime.describe` already uses (`runtime.py:156-160`).
- It is true for `ollama` at a host local by name, and for `fake` (an in-process test double that opens no socket).
- It is false for `lunaroute`, whatever its address, and for any `ollama` host that is not local.

**Rule L1 (connection-time locality):** an attempt that skips the guards because its destination is local is sent with `require_local=True`, unless its provider is `fake`. The HTTP client therefore refuses (`not_local`, before connecting) any address that does not resolve local. The unscanned text can reach only an address verified local at connection time.
- The gate's own `require_local` (`gate.py:54`) is unchanged.
- The per-attempt flag is `gated.require_local or (local and provider != "fake")`.
- The two existing tests on the flag (`test_service.py:471`, `test_gate.py:128`) still pass, because both use `fake`.
- Test: `test_guards_wiring.py::test_local_by_name_resolving_remote_sends_nothing_even_when_public`. A public call to `ollama` configured as `localhost`, with a resolver that answers a public address, gets `not_local` and zero requests. Today the same call would be sent.

### B. The protection pipeline (new file `modules/inference/protection.py`)

One `CallProtection` object is built per call, after the gate. It is used only when the chain reaches a non-local model.

**1. Sources.** The texts the caller supplied, in order:
- each message content (generate, decide, stream);
- each decide option;
- each embed text.

Code-owned text, such as the decide instruction template, is not a source.

**2. Transform**, once per call and memoised, done the first time a non-local model is reached:
- **Redaction.** `redact_personal_data(source, known_names)` runs on every source. `known_names` is the request's `known.persons` when the task does not pseudonymise, and `[]` when it does, so that person names get restorable placeholders. The scan below still checks `known.persons`.
- **Pseudonymisation**, only when `TaskSpec.pseudonymise` is true. `pseudonymise(PseudonymiseRequest(text=redacted, scope=known.scope or trace_id, known_bidders, known_persons, known_references))` runs on every redacted source. The returned `PseudonymisedText` objects are kept, in source order.
- `replaced` is the sum of `RedactionResult.removed` counts plus the sum of `len(issued.pseudonyms)` over all sources.
- `mapping_id` is the common `mapping_id` of the issued texts. If they disagree, the transform fails with `guard_refused`.

**3. Build, per model and memoised by model id.** The service passes a builder that turns the transformed sources into the exact outbound object for this model:
- for chat, the list of `ChatMessage`. The decide instruction is built from the **transformed** options, with this model's mode;
- for embed, the list of texts.

The resulting strings are frozen in a tuple. The adapter call is built from those same string objects, and nothing is rebuilt between the scan and the send.

**4. Scan, per model and memoised by model id.** `scan_outbound(OutboundScanRequest(...))` runs with these arguments:

| Argument | Value |
| --- | --- |
| `text` | each outbound string, as described below |
| `task` | `spec.task` |
| `model` | `entry.id` |
| `clearance` | the model's effective clearance |
| `level` | the declared level, defined below |
| `known_bidders` | `known.bidders` |
| `known_names` | `known.persons` |
| `confidential_document_ids` | `known.references` |

- Each outbound string is scanned: every message content, including the instruction, and every embed text.
- For chat with more than one message, `"\n".join(contents)` is also scanned, so that a value split across two messages is seen.
- The destination is allowed only if every scan allows.
- **Declared level:**
  - the gate's level when the task does not pseudonymise;
  - `highest_level([gate level, "internal"])` when it does (**Rule P1**). This reads ruling 4 literally: the floor is `internal`, and a confidential request stays confidential. The gate has already removed every external model for such a request, so the golden rule "confidential never goes to an external model" is untouched. `personal` is refused by the gate before this point, and by the scanner if found.
- **On refusal**, the attempt raises `ProviderError("scan_refused")`, which is not retryable. The scan levels and clearance are kept for the final error.

**5. Record, before every send.** This step runs on each attempt, retries included, right before the adapter call:
- `payload_digest(canonical)` where `canonical = json.dumps([[role, content], ...] or [texts...], ensure_ascii=False, separators=(",", ":"))` over the frozen outbound strings;
- then `record_egress(EgressRecord(...))` with these fields:

| Field | Value |
| --- | --- |
| `at` | `datetime.now(timezone.utc)` |
| `task` | `spec.task` |
| `provider` | `entry.provider` |
| `model` | `entry.id` |
| `level` | the scan's level |
| `mapping_id` | from step 2 |
| `findings` | the sorted finding kinds |
| `blocked` | `False` |
| `replaced` | from step 2 |
| `payload_digest` | the digest computed above |

- The adapter is called only after `record_egress` has returned. Any failure raises `ProviderError("guard_unavailable")`, or `ProviderError("guard_refused")` for a `GuardsRefused` or validation failure, and nothing is sent.
- **Rule E1:** one egress record per send to a non-local destination, written before that send. A call served on its first attempt leaves exactly one record. A retried send leaves one record per send. A call that never left leaves none.

**6. Restore** (generate only, pseudonymising tasks only). The reply text goes through `restore(text, issued)` once for each issued text, in source order. Each issue restores only its own placeholders, and placeholders are stable within one scope.
- A restore failure raises `ProviderError("guard_unavailable")` inside the attempt. That reply is discarded, nothing is returned to the caller, and the chain moves on.
- Decide needs no restore. The choice is computed by code from labels and mapped back by index to the **original** options. `from_verbalized` receives the options that were sent; `choose` receives the original ones.
- Embed needs no restore.

**Why scan-refused destinations are found lazily inside the chain rather than before it.** Doing it lazily avoids pseudonymisation writes and scans for external fallbacks when a local primary serves the call. Inside the chain, a `scan_refused` attempt is non-retryable and moves to the next model, which matches "treated like a non-eligible model".

**End of chain:**
- If every attempt failed with `scan_refused`, the service raises `PolicyBlocked(task, level=<highest scan level>, clearance=<highest effective clearance among the refused models>)` and hands the `blocked` row to the meter on the exception path, as for a gate refusal.
- Mixed failures raise `NoModelAvailable`, as today.

### C. Bounding guards' time inside the call deadline (Rule T1)

Guards' functions are synchronous and their store calls can block for up to 18 s. Every guards call made by inference therefore runs through `GuardRunner`, in `protection.py`:
- It has a fixed pool of `INFERENCE_GUARDS_WORKERS` daemon threads (default 4). There is no queue: when no worker is free, the call fails at once with `guard_unavailable`.
- The caller waits at most `limit = min(INFERENCE_GUARDS_TIMEOUT_S (default 2.0), attempt_budget.deadline - now, call_deadline - now)`. A limit at or below zero fails without running anything.
- On a timeout, the caller stops waiting and gets `guard_unavailable`, and nothing is sent. The abandoned job finishes on its worker within guards' own 18 s store bound.
- On a timeout or a `GuardsUnavailable`, a breaker opens for `INFERENCE_GUARDS_BREAKER_S` (default 30). While it is open, every non-local attempt fails at once with `guard_unavailable` without calling guards. Local models are unaffected.
- A scan refusal or a `GuardsRefused` never opens the breaker.

So the whole-call deadline (G7: return before deadline + 1 s) covers guards' CPU work and its database writes, without weakening G1 or G7. Pure guards work (redact, scan) runs through the runner too, so even CPU time cannot hold the caller past its limit.

**Known consequence, stated rather than hidden:** a `record_egress` that times out on the caller's side can still commit afterwards. The egress log can then hold a record for a send that did not happen. It can over-report and never under-report, since nothing is sent unless `record_egress` returned. The README states this.

### D. Refusal paths and I/O (Rule G1, extended)

- **A gate refusal** (`PolicyBlocked`, `UnknownTask`, `OperationMismatch`, including the new stream refusal) does no I/O at all. This is unchanged and still covered by `test_guarantees.py::test_refusal_path_is_free_of_network_io`.
- **A scan refusal on a task that does not pseudonymise** does no network or database I/O. Redaction and scan are pure. The store-backed functions (pseudonymise, restore, digest, record) are not called, and nothing is sent. This is G1b, tested by `test_guards_wiring.py::test_scan_refusal_does_no_io`, which asserts zero store-function calls on the port, zero server requests and no socket events.
- **A scan refusal on a pseudonymising task** comes after the pseudonymise write that produced the scanned text. That write is the only I/O on that path. It is bounded by T1, and it is stated in the README.

### E. Cache (Rule K1)

The cache is read and written only when the existing rule holds (public or internal; generate at temperature 0, decide, embed; never stream) **and** all of the following hold:
- the task does not pseudonymise;
- the request carries no known values (`known` is None or all its lists are empty);
- either no model in the eligible chain is non-local, or redaction of every source replaces nothing.

That last redaction check runs before the cache read through `GuardRunner`, bounded by the call deadline, and its result is memoised for the attempts.

Under K1, the text sent to any destination equals the request text, so the key cannot name different text from what was sent. The key stays `cache_key(operation, fingerprint, request.model_dump_json(exclude={"known"}))`, with `known` excluded so that no digest of known names reaches Redis. The registry fingerprint now includes `pseudonymise`, so existing keys change once. Confidential and personal requests never reach the cache, as before (G5).

### F. Contract, registry and gate additions

- **Request field.** `KnownValues(_PrivateModel)`, in `inference/contract.py`, has these fields:
  - `scope: str | None` (1 to 200 characters);
  - `bidders`, `persons`, `references: list[str]`, each with `Field(default_factory=list, repr=False)`.

  `GenerateRequest`, `DecideRequest` and `EmbedRequest` gain `known: KnownValues | None = Field(None, repr=False)`. Guards enforces the limits of 500 values and 200 characters: an over-limit list makes the scan refuse with `known_values_over_limit`, which fails closed.
- **Task flag.** `TaskSpec.pseudonymise: bool = False`. The YAML key is `pseudonymise`, and its absence means off. The shipped `registry.yaml` is unchanged, so every shipped task stays off. The test task lives in the tests' own registry.
- **Error kinds.** `ErrorKind` gains `"scan_refused"`, `"guard_refused"` and `"guard_unavailable"`, none of them in `RETRYABLE`. No migration is needed (`error_kind` is `String(32)`, with no CHECK).
- **Registry check (fail at start, not per call).** A model whose provider is not `fake` must have an `id` matching `EGRESS_MODEL_PATTERN` with no run of 5 or more digits, and every task name must match `EGRESS_TASK_PATTERN`. Both constants come from `modules.guards.contract`. Otherwise `load_registry` raises `RegistryError`. This stops a registry that could never write an egress record.
- **Stream refusal.** The gate raises `OperationMismatch("task 'x' pseudonymises its text and cannot stream")` for `operation == "stream"` on a pseudonymising task, before choosing models. It is pure and does no I/O. Streaming with restoration is a follow-up.
- **Settings.** `InferenceSettings.guards_timeout_s: float = 2.0` (>0), `guards_breaker_s: float = 30.0` (>=0) and `guards_workers: int = 4` (1 to 32). Their environment names are `INFERENCE_GUARDS_TIMEOUT_S`, `INFERENCE_GUARDS_BREAKER_S` and `INFERENCE_GUARDS_WORKERS`.

### G. The guards port, and how tests reach it without breaking the import rules

`protection.py` defines a `GuardsPort` protocol (`redact`, `scan`, `pseudonymise`, `restore`, `digest`, `record`) and `ContractGuards`, the production implementation. `ContractGuards` delegates each method to `modules.guards.contract`.
- `Runtime` gains `guards: GuardsPort` and `guard_runner: GuardRunner`. `build_runtime(..., guards=None)` uses `ContractGuards()`.
- Tests inject `tests/guards_double.py::MemoryGuards`:
  - `redact` and `scan` call the **real** guards contract, which is pure and needs no store;
  - `digest` is an HMAC with a fixed test key;
  - `record` appends to a list;
  - `pseudonymise` and `restore` use an in-memory map over the known values plus a constructor list of amount strings;
  - it has failure switches and per-method call counters.
- `openai_fixtures.build_runtime` defaults to `MemoryGuards()`, so existing HTTP tests run without PostgreSQL.
- The real store path is covered by `test_guards_wiring_sql.py`, marked `integration`, through `ContractGuards` and the CI database. The autouse fixture in `platform/conftest.py` migrates that database. `list_egress` is filtered by `since` and by a task name unique to the test.

Rejected: importing `modules.guards.service.use_store` in inference tests. It breaks `lint-imports` contract 1 and has no precedent.

### Rules and the test that fails if each one breaks

| Rule | Statement | Test |
| --- | --- | --- |
| L1 | Unscanned text reaches only a destination verified local at connection time | `test_guards_wiring.py::test_local_by_name_resolving_remote_sends_nothing_even_when_public` |
| S1 | Every string sent to a non-local destination is one of the scanned strings (no time-of-check/time-of-use gap) | `test_guards_wiring.py::test_sent_strings_are_exactly_the_scanned_strings` (spy port records scanned texts; the received body's contents equal them) |
| S2 | No marker reaches a non-local destination on generate, decide (messages and options, both modes), embed, stream, a retry, or a fallback to a second external model | `test_guards_wiring.py::test_markers_never_reach_the_provider[...]` |
| E1 | One egress record per send, written before it; none for a call that did not leave | `test_guards_wiring.py::test_one_record_per_send`, `::test_retry_writes_one_record_per_send`, `test_guards_wiring_sql.py::test_done_when_one_record_for_a_call_that_left` |
| E2 | A failing or slow egress record sends nothing to that destination | `test_guards_wiring.py::test_record_failure_sends_nothing`, `::test_record_hang_is_bounded_and_sends_nothing` |
| E3 | No egress record carries text | `test_guards_wiring_sql.py::test_egress_rows_hold_no_marker` |
| T1 | Guards' work is inside the call deadline (G7 bound) | `test_guards_wiring.py::test_slow_guards_are_bounded_by_the_call_deadline` |
| G1b | A scan refusal without pseudonymisation does no I/O | `test_guards_wiring.py::test_scan_refusal_does_no_io` |
| P1 | A pseudonymised text declares at least `internal`; `personal` is always refused; stream on a pseudonymising task raises before any I/O | `test_protection.py::test_declared_level_floor_is_internal`, `test_gate.py::test_stream_on_pseudonymising_task_is_refused` |
| K1 | A call whose sent text differs from the request text never touches the cache | `test_guards_wiring.py::test_redacted_call_neither_reads_nor_writes_the_cache` |
| G9+ | No marker in any log, error or meter row on the guards paths | `test_guards_wiring.py::test_no_marker_in_logs_errors_or_meter_rows` |

## Work units

Every path is under `platform/` unless it starts with `docs/`. Shorthand: `inf/` = `platform/modules/inference/`. No unit installs anything or creates a virtual environment. The dispatcher builds the environment outside the worktree. No unit writes an issue number in code or comments.

### U1: contract surface, error kinds, settings

- **Module:** `platform/modules/inference`, `platform/kernel`
- **Depends on:** none
- **Files:** `inf/contract.py`, `inf/adapters/base.py`, `kernel/config.py`, `inf/tests/test_contract.py`, `inf/tests/test_settings.py`
- **Change:**
  - In `inf/contract.py`:
    - Add `KnownValues(_PrivateModel)`: `scope: str | None = Field(None, min_length=1, max_length=200, repr=False)`, plus `bidders`, `persons`, `references: list[str] = Field(default_factory=list, repr=False)`. Add a method `is_empty() -> bool`.
    - Add `known: KnownValues | None = Field(None, repr=False)` to `GenerateRequest`, `DecideRequest` and `EmbedRequest`.
    - Add `pseudonymise: bool = False` to `TaskSpec`, with a docstring line saying it is off by default and that stream is refused when it is on.
    - Update the module docstring: guards runs on every non-local call; local calls are not scanned because nothing leaves AFI.
  - In `inf/adapters/base.py`: add `"scan_refused"`, `"guard_refused"` and `"guard_unavailable"` to `ErrorKind`. Leave `RETRYABLE` unchanged.
  - In `kernel/config.py`, `InferenceSettings`: add `guards_timeout_s: float = Field(2.0, gt=0)`, `guards_breaker_s: float = Field(30.0, ge=0)` and `guards_workers: int = Field(4, ge=1, le=32)`. Follow the existing field style; the env prefix `INFERENCE_` applies.
- **Tests:**
  - `test_contract.py::test_known_values_hidden_from_repr_and_validation_errors`: build a request with a marker in `known.bidders`. Assert the marker is absent from `repr(request)` and from `str(ValidationError)` for an invalid `known`.
  - `::test_known_defaults_to_none_and_task_spec_pseudonymise_defaults_false`.
  - `::test_new_error_kinds_are_not_retryable`.
  - `test_settings.py::test_guards_settings_defaults_and_env`: defaults, the `INFERENCE_GUARDS_TIMEOUT_S` override, and rejection of 0 workers.
- **Done when:** `cd platform && pytest modules/inference/tests/test_contract.py modules/inference/tests/test_settings.py -rs` is green.

### U2: registry flag, egress-shape check, stream refusal in the gate

- **Module:** `platform/modules/inference`
- **Depends on:** U1 (`TaskSpec.pseudonymise`)
- **Files:** `inf/registry.py`, `inf/gate.py`, `inf/tests/test_registry.py`, `inf/tests/test_gate.py`
- **Change:**
  - In `registry.py`:
    - `pseudonymise` is accepted on a task entry through `TaskSpec`. Check that `_RawTask` and the rebuild at `registry.py:206` carry it.
    - After loading, for every model with `provider != "fake"`, require `re.fullmatch(EGRESS_MODEL_PATTERN, id)` and no `[0-9]{5,}` run. For every task, require `re.fullmatch(EGRESS_TASK_PATTERN, task)`. Raise `RegistryError` naming the model id or task otherwise. Import both patterns from `modules.guards.contract`, the only allowed door.
  - In `gate.py`: after the operation check and before computing the level, if `operation == "stream"` and `spec.pseudonymise`, raise `OperationMismatch(f"task {task!r} pseudonymises its text and cannot stream")`. Keep it pure.
- **Tests:**
  - `test_registry.py::test_pseudonymise_flag_loads_and_defaults_off`.
  - `::test_unknown_task_key_still_rejected`.
  - `::test_model_id_with_five_digit_run_is_rejected`. Boundary cases: a 4-digit run is accepted and a 5-digit run is rejected; a `fake` model is exempt.
  - `::test_shipped_registry_passes_egress_shapes`.
  - `test_gate.py::test_stream_on_pseudonymising_task_is_refused`. It raises `OperationMismatch` under `NetworkAudit` with no events. `generate` on the same task is not refused.
  - The existing `test_gate.py::test_require_local_follows_the_level` stays unchanged and green.
- **Done when:** `cd platform && pytest modules/inference/tests/test_registry.py modules/inference/tests/test_gate.py -rs` and `lint-imports` are green.

### U3: protection core (port, runner, per-call protection)

- **Module:** `platform/modules/inference`
- **Depends on:** U1 (`KnownValues`, error kinds, settings)
- **Files:** `inf/protection.py` (new), `inf/tests/guards_double.py` (new), `inf/tests/test_protection.py` (new)
- **Change:** implement Approach A, B, C and G exactly.
  - **`GuardsPort`** (Protocol) has `redact(text, known_names) -> RedactionResult`, `scan(OutboundScanRequest) -> OutboundScan`, `pseudonymise(PseudonymiseRequest) -> PseudonymisedText`, `restore(text, issued) -> str`, `digest(payload) -> str` and `record(EgressRecord) -> EgressRecord`.
  - **`ContractGuards`** delegates each method to `modules.guards.contract`.
  - **`GuardRunner(workers, timeout_s, breaker_s, clock)`**:
    - `run(fn, *, deadline: float, store: bool) -> T` waits at most `min(timeout_s, deadline - clock())`, with no queueing when every worker is busy.
    - It raises `ProviderError("guard_unavailable")` on a timeout, when busy, when the breaker is open or when the limit is at or below 0.
    - A `GuardsUnavailable` raised by `fn` becomes `guard_unavailable` and opens the breaker. Any other `GuardsError` or unexpected exception becomes `guard_refused` and does not open the breaker.
    - Errors carry no cause (`raise ... from None`) and no text.
    - It also exposes `stats() -> dict` (timeouts, unavailable, refused, busy, breaker_open) and `close()`.
  - **`is_local_destination(rt, entry) -> bool`**, as in Approach A.
  - **`CallProtection(rt, spec, request, operation, gate_level, trace, call_deadline)`**:
    - `cache_allowed(eligible) -> bool` implements K1.
    - `prepare(entry, budget, build) -> Prepared` implements steps 2 to 4, memoised. `build(sources) -> list[ChatMessage] | list[str]`, where `sources` holds `messages: tuple[(role, content)]`, `options: tuple[str] | None` and `texts: tuple[str] | None`, transformed. It raises `ProviderError("scan_refused")` on refusal and keeps the refusal level.
    - `record_send(entry, prepared, budget) -> None` implements step 5.
    - `restore(text, budget) -> str` implements step 6.
    - `refusal() -> (level, clearance) | None` returns the values for the end-of-chain `PolicyBlocked`.
    - `Prepared` is a frozen dataclass: `outbound` (a tuple of `ChatMessage` or of str), `scanned: tuple[str, ...]`, `level`, `findings`, `replaced`, `mapping_id`, and `sent_options: tuple[str, ...] | None`.
  - **Logging:** the logger is `afi.inference.protection` and only logs kind codes, counts and model ids.
  - **`tests/guards_double.py`:** `MemoryGuards`, as in Approach G. It has counters `calls[name]`, switches `fail_record`, `hang_record_s`, `fail_digest`, `fail_pseudonymise`, `fail_restore` and `hang_scan_s`, and a `records` list. It also has a `SpyGuards` wrapper that records every text passed to `scan`. It imports only `modules.guards.contract` and `modules.inference.*`.
- **Tests** (`test_protection.py`; each fails before the file exists and asserts behaviour):
  - `test_local_destination_predicate`:
    - `ollama` at `127.0.0.1` is local;
    - `ollama` at `ollama.example.test` is not;
    - `lunaroute` at `127.0.0.1` is not;
    - `fake` is local.
  - `test_redaction_applies_to_every_source`: a CIN marker in a message, in an option and in an embed text is absent from `Prepared.outbound`. The instruction template text is intact.
  - `test_declared_level_floor_is_internal`, a boundary test. On a pseudonymising task, a public request is scanned at `internal`. On a non-pseudonymising task, a public request is scanned at `public`.
  - `test_amount_without_pseudonymisation_is_scan_refused`, and `test_amount_with_pseudonymisation_is_allowed_and_counted` (`replaced` ≥ 1, `mapping_id` set).
  - `test_bidder_name_only_detected_when_known`. This documents the limit: without `known.bidders`, an unknown bidder name is not recognised. That is guards' documented behaviour; the level gate remains the defence.
  - `test_joined_messages_are_scanned`: a value split across two messages is refused.
  - `test_runner_timeout_returns_within_limit_and_opens_breaker`, `test_runner_busy_fails_fast`, `test_breaker_skips_guards_calls`, `test_scan_refusal_does_not_open_breaker`.
  - `test_errors_carry_no_text_or_cause`.
  - `test_cache_allowed_rule`, which covers every K1 branch.
  - `test_restore_uses_every_issue_in_order`, and `test_restore_failure_is_guard_unavailable`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_protection.py -rs` and `lint-imports` are green.

### U4: wire the service and the runtime

- **Module:** `platform/modules/inference`
- **Depends on:** U2, U3
- **Files:** `inf/service.py`, `inf/runtime.py`, `inf/tests/openai_fixtures.py`, `inf/tests/test_runtime.py`
- **Change:**
  - In `runtime.py`:
    - `Runtime` gains `guards: GuardsPort` and `guard_runner: GuardRunner`. `build_runtime(..., guards=None)` defaults to `ContractGuards()`, and the runner is built from the settings, still without I/O.
    - `shutdown` closes the runner.
    - `describe` adds `"guards": rt.guard_runner.stats()`, with counts and flags only.
  - In `service.py`, in `_serve` and `stream`:
    - After `_gate`, build a `CallProtection`.
    - Replace the cacheability condition with `cacheable(...) and protection.cache_allowed(gated.eligible)`. The key uses `request.model_dump_json(exclude={"known"})`.
  - In every attempt (generate, decide, embed, stream):
    - If `is_local_destination(rt, model)`, build the call from the original request as today, with `require_local = gated.require_local or model.provider != "fake"`.
    - Otherwise, take `prepared = protection.prepare(model, budget, build)`, then `protection.record_send(model, prepared, budget)`, then build the `ChatCall` / `EmbedCall` from `prepared.outbound`. `require_local` is `gated.require_local`, which is false for external models.
    - For decide, `from_verbalized(reply.text, lbls, list(prepared.sent_options))` and `choose(dist, lbls, request.options)`.
    - For generate on a pseudonymising task, `text = protection.restore(reply.text, budget)`.
  - After `run_chain`:
    - If `outcome.value is None` and every attempt's `error_kind == "scan_refused"`, record the attempts, hand a `blocked` row to the meter, and raise `PolicyBlocked(task, *protection.refusal())`.
    - Otherwise, keep today's `_no_model` path.
  - Update the module docstring for the new stage.
  - In `openai_fixtures.py`: `build_runtime` gains `guards=None`, defaulting to `MemoryGuards()`, and passes it to `_build_runtime`.
- **Tests:**
  - `test_runtime.py::test_build_runtime_defaults_to_contract_guards_without_io`, under `NetworkAudit`: no events and no store call.
  - `test_runtime.py::test_describe_reports_guards_stats_without_text`.
  - The whole existing suite stays green unchanged, apart from the fixture default: `test_guarantees.py`, `test_service.py` including `test_require_local_reaches_the_adapter`, `test_stream.py`, `test_cache*.py` and `test_validation_privacy.py`.
- **Done when:** `cd platform && pytest modules/inference -rs` and `lint-imports` are green.

### U5: leak and wiring tests through the fake provider (the done-when, no database)

- **Module:** `platform/modules/inference`
- **Depends on:** U4
- **Files:** `inf/tests/test_guards_wiring.py` (new)
- **Change:**
  - Use tests only. Use `FakeHTTPServer`, `openai_handler`, `build_runtime` with `MemoryGuards` or `SpyGuards`, and `NetworkAudit`.
  - Markers, all fake:
    - an 8-digit ID made of zeros;
    - a bidder name `Societe Fictive Omega`, passed in `known.bidders`;
    - an amount `9999 DT`;
    - a person `M. Fakename Alpha`.
  - Search every recorded request (body bytes and headers, decoded) for each marker, its digits, and its case-folded form.
  - Registry: the standard models, plus a pseudonymising task for each of generate, decide and embed (for example `proc.gen_pseudo`), a `lunaroute`-only task, and a `lunaroute`-then-`ollama` task.
- **Tests:**
  - `test_markers_never_reach_the_provider`, parametrised over generate, decide in logprobs mode, decide in verbalised mode, embed and stream. Markers are planted in every message, in the decide options and in the embed texts.
    - On a non-pseudonymising `lunaroute`-only task, the CIN is redacted and the call leaves. The amount or bidder makes the scan refuse, so the call gets `PolicyBlocked` with zero requests.
    - On the pseudonymising tasks, the call leaves with placeholders, no marker is in any body, and the generate reply `reply:[BIDDER_A]` is restored to the bidder name in the result.
  - `test_one_record_per_send`: a served call writes exactly one record with provider, level, `replaced` ≥ 1 and a 64-hex digest, and no marker in `repr` or fields.
  - `test_retry_writes_one_record_per_send`: 503 then OK gives 2 records and 2 clean bodies.
  - `test_fallback_to_second_external_model_is_rescanned`: the first model fails with 500, `lunaroute.chat2` serves, each body is clean, and there are 2 records.
  - `test_scan_refusal_falls_back_to_local`: with `ollama` local, ollama receives the call, lunaroute receives zero requests and there are zero records.
  - `test_scan_refusal_does_no_io`: there is no local fallback. `PolicyBlocked` is raised, `MemoryGuards.calls` for digest, record, pseudonymise and restore are 0, there are no socket events and zero requests, and the meter rows are attempt `failed/scan_refused` plus `blocked`.
  - `test_sent_strings_are_exactly_the_scanned_strings`: `SpyGuards` shows every received message content in the set of scanned strings, for each operation.
  - `test_record_failure_sends_nothing`: zero requests to lunaroute, then the local fallback serves, or `NoModelAvailable` when there is no fallback.
  - `test_record_hang_is_bounded_and_sends_nothing`: `hang_record_s=5` returns within `BOUND` with zero requests.
  - `test_slow_guards_are_bounded_by_the_call_deadline`: `hang_scan_s=5` returns within `BOUND`.
  - `test_breaker_opens_and_local_still_serves`.
  - `test_local_by_name_resolving_remote_sends_nothing_even_when_public`: rule L1, via the `resolver` argument.
  - `test_redacted_call_neither_reads_nor_writes_the_cache`, using a `RecordingCache` over `MemoryCache`. A public call containing the CIN marker shows zero cache operations. The same call without the marker is cached.
  - `test_pseudonymising_task_refuses_stream_before_io`.
  - `test_no_marker_in_logs_errors_or_meter_rows`: caplog at DEBUG over every scenario above, using the G9 search pattern of `test_guarantees.py:447`.
  - `test_local_destination_writes_no_record_and_is_not_scanned`: `ollama` local. The ollama body holds the original text, and `calls["scan"] == 0`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_guards_wiring.py -rs` is green.

### U6: real-store done-when test and documentation

- **Module:** `platform/modules/inference`
- **Depends on:** U4
- **Files:** `inf/tests/test_guards_wiring_sql.py` (new), `inf/README.md`
- **Change:**
  - **The SQL test** uses `pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), ...)]`, the same pattern as `inf/tests/test_guarantees_sql.py`. Under `AFI_TESTS_FORBID_SKIPS=1` the CI database must be present, and it is.
    - The runtime is built with `ContractGuards()` (`openai_fixtures.build_runtime(..., guards=ContractGuards())`) over a fake lunaroute server.
    - A unique task name is used, for example `proc.leak_sql`, and a pseudonymising variant.
  - **The README** (French) gets a new section "Garde des sorties (guards)". It covers:
    - the local predicate and rule L1;
    - the order redact, pseudonymise, scan, record, send;
    - one record per send;
    - the declared-level rule P1;
    - the stream refusal;
    - the cache rule K1;
    - the time bound T1 and the over-report consequence;
    - the refusal I/O rules;
    - the three settings in the configuration table;
    - the new error kinds;
    - the known limit that bidder names are recognised only when given in `known.bidders`.
  - Add rows to the guarantees table for L1, S1, S2, E1, E2, T1, P1 and K1 with their tests.
- **Tests:**
  - `test_done_when_one_record_for_a_call_that_left`: generate through the real guards store. `list_egress(since=t0)` filtered by task gives exactly one record with provider `lunaroute`, level `internal`, `replaced` ≥ 1 and `blocked` false. The fake server bodies hold no marker.
  - `test_pseudonymised_call_restores_through_the_real_store`.
  - `test_refused_call_leaves_no_record`.
  - `test_egress_rows_hold_no_marker`: the `repr` of every listed record and its fields hold no marker.
- **Done when:** `cd platform && pytest modules/inference/tests/test_guards_wiring_sql.py -rs` is green with PostgreSQL available, and the whole `pytest -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, error kinds and settings: everything else imports them |
| 2 | U2, U3 | Both need only U1; U2 owns `registry.py`, `gate.py` and their tests, U3 owns three new files; no shared file |
| 3 | U4 | Needs the gate refusal (U2) and the protection core (U3); owns `service.py`, `runtime.py`, `openai_fixtures.py` and `test_runtime.py` |
| 4 | U5, U6 | Both test the wired service; U5 owns `test_guards_wiring.py`, U6 owns `test_guards_wiring_sql.py` and `README.md`; no shared file |

## Test strategy

- There are three points of truth: the rules table in the Approach, the named tests, and the code. Each rule names the test that fails without it.
  - The leak tests assert on what the fake **server received**, the bytes on the wire, never on what inference meant to send.
  - The egress tests assert on what the guards contract **lists**, not on the port's calls. The double is used only where the database is not the point.
- **Commands:** from `platform/`, `lint-imports`, then `pytest modules/inference -rs`, then `pytest -rs` (the whole suite, including `app/tests/test_architecture.py`).
- `test_guards_wiring_sql.py` needs PostgreSQL. CI starts it and migrates it (autouse fixture in `platform/conftest.py`). Locally, without a database, it is skipped, which is allowed only outside CI.
- No test needs AFI's data, and no test uses the `afi_data` marker.
- **Timing:** the deadline tests use the real clock with the `BUDGETS` of `openai_fixtures.py` (call 1.5 s, bound 2.5 s), like the existing G7 tests. The guards hang switches sleep 5 s, well past the bound, so a pass proves the bound and not luck.
- **Not covered deterministically:**
  - the real LunaRoute format (already a known limit of #5);
  - guards' recall on real AFI data (a known limit of #6).

## Edge cases

- A source that is empty, or a request with exactly one message. No joined scan runs for a single message.
- A decide whose two options become identical after redaction, for example both `[NAME]`. The labels still distinguish them. A verbalised answer that quotes the option text matches twice, which gives `invalid_response` and a fallback, never a wrong choice. The choice is always mapped back to the original options by index.
- Over 26 options cannot occur (contract cap). Over 20 options switches decide to the verbalised mode (`service.py:191-192`), and the instruction is built from transformed options in both modes.
- A joined chat text over 200,000 characters makes the scan refuse with `input_too_large`. A digest input over 1,000,000 characters gives `guard_refused`. Both fall back or refuse, and nothing is sent.
- `known` lists over 500 values or 200 characters per value make the scan refuse with `known_values_over_limit`.
- A pseudonymising call with `known.scope` absent uses the trace id as the scope, so placeholders are stable within that call only.
- Placeholder-shaped text already in the input is neutralised by guards' pseudonymise (`guards/pseudonyms.py:27-29`). Redaction tokens (`[CIN]`, ...) are not pseudonym placeholders, and the scan does not flag them.
- A reply that contains a placeholder that was never issued stays as is after restore.
- A model with only local destinations and known values present: no guards work runs and nothing is cached.
- A registry model id with a 5-digit run is refused at load. A `fake` model is exempt.
- The breaker opens while a call is between record and send. The record already returned, so the send goes ahead, and the record is correct.
- A retry after a `server` error writes a second record before the second send.
- A restore failure after a successful send: that send's record exists, the reply is discarded, and the chain continues.
- G10: the meter database being down still does not delay a call. A guards database being down makes external attempts fail fast after one bounded wait, and then through the breaker. Local models still serve.

## Project rules

- **Numbers from code.** Not touched. Decisions are still computed by `choose` from code, over the original options. Amounts are never altered: pseudonymisation and restore return them byte for byte (guards R16).
- **Humans decide.** Not touched. No award, approval, signature, notification or payment path is involved.
- **Data protection.** This issue is that rule's enforcement point.
  - Personal data is redacted before every external call, and `personal` is refused at the gate and by the scanner.
  - Confidential requests never reach an external model (gate, unchanged). Known confidential values found in internal text make the scan refuse unless they are pseudonymised.
  - Every send is recorded first, and the record never holds the text.
  - Calls to a local destination are not redacted. Per ruling 2, nothing leaves AFI, and rule L1 makes that true at connection time.
  - Every model call still goes through `inference` by task name.
- **No cross-module import outside `contract.py`.** `inference` imports only `modules.guards.contract`, in `protection.py`, `registry.py` and the test double. `lint-imports` is a gate in every unit.
- **No API key in the repository.** No key is added, and the tests use `FAKE_KEY`.
- **Citations, languages.** Not touched, since there is no user-facing text. The README is in French.
- **Every rule has a unit test with boundaries.** Boundaries are covered for the 5-digit run (4 accepted, 5 refused), the level floor (public raised to internal, internal unchanged), the timeout limit (at or below 0 fails without running), and workers (1 accepted, 0 refused).

## Interaction surface

- **Consumers of the inference contract:** none outside the module (search of `platform/` for `modules.inference`). The new `known` field is optional, so the change is backwards compatible.
- **Consumers of the guards contract:** none until this change. This is the first one.
- **Module boundaries:** `modules.inference -> modules.guards.contract` only. `modules.guards.contract` imports `modules.guards.service` lazily inside its functions (`guards/contract.py:197-266`). That is guards' internal code and allowed.
- **Schema:** no new table or column. `inference.calls.error_kind` gets three new values, which fit `String(32)` with no CHECK. Guards' `egress_log` receives rows.
- **Health:** `/health/inference` (`app/api.py:36-53`) shows the new `guards` stats, with counts and flags only. `/health/guards` is unchanged.
- **Events and jobs:** none today. No worker job calls inference yet. When one does, the background class budget (call 600 s) covers guards' bound easily.
- **Screens:** none.
- **Parallel work:** none of this plan's files is in `platform/modules/identity`, `platform/modules/audit`, the `proc_contracts` routes or `.github/workflows`.
- **`kernel/config.py`:** it is shared, and this plan only appends three fields to `InferenceSettings`. A textual conflict with another branch is possible but would be trivial.

## Risks and open questions

- No **BLOCKING** question.
- **Guards defects:** none found, so guards is not edited (ruling 1). Two guards behaviours shape this plan without being defects:
  - `payload_digest` reads the key from the store on every call (`guards/service.py:114`), which costs one round trip per send. An in-memory key cache in guards would be a separate, optional improvement.
  - Guards has no deadline parameter, so this plan bounds the waiting on its side (T1).
- **Non-blocking, ruling 4 interpretation:** this plan reads "a pseudonymised text never declares a level lower than `internal`" as a floor. The declared level is `max(request level, internal)`, so a confidential request stays confidential and is never sent outside, as CLAUDE.md requires. If the decision-maker meant that pseudonymisation may **lower** a confidential text to `internal`, that changes a golden rule and needs an explicit ruling. It would be a one-line change in `CallProtection` plus a gate change.
- **Non-blocking:** a scan refusal writes no `blocked=True` egress record, although guards' documented order records refusals too. The reasons are to keep the refusal path free of database I/O (G1b) and to keep "egress log = what left". The refusal is recorded in `inference.calls` (attempt `failed/scan_refused` plus a `blocked` row). If the decision-maker wants refusals in the egress log, they would be written asynchronously after the refusal, as a follow-up.
- **Non-blocking:** a timed-out `record_egress` can commit late, so the log can over-report (Approach C). This is accepted and documented.
- **Non-blocking:** bidder names, person names and references are recognised only when the caller passes them in `known`. No caller exists yet. Callers (proc_legal, retrieval) must fill it, and that belongs with their issues.
- **Open blocker issues:**
  - #6 (guards) is open, and its pull request #101 is open. This branch is stacked on it and assumes the guards contract exactly as on `origin/issue-6-data-protection-guards-module` at 36c028b. If #101 changes the contract before merging, U3 and U6 follow.
  - #5 is closed.

## Verification

1. **Gates**, from `platform/`: `lint-imports`, `pytest modules/inference -rs`, then `pytest -rs`.
2. **The real path**, in the stack (`docker compose up`):
   - point `LUNAROUTE_BASE_URL` at a fake server on the host;
   - call `generate` on an internal task with a fake ID in the text;
   - check that the server body shows `[CIN]`;
   - check that `GET /health/inference` shows guards stats;
   - check that `modules.guards.contract.list_egress()` shows one record with no text.

   The tests cover this end to end. The manual run only confirms the image wiring (`/dockerize-local`).
3. **Signs of a regression after merge:**
   - an external call with no matching egress record;
   - a `guard_unavailable` rate climbing in `inference.calls`, meaning the guards store is down or slow;
   - any marker test failing;
   - G7 bound failures.

## Out of scope

- **Streaming with restoration.** A pseudonymising task refuses `stream`. Follow-up: buffer placeholders across chunks, or restore per complete placeholder.
- **Wrapping documents with `wrap_untrusted`.** Inference cannot tell which message is a document, so the caller that builds a prompt from documents wraps them (retrieval, proc_legal).
- **Asynchronous `blocked=True` egress records for scan refusals** (see Risks).
- **Calling `label_*` at ingestion** so that levels travel with records (guards' follow-up).
- **`transcribe` and `speak`.** They are not built. Audio is gated by level only (guards contract docstring).
- **An in-memory digest-key cache in guards.**
- **Any caller filling `known`.**

## Design review

(Filled in after the Codex audit and red team.)
