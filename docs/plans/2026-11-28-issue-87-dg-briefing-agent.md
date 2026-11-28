# Rassed: Director General briefing agent ("what is at risk?")

- **Issue:** #87 (kata `5c9b`)
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** new `platform/modules/proc_assistant`; append-only edits to `platform/pyproject.toml`,
  `platform/modules/inference/registry.yaml`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `README.md`
- **Plan item:** `docs/PLAN.md:155` (R1-08 Agent); merged plan "Should, day 2", demo 0:30
- **Base:** `origin/main` at `6375b15`; branch `issue-87-dg-briefing-agent`
- **Date:** 2026-11-28

## Context

The Director General asks short questions ("chnowa el marchés elli fi khatar?", "quels marchés sont à risque ?")
and needs a short answer in French, Arabic or Tunisian that lists the at-risk tenders with their risk and the
step that blocks them. Every figure must come from code: the offer-expiry risk from `proc_or`, the deadlines and
alerts from `proc_contracts`. The LLM only writes the words around those figures. If the LLM writes a figure
that no tool returned, or cannot be reached, the DG still gets a correct answer built by code.

The agent skeleton (`platform/modules/agent`, PR merged on `main`) already guarantees that no digit reaches a
model and that the digits of a tool value cannot change in the reply. It leaves three gaps to product agents
(issue comment of the skeleton author; `platform/modules/agent/README.md:124`): a number written out in words,
a unit-like word placed after a value, and a single word placed between two values. This issue closes those
gaps for its own replies with a grounding check, adds read-only tools over `proc_contracts` and `proc_or`, and
lets a person ask for a reminder draft on a named alert, which waits in the trust gate as « projet à valider ».

The scope ruling on the issue (last comment) is binding: skeleton unchanged; read-only tools; own grounding
check with code-built fallback, never a partial reply; reminder by code outside the graph, only on an explicit
request naming the alert; confidential data level (local model only, code fallback when none); French, Arabic
and Tunisian through `language`; one contract function and one API route; task names registered with model ids
`to_confirm`. No screen, no voice. The repository is public: tests invent their tenders.

## Current state

Agent skeleton (`platform/modules/agent`):

- `platform/modules/agent/contract.py:459` `run(spec, request) -> AgentReply`; a product agent imports
  `modules.agent.contract` only (`README.md:5-6`).
- `contract.py:450` `AgentReply` exposes `text`, `outcome`, `route`, `facts`, `tool_calls`, `trace` only. It does
  **not** expose the tokenised draft, the fact spans in the text, the fallback lines or the language.
- `contract.py:187` `Fact`: `token`, `display` (unit already inside), `kind` in `number | date | identifier |
  span`, `source` in `user | tool`, `tool`, `path` (dotted, no list index), `value`, `required`,
  `sign_ambiguous`. Duplicate displays share one token; the first emission fixes `tool` and `path`.
- `contract.py:430` `ToolCallRecord.arguments`: parameter name to token (or `"context"`).
- `contract.py:253` `ToolSpec`: `effect` accepts only `"read"`; names containing a word of
  `FORBIDDEN_TOOL_WORDS` (`contract.py:51-53`) are refused; `opaque_fields` must be `str` leaves and become one
  `identifier` token each (the model never sees the text); `labels[path][lang]`; input parameters are `int`,
  `Decimal`, `date`, `str` or `Optional` of one; context values come from `AgentRequest.context`.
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
- `proc_or/contract.py:349` `tender_risk(n) -> TenderRisk | None`; `TenderRisk.critical_paths` holds
  `CriticalPathResult` (`:87`) with `remaining_bottleneck_step` (`:97`). This is the only "blocking step" source;
  `open_lot_risks` does not return it.
- `proc_or/contract.py:327` `save_tender(n, threshold=0.5)`, `:334` `save_all(threshold=0.5)` returning
  `SaveResult` (`:300`; status, current risk, options of `SaveAction` (`:281`: `lever`, `on`, `days`,
  French `description` at `:285`), French `alternatives` labelled `to_confirm`).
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

Inference and app:

- `platform/modules/inference/registry.yaml:19-25` `ollama.chat`: provider `ollama`, clearance
  `confidential` ("granted only for a local destination"), operations `[generate, stream, decide]`,
  `to_confirm: true`. `inference/contract.py:46` `LOCAL_PROVIDERS = {"ollama", "fake"}`; `:49`
  `TASK_NAME_PATTERN`. Tasks are one flow-mapping line each (`registry.yaml:34-41`).
- `platform/modules/inference/tests/test_registry.py:14` pins the model list exactly (do not add a model); tasks
  are a superset check; every chain model must be `to_confirm`.
- `platform/app/api.py:25` `MODULES` (health routes), `api.py:48-50` router tuple; `app/access.py:17`
  `READ_TENDERS` (includes `director_general`), `:22` `DRAFT_EDITORS`, `:28` `_HEALTH_MODULES`, `:65`
  `("POST", "/drafts/reminders"): DRAFT_EDITORS`; `app/tests/test_access.py:16` `BUSINESS_ROUTES`, `:169`
  `_HEALTH`, `:221` the pinned count `17 + 2 + 2 + 1 + 6 + 2 + 6 + 1 + 2 + 7 + 5 + 2`.
- `platform/pyproject.toml:65-75` independence contract lists every module by hand, ending
  `"modules.proc_execution", "modules.agent",` (`:73`).
