# Agent skeleton: LangGraph graph, typed tool calling, placeholder validator

- **Issue:** #12
- **Status:** Approved for build under the owner's round 2 ruling (see Design review)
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

The repository is public: nothing here describes AFI data; examples use invented values.

## Current state

Evidence from the worktree at `800baf9`. Paths are relative to `platform/`.

**Inference (the only door to a model)**

- `modules/inference/contract.py:300` `generate(GenerateRequest) -> GenerateResult`,
  `:320` `decide(DecideRequest) -> Decision`. Both delegate lazily to `service`.
- `modules/inference/contract.py:94` `Message(role: "system"|"user"|"assistant", content, level: DataLevel|None)`;
  the level is per message and `None` means confidential (`kernel/data_levels.py:15`).
  `:100` `GenerateRequest(task, messages, max_tokens=1024, temperature=0.0)`;
  `:110-120` `DecideRequest(task, messages, options, options_level)`: options are 2 to 26
  (`:113`), non-blank and distinct, else a pydantic `ValidationError`;
  `:171` `GenerateResult(task, text, usage)`; `:194` `Decision(task, choice, probabilities, method, usage)`.
- `modules/inference/contract.py:270` `InferenceError(RuntimeError)`, with subclasses
  `UnknownTask` `:274`, `NoModelAvailable` `:278`, `OperationMismatch` `:282`,
  `StreamInterrupted` `:286`, `PolicyBlocked` `:290`.
- `modules/inference/gate.py:41`: the gate computes the request's level as the highest
  message level and refuses with `PolicyBlocked` when no model in the task's chain has the
  clearance. An external model is capped at `internal` (`contract.py:263`); `personal` is
  refused by every clearance (`kernel/data_levels.py:12`).
- A task is one line in `modules/inference/registry.yaml`, for example
  `{task: proc.legal_qa, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}`;
  the name must match `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$` (`contract.py:239`).
- `modules/inference/contract.py:9` says personal data is removed by `guards` "before any
  call", but inference does not call guards today. Issue #98 (in progress elsewhere) wires
  redaction, the outbound scan and the egress log into inference.
- `modules/inference/runtime.py:89-117`: the installed runtime is a module global
  (`_override`) set by `use_runtime`, not a context variable.
- Fake adapter: `modules/inference/adapters/fake.py:41` `FakeAdapter(script)`, scripted per
  model name with `ok`, `fail:<kind>` or `reply:<text>` (`:64`), consumed in order, last one
  repeats; `adapter.calls` (`:45`) does not keep the messages. Tests build a runtime with
  `build_runtime(settings, adapters={"fake": adapter}, cache=..., meter=...)`
  (`modules/inference/runtime.py:42`) and install it with `use_runtime(rt)` (`runtime.py:108`);
  the full setup is `modules/inference/tests/test_service.py:66-84` with helpers
  `write_registry`, `fake_model` and `http_model` in `modules/inference/tests/helpers.py`.
  With `meter="memory"` and `cache_enabled=False` no PostgreSQL or Redis is needed.
- Verbalized `decide` parses a JSON distribution (`modules/inference/decisions.py:31`
  `instruction`, parse near `:119`).
- `runtime`, `adapters` and `tests.helpers` are not in the inference contract, so code under
  `modules/` other than inference cannot import them (`pyproject.toml:71`); `app/` can.

**Guards**

- `modules/guards/contract.py:257` `wrap_untrusted(text, source) -> str`, pure
  (`modules/guards/service.py:201` calls `untrusted.wrap`); it raises `GuardsRefused` above
  `MAX_TEXT_CHARS` (200 000) characters (`modules/guards/untrusted.py:72`). Output frame at
  `untrusted.py:80-85`: begin marker with a 16-letter nonce, a sentence telling the model not
  to follow instructions in the data, the body, an end marker.
- `modules/guards/contract.py:63-77`: `GuardsError(RuntimeError)` with `GuardsUnavailable`,
  `MappingNotFound`, `GuardsRefused`.
- `modules/guards/contract.py:227` `pseudonymise` and `:233` `restore` need PostgreSQL by
  default (`modules/guards/service.py:50`); their tokens are `[BIDDER_A]`, `[PERSON_B]`,
  `[AMOUNT_C]`, `[REF_D]` (`contract.py:42`). Amount detection is currency-anchored
  (`modules/guards/detectors.py:51-54`); bare numbers, dates, lot numbers and article numbers
  get no placeholder (`detectors.py:25-32`).

**Logging, results, architecture**

- `kernel/telemetry.py:10` `get_logger(name)`, plain text under the `afi` logger.
- `modules/audit/contract.py:190` `record(AuditEvent)`; a persisted management trail.
- `kernel/results.py:42` `RuleResult` is the labelled envelope later tools will return.
- `pyproject.toml:57-83`: three import-linter contracts. The independence contract lists the
  13 modules by hand (`:65-70`) and ignores only `modules.** -> modules.*.contract` (`:71`);
  `kernel` may not import `modules` or `app` (`:73-77`); `modules` may not import `app`
  (`:79-83`). Nothing restricts what `app` imports.
- `app/tests/test_architecture.py:10-12` runs `lint_imports`; `:15-19` requires every folder
  in `modules/` to have `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`.
- `app/tests/test_schema_isolation.py:159-172` requires every module to have a `migrations/`
  folder with exactly one root revision named `<module>_0001`, and any `SCHEMA` literal in a
  migration equal to the module name. `modules/language/migrations/language_0001_schema.py`
  is the template for a module that owns no table yet (creates the schema only), with
  `SCHEMA = None` in its `contract.py`.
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
  carries the issued placeholders unchanged. Guards' pseudonyms cover names, currency amounts
  and known references only, and need a database.
- No structured step log in the kernel.
- No prompt-recording fake adapter and no echo mode.

## Approach

### Where it lives

A new module, `platform/modules/agent`. It cannot live in `kernel` because it calls the
`inference` and `guards` contracts, and the kernel may not import modules
(`pyproject.toml:73-77`). It does not belong in `inference`, which is the model gateway that
#98 is editing right now; the agent is a consumer of that gateway. Product agents (#30, #49,
#87) live in their own modules and import `modules.agent.contract` only. `agent` is added to
the independence list so its own imports are checked. It owns no table: `SCHEMA = None` in
`contract.py`, and, as `test_schema_isolation.py:159` requires, a root migration
`migrations/agent_0001_schema.py` that only creates the `agent` schema, copied from the
language module's. No HTTP route, no `MODULES` entry, no setting.

### The graph

One compiled LangGraph `StateGraph` per run, with no checkpointer and no memory between runs.
Eight nodes, each appending one `Step` to the trace:

1. `mask_input`: neutralise every `⟦` and `⟧` typed by the user (replaced by `(` and `)`),
   then replace every number-bearing span of the question with a placeholder (rules below).
2. `route`: pick a route. With one route, code picks it and no model is called. With two to
   26 routes, `inference.decide` on the agent's `route_task`; the options are the routes'
   code-written descriptions, which the spec guarantees are non-blank and distinct.
3. `bind`: fill each tool parameter. Context parameters come from `AgentRequest.context`
   (code values such as the reference date). User parameters come from the question's
   placeholders whose original text parses to the parameter's type: zero candidates means
   `needs_input` when required, one candidate is bound by code with no model call, two or more
   go to `inference.decide` on `bind_task` with at most 25 candidate tokens plus the option
   `aucune`. The model only ever chooses among values code extracted; it never writes an argument.
4. `call_tools`: validate the bound arguments with the tool's input model, call the tool,
   check the result is an instance of its output model, turn the output into placeholders.
5. `draft`: build the tool view (at most `MAX_VIEW_CHARS = 20000` characters per tool), wrap
   it with `guards.contract.wrap_untrusted(view, source="tool:<name>")`, then
   `inference.generate` on `draft_task`. Messages: the code-written system prompt (level
   `public`), the masked question (the request's level), the wrapped tool data (the tool's level).
6. `validate`: the placeholder validator (rule 1). On failure, go back to `draft` with a
   code-written feedback message naming the problem kinds and tokens, at most `max_redrafts` times.
7. `render`: substitute each token with its fact display and run the structural check on the
   result (rule 2).
