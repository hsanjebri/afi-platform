# Rassed: Excel export in AFI's tracking format

- **Issue:** #64
- **Status:** Draft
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
- `tracking_xlsx.py:117-154` (`_parse_rows`): each cell is read as
  `ws[f"{COLS[key]}{i}"]` (:121). No header text is read for the data columns. A row is
  skipped when n, reference and object are all empty (:122-123). A row with n set starts
  a tender, and the rows below it with n blank are its lots. Those lot rows inherit
  object, nature and contract_days from the tender row (:124-126), and inherit any blank
  date among `SHARED_DATES` (:34, :138-142).
- `tracking_xlsx.py:37-50` (`parse_date`): `datetime` cells are kept unless the year is
  before 2000. Strings are read as `%d/%m/%Y %H:%M` or `%d/%m/%Y`. Everything else
  becomes None.
- `tracking_xlsx.py:53-62` (`parse_amount`): None for `UNSUCCESSFUL` (:32) or empty, else
  a float.
- `tracking_xlsx.py:69-80`: `lot_of` takes the label after `القسط`, and `base_ref` takes
  `\d{2}/\d{4}` from the reference or, failing that, the whole stripped text. The platform
  stores only these two results, not the original cell text.
- `tracking_xlsx.py:143-151`: commission and board numbers and opinions become
  `str(v).strip()`, the awardee is stripped, and nature is mapped through `NATURE` (:31).
- `tracking_xlsx.py:157-186` (`main`): opens `raw_dir/"suivi_ao_2026.xlsx"` with
  `data_only=True` (:159). It recomputes J60, J90, J120 and J120-45 through
  `proc_rules.contract.j120_milestones` (:165-172), and computes evaluation_days,
  dg_authorization_needed, status (`status_of`, :94-109), days_left_to_j120 and
  board_after_j120 as of `today`. It then writes `tenders_2026.json/.csv`. With zero rows
  it fails at :191 (`ser[0]`).
- `tracking_xlsx.py:197-245`: `_normalise_header`, `_J_PATTERNS` (:207-212),
  `header_key` and `find_afi_j_columns` find AFI's J columns by header text in rows 1-7.
  The importer's main path never reads them. Column E repeats the J120 header above
  formula text and is set aside by `_is_text_column` (:221-226).
- `modules/proc_importers/synthetic.py:34-45`: a second map, `COLUMNS`, with 16 of the 20
  keys (commission_number, board_number, board_opinion and registration_date are
  missing). The J columns are `J_COLUMNS = {"W": ("J60", 61), "X": ("J90", 91), "Y":
  (J120_HEADER, 121), "Z": ("J120 (-45j)", 76)}`, the text column is
  `J_TEXT_COLUMN = "E"`, and the J120 header is the constant `J120_HEADER` at :42.
  Nothing ties these to `COLS`.
- `modules/proc_importers/service.py:31-60` (`run_import`): `today` is
  `datetime.combine(get_settings().today(), ...)` (:33). Import runs xlsx, then clean
  JSON, then `TenderLot.from_clean_rows`, then `contracts.replace_all`. It publishes an
  event and writes an audit entry through `_write` (:77-87).
- `modules/proc_importers/contract.py`: `SCHEMA = None`, `import_afi`,
  `write_synthetic_dataset` and `write_demo_dataset` (lazy imports of the service).

**The platform's current state**

- `modules/proc_contracts/contract.py:28-70`: `TenderLot` holds `id` ("11" or "11.2"),
  `n: int`, lot_index, lot, row, reference, object, kind, nature, contract_days, every
  step date as `datetime`, the J dates, and evaluation_days, days_left_to_j120,
  board_after_j120, status, and location fields.
- `contract.py:72-86` (`from_clean_rows`): ids are positional. Each id is n, plus `.k`
  for the k-th row of a tender that has more than one row.
- `list_tenders()` (`contract.py:113`) returns every lot in one call. Recorded step dates
  are already in the lot row: `record_event` updates the lot and inserts the event in
  one transaction, and `_step_update` recomputes the J dates when the opening changes.
  (Explorer evidence: `proc_contracts/service.py` around `record_event`, and
  `adapters/sql.py:184` `apply_event`.)
- `modules/proc_contracts/service.py:106-122` (`derive_status`): the same rules as
  `status_of`. `unsuccessful` is kept and never derived from dates.
- `modules/proc_rules/contract.py` `j120_milestones(opening)` returns a `RuleResult`
  with `rule_id="offer_validity_j120"`, `kind`, `status` and a value dict with j60, j90,
  j120 and j120_minus_45.

**Access, audit and logging**

- `app/access.py:44` `POLICY`, keyed by `(method, template)`. A route missing from it is
  denied (`enforce_access`, :134). A wrong role gets
  `403 {"detail": "Accès refusé pour votre rôle."}` and no session gets 401.
  `READ_TENDERS` and the other named sets are at :18-35. The drafts download row is at
  :85.
- `app/tests/test_access.py:193` `LITERAL_MATRIX`, and the count at :273, which sums to
  91 today. `SAMPLE_PARAMS` is at :55.
