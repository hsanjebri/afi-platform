# Rewrite the shared module contracts (inference, guards, identity, audit)

- **Issue:** #2
- **Status:** Approved
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/kernel` (one new file), `platform/modules/inference`, `platform/modules/guards`, `platform/modules/identity`, `platform/modules/audit`
- **Plan item:** S1-01 (phase 1, wave 0)
- **Date:** 2026-11-27

## Context

The four shared modules that both products (Dalila and Rassed) build on, `inference`, `guards`,
`identity` and `audit`, have typed stub contracts that were written before the team's architecture
was settled. They no longer match it: inference has no `decide`, `stream`, `transcribe` or `speak`,
no data levels and no clearance per model; guards has no pseudonymisation and no outbound scanner;
identity's roles are a placeholder list; audit cannot record sources, calculation or validation.
Wave 0 exists so that the implementation issues (#5 inference, #6 data protection, #7 identity,
#8 audit) and every consumer can build in parallel against fixed contracts.

This issue is **contracts only**: the typed functions and Pydantic models in each `contract.py`,
matching stub functions in each `service.py` that still raise `NotImplementedError`, and contract
tests that pin the shapes and the boundary rules the models enforce. Nothing calls a model, stores a
row or checks a password here.

The architecture document is not in the repository. Its relevant content, as recorded by the team,
is the reference for this plan: inference is the only door to any model; callers name a task
(`dalila.route`, `proc.legal_qa`), never a model; operations are generate, stream, decide (typed
choice among allowed options with a probability per option), embed, transcribe, speak; every call
crosses a policy gate, a cache, a router reading a registry, resilience (retry, fallback) and a meter
(trace, tokens, cost, latency per task and model); each task has a priority class (live or
background); each model has a clearance, LunaRoute models start at "internal". Data has four levels,
public, internal, confidential, personal; anything unlabelled counts as confidential; the gate blocks
a call whose highest label exceeds the model's clearance and fails closed. Guards adds
pseudonymisation with a stored mapping, an outbound scanner (amounts, known bidder names, IDs of
confidential documents, national ID and registration numbers) and a "what left AFI" egress log.
Identity has ten roles (below); integrators use API keys, not accounts; accounts are invite-only.
Audit records who, what, sources, calculation and validation, and every module writes to it.

## Current state

All paths are relative to `platform/`, read on the worktree cut from fresh `main` (`cb769a1`).

- `modules/inference/contract.py:14`: `PLANNED = ['complete', 'embed', 'list_tasks']`. Functions
  `complete` (`:59`), `embed` (`:65`), `list_tasks` (`:71`), `health` (`:77`). Models `Message`
  (`:17`), `CompletionRequest` (`:22`, with `confidential: bool = False`), `CompletionResult`
  (`:30`), `EmbeddingRequest` (`:39`), `EmbeddingResult` (`:45`), `TaskRoute` (`:52`, with
  `allow_external: bool`, per task). Provider is an inline `Literal["lunaroute", "ollama"]` repeated
  at `:33`, `:48`, `:54`. No data level, no clearance, no `decide`/`stream`/`transcribe`/`speak`.
- `modules/guards/contract.py:14`: `SCHEMA = None  # owns no tables`; `:15` `PLANNED =
  ['redact_personal_data', 'check_outbound', 'wrap_untrusted']`; `:18` `PersonalDataKind`;
  `:21` `RedactionResult`; `:26` `GuardDecision`; `:37` `check_outbound(text, confidential: bool,
  destination)`. No pseudonymisation, no mapping, no scan findings, no egress log.
- `modules/identity/contract.py:13`: `Role = Literal["director_general", "procurement_officer",
  "commission_member", "viewer", "admin"]`; `:16` `User(id, display_name, roles)`; functions
  `authenticate` (`:22`), `get_user` (`:28`), `has_role` (`:34`). No invitation, no API client.
- `modules/audit/contract.py:14`: `AuditEvent(actor, action, target, at, human_confirmed: bool =
  False, details)`; `record` (`:23`), `list_events(target=None, limit=100)` (`:29`). No sources,
  calculation or validation fields; no id.
- Every function in the four contracts lazy-imports its service in the body and delegates (pattern
  shared with `modules/insights/contract.py`); every `service.py` function calls `_planned(fn)`, which
  raises `NotImplementedError(f"<module>.{fn} is planned, not built yet")`.
- Each module's `tests/test_contract.py` has two tests: `test_health_reports_stub` (asserts module,
  `status == "stub"`, `db_schema`, `details["planned"] == contract.PLANNED`, every planned name
  callable) and `test_planned_function_not_built_yet` (one call raises `NotImplementedError`; the
  inference one calls `complete(CompletionRequest(...))`). They use `from modules.<m>.contract import *`.
  `modules/guards/tests/test_contract.py:9` asserts `h.db_schema == None`.
- `kernel/health.py:16`: `stub_health(module, db_schema, planned)` builds the stub envelope.
- Conventions (prior art): `typing.Literal` aliases, never `Enum` (`modules/proc_contracts/contract.py:9`,
  `kernel/results.py`); plain `BaseModel`; `Field` for defaults and constraints
  (`modules/proc_or/contract.py` uses `Field(10_000, ge=100, le=200_000)` and
  `model_validator(mode="after")`); domain exceptions live in the contract
  (`EventRejected`, `ReadOnlyStore` in `modules/proc_contracts/contract.py`). Pydantic `>=2.7`,
  Python 3.12 (`pyproject.toml`).
- Import-linter (`pyproject.toml:51-76`): modules are independent except through
  `modules.*.contract`; kernel imports no module and no entry point; modules never import `app`.
- CI (`.github/workflows/tests.yml`) runs `lint-imports` then `pytest -rs` in `platform/`. No ruff,
  no mypy.

**What does not exist**

- No data-level or clearance concept anywhere (kernel or modules); the only sensitivity signal is a
  boolean `confidential`.
- No model registry type and no per-model anything; task names are free strings with no format.
- No streaming or async contract anywhere in the codebase.
- No pseudonym mapping, no restore, no scanner findings type, no egress record.
- None of the roles `super_admin`, `dalila_admin`, `afi_agent`, `committee_secretariat`,
  `evaluation_member`, `technical`, `finance`, `legal_admin`. No invitation, no API-key client.
- No audit sources, calculation, validation or id; no module writes audit events.
- No consumer of any of the four contracts outside its own module, apart from `health()` (below).
- No `docs/` directory on `main`; this plan creates `docs/plans/`.
- All four services are stubs; nothing is implemented, and nothing will be after this plan either.

## Approach

Rewrite the four `contract.py` files in the existing style (Literal aliases, plain `BaseModel`,
lazy delegation, `PLANNED` + `stub_health`), with matching stub functions in each `service.py`, and
put the one vocabulary that two contracts share, the data levels, in a new kernel file:

- **`kernel/data_levels.py`** owns `DataLevel`, `ModelClearance` and three pure, implemented
  helpers (ordering, "unlabelled counts as confidential", "does this clearance admit this level").
  It is shared vocabulary like `kernel/results.py`, and both products' modules will label data with
  it. `inference` and `guards` re-export the names so the issue's "inference exposes four data
  levels" holds for callers. Rejected alternative: defining it in `inference/contract.py` and having
  `guards` import it, which makes the lower-level guard depend on the inference module that will
  itself call guards.
- **Fail closed in the types**: `ModelClearance` has no `personal` value, so no registry entry can
  ever be cleared for personal data; unlabelled and empty inputs evaluate to `confidential`.
- **Callers name tasks, never models**: request models have a dotted `task` name and no `model`
  field; only results (via `CallUsage`) and the registry views mention models.
- **Identity** keeps `director_general` and `procurement_officer` spelled exactly as today, so the
  alert audiences in `proc_contracts` keep working untouched. The three unused placeholder roles are
  dropped.
- Services stay stubs. The only implemented code is the kernel helpers and the model validators,
  which is what the boundary tests exercise.

## Work units

Every unit: code and comments in English, no issue numbers in code or comments, no package
installs. The test environment is provided outside the worktree. Run commands from `platform/`.
Each service function is a plain function (never a generator) whose body is
`_planned("<name>")`, with the same parameter names as its contract function.

### U1: Data levels in the kernel

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/data_levels.py` (new), `platform/kernel/tests/test_data_levels.py` (new).
- **Change:** create `kernel/data_levels.py` with a module docstring explaining the four levels and
  the fail-closed rule, and exactly:
  - `DataLevel = Literal["public", "internal", "confidential", "personal"]`
  - `ModelClearance = Literal["public", "internal", "confidential"]` (a model is never cleared for
    personal data; personal data is removed before any model call)
  - `DATA_LEVELS: tuple[DataLevel, ...] = ("public", "internal", "confidential", "personal")`,
    ascending order
  - `UNLABELLED_LEVEL: DataLevel = "confidential"`
  - `effective_level(level: DataLevel | None) -> DataLevel`: `None` gives `UNLABELLED_LEVEL`; a
    known level is returned unchanged; any other value raises `ValueError`.
  - `highest_level(levels: Iterable[DataLevel | None]) -> DataLevel`: the maximum of the effective
    levels by `DATA_LEVELS` order; an empty iterable gives `UNLABELLED_LEVEL`.
  - `clearance_allows(clearance: ModelClearance, level: DataLevel | None) -> bool`: `True` iff the
    effective level is at or below the clearance. A clearance outside `ModelClearance` (including
    `"personal"`) raises `ValueError`.
  No import of any `modules.*` or `app.*` (import-linter forbids it).
