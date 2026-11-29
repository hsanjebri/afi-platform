# Dalila: learning loop with checks and undo

- **Issue:** #35
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_learning`; `platform/modules/dalila_conversation`
  (contract and service); `platform/app/worker.py`; new `platform/app/evaluation/dalila_score.py`; shared:
  `platform/pyproject.toml`, `platform/conftest.py`, `platform/kernel/tests/test_migrations_all.py`, `.env.example`
- **Plan item:** D1-12 · phase 1 · wave 2
- **Base:** `origin/main` at `03bf735`, branch `issue-35-dalila-learning-loop-undo`
- **Date:** 2026-11-29

All paths below are relative to `platform/` unless they start with `docs/`, `eval/` or `.env`.

## Context

Dalila's guided conversation offers buttons at each step (governorate, zone, area, ranked lots). A visitor who
types a word instead of clicking gets the buttons again; if the visitor then clicks one, the pair "what was typed"
and "what was chosen" is deterministic evidence that the word means that option. Issue #35 turns that evidence
into learned synonyms: collected anonymously, checked automatically in code, published at a nightly worker run,
audited, and undoable at once.

The scope ruling on the issue binds this plan: synonyms only, of existing concepts; candidates are terms the
conversation did not match and the visitor then resolved with a button; no model writes or picks a synonym;
automatic checks (evidence threshold, no collision, guards clean, length and script bounds, the Dalila evaluation
set does not regress); automatic publication at a nightly job on the Africa/Tunis clock, safe to run twice; every
publication and rejection audited; undo through the contract and a CLI with `--by`, audited, effective on the next
turn. The admin console (#39) and web screens are out of scope.

Done when: a synonym learned at night is understood the next day and can be undone. This is one end-to-end test
with an injected clock (U8).

## Current state

- `modules/dalila_conversation/service.py:214-241` (`_turn`): typed text outside the `area` step always returns
  `_question(state, conversation_id, "restate")` (`:227-228`); the text is not matched to any option and is
  dropped. At `area`, `parse.read_area` reads a number. A button arrives as `request.choice`, a key such as
  `governorate:10` or `zone:1`, found among the offered options by key equality (`:233-235`).
- `modules/dalila_conversation/contract.py:86-100` (`ConverseRequest`): a turn holds exactly one of `text` or
  `choice` (validator at `:96`). So the unmatched text and the later choice are never in one request.
- `modules/dalila_conversation/contract.py:33-44` (`DialogueState`): frozen, `extra="forbid"`, strict, docstring
  "codes and references only, no text and no visitor word". The store keeps only this state, in Redis with an idle
  TTL of 1800 s (`settings.py`, `store.py`, `memory.py:170` keys `"{device_id}:{conversation_id}"`).
- `modules/dalila_conversation/spoken.py:31-76`: the only text-to-button matching, for voice transcripts, fuzzy
  (`MATCH_THRESHOLD=0.8`) against the offered buttons' fr/ar labels. An unmatched transcript enters `_turn` as
  `text` (`spoken.py:105-119`).
- `modules/dalila_conversation/choices.py:17-55`: governorate buttons are `governorate:<code>` labelled from
  `dalila_tools.governorate_names()` (fallback `Gouvernorat N` / `ولاية N`); zone buttons are `zone:<code>`
  labelled from `group_lots(by="zone", governorate_id=...)` names, plus `zone:any`; lots are `lot:<id>`; restart is
  `flow:restart` (`:58-60`).
- dalila_conversation imports neither `dalila_ontology` nor `dalila_semantic` (no hit in the module). Ontology
  matching is `dalila_ontology.contract.match_label` (`contract.py:157`): SPARQL on `skos:hiddenLabel` built at
  graph build (`graph.py:152-160`), exact equality after `normalize_label` (`normalize.py:9`, not exported by the
  contract). Zones are ontology individuals (`zone/<code>`); governorates are only a class.
- `modules/dalila_ontology/vocabulary.py:121-143`: a normalized label may belong to one resource only per variety;
  there is no length or script check.
- `modules/guards/contract.py:221`: `redact_personal_data(text, known_names=None) -> RedactionResult(text, removed)`,
  pure (no store), raises `GuardsRefused` on oversize input.
- `modules/audit/contract.py:190`: `record(AuditEvent)`; `dedupe_key` makes a repeated record return the stored
  entry. `details` keys in `FORBIDDEN_DETAIL_KEYS` (`contract.py:20`: name, phone, note, comment, message, ...) are
  refused; action names ending in `.confirmed`/`.approved`/... require a `validation` (`requires_validation`).
- `app/worker.py:22-29`: Celery, `celery.conf.timezone = "Africa/Tunis"`, hard-coded crontabs; tasks lazy-import a
  module contract and return counts (`:149-154` `dalila_sources.read_sources`). `app/worker.py:18,135` already reads
  a module's settings at import (`get_watch_settings`).
- `app/evaluation/runner.py:273` `run(corpus, *, mode, self_test, product_adapters)` and `loader.py:285`
  `load_all()`: the Dalila sets `eval/dalila/fact_exact/*.yaml` and `eval/dalila/no_answer/*.yaml` are scored only
  by `SelfTestAdapter` (`adapters.py`); no Dalila product adapter exists. Modules may not import `app`
  (import-linter, `pyproject.toml` ~`:121`).
- `app/cli.py:257-345`: argparse, `--by` pattern at `:298`. Dalila modules ship their own CLI as
  `modules/<m>/__main__.py` (`dalila_ontology/__main__.py`: exit 0/1/2, reason codes only).
- Tests: `conftest.py:20-52` forces memory stores by environment; DB tests use `kernel.testing.temporary_database`
  plus `skipif(not db_available())` (`modules/dalila_semantic/tests/test_state_store.py:12-30`); worker jobs have
  one wiring test each (`app/tests/test_dalila_sources_wiring.py:63-68`); `kernel/tests/test_migrations_all.py:33-57`
  lists expected tables per schema; CI runs Postgres and Redis and forbids skips other than `afi_data`/`dalila_dump`.
- Clocks are injected per function (`dalila_sources/service.py:226` `now: Callable[[], datetime]`); no kernel clock.

**What does not exist**

- No capture of the (typed term, chosen option) pair; no pending term anywhere.
- No typed-text matching at the governorate and zone steps, not even against the button labels.
- No synonym store, no learned label, no runtime label extension in dalila_ontology.
- No module named `dalila_learning`; no "already ran today" key for worker jobs; no env-configurable beat time.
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
| D1 | New module `modules/dalila_learning`, schema `dalila_learning`, tables `evidence`, `synonyms`, `runs`. | Own schema and migrations; one owner of retention, checks and undo. | Writing into `labels.yaml` / the triple store: needs a full graph rebuild and has no undo. |
| D2 | dalila_conversation matches typed text at the governorate and zone steps, in this order: (1) exact normalized equality with an **offered** option's fr or ar label; (2) exact normalized equality with a **published** learned synonym whose concept is among the offered options. One match moves the flow as if that button had been clicked; zero or several matches restate. | "Understood" needs a matcher in the typed path. Matching labels first keeps the loop from learning the button labels themselves. Exact equality keeps it deterministic. | Fuzzy matching (as `spoken.py`): would turn near-misses into silent choices; out of scope. |
| D3 | Capture: an unmatched typed text at the governorate or zone step that passes `capture_term` (normalized, bounds, guards clean) is kept in `DialogueState.pending_term` with `pending_step`. If the very next accepted choice is at the same step and is a learnable option, the conversation calls `dalila_learning.contract.record_evidence(term, concept, conversation_ref)`. Every other transition clears the pending fields. | The pair spans two requests; the state is the only per-conversation memory. Only a cleaned, bounded term is held, for the idle TTL. | A DB write on every unmatched turn: hot path cost for evidence that is usually never resolved. |
| D4 | `conversation_ref` is the first 32 hex chars of SHA-256 of the conversation id. One evidence row per (term, concept, conversation_ref). | Counts of distinct conversations without keeping the id. | Counting devices: device ids are client-made, no stronger. |
| D5 | Dependency direction is one way: dalila_conversation → dalila_learning contract. dalila_learning reads labels from `dalila_tools.contract`, ontology labels from `dalila_ontology.contract`, guards and audit from their contracts. It never imports dalila_conversation. | No contract cycle. | Learning reading the pairs back from the conversation's contract: creates a conversation ↔ learning cycle. |
| D6 | Proposals are computed in code: per term, the leading concept's distinct conversations `n` and the share `n / total` across all concepts the term was resolved to. | Ruling 3. No model call anywhere in the module. | — |
| D7 | Publication is automatic at the night run when every check passes; a published synonym is read by the conversation on every typed turn that needs it, with no cache. | "Learned at night, understood the next day"; "undo effective on the next turn". | A cache with invalidation: more moving parts for a tiny table. |
| D8 | Undo sets the record to `withdrawn` (never deleted). A withdrawn or rejected (term, concept) pair is never published again automatically. | Undo must stick; the next night must not republish what a person withdrew. | Re-learning after undo: would silently override the person. |
| D9 | CLI is the module's own `python -m modules.dalila_learning` (`list`, `run-night`, `undo <id> --by <who>`). | Dalila precedent (`dalila_ontology/__main__.py`); keeps `app/cli.py` out of a conflict-prone file. | A subcommand in `app/cli.py`. |
| D10 | Evaluation gate: the night run takes an injected `evaluate: Callable[[], Fraction | None]`; the worker task builds it from `app.evaluation` over the Dalila sets. Score before publishing and after; if after < before, this run's publications are reverted to `rejected` with reason `evaluation_regressed`. `None` (unavailable) defers the whole batch. In addition, a deterministic **matcher probe** runs in the module (D11). | Modules cannot import `app`; injection is the only clean direction. | Moving the runner into a module: rewrites #18. |
| D11 | Matcher probe: with published ∪ new synonyms, every governorate and zone label must still resolve to its own concept, every previously published synonym must still resolve to its own concept, and no term may resolve to two concepts. A failing candidate is rejected with `probe_regressed`. | The #18 Dalila sets do not exercise the conversation today (see Risks), so this is the check that can actually fail. | — |

**The night run** (`run_night(now)`), in order:

1. `run_date` is the Africa/Tunis calendar date of `now` (`zoneinfo`, Tunis is UTC+1 all year).
2. Claim the run: insert `runs(run_date, status=running)`. If a row exists with `completed`, return its stored
   report with status `already_ran` and write nothing. If it exists with `running` and started less than
   `stale_run_minutes` ago, return `skipped_running`. A `failed` or stale `running` row is taken over.
3. Purge evidence with `observed_at < now - retention_days`.
4. Aggregate: for each term, the concept with the most distinct conversations (`n`), and `total` distinct
   conversations for that term over all concepts. Ties for the lead are not enough evidence.
5. Skip a term already published (any concept) and a (term, leading concept) pair that already has a record.
6. Enough evidence: `n >= min_conversations` and `Fraction(n, total) >= min_consistency`. Below: no record, no
   audit, the term keeps collecting.
7. Checks, first failure wins, each a reason code: `bounds` (length, words, script, digits, re-checked),
   `personal_data` (guards removed something) or `guards_refused`, `already_a_label` (equals a label of its own
   concept), `label_collision` (equals a label of another governorate or zone), `synonym_collision` (published for
   another concept), `ontology_collision` (`match_label` returns any IRI other than the target zone's individual;
   for a governorate, any IRI), `probe_regressed`.
   Transient failures (`ontology_unavailable`, `labels_unavailable`) defer the candidate: no record, retried next
   night.
8. If `evaluate` is given: `before = evaluate()`; `None` defers every candidate (`evaluation_unavailable`).
9. Publish the passing candidates and record the rejected ones (status `rejected`, reason) in one transaction.
10. If `evaluate` is given: `after = evaluate()`; if `after is None or after < before`, set this run's new
    publications to `rejected`, reason `evaluation_regressed`.
11. Audit every record of this `run_date` (idempotent by `dedupe_key`), then a run summary; mark the run
    `completed` with counts only. Any exception marks the run `failed` (retried by the next invocation).

**Rules later work will rely on, each with a test:**

- R1. No model is called by the learning loop or by the typed matcher (test: the module never imports
  `modules.inference` / `modules.agent`, and the conversation's typed match makes zero agent calls,
  `test_typed_match.py::test_typed_match_calls_no_model`).
- R2. Nothing is stored unless `capture_term` accepted it: normalized, within bounds, and guards removed nothing
  (`test_capture.py::test_term_with_phone_is_never_kept`, `test_learning_capture.py::test_pending_term_cleared_*`).
- R3. A pending term never survives a step change, a restart or a resolution
  (`test_learning_capture.py::test_pending_term_cleared_on_*`).
- R4. One conversation counts once per (term, concept) (`test_evidence.py::test_same_conversation_counts_once`).
- R5. A night run is idempotent per Tunis date: a second run the same date writes nothing and returns
  `already_ran` (`test_night_run.py::test_second_run_same_tunis_date_writes_nothing`).
- R6. Every publication, rejection and withdrawal has exactly one audit entry, and audit `details` hold only the
  term, the concept, counts and reason codes (`test_night_run.py::test_every_decision_audited_once`,
  `test_undo.py::test_undo_is_audited_with_the_actor`).
- R7. Undo takes effect on the next turn and is never reverted by a later night
  (`test_undo.py::test_withdrawn_pair_never_republished`, U8 end-to-end).
- R8. At most one concept per published term (partial unique index; `test_store_*::test_one_published_concept_per_term`).
- R9. A learning failure never breaks a turn: `record_evidence` / `published_synonyms` errors are caught in the
  conversation, the turn proceeds as if nothing was learned (`test_learning_capture.py::test_learning_down_turn_still_answers`).
- R10. Evidence is kept at most `retention_days` (`test_night_run.py::test_retention_boundary`).

**Term rules** (`terms.py`, pure, shared by capture and night):

- `normalize_term(text)`: NFKC, `language.contract.normalize_arabic`, casefold, NFKD then drop combining marks,
  NFC, every non-alphanumeric char to a space, collapse spaces, strip. A copy of `dalila_ontology/normalize.py:9`
  (not exported), documented as such.
- Bounds after normalization: `MIN_TERM_CHARS = 2` ≤ length ≤ `MAX_TERM_CHARS = 40`; words ≤ `MAX_TERM_WORDS = 4`;
  letters all Latin or all Arabic (one script); an Arabic-script term has no digit; a Latin term may hold digits
  (Arabizi) only from `235789`, at most `MAX_TERM_DIGITS = 3`, each next to a letter, and at least two letters.
  Reason codes: `too_short`, `too_long`, `too_many_words`, `mixed_script`, `no_script`, `digits`.
- `guards_problem(term)`: `personal_data` when `redact_personal_data(term).removed` is non-empty;
  `guards_refused` on `GuardsRefused`.
- `capture_term(raw) -> str | None`: the normalized term when it has no bounds or guards problem, else `None`.
  Never raises. Matching uses the raw typed text (before the conversation's Arabizi conversion).

**Settings** (`DALILA_LEARNING_` prefix, pydantic-settings, `get_dalila_learning_settings()`):
`store: db|memory = db`; `min_conversations: int = 3 (ge 2, le 50)`; `min_consistency: float = 0.8 (ge 0.5, le 1.0)`,
compared as `Fraction(str(value))`; `retention_days: int = 30 (ge 1, le 90)`; `night_hour: int = 3 (ge 0, le 23)`;
`night_minute: int = 15 (ge 0, le 59)`; `stale_run_minutes: int = 60 (ge 5, le 720)`.

## Work units

The module code lives in `platform/modules/dalila_learning/` (written `L/` below). Each unit's file list is
exhaustive.

### U1: module foundation, contract, term rules

- **Module:** `dalila_learning` (+ shared registration)
- **Depends on:** none
- **Files:** new `L/__init__.py`, `L/contract.py`, `L/settings.py`, `L/terms.py`, `L/audit_events.py`,
  `L/tests/__init__.py`, `L/tests/test_terms.py`, `L/tests/test_settings.py`; shared `pyproject.toml:84-97`
  (add `"modules.dalila_learning",` after `"modules.dalila_conversation",` at `:95`), `conftest.py:50-53` (add
  `os.environ["DALILA_LEARNING_STORE"] = "memory"` after the `DALILA_CONVERSATION_STORE` line `:52`).
- **Change:**
  - `contract.py`: constants above; `ConceptKind = Literal["governorate", "zone"]`; models (frozen, `extra="forbid"`):
    `ConceptRef(kind, code: int ge 1)` with `key` property (`"governorate:10"`) and `from_choice_key(key) ->
    ConceptRef | None` (None for `zone:any`, lots, restart, malformed); `Synonym(id, term, concept, status:
    Literal["published","rejected","withdrawn"], reason: str | None, conversations: int, consistency: str
    ("n/total"), run_date: date, decided_at, withdrawn_at, withdrawn_by)`; `NightReport(run_date, status:
    Literal["completed","already_ran","skipped_running","failed"], published, rejected, deferred, purged:
    int, reasons: dict[str, int])`; `EvaluationPort = Callable[[], Fraction | None]`.
    Errors: `LearningError`, `SynonymNotFound`, `NotPublished`, `InvalidActor`, `LearningUnavailable`.
    Functions delegating lazily (import inside the function body): `normalize_term`, `capture_term` (to
    `terms`); `record_evidence(term, concept, conversation_ref) -> bool`, `published_synonyms() -> dict[str,
    ConceptRef]`, `list_synonyms(status=None, limit=100) -> list[Synonym]`, `undo(synonym_id, *, by, now=None) ->
    Synonym`, `use_clock(clock)` context manager, `health() -> ModuleHealth` (to `service`, built in U3);
    `run_night(*, now=None, evaluate=None) -> NightReport` (to `night`, built in U4); `night_schedule() ->
    tuple[int, int]` (from settings).
  - `settings.py`: as in Approach; `REPO_ROOT / ".env"`, `extra="ignore"`, `env_ignore_empty=True`, `lru_cache`
    getter (pattern `modules/dalila_sources/settings.py`).
  - `terms.py`: `normalize_term`, `bounds_problem(term) -> str | None`, `guards_problem(term) -> str | None`,
    `capture_term(raw) -> str | None`, as specified under Term rules.
  - `audit_events.py`: `published(s)`, `rejected(s)`, `withdrawn(s, by, at)`, `run_summary(report, at)`, each
    calling `modules.audit.contract.record` with actions `dalila_learning.synonym.published`,
    `.rejected`, `.withdrawn`, `dalila_learning.night_run`; `actor="dalila_learning.night"`, `actor_kind="system"`
    except withdrawn (`actor=by`, `actor_kind="user"`); `target=f"synonym:{id}"` or `f"night_run:{run_date}"`;
    `dedupe_key=f"dalila_learning:{verb}:{id}"` / `f"dalila_learning:night_run:{run_date}"`; `details` keys only
    `term`, `concept`, `conversations`, `consistency`, `reason`, `checks`, counts. No issue number in code.
- **Tests:** `test_terms.py`: normalization (case, Latin accents, Arabic harakat/tatweel, punctuation, spaces);
  bounds at `1`/`2` chars, `40`/`41` chars, `4`/`5` words; `sfa9s` accepted (Arabizi), `9999` refused (`digits`),
  3 vs 4 digits, digit not next to a letter refused, Arabic term with a digit refused, Latin+Arabic refused
  (`mixed_script`), punctuation-only refused (`no_script` / `too_short`); a term holding a phone number and a
  term holding an email give `personal_data`; `capture_term` returns `None` for each refusal and never raises
  (including oversize input). `ConceptRef.from_choice_key` for `governorate:10`, `zone:1`, `zone:any`, `lot:5`,
  `flow:restart`, `governorate:0`, `governorate:x`. `test_settings.py`: defaults; `min_conversations` 1 refused /
  2 accepted; `min_consistency` 0.49 refused / 0.5 and 1.0 accepted; `night_hour` 23 accepted / 24 refused;
  `night_minute` 59 / 60; `retention_days` 0 / 1 / 90 / 91; `night_schedule()` returns `(3, 15)` by default and
  follows env vars.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_learning -rs` green.

### U2: store, migrations, SQL and memory adapters

- **Module:** `dalila_learning`
- **Depends on:** U1
- **Files:** new `L/store.py`, `L/adapters/__init__.py`, `L/adapters/sql.py`,
  `L/migrations/dalila_learning_0001_schema.py`, `L/migrations/dalila_learning_0002_tables.py`,
  `L/tests/test_store_memory.py`, `L/tests/test_store_sql.py`; shared `kernel/tests/test_migrations_all.py:33-57`
  (add `"dalila_learning": {"alembic_version", "evidence", "synonyms", "runs"},`).
- **Change:**
  - `store.py`: `LearningStore` Protocol: `add_evidence(term, concept, conversation_ref, at) -> bool` (False on
    duplicate); `purge_evidence(before) -> int`; `evidence_counts() -> list[tuple[str, ConceptRef, int]]` (distinct
    conversations); `record_for(term, concept) -> Synonym | None`; `published() -> dict[str, Synonym]`;
    `insert_records(list[NewRecord]) -> list[Synonym]` (one transaction; a second published concept for a term
    raises `LearningError`); `set_status(ids, status, reason)`; `withdraw(id, by, at) -> Synonym`;
    `get(id)`; `list_records(status, limit)`; `records_of_run(run_date)`; `claim_run(run_date, now,
    stale_after) -> Literal["claimed","done","running"]`; `finish_run(run_date, status, report_json, at)`;
    `run_report(run_date) -> dict | None`. `MemoryLearningStore` (dicts + `threading.Lock`); `store()` factory by
    `settings.store`, a module-global memory instance and `reset()` for tests.
  - Tables (`0002`, frozen copy of `adapters/sql.py`, pattern `dalila_sources_0002`): `evidence(id bigserial pk,
    term varchar(40) not null, kind varchar(16) check in ('governorate','zone'), code int check > 0,
    conversation_ref char(32), observed_at timestamptz not null, unique(term, kind, code, conversation_ref),
    index(observed_at))`; `synonyms(id bigserial pk, term varchar(40), kind, code, status varchar(16) check in
    ('published','rejected','withdrawn'), reason varchar(64) null, conversations int, consistency varchar(16),
    run_date date, decided_at timestamptz, withdrawn_at timestamptz null, withdrawn_by varchar(100) null,
    unique(term, kind, code), check (status = 'withdrawn') = (withdrawn_at is not null and withdrawn_by is not
    null))` plus partial unique index `on synonyms(term) where status = 'published'`; `runs(run_date date pk,
    status varchar(16) check in ('running','completed','failed'), started_at timestamptz, finished_at timestamptz
    null, report jsonb not null default '{}')`. `0001` creates the schema only, `down_revision=None`, no branch
    label (pattern `dalila_sources_0001`).
  - `adapters/sql.py`: SQLAlchemy Core over `kernel.db.get_engine()`; `claim_run` uses
    `INSERT ... ON CONFLICT DO NOTHING` then a `SELECT ... FOR UPDATE` to decide claimed / done / running / take
    over a stale or failed row.
- **Tests:** the same behavioural suite on both adapters (memory always; SQL under `pytest.mark.integration` +
  `skipif(not db_available())`, `temporary_database` + `migrations.upgrade`, pattern
  `dalila_semantic/tests/test_state_store.py:12-30`): duplicate evidence returns False;
  `purge_evidence(before)` deletes strictly older rows and keeps a row at exactly `before`;
  `test_one_published_concept_per_term`; withdraw sets both fields; `claim_run` claimed → done after finish →
  running within stale window → claimed after `stale_after` (boundary: exactly `stale_after` is still running,
  one second more is taken over) → a failed row is taken over.
- **Done when:** `pytest modules/dalila_learning kernel/tests/test_migrations_all.py -rs` green with a database.

### U3: capture, evidence, lookup and undo

- **Module:** `dalila_learning`
- **Depends on:** U1, U2
- **Files:** new `L/service.py`, `L/tests/test_capture.py`, `L/tests/test_evidence.py`, `L/tests/test_undo.py`.
- **Change:** `service.py` implements the contract functions delegated to it in U1:
  - `record_evidence(term, concept, conversation_ref)`: re-normalizes; refuses (returns False, stores nothing) if
    the normalized value differs from `term`, `capture_term` refuses it, or `conversation_ref` is not 32 lowercase
    hex; else `store().add_evidence(..., at=_now())`.
  - `published_synonyms()`: `{term: concept}` from `store().published()`; no cache.
  - `undo(id, *, by, now)`: `by` stripped, 1..100 chars, no control characters, else `InvalidActor`
    (pattern `dalila_sources/review.py check_reviewer`); unknown id `SynonymNotFound`; status `rejected`
    `NotPublished`; status `withdrawn`: re-record the audit (same dedupe key) and return the record unchanged;
    `published`: `withdraw` then `audit_events.withdrawn`. If the audit write fails, raise `LearningError` (the
    withdrawal stands; a repeat call re-audits).
  - `list_synonyms`, `health` (store reachable), `use_clock(clock)` swapping the module clock `_now` for the
    duration of a `with` block; `_now` defaults to `datetime.now(UTC)`.
- **Tests:** `test_capture.py::test_term_with_phone_is_never_kept` (via `record_evidence`),
  `test_record_refuses_unnormalized_term`, `test_record_refuses_bad_conversation_ref`;
  `test_evidence.py::test_same_conversation_counts_once`, `test_two_conversations_count_twice`, timestamp comes
  from the injected clock; `test_undo.py`: `test_undo_withdraws_and_lookup_drops_it_at_once`,
  `test_undo_is_audited_with_the_actor` (actor = `by`, `actor_kind="user"`, details keys allowed),
  `test_undo_unknown_id`, `test_undo_rejected_refused`, `test_undo_twice_is_idempotent_one_audit_entry`, `by` blank
  / 100 chars accepted / 101 chars refused / with a newline refused.
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U4: night run, checks and publication

- **Module:** `dalila_learning`
- **Depends on:** U1, U2
- **Files:** new `L/night.py`, `L/tests/test_night_checks.py`, `L/tests/test_night_run.py`.
- **Change:** `night.py`: `NightPorts` dataclass with defaults built from contracts: `labels() ->
  dict[ConceptRef, list[str]]` (governorates from `dalila_tools.contract.group_lots(by="governorate")` +
  `governorate_names()` with the same fallback labels as `dalila_conversation/choices.py:17-30`; zones from
  `group_lots(by="zone")` names fr/ar with the fallback of `choices.py:33-50`), `ontology_match(term) ->
  list[str]` (IRIs, `dalila_ontology.contract.match_label`), `zone_iri(code) -> str | None`
  (`dalila_ontology.contract.concepts()` by `zone_code`), `audit` (the `audit_events` functions).
  `run_night(*, now=None, evaluate=None, ports=None, store=None) -> NightReport` follows the eleven steps of the
  Approach exactly, with `probe(published, new, labels) -> set[term]` (D11) as a pure function. Counts only in
  the returned report; never a term.
- **Tests:** `test_night_checks.py` (pure functions, fake ports): evidence boundaries `n = min_conversations - 1`
  not enough / `n = min_conversations` publishes; consistency `4/5 = 0.8` publishes, `3/4 = 0.75` does not,
  `1.0` with `min_consistency=1.0` publishes; tie for the lead not enough; each check's reason code: `bounds`,
  `personal_data`, `already_a_label`, `label_collision` (another governorate's label, a zone's label),
  `synonym_collision`, `ontology_collision` (zone target: own individual allowed, another IRI refused; governorate
  target: any IRI refused), `probe_regressed`; `ontology_unavailable` and `labels_unavailable` defer with no
  record. `test_night_run.py`: `test_second_run_same_tunis_date_writes_nothing`; Tunis date boundary
  (`2026-12-01T22:59:59Z` is Tunis 23:59:59 on Dec 1; `2026-12-01T23:00:00Z` is Dec 2); stale `running` taken over;
  a failed run is retried and does not duplicate records or audits; `test_retention_boundary` (evidence exactly
  `retention_days` old kept, one second older purged); `test_every_decision_audited_once`; evaluation gate:
  `before == after` publishes, `after < before` reverts to `rejected`/`evaluation_regressed` and audits it,
  `before is None` defers all, `after is None` reverts; `test_withdrawn_pair_never_republished` (more evidence after
  undo, next night, still withdrawn); a term published for concept A gains evidence for B: not published twice;
  the module never imports `modules.inference` or `modules.agent` (R1, static check of `sys.modules` after import or
  a grep of the package source).
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U5: CLI

- **Module:** `dalila_learning`
- **Depends on:** U3, U4
- **Files:** new `L/__main__.py`, `L/tests/test_cli.py`.
- **Change:** argparse CLI following `dalila_ontology/__main__.py` (`_Parser`, exit 0 ok / 1 failed / 2 usage or
  refused): `list [--status published|rejected|withdrawn] [--limit N]` prints `id, status, kind:code, term,
  conversations, run_date`; `run-night` calls `contract.run_night()` and prints the report JSON (counts only);
  `undo <id> --by <who>` calls `contract.undo` and prints `withdrawn <id>`; `SynonymNotFound`, `NotPublished`,
  `InvalidActor` → stderr `Refusé : <reason code>`, exit 2; `LearningError` → exit 1.
- **Tests:** `test_cli.py`: `undo` without `--by` exits 2; unknown id 2; rejected id 2; happy path 0 and the
  synonym is no longer in `published_synonyms()`; `run-night` twice prints `completed` then `already_ran`; `list`
  filters by status.
- **Done when:** `pytest modules/dalila_learning -rs` green.

### U6: conversation: typed match and capture

- **Module:** `dalila_conversation`
- **Depends on:** U3 (its tests use the memory learning store)
- **Files:** `modules/dalila_conversation/contract.py:33-44` (DialogueState), `modules/dalila_conversation/service.py`
  (imports at the top; `_turn` at `:214-241`), new `modules/dalila_conversation/match.py`, new
  `modules/dalila_conversation/tests/test_typed_match.py`, new
  `modules/dalila_conversation/tests/test_learning_capture.py`.
- **Change:**
  - `DialogueState`: add `pending_term: str | None = Field(default=None, max_length=MAX_TERM_CHARS)` and
    `pending_step: Literal["governorate", "zone"] | None = None` (import `MAX_TERM_CHARS` from
    `modules.dalila_learning.contract`); update the docstring: codes and references only, plus at most one pending
    term that passed the learning capture (normalized, bounded, guards clean), held for the idle TTL.
  - `match.py`: `typed_choice(raw_text, offered: list[ChoiceOption], synonyms: Callable[[], dict[str, ConceptRef]])
    -> ChoiceOption | None`: tier 1 labels of offered learnable options (exact `normalize_term` equality on fr and
    ar labels), tier 2 published synonyms whose concept key is offered; exactly one candidate or `None`. Tier 2 is
    consulted only when tier 1 finds nothing; any exception from `synonyms` counts as an empty mapping and is
    logged with a reason code only (R9).
  - `_turn`: in the text branch, when `state.step in ("governorate", "zone")`: `picked = match.typed_choice(
    request.text, _safe_choices(state), learning.published_synonyms)`; if picked, proceed exactly like the choice
    branch with pending fields cleared. If not picked: `term = learning.capture_term(request.text)` when tier 1 had
    no ambiguous label hit, set `pending_term=term, pending_step=state.step` (both `None` if `term` is `None`),
    restate. In the choice branch: after `flow.next_state` succeeds, if `state.pending_term` and
    `state.pending_step == state.step` and `ConceptRef.from_choice_key(picked.key)` is not `None`, call
    `learning.record_evidence(state.pending_term, concept, sha256(conversation_id)[:32])` inside `try/except
    Exception` (R9). Every successful transition and every restart returns a state with both pending fields
    `None`. The area step and the voice path are otherwise unchanged (an unmatched transcript already enters as
    `text`).
- **Tests:** `test_typed_match.py`: typed exact governorate label (fr, ar, different case and accents) moves to
  `zone`; typed zone label moves to `area`; a word equal to two offered zone labels restates; `zone:any`'s label and
  `Recommencer` are not matched by typing; a published synonym of an offered governorate moves to `zone`; a
  published synonym of a governorate that is not offered restates; `test_typed_match_calls_no_model` (agent stub
  count 0); learning store raising: restate, no exception. `test_learning_capture.py`: unmatched text then a
  governorate click records one evidence row with the term and concept and a 32-hex ref, never the conversation id;
  `test_pending_term_cleared_on_step_change`, `_on_restart`, `_on_resolution`; a choice at another step after
  the pending term records nothing; `zone:any` after a pending term records nothing; a text holding a phone number
  leaves `pending_term=None`; stored JSON of the state holds the normalized term only (not the raw text);
  `test_learning_down_turn_still_answers` (`record_evidence` raising). Existing suites (`test_restate.py`,
  `test_done_when.py`, `test_memory.py:126`, `test_dialogue_state.py:71`) stay green unchanged.
- **Done when:** `lint-imports && pytest modules/dalila_conversation modules/dalila_learning app/tests/test_api_dalila_conversation.py -rs` green.

### U7: worker job and evaluation port

- **Module:** `app`
- **Depends on:** U4
- **Files:** `app/worker.py` (beat dict `:24-29`; new task appended after `:154`), new
  `app/evaluation/dalila_score.py`, new `app/tests/test_dalila_learning_wiring.py`, `.env.example` (new
  `DALILA_LEARNING_*` block after the `DALILA_SOURCES_*` block, around `:166-173`).
- **Change:**
  - `dalila_score.py`: `dalila_accuracy() -> Fraction | None`: `load_all()`, `run(corpus, mode="auto",
    self_test=SelfTestAdapter(), product_adapters=())`, returns the accuracy over rows whose set lives under
    `eval/dalila/` (any load or run error → `None`). Docstring states that today only the self-test scores these
    sets.
  - `worker.py`: at import, `_learning_hour, _learning_minute = night_schedule()` (from
    `modules.dalila_learning.contract`); beat entry `"dalila-learning-nightly": {"task": "dalila_learning.night_run",
    "schedule": crontab(hour=_learning_hour, minute=_learning_minute)}`; task `night_run()` lazily imports
    `run_night` and `dalila_accuracy` and returns `run_night(evaluate=dalila_accuracy).model_dump(mode="json")`.
    No autoretry.
  - `.env.example`: commented defaults for every setting of U1.
- **Tests:** `test_dalila_learning_wiring.py`: entry present once, task registered in `worker.celery.tasks`,
  timezone `Africa/Tunis`, default `hour == {3}`, `minute == {15}`; the task calls `run_night` with a callable
  `evaluate` and returns counts only (monkeypatched contract); `dalila_accuracy()` returns a `Fraction` between 0
  and 1 on the committed sets and `None` when the loader raises.
- **Done when:** `pytest app/tests/test_dalila_learning_wiring.py app/tests/test_dalila_sources_wiring.py -rs` green.

### U8: done-when end to end, and module README

- **Module:** `app` tests + `dalila_learning` docs
- **Depends on:** U4, U6 (and U3)
- **Files:** new `app/tests/test_dalila_learning_done_when.py`, new `modules/dalila_learning/README.md`.
- **Change:** the end-to-end test uses `modules.dalila_conversation.tests.conversation_helpers` (`DEVICE`,
  `stub_agent`, `using`, `world`, as `app/tests/test_api_dalila_conversation.py:8` does), the learning memory
  store, `dalila_learning.contract.use_clock`, and fake night ports for the ontology (empty match) so no Fuseki is
  needed. Script, all via contracts:
  1. Day 1, 10:00 Tunis: before any learning, typing the term at the governorate step restates.
  2. Day 1, 10:00-18:00: `min_conversations` distinct conversations each type the same unmatched term (an
     invented Arabizi word, not a real place) then click the same governorate button.
  3. Day 1, 18:00: the term is still not understood (nothing is published before the night).
  4. Day 2, 03:15 Tunis: `run_night(now=...)` publishes it; one `published` audit entry.
  5. Day 2, 09:00: a new conversation types the term and moves to the `zone` step with that governorate.
  6. `undo(id, by="ops-test")`; the very next turn of a new conversation restates; one `withdrawn` audit entry.
  7. Day 2, 09:30: `run_night` again returns `already_ran`; Day 3, 03:15 after more evidence: still withdrawn,
     still not understood.
  README: what is learned, the checks and reason codes, settings, the CLI, retention, and that the admin console
  will read the log later. In French (CLAUDE.md: documentation in French).
- **Tests:** `test_dalila_learning_done_when.py::test_a_synonym_learned_at_night_is_understood_next_day_and_undone`.
- **Done when:** `cd platform && lint-imports && pytest -rs` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Contract, settings, term rules and the shared registration lines; everything else imports it |
| 2 | U2 | Store and migrations; needs U1's models |
| 3 | U3, U4 | Both need U1 + U2 only; `service.py` and `night.py` with their own tests, no shared file |
| 4 | U5, U6, U7 | U5 needs U3+U4 (module `__main__`), U6 needs U3 (conversation files only), U7 needs U4 (`app/worker.py`, `app/evaluation/dalila_score.py`, `.env.example`); no shared file |
| 5 | U8 | Needs the conversation (U6) and the night run (U4) |

Shared files and their single owner: `pyproject.toml`, `conftest.py` (U1); `kernel/tests/test_migrations_all.py`
(U2); `modules/dalila_conversation/contract.py` (U6); `app/worker.py`, `.env.example` (U7). Not touched:
`app/api.py`, `app/access.py`, `app/tests/test_access.py`, `app/cli.py`.

## Test strategy

Three points of truth: this plan (the rules R1-R10 and the boundaries), the tests named per unit, the code. Each
threshold has a test on both sides of its edge: evidence count, consistency, term length, words, digits,
retention, stale run window, Tunis date, `by` length, settings bounds. The end-to-end test (U8) is the done-when,
driven only through contracts with an injected clock.

Commands, from `platform/`: `lint-imports`; `pytest modules/dalila_learning modules/dalila_conversation -rs`;
`pytest app/tests/test_dalila_learning_wiring.py app/tests/test_dalila_learning_done_when.py
app/tests/test_api_dalila_conversation.py kernel/tests/test_migrations_all.py -rs`; then the full `pytest -rs`.
SQL store tests need PostgreSQL (present in CI); they skip on `db_available()` locally, an allowed skip. Nothing
needs AFI data: the conversation helpers use a synthetic world.

## Edge cases

- First night with no evidence: run completes, all counts 0, one run-summary audit.
- A term resolved to two concepts with equal counts: no lead, keeps collecting.
- A term published for A, then much evidence for B: B is not published (`synonym_collision`), A stays.
- Arabizi typed text: matched and captured on the raw normalized Latin form, not on the Arabic conversion.
- The same visitor retyping in one conversation: one evidence row (R4).
- A visitor types twice before clicking: only the latest typed text counts; if it fails `capture_term`, nothing
  is pending.
- A pending term then the wrong step's button (refused, restate): pending kept until a transition happens.
- A zone label shared by two zones of the offered governorate: typing it restates (ambiguous) and is not captured.
- Redis state written before this change (no pending fields): loads with defaults.
- Night run crashes after publishing but before auditing: run is `failed`; the next invocation re-audits by
  dedupe key and does not republish.
- Tunis midnight: a run at 23:30 UTC belongs to the next Tunis date.
- Undo while a night run is in progress: the record is withdrawn; the run only inserts new pairs, never
  republishes an existing (term, concept) record.

## Project rules

- **Numbers from code.** Counts, shares, thresholds and dates are computed in `night.py` and `terms.py`; no model
  is called anywhere in the loop or the typed matcher (R1).
- **Humans decide.** Adding a synonym is not an award, approval, signature, notification or payment (ruling 5);
  actions are named `...published/rejected/withdrawn` so audit's `requires_validation` does not apply. A person can
  undo at any time.
- **Data protection.** Only a normalized, bounded term that guards found clean is stored; no conversation id, no
  device id, no raw text; nothing goes to any model. Guards are re-run at night. Evidence is purged after
  `retention_days`; a pending term lives only for the conversation's idle TTL. Audit details use allowed keys only.
- **Citations.** Not touched (no legal statement).
- **Languages.** No new user-facing text: matching reuses existing buttons and restate texts. CLI output is
  operator-facing (French refusal prefix as in `app/cli.py`).
- **Modules.** dalila_conversation reaches dalila_learning only through its contract; dalila_learning reaches
  dalila_tools, dalila_ontology, guards, audit, language only through their contracts; `lint-imports` gates it.

## Interaction surface

- **dalila_conversation contract consumers:** `modules/dalila_conversation/adapters/http.py:18-37` (converse,
  spoken, resume, forget), `app/api.py:17,78` (router), `spoken.py:105-119` (voice path feeds `_turn`),
  `app/tests/test_api_dalila_conversation.py`. The request and reply models do not change; only `DialogueState`
  gains two optional fields. `test_memory.py:126` compares stored keys with `model_fields`, so it follows.
- **dalila_ontology:** read-only use of `match_label` and `concepts`; its other consumers (`dalila_semantic`
  `ports.py:36`, `service.py:21`, `mapping.py:57`) are unaffected. Learned synonyms do not reach `map_concepts`
  (see Out of scope).
- **dalila_tools:** read-only `group_lots`, `governorate_names`.
- **audit:** new actions `dalila_learning.synonym.published|rejected|withdrawn` and `dalila_learning.night_run`.
- **Schema:** new schema `dalila_learning` with three tables; no cross-schema FK (the generic isolation checks in
  `test_migrations_all.py` apply).
- **Roles:** no HTTP route, so `app/access.py` POLICY and the `len(LITERAL_MATRIX) == len(POLICY)` count are
  untouched. The CLI is operator-only (shell access).
- **Jobs:** one new beat entry; existing wiring tests assert per-job entries only (`test_dalila_sources_wiring.py`,
  `test_insights_wiring.py`), so none breaks.
- **Health:** `health()` exists on the contract but the module is not added to `app/api.py` `MODULES` (kept out of
  the conflict-prone file); follow-up if wanted.
- **Screens:** none.

## Risks and open questions

- Non-blocking, **ruling point 4, "the Dalila evaluation set (#18) does not regress"**: the #18 Dalila sets are
  scored only by `SelfTestAdapter` (`app/evaluation/adapters.py`); no product adapter sends their items through
  the conversation, so a learned synonym cannot change their score. The plan wires the gate for real (D10:
  before/after, revert on drop, defer when unavailable) so it bites once a Dalila product adapter exists, and adds
  the matcher probe (D11) as the check that can fail today. Proceeding on that; a Dalila product adapter for the
  #18 sets is a follow-up for the evaluation owner.
- Non-blocking, **ruling point 2, "capture through dalila_conversation's contract"**: the capture is done by
  dalila_conversation (pending term in its contract's `DialogueState`) and delivered through
  `dalila_learning.contract.record_evidence`, because a read-back from the conversation's contract would create a
  conversation ↔ learning contract cycle (D5). Proceeding on that reading.
- Non-blocking, **typed label matching is new behaviour** (D2): typing an exact button label at the governorate or
  zone step now selects it, where #30 restated. Proceeding because "understood" needs a typed matcher and the loop
  must not learn labels. If refused, tier 1 is dropped and `already_a_label` keeps labels out of the loop.
- Non-blocking, **poisoning**: a person opening several conversations from a public widget can push a word to a
  governorate. Bounded by the threshold, consistency, collisions, guards and immediate undo; the effect is a
  word routed to a button, never displayed text. Rate limiting by device is a follow-up.
- Non-blocking: learned synonyms are not pushed to `dalila_ontology` hidden labels or `dalila_semantic`; the
  conversation is their only consumer.
- Open blocker issues: none (#29, #30, #18 closed). #39 (admin console) is open and out of scope.

## Verification

1. From `platform/`: `lint-imports`, then `pytest -rs`.
2. Real path with the stack (`docker compose up`): `python -m modules.dalila_learning run-night` prints a
   completed report with zeros; a second call prints `already_ran`. After driving three conversations through
   `POST` converse with an unmatched word then a governorate button and running the night with a clock override
   in a test shell, `python -m modules.dalila_learning list --status published` shows it; typing the word moves
   to the zone step; `python -m modules.dalila_learning undo <id> --by <who>` then the next turn restates.
3. Regression signal after merge: the conversation's restate rate on typed text rises, or the worker log shows
   `failed` night runs.

## Out of scope

- New concepts, knowledge entries, web screens, the admin console (#39).
- Learning for lots, `zone:any`, restart, the area step, or sector vocabulary.
- Feeding learned synonyms to `dalila_ontology` / `dalila_semantic`.
- Fuzzy typed matching; changing the voice matcher.
- A Dalila product adapter for the #18 evaluation sets.
- `/health/dalila_learning` route registration in `app/api.py`.

## Design review

To be filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).

- **Audit verdict:**
- **Red team verdict:**
- **Raised and fixed:**
- **Raised and rejected:**
- **Could not be checked:**