- `app/api.py:67-71`: the router tuple, each included with `Depends(enforce_access)`.
  The imports are at :15-31.
- `modules/proc_drafts/adapters/http.py:89-99`: the download precedent. It returns
  `Response(data, media_type=DOCX, headers={"Content-Disposition": ...})`, and the
  docstring says "Downloading it sends nothing to anyone".
- `modules/audit/contract.py`: `record(AuditEvent)`. `check_event` rejects
  `FORBIDDEN_DETAIL_KEYS` (awardee, note, name, ...) in `details`. The pattern to copy is
  `proc_importers/service.py:44-55`.
- Logging: there is no request or response logging middleware in `app/` or `kernel/`.
  Uvicorn's default access log records method, path and query string, never bodies.
- `modules/identity/contract.py:41` `User(id, display_name, email, roles)`, and `:178`
  `current_user(request)`.
- `kernel/config.py:215` `Settings.today()` returns `as_of or date.today()`. Tests set
  `AS_OF=2026-11-27`, `RASSED_TENDER_SOURCE=json` and a synthetic data folder
  (`platform/conftest.py`).

**What does not exist**

- No export, writer or download of the tracking table anywhere. There is no
  `StreamingResponse`, no xlsx media type, and no xlsx writer that returns bytes. The
  only xlsx writers are `synthetic.py` and the test builders.
- `proc_importers` has no HTTP adapter (`adapters/http.py` is absent), so no router to
  mount.
- No header text for the 20 `COLS` columns exists in code. Only the four J headers
  (`synthetic.py:42-45`, `tracking_xlsx.py:206`) are known. AFI's other formula columns
  ("days left", "evaluation days") have no known letter.
- No formula-injection sanitiser anywhere.
- No round-trip test, and no test tying `synthetic.COLUMNS` to `COLS`.
- No audit action for an export, and no export-specific role set.
- No `NotImplementedError` stubs in the modules involved. Everything above is built
  code.

## Approach

Put the export in **`proc_importers`**, the module that owns AFI's layout. Write the
workbook with **openpyxl** (already a dependency, `pyproject.toml:22`), reading every
position from the importer's own constants. Read the data from
`proc_contracts.contract.list_tenders()`, which already holds recorded step dates. Serve
it on **`GET /exports/tracking`** behind a new `POLICY` row, and write one content-free
audit entry per export.

The layout:

- **Sheet and rows.** Sheet `tracking_xlsx.SHEET`, header row 7, data from
  `FIRST_ROW`.
- **Data columns.** Each of the 20 data columns is at `COLS[key]`. The header label
  comes from a new `HEADERS` dict whose keys must equal `COLS`'s keys.
- **J columns.** The J columns sit at new constants `J_COLS` in `tracking_xlsx.py`,
  taken from the letters and header texts `synthetic.py` already uses. Their headers keep
  AFI's exact texts, so `find_afi_j_columns` still finds them.
- **Column E.** Column E gets the J120 header and the text `"dd/mm/yyyy / N j"`, the
  same as AFI's formula output.
- **Lot rows.** The first row of a tender carries n, object, nature and contract_days.
  The lot rows below it leave B, D, F and G blank, which is AFI's convention.
- **Reference cell.** Column C is rebuilt so that `base_ref` and `lot_of` give back the
  stored `reference` and `lot`.
- **Sheet direction.** The sheet is right to left.
- **Legend sheet.** A second sheet, `Rassed`, holds the export date, the row count, the
  confidentiality label and, for each computed column, the rule id, kind and status
  taken from `proc_rules`.

Rejected alternatives:

- **Filling AFI's own uploaded workbook as a template.** It needs an upload route, it
  means handling AFI's formatting and formulas, and it lets real files flow through the
  platform. The importer reads by letter only, so a fresh workbook at the same letters
  round-trips just as well.
- **A CLI command.** The CLI has no role check (`app/cli.py`), so it would bypass the
  permission table that the ruling requires.

### Rules (each with the test that fails if it breaks)