- **Tests** (`kernel/tests/test_data_levels.py`, all fail before because the file does not exist):
  - `test_levels_are_the_four_in_ascending_order`: `get_args(DataLevel) == DATA_LEVELS` and the order.
  - `test_clearance_has_no_personal`: `"personal" not in get_args(ModelClearance)`.
  - `test_unlabelled_counts_as_confidential`: `effective_level(None) == "confidential"`.
  - `test_unknown_level_raises`: `effective_level("secret")` raises `ValueError`.
  - `test_highest_level`: `[]` gives confidential; `["public"]` gives public; `["public", None]`
    gives confidential; `["internal", "personal", "public"]` gives personal.
  - `test_clearance_boundaries` (parametrised, the full 3 x 5 matrix including `None`): e.g.
    `internal` admits `public` and `internal`, refuses `confidential`, `personal` and `None`;
    `confidential` admits `None` and refuses `personal`; `public` refuses `internal`.
  - `test_invalid_clearance_raises`: `clearance_allows("personal", "public")` and
    `clearance_allows("secret", "public")` raise `ValueError`.
- **Done when:** `pytest kernel -rs` and `lint-imports` are green.

### U2: Inference contract

- **Module:** `platform/modules/inference`
- **Depends on:** U1 (imports `kernel.data_levels`)
- **Files:** `platform/modules/inference/contract.py`, `platform/modules/inference/service.py`,
  `platform/modules/inference/tests/test_contract.py`.
