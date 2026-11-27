# Rassed: J120 rule aligned with AFI's formula

- **Issue:** #45 (kata `4y6f`)
- **Status:** Approved
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_rules`, `platform/modules/proc_importers`,
  `platform/modules/proc_contracts`, `data/rassed/rules/rules_draft.yaml`
- **Plan item:** R1-02 (phase 1, wave 2)
- **Date:** 2026-11-27
- **Scope decision (recorded on #45 and #73 by the decision-maker):** showing the legal 120-day
  date to users moves to #73 (confirm the rule catalogue against the consolidated decree). #45
  delivers one source for the J120 offsets, the comparison with AFI's own sheet columns, and a
  computed legal reference that stays **hidden until cited**. The closed gate is the intended
  result of #45, not an undelivered behaviour.
- **Test environment:** `/home/yager/.cache/afi-venvs/issue-45-j120-rule-afi-formula`, provided by
  the dispatching session outside the worktree. Abbreviated `$VENV` below; all commands run from
  `platform/` in the worktree.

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

Scope as ruled: the legal date may reach a user only with its article and version (CLAUDE.md),
and nobody has read that article yet. So #45 builds the legal reference and its citation gate, and
leaves the gate closed. #73 reads the consolidated decree, fills the citation, and opens it with a
catalogue edit, with no code change. Nothing in #45 (code, README, messages) states a legal period
without its article and version.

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
live.

**The legal 120 days is computed, but shown only once it is cited.** Add a separate catalogue rule
`offer_validity_legal_120` (`kind: legal`, `days: 120`) with explicit `article` and `version` fields.
Nobody on the team has read the decree text for this article yet, and the repository does not
contain it, so both fields ship as `null` and the status as `to_confirm`. CLAUDE.md requires every
legal statement to cite the article and version, and `to_confirm` does not supply a citation. So the
user-facing display is **gated**: a pure function `legal_offer_validity(opening) -> RuleResult`
always computes opening + 120, adds a `citation_missing` flag while `article` or `version` is empty,
and exposes `citable = (status == "active" and article and version)` in `details`. Consumers attach
the legal date to anything a user sees only when `citable` is true, and then always with its
article and version. In #45 the gate stays closed, by the recorded scope decision, so the alert
output is unchanged. #73 fills in the two fields and sets `status: active`, which turns the display
on with no code change.

Each fact keeps its own `RuleResult`, so each carries its own kind, source and status; nothing mixes
a legal date into the contractual result.

Where it is shown: the J120 alert gets an optional structured `legal_reference` (date, rule id,
kind, status, source, article, version, flags) and, when citable, its French message gains
"120 jours légaux (art. <article>, <version>) : <date>". `TenderLot` is **not** changed: adding a
persisted column would need a hand migration because `create_all` does not alter tables, and the
legal date is a pure function of `opening`, so consumers (#74, insights) call
`proc_rules.legal_offer_validity` through the contract and must apply the same gate.

The importer stops hard-coding 61/76/91/121 and calls `proc_rules.j120_milestones`, keeping the
opening's time of day so the clean JSON is unchanged. It also gains a read-only comparison,
`compare_with_afi_sheet(raw_dir)`, that finds AFI's own J-columns by an **exact** match on their
normalised header text. It reports every row of the tender range where AFI's date and ours differ,
including a row where only one side has a date: a lot whose opening we could not parse or inherit,
or an AFI date on a row we skip. An `afi_data` test
asserts zero mismatches, which is the issue's "Done when". Its failure output names only row numbers
and milestone keys.

Rejected:
- Putting `legal_120` inside `j120_milestones().value`. `lot_alerts` iterates over that dict and
  would raise a J120-style alert for the legal date, and one `kind` would label two facts.
- Showing the legal date now, marked "à confirmer". It would still be an uncited legal statement
  in front of users, which CLAUDE.md forbids.
- Asserting the mismatch list directly (`assert result == []`). Pytest's assertion rewriting would
  print the dates on failure.

## Work units

Gates use the test environment the dispatching session provides,
`VENV=/home/yager/.cache/afi-venvs/issue-45-j120-rule-afi-formula`, from `platform/` in the
worktree: `$VENV/bin/pytest` and `$VENV/bin/lint-imports`. No unit installs anything or creates
a virtualenv.

### U1: legal 120-day rule, citation gate, catalogue-derived formula (proc_rules)

- **Module:** `platform/modules/proc_rules` (+ catalogue YAML)
- **Depends on:** none
- **Read first:** `platform/modules/proc_rules/service.py`, `contract.py`, `models.py`,
  `adapters/yaml_catalogue.py`, `tests/test_rules.py`, `platform/kernel/results.py`,
  `data/rassed/rules/rules_draft.yaml` (7 files, the 4 edited ones included).
- **Files:** `data/rassed/rules/rules_draft.yaml`, `platform/modules/proc_rules/service.py`,
  `platform/modules/proc_rules/contract.py`, `platform/modules/proc_rules/tests/test_rules.py`.
  Exhaustive. `README.md` is **not** touched: no text in #45 may state a legal period without its
  article and version.
- **Change:**
  1. In `rules_draft.yaml`, next to `offer_validity_j120`, add:
     ```yaml
     - id: offer_validity_legal_120
       kind: legal          # hidden until article and version are filled and status is active
       source: "Procurement decree: article and version to confirm"
       article: null        # to fill from the consolidated decree text
       version: null        # e.g. the consolidated version read, with its date
       trigger: offer_opening_date
       days: 120
       day_type: calendar
       status: to_confirm
     ```
     Do not invent an article number or a version. If `DeadlineRule` (`models.py`) or the catalogue
     loader rejects unknown keys, read `article`/`version` from the raw rule dict in the service,
     the way `j120_milestones` reads `rule["milestones"]`. Do not edit `models.py` or the adapter.
  2. In `service.py`, add
     `legal_offer_validity(opening: date | datetime, cat: Catalogue | None = None) -> RuleResult`:
     reads `offer_validity_legal_120`; `value = _as_date(opening) + timedelta(days=rule["days"])`;
     `unit="date"`; `formula=f"opening + {days} days (calendar)"` built from the catalogue;
     `inputs={"opening": op}`; `source`, `kind`, `status` from the rule;
     normalise `article` and `version` with `str(x).strip()` when not `None`, and treat an empty
     result as missing (`None`);
     `cited = article is not None and version is not None`;
     `flags = status_flags(status) + ([] if cited else ["citation_missing"])`;
     `details = {"article": article, "version": version, "citable": status == "active" and cited, "contractual_rule_id": "offer_validity_j120"}`.
  3. In `j120_milestones`, build the `formula` string from the actual `offsets`, sorted the same way
     as `value`, so today it still reads exactly
     `"opening + {j60: 61, j120_minus_45: 76, j90: 91, j120: 121} days (calendar)"`. Add
     `details={"legal_rule_id": "offer_validity_legal_120"}`. Do not change `value`, `kind`,
     `status` or `flags`.
  4. Export `legal_offer_validity` from `contract.py` (import and `__all__`). Its docstring may say
     that consumers must show the value only when `details["citable"]` is true; it must not
     describe the period as legal fact.
- **Tests** (`proc_rules/tests/test_rules.py`), all fail before and pass after. Expected dates are
  literals computed by hand, not by calling `timedelta` on the input:
  - `test_legal_offer_validity_is_opening_plus_120`: opening 2026-08-04 gives 2026-12-02;
    `kind == "legal"`; `status == "to_confirm"`; `"citation_missing" in flags`;
    `details["citable"] is False`; `"120" in formula`.
  - `test_legal_is_one_day_before_j120`, parametrized over 2026-08-04, 2026-12-31, 2027-02-28 and a
    datetime 2026-08-04 23:59: the legal date is exactly one day before `j120_milestones(o).value["j120"]`.
  - `test_legal_and_j120_around_leap_day`: opening 2027-11-01 gives legal 2028-02-29 and J120
    2028-03-01. Opening 2026-11-01 gives legal 2027-03-01 and J120 2027-03-02.
  - `test_opening_time_of_day_is_ignored`: openings at 00:00 and at 23:59 on the same day give the
    same dates from both functions.
  - `test_citable_only_when_active_with_article_and_version`, parametrized over these cases:
    - not citable: (to_confirm, both filled), (active, article missing), (active, version
      missing), (active, article `"   "`), (active, version `""`). Each case with a missing or
      blank field carries `citation_missing`, and a blank field comes back as `None` in `details`;
    - citable: (active, both filled), with no `citation_missing` flag. `details["article"]` and
      `details["version"]` echo the catalogue values, stripped (`" X "` gives `"X"`).

    Use a `Catalogue` built from a temporary YAML, the way `adapters/yaml_catalogue.py` loads one.
  - `test_j120_formula_text_is_exact`: with the real catalogue,
    `j120_milestones(date(2026, 8, 4)).formula == "opening + {j60: 61, j120_minus_45: 76, j90: 91, j120: 121} days (calendar)"`,
    the full string, including its order. The existing test (test_rules.py:21) only checks that the
    formula contains "121".
  - `test_formula_follows_catalogue`: a temporary catalogue with `days: 122` for J120 and
    `days: 119` for the legal rule gives formulas containing 122 and 119, and the matching dates.
  - Every existing test stays green unchanged, including `test_milestones_offsets_from_opening`.
- **Done when:** `$VENV/bin/pytest modules/proc_rules -rs` and `$VENV/bin/lint-imports` (from
  `platform/`) are green.

### U2: importer uses the rule, and compares with AFI's own J-columns (proc_importers)

- **Module:** `platform/modules/proc_importers`
- **Depends on:** none. It uses the existing `j120_milestones().value`, which U1 does not change.
- **Read first:** `platform/modules/proc_importers/adapters/tracking_xlsx.py`, `service.py`,
  `tests/test_importers.py`, `platform/modules/proc_rules/contract.py`, `platform/conftest.py`,
  `platform/kernel/config.py` (for `raw_dir`).
- **Files:** `platform/modules/proc_importers/adapters/tracking_xlsx.py`,
  `platform/modules/proc_importers/tests/test_tracking_rules.py` (new),
  `platform/modules/proc_importers/tests/test_importers.py`. Exhaustive.
- **Change:**
  1. In `tracking_xlsx.py`, import `from modules.proc_rules.contract import j120_milestones`.
     Replace the four hard-coded `timedelta` lines (150-153) with one call per row that has an
     opening: `ms = j120_milestones(op).value`, then for each of `j60, j90, j120, j120_minus_45`
     set `r[k] = datetime.combine(ms[k], op.time())`. This keeps the opening's time of day, so every
     stored value and the clean JSON stay identical. Rows without an opening keep `None`. Update the
     comment at 147 to say the offsets come from the `offer_validity_j120` rule. Leave
     `days_left_to_j120` and `board_after_j120` as they are.
  2. Factor the per-row parsing of `main` (lines 113-165, including the inheritance of
     `SHARED_DATES` by lot rows at 133-138) into a helper used by both `main` and the comparison, so
     the comparison sees exactly the rows `main` produces, with inherited openings. `main`'s output
     must not change.
  3. Add `find_afi_j_columns(ws) -> dict[str, str]`. Scan every cell of rows 1 to `FIRST_ROW - 1`.
     Normalise each text cell: strip; collapse whitespace to single spaces; uppercase; map `−`
     (U+2212), `–` and `—` to `-`; remove spaces around `-`. Then **full-match** it against
     `{"J60": "j60", "J90": "j90", "J120": "j120", "J120-45": "j120_minus_45"}`, also accepting a
     space between `J` and the digits (`"J 120"`). A cell that only contains one of these as a
     substring, such as `J120-45` for `j120` or a longer sentence, does **not** match. If a key
     matches two different columns, raise `AfiComparisonError` naming the key and the column
     letters, never the cell text. Unmatched keys are absent. `AfiComparisonError(ValueError)` is
     a new exception class in this file. Its messages are built only from fixed text, keys, column
     letters, row numbers and counts, so they are safe to print.
  4. Add `compare_with_afi_sheet(raw_dir, today=None) -> list[dict]`. Open the workbook the way
     `main` does (`data_only=True`) and call `find_afi_j_columns`. If `j120` is not found, raise
     `AfiComparisonError("AFI J120 column not found")`. Then, for **every** sheet row `FIRST_ROW`
     to `LAST_ROW` and every key found, classify each side as a date, `"empty"` or
     `"unparseable"`:
     - `afi`: a raw cell that is `None` or blank text is `"empty"`. A cell that `parse_date` turns
       into a date of year 2000 or later is that date. A datetime before 2000 is `"empty"`; this is
       the existing placeholder rule (`parse_date`, tracking_xlsx.py:35-39), and AFI's formula
       yields a 1900 date when the opening is blank. **Anything else is `"unparseable"`**: error
       strings such as `#VALUE!`, free text, numbers.
     - `ours`: for a row the helper produces with an opening (its own or inherited), the computed
       date. For a row whose own opening cell is non-empty but unparseable and that has nothing to
       inherit, `"unparseable"`. If `j120_milestones` raises `OverflowError` (an opening near
       `date.max`), also `"unparseable"`; catch it per row, inside the comparator only. Otherwise,
       including rows the helper skips, `"empty"`.
     - A pair is skipped **only** when both sides are `"empty"`. It agrees only when both are equal
       dates. Every other pair is a disagreement, so `"unparseable"` on either side always is.

     Return one dict per disagreement: `{"row": i, "milestone": k, "ours": date | str,
     "afi": date | str}`. If no `j120` pair was compared at all, raise
     `AfiComparisonError("no AFI J120 values compared")` so the check cannot pass on an empty
     sheet. Any other exception escaping the comparator is a bug; the `afi_data` test redacts it
     (see Tests).
  5. The comparison only reads. It writes nothing, and neither `main` nor the service calls it.