- **R1, round trip.** For every lot the importer can produce, importing the exported
  workbook gives back the same lot. "The same" means equal on every `TenderLot` field
  except `row`, `commission_file_complete` (no AFI column) and the four location fields
  (not in AFI's sheet), with `today` equal to the export's `as_of`. Dates are compared to
  the minute. Tests: `test_tracking_export.py::test_round_trip_of_the_synthetic_portfolio`,
  `::test_round_trip_of_boundary_lots`.
- **R2, single source of truth.** The writer holds no column letter, sheet name or row
  number of its own. It reads `COLS`, `J_COLS`, `J_TEXT_COL`, `SHEET`, `HEADER_ROW`,
  `FIRST_ROW` and `LAST_ROW` from `tracking_xlsx` at call time. Tests:
  `test_tracking_layout.py::test_writer_follows_a_moved_column`,
  `::test_every_importer_column_is_written_at_its_letter`,
  `::test_headers_cover_exactly_the_importer_columns`,
  `::test_synthetic_writer_agrees_with_the_importer_map`.
- **R3, current state.** The export writes the values `list_tenders()` returns at
  request time. Those values include step dates people recorded after the last import,
  not the imported values. Tests:
  `test_export_service.py::test_export_writes_the_current_lot_values`, and
  `::test_recorded_steps_reach_the_export` (marked `integration`, Postgres).
- **R4, computed values from code.** J60, J90, J120 and J120-45 are written as cell
  values equal to the lot's stored `j*` fields, which come from
  `proc_rules.j120_milestones`. No cell in the workbook is a formula. Every computed
  column carries a comment saying it was computed by Rassed, with the rule id, and the
  legend sheet lists rule id, kind and status. Tests:
  `test_tracking_export.py::test_computed_columns_are_values_and_labelled`,
  `test_export_service.py::test_j120_follows_a_recorded_opening` (integration).
- **R5, authorised roles only.** Only `procurement_officer` and `director_general` get
  the file. Every other role gets 403, and a request with no session gets 401. Tests:
  `test_api_tracking_export.py::test_allowed_roles_get_the_workbook`,
  `::test_other_roles_are_refused`, `::test_no_session_is_refused`, plus the literal
  matrix in `test_access.py`.
- **R6, never logged.** No log record emitted while exporting carries any cell content.
  The route takes no query parameters, so the access log carries only method and path.
  Error messages hold only fixed text, a lot id, a field name and counts. Tests:
  `test_export_service.py::test_export_logs_no_content`,
  `::test_errors_carry_no_cell_content`,
  `test_api_tracking_export.py::test_route_takes_no_parameters`.
- **R7, never sent.** Exporting publishes no event and calls no model, notifier or
  network library. The bytes go only into the HTTP response, with
  `Cache-Control: no-store`. Tests: `test_export_service.py::test_export_sends_nothing`
  (a patched `bus.publish` raises), and `::test_export_code_imports_no_sender` (it scans
  the imports of `tracking_export.py`, `adapters/http.py` and `service.py`).
- **R8, audited without content.** Each export writes exactly one audit entry: action
  `proc_importers.tracking_exported`, `actor` = the user's account id,
  `actor_kind="user"`, and `details` with exactly `as_of`, `rows` and `cleaned_cells`.
  If the audit write fails, no file is returned. The workbook's document properties name
  no person (`creator="Rassed"`, `lastModifiedBy` empty). Tests:
  `test_export_service.py::test_export_writes_one_content_free_audit_entry`,
  `::test_audit_failure_returns_no_file`,
  `test_tracking_export.py::test_workbook_properties_name_no_person`.
- **R9, no formula injection.** Every text cell is written with `data_type = "s"`. A
  text starting with `=`, `+`, `-`, `@`, tab or carriage return also gets
  `quotePrefix = True`. The stored string is unchanged, so it round-trips, and the
  sheet XML contains no `<f>` element. Test:
  `test_tracking_export.py::test_formula_like_text_is_never_a_formula`.
- **R10, limits.** More lots than the sheet holds (`LAST_ROW - FIRST_ROW + 1` = 51)
  raises `TooManyLots`, and the route answers 409. A text over 32,767 characters, Excel's
  cell limit, raises `CellTooLong(lot_id, field)`, also 409. Characters XML forbids
  (openpyxl `ILLEGAL_CHARACTERS_RE`) are removed and counted in `cleaned_cells`, and R1
  does not hold for those cells. Tests:
  `test_tracking_export.py::test_capacity_boundary`,
  `::test_text_length_boundary`, `::test_illegal_characters_are_removed_and_counted`,
  `test_api_tracking_export.py::test_too_many_lots_is_409_without_content`.

Known limit of R1, kept and tested rather than hidden: a lot row whose shared date
(`SHARED_DATES`) is blank while its tender row has one comes back with the inherited
date, because the importer fills it in (`tracking_xlsx.py:140-141`). The importer itself
never produces such a lot. `test_round_trip_of_boundary_lots` asserts this inheritance by
name, so a future change is visible.

## Work units

### U1: Layout constants and the pure workbook writer

- **Module:** `platform/modules/proc_importers`
- **Depends on:** none
- **Files** (exhaustive):
  - `platform/modules/proc_importers/adapters/tracking_xlsx.py` (constants only)
  - `platform/modules/proc_importers/adapters/tracking_export.py` (new)
  - `platform/modules/proc_importers/tests/test_tracking_export.py` (new)
  - `platform/modules/proc_importers/tests/test_tracking_layout.py` (new)
- **Change:**
  1. **Constants in `tracking_xlsx.py`.** Add these next to `COLS`, and change no
     parsing behaviour:
     - `HEADER_ROW = 7`.
     - `J_COLS: dict[str, tuple[str, str]]`, mapping `j60`, `j90`, `j120` and
       `j120_minus_45` to `(letter, header)`. Take the letters and texts from
       `synthetic.py:42-45` (`W`, `X`, `Y`, `Z`; `"J60"`, `"J90"`, the exact
       `J120_HEADER` string with its trailing space and typographic apostrophe,
       `"J120 (-45j)"`).
     - `J_TEXT_COL = "E"`.
     - `HEADERS: dict[str, str]`, with one short bilingual label per `COLS` key, in the
       form `"<French> / <Arabic>"` (for example `"Date d'ouverture / تاريخ فتح العروض"`).
       These are Rassed's labels, not AFI's (see open questions).
     - `MAX_LOTS = LAST_ROW - FIRST_ROW + 1`.
     - `NATURE_RAW = {v: k for k, v in NATURE.items()}`.

     `synthetic.py` is not edited. U1's layout test pins its agreement instead.
  2. **The writer, in new `tracking_export.py`.** Define:
     - The errors: `class TrackingExportError(ValueError)`;
       `class TooManyLots(TrackingExportError)` with `count` and `capacity`;
       `class CellTooLong(TrackingExportError)` with `lot_id` and `field`. Messages are
       fixed French text plus those values only.
     - `@dataclass(frozen=True) class ComputedLabel: rule_id: str; kind: str; status: str`.
     - `@dataclass(frozen=True) class Workbook: content: bytes; rows: int; cleaned_cells: int`.
     - `def reference_cell(reference: str | None, lot: str | None) -> str | None`.
       Return `reference` unchanged when `lot` is None or `lot_of(reference) == lot`.
       Otherwise return `f"{reference} - القسط {lot}"`. When `reference` is None and
       `lot` is set, return `f"القسط {lot}"`.
     - `def write_tracking(lots: Sequence[TenderLot], as_of: date, label: ComputedLabel) -> Workbook`.
       Import `TenderLot` from `modules.proc_contracts.contract`. Read every position
       through the module object (`tracking_xlsx.COLS[...]`, not
       `from ... import COLS`), so R2's monkeypatch test can move a column.
  3. **`write_tracking` behaviour:**
     - **Capacity.** Raise `TooManyLots` when `len(lots) > tracking_xlsx.MAX_LOTS`.
     - **Order.** Group lots by `n`. Order the groups by the smallest `row` in the group
       (None last), then by `n`. Within a group, order by `lot_index`, with None first.
     - **Tender row.** The first row of a group writes `n` (B), object (D), nature
       (F, through `NATURE_RAW`, else the stored value), contract_days (G) and every
       date. Lot rows leave B, D, F and G empty. They write each `SHARED_DATES` date only
       when it is not None and differs from the group's first row. They write every
       other date always.
     - **C, AA, AE, AC, AG.** Column C takes `reference_cell(...)`. The commission and
       board numbers and opinions are written as text.
     - **Awardee (AD).** Write the awardee. When `status == "unsuccessful"` and the
       awardee is empty, write `tracking_xlsx.UNSUCCESSFUL` instead.
     - **Amount (AJ).** Write `amount_tnd` as a number, or leave it empty when None.
     - **Dates.** Write each date as a `datetime` cell with number format `dd/mm/yyyy`,
       or `dd/mm/yyyy hh:mm` when the time is not midnight. None is written as an empty
       cell.
     - **J columns.** Write `j60`, `j90`, `j120` and `j120_minus_45` at `J_COLS` letters
       as date cells, on every row that has them. Write column E as
       `f"{j120:%d/%m/%Y} / {(j120.date() - as_of).days} j"`, and leave it empty when
       j120 is None or the status is signed or unsuccessful.
     - **Header row.** Row `HEADER_ROW` gets `HEADERS[k]` at each `COLS[k]` and the J
       headers at `J_COLS`. It gets the J120 header at E only when at least one E cell is
       filled, so that `find_afi_j_columns` stays unambiguous on a table with no J120.
       Each J header and the E header carry an openpyxl `Comment` (author `"Rassed"`):
       "Valeur calculée par Rassed (règle {rule_id}, {kind}, {status}) : une valeur, pas
       une formule."
     - **Banner and sheet view.** A1 holds "Rassed : suivi des appels d'offres au
       {as_of:%d/%m/%Y} (CONFIDENTIEL)". It must not match `_J_PATTERNS`. Set
       `ws.sheet_view.rightToLeft = True`.
     - **Legend sheet `Rassed`.** It holds the as_of, the row count, "Confidentiel :
       ne pas transmettre hors de l'AFI", and one line per computed column (J60, J90,
       J120, J120-45, E) with `label.rule_id`, `label.kind` and `label.status`. It holds
       no lot data.
     - **Text cells.** One helper writes every text cell. It removes `ILLEGAL_CHARACTERS_RE`
       matches and counts each changed cell. It raises `CellTooLong` when the result is
       over 32,767 characters. It sets `cell.value`, then `cell.data_type = "s"`, and sets
       `cell.quotePrefix = True` when the text starts with one of `= + - @ \t \r`.
     - **Properties and output.** Set `wb.properties.creator = "Rassed"` and
       `lastModifiedBy = None`. Save to a `BytesIO` and return the bytes. Nothing is
       logged.
  4. **Round-trip helper, test-local** (in `test_tracking_export.py`). Write the bytes
     to `tmp/raw/suivi_ao_2026.xlsx` and call
     `tracking_xlsx.main(raw, clean, today=datetime.combine(as_of, time()))`. Read
     `tenders_2026.json` back through `TenderLot.from_clean_rows`, then compare by id.
     The empty table cannot go through `main`, which fails at :191 with zero rows, so
     test it through `_parse_rows`.
