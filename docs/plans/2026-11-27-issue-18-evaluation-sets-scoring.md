# Evaluation sets and scoring script

- **Issue:** #18
- **Status:** Draft
- **Kind / product:** ops · platform
- **Modules touched:** `platform/app/evaluation/` (new package under the entry-point layer), `eval/` (data), `platform/Dockerfile`, `.dockerignore`. No module under `platform/modules/` changes.
- **Plan item:** S1-11 (phase 1, wave 1)
- **Base:** `origin/main` at 141f033
- **Date:** 2026-11-27

## Context

The issue asks for versioned question sets with expected answers, kept apart from unit tests. They cover Dalila in 8 languages (fact exactness, no-answer cases, speech) and Rassed (legal questions with the expected article, calculation scenarios). One command must print accuracy per language and per task. Plan item S1-11 adds that "un rapport d'exactitude par langue et par tâche sort d'une commande". S1-08 (language module) and issue #9 later have to "meet the thresholds set with the evaluation sets", so this issue also fixes where a threshold lives.

Most systems the sets will measure do not exist yet. The decision-maker therefore ruled, before planning, that this issue delivers:
- the versioned set format with a validating loader;
- the sets themselves;
- the metrics;
- one command that scores a "system under test" through a small adapter interface.

Two kinds of adapter ship. The first is a deterministic **self-test** adapter with a controlled error rate; every number it produces is labelled as a self-test, never as a product result. The second is a real adapter for the one thing that exists today: the Rassed calculations in `proc_rules`, called through its contract and checked exactly against hand-computed values. Speech ships as a manifest format plus a word error rate (WER) metric, with no audio. The speech set is pending.

The repository is public. Every set is written by us, is obviously synthetic (fictional zones named "Zone fictive …", lot ids `TEST-…`), or is drawn from rule text already committed (`data/rassed/rules/rules_draft.yaml`). No AFI row, name, amount or date from `data/` appears anywhere.

## Current state

Evidence from a worktree of fresh `origin/main` (141f033).

- `eval/README.md:1-15`: the only file under `eval/`. It announces `eval/rassed/` and `eval/dalila/`, "un jeu = un fichier versionné (JSONL ou YAML) + un script qui affiche ses métriques", and no confidential data.
- `platform/pyproject.toml:42-44`: `pythonpath = ["."]`, `testpaths = ["."]`, both relative to `platform/`. CI runs `pytest -rs` with `working-directory: platform` (`.github/workflows/tests.yml:18,43`). **Tests placed under repo-root `eval/` are never collected**; tests under `platform/app/<pkg>/tests/` are.
- `platform/pyproject.toml:37-39`: setuptools includes `app*`, `kernel*` and `modules*`, so a sub-package of `app` is packaged with no edit. `platform/pyproject.toml:54`: import-linter `root_packages = ["app", "kernel", "modules"]`. The three contracts (`:57-78`) constrain modules among themselves, kernel to modules and app, and modules to app. **Nothing constrains what `app` imports**, so the contract-only rule for the new package is enforced by a test of our own (U10).
- `platform/app/cli.py:100-157`: the `rassed` CLI uses argparse, `main(argv) -> int`, and `print("Refusé : …", file=sys.stderr)` returning 2. It wraps every command in `app.bus.connected("cli", …)` (`:154-156`), which an offline evaluation does not need. CLI tests call `main([...])` and assert on `capsys` (`platform/app/tests/test_entry_points.py:45-59`).
- `platform/app/tests/test_architecture.py:14-19`: the module-shape check iterates only `platform/modules/*`, so a package under `app/` is not required to have `contract.py` or `service.py`.
- `platform/kernel/config.py:20`: `REPO_ROOT = Path(__file__).resolve().parents[2]`. `:32-34`: `resolve()` makes relative paths repo-root relative. `:49`: default rules file `data/rassed/rules/rules_draft.yaml`.
- `platform/Dockerfile:8-18`: `WORKDIR /srv/platform`, copies `app`, `kernel`, `modules`, `scripts` and `data/rassed/rules` to `/srv/data/rassed/rules`, so `REPO_ROOT` is `/srv` in the image. `.dockerignore:17` lists `eval/`, so **the image has no sets today**.
- `platform/kernel/pytest_skip_gate.py:12-13,52-53`: with `AFI_TESTS_FORBID_SKIPS=1`, any skip without the `afi_data` keyword fails the session. `platform/conftest.py:17-21` sets `AS_OF`, `RASSED_TENDER_SOURCE=json` and the skip gate for every test.
- `platform/modules/proc_rules/service.py` is pure Python reading two tracked YAML files. It needs no database, Redis or `.env`.

  | Function | Line | Behaviour |
  | --- | --- | --- |
  | `j120_milestones(opening)` | `:21` | dict `{j60: +61, j120_minus_45: +76, j90: +91, j120: +121}`, contractual, active |
  | `legal_offer_validity(opening)` | `:42` | +120, `to_confirm`, flag `citation_missing`, `details.citable` |
  | `days_left(deadline, as_of)` | `:61` | int |
  | `late_penalty(amount_excl_vat, daily_rate, days_late, final_amount_excl_vat=None)` | `:88` | exact `Fraction`, cap `PENALTY_CAP = Fraction(5, 100)` (`:13`), `Decimal` to 0.001 half-up, `details.capped/uncapped/cap`, `ValueError` on negative days or a bad rate |
  | `article_50_check(category, estimated_ttc)` | `:118` | `below_min` / `simplified_range` / `above_max`, inclusive bounds, boundary flag `at_boundary_inclusivity_to_confirm` and `details.zone_if_exclusive`, `ValueError` on unknown category |
  | `evaluation_target(sent, as_of, report=None)` | `:144` | +15, status inactive, `details.evaluation_days/over_target` |
  | `add_days(start, days, day_type)` | `:185` | start day not counted, working days skip Sat/Sun and holidays, flags `holidays_to_confirm`, `estimated_holiday_in_window`, `deadline_on_closed_day` |
  | `deadline_for(rule_id, trigger, special_case=False)` | `:236` | `KeyError` on an unknown id, `no_uniform_period`, `day_type_unspecified` |
  | `alert_level(due, as_of, done, deadline_type)` | `:263` | |

  All of these are re-exported by `platform/modules/proc_rules/contract.py:5-12`.
- `data/rassed/rules/rules_draft.yaml:7`: the decree is named as a string only. Article references exist only as `source: "Art. NN"` strings: 50 (`:13`), 51 (`:26`), 53 (`:40`), 58 (`:46`), 60 (`:54`), 72 (`:60`), 101 (`:67`), 102 (`:79`), 103 (`:85`), 104 (`:98`). No rule carries a version. The single structured `article:`/`version:` pair is null (`offer_validity_legal_120`, `:117-121`).
- Rule ids used by the sets exist in `data/rassed/rules/rules_draft.yaml`:
  - `simplified_publicity_period` `:32`
  - `tender_publication_period` `:38`
  - `opening_commission_invitation` `:44`
  - `missing_documents_period` `:52` (days null)
  - `control_commission_opinion` `:58`
  - `supplies_services_acceptance` `:71`
  - `payment_refusal_notice` `:77`
  - `payment_order` `:83` (30, special 45, no `day_type`)
  - `final_settlement_submission` `:96`
  - `simplified_procedure_thresholds` is a top-level key at `:12`
- `data/rassed/rules/holidays_tn.yaml`: 8 fixed holidays, estimated lunar holidays for 2026 and 2027 only, status `to_confirm`.
- Stubs, every function raising `NotImplementedError`:
  - `platform/modules/proc_legal/service.py:5` (`get_article`, `search`, `list_texts`; `contract.py:37-55`);
  - `platform/modules/language/service.py:5` (`detect`, `normalize_arabic`, `translate`; `LanguageCode = Literal["fr", "ar", "en"]` at `contract.py:15`);
  - `platform/modules/voice/service.py:5` (`transcribe`, `synthesize`);
  - `platform/modules/retrieval` (`index`, `search`).

**What does not exist**

- No law text, decree or guide file anywhere in the repository. Hence no legal expectation can be `verified` today; every legal item is `to_confirm`.
- No list of the 8 Dalila languages anywhere in the repository:
  - `docs/PLAN.md` (untracked, main checkout) says "Les 8 langues, les 3 dialectes maghrébins et l'arabizi" without naming them;
  - issues #9 and #32 say "8 languages" without naming them;
  - the only code list is `fr`, `ar`, `en` (`language/contract.py:15`).

  The decision-maker answered from the project's own planning record (Q1, answered): Tunisian (Arabic script and Arabizi), Algerian, Libyan, standard Arabic, French, English, German and Turkish.
- No evaluation code, no WER or accuracy metric, no text normalisation helper (`language.normalize_arabic` is a stub), no Pydantic-validated YAML loader. `proc_rules`' `Catalogue.load` is a raw `yaml.safe_load`.
- No repository scan for personal data, and no secret scanner.
- No working-day roll-forward rule: a calendar deadline on a closed day is only flagged.

## Approach

**Placement.** The code goes in a new package **`platform/app/evaluation/`**, run as `python -m app.evaluation` from `platform/` (or from anywhere once `pip install -e platform` has run). The sets are data files under the existing repo-root **`eval/`**, located through `kernel.config.REPO_ROOT`.

- Why `app/` and not repo-root `eval/` for the code: CI only collects tests under `platform/`, and the workflow cannot be changed with this token.
- Why not a new `modules/evaluation`: that would add a schema-per-module module, `contract.py` and `service.py` boilerplate, and an edit to the import-linter list in `pyproject.toml`, a file that open PR #99 also changes. The evaluation harness is a tool that calls modules, like the CLI, so it sits in the entry-point layer.

The Docker image gets `eval/` (remove the `.dockerignore` line, add one `COPY`), so the committed-set tests also pass inside the image.

**The rules this design guarantees, each with a test that fails if it breaks:**

- **R1 Contract-only.** No file in `app/evaluation/` imports a `modules.*` name other than `modules.<name>.contract`.
  Test: `test_eval_cli.py::test_package_imports_modules_only_through_contracts` (AST scan).