- **Tests:** `tests/test_tracking_rules.py` is new and needs no AFI data. Build tiny workbooks
  with openpyxl in `tmp_path` and save them as `suivi_ao_2026.xlsx`. Use sheet name
  `tracking_xlsx.SHEET`, the letters from `COLS`, an unused column such as `P` or `R` for AFI's
  J-values, and synthetic dates:
  - `test_importer_j_dates_equal_rule`: one lot opened 2026-08-04 09:30. After
    `main(raw_dir, out_dir, today=datetime(2026, 9, 1))`, J120 is 2026-12-03 09:30, J60 is
    2026-10-04 09:30, J90 is 2026-11-03 09:30 and J120 − 45 is 2026-10-19 09:30 (hand-computed
    literals).
  - `test_importer_follows_rule`: monkeypatch `tracking_xlsx.j120_milestones` to return other
    offsets, and assert the row follows them. This proves the 121 is no longer hard-coded.
  - `test_compare_no_mismatch_when_afi_agrees`: header `J120` in row 7 and the cell holding
    2026-12-03 return `[]`.
  - `test_compare_flags_off_by_one`: the AFI cell holds 2026-12-02. Exactly one disagreement, for
    that row and `j120`.
  - `test_compare_flags_missing_afi_date`: an empty AFI cell with an opening present gives one
    disagreement with `afi == "empty"`.
  - `test_compare_flags_spreadsheet_error_cells`: one row that matches, plus a tender row whose
    opening cell is unparseable text and whose AFI J120 cell holds the string `#VALUE!`. That row
    is reported, with `ours == "unparseable"` and `afi == "unparseable"`. A third case: a valid
    opening with `#VALUE!` in AFI's cell is also reported.
  - `test_compare_treats_1900_placeholder_as_empty`: a row with no opening and a 1900 datetime in
    AFI's J120 cell is not reported, alongside one matching row.
  - `test_compare_survives_overflowing_opening`: one matching row, plus a row whose opening is
    9999-12-01. The comparator does not raise, and that row is reported with
    `ours == "unparseable"`.
  - `test_compare_checks_inherited_lot_rows`: a tender row (`n` set, opening 2026-08-04) followed
    by a lot row (`n` empty, opening empty, so it inherits). The tender row's AFI J120 is correct
    (2026-12-03) and the lot row's is wrong (2026-12-02). Exactly one disagreement, on the lot row's
    sheet row number. A second case with both correct returns `[]`.
  - `test_compare_flags_afi_date_without_our_opening`: one row that matches, plus a tender row
    whose opening cell is unparseable text, with a populated AFI J120. Exactly one disagreement on
    the second row, with `ours == "unparseable"`. The non-empty guard does not hide it.
  - `test_compare_flags_afi_date_on_skipped_row`: one row that matches, plus a row inside
    `FIRST_ROW..LAST_ROW` that `main` skips (no `n`, reference or object) but whose AFI J120 holds
    a date. That row is reported with `ours == "empty"`.
  - `test_headers_distinguish_j120_and_checkpoint`: headers `J120` in one column and `J120 − 45`
    (with U+2212) in another map to `j120` and `j120_minus_45` respectively, with no error.
  - `test_checkpoint_header_alone_is_not_j120`: with only `J120 − 45` present,
    `compare_with_afi_sheet` raises "J120 column not found".
  - `test_compare_rejects_ambiguous_header`: two `J120` headers in different columns raise
    `AfiComparisonError`.
  - `test_compare_refuses_vacuous_pass`: a J120 header with no row holding an opening raises
    `AfiComparisonError`.
  - `test_errors_do_not_leak_cell_text`: for the ambiguous case, the exception text contains the
    column letters and no date.
  - In `test_importers.py`, add `@pytest.mark.afi_data` `test_our_j_dates_equal_afi_tracking_table`.
    Use the same `raw_dir` resolution and the same skip when `suivi_ao_2026.xlsx` is absent as
    `test_raw_reimport_matches_committed_clean` (test_importers.py:12-15). **Do not** assert on the
    returned list, and do not let any exception escape with its traceback. In `tracking_xlsx.py`,
    add a redacting wrapper that does the call and the reduction, so no frame pytest might display
    holds data:
    ```python
    def afi_mismatch_keys(raw_dir) -> tuple[list[tuple[int, str]] | None, str | None]:
        try:
            return sorted((m["row"], m["milestone"]) for m in compare_with_afi_sheet(raw_dir)), None
        except AfiComparisonError as e:   # message is safe by construction
            return None, str(e)
        except Exception as e:            # anything else: type name only
            return None, f"comparison crashed: {type(e).__name__}"
    ```
    The test is then:
    ```python
    keys, error = tracking_xlsx.afi_mismatch_keys(s.raw_dir)
    if error:
        pytest.fail(error, pytrace=False)
    if keys:
        pytest.fail(f"{len(keys)} J-dates differ from AFI's table at (row, milestone) {keys}", pytrace=False)
    ```
    The caught exception is never re-raised or chained, so neither its traceback nor its frames'
    locals (`--showlocals`) are printed. Only row numbers, milestone keys and safe messages leave
    the test.
  - `test_afi_failure_output_is_redacted` (in `test_tracking_rules.py`, no AFI data): monkeypatch
    `tracking_xlsx.compare_with_afi_sheet` to raise `OverflowError` with a message containing a
    synthetic date. `afi_mismatch_keys` returns `(None, "comparison crashed: OverflowError")`, and
    the date appears nowhere in the result. A second case raises `AfiComparisonError("AFI J120
    column not found")`, and that message is returned as is.
  - Existing `test_raw_reimport_matches_committed_clean` must stay green on the data machine. That
    proves the refactor did not change the clean JSON.
