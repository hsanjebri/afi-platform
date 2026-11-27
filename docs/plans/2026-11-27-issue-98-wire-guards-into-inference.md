# Wire guards into the inference pipeline: redaction, outbound scan and egress log on every external call

- **Issue:** #98 (kata `bbr5`)
- **Status:** Draft (revised after audit round 1)
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/inference`, `platform/kernel/config.py` (three settings). `platform/modules/guards` is called through `modules.guards.contract` only and is not edited.
- **Plan item:** none in the repository (there is no tracked `docs/PLAN.md`). The scope comes from the issue body (labels `foundations`, `platform`, `wave-1`) and from the notes for this issue in `docs/plans/2026-11-27-issue-6-data-protection-guards-module.md`.
- **Date:** 2026-11-27
- **Base branch:** `origin/issue-6-data-protection-guards-module` (pull request #101, open, rebased on `origin/main` at f5fa918; head 67d7ec6). This branch, `issue-98-wire-guards-into-inference`, is **stacked on #101**. Its pull request targets `main` once #101 is merged, or is rebased onto `main` then. It must not be merged before #101.
- **Worktree:** `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-98-wire-guards-into-inference`

## Context

`inference` is the only door to a model, and `guards` is the only code that knows how to remove personal data, recognise confidential values, pseudonymise and keep the egress log. The two were built at the same time (#5 and #6) and never joined. Today, a public or internal call to an external provider sends the caller's text exactly as given. If that text holds a national ID number or a dinar amount, nothing removes it, and nothing records that anything left AFI.

This issue joins them inside the inference service. When a call's eligible chain holds a destination that is not local, a pure pre-flight step runs before any cache access. It redacts the caller's text and screens it with the scanner. Then, for each non-local model the chain reaches, five steps run before sending:

1. The redacted text is optionally pseudonymised.
2. The outbound scan runs on the exact strings that request will carry, each one alone and all of them joined together.
3. An egress record is written. Nothing is sent if the record cannot be written.
4. The request is sent.
5. On a pseudonymising generate task, only that destination's reply is restored.

A scan refusal removes that destination, the way a model without the clearance is removed. The chain can then fall back to a local model, and otherwise the call is refused. Calls to a local destination are neither scanned nor recorded, because nothing leaves AFI. The plan makes that "local" claim hold at connection time, not only in configuration.

The repository is public. Every test value in this plan is an obviously fake marker. Data is described by its shape only.

## Rulings taken by the decision-maker (decisions, not open questions)

Before planning:

1. The wiring lives in `inference`. It calls guards only through `modules.guards.contract`, and guards' code changes only for a real defect. None was found (see Risks).
2. Every call whose destination is not local goes through redaction, the scan on the exact outbound text, and an egress record written before sending. A scan refusal is handled like a non-eligible model. If the egress record fails, nothing is sent to that destination. Local destinations are neither scanned nor recorded.
3. G1 to G13 of inference still hold, and their tests still pass. One whole-call deadline covers guards' work and its database writes.
4. Pseudonymisation is off by default and switched on per task in the registry. A pseudonymised text never declares a level below `internal`, and a confidential request stays confidential. The scan still runs, and `personal` is always refused. `stream` on a pseudonymising task is refused with a clear error.
5. Done when: a leak test through the fake provider server, on generate, decide, embed and stream, shows that no marker reaches the provider. It also shows that the egress log has exactly one record for a call that left, carrying provider, level and replaced count, never the payload.
6. Embed texts are scanned like any other outbound text.
7. A redacted or pseudonymised call never reads or writes a cache entry keyed on text other than what was sent. Confidential and personal data are never cached.

After audit round 1:

8. **Joined scan, for every request.** The scan covers every caller-derived string a request carries, each one alone and also concatenated in the order sent, once joined with a space and once with nothing. A finding in any of them refuses that destination. This applies to chat messages, decide options and embed batches alike.
9. **Scan before cache.** When the chain holds at least one non-local model, the scan of the request text runs before any cache access. The level used for the cache decision is the level that scan returns. A text the scan raises to confidential or personal never reads or writes the cache, whichever model serves it in the end. A refused call with the cache enabled does no network I/O.
10. **Pre-flight failure.** Any guards failure before the chain starts (timeout, saturation, open breaker, refusal) makes every non-local model ineligible for that call. Local models remain. The cache is skipped for that call, and one meter row with a fixed error kind is written. If no local model is eligible, the call is refused.
11. **The L1 test** uses the TLS mode of the fake server, with a host that resolves to a non-loopback address, so that only the new `require_local` flag can stop the request.
12. **Restoration** applies only to a reply from a model that was sent the pseudonymised text, using the `PseudonymisedText` issued for that attempt. A reply from a local model is returned as is and never touches guards.

## Current state

**The inference call path** (`platform/modules/inference/service.py`):

- `_serve` (`service.py:247-292`) does the following, in order:
  - runs `gate` (`:251`);
  - checks cacheability and computes the cache key from `request.model_dump_json()` (`:258-263`);
  - reads the cache before any model is tried (`:263`);
  - runs `run_chain` with a per-operation attempt factory (`:277-279`);
  - records the attempts (`:281`);
  - writes the cache (`:290-291`).
- The attempt factories build the `ChatCall` or `EmbedCall` from the caller's request and call the adapter directly. Nothing runs between building and sending:
  - `_generate_attempt` (`:173-181`);
  - `_decide_attempt` (`:184-215`): it appends the `instruction(options, mode)` message at `:194`, parses at `:200-209`, and `from_verbalized` receives the options at `:208`;
  - `_embed_attempt` (`:218-230`).
- `stream` (`service.py:397-430`) has its own inline attempt (`:409-421`).
- Nothing in `platform/modules/inference` imports guards. The only mention is the docstring at `contract.py:9`.

**The gate** (`gate.py:41-54`) is pure. It returns the eligible chain and `require_local = level not in ("public", "internal")` (`gate.py:54`). Effective clearance comes from `locality.effective_clearance` (`locality.py:98-114`):

- `fake` keeps its declared clearance (`:107`);
- a provider outside `LOCAL_PROVIDERS` is capped at `internal` (`:109-110`);
- a local provider keeps its clearance only for a host that is local by name (`:111-113`).

`LOCAL_PROVIDERS = frozenset({"ollama","fake"})` (`contract.py:44`).

**`require_local` is the only connection-time locality check.** `GuardedHttpClient.post` resolves the host, then runs `_check_destination` (`adapters/http_client.py:280-288`, `:376-387`). That check raises `ProviderError("not_local")` before connecting in two cases:

- the scheme is `http` and some address is not loopback, whatever the flag (`:379`);
- `require_local` is true and the resolved addresses are not local.

For a public or internal call, `require_local` is false today (`gate.py:54`). So an `https` `ollama` host that is local by name but resolves elsewhere is not checked.

**What goes on the wire.**

- The only caller-controlled text is `messages[].content` and the embed `input` texts:
  - chat: `adapters/openai_compat.py:194-203`;
  - stream: `:230-243`;
  - embed: `:330`, where the **whole batch goes in one request**.
- Roles are the contract literal (`contract.py:94-97`), and the model name comes from the registry.
- Decide options reach the wire only inside the instruction message (`decisions.py:31-43`).
- The adapter serialises once per attempt and never retries.

**Retry and fallback** live in `run_chain` (`resilience.py:70-125`).

- A non-retryable kind goes straight to the next model (`:119-120`).
- `RETRYABLE = {connect, timeout, rate_limited, server}` (`adapters/base.py:20`).
- `ErrorKind` is a closed literal (`adapters/base.py:16-19`).

**The cache.**

- The key is a sha256 over operation, registry fingerprint and the request JSON (`cache.py:35-42`).
- `cacheable` admits only public and internal (`cache.py:25-32`).
- `RedisCache` performs network I/O on each `get` and `set` (`cache.py:99-103`).
- The fingerprint covers the TaskSpec and the chain's ModelEntries (`registry.py:113-120`).

**The meter.**

- `MeterRow.error_kind` is a free `str | None` (`meter.py:45`).
- The SQL column is `String(32)` with no CHECK constraint (`migrations/inference_0002_calls.py:34-55`).
- `Outcome` is a closed literal (`meter.py:25`), and `attempt` may be 0.

**The registry.**

- A task entry is `_RawTask(TaskSpec)` with `extra="forbid"` (`registry.py:77-78`).
- It is rebuilt as `TaskSpec(**t.model_dump())` (`registry.py:206`).
- `TaskSpec` has `task, operation, priority, model, fallbacks` (`contract.py:239-252`).

**Request models.**

- `GenerateRequest` (`contract.py:100-107`), `DecideRequest` (`:110-125`, options unique and not blank) and `EmbedRequest` (`:128-134`) derive from `_PrivateModel` (`:60-91`), which hides input in validation errors.
- `PolicyBlocked(task, level, clearance)` has a fixed message (`contract.py:290-297`).

**Guards: the functions this issue calls.**

- `redact_personal_data` replaces personal kinds only: `[CIN] [RNE] [PHONE] [EMAIL] [NAME]` (`guards/scanner.py:90-134`).
  - It never touches amounts or bidder names.
  - It raises `GuardsRefused` when it has not converged after 3 passes.
- `scan_outbound` is pure CPU and never raises (`guards/service.py:159-178`). It refuses input over 200,000 characters.
  - The resulting level is the highest of the declared level and each finding (`guards/scanner.py:75-87`, `guards/detectors.py:26-27`):
    - personal kinds (`cin`, `rne`, `phone`, `email`, `person_name`) give `personal`;
    - `amount`, `bidder_name` and `confidential_document_id` give `confidential`.
  - Bidder names, person names and document ids are recognised only when they are in the known lists. Amounts and identifier patterns are recognised without them.
  - Digits are read across spaces, dashes, dots and bars (guards README, Détection).
- `pseudonymise` makes one store transaction of 6 statements and needs a non-empty `scope`. It neutralises placeholder-shaped input (`guards/pseudonyms.py:27-29`, `:35-87`).
- `restore` makes one store transaction and puts back only the issue's own placeholders. It raises `MappingNotFound` on a mismatch (`guards/pseudonyms.py:89-95`).
- `payload_digest` reads the key from the store on every call and refuses input over 1,000,000 characters (`guards/service.py:110-117`).
- `record_egress` runs the identifier detector over `task`, `provider` and `model`, then makes one insert (`guards/service.py:181-191`).
- `EgressRecord` (`guards/contract.py:182-194`):
  - `model` must match `EGRESS_MODEL_PATTERN` and contain no run of 5 or more digits (`:46`, `:79-87`);
  - `task` must match `EGRESS_TASK_PATTERN` (`:44`);
  - `mapping_id` is a canonical UUID or None;
  - `at` must be timezone-aware.
- Every store method has a worst case of **18 s** (guards README, "Borne de temps de la base"). Guards has no deadline parameter and no asynchronous API.
- Guards' plan R15 says "record before send, nothing sent when recording fails", and that enforcing it "belongs to #98". The declared level of a pseudonymised text is left to this issue.

**Test infrastructure.**

- `FakeHTTPServer` records every request with headers, body and parsed JSON (`inference/tests/fake_http_server.py:24`, `:114`, `:198`). It accepts `tls=` for HTTPS, and `inference/tests/tls_certs.py` provides test certificates.
- `openai_fixtures.build_runtime` builds real adapters over the fake servers and accepts a `resolver` (`inference/tests/openai_fixtures.py:118-143`). `test_guarantees.World.runtime` uses it (`test_guarantees.py:76-79`).
- The fake server listens on `127.0.0.1`. Provider `lunaroute` is outside `LOCAL_PROVIDERS`, so a `lunaroute` model pointed at it is external, and an `ollama` model pointed at it is local.
- `NetworkAudit` sees `socket.getaddrinfo` and `socket.connect` on every thread, but not libpq (`inference/tests/netaudit.py`).
- The deadline tests use the real clock, with `BUDGETS = {attempt_s 0.6, call_s 1.5}` and `BOUND = call_s + 1.0` (`test_guarantees.py:100-108`, `:365-385`).
- `test_service.py:471-477` asserts the fake adapter gets `require_local` `[False, False, True]` for public, internal and confidential. `test_gate.py:128-133` asserts the same for the gate.
- `RecordingCache` in `test_guarantees.py` records every cache call. `test_cache_redis.py` runs against real Redis under the `redis` marker.

**Import rules.**

- Contract 1 in `platform/pyproject.toml:56-82` allows only `modules.** -> modules.*.contract`.
- Test packages sit inside the module trees, so an inference test **cannot** import `modules.guards.service`, `use_store` or `MemoryStore`.
- `lint-imports` also runs from `app/tests/test_architecture.py:4-12`.
- No caller of either contract exists outside the two modules, except `guards/tests/test_contract.py:13`.

**What does not exist:**

- No outbound-text hook between `ChatCall` / `EmbedCall` and `json.dumps`.
- No per-task flag in `TaskSpec`, and no `INFERENCE_GUARDS_*` setting.
- No way for an inference test to substitute guards' store.
- No error kind for a guard refusal, no leak test, and no egress assertion helper.
- No field on the request models that carries known bidder, person or reference values.
- No length cap on message contents or embed texts in the inference contract.

## Approach

### A. Where a destination is "local" (one predicate, checked twice)

`is_local_destination(rt, entry)` is true exactly when `effective_clearance("confidential", entry.provider, rt.base_urls.get(entry.provider), local_hosts) == "confidential"`. This is the predicate `runtime.describe` already uses (`runtime.py:156-160`).

- It is true for `ollama` at a host that is local by name, and for `fake`, an in-process double that opens no socket.
- It is false for `lunaroute` at any address, and for any `ollama` host that is not local.

**Rule L1, locality at connection time.** An attempt that skips the guards because its destination is local is sent with `require_local=True`, unless its provider is `fake`. The HTTP client then refuses any address that does not resolve local, with `not_local`, before connecting. Unscanned text can only reach an address verified local at connection time.

- The per-attempt flag is `gated.require_local or (local and provider != "fake")`.
- The gate's own flag at `gate.py:54` is unchanged, so the tests at `test_service.py:471` and `test_gate.py:128` still pass.
- Test: `test_guards_wiring.py::test_local_by_name_resolving_remote_sends_nothing_even_when_public`.
  - The fake server runs in TLS mode, and `ollama` is configured as `https://localhost:<port>`.
  - The `resolver` answers a non-loopback documentation address (`203.0.113.9`).
  - The public call must fail with `not_local`, and `NetworkAudit` must show **no `socket.connect`** to that address.
  - The `http`-scheme rule (`http_client.py:379`) cannot apply because the scheme is `https`. Without L1 the client would try that connect, so the test fails.
  - Positive control in the same test: the resolver answers `127.0.0.1`, and the same call is served over TLS.

