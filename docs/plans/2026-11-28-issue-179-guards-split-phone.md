# Guards: redact a phone number split by commas or pipes

- **Issue:** #179
- **Status:** Draft (revised after audit round 1)
- **Kind / product:** foundations · platform (bug)
- **Modules touched:** `platform/modules/guards`, `platform/modules/dalila_sources` (scheme constant and
  cut tests)
- **Plan item:** none (follow-up found while building #29)
- **Base:** `origin/main` at `59cc8fe`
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
national-ID findings. Missing a split phone leaks personal data. This plan finds phone-shaped **windows**
inside lists of numbers, keeps every other numeric rule exactly as it is, bounds each window in length so
the Dalila indexer's paragraph-cut check stays sound, and pins both sides with tests.

## Current state

Paths are relative to `platform/`. The guards and dalila_sources files are identical between the first
draft's base (`0e81573`) and `59cc8fe`, so the line numbers below hold.

- `modules/guards/contract.py:221`: `redact_personal_data(text, known_names) -> RedactionResult`, a thin
  wrapper over `service.redact_personal_data` (`modules/guards/service.py:136`), which calls
  `scanner.redact`. `scanner.redact` runs `detectors.detect(..., pattern_kinds=PERSONAL_KINDS)` up to
  three passes until no span remains, and splices `[PHONE]` and the other tokens in at original offsets.
- `modules/guards/scanner.py`: `scan()` calls the same `detectors.detect`, so a detection change affects
  redaction and the outbound scan together. There is no separate phone regex anywhere.
- `modules/guards/text.py:157-159`: digit groups are `[0-9]+`, and two adjacent groups join into one
  "digit run" only when the text between them fullmatches
  `_GAP = re.compile(r"(?: ++|[-./_()]){1,3}")`, one to three separators among space run (of any length),
  `-`, `.`, `/`, `_`, `(`, `)`. Comma, semicolon, pipe and the Arabic comma `،` (U+060C) are not in it.
- `modules/guards/text.py:70-79`: normalisation maps every whitespace character (tab, newline, NBSP) to
  `" "` and every dash (category Pd, U+2212) to `"-"`. This is why `25\t555\n777` is caught today. Commas
  and pipes pass through unchanged; NFKC maps the fullwidth comma and fullwidth vertical line to `,` and
  `|` (checked on this base: `normalise("25， 555｜777")` gives `"25, 555|777"`).
- `modules/guards/text.py:162-184`: `digit_runs` builds one `DigitRun(digits, groups, plus_before,
  written, start, end)` per maximal run in one linear pass; `start` and `end` are original offsets,
  `written` is the normalised slice; `plus_before` is a `+` within the 3 characters before the first
  group (`text.py:44,170`).
- `modules/guards/detectors.py:235-250`: `_identifier` classifies a whole run. After the date and
  legal-text-number exemptions (`_is_date_run`, `detectors.py:173`; `_is_text_number`,
  `detectors.py:225`) the phone shapes are:
  - `(run.plus_before or d.startswith("00")) and 10 <= size <= 15` (`detectors.py:241`), any number of
    groups;
  - `size == 11 and d.startswith("216")`;
  - `size == 8 and d[0] in "23456789" and run.groups == (2, 3, 3)`.
  Then 7 digits plus a letter is `rne`, and any other run of 8 or more digits is `cin`.
- `modules/guards/detectors.py:100-145`: `detect` computes runs, their normalised `starts` and `ends`
  (`detectors.py:119-120`), runs `_amounts` first (`detectors.py:122`) and skips every run attached to an
  amount (`detectors.py:125`), so `25 555 777 DT` is an amount, not a phone. A phone with a `+` has its
  span extended left to the `+` (`detectors.py:132-134`). Spans are mapped back with `to_original`.
- `modules/guards/detectors.py:29-31`: `FINDING_ORDER` ranks `cin` before `phone`; `resolve`
  (`detectors.py:82`) merges overlapping or touching spans and keeps the best-ranked kind.
- `modules/guards/detectors.py:41`: the amount grower treats `,` as a grouping separator only when no
  space follows; `test_comma_followed_by_space_is_a_list_separator` (`tests/test_detectors.py:408`)
  pins `"1, 2, 3 DT"` to the single amount `"3 DT"`.
- Checked on this base by running `detect`: `"25, 555, 777"` and `"25,555,777"` give no finding,
  `"25, 555, 777 DT"` gives only the amount `"777 DT"`, `"25 / 555 / 777"` and `"25 - 555 - 777"` are
  already phones, `"+216, 12345678"` gives only `cin '12345678'`.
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
- `modules/dalila_sources/indexing.py:98-165`: `GuardsRedactor.redact` cuts a document only at blank-line
  separators (`_SEPARATOR`, `indexing.py:24`: `\n[ \t\r]*\n(?:[ \t\r]*\n)*`) when a piece would pass
  200,000 characters, redacts each piece, then redacts the raw text 1,024 characters on each side of every
  cut (`BOUNDARY_WINDOW`, `indexing.py:104`) and raises `RedactionUnsafe("boundary_finding")` when a
  removal touches the cut. Its safety argument is written at `indexing.py:101-103`: "No span guards
  detects exceeds 320 characters". The cut tests live at `tests/test_indexing.py:87-150`
  (`_across_cut`, `_exact_paragraphs`, `CUT_CASES`, `test_identifier_across_a_cut_never_indexed`).
- `modules/dalila_sources/indexing.py:21`: `REDACTION_SCHEME = "guards.redact_personal_data/2"` is part
  of each indexed document's fingerprint (`indexing.py:171-172`), so a change of redaction behaviour bumps
  it and makes stored chunks re-index. `tests/test_indexing.py:493` asserts the literal.

**What does not exist**

- No separator class for lists: comma, semicolon, pipe and `،` end a digit run.
- No phone context keywords (`tel`, `GSM`, `هاتف`); detection is shape only.
- No year or zero-row exemption anywhere in guards; years are never phones today only because of their
  shape.
- No precision/recall or false-positive fixture for guards; nothing under `eval/` exercises guards.
  (`eval/README.md` describes the evaluation loader's own grouped-number refusal in `app/evaluation`,
  which does not call guards.)
- No dense timing case for `", "`, `" | "`, `";"` or `"،"` input, and no dense-numeric timing test of
  `scanner.redact` itself.
- No caller in the code joins fields with `", "` or `" | "` before redacting today (the joins found are
  `" "`, `""` and `"\n"`). Document text passed by `dalila_sources` and `proc_watch` contains tables and
  lists, and the issue is about any caller doing so.
- No stub in this path: everything named above is implemented.

## Approach

Keep `digit_runs`, `_identifier` and every existing rule unchanged, and add one phone-only pass over
**lists of runs**, which tests bounded **candidate windows** of digit groups against the phone shapes
guards already accepts.

### Definitions

All positions below are in the normalised text `s` that `detect` already builds, except where "original"
is said.

1. **List gap.** Two consecutive runs `i` and `i+1` are joined by a list gap when both hold:
   - the normalised text between them, `s[ends[i]:starts[i+1]]`, fullmatches
     `_LIST_GAP = re.compile(r" {0,3}[,;|،] {0,3}")`: exactly one list separator (comma, semicolon,
     pipe, Arabic comma) with at most three whitespace characters on each side (tabs and newlines are
     whitespace after normalisation);
   - the original text between them, `text[runs[i].end:runs[i+1].start]`, is at most
     `_LIST_GAP_MAX_CHARS = 16` characters long and contains at most one `"\n"`. This stops invisible
     characters (dropped by normalisation) from stretching a gap, and stops a list from crossing a blank
     line, which is a paragraph boundary.
2. **List.** A maximal chain of two or more runs joined by list gaps. Its groups `G_0 … G_{k-1}` are the
   `[0-9]+` matches inside its runs, in order, each with its normalised `(a, b)` and its run index. The gap
   between `G_t` and `G_{t+1}` is a *list gap* when they belong to different runs, a *run gap* otherwise.
3. **Candidate window.** Consecutive groups `G_t … G_{u-1}` of one list. Its digits are the concatenation
   of the groups' digits. It is a **list phone** when it matches a shape and passes every condition:
   - **Shapes** (the formats `_identifier` accepts, applied to the window):
     - *local*: exactly three groups of sizes `(2, 3, 3)`, first digit 2 to 9;
     - *prefixed*: 10 to 15 digits, and either a `+` within the 3 characters before `G_t`
       (`"+" in s[max(0, a_t - 3):a_t]`, the same window as `text.py:170`) or digits starting with `"00"`
       whose third digit is not `"0"` (no country code starts with 0);
     - *Tunisian*: exactly 11 digits starting with `"216"`.
   - **Conditions**, each checked on the window, not on the whole list:
     - it contains at least one list gap (windows inside a single run stay with `_identifier`, unchanged);
     - no group in it belongs to a run that is attached to an amount, is a date run, or is a legal text
       number (the exemptions `detect` and `_identifier` already apply, per run);
     - fewer than half of its groups are a lone `"0"` (zero rows in tables);
     - fewer than half of its groups are four-digit years from 1900 to 2099 (lists of years);
     - its original span, from the `+` when the prefixed shape uses it (else from `G_t`) to the end of
       `G_{u-1}`, is at most `_LIST_SPAN_MAX = 128` characters.
4. **Search.** For each start `t`: test the local window `[t, t+3)`; then extend `u` from `t+1` while the
   digit total stays at most 15, and keep the longest `u` that matches the prefixed or Tunisian shape and
   passes the conditions. Every list phone found is appended as `("phone", start, end)`. Shape and
   condition checks are O(1) per window: keep the list's digits as one string with per-group offsets (so
   `"00"`, the third digit and `"216"` are index lookups, never a new string per window) and prefix counts
   over the list's groups (blocked groups, lone zeros, years, list gaps). The pass is O(groups x 15) and
   linear in the text.