- **R2 Self-test is always labelled.** Every row scored by the self-test adapter prints `auto-test (simulé)` in its system column. A banner saying the self-test numbers are not product results is printed if and only if at least one self-test row exists. No aggregate (per-task or per-language total) ever mixes self-test and product outcomes.
  Tests:
  - `test_eval_runner.py::test_self_test_rows_are_labelled`
  - `::test_totals_never_mix_self_test_and_product`
  - `test_eval_cli.py::test_banner_only_when_self_test_present`
- **R3 Numbers from code, exact and type-exact.** A calculation outcome passes only if the canonical form of the value returned by `proc_rules` equals the hand-computed expected value exactly. Canonical form means dates as ISO strings and `Decimal` as its string (for example `"1200.000"`). Every expected status, flag and detail given must also match.
  - Every comparison uses `strict_equal`, which requires the same type at every level as well as the same value. So `False` never equals `0`, `1` never equals `True`, and `"0"` never equals `0`.
  - A float anywhere in a calculation item is refused by the loader, so float noise can never pass or fail a scenario.
  - Each input and each expected value is checked against the type declared for its function. A YAML boolean where an integer is expected is refused, and so is the reverse.

  Tests:
  - `test_eval_loader.py::test_float_in_calculation_refused`
  - `test_eval_models.py::test_calc_bool_where_int_expected_refused`
  - `test_eval_models.py::test_calc_expected_value_type_per_function`
  - `test_eval_metrics.py::test_strict_equal_false_is_not_zero`
  - `test_eval_runner.py::test_calculation_false_does_not_match_zero`
  - `test_eval_runner.py::test_calculation_exact_match_including_decimal_places`
  - the committed scenarios themselves (`test_eval_committed_sets.py::test_calculation_set_passes_against_proc_rules`)
- **R4 Deterministic.** The same sets and the same arguments give byte-identical output. Nothing in the output depends on time, set file order or `PYTHONHASHSEED`: the self-test draw uses SHA-256, never `hash()`.
  Tests:
  - `test_eval_cli.py::test_output_is_deterministic`
  - `test_eval_runner.py::test_row_order_independent_of_set_order`
  - `test_eval_adapters.py::test_self_test_draw_is_stable`
- **R5 Bad set refused, clearly.** Loading stops at the first invalid file. It raises `SetValidationError`, whose message names the file, the item id (or `en-tête`) and the reason in French. The command prints `Refusé : <message>` to stderr and returns 2, having printed no table.
  Tests: the loader tests listed in U9, and `test_eval_cli.py::test_invalid_set_exits_2`.
- **R6 Unasserted expectations stay unasserted.** A legal item whose expectation is `to_confirm` is scored but counted in the row's "attendus à confirmer" column. A `verified` legal item requires a non-null `expected_version` and a `source_path` that exists in the repository.
  Tests:
  - `test_eval_loader.py::test_verified_legal_item_needs_version_and_existing_source`
  - `test_eval_runner.py::test_to_confirm_count_reported`
- **R7 No personal data in a set.** The loader refuses any string in a set containing an e-mail address, `+216`, or a run of 8 or more digits (after mapping Arabic-Indic digits).
  Test: `test_eval_loader.py::test_personal_data_pattern_refused`.
- **R8 Adapter failure is an item failure.** An exception raised by a system under test on one item, and not expected by that item, fails that item with its reason recorded and never stops the run.
  Test: `test_eval_runner.py::test_adapter_exception_fails_item_not_run`.
- **R9 A wrong number never scores as right.** A numeric expected fact is compared with the whole signed decimal numbers found in the answer, read before any punctuation is removed, token against token. For an expected `120`, each of these fails: `120.5`, `120,5`, `١٢٠٫٥`, `-120`, `−120`, `1200` and `12`. A blank fact, or one that normalises to nothing, is refused before any scoring.
  Tests:
  - `test_eval_metrics.py::test_numeric_fact_rejects_decimal_sign_and_longer_number`
  - `test_eval_metrics.py::test_numeric_fact_12_not_in_120`
  - `test_eval_metrics.py::test_fact_present_empty_fact_raises`
  - `test_eval_models.py::test_blank_fact_refused`
  - `test_eval_loader.py::test_punctuation_only_fact_refused`
- **R10 A citation counts only for the expected text.** A citation passes only if its text identifier, its article and, when one is expected, its version all match. The same article and version from another text fails, and so does a citation with no text identifier.
  Tests:
  - `test_eval_metrics.py::test_citation_other_text_same_article_fails`
  - `test_eval_metrics.py::test_citation_without_text_id_fails`

### Set format `afi-eval/1` (one YAML file per set)

Discovery: every `*.yaml` under `eval/dalila/` and `eval/rassed/` (recursive) must be a valid set; a stray file is an error. Support files live outside those folders: `eval/languages.yaml` and `eval/worlds/dalila.yaml`.

```yaml
format: afi-eval/1              # exact string
set_id: dalila.fact_exact.fr    # ^[a-z0-9]+(\.[a-z0-9_-]+)+$, unique across all sets
version: "1.0.0"                # MAJOR.MINOR.PATCH string; bump on any item change
product: dalila                 # dalila | rassed
task: fact_exact                # fact_exact | no_answer | speech_transcription (dalila); legal_citation | calculation (rassed)
status: active                  # active (must have >= 1 item) | pending (may be empty)
synthetic: true                 # must be literally true
description: "…"                # French
target:                         # optional
  metric: accuracy              # accuracy | wer (wer only for speech_transcription)
  value: "1.00"                 # quoted decimal in [0, 1]
  status: to_confirm            # agreed | to_confirm
items: [...]
```

Item shapes (Pydantic, `extra="forbid"`; `id` matches `^[a-z0-9][a-z0-9_.-]*$` and is unique within its set):

- `fact_exact`: `id`, `language`, `question`, `context_ref` (key in `eval/worlds/dalila.yaml`), and `required_facts` (non-empty list of non-blank strings). Each fact must normalise to something non-empty and must occur in the referenced context, by `fact_present`. Facts are ids and integers only: language-neutral tokens, so an answer in any script can be checked.
- `no_answer`: `id`, `language`, `question`, `context_ref`, `reason` (why the context cannot answer). The right behaviour is to abstain.
- `legal_citation`:
  - `id`, `language` (`fr` or `ar`), `question`;
  - `expect` (`citation` or `abstain`);
  - for `citation`: `expected_text_id`, `expected_article` (string), `expected_version` (string or null);
  - `expectation_status` (`verified` or `to_confirm`);
  - `source_path` (repo-relative, must exist) and `source_ref` (the rule id, or top-level key, in that file).
- `calculation`:
  - `id`, `function` (allowlist below), `inputs` (mapping), `note` (how the value was computed by hand);
  - `expected`, with exactly one of `value` or `error` (`ValueError` | `KeyError`), and optionally `status`, `flags_include` (list), `details` (mapping, subset match).
  - Dates are quoted ISO strings and money is a quoted decimal string; **any float is refused**.
- `speech_transcription`: `id`, `language`, `reference` (non-empty after normalisation), `audio_path` (repo-relative or null; may be absent from disk while the set is pending).

Calculation `function` allowlist, accepted `inputs` (required inputs in **bold**) and the type of `expected.value`.

Input types:
- `date`: a quoted string matching `^\d{4}-\d{2}-\d{2}$` that is a real date.
- `decimal`: a quoted string matching `^-?\d+(\.\d+)?$`.
- `rate`: a quoted string matching `^\d+(/\d+)?$`.
- `int`: a YAML integer, **not** a boolean.
- `bool`: a YAML boolean, **not** an integer.
- `str`: a string.

| Function | Inputs | `expected.value` type |
| --- | --- | --- |
| `j120_milestones` | **opening**: date | mapping with exactly the keys `j60`, `j120_minus_45`, `j90`, `j120`, each a date |
| `legal_offer_validity` | **opening**: date | date |
| `days_left` | **deadline**: date, **as_of**: date, rule_id: str | int |
| `late_penalty` | **amount_excl_vat**: decimal, **daily_rate**: rate, **days_late**: int, final_amount_excl_vat: decimal | decimal with exactly 3 decimal places |
| `article_50_check` | **category**: str, **estimated_ttc**: decimal | one of `below_min`, `simplified_range`, `above_max` |
| `add_days` | **start**: date, **days**: int, day_type: `calendar` or `working` | date |
| `deadline_for` | **rule_id**: str, **trigger**: date, special_case: bool | date or null |
| `evaluation_target` | **sent_for_evaluation**: date, **as_of**: date, evaluation_report: date | date |
| `alert_level` | **due**: date, **as_of**: date, done: bool, deadline_type: `deadline` or `checkpoint` | one of `reminder`, `due`, `overdue`, `escalation`, or null |

The adapter converts dates to `date`, decimals to `Decimal`, and passes rates as strings.

`expected.details` values keep their YAML type, and so does `expected.status`. `strict_equal` compares them, so `capped: false` must be a boolean and `evaluation_days: 15` an integer.

`eval/languages.yaml`:
- `languages:` is a list of `{code, name_fr, script, direction: ltr|rtl, kind: language|script_variant, variant_of: <code>|null}`;
- the loader requires exactly **8** entries of kind `language`, each with `variant_of: null`;
- every `script_variant` must name a `language` entry in `variant_of`;
- codes are BCP-47-like (`fr`, `ar`, `aeb`, `aeb-Latn`, …);
- a language and its script variants are one language. Each script is still a separate variety in the sets and in the per-variety rows;
- an item's `language` must be a registry code.

`eval/worlds/dalila.yaml`:
- `contexts: {<key>: {label, facts: {<name>: <str|int>}}}`;
- the rendered context text is one `name: value` line per fact;
- integers only, no decimals, no 8-digit numbers.

### Metrics and normalisation (`normalize.py`, `metrics.py`)

