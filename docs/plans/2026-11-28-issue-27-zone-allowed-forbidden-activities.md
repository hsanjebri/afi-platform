# Dalila: allowed and forbidden activities from zone specifications

- **Issue:** #27 (the pull request says "Part of #27": ruling 27-1)
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_activities` (new); shared, one hunk per list: `platform/pyproject.toml`,
  `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`, `platform/conftest.py`,
  `platform/kernel/tests/test_migrations_all.py`, `README.md`, `.env.example`
- **Plan item:** D1-03 (`docs/PLAN.md:116`)
- **Base:** `origin/main` at `c077202`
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

All references are to the worktree (fresh `origin/main`).

- `platform/modules/dalila_data/contract.py`: the only door to AFI's zones and lots. Relevant functions, all opening
  their own engine through `kernel.db.get_engine()` per call (`adapters/imported.py:49-62`, no session parameter):
  `get_zone(code) -> Zone|None`, `zone_documents(zone_code) -> list[ZoneDocument]` (ordered by `doc_type, id`,
  `adapters/imported.py:164-168`), `get_lot(lot_id) -> Lot|None`, `lot_footprints(zone_code)`.
- `ZoneDocument(id: int, zone_code: int, doc_type: str, file_name: str, original_name: str|None, created_at,
  updated_at)`: metadata only. No path, URL, bytes or text (`dalila_data_0002_tables.py:131-137`; the dump's
  `zone_documents` table holds `id, zone_id, type varchar(50), fichier varchar(255), nom_original, timestamps`, table
  definition read, no row read).
- `Zone` has no sector, activity or vocation field; `zone_type` is an opaque small int. `Lot` has no activity field;
  `nature_code`, `state_code`, `step_code` are opaque ints whose meaning "is not in the dump" (contract docstring).
  `promoter`, `project`, `file_ref`, `contract_ref` live only in the personal table `lot_holders`, which is not in
  `EXPOSED_TABLES`, and `dalila_data/tests/test_contract.py` asserts no exposed model carries them.
- `dalila_data.contract.load_synthetic(engine)` writes invented rows (three zone documents, no file behind them, no
  activity data, `synthetic.py:105-109`).
- `platform/modules/proc_drafts`: the trust-gate pattern. `DRAFT_LABEL = "projet à valider"` (`contract.py:24`),
  states `pending|validated|discarded` (`:29`), explicit `Actor(id, name)` (`:60`), a decided draft cannot change
  (`service.py:141`), optimistic version lock in `store.save_change` (`service.py:174`), then an audit event with
  `Validation(decision="confirmed"|"rejected")` and details without wording or note (`service.py:78-92`). The
  actor comes only from `request.state.user` (`adapters/http.py:42-46`). Drafts are whole documents with one status
  and a JSONB field bag: no per-row state, no citation per row.
- `platform/modules/audit/contract.py`: `record(event)` (`:190`), `list_events(target, module=, limit=)` (`:202`),
  `existing_keys(keys)` (`:209`), `AuditRejected` (`:83`), `AuditWriteFailed` (`:87`). `check_event` (`:121`)
  rejects an action whose last segment is a BF18 verb (`confirmed` is one, `:100`) when `validation` is missing,
  and rejects `details` keys in `FORBIDDEN_DETAIL_KEYS` (`:21-24`, includes `name`, `note`, `comment`).
- `platform/modules/inference`: operations are `generate|stream|decide|embed|transcribe|speak` (`contract.py:38`).
  **No OCR, image, PDF or document operation exists.** Data levels are declared per request; `ollama.chat` is the
  only confidential-cleared model.
- `platform/modules/proc_rules/adapters/yaml_catalogue.py:15-19`: `normalize_status` maps anything not `active` or
  `inactive*` to `to_confirm`; `fingerprint(entry)` (`:58`) hashes the values a confirmation covers.
- No PDF library on main (`platform/pyproject.toml:28-32` dependency list). The open PR #140 adds `"pypdf>=4.3",`
  after the `langchain-core` line and a bounded extractor (`modules/dalila_sources/extract_pdf.py:40-92`,
  `pdf_child.py`): `subprocess.run([sys.executable, "-m", ...pdf_child, ...], input=body, timeout=...)`, child sets
  `resource.setrlimit(RLIMIT_AS)` before importing pypdf, refuses over `max_pages` and over `max_text_chars`,
  reasons `too_large|extract_failed|extract_timeout|no_text`, never puts PDF text in an exception. It is not on
  main and not behind a contract.
- Registration (`platform/`): migrations are discovered for any `modules/<m>/` holding `contract.py` and
  `migrations/` (`kernel/migrations/__init__.py:39-46`); `app/tests/test_architecture.py:15-19` requires
  `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`; `app/tests/test_schema_isolation.py:25-31,150-175`
  requires one root revision `<m>_0001` and `SCHEMA` literals equal to the module name;
  `kernel/tests/test_migrations_all.py:36` (`"dalila_data": {...}`) lists every table per schema; independence
  contract module list `pyproject.toml:72-77`; package data `pyproject.toml:47-49`.
- `platform/app/api.py:15-26` router imports, `:29-36` `MODULES` (adds `GET /health/<name>`), `:54-55` router tuple.
  `platform/app/access.py:17-25` role sets, `:28-31` `_HEALTH_MODULES`, `:34-85` `POLICY` (default deny).
  `platform/app/tests/test_access.py:175-177` `_HEALTH`, `:178-228` `LITERAL_MATRIX`, `:43` `SAMPLE_PARAMS` (one
  sample per path parameter), and the hand count `assert len(LITERAL_MATRIX) == 20 + ...` near line 238.
  Roles `dalila_admin` and `afi_agent` exist (`modules/identity/contract.py:25-28`) and no POLICY entry uses them.
- `platform/conftest.py:26-34` forces `<X>_STORE=memory` for the suite; `kernel/pytest_skip_gate.py` fails a CI run
  (`AFI_TESTS_FORBID_SKIPS=1`) on any skip not marked `afi_data` or `dalila_dump`. Postgres tests use
  `kernel.testing.temporary_database()` + `guarded_engine` + `kernel.migrations.upgrade(engine=...)` under
  `pytest.mark.integration` and `skipif(not db_available())` (pattern: `modules/proc_drafts/tests/test_store_sql.py`);
  CI starts Postgres, so they run there.
- Dalila command lines are `python -m modules.<m>` (`modules/dalila_data/__main__.py`), not `app/cli.py`.
- Signed-in test clients: `modules.identity.testing.signed_in_client(app, monkeypatch, roles)` (`testing.py:37`).

**What does not exist** (the plan must not assume it):

- No zone specification file anywhere, no documents folder setting, no path or bytes for a `ZoneDocument`. The real
  `doc_type` values are unknown to this plan (question D1).
- No activity, sector or vocation vocabulary in the repo or in the dump (no table named for activity or sector; the
  only sector-like column is personal chatbot data). The ontology (#28) is a plan row only.
- **No non-personal source of a lot's activity.** The only activity of an occupied lot is `lot_holders.project`
  (personal, not exposed, forbidden by 27-6); `nature_code` is unexplained. No adjacency or neighbour table or
  function; lot polygons exist but say nothing about activities.
- No OCR engine, no inference operation that takes a page image, no PDF library on main.
- No Dalila routes, role sets or CLI under `app/`.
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
   configuration file (or the one `document_id` given), and resolves each `file_name` inside the folder named by
   `DALILA_ACTIVITIES_DOCUMENTS_DIR`, where a person puts the PDFs. A name that is absolute, holds `..`, a
   backslash or NUL, or resolves (symlinks followed) outside that folder is refused (`unsafe_file_name`).
2. **Read, bounded.** The module ships its own extractor, a copy of #140's design kept independent (that one is
   unmerged and not behind a contract): file size is checked with `stat` before reading (`too_large`); bytes must
   start with `%PDF-` (`not_pdf`); text is extracted by pypdf in a child process started with
   `subprocess.run([sys.executable, "-m", "modules.dalila_activities.pdf_child", ...], timeout=...)` that sets
   `RLIMIT_AS` before importing pypdf, refuses more than `max_pdf_pages` pages or more than `max_text_chars`
   characters, refuses encrypted files, and returns **one string per page**. No PDF parsing ever happens in the
   API or worker process.
3. **Text layer or OCR.** A page with fewer than `min_page_chars` (20) non-space characters has no usable text layer
   and goes to the `OcrEngine` port. The only shipped engine is `NoOcrEngine`, which returns nothing: the page is
   stored as `unread` with empty text and counted. A future engine must call `inference` by task name (27-2); the
   inference module has no operation for page images today, so wiring one is a follow-up (Risks).
4. **Propose rows by code patterns.** Each page's text is cut into clauses; a clause that names at least one
   vocabulary activity is classified by status cues from the configuration (forbidden, allowed, conditional,
   adjacency). Each resulting row quotes the clause as an exact slice of the page text. Clauses that name an
   activity but cannot be classified are counted as skipped, never guessed. The extraction, the pages and the rows
   are saved in one transaction.
5. **Review (the trust gate).** Rows carry the label « à valider ». A reviewer (`dalila_admin`) edits, rejects, or
   adds a row (an added row must also cite a read page of the zone's document and quote it). Rejected rows are
   final. Every change bumps the row version.
6. **Confirm a zone.** The reviewer confirms the zone with the fingerprint of the table they saw. Confirmation
   copies the kept rows into a frozen snapshot, records an audit event, then becomes active. Checks read only the
   active snapshot.
7. **Checks.** `check_activity(zone, activity)` and `check_neighbours(zone, lot, activity)` are pure code over the
   active snapshot and the vocabulary, and every rule they state carries its citation, labelled `contractual`
   (a zone specification is a contractual document for the investor who signs it).

**Rules later work relies on (each has a test, named in the units):**

- R1. **Checks answer only from an active confirmation.** No active confirmation for the zone, or a stale one:
  the answer is `not_confirmed` and no rule is stated. Edits or new extractions after a confirmation never change
  an answer until a new confirmation. (U8 `test_check_before_confirmation_is_not_confirmed`,
  `test_edit_after_confirmation_does_not_change_the_answer`)
- R2. **Nothing is stated without its clause.** Every row's `quote` is, after collapsing whitespace runs to one
  space on both sides (no case or accent folding), a substring of the stored text of the cited page of the cited
  document, and that page has `source` `text_layer` or `ocr`. Enforced on proposal, add and edit. (U3
  `test_quote_is_an_exact_slice_of_the_page`, U7 `test_add_refuses_a_quote_not_on_the_page`,
  `test_edit_reverifies_the_quote`)
- R3. **A confirmation binds what the reviewer saw.** `confirm_zone` takes `expected_fingerprint`; if the zone's
  kept rows (ids, versions, content) or the vocabulary changed, it refuses with `table_changed`. (U7
  `test_confirm_refuses_a_changed_table`)
- R4. **No active confirmation without its audit event.** Confirmation is two-phase: the snapshot is stored as
  `pending_audit`, the audit event is recorded (dedupe key
  `dalila_activities:zone:<zone_code>:confirmation:<confirmation_id>`), and only then is the confirmation made
  `active` (previous one `superseded`, kept rows marked `confirmed`) in one transaction. If the audit write fails,
  the error propagates, nothing becomes active, and a retry with the same fingerprint reuses the pending snapshot
  and writes exactly one event. (U7 `test_audit_failure_leaves_the_zone_unconfirmed`,
  `test_retry_after_audit_failure_records_one_event`)
- R5. **A confirmation goes stale when a cited document changes.** If any document cited by the active snapshot has
  a newer read version (same `zone_document_id`, different SHA-256), checks answer `not_confirmed` with reason
  `confirmation_stale`. (U8 `test_new_document_version_makes_the_confirmation_stale`)
- R6. **Extraction is bounded and out of process:** bytes (before reading), pages, characters, wall time and
  address space. Error reasons never contain document text. (U2 tests)
- R7. **One active confirmation per zone** (partial unique index; the memory store enforces the same). (U4
  `test_one_active_confirmation_per_zone`, run against both stores)
- R8. **Re-reading the same file is idempotent:** same `zone_document_id` and SHA-256 gives `already_read`, no new
  page or row. (U9 `test_same_file_twice_adds_nothing`)
- R9. **The module never reads lot holders and makes no model or network call.** (U11 boundary tests)

**Confirmation refusals** (`ReviewRefused(reason)`, HTTP 409), checked in this order: `no_document_read` (the zone
has no read document version); `table_changed`; `superseded_rows:<n>` (a kept row cites a document version that has
been replaced; the reviewer rejects or re-cites it); `unknown_activity:<ids>` (a kept row names an id not in the
current vocabulary); `conflicting_rows:<ids>` (two kept activity rows give one activity different statuses: the
reviewer resolves it, the code never picks a precedence); `incomplete:<unread_pages>:<unread_documents>` unless
`accept_incomplete=true` (unread pages of the latest document versions, and listed specification documents with no
read version). `accept_incomplete` and both counts are recorded in the confirmation and the audit details. A zone
whose read documents yield no kept row may be confirmed: its checks answer `unknown` with reason `no_clause`.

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
5. Per rule, a finding with its citation: `not_evaluable` for a conditional rule or one without partner;
   otherwise ask the `NeighbourSource` port for the lot's neighbours with their activity ids. `None` (no source)
   gives `neighbour_unknown`; a neighbour whose activity is the partner gives `conflict` with its lot id; a
   neighbour with unknown activity gives `neighbour_unknown` unless a conflict was found; else `clear`.
6. Overall: any `conflict` gives `conflict`; else any `neighbour_unknown` gives `undetermined` with reason
   `neighbour_activity_unavailable` (source returned `None`) or `neighbour_activity_partial`; else all
   `not_evaluable` gives `undetermined` / `rules_not_evaluable`; else `compatible`.

The only shipped `NeighbourSource` is `UnavailableNeighbours` (returns `None`): no non-personal source of a
neighbour's activity exists (BLOCKING B1). The comparison logic is built and tested with a fake source, as the
documents are (27-1), so a ruled source plugs in without touching the check.

**Clause patterns (U3).** Normalisation keeps an offset map back to the original text. Clauses are cut at blank
lines, at a line starting with a bullet (`-`, `•`, `*`, `–`) or an enumerator (`1)`, `a)`, `1.`, `I.`), at `;`, and
at `. ` followed by an uppercase letter or a digit; clauses with fewer than 10 non-space characters are dropped,
clauses longer than 1000 characters are cut at the last whitespace before 1000. Cues are matched on the normalised
clause at word starts, as prefixes. Allowed matches lying inside a forbidden match are discarded (so "ne sont pas
autorisées" is forbidden). Then: a conditional cue together with an allowed or forbidden cue gives `conditional`,
the condition being the original text from the first conditional cue to the end of the clause; allowed and
forbidden both left gives skipped `ambiguous`; only one gives that status; a conditional cue alone gives
`conditional`; no cue gives skipped `no_status_cue`. Activities are found by vocabulary terms (whole words, longest
match first, overlaps dropped), unique ids in order of appearance. With an adjacency cue: `forbidden` or
`conditional` gives adjacency rows (first activity, each other activity) or (first activity, none) when only one;
`allowed` gives skipped `allowed_adjacency`. Without one: one activity row per activity. Duplicates within a page
are dropped.

**Vocabulary (27-7).** No AFI document available to this plan uses a classification, and the dump has none, so
none can be justified from AFI's material (question Q2). The configuration file
`modules/dalila_activities/config/activities.yaml` (`status: to_confirm`) seeds the industrial sector families
used in Tunisian industrial promotion statistics, as French and Arabic labels with matching terms: agro-food;
building materials, ceramics and glass; mechanical and metal industries; electrical, electronic and household
appliance industries; chemical industries; textile and clothing; leather and footwear; miscellaneous industries;
plus logistics and storage. The format is code-system neutral (ids, labels, terms), so AFI's own list or NAT codes
can replace the seed without code change; checks only answer from confirmed tables, which name vocabulary ids.

**Rejected alternatives.** Depending on #140's extractor (unmerged, no contract). A model proposing rows through
`inference.decide` (ruling 27-4 makes it optional; code patterns plus a person keep facts in code; follow-up).
Computing lot adjacency from footprints here (pointless without neighbours' activities; belongs to the source that
B1 rules on).

## Work units

All module paths are relative to `platform/modules/dalila_activities/` unless they start with `platform/` or a
root folder. No unit installs anything or starts a service. Code and identifiers in English; user-facing labels in
French and Arabic; module README in French. No issue number in code or comments.

### U1: Skeleton, contract, settings, service facade

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** none
- **Files:** `__init__.py`, `contract.py`, `settings.py`, `service.py`, `adapters/__init__.py` (empty),
  `tests/__init__.py`, `tests/conftest.py`, `tests/test_contract.py`, and the shared `platform/pyproject.toml`.
- **Change:**
  - `contract.py` (pure types, constants, errors, Protocols and thin public functions that lazy-import `service`,
    as `dalila_data/contract.py` does). Constants: `SCHEMA = "dalila_activities"`;
    `DRAFT_LABEL = "à valider"`; `DRAFT_LABEL_AR = "في انتظار المصادقة"`; `STATUS_LABELS` mapping
    `allowed, forbidden, conditional, unknown, not_confirmed` to `{"fr", "ar"}`: autorisée / مسموح بها, interdite /
    ممنوعة, sous condition / مشروطة, inconnue / غير معروفة, non confirmée / غير مؤكدة; `RULE_KIND = "contractual"`;
    `TABLE_LEVELS` (`documents, pages, activity_rows, confirmed_rows`: public; `confirmations`: internal);
    `QUOTE_MIN, QUOTE_MAX = 10, 1000`; `ACTIVITY_QUERY_MAX = 200`.
  - Literals: `ActivityStatus = allowed|forbidden|conditional`; `RowKind = activity|adjacency`;
    `RowState = pending|confirmed|rejected`; `ProposedBy = pattern|person`; `PageSource = text_layer|ocr|unread`;
    `ConfirmationState = pending_audit|active|superseded|abandoned`;
    `ActivityAnswerKind = allowed|forbidden|conditional|unknown|not_confirmed`;
    `NeighbourAnswerKind = compatible|conflict|undetermined|no_rule|not_confirmed`;
    `FindingOutcome = conflict|clear|not_evaluable|neighbour_unknown`; `DocumentOutcomeKind = read|already_read|
    file_missing|unsafe_file_name|not_pdf|too_large|encrypted|extract_failed|extract_timeout`; reason codes as
    `str` documented in the docstring (listed in the Approach).
  - Frozen Pydantic models (`extra="forbid"`): `Actor(id: str, name: str)`; `VocabularyEntry(id: str matching
    ^[a-z][a-z0-9_]{1,40}$, label_fr, label_ar, terms: list[str] min 1)`; `Cues(forbidden, allowed, conditional,
    adjacency: list[str])`; `Vocabulary(status: Literal[active,to_confirm,inactive], version: int,
    fingerprint: str, specification_doc_types: list[str], cues: Cues, entries: list[VocabularyEntry])`;
    `DocumentRead(id: int, zone_code: int, zone_document_id: int, file_name: str, sha256: str, page_count: int,
    read_at: AwareDatetime, superseded: bool)`; `Page(document_id: int, number: int >= 1, source: PageSource,
    text: str)`; `ActivityRow(id: int, zone_code: int, kind, activity_id, other_activity_id: str|None, status,
    condition: str|None, document_id: int, page: int, quote: str, proposed_by, state, version: int, label: str =
    DRAFT_LABEL, rule_kind: str = RULE_KIND, created_at, updated_at)`; `NewRow(zone_code, kind, activity_id,
    other_activity_id=None, status, condition=None, document_id, page, quote)`; `RowChanges(activity_id=None,
    other_activity_id=None, status=None, condition=None, page=None, quote=None)` (only set fields apply; `kind` is
    not editable); `Confirmation(id: int, zone_code, state, fingerprint, vocabulary_fingerprint,
    vocabulary_status, row_count, accepted_incomplete: bool, unread_pages: int, unread_documents: int,
    confirmed_by_id, confirmed_by_name, confirmed_at, audit_key: str)`; `ZoneTable(zone_code, label, documents:
    list[DocumentRead], page_counts: dict[int, dict[PageSource, int]], rows: list[ActivityRow],
    pending_fingerprint: str, confirmation: Confirmation|None, confirmation_current: bool, unread_pages,
    unread_documents, vocabulary_status, vocabulary_fingerprint)`; `Citation(zone_document_id, document_id,
    file_name, sha256, page, quote, rule_kind = RULE_KIND)`; `ActivityAnswer(zone_code, query, activity_id|None,
    answer, reason: str|None, conditions: list[str], citations: list[Citation], candidates: list[str],
    confirmation_id: int|None, confirmed_at|None, labels: dict[str, str])`; `Neighbour(lot_id: int, activity_id:
    str|None)`; `AdjacencyFinding(row_id, partner_activity_id|None, condition|None, citation, outcome,
    neighbour_lot_ids: list[int])`; `NeighbourAnswer(zone_code, lot_id, query, activity_id|None, answer, reason,
    findings: list[AdjacencyFinding], neighbours_checked: int, confirmation_id|None)`;
    `ZoneDocumentRef(id: int, zone_code: int, doc_type: str, file_name: str)`; `DocumentOutcome(zone_document_id,
    file_name, outcome, pages: int, ocr_pages: int, unread_pages: int, rows_proposed: int, skipped_clauses: dict[str,
    int])`; `ExtractionReport(zone_code, documents: list[DocumentOutcome])`.
  - Model validators shared by `ActivityRow` and `NewRow`: `conditional` iff `condition` is a non-empty string;
    `kind="activity"` requires `other_activity_id is None`; `kind="adjacency"` forbids status `allowed`; quote
    length within `QUOTE_MIN..QUOTE_MAX` after trimming.
  - Errors: `ActivitiesError(Exception)`; `ZoneNotFound`, `RowNotFound`, `DocumentNotFound` (subclasses);
    `ReviewRefused(ActivitiesError)` with attribute `reason: str`; `ExtractionRefused(ActivitiesError)` with
    `reason`.
  - Protocols: `ZoneDirectory` (`zone_exists(zone_code) -> bool`, `zone_documents(zone_code) ->
    list[ZoneDocumentRef]`, `lot_zone(lot_id) -> int|None`); `OcrEngine` (`read_page(pdf: bytes, page_number: int)
    -> str|None`); `NeighbourSource` (`neighbours(zone_code: int, lot_id: int) -> list[Neighbour]|None`).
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
  - `platform/pyproject.toml`, three one-line insertions: `"pypdf>=4.3",` after line 32 (`"langchain-core..."`),
    identical to PR #140's line so the two merge cleanly; `"modules.dalila_activities" = ["config/*.yaml"]` after
    line 49 (`"modules.voice" = ["voices.yaml"]`); `"modules.dalila_activities",` as a new line after line 77
    (the line ending `"modules.dalila_data",`).
- **Tests:** `tests/test_contract.py`: `test_conditional_requires_a_condition`, `test_condition_only_when_conditional`,
  `test_activity_row_has_no_partner`, `test_adjacency_cannot_be_allowed`, `test_quote_length_bounds` (9 and 1001
  refused, 10 and 1000 accepted), `test_importing_the_contract_does_not_import_the_service`,
  `test_settings_prefix_and_defaults` (env `DALILA_ACTIVITIES_MAX_PDF_PAGES` is read; defaults as listed),
  `test_labels_have_french_and_arabic`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_contract.py -rs && lint-imports` is green.

