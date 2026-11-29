# Dalila Insights: demand trends by sector (ask the sector in the guided flow)

- **Issue:** #232 (kata 7fm9)
- **Status:** Draft
- **Kind / product:** features · dalila
- **Base:** `origin/main` at `6ec6408b` (dispatcher's decision)
- **Modules touched:** `platform/modules/dalila_tools`, `platform/modules/dalila_conversation`,
  `platform/modules/insights`, `platform/app/tests`, `web/`
- **Plan item:** D1-14 "Insights, quatre vues" (`docs/PLAN.md:127`, "tendances par secteur")
- **Date:** 2026-11-29

## Context

The Dalila Insights dashboard (#36) has a "sector trends" view that is a placeholder: the guided conversation never
asks the investor's sector, so the view shows searches per governorate with a "secteur non encore demandé" notice.
#36's plan recorded this as decision D3 and deferred sector capture to a product decision
(`docs/plans/2026-11-28-issue-36-dalila-insights-dashboard.md:23`). #209 (issue #132) added a closed sector
vocabulary to the incentive catalogue, which this issue reuses so that the conversation, the incentive engine and
the dashboard all speak the same codes.

The outcome: the guided conversation offers the sector as a closed list of buttons built by code, its state keeps
only the chosen code, the search insight events carry that code, and the dashboard shows searches per sector per
day, with the same 5-session rule as every other Dalila cell and no way to recover a held cell by subtraction.

One fact shapes everything below: **the sector vocabulary on `main` is empty, and slugs carry no labels.** The
catalogue holds `status: to_confirm` and `entries: []` with no `sectors:` key
(`platform/modules/dalila_tools/config/catalogue.yaml:1-2`), and the `Catalogue` model has `sectors: list[str] = []`
with no label field (`platform/modules/dalila_tools/catalogue.py:100`). The README says slugs are "écrits par une
personne depuis la liste du texte cité" (`platform/modules/dalila_tools/README.md:81-82`), and no cited text is in
the repository yet (`platform/modules/dalila_tools/config/texts/README.md`). So this plan builds the whole mechanism,
tested with a fixture vocabulary, and the step stays silent until a person writes the list. See the scope ruling
under Risks and open questions.

## Current state

### Conversation (`platform/modules/dalila_conversation`)

- `contract.py:18`: `Step = Literal["governorate", "zone", "area", "ranked", "done"]`; default step `"governorate"`
  (`contract.py:52`).
- `contract.py:48-58`: `DialogueState` is frozen, `extra="forbid"`, `strict=True`, holds codes only
  (`governorate_id`, `zone_code`, `requested_area`, lot ids, `language`, `script`). No sector field.
- `contract.py:27`: `CHOICE_KEY_PATTERN = r"^[a-z_]{1,32}:[0-9a-z_]{1,32}$"`; `contract.py:67`:
  `ChoiceOption.value: int | None`. A string slug must ride in the key suffix, and must be at most 32 characters.
- `flow.py:21-35`: `next_state(state, *, choice=None, area=None)` is an if-chain on `state.step`; the governorate
  branch requires a `governorate:` key with an int value and moves to `"zone"`, clearing zone, area and lots.
  Restart (`flow.py:23`) keeps only `language` and `script`.
- `choices.py:15`: `_option(key, fr, ar, value)`; `choices.py:19-31`: governorate buttons from
  `dalila_tools.contract`; `choices.py:60-76`: `choices_for(state)` returns `[]` for an unknown step.
- `service.py:29-33`: `_QUESTIONS` maps step to text key; `service.py:187-205`: `_advance` asks the generic question
  for any step other than `area`, `ranked`, `done`, and turns an empty button list into `none_found` with widening
  (`service.py:198-200`). `service.py:214-240`: `_turn` accepts a choice only if it equals an offered button
  (`_safe_choices`), then calls `flow.next_state`; typed text at a step other than `area` is a `restate`.
- `texts.py` (around lines 50-62): `TEXTS[key] = {"fr": ..., "ar": ...}`; `question_governorate`,
  `question_zone`, `question_area`. No sector text.
- `spoken.py:81`: `match_choice(transcript, choices)` is generic over the offered buttons' `fr` and `ar` labels; no
  per-step code. A new step with labelled buttons works by voice with no change.
- `memory.py:93`: state persisted as `model_dump_json()` in a key-value store (Redis in production);
  `memory.py:82`: an unreadable state gives a fresh state. `contract.py:15`: `SCHEMA = None`, no table.
- `insight_events.py:46-50`: the search payload is `governorate_id, zone_code, area_band, outcome, candidates` plus
  session keys, published through `kernel.events.bus` (`insight_events.py:62`) by `service.converse`
  (`service.py:268-270`), only on the turn that enters `ranked`.

### Sector vocabulary (`platform/modules/dalila_tools`)

- `contract.py:170-173`: `incentive_sectors() -> tuple[str, ...]`, file order.
- `catalogue.py:42`: `_SECTOR_SLUG_RE = re.compile(r"[a-z][a-z0-9_]*")` (no length bound);
  `catalogue.py:112-119`: slug and uniqueness validators; `catalogue.py:169-172`: a condition's sector value must be
  in `sectors`.
- `dalila_conversation` already imports `modules.dalila_tools.contract` (`choices.py:9`).

### Insights (`platform/modules/insights`)

- `projection.py:44-50`: `_DALILA_SEARCH` allowlist; unknown payload keys are ignored, a value failing its kind is
  dropped. `projection.py:21`: `OPEN_CODE_RE = ^[a-z0-9_]{1,64}$`.
- `projection.py:114-115`: `DIMENSIONS` for `search_completed` and `search_unmet` are
  `("governorate_id", "zone_code", "area_band", "outcome")`.
- `store.py:85-110`: summary groups are built generically from `attrs ->> dim ... IS NOT NULL`, into
  `daily_summary(day, event_name, dimension, value, n_events, n_sessions)`. A new dimension needs no migration; an
  event without the key simply has no cell in that dimension.
- `projection.py:188-190`: `visible(rows, min_sessions=MIN_SESSIONS)` keeps rows with `n_sessions >= 5`, each judged
  alone. `service.py:148-151`: `breakdowns` is the only path to the dashboard (`service.py:115-122`).
- `contract.py:371`: `MIN_SESSIONS = 5`; `contract.py:423-433`: `DalilaCell.n_sessions: Field(ge=MIN_SESSIONS)`.
- `contract.py:459-463`: `SectorTrends(basis: Literal["governorate"], sector_captured: Literal[False], cells)`;
  `contract.py:478-486`: `DalilaDashboard` with `sector_trends`.
- `dashboard_dalila.py:1-6`: never reads the raw summary, never turns an absent cell into 0, never sums
  `n_sessions` across days. `dashboard_dalila.py:100-101`: `build_trends` = governorate cells.
- `adapters/http.py:42`: `GET /dashboard/dalila`; `platform/app/access.py:39,131-132`: readers `dalila_admin`,
  `afi_agent`.

- `dashboard_dalila_phase2.py:18`: `STEP_ORDER = get_args(Step)`; `dashboard_dalila_phase2.py:26-37`:
  `build_journey` computes each step's continuation against `STEP_ORDER[index - 1]` and returns None when that
  previous cell is not released. `projection.py:37,97`: the `turn_completed` step allowlist is
  `frozenset(get_args(dalila.Step))`, so a new `Step` literal is captured automatically.

### Web

- `web/app/[locale]/(dalila)/dalila/insights/page.tsx:72` renders `<InsightsTrends data={data.sector_trends} ...>`.
- `web/components/dalila/insights-trends.tsx`: grid via `InsightsGrid`, row label `governorateLabel`, notice
  `data-testid="sector-not-captured"` when `!sector_captured`.
- `web/lib/dalila-insights.ts:42`: `SectorTrends = { basis: "governorate"; sector_captured: false; cells }`.
- `web/messages/fr.json:374-380` (and `ar.json`, same keys): `dalilaInsights.trends.{title, lede,
  sectorNotCaptured, empty}`.
- `web/lib/dalila-insights-phase-two.ts:11`: `JOURNEY_STEPS = ["governorate", "zone", "area", "ranked", "done"]`,
  checked against `dalilaInsights.phaseTwo.journey.steps` keys (`web/tests/dalila-insights-phase2.test.tsx:145`;
  messages at `web/messages/fr.json:405-411`).
- `web/lib/dalila-conversation.ts:8`: `Step` union; `:87` initial step `"governorate"`;
  `web/components/dalila/conversation.tsx:152` special-cases only `area`.

### Other consumers

- `platform/modules/proc_drafts/dalila_weekly.py:37-53` reads `unmet_demand`, `unanswered`, `demand_supply`, not
  `sector_trends`; its test builds `SectorTrends(cells=[])` (`proc_drafts/tests/test_dalila_weekly_brief.py:75`).
- `platform/app/tests/test_api_dalila_dashboard.py:22,80`: `TOP_KEYS` and `sector_captured is False`.
- `platform/app/tests/test_dalila_insights_flow.py:60,94,108` (integration, Postgres): drives
  governorate, zone, area, and reads `dash.sector_trends.cells` as governorate cells.

**What does not exist**

- No `sector` step, no `sector_code` field, no `sector:` button, no `question_sector` text.
- No sector labels anywhere (French or Arabic), and zero sector slugs in the catalogue.
- No sector key in the search events, the allowlist or `DIMENSIONS`.
- No "no subtraction path" test anywhere; the rule is a docstring convention (`dashboard_dalila.py:1-6`).
- No `NotImplementedError` stubs in either module; both are fully built.
- No migration is needed (state is JSON in a key-value store; summaries are generic).

## Approach

1. **Vocabulary and labels live in the catalogue** (`dalila_tools`). The catalogue gains `sector_labels:` mapping
   every slug to `{fr, ar}`; loading refuses a slug without both labels, a label for a slug not in `sectors`, a slug
   longer than 32 characters (the choice-key bound), and the slug `other` (reserved for the escape button). A new
   contract function `incentive_sector_options() -> tuple[SectorOption, ...]` returns `(slug, label_fr, label_ar)` in
   file order. One source of codes for the incentive engine, the conversation and the dashboard. Rejected: a second
   sector list owned by the conversation, which would drift from the incentive conditions.
2. **The step goes after the governorate**: `governorate -> sector -> zone -> area -> ranked -> done`. The entry step,
   the web's initial state, resume, and every existing test stay unchanged, and with an empty vocabulary the flow is
   exactly today's. `flow.next_state` gains `sectors_offered: bool = False`; the governorate branch moves to
   `"sector"` when it is true, to `"zone"` otherwise. The sector branch accepts a `sector:<code>` key from the offered
   buttons, stores `sector_code=<code>`, moves to `"zone"`. Rejected: sector first, which would make the entry step
   depend on data and touch every flow test and the web initial state.
3. **Buttons by code**: one button per `SectorOption` (key `sector:<slug>`, labels from the catalogue, value
   `None`), then `sector:other` ("Autre secteur" / "قطاع آخر"), then restart. The state stores the code only;
   a typed answer at the sector step is a `restate`, as at every button step. Voice works unchanged through
   `spoken.match_choice`.
4. **Events carry the code**: the search payload gains `"sector": after.sector_code` (a slug, `"other"`, or `None`
   when the step was not offered). Insights' allowlist takes it as `open_code`, `None` is dropped, so sessions that
   never saw the step have no sector cell.
5. **Dashboard**: `sector_trends` becomes the real sector view (`basis="sector"`, `sector_captured`, `labels`,
   `cells`); the governorate grid moves to a new `governorate_trends` field so nothing is lost. Both get their cells
   only from `service.breakdowns`.

**Rules later work relies on, each with a test:**

- **R1, codes only.** `DialogueState.sector_code` is `None`, a slug of the current vocabulary, or `"other"`; it is
  never written from typed or spoken text. Test: `test_sector_step.py::test_typed_text_at_sector_step_is_restate_and_state_unchanged`.
- **R2, closed choice.** A `sector:` key that is not among the offered buttons is refused and leaves the state
  unchanged. Test: `test_sector_step.py::test_sector_key_not_offered_is_refused`.
- **R3, silent when empty.** With an empty vocabulary the flow, the buttons and the payload keys are exactly today's
  (no `sector` step, `sector` key `None`). Test: `test_sector_step.py::test_empty_vocabulary_goes_governorate_to_zone`.
- **R4, 5-session rule.** A sector cell with fewer than 5 sessions is absent from the dashboard, a cell with exactly 5
  is shown. Test: `test_dashboard_dalila_threshold.py::test_every_view_applies_the_threshold` (sector row added) and
  `test_dashboard_dalila_sector.py::test_sector_cell_4_hidden_5_shown`.
- **R5, no subtraction path.** For each (day, event, `sector`) group, the cells held back together represent either
  zero sessions or at least `MIN_SESSIONS` sessions (sum of their `n_sessions`). When the held cells sum to fewer,
  `projection.visible` also holds the smallest released cells of that group, in ascending
  `(n_sessions, n_events, value)` order, until the held sum reaches `MIN_SESSIONS` or nothing is left. The sector
  view exposes no total, no "all" cell, no remainder bucket, and never sums `n_sessions` across days. So any total a
  reader derives from another view (for example the sum of released governorate cells of a day) isolates at most a
  group of at least 5 sessions. Tests: `test_sector_complement.py` (below).
- **R6, numbers from code.** Every number in the sector view is a count from the summary; the sector question and
  buttons are code texts (`model_written=False`). Test: `test_sector_step.py::test_sector_question_is_not_model_written`.
- **R7, the journey keeps its continuations.** Inserting `sector` into `Step` would make `sector` the previous step
  of `zone` in `build_journey`, so with an empty vocabulary every `zone` continuation would turn to None. Rule: an
  optional step (`OPTIONAL_STEPS = ("sector",)`) is never the previous step of another step; `zone` is measured
  against `governorate`, and `sector` itself against `governorate`. Test:
  `test_dashboard_dalila_journey.py::test_zone_continuation_is_against_governorate_with_or_without_sector`.

## Work units

### U1: Sector labels and options in the catalogue

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** none
- **Files:** `platform/modules/dalila_tools/catalogue.py`, `platform/modules/dalila_tools/models.py`,
  `platform/modules/dalila_tools/contract.py`, `platform/modules/dalila_tools/README.md`,
  `platform/modules/dalila_tools/tests/test_catalogue_sectors.py` (new). `config/catalogue.yaml` is **not** edited
  (scope ruling: the vocabulary moves to #287).
- **Change:**
  - `catalogue.py`: tighten `_SECTOR_SLUG_RE` to `[a-z][a-z0-9_]{0,31}`; add `SectorLabels(_Model)` with
    `fr: str` and `ar: str`, each stripped, 1 to 60 characters; add `Catalogue.sector_labels: dict[str, SectorLabels]
    = {}`; a model validator refuses: a slug in `sectors` without an entry in `sector_labels`, a key of
    `sector_labels` not in `sectors`, and the slug `other` in `sectors` (reserved). Error messages name the field, as
    the existing validators do.
  - `models.py`: `class SectorOption(BaseModel)`: `slug: str`, `label_fr: str`, `label_ar: str`, frozen.
  - `contract.py`: `def incentive_sector_options() -> tuple[SectorOption, ...]`, built from
    `catalogue.current()[0]` in `sectors` file order; export `SectorOption`. `incentive_sectors()` is unchanged.
  - `README.md`: one paragraph under the sectors rule: labels are required, 32-character bound, `other` reserved,
    the conversation offers these buttons once the list is written.
- **Tests:** `test_catalogue_sectors.py`, built on the existing `tests/catalogue_helpers.py` pattern:
  `test_options_follow_file_order_with_both_labels`, `test_slug_without_labels_refused`,
  `test_label_for_unknown_slug_refused`, `test_slug_other_is_reserved`, `test_slug_of_32_chars_ok_33_refused`
  (boundary), `test_empty_label_refused`, `test_real_catalogue_has_no_sector_options` (documents the empty state).
- **Done when:** `cd platform && pytest modules/dalila_tools -rs` is green.

### U2: The sector step in the guided conversation

- **Module:** `platform/modules/dalila_conversation`
- **Depends on:** U1 (`incentive_sector_options`, `SectorOption`)
- **Files:** `contract.py`, `flow.py`, `choices.py`, `texts.py`, `service.py`, `README.md`,
  `tests/conversation_helpers.py`, `tests/test_sector_step.py` (new), `tests/test_sector_spoken.py` (new). All under
  `platform/modules/dalila_conversation/`.
- **Change:**
  - `contract.py`: `Step` gains `"sector"` (between `"governorate"` and `"zone"`); `SECTOR_OTHER = "other"`;
    `SECTOR_CODE_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"`; `DialogueState.sector_code: str | None =
    Field(default=None, pattern=SECTOR_CODE_PATTERN)`; `def sector_step_active() -> bool` (true when the vocabulary
    offers at least one sector; delegates to `choices.sectors_offered()`).
  - `flow.py`: `next_state(state, *, choice=None, area=None, sectors_offered: bool = False)`. Governorate branch:
    next step `"sector"` if `sectors_offered` else `"zone"`, and also clears `sector_code`. New sector branch: refuse
    unless the key starts with `sector:`; store the suffix as `sector_code`; next step `"zone"`, clearing zone, area
    and lots. Restart unchanged (it already drops everything but language and script).
  - `choices.py`: `sectors_offered() -> bool`; `sector_choices() -> list[ChoiceOption]`: one
    `_option(f"sector:{o.slug}", o.label_fr, o.label_ar, None)` per option, then
    `_option("sector:other", "Autre secteur", "قطاع آخر", None)`, then `restart_choice()`; returns `[]` when the
    vocabulary is empty. `choices_for` gains the `"sector"` branch.
  - `texts.py`: `question_sector`: "Quel est le secteur d'activité de votre projet ?" /
    "ما هو قطاع نشاط مشروعك ؟".
  - `service.py`: `_QUESTIONS["sector"] = "question_sector"`; `_turn` passes
    `sectors_offered=choices.sectors_offered()` to `flow.next_state`; `_advance` treats a stored state at step
    `"sector"` while the vocabulary is empty (a list removed after the state was saved) as step `"zone"`
    (`model_copy`), so it never reaches the `none_found` dead end.
  - `tests/conversation_helpers.py`: a helper `with_sectors(monkeypatch, *options)` that patches
    `choices.tools.incentive_sector_options` (default in other tests stays the real, empty catalogue).
  - `README.md`: the flow line becomes `governorate -> [sector] -> zone -> area -> ranked -> done`, with the rule that
    the step appears only when the catalogue lists sectors.
- **Tests:** `test_sector_step.py`: `test_empty_vocabulary_goes_governorate_to_zone` (R3),
  `test_governorate_then_sector_buttons_in_catalogue_order_plus_other_and_restart`,
  `test_sector_button_stores_code_and_asks_zone`, `test_other_button_stores_other`,
  `test_sector_key_not_offered_is_refused` (R2), `test_typed_text_at_sector_step_is_restate_and_state_unchanged`
  (R1), `test_sector_labels_in_both_languages`, `test_sector_question_is_not_model_written` (R6),
  `test_restart_from_sector_step_clears_sector`, `test_stale_sector_step_with_empty_vocabulary_resumes_at_zone`,
  `test_old_state_without_sector_code_loads`, `test_state_rejects_sector_code_with_space_or_uppercase`.
  `test_sector_spoken.py`: through `spoken.match_choice`, a French and an Arabic utterance each pick the matching
  `sector:` button, "autre secteur" picks `sector:other`, an unrelated utterance matches nothing. Existing tests
  must stay green unchanged (the real vocabulary is empty).
- **Done when:** `cd platform && pytest modules/dalila_conversation -rs` is green.

### U3: The sector code in the search events

- **Module:** `platform/modules/dalila_conversation`
- **Depends on:** U2 (`DialogueState.sector_code`, `with_sectors`)
- **Files:** `platform/modules/dalila_conversation/insight_events.py`,
  `platform/modules/dalila_conversation/tests/test_insight_events.py`,
  `platform/modules/dalila_conversation/tests/test_insight_events_sector.py` (new).
- **Change:** add `"sector": after.sector_code` to the search payload (so also to `search_unmet`, which copies it);
  docstring: the sector is a catalogue code or `other`, never text. `turn_completed` is unchanged.
- **Tests:** `test_insight_events.py`: `SEARCH_KEYS` gains `"sector"`. `test_insight_events_sector.py`:
  `test_search_event_carries_the_chosen_sector_code`, `test_other_is_published_as_other`,
  `test_sector_is_none_when_vocabulary_empty`, `test_turn_completed_has_no_sector`,
  `test_typed_text_never_reaches_sector` (typed words at the sector step, then a button: payload holds the code).
- **Done when:** `cd platform && pytest modules/dalila_conversation -rs` is green.

### U4: Insights projection: sector dimension and complementary suppression

- **Module:** `platform/modules/insights`
- **Depends on:** none (uses `open_code`, no import of the new constants)
- **Files:** `platform/modules/insights/projection.py`, `platform/modules/insights/tests/test_dalila_projection.py`,
  `platform/modules/insights/tests/test_sector_complement.py` (new).
- **Change:**
  - `_DALILA_SEARCH` gains `"sector": ("sector", "open_code")`.
  - `DIMENSIONS` for `dalila_conversation.search_completed` and `.search_unmet` gain `"sector"` (last).
  - `COMPLEMENT_DIMENSIONS = frozenset({("dalila_conversation.search_completed", "sector"),
    ("dalila_conversation.search_unmet", "sector")})`. `visible(rows, min_sessions)` keeps its signature and its
    per-row rule, then applies R5 to each (day, event_name, dimension) group whose pair is in
    `COMPLEMENT_DIMENSIONS`: held = rows of the group with `n_events >= 1` and `n_sessions < min_sessions`; if held is
    non-empty and the sum of their `n_sessions` is below `min_sessions`, move released rows of the group to held in
    ascending `(n_sessions, n_events, value)` order until the sum reaches `min_sessions` or none remain. Other
    dimensions and events behave exactly as today. Docstring states R5.
- **Tests:** `test_dalila_projection.py`: `test_dimensions_are_the_planned_ones` updated; the sample search payload
  gains a `sector`; new `test_sector_with_space_or_uppercase_dropped`, `test_sector_none_dropped`.
  `test_sector_complement.py`: `test_no_held_cell_nothing_extra_held`;
  `test_one_cell_of_4_holds_the_smallest_released_cell` (sectors 20, 6, 4 sessions: only 20 shown);
  `test_held_cells_summing_to_5_hold_nothing_more` (boundary: 3 + 2 held, 20 shown);
  `test_held_cells_summing_to_4_hold_one_more` (boundary: 2 + 2 held);
  `test_ties_broken_by_events_then_value` (deterministic);
  `test_all_cells_held_when_released_cannot_cover` ;
  `test_groups_judged_per_day` (a held cell on D1 does not affect D2);
  `test_other_dimensions_unchanged` (a governorate group with one held cell keeps its released cells);
  `test_zero_session_cell_counts_as_held`.
- **Done when:** `cd platform && pytest modules/insights/tests/test_dalila_projection.py modules/insights/tests/test_sector_complement.py -rs` is green.

### U5: Insights dashboard: sector view and governorate view

- **Module:** `platform/modules/insights` (+ two app tests)
- **Depends on:** U1 (`incentive_sector_options`), U2 (`sector_step_active`, `SECTOR_OTHER`), U4 (R5 in `visible`)
- **Files:** `platform/modules/insights/contract.py`, `platform/modules/insights/dashboard_dalila.py`,
  `platform/modules/insights/tests/test_dashboard_dalila_trends.py`,
  `platform/modules/insights/tests/test_dashboard_dalila_sector.py` (new),
  `platform/modules/insights/tests/test_dashboard_dalila_threshold.py`,
  `platform/modules/insights/tests/dalila_dashboard_helpers.py`,
  `platform/app/tests/test_api_dalila_dashboard.py`, `platform/app/tests/test_dalila_insights_flow.py`.
- **Change:**
  - `contract.py`: `class SectorLabel(BaseModel)`: `code`, `label_fr`, `label_ar`. `SectorTrends`:
    `basis: Literal["sector"] = "sector"`, `sector_captured: bool = False`, `labels: list[SectorLabel] = []`,
    `cells: list[DalilaCell]`; docstring states R4 and R5. New `GovernorateTrends`: `basis:
    Literal["governorate"] = "governorate"`, `cells`. `DalilaDashboard.governorate_trends: GovernorateTrends =
    Field(default_factory=lambda: GovernorateTrends(cells=[]))` (the default keeps
    `proc_drafts/tests/test_dalila_weekly_brief.py:75` valid untouched).
  - `dashboard_dalila.py`: `build_governorate_trends(searches)` = today's governorate cells;
    `build_sector_trends(searches)` = `_cells(searches, "sector")`, `sector_captured =
    dalila_conversation.contract.sector_step_active()`, `labels` = the current `incentive_sector_options()` plus
    `SectorLabel(code="other", label_fr="Autre secteur", label_ar="قطاع آخر")`. A released cell whose code is no
    longer in the vocabulary is still shown (the screen falls back to the code). No "all" cell, no total. `build()`
    fills both fields. The module docstring gains R5.
  - `dalila_dashboard_helpers.py`: `all_cells` includes `governorate_trends.cells`.
- **Tests:** `test_dashboard_dalila_trends.py` rewritten: governorate cells now under `governorate_trends`
  (same expectations as today), `test_sector_view_keys` = `{"basis", "sector_captured", "labels", "cells"}`,
  `test_sector_not_captured_when_vocabulary_empty`. `test_dashboard_dalila_sector.py`:
  `test_sector_cell_4_hidden_5_shown` (boundary, R4), `test_sector_cells_per_day_per_code`,
  `test_held_sector_cell_holds_smallest_released` (R5 seen through the dashboard),
  `test_sector_view_has_no_total_or_all_cell`, `test_sector_n_sessions_never_summed_across_days`,
  `test_labels_follow_catalogue_and_end_with_other`, `test_sector_captured_true_with_fixture_vocabulary`.
  `test_dashboard_dalila_threshold.py::test_every_view_applies_the_threshold`: add a held `sector` row.
  `test_api_dalila_dashboard.py`: `TOP_KEYS` gains `governorate_trends`; line 80 still asserts
  `sector_captured is False` (empty vocabulary). `test_dalila_insights_flow.py`: governorate assertions read
  `governorate_trends.cells` (flow unchanged, vocabulary empty).
- **Done when:** `cd platform && pytest modules/insights app/tests/test_api_dalila_dashboard.py -rs` is green
  (`test_dalila_insights_flow.py` is integration, skipped without Postgres; CI's image test runs it).

### U6: Insights screen: "Tendances par secteur"

- **Module:** `web/`
- **Depends on:** none in code (the JSON shape is fixed by this plan; fixtures, not the API, drive the tests)
- **Files:** `web/lib/dalila-insights.ts`, `web/lib/dalila-insights-phase-two.ts`,
  `web/components/dalila/insights-trends.tsx`,
  `web/components/dalila/insights-sector-trends.tsx` (new), `web/app/[locale]/(dalila)/dalila/insights/page.tsx`,
  `web/messages/fr.json`, `web/messages/ar.json`, `web/tests/dalila-insights.test.tsx`.
- **Change:**
  - `dalila-insights.ts`: `SectorTrends = { basis: "sector"; sector_captured: boolean; labels: SectorLabel[];
    cells: DalilaCell[] }`, `SectorLabel = { code: string; label_fr: string; label_ar: string }`,
    `GovernorateTrends = { basis: "governorate"; cells: DalilaCell[] }`; `DalilaDashboard.governorate_trends`.
  - `insights-trends.tsx`: takes `GovernorateTrends`, no sector notice any more (title "Tendances par gouvernorat").
  - `insights-sector-trends.tsx`: same `InsightsGrid` (missing cell shows `notShown`, never 0); row label = the
    locale's label from `labels`, falling back to the code; when `!sector_captured` shows
    `data-testid="sector-not-captured"` with `sectorTrends.notCaptured`.
  - `page.tsx`: renders the sector view, then the governorate view.
  - `dalila-insights-phase-two.ts`: `JOURNEY_STEPS` gains `"sector"` between `"governorate"` and `"zone"`;
    messages `dalilaInsights.phaseTwo.journey.steps.sector`: "Secteur" / "القطاع".
  - Messages, `dalilaInsights` namespace, French and Arabic: `trends.sectorNotCaptured` removed; new
    `sectorTrends.{title: "Tendances par secteur", lede: "Recherches publiées par secteur et par jour.",
    notCaptured: "Secteur non encore demandé aux visiteurs.", empty}` with Arabic equivalents
    ("اتجاهات حسب القطاع", ...). Arabic renders RTL through the existing layout.
- **Tests:** `dalila-insights.test.tsx`: fixture updated; `sector_view_renders_labels_by_locale`,
  `sector_view_missing_cell_is_not_shown_never_zero`, `sector_view_unknown_code_falls_back_to_code`,
  `sector_view_shows_not_captured_notice` (moved), `governorate_view_still_renders`, `ar_renders_rtl` updated.
  `dalila-insights-messages.test.ts` (unchanged) enforces fr/ar key parity.
- **Done when:** `cd web && npm test -- dalila-insights && npm run typecheck` is green.

### U7: Conversation screen knows the step name

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/lib/dalila-conversation.ts`, `web/tests/dalila-conversation.test.ts`.
- **Change:** `Step` gains `"sector"`. No rendering change: `conversation.tsx:152` special-cases only `area`, so
  sector buttons render like governorate buttons.
- **Tests:** `dalila-conversation.test.ts`: `applyReply_accepts_sector_step`.
- **Done when:** `cd web && npm test -- dalila-conversation && npm run typecheck` is green.

### U8: Journey view keeps its continuations

- **Module:** `platform/modules/insights`
- **Depends on:** U2 (`Step` gains `"sector"`)
- **Files:** `platform/modules/insights/dashboard_dalila_phase2.py`,
  `platform/modules/insights/tests/test_dashboard_dalila_journey.py`.
- **Change:** `OPTIONAL_STEPS: tuple[str, ...] = ("sector",)`; in `build_journey`, the previous step of a step is the
  nearest earlier step of `STEP_ORDER` that is not in `OPTIONAL_STEPS` (None for the first step). Docstring states R7.
- **Tests:** `test_zone_continuation_is_against_governorate_with_or_without_sector` (governorate 10, sector 8,
  zone 6 sessions: zone continuation 0.6, sector continuation 0.8; same rows without sector: zone still 0.6);
  `test_sector_cell_sorted_between_governorate_and_zone`; existing tests stay green unchanged.
- **Done when:** `cd platform && pytest modules/insights/tests/test_dashboard_dalila_journey.py -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U4, U6, U7 | No dependency; `dalila_tools`, `insights/projection.py`, web insights screen, web conversation lib: no shared file |
| 2 | U2 | Needs U1's `incentive_sector_options` |
| 3 | U3, U5, U8 | U3 needs U2's state field; U5 needs U1, U2, U4; U8 needs U2's `Step`. U3 edits `dalila_conversation/insight_events.py` and its tests, U5 the insights contract, `dashboard_dalila.py` and its tests plus two app tests, U8 `dashboard_dalila_phase2.py` and the journey test: no shared file |

## Test strategy

- The spec (this plan's R1 to R6), the tests named per unit, and the code are three independent points. R5 is tested
  twice: at the projection (pure rows) and through the dashboard (the only public path).
- Every test is deterministic and needs no AFI data. The conversation tests run in memory; the sector vocabulary is
  a monkeypatched fixture of invented generic slugs (`sector_a`, `sector_b`), never AFI content.
- Run per module, not the whole suite (the machine is short of memory): `cd platform && pytest modules/dalila_tools
  -rs`, `pytest modules/dalila_conversation -rs`, `pytest modules/insights -rs`,
  `pytest app/tests/test_api_dalila_dashboard.py app/tests/test_architecture.py -rs`, `lint-imports`;
  `cd web && npm test -- dalila && npm run typecheck`.
- Skipped locally: `test_dalila_insights_flow.py` (Postgres), `test_memory_redis.py` (Redis). CI's image test runs
  them; `AFI_TESTS_FORBID_SKIPS=1` there turns an unexpected skip into a failure.
- Not deterministic: the voice path on a real recording, and the screen at narrow width in Arabic; browser QA once
  a vocabulary exists.

## Edge cases

- Empty vocabulary (today): no step, payload `sector=None`, dashboard `sector_captured=False`, notice shown (R3).
- Exactly one sector: one sector button plus "Autre secteur" and restart.
- A state saved at step `sector`, then the list emptied: resumes at `zone` (U2).
- A state saved before the deploy (no `sector_code`): loads with `None`, no event carries a sector.
- A state written by the new code read by an older replica (rolling deploy): `extra="forbid"` makes it unreadable,
  `memory.py:82` gives a fresh state. Accepted, short window.
- A slug removed from the catalogue while old cells hold it: still shown, labelled by its code.
- Slug of 32 characters accepted, 33 refused at load (choice-key bound); slug `other` refused.
- A sector cell at 4 sessions hidden, 5 shown; held cells summing to 4 sessions hold one more, summing to 5 hold
  none (R5 boundary).
- A visitor who restarts and picks another sector the same day counts in two cells; `n_sessions` of the held group is
  then an overcount of distinct sessions. Stated in the R5 docstring; same approximation as `n_sessions` itself
  (largest count under one key, `store.py:85-110`).
- Typed or spoken words at the sector step that match no button: `restate`, state unchanged.

## Project rules

- **Numbers from code.** Counts come from the nightly summary; the threshold and the complement rule are code; the
  sector question and labels are fixed texts; no model writes any of it (R6).
- **Humans decide.** Not touched: nothing is awarded, approved, signed, notified or paid.
- **Data protection.** The sector is a closed code, never visitor text (R1, R2); events carry codes and session
  references only; no model call is added. The sector list is catalogue data written by a person, not personal data.
- **Citations.** Not touched: no legal statement is made. The vocabulary's provenance rule (from a cited text) stays
  in `dalila_tools` and is why this plan does not write slugs.
- **Languages.** Sector question, buttons, the "other" label, and the screen texts in French and Arabic; Arabic RTL
  through the existing layout; fr/ar key parity enforced by `web/tests/dalila-insights-messages.test.ts`.
- **Module boundaries.** `dalila_conversation` uses `dalila_tools.contract` (already imported); `insights` uses
  `dalila_conversation.contract` and `dalila_tools.contract` (both already imported by `dashboard_dalila.py`). No new
  cross-module import outside a `contract.py`; `lint-imports` and `app/tests/test_architecture.py` check it.

## Interaction surface

- **Contract consumers.** `DialogueState` and `Step`: `memory.py`, `service.py`, `flow.py`, `choices.py`, many tests
  that seed states (all pass with a defaulted field). `incentive_sectors()`: unchanged. `DalilaDashboard`:
  `adapters/http.py:42`, `proc_drafts/dalila_weekly.py:37` (reads other fields; its test constructs
  `SectorTrends(cells=[])`, valid with the new defaults), `test_api_dalila_dashboard.py`,
  `test_dalila_insights_flow.py`.
- **Events.** `search_completed`, `search_unmet` gain `sector`; consumer is `insights.projection` only.
  `turn_completed` is unchanged in shape but its `step` takes the new value `sector` (allowlisted automatically,
  `projection.py:37,97`); the journey view orders steps by `Step` and is fixed by U8 (R7); the web journey grid by
  U6.
- **Schema.** No migration: state is JSON in a key-value store; summaries are generic rows. Past events have no
  sector; `rebuild_summaries` is not needed.
- **Roles.** No new route; `GET /dashboard/dalila` keeps `dalila_admin`, `afi_agent` (`access.py:39,131-132`).
  `platform/app/tests/test_access.py` is **not** touched.
- **Jobs.** The nightly summary (`app/worker.py:49,279`) picks up the new dimension through `projection.DIMENSIONS`.
- **Screens.** Insights page (both languages) gains a section; the conversation screen shows a new button set. The
  widget (`modules/dalila_widget`) is a separate answerer and does not replay the flow.
- **Shared files other PRs edit.** This plan touches `web/messages/fr.json` and `web/messages/ar.json`
  (`dalilaInsights` namespace only). It does **not** touch `platform/app/tests/test_access.py` or the root
  `README.md`.
- **Open PRs that overlap** (expect conflicts at merge, resolve by keeping both):
  - #278 (en/de/tr): edits `dalila_conversation/choices.py`, `contract.py`, `service.py`, `spoken.py`, `texts.py`,
    `spec.py`, `gate.py`, `tests/conversation_helpers.py`, `web/lib/dalila-conversation.ts`,
    `insights/tests/test_dalila_projection.py`. If it lands first, sector buttons need labels in its new languages or
    use its existing fallback to the other language then the code (`tests/test_choices.py:96`).
  - #282 (conversation analysis): edits `dalila_conversation/insight_events.py`, `contract.py`, `service.py`,
    `insights/contract.py`, `insights/projection.py`, `insights/tests/test_dalila_projection.py`.
  - #271 (learning loop): edits `dalila_conversation/contract.py`, `service.py`, `spoken.py`.
  - #256: edits `web/components/dalila/conversation.tsx` (not touched here).

## Risks and open questions

- **Resolved, scope ruling (was BLOCKING):** the sector vocabulary is empty on `main`
  (`dalila_tools/config/catalogue.yaml:1-2`) and slugs carry no labels. The dispatching session ruled for
  **option (a)** on 2026-11-29
  (https://github.com/hsanjebri/afi-platform/issues/232#issuecomment-7252308602): the sector step and the sector
  view are built and tested with an invented fixture list in tests only, and stay silent in the app while the
  vocabulary is empty. No slug is written into the shipped catalogue. Writing the vocabulary (slugs, French and
  Arabic labels, cited source) moves to #287, linked to #132. This issue's "Done when" is met on the fixture-backed
  tests; `test_catalogue_sectors.py::test_real_catalogue_has_no_sector_options` and R3 pin the silent state.
- Non-blocking: the existing governorate, zone and unanswered views can already be cross-subtracted (a released
  day total minus released subgroups, `test_dashboard_dalila_threshold.py::test_total_released_while_subgroup_of_4_hidden`).
  R5 closes this for the new sector dimension only. Assumption: extending complementary suppression to the other
  dimensions is a separate issue.
- Non-blocking: the sector is not passed to `qualify_project` or the ranking. Assumption: out of scope.
- Open blocker issues: none (#36 closed, #209 merged).

## Verification

1. Gates from `platform/`: `lint-imports`, then the per-module pytest commands above. From `web/`: `npm test --
   dalila`, `npm run typecheck`, `npm run build`.
2. Real path, with a local fixture vocabulary written into a scratch copy of the catalogue (not committed):
   open `/fr/dalila`, pick a governorate, see the sector buttons, pick one, finish a search; repeat in `/ar/dalila`
   by voice. Run `rebuild_summaries` for today, open `/fr/dalila/insights`: a sector with 5 sessions shows, one with 4
   does not, and the smallest other sector is held when the held group is under 5 sessions.
3. Regression signal: any change in the governorate-to-zone path with the real (empty) catalogue, or a sector cell
   under 5 sessions in a dashboard response.

## Out of scope

- Writing the sector vocabulary itself (slugs, French and Arabic labels, cited source): #287, linked to #132, per
  the scope ruling.
- Complementary suppression for the governorate, zone, area and unanswered views.
- Using the sector in the ranking, the incentive qualification, or the weekly brief.
- Sector labels in English, German and Turkish (#278's languages).

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before anything is built.

- **Audit verdict:**
- **Red team verdict:**
- **Raised and fixed:**
- **Raised and rejected:**
- **Could not be checked:**
