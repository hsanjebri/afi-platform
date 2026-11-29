# Dalila: learning loop with checks and undo

- **Issue:** #35
- **Status:** Draft, revision 3 (audit rounds 1 and 2 absorbed; round 2 closed by ruling, no third round)
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_learning`; `platform/modules/dalila_conversation`
  (contract, service, voice path); `platform/app/worker.py`; new `platform/app/dalila_learning_night.py`; new
  `platform/app/evaluation/dalila_score.py`; shared: `platform/pyproject.toml`, `platform/conftest.py`,
  `platform/kernel/tests/test_migrations_all.py`, `.env.example`
- **Plan item:** D1-12 · phase 1 · wave 2
- **Base:** `origin/main` at `7489566`, branch `issue-35-dalila-learning-loop-undo`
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
typed turns only, a store-supplied denominator, a permanent block after undo, and stronger evidence bounds. The
ruling after audit round 2 adds: the full guards outbound scan plus a strict character set, one fenced night-run
claim, a cumulative nightly cap, a fixed call order (outbox, purge, then date and claim), and settings floors.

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
- `modules/dalila_conversation/contract.py:165-169` (`converse_spoken`) passes the contract's own `converse` to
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
  `redact_personal_data` finds personal data only. The full scan is `scan_outbound(OutboundScanRequest(text, task,
  model, clearance, level, ...)) -> OutboundScan(allowed, level, findings, reasons)` (`guards/contract.py:152-179`,
  `:239`); its `FindingKind` (`contract.py:134-136`) covers personal kinds and confidential ones (`amount`,
  `bidder_name`, `confidential_document_id`). A quoted local part (`"alice"@example.test`) gives no personal
  finding, and a short amount (`5dt`) only a confidential one (`guards/scanner.py:125`).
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
| D8 | Night run is **stage, evaluate, promote** (ruling r1-3) under **one fenced global claim** (ruling r2-2). The evaluator is a **required** argument (ruling r1-2). Staged synonyms are visible only to the evaluator and the probe of the run that staged them, never to visitors. | No publication without an evaluation, and recovery from any crash point. | Publish then evaluate then revert: visitors see unevaluated synonyms; a crash loses the baseline. |
| D9 | The evaluator and the night entry point live in `app/` (`app/dalila_learning_night.py`), used by both the worker task and its CLI `python -m app.dalila_learning_night`. The module CLI has no night command. | Modules cannot import `app`; one builder for both callers (ruling r1-2). | A module-level `run-night` with no evaluator (audit blocker). |
| D10 | Audit outbox (ruling r1-4): every decision (published, rejected, withdrawn, night run) is a `decisions` row written in the same transaction as the state change, with its frozen audit event and `audited = false`. Every run, before anything else, replays all unaudited decisions of any date with their dedupe key; undo replays its own at once. | A failed audit write is retried by the next run, whatever its date. | Re-auditing only the current run date. |
| D11 | Undo withdraws the published record and **blocks the term for every concept** (ruling r1-7): never staged or published again, new evidence for it ignored. | Undo must stick. | Blocking only the (term, concept) pair. |
| D12 | Evidence bounds (rulings r1-8, r2-3, r2-5): at least `min_conversations = 5` distinct conversations on at least `min_dates = 2` distinct Tunis dates for the leading concept; share ≥ `min_consistency = 0.8`; at most `max_publications = 10` per Tunis date, cumulative; configuration can only tighten these. | Makes poisoning cost several days and several conversations; caps a bad night. | Three conversations, any day (red-team major). |
| D13 | CLI for undo and listing is the module's own `python -m modules.dalila_learning` (`list`, `undo <id> --by <who>`). | Dalila precedent; keeps `app/cli.py` out. | A subcommand in `app/cli.py`. |
| D14 | Matcher probe: with a given synonym view, every governorate and zone label must resolve to its own concept, every published synonym to its own concept, and no term to two concepts. A failing candidate is rejected `probe_regressed`. | The #18 Dalila sets do not exercise the conversation today, so this is the check that can fail now. | — |

**Term rules** (`terms.py`, pure, shared by capture and night):

- `charset_problem(raw)` (ruling r2-1), on the raw text **before** normalization: after stripping outer spaces, every
  character must be a Latin letter (including accented Latin), an Arabic letter or Arabic diacritic/tatweel, a
  space, an apostrophe (`'` or `’`), a hyphen, or an Arabizi digit `2 3 5 7 8 9` that is part of a word holding at
  least two letters. Anything else (`@`, quotes, dots, commas, slashes, currency signs, other digits, emoji,
  control characters) gives `charset`.