5. **Additive only.** The pass never removes or reclassifies a per-run detection. A run inside a list that
   is itself a phone, CIN or RNE today is still reported; `resolve` merges overlaps exactly as now (a CIN
   inside a list phone stays `[CIN]`). Overlapping windows merge into one `[PHONE]`.
6. **Docs and scheme.** `README.md:97` gains the list rule in French. `dalila_sources` bumps
   `REDACTION_SCHEME` to `"guards.redact_personal_data/3"` so documents indexed under the old rule are
   re-redacted on the next sync.

### What it catches, and what it accepts as false positives

- Caught: `12, 25, 555, 777` (window at `25`), `25, 555, 777, 1`, two phones in one list
  (`25, 555, 777, 26, 555, 777` gives two `[PHONE]`), the same with Arabic-Indic digits and `،`,
  `+216, 2, 5, 5, 5, 5, 7, 7, 7` (ten groups), `0, 0, 216, 25, 555, 777` (`00` read across groups).
- Lists of years (`2024, 2025, 2026`): groups of 4 never form the local shape, never start with `216` or
  `00`; a `+` before a year list (`+2024, 2025, 2026`) and `216, 2024, 2025` are stopped by the year
  condition.
- Quantity lists starting with 1 or 0 (`10, 200, 300`): the local shape needs a first digit 2 to 9.
- Zero rows (`0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0`, or the same with one non-zero cell): `00`
  followed by `0` is rejected, and a window that is half or more lone zeros is exempt.