- `platform/modules/agent/migrations/agent_0001_schema.py`: schema-only root migration; migrations are
  auto-discovered and `kernel/tests/test_migrations_all.py:33` builds its expectation from the owner list.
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
- No id on computed `Alert`; stored alerts exist only on the database store.
- No role check inside any contract function (roles live in `app/access.py`).
- No Arabic text in `proc_or` displays ("(simulé)") or `SaveAction.description` (French only).
- No detection of number words, unit-like words after a value, or a single word between two values.

## Approach

**Module.** A new module `platform/modules/proc_assistant` owns Rassed's product agents. It holds the briefing
agent now; the legal assistant (#49) will add `legal.py` (its own `AgentSpec` and tools over `proc_legal` and
`proc_rules` contracts) and one route beside the briefing route, reusing `grounding.py`, `languages.py` and the
fallback formatter of this module. Rejected: putting the agent in `proc_or` or `insights` (it crosses both
`proc_or` and `proc_contracts` and calls `proc_drafts`; `insights` is a dashboard view module), and one module per
agent (two copies of the grounding and language code). The module has no table: like `agent`, `SCHEMA = None`
and a schema-only root migration `proc_assistant_0001`.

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
writes the words around the lines. Lines are capped at `MAX_LINES = 10`; the summary states how many were left
out.

**Routes and tools** (route name = `BriefingTopic`; tool names avoid every forbidden word):

| Route | Tool | Input | Built from |
| --- | --- | --- | --- |
| `at_risk` | `lots_at_risk` | context `language` | `open_lot_risks`, then `tender_risk(n)` per listed tender for the blocking step |
| `tender` | `tender_status` | `tender: int` | `tender_risk(n)` |
| `save_tender` | `save_tender_options` | `tender: int` | `save_tender(n)` |
| `save_all` | `save_all_options` | context | `save_all()` |
| `schedule` | `commission_schedule` | context | `schedule(ScheduleRequest())` |
| `what_if` | `what_if_evaluation` | `evaluation_max_days: int` | `what_if(WhatIfRequest(changes=ORSettingsChanges(evaluation_max_days=...)))` |
| `alerts` | `current_alerts` | context | `list_alerts()`, plus the stored id from `list_stored_alerts()` when one matches `alert_key` |
| `portfolio` | `open_portfolio` | context | `list_tenders()` filtered on the open statuses |
| `reminder_help` | none (fixed reply) | | code text: a reminder is prepared only from the explicit reminder request naming an alert |
| `out_of_scope` | none (fixed reply) | | code text |

"At risk" means an open lot whose `risk >= AT_RISK_THRESHOLD = 0.5` (the same default as `save_all`, labelled an
internal threshold in the README) or whose flags contain `expired`. Order: risk descending (None last), then
`days_left` ascending, then `lot_id`. Blocking step: the lot's `remaining_bottleneck_step` from
`tender_risk(n).critical_paths`, else `current_step`, else the code text « étape non déterminée ». A lot whose
risk is None is not listed; the summary counts it as « risque non calculable ».

**Request flow** (`service.brief`):

1. If `reminder_alert_id` is set: refuse (`ReminderNotAllowed`) unless `actor_role` is in
   `proc_drafts.contract.EDITOR_ROLES`; call `reminder_from_alert(alert_id, created_by=actor_id)`; return outcome
   `draft_prepared` with a code-written text and `DraftRef(id, kind, status, label)`. No model call, no graph.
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
   - `answered`: run `grounding_problems(reply.text, reply.facts, reply.tool_calls)`. None: deliver the model
     text (`outcome="answered"`, `model_written=True`). Any: deliver the code answer built from the tool facts
     (`outcome="code_answer"`, `grounding_problems=[kinds]`). Never a mix.
   - `fallback` (draft refused, draft call blocked, no local model): deliver the code answer from the tool facts.
   - `unavailable` with `route is None` (the route call itself could not reach a local model): call
     `lots_at_risk` directly in code and deliver its code answer with the code header « aucun modèle local
     disponible ; voici les marchés à risque établis par le code » (`outcome="code_answer"`, `route="at_risk"`).
     With a route set (a bind decision failed): deliver the skeleton's code text with outcome `unavailable`.
   - `needs_input`, `out_of_scope`, `refused`, `tool_failed`: deliver the skeleton's code text as is.
6. Log outcome, route and problem kinds on logger `proc_assistant`; never text or values.

**Code answer.** `code_answer.render(output: BriefingOutput, language, header_key)` writes the header, the summary
and one `• line` per item. `code_answer.output_from_facts(facts, tool)` rebuilds the `BriefingOutput` from the
tool facts of `reply.facts` (path `summary`, then `items.line` in token order). Lines are unique by construction
(each starts with its lot label), so token sharing loses nothing.

**Grounding check** (`grounding.grounding_problems`, pure, returns sorted unique problem kinds):

1. Normalise the text (NFC). Locate fact displays leftmost-longest, a match bounded on both sides by a character
   that is not a Unicode letter or digit. Allowed facts: every `source="tool"` fact, and a `source="user"` fact
   only when its token is an argument of an `ok` tool call. A located disallowed fact: `user_number_not_used`.
2. Outside the located spans: any character of Unicode category `Nd` or `No`: `unmatched_digit`.
3. Words outside the spans (letter-and-mark runs; hyphen and apostrophe split words), normalised (casefold, Latin
   accents removed; Arabic: diacritics and tatweel removed, `أ إ آ ٱ` to `ا`, `ى` to `ي`, `ة` to `ه`, then one
   clitic prefix of `وال بال فال كال لل ال و ف ب ل ك` stripped when two letters remain): a word or bigram in
   `NUMBER_WORDS`: `number_word`; in `MEASURED_WORDS`: `measured_claim`.