- `normalize_term(text)`: NFKC, `language.contract.normalize_arabic`, casefold, NFKD then drop combining marks,
  NFC, apostrophes and hyphens to spaces, collapse spaces, strip. Mirrors `dalila_ontology/normalize.py:9` (not
  exported), documented as such.
- Bounds after normalization: `MIN_TERM_CHARS = 2` ≤ length ≤ `MAX_TERM_CHARS = 40`; words ≤ `MAX_TERM_WORDS = 4`;
  letters all Latin or all Arabic; an Arabic-script term has no digit; a Latin term holds at most
  `MAX_TERM_DIGITS = 3` Arabizi digits, each next to a letter. Reason codes: `too_short`, `too_long`,
  `too_many_words`, `mixed_script`, `no_script`, `digits`.
- `guards_problem(text)` (ruling r2-1): the **full** outbound scan,
  `guards.scan_outbound(OutboundScanRequest(text=text, task=SCAN_TASK, model=SCAN_MODEL, clearance="public",
  level="public"))`, where `SCAN_TASK` and `SCAN_MODEL` are constants of the module that satisfy
  `EGRESS_TASK_PATTERN` / `EGRESS_MODEL_PATTERN` (`guards/contract.py:85-87`; the implementer reads the patterns
  and picks a value naming this module, such as `dalila_learning` for the task). The text is clean only when
  `findings == []` and `reasons == []`; any personal **or** confidential finding gives `guards_finding`; an
  exception gives `guards_refused`. `scan_outbound` writes no egress record (`record_egress` is a separate call,
  never made here).
- `capture_term(raw) -> str | None`: `charset_problem(raw)`, then `guards_problem(raw)`, then normalize, then
  bounds, then `guards_problem(term)`. Any problem gives `None` and nothing is kept. Never raises. The night re-runs
  bounds and `guards_problem(term)` (the raw text is never stored).

**Settings** (`DALILA_LEARNING_` prefix, `get_dalila_learning_settings()`). The safeguard bounds are floors and
ceilings that configuration can only make stricter (ruling r2-5): `store: db|memory = db`;
`min_conversations: int = 5 (ge 5, le 100)`; `min_dates: int = 2 (ge 2, le 30)`;
`min_consistency: float = 0.8 (ge 0.8, le 1.0)`, compared as `Fraction(str(value))`;
`max_publications: int = 10 (ge 1, le 10)`; `retention_days: int = 30 (ge 2, le 90)`;
`night_hour: int = 3 (ge 0, le 23)`; `night_minute: int = 15 (ge 0, le 59)`; `stale_run_minutes: int = 60 (ge 5,
le 720)`.

**Record statuses.** `synonyms.status` is `staged | published | rejected | withdrawn`. Visitors see `published`
only. A term may have at most one `staged` or `published` record (partial unique index). A term with a
`withdrawn` record is blocked. A staged record carries the `run_id` and `token` of the run that staged it; a
published record carries `published_on`, the Tunis date of the run that promoted it.

**One night run at a time, fenced** (ruling r2-2). A single global lock row `night_lock(id = 1, run_id, token,
claimed_at)` is the only claim, whatever the date. Claiming increments `token` (a takeover always yields a larger
token) and succeeds when `run_id` is null or `claimed_at` is older than `stale_run_minutes`. Every write a run
makes (adopting, staging, settling, finishing, releasing) happens in a transaction that first locks the lock row
(`SELECT ... FOR SHARE` in SQL, the store mutex in memory) and checks that its `token` is still current; otherwise
it raises `Fenced` and writes nothing. Releasing sets `run_id` to null under the same check. The `runs` table keeps
one row per attempt (`run_id`, `run_date`, `token`, status, baseline, report) with a partial unique index on
`run_date` where `status = 'completed'`.

**The night run** (`run_night(*, evaluate, now=None)`, `evaluate: Callable[[Mapping[str, ConceptRef]], Fraction |
None]` receives the synonym view to score against). Every call follows this order (ruling r2-4):