### B. The protection pipeline (new file `modules/inference/protection.py`)

One `CallProtection` is built per call, after the gate. It does nothing when every eligible model is local.

**Sources.** The caller-derived strings, in the order the request carries them:

- the message contents (generate, decide, stream);
- then the decide options;
- or the embed texts.

The code-owned decide instruction template is not a source.

**Step 0: pre-flight.** This step runs once per call, before any cache access, and only when at least one eligible model is non-local. It is pure, with no I/O.

1. `redact` runs on every source. `known_names` is `known.persons` when the task does not pseudonymise, and `[]` when it does, so that person names get restorable placeholders. The scan still checks `known.persons`.
2. The **screen** runs: `scan` on the **original** sources, using the scan set of Rule S3 below over the untransformed sequence.
   - Declared level: the gate level.
   - Clearance: `internal`, which is what external models are capped at. The returned level does not depend on clearance.
   - Model: the id of the first non-local eligible model.
   - Known lists: from the request.

The **screen level** is the highest level among those scans. Both results are memoised for the attempts. Failures are handled by Approach C2.

**Step 1: transform.** This runs once per call and is memoised, the first time a non-local model is reached in the chain.

- When `TaskSpec.pseudonymise` is true, `pseudonymise(PseudonymiseRequest(text=redacted, scope=known.scope or trace_id, known_bidders, known_persons, known_references))` runs on every redacted source. The `PseudonymisedText` objects are kept in source order.
- `replaced` is the sum of `RedactionResult.removed` counts plus the sum of `len(issued.pseudonyms)`.
- `mapping_id` is the common `mapping_id` of the issued texts. If they disagree, the step fails with `guard_refused`.