4. For each located span: the next word, when only spaces or tabs separate it from the span, in `UNIT_WORDS`:
   `unit_after_value`; the previous word, same condition, in `SIGN_WORDS`: `sign_before_value`.
5. Two consecutive spans on the same line separated only by spaces or tabs and exactly one word:
   `word_between_values`.

Lexicons (`lexicon.py`, stored normalised; each listed entry has a test):

- `NUMBER_WORDS` French: `zero`, `deux` to `seize`, `vingt`, `trente`, `quarante`, `cinquante`, `soixante`,
  `septante`, `huitante`, `octante`, `nonante`, `cent`, `cents`, `mille`, `million(s)`, `milliard(s)`; ordinals
  `second(e)`, `deuxieme` to `dixieme`, `vingtieme`, `centieme`, `millieme`; `demi`, `moitie`, `tiers`,
  `quart(s)`, `double`, `triple`, `quadruple`, `dizaine(s)`, `douzaine(s)`, `quinzaine(s)`, `vingtaine(s)`,
  `trentaine(s)`, `centaine(s)`, `millier(s)`, `huitaine`; bigrams `pour cent`, `pour mille`. English: `two` to
  `twenty`, `thirty` to `ninety`, `hundred`, `thousand`, `million`, `billion`, `half`, `twice`, `percent`.
  Arabic (normalised): `صفر`, `اثنان`, `اثنين`, `اثنتان`, `اثنتين`, `ثلاث`, `ثلاثه`, `اربع`, `اربعه`, `خمس`,
  `خمسه`, `ست`, `سته`, `سبع`, `سبعه`, `ثمان`, `ثماني`, `ثمانيه`, `تسع`, `تسعه`, `عشر`, `عشره`, `عشرون`, `عشرين`,
  `ثلاثون`, `ثلاثين` and the other tens in both forms, `مائه`, `مئه`, `مئات`, `الف`, `الاف`, `مليون`, `ملايين`,
  `مليار`, `مليارات`, `نصف`, `ثلث`, `ربع`, `ضعف`, `اضعاف`, ordinals `ثاني`, `ثانيه`, `ثالث`, `رابع`, `خامس`,
  `سادس`, `سابع`, `ثامن`, `تاسع`, `عاشر`; duals `يومان`, `يومين`, `شهران`, `شهرين`, `اسبوعان`, `اسبوعين`,
  `سنتان`, `سنتين`, `عامان`, `عامين`, `مرتان`, `مرتين`; bigram `في المائه`. Tunisian: `زوز`, `ربعه`, `ثمنيه`,
  `ميه`, `ملاين`, `نهارين`, `جمعتين`; Arabizi: `zouz`, `tletha`, `thletha`, `khamsa`, `setta`, `thmanya`,
  `achra`, `ichrin`, `mya`, `alf`, `malyoun`.
- Deliberately absent (articles or common words): `un`, `une`, `premier`, `premiere`, `واحد`, `وحده`, `اول`,
  and `ثمن` (it means price). Tested as allowed.
- `UNIT_WORDS`: `jour(s)`, `journee(s)`, `semaine(s)`, `mois`, `an(s)`, `annee(s)`, `heure(s)`, `minute(s)`,
  `trimestre(s)`, `semestre(s)`, `ouvrable(s)`, `ouvre(s)`, `calendaire(s)`, `dinar(s)`, `dt`, `tnd`, `kdt`,
  `mdt`, `millime(s)`, `euro(s)`, `dollar(s)`, `pourcent`, `pourcentage(s)`, `point(s)`, `fois`, `k`, `day(s)`,
  `week(s)`, `month(s)`, `year(s)`, `percent`, `times`, `يوم`, `ايام`, `يوما`, `نهار`, `نهارات`, `اسبوع`,
  `اسابيع`, `جمعه`, `جمعات`, `شهر`, `اشهر`, `شهور`, `سنه`, `سنوات`, `سنين`, `عام`, `اعوام`, `ساعه`, `ساعات`,
  `دينار`, `دنانير`, `مليم`, `مليمات`, `ملاليم`, `بالمائه`, `بالميه`, `نقطه`, `نقاط`, `مره`, `مرات`, plus every
  multiplier of `NUMBER_WORDS` (`mille`, `million`, `الف`, `مليون`, ...).
- `SIGN_WORDS`: `moins`, `negatif`, `negative`, `minus`, `سالب`, `ناقص`.
- `MEASURED_WORDS`: `mesure(e)(s)`, `constate(e)(s)`, `observe(e)(s)`, `certain(e)(s)`, `reel(le)(s)`,
  `measured`, `مؤكد`, `مقاس`, `فعلي`, `حقيقي` (normalised forms). Displays keep their own « constaté » label:
  the check reads only text outside fact spans.

**Data level.** `AgentRequest.level="confidential"` and every `ToolSpec.level="confidential"`, so the inference
gate lets only a local model (provider in `LOCAL_PROVIDERS`, clearance `confidential`) receive the question or a
tool view. The three tasks are registered on `ollama.chat` with no fallback, so even a lowered level could not
reach an external model through them. Tools copy no `awardee`, `amount_tnd`, `object`, `weight_kdt`,
`expired_weight_kdt` or estimate into their output.

**Guarantees** (each one sentence, each with the test that fails if it breaks):

- G1. A model reply carrying a number no tool returned (digit run, number word in French, Arabic, Tunisian or
  Arabizi, a user number not used by a tool) is never delivered; the code answer is delivered instead.
  `app/tests/test_briefing_end_to_end.py::test_number_word_reply_is_replaced_by_code_answer`,
  `::test_user_number_not_used_by_a_tool_is_rejected`; `modules/proc_assistant/tests/test_grounding.py`
  (every lexicon entry, every rule).