### U2: Bounded PDF extractor

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** none (no import of `contract`; needs the package `__init__.py` of U1 at gate time)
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
- **Depends on:** U1 (contract models `Vocabulary`, `VocabularyEntry`, `Cues`)
- **Files:** `config/activities.yaml`, `vocabulary.py`, `clauses.py`, `tests/test_vocabulary.py`,
  `tests/test_clauses.py`.
- **Change:**
  - `config/activities.yaml`: header comment in French stating the file is `to_confirm`, why (no AFI
    classification available), and that ids are stable keys used by confirmed tables. Keys: `version: 1`,
    `status: to_confirm`, `specification_doc_types: []` (to fill once the real `doc_type` values are known, D1),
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
  - `clauses.py`: `ProposedRow` (frozen dataclass: `kind, activity_id, other_activity_id, status, condition, page,
    quote`); `PageProposal(rows: list[ProposedRow], skipped: dict[str, int])`; `segment(text) -> list[tuple[int,
    int]]` (original offsets); `classify(normalised_clause, cues) -> str` returning a status or
    `ambiguous|no_status_cue`; `propose(vocab, page_text, page_number) -> PageProposal` (rules of the Approach,
    "Clause patterns"). `quote = page_text[start:end].strip()`; `condition` is an original-text slice.