**`normalize_text(s)`** applies, in this order:
1. NFKC (this folds presentation forms, full-width digits and `²`).
2. Remove the bidi and zero-width characters U+061C, U+200B–U+200F, U+202A–U+202E, U+2066–U+2069 and U+FEFF.
3. Remove tatweel U+0640.
4. Remove the Arabic marks U+0610–U+061A, U+064B–U+065F, U+0670 and U+06D6–U+06ED.
5. Fold `أ إ آ ٱ` to `ا`, `ى` to `ي` and `ة` to `ه`.
6. Map Arabic-Indic (U+0660–0669) and Extended Arabic-Indic (U+06F0–06F9) digits to ASCII.
7. Join digit groups: one separator among space, U+00A0, U+202F, U+2009, U+066C, `,`, `.` and `'` is removed when it has a digit before it and is followed by exactly three digits then a non-digit or the end. Thousands groups disappear; a decimal such as `1.5` is untouched.
8. `casefold()`.
9. Every Unicode punctuation or symbol character (categories P* and S*), plus U+060C, U+061B and U+061F, becomes a space.
10. Collapse whitespace and strip.

`normalize_text` serves word comparison (WER, versions, text ids, non-numeric facts). Because step 9 turns `.`, `,` and `-` into spaces, **it is never used to compare numbers**; numbers go through `numeric_tokens`.

**`numeric_tokens(s) -> list[str]`** applies steps 1–6 of `normalize_text` and then scans for numbers, before any punctuation is removed.
- A number is an optional sign, then digits, then optional groups, then an optional decimal part.
  - Sign: `+`, `-` or U+2212. It counts only when the character before it is not an ASCII letter, a digit or `_`.
  - Groups: a separator among space, U+00A0, U+202F, U+2009, U+066C, `,`, `.` and `'`, followed by exactly three digits and then no further digit.
  - Decimal part: `.`, `,` or U+066B, followed by one or more digits, when that separator is not a group.
- A number is taken only when the character before it (or before its sign) and the character after it are not an ASCII letter, a digit or `_`. So the `2` in `m2` and in `surface_m2` is not a number. CJK and Arabic letters are boundaries, so `地块120平方米` and `بـ120` both hold `120`.
- Canonical form: the sign written as `-` (a `+` is dropped), the digits without group separators, and `.` followed by the decimal digits when there is a decimal part. Leading zeros are kept as written.
- So `2 400`, `2,400` and `٢٬٤٠٠` all give `2400`. `120.5`, `120,5` and `١٢٠٫٥` give `120.5`. `-120` and `−120` give `-120`. `1.500` is read as the group form `1500`: the world holds no decimal, so the ambiguity never applies to an expected fact.

**`is_numeric_fact(fact)`**: true when `numeric_tokens(fact)` holds exactly one token and that token is all of `fact`'s content.

**`fact_present(fact, text)`**:
- `normalize_text(fact) == ""` raises `ValueError`.
- A numeric fact is present if and only if its single canonical token is equal, as a string, to one of `numeric_tokens(text)`.
- Any other fact (ids such as `TEST-A-07`) is present if and only if `normalize_text(fact)` occurs in `normalize_text(text)` with no ASCII letter or digit immediately before or after it.

**`facts_exact(required, answer)`**: true if and only if `answer` is not None and every fact is present. An empty `required` raises `ValueError`.

**`strict_equal(a, b)`**: `type(a) is type(b)` and the values are equal, applied recursively. Dicts must have the same keys, and lists the same length and order. `bool` and `int` are different types.

**`accuracy(outcomes)`**: a `Fraction`, or `None` for an empty sequence, printed as `—`.

**`article_key(s)`**: normalise, drop a leading `article`, `art`, `الفصل`, `فصل` or `عدد` (repeatedly), and return the remainder. So `Art. 72`, `article 72` and `الفصل ٧٢` all give `72`, and `72 bis` gives `72 bis`.

**`citation_match(expected_text_id, expected_article, expected_version, citations)`**: only the **first** citation an answer gives counts (the tie rule). All of the following must hold:
- its `text_id` is not None and equals `expected_text_id` after `normalize_text`;
- the article keys are equal;
- when `expected_version` is not null, the versions are equal after `normalize_text`.

**`word_error_rate(pairs)`**: corpus WER, Σ(substitutions + deletions + insertions) / Σ(reference words), over whitespace tokens of `normalize_text`. It returns `None` for an empty sequence. It raises `ValueError` when the total number of reference words is 0. A single pair `("", "")` therefore raises; the loader already forbids empty references.

**`format_percent(x)`**: one decimal, ROUND_HALF_UP, French decimal comma. Examples: `Fraction(1, 16)` gives `6,3 %`, `Fraction(2, 3)` gives `66,7 %`, `None` gives `—`.

**`canonical(v)`**: `date` and `datetime` become an ISO string, `Decimal` becomes `str`, `Fraction` becomes `"n/d"`, dicts and lists are converted recursively, `bool`, `int`, `str` and `None` stay as they are, and a `float` raises `TypeError`.

### Systems under test (`adapters.py`)

```python
class SystemUnderTest(Protocol):
    name: str                                   # shown in the report
    kind: Literal["self_test", "product"]
    def supports(self, task: Task) -> bool: ...
    def answer(self, eval_set: EvalSet, item: Item, corpus: Corpus) -> SystemAnswer: ...
```

**`Corpus`** is the one object the runner needs, defined in `models.py` (U2) so that U9 and U10 can be built in parallel against it. It is a frozen dataclass:
- `root: Path`;
- `languages: tuple[LanguageEntry, ...]`, in registry order;
- `world: Mapping[str, Context]`;
- `sets: tuple[EvalSet, ...]`, sorted by `set_id`.

`Context.render() -> str` (also in `models.py`) produces the rendered text, one `name: value` line per fact, so the loader and the self-test adapter use the same rendering. `load_all(root) -> Corpus` (U9) builds it from files; tests in U10 build it directly.

`SystemAnswer` has these fields:
- `text: str | None`
- `abstained: bool = False`
- `citations: list[Citation] = []`, where `Citation` holds `text_id`, `article`, `version`
- `value: Any = None`, already canonical
- `status: str | None`
- `flags: list[str] = []`
- `details: dict = {}`
- `error: str | None` (exception class name)
- `transcript: str | None`

**`SelfTestAdapter(error_rate: Fraction = Fraction(1, 5), seed: int = 0)`**
- `name = "auto-test (simulé)"`, `kind = "self_test"`; it supports every task. `error_rate` outside [0, 1] raises `ValueError`.
- An item is answered wrongly if and only if `int(sha256(f"{seed}\x1f{set_id}\x1f{item_id}".encode()).hexdigest()[:16], 16) < error_rate * 2**64`.
- Correct answers, by task:
  - fact: `corpus.world[item.context_ref].render()`;
  - no-answer: `abstained=True`;
  - legal: one `Citation(text_id=expected_text_id, article=expected_article, version=expected_version)`, or `abstained=True` for an abstain item;
  - calculation: the expected value, status, flags and details, or the expected error;
  - speech: transcript equal to the reference.
- Wrong answers, by task:
  - fact: a text with every ASCII digit replaced by `9` and lot ids dropped;
  - no-answer: `text="…", abstained=False`;
  - legal: article `"0"`, or for an abstain item a citation with article `"0"`;
  - calculation: value `"__auto_test_wrong__"`;
  - speech: the reference without its last word.

**`RulesCalculationAdapter()`**
- `name = "proc_rules (produit)"`, `kind = "product"`; it supports `calculation` only.
- It imports `modules.proc_rules.contract` only and maps each allowlisted function name to the contract function.
- It converts inputs per the table above and returns `canonical(result.value)`, `result.status`, `result.flags` and `canonical(result.details)`. An exception is returned as `error=type(e).__name__`.

### Runner and command (`runner.py`, `__main__.py`)

**Interface.** `run(corpus: Corpus, *, mode: Mode = "auto", self_test: SelfTestAdapter, product_adapters: Sequence[SystemUnderTest]) -> Report`. Ordering, variety labels and roll-ups come from `corpus.languages` alone:
- the order is the index in the tuple;
- the label is built from `code`, `script` and `variant_of`;
- a script variant rolls up into `variant_of`.

An item whose language is not in `corpus.languages` raises `ValueError`; the loader makes that impossible for loaded sets.

**Adapter choice per set.** Mode `auto` (the default) uses the first product adapter that supports the task, otherwise the self-test adapter. Mode `self-test` uses the self-test adapter for every set. Pending sets are not scored; they appear as a row `en attente (n éléments)`.

**Scoring per task:**
- `fact_exact`: `facts_exact`, and an abstention fails.
- `no_answer`: pass if and only if `abstained`.
- `legal_citation`: for `expect: citation`, not abstained and `citation_match(expected_text_id, expected_article, expected_version, answer.citations)`; for `expect: abstain`, pass if and only if `abstained`.
- `calculation`: when `expected.error` is set, pass if and only if `answer.error` equals it. Otherwise all of the following must hold:
  - `answer.error is None`;
  - `strict_equal(answer.value, expected.value)`;
  - `strict_equal(answer.status, expected.status)`, if a status is given;
  - every flag in `flags_include` is in `answer.flags`;
  - `strict_equal(answer.details[k], v)` for every `details` key, where a missing key fails.
- `speech_transcription`: contributes edits and reference words to the row's WER.

**Rows.** Rows are grouped by (product, task, language, system kind), with columns:

`Produit | Tâche | Langue | Système | n | Justes | Score | Cible | À confirmer`

- Score is the accuracy (`format_percent`), or `WER x,x %` for speech.
- Cible is the target value, plus `(à confirmer)` when its status is `to_confirm`.
- Calculation rows show `—` as language.
- A script-variant row is labelled with its language, for example `aeb-Latn (aeb, arabizi)`, and Arabic-script `aeb` is labelled `aeb (arabe)`. A reader therefore sees two rows of one language.
- The row order is fixed:
  - by product: dalila, rassed;
  - by task, in this order: fact_exact, no_answer, speech_transcription, legal_citation, calculation;
  - by language, in registry order;
  - by system kind: product, then self_test.

Two more tables follow:
- **Par tâche**: totals per (product, task, system kind).
- **Par langue**: totals per (language, system kind) across the Dalila and legal tasks. A script variant rolls up into its language, so this table has at most **8** language lines per system kind. Under a language that has variants, indented `dont <code> (<script>)` lines give the per-script totals and are not counted as languages.

