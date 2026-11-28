# Dalila: semantic module, concept mapping and SPARQL

- **Issue:** #29 (kata `4z3h`)
- **Status:** Draft (round-1 audit reconciled)
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_semantic` (new), `platform/modules/inference/registry.yaml`,
  `platform/app/` (health wiring and its access test), `platform/kernel/tests/test_migrations_all.py`,
  `platform/pyproject.toml`, `README.md`, `docker/dalila/rebuild.sh`
- **Plan item:** D1-05 · phase 1 · wave 2
- **Date:** 2026-11-28
- **Base:** `origin/main` at `757ef49` (the merge of #28, PR #170). The plan was first written stacked on #28's
  branch; #170 merged during the audit and the branch was rebased onto `origin/main`. The tree of `757ef49` is
  identical to #28's last head `e957488`, so every `path:line` below holds on `main`; the `dalila_ontology`,
  `retrieval`, `inference`, `guards`, `dalila_sources`, `dalila_data` and `agent` files cited are also byte-identical
  to the first draft's base `58a7f67`. The pull request targets `main`.
- **Scope ruling:** the dump's knowledge table moved to #171 (waits for a person's ruling on its classification);
  `search_knowledge` here covers the `dalila_sources` collection only.

## Context

Dalila must understand a visitor's words before any domain tool runs. The brief's request flow puts this at the
"understanding" step: detect the language, then link the question to ontology concepts, then decide what to do
(ask a choice question, search lots or zones, consult the knowledge base). #28 built the concept graph (nine classes,
labels in every variety, guarded read-only SPARQL). This issue builds the module that uses it: shortlist concepts by
meaning with BGE-M3 embeddings, let a decision model pick among the shortlist, run committed SPARQL templates, and
search the knowledge base by meaning. #30 (guided conversation agent, eight dependants) calls this module; this plan
fixes the interface #30 will use.

The rule that shapes the design: facts come from code, choices from decision models. Exact label matches, zone
codes, tool kinds and SPARQL results are code facts. The model only picks one of a closed list of concepts the code
already shortlisted, and its pick is accepted only above a probability fixed in code. A model or embedding outage
never blocks a text answer: the module degrades to exact matching and says so with a reason code.

The architecture document that defines "the three request traces" is not in the repository and could not be
fetched (the Drive connector was signed out; #28's plan hit the same wall). The three traces are therefore derived
from the issue, `docs/PLAN.md:118`, and the brief's request flow and acceptance lines (BF17: "terrain", "plot",
"أرض" and "9at3a" lead to the same concept, and a reformulated question finds the same knowledge). They are stated
in U9 and in "Risks and open questions" so the requester can correct them.

## Current state

What exists (base `58a7f67`), all under `platform/` unless stated:

- `modules/dalila_ontology/contract.py:16-26`: `NAMESPACE`, `INDIVIDUALS` (`zone/<code>`, `kind/<slug>`,
  `service/<code>`), `GRAPH_IRI`, the nine `CLASSES`, `VARIETIES`, `MAX_ROWS = 1000`.
- `modules/dalila_ontology/contract.py:38-47`: `Concept(iri, kind, class_iri, pref_labels, alt_labels, zone_code,
  tool_kind, service_category, amenity_ids)`; `:50-53` `ConceptMatch(iri, kind, class_iri)`; `:56-70` `Term`,
  `SelectResult(variables, rows, truncated)`, `AskResult`; `:73-75` `OntologyVersion(sha256, source_import_run)`.
- `modules/dalila_ontology/contract.py:97-126`: `OntologyError(reason)` and its subclasses `StoreUnavailable`,
  `QueryRefused`, `OntologyChanged`, ... carrying a reason code only.
- `modules/dalila_ontology/contract.py:143-168`: `version()`, `concepts()`, `match_label(text)`,
  `select(query, bindings)`.
- `modules/dalila_ontology/service.py:154-177`: `match_label` normalizes the text and compares it with
  `skos:hiddenLabel` exactly, sorted by IRI. The normalizer (`modules/dalila_ontology/normalize.py:9-21`) keeps
  Arabizi digits ("9at3a" stays "9at3a"), folds case and diacritics, and is internal (not in `contract.py`), so the
  new module must call `match_label` rather than reimplement it.
- `modules/dalila_ontology/service.py:225-234`: `concepts()` pages the whole graph between two `version()` reads,
  retries once, then raises `OntologyChanged`. With nothing loaded it returns `[]` and `version()` returns `None`.
- `modules/dalila_ontology/sparql.py:67-118`: the guard accepts SELECT and ASK only, no `SERVICE`, no dataset
  clause, at most 20 000 characters. Bindings (`:93-102`) render an `int` as `xsd:integer`, a `str` starting with
  `NAMESPACE` or `INDIVIDUALS` as an IRI, any other `str` as an escaped literal; they are appended as one trailing
  `VALUES` row (`:116`) and the whole text is re-checked. `select` is capped at `MAX_ROWS` with `truncated`
  (`service.py:151`).
- `modules/dalila_ontology/graph.py:122-146`: each zone individual `zone/<code>` carries `dal:zoneCode` and links to
  the curated `kind/<slug>` individuals through `dal:hasInfrastructureInfo` / `dal:hasUtilityInfo`, and to
  `service/<slug>` individuals through `dal:hasServiceInfo`. No Lot, Governorate, ActivitySector, Incentive or
  Procedure individuals exist; those are classes only.
- `modules/dalila_ontology/service.py:251-258`: the #28 Done-when ties "9at3a", "terrain", "plot", "أرض" to
  `NAMESPACE + "Lot"`.
- `modules/dalila_ontology/service.py:61-73`: under `DALILA_ONTOLOGY_STORE=memory` (forced for the whole suite at
  `conftest.py:44`) the store is a process-wide `MemoryStore` singleton that starts empty;
  `service.rebuild(store=, reader=, reasoner=)` (`:109-110`) loads it with an injected reader and verdict.
- Python's `\w` does not match combining marks (Unicode category `Mn`), so a `\w+` tokenizer splits vowelled Arabic
  ("أَرْض") and decomposed Latin ("ae" followed by U+0301) inside a word; `match_label`'s normalizer strips those
  marks only when it receives the whole word.
- `modules/retrieval/contract.py:16`: `EMBED_TASK = "retrieval.embed"`; `:89-117` `Document(id 1..200, collection,
  source, title, text, level, citation, metadata)` with `metadata` filterable by exact match; `:135` `Hit`;
  `:206` `index`, `:212` `search(query, collection, k, filters, level)`, `:220` `delete_documents`. A collection is any
  name matching `:19`. `search` embeds the query first and has no lexical-only fallback: an inference error
  propagates (`modules/retrieval/service.py:149-164`: an empty collection returns `[]` at `:155-156`, otherwise the query is embedded at `:164`).
- `modules/inference/registry.yaml:52`: `retrieval.embed` runs on `ollama.bge-m3` (local, cleared for confidential).
  `:50` `dalila.route` exists (decide, `lunaroute.chat` then `ollama.chat`) and has no caller. `:58-63` the
  assistants' decide tasks run on `ollama.chat` only.
- `modules/inference/contract.py:96-99` `Message(role, content, level)`; `:126-139` `DecideRequest(task, messages,
  options 2..26, options_level, known)`; `:212` `Decision(choice, probabilities, method)`; `:342` `decide`. Unlabelled
  data counts as confidential (`:7-8`); the gate blocks a call whose level exceeds the model's clearance.
- `modules/guards/contract.py:221`: `redact_personal_data(text, known_names=None) -> RedactionResult(text, removed)`.
  `modules/dalila_sources/indexing.py:126` redacts source text with it before indexing.
- `modules/dalila_sources/contract.py:11`: `COLLECTION = "dalila_sources"`, the only Dalila knowledge collection in
  retrieval today, written by the sources reader (#31).
- `modules/dalila_data/contract.py:37` classifies the dump's knowledge table `chatbot_knowledge` as `personal`, and
  `:43-46` leaves it out of `EXPOSED_TABLES`: no contract function reads it. Its indexing moved to #171.
- `modules/retrieval/contract.py:60-68` `_check_text` refuses NUL and any string that does not encode as UTF-8
  (an unpaired surrogate); `:148-162` `_SearchArgs` caps the query at `MAX_QUERY_CHARS` (2 000) and refuses a blank
  one; `Document` fields go through the same check (`:98-101`). A bad argument raises Pydantic `ValidationError`, not
  `RetrievalError`, and redaction placeholders can make a 2 000-character text longer.
- `modules/agent/contract.py:423-427`: `AgentRequest.context` carries code-owned values into a run; the agent binder
  only lifts digits, dates and identifiers from the user's text, so concept understanding must happen before
  `agent.run` (this module) and be handed to the agent by #30.
- `modules/proc_legal_assistant/notes.py` (`build_round_spec`, `select_notes`): prior art for "the model picks from
  a closed set, in rounds, removing each pick, with a `none` option".
- Registration surface for a new module: `pyproject.toml:88` (independence contract list, last entry
  `"modules.dalila_ontology"`) and `:56` (package data); `app/api.py:33-47` `MODULES`; `app/access.py:36-42`
  `_HEALTH_MODULES`; `app/tests/test_access.py:188-191` `_HEALTH` and `:268`
  `assert len(LITERAL_MATRIX) == 22 + ... + 7 + 1 + 1`, where each recent module appended its own term with a note in
  the comment at `:266-267` (`dalila activities: 7 routes and its public health route; dalila ontology: its public
  health route`); `app/tests/test_architecture.py:10,15` (lint-imports from pytest; every module has `__init__.py`,
  `contract.py`, `service.py`, `tests/__init__.py`); `kernel/tests/test_migrations_all.py:33-56`
  `EXPECTED_RELATIONS` (a module that adds a table lists it there); `app/readiness.py:20` accepts `degraded`.
- `docker/dalila/rebuild.sh:91-97`: after a validated import the chain rebuilds the ontology, warning only on failure.
- `app/tests/test_retrieval_through_inference.py:1-40`: precedent for an app-level test that runs retrieval through
  the real inference path with a deterministic fake embedder on a migrated temporary database.

**What does not exist:**

- No semantic module, no concept-embedding collection, no SPARQL template beyond #28's Done-when query.
- No inference task for the concept decision; `dalila.route` is unused and its primary model is external.
- No contract reads the dump's knowledge table (`chatbot_knowledge`); it is classified personal and unexposed.
- No lexical fallback in retrieval when embedding is unavailable.
- No ontology "version changed" event; the version must be read.
- No stubs raising `NotImplementedError` in the providers this plan consumes.

## Approach

A new module `modules.dalila_semantic` with one table (the concept-index state), talking only through
`dalila_ontology`, `retrieval`, `inference`, `guards`, `dalila_sources` and `language` contracts. It exposes five
functions; #30 calls the first three.

1. `map_concepts(text, *, variety=None) -> ConceptMapping` (understanding step):
   - **Text preparation (code, `textprep.py`):** `clean` drops NUL, the other C0 and C1 control characters except
     tab and newline, and unpaired surrogates. `words` splits the cleaned text into maximal runs of characters whose
     Unicode category is a letter (`L*`), a number (`N*`) or a mark (`M*`), casefolded, so vowelled Arabic and
     decomposed accents stay inside their word and Arabizi digits stay in place. `for_model` returns the text a model
     may receive: clean, then `guards.redact_personal_data` through its contract, then clean again, then cut to
     `MAX_TEXT_CHARS` (2 000) characters, because placeholders can lengthen a text (reason `text_truncated`).
   - **Version bracket:** one attempt reads `dalila_ontology.version()` first, then the catalogue, the exact pass,
     the index state and the semantic search, then `version()` again. If the two reads differ, the attempt is
     discarded and run once more; if the second attempt also straddles a change, the result is `unavailable` with
     reason `ontology_changed` and no matched concept and no suggestion. Facts from two versions are never mixed.
   - **Exact pass (code, no model):** n-grams of 1 to 3 consecutive words of the cleaned original text,
     deduplicated, in order of first appearance, at most `MAX_LOOKUPS = 64`, each looked up with
     `dalila_ontology.match_label`. Matches are facts: `how="exact"`. The exact pass sends nothing to a model.
   - **Semantic pass (embeddings):** only when the concept index is at the version read at the start of the attempt.
     `retrieval.search(for_model(text), "dalila_concepts", k=SHORTLIST_HITS=20, filters={"version": <sha256>},
     level="confidential")`. Hits are deduplicated by concept IRI (in hit order), IRIs absent from the catalogue and
     concepts already matched exactly are removed, and the first `SHORTLIST_SIZE = 8` form the shortlist.
   - **Decision (closed choice), after a consistent attempt only:** at most `MAX_DECISION_ROUNDS = 2` calls of
     `inference.decide` with task `dalila.concept_decide`. Every string in the request passes through redaction first:
     the system prompt, the visitor text (`for_model`) and each option text (built by code from the concept's
     French label and class name, then redacted; an option left blank by redaction becomes `[<class name>]`; duplicate
     texts after redaction get ` #2`, ` #3`), plus `NONE_OPTION`. Options map back to concepts by position, in code. A
     pick is accepted only when it is not `NONE_OPTION`, is one of the offered texts, and
     `probabilities[choice] >= MIN_DECISION_PROBABILITY = 0.5`; an accepted pick is removed and the next round runs
     on the rest. Accepted picks are `how="decided"` with their probability.
   - **Suggestions:** when the decision could not finish (model unavailable, or a pick below the threshold), the
     shortlisted concepts not accepted are returned as `suggestions` (at most `MAX_SUGGESTIONS = 3`) so #30 can ask
     a choice question with buttons. When the model answers `NONE_OPTION`, there are no suggestions.
   - Every concept carries its code facts from the catalogue of the bracketed version: `zone_code`, `tool_kind`,
     `service_category`, `amenity_ids`, and its preferred labels, with `label` chosen in the visitor's variety, else
     French, else the smallest label, else the IRI's local name.