- **Tests:** `test_vocabulary.py`: `test_shipped_file_loads_and_is_to_confirm`, `test_shared_term_refuses_the_file`,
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
- **Depends on:** U1
- **Files:** `store.py`, `tests/store_cases.py`, `tests/test_store_memory.py`.
- **Change:** `store.py` defines `ActivityStore(Protocol)` and `MemoryStore` (thread lock, ids from counters,
  timestamps aware UTC). Methods:
  - `document_by_sha(zone_document_id, sha256) -> DocumentRead|None`; `latest_document(zone_document_id) ->
    DocumentRead|None`; `list_documents(zone_code) -> list[DocumentRead]` (latest and superseded);
    `pages(document_id) -> list[Page]`; `get_page(document_id, number) -> Page|None`.
  - `save_extraction(zone_code, zone_document_id, file_name, sha256, pages: list[Page without document_id as
    (number, source, text)], rows: list[ProposedRow]) -> DocumentRead`: one atomic write that marks previous
    versions of that `zone_document_id` superseded, inserts the document, its pages and its rows as `pending`,
    `proposed_by="pattern"`, version 1.
  - `get_row(row_id)`, `list_rows(zone_code) -> list[ActivityRow]`, `insert_row(new: NewRow, proposed_by) ->
    ActivityRow`, `save_row(row: ActivityRow, expected_version) -> ActivityRow|None` (None when the stored version
    differs; the saved row has version + 1).
  - `begin_confirmation(zone_code, fingerprint, vocabulary_fingerprint, vocabulary_status, rows, actor,
    accepted_incomplete, unread_pages, unread_documents) -> Confirmation`: reuses a `pending_audit` confirmation of
    the zone with the same fingerprint; marks any other `pending_audit` of the zone `abandoned`; otherwise inserts
    a `pending_audit` confirmation and its snapshot rows; sets `audit_key` (R4 format).
  - `activate_confirmation(confirmation_id, kept_row_ids) -> Confirmation`: atomically marks the zone's current
    `active` confirmation `superseded`, this one `active`, and the kept rows `confirmed` (rows whose version changed
    since are left as they are).
  - `active_confirmation(zone_code) -> Confirmation|None`; `snapshot(confirmation_id) -> list[ActivityRow]`;
    `ping() -> bool`.
  - `tests/store_cases.py`: a behavioural suite as functions taking a store factory, reused by U6.