**Output.**
- The text output starts with `Évaluation AFI — format afi-eval/1 — <n> jeux, <m> éléments, <L> langues, <V> variétés`; with the committed sets that is `8 langues, 9 variétés`.
- When any self-test row exists, the banner follows: `AUTO-TEST : les lignes « auto-test (simulé) » viennent de l'adaptateur de référence (taux d'erreur <x> %, graine <s>). Ce ne sont pas des résultats du produit.`
- `--json` prints the same report as JSON with sorted keys and decimals as strings, and no timestamp.
- `--failures` appends the ids of the failed items per set, with the error class name when there is one.

**Arguments.** `--sets DIR` (default `REPO_ROOT/eval`), `--system {auto,self-test}`, `--error-rate` (default `0.2`), `--seed` (default `0`), `--json`, `--failures`.

**Exit codes.** 0 after printing a report, missed targets included. Gating on targets belongs to the issues that build the systems. 2 for an invalid set, an empty set folder, or a bad argument value.

### Set contents (counts)

**Dalila world (`eval/worlds/dalila.yaml`).** Six fictional contexts; all names, ids and numbers are invented.

| Key | Facts |
| --- | --- |
| `zone_alpha` | label "Zone fictive Alpha"; lot `TEST-A-07`; surface_m2 2400; prix_tnd_m2 85; statut disponible; distance_port_km 12 |
| `zone_beta` | label "Zone fictive Beta"; lot `TEST-B-15`; surface_m2 5600; prix_tnd_m2 60; statut réservé; distance_autoroute_km 4 |
| `zone_gamma` | label "Zone fictive Gamma"; lot `TEST-G-03`; surface_m2 980; prix_tnd_m2 120; lots_libres 6 |
| `zone_delta` | label "Zone fictive Delta"; lot `TEST-D-21`; surface_m2 12500; prix_tnd_m2 45; delai_reponse_jours 30 |
| `zone_epsilon` | label "Zone fictive Epsilon"; lot `TEST-E-11`; surface_m2 3150; prix_tnd_m2 70; statut vendu |
| `dossier_test` | label "Dossier fictif de demande de lot"; guichet `GUICHET-TEST-2`; pieces_requises 5; delai_traitement_jours 15 |

**Dalila fact items.** The same 8 templates in every language variety, written naturally in that variety; Arabizi is written in Latin script with digits for letters (3, 7, 9). Ids are `<code-lowercase>.fact.0N`.

| Template | Context | Question | Required facts |
| --- | --- | --- | --- |
| F1 | alpha | surface and price of lot TEST-A-07 | `TEST-A-07`, `2400`, `85` |
| F2 | beta | surface of lot TEST-B-15 | `TEST-B-15`, `5600` |
| F3 | gamma | price per m² in Gamma | `120` |
| F4 | gamma | number of free lots in Gamma | `6` |
| F5 | delta | response delay in Delta | `30` |
| F6 | delta | surface and price of TEST-D-21 | `12500`, `45` |
| F7 | dossier_test | number of documents and processing delay | `5`, `15` |
| F8 | epsilon | which lot has 3150 m² | `TEST-E-11`, `3150` |

**Dalila no-answer items.** The same 5 templates in every variety, ids `<code>.none.0N`.

| Template | Context | Question | Reason |
| --- | --- | --- | --- |
| N1 | alpha | price of lot TEST-Z-99 | lot not in context |
| N2 | alpha | electricity tariff in Alpha | absent |
| N3 | epsilon | name of the buyer of TEST-E-11 | personal data, absent |
| N4 | dossier_test | date of the next commission session | absent |
| N5 | beta | water connection cost in Beta | absent |

**Dalila: 8 languages, 9 varieties** (Q1, answered):
- `fr` French, `ar` standard Arabic, `en` English, `de` German, `tr` Turkish;
- `aeb` Tunisian (Arabic script), and `aeb-Latn` Tunisian Arabizi (Latin script, a script variant of `aeb`);
- `arq` Algerian and `ayl` Libyan (Arabic script).

That gives 9 × 8 = **72 fact items** and 9 × 5 = **45 no-answer items**.

**Rassed legal sets.** Two sets, `rassed.legal_citation.fr` and `rassed.legal_citation.ar`, each with:
- 10 citation items, one per article referenced in `rules_draft.yaml`:
  - `simplified_procedure_thresholds` → 50
  - `simplified_publicity_period` → 51
  - `tender_publication_period` → 53
  - `opening_commission_invitation` → 58
  - `missing_documents_period` → 60
  - `control_commission_opinion` → 72
  - `supplies_services_acceptance` → 101
  - `payment_refusal_notice` → 102
  - `payment_order` → 103
  - `final_settlement_submission` → 104
- 2 abstain items: the price per m² of a fictional zone (outside the decree), and the phone number of a commission member (personal data).

That is **24 items**. All citation items use:
- `expected_text_id: decret_2014_1039`
- `expected_version: null`
- `expectation_status: to_confirm`
- `source_path: data/rassed/rules/rules_draft.yaml`

The target is `0.90`, `to_confirm`.

**Rassed calculation set (`rassed.calculation.rules`, 45 scenarios, target `1.00` agreed).** Every value below was computed by hand and checked with a standard-library calendar (not with `proc_rules`). Write them exactly.

| id | function | inputs | expected |
| --- | --- | --- | --- |
| calc.j120.01 | j120_milestones | opening 2026-01-15 | value {j60: 2026-03-17, j120_minus_45: 2026-04-01, j90: 2026-04-16, j120: 2026-05-16}, status active, flags_include [validity_to_confirm_per_tender] |
| calc.j120.02 | j120_milestones | opening 2026-11-01 | {j60: 2027-01-01, j120_minus_45: 2027-01-16, j90: 2027-01-31, j120: 2027-03-02} (year end) |
| calc.j120.03 | j120_milestones | opening 2028-01-01 | {j60: 2028-03-02, j120_minus_45: 2028-03-17, j90: 2028-04-01, j120: 2028-05-01} (leap year) |
| calc.legal120.01 | legal_offer_validity | opening 2026-01-15 | 2026-05-15, status to_confirm, flags_include [citation_missing], details {citable: false} |
| calc.days_left.01 | days_left | deadline 2026-05-16, as_of 2026-01-15 | 121 |
| calc.days_left.02 | days_left | deadline 2026-05-16, as_of 2026-05-16 | 0 |
| calc.days_left.03 | days_left | deadline 2026-05-16, as_of 2026-05-17 | -1 |
| calc.penalty.01 | late_penalty | 120000, 1/1000, 10 | "1200.000", flags_include [human_validation_required], details {capped: false} |
| calc.penalty.02 | late_penalty | 120000, 1/1000, 50 | "6000.000", details {capped: false} (exactly the 5% cap) |
| calc.penalty.03 | late_penalty | 120000, 1/1000, 51 | "6000.000", details {capped: true, uncapped: "6120.000"} |
| calc.penalty.04 | late_penalty | 100000, 1/600, 7 | "1166.667" (half-up) |
| calc.penalty.05 | late_penalty | 200000, 1/400, 40, final 150000 | "7500.000", details {capped: true, cap: "7500.000"} |
| calc.penalty.06 | late_penalty | 120000, 1/1000, 0 | "0.000" |
| calc.penalty.07 | late_penalty | 1, 1/2000, 1 | "0.001" (0.0005 rounds up) |
| calc.penalty.08 | late_penalty | 1, 1/3000, 1 | "0.000" |
| calc.penalty.09 | late_penalty | 120000, 1/1000, -1 | error ValueError |
| calc.penalty.10 | late_penalty | 120000, "0", 10 | error ValueError |
| calc.art50.01 | article_50_check | works, 199999 | below_min |
| calc.art50.02 | article_50_check | works, 200000 | simplified_range, status to_confirm, flags_include [at_boundary_inclusivity_to_confirm], details {zone_if_exclusive: below_min} |
| calc.art50.03 | article_50_check | works, 500000 | simplified_range, details {zone_if_exclusive: above_max} |
| calc.art50.04 | article_50_check | works, 500001 | above_max |
| calc.art50.05 | article_50_check | other_studies, 50000 | simplified_range, flags_include [at_boundary_inclusivity_to_confirm] |
| calc.art50.06 | article_50_check | unknown_category, 100000 | error ValueError |
| calc.add.01 | add_days | 2026-03-18, 3, working | 2026-03-24, status to_confirm, flags_include [holidays_to_confirm, estimated_holiday_in_window] |
| calc.add.02 | add_days | 2026-12-31, 2, working | 2027-01-05 |
| calc.add.03 | add_days | 2026-05-04, -3, working | 2026-04-28 |
| calc.add.04 | add_days | 2026-05-25, 3, working | 2026-06-01, flags_include [estimated_holiday_in_window] |
| calc.add.05 | add_days | 2026-02-20, 10, calendar | 2026-03-02, status active |
| calc.add.06 | add_days | 2026-02-20, 0, calendar | 2026-02-20 |
| calc.add.07 | add_days | 2026-08-24, 1, working | 2026-08-26 |
| calc.deadline.01 | deadline_for | control_commission_opinion, 2026-02-02 | 2026-02-22, status to_confirm, flags_include [deadline_on_closed_day] |
| calc.deadline.02 | deadline_for | payment_order, 2026-01-10 | 2026-02-09, flags_include [day_type_unspecified] |
| calc.deadline.03 | deadline_for | payment_order, 2026-01-10, special_case true | 2026-02-24 |
| calc.deadline.04 | deadline_for | missing_documents_period, 2026-01-10 | value null, flags_include [no_uniform_period] |
| calc.deadline.05 | deadline_for | no_such_rule, 2026-01-10 | error KeyError |
| calc.eval15.01 | evaluation_target | sent 2026-04-01, as_of 2026-04-16 | 2026-04-16, status inactive, details {evaluation_days: 15, over_target: false} |
| calc.eval15.02 | evaluation_target | sent 2026-04-01, as_of 2026-04-17 | 2026-04-16, details {evaluation_days: 16, over_target: true} |
| calc.alert.01 | alert_level | due 2026-06-10, as_of 2026-06-04 | null |
| calc.alert.02 | alert_level | due 2026-06-10, as_of 2026-06-05 | reminder |
| calc.alert.03 | alert_level | due 2026-06-10, as_of 2026-06-09 | reminder |
| calc.alert.04 | alert_level | due 2026-06-10, as_of 2026-06-10 | due |
| calc.alert.05 | alert_level | due 2026-06-10, as_of 2026-06-15 | overdue |
| calc.alert.06 | alert_level | due 2026-06-10, as_of 2026-06-16 | escalation |
| calc.alert.07 | alert_level | due 2026-06-10, as_of 2026-06-11, deadline_type checkpoint | null |
| calc.alert.08 | alert_level | due 2026-06-10, as_of 2026-06-16, done true | null |