- **Done when:** `$VENV/bin/pytest modules/proc_importers -rs` and `$VENV/bin/lint-imports`
  (from `platform/`) are green.

### U3: J120 alerts carry the legal 120 days, gated on citation (proc_contracts)

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U1 (`legal_offer_validity` in the `proc_rules` contract)
- **Read first:** `platform/modules/proc_contracts/contract.py`, `service.py`,
  `tests/test_alerts.py`, `tests/helpers.py`, `adapters/http.py`, `platform/app/cli.py`,
  `platform/app/tests/test_api.py`, `platform/modules/proc_rules/contract.py`.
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
         article: str
         version: str
         flags: list[str] = []
     ```
     On `Alert`, add `legal_reference: LegalReference | None = None`. It is optional, so existing
     API clients are unaffected. Export it if the module has an `__all__`.
  2. In `service.py` `lot_alerts` (around line 186), compute
     `legal = rules.legal_offer_validity(lot.opening)` once. For the `j120` milestone only, and only
     when `legal.details["citable"]` is true, pass a `LegalReference` built from `legal` (with
     `flags=legal.flags`). Otherwise pass `None`. Other milestones and the art. 72 alert always get
     `None`.
  3. Give `_message` an optional `legal: LegalReference | None`. When it is set and the milestone is
     `j120`, the **only** change is the fragment ` ; 120 jours légaux, art. <article>, <version> : <dd/mm/yyyy>`
     inserted inside the parenthesis, right after the J120 date. Everything else stays as today,
     including the escalation suffix ` — à remonter à la Direction générale.` that
     `service.py:169` appends at level `escalation`. With the fixtures already in `test_alerts.py`:
     - before (lot 12, level reminder): `"AO 12 : J120 dans 1 jour (28/11/2026 ; 120 jours légaux, art. X, v-test : 27/11/2026), fin de validité des offres."`
     - due today (a lot opened 121 days before `AS_OF`, label `AO 13`, level due): `"AO 13 : J120 aujourd'hui (27/11/2026 ; 120 jours légaux, art. X, v-test : 26/11/2026), fin de validité des offres."`
     - expired by 9 days (lot 11, lot 2, level escalation): `"AO 11, lot 2 : validité des offres expirée depuis 9 jours (J120 le 18/11/2026 ; 120 jours légaux, art. X, v-test : 17/11/2026), contrat non signé — à remonter à la Direction générale."`
     - expired by 1 day (a lot opened 122 days before `AS_OF`, label `AO 14`, level overdue, no suffix): `"AO 14 : validité des offres expirée depuis 1 jour (J120 le 26/11/2026 ; 120 jours légaux, art. X, v-test : 25/11/2026), contrat non signé."`

     `AS_OF` in `test_alerts.py` is 2026-11-27. The implementer derives each lot's `opening` offset
     from it, as the existing fixtures do. When `legal` is `None`, every message is byte-identical
     to today's.
  4. Do not change alert levels, deadlines, audiences or ordering. J120 (contractual) stays the
     deadline. The legal date is information only and raises no alert of its own.
- **Tests** (`test_alerts.py`). To exercise the open gate, monkeypatch
  `modules.proc_contracts.service.rules.legal_offer_validity` to return a `RuleResult` with
  `status="active"`, synthetic `article` and `version` strings such as `"X"` and `"v-test"`, and
  `details["citable"] = True`. Never use a real article number.
  - `test_gate_closed_by_default`: with the real catalogue (citation missing), the J120 alert has
    `legal_reference is None`, and the existing exact messages at lines 51 and 57 are unchanged
    (those assertions stay as they are).
  - `test_gate_open_before_due`, `test_gate_open_due_today`, `test_gate_open_expired_escalation`
    and `test_gate_open_expired_overdue`: the messages equal the four literal strings above. `legal_reference.kind == "legal"`,
    `legal_reference.due` is the day before `a.due`, `a.kind == "contractual"` still, and
    `legal_reference.flags` equals the stub's flags.
  - `test_only_j120_alert_carries_legal_reference`: with the gate open, a lot with a J60 checkpoint
    and the art. 72 alert in the window gets `legal_reference is None` on those alerts.
  - `test_legal_date_raises_no_alert`: with the gate open, a lot whose legal date is today and whose
    J120 is tomorrow yields exactly one offer-validity alert: milestone `j120`, level `reminder`,
    `days_left` 1.
  - `app/tests/test_api.py:101` uses `startswith(...)` and keeps passing. Add an assertion that the
    J120 alert JSON has the key `legal_reference` (null while the catalogue is uncited). This test
    is `afi_data`.
- **Done when:** `$VENV/bin/pytest modules/proc_contracts app -rs` and `$VENV/bin/lint-imports`
  (from `platform/`) are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency between them, and disjoint files (`proc_rules` and the YAML against `proc_importers`). U2 uses `j120_milestones().value`, which U1 leaves unchanged. The test environment is provided outside the worktree and read-only to both. |
| 2 | U3 | Needs `legal_offer_validity` from U1's contract |

## Test strategy

- The spec (this plan and the issue), the tests and the code stay independent. Expected dates are
  hand-computed literals (leap day, year end), not re-derived with the implementation's arithmetic.
- From `platform/`: `$VENV/bin/lint-imports` and `$VENV/bin/pytest -rs`, with
  `VENV=/home/yager/.cache/afi-venvs/issue-45-j120-rule-afi-formula`. The baseline on this
  worktree is green, with 3 import contracts kept.
- Without AFI's data (CI, the implementers' machines), the synthetic-workbook tests in U2 cover the
  comparison logic. They include:
  - the off-by-one that would reveal a 120/121 confusion;
  - the `J120` / `J120 − 45` header collision;
  - inherited lot rows;
  - AFI dates on rows where we have no opening.
- With AFI's data (the data owner's machine), three `afi_data` tests close the loop:
  - the new `test_our_j_dates_equal_afi_tracking_table`, which is the issue's "Done when";
  - the existing `test_raw_reimport_matches_committed_clean`, which shows the refactor changed
    nothing;
  - `test_milestones_match_afi_sheet_for_all_lots`.

  CI skips these. Someone holding the data must run them once before the issue is closed. The
  close message records pass or fail without any data values.
- The open gate is tested with a stubbed rule that carries a synthetic citation. Per the scope
  decision, the closed gate is the delivered behaviour of #45. Opening it with a real citation,
  and testing that citation, belongs to #73.

## Edge cases

- Opening at any time of day: rule dates ignore the time, and the importer keeps it on stored
  datetimes.
- Leap year: opening 2027-11-01 puts the legal date on 29 February 2028 and J120 on 1 March.
- Year end: opening on 31 December.
- J120 due today: the message branch for `d == 0` carries the legal date when the gate is open.
- Lot without an opening (missing, unparseable, nothing to inherit): no J-dates and no alert. In
  the comparison it is silent only if AFI's J-cells are empty too; an AFI date there is a
  disagreement.
- A sheet row that `main` skips but where AFI has a J-date is reported as a disagreement.
- Lot rows that inherit the tender's opening (`SHARED_DATES`) are compared with that inherited
  opening, exactly as `main` computes them.
- An AFI cell that is empty or a 1900 placeholder counts as `"empty"`. It is a disagreement
  wherever we have a date, and silent only where we have none either.
- An AFI cell with a spreadsheet error (`#VALUE!`), text or a number counts as `"unparseable"`,
  and so does our own unparseable or overflowing opening. Either is always reported, even when the
  other side is empty.