**Step 2: build, per model and memoised by model id.** The service passes a builder that turns the transformed sources into the exact outbound object:

- chat: the list of `ChatMessage`, with the decide instruction built from the **transformed** options in this model's mode;
- embed: the list of texts.

The resulting strings are frozen in a tuple. The adapter call is built from these same string objects, and nothing is rebuilt between the scan and the send.

**Step 3: scan, per model and memoised by model id. Rule S3 is the scan set.** For one request to one non-local destination, let `C` be the caller-derived sequence in the order sent:

- the transformed message contents of the caller's messages, then the transformed options (decide);
- or the transformed embed texts, in batch order.

The scan set is:

- every string in `C` alone;
- every message content actually sent alone, including the decide instruction;
- `" ".join(C)`;
- `"".join(C)`.

When `C` has one element, the joins equal it and are not repeated. Every scan uses:

| Argument | Value |
| --- | --- |
| task | `spec.task` |
| model | `entry.id` |
| clearance | the model's effective clearance |
| level | the declared level |
| `known_bidders` | `known.bidders` |
| `known_names` | `known.persons` |
| `confidential_document_ids` | `known.references` |

The destination is allowed only if **every** scan in the set allows. A value split across entries is therefore seen whole: an identifier cut into two digit groups, an amount cut from its currency, or a known name cut across two entries.

**Declared level, Rule P1.**

- The gate's level when the task does not pseudonymise.
- `highest_level([gate level, "internal"])` when it does.

The floor is `internal`, and a confidential request stays confidential. The gate has already removed every external model for such a request. `personal` is refused by the gate, and by the scanner when found.

**Refusal.** The attempt raises `ProviderError("scan_refused")`, which is not retryable. The scan levels and the clearance are kept for the final error.

**Step 4: record, before every send.** This runs on each attempt, retries included, right before the adapter call.

1. `payload_digest(canonical)`, where `canonical = json.dumps([[role, content], ...] or [texts...], ensure_ascii=False, separators=(",", ":"))` over the frozen outbound strings.
2. `record_egress(EgressRecord(...))` with these fields:

| Field | Value |
| --- | --- |
| `at` | `datetime.now(timezone.utc)` |
| `task` | `spec.task` |
| `provider` | `entry.provider` |
| `model` | `entry.id` |
| `level` | the highest scan level of the set |
| `mapping_id` | from step 1 |
| `findings` | sorted finding kinds |
| `blocked` | `False` |
| `replaced` | from step 1 |
| `payload_digest` | the digest from step 4.1 |

3. The adapter is called only after `record_egress` returned.

Any failure raises `ProviderError("guard_unavailable")`, or `ProviderError("guard_refused")` for a `GuardsRefused` or a validation failure. Nothing is sent.

**Rule E1.** One egress record per send to a non-local destination, written before that send.

- A call served on its first attempt leaves exactly one record.
- A retried send leaves one record per send.
- A call that never left leaves none.

**Step 5: restore, Rule R1.** This applies only to generate on a pseudonymising task, and only inside a **non-local** attempt. The reply of that attempt goes through `restore(text, issued)` once per issued text of `prepared.issued`, in source order. These are the `PseudonymisedText` objects that produced what that attempt sent.

- A local attempt's reply is returned as is and never touches guards. That model received the original text.
- A restore failure raises `ProviderError("guard_unavailable")` inside that attempt. The reply is discarded and the chain moves on, for example to a local model.
- Decide needs no restore. The choice is computed by code from the labels and mapped back by index to the **original** options: `from_verbalized` receives the sent options, and `choose` receives the original ones.
- Embed needs no restore.

**Why the per-model scan runs inside the chain.** It avoids pseudonymisation writes and scans for external fallbacks when a local primary serves the call. A `scan_refused` attempt is non-retryable and moves on, which matches "treated like a non-eligible model".

**End of chain.**

- If every attempt failed with `scan_refused`, the service raises `PolicyBlocked(task, level=<highest scan level>, clearance=<highest effective clearance among the refused models>)` and hands the `blocked` row to the meter on the exception path.
- Mixed failures raise `NoModelAvailable`, as today.

### C. Bounding guards' time inside the call deadline (Rule T1)

Every guards call made by inference runs through `GuardRunner` in `protection.py`.

- It has a fixed pool of `INFERENCE_GUARDS_WORKERS` daemon threads, 4 by default. There is no queue: when no worker is free, the call fails at once with `guard_unavailable`.
- The caller waits at most `limit = min(INFERENCE_GUARDS_TIMEOUT_S (default 2.0), deadline - now)`.
  - `deadline` is the attempt budget's deadline inside the chain, and the call deadline in pre-flight.
  - A limit at or below 0 fails without running anything.
- On a timeout, the caller stops waiting and gets `guard_unavailable`. Nothing is sent. The abandoned job finishes on its worker within guards' own 18 s bound.
- A timeout or a `GuardsUnavailable` opens a breaker for `INFERENCE_GUARDS_BREAKER_S`, 30 s by default. While it is open:
  - every guards call through the runner fails at once with `guard_unavailable`, without calling guards;
  - local attempts are unaffected, because they never call the runner (Rule R1 included).
- A scan refusal or a `GuardsRefused` never opens the breaker.

So the whole-call deadline (G7: return before the deadline plus 1 s) covers guards' CPU work and its database writes, and pure guards work runs through the runner too.

A `record_egress` that times out on the caller's side can still commit later. The log can then hold a record for a send that did not happen. It can over-report, but never under-report.

### C2. Pre-flight failure (Rule F1)

If step 0 fails for any reason:

- the runner times out;
- no worker is free;
- the breaker is open;
- redaction raises `GuardsRefused`;
- the limit is at or below 0;

then, for that call:

1. Every non-local model is removed from the eligible chain, and local models remain.
2. The cache is neither read nor written.
3. Exactly one meter row is handed to the meter with outcome `failed`, `attempt=0`, no provider and no model, and `error_kind` set to `guard_unavailable` (runner failures) or `guard_refused` (`GuardsRefused`).
4. If no local model remains, the call raises `NoModelAvailable` (with kinds `guard_unavailable` or `guard_refused`) without any network or cache I/O, plus today's `no_model` row.