8. `fallback`: build the reply from the facts by code, without the model; the result passes
   the same structural check.

A route with no tools carries a fixed code-written reply (`out_of_scope`) and ends after
`route`. Every model call goes through the internal `ModelPort`, whose only production
implementation calls `modules.inference.contract`.

### Placeholders

- Token format `⟦F<n>⟧`, `n` from 1 to 999 with no leading zero: the exact regex
  `TOKEN_PATTERN = "⟦F([1-9][0-9]{0,2})⟧"`, ASCII `F` and ASCII digits only. The brackets are
  U+27E6 and U+27E7; they collide with neither guards' `[KIND_X]` tokens nor Dalila's
  `[[ZONE]]` tags (D1-06).
- **Numeric character**: any character with a Unicode numeric value
  (`unicodedata.numeric(ch, None) is not None`): ASCII, Arabic-Indic, extended Arabic-Indic,
  full-width and mathematical digits, superscripts, fractions, Roman numeral characters.
- **Invisible character**: any character of Unicode category `Cf`, `Cs`, `Co` or `Cn`
  (zero-width characters, bidirectional controls such as U+202E and U+2066, private use,
  unassigned).
- **Span** (`find_spans`, used by `mask_text`): a maximal run of letters, numeric characters
  and the joiners `. , / : - _` that contains at least one numeric character, with leading and
  trailing joiners left outside, then extended by one directly following `%` or `‰`. Two spans
  separated by exactly one space, no-break space or narrow no-break space are joined when the
  first ends with a digit and the second is exactly three digits (thousands groups).
- **Signs belong to the value (rule 13).** A sign character (`SIGN_CHARS`: U+002D hyphen-minus,
  U+2212 minus sign, U+002B plus sign) directly before a span, with no space between, is carried
  into the span when the character before the sign is the start of the text, whitespace, or one
  of `OPENERS`. So `-7` and `−7` are one fact whose value is minus seven, and `+7` one fact whose
  display keeps the plus. A span whose nearest non-whitespace character before it, on the same
  line, is any other dash (category `Pd`), a mathematical symbol (category `Sm`), or a sign
  separated from it by whitespace (`- 7`) is marked `sign_ambiguous`: it stays a fact the model
  sees as a token, but it is never a candidate for an `int` or `Decimal` parameter. A hyphen
  inside a run (`3-7`, `J-120`, `lot-7`) is a joiner, so the whole run is one span, which parses
  as neither `int` nor `Decimal`.
- The display of a user fact is its original text, sign included, unchanged. `find_spans` is also
  the scanner the structural check uses.