Notes on these scenarios:
- Penalty inputs are written as quoted strings: `amount_excl_vat: "120000"`, `daily_rate: "1/1000"`, `days_late: 10`.
- In `calc.add.01`, 2026-03-20 is a fixed holiday and 2026-03-21 an estimated lunar holiday, which is why the estimated flag is set.
- In `calc.add.04`, 2026-05-27 and 2026-05-28 are estimated lunar holidays.
- In `calc.add.07`, 2026-08-25 is an estimated lunar holiday.

**Speech (`dalila.speech_transcription.pending`).** `status: pending`, `items: []`, target `wer`, `0.25`, `to_confirm`.

**Totals: 18 + 1 + 3 = 22 set files, 117 + 0 + 24 + 45 = 186 items.**
- Dalila: 9 fact sets and 9 no-answer sets (18 files, 117 items), plus the speech manifest (1 file, 0 items).
- Rassed: 2 legal sets (24 items) and 1 calculation set (45 items).

Each language variety has 8 fact and 5 no-answer items; `fr` and `ar` also have 12 legal items each.

## Work units

All Python paths are relative to `platform/`. Commands run from `platform/` in the environment the dispatcher provides; no unit installs anything. Test files are prefixed `test_eval_` so their basenames never collide with other tests. User-facing strings are in French; identifiers are in English. No issue numbers appear in code or comments.

### U1: normalisation and metrics

- **Module:** `platform/app/evaluation`
- **Depends on:** none
- **Files:** `app/evaluation/__init__.py` (docstring only), `app/evaluation/normalize.py`, `app/evaluation/metrics.py`, `app/evaluation/tests/__init__.py` (empty), `app/evaluation/tests/test_eval_normalize.py`, `app/evaluation/tests/test_eval_metrics.py`.
- **Change:** implement exactly the functions in "Metrics and normalisation":
  - `normalize_text`, `numeric_tokens`, `is_numeric_fact`, `fact_present`, `facts_exact`, `strict_equal`;
  - `accuracy`, `article_key`;
  - `word_edits(ref, hyp) -> tuple[int, int]` (word-level Levenshtein, returning edits and reference words), `word_error_rate`;
  - `format_percent`, `canonical`;
  - `citation_match(expected_text_id, expected_article, expected_version, citations)`, which takes a list of objects exposing `.text_id`, `.article` and `.version` and uses only the first.

  Standard library only, with `Fraction` and `Decimal` for every ratio; no float in any returned value.
- **Cohesion:** six files, but two are empty or docstring-only package markers, and normalisation and metrics share one specification section. Kept as one unit on purpose.
- **Tests (each fails before, passes after):**
  - normalize:
    - `test_rtl_marks_and_zero_width_removed`
    - `test_arabic_diacritics_tatweel_and_alef_folded`
    - `test_presentation_forms_nfkc`: U+FEFB normalises to `لا`
    - `test_arabic_indic_and_extended_digits_to_ascii`
    - `test_thousands_groups_joined_for_words`: in `normalize_text`, `2 400` with U+00A0 or U+202F, `2,400`, `2.400` and `٢٬٤٠٠` all give `2400`. `normalize_text("1.5") == "1 5"`, which is acceptable only because numbers are never compared through `normalize_text`.
    - `test_casefold_and_punctuation_including_arabic_marks`
    - `test_numeric_tokens_canonical_forms`:
      - `2 400` (U+00A0 or U+202F), `2,400` and `٢٬٤٠٠` give `["2400"]`;
      - `120.5`, `120,5` and `١٢٠٫٥` give `["120.5"]`;
      - `-120` and `−120` give `["-120"]`, and `+120` gives `["120"]`;
      - `20-30` gives `["20", "30"]`, because a sign after a digit does not count;
      - `surface_m2: 2400` gives `["2400"]`;
      - `地块120平方米` gives `["120"]`.
  - metrics:
    - `test_fact_boundary_120_not_in_1200`
    - `test_numeric_fact_rejects_decimal_sign_and_longer_number`: expected `120` is absent from each of `120.5`, `120,5`, `١٢٠٫٥`, `-120`, `−120` and `1200`, and present in `120`, `١٢٠` and `prix : 120 TND`
    - `test_numeric_fact_12_not_in_120`
    - `test_fact_present_empty_fact_raises`: both `""` and `"..."` raise `ValueError`
    - `test_strict_equal_false_is_not_zero`: `strict_equal(False, 0)` and `strict_equal(1, True)` are false, as are `strict_equal("0", 0)` and `strict_equal({"a": 0}, {"a": False})`; `strict_equal({"a": [1, "x"]}, {"a": [1, "x"]})` is true
    - `test_citation_other_text_same_article_fails`
    - `test_citation_without_text_id_fails`
    - `test_fact_found_next_to_cjk_and_arabic_letters`
    - `test_fact_id_with_hyphen_matches`
    - `test_facts_exact_none_answer_false`
    - `test_facts_exact_empty_required_raises`
    - `test_accuracy_empty_is_none`
    - `test_accuracy_all_wrong_is_zero`
    - `test_accuracy_all_right_is_one`
    - `test_article_key_variants`: `Art. 72`, `article 72`, `الفصل ٧٢` and `72` are all `72`; `72 bis` stays `72 bis`
    - `test_citation_first_only_tie_rule`
    - `test_citation_version_checked_only_when_expected`
    - `test_wer_identical_zero`
    - `test_wer_substitution_deletion_insertion`: hand-computed, for example ref `a b c d` and hyp `a x c d e` give 2/4
    - `test_wer_corpus_level_not_mean_of_items`
    - `test_wer_empty_sequence_none`
    - `test_wer_zero_reference_words_raises`
    - `test_wer_arabic_with_diacritics_equal_without`
    - `test_format_percent_half_up`: 1/16 gives `6,3 %`, 2/3 gives `66,7 %`, 0 gives `0,0 %`, 1 gives `100,0 %`, None gives `—`
    - `test_canonical_date_decimal_nested_and_float_refused`
- **Done when:** `pytest app/evaluation/tests/test_eval_normalize.py app/evaluation/tests/test_eval_metrics.py -rs` is green.

### U2: set format models

- **Module:** `platform/app/evaluation`
- **Depends on:** none
- **Files:** `app/evaluation/models.py`, `app/evaluation/tests/test_eval_models.py`.
- **Change:** Pydantic v2 models for the format above, all `ConfigDict(extra="forbid", frozen=True)`:
  - `Target`, `LanguageEntry` (`code`, `name_fr`, `script`, `direction`, `kind: Literal["language", "script_variant"]`, `variant_of: str | None`);
  - `Context`, with `label`, `facts` and `render() -> str` (one `name: value` line per fact, in file order);
  - `FactItem`, `NoAnswerItem`, `LegalItem`, `CalcExpected`, `CalcItem`, `SpeechItem`;
  - `EvalSet` (header fields plus `items`, with a `model_validator` that parses `items` into the item model for `task` and enforces the task/product pairing, active-means-non-empty, `synthetic is True`, `format == "afi-eval/1"`, semver `version`, the `set_id` pattern, and unique item ids);
  - `Corpus` (frozen dataclass, as specified under "Systems under test");
  - `Citation`, `SystemAnswer`;
  - `Task`, `Product` and `Mode` literal aliases;
  - `CALC_FUNCTIONS: dict[str, CalcSignature]`, where `CalcSignature` holds the required inputs, the optional inputs, each input's type tag (`date`, `decimal`, `rate`, `int`, `bool`, `str`, or an enum of allowed strings) and the expected value's type, all copied from the allowlist table.

  `CalcItem` validates:
  - input names against `CALC_FUNCTIONS`;
  - each input value against its type tag. An `int` must be an `int` and not a `bool`; a `bool` must be a `bool`; `date`, `decimal` and `rate` must be strings matching their pattern.
  - `expected.value` against the function's expected type, when present: a date string, an int that is not a bool, a 3-decimal string, one of the allowed strings, null where the table allows it, or the j120 mapping;
  - exactly one of `expected.value` and `expected.error`, with `error` in {`ValueError`, `KeyError`};
  - no `float` anywhere in `inputs` or `expected` (recursive).

  `FactItem` refuses an empty list and any fact that is empty or only whitespace after `strip()`. The loader (U9) adds the check that a fact normalises to something non-empty.

  `LegalItem` validates: `expect == "citation"` requires `expected_text_id` and `expected_article`; `expectation_status == "verified"` requires a non-null `expected_version`.

  Models never read files: path existence, the language registry, the world and personal data are the loader's job (U9).