- **Accepted ambiguity, documented and tested:** three consecutive numbers of 2, 3 and 3 digits whose
  first digit is 2 to 9 (`25, 120, 300`), anywhere in a list; the comma-grouped `25,555,777` without a
  currency; a `+` before a list of ten or more single digits; two zeros before eight or more digits
  (`0, 0, 25, 555, 777` reads as `00` plus a number). Each is the shape guards already redacts when written
  with spaces (`25 120 300`, `+5 3 2 1 4 6 7 8 9 0`, `0 0 25 555 777`), so this keeps the existing policy
  rather than creating a new one.

**Rejected:** adding `,` and `|` to `_GAP`. Every comma list would become one run, and any list of 8 or more
digits in total (`"articles 12, 13, 14, 15"`, `"2024, 2025"`) would become a `cin` finding, breaking
`tests/test_detectors.py:107` and making the outbound scan flag most procurement tables.

### Rules this change guarantees, each with its test

- R1. A phone shape split by any one of the issue's separators (and `;`, `،`) is redacted, wherever it
  sits in a list: `test_list_phone_is_redacted_whatever_the_separator`,
  `test_phone_window_inside_a_longer_list_is_found`.
- R2. A window that matches no shape, or meets an exemption, produces no finding (no `cin`, no `phone`):
  `test_number_lists_are_not_phones`, `test_exemptions_apply_per_window`, and the existing
  `test_comma_list_is_not_an_identifier`.
- R3. The prefixed shape accepts 10 to 15 digits and nothing else, with any number of groups:
  `test_prefixed_list_length_boundaries`, `test_many_group_prefixed_list_is_a_phone`.
- R4. Per-run detections are never removed by the list pass: `test_list_pass_keeps_per_run_detections`.
- R5. **Span bound.** Every list-phone detection spans at most 128 original characters; a list gap has at
  most three whitespace characters on each side of its separator, at most 16 original characters and at
  most one newline. 128 is below the 320-character per-span bound the indexer's safety argument rests on
  (`indexing.py:101-103`), itself below its 1,024-character window, so a list phone that touches a cut
  lies entirely inside the raw window around that cut and is seen the same way there as in the piece:
  `test_list_gap_is_bounded`, `test_list_phone_span_is_bounded`.
- R6. **Cut consistency.** A list split across a paragraph cut by a long gap (the audit's probe: `25,`,
  1,100 spaces, a blank line, `555, 777`) is not one phone in the whole text, in either piece, or in the
  raw cut window, so the indexer neither redacts it on one side only nor flags it:
  `test_long_gap_list_is_not_one_phone` (guards) and
  `test_list_split_by_a_long_gap_across_a_cut_is_consistent` (dalila_sources). List phones on either side
  of a cut are never indexed: new `CUT_CASES` entries.
- R7. `detect`, `scanner.redact` and `scanner.scan` stay within the existing `bounded` limit
  (`MULTIPLE = 60`, `HARD_LIMIT_S = 5`, unchanged) on 200,000-character dense list input:
  `test_worst_case_inputs_are_bounded` (new cases), `test_dense_list_input_is_redacted_within_bound`,
  `test_dense_list_inputs_are_bounded`.
- R8. Redaction stays idempotent on list phones (re-redacting the output changes nothing and finds no
  personal data): `test_list_phone_redaction_is_idempotent`.

