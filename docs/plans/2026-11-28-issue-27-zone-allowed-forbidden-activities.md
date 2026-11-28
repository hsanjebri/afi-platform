# Dalila: allowed and forbidden activities from zone specifications

- **Issue:** #27 (the pull request says "Part of #27": ruling 27-1)
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_activities` (new); shared, one hunk per list: `platform/pyproject.toml`,
  `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`, `platform/conftest.py`,
  `platform/kernel/tests/test_migrations_all.py`, `README.md`, `.env.example`
- **Plan item:** D1-03 (`docs/PLAN.md:116`)
- **Base:** `origin/main` at `bcac5f5` (rebased from `c077202` after #140 and #141 merged)
- **Branch / worktree:** `issue-27-zone-allowed-forbidden-activities` at
  `/home/godsliker/AFI-wt/issue-27-zone-allowed-forbidden-activities`
- **Date:** 2026-11-28

## Context

Dalila must tell an investor (and AFI staff) whether an activity may be set up in an industrial zone, and whether it
clashes with what the zone's specification (cahier des charges) says about neighbours. The rules are written in the
25 zone specification PDFs. The plan item asks for a table of allowed and forbidden activities read from those PDFs,
an activity check and a neighbour check; "Done when" is a hand check of the demo zones against the documents.

The decision-maker's rulings 27-1 to 27-8 (issue comment of 28 Nov) bind this plan. The 25 PDFs are not on this
machine: this issue is built up to that boundary and tested with invented documents built by code (27-1). A
specification is read from its text layer; scanned pages go through an OCR port with no live engine (27-2). The
table is a fact table where every row cites document, page and quoted clause (27-3). Extracted rows are drafts
"à valider"; a person confirms a zone's table before any check uses it, the confirmation is audited, and until then
checks answer "not confirmed" (27-4). Both checks are code over the confirmed table (27-5, 27-6). The neighbour check
never reads lot holders or their projects (27-6). Activities are matched against a vocabulary in a configuration
file marked `to_confirm` (27-7). Rassed OCR (#55), the ontology (#28) and the conversation (#30) are out (27-8).

Specifications are public documents (27-2). Nothing in this plan, the tests or the commits names a real zone, file
or clause; tests use invented zones, file names and sentences.

## Current state

All references are to the worktree, rebased on `origin/main` at `bcac5f5` (after #140 and #141 merged).

- `platform/modules/dalila_data/contract.py`: the only door to AFI's zones and lots. Relevant functions, all opening
  their own engine through `kernel.db.get_engine()` per call (`adapters/imported.py:74-79`, no session parameter):
  `get_zone(code) -> Zone|None` (`contract.py:247`), `get_lot(lot_id) -> Lot|None` (`:257`),
  `zone_documents(zone_code) -> list[ZoneDocument]` (`:282`, ordered by `doc_type, id`,
  `adapters/imported.py:333-335`). #141 added `search_lots`, `list_zone_amenities` and distance functions to this
  contract; nothing used here changed.
- `ZoneDocument(id: int, zone_code: int, doc_type: str, file_name: str, original_name: str|None, created_at,
  updated_at)` (`contract.py:146`): metadata only. No path, URL, bytes or text (`dalila_data_0002_tables.py:131-137`;
  the dump's `zone_documents` table holds `id, zone_id, type varchar(50), fichier varchar(255), nom_original,
  timestamps`).
- Aggregates from the imported dump, given by the dispatcher (no value read by this plan): `doc_type` is exactly
  `cahier_charges` or `plan_lotissement`; every stored file name contains a forward slash and none a backslash; the
  extensions are `pdf` for almost all, `jpg` for a few, `doc` for one; 75 zones have at least one document.
- `Zone` has no sector, activity or vocation field; `zone_type` is an opaque small int. `Lot` (`contract.py:81`) has
  no activity field; `nature_code`, `state_code`, `step_code` are opaque ints with no documented meaning. The
  dispatcher reports 15 distinct nature codes, one on every lot, meaning undocumented: they are not interpreted.
  `promoter`, `project`, `file_ref`, `contract_ref` live only in the personal table `lot_holders`, which is not in
  `EXPOSED_TABLES`, and `dalila_data/tests/test_contract.py` asserts no exposed model carries them.
- `dalila_data.contract.load_synthetic(engine)` (`contract.py:324`) writes invented rows (zone documents with no file
  behind them, no activity data, `synthetic.py:106`).
- `platform/modules/proc_drafts`: the trust-gate pattern. `DRAFT_LABEL = "projet à valider"` (`contract.py:24`),
  states `pending|validated|discarded` (`:29`), explicit `Actor(id, name)` (`:60`), a decided draft cannot change
  (`service.py:141`), optimistic version lock in `store.save_change` (`service.py:174`), then an audit event with
  `Validation(decision="confirmed"|"rejected")` and details without wording or note (`service.py:78-92`). The
  actor comes only from `request.state.user` (`adapters/http.py:42-46`). Drafts are whole documents with one status
  and a JSONB field bag: no per-row state, no citation per row.
- `platform/modules/audit/contract.py`: `record(event)` (`:190`), `list_events(target, module=, limit=)` (`:202`),
  `existing_keys(keys)` (`:209`), `AuditRejected` (`:83`), `AuditWriteFailed` (`:87`). `check_event` (`:121`)
  rejects an action whose last dot-separated segment is a BF18 verb (`confirmed` is one, `:100-102`) when
  `validation` is missing (so `x.zone_table_confirmed` is not enforced, `x.zone_table.confirmed` is),
  and rejects `details` keys in `FORBIDDEN_DETAIL_KEYS` (`:21-24`, includes `name`, `note`, `comment`).
- `platform/modules/inference`: operations are `generate|stream|decide|embed|transcribe|speak` (`contract.py:38`).
  **No OCR, image, PDF or document operation exists.** Data levels are declared per request; `ollama.chat` is the
  only confidential-cleared model.
- `platform/modules/proc_rules/adapters/yaml_catalogue.py:15-19`: `normalize_status` maps anything not `active` or
  `inactive*` to `to_confirm`; `fingerprint(entry)` (`:58`) hashes the values a confirmation covers.
- pypdf is a main dependency (`platform/pyproject.toml:32`, `"pypdf>=4.3",`) and is installed in the test
  environment. The merged `modules/dalila_sources` has a bounded extractor: `extract_pdf.py:51`
  `subprocess.run([sys.executable, "-m", ...pdf_child, ...], input=body, timeout=...)`; `pdf_child.py:58` sets
  `resource.setrlimit(RLIMIT_AS)` and `:22` imports pypdf after it; it refuses over `max_pages` and over
  `max_text_chars`, reasons `too_large|extract_failed|extract_timeout|no_text`, and never puts PDF text in an
  exception. It is **not** behind `dalila_sources`' contract (`run_sources`, `list_sources`, `list_runs`,
  `list_documents`, `get_document`, `check_reviewer`, `decide_document`, `health`) and does not return text per
  page, so this module cannot reuse it.
- Registration (`platform/`): migrations are discovered for any `modules/<m>/` holding `contract.py` and
  `migrations/` (`kernel/migrations/__init__.py:39-46`); `app/tests/test_architecture.py:15-19` requires
  `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`; `app/tests/test_schema_isolation.py:25-31,150-175`
  requires one root revision `<m>_0001` and `SCHEMA` literals equal to the module name;
  `kernel/tests/test_migrations_all.py:36-39` (`"dalila_data": {...}`, next entry `"identity"` at `:40`; `:52` is
  `dalila_sources`) lists every table per schema. `platform/pyproject.toml`: package data `:48-51` (last line `:51`
  `"modules.dalila_tools" = ["config/*.yaml"]`); independence contract module list `:73-81` (last entries
  `"modules.dalila_sources",` `:79`, `"modules.dalila_tools",` `:80`, closing `]` `:81`).
- `platform/app/api.py`: router imports start `:15` (`audit_router`) and `:16` (`dalila_sources_router`); `MODULES`
  `:29-40` (adds `GET /health/<name>`; `"dalila_data",` `:37`, `# Dalila (sources reader)` `:38`,
  `"dalila_sources",` `:39`); router tuple `:57-58`, ending in `dalila_sources_router):`.
- `platform/app/access.py`: role sets `:17-27` (`PLANNING` `:20`, `SOURCE_REVIEWERS = frozenset({"dalila_admin"})`
  `:27`); `_HEALTH_MODULES` `:30-35` (`"dalila_sources",` `:34`); `POLICY` `:37` (default deny; health comprehension
  `:41`; Dalila sources entries `:89-93`).
- `platform/app/tests/test_access.py`: `SAMPLE_PARAMS` `:47` (one sample per path parameter); `:63` the health
  entries of POLICY must equal `MODULES`; `_HEALTH` `:180-182` (ends `"dalila_data", "dalila_sources")`);
  `LITERAL_MATRIX` `:183` (health comprehension `:187`, Dalila sources entries `:234-238`); hand count `:249`
  `assert len(LITERAL_MATRIX) == 21 + 1 + ... + 1 + 5`. Roles `dalila_admin` and `afi_agent` exist
  (`modules/identity/contract.py:25-28`); only `dalila_admin` is used, by `SOURCE_REVIEWERS`.
- `platform/conftest.py:26-36` forces `<X>_STORE=memory` for the suite (`AUDIT_STORE` `:26`,
  `DALILA_SOURCES_STORE` `:36`); `kernel/pytest_skip_gate.py` fails a CI run (`AFI_TESTS_FORBID_SKIPS=1`) on any
  skip not marked `afi_data` or `dalila_dump`. Postgres tests use `kernel.testing.temporary_database()` +
  `guarded_engine` + `kernel.migrations.upgrade(engine=...)` under `pytest.mark.integration` and
  `skipif(not db_available())` (pattern: `modules/proc_drafts/tests/test_store_sql.py`); CI starts Postgres, so they
  run there.
- `README.md`: module table row `dalila_data` `:260`, `dalila_sources` `:261`; paragraph "Données Dalila" `:265-269`;
  paragraph "Lecteur de sources de Dalila" `:301-307`. `.env.example` is 127 lines; the `dalila_sources` block is
  last.
- Dalila command lines are `python -m modules.<m>` (`modules/dalila_data/__main__.py`), not `app/cli.py`.
- Signed-in test clients: `modules.identity.testing.signed_in_client(app, monkeypatch, roles)` (`testing.py:37`).

**What does not exist** (the plan must not assume it):

- No zone specification file in the repository or on this machine, no documents folder setting, no path or bytes
  for a `ZoneDocument`.