A scan inside the screen never fails this way. `scan_outbound` returns a refusal instead, for example `scanner_error` or `input_too_large`. A refusal only raises the screen level, at least to `confidential`, which turns the cache off (Approach E).

### D. Refusal paths and I/O (Rule G1, extended)

- **A gate refusal** does no I/O at all. This covers `PolicyBlocked`, `UnknownTask` and `OperationMismatch`, including the new stream refusal. It is unchanged, and `test_guarantees.py::test_refusal_path_is_free_of_network_io` covers it.
- **A scan refusal on a task that does not pseudonymise** does no network, cache or database I/O, **with the cache enabled** (rule G1b).
  - The pre-flight is pure.
  - The screen level, which is at least the level that makes the per-model scan refuse, has already turned the cache off.
  - The store functions are never called.
- **A pre-flight failure** with no local model does no network, cache or database I/O (rule F1).
- **A scan refusal on a pseudonymising task** comes after the pseudonymise write that produced the scanned text. That write is its only I/O, bounded by T1.

### E. Cache (Rule K1)

When every eligible model is local, the rule is unchanged: the gate level decides, as today.

When at least one eligible model is non-local, the cache is read and written only when all of the following hold:

- the pre-flight succeeded;
- `cacheable(operation, screen level, temperature)` is true, with the **screen level**, not the gate level (ruling 9);
- the task does not pseudonymise;
- the request carries no known values;
- redaction replaced nothing.

The screen scans the original text, so a request whose text the scan raises to `confidential` or `personal` is never cached, whichever model serves it in the end. That includes a local fallback after an external scan refusal. Under K1, the text sent to any destination equals the request text, so the key never names different text from what was sent.

The key is `cache_key(operation, fingerprint, request.model_dump_json(exclude={"known"}))`. `known` is excluded so that no digest of known names reaches Redis. The fingerprint now includes `pseudonymise`, so every existing key changes once.

The per-model scan can only be stricter than the screen through code-owned template text. Template lines hold no digits and no currency, which `test_protection.py::test_instruction_template_adds_no_finding` pins. So a call that read the cache never meets a scan refusal.

### F. Contract, registry and gate additions

- **`KnownValues(_PrivateModel)`**, added to `inference/contract.py`:
  - `scope: str | None` (1 to 200 characters);
  - `bidders`, `persons` and `references`: `list[str]` with `Field(default_factory=list, repr=False)`;
  - `is_empty()`.

  `GenerateRequest`, `DecideRequest` and `EmbedRequest` gain `known: KnownValues | None = Field(None, repr=False)`. Guards enforces 500 values per list and 200 characters per value. A list over those limits makes the scan refuse with `known_values_over_limit`, which fails closed.
- **`TaskSpec.pseudonymise: bool = False`** has YAML key `pseudonymise`. The shipped `registry.yaml` is unchanged. The test tasks live in the tests' own registries.
- **`ErrorKind`** gains `"scan_refused"`, `"guard_refused"` and `"guard_unavailable"`, none of them in `RETRYABLE`. No migration is needed.
- **Registry check.** Every model whose provider is not `fake` must have an `id` matching `EGRESS_MODEL_PATTERN` with no run of 5 or more digits, and every task name must match `EGRESS_TASK_PATTERN`. Both patterns come from `modules.guards.contract`. Otherwise the registry raises `RegistryError`.
- **Gate.** For `operation == "stream"` on a pseudonymising task, the gate raises `OperationMismatch("task 'x' pseudonymises its text and cannot stream")`. The check is pure and runs before choosing models.
- **Settings.** `InferenceSettings` gains three settings:

| Setting | Type, default and range | Environment variable |
| --- | --- | --- |
| `guards_timeout_s` | `float`, 2.0, > 0 | `INFERENCE_GUARDS_TIMEOUT_S` |
| `guards_breaker_s` | `float`, 30.0, ≥ 0 | `INFERENCE_GUARDS_BREAKER_S` |
| `guards_workers` | `int`, 4, 1 to 32 | `INFERENCE_GUARDS_WORKERS` |

### G. The guards port, and how tests reach it without breaking the import rules

`protection.py` defines the `GuardsPort` protocol with `redact`, `scan`, `pseudonymise`, `restore`, `digest` and `record`. `ContractGuards`, the production port, delegates each to `modules.guards.contract`.

`Runtime` gains `guards: GuardsPort` and `guard_runner: GuardRunner`, and `build_runtime(..., guards=None)` uses `ContractGuards()`.

Tests inject `tests/guards_double.py::MemoryGuards`:

- `redact` and `scan` call the **real** guards contract. Both are pure and use no store.
- `digest` is an HMAC with a fixed test key.
- `record` appends to a list.
- `pseudonymise` and `restore` use an in-memory map over the known values plus a list of amount strings given to the constructor.
- It has failure switches and per-method call counters.

`openai_fixtures.build_runtime` defaults to `MemoryGuards()`. The real store is covered by `test_guards_wiring_sql.py` (`integration`), and real Redis by `test_guards_wiring_redis.py` (`redis`).

Rejected: importing `modules.guards.service.use_store` from inference tests, which would break `lint-imports` contract 1.

### Rules and the test that fails if each one breaks

| Rule | Statement | Test |
| --- | --- | --- |
| L1 | Unscanned text reaches only a destination verified local at connection time | `test_guards_wiring.py::test_local_by_name_resolving_remote_sends_nothing_even_when_public` (TLS, non-loopback resolution, no connect) |
| S1 | Every string sent to a non-local destination was scanned (no gap between check and use) | `test_guards_wiring.py::test_sent_strings_are_exactly_the_scanned_strings` |
| S2 | No marker reaches a non-local destination on generate, decide (messages and options, both modes), embed, stream, a retry, or a fallback to a second external model | `test_guards_wiring.py::test_markers_never_reach_the_provider[...]` |
| S3 | Values split across the strings of one request are seen by the joined scans | `test_protection.py::test_split_values_are_refused[embed-digits\|embed-amount\|embed-known-name\|decide-digits\|decide-amount\|decide-known-name]`, `test_guards_wiring.py::test_split_values_never_reach_the_provider[embed\|decide]` |
| E1 | One egress record per send, written before it; none for a call that did not leave | `test_guards_wiring.py::test_one_record_per_send`, `::test_retry_writes_one_record_per_send`, `test_guards_wiring_sql.py::test_done_when_one_record_for_a_call_that_left` |
| E2 | A failing or slow egress record sends nothing to that destination | `test_guards_wiring.py::test_record_failure_sends_nothing`, `::test_record_hang_is_bounded_and_sends_nothing` |
| E3 | No egress record carries text | `test_guards_wiring_sql.py::test_egress_rows_hold_no_marker` |
| T1 | Guards' work is inside the call deadline (G7 bound) | `test_guards_wiring.py::test_slow_guards_are_bounded_by_the_call_deadline` |
| G1b | A scan refusal without pseudonymisation does no network, cache or store I/O, with the cache enabled | `test_guards_wiring.py::test_scan_refusal_with_cache_enabled_does_no_io`, `test_guards_wiring_redis.py::test_scan_refusal_with_redis_does_no_network_io` |
| K1 | The cache is decided on the screen level; a text raised to confidential or personal never touches the cache, even when a local model serves it | `test_guards_wiring.py::test_text_raised_by_screen_is_never_cached_even_when_local_serves`, `::test_redacted_call_neither_reads_nor_writes_the_cache`, `::test_clean_call_is_still_cached` |
| F1 | A pre-flight failure removes non-local models, skips the cache, writes one fixed meter row, and refuses if nothing local remains | `test_guards_wiring.py::test_preflight_failure_drops_external_models_and_skips_cache[timeout\|busy\|breaker\|redaction_refused]`, `::test_preflight_failure_without_local_model_is_refused_without_io` |
| R1 | Only a reply from a model that was sent pseudonymised text is restored; a local reply never touches guards | `test_guards_wiring.py::test_local_reply_is_returned_after_guards_fail_post_issue`, `test_protection.py::test_restore_uses_the_attempts_own_issues` |
| P1 | A pseudonymised text declares at least `internal`; `personal` is always refused; stream on a pseudonymising task is refused before any I/O | `test_protection.py::test_declared_level_floor_is_internal`, `test_gate.py::test_stream_on_pseudonymising_task_is_refused` |
| G9+ | No marker in any log, error or meter row on the guards paths | `test_guards_wiring.py::test_no_marker_in_logs_errors_or_meter_rows` |