## Work units

### U1: list-window phone rule in guards

- **Module:** `platform/modules/guards`
- **Depends on:** none
- **Files:** `platform/modules/guards/detectors.py`, `platform/modules/guards/README.md`,
  `platform/modules/guards/tests/test_detectors.py`, `platform/modules/guards/tests/test_redaction.py`,
  `platform/modules/guards/tests/test_scanner.py`. Exhaustive. Do not edit `text.py`,
  `tests/timing.py`, `contract.py` or any file outside `modules/guards`.
- **Change:**
  - In `detectors.py`, add near the other module constants, each with a one-line `# to_confirm:`
    comment in the style of `detectors.py:240`: `_LIST_GAP = re.compile(r" {0,3}[,;|،] {0,3}")`,
    `_LIST_GAP_MAX_CHARS = 16`, `_LIST_SPAN_MAX = 128`.
  - Add `_list_phones(text, n, s, runs, starts, ends, attached) -> list[tuple[int, int]]` returning
    normalised `(start, end)` spans, implementing the Definitions and Search of the Approach exactly:
    build lists in one pass over consecutive run pairs; for each list, collect its groups with
    `re.finditer(r"[0-9]+", ...)` over each run's normalised slice `s[starts[i]:ends[i]]` (with the
    offset), mark blocked groups (run index in `attached`, `_is_date_run(run.written)`, or
    `_is_text_number(s, run, starts[i])`), build the digit string, group offsets and prefix counts, then
    test windows. The original span check maps the window's normalised start and end with `to_original`
    (or `n.origin`). The `+` extension uses the same `s.rfind("+", max(0, start - _MAX_GAP), start)` as
    `detect`. Nothing may be quadratic in the number of groups of a list; per start at most 15 groups are
    examined.
  - In `detect`, after the per-run loop (`detectors.py:124-136`) and before emails, extend `spans` with
    `("phone", a, b)` for each list phone. Nothing else in `detect` changes.
  - `README.md:97`: add, in French, that the same shapes are recognised on windows of a list of numbers
    separated by a comma, a semicolon, a pipe or an Arabic comma (at most three spaces on each side, no
    blank line), that a window never spans more than 128 characters, the exemptions (amounts, dates, legal
    numbers, half or more lone zeros, half or more years, `00` followed by `0`), and the accepted
    ambiguity (`25, 120, 300`).
  - No issue numbers in code or comments. Synthetic values only (`25 555 777`, `99 000 000`, `+216`,
    `+33 6 12 34 56 78`); no real number or name.
