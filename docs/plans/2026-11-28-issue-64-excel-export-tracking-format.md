# Rassed: Excel export in AFI's tracking format

- **Issue:** #64
- **Status:** Approved by owner ruling after audit round 2 (final)
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_importers`, `platform/app`
- **Plan item:** R2-12 (phase 2, wave 3)
- **Base:** `origin/main` at 3501cb4 (the commit that dropped the removed data file is not an ancestor)
- **Date:** 2026-11-28

## Context

AFI keeps its tender follow-up in one Excel workbook, which Rassed imports
(`import-afi`). After the import, people record step dates in the platform (opening,
report sent, commission, board, signature). Those dates live only in Rassed. AFI needs
its own table back: the same sheet, filled with the current state. Then the people who
still work in Excel see what was recorded in the platform, and the platform can read the
table again later.

The scope ruling on the issue sets five points. (1) The layout is AFI's tracking sheet as
the importer reads it, and the importer's column map is the single source of truth. (2)
The acceptance test is a round trip on synthetic data: `import(export(x))` gives back the
same lots, dates and statuses. AFI's real workbook never appears in the repository or a
test. (3) Every value comes from code; there is no model call. Computed deadlines (J60,
J90, J120, J120-45) are written as the platform computes them and labelled as computed.
(4) The export is confidential. An authorised role requests it through the permission
table, and it is never sent anywhere or logged. (5) A screen button, other formats and the
nine-phase record are out of scope.

**Owner ruling on headers** (a comment on the issue, after audit round 1): the export
writes AFI's columns at AFI's column letters with Rassed's French and Arabic labels, held
in one constant. AFI's exact header texts are not in the repository. When they are
supplied, they replace that constant, with no other change.

The repository is public. This plan describes data by its shape only.

## Current state

All paths are relative to `platform/` in this worktree (fresh `origin/main`).

**The importer is a fixed-letter reader**

- `modules/proc_importers/adapters/tracking_xlsx.py:18-19`: `SHEET = "آجال الصفقات"`,
  `FIRST_ROW, LAST_ROW = 8, 58  # tender rows; summary block starts below`. Header row 7
  (comment at :21).
- `tracking_xlsx.py:22-29`: `COLS` is a `dict[str, str]` from a logical key to a column
  letter. It has 20 keys: n B, reference C, object D, nature F, contract_days G,
  plan_month L, tuneps_insertion N, opening O, sent_for_evaluation Q,
  evaluation_report S, commission_number AA, commission_submission AB,
  commission_opinion AC, awardee AD, board_number AE, board_date AF,
  board_opinion AG, signature_date AH, registration_date AI, amount AJ.
- `tracking_xlsx.py:117-154` (`_parse_rows`):
  - Each cell is read as `ws[f"{COLS[key]}{i}"]` (:121). No header text is read for data
    columns.
  - A row is kept when any of n, reference or object is non-empty (:122-123). A
    secondary row can therefore be identified by its object cell alone.
  - A row with n set starts a tender (:124-126). The rows below it, with n blank, are its
    lots, and they take object, nature and contract_days from the tender row, whatever
    their own D, F and G cells hold.
  - At :138-142, for a lot row, any date in `SHARED_DATES` (:34: plan_month,
    tuneps_insertion, opening, sent_for_evaluation) that parses to None is replaced by
    the tender row's value. Any cell that parses to None triggers it: empty, the 1900
    placeholder, or text.
- `tracking_xlsx.py:37-50` (`parse_date`): `datetime` cells are kept unless the year is
  before 2000. Strings are read as `%d/%m/%Y %H:%M` or `%d/%m/%Y`. Everything else
  becomes None.
- `tracking_xlsx.py:53-62` (`parse_amount`): None for `UNSUCCESSFUL` (:32) or empty,
  else `float(...)`. That also accepts `"nan"` and `"inf"`.
- `tracking_xlsx.py:69-80`: `lot_of` takes the label after `القسط`, and `base_ref` takes
  `\d{2}/\d{4}` from the reference or, failing that, the whole stripped text. The platform
  stores only these two results, not the original cell text.
- `tracking_xlsx.py:143-151`: numbers and opinions become `str(v).strip()`, the awardee
  is stripped (an empty awardee becomes None), and nature goes through `NATURE` (:31).
- `tracking_xlsx.py:157-195` (`main`):
  - opens `raw_dir/"suivi_ao_2026.xlsx"` with `data_only=True` (:159);
  - recomputes the J dates through `proc_rules.contract.j120_milestones`, keeping the
    opening's time of day (:165-172);
  - computes `evaluation_days = ((er or today) - se).days` on datetimes (:174),
    dg_authorization_needed, `status_of` (:94-109), days_left_to_j120 and
    board_after_j120, all as of `today`;
  - writes `tenders_2026.json/.csv`. With zero rows it raises `IndexError` at :191
    (`ser[0]`).
- `tracking_xlsx.py:197-245`: `find_afi_j_columns` locates AFI's J columns by header
  text in rows 1-7 (`_J_PATTERNS` :207-212). Column E, which repeats the J120 header
  above text, is set aside by `_is_text_column` (:221-226). The importer's main path
  never reads the J columns.
- `modules/proc_importers/synthetic.py:34-45`: a second, partial map `COLUMNS` (16 keys).
  `J_COLUMNS` holds W/X/Y/Z with AFI's J header texts (`J120_HEADER` at :42), and
  `J_TEXT_COLUMN = "E"`. Nothing ties either to `COLS`.
- `modules/proc_importers/service.py:31-60` (`run_import`): `today` is
  `datetime.combine(get_settings().today(), ...)`. Import runs xlsx, then JSON, then
  `TenderLot.from_clean_rows`, then `contracts.replace_all`. It also publishes an event
  and writes an audit entry through `_write` (:77-87).

**The platform's current state**

- `modules/proc_contracts/contract.py:28-70`: `TenderLot`. Ids are positional
  (`from_clean_rows`, :72-86): n, or `n.k` for the k-th row of a tender that has several
  rows.
- `modules/proc_contracts/contract.py:193-198` `record_event(event, *, session, actor_kind)`
  takes a `LifecycleEvent(lot_id, step, on, recorded_by, confirmed, correction, note)`
  (:168-175). It raises `ReadOnlyStore` on the JSON store
  (`adapters/json_files.py:26-28`).
- `modules/proc_contracts/service.py:236-242`: `record_event` updates **only the lot
  named in the event**. A step shared by the tender (opening, sent_for_evaluation) that
  is recorded on one lot leaves its siblings unchanged. That is how a sibling ends up
  blank while the tender row holds a date.
- `service.py:172-176` `_step_update`: the recorded date is stored at midnight, and an
  opening also rewrites the J dates.
- `service.py:174-186` `with_derived_fields`: computes `evaluation_days` on calendar
  dates (`er.date() - se.date()`, :178). It runs at import (on changed lots) and at
  each event. `list_tenders` (`service.py:277-284`) returns stored values without
  recomputing them, so status, evaluation_days, days_left_to_j120 and
  dg_authorization_needed are snapshots from the last write.
- `service.py:106-122` `derive_status`: the same rules as `status_of`. `unsuccessful`
  is kept and never derived from dates.
- `modules/proc_rules/contract.py` `j120_milestones(opening)` returns a `RuleResult`
  with `rule_id`, `kind`, `status` and a value dict with j60, j90, j120 and
  j120_minus_45.

**Access, audit, logging and tests**