1. Flush the audit outbox: every `decisions` row with `audited = false`, any date, in id order. Done on every call,
   including a completed date, a busy lock and a resume.
2. Purge evidence with `observed_at < now - retention_days`. Also done on every call (idempotent, unfenced).
3. Date check: `run_date` is the Africa/Tunis date of `now` (`zoneinfo`). A completed run for `run_date` → return
   its stored report as `already_ran`.
4. Claim check: claim the global lock. Held by a live claim → `skipped_running`. Otherwise this call gets
   `(run_id, token)` and inserts its `runs` row (`running`).
5. Adopt: staged records left by an earlier, dead run are re-tagged with this run's `run_id` and `token` (fenced),
   keeping the baseline persisted on the run that staged them; if any exist, go to step 11.
6. Aggregate `term_evidence()`. For each term not blocked and not already `staged`/`published`: the leading concept
   (most conversations; a tie is not enough evidence), `n`, its distinct Tunis dates `d`, the denominator `total`.
   Enough evidence: `n >= min_conversations`, `d >= min_dates`, `Fraction(n, total) >= min_consistency`. A term
   with an existing `rejected` record for that concept is skipped. Below the bounds: no record, keeps collecting.
7. Checks, first failure wins, each a reason code recorded as `rejected`: `bounds`, `guards_finding` or
   `guards_refused`, `already_a_label`, `label_collision`, `synonym_collision`, `ontology_collision` (for a zone
   target any IRI other than its own individual; for a governorate any IRI), `probe_regressed` (D14, view =
   published ∪ candidates so far). Transient failures (`ontology_unavailable`, `labels_unavailable`) defer the
   candidate: no record.
8. Cap, cumulative per Tunis date (ruling r2-3): `room = max_publications - published_on(run_date)`. Order the
   passing candidates by `n` descending then term ascending and keep the first `room` (none when `room <= 0`); the
   rest are deferred (no record).
9. `baseline = evaluate(published view)`. `None` → run `deferred`, release, nothing staged, return.
10. Fenced transaction: insert the kept candidates as `staged` (with `run_id`, `token`) and the step-7 rejections as
    `rejected` (each with its decision row), and persist `baseline` (as `"num/den"`) on the run row.
11. `after = evaluate(published ∪ staged-by-this-run view)`: only rows carrying this run's `run_id` and `token`.
    `None` → run `deferred`, release; staged rows stay staged and are adopted by the next call (step 5).
