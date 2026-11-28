# Rassed: Director General briefing agent ("what is at risk?")

- **Issue:** #87 (kata `5c9b`)
- **Status:** Draft, revised after audit rounds 1 and 2 (final)
- **Kind / product:** features · rassed
- **Modules touched:** new `platform/modules/proc_assistant`; append-only edits to `platform/pyproject.toml`,
  `platform/modules/inference/registry.yaml`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `README.md`
- **Plan item:** `docs/PLAN.md:155` (R1-08 Agent); merged plan "Should, day 2", demo 0:30
- **Base:** `origin/main` (planned at `6375b15`; the dispatcher rebases onto `2cc12d5` or later before the build);
  branch `issue-87-dg-briefing-agent`
- **Date:** 2026-11-28

## Context

The Director General asks short questions ("chnowa el marchés elli fi khatar?", "quels marchés sont à risque ?")
and needs a short answer in French, Arabic or Tunisian that lists the at-risk tenders with their risk and the
step that blocks them. Every figure must come from code: the offer-expiry risk from `proc_or`, the deadlines and
alerts from `proc_contracts`. The LLM only writes the words around those figures. If the LLM writes a quantity
that no tool returned, or cannot be reached, the DG still gets a correct answer built by code.

The agent skeleton (`platform/modules/agent`, merged on `main`) already guarantees that no digit reaches a model
and that the digits of a tool value cannot change in the reply. It leaves three gaps to product agents (issue
comment of the skeleton author; `platform/modules/agent/README.md:124`): a number written out in words, a
unit-like word placed after a value, and a single word placed between two values. This issue closes those gaps
for its own replies with a grounding check, adds read-only tools over `proc_contracts` and `proc_or`, and lets
a person ask for a reminder draft on a named alert, which waits in the trust gate as « projet à valider ».

The scope ruling on the issue (last comment) and the decision-maker's rulings on audit round 1 (recorded under
"Design review") are binding: skeleton unchanged; read-only tools; own grounding check, where over-rejection is
preferred to a miss because a rejected reply costs only the code-built answer; reminder by code outside the
graph, only on an explicit request naming the alert; confidential data level (local model only, code answer when
none); French, Arabic and Tunisian through `language`; one contract function and one API route; task names
registered with model ids `to_confirm`. No screen, no voice. The repository is public: tests invent their tenders.

## Current state

Agent skeleton (`platform/modules/agent`):

- `platform/modules/agent/contract.py:459` `run(spec, request) -> AgentReply`; a product agent imports
  `modules.agent.contract` only (`README.md:5-6`).
- `contract.py:450` `AgentReply` exposes `text`, `outcome`, `route`, `facts`, `tool_calls`, `trace` only. It does
  **not** expose the tokenised draft, the fact spans in the text, the fallback lines or the language.
- `contract.py:187` `Fact`: `token`, `display` (unit already inside), `kind` in `number | date | identifier |
  span`, `source` in `user | tool`, `tool`, `path` (dotted, no list index), `value`, `required`,
  `sign_ambiguous`. Duplicate displays share one token; the first emission fixes `source`, `tool` and `path`.
- `contract.py:38` `WHITESPACE_OK = {" ", "\n", U+00A0, U+202F}`: the skeleton accepts no-break and narrow
  no-break spaces in a draft, so they can sit between a value and a word.
- `contract.py:253` `ToolSpec`: `effect` accepts only `"read"`; names containing a word of
  `FORBIDDEN_TOOL_WORDS` (`contract.py:51-53`) are refused; `opaque_fields` must be `str` leaves and become one
  `identifier` token each (the model never sees the text); `labels[path][lang]`; input parameters are `int`,
  `Decimal`, `date`, `str` or `Optional` of one; context values come from `AgentRequest.context`.
- `platform/modules/agent/tools.py:147-159` `invoke`: validates the arguments with `input_model`, then calls
  `tool.func(**{name: getattr(validated, name) for name in tool.input_model.model_fields})`, i.e. **expanded
  keyword arguments**, one per input field (as `platform/modules/agent/sample.py:25` `days_until(deadline,
  as_of)` shows); any exception becomes `ToolFailure(<class name>)`, outcome `tool_failed`.
- `contract.py:423` `AgentRequest`: `question` (1..4000 chars), `language` matching `LANGUAGE_PATTERN =
  r"^[a-z]{2}$"` (`contract.py:48`), so `aeb` is **not** accepted; `level` (None means confidential);
  `context`.
- `contract.py:28` `MAX_FACTS = 200`. A non-opaque `str` output field goes to the model as text, with digit runs
  replaced by `span` tokens; a `bool` goes as the words `oui`/`non`.