- **Tests** (all fail before the change except those marked "already passes", which pin a boundary):
  - `tests/test_detectors.py::test_list_phone_is_redacted_whatever_the_separator`, parametrised, each
    asserting `found(text) == [("phone", text)]`: `"25, 555, 777"`, `"25,555,777"`, `"25 , 555 , 777"`,
    `"25 | 555 | 777"`, `"25|555|777"`, `"25; 555; 777"`, `"25،555،777"`, `"25， 555， 777"`
    (fullwidth comma), `"25,\n555,\n777"`, `"25,\t555,\t777"`, `"25,   555,   777"` (three spaces, the
    bound), mixed `"25, 555 777"`, Arabic-Indic digits with the Arabic comma `"٢٥، ٥٥٥، ٧٧٧"`, prefixed
    `"+216, 25, 555, 777"`, `"+216 | 25 | 555 | 777"`, `"00216, 25, 555, 777"`, `"216, 25, 555, 777"`,
    foreign `"+33 | 6 | 12 | 34 | 56 | 78"`, `"0, 0, 216, 25, 555, 777"`.
  - `tests/test_detectors.py::test_spaced_slash_dot_hyphen_groups_are_phones` (already passes; pins the
    issue's other separators): `"25 / 555 / 777"`, `"25/555/777"`, `"25.555.777"`, `"25 - 555 - 777"`,
    `"25\t555\t777"`, `"25\n555\n777"`.
  - `tests/test_detectors.py::test_phone_window_inside_a_longer_list_is_found`: `"12, 25, 555, 777"` gives
    `[("phone", "25, 555, 777")]`; `"25, 555, 777, 1"` gives `[("phone", "25, 555, 777")]`;
    `"25, 555, 777, 26, 555, 777"` gives the two phones `"25, 555, 777"` and `"26, 555, 777"`; and the
    Arabic-Indic equivalents with `،`: `"١٢، ٢٥، ٥٥٥، ٧٧٧"`, `"٢٥، ٥٥٥، ٧٧٧، ١"`,
    `"٢٥، ٥٥٥، ٧٧٧، ٢٦، ٥٥٥، ٧٧٧"` (same spans).
  - `tests/test_detectors.py::test_prefixed_list_length_boundaries`: 9 digits `"+1234, 56789"` and
    `"00, 33, 61234"` give no finding; 10 digits `"+1234, 567890"` and `"00, 33, 612345"` are one phone;
    15 digits `"+12345, 67890, 12345"` and `"00, 333, 61234, 56789"` are one phone; 16 digits
    `"+1234, 56789, 1234567"` and `"00, 33, 61234, 5678901"` give no phone (no shorter window from the
    prefix reaches 10 to 15 digits, and `"1234567"` alone is not a finding: 7 digits, no letter).
  - `tests/test_detectors.py::test_many_group_prefixed_list_is_a_phone`: `"+216, 2, 5, 5, 5, 5, 7, 7, 7"`
    (10 groups) and `"+33 | 6 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8"` (11 groups) are one phone each, the span
    starting at the `+`.
  - `tests/test_detectors.py::test_number_lists_are_not_phones`, each asserting `kinds(text) == []`:
    `"2024, 2025, 2026"`, `"1999 | 2000 | 2001 | 2002"`, `"+2024, 2025, 2026"`, `"216, 2024, 2025"`,
    `"10, 200, 300"`, `"12, 300, 4500"`, `"5, 10, 15, 20, 25, 30"`, `"0, 0, 0, 0, 0, 0, 0, 0, 0, 0"`,
    `"0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0"`, `"0, 0, 5, 0, 0, 0, 0, 0, 0, 0"`,
    `"+0, 0, 0, 0, 0, 0, 0, 0, 0, 0"`, `"27/11/2026, 28/11/2026"`, `"25, 555"`.
  - `tests/test_detectors.py::test_exemptions_apply_per_window`:
    `scanner.redact("0, 0, 0, 0, 0, 0, 25, 555, 777").text == "0, 0, 0, 0, [PHONE]"` (the zero row does not
    hide the phone; the windows that start with three or more zeros are rejected by "`00` followed by
    `0`", and the one that reads `0, 0, 25, 555, 777` as `00` plus a number is accepted, merged with the
    local window); `"2024, 2025, 25, 555, 777"` gives `[("phone", "25, 555, 777")]`;
    `"25, 555, 777 DT"` gives `[("amount", "777 DT")]` (the window holds an amount-attached group);
    `"12, 25, 555, 777, 3 DT"` gives the phone `"25, 555, 777"` and the amount `"3 DT"`;
    `"27/11/2026, 25, 555, 777"` gives the phone `"25, 555, 777"` only.
  - `tests/test_detectors.py::test_two_three_three_list_is_the_accepted_ambiguity`: `"lots 25, 120, 300"`
    gives `[("phone", "25, 120, 300")]`, `"25,555,777"` gives one phone. The test docstring says this is the
    documented trade-off, the same shape as `"25 120 300"`.
  - `tests/test_detectors.py::test_list_pass_keeps_per_run_detections`: `"25 555 777, 26 555 777"` gives two
    `phone` findings; `"+216, 12345678"` still contains the `cin` finding on `"12345678"`, and
    `resolve(detect(...), FINDING_ORDER)` gives one merged `cin`.
  - `tests/test_detectors.py::test_placeholders_are_inert_in_lists`: `kinds("[PHONE], [PHONE] | [CIN]")
    == []`.
  - `tests/test_detectors.py::test_list_gap_is_bounded`: one phone for `"25,   555, 777"` (3 spaces) and
    `"25,\n555, 777"` (one newline); no finding for `"25,    555, 777"` (4 spaces), `"25,\n\n555, 777"`
    (blank line), `"25,\t\t\t\t555, 777"` (4 tabs), and `"25," + "​" * 20 + "555, 777"` (an original
    gap of 21 characters).
  - `tests/test_detectors.py::test_list_phone_span_is_bounded`: `"25, 555" + " " * 200 + "777"` (a run gap
    of 200 spaces inside the window) gives no phone; and over every positive text of
    `test_list_phone_is_redacted_whatever_the_separator` plus `"+33 | 6 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8"`,
    every `phone` detection has `end - start <= 128`.
  - `tests/test_detectors.py::test_long_gap_list_is_not_one_phone` (the audit's probe):
    `left = "25," + " " * 1100`, `right = "555, 777"`, `whole = left + "\n\n" + right`; `detect(whole)`,
    `detect(left)` and `detect(right)` contain no `phone`, and `scanner.redact(whole).text == whole`.
  - `tests/test_detectors.py::test_worst_case_inputs_are_bounded`: add cases, each at most 200,000
    characters: `"1, " * (size // 3)`, `"1," * (size // 2)`, `"1 | " * (size // 4)`, `"1;" * (size // 2)`,
    `"1،" * (size // 2)`, `"+1, " * (size // 4)`, `"0, " * (size // 3)`, `"2024, " * (size // 6)`,
    `"25, 555, 777, " * (size // 14)`, `"25 | 555 | 777 x " * (size // 17)`, and
    `("1" + " " * 999 + "," + " " * 999) * (size // 2000)`. The existing `bounded` and limits are used as
    they are.
  - `tests/test_redaction.py::test_list_phone_is_redacted`: `scanner.redact("Tel 25, 555, 777.")` gives
    text `"Tel [PHONE]."` and `removed == {"phone": 1}`; `"Contact | +216 | 25 | 555 | 777 |"` gives
    `"Contact | [PHONE] |"`; `"Ligne 12, 25, 555, 777"` gives `"Ligne 12, [PHONE]"`.
  - `tests/test_redaction.py::test_number_list_is_not_redacted`: `"Quantités : 2024, 2025, 2026 ; lots
    10, 200, 300."` is returned unchanged with `removed == {}`.
  - `tests/test_redaction.py::test_list_phone_redaction_is_idempotent`: `"25 | 555 | 777 et 99, 000, 000"`
    gives `removed == {"phone": 2}`; redacting that output changes nothing and gives `removed == {}`.
  - `tests/test_redaction.py::test_dense_list_input_is_redacted_within_bound`: under `bounded(...)`,
    `scanner.redact("25 | 555 | 777 x " * 11_000)` returns a text with exactly 11,000 `[PHONE]` tokens
    and no digit.
  - `tests/test_scanner.py::test_list_phone_is_a_personal_finding`: `scanner.scan` on
    `"Tel 25 | 555 | 777"` reports the `phone` finding with the personal-data reason, using the request
    helper the file already uses.
  - `tests/test_scanner.py::test_dense_list_inputs_are_bounded`: `scanner.scan` under `bounded` on
    `"1, " * 60_000`, `"1 | " * 45_000`, `"+1, " * 45_000` and `"25, 555, 777 x " * 12_000`.
- **Done when:** `cd platform && pytest modules/guards -rs` is green with no skip, and
  `cd platform && lint-imports` passes.

### U2: Dalila indexing scheme bump and cut tests for list phones

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (its new cut tests exercise the list-phone rule through the real guards contract)
- **Files:** `platform/modules/dalila_sources/indexing.py`,
  `platform/modules/dalila_sources/tests/test_indexing.py`. Exhaustive.
- **Change:** `indexing.py:21` becomes `REDACTION_SCHEME = "guards.redact_personal_data/3"`; the literal
  assertion at `tests/test_indexing.py:493` follows. In the comment at `indexing.py:101-103`, add that a
  list phone never exceeds 128 characters, so the 320-character statement holds for it. No other change to
  `indexing.py`.
- **Tests:**
  - The fingerprint test around `tests/test_indexing.py:478` asserts the new literal (fails before, passes
    after).
  - New `CUT_CASES` entries (run against both `_across_cut` and `_exact_paragraphs` by the existing
    parametrisation of `test_identifier_across_a_cut_never_indexed`):
    `("telephone 25, 555, 777", "suite ", ["25, 555", "555, 777"])` id `list_phone_left_of_cut`;
    `("Contact", "25 | 555 | 777 ", ["25 | 555", "555 | 777"])` id `list_phone_right_of_cut`;
    `("Ligne 12,", "25, 555, 777 ", ["555, 777"])` id `list_window_right_of_cut`. Each passes when the
    redactor raises `RedactionUnsafe` or no fragment survives, as the existing harness defines.
  - `tests/test_indexing.py::test_list_split_by_a_long_gap_across_a_cut_is_consistent`:
    `text = _exact_paragraphs("Tel 25," + " " * 1100, "555, 777 ")`; `GuardsRedactor().redact(text)` does
    not raise, and its output still contains `"25," + " " * 1100` and `"555, 777"` (the list is broken by
    the blank line and by the gap bound, so neither piece redacts it); and
    `guards.redact_personal_data(window).removed` has no `phone` for the raw window of 1,024 characters on
    each side of the cut.
- **Done when:** `cd platform && pytest modules/dalila_sources -rs` is green with no skip other than
  `afi_data` / `dalila_dump` ones.

## Dispatch waves

| Wave | Units | Why |
| --- | --- | --- |
| 1 | U1 | No dependency |
| 2 | U2 | Its cut tests need U1's rule; different module, no shared file |

## Test strategy

- The issue's spec is the separator list and the two-sided test requirement; the rulings of the first
  audit add the window semantics, the must-catch cases and the span bound. The positive tables (R1, R3),
  the negative and exemption tables (R2), the bounds (R5, R6) and the timing cases (R7) are written from
  those words, not from the implementation. The accepted ambiguity is pinned as a positive test so a later
  change to it is a visible decision.
- Commands, from `platform/`: `lint-imports`; `pytest modules/guards -rs`;
  `pytest modules/dalila_sources modules/dalila_semantic modules/inference modules/proc_watch -rs`;
  `pytest app/tests/test_dalila_semantic_traces.py -rs`; then the full `pytest -rs` with
  `AFI_TESTS_FORBID_SKIPS=1` as CI runs it.
- No test needs AFI's data. All values are invented and obviously synthetic.
- Timing: the existing `bounded` helper and its limits (`MULTIPLE = 60`, `HARD_LIMIT_S = 5`) are reused
  unchanged; no new ratio is tuned on this machine, which is the lesson from the earlier 6x bound that
  failed on a GitHub runner. The heaviest new case is `"+1, "` repeated, where every start scans 15
  groups; the per-window checks are index lookups so it stays a small constant times the text length.
- Not deterministic: nothing.

## Edge cases

- Empty text and a single run: no list, no change.
- Exactly two runs (`"25, 555"`): no shape.
- 9, 10, 15 and 16 digits with a `+` or `00` prefix (R3); a prefixed list of ten or more groups.
- `00` read across groups (`0, 0, 216, …`) accepted; `00` followed by `0` rejected.
- A `+` more than 3 characters before the window's first group: not a prefix, as today.
- Gap of exactly 3 whitespace characters on a side (accepted), 4 (not), one newline (accepted), a blank
  line (not), invisible characters stretching the original gap past 16 (not).
- A window whose original span would pass 128 characters because of a long run gap inside it: not a list
  phone.
- A list touching a currency, a date run or a legal text number: only the windows holding those groups
  are exempt.
- Several phones in one list; overlapping windows merge into one `[PHONE]`.
- Placeholder tokens next to separators stay inert, so redaction converges in two passes.
- The NFKC-expanding inputs already bounded in `tests/test_redaction.py:166` are unaffected (the list pass
  runs on the normalised text, after the size cap).

## Project rules

- **Numbers from code.** Not touched: no deadline, penalty, threshold or score is computed here.
- **Humans decide.** Not touched.
- **Data protection.** Strengthened: one more shape of personal data is removed before every model call.
  No model is called by guards; the change is pure code on the text.
- **Model calls through `inference`.** Not touched.
- **No cross-module import outside `contract.py`.** U1 stays inside `modules/guards`; U2 uses guards only
  through `modules/guards/contract.py`, as `indexing.py` already does. `lint-imports` gates both.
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
  idempotency check at `:353` holds because placeholders are inert (R8).
- `modules/dalila_sources/indexing.py:98-165`: the paragraph-cut check depends on the per-span bound,
  which R5 keeps (128 < 320 < 1,024). A list phone that touches a cut now makes the document
  `RedactionUnsafe("boundary_finding")` where it was indexed before; that is the designed safe failure.
  U2 bumps the scheme so stored chunks are re-redacted. Its existing fixture
  (`tests/test_indexing.py:63-80`, `tests/test_end_to_end.py:229`) uses
  `"+216 20 123 456, CIN 12345678,"`: the text between the two runs is `", CIN "`, not a list gap, so
  nothing changes there (checked by running `detect` on this base).
- `modules/proc_watch/summary.py:34`: redacts public publication text before the summary model call;
  tests inject the summariser. Quantity rows with a 2-3-3 window will show `[PHONE]` there (the accepted
  ambiguity).
- Downstream asserts on `[PHONE]` or `removed`: `modules/guards/tests/test_redaction.py:117`,
  `modules/guards/tests/test_scanner.py:111` (placeholder list), `modules/dalila_semantic/tests/test_sync.py:68`,
  the trace test above. None contains a list phone.
- Module boundaries: no contract signature, model, route, event, table or migration changes. Screens: none.
- Roles, jobs: none. Guards scans keep running on their own worker lane; the extra pass is linear.

## Risks and open questions

- Non-blocking: **accepted ambiguity.** Windows of 2, 3 and 3 digits in quantity tables are redacted
  (`25, 120, 300`). Ruled acceptable (same shape guards redacts with spaces); pinned by
  `test_two_three_three_list_is_the_accepted_ambiguity`.
- Non-blocking: **extra separators.** `;` (French CSV exports use it) and `،` (Arabic text) are added
  beyond the issue's list because they play the same role.
- Non-blocking, follow-up: the per-run `_GAP` (`text.py:159`) accepts a space run of any length, so a
  strict run (and therefore a per-run phone or CIN) can exceed the 320-character bound the indexer's
  comment states. Pre-existing and outside this issue; worth its own issue.
- Non-blocking, follow-up: the evaluation loader's own grouped-number refusal (`app/evaluation`,
  described in `eval/README.md`) does not consider commas or pipes either.
- Open blocker issues: none (the issue has no `Blocked by`).
- BLOCKING: none.

## Verification

1. From `platform/`: `lint-imports`; `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` (or the four CI shards).
2. Real path: start the stack, call any endpoint that goes through the inference pre-flight with a prompt
   containing `Tel 12, 25 | 555 | 777`, and check the egress log records a phone redaction and the
   provider-facing payload carries `12, [PHONE]`, not the digits.
3. After merge, a regression would show as `[PHONE]` replacing ordinary quantity lists beyond the 2-3-3
   shape in assistant answers, or as `RedactionUnsafe("boundary_finding")` rates rising in Dalila indexing.

## Out of scope

- Phone context keywords (`tel`, `GSM`, `هاتف`) as a scoring signal.
- Any change to `cin`, `rne`, amount or date rules, to `_GAP`, or to the timing helper.
- Bounding the per-run space gap (follow-up above).
- The evaluation loader's grouped-number rule.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, audit and red team on the first draft (commit `3bf1bd9`,
rebased as `cab1ea9`), with the dispatcher's binding rulings 179-B1 and 179-B2.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - *Blocker, both: whole-list matching kept the leak* (`12, 25, 555, 777` passed, and the draft pinned it
    with a negative test). Now candidate windows inside every list (Approach, Definitions 3-4); the
    must-catch cases (`12, 25, 555, 777`, `25, 555, 777, 1`, two phones in one list, Arabic-Indic with
    `،`) are in `test_phone_window_inside_a_longer_list_is_found`; the bypass test is removed.
  - *Major: the six-group cap and the "00 in the first group" restriction rejected formats guards accepts.*
    Both removed. Prefixed windows take any number of groups within 10 to 15 digits, and `00` may be read
    across groups; zero rows are stopped instead by "`00` followed by `0`" and the per-window lone-zero
    condition. `+216, 2, 5, 5, 5, 5, 7, 7, 7` and `0, 0, 216, 25, 555, 777` are positive tests.
  - *Major: paragraph-cut safety not guaranteed* (unbounded `" *+"` gap; the probe with 1,100 spaces).
    The list gap is now bounded (three whitespace characters per side, 16 original characters, one
    newline) and every list-phone span is capped at 128 characters, below the indexer's 320/1,024
    bounds (R5). The probe is a regression test in both modules (R6), and U2 adds list-phone `CUT_CASES`.
    U2 now depends on U1 and runs in wave 2.
  - *Major: length boundaries and many-group phones lacked named tests.* Added
    `test_prefixed_list_length_boundaries` (9, 10, 15, 16 digits, `+` and `00`) and
    `test_many_group_prefixed_list_is_a_phone` (10 and 11 groups).
  - *Minor: stale base.* Rebased onto `59cc8fe`; header updated; guards and dalila_sources files are
    unchanged since the old base, so the line evidence stands.
  - Consequences of windows, decided by the planner: exemptions are evaluated per window; a year condition
    was added because windows make `+2024, 2025, 2026` and `216, 2024, 2025` reachable; "`00` followed by
    `0`" was added so a zero row is not read as an international prefix; `+5, 3, 2, 1, 4, 6, 7, 8, 9, 0`
    and `25, 555, 777, 888` left the negative table (the first is the shape guards redacts with spaces,
    the second contains a phone window), and `0, 0, 25, 555, 777` joined the accepted ambiguity.