- **Tests:** `tests/test_store_memory.py` runs every case: `test_extraction_is_saved_with_pages_and_rows`,
  `test_new_version_supersedes_the_old`, `test_save_row_refuses_a_stale_version`,
  `test_begin_reuses_the_pending_confirmation`, `test_begin_abandons_another_pending`,
  `test_snapshot_is_frozen_after_a_row_edit`, `test_one_active_confirmation_per_zone` (R7),
  `test_activation_marks_kept_rows_confirmed`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_store_memory.py -rs` is green.

### U5: Port adapters

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1
- **Files:** `ports.py`, `tests/test_ports.py`.
- **Change:** `DalilaZoneDirectory` implements `ZoneDirectory` with `modules.dalila_data.contract` only:
  `zone_exists` via `get_zone(code) is not None`; `zone_documents` maps each `ZoneDocument` to `ZoneDocumentRef`
  (never reads `original_name`); `lot_zone` via `get_lot(lot_id).zone_code`. It reads no other `Lot` field.
  `NoOcrEngine.read_page` returns `None`. `UnavailableNeighbours.neighbours` returns `None`.
- **Tests:** `test_directory_maps_zone_documents`, `test_directory_unknown_zone`, `test_lot_zone_and_unknown_lot`
  (monkeypatch the `dalila_data` contract functions; no database), `test_no_ocr_engine_reads_nothing`,
  `test_unavailable_neighbours_returns_none`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_ports.py -rs && lint-imports` is green.