## Work units

All paths are under `platform/` unless they start with `docs/`. `inf/` means `platform/modules/inference/`.

- No unit installs anything or creates a virtual environment. The dispatcher builds that outside the worktree.
- No unit writes an issue number in code or comments.
- Fake markers used throughout:
  - CIN: the 8-digit run `00000000`;
  - bidder: `Societe Fictive Omega`, passed in `known.bidders`;
  - amount: `9999 DT`;
  - person: `M. Fakename Alpha`;
  - split forms: `["0000", "0000"]`, `["9999", "DT"]` and `["Societe Fictive", "Omega"]`.

### U1: contract surface, error kinds, settings

- **Module:** `platform/modules/inference`, `platform/kernel`
- **Depends on:** none
- **Files:** `inf/contract.py`, `inf/adapters/base.py`, `kernel/config.py`, `inf/tests/test_contract.py`, `inf/tests/test_settings.py`
- **Change:**
  - In `inf/contract.py`:
    - Add `KnownValues(_PrivateModel)` with `scope: str | None = Field(None, min_length=1, max_length=200, repr=False)`, the lists `bidders`, `persons` and `references` (each `list[str] = Field(default_factory=list, repr=False)`), and `is_empty() -> bool`.
    - Add `known: KnownValues | None = Field(None, repr=False)` to `GenerateRequest`, `DecideRequest` and `EmbedRequest`.
    - Add `pseudonymise: bool = False` to `TaskSpec`. Its docstring says it is off by default and that stream is refused when it is on.
    - Update the module docstring: guards runs on every non-local call, and local calls are not scanned because nothing leaves AFI.
  - In `inf/adapters/base.py`: add `"scan_refused"`, `"guard_refused"` and `"guard_unavailable"` to `ErrorKind`. `RETRYABLE` is unchanged.
  - In `kernel/config.py`, `InferenceSettings`: add `guards_timeout_s: float = Field(2.0, gt=0)`, `guards_breaker_s: float = Field(30.0, ge=0)` and `guards_workers: int = Field(4, ge=1, le=32)`.
- **Tests:**
  - `test_contract.py::test_known_values_hidden_from_repr_and_validation_errors`
  - `::test_known_defaults_to_none_and_task_spec_pseudonymise_defaults_false`
  - `::test_new_error_kinds_are_not_retryable`
  - `test_settings.py::test_guards_settings_defaults_and_env`: defaults, an environment override, 0 workers refused, 1 worker accepted.
- **Done when:** `cd platform && pytest modules/inference/tests/test_contract.py modules/inference/tests/test_settings.py -rs` is green.

### U2: registry flag, egress-shape check, stream refusal in the gate

- **Module:** `platform/modules/inference`
- **Depends on:** U1
- **Files:** `inf/registry.py`, `inf/gate.py`, `inf/tests/test_registry.py`, `inf/tests/test_gate.py`
- **Change:**
  - `registry.py`:
    - Carry `pseudonymise` through `_RawTask` and the rebuild at `registry.py:206`.
    - Add the egress-shape check from Approach F. Import the patterns from `modules.guards.contract`.
  - `gate.py`: add the stream refusal from Approach F, after the operation check and before the level. It stays pure.
- **Tests:**
  - `test_registry.py::test_pseudonymise_flag_loads_and_defaults_off`
  - `::test_unknown_task_key_still_rejected`
  - `::test_model_id_with_five_digit_run_is_rejected`: boundary cases, where 4 digits pass, 5 digits fail, and `fake` is exempt.
  - `::test_shipped_registry_passes_egress_shapes`
  - `test_gate.py::test_stream_on_pseudonymising_task_is_refused`: under `NetworkAudit`, no events. `generate` on the same task is not refused.
  - The existing `test_gate.py::test_require_local_follows_the_level` is unchanged and green.
- **Done when:** `cd platform && pytest modules/inference/tests/test_registry.py modules/inference/tests/test_gate.py -rs` and `lint-imports` are green.

### U3: protection core (port, runner, per-call protection)

- **Module:** `platform/modules/inference`
- **Depends on:** U1
- **Files:** `inf/protection.py` (new), `inf/tests/guards_double.py` (new), `inf/tests/test_protection.py` (new)
- **Change:** implement Approach A, B, C, C2, E and G exactly.
  - `GuardsPort`, a Protocol:
    - `redact(text, known_names) -> RedactionResult`
    - `scan(OutboundScanRequest) -> OutboundScan`
    - `pseudonymise(PseudonymiseRequest) -> PseudonymisedText`
    - `restore(text, issued) -> str`
    - `digest(payload) -> str`
    - `record(EgressRecord) -> EgressRecord`
  - `ContractGuards`, which delegates each method to `modules.guards.contract`.
  - `GuardRunner(workers, timeout_s, breaker_s, clock)`:
    - `run(fn, *, deadline: float) -> T` waits at most `min(timeout_s, deadline - clock())` and does not queue.
    - It raises `ProviderError("guard_unavailable")` on a timeout, when no worker is free, when the breaker is open, or when the limit is at or below 0.
    - A `GuardsUnavailable` from `fn` becomes `guard_unavailable` and opens the breaker.
    - Any other `GuardsError`, or an unexpected exception, becomes `guard_refused`.
    - Errors are raised `from None` and carry no text.
    - It provides `stats()`, `close()` and `breaker_open()`.
  - `is_local_destination(rt, entry)`.
  - `scan_set(C, sent_message_contents) -> tuple[str, ...]`, implementing Rule S3. It deduplicates, so the joins are not repeated when `len(C) == 1`.
  - `CallProtection(rt, spec, request, operation, gate_level, trace, call_deadline)`:
    - `preflight(eligible) -> Preflight | None`. It runs step 0 when some eligible model is non-local and returns `None` when all are local. On failure it returns `Preflight(failed_kind=...)` and never raises.
    - `eligible_after(preflight, eligible)` drops non-local models when `failed_kind` is set.
    - `cache_allowed(preflight, operation, temperature) -> bool` implements K1. Note that `cacheable` takes the screen level.
    - `prepare(entry, budget, build) -> Prepared` implements steps 1 to 3, memoised. It raises `ProviderError("scan_refused" | "guard_refused" | "guard_unavailable")`.
    - `record_send(entry, prepared, budget)` implements step 4.
    - `restore(prepared, text, budget) -> str` implements step 5, using only `prepared.issued`.
    - `refusal() -> (level, clearance) | None`.
  - `Prepared` is a frozen dataclass: `outbound`, `scanned: tuple[str, ...]`, `level`, `findings`, `replaced`, `mapping_id`, `issued: tuple[PseudonymisedText, ...]`, `sent_options: tuple[str, ...] | None`.
  - The logger is `afi.inference.protection`. It logs only kinds, counts and model ids.
  - `tests/guards_double.py` provides two doubles. Both import only `modules.guards.contract` and `modules.inference.*`.
    - `MemoryGuards`, as in Approach G:
      - counters `calls[name]`;
      - switches `fail_record`, `hang_record_s`, `fail_digest`, `fail_pseudonymise`, `fail_restore`, `hang_scan_s`, `hang_redact_s` and `refuse_redact`;
      - a `records` list.
    - `SpyGuards`, which records every scanned text.