- G2. A unit-like word after a value, a sign word before it, or a single word between two values rejects the
  reply. `test_briefing_end_to_end.py::test_unit_word_after_value_is_rejected`,
  `::test_single_word_between_values_is_rejected`; `test_grounding.py::test_unit_after_value_*`,
  `::test_word_between_values_*`.
- G3. A rejected reply is replaced as a whole: the delivered text equals the code answer exactly and contains no
  word of the rejected draft. `test_briefing_end_to_end.py::test_rejected_reply_is_never_delivered_in_part`.
- G4. A reminder draft is created only when the request carries `reminder_alert_id`, by
  `proc_drafts.contract.reminder_from_alert`, and is returned `pending` with label « projet à valider »; the
  module never validates, discards, edits, sends or notifies.
  `modules/proc_assistant/tests/test_reminder.py::test_reminder_is_a_pending_draft`,
  `::test_module_never_calls_a_deciding_function` (AST scan of the module source for `validate_draft`,
  `discard_draft`, `edit_draft`, `render_document` and the forbidden words).
- G5. A question, whatever it says (including "prépare une relance pour l'alerte"), never creates a draft.
  `test_briefing_end_to_end.py::test_questions_create_no_draft` (every route, spies on `create_draft` and
  `reminder_from_alert`, `list_drafts()` empty after).
- G6. A role outside `EDITOR_ROLES` cannot obtain a reminder draft through the briefing.
  `test_reminder.py::test_reminder_refused_for_a_role_that_cannot_edit_drafts`;
  `app/tests/test_briefing_end_to_end.py::test_finance_reminder_request_is_forbidden_and_creates_nothing`.
- G7. A confidential value never reaches a non-local model: with only an external model registered for the
  briefing tasks, no adapter receives a call and the DG gets the code answer.
  `test_briefing_end_to_end.py::test_no_local_model_gives_code_answer_and_no_external_call`;
  `modules/proc_assistant/tests/test_registry_tasks.py::test_briefing_tasks_reach_only_local_models`;
  `tests/test_service.py::test_run_is_called_at_confidential_level`.
- G8. No tool output carries a bidder name, an amount or an estimate.
  `tests/test_tools.py::test_outputs_carry_no_confidential_field` (invented lot with an invented awardee and
  amount; neither appears in any output or in any recorded prompt,
  `test_briefing_end_to_end.py::test_prompts_carry_no_confidential_value`).
- G9. Every risk shown keeps its `proc_or` label (« simulé » or « constaté ») inside the same fact, and the
  summary says the risks are simulated when one is; a reply calling a risk measured is rejected.
  `test_tools.py::test_simulated_label_is_carried_in_every_risk_line`,
  `::test_summary_states_simulation`; `test_grounding.py::test_measured_claim_is_rejected`.
- G10. "What is at risk?" lists every open lot at or above the threshold or expired, with its risk and blocking
  step, in the documented order. `test_tools.py::test_at_risk_threshold_boundary`,
  `::test_blocking_step_prefers_remaining_bottleneck`, `::test_order_and_cap`;
  `test_briefing_end_to_end.py::test_at_risk_answer_lists_risk_and_blocking_step`.
- G11. The reply language follows the question: French, Arabic, Tunisian in Arabic script or Arabizi (reply in
  Tunisian, Arabic script). `tests/test_languages.py`;
  `test_briefing_end_to_end.py::test_arabizi_question_gets_tunisian_prompt_and_arabic_labels`.

## Work units

Every unit runs from `platform/` with the dispatcher's venv and services. No unit installs anything. No issue
number in code or comments. Test data is invented (lot numbers in the 900s, invented names).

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
    - Exceptions: `ReminderNotAllowed`, `ReminderAlertNotFound`, `ReminderRejected` (subclasses of
      `AssistantError(Exception)`).
    - `def brief(request: BriefingRequest, *, actor_id: str, actor_role: str) -> BriefingReply` delegating to
      `service.brief`; `def health() -> ModuleHealth` delegating to `service.health`. Delegate by attribute at
      call time (`from modules.proc_assistant import service` inside the function, as
      `modules/agent/contract.py:461-462` does), so tests can monkeypatch `service.brief`.
  - `service.py`: `brief` raises `NotImplementedError` (replaced by U6); `health()` returns `ok` with details
    `{"tasks": [...]}` when the three task names `proc.briefing_route`, `proc.briefing_bind`,
    `proc.briefing_draft` are in `modules.inference.contract.list_tasks()`, `degraded` otherwise (follow
    `modules/agent/service.py` health shape and `kernel/health.py`).
  - Migration: copy `modules/agent/migrations/agent_0001_schema.py` with revision `proc_assistant_0001`,
    schema `proc_assistant`.
  - `README.md` (French): purpose, the module owning Rassed product agents (briefing now, legal assistant next
    in its own file), routes and tools table, the at-risk threshold (internal, 0.5), the guarantees G1 to G11
    in one sentence each, outcomes, residual risks (see "Risks"), the data level, languages.
- **Tests:** `tests/test_contract.py`: request validator (question only, topic only, both, reminder only,
  reminder with question refused, none refused, `reminder_alert_id=0` refused, question of 4001 chars refused,
  unknown language refused); `health()` returns a `ModuleHealth`.
- **Done when:** `pytest modules/proc_assistant -rs`, `lint-imports`,
  `pytest app/tests/test_architecture.py app/tests/test_schema_isolation.py kernel/tests -rs` are green.