### U6: SQL store and migrations

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U4 (protocol and the shared cases)
- **Files:** `adapters/sql.py`, `migrations/dalila_activities_0001_schema.py`,
  `migrations/dalila_activities_0002_tables.py`, `tests/test_store_sql.py`, shared
  `platform/kernel/tests/test_migrations_all.py`. Follow the layout of `modules/dalila_data/migrations/` and
  `modules/proc_drafts/adapters/sql.py` exactly (add a `migrations/__init__.py` only if theirs has one).
- **Change:** `0001` creates the schema only (revision `dalila_activities_0001`, `down_revision=None`). `0002`
  (frozen table copy) creates: `documents` (`id` identity, `zone_code`, `zone_document_id`, `file_name`, `sha256`,
  `page_count`, `read_at`, `superseded` bool; unique `(zone_document_id, sha256)`); `pages` (`document_id` FK,
  `number`, `source` CHECK, `text`; PK `(document_id, number)`); `activity_rows` (all `ActivityRow` fields; CHECKs
  on `kind`, `status`, `state`, `proposed_by`, `conditional` iff condition not null, adjacency not allowed);
  `confirmations` (all `Confirmation` fields; CHECK on `state`; partial unique index
  `uq_confirmations_one_active (zone_code) WHERE state = 'active'`); `confirmed_rows` (`confirmation_id` FK plus
  the row fields). `SqlStore(engine)` implements the protocol with SQLAlchemy Core, every multi-statement method in
  one `engine.begin()`, the optimistic lock as `UPDATE ... WHERE id = :id AND version = :expected`.
  `test_migrations_all.py`: one entry
  `"dalila_activities": {"alembic_version", "documents", "pages", "activity_rows", "confirmations", "confirmed_rows"},`
  inserted directly after the `"dalila_data": {...}` entry (line 36 onward), away from #140's insertion after
  `"insights"`.