- **Tests** (all fail before, since nothing exists):
  - **`test_tracking_export.py`:**
    - `test_round_trip_of_the_synthetic_portfolio`: run `write_synthetic_dataset` into
      tmp, import its raw workbook through `main`, export, re-import, and check that
      every compared field is equal (R1).
    - `test_round_trip_of_boundary_lots`: hand-built lots covering
      - every status;
      - a tender with three lots;
      - a lot with no dates at all;
      - a lot with only an opening;
      - an unsuccessful lot with no awardee (it comes back unsuccessful);
      - dates on 31/12 at 23:59, 01/01, 29/02/2028 and 31/01, and an opening with a time
        of day;
      - a non-pattern reference that contains its lot label;
      - an amount of 0 and a large amount;
      - the documented shared-date inheritance case.
    - `test_reference_cell_inverts_the_importer` (parametrized, against `base_ref` and
      `lot_of`).
    - `test_arabic_and_french_text_round_trip` (Arabic object, French opinion with
      accents and typographic apostrophes, mixed scripts, an RTL mark).
    - `test_formula_like_text_is_never_a_formula`: values `"=1+1"`, `"+216"`, `"-5"`,
      `"@SUM(A1)"`, `"=HYPERLINK(\"x\")"` and `"\t=1"` in object, awardee and
      opinion. Reloaded with `data_only=False`, every cell has `data_type != "f"`, every
      value is identical, and no `xl/worksheets/*.xml` in the zip contains `<f>`. They
      round-trip (R9).
    - `test_text_length_boundary` (32,767 round-trips, 32,768 raises `CellTooLong`).
    - `test_capacity_boundary` (`MAX_LOTS` lots pass, `MAX_LOTS + 1` raises
      `TooManyLots`).
    - `test_illegal_characters_are_removed_and_counted`.
    - `test_computed_columns_are_values_and_labelled` (J cells equal the lot's `j*`, E
      text, header comments, legend lines, no formula anywhere).
    - `test_empty_table_has_headers_and_no_lot` (`_parse_rows` returns `[]`).
    - `test_workbook_properties_name_no_person`.
  - **`test_tracking_layout.py`:**
    - `test_every_importer_column_is_written_at_its_letter` (one lot with a distinct
      value per `COLS` key, each read back at `f"{COLS[k]}{FIRST_ROW}"`).
    - `test_writer_follows_a_moved_column` (monkeypatch `tracking_xlsx.COLS` so that
      object sits at `H`; the export writes the object at `H8` and nothing at `D8`).
    - `test_sheet_name_and_rows_come_from_the_importer`.
    - `test_headers_cover_exactly_the_importer_columns` (`HEADERS.keys() == COLS.keys()`).
    - `test_find_afi_j_columns_reads_the_export` (returns the `J_COLS` letters, both on
      the synthetic portfolio and on a table with no opening).
    - `test_synthetic_writer_agrees_with_the_importer_map` (`synthetic.COLUMNS` is a
      subset of `COLS` with the same letters, and `synthetic.J_COLUMNS` letters and
      headers equal `J_COLS`).