### U2: Grounding check

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1
- **Files:** `platform/modules/proc_assistant/grounding.py`, `platform/modules/proc_assistant/lexicon.py`,
  `platform/modules/proc_assistant/tests/test_grounding.py`
- **Change:** `lexicon.py`: `normalise_word(word) -> str` and the frozensets `NUMBER_WORDS`, `NUMBER_BIGRAMS`,
  `UNIT_WORDS`, `SIGN_WORDS`, `MEASURED_WORDS`, exactly as listed in the Approach (stored normalised).
  `grounding.py`: `PROBLEM_KINDS` (`unmatched_digit`, `user_number_not_used`, `number_word`,
  `unit_after_value`, `sign_before_value`, `word_between_values`, `measured_claim`) and
  `grounding_problems(text: str, facts: Sequence[Fact], tool_calls: Sequence[ToolCallRecord]) -> list[str]`
  implementing rules 1 to 5 of the Approach. Imports `modules.agent.contract` only. Pure: no I/O, no logging.
- **Tests** (`tests/test_grounding.py`; build `Fact` and `ToolCallRecord` objects directly; displays like
  `"AO 901, lot 1 : risque 62 % (simulé)"`):
  - clean French and Arabic texts around tool facts pass (empty list);
  - every `NUMBER_WORDS` entry, in a sentence, gives `number_word` (parametrised over the set, plus capitalised,
    accented and Arabic-prefixed forms: `وثلاثة`, `بالثلاثة`, `الاثنين`, `Deuxième`); each bigram;
  - allowed words pass: `un`, `une`, `premier`, `première`, `واحد`, `أول`, `ثمن`, `pour` alone, `lot`;
  - `unit_after_value`: `"<fact> jours"`, `"<fact> ouvrables"`, `"<fact> millions"`, `"<fact> يوما"`,
    `"<fact> مليون"`; boundaries: unit after a newline passes, unit after a comma passes, unit two words after
    passes;
  - `sign_before_value`: `"moins <fact>"` fails, `"moins de <fact>"` passes;
  - `word_between_values`: `"<f1> à <f2>"`, `"<f1> sur <f2>"` fail; `"<f1>, <f2>"`, `"<f1>\n<f2>"`,
    `"<f1> et puis <f2>"` pass;
  - `unmatched_digit`: a digit, an Arabic-Indic digit, a superscript digit outside spans;
  - `user_number_not_used`: a user fact present but not in any ok tool call's arguments fails; the same fact
    bound as an argument passes; leftmost-longest: a user fact `"901"` inside a tool display `"AO 901, lot 1"`
    is not reported;
  - `measured_claim`: `"risque mesuré"`, `"خطر فعلي"` fail; a display containing « constaté » passes;
  - returned list is sorted and unique.
- **Done when:** `pytest modules/proc_assistant/tests/test_grounding.py -rs` and `lint-imports` are green.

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
    (`legal`, `contractual`, `internal`, `recommendation`), `SaveResult.status` values, `SaveAction.lever` values
    (read the `Lever` literal in `proc_or/contract.py`), schedule solver statuses; `localise_risk(display, lang)`
    replaces the trailing `(simulé)` / `(constaté)` with `(محاكاة)` / `(مثبت)` for `ar`; an unknown step id
    renders as the id with `_` replaced by spaces.
  - `tools.py`: `BriefingLine`, `BriefingOutput` (Approach), `MAX_LINES = 10`, `AT_RISK_THRESHOLD = 0.5`,
    `OR_SETTINGS: ORSettings | None = None` (passed to every `proc_or` call; tests set `n_runs=100`), input models
    (`ContextOnly(language: str)`, `TenderInput(tender: int, language: str)`, `WhatIfInput(evaluation_max_days:
    int, language: str)`), and the eight tool functions of the routes table, each `(params) -> BriefingOutput`,
    read-only, importing `modules.proc_or.contract`, `modules.proc_contracts.contract` as module objects (so
    tests can monkeypatch). Lot label: `"AO <n>"` plus `", lot <lot_index>"` when present (`ar`: `"طلب العروض
    <n>"`, `"، القسط <lot_index>"`). Rules: `lots_at_risk` per Approach; `tender_status` with an unknown tender
    returns a summary « marché introuvable » and no line; `save_*` lists per lot the status label, the current
    risk display, the first option's actions (`fr`: `description`; `ar`: lever label + days) and its risk
    display, and `alternatives` as lines prefixed « Recommandation (à confirmer) : » (`fr` only);
    `commission_schedule` lists commission, board and projected signature dates and `expired`, never a weight;
    `what_if_evaluation` echoes the cap in the summary and lists changed lots (`old_display` to `new_display`)
    and `saved_by_risk`; `current_alerts` lists due date, days left, level, rule kind (and « à confirmer » when
    `rule_status` is `to_confirm`), and « alerte <id> » when a stored alert matches; `open_portfolio` lists the
    count per open status. Expected expirations (floats) are formatted by code to one decimal with « (simulé) ».
  - `code_answer.py`: `TEXTS[key][lang]` for the headers (`fallback`, `no_model`, `rejected`) and
    `draft_prepared`; `render(output, language, header_key) -> str`; `output_from_facts(facts) -> BriefingOutput`
    (tool facts: path `summary`, then `items.line` in token order).