- `app/access.py:44` `POLICY`. An unlisted route is denied (`enforce_access`, :134). A
  wrong role gets `403 {"detail": "Accès refusé pour votre rôle."}`, and no session gets
  401. The named sets are at :18-35, and the drafts download row is at :85.
- `app/tests/test_access.py:193` `LITERAL_MATRIX`. The count at :273 sums to 91 on this
  base.
- `app/api.py:67-71`: the router tuple, and the imports at :15-31.
- `modules/proc_drafts/adapters/http.py:89-99`: the download precedent.
- `modules/audit/contract.py`: `record(AuditEvent)`. `FORBIDDEN_DETAIL_KEYS` is checked in
  `details`.
- There is no request or response logging middleware in `app/` or `kernel/`. Uvicorn's
  access log records method, path and query string.
- `modules/identity/contract.py:41` `User(id, ...)`, and `:178` `current_user`.
- `platform/conftest.py:20-21`: the whole suite runs with `AS_OF=2026-11-27` and
  `RASSED_TENDER_SOURCE=json`.
- `kernel/testing.py:120-149` `configured_database`: changes only `DATABASE_URL`, and
  clears `get_settings`'s cache on entry and on exit.
- `modules/proc_importers/tests/test_importers.py:25-35`: the integration pattern
  (`temporary_database`, `upgrade`, `configured_database`).

**What does not exist**

- No export, writer or download of the tracking table. No xlsx writer returns bytes, and
  `proc_importers` has no HTTP adapter.
- No header text for the 20 data columns exists in code (resolved by the owner ruling
  above). AFI's "days left" and "evaluation days" formula columns have no known letter.
- No way in the sheet to say "this lot has no date for a shared step" that the importer
  respects: every value that parses to None is inherited (:140-141).
- No formula-injection sanitiser, no round-trip test, and no test tying
  `synthetic.COLUMNS` to `COLS`.
- No audit action for an export, and no export-specific role set.
- No `NotImplementedError` stubs in the modules involved.

## Approach

Put the export in **`proc_importers`**, which owns AFI's layout. Write the workbook with
openpyxl (already a dependency, `pyproject.toml:22`), reading every position from the
importer's own constants. Read the data from `proc_contracts.contract.list_tenders()`,
which holds the recorded step dates. Serve it on **`GET /exports/tracking`** behind a new
`POLICY` row, and write one content-free audit entry per export.

**Shared step dates on lot rows (the round-1 blocker).** A sibling lot can lack a shared
date that its tender row holds, because `record_event` updates only one lot. Under the
importer's inheritance, a blank cell, and every other value that parses to None, would
come back as the tender row's date. That would invent a date nobody recorded.

The fix makes one narrow change to the importer:

- **The marker.** `tracking_xlsx.py` gets a constant `NO_DATE = "sans date / دون تاريخ"`.
  `_parse_rows` does not inherit a shared date when the lot row's cell is exactly that
  text after whitespace collapse.
- **What the export writes.** The marker goes in exactly those cells: a lot row, a
  shared step, the lot has no date, and the tender row has one.

Why this keeps AFI's real sheet safe:

- The behaviour changes only for a cell holding this exact Rassed text, which AFI's
  sheet does not contain.
- A parametrized test pins that every other cell value still inherits: empty, blank,
  the 1900 placeholder, other text, and the marker with extra text.
- The `afi_data` test `test_raw_reimport_matches_committed_clean` checks the real file
  locally.
- The marker is also readable by a person at AFI: it states the lot has no date.

The rejected alternatives for the blocker:

- **Writing the 1900 placeholder and stopping inheritance on it.** AFI's own sheet uses
  that placeholder, so importing the real file could change in ways this repository
  cannot test.
- **Accepting the inheritance.** It invents a date.

**The rest of the layout:**

- **Sheet and rows.** Sheet `SHEET`, header row 7, data from `FIRST_ROW`.
- **Data columns.** The 20 data columns are at `COLS[key]`, with labels from the one
  `HEADERS` constant (owner ruling).
- **J columns.** The J columns are at new `J_COLS` constants, with AFI's exact J header
  texts, so `find_afi_j_columns` still finds them.
- **Column E.** It holds the text `"dd/mm/yyyy / N j"`.
- **Secondary rows.** A secondary row leaves B, F and G blank. D is blank unless C is
  blank: then D holds the lot's object, or the fixed text `LOT_ROW = "lot / قسط"` when
  the object is empty, so the importer keeps the row.
- **Direction and legend.** The sheet is right to left. A legend sheet `Rassed` labels
  the computed columns with rule id, kind and status from `proc_rules`.

Rejected:

- **Filling AFI's uploaded original.** It needs an upload route, and real files would
  pass through the platform.
- **A CLI command.** The CLI has no role check (`app/cli.py`), so it would bypass the
  permission table.

### Rules (each with the test that fails if it breaks)

**R1, the round trip.**

- **Domain.** R1 covers lots that the importer produced from a sheet, after any
  sequence of `record_event` calls, with dates from 2000-01-01 on. Call this "the
  domain".
- **Process.** For a lot list L in the domain, run `write_tracking(L, as_of)`. Save the
  bytes as `suivi_ao_2026.xlsx`. Run `tracking_xlsx.main(raw, clean, today=midnight(as_of))`
  and `TenderLot.from_clean_rows` on the result. This gives a list L' with the same ids
  as L.
- **Fields that are equal, lot by lot.** For each lot these fields are equal:
  - identity: `id`, `n`, `lot_index`, `lot`, `reference`. A blank reference (None,
    `""` or only whitespace) reads back as None. See R3;
  - description: `object`, with None exported as an empty cell and read back as `""`
    by importer convention; `kind`; `nature`; `contract_days`;
  - dates: `plan_month`, `tuneps_insertion`, `opening`, `sent_for_evaluation`,
    `evaluation_report`, `commission_submission`, `board_date`, `signature_date`,
    `registration_date`, compared **to the minute**. That is the importer's own
    resolution, because `iso()` writes clean JSON to the minute
    (`tracking_xlsx.py:65-66`). The writer drops seconds and microseconds;
  - commission and board: `commission_number`, `commission_opinion`, `board_number`,
    `board_opinion`. A value that is `""` reads back as None (the importer turns a
    whitespace-only cell into `""`, :147-149, and an empty cell into None);
  - award: `awardee`, except that an unsuccessful lot reads back the marker
    `UNSUCCESSFUL`; `amount_tnd`, **exactly** (bit for bit, with NaN equal to NaN; see
    R13);
  - computed: `j60`, `j90`, `j120`, `j120_minus_45`, `board_after_j120`.
- **Text.** Text fields are promised as the importer stores them: R1 compares the
  stored value, which the importer already stripped. Leading or trailing whitespace
  that the importer strips (object, opinions, numbers, awardee: :125, :147-151) is not
  promised to survive a round trip. It is still written to the workbook unchanged, and
  R11's formula safety holds for it.
- **Status.** `status` is equal whenever the stored status is current at `as_of`
  (`derive_status(lot, as_of) == lot.status`). That holds for every lot written by an
  import or an event on `as_of`. Otherwise L' carries the status derived at `as_of`.