- **Done when:** `cd platform && pytest modules/proc_importers -rs && lint-imports` is
  green, and the existing `test_tracking_rules.py`, `test_synthetic.py` and
  `test_demo.py` are unchanged and green.

### U2: Export service, contract and HTTP adapter

- **Module:** `platform/modules/proc_importers`
- **Depends on:** U1 (imports `write_tracking`, the errors and `ComputedLabel`)
- **Files** (exhaustive):
  - `platform/modules/proc_importers/contract.py`
  - `platform/modules/proc_importers/service.py`
  - `platform/modules/proc_importers/adapters/http.py` (new)
  - `platform/modules/proc_importers/tests/test_export_service.py` (new)
- **Change:**
  1. **`contract.py`.** Add the model
     `class TrackingExport(BaseModel): file_name: str; as_of: date; rows: int; content: bytes`.
     Re-export the errors with
     `from modules.proc_importers.adapters.tracking_export import TrackingExportError, TooManyLots, CellTooLong`.
     Add `def export_tracking(actor: str) -> TrackingExport`, which imports the service
     lazily like `import_afi`. Docstring: "AFI's tracking sheet filled from the current
     state; confidential; nothing is sent or logged."
  2. **`service.py`, `export_tracking(actor)`:**
     - Take `as_of = get_settings().today()` and read `lots = contracts.list_tenders()`.
     - Build the label: `r = j120_milestones(as_of)` from `modules.proc_rules.contract`,
       and `label = ComputedLabel(r.rule_id, r.kind, r.status)`. This reads the rule's
       metadata only.
     - Call `wb = tracking_export.write_tracking(lots, as_of, label)`.
     - Record the audit entry through the existing `_write`:
       - `dedupe_key=f"proc_importers.tracking_exported:{uuid4().hex}"`
       - `at=datetime.now(timezone.utc)`
       - `actor=actor`, `actor_kind="user"`
       - `module="proc_importers"`, `action="proc_importers.tracking_exported"`
       - `target=f"export:{as_of.isoformat()}"`
       - `sources=[audit.SourceRef(kind="record", ref="proc_contracts.tender_lots")]`
       - `details={"as_of": as_of.isoformat(), "rows": wb.rows, "cleaned_cells": wb.cleaned_cells}`
     - Return `TrackingExport(file_name=f"suivi_ao_rassed_{as_of:%Y-%m-%d}.xlsx", ...)`.
     - Publish no event and log nothing. If `_write` raises, nothing is returned.
  3. **`adapters/http.py`.** Create
     `router = APIRouter(tags=["exports"])` with
     `@router.get("/exports/tracking")`. The handler is
     `def get_tracking_export(user: User = Depends(identity.current_user)) -> Response`
     and takes no other parameter. It calls `contract.export_tracking(actor=user.id)`.
     `TooManyLots` and `CellTooLong` become `HTTPException(409, str(exc))`. Return
     `Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{file_name}"', "Cache-Control": "no-store"})`.
     Docstring: "AFI's tracking table, built by code. Downloading it sends nothing to
     anyone."