- **Change:** rewrite the contract. Replace the module docstring: every model call goes through
  here by task name; the five stages (policy gate, cache, router reading a registry, resilience with
  retry and fallback, meter); unlabelled data counts as confidential and the gate fails closed;
  personal data is removed by `guards` before any call; LunaRoute models start at clearance
  "internal" and no external provider is ever cleared above "internal" (confidential data never
  goes to an external model); audio cannot be text-scanned, so a transcription call is governed by
  the level its caller declares and the model's clearance (unlabelled audio is confidential and
  therefore blocked at every external engine); Anthropic and OpenAI adapters are planned and off.
  Remove `Message`'s old shape,
  `CompletionRequest`, `CompletionResult`, `EmbeddingRequest`, `EmbeddingResult`, `TaskRoute` and
  `complete`. Define:
  - Re-exports: `from kernel.data_levels import DataLevel, ModelClearance, DATA_LEVELS, highest_level, effective_level`.
  - `SCHEMA = 'inference'` (unchanged);
    `PLANNED = ['generate', 'stream', 'decide', 'embed', 'transcribe', 'speak', 'list_tasks', 'list_models']`.
  - `Operation = Literal["generate", "stream", "decide", "embed", "transcribe", "speak"]`;
    `Priority = Literal["live", "background"]`;
    `Provider = Literal["lunaroute", "ollama", "anthropic", "openai", "azure", "cohere"]` (Azure
    Speech and Cohere Transcribe are the planned speech-to-text engines);
    `LOCAL_PROVIDERS: frozenset[Provider] = frozenset({"ollama"})` (runs inside AFI; every other
    provider is external);
    `EXTERNAL_MAX_CLEARANCE: ModelClearance = "internal"`.
  - `TASK_NAME_PATTERN = r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$"` and
    `TaskName = Annotated[str, Field(pattern=TASK_NAME_PATTERN)]` (`<product>.<task>`, e.g.
    `dalila.route`, `proc.legal_qa`).
  - `Message(role: Literal["system", "user", "assistant"], content: str, level: DataLevel | None = None)`.
  - `GenerateRequest(task: TaskName, messages: list[Message] = Field(min_length=1), max_tokens: int = Field(1024, ge=1), temperature: float = Field(0.0, ge=0.0, le=2.0))`
    with method `data_level(self) -> DataLevel` returning `highest_level(m.level for m in self.messages)`.
  - `DecideRequest(task: TaskName, messages: list[Message] = Field(min_length=1), options: list[str] = Field(min_length=2))`
    with an after-validator: every option non-empty after strip, no duplicates; and `data_level()` as above.
  - `EmbedRequest(task: TaskName, texts: list[str] = Field(min_length=1), level: DataLevel | None = None)`;
    `TranscribeRequest(task: TaskName, audio: bytes = Field(min_length=1), mime_type: str, language: str | None = None, level: DataLevel | None = None)`;
    `SpeakRequest(task: TaskName, text: str = Field(min_length=1), language: str, voice: str | None = None, level: DataLevel | None = None)`;
    each with `data_level()` returning `effective_level(self.level)`.
  - No request model has a field named `model` or `provider`.
  - `CallUsage(provider: Provider, model: str, input_tokens: int = Field(0, ge=0), output_tokens: int = Field(0, ge=0), cost_usd: float = Field(0.0, ge=0.0), latency_ms: int = Field(ge=0), cached: bool = False, fallback_used: bool = False, trace_id: str)`.
  - `GenerateResult(task, text: str, usage: CallUsage)`;
    `StreamChunk(task, index: int = Field(ge=0), text: str, done: bool = False, usage: CallUsage | None = None)`
    with a validator: `usage` is set only when `done` is true;
    `Decision(task, choice: str, probabilities: dict[str, float], usage: CallUsage)` with a
    validator: `choice` is a key of `probabilities`, every value is in `[0, 1]`, and
    `abs(sum - 1) <= 1e-6` (that the keys equal the request's options is the service's job);
    `EmbedResult(task, vectors: list[list[float]], usage)`;
    `Transcription(task, text: str, language: str | None, usage)`;
    `Speech(task, audio: bytes, mime_type: str, usage)`. `task` is `TaskName` in all of them.
  - `TaskSpec(task: TaskName, operation: Operation, priority: Priority, model: str, fallbacks: list[str] = [])`
    with a validator: `model` not in `fallbacks`, no duplicate fallbacks.
  - `ModelSpec(id: str, provider: Provider, name: str, clearance: ModelClearance, operations: list[Operation] = Field(min_length=1), enabled: bool = True)`
    with an after-validator: a provider outside `LOCAL_PROVIDERS` may not have a clearance above
    `EXTERNAL_MAX_CLEARANCE` (use `clearance_allows(EXTERNAL_MAX_CLEARANCE, clearance)` from
    `kernel.data_levels` to compare, so the order lives in one place). Only a local model can be
    cleared for confidential data.
  - Exceptions: `InferenceError(RuntimeError)`; `UnknownTask(InferenceError)`;
    `NoModelAvailable(InferenceError)`; `PolicyBlocked(InferenceError)` whose `__init__(self, task: str, level: DataLevel, clearance: ModelClearance)` stores the three as attributes.
  - Functions (each lazy-imports `service` and delegates): `generate(request: GenerateRequest) -> GenerateResult`;
    `stream(request: GenerateRequest) -> Iterator[StreamChunk]` (`collections.abc.Iterator`);
    `decide(request: DecideRequest) -> Decision`; `embed(request: EmbedRequest) -> EmbedResult`;
    `transcribe(request: TranscribeRequest) -> Transcription`; `speak(request: SpeakRequest) -> Speech`;
    `list_tasks() -> list[TaskSpec]`; `list_models() -> list[ModelSpec]`; `health()` unchanged.
    Docstrings say what each raises (`UnknownTask`, `PolicyBlocked`, `NoModelAvailable`).
    `transcribe`'s docstring states that audio is not scanned, that the gate uses the request's
    declared `level` against the model's clearance, and that callers label audio by channel
    (consented public visitor voice may be `public`; staff voice that can name a tender is at least
    `internal`).
  - `service.py`: one stub per planned name; remove `complete`.