- **Fields that are not compared**, with the reason:
  - `row` (rows are packed);
  - `commission_file_complete` (AFI's sheet has no column for it);
  - `zone`, `governorate`, `directorate`, `location_status` (not in AFI's sheet);
  - `evaluation_days`, `dg_authorization_needed`, `days_left_to_j120`. These are not
    cells. The importer recomputes them as of the import day with its own formula (see
    the separate finding under Risks).
- **Tests:**
  - `test_tracking_export.py::test_round_trip_of_the_synthetic_portfolio`
  - `::test_round_trip_after_recorded_steps` (siblings with differing shared dates, as
    `record_event` produces them)
  - `::test_round_trip_of_boundary_lots`
  - `::test_stale_status_is_rederived_at_as_of`

**R2, no invented shared date.** When a lot row's shared date is None and its tender
row's is not, the exported cell holds `NO_DATE`, and the re-imported lot has None.
`_parse_rows` behaves exactly as before for every cell value other than `NO_DATE`.
Tests:

- `test_tracking_inheritance.py::test_no_date_marker_stops_inheritance`
- `::test_inheritance_is_unchanged_for_any_other_value` (parametrized over None, `""`,
  `"   "`, `datetime(1900, 1, 1)`, `"01/01/1900"`, `"n/a"`, `NO_DATE + " x"`)
- `::test_marker_on_a_tender_row_or_unshared_column_reads_as_no_date`
- `test_tracking_export.py::test_round_trip_after_recorded_steps`
- the existing `test_tracking_rules.py`, `test_synthetic.py` and
  `test_importers.py::test_import_synthetic_set_into_a_temporary_database`, unchanged.

**R3, no lost row, no misplaced step.** Every lot in the domain occupies one row that
the importer keeps, so positional ids are preserved and a recorded step replayed on
re-import lands on the same lot:

- a tender row always carries n, an `int`, never blank;
- a secondary row carries a non-blank C, or else a non-blank D;
- "Blank" means None, `""`, or a string that is empty after `.strip()`. A blank
  reference is treated exactly like a missing one: C stays empty. D then holds the
  object when the object is non-blank, else `LOT_ROW`.

I checked every other value the importer uses to identify a row:

- `n` is always an int on a tender row;
- the lot label comes from `\S+` and is never blank;
- the object on a tender row does not matter, because n already keeps the row.

So the reference is the only identifying value that can be blank but not None.

Tests:

- `test_tracking_export.py::test_reference_free_lot_rows_are_kept`, parametrized over
  reference None, `""` and `"   "`, crossed with an object that is non-blank or blank;
- `::test_round_trip_of_boundary_lots`;
- `test_export_service.py::test_confirmed_step_stays_on_its_lot_after_round_trip`
  (integration, below), which replays confirmed signatures through the real re-import.

**R4, single source of truth.** The writer holds no column letter, sheet name or row
number of its own. It reads `COLS`, `J_COLS`, `J_TEXT_COL`, `SHEET`, `HEADER_ROW`,
`FIRST_ROW`, `LAST_ROW`, `HEADERS`, `NO_DATE` and `LOT_ROW` from `tracking_xlsx` at call
time. Per the owner ruling, `HEADERS` covers exactly the importer's columns. Tests:

- `test_tracking_layout.py::test_writer_follows_a_moved_column`
- `::test_every_importer_column_is_written_at_its_letter`
- `::test_headers_cover_exactly_the_importer_columns`
- `::test_synthetic_writer_agrees_with_the_importer_map`
- `::test_find_afi_j_columns_reads_the_export`

**R5, current state.** The export writes what `list_tenders()` returns at request time,
including step dates recorded after the last import. Tests:

- `test_export_service.py::test_export_writes_the_current_lot_values`
- `::test_recorded_steps_reach_the_export` (marked `integration`)

**R6, computed values from code.** The J cells hold the lot's stored `j*` values, which
come from `proc_rules.j120_milestones`. No cell in the workbook is a formula. Each
computed column carries a "calculé par Rassed" comment with rule id, kind and status,
and the legend sheet lists them. Tests:

- `test_tracking_export.py::test_computed_columns_are_values_and_labelled`
- `test_export_service.py::test_j120_follows_a_recorded_opening` (marked `integration`)

**R7, authorised roles only.** `procurement_officer` and `director_general` get the file.
Every other role gets 403, and a request with no session gets 401. Tests:

- `test_api_tracking_export.py::test_allowed_roles_get_the_workbook`
- `::test_other_roles_are_refused`
- `::test_no_session_is_refused`
- the literal matrix in `test_access.py`

**R8, never logged.** No log record emitted during an export contains any cell text or
amount. The route takes no query or path parameters. Error messages hold only fixed text,
a lot id, a field name and counts. Tests:

- `test_export_service.py::test_export_logs_no_content`
- `::test_errors_carry_no_cell_content`
- `test_api_tracking_export.py::test_route_takes_no_parameters`

**R9, never sent.** An export publishes no event and imports no model, notifier or
network library. The bytes go only into the HTTP response, with
`Cache-Control: no-store`. Tests:

- `test_export_service.py::test_export_sends_nothing`
- `::test_export_code_imports_no_sender`

**R10, audited without content.** Each successful export writes exactly one audit entry,
`proc_importers.tracking_exported`. Its `actor` is the account id, and `details` has
exactly the keys `as_of`, `rows` and `cleaned_cells`. If the audit write fails, no file
is returned. The document properties name no person. Tests:

- `test_export_service.py::test_export_writes_one_content_free_audit_entry`
- `::test_audit_failure_returns_no_file`
- `test_tracking_export.py::test_workbook_properties_name_no_person`

**R11, no formula injection.** Every text cell is written with `data_type = "s"`. Text
starting with `=`, `+`, `-`, `@`, tab or carriage return also gets `quotePrefix = True`.
The string stored in the workbook is unchanged, and no worksheet XML part contains an
`<f>` element. On re-import, the value equals the importer's own treatment of the
original, which is stripped for the fields it strips. Test:
`test_tracking_export.py::test_formula_like_text_is_never_a_formula`.

**R13, exact amounts.** A finite amount `x` is written as a number cell when
`float(openpyxl.compat.strings.safe_string(x)) == x`. openpyxl serialises numbers with
16 significant digits (`compat/strings.py:18`), and this check confirms that form gives
back `x`. Otherwise `x` is written as the text `repr(x)`, Python's shortest exact form,
which `parse_amount` reads back to the same float. Non-finite amounts are written as
text (R12). Test: `test_tracking_export.py::test_amounts_round_trip_exactly`. Its cases:

- written as a number: `0.0`, `120000.0`, `1234567.89`, `0.3`;
- written as text, because their shortest exact form needs 17 significant digits:
  `0.30000000000000004` and `1.0000000000000002`;
- the test asserts the expected cell type through the rule itself (the `safe_string`
  check), so a change in openpyxl's precision moves a case without breaking exactness;
- every case reads back with `==`, and the test also asserts which cell type each case
  got.

**R12, refusals and limits.** All of these raise subclasses of `TrackingExportError`,
and the route answers each with 409 and a fixed message:

- **Empty table.** An empty table raises `EmptyTable`. The real importer cannot read a
  headers-only sheet (`tracking_xlsx.py:191`), and that failure is what protects the
  platform from wiping every lot on an empty file. So the export refuses it rather than
  produce a file the import rejects.
- **Capacity.** More than `MAX_LOTS = LAST_ROW - FIRST_ROW + 1` (51) lots raises
  `TooManyLots`.
- **Cell length.** A text over 32,767 characters raises `CellTooLong(lot_id, field)`.
- **Early dates.** A date before 2000-01-01 raises `DateOutOfRange(lot_id, field)`,
  because the importer would silently drop it.
- **Illegal characters.** Characters XML forbids are removed and counted in
  `cleaned_cells`. R1 does not hold for those cells, so they are excluded from R1's
  domain.
- **Non-finite amounts.** NaN and infinite amounts are written as the text `"nan"`,
  `"inf"` or `"-inf"`, which `parse_amount` reads back identically. A numeric NaN cell
  would be saved empty and lost.

Tests:

- `test_tracking_export.py::test_empty_table_is_refused`
- `::test_capacity_boundary`
- `::test_text_length_boundary`
- `::test_date_range_boundary`
- `::test_illegal_characters_are_removed_and_counted`
- `::test_non_finite_amounts_round_trip`
- `test_api_tracking_export.py::test_refusals_are_409_without_content`

## Work units

### U1: The importer's no-date marker and layout constants

- **Module:** `platform/modules/proc_importers`
- **Depends on:** none
- **Files** (exhaustive):
  - `platform/modules/proc_importers/adapters/tracking_xlsx.py`
  - `platform/modules/proc_importers/tests/test_tracking_inheritance.py` (new)
- **Change:**
  1. **Constants.** Add these to `tracking_xlsx.py`, next to `COLS`:
     - `HEADER_ROW = 7`.
     - `J_COLS: dict[str, tuple[str, str]]`, with keys `j60`, `j90`, `j120` and
       `j120_minus_45`. The `(letter, header)` pairs are copied from
       `synthetic.py:42-45`: `W`/`"J60"`, `X`/`"J90"`, `Y`/the exact `J120_HEADER` string
       (trailing space, typographic apostrophe), and `Z`/`"J120 (-45j)"`.
     - `J_TEXT_COL = "E"`.
     - `HEADERS: dict[str, str]`, one `"<French> / <Arabic>"` label per `COLS` key, with
       the comment "Rassed's labels (owner ruling); AFI's exact header texts replace this
       constant when supplied".
     - `NO_DATE = "sans date / دون تاريخ"` and `LOT_ROW = "lot / قسط"`.
     - `MAX_LOTS = LAST_ROW - FIRST_ROW + 1`.
     - `NATURE_RAW = {v: k for k, v in NATURE.items()}`.
  2. **The marker check.** Add `def is_no_date(v) -> bool`. It returns True only when
     `isinstance(v, str)` and `" ".join(v.split()) == NO_DATE`.
  3. **Inheritance.** In `_parse_rows`, change the inheritance condition at :140 to
     `if r[k] is None and cell("n") is None and k in SHARED_DATES and not is_no_date(cell(k)):`.
     Change nothing else in the parser, `main`, `parse_date` or the J-column tools.
- **Tests** in `test_tracking_inheritance.py`. They build workbooks with openpyxl into
  `tmp_path`, with the `put` and `build` style of `test_tracking_rules.py:16-30` and
  :223:
  - `test_no_date_marker_stops_inheritance`: a tender row with an opening and
    sent_for_evaluation, and a lot row with `NO_DATE` in Q and blank O. The lot gets
    sent_for_evaluation None and inherits the opening. Fails before the change.
  - `test_inheritance_is_unchanged_for_any_other_value`: parametrized over None, `""`,
    `"   "`, `datetime(1900, 1, 1)`, `"01/01/1900"`, `"n/a"` and `NO_DATE + " x"`. In
    each case the lot inherits the tender row's date, which pins today's behaviour.
  - `test_marker_with_extra_whitespace_is_still_the_marker`.
  - `test_marker_on_a_tender_row_or_unshared_column_reads_as_no_date`: the marker in
    the evaluation_report column, or on a tender row, gives None and nothing else
    changes.
- **Done when:**
  - `cd platform && pytest modules/proc_importers -rs && lint-imports` is green;
  - the existing `test_tracking_rules.py`, `test_synthetic.py` and `test_demo.py` are
    unchanged and green;
  - the owner runs the `afi_data` tests locally before merge (see Verification).

### U2: The pure workbook writer

- **Module:** `platform/modules/proc_importers`
- **Depends on:** U1 (reads its constants and `is_no_date` semantics)
- **Files** (exhaustive):
  - `platform/modules/proc_importers/adapters/tracking_export.py` (new)
  - `platform/modules/proc_importers/tests/test_tracking_export.py` (new)
  - `platform/modules/proc_importers/tests/test_tracking_layout.py` (new)
- **Change.** In `tracking_export.py`:
  1. **Errors.** `class TrackingExportError(ValueError)`, with the subclasses
     `EmptyTable`, `TooManyLots(count, capacity)`, `CellTooLong(lot_id, field)` and
     `DateOutOfRange(lot_id, field)`. Messages are fixed French text plus those values
     only.
  2. **Types.** `@dataclass(frozen=True) ComputedLabel(rule_id: str, kind: str, status: str)`
     and `@dataclass(frozen=True) Workbook(content: bytes, rows: int, cleaned_cells: int)`.
  3. **`reference_cell(reference, lot) -> str | None`.**
     - Return None when `reference` is blank: None, `""` or whitespace only (R3).
     - Return `reference` unchanged when `lot` is None or `lot_of(reference) == lot`.
     - Otherwise return `f"{reference} - القسط {lot}"`.
  4. **`write_tracking(lots, as_of, label) -> Workbook`.** Import `TenderLot` from
     `modules.proc_contracts.contract`. Read every layout value through the module object
     (`tracking_xlsx.COLS[...]`), never with `from ... import COLS`.
     - **Refusals first.** Raise `EmptyTable` for `[]`, and `TooManyLots` above
       `MAX_LOTS`.
     - **Order.** Group by `n`. Order the groups by the smallest `row` (None last), then
       by `n`. Within a group, order by `lot_index`, None first. Rows are packed from
       `FIRST_ROW`.
     - **Tender row (first of a group).** Write B=n, D=object (None when empty),
       F=`NATURE_RAW.get(nature, nature)`, G=contract_days, and every date.
     - **Secondary row: B, F and G** stay empty.
     - **Secondary row: C and D.** C is `reference_cell(...)`. When that is None, D is
       the object if it is non-blank, else `LOT_ROW`. Otherwise D stays empty. "Blank"
       is None, or a string empty after `.strip()`.
     - **Secondary row: shared dates.** For each date in `SHARED_DATES`:
       - the lot's value when it is not None and differs from the tender row's;
       - empty when it equals the tender row's;
       - `NO_DATE`, as text, when the lot's value is None and the tender row's is not;
       - empty when both are None.
     - **Secondary row: other dates.** Written always.
     - **Dates.** Write a `datetime` cell truncated to the minute (seconds and
       microseconds set to 0, which is the importer's resolution), using number format
       `dd/mm/yyyy`, or `dd/mm/yyyy hh:mm` when the time is not midnight. Raise
       `DateOutOfRange` for a year before 2000.
     - **AA, AC, AE, AG.** Write the numbers and opinions as text.
     - **AD.** When `status == "unsuccessful"`, write `UNSUCCESSFUL`. Otherwise write the
       awardee.
     - **AJ.** None is empty. A finite amount `x` is written as a number when
       `float(openpyxl.compat.strings.safe_string(x)) == x`, and otherwise as the text
       `repr(x)` (R13). A non-finite amount is written as text: `str(x)`, which gives
       `"nan"`, `"inf"` or `"-inf"`. Amount text goes through the text helper, so a
       leading `-` gets `quotePrefix`.
     - **J columns.** Write the lot's `j60`, `j90`, `j120` and `j120_minus_45` at the
       `J_COLS` letters as date cells.
     - **Column E.** `f"{j120:%d/%m/%Y} / {(j120.date() - as_of).days} j"`, or empty when
       j120 is None or the status is signed or unsuccessful.
     - **Header row `HEADER_ROW`.** `HEADERS[k]` at each `COLS[k]`, and the J headers at
       `J_COLS`. The J120 header goes at E only when at least one E cell is filled. Each
       J and E header carries a `Comment` (author `"Rassed"`): "Valeur calculée par
       Rassed (règle {rule_id}, {kind}, {status}) : une valeur, pas une formule."
     - **Banner and sheet view.** A1 holds "Rassed : suivi des appels d'offres au
       {as_of:%d/%m/%Y} (CONFIDENTIEL)". Set `rightToLeft = True`.
     - **Legend sheet `Rassed`.** It holds as_of, the row count, "Confidentiel : ne pas
       transmettre hors de l'AFI", and one line per computed column with
       rule_id/kind/status. No lot data.
     - **Text helper.** Every text cell goes through one helper:
       - it removes `openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE` matches and counts each
         changed cell;
       - it raises `CellTooLong` above 32,767 characters;
       - it sets the value and `data_type = "s"`;
       - it sets `quotePrefix = True` when the text starts with `= + - @ \t \r`.
     - **Properties.** `creator = "Rassed"`, `lastModifiedBy = None`.
     - **Output.** Save to `BytesIO`. Log nothing.
- **Tests.** The round-trip helper is test-local:
  - write the bytes as `tmp/raw/suivi_ao_2026.xlsx`;
  - run `tracking_xlsx.main(raw, clean, today=datetime.combine(as_of, time()))`;
  - read `tenders_2026.json` through `TenderLot.from_clean_rows`;
  - compare by id on R1's field list, through one `assert_round_trip(before, after)`
    helper that lists those fields explicitly.

  `test_tracking_export.py`:
  - `test_round_trip_of_the_synthetic_portfolio`: run `write_synthetic_dataset` into
    `tmp_path`, import it through `main`, export, re-import, and apply R1.
  - `test_round_trip_after_recorded_steps`. Start from the synthetic lots. Use
    `model_copy` to apply what `record_event` produces, written out explicitly in the
    test:
    - the step date at midnight;
    - J dates from `j120_milestones` for an opening;
    - status re-derived, written as the expected literal.

    Cases: a sent_for_evaluation on the first lot of a multi-lot tender only; an opening
    on a second lot only; a corrected date on a sibling. Assert R1, and that each
    untouched sibling has None (R2).
  - `test_round_trip_of_boundary_lots`, with hand-built lots covering:
    - every status;
    - a tender with three lots;
    - a lot with no dates;
    - a lot with only an opening;
    - an unsuccessful lot with an awardee of None;
    - dates 31/12 at 23:59, 01/01, 29/02/2028 and 31/01, and a time of day on the
      opening. An input of 23:59:59 is compared as 23:59, since R1 promises the minute;
    - a non-pattern reference that contains its lot label;
    - amounts 0, 1234567.89, 0.30000000000000004 and None;
    - object None;
    - commission and board fields of `""`, which read back as None.
  - `test_stale_status_is_rederived_at_as_of`: a lot stored as "published" whose opening
    equals `as_of` comes back "opened".
  - `test_reference_free_lot_rows_are_kept`: parametrized over reference None, `""` and
    `"   "`, crossed with a non-blank object and a blank one (`""` or `"  "`).
    - The lot is a secondary lot placed before another secondary lot of the same tender.
    - The lot count and every id are unchanged.
    - The lot after it keeps its own id and its own distinguishing date.
    - The blank reference reads back as None (R3).
  - `test_reference_cell_inverts_the_importer` (parametrized, against `base_ref` and
    `lot_of`).
  - `test_arabic_and_french_text_round_trip`.
  - `test_formula_like_text_is_never_a_formula`: values `"=1+1"`, `"+216"`, `"-5"`,
    `"@SUM(A1)"`, `"=HYPERLINK(\"x\")"` and `"\t=1"` in object, awardee and opinion.
    Reloaded with `data_only=False`, no cell has `data_type == "f"`, every value stored in
    the workbook is identical to the input, and no `xl/worksheets/*.xml` contains `<f>`.
    On re-import, each value equals the importer's treatment of the input, which is
    `"\t=1"` stripped to `"=1"` for the stripped fields (R11).
  - `test_empty_table_is_refused`, `test_capacity_boundary` (51 passes, 52 raises), and
    `test_text_length_boundary` (32,767 round-trips, 32,768 raises).
  - `test_date_range_boundary` (2000-01-01 round-trips, 1999-12-31 raises).
  - `test_illegal_characters_are_removed_and_counted`.
  - `test_non_finite_amounts_round_trip` (nan, inf and -inf come back the same; NaN is
    compared with `math.isnan`).
  - `test_amounts_round_trip_exactly` (R13).
  - `test_computed_columns_are_values_and_labelled`.
  - `test_workbook_properties_name_no_person`.

  `test_tracking_layout.py`:
  - `test_every_importer_column_is_written_at_its_letter`.
  - `test_writer_follows_a_moved_column`: monkeypatch `tracking_xlsx.COLS` so object
    sits at `H`. The export writes it at `H8` and nothing at `D8`.
  - `test_sheet_name_and_rows_come_from_the_importer`.
  - `test_headers_cover_exactly_the_importer_columns` (`HEADERS.keys() == COLS.keys()`,
    every label non-empty).
  - `test_find_afi_j_columns_reads_the_export`: it returns the `J_COLS` letters on the
    synthetic portfolio, and does not raise on a table where no lot has an opening.
  - `test_synthetic_writer_agrees_with_the_importer_map`: `synthetic.COLUMNS` is a subset
    of `COLS` with the same letters, and `synthetic.J_COLUMNS` letters and headers equal
    `J_COLS`.
- **Done when:** `cd platform && pytest modules/proc_importers -rs && lint-imports` is
  green.

### U3: Export service, contract and HTTP adapter

- **Module:** `platform/modules/proc_importers`
- **Depends on:** U2
- **Files** (exhaustive):
  - `platform/modules/proc_importers/contract.py`
  - `platform/modules/proc_importers/service.py`
  - `platform/modules/proc_importers/adapters/http.py` (new)
  - `platform/modules/proc_importers/tests/test_export_service.py` (new)
- **Change:**
  1. **`contract.py`.** Add the model
     `TrackingExport(BaseModel): file_name: str; as_of: date; rows: int; content: bytes`.
     Re-export `TrackingExportError`, `EmptyTable`, `TooManyLots`, `CellTooLong` and
     `DateOutOfRange` from `adapters.tracking_export`. Add
     `def export_tracking(actor: str) -> TrackingExport`, which imports the service
     lazily.
  2. **`service.py`, `export_tracking(actor)`:**
     - Take `as_of = get_settings().today()` and `lots = contracts.list_tenders()`.
     - Build the label: `r = j120_milestones(as_of)` from `modules.proc_rules.contract`
       (only its metadata is used), and `label = ComputedLabel(r.rule_id, r.kind, r.status)`.
     - Call `wb = tracking_export.write_tracking(lots, as_of, label)`.
     - Record the audit entry with `_write(audit.AuditEvent(...))`:
       - `dedupe_key=f"proc_importers.tracking_exported:{uuid4().hex}"`
       - `at=datetime.now(timezone.utc)`
       - `actor=actor`, `actor_kind="user"`
       - `module="proc_importers"`, `action="proc_importers.tracking_exported"`
       - `target=f"export:{as_of.isoformat()}"`
       - `sources=[audit.SourceRef(kind="record", ref="proc_contracts.tender_lots")]`
       - `details={"as_of": as_of.isoformat(), "rows": wb.rows, "cleaned_cells": wb.cleaned_cells}`
     - Return `TrackingExport(file_name=f"suivi_ao_rassed_{as_of:%Y-%m-%d}.xlsx", ...)`.
     - Publish no event and log nothing.
  3. **`adapters/http.py`.** Create `router = APIRouter(tags=["exports"])` and
     `@router.get("/exports/tracking")` with
     `def get_tracking_export(user: User = Depends(identity.current_user)) -> Response`.
     It takes no other parameter. It catches `TrackingExportError` and raises
     `HTTPException(409, str(exc))`. It returns the xlsx media type with
     `Content-Disposition: attachment; filename="..."` and `Cache-Control: no-store`.
     Docstring: "AFI's tracking table, built by code. Downloading it sends nothing to
     anyone."
- **Tests** in `test_export_service.py`:
  - `test_export_writes_the_current_lot_values`: monkeypatch `service.contracts.list_tenders`
    to return the synthetic lots with one `evaluation_report` changed. The exported cell
    holds the changed date (R5).
  - **The integration fixture `db_dataset`.** It is shared by the three tests below.
    Every synthetic multi-lot tender already has opening and sent_for_evaluation on all
    its lots (`synthetic.py:78-89`, inherited at import), so the fixture builds its own
    starting state:
    1. `write_synthetic_dataset(tmp_path)` into a fresh folder.
    2. Load `tmp_path/raw/suivi_ao_2026.xlsx` with openpyxl and change two cells, then
       save:
       - clear the sent_for_evaluation cell (`COLS["sent_for_evaluation"]`) on the
         tender row of the two-lot tender n=111, so both of its lots import with no send
         date;
       - set the reference cell of the second lot of the three-lot tender n=104 to
         `"   "`, a whitespace-only reference, which the importer keeps (:122) and
         stores as `""`.
    3. `monkeypatch.setenv("RASSED_DATA_DIR", str(tmp_path))` and
       `monkeypatch.setenv("RASSED_TENDER_SOURCE", "db")`, **before**
       `with configured_database(url):`, which clears the settings cache on entry.
    4. Inside the block, `upgrade(...)`, then `import_afi(from_raw=True)`.
    5. Teardown, in a `finally`: `monkeypatch.undo()`, then `get_settings.cache_clear()`.

    It follows `test_importers.py:25-35` for `temporary_database`, `upgrade` and the
    Postgres-availability skip.
  - `test_recorded_steps_reach_the_export` (`@pytest.mark.integration`, `db_dataset`).
    Steps, each a valid recording path:
    - `record_event(LifecycleEvent(lot_id="111.1", step="sent_for_evaluation", on=d1, recorded_by="test", confirmed=True))`.
      The previous value is None, so no correction is needed.
    - A valid correction of the same step on the same lot:
      `LifecycleEvent(lot_id="111.1", step="sent_for_evaluation", on=d2, recorded_by="test", confirmed=True, correction=True, note="correction de test")`.
    - `export_tracking("test")`.

    Assert:
    - the Q cell of 111.1 (tender row) holds d2;
    - the Q cell of 111.2 holds `NO_DATE`;
    - writing the bytes to a scratch raw folder and running `tracking_xlsx.main` gives
      111.2 `sent_for_evaluation` None (R2, R5).
  - `test_confirmed_step_stays_on_its_lot_after_round_trip` (integration, `db_dataset`).
    This is the ruling's replay test for R3.
    - Record confirmed `signature_date` events with different dates on 104.2 (the
      whitespace-reference lot) and on 104.3.
    - `export_tracking("test")`, and write the bytes over
      `tmp_path/raw/suivi_ao_2026.xlsx`. The plan workbook stays as it is.
    - `import_afi(from_raw=True)`. This runs `replace_all`, which replays the recorded
      events by lot id (`proc_contracts/service.py:64-90`).

    Assert:
    - the import report has `orphan_events == []` and `conflicts == []`;
    - the lot count is unchanged;
    - in `list_tenders()`, 104.2 has its own signature date and no evaluation report,
      while 104.3 has its own signature date and keeps the evaluation report it was
      imported with. That evaluation report is the identity check;
    - the reference of 104.2 is None (R3).
  - `test_j120_follows_a_recorded_opening` (integration, `db_dataset`). Record a
    corrected `opening` on lot 102, with `correction=True` and a note. The J120 cell
    equals `j120_milestones(new_opening).value["j120"]` (R6).
  - `test_export_writes_one_content_free_audit_entry`: one new entry, `details.keys() ==
    {"as_of", "rows", "cleaned_cells"}`, and its JSON holds none of the marker texts
    planted in object, awardee and opinion (R10).
  - `test_audit_failure_returns_no_file`: with `audit.record` patched to raise,
    `export_tracking` raises (R10).
  - `test_export_logs_no_content`: `caplog` at DEBUG on the root logger and
    `"openpyxl"`. No planted marker text or amount appears (R8).
  - `test_errors_carry_no_cell_content` (R8).
  - `test_export_sends_nothing`: `kernel.events.bus.publish` patched to raise, and the
    export succeeds (R9).
  - `test_export_code_imports_no_sender`: an `ast` scan of `adapters/tracking_export.py`,
    `adapters/http.py` and the import block of `service.py` finds no import of
    `modules.inference`, `modules.guards`, `httpx`, `requests`, `smtplib`, `socket`,
    `urllib` or `telegram`, and no name containing `notify` (R9).
- **Done when:** `cd platform && pytest modules/proc_importers -rs && lint-imports` is
  green, and the integration tests pass with Postgres up (CI starts it). Without
  Postgres they skip the way `test_importers.py:27-28` does.

### U4: Route wiring and permission row

- **Module:** `platform/app`
- **Depends on:** U3
- **Files** (exhaustive):
  - `platform/app/api.py`
  - `platform/app/access.py`
  - `platform/app/tests/test_access.py`
  - `platform/app/tests/test_api_tracking_export.py` (new)
- **Change:**
  1. **`api.py`.** Import
     `from modules.proc_importers.adapters.http import router as importers_router`
     (:15-31), and add it to the tuple at :67-70.
  2. **`access.py`.** Add
     `EXPORT_TRACKING: frozenset[Role] = frozenset({"procurement_officer", "director_general"})`
     (:18-35), with the comment "AFI's whole tracking table: confidential, bulk". Add the
     row `("GET", "/exports/tracking"): EXPORT_TRACKING` near :85.
  3. **`test_access.py`.** Add the literal row to `LITERAL_MATRIX` (:193). Append `+ 1`
     to the count at :273, with the comment "tracking export: 1". **Recompute the sum
     from the file at edit time**: it is 91 on this base, so 92 after.
- **Tests** in `test_api_tracking_export.py`, using `signed_in_client` from
  `modules.identity.testing` and the root conftest's synthetic data:
  - `test_allowed_roles_get_the_workbook` (both roles): 200, the xlsx media type,
    `attachment; filename="suivi_ao_rassed_2026-11-27.xlsx"`, `Cache-Control: no-store`.
    The body opens with openpyxl and has sheet `SHEET` (R7).
  - `test_other_roles_are_refused`: every role in `identity.contract.ROLES` outside the
    set gets 403 and the fixed message. For `super_admin`, assert what `test_access.py`'s
    matrix asserts (R7).
  - `test_no_session_is_refused`: 401.
  - `test_refusals_are_409_without_content`: monkeypatch `list_tenders`, as the service
    sees it, to return `[]`, then `MAX_LOTS + 1` lots with a planted object. Both answer
    409 and the planted text is absent (R12).
  - `test_route_takes_no_parameters`: the route's `dependant.query_params` and
    `path_params` are empty (R8).
  - The existing `test_access.py` matrix covers the new row for every role.
- **Done when:** `cd platform && pytest app -rs && lint-imports` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency |
| 2 | U2 | Reads U1's constants and marker; disjoint files |
| 3 | U3 | Calls U2's writer; disjoint files |
| 4 | U4 | Mounts U3's router; disjoint files |

The chain is strictly sequential. No two units share a file.

## Test strategy

- **Three points of truth.** R1-R13 are the spec. Each named test reads behaviour back
  through the real importer (`tracking_xlsx.main`, `TenderLot.from_clean_rows`), HTTP,
  audit entries or log text. R1's field list lives in one test helper that names every
  field, so a new `TenderLot` field fails the round-trip test until someone decides
  whether it is exported.
- **The importer change.** U1 is pinned both ways: the marker stops inheritance, and
  every other value inherits as before.
- **Commands.** Run from `platform/`: `lint-imports`, then
  `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with Postgres up.
- **Skips.** No new test needs AFI's files. The three `integration` tests (the
  `db_dataset` fixture) need Postgres.
- **Platform image.** The tests read nothing outside `platform/`, so they also pass in
  the image.
- **AFI's real sheet.** The real file is not in CI. The existing `afi_data` tests
  (`test_raw_reimport_matches_committed_clean`, `test_our_j_dates_equal_afi_tracking_table`)
  must be run locally by the owner before merge, to confirm U1 changes nothing on the
  real sheet.
- **Manual.** Readability in Excel (right to left, labels, comments, marker text),
  checked on synthetic data.

## Edge cases

All are tested in U1-U4:

- **Shared dates.** A sibling with no shared date while its tender row has one (marker).
  A sibling whose date differs from its tender row's. A sibling equal to its tender row.
- **Rows.** A secondary row whose reference is None, `""` or whitespace only, with a
  non-blank or blank object. A confirmed step replayed after the round trip stays on
  its lot.
- **Empty table** (refused).
- **Lots with few dates.** A lot with no dates, and a lot with only an opening.
- **Date edges.** 31/12 at 23:59 (an input of 23:59:59 is compared to the minute),
  01/01, 29/02/2028, 31/01, 2000-01-01 and 1999-12-31.
- **Unsuccessful lot.** An awardee of None reads back as the marker.
- **Amounts.** 0, a large value, 0.3 against 0.30000000000000004 and
  1.0000000000000002 (exact), None, NaN, inf and -inf.
- **Blank text fields.** Commission and board fields of `""` read back as None. Text
  with a leading tab is formula-safe in the workbook and read back stripped.
- **Text.** Arabic and French text, an RTL mark, length 32,767 and 32,768, characters
  XML forbids, and formula-like text.
- **Capacity.** Exactly 51 lots, and 52.
- **Stale status.** Re-derived at `as_of`, with the opening exactly on `as_of`.

## Project rules

- **Numbers from code.** Every value comes from `list_tenders()` and `proc_rules`. There
  is no model call, and R9's import scan pins that. Computed columns are labelled with
  rule id, kind and status.
- **Humans decide.** Nothing is awarded, approved, signed, notified or paid. The audit
  action ends in `exported`, not a BF18 verb.
- **Data protection.** The file goes only to an authorised role's HTTP response, with
  no-store. No log carries its content, and the audit entry holds counts only.
- **Citations.** No legal statement is made. The legend reports the kind that
  `proc_rules` gives and does not call it legal.
- **Languages.** Labels, markers and the legend are French with Arabic, and the sheet is
  right to left. Identifiers are in English.
- **Module boundaries.** `proc_importers` imports only `proc_contracts.contract`,
  `proc_rules.contract`, `audit.contract` and `identity.contract`. `lint-imports` covers
  this.

## Interaction surface

- **The `tracking_xlsx.py` parser change** (U1): one condition, triggered only by
  `NO_DATE`. It affects every import of a sheet: `service.regenerate_clean`
  (`service.py:21`, which feeds `import-afi --from-raw`), `compare_with_afi_sheet` and
  `afi_mismatch_keys` (:261, :309), `synthetic.py` and `demo.py`. All behave identically
  on any sheet without the marker, as pinned by
  `test_inheritance_is_unchanged_for_any_other_value`.
- **New constants** in `tracking_xlsx.py`. They have no existing consumer.
- **`proc_contracts.list_tenders`.** Read only, and unchanged. It also serves
  `GET /tenders`, insights and proc_or.
- **Shared files other sessions edit:**
  - `platform/app/access.py` (POLICY and role sets);
  - `platform/app/tests/test_access.py` (the literal matrix and count line: recompute
    at merge);
  - `platform/app/api.py` (router imports and tuple).

  This plan does not touch `cli.py`, `pyproject.toml`, `README.md` or
  `web/messages/*.json`.
- **Schema.** None, and no migration.
- **Roles.** The two roles in the set get 200, the other eight business roles get 403,
  and a request with no session gets 401.
- **Events and jobs.** None are emitted or consumed.
- **Screens.** None. A web button would follow the
  `web/app/api/drafts/[id]/document/route.ts` precedent in a follow-up.
- **Audit screen.** `GET /audit/events` lists `proc_importers.tracking_exported`.
  `render_line` never shows `details`.

## Risks and open questions

- No `BLOCKING` question. The header question is resolved by the owner ruling.
- **Separate finding: two definitions of `evaluation_days`.** This was found by the
  audit and is not fixed here.
  - The importer subtracts datetimes: `((er or today) - se).days`
    (`tracking_xlsx.py:174`).
  - `with_derived_fields` subtracts calendar dates (`proc_contracts/service.py:178`).
  - Example: a send at 10:00 and a report 16 calendar days later at midnight give 15 in
    the importer and 16 in the platform, so `dg_authorization_needed` (> 15) flips.
  - The calendar-date count matches how people record dates (no time of day) and the
    internal 15-day target. The importer's datetime count undercounts by one whenever
    the send has a later time of day than the report.
  - Recommendation: a follow-up issue makes the importer count calendar dates. That
    changes clean output for AFI's real file, so it needs its own `afi_data` check.
  - This plan excludes the field from R1 rather than hide the difference.
- **Non-blocking: who may export.** The proposed set is `procurement_officer` and
  `director_general`. Widening it is one line plus its literal row.
- **Non-blocking: AFI's other formula columns.** The letters of "days left" and
  "evaluation days" are unknown, so these columns are not written. Column E carries the
  days left to J120 in AFI's own text form.
- **Non-blocking: re-import of an export.** The download is named
  `suivi_ao_rassed_<date>.xlsx`, and the importer opens `suivi_ao_2026.xlsx`
  (`tracking_xlsx.py:159`), so a person renames the file to re-import it.
- **Risk: AFI's real sheet.** The importer change cannot be tested on AFI's file in CI.
  The marker is a Rassed string that AFI does not use, and the owner runs the
  `afi_data` tests locally before merge.
- **Open blocker issues.** None (#44 is closed).

## Verification

1. **Quality gates.** From `platform/`: `lint-imports`, then
   `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with Postgres up. The owner, with AFI's files
   present: `pytest -m afi_data -rs` passes unchanged.
2. **The real user path.** Start the stack with `docker compose up` on synthetic data.
   - Sign in as a procurement officer. `GET /exports/tracking`, and open the file: an
     Arabic right-to-left sheet, lots from row 8 at AFI's letters, J dates with
     comments, and the legend sheet.
   - Record a `sent_for_evaluation` on the first lot of a multi-lot tender through
     `POST /lots/{lot_id}/events`. Export again: the date appears on that lot, and the
     marker appears on its sibling.
   - Sign in as `technical`: 403.
   - Rename the file to `suivi_ao_2026.xlsx` in a scratch raw folder, import it, and
     compare with `/tenders`.
3. **Regressions after merge.** Look for:
   - a red round-trip, moved-column or inheritance test;
   - an audit entry with other keys;
   - an access-matrix count mismatch.

## Out of scope

- The web download button.
- CSV, PDF and other formats.
- The plan workbook.
- The nine-phase record (#56, #68).
- Filling AFI's uploaded original.
- Changing the importer's row range.
- Fixing the `evaluation_days` difference (separate finding above).
- Making `synthetic.COLUMNS` import `COLS` (it is pinned by a test as a subset).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, read-only, on plan commit 26ea304.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.

**Raised and fixed:**

1. **Blocker (both): re-import invents sibling step dates.** `record_event` updates only
   one lot (`proc_contracts/service.py:236`). The first plan wrote a blank cell for the
   sibling, and the importer's inheritance (`tracking_xlsx.py:140-141`) filled it in.
   The first plan accepted that as a known limit, which was wrong.
   - The fix: the importer gets an exact-text marker `NO_DATE` that stops inheritance
     (U1), and the writer emits it in exactly that case (U2).
   - New rule R2, with tests that the marker works and that every other cell value
     inherits as before (`test_inheritance_is_unchanged_for_any_other_value`).
   - `test_round_trip_after_recorded_steps` and the integration test
     `test_recorded_steps_reach_the_export` reproduce the reported path.
   - The 1900 placeholder was rejected as the marker, because AFI's sheet uses it.
2. **Major (audit): reference-free secondary rows disappear.** New rule R3: a secondary
   row with an empty C writes the object, or `LOT_ROW`, in D, so the importer keeps it.
   `reference_cell` returns None for a None reference instead of writing a lot label the
   importer would turn into a reference. Test: `test_reference_free_lot_rows_are_kept`.
3. **Major (both): R1's all-field equality contradicted existing calculations.**
   - R1 now lists exactly the fields it preserves. It excludes `evaluation_days`,
     `dg_authorization_needed` and `days_left_to_j120`, which are snapshots the importer
     recomputes.
   - It defines status equality against the status current at `as_of`, tested by
     `test_stale_status_is_rederived_at_as_of`.
   - The datetime-versus-calendar-date difference is recorded as a separate finding
     with a follow-up recommendation, not hidden.
4. **Major (red team): the empty-table test bypassed the real import.** An empty export
   is now refused (`EmptyTable`, 409). The real importer rejects a headers-only sheet
   (`tracking_xlsx.py:191`), and that rejection is what stops an empty file from wiping
   the platform. Tests: `test_empty_table_is_refused`,
   `test_refusals_are_409_without_content`.
5. **Major (red team): NaN and infinite amounts were lost.** They are now written as
   text that `parse_amount` reads back identically. Test:
   `test_non_finite_amounts_round_trip`.
6. **Minor (audit): the integration setup read the JSON store.** U3 now sets
   `RASSED_TENDER_SOURCE=db` before `configured_database`, and restores `json` and clears
   the settings cache in a `finally`.
7. **Also tightened while reworking:**
   - dates before 2000 are refused (`DateOutOfRange`) rather than silently dropped by
     the importer;
   - datetimes keep seconds (withdrawn in round 2: the importer keeps minutes only);
   - the old U1 is split into U1 (importer change) and U2 (writer), so the parser change
     is reviewed on its own.

**Raised and resolved by ruling:** the header finding (major in the audit, blocker in the
red team). The owner ruled that Rassed's French and Arabic labels go in one constant at
AFI's letters, to be replaced by AFI's texts when supplied.
`test_headers_cover_exactly_the_importer_columns` pins that the constant covers exactly
the importer's columns.

**Rejected:** none.

**Could not be checked by either run:** AFI's real header texts, Excel rendering, and the
behaviour of the unbuilt code. The `afi_data` local run before merge covers the first for
the parser change.

### Round 2 (final), Codex `gpt-6.1-sol` at effort `max`, read-only, on plan commit 9d6d377

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT (one blocker).
- **Confirmed by both:**
  - the exact-marker inheritance tests adequately cover the narrow importer change;
  - equivalence on AFI's real sheet still needs the owner's `afi_data` run;
  - waves and file lists are consistent.
- **Owner ruling** (a comment on the issue): "order the fix and build; no further audit
  round", with five points. Each is applied below.

**Raised and fixed under the ruling:**

1. **Blocker (red team): a whitespace-only reference lost the row and misplaced a
   confirmed step.** The importer keeps a row whose reference cell is `"   "` (:122) and
   stores `""` (`base_ref`, :76-80). The round-1 writer handled only None, so C and D
   were both empty, the row was dropped on re-import, the later ids shifted, and the
   event replay (`proc_contracts/service.py:64-90`) put a confirmed signature on another
   lot.
   - Ruling point 1 applied: a blank reference (None, `""`, whitespace) is treated
     exactly like a missing one, so D carries the identifier (R3, U2 `reference_cell`
     and the secondary-row D rule).
   - Every other identifying value was checked: n is an int, the lot label comes from
     `\S+`, and n keeps a tender row. None can be blank but not None.
   - New integration test `test_confirmed_step_stays_on_its_lot_after_round_trip`
     replays confirmed signatures through the real re-import and checks lot identity.
     `test_reference_free_lot_rows_are_kept` is extended to `""` and `"   "`.
2. **Major (both): finite amounts lost precision.** openpyxl writes 16 significant
   digits, so `0.30000000000000004` became `0.3`. Ruling point 2 applied as new rule
   R13: a number cell only when openpyxl's own serialisation reads back exactly,
   otherwise the exact text `repr(x)`. Test: `test_amounts_round_trip_exactly`.
3. **Major (both): the integration fixture could not produce the no-date case.**
   Synthetic siblings all inherit the shared dates, and events without
   `correction=True` are rejected (`service.py:148`). Ruling point 4 applied:
   - the `db_dataset` fixture clears the send date of a two-lot tender before import;
   - the test records the first date (no correction needed), then a valid correction
     with a note;
   - the sibling has no date, the export writes `NO_DATE`, and the re-import gives
     None.
4. **Major/minor (both): seconds could not survive**, because `iso()` keeps minutes
   (:65). Ruling point 3 applied: R1 promises date-times to the minute, the writer
   truncates to the minute, and the boundary case is 23:59.
5. **Minor (audit): leading whitespace is stripped by the importer** (:125,
   :147-151). Ruling point 5 applied:
   - R1 compares stored text after the importer's own stripping, and whitespace the
     importer strips is not promised;
   - R11's formula-safety assertions stay on the workbook, which is unchanged;
   - `""` in commission and board fields reads back as None, as stated in R1.

**Rejected:** none.

**Unit and wave changes:** no file list changed. U2 and U3 gain the tests named above.
The waves are unchanged: U1, then U2, then U3, then U4.
