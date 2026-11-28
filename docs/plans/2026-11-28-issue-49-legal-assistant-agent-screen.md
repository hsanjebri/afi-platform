# Rassed: legal assistant, agent and screen

- **Issue:** #49
- **Status:** Draft (round 2, after audit round 1)
- **Kind / product:** features · rassed
- **Modules touched:** new `platform/modules/proc_assistant`, `platform/modules/proc_legal` (one additive argument),
  `platform/app` (router, access line, tests), `platform/modules/inference/registry.yaml`, `platform/pyproject.toml`,
  `web/`. The agent skeleton (`platform/modules/agent`) is **not touched**.
- **Plan item:** R1-08 (agent), R1-12 (legal assistant screen) · phase 1 · wave 2
- **Base:** `origin/main` at `ddbe2c5` (includes #134, rule confirmation)
- **Date:** 2026-11-28

## Context

AFI staff need to ask a procurement question in French or Arabic ("which procedure and which committee for a works
contract estimated at this amount?") and get an answer whose every fact comes from code: the procedure from the
article 50 thresholds of the rule catalogue, the committee from the catalogue's committee routing, the article and its
version with a verbatim excerpt from the legal corpus, and whether each rule has been confirmed by a person. Each
sentence says what kind of rule it reports (legal, contractual, internal, recommendation), and where two sources
disagree the screen shows both instead of picking one.

Audit round 1 showed that letting a model write the factual sentences cannot be made safe with token checks: a model
can add "Retenez un marché négocié" or "article un, version alpha" next to correct tokens. The decision-maker ruled
(issue comment "Ruling after audit round 1"): facts are rendered by code from fixed fr/ar templates with their label
known by construction; the model writes only a separate explanation block, labelled `recommendation`, refused on
closed lists; every model call of the assistant is `confidential`, so only a local model is admitted; with no local
model the answer is the facts alone.

"Done when" is proved with the fictitious corpus (labelled fictitious) and a scripted fake model through inference's
runtime. The run with the real decree, a person's confirmation and a real local model is owed by a person.

## Current state

Agent skeleton (`platform/modules/agent`), used as is:

- `contract.py:459` `run(spec, request) -> AgentReply`; `service.py:13` builds the graph with `InferenceModels()`, so no
  model can be injected into `run`. The only seam is inference's runtime: `app/tests/test_agent_end_to_end.py` scripts
  a `FakeAdapter` through `build_runtime` / `use_runtime` (only `app` may import those helpers).
- `contract.py:450-456` `AgentReply(text, outcome, route, facts, tool_calls, trace)`.
- Routing (`graph.py:127` onwards): a spec with exactly one route picks it in code, with no model call. Binding
  (`tools.py:116-141`): context parameters come from `AgentRequest.context`; only non-context parameters are bound
  from the question, so a tool whose inputs are all context parameters makes no bind call. One draft call follows
  (`generate`), plus at most `max_redrafts`.
- Masking (`placeholders.py:77`) masks digit-bearing spans only; words reach the model unchanged. `FactTable`
  (`placeholders.py:159-161`) deduplicates facts by display and keeps the first origin (`test_masking.py:158`), so
  `Fact.source/tool/path` cannot be trusted as per-occurrence provenance (audit round 1).
- Levels: `kernel/data_levels.py:11` `DataLevel`. The question message is sent at `AgentRequest.level`, each tool view
  at `ToolSpec.level`; inference refuses a model whose clearance is below the level
  (`app/tests/test_agent_end_to_end.py`: a confidential run with only an external model gives
  `unavailable/PolicyBlocked` and sends nothing).

Inference registry:

- `modules/inference/registry.yaml`: `ollama.chat` has `clearance: confidential` ("granted only for a local
  destination"), `lunaroute.chat` `internal`; `retrieval.embed` is served by `ollama.bge-m3` (confidential).
  Task entries look like `{task: proc.legal_qa, operation: generate, priority: live, model: lunaroute.chat,
  fallbacks: [ollama.chat]}` (`:48`). No Rassed agent task exists.
- `modules/inference/tests/test_registry.py:18-31` checks the shipped registry for a subset of tasks; nothing would
  fail if an assistant task were missing.

Rules (`proc_rules`, after **#134**, merged as `ddbe2c5`, closing #73: a legal rule is `active` only once a person has
confirmed its article and version in the corpus):

- `proc_rules/README.md` ("Statut effectif"): a `legal` rule reads `active` only with a recorded confirmation matching
  its fingerprint and an existing article in a non-fictitious law, decree or order version; otherwise `to_confirm` (or
  `inactive`); a non-active rule carries no version. Nothing is confirmed in the shipped catalogue; a fictitious
  version can never confirm (`proc_rules/citations.py:24-26`, `fictitious_version`).
- `proc_rules/contract.py:1-21` exports `select_procedure`, `route_committee`, `CommitteeCase`, `citation_state`,
  `get_catalogue`, `get_deadline`, `j120_milestones`, `legal_offer_validity`, ... and the write path `confirm_rule`.
- `proc_rules/procedure.py:18-27` `_amount` accepts `int | Decimal | float`; `:30` `article_50_check`; `:73`
  `select_procedure(category, estimated_ttc, cat=None)`: `value` is the catalogue's procedure id or `None`;
  `details.outcome` is `procedure`, `to_confirm_by_person` (on an unconfirmed bound) or `undetermined`; `status` and
  `flags` follow the effective status (`:90-96`). The catalogue names `procedure_in_range: simplified` and
  `to_confirm` below and above; categories `works`, `it_telecom_studies_and_supplies`,
  `other_supplies_and_services`, `other_studies`.
- `proc_rules/routing.py:17-20` `CommitteeCase(stage, category, estimated_ttc: Decimal)`; `:62` `route_committee`:
  `routed` with article and version only when the stage's routing rules are confirmed and one route matches; else
  `undetermined` with a reason. The shipped `committee_routing` is `[]`.
- `proc_rules/citations.py:42-55` `CitationState(..., status, text, article, version, effective_date, missing)`;
  `:108` `citation_state(rule_id)`; the shipped `citation_texts.decree` is `to_confirm` (unbound).
- `proc_rules/service.py:173-180` `get_deadline` carries the effective status and, only when active, article and
  version. `simplified_commission_invitation` cites article 51, `-3` working days, `to_confirm`.
- `proc_rules/service.py:52-80` `legal_offer_validity`: "A consumer must show a legal date to a user only when
  `details["citable"]` is true"; an unconfirmed `period` still returns its arithmetic date with `citable=False`
  (`:72-74`).
- `proc_rules/service.py:40-49` `j120_milestones`: contractual, from the tracking sheet.

Legal corpus (`proc_legal`):

- `contract.py:255` `get_article(text_id, article, version=None, at=None)`; `:261` `search(query, k, language,
  text_id, all_versions)` calls `service.search` (`service.py:215`), which calls `ix.search(query, k, language,
  text_id, current_only)` (`service.py:265`, `:268`); `RetrievalIndex.search` calls `retrieval.search(...,
  level=None)` (`search_index.py:87`), and retrieval then takes the collection's level as the query level
  (`retrieval/service.py:159-162`): a question would be embedded as `public`. `retrieval.search` already accepts
  `level` (`retrieval/contract.py`). Other implementers of `search(self, ...)`: `MemoryIndex`
  (`search_index.py:109`), `SearchIndex` protocol (`:12-16`), and test fakes in `proc_legal/tests/test_service.py`
  and `app/tests/test_api_legal.py`.
- Fictitious fixtures (`proc_legal/tests/fixtures/`): `fictif-decret-achats` (rank decree, v1 fr+ar, v2 fr), articles
  `1`, `2`, `50`, `50 bis`; `fictif-guide-achats` (guide). Tests run with `LEGAL_STORE=memory` (`platform/conftest.py:32`).

Tenders and OR:

- `proc_contracts/contract.py:121` `get_tender(n) -> list[TenderLot]`; `TenderLot.id` is `"11"` or `"11.2"`,
  `lot_index` 1-based (`:29-31`); `kind` (`:36`) is the only purchase-type signal (`works`, `study`,
  `supplies_services`, `supervision`), derived from the object text; `TenderStatus` (`:13`).
- `proc_or/contract.py:349` `tender_risk(n) -> TenderRisk | None` (`risk_display`, label "simulé").

API, access, web: routers in `modules/<m>/adapters/http.py`, listed at `app/api.py:50-52`; `app/access.py:82` and
`app/tests/test_access.py:225,235` (one line each and a count); `app/tests/test_architecture.py:15-19` (module
shape); `pyproject.toml:69-75` (independence list). Web: `web/lib/api.ts` `apiPost`; alerts page pattern
(`useActionState`, `role="alert"`); `web/components/rassed-tabs.tsx`; vitest, node env, `web/tests/**/*.test.ts`;
`web/tests/i18n.test.ts` (fr/ar parity, Arabic letters in every Arabic message). CI forbids skips
(`AFI_TESTS_FORBID_SKIPS=1`) and runs `npm run typecheck`, `npm test`, `npm run build`.

**What does not exist**

- No Rassed agent, no agent HTTP route, no assistant task in the registry.
- No way for `proc_legal.search` to keep a query's level.
- No parser for amounts, article references or tender and lot references in a question; no contract-nature
  extraction.
- No committee competence threshold and no confirmed legal rule: the committee is "à confirmer" and no version is
  confirmed on the shipped catalogue.
- No fictitious article about procedures or commissions (`51`, `58`, `72` are absent from the fictitious decree).
- No `/rassed/legal` page, no `web/lib/assistant.ts`, no component test setup in web.

## Approach

### Principles (each is a rule with a named test, see "Guarantees")

1. **Facts by code.** Every factual sentence is built by code from contract results with a fixed fr/ar template; its
   label and flags are set by the template, never inferred from model text.
2. **The model explains, apart.** The model writes one free explanation block, labelled `recommendation`, shown
   apart. It sees the masked question and a short topic phrase written by code, never a fact value. A closed-list
   guard refuses it; refusal or absence leaves the facts alone with a note.
3. **Local only.** Every model call (draft; the route and bind tasks exist but are never called) and the legal search
   embedding run at `confidential`. Inference admits only `confidential`-clearance (local) models.
4. **Ask, never guess.** Unknown nature, ambiguous amount, unknown or several targets give a question back, with no
   model call.
5. **Read only.** No write, no confirmation, no event.

### Request flow: `proc_assistant.contract.ask(AskRequest, *, as_of=None, ports=None) -> AssistantAnswer`

1. **Parse the question** (`parsing.py`, pure code, fr and ar):
   - **Target references.** Tender: `(appel d'offres|AO|marché|طلب العروض|طلب عروض|الصفقة)` followed by optional
     `n°|no|numéro|عدد|رقم` and an integer, optionally `.k` or `/k` for a lot; lot: `lot k` / `القسط k` (with or without
     a tender reference). The screen's optional `tender` and `lot` fields count as references too.
   - **Article references.** `(article|art.)` or `(الفصل|فصل)` followed by an integer and optional `bis|ter|مكرر`,
     normalised with `proc_legal.normalize_article_key`.
   - **Amount.** Digits consumed by a target or article reference, and a lone four-digit year `19xx`/`20xx` without
     a currency marker, are not amounts. Remaining numbers are parsed as `Decimal`: thousands grouped by spaces
     (including no-break spaces) or written plain; a decimal comma with 1 to 3 digits; a dot followed by 1 or 2 digits
     is a decimal point; a dot followed by exactly 3 digits is ambiguous (thousands or millimes) and gives
     `amount_ambiguous`; more than 3 decimals gives `amount_too_precise`. A number next to a currency or tax marker
     (`DT`, `TND`, `dinars`, `TTC`, `د.ت`, `دينار`) is preferred; exactly one candidate is the amount, several give
     `amount_ambiguous`. No float anywhere.
2. **Resolve the target** (`targets.py` via `proc_contracts.get_tender`): one reference resolves to the tender (most
   urgent open lot) or the lot; an unknown tender or lot gives the answer "référence inconnue" (outcome
   `needs_input`, reason `target_unknown`); two different references (question and screen disagree, or two in the
   question) give `needs_input`, reason `target_ambiguous`; a lot reference without any tender gives `needs_input`,
   reason `target_incomplete`.
3. **Nature and category** (`nature.py`): from the resolved tender's kind (`works`, `study`), else from the question by
   fixed fr/ar lexicons; exactly one nature or else unknown; the category needs an IT or non-IT marker for supplies
   and studies; a tender/question disagreement keeps the tender's nature and adds a `nature` conflict; a nature taken
   from the tender adds a note that it comes from the tracking sheet's classification, to confirm.
4. **Sections** (code decides what to compute; several may apply):
   - `tender` when a target resolved;
   - `article` when an article reference was found;
   - `procedure` when an amount was found (needs the category: unknown nature or category gives `needs_input`,
     reasons `nature_unknown` / `category_unknown`);
   - `search` when none of the above applies (query = the question).
   Any `needs_input` stops here: the answer carries the code question in `prompt`, no facts, no model call.
5. **Facts** (`facts.py`, each returns `Sentence`s, `Citation`s, conflicts and notes; all via `Ports`):
   - **procedure**: `select_procedure(category, amount)` with the `Decimal` amount. Sentences: the amount and
     category retained (`internal`); the procedure (`legal`): `procedure` outcome gives the procedure's name from
     `texts.py`, `to_confirm_by_person` gives "montant sur une borne : procédure à confirmer par une personne",
     `undetermined` gives "procédure non fixée par le catalogue pour ce montant : à confirmer". Committee:
     `route_committee(CommitteeCase(stage=COMMITTEE_STAGE, category, estimated_ttc=amount))`: `routed` gives the
     committee id with its article and version; otherwise "commission compétente : à confirmer" with the reason in
     words (`legal`). Invitation rule, only when the procedure id is `simplified`:
     `get_deadline("simplified_commission_invitation")`, "convocation des membres au moins N jours ouvrables avant
     l'ouverture des plis" (`legal`; N is `abs(days)` formatted by code; day type from `day_type`).
   - **citations** for every legal rule used (`citation_state`): active rule: `get_article(bound_text, article,
     version=confirmed)`, `version_basis="confirmed"`; rule not active: the bound corpus text or, when unbound, the
     single text of rank `decree`; the article in force at `as_of`, `version_basis="corpus_unconfirmed"`; no text:
     `version_basis="not_loaded"`. One citation sentence per rule: "Article A, version V" plus the basis in words
     (`legal`). The excerpt (verbatim, reply language or the other with a note, cut at 1,200 characters on a word
     boundary with "[…]") goes into `Citation`, never into a sentence.
   - **status**: every sentence from a rule carries the rule's effective status as flags (`to_confirm`, `inactive`)
     and, when not active, a status clause in the same sentence written by the template ("règle non confirmée :
     aucune confirmation enregistrée", one phrase per `missing` reason of `citation_state`). A sentence about a rule
     cannot be produced without its clause: the template takes the status as a required argument.
   - **article**: `get_article(decree, key, at=as_of)` (or the confirmed version if a rule citing it is active);
     unknown gives the sentence "article introuvable dans la version en vigueur" (`legal`).
   - **search**: `search(question, k=3, language=lang, level="confidential")`; each hit gives a citation sentence with
     the hit's own label (`legal`, `internal` or `recommendation` from `LegalHit.label`); `SearchUnavailable` gives
     the sentence "recherche juridique indisponible" (`internal`); no hit gives "aucun passage trouvé" (`internal`).
   - **tender**: status, nature (`internal`), contractual J120 (`contractual`, from `j120_milestones`), legal offer
     validity end shown only when `legal_offer_validity(...).details["citable"]` is true (with its article and
     version), otherwise "fin de validité légale : à confirmer" with no date (`legal`, `to_confirm`), days left
     (`internal`), risk display (`internal`, flag `simulated`). Never the awardee, any amount, estimate or bidder.
   - **conflicts**: `citation_missing` (a rule cites an article the corpus text used does not hold in the version
     used; names the rule with its article and the text with its version); `offer_validity` (only when the legal date
     is citable and differs from J120; names the tracking sheet and the decree); `nature` (step 3).
6. **Explanation** (`spec.py`, `explain.py`): the skeleton runs with an `AgentSpec` of exactly one route
   (`expliquer`) and one tool `topic` whose only input is the context parameter `topic` and whose output is
   `Topic(subject: str)`, a code phrase with no digit naming the sections asked (for example "procédure de passation
   selon le montant estimé et la nature du marché"). `AgentRequest(level="confidential")`, tool level
   `confidential`. So the skeleton makes no route call, no bind call, one draft call. The rendered `reply.text` is
   kept only when the outcome is `answered` and `check_explanation(text, lang)` returns no problem:
   - any digit (ASCII or Arabic-Indic) or number word (fr: `zéro`, `un`/`une` after `article`/`version`, `deux` to
     `seize`, `vingt`, `trente`, `quarante`, `cinquante`, `soixante`, `cent(s)`, `mille`, `million(s)`, `milliard(s)`,
     `premier`, `première`, `second(e)`, `deuxième` to `dixième`, `alpha`, `bêta`; ar: cardinals and ordinals one to
     ten, tens, `مائة`/`مئة`, `ألف`/`آلاف`, `مليون`, `الأول`/`الأولى`, `الثاني`...);
   - any article or version reference: `article(s)`, `art.`, `alinéa`, `version(s)`, `décret`, `arrêté`, `loi`, `الفصل`,
     `فصل`, `الفصول`, `نسخة`, `النسخة`, `صيغة`, `الأمر`, `أمر`, `قانون`;
   - any procedure name (fr: `appel d'offres` and plural, `procédure simplifiée` and plural, `consultation`, `gré à
     gré`, `marché négocié` and plural, `procédure négociée`, `négociation directe`, `concours`, `accord-cadre`,
     `marché cadre`, `procédure d'urgence`; ar: `طلب عروض`, `طلب العروض`, `طلبات العروض`, `إجراءات مبسطة`, `الإجراءات
     المبسطة`, `التفاوض المباشر`, `بالتفاوض`, `صفقة تفاوضية`, `مناظرة`, `استشارة`, `الاستشارة`, `اتفاق إطاري`,
     `صفقة إطارية`);
   - any committee name (fr: `commission(s)`, `comité(s)`, `haute instance`, `HAICOP`; ar: `لجنة`, `اللجنة`, `لجان`,
     `اللجان`, `الهيئة العليا`);
   - any rule-status word (fr: `confirmé(e)(s)`, `à confirmer`, `en vigueur`, `applicable(s)`, `obligatoire(s)`,
     `inactif`/`inactive`, `abrogé(e)`, `valide`, `légal(e)`/`légaux`; ar: `مؤكد`, `مؤكدة`, `نافذ`, `ساري`, `سارية`,
     `واجب`, `ملزم`, `ملغى`, `للتأكيد`, `قانوني`).
   Matching is on a normalised form (lower case, accents and Arabic diacritics stripped, alef variants unified,
   apostrophes unified) with word boundaries. A refused or missing explanation gives `explanation=None`,
   `explanation_status` `refused` or `unavailable`, and the note "explication indisponible ; les faits ci-dessus
   viennent du code". Any exception in the run is caught: facts alone.
7. **Answer**: `AssistantAnswer(outcome, reason, language, sections, sentences, citations, conflicts, explanation,
   explanation_status, notes, prompt, fictitious_corpus, level="confidential")`, notes ending with the
   humans-decide footer.

### Guarantees, each with the test that fails if it is broken

- **G1 Facts only from code.** Every `Sentence` comes from a template in `texts.py`; the model's text appears only in
  `explanation`. `test_service.py::test_model_text_never_in_sentences` (a scripted draft containing a procedure name is
  absent from every sentence) and `test_assistant_end_to_end.py::test_demo_works_question`.
- **G2 Label by construction.** Each template declares its label; a sentence's label never depends on the model.
  `test_facts.py::test_each_sentence_kind_has_its_label` (table of kind to label).
- **G3 Explanation guard on closed lists.** `test_explain.py` with the reviewers' examples, each refused:
  `test_refuses_marche_negocie` ("Retenez un marché négocié"), `test_refuses_article_premier` ("L'article premier fait
  foi"), `test_refuses_gre_a_gre` ("la voie applicable est le gré à gré"), `test_refuses_article_un_version_alpha`
  ("article un, version alpha"); plus one per list in Arabic, a digit, an Arabic-Indic digit, a status word, accents
  and case variants; and `test_accepts_plain_advice` (a neutral recommendation with no listed term passes).
- **G4 Local only.** `AgentRequest.level` and the tool level are `confidential`; the search passes
  `level="confidential"`; the registry routes the three assistant tasks to `ollama.chat` with no fallback.
  `test_spec.py::test_everything_confidential`; `app/tests/test_assistant_registry.py::test_assistant_tasks_local_only`
  (the repository's real `registry.yaml`: every model in each task's chain has clearance `confidential`, and
  `retrieval.embed` likewise); `test_assistant_end_to_end.py::test_external_model_only_gives_facts_alone` (only an
  external model configured: facts present, `explanation_status="unavailable"`, `RecordingAdapter.sent` empty).
- **G5 Search query keeps its level.** `proc_legal/tests/test_search_level.py::test_level_reaches_retrieval`
  (a recording stand-in for `retrieval.search` receives `level="confidential"`), `::test_default_level_unchanged`
  (no argument: `level=None` as today), `::test_existing_index_fakes_still_work` (a fake index without the
  argument is called without it when no level is given); `test_facts.py::test_search_passes_confidential`.
- **G6 Unconfirmed is never settled.** Every sentence from a non-active rule carries the flag and the status clause;
  `version_basis` is `confirmed` only when `citation_state` is active.
  `test_facts.py::test_unconfirmed_rule_sentence_has_flag_and_clause`,
  `::test_confirmed_rule_uses_confirmed_version`, `::test_unconfirmed_rule_version_basis_is_corpus`.
- **G7 Legal dates obey their gate.** `test_facts.py::test_legal_date_hidden_when_not_citable` (an unconfirmed
  `period` result with a non-null arithmetic date and `citable=False`: the sentence says "à confirmer" and the date's
  text appears nowhere in the answer), `::test_legal_date_shown_when_citable` (with article and version).
- **G8 Targets from the question.** `test_parsing.py` and `test_targets.py::test_tender_reference_in_question`,
  `::test_lot_reference_in_question`, `::test_unknown_tender_said_unknown`, `::test_unknown_lot_said_unknown`,
  `::test_two_references_ask`, `::test_screen_and_question_disagree_ask`, `::test_lot_without_tender_asks`.
- **G9 Exact amounts.** `Decimal` from parse to `select_procedure` and `CommitteeCase`.
  `test_parsing.py::test_amount_strictly_beside_threshold` (the works maximum plus one millime and minus one millime,
  written with a decimal comma, parse to the exact `Decimal`); `test_facts.py::test_amount_beside_threshold_outcome`
  (they give `undetermined` and the simplified procedure, and a recording port shows `select_procedure` and
  `CommitteeCase` received `Decimal` values equal to the parsed ones);
  `::test_more_than_three_decimals_refused`; `::test_dot_three_digits_ambiguous`; `::test_no_float_in_module` (AST
  scan: no `float(` call and no float literal used on an amount in `proc_assistant`).
- **G10 Ask, never guess.** `test_service.py::test_nature_unknown_asks_without_model_call`,
  `::test_category_unknown_asks`, `::test_amount_ambiguous_asks`; no draft call is made (`run` not called; checked by a
  stand-in `run` port that fails the test if called).
- **G11 No write.** `test_spec.py::test_module_calls_only_read_functions` (AST scan of `proc_assistant/*.py` for
  attributes taken from the contracts; allowed: `select_procedure`, `route_committee`, `CommitteeCase`,
  `citation_state`, `get_catalogue`, `get_deadline`, `get_article`, `list_texts`, `search`, `normalize_article_key`,
  `get_tender`, `tender_risk`, `j120_milestones`, `legal_offer_validity`, `run`, model and exception names;
  `confirm_rule`, `repair_confirmation_audit`, `import_source` named as forbidden).
- **G12 No bidder, awardee, amount or estimate of a tender in the answer.**
  `test_facts.py::test_tender_section_has_no_confidential_value` (a lot with an awardee and an amount: neither
  string appears in any sentence or note).

### Rejected alternatives

- Model-written factual sentences with token checks and fact spans (round 1): token integrity does not establish
  meaning, and the skeleton's facts keep only their first origin. Dropped, with `AgentReply.spans`.
- Model routing between sections: with no local model the facts must still be produced, so the sections are chosen
  by code from the parsed question. The skeleton still carries every model call (one route, code-picked).
- Keeping `internal` questions on an external model: worded estimates and bidder names pass masking (audit round 1).

## Work units

All paths are relative to the repository root. Python tests run from `platform/`. Unit sizes are accepted by the
decision-maker (ruling 8).

### U1: proc_legal search keeps the caller's level

- **Module:** `platform/modules/proc_legal`
- **Depends on:** none
- **Files:** `platform/modules/proc_legal/contract.py`, `platform/modules/proc_legal/service.py`,
  `platform/modules/proc_legal/search_index.py`, `platform/modules/proc_legal/tests/test_search_level.py` (new)
- **Change:** add `level: DataLevel | None = None` (from `kernel.data_levels`) as the last, keyword argument of
  `contract.search` and `service.search`; in `service.search` call the index with `level=level` **only when `level`
  is not None** (`ix.search(query, k, language, text_id, current_only, **({"level": level} if level is not None else
  {}))`), so existing fakes in `proc_legal/tests/test_service.py` and `app/tests/test_api_legal.py` keep working
  untouched. `SearchIndex.search` (protocol), `RetrievalIndex.search` and `MemoryIndex.search` gain
  `level: DataLevel | None = None`; `RetrievalIndex` forwards it to `retrieval.search(..., level=level)` in place of
  `level=None` (`search_index.py:87`); `MemoryIndex` ignores it. Docstring of `contract.search`: "level: the query's
  data level, forwarded to retrieval; None keeps the collection's level". No other change.
- **Tests:** `test_search_level.py`: `test_level_reaches_retrieval` (monkeypatch `search_index.retrieval.search` with a
  recorder returning `[]`; `RetrievalIndex().search(..., level="confidential")` records `confidential`);
  `test_default_level_unchanged` (no level: recorder gets `None`); `test_contract_forwards_level` (memory store with one
  fixture imported and a recording index passed through `service.search(..., index=recorder, level="confidential")`);
  `test_existing_index_fakes_still_work` (an index class whose `search` has no `level` parameter is called without it
  when `level` is None).
- **Done when:** `cd platform && pytest modules/proc_legal app/tests/test_api_legal.py -rs` green, `lint-imports` passes.

### U2: proc_assistant module, models and texts

- **Module:** `platform/modules/proc_assistant` (new)
- **Depends on:** none
- **Files:** `platform/modules/proc_assistant/__init__.py`, `contract.py`, `service.py`, `models.py`, `texts.py`,
  `tests/__init__.py` (all new, under `platform/modules/proc_assistant/`), and `platform/pyproject.toml` (add
  `"modules.proc_assistant"` to the independence contract's module list at `:69-75`)
- **Change:**
  - `models.py` (Pydantic): `Label = Literal["legal","contractual","internal","recommendation"]`;
    `Flag = Literal["to_confirm","inactive","fictitious","simulated","boundary"]`;
    `Nature = Literal["works","supplies","services","studies"]`; `Category` (the four article 50 keys);
    `SentenceKind = Literal["amount","category","procedure","committee","invitation","citation","article","search_hit",
    "search_unavailable","search_empty","tender_status","tender_nature","tender_j120","tender_legal_end",
    "tender_days_left","tender_risk"]`; `Sentence(kind, text, label: Label, flags: list[Flag]=[], rule_id: str|None=None)`;
    `Citation(rule_id: str|None, text_id, title, article, version: str|None, version_basis:
    Literal["confirmed","corpus_unconfirmed","not_loaded"], effective_date: date|None, label: Label,
    rule_status: Literal["active","to_confirm","inactive"], fictitious: bool, language: str, excerpt: str)`;
    `ConflictFlag(kind: Literal["citation_missing","offer_validity","nature"], subject, source_a, source_b)`;
    `AskRequest(question: str (1..4000), language: Literal["fr","ar"]="fr", tender: int|None (ge=1)=None,
    lot: int|None (ge=1)=None)`; `Section = Literal["procedure","article","search","tender"]`;
    `AssistantAnswer(outcome: Literal["answered","needs_input"], reason: str|None, language, sections: list[Section],
    sentences: list[Sentence], citations: list[Citation], conflicts: list[ConflictFlag], explanation: str|None,
    explanation_status: Literal["shown","refused","unavailable","not_requested"], notes: list[str], prompt: str|None,
    fictitious_corpus: bool, level: Literal["confidential"]="confidential")`.
  - `texts.py`: `TEXTS[key][lang]` for `fr` and `ar`, every code-written string, as templates with named fields
    (`str.format`): every sentence kind; procedure names (`simplified`), the on-bound and undetermined procedure
    phrases; category names; nature names; committee "à confirmer" and one phrase per `route_committee` reason; the
    status clause per `citation_state.missing` reason, and for `inactive`; version bases; needs-input questions
    (`nature_unknown`, `category_unknown`, `amount_ambiguous`, `amount_too_precise`, `target_unknown`,
    `target_ambiguous`, `target_incomplete`); notes (`nature_from_tender`, `excerpt_other_language`,
    `decree_not_loaded`, `explanation_unavailable`, `humans_decide`); conflict source captions; topic phrases per
    section (no digit); `dt_ttc`, `days`, `working_days`. Arabic strings contain Arabic letters.
    `normalise(text) -> str` (lower case, French accents and Arabic diacritics and tatweel removed, alef variants
    unified, apostrophes unified, whitespace collapsed), used by `parsing.py`, `nature.py` and `explain.py`. A helper
    `fmt_amount(Decimal, lang) -> str` (grouping with no-break spaces, decimal comma, three decimals only when the
    millimes are not zero; no float) and `fmt_date(date, lang)`.
  - `contract.py`: re-exports the models, `SCHEMA = "proc_assistant"` (reserved, no table), `health()` like the one
    in `proc_rules/contract.py`. `service.py`: `health(schema)` like proc_rules' service. U6 extends both.
- **Tests:** none of its own beyond import (U3 to U6 test these models); `app/tests/test_architecture.py` covers the
  module shape.
- **Done when:** `cd platform && pytest app/tests/test_architecture.py -rs` green, `lint-imports` passes.

### U3: Question parsing, targets and nature

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U2
- **Files:** `platform/modules/proc_assistant/parsing.py`, `platform/modules/proc_assistant/nature.py`,
  `platform/modules/proc_assistant/targets.py`, `platform/modules/proc_assistant/tests/test_parsing.py`,
  `platform/modules/proc_assistant/tests/test_nature.py`, `platform/modules/proc_assistant/tests/test_targets.py`
  (all new)
- **Change:**
  - `parsing.py` (uses `texts.normalise`): `Parsed(amount: Decimal|None, amount_problem: Literal["amount_ambiguous","amount_too_precise"]|None,
    articles: list[str], targets: list[TargetRef])`, `TargetRef(tender: int|None, lot: int|None)`;
    `parse(question) -> Parsed` with the rules of Approach step 1. Article keys normalised by a function passed in
    (`normalize_article_key` from proc_legal's contract, injected so the unit tests need no corpus).
  - `nature.py`: `detect_nature`, `detect_it`, `nature_of_tender_kind`, `category_of`, `resolve(question,
    tender_kind) -> NatureResult(nature, category, source, question_nature, tender_nature)` as in Approach step 3.
    Lexicons: works `travaux`, `أشغال`; supplies `fourniture(s)`, `acquisition`, `تزويد`, `اقتناء`; services
    `service(s)`, `prestation(s)`, `خدمات`; studies `étude(s)`, `دراسة`, `دراسات`; IT `informatique`, `télécom*`,
    `logiciel(s)`, `إعلامية`, `اتصالات`; non-IT `non informatique`, `hors informatique`, `غير إعلامية`.
  - `targets.py`: `resolve_target(refs: list[TargetRef], screen: TargetRef|None, get_tender) -> Target |
    TargetProblem` (`Target(tender: int, lot: TenderLot, lots: list[TenderLot])`, `TargetProblem(reason:
    Literal["target_unknown","target_ambiguous","target_incomplete"])`), rules of Approach step 2; for a tender with
    no lot named, the lot with the fewest days left among open lots (ties: lowest `lot_index`).
- **Tests:**
  - `test_parsing.py`: plain, space-grouped, no-break-space-grouped amounts; decimal comma with one, two, three
    decimals; `test_more_than_three_decimals_refused`; `test_dot_three_digits_ambiguous`; dot with two digits is a
    decimal; `test_amount_strictly_beside_threshold`; currency marker preferred over a bare number; two marked amounts
    ambiguous; a year without a marker ignored; tender `AO 12`, `appel d'offres n° 12`, `طلب العروض عدد 12`; lot
    `12.2`, `lot 2 de l'AO 12`, `القسط 2`; article `article 50`, `art. 50 bis`, `الفصل 50`; digits of references are
    not amounts; `test_no_float_in_module`.
  - `test_nature.py`: each lexicon word in fr and ar; two natures give `None`; accents and case; no partial word match;
    categories for each nature with and without IT markers; tender `works` with a question saying supplies keeps
    works and records both.
  - `test_targets.py`: the seven G8 tests, with a fake `get_tender` over hand-built `TenderLot`s.
- **Done when:** `cd platform && pytest modules/proc_assistant -rs` green, `lint-imports` passes.

### U4: Facts by code

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1 (the `level` argument used by the search port), U2
- **Files:** `platform/modules/proc_assistant/ports.py`, `platform/modules/proc_assistant/facts.py`,
  `platform/modules/proc_assistant/tests/test_facts.py`, `platform/modules/proc_assistant/tests/test_conflicts.py`
  (all new)
- **Change:**
  - `ports.py`: `@dataclass(frozen=True) class Ports` with `select_procedure`, `route_committee`, `committee_case`,
    `citation_state`, `corpus_text_id` (wrapping `get_catalogue().corpus_text_id`), `get_deadline`, `get_article`,
    `list_texts`, `search`, `normalize_article_key`, `get_tender`, `tender_risk`, `j120_milestones`,
    `legal_offer_validity`; `default_ports()` binding them to the contracts of `proc_rules`, `proc_legal`,
    `proc_contracts`, `proc_or`. No other cross-module import anywhere in `proc_assistant` except
    `modules.agent.contract` (U6).
  - `facts.py`: `Facts(sentences, citations, conflicts, notes)` and `procedure_facts(amount: Decimal, category,
    nature_result, *, lang, as_of, ports)`, `article_facts(key, ...)`, `search_facts(question, ...)`,
    `tender_facts(target, ...)`, `cite(rule_id, ...)`, `status_clause(state, lang)`, with the behaviour of Approach
    step 5. `COMMITTEE_STAGE = "opening"`. Every sentence is produced by one function per `SentenceKind` that takes the
    label from a constant table `LABEL_OF_KIND` (search hits take the hit's label) and, for rule sentences, requires a
    `CitationState` argument from which it writes flags and the status clause.
- **Tests** (fake `Ports`; the rule functions are proc_rules' real ones over a `Catalogue(dict)` built from the shipped
  YAML, so outcomes are proc_rules' own; an active rule is simulated by a fake `citation_state`):
  `test_facts.py`: `test_each_sentence_kind_has_its_label`; works amount inside the range gives the simplified
  procedure and the invitation rule; exactly on each works bound gives the on-bound phrase, flag `boundary`, no
  invitation; `test_amount_beside_threshold_outcome` (maximum plus one millime: undetermined; minus one millime:
  simplified); below the minimum: undetermined; never the words "appel d'offres" in any sentence; each category reads
  its own bounds; `test_committee_to_confirm_when_undetermined`; `test_committee_routed_when_confirmed`;
  `test_unconfirmed_rule_sentence_has_flag_and_clause`; `test_unconfirmed_rule_version_basis_is_corpus` (two versions:
  the one in force at `as_of` wins); `test_confirmed_rule_uses_confirmed_version`; bound text preferred over the rank
  fallback; no decree gives `not_loaded` and a note; excerpt language fallback and cut; `test_search_passes_confidential`;
  search hit labels (a guide hit is `recommendation`); `SearchUnavailable` and empty search sentences;
  `test_legal_date_hidden_when_not_citable`; `test_legal_date_shown_when_citable`;
  `test_tender_section_has_no_confidential_value`; risk sentence flagged `simulated`; `test_inactive_rule_flag`.
  `test_conflicts.py`: `citation_missing` names the rule with its article and the text with its version; none when the
  article exists; `offer_validity` only when the legal date is citable and differs; `nature` conflict names the
  tracking sheet and the question; Arabic captions are Arabic.
- **Done when:** `cd platform && pytest modules/proc_assistant -rs` green, `lint-imports` passes.

### U5: Explanation guard

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U2 (`texts.normalise`)
- **Files:** `platform/modules/proc_assistant/explain.py`, `platform/modules/proc_assistant/tests/test_explain.py`
  (both new)
- **Change:** `check_explanation(text: str, lang: str) -> list[str]` returning problem kinds (`digit`, `number_word`,
  `legal_reference`, `procedure_name`, `committee_name`, `status_word`, `empty`), with the closed lists of Approach
  step 6 as module constants (`NUMBER_WORDS`, `LEGAL_REFERENCES`, `PROCEDURE_NAMES`, `COMMITTEE_NAMES`,
  `STATUS_WORDS`, each `{"fr": [...], "ar": [...]}`), checked in both languages whatever the reply language.
  `MAX_EXPLANATION_CHARS = 1500` (longer: `too_long`).
- **Tests:** the G3 tests by name, plus one Arabic example per list, `test_refuses_arabic_indic_digit`,
  `test_refuses_status_word`, `test_accent_and_case_variants`, `test_word_boundary` (a word containing a listed stem
  is not refused), `test_accepts_plain_advice`, `test_refuses_too_long`.
- **Done when:** `cd platform && pytest modules/proc_assistant -rs` green.

### U6: Spec and the ask service

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U3, U4, U5
- **Files:** `platform/modules/proc_assistant/spec.py` (new), `platform/modules/proc_assistant/service.py`,
  `platform/modules/proc_assistant/contract.py`, `platform/modules/proc_assistant/README.md` (new, French),
  `platform/modules/proc_assistant/tests/test_spec.py` (new), `platform/modules/proc_assistant/tests/test_service.py`
  (new)
- **Change:**
  - `spec.py`: `TASKS = ("proc.assistant_route", "proc.assistant_bind", "proc.assistant_draft")`;
    `build_spec(lang) -> AgentSpec`: one route `expliquer` with tool `topic` (`input_model` with one `str` field
    `topic`, listed in `context_params`; output `Topic(subject: str)`; `level="confidential"`; `effect="read"`), the
    three task names, `system_prompt` (French, no digit): write a short practical explanation in the reply language;
    never name a procedure, a committee, an article, a version, a number or whether a rule is confirmed or in force;
    never advise an award, approval, signature, notification or payment; `texts` for every `TEXT_KEYS` key in fr and
    ar, `max_redrafts=1`.
  - `service.py`: `ask(request, *, as_of=None, ports=None, runner=None) -> AssistantAnswer`, where `runner`
    defaults to `modules.agent.contract.run` (tests pass a stand-in). Steps 1 to 7 of the Approach. The run gets
    `AgentRequest(question=request.question, language=request.language, level="confidential",
    context={"topic": <topic phrase>})`. Any exception from the runner or the guard gives `explanation_status
    "unavailable"`; the facts are returned regardless. `as_of` defaults to today in `Africa/Tunis`
    (`datetime.now(ZoneInfo("Africa/Tunis")).date()`).
  - `contract.py`: export `ask`, `AskRequest`, `AssistantAnswer` and the models.
  - `README.md` (French): purpose, flow, label table, the guard's lists, local-only, what is fictitious, the owed run.
- **Tests:** `test_spec.py`: `build_spec` succeeds in fr and ar (the skeleton validates names, prompt, texts);
  exactly one route and one tool; `test_everything_confidential`; `test_tool_is_read_only`;
  `test_module_calls_only_read_functions` (G11); `test_no_digit_in_prompt_and_texts`.
  `test_service.py` (fake ports, stand-in runner returning hand-built `AgentReply`s):
  `test_model_text_never_in_sentences`; `test_explanation_shown_when_clean`; `test_explanation_refused_gives_note`;
  `test_runner_unavailable_gives_facts_alone`; `test_runner_exception_gives_facts_alone`;
  `test_nature_unknown_asks_without_model_call`; `test_category_unknown_asks`; `test_amount_ambiguous_asks`;
  `test_target_unknown_asks`; `test_search_when_nothing_else`; `test_sections_combine` (tender and amount);
  `test_runner_gets_confidential_level_and_topic_only` (the `AgentRequest` context holds only `topic`, no fact value);
  `test_fictitious_corpus_flag`; `test_humans_decide_note`.
- **Done when:** `cd platform && pytest modules/proc_assistant app/tests/test_architecture.py -rs` green,
  `lint-imports` passes.

### U7: HTTP route, access entry, registry

- **Module:** `platform/modules/proc_assistant`, `platform/app`, `platform/modules/inference`
- **Depends on:** U6
- **Files:** `platform/modules/proc_assistant/adapters/__init__.py` (new),
  `platform/modules/proc_assistant/adapters/http.py` (new), `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/modules/inference/registry.yaml`,
  `platform/app/tests/test_api_assistant.py` (new), `platform/app/tests/test_assistant_registry.py` (new)
- **Change:**
  - `http.py`: `router = APIRouter(prefix="/assistant", tags=["assistant"])`; `@router.post("/ask",
    response_model=AssistantAnswer) def ask(req: AskRequest)` calling `contract.ask(req)`. No user argument, no write.
  - `api.py`: one import and one entry in the tuple at `:50-51`.
  - `access.py`: one line after `:82`: `("POST", "/assistant/ask"): READ_TENDERS,`.
  - `test_access.py`: one `LITERAL_MATRIX` line after `:225` and `+ 1` on the sum at `:235`. Nothing else.
  - `registry.yaml`: three lines after `:48`: `{task: proc.assistant_route, operation: decide, priority: live, model:
    ollama.chat}`, `{task: proc.assistant_bind, operation: decide, ...}`, `{task: proc.assistant_draft, operation:
    generate, priority: live, model: ollama.chat}`; no `fallbacks`.
- **Tests:** `test_assistant_registry.py::test_assistant_tasks_local_only` (loads the repository's
  `modules/inference/registry.yaml` with `allow_fake=False` as `test_registry.py:18` does; each of the three tasks
  exists with its operation; every model in its chain has clearance `confidential`; every model in
  `retrieval.embed`'s chain has clearance `confidential`). `test_api_assistant.py` (`signed_in_client`, `ask`
  monkeypatched): answer shape; question too long, empty, language other than fr/ar, tender or lot zero: 422;
  `legal_admin`: 403; unsigned: 401.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_api_assistant.py
  app/tests/test_assistant_registry.py modules/inference app/tests/test_architecture.py -rs` green, `lint-imports`.

### U8: End-to-end proof through inference's runtime

- **Module:** `platform/app/tests`
- **Depends on:** U1, U6
- **Files:** `platform/app/tests/test_assistant_end_to_end.py` (new)
- **Change:** reuse the harness of `app/tests/test_agent_end_to_end.py` (autouse `clean_tracing`, `RecordingAdapter`,
  `harness`, `scripted`, `agent_messages`, `numeric_outside_tokens`) with a temporary registry holding the three
  assistant tasks on `fake_model("fake.local", clearance="confidential")`. Load the fictitious decree fixtures into
  the memory store (`modules.proc_legal.service._reset_memory()`, then `load_source_file` / `import_source` of
  `fictif_decret_v1_fr.yaml`, `fictif_decret_v1_ar.yaml`, `fictif_decret_v2_fr.yaml`, as `app/tests/test_api_legal.py`
  does). Real rule catalogue; `as_of` after v2's effective date.
- **Tests:**
  - `test_demo_works_question` (fr): a works question with an estimate strictly inside the works simplified range,
    digits with a currency marker; script: one draft, a neutral explanation. Assert: outcome `answered`; sections
    `["procedure"]`; a `procedure` sentence with the simplified procedure's name, `legal`, flag `to_confirm` and the
    status clause; a `committee` sentence "à confirmer" (`legal`, `to_confirm`); an `invitation` sentence; a
    `citation` sentence for article `50`, version `v2`, basis `corpus_unconfirmed`, and the `Citation` with
    `fictitious` true; `fictitious_corpus` true; a `citation_missing` conflict for article 51 naming both sources;
    explanation shown and labelled apart; exactly one model call; no digit of the amount in any sent message;
    every sent request at level `confidential`.
  - `test_demo_works_question_ar`: same in Arabic.
  - `test_explanation_with_invented_procedure_refused`: script "Retenez un marché négocié."; facts unchanged,
    `explanation_status="refused"`.
  - `test_external_model_only_gives_facts_alone`: only `http_model("ext.main", clearance="internal")` configured; facts
    present, `explanation_status="unavailable"`, `RecordingAdapter.sent` empty.
  - `test_unknown_nature_asks`: amount and no nature word: `needs_input`, `nature_unknown`, no model call.
  - `test_article_question`: "que dit l'article <n> ?" for a fixture article: an `article` sentence and a citation whose
    excerpt is a verbatim prefix of the fixture text.
  - `test_tender_reference_in_question`: a synthetic tender of the conftest dataset referenced in the question:
    `tender` section, J120 sentence `contractual`, legal end "à confirmer".
- **Done when:** `cd platform && pytest app/tests/test_assistant_end_to_end.py -rs` green, no skip.

### U9: Web library for the assistant

- **Module:** `web/`
- **Depends on:** U7
- **Files:** `web/lib/assistant.ts` (new), `web/tests/assistant.test.ts` (new)
- **Change:** types mirroring `AssistantAnswer`, `Sentence`, `Citation`, `ConflictFlag`, `Label`, `Flag`,
  `SentenceKind`; `QUESTION_MAX = 4000`; `ASSISTANT_ROLES` (the READ_TENDERS roles); `canAsk(roles)`;
  `parsePositiveInt(raw): number | null | "invalid"` (for tender and lot); `cleanQuestion(raw)`;
  `askError(status): "invalid" | "forbidden" | "unavailable"`; `labelKey`, `flagKey`, `basisKey`;
  `isAnswer(value): value is AssistantAnswer`. Pure, no `server-only`.
- **Tests:** role parity with the `("POST", "/assistant/ask")` line of `platform/app/access.py` (as `alerts.test.ts`
  does); `askError` for 0, 400, 401, 403, 422, 500, 503; `parsePositiveInt` for empty, `"12"`, `"0"`, `"-3"`, `"1.5"`,
  `"abc"`; `cleanQuestion` at 0, 1, 4000, 4001 characters; `isAnswer` accepts a full answer and rejects one without
  `sentences`.
- **Done when:** `cd web && npm run typecheck && npm test` pass.

### U10: Legal assistant screen

- **Module:** `web/`
- **Depends on:** U9
- **Files:** `web/app/[locale]/(rassed)/rassed/legal/page.tsx`, `.../legal/actions.ts`, `.../legal/ask-form.tsx`
  (all new), `web/components/rassed-tabs.tsx`, `web/messages/fr.json`, `web/messages/ar.json`,
  `web/tests/assistant-messages.test.ts` (new)
- **Change:**
  - `actions.ts` (`"use server"`): validates, calls `apiPost("/assistant/ask", {question, language: locale, tender,
    lot})`, returns `{answer, error, question}`; no redirect.
  - `ask-form.tsx` (client, `useActionState`): `textarea` (`maxLength={QUESTION_MAX}`), optional tender and lot
    numbers, submit; errors `role="alert"`; when `prompt` is set, show it as the assistant's question; otherwise the
    "Faits" list (each sentence with its label badge and flag badges, a `legal` badge always followed by its
    `to_confirm`/`inactive` badge when present), the "Sources" list (title, article and version in `dir="ltr"`,
    version basis and rule status in words, effective date, excerpt in a `<blockquote>`), the "Conflits" list with
    both sources, the fictitious banner, then the "Explication" block, visually apart and badged `recommandation`,
    or the "explication indisponible" note; the notes and the humans-decide footer. Logical CSS only, existing
    classes.
  - `page.tsx` (server): title, lede; `canAsk(user.roles)` false shows a `panel-empty` notice and no form.
  - `rassed-tabs.tsx`: `{ href: "/rassed/legal", key: "legal" }` after alerts.
  - `fr.json` / `ar.json`: `rassedNav.legal`; an `assistant` block: `title`, `lede`, `question`, `questionHint`
    (amount in digits, nature), `tender`, `lot`, `submit`, `facts`, `sources`, `article`, `version`, `effective`,
    `conflicts`, `conflictBetween` (ICU `{a}`, `{b}`), `explanation`, `explanationUnavailable`, `fictitious`,
    `notAllowed`, `labels.{legal,contractual,internal,recommendation}`,
    `flags.{to_confirm,inactive,fictitious,simulated,boundary}` (`inactive`: "inactive" / Arabic),
    `versionBasis.{confirmed,corpus_unconfirmed,not_loaded}`, `ruleStatus.{active,to_confirm,inactive}`,
    `errors.{invalid,forbidden,unavailable}`. Every Arabic value contains Arabic letters.
- **Tests:** `assistant-messages.test.ts`: every `Label`, `Flag` (including `inactive`), version basis, rule status and
  `askError` value resolves to a non-empty message in both catalogues; `rassedNav.legal` in both.
  `web/tests/i18n.test.ts` stays green.
- **Done when:** `cd web && npm run typecheck && npm test && npm run build` pass.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; `proc_legal` files versus new `proc_assistant` files and `pyproject.toml` |
| 2 | U3, U4, U5 | Each needs U2 (U4 also U1); disjoint new files in `proc_assistant` |
| 3 | U6 | Needs U3, U4, U5; edits U2's `contract.py` and `service.py` |
| 4 | U7, U8 | Both need U6 (U8 also U1); U7 edits app wiring and the registry, U8 adds one test file |
| 5 | U9 | Needs U7's access line |
| 6 | U10 | Needs U9 |

## Test strategy

- Spec, tests and code line up through G1 to G12, each with named tests, and through the boundary cases: each works
  bound, one millime either side with exact decimals, the four categories, more than three decimals, the ambiguous
  dot, every target problem.
- The model is never trusted: module tests use a stand-in runner; the graph runs only in U8 through inference's
  runtime with a scripted `FakeAdapter` of `confidential` clearance, the seam the skeleton's own end-to-end test uses.
  No AFI data: the catalogue is in the repository, the corpus is the fictitious fixture set, tenders are fakes or the
  conftest synthetic dataset. No skip.
- Commands: `cd platform && lint-imports && pytest -rs`; `cd web && npm run typecheck && npm test && npm run build`.
- Not covered deterministically: a real local model's explanations in French and Arabic, and the real decree. Owed by
  a person (Verification step 3). Screen QA in both directions: `/browser-verify` after the build.

## Edge cases

- Amount on a works bound: `to_confirm_by_person`, flag `boundary`, no procedure, no invitation rule.
- One millime outside the range, or zero: `undetermined`; the assistant never writes "appel d'offres".
- `350.000`: ambiguous, asked; `350000,0001`: refused; `350 000,5`: accepted as 350000.5.
- A year and an amount: the year without a marker is ignored; two marked amounts are asked about.
- Tender referenced in the question and a different one on screen: asked. Lot without tender: asked.
- Tender kind `supplies_services`: nature from the question if any, else asked.
- No local model: facts alone with the note. Local model writes a listed term: explanation refused, facts alone.
- Search index incomplete (`SearchUnavailable`) or empty: a code sentence says so (as promised by #48).
- No decree loaded, or two decree texts while unbound: version basis `not_loaded`, a note.
- A rule confirmed, then its catalogue values edited: `citation_state` reads `confirmation_outdated`; the sentence
  says "à confirmer" again. `inactive` rules carry the `inactive` flag.
- An unconfirmed `period` with an arithmetic legal date: no date shown.
- Excerpt with dots or Arabic punctuation: irrelevant now (excerpts are not split).

## Project rules

- **Numbers from code.** Every number, date, article and version in the answer is written by code templates from
  contract results; the explanation guard refuses digits and number words.
- **Humans decide.** Read-only functions only (G11); no event; the prompt and the screen never advise an award,
  approval, signature, notification or payment; humans-decide footer.
- **Data protection.** Every model call goes through `modules.agent.contract.run` (inference by task name) at
  `confidential`; the registry routes the assistant's tasks only to the local model (G4); the search query is
  embedded at `confidential` (G5); the model never sees a fact value, only the masked question and a code topic;
  tender facts exclude bidders, awardees, amounts and estimates (G12).
- **Citations.** Each legal sentence carries its label, its article and version, its version basis and its rule
  status (G6, G7).
- **Languages.** fr and ar templates; RTL through the existing `dir` handling and logical CSS.
- **Module boundaries.** `proc_assistant` imports only `contract.py` of `agent`, `proc_rules`, `proc_legal`,
  `proc_contracts`, `proc_or`, and `kernel`; listed in the independence contract (U2).
- **No issue numbers in code or comments.**

## Interaction surface

- **proc_legal.search** gains an optional keyword argument; callers: `proc_legal/adapters/http.py` (`/legal/search`,
  unchanged behaviour), tests. Fakes without the argument keep working (U1).
- **Agent skeleton:** not touched. `AgentReply.spans` from round 1 is dropped.
- **proc_rules (#134):** `citation_state` reads the confirmation store and the corpus on every call with its own
  30-second snapshot; the assistant adds no cache and never calls `confirm_rule`.
- **Inference registry:** three new tasks on `ollama.chat` with no fallback; `test_registry.py` is unaffected (subset
  check); the new registry test pins them.
- **Module boundaries:** `lint-imports` and `test_architecture.py` in every platform unit's gate.
- **Schema:** none.
- **Roles:** `POST /assistant/ask` for READ_TENDERS roles; `legal_admin`, `afi_agent`, `dalila_admin`, `super_admin`
  get 403. The page shows a notice to other roles.
- **Shared files:** `app/access.py`, `app/tests/test_access.py`, `app/api.py`, `registry.yaml`, `pyproject.toml`,
  `rassed-tabs.tsx`, `messages/*.json`: one-line or new-key edits.
- **Screens:** a third Rassed tab; CI's smoke render of `/fr/rassed` shows it.

## Risks and open questions

- Non-blocking: **no explanation without a local model.** Production must run `ollama.chat` locally for the
  explanation block; without it the facts alone are shown, by design (ruling 1).
- Non-blocking: **committee stage** `COMMITTEE_STAGE = "opening"`; with no routing rule every stage is undetermined.
  The constant must be checked when routing rules are entered.
- Non-blocking: **invitation rule** shown only for the `simplified` procedure, read from the catalogue's rule name.
- Non-blocking: **roles.** `legal_admin` is excluded because the tender section reads tender data.
- Non-blocking: **routing by code.** The original scope ruling said the route comes from the skeleton's routing.
  With ruling 1 (facts without any model), sections are chosen by code from the parsed question; the skeleton runs
  with one code-picked route. If the decision-maker wants model routing back, it would only decide sections and
  would need a code fallback.
- Non-blocking: the guard's lists are closed; a novel phrasing of a legal claim with no listed term can pass. It is
  labelled `recommendation`, shown apart, and never mixed with the facts.
- Open blocker issues: #9 open (code merged, not used here). #12, #11, #48, #73 closed.
- No BLOCKING question.

## Verification

1. Gates: `cd platform && lint-imports && pytest -rs` (no skip); `cd web && npm ci && npm run typecheck && npm test &&
   npm run build`; Docker build and smoke (`/dockerize-local`).
2. Local stack: `docker compose up`; import the fictitious decree fixtures with the legal import CLI; sign in as a
   procurement officer; `/fr/rassed/legal`; ask the works question with an amount inside the works simplified range.
   Expected: facts with label badges, every legal sentence "à confirmer", committee "à confirmer", article 50
   version v2 marked "version du corpus, règle non confirmée" with the fictitious banner, a conflict for article 51,
   and either the explanation (local model running) or the "explication indisponible" note. Same in
   `/ar/rassed/legal`, right to left.
3. Owed by a person: the real decree imported, the citation text bound and a rule confirmed with
   `rassed confirm-rule`, a local model running; check the facts, the confirmed version, the explanation; record it
   on the issue.
4. Regression signs: `/legal/search` behaviour change; the access matrix count; an assistant task missing or given an
   external model (the registry test fails).

## Out of scope

- The Director General briefing agent (#87), voice (#61, #91), confirming the catalogue (#73, done by #134 for the
  mechanism; confirmations themselves are a person's act), the rule repository (#62).
- Conversation memory; penalty, scheduling or what-if questions; language detection and Arabizi (#9).
- Any write.

## Design review

Codex round 1 (`gpt-6.1-sol`, effort `max`), then the decision-maker's "Ruling after audit round 1" on the issue.

- **Audit verdict (round 1):** DO NOT IMPLEMENT.
- **Red team verdict (round 1):** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - *Worded estimates and bidder names reach an external model* (audit and red team, blocker): every model call is
    now `confidential`, the registry routes the assistant's tasks to the local model only, and the model never sees
    fact values (ruling 1; G4).
  - *Legal search embeds the question as public* (audit, blocker): new U1 adds `level` to `proc_legal.search`; the
    assistant passes `confidential` (ruling 2; G5).
  - *The grounding blacklist lets invented facts through* (audit and red team, blocker): factual sentences are now
    code templates; the model writes only a separate `recommendation` block refused on closed lists of digits, number
    words, legal references, procedure, committee and status terms, with the reviewers' four examples as named tests
    (ruling 3; G1 to G3).
  - *Spans do not preserve provenance* (major, both): spans and per-fact provenance are dropped; labels are set by
    templates; the agent skeleton is untouched (round 1's U1 removed).
  - *Required status tokens with no field* (major, both): gone with model-written facts; the status clause is a
    required argument of each rule sentence's template (G6).
  - *Legal date ignores `citable`* (audit, major): the date is shown only when `details["citable"]` is true (ruling 4;
    G7, named test with an unconfirmed period and a non-null date).
  - *Targets never come from the question; no lot* (both, major): code parses tender and lot references, resolves
    them through `proc_contracts`, says unknown, asks on several (ruling 5; G8, new U3 `targets.py`, screen lot field).
  - *Float conversion changes boundary decisions* (red team, major): `Decimal` end to end, more than three decimals
    refused, the ambiguous dot asked, named test strictly beside a threshold, AST check for floats (ruling 6; G9).
  - *Production registry untested* (audit, major): `test_assistant_registry.py` checks the real `registry.yaml`
    (ruling 7; G4).
  - *Missing `inactive` translation* (audit, minor): added to the messages and to the messages test (ruling 8).
- **Raised and rejected:**
  - *Unit sizes above the guideline* (audit, minor): accepted by the decision-maker (ruling 8); the shared-file edits
    are one-liners.
- **Could not be checked:** the real decree's content and a real local model's explanations (owed by a person).