- **Tests** (`modules/inference/tests/test_contract.py`, replace the file):
  - `test_health_reports_stub` (kept, same assertions).
  - `test_every_planned_function_is_a_stub`: parametrised over all eight functions with minimal
    valid arguments; each raises `NotImplementedError` **on the call itself** (for `stream`, before
    any iteration).
  - `test_task_names_are_dotted`: `dalila.route`, `proc.legal_qa` accepted; `""`, `legal_qa`,
    `Proc.qa`, `proc.`, `.qa`, `proc.legal.qa`, `gpt-4o` rejected (`ValidationError`).
  - `test_requests_name_no_model`: `"model"` and `"provider"` are not in `model_fields` of any of the
    five request models.
  - `test_unlabelled_message_makes_the_call_confidential`: all-public messages give `public`; one
    unlabelled among public gives `confidential`; one `personal` gives `personal`; `EmbedRequest`,
    `TranscribeRequest` and `SpeakRequest` with `level=None` each give `confidential`, and with
    `level="public"` give `public`.
  - `test_payloads_cannot_be_empty`: `EmbedRequest(texts=[])`, `TranscribeRequest(audio=b"")` and
    `SpeakRequest(text="")` each rejected; one text, one byte and one character each accepted.
  - `test_usage_counters_are_non_negative`: `input_tokens=-1`, `output_tokens=-1`, `cost_usd=-0.01`
    and `latency_ms=-1` each rejected; all four at 0 accepted.
  - `test_decide_needs_two_distinct_options`: one option rejected, two accepted, duplicates
    rejected, a blank option rejected.
  - `test_decision_probabilities`: sum exactly 1 accepted; sums `1 + 5e-7` and `1 - 5e-7`
    accepted; sums `1.01` and `0.99` rejected; a negative value rejected; a value above 1 rejected; `choice` not among the keys rejected.
  - `test_generation_bounds`: `max_tokens` 0 rejected and 1 accepted; `temperature` 0 and 2
    accepted, -0.01 and 2.01 rejected; empty `messages` rejected.
  - `test_stream_usage_only_on_last_chunk`: `done=False` with usage rejected; `done=True` with usage
    accepted.
  - `test_model_clearance_cannot_be_personal`: `ModelSpec(..., clearance="personal")` rejected;
    `"internal"` accepted; empty `operations` rejected.
  - `test_external_models_never_cleared_for_confidential`: parametrised over every provider in
    `get_args(Provider)` except `ollama`: clearance `"confidential"` rejected, `"internal"` and
    `"public"` accepted; `ollama` with `"confidential"` accepted; `LOCAL_PROVIDERS == {"ollama"}`.
  - `test_task_spec_fallbacks`: primary model in fallbacks rejected; duplicate fallbacks rejected.
  - `test_data_levels_exposed`: `get_args(contract.DataLevel) == ("public", "internal", "confidential", "personal")`.
  - `test_policy_blocked_carries_its_reason`: attributes `task`, `level`, `clearance` round-trip and
    it is an `InferenceError`.