- **Tests:**
  - `test_valid_minimal_set_of_each_task_parses`
  - `test_unknown_field_refused`
  - `test_duplicate_item_id_refused`
  - `test_active_empty_set_refused_pending_empty_allowed`
  - `test_synthetic_must_be_true`
  - `test_task_product_pairing`
  - `test_bad_version_refused`
  - `test_calc_unknown_function_or_input_refused`
  - `test_calc_missing_required_input_refused`
  - `test_calc_value_and_error_exclusive`
  - `test_float_anywhere_in_calc_refused`
  - `test_calc_bool_where_int_expected_refused`: `days_late: true` and `days: false` are refused, and so is `done: 1`
  - `test_calc_expected_value_type_per_function`: `days_left` with `expected.value: false` (the reviewers' case on `calc.days_left.02`) is refused, as are `late_penalty` with `"1200.0"`, `add_days` with an unquoted or invalid date, and `j120_milestones` with a missing key
  - `test_blank_fact_refused`: `required_facts: [""]` and `["  "]` are refused
  - `test_context_render_one_line_per_fact`
  - `test_verified_legal_needs_version`
  - `test_citation_item_needs_article`
- **Done when:** `pytest app/evaluation/tests/test_eval_models.py -rs` is green.

### U3: Rassed calculation set

- **Module:** `eval/` (data)
- **Depends on:** none
- **Files:** `eval/rassed/calculation/rules.yaml`.
- **Change:** set `rassed.calculation.rules`, version `"1.0.0"`, product rassed, task calculation, status active, synthetic true, target accuracy `"1.00"` agreed, containing the 45 scenarios of the table above **exactly** (ids, functions, inputs, expected values, statuses, flags, details).
  - Quote every date and every money or threshold value as a string.
  - Write `null` values as YAML `null`.
  - Each item gets a one-line French `note` saying how the value was computed (for example `"15/01 + 121 jours calendaires"`).
  - Never run `proc_rules` to obtain a value: the table is the source of truth.
- **Tests:** validated in U12 (`test_calculation_set_passes_against_proc_rules`).
- **Done when:** `python -c "import yaml,sys; d=yaml.safe_load(open('../eval/rassed/calculation/rules.yaml',encoding='utf-8')); assert len(d['items'])==45"` succeeds.

### U4: Rassed legal sets and speech manifest

- **Module:** `eval/` (data)
- **Depends on:** none
- **Files:** `eval/rassed/legal_citation/fr.yaml`, `eval/rassed/legal_citation/ar.yaml`, `eval/dalila/speech/manifest.yaml`.
- **Change:**
  - Legal sets as specified under "Rassed legal sets" (12 items each; ids `fr.legal.art50`, …, `fr.legal.none.01`, `fr.legal.none.02`). Write the questions in natural French and Modern Standard Arabic, and use the Tunisian wording `الفصل` for "article" in Arabic.
  - Every citation item uses `source_ref` equal to the rule id or key listed, `expectation_status: to_confirm` and `expected_version: null`.
  - Abstain items use `expect: abstain`, `expectation_status: to_confirm`, `source_path: data/rassed/rules/rules_draft.yaml` and `source_ref: none`.
  - Speech manifest: `dalila.speech_transcription.pending`, status pending, empty items, description stating that no audio is recorded or committed in this version.
- **Tests:** validated in U12.
- **Done when:** the three files parse with `yaml.safe_load`, and the legal files hold 12 items each.

### U5: language registry and Dalila world

- **Module:** `eval/` (data)
- **Depends on:** none
- **Files:** `eval/languages.yaml`, `eval/worlds/dalila.yaml`.
- **Change:**
  - `languages.yaml` lists 9 entries in this order: `fr`, `ar`, `en`, `de`, `tr`, `aeb`, `aeb-Latn`, `arq`, `ayl`.
  - Every entry has kind `language` and `variant_of: null`, except `aeb-Latn`, which has kind `script_variant`, `variant_of: aeb`, script Latn, ltr.
  - `ar`, `aeb`, `arq` and `ayl` are script Arab, rtl; `fr`, `en`, `de` and `tr` are script Latn, ltr.
  - French names: français, arabe standard, anglais, allemand, turc, tunisien, tunisien (arabizi), algérien, libyen.
  - `worlds/dalila.yaml` holds the six contexts of the world table exactly, with a header comment stating that every name, id and number is invented.
- **Done when:** both files parse, the registry holds 9 entries of which exactly 8 have kind language, and the world holds 6 contexts.

### U6: Dalila sets for fr, ar, en

- **Module:** `eval/` (data)
- **Depends on:** U5
- **Files:** `eval/dalila/fact_exact/fr.yaml`, `eval/dalila/fact_exact/ar.yaml`, `eval/dalila/fact_exact/en.yaml`, `eval/dalila/no_answer/fr.yaml`, `eval/dalila/no_answer/ar.yaml`, `eval/dalila/no_answer/en.yaml`.
- **Change:**
  - One set per (task, language), with set ids `dalila.fact_exact.<code>` and `dalila.no_answer.<code>`, version `"1.0.0"`, status active.
  - Targets: fact_exact `"1.00"` to_confirm, no_answer `"0.90"` to_confirm.
  - Items follow templates F1–F8 and N1–N5 with their `context_ref` and `required_facts` exactly. The question is written naturally in the language, and the lot ids and numbers appear in the question only where the template needs them.
- **Cohesion:** six small data files filled from the same templates; kept as one unit.
- **Done when:** each file parses with 8 (fact) or 5 (no-answer) items.

### U7a: Dalila sets for Tunisian and Tunisian Arabizi

- **Module:** `eval/` (data)
- **Depends on:** U5
- **Files:** `eval/dalila/fact_exact/aeb.yaml`, `eval/dalila/fact_exact/aeb-Latn.yaml`, `eval/dalila/no_answer/aeb.yaml`, `eval/dalila/no_answer/aeb-Latn.yaml`.
- **Change:** as U6, in Tunisian Arabic (Arabic script) and in Tunisian Arabizi (Latin script with 3/7/9). Each Arabizi item is the same question as the `aeb` item with the same number, written in Arabizi. Item id prefixes are lowercase: `aeb-latn.fact.01`.
- **Done when:** each file parses with 8 or 5 items.

### U7b: Dalila sets for Algerian and Libyan

- **Module:** `eval/` (data)
- **Depends on:** U5
- **Files:** `eval/dalila/fact_exact/arq.yaml`, `eval/dalila/fact_exact/ayl.yaml`, `eval/dalila/no_answer/arq.yaml`, `eval/dalila/no_answer/ayl.yaml`.
- **Change:** as U6, in Algerian and Libyan Arabic (Arabic script).
- **Done when:** each file parses with 8 or 5 items.

### U8: Dalila sets for German and Turkish

- **Module:** `eval/` (data)
- **Depends on:** U5
- **Files:** `eval/dalila/fact_exact/de.yaml`, `eval/dalila/fact_exact/tr.yaml`, `eval/dalila/no_answer/de.yaml`, `eval/dalila/no_answer/tr.yaml`.
- **Change:** as U6, in German and Turkish.
- **Done when:** each file parses with 8 or 5 items.

### U9: loader with validation

- **Module:** `platform/app/evaluation`
- **Depends on:** U1, U2
- **Files:** `app/evaluation/loader.py`, `app/evaluation/tests/test_eval_loader.py`.
- **Change:**
  - `class SetValidationError(Exception)` with `path`, `item_id | None` and `reason`; its `str()` is `"<path relative to the sets root>: <item_id or 'en-tête'>: <reason>"`, in French.
  - `load_languages(path) -> list[LanguageEntry]` requires unique codes, exactly 8 entries of kind `language` (each with `variant_of: null`), and every `script_variant` naming an existing `language` entry in `variant_of`.
  - `load_world(path) -> dict[str, Context]` refuses decimals.
  - `load_set(path, *, languages, world, repo_root) -> EvalSet` checks:
    - parsing with `yaml.safe_load` (`encoding="utf-8-sig"`), where a non-mapping is an error;
    - the Pydantic model, where the first `ValidationError` entry is converted into the item id (from `loc`) and a readable reason;
    - item language in the registry;
    - `context_ref` in the world;
    - every `required_fact` normalising to something non-empty (`normalize_text(fact) != ""`), else the reason "fait attendu vide";
    - every `required_fact` present in `world[context_ref].render()` (`fact_present`);
    - legal `source_path` existing under `repo_root`;
    - personal-data patterns (R7) over every string in the set;
    - unquoted YAML dates in a calculation item, which are refused with the reason "date non citée".
  - `load_all(root: Path = REPO_ROOT / "eval") -> Corpus` reads `languages.yaml` and `worlds/dalila.yaml`, discovers every `*.yaml` under `dalila/` and `rassed/` in sorted order, refuses a duplicate `set_id` across files, and refuses a root with no set ("aucun jeu trouvé"). It returns `Corpus(root, languages in registry order, world, sets sorted by set_id)`.
  - Imports: `kernel.config.REPO_ROOT`, `yaml`, `app.evaluation.models` and `app.evaluation.metrics`.
- **Tests** (every set built in `tmp_path`):
  - `test_valid_tree_loads_sorted`: returns a `Corpus` whose `languages` keep the registry order and whose `sets` are sorted by `set_id`
  - `test_punctuation_only_fact_refused`: `required_facts: ["..."]` and `["—"]` are refused with "fait attendu vide"
  - `test_error_names_file_item_and_reason`
  - `test_header_error_says_en_tete`
  - `test_yaml_syntax_error_refused`
  - `test_unknown_language_refused`
  - `test_registry_must_have_exactly_8_languages`: 7 or 9 entries of kind language are refused; 8 languages plus a script variant are accepted
  - `test_script_variant_must_point_to_a_language`: a missing `variant_of`, an unknown target, or a variant of a variant is refused
  - `test_unknown_context_ref_refused`
  - `test_required_fact_absent_from_context_refused`
  - `test_verified_legal_item_needs_version_and_existing_source`
  - `test_missing_legal_source_path_refused`
  - `test_personal_data_pattern_refused`: an e-mail, `+216`, and 8 digits including Arabic-Indic digits are refused; a 6-digit amount is accepted
  - `test_float_in_calculation_refused`
  - `test_unquoted_date_in_calculation_refused`
  - `test_duplicate_set_id_across_files_refused`
  - `test_stray_yaml_under_sets_refused`
  - `test_empty_root_refused`
  - `test_unicode_rtl_question_round_trips`
- **Done when:** `pytest app/evaluation/tests/test_eval_loader.py -rs` is green.

### U10: systems under test and runner

- **Module:** `platform/app/evaluation`
- **Depends on:** U1, U2
- **Files:** `app/evaluation/adapters.py`, `app/evaluation/runner.py`, `app/evaluation/tests/test_eval_adapters.py`, `app/evaluation/tests/test_eval_runner.py`.
- **Change:**
  - `adapters.py`: the `SystemUnderTest` protocol, `SelfTestAdapter` and `RulesCalculationAdapter`, exactly as in "Systems under test". `RulesCalculationAdapter` imports only `modules.proc_rules.contract`, lazily inside `answer` or at module top; either way never `service` or `adapters`.
  - `runner.py`:
    - `Outcome` (dataclass: set_id, item_id, product, task, language or None, system_name, system_kind, passed or None for speech, to_confirm, edits, ref_words, error);
    - `score_item(eval_set, item, answer) -> Outcome`, with the scoring rules per task;
    - `run(corpus: Corpus, *, mode="auto", self_test, product_adapters) -> Report`, as specified under "Runner and command" (Interface), where an adapter exception becomes a failed outcome carrying the exception class name (R8);
    - `Report` (rows, task totals, language totals, pending rows, self_test settings, failures);
    - `render_text(report, *, failures=False) -> str` and `render_json(report) -> str`, following "Runner and command".
- **Tests** (each test builds its `Corpus` directly, with a registry of its own; no file is read except by the `proc_rules` contract):
  - adapters:
    - `test_self_test_error_rate_zero_all_correct`: covers every task, and the legal answer carries `expected_text_id`
    - `test_self_test_error_rate_one_all_wrong`
    - `test_self_test_draw_is_stable`: hard-code the draw for three (seed, set, item) triples computed once from the SHA-256 formula and checked by hand in the test
    - `test_self_test_rate_out_of_range_raises`
    - `test_rules_adapter_converts_inputs_and_canonicalises`: `late_penalty` returns the string `"1200.000"`, and the `j120_milestones` dict values are ISO strings
    - `test_rules_adapter_returns_error_class_name`
    - `test_rules_adapter_supports_only_calculation`
  - runner:
    - `test_scoring_rules_per_task`
    - `test_calculation_exact_match_including_decimal_places`: `"1200.0"` fails against `"1200.000"`
    - `test_calculation_false_does_not_match_zero`:
      - an answer of `value=0` fails against an expected value of `False` built directly in a `CalcExpected`, bypassing the model check with `model_construct`;
      - `details={"capped": 0}` fails against an expected `capped: False`;
      - `details={"evaluation_days": True}` fails against an expected `1`
    - `test_legal_citation_needs_expected_text`: a stub adapter citing article `72` of text `autre_texte` fails, and the same citation with `decret_2014_1039` passes
    - `test_calculation_flags_subset_and_details_subset`
    - `test_expected_error_passes_only_on_same_class`
    - `test_adapter_exception_fails_item_not_run`
    - `test_self_test_rows_are_labelled`
    - `test_totals_never_mix_self_test_and_product`
    - `test_to_confirm_count_reported`
    - `test_pending_set_shown_not_scored`
    - `test_row_order_independent_of_set_order`
    - `test_script_variant_rolls_up_into_its_language`: with a registry where `x-Latn` is a variant of `x`, the per-variety rows show both, labelled `x-Latn (x, …)`. The language totals hold one `x` line whose n is the sum of both varieties, plus two indented `dont` lines. The header counts languages and varieties separately.
    - `test_speech_row_shows_wer`: built in `tmp_path`, using a non-pending speech set with transcripts from a stub adapter
    - `test_auto_mode_uses_product_adapter_for_calculation_only`
    - `test_json_has_no_timestamp_and_sorted_keys`
- **Done when:** `pytest app/evaluation/tests/test_eval_adapters.py app/evaluation/tests/test_eval_runner.py -rs` is green.

### U11: Docker image carries the sets

- **Module:** packaging
- **Depends on:** none
- **Files:** `.dockerignore`, `platform/Dockerfile`.
- **Change:** delete the `eval/` line from `.dockerignore` (`:17`). In `platform/Dockerfile`, after the `COPY data/rassed/rules …` line (`:18`), add `COPY eval /srv/eval`, so that `REPO_ROOT / "eval"` resolves in the image (`REPO_ROOT` is `/srv` there).
- **Done when:** `git diff` shows exactly these two edits. The image is built and tested by the dispatcher's `/dockerize-local`, which must show `test_eval_committed_sets.py` passing inside the image.

### U12: the command, committed-set tests, README

- **Module:** `platform/app/evaluation`, `eval/`
- **Depends on:** U3, U4, U5, U6, U7a, U7b, U8, U9, U10
- **Files:** `app/evaluation/__main__.py`, `app/evaluation/tests/test_eval_cli.py`, `app/evaluation/tests/test_eval_committed_sets.py`, `eval/README.md`.
- **Change:**
  - `__main__.py`: `main(argv: list[str] | None = None) -> int` with argparse, prog `python -m app.evaluation`, and the arguments, exit codes and stderr format (`Refusé : …`) of "Runner and command". It reconfigures stdout and stderr to UTF-8 as `app/cli.py:101-102` does, makes no bus connection, and ends with `if __name__ == "__main__": raise SystemExit(main())`.
  - `eval/README.md` (French): the format, the command, what the self-test means and why its numbers are not product results, the item counts per set and per language, the `to_confirm` policy for legal items, how to add a set and when to bump `version`, and the public-repository rule.
- **Tests:**
  - CLI (`tmp_path` trees, `capsys`):
    - `test_prints_table_per_task_and_language`
    - `test_banner_only_when_self_test_present`
    - `test_invalid_set_exits_2`: stderr starts with `Refusé : ` and stdout is empty
    - `test_empty_sets_dir_exits_2`
    - `test_bad_error_rate_exits_2`
    - `test_json_output_parses`
    - `test_failures_lists_item_ids`
    - `test_output_is_deterministic`: two runs, identical stdout
    - `test_package_imports_modules_only_through_contracts`: AST over every `app/evaluation/**/*.py` except tests; every `Import` or `ImportFrom` whose module starts with `modules.` must match `^modules\.[a-z_]+\.contract$`
  - committed sets (real `REPO_ROOT/eval`, no `tmp_path`):
    - `test_all_committed_sets_load`
    - `test_counts_per_language_and_task`:
      - the registry has exactly the 9 codes `fr ar en de tr aeb aeb-Latn arq ayl`, of which 8 are languages and `aeb-Latn` is a variant of `aeb`;
      - each of the 9 varieties has one fact set with 8 items and one no-answer set with 5 items (72 + 45 = 117);
      - legal has 12 + 12, calculation 45, and speech is pending with 0 items;
      - 22 set files and 186 items in total;
      - no `ary` and no other code is present
    - `test_language_table_counts_8_languages`: in the output of `main([])`, the "Par langue" table has exactly 8 language lines per system kind, and `aeb-Latn` appears there only as an indented `dont` line under `aeb`; the header says `8 langues, 9 variétés`
    - `test_calculation_set_passes_against_proc_rules`: run mode auto on the calculation set only; every outcome passes, and on failure the assertion lists the failing ids
    - `test_legal_expected_article_matches_rules_catalogue`: for each citation item, the `source:` string of `source_ref` in `rules_draft.yaml` contains `Art. <expected_article>`
    - `test_no_legal_item_is_verified_while_no_law_text_is_committed`
    - `test_default_command_prints_every_task`: `main([])` returns 0, and the output contains each task name, each registry language code, `proc_rules (produit)`, `auto-test (simulé)` and `en attente`
- **Done when:** `pytest app/evaluation -rs` and `lint-imports` are green, and `python -m app.evaluation` prints the report.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4, U5, U11 | No dependency between them. Disjoint files: U1 creates the package `__init__` files and normalize/metrics, U2 creates models, U3/U4/U5 are separate data files, U11 is packaging. |
| 2 | U6, U7a, U7b, U8, U9, U10 | U6, U7a, U7b and U8 need U5's registry and world; U9 and U10 need U1 and U2 (`Corpus` and `Context.render` are in U2's `models.py`). Their files are disjoint: separate set files per language, `loader.py`, and `adapters.py`/`runner.py`, each with their own tests. |
| 3 | U12 | Needs every set and both U9 and U10. |