- **Tests** in `test_export_service.py`:
  - `test_export_writes_the_current_lot_values`: monkeypatch `list_tenders`, as seen
    from `service.py`, to return the synthetic lots with one `evaluation_report` changed
    (as a recorded step leaves it). The exported cell at `COLS["evaluation_report"]` holds
    the changed date (R3).
  - `test_recorded_steps_reach_the_export` (`@pytest.mark.integration`, using
    `kernel.testing.temporary_database` as in `test_importers.py:25-31`):
    - import the synthetic set;
    - record a `sent_for_evaluation` date and, on another lot, an `opening` date, through
      the proc_contracts contract function that `POST /lots/{lot_id}/events` calls
      (`proc_contracts/adapters/http.py:121`);
    - export;
    - the exported cells hold the recorded dates, not the file's (R3).
  - `test_j120_follows_a_recorded_opening` (integration, same setup): the J120 cell
    equals `j120_milestones(opening).value["j120"]` (R4).
  - `test_export_writes_one_content_free_audit_entry`: uses the memory audit store, as
    the root conftest sets. There is one new entry. `details.keys() == {"as_of", "rows",
    "cleaned_cells"}`, and its JSON holds none of the marker texts placed in an object,
    awardee and opinion (R8).
  - `test_audit_failure_returns_no_file`: with `audit.record` patched to raise,
    `export_tracking` raises `AuditWriteFailed` (R8).
  - `test_export_logs_no_content`: `caplog.set_level(DEBUG)` on the root logger and
    `"openpyxl"`. With marker texts and an amount in the lots, no marker appears in
    `caplog.text` (R6).
  - `test_errors_carry_no_cell_content`: the messages of `CellTooLong` and `TooManyLots`
    hold no lot text (R6).
  - `test_export_sends_nothing`: patch `kernel.events.bus.publish` to raise; the export
    still succeeds (R7).
  - `test_export_code_imports_no_sender`: an `ast` scan of `adapters/tracking_export.py`,
    `adapters/http.py` and `service.py` finds no import of `modules.inference`,
    `modules.guards`, `httpx`, `requests`, `smtplib`, `socket`, `urllib` or `telegram`,
    and no name containing `notify` (R7).
- **Done when:** `cd platform && pytest modules/proc_importers -rs && lint-imports` is
  green. The integration tests run in CI, where Postgres is up.

### U3: Route wiring and permission row

- **Module:** `platform/app`
- **Depends on:** U2 (mounts its router and calls its contract)
- **Files** (exhaustive):
  - `platform/app/api.py`
  - `platform/app/access.py`
  - `platform/app/tests/test_access.py`
  - `platform/app/tests/test_api_tracking_export.py` (new)
- **Change:**
  1. **`api.py`.** Add
     `from modules.proc_importers.adapters.http import router as importers_router`
     beside the other router imports (:15-31), and add `importers_router` to the tuple
     at :67-70.
  2. **`access.py`.** Add
     `EXPORT_TRACKING: frozenset[Role] = frozenset({"procurement_officer", "director_general"})`
     beside the other named sets (:18-35), with the comment "AFI's whole tracking table:
     confidential, bulk". Add the POLICY row `("GET", "/exports/tracking"): EXPORT_TRACKING`
     near the drafts download row (:85).
  3. **`test_access.py`.** Add the literal row
     `("GET", "/exports/tracking"): frozenset({"procurement_officer", "director_general"})`
     to `LITERAL_MATRIX` (:193). Append `+ 1` to the count at :273, with a comment
     ("tracking export: 1"). **Recompute the sum from the file at edit time**, because
     other branches change it. It is 91 on this base, so 92 after this change. Add the
     route to a module route list at :14-53 only if a test there requires every route to
     be listed.
  4. **`test_api_tracking_export.py`.** Use `signed_in_client(app, monkeypatch, roles)`
     from `modules.identity.testing` and the synthetic data the root conftest provides.