- AFI's sheet saved without cached formula values (`data_only=True` returns `None`): every row
  disagrees, so the test fails loudly.
- A header present twice, absent, or present only as `J120 − 45`: an `AfiComparisonError` naming letters
  only, never a guess.
- Legal rule with `status: active` but no article or version: not citable, nothing is shown, and
  the `citation_missing` flag is set.

## Project rules

- **Numbers from code.** Both dates are pure calendar arithmetic in `proc_rules` from catalogue
  values. No model is involved anywhere in this change.
- **Humans decide.** Alerts inform only. No notification, approval or other action is added.
- **Data protection.** No model call is added. Tests use synthetic dates and workbooks. The
  `afi_data` test goes through `afi_mismatch_keys`. That function reduces the mismatches to
  (row, milestone) pairs and turns every exception into a safe message: an `AfiComparisonError`'s
  own text, or just the type name for any other exception. The test fails through
  `pytest.fail(..., pytrace=False)`, so neither assertion rewriting, a traceback nor
  `--showlocals` prints AFI dates or cell text. Nothing from `data/` enters the repository.
- **Citations and labels.** J120 stays `contractual`, with AFI's tracking-sheet formula as its
  source. The 120 days is `legal`. It can reach a user only with its article and version, behind
  the `citable` gate, and in #45 the gate stays closed. Its `to_confirm` status and
  `citation_missing` flag travel on the `RuleResult`. No README text, catalogue `source` string or
  message added by #45 states a legal period without its article and version.