12. Fenced transaction: if `after >= baseline`, this run's staged rows → `published` with `published_on =
    run_date`, but only up to `max_publications - published_on(run_date)` of them (adopted rows promoted on a
    date that already holds publications are trimmed, the rest go back to collecting by being deleted from
    `staged` with no decision); else this run's staged rows → `rejected` with reason `evaluation_regressed`; a
    decision row per settled record.
13. Flush the outbox, write the run-summary decision and flush it, mark the run `completed` with counts, release
    the lock (all fenced except the flushes). Any exception marks the run `failed` (fenced) and releases; `Fenced`
    itself returns `failed` with reason `fenced` and writes nothing more.

**Rules later work will rely on, each with a test:**

- R1. No model is called by the learning loop or the typed matcher (`test_night_run.py::test_no_model_module_imported`,
  `test_typed_match.py::test_typed_match_calls_no_model`).
- R2. Nothing is stored unless `capture_term` accepted it: strict character set before normalization, then the full
  guards scan on the raw text and on the normalized term (`test_terms.py::test_quoted_email_never_captured`,
  `::test_amount_never_captured`, `::test_email_and_titled_name_refused_before_normalization`,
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
- R9. Every decision is audited exactly once, and every call flushes the outbox first, even on a completed date
  (`test_outbox.py::test_unaudited_decision_of_an_earlier_date_is_flushed`,
  `test_night_run.py::test_completed_date_still_flushes_the_outbox`).
- R10. Undo takes effect on the next turn and blocks the term for every concept for good
  (`test_undo.py::test_withdrawn_term_never_staged_again_for_any_concept`, U11 end-to-end).
- R11. At most one concept per staged or published term (`store_cases.py::case_one_live_concept_per_term`).
- R12. A learning failure never breaks a turn (`test_learning_capture.py::test_learning_down_turn_still_answers`).
- R13. Evidence is kept at most `retention_days`, purged on every call, including resumes
  (`test_night_run.py::test_retention_boundary`, `::test_resume_still_purges`).
- R14. At most `max_publications` synonyms are published per Tunis date, across crashes and retries
  (`test_night_run.py::test_publication_cap_boundary`, `::test_crash_after_promotion_never_exceeds_the_cap`).
- R15. Only the current claim writes; the evaluator scores and promotion settles only the current run's staged rows
  (`test_night_run.py::test_overlapping_runners`, `::test_stale_worker_after_takeover_writes_nothing`,
  `store_cases.py::case_fenced_write_refused`).
- R16. Settings cannot weaken the safeguards (`test_settings.py::test_safeguard_floors`).

## Work units

The module code lives in `platform/modules/dalila_learning/` (written `L/` below). Each unit's file list is
exhaustive. "Shared" files are edited at the given lines only.

### U1: module skeleton, contract and settings

- **Module:** `dalila_learning` + registration
- **Depends on:** none
- **Files:** new `L/__init__.py`, `L/contract.py`, `L/settings.py`, `L/tests/__init__.py`, `L/tests/test_settings.py`;
  shared `pyproject.toml:100` (add `"modules.dalila_learning",` after `"modules.dalila_conversation",` in the
  independence list `:85-103`), `conftest.py:52` (add `os.environ["DALILA_LEARNING_STORE"] = "memory"` after the
  `DALILA_CONVERSATION_STORE` line).
- **Change:**
  - `contract.py`: the term constants; `ConceptKind = Literal["governorate", "zone"]`; models (frozen,
    `extra="forbid"`): `ConceptRef(kind, code: int ge 1)` with `key` property and `from_choice_key(key) ->
    ConceptRef | None` (None for `zone:any`, lots, restart, malformed); `Synonym(id, term, concept, status:
    Literal["staged","published","rejected","withdrawn"], reason: str | None, conversations: int, dates: int,
    consistency: str, run_date: date, published_on: date | None, decided_at, withdrawn_at, withdrawn_by)`;
    `NightReport(run_date, status: Literal["completed","already_ran","skipped_running","deferred","failed"],
    published, rejected, deferred, purged, audited: int, reasons: dict[str, int])`; `SynonymView =
    Mapping[str, ConceptRef]`; `EvaluationPort = Callable[[SynonymView], Fraction | None]`. Errors:
    `LearningError`, `Fenced(LearningError)`, `SynonymNotFound`, `NotPublished`, `InvalidActor`, `AuditPending`.
    Functions delegating lazily (import inside the body): `normalize_term`, `capture_term` (to `terms`);
    `record_evidence(term, concept, conversation_ref) -> bool`, `published_synonyms() -> dict[str, ConceptRef]`,
    `list_synonyms(status=None, limit=100)`, `undo(synonym_id, *, by, now=None) -> Synonym`, `use_clock(clock)`,
    `health()` (to `service`); `run_night(*, evaluate: EvaluationPort, now=None) -> NightReport` (to `night`;
    `evaluate` has **no default**); `night_schedule() -> tuple[int, int]`.
  - `settings.py`: as in Approach, the safeguard bounds as `Field(ge=..., le=...)` floors and ceilings (pattern
    `modules/dalila_sources/settings.py`).
- **Tests:** `test_settings.py`: defaults; `test_safeguard_floors`: `min_conversations` 4 refused / 5 accepted,
  `min_dates` 1 refused / 2 accepted, `max_publications` 11 refused / 10 accepted / 0 refused,
  `min_consistency` 0.79 refused / 0.8 accepted / 1.01 refused; `retention_days` 1/2 and 90/91, `night_hour` 23/24,
  `night_minute` 59/60, `stale_run_minutes` 4/5; `night_schedule()` default `(3, 15)` and env override;
  `ConceptRef.from_choice_key` for `governorate:10`, `zone:1`, `zone:any`, `lot:5`, `flow:restart`,
  `governorate:0`, `governorate:x`; `inspect.signature(contract.run_night).parameters["evaluate"].default is
  inspect.Parameter.empty`.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_learning -rs` green.

