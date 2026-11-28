# Rassed: legal assistant, agent and screen

- **Issue:** #49
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/agent` (one additive field), new `platform/modules/proc_assistant`,
  `platform/app` (router, access line), `platform/modules/inference/registry.yaml`, `platform/pyproject.toml`, `web/`
- **Plan item:** R1-08 (agent), R1-12 (legal assistant screen) · phase 1 · wave 2
- **Base:** `origin/main` at `ddbe2c5` (includes #134, rule confirmation)
- **Date:** 2026-11-28

## Context

AFI staff need to ask a procurement question in French or Arabic ("which procedure and which committee for a works
contract estimated at this amount?") and get an answer whose every fact comes from code: the procedure from the
article 50 thresholds of the rule catalogue, the committee from the catalogue's committee routing, the article and its
version with a verbatim excerpt from the legal corpus. Each sentence must say what kind of rule it reports (legal,
contractual, internal, recommendation), and where two sources disagree the screen must show both instead of picking one.

The shared agent skeleton (#12) gives routing, code-side argument binding and a placeholder validator that stops a
model from changing a number. The legal corpus (#48) gives article lookup and search with versions. Neither gives
sentence labels, conflict flags, a contract nature, an HTTP route or a screen; this issue adds them as the Rassed
product agent, `proc_assistant`, plus the screen at `/rassed/legal`.

The decision-maker's scope ruling on the issue (comment of 2026-11-28 06:36) is binding and is restated in the
Approach. The real decree is not in the repository and no real model runs on this machine, so "Done when" is proved
with the fictitious corpus (labelled fictitious) and a scripted fake model through inference's runtime; the run with
the real decree and a real model is owed by a person.

## Current state

Agent skeleton (`platform/modules/agent`):

- `contract.py:459` `run(spec, request) -> AgentReply`; `service.py:13` builds the graph with `InferenceModels()`, so no
  model can be injected into `run`. The only seam is inference's runtime: `app/tests/test_agent_end_to_end.py` scripts
  a `FakeAdapter` through `build_runtime` / `use_runtime` (and only `app` may import those helpers).
- `contract.py:450-456` `AgentReply(text, outcome, route, facts, tool_calls, trace)`: one string, no sentence
  structure, no position of a fact in `text`. The renderer knows the positions (`placeholders.py:365-387`, `Rendered.spans`
  as `RenderedSpan(start, end, token)`), but `graph.py:100-106` `reply_of` drops them; `graph.py:314` stores only
  `rendered.text` for an `answered` outcome.
- `contract.py:253-263` `ToolSpec` (`level`, `context_params`, `required_fields`, `opaque_fields`, `units`,
  `view_names`, `labels`); `labels` only caption the code-built fallback lines.
- `tools.py:100-141` binding: a non-context parameter is bound only from digit-bearing spans of the question
  (`candidates`, `parse_as`); no word, enum or `Literal` is ever bound. A missing context key gives
  `ToolFailure("MissingContext")` (`tools.py:127`), a required parameter with no candidate gives `NeedsInput`
  (`tools.py:141`) and the generic `texts["needs_input"]` reply.
- `tools.py:148-159` `invoke`: an exception raised by a tool's `func` becomes `ToolFailure(type(exc).__name__)`, so
  the class name reaches `ToolCallRecord.error` (`contract.py:430-434`) and the outcome is `tool_failed`.
- `contract.py:47` `TEXT_KEYS`; `contract.py:32` `MAX_DECIDED_PARAMS = 8`; README rules 1 to 16; README "Points
  d'extension" leaves "sentence labels, conflict reporting, conversation memory and the grounding barrier" to the
  product issues.
- Levels: `kernel/data_levels.py:11` `DataLevel = Literal["public","internal","confidential","personal"]`. The question
  message is sent at `AgentRequest.level`, each tool view at `ToolSpec.level`; inference refuses a model whose clearance
  is too low (`test_agent_end_to_end.py`, confidential run with an external model gives `unavailable/PolicyBlocked`).
- `modules/inference/registry.yaml:48` `proc.legal_qa` (generate) and `:50` `dalila.route` (decide) show the entry
  shape; there is no agent task for Rassed.

Tools:

- `kernel/results.py:6-24` `RuleResult(rule_id, value, unit, formula, inputs, source, kind: RuleKind, status, flags,
  simulated, details)`; `RuleKind` holds the four labels.
- **#134 (merged as `ddbe2c5`, closes #73) changed proc_rules: a legal rule is `active` only once a person has
  confirmed its article and version in the corpus.** `proc_rules/README.md` ("Statut effectif"): a `legal` rule reads
  `active` only when a recorded confirmation matches its current fingerprint and its article exists in a non-fictitious
  version of a law, decree or order in `proc_legal`; otherwise `to_confirm` (or `inactive`); "a non-active rule carries
  no version". The shipped catalogue has no confirmed rule. A fictitious version can never confirm a rule
  (`proc_rules/citations.py:24-26`, `Missing` includes `fictitious_version`).
- `proc_rules/contract.py:1-21` (after #134) exports, among others, `article_50_check`, `select_procedure`,
  `route_committee`, `CommitteeCase`, `citation_state`, `CitationState`, `effective_status`, `get_catalogue`,
  `get_deadline`, `j120_milestones`, `legal_offer_validity`, and the write path `confirm_rule` (never used here).
- `proc_rules/procedure.py:30` `article_50_check(category, estimated_ttc: int|Decimal|float, cat=None)`: zone
  `below_min` / `simplified_range` / `above_max`, or `on_bound_to_confirm` on a bound while the rule is not active
  (`:56-61`); `details` carries `min`, `max`, and `article`/`version` only when active (`:46-47`).
- `proc_rules/procedure.py:73` `select_procedure(category, estimated_ttc, cat=None) -> RuleResult`: `value` is the
  catalogue's procedure id or `None`; `details.outcome` is `procedure`, `to_confirm_by_person` (on an unconfirmed
  bound) or `undetermined` (`procedure_<zone>_not_in_catalogue`); `status` and `flags` follow the rule's effective
  status (`:90-96`). The catalogue names `procedure_in_range: simplified` and `to_confirm` below and above the range
  (`data/rassed/rules/rules_draft.yaml`, article 50 block); categories `works`, `it_telecom_studies_and_supplies`,
  `other_supplies_and_services`, `other_studies`; an unknown category raises `ValueError` (`procedure.py:38-39`).
- `proc_rules/routing.py:17-20` `CommitteeCase(stage, category, estimated_ttc)`; `:62` `route_committee(case, cat=None)
  -> RuleResult`: `routed` with article and version only when every routing rule of the stage is confirmed and one
  route matches; otherwise `undetermined` with a reason, status `to_confirm`, no version. The shipped
  `committee_routing` is `[]` ("no committee competence threshold is held yet").
- `proc_rules/citations.py:42-55` `CitationState(rule_id, kind, catalogue_status, status, text, article, reading,
  pending_fields, fingerprint, confirmation, version, effective_date, missing)`; `:108` `citation_state(rule_id, cat=None)`
  reads the catalogue's `citation: {text, article}` and binds `text` to a corpus id through
  `Catalogue.corpus_text_id` (`:142`); the shipped `citation_texts.decree` is `to_confirm`, so the decree is unbound
  (`citation_text_unbound`).
- `proc_rules/service.py:173-180` `get_deadline(rule_id, cat=None) -> DeadlineRule` carries the effective status and,
  only when active, `article`/`version` (`models.py:31-32`). The commission rules are deadline entries:
  `simplified_commission_invitation` (citation article 51), `opening_commission_invitation` (58),
  `control_commission_opinion` (72), all `to_confirm`.
- `proc_rules/adapters/yaml_catalogue.py:22-23` `status_flags(status)` is `[]` when active, else `[status]`.
- `proc_legal/contract.py:255` `get_article(text_id, article, version=None, at=None) -> ArticleLookup | None`
  (`:161`, with `version`, `label`, `rank`, `fictitious`, `fr`/`ar` `ArticleText.text` verbatim); `:261`
  `search(query, k, language, text_id, all_versions) -> list[LegalHit]` (`:200`, verbatim `excerpt`), raising
  `SearchUnavailable` (`:64`); `:249` `list_texts()`; `:17` `Label = Literal["legal","internal","recommendation"]`;
  `:16` of `types.py` `Rank` includes `decree`. In tests the store is in memory (`platform/conftest.py:32`
  `LEGAL_STORE=memory`) and starts empty.
- Fictitious fixtures (`proc_legal/tests/fixtures/`): text `fictif-decret-achats` (rank decree, v1 fr+ar, v2 fr),
  articles `1`, `2`, `50`, `50 bis` (nonsense content); `fictif-guide-achats` (guide, recommendation).
- `proc_contracts/contract.py:121` `get_tender(n: int) -> list[TenderLot]`; `TenderLot.kind` (`:36`, importer values
  `works`, `study`, `supplies_services`, `supervision`) is the only purchase-type signal and is derived from the
  object text; `TenderLot.nature` (`:37`) is the procedure type (ordinary/simplified/framework), not the article 50
  category; `TenderStatus` (`:13`) includes `opened`, `under_evaluation`, `evaluated`, `at_commission`. No estimate
  field on a lot (`amount_tnd` is the awarded amount).
- `proc_or/contract.py:349` `tender_risk(n) -> TenderRisk | None` (lots with `risk_display`, `label` "simulé").

API, access, web:

- Routers live in `modules/<m>/adapters/http.py` and are listed at `app/api.py:50-52`
  (`app.include_router(_router, dependencies=[Depends(enforce_access)])`).
- `app/access.py:82` `("GET", "/legal/search"): READ_TENDERS | {"legal_admin"}`; an unlisted route is denied.
  `app/tests/test_access.py:225` the matching `LITERAL_MATRIX` line and `:235` the count assertion; `:53-58` every route
  must have a policy entry. The parametrised matrix test POSTs `json={}`, so a 422 counts as allowed.
- `app/tests/test_architecture.py:15-19`: every module directory needs `__init__.py`, `contract.py`, `service.py`,
  `tests/__init__.py`. `pyproject.toml:69-75` the independence contract lists every module explicitly.
- Web: `web/lib/api.ts` `apiPost<T>(path, body) -> {ok:true,data}|{ok:false,status}` (server only); alerts page
  pattern in `web/app/[locale]/(rassed)/rassed/alerts/{page.tsx,actions.ts,acknowledge-form.tsx}`
  (`useActionState`, `role="alert"` errors, `ApiUnavailable` panel); `web/components/rassed-tabs.tsx` `TABS`;
  `web/lib/access.ts` area gating covers any `/rassed/*` page (no per-page web table). Tests: vitest, node env,
  `web/tests/**/*.test.ts` only, pure functions; `web/tests/i18n.test.ts` enforces fr/ar key parity and an Arabic
  character in every Arabic message; `web/tests/alerts.test.ts` reads `platform/app/access.py` to check role parity.
- CI (`.github/workflows/tests.yml`): platform job `lint-imports`, `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`
  (`kernel/pytest_skip_gate.py`); web job `npm ci`, `npm run typecheck`, `npm test`, `npm run build`; images job builds
  and smoke-tests `/fr/rassed`.

**What does not exist**

- No product agent on the skeleton (only `modules/agent/sample.py`), no Rassed `AgentSpec`, no agent HTTP route, no
  agent task in the real registry.
- No sentence structure, sentence label, fact position or conflict mechanism in the agent contract.
- No contract-nature extraction anywhere, no shared nature enum; the article 50 category is a free string.
- No committee competence threshold: `route_committee` exists but always answers `undetermined` on the shipped
  catalogue. No procedure is named outside the simplified range.
- No confirmed legal rule, so no rule carries a version today; a version shown with the fictitious corpus can only be
  the corpus version, never a confirmed one.
- No fictitious article about procedures or commissions: the fixtures' article `50` exists as a key only, and `51`,
  `58`, `72` do not exist in the fictitious decree.
- No `/rassed/legal` page, no `web/lib/assistant.ts`, no `rassedNav.legal` key, no component test setup in web.
- `run` cannot take a fake model; module-level tests cannot import inference's runtime helpers.

## Approach

### Shape

A new module `platform/modules/proc_assistant` owns the Rassed agent. It builds one `AgentSpec` per request (so tool
closures can record their typed outputs into a per-request collector and units can follow the reply language), calls
`modules.agent.contract.run`, then post-processes the `AgentReply` into an `AssistantAnswer`: sentences with labels and
flags, citations, conflict flags. It reaches the other modules only through their `contract.py`, behind a `Ports`
dataclass whose defaults are those contract functions (tests pass fakes). One additive change to the agent contract
exposes the rendered fact positions.

Request flow of `proc_assistant.contract.ask(AskRequest, *, as_of=None, ports=None) -> AssistantAnswer`:

1. **Level** (code). `confidential` when the screen's tender (`AskRequest.tender`) or any maximal digit run of the
   question, read as an integer, is the number of a tender with a lot whose status is in
   `EVALUATION_STATUSES = {"opened", "under_evaluation", "evaluated", "at_commission"}`; otherwise `internal`.
2. **Nature and category** (code, `nature.py`). From the tender when one is given (`TenderLot.kind`: `works` gives
   works, `study` gives studies, `supplies_services` and `supervision` give unknown), otherwise from the question by
   fixed fr/ar lexicons. Exactly one nature found gives it; zero or several gives unknown. Category: works gives
   `works`; services gives `other_supplies_and_services`; supplies or studies give the IT category when an IT
   keyword is present, the "other" category when an explicit non-IT marker is present, and unknown otherwise. When
   the tender's nature and the question's nature are both known and differ, the tender's is used and a `nature`
   conflict flag names both sources. When the nature comes from the tender, a note says it is taken from the tracking
   sheet's classification, to confirm (the catalogue forbids deciding article 50 from a title alone).
3. **Spec** (`spec.py`), routes in this order, each with a distinct description:
   `procedure` (tool `procedure_brief`), `article` (tool `article_lookup`), `search` (tool `legal_search`), `tender`
   (tool `tender_brief`), `hors_sujet` (fixed fr/ar reply).
   Tools (all `effect="read"`):
   - `procedure_brief(amount: Decimal [question, required], nature_category: str [context])`, level `internal`.
     Calls `select_procedure` (it never maps a zone to a procedure itself): outcome `procedure` gives the catalogue's
     procedure id, worded through `texts.py` (`simplified`: procédure simplifiée; an id without a text is shown as
     is); `to_confirm_by_person` gives "montant sur une borne : procédure à confirmer par une personne";
     `undetermined` gives "procédure non fixée par le catalogue pour ce montant : à confirmer". Committee: calls
     `route_committee(CommitteeCase(stage=COMMITTEE_STAGE, category, estimated_ttc))`; `routed` gives the committee
     id with its confirmed article and version; `undetermined` gives "commission compétente : à confirmer" with the
     reason in words. Commission deadline rule: only when the procedure id is `simplified`,
     `get_deadline("simplified_commission_invitation")` (the catalogue's own name for that procedure's invitation
     rule); for any other outcome, none. Each rule used is cited (step 4). Raises `NatureUnknown` / `CategoryUnknown`
     when the context says `unknown`.
   - `article_lookup(article: int [question, required])`, level `public`: `get_article` on the decree at `as_of`;
     raises `ArticleNotFound` when absent.
   - `legal_search(query: str [context, the question])`, level `public`: `search(query, k=3, language=lang)`, the
     three hits as fixed fields `hit_1..hit_3` (distinct paths so each keeps its own label); `SearchUnavailable`
     propagates (class name reaches the trace); no hit raises `NoHit`.
   - `tender_brief(tender: int [context only])`, level `confidential` always: the most urgent open lot's status,
     nature, opening date, contractual J120 (`j120_milestones`), legal 120-day end (`legal_offer_validity`), days left,
     and `tender_risk` display (simulé). Never the awardee, any amount, estimate or bidder.
   Every procedure name, category, commission name, status word, article key, version, title and excerpt is an
   **opaque** field (rendered verbatim by code, never seen by the model); thresholds and days are numeric facts with
   units attached by code per language (`DT TTC`, `jours`, and Arabic equivalents). Required fields:
   `procedure.name`, `procedure.status`, `committee.name`, `committee.status`, `citation.article`, `citation.version` for
   `procedure_brief`; `citation.article`, `citation.version` for `article_lookup`; `hit_1.article`, `hit_1.version` for
   `legal_search`; `status`, `j120` for `tender_brief`.
   Inference tasks: `proc.assistant_route` (decide), `proc.assistant_bind` (decide), `proc.assistant_draft`
   (generate), registered like `proc.legal_qa` (model `lunaroute.chat`, fallback `ollama.chat`).
4. **Citations and confirmation** (`facts.py`). For every legal rule used (`article_50_thresholds`, the committee
   routing rules, the commission deadline rule), `citation_state(rule_id)` gives the cited article, the effective
   status and, when active, the confirmed version.
   - **Active rule:** the citation is `get_article(bound_text, article, version=confirmed_version)`;
     `version_basis = "confirmed"`.
   - **Rule not active** (`to_confirm` or `inactive`): the text is the bound corpus text
     (`get_catalogue().corpus_text_id(state.text)`) or, when unbound, the single text of rank `decree` in `list_texts()`
     (none or several: no excerpt, version "non chargée", a note). The citation is the article in force at `as_of`
     (`get_article(text, article, at=as_of)`), `version_basis = "corpus_unconfirmed"`, and the screen and the status
     token say the rule is not confirmed. A version is never presented as confirmed unless `citation_state` says so.
   - The excerpt is the verbatim article text in the reply language (other language when missing, with a note), cut
     at 1,200 characters on a word boundary with a visible "[…]".
   - **Status token.** Every rule group's output carries an opaque `status` field, required in the draft: for an
     active rule "règle confirmée, article A, version V"; otherwise "règle non confirmée : à confirmer" (or
     "inactive"), followed by the first `missing` reason in words (`not_confirmed`: aucune confirmation enregistrée;
     `citation_text_unbound`: texte de référence non désigné; `fictitious_version`: version fictive; ...).
5. **Run** `modules.agent.contract.run(spec, AgentRequest(question, language, level, context))`. Context:
   `nature_category`, `query` (the question), `tender` (only when given).
6. **Finish** (`service.py`, `sentences.py`):
   - `answered`: split `reply.text` into sentences at `.`, `!`, `?`, `؟`, `;` followed by a space or the end, and at
     line breaks, never inside a fact span (`AgentReply.spans`). Each sentence's labels are the distinct labels of the
     tool facts whose spans fall in it, in the order legal, contractual, internal; a sentence with no tool fact is
     `["recommendation"]`. Flags (`to_confirm`, `inactive`, `fictitious`, `simulated`, `boundary`) come from the same
     facts' tags. A sentence reporting a legal rule that is not active is labelled `legal` **and** flagged
     `to_confirm` or `inactive`; the screen never shows the `legal` badge of such a sentence without its flag.
   - Grounding barrier on `answered`: if the text outside fact spans contains a procedure name or a commission word
     (fixed fr/ar list) or a number word (fixed fr/ar list), **or** a sentence holds a fact of a rule group that is
     not active without that group's `status` token, the reply is replaced by the code answer and the outcome
     becomes `fallback` with reason `grounding`.
   - `fallback` from the skeleton, or the barrier: the **code answer**, one sentence per recorded fact group,
     `"<group caption> : <displays>"`, labelled by the group's tag. Never model text.
   - `tool_failed` with `NatureUnknown` / `CategoryUnknown` / `MissingContext` on `tender_brief`: outcome `needs_input`,
     the matching fixed fr/ar question. `SearchUnavailable`, `NoHit`, `ArticleNotFound`: outcome `tool_failed` with a
     fixed fr/ar text and the reason code. Other outcomes keep the skeleton's fixed text as one `recommendation`
     sentence.
   - `citations`: every `ArticleLookup`/`LegalHit` the tools recorded, from the collector, not from the model.
   - `conflicts`: `citation_missing` (a catalogue rule cites an article that the corpus text used does not hold, in
     the version used; names "Catalogue des règles, <rule id>, article A" and "<text title>, version <v>"); `offer_validity` (on the tender
     route, the tracking sheet's J120 differs from the legal 120-day end; names both); `nature` (step 2).
   - `fictitious_corpus = any citation is fictitious`; the screen shows it as a banner.

### Rules this plan guarantees, each with a test

- **R1 Facts only from tools.** Every procedure name, commission name, article, version, threshold and day count in an
  answer is a fact span rendered by code from a tool output (opaque or numeric). Test: `test_sentences.py::test_barrier_*`
  and `test_assistant_end_to_end.py::test_demo_works_question` asserting each of those strings lies inside a span.
- **R2 Every sentence has at least one label; no tool fact means `recommendation`.**
  `test_sentences.py::test_sentence_without_tool_fact_is_recommendation`, `::test_user_fact_only_is_recommendation`,
  `::test_mixed_sentence_lists_both_labels`.
- **R3 A dot inside a fact never splits a sentence.** `test_sentences.py::test_split_ignores_dots_inside_spans`.
- **R4 Unknown nature asks, never guesses.** No category is passed to `article_50_check` unless the nature was found.
  `test_nature.py::*`, `test_service.py::test_nature_unknown_becomes_needs_input`,
  `test_assistant_end_to_end.py::test_unknown_nature_asks`.
- **R5 No committee is named without a confirmed routing rule.** Whatever `route_committee` does not route is "à
  confirmer". `test_facts.py::test_committee_to_confirm_when_undetermined`, `::test_committee_routed_when_confirmed`.
- **R6 Conflicts name both sources.** `test_conflicts.py::*` (each flag's `source_a` and `source_b` non-empty and
  different).
- **R7 Tender in evaluation stays local.** `test_service.py::test_level_confidential_for_tender_in_evaluation` (each of
  the four statuses, and `published`/`signed` stay `internal`); `test_assistant_end_to_end.py::test_tender_in_evaluation_sends_nothing_external`.
- **R8 No write.** `test_spec.py::test_every_tool_is_read_only` and `::test_module_calls_only_read_functions` (an AST
  scan of `proc_assistant/*.py` lists the contract functions used; the set must be a subset of the read list in the
  test).
- **R9 No bidder, awardee, amount or estimate in a tool output.**
  `test_facts.py::test_tender_brief_has_no_confidential_field` (field names of `TenderBrief` against a deny list, and
  the values of a lot with an awardee and an amount absent from the dumped output).
- **R11 An unconfirmed rule is never presented as settled law.** Every group from a rule whose effective status is
  not `active` carries the `to_confirm`/`inactive` flag and a required status token; a sentence with such a fact and
  without its status token fails the barrier; a citation's `version_basis` is `confirmed` only when `citation_state`
  is active. `test_facts.py::test_unconfirmed_rule_*`, `test_sentences.py::test_barrier_unconfirmed_fact_without_status`,
  `test_assistant_end_to_end.py::test_demo_works_question` (every legal sentence flagged `to_confirm`).
- **R10 Spans are exact.** For every span, `reply.text[start:end] == fact.display`; spans are empty for every outcome
  other than `answered`. `modules/agent/tests/test_spans.py`.

### Rejected alternatives

- Composing the whole answer in code templates: drops the skeleton the ruling mandates; kept only as the fallback.
- Finding fact positions by searching `fact.display` in the text: ambiguous when two facts render the same characters,
  and opaque words can coincide with model words. The renderer already knows the spans.
- Binding the nature through the model (`decide` over four options): the ruling says ask when unknown, and a model
  choice is a guess. Fixed lexicons are deterministic and testable.
- Mapping an article 50 zone to a procedure or a committee in the assistant: #134 put both in `proc_rules`
  (`select_procedure`, `route_committee`); the assistant only words their outcomes. Changing the catalogue is #62.

## Work units

All paths are relative to the repository root. Python tests run from `platform/`.

### U1: Expose rendered fact spans on AgentReply

- **Module:** `platform/modules/agent`
- **Depends on:** none
- **Files:** `platform/modules/agent/contract.py`, `platform/modules/agent/graph.py`,
  `platform/modules/agent/README.md`, `platform/modules/agent/tests/test_spans.py` (new)
- **Change:** add to `contract.py` a model `ReplySpan(_AgentModel)` with `token: str`, `start: int (ge=0)`,
  `end: int (ge=0)`, exported in `__all__`, and a field `spans: list[ReplySpan] = Field(default_factory=list)` on
  `AgentReply` (after `facts`). In `graph.py`, every node that ends with outcome `answered` (the render path at
  `:314`, and any redraft path that renders a candidate, around `:335`) also stores
  `"spans": [ReplySpan(token=s.token, start=s.start, end=s.end) for s in rendered.spans]` in the state, and
  `reply_of` (`:100`) passes `spans=state.get("spans", [])`. Add `spans` to the `State` typed dict if there is one.
  Nothing else changes; no outcome, text or trace changes. README: one line under the contract section saying
  `AgentReply.spans` gives the position of each rendered fact in `text` for `answered` replies and is empty otherwise.
- **Tests:** `test_spans.py`, using `modules/agent/tests/fakes.py::FakeModels` and `graph.build_graph` exactly as
  `tests/test_graph.py` does with `sample.sample_agent()`:
  `test_answered_reply_spans_match_displays` (for each span, `text[start:end]` equals the display of the fact with that
  token; spans sorted, non-overlapping); `test_spans_cover_every_token_in_draft` (a draft using three tokens gives three
  spans); `test_spans_empty_for_fallback`, `test_spans_empty_for_needs_input`, `test_spans_empty_for_out_of_scope`;
  `test_spans_after_redraft` (first draft invalid, second valid: spans match the second render).
- **Done when:** `cd platform && pytest modules/agent app/tests/test_agent_end_to_end.py -rs` is green and
  `lint-imports` passes.

### U2: proc_assistant module, models, texts and nature

- **Module:** `platform/modules/proc_assistant` (new)
- **Depends on:** none
- **Files:** `platform/modules/proc_assistant/__init__.py`, `contract.py`, `service.py`, `models.py`, `texts.py`,
  `nature.py`, `tests/__init__.py`, `tests/test_nature.py` (all new, under `platform/modules/proc_assistant/`), and
  `platform/pyproject.toml` (add `"modules.proc_assistant"` to the independence contract's module list at `:69-75`).
  Nine files, but `__init__.py`, `tests/__init__.py`, `service.py` and the `pyproject.toml` line are one-liners.
- **Change:**
  - `models.py` (Pydantic): `Label = Literal["legal","contractual","internal","recommendation"]`;
    `Flag = Literal["to_confirm","inactive","fictitious","simulated","boundary"]`; `Nature = Literal["works","supplies",
    "services","studies"]`; `Category = Literal["works","it_telecom_studies_and_supplies","other_supplies_and_services",
    "other_studies"]`; `Origin = Literal["catalogue","decree","legal_text","tracking","operations_research"]`;
    `SourceTag(label: Label, origin: Origin, status: Literal["active","to_confirm","inactive"]="active",
    fictitious: bool=False, simulated: bool=False, boundary: bool=False, rule_id: str|None=None)`; `Sentence(text: str, labels: list[Label]
    (min_length=1), flags: list[Flag]=[])`; `Citation(rule_id: str|None, text_id, title, article, version: str|None,
    version_basis: Literal["confirmed","corpus_unconfirmed","not_loaded"], effective_date: date|None, label: Label,
    rule_status: Literal["active","to_confirm","inactive"], fictitious: bool, language: str, excerpt: str)`; `ConflictFlag(kind: Literal["citation_missing",
    "offer_validity","nature"], subject: str, source_a: str, source_b: str)`; `AskRequest(question: str
    (min 1, max 4000), language: Literal["fr","ar"]="fr", tender: int|None (ge=1)=None)`;
    `AnswerOutcome = Literal["answered","needs_input","out_of_scope","unavailable","refused","fallback","tool_failed"]`;
    `AssistantAnswer(outcome, reason: str|None, route: str|None, language, level: DataLevel, sentences: list[Sentence],
    citations: list[Citation], conflicts: list[ConflictFlag], notes: list[str], fictitious_corpus: bool)`;
    `NatureResult(nature: Nature|None, category: Category|None, source: Literal["tender","question","none"],
    question_nature: Nature|None, tender_nature: Nature|None)`.
  - `texts.py`: one dict `TEXTS[key][lang]` for `fr` and `ar` with every code-written string: procedure names (three
    outcomes: `simplified`, on-bound, undetermined), category names (four), the simplified invitation rule's name,
    `committee_to_confirm`, the rule status phrases (confirmed, to confirm, inactive), one phrase per `Missing`
    reason of `proc_rules.citations`, one per `route_committee` reason, `version_not_loaded`, the needs-input questions
    (`nature_unknown`, `category_unknown`, `tender_missing`, generic `needs_input` asking for the estimated amount
    including tax in digits and the nature), `search_unavailable`, `no_hit`, `article_not_found`, `out_of_scope`,
    `nature_from_tender`, `excerpt_other_language`, `decree_not_loaded`, conflict source captions, group captions for
    the code answer, units (`dt_ttc`, `days`), and a `humans_decide` footer. No digit in any string (the skeleton's
    draft alphabet rejects digits in fixed texts). Arabic strings must contain Arabic letters.
  - `nature.py`: `detect_nature(question: str) -> Nature | None`, `detect_it(question: str) -> bool | None` (True
    for an IT/telecom keyword, False for an explicit non-IT marker, None otherwise), `nature_of_tender_kind(kind: str|None)
    -> Nature|None`, `category_of(nature, it) -> Category|None`, `resolve(question, tender_kind) -> NatureResult`.
    Matching is on a normalised form (lower case, French accents stripped, Arabic normalised: alef variants to bare
    alef, taa marbuta kept, tatweel and diacritics removed) with word boundaries. Lexicons (extend only with these
    stems): works `travaux`, `أشغال`/`اشغال`; supplies `fourniture(s)`, `acquisition`, `تزويد`, `اقتناء`; services
    `service(s)`, `prestation(s)`, `خدمات`; studies `étude(s)`, `دراسة`/`دراسات`; IT `informatique`, `télécom*`,
    `logiciel(s)`, `إعلامية`/`اعلامية`, `اتصالات`; non-IT `non informatique`, `hors informatique`, `غير إعلامية`.
    The tender kind mapping is `works`->works, `study`->studies, anything else->None.
  - `contract.py`: re-exports the models, `SCHEMA = "proc_assistant"` (reserved, no table), and `health()` built like
    `proc_rules/contract.py:18-20`. `service.py`: `health(schema)` returning `ModuleHealth` like proc_rules' service
    (read it first). U5 extends both files.
- **Tests:** `test_nature.py`: each lexicon word in fr and ar gives its nature; two natures in one question give
  `None`; no nature word gives `None`; accents and case do not matter (`Travaux`, `TRAVAUX`, `études`/`etudes`);
  a word containing a stem is not matched (`servicesxyz` no, `prestataire` no); category: works, services; supplies
  with IT gives `it_telecom_studies_and_supplies`, with non-IT gives `other_supplies_and_services`, with neither gives
  `None`; studies likewise (`other_studies`); `resolve` with tender kind `works` and a question saying supplies gives
  works with both natures recorded; tender kind `supplies_services` with no question nature gives `None`.
- **Done when:** `cd platform && pytest modules/proc_assistant app/tests/test_architecture.py -rs` is green and
  `lint-imports` passes.

### U3: Fact tools and conflict detection

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U2 (models, texts)
- **Files:** `platform/modules/proc_assistant/ports.py`, `platform/modules/proc_assistant/facts.py`,
  `platform/modules/proc_assistant/tests/test_facts.py`, `platform/modules/proc_assistant/tests/test_conflicts.py`
  (all new)
- **Change:**
  - `ports.py`: `@dataclass(frozen=True) class Ports` with callables `select_procedure`, `route_committee`,
    `committee_case` (the `CommitteeCase` constructor), `citation_state`, `corpus_text_id` (wrapping
    `get_catalogue().corpus_text_id`), `get_deadline`, `get_article`, `list_texts`, `search`, `get_tender`,
    `tender_risk`, `j120_milestones`, `legal_offer_validity`, and
    `default_ports()` binding them to `modules.proc_rules.contract`, `modules.proc_legal.contract`,
    `modules.proc_contracts.contract`, `modules.proc_or.contract`. No other import of another module anywhere in
    `proc_assistant`.
  - `facts.py`: `Collector` (per request: `outputs: dict[str, BaseModel]`, `tags: dict[str, dict[str, SourceTag]]`
    keyed by tool name then group path prefix, `citations: list[Citation]`, `conflicts: list[ConflictFlag]`,
    `notes: list[str]`). Output models, every field documented as opaque or numeric:
    `CitationFacts(article: str, version: str, title: str, excerpt: str, fictitious_note: str|None)`;
    `ProcedureFacts(name: str, category: str, status: str, boundary_note: str|None)`;
    `CommitteeFacts(name: str, status: str)` (name is the routed committee or "à confirmer");
    `InvitationFacts(name: str, days: int|None, status: str)`;
    `ProcedureBrief(procedure, committee: CommitteeFacts, invitation: InvitationFacts|None, citation: CitationFacts)`
    (`citation` is article 50's);
    `ArticleBrief(citation)`; `SearchBrief(hit_1: CitationFacts, hit_2: CitationFacts|None, hit_3: CitationFacts|None)`;
    `TenderBrief(lot: str, status: str, nature: str, opening: date|None, j120: date|None, legal_end: date|None,
    days_left: int|None, risk: str|None)`.
    Functions, each recording its output, tags, citations and conflicts in the collector and returning the output:
    `procedure_brief(amount, nature_category, *, lang, as_of, ports, collector)`,
    `article_lookup(article, *, ...)`, `legal_search(query, *, ...)`, `tender_brief(tender, *, ...)`, with the
    behaviour in the Approach (steps 3 and 4). Exceptions: `NatureUnknown`, `CategoryUnknown`, `ArticleNotFound`,
    `NoHit`, `TenderNotFound` (all subclasses of `AssistantError(Exception)`), `SearchUnavailable` re-raised
    untouched.
    `COMMITTEE_STAGE = "opening"` (see open questions), `cite(rule_id, *, ports, lang, as_of, collector) ->
    CitationFacts` (Approach step 4), `decree_text_id(ports) -> str | None` (single `rank == "decree"` text),
    `excerpt_of(lookup, lang) -> tuple[str, bool]` (text, other-language flag), conflict helpers.
    The `ProcedureBrief` tags: `procedure` from `select_procedure`'s `RuleResult` (`kind`, `status`, `boundary` when
    `at_boundary_inclusivity_to_confirm` is in `flags`, `rule_id`); `committee` from `route_committee`'s result;
    `invitation` from the `DeadlineRule` (`kind`, `status`); `citation` from the cited rule's status and the
    `ArticleLookup` (`label`, `fictitious`). Never call `article_50_check` to name a procedure; never call
    `confirm_rule` or any other write. `TenderBrief` tags: `status`, `nature`, `lot`, `opening` internal (origin tracking);
    `j120` contractual (origin tracking); `legal_end` legal, status from the `legal_offer_validity` result; `days_left`
    internal; `risk` internal, simulated.
    Amounts: `article_50_check` takes a float; pass `float(amount)`; thresholds come back from `details` and are
    converted with `Decimal(str(x))`.
- **Tests** (fake `Ports` built from a `Catalogue(dict)` copy of the article 50 and commission entries, a fake corpus
  of `ArticleLookup` objects and `TenderLot` objects; no database):
  `test_facts.py` (the fake ports wrap the real `select_procedure` / `route_committee` / `citation_state` over a
  `Catalogue(dict)` built from the shipped YAML, so the outcomes are proc_rules' own; a confirmed rule is simulated by
  a fake `citation_state` returning `status="active"` with a version):
  works amount strictly inside the range gives the simplified procedure and the simplified invitation rule;
  exactly at the minimum and exactly at the maximum give the on-bound text, `boundary` flag, no invitation rule;
  one millime above the maximum and one millime below the minimum give the undetermined text, no invitation rule,
  and never the words "appel d'offres"; each of the four categories reads its own bounds;
  `nature_category="unknown"` raises `NatureUnknown`, `"unknown_category"` raises `CategoryUnknown`;
  `test_committee_to_confirm_when_undetermined` for every zone on the shipped catalogue;
  `test_committee_routed_when_confirmed` (fake routed result: committee id, article, version, no `to_confirm` flag);
  `test_unconfirmed_rule_flagged_and_status_token` (shipped catalogue: every group `to_confirm`, status token says
  not confirmed with the reason); `test_unconfirmed_rule_version_basis_is_corpus` (citation from the corpus version
  in force at `as_of`, `version_basis="corpus_unconfirmed"`: two versions, the one effective before `as_of` wins);
  `test_confirmed_rule_uses_confirmed_version` (active state with version v1 while v2 is in force: v1 is cited,
  `version_basis="confirmed"`); bound text id preferred over the rank fallback; no decree text gives
  `version_not_loaded` and a note; excerpt in the reply language, other language with a flag when missing, cut at 1,200 characters with "[…]"
  and verbatim prefix; `article_lookup` missing article raises `ArticleNotFound`; `legal_search` maps up to three hits
  with their own labels (a guide hit is `recommendation`), zero hits raises `NoHit`, `SearchUnavailable` propagates;
  `test_tender_brief_has_no_confidential_field`; `tender_brief` picks the lot with the fewest days left; a tender with
  no lots raises `TenderNotFound`; a `legal_offer_validity` result with value `None` (ceiling reading) gives
  `legal_end=None` and no `offer_validity` conflict.
  `test_conflicts.py`: a rule citing an article absent from the corpus text version used gives one
  `citation_missing` naming the rule id with its article and the text title with its version; a cited article present gives none; J120 one day after the legal end
  gives `offer_validity` naming the tracking sheet and the decree; equal dates give none; source captions in `ar`
  are Arabic.
- **Done when:** `cd platform && pytest modules/proc_assistant -rs` green, `lint-imports` passes.

### U4: Sentences, labels and grounding barrier

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1 (`AgentReply.spans`, `ReplySpan`), U2 (models, texts)
- **Files:** `platform/modules/proc_assistant/sentences.py`, `platform/modules/proc_assistant/tests/test_sentences.py`
  (both new)
- **Change:** pure functions over agent contract objects:
  - `split(text: str, spans: list[ReplySpan]) -> list[tuple[int, int]]`: sentence boundaries as in Approach step 6,
    never inside a span; whitespace-only pieces dropped.
  - `label_sentences(reply: AgentReply, tags: dict[str, dict[str, SourceTag]]) -> list[Sentence]`: for each sentence,
    the facts whose span lies inside it; a fact with `source == "tool"` gets the tag of the longest group prefix of its
    `path` under its `tool`; labels ordered legal, contractual, internal; none gives `["recommendation"]`; flags are the
    union of the tags' flags, in the `Flag` order.
  - `grounding_problems(reply: AgentReply, tags, lang: str) -> list[str]`: (a) for each sentence holding a tool fact
    whose group tag has a status other than `active`, the fact of that group's `status` path must be in the same
    sentence (problem kind `unconfirmed_without_status`); (b) the text outside spans, normalised as in
    `nature.py`, checked against `FORBIDDEN_OUTSIDE_FACTS` (fr: `appel d'offres`, `appels d'offres`,
    `procédure simplifiée`, `procédures simplifiées`, `commission`, `commissions`, `consultation`; ar: `طلب عروض`,
    `طلب العروض`, `طلبات العروض`, `إجراءات مبسطة`, `الإجراءات المبسطة`, `لجنة`, `اللجنة`, `لجان`) and
    `NUMBER_WORDS` (fr: deux to seize, vingt, trente, quarante, cinquante, soixante, cent, cents, mille, million,
    millions, milliard; ar: the cardinal words three to ten, twenty to ninety, `مائة`/`مئة`, `ألف`/`آلاف`, `مليون`;
    not "un/une/واحد"). Returns the problem kinds (`vocabulary`, `number_word`).
  - `code_answer(collector, lang) -> list[Sentence]`: one sentence per recorded group in tool order,
    `"<caption> : <values joined by ', '>"`, labels and flags from that group's tag.
- **Tests** (`test_sentences.py`, hand-built `AgentReply`, `Fact`, `ReplySpan`): `test_split_ignores_dots_inside_spans`
  (an opaque excerpt with three dots and a version `v2.1` stays in one sentence); `test_split_arabic_question_mark`;
  `test_split_newlines`; `test_sentence_without_tool_fact_is_recommendation`; `test_user_fact_only_is_recommendation`;
  `test_mixed_sentence_lists_both_labels` (legal before contractual); `test_flags_follow_tags` (to_confirm,
  inactive, fictitious, simulated, boundary); `test_barrier_procedure_word_outside_span` (fr and ar);
  `test_barrier_accepts_word_inside_span` (an opaque `appel d'offres` fact passes);
  `test_barrier_unconfirmed_fact_without_status` (a `to_confirm` procedure name alone in a sentence fails; with its
  status token in the same sentence it passes; an `active` group needs no status token); `test_barrier_number_word`
  (`cinquante`, `ثلاثة`); `test_barrier_accepts_un_une`; `test_code_answer_one_sentence_per_group_with_its_label`.
- **Done when:** `cd platform && pytest modules/proc_assistant -rs` green, `lint-imports` passes.

### U5: Agent spec and the ask service

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1, U2, U3, U4
- **Files:** `platform/modules/proc_assistant/spec.py` (new), `platform/modules/proc_assistant/service.py`,
  `platform/modules/proc_assistant/contract.py`, `platform/modules/proc_assistant/README.md` (new, French),
  `platform/modules/proc_assistant/tests/test_spec.py` (new), `platform/modules/proc_assistant/tests/test_service.py`
  (new)
- **Change:**
  - `spec.py`: `TASKS = ("proc.assistant_route", "proc.assistant_bind", "proc.assistant_draft")`;
    `build_spec(lang, as_of, ports, collector) -> AgentSpec` with the five routes and four tools of the Approach.
    Tool `func`s are closures over `facts.*` with `lang`, `as_of`, `ports`, `collector`. `opaque_fields`,
    `required_fields` (Approach step 3, plus every group's `status`), `units` (per language from `texts.py`), `view_names` (French words describing each field so
    the draft model knows what a token means; no digit), `labels` (fr/ar captions), `level` as in the Approach.
    `system_prompt` (French, no digit) tells the model: answer only with the tokens given; one fact source per
    sentence; never name a procedure, a commission or a number in words (use the tokens); put each rule's status
    token in the sentence that reports the rule; never present a rule as settled when its status says it is to
    confirm; never advise an award, approval, signature, notification or payment. `texts` for every `TEXT_KEYS`
    key in fr and ar.
  - `service.py`: `ask(request: AskRequest, *, as_of: date|None=None, ports: Ports|None=None) -> AssistantAnswer`
    composed of `prepare(request, as_of, ports) -> Prepared(spec, agent_request, collector, nature, level)` and
    `finish(reply, prepared, lang) -> AssistantAnswer`, with `run` called between them. `level_for(request, ports)`
    as in Approach step 1. `as_of` defaults to today in `Africa/Tunis` (use the helper proc_contracts or proc_rules
    already uses for "today"; if none is on a contract, `datetime.now(ZoneInfo("Africa/Tunis")).date()`).
    Context keys: `nature_category` (the category, or `unknown` / `unknown_category`), `query`, and `tender` only
    when given. `finish` applies Approach step 6 (outcome mapping table below), appends the `humans_decide` footer to
    `notes`, and never raises: an unexpected exception inside `finish` gives outcome `unavailable` with the fixed text.
  - `contract.py`: export `ask`, `AskRequest`, `AssistantAnswer` and the models.
  - `README.md` (French): purpose, the flow, the label rules, the barrier, what is fictitious, the owed real run.

  Outcome mapping in `finish`:

  | Agent outcome | Condition | Answer outcome, reason, sentences |
  | --- | --- | --- |
  | `answered` | barrier passes | `answered`, none, labelled sentences |
  | `answered` | barrier fails | `fallback`, `grounding`, code answer |
  | `fallback` | any | `fallback`, `draft`, code answer |
  | `tool_failed` | error `NatureUnknown` / `CategoryUnknown` | `needs_input`, `nature_unknown` / `category_unknown`, the question |
  | `tool_failed` | `MissingContext` on `tender_brief` | `needs_input`, `tender_missing` |
  | `tool_failed` | `SearchUnavailable` / `NoHit` / `ArticleNotFound` / `TenderNotFound` | `tool_failed`, snake-case reason, fixed text |
  | `needs_input`, `out_of_scope`, `refused`, `unavailable`, other `tool_failed` | | same outcome, skeleton text as one `recommendation` sentence |

- **Tests:** `test_spec.py`: `build_spec` succeeds in fr and ar (the skeleton validates names, prompts, texts, opaque
  and required paths at construction); routes and tools as listed; `test_every_tool_is_read_only`;
  `test_module_calls_only_read_functions` (AST scan of `platform/modules/proc_assistant/*.py` for attributes taken from
  the four contracts; allowed set: `select_procedure`, `route_committee`, `CommitteeCase`, `citation_state`,
  `get_catalogue`, `get_deadline`, `get_article`, `list_texts`, `search`, `get_tender`, `tender_risk`,
  `j120_milestones`, `legal_offer_validity`, plus model and exception names; `confirm_rule`,
  `repair_confirmation_audit` and `import_source` are named as forbidden); `test_no_digit_in_prompt_and_texts`; `test_confidential_tool_level`.
  `test_service.py` (fake ports; `finish` driven with hand-built `AgentReply` objects, since `run` cannot take a model
  in module tests): `test_level_confidential_for_tender_in_evaluation` (four statuses, and a digit run in the question
  naming such a tender), `test_level_internal_otherwise`; `test_context_carries_unknown_nature`;
  `test_nature_unknown_becomes_needs_input`; `test_category_unknown_becomes_needs_input`;
  `test_tender_missing_becomes_needs_input`; `test_search_unavailable_text`; `test_barrier_failure_gives_code_answer`;
  `test_skeleton_fallback_gives_code_answer`; `test_citations_come_from_collector` (the model's text does not affect
  `citations`); `test_fictitious_corpus_flag`; `test_humans_decide_note`; `test_finish_never_raises`.
- **Done when:** `cd platform && pytest modules/proc_assistant app/tests/test_architecture.py -rs` green,
  `lint-imports` passes.

### U6: HTTP route, access entry, inference tasks

- **Module:** `platform/modules/proc_assistant`, `platform/app`, `platform/modules/inference`
- **Depends on:** U5
- **Files:** `platform/modules/proc_assistant/adapters/__init__.py` (new),
  `platform/modules/proc_assistant/adapters/http.py` (new), `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/modules/inference/registry.yaml`,
  `platform/app/tests/test_api_assistant.py` (new)
- **Change:**
  - `http.py`: `router = APIRouter(prefix="/assistant", tags=["assistant"])`;
    `@router.post("/ask", response_model=AssistantAnswer) def ask(req: AskRequest)` calling `contract.ask(req)`.
    No user argument, no write, no audit event.
  - `api.py`: import the router and add it to the tuple at `:50-51`. One import line, one tuple entry.
  - `access.py`: one line after `:82`: `("POST", "/assistant/ask"): READ_TENDERS,` (legal_admin is not included:
    the tender route reads tender data, which legal_admin may not read; see open questions).
  - `test_access.py`: one `LITERAL_MATRIX` line after `:225` (`("POST", "/assistant/ask"): _READ,`) and `+ 1` with
    a short comment appended to the sum at `:235`. Nothing else.
  - `registry.yaml`: three lines after `:48`, same shape as `proc.legal_qa`:
    `proc.assistant_route` (decide), `proc.assistant_bind` (decide), `proc.assistant_draft` (generate), model
    `lunaroute.chat`, fallbacks `[ollama.chat]`.
- **Tests:** `test_api_assistant.py` with `signed_in_client` (`modules/identity/testing.py:37`) and
  `monkeypatch` of `modules.proc_assistant.adapters.http.contract.ask` (or the name the adapter calls):
  `test_post_returns_answer_shape`; `test_question_too_long_is_422`; `test_empty_question_is_422`;
  `test_language_other_than_fr_ar_is_422`; `test_tender_zero_is_422`; `test_legal_admin_is_403`;
  `test_unsigned_is_401`. The matrix tests in `test_access.py` cover every role.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_api_assistant.py
  app/tests/test_architecture.py modules/inference -rs` green, `lint-imports` passes.

### U7: End-to-end proof through inference's runtime

- **Module:** `platform/app/tests`
- **Depends on:** U5
- **Files:** `platform/app/tests/test_assistant_end_to_end.py` (new)
- **Change:** copy the harness of `app/tests/test_agent_end_to_end.py` (the `clean_tracing` autouse fixture,
  `RecordingAdapter`, `harness`, `scripted`, `agent_messages`, `numeric_outside_tokens`), with a registry holding the
  three `proc.assistant_*` tasks. Load the fictitious corpus into the memory store
  (`modules.proc_legal.service._reset_memory()` then `contract.load_source_file` / `contract.import_source` on
  `modules/proc_legal/tests/fixtures/fictif_decret_v1_fr.yaml`, `fictif_decret_v1_ar.yaml`, `fictif_decret_v2_fr.yaml`,
  as `app/tests/test_api_legal.py` does). Use the real rule catalogue (it is in the repository). Pass `as_of` after the
  v2 effective date. The scripted draft uses the tokens; work out token numbers from `reply.facts` order (user spans
  first, then tool facts in output order) by printing once while writing the test, then hard-code them.
- **Tests:**
  - `test_demo_works_question` (fr): a works question with an estimate strictly inside the works simplified range;
    script `reply:<letter of procedure route>` then a draft naming procedure, committee, article and
    version tokens with each group's status token. Assert: outcome `answered`; route `procedure`; one sentence
    contains the simplified procedure's name inside a span and is labelled `legal` with `to_confirm` (no rule is
    confirmed on the shipped catalogue, and the fictitious corpus can never confirm one); one sentence holds the
    committee "à confirmer" (`legal`, `to_confirm`); the article 50 citation has version `v2`, `version_basis`
    `corpus_unconfirmed`, `fictitious` true; `fictitious_corpus` true; a `citation_missing` conflict names article 51
    (cited by the invitation rule, absent from the fictitious decree) and both sources; no message sent to the model contains a digit outside a token (`numeric_outside_tokens`); the
    amount's digits never appear in any sent message.
  - `test_demo_works_question_ar`: same in Arabic; sentences split on `؟`/`.`; labels present.
  - `test_unknown_nature_asks`: a question with an amount and no nature word; outcome `needs_input`, reason
    `nature_unknown`; exactly one model call (the route), no draft call.
  - `test_missing_amount_asks`: works question without digits gives `needs_input`.
  - `test_barrier_rewrites_unflagged_rule`: draft that reports the procedure token without its status token;
    outcome `fallback`, reason `grounding`.
  - `test_barrier_rewrites_invented_procedure`: draft that writes "appel d'offres" in words outside a token; outcome
    `fallback`, reason `grounding`; sentences come from the code answer.
  - `test_article_question`: "que dit l'article <n>" route `article`, citation v2, excerpt verbatim prefix of the
    fixture text.
  - `test_tender_in_evaluation_sends_nothing_external`: synthetic tender (conftest dataset, pick a lot whose status is
    `under_evaluation`, or monkeypatch the ports) with only an external model of clearance `internal`: outcome
    `unavailable`, `RecordingAdapter.sent` empty.
  - `test_out_of_scope`: route `hors_sujet` gives the fixed text labelled `recommendation`.
- **Done when:** `cd platform && pytest app/tests/test_assistant_end_to_end.py -rs` green, no skip.

### U8: Web library for the assistant

- **Module:** `web/`
- **Depends on:** U6 (the access line and the response shape)
- **Files:** `web/lib/assistant.ts` (new), `web/tests/assistant.test.ts` (new)
- **Change:** `assistant.ts` (pure, no `server-only` import): TypeScript types mirroring `AssistantAnswer`,
  `Sentence`, `Citation`, `ConflictFlag`, `Label`, `Flag`; `QUESTION_MAX = 4000`;
  `ASSISTANT_ROLES` (the `READ_TENDERS` roles); `canAsk(roles)`; `parseTender(raw: FormDataEntryValue|null):
  number | null | "invalid"`; `cleanQuestion(raw)` (trim, reject empty or longer than `QUESTION_MAX`);
  `askError(status: number): "invalid" | "forbidden" | "unavailable"` (422 and 400 invalid, 401 and 403 forbidden,
  else unavailable); `labelKey(label)` and `flagKey(flag)` returning message keys under `assistant.labels` /
  `assistant.flags`; `isAnswer(value: unknown): value is AssistantAnswer` (shape guard).
- **Tests:** `assistant.test.ts`: role parity with the `("POST", "/assistant/ask")` line of `platform/app/access.py`
  (read as in `alerts.test.ts`); `askError` for 0, 400, 401, 403, 422, 500, 503; `parseTender` for empty, `"12"`,
  `"0"`, `"-3"`, `"1.5"`, `"abc"`; `cleanQuestion` at 0, 1, 4000 and 4001 characters; `isAnswer` accepts a full
  answer and rejects one without `sentences`. Message keys are checked in U9's own test file, so this file is green
  on its own.
- **Done when:** `cd web && npm run typecheck && npm test` pass.

### U9: Legal assistant screen

- **Module:** `web/`
- **Depends on:** U8
- **Files:** `web/app/[locale]/(rassed)/rassed/legal/page.tsx`, `web/app/[locale]/(rassed)/rassed/legal/actions.ts`,
  `web/app/[locale]/(rassed)/rassed/legal/ask-form.tsx` (all new), `web/components/rassed-tabs.tsx`,
  `web/messages/fr.json`, `web/messages/ar.json`, `web/tests/assistant-messages.test.ts` (new)
- **Change:**
  - `actions.ts` (`"use server"`): `ask(_previous, form)` reads the locale as `alerts/actions.ts` does, validates with
    `cleanQuestion` and `parseTender`, calls `apiPost("/assistant/ask", {question, language: locale, tender})`, returns
    `{answer: AssistantAnswer | null, error: "invalid"|"forbidden"|"unavailable"|null, question}`. No redirect.
  - `ask-form.tsx` (client): `useActionState`; a labelled `textarea` (`maxLength={QUESTION_MAX}`), an optional numeric
    input for the tender number, a submit button; errors with `role="alert"`; the answer: each sentence followed by its
    label badges and flag badges; a "Sources" list with each citation's title, article, version (wrapped in
    `dir="ltr"` spans), effective date (formatted like the alerts page) and excerpt in a `<blockquote>`; a
    "Conflits" list showing both sources of each flag; each citation also shows its `version_basis` and
    `rule_status` in words, and a `legal` badge is always followed by its `to_confirm`/`inactive` badge when the
    sentence carries one; a banner when `fictitious_corpus`; the notes, including the
    humans-decide footer. Uses logical CSS properties only and existing classes (`panel`, badges as in the alerts page).
  - `page.tsx` (server): title and lede; `currentUser()`; when `canAsk(user.roles)` is false, a `panel-empty` notice
    and no form; otherwise the form.
  - `rassed-tabs.tsx`: add `{ href: "/rassed/legal", key: "legal" }` after alerts.
  - `fr.json` / `ar.json`: `rassedNav.legal` ("Assistant juridique" / Arabic), and an `assistant` block: `title`,
    `lede`, `question`, `questionHint` (type the amount in digits, give the nature), `tender`, `tenderHint`, `submit`,
    `sources`, `article`, `version`, `effective`, `conflicts`, `conflictBetween` (ICU with `{a}` and `{b}`),
    `fictitious`, `notAllowed`, `versionBasis.{confirmed,corpus_unconfirmed,not_loaded}` (version confirmée par une
    personne / version du corpus, règle non confirmée / version non chargée), `ruleStatus.{active,to_confirm,inactive}`,
    `labels.{legal,contractual,internal,recommendation}`
    (`légal`, `contractuel`, `interne`, `recommandation`), `flags.{to_confirm,fictitious,simulated,boundary}`,
    `errors.{invalid,forbidden,unavailable}`. Every Arabic value contains Arabic letters.
- **Tests:** `web/tests/assistant-messages.test.ts`: for every `Label` and `Flag`, `labelKey`/`flagKey` resolves to a
  non-empty string in both `fr.json` and `ar.json`; every `askError` value has an `assistant.errors` entry in both;
  `rassedNav.legal` exists in both. `web/tests/i18n.test.ts` (parity, Arabic letters) stays green.
- **Done when:** `cd web && npm run typecheck && npm test && npm run build` pass.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; U1 is in `modules/agent`, U2 creates `modules/proc_assistant` and edits `pyproject.toml`; no shared file |
| 2 | U3, U4 | U3 needs U2; U4 needs U1 and U2; disjoint new files in `proc_assistant` |
| 3 | U5 | Needs U1 to U4; edits U2's `contract.py` and `service.py` |
| 4 | U6, U7 | Both need U5; U6 edits app wiring and the registry, U7 adds one test file; no shared file |
| 5 | U8 | Needs U6's access line and response shape |
| 6 | U9 | Needs U8's library |

## Test strategy

- Spec, tests and code line up through rules R1 to R10, each named with its test above, and through the boundary
  cases of the article 50 zones (inside, both bounds, one millime either side), the four categories, the four
  evaluation statuses and the two neighbouring statuses.
- Model behaviour is never assumed: module tests drive `finish` with hand-built `AgentReply` objects; the only tests
  that run the graph go through inference's runtime with a scripted `FakeAdapter` (U7), which is the seam the
  skeleton's own end-to-end test uses. No test needs AFI's data: the rule catalogue is in the repository, the corpus
  is the fictitious fixture set, tenders are the conftest synthetic dataset or fake ports. No skip anywhere
  (`AFI_TESTS_FORBID_SKIPS=1` in CI).
- Commands: `cd platform && lint-imports && pytest -rs`; `cd web && npm run typecheck && npm test && npm run build`.
- Not covered deterministically: the quality of a real model's drafting and routing in French and Arabic, and the
  real decree's content. Owed by a person: one run with the real decree imported and the real models (see
  Verification step 3). Browser QA of the screen in both directions is `/browser-verify` after the build.

## Edge cases

- Amount exactly on a bound (the works minimum or maximum): `select_procedure` gives `to_confirm_by_person`; the
  answer says a person must confirm, `boundary` flag, no procedure named.
- Amount one millime outside the range, or zero: `undetermined` (the catalogue names no procedure there yet); never
  "appel d'offres" invented by the assistant; negative amounts cannot be bound (the sign belongs to
  the value, rule 13) and `article_50_check` raises `ValueError` on them, which ends as `tool_failed`.
- Two numbers in the question (amount and a year): the skeleton asks the bind model to choose (`proc.assistant_bind`),
  "aucune" gives `needs_input`.
- A question naming two natures, or supplies without an IT marker: `needs_input` with the specific question.
- Tender given on screen whose kind is `supplies_services`: nature unknown, ask; tender kind `works` and a question
  saying "fournitures": works, `nature` conflict flag.
- No decree loaded, or two decree texts with the citation text unbound: citation version "non chargée", a note, no
  crash.
- A rule confirmed, then its catalogue values edited: `citation_state` reads `confirmation_outdated`, the answer says
  "à confirmer" again (proc_rules decides; the assistant reads the status on every request, no cache of its own).
- An `inactive` rule (internal rules waiting for AFI's note): flag `inactive`, never presented as applicable.
- Article present in French but not Arabic for an Arabic answer: French excerpt with the other-language note.
- Search index incomplete: `SearchUnavailable` gives the fixed "recherche indisponible" text, as #48 promised.
- A tender with no lot, or an unknown number: `TenderNotFound`, fixed text.
- A draft that writes "appel d'offres" or "cinquante" in words: code answer, reason `grounding`.
- An excerpt containing dots, colons, Arabic question marks: one sentence (spans protect it).
- Confidential level with only an external model configured: `unavailable`, nothing sent.

## Project rules

- **Numbers from code.** Thresholds, days, dates, articles and versions are tool outputs rendered by code (numeric
  facts or opaque fields). The skeleton's validator forbids digits outside tokens; the barrier (U4) forbids number
  words and procedure or commission names outside tokens. The model only orders and links tokens.
- **Humans decide.** Every tool is `effect="read"`; the AST test (R8) bounds the contract functions used to reads; the
  route is a POST that writes nothing and emits no event; the prompt forbids advising an award, approval, signature,
  notification or payment; the screen shows a humans-decide note and has no action button.
- **Data protection.** Every model call goes through `modules.agent.contract.run`, hence through `inference` by the
  three `proc.assistant_*` task names. Digits of the question (the estimate) are masked before any model call. A
  question tied to a tender in evaluation runs at `confidential`, which inference allows only on the local model; the
  tender tool is `confidential` always; tool outputs carry no bidder, awardee, amount or estimate (R9). Personal data
  is refused by inference's guards for any model (skeleton README).
- **Citations.** Every legal sentence carries its label from the tool's tag; every citation shows article and version
  (or says the version is not loaded); catalogue items whose status is `to_confirm` carry the `to_confirm` flag.
- **Languages.** Answers in the screen's language (fr or ar); all code texts in both; the screen is RTL in Arabic
  through the existing `dir` handling and logical CSS.
- **Module boundaries.** `proc_assistant` imports only `contract.py` of `agent`, `proc_rules`, `proc_legal`,
  `proc_contracts`, `proc_or`, and `kernel`; it is added to the independence contract (U2).
- **No issue numbers in code or comments.**

## Interaction surface

- **Agent contract consumers** (`AgentReply` gains `spans`): `app/tests/test_agent_end_to_end.py`,
  `modules/agent/tests/*`, and future product agents (#30, #87). The field is additive with an empty default; no
  existing assertion compares a whole `AgentReply`, which U1's done-when verifies by running those tests.
- **Module boundaries:** new imports from `proc_assistant` to four contracts and `modules.agent.contract`;
  `lint-imports` and `app/tests/test_architecture.py` (standard module shape) run in every unit's gate.
- **Schema:** none (no table, no migration; `SCHEMA` reserved).
- **Roles:** `POST /assistant/ask` for `READ_TENDERS` roles; `legal_admin`, `afi_agent`, `dalila_admin`,
  `super_admin` get 403 (matrix test). The web page shows a notice instead of the form to roles outside
  `ASSISTANT_ROLES`; area gating (`web/lib/access.ts`) already admits the Rassed roles.
- **Shared files edited:** `app/access.py` (one line), `app/tests/test_access.py` (one line and `+ 1`), `app/api.py`
  (one import, one tuple entry), `modules/inference/registry.yaml` (three lines), `pyproject.toml` (one module name),
  `web/components/rassed-tabs.tsx` (one tab), `web/messages/*.json` (new keys only). These change often on `main`;
  rebase conflicts there are expected to be line-level.
- **Events and jobs:** none; the assistant reads only. The daily job and the import do not touch it.
- **Screens:** new tab "Assistant juridique" in the Rassed tabs on every Rassed page, both languages; the tab row
  must still fit at narrow width (three tabs). CI's smoke script renders `/fr/rassed`, which now shows the extra tab.
- **proc_legal promise (#48):** `search` is wrapped as is and `SearchUnavailable` is told to the user.
- **proc_rules confirmations (#134):** `citation_state` reads the confirmation store (database in production, memory
  in tests; `platform/conftest.py` resets it before each test) and the legal corpus on every call, with proc_rules'
  own 30-second snapshot. The assistant adds no cache, so a confirmation shows in answers within that window. It
  never calls `confirm_rule`; confirmation stays a CLI act by a named person.

## Risks and open questions

- Non-blocking: **roles.** `legal_admin` is left out of `/assistant/ask` because the tender route reads tender data.
  If the decision-maker wants legal_admin to use the legal routes, the follow-up is to pass the caller's roles to
  `ask` and drop the tender route for a caller without a tender-reading role. Proceeding without it.
- Non-blocking: **committee stage.** `route_committee` needs a `stage`; the catalogue holds no routing rule, so every
  stage answers `undetermined` today. The plan uses `COMMITTEE_STAGE = "opening"` (the stage name proc_rules' own
  tests use). When routing rules are entered, the stage names they use must be checked against this constant.
- Non-blocking: **invitation rule for the simplified procedure.** The assistant shows
  `simplified_commission_invitation` only when `select_procedure` names `simplified`; that link is read from the
  catalogue's rule name. No other procedure gets a commission rule until the catalogue names one.
- Non-blocking: **the demo shows every legal sentence "à confirmer".** That is the truth after #134 with the
  fictitious corpus; "Done when" (procedure, committee, article, version) is met with the committee "à confirmer" and
  the corpus version marked unconfirmed. A person's run with the real decree and a confirmation is owed.
- Non-blocking: **nature from the tender** relies on the importer's classification of the object text, which the
  catalogue says must not decide article 50 alone; the answer says so in a note. A nature field confirmed by a person
  belongs to the tender record (later issue).
- Non-blocking: **words are not masked.** An estimate written out in words in the question would reach the model at
  the question's level. The screen hint asks for digits. The barrier covers the reply, not the question.
- Non-blocking: **residual grounding risk.** A sentence can pair two correct tokens wrongly ("the control commission
  convenes" with the opening commission's days). Opaque names and one-source-per-sentence prompting reduce it; a
  person reads the answer and decides (BF18).
- Non-blocking: the reply language is the screen's locale; the language module (#9, open only for its real-model run)
  is not called. Arabizi questions go to the route model as typed.
- Open blocker issues: #9 is open, but its code is merged and this plan does not call it (ruling: build on the
  language contract as it stands). #12, #11, #48 are closed.
- No BLOCKING question.

## Verification

1. Gates: `cd platform && lint-imports && pytest -rs` (no skip); `cd web && npm ci && npm run typecheck && npm test &&
   npm run build`; the Docker image build and smoke (`/dockerize-local`).
2. Real path, local stack: `docker compose up`; import the fictitious decree fixtures with the legal import CLI;
   sign in as a procurement officer; open `/fr/rassed/legal`; ask the works demo question with an amount in the works
   simplified range. Expected with a working model: the procedure "procédure simplifiée" flagged "à confirmer" (no
   rule is confirmed), the simplified invitation rule, the committee "à confirmer", article 50 version v2 marked
   unconfirmed with the "texte fictif" banner, a conflict for article 51, a label
   badge after every sentence. Same in `/ar/rassed/legal`, right to left. Without a model: the fixed "unavailable"
   text, no crash.
3. Owed by a person: the same question with the real decree imported (#48's owed import) and real models configured;
   check the route choice, the draft and the labels, and record the result on the issue.
4. Regression signs after merge: an `AgentReply` consumer failing on the new field; the access matrix count; a
   `proc.assistant_*` task missing from the registry (the route then answers `unavailable`).

## Out of scope

- The Director General briefing agent (#87), voice (#61, #91), confirming the catalogue against the decree (#73), the
  rule repository and its validation (#62).
- Conversation memory, follow-up questions in one thread.
- Penalty, OR scheduling or what-if questions through the assistant (the tools exist; routes can be added later).
- Language detection and Arabizi conversion of the question (#9's module).
- Any write: alerts, drafts, events.

## Design review

To be filled in by the planner after the Codex audit and red team.