- **Module boundaries.** `proc_importers` and `proc_contracts` reach `proc_rules` only through
  `modules.proc_rules.contract`, which import-linter allows (`platform/pyproject.toml:64`).
- **Languages.** The alert message is French, as every alert message is today
  (`contract.py:189`, "French, for the screens"). No alert has Arabic text yet; that is out of
  scope here and belongs with the screens.

## Interaction surface

- `j120_milestones` consumers: `proc_contracts/service.py:103` (the opening event) and `:186`
  (alerts), plus `proc_rules/tests/test_rules.py`. Its `value` is unchanged. Only `formula`
  (identical text today) and `details` change.
- `Alert` consumers:
  - `proc_contracts/adapters/http.py:20-30` (`/alerts` and `/tenders/{n}/alerts`,
    `response_model=list[Alert]`): the new optional field appears in the JSON, null today;
  - `platform/app/cli.py:38-39` prints `message`, which is unchanged while the gate is closed and
    carries the citation when it is open;
  - `app/tests/test_api.py:95-104`.

  No consumer in `insights`, `proc_or`, `demo.py` or `web/`.
- Importer: `proc_importers/service.py:20-34` writes the clean JSON from the adapter, and its
  values are unchanged by construction. `data/rassed/scripts/import_tracking.py` keeps its own copy:
  it is the untouched prototype, outside the platform.