- **Tests** (`test_protection.py`):
  - `test_local_destination_predicate`:
    - `ollama` at `127.0.0.1` is local;
    - `ollama` at `ollama.example.test` is not;
    - `lunaroute` at `127.0.0.1` is not;
    - `fake` is local.
  - `test_redaction_applies_to_every_source`: the CIN is absent from `Prepared.outbound`, and the instruction template is intact.
  - `test_scan_set_contains_each_string_and_both_joins`: the exact set for 1, 2 and 3 strings, in order.
  - `test_split_values_are_refused`, with 6 parametrised cases: embed and decide options, each with digits, amount and known name. Each string alone is clean (asserted), and the destination is refused.
  - `test_declared_level_floor_is_internal`: boundary cases, public raised to internal when pseudonymising, public unchanged otherwise.
  - `test_amount_without_pseudonymisation_is_scan_refused`
  - `test_amount_with_pseudonymisation_is_allowed_and_counted`
  - `test_bidder_name_only_detected_when_known`
  - `test_screen_level_rises_for_amount_and_personal`
  - `test_preflight_failure_kinds[timeout|busy|breaker|redaction_refused|limit_zero]`: each returns `failed_kind` and never raises.
  - `test_cache_allowed_rule`: every K1 branch.
  - `test_instruction_template_adds_no_finding`: options of digits and currency words. The scans of each sent instruction alone yield no level above the screen of `C`.
  - `test_runner_timeout_returns_within_limit_and_opens_breaker`, `test_runner_busy_fails_fast`, `test_breaker_skips_guards_calls`, `test_scan_refusal_does_not_open_breaker`
  - `test_errors_carry_no_text_or_cause`
  - `test_restore_uses_the_attempts_own_issues`
  - `test_restore_failure_is_guard_unavailable`
- **Done when:** `cd platform && pytest modules/inference/tests/test_protection.py -rs` and `lint-imports` are green.

### U4: wire the service and the runtime

- **Module:** `platform/modules/inference`
- **Depends on:** U2, U3
- **Files:** `inf/service.py`, `inf/runtime.py`, `inf/tests/openai_fixtures.py`, `inf/tests/test_runtime.py`
- **Change:**
  - `runtime.py`:
    - `Runtime` gains `guards` and `guard_runner`.
    - `build_runtime(..., guards=None)` defaults to `ContractGuards()` and builds the runner from the settings, with no I/O.
    - `shutdown` closes the runner.
    - `describe` adds `"guards": rt.guard_runner.stats()`.
  - `service.py`, in `_serve` and `stream`, after `_gate`, in this order:
    1. Build `CallProtection`.
    2. `pre = protection.preflight(gated.eligible)`.
    3. If `pre` failed, hand the F1 meter row (`failed`, `attempt=0`, `error_kind=pre.failed_kind`) to the meter.
    4. `eligible = protection.eligible_after(pre, gated.eligible)`.
    5. If `eligible` is empty, raise `NoModelAvailable` through the existing `_no_model` path.
    6. The cache is used only if `pre is None` with today's rule, or `protection.cache_allowed(pre, ...)`. The key uses `request.model_dump_json(exclude={"known"})`.
    7. Then run `run_chain(eligible, ...)`.

    The cache read therefore always comes after the pre-flight.
  - In every attempt (generate, decide, embed, stream):
    - Local path: build from the original request with `require_local = gated.require_local or model.provider != "fake"`. No guards, no restore.
    - Non-local path, in order:
      1. `prepared = protection.prepare(model, budget, build)`;
      2. `protection.record_send(model, prepared, budget)`;
      3. build the call from `prepared.outbound` with `require_local = gated.require_local`;
      4. for decide, `from_verbalized(reply.text, lbls, list(prepared.sent_options))` and `choose(dist, lbls, request.options)`;
      5. for generate on a pseudonymising task, `protection.restore(prepared, reply.text, budget)`.
  - After `run_chain`: if every attempt's `error_kind == "scan_refused"`, record the attempts, hand a `blocked` row to the meter, and raise `PolicyBlocked(task, *protection.refusal())`. Otherwise follow today's path.
  - Update the module docstring.
  - `openai_fixtures.py`: `build_runtime` gains `guards=None`, defaulting to `MemoryGuards()`.
- **Tests:**
  - `test_runtime.py::test_build_runtime_defaults_to_contract_guards_without_io`, under `NetworkAudit`.
  - `test_runtime.py::test_describe_reports_guards_stats_without_text`.
  - The whole existing suite stays green unchanged, apart from the fixture default. That includes `test_guarantees.py`, `test_service.py::test_require_local_reaches_the_adapter`, `test_stream.py`, `test_cache*.py` and `test_validation_privacy.py`.
- **Done when:** `cd platform && pytest modules/inference -rs` and `lint-imports` are green.

### U5: leak and wiring tests through the fake provider (the done-when, no database)

- **Module:** `platform/modules/inference`
- **Depends on:** U4
- **Files:** `inf/tests/test_guards_wiring.py` (new)
- **Change:**
  - Tests only. They use `FakeHTTPServer` (with `tls=` from `tls_certs.py` for L1), `openai_handler`, `build_runtime` with `MemoryGuards` or `SpyGuards`, `NetworkAudit`, and a `RecordingCache` over `MemoryCache` (a local copy of the pattern in `test_guarantees.py`).
  - Every recorded request (body bytes and headers, decoded) is searched for each marker, its digit run and its case-folded form.
  - The registry holds:
    - the standard models;
    - a pseudonymising task for each of generate, decide and embed;
    - a `lunaroute`-only task;
    - a `lunaroute`-then-`ollama` task.