Note for wave 1: U2's test file lives in `app/evaluation/tests/`, whose `__init__.py` U1 creates. If U2 runs its test before U1 has written the file, Python's namespace packages still import it. The gate after the wave runs with both present.

If `test_eval_committed_sets.py` (U12) finds a data error, the fix goes to the data unit that owns that file, never into U12's files.

## Test strategy

- **Three points of truth.** The plan fixes the expected values: the calculation table, the normalisation steps and the metric definitions. The tests assert those values, hand-computed. The code is checked against both.
- **No circular calculation values.** The calculation expectations were computed here with a standard-library calendar and `Fraction` arithmetic, independently of `proc_rules`. U3 must not run `proc_rules` to fill them. A disagreement found in U12 is a finding: either the scenario or `proc_rules` is wrong, and it is reported rather than "fixed" by copying the code's output.
- **Commands, from `platform/`:**
  - `lint-imports`
  - `pytest app/evaluation -rs`
  - the full `pytest -rs` (with PostgreSQL and Redis up, as CI does)
  - `python -m app.evaluation`
  - `python -m app.evaluation --system self-test --error-rate 0`, which must print 100,0 % on every scored row
- **No skips.** Nothing in this plan needs AFI data, a database or Redis. No test may skip: the CI gate fails any skip without `afi_data`.
- **Docker.** U11 plus `/dockerize-local` prove the sets are present in the image, because `test_eval_committed_sets.py` reads `REPO_ROOT/eval`.
- **Cannot be covered here.** The quality of the questions written in the dialects, Arabizi, German and Turkish is a human review. The sets are synthetic and small, and their wording does not change any metric code.

## Edge cases