- **Tests:** `tests/test_store_sql.py` (`pytestmark = [pytest.mark.integration, pytest.mark.skipif(not
  db_available(), ...)]`, a module-scoped temporary database migrated with `kernel.migrations.upgrade`): runs every
  case of `store_cases.py`, plus `test_tables_match_the_migration` (drift guard as in `proc_drafts`) and
  `test_second_active_confirmation_violates_the_index`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_store_sql.py kernel/tests/test_migrations_all.py app/tests/test_schema_isolation.py app/tests/test_architecture.py -rs` is green
  (Postgres needed; in the image test).

### U7: Review and confirmation (the trust gate)

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1, U3 (`resolve`/vocabulary ids, `normalise` for the quote check), U4 (store)
- **Files:** `review.py`, `tests/test_review.py`.
- **Change:** functions taking the store explicitly: `get_zone_table(store, directory, vocab, zone_code)`,
  `add_row(store, vocab, new, actor)`, `edit_row(store, vocab, row_id, expected_version, changes, actor)`,
  `reject_row(store, row_id, expected_version, actor)`, `confirm_zone(store, directory, vocab, zone_code,
  expected_fingerprint, actor, accept_incomplete)`, `table_fingerprint(rows, vocabulary_fingerprint) -> str`
  (SHA-256 of the canonical JSON of kept rows, `state in (pending, confirmed)`, sorted by id, fields `id, version,
  kind, activity_id, other_activity_id, status, condition, document_id, page, quote`, plus the vocabulary
  fingerprint). Refusals with `ReviewRefused`: `row_decided` (editing or rejecting a rejected row), `row_changed`
  (stale version), `unknown_activity`, `document_not_in_zone`, `document_superseded` (add or re-cite to a replaced
  version), `page_out_of_range`, `page_unread`, `quote_not_on_page` (R2); `confirm_zone` refusals in the
  Approach's order. `get_zone_table` computes `unread_documents` from `directory.zone_documents` filtered by
  `vocab.specification_doc_types` without a read version, and `confirmation_current` (R5). Editing a `confirmed`
  row sets it back to `pending`. Audit through `modules.audit.contract` only: `AuditEvent(dedupe_key, at, actor=
  actor.id, actor_kind="user", module="dalila_activities", action, target=f"zone:{zone_code}" or
  f"activity_row:{id}", sources=[SourceRef(kind="document", ref=f"zone_document:{id}")...], details)` with actions
  `dalila_activities.row_added|row_edited|row_rejected` (dedupe key includes row id and new version) and
  `dalila_activities.zone_table_confirmed` with `validation=Validation(by=actor.id, at=..., decision="confirmed")`
  (required: `confirmed` is a BF18 verb). `details` holds only `zone_code, row_id, version, kind, status,
  fingerprint, vocabulary_fingerprint, vocabulary_status, row_count, accepted_incomplete, unread_pages,
  unread_documents`: no quote, condition or name. Confirmation follows R4: `begin_confirmation`, then
  `audit.contract.existing_keys([key])`, `record` only when absent, then `activate_confirmation`.
- **Tests:** (memory store, `AUDIT_STORE=memory` from `platform/conftest.py`, invented zone codes)
  `test_extracted_rows_are_labelled_a_valider`, `test_add_refuses_a_quote_not_on_the_page`,
  `test_add_accepts_a_quote_with_different_line_breaks`, `test_add_refuses_an_unread_page`,
  `test_add_refuses_page_zero_and_past_the_end`, `test_edit_reverifies_the_quote`,
  `test_edit_with_a_stale_version_is_refused`, `test_rejected_row_cannot_change`,
  `test_confirm_refuses_a_changed_table` (R3), `test_confirm_refuses_conflicting_statuses`,
  `test_confirm_refuses_superseded_rows`, `test_confirm_refuses_incomplete_unless_accepted` (0 unread passes, 1
  unread page refuses, accepted is recorded), `test_confirm_refuses_without_a_read_document`,
  `test_confirm_with_no_kept_row_is_allowed`, `test_confirmation_is_audited_with_validation_and_no_text`,
  `test_audit_failure_leaves_the_zone_unconfirmed` (monkeypatch `modules.audit.contract.record` to raise
  `AuditWriteFailed`) and `test_retry_after_audit_failure_records_one_event` (R4),
  `test_reconfirmation_supersedes_the_previous`, `test_edit_of_a_confirmed_row_returns_it_to_pending`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_review.py -rs` is green.

### U8: Activity check and neighbour check

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1, U3 (`resolve`), U4 (store; tests seed confirmations with `begin_confirmation` and
  `activate_confirmation` directly, without `review.py`)
- **Files:** `checks.py`, `tests/test_checks.py`.
- **Change:** `check_activity(store, vocab, zone_code, activity) -> ActivityAnswer` and
  `check_neighbours(store, vocab, directory, neighbours: NeighbourSource, zone_code, lot_id, activity) ->
  NeighbourAnswer`, exactly as the Approach's algorithms; `citation_for(store, row) -> Citation` reads the
  document; `labels` filled from `STATUS_LABELS`. Pure code: no model, no network, no `dalila_data` call except
  through `directory.lot_zone`.
- **Tests:** activity: `test_check_before_confirmation_is_not_confirmed` (R1), `test_forbidden_with_citation`,
  `test_allowed`, `test_conditional_lists_conditions`, `test_no_clause_is_unknown`,
  `test_unknown_and_ambiguous_activity`, `test_query_of_200_chars_accepted_201_refused`,
  `test_blank_query_refused`, `test_edit_after_confirmation_does_not_change_the_answer` (R1),
  `test_new_document_version_makes_the_confirmation_stale` (R5), `test_adjacency_rows_do_not_answer_the_activity_check`.
  Neighbour (fake `NeighbourSource` and fake `ZoneDirectory`): `test_neighbours_not_confirmed`,
  `test_lot_not_found_and_lot_in_another_zone`, `test_no_adjacency_rule`,
  `test_unavailable_source_is_undetermined_and_lists_the_rules`, `test_conflict_names_the_neighbour_lot`,
  `test_pair_rule_is_symmetric`, `test_same_activity_pair`, `test_all_neighbours_clear_is_compatible`,
  `test_unknown_neighbour_activity_is_partial`, `test_conditional_rule_is_not_evaluable`,
  `test_every_finding_carries_a_citation`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_checks.py -rs` is green.

### U9: Ingestion and command line

- **Module:** `platform/modules/dalila_activities`
- **Depends on:** U1, U2 (extractor, `pdf_factory`), U3 (`propose`), U4 (store), U5 (default ports for the CLI)
- **Files:** `ingest.py`, `__main__.py`, `tests/test_ingest.py`, `tests/test_cli.py`.
- **Change:** `extract_zone(store, directory, vocab, ocr, settings, zone_code, *, documents_dir=None,
  document_id=None) -> ExtractionReport` as the Approach's steps 1 to 4: `ZoneNotFound` for an unknown zone;
  `ExtractionRefused("documents_dir_unset")` when neither argument nor setting names a folder, or
  `("no_specification_types")` when the configured list is empty and no `document_id` is given;
  `DocumentNotFound` for a `document_id` not in the zone; per document, in order: `unsafe_file_name`,
  `file_missing`, `too_large` (stat, before reading), `not_pdf`, SHA-256, `already_read` (R8), `extract_pdf` with
  the settings' bounds (reasons map to outcomes), pages under `min_page_chars` non-space characters to
  `ocr.read_page` (text gives `ocr`, `None` gives `unread` with empty text), `propose` on every page with text,
  `store.save_extraction`. One document failing never stops the next. `__main__.py`: argparse, `extract --zone N
  [--document-id ID] [--documents-dir DIR]` prints one JSON line per document outcome (no page text) and exits 0
  when every outcome is `read` or `already_read`, 1 otherwise, 2 for a usage error, an unknown zone or a refused
  extraction; `status --zone N` prints the zone table summary (counts per state, fingerprint, confirmation id and
  whether current), never quotes. Uses the `service` providers.
- **Tests:** `test_ingest.py` (fake directory, memory store, PDFs from `pdf_factory` written to `tmp_path`):
  `test_text_pdf_proposes_rows_citing_page_numbers`, `test_same_file_twice_adds_nothing` (R8),
  `test_changed_file_is_a_new_version`, `test_file_name_escaping_the_folder_is_refused` (`../x.pdf`, absolute
  path, symlink to outside), `test_missing_file_is_reported_and_the_next_is_read`,
  `test_size_at_limit_read_one_byte_over_refused_without_reading`, `test_non_pdf_is_refused`,
  `test_page_with_19_chars_goes_to_ocr_20_does_not`, `test_scanned_page_without_engine_is_unread`,
  `test_scanned_page_with_fake_engine_is_ocr_and_proposes`, `test_documents_dir_unset_is_refused`,
  `test_empty_type_list_requires_a_document_id`, `test_type_match_ignores_case_and_accents`.
  `test_cli.py`: `test_extract_exit_codes` (0, 1, 2), `test_output_has_no_page_text`, `test_status_summary`.
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_ingest.py modules/dalila_activities/tests/test_cli.py -rs` is green.