- **Tests:**
  - `test_markers_never_reach_the_provider`, parametrised over generate, decide (logprobs), decide (verbalised), embed and stream. Markers go in every message, in the options and in the texts.
    - Non-pseudonymising `lunaroute`-only task: the CIN is redacted and the call leaves. An amount or bidder marker gives `PolicyBlocked` with zero requests.
    - Pseudonymising tasks: the call leaves with placeholders, and no marker appears. The generate reply `reply:[BIDDER_A]` is restored to the bidder.
  - `test_split_values_never_reach_the_provider[embed|decide]`: the three split forms. Each gives `PolicyBlocked` on a `lunaroute`-only task with zero requests. With a local `ollama` fallback, `ollama` serves.
  - `test_one_record_per_send`: one record, with provider, level, `replaced` ≥ 1, a 64-hex digest, and no marker.
  - `test_retry_writes_one_record_per_send`: a 503, then OK, gives 2 records and 2 clean bodies.
  - `test_fallback_to_second_external_model_is_rescanned`
  - `test_scan_refusal_falls_back_to_local`
  - `test_scan_refusal_with_cache_enabled_does_no_io`, with cache enabled through `RecordingCache` and no local fallback, for an internal text with `9999 DT`:
    - `PolicyBlocked` is raised;
    - `cache.calls == []`;
    - no socket event (`NetworkAudit`);
    - zero requests;
    - `MemoryGuards.calls` for digest, record, pseudonymise and restore are all 0;
    - the meter rows are `failed/scan_refused` and `blocked`.
  - `test_text_raised_by_screen_is_never_cached_even_when_local_serves`, cache enabled, chain `lunaroute` then local `ollama`, the same text sent twice:
    - `ollama` serves both;
    - `cache.calls == []`;
    - `ollama` receives 2 requests.
  - `test_redacted_call_neither_reads_nor_writes_the_cache`: a public text with the CIN, cache enabled, gives `cache.calls == []`.
  - `test_clean_call_is_still_cached`: the same call without a marker gives one request and a hit on the second call.
  - `test_preflight_failure_drops_external_models_and_skips_cache[timeout|busy|breaker|redaction_refused]`, cache enabled, chain `lunaroute` then local `ollama`:
    - `ollama` serves;
    - `lunaroute` receives zero requests;
    - `cache.calls == []`;
    - exactly one meter row with `attempt == 0`, `outcome == "failed"`, `error_kind in {guard_unavailable, guard_refused}` and no provider.
  - `test_preflight_failure_without_local_model_is_refused_without_io`:
    - `NoModelAvailable`;
    - zero requests;
    - `cache.calls == []`;
    - no socket event;
    - within `BOUND`.
  - `test_local_reply_is_returned_after_guards_fail_post_issue`, on a pseudonymising generate task with chain `lunaroute` then local `ollama`, and `MemoryGuards(fail_record=True)` so that pseudonymise issues mappings and then the record fails and opens the breaker:
    - `ollama` answers;
    - the caller gets `ollama`'s reply unchanged;
    - `calls["restore"] == 0`;
    - zero requests to `lunaroute`.
  - `test_sent_strings_are_exactly_the_scanned_strings`
  - `test_record_failure_sends_nothing`
  - `test_record_hang_is_bounded_and_sends_nothing`
  - `test_slow_guards_are_bounded_by_the_call_deadline`
  - `test_breaker_opens_and_local_still_serves`
  - `test_local_by_name_resolving_remote_sends_nothing_even_when_public`, per Approach A: TLS server, `https://localhost`, resolver to `203.0.113.9`, `not_local`, no connect event, and a positive control.
  - `test_pseudonymising_task_refuses_stream_before_io`
  - `test_local_destination_writes_no_record_and_is_not_scanned`
  - `test_no_marker_in_logs_errors_or_meter_rows`: caplog at DEBUG over the scenarios above, using the G9 search of `test_guarantees.py:447`.
- **Done when:** `cd platform && pytest modules/inference/tests/test_guards_wiring.py -rs` is green.

### U6: real-store and real-Redis tests, documentation

- **Module:** `platform/modules/inference`
- **Depends on:** U4
- **Files:** `inf/tests/test_guards_wiring_sql.py` (new), `inf/tests/test_guards_wiring_redis.py` (new), `inf/README.md`
- **Change:**
  - SQL test:
    - `pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), ...)]`, following `inf/tests/test_guarantees_sql.py`.
    - It runs `ContractGuards()` over a fake `lunaroute` server, with the unique task names `proc.leak_sql` and a pseudonymising variant.
    - It filters `list_egress(since=t0)` by task.
  - Redis test: the `redis` marker, with the same skip pattern as `inf/tests/test_cache_redis.py`. It uses a real `RedisCache` in `BoundedCache`, under `NetworkAudit`.
  - README (French): a new section "Garde des sorties (guards)". It covers:
    - the local predicate and L1;
    - the pre-flight and its failure rule F1;
    - the order redact, pseudonymise, scan (S3 with both joins), record, send, restore (R1);
    - one record per send;
    - P1;
    - the stream refusal;
    - K1 on the screen level;
    - T1 and the over-report consequence;
    - the refusal I/O rules;
    - the three settings;
    - the new error kinds;
    - the limits: the 200,000-character total per request to an external destination, and bidder names recognised only through `known`.
  - Add rows to the guarantees table for L1, S1 to S3, E1 to E3, T1, G1b, K1, F1, R1 and P1.
- **Tests:**
  - `test_guards_wiring_sql.py::test_done_when_one_record_for_a_call_that_left`: exactly one record (`lunaroute`, `internal`, `replaced` ≥ 1, `blocked` false), and clean server bodies.
  - `test_guards_wiring_sql.py::test_pseudonymised_call_restores_through_the_real_store`
  - `test_guards_wiring_sql.py::test_refused_call_leaves_no_record`
  - `test_guards_wiring_sql.py::test_egress_rows_hold_no_marker`
  - `test_guards_wiring_redis.py::test_scan_refusal_with_redis_does_no_network_io`: an internal `9999 DT` text to a `lunaroute`-only task with a real Redis cache gives `PolicyBlocked`, no socket event at all (Redis included), and zero requests.
  - `test_guards_wiring_redis.py::test_clean_call_uses_redis`: control.