- No activity, sector or vocation vocabulary in the repo or in the dump (no table named for activity or sector; the
  only sector-like column is personal chatbot data). The ontology (#28) is a plan row only.
- **No non-personal source of a lot's activity.** The only activity of an occupied lot is `lot_holders.project`
  (personal, not exposed, forbidden by 27-6); nature codes are undocumented and not interpreted. No adjacency or
  neighbour table or function; lot polygons exist but say nothing about activities.
- No OCR engine and no inference operation that takes a page image.
- No reusable page-by-page PDF extractor behind any contract.
- No `/dalila/activities` route, no activity role set, no Dalila command under `app/cli.py`.
- No stubs in the modules read: every `dalila_data`, `audit`, `proc_drafts` and `inference` contract function used
  here is implemented.

## Approach

A new module `dalila_activities` (schema `dalila_activities`) owns the specification pages it read, the draft rows,
the confirmations and both checks. It reads zones, zone documents and a lot's zone through `dalila_data`'s contract,
records confirmations through `audit`'s contract, and makes **no model call** in this issue.

**Why a new module and not `proc_drafts`.** A draft there is one document with one status; this table needs a state,
a version and a citation per row, a frozen confirmed snapshot, and lives in Dalila. Reusing it would mean a new
`proc_drafts` kind and migration in a Rassed module. The pattern is reused instead: the label, explicit actor,
decided rows that cannot change, optimistic versions, actor from the session, audit with `Validation`.

**Pipeline.**

1. **Locate.** `extract_zone(zone_code)` lists the zone's documents through `dalila_data.zone_documents`, keeps
   those whose `doc_type` (case- and accent-insensitive, trimmed) is in `specification_doc_types` of the
   configuration file, which ships as `[cahier_charges]` (or the one `document_id` given), and finds each file in
   the folder named by `DALILA_ACTIVITIES_DOCUMENTS_DIR`, where a person puts the files. The stored name is a
   relative path with forward slashes; only its **final component** is looked up in that folder (rule R10).
2. **Dispatch by format.** The final component's extension, case-insensitive, decides: `.pdf` is read as a PDF;
   `.jpg` or `.jpeg` is an image of one page and goes straight to the OCR port; any other extension (a `.doc`
   occurs in the data) is refused as `unsupported_format` and recorded, nothing read. The file size is checked with
   `stat` first as a fast path and then bounded by the read itself (R16), whatever the format (`too_large`); bytes
   must match the extension (`%PDF-` for a PDF, `FF D8 FF` for a JPEG), else `content_mismatch`.
3. **Read a PDF, bounded.** The module ships its own extractor, following the design of `dalila_sources`' (which is
   not behind that module's contract and does not return text per page): pypdf runs in a child process started
   with `subprocess.run([sys.executable, "-m", "modules.dalila_activities.pdf_child", ...], timeout=...)` that sets
   `RLIMIT_AS` before importing pypdf, refuses more than `max_pdf_pages` pages or more than `max_text_chars`
   characters, refuses encrypted files, and returns **one string per page**. No PDF parsing ever happens in the
   API or worker process.
4. **Text layer or OCR.** A PDF page with fewer than `min_page_chars` (20) non-space characters has no usable text
   layer and goes to the `OcrEngine` port, as does the single page of a JPEG. The only shipped engine is
   `NoOcrEngine`, which returns nothing: the page is stored as `unread` with empty text and counted. A future engine
   must call `inference` by task name (27-2); the inference module has no operation for page images today, so
   wiring one is a follow-up (Risks, F2).
5. **Propose rows by code patterns.** Each page's text is cut into clauses; a clause that names at least one
   vocabulary activity is classified by status cues from the configuration (forbidden, allowed, conditional,
   adjacency). Each resulting row quotes the clause as an exact slice of the page text. Clauses that name an
   activity but cannot be classified are counted as skipped, never guessed. The extraction, the pages and the rows
   are saved in one transaction.
6. **Review (the trust gate).** Rows carry the label « à valider ». A reviewer (`dalila_admin`) edits, rejects, or
   adds a row (an added row must also cite a read page of the zone's document and quote it). Rejected rows are
   final. Every change bumps the row version.
7. **Confirm a zone.** The reviewer confirms the zone with the fingerprint of the table they saw. Confirmation
   copies the kept rows into a frozen snapshot, records an audit event, then becomes active by compare-and-set
   (R11). Checks read only the active snapshot.
8. **Checks.** `check_activity(zone, activity)` and `check_neighbours(zone, lot, activity)` are pure code over the
   active snapshot and the vocabulary, and every rule they state carries its citation, labelled `contractual`
   (a zone specification is a contractual document for the investor who signs it).

**Rules later work relies on.** Each is one sentence an implementer can enforce, with the test that fails if it is
broken.

- R1. **Checks answer only from an active, current confirmation.** No active confirmation for the zone, or a stale
  one (R5), gives `not_confirmed` and states no rule; edits or new extractions after a confirmation never change an
  answer until a new confirmation is active. (U8 `test_check_before_confirmation_is_not_confirmed`,
  `test_edit_after_confirmation_does_not_change_the_answer`)
- R2. **Nothing is stated without its clause, quoted verbatim.** A row is accepted (on proposal, add and edit) only
  if `quotes.quote_on_page(quote, page_text)` is true for the stored text of the cited page of the cited document
  version, and that page's `source` is `text_layer` or `ocr`. `quote_on_page` compares the two after
  `quotes.collapse_whitespace` only (every run of Unicode whitespace becomes one ASCII space, ends trimmed): no
  case, accent, apostrophe or other folding. It is a separate helper from the vocabulary matcher's `normalise`,
  which folds and must never be used for quotes. (U3 `test_quote_is_an_exact_slice_of_the_page`,
  `test_quote_check_ignores_only_whitespace`, `test_quote_differing_by_case_is_refused`,
  `test_quote_differing_by_an_accent_is_refused`, `test_quote_differing_by_apostrophe_form_is_refused`; U7
  `test_add_refuses_a_quote_not_on_the_page`, `test_add_refuses_a_case_folded_quote`,
  `test_edit_reverifies_the_quote`)
- R3. **A confirmation binds what the reviewer saw.** The zone's table fingerprint is the SHA-256 of the canonical
  JSON of: the kept rows (`state` `pending` or `confirmed`, sorted by id; fields `id, version, kind, activity_id,
  other_activity_id, status, condition, document_id, page, quote`), the ids of the zone's current document versions
  (R12), sorted, and the vocabulary fingerprint. `confirm_zone(..., expected_fingerprint)` refuses with
  `table_changed` when the fingerprint computed under the zone lock differs. (U7 `test_confirm_refuses_a_changed_table`,
  `test_fingerprint_changes_when_a_document_becomes_current`)
- R4. **No active confirmation without its audit event.** A confirmation is one attempt of one reviewer in one
  call: (1) under the zone lock, re-check the fingerprint and insert a **new** attempt (its own id, the caller as
  `confirmed_by_id`/`confirmed_by_name`, a fresh `nonce = uuid4().hex`, state `pending_audit`) with its snapshot; an
  attempt is never reused by another call or another reviewer; (2) record the audit event with dedupe key
  `dalila_activities:zone:<zone_code>:confirmation:<confirmation_id>:<nonce>`; (3) activate (R11). If the audit
  write raises, the attempt is marked `audit_failed` (best effort, under the zone lock) and the error propagates;
  nothing becomes active, and a retry is a new attempt. (U7 `test_audit_failure_leaves_the_zone_unconfirmed`,
  `test_retry_after_audit_failure_is_a_new_attempt`)
- R5. **A confirmation is stale as soon as a document version it cites is no longer current (R12) or the current
  vocabulary fingerprint differs from the one it was confirmed on:** both checks then answer `not_confirmed` /
  `confirmation_stale`, with `stale_because` `document_changed` or `vocabulary_changed`. (U8
  `test_new_document_version_makes_the_confirmation_stale`, `test_revisions_a_b_a_make_a_confirmation_on_b_stale`,
  `test_vocabulary_change_makes_the_confirmation_stale`: a confirmed table forbids activity X; a term of X is moved to
  allowed activity Y in the configuration and the vocabulary reloaded; the check for that term answers
  `not_confirmed`, never `allowed`; the neighbour check answers `not_confirmed` too)
- R6. **Extraction is bounded and out of process:** bytes (R16), pages, characters, wall time and address space;
  error reasons never contain document text. (U2 tests)
- R7. **At most one active confirmation per zone:** a partial unique index in SQL, the same check in the memory
  store. (U4/U6 store case `test_one_active_confirmation_per_zone`)
- R8. **Re-reading the current file adds nothing:** same `zone_document_id` and SHA-256 as the current version gives
  `already_read`, no new page or row, only `last_read_at` changes. (U9 `test_same_file_twice_adds_nothing`)
- R9. **The module never reads lot holders and makes no model or network call.** (U11 boundary tests)
- R10. **A stored file name never reaches outside the documents folder, and one file never stands for two
  records.** The name is split on `/`; it is refused as `unsafe_file_name` when it is absolute (starts with `/`),
  contains a backslash or NUL, has any `..` component, or has an empty, `.` or `..` final component; otherwise only
  the final component is joined to the folder, and the result, resolved with symlinks followed, must lie inside the
  resolved folder and be a regular file (else `unsafe_file_name`). Ambiguity is checked across **every** document
  record of every zone and type (`ZoneDirectory.all_documents()`), not only the zone being read: two or more records
  whose safe final components are equal are all refused as `ambiguous_file_name`. (U9
  `test_stored_name_with_folders_resolves_its_final_component`, `test_unsafe_names_are_refused`,
  `test_symlink_out_of_the_folder_is_refused`, `test_same_final_component_twice_is_ambiguous`,
  `test_same_final_component_in_two_zones_is_ambiguous`)
- R11. **Activation is a compare-and-set.** `store.activate_confirmation(confirmation_id, current_fingerprint) ->
  ActivationResult` runs in one transaction holding the zone lock (R15) and decides, in this order: the attempt is
  not `pending_audit` gives `not_pending`, nothing changes; `current_fingerprint(rows, documents)` computed inside
  the transaction differs from the attempt's fingerprint gives `abandoned` (the attempt is marked `abandoned`,
  nothing else changes; `confirm_zone` records `dalila_activities.confirmation.abandoned` and raises
  `ReviewRefused("superseded")`); the zone's `active` confirmation already has this fingerprint gives
  `already_confirmed` (the late attempt is closed with state `already_confirmed`, no abandonment entry, the active
  confirmation and the rows are untouched; `confirm_zone` raises `ReviewRefused("already_confirmed")`); otherwise
  `activated`: the previous `active` confirmation becomes `superseded`, this one `active`, and the snapshot rows
  still at their snapshot version become `confirmed` (state only, version unchanged). An attempt is decided only by
  its own activation; `begin_confirmation` never changes another attempt. (U4/U6 store cases
  `test_activate_pending_and_current_switches`, `test_activate_after_the_table_moved_abandons`,
  `test_activate_same_fingerprint_as_active_is_already_confirmed`, `test_activate_twice_is_not_pending`; U7
  `test_interleaved_confirmations_keep_the_newer`: A starts C1 and waits inside the audit write; B edits a row,
  starts C2, records and activates it; A resumes: A gets `superseded`, C1 is `abandoned`, C2 stays `active`)
- R12. **The current version of a zone document is the one most recently read**, not the newest hash. Reading new
  bytes stores a new version and makes it current; reading bytes already stored as a non-current version makes
  that version current again (outcome `restored`, `last_read_at` set, no new page or row); exactly one version per
  `zone_document_id` is current. (U4/U6 store case `test_restoring_an_old_version_makes_it_current`; U9
  `test_revisions_a_b_a_restore_a`)
- R13. **An unevaluated adjacency constraint never disappears from the neighbour answer:** `incompatible` if any
  finding is a breach, else `undetermined` if any finding is not evaluable (a conditional rule, a rule without
  partner, or neighbours unavailable or unknown), else `compatible`. (U8
  `test_clear_plus_conditional_is_undetermined`, `test_breach_wins_over_not_evaluable`)
- R14. **The confirmation's audit entry always carries the person's validation.** The action is
  `dalila_activities.zone_table.confirmed`, whose last segment `confirmed` the audit module enforces
  (`audit/contract.py:100-102`, `:123-124`: the event is rejected without a `Validation`), and `review.py` always
  supplies `Validation(by=actor.id, at=..., decision="confirmed")` itself. (U7
  `test_confirmation_is_audited_with_validation_and_no_text`, `test_audit_rejects_the_action_without_validation`)
- R15. **Every write touching a zone's documents, pages, rows or confirmations takes the zone lock first:** in
  SQL, `INSERT INTO zone_locks (zone_code) ... ON CONFLICT DO NOTHING` then `SELECT ... FOR UPDATE` on that row
  in the same transaction as the write; in memory, one store-wide lock. (U6
  `test_row_write_waits_for_the_zone_lock`)
- R16. **The size limit bounds what is read, not only what `stat` says.** The file is opened once and read with
  `f.read(max_pdf_bytes + 1)`; more than `max_pdf_bytes` bytes gives `too_large` and the bytes are discarded. The
  earlier `stat` refusal stays as a fast path only. (U9 `test_file_growing_after_stat_is_too_large`: `stat` reports a
  small size, the injected opener yields `max_pdf_bytes + 1` bytes; `test_size_at_limit_read_one_byte_over_refused`)
- R17. **A confirmation names one reviewer everywhere.** The attempt's `confirmed_by_id` equals the audit entry's
  `actor` and its `validation.by`; `review.py` builds the event from the attempt record, never from a second
  parameter. (U7 `test_b_confirms_after_a_audit_failure`: A's audit write fails, B confirms the same fingerprint;
  B's attempt is `active` and names B in the attempt, the entry's actor and its validation, A's attempt is
  `audit_failed`; `test_concurrent_same_fingerprint_one_active`: A and B confirm the same fingerprint at the same
  time, both past `begin` before either activates; exactly one attempt is `active`, each attempt and each audit entry
  names its own reviewer, and the other call raises `already_confirmed`)

**Confirmation refusals** (`ReviewRefused(reason)`, HTTP 409), checked in this order: `no_document_read` (the zone
has no current document version); `table_changed` (R3); `superseded_rows:<n>` (a kept row cites a non-current
document version; the reviewer rejects or re-cites it); `unknown_activity:<ids>` (a kept row names an id not in the
current vocabulary); `conflicting_rows:<ids>` (two kept activity rows give one activity different statuses: the
reviewer resolves it, the code never picks a precedence); `incomplete:<unread_pages>:<unread_documents>` unless
`accept_incomplete=true` (unread pages of the current document versions, and listed specification documents with
no read version); after the audit write, `superseded` or `already_confirmed` (R11). `accept_incomplete` and both counts are recorded in the
confirmation and the audit details. A zone whose read documents yield no kept row may be confirmed: its checks
answer `unknown` with reason `no_clause`.

**Activity check.** `check_activity(zone_code, activity: str) -> ActivityAnswer`, activity 1..200 characters after
trimming (else `ValueError`, HTTP 422):

1. No active confirmation: `not_confirmed` / `zone_not_confirmed`. Stale: `not_confirmed` / `confirmation_stale`.
2. Resolve the activity with the current vocabulary: the normalised query (casefold, accents stripped, whitespace
   collapsed) equal to an entry id or one of its terms gives that entry; otherwise the entries having a term found
   in the query as whole words: exactly one gives it, several give `unknown` / `ambiguous_activity` with
   `candidates`, none gives `unknown` / `activity_not_in_vocabulary`.
3. Snapshot activity rows for that id: none gives `unknown` / `no_clause`; otherwise their common status (the
   confirmation refuses conflicting statuses) with `conditions` (each conditional row's condition) and all citations.

**Neighbour check.** `check_neighbours(zone_code, lot_id, activity) -> NeighbourAnswer`. Adjacency rows are pairs:
`activity_id` and `other_activity_id` must not be neighbours (`forbidden`), or a condition applies (`conditional`,
e.g. a distance), or `other_activity_id` is empty (a constraint on the activity alone, e.g. a distance from the zone
edge). A pair is symmetric: the partner of activity A in rule (X, Y) is Y when A is X, X when A is Y.

1. Confirmation as in the activity check. 2. Resolve the activity (failure gives `undetermined` with the same
   reason codes). 3. The lot's zone through `dalila_data.get_lot` (only `Lot.zone_code`, a non-personal field):
   unknown lot gives `undetermined` / `lot_not_found`; another zone gives `undetermined` / `lot_not_in_zone`.
4. Snapshot adjacency rows involving A: none gives `no_rule`.
5. One finding per rule, each with its citation. `outcome` is `breach`, `clear` or `not_evaluable`, and a
   not-evaluable finding names `why`: `conditional_rule` (status `conditional`), `no_partner` (no
   `other_activity_id`), `neighbours_unavailable` (the `NeighbourSource` returned `None`), `neighbour_unknown` (some
   neighbour's activity is unknown and none is the partner). Otherwise: a neighbour whose activity is the partner
   gives `breach` with its lot ids; all neighbours known and none the partner gives `clear`.
6. Overall (R13): any `breach` gives `incompatible`; else any `not_evaluable` gives `undetermined` with `reasons`
   the sorted set of their `why`; else `compatible`.

The only shipped `NeighbourSource` is `UnavailableNeighbours` (returns `None`): no non-personal source of a
neighbour's activity exists. Ruling B1 (option a): the neighbour check lists the zone's adjacency rules that apply,
with their clauses, and answers `undetermined` for the comparison; the comparison logic is built and tested with a
fake source behind the port; a follow-up issue (F1) adds a real non-personal source once AFI documents one. Lot
nature codes are not that source and are never interpreted.

**Clause patterns (U3).** Normalisation keeps an offset map back to the original text. Clauses are cut at blank
lines, at a line starting with a bullet (`-`, `•`, `*`, `–`) or an enumerator (`1)`, `a)`, `1.`, `I.`), at `;`, and
at `. ` followed by an uppercase letter or a digit; clauses with fewer than 10 non-space characters are dropped,
clauses longer than 1000 characters are cut at the last whitespace before 1000. Cues are matched on the normalised
clause at word starts, as prefixes. Allowed matches lying inside a forbidden match are discarded (so "ne sont pas
autorisées" is forbidden). Then: a conditional cue together with an allowed or forbidden cue gives `conditional`,
the condition being the original text from the first conditional cue to the end of the clause; allowed and
forbidden both left gives skipped `ambiguous`; only one gives that status; a conditional cue alone gives
`conditional`; no cue gives skipped `no_status_cue`. Activities are found by vocabulary terms (whole words, longest
match first, overlaps dropped), unique ids in order of appearance. Cues are French only in this issue (ruling
Q5); Arabic cues are a stated limit. With an adjacency cue: `forbidden` or
`conditional` gives adjacency rows (first activity, each other activity) or (first activity, none) when only one;
`allowed` gives skipped `allowed_adjacency`. Without one: one activity row per activity. Duplicates within a page
are dropped.

**Vocabulary (27-7, seed accepted by ruling Q2).** No AFI document available to this plan uses a classification,
and the dump has none. The configuration file
`modules/dalila_activities/config/activities.yaml` (`status: to_confirm`) seeds the industrial sector families
used in Tunisian industrial promotion statistics, as French and Arabic labels with matching terms: agro-food;
building materials, ceramics and glass; mechanical and metal industries; electrical, electronic and household
appliance industries; chemical industries; textile and clothing; leather and footwear; miscellaneous industries;
plus logistics and storage. The format is code-system neutral (ids, labels, terms), so AFI's own list (or NAT codes)
replaces the seed without a code change (the module README says so); checks only answer from confirmed tables,
which name vocabulary ids.

**Rejected alternatives.** Reusing `dalila_sources`' extractor (not behind its contract; text not per page). A model proposing rows through
`inference.decide` (ruling 27-4 makes it optional; code patterns plus a person keep facts in code; follow-up).
Computing lot adjacency from footprints here (pointless without neighbours' activities; belongs to the source of
follow-up F1).

## Work units

All module paths are relative to `platform/modules/dalila_activities/` unless they start with `platform/` or a
root folder. No unit installs anything or starts a service. Code and identifiers in English; user-facing labels in
French and Arabic; module README in French. No issue number in code or comments.

### U1: Skeleton, contract, settings, service facade

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** none
- **Files:** `__init__.py`, `contract.py`, `settings.py`, `service.py`, `adapters/__init__.py` (empty),
  `migrations/dalila_activities_0001_schema.py`, `tests/__init__.py`, `tests/conftest.py`, `tests/test_contract.py`,
  and the shared `platform/pyproject.toml`. (The schema-only migration is here because
  `app/tests/test_schema_isolation.py:160-174` requires every module folder to hold `migrations/` with root revision
  `<m>_0001` from the first gate on.)
- **Change:**
  - `contract.py` (pure types, constants, errors, Protocols and thin public functions that lazy-import `service`,
    as `dalila_data/contract.py` does). Constants: `SCHEMA = "dalila_activities"`;
    `DRAFT_LABEL = "à valider"`; `DRAFT_LABEL_AR = "في انتظار المصادقة"`; `STATUS_LABELS` mapping
    `allowed, forbidden, conditional, unknown, not_confirmed` to `{"fr", "ar"}`: autorisée / مسموح بها, interdite /
    ممنوعة, sous condition / مشروطة, inconnue / غير معروفة, non confirmée / غير مؤكدة; `RULE_KIND = "contractual"`;
    `NEIGHBOUR_LABELS` mapping `compatible, incompatible, undetermined, no_rule` to `{"fr", "ar"}`: compatible /
    متوافق, incompatible / غير متوافق, indéterminé / غير محدد, aucune règle / لا توجد قاعدة;
    `TABLE_LEVELS` (`documents, pages, activity_rows, confirmed_rows`: public; `confirmations, zone_locks`:
    internal); `QUOTE_MIN, QUOTE_MAX = 10, 1000`; `ACTIVITY_QUERY_MAX = 200`; audit actions
    `ACTION_ROW_ADDED = "dalila_activities.row.added"`, `ACTION_ROW_EDITED = "dalila_activities.row.edited"`,
    `ACTION_ROW_REJECTED = "dalila_activities.row.rejected"`, `ACTION_ZONE_CONFIRMED =
    "dalila_activities.zone_table.confirmed"` (last segment `confirmed`, enforced by the audit module, R14),
    `ACTION_CONFIRMATION_ABANDONED = "dalila_activities.confirmation.abandoned"`.
  - Literals: `ActivityStatus = allowed|forbidden|conditional`; `RowKind = activity|adjacency`;
    `RowState = pending|confirmed|rejected`; `ProposedBy = pattern|person`; `PageSource = text_layer|ocr|unread`;
    `ConfirmationState = pending_audit|active|superseded|abandoned|already_confirmed|audit_failed`;
    `ActivationResult = activated|abandoned|already_confirmed|not_pending`;
    `ActivityAnswerKind = allowed|forbidden|conditional|unknown|not_confirmed`;
    `NeighbourAnswerKind = compatible|incompatible|undetermined|no_rule|not_confirmed`;
    `FindingOutcome = breach|clear|not_evaluable`; `FindingWhy = conditional_rule|no_partner|neighbours_unavailable|
    neighbour_unknown`; `DocumentOutcomeKind = read|already_read|restored|
    file_missing|unsafe_file_name|ambiguous_file_name|unsupported_format|content_mismatch|too_large|encrypted|
    extract_failed|extract_timeout`; `MediaType = Literal["application/pdf", "image/jpeg"]`; reason codes as
    `str` documented in the docstring (listed in the Approach).
  - Frozen Pydantic models (`extra="forbid"`): `Actor(id: str, name: str)`; `VocabularyEntry(id: str matching
    ^[a-z][a-z0-9_]{1,40}$, label_fr, label_ar, terms: list[str] min 1)`; `Cues(forbidden, allowed, conditional,
    adjacency: list[str])`; `Vocabulary(status: Literal[active,to_confirm,inactive], version: int,
    fingerprint: str, specification_doc_types: list[str], cues: Cues, entries: list[VocabularyEntry])`;
    `DocumentRead(id: int, zone_code: int, zone_document_id: int, file_name: str, sha256: str, page_count: int,
    read_at: AwareDatetime, last_read_at: AwareDatetime, current: bool)` (`current` per R12); `Page(document_id: int, number: int >= 1, source: PageSource,
    text: str)`; `ActivityRow(id: int, zone_code: int, kind, activity_id, other_activity_id: str|None, status,
    condition: str|None, document_id: int, page: int, quote: str, proposed_by, state, version: int, label: str =
    DRAFT_LABEL, rule_kind: str = RULE_KIND, created_at, updated_at)`; `NewRow(zone_code, kind, activity_id,
    other_activity_id=None, status, condition=None, document_id, page, quote)`; `RowChanges(activity_id=None,
    other_activity_id=None, status=None, condition=None, page=None, quote=None)` (only set fields apply; `kind` is
    not editable); `ProposedRow(kind, activity_id, other_activity_id: str|None, status, condition: str|None,
    page: int, quote: str)` (produced by U3's patterns, stored by U4; here so both consume it from U1);
    `Confirmation(id: int, zone_code, state, fingerprint, vocabulary_fingerprint,
    vocabulary_status, row_count, accepted_incomplete: bool, unread_pages: int, unread_documents: int,
    confirmed_by_id, confirmed_by_name, confirmed_at, nonce: str, audit_key: str)` (one attempt of one reviewer,
    R4, R17); `ZoneTable(zone_code, label, documents:
    list[DocumentRead], page_counts: dict[int, dict[PageSource, int]], rows: list[ActivityRow],
    pending_fingerprint: str, confirmation: Confirmation|None, confirmation_current: bool, unread_pages,
    unread_documents, vocabulary_status, vocabulary_fingerprint)`; `Citation(zone_document_id, document_id,
    file_name, sha256, page, quote, rule_kind = RULE_KIND)`; `ActivityAnswer(zone_code, query, activity_id|None,
    answer, reason: str|None, stale_because: str|None, conditions: list[str], citations: list[Citation], candidates: list[str],
    confirmation_id: int|None, confirmed_at|None, labels: dict[str, str])`; `Neighbour(lot_id: int, activity_id:
    str|None)`; `AdjacencyFinding(row_id, partner_activity_id|None, condition|None, citation, outcome,
    why: FindingWhy|None, neighbour_lot_ids: list[int])` (`why` set iff `outcome == "not_evaluable"`);
    `NeighbourAnswer(zone_code, lot_id, query, activity_id|None, answer, reason: str|None, stale_because: str|None,
    reasons: list[str],
    findings: list[AdjacencyFinding], neighbours_checked: int, confirmation_id|None, labels: dict[str, str])`;
    `ZoneDocumentRef(id: int, zone_code: int, doc_type: str, file_name: str)`; `DocumentOutcome(zone_document_id,
    file_name, outcome, pages: int, ocr_pages: int, unread_pages: int, rows_proposed: int, skipped_clauses: dict[str,
    int])`; `ExtractionReport(zone_code, documents: list[DocumentOutcome])`.
  - Model validators shared by `ActivityRow`, `NewRow` and `ProposedRow`: `conditional` iff `condition` is a non-empty string;
    `kind="activity"` requires `other_activity_id is None`; `kind="adjacency"` forbids status `allowed`; quote
    length within `QUOTE_MIN..QUOTE_MAX` after trimming.
  - Errors: `ActivitiesError(Exception)`; `ZoneNotFound`, `RowNotFound`, `DocumentNotFound` (subclasses);
    `ReviewRefused(ActivitiesError)` with attribute `reason: str`; `ExtractionRefused(ActivitiesError)` with
    `reason`.
  - Protocols: `ZoneDirectory` (`zone_exists(zone_code) -> bool`, `zone_documents(zone_code) ->
    list[ZoneDocumentRef]`, `all_documents() -> list[ZoneDocumentRef]` (every zone, every type, for R10),
    `lot_zone(lot_id) -> int|None`); `OcrEngine` (`read_page(content: bytes, media_type:
    MediaType, page_number: int) -> str|None`, page numbers from 1; a JPEG has one page); `NeighbourSource` (`neighbours(zone_code: int, lot_id: int) -> list[Neighbour]|None`).
  - Public functions: `get_zone_table(zone_code) -> ZoneTable`; `add_row(new: NewRow, actor: Actor) ->
    ActivityRow`; `edit_row(row_id, expected_version, changes: RowChanges, actor) -> ActivityRow`;
    `reject_row(row_id, expected_version, actor) -> ActivityRow`; `confirm_zone(zone_code, expected_fingerprint,
    actor, *, accept_incomplete=False) -> Confirmation`; `check_activity(zone_code, activity) -> ActivityAnswer`;
    `check_neighbours(zone_code, lot_id, activity) -> NeighbourAnswer`; `extract_zone(zone_code, *,
    documents_dir: Path|None = None, document_id: int|None = None) -> ExtractionReport`; `load_vocabulary() ->
    Vocabulary`; `health() -> ModuleHealth`.
  - `settings.py`: `DalilaActivitiesSettings(BaseSettings)`, `env_prefix="DALILA_ACTIVITIES_"`,
    `env_file=REPO_ROOT / ".env"`, `extra="ignore"` (copy `dalila_data/settings.py`): `store: Literal["db",
    "memory"] = "db"`; `documents_dir: Path|None = None`; `config_file: Path|None = None` (None means the packaged
    `config/activities.yaml`; relative paths resolve against `REPO_ROOT`); `max_pdf_bytes: int = 25 * 2**20`;
    `max_pdf_pages: int = 300`; `max_text_chars: int = 1_000_000`; `extract_timeout_s: float = 60`;
    `pdf_memory_mb: int = 1024`; `min_page_chars: int = 20`; `ocr_engine: Literal["none"] = "none"`. Helpers
    `config_path()`, `documents_path()`; `get_settings()` with `lru_cache`.
  - `service.py`: providers that tests monkeypatch: `store()` (memory: one module-global `store.MemoryStore`;
    db: `adapters.sql.SqlStore(kernel.db.get_engine())`), `vocabulary()` (cached `vocabulary.load_vocabulary(
    settings.config_path())`), `zone_directory()` (`ports.DalilaZoneDirectory()`), `ocr_engine()`
    (`ports.NoOcrEngine()`), `neighbour_source()` (`ports.UnavailableNeighbours()`); `_reset_for_tests()` clears
    the memory store, the vocabulary cache and the settings cache. Every public function delegates with lazy
    imports: review functions to `review.<same name>(store(), ...)`, checks to `checks.check_activity(store(),
    vocabulary(), ...)` and `checks.check_neighbours(store(), vocabulary(), zone_directory(), neighbour_source(),
    ...)`, extraction to `ingest.extract_zone(store(), zone_directory(), vocabulary(), ocr_engine(),
    get_settings(), ...)`. Signatures of those module functions are fixed in U4, U7, U8, U9. `health()`: `ok` when
    the vocabulary loads and `store().ping()` is true, `down` with the exception type only (as
    `dalila_data/service.py:28-37`), `db_schema=SCHEMA`.
  - `tests/conftest.py`: autouse fixture calling `service._reset_for_tests()` before and after each test.
  - `migrations/dalila_activities_0001_schema.py`: revision `dalila_activities_0001`, `down_revision = None`,
    `SCHEMA = "dalila_activities"`, creates the schema only (copy `dalila_data_0001_schema.py`).
  - `platform/pyproject.toml`, two one-line insertions: `"modules.dalila_activities" = ["config/*.yaml"]` after
    line 51 (`"modules.dalila_tools" = ["config/*.yaml"]`); `"modules.dalila_activities",` as a new line after
    line 80 (`"modules.dalila_tools",`). pypdf is already a dependency (line 32): do **not** add it again.
- **Tests:** `tests/test_contract.py`: `test_conditional_requires_a_condition`, `test_condition_only_when_conditional`,
  `test_activity_row_has_no_partner`, `test_adjacency_cannot_be_allowed`, `test_quote_length_bounds` (9 and 1001
  refused, 10 and 1000 accepted), `test_importing_the_contract_does_not_import_the_service`,
  `test_settings_prefix_and_defaults` (env `DALILA_ACTIVITIES_MAX_PDF_PAGES` is read; defaults as listed),
  `test_labels_have_french_and_arabic`, `test_finding_why_only_when_not_evaluable`,
  `test_confirmation_action_requires_validation_in_audit` (`modules.audit.contract.requires_validation(
  ACTION_ZONE_CONFIRMED)` is true; the row and abandoned actions are not).
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_contract.py app/tests/test_architecture.py app/tests/test_schema_isolation.py -rs && lint-imports` is green.

### U2: Bounded PDF extractor

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1 (its tests import `modules.dalila_activities.extract_pdf`, which needs U1's package
  `__init__.py` and `tests/__init__.py`; the code imports nothing else from U1)
- **Files:** `extract_pdf.py`, `pdf_child.py`, `tests/pdf_factory.py`, `tests/test_extract_pdf.py`.
- **Change:**
  - `extract_pdf.py`: `class PdfExtractFailed(Exception)` with `reason` in `too_large|encrypted|extract_failed|
    extract_timeout` and a message equal to the reason; `PdfPages(pages: tuple[str, ...])` (frozen dataclass);
    `extract_pdf(body: bytes, *, timeout_s: float, max_pages: int, max_text_chars: int, memory_mb: int,
    command: list[str] | None = None) -> PdfPages`. Runs `subprocess.run(command or [sys.executable, "-m",
    "modules.dalila_activities.pdf_child", str(max_pages), str(max_text_chars), str(memory_mb)], input=body,
    stdout=PIPE, stderr=DEVNULL, timeout=timeout_s, cwd=<platform dir>, check=False)`. `TimeoutExpired` gives
    `extract_timeout`; nonzero exit, invalid JSON or wrong shape gives `extract_failed`; child JSON
    `{"ok": false, "reason": r}` with `r` in `too_large|encrypted` raises that reason. Use `subprocess`, not
    `multiprocessing` (Celery prefork workers are daemonic). No exception message carries PDF text.
  - `pdf_child.py`: reads stdin bytes, sets `resource.setrlimit(RLIMIT_AS, (mb * 2**20,) * 2)` first, then imports
    pypdf; `PdfReader(BytesIO(data), strict=False)`; encrypted gives `encrypted`; more than `max_pages` pages gives
    `too_large`; running total of extracted characters above `max_text_chars` gives `too_large`; writes
    `{"ok": true, "pages": [str, ...]}` (one string per page, `extract_text() or ""`); any `BaseException` gives
    `{"ok": false, "reason": "extract_failed"}`; never writes to stderr.
  - `tests/pdf_factory.py`: `make_pdf(pages: list[str | None]) -> bytes` building a valid PDF by hand (catalog,
    pages, one content stream per page using the standard Helvetica font with `/WinAnsiEncoding`, strings encoded
    cp1252 with `(`, `)`, `\` escaped, one `Tj` per line; `None` gives a page with an empty content stream, which
    stands for a scanned page), with a correct xref table. `make_encrypted_pdf(text) -> bytes` via
    `pypdf.PdfWriter(clone_from=...)` and `encrypt("x", algorithm="RC4-40")`.
- **Tests:** `test_text_pages_come_back_one_string_per_page` (French accents survive),
  `test_blank_page_comes_back_empty`, `test_page_count_at_limit_is_read` (pages == max_pages) and
  `test_one_page_over_the_limit_is_too_large`, `test_text_over_the_character_limit_is_too_large`,
  `test_encrypted_pdf_is_refused`, `test_garbage_bytes_fail_without_text_in_the_error`,
  `test_timeout_is_reported` (`command=[sys.executable, "-c", "import time; time.sleep(5)"]`, `timeout_s=0.5`),
  `test_memory_cap_fails_closed` (real child, `memory_mb=1`: `extract_failed`), `test_no_multiprocessing_import`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_extract_pdf.py -rs` is green.

### U3: Vocabulary and clause patterns

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1 (contract models `Vocabulary`, `VocabularyEntry`, `Cues`, `ProposedRow`)
- **Files:** `config/activities.yaml`, `vocabulary.py`, `clauses.py`, `tests/test_vocabulary.py`,
  `tests/test_clauses.py`.
- **Change:**
  - `config/activities.yaml`: header comment in French stating the file is `to_confirm`, why (no AFI
    classification available), and that ids are stable keys used by confirmed tables. Keys: `version: 1`,
    `status: to_confirm`, `specification_doc_types: [cahier_charges]` (the import's two document types are
    `cahier_charges` and `plan_lotissement`; only the first is a specification),
    `cues` (normalised prefixes) with at least: forbidden `interdi`, `prohib`, `ne sont pas autoris`,
    `n'est pas autoris`, `non autoris`, `ne sont pas admis`, `n'est pas admis`, `non admis`,
    `ne peut etre implant`, `ne peuvent etre implant`, `exclu`; allowed `autoris`, `admis`, `permis`,
    `peut etre implant`, `peuvent etre implant`; conditional `sous reserve`, `a condition`, `a la condition`, `sauf`,
    `soumis a autorisation`, `soumise a autorisation`, `soumises a autorisation`, `soumis a l'avis`, `moyennant`;
    adjacency `voisin`, `contigu`, `adjacent`, `mitoyen`, `a proximite`, `distance`, `eloign`. `entries`: the nine
    families of the Approach with ids `agro_food`, `building_materials`, `mechanical_metal`,
    `electrical_electronic`, `chemical`, `textile_clothing`, `leather_footwear`, `miscellaneous_industry`,
    `logistics_storage`, French and Arabic labels, and French terms in singular and plural forms; no term is a
    bare generic word (`industrie`, `activité`), and no term belongs to two entries.
  - `vocabulary.py`: `normalise_with_map(text) -> tuple[str, list[int]]` (casefold, NFKD with combining marks
    dropped, `’` to `'`, whitespace runs to one space; `map[i]` is the original index of normalised character
    `i`); `normalise(text) -> str`; `load_vocabulary(path: Path) -> Vocabulary` (`yaml.safe_load`; status through
    the `active|inactive*|else to_confirm` rule of `proc_rules`; refuses the whole file with `ValueError` on a
    duplicate id, a bad id, an empty term, a term shared by two entries, an unknown key; fingerprint = SHA-256 of
    the canonical JSON of the parsed file); `find_activities(vocab, normalised_text) -> list[tuple[str, int,
    int]]` (whole-word, longest first, overlaps dropped, ordered by position); `resolve(vocab, query) ->
    tuple[str|None, list[str]]` (rule of the Approach's activity check, step 2).
  - `clauses.py`: uses the contract's `ProposedRow`; `PageProposal(rows: list[ProposedRow], skipped: dict[str, int])`; `segment(text) -> list[tuple[int,
    int]]` (original offsets); `classify(normalised_clause, cues) -> str` returning a status or
    `ambiguous|no_status_cue`; `propose(vocab, page_text, page_number) -> PageProposal` (rules of the Approach,
    "Clause patterns"). `quote = page_text[start:end].strip()`; `condition` is an original-text slice.
- **Tests:** `test_vocabulary.py`: `test_shipped_file_loads_and_is_to_confirm`,
  `test_shipped_specification_types_are_cahier_charges_only`, `test_shared_term_refuses_the_file`,
  `test_duplicate_id_refuses_the_file`, `test_unknown_status_is_to_confirm`, `test_fingerprint_changes_with_a_term`,
  `test_accents_and_case_are_ignored`, `test_longest_term_wins`, `test_resolve_exact_id_term_ambiguous_unknown`,
  `test_offset_map_points_back_to_the_original`. `test_clauses.py` (invented sentences only):
  `test_forbidden_sentence`, `test_negated_allowed_is_forbidden`, `test_allowed_sentence`,
  `test_conditional_keeps_the_condition_text`, `test_forbidden_except_is_conditional`,
  `test_both_cues_is_skipped_ambiguous`, `test_activity_without_cue_is_skipped`,
  `test_clause_without_activity_is_ignored`, `test_two_activities_give_two_rows`,
  `test_adjacency_pair_and_single`, `test_allowed_adjacency_is_skipped`, `test_quote_is_an_exact_slice_of_the_page`
  (R2), `test_clause_of_9_chars_dropped_10_kept`, `test_long_clause_cut_at_1000`, `test_bullets_and_semicolons_split`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_vocabulary.py modules/dalila_activities/tests/test_clauses.py -rs` is green.

### U4: Store protocol and memory store

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1 (contract models, `ProposedRow` included)
- **Files:** `store.py`, `tests/store_cases.py`, `tests/test_store_memory.py`.
- **Change:** `store.py` defines `ActivityStore(Protocol)` and `MemoryStore` (one store-wide `threading.RLock`
  held by every method, which is the memory form of the zone lock of R15; ids from counters; aware UTC
  timestamps). `CurrentFingerprint = Callable[[list[ActivityRow], list[DocumentRead]], str]` (all rows and all
  document versions of the zone; the caller's function filters). Methods:
  - Reads: `get_document(document_id) -> DocumentRead|None`; `document_by_sha(zone_document_id, sha256) ->
    DocumentRead|None`; `current_document(zone_document_id) -> DocumentRead|None`; `list_documents(zone_code) ->
    list[DocumentRead]` (every version, `current` flag set); `pages(document_id) -> list[Page]`;
    `get_page(document_id, number) -> Page|None`; `get_row(row_id)`; `list_rows(zone_code) -> list[ActivityRow]`;
    `get_confirmation(confirmation_id)`; `active_confirmation(zone_code) -> Confirmation|None`;
    `snapshot(confirmation_id) -> list[ActivityRow]`; `ping() -> bool`.
  - `save_extraction(zone_code, zone_document_id, file_name, sha256, pages: list[tuple[int, PageSource, str]],
    rows: list[ProposedRow], at) -> DocumentRead`: under the zone lock, one atomic write that makes every other
    version of that `zone_document_id` non-current, inserts the document (`current=True`, `read_at = last_read_at
    = at`), its pages, and its rows as `pending`, `proposed_by="pattern"`, version 1 (R12).
  - `make_current(document_id, at) -> DocumentRead`: under the zone lock, makes this version the only current one
    of its `zone_document_id` and sets `last_read_at = at`; no page or row is written (R8, R12).
  - `insert_row(new: NewRow, proposed_by) -> ActivityRow`; `save_row(row: ActivityRow, expected_version) ->
    ActivityRow|None` (under the zone lock; `None` when the stored version differs; the saved row has version + 1).
  - `begin_confirmation(zone_code, expected_fingerprint, current_fingerprint, vocabulary_fingerprint,
    vocabulary_status, actor, accepted_incomplete, unread_pages, unread_documents, nonce) -> Confirmation|None`:
    under the zone lock, computes `current_fingerprint(list_rows(zone), list_documents(zone))`; returns `None` when
    it differs from `expected_fingerprint` (the caller raises `table_changed`); else **always inserts a new**
    `pending_audit` attempt for `actor` with a snapshot of the kept rows and `audit_key` in the R4 format; it never
    reuses or changes another attempt (R4).
  - `activate_confirmation(confirmation_id, current_fingerprint) -> tuple[ActivationResult, Confirmation]`: the
    compare-and-set of R11, in one transaction under the zone lock, deciding `not_pending`, `abandoned`,
    `already_confirmed` or `activated` in that order.
  - `fail_confirmation(confirmation_id) -> None`: under the zone lock, `pending_audit` becomes `audit_failed`; any
    other state is left alone.
  - `tests/store_cases.py`: a behavioural suite of functions taking a store factory, reused unchanged by U6.
- **Tests:** `tests/test_store_memory.py` runs every case: `test_extraction_is_saved_with_pages_and_rows`,
  `test_new_version_becomes_current`, `test_restoring_an_old_version_makes_it_current` (A, B, then A again: A is
  the only current version, no new page or row, `last_read_at` moved; R12), `test_save_row_refuses_a_stale_version`,
  `test_begin_refuses_a_moved_fingerprint`, `test_begin_always_creates_a_new_attempt` (same zone, same fingerprint,
  two actors: two attempts, distinct ids and nonces, each with its own actor, neither changed by the other),
  `test_activate_pending_and_current_switches`, `test_activate_after_the_table_moved_abandons`,
  `test_activate_same_fingerprint_as_active_is_already_confirmed`, `test_activate_twice_is_not_pending` (R11),
  `test_fail_marks_only_a_pending_attempt`,
  `test_snapshot_is_frozen_after_a_row_edit`, `test_one_active_confirmation_per_zone` (R7),
  `test_activation_marks_snapshot_rows_confirmed_without_new_versions`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_store_memory.py -rs` is green.

### U5: Port adapters

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1
- **Files:** `ports.py`, `tests/test_ports.py`.
- **Change:** `DalilaZoneDirectory` implements `ZoneDirectory` with `modules.dalila_data.contract` only:
  `zone_exists` via `get_zone(code) is not None`; `zone_documents` maps each `ZoneDocument` to `ZoneDocumentRef`
  (never reads `original_name`); `all_documents` via `list_zones()` then `zone_documents(code)` for each zone;
  `lot_zone` via `get_lot(lot_id).zone_code`. It reads no other `Lot` field.
  `NoOcrEngine.read_page(content, media_type, page_number)` returns `None`. `UnavailableNeighbours.neighbours` returns `None`.
- **Tests:** `test_directory_maps_zone_documents`, `test_all_documents_spans_every_zone`,
  `test_directory_unknown_zone`, `test_lot_zone_and_unknown_lot`
  (monkeypatch the `dalila_data` contract functions; no database), `test_no_ocr_engine_reads_nothing`,
  `test_unavailable_neighbours_returns_none`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_ports.py -rs && lint-imports` is green.

### U6: SQL store and migration of the tables

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1 (contract models; its `0001` migration already exists), U4 (protocol and the shared cases)
- **Files:** `adapters/sql.py`, `migrations/dalila_activities_0002_tables.py`, `tests/test_store_sql.py`, shared
  `platform/kernel/tests/test_migrations_all.py`. Follow `modules/dalila_data/migrations/` and
  `modules/proc_drafts/adapters/sql.py` exactly (add a `migrations/__init__.py` only if theirs has one).
- **Change:** `0002` (revision `dalila_activities_0002`, `down_revision = "dalila_activities_0001"`, frozen table
  copy) creates: `zone_locks` (`zone_code` PK; the lock row of R15); `documents` (`id` identity, `zone_code`,
  `zone_document_id`, `file_name`, `sha256`, `page_count`, `read_at`, `last_read_at`, `current` bool; unique
  `(zone_document_id, sha256)`; partial unique index `uq_documents_one_current (zone_document_id) WHERE current`);
  `pages` (`document_id` FK, `number`, `source` CHECK, `text`; PK `(document_id, number)`); `activity_rows` (all
  `ActivityRow` fields; CHECKs on `kind`, `status`, `state`, `proposed_by`, `conditional` iff condition not null,
  adjacency not allowed); `confirmations` (all `Confirmation` fields, `nonce` unique; CHECK on `state` with the six
  states; partial unique index
  `uq_confirmations_one_active (zone_code) WHERE state = 'active'`); `confirmed_rows` (`confirmation_id` FK plus the
  row fields). `SqlStore(engine)` implements the protocol with SQLAlchemy Core. Every write method runs in one
  `engine.begin()` whose first statements take the zone lock (R15): `INSERT INTO zone_locks (zone_code) VALUES
  (:z) ON CONFLICT DO NOTHING`, then `SELECT zone_code FROM zone_locks WHERE zone_code = :z FOR UPDATE`. The
  optimistic row lock is `UPDATE ... WHERE id = :id AND version = :expected`. `activate_confirmation` and
  `begin_confirmation` read the rows, documents and confirmation states after taking the lock, inside the same
  transaction; `activate_confirmation` reads the zone's active confirmation there too (R11). `SqlStore.zone_lock(zone_code)` is a context manager holding that lock in its own transaction, used
  by the lock test. `test_migrations_all.py`: one entry `"dalila_activities": {"alembic_version", "zone_locks",
  "documents", "pages", "activity_rows", "confirmations", "confirmed_rows"},` on a new line directly after the
  `"dalila_data": {...}` entry (lines 36-39), before `"identity"` (line 40).
- **Tests:** `tests/test_store_sql.py` (`pytestmark = [pytest.mark.integration, pytest.mark.skipif(not
  db_available(), ...)]`, a module-scoped temporary database migrated with `kernel.migrations.upgrade`): runs every
  case of `store_cases.py` (R7, R11, R12 included), plus `test_tables_match_the_migration` (drift guard as in
  `proc_drafts`), `test_second_active_confirmation_violates_the_index`, `test_second_current_version_violates_the_index`,
  and `test_row_write_waits_for_the_zone_lock` (R15: hold `zone_lock(z)` in the test thread, start `save_row` for a
  row of zone `z` in a second thread, assert it has not finished after 0.3 s, release, assert it finishes within
  5 s).
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_store_sql.py kernel/tests/test_migrations_all.py app/tests/test_schema_isolation.py -rs` is green
  (Postgres needed: skips locally, runs in CI and in the image test).

### U7: Review and confirmation (the trust gate)

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1, U3 (`resolve`, vocabulary ids), U4 (store), U12 (`quote_on_page`)
- **Files:** `review.py`, `tests/test_review.py`.
- **Change:** functions taking the store explicitly: `get_zone_table(store, directory, vocab, zone_code)`,
  `add_row(store, vocab, new, actor)`, `edit_row(store, vocab, row_id, expected_version, changes, actor)`,
  `reject_row(store, row_id, expected_version, actor)`, `confirm_zone(store, directory, vocab, zone_code,
  expected_fingerprint, actor, accept_incomplete)`, `table_fingerprint(rows, documents, vocabulary_fingerprint) ->
  str` (exactly R3), and `current_fingerprint_for(vocab)` returning the `CurrentFingerprint` callable passed to the
  store. Refusals with `ReviewRefused`: `row_decided` (editing or rejecting a rejected row), `row_changed` (stale
  version), `unknown_activity`, `document_not_in_zone`, `document_not_current` (add or re-cite to a non-current
  version), `page_out_of_range`, `page_unread`, `quote_not_on_page` (R2, through `quotes.quote_on_page` only, never
  `vocabulary.normalise`); `confirm_zone` refusals in the Approach's order. `get_zone_table` computes
  `unread_documents` from `directory.zone_documents` filtered by `vocab.specification_doc_types` without a current
  version, `pending_fingerprint` (R3) and `confirmation_current` (R5: document versions and vocabulary
  fingerprint). Editing a `confirmed` row sets it back to `pending`. `confirm_zone`: checks the refusals, then
  `store.begin_confirmation(..., nonce=uuid4().hex)` (`None` gives `table_changed`), then the audit write built from
  the returned attempt (its `confirmed_by_id`, its `audit_key`; R17), on any exception `store.fail_confirmation(id)`
  and re-raise (R4), then `store.activate_confirmation(...)`: `abandoned` records `ACTION_CONFIRMATION_ABANDONED`
  (details `zone_code`, `confirmation_id`; no validation) and raises `ReviewRefused("superseded")`;
  `already_confirmed` raises `ReviewRefused("already_confirmed")` and records nothing more; `not_pending` raises
  `ReviewRefused("not_pending")`. Audit through `modules.audit.contract` only: `AuditEvent(dedupe_key, at,
  actor=actor.id, actor_kind="user", module="dalila_activities", action, target=f"zone:{zone_code}" or
  f"activity_row:{id}", sources=[SourceRef(kind="document", ref=f"zone_document:{id}") ...], details)`. Row actions
  (`ACTION_ROW_ADDED|EDITED|REJECTED`, dedupe key includes the row id and its new version) carry no validation.
  `ACTION_ZONE_CONFIRMED` always carries `actor=attempt.confirmed_by_id` and `validation=Validation(
  by=attempt.confirmed_by_id, at=..., decision="confirmed")`, supplied by `review.py` (R14, R17). `details` holds only `zone_code, row_id, version, kind, status, confirmation_id,
  fingerprint, vocabulary_fingerprint, vocabulary_status, row_count, accepted_incomplete, unread_pages,
  unread_documents`: no quote, condition or name. The audit write follows R4 (one `record` per attempt, its key
  unique through the nonce).
- **Tests:** (memory store, `AUDIT_STORE=memory` from `platform/conftest.py`, invented zone codes)
  `test_extracted_rows_are_labelled_a_valider`, `test_add_refuses_a_quote_not_on_the_page`,
  `test_add_refuses_a_case_folded_quote` (R2), `test_add_accepts_a_quote_with_different_line_breaks`,
  `test_add_refuses_an_unread_page`, `test_add_refuses_page_zero_and_past_the_end`,
  `test_add_refuses_a_non_current_document`, `test_edit_reverifies_the_quote`,
  `test_edit_with_a_stale_version_is_refused`, `test_rejected_row_cannot_change`,
  `test_confirm_refuses_a_changed_table` (R3), `test_fingerprint_changes_when_a_document_becomes_current` (R3),
  `test_confirm_refuses_conflicting_statuses`, `test_confirm_refuses_rows_on_a_non_current_document`,
  `test_confirm_refuses_incomplete_unless_accepted` (0 unread passes, 1 unread page refuses, accepted is recorded),
  `test_confirm_refuses_without_a_read_document`, `test_confirm_with_no_kept_row_is_allowed`,
  `test_confirm_refuses_a_row_whose_vocabulary_id_was_removed` (the id is dropped from the configuration and the
  vocabulary reloaded: `unknown_activity:<id>`), `test_confirm_refuses_an_unread_document_unless_accepted` (a listed
  `cahier_charges` document with no read version: `incomplete:0:1`; with `accept_incomplete=true` it confirms and
  records `unread_documents=1`),
  `test_confirmation_is_audited_with_validation_and_no_text` (R14: the stored entry has action
  `dalila_activities.zone_table.confirmed`, a `validation` with the actor and `confirmed`, and no quote, condition or
  name in `details`), `test_audit_rejects_the_action_without_validation` (R14: `audit.contract.record` of that
  action without validation raises `AuditRejected`), `test_audit_failure_leaves_the_zone_unconfirmed` (monkeypatch
  `modules.audit.contract.record` to raise `AuditWriteFailed`; the attempt is `audit_failed`, nothing is active) and
  `test_retry_after_audit_failure_is_a_new_attempt` (R4: a new id and nonce, one confirmation entry for it),
  `test_b_confirms_after_a_audit_failure` (R17), `test_concurrent_same_fingerprint_one_active` (R11, R17: two
  threads; the patched `audit.contract.record` waits on a `threading.Barrier(2)` so both attempts are past `begin`
  before either activates), `test_interleaved_confirmations_keep_the_newer` (R11, exactly the decision-maker's
  interleaving: monkeypatch `modules.audit.contract.record` so that A's call, before returning, runs B's whole flow:
  B edits a row, confirms with the new fingerprint (C2 begins, is recorded and activated); A's
  `confirm_zone` then raises `ReviewRefused("superseded")`; C1 is `abandoned`, C2 is `active`, an
  `abandoned` audit entry names C1, and `store.active_confirmation(zone)` is C2 with C2's snapshot; no import of
  `checks.py`, which is built in the same wave), `test_reconfirmation_supersedes_the_previous`,
  `test_edit_of_a_confirmed_row_returns_it_to_pending`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_review.py -rs` is green.

### U8: Activity check and neighbour check

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1, U3 (`resolve`), U4 (store; tests seed documents with `save_extraction`/`make_current` and
  confirmations with `begin_confirmation` and `activate_confirmation`, passing a fingerprint callable of their own,
  without `review.py`)
- **Files:** `checks.py`, `tests/test_checks.py`.
- **Change:** `check_activity(store, vocab, zone_code, activity) -> ActivityAnswer` and
  `check_neighbours(store, vocab, directory, neighbours: NeighbourSource, zone_code, lot_id, activity) ->
  NeighbourAnswer`, exactly as the Approach's algorithms (R1, R5, R13); `staleness(store, vocab, confirmation) ->
  str|None` (`document_changed` when a document version cited by its snapshot is not current, else
  `vocabulary_changed` when `vocab.fingerprint != confirmation.vocabulary_fingerprint`, else `None`), used by both
  checks before anything else; `citation_for(store, row) -> Citation` reads the
  document; `labels` filled from `STATUS_LABELS` and `NEIGHBOUR_LABELS`. Pure code: no model, no network, no `dalila_data` call except
  through `directory.lot_zone`.
- **Tests:** activity: `test_check_before_confirmation_is_not_confirmed` (R1), `test_forbidden_with_citation`,
  `test_allowed`, `test_conditional_lists_conditions`, `test_no_clause_is_unknown`,
  `test_unknown_and_ambiguous_activity`, `test_query_of_200_chars_accepted_201_refused`,
  `test_blank_query_refused`, `test_edit_after_confirmation_does_not_change_the_answer` (R1),
  `test_new_document_version_makes_the_confirmation_stale` (R5), `test_vocabulary_change_makes_the_confirmation_stale`
  (R5, the red team's case: confirmed table forbids X; a term of X moves to allowed Y; the reloaded vocabulary is
  passed; activity and neighbour checks answer `not_confirmed` with `stale_because="vocabulary_changed"`),
  `test_revisions_a_b_a_make_a_confirmation_on_b_stale`
  (R5, R12: versions A then B read, a confirmation citing B is active; A is restored with `make_current`; the
  activity check answers `not_confirmed` / `confirmation_stale`), `test_adjacency_rows_do_not_answer_the_activity_check`.
  Neighbour (fake `NeighbourSource` and fake `ZoneDirectory`): `test_neighbours_not_confirmed`,
  `test_lot_not_found_and_lot_in_another_zone`, `test_no_adjacency_rule`,
  `test_unavailable_source_is_undetermined_and_lists_the_rules` (`reasons == ["neighbours_unavailable"]`),
  `test_breach_names_the_neighbour_lot_and_is_incompatible`, `test_pair_rule_is_symmetric`, `test_same_activity_pair`,
  `test_all_neighbours_clear_is_compatible`, `test_unknown_neighbour_activity_is_not_evaluable`,
  `test_clear_plus_conditional_is_undetermined` (R13: one clear finding and one conditional rule give `undetermined`
  with `reasons == ["conditional_rule"]`), `test_rule_without_partner_is_not_evaluable`,
  `test_breach_wins_over_not_evaluable` (R13), `test_every_finding_carries_a_citation`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_checks.py -rs` is green.

### U9: Ingestion and command line

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1, U2 (extractor, `pdf_factory`), U3 (`propose`), U4 (store), U5 (default ports for the CLI),
  U7 (`status` prints `review.get_zone_table` through the service)
- **Files:** `ingest.py`, `__main__.py`, `tests/test_ingest.py`, `tests/test_cli.py`.
- **Change:** `extract_zone(store, directory, vocab, ocr, settings, zone_code, *, documents_dir=None,
  document_id=None) -> ExtractionReport` as the Approach's steps 1 to 4: `ZoneNotFound` for an unknown zone;
  `ExtractionRefused("documents_dir_unset")` when neither argument nor setting names a folder, or
  `("no_specification_types")` when the configured list is empty and no `document_id` is given;
  `DocumentNotFound` for a `document_id` not in the zone; per document, in order: `unsafe_file_name` and
  `ambiguous_file_name` (R10: split the stored name on `/`, refuse absolute, backslash, NUL, any `..`, an empty or
  `.`/`..` final component; join only the final component to the folder; the resolved path must lie inside the
  resolved folder and be a regular file; the final component must be held by exactly one record of
  `directory.all_documents()`, computed once per run, across every zone and type), `file_missing`,
  `unsupported_format` (final extension, case-insensitive, not `.pdf`, `.jpg` or `.jpeg`; nothing read),
  `too_large` (R16: a `stat` fast path, then `read_bounded(path, settings.max_pdf_bytes, opener=open)` reads at most
  limit + 1 bytes from the one opened file and refuses when more arrive; `opener` is injectable for the test),
  `content_mismatch` (`%PDF-` or `FF D8 FF` prefix missing), SHA-256; then
  `store.document_by_sha`: the current version gives `already_read` (`make_current` only refreshes `last_read_at`,
  R8), a stored non-current version gives `restored` (`make_current`, no extraction, R12), otherwise it is read.
  A PDF: `extract_pdf` with the settings' bounds (reasons map to outcomes), pages under `min_page_chars` non-space
  characters to `ocr.read_page(content, "application/pdf", n)`. A JPEG: one page, `ocr.read_page(content,
  "image/jpeg", 1)`, `page_count` 1, no child process. OCR text gives source `ocr`, `None` gives `unread` with
  empty text. `propose` on every page with text, then `store.save_extraction`. One document failing never stops
  the next. `__main__.py`: argparse, `extract --zone N
  [--document-id ID] [--documents-dir DIR]` prints one JSON line per document outcome (no page text) and exits 0
  when every outcome is `read`, `already_read` or `restored`, 1 otherwise, 2 for a usage error, an unknown zone or a refused
  extraction; `status --zone N` prints the zone table summary (counts per state, fingerprint, confirmation id and
  whether current), never quotes. Uses the `service` providers.
- **Tests:** `test_ingest.py` (fake directory, memory store, PDFs from `pdf_factory` written to `tmp_path`):
  `test_text_pdf_proposes_rows_citing_page_numbers`, `test_same_file_twice_adds_nothing` (R8),
  `test_changed_file_is_a_new_version`, `test_revisions_a_b_a_restore_a` (R12: bytes A, then B, then A again in
  the folder: outcomes `read`, `read`, `restored`; A's version is the only current one and no page or row was
  added on the third run), `test_stored_name_with_folders_resolves_its_final_component`
  (`some/sub/dir/x.pdf` reads `<folder>/x.pdf`), `test_unsafe_names_are_refused` (`../x.pdf`, `a/../x.pdf`,
  `/abs/x.pdf`, `a\x.pdf`, `a/`, `a/..`, a NUL), `test_symlink_out_of_the_folder_is_refused`,
  `test_same_final_component_twice_is_ambiguous`, `test_same_final_component_in_two_zones_is_ambiguous` (R10: zones
  901 and 902, records `a/spec.pdf` and `b/spec.pdf`: extracting either zone refuses its record as
  `ambiguous_file_name`), `test_file_growing_after_stat_is_too_large` (R16), `test_missing_file_is_reported_and_the_next_is_read`,
  `test_size_at_limit_read_one_byte_over_refused`, `test_pdf_extension_with_other_bytes_is_a_mismatch`,
  `test_doc_is_refused_as_unsupported_format_without_reading`, `test_extension_case_is_ignored`,
  `test_jpg_goes_to_ocr_and_is_unread_without_engine`, `test_jpg_with_fake_engine_is_ocr_and_proposes`,
  `test_page_with_19_chars_goes_to_ocr_20_does_not`, `test_scanned_page_without_engine_is_unread`,
  `test_scanned_page_with_fake_engine_is_ocr_and_proposes`, `test_documents_dir_unset_is_refused`,
  `test_empty_type_list_requires_a_document_id`, `test_type_match_ignores_case_and_accents`.
  `test_cli.py`: `test_extract_exit_codes` (0, 1, 2), `test_output_has_no_page_text`, `test_status_summary`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_ingest.py modules/dalila_activities/tests/test_cli.py -rs` is green.

### U10: HTTP routes and app wiring

- **Module:** `platform/modules/dalila_activities`, `platform/app`
- **Depends on:** U1 (service), U3 and U4 (health reads the vocabulary and pings the store), U5, U7, U8
- **Files:** `adapters/http.py`, `platform/app/tests/test_dalila_activities_wiring.py` (new), shared
  `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`, `platform/conftest.py`.
- **Change:**
  - `adapters/http.py`: `router = APIRouter(prefix="/dalila/activities")`, no path parameters (ids in query or
    body, so `SAMPLE_PARAMS` is untouched); bodies `extra="forbid"`; the actor only from `request.state.user`
    (`Actor(id=user.id, name=user.display_name)`, as `proc_drafts/adapters/http.py:42-46`). Routes:
    `GET /dalila/activities/zone?zone_code=` (ZoneTable); `POST /dalila/activities/rows` (NewRow);
    `POST /dalila/activities/rows/edit` (`row_id, expected_version, changes`); `POST /dalila/activities/rows/reject`
    (`row_id, expected_version`); `POST /dalila/activities/zone/confirm` (`zone_code, expected_fingerprint,
    accept_incomplete=false`); `GET /dalila/activities/check?zone_code=&activity=`;
    `GET /dalila/activities/neighbour-check?zone_code=&lot_id=&activity=`. Errors: `RowNotFound`,
    `DocumentNotFound`, `ZoneNotFound` 404; `ReviewRefused` 409 with `{"reason": ...}`; `ValueError` 422;
    `AuditWriteFailed` 503.
  - `platform/app/api.py`: import line `from modules.dalila_activities.adapters.http import router as
    activities_router` on a new line after line 15 (`audit_router`), before line 16 (`dalila_sources_router`), the
    sorted position; `# Dalila (activity rules)` and `"dalila_activities",` on new lines after line 39
    (`"dalila_sources",`) in `MODULES`; `activities_router` appended to the router tuple (line 58, after
    `dalila_sources_router`).
  - `platform/app/access.py`: one block after line 20 (`PLANNING`), with a comment line: `ACTIVITY_REVIEWERS:
    frozenset[Role] =
    frozenset({"dalila_admin"})` and `ACTIVITY_READERS: frozenset[Role] = frozenset({"dalila_admin",
    "afi_agent"})` (kept separate from `SOURCE_REVIEWERS` at line 27, which has another purpose);
    `"dalila_activities",` on its own line after line 34 (`"dalila_sources",`) in `_HEALTH_MODULES`; one POLICY
    block of 7 entries directly after line 41 (the health comprehension): GET zone, check, neighbour-check to
    `ACTIVITY_READERS`; the four POSTs to `ACTIVITY_REVIEWERS`.
  - `platform/app/tests/test_access.py`: `"dalila_activities"` added to `_HEALTH` (line 182, after
    `"dalila_sources"`); one block of 7 `LITERAL_MATRIX` entries with literal role sets directly after line 187
    (the health comprehension); in the count assert (line 249) change the leading `21` to `22`, append `+ 7`, and
    add `; dalila activities: 7` to the comment on line 248. `SAMPLE_PARAMS` (line 47) is untouched.
  - `platform/conftest.py`: one comment line and `os.environ["DALILA_ACTIVITIES_STORE"] = "memory"` inserted
    directly after line 26 (`AUDIT_STORE`).
- **Tests:** `test_dalila_activities_wiring.py` (`signed_in_client`, memory stores, `service._reset_for_tests()`,
  `service.zone_directory` monkeypatched to a fake, rows seeded through `service.store().save_extraction` with an
  invented page): `test_reviewer_sees_rows_labelled_a_valider_and_a_fingerprint`,
  `test_reader_cannot_confirm` (`afi_agent` gets 403), `test_check_before_confirmation_is_not_confirmed`,
  `test_confirm_then_check_cites_the_clause_and_audits` (audit `list_events(module="dalila_activities")` holds one
  `dalila_activities.zone_table.confirmed` with `validation`), `test_stale_fingerprint_is_409`,
  `test_neighbour_check_without_source_is_undetermined`, `test_actor_comes_from_the_session_not_the_body`
  (a body `actor` field is 422). Plus the existing `test_access.py` matrix, which now covers the 7 routes.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_dalila_activities_wiring.py app/tests/test_api.py -rs && lint-imports` is green.

### U11: Documentation and boundary tests

- **Module:** `platform/modules/dalila_activities`, root docs
- **Depends on:** U2, U3, U4, U5, U6, U7, U8, U9, U10, U12 (the boundary test scans every production file of the
  module, `adapters/http.py` included; the README documents them)
- **Files:** `README.md` (module, French), `tests/test_boundaries.py`,
  `platform/app/tests/test_dalila_activities_end_to_end.py` (new), shared `README.md` (root), `.env.example`.
- **Change:**
  - Module `README.md`: what the module does; the documents folder and that the PDFs are not in the repository;
    `python -m modules.dalila_activities extract|status`; the review and confirmation flow and roles; the two
    checks and their answers; the file-name rule (only the final component of the stored name is looked up) and
    the formats (PDF read, JPEG sent to OCR, others refused); limits: no OCR engine (JPEGs and scanned pages stay
    unread), French cues only (Arabic cues are not written), clauses split across pages, the neighbour comparison
    answers `undetermined` until a non-personal neighbour activity source exists (lot nature codes are not
    interpreted); the vocabulary is a `to_confirm` seed and **AFI's own list replaces it without a code change**
    (edit `config/activities.yaml` or point `DALILA_ACTIVITIES_CONFIG_FILE` to another file).
  - Root `README.md`: one row in "État des modules" directly after the `dalila_sources` row (line 261) and one
    paragraph "**Règles d'activité de Dalila (`dalila_activities`).**" directly after the "Lecteur de sources de
    Dalila" paragraph (lines 301-307), pointing to the module README.
  - `.env.example`: one block appended at the end of the file (after line 127), every line commented: `# DALILA_ACTIVITIES_STORE=db`,
    `# DALILA_ACTIVITIES_DOCUMENTS_DIR=`, `# DALILA_ACTIVITIES_CONFIG_FILE=`, and the five bounds with their
    defaults, under a French heading line. `app/tests/test_env_template.py` must stay green; do not edit it.
  - `tests/test_boundaries.py` (scans the module's `.py` files except `tests/`):
    `test_module_never_names_lot_holders` (no file contains `lot_holders`, `promoter` or `original_name`),
    `test_module_imports_no_model_or_network_client` (no import of
    `modules.inference`, `httpx`, `requests`, `openai`, `anthropic`, `urllib.request`, `socket`),
    `test_only_contracts_of_other_modules_are_imported` (every `modules.<other>` import ends in `.contract`).
  - `platform/app/tests/test_dalila_activities_end_to_end.py`, the verification on invented data (ruling R5 of
    round 2): `test_invented_documents_end_to_end`. In `tmp_path`, write invented files with real extensions: a
    text PDF with invented clauses (`pdf_factory.make_pdf`), a JPEG (minimal bytes starting `FF D8 FF`) and a `.doc`.
    Monkeypatch `service.zone_directory` with a fake whose records are written by the test (invented zone code,
    `doc_type="cahier_charges"`, stored names like `invented/zone/spec.pdf`, never `dalila_data`'s synthetic
    names, which have no extension) and set `DALILA_ACTIVITIES_DOCUMENTS_DIR` to `tmp_path`. Run
    `service.extract_zone`: outcomes `read`, `read` (JPEG, page `unread`), `unsupported_format`. Then through HTTP as
    `dalila_admin`: `GET /dalila/activities/zone` shows rows « à valider » and a fingerprint; confirm with
    `accept_incomplete=true`; `GET /dalila/activities/check` returns the status with the quoted clause; the audit
    store holds one `dalila_activities.zone_table.confirmed` entry naming the reviewer in actor and validation.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_boundaries.py app/tests/test_dalila_activities_end_to_end.py app/tests/test_env_template.py -rs` is green.

### U12: Quote check

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1 (package)
- **Files:** `quotes.py`, `tests/test_quotes.py`.
- **Change:** `collapse_whitespace(text: str) -> str` (every run of characters for which `str.isspace()` is true,
  NBSP included, becomes one ASCII space; leading and trailing space removed; nothing else changes) and
  `quote_on_page(quote: str, page_text: str) -> bool` (`collapse_whitespace(quote)` is non-empty and a substring of
  `collapse_whitespace(page_text)`). No casefold, no Unicode normalisation, no apostrophe mapping (R2). The module
  imports nothing from `vocabulary.py`.
- **Tests:** `test_quote_check_ignores_only_whitespace` (line breaks, tabs, NBSP and doubled spaces accepted),
  `test_quote_differing_by_case_is_refused`, `test_quote_differing_by_an_accent_is_refused` (`e` versus `é`, and a
  precomposed versus decomposed `é` is also refused, since nothing is normalised),
  `test_quote_differing_by_apostrophe_form_is_refused` (`'` versus `’`), `test_empty_quote_is_refused`,
  `test_quotes_does_not_import_vocabulary`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_quotes.py -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | The package, contract, settings, service facade and `0001` migration every later gate imports or collects |
| 2 | U2, U3, U4, U5, U12 | Each depends on U1 only (`ProposedRow` now lives in U1's contract, so U4 no longer needs U3); disjoint files |
| 3 | U6, U7, U8 | U6 needs U1, U4; U7 needs U1, U3, U4, U12; U8 needs U1, U3, U4 (its tests seed the store directly, and U7's tests do not import `checks.py`); disjoint files |
| 4 | U9, U10 | U9 needs U2, U3, U4, U5, U7; U10 needs U3, U4, U5, U7, U8; disjoint files (U9 owns `ingest.py` and `__main__.py`, U10 owns `adapters/http.py`, `app/` and `platform/conftest.py`) |
| 5 | U11 | Scans every production file, including U9's and U10's |

No unit's gate collects or imports a file written by another unit of the same wave.

## Test strategy

The plan states the behaviour (Approach and R1 to R17), each unit's tests assert it on invented inputs, and the code
sits between. Every refusal reason and boundary (quote 9/10/1000/1001, page 0 and past the end, 19/20 page
characters, page count at and over the limit, file size at and one byte over, 200/201 query characters, 0 and 1
unread pages) has a test.

- Pure tests (U1 to U5, U7 to U12 except U6) need no database and no network; PDFs are built by code; the extractor tests
  start a real child process with pypdf.
- `test_store_sql.py`, `test_migrations_all.py` and `test_schema_isolation.py` need Postgres: they skip locally
  when it is unreachable and run in CI and in the image test, where skipping fails the run.
- No test needs AFI's files, so no `afi_data` or `dalila_dump` marker is added. The real specifications cannot be
  tested here; the "Done when" hand check stays open (Part of #27).
- Commands: per unit as listed; the whole gate `cd platform && lint-imports && pytest -rs`.

## Edge cases

- A zone with no specification document listed, or listed with a missing file: `file_missing`, the zone cannot be
  confirmed (`no_document_read`).
- A PDF whose every page is scanned, or a JPEG specification: all `unread`, zero rows; confirmation needs
  `accept_incomplete`.
- A `.doc` specification: `unsupported_format`, counted in `unread_documents`; confirmation needs
  `accept_incomplete` or the file converted to PDF by a person.
- Two document records, in the same zone or in different zones, whose stored names differ only in their folders:
  both `ambiguous_file_name` (R10).
- A clause split across two pages: each half is a separate clause; a half without a cue is skipped. A reviewer adds
  the row citing one page (documented limit).
- Arabic-only specification: no French cue matches, so no rows are proposed; the reviewer adds rows by hand (terms
  may be Arabic; cues are French only by ruling, a stated limit).
- The same activity forbidden in one clause and allowed in another: confirmation refused (`conflicting_rows`).
- A row citing a document version that was replaced: confirmation refused; the old confirmation goes stale (R5).
- Two reviewers confirming at once: each call has its own attempt; on the same fingerprint the first activation
  wins and the other gets `already_confirmed`; a reviewer whose table moved gets `table_changed` at begin or
  `superseded` at activation; each attempt and audit entry names its own reviewer (R4, R11, R17).
- The vocabulary file is edited after confirmations: every confirmed zone answers `not_confirmed` until a person
  reconfirms it (R5), so a term moved between activities can never silently flip an answer.
- A file replaced by a larger one between `stat` and read: `too_large`, never read past the limit (R16).
- A document revised A, B, then back to A: A is current again (`restored`), rows citing B block the next
  confirmation, a confirmation citing B is stale (R5, R12).
- The audit write is slow or fails: nothing is active until it succeeds (R4); a confirmation that lost the race
  while waiting is abandoned and reported (R11).
- A neighbour rule with a distance condition next to a cleared pair rule: `undetermined`, never `compatible` (R13).
- Vocabulary edited after a confirmation: the confirmation is stale (R5); a removed id also makes the next
  confirmation refuse (`unknown_activity`) until the rows citing it are fixed.
- The vocabulary file is malformed: `load_vocabulary` refuses it, `health()` is `down`, checks raise rather than
  answering from a partial vocabulary.

## Project rules

- **Facts from code.** Statuses, conditions and citations are extracted by code patterns and confirmed by a
  person; the checks are code over the confirmed snapshot. No model decides or words an answer.
- **Humans decide.** Nothing here awards, approves, signs, notifies or pays. A zone table is used only after a
  person confirms it; the confirmation is audited under `dalila_activities.zone_table.confirmed`, which the audit
  module refuses without a `Validation`, and `review.py` always supplies it (R14).
- **Data protection.** No model call in this issue; specifications are public documents; the module never reads
  `lot_holders` or any personal field (R9, U11 test); the zone directory reads only `Lot.zone_code`. A future OCR
  engine goes through `inference` by task name (27-2).
- **Documents are data.** Page text is matched by code, never executed or sent to a model; the extractor runs in a
  bounded child process.
- **Citations.** Every rule stated carries document, page and quoted clause, labelled `contractual`.
- **Languages.** Status labels and the draft label in French and Arabic in the contract; vocabulary labels in both;
  the API returns codes plus labels. No screen in this issue.
- **Thin data labelled.** Tests use invented documents only; the module README states the specifications have not
  been processed.
- **Module boundaries.** Only `dalila_data.contract` and `audit.contract` are imported from other modules.

## Interaction surface

- **Contracts consumed:** `dalila_data.contract` (`get_zone`, `list_zones`, `zone_documents`, `get_lot`), `audit.contract`
  (`AuditEvent`, `SourceRef`, `Validation`, `record`, `AuditWriteFailed`, `AuditRejected`). Neither changes. No
  other module consumes `dalila_activities` yet; #26 (domain tools), #30 (conversation) and the agent will call
  `check_activity` and `check_neighbours` through the contract later.
- **Merged neighbours:** #140 (`dalila_sources`) and #141 (`dalila_tools`) are on the base. This plan appends after
  their lines in every hand-list (line numbers in U1, U6, U10, U11 are against `bcac5f5`) and depends on neither:
  `dalila_sources` owns a `documents` table in its own schema, no clash; `SOURCE_REVIEWERS` is left alone.
- **Schema:** new schema `dalila_activities`, six tables (`zone_locks`, `documents`, `pages`, `activity_rows`,
  `confirmations`, `confirmed_rows`), migrations `dalila_activities_0001` (U1) and `0002` (U6);
  `EXPECTED_RELATIONS` updated.
- **Roles:** `dalila_admin` reviews and confirms; `dalila_admin` and `afi_agent` read the table and run the checks;
  every other role gets 403, no session 401 (`enforce_access` default deny).
- **Events and jobs:** none; extraction is a command run by a person. No worker task, no `app/worker.py` edit.
- **Health:** `GET /health/dalila_activities` is public like the others and joins `/ready`'s aggregation
  (`app/api.py:70-83`); it is `ok` with the memory store in tests.
- **Screens:** none.
- **Docker image:** the module's YAML ships through `package-data`; pypdf comes from `pyproject.toml`; the PDFs
  folder is a setting pointing outside the image.

## Risks and open questions

No question is open; nothing below blocks implementation.

**Rulings and answers recorded (dispatcher, 28 Nov):**

- B1 (ruling 27-6), decided option (a): no non-personal source of a neighbour lot's activity exists. The neighbour
  check lists the adjacency rules of the zone's specification that apply, with their clauses, and answers
  `undetermined` / `neighbour_activity_unavailable` for the comparison; the comparison logic is built and tested
  with a fake source behind the `NeighbourSource` port. Lot nature codes are not that source (15 distinct values,
  one on every lot, meaning undocumented) and are never interpreted. Whether the real specifications state any
  adjacency rule is unknown until they are processed.
- Q2 (ruling 27-7): the seed vocabulary (eight Tunisian industrial sector families plus logistics, `to_confirm`) is
  accepted; the module README says AFI's own list replaces it without a code change (U11).
- Q5: French cues only in this issue; Arabic cues are a stated limit (module README, Edge cases).
- D1: document types are exactly `cahier_charges` and `plan_lotissement`; `specification_doc_types` ships as
  `[cahier_charges]` (U3).
- D2: every stored file name holds a forward slash and none a backslash: only the final component is looked up,
  under rule R10 (U9). Extensions: mostly PDF (read), a few JPEG (sent to the OCR port, so `unread` with the shipped
  engine), one DOC (refused as `unsupported_format` and recorded).
- D3: 75 zones have at least one document. The issue speaks of 25 specifications while the import lists more
  `cahier_charges` entries than that (some zones may hold several, or other files); this changes nothing in the
  build and is for the person who processes the real files to reconcile.
- pypdf is a main dependency and installed in the test environment; U1 does not add it.

**Follow-up issues to open (named here, not built):**

- F1. Dalila: a non-personal neighbour activity source for the neighbour check, once AFI documents one (B1).
- F2. Dalila: an OCR engine for scanned pages and JPEG specifications, called through `inference` by task name,
  which first needs an inference operation that takes a page image (none exists: `inference/contract.py:38`) (Q3).
- F3. Dalila: activity rows proposed by a decision model through `inference.decide` for clauses the patterns skip
  (27-4 makes it optional) (Q4).
- F4. Dalila: process the real zone specifications and check the demo zones by hand (the remaining "Done when",
  ruling 27-1; this pull request says "Part of #27").

**Risks:**

- The cue lists are written without seeing a real specification; recall on real documents is unknown. Mitigated
  by the person reviewing every zone and by cues living in the `to_confirm` configuration file, editable without
  code change.
- Open blocker issues: none (#25 and #5 are closed).

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` (CI with `AFI_TESTS_FORBID_SKIPS=1` and Postgres).
2. The user path on invented data is `app/tests/test_dalila_activities_end_to_end.py` (U11): invented documents
   with real extensions (PDF, JPEG, DOC) in a temporary folder, matched to document records written by the test,
   extracted, reviewed and confirmed over HTTP by a `dalila_admin`, then checked, with the audit entry inspected.
   `dalila_data`'s synthetic document names have no extension and are not used. The same path on the real import
   and the real files is follow-up F4.
3. Regression signals: a check answering anything but `not_confirmed` for an unconfirmed zone; a row whose quote
   is not on its page; an audit event carrying a quote or a name; `test_access.py` count failing after a merge
   (resolve by summing).

## Out of scope

- Processing the real specifications and the hand check of the demo zones (F4; needs the files; ruling 27-1).
- An OCR engine and the inference operation it needs (F2); Rassed OCR (#55).
- The neighbour activity source (F1), lot adjacency geometry.
- Model-proposed rows (F3); the ontology (#28); the conversation (#30); a review screen.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `eabfd59`; reconciled with the decision-maker's
rulings 1 to 7 of 28 Nov.

- **Audit verdict:** DO NOT IMPLEMENT (same-wave dependencies; quote check contradicting R2).
- **Red team verdict:** DO NOT IMPLEMENT (an abandoned confirmation could win a race).

**Raised and fixed:**

- *Abandoned confirmation can win (both, blocker).* Correct: activation had no state or fingerprint guard.
  Activation is now a compare-and-set (R11): in one transaction holding the zone lock (R15, new `zone_locks` table),
  it activates only a confirmation still `pending_audit` whose fingerprint equals the zone's fingerprint computed
  inside that transaction; otherwise it changes nothing, an `abandoned` audit entry is written and the caller gets
  `superseded`. `begin_confirmation` re-checks the fingerprint under the same lock. Tests: store cases
  `test_activate_abandoned_does_nothing`, `test_activate_after_the_table_moved_abandons` (memory and SQL), U6
  `test_row_write_waits_for_the_zone_lock`, and U7 `test_interleaved_confirmations_keep_the_newer`, which runs the
  reviewers' exact interleaving.
- *Same-wave dependencies (audit, blocker).* Correct on all three. U2 now depends on U1 (its tests import the
  package U1 creates). U4's need for `ProposedRow` is removed rather than ordered: `ProposedRow` moved into U1's
  contract, consumed by both U3 and U4. U11 depends on U10 (and U9, U12) and runs alone in wave 5. While re-deriving,
  I found three more and fixed them: `app/tests/test_schema_isolation.py:160-174` fails the first gate unless the
  module already holds `migrations/` with root revision `dalila_activities_0001`, so the schema-only migration moved
  from U6 to U1; U9's `status` command reads `review.get_zone_table`, so U9 depends on U7 and moved to wave 4; U7's
  interleaving test asserts on the store, not through `checks.py` (same wave). Waves are now 1: U1; 2: U2, U3, U4,
  U5, U12; 3: U6, U7, U8; 4: U9, U10; 5: U11.
- *Quote normalisation violates R2 (both, major).* Correct: U7 pointed the quote check at the vocabulary
  `normalise`, which folds case and accents. New unit U12 adds `quotes.collapse_whitespace` and
  `quotes.quote_on_page`, whitespace only, importing nothing from `vocabulary.py`; R2 names it as the only quote
  check. Tests refuse quotes differing only by case, by an accent (including composed versus decomposed), or by
  apostrophe form, and U7 `test_add_refuses_a_case_folded_quote` checks the path through `add_row`.
- *Revisions A, B, A (red team, major).* Correct: `already_read` left B current. The current version is now the one
  most recently read (R12): re-reading stored, non-current bytes gives `restored` and makes that version current
  (`make_current`, `last_read_at`), with one current version per document enforced by a partial unique index. The
  set of current document ids is part of the fingerprint (R3), so a switch also defeats a pending activation. Tests:
  store case `test_restoring_an_old_version_makes_it_current`, U9 `test_revisions_a_b_a_restore_a`, U8
  `test_revisions_a_b_a_make_a_confirmation_on_b_stale`.
- *Unevaluated constraints become `compatible` (red team, major).* Correct. Findings are now `breach`, `clear` or
  `not_evaluable` with a `why`; overall `incompatible` if any breach, else `undetermined` if any not-evaluable
  finding, else `compatible` (R13; the answer `conflict` is renamed `incompatible`). Tests:
  `test_clear_plus_conditional_is_undetermined`, `test_breach_wins_over_not_evaluable`.
- *Audit enforcement misstated (audit, minor).* Correct: `requires_validation` checks the last dot-separated
  segment, so `dalila_activities.zone_table_confirmed` was not enforced. The action is now
  `dalila_activities.zone_table.confirmed`, which the audit module enforces, and `review.py` still supplies the
  `Validation` itself (R14). Tests: U1 `test_confirmation_action_requires_validation_in_audit`, U7
  `test_confirmation_is_audited_with_validation_and_no_text`, `test_audit_rejects_the_action_without_validation`.

**Raised and accepted as is (decision-maker ruling 7):** U1 (ten small skeleton files with the migration) and U10
(six files) exceed the size guide; U11's scan of every production file is a read-only test, run after U10.

**Raised and rejected:** none.

**Could not be checked:** behaviour on the real specifications (absent, ruling 27-1); the planned tests themselves,
since the module does not exist yet.

### Round 2 (final)

Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `b67f771`. Under the two-round cap there is no third
round: the decision-maker ruled on every finding (rulings R1 to R6 of round 2, 28 Nov) and this revision writes
them in. **Accepted risk: this revision is not re-audited.** The build starts from it, so the implementers, the
gates and the spec audit after the build are the remaining checks on these changes.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT (a vocabulary change bypassed confirmation).

**Raised and fixed, per ruling:**

- *Round-2 ruling R1, vocabulary bypasses confirmation (red team, blocker).* Correct: staleness looked at document
  versions only. R5 now also makes a confirmation stale when the current vocabulary fingerprint differs from the
  one it was confirmed on; both checks answer `not_confirmed` with `stale_because`. Test: U8
  `test_vocabulary_change_makes_the_confirmation_stale`, the red team's case (a term moved from a forbidden id to an
  allowed id answers `not_confirmed`, never `allowed`).
- *Ruling R2, concurrent confirmations and attribution (both).* Correct: reusing a pending attempt across calls let
  the stored confirmer and the audit actor differ, and let a late caller abandon a confirmation that had been
  activated. Now (R4, R11, R17) every call creates its own attempt with its reviewer and a nonce in the audit key; no
  attempt is reused or changed by another call; the audit entry is built from the attempt record; a failed audit
  write marks the attempt `audit_failed`; at activation, an attempt whose fingerprint is already the active one is
  closed as `already_confirmed`, with no abandonment entry and nothing else changed. Closing it with that state is
  my reading of "nothing changes": the active confirmation and the rows are untouched, and the late attempt does not
  stay pending forever. Tests: store cases `test_begin_always_creates_a_new_attempt`,
  `test_activate_same_fingerprint_as_active_is_already_confirmed`, `test_fail_marks_only_a_pending_attempt`; U7
  `test_b_confirms_after_a_audit_failure`, `test_concurrent_same_fingerprint_one_active`,
  `test_retry_after_audit_failure_is_a_new_attempt`.
- *Ruling R3, cross-zone filename collision (red team).* Correct. R10 now checks ambiguity across every document
  record of every zone and type, through a new `ZoneDirectory.all_documents()` (U1 Protocol, U5 adapter over
  `dalila_data`'s `list_zones` and `zone_documents`). A resolved path must also be a regular file. Test: U9
  `test_same_final_component_in_two_zones_is_ambiguous`.
- *Ruling R4, byte limit (red team).* Correct: `stat` does not bound the read. R16: one opened file, `read(limit +
  1)`, refuse when more arrives; `stat` stays as a fast path. Test: U9 `test_file_growing_after_stat_is_too_large`
  with an injected opener.
- *Ruling R5, verification on synthetic data (audit).* Correct: the synthetic stored names have no extension, so
  `unsupported_format`. Verification now runs U11's new `app/tests/test_dalila_activities_end_to_end.py` on invented
  PDF, JPEG and DOC files in a temporary folder, matched to records written by the test.
- *Ruling R6, missing refusal tests (audit).* Added to U7: `test_confirm_refuses_a_row_whose_vocabulary_id_was_removed`,
  `test_confirm_refuses_an_unread_document_unless_accepted`.

**Units and waves:** U5 gains `all_documents`; U11 gains the end-to-end test file (five files) and already runs
last. No dependency edge changed, so the waves stay: 1: U1; 2: U2, U3, U4, U5, U12; 3: U6, U7, U8; 4: U9, U10;
5: U11.

**Raised and rejected:** none. **BLOCKING:** none; every ruling can be built as stated.