### U2: term rules

- **Module:** `dalila_learning`
- **Depends on:** U1
- **Files:** new `L/terms.py`, `L/tests/test_terms.py`.
- **Change:** `charset_problem`, `normalize_term`, `bounds_problem`, `guards_problem` (full `scan_outbound`),
  `capture_term`, exactly as under Term rules (character set, raw scan, normalize, bounds, normalized scan).
- **Tests:** `test_quoted_email_never_captured` (`"alice"@example.test` → `None`); `test_amount_never_captured`
  (`5dt` → `None`; also `guards_problem("5dt") == "guards_finding"`, proving the confidential scan runs);
  `test_email_and_titled_name_refused_before_normalization` (synthetic `alice@example.test`, `Mme Alice Martin`);
  character set: `@`, `"`, `.`, `,`, `/`, `$`, `€`, `1`, `0`, `4`, `6`, an emoji, a tab each refused; `'`, `’`,
  `-` accepted; a lone Arabizi digit word (`9`) refused; `sfa9s` accepted; normalization (case, Latin accents,
  harakat and tatweel, apostrophe and hyphen to space); bounds at 1/2 chars, 40/41 chars, 4/5 words; 3/4 Arabizi
  digits; an Arabic term with a digit refused; mixed script refused; `capture_term` never raises (oversize input
  and a guards exception give `None`, the latter via a monkeypatched `scan_outbound`).
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U3: store protocol and memory adapter