- `TenderLot` and `proc_contracts/adapters/sql.py`: not changed, so no schema change or migration.
- `proc_or` (`risk.py:40,81` and `service.py:178,194`) reads the stored `lot.j120`, which is
  unchanged.
- `insights` (`contract.py:19`, a stub) and the dashboard #74 will call
  `proc_rules.legal_offer_validity` through the contract for the 120-day dial. They must honour
  `details["citable"]` the same way, which should be noted on #74. Nothing to change now.
- `README.md`: not touched. Its existing J120 text (around line 181, "ouverture + 121 jours")
  stays accurate.
- Events and jobs: the daily worker job lists alerts and gets the new field for free.
- Roles and screens: none added.

## Risks and open questions

- Resolved by the scope decision: the question of which decree article and which consolidated
  version set the 120 days, and the showing of the legal date, moved to #73. #45 closes with the
  gate closed. #73 fills `article`, `version` and `status: active` in `rules_draft.yaml`, a
  catalogue edit with no code change.
- Non-blocking: **do AFI's J-column headers read exactly `J60`, `J90`, `J120` and `J120 − 45`?**
  The detection assumes so, with an exact match after normalisation. If not, the `afi_data` test
  fails with "J120 column not found", and the fix (another accepted spelling, or an explicit column
  letter) needs someone holding the file.
