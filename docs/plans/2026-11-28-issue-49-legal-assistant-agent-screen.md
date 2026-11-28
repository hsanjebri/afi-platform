# Rassed: legal assistant, agent and screen

- **Issue:** #49
- **Status:** Final (audit round 2 rulings applied; no round 3)
- **Kind / product:** features · rassed
- **Modules touched:** new `platform/modules/proc_legal_assistant`, `platform/modules/proc_legal` (one additive argument),
  `platform/app` (router, access line, tests), `platform/modules/inference/registry.yaml`, `platform/pyproject.toml`,
  `web/`. The agent skeleton (`platform/modules/agent`) is **not touched**.
- **Plan item:** R1-08 (agent), R1-12 (legal assistant screen) · phase 1 · wave 2
- **Base:** `origin/main` at `ddbe2c5` (includes #134, rule confirmation)
- **Date:** 2026-11-28

## Context

AFI staff need to ask a procurement question in French or Arabic ("which procedure and which committee for a works
contract estimated at this amount?") and get an answer whose every word shown is owned by code: the procedure from the
article 50 thresholds of the rule catalogue, the committee from the catalogue's committee routing, the article and its
version with a verbatim excerpt from the legal corpus, whether each rule has been confirmed by a person, and a few
explanatory notes. Each sentence says what kind of rule it reports (legal, contractual, internal, recommendation), and
where two sources disagree the screen shows both instead of picking one.

Two audit rounds showed that no check on model-written text makes it safe: a model can always add a plausible
procedure or deadline next to correct facts. The decision-maker ruled (issue comments "Ruling after audit round 1" and
"Ruling after audit round 2"): facts are rendered by code from fixed fr/ar templates, with their label known by
construction; explanatory content is a **closed catalogue of notes written by code**; the model, through the agent
skeleton and inference at `confidential` (local model only), only **selects** which notes apply, from enumerated
options. No text written by a model reaches the user. With no local model the answer is the facts alone.

"Done when" is proved with the fictitious corpus (labelled fictitious) and a scripted fake model through inference's
runtime. The run with the real decree, a person's confirmation and a real local model is owed by a person.

## Current state

Agent skeleton (`platform/modules/agent`), used as is:

- `contract.py:459` `run(spec, request) -> AgentReply`; `service.py:13` builds the graph with `InferenceModels()`, so no
  model can be injected into `run`; the seam is inference's runtime (`app/tests/test_agent_end_to_end.py`:
  `FakeAdapter`, `build_runtime`, `use_runtime`; only `app` may import those helpers).
- `contract.py:340-366` `Route(name, description, tools=[], reply: dict[lang,str]|None)`: tools xor a fixed reply
  (`fr` required). `contract.py:373-421` `AgentSpec(routes 1..26, tools=[] allowed, ...)`; route descriptions must be
  distinct (`:405-407`); descriptions, prompt and fixed texts are checked for visibility and digits
  (`_model_visible`, `_by_language`).
- Routing (`graph.py:151-160`): one route is picked in code with no model call; with two or more, the skeleton calls
  `models.decide(DecideRequest(task=spec.route_task, messages=[system, user(masked question, level=request.level)],
  options=[route descriptions], options_level="public"))` and keeps the route whose description equals the choice;
  any other choice ends with outcome `unavailable` (`InvalidChoice`). A chosen route with a fixed `reply` ends with
  outcome `out_of_scope`, `route` set to that route's name, and no tool or draft call.
- `modules/inference/contract.py:126-129` `DecideRequest.options` holds 2 to 26 options, labelled A to Z; `:212`
  `Decision`; `:342` `decide(request)`.
- Masking (`placeholders.py:77`) masks digit spans only; words reach the model. The question is sent at
  `AgentRequest.level`; inference refuses a model whose clearance is below it (`test_agent_end_to_end.py`: a
  confidential run with only an external model gives `unavailable/PolicyBlocked` and sends nothing).

Inference registry: `modules/inference/registry.yaml`: `ollama.chat` `clearance: confidential` (local only),
`lunaroute.chat` `internal`; `retrieval.embed` on `ollama.bge-m3` (confidential). Task entry shape at `:48`. No
assistant task. `modules/inference/tests/test_registry.py:18-31` checks only a subset of tasks.

Rules (`proc_rules`, after **#134**, merged as `ddbe2c5`, closing #73: a legal rule is `active` only once a person has
confirmed its article and version in the corpus):

- `proc_rules/README.md` ("Statut effectif"): `active` only with a recorded confirmation matching the rule's
  fingerprint and an existing article in a non-fictitious law, decree or order version; else `to_confirm` (or
  `inactive`); a non-active rule carries no version. Nothing is confirmed in the shipped catalogue; a fictitious
  version can never confirm (`proc_rules/citations.py:24-26`).
- `proc_rules/contract.py:1-21` exports `select_procedure`, `route_committee`, `CommitteeCase`, `citation_state`,
  `get_catalogue`, `get_deadline`, `j120_milestones`, `legal_offer_validity`, and the write path `confirm_rule`.
- `proc_rules/procedure.py:18-27` `_amount` accepts `int | Decimal | float`; `:73` `select_procedure(category,
  estimated_ttc)`: `value` is the catalogue's procedure id or `None`; `details.outcome` is `procedure`,
  `to_confirm_by_person` or `undetermined`; status and flags follow the effective status (`:90-96`). The catalogue
  names `procedure_in_range: simplified`, `to_confirm` below and above.
- `proc_rules/routing.py:62-112` `route_committee(case)`: returns a `RuleResult` whose `rule_id` is the aggregate
  `committee_routing` (`:103-104`), not a catalogue rule; `details` holds `outcome`, `reason`, `rules` (ids of the
  stage's routing rules), `candidates`, `article`, `version`. `citation_state("committee_routing")` raises `KeyError`
  (audit round 2). The shipped `committee_routing` is `[]`, so `details.rules` is empty and the outcome is
  `undetermined` / `no_routing_rule_for_stage`.
- `proc_rules/citations.py:108` `citation_state(rule_id)`, `KeyError` for an id that is not a catalogue rule; the
  shipped `citation_texts.decree` is `to_confirm` (unbound).
- `proc_rules/service.py:173-180` `get_deadline` (effective status; article and version only when active);
  `simplified_commission_invitation` cites article 51, `-3` working days, `to_confirm`.
- `proc_rules/service.py:52-80` `legal_offer_validity`: show a legal date only when `details["citable"]` is true; an
  unconfirmed `period` still returns an arithmetic date with `citable=False` (`:72-74`). `:40-49` `j120_milestones`.

Legal corpus (`proc_legal`): `contract.py:261` `search(query, k, language, text_id, all_versions)` calls
`service.search` (`service.py:215`), which calls `ix.search(query, k, language, text_id, current_only)` (`:265`,
`:268`); `RetrievalIndex.search` calls `retrieval.search(..., level=None)` (`search_index.py:87`), so retrieval embeds
the query at the collection's level, `public` (`retrieval/service.py:159-162`). `retrieval.search` accepts `level`;
its query is limited to `MAX_QUERY_CHARS` = 2,000 characters (`retrieval/contract.py:149`). Other `search(self, ...)`
implementers: `MemoryIndex` (`search_index.py:109`), the `SearchIndex` protocol (`:12-16`), fakes in
`proc_legal/tests/test_service.py` and `app/tests/test_api_legal.py`. Fictitious fixtures in
`proc_legal/tests/fixtures/`: `fictif-decret-achats` (decree, v1 fr+ar, v2 fr; articles `1`, `2`, `50`, `50 bis`) and
`fictif-guide-achats`. Tests run with `LEGAL_STORE=memory` (`platform/conftest.py:32`).

Tenders and OR: `proc_contracts/contract.py:121` `get_tender(n) -> list[TenderLot]` (`id` `"11"`/`"11.2"`,
`lot_index`, `kind`, status); `proc_or/contract.py:349` `tender_risk(n)` (`risk_display`, "simulé").

API, access, identity: routers in `modules/<m>/adapters/http.py`, listed at `app/api.py:50-52`;
`app/access.py:17-20` `READ_TENDERS` and `PLANNING` (`procurement_officer`, `committee_secretariat`,
`director_general`); `:57` `("GET", "/tenders/{n}/risk"): PLANNING`, so `evaluation_member`, `technical` and
`finance` may not read risk; `:82` the `/legal/search` line; `app/tests/test_access.py:225,235` (matrix line, count).
`modules/identity/contract.py:41-45` `User(id, display_name, email, roles)`, `:178` `current_user(request)`, used as a
dependency in `proc_contracts/adapters/http.py:49`. `app/tests/test_architecture.py:15-19` module shape;
`pyproject.toml:69-75` independence list.

Web: `web/lib/api.ts` `apiPost`; alerts page pattern (`useActionState`, `role="alert"`); `rassed-tabs.tsx`; vitest,
node env, `web/tests/**/*.test.ts`; `web/tests/i18n.test.ts` (fr/ar parity, Arabic letters). CI forbids skips and runs
`npm run typecheck`, `npm test`, `npm run build`.

**What does not exist**

- No Rassed agent, no agent HTTP route, no assistant task in the registry, no note catalogue.
- No way for `proc_legal.search` to keep a query's level.
- No parser for amounts, article, tender or lot references in a question; no contract-nature extraction.
- No committee competence threshold, no confirmed legal rule.
- No fictitious article about procedures or commissions (`51`, `58`, `72` are absent from the fictitious decree).
- No `/rassed/legal` page, no `web/lib/assistant.ts`.

## Approach

### Principles

1. **Every word shown is code-owned.** Facts come from fixed fr/ar templates filled with contract results; notes come
   from a closed fr/ar catalogue. The model's output is used only as a choice among enumerated note options and is
   mapped to a note id; any string it returns is discarded.
2. **Labels by construction.** Each sentence template and each note declares its label.
3. **Local only.** The only model calls are `decide` calls at `confidential`; the legal search embeds at
   `confidential`. Inference admits only local models for them.
4. **Ask, never guess.** Unknown nature, ambiguous amount, unknown or several targets give a code question back, with
   no model call.
5. **Read only, and no wider than the routes.** No write; tender risk only for roles that may read the risk endpoint.

### Request flow: `proc_legal_assistant.contract.ask(AskRequest, *, can_read_risk: bool, as_of=None, ports=None, runner=None) -> AssistantAnswer`

`AskRequest.question` holds 1 to 2,000 characters (`QUESTION_MAX = 2000`, the retrieval query limit); more is refused
with 422 by the API and with a clear message on the screen.

1. **Parse the question** (`parsing.py`, code, fr and ar):
   - **Target references.** Tender: `(appel d'offres|AO|marché|طلب العروض|طلب عروض|الصفقة)` with optional
     `n°|no|numéro|عدد|رقم` and an integer, optionally `.k` or `/k` for a lot; lot: `lot k` / `القسط k`. The screen's
     optional `tender` and `lot` fields count as references too.
   - **Article references.** `(article|art.)` or `(الفصل|فصل)`, an integer, optional `bis|ter|مكرر`, normalised with
     `proc_legal.normalize_article_key`.
   - **Amount.** Digits consumed by a reference, and a lone four-digit year `19xx`/`20xx` without a currency marker,
     are not amounts. Remaining numbers parse as `Decimal`: plain or grouped by spaces (including no-break spaces); a
     decimal comma with 1 to 3 digits; a dot with 1 or 2 digits is a decimal point; a dot with exactly 3 digits is
     ambiguous (`amount_ambiguous`); more than 3 decimals is refused (`amount_too_precise`). A number next to `DT`,
     `TND`, `dinars`, `TTC`, `د.ت`, `دينار` is preferred; exactly one candidate is the amount, several are
     `amount_ambiguous`. No float anywhere.
2. **Resolve the target** (`targets.py`, through `get_tender`): one reference gives the tender (its open lot with the
   fewest days left; ties: lowest `lot_index`) or the named lot; unknown tender or lot: `needs_input`,
   `target_unknown`, saying which reference is unknown; two different references: `target_ambiguous`; a lot without
   any tender: `target_incomplete`.
3. **Nature and category** (`nature.py`): from the resolved tender's kind (`works`, `study`), else the question's fixed
   fr/ar lexicons; exactly one nature or unknown; supplies and studies need an IT or non-IT marker for the category; a
   tender/question disagreement keeps the tender's nature and adds a `nature` conflict; a nature from the tender adds
   the code note that it comes from the tracking sheet's classification, to confirm.
4. **Sections** (code): `tender` when a target resolved; `article` when an article reference was found; `procedure`
   when an amount was found (unknown nature or category: `needs_input`, `nature_unknown` / `category_unknown`);
   `search` when none applies. A `needs_input` stops here: `prompt` holds the code question; no fact, no model call.
5. **Facts** (`facts.py`, all through `Ports`; every sentence from a template with its label):
   - **procedure**: `select_procedure(category, amount)` with the `Decimal`. Sentences: amount and category retained
     (`internal`); the procedure (`legal`): the procedure's name from `texts.py`, or "montant sur une borne : procédure
     à confirmer par une personne", or "procédure non fixée par le catalogue pour ce montant : à confirmer"; with the
     status clause and flags of `citation_state("article_50_thresholds")`.
   - **committee**: `route_committee(CommitteeCase(stage=COMMITTEE_STAGE, category, estimated_ttc=amount))`.
     - The result's `rule_id` is the aggregate `committee_routing`: **never** passed to `citation_state`.
     - Outcome other than `routed` (the demo case, empty routing included): the sentence "commission compétente : à
       confirmer" with the reason in words, label `legal`, flag `to_confirm`, **no citation, no article**.
     - `routed`: `citation_state` is called only for the ids in `details["rules"]` (specific catalogue rules); the
       one that is `active` and whose article equals `details["article"]` is cited with its confirmed version; the
       sentence names the committee id through `texts.py` (or as is), label `legal`, no flag. If none matches, the
       sentence is the "à confirmer" one above.
   - **invitation**, only when the procedure id is `simplified`: `get_deadline("simplified_commission_invitation")`:
     "convocation des membres au moins N jours ouvrables avant l'ouverture des plis" (`legal`; N = `abs(days)`
     formatted by code), with its status clause and flags.
   - **citations** for every catalogue rule used (`article_50_thresholds`, the invitation rule, a matched routing
     rule): active: `get_article(bound_text, article, version=confirmed)`, `version_basis="confirmed"`; not active:
     the bound corpus text or, when unbound, the single text of rank `decree`, the article in force at `as_of`,
     `version_basis="corpus_unconfirmed"`; no text: `not_loaded`. One citation sentence per rule ("Article A, version V"
     and the basis in words, `legal`, the rule's flags). The verbatim excerpt (reply language or the other with a note,
     cut at 1,200 characters on a word boundary with "[…]") goes into `Citation` only.
   - **status**: every sentence about a catalogue rule takes the rule's `CitationState` as a required template argument;
     when not active it carries the flag (`to_confirm`, `inactive`) and the status clause ("règle non confirmée :
     aucune confirmation enregistrée", one phrase per `missing` reason).
   - **article**: `get_article(decree, key, at=as_of)`; unknown: "article introuvable dans la version en vigueur".
   - **search**: `search(question, k=3, language=lang, level="confidential")`; each hit gives a citation sentence with
     the hit's own label; `SearchUnavailable`: "recherche juridique indisponible" (`internal`); none: "aucun passage
     trouvé" (`internal`).
   - **tender**: status, nature (`internal`); J120 (`contractual`, `j120_milestones`); legal validity end shown only
     when `legal_offer_validity(...).details["citable"]` is true (with article and version), otherwise "fin de validité
     légale : à confirmer", no date (`legal`, `to_confirm`); days left (`internal`); **risk only when
     `can_read_risk`** (`tender_risk`, `internal`, flag `simulated`); otherwise `tender_risk` is not called. Never the
     awardee, an amount, an estimate or a bidder.
   - **conflicts**: `citation_missing` (a rule cites an article that the corpus text used does not hold in the version
     used; names the rule with its article and the text with its version); `offer_validity` (only when the legal date
     is citable and differs from J120); `nature` (step 3).
6. **Notes** (`notes.py`):
   - `NOTES`: a closed catalogue, each `Note(id, label, description_fr, text: {fr, ar}, applies: predicate over a
     `NoteContext`)`. `NoteContext(sections, flags present in the sentences, committee_undetermined: bool,
     fictitious_corpus: bool, risk_shown: bool, boundary: bool)` is built by code from the facts. Initial catalogue
     (French text fixed here, Arabic written by the implementer with the same meaning, no digit anywhere):

     | id | applies when | label | French text |
     | --- | --- | --- | --- |
     | `confirm_rules` | any sentence flagged `to_confirm` or `inactive` | recommendation | Les règles marquées « à confirmer » doivent être vérifiées dans le texte consolidé avant toute décision. |
     | `on_bound` | `boundary` | recommendation | Le montant est exactement sur une borne : une personne habilitée doit trancher si la borne est incluse. |
     | `estimate_basis` | section `procedure` | recommendation | Comparez aux seuils l'estimation du marché toutes taxes comprises, telle qu'elle figure au dossier. |
     | `nature_check` | section `procedure` | recommendation | Vérifiez la nature du marché retenue : elle détermine les seuils comparés. |
     | `committee_open` | `committee_undetermined` | recommendation | La commission compétente n'est pas fixée par le catalogue : faites-la désigner par le service des marchés. |
     | `fictitious` | `fictitious_corpus` | internal | Les extraits cités viennent d'un texte fictif de démonstration : ne les utilisez pas comme référence. |
     | `read_whole_article` | section `article` or `search` | recommendation | Lisez l'article en entier dans la version citée avant de vous y appuyer. |
     | `search_partial` | section `search` | recommendation | La recherche montre les passages les plus proches de la question et peut en omettre d'autres. |
     | `watch_validity` | section `tender` | recommendation | Suivez la fin de validité des offres et anticipez toute demande de prorogation. |
     | `risk_simulated` | `risk_shown` | recommendation | Le risque affiché est simulé à partir des délais passés : il aide à prioriser, il ne décide rien. |

   - `candidates(ctx)`: the applicable notes, in catalogue order.
   - `select_notes(question, candidates, lang, runner) -> NoteSelection(ids: list[str], status:
     Literal["selected","none","unavailable","not_requested"])`: at most `MAX_NOTES = 2` rounds. Each round builds an
     `AgentSpec` whose routes are one per remaining candidate (`name` = note id, `description` = `description_fr`,
     `reply` = the note's fr/ar text) plus the route `aucune` ("Aucune autre note n'est utile", fixed reply), no tool,
     tasks `proc.legal_assistant_route` / `_bind` / `_draft`, a French system prompt with no digit ("choisis la note la plus
     utile pour la question, ou aucune"), and runs it with `AgentRequest(question, language, level="confidential")`.
     The round keeps a note **only** when the reply's outcome is `out_of_scope` and `reply.route` is one of the
     round's candidate ids; `aucune`, any other route value, any other outcome or any exception ends the selection.
     `reply.text` is never read. With no candidate, no run (`not_requested`).
   - The answer's notes are `SelectedNote(id, label, text=NOTES[id].text[lang])`, written by code.
7. **Answer**: `AssistantAnswer(outcome, reason, language, sections, sentences, citations, conflicts, notes:
   list[SelectedNote], notes_status, remarks: list[str], prompt, fictitious_corpus, level="confidential")`. `remarks`
   are code remarks (nature from tender, excerpt in other language, decree not loaded, "notes indisponibles" when
   `notes_status="unavailable"`) ending with the humans-decide footer.

### Guarantees, each with the test that fails if it is broken

- **G1 No model-written text reaches the user.** `test_notes.py::test_model_strings_never_reach_answer`: a stand-in
  runner returns, as `reply.text`, `reply.route` or both, each of "Retenez un marché négocié", "L'article premier fait
  foi", "la voie applicable est le gré à gré", "article un, version alpha", "Le délai est d'un mois", "Optez pour le
  négocié"; the serialised answer contains none of them, and contains only note texts from `NOTES`.
  `test_assistant_end_to_end.py::test_model_output_is_only_a_choice`: the scripted decide returns each example as its
  reply: no note is selected (invalid choice), facts are unchanged, none of the strings appears in the answer JSON.
- **G2 Labels by construction.** `test_facts.py::test_each_sentence_kind_has_its_label`;
  `test_notes.py::test_every_note_has_label_and_both_languages`.
- **G3 Only enumerated choices.** `test_notes.py::test_round_options_are_candidates_plus_none`,
  `::test_route_outside_candidates_ignored`, `::test_at_most_two_notes`, `::test_aucune_stops`,
  `::test_no_candidate_no_run`, `::test_unavailable_gives_facts_alone`.
- **G4 Local only.** `test_notes.py::test_runs_at_confidential`; `test_facts.py::test_search_passes_confidential`;
  `app/tests/test_assistant_registry.py::test_assistant_tasks_local_only` (the repository's real `registry.yaml`: the
  three tasks exist, every model in their chains has clearance `confidential`, and so does every model of
  `retrieval.embed`); `test_assistant_end_to_end.py::test_external_model_only_gives_facts_alone`.
- **G5 Search query keeps its level through the public contract.**
  `proc_legal/tests/test_search_level.py::test_contract_forwards_level` calls `modules.proc_legal.contract.search(...,
  level="confidential")` and asserts the level reaches the retrieval port; `::test_default_level_unchanged`;
  `::test_existing_index_fakes_still_work`.
- **G6 Unconfirmed is never settled.** `test_facts.py::test_unconfirmed_rule_sentence_has_flag_and_clause`,
  `::test_confirmed_rule_uses_confirmed_version`, `::test_unconfirmed_rule_version_basis_is_corpus`.
- **G7 Committee citation follows the routing result.** `test_facts.py::test_committee_aggregate_makes_no_citation_lookup`
  (shipped empty routing: a recording `citation_state` port is never called with `committee_routing` nor for the
  committee; the sentence says "à confirmer", flag `to_confirm`, no citation, no article);
  `::test_committee_routed_cites_specific_rule` (a routed result with `details.rules` holding a catalogue rule id: that
  id alone is looked up and cited with its confirmed version).
- **G8 Legal dates obey their gate.** `test_facts.py::test_legal_date_hidden_when_not_citable` (an unconfirmed `period`
  with a non-null date: "à confirmer", the date's text appears nowhere), `::test_legal_date_shown_when_citable`.
- **G9 Targets from the question.** `test_targets.py::test_tender_reference_in_question`,
  `::test_lot_reference_in_question`, `::test_unknown_tender_said_unknown`, `::test_unknown_lot_said_unknown`,
  `::test_two_references_ask`, `::test_screen_and_question_disagree_ask`, `::test_lot_without_tender_asks`.
- **G10 Exact amounts.** `test_parsing.py::test_amount_strictly_beside_threshold` (the works maximum plus and minus
  one millime, decimal comma, parse to the exact `Decimal`); `test_facts.py::test_amount_beside_threshold_outcome`
  (undetermined and simplified, and a recording port shows `select_procedure` and `CommitteeCase` received equal
  `Decimal` values); `test_parsing.py::test_more_than_three_decimals_refused`, `::test_dot_three_digits_ambiguous`,
  `::test_no_float_in_module` (AST scan of `proc_legal_assistant`).
- **G11 Ask, never guess.** `test_service.py::test_nature_unknown_asks_without_model_call`, `::test_category_unknown_asks`,
  `::test_amount_ambiguous_asks`, `::test_target_unknown_asks` (the stand-in runner fails the test if called).
- **G12 No write.** `test_boundaries.py::test_module_calls_only_read_functions` (AST scan of `proc_legal_assistant/*.py`;
  allowed: `select_procedure`, `route_committee`, `CommitteeCase`, `citation_state`, `get_catalogue`, `get_deadline`,
  `get_article`, `list_texts`, `search`, `normalize_article_key`, `get_tender`, `tender_risk`, `j120_milestones`,
  `legal_offer_validity`, `run`, `current_user`, model and exception names; `confirm_rule`,
  `repair_confirmation_audit`, `import_source` forbidden).
- **G13 No confidential tender value.** `test_facts.py::test_tender_section_has_no_confidential_value`.
- **G14 Risk only for risk readers.** `test_facts.py::test_risk_omitted_without_permission` (`can_read_risk=False`: no
  `tender_risk` call, no risk sentence, no `risk_simulated` note candidate);
  `app/tests/test_api_assistant.py::test_evaluation_member_gets_tender_facts_without_risk` (signed in as
  `evaluation_member`, a tender referenced: tender sentences present, no `tender_risk` sentence);
  `::test_procurement_officer_gets_risk`; `::test_risk_readers_match_risk_endpoint`
  (`RISK_READERS == POLICY[("GET", "/tenders/{n}/risk")]`).
- **G15 Question length.** `test_models.py::test_question_2000_accepted`, `::test_question_2001_refused`;
  `test_api_assistant.py::test_question_2001_is_422`; `web/tests/assistant.test.ts` (`cleanQuestion` at 2,000 and
  2,001).

### Rejected alternatives

- Model-written facts with token checks (round 1) and a model-written explanation behind forbidden-word lists (round
  2): any list misses a phrasing ("Optez pour le négocié", "un mois"). Dropped; the lists and `explain.py` are gone.
- Model routing between sections: facts must exist with no model at all, so sections are chosen by code. The model's
  only role is choosing notes.
- Passing the aggregate `committee_routing` to `citation_state`: it is not a catalogue rule (`KeyError`).

## Work units

Paths relative to the repository root; Python tests run from `platform/`. Unit sizes are accepted by the
decision-maker (round 1 ruling 8).

### U1: proc_legal search keeps the caller's level

- **Module:** `platform/modules/proc_legal`
- **Depends on:** none
- **Files:** `platform/modules/proc_legal/contract.py`, `platform/modules/proc_legal/service.py`,
  `platform/modules/proc_legal/search_index.py`, `platform/modules/proc_legal/tests/test_search_level.py` (new)
- **Change:** add `level: DataLevel | None = None` (from `kernel.data_levels`) as the last argument of
  `contract.search` (forwarded) and `service.search`; `service.search` passes `level=level` to the index **only when it
  is not None** (`**({"level": level} if level is not None else {})`), so existing fakes keep working.
  `SearchIndex.search` (protocol), `RetrievalIndex.search` and `MemoryIndex.search` gain `level: DataLevel | None =
  None`; `RetrievalIndex` forwards it to `retrieval.search(..., level=level)` in place of `level=None`
  (`search_index.py:87`); `MemoryIndex` ignores it. Docstring of `contract.search` describes `level`.
- **Tests:** `test_search_level.py`:
  - `test_contract_forwards_level`: import one fictitious fixture into the memory store (indexed by `MemoryIndex`),
    then monkeypatch the service's index factory (the function `service.py` uses to choose the index) to return
    `RetrievalIndex()`, and `modules.proc_legal.search_index.retrieval.search` with a recorder returning `[]`; call
    **`modules.proc_legal.contract.search("une question", level="confidential")`**; the recorder got `level ==
    "confidential"`. It fails if the contract drops the argument.
  - `test_default_level_unchanged` (same set-up, no level: the recorder gets `None`).
  - `test_existing_index_fakes_still_work` (an index whose `search` has no `level` parameter, `level` not given: no
    `TypeError`).
- **Done when:** `cd platform && pytest modules/proc_legal app/tests/test_api_legal.py -rs` green, `lint-imports`.

### U2: proc_legal_assistant module, models and texts

- **Module:** `platform/modules/proc_legal_assistant` (new)
- **Depends on:** none
- **Files:** `platform/modules/proc_legal_assistant/{__init__.py, contract.py, service.py, models.py, texts.py,
  tests/__init__.py, tests/test_models.py}` (all new) and `platform/pyproject.toml` (add `"modules.proc_legal_assistant"` to
  the independence list at `:69-75`)
- **Change:**
  - `models.py` (Pydantic): `Label`, `Flag = Literal["to_confirm","inactive","fictitious","simulated","boundary"]`,
    `Nature`, `Category` (four article 50 keys), `Section = Literal["procedure","article","search","tender"]`,
    `SentenceKind = Literal["amount","category","procedure","committee","invitation","citation","article",
    "search_hit","search_unavailable","search_empty","tender_status","tender_nature","tender_j120","tender_legal_end",
    "tender_days_left","tender_risk"]`; `Sentence(kind, text, label, flags=[], rule_id=None)`;
    `Citation(rule_id, text_id, title, article, version|None, version_basis: Literal["confirmed",
    "corpus_unconfirmed","not_loaded"], effective_date|None, label, rule_status: Literal["active","to_confirm",
    "inactive"], fictitious, language, excerpt)`; `ConflictFlag(kind: Literal["citation_missing","offer_validity",
    "nature"], subject, source_a, source_b)`; `SelectedNote(id, label, text)`; `QUESTION_MAX = 2000`;
    `AskRequest(question: str (min 1, max QUESTION_MAX), language: Literal["fr","ar"]="fr", tender: int|None (ge=1),
    lot: int|None (ge=1))`; `RISK_READERS = frozenset({"procurement_officer","committee_secretariat",
    "director_general"})` (kept equal to the risk endpoint's rule by an app test, U7);
    `AssistantAnswer(outcome: Literal["answered","needs_input"], reason, language, sections, sentences, citations,
    conflicts, notes: list[SelectedNote], notes_status: Literal["selected","none","unavailable","not_requested"],
    remarks: list[str], prompt: str|None, fictitious_corpus: bool, level: Literal["confidential"]="confidential")`.
  - `texts.py`: `TEXTS[key][lang]` (fr, ar) for every code-written string, as `str.format` templates: every sentence
    kind; procedure names (`simplified`), on-bound and undetermined procedure phrases; category and nature names;
    committee "à confirmer" and one phrase per `route_committee` reason; status clause per `citation_state.missing`
    reason and for `inactive`; version bases; needs-input questions (`nature_unknown`, `category_unknown`,
    `amount_ambiguous`, `amount_too_precise`, `target_unknown`, `target_ambiguous`, `target_incomplete`); remarks
    (`nature_from_tender`, `excerpt_other_language`, `decree_not_loaded`, `notes_unavailable`, `humans_decide`);
    conflict captions; units. Arabic strings contain Arabic letters. `normalise(text)` (lower case, French accents,
    Arabic diacritics and tatweel removed, alef variants and apostrophes unified, whitespace collapsed);
    `fmt_amount(Decimal, lang)` (no-break-space grouping, decimal comma, millimes only when not zero; no float);
    `fmt_date(date, lang)`.
  - `contract.py`: re-exports the models, `SCHEMA = "proc_legal_assistant"` (reserved), `health()` like `proc_rules`'.
    `service.py`: `health(schema)`. U6 extends both.
- **Tests:** `test_models.py`: `test_question_2000_accepted`, `test_question_2001_refused`, `test_empty_question_refused`,
  `test_language_fr_ar_only`, `test_tender_and_lot_positive`; `test_fmt_amount` (grouping, millimes shown only when
  not zero, an exact `Decimal` with three decimals round-trips); `test_texts_complete` (every key has fr and ar, Arabic
  has Arabic letters, no template has an unknown field).
- **Done when:** `cd platform && pytest modules/proc_legal_assistant app/tests/test_architecture.py -rs` green, `lint-imports`.

### U3: Question parsing, targets and nature

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U2
- **Files:** `platform/modules/proc_legal_assistant/{parsing.py, nature.py, targets.py, tests/test_parsing.py,
  tests/test_nature.py, tests/test_targets.py}` (all new)
- **Change:**
  - `parsing.py` (uses `texts.normalise`): `TargetRef(tender: int|None, lot: int|None)`; `Parsed(amount: Decimal|None,
    amount_problem: Literal["amount_ambiguous","amount_too_precise"]|None, articles: list[str], targets:
    list[TargetRef])`; `parse(question, normalize_article_key) -> Parsed`, rules of Approach step 1 (the article-key
    function is injected so tests need no corpus).
  - `nature.py`: `detect_nature`, `detect_it`, `nature_of_tender_kind`, `category_of`, `resolve(question, tender_kind)
    -> NatureResult(nature, category, source, question_nature, tender_nature)`. Lexicons: works `travaux`, `أشغال`;
    supplies `fourniture(s)`, `acquisition`, `تزويد`, `اقتناء`; services `service(s)`, `prestation(s)`, `خدمات`;
    studies `étude(s)`, `دراسة`, `دراسات`; IT `informatique`, `télécom*`, `logiciel(s)`, `إعلامية`, `اتصالات`; non-IT
    `non informatique`, `hors informatique`, `غير إعلامية`.
  - `targets.py`: `Target(tender: int, lot: TenderLot, lots: list[TenderLot])`, `TargetProblem(reason, ref)`,
    `resolve_target(refs, screen, get_tender) -> Target | TargetProblem | None`, rules of Approach step 2.
- **Tests:** `test_parsing.py`: amounts plain, space-grouped, no-break-space-grouped; decimal comma with one to three
  decimals; `test_more_than_three_decimals_refused`; `test_dot_three_digits_ambiguous`; dot with two digits is
  decimal; `test_amount_strictly_beside_threshold`; marked amount preferred; two marked amounts ambiguous; a year
  without marker ignored; tender `AO 12`, `appel d'offres n° 12`, `طلب العروض عدد 12`; lot `12.2`, `lot 2 de l'AO 12`,
  `القسط 2`; article `article 50`, `art. 50 bis`, `الفصل 50`; reference digits are not amounts;
  `test_no_float_in_module`. `test_nature.py`: each lexicon word fr and ar; two natures give `None`; accents and case;
  no partial word; categories with and without IT markers; tender `works` against a question saying supplies.
  `test_targets.py`: the seven G9 tests, fake `get_tender` over hand-built `TenderLot`s.
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -rs` green, `lint-imports`.

### U4: Facts by code

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U1 (`level` on the search port), U2, U3 (`NatureResult`, `Target`, `Parsed`)
- **Files:** `platform/modules/proc_legal_assistant/{ports.py, facts.py, tests/test_facts.py, tests/test_conflicts.py}`
  (all new)
- **Change:**
  - `ports.py`: `@dataclass(frozen=True) class Ports` with `select_procedure`, `route_committee`, `committee_case`,
    `citation_state`, `corpus_text_id` (wrapping `get_catalogue().corpus_text_id`), `get_deadline`, `get_article`,
    `list_texts`, `search`, `normalize_article_key`, `get_tender`, `tender_risk`, `j120_milestones`,
    `legal_offer_validity`; `default_ports()` binds them to the contracts of `proc_rules`, `proc_legal`,
    `proc_contracts`, `proc_or`. No other cross-module import in `proc_legal_assistant` except `modules.agent.contract` and
    `modules.identity.contract` (U5, U7).
  - `facts.py`: `Facts(sentences, citations, conflicts, remarks, note_context: NoteContext-inputs)` (the inputs U6 needs
    to build the `NoteContext`: flags present, `committee_undetermined`, `boundary`, `risk_shown`, `fictitious_corpus`);
    `procedure_facts(amount, nature_result, *, lang, as_of, ports)`, `article_facts(key, ...)`, `search_facts(question,
    ...)`, `tender_facts(target, *, can_read_risk, ...)`, `cite(rule_id, ...)`, `status_clause(state, lang)`; behaviour
    of Approach step 5. `COMMITTEE_STAGE = "opening"`. One function per `SentenceKind`, label from the constant table
    `LABEL_OF_KIND` (search hits take the hit's label); rule sentences require a `CitationState` argument.
- **Tests** (fake `Ports`; proc_rules' real functions over a `Catalogue(dict)` from the shipped YAML; an active rule or a
  routed committee simulated by fakes): `test_facts.py`: `test_each_sentence_kind_has_its_label`; works inside the
  range: simplified procedure and invitation rule; on each works bound: on-bound phrase, flag `boundary`, no
  invitation; `test_amount_beside_threshold_outcome`; below the minimum: undetermined; never "appel d'offres" in a
  sentence; each category reads its own bounds; `test_committee_aggregate_makes_no_citation_lookup`;
  `test_committee_routed_cites_specific_rule`; `test_unconfirmed_rule_sentence_has_flag_and_clause`;
  `test_unconfirmed_rule_version_basis_is_corpus`; `test_confirmed_rule_uses_confirmed_version`; bound text preferred
  over the rank fallback; no decree: `not_loaded` and a remark; excerpt language fallback and cut;
  `test_search_passes_confidential`; hit labels; search unavailable and empty sentences;
  `test_legal_date_hidden_when_not_citable`; `test_legal_date_shown_when_citable`;
  `test_tender_section_has_no_confidential_value`; `test_risk_omitted_without_permission`; risk flagged `simulated`
  when permitted; `test_inactive_rule_flag`. `test_conflicts.py`: `citation_missing` naming both sources; none when the
  article exists; `offer_validity` only when citable and different; `nature` conflict; Arabic captions.
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -rs` green, `lint-imports`.

### U5: Note catalogue and selection

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U2
- **Files:** `platform/modules/proc_legal_assistant/{notes.py, tests/test_notes.py}` (both new)
- **Change:** `notes.py`: `Note`, `NoteContext`, `NOTES` (the table of Approach step 6, French text as given, Arabic
  equivalents, `description_fr` short distinct phrases with no digit), `candidates(ctx)`, `MAX_NOTES = 2`,
  `TASKS = ("proc.legal_assistant_route", "proc.legal_assistant_bind", "proc.legal_assistant_draft")`, `NONE_ROUTE = "aucune"`,
  `build_round_spec(candidate_ids, lang) -> AgentSpec`, `select_notes(question, candidates, lang, runner) ->
  NoteSelection`, behaviour of Approach step 6. `runner` is `modules.agent.contract.run` by default.
- **Tests** (`test_notes.py`, stand-in runner recording each `(spec, request)` and returning hand-built `AgentReply`s):
  `test_model_strings_never_reach_answer` (G1, the six examples); `test_round_options_are_candidates_plus_none`;
  `test_route_outside_candidates_ignored`; `test_at_most_two_notes`; `test_aucune_stops`; `test_no_candidate_no_run`;
  `test_unavailable_gives_facts_alone` (outcome `unavailable` or an exception: `status="unavailable"`, no note);
  `test_runs_at_confidential` (every request `level="confidential"`, spec has no tool);
  `test_every_note_has_label_and_both_languages`; `test_note_texts_have_no_digit`; `test_build_round_spec_valid` (a
  real `AgentSpec` builds in fr and ar for every subset of up to 25 candidates); `test_candidates_follow_context`
  (each note's predicate).
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -rs` green, `lint-imports`.

### U6: The ask service

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U3, U4, U5
- **Files:** `platform/modules/proc_legal_assistant/{service.py, contract.py, README.md (new, French), tests/test_service.py
  (new), tests/test_boundaries.py (new)}`
- **Change:**
  - `service.py`: `ask(request, *, can_read_risk, as_of=None, ports=None, runner=None) -> AssistantAnswer`: Approach
    steps 1 to 7; `ports` defaults to `ports.default_ports()`, `runner` to `modules.agent.contract.run`, both looked up
    at call time through module-level names (`DEFAULT_RUNNER`, `default_ports`) so app tests can patch them; `as_of`
    defaults to today in `Africa/Tunis`. Any exception in note selection gives `notes_status="unavailable"`; facts are
    always returned.
  - `contract.py`: export `ask`, `AskRequest`, `AssistantAnswer`, `RISK_READERS`, `QUESTION_MAX` and the models.
  - `README.md` (French): purpose, flow, label table, notes catalogue and how to add a note (code review), local only,
    risk permission, fictitious corpus, the owed run.
- **Tests:** `test_service.py` (fake ports, stand-in runner): `test_nature_unknown_asks_without_model_call`,
  `test_category_unknown_asks`, `test_amount_ambiguous_asks`, `test_target_unknown_asks`, `test_search_when_nothing_else`,
  `test_sections_combine` (tender and amount), `test_notes_appended_from_catalogue`, `test_notes_unavailable_remark`,
  `test_fictitious_corpus_flag`, `test_humans_decide_remark`, `test_risk_flag_passed_to_tender_facts`.
  `test_boundaries.py`: `test_module_calls_only_read_functions` (G12); `test_no_model_text_field` (no field of
  `AssistantAnswer` is filled from `AgentReply.text`: AST check that `.text` of a reply is never read in
  `proc_legal_assistant`).
- **Done when:** `cd platform && pytest modules/proc_legal_assistant app/tests/test_architecture.py -rs` green, `lint-imports`.

### U7: HTTP route, access entry, registry

- **Module:** `platform/modules/proc_legal_assistant`, `platform/app`, `platform/modules/inference`
- **Depends on:** U6
- **Files:** `platform/modules/proc_legal_assistant/adapters/{__init__.py, http.py}` (new), `platform/app/api.py`,
  `platform/app/access.py`, `platform/app/tests/test_access.py`, `platform/modules/inference/registry.yaml`,
  `platform/app/tests/test_api_assistant.py` (new), `platform/app/tests/test_assistant_registry.py` (new)
- **Change:**
  - `http.py`: `router = APIRouter(prefix="/assistant", tags=["assistant"])`; `@router.post("/ask",
    response_model=AssistantAnswer) def ask(req: AskRequest, user: User = Depends(identity.current_user))` calling
    `contract.ask(req, can_read_risk=bool(set(user.roles) & RISK_READERS))`. No write.
  - `api.py`: one import, one tuple entry (`:50-51`). `access.py`: one line after `:82`:
    `("POST", "/assistant/ask"): READ_TENDERS,`. `test_access.py`: one `LITERAL_MATRIX` line after `:225`, `+ 1` at
    `:235`.
  - `registry.yaml`: after `:48`, `{task: proc.legal_assistant_route, operation: decide, priority: live, model: ollama.chat}`,
    `{task: proc.legal_assistant_bind, operation: decide, priority: live, model: ollama.chat}`,
    `{task: proc.legal_assistant_draft, operation: generate, priority: live, model: ollama.chat}`; no fallbacks.
- **Tests:** `test_assistant_registry.py::test_assistant_tasks_local_only` (G4). `test_api_assistant.py`
  (`signed_in_client`; `service.default_ports` patched with fake ports holding one synthetic tender, and
  `service.DEFAULT_RUNNER` with a stand-in returning `unavailable`): answer shape; `test_question_2001_is_422`; empty
  question, language other than fr/ar, tender or lot zero: 422; `legal_admin`: 403; unsigned: 401;
  `test_evaluation_member_gets_tender_facts_without_risk`; `test_procurement_officer_gets_risk`;
  `test_risk_readers_match_risk_endpoint`.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_api_assistant.py
  app/tests/test_assistant_registry.py modules/inference app/tests/test_architecture.py -rs` green, `lint-imports`.

### U8: End-to-end proof through inference's runtime

- **Module:** `platform/app/tests`
- **Depends on:** U1, U6
- **Files:** `platform/app/tests/test_assistant_end_to_end.py` (new)
- **Change:** reuse the harness of `app/tests/test_agent_end_to_end.py` (`clean_tracing`, `RecordingAdapter`,
  `harness`, `scripted`) with a temporary registry holding the three assistant tasks on
  `fake_model("fake.local", decide_mode="verbalized", clearance="confidential")`. Load the fictitious decree fixtures
  (`fictif_decret_v1_fr.yaml`, `fictif_decret_v1_ar.yaml`, `fictif_decret_v2_fr.yaml`) into the memory store as
  `app/tests/test_api_legal.py` does. Real catalogue; `as_of` after v2's effective date; `can_read_risk=True` unless
  stated. The scripted decide answers are option letters (`reply:A`); work out the letter from the candidate order
  (catalogue order, `aucune` last).
- **Tests:**
  - `test_demo_works_question` (fr): a works question with an estimate strictly inside the works simplified range,
    digits and a currency marker. Assert: `answered`; sections `["procedure"]`; a `procedure` sentence with the
    simplified procedure's name, `legal`, flag `to_confirm`, status clause; a `committee` sentence "à confirmer",
    `legal`, `to_confirm`, no committee citation; an `invitation` sentence; a `citation` sentence for article `50`,
    version `v2`, basis `corpus_unconfirmed`, `Citation.fictitious` true; `fictitious_corpus` true; a
    `citation_missing` conflict for article 51 naming both sources; the notes chosen by the script (for example
    `confirm_rules` then `aucune`) with their catalogue text; at most two decide calls, no generate call; every sent
    request at `confidential`; no digit of the amount in any sent message.
  - `test_demo_works_question_ar`: same in Arabic.
  - `test_model_output_is_only_a_choice` (G1): for each of the six example strings scripted as the decide reply: no
    note selected, facts unchanged, the string absent from the answer JSON.
  - `test_external_model_only_gives_facts_alone`: only `http_model("ext.main", clearance="internal")`: facts present,
    `notes_status="unavailable"`, `RecordingAdapter.sent` empty.
  - `test_unknown_nature_asks`: `needs_input`, `nature_unknown`, no model call.
  - `test_article_question`: an `article` sentence and a citation whose excerpt is a verbatim prefix of the fixture.
  - `test_tender_reference_in_question`: a conftest synthetic tender referenced in the question: `tender` section, J120
    `contractual`, legal end "à confirmer".
- **Done when:** `cd platform && pytest app/tests/test_assistant_end_to_end.py -rs` green, no skip.

### U9: Web library for the assistant

- **Module:** `web/`
- **Depends on:** U7
- **Files:** `web/lib/assistant.ts` (new), `web/tests/assistant.test.ts` (new)
- **Change:** types mirroring `AssistantAnswer`, `Sentence`, `Citation`, `ConflictFlag`, `SelectedNote`, `Label`,
  `Flag`, `SentenceKind`; `QUESTION_MAX = 2000`; `ASSISTANT_ROLES` (READ_TENDERS roles); `canAsk(roles)`;
  `parsePositiveInt(raw)`; `cleanQuestion(raw): string | "empty" | "too_long"`; `askError(status): "invalid" |
  "forbidden" | "unavailable"`; `labelKey`, `flagKey`, `basisKey`; `isAnswer(value)`. Pure, no `server-only`.
- **Tests:** role parity with the `("POST", "/assistant/ask")` line of `platform/app/access.py`; `askError` for 0, 400,
  401, 403, 422, 500, 503; `parsePositiveInt` cases; `cleanQuestion` at 0, 1, 2,000 and 2,001 characters (2,001 gives
  `too_long`); `isAnswer`.
- **Done when:** `cd web && npm run typecheck && npm test` pass.

### U10: Legal assistant screen

- **Module:** `web/`
- **Depends on:** U9
- **Files:** `web/app/[locale]/(rassed)/rassed/legal/{page.tsx, actions.ts, ask-form.tsx}` (new),
  `web/components/rassed-tabs.tsx`, `web/messages/fr.json`, `web/messages/ar.json`,
  `web/tests/assistant-messages.test.ts` (new)
- **Change:**
  - `actions.ts` (`"use server"`): validates (`too_long` gives the `errors.tooLong` message, no API call), calls
    `apiPost("/assistant/ask", {question, language: locale, tender, lot})`, returns `{answer, error, question}`.
  - `ask-form.tsx` (client, `useActionState`): `textarea` with `maxLength={QUESTION_MAX}` and a live count;
    optional tender and lot numbers; errors `role="alert"`; `prompt` shown as the assistant's question; otherwise
    "Faits" (each sentence, label badge, flag badges; a `legal` badge always followed by its `to_confirm`/`inactive`
    badge), "Sources" (title, article and version in `dir="ltr"`, version basis, rule status, date, excerpt in a
    `<blockquote>`), "Conflits" (both sources), the fictitious banner, "Notes" (each note's code text and label
    badge), remarks and the humans-decide footer. Logical CSS, existing classes.
  - `page.tsx`: title, lede; `canAsk` false shows a notice and no form.
  - `rassed-tabs.tsx`: `{ href: "/rassed/legal", key: "legal" }` after alerts.
  - `fr.json` / `ar.json`: `rassedNav.legal`; an `assistant` block with `title`, `lede`, `question`, `questionHint`,
    `questionCount` (ICU), `tender`, `lot`, `submit`, `facts`, `sources`, `article`, `version`, `effective`,
    `conflicts`, `conflictBetween`, `notes`, `notesUnavailable`, `fictitious`, `notAllowed`,
    `labels.{legal,contractual,internal,recommendation}`, `flags.{to_confirm,inactive,fictitious,simulated,boundary}`,
    `versionBasis.{confirmed,corpus_unconfirmed,not_loaded}`, `ruleStatus.{active,to_confirm,inactive}`,
    `errors.{invalid,forbidden,unavailable,tooLong}`. Every Arabic value contains Arabic letters.
- **Tests:** `assistant-messages.test.ts`: every label, flag (including `inactive`), basis, rule status and error key in
  both catalogues; `rassedNav.legal` in both. `web/tests/i18n.test.ts` stays green.
- **Done when:** `cd web && npm run typecheck && npm test && npm run build` pass.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; `proc_legal` files versus new `proc_legal_assistant` files and `pyproject.toml` |
| 2 | U3, U5 | Each needs only U2; disjoint new files |
| 3 | U4 | Needs U1, U2, U3 |
| 4 | U6 | Needs U3, U4, U5; edits U2's `contract.py` and `service.py` |
| 5 | U7, U8 | Both need U6 (U8 also U1); U7 edits app wiring and the registry, U8 adds one test file |
| 6 | U9 | Needs U7's access line and response shape |
| 7 | U10 | Needs U9 |

## Test strategy

- Spec, tests and code line up through G1 to G15, each with named tests, and through the boundary cases: each works
  bound, one millime either side with exact decimals, the four categories, more than three decimals, the ambiguous dot,
  every target problem, question length 2,000 and 2,001, every note predicate.
- The model is never trusted: module tests use a stand-in runner; the graph runs only in U8 through inference's
  runtime with a scripted `FakeAdapter` of `confidential` clearance. No AFI data: catalogue in the repository,
  fictitious corpus, fake or synthetic tenders. No skip.
- Commands: `cd platform && lint-imports && pytest -rs`; `cd web && npm run typecheck && npm test && npm run build`.
- Not covered deterministically: a real local model's note choices, the real decree. Owed by a person (Verification
  step 3). Screen QA in both directions: `/browser-verify` after the build.

## Edge cases

- Amount on a works bound: `to_confirm_by_person`, flag `boundary`, no procedure, no invitation; note `on_bound` among
  the candidates.
- One millime outside the range, or zero: `undetermined`; the assistant never writes "appel d'offres".
- `350.000`: asked; `350000,0001`: refused; `350 000,5`: 350000.5.
- A year and an amount: the year without a marker is ignored; two marked amounts are asked about.
- Two different targets, or a lot without a tender: asked; unknown reference: said unknown.
- Empty committee routing (shipped): "à confirmer", no lookup with the aggregate id, no article.
- No local model, or the model answers outside the options: facts alone, `notes_status="unavailable"` or `none`.
- Search index incomplete or empty: code sentence; a question over 2,000 characters never reaches retrieval.
- An unconfirmed `period` with an arithmetic legal date: no date shown.
- A rule confirmed then edited: `confirmation_outdated`, "à confirmer" again.
- `evaluation_member`, `technical`, `finance`: tender facts without risk.

## Project rules

- **Numbers from code.** Every number, date, article and version is written by code templates; notes hold no digit.
- **Humans decide.** Read-only (G12); no event; notes and templates never advise an award, approval, signature,
  notification or payment; humans-decide footer.
- **Data protection.** Model calls go through `modules.agent.contract.run` (inference by task name), `decide` only, at
  `confidential`; the registry routes the assistant's tasks only to the local model (G4); the search query is embedded
  at `confidential` (G5); the model sees the masked question and code-written option descriptions, never a fact
  value; tender facts exclude bidders, awardees, amounts and estimates (G13); risk follows the risk endpoint's roles
  (G14).
- **Citations.** Each legal sentence carries its label, flags, status clause, and a citation with version basis (G6);
  the committee is never cited without a specific confirmed routing rule (G7).
- **Languages.** fr and ar templates and notes; RTL through existing `dir` handling and logical CSS.
- **Module boundaries.** `proc_legal_assistant` imports only the `contract.py` of `agent`, `identity`, `proc_rules`,
  `proc_legal`, `proc_contracts`, `proc_or`, and `kernel`; listed in the independence contract (U2).
- **No issue numbers in code or comments.**

## Interaction surface

- **proc_legal.search** gains an optional argument; `/legal/search` unchanged; fakes without it keep working (U1).
- **Agent skeleton:** not touched; used only through `run` with fixed-reply routes.
- **proc_rules (#134):** `citation_state` only for specific catalogue rules; never for `committee_routing`; no
  `confirm_rule`; no cache of its own (proc_rules' 30-second snapshot applies).
- **Inference registry:** three new local-only tasks; `test_registry.py` unaffected; the new test pins them.
- **Identity:** the route uses `identity.current_user` for roles only; the user is not stored or logged.
- **Roles:** `POST /assistant/ask` for READ_TENDERS; risk for `RISK_READERS` (= PLANNING, test-pinned);
  `legal_admin`, `afi_agent`, `dalila_admin`, `super_admin` get 403.
- **Shared files:** `app/access.py`, `app/tests/test_access.py`, `app/api.py`, `registry.yaml`, `pyproject.toml`,
  `rassed-tabs.tsx`, `messages/*.json`: one-line or new-key edits.
- **Schema, events, jobs:** none. **Screens:** a third Rassed tab; CI's smoke render of `/fr/rassed` shows it.

## Risks and open questions

- Non-blocking: **no notes without a local model.** Production needs `ollama.chat` running locally for note selection;
  without it the facts are shown alone, by design.
- Non-blocking: **note catalogue content** is reviewed code; adding or rewording a note is a code change with its test.
- Non-blocking: **committee stage** `COMMITTEE_STAGE = "opening"`; check it when routing rules are entered.
- Non-blocking: **invitation rule** shown only for the `simplified` procedure, read from the catalogue's rule name.
- Non-blocking: **`legal_admin` excluded** because the tender section reads tender data.
- Non-blocking: **routing by code.** The original scope ruling said the route comes from the skeleton's routing; with
  the round 1 and 2 rulings the skeleton's routing selects notes and code chooses the fact sections.
- Open blocker issues: #9 open (code merged, not used). #12, #11, #48, #73 closed.
- No BLOCKING question.

## Verification

1. Gates: `cd platform && lint-imports && pytest -rs` (no skip); `cd web && npm ci && npm run typecheck && npm test &&
   npm run build`; Docker build and smoke (`/dockerize-local`).
2. Local stack: import the fictitious decree fixtures; sign in as a procurement officer; `/fr/rassed/legal`; ask the
   works question with an amount inside the works simplified range. Expected: facts with badges, every legal sentence
   "à confirmer", committee "à confirmer" with no article, article 50 version v2 "version du corpus, règle non
   confirmée" with the fictitious banner, a conflict for article 51, and notes from the catalogue (local model) or the
   "notes indisponibles" remark. Same in `/ar/rassed/legal`, right to left. As `evaluation_member`, a tender question
   shows no risk.
3. Owed by a person: real decree imported, citation text bound, a rule confirmed with `rassed confirm-rule`, a local
   model running; check facts, confirmed version, note choices; record it on the issue.
4. Regression signs: `/legal/search` behaviour; the access matrix count; an assistant task missing or external (the
   registry test fails); `RISK_READERS` drifting from the risk endpoint (its test fails).

## Out of scope

- The briefing agent (#87), voice (#61, #91), the rule repository (#62); confirmations themselves are a person's act.
- Conversation memory; penalty, scheduling or what-if questions; language detection and Arabizi (#9).
- Any write.

## Design review

### Round 1 (Codex `gpt-6.1-sol`, effort `max`; then "Ruling after audit round 1")

- **Audit verdict:** DO NOT IMPLEMENT. **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - Worded estimates and bidder names reach an external model (both, blocker): every model call is `confidential`, the
    registry routes the assistant's tasks to the local model only, the model never sees a fact value.
  - Legal search embeds the question as public (audit, blocker): U1 adds `level` to `proc_legal.search`.
  - Grounding blacklist lets invented facts through (both, blocker): factual sentences became code templates.
  - Spans do not preserve provenance; required status tokens had no field (both, major): spans and provenance dropped;
    the agent skeleton is untouched; the status clause is a template argument.
  - Legal date ignored `citable` (audit, major): gated (G8).
  - Targets never came from the question; no lot (both, major): code parses and resolves them (G9).
  - Float conversion at boundaries (red team, major): `Decimal` end to end (G10).
  - Production registry untested (audit, major): `test_assistant_registry.py` (G4).
  - Missing `inactive` translation (audit, minor): added.
- **Raised and rejected:** unit sizes above the guideline (audit, minor): accepted by the decision-maker.

### Round 2 (Codex `gpt-6.1-sol`, effort `max`; then "Ruling after audit round 2")

- **Audit verdict:** SOUND WITH FIXES. **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - The explanation guard still let invented procedures and deadlines through ("Le délai est d'un mois", "Optez pour le
    négocié"; red team blocker, audit major): the free explanation block, `explain.py` and the forbidden-word lists are
    removed. Notes are a closed code catalogue; the model only selects up to two through the skeleton's route
    `decide` at `confidential`; `reply.text` is never read (ruling 1; G1, G3, `test_no_model_text_field`).
  - Committee citation with the aggregate id `committee_routing` raises `KeyError` (both, major): the aggregate is never
    looked up; undetermined (including empty routing) says "à confirmer" with no citation; only specific rules in
    `details.rules` are looked up when routed (ruling 2; G7, two named tests).
  - The assistant exposed risk to roles denied the risk endpoint (red team, major): the route receives the signed-in
    user; risk only for `RISK_READERS`, pinned equal to the risk endpoint's rule (ruling 3; G14, named test for
    `evaluation_member`).
  - U4 consumed U3's results without a dependency edge (audit, major): U4 depends on U3; waves re-derived (ruling 4).
  - The level test bypassed the public contract (audit, major): `test_contract_forwards_level` calls
    `modules.proc_legal.contract.search` (ruling 5; G5).
  - Accepted question length exceeded the retrieval query limit (audit, minor): `QUESTION_MAX = 2000`, tests at 2,000
    and 2,001 in the model, API and web (ruling 6; G15).
- **Raised and rejected:** none.
- **Could not be checked:** the real decree's content and a real local model's note choices (owed by a person).
