# Agent skeleton: LangGraph graph, typed tool calling, placeholder validator

- **Issue:** #12
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** new `platform/modules/agent`; `platform/pyproject.toml`; one new test in `platform/app/tests/`
- **Plan item:** D1-07, R1-08 (`docs/PLAN.md:120`, `docs/PLAN.md:155`), the shared part only
- **Base:** `origin/main` at `800baf9`
- **Branch / worktree:** `issue-12-agent-skeleton-langgraph-placeholders`, `AFI-wt/issue-12-agent-skeleton-langgraph-placeholders`
- **Date:** 2026-11-27

## Context

Both products need an assistant that answers in words while every deadline, amount, date,
count and identifier in the answer comes from code. The project's first golden rule says so
(`CLAUDE.md`: "Facts come from code, choices from decision models, words from the LLM"). The
issue asks for the shared skeleton that enforces this: a LangGraph graph that routes the
question, calls typed tools, swaps numbers and identifiers for placeholders before the model
writes, checks that the placeholders come back unchanged, and logs each step. It is done when
a sample tool call runs end to end and no number or id can change between the tool and the
reply.

The product agents built on this skeleton are other issues: the Dalila guided conversation
(#30), the Rassed legal assistant (#49) and the Director General briefing (#87). This plan
builds the graph, the tool mechanism, the placeholder validator and one sample tool. It names
the extension points those issues plug into and builds none of their routes, tools, sentence
labels or screens.

The repository is public: nothing here describes AFI data; examples use invented dates.

## Current state

Evidence from the worktree at `800baf9`. Paths are relative to `platform/`.

**Inference (the only door to a model)**

- `modules/inference/contract.py:300` `generate(GenerateRequest) -> GenerateResult`,
  `:320` `decide(DecideRequest) -> Decision`. Both delegate lazily to `service`.
- `modules/inference/contract.py:94` `Message(role: "system"|"user"|"assistant", content, level: DataLevel|None)`;
  the level is per message and `None` means confidential (`kernel/data_levels.py:15`).
  `:100` `GenerateRequest(task, messages, max_tokens=1024, temperature=0.0)`;
  `:110` `DecideRequest(task, messages, options: 2..26 distinct non-blank strings, options_level)`;
  `:171` `GenerateResult(task, text, usage)`; `:194` `Decision(task, choice, probabilities, method, usage)`.
- `modules/inference/contract.py:270` `InferenceError(RuntimeError)`, with subclasses
  `UnknownTask` `:274`, `NoModelAvailable` `:278`, `OperationMismatch` `:282`,
  `StreamInterrupted` `:286`, `PolicyBlocked` `:290`.
- `modules/inference/gate.py:41`: the gate computes the request's level as the highest
  message level and refuses with `PolicyBlocked` when no model in the task's chain has the
  clearance. An external model is capped at `internal` (`contract.py:263`); `personal` is
  refused by every clearance (`kernel/data_levels.py:12`, `ModelClearance` has no personal).
- A task is one line in `modules/inference/registry.yaml`, for example
  `{task: proc.legal_qa, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}`;
  the name must match `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$` (`contract.py:239`).
- `modules/inference/contract.py:9` says personal data is removed by `guards` "before any
  call", but inference does not call guards today. Issue #98 (in progress elsewhere) wires
  redaction, the outbound scan and the egress log into inference.
- Fake adapter: `modules/inference/adapters/fake.py:41` `FakeAdapter(script)`, scripted per
  model name with `ok`, `fail:<kind>` or `reply:<text>` (`:64`), consumed in order, last one
  repeats; `adapter.calls` (`:45`) does not keep the messages. Tests build a runtime with
  `build_runtime(settings, adapters={"fake": adapter}, cache=..., meter=...)`
  (`modules/inference/runtime.py:42`) and install it with `use_runtime(rt)` (`runtime.py:108`);
  the full setup is `modules/inference/tests/test_service.py:66-84` with helpers
  `write_registry` and `fake_model` in `modules/inference/tests/helpers.py`. With
  `meter="memory"` and `cache_enabled=False` no PostgreSQL or Redis is needed.
- Verbalized `decide` parses a JSON distribution (`modules/inference/decisions.py:31`
  `instruction`, parse near `:119`).
- `runtime`, `adapters` and `tests.helpers` are not in the inference contract, so code under
  `modules/` other than inference cannot import them (`pyproject.toml:71`); `app/` can.

**Guards**

- `modules/guards/contract.py:257` `wrap_untrusted(text, source) -> str`, pure
  (`modules/guards/service.py:201` calls `untrusted.wrap`); output frame at
  `modules/guards/untrusted.py:80-85`: begin marker with a 16-letter nonce, a sentence telling
  the model not to follow instructions in the data, the body, an end marker.
- `modules/guards/contract.py:227` `pseudonymise` and `:233` `restore` need PostgreSQL by
  default (`modules/guards/service.py:50`); their tokens are `[BIDDER_A]`, `[PERSON_B]`,
  `[AMOUNT_C]`, `[REF_D]` (`contract.py:42`). Amount detection is currency-anchored
  (`modules/guards/detectors.py:51-54`); bare numbers, dates, lot numbers and article numbers
  get no placeholder (`detectors.py:25-32`).

**Logging, results, architecture**

- `kernel/telemetry.py:10` `get_logger(name)`, plain text under the `afi` logger.
- `modules/audit/contract.py:190` `record(AuditEvent)`, `:58` `AuditEvent` with
  `actor_kind` including `"agent"`; it is a persisted management trail.
- `kernel/results.py:42` `RuleResult` is the labelled envelope later tools will return.
- `pyproject.toml:57-83`: three import-linter contracts. The independence contract lists the
  13 modules by hand (`:65-70`) and ignores only `modules.** -> modules.*.contract` (`:71`);
  `kernel` may not import `modules` or `app` (`:73-77`); `modules` may not import `app`
  (`:79-83`). Nothing restricts what `app` imports.
- `app/tests/test_architecture.py:10-12` runs `lint_imports`; `:15-19` requires every folder
  in `modules/` to have `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`.
- `app/tests/test_schema_isolation.py:30-31` walks every module; a module-level `SCHEMA` must
  equal the folder name or be `None` (`modules/language/contract.py` uses `None`).
- `kernel/migrations/__init__.py:41-48`: a module without a `migrations/` folder is skipped.
- `app/api.py:23-28` `MODULES` and `app/access.py:23-26` `_HEALTH_MODULES` are tied by
  `app/tests/test_access.py` and `app/tests/test_api.py`; a module outside `MODULES` needs no
  change there.
- `pyproject.toml:10-29` dependencies: no `langgraph`, no `langchain`. No lock file exists;
  `platform/Dockerfile` runs `pip install -e .`, CI runs `pip install -e ".[dev]"`
  (`.github/workflows/tests.yml:29`), `lint-imports` (`:30`), `pytest -rs` (`:43`) with
  `AFI_TESTS_FORBID_SKIPS=1`.
- `kernel/pytest_skip_gate.py`: under `AFI_TESTS_FORBID_SKIPS=1` any skip without the
  `afi_data` keyword fails the session, including `importorskip`.

**What does not exist**

- No agent module, no graph, no LangGraph dependency, no tool registry anywhere in `platform/`.
- No tool calling in inference: requests carry no tool schema, responses carry only `text`.
  The only constrained output is `decide`.
- No generic "number, date or identifier to placeholder" logic, and no check that a reply
  carries exactly the issued placeholders. Guards' pseudonyms cover names, currency amounts and
  known references only, and need a database.
- No structured step log in the kernel.
- No prompt-recording fake adapter and no echo mode.

## Approach

### Where it lives

A new module `platform/modules/agent`. It cannot live in `kernel` because it calls the
`inference` and `guards` contracts, and the kernel may not import modules
(`pyproject.toml:73-77`). It does not belong in `inference`, which is the model gateway that
#98 is editing right now; the agent is a consumer of that gateway. Product agents (#30, #49,
#87) live in their own modules and import `modules.agent.contract` only, which the
independence contract already allows. `agent` is added to the independence list so its own
imports are checked. It owns no table: `SCHEMA = None`, no `migrations/` folder, no route, no
`MODULES` entry.

### The graph

One compiled LangGraph `StateGraph` per run, with no checkpointer and no memory between runs.
Eight nodes, each appending one `Step` to the trace:

1. `mask_input`: neutralise any `⟦` `⟧` typed by the user, then replace every number-bearing
   span of the question with a placeholder (rules below).
2. `route`: pick a route. With one route, code picks it and no model is called. With two or
   more, `inference.decide` on the agent's `route_task`, options being the routes'
   code-written descriptions.
3. `bind`: fill each tool parameter. Context parameters come from `AgentRequest.context`
   (code values such as the reference date). User parameters come from the question's
   placeholders whose original text parses to the parameter's type: zero candidates means
   `needs_input` when required, one candidate is bound by code with no model call, two or more
   go to `inference.decide` on `bind_task` with the candidate tokens plus a "none" option. The
   model only ever chooses among values code extracted; it never writes an argument.
4. `call_tools`: validate the bound arguments with the tool's input model, call the tool,
   check the result is an instance of its output model, turn the output into placeholders.
5. `draft`: `inference.generate` on `draft_task`. Messages: the code-written system prompt
   (level `public`), the masked question (the request's level), the tool data wrapped by
   `guards.contract.wrap_untrusted(view, source="tool:<name>")` (the tool's level).
6. `validate`: the placeholder validator. On failure, go back to `draft` with a code-written
   feedback message naming the problem kinds and tokens, at most `max_redrafts` times.
7. `render`: substitute each token with its code-formatted value.
8. `fallback`: build the reply from the facts by code, without the model.

A route with no tools carries a fixed code-written reply (`out_of_scope`) and ends after
`route`.

### Placeholders

- Token format `⟦F<n>⟧`, `n` from 1 with no leading zero, regex `⟦F([1-9][0-9]{0,2})⟧`. The
  brackets are U+27E6 and U+27E7: they collide with neither guards' `[KIND_X]` tokens nor
  Dalila's `[[ZONE]]` tags (D1-06).
- **Numeric character**: any character with a Unicode numeric value
  (`unicodedata.numeric(ch, None) is not None`), so ASCII digits, Arabic-Indic, extended
  Arabic-Indic, full-width, superscripts, fractions and Roman numeral characters are all covered.
- **User spans** (`mask_text`): a maximal run of letters, numeric characters and the joiners
  `. , / : - _` that contains at least one numeric character, with leading and trailing joiners
  left outside the span. Two such runs separated by exactly one space, no-break space or narrow
  no-break space are joined when the first ends with a digit and the second is exactly three
  digits (thousands groups). The display of a user fact is its original text, unchanged.
- **Tool facts** (`view_of`): the tool output model is walked in field declaration order,
  depth first. `int`, `float`, `Decimal`, `date` and `datetime` leaves become one fact each;
  `str` leaves are masked like user text, except fields the tool lists in `opaque_fields`,
  which become one identifier fact each; `bool` renders as `oui` or `non`; `None` as `absent`;
  lists render as bullets with no index. The view shows field names (or the tool's digit-free
  `view_names`) and tokens only.
- **Display** (`format_value`): `int` as `str(v)`, `Decimal` as `format(v, "f")` (scale kept),
  `float` as `repr(v)`, `date` as ISO `YYYY-MM-DD`, `datetime` as `isoformat()`. Locale
  formatting is out of scope (language module, #9).
- One token per distinct display string in a run; numbering follows the order of first
  appearance: question spans first, then tool outputs in route order. At most `MAX_FACTS = 200`
  facts per run.

### Rules this issue exists to enforce, each with the test that fails if it breaks

1. **No model writes a number or identifier.** A draft is accepted only if, outside
   well-formed issued tokens, it contains no numeric character, no unknown token, no stray
   `⟦` or `⟧`, every token the tools marked `required`, is not blank, and is at most
   `MAX_DRAFT_CHARS = 8000` characters.
   Tests: `test_placeholders.py::test_validate_*`, `app/tests/test_agent_end_to_end.py::test_changed_number_never_reaches_the_reply`.
2. **A draft that fails validation is never delivered, in whole or in part.** It is
   redrafted at most `max_redrafts` times (default 1, allowed 0 to 2); if still invalid, or if
   the model call fails, the reply is built by code from the facts (`outcome="fallback"`):
   a localised header and one line per tool fact, `label : value`. The invalid draft text
   appears nowhere in the reply.
   Tests: `test_graph.py::test_invalid_draft_twice_falls_back_to_code_rendered_facts`,
   `test_graph.py::test_max_redrafts_zero_falls_back_at_once`.
3. **Every value in the delivered text comes from a fact.** After `render`, deleting every
   fact display from the reply leaves no numeric character, and each required fact's display
   appears verbatim. Test: `test_placeholders.py::test_render_leaves_no_number_outside_facts`
   and the end-to-end test.
4. **No fact value reaches a model.** Every message the agent builds contains no numeric
   character outside tokens; code-written model-visible text (system prompt, route and tool
   descriptions, view names) is refused at definition time if it holds a numeric character.
   Tests: `test_contract.py::test_spec_refuses_numbers_in_model_visible_text`,
   `test_graph.py::test_no_value_in_any_model_request`, and the end-to-end test, which records
   the prompts at the adapter and asserts the question's date and the computed day count are
   absent.
5. **Every model call goes through `inference` by task name.** The contract offers no way to
   supply another model caller; the internal model port's only production implementation calls
   `modules.inference.contract.generate` and `decide`. Tests:
   `test_architecture_agent.py::test_agent_imports_no_model_client` (AST scan: no `httpx`,
   `requests`, `openai`, `anthropic`, `langchain_*` model packages, `urllib`, `socket`), and the
   end-to-end test reading the inference meter rows for the three task names.
6. **Masking never lowers a data level.** Each message carries the level of what it holds:
   question at `AgentRequest.level` (default `None`, which inference treats as confidential),
   tool data at the tool's declared level, code text at `public`. Confidential data therefore
   reaches a local model only, and personal data reaches none (inference refuses), in which case
   the run ends in `fallback`. Tests: `test_graph.py::test_message_levels_follow_their_content`,
   `app/tests/test_agent_end_to_end.py::test_confidential_run_with_external_model_sends_nothing`.
7. **Tool outputs are data, never instructions.** Tool data is wrapped by
   `guards.contract.wrap_untrusted`; an instruction planted in a tool string field can at most
   change words, never a number, because rule 1 still holds.
   Test: `test_graph.py::test_tool_output_is_wrapped_and_planted_number_is_rejected`.
8. **The agent prepares, humans decide.** `ToolSpec.effect` accepts only `"read"`, and a tool
   whose name contains the word `award`, `approve`, `sign`, `notify`, `pay`, `attribuer`,
   `approuver`, `signer`, `notifier` or `payer` (split on `_`) is refused. The skeleton has no
   way to declare a tool that acts. Tests: `test_contract.py::test_tool_spec_refuses_write_effect`,
   `test_contract.py::test_tool_spec_refuses_decision_verbs`.
9. **A step log carries no text and no value.** `Step` has fixed fields: `node`, `outcome`,
   `ms`, `task`, `tool`, `tokens` (token names only), `problems` (problem kinds), `error`
   (exception class name), `count`. Each step is also logged on `kernel.telemetry.get_logger("agent")`
   with the same fields. Test: `test_graph.py::test_trace_and_logs_hold_no_text_or_value`.
10. **A run is bounded.** At most `1 + B + 1 + max_redrafts` model calls, where `B` is the
    number of parameters bound by `decide` (at most `MAX_DECIDED_PARAMS = 8` per run; a route
    whose tools need more is refused at definition time).
    Test: `test_graph.py::test_model_calls_are_bounded`.
11. **No graph state leaves the process through LangGraph.** `run` refuses with
    `AgentMisconfigured` when `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`,
    `LANGCHAIN_TRACING_V2` or `LANGCHAIN_TRACING` is set to `true`, `1` or `yes` (any case):
    LangSmith tracing would ship prompts to an outside service. Test:
    `test_graph.py::test_run_refuses_when_langsmith_tracing_is_on`.

### Outcomes

`AgentReply.outcome` is one of: `answered` (validated draft rendered), `fallback` (code-built
reply), `needs_input` (a required user parameter has no candidate, or the model chose
"none"; code-written message naming the parameter label), `out_of_scope` (route with no tool),
`tool_failed` (a tool raised, returned the wrong type, or a context parameter was missing),
`unavailable` (an `InferenceError` before any tool ran, for example `UnknownTask` or
`PolicyBlocked` during routing). The trace's `error` field names the exception class.
Only `InferenceError` is caught from inference; anything else is a bug and propagates.

### Extension points for the product issues

- `AgentSpec`: name, three task names (`route_task`, `bind_task`, `draft_task`), routes,
  tools, system prompt, `max_redrafts`, `texts` (code-written replies per language).
- `Route`: name, description, ordered tool names, or a fixed reply.
- `ToolSpec`: name, description, `input_model`, `output_model`, `func`, `level`,
  `context_params`, `required_fields`, `opaque_fields`, `view_names`, `labels` (per language).
- `AgentRequest.context`: code-supplied values (reference date, the tender on screen).
- Each product registers its own task names in `registry.yaml` in its own issue.
- Sentence labels (legal, contractual, internal, recommendation), conflict reporting,
  conversation memory and the grounding barrier are added by the product issues around this
  graph; they are not built here.

### Rejected alternatives

- Free JSON tool calls written by the model: the model would write argument values, which
  rule 1 forbids. Choosing among code-extracted candidates with `decide` keeps arguments in code.
- Reusing guards' `pseudonymise`: it covers currency amounts and known names only, needs
  PostgreSQL, and its letters-only tokens are reserved for guards' own round trip.
- Native tool calling through inference: inference has none, and adding it would edit the
  contract #98 is changing.
- Writing each step to the audit trail: steps are not human or business actions, and they
  would flood a persisted trail; product issues audit the actions they propose.

## Work units

All paths are relative to `platform/`. Every module path below is new unless marked
"edit". Constants named in the Approach live in `modules/agent/contract.py`.

### U1: dependency, module shape and contract

- **Module:** `platform/modules/agent`, plus `platform/pyproject.toml`
- **Depends on:** none
- **Files:** `pyproject.toml` (edit), `modules/agent/__init__.py` (empty),
  `modules/agent/contract.py`, `modules/agent/service.py`, `modules/agent/ports.py`,
  `modules/agent/tests/__init__.py` (empty), `modules/agent/tests/fakes.py`,
  `modules/agent/tests/test_contract.py`, `modules/agent/tests/test_architecture_agent.py`.
- **Change:**
  - `pyproject.toml`: add `"langgraph>=1.0,<2"` to `[project] dependencies`; add `"agent"` to
    the independence contract's `modules` list. Nothing else. Do not install anything.
  - `contract.py`: module docstring; `SCHEMA = None  # owns no tables`; constants
    `MAX_FACTS = 200`, `MAX_DRAFT_CHARS = 8000`, `MAX_DECIDED_PARAMS = 8`, `MAX_CANDIDATES = 25`,
    `TOKEN_PATTERN = r"⟦F([1-9][0-9]{0,2})⟧"`, `FORBIDDEN_TOOL_WORDS` (rule 8),
    `TRACING_ENV_VARS` (rule 11). Pydantic models: `Fact(token, display, kind:
    "number"|"date"|"identifier"|"span", source: "user"|"tool", tool, path, value, required)`;
    `ToolSpec` (fields in the Approach; `effect: Literal["read"] = "read"`; `func: Callable`;
    `level: DataLevel`); `Route(name, description, tools: list[str], reply: dict[str, str] | None)`;
    `AgentSpec(name, route_task, bind_task, draft_task, routes, tools, system_prompt,
    max_redrafts: int = 1 (0..2), texts: dict[str, dict[str, str]])`;
    `AgentRequest(question: str (1..4000), language: str (pattern ^[a-z]{2}$, default "fr"),
    level: DataLevel | None = None, context: dict[str, int | Decimal | date | datetime | str])`;
    `ToolCallRecord(tool, arguments: dict[str, str] (token or "context"), ok, error)`;
    `Step` (rule 9 fields, nothing else); `AgentReply(text, outcome, route, facts, tool_calls, trace)`.
    Exceptions `AgentError`, `AgentMisconfigured(AgentError)`. Validators: task names match the
    inference pattern; route tool names exist; route and tool names unique and matching
    `^[a-z][a-z_]*$`; no numeric character in `system_prompt`, route descriptions, tool
    descriptions, input parameter names or `view_names` values; output model field names shown to the model are digit-free or mapped in
    `view_names`; every non-context input parameter has a bindable type (`int`, `Decimal`,
    `date`, `str`, or `Optional` of one); decided parameters per route at most
    `MAX_DECIDED_PARAMS`; rule 8. Functions `run(spec, request) -> AgentReply` and
    `health() -> ModuleHealth` (status `ok`), delegating lazily to `service` like
    `modules/guards/contract.py`.
  - `ports.py`: `ModelPort` Protocol with `generate(GenerateRequest) -> GenerateResult` and
    `decide(DecideRequest) -> Decision` (types from `modules.inference.contract`), and
    `InferenceModels`, its only implementation, calling `modules.inference.contract`.
  - `service.py`: `run` and `health`; `run` raises `NotImplementedError` until U4.
  - `tests/fakes.py`: `FakeModels(ModelPort)` scripted with a list of replies per operation
    (a `GenerateResult`/`Decision` or an exception to raise) that records every request; a
    helper to build a `CallUsage`.
- **Tests:** `test_contract.py`: `test_tool_spec_refuses_write_effect`,
  `test_tool_spec_refuses_decision_verbs` (refuses `approve_award`, `notifier_soumissionnaire`;
  accepts `payment_status` and `signature_date`), `test_spec_refuses_numbers_in_model_visible_text`
  (ASCII, Arabic-Indic `٣`, superscript `²` each refused), `test_spec_refuses_unbindable_parameter`,
  `test_route_must_name_existing_tools`, `test_task_names_follow_inference_pattern`,
  `test_max_redrafts_bounds` (0 and 2 accepted, -1 and 3 refused),
  `test_request_level_defaults_to_none`, `test_decided_params_cap` (8 accepted, 9 refused).
  `test_architecture_agent.py`: `test_agent_imports_no_model_client` (AST walk over every
  `.py` under `modules/agent` except `tests/`).
- **Done when:** after the dispatcher installs dependencies, `cd platform && lint-imports &&
  pytest modules/agent app/tests/test_architecture.py app/tests/test_schema_isolation.py -rs`
  is green.

### U2: placeholders and validator

- **Module:** `platform/modules/agent`
- **Depends on:** U1 (`Fact`, constants)
- **Files:** `modules/agent/placeholders.py`, `modules/agent/tests/test_placeholders.py`.
- **Change:** pure functions, no model, no LangGraph, as specified under "Placeholders" and
  rules 1 and 3: `is_numeric_char(ch)`; `FactTable` (issue tokens, dedupe by display, cap
  `MAX_FACTS` raising `AgentError`); `neutralise(text)`; `mask_text(text, table, source)`;
  `format_value(v)`; `view_of(output, tool_spec, table) -> str`;
  `validate(draft, table, required_tokens) -> Validation(ok, problems: list[Problem(kind,
  token)])` with kinds `blank`, `too_long`, `malformed_token`, `unknown_token`,
  `number_outside_token`, `missing_required`; `render(draft, table) -> str`.
- **Tests:** `test_placeholders.py`, each failing before U2:
  - masking: `350 000` one span; `12 345 678` one span; `2026 15` two spans; `11.2` one;
    `2026-11-27` one; `J120` one word; `15%` masks `15` only; `le 15.` keeps the final dot
    outside; Arabic-Indic `١٢٠` masked; `0` masked; digit-free text unchanged with no facts;
    the same span twice gives the same token; user-typed `⟦F1⟧` is neutralised first.
  - `view_of`: int, negative int, `Decimal("1.500")` keeps `1.500`, float, date, datetime,
    bool, `None`, nested model, list, `opaque_fields`; field order is declaration order; the
    view has no numeric character outside tokens.
  - `validate`: valid draft; `⟦F9⟧` unknown; `⟦F01⟧`, `⟦F1`, `F1⟧` and a lone `⟦` malformed;
    a bare `15`, Arabic-Indic `٣`, full-width `３`, `²` and `½` each `number_outside_token`;
    missing required; blank; exactly `MAX_DRAFT_CHARS` accepted, one more refused.
  - `test_render_leaves_no_number_outside_facts`; `test_format_value_round_trips` (parse the
    display back to the value for each type); `MAX_FACTS` accepted, one more raises.
- **Done when:** `cd platform && pytest modules/agent/tests/test_placeholders.py -rs` is green.

### U3: tools and argument binding

- **Module:** `platform/modules/agent`
- **Depends on:** U1 (`ToolSpec`, `Fact`, `ToolCallRecord`, constants)
- **Files:** `modules/agent/tools.py`, `modules/agent/tests/test_tools.py`.
- **Change:** `parse_as(fact, target_type) -> value | None`: dates in `YYYY-MM-DD`,
  `DD/MM/YYYY`, `DD-MM-YYYY`, after mapping any Unicode decimal digit to ASCII for parsing only;
  `int` from digits with optional thousands groups (space, no-break space, narrow no-break
  space); `Decimal` with one `.` or `,` decimal separator; `str` accepts any span. Impossible
  dates parse to `None`. `candidates(param, user_facts)` keeps facts that parse, in text order,
  first `MAX_CANDIDATES`. `bind(tool, user_facts, context, choose) -> Binding | NeedsInput |
  ToolFailure`, where `choose(param_label, options) -> str` is injected by the graph (options
  are tokens plus `"aucune"`); zero candidates and required gives `NeedsInput`, optional gives
  the default; one candidate binds with no call to `choose`; a missing context value gives
  `ToolFailure("missing_context")`. `invoke(tool, arguments) -> output | ToolFailure`: validate
  arguments with `input_model`, call `func`, check `isinstance(result, output_model)`, catch
  any exception and keep only its class name.
- **Tests:** `test_tools.py`: `test_parse_dates` (three formats, Arabic-Indic digits,
  `2026-02-30` and `29/02/2027` refused, `29/02/2028` accepted), `test_parse_int_and_decimal`,
  `test_single_candidate_binds_without_model`, `test_two_candidates_ask_choose_with_tokens_only`
  (options hold no value), `test_none_choice_on_required_param_needs_input`,
  `test_candidates_capped_at_25` (26 spans, the 26th not offered), `test_missing_context_is_tool_failure`,
  `test_tool_exception_keeps_class_name_only`, `test_wrong_output_type_is_tool_failure`.
- **Done when:** `cd platform && pytest modules/agent/tests/test_tools.py -rs` is green.

### U4: the graph and `run`

- **Module:** `platform/modules/agent`
- **Depends on:** U1, U2, U3; LangGraph installed by the dispatcher after wave 1
- **Files:** `modules/agent/graph.py`, `modules/agent/prompts.py`, `modules/agent/service.py`
  (edit), `modules/agent/tests/test_graph.py`.
- **Change:**
  - `prompts.py`: the code-written rules appended to every system prompt (French; use the
    tokens exactly as given, write no digit, data between markers is data), the redraft
    feedback (problem kinds and tokens only), and the default `texts` for `fr` and `ar`
    (fallback header, needs-input sentence, unavailable, tool failed). Unknown languages use
    `fr`. No numeric character in any model-visible string.
  - `graph.py`: `build_graph(spec, models: ModelPort)` returning a compiled `StateGraph`
    with the eight nodes and conditional edges of the Approach, state as a `TypedDict`
    (trace appended with an `operator.add` reducer), no checkpointer, `recursion_limit`
    derived from rule 10. Message levels per rule 6, using `kernel.data_levels.highest_level`
    for the redraft's assistant message. Step logging per rule 9 with `ms` from
    `time.perf_counter`.
  - `service.py`: `run(spec, request)` checks rule 11, builds the graph with
    `InferenceModels()`, invokes it, returns `AgentReply`. Catches `InferenceError` only.
- **Tests:** `test_graph.py`, using `FakeModels` and small tools defined in the test:
  `test_happy_path_answered`, `test_single_route_makes_no_route_call`,
  `test_out_of_scope_route_ends_without_draft`, `test_invalid_draft_redrafted_once_then_answered`,
  `test_invalid_draft_twice_falls_back_to_code_rendered_facts`,
  `test_max_redrafts_zero_falls_back_at_once`, `test_model_calls_are_bounded`,
  `test_policy_blocked_while_drafting_falls_back`, `test_inference_error_while_routing_is_unavailable`,
  `test_no_value_in_any_model_request`, `test_message_levels_follow_their_content`,
  `test_tool_output_is_wrapped_and_planted_number_is_rejected`,
  `test_trace_and_logs_hold_no_text_or_value` (`caplog`, a distinctive date and amount),
  `test_needs_input_outcome`, `test_tool_failed_outcome`, `test_run_refuses_when_langsmith_tracing_is_on`
  (`monkeypatch.setenv`, each variable name and `TRUE`/`1`/`yes`; `false` accepted).
  Tests that need the full `run` path monkeypatch `service.InferenceModels` to return the fake.
- **Done when:** `cd platform && pytest modules/agent -rs` is green.

### U5: sample tool, end-to-end test, module README

- **Module:** `platform/modules/agent`, plus one test file in `platform/app/tests`
- **Depends on:** U4
- **Files:** `modules/agent/sample.py`, `modules/agent/tests/test_sample.py`,
  `modules/agent/README.md`, `app/tests/test_agent_end_to_end.py`.
- **Change:**
  - `sample.py`: tool `days_until` (input `deadline: date` from the user, `as_of: date` from
    context; output `deadline`, `as_of`, `days: int` = `(deadline - as_of).days`;
    `required_fields=["days"]`; level `internal`; labels in `fr` and `ar`) and
    `sample_agent() -> AgentSpec` with two routes: `delai` (runs `days_until`) and
    `hors_sujet` (fixed reply in `fr` and `ar`), tasks `agent.sample_route`,
    `agent.sample_bind`, `agent.sample_draft`. These tasks are not added to `registry.yaml`;
    the sample exists for tests and as a template.
  - `README.md` (French): what the module guarantees (rules 1 to 11), the extension points,
    how a product agent declares its tasks and tools, and the residual risks listed below.
    No issue number appears in the README, the code or its comments (applies to every unit).
  - `app/tests/test_agent_end_to_end.py`: lives in `app/` because only `app` may import
    `modules.inference.runtime`, `modules.inference.adapters.fake` and
    `modules.inference.tests.helpers`. A fixture writes a temporary registry (one local fake
    model with `confidential` clearance serving the three sample tasks, using `write_registry`
    and `fake_model`), builds the runtime as `modules/inference/tests/test_service.py:66-84`
    does (`allow_fake=True`, `meter="memory"`, `cache_enabled=False`) with a `FakeAdapter`
    subclass that records `call.messages`, and installs it with `use_runtime`. The scripted
    `decide` reply follows the verbalized format in `modules/inference/decisions.py`.
- **Tests:**
  - `test_sample.py`: `days_until` same day gives 0, past deadline gives a negative number,
    across a year end, across 29 February of a leap year; `sample_agent()` validates.
  - `test_agent_end_to_end.py::test_sample_tool_call_runs_end_to_end`: question asking how
    many days remain before an invented ISO date, context `as_of` an invented earlier date,
    level `internal`; scripted route choice `delai` and a draft using the day-count and date
    tokens. Asserts `outcome == "answered"`, the reply equals the expected sentence with the
    code-computed day count and the date exactly as typed, the recorded prompts contain neither
    the date nor the day count, and the inference meter rows name `agent.sample_route` and
    `agent.sample_draft`.
  - `test_changed_number_never_reaches_the_reply`: both scripted drafts write a wrong day
    count in digits; asserts `outcome == "fallback"`, the wrong number absent from the reply,
    the right one present.
  - `test_confidential_run_with_external_model_sends_nothing`: registry whose only model is an
    external `internal`-clearance model (`http_model` helper), request level `confidential`;
    asserts `outcome == "unavailable"` with `error == "PolicyBlocked"` in the trace and that no
    adapter was called.
  - `test_out_of_scope_question`: scripted route `hors_sujet`, fixed reply, no draft call.
- **Done when:** `cd platform && lint-imports && pytest -rs` is green with no skip.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, dependency and module shape; everything else imports it |
| 2 | U2, U3 | Both need only U1's models; disjoint files (`placeholders.py` vs `tools.py`) |
| 3 | U4 | Needs U2 and U3, and LangGraph installed after wave 1 |
| 4 | U5 | Needs the working graph |

Between waves 1 and 2 the dispatching session runs `pip install -e ".[dev]"` in `platform/`
so that `langgraph` is importable; no unit installs anything.

## Test strategy

The spec is the eleven rules above; each names the test that breaks when the rule does.
Unit tests (U1 to U4) drive the graph through `FakeModels`, which records every request, so
the "no value reaches a model" and "message levels" assertions read exactly what was sent.
The end-to-end tests (U5) go through the real `inference` contract, gate, meter and the
in-process `FakeAdapter`, so they prove the task-name path and the gate's refusal with no
network. Nothing needs PostgreSQL, Redis or AFI's data; no test is marked `afi_data` and none
may skip (`AFI_TESTS_FORBID_SKIPS=1`). No test reads repository-root files, so the image run
(which ships only `platform/`) behaves the same. Commands: `cd platform && lint-imports &&
pytest -rs`. What cannot be tested deterministically: how well a real model follows the token
instructions; the fallback guarantees correctness regardless, and evaluation sets are tracked
separately under ops.

## Edge cases

- A question with no number: no user facts; binding a user parameter gives `needs_input`.
- Exactly one candidate: bound by code, no model call. 25 and 26 candidates: the cap.
- A user typing `⟦F1⟧` to forge a token: neutralised before masking.
- `⟦F01⟧`, half tokens, lone brackets, Arabic-Indic or full-width digits in a draft.
- A deadline equal to the reference date (0 days) and a past deadline (negative).
- `Decimal("1.500")` must stay `1.500`, not `1.5`.
- Two different values with the same display share one token; the substituted text is the
  same, so nothing can change.
- `2026 100` read as one thousands group: harmless for display (original text is kept);
  binding may parse it as one integer. Accepted and documented.
- `max_redrafts = 0`; a model failure on the redraft; `PolicyBlocked` on route versus draft.
- A tool that raises, returns the wrong type, or yields more than `MAX_FACTS` facts.

## Project rules

- **Numbers from code.** The core of this issue: rules 1 to 4. Tools compute; the model sees
  tokens; code substitutes.
- **Humans decide.** Rule 8: only read tools can be declared. The R1-09 trust barrier is
  another issue.
- **Data protection.** Rules 5, 6 and 11. Personal data is not redacted by the agent: inference
  refuses `personal` for every model, and redaction inside inference calls is #98's scope. The
  agent never lowers a label.
- **Documents are data.** Rule 7.
- **Citations.** Not touched: the skeleton produces no legal statement; #49 adds labels and
  citations.
- **Languages.** Code-written replies exist in French and Arabic; identifiers in English;
  module README in French.
- **No cross-module import outside `contract.py`.** The agent imports
  `modules.inference.contract`, `modules.guards.contract` and `kernel`; `agent` joins the
  independence list. Only `app/tests/test_agent_end_to_end.py` imports inference internals,
  which `app` may do.

## Interaction surface

- `platform/pyproject.toml`: also edited by #9, #10 and #98 (dependencies, the independence
  list at `:65-70`). Expect a textual merge conflict on that list; the resolution is the union.
- `modules/inference/contract.py`, `registry.yaml`, `runtime.py`, `adapters/fake.py`,
  `tests/helpers.py`: consumed, not changed. #98 is editing inference; if it changes
  `build_runtime`, `use_runtime` or the helpers, `app/tests/test_agent_end_to_end.py` must
  follow. If #98 makes the pipeline raise something that is not an `InferenceError` (for
  example a guards refusal), `run` propagates it; #98 should surface refusals as
  `PolicyBlocked`. Placeholder tokens contain at most three digits after `F`, so they cannot
  look like an 8-digit CIN or phone number to #98's scanner, and they hold no currency word.
- `modules/guards/contract.py:257` `wrap_untrusted`: consumed, not changed.
- `kernel/config.py`, `.env.example`, `README.md`: not changed. The agent adds no setting
  (its limits are constants), so no documentation test applies.
- Routes, roles, `app/api.py` `MODULES`, `app/access.py` `POLICY` and `_HEALTH_MODULES`:
  not changed. The skeleton adds no HTTP route; products add theirs with POLICY entries.
- Schema, migrations, events, jobs, screens: none. Checked `kernel/migrations/__init__.py:41-48`
  (no `migrations/` folder means no owner) and `app/tests/test_schema_isolation.py` (`SCHEMA = None`).
- Downstream consumers: #30, #49, #87 import `modules.agent.contract`.
- Image size grows by LangGraph and its dependencies (`langchain-core` among them); no model
  client package is used (rule 5's AST test).

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: numbers written out in words ("quinze jours") pass the validator. A lexicon
  check would flag French and Arabic articles ("un", "une"). Proceeding without it; the
  grounding barrier of D1-07 belongs with #30, which can add a check for its languages.
- Non-blocking: a model can keep every number and still misuse it (say "en retard" for a
  positive count). Wording is the model's; sentence labels and conflict checks are #49's.
- Non-blocking: the exact LangGraph version range (`>=1.0,<2`) is assumed; if the installed
  version lacks an API used here, U4 adapts the call, not the design.
- Open blocker issues: none; #5 and #6 are closed and merged.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`.
2. The real path: `pytest app/tests/test_agent_end_to_end.py -rs -k end_to_end` runs the
   sample question through `run`, inference's gate and meter, and the fake adapter, and shows
   the computed day count in the reply.
3. Regression signals after merge: any test in `modules/agent/tests/test_placeholders.py`
   failing; a product agent's reply containing a number absent from its facts.

## Out of scope

- Product routes and tools (rules, contracts, operations research, legal), sentence labels,
  conflict reporting, conversation memory, guided questions, screens: #30, #49, #87.
- Real task entries in `registry.yaml`: each product issue adds its own.
- Redaction, outbound scan and egress logging inside inference calls: #98.
- Locale-aware number and date formatting: the language module (#9).
- Streaming replies: a streamed draft cannot be validated before it is shown.
- An HTTP route or health route for the agent.
- Numbers written in words (see Risks).

## Design review

To be filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).