### U10: HTTP routes and app wiring

- **Module:** `platform/modules/dalila_activities`, `platform/app`
- **Depends on:** U5, U7, U8 (and U1's service)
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
    activities_router` (sorted position, after line 15); `"dalila_activities",` after line 36 in `MODULES`;
    `activities_router` appended to the router tuple (lines 54-55).
  - `platform/app/access.py`: one block after line 20 (`PLANNING`): `ACTIVITY_REVIEWERS: frozenset[Role] =
    frozenset({"dalila_admin"})` and `ACTIVITY_READERS: frozenset[Role] = frozenset({"dalila_admin",
    "afi_agent"})`; `"dalila_activities",` added to `_HEALTH_MODULES` (lines 28-31) on its own line; one POLICY
    block of 7 entries directly after line 38 (the health comprehension): GET zone, check, neighbour-check to
    `ACTIVITY_READERS`; the four POSTs to `ACTIVITY_REVIEWERS`.
  - `platform/app/tests/test_access.py`: `"dalila_activities"` added to `_HEALTH` (lines 175-177); one block of 7
    `LITERAL_MATRIX` entries with literal role sets directly after line 182; in the count assert change the
    leading `20` to `21` and append `+ 7`.
  - `platform/conftest.py`: one comment line and `os.environ["DALILA_ACTIVITIES_STORE"] = "memory"` inserted
    directly after line 26 (`AUDIT_STORE`), away from #140's insertion after `RULES_STORE`.
- **Tests:** `test_dalila_activities_wiring.py` (`signed_in_client`, memory stores, `service._reset_for_tests()`,
  `service.zone_directory` monkeypatched to a fake, rows seeded through `service.store().save_extraction` with an
  invented page): `test_reviewer_sees_rows_labelled_a_valider_and_a_fingerprint`,
  `test_reader_cannot_confirm` (`afi_agent` gets 403), `test_check_before_confirmation_is_not_confirmed`,
  `test_confirm_then_check_cites_the_clause_and_audits` (audit `list_events(module="dalila_activities")` holds one
  `zone_table_confirmed` with `validation`), `test_stale_fingerprint_is_409`,
  `test_neighbour_check_without_source_is_undetermined`, `test_actor_comes_from_the_session_not_the_body`
  (a body `actor` field is 422). Plus the existing `test_access.py` matrix, which now covers the 7 routes.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_dalila_activities_wiring.py app/tests/test_api.py -rs && lint-imports` is green.

### U11: Documentation and boundary tests

- **Module:** `platform/modules/dalila_activities`, root docs
- **Depends on:** U2, U3, U4, U5, U6, U7, U8, U9 (the boundary test scans their files; the README documents them)
- **Files:** `README.md` (module, French), `tests/test_boundaries.py`, shared `README.md` (root), `.env.example`.
- **Change:**
  - Module `README.md`: what the module does; the documents folder and that the PDFs are not in the repository;
    `python -m modules.dalila_activities extract|status`; the review and confirmation flow and roles; the two
    checks and their answers; limits: no OCR engine, French cues only, clauses split across pages, neighbour
    activity unavailable (B1), vocabulary `to_confirm`.
  - Root `README.md`: one row in "État des modules" directly after the `dalila_data` row (line 260) and one
    paragraph "**Règles d'activité de Dalila (`dalila_activities`).**" directly after the "Données Dalila"
    paragraph (lines 264-268), pointing to the module README.
  - `.env.example`: one block appended at the end of the file, every line commented: `# DALILA_ACTIVITIES_STORE=db`,
    `# DALILA_ACTIVITIES_DOCUMENTS_DIR=`, `# DALILA_ACTIVITIES_CONFIG_FILE=`, and the five bounds with their
    defaults, under a French heading line. `app/tests/test_env_template.py` must stay green; do not edit it.
  - `tests/test_boundaries.py` (scans the module's `.py` files except `tests/`):
    `test_module_never_names_lot_holders` (no file contains `lot_holders`, `promoter` or `original_name`),
    `test_module_imports_no_model_or_network_client` (no import of
    `modules.inference`, `httpx`, `requests`, `openai`, `anthropic`, `urllib.request`, `socket`),
    `test_only_contracts_of_other_modules_are_imported` (every `modules.<other>` import ends in `.contract`).
- **Done when:** `cd platform && pytest modules/dalila_activities/tests/test_boundaries.py app/tests/test_env_template.py -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency between them; U2 imports nothing from U1 (it only needs U1's `__init__.py` at gate time); disjoint files |
| 2 | U3, U4, U5 | Each needs only U1's contract; disjoint files |
| 3 | U6, U7, U8, U9 | U6 needs U4; U7 and U8 need U3 and U4; U9 needs U2, U3, U4, U5; disjoint files (U8 seeds the store directly, so it does not wait for U7) |
| 4 | U10, U11 | U10 needs U5, U7, U8; U11 needs the code units; disjoint files (U10 owns `app/` and `platform/conftest.py`, U11 owns the READMEs and `.env.example`) |

## Test strategy

The plan states the behaviour (Approach and R1 to R9), each unit's tests assert it on invented inputs, and the code
sits between. Every refusal reason and boundary (quote 9/10/1000/1001, page 0 and past the end, 19/20 page
characters, page count at and over the limit, file size at and one byte over, 200/201 query characters, 0 and 1
unread pages) has a test.

- Pure tests (U1 to U5, U7 to U9, U11) need no database and no network; PDFs are built by code; the extractor tests
  start a real child process with pypdf.
- `test_store_sql.py`, `test_migrations_all.py` and `test_schema_isolation.py` need Postgres: they skip locally
  when it is unreachable and run in CI and in the image test, where skipping fails the run.
- No test needs AFI's files, so no `afi_data` or `dalila_dump` marker is added. The real specifications cannot be
  tested here; the "Done when" hand check stays open (Part of #27).
- Commands: per unit as listed; the whole gate `cd platform && lint-imports && pytest -rs`.

## Edge cases

- A zone with no specification document listed, or listed with a missing file: `file_missing`, the zone cannot be
  confirmed (`no_document_read`).
- A PDF whose every page is scanned: all `unread`, zero rows; confirmation needs `accept_incomplete`.
- A clause split across two pages: each half is a separate clause; a half without a cue is skipped. A reviewer adds
  the row citing one page (documented limit).
- Arabic-only specification: no French cue matches, so no rows are proposed; the reviewer adds rows by hand (terms
  may be Arabic; cues are French only, documented).
- The same activity forbidden in one clause and allowed in another: confirmation refused (`conflicting_rows`).
- A row citing a document version that was replaced: confirmation refused; the old confirmation goes stale (R5).
- Two reviewers confirming at once: the version lock and the one-active index; the second gets `table_changed` or
  reuses the same pending snapshot.
- Vocabulary edited after a confirmation: ids still resolve; a removed id makes its rows unreachable by the check,
  and the next confirmation is refused (`unknown_activity`) until the rows are fixed.
- The vocabulary file is malformed: `load_vocabulary` refuses it, `health()` is `down`, checks raise rather than
  answering from a partial vocabulary.

## Project rules

- **Facts from code.** Statuses, conditions and citations are extracted by code patterns and confirmed by a
  person; the checks are code over the confirmed snapshot. No model decides or words an answer.
- **Humans decide.** Nothing here awards, approves, signs, notifies or pays. A zone table is used only after a
  person confirms it; the confirmation is audited with `Validation` (BF18 verb `confirmed`).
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

- **Contracts consumed:** `dalila_data.contract` (`get_zone`, `zone_documents`, `get_lot`), `audit.contract`
  (`AuditEvent`, `SourceRef`, `Validation`, `record`, `existing_keys`, `AuditWriteFailed`). Neither changes. No
  other module consumes `dalila_activities` yet; #26 (domain tools), #30 (conversation) and the agent will call
  `check_activity` and `check_neighbours` through the contract later.
- **Open PRs in this lane:** #31/#140 and #26/#141 append to the same hand-lists: `pyproject.toml` independence
  list and package data, `app/api.py` import, `MODULES` and router tuple, `app/access.py` `_HEALTH_MODULES`,
  `test_access.py` `_HEALTH` and the count line, `README.md`, `.env.example`. Those conflicts are positional and
  resolved by keeping every line (and summing the count: first term +1 per module, one `+ N` per route group).
  The pypdf line is identical to #140's. Elsewhere this plan inserts at different spots than #140 (`access.py`
  after line 20 and 38, `test_access.py` after line 182, `conftest.py` after line 26, `test_migrations_all.py`
  after the `dalila_data` entry). #141 changes `dalila_data`'s contract additively; nothing here depends on it.
- **Schema:** new schema `dalila_activities`, five tables, migrations `dalila_activities_0001`/`0002`;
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

- **BLOCKING B1 (ruling 27-6): no non-personal source of a neighbour lot's activity exists, and whether the
  specifications state adjacency rules at all cannot be known without the PDFs.** The only activity of an
  occupied lot is the holder's project (personal, not exposed); `Lot.nature_code` has no documented meaning. This
  plan builds the neighbour check up to that boundary: it lists the confirmed adjacency rules that apply to the
  requested activity with their clauses and answers `undetermined` / `neighbour_activity_unavailable`; the
  comparison is tested with a fake source behind the `NeighbourSource` port. Decide one: (a) accept this, and open
  a follow-up issue "neighbour activity source" for the comparison on real data; (b) AFI documents a non-personal
  lot field (for example, if `nature_code` is an activity class) and a follow-up adds that adapter; (c) another
  source you name. The plan as written implements (a) and needs no change for (b) or (c) beyond one adapter.
- Non-blocking Q2 (ruling 27-7): no AFI classification is available to this plan, so the vocabulary seed is the
  industrial sector families of the Approach, marked `to_confirm`. Confirm it, or name AFI's list (or NAT codes)
  and the file is replaced without code change. Proceeding on the seed.
- Non-blocking Q3: wiring a real OCR engine needs an inference operation that takes a page image (none exists:
  `inference/contract.py:38`). Follow-up issue, together with the processing of the real 25 PDFs and the hand check
  of the demo zones (the remaining "Done when", ruling 27-1).
- Non-blocking Q4: a decision model proposing rows through `inference.decide` (27-4 makes it optional) is left to a
  follow-up; proceeding with code patterns only.
- Non-blocking Q5: cues are French only. If some specifications are in Arabic, Arabic cues need a native reader to
  write them; until then those rows are added by hand.
- Data questions for the dispatcher (aggregates only, never values or file names): D1, the distinct
  `zone_documents.type` values and the count of each, to fill `specification_doc_types`; D2, whether `fichier`
  values contain a path separator and which extensions occur (counts); D3, how many zones have at least one
  document; D4, how many distinct `lots.LOT_NATURE` values exist and whether AFI documents their meaning (feeds B1
  option b).
- Environment: the test environment must have `pypdf>=4.3` installed (U2, U9 tests import it); implementers install
  nothing.
- Open blocker issues: none (#25 and #5 are closed).

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` (CI with `AFI_TESTS_FORBID_SKIPS=1` and Postgres).
2. Real path with an invented PDF: put a PDF with a few invented clauses in a folder, set
   `DALILA_ACTIVITIES_DOCUMENTS_DIR` and the doc type, run `python -m modules.dalila_activities extract --zone N`
   on a zone of the synthetic Dalila data; sign in as `dalila_admin`, `GET /dalila/activities/zone?zone_code=N`,
   confirm with the fingerprint, then `GET /dalila/activities/check?zone_code=N&activity=...` returns the status
   with the quoted clause; `GET /audit/events` (as `director_general`) shows the confirmation.
3. Regression signals: a check answering anything but `not_confirmed` for an unconfirmed zone; a row whose quote
   is not on its page; an audit event carrying a quote or a name; `test_access.py` count failing after a merge
   (resolve by summing).

## Out of scope

- Processing the real 25 specifications and the hand check of the demo zones (needs the files; ruling 27-1).
- An OCR engine and the inference operation it needs (Q3); Rassed OCR (#55).
- The neighbour activity source (B1), lot adjacency geometry.
- Model-proposed rows (Q4); the ontology (#28); the conversation (#30); a review screen.

## Design review

To be filled in after the Codex audit and red team.
