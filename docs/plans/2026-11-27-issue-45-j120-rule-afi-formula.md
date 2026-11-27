# Rassed: J120 rule aligned with AFI's formula

- **Issue:** #45 (kata `4y6f`)
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_rules`, `platform/modules/proc_importers`,
  `platform/modules/proc_contracts`, `data/rassed/rules/rules_draft.yaml`, `README.md`
- **Plan item:** R1-02 (phase 1, wave 2)
- **Date:** 2026-11-27

## Context

AFI's tracking sheet computes the end of offer validity as opening + 1 + 120 days, so J120 is
opening + 121 calendar days. The issue asks for exactly that, labelled as a contractual rule (the
validity is set by the tender documents), with the legal 120 days shown beside it so that a reader
sees both the date AFI works to and the date the law reasons in. It is done when our dates equal
the dates in AFI's own tracking table.

Most of the rule already exists. What is missing is (a) a single source for the 121: the importer
recomputes it with hard-coded offsets instead of asking `proc_rules`; (b) any legal 120-day value at
all; and (c) any check against AFI's own J-columns: today the only "AFI match" tests compare our rule
with our own importer output, which proves self-consistency, not agreement with AFI.

The dashboard issue #74 (offer-validity timeline, 120-day dial per row) is blocked by this one and
will consume what this plan exposes. The repository is public: tests use synthetic dates and
synthetic workbooks only; AFI's sheet is read only by `afi_data` tests on a machine that holds it.

## Current state

- `data/rassed/rules/rules_draft.yaml:110-116`: rule `offer_validity_j120`, `kind: contractual`,
  `source: "Tracking sheet: J120 = opening + 1 + 120 days"`, `days: 121`,
  `milestones: {j60: 61, j90: 91, j120_minus_45: 76}`, `status: active`. The file header (line 4)
  defines statuses `active | to_confirm | inactive`.
- `platform/modules/proc_rules/service.py:20-31`: `j120_milestones(opening, cat=None) -> RuleResult`
  builds `value = {j60, j120_minus_45, j90, j120}` (dates) from the catalogue offsets, but the
  `formula` string is hard-coded: `"opening + {j60: 61, j120_minus_45: 76, j90: 91, j120: 121} days (calendar)"`
  (service.py:28). If the catalogue changes, the formula shown to users lies.
- `platform/kernel/results.py:6-22`: `RuleKind = Literal["legal","contractual","internal","recommendation"]`;
  `RuleResult` has `value`, `formula`, `source`, `kind`, `status`, `flags`, `details`.
- `platform/modules/proc_rules/contract.py:5-15`: exports `j120_milestones`, `days_left`,
  `get_deadline`, ... ; no legal offer-validity function.
- `platform/modules/proc_importers/adapters/tracking_xlsx.py:147-153`: comment "Rules visible in
  AFI's own formulas: J120 = opening + 1 + 120 days", then `r["j60"] = op + timedelta(days=61)`,
  `r["j120"] = op + timedelta(days=121)` (line 152), `j120_minus_45 = op + 76`. The adapter imports
  only stdlib and openpyxl; it does not call `proc_rules`. `days_left_to_j120` (160-163) and
  `board_after_j120` (164) derive from `r["j120"]`.
- `tracking_xlsx.py:20-27`: `COLS` maps our fields to AFI column letters; there is **no** entry for
  AFI's own J60/J90/J120 columns, so those cells are never read. The workbook is opened with
  `data_only=True` (line 111), which returns cached formula results. Header row is 7, tender rows
  8-58 (line 17).
- `data/rassed/scripts/import_tracking.py:148-165`: the original prototype with the same hard-coded
  offsets (the adapter is a copy of it).
- `platform/modules/proc_importers/service.py:20-34`: `regenerate_clean` runs the adapter and writes
  the clean JSON; `read_clean` builds `TenderLot`s and stores them. The stored `j120` is copied from
  the importer row, never recomputed.
- `platform/modules/proc_contracts/service.py:103`: on an `opening` event, j60/j120_minus_45/j90/j120
  are overwritten from `rules.j120_milestones(event.on)`.
- `platform/modules/proc_contracts/service.py:186`: `lot_alerts` recomputes milestones from
  `lot.opening` via `rules.j120_milestones` and builds one `Alert` per milestone in the window;
  `_message` (service.py:156-169) writes the French text; `WHAT` (service.py:142) names milestones.
- `platform/modules/proc_contracts/contract.py:176-190`: `Alert` carries `kind`, `rule_status`,
  `source`, `flags`, `message`. The J120 alert already says `kind == "contractual"`
  (`tests/test_alerts.py:53`).
- Tests today: `proc_rules/tests/test_rules.py:15-21` (offsets from an opening),
  `:25-29` (`afi_data`: rule equals the **clean JSON**, which the importer produced with the same
  +121, so it is circular), `:32-34` (cross-year, leap). `proc_contracts/tests/test_alerts.py:51,57`
  assert exact J120 messages; `platform/app/tests/test_api.py:101` asserts the message
  `startswith("AO 10 : J120 dans 5 jours")` (`afi_data`). `proc_importers/tests/test_importers.py:12`
  (`afi_data`) re-imports raw and compares with the committed clean JSON (self-consistency).
- `platform/conftest.py:11-23`: `afi_data` tests are skipped when `data/rassed/clean/` files are
  absent; it sets `RASSED_AS_OF=2026-11-27`.
- `platform/pyproject.toml:55-64`: import-linter independence contract with
  `ignore_imports = ["modules.** -> modules.*.contract"]`, so `proc_importers` may import
  `modules.proc_rules.contract`.

**What does not exist**

- No legal offer-validity rule in the catalogue, no opening + 120 value anywhere (field, model,
  output, test). The only "120" is inside the J120 name and the 121 formula.
- No reading of AFI's J60/J90/J120 cells, hence no test that compares our dates with AFI's.
- No boundary test for "legal is exactly one day before J120", nor for the leap-day case where
  +120 lands on 29 February.
- `insights` service is a `NotImplementedError` stub (`modules/insights/contract.py:19` declares a
  watchlist model with `j120: date`, nothing implements it). `proc_legal` is a stub. `web/` has
  placeholder folders only. No migrations tool: `proc_contracts/adapters/sql.py:70-74` uses
  `metadata.create_all`, which never alters an existing table.

## Approach

Keep J120 = opening + 121, contractual, as it is, and make `proc_rules` the only place the offsets
live. Add a second, separate catalogue rule for the legal 120 days, `kind: legal`, `status:
to_confirm` (the decree article and version have not been read yet; that check belongs to R1-04),
and a pure function `legal_offer_validity(opening) -> RuleResult` that returns opening + 120. Each
fact keeps its own `RuleResult`, so each carries its own kind, source and status; nothing mixes a
legal date into the contractual result.

Show the legal date beside J120 where users see J120 today: the J120 alert gets a structured
`legal_reference` (date, rule id, kind, status, source) and its French message gains
"120 jours légaux : <date>". `TenderLot` is **not** changed: adding a persisted column would need a
hand migration because `create_all` does not alter tables, and the legal date is a pure function of
`opening`, so consumers (#74, insights) call `proc_rules.legal_offer_validity` through the contract.

The importer stops hard-coding 61/76/91/121 and calls `proc_rules.j120_milestones`, keeping the
opening's time of day so the clean JSON is byte-identical. It also gains a read-only comparison,
`compare_with_afi_sheet(raw_dir)`, that finds AFI's own J-columns by their header text and reports
every row where AFI's date differs from ours. An `afi_data` test asserts zero mismatches: that is
the issue's "done when".

Rejected: putting `legal_120` inside `j120_milestones().value`. `lot_alerts` iterates over that dict
and would raise a J120-style alert for the legal date, and the result would carry one `kind` for
two differently-labelled facts.

## Work units

### U1: legal 120-day rule and catalogue-derived formula (proc_rules)

- **Module:** `platform/modules/proc_rules` (+ catalogue YAML, README)
- **Depends on:** none
- **Files:** `data/rassed/rules/rules_draft.yaml`, `platform/modules/proc_rules/service.py`,
  `platform/modules/proc_rules/contract.py`, `platform/modules/proc_rules/tests/test_rules.py`,
  `README.md`. Exhaustive.
- **Change:**
  1. In `rules_draft.yaml`, next to `offer_validity_j120`, add:
     ```yaml
     - id: offer_validity_legal_120
       kind: legal          # legal offer-validity period, shown beside the contractual J120
       source: "Procurement decree: offer validity 120 days (article and version to confirm)"
       trigger: offer_opening_date
       days: 120
       day_type: calendar
       status: to_confirm
     ```
     Do not invent an article number. Leave `offer_validity_j120` unchanged except that its
     comment may say the legal companion is `offer_validity_legal_120`.
  2. In `service.py`, add
     `legal_offer_validity(opening: date | datetime, cat: Catalogue | None = None) -> RuleResult`:
     reads `offer_validity_legal_120`, returns `value = _as_date(opening) + timedelta(days=rule["days"])`,
     `unit="date"`, `formula=f"opening + {days} days (calendar)"` built from the catalogue,
     `inputs={"opening": op}`, `source`, `kind`, `status` from the rule,
     `flags=status_flags(status)`, and `details={"contractual_rule_id": "offer_validity_j120"}`.
  3. In `j120_milestones`, build the `formula` string from the actual `offsets` (same order as
     `value`), e.g. `"opening + {j60: 61, j120_minus_45: 76, j90: 91, j120: 121} days (calendar)"`,
     so it still reads identically today but follows the catalogue. Add
     `details={"legal_rule_id": "offer_validity_legal_120"}`; do not change `value`.
  4. Export `legal_offer_validity` from `contract.py` (import and `__all__`).
  5. `README.md` rules paragraph (around line 180): one French sentence saying the legal 120 days
     (opening + 120, rule `offer_validity_legal_120`, `to_confirm`) is shown beside J120.
- **Tests** (`proc_rules/tests/test_rules.py`), all fail before, pass after:
  - `test_legal_offer_validity_is_opening_plus_120`: for a synthetic opening date, value is
    opening + 120, `kind == "legal"`, `status == "to_confirm"`, a `to_confirm` flag from
    `status_flags` is present, `"120" in formula`.
  - `test_legal_is_one_day_before_j120` (parametrized over several openings including 31 Dec and
    a datetime with a time of day): `j120_milestones(o).value["j120"] - legal_offer_validity(o).value == timedelta(days=1)`.
  - `test_legal_and_j120_around_leap_day`: opening 2027-11-01 gives legal 2028-02-29 and J120
    2028-03-01; opening 2026-11-01 gives legal 2027-03-01 and J120 2027-03-02.
  - `test_opening_datetime_time_is_ignored`: an opening at 23:59 and at 00:00 on the same day give
    the same dates for both functions.
  - `test_formula_follows_catalogue`: a `Catalogue` built from a temporary YAML with `days: 122`
    for J120 and `days: 119` for the legal rule yields formulas containing those numbers and the
    matching dates. (Construct the catalogue the way `adapters/yaml_catalogue.py` loads one; do not
    edit the adapter.)
  - Keep every existing test green unchanged, including `test_milestones_offsets_from_opening`.
- **Done when:** `cd platform && pytest modules/proc_rules -rs && lint-imports` is green.

### U2: importer uses the rule, and compares with AFI's own J-columns (proc_importers)

- **Module:** `platform/modules/proc_importers`
- **Depends on:** none (uses the existing `j120_milestones`, whose `value` U1 does not change)
- **Files:** `platform/modules/proc_importers/adapters/tracking_xlsx.py`,
  `platform/modules/proc_importers/tests/test_tracking_rules.py` (new),
  `platform/modules/proc_importers/tests/test_importers.py`. Exhaustive.
- **Change:**
  1. In `tracking_xlsx.py`, import `from modules.proc_rules.contract import j120_milestones` and
     replace the four hard-coded `timedelta` lines (147-153) with one call per row that has an
     opening: `ms = j120_milestones(op).value`, then for each of `j60, j90, j120, j120_minus_45`,
     `r[k] = datetime.combine(ms[k], op.time())`. This keeps the opening's time of day, so every
     existing value (and the clean JSON) is unchanged. Rows without an opening keep `None`. Update
     the comment to say the offsets come from the `offer_validity_j120` rule. Leave
     `days_left_to_j120` and `board_after_j120` logic as is.
  2. Add `AFI_J_HEADER = re.compile(r"\bJ\s*[-\s]?\s*(60|90|120)\b", re.IGNORECASE)` and
     `find_afi_j_columns(ws) -> dict[str, str]`: scan every cell of rows 1 to `FIRST_ROW - 1`;
     a cell whose text matches maps `"j60" | "j90" | "j120"` to its column letter. If one key
     matches two different columns, raise `ValueError` naming the key and the letters (no cell
     contents). Unmatched keys are simply absent.
  3. Add `compare_with_afi_sheet(raw_dir, today=None) -> list[dict]`: open the workbook like
     `main` (`data_only=True`), call `find_afi_j_columns`, raise `ValueError` if `j120` is not
     found; run the same row loop as `main` (factor the per-row parsing into a helper used by both
     rather than duplicating it, without changing `main`'s output); for every row with an opening
     and for each found key, compare `parse_date(AFI cell)` (as a date) with our computed date (as a
     date). Return one dict per disagreement: `{"row": i, "milestone": k, "ours": date, "afi": date | None}`.
     A row whose AFI cell is empty while we have a date is a disagreement. Also return, or raise on,
     the case where **no** row was compared, so the check cannot pass vacuously (raise
     `ValueError("no AFI J120 values compared")`).
  4. This function reads only; it writes nothing and is not called by `main` or the service.
- **Tests** (`tests/test_tracking_rules.py`, new, no AFI data; build tiny workbooks with openpyxl
  in `tmp_path` using sheet name `tracking_xlsx.SHEET`, the column letters from `COLS`, and synthetic
  dates):
  - `test_importer_j_dates_equal_rule`: one lot whose opening is a synthetic datetime with a time of
    day; after `main(raw_dir, out_dir, today=...)`, `j120 == opening + 121 days` with the same time,
    `j60/j90/j120_minus_45` likewise at 61/91/76, matching `j120_milestones(opening)` as dates.
  - `test_importer_follows_catalogue`: monkeypatch `tracking_xlsx.j120_milestones` to return a
    different offset and assert the row follows it (proves the 121 is no longer hard-coded).
  - `test_compare_reports_no_mismatch_when_afi_agrees`: header "J120" in row 7 in an unused column,
    cell = opening + 121 → `compare_with_afi_sheet` returns `[]`.
  - `test_compare_flags_off_by_one`: AFI cell = opening + 120 → exactly one disagreement for that
    row and `j120`.
  - `test_compare_flags_missing_afi_date`: AFI cell empty, opening present → one disagreement with
    `afi is None`.
  - `test_compare_requires_j120_header` and `test_compare_rejects_ambiguous_header`: no header →
    `ValueError`; two "J120" headers in different columns → `ValueError`.
  - `test_compare_refuses_vacuous_pass`: J120 header present but no row with an opening →
    `ValueError`.
  - In `test_importers.py`, add `@pytest.mark.afi_data`
    `test_our_j_dates_equal_afi_tracking_table`: `compare_with_afi_sheet(raw_dir) == []`, using
    the same raw-dir resolution and the same skip when `suivi_ao_2026.xlsx` is absent as
    `test_raw_reimport_matches_committed_clean` (test_importers.py:12). The assertion message must
    print row numbers and milestone keys only, never dates or cell text.
  - Existing `test_raw_reimport_matches_committed_clean` must stay green on the data machine
    (proves the refactor did not change the clean JSON).
- **Done when:** `cd platform && pytest modules/proc_importers -rs && lint-imports` is green.

### U3: J120 alerts show the legal 120 days beside (proc_contracts)

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U1 (`legal_offer_validity` in the `proc_rules` contract)
- **Files:** `platform/modules/proc_contracts/contract.py`,
  `platform/modules/proc_contracts/service.py`,
  `platform/modules/proc_contracts/tests/test_alerts.py`, `platform/app/tests/test_api.py`.
  Exhaustive.
- **Change:**
  1. In `contract.py`, add
     ```python
     class LegalReference(BaseModel):
         rule_id: str
         due: date
         kind: Literal["legal", "contractual", "internal", "recommendation"]
         rule_status: Literal["active", "to_confirm", "inactive"]
         source: str
     ```
     and on `Alert` a field `legal_reference: LegalReference | None = None` (optional, so existing
     API clients are unaffected). Export it if the module has an `__all__`.
  2. In `service.py` `lot_alerts` (around line 186), compute
     `legal = rules.legal_offer_validity(lot.opening)` once; for the `j120` milestone only, pass a
     `LegalReference` built from `legal` into the `Alert`. Other milestones and the art. 72 alert get
     `None`.
  3. `_message` gains an optional `legal_due: date | None`; for `milestone == "j120"` it inserts the
     legal date right after the J120 date, in every branch:
     - not expired: `"AO 12 : J120 dans 1 jour (28/11/2026 ; 120 jours légaux : 27/11/2026), fin de validité des offres."`
     - expired: `"... expirée depuis 9 jours (J120 le 18/11/2026 ; 120 jours légaux : 17/11/2026), contrat non signé."`
     The wording is the spec; the dates above are the synthetic ones already in the tests.
  4. Do not change alert levels, deadlines, audiences or ordering: J120 (contractual) stays the
     deadline. The legal date is information only and raises no alert of its own.
- **Tests:**
  - `test_alerts.py::test_alert_fields_and_french_messages`: update the two exact-message
    assertions (lines 51 and 57) to the new wording; assert `a.kind == "contractual"` still, and
    `a.legal_reference.kind == "legal"`, `a.legal_reference.rule_status == "to_confirm"`,
    `a.legal_reference.due == a.due - timedelta(days=1)`.
  - New `test_only_j120_alert_carries_legal_reference`: for a lot with a J60 checkpoint and the
    art. 72 alert in the window, those alerts have `legal_reference is None`.
  - New `test_legal_date_raises_no_alert`: a lot whose legal date is today and J120 is tomorrow
    yields exactly one offer-validity alert, milestone `j120`, level `reminder`, days_left 1.
  - New `test_expired_message_shows_legal_date`: J120 passed by one day → message contains both
    dates, legal one day earlier.
  - `app/tests/test_api.py:101` uses `startswith(...)`; keep it passing, and add an assertion that
    the J120 alert JSON has `legal_reference.kind == "legal"` (this test is `afi_data`).
- **Done when:** `cd platform && pytest modules/proc_contracts app -rs && lint-imports` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency between them; disjoint files (`proc_rules` + YAML + README vs `proc_importers`); U2 uses `j120_milestones().value`, which U1 leaves unchanged |
| 2 | U3 | Needs `legal_offer_validity` from U1's contract |

## Test strategy

- The spec (this plan and the issue), the tests and the code are kept independent: the rule tests
  state dates as literal expected values (opening + 120 / + 121 computed by hand for leap and year
  end), not by re-running the implementation's formula.
- Run from `platform/`: `lint-imports` and `pytest -rs`.
- Without AFI's data (CI, the implementers' machines) the synthetic-workbook tests in U2 cover the
  comparison logic, including the off-by-one that would reveal a 120/121 confusion.
- With AFI's data (the data owner's machine), three `afi_data` tests close the loop: the new
  `test_our_j_dates_equal_afi_tracking_table` (the issue's "done when"), the existing
  `test_raw_reimport_matches_committed_clean` (refactor changed nothing) and
  `test_milestones_match_afi_sheet_for_all_lots`. These are skipped in CI; they must be run once by
  someone holding the data before the issue is closed, and the result recorded in the kata/GitHub
  close message without any data values.

## Edge cases

- Opening at any time of day: rule dates ignore the time; importer keeps it on stored datetimes.
- Leap year: opening 2027-11-01 puts the legal date on 29 February 2028 and J120 on 1 March.
- Year end: opening 31 December.
- Lot without an opening: no J-dates, no alert, skipped by the comparison.
- Lot rows that inherit the tender's opening (`SHARED_DATES`): compared with the inherited opening,
  exactly as `main` computes them.
- AFI cell empty, a 1900 placeholder, or text: `parse_date` yields `None` → reported as a
  disagreement, never silently passed.
- AFI's sheet saved without cached formula values (`data_only=True` returns `None` everywhere):
  every row disagrees, so the test fails loudly instead of passing.
- Header found twice, or not at all: `ValueError`, not a guess.
- The legal rule is `to_confirm`: its flag travels on the `RuleResult` and on `LegalReference`.

## Project rules

- **Numbers from code.** Both dates are pure calendar arithmetic in `proc_rules` from catalogue
  values; no model is involved anywhere in this change.
- **Humans decide.** Alerts inform only; no notification, approval or other action is added.
- **Data protection.** No model call is added. Tests use synthetic dates and workbooks; the
  `afi_data` assertion prints row numbers and milestone keys only, never AFI values. Nothing from
  `data/` enters the repository.
- **Citations and labels.** J120 stays `contractual` (source: AFI's tracking-sheet formula); the
  120 days is `legal`, `to_confirm`, its article and version explicitly marked as not yet read. It
  is not presented as confirmed law.
- **Module boundaries.** `proc_importers` and `proc_contracts` reach `proc_rules` only through
  `modules.proc_rules.contract`, which import-linter allows (`platform/pyproject.toml:64`).
- **Languages.** The alert message is French, as all alert messages are today
  (`contract.py:189` "French, for the screens"). Arabic alert text does not exist yet for any alert;
  it is out of scope here and belongs with the screens.

## Interaction surface

- `j120_milestones` consumers: `proc_contracts/service.py:103` (opening event) and `:186` (alerts),
  `proc_rules/tests/test_rules.py`. Its `value` is unchanged; only `formula` (same text today) and
  `details` change.
- `Alert` consumers: `proc_contracts/adapters/http.py:20-30` (`/alerts`, `/tenders/{n}/alerts`,
  `response_model=list[Alert]`: the new optional field appears in JSON), `platform/app/cli.py:38-39`
  (prints `message`, so the legal date appears in the CLI with no CLI change),
  `app/tests/test_api.py:95-104`. No consumer in `insights`, `proc_or`, `demo.py` or `web/`.
- Importer: `proc_importers/service.py:20-34` writes the clean JSON from the adapter; values are
  unchanged by construction. `data/rassed/scripts/import_tracking.py` keeps its own copy (it is the
  untouched prototype, outside the platform).
- `TenderLot` and `proc_contracts/adapters/sql.py`: not changed; no schema or migration.
- `proc_or` (`risk.py:40,81`, `service.py:178,194`) reads stored `lot.j120`: unchanged.
- `insights` (`contract.py:19`, stub) and the dashboard #74: will call
  `proc_rules.legal_offer_validity` through the contract for the 120-day dial; nothing to change now.
- Events and jobs: the daily worker job lists alerts; it gets the new field for free.
- Roles and screens: none added.

## Risks and open questions

- Non-blocking: **which decree article and version set the 120 days?** Proceeding with
  `status: to_confirm` and a source that says so; R1-04 (catalogue confirmation) reads the
  consolidated decree and fills it in.
- Non-blocking: **do AFI's J-column headers contain "J60", "J90", "J120" in Latin characters?** The
  header detection assumes so. If not, the `afi_data` test fails with "J120 header not found"; the
  fix is to add the header's actual pattern or an explicit column letter, which only someone holding
  the file can do. Proceeding on the assumption.
- Non-blocking: AFI's formula columns may hold cached values only if the file was last saved by
  Excel. If they are empty, the test fails loudly (see edge cases); the data owner re-saves the file.
- Risk: the "done when" can only be proven on a machine with AFI's data, which CI and the
  implementers do not have. Mitigation: the synthetic tests cover the logic; closing the issue
  requires the data owner's `afi_data` run.
- Open blocker issues: none (#45 lists no `Blocked by`). This issue blocks #74.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` (CI equivalent: `.github/workflows/tests.yml`).
2. On the data machine: `pytest -rs -m afi_data modules/proc_importers modules/proc_rules app`
   must show `test_our_j_dates_equal_afi_tracking_table` passed, not skipped. Then
   `rassed alerts --as-of <a date near a lot's J120>` prints a J120 line with
   "120 jours légaux : ..." one day before the J120 date, labelled `contractual`.
3. Regression signal after merge: `test_raw_reimport_matches_committed_clean` failing means the
   importer refactor changed stored dates; any alert test failing on levels means the legal date
   leaked into the alert ladder.

## Out of scope

- Confirming the legal article and version (R1-04).
- Showing the legal date on screens and in insights (#74, R1-11/R1-17), and Arabic alert text.
- Storing a legal date on `TenderLot` or in the database.
- Per-tender offer-validity periods read from each tender's documents (the existing
  `validity_to_confirm_per_tender` flag stays).
- Changing `data/rassed/scripts/import_tracking.py`.

## Design review

To be filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).