- **Module:** `dalila_learning`
- **Depends on:** U1
- **Files:** new `L/store.py`, `L/tests/store_cases.py`, `L/tests/test_store_memory.py`.
- **Change:** `LearningStore` Protocol. Unfenced: `add_evidence(term, concept, conversation_ref, observed_at,
  observed_on) -> bool` (False when the (term, conversation_ref) pair exists or the term is blocked);
  `purge_evidence(before) -> int`; `term_evidence() -> list[TermEvidence]` with `TermEvidence(term,
  total_conversations, by_concept: dict[ConceptRef, ConceptEvidence(conversations, dates)])`;
  `blocked_terms() -> set[str]`; `live() -> dict[str, Synonym]`; `published() -> dict[str, Synonym]`;
  `published_on(day) -> int`; `record_for(term, concept)`; `get(id)`; `list_records(status, limit)`;
  `withdraw(id, by, at, decision) -> Synonym` (one transaction with its decision); `unaudited_decisions()`;
  `mark_audited(decision_id)`; `completed_report(run_date) -> dict | None`.
  Claim and fenced (each takes `claim: Claim(run_id, token)` and raises `Fenced` when the lock row's token is no
  longer `claim.token`): `claim(run_date, now, stale_after) -> Claim | None` (increments the token; None while a
  live claim holds); `adopt_staged(claim) -> str | None` (re-tags orphan staged rows, returns their persisted
  baseline); `stage(claim, records, rejections, decisions, baseline)`; `staged_view(claim) -> dict[str,
  ConceptRef]` (this run's rows only); `settle(claim, publish: bool, room: int, decisions) -> tuple[int, int]`;
  `finish(claim, status, report_json, at)`; `release(claim)`.
  `Decision(id, target, action, at, actor, actor_kind, details, dedupe_key, audited)`. `MemoryLearningStore`
  (dicts + one `threading.Lock` used as the lock row); `store()` factory by `settings.store`, a module-global
  memory instance and `reset()`. `store_cases.py` holds the behavioural cases as functions taking a store, run by
  both adapters' tests.
- **Tests (cases):** `case_conversation_counts_once_per_term` (same conversation resolving the term to A then B:
  A=1, B=0, total=1); `case_disjoint_conversations` (A=4, B=2 from six conversations: total=6); dates per concept;
  blocked term evidence refused; `case_one_live_concept_per_term`; purge keeps a row at exactly `before` and
  deletes one second older; claim: a second claim while live returns None, exactly `stale_after` later still None,
  one second more succeeds with a larger token; `case_fenced_write_refused` (after a takeover every fenced call with
  the old claim raises `Fenced` and changes nothing); `staged_view` excludes rows of another run;
  `settle(room=k)` promotes at most `k`; `published_on` counts by Tunis date; withdraw sets the block; unaudited
  decisions returned across dates.
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U4: SQL adapter and migrations

- **Module:** `dalila_learning`
- **Depends on:** U3
- **Files:** new `L/adapters/__init__.py`, `L/adapters/sql.py`, `L/migrations/dalila_learning_0001_schema.py`,
  `L/migrations/dalila_learning_0002_tables.py`, `L/tests/test_store_sql.py`; shared
  `kernel/tests/test_migrations_all.py:55` (add `"dalila_learning": {"alembic_version", "evidence", "synonyms",
  "decisions", "runs", "night_lock"},` next to the `dalila_sources` entry in `EXPECTED_RELATIONS :33-57`).
- **Change:** tables (`0002` is a frozen copy of `adapters/sql.py`, pattern `dalila_sources_0002`):
  `evidence(id bigserial pk, term varchar(40), kind varchar(16) check in ('governorate','zone'), code int check >
  0, conversation_ref char(32), observed_at timestamptz, observed_on date, unique(term, conversation_ref),
  index(observed_at))`; `synonyms(id bigserial pk, term varchar(40), kind, code, status varchar(16) check in
  ('staged','published','rejected','withdrawn'), reason varchar(64) null, conversations int, dates int,
  consistency varchar(16), run_date date, run_id bigint null, token bigint null, published_on date null,
  decided_at timestamptz, withdrawn_at timestamptz null, withdrawn_by varchar(100) null, unique(term, kind, code),
  check ((status = 'withdrawn') = (withdrawn_at is not null and withdrawn_by is not null)), check ((status =
  'staged') = (run_id is not null and token is not null)))` plus partial unique index `on synonyms(term) where
  status in ('staged','published')` and index on `published_on`; `decisions(id bigserial pk, target varchar(64),
  action varchar(64), at timestamptz, actor varchar(100), actor_kind varchar(16), details jsonb, dedupe_key
  varchar(200) unique, audited boolean default false)`; `runs(run_id bigserial pk, run_date date, token bigint,
  status varchar(16) check in ('running','deferred','completed','failed'), started_at, finished_at null, baseline
  varchar(32) null, report jsonb default '{}')` plus partial unique index `on runs(run_date) where status =
  'completed'`; `night_lock(id smallint pk check (id = 1), run_id bigint null, token bigint not null default 0,
  claimed_at timestamptz null)` seeded with one row by `0002`. `claim` is one `UPDATE night_lock SET token = token +
  1, run_id = :new, claimed_at = :now WHERE id = 1 AND (run_id IS NULL OR claimed_at < :stale) RETURNING token`;
  every fenced method opens a transaction, runs `SELECT token FROM night_lock WHERE id = 1 FOR SHARE`, compares,
  then writes (a takeover's `UPDATE` waits on that share lock, so no write of an old claim can land after it). `0001`
  creates the schema only, `down_revision=None`, no branch label.
- **Tests:** `test_store_sql.py` runs every `store_cases` case on a `temporary_database` after
  `migrations.upgrade` (`pytest.mark.integration`, `skipif(not db_available())`, pattern
  `dalila_semantic/tests/test_state_store.py:12-30`), plus two engines racing `claim` (exactly one wins).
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
- **Depends on:** U2, U3, U5, U6 (its visibility tests call `published_synonyms()`, built in U6)
- **Files:** new `L/night.py`, `L/tests/test_night_checks.py`, `L/tests/test_night_run.py`.
- **Change:** `NightPorts` dataclass with defaults from contracts: `labels() -> dict[ConceptRef, list[str]]`
  (governorates from `dalila_tools.contract.group_lots(by="governorate")` + `governorate_names()` with the fallback
  labels of `dalila_conversation/choices.py:17-30`; zones from `group_lots(by="zone")` with the fallback of
  `choices.py:33-50`), `ontology_match(term) -> list[str]` (`dalila_ontology.contract.match_label` IRIs),
  `zone_iri(code)` (`dalila_ontology.contract.concepts()` by `zone_code`). `run_night(*, evaluate, now=None,
  ports=None, store=None)` follows the thirteen steps of the Approach in that order; `candidates(term_evidence,
  settings) -> list` and `probe(view, labels) -> set[str]` are pure functions. The report holds counts only.
- **Tests:** `test_night_checks.py` (pure): conversations 4/5; dates 1/2; consistency `4/5` passes and `3/4` fails
  at 0.8, overlapping vs disjoint evidence; a tie for the lead is not enough; each reason code (`bounds`,
  `guards_finding`, `already_a_label`, `label_collision` for another governorate and for a zone,
  `synonym_collision`, `ontology_collision` zone own IRI allowed / other refused, governorate any IRI refused,
  `probe_regressed`); `ontology_unavailable` and `labels_unavailable` defer. `test_night_run.py`:
  `test_run_night_requires_an_evaluator`; `test_unavailable_evaluator_defers_and_retries`; after-score `None`:
  staged stay staged, the next call (a later date) adopts them, keeps the persisted baseline and does not re-score
  it; `after == baseline` publishes; `after < baseline` rejects this run's staged rows as `evaluation_regressed`;
  the evaluator's second call receives exactly this run's staged rows; `test_staged_synonym_invisible_to_visitors`;
  `test_publication_cap_boundary` (10 candidates all published, 11 → 10 and 1 deferred, ordered by conversations
  then term); `test_crash_after_promotion_never_exceeds_the_cap` (11 eligible, 10 promoted, crash before
  `finish`; a retry the same date publishes 0; the next date may publish the eleventh);
  `test_second_run_same_tunis_date_writes_nothing`; `test_completed_date_still_flushes_the_outbox` (an undo whose
  audit failed after the date completed is flushed by a later call the same date); `test_resume_still_purges`
  (repeated `None` after-scores across dates: evidence past retention is purged on each call);
  `test_retention_boundary`; `test_overlapping_runners` (a second call while the first holds the claim, injected
  between staging and evaluation, returns `skipped_running`, writes nothing, and the first run's evaluator and
  promotion see only its own rows); `test_stale_worker_after_takeover_writes_nothing` (the first run stalls past
  `stale_run_minutes`, a second run takes over and completes; the first run's next fenced write raises `Fenced`,
  it returns `failed`/`fenced`, and no row it staged or settled changes); crash injected after staging and after
  promotion: the next call completes without duplicate records or audits; `test_every_decision_audited_once`; a
  blocked term with enough evidence is never staged; `test_no_model_module_imported`.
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
- **Files:** `modules/dalila_conversation/contract.py` (`DialogueState :33-44`; `converse_spoken :165-169`),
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

A unit whose tests call another unit's code waits for that unit's wave (ruling r2-6).

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, settings and the two registration lines; everything imports it |
| 2 | U2, U3 | Both need U1 only; `terms.py` vs `store.py`, no shared file |
| 3 | U4, U5 | Both need U3 only; SQL adapter, migrations and `test_migrations_all.py` vs `outbox.py` |
| 4 | U6 | Needs U2, U3, U5; `service.py` and its tests |
| 5 | U7, U8, U9 | U7 needs U6 (`published_synonyms` in its tests), U8 needs U6 (module `__main__`), U9 needs U6 (conversation files only); `night.py` vs `__main__.py` vs `dalila_conversation/*`, no shared file |
| 6 | U10, U11 | U10 needs U7 (`app/` night entry, worker, `.env.example`); U11 needs U7 and U9 (one new test file and the README); no shared file |

Shared files and their single owner: `pyproject.toml`, `conftest.py` (U1); `kernel/tests/test_migrations_all.py`
(U4); `modules/dalila_conversation/contract.py` (U9); `app/worker.py`, `.env.example` (U10). Not touched:
`app/api.py`, `app/access.py`, `app/tests/test_access.py`, `app/cli.py`.

## Test strategy

Three points of truth: this plan (rules R1-R16, the thirteen night steps, the boundaries), the tests named per unit,
the code. Every threshold has a test on both sides of its edge: conversations 4/5, dates 1/2, consistency 0.75/0.8,
publications 10/11 (cumulative across a crash), settings floors 4/5, 1/2, 11/10, term length 1/2 and 40/41, words 4/5, digits 3/4, retention, stale window, Tunis midnight,
`by` length 100/101, every settings bound. Crash points (after staging, after promotion, during audit) are
injected by a store wrapper that raises once; overlap and takeover are driven by an evaluator callback that
starts a second `run_night` or advances the clock past `stale_run_minutes`. The done-when (U11) runs through contracts with an injected clock.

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
- Crash after staging, after promotion, or while auditing: the next call (any date) resumes from persisted state;
  the cap still holds for the date (R14).
- Two workers at once, or a worker that stalls past the stale window: one claim wins; the other writes nothing
  (R15).
- A call on a completed date: flushes the outbox and purges, then returns `already_ran`.
- Undo while a run is between staging and promotion: undo refuses `staged` (`NotPublished`); undo of a published
  term during a run blocks it, and the run never stages a blocked term.
- Tunis midnight: a run at 23:30 UTC belongs to the next Tunis date; evidence dates use the same rule.

## Project rules

- **Numbers from code.** Counts, shares, thresholds, dates and the cap are computed in `night.py` / `terms.py`; no
  model is called anywhere in the loop or the typed matcher (R1).
- **Humans decide.** Adding a synonym is not an award, approval, signature, notification or payment (scope
  ruling 5); action names avoid the validation-requiring verbs. A person can undo at any time, and undo is final.
- **Data protection.** A strict character set, then the full guards outbound scan (personal and confidential) on
  the raw text and the normalized term, before anything is kept (R2); only a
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

### Round 2 (Codex `gpt-6.1-sol`, effort `max`), the final round

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Closed by:** the coordinator's binding "Ruling after audit round 2" on the issue. Each finding has a definite
  fix, so the ruling closes round 2 **without a third Codex round**; the spec audit after the build checks each fix
  against its named test.
- **Raised and fixed:**
  - Blocker (red team): capture admitted sensitive data: `"alice"@example.test` gives no personal finding, and
    `5dt` passes the personal checks though the full scanner calls it confidential. Now a strict character set is
    checked on the raw text before normalization, and `guards_problem` is the full `scan_outbound` (personal and
    confidential) on the raw text and the normalized term (ruling r2-1; Term rules; U2 tests
    `test_quoted_email_never_captured`, `test_amount_never_captured`).
  - Blocker (both): promotion was not tied to the evaluated batch; claims were per date and staging was global. Now
    one global lock row with a fencing token that grows on every takeover; staged rows carry `run_id` and `token`;
    the evaluator and `settle` see only the current run's rows; every run write is fenced and a stale worker writes
    nothing (ruling r2-2; R15; U3 `case_fenced_write_refused`, U4 claim race, U7 `test_overlapping_runners`,
    `test_stale_worker_after_takeover_writes_nothing`).
  - Major (both): a crash after promotion let a retry exceed the cap. The cap is now cumulative per Tunis date
    (`published_on`), applied at selection and again at promotion (ruling r2-3; R14;
    `test_crash_after_promotion_never_exceeds_the_cap`).
  - Major (both): staged recovery skipped retention, and a completed date skipped the outbox. Every call now runs
    outbox flush, then purge, then the date and claim checks, also on completed dates and resumes (ruling r2-4;
    night steps 1-4; R9, R13; `test_completed_date_still_flushes_the_outbox`, `test_resume_still_purges`).
  - Major (both): settings could weaken the safeguards. `min_conversations ge 5`, `min_dates ge 2`,
    `max_publications le 10`, and `min_consistency ge 0.8` (same principle) (ruling r2-5; R16;
    `test_safeguard_floors`).
  - Major/minor (both): U7's tests called U6's `published_synonyms()` in the same wave. U7 now depends on U6 and
    the waves are re-derived: six waves, U6 alone in wave 4, U7 with U8 and U9 in wave 5, U10 with U11 in wave 6
    (ruling r2-6).
- **Raised and rejected:**
  - Minor (audit): U1 (seven files) and U4 (six) exceed the five-file target. Kept: in U1 two of the seven are a
    one-line registration in `pyproject.toml` and `conftest.py` and one is an empty `tests/__init__.py`; in U4 one
    is an empty `adapters/__init__.py` and one a single dict line in `test_migrations_all.py`. Splitting them would
    add waves without lowering what an implementer has to read.
- **Could not be checked:** the implementation does not exist yet; SQL locking under real concurrency, crash
  recovery and Celery behaviour rest on the named tests (U3/U4 store cases, the U4 claim race, the U7 crash and
  takeover tests). The auditors ran the existing import-boundary checks and read-only synthetic guards probes only.