- Non-blocking: AFI's formula columns hold cached values only if the file was last saved by a
  program that stores them. If they are empty, the test fails loudly, and the data owner re-saves
  the file in Excel.
- Risk: the "Done when" can only be proven on a machine with AFI's data, which neither CI nor the
  implementers have. Mitigation: the synthetic tests cover the logic, and closing the issue
  requires the data owner's `afi_data` run.
- Open blocker issues: none (#45 lists no "Blocked by"). This issue blocks #74.

## Verification

1. From `platform/`: `$VENV/bin/lint-imports` and `$VENV/bin/pytest -rs`. The CI equivalent is
   `.github/workflows/tests.yml`.
2. On the data machine, run
   `pytest -rs -m afi_data modules/proc_importers modules/proc_rules app`. It must show
   `test_our_j_dates_equal_afi_tracking_table` as passed, not skipped. Then run
   `rassed alerts --as-of <a date near a lot's J120>`. Its output is unchanged while the legal rule
   is uncited.
3. (For #73, not this issue.) Once the citation is filled, the same command prints the J120 line
   with the legal date, its article and its version, one day before J120.
4. Signs of a regression after merge:
   - `test_raw_reimport_matches_committed_clean` fails: the importer refactor changed stored dates;
   - an alert level test fails: the legal date leaked into the alert ladder;
   - a message test fails while the gate is closed: uncited text leaked into the output.

## Out of scope

- **Showing the legal 120-day date to users, moved to #73 by the decision-maker's ruling**
  (recorded on #45 and #73). This covers finding and confirming the article and version, filling
  them in the catalogue, and setting the rule `active`, which opens the gate. #45 ships the
  computed reference hidden by default; that is a scope decision, not an undelivered behaviour.
- Any README or documentation text about the legal period. It is written with its citation, in
  #73.
- Showing the legal date on screens and in insights (#74, R1-11/R1-17), and Arabic alert text.
- Storing a legal date on `TenderLot` or in the database.
- Per-tender offer-validity periods read from each tender's documents. The existing
  `validity_to_confirm_per_tender` flag stays.
- Changing `data/rassed/scripts/import_tracking.py`.

## Design review

The audit and the red team ran on Codex (`gpt-6.1-sol`, effort `max`, read-only). Both returned
**DO NOT IMPLEMENT** on the first plan.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - *Blocker, raised by both: the legal 120 days was shown to users without its article and
    version.* Accepted. `to_confirm` is a status, not a citation. The legal rule now has explicit
    `article` and `version` fields (null), and `legal_offer_validity` exposes `citable` and a
    `citation_missing` flag. Alerts attach the legal date, with its article and version in both the
    structured field and the French message, only when the rule is citable. With today's catalogue
    nothing legal is shown and messages are unchanged. The audit also noted that the CLI showed only
    the contractual rule's status; that is moot now, because the legal text appears only with its
    citation.
  - *Major, raised by both: the `afi_data` failure output could expose AFI dates through assertion
    rewriting.* Accepted. The test reduces the mismatches to (row, milestone) pairs inside a
    comprehension and fails through `pytest.fail(..., pytrace=False)`. No local variable holds a
    date. Exception messages carry letters and counts only, and a new test checks that.
  - *Header regex: `J120` matched inside `J120 − 45`.* The audit rated it minor, the red team
    major. Accepted. Detection is now an exact match on normalised header text, with
    `J120-45` mapped to `j120_minus_45`. New tests: both headers present, and the checkpoint
    header alone is not taken as J120.
  - *Minor (audit): the due-day message was untested.* Accepted.
    `test_gate_open_due_today` asserts the full `d == 0` message.
  - *Minor (audit): flags were promised on `LegalReference` but the model had none.* Accepted.
    `LegalReference` now has `flags`, plus `article` and `version`, and a test asserts the flags
    are carried over.
  - *Note (audit): read sets were not enumerated.* Accepted. Each unit now has a "Read first" list,
    and every unit stays under the read limit.
  - *Note (both): pytest and lint-imports were unavailable.* Round 1 had U1 install the dev
    extras. That was superseded in round 2 (see below).
- **Raised and rejected:** none.

### Round 2

Codex (`gpt-6.1-sol`, effort `max`) returned **DO NOT IMPLEMENT** twice: once from the audit and
once from the red team.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Resolved by the decision-maker's ruling:**
  - *Blocker, raised by both: the legal display never ships.* Both reports flagged that no unit
    obtains the citation, so "legal 120 days shown beside it" stays undelivered. The
    decision-maker ruled, recorded on #45 and #73, that showing the legal date moves to #73. #45
    delivers one source for the offsets, the AFI comparison, and the computed reference hidden
    until cited. The ruling is now stated in the header, Context, Approach, Out of scope and Risks.
- **Raised and fixed:**
  - *Major (red team): the README sentence stated a legal period without its article and version.*
    Accepted. `README.md` is removed from U1's files. The catalogue `source` string no longer names
    a period, and the plan states that nothing in #45 does.
  - *Major (audit): a shared setup step sat inside wave 1.* U1 installed into a virtualenv that U2
    used concurrently. Resolved by the pipeline change: the test environment now lives outside the
    worktree at `/home/yager/.cache/afi-venvs/issue-45-j120-rule-afi-formula`. Every install step
    and every `.venv` reference is removed, and all commands use `$VENV/bin/pytest` and
    `$VENV/bin/lint-imports`.
  - *Major (audit): no test covered inherited lot rows.* Accepted. The helper explicitly includes
    the `SHARED_DATES` inheritance (`tracking_xlsx.py:133-138`). New test:
    `test_compare_checks_inherited_lot_rows` (wrong AFI date on a lot row that inherits its
    opening gives one disagreement).
  - *Major (red team): rows without an opening hid discrepancies.* Accepted. The comparison now
    walks every sheet row from `FIRST_ROW` to `LAST_ROW`. A pair is skipped only when both sides
    are empty. An AFI date with no opening on our side, or on a row `main` skips, is a
    disagreement. New tests: `test_compare_flags_afi_date_without_our_opening` and
    `test_compare_flags_afi_date_on_skipped_row`.
  - *Minor (audit): the expired-message spec conflicted with the escalation suffix.* Accepted. The
    spec now says the only change is the inserted fragment, so the escalation suffix stays. It
    gives four literal strings (before, due today, expired with escalation, expired with overdue)
    derived from `AS_OF` = 2026-11-27 and the existing fixtures.
- **Raised and rejected:** none.
- **Could not be checked:**
  - AFI's actual headers, cached formula values and date agreement: the data is not on this
    machine, and the data owner's `afi_data` run covers it.
  - The legal article and version: they are not in the repository and are now in #73's scope.

### Round 3 (final)

Codex (`gpt-6.1-sol`, effort `max`) ran a final audit and red team. Both returned
**SOUND WITH FIXES**, with no blocker. The plan is now **Approved**.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *Minor (audit): exact formula preservation had no assertion.* `test_rules.py:21` only checks
    that the formula contains "121". Accepted. New `test_j120_formula_text_is_exact` asserts the
    full string, including its order.
  - *Minor (audit): the overdue expected string was incomplete ("...").* Accepted. It is now a
    complete literal for a lot `AO 14` opened 122 days before `AS_OF`.
  - *Major (red team): malformed rows could pass falsely.* An unparseable opening next to `#VALUE!`
    became (None, None) and was skipped. Accepted. The comparator now classifies each side as a
    date, `"empty"` or `"unparseable"`. A pair is skipped only when both are `"empty"`, and a 1900
    placeholder counts as `"empty"`, as `parse_date` already treats it. `"unparseable"` on either
    side is always reported. New tests: `test_compare_flags_spreadsheet_error_cells` and
    `test_compare_treats_1900_placeholder_as_empty`.
  - *Major (red team): exceptions bypassed redaction.* The reduction protected only a successful
    return. Accepted. A new `AfiComparisonError` class carries only safe messages, and
    `afi_mismatch_keys` in `tracking_xlsx.py` catches every exception. It returns either that safe
    message or the type name, and never re-raises or chains. The comparator also catches
    `OverflowError` per row and treats it as `"unparseable"`. New tests:
    `test_compare_survives_overflowing_opening` and `test_afi_failure_output_is_redacted`.
  - *Minor (red team): blank citations opened the gate.* Accepted. `article` and `version` are
    stripped, and blank counts as missing. The citable test now covers `"   "` and `""`.
- **Raised and rejected:** none.
- **File lists and waves:** unchanged. `AfiComparisonError` and `afi_mismatch_keys` live in
  `tracking_xlsx.py`, already U2's file.