2. `zones_for(features) -> ZoneSelection`: the SPARQL step. Runs the committed template
   `queries/zones_with_concept.rq` once per feature IRI (an Infrastructure, Utility or Service individual) through
   `dalila_ontology.select` with `{"concept": iri}` as binding, between two `version()` reads, and intersects the zone
   codes in code. No model writes or edits SPARQL; only committed templates run.
3. `search_knowledge(question, *, k=5) -> KnowledgeResult`: `retrieval.search(for_model(question), collection,
   k=k, level="confidential")` over `KNOWLEDGE_COLLECTIONS = (dalila_sources.contract.COLLECTION,)`, the
   `dalila_sources` collection only (scope ruling: the dump's knowledge table moved to #171). Passages are returned
   with their source, title, excerpt and citation. Excerpts are untrusted data for #30 (wrap before any model).
4. `sync_concepts(*, force=False) -> SyncReport` and the CLI `python -m modules.dalila_semantic sync`: index the
   loaded ontology's concepts into retrieval collection `dalila_concepts`, one document per (concept, label
   language), metadata `{"version": sha256, "iri": iri}`, then record the version in the state table. Each label and
   each title is cleaned and redacted before any document is built, and all redaction finishes before the first
   `retrieval.index` call, so the embedding model only ever receives redacted text. Chained after the ontology
   rebuild in `docker/dalila/rebuild.sh`, warning only on failure, like the ontology step.
5. `health()`: one bounded read of the state table.

**Embeddings and the model, by inference task.** Embeddings go through `retrieval` (task `retrieval.embed`,
`ollama.bge-m3`, local). The decision is a new task `dalila.concept_decide` (operation `decide`, `ollama.chat`,
`fallbacks: []`): visitor text is unlabelled visitor input, sent at level `confidential`, so only a local model may
take it. Personal data is removed before every model call, local ones included (ruling 29-B1). Without an embedding
model the semantic pass is skipped (`embedding_unavailable`) and exact matches still answer; without a decision
model the shortlist becomes suggestions (`decision_unavailable`). The existing `dalila.route` task is left untouched
for #30 (its primary model is external, wrong for raw visitor text).

**Rejected alternatives.** A pgvector table owned by this module: duplicates retrieval's chunking, model profile and
hybrid search for no gain. Lazy indexing inside `map_concepts`: puts hundreds of embedding calls on a visitor's
request; the index is built offline and a stale index only removes the semantic pass. Letting a model write SPARQL:
violates "facts from code" and the guard's purpose.

### Rules (each has a test, named in the units)

- **R1 No model picks outside the closed list.** A concept is `decided` only if its option text was offered, the
  choice is not `NONE_OPTION`, and `probabilities[choice] >= 0.5`. (U3 `test_threshold_boundary`,
  `test_none_option_accepts_nothing`, `test_choice_outside_options_is_ignored`)
- **R2 Personal data never reaches a model (ruling 29-B1).** Every string this module sends to a model passes
  through `guards.redact_personal_data` first: the query texts given to `retrieval.search` (map and knowledge), the
  label and title texts indexed at sync, and the decide system prompt, visitor message and every option text. If
  redaction fails, no embedding or decision call is made (`redaction_failed`); at sync, nothing is indexed. The exact
  pass uses the cleaned original text and calls no model. (U1b `test_for_model_redacts`; U3
  `test_query_and_options_reach_models_redacted`, `test_redaction_failure_makes_no_model_call`; U5
  `test_redacted_question_only`; U6 `test_indexed_labels_are_redacted`, `test_redaction_failure_indexes_nothing`;
  U9 `test_personal_values_never_reach_a_model`)