- `platform/modules/agent/graph.py:155`: with one route the code picks it, no model call. `graph.py:170-173`: a
  route model failure ends in outcome `unavailable` with no tool call. `graph.py:274-278`: any exception in the
  draft call (including the inference gate's `PolicyBlocked`) goes to the code-built `fallback`.
- There is no hook in `AgentSpec` or `run` for an extra validator, post-check or custom fallback: the grounding
  check must wrap `run`.

Tools to wrap (all synchronous, no session argument, date from `get_settings().today()`):

- `platform/modules/proc_or/contract.py:354` `open_lot_risks(settings=None) -> (list[LotRisk], RunInfo)` over
  `OPEN_STATUSES` (`:17`). `LotRisk` (`:102`): `lot_id`, `n`, `lot`, `status`, `j120`, `days_left`, `risk`
  (0..1 or None), `simulated: bool` (`:110`), `label`, `current_step` (`:112`), `flags`, computed `risk_display`
  (`:121`, e.g. "37 % (simulé)", "> 99 % (simulé)", "100 % (constaté)", "—"; `proc_or/display.py:9`).
- `platform/modules/proc_or/risk.py:80-89` `lot_risk`: `risk=None` only for a lot that is not open; an open lot
  with a past J120 gets `risk=1.0` and flag `expired`; an open lot without opening or J120 goes on to
  `simulate_lot`, which raises `TypeError` (audit probe), so **one incomplete lot makes `open_lot_risks` raise
  for the whole portfolio**.
- `platform/modules/proc_contracts/adapters/json_files.py:18`: a missing `tenders_2026.json` raises
  `FileNotFoundError` from every reader.
- `proc_or/contract.py:349` `tender_risk(n) -> TenderRisk | None`; `TenderRisk.critical_paths` holds
  `CriticalPathResult` (`:87`) with `remaining_bottleneck_step` (`:97`). This is the only "blocking step" source;
  `open_lot_risks` does not return it.
- `proc_or/contract.py:327` `save_tender(n, threshold=0.5)`, `:334` `save_all(threshold=0.5)` returning
  `SaveResult` (`:300`). `Lever = Literal["sign_within", "report_by", "commission_session", "board_session"]`
  (`:276`); `SaveAction` (`:281-285`): `lever`, `on: date | None` (for `report_by`, `commission_session`,
  `board_session`), `days: int | None` (for `sign_within`), French `description`. `proc_or/save.py:70-76`
  `make_action` sets `days` for `sign_within` only and `on` for the three other levers.
- `proc_or/contract.py:359` `schedule(ScheduleRequest)` returning `ScheduleResult` (`:182`) with `Assignment`
  (`:159`); `weight_kdt` (`:170`) and `expired_weight_kdt` (`:186`) derive from amounts and estimates.
- `proc_or/contract.py:364` `what_if(WhatIfRequest)`; lever `ORSettingsChanges.evaluation_max_days`
  (`:59`); result `WhatIfResult` (`:221`) with `LotDelta` (`:200`, `old_display`, `new_display`).
- `platform/modules/proc_contracts/contract.py:113` `list_tenders(...)`; `TenderLot` (`:28`) carries
  confidential `awardee` (`:53`) and `amount_tnd` (`:54`). `:284` `list_alerts(as_of=None, ...) -> list[Alert]`
  (`:266`, computed, no id). `:369` `list_stored_alerts(...) -> list[StoredAlert]` (`:304`, `id: int | None`,
  `alert_key = "<lot_id>:<milestone>"`); returns `[]` on the JSON store.
- `platform/modules/proc_drafts/contract.py:154` `reminder_from_alert(alert_id: int, *, created_by) -> Draft`;
  raises `DraftNotFound` / `DraftRejected`; one pending draft per target (`create_draft`, `:109`); `Draft`
  (`:65`) status `pending | validated | discarded`, `label = DRAFT_LABEL = "projet à valider"` (`:22`);
  `EDITOR_ROLES` (`:33`). Nothing in it sends.
- `platform/modules/language/contract.py:106` `detect(text, *, level, use_model) -> Detection`; `:21`
  `LanguageCode` has `fr`, `ar`, `aeb` (Tunisian; Arabizi is `aeb` + script `Latn`), and others; `:124`
  `arabizi_to_arabic(text, *, level, refine=False)` is rule-based unless `refine=True`.

Inference, identity and app:

- `platform/modules/inference/registry.yaml:19-25` `ollama.chat`: provider `ollama`, clearance
  `confidential` ("granted only for a local destination"), operations `[generate, stream, decide]`,
  `to_confirm: true`. `inference/contract.py:46` `LOCAL_PROVIDERS = {"ollama", "fake"}`; `:49`
  `TASK_NAME_PATTERN`. Tasks are one flow-mapping line each (`registry.yaml:34-41`).
- `platform/modules/inference/tests/test_registry.py:14` pins the model list exactly (do not add a model); tasks
  are a superset check; every chain model must be `to_confirm`.
- `platform/modules/identity/contract.py:41-45` `User`: `id`, `display_name`, `email`, `roles: list[Role]`
  (at least one). There is no singular `role`; an account may hold several roles.
- `platform/app/api.py:25` `MODULES` (health routes), `api.py:48-50` router tuple; `app/access.py:17`
  `READ_TENDERS` (includes `director_general`), `:22` `DRAFT_EDITORS`, `:28` `_HEALTH_MODULES`, `:65`
  `("POST", "/drafts/reminders"): DRAFT_EDITORS`; `app/tests/test_access.py:16` `BUSINESS_ROUTES`, `:169`
  `_HEALTH`, `:221` the pinned count `17 + 2 + 2 + 1 + 6 + 2 + 6 + 1 + 2 + 7 + 5 + 2`.
- `platform/app/tests/test_api.py:29`: `GET /health` must report `ok` for every module in `MODULES`, so a new
  module's health must not depend on anything a later wave adds.
- `platform/pyproject.toml:65-75` independence contract lists every module by hand, ending
  `"modules.proc_execution", "modules.agent",` (`:73`).
- `platform/modules/agent/migrations/agent_0001_schema.py`: schema-only root migration (no `__init__.py` in the
  folder); migrations are auto-discovered and `kernel/tests/test_migrations_all.py:33` builds its expectation
  from the owner list. `app/tests/test_architecture.py` and `app/tests/test_schema_isolation.py` check the
  module shape and the single root migration.
- `platform/app/tests/test_agent_end_to_end.py:14-77`: the harness (temporary registry through
  `modules.inference.tests.helpers.write_registry`, `fake_model`, `http_model`; `FakeAdapter` scripted with
  `"reply:..."` entries in call order; `build_runtime`, `use_runtime`, `shutdown`; autouse `clean_tracing`).
  Only `app/` tests may import the fake adapter.
- `platform/conftest.py`: `AS_OF=2026-11-27`, `RASSED_TENDER_SOURCE=json`, `DRAFTS_STORE=memory`, a synthetic
  (invented) dataset; `AFI_TESTS_FORBID_SKIPS=1` in CI.

**What does not exist**

- No module owns Rassed product agents; no plan for the legal assistant (#49) yet; `CLAUDE.md` lists no agent
  module; `docs/PLAN.md:155` describes one Rassed agent with tools over rules, contracts, OR and legal.
- No `proc.briefing_*` task in `registry.yaml`.
- No "blocking step" on `LotRisk`; no combined "at-risk list with step" function.
- No tolerance in `proc_or` for an open lot without opening or J120 (it raises instead of returning `None`).
- No id on computed `Alert`; stored alerts exist only on the database store.
- No role check inside any contract function (roles live in `app/access.py`).
- No Arabic text in `proc_or` displays ("(simulé)") or `SaveAction.description` (French only).
- No detection of number words, counting articles, vague quantifiers, unit-like words after a value, or a single
  word between two values.

## Approach

**Module.** A new module `platform/modules/proc_assistant` owns Rassed's product agents. It holds the briefing
agent now; the legal assistant (#49) will add `legal.py` (its own `AgentSpec` and tools over `proc_legal` and
`proc_rules` contracts) and one route beside the briefing route, reusing `grounding.py`, `lexicon.py`,
`languages.py` and the code-answer formatter of this module. Rejected: putting the agent in `proc_or` or
`insights` (it crosses both `proc_or` and `proc_contracts` and calls `proc_drafts`; `insights` is a dashboard view
module), and one module per agent (two copies of the grounding and language code). The module has no table: like
`agent`, `SCHEMA = None` and a schema-only root migration `proc_assistant_0001`.

**Shape of a briefing.** One route per question type, exactly one tool per route. Every tool returns the same
output model:

```python
class BriefingLine(BaseModel):
    line: str            # opaque: one fact, built by code, e.g. "AO 901, lot 1 : risque 62 % (simulé), étape bloquante : évaluation des offres, J120 le 2026-12-20"

class BriefingOutput(BaseModel):
    summary: str         # opaque: built by code, e.g. "3 marchés à risque sur 9 ouverts. Risques simulés, ce ne sont pas des mesures."
    items: list[BriefingLine]
```

Both `summary` and `items.line` are `opaque_fields` and `required_fields`. Each line carries the lot, its risk
display from `proc_or` (with its own « simulé » / « constaté » label), its step and its date in one code-built
string, so the model can place a line but can neither change it nor attach a risk to the wrong lot. The model
writes the words around the lines. Every count the DG needs (how many at risk, how many open, how many not
computable, how many left out) is stated by code in `summary`, so the model never has a reason to write a count.
Computed lines are capped at `MAX_LINES = 10`; « non calculable » lines are never cut (see below), and when a list is
truncated a last code-written line states how many lines of each kind were left out. No tool output field is a bare
number, so no tool fact ever has the display of a number the user typed.

**Required facts (build amendment A1).** The skeleton marks a fact required when it is issued at a path listed in
`required_fields` (`modules/agent/placeholders.py:257`), and the validator requires only issued required facts
(`modules/agent/graph.py:286`, `placeholders.py:346-348`). A tool that returns no line (`open_portfolio`, an unknown
tender, nothing at risk) therefore issues only the `summary` fact, and a draft carrying that token is valid. Every
`ToolSpec` keeps `required_fields=["summary", "items.line"]`. Independently of `required_fields`, the grounding
check requires every issued tool fact to appear in a delivered model reply (`missing_tool_fact`, step 1), so a
code-built line can never be left out of an answer even if a later spec drops a required path.

**Caps on every list (build amendment A2).** Every tool that lists items caps its computed lines at
`MAX_LINES = 10` and, when it cuts, adds a last code-written line « Non listés : <k> » (`ar` equivalent) naming the
count left out per kind; this keeps every output under the skeleton's `MAX_FACTS = 200`. `lots_at_risk` keeps its
own rule: « non calculable » lines first, never cut (see "At risk, and incomplete data").

**Counts and wording (build amendments A3, A4, A7).** Counts are counts of lots and say so: « lots » in French,
the Arabic word for lot in Arabic (colon style « عدد الأقساط المعرضة للخطر : <k> », which avoids number
agreement); a count of lots is never called « marchés ». Non-computable lines sort by (tender number, lot index),
numerically, a lot without index first. `what_if_evaluation` lists only lots whose risk changed; expected
expirations are written by code with one decimal and a period.

**Tool calling convention.** Each tool function takes expanded keyword arguments, one per field of its input
model, exactly as `modules/agent/tools.py:155` calls it, and returns a `BriefingOutput`:

```python
def lots_at_risk(language: str) -> BriefingOutput
def tender_status(tender: int, language: str) -> BriefingOutput
def save_tender_options(tender: int, language: str) -> BriefingOutput
def save_all_options(language: str) -> BriefingOutput
def commission_schedule(language: str) -> BriefingOutput
def what_if_evaluation(evaluation_max_days: int, language: str) -> BriefingOutput
def current_alerts(language: str) -> BriefingOutput
def open_portfolio(language: str) -> BriefingOutput
```

with input models `ContextOnly(language: str)`, `TenderInput(tender: int = Field(ge=1), language: str)`,
`WhatIfInput(evaluation_max_days: int = Field(ge=0), language: str)`; `language` is in `context_params`.

**Routes and tools** (route name = `BriefingTopic`; tool names avoid every forbidden word):

| Route | Tool | User input | Built from |
| --- | --- | --- | --- |
| `at_risk` | `lots_at_risk` | none | `open_lot_risks`, then `tender_risk(n)` per listed tender for the blocking step |
| `tender` | `tender_status` | `tender` | `tender_risk(n)` |
| `save_tender` | `save_tender_options` | `tender` | `save_tender(n)` |
| `save_all` | `save_all_options` | none | `save_all()` |
| `schedule` | `commission_schedule` | none | `schedule(ScheduleRequest())` |
| `what_if` | `what_if_evaluation` | `evaluation_max_days` | `what_if(WhatIfRequest(changes=ORSettingsChanges(evaluation_max_days=...)))` |
| `alerts` | `current_alerts` | none | `list_alerts()`, plus the stored id from `list_stored_alerts()` when one matches `alert_key` |
| `portfolio` | `open_portfolio` | none | `list_tenders()` filtered on the open statuses |
| `reminder_help` | none (fixed reply) | | code text: a reminder is prepared only from the explicit reminder request naming an alert |
| `out_of_scope` | none (fixed reply) | | code text |

**At risk, and incomplete data.** "At risk" means an open lot whose `risk >= AT_RISK_THRESHOLD = 0.5` (the same
default as `save_all`, labelled an internal threshold in the README) or whose flags contain `expired`. A lot whose
risk cannot be computed is **listed**, never dropped and never given a number, with the code line
« <lot> : risque non calculable : données manquantes » (`ar`: « <lot> : تعذّر حساب الخطر : بيانات ناقصة »).
`lots_at_risk` works in two steps:

1. Call `open_lot_risks(OR_SETTINGS)`. If it raises (one incomplete lot is enough, `proc_or/risk.py:80-89`), fall
   back to the per-tender path: `list_tenders()`, keep the lots whose status is in `OPEN_STATUSES`, group by `n`,
   and call `tender_risk(n)` for each tender inside its own `try`. A tender whose call raises (or returns `None`)
   gives one « non calculable » line per open lot of that tender; the others give their `LotRisk` as usual.
2. A lot with `risk is None` in a successful result also gets the « non calculable » line.

Order and cap: the « non calculable » lines come **first** (by `lot_id`) and are **never cut**; then the computed
at-risk lots by risk descending, then `days_left` ascending, then `lot_id`, capped at `MAX_LINES = 10` computed
lines. When computed lines are cut, a last line written by code states the counts left out, per kind (« Non
listés : <k> marchés à risque ; <m> lots non calculables », `m` being always `0` here since those are never cut;
`ar` equivalent); the counts are computed by code. Bound: if the « non calculable » lines alone exceed
`MAX_UNCOMPUTED_LINES = 150` (kept under the skeleton's `MAX_FACTS = 200`), they are grouped one line per tender
(« AO <n> : <k> lots, risque non calculable : données manquantes »), still never dropped. The summary states
three counts: at risk, not computable, open. Blocking step: the lot's
`remaining_bottleneck_step` from `tender_risk(n).critical_paths`, else `current_step`, else « étape non
déterminée »; each `tender_risk` call for the step sits in its own `try` (failure: « étape non déterminée »).
`list_tenders()` itself raising (a missing source file) is not caught inside the tool: inside the graph it ends in
`tool_failed`; outside the graph it is caught by the code-answer boundary below. This plan does not change
`proc_or` or `proc_contracts`; the upstream defect is a follow-up issue (see "Risks").

**Save proposals.** A save line is built by code from the `SaveAction` fields, not from the French
`description`, in both languages: `sign_within` shows its `days` (« signer au plus tard <days> jours après le
conseil » / « التوقيع في أجل أقصاه <days> يوما بعد مجلس الإدارة »); `report_by`, `commission_session` and
`board_session` show their `on` date in ISO form (« rapport d'évaluation au plus tard le 2026-12-20 » / « تقرير
التقييم في أجل أقصاه 2026-12-20 », and the same for the commission and board sessions). An action whose expected
field is missing gets « date non précisée » rather than being dropped.

**Request flow** (`service.brief(request, *, actor_id: str, actor_roles: frozenset[str])`):

1. If `reminder_alert_id` is set: refuse (`ReminderNotAllowed`) unless `actor_roles & EDITOR_ROLES` is not empty
   (`proc_drafts.contract.EDITOR_ROLES`); call `reminder_from_alert(alert_id, created_by=actor_id)`; return
   outcome `draft_prepared` with a code-written text and `DraftRef(id, kind, status, label)`. No model call, no
   graph.
2. Language: `request.language` if given, else `language.contract.detect(question, level="confidential",
   use_model=False)`: `fr` to `fr`; `ar` to `ar`; `aeb` (either script) to `aeb`; `arq`, `ayl` to `ar`; anything
   else or None to `fr`. If the question is Arabizi (`aeb`, script `Latn`), it is converted with
   `arabizi_to_arabic(question, level="confidential", refine=False)` before the graph, because the skeleton
   masks its digit-letters (3, 7, 9) as numbers. The agent language is `fr` or `ar` (`aeb` runs as `ar` with a
   Tunisian system prompt asking for a reply in Tunisian written in Arabic script); the reply's `language`
   field reports `fr`, `ar` or `aeb`.
3. Spec: `build_spec(language, topic)`. With a `topic`, the spec holds only that route, so the code routes
   without a model. A topic-only request uses a code-written question for that topic.
4. `agent.run(spec, AgentRequest(question, language=fr|ar, level="confidential", context={"language": fr|ar}))`.
5. Outcome handling:
   - `answered`: run `grounding_problems(reply.text, reply.facts)`. None: deliver the model text
     (`outcome="answered"`, `model_written=True`). Any: deliver the code answer built from the tool facts
     (`outcome="code_answer"`, `grounding_problems=[kinds]`). Never a mix.
   - `fallback` (draft refused, draft call blocked, no local model): deliver the code answer from the tool facts.
   - `unavailable` with `route is None` (the route call itself could not reach a local model): call
     `lots_at_risk(language=...)` directly, **inside `try/except Exception`**. Success: deliver its code answer
     with the header « aucun modèle local disponible ; voici les marchés à risque établis par le code »
     (`outcome="code_answer"`, `route="at_risk"`). Exception: deliver the code text « données des marchés
     indisponibles » (`ar` equivalent) with `outcome="tool_failed"`, `route="at_risk"`, and log the exception
     class name only. With a route set (a bind decision failed): deliver the skeleton's code text with outcome
     `unavailable`.
   - `needs_input`, `out_of_scope`, `refused`, `tool_failed`: deliver the skeleton's code text as is.
6. Log outcome, route and problem kinds on logger `proc_assistant`; never text or values.

`brief` never raises for a model, gate, tool or data failure; it raises only the three reminder exceptions.

**Code answer.** `code_answer.render(output: BriefingOutput, language, header_key) -> str` writes the header, the
summary and one `• line` per item. `code_answer.output_from_facts(facts) -> BriefingOutput` rebuilds the output
from the tool facts of `reply.facts` (path `summary`, then `items.line` in token order). Lines are unique by
construction (each starts with its lot label), so token sharing loses nothing.

**Grounding check** (`grounding.grounding_problems(text, facts) -> list[str]`, pure, sorted unique problem kinds):

1. Normalise the text (NFC). Locate fact displays leftmost-longest; a match is bounded on both sides by a
   character that is not a Unicode letter or digit. Tool facts (`source="tool"`) are allowed. A located user fact
   (`source="user"`): `user_number_in_reply`. Rationale: a number typed by the user may appear only when a tool
   returned it as a fact of its output, and no tool here returns a bare number (every output field is a
   composite code line), so a user number in the reply is never grounded; a tender the user asked about is named
   only through a code line such as « AO 901 : marché introuvable ». Every tool fact must be located at least once:
   a tool fact never located gives `missing_tool_fact` (build amendment A1).
2. Outside the located spans: any character of Unicode category `Nd` or `No`: `unmatched_digit`.
3. **Separators.** `SEPARATORS` = every character of `WHITESPACE_OK` (`modules.agent.contract`), every character
   of Unicode category `Zs`, and tab. Every adjacency rule below (4c, 5, 6) treats any run of `SEPARATORS`
   characters, newline included, as the gap between two neighbours.
4. Words outside the spans, segment by segment (a segment is the text between two located spans; the word rules
   run through `numerals.word_problems(segment)`): maximal runs of Unicode letters and marks (hyphen, apostrophe
   and every other character split words, so `l'une` gives `l`, `une`). A Latin word is casefolded and its accents
   removed (NFD, drop marks); an Arabic word goes through the Arabic normaliser and stemmer below. Then:
   a. `numerals.is_number_word(word)` (French and English whole-word lexicon, Arabic and Tunisian stemmer, Arabizi
      stemmer, Arabic duals of counted nouns), or a bigram in `NUMBER_BIGRAMS`: `number_word`;
   b. a word in `VAGUE_QUANTIFIERS`, or a bigram in `VAGUE_BIGRAMS`, or a word in `COUNTED_QUANTIFIERS` followed
      within the next two words by a word of `COUNTED_NOUNS`: `vague_quantity`;
   c. a word in `COUNT_ARTICLES` (`un`, `une`, `a`, `an`, `one`) is a counting article, `count_article`, when one
      of the next two words is in `COUNTED_NOUNS` or `UNIT_WORDS`, or when the word right before or right after
      it is in `COUNT_ADJACENT`. Outside these lists `un` / `une` / `a` / `an` before a noun is accepted. The
      `COUNT_ARTICLES` lookup uses the casefolded word **with its accents kept**, so the French preposition « à »
      (« bloqué à l'étape ») is never read as the English article `a`; the neighbours are looked up normalised;
   d. a word in `MEASURED_WORDS`: `measured_claim`.
   Word neighbours for 4b and 4c are taken across separators only; a punctuation mark or a fact span ends the
   look-ahead. Arabic words of 4b to 4d are looked up on every stemmer candidate (so `وبعض` is `بعض`).

**Arabic and Tunisian numerals by stem** (`numerals.py`; ruling of round 2):

- *Normalise:* remove harakat, tanween, superscript alef (U+064B to U+0652, U+0670) and tatweel (U+0640); `أ إ آ
  ٱ` to `ا`; hamza carriers `ؤ` to `و` and `ئ` to `ي`; `ى` to `ي`; `ة` to `ه`. A standalone `ء` is **kept**, so
  `ثلاثاء` (Tuesday) stays distinct from `ثلاثا` (three, accusative) and `اثناء` (during) from `اثنا` (two).
- *Candidates:* from the normalised word, strip proclitics **repeatedly** (longest first among `وال فال بال كال
  لل ال و ف ب ل ك س`, every branch kept, while at least two letters remain), giving the proclitic-stripped
  forms; from each, strip at most one ending among `تين تان ين ون ان ات ا ه ي` (longest first, at least two
  letters left), giving the stems. Example: `وبثلاثة` → `وبثلاثه` → `بثلاثه` → `ثلاثه` → `ثلاث`; `واحدا` → `واحد`;
  `مائتان` → `مايتان` → `ماي`; `ثلاثمائة` → `ثلاثمايه`.
- *Match:* a word is a number word when one of its candidates matches a stem of the table, in the stated mode.
  **exact**: a stem candidate equals the stem; **contained**: the stem is a substring of a proclitic-stripped
  candidate or of a stem candidate, unless that proclitic-stripped candidate starts with an entry of the stem's
  allow-list (prefix match, normalised). Short stems that occur inside ordinary words are exact; long distinctive
  stems are contained, which also catches compounds written as one word (`ثلاثمائة`, `خمسمية`, `مائتين`).

| Number | Stems (normalised) | Mode | Allow-list (prefixes) |
| --- | --- | --- | --- |
| zero | `صفر` | exact | |
| one | `واحد` | contained | |
| one | `احد`, `احدي`, `وحد` | exact (contained would hit `احداث`, `احدث`, `موحد`, `توحيد`) | |
| two | `اثن` | contained | `اثناء` |
| two | `ثنت`, `زوز`, `زوج` | exact | |
| three | `ثلاث`, `تلات`, `تلاث` | contained | `ثلاثاء` |
| four | `اربع` | contained | `اربعاء` |
| four, quarter | `ربع` | exact (contained would hit `مربع`) | |
| five, fifth | `خمس` | exact | |
| six | `ست` | exact (contained would hit `مستند`, `استلام`) | |
| seven | `سبع` | contained | |
| eight | `ثمان` | contained | `اثمان` (prices) |
| eight | `ثمني` | exact | |
| nine | `تسع` | exact (contained would hit `تسعير`) | |
| ten | `عشر` | exact (catches `عشره`, `عشرين`, `عشرون`, `عشرات`, and both words of `احد عشر`) | |
| teens (Tunisian) | `طاش`, `طناش` | contained | |
| teens (Tunisian) | `حداش` | exact | |
| ordinals | `ثالث`, `رابع`, `خامس`, `سادس`, `سابع`, `ثامن`, `تاسع`, `عاشر` | contained | |
| ordinals | `اول`, `اولي`, `ثاني` | exact (contained would hit `اولويه`) | |
| hundred | `ماي` (`مائة`, `مائتان`, `ثلاثمائة`) | contained | `حماي`, `رماي`, `مايو`, `تماي` |
| hundred | `مي`, `ميه`, `ميت`, `ميات` (`مئة`, `مئتان`, `مية`) | exact | |
| thousand | `الف`, `الاف` | exact (contained would hit `الفصل`) | |
| million | `مليون`, `ملاي`, `ملاين` | contained | |
| billion | `مليار` | contained | |
| fractions | `نصف`, `ثلث` | exact | |
| double | `ضعف`, `اضعاف` | exact | |

- *Duals:* a word whose proclitic-stripped candidate is an Arabic `COUNTED_NOUNS` stem plus `ان` / `ين` (or, for a
  stem ending in `ه`, that `ه` replaced by `تان` / `تين`) is a number word (`يومين`, `مرحلتين`, `جلستان`); the
  forms are generated from `COUNTED_NOUNS`, not listed.
- *Arabizi* (Latin words): candidates by stripping the prefixes `wel bel fel el w b l f` repeatedly (at least three
  letters left) and at most one ending among `een ine in at a`; contained stems `wahed`, `wehed`, `wahda`, `zouz`,
  `zouj`, `thnin`, `tnin`, `tleth`, `tlath`, `thleth`, `thlath`, `arba`, `khams`, `sebaa`, `thman`, `tmen`,
  `tesaa`, `tisaa`, `achra`, `ashra`, `ichrin`, `ashrin`, `mitin`, `malyoun`, `melyoun`, `milyar`, `alaf`; exact
  stems `alf`, `mia`, `mya`, `miya`, `sett`, `setta`, `sitta`, `noss`, `nouss`. Spellings with digit-letters
  (`wa7ed`, `arb3a`, `tes3a`) are already rejected by the digit rule (step 2). French words go through the
  Arabizi stemmer too; the allow-list sentence test guards against French false positives (`nos` and `tes` are
  deliberately not stems).
- *Over-rejection is measured:* `tests/test_grounding_allow.py` holds a fixed list of ordinary Arabic, Tunisian
  and French sentences of the procurement domain (with `الحماية`, `الثلاثاء`, `الأربعاء`, `أثناء`, `التسعيرة`,
  `الأثمان`, `الفصل`, `الأولوية`, `موحد`, `الأحداث`, `مربع`, `مستند`, `استلام`, `قائمة`, `دائما`, « nos marchés
  suivis », « bloqué à l'étape », « une synthèse », « le dossier est complet ») that must give `[]`; a stemmer
  or lexicon change that starts rejecting one of them fails that test.
5. For each located span: the word right after it, with only `SEPARATORS` between, in `UNIT_WORDS`:
   `unit_after_value`; the word right before it, same condition, in `SIGN_WORDS`: `sign_before_value`.
6. Two consecutive spans whose gap is `SEPARATORS`, exactly one word, `SEPARATORS`: `word_between_values`.

Lexicons (`lexicon.py`, every entry stored normalised; the French, English and Arabic-script lists are each covered by the generator or parametrised tests of U2a):

- `NUMBER_WORDS`
  - French: `zero`, `deux` to `seize`, `vingt`, `trente`, `quarante`, `cinquante`, `soixante`, `septante`,
    `huitante`, `octante`, `nonante`, `vingts`, `cent`, `cents`, `mille`, `million(s)`, `milliard(s)`; ordinals
    `premier(s)`, `premiere(s)`, `second(e)(s)`, `deuxieme` to `dixieme`, `vingtieme`, `centieme`, `millieme`;
    `demi`, `moitie`, `tiers`, `quart(s)`, `double`, `triple`, `quadruple`, `dizaine(s)`, `douzaine(s)`,
    `quinzaine(s)`, `vingtaine(s)`, `trentaine(s)`, `centaine(s)`, `millier(s)`, `huitaine`.
  - English: `two` to `twenty`, `thirty` to `ninety`, `hundred`, `thousand`, `million`, `billion`, `first`,
    `second`, `third`, `half`, `twice`, `percent`, `dozen`.
  - Arabic, Tunisian and Arabizi: by stem, see the table above (no whole-word list).
  - `NUMBER_BIGRAMS`: `pour cent`, `pour mille`, `في المائه`, `per cent`.
- `VAGUE_QUANTIFIERS` (always rejected): `plusieurs`, `quelques`, `quelque`, `aucun`, `aucune`, `nul`, `nulle`,
  `tous`, `toutes`, `chacun`, `chacune`, `nombreux`, `nombreuses`, `majorite`, `minorite`, `plupart`,
  `several`, `few`, `many`, `most`, `none`, `all`, `every`, `each`; Arabic and Tunisian `عده`, `عديد`,
  `العديد`, `بعض`, `معظم`, `اغلب`, `اغلبيه`, `اقليه`, `جميع`, `كافه`, `الكل`, `كثير`, `قليل`, `برشا`, `شويه`;
  Arabizi `barcha`, `chwaya`. `VAGUE_BIGRAMS`: `la plupart`, `la majorite`, `حتي واحد`.
- `COUNTED_QUANTIFIERS` (rejected before a counted noun): `chaque`, `كل`.
- `COUNT_ARTICLES`: `un`, `une`, `a`, `an`, `one` (`l'un`, `l'une`, `d'un` reduce to `un` / `une` by the word split).
- `COUNTED_NOUNS`: `jour(s)`, `journee(s)`, `semaine(s)`, `mois`, `an(s)`, `annee(s)`, `heure(s)`, `minute(s)`,
  `marche(s)`, `lot(s)`, `appel(s)` (covers « appel d'offres »), `offre(s)`, `alerte(s)`, `dossier(s)`,
  `seance(s)`, `session(s)`, `etape(s)`, `commission(s)`, `retard(s)`, `delai(s)`, `relance(s)`, `point(s)`,
  `dinar(s)`, `projet(s)`, `tender(s)`, `day(s)`, `week(s)`, `month(s)`, `year(s)`, `hour(s)`, `alert(s)`,
  `file(s)`, `step(s)`, `delay(s)`; Arabic and Tunisian `يوم`, `ايام`, `اسبوع`, `اسابيع`, `شهر`, `اشهر`,
  `سنه`, `سنوات`, `ساعه`, `صفقه`, `صفقات`, `طلب`, `قسط`, `اقساط`, `تنبيه`, `تنبيهات`, `ملف`, `ملفات`, `جلسه`,
  `جلسات`, `مرحله`, `مراحل`, `لجنه`, `تاخير`, `نقطه`, `دينار`, `عرض`, `عروض`, `مارشي`, `مارشيات`, `نهار`.
- `COUNT_ADJACENT` (an article next to one of these counts): `seul(e)(s)`, `unique(s)`, `supplementaire(s)`,
  `autre(s)`, `premier`, `premiere`, `dernier`, `derniere`, `demi`, `quart`, `moitie`, `tiers`, `double`,
  `triple`, `dizaine`, `douzaine`, `vingtaine`, `centaine`, `millier`, `plusieurs`, `quelques`, `plupart`,
  `majorite`, `minorite`, `single`, `only`, `more`, `other`, `extra`.
- `UNIT_WORDS`: `jour(s)`, `journee(s)`, `semaine(s)`, `mois`, `an(s)`, `annee(s)`, `heure(s)`, `minute(s)`,
  `trimestre(s)`, `semestre(s)`, `ouvrable(s)`, `ouvre(s)`, `calendaire(s)`, `dinar(s)`, `dt`, `tnd`, `kdt`,
  `mdt`, `millime(s)`, `euro(s)`, `dollar(s)`, `pourcent`, `pourcentage(s)`, `point(s)`, `fois`, `k`, `day(s)`,
  `week(s)`, `month(s)`, `year(s)`, `percent`, `times`, `يوم`, `ايام`, `يوما`, `نهار`, `نهارات`, `اسبوع`,
  `اسابيع`, `جمعه`, `جمعات`, `شهر`, `اشهر`, `شهور`, `سنه`, `سنوات`, `سنين`, `عام`, `اعوام`, `ساعه`, `ساعات`,
  `دينار`, `دنانير`, `مليم`, `مليمات`, `ملاليم`, `بالمائه`, `بالميه`, `نقطه`, `نقاط`, `مره`, `مرات`, plus every
  multiplier of `NUMBER_WORDS` (`mille`, `million`, `milliard`, `الف`, `مليون`, `مليار`, `ملاين`).
- `SIGN_WORDS`: `moins`, `negatif`, `negative`, `minus`, `سالب`, `ناقص`.
- `MEASURED_WORDS`: `mesure(e)(s)`, `constate(e)(s)`, `observe(e)(s)`, `certain(e)(s)`, `reel(le)(s)`,
  `measured`, `مؤكد`, `مقاس`, `فعلي`, `حقيقي`. Displays keep their own « constaté » label: the check reads only
  text outside fact spans.
- Kept out on purpose: `ثمن` (it means price), `dernier` / `derniere` alone. Tested as accepted.

**Data level.** `AgentRequest.level="confidential"` and every `ToolSpec.level="confidential"`, so the inference
gate lets only a local model (provider in `LOCAL_PROVIDERS`, clearance `confidential`) receive the question or a
tool view. The three tasks are registered on `ollama.chat` with no fallback, so even a lowered level could not
reach an external model through them. Tools copy no `awardee`, `amount_tnd`, `object`, `weight_kdt`,
`expired_weight_kdt` or estimate into their output.

**Health.** `proc_assistant.health()` reports `ok` unconditionally (the module holds no store), like
`modules/agent`. Task registration is checked by `test_registry_tasks.py`, not by health, so `GET /health` stays
`ok` at every wave boundary.

**Guarantees** (one sentence each; the named tests fail if the rule breaks):

- G1. A model reply is delivered only if every digit in it lies inside a tool fact, so a digit run outside a fact
  or a number the user typed rejects it.
  `modules/proc_assistant/tests/test_grounding.py::test_unmatched_digit_*`,
  `::test_user_number_in_reply_is_rejected`;
  `app/tests/test_briefing_end_to_end.py::test_unknown_tender_number_repeated_in_reply_is_rejected`.
- G2. A model reply containing a number written in words, an ordinal, a fraction or multiplier, or a dual of a
  counted noun, in French, English, Arabic, Tunisian or Arabizi, in any case ending and with any attached
  proclitic, including every form of "one" in Arabic and Tunisian, is rejected.
  `modules/proc_assistant/tests/test_numerals.py::test_generated_arabic_numbers_rejected`,
  `::test_generated_tunisian_numbers_rejected`, `::test_generated_arabizi_numbers_rejected`,
  `::test_generated_french_numbers_rejected`, `::test_two_hundred_in_sentence` (`عدد الصفقات المعرضة للخطر
  مائتان`), `::test_three_hundred_one_word` (`ثلاثمائة`), `::test_one_day_accusative` (`يتطلب الإجراء يوما
  واحدا`), `::test_stacked_proclitics` (`وبثلاثة`), `::test_duals_generated_from_counted_nouns`;
  `modules/proc_assistant/tests/test_grounding.py::test_reviewer_examples_through_grounding` (the same four
  inside a reply with required facts); `modules/proc_assistant/tests/test_grounding_allow.py::test_ordinary_sentences_pass`;
  `app/tests/test_briefing_end_to_end.py::test_number_word_reply_is_replaced_by_code_answer` (French and Arabic
  drafts).
- G3. A model reply using `un` / `une` / `a` / `an` / `one` in a counting context (a counted noun or unit within
  the next two words, or a `COUNT_ADJACENT` word right before or after) is rejected; elsewhere it is accepted.
  `test_numerals.py::test_un_seul_marche_supplementaire_is_rejected`, `::test_une_semaine_is_rejected`
  (« Délai restant : une semaine »), `::test_une_before_non_counted_noun_is_accepted` (« Voici une synthèse des
  marchés suivis »), `::test_count_article_rejected[<each COUNTED_NOUNS and COUNT_ADJACENT entry>]`,
  `::test_english_count_article`.
- G4. A model reply using a vague quantifier (`plusieurs`, `aucun`, `la plupart`, `tous`, `chaque` + counted
  noun, `بعض`, `برشا`, ...) is rejected, because the counts are stated by code in the summary.
  `test_numerals.py::test_vague_quantifier_rejected[<each entry>]`, `::test_chaque_before_counted_noun`.
- G5. A unit word after a value, a sign word before a value, or exactly one word between two values rejects the
  reply, whatever separator sits between them (space, U+00A0, U+202F, newline).
  `test_grounding.py::test_unit_after_value[sep]`, `::test_sign_before_value[sep]`,
  `::test_word_between_values[sep]`, each parametrised over `" "`, `" "`, `" "`, `"\n"`;
  `test_briefing_end_to_end.py::test_unit_word_after_value_is_rejected`,
  `::test_single_word_between_values_is_rejected` (one with U+00A0).
- G6. A rejected reply is replaced as a whole: the delivered text equals the code answer exactly and contains no
  word of the rejected draft. `test_briefing_end_to_end.py::test_rejected_reply_is_never_delivered_in_part`;
  `modules/proc_assistant/tests/test_service.py::test_rejected_answer_is_the_code_answer`.
- G7. A reminder draft is created only when the request carries `reminder_alert_id`, by
  `proc_drafts.contract.reminder_from_alert`, and is returned `pending` with label « projet à valider »; the
  module never validates, discards, edits, renders, sends or notifies.
  `modules/proc_assistant/tests/test_reminder.py::test_reminder_is_a_pending_draft`,
  `::test_module_never_calls_a_deciding_function`;
  `test_briefing_end_to_end.py::test_reminder_through_the_api_is_pending`.
- G8. A question, whatever it says (including « prépare une relance pour l'alerte »), never creates a draft.
  `test_briefing_end_to_end.py::test_questions_create_no_draft`.
- G9. A reminder is created only for an account holding at least one role of `EDITOR_ROLES`; an account with only
  reading roles gets the briefing and a refusal for the reminder.
  `test_reminder.py::test_multi_role_account_with_one_editor_role_is_allowed`,
  `::test_reading_roles_only_are_refused`;
  `test_briefing_end_to_end.py::test_reading_role_gets_briefing_but_not_reminder`.
- G10. A confidential value never reaches a non-local model: with only an external model registered for the
  briefing tasks, no adapter receives a call and the DG gets the code answer.
  `test_briefing_end_to_end.py::test_no_local_model_gives_code_answer_and_no_external_call`;
  `modules/proc_assistant/tests/test_registry_tasks.py::test_briefing_tasks_reach_only_local_models`;
  `test_service.py::test_run_is_called_at_confidential_level`.
- G11. No tool output carries a bidder name, an amount or an estimate.
  `modules/proc_assistant/tests/test_tools.py::test_outputs_carry_no_confidential_field`;
  `test_briefing_end_to_end.py::test_prompts_carry_no_confidential_value`.
- G12. Every risk shown keeps its `proc_or` label (« simulé » or « constaté ») inside the same fact, the summary
  says the risks are simulated when one is, and a reply calling a risk measured is rejected.
  `test_tools.py::test_simulated_label_is_carried_in_every_risk_line`, `::test_summary_states_simulation`;
  `test_numerals.py::test_measured_claim_is_rejected`.
- G13. "What is at risk?" lists every open lot at or above the threshold or expired, with its risk and blocking
  step, and lists every open lot whose risk cannot be computed with a « non calculable » line and no number.
  `test_tools.py::test_at_risk_threshold_boundary`, `::test_blocking_step_prefers_remaining_bottleneck`,
  `::test_order_and_cap`, `::test_published_tender_without_opening_is_listed_not_computable`,
  `::test_uncomputable_line_survives_the_cap` (ten computed at-risk lots plus one non-computable lot: the
  non-computable line is present, first);
  `test_briefing_end_to_end.py::test_at_risk_answer_lists_risk_and_blocking_step`.
- G14. `brief` ends every question in a documented outcome with a code-written text and raises nothing but the
  three reminder exceptions, including when the code answer's own tool call fails.
  `test_service.py::test_missing_json_source_without_model_gives_tool_failed`,
  `::test_direct_call_exception_is_bounded`; `test_tools.py::test_missing_json_source_raises_inside_tool_only`.
- G15. Arabic and Tunisian save lines carry each action's date or number of days, formatted by code.
  `test_tools.py::test_save_line_carries_action_value[<lever>-<lang>]` for the four levers in `fr` and `ar`.
- G16. The reply language follows the question: French, Arabic, Tunisian in Arabic script, or Arabizi (reply in
  Tunisian, Arabic script). `modules/proc_assistant/tests/test_languages.py`;
  `test_briefing_end_to_end.py::test_arabizi_question_gets_tunisian_prompt_and_arabic_labels`.

- G17. A delivered model reply shows every fact a tool issued (every code-built line and the summary), whether or
  not the path is in `required_fields`; a tool that returns no line requires only its summary.
  `modules/proc_assistant/tests/test_grounding.py::test_missing_tool_fact`;
  `app/tests/test_briefing_end_to_end.py::test_portfolio_summary_only_answer_is_accepted`,
  `::test_reply_omitting_a_line_is_replaced`.

## Work units

Every unit runs from `platform/` with the dispatcher's venv and services. No unit installs anything. No issue
number in code or comments. Test data is invented (lot numbers in the 900s, invented names). Unit sizes above
five files are accepted where the extra files are scaffolding or one-line edits to shared files (ruling 9).

### U1: Module scaffold and contract

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** none
- **Files:** `platform/modules/proc_assistant/__init__.py`, `platform/modules/proc_assistant/contract.py`,
  `platform/modules/proc_assistant/service.py`, `platform/modules/proc_assistant/README.md`,
  `platform/modules/proc_assistant/migrations/proc_assistant_0001_schema.py` (no `migrations/__init__.py`, as in
  `modules/agent/migrations/`), `platform/modules/proc_assistant/tests/__init__.py`,
  `platform/modules/proc_assistant/tests/test_contract.py`, `platform/pyproject.toml` (append
  `"modules.proc_assistant"` to the independence list after `"modules.agent"`; nothing else).
- **Change:**
  - `contract.py` (models use `ConfigDict(extra="forbid")`):
    - `SCHEMA = None`; `BriefingTopic = Literal["at_risk", "tender", "save_tender", "save_all", "schedule",
      "what_if", "alerts", "portfolio"]`; `ReplyLanguage = Literal["fr", "ar", "aeb"]`.
    - `BriefingRequest`: `question: str | None` (1..4000 chars), `topic: BriefingTopic | None`,
      `reminder_alert_id: int | None` (`ge=1`), `language: ReplyLanguage | None`. Validator: exactly one of
      (`reminder_alert_id`) or (`question` or `topic`).
    - `DraftRef`: `id: int`, `kind: str`, `status: str`, `label: str`.
    - `BriefingReply`: `text: str`, `outcome: Literal["answered", "code_answer", "needs_input", "out_of_scope",
      "refused", "unavailable", "tool_failed", "draft_prepared"]`, `language: ReplyLanguage`, `route: str |
      None`, `model_written: bool`, `grounding_problems: list[str] = []`, `draft: DraftRef | None = None`,
      `trace: list[modules.agent.contract.Step] = []`.
    - Exceptions: `AssistantError(Exception)` and its subclasses `ReminderNotAllowed`, `ReminderAlertNotFound`,
      `ReminderRejected`.
    - `def brief(request: BriefingRequest, *, actor_id: str, actor_roles: Collection[str]) -> BriefingReply`
      delegating to `service.brief(request, actor_id=actor_id, actor_roles=frozenset(actor_roles))`;
      `def health() -> ModuleHealth` delegating to `service.health`. Delegate by attribute at call time
      (`from modules.proc_assistant import service` inside the function, as `modules/agent/contract.py:461-462`
      does), so tests can monkeypatch `service.brief`.
  - `service.py`: `brief` raises `NotImplementedError` (replaced by U6); `health()` returns `ok`
    unconditionally, same shape as `modules/agent/service.py` health (`kernel/health.py`).
  - Migration: copy `modules/agent/migrations/agent_0001_schema.py` with revision `proc_assistant_0001`,
    schema `proc_assistant`.
  - `README.md` (French): purpose, the module owning Rassed product agents (briefing now, legal assistant next
    in its own file), routes and tools table, the at-risk threshold (internal, 0.5), the « non calculable »
    rule, guarantees G1 to G16 in one sentence each, outcomes, residual risks (see "Risks"), the data level,
    languages.
- **Tests:** `tests/test_contract.py`: request validator (question only, topic only, both, reminder only,
  reminder with question refused, none refused, `reminder_alert_id=0` refused, question of 4000 chars accepted
  and 4001 refused, unknown language refused); `health()` returns a `ModuleHealth` with status `ok`.
- **Done when:** `pytest modules/proc_assistant -rs`, `lint-imports`,
  `pytest app/tests/test_architecture.py app/tests/test_schema_isolation.py app/tests/test_api.py kernel/tests -rs`
  are green.

### U2a: Quantity words, lexicon and Arabic stemmer

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1
- **Files:** `platform/modules/proc_assistant/lexicon.py`, `platform/modules/proc_assistant/numerals.py`,
  `platform/modules/proc_assistant/tests/number_forms.py`, `platform/modules/proc_assistant/tests/test_numerals.py`
- **Change:** `lexicon.py`: the frozensets `NUMBER_WORDS` (French and English only), `NUMBER_BIGRAMS`,
  `VAGUE_QUANTIFIERS`, `VAGUE_BIGRAMS`, `COUNTED_QUANTIFIERS`, `COUNT_ARTICLES`, `COUNTED_NOUNS`,
  `COUNT_ADJACENT`, `UNIT_WORDS`, `SIGN_WORDS`, `MEASURED_WORDS`, exactly as listed in the Approach (stored
  normalised, singular/plural and feminine forms written out), plus `ARABIC_STEMS` (stem, mode, allow-list) and
  `ARABIZI_STEMS` from the stem table. `numerals.py`: `normalise_arabic(word)`, `arabic_candidates(word) ->
  (stripped: set[str], stems: set[str])`, `arabizi_candidates(word)`, `normalise_latin(word)`,
  `is_number_word(word) -> bool`, and `word_problems(segment: str) -> list[str]` implementing Approach step 4
  (rules a to d, with neighbours inside the segment) and returning problem kinds. Pure, no I/O.
- **Tests:**
  - `tests/number_forms.py` (test code, written from the grammar, never from `lexicon.py`): generators
    `arabic_number_forms()` (1 to 1000 every value, plus 2 000, 3 000, 10 000, 100 000, 1 000 000 and
    2 000 000 000: masculine and feminine units, nominative `-ون`/`-ان` and accusative/genitive `-ين`/`-ا` forms,
    tanween variants with and without harakat, duals, `احد عشر` to `تسعة عشر` teens, `واحد وعشرون` style
    compounds, hundreds as one word `ثلاثمائة` and two words `ثلاث مائة`, `مئة`/`مائة`, `مائتان`/`مائتين`/`مئتين`,
    `ألف`/`ألفان`/`ألفين`/`آلاف`, `مليون`/`ملايين`, `مليار`, the ordinals one to ten, the fractions), and
    `with_proclitics(form)` attaching each of `و ف ب ل ك وب ول فب بال وال لل وبال` to every word of a form;
    `tunisian_number_forms()` (`زوز`, `وحدة`, `ثلاثة`/`تلاثة`, `ربعة`, `خمسة`, `ستة`, `سبعة`, `ثمنية`, `تسعة`,
    `عشرة`, `حداش`, `اطناش`, `تلطاش` to `تسعطاش`, `عشرين` to `تسعين`, `مية`, `ميتين`, `ثلاثمية`, `ألف`, `ألفين`,
    `ملاين`); `arabizi_number_forms()` (letter-only spellings of the same, with prefixes `w`, `b`, `l`, `f`, `el`);
    `french_number_words(n)` for 0 and 2 to 999 999 999 (every value to 2 000, then a fixed-seed sample of 2 000
    larger values; hyphenated and « et » forms, `quatre-vingts`, `soixante-dix`, `cent`/`cents`, `mille`,
    `million(s)`, `milliard(s)`; the value 1 is covered by the counting-article tests).
  - `tests/test_numerals.py`: `test_generated_arabic_numbers_rejected`, `test_generated_tunisian_numbers_rejected`,
    `test_generated_arabizi_numbers_rejected`, `test_generated_french_numbers_rejected`: each generated form, put
    in a carrier sentence that alone gives `[]` (asserted once per carrier), makes `word_problems` return
    `number_word`; the four reviewer examples as named tests `test_two_hundred_in_sentence`,
    `test_three_hundred_one_word`, `test_one_day_accusative`, `test_stacked_proclitics`;
    `test_duals_generated_from_counted_nouns`; `test_arabic_one_is_always_a_numeral` (`صفقة واحدة`, `مارشي
    وحدة`, `wahed`, `أحد الملفات`); every allow-list prefix of the stem table is accepted on its own word
    (`الثلاثاء`, `أثناء`, `الأثمان`, `الحماية`); the counting-article, vague-quantifier and measured-claim tests
    of the Approach (`test_un_seul_marche_supplementaire_is_rejected`, `test_une_semaine_is_rejected`,
    `test_une_before_non_counted_noun_is_accepted`, `test_count_article_rejected[...]`,
    `test_english_count_article`, `test_accented_a_is_not_an_article`, `test_vague_quantifier_rejected[...]`,
    `test_chaque_before_counted_noun` (« chaque marché » rejected, « chaque fois que » accepted),
    `test_measured_claim_is_rejected`).
- **Done when:** `pytest modules/proc_assistant/tests/test_numerals.py -rs` and `lint-imports` are green.

### U2b: Grounding check (placement and adjacency)

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1, U2a
- **Files:** `platform/modules/proc_assistant/grounding.py`, `platform/modules/proc_assistant/tests/test_grounding.py`,
  `platform/modules/proc_assistant/tests/test_grounding_allow.py`
- **Change:** `grounding.py`: `SEPARATORS` (Approach step 3, built from `modules.agent.contract.WHITESPACE_OK`),
  `PROBLEM_KINDS` = (`unmatched_digit`, `user_number_in_reply`, `number_word`, `vague_quantity`,
  `count_article`, `measured_claim`, `unit_after_value`, `sign_before_value`, `word_between_values`,
  `missing_tool_fact`) and
  `grounding_problems(text: str, facts: Sequence[Fact]) -> list[str]` implementing steps 1 to 6, calling
  `numerals.word_problems` on each segment between spans and `numerals` normalisation for the unit and sign
  words of step 5. Imports `modules.agent.contract` only across modules. Pure: no I/O, no logging.
- **Tests:**
  - `tests/test_grounding.py` (build `Fact` objects directly; displays like `"AO 901, lot 1 : risque 62 %
    (simulé)"`): clean French and Arabic texts around tool facts give `[]`; `test_unit_after_value`,
    `test_sign_before_value`, `test_word_between_values`, each parametrised over `" "`, `"\u00a0"`, `"\u202f"`,
    `"\n"` (rejected), plus: a comma between value and unit passes, a unit two words after passes, `"moins de
    <fact>"` passes, `"<f1>, <f2>"` and `"<f1> et puis <f2>"` pass; Arabic unit with proclitic after a value
    (`<fact> يوما`, `<fact> وبالمئة`); `test_unmatched_digit_*` (ASCII, Arabic-Indic, superscript);
    `test_user_number_in_reply_is_rejected` and the leftmost-longest case (user `"901"` inside `"AO 901, lot 1 :
    ..."` not reported); `test_reviewer_examples_through_grounding` (the four reviewer sentences placed around
    required facts give `number_word`); `test_missing_tool_fact` (a reply omitting one of three issued tool facts
    gives `missing_tool_fact`; a summary-only output whose reply shows the summary gives `[]`); a number word right
    after a span and right before one is still found
    (segments end at spans); the returned list is sorted and unique.
  - `tests/test_grounding_allow.py::test_ordinary_sentences_pass`: the fixed list of ordinary sentences of the
    Approach ("Over-rejection is measured"), each placed around tool facts, gives `[]`; the list has at least
    thirty Arabic and Tunisian and twenty French sentences.
- **Done when:** `pytest modules/proc_assistant/tests/test_grounding.py modules/proc_assistant/tests/test_grounding_allow.py -rs`
  and `lint-imports` are green.

### U3: Tools, labels and code answer

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1
- **Files:** `platform/modules/proc_assistant/tools.py`, `platform/modules/proc_assistant/labels.py`,
  `platform/modules/proc_assistant/code_answer.py`, `platform/modules/proc_assistant/tests/test_tools.py`,
  `platform/modules/proc_assistant/tests/test_code_answer.py`
- **Change:**
  - `labels.py`: `fr` and `ar` labels for every `TenderStatus` value (`proc_contracts/contract.py:13`), every step
    date field of `TenderLot` (`proc_contracts/contract.py:28-86`, used as step ids by `proc_or`), alert
    milestones (`j60`, `j120_minus_45`, `j90`, `j120`, `control_commission_opinion`), alert levels, rule kinds
    (`legal`, `contractual`, `internal`, `recommendation`), `SaveStatus` values (`proc_or/contract.py:278`),
    the four `Lever` values (`:276`) as sentence templates with a `{date}` or `{days}` slot (Approach "Save
    proposals"), schedule solver statuses; `localise_risk(display, lang)` replaces the trailing `(simulé)` /
    `(constaté)` with `(محاكاة)` / `(مثبت)` for `ar`; an unknown step id renders as the id with `_` replaced by
    spaces.
  - `tools.py`: `BriefingLine`, `BriefingOutput`, `MAX_LINES = 10`, `AT_RISK_THRESHOLD = 0.5`,
    `OR_SETTINGS: ORSettings | None = None` (passed to every `proc_or` call; tests set `n_runs=100`), the three
    input models and the eight tool functions with the exact signatures of the Approach (expanded keyword
    arguments). Import `modules.proc_or.contract` and `modules.proc_contracts.contract` as module objects (so
    tests can monkeypatch). Lot label: `"AO <n>"` plus `", lot <lot_index>"` when present (`ar`: `"طلب العروض
    <n>"`, `"، القسط <lot_index>"`). Rules:
    - `lots_at_risk`: the two-step algorithm, ordering and cap (« non calculable » first and never cut, the
      « Non listés » line, `MAX_UNCOMPUTED_LINES = 150` grouping), three summary counts and blocking step of the
      Approach ("At risk, and incomplete data"); every `tender_risk` call in its own `try`.
    - `tender_status`: unknown tender (`None`) or a raising call gives the summary « AO <n> : marché
      introuvable » or « AO <n> : risque non calculable : données manquantes » and no line; otherwise one line
      per lot with risk, blocking step, J120, projected signature.
    - `save_tender_options` / `save_all_options`: per lot the status label, the current risk display, the first
      option's actions built from `lever` / `on` / `days` (never `description`) and the option's risk display;
      `alternatives` as lines prefixed « Recommandation (à confirmer) : » (`fr` only). A raising `save_*` call
      raises (inside the graph: `tool_failed`).
    - `commission_schedule`: commission, board and projected signature dates and `expired`, never a weight.
    - `what_if_evaluation`: the cap echoed in the summary, changed lots (`old_display` to `new_display`) and
      `saved_by_risk`; expected expirations formatted by code to one decimal with « (simulé) ».
    - `current_alerts`: due date, days left, level, rule kind (and « à confirmer » when `rule_status` is
      `to_confirm`), and « alerte <id> » when a stored alert matches.
    - `open_portfolio`: the count per open status, in the summary.
  - `code_answer.py`: `TEXTS[key][lang]` for the headers (`fallback`, `no_model`, `rejected`), `data_unavailable`
    and `draft_prepared`; `render(output, language, header_key) -> str`; `output_from_facts(facts) ->
    BriefingOutput` (tool facts: path `summary`, then `items.line` in token order; user facts ignored).
- **Tests** (monkeypatch the `proc_or` / `proc_contracts` contract functions with invented objects; one smoke
  test runs the real `proc_or` on the synthetic dataset with `OR_SETTINGS = ORSettings(n_runs=100)`):
  - `test_tool_signatures_match_skeleton_convention`: for each tool, call it the way
    `modules/agent/tools.py:155` does (`func(**{name: getattr(validated, name) for name in model_fields})`) and
    get a `BriefingOutput`;
  - `test_at_risk_threshold_boundary`: risk `0.5` listed, `0.4999` not, an `expired` lot at any risk listed, a
    `risk=None` open lot listed as « non calculable »;
  - `test_published_tender_without_opening_is_listed_not_computable`: monkeypatch
    `modules.proc_contracts.contract.list_tenders` with invented lots including a `published` lot without
    opening or J120, run the real `proc_or` (`n_runs=100`); `lots_at_risk` returns, the incomplete lot has a
    « non calculable » line with no digit other than its lot label, the other tenders keep their risk lines; if
    `open_lot_risks` does not raise on that input, the test still passes and asserts the same lines;
  - `test_missing_json_source_raises_inside_tool_only`: point the JSON repository at an empty temporary
    directory (monkeypatch `get_settings().clean_dir` the way existing `proc_contracts` tests do, or monkeypatch
    `list_tenders` / `open_lot_risks` to raise `FileNotFoundError`); `lots_at_risk` raises `FileNotFoundError`;
  - `test_blocking_step_prefers_remaining_bottleneck` (then `current_step`, then « non déterminée », including
    when `tender_risk` raises);
  - `test_order_and_cap`: 12 computed at-risk lots give 10 lines in order plus the code line « Non listés : 2
    marchés à risque ; 0 lot non calculable »; 0 lots give a summary and no line;
  - `test_uncomputable_line_survives_the_cap`: ten computed at-risk lots plus one non-computable lot give the
    non-computable line first, then the ten computed lines, and no line is cut;
  - `test_uncomputable_lines_grouped_past_bound`: 151 non-computable lots over 20 tenders give 20 grouped lines,
    none dropped;
  - `test_simulated_label_is_carried_in_every_risk_line`, `test_summary_states_simulation`, Arabic label
    replacement;
  - `test_outputs_carry_no_confidential_field`: an invented awardee, amount and object never appear in any
    tool's `model_dump_json()`;
  - `test_save_line_carries_action_value` parametrised over (`sign_within` days, `report_by` date,
    `commission_session` date, `board_session` date) × (`fr`, `ar`): the ISO date or the days appear in the line;
    an action missing its value gives « date non précisée »;
  - `test_unknown_tender`, `test_alert_stored_id_attached`, `test_alert_to_confirm_labelled`,
    `test_schedule_has_no_weight`, `test_what_if_echoes_the_cap`, `test_save_alternatives_are_recommendations`;
  - every label map covers its source literal (`TenderStatus`, `Lever`, `SaveStatus`, step fields) in `fr` and `ar`;
  - `test_code_answer.py`: render in `fr` and `ar`; `output_from_facts` round-trips a `BriefingOutput` through
    invented `Fact` objects; user facts are ignored.
- **Done when:** `pytest modules/proc_assistant/tests/test_tools.py modules/proc_assistant/tests/test_code_answer.py -rs`
  and `lint-imports` are green.

### U3b: Tools amendments (after the U3 build)

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U3
- **Files:** `platform/modules/proc_assistant/tools.py`, `platform/modules/proc_assistant/labels.py`,
  `platform/modules/proc_assistant/tests/test_tools.py`
- **Change:** build amendments A4, A5, A6 and A8 of the Design review, nothing else: counts of lots say « lots »
  (`fr`) and use the Arabic word for lot (`ar`), never « marchés »; in `ar`, each save alternative (French text from
  `proc_or`) is prefixed by « توصية للتأكيد (النص بالفرنسية) : » and keeps its lot so identical texts stay distinct;
  `list_stored_alerts` raising is caught (the alert lines then carry no stored id); in `lots_at_risk`, the blocking
  step reuses the `TenderRisk` already obtained for that tender (per-tender path) and `tender_risk` is called at
  most once per tender per tool call. Signatures, models and constants are unchanged.
- **Tests:** `test_counts_say_lots` (`fr` and `ar` summaries of every tool with counts contain the lot word and not
  « marchés » for a count); `test_arabic_alternative_is_labelled_french_recommendation`;
  `test_stored_alerts_failure_is_tolerated` (`list_stored_alerts` raising: `current_alerts` returns lines without
  an id); `test_tender_risk_called_once_per_tender` (spy: 10 at-risk lines over 4 tenders give 4 calls; the
  per-tender path gives one call per open tender and none extra for the step). The existing 65 tests stay green.
- **Done when:** `pytest modules/proc_assistant/tests/test_tools.py modules/proc_assistant/tests/test_code_answer.py -rs`
  and `lint-imports` are green.

### U4: Language resolution

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1
- **Files:** `platform/modules/proc_assistant/languages.py`, `platform/modules/proc_assistant/tests/test_languages.py`
- **Change:** `Resolved(reply_language: ReplyLanguage, agent_language: Literal["fr", "ar"], question: str)`;
  `resolve(question: str | None, override: ReplyLanguage | None) -> Resolved` per Approach step 2 (`detect`
  with `level="confidential", use_model=False`; Arabizi converted with `arabizi_to_arabic(...,
  level="confidential", refine=False)`). With no question, `question` is `""` (U6 substitutes the topic text).
- **Tests:** French, Arabic (MSA), Tunisian in Arabic script, Arabizi (converted, `aeb`, `ar` agent language,
  no Latin digit-letters left in the converted question), an English question gives `fr`, an override wins over
  detection, detection is called with `use_model=False` and `level="confidential"` (spy). If
  `modules/language/tests/test_inference_wiring.py` is red, rerun before investigating (known intermittent).
- **Done when:** `pytest modules/proc_assistant/tests/test_languages.py -rs` and `lint-imports` are green.

### U5: Agent spec and task registration

- **Module:** `platform/modules/proc_assistant`, `platform/modules/inference`
- **Depends on:** U3
- **Files:** `platform/modules/proc_assistant/briefing.py`, `platform/modules/proc_assistant/tests/test_spec.py`,
  `platform/modules/proc_assistant/tests/test_registry_tasks.py`, `platform/modules/inference/registry.yaml`
  (append three lines at the end of `tasks:`; nothing else)
- **Change:**
  - `registry.yaml`: `{task: proc.briefing_route, operation: decide, priority: live, model: ollama.chat}`,
    `{task: proc.briefing_bind, operation: decide, priority: live, model: ollama.chat}`,
    `{task: proc.briefing_draft, operation: generate, priority: live, model: ollama.chat}`. No fallbacks.
  - `briefing.py`: `ROUTE_TASK`, `BIND_TASK`, `DRAFT_TASK` constants; `TOPIC_QUESTIONS[topic][fr|ar]`
    (code-written, digit-free); `build_spec(reply_language, topic=None) -> AgentSpec` with the routes of the
    Approach table in that order (only the topic's route when `topic` is given), one `ToolSpec` per tool
    (`func` = the `tools.py` function, `input_model` = its input model, `level="confidential"`,
    `context_params=["language"]`, `opaque_fields=["summary", "items.line"]`,
    `required_fields=["summary", "items.line"]` on every tool (required applies per issued fact, build amendment
    A1), `labels` `fr`/`ar` for both paths, digit-free descriptions),
    `max_redrafts=1`, `texts` `fr`/`ar` for every `TEXT_KEYS` entry, the fixed replies of `reminder_help` and
    `out_of_scope` in `fr` and `ar`, and a system prompt (`fr` base; `aeb` variant asking for Tunisian in Arabic
    script) that says: write only words; place each token once; never write a number, a count, a unit, a
    quantity in words, « un » or « une » before a counted thing, a word such as « plusieurs » or « tous », or a
    word between two tokens; the counts are in the summary token; risks are simulated, never call them measured.
    Digit-free.
- **Tests:** `test_spec.py`: `build_spec` succeeds for `fr`, `ar`, `aeb`, with and without each topic (the
  skeleton's validators run at construction); one route when a topic is given; no tool name contains a
  `FORBIDDEN_TOOL_WORDS` entry; every tool is `confidential`, `effect == "read"`; every route except the two
  fixed replies has exactly one tool; each `ToolSpec.func` accepts exactly the field names of its input model
  (`inspect.signature`). `test_registry_tasks.py` (pattern of `modules/language/tests/test_registry_tasks.py`):
  the three tasks exist with the right operation and priority; `test_briefing_tasks_reach_only_local_models`:
  every model of each chain has a provider in `LOCAL_PROVIDERS` and `to_confirm` true; the shipped model list
  is unchanged.
- **Done when:** `pytest modules/proc_assistant modules/inference/tests/test_registry.py -rs` and
  `lint-imports` are green.

### U6: Service orchestration and reminder

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U2b, U3, U3b, U4, U5
- **Files:** `platform/modules/proc_assistant/service.py`, `platform/modules/proc_assistant/tests/test_service.py`,
  `platform/modules/proc_assistant/tests/test_reminder.py`
- **Change:** implement `service.brief(request, *, actor_id, actor_roles)` per the Approach "Request flow" (keep
  `health` from U1). Import `modules.agent.contract` as a module object (`agent`) so tests can replace
  `agent.run`. Map `DraftNotFound` to `ReminderAlertNotFound`, `DraftRejected` to `ReminderRejected`. The direct
  `lots_at_risk` call sits in `try/except Exception`. Log on logger `proc_assistant` the outcome, route, problem
  kinds and exception class names only.
- **Tests:**
  - `test_service.py` (replace `agent.run` with a stub returning hand-built `AgentReply` objects): `answered` +
    clean text delivered with `model_written=True`; `test_rejected_answer_is_the_code_answer` (`answered` + a
    number word gives `code_answer`, text equal to `code_answer.render(...)` of the facts,
    `grounding_problems == ["number_word"]`); `fallback` gives the code answer; `unavailable` with `route=None`
    calls `lots_at_risk` and gives the `no_model` header; `test_missing_json_source_without_model_gives_tool_failed`
    (`unavailable` with `route=None` and `lots_at_risk` raising `FileNotFoundError`: outcome `tool_failed`, the
    code text, no exception); `test_direct_call_exception_is_bounded` (same with `TypeError`, `RuntimeError`);
    `unavailable` with a route passes the skeleton text; `needs_input` passes through;
    `test_run_is_called_at_confidential_level` (the stub records `request.level == "confidential"` and the
    context language); a topic-only request sends the topic question; an Arabizi question reaches `run`
    converted; logs carry no question text (caplog).
  - `test_reminder.py` (`monkeypatch.setattr(modules.proc_contracts.contract, "list_stored_alerts", ...)` with an
    invented `StoredAlert`, as `modules/proc_drafts/tests/test_service.py:189` does):
    `test_reminder_is_a_pending_draft` (status `pending`, label « projet à valider », `decided_by` None,
    outcome `draft_prepared`, `agent.run` not called); the same alert twice returns the same draft id;
    `test_multi_role_account_with_one_editor_role_is_allowed` (`{"finance", "procurement_officer"}`);
    `test_reading_roles_only_are_refused` (`{"finance"}`, `{"evaluation_member", "technical"}`:
    `ReminderNotAllowed`, `list_drafts()` empty); unknown alert gives `ReminderAlertNotFound`; resolved alert
    gives `ReminderRejected`; `test_module_never_calls_a_deciding_function` (AST walk of every `.py` under
    `modules/proc_assistant/` except `tests/`: no attribute or name `validate_draft`, `discard_draft`,
    `edit_draft`, `render_document`, `acknowledge_alert`, `sync_alerts`, `record_event`, `replace_all`, and no
    identifier containing a `FORBIDDEN_TOOL_WORDS` entry as a whole word).
- **Done when:** `pytest modules/proc_assistant -rs` and `lint-imports` are green.

### U7: HTTP route and app wiring

- **Module:** `platform/modules/proc_assistant`, `platform/app`
- **Depends on:** U1 (health is unconditionally `ok`, so `test_api.py` passes without U5)
- **Files:** `platform/modules/proc_assistant/adapters/__init__.py`,
  `platform/modules/proc_assistant/adapters/http.py`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_briefing.py`, `README.md`
- **Change:**
  - `adapters/http.py`: `router = APIRouter(tags=["assistant"])`; `POST /assistant/briefing`, body
    `BriefingRequest`, response `BriefingReply`, user from `request.state.user` (pattern of
    `modules/proc_execution/adapters/http.py`), calls `contract.brief(body, actor_id=user.id,
    actor_roles=frozenset(user.roles))`; `ReminderNotAllowed` to 403, `ReminderAlertNotFound` to 404,
    `ReminderRejected` to 409, with French messages and no value.
  - `app/api.py` (append only): import the router; add it to the router tuple (`api.py:48-49`); add
    `"proc_assistant"` to `MODULES` (`api.py:25`).
  - `app/access.py` (append only): `("POST", "/assistant/briefing"): READ_TENDERS`; add `"proc_assistant"` to
    `_HEALTH_MODULES` (`access.py:28`).
  - `app/tests/test_access.py`: add the route to `BUSINESS_ROUTES` and `LITERAL_MATRIX`, `"proc_assistant"` to
    `_HEALTH` (`:169`), and the count (`:221`): first term `17` to `18` (one more health route), append `+ 1`
    (the briefing route). The unmerged #48 branch adds `LEGAL_ROUTES`, three `LITERAL_MATRIX` entries and
    `+ 3` on the same line, and #50 residual also touches it: a textual conflict is expected at rebase; keep
    every term.
  - `README.md` (root): one row in the module status table and one row in the endpoint table (French).
- **Tests:** `test_api_briefing.py` (monkeypatch `modules.proc_assistant.service.brief` with a stub that records
  its arguments, so no inference runs and the test does not depend on U6): `director_general`,
  `procurement_officer` and `evaluation_member` get 200 for a question; the stub receives
  `actor_roles == frozenset(user.roles)` for a multi-role account; `super_admin`, `dalila_admin`, `afi_agent`,
  `legal_admin` get 403; no session gets 401; a stub raising `ReminderNotAllowed` gives 403,
  `ReminderAlertNotFound` 404, `ReminderRejected` 409; a body with both `question` and `reminder_alert_id`
  gives 422; `GET /health/proc_assistant` answers `ok`; the existing `test_access.py` tests stay green.
- **Done when:** `pytest app/tests/test_access.py app/tests/test_api_briefing.py app/tests/test_api.py -rs` and
  `lint-imports` are green.

### U8: End-to-end tests through the real inference contract

- **Module:** `platform/app/tests`
- **Depends on:** U6, U7
- **Files:** `platform/app/tests/test_briefing_end_to_end.py`
- **Change:** a harness copied from `app/tests/test_agent_end_to_end.py:14-77` (temporary registry with the three
  `proc.briefing_*` tasks, `fake_model(..., clearance="confidential", decide_mode="verbalized")`, `FakeAdapter`
  scripted, `RecordingAdapter` to read prompts, autouse `clean_tracing`, `use_runtime`, `shutdown`). Routes are
  offered in the order of the Approach table, so `at_risk` is option `A` in the route decision. Invented
  `proc_or` results monkeypatched on `modules.proc_or.contract` so token numbering is fixed (with no number in the
  question, `summary` is `⟦F1⟧` and the lines `⟦F2⟧...`; assert the numbering once in a helper test). Memory
  drafts store (already set by `conftest.py`). API calls through `signed_in_client` from
  `modules/identity/testing.py`.
- **Tests:** `test_at_risk_answer_lists_risk_and_blocking_step` (route choice, valid draft; outcome `answered`;
  every line display in the text); `test_number_word_reply_is_replaced_by_code_answer` (French « Trois marchés »
  and Arabic « ثلاث صفقات » drafts); `test_unknown_tender_number_repeated_in_reply_is_rejected` (question « Où
  en est l'AO 999 ? », `tender_risk` returns `None`, draft « Le marché ⟦F1⟧ est signé. ⟦F2⟧ » repeating the user
  number with an invented status: outcome `code_answer`, `user_number_in_reply`);
  `test_unit_word_after_value_is_rejected`; `test_single_word_between_values_is_rejected` (U+00A0 around the
  word); `test_rejected_reply_is_never_delivered_in_part` (text equals the code answer; no word of the draft's
  own sentence present); `test_no_local_model_gives_code_answer_and_no_external_call` (registry maps the three
  tasks to an `http_model` only: outcome `code_answer`, the external adapter records zero calls, trace error
  `PolicyBlocked`; the same with a topic: route by code, draft blocked, code answer);
  `test_prompts_carry_no_confidential_value` (recorded prompts contain no digit and none of the invented awardee,
  amount or object strings); `test_questions_create_no_draft` (one question per route, including « prépare une
  relance pour l'alerte » routed to `reminder_help`; spies on `proc_drafts.contract.create_draft` and
  `reminder_from_alert` never called; `list_drafts()` empty);
  `test_arabizi_question_gets_tunisian_prompt_and_arabic_labels`; `test_reminder_through_the_api_is_pending`
  (`director_general`, invented stored alert, 200 with `draft.status == "pending"`);
  `test_reading_role_gets_briefing_but_not_reminder` (a `finance`-only account: a question gives 200, a reminder
  request gives 403 and `list_drafts()` stays empty); `test_portfolio_summary_only_answer_is_accepted` (topic
`portfolio`, a tool output with no line, a draft showing only the summary token: outcome `answered`);
`test_reply_omitting_a_line_is_replaced` (a valid-looking draft that leaves out one issued line: outcome
`code_answer` with `missing_tool_fact` or the skeleton's own `missing_required` fallback, whichever fires first).
- **Done when:** `pytest app/tests/test_briefing_end_to_end.py -rs`, then the full `pytest -rs` and
  `lint-imports` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, package, migration and linter entry everyone imports |
| 2 | U2a, U3, U4, U7 | Each needs only U1 (U7's health check passes because health is unconditionally `ok`); files are disjoint (lexicon/numerals/number_forms/test_numerals; tools/labels/code_answer; languages; adapters + app files + README) |
| 3 | U2b, U3b, U5 | U2b needs U2a's `numerals`; U3b and U5 need U3 (U5 uses only U3's unchanged signatures); files are disjoint (grounding and its two tests; tools, labels, test_tools; briefing, its two tests, registry.yaml) |
| 4 | U6 | Needs U2b, U3, U3b, U4, U5 |
| 5 | U8 | Needs the real service (U6) and the route (U7) |

Between waves every commit keeps `pytest app/tests -rs` green: after U1 the module exists outside `MODULES`;
after U7 it is in `MODULES` with an `ok` health and a route whose tests stub `service.brief`; `service.brief`
raises `NotImplementedError` only until U6, and no test calls it unstubbed before U8.

## Test strategy

Three points of truth: the guarantees G1 to G16, the named tests, the code. Module tests (U1 to U6) are pure or
use monkeypatched contracts and the memory drafts store; they never start an inference runtime.
`app/tests/test_briefing_end_to_end.py` goes through the real `inference` contract, gate and meter with the fake
adapter, so the data-level guarantee is proven by the real gate, not by a stub. The number-word tests are
generators written from the grammar (Arabic, Tunisian, Arabizi, French), independent of `lexicon.py`, so a gap in
the stem table fails a test; the allow-list sentence test measures over-rejection so that it cannot grow
silently. No test needs AFI data: tools are fed invented
`proc_or` / `proc_contracts` objects, and the smoke and incomplete-lot tests run real `proc_or` on invented lots.
Nothing is skipped (CI sets `AFI_TESTS_FORBID_SKIPS=1`), and nothing needs PostgreSQL except the existing
integration health test (no table; the stored alert is monkeypatched).

Commands from `platform/`: `lint-imports`; `pytest modules/proc_assistant -rs`;
`pytest app/tests/test_access.py app/tests/test_api_briefing.py app/tests/test_briefing_end_to_end.py app/tests/test_api.py -rs`;
`pytest modules/inference/tests/test_registry.py -rs`; then `pytest -rs`.

Not covered deterministically: how often a real local model writes a reply that passes the check (the strict
lexicons will reject many natural replies; the code answer covers every rejection), and the quality of the
Tunisian wording.

## Edge cases

- No open lot, or no lot at risk: a summary and no line; the model text needs only the summary token.
- More than `MAX_LINES` computed at-risk lots: ten computed lines and a code line with the counts left out.
- Non-computable lots: always listed, first, never cut; above 150 they are grouped one line per tender.
- Risk exactly `0.5`: listed. Expired lot below the threshold: listed.
- Open lot without opening or J120: `open_lot_risks` raises; per-tender path; that tender's open lots listed
  « non calculable », others keep their risk. Every tender failing: every open lot « non calculable ».
- Missing JSON source: inside the graph `tool_failed`; without a model, `tool_failed` with the code text.
- Tender with no critical path for the lot, or `tender_risk` raising for the step: « étape non déterminée ».
- Unknown tender number: summary « AO <n> : marché introuvable », no line; the model may not repeat the number.
- Two lots with equal risk display: lines differ by lot label, so tokens stay distinct.
- Question with a number the user typed that no tool consumes: echoing it is rejected (`user_number_in_reply`).
- Separators: U+00A0, U+202F and newline count as gaps in every adjacency rule; a punctuation mark breaks it.
- `un` / `une` before a non-counted noun (« une synthèse »): accepted. Before a counted noun or next to « seul »
  and the other adjacent words: rejected.
- Arabizi with digit-letters: converted before masking; reply in Tunisian, Arabic script.
- Save action without its expected `on` or `days`: « date non précisée ».
- Reminder on a JSON store: `list_stored_alerts` is empty, so `ReminderAlertNotFound` (404). The same alert
  asked twice: the same pending draft. A resolved alert: 409. Multi-role account with one editor role: allowed.
- Request with a `topic` that needs a number (`tender`) and no number in the question: `needs_input`.
- Route call blocked (no local model) on a question about another topic: the at-risk code answer, with a header
  saying no model was available.
- Question of exactly 4000 characters accepted, 4001 refused (422).

## Project rules

- **Numbers from code.** Every figure and every count is inside a code-built opaque fact from `proc_or` /
  `proc_contracts`; the skeleton keeps digits out of the model; the grounding check rejects the word forms,
  counting articles and vague quantifiers. The at-risk threshold is a code constant labelled internal.
- **Humans decide.** Tools are reads; the reminder is a pending draft created by code on an explicit request,
  limited to accounts holding a draft editor role; nothing is validated, sent or notified (G7 to G9).
- **Data protection.** Confidential level on the question and every tool; tasks registered on the local model
  only; no bidder name, amount or estimate in any tool output; personal data is refused by `inference` for any
  model (skeleton README); every model call goes through `inference` by task name via the skeleton.
- **Citations and labels.** Alert lines carry the rule kind (legal, contractual, internal, recommendation) and
  « à confirmer » for a `to_confirm` rule; save alternatives are labelled recommendations to confirm. Legal
  citations by article are the legal assistant's work (#49).
- **Languages.** User-facing text in French and Arabic (Tunisian replies in Arabic script); right-to-left
  rendering is the screen's job (no screen here).
- **Simulated results.** Every risk keeps its « simulé » label inside its fact; the summary says so; a reply
  calling it measured is rejected.
- **Module boundaries.** `proc_assistant` imports only `modules.<x>.contract` (agent, proc_or,
  proc_contracts, proc_drafts, language, inference) and `kernel`; the fake adapter is used only from `app/tests`.

## Interaction surface

- **Contracts consumed, unchanged:** `modules.agent.contract.run` (`contract.py:459`) and `WHITESPACE_OK`
  (`:38`), `proc_or.contract` functions (`:327-364`), `proc_contracts.contract` (`:113`, `:284`, `:369`),
  `proc_drafts.contract` (`:154`, `:33`), `language.contract` (`:106`, `:124`), `inference.contract`
  `LOCAL_PROVIDERS`, `identity` `User.roles` (read from `request.state.user` in the adapter). No other module
  consumes `proc_assistant`.
- **Shared files (append only):** `pyproject.toml` (U1), `registry.yaml` (U5), `app/api.py`, `app/access.py`,
  `app/tests/test_access.py`, `README.md` (U7). #48 (unmerged) appends `legal_router`, three POLICY lines,
  `LEGAL_ROUTES`, three matrix entries and `+ 3`; #50 residual appends to `access.py` and `test_access.py`:
  textual merge expected on the pinned count line.
- **Schema:** schema `proc_assistant` created empty by the root migration; `test_migrations_all.py` derives its
  expectation from the owner list (`kernel/tests/test_migrations_all.py:33`), no edit.
- **Roles:** `POST /assistant/briefing` for `READ_TENDERS` (procurement officer, committee secretariat,
  evaluation member, technical, finance, director general); the reminder part further limited to accounts with
  at least one `EDITOR_ROLES` role; others 403, no session 401.
- **Events and jobs:** none read or written; the daily alert sync is not triggered (`sync_alerts` is a write and
  is banned by the AST test).
- **Screens:** none. #88 (audio briefing) and the dashboard can call `brief` with a `topic` to route without a
  model.
- **Cost:** `at_risk` runs one `open_lot_risks` pass and one `tender_risk` per listed tender (at most ten), with
  `proc_or` defaults (10 000 draws, fixed seed); on an incomplete portfolio, one `tender_risk` per open tender.

## Risks and open questions

- No `BLOCKING` question. Blockers #12 and #5 are closed; #50 is open for its residual only, and
  `reminder_from_alert` (`proc_drafts/contract.py:154`) is on `main`, which is the contract this plan uses.
- Follow-up issue to file (upstream defect, not fixed here): `proc_or.open_lot_risks` raises `TypeError` for the
  whole portfolio when one open lot lacks its opening date or J120 (`proc_or/risk.py:80-89`), instead of
  returning that lot with `risk=None` and a flag. Proposed title: "Rassed: open-lot risk must not fail the
  portfolio on a lot without opening or J120". This plan works around it per tender.
- Residual, accepted by ruling: `un` / `une` / `a` / `an` before a noun outside `COUNTED_NOUNS`, `UNIT_WORDS`
  and `COUNT_ADJACENT` is accepted. A model can still state a wrong qualitative claim around correct tokens
  (« le marché est sauvé »), though every line and the summary are required to appear.
- Residual: the strict lexicons make many natural model replies fall back to the code answer; accepted by ruling
  (over-rejection preferred), and measured by `test_grounding_allow.py`.
- Residual (ruling of round 2): a number written in a form the stemmer does not know (an unlisted spelling, a
  dialect form outside the table, a rare compound) can pass the check. The reply still cannot change a figure a
  tool returned: every tool value is an opaque code-built fact that the skeleton renders unchanged, and the
  counts the DG needs are in the code-built summary.
- Residual: `proc_or`'s French texts (`SaveAction.description`, alternatives) are not used in Arabic; Arabic save
  lines are built from the action fields, and alternatives are shown in French replies only.
- Residual: the question's own wording (a name typed by the user) is not pseudonymised by this module; it goes
  only to a local model.
- Non-blocking: on hosting without a local model every briefing is the code answer (the ruling's fallback).
- Latency (build amendment A8): `at_risk` runs one `open_lot_risks` pass and at most one `tender_risk` per tender
  among the shown lines (at most ten; one per open tender on the per-tender path), each rebuilding a `proc_or`
  context with the default 10 000 draws. No time bound is added in this issue (`proc_or` is synchronous and cannot be
  cancelled safely) and the draws are not lowered for the agent path (a different `n_runs` would show a different
  risk from the dashboard for the same lot). Follow-up issue to file: "Rassed: one proc_or call returning risk and
  blocking step for many lots in one context", which removes the per-tender calls.
- Non-blocking: #111 (intermittent language wiring tests) can turn a run red without relation to this work.
- Open blocker issues: #50 (open, residual only).

## Verification

1. From `platform/`: `lint-imports`, `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`.
2. Real path: `docker compose up`, sign in as the Director General, `POST /assistant/briefing` with
   `{"question": "Quels marchés sont à risque ?"}`: with no local model, `outcome = "code_answer"` and one line
   per at-risk or non-computable lot with « (simulé) » or « non calculable »; with `{"topic": "at_risk"}` the
   same; with `{"reminder_alert_id": <id of a stored alert>}` on the database store, a `pending` draft that
   appears in `GET /drafts`, unvalidated; the same request as a finance-only account gives 403.
3. Regression signs: a reply with `model_written=True` containing a number word, a counting `un`/`une` or a
   vague quantifier; any `create_draft` audit row without a `reminder_alert_id` request; a briefing task in
   `registry.yaml` chained to `lunaroute.*`; a 500 from the route.

## Out of scope

Screen, voice and audio briefing (#88, #91, dashboard issues); legal citations and the legal assistant (#49);
conversation memory; per-sentence labels; changes to the skeleton, `proc_or` or `proc_contracts`; triggering
`sync_alerts`; an Arabic translation of `proc_or` texts.

## Design review

Round 1: audit and red team on Codex (`gpt-6.1-sol`, effort `max`), both read-only, both with probes against the
real skeleton. Decision-maker rulings 1 to 9 on the findings are binding and applied here.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - *Blocker (both): numeric words explicitly allowed* (`un`, `une`, `واحد` accepted; « Un seul marché
    supplémentaire est bloqué » and « Délai restant : une semaine » passed). Now: every Arabic, Tunisian and
    Arabizi form of "one" is a numeral (ruling 1a); `un` / `une` / `a` / `an` / `one` are rejected in a counting
    context defined by the closed lists `COUNTED_NOUNS`, `UNIT_WORDS` and `COUNT_ADJACENT` (ruling 1b); vague
    quantifiers are always rejected (ruling 1c), which is safe because every count is in the code-built
    summary; ordinals `premier` / `اول` moved into `NUMBER_WORDS`. G2, G3, G4 with the named tests, including the
    three ruling sentences.
  - *Blocker (both): no-break spaces bypass the adjacency checks* (`WHITESPACE_OK` includes U+00A0 and U+202F).
    Now: `SEPARATORS` = `WHITESPACE_OK` ∪ Unicode `Zs` ∪ tab, newline included, for every adjacency rule
    (ruling 2); G5 tests parametrised over U+0020, U+00A0, U+202F and newline.
  - *Blocker (red team): a user number bound to a tool call was allowed even when the tool answered "not
    found"*. Now: a user fact located in the reply is always rejected (`user_number_in_reply`), because no tool
    output here is a bare number; the tender asked about is named only through a code line (ruling 3). G1,
    test `test_unknown_tender_number_repeated_in_reply_is_rejected`.
  - *Major (both): the adapter read `user.role`, which does not exist* (`identity/contract.py:45`, `roles:
    list[Role]`). Now: the adapter passes `frozenset(user.roles)`, the contract takes `actor_roles`, and a
    reminder needs at least one editor role (ruling 4). G9 with multi-role and reading-only tests.
  - *Major (audit): tool functions took one `params` argument, but the skeleton calls them with expanded keyword
    arguments* (`agent/tools.py:155`; probe gave `ToolFailure('TypeError')`). Now: exact signatures listed in
    the Approach (ruling 5), plus `test_tool_signatures_match_skeleton_convention` and a signature check in
    `test_spec.py`.
  - *Major (audit): U7 needed U5 because `test_api.py` requires `ok` health and health was `degraded` until the
    tasks were registered.* Now: health is unconditionally `ok`; registration is checked by
    `test_registry_tasks.py` (ruling 6). Waves unchanged and green at every boundary.
  - *Major (red team): the direct no-model call to `lots_at_risk` sat outside any exception boundary, and an open
    lot without opening/J120 makes `proc_or` raise `TypeError` (`risk.py:80-89`), a missing JSON file raises
    `FileNotFoundError` (`json_files.py:18`).* Now: the direct call is inside `try/except` ending in
    `tool_failed` with a code text; `lots_at_risk` falls back per tender and lists every non-computable lot
    with « risque non calculable : données manquantes »; `proc_or` and `proc_contracts` unchanged and the
    upstream defect recorded as a follow-up (ruling 7). G13, G14 with the two named tests.
  - *Major (red team): Arabic save proposals dropped the action dates* (`save.py:70-76` stores `on` for three
    levers, `days=None`). Now: save lines are built by code from `lever` / `on` / `days` in both languages
    (ruling 8). G15, test per lever and language.
- **Raised and rejected:**
  - *Minor (audit): U1 (eight files) and U7 (seven files) exceed about five touched files.* Kept as they are by
    ruling 9: U1's extra files are scaffolding (`__init__.py`, migration, empty `tests/__init__.py`, one line in
    `pyproject.toml`), U7's are one-line appends to shared files; each fits one context window.
- **Could not be checked:** the future implementation and tests (they do not exist yet); live-model behaviour and
  database execution; whether `proc_or.tender_risk` raises or returns for a tender whose lots are all incomplete
  (the plan handles both).

Round 2 (last round): audit and red team on Codex (`gpt-6.1-sol`, effort `max`), read-only, with probes.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed (by the decision-maker's ruling of round 2, last comment on the issue):**
  - *Blocker (both): Arabic number forms escape the whole-word lookup* (`مائتان`, `ثلاثمائة`, `يوما واحدا`,
    `وبثلاثة` all passed the skeleton and the planned check). Now: Arabic and Tunisian numerals are detected by
    stem after normalisation (hamza carriers unified, standalone `ء` kept), repeated proclitic stripping and one
    ending strip, with a per-stem mode (exact or contained, with a tested allow-list) given in the stem table;
    compounds written as one word are caught by containment; Arabizi gets the same treatment. Tests are
    generators over a wide range (Arabic, Tunisian, Arabizi, French), the four reviewer examples are named tests,
    and an allow-list sentence test measures over-rejection. The grounding unit is split into U2a (lexicon,
    stemmer, generator tests) and U2b (placement and adjacency); waves re-derived (U2b moves to wave 3 beside U5).
  - *Major (red team): non-computable lots disappear at the cap* (eleventh line cut). Now: « non calculable »
    lines come first and are never cut; computed lines are capped at ten with a code line stating the counts left
    out per kind; above 150 non-computable lots, they are grouped per tender, still never dropped. Named test
    `test_uncomputable_line_survives_the_cap`.
  - *Residual stated (ruling 4):* a number in a form the stemmer does not know can pass; the reply still cannot
    change a figure a tool returned (Risks).
- **Raised and rejected:** none.
- **Could not be checked:** the future implementation and tests; the exact over-rejection rate of a real local
  model's replies under the stemmer (measured only on the fixed allow-list sentences).

Build amendments (during wave 2, after the U3 build; no audit round spent, the cap being reached):

- **A1, required facts with no occurrence: no change to `required_fields`.** Checked in the skeleton: a fact is
  required only when issued at a required path (`placeholders.py:257`), and the validator checks only issued
  required tokens (`graph.py:286`, `placeholders.py:346-348`); a tool with no line issues only its summary, and a
  summary-only draft is valid. Added: grounding problem `missing_tool_fact` (every issued tool fact must appear),
  guarantee G17, tests in U2b and U8.
- **A2, caps on every list: accepted.** Save results, schedule assignments, what-if lines and alerts capped at
  `MAX_LINES` with a code-written « Non listés » line, as for `lots_at_risk`.
- **A3, non-computable order by (tender number, lot index): accepted** (numeric, not string).
- **A4, counts: corrected.** A count of lots must say « lots » (Arabic: the word for lot), never « marchés »; the
  Arabic colon style is accepted. Fixed in U3b.
- **A5, French save alternatives in Arabic replies: accepted with a label.** They stay (useful to the DG), each
  prefixed in Arabic as a recommendation to confirm whose text is in French. Fixed in U3b.
- **A6, stored alert id optional: accepted**; a raising `list_stored_alerts` is tolerated. Test in U3b.
- **A7, what-if lists changed lots only, one decimal with a period: accepted.**
- **A8, cost: no time bound and no lower draws in this issue**; `tender_risk` called at most once per tender per
  tool call (U3b); the latency and its follow-up issue are recorded under Risks. No reply label is needed since
  the figures are unchanged.
- New unit U3b (wave 3, beside U2b and U5); U6 now depends on U3b.