- **Tool facts** (`view_of`): the tool output model is walked in field declaration order,
  depth first. `int`, `float`, `Decimal`, `date` and `datetime` leaves become one fact each;
  `str` leaves are masked like user text, except fields listed in `opaque_fields`, which become
  one identifier fact each whatever their content; `bool` renders as `oui` or `non`; `None` as
  `absent`; lists render as `•` bullets with no index. The view shows field names (or the
  tool's `view_names`) and tokens only.
- **Display** (`format_value`): `int` as `str(v)`, `Decimal` as `format(v, "f")` (scale kept),
  `float` as `repr(v)`, `date` as ISO `YYYY-MM-DD`, `datetime` as `isoformat()`. When the tool
  declares `units[path]` (code-written, for example `%` or `DT`), the display is the value, a
  no-break space, then the unit, so a unit or a currency is attached by code, never by the
  model. Locale formatting is out of scope (language module, #9).
- One token per distinct display string in a run; numbering follows the order of first
  appearance: question spans first, then tool outputs in route order. At most `MAX_FACTS = 200`
  facts per run.

### Rules this issue exists to enforce, each with the tests that fail if it breaks

Constants and character sets below live in `modules/agent/contract.py` so tests can import them.

1. **The validator: no model writes, alters, extends or joins a number or identifier.** Before
   validation, code normalises the draft to NFC and replaces each `\r\n` with `\n`; the delivered
   text is built from that normalised draft. A draft is accepted only when every condition holds;
   each failure has its problem kind:
   - V1 `blank` / `too_long`: not blank; at most `MAX_DRAFT_CHARS = 8000` characters.
   - V2 `invisible_char`: no invisible character anywhere in the draft.
   - V3 `malformed_token` / `number_outside_token`: outside the matches of `TOKEN_PATTERN`
     there is no `⟦`, no `⟧`, and no numeric character.
   - V4 `unknown_token`: every token was issued in this run.
   - V5 `char_not_allowed`, the draft alphabet, a whitelist. Outside tokens, every character is
     one of the following, and any other character refuses the draft wherever it stands:
     - a letter (categories `Lu`, `Ll`, `Lt`, `Lm`, `Lo`);
     - a combining mark (`Mn`, `Mc`, `Me`) whose preceding character is a letter or a combining
       mark that itself follows a letter (Arabic vowel signs, decomposed accents);
     - `WHITESPACE_OK`, exactly: U+0020 space, U+000A line feed, U+00A0 no-break space,
       U+202F narrow no-break space;
     - `OPENERS`: `(` U+0028, `«` U+00AB, `“` U+201C, `"` U+0022;
     - `CLOSERS`: `)` U+0029, `»` U+00BB, `”` U+201D, `"` U+0022;
     - `SENTENCE_PUNCT`: `.` U+002E, `,` U+002C, `;` U+003B, `:` U+003A, `!` U+0021, `?` U+003F,
       `…` U+2026, `،` U+060C, `؛` U+061B, `؟` U+061F, `۔` U+06D4;
     - `BULLET` `•` U+2022, only at the start of a line (after optional spaces) and followed by a space;
     - `WORD_JOINERS` `-` U+002D, `‐` U+2010, `'` U+0027, `’` U+2019, only when the character
       before is a letter (or a combining mark following a letter) and the character after is a
       letter, as in « c’est-à-dire ».
     So every sign and dash outside a word (`-`, `−`, `+`, `±`, `–`, `—`), every mathematical
     symbol (`Sm`: `< = > ~ × ÷`), currency symbol (`Sc`), other symbol (`Sk`, `So`), and `%`,
     `‰`, `°`, `/`, `\`, `_`, `@`, `#`, `&`, `*`, `[`, `]`, `{`, `}`, `|`, tab and a carriage return
     not followed by a line feed are refused. Units and currency are attached by code through
     `ToolSpec.units`, never written by the model.
   - V6 `glued_token`: nothing is glued to a token. After a token comes the end of the text,
     a `WHITESPACE_OK` character, or a run of `CLOSERS` and `SENTENCE_PUNCT` characters that is
     itself followed by the end of the text or a `WHITESPACE_OK` character. Before a token comes
     the start of the text, a `WHITESPACE_OK` character, or a run of `OPENERS` that is itself
     preceded by the start of the text or a `WHITESPACE_OK` character.
   - V7 `adjacent_tokens`: the text between two consecutive tokens contains at least one letter
     or one line break.
   - V8 `missing_required`: every token the tools marked required appears.
   Tests (U2, `tests/test_validator.py`), each run with a number fact and with an opaque
   identifier fact where the form applies:
   `test_accepts_french_sentence_with_hyphens_and_apostrophes` (« C’est-à-dire qu’il reste ⟦F1⟧
   jours, d’après l’outil. », also in decomposed form, must PASS);
   `test_accepts_arabic_sentence` (an Arabic sentence with vowel signs, the Arabic comma and
   question mark, and two tokens, must PASS);
   `test_accepts_allowed_token_neighbours` (`(⟦F1⟧).`, `« ⟦F1⟧ »`, `"⟦F1⟧",` then a space,
   `• ⟦F1⟧` at a line start, a token at the very start and the very end);
   `test_rejects_parenthesised_sign` (`-(⟦F1⟧)`, `- (⟦F1⟧)`, `(-⟦F1⟧)`, `−(⟦F1⟧)` with U+2212);
   `test_rejects_signs_and_symbols_anywhere` (`-⟦F1⟧`, `+⟦F1⟧`, `±⟦F1⟧`, `~⟦F1⟧`, `<⟦F1⟧`,
   `=`, `×`, en dash, em dash, a free U+2010, and a sign elsewhere in the sentence:
   « le délai - voir plus bas - est de ⟦F1⟧ jours »);
   `test_rejects_units_and_currency` (`⟦F1⟧%`, `⟦F1⟧ %`, `⟦F1⟧‰`, `⟦F1⟧°`, `€⟦F1⟧`, `⟦F1⟧ $`,
   `⟦F1⟧ /an`);
   `test_rejects_glued_after_token` (`⟦F1⟧.ALT`, `⟦F1⟧,5`, `⟦F1⟧:x`, `⟦F1⟧)x`, `⟦F1⟧ALT`,
   `⟦F1⟧'s`, `⟦F1⟧-bis`);
   `test_rejects_glued_before_token` (`x(⟦F1⟧`, `ALT.⟦F1⟧`, `ALT-⟦F1⟧`, `ALT⟦F1⟧`, `l’⟦F1⟧`);
   `test_rejects_adjacent_tokens` (`⟦F1⟧⟦F2⟧`, `⟦F1⟧⟦F1⟧`, `⟦F1⟧ ⟦F2⟧`, `⟦F1⟧, ⟦F2⟧`,
   `⟦F1⟧.⟦F2⟧`); `test_accepts_tokens_separated_by_word_or_line_break`;
   `test_rejects_lookalike_digits` (`٣`, `۳`, `３`, `𝟏`, `²`, `½`, `Ⅻ` outside a token);
   `test_rejects_lookalike_tokens` (`〚F1〛`, `[F1]`, `⟦Ｆ1⟧`, `⟦F１⟧`, `⟦F01⟧`, `⟦F1`, `F1⟧`,
   a lone `⟦`); `test_rejects_invisible_chars` (U+200B, U+200D, U+202E, U+2066, next to a token
   and far from it); `test_rejects_bullet_mid_line`; `test_rejects_tab_and_lone_carriage_return`;
   `test_crlf_is_normalised`; `test_rejects_unknown_and_missing_required`; `test_length_boundary`
   (exactly 8000 accepted, 8001 refused); `test_blank_refused`.
2. **The structural check: the delivered text holds the facts' displays and nothing else that
   can carry or change a value.** `render` returns the text and the list of rendered spans
   (start, end, token). `check_rendered(text, spans, table)` accepts only when: P1 each span's
   text equals its fact's display; P2 every character outside the spans satisfies V2, V3 and V5;
   P3 every span found by `find_spans` in the rendered text lies inside exactly one rendered span,
   so two facts never read as one number; P4 V6 and V7 hold at every rendered span. A failure
   sends the run to `fallback`. The fallback text and every fixed reply pass the same check
   (displays may contain any character; the text around them may not).
   Tests (U2, `tests/test_render.py`), on texts built directly, bypassing the validator:
   `test_render_substitutes_displays_exactly`;
   `test_check_rendered_rejects_merged_numbers` (`153` from spans `15` and `3`, `77` from two
   spans `7`, `350 000` from spans `350` and `000`);
   `test_check_rendered_rejects_parenthesised_sign` (`-(15)`, `- (15)`, `(-15)`, `−(15)` around
   span `15`); `test_check_rendered_rejects_identifier_extension` (`ALPHA.ALT` and `ALT.ALPHA`
   around span `ALPHA`); `test_check_rendered_rejects_unit_glue` (`15%`, `15 %` around span `15`);
   `test_check_rendered_rejects_number_outside_spans`; `test_signed_and_unit_displays_pass`
   (displays `-3`, `+7`, `15 %`, `2026-11-27`); `test_fallback_and_fixed_replies_pass_check_rendered`.
3. **A draft that fails validation is never delivered, in whole or in part.** It is redrafted
   at most `max_redrafts` times (default 1, allowed 0 to 2); if still invalid, the reply is built
   by code (`outcome="fallback"`): a localised header and one line per tool fact, `label : display`,
   labels being code-written and digit-free. The invalid draft text appears nowhere in the reply.
   Tests (U5): `test_graph.py::test_invalid_draft_twice_falls_back_to_code_rendered_facts`,
   `test_graph.py::test_max_redrafts_zero_falls_back_at_once`,
   `test_graph.py::test_invalid_draft_redrafted_once_then_answered`.
4. **No fact value reaches a model.** Every message the agent builds holds no numeric character
   outside tokens. Code-written model-visible text (system prompt, route and tool descriptions,
   parameter names, view names) is refused at definition time if it holds a numeric or invisible
   character; code-written user-facing text (fixed replies, `texts`, labels, units) must also pass
   the draft alphabet (V2, V3, V5). Tests: `test_contract.py::test_spec_refuses_numbers_in_model_visible_text`
   and `test_contract.py::test_spec_refuses_fixed_text_outside_alphabet` (U1),
   `test_graph.py::test_no_value_in_any_model_request` (U5), and the end-to-end test (U6),
   which records the prompts at the adapter.
5. **Every model call goes through `inference` by task name.** The contract offers no way to
   supply another model caller; `ModelPort`'s only production implementation calls
   `modules.inference.contract.generate` and `decide`. Tests: `test_ports.py::test_agent_imports_no_model_client`
   (U4; AST scan of every `.py` under `modules/agent` outside `tests/`: no `httpx`, `requests`,
   `urllib`, `socket`, `openai`, `anthropic`, `langsmith`, or `langchain_*` package other than
   `langchain_core`), `test_ports.py::test_inference_models_calls_the_contract` (U4), and the
   end-to-end test reading the inference meter rows for the task names (U6).
6. **Masking never lowers a data level.** Each message carries the level of what it holds:
   question at `AgentRequest.level` (default `None`, which inference treats as confidential),
   tool data at the tool's declared level, code text at `public`, a redraft's assistant message
   at the highest level of the messages it was drafted from (`kernel.data_levels.highest_level`).
   Confidential data reaches a local model only and personal data reaches none.
   Tests: `test_graph.py::test_message_levels_follow_their_content` (U5),
   `test_agent_end_to_end.py::test_confidential_run_with_external_model_sends_nothing` (U6).
7. **Tool outputs are data, never instructions.** Tool data is wrapped by
   `guards.contract.wrap_untrusted`; an instruction planted in a tool string can at most change
   words, never a number, because rules 1 and 2 still hold.
   Test: `test_graph.py::test_tool_output_is_wrapped_and_planted_number_is_rejected` (U5).
8. **The agent prepares, humans decide.** `ToolSpec.effect` accepts only `"read"`, and a tool
   whose name contains the word `award`, `approve`, `sign`, `notify`, `pay`, `attribuer`,
   `approuver`, `signer`, `notifier` or `payer` (split on `_`) is refused.
   Tests (U1): `test_contract.py::test_tool_spec_refuses_write_effect`,
   `test_contract.py::test_tool_spec_refuses_decision_verbs`.
9. **A step log carries no text and no value.** `Step` has only `node`, `outcome`, `ms`,
   `task`, `tool`, `tokens` (token names), `problems` (problem kinds), `error` (exception class
   name), `count`. Each step is logged on `kernel.telemetry.get_logger("agent")` with the same
   fields. Test: `test_graph.py::test_trace_and_logs_hold_no_text_or_value` (U5).
10. **A run is bounded.** At most `1 + B + 1 + max_redrafts` model calls, where `B` is the
    number of parameters bound by `decide` (at most `MAX_DECIDED_PARAMS = 8` per route, checked
    at definition time); the LangGraph recursion limit is derived from the same bound.
    Test: `test_graph.py::test_model_calls_are_bounded` (U5), including the longest path.
11. **No graph data reaches a LangChain callback or tracer, by any route, and the check itself
    cannot escape.** Written against the installed `langgraph 1.2.24`, `langchain-core 1.8.5`
    and `langsmith 0.16.2`. By construction:
    (a) `run` executes the graph inside a fresh, empty `contextvars.Context()`, so no tracing
    context variable is inherited (`langchain_core.tracers.context.tracing_v2_enabled`,
    `langsmith.tracing_context`, a configure hook bound to a context variable); (b) the graph is
    invoked with `config={"callbacks": []}`; (c) inside that context, before invoking, `run`
    calls `CallbackManager.configure(inheritable_callbacks=[], local_callbacks=None)` (the
    function LangGraph uses to attach handlers) and refuses if it returns any handler, which
    covers the tracing environment variables, LangSmith's process-wide switch
    (`langsmith.configure(enabled=True)`, which a fresh context does not clear), a configure hook
    bound to an environment variable, and the global debug and verbose flags; (d) it refuses when
    any of `TRACING_ENV_VARS` = `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING_V2`,
    `LANGCHAIN_TRACING`, `LANGCHAIN_HANDLER` is set in LangChain's own sense
    (`langchain_core.utils.env.env_var_is_set`: present and not `""`, `"0"`, `"false"`, `"False"`);
    (e) the whole pre-flight, (c) and (d), runs inside `try/except Exception`: any exception, such
    as the `RuntimeError` that `CallbackManager.configure` raises in `langchain-core 1.8.5` when
    `LANGCHAIN_HANDLER` is set, ends the run in `refused` with the class name in `error`. Every
    refusal happens before any model call. The inference calls themselves run in a copy of the
    caller's context taken before isolation (`ModelPort`), so the inference runtime and any
    request-scoped state behave as if called directly; inference uses no LangChain code.
    Tests (U4, `tests/test_isolation.py`, each with a recording callback handler or a recording
    fake LangSmith client, asserting the run is refused with no model call, or that zero events
    and zero runs are recorded): `test_env_var_tracing_is_refused` (each of the five names with
    `true`, `1`, `yes`, `FALSE`; unset, `""`, `0`, `false`, `False` accepted);
    `test_langchain_handler_variable_is_refused` (set to `true` with nothing else set);
    `test_probe_exception_is_refused` (`CallbackManager.configure` patched to raise
    `RuntimeError`: `refused`, `error == "RuntimeError"`);
    `test_langsmith_global_switch_is_refused` (`langsmith.configure(enabled=True)`, restored with
    `monkeypatch` on `langsmith._internal._context._GLOBAL_TRACING_ENABLED`);
    `test_tracing_v2_enabled_context_receives_nothing`; `test_langsmith_tracing_context_receives_nothing`;
    `test_context_var_configure_hook_receives_nothing`; `test_env_var_configure_hook_is_refused`;
    `test_global_debug_is_refused`; `test_global_verbose_is_refused_or_receives_nothing`;
    `test_inference_call_sees_caller_context`. The isolation tests drive a two-node LangGraph
    graph built in the test; `test_graph.py::test_run_is_isolated_under_tracing_context` (U5)
    repeats the context case on the real graph.
12. **Every failure ends in a documented outcome.** `run` never raises for a failure coming
    from inference, guards, a tool or pydantic validation; the table under "Outcomes" maps each
    one. The boundaries are: around every `ModelPort` call and every guards call, `Exception`
    is caught; around a tool's `func`, `Exception` is caught; argument and output validation
    catch `pydantic.ValidationError`; the tracing pre-flight catches `Exception` (rule 11 (e)).
    Only `BaseException` that is not an `Exception`
    (interrupts) and errors in the agent's own code propagate. The exception class name goes to
    the step's `error` field, never its message. Test: `test_outcomes.py::test_every_failure_source_ends_in_documented_outcome`
    (U5), parametrized with one case per row of the table.
13. **A sign in the user's text belongs to the value; a value never silently becomes its
    positive.** The span rules under "Placeholders" carry a directly preceding sign into the
    fact, and mark every other sign-like neighbour `sign_ambiguous`. `parse_as` reads a leading
    `-` or `−` as minus and `+` as plus; a `sign_ambiguous` span is never an `int` or `Decimal`
    candidate, so a parameter whose only number is one ends in `needs_input`. The tool's own
    input constraints (for example `ge=0`) therefore see the real signed value.
    Tests (U2, `tests/test_masking.py`): `test_sign_is_carried_into_span` (`-7`, `−7` with U+2212,
    `+7`, `(-7)`, `« -7 »`, `-350 000`); `test_spaced_or_other_sign_is_ambiguous` (`- 7`, `−  7`,
    `–7` and `– 7` with an en dash, `± 7`); `test_word_joining_hyphen_is_not_a_sign` (`3-7`,
    `J-7`, `lot-7` each one unsigned span).
    Tests (U3, `tests/test_tools.py`): `test_negative_input_binds_negative_value` (`-7` and `−7`
    bind minus seven to an `int` parameter); `test_plus_sign_binds_positive_value` (`+7` binds
    seven); `test_negative_input_fails_non_negative_constraint` (`-7` against `Field(ge=0)`:
    `needs_input` with `error == "ValidationError"`, the tool is never called with seven);
    `test_spaced_sign_is_never_bound_as_number` (`- 7` alone: `needs_input`; next to an unsigned
    `9`, only `9` is bound); `test_range_hyphen_is_not_a_number_candidate` (`3-7`: no `int`
    candidate, `needs_input`; a `str` parameter accepts `3-7`).

### Outcomes

`AgentReply.outcome` is one of the values below. "Before tools" means route or bind.

| Source of the failure | Outcome | `error` in the trace |
| --- | --- | --- |
| Validated draft rendered and checked | `answered` | none |
| Route with no tool | `out_of_scope` | none |
| Required user parameter with no candidate, model chose `aucune`, or bound value fails the input model | `needs_input` | none, or `ValidationError` |
| Tracing exposure (rule 11), any exception raised by the tracing pre-flight, or the question alone exceeds `MAX_FACTS` | `refused` | `TracingEnabled`, the exception's class name, `TooManyFacts` |
| Any exception from `ModelPort` or guards before tools (`InferenceError`, `GuardsError`, `ValidationError`, other) | `unavailable` | class name |
| Tool raised, returned the wrong type, missing context value, or its output exceeds `MAX_FACTS` | `tool_failed` | class name, `WrongOutput`, `MissingContext`, `TooManyFacts` |
| Draft invalid after `max_redrafts`; any exception from `ModelPort` or `wrap_untrusted` while drafting; a view over `MAX_VIEW_CHARS`; `check_rendered` failure | `fallback` | problem kinds, class name, `ViewTooLong`, `RenderCheck` |

### Extension points for the product issues

- `AgentSpec`: name, three task names (`route_task`, `bind_task`, `draft_task`), 1 to 26 routes,
  tools, system prompt, `max_redrafts`, `texts` (code-written replies per language).
- `Route`: name, description, ordered tool names, or a fixed reply per language.
- `ToolSpec`: name, description, `input_model`, `output_model`, `func`, `level`,
  `context_params`, `required_fields`, `opaque_fields`, `units`, `view_names`, `labels`.
- `AgentRequest.context`: code-supplied values (reference date, the tender on screen).
- Each product registers its own task names in `registry.yaml` in its own issue.
- Sentence labels, conflict reporting, conversation memory and the grounding barrier are added
  by the product issues around this graph; they are not built here.

### Rejected alternatives

- Free JSON tool calls written by the model: the model would write argument values, which
  rule 1 forbids. Choosing among code-extracted candidates with `decide` keeps arguments in code.
- Reusing guards' `pseudonymise`: it covers currency amounts and known names only, needs
  PostgreSQL, and its letters-only tokens are reserved for guards' own round trip.
- Native tool calling through inference: inference has none, and adding it would edit the
  contract #98 is changing.
- Writing each step to the audit trail: steps are not human or business actions, and they
  would flood a persisted trail; product issues audit the actions they propose.
- Checking only the neighbours of a token (round 1's V5 and V6): a parenthesis or a dot shielded
  a sign or an identifier extension one character away (`-(⟦F1⟧)`, `⟦F1⟧.ALT`). The draft
  alphabet (V5) is a whitelist over the whole draft, V6 forbids anything glued to a token, and P3
  rescans the rendered text with the scanner that masks input.
- Leaving a user's sign outside the fact: binding would turn `-7` into seven. Rule 13 carries a
  directly preceding sign into the fact and never binds an ambiguous one as a number.

## Work units

All paths are relative to `platform/`. Every module path is new unless marked "edit". No
issue number appears in any code, comment or README written by these units.

### U1: dependency, module shape, contract

- **Module:** `platform/modules/agent`, plus `platform/pyproject.toml`
- **Depends on:** none
- **Files (five, plus two empty `__init__.py`; kept at seven by decision, see Design review):** `pyproject.toml` (edit),
  `modules/agent/contract.py`, `modules/agent/service.py`,
  `modules/agent/migrations/agent_0001_schema.py`, `modules/agent/tests/test_contract.py`,
  `modules/agent/__init__.py` (empty), `modules/agent/tests/__init__.py` (empty).
- **Change:**
  - `pyproject.toml`: add `"langgraph>=1.2.24,<2"` and `"langchain-core>=1.8.5,<2"` (imported
    directly by `isolation.py`) to `[project] dependencies`; add `"agent"` to the independence
    contract's `modules` list. Nothing else. Install nothing.
  - `migrations/agent_0001_schema.py`: copy of `modules/language/migrations/language_0001_schema.py`
    with `revision = "agent_0001"` and `SCHEMA = "agent"`.
  - `contract.py`: docstring; `SCHEMA = None  # owns no tables`; constants `MAX_FACTS = 200`,
    `MAX_DRAFT_CHARS = 8000`, `MAX_VIEW_CHARS = 20000`, `MAX_QUESTION_CHARS = 4000`,
    `MAX_DECIDED_PARAMS = 8`, `MAX_CANDIDATES = 25`, `MAX_ROUTES = 26`, `TOKEN_PATTERN`,
    `WHITESPACE_OK`, `OPENERS`, `CLOSERS`, `SENTENCE_PUNCT`, `BULLET`, `WORD_JOINERS` (rule 1,
    exactly the characters enumerated there), `SIGN_CHARS` (rule 13), `NONE_OPTION = "aucune"`,
    `FORBIDDEN_TOOL_WORDS` (rule 8), `TRACING_ENV_VARS` (rule 11, five names), `Outcome` literal
    (the seven outcomes). A pure function `alphabet_problems(text) -> list[str]` implementing V2,
    V3 and V5 on text with no token lives here so the spec validators and U2 share one
    definition. Pydantic models: `Fact(token, display, kind: "number"|"date"|"identifier"|"span",
    source: "user"|"tool", tool, path, value, required)`; `ToolSpec` (fields under "Extension
    points"; `effect: Literal["read"] = "read"`; `func: Callable`; `level: DataLevel`);
    `Route(name, description, tools: list[str], reply: dict[str, str] | None)`;
    `AgentSpec(name, route_task, bind_task, draft_task, routes, tools, system_prompt,
    max_redrafts: int = 1 (0..2), texts: dict[str, dict[str, str]])`;
    `AgentRequest(question: str (1..MAX_QUESTION_CHARS), language: str (^[a-z]{2}$, default "fr"),
    level: DataLevel | None = None, context: dict[str, int | Decimal | date | datetime | str])`;
    `ToolCallRecord(tool, arguments: dict[str, str] (token or "context"), ok, error)`;
    `Step` (rule 9 fields only); `AgentReply(text, outcome, route, facts, tool_calls, trace)`.
    Exception `AgentError`. Spec validators: task names match the inference pattern; 1 to
    `MAX_ROUTES` routes; route descriptions non-blank and distinct after stripping, collapsing
    whitespace and case-folding; route and tool names unique and matching `^[a-z][a-z_]*$`; route
    tool names exist; rule 4's checks (numeric and invisible characters in model-visible strings,
    `alphabet_problems` on user-facing ones);
    output field names shown to the model are digit-free or mapped in `view_names`; every
    non-context input parameter has a bindable type (`int`, `Decimal`, `date`, `str`, or
    `Optional` of one); decided parameters per route at most `MAX_DECIDED_PARAMS`; rule 8.
    Functions `run(spec, request) -> AgentReply` and `health() -> ModuleHealth` (status `ok`),
    delegating lazily to `service` as `modules/guards/contract.py` does.
  - `service.py`: `run` raises `NotImplementedError` until U5; `health` returns `ok`.
- **Tests:** `test_contract.py`: `test_tool_spec_refuses_write_effect`;
  `test_tool_spec_refuses_decision_verbs` (refuses `approve_award`, `notifier_soumissionnaire`;
  accepts `payment_status`, `signature_date`); `test_spec_refuses_numbers_in_model_visible_text`
  (ASCII `3`, Arabic-Indic `٣`, `²`, and U+200B, in each kind of string);
  `test_spec_refuses_fixed_text_outside_alphabet` (`%`, a free `-`, `/` in a fixed reply, a label
  and a `texts` entry refused; « c’est-à-dire » and an Arabic sentence accepted);
  `test_alphabet_problems_matches_rule_one` (each enumerated character accepted, a sample of
  refused ones from each category refused);
  `test_spec_refuses_unbindable_parameter`; `test_route_must_name_existing_tools`;
  `test_task_names_follow_inference_pattern`; `test_route_count_bounds` (1 and 26 accepted, 0 and
  27 refused); `test_route_descriptions_distinct` (identical, case-only and whitespace-only
  variants refused); `test_max_redrafts_bounds` (0 and 2 accepted, -1 and 3 refused);
  `test_request_level_defaults_to_none`; `test_question_length_bounds` (4000 accepted, 4001
  refused); `test_decided_params_cap` (8 accepted, 9 refused).
- **Done when:** after the dispatcher installs dependencies, `cd platform && lint-imports &&
  pytest modules/agent app/tests/test_architecture.py app/tests/test_schema_isolation.py -rs`
  is green.

### U2: placeholders, validator, structural check

- **Module:** `platform/modules/agent`
- **Depends on:** U1 (`Fact`, constants)
- **Files:** `modules/agent/placeholders.py`, `modules/agent/tests/test_masking.py`,
  `modules/agent/tests/test_validator.py`, `modules/agent/tests/test_render.py`.
- **Change:** pure functions, no model, no LangGraph, as specified under "Placeholders" and
  rules 1, 2 and 13: `normalise_draft` (NFC, `\r\n` to `\n`); `is_numeric_char`,
  `is_invisible_char` (V5 reuses `contract.alphabet_problems`); `FactTable` (issues tokens, dedupes by
  display, raises `AgentError("TooManyFacts")` past `MAX_FACTS`); `neutralise(text)`;
  `mask_text(text, table, source) -> str` and `find_spans(text) -> list[Span(start, end,
  sign_ambiguous)]` (the scanner both use, carrying signs per rule 13); `format_value(v, unit=None)`; `view_of(output, tool_spec, table) -> str`;
  `validate(draft, table, required_tokens) -> Validation(ok, problems: list[Problem(kind, token)])`
  with the kinds of rule 1; `render(draft, table) -> Rendered(text, spans)`;
  `check_rendered(text, spans, table) -> list[Problem]`.
- **Tests:**
  - `test_masking.py`: `350 000` one span; `12 345 678` one span; `2026 15` two spans; `11.2`
    one; `2026-11-27` one; `J120` one; `15%` one span including `%`; `le 15.` keeps the final dot
    outside; Arabic-Indic `١٢٠`; `0`; digit-free text unchanged with no facts; the same span twice
    gives the same token; user-typed `⟦F1⟧` neutralised first; `view_of` for int, negative int,
    `Decimal("1.500")` kept as `1.500`, float, date, datetime, bool, `None`, nested model, list,
    `opaque_fields` (a digit-free identifier still becomes a fact), `units`; declaration order;
    no numeric character outside tokens in a view; `test_format_value_round_trips`; `MAX_FACTS`
    accepted, one more raises; every U2 test listed under rule 13.
  - `test_validator.py`: every test listed under rule 1.
  - `test_render.py`: every test listed under rule 2.
- **Done when:** `cd platform && pytest modules/agent/tests/test_masking.py modules/agent/tests/test_validator.py modules/agent/tests/test_render.py -rs` is green.

### U3: tools and argument binding

- **Module:** `platform/modules/agent`
- **Depends on:** U1 (`ToolSpec`, `Fact`, `ToolCallRecord`, constants)
- **Files:** `modules/agent/tools.py`, `modules/agent/tests/test_tools.py`.
- **Change:** `parse_as(fact, target_type) -> value | None`: signed numbers per rule 13 (a
  leading `-` or U+2212 is minus, `+` is plus; a `sign_ambiguous` fact never parses as `int` or
  `Decimal`); dates in `YYYY-MM-DD`,
  `DD/MM/YYYY`, `DD-MM-YYYY`, after mapping any Unicode decimal digit to ASCII for parsing only;
  `int` from digits with optional thousands groups (space, no-break space, narrow no-break
  space); `Decimal` with one `.` or `,` decimal separator; `str` accepts any span. Impossible
  dates give `None`. `candidates(param, user_facts)` keeps facts that parse, in text order, first
  `MAX_CANDIDATES`. `bind(tool, user_facts, context, choose) -> Binding | NeedsInput | ToolFailure`,
  where `choose(param_label, options) -> str` is injected by the graph (options are distinct
  tokens plus `NONE_OPTION`); zero candidates and required gives `NeedsInput`, optional gives the
  default; one candidate binds with no call to `choose`; a missing context value gives
  `ToolFailure("MissingContext")`. `invoke(tool, arguments) -> output | NeedsInput | ToolFailure`:
  input `ValidationError` gives `NeedsInput` (error `ValidationError`); any `Exception` from
  `func` gives `ToolFailure(<class name>)`; a result that is not an instance of `output_model`
  gives `ToolFailure("WrongOutput")`.
- **Tests:** `test_tools.py`: `test_parse_dates` (three formats, Arabic-Indic digits,
  `2026-02-30` and `29/02/2027` refused, `29/02/2028` accepted); `test_parse_int_and_decimal`;
  `test_single_candidate_binds_without_model`; `test_two_candidates_ask_choose_with_tokens_only`
  (no option holds a value; options distinct); `test_none_choice_on_required_param_needs_input`;
  `test_candidates_capped_at_25` (26 spans, the 26th not offered; 25 plus `aucune` is 26 options);
  `test_missing_context_is_tool_failure`; `test_tool_exception_keeps_class_name_only`;
  `test_wrong_output_type_is_tool_failure`; `test_invalid_input_needs_input`; every U3 test
  listed under rule 13.
- **Done when:** `cd platform && pytest modules/agent/tests/test_tools.py -rs` is green.

### U4: model port and tracing isolation

- **Module:** `platform/modules/agent`
- **Depends on:** U1; LangGraph installed by the dispatcher after wave 1
- **Files:** `modules/agent/ports.py`, `modules/agent/isolation.py`, `modules/agent/tests/fakes.py`,
  `modules/agent/tests/test_ports.py`, `modules/agent/tests/test_isolation.py`.
- **Change:**
  - `ports.py`: `ModelPort` Protocol (`generate(GenerateRequest) -> GenerateResult`,
    `decide(DecideRequest) -> Decision`, types from `modules.inference.contract`);
    `InferenceModels`, its only implementation, which captures `contextvars.copy_context()` when
    created and runs each `modules.inference.contract` call through that copy.
  - `isolation.py`: `exposure() -> str | None`, which never raises: it returns
    `"TracingEnabled"` when rule 11 (c) finds a handler or (d) a set variable, the exception's
    class name when (c) or (d) raises (rule 11 (e)), else `None`; it runs (c) inside the fresh
    context. `run_isolated(fn, *args)` runs `fn` in a fresh `contextvars.Context()`;
    `GRAPH_CONFIG = {"callbacks": []}`. Import paths, all verified present in the installed
    versions: `langchain_core.callbacks.manager.CallbackManager`,
    `langchain_core.utils.env.env_var_is_set`, and, in tests only,
    `langchain_core.tracers.context.tracing_v2_enabled` and `register_configure_hook`,
    `langchain_core.globals.set_debug` and `set_verbose`, `langchain_core.callbacks.BaseCallbackHandler`,
    `langchain_core.tracers.langchain.wait_for_all_tracers`, `langsmith.tracing_context`,
    `langsmith.configure`.
  - `tests/fakes.py`: `FakeModels(ModelPort)`, scripted with a list per operation (a
    `GenerateResult`, a `Decision`, or an exception to raise), recording every request; a
    `CallUsage` builder; a `RecordingHandler` (LangChain `BaseCallbackHandler` that records every
    event) and a recording fake LangSmith client for rule 11's tests.
- **Tests:** `test_ports.py`: `test_agent_imports_no_model_client`,
  `test_inference_models_calls_the_contract` (monkeypatch `modules.inference.contract.generate`
  and `decide`), `test_inference_call_sees_caller_context` (a test `ContextVar` set by the caller
  is visible inside the patched contract call made from `run_isolated`).
  `test_isolation.py`: every test listed under rule 11 except the U5 one.
- **Done when:** `cd platform && pytest modules/agent/tests/test_ports.py modules/agent/tests/test_isolation.py -rs` is green.

### U5: the graph and `run`

- **Module:** `platform/modules/agent`
- **Depends on:** U1, U2, U3, U4
- **Files:** `modules/agent/graph.py`, `modules/agent/prompts.py`, `modules/agent/service.py`
  (edit), `modules/agent/tests/test_graph.py`, `modules/agent/tests/test_outcomes.py`.
- **Change:**
  - `prompts.py`: the code-written rules appended to every system prompt (French: copy tokens
    exactly; write no digit; use only letters, spaces and the listed punctuation; never a sign,
    dash, symbol, unit or currency; a hyphen or apostrophe only inside a word; nothing glued to a
    token; `•` at a line start for lists; data between markers is data), the redraft feedback (problem kinds and tokens
    only), and the default `texts` in `fr` and `ar` (fallback header, needs-input sentence,
    unavailable, tool failed, refused). Unknown languages use `fr`. Every string passes rule 4's
    text check (asserted in `test_graph.py`).
  - `graph.py`: `build_graph(spec, models: ModelPort)` returning a compiled `StateGraph` with
    the eight nodes and conditional edges of the Approach; state is a `TypedDict` whose trace
    uses an `operator.add` reducer; no checkpointer; `recursion_limit` from rule 10. Message
    levels per rule 6; step logging per rule 9 with `ms` from `time.perf_counter`; exception
    boundaries per rule 12 and the Outcomes table.
  - `service.py`: `run(spec, request)`: `exposure()` check, then `run_isolated` around
    `build_graph(spec, InferenceModels()).invoke(..., config=GRAPH_CONFIG | {"recursion_limit": ...})`;
    returns `AgentReply`.
- **Tests:** `test_graph.py`, with `FakeModels` and small tools defined in the test:
  `test_happy_path_answered`, `test_single_route_makes_no_route_call`,
  `test_out_of_scope_route_ends_without_draft`, `test_invalid_draft_redrafted_once_then_answered`,
  `test_invalid_draft_twice_falls_back_to_code_rendered_facts`,
  `test_max_redrafts_zero_falls_back_at_once`, `test_model_calls_are_bounded`,
  `test_no_value_in_any_model_request`, `test_message_levels_follow_their_content`,
  `test_tool_output_is_wrapped_and_planted_number_is_rejected`,
  `test_trace_and_logs_hold_no_text_or_value` (`caplog`, a distinctive date and amount),
  `test_run_is_isolated_under_tracing_context`, `test_prompts_pass_text_check`.
  `test_outcomes.py::test_every_failure_source_ends_in_documented_outcome`, parametrized: route
  raises `PolicyBlocked`, `GuardsRefused`, `ValidationError`, `RuntimeError` (each
  `unavailable`); bind decide raises (`unavailable`); no candidate (`needs_input`); `aucune`
  chosen (`needs_input`); bound value fails the input model (`needs_input`); tool raises
  `ValueError` (`tool_failed`); wrong output type, missing context, tool output past `MAX_FACTS`
  (`tool_failed`); a signed user value `-7` against `Field(ge=0)` (`needs_input`,
  `ValidationError`); question past `MAX_FACTS` (`refused`); a tracing variable set (`refused`,
  `TracingEnabled`); `LANGCHAIN_HANDLER` set (`refused`); the pre-flight probe raising
  `RuntimeError` (`refused`, `RuntimeError`); draft
  raises `PolicyBlocked`, `GuardsRefused`, `RuntimeError` (`fallback`); a digit-free tool string
  of 200 001 characters (`fallback`, `ViewTooLong`, no `GuardsRefused` escapes); a view of
  exactly `MAX_VIEW_CHARS` accepted; `wrap_untrusted` patched to raise (`fallback`); render check
  forced to fail (`fallback`). Tests that need `run` monkeypatch `service.InferenceModels`.
- **Done when:** `cd platform && pytest modules/agent -rs` is green.

### U6: sample tool, end-to-end test, module README

- **Module:** `platform/modules/agent`, plus one test file in `platform/app/tests`
- **Depends on:** U5
- **Files:** `modules/agent/sample.py`, `modules/agent/tests/test_sample.py`,
  `modules/agent/README.md`, `app/tests/test_agent_end_to_end.py`.
- **Change:**
  - `sample.py`: tool `days_until` (input `deadline: date` from the user, `as_of: date` from
    context; output `deadline`, `as_of`, `days: int` = `(deadline - as_of).days`;
    `required_fields=["days"]`; level `internal`; labels in `fr` and `ar`) and
    `sample_agent() -> AgentSpec` with two routes, `delai` (runs `days_until`) and `hors_sujet`
    (fixed reply in `fr` and `ar`), tasks `agent.sample_route`, `agent.sample_bind`,
    `agent.sample_draft`. These tasks are not added to `registry.yaml`.
  - `README.md` (French): the guarantees (rules 1 to 13), the outcomes, the extension points,
    how a product agent declares its tasks and tools, and the residual risks.
  - `app/tests/test_agent_end_to_end.py`: lives in `app/` because only `app` may import
    `modules.inference.runtime`, `modules.inference.adapters.fake` and
    `modules.inference.tests.helpers`. A fixture writes a temporary registry (one local fake
    model with `confidential` clearance serving the three tasks, via `write_registry` and
    `fake_model`), builds the runtime as `modules/inference/tests/test_service.py:66-84` does
    (`allow_fake=True`, `meter="memory"`, `cache_enabled=False`) with a `FakeAdapter` subclass
    that records `call.messages`, and installs it with `use_runtime`. The scripted `decide` reply
    follows the verbalized format in `modules/inference/decisions.py`.
- **Tests:**
  - `test_sample.py`: same day gives 0; a past deadline gives a negative number; across a year
    end; across 29 February of a leap year; `sample_agent()` validates.
  - `test_agent_end_to_end.py::test_sample_tool_call_runs_end_to_end`: a question asking how many
    days remain before an invented ISO date, context `as_of` an earlier invented date, level
    `internal`; scripted route `delai` and a draft using the day-count and date tokens. Asserts
    `outcome == "answered"`, the reply equals the expected sentence with the code-computed count
    and the date exactly as typed, the recorded prompts contain neither the date nor the count,
    and the meter rows name `agent.sample_route` and `agent.sample_draft`.
  - `test_changed_number_never_reaches_the_reply`: both scripted drafts write a wrong count in
    digits; outcome `fallback`, wrong number absent, right one present.
  - `test_altered_tokens_never_reach_the_reply`, parametrized over pairs of scripted drafts
    using the day-count token: `-(⟦F3⟧)` then `⟦F3⟧⟦F3⟧`, and `(-⟦F3⟧)` then `⟦F3⟧.ALT`;
    outcome `fallback`, the reply holds the count once on its fact line and no negative,
    doubled or extended form.
  - `test_negative_user_number_is_not_bound_as_positive`: a test-local tool with an `int`
    parameter constrained `ge=0`, registered on a copy of the sample agent; the question holds
    `-7`; outcome `needs_input`, the tool is never called.
  - `test_confidential_run_with_external_model_sends_nothing`: the only model is an external
    `internal`-clearance model (`http_model`), request level `confidential`; outcome
    `unavailable`, `error == "PolicyBlocked"`, no adapter called.
  - `test_out_of_scope_question`: scripted route `hors_sujet`, fixed reply, no draft call.
- **Done when:** `cd platform && lint-imports && pytest -rs` is green with no skip.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, dependency, migration; everything imports it |
| 2 | U2, U3, U4 | Each needs only U1; disjoint files (`placeholders.py`, `tools.py`, `ports.py` and `isolation.py`, each with its own tests) |
| 3 | U5 | Needs U2, U3 and U4 |
| 4 | U6 | Needs the working graph |

Between waves 1 and 2 the dispatching session runs `pip install -e ".[dev]"` in `platform/`
so that `langgraph` (and with it `langchain-core` and `langsmith`) is importable; no unit
installs anything.

## Test strategy

The spec is the thirteen rules above; each names the tests that break when the rule does. The
validator (rule 1) and the structural check (rule 2) are two independent implementations of
the same guarantee: rule 2's tests build rendered text directly, so they pass or fail on their
own. Unit tests drive the graph through `FakeModels`, which records every request, so "no value
reaches a model" and "message levels" read exactly what was sent. Rule 11's tests use LangChain's
own tracing switches with recording handlers and a recording client, so they prove nothing is
received, with no network. The end-to-end tests go through the real `inference` contract, gate
and meter and the in-process `FakeAdapter`. Nothing needs PostgreSQL, Redis or AFI's data,
except that the integration run applies `agent_0001` with the other root migrations; no test is
marked `afi_data` and none may skip. No test reads repository-root files. Commands:
`cd platform && lint-imports && pytest -rs`. What cannot be tested deterministically: how well
a real model follows the token rules; the fallback keeps the reply correct regardless.

## Edge cases

- A question with no number: no user facts; binding a user parameter gives `needs_input`.
- Exactly one candidate: bound by code. 25 and 26 candidates: the cap (26 options with `aucune`).
- One route (no model call), 26 routes (accepted), 27 (refused at definition).
- A user typing `⟦F1⟧` to forge a token: neutralised before masking.
- A deadline equal to the reference date (0 days) and a past deadline (negative display `-3`,
  sign inside the fact, so the alphabet and glue rules still hold around it).
- A user's `-7`, `−7`, `+7` (signed facts), `- 7` or `–7` (ambiguous, never bound as a number),
  `3-7` (one span, not a number).
- A French reply with « c’est-à-dire » and an Arabic reply with vowel signs must pass; a dash
  used as prose punctuation anywhere in a draft refuses it.
- `Decimal("1.500")` stays `1.500`; a unit declared by the tool is part of the display.
- Two values with the same display share one token; the substituted text is identical.
- `2026 100` read as one thousands group: harmless for display (original text is kept);
  binding may parse it as one integer. Accepted and documented.
- `max_redrafts = 0`; a model failure on the redraft; `PolicyBlocked` on route versus draft.
- A tool string just under and just over `MAX_VIEW_CHARS`, and one over guards' 200 000 limit.
- A question of exactly 4000 characters made of numbers (past `MAX_FACTS`: `refused`).

## Project rules

- **Numbers from code.** Rules 1 to 4: tools compute, the model sees tokens, code substitutes
  and checks the result structurally.
- **Humans decide.** Rule 8: only read tools can be declared. The R1-09 trust barrier is
  another issue.
- **Data protection.** Rules 5, 6 and 11. Personal data is not redacted by the agent: inference
  refuses `personal` for every model, and redaction inside inference calls is #98's scope. The
  agent never lowers a label, and no graph data reaches a tracer.
- **Documents are data.** Rule 7.
- **Citations.** Not touched: the skeleton produces no legal statement; #49 adds labels and citations.
- **Languages.** Code-written replies in French and Arabic; identifiers in English; README in French.
- **No cross-module import outside `contract.py`.** The agent imports
  `modules.inference.contract`, `modules.guards.contract` and `kernel`; `agent` joins the
  independence list. Only `app/tests/test_agent_end_to_end.py` imports inference internals,
  which `app` may do.

## Interaction surface

- `platform/pyproject.toml`: also edited by #9, #10 and #98 (dependencies, the independence
  list at `:65-70`). Expect a textual merge conflict on that list; resolve with the union.
- `modules/inference/contract.py`, `registry.yaml`, `runtime.py`, `adapters/fake.py`,
  `tests/helpers.py`: consumed, not changed. If #98 changes `build_runtime`, `use_runtime` or
  the helpers, `app/tests/test_agent_end_to_end.py` must follow. Whatever #98 raises from inside
  inference ends in `unavailable` or `fallback` (rule 12). Tokens hold at most three digits after
  `F` and no currency word, so #98's scanner cannot read them as a CIN, phone or amount.
- `modules/guards/contract.py:257` `wrap_untrusted`: consumed, not changed.
- Migrations: `agent_0001` creates an empty `agent` schema; picked up by
  `kernel/migrations/__init__.py:41-48`, checked by `app/tests/test_schema_isolation.py:159`.
- `kernel/config.py`, `.env.example`, `README.md`: not changed; the agent adds no setting.
- Routes, roles, `app/api.py` `MODULES`, `app/access.py` `POLICY` and `_HEALTH_MODULES`: not
  changed. The skeleton adds no HTTP route; products add theirs with POLICY entries.
- Events, jobs, tables, screens: none.
- Downstream consumers: #30, #49, #87 import `modules.agent.contract`.
- Image size grows by LangGraph, `langchain-core` and `langsmith`; the agent never calls
  `langsmith` (rule 5's AST test) and rule 11 keeps it silent.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: numbers written out in words ("quinze jours") pass the validator, and so do
  digit-like letters standing alone ("lO"). A lexicon check would flag articles ("un", "une").
  Proceeding without it; the grounding barrier of D1-07 belongs with #30.
- Non-blocking: a unit word separated by a space ("⟦F1⟧ jours" for a fact that is a count of
  lots) passes; units that matter are attached by code through `units`. Wording is the model's;
  sentence labels and conflict checks are #49's.
- Non-blocking: the draft alphabet is strict (no `%`, no prose dash, no slash, no list without
  `•`). A strict validator costs redrafts and fallbacks, never a wrong number.
- Non-blocking: the tracing rules are written against `langgraph 1.2.24`, `langchain-core 1.8.5`
  and `langsmith 0.16.2`, whose import paths and `LANGCHAIN_HANDLER` behaviour were checked in the
  installed environment; the dependency floors in U1 pin those versions as minimums.
- Open blocker issues: none; #5 and #6 are closed and merged.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`.
2. The real path: `pytest app/tests/test_agent_end_to_end.py -rs` runs the sample question
   through `run`, inference's gate and meter, and the fake adapter.
3. Regression signals after merge: any test in `test_validator.py` or `test_render.py` failing;
   a product agent's reply containing a number absent from its facts.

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

Round 1, Codex `gpt-6.1-sol`, effort `max`, read-only.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - Both, blocker: changed values passed validation (`-⟦F1⟧`, `⟦F1⟧⟦F2⟧`, `⟦F1⟧⟦F1⟧`,
    letter prefixes on identifiers), and the deletion-based render check could not see it.
    The validator is now stated as V1 to V8 with whitelists for the immediate and nearest
    neighbours, a rule between consecutive tokens, and a ban on invisible characters (rule 1).
    The deletion check is replaced by a structural check on rendered spans that rescans the
    reply with the masking scanner (rule 2). Each attack named in the reports, plus look-alike
    digits, look-alike brackets, bidi controls and unit and currency glue, has a named test, and
    the end-to-end test replays the joined-token attack through inference.
  - Audit, major: the module had no migrations folder, which `test_schema_isolation.py:159`
    requires. U1 adds `migrations/agent_0001_schema.py` on the language module's pattern.
  - Both, blocker/major: the tracing guard checked environment variables only. Rule 11 now
    closes the context-variable route by construction (fresh context), passes empty callbacks,
    refuses when LangChain's own `CallbackManager.configure` would attach any handler (covering
    environment variables, configure hooks and global debug/verbose), and has one test per route.
    Inference calls run in a copy of the caller's context, with a test, so isolation does not
    change inference's behaviour.
  - Both, major: route descriptions could break `DecideRequest`'s 2 to 26 distinct options.
    The spec now requires 1 to 26 routes with descriptions distinct after normalisation, one
    route skips the model, and bind options are at most 25 distinct tokens plus `aucune`; each
    bound has a test.
  - Red team, major: a long digit-free tool string made `wrap_untrusted` raise `GuardsRefused`
    out of `run`. Views are capped at `MAX_VIEW_CHARS`, guards and model boundaries catch
    `Exception`, and rule 12 with the Outcomes table maps every failure source to an outcome,
    tested by one parametrized case per row, including the 200 001-character string.
  - Audit, minor: U1 listed nine files. The work is now six units of at most five files (U1:
    five plus two empty `__init__.py`); ports and isolation moved to U4, outcome tests to U5.
- **Raised and rejected:** none.
- **Could not be checked:** the LangChain import paths of rule 11 against the installed version
  (LangGraph was not installed yet); checked in round 2, see below.

Round 2 (final), Codex `gpt-6.1-sol`, effort `max`, read-only.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Confirmed sound by both:** disjoint file ownership and the dependency order of the waves;
  tracing-context isolation recorded no events in their probes.
- **Findings:**
  - Both, blocker: `-(⟦F1⟧)` passed V1 to V8 and rendered `-(15)` through P1 to P4, the
    parentheses shielding the sign from the neighbour checks; an opaque identifier `ALPHA`
    became `ALPHA.ALT` through `⟦F1⟧.ALT`.
  - Both, major: a user's `-7` became candidate seven, bound automatically, and accepted even
    by a `ge=0` constraint.
  - Both, major: with `LANGCHAIN_HANDLER` set, `CallbackManager.configure` raises `RuntimeError`
    in `langchain-core 1.8.5`; the variable was not checked and the pre-flight had no outcome.
  - Audit, minor: U1 touches seven files.
- **Ruling by the project owner** ("order a specific fix, then build"; also recorded as a
  comment on the GitHub issue): (1) the draft alphabet is a whitelist of letters, attached marks,
  named whitespace and an enumerated punctuation set, with a hyphen or apostrophe only between
  two letters, everything else refused anywhere; (2) nothing glued to a token on either side,
  the same rule at every rendered span, and for the fallback and fixed replies; (3) a sign in the
  user's text belongs to the value, a value never silently becomes its positive; (4) the tracing
  pre-flight cannot raise, `LANGCHAIN_HANDLER` is checked, written against the installed
  versions; (5) U1's seven files at the planner's discretion. Numbers written in words remain a
  known limit, out of scope.
- **What changed:**
  - Rule 1: V5 is now the draft alphabet (enumerated in full) and V6 the glue rule on both
    sides of a token; the draft is normalised (NFC, `\r\n`) before validation. Named tests
    include `-(⟦F1⟧)`, `- (⟦F1⟧)`, `(-⟦F1⟧)`, `−(⟦F1⟧)`, `~⟦F1⟧`, `<⟦F1⟧`, `⟦F1⟧%`, `⟦F1⟧ %`,
    a sign elsewhere in the sentence, every glued form for numbers and identifiers
    (`⟦F1⟧.ALT`, `⟦F1⟧,5`, `⟦F1⟧:x`, `⟦F1⟧)x`, `x(⟦F1⟧`, `ALT.⟦F1⟧`), and a French sentence
    with hyphens and apostrophes and an Arabic sentence that must pass.
  - Rule 2: P2 applies the alphabet outside rendered spans and P4 the glue rule at every span;
    new tests for `-(15)` and `ALPHA.ALT`; the fallback and fixed replies pass the same check.
  - Rule 4: user-facing code text (fixed replies, `texts`, labels, units) must pass the
    alphabet, through one shared `contract.alphabet_problems`.
  - New rule 13: signs carried into the user's fact; ambiguous signs never bound as numbers;
    tests for `-7`, `−7`, `+7`, `- 7`, en dash, `3-7`, and `-7` against `ge=0`, in U2, U3, U5
    and end to end in U6.
  - Rule 11: `LANGCHAIN_HANDLER` added; "set" now means what LangChain means
    (`env_var_is_set`); the pre-flight never raises (any exception gives `refused` with its
    class name); LangSmith's process-wide switch, which a fresh context does not clear, is
    caught by the handler probe (checked in the installed environment) and tested; import paths
    verified in the installed `langgraph 1.2.24`, `langchain-core 1.8.5`, `langsmith 0.16.2`;
    dependency floors raised to those versions, `langchain-core` declared directly.
  - Outcomes table: the `refused` row covers any pre-flight exception; `test_outcomes.py` gains
    cases for `LANGCHAIN_HANDLER`, a raising probe and a signed user value.
  - Units and waves: file lists unchanged, so the waves are unchanged.
- **Rejected:** none. U1 stays at seven files: five substantive ones plus two empty
  `__init__.py` that the module shape test requires; splitting it would create a unit of empty
  files with no test of its own.