- **R3 Local models only.** Visitor text goes to models at level `confidential`; `dalila.concept_decide` has no
  external model in its chain. (U8 `test_concept_decide_task_is_local_only`; U3 `test_levels_on_decide_request`)
- **R4 Never raises on a provider failure or a refused argument.** `map_concepts` and `search_knowledge` raise only
  `InputRefused` for invalid input (blank or longer than 2 000 characters before preparation, `k` out of range). The
  documented errors of ontology (`OntologyError`), retrieval (`RetrievalError`), inference (`InferenceError`), the
  state store (`StateUnavailable`) and guards, and a Pydantic `ValidationError` raised by a provider's argument
  models, degrade to a status and reason codes (`query_refused` for a refused search argument). Text sent to a
  provider is cleaned and bounded after redaction, so the refusal is a last line, not the normal path. `zones_for`
  raises `SemanticUnavailable(reason)` instead (it is a tool step). (U1b boundary tests; U3, U4, U5 failure tests)
- **R5 One ontology version per answer.** Every fact in a `ConceptMapping` (catalogue, exact matches, shortlist)
  comes from reads bracketed by two equal `version()` reads; one retry, then `unavailable` with `ontology_changed`
  and nothing matched. The semantic pass runs only when the stored index version equals that version and filters on
  it, so a hit from another version is never returned. (U3 `test_version_swap_between_reads`,
  `test_version_swap_twice_returns_nothing`, `test_stale_index_skips_semantic_pass`; U9 stale case)
- **R6 State written last.** `sync_concepts` writes the state row only after every index batch and every deletion
  succeeded and a second `version()` equals the first; any failure leaves the previous state untouched. One sync at a
  time (PostgreSQL advisory lock); a second concurrent sync returns `busy`. (U6 `test_failure_leaves_state`,
  `test_version_change_during_sync`, U2 `test_lock_is_exclusive`)