- **Raised and rejected:** none.
- **Could not be checked:** the dispatcher relayed the findings as a summary with plan line references;
  the planner did not see the full reports.

### Decision-maker rulings after audit round 2 (final; these win over older text)

- **R2-1 (both, blocker): separator equivalence replaces the new heuristics.** A list window is a phone **exactly when the same digit groups joined by single spaces are a phone under the existing classifier** (`detectors.py`, the shapes, prefixes and context exemptions guards apply today). Implement it that way: build the space-joined form of each bounded window and run the existing phone classification on it, then map the finding back to the original span. Remove the year exemption, the zero-row exemption and the "`00` then `0`" restriction this plan added: they vetoed formats guards already accepts (`+216, 2024, 2025`; `+216, 9, 9, 0, 0, 0, 0, 0, 0`; `00, 02, 555, 777`; `00033, 6, 12, 34, 56, 78`). Remove the negative test for `216, 2024, 2025`. Whatever the spaced form does, the list form does: one equivalence test drives a shared table of cases through both forms and asserts identical phone findings. False positives the spaced form already has are accepted and documented, no new ones are introduced.
- **R2-2 (both, blocker/major): bound the per-run gap too, in this issue.** The existing per-run gap (`text.py:159`) accepts whitespace runs of any length, so `"Tel 25" + 1,100 spaces + "555 777"` across a paragraph cut escapes `GuardsRedactor`. Bound it the same way as the list gap: at most 3 spaces or tabs between groups and at most one newline (a blank line ends a number), so every phone or identifier finding spans at most 128 original characters, below the indexer's 320-character span bound and 1,024-character window. Named tests: the auditors' probe (the 1,100-space cut case) is redacted or refused consistently on both sides of the cut; a direct `detect` on that text no longer yields a 1,111-character finding; 3 versus 4 spaces between groups; the existing guards tests stay green (any test that relied on unbounded gaps is listed and justified in the report). Bump `REDACTION_SCHEME` (U2) as planned.
- **R2-3 (both, major): assert resolved findings.** Where one logical phone is intended (e.g. `+216, 25, 555, 777`, which also contains the nested local window), tests assert on the resolved/merged result (the redaction output or the resolver), not on raw `detect()` overlaps.
- **R2-4 (audit, minor): exact boundary tests** for an original gap of 16 versus 17 characters and a span of 128 versus 129 characters.