- **Tests** (new file):
  - `test_allowed_roles_get_the_workbook` (parametrized over the two roles): 200, the
    xlsx media type, `attachment; filename="suivi_ao_rassed_2026-11-27.xlsx"`,
    `Cache-Control: no-store`. The body opens with openpyxl and has the sheet
    `tracking_xlsx.SHEET` with the synthetic lot count (R5).
  - `test_other_roles_are_refused` (parametrized over every role in
    `identity.contract.ROLES` not in the set): 403 with `"Accès refusé pour votre rôle."`
    and no xlsx body. If `super_admin` is granted by the guard's own rule, assert
    whatever `test_access.py`'s matrix asserts for it, without changing the guard (R5).
  - `test_no_session_is_refused`: 401.
  - `test_too_many_lots_is_409_without_content`: monkeypatch `list_tenders` as the
    service sees it to return `MAX_LOTS + 1` lots with a marker object. The response is
    409, and the marker is not in the body.
  - `test_route_takes_no_parameters`: the route's `dependant.query_params` and
    `path_params` are empty (R6).
  - `test_access.py` (existing, updated): the literal matrix and count cover the new row.
    The role matrix runs it for every role.
- **Done when:** `cd platform && pytest app -rs && lint-imports` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency |
| 2 | U2 | Imports U1's writer and errors; files disjoint from U1 |
| 3 | U3 | Mounts U2's router; files disjoint from U1 and U2 |

The chain is strictly sequential. Each unit is small, and splitting further would put
two units on the same file.

## Test strategy

- **Three points of truth.** The rules R1-R10 above are the spec. Each has a named test
  written against behaviour: cells read back through the importer, HTTP status codes,
  audit entries and log text, never internals. The round trip (R1) uses the real
  importer path (`tracking_xlsx.main` and `TenderLot.from_clean_rows`) unchanged, so a
  writer that drifted from the reader fails it. The moved-column test (R2) proves the
  writer reads the map rather than duplicating it.
- **Commands.** Run from `platform/`: `lint-imports`;
  `pytest modules/proc_importers app -rs`; then the full `pytest -rs` with
  `AFI_TESTS_FORBID_SKIPS=1`.
- **Skips.** No new test needs AFI's files, so no new `afi_data` marker is needed. The
  two `integration` tests need Postgres, which CI starts. Locally they need
  `docker compose up -d postgres`, provided by the dispatching session.
- **Platform image.** The tests read nothing outside `platform/` (the synthetic data is
  generated by `platform/conftest.py`), so they pass inside the image too.
- **Not covered automatically.** Whether a person at AFI opening the file in Excel finds
  it readable (right-to-left view, header labels, comments). That is a manual check on
  synthetic data before the demo.

## Edge cases

The edge cases, each tested in U1 or U2:

- **Empty table.** Headers only. `find_afi_j_columns` does not fail. No lot comes back.
- **Lots with few dates.** A lot with no date at all, and a lot with only an opening.
- **Multi-lot tenders.** A tender with several lots, including one whose lot row has a
  date that differs from the tender row.
- **Shared dates.** A lot row with a blank shared date is the documented inheritance,
  asserted by name.
- **Date edges.** 31/12 at 23:59, 01/01, 29/02/2028, 31/01, and a time of day on the
  opening.
- **Unsuccessful lot.** With no awardee, the marker is written and the status comes back
  `unsuccessful`.
- **Amounts.** 0, large, and None.
- **Text.** Arabic and French text with accents, typographic apostrophes and an RTL
  mark.
- **Length.** Text of exactly 32,767 characters, and of 32,768.
- **Illegal characters.** Control characters that XML forbids.
- **Formula-like text.** Text starting with `=`, `+`, `-`, `@` or tab.
- **Capacity.** Exactly 51 lots, and 52.
- **Stale status.** A lot whose opening is after `as_of` ("published") and one exactly
  on `as_of` ("opened"). The comparison is `opening <= midnight(as_of)` in both
  `status_of` and `derive_status`.
- **Recorded opening.** A recorded opening moves J60, J90, J120 and J120-45 in the
  export.
- **Inactive rule.** The evaluation target rule is inactive
  (`proc_rules evaluation_target`). It is not exported, because AFI's evaluation-days
  column has no known letter.

## Project rules

- **Numbers from code.** Every value comes from `list_tenders()` and `proc_rules`. No
  model call exists in this change, and R7's import scan pins that. Computed columns are
  labelled with rule id, kind and status.
- **Humans decide.** Nothing is awarded, approved, signed, notified or paid. The export
  only reads, and the audit action ends in `exported`, not a BF18 verb, so
  `check_event` needs no validation.
- **Data protection.** The workbook holds confidential data (amounts, awardees, opinions).
  It goes only to an authorised role's HTTP response, with no-store. No log record
  carries its content (R6). The audit entry holds counts only (R8). No model is called.