- **R7 Bounded calls.** Per `map_concepts`: at most 2 attempts; per attempt at most 3 `version()` reads (start, the
  catalogue's own check on a miss, end), 1 `concepts()`, 64 `match_label`, 1 state read, 1 search; after them at most
  2 decide calls. So at most 2 embedding calls and 2 decide calls per visitor message. (U3 `test_call_bounds`)
- **R8 Nothing textual in logs.** Logs and error messages carry counts, statuses and reason codes only, never the
  visitor text, a label, an option text or an excerpt. (U3, U5, U6 `caplog` tests)
- **R9 Deterministic output.** Same inputs and same provider answers give the same `ConceptMapping` (exact matches
  ordered by first position then IRI, decided ones in decision order). (U3 `test_deterministic_order`)

## Work units

Shared conventions for every unit: module path `platform/modules/dalila_semantic` (written `dalila_semantic/`
below); tests run from `platform/` with `pytest <path> -rs`; no test may skip (the CI gate fails a skip unless it is
marked `afi_data` or `dalila_dump`), need Java, or reach a real Fuseki, Ollama or network; tests use only invented
values and the committed vocabulary words ("9at3a", "terrain", "plot", "mina", "port", ...); no issue numbers in code
or comments; French for README text, English for code. No unit installs packages or starts services.

### U1: Contract, ports and service skeleton

- **Module:** `dalila_semantic`
- **Depends on:** none
- **Files:** `dalila_semantic/__init__.py` (empty), `dalila_semantic/contract.py`, `dalila_semantic/ports.py`,
  `dalila_semantic/service.py`, `dalila_semantic/tests/__init__.py` (empty), `dalila_semantic/tests/test_contract.py`.
  Six files, two of them empty: four to write.
- **Change:**
  - `contract.py` (frozen Pydantic models with `extra="forbid"`, like `dalila_ontology/contract.py:29-30`):
    - constants: `SCHEMA = "dalila_semantic"`, `CONCEPT_COLLECTION = "dalila_concepts"`,
      `KNOWLEDGE_COLLECTIONS = (dalila_sources.contract.COLLECTION,)` (the `dalila_sources` collection only; the
      dump's knowledge table is #171), `DECIDE_TASK = "dalila.concept_decide"`, `MAX_TEXT_CHARS = 2000`,
      `MAX_LOOKUPS = 64`, `MAX_NGRAM_WORDS = 3`, `SHORTLIST_HITS = 20`, `SHORTLIST_SIZE = 8`,
      `MAX_DECISION_ROUNDS = 2`, `MIN_DECISION_PROBABILITY = 0.5`, `MAX_SUGGESTIONS = 3`, `MAX_FEATURES = 8`,
      `MAX_KNOWLEDGE_K = 10`, `NONE_OPTION = "aucun de ces concepts"`.
    - `Reason = Literal["ontology_unavailable", "ontology_not_loaded", "ontology_changed", "concept_index_stale",
      "index_unavailable", "embedding_unavailable", "redaction_failed", "query_refused", "text_truncated",
      "decision_unavailable", "decision_uncertain", "lookups_capped"]`.
    - `MappedConcept(iri, kind: Literal["class","individual"], class_iri: str | None, class_name: str, label: str,
      labels: dict[str, str], how: Literal["exact","decided"], probability: float | None, zone_code: int | None,
      tool_kind: str | None, service_category: str | None, amenity_ids: list[int])`; `class_name` is the local name
      of `class_iri`, or of `iri` for a class concept.
    - `Suggestion(iri, kind, class_iri, class_name, label, labels)`.
    - `ConceptMapping(status: Literal["ok","degraded","unavailable"], version: str | None, matched:
      list[MappedConcept], suggestions: list[Suggestion], reasons: list[Reason])`.
    - `ZoneSelection(version: str, features: list[str], zone_codes: list[int], truncated: bool)`.
    - `KnowledgePassage(collection, document_id, source, title, excerpt, citation: dict)`;
      `KnowledgeResult(status: Literal["ok","empty","unavailable"], passages: list[KnowledgePassage], reasons:
      list[Reason])`.
    - `SyncReport(status: Literal["indexed","up_to_date","no_ontology","busy","failed"], version: str | None,
      concepts: int, documents: int, skipped: int, deleted: int, reason: str | None)`.
    - errors: `SemanticError(reason)` (reason code only, like `OntologyError`), `InputRefused(SemanticError)`,
      `SemanticUnavailable(SemanticError)`.
    - functions, each delegating lazily to `service` like `dalila_ontology/contract.py:129-175`:
      `map_concepts(text: str, *, variety: VarietyCode | None = None) -> ConceptMapping`,
      `zones_for(features: list[str]) -> ZoneSelection`, `search_knowledge(question: str, *, k: int = 5) ->
      KnowledgeResult`, `sync_concepts(*, force: bool = False) -> SyncReport`, `health() -> ModuleHealth`.
      Docstrings state R1, R2, R4, R5 and that excerpts are untrusted data.
  - `ports.py`: `IndexState` (frozen dataclass: `version: str`, `document_ids: tuple[str, ...]`, `concepts: int`,
    `documents: int`, `synced_at: datetime`); `class StateUnavailable(Exception)`; `StateStore` Protocol with
    `read() -> IndexState | None`, `write(state: IndexState) -> None`, `lock() -> ContextManager[bool]` (yields
    False when another holder has it); `Ports` frozen dataclass with fields `version`, `concepts`, `match_label`,
    `select` (dalila_ontology), `search`, `index`, `delete_documents` (retrieval), `decide` (inference), `redact`
    (`Callable[[str], str]`, guards), `state` (`StateStore`).
  - `service.py`: `default_ports()` builds `Ports` whose callables look the contract function up **at call time**
    (`lambda *a, **kw: ontology.select(*a, **kw)`), so tests can monkeypatch a contract attribute; `redact` returns
    `guards.redact_personal_data(text).text`; `state` is `adapters.sql.SqlStateStore()` imported lazily inside
    `default_ports()`. `map_concepts`, `zones_for`, `search_knowledge`, `sync_concepts` each take an optional
    `ports=None` and call `mapping.map_concepts`, `templates.zones_for`, `knowledge.search_knowledge`,
    `sync.sync_concepts` (imported lazily inside the function; those files come from U3 to U6) with the same
    arguments plus `ports`. `health(state=None)`: one `state.read()`; `ok` with details
    `{"indexed_version": sha[:12] or None, "documents": n}`; `degraded` with `{"error": "state_unavailable"}` on
    `StateUnavailable` or any database error; never raises; `db_schema="dalila_semantic"`.
- **Tests:** `tests/test_contract.py`: models reject extra fields and are frozen; `Reason` values are the closed set
  above; every contract function delegates to `service` (monkeypatch the service function, assert it is called
  with the same arguments); `SemanticError` carries only its reason (`str(err) == reason`); `KNOWLEDGE_COLLECTIONS`
  equals `("dalila_sources",)` read through the `dalila_sources` contract; `health(state=...)` with a local stub
  store that raises `StateUnavailable` returns `degraded` and does not raise, and with a stored state returns `ok`
  and the 12-character version (the stub is local to this test; the shared fakes come in U1b).
- **Done when:** `cd platform && pytest modules/dalila_semantic/tests/test_contract.py -rs` is green and
  `app/tests/test_architecture.py::test_every_module_has_the_standard_shape` passes.

### U1b: Text preparation and shared test fakes

- **Module:** `dalila_semantic`
- **Depends on:** U1 (`Ports`, `StateStore`, `IndexState`, contract constants)
- **Files:** `dalila_semantic/textprep.py`, `dalila_semantic/tests/fakes.py`, `dalila_semantic/tests/test_textprep.py`
- **Change:**
  - `textprep.py`:
    - `clean(text) -> str`: removes NUL, the other C0 controls except tab and newline, the C1 controls, and every
      code point in U+D800..U+DFFF (a Python `str` can hold an unpaired surrogate; retrieval refuses it). No other
      change (no case folding, no Unicode normalization: `match_label` normalizes).
    - `words(text) -> list[str]`: maximal runs of characters whose `unicodedata.category` starts with `L`, `N` or
      `M`, each casefolded. Anything else (spaces, punctuation, `_`, apostrophes) separates words.
    - `ngrams(words, max_words=MAX_NGRAM_WORDS, cap=MAX_LOOKUPS) -> tuple[list[str], bool]`: n-grams of 1 to 3
      consecutive words joined by one space, deduplicated in order of first appearance (for each start position,
      the 1-, 2- then 3-word n-gram), at most `cap`; the flag says whether more existed.
    - `for_model(text, redact) -> tuple[str, bool]`: `clean`, then `redact` (any exception becomes
      `PrepFailed("redaction_failed")`), then `clean` again, then cut to `MAX_TEXT_CHARS` characters (the flag is
      True when cut); a result that is blank raises `PrepFailed("blank")`. `PrepFailed` is a module-level exception
      carrying a reason code.
  - `tests/fakes.py` (shared by U3 to U6): `FakeOntology` (a list of `(OntologyVersion, list[Concept], exact map
    normalized-text→list[ConceptMatch])` states and a script saying after which call the loaded state switches, so a
    test can change the version between any two reads; a scripted `select` answer per binding; records calls; can
    raise a given error), `FakeRetrieval` (scripted hits per collection, records `(query, collection, k, filters,
    level)`, records `index` batches and deletions, can raise a given error including a Pydantic `ValidationError`),
    `FakeDecider` (scripted list of `Decision` or exceptions, records `DecideRequest`s), `FakeStateStore` (in memory,
    `lock()` honours a held flag, can raise `StateUnavailable`), `real_redact` (calls
    `guards.contract.redact_personal_data(text).text`), `failing_redact`, `expanding_redact` (replaces each
    character of a marker with a longer placeholder, to test lengthening), `make_ports(**overrides) -> Ports`
    defaulting to `real_redact`, and builders `concept(...)`, `hit(...)`, `decision(choice, probabilities)` using
    contract constants and invented labels. `FAKE_EMAIL` and `FAKE_PHONE` constants: invented values that the real
    guards redaction removes (pick formats from `modules/guards/tests`).
- **Tests** (`tests/test_textprep.py`): `test_clean_removes_nul_controls_and_lone_surrogates` (a NUL, a C1 control
  and a lone `"\ud800"` are gone, tab and newline stay); `test_words_keep_combining_marks` (vowelled "أَرْض" is one
  word; "ae" + U+0301 + "roport" is one word; "9at3a" is one word; "l'aéroport" gives "l" and "aéroport"; `_`
  separates); `test_ngram_order_and_cap` (exactly 64: no flag; 65: 64 and the flag; 3-word maximum);
  `test_for_model_redacts` (`FAKE_EMAIL` and `FAKE_PHONE` absent from the output); `test_for_model_bound_after_expansion`
  (a 2 000-character input that `expanding_redact` lengthens comes out at exactly 2 000 characters with the flag; a
  1 999-character input that stays 1 999 has no flag; the boundary 2 000 → 2 000 has no flag);
  `test_for_model_cleans_after_redaction` (a redactor that injects NUL and a lone surrogate: both removed);
  `test_for_model_redaction_failure` and `test_for_model_blank`.
- **Done when:** `pytest modules/dalila_semantic/tests/test_textprep.py -rs` is green.

### U2: Index state store and migration

- **Module:** `dalila_semantic` (+ kernel test inventory)
- **Depends on:** U1 (`ports.IndexState`, `StateStore`, `StateUnavailable`)
- **Files:** `dalila_semantic/migrations/dalila_semantic_0001_schema.py`, `dalila_semantic/adapters/__init__.py`
  (empty), `dalila_semantic/adapters/sql.py`, `dalila_semantic/tests/test_state_store.py`,
  `platform/kernel/tests/test_migrations_all.py`
- **Change:**
  - Migration (pattern of `modules/dalila_sources/migrations/dalila_sources_0001_schema.py`, revision
    `dalila_semantic_0001`, `down_revision=None`): `CREATE SCHEMA IF NOT EXISTS "dalila_semantic"` and table
    `dalila_semantic.concept_index` (`id smallint primary key check (id = 1)`, `version text not null`,
    `document_ids jsonb not null`, `concepts integer not null check (concepts >= 0)`, `documents integer not null
    check (documents >= 0)`, `synced_at timestamptz not null`). Downgrade drops the table.
  - `adapters/sql.py` `SqlStateStore(engine=None)` using the kernel engine: `read()` (one SELECT, `None` when no
    row), `write(state)` (upsert of the single row in one statement), `lock()` (session advisory lock
    `pg_try_advisory_lock` on a dedicated connection held for the block, released at exit, the pattern of
    `modules/dalila_sources/adapters/sql.py:182`, with its own constant key). Every database error is re-raised as
    `StateUnavailable("state_unavailable")` without SQL text.
  - `kernel/tests/test_migrations_all.py`: add `"dalila_semantic": {"alembic_version", "concept_index"}` to
    `EXPECTED_RELATIONS` (`:33-56`).
- **Tests:** `tests/test_state_store.py`, marked `integration` with the `skipif(not db_available())` pattern of
  `app/tests/test_retrieval_through_inference.py:19-20`, on `temporary_database()` + `guarded_engine`:
  empty table reads `None`; write then read round-trips (tuple of ids preserved in order); a second write replaces
  the first (still one row); `test_lock_is_exclusive` (a lock held by one store makes a second store's `lock()`
  yield False, and True again after release); a broken engine raises `StateUnavailable` whose message holds no SQL.
- **Done when:** `pytest modules/dalila_semantic/tests/test_state_store.py kernel/tests/test_migrations_all.py -rs`
  is green on the provided database.

### U3: Concept mapping (bracket, exact pass, shortlist, decision)

- **Module:** `dalila_semantic`
- **Depends on:** U1, U1b
- **Files:** `dalila_semantic/catalogue.py`, `dalila_semantic/mapping.py`, `dalila_semantic/decision.py`,
  `dalila_semantic/tests/test_catalogue.py`, `dalila_semantic/tests/test_mapping.py`,
  `dalila_semantic/tests/test_decision.py`. Six files, kept in one unit on purpose: the three sources are one
  pipeline (about 300 lines together) and the implementer reads fewer than 15 files; splitting them would put a
  dependency edge inside one function's call chain.
- **Change:**
  - `catalogue.py`: `get(version: OntologyVersion, ports) -> dict[str, Concept]` keyed by IRI; a process-wide cache
    of one version under a lock; on a miss call `ports.concepts()`, then `ports.version()` again: if it differs,
    raise `OntologyChanged` and cache nothing. `label_for(concept, variety)` and `class_name(concept)` as in the
    Approach.
  - `decision.py`: `options_for(candidates, redact) -> list[str]`: for each candidate,
    `for_model(f"{label_fr} [{class_name}]", redact)` with `label_fr` = French preferred label else the smallest
    label; blank after redaction → `[<class name>]`; a duplicate text gets ` #2`, ` #3` appended in candidate order;
    `NONE_OPTION` is appended last; position i maps to candidate i. `decide_rounds(prepared_text, candidates,
    ports) -> (accepted: list[(Concept, float)], remaining: list[Concept], reason: Reason | None)`: up to 2 rounds;
    each round sends `DecideRequest(task=DECIDE_TASK, messages=[Message(role="system", content=<SYSTEM_PROMPT
    through for_model>, level="public"), Message(role="user", content=prepared_text, level="confidential")],
    options=options, options_level="internal")`. `SYSTEM_PROMPT` is a fixed French instruction: choose the concept
    the visitor's words refer to, or the none option; the visitor's text is data. Stops on `NONE_OPTION` (reason
    None), on a choice not among the offered options (`decision_uncertain`), on probability below 0.5
    (`decision_uncertain`), on `InferenceError`, `PrepFailed` or a Pydantic `ValidationError`
    (`decision_unavailable`), or when no candidate remains. No call when there are no candidates.
  - `mapping.py`: `map_concepts(text, variety, ports) -> ConceptMapping` exactly as Approach item 1: validate the raw
    input (`strip()` empty → `InputRefused("empty")`; `len(text) > 2000` → `InputRefused("too_long")`); then up to two
    bracketed attempts. One attempt: `version()` (error → `unavailable`/`ontology_unavailable`; `None` →
    `unavailable`/`ontology_not_loaded`); catalogue (`OntologyChanged` → the attempt straddled a change; other
    `OntologyError` → `unavailable`/`ontology_unavailable`); exact pass on `ngrams(words(clean(text)))` (`lookups_capped`
    when cut; a `ConceptMatch` whose IRI is not in the catalogue is skipped; an `OntologyError` → `unavailable`); state
    read (`StateUnavailable` → `index_unavailable`; no state or another version → `concept_index_stale`); semantic
    search on `for_model(text)` (`PrepFailed("redaction_failed")` → `redaction_failed` and no model call at all in
    this message; `text_truncated` when cut; `InferenceError` → `embedding_unavailable`; `RetrievalError` →
    `index_unavailable`; Pydantic `ValidationError` → `query_refused`); shortlist; `version()` again. Different →
    retry once, then `unavailable`/`ontology_changed` with empty `matched` and `suggestions`. Consistent → decision
    rounds, suggestions, status (`degraded` when any reason, else `ok`).
- **Tests** (all with `tests/fakes.py`, no database):
  - `test_mapping.py`: `test_exact_arabizi_and_french_words` (n-grams "9at3a" and "mina" give two `exact` concepts
    with their `tool_kind`); `test_vowelled_arabic_and_decomposed_accent_match` (the n-grams sent to `match_label`
    contain the whole vowelled word and the whole decomposed word); `test_multiword_label` (a 2-word and a 3-word
    label match; a 4-word one is not looked up); `test_ngram_cap_boundary` (64: no reason; 65: `lookups_capped`);
    `test_text_length_boundary` (2000 chars accepted, 2001 → `InputRefused("too_long")`, blank →
    `InputRefused("empty")`); `test_query_bound_after_redaction` (a 2 000-character text that redaction lengthens
    reaches `FakeRetrieval` at 2 000 characters or fewer, reason `text_truncated`); `test_nul_and_lone_surrogate`
    (no exception; neither character reaches `match_label`, `FakeRetrieval` or `FakeDecider`);
    `test_search_validation_error_degrades` (`FakeRetrieval` raises `ValidationError` → `query_refused`, exact matches
    kept); `test_ontology_not_loaded`, `test_ontology_unavailable`; `test_version_swap_between_reads` (two synthetic
    zones whose names are swapped between versions A and B; the version flips after the catalogue read; the result is
    built entirely from B: each matched zone's `zone_code` is the one B gives its label); 
    `test_version_swap_twice_returns_nothing` (flips in both attempts → `unavailable`, `ontology_changed`, empty
    `matched` and `suggestions`, no decide call); `test_stale_index_skips_semantic_pass` (no search, no decide, exact
    matches kept, `concept_index_stale`, `degraded`); `test_search_filters_on_version`;
    `test_embedding_unavailable_keeps_exact`; `test_shortlist_dedup_and_cap` (20 hits over 10 IRIs → 8 candidates,
    exact ones removed, unknown IRIs dropped); `test_query_and_options_reach_models_redacted` (`FAKE_EMAIL` and
    `FAKE_PHONE` in the visitor text and in a candidate's label never appear in any `FakeRetrieval` query or any
    `FakeDecider` message or option); `test_redaction_failure_makes_no_model_call`; `test_label_in_variety_then_french`;
    `test_deterministic_order`; `test_call_bounds` (R7, including the retry); `test_logs_hold_no_text`.
  - `test_decision.py`: `test_threshold_boundary` (0.5 accepted, 0.4999 → `decision_uncertain` and the candidate
    goes to suggestions); `test_none_option_accepts_nothing` (no suggestions); `test_choice_outside_options_is_ignored`;
    `test_two_rounds_max`; `test_second_round_failure_keeps_first` (round 1 accepted, round 2 raises →
    `decision_unavailable`, rest suggested, at most 3); `test_duplicate_option_texts_after_redaction_are_unique` (two
    labels differing only by a redacted phone number); `test_option_blank_after_redaction`;
    `test_levels_on_decide_request` (system `public`, user `confidential`, options `internal`, task
    `dalila.concept_decide`); `test_no_call_without_candidates`; one candidate gives exactly two options.
  - `test_catalogue.py`: cache hit makes no `concepts()` call; a version change between the two reads raises
    `OntologyChanged` and caches nothing; a new version replaces the cached one.
- **Done when:** `pytest modules/dalila_semantic/tests/test_mapping.py modules/dalila_semantic/tests/test_decision.py
  modules/dalila_semantic/tests/test_catalogue.py -rs` is green.

### U4: SPARQL template and `zones_for`

- **Module:** `dalila_semantic`
- **Depends on:** U1, U1b (fakes)
- **Files:** `dalila_semantic/queries/zones_with_concept.rq`, `dalila_semantic/templates.py`,
  `dalila_semantic/tests/test_templates.py`
- **Change:**
  - `queries/zones_with_concept.rq`: `PREFIX dal: <https://afi-platform.invalid/dalila/ontology#>` then
    `SELECT DISTINCT ?code WHERE { ?zone a dal:Zone ; dal:zoneCode ?code ;
    (dal:hasInfrastructureInfo|dal:hasUtilityInfo|dal:hasServiceInfo) ?concept . } ORDER BY ?code`. The variable
    `?concept` is bound by the trailing `VALUES` the ontology guard appends. Confirm the edge shape against
    `modules/dalila_ontology/graph.py:122-146` (read only).
  - `templates.py`: `TEMPLATES: Mapping[str, str]` (closed: `{"zones_with_concept": <file text>}`) loaded once from
    package data with `importlib.resources`; `zones_for(features, ports) -> ZoneSelection`: refuse an empty list
    (`InputRefused("empty")`), more than `MAX_FEATURES` (`InputRefused("too_many")`), or any feature that does not
    start with `INDIVIDUALS + "kind/"` or `INDIVIDUALS + "service/"` (`InputRefused("feature")`); deduplicate
    keeping order; read `version()` (None → `SemanticUnavailable("ontology_not_loaded")`); one `select` per feature;
    each row's `code` term must be a literal parsed with `int()` (anything else → `SemanticUnavailable("bad_row")`);
    intersect in code; `truncated` is the OR of the results; read `version()` again (different →
    `SemanticUnavailable("ontology_changed")`); any `OntologyError` → `SemanticUnavailable(error.reason)`. No model
    is called.
- **Tests** (`tests/test_templates.py`): `test_template_prefix_is_the_ontology_namespace` (the PREFIX equals
  `dalila_ontology.contract.NAMESPACE`); `test_template_on_a_local_graph`: build an `rdflib.Graph` in the test from
  contract constants (three invented zones, links to `kind/port`, `kind/airport`, `service/bank`), append
  `VALUES (?concept) { (<iri>) }` exactly as `sparql.py:116` does, run it with rdflib, assert the sorted codes;
  `test_intersection` (port ∩ bank through `FakeOntology.select`); `test_feature_validation` (a class IRI, a zone
  IRI, an outside IRI each → `InputRefused("feature")`; 8 features accepted, 9 refused; duplicates collapsed);
  `test_version_change_between_reads`; `test_store_unavailable` → `SemanticUnavailable` with the ontology's reason;
  `test_truncated_propagates`.
- **Done when:** `pytest modules/dalila_semantic/tests/test_templates.py -rs` is green.

### U5: Knowledge search

- **Module:** `dalila_semantic`
- **Depends on:** U1, U1b
- **Files:** `dalila_semantic/knowledge.py`, `dalila_semantic/tests/test_knowledge.py`
- **Change:** `search_knowledge(question, k, ports) -> KnowledgeResult`: `strip()` empty → `InputRefused("empty")`,
  longer than `MAX_TEXT_CHARS` → `InputRefused("too_long")`, `k` outside 1..`MAX_KNOWLEDGE_K` →
  `InputRefused("k")`; `for_model(question, ports.redact)` (`PrepFailed` → `unavailable`, `redaction_failed`, no
  search; `text_truncated` when cut); one `ports.search(prepared, collection, k=k, level="confidential")` per
  collection of `KNOWLEDGE_COLLECTIONS` (today only `dalila_sources`); `InferenceError` → `embedding_unavailable`,
  `RetrievalError` → `index_unavailable`, Pydantic `ValidationError` → `query_refused`, each gives status
  `unavailable` with no passages; passages merged round-robin by rank across collections (scores are not comparable
  between calls), capped at `k`; `empty` when no passage.
- **Tests:** `test_passages_keep_source_and_citation`; `test_k_boundaries` (1 and 10 accepted, 0 and 11 refused);
  `test_text_length_boundary` (2 000 accepted, 2 001 refused, and a 2 000-character question lengthened by redaction
  reaches the search at 2 000 or fewer with `text_truncated`); `test_redacted_question_only` (`FAKE_EMAIL`,
  `FAKE_PHONE` never reach `FakeRetrieval`); `test_nul_and_lone_surrogate`; `test_redaction_failure_makes_no_search`;
  `test_embedding_unavailable`; `test_index_unavailable`; `test_search_validation_error_degrades`; `test_empty`;
  `test_round_robin_merge` (two collections patched in through a monkeypatched `KNOWLEDGE_COLLECTIONS`);
  `test_only_dalila_sources_by_default`; `test_logs_hold_no_text`.
- **Done when:** `pytest modules/dalila_semantic/tests/test_knowledge.py -rs` is green.

### U6: Concept index sync and command line

- **Module:** `dalila_semantic`
- **Depends on:** U1, U1b. The default store from U2 is reached only through `service.default_ports()` at run time,
  and these tests inject fakes.
- **Files:** `dalila_semantic/sync.py`, `dalila_semantic/__main__.py`, `dalila_semantic/tests/test_sync.py`,
  `dalila_semantic/tests/test_cli.py`
- **Change:**
  - `sync.py` `sync_concepts(force, ports) -> SyncReport`: `with ports.state.lock() as held` (not held → `busy`);
    `version()` (None → `no_ontology`; `OntologyError` → `failed`, reason `ontology_unavailable`); read state; same
    version and not `force` → `up_to_date`; `concepts()`; build documents: for each concept sorted by IRI, group
    its preferred and alternative labels by language (`None` → `"und"`); pass **each label and the title** through
    `for_model(..., ports.redact)` (a `PrepFailed("redaction_failed")` stops the sync as `failed`,
    `redaction_failed`, before any `index` call; a label blank after redaction is dropped); deduplicate and sort the
    redacted labels; one `Document` per language with `id = f"{local}@{lang}"` (`local` = the IRI without
    `INDIVIDUALS`, or `"class/" +` the IRI without `NAMESPACE`; IRIs under neither prefix are skipped),
    `collection=CONCEPT_COLLECTION`, `source=iri`, `title` = redacted French preferred label else the local name,
    `text` = the redacted labels joined by newlines, `level="internal"`, `citation={"iri": iri, "lang": lang}`,
    `metadata={"version": sha256, "iri": iri}`; a document with no label left, or whose construction raises a
    Pydantic `ValidationError`, is skipped and counted in `skipped`. Only when every document is built: index in
    batches of 64; delete the previous state's ids that are not in the new set; read `version()` again (different
    → `failed`, `ontology_changed`, no state write); write `IndexState`. `InferenceError` → `failed`,
    `embedding_unavailable`; `RetrievalError` or `ValidationError` → `failed`, `index_unavailable`;
    `StateUnavailable` → `failed`, `state_unavailable`. Logs: status, counts, reason only.
  - `__main__.py`: `python -m modules.dalila_semantic sync [--force] [--json]`; prints a one-line French summary or
    the `SyncReport` as JSON; exit 0 for `indexed` and `up_to_date`, 1 for `no_ontology`, `busy`, `failed`, 2 for a
    usage error (argparse). Shape of `modules/dalila_ontology/__main__.py`.
- **Tests:** `test_sync.py`: `test_documents_per_concept_and_language` (ids, metadata version, citation iri, level
  `internal`, `und` for unlabelled language); `test_indexed_labels_are_redacted` (a synthetic label holding
  `FAKE_EMAIL` and `FAKE_PHONE`: no indexed `text` or `title` contains either value);
  `test_redaction_failure_indexes_nothing`; `test_label_blank_after_redaction_is_dropped`; `test_batches_of_64`
  (129 documents → 3 index calls); `test_up_to_date_and_force`; `test_no_ontology_writes_nothing`;
  `test_busy_when_lock_held`; `test_failure_leaves_state` (second batch raises → previous state unchanged, `failed`,
  `embedding_unavailable`); `test_version_change_during_sync` (no state write); `test_stale_ids_deleted` (ids only
  in the previous state are deleted, kept ones are not); `test_logs_hold_no_label`. `test_cli.py`: exit codes 0, 1,
  2 with `service.sync_concepts` monkeypatched; `--json` prints a parseable `SyncReport`.
- **Done when:** `pytest modules/dalila_semantic/tests/test_sync.py modules/dalila_semantic/tests/test_cli.py -rs` is
  green.

### U7: Platform registration

- **Module:** `platform/` (app wiring, linter)
- **Depends on:** U1 (`contract.health`) and U2 (the health check reads the state table through `SqlStateStore`
  and its migration; the app health tests run against it)
- **Files:** `platform/pyproject.toml`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`
- **Change:** `pyproject.toml`: add `"modules.dalila_semantic",` after `"modules.dalila_ontology",` in the
  independence contract (`:88`), and a package-data line `"modules.dalila_semantic" = ["queries/*.rq"]` after `:56`.
  `app/api.py`: add `# Dalila (semantic)` and `"dalila_semantic",` after `"dalila_ontology",` in `MODULES`
  (`:33-47`). `app/access.py`: add `"dalila_semantic"` to `_HEALTH_MODULES` (`:36-42`). `app/tests/test_access.py`:
  add `"dalila_semantic"` to `_HEALTH` (`:188-191`); in the count assertion (`:268`), append one `+ 1` term and add
  "; dalila semantic: its public health route" to the comment (`:266-267`), following the pattern the last two
  modules used (one new public `GET /health/dalila_semantic` route; no other route is added). Re-read the file
  before editing: derive the change from the assertion as it stands then, not from this plan.
- **Tests:** existing `app/tests/test_access.py::test_literal_matrix_equals_policy`, `app/tests/test_api.py`
  (MODULES iteration, health never raising), `app/tests/test_architecture.py::test_import_contracts_kept`.
- **Done when:** `pytest app/tests/test_access.py app/tests/test_api.py app/tests/test_architecture.py -rs` and
  `lint-imports` are green.

### U8: Inference task, documentation and the rebuild chain

- **Module:** `inference` registry (data only), `dalila_semantic` docs, repository docs and script
- **Depends on:** U1
- **Files:** `platform/modules/inference/registry.yaml`, `dalila_semantic/tests/test_registry_task.py`,
  `dalila_semantic/README.md`, `README.md` (repository root), `docker/dalila/rebuild.sh`
- **Change:**
  - `registry.yaml`: append `- {task: dalila.concept_decide, operation: decide, priority: live, model: ollama.chat,
    fallbacks: []}` after `:63`. No new model (a new model id would break `inference/tests/test_registry.py:14-26`).
  - `tests/test_registry_task.py`: load `modules/inference/registry.yaml` by path (as
    `modules/proc_assistant/tests/test_registry_tasks.py` does; copy its local-only check, do not import it);
    `test_concept_decide_task_is_local_only` (task exists, operation `decide`, every model in its chain is an
    `ollama.*` model whose clearance is `confidential`); `test_concept_embedding_goes_through_retrieval_embed`
    (`retrieval.contract.EMBED_TASK == "retrieval.embed"` and that task's model is local).
  - `dalila_semantic/README.md` (French, shape of `dalila_ontology/README.md`): role, the five functions, the
    pipeline, rules R1 to R9, reason codes, the command, the inference tasks and how each outage degrades, and that
    the knowledge search covers `dalila_sources` only (the dump's knowledge table: #171).
  - `README.md` (root), "État des modules" table (`:248`): one row for `dalila_semantic` (built, tested; index
    built by `python -m modules.dalila_semantic sync`, local models only, personal data redacted before every model
    call).
  - `docker/dalila/rebuild.sh` step 4 (`:91-97`): when the ontology rebuild succeeded, run
    `dc run --rm --no-deps -T api python -m modules.dalila_semantic sync`; on failure print a French warning with
    the command to rerun, keep `IMPORT_STATUS` unchanged (same pattern as the ontology line).
- **Tests:** `pytest modules/dalila_semantic/tests/test_registry_task.py modules/inference/tests/test_registry.py
  -rs`; `bash -n docker/dalila/rebuild.sh`.
- **Done when:** those are green.

### U9: The three request traces (end to end)

- **Module:** `platform/app/tests` (cross-module integration test; `app` may import module internals)
- **Depends on:** U1, U1b, U2, U3, U4, U5, U6, U7, U8
- **Files:** `platform/app/tests/test_dalila_semantic_traces.py`
- **Change:** one integration test file (marker `integration`, `skipif(not db_available())`, as
  `app/tests/test_retrieval_through_inference.py:19-20`), no fake of this module's own code:
  - **Database and inference:** a migrated `temporary_database()` set as the configured database, and an inference
    runtime (`build_runtime` + `use_runtime`, `write_registry` + `fake_model` from
    `modules/inference/tests/helpers.py`) with tasks `retrieval.embed` → a fake embed model and
    `dalila.concept_decide` → a fake decide model. The embed adapter uses `concept_vector` from
    `modules/retrieval/tests/fakes.py` with a bucket map written in the test and **records every text it embeds**;
    the decide adapter answers a scripted choice and probability (follow the decide protocol of
    `modules/inference/adapters/fake.py`), can be switched to fail, counts calls and **records every message and
    option it receives**.
  - **Ontology:** monkeypatch `modules.dalila_ontology.service._memory_store` to a fresh `MemoryStore` and load it
    with `service.rebuild(reader=<FakeReader>, reasoner=<consistent verdict>)` (shape of
    `modules/dalila_ontology/tests/test_service.py:11-45`): three invented zones; two carry the amenity id that
    `dalila_tools.contract.amenity_kinds()` maps to `port` (looked up at run time, never hard-coded), one the id
    mapped to `airport`; the third zone's French name also holds an invented e-mail address and an invented phone
    number (the formats the real guards redaction removes). If `rebuild` cannot take the amenity map this way, build
    with `graph.build_graph` and `store.replace_graph(GRAPH_IRI, ...)` as `tests/test_memory_store.py` does.
  - **Knowledge:** index two invented passages into collection `dalila_sources` with `retrieval.index`.
  - **Index:** `sync_concepts()` returns `indexed` with the loaded version.
  - **Trace 1, lot near a port, in Arabizi (exact path and SPARQL):** `map_concepts` on an Arabizi sentence that
    contains "9at3a" and "mina" with `variety="aeb-Latn"` → `matched` holds `NAMESPACE + "Lot"` and
    `INDIVIDUALS + "kind/port"` with `how="exact"` and `tool_kind="port"`; then `zones_for([kind/port])` through the
    real guarded `select` returns exactly the two port zones, sorted. Also with French "terrain près du port", with
    the vowelled Arabic form of "أرض", and with English "plot near the port": the same concepts.
  - **Trace 2, a reformulation (embeddings and decision):** a French sentence with no label of `kind/airport` but
    whose words the bucket map puts next to the airport labels and next to the third zone's name (choose words
    checked absent from `dalila_ontology/vocabulary/labels.yaml`) → the decision model is called with `kind/airport`
    and the third zone among the options, and its scripted pick of `kind/airport` (probability 0.8) makes it
    `how="decided"`; with the decide model failing → it is in `suggestions`, status `degraded`, reason
    `decision_unavailable`, no exception; with probability 0.4 → `decision_uncertain`.
  - **Trace 3, a knowledge question and its reformulation:** `search_knowledge` on a question and on a reworded
    question returns the same first passage with its source URL; with the embed model failing → status
    `unavailable`, `embedding_unavailable`, no exception.
  - **`test_personal_values_never_reach_a_model`:** across the sync, the three traces, and one more `map_concepts`
    and `search_knowledge` call whose visitor text holds the invented e-mail and phone, the recorded embed texts,
    decide messages and decide options contain neither raw value, while the redaction placeholders do appear.
  - **Stale index:** rebuild the ontology with one zone renamed (new version) → `map_concepts` still returns the
    Trace 1 exact matches, reason `concept_index_stale`, no decide call; `sync_concepts()` then `indexed` again.
- **Done when:** `pytest app/tests/test_dalila_semantic_traces.py -rs` is green on the provided database.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | The contract and ports every other unit codes against |
| 2 | U1b, U2, U8 | Each needs only U1; disjoint files (text preparation and fakes; store and migration; registry, docs and script) |
| 3 | U3, U4, U5, U6, U7 | U3 to U6 need U1 and U1b; U7 needs U1 and U2; file lists are disjoint (mapping; template; knowledge; sync and CLI; app wiring and linter) |
| 4 | U9 | Runs the whole module through the real contracts; needs every unit |

## Test strategy

- The spec is this plan's rules R1 to R9 and the three traces; U1b and U3 to U6 test each rule against fakes (fast,
  no database, but with the real guards redaction), U2 and U9 test the PostgreSQL and the real-contract paths. A rule test asserts the behaviour (what a
  model received, what state remains after a failure), not the code shape.
- Commands, from `platform/`: `lint-imports`; `pytest modules/dalila_semantic -rs`;
  `pytest app/tests/test_dalila_semantic_traces.py app/tests/test_access.py app/tests/test_api.py
  app/tests/test_architecture.py kernel/tests/test_migrations_all.py modules/inference/tests -rs`; then the full
  `pytest -rs`.
- Nothing needs AFI's data: every test uses invented zones and the committed vocabulary. Nothing skips: the
  integration tests need the PostgreSQL the dispatching session and CI provide.
- Not covered deterministically: the quality of real BGE-M3 shortlists and of `ollama.chat` decisions on real
  visitor sentences. That belongs to the evaluation sets tracked under ops (the issue says so); this plan proves
  the plumbing, the thresholds and the degradations.

## Edge cases

- Nothing loaded in Fuseki (fresh stack): `map_concepts` → `unavailable`, `ontology_not_loaded`; `sync` exits 1.
- Ontology rebuilt while a visitor asks: version re-read in the catalogue and in `zones_for`; semantic pass off
  until `sync` runs (`concept_index_stale`).
- Text of exactly 2000 characters, 2001, blank; exactly 64 n-grams and 65.
- A 2 000-character text that redaction lengthens past 2 000 (cut after redaction, `text_truncated`); a NUL or an
  unpaired surrogate in the visitor text or in a label (removed before any provider call).
- Vowelled Arabic ("أَرْض") and a decomposed accent inside a word (one word, still matched exactly).
- The ontology rebuilt between the start and the end of one `map_concepts` read, once (retried) or twice
  (`ontology_changed`, nothing matched); two zones whose names swap between versions.
- A label or an option text holding an e-mail address or a phone number (redacted before any model; an option left
  blank by redaction becomes `[<class name>]`).
- Decision probability exactly 0.5 and just under; a choice not among the options; one candidate (two options).
- Two concepts with the same French label and class (duplicate option text).
- A label in Arabizi with digits ("9at3a"): matched by the exact pass on the cleaned original text, never altered by
  redaction because the exact pass does not use the redacted text and sends nothing to a model.
- A concept with no French label; a label without a language (`und`).
- Zero concepts loaded except the classes; a `select` result with `truncated=True`.
- Two `sync` runs at once (`busy`); a crash in the middle of a sync (state unchanged).

## Project rules

- **Numbers from code.** Zone codes, tool kinds, amenity ids, the 0.5 threshold, the caps and the SPARQL results are
  code facts; the model only chooses among options code built, and never writes SPARQL. No prices or dates here.
- **Humans decide.** Nothing is awarded, approved, signed, notified or paid; the module is read-only on the domain.
- **Data protection.** Personal data is removed before any model call, local ones included (ruling 29-B1, R2):
  visitor text, indexed labels and titles, the decide prompt and every option text pass through
  `guards.redact_personal_data` first; visitor text is sent at level `confidential` to local models only (R3). The
  dump's personal knowledge table is not read (#171). Concept documents hold redacted vocabulary and zone names only,
  at level `internal`. Every model call goes through `inference` by
  task name (`retrieval.embed` through retrieval, `dalila.concept_decide`).
- **Documents are data.** Knowledge excerpts are returned as untrusted data; #30 must wrap them with
  `guards.wrap_untrusted` before a model sees them (stated in the contract docstring and README).
- **Module boundaries.** Imports only `modules.<x>.contract` of `dalila_ontology`, `retrieval`, `inference`,
  `guards`, `dalila_sources`, `language`; `lint-imports` with the module added to the independence contract.
- **Languages.** No user-facing text except the CLI summary and README (French). `NONE_OPTION` and the system prompt
  are French model inputs, not user text.
- **Citations.** Not touched (no legal statement).

## Interaction surface

- **Consumers of what this adds:** #30 (guided conversation agent) will call `map_concepts`, `zones_for`,
  `search_knowledge` and read `MappedConcept.zone_code` / `tool_kind` / `service_category` to fill `dalila_tools`
  arguments (`modules/dalila_tools/contract.py:70,91`, distance kinds at `modules/dalila_tools/models.py:21`). No
  existing code calls this module.
- **Contracts consumed, unchanged:** `dalila_ontology` (`contract.py:143-168`), `retrieval`
  (`contract.py:206-220`), `inference` (`contract.py:342`), `guards` (`contract.py:221`), `dalila_sources`
  (`contract.py:11`), `language` (`VarietyCode`).
- **Shared data:** a new retrieval collection `dalila_concepts` (no other module reads it); `dalila_sources` is
  only searched. Retrieval enforces one embedding model per collection, so `dalila_concepts` is pinned to the model
  of `retrieval.embed` from its first sync.
- **Schema:** new schema `dalila_semantic`, table `concept_index`, migration `dalila_semantic_0001`;
  `EXPECTED_RELATIONS` updated (U2).
- **Roles and routes:** no HTTP route except the generated public `GET /health/dalila_semantic`; access test literal
  count +1 (U7).
- **Inference registry:** one new task, no new model (U8).
- **Jobs and scripts:** `docker/dalila/rebuild.sh` runs `sync` after the ontology rebuild (warn only). No Celery job.
  The smoke script is not changed (no model in the smoke stack).
- **Screens:** none.
- Checked: `rg` for `dalila_semantic`, `dalila_concepts`, `concept_decide` on the base returns nothing.

## Risks and open questions

- **Resolved (was BLOCKING): the dump's knowledge table moves to #171.** The import plan handed `chatbot_knowledge`
  to "#29, #31" (`docs/plans/2026-11-28-issue-25-dalila-dump-import.md:839-840`), but `dalila_data` classifies it
  `personal` and keeps it out of `EXPOSED_TABLES` (`modules/dalila_data/contract.py:37,43-46`), and retrieval refuses
  personal documents. Ruling: MOVE. #171 waits for a person's ruling on the classification; `search_knowledge` here
  covers `dalila_sources` only, and #171 only has to add a collection to `KNOWLEDGE_COLLECTIONS`.
- No open BLOCKING question.
- Non-blocking: **the three traces are assumed** (architecture document unavailable). Assumed: (1) Arabizi lot
  request near a port, exact concepts and SPARQL zones; (2) a reformulated request, embeddings shortlist and
  decision, with its degradations; (3) a knowledge question and its reformulation. If the document says otherwise,
  U9 changes, not the module.
- Non-blocking: the semantic pass embeds the visitor text as typed (redacted, not transliterated); Arabizi in Latin script embeds poorly with BGE-M3.
  The exact pass covers Arabizi labels. #30 may call `map_concepts` a second time on the Arabic-script conversion
  from `language.arabizi_to_arabic` if evaluations show the need; no change here.
- Non-blocking: the values 8 / 20 / 2 rounds / 0.5 / 64 are starting points; the ops evaluation sets will tune them.
  They are constants in `contract.py`, tested at their boundaries.
- Non-blocking: `ollama.chat` and `ollama.bge-m3` must be reachable from the `api` process in deployment for the
  semantic pass; without them the module runs exact-only and says so.
- Blocker issues: none open. #28 merged (PR #170, `757ef49`) with the contract this plan reads; #10 is closed.

## Verification

1. From `platform/`: `lint-imports`, `pytest -rs` (full suite, with the provided PostgreSQL and Redis).
2. Real path (Docker stack with Fuseki and a local Ollama holding `bge-m3` and the chat model):
   `docker compose run --rm api python -m modules.dalila_ontology rebuild`, then
   `docker compose run --rm api python -m modules.dalila_semantic sync --json` → `indexed`; in a Python shell in the
   `api` container, `from modules.dalila_semantic import contract; contract.map_concepts("<Arabizi sentence with
   9at3a and mina>")` → Lot and port, `zones_for([...kind/port])` → zone codes, `search_knowledge("<question on a
   configured source>")` → passages with links. Stop Ollama and repeat: exact matches still come back,
   `degraded`.
3. `curl /health/dalila_semantic` → `ok` with the indexed version.
4. Regression signs after merge: `concept_index_stale` persisting after an import (the rebuild chain line failed),
   or `decision_unavailable` on every call (the local model is missing).

## Out of scope

- The conversation itself (dialogue state, choice buttons, tags, the agent graph): #30.
- Indexing the dump's knowledge table: #171.
- Reasoning over relations the graph does not hold yet (sector to incentives, procedures): no such individuals
  exist in #28's graph; BF20 is "desired" in the brief.
- Learning new synonyms from conversations: #35.
- Lucene `text:query` over labels (Fuseki only, not in the memory store): not needed with the exact and semantic
  passes.
- Evaluation sets and accuracy measurement: tracked under ops.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), round 1. The two reports
reached the planner as a summary of findings with one binding ruling; their verdict labels were not relayed.

- **Audit verdict:** not relayed to the planner (findings below).
- **Red team verdict:** not relayed; it raised one blocker, made binding as ruling 29-B1.
- **Raised and fixed:**
  - *Personal data before local models (red team blocker, ruling 29-B1).* The draft redacted only the visitor text
    and argued that local models were enough. Now every string sent to a model passes through
    `guards.redact_personal_data`: query texts, labels and titles indexed at sync, the decide system prompt, the
    visitor message and every option text (R2 rewritten; U1b `for_model`; U3, U5, U6 and U9 tests with an invented
    e-mail and phone in a label and in a query, asserting the fake embedder and the fake decide model never receive
    the raw values).
  - *R4 escape through Pydantic validation (both).* Redaction placeholders can lengthen a 2 000-character text past
    retrieval's query cap, and NUL or an unpaired surrogate make retrieval raise `ValidationError`, which the draft
    did not catch. Now text is cleaned, redacted, cleaned again and cut to 2 000 after redaction (`text_truncated`),
    and a provider `ValidationError` maps to `query_refused` / `decision_unavailable` / skipped document (R4; U1b
    boundary tests after expansion, NUL and lone surrogate tests in U1b, U3, U5).
  - *Mixed ontology versions in one mapping (red team).* The catalogue check finished before the `match_label`
    lookups, so a rebuild in between could attach version A facts to version B matches. Now the whole read
    (catalogue, exact pass, state, search) is bracketed by two `version()` reads, retried once, then `unavailable`
    with `ontology_changed` and nothing matched (R5 rewritten, R7 bounds updated; U3
    `test_version_swap_between_reads` with two zones whose names swap, and `test_version_swap_twice_returns_nothing`).
  - *Tokenizer drops combining marks (both).* `\w+` split vowelled Arabic and decomposed accents. Now words are runs
    of letter, number and mark categories (U1b `test_words_keep_combining_marks`; U3 and U9 matching tests).
  - *U7 needed U2 (audit).* The health gate reads the state table through U2's adapter and migration. U7 now depends
    on U2 and runs in wave 3; waves re-derived (four waves).
  - *Unit size (audit).* U1 had seven files and U3 six. Text preparation and the shared fakes moved from U1 into a
    new unit U1b (three files); U1 is now six files of which two are empty. U3 stays at six (three sources forming one
    pipeline, about 300 lines, fewer than 15 files to read), with the reason written in the unit.
  - *Base moved.* Rebased onto `origin/main` after #170 merged; U7's count change re-derived from the current
    `app/tests/test_access.py:266-268`, which now appends one `+ 1` term per module rather than editing the leading
    literal (the draft's "23 → 24" no longer applied).
  - *Scope ruling.* The knowledge-table question was answered MOVE: #171; the plan says `search_knowledge` covers
    `dalila_sources` only.
- **Raised and rejected:** none.
- **Could not be checked:** the architecture document's three traces (not in the repository, Drive not reachable);
  the traces remain the stated assumption.

### Decision-maker rulings after audit round 2 (final; these win over older text)

- **R2-1 (red team, blocker): redact the exact payload, after assembly.** Redaction applies to the final string handed to retrieval or inference, after every join, template fill or concatenation: the assembled document text of each concept at sync (labels and titles joined), the assembled decide prompt and each option text as sent, and the query. Per-piece redaction may stay as a first pass but never replaces the final one. If redaction fails or changes nothing it was expected to change, nothing is sent. Named tests: synthetic labels `25`, `555` and `777` on one concept (each harmless alone, a phone number once joined) never reach the fake embedder in clear; the same for a decide prompt assembled from such labels. U1b's helper exposes one function, `prepare_payload(text) -> str`, used on every final payload; U3, U5 and U6 call it last.
- **R2-2 (both, major): input that cleans to empty behaves like blank input.** `PrepFailed("blank")` from text preparation is converted to the same outcome as a raw blank query (`InputRefused("blank")`, the existing public behaviour), never to an uncaught exception. Tests: `"\x00"`, a lone surrogate, and whitespace plus NUL, for `map_concepts` and `search_knowledge`.
- **R2-3 (audit, minor): the redaction-failure promise, stated at its real scope.** A failure redacting the *query* means zero model calls and reason `redaction_failed`. A failure redacting the *decision prompt or an option*, which happens after the embedding call, means no decide call: the exact matches and the shortlist come back as suggestions with reason `decision_unavailable`. Both paths are tested.
- **R2-4 (audit, minor): U3 keeps six files.** Accepted; the rationale in the unit stands (mapping, decision and catalogue are one cohesive pass with one test each).
