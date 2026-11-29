# Dalila: learning loop with checks and undo

- **Issue:** #35
- **Status:** Draft, revision 2 (audit round 1 absorbed)
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_learning`; `platform/modules/dalila_conversation`
  (contract, service, voice path); `platform/app/worker.py`; new `platform/app/dalila_learning_night.py`; new
  `platform/app/evaluation/dalila_score.py`; shared: `platform/pyproject.toml`, `platform/conftest.py`,
  `platform/kernel/tests/test_migrations_all.py`, `.env.example`
- **Plan item:** D1-12 · phase 1 · wave 2
- **Base:** `origin/main` at `ceb4a21`, branch `issue-35-dalila-learning-loop-undo`
- **Date:** 2026-11-29

All paths below are relative to `platform/` unless they start with `docs/`, `eval/` or `.env`.

## Context

Dalila's guided conversation offers buttons at each step (governorate, zone, area, ranked lots). A visitor who
types a word instead of clicking gets the buttons again; if the visitor then clicks one, the pair "what was typed"
and "what was clicked" is deterministic evidence that the word means that option. Issue #35 turns that evidence
into learned synonyms: collected anonymously, checked automatically in code, published at a nightly worker run,
audited, and undoable at once.

The scope ruling on the issue binds this plan: synonyms only, of existing concepts; candidates are terms the
conversation did not match and the visitor then resolved with a button; no model writes or picks a synonym;
automatic checks (evidence threshold, no collision, guards clean, length and script bounds, the Dalila evaluation
set does not regress); automatic publication at a nightly job on the Africa/Tunis clock, safe to run twice; every
publication and rejection audited; undo through the contract and a CLI with `--by`, audited, effective on the next
turn. The admin console (#39) and web screens are out of scope. The ruling after audit round 1 (posted on the
issue) adds: guards on raw and normalized text, a required evaluator, stage-evaluate-promote, an audit outbox,
typed turns only, a store-supplied denominator, a permanent block after undo, and stronger evidence bounds.

Done when: a synonym learned at night is understood the next day and can be undone. This is one end-to-end test
with an injected clock (U11).

## Current state

- `modules/dalila_conversation/service.py:214-241` (`_turn`): typed text outside the `area` step always returns
  `_question(state, conversation_id, "restate")` (`:227-228`); the text is not matched to any option and is
  dropped. At `area`, `parse.read_area` reads a number. A button arrives as `request.choice`, a key such as
  `governorate:10` or `zone:1`, found among the offered options by key equality (`:233-235`).
  `service.converse` (`:262-272`) loads the state, calls `_turn`, saves the state.
- `modules/dalila_conversation/contract.py:86-100` (`ConverseRequest`): a turn holds exactly one of `text` or
  `choice` (validator at `:96`). So the unmatched text and the later choice are never in one request.
- `modules/dalila_conversation/contract.py:33-44` (`DialogueState`): frozen, `extra="forbid"`, strict, docstring
  "codes and references only, no text and no visitor word". The store keeps only this state, in Redis with an idle
  TTL of 1800 s (`settings.py`, `store.py`, `memory.py:170` keys `"{device_id}:{conversation_id}"`).
- `modules/dalila_conversation/contract.py:163-167` (`converse_spoken`) passes the contract's own `converse` to
  `spoken.converse_spoken` (`spoken.py:105-122`), which fuzzy-matches the transcript to an offered button
  (`match_choice`, `MATCH_THRESHOLD=0.8`, `spoken.py:41-76`) and sends either `choice=key` or `text=transcript`
  through that same `converse`. A spoken turn is therefore indistinguishable from a typed one inside `_turn` today.
- `modules/dalila_conversation/choices.py:17-55`: governorate buttons are `governorate:<code>` labelled from
  `dalila_tools.governorate_names()` (fallback `Gouvernorat N` / `ولاية N`); zone buttons are `zone:<code>`
  labelled from `group_lots(by="zone", governorate_id=...)` names, plus `zone:any`; lots are `lot:<id>`; restart is
  `flow:restart` (`:58-60`).
- dalila_conversation imports neither `dalila_ontology` nor `dalila_semantic`. Ontology matching is
  `dalila_ontology.contract.match_label` (`contract.py:157`): SPARQL on `skos:hiddenLabel` built at graph build
  (`graph.py:152-160`), exact equality after `normalize_label` (`normalize.py:9`, not exported). Zones are ontology
  individuals (`zone/<code>`); governorates are only a class.
- `modules/guards/contract.py:221`: `redact_personal_data(text, known_names=None) -> RedactionResult(text, removed)`,
  pure, raises `GuardsRefused` on oversize input. Its e-mail detector needs the `@` and dots, and its Latin name
  detector needs an honorific and capitals (`guards/detectors.py:430`, `:556`): normalization defeats both.
- `modules/audit/contract.py:190`: `record(AuditEvent)`; a repeated `dedupe_key` returns the stored entry. `details`
  keys in `FORBIDDEN_DETAIL_KEYS` (`contract.py:20`) are refused; actions ending in `.confirmed`/`.approved`/...
  require a `validation`.
- `app/worker.py:22-29`: Celery, `celery.conf.timezone = "Africa/Tunis"`, hard-coded crontabs; tasks lazy-import a
  module contract and return counts (`:149-154`). `app/worker.py:18,135` already reads module settings at import.
  No autoretry convention.
- `app/evaluation/runner.py:273` `run(corpus, *, mode, self_test, product_adapters)` and `loader.py:285`
  `load_all()`: the Dalila sets `eval/dalila/fact_exact/*.yaml` and `eval/dalila/no_answer/*.yaml` are scored only
  by `SelfTestAdapter`; no Dalila product adapter exists. Modules may not import `app`.
- Dalila modules ship their own CLI as `modules/<m>/__main__.py` (`dalila_ontology/__main__.py`: exit 0/1/2).
- Tests: `conftest.py:20-52` forces memory stores by environment; DB tests use `kernel.testing.temporary_database`
  plus `skipif(not db_available())` (`dalila_semantic/tests/test_state_store.py:12-30`); worker jobs have one wiring
  test each (`app/tests/test_dalila_sources_wiring.py:63-68`); `kernel/tests/test_migrations_all.py:33-57` lists
  tables per schema; CI runs Postgres and Redis.
- Clocks are injected per function (`dalila_sources/service.py:226`); no kernel clock.

**What does not exist**

- No capture of the (typed term, chosen option) pair; no pending term anywhere.
- No typed-text matching at the governorate and zone steps, not even against the button labels.
- No way for `_turn` to know whether a turn came from speech.
- No synonym store, no learned label, no runtime label extension in dalila_ontology.
- No "already ran today" key, no audit outbox, no env-configurable beat time.
- No Dalila product adapter in the evaluation runner: the #18 Dalila sets do not exercise the conversation.
- No stub: every contract function read in conversation, ontology, semantic, guards and audit is implemented.

## Approach

**What a concept is here.** The concepts that can gain a synonym are the options the guided conversation offers
as buttons and that name a domain thing: a governorate (`governorate:<code>`) and a zone (`zone:<code>`), written
`ConceptRef(kind, code)`. Lots, `zone:any` and `flow:restart` are never learnable. A zone is the same thing as the
ontology individual `zone/<code>`; governorates have no ontology individual. Learned synonyms live in the new
module and are served to the conversation through `dalila_learning.contract`; dalila_ontology is not modified.

**Decisions.**

| # | Decision | Why | Rejected |
|---|---|---|---|
| D1 | New module `modules/dalila_learning`, schema `dalila_learning`, tables `evidence`, `synonyms`, `decisions` (audit outbox), `runs`. | Own schema and migrations; one owner of retention, checks, audit and undo. | Writing into `labels.yaml` / the triple store: full graph rebuild, no undo. |
| D2 | dalila_conversation matches typed text at the governorate and zone steps: (1) exact normalized equality with an **offered** option's fr or ar label; (2) exact normalized equality with a **published** synonym whose concept is offered. One match moves the flow as if that button had been clicked; zero or several restate. | "Understood" needs a typed matcher; labels first keeps the loop from learning the labels. Exact equality keeps it deterministic. | Fuzzy matching: silent near-miss choices. |
| D3 | Capture: an unmatched **typed** text at the governorate or zone step that passes `capture_term` is kept in `DialogueState.pending_term` with `pending_step`. If the next accepted turn is a **clicked** choice at the same step on a learnable option, the conversation calls `record_evidence`. Every other transition clears the pending fields. | The pair spans two requests; the state is the only per-conversation memory. | A DB write on every unmatched turn. |
| D4 | Typed turns only (ruling r1-5): the voice path calls the service with `source="speech"`. A speech turn never sets a pending term and never records evidence (a speech-matched choice is not a click); it clears any pending term. | A transcript is not what the visitor typed, and a fuzzy voice match is not an explicit click. | Counting voice turns. |
| D5 | `conversation_ref` is the first 32 hex chars of SHA-256 of the conversation id. Evidence is unique per **(term, conversation_ref)**: the first resolution of a term in a conversation counts, later ones are ignored (ruling r1-8: once per term). | Distinct conversations without keeping the id; a conversation cannot vote for two concepts. | Unique per (term, concept, conversation): lets one conversation vote twice. |
| D6 | One-way dependency: dalila_conversation → dalila_learning contract. dalila_learning reads `dalila_tools`, `dalila_ontology`, `guards`, `audit`, `language` contracts only. | No contract cycle. | Learning reading pairs back from the conversation's contract. |
| D7 | Proposals are computed in code from the store's `term_evidence()`, which returns per term the **distinct conversations across all concepts** (the denominator) and per concept the distinct conversations and distinct Tunis dates (ruling r1-6). | The share needs a true denominator. | Summing per-concept counts in the caller. |
| D8 | Night run is **stage, evaluate, promote** (ruling r1-3). The evaluator is a **required** argument (ruling r1-2). Staged synonyms are visible only to the evaluator and the probe, never to visitors. | No publication without an evaluation, and recovery from any crash point. | Publish then evaluate then revert: visitors see unevaluated synonyms; a crash loses the baseline. |
| D9 | The evaluator and the night entry point live in `app/` (`app/dalila_learning_night.py`), used by both the worker task and its CLI `python -m app.dalila_learning_night`. The module CLI has no night command. | Modules cannot import `app`; one builder for both callers (ruling r1-2). | A module-level `run-night` with no evaluator (audit blocker). |
| D10 | Audit outbox (ruling r1-4): every decision (published, rejected, withdrawn, night run) is a `decisions` row written in the same transaction as the state change, with its frozen audit event and `audited = false`. Every run, before anything else, replays all unaudited decisions of any date with their dedupe key; undo replays its own at once. | A failed audit write is retried by the next run, whatever its date. | Re-auditing only the current run date. |
| D11 | Undo withdraws the published record and **blocks the term for every concept** (ruling r1-7): never staged or published again, new evidence for it ignored. | Undo must stick. | Blocking only the (term, concept) pair. |
| D12 | Evidence bounds (ruling r1-8): at least `min_conversations = 5` distinct conversations on at least `min_dates = 2` distinct Tunis dates for the leading concept; share ≥ `min_consistency = 0.8`; at most `max_publications = 10` per night. | Makes poisoning cost several days and several conversations; caps a bad night. | Three conversations, any day (red-team major). |
| D13 | CLI for undo and listing is the module's own `python -m modules.dalila_learning` (`list`, `undo <id> --by <who>`). | Dalila precedent; keeps `app/cli.py` out. | A subcommand in `app/cli.py`. |
| D14 | Matcher probe: with a given synonym view, every governorate and zone label must resolve to its own concept, every published synonym to its own concept, and no term to two concepts. A failing candidate is rejected `probe_regressed`. | The #18 Dalila sets do not exercise the conversation today, so this is the check that can fail now. | — |

**Term rules** (`terms.py`, pure, shared by capture and night):

- `normalize_term(text)`: NFKC, `language.contract.normalize_arabic`, casefold, NFKD then drop combining marks,
  NFC, every non-alphanumeric char to a space, collapse spaces, strip. A copy of `dalila_ontology/normalize.py:9`
  (not exported), documented as such.
- Bounds after normalization: `MIN_TERM_CHARS = 2` ≤ length ≤ `MAX_TERM_CHARS = 40`; words ≤ `MAX_TERM_WORDS = 4`;
  letters all Latin or all Arabic; an Arabic-script term has no digit; a Latin term may hold digits (Arabizi) only
  from `235789`, at most `MAX_TERM_DIGITS = 3`, each next to a letter, and at least two letters. Reason codes:
  `too_short`, `too_long`, `too_many_words`, `mixed_script`, `no_script`, `digits`.
- `guards_problem(text)`: `personal_data` when `redact_personal_data(text).removed` is non-empty; `guards_refused` on
  `GuardsRefused`.
- `capture_term(raw) -> str | None` (ruling r1-1): `guards_problem(raw)` on the **raw** text first; then normalize;
  then bounds; then `guards_problem(term)` on the normalized term. Any problem gives `None`, and nothing is kept.
  Never raises. The night re-runs bounds and `guards_problem(term)`; the raw text is never stored, so the raw scan
  happens only at capture.

**Settings** (`DALILA_LEARNING_` prefix, `get_dalila_learning_settings()`): `store: db|memory = db`;
`min_conversations: int = 5 (ge 2, le 100)`; `min_dates: int = 2 (ge 1, le 30)`;
`min_consistency: float = 0.8 (ge 0.5, le 1.0)`, compared as `Fraction(str(value))`;
`max_publications: int = 10 (ge 1, le 100)`; `retention_days: int = 30 (ge 2, le 90)`;
`night_hour: int = 3 (ge 0, le 23)`; `night_minute: int = 15 (ge 0, le 59)`; `stale_run_minutes: int = 60 (ge 5,
le 720)`.

**Record statuses.** `synonyms.status` is `staged | published | rejected | withdrawn`. Visitors see `published`
only. A term may have at most one `staged` or `published` record (partial unique index). A term with a
`withdrawn` record is blocked.

**The night run** (`run_night(*, evaluate, now=None)`, `evaluate: Callable[[Mapping[str, ConceptRef]], Fraction |
None]` receives the synonym view to score against):

1. `run_date` is the Africa/Tunis date of `now` (`zoneinfo`).
2. Claim the run row `runs(run_date)`: `completed` → return its stored report as `already_ran`, write nothing;
   `running` younger than `stale_run_minutes` → `skipped_running`; `failed`, `deferred`, a stale `running`, or no
   row → claimed (status `running`).
3. Flush the audit outbox: every `decisions` row with `audited = false`, any date, in id order.
4. Resume: if any `staged` records exist (from any earlier run), go to step 10 with the baseline persisted on the
   run that staged them.
5. Purge evidence with `observed_at < now - retention_days`.
6. Aggregate `term_evidence()`. For each term not blocked and not already `staged`/`published`: the leading concept
   (most conversations; a tie is not enough evidence), `n`, its distinct Tunis dates `d`, the denominator `total`.
   Enough evidence: `n >= min_conversations`, `d >= min_dates`, `Fraction(n, total) >= min_consistency`. A term
   with an existing `rejected` record for that concept is skipped. Below the bounds: no record, keeps collecting.
7. Checks, first failure wins, each a reason code recorded as `rejected`: `bounds`, `personal_data` or
   `guards_refused`, `already_a_label`, `label_collision`, `synonym_collision`, `ontology_collision` (for a zone
   target any IRI other than its own individual; for a governorate any IRI), `probe_regressed` (D14, view =
   published ∪ candidates so far). Transient failures (`ontology_unavailable`, `labels_unavailable`) defer the
   candidate: no record.
8. Order the passing candidates by `n` descending then term ascending; keep the first `max_publications`; the rest
   are deferred (no record, retried next night).
9. `baseline = evaluate(published view)`. `None` → run status `deferred`, nothing staged, return. Otherwise, in one
   transaction: insert the kept candidates as `staged` and the step-7 rejections as `rejected` (each with its
   decision row), and persist `baseline` (as `"num/den"`) on the run row.
10. `after = evaluate(published ∪ staged view)`. `None` → run status `deferred`, staged records stay staged, return
    (the next call resumes at step 4 with the persisted baseline).
11. One transaction: if `after >= baseline`, every staged record → `published`; else every staged record →
    `rejected` with reason `evaluation_regressed`; a decision row per record.
12. Flush the outbox again, write the run-summary decision and flush it, mark the run `completed` with counts.
    Any exception marks the run `failed`; the next call (same or later date) resumes from the persisted state.

**Rules later work will rely on, each with a test:**

- R1. No model is called by the learning loop or the typed matcher (`test_night_run.py::test_no_model_module_imported`,
  `test_typed_match.py::test_typed_match_calls_no_model`).
- R2. Nothing is stored unless `capture_term` accepted it, raw and normalized scans both clean
  (`test_terms.py::test_email_and_titled_name_refused_before_normalization`,
  `test_learning_capture.py::test_text_with_personal_data_leaves_no_pending_term`).
- R3. A pending term never survives a step change, a restart, a resolution or a speech turn
  (`test_learning_capture.py::test_pending_term_cleared_on_*`).
- R4. Speech never produces evidence (`test_learning_capture.py::test_spoken_turns_never_record_evidence`).
- R5. One conversation counts once per term (`store_cases.py::case_conversation_counts_once_per_term`).
- R6. A night run is idempotent per Tunis date (`test_night_run.py::test_second_run_same_tunis_date_writes_nothing`).
- R7. No publication without an evaluation: `run_night` has no default evaluator; `None` defers
  (`test_night_run.py::test_run_night_requires_an_evaluator`, `::test_unavailable_evaluator_defers_and_retries`).
- R8. A staged synonym is never understood by a visitor
  (`test_night_run.py::test_staged_synonym_invisible_to_visitors`).
- R9. Every decision is audited exactly once, even after a failed audit write on an earlier date
  (`test_outbox.py::test_unaudited_decision_of_an_earlier_date_is_flushed`).
- R10. Undo takes effect on the next turn and blocks the term for every concept for good
  (`test_undo.py::test_withdrawn_term_never_staged_again_for_any_concept`, U11 end-to-end).
- R11. At most one concept per staged or published term (`store_cases.py::case_one_live_concept_per_term`).
- R12. A learning failure never breaks a turn (`test_learning_capture.py::test_learning_down_turn_still_answers`).
- R13. Evidence is kept at most `retention_days` (`test_night_run.py::test_retention_boundary`).
- R14. At most `max_publications` synonyms are published per night
  (`test_night_run.py::test_publication_cap_boundary`).

## Work units

The module code lives in `platform/modules/dalila_learning/` (written `L/` below). Each unit's file list is
exhaustive. "Shared" files are edited at the given lines only.

### U1: module skeleton, contract and settings

- **Module:** `dalila_learning` + registration
- **Depends on:** none
- **Files:** new `L/__init__.py`, `L/contract.py`, `L/settings.py`, `L/tests/__init__.py`, `L/tests/test_settings.py`;
  shared `pyproject.toml:95` (add `"modules.dalila_learning",` after `"modules.dalila_conversation",` in the
  independence list `:84-97`), `conftest.py:52` (add `os.environ["DALILA_LEARNING_STORE"] = "memory"` after the
  `DALILA_CONVERSATION_STORE` line).
- **Change:**
  - `contract.py`: the term constants; `ConceptKind = Literal["governorate", "zone"]`; models (frozen,
    `extra="forbid"`): `ConceptRef(kind, code: int ge 1)` with `key` property and `from_choice_key(key) ->
    ConceptRef | None` (None for `zone:any`, lots, restart, malformed); `Synonym(id, term, concept, status:
    Literal["staged","published","rejected","withdrawn"], reason: str | None, conversations: int, dates: int,
    consistency: str, run_date: date, decided_at, withdrawn_at, withdrawn_by)`; `NightReport(run_date, status:
    Literal["completed","already_ran","skipped_running","deferred","failed"], published, rejected, deferred,
    purged, audited: int, reasons: dict[str, int])`; `SynonymView = Mapping[str, ConceptRef]`;
    `EvaluationPort = Callable[[SynonymView], Fraction | None]`. Errors: `LearningError`, `SynonymNotFound`,
    `NotPublished`, `InvalidActor`, `AuditPending`. Functions delegating lazily (import inside the body):
    `normalize_term`, `capture_term` (to `terms`); `record_evidence(term, concept, conversation_ref) -> bool`,
    `published_synonyms() -> dict[str, ConceptRef]`, `list_synonyms(status=None, limit=100)`, `undo(synonym_id, *,
    by, now=None) -> Synonym`, `use_clock(clock)`, `health()` (to `service`); `run_night(*, evaluate:
    EvaluationPort, now=None) -> NightReport` (to `night`; `evaluate` has **no default**); `night_schedule() ->
    tuple[int, int]`.
  - `settings.py`: as in Approach (pattern `modules/dalila_sources/settings.py`).
- **Tests:** `test_settings.py`: defaults; every bound on both sides (`min_conversations` 1/2, `min_dates` 0/1,
  `min_consistency` 0.49/0.5 and 1.0/1.01, `max_publications` 0/1, `retention_days` 1/2 and 90/91, `night_hour`
  23/24, `night_minute` 59/60, `stale_run_minutes` 4/5); `night_schedule()` default `(3, 15)` and env override;
  `ConceptRef.from_choice_key` for `governorate:10`, `zone:1`, `zone:any`, `lot:5`, `flow:restart`,
  `governorate:0`, `governorate:x`; `inspect.signature(contract.run_night).parameters["evaluate"].default is
  inspect.Parameter.empty`.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_learning -rs` green.

### U2: term rules

- **Module:** `dalila_learning`
- **Depends on:** U1
- **Files:** new `L/terms.py`, `L/tests/test_terms.py`.
- **Change:** `normalize_term`, `bounds_problem(term)`, `guards_problem(text)`, `capture_term(raw)` exactly as under
  Term rules (raw scan, normalize, bounds, normalized scan).
- **Tests:** normalization (case, Latin accents, harakat and tatweel, punctuation, spaces); bounds at 1/2 chars,
  40/41 chars, 4/5 words; `sfa9s` accepted; `9999` refused; 3/4 digits; a digit not next to a letter refused; an
  Arabic term with a digit refused; mixed script refused; punctuation-only refused;
  `test_email_and_titled_name_refused_before_normalization` (synthetic `alice@example.test` and `Mme Alice Martin`
  refused although their normalized forms pass guards); a phone number written with spaces or dots refused;
  `capture_term` never raises (oversize input gives `None`).
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U3: store protocol and memory adapter

- **Module:** `dalila_learning`
- **Depends on:** U1
- **Files:** new `L/store.py`, `L/tests/store_cases.py`, `L/tests/test_store_memory.py`.
- **Change:** `LearningStore` Protocol:
  `add_evidence(term, concept, conversation_ref, observed_at, observed_on) -> bool` (False when the
  (term, conversation_ref) pair exists or the term is blocked); `purge_evidence(before) -> int`;
  `term_evidence() -> list[TermEvidence]` with `TermEvidence(term, total_conversations, by_concept:
  dict[ConceptRef, ConceptEvidence(conversations, dates)])`; `blocked_terms() -> set[str]`;
  `live() -> dict[str, Synonym]` (staged and published); `published() -> dict[str, Synonym]`;
  `record_for(term, concept)`; `stage(run_date, records: list[NewRecord], rejections: list[NewRecord],
  decisions, baseline: str)` (one transaction; a second live concept for a term raises `LearningError`);
  `staged() -> list[Synonym]`; `settle_staged(publish: bool, decisions)`; `withdraw(id, by, at, decision) ->
  Synonym`; `get(id)`; `list_records(status, limit)`; `unaudited_decisions() -> list[Decision]`;
  `mark_audited(decision_id)`; `add_decision(decision)`; `claim_run(run_date, now, stale_after) ->
  Literal["claimed","done","running"]`; `finish_run(run_date, status, report_json, at)`; `run_report(run_date)`;
  `baseline_of_staged() -> str | None`. `Decision(id, target, action, at, actor, actor_kind, details, dedupe_key,
  audited)`. `MemoryLearningStore` (dicts + `threading.Lock`); `store()` factory by `settings.store`, a
  module-global memory instance and `reset()`.
  `store_cases.py` holds the behavioural cases as functions taking a store, run by both adapters' tests.
- **Tests (cases):** `case_conversation_counts_once_per_term` (same conversation resolving the term to A then B:
  A=1, B=0, total=1); `case_disjoint_conversations` (A=4 from four conversations, B=2 from two others: total=6);
  dates counted per concept; blocked term evidence refused; `case_one_live_concept_per_term`; purge keeps a row at
  exactly `before` and deletes one second older; `claim_run` claimed → done after finish → running inside the
  stale window → claimed at one second past `stale_after` (exactly `stale_after` is still running) → `failed` and
  `deferred` rows reclaimed; withdraw sets the block; unaudited decisions returned across dates.
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U4: SQL adapter and migrations

- **Module:** `dalila_learning`
- **Depends on:** U3
- **Files:** new `L/adapters/__init__.py`, `L/adapters/sql.py`, `L/migrations/dalila_learning_0001_schema.py`,
  `L/migrations/dalila_learning_0002_tables.py`, `L/tests/test_store_sql.py`; shared
  `kernel/tests/test_migrations_all.py:55` (add `"dalila_learning": {"alembic_version", "evidence", "synonyms",
  "decisions", "runs"},` next to the `dalila_sources` entry in `EXPECTED_RELATIONS :33-57`).
- **Change:** tables (`0002` is a frozen copy of `adapters/sql.py`, pattern `dalila_sources_0002`):
  `evidence(id bigserial pk, term varchar(40), kind varchar(16) check in ('governorate','zone'), code int check >
  0, conversation_ref char(32), observed_at timestamptz, observed_on date, unique(term, conversation_ref),
  index(observed_at))`; `synonyms(id bigserial pk, term varchar(40), kind, code, status varchar(16) check in
  ('staged','published','rejected','withdrawn'), reason varchar(64) null, conversations int, dates int,
  consistency varchar(16), run_date date, decided_at timestamptz, withdrawn_at timestamptz null, withdrawn_by
  varchar(100) null, unique(term, kind, code), check ((status = 'withdrawn') = (withdrawn_at is not null and
  withdrawn_by is not null)))` plus partial unique index `on synonyms(term) where status in ('staged','published')`;
  `decisions(id bigserial pk, target varchar(64), action varchar(64), at timestamptz, actor varchar(100),
  actor_kind varchar(16), details jsonb, dedupe_key varchar(200) unique, audited boolean default false)`;
  `runs(run_date date pk, status varchar(16) check in ('running','deferred','completed','failed'), started_at,
  finished_at null, baseline varchar(32) null, report jsonb default '{}')`. `0001` creates the schema only,
  `down_revision=None`, no branch label. `blocked_terms` = terms with a `withdrawn` record. `claim_run` uses
  `INSERT ... ON CONFLICT DO NOTHING` then `SELECT ... FOR UPDATE`.
- **Tests:** `test_store_sql.py` runs every `store_cases` case on a `temporary_database` after
  `migrations.upgrade` (`pytest.mark.integration`, `skipif(not db_available())`, pattern
  `dalila_semantic/tests/test_state_store.py:12-30`).
- **Done when:** `pytest modules/dalila_learning kernel/tests/test_migrations_all.py -rs` green with a database.

### U5: audit outbox

- **Module:** `dalila_learning`
- **Depends on:** U3
- **Files:** new `L/outbox.py`, `L/tests/test_outbox.py`.
- **Change:** decision builders `published(s, at)`, `rejected(s, at)`, `withdrawn(s, by, at)`, `night_run(report,
  at)` returning `Decision` with actions `dalila_learning.synonym.published|rejected|withdrawn` and
  `dalila_learning.night_run`, `actor="dalila_learning.night"`, `actor_kind="system"` except withdrawn
  (`actor=by`, `actor_kind="user"`), `target=f"synonym:{id}"` / `f"night_run:{run_date}"`,
  `dedupe_key=f"dalila_learning:{verb}:{id}"` / `f"dalila_learning:night_run:{run_date}"`, `details` keys only
  `term`, `concept`, `conversations`, `dates`, `consistency`, `reason`, `baseline`, `after`, counts.
  `flush(store, record=audit.record) -> tuple[int, int]` replays every unaudited decision in id order, marks it
  audited on success, stops counting a failure and continues; never raises.
- **Tests:** `test_unaudited_decision_of_an_earlier_date_is_flushed`; a flush twice writes one audit entry per
  decision (dedupe); an audit failure leaves `audited = false` and a later flush records it; every builder's
  `details` passes `audit.check_event` (no forbidden key); no action ends in a validation-requiring verb.
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U6: capture, evidence, lookup and undo

- **Module:** `dalila_learning`
- **Depends on:** U2, U3, U5
- **Files:** new `L/service.py`, `L/tests/test_capture.py`, `L/tests/test_evidence.py`, `L/tests/test_undo.py`.
- **Change:** `service.py` implements the contract functions delegated to it:
  - `record_evidence(term, concept, conversation_ref)`: refuses (False, nothing stored) if `normalize_term(term) !=
    term`, `bounds_problem` or `guards_problem(term)` is set, `conversation_ref` is not 32 lowercase hex, or the term
    is blocked; else `add_evidence(..., observed_at=_now(), observed_on=<Tunis date of _now()>)`.
  - `published_synonyms()`: `{term: concept}` of `published` records only; no cache.
  - `undo(id, *, by, now)`: `by` stripped, 1..100 chars, no control characters, else `InvalidActor`; unknown id
    `SynonymNotFound`; `staged` or `rejected` → `NotPublished`; `withdrawn` → flush its decision and return it;
    `published` → `withdraw` with its decision in one transaction, then `outbox.flush`; if that decision is still
    unaudited, raise `AuditPending` (the withdrawal stands, the next night or a repeat call audits it).
  - `list_synonyms`, `health`, `use_clock(clock)` context manager swapping `_now`.
- **Tests:** `test_capture.py`: `record_evidence` refuses an unnormalized term, a term with personal data, a bad
  ref, a blocked term. `test_evidence.py`: one row per (term, conversation); `observed_on` follows the injected
  clock across Tunis midnight (`22:59:59Z` vs `23:00:00Z`). `test_undo.py`:
  `test_undo_withdraws_and_lookup_drops_it_at_once`; `test_undo_is_audited_with_the_actor`;
  `test_withdrawn_term_never_staged_again_for_any_concept` (later evidence for another concept is refused at
  `record_evidence`); unknown id; staged and rejected refused; undo twice gives one audit entry; audit down →
  `AuditPending`, withdrawal stands, a later flush audits it; `by` blank / 100 chars / 101 chars / with a newline.
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U7: night run

- **Module:** `dalila_learning`
- **Depends on:** U2, U3, U5
- **Files:** new `L/night.py`, `L/tests/test_night_checks.py`, `L/tests/test_night_run.py`.
- **Change:** `NightPorts` dataclass with defaults from contracts: `labels() -> dict[ConceptRef, list[str]]`
  (governorates from `dalila_tools.contract.group_lots(by="governorate")` + `governorate_names()` with the fallback
  labels of `dalila_conversation/choices.py:17-30`; zones from `group_lots(by="zone")` with the fallback of
  `choices.py:33-50`), `ontology_match(term) -> list[str]` (`dalila_ontology.contract.match_label` IRIs),
  `zone_iri(code)` (`dalila_ontology.contract.concepts()` by `zone_code`). `run_night(*, evaluate, now=None,
  ports=None, store=None)` follows the twelve steps of the Approach; `candidates(term_evidence, settings) -> list`
  and `probe(view, labels) -> set[str]` are pure functions. The report holds counts only, never a term.
- **Tests:** `test_night_checks.py` (pure): conversations 4/5 (`min_conversations=5`); dates 1/2; consistency
  `4/5` passes and `3/4` fails at 0.8, overlapping vs disjoint evidence from the store cases; a tie for the lead
  is not enough; each reason code (`bounds`, `personal_data`, `already_a_label`, `label_collision` for another
  governorate and for a zone, `synonym_collision`, `ontology_collision` zone own IRI allowed / other refused,
  governorate any IRI refused, `probe_regressed`); `ontology_unavailable` and `labels_unavailable` defer.
  `test_night_run.py`: `test_run_night_requires_an_evaluator` (calling without `evaluate` raises `TypeError`);
  `test_unavailable_evaluator_defers_and_retries` (baseline `None`: nothing staged, run `deferred`, next call the
  same date claims it); after-score `None`: staged stay staged, the next call (a later date) resumes from the
  persisted baseline without re-scoring it; `after == baseline` publishes; `after < baseline` rejects all staged as
  `evaluation_regressed`; the evaluator receives the staged view on the second call;
  `test_staged_synonym_invisible_to_visitors` (`published_synonyms()` during the evaluator call excludes it);
  `test_publication_cap_boundary` (10 candidates all staged, 11 → 10 staged and 1 deferred, ordered by
  conversations then term); `test_second_run_same_tunis_date_writes_nothing`; crash injected after staging and
  after promotion: the next call completes without duplicate records or audits; `test_retention_boundary`;
  `test_every_decision_audited_once`; a failed audit on date D is flushed by the run of D+1; a blocked term with
  enough evidence is never staged; `test_no_model_module_imported` (no `modules.inference` / `modules.agent` import
  in the package source).
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U8: module CLI (list, undo)

- **Module:** `dalila_learning`
- **Depends on:** U6
- **Files:** new `L/__main__.py`, `L/tests/test_cli.py`.
- **Change:** argparse CLI following `dalila_ontology/__main__.py` (exit 0 ok / 1 failed / 2 usage or refused):
  `list [--status staged|published|rejected|withdrawn] [--limit N]`; `undo <id> --by <who>`. `SynonymNotFound`,
  `NotPublished`, `InvalidActor` → stderr `Refusé : <reason code>`, exit 2; `AuditPending` → stderr, exit 1 (the
  withdrawal stands). There is no night command here (D9).
- **Tests:** `undo` without `--by` exits 2; unknown id 2; rejected id 2; happy path 0 and the term is gone from
  `published_synonyms()`; audit down exits 1; `list` filters by status; `run-night` is not a command (exit 2).
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U9: conversation: typed match, capture, typed-only

- **Module:** `dalila_conversation`
- **Depends on:** U6
- **Files:** `modules/dalila_conversation/contract.py` (`DialogueState :33-44`; `converse_spoken :163-167`),
  `modules/dalila_conversation/service.py` (top imports; `_turn :214-241`; `converse :262-272`), new
  `modules/dalila_conversation/match.py`, new `modules/dalila_conversation/tests/test_typed_match.py`, new
  `modules/dalila_conversation/tests/test_learning_capture.py`.
- **Change:**
  - `DialogueState`: add `pending_term: str | None = Field(default=None, max_length=MAX_TERM_CHARS)` and
    `pending_step: Literal["governorate", "zone"] | None = None` (`MAX_TERM_CHARS` from
    `modules.dalila_learning.contract`); docstring: codes and references only, plus at most one typed term that
    passed the learning capture, held for the idle TTL.
  - `converse_spoken` (contract): pass `converse=lambda request: service.converse(request, source="speech")` to
    `spoken.converse_spoken` (lazy import of `service` as today). `spoken.py` is unchanged.
  - `service.converse(request, *, source: Literal["typed", "speech"] = "typed")` passes `source` to `_turn`.
  - `match.py`: `typed_choice(raw_text, offered, synonyms) -> ChoiceOption | None | Ambiguous`: tier 1 offered
    learnable labels (exact `normalize_term` equality on fr and ar), tier 2 published synonyms whose concept key is
    offered, consulted only when tier 1 finds nothing; any exception from `synonyms` is an empty mapping, logged by
    reason code only.
  - `_turn`, text branch, step `governorate` or `zone`: a single match moves the flow like a click, pending
    cleared. No match: if `source == "typed"`, `term = learning.capture_term(request.text)` and the state gets
    `pending_term=term, pending_step=step` (both `None` when `term` is `None`); if `source == "speech"`, both
    `None`; restate. Ambiguous: pending cleared, restate.
  - `_turn`, choice branch: after `flow.next_state` succeeds, if `source == "typed"`, `state.pending_term`,
    `state.pending_step == state.step` and `ConceptRef.from_choice_key(picked.key)` is not `None`, call
    `learning.record_evidence(state.pending_term, concept, sha256(conversation_id).hexdigest()[:32])` inside
    `try/except Exception` (R12). Every successful transition and every restart returns a state with both pending
    fields `None`.
- **Tests:** `test_typed_match.py`: an exact governorate label (fr, ar, other case and accents) moves to `zone`; a
  zone label moves to `area`; a word equal to two offered zone labels restates; `zone:any` and `Recommencer` are not
  matched by typing; a published synonym of an offered governorate moves to `zone`; one of a governorate not
  offered restates; a staged synonym is not understood; `test_typed_match_calls_no_model`; the learning store
  raising gives a restate, no exception. `test_learning_capture.py`: unmatched text then a click records one
  evidence row with a 32-hex ref, never the conversation id; `test_pending_term_cleared_on_step_change`,
  `_on_restart`, `_on_resolution`, `_on_speech_turn`; a click at another step records nothing; `zone:any` records
  nothing; `test_text_with_personal_data_leaves_no_pending_term` (synthetic e-mail); the stored state JSON holds the
  normalized term only; `test_spoken_turns_never_record_evidence` (spoken unmatched then click, and typed unmatched
  then spoken match: no evidence); `test_learning_down_turn_still_answers`. Existing suites (`test_restate.py`,
  `test_done_when.py`, `test_spoken.py`, `test_memory.py:126`, `test_dialogue_state.py:71`) stay green unchanged.
- **Done when:** `lint-imports && pytest modules/dalila_conversation modules/dalila_learning app/tests/test_api_dalila_conversation.py -rs` green.

### U10: night entry point, evaluator and worker job

- **Module:** `app`
- **Depends on:** U7
- **Files:** new `app/evaluation/dalila_score.py`, new `app/dalila_learning_night.py`, `app/worker.py` (beat dict
  `:24-29`; new task appended after `:154`), `.env.example` (new `DALILA_LEARNING_*` block after the
  `DALILA_SOURCES_*` block ending `:188`), new `app/tests/test_dalila_learning_wiring.py`.
- **Change:**
  - `dalila_score.py`: `dalila_accuracy(view: SynonymView) -> Fraction | None`: `load_all()`, `run(corpus,
    mode="auto", self_test=SelfTestAdapter(), product_adapters=())`, accuracy over rows of sets under
    `eval/dalila/`; any error → `None`. Docstring: today only the self-test scores these sets, so `view` does not
    change the score; a Dalila product adapter will consume it.
  - `dalila_learning_night.py`: `run(now=None) -> NightReport` calls `run_night(evaluate=dalila_accuracy, now=now)`;
    `main(argv) -> int` for `python -m app.dalila_learning_night run` (prints the report JSON, exit 0 completed /
    already_ran, 1 deferred / failed / skipped_running, 2 usage).
  - `worker.py`: `_learning_hour, _learning_minute = night_schedule()` at import; beat entry
    `"dalila-learning-nightly": {"task": "dalila_learning.night_run", "schedule": crontab(hour=_learning_hour,
    minute=_learning_minute)}`; task `night_run()` lazily imports `app.dalila_learning_night.run` and returns
    `run().model_dump(mode="json")`. No autoretry.
  - `.env.example`: commented defaults for every U1 setting.
- **Tests:** entry present once, task registered, timezone `Africa/Tunis`, default `hour == {3}`, `minute == {15}`;
  the task and the CLI both call `run_night` with `evaluate is dalila_accuracy` (monkeypatched contract);
  `dalila_accuracy({})` is a `Fraction` in [0, 1] on the committed sets and `None` when the loader raises; CLI exit
  codes.
- **Done when:** `pytest app/tests/test_dalila_learning_wiring.py app/tests/test_dalila_sources_wiring.py -rs` green.

### U11: done-when end to end, and module README

- **Module:** `app` tests + `dalila_learning` docs
- **Depends on:** U7, U9
- **Files:** new `app/tests/test_dalila_learning_done_when.py`, new `modules/dalila_learning/README.md`.
- **Change:** the test uses `modules.dalila_conversation.tests.conversation_helpers` (as
  `app/tests/test_api_dalila_conversation.py:8` does), the learning memory store, `use_clock`, a constant
  evaluator, and night ports with an empty ontology match. Script, via contracts only:
  1. Day 1 10:00 Tunis: the term (an invented Arabizi word) typed at the governorate step restates.
  2. Day 1: three distinct conversations type it then click the same governorate; Day 2 afternoon: two more.
  3. Day 2 18:00: still not understood. Day 2 night is not run yet.
  4. Day 3 03:15: `run_night` publishes it; one `published` audit entry.
  5. Day 3 09:00: a new conversation types the term and moves to the `zone` step with that governorate.
  6. `undo(id, by="ops-test")`; the very next turn of a new conversation restates; one `withdrawn` audit entry.
  7. Day 3 09:30 `run_night` returns `already_ran`; Day 4 03:15 after five more conversations for another
     governorate: not staged, still not understood.
  Plus a negative variant: five conversations on a single Tunis date are not published.
  README (French): what is learned, the checks and reason codes, settings, the two CLIs, retention, the outbox, and
  the residual poisoning risk (ruling r1-8).
- **Tests:** `test_dalila_learning_done_when.py::test_a_synonym_learned_at_night_is_understood_next_day_and_undone`,
  `::test_one_day_of_evidence_is_not_enough`.
- **Done when:** `cd platform && lint-imports && pytest -rs` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, settings and the two registration lines; everything imports it |
| 2 | U2, U3 | Both need U1 only; `terms.py` vs `store.py`, no shared file |
| 3 | U4, U5 | Both need U3 only; SQL adapter, migrations and `test_migrations_all.py` vs `outbox.py` |
| 4 | U6, U7 | Need U2, U3, U5; `service.py` vs `night.py`, own tests, no shared file |
| 5 | U8, U9, U10 | U8 needs U6 (module `__main__`), U9 needs U6 (conversation files only), U10 needs U7 (`app/` files and `.env.example`); no shared file |
| 6 | U11 | Needs U7 and U9 |

Shared files and their single owner: `pyproject.toml`, `conftest.py` (U1); `kernel/tests/test_migrations_all.py`
(U4); `modules/dalila_conversation/contract.py` (U9); `app/worker.py`, `.env.example` (U10). Not touched:
`app/api.py`, `app/access.py`, `app/tests/test_access.py`, `app/cli.py`.

## Test strategy

Three points of truth: this plan (rules R1-R14, the twelve night steps, the boundaries), the tests named per unit,
the code. Every threshold has a test on both sides of its edge: conversations 4/5, dates 1/2, consistency 0.75/0.8,
publications 10/11, term length 1/2 and 40/41, words 4/5, digits 3/4, retention, stale window, Tunis midnight,
`by` length 100/101, every settings bound. Crash points (after staging, after promotion, during audit) are
injected by a store wrapper that raises once. The done-when (U11) runs through contracts with an injected clock.

Commands, from `platform/`: `lint-imports`; `pytest modules/dalila_learning modules/dalila_conversation -rs`;
`pytest app/tests/test_dalila_learning_wiring.py app/tests/test_dalila_learning_done_when.py
app/tests/test_api_dalila_conversation.py kernel/tests/test_migrations_all.py -rs`; then `pytest -rs`. SQL cases
need PostgreSQL (present in CI). Nothing needs AFI data.

## Edge cases

- First night with no evidence: completes with zeros and one run-summary decision.
- A tie for the lead: keeps collecting.
- A conversation resolving the same term twice (after a restart) to two concepts: only the first counts.
- A term published for A then much evidence for B: B is skipped (term live).
- Arabizi typed text: matched and captured on the raw normalized Latin form.
- A visitor types twice before clicking: only the latest typed text counts; if it fails capture, nothing is pending.
- A pending term then a refused button: pending kept until a transition.
- A spoken turn after a typed unmatched term: pending cleared, no evidence.
- A zone label shared by two offered zones: restate, nothing captured.
- Redis state written before this change: loads with default pending fields.
- Crash after staging, after promotion, or while auditing: the next call (any date) resumes from persisted state.
- Undo while a run is between staging and promotion: undo refuses `staged` (`NotPublished`); undo of a published
  term during a run blocks it, and the run never stages a blocked term.
- Tunis midnight: a run at 23:30 UTC belongs to the next Tunis date; evidence dates use the same rule.

## Project rules

- **Numbers from code.** Counts, shares, thresholds, dates and the cap are computed in `night.py` / `terms.py`; no
  model is called anywhere in the loop or the typed matcher (R1).
- **Humans decide.** Adding a synonym is not an award, approval, signature, notification or payment (scope
  ruling 5); action names avoid the validation-requiring verbs. A person can undo at any time, and undo is final.
- **Data protection.** Guards scan the raw text and the normalized term before anything is kept (R2); only a
  bounded, normalized, clean term is stored; no conversation id, no device id, no raw text; nothing reaches a model.
  Evidence is purged after `retention_days`; a pending term lives only for the idle TTL. Audit details use allowed
  keys only. Residual: a bare first name without an honorific is not detected by guards (known limit of the
  detector); bounded by the evidence thresholds and undo.
- **Citations.** Not touched.
- **Languages.** No new visitor-facing text. CLI output is operator-facing (French refusal prefix as in
  `app/cli.py`). README in French.
- **Modules.** Contracts only, one direction (D6); `lint-imports` gates it.

## Interaction surface

- **dalila_conversation contract consumers:** `adapters/http.py:18-37`, `app/api.py:17,78`, `spoken.py:105-122`
  (now called with a speech-tagged `converse`), `app/tests/test_api_dalila_conversation.py`. Request and reply
  models do not change; `DialogueState` gains two optional fields; `service.converse` gains a keyword with a
  default.
- **dalila_ontology:** read-only `match_label`, `concepts`; its consumers are unaffected; learned synonyms do not
  reach `map_concepts`.
- **dalila_tools:** read-only `group_lots`, `governorate_names`.
- **audit:** new actions `dalila_learning.synonym.published|rejected|withdrawn`, `dalila_learning.night_run`.
- **Schema:** new schema `dalila_learning`, four tables, no cross-schema FK.
- **Roles:** no HTTP route; `app/access.py` and the access matrix count are untouched. CLIs need shell access.
- **Jobs:** one new beat entry; existing wiring tests assert their own entries only.
- **Health:** `health()` on the contract; not added to `app/api.py` `MODULES` (conflict-prone file), follow-up.
- **Screens:** none.

## Risks and open questions

- Non-blocking, **scope ruling 4, the #18 evaluation set**: the #18 Dalila sets are scored only by
  `SelfTestAdapter`, so a synonym view cannot change their score today. The plan makes the evaluator required,
  persists its baseline, scores the staged view and refuses to publish on a drop or when it cannot run, so the
  gate bites once a Dalila product adapter consumes the view; the matcher probe (D14) is the check that can fail
  now. A Dalila product adapter is a follow-up for the evaluation owner.
- Non-blocking, **scope ruling 2, capture through the conversation's contract**: the capture is done by
  dalila_conversation (pending term in its contract's `DialogueState`) and delivered through
  `dalila_learning.contract.record_evidence`; the reverse direction would create a contract cycle (D6).
- Non-blocking, **typed label matching is new behaviour** (D2): typing an exact button label now selects it. If
  refused, tier 1 is dropped and `already_a_label` keeps labels out of the loop.
- **Residual poisoning risk** (ruling r1-8): a determined visitor opening five conversations over two days can push
  a non-colliding wrong word to a governorate or zone. Bounded by the collision checks, the 10-per-night cap, the
  audit trail and a final undo; the effect is a word routed to a button, never displayed text. Stated in the README
  and the PR.
- Open blocker issues: none (#29, #30, #18 closed). #39 is open and out of scope.

## Verification

1. From `platform/`: `lint-imports`, then `pytest -rs`.
2. Real path with the stack: `python -m app.dalila_learning_night run` prints a completed report with zeros; a
   second call prints `already_ran`. `python -m modules.dalila_learning list --status published` lists learned
   synonyms; `python -m modules.dalila_learning undo <id> --by <who>` withdraws one and the next typed turn
   restates.
3. Regression signal after merge: `deferred` or `failed` night runs in the worker log, or unaudited decisions
   accumulating.

## Out of scope

- New concepts, knowledge entries, web screens, the admin console (#39), lifting an undo block.
- Learning for lots, `zone:any`, restart, the area step, sectors; learning from speech.
- Feeding learned synonyms to `dalila_ontology` / `dalila_semantic`.
- Fuzzy typed matching; changing the voice matcher.
- A Dalila product adapter for the #18 evaluation sets.
- `/health/dalila_learning` in `app/api.py`.

## Design review

### Round 1 (Codex `gpt-6.1-sol`, effort `max`)

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - Blocker (both): normalization defeats guards (e-mail needs `@`/dots, titled names need capitals). Now
    `capture_term` scans the raw text first and the normalized term after; either hit keeps nothing (ruling r1-1);
    test `test_email_and_titled_name_refused_before_normalization` (U2) and the conversation-level test (U9).
  - Blocker (both): the module CLI `run-night` had no evaluator and could complete the date. The evaluator is now a
    required argument with no default (U1 signature test); the night entry point moved to `app/dalila_learning_night.py`,
    shared by the worker and its CLI (D9); an unavailable evaluator defers and leaves the date open (ruling r1-2).
  - Major (both): publish-then-evaluate lost the baseline on a crash. Now stage, evaluate, promote with the
    baseline persisted on the run row; staged synonyms are invisible to visitors; any later call resumes (ruling
    r1-3; night steps 4, 9-11; crash-injection tests in U7).
  - Major (both): audit recovery limited to the current date. Now a `decisions` outbox written in the state
    transaction and flushed first on every run, any date (ruling r1-4; U5; R9).
  - Major (audit): speech became evidence. Now the voice path calls the service with `source="speech"`; speech
    never sets a pending term nor records evidence (ruling r1-5; D4; U9 tests).
  - Major (both): the store could not give the consistency denominator. `term_evidence()` returns the distinct
    conversations across concepts; evidence is unique per (term, conversation), so overlap cannot inflate it;
    overlapping and disjoint cases tested (ruling r1-6; U3).
  - Major (audit): undo blocked only the pair. Now a withdrawn term is blocked for every concept, evidence for it is
    refused, and it is never staged again (ruling r1-7; D11; U6 test).
  - Major (red team): one visitor could satisfy three conversations in minutes. Now five conversations on two Tunis
    dates, once per term, ten publications per night at most, residual risk stated (ruling r1-8; D12; boundary
    tests 4/5, 1/2, 10/11).
  - Minor (audit): U1 (ten files) and U2 (eight) were too large. Split into U1 contract/settings, U2 terms, U3 store
    protocol and memory, U4 SQL and migrations, U5 outbox; waves re-derived (six waves, no shared file in a wave).
- **Raised and rejected:** none.
- **Could not be checked:** the auditors did not run PostgreSQL, Redis or Celery, and the implementation does not
  exist yet; concurrency of `claim_run` under two workers and the crash-resume paths rest on the named tests.