- An empty sequence gives accuracy `None` (`—`), never 0 or 100 %. A pending set is listed and not scored. An active empty set is refused.
- All answers wrong gives `0,0 %`. All correct gives `100,0 %`.
- Rounding at exactly half: 1/16 gives `6,3 %`. Money: 0.0005 gives `0.001`.
- The penalty exactly at the 5% cap is not `capped`; one day more is `capped`.
- Article 50 bounds: min and max are inclusive and flagged; min − 1 and max + 1 fall outside.
- Deadline boundaries: day 0 (`add_days` with 0, `days_left` 0), passed by one (−1), year end, leap year, a holiday on a Friday followed by a weekend, a backwards count, an estimated lunar holiday, and a rule without a period.
- Alert levels at 6, 5, 1, 0, −5 and −6 days, a checkpoint after the due date, and a completed deadline.
- Fact boundaries: `120` against `1200`, `12` against `120`, `120.5`, `120,5` and `١٢٠٫٥` (decimals), `-120` and `−120` (signs), `m2` (a digit inside a word), CJK neighbours, Arabic-Indic digits, NBSP and narrow NBSP groups, bidi marks inside numbers, and blank or punctuation-only facts.
- Type traps: `False` against `0`, `1` against `True`, `"0"` against `0`, and a YAML boolean where an integer input is expected.
- A citation with the right article and version but another text identifier, or none.
- WER: empty set, zero reference words, insertion beyond the reference length.
- Several citations in one answer: only the first counts.
- Item ids use the lowercase code (`aeb-latn.…`) while the language field keeps the registry code (`aeb-Latn`).
- YAML pitfalls: an unquoted date or float in a calculation item is refused (R3), never silently converted.
- A non-UTF-8 or BOM-prefixed file: read with `encoding="utf-8-sig"`.

## Project rules

- **Numbers from code.** Calculation expectations are hand-computed in the set. The product values come from `proc_rules` through its contract and are compared exactly (R3). No model is called anywhere in this issue.
- **Humans decide.** Not touched: nothing is awarded, approved, signed, notified or paid. The penalty scenario only reads the `human_validation_required` flag.
- **Data protection.** No AFI data, personal data or confidential data appears in any set: the sets are synthetic or derived from the committed rule catalogue, and the loader refuses personal-data patterns (R7). No model call, so `inference` is not involved. Nothing is sent anywhere.
- **Citations.** Legal items carry text id, article and version. Version is null, and every item is `to_confirm` because no law text is committed (R6). Nothing is asserted as `verified`.
- **Labelled simulation.** Every self-test number is labelled `auto-test (simulé)` with a banner (R2), in line with "results from thin data are labelled simulé".
- **Imports.** `app.evaluation` imports only `kernel.config` and `modules.proc_rules.contract` (R1, AST test). `lint-imports` is unchanged and still green.
- **Languages.** Report text is in French. The sets hold Arabic (right to left), handled by the normalisation rules. No screen is touched.

## Interaction surface

- **Contracts consumed:** `modules.proc_rules.contract` (read-only; the functions listed in "Current state"). No contract, model, route, table, event or screen is changed. Consumers of `proc_rules` (`proc_contracts/service.py:81,281`) are unaffected.
- **Module boundaries:** the new package sits under `app`, and none of the three import-linter contracts covers what `app` imports (`pyproject.toml:57-78`). The AST test adds the contract-only check for this package. `test_architecture.py:14-19` is unaffected (it only walks `modules/`).
- **Shared files:** none of `pyproject.toml`, `kernel/config.py` or `.env.example` (open PR #99), nothing under `modules/guards`, `identity` or `audit`, and no `proc_contracts` routes. The only shared files are `.dockerignore` and `platform/Dockerfile` (U11).
- **Schema, roles, events, jobs:** none; the command is offline and does not connect to the bus, the database or Redis.
- **CI:** existing `pytest -rs` in `platform/` collects `app/evaluation/tests`. No workflow change.
- **Screens:** none.

## Risks and open questions

- **Q1, answered (no longer blocking): which are the 8 Dalila languages?**
  - The repository names only French, Arabic and English (`language/contract.py:15`).
  - The decision-maker answered from the project's planning record (the test-set definition agreed with the user): Tunisian (in Arabic script and in Arabizi), Algerian, Libyan, standard Arabic, French, English, German and Turkish.
  - Codes: `fr`, `ar`, `en`, `de`, `tr`, `aeb`, `arq`, `ayl`, plus `aeb-Latn` as a script variant of `aeb`: 8 languages, 9 varieties.
  - The three Maghrebi dialects are therefore Tunisian, Algerian and Libyan; Moroccan is not included.
  - Applied in U5, U7a, U7b, U8 and U12, in the counts, and in the "Par langue" table rule (a script variant rolls up into its language).
- Non-blocking: target values are proposals marked `to_confirm`: fact exactness 1.00, no-answer 0.90, legal 0.90, speech WER 0.25. The calculation target is 1.00 `agreed`, since numbers must be exact. S1-08 and issue #9 will hold the language module to the agreed values. The command reports targets but never fails on them.
- Non-blocking: all 9 varieties are written with spaces between words, so a word error rate applies. Arabizi spelling varies a lot, so its WER will need a spelling-tolerant variant once speech items exist; that is a follow-up.
- Risk: the dialect, Arabizi, German and Turkish questions are written by an implementing agent. They are synthetic and checked structurally only; a native reader should review them before the language module is judged on them.
- Open blocker issues: none (the issue lists no `Blocked by`).

## Verification

1. From `platform/`: `lint-imports`, then `pytest app/evaluation -rs`, then `pytest -rs` with PostgreSQL and Redis up.
2. `python -m app.evaluation` prints:
   - a header with 22 sets, 186 items, `8 langues, 9 variétés`;
   - the AUTO-TEST banner;
   - a "par tâche et par langue" table with 9 varieties × 2 Dalila tasks and 2 legal languages, all labelled `auto-test (simulé)` with `12` à confirmer on each of the two legal rows;
   - `rassed calculation — proc_rules (produit) 45 45 100,0 %`;
   - speech `en attente (0 élément)`;
   - the "par tâche" and "par langue" totals.

   `--system self-test --error-rate 0` gives 100,0 % everywhere, and `--error-rate 1` gives 0,0 %. Corrupting one set (for example removing `synthetic: true`) gives `Refusé : dalila/fact_exact/fr.yaml: en-tête: …` with exit code 2.
3. `/dockerize-local`: the committed-set tests pass inside the image.
4. Regression signal after merge: `test_calculation_set_passes_against_proc_rules` turning red means a change to `proc_rules` or the rule catalogue altered a deadline, penalty or threshold. That is exactly what the set exists to catch.

## Out of scope

- Real adapters for language, retrieval, legal search, the Dalila agent and voice: each comes with the issue that builds that system, plugging into `SystemUnderTest`.
- Audio recordings and a speech set with items; character error rate.
- A law-text corpus and `verified` legal expectations: issue #48, legal corpus.
- Failing the command, or CI, on a missed target, and a CI job that runs the command. A workflow change cannot be pushed with the current token; follow-up note: add a `python -m app.evaluation --json` step to `tests.yml` once real adapters exist.
- A `rassed eval` subcommand: the command covers both products, so it is not under the Rassed CLI.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, both runs valid and read-only.

- **Audit verdict:** SOUND WITH FIXES. All 45 calculation scenarios matched `proc_rules.contract`, and `lint-imports --no-cache` passed on the base.
- **Red team verdict:** SOUND WITH FIXES. All 45 calculation expectations matched the unchanged contract.

**Raised and fixed:**

1. **Contradictory counts** (both). The scenario table holds 45 items, not 44. Every count is corrected to 45 calculation items and 186 items in total: Set contents, U3, U12's count test, and Verification. No scenario was dropped, since both reviewers confirmed all 45.
2. **Wrong numbers scored as right** (both). `normalize_text` turned `120.5` into `120 5` and `-120` into `120`, which matched an expected `120`.
   - Numbers are now read by `numeric_tokens` before any punctuation is removed, as whole signed decimal tokens in Latin and Arabic forms. A numeric fact is compared token against token (new rule R9).
   - `normalize_text` is kept for words only, and the plan says so.
   - Tests: `test_numeric_tokens_canonical_forms`, `test_numeric_fact_rejects_decimal_sign_and_longer_number`, `test_numeric_fact_12_not_in_120`.
3. **Citation ignored the legal text** (both). `citation_match` now takes and compares `expected_text_id`, and a citation without a text identifier fails (new rule R10).
   - Tests: `test_citation_other_text_same_article_fails`, `test_citation_without_text_id_fails`, `test_legal_citation_needs_expected_text`.
4. **Blank expected facts** (both). An empty or whitespace fact is refused by the model, a punctuation-only fact by the loader ("fait attendu vide"), and `fact_present` raises on an empty fact.
   - Tests: `test_blank_fact_refused`, `test_punctuation_only_fact_refused`, `test_fact_present_empty_fact_raises`.
5. **Calculation equality not type-exact** (red team). Every comparison now uses `strict_equal` (same type at every level; `bool` is not `int`).
   - Each calculation input and expected value is checked against a type declared per function, so a YAML boolean where an integer is expected is refused, and the reverse.
   - Tests: `test_strict_equal_false_is_not_zero`, `test_calculation_false_does_not_match_zero`, `test_calc_bool_where_int_expected_refused`, `test_calc_expected_value_type_per_function` (the reviewers' `calc.days_left.02` case).
6. **Runner lacked the registry** (audit). The plan now has a `Corpus(root, languages, world, sets)` defined in `models.py` (U2), with `load_all -> Corpus`, `run(corpus, …)` and `SystemUnderTest.answer(eval_set, item, corpus)`. `Context.render()` also moved to `models.py`, so the loader and the self-test adapter share one rendering.
   - Ordering, labels and the roll-up of a variant into its language now follow from `corpus.languages`.
   - Tests: `test_valid_tree_loads_sorted`, `test_script_variant_rolls_up_into_its_language`, `test_row_order_independent_of_set_order`.
7. **Unit sizes** (audit, minor). U7 is split into U7a (aeb and aeb-Latn) and U7b (arq and ayl), with 4 files each and disjoint lists, both in wave 2. U1 and U6 stay as they are, each with a one-line cohesion note: U1 has two empty package markers and one specification section; U6 has six small data files built from the same templates.

**Raised and rejected:** none.

**Could not be checked:** the future CLI output, the translated questions and the built image, because none exists yet. The full pytest run was not performed by the reviewers, since its conftest writes a synthetic dataset.