- **Done when:** `cd platform && pytest modules/inference/tests/test_guards_wiring_sql.py modules/inference/tests/test_guards_wiring_redis.py -rs` is green with PostgreSQL and Redis available, and the whole `pytest -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, error kinds and settings: everything else imports them |
| 2 | U2, U3 | Both need only U1. U2 owns `registry.py`, `gate.py` and their tests; U3 owns three new files. No shared file |
| 3 | U4 | Needs the gate refusal (U2) and the protection core (U3). Owns `service.py`, `runtime.py`, `openai_fixtures.py` and `test_runtime.py` |
| 4 | U5, U6 | Both test the wired service. U5 owns `test_guards_wiring.py`; U6 owns the SQL and Redis test files and `README.md`. No shared file |

## Test strategy

- **Three points of truth.** The rules table, the named tests and the code.
  - Leak tests assert on what the fake server **received**.
  - Cache tests assert on the calls the cache object **received**. The Redis test asserts on socket events.
  - Egress tests assert on what the guards contract **lists**.
- **Commands,** from `platform/`: `lint-imports`, `pytest modules/inference -rs`, then `pytest -rs`.
- **Services.**
  - `test_guards_wiring_sql.py` needs PostgreSQL, and `test_guards_wiring_redis.py` needs Redis. CI starts both, and the autouse fixture in `platform/conftest.py` migrates the database.
  - Locally, without them, these tests are skipped, which is allowed only outside CI.
  - No test needs AFI's data.
- **Timing.** Real clock with the `BUDGETS` of `openai_fixtures.py` (call 1.5 s, bound 2.5 s). The hang switches sleep for 5 s, well past the bound.
- **Not covered deterministically.**
  - The real LunaRoute format (a known limit of #5).
  - Guards' recall on real AFI data (a known limit of #6).

## Edge cases

- **One-string sequences.** An empty source, or a sequence with one element. The joins are not repeated.
- **Split values.**
  - An identifier split into two digit groups, an amount separated from its currency, and a known name split across entries are all caught by the joins (S3).
  - Two separate numbers that happen to form an identifier when joined are refused. This is an accepted over-refusal, and it fails closed.
- **Size.** The joined strings of one request count in full against guards' 200,000-character scan limit. A request to an external destination with more caller text than that is refused there (`input_too_large`). Embed callers keep batches under that total for external models. Local models are unaffected.
- **Decide options after redaction.**
  - Two options can become identical after redaction. The labels still distinguish them, and a verbalised answer quoting the option text gives `invalid_response` and a fallback.
  - The choice always maps back to the original options by index.
  - Over 20 options switch to the verbalised mode (`service.py:191-192`).
- **Over the limits.** A digest input over 1,000,000 characters gives `guard_refused`. `known` lists over the limits make the scan refuse.
- **Scope.** A pseudonymising call without `known.scope` uses the trace id as its scope.
- **Placeholders.** Placeholder-shaped input is neutralised by guards (`guards/pseudonyms.py:27-29`). Redaction tokens are not flagged by the scan.
- **Pre-flight on an all-local chain.** No guards work runs, and today's cache rule applies.
- **Breaker timing.**
  - The breaker opens while a call is between record and send. The record has returned, so the send proceeds.
  - The breaker opens after mappings were issued. Local fallbacks still serve, unrestored and correct (R1).
- **Retries.** A retry after a `server` error writes a second record.
- **Database down.** The meter database being down still never delays a call (G10). The guards database being down makes external attempts fail after one bounded wait, then at once through the breaker, and local models still serve.

## Project rules

- **Numbers from code.** Not touched. Decisions are computed by `choose` over the original options. Amounts are restored byte for byte (guards R16).
- **Humans decide.** Not touched.
- **Data protection.** This issue is where the rule is enforced.
  - Personal data is redacted before every external call.
  - `personal` is refused at the gate and by the scanner.
  - Confidential requests never reach an external model.
  - Known confidential values, even when split across strings, make the scan refuse unless they are pseudonymised.
  - Every send is recorded first, without its text.
  - Local destinations are not redacted. Per ruling 2, nothing leaves AFI, and L1 makes that true at connection time.
- **Model calls.** Every model call goes through `inference` by task name.
- **No cross-module import outside `contract.py`.** `inference` imports only `modules.guards.contract`, from `protection.py`, `registry.py` and the test double. `lint-imports` is a gate in every unit.
- **No key in the repository.** None added. Tests use `FAKE_KEY`.
- **Citations, languages.** Not touched. The README is in French.
- **Every rule has a test with boundaries.**
  - The 5-digit run: 4 digits pass, 5 fail.
  - The level floor.
  - The runner limit at or below 0.
  - Workers: 0 refused, 1 accepted.
  - One-element sequences.

## Interaction surface

- **Consumers of the inference contract:** none outside the module. The new `known` field is optional.
- **Consumers of the guards contract:** none until now. This issue is the first.
- **Module boundaries:** `modules.inference` imports `modules.guards.contract` only.
- **Schema:**
  - No new table or column.
  - `inference.calls.error_kind` gets three new values, which fit `String(32)` with no CHECK.
  - Guards' `egress_log` receives rows.
- **Health:** `/health/inference` (`app/api.py:36-53`) shows guards stats as counts and flags.
- **Events and jobs:** none today. The background budget (call 600 s) covers guards' bound.
- **Screens:** none.
- **Parallel work:** no file of this plan is in identity, audit, the `proc_contracts` routes or `.github/workflows`. `kernel/config.py` only gains three appended fields, so any conflict would be textual and trivial.

## Risks and open questions

- No **BLOCKING** question.
- **Guards defects:** none found, so guards is not edited. Two behaviours shape the plan:
  - `payload_digest` reads the key on every call, which costs one round trip per send.
  - Guards has no deadline parameter, which is why the runner bounds the time instead (T1).
- **Recorded rulings** (no longer open):
  - the level floor reading of ruling 4;
  - scan refusals recorded in `inference.calls`, not in the egress log;
  - an over-reporting egress log;
  - the pre-flight failure rule (F1).
- **Non-blocking: known values.** Bidder names, person names and references are recognised only when the caller passes them in `known`. No caller exists yet. The callers (proc_legal, retrieval) fill it in their own issues.
- **Non-blocking: request size.** Requests to an external destination are capped at 200,000 characters of caller text in total, through the joined scans. A caller that needs larger embed batches splits them, or a follow-up lets inference split a batch into several requests, each scanned and recorded.
- **Open blocker issues:**
  - #6 (guards) and its pull request #101 are open. This branch is stacked on it and assumes the guards contract as at 67d7ec6. If #101 changes the contract, U3 and U6 follow it.
  - #5 is closed.

## Verification

1. **Gates,** from `platform/`: `lint-imports`, `pytest modules/inference -rs`, then `pytest -rs`.
2. **The real path,** in the stack (`docker compose up`):
   - point `LUNAROUTE_BASE_URL` at a fake server on the host;
   - call `generate` on an internal task with a fake ID in the text;
   - check that the server body shows `[CIN]`;
   - check that `GET /health/inference` shows guards stats;
   - check that `list_egress()` shows one record with no text.

   The tests already cover this. A manual run only confirms the image wiring (`/dockerize-local`).
3. **Regression signs:**
   - an external call without an egress record;
   - a climbing `guard_unavailable` rate in `inference.calls`;
   - a marker test failing;
   - a G7 bound failure.

## Out of scope

- Streaming with restoration. A pseudonymising task refuses `stream`. The follow-up buffers placeholders across chunks.
- `wrap_untrusted` for documents. The caller that builds prompts from documents wraps them.
- Asynchronous `blocked=True` egress records for scan refusals.
- Splitting large embed batches into several scanned requests.
- `label_*` at ingestion. `transcribe` and `speak`.
- An in-memory digest-key cache in guards.
- Any caller filling `known`.

## Design review

Round 1: Codex `gpt-6.1-sol`, effort `max`. Audit and red team, both valid.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - **Blocker, both reviewers: split values in one request evade the scan.** Each embed entry was scanned alone while the batch is sent in one request, so `["0000", "0000"]`, an amount cut from its currency, or a known name split across entries passed.
    - The plan now applies Rule S3 (ruling 8) to every request (chat, decide options, embed): each string alone, plus the whole sequence joined with a space and with nothing.
    - Tests: `test_protection.py::test_split_values_are_refused` (6 cases, embed and decide) and `test_guards_wiring.py::test_split_values_never_reach_the_provider`.
  - **Major, both reviewers: the cache was read before the scan.** An amount passed redaction unchanged, so Redis was read (network I/O) before the refusal, and a local fallback could cache the reply.
    - The pure pre-flight screen now runs before any cache access, and the cache is decided on the screen level (ruling 9, K1).
    - Tests: `test_scan_refusal_with_cache_enabled_does_no_io`, `test_text_raised_by_screen_is_never_cached_even_when_local_serves`, `test_guards_wiring_redis.py::test_scan_refusal_with_redis_does_no_network_io`.
  - **Major, audit: pre-flight failures had no defined path.**
    - Rule F1 (ruling 10) now applies: non-local models are dropped, the cache is skipped, one `failed` row is written with `attempt=0` and a fixed kind, and the call is refused when nothing local remains.
    - Tests: `test_preflight_failure_drops_external_models_and_skips_cache[...]`, `test_preflight_failure_without_local_model_is_refused_without_io`, `test_protection.py::test_preflight_failure_kinds`.
  - **Major, audit: the L1 test could pass without L1,** because plain HTTP to a non-loopback address is already refused.
    - The test now uses the TLS fake server at `https://localhost` with a resolver to a non-loopback address. It asserts `not_local` and no connect event, and has a positive control (ruling 11).
  - **Major, red team: restoration could defeat the local fallback.**
    - Rule R1 (ruling 12): restoration happens only inside a non-local attempt, with that attempt's `prepared.issued`. Local replies never touch guards.
    - Tests: `test_local_reply_is_returned_after_guards_fail_post_issue`, `test_protection.py::test_restore_uses_the_attempts_own_issues`.
  - **Minor, audit: the reference to `docs/PLAN.md`,** which is not tracked. It is removed, and the header now says where the scope comes from.
- **Raised and rejected:** none.
- **Could not be checked:** the reviewers could not run pytest or lint-imports, because the supplied environment lacked their dependencies. Their detector probes were dependency-free and confirmed the split-value cases. Round 2 should run against the dispatcher's environment if one is available.