- **Done when:** `pytest modules/inference -rs` and `lint-imports` are green.

### U3: Guards contract

- **Module:** `platform/modules/guards`
- **Depends on:** U1 (imports `kernel.data_levels`)
- **Files:** `platform/modules/guards/contract.py`, `platform/modules/guards/service.py`,
  `platform/modules/guards/tests/test_contract.py`.
- **Change:** rewrite the contract. Keep the module docstring's three rules and add: pseudonyms
  replace names and references (e.g. "Bidder A") and amounts (placeholders), with the mapping stored
  by guards and never returned; the outbound scanner runs on every outgoing text payload (audio
  is not scanned: inference gates it by its declared level and the model's clearance); the egress log
  records what left AFI as a hash, never the payload. Define:
  - Re-exports: `from kernel.data_levels import DataLevel, ModelClearance`.
  - `SCHEMA = 'guards'` (it will own the mapping and the egress log);
    `PLANNED = ['redact_personal_data', 'pseudonymise', 'restore', 'scan_outbound', 'record_egress', 'list_egress', 'wrap_untrusted']`.
  - Keep `PersonalDataKind`, `RedactionResult` and `redact_personal_data(text: str) -> RedactionResult` unchanged.
  - `PseudonymKind = Literal["bidder", "person", "amount", "reference"]`;
    `Pseudonym(placeholder: str = Field(min_length=1), kind: PseudonymKind)`; no field carries the
    original value.
  - `PseudonymiseRequest(text: str, scope: str = Field(min_length=1), known_bidders: list[str] = [])`
    (`scope`, e.g. a tender reference, keeps the same pseudonym for the same party across calls);
    `PseudonymisedText(text: str, mapping_id: str = Field(min_length=1), pseudonyms: list[Pseudonym] = [])`
    with a validator: placeholders unique.
  - `FindingKind = Literal["amount", "bidder_name", "confidential_document_id", "cin", "rne", "phone", "email", "person_name"]`;
    `ScanFinding(kind: FindingKind, start: int = Field(ge=0), end: int)` with validator `end > start`;
    no field carries the matched text.
  - `OutboundScanRequest(text: str, task: str = Field(min_length=1), model: str = Field(min_length=1), clearance: ModelClearance, known_bidders: list[str] = [], confidential_document_ids: list[str] = [])`.
  - `OutboundScan(allowed: bool, level: DataLevel, findings: list[ScanFinding] = [], reasons: list[str] = [])`
    with a validator: when `allowed` is false, `reasons` is non-empty.
  - `EgressRecord(id: str | None = None, at: AwareDatetime, task: str, provider: str, model: str, level: DataLevel, mapping_id: str | None = None, findings: list[FindingKind] = [], blocked: bool, payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$"))`;
    no field carries the payload.
  - Remove `GuardDecision` and `check_outbound`.
  - Functions: `pseudonymise(request: PseudonymiseRequest) -> PseudonymisedText`;
    `restore(text: str, mapping_id: str) -> str`; `scan_outbound(request: OutboundScanRequest) -> OutboundScan`;
    `record_egress(record: EgressRecord) -> EgressRecord`;
    `list_egress(since: datetime | None = None, limit: int = 100) -> list[EgressRecord]`;
    `wrap_untrusted(text: str, source: str) -> str` (unchanged); `health()` unchanged.
  - `service.py`: one stub per planned name; remove `check_outbound`.
- **Tests** (`modules/guards/tests/test_contract.py`, replace the file):
  - `test_health_reports_stub` with `db_schema == "guards"`.
  - `test_every_planned_function_is_a_stub`: parametrised over all seven functions.
  - `test_pseudonyms_never_carry_the_original`: `Pseudonym.model_fields` is exactly
    `{"placeholder", "kind"}`; `ScanFinding.model_fields` has no text field; `EgressRecord.model_fields`
    has no `text`/`payload` field.
  - `test_pseudonym_placeholders_unique`: duplicate placeholders rejected; empty `scope` rejected.
  - `test_finding_span_boundaries`: `start=0, end=1` accepted; `end == start` rejected; `start=-1` rejected.
  - `test_refusal_must_say_why`: `allowed=False` with no reasons rejected; with one reason
    accepted; `allowed=True` with no reasons accepted.
  - `test_scan_clearance_cannot_be_personal`: `OutboundScanRequest(..., clearance="personal")` rejected.
  - `test_egress_hash_format`: 64 lowercase hex accepted; 63 chars rejected; uppercase rejected;
    naive `at` rejected.
  - `test_data_levels_exposed`: same as U2.
- **Done when:** `pytest modules/guards -rs` and `lint-imports` are green.

### U4: Identity contract

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `platform/modules/identity/contract.py`, `platform/modules/identity/service.py`,
  `platform/modules/identity/tests/test_contract.py`.
- **Change:** rewrite the contract. Docstring: invite-only staff accounts and roles; integrators
  authenticate with API keys and have no account; the super admin manages accounts only and sees no
  business data. Define:
  - `Role = Literal["super_admin", "dalila_admin", "afi_agent", "procurement_officer", "committee_secretariat", "evaluation_member", "technical", "finance", "director_general", "legal_admin"]`.
    The values `director_general` and `procurement_officer` must stay spelled exactly so: alert
    audiences in `proc_contracts` use them as strings.
  - `ROLES: tuple[Role, ...] = get_args(Role)`;
    `BUSINESS_ROLES: frozenset[Role] = frozenset(ROLES) - {"super_admin"}`.
  - A private helper `_check_roles(roles)` used by both validators below: no duplicates, and
    `super_admin` cannot be combined with any other role.
  - `User(id: str, display_name: str, email: str, roles: list[Role] = Field(min_length=1), active: bool = True)`.
  - `Invitation(id: str, email: str, roles: list[Role] = Field(min_length=1), invited_by: str, expires_at: AwareDatetime, used_at: AwareDatetime | None = None)`.
  - `ApiClient(id: str, name: str, scopes: list[str] = [], active: bool = True)`; no `roles` field.
  - Functions: `authenticate(token: str) -> User`; `authenticate_api_key(key: str) -> ApiClient`;
    `get_user(user_id: str) -> User | None`; `has_role(user: User, role: Role) -> bool`;
    `invite(email: str, roles: list[Role], invited_by: str) -> Invitation`;
    `accept_invitation(token: str, display_name: str, password: str) -> User`; `health()` unchanged.
  - `PLANNED = ['authenticate', 'authenticate_api_key', 'get_user', 'has_role', 'invite', 'accept_invitation']`.
  - `service.py`: one stub per planned name.
- **Tests** (`modules/identity/tests/test_contract.py`, replace the file):
  - `test_health_reports_stub` (kept).
  - `test_every_planned_function_is_a_stub`: parametrised over all six functions.
  - `test_roles_are_the_architecture_roles`: `set(ROLES)` equals the ten values above and `len(ROLES) == 10`.
  - `test_alert_audience_roles_still_exist`: `director_general` and `procurement_officer` in `ROLES`.
  - `test_placeholder_roles_are_gone`: `commission_member`, `viewer`, `admin` not in `ROLES`.
  - `test_super_admin_sees_no_business_data`: `super_admin not in BUSINESS_ROLES` and `len(BUSINESS_ROLES) == 9`.
  - `test_user_roles_rules`: no roles rejected; duplicate roles rejected; `["super_admin", "director_general"]`
    rejected; `["super_admin"]` accepted; `["procurement_officer", "finance"]` accepted; unknown role rejected.
  - `test_invitation_roles_rules`: same three rejections on `Invitation`; naive `expires_at` rejected.
  - `test_integrators_have_no_roles`: `"roles" not in ApiClient.model_fields`.
- **Done when:** `pytest modules/identity modules/proc_contracts -rs` and `lint-imports` are green
  (the second path proves the alert audiences are unaffected).

### U5: Audit contract

- **Module:** `platform/modules/audit`
- **Depends on:** none
- **Files:** `platform/modules/audit/contract.py`, `platform/modules/audit/service.py`,
  `platform/modules/audit/tests/test_contract.py`.
- **Change:** rewrite the contract. Docstring: append-only trail written by every module: who, what,
  the sources used, the calculation done by code (with the rule or code version), and the human
  validation (every award, approval, signature, notification or payment needs one). Define:
  - `ActorKind = Literal["user", "agent", "api_client", "system"]`.
  - `SourceKind = Literal["article", "rule", "document", "record", "web", "model"]`;
    `SourceRef(kind: SourceKind, ref: str = Field(min_length=1), version: str | None = Field(None, min_length=1))`
    with an after-validator: when `kind == "article"`, `version` is required (every legal statement
    cites the article and its version). An empty or whitespace-only version is rejected for every kind.
  - `Calculation(name: str = Field(min_length=1), version: str = Field(min_length=1), inputs: dict[str, Any] = Field(default_factory=dict), output: Any = None)`.
  - `Validation(by: str = Field(min_length=1), at: AwareDatetime, decision: Literal["confirmed", "rejected"], comment: str | None = None)`.
  - `AuditEvent(id: str | None = None, at: AwareDatetime, actor: str = Field(min_length=1), actor_kind: ActorKind, module: str = Field(min_length=1), action: str = Field(min_length=1), target: str, sources: list[SourceRef] = Field(default_factory=list), calculation: Calculation | None = None, validation: Validation | None = None, details: dict[str, Any] = Field(default_factory=dict))`
    with a read-only property `human_confirmed -> bool`: true iff `validation` is set and its
    decision is `"confirmed"`. The old `human_confirmed` field is removed.
  - Functions: `record(event: AuditEvent) -> AuditEvent` (returns it with `id` set);
    `get_event(event_id: str) -> AuditEvent | None`;
    `list_events(target: str | None = None, *, module: str | None = None, limit: int = 100) -> list[AuditEvent]`;
    `health()` unchanged. `PLANNED = ['record', 'get_event', 'list_events']`.
  - `service.py`: one stub per planned name.
- **Tests** (`modules/audit/tests/test_contract.py`, replace the file):
  - `test_health_reports_stub` (kept).
  - `test_every_planned_function_is_a_stub`: parametrised over all three functions.
  - `test_human_confirmation`: no validation gives `False`; `"confirmed"` gives `True`;
    `"rejected"` gives `False`; decision `"approved"` rejected.
  - `test_event_records_sources_and_calculation`: an event with an `article` source with version and
    a calculation round-trips through `model_dump`/`model_validate` unchanged.
  - `test_article_sources_carry_a_version`: `SourceRef(kind="article", ref="art. 1")` without
    version rejected; with `version=None` rejected; with `version=""` and `version="  "` rejected;
    with a version accepted; `SourceRef(kind="document", ref="d1")` without version accepted, with
    `version=""` rejected.
  - `test_event_required_fields`: empty `actor`, empty `action`, unknown `actor_kind`, naive `at`
    each rejected; empty `Calculation.version` rejected.
- **Done when:** `pytest modules/audit -rs` and `lint-imports` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U4, U5 | No dependency; kernel, identity and audit share no file |
| 2 | U2, U3 | Both import U1's `kernel/data_levels.py`; inference and guards share no file |

## Test strategy

The spec is the architecture summary in Context; the tests assert its rules (fail closed, unlabelled
is confidential, no clearance for personal data, callers name tasks not models, super admin has no
business role, integrators have no account, human confirmation is an explicit validation), and the
code is the models that enforce them. Each boundary is tested on both sides.

Commands, from `platform/` with the provided environment
(`/home/yager/.cache/afi-venvs/issue-2-shared-module-contracts/bin/lint-imports` and `.../bin/pytest`;
baseline on this worktree: 3 contracts kept, 125 passed, 24 skipped): `lint-imports`, then `pytest -rs`. A pass
proves the contracts import, the stubs raise on call, the validators hold at their edges, the
`/health/<module>` routes still answer `stub`, and the alert audiences are unchanged. No test here
needs AFI's data files. Nothing needs browser QA: no screen changes.

## Edge cases

- Empty label list and unlabelled parts: confidential, never public.
- `"personal"` passed as a clearance at runtime (bypassing types): `ValueError`, not `True`.
- `stream` stub must raise on call, not lazily on first iteration (a generator would hide it).
- `Decision` probability sum within floating tolerance; choice outside the distribution.
- Super admin combined with a business role, on both `User` and `Invitation`.
- Naive datetimes in audit, invitation and egress records.
- An external provider (LunaRoute, Anthropic, OpenAI, Azure, Cohere) configured with clearance
  `confidential`: rejected by `ModelSpec`, so the gate can never admit confidential data to it.
- Audio sent for transcription with no label: confidential, so blocked at every external engine.
- An article source with a missing, empty or blank version.
- Empty embedding texts, empty audio, empty speech text; negative usage counters; a probability
  distribution summing just below one.

## Project rules

- **Numbers from code.** Touched only as vocabulary: `Decision` carries the model's choice among
  options the caller allowed; no deadline, penalty, threshold or score is produced by a model.
  `Calculation` records what code computed and with which version.
- **Humans decide.** `Validation` and `AuditEvent.human_confirmed` make confirmation an explicit,
  attributable record; no function here awards, approves, signs, notifies or pays.
- **Data protection.** The data levels, the fail-closed helpers, a clearance type without
  `personal`, external providers capped at `internal` clearance by `ModelSpec` (so confidential
  data can only reach a local model), audio governed by its declared level since it cannot be scanned, pseudonyms and findings that never carry originals, and an egress log that stores a
  hash only. Every model call goes through `inference` by task name: requests have no model field.
- **Citations.** `SourceRef` with `kind="article"` must carry a non-empty version (validator and
  test); the
  label vocabulary (legal/contractual/internal/recommendation) stays in `kernel/results.py`, not touched.
- **Languages.** Not touched: no user-facing text.
- **Module boundaries.** Contracts import only `kernel.*`; no cross-module import is added.

## Interaction surface

- `app/api.py:28` calls `contract.health()` by importlib for every module in `MODULES`
  (`app/api.py:13`); `app/tests/test_api.py:17-20` requires `status` in ok/degraded/down/stub. Health
  stays `stub_health(...)`, so unaffected; guards now reports `db_schema="guards"`
  (informational only: `SCHEMA` is read nowhere else, `ensure_schema` is called only by
  `modules/proc_contracts/adapters/sql.py:73`).
- Role strings: `modules/proc_contracts/service.py:144-145` (`AUDIENCE` uses `procurement_officer`
  and `director_general` as raw strings), `modules/proc_contracts/contract.py:188`
  (`audience: list[str]`), `modules/proc_contracts/tests/test_alerts.py:53` (asserts
  `["director_general"]`). Both values are kept, so none of these files change. Those files are also
  changed by the open PR #80 (branch `issue-45-j120-rule-afi-formula`); this plan touches none of
  them and no file of PR #80.
- No module imports `modules.inference`, `modules.guards`, `modules.identity` or `modules.audit`
  today (scout and explorers grepped `platform/`, `web/`, `widget/`, `mobile/`, `eval/`, `data/`
  yaml), so removing `complete`, `CompletionRequest`, `check_outbound`, `GuardDecision` and the
  `human_confirmed` field breaks no caller.
- Import-linter: new edges are `modules.inference.contract -> kernel.data_levels` and
  `modules.guards.contract -> kernel.data_levels`, allowed.
- Schema, events, jobs, screens: none (no table, migration, event or screen in this plan).
- `README.md:165` lists these modules as stubs with typed contracts, which stays true.

## Risks and open questions

- Non-blocking: the architecture document is not in the repository, so "match the architecture
  doc" is checked against the team's recorded summary above. Assumption: that summary is
  authoritative. Committing the document under `docs/` would let later reviews check it directly.
- Non-blocking: the level order is public < internal < confidential < personal, and no model may be
  cleared for personal. Assumption follows "personal data is removed before any model call".
- Non-blocking: task names are `<product>.<task>`, one dot, lowercase. The old docstring examples
  (`legal_answer`) were undotted; the architecture examples are dotted.
- Non-blocking: `super_admin` is exclusive of every other role. Assumption follows "accounts only, no
  business data"; if the team wants a combined admin, drop that validator.
- Non-blocking: `stream` is a synchronous `Iterator`, matching every other contract being sync;
  inference (#5) may add an async variant if FastAPI streaming needs it.
- Non-blocking: `proc_contracts` `Alert.audience` could become `list[Role]`; left as `list[str]` to
  avoid colliding with PR #80. Follow-up once PR #80 merges.
- Open blocker issues: none (the issue lists no blocker).

## Verification

1. From `platform/`: `lint-imports` (3 contracts kept) and `pytest -rs` (everything green, AFI-data
   tests skipped as before).
2. Real path: `uvicorn app.api:app` (or `docker compose up`), then `GET /health/inference`,
   `/health/guards`, `/health/identity`, `/health/audit` return `status: "stub"` with the new
   `planned` lists; `GET /alerts` still returns audiences `procurement_officer`/`director_general`.
3. Regression signal after merge: a `/health/<module>` 500, or an alert with an audience outside
   `identity.ROLES`.

## Out of scope

- Any implementation: the gate, cache, router, registry YAML, LunaRoute and Ollama adapters, meter
  (#5); pseudonymisation, scanner, egress table, level labelling at ingestion (#6); accounts,
  sessions, argon2, route protection (#7); the audit table and writers (#8).
- Permission matrix (which role may call which route): belongs with #7.
- Typing `Alert.audience` as `Role`, and any `proc_*` change.
- The `language`, `voice` and `retrieval` stub contracts.
- Evaluation sets (tracked under ops).

## Design review

Codex `gpt-6.1-sol`, effort `max`, read-only, one round each on commit `70308ff`.

- **Audit verdict:** SOUND WITH FIXES (no blocker).
- **Red team verdict:** SOUND WITH FIXES (no blocker).
- **Raised and fixed:**
  - Both: an external model could be registered with clearance `confidential`, and the gate helper
    would then admit confidential and unlabelled data to it ("starts at internal" was prose only).
    U2 now defines `LOCAL_PROVIDERS = {"ollama"}` and `EXTERNAL_MAX_CLEARANCE = "internal"`, and
    `ModelSpec` rejects any external provider above `internal`. A parametrised test over every
    external provider pins it.
  - Both: article citations could omit their version. U5's `SourceRef` now requires a non-empty
    version when `kind == "article"` and rejects empty or blank versions for every kind. A test
    covers missing, `None`, empty and blank.
  - Audit: some boundaries had no failing test. U2 adds `test_payloads_cannot_be_empty` (texts,
    audio, speech text), `test_usage_counters_are_non_negative`, and sums `0.99` (rejected) and
    `1 - 5e-7` (accepted) in `test_decision_probabilities`, so a one-sided sum check fails.
  - Red team: transcription has no outbound-scanning path. Accepted in substance, with a different
    fix. Audio cannot be text-scanned before transcription, and the planned engines (Azure Speech,
    Cohere Transcribe, LunaRoute) are external. So the contract-level control is the declared level
    against the model's clearance, not a scan:
    - unlabelled audio counts as confidential and is refused by every external engine;
    - the cap above stops any external engine from being cleared for confidential;
    - `transcribe`'s docstring tells callers to label by channel: consented public visitor voice can
      be `public`, and staff voice that can name a tender is at least `internal`, so it stays blocked
      until an engine is cleared for internal;
    - guards' docstring now says the scanner covers text payloads and audio is gated by level;
    - `azure` and `cohere` were added to `Provider` so the registry can name those engines.
- **Raised and rejected:** none.
- **Could not be checked:** fidelity to the architecture document itself, including the ten roles,
  because the document is not in the repository. The plan follows the team's recorded summary
  (Context); see the first non-blocking question.