- **Tests** (monkeypatch the `proc_or` / `proc_contracts` contract functions with invented `LotRisk`,
  `RunInfo`, `TenderRisk`, `CriticalPathResult`, `SaveResult`, `ScheduleResult`, `WhatIfResult`, `Alert`,
  `StoredAlert`, `TenderLot` objects; one smoke test runs the real `proc_or` on the synthetic dataset with
  `OR_SETTINGS = ORSettings(n_runs=100)`):
  - `test_at_risk_threshold_boundary`: risk `0.5` listed, `0.4999` not, `None` not (counted as non calculable),
    an `expired` lot at `0.2` listed;
  - `test_blocking_step_prefers_remaining_bottleneck` (then `current_step`, then « non déterminée »);
  - `test_order_and_cap`: 12 at-risk lots give 10 lines in order and a summary naming the 2 left out; 0 lots
    give a summary and no line;
  - `test_simulated_label_is_carried_in_every_risk_line`, `test_summary_states_simulation`, Arabic label
    replacement;
  - `test_outputs_carry_no_confidential_field`: invented awardee, amount and object never appear in any tool's
    `model_dump_json()`;
  - `test_unknown_tender`, `test_alert_stored_id_attached`, `test_alert_to_confirm_labelled`,
    `test_schedule_has_no_weight`, `test_what_if_echoes_the_cap`, `test_save_alternatives_are_recommendations`;
  - every label map covers its source literal (`TenderStatus`, `Lever`, step fields) in `fr` and `ar`;
  - `test_code_answer.py`: render in `fr` and `ar`; `output_from_facts` round-trips a `BriefingOutput`
    through invented `Fact` objects; user facts are ignored.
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
    Approach table (only the topic's route when `topic` is given), one `ToolSpec` per tool (`level=
    "confidential"`, `context_params=["language"]`, `opaque_fields=["summary", "items.line"]`,
    `required_fields=["summary", "items.line"]`, `labels` `fr`/`ar` for both paths, digit-free descriptions),
    `max_redrafts=1`, `texts` `fr`/`ar` for every `TEXT_KEYS` entry, the fixed replies of `reminder_help` and
    `out_of_scope` in `fr` and `ar`, and a system prompt (`fr` base; `aeb` variant asking for Tunisian in Arabic
    script) that says: write only words; place each token once; never write a number, a unit, a quantity in
    words, or a word between two tokens; risks are simulated, never call them measured. Digit-free.
- **Tests:** `test_spec.py`: `build_spec` succeeds for `fr`, `ar`, `aeb`, with and without each topic (the
  skeleton's validators run at construction); one route when a topic is given; no tool name contains a
  `FORBIDDEN_TOOL_WORDS` entry; every tool is `confidential`, `effect == "read"`; every route except the two
  fixed replies has exactly one tool. `test_registry_tasks.py` (pattern of
  `modules/language/tests/test_registry_tasks.py`): the three tasks exist with the right operation and
  priority; `test_briefing_tasks_reach_only_local_models`: every model of each chain has a provider in
  `LOCAL_PROVIDERS` and `to_confirm` true; the shipped model list is unchanged.
- **Done when:** `pytest modules/proc_assistant modules/inference/tests/test_registry.py -rs` and
  `lint-imports` are green.

### U6: Service orchestration and reminder

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U2, U3, U4, U5
- **Files:** `platform/modules/proc_assistant/service.py`, `platform/modules/proc_assistant/tests/test_service.py`,
  `platform/modules/proc_assistant/tests/test_reminder.py`
- **Change:** implement `service.brief` per the Approach "Request flow" (keep `health` from U1). Import
  `modules.agent.contract` as a module object (`agent`) so tests can replace `agent.run`. Map `DraftNotFound` to
  `ReminderAlertNotFound`, `DraftRejected` to `ReminderRejected`. Log on logger `proc_assistant` the outcome,
  route and problem kinds only.
- **Tests:**
  - `test_service.py` (replace `agent.run` with a stub returning hand-built `AgentReply` objects):
    `answered` + clean text delivered with `model_written=True`; `answered` + a number word gives
    `code_answer`, text equal to `code_answer.render(...)` of the facts, `grounding_problems == ["number_word"]`;
    `fallback` gives the code answer; `unavailable` with `route=None` calls `lots_at_risk` and gives the
    `no_model` header; `unavailable` with a route passes the skeleton text; `needs_input` passes through;
    `test_run_is_called_at_confidential_level` (the stub records `request.level == "confidential"` and the
    context language); a topic-only request sends the topic question; an Arabizi question reaches `run`
    converted; logs carry no question text (caplog).
  - `test_reminder.py` (`monkeypatch.setattr(modules.proc_contracts.contract, "list_stored_alerts", ...)` with an
    invented `StoredAlert`, as `modules/proc_drafts/tests/test_service.py:189` does):
    `test_reminder_is_a_pending_draft` (status `pending`, label « projet à valider », `decided_by` None,
    outcome `draft_prepared`, `agent.run` not called); the same alert twice returns the same draft id;
    `test_reminder_refused_for_a_role_that_cannot_edit_drafts` (`finance`, `evaluation_member`, `technical`:
    `ReminderNotAllowed`, no draft in `list_drafts()`); unknown alert gives `ReminderAlertNotFound`; resolved
    alert gives `ReminderRejected`; `test_module_never_calls_a_deciding_function` (AST walk of every `.py` under
    `modules/proc_assistant/` except `tests/`: no attribute or name `validate_draft`, `discard_draft`,
    `edit_draft`, `render_document`, `acknowledge_alert`, `sync_alerts`, `record_event`, `replace_all`, and no
    identifier containing a `FORBIDDEN_TOOL_WORDS` entry as a whole word).
- **Done when:** `pytest modules/proc_assistant -rs` and `lint-imports` are green.

### U7: HTTP route and app wiring

- **Module:** `platform/modules/proc_assistant`, `platform/app`
- **Depends on:** U1
- **Files:** `platform/modules/proc_assistant/adapters/__init__.py`,
  `platform/modules/proc_assistant/adapters/http.py`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_briefing.py`, `README.md`
- **Change:**
  - `adapters/http.py`: `router = APIRouter(tags=["assistant"])`; `POST /assistant/briefing`, body
    `BriefingRequest`, response `BriefingReply`, user from `request.state.user` (pattern of
    `modules/proc_execution/adapters/http.py`), calls `contract.brief(body, actor_id=user.id,
    actor_role=user.role)`; `ReminderNotAllowed` to 403, `ReminderAlertNotFound` to 404, `ReminderRejected` to
    409, with French messages and no value.
  - `app/api.py` (append only): import the router; add it to the router tuple (`api.py:48-49`); add
    `"proc_assistant"` to `MODULES` (`api.py:25`).
  - `app/access.py` (append only): `("POST", "/assistant/briefing"): READ_TENDERS`; add `"proc_assistant"` to
    `_HEALTH_MODULES` (`access.py:28`).
  - `app/tests/test_access.py`: add the route to `BUSINESS_ROUTES` and `LITERAL_MATRIX`, `"proc_assistant"` to
    `_HEALTH` (`:169`), and the count (`:221`): first term `17` to `18` (one more health route), append
    `+ 1` (the briefing route). A textual conflict with #48 / #50 on this line is expected at rebase: re-add
    the terms.
  - `README.md` (root): one row in the module status table and one row in the endpoint table (French).
- **Tests:** `test_api_briefing.py` (monkeypatch `modules.proc_assistant.service.brief` with a stub, so no
  inference runs and the test does not depend on U6): `director_general`, `procurement_officer` and
  `evaluation_member` get 200 for a question; `super_admin`, `dalila_admin`, `afi_agent`, `legal_admin` get
  403; no session gets 401; a mapped `ReminderNotAllowed` gives 403; a body with both `question` and
  `reminder_alert_id` gives 422; the existing `test_access.py` tests stay green. `GET /health/proc_assistant`
  answers.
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
  `proc_or` results monkeypatched on `modules.proc_or.contract` so token numbering is fixed (no user number in
  the question: `summary` is `⟦F1⟧`, lines `⟦F2⟧...`; assert the numbering once in a helper test). Memory
  drafts store (already set by `conftest.py`).
- **Tests:** `test_at_risk_answer_lists_risk_and_blocking_step` (topic-free question; script: route choice,
  valid draft; outcome `answered`; every line display in the text); `test_number_word_reply_is_replaced_by_code_answer`
  (draft `"Trois marchés ... ⟦F1⟧ ..."`, French and Arabic variants); `test_user_number_not_used_by_a_tool_is_rejected`;
  `test_unit_word_after_value_is_rejected`; `test_single_word_between_values_is_rejected`;
  `test_rejected_reply_is_never_delivered_in_part` (text equals the code answer; no word of the draft's own
  sentence present); `test_no_local_model_gives_code_answer_and_no_external_call` (registry maps the three tasks
  to an `http_model` only: outcome `code_answer`, the external adapter records zero calls, trace error
  `PolicyBlocked`; the same with a topic: route by code, draft blocked, code answer);
  `test_prompts_carry_no_confidential_value` (recorded prompts contain no digit and none of the invented awardee,
  amount or object strings); `test_questions_create_no_draft` (one question per route, including « prépare une
  relance pour l'alerte » routed to `reminder_help`; spies on `proc_drafts.contract.create_draft` and
  `reminder_from_alert` never called; `list_drafts()` empty); `test_arabizi_question_gets_tunisian_prompt_and_arabic_labels`;
  `test_reminder_through_the_api_is_pending` (`signed_in_client` from `modules/identity/testing.py` as
  `director_general`, invented stored alert, status 200 with `draft.status == "pending"`);
  `test_finance_reminder_request_is_forbidden_and_creates_nothing` (403, `list_drafts()` empty).
- **Done when:** `pytest app/tests/test_briefing_end_to_end.py -rs`, then the full `pytest -rs` and
  `lint-imports` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, package and linter entry everyone imports |
| 2 | U2, U3, U4, U7 | Each needs only U1; files are disjoint (grounding/lexicon; tools/labels/code_answer; languages; adapters + app files + README) |
| 3 | U5 | Needs U3's tools and output model |
| 4 | U6 | Needs U2, U3, U4, U5 |
| 5 | U8 | Needs the real service (U6) and the route (U7) |

## Test strategy

Three points of truth: the guarantees G1 to G11 above, the named tests, the code. Module tests (`U2` to `U6`)
are pure or use monkeypatched contracts and the memory drafts store; they never start an inference runtime.
`app/tests/test_briefing_end_to_end.py` goes through the real `inference` contract, gate and meter with the fake
adapter, so the data-level guarantee is proven by the real gate, not by a stub. No test needs AFI data: tools are
fed invented `proc_or` / `proc_contracts` objects, and one smoke test runs real `proc_or` on the synthetic
dataset written by `conftest.py`. Nothing is skipped (CI sets `AFI_TESTS_FORBID_SKIPS=1`), and nothing needs
PostgreSQL (no table; the stored alert is monkeypatched).

Commands from `platform/`: `lint-imports`; `pytest modules/proc_assistant -rs`;
`pytest app/tests/test_access.py app/tests/test_api_briefing.py app/tests/test_briefing_end_to_end.py -rs`;
`pytest modules/inference/tests/test_registry.py -rs`; then `pytest -rs`.

Not covered deterministically: how often a real local model writes a reply that passes both checks (the code
answer covers every failure), and the quality of the Tunisian wording.

## Edge cases

- No open lot, or no lot at risk: a summary and no line; the model text needs only the summary token.
- More than `MAX_LINES` at-risk lots: ten lines, summary names the remainder.
- Risk exactly `0.5`: listed. Risk `None`: not listed, counted as « risque non calculable ». Expired lot below
  the threshold: listed (its display reads « 100 % (constaté) » or as `proc_or` gives it).
- Tender with no critical path for the lot: blocking step falls back to `current_step`, then « étape non
  déterminée ».
- Unknown tender number: summary « marché introuvable », no line (no exception, no `tool_failed`).
- Two lots with equal risk display: lines differ by lot label, so tokens stay distinct.
- Question with a number the user typed that no tool consumes ("à risque depuis 3 semaines ?"): echoing it is
  rejected (`user_number_not_used`).
- Arabizi with digit-letters: converted before masking; reply in Tunisian, Arabic script.
- Reminder on a JSON store: `list_stored_alerts` is empty, so `ReminderAlertNotFound` (404). The same alert
  asked twice: the same pending draft. A resolved alert: 409.
- Request with a `topic` that needs a number (`tender`) and no number in the question: `needs_input`.
- Route call blocked (no local model) on a question about another topic: the at-risk code answer, with a header
  saying no model was available.
- Question of exactly 4000 characters accepted, 4001 refused (422).

## Project rules

- **Numbers from code.** Every figure is inside a code-built opaque fact from `proc_or` / `proc_contracts`;
  the skeleton keeps digits out of the model; the grounding check rejects the word forms. The at-risk threshold
  is a code constant labelled internal.
- **Humans decide.** Tools are reads; the reminder is a pending draft created by code on an explicit request,
  limited to the draft editor roles; nothing is validated, sent or notified (G4 to G6).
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

- **Contracts consumed, unchanged:** `modules.agent.contract.run` (`contract.py:459`), `proc_or.contract`
  functions (`:327-364`), `proc_contracts.contract` (`:113`, `:284`, `:369`), `proc_drafts.contract`
  (`:154`, `:33`), `language.contract` (`:106`, `:124`), `inference.contract.list_tasks` / `LOCAL_PROVIDERS`.
  No other module consumes `proc_assistant`.
- **Shared files (append only):** `pyproject.toml` (U1), `registry.yaml` (U5), `app/api.py`, `app/access.py`,
  `app/tests/test_access.py`, `README.md` (U7). #48 and #50 append to `api.py`, `access.py`,
  `test_access.py` and `README.md`: textual merge expected on the pinned count line.
- **Schema:** schema `proc_assistant` created empty by the root migration; `test_migrations_all.py` derives its
  expectation from the owner list (`kernel/tests/test_migrations_all.py:33`), no edit.
- **Roles:** `POST /assistant/briefing` for `READ_TENDERS` (procurement officer, committee secretariat,
  evaluation member, technical, finance, director general); reminder part further limited to
  `EDITOR_ROLES`; others 403, no session 401.
- **Events and jobs:** none read or written; the daily alert sync is not triggered (`sync_alerts` is a write and
  is banned by G4's AST test).
- **Screens:** none. #88 (audio briefing) and the dashboard can call `brief` with a `topic` to route without a
  model.
- **Cost:** `at_risk` runs one `open_lot_risks` pass and one `tender_risk` per listed tender (at most ten), with
  `proc_or` defaults (10 000 draws, fixed seed).

## Risks and open questions

- No `BLOCKING` question. Blockers #12 and #5 are closed; #50 is open for its residual only, and
  `reminder_from_alert` (`proc_drafts/contract.py:154`) is on `main`, which is the contract this plan uses.
- Residual: `un`, `une`, `premier`, `واحد`, `أول` are not rejected (indistinguishable from articles); a model
  can still state a wrong qualitative claim ("aucun marché n'est à risque") around correct tokens, though every
  line is required to appear.
- Residual: `proc_or`'s French texts (`SaveAction.description`, alternatives) have no Arabic; Arabic lines are
  built from lever labels and days, and alternatives are shown in French replies only.
- Residual: the question's own wording (a name typed by the user) is not pseudonymised by this module; it goes
  only to a local model.
- Non-blocking: on hosting without a local model every briefing is the code answer. Assumed acceptable (that is
  the ruling's fallback).
- Non-blocking: #111 (intermittent language wiring tests) can turn a run red without relation to this work.
- Open blocker issues: #50 (open, residual only).

## Verification

1. From `platform/`: `lint-imports`, `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`.
2. Real path: `docker compose up`, sign in as the Director General, `POST /assistant/briefing` with
   `{"question": "Quels marchés sont à risque ?"}`: with no local model, `outcome = "code_answer"` and one line
   per at-risk lot with « (simulé) »; with `{"topic": "at_risk"}` the same; with `{"reminder_alert_id": <id of a
   stored alert>}` on the database store, a `pending` draft that appears in `GET /drafts`, unvalidated.
3. Regression signs: a reply with `model_written=True` containing a number word; any `create_draft` audit row
   without a `reminder_alert_id` request; a briefing task in `registry.yaml` chained to `lunaroute.*`.

## Out of scope

Screen, voice and audio briefing (#88, #91, dashboard issues); legal citations and the legal assistant (#49);
conversation memory; per-sentence labels; changes to the skeleton; triggering `sync_alerts`; an Arabic
translation of `proc_or` texts.

## Design review

To be filled after the Codex audit and red team.