- **Citations.** No legal statement is made. The legend labels the J120 rule with the
  kind `proc_rules` reports, and does not call it legal.
- **Languages.** Header labels and the legend are French with Arabic. The sheet is
  right to left. Identifiers are in English.
- **Module boundaries.** The new code in `proc_importers` imports only
  `proc_contracts.contract`, `proc_rules.contract`, `audit.contract` and
  `identity.contract`, all through `contract.py`. `lint-imports` covers this.
- **No API key, no data in the repository.** Tests build synthetic lots in code or with
  `write_synthetic_dataset` into `tmp_path`.

## Interaction surface

- **`tracking_xlsx.py`.** U1 adds constants and changes no function. Its consumers stay
  as they are: `service.regenerate_clean` (`service.py:21`), `synthetic.py`, `demo.py`,
  `test_tracking_rules.py` and `afi_mismatch_keys`/`compare_with_afi_sheet` (:261, :309).
- **`proc_contracts.list_tenders`.** It is read only, so nothing in it changes. It is
  also used by `GET /tenders`, insights and proc_or.
- **Shared files other sessions edit concurrently.** These are `platform/app/access.py`
  (POLICY and role sets), `platform/app/tests/test_access.py` (literal matrix and count
  line, which conflicts often: recompute at merge), and `platform/app/api.py` (router
  imports and tuple). This plan does not touch `cli.py`, `pyproject.toml`, `README.md`
  or `web/messages/*.json`.
- **Schema.** None. `proc_importers.SCHEMA` stays None, and there is no migration.
- **Roles.** `procurement_officer` and `director_general` get 200. The other eight
  business roles get 403, and a request with no session gets 401.
- **Events and jobs.** None are emitted or consumed. The worker and the daily job are
  not affected.
- **Screens.** None. The web button is out of scope. If wanted, it follows the
  `web/app/api/drafts/[id]/document/route.ts` binary-download precedent in a follow-up.
- **Audit screen.** `GET /audit/events` (director_general) will list
  `proc_importers.tracking_exported` entries. `render_line` shows the action, target and
  sources, never `details`.

## Risks and open questions

- No `BLOCKING` question.
- **Non-blocking: header labels.** AFI's own header texts for the 20 data columns are not
  in the code, and copying them from AFI's file is not allowed here. The export writes
  Rassed's bilingual labels at the right letters. The importer reads by letter, so the
  round trip and re-import are unaffected. The owner can supply AFI's exact header texts
  to replace `HEADERS`; that is one constant, with no code change.
- **Non-blocking: who may export.** The proposed set is `procurement_officer` and
  `director_general`, narrower than `READ_TENDERS`, because this is the whole
  confidential table in a portable file. Widening it is one line in `access.py` and its
  literal row.
- **Non-blocking: AFI's other formula columns.** AFI's "days left" and "evaluation days"
  formula columns have no known letter in code, so they are not written. Column E
  carries the days left to J120 in AFI's own text form. If the owner gives the letters,
  these columns can be added to the map in a follow-up.
- **Non-blocking: capacity.** The importer reads rows 8 to 58 only, so the export
  refuses more than 51 lots rather than write rows the importer would drop. AFI's sheet
  holds fewer today. Raising the limit means changing the importer and AFI's sheet
  together, which is out of scope.
- **Non-blocking: file name.** The file is `suivi_ao_rassed_<date>.xlsx`. For the
  platform to re-import it, a person renames it to the name the importer opens
  (`suivi_ao_2026.xlsx`, `tracking_xlsx.py:159`).
- **Open blocker issues.** None. #44 is closed.

## Verification

1. **Quality gates.** Run, from `platform/`: `lint-imports`, then
   `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with Postgres up.
2. **The real user path.** Start the stack with `docker compose up` on the synthetic data
   set. Sign in as a procurement officer and run
   `curl -b afi_session=... https://.../exports/tracking -o out.xlsx`. Open it and check:
   - the Arabic sheet, right to left;
   - lots from row 8, at AFI's letters;
   - J dates with "calculé par Rassed" comments;
   - the `Rassed` legend sheet.

   Then record a step date on a lot through `POST /lots/{lot_id}/events`, export again
   and see the new date. Sign in as `technical` and get 403. Finally, copy `out.xlsx` to
   a scratch raw folder as `suivi_ao_2026.xlsx`, run the importer on it, and compare it
   with `/tenders`.
3. **Regressions after merge.** Look for any of these:
   - a red round-trip or moved-column test after someone changes `COLS`, the parser or
     `TenderLot`, which is the point of those tests;
   - an audit entry with keys other than the three;
   - an access-matrix count mismatch.

## Out of scope

- The web download button (a small follow-up on the drafts download precedent).
- CSV, PDF and other formats.
- The plan workbook (`plan_xlsx`).
- The nine-phase record (#56, #68).
- Filling AFI's uploaded original as a template.
- Changing the importer's row range.
- Fixing `synthetic.COLUMNS`'s missing four keys. It is pinned by a test only as a
  subset, and a follow-up can make it import `COLS`.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort
`max`), before anything is built.
