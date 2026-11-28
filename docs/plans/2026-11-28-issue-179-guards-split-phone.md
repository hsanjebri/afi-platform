# Guards: redact a phone number split by commas or pipes

- **Issue:** #179
- **Status:** Draft
- **Kind / product:** foundations · platform (bug)
- **Modules touched:** `platform/modules/guards`, `platform/modules/dalila_sources` (one constant)
- **Plan item:** none (follow-up found while building #29)
- **Base:** `origin/main` at `0e81573`
- **Date:** 2026-11-28

## Context

`guards.redact_personal_data` is the privacy layer every model call goes through: the inference pre-flight,
the Dalila semantic payload, the Dalila document indexer and the Rassed publication summary all call it
before text leaves the platform. It recognises a Tunisian phone number written as digit groups `2-3-3`
when the groups are separated by spaces, tabs, newlines, dots, slashes or hyphens, but not when they are
separated by a comma or a pipe. Text built by joining short fields (labels, table cells, CSV-like rows)
with `", "` or `" | "` can therefore carry a phone number past redaction and into a model call.

The issue asks that digit groups that together form a phone number, in the formats guards already accepts,
be redacted whatever the separator among space, tab, newline, comma (with or without a space), pipe, slash,
dot and hyphen, with false positives on ordinary number lists bounded and tested, and with timing inside
the module's existing bound for dense numeric input.

The trade-off is real in both directions. Procurement text is full of numbers (quantities, years, lot and
article numbers, dates, amounts), and treating every comma list as one number would turn most of them into
national-ID findings. Missing a split phone leaks personal data. This plan widens the separator set for the
phone shapes only, keeps every other numeric rule exactly as it is, and pins both sides with tests.

## Current state

Paths are relative to `platform/`.

- `modules/guards/contract.py:221`: `redact_personal_data(text, known_names) -> RedactionResult`, a thin
  wrapper over `service.redact_personal_data` (`modules/guards/service.py:136`), which calls
  `scanner.redact`. `scanner.redact` runs `detectors.detect(..., pattern_kinds=PERSONAL_KINDS)` up to
  three passes until no span remains, and splices `[PHONE]` and the other tokens in at original offsets.
- `modules/guards/scanner.py`: `scan()` calls the same `detectors.detect`, so a detection change affects
  redaction and the outbound scan together. There is no separate phone regex anywhere.
- `modules/guards/text.py:157-159`: digit groups are `[0-9]+`, and two adjacent groups join into one
  "digit run" only when the text between them fullmatches
  `_GAP = re.compile(r"(?: ++|[-./_()]){1,3}")`, one to three separators among space run, `-`, `.`, `/`,
  `_`, `(`, `)`. Comma, semicolon, pipe and the Arabic comma `،` (U+060C) are not in it.
- `modules/guards/text.py:70-79`: normalisation maps every whitespace character (tab, newline, NBSP) to
  `" "` and every dash (category Pd, U+2212) to `"-"`. This is why `25\t555\n777` is caught today. Commas
  and pipes pass through unchanged; NFKC maps the fullwidth comma and fullwidth vertical line to `,` and
  `|`.
- `modules/guards/text.py:162-184`: `digit_runs` builds one `DigitRun(digits, groups, plus_before,
  written, start, end)` per maximal run in one linear pass; `plus_before` is a `+` within the 3
  characters before the first group (`text.py:44,170`).
- `modules/guards/detectors.py:235-250`: `_identifier` classifies a whole run. After the date and
  legal-text-number exemptions (`_is_date_run`, `detectors.py:173`; `_is_text_number`,
  `detectors.py:225`) the phone shapes are:
  - `(run.plus_before or d.startswith("00")) and 10 <= size <= 15` (`detectors.py:241`);
  - `size == 11 and d.startswith("216")`;
  - `size == 8 and d[0] in "23456789" and run.groups == (2, 3, 3)`.
  Then 7 digits plus a letter is `rne`, and any other run of 8 or more digits is `cin`.
- `modules/guards/detectors.py:100-145`: `detect` computes runs, their normalised `starts` and `ends`,
  runs `_amounts` first (`detectors.py:122`) and skips every run attached to an amount
  (`detectors.py:125`), so `25 555 777 DT` is an amount, not a phone. A phone with a `+` has its span
  extended left to the `+` (`detectors.py:132-134`). Spans are mapped back with `to_original`.
- `modules/guards/detectors.py:29-31`: `FINDING_ORDER` ranks `cin` before `phone`; `resolve`
  (`detectors.py:82`) merges overlapping or touching spans and keeps the best-ranked kind.
- `modules/guards/detectors.py:41`: the amount grower treats `,` as a grouping separator only when no
  space follows; `test_comma_followed_by_space_is_a_list_separator` (`tests/test_detectors.py:408`)
  pins `"1, 2, 3 DT"` to the single amount `"3 DT"`.
- `modules/guards/README.md:97` documents the phone rule in French.
- Timing: `modules/guards/tests/timing.py:13-14,31-39`, `bounded(label)` fails when a case takes more
  than `MULTIPLE = 60` times a reference normalisation of 200,000 characters (thread time) or more than
  `HARD_LIMIT_S = 5` seconds. `tests/test_detectors.py:346` `test_worst_case_inputs_are_bounded` runs
  200,000-character dense cases (`"1 "`, `"1-"`, `"1"*n`, dense amounts) through `detect`;
  `tests/test_detectors.py:420` runs `"1," * 99_000 + "1 DT"`.
- Existing negatives that must keep passing: `tests/test_detectors.py:107-110`
  (`"articles 12, 13, 14, 15"`, `"1,2,3,4,5,6,7,8,9"`, `"0,0,0,0,0,0,0,0"` give no finding), the date
  exemptions near `tests/test_detectors.py:120`, `tests/test_redaction.py:122` (`"Montant 5 000 DT"`
  unchanged), `tests/test_pseudonyms.py:286` (`"Lots 1, 2, 3 DT."`).
- `modules/dalila_sources/indexing.py:21`: `REDACTION_SCHEME = "guards.redact_personal_data/2"` is part
  of each indexed document's fingerprint (`indexing.py:171-172`), so a change of redaction behaviour is
  meant to bump it and make stored chunks re-index. `tests/test_indexing.py:493` asserts the literal.

**What does not exist**

- No separator class for lists: comma, semicolon, pipe and `،` end a digit run.
- No phone context keywords (`tel`, `GSM`, `هاتف`); detection is shape only.
- No precision/recall or false-positive fixture for guards; nothing under `eval/` exercises guards.
  (`eval/README.md` describes the evaluation loader's own grouped-number refusal in `app/evaluation`,
  which does not call guards.)
- No dense timing case for `", "`, `" | "`, `";"` or `"،"` input, and no dense-numeric timing test of
  `scanner.redact` itself.
- No caller in the code joins fields with `", "` or `" | "` before redacting today (the joins found are
  `" "`, `""` and `"\n"`). Checked on this base by running `detect`: `"25, 555, 777"` and
  `"25,555,777"` give no finding, `"25, 555, 777 DT"` gives only the amount `"777 DT"`, and
  `"25 / 555 / 777"`, `"25 - 555 - 777"` are already phones. Document text passed by `dalila_sources` and `proc_watch` contains tables
  and lists, and the issue is about any future caller doing so.
- No stub in this path: everything named above is implemented.

## Approach

Keep `digit_runs` and every existing rule unchanged, and add one phone-only pass over **lists of runs**.

1. **List gap.** In `detectors.py`, a new possessive regex
   `_LIST_GAP = re.compile(r" *+[,;|،] *+")`: exactly one list separator (comma, semicolon, pipe,
   Arabic comma), with optional spaces on either side. Because whitespace is already folded to `" "` and
   tabs and newlines are whitespace, `"25,\n555"` qualifies. Space, dot, slash and hyphen need nothing:
   they are already in `_GAP`, so `"25 / 555 / 777"` and `"25 - 555 - 777"` are one run today (tests
   below pin that).
2. **List of runs.** Two consecutive runs `i` and `i+1` belong to the same list when the normalised text
   between `ends[i]` and `starts[i+1]` fullmatches `_LIST_GAP`. A list is a maximal chain of at least two
   such runs. Its groups are the concatenation of its runs' groups, its digits the concatenation of their
   digits, its `plus_before` that of its first run.
3. **List phone rule.** A list is a phone when all of these hold:
   - no run in it is attached to an amount, and none is a date run or a legal text number (the same
     exemptions `_identifier` applies, checked per run);
   - it has at most `_LIST_MAX_GROUPS = 6` groups in total;
   - its digits match one of the existing phone shapes, with one tightening for the `00` prefix:
     - the first run has `plus_before` and the total is 10 to 15 digits; or the first **group** itself
       starts with `00` (at least two digits written together) and the total is 10 to 15 digits;
     - 11 digits starting with `216`;
     - 8 digits, first digit 2 to 9, groups exactly `(2, 3, 3)`.
   The span runs from the first run's start (extended left to the `+` exactly as `detect` does today) to
   the last run's end, so the separators inside are replaced too: `"25, 555, 777"` becomes `"[PHONE]"`.
4. **Additive only.** The pass appends `("phone", a, b)` spans to the existing list; it never removes or
   reclassifies a per-run detection. A run inside a list that is itself a phone, CIN or RNE today is still
   reported; `resolve` merges overlaps exactly as now (a CIN inside a list phone stays `[CIN]`).
5. **Whole list only.** The rule applies to the whole maximal list, the same way `_identifier` applies to
   the whole run. `"12, 25, 555, 777"` is not a phone. Windowing inside a list would redact any three
   consecutive table cells of sizes 2, 3 and 3, which is frequent in quantity tables; that cost is not
   taken here (see Risks).
6. **Docs and scheme.** `README.md:97` gains the list rule in French. `dalila_sources` bumps
   `REDACTION_SCHEME` to `"guards.redact_personal_data/3"` so documents indexed under the old rule are
   re-redacted on the next sync.

**Why these constraints, measured against the issue's negatives**

- Lists of years (`2024, 2025, 2026`): groups of 4, never `(2,3,3)`, never `216…` with 11 digits, never
  `00…`/`+` (a year never starts with `00`). Not a phone.
- Quantity lists starting with 1 or 0 (`10, 200, 300`): the 8-digit shape needs a first digit 2 to 9.
- A row of zeros in a table (`0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0`): would match "starts with `00`, 10
  digits" if `00` were read across groups. The tightening (first group must start with `00`) and the
  six-group cap both stop it.
- A signed variation list (`+5, 3, 2, 1, 4, 6, 7, 8, 9, 0`): 10 groups, over the cap.
- The accepted false positive: a list of exactly three numbers of 2, 3 and 3 digits whose first digit is 2
  to 9 (`25, 120, 300`), and the comma-grouped number `25,555,777` without a currency. Both are the same
  shape guards already redacts when written with spaces (`25 555 777`, which is also French thousands
  grouping), so the widening keeps the existing policy rather than creating a new one.

**Rejected:** adding `,` and `|` to `_GAP`. Every comma list would become one run, and any list of 8 or more
digits in total (`"articles 12, 13, 14, 15"`, `"2024, 2025"`) would become a `cin` finding, breaking
`tests/test_detectors.py:107` and making the outbound scan flag most procurement tables.

**Rules this change guarantees, each with its test**

- R1. A phone shape split by any one of the issue's separators (and `;`, `،`) is redacted to a single
  `[PHONE]`: `test_list_phone_is_redacted_whatever_the_separator`.
- R2. A list whose whole content is not a phone shape produces no finding (no `cin`, no `phone`):
  `test_number_lists_are_not_phones`, and the existing `test_comma_list_is_not_an_identifier`.
- R3. Per-run detections are never removed by the list pass:
  `test_list_pass_keeps_per_run_detections`.
- R4. `detect`, `scanner.redact` and `scanner.scan` stay within the existing `bounded` limit
  (`MULTIPLE = 60`, `HARD_LIMIT_S = 5`, unchanged) on 200,000-character dense list input:
  `test_worst_case_inputs_are_bounded` (new cases), `test_dense_list_input_is_redacted_within_bound`,
  `test_dense_list_inputs_are_bounded` in `test_scanner.py`.
- R5. Redaction stays idempotent on list phones (re-redacting the output changes nothing and finds no
  personal data): `test_list_phone_redaction_is_idempotent`.

## Work units

### U1: list-of-runs phone rule in guards

- **Module:** `platform/modules/guards`
- **Depends on:** none
- **Files:** `platform/modules/guards/detectors.py`, `platform/modules/guards/README.md`,
  `platform/modules/guards/tests/test_detectors.py`, `platform/modules/guards/tests/test_redaction.py`,
  `platform/modules/guards/tests/test_scanner.py`. Exhaustive. Do not edit `text.py`,
  `tests/timing.py`, `contract.py` or any file outside `modules/guards`.
- **Change:**
  - In `detectors.py`, add `_LIST_GAP = re.compile(r" *+[,;|،] *+")` and
    `_LIST_MAX_GROUPS = 6` near the other module constants, each with a one-line `# to_confirm:` comment
    in the style of `detectors.py:240`.
  - Add `_list_phones(s, runs, starts, ends, attached) -> list[tuple[int, int]]` returning normalised
    `(start, end)` spans. One linear pass over `range(len(runs) - 1)`: extend the current chain while
    `_LIST_GAP.fullmatch(s, ends[i], starts[i + 1])`; when a chain of two or more runs closes, test it with
    the rule in Approach step 3 and append its span. Keep the group count incrementally and stop
    accumulating groups past the cap (the chain still has to be walked to its end, but nothing per chain
    may be quadratic). Reuse `_is_date_run(run.written)` and `_is_text_number(s, run, starts[j])` for the
    per-run exemptions. The `+` extension uses the same `s.rfind("+", max(0, start - _MAX_GAP), start)` as
    `detect`.
  - In `detect`, after the per-run loop (`detectors.py:124-136`) and before emails, extend `spans` with
    `("phone", a, b)` for each list phone. Nothing else in `detect` changes.
  - Replace the comment at `detectors.py:240` only if needed to mention that list phones are handled in
    `_list_phones`; keep the per-run rule untouched.
  - `README.md:97`: add, in French, that the same shapes are recognised across a list of numbers separated
    by a comma, a semicolon, a pipe or an Arabic comma (with or without spaces), on the whole list only, at
    most six groups, the `00` prefix written in the first group; and that a list that is not a phone shape
    produces nothing.
  - No issue numbers in code or comments. Synthetic values only (`25 555 777`, `99 000 000`, `+216`,
    `+33 6 12 34 56 78`); no real number or name.
- **Tests** (all fail before the change except the ones marked "already passes", which pin the
  boundary):
  - `tests/test_detectors.py::test_list_phone_is_redacted_whatever_the_separator`, parametrised, each
    asserting `found(text) == [("phone", text)]` (or the stated substring):
    `"25, 555, 777"`, `"25,555,777"`, `"25 , 555 , 777"`, `"25 | 555 | 777"`, `"25|555|777"`,
    `"25; 555; 777"`, `"25،555،777"`, `"25， 555， 777"` (fullwidth comma), `"25,\n555,\n777"`,
    `"25,\t555,\t777"`, mixed `"25, 555 777"`, Arabic-Indic digits with the Arabic comma
    `"٢٥، ٥٥٥، ٧٧٧"`, prefixed `"+216, 25, 555, 777"`, `"+216 | 25 | 555 | 777"`,
    `"00216, 25, 555, 777"`, `"216, 25, 555, 777"`, foreign `"+33 | 6 | 12 | 34 | 56 | 78"`.
  - `tests/test_detectors.py::test_spaced_slash_dot_hyphen_groups_are_phones` (already passes; pins the
    issue's other separators): `"25 / 555 / 777"`, `"25/555/777"`, `"25.555.777"`, `"25 - 555 - 777"`,
    `"25\t555\t777"`, `"25\n555\n777"`.
  - `tests/test_detectors.py::test_number_lists_are_not_phones`, each asserting `kinds(text) == []`:
    `"2024, 2025, 2026"`, `"2024 | 2025 | 2026 | 2027"`, `"10, 200, 300"`, `"12, 300, 4500"`,
    `"5, 10, 15, 20, 25, 30"`, `"0, 0, 0, 0, 0, 0, 0, 0, 0, 0"`, `"0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0"`,
    `"+5, 3, 2, 1, 4, 6, 7, 8, 9, 0"`, `"27/11/2026, 28/11/2026"`, `"25, 555"`, `"25, 555, 777, 888"`,
    and the documented whole-list boundary `"12, 25, 555, 777"`.
  - `tests/test_detectors.py::test_list_with_an_amount_is_not_a_phone`:
    `found("25, 555, 777 DT") == [("amount", "777 DT")]` (amount precedence, as for `25 555 777 DT`).
  - `tests/test_detectors.py::test_list_pass_keeps_per_run_detections`:
    `"25 555 777, 26 555 777"` gives two `phone` findings (one per run);
    `"+216, 12345678"` still contains a `cin` finding, and `resolve(..., FINDING_ORDER)` gives one
    merged `cin`.
  - `tests/test_detectors.py::test_placeholders_are_inert_in_lists`: `kinds("[PHONE], [PHONE] | [CIN]")
    == []`.
  - `tests/test_detectors.py::test_worst_case_inputs_are_bounded`: add cases, each at most 200,000
    characters, `"1, " * (size // 3)`, `"1," * (size // 2)`, `"1 | " * (size // 4)`, `"1;" * (size // 2)`,
    `"1،" * (size // 2)`, `"25, 555, 777, " * (size // 14)`, `"25 | 555 | 777 x " * (size // 17)`, and a
    wide gap `("1" + " " * 999 + "," + " " * 999) * (size // 2000)`. The existing `bounded` and the
    existing limits are used as they are.
  - `tests/test_redaction.py::test_list_phone_is_redacted`: `scanner.redact("Tel 25, 555, 777.")` gives
    text `"Tel [PHONE]."` and `removed == {"phone": 1}`; `"Contact | +216 | 25 | 555 | 777 |"` gives
    `"Contact | [PHONE] |"`.
  - `tests/test_redaction.py::test_number_list_is_not_redacted`: `"Quantités : 2024, 2025, 2026 ; lots
    10, 200, 300."` is returned unchanged with `removed == {}`.
  - `tests/test_redaction.py::test_list_phone_redaction_is_idempotent`: redacting the redacted output of
    `"25 | 555 | 777 et 99, 000, 000"` (two list phones, first pass `removed == {"phone": 2}`) changes
    nothing and gives `removed == {}`.
  - `tests/test_redaction.py::test_dense_list_input_is_redacted_within_bound`: under `bounded(...)`,
    `scanner.redact("25 | 555 | 777 x " * 11_000)` returns a text with exactly 11,000 `[PHONE]` tokens
    and no digit.
  - `tests/test_scanner.py::test_list_phone_is_a_personal_finding`: `scanner.scan` on
    `"Tel 25 | 555 | 777"` reports the `phone` finding with the personal-data reason, using the request
    helper the file already uses.
  - `tests/test_scanner.py::test_dense_list_inputs_are_bounded`: `scanner.scan` under `bounded` on
    `"1, " * 60_000`, `"1 | " * 45_000` and `"25, 555, 777 x " * 12_000`.
- **Done when:** `cd platform && pytest modules/guards -rs` is green with no skip, and
  `cd platform && lint-imports` passes.

### U2: bump the Dalila indexing redaction scheme

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none (a string constant; it does not import U1's code, and its tests do not rely on the
  new rule)
- **Files:** `platform/modules/dalila_sources/indexing.py`,
  `platform/modules/dalila_sources/tests/test_indexing.py`. Exhaustive.
- **Change:** `indexing.py:21` becomes `REDACTION_SCHEME = "guards.redact_personal_data/3"`; the literal
  assertion at `tests/test_indexing.py:493` follows. Nothing else.
- **Tests:** `tests/test_indexing.py` (the fingerprint test around line 478) asserts the new literal;
  it fails before the change and passes after. The rest of the file must stay green.
- **Done when:** `cd platform && pytest modules/dalila_sources -rs` is green with no skip other than
  `afi_data` / `dalila_dump` ones.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency edge; different modules, no shared file |

## Test strategy

- The issue's spec is the separator list and the two-sided test requirement. The positive table (R1),
  the negative table (R2) and the timing cases (R4) are written from the issue's words, not from the
  implementation; the whole-list boundary (`"12, 25, 555, 777"`) and the `00`-in-first-group tightening
  are pinned explicitly so a later change to them is a visible decision.
- Commands, from `platform/`: `lint-imports`; `pytest modules/guards -rs`;
  `pytest modules/dalila_sources modules/dalila_semantic modules/inference modules/proc_watch -rs`;
  `pytest app/tests/test_dalila_semantic_traces.py -rs`; then the full `pytest -rs` with
  `AFI_TESTS_FORBID_SKIPS=1` as CI runs it.
- No test needs AFI's data. All values are invented and obviously synthetic.
- Timing: the existing `bounded` helper and its limits (`MULTIPLE = 60`, `HARD_LIMIT_S = 5`) are reused
  unchanged; no new ratio is tuned on this machine, which is the lesson from the earlier 6x bound that
  failed on a GitHub runner.
- Not deterministic: nothing.

## Edge cases

- Empty text and a single run: no list, no change.
- Exactly two runs (`"25, 555"`), exactly six groups (`"+33 | 6 | 12 | 34 | 56 | 78"`, a phone) and seven
  groups (not a phone).
- 10 and 15 digits with a prefix (accepted), 9 and 16 (not).
- The `00` prefix split across groups (`"0, 0, 2, 1, 6, ..."`): not a phone; written together
  (`"00216, ..."`): a phone.
- A `+` more than 3 characters before the first group (`"+ , 25, 555, 777"` style) behaves as today:
  `plus_before` is false.
- A list touching a currency on either side: amount precedence, no list phone.
- A list containing a date run (`"27/11/2026, 25, 555"`): skipped.
- Two phones in one list (`"25, 555, 777, 26, 555, 777"`): 6 groups, 16 digits, not a phone shape; see
  Risks (each phone written with spaces inside would still be caught per run).
- Placeholder tokens next to separators stay inert, so redaction converges in two passes.
- The NFKC-expanding inputs already bounded in `tests/test_redaction.py:166` are unaffected (the list pass
  runs on the normalised text, after the size cap).

## Project rules

- **Numbers from code.** Not touched: no deadline, penalty, threshold or score is computed here.
- **Humans decide.** Not touched.
- **Data protection.** Strengthened: one more shape of personal data is removed before every model call.
  No model is called by guards; the change is pure code on the text.
- **Model calls through `inference`.** Not touched.
- **No cross-module import outside `contract.py`.** U1 stays inside `modules/guards`; U2 edits a constant
  inside `modules/dalila_sources`. `lint-imports` is part of both units' done-when.
- **Citations, languages.** Not touched; the README text is in French as the module's docs are.
- **No real data in tests.** All numbers are invented; the repository is public.

## Interaction surface

Callers of `redact_personal_data` and `scan_outbound` (all through `modules/guards/contract.py`):

- `modules/inference/protection.py:91,94,424,478`: the pre-flight redacts every source text, sums
  `removed` into `replaced`, scans the built payload. More `[PHONE]` tokens and a higher `replaced` count
  on texts that contain a list phone; its tests use a fake guards.
- `modules/dalila_semantic/textprep.py:66-68` and `service.py:14,27`: redact joined concept labels. The
  precedent test `tests/test_textprep.py:98-106` (pieces `"25"`, `"555"`, `"777"` joined with a space)
  still passes; `app/tests/test_dalila_semantic_traces.py:341` already forbids `25\W+555\W+777`, and its
  idempotency check at `:353` holds because placeholders are inert (R5).
- `modules/dalila_sources/indexing.py:99-161`: redacts document pieces and windows, and raises
  `RedactionUnsafe("boundary_finding")` when a removal touches a paragraph cut. A list phone spans more
  text than a run, so a list that straddles a cut now raises where it did not; that is the indexer's
  designed safe failure. U2 bumps the scheme so stored chunks are re-redacted. Its tests
  (`tests/test_indexing.py:63-80`, `tests/test_end_to_end.py:229`) use `"+216 20 123 456, CIN 12345678,"`:
  the text between the phone and the CIN is `", CIN "`, which does not fullmatch `_LIST_GAP`, so the two
  runs never form a list; today `detect` returns `phone '+216 20 123 456'` and `cin '12345678'` for it
  (checked on this base by running `detect`), and that is unchanged. The implementer of U1 runs these
  tests to confirm.
- `modules/proc_watch/summary.py:34`: redacts public publication text before the summary model call;
  tests inject the summariser.
- Downstream asserts on `[PHONE]` or `removed`: `modules/guards/tests/test_redaction.py:117`,
  `modules/guards/tests/test_scanner.py:111` (placeholder list), `modules/dalila_semantic/tests/test_sync.py:68`,
  the trace test above. None contains a list phone.
- Module boundaries: no contract signature, model, route, event, table or migration changes. Screens: none.
- Roles, jobs: none. Guards scans keep running on their own worker lane; the extra pass is linear.

## Risks and open questions

- Non-blocking: **whole list only.** A phone written as three cells inside a longer numeric row
  (`"12, 25, 555, 777"`) is not redacted. Windowing would catch it at the price of redacting any three
  consecutive cells sized 2, 3, 3 in quantity tables. Proceeding on whole-list, with the boundary pinned
  in `test_number_lists_are_not_phones`; a follow-up issue can revisit with a measured synthetic corpus.
- Non-blocking: **extra separators.** `;` (French CSV exports use it) and `،` (Arabic text) are added
  beyond the issue's list because they play the same role; drop them if the requester objects.
- Non-blocking: the evaluation loader's own grouped-number refusal (`app/evaluation`, described in
  `eval/README.md`) does not consider commas or pipes either. Out of scope here; worth a follow-up issue.
- Open blocker issues: none (the issue has no `Blocked by`).
- BLOCKING: none.

## Verification

1. From `platform/`: `lint-imports`; `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` (or the four CI shards).
2. Real path: start the stack, call any endpoint that goes through the inference pre-flight with a prompt
   containing `Tel 25 | 555 | 777`, and check the egress log records a phone redaction and that the
   provider-facing payload carries `[PHONE]`, not the digits.
3. After merge, a regression would show as `[PHONE]` appearing in place of ordinary quantity lists in
   assistant answers, or as `RedactionUnsafe("boundary_finding")` rates rising in Dalila indexing.

## Out of scope

- Windowed phone detection inside longer numeric lists (see Risks).
- Phone context keywords (`tel`, `GSM`, `هاتف`) as a scoring signal.
- Any change to `cin`, `rne`, amount or date rules, to `_GAP`, or to the timing helper.
- The evaluation loader's grouped-number rule.

## Design review

To be filled in after the Codex audit and red team.
