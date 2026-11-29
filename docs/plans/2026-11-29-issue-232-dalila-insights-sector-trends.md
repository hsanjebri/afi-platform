# Dalila Insights: demand trends by sector (ask the sector in the guided flow)

- **Issue:** #232 (kata 7fm9)
- **Status:** Draft
- **Kind / product:** features · dalila
- **Base:** `origin/main` (dispatcher's decision); cut at `6ec6408b`, rebased onto `7f0795f6` (with #15, #76, #269),
  citations re-checked after the rebase
- **Modules touched:** `platform/modules/dalila_tools`, `platform/modules/dalila_conversation`,
  `platform/modules/insights`, `platform/app/tests`, `web/`, `mobile/`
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
- `adapters/http.py:42`: `GET /dashboard/dalila`; `platform/app/access.py:39,134-135`: readers `dalila_admin`,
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
- `web/messages/fr.json:383-389` (and `ar.json`, same keys): `dalilaInsights.trends.{title, lede,
  sectorNotCaptured, empty}`.
- `web/lib/dalila-insights-phase-two.ts:11`: `JOURNEY_STEPS = ["governorate", "zone", "area", "ranked", "done"]`,
  checked against `dalilaInsights.phaseTwo.journey.steps` keys (`web/tests/dalila-insights-phase2.test.tsx:145`;
  messages at `web/messages/fr.json:412-418`).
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
   longer than 32 characters (the choice-key bound), and the reserved slugs `other` and `not_asked`. A new contract
   function `incentive_sector_options() -> tuple[SectorOption, ...]` returns `(slug, label_fr, label_ar)` in file
   order. One source of codes for the incentive engine, the conversation and the dashboard. Rejected: a second sector
   list owned by the conversation, which would drift from the incentive conditions.
2. **The step goes after the governorate**: `governorate -> sector -> zone -> area -> ranked -> done`. The entry step,
   the web's initial state and resume stay unchanged, and with an empty vocabulary the flow is exactly today's.
   `flow.next_state` gains `sectors_offered: bool = False`; the governorate branch moves to `"sector"` when it is true,
   to `"zone"` otherwise. The sector branch accepts a `sector:<code>` key, stores `sector_code=<code>`, moves to
   `"zone"`. A pure `flow.settle(state, *, sectors_offered)` turns a stored state at `"sector"` into `"zone"` when no
   sector is offered any more; the service applies it before every turn and every resume. Rejected: sector first,
   which would make the entry step depend on data and touch every flow test and the web initial state.
3. **Buttons by code**: one button per `SectorOption` (key `sector:<slug>`, labels from the catalogue, value
   `None`), then `sector:other` ("Autre secteur" / "قطاع آخر"), then restart. The state stores the code only; a typed
   answer at the sector step is a `restate`, as at every button step. Voice works unchanged through
   `spoken.match_choice`.
4. **Events always carry a code**: the search payload gains `"sector"`: the chosen slug, `"other"`, or `"not_asked"`
   when the state has no sector (step not offered, or a conversation started before the deploy). Every new search
   event therefore falls in exactly one sector cell, which is what makes the release rule below checkable from the
   summary alone. Insights allowlists it as `open_code`; the sector dimension is summarised for `search_completed`
   only.
5. **Release whole or not at all, and only on a clean day** (R5, per the second scope ruling,
   https://github.com/hsanjebri/afi-platform/issues/232#issuecomment-7252596702): a day's sector breakdown reaches
   the dashboard only as the complete partition of that day's searches, every cell at 5 distinct sessions or more,
   and only when no cell of that day is withheld in any other Dalila Insights view. Otherwise every sector cell of
   that day is withheld. Sector rows never leave through the generic `breakdowns` path: `projection.visible` drops
   them, and the only way out is `service.sector_breakdowns`, which applies `projection.release_sector` to the raw
   summary rows of all Dalila events of the window.
6. **Dashboard**: `sector_trends` becomes the real sector view (`basis="sector"`, `sector_captured`, `labels`,
   `cells`); the governorate grid moves to a new `governorate_trends` field so nothing is lost. Both get their cells
   only from `service.breakdowns`.

Rejected for R5, after round 1 of the audit: "hold the smallest released cells until the held group reaches 5
sessions". It summed memberships, not distinct sessions (three sessions in two held cells counted as six), and its
deterministic order leaked: with a known total of 14 and cells 5/5/4, only one 5 was released, which forced the
hidden 5 and so the 4. Any partial release of a partition can be attacked through a total and the suppression order;
all-or-nothing leaves nothing hidden inside what is shown.

Rejected after round 2: releasing a whole sector breakdown when only the governorate breakdown of the day was whole.
The red team combined the released sector cells (16 searches by 16 sessions, so at most two searches per session)
with the governorate and visible-zone totals to pin a hidden zone of 7 searches at exactly 4 sessions. The sector
cells carry information (events against sessions) that bounds any hidden cell of the same searches; the only safe
condition is that nothing of that day is hidden anywhere, which is the second ruling.

**Rules later work relies on, each with a test:**

- **R1, codes only.** `DialogueState.sector_code` is `None`, a slug of the vocabulary at the time of the choice, or
  `"other"`; it is never written from typed or spoken text. Test:
  `test_sector_step.py::test_typed_text_at_sector_step_is_restate_and_state_unchanged`.
- **R2, closed choice.** A `sector:` key that is not among the offered buttons is refused and leaves the state
  unchanged. Test: `test_sector_step.py::test_sector_key_not_offered_is_refused`.
- **R3, silent when empty.** With an empty vocabulary the steps and the buttons are exactly today's; the only change
  is that search events carry `sector="not_asked"`. Test: `test_sector_step.py::test_empty_vocabulary_goes_governorate_to_zone`
  and `test_insight_events_sector.py::test_sector_is_not_asked_when_vocabulary_empty`.
- **R4, 5 distinct sessions.** No sector cell under 5 sessions ever reaches a reader; a breakdown whose cells are all
  at exactly 5 is released (on an otherwise clean day). `n_sessions` is the cell's distinct session count, as
  summarised (`store.py:104`: the largest distinct count under one key, a lower bound when keys rotate, so the rule
  errs towards withholding). Tests: `test_sector_release.py::test_every_cell_at_5_released`,
  `::test_one_sector_cell_at_4_withholds_the_day`, and
  `test_dashboard_dalila_threshold.py::test_every_view_applies_the_threshold` (a sector row added).
- **R5, whole, and only on a clean day, so no subtraction path.** For each day D of the window,
  `projection.release_sector(rows, min_sessions)` returns D's `search_completed` rows of dimension `sector` only if
  all three hold on the raw summary rows of D:
  (a) **complete**: D's `all` row of `search_completed` exists and the sector cells' `n_events` add up to its
  `n_events` (every search carries a code, `not_asked` included, so there is no remainder);
  (b) **every sector cell** has `n_sessions >= MIN_SESSIONS`;
  (c) **nothing else of D is withheld**: every other summary row of D for the three Dalila events the dashboards
  read (`search_completed`, `search_unmet`, `turn_completed`), in every dimension including `all`, has
  `n_sessions >= MIN_SESSIONS`. These rows feed every other Dalila view: governorate trends and demand by zone
  (`search_completed`), unmet demand (`search_unmet`), unanswered questions, journey, language and channel
  (`turn_completed`). `search_completed`'s `area_band` and `outcome` rows, which no view shows, are included too, on
  the cautious side.
  Otherwise every sector row of D is dropped; a missing `all` row fails closed. `projection.visible` drops sector
  rows unconditionally, so `breakdowns` and `insights.contract.breakdowns` never return one.
  Why per day is the right reading of "any view whose window includes that day": every view's cells are per day
  except demand by zone, which sums per-day zone cells over the window, and those per-day sums are already
  recoverable by asking for one-day windows. A withheld cell on another day D' could only be isolated with D's
  total if D' also had a known total, and D' has no sector breakdown because something is withheld on D'; any other
  route to D''s total is a weakness of the existing views, tracked in #293.
  Consequences, each tested: on a released day nothing is hidden anywhere, so no total, no ordering and no
  events-against-sessions bound can recover anything; overlapping memberships cannot lower the bar because each
  released cell clears 5 distinct sessions on its own. The sector view exposes no total and no `all` cell, and
  `n_sessions` is never summed across days. Tests: `test_sector_release.py` (U5), including the round 2 red team
  example, and `test_dashboard_dalila_sector.py` (U7).
- **R6, numbers from code.** Every number in the sector view is a count from the summary; the sector question and
  buttons are code texts (`model_written=False`). Test: `test_sector_step.py::test_sector_question_is_not_model_written`.
- **R7, the journey keeps its continuations.** Inserting `sector` into `Step` would make `sector` the previous step
  of `zone` in `build_journey` (`dashboard_dalila_phase2.py:26-37`), so with an empty vocabulary every `zone`
  continuation would turn to None. Rule: an optional step (`OPTIONAL_STEPS = ("sector",)`) is never the previous step
  of another step; `zone` and `sector` are both measured against `governorate`. Test:
  `test_dashboard_dalila_journey.py::test_zone_continuation_is_against_governorate_with_or_without_sector`.

## Work units

Paths are repo-relative. Each unit's **Files** list is exhaustive.

### U1: Sector labels and options in the catalogue

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** none
- **Files:** `platform/modules/dalila_tools/catalogue.py`, `platform/modules/dalila_tools/models.py`,
  `platform/modules/dalila_tools/contract.py`, `platform/modules/dalila_tools/README.md`,
  `platform/modules/dalila_tools/tests/catalogue_helpers.py`,
  `platform/modules/dalila_tools/tests/test_contract_vocabulary.py`,
  `platform/modules/dalila_tools/tests/test_catalogue_sectors.py` (new). `config/catalogue.yaml` is **not** edited
  (scope ruling: the vocabulary moves to #287). Seven files, two of them one-line fixture edits.
- **Change:**
  - `catalogue.py`: tighten `_SECTOR_SLUG_RE` (`catalogue.py:42`) to `[a-z][a-z0-9_]{0,31}`; add
    `SectorLabels(_Model)` with `fr: str` and `ar: str`, each stripped, 1 to 60 characters; add
    `Catalogue.sector_labels: dict[str, SectorLabels] = {}`; a model validator refuses a slug in `sectors` without an
    entry in `sector_labels`, a key of `sector_labels` not in `sectors`, and the reserved slugs `other` and
    `not_asked`. Error messages name the field, as the existing validators do.
  - `models.py`: `class SectorOption(BaseModel)` with `model_config = ConfigDict(frozen=True, extra="forbid")`
    (required for every model by `tests/test_models.py:147`): `slug: str`, `label_fr: str`, `label_ar: str`.
  - `contract.py`: `def incentive_sector_options() -> tuple[SectorOption, ...]`, built from `catalogue.current()[0]`
    in `sectors` file order; export `SectorOption`. `incentive_sectors()` (`contract.py:170-173`) is unchanged.
  - `README.md`: one paragraph under the sectors rule (`README.md:81-85`): labels required, 32-character bound,
    `other` and `not_asked` reserved, the conversation offers these buttons once the list is written (#287).
  - `tests/catalogue_helpers.py`: `write_catalogue` fills `sector_labels` with `{slug: {"fr": slug, "ar": slug}}`
    when `sectors` is given and `sector_labels` is not (so `test_catalogue.py` and `test_catalogue_guards.py`, which
    pass `sectors=` through `load` and `only`, keep working unchanged). A caller can pass `sector_labels={}` to test
    the refusal.
  - `tests/test_contract_vocabulary.py`: `test_incentive_sectors_copy_in_file_order` (line 37) builds
    `Catalogue(..., sectors=[...])` directly: give it matching `sector_labels`.
- **Tests:** `test_catalogue_sectors.py`: `test_options_follow_file_order_with_both_labels`,
  `test_slug_without_labels_refused`, `test_label_for_unknown_slug_refused`, `test_reserved_slugs_refused`
  (`other`, `not_asked`), `test_slug_of_32_chars_ok_33_refused` (boundary), `test_empty_label_refused`,
  `test_blank_label_refused_after_strip`, `test_label_is_stripped`, `test_label_of_60_chars_ok_61_refused`
  (boundary, counted after stripping),
  `test_sector_option_is_frozen_and_forbids_extra`, `test_real_catalogue_has_no_sector_options` (pins the silent
  state of the scope ruling).
- **Done when:** `cd platform && pytest modules/dalila_tools -rs` is green.

### U2: Conversation contract, flow and buttons

- **Module:** `platform/modules/dalila_conversation`
- **Depends on:** U1 (`incentive_sector_options`, `SectorOption`)
- **Files:** `platform/modules/dalila_conversation/contract.py`, `platform/modules/dalila_conversation/flow.py`,
  `platform/modules/dalila_conversation/choices.py`, `platform/modules/dalila_conversation/tests/test_contract.py`,
  `platform/modules/dalila_conversation/tests/test_sector_flow.py` (new).
- **Change:**
  - `contract.py`: `Step` gains `"sector"` between `"governorate"` and `"zone"`; `SECTOR_OTHER = "other"`;
    `SECTOR_NOT_ASKED = "not_asked"`; `SECTOR_CODE_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"`;
    `DialogueState.sector_code: str | None = Field(default=None, pattern=SECTOR_CODE_PATTERN)`;
    `def sector_step_active() -> bool` (true when the vocabulary offers at least one sector; delegates to
    `choices.sectors_offered()`), listed in `health()` like the other functions.
  - `flow.py`: `next_state(state, *, choice=None, area=None, sectors_offered: bool = False)`. Governorate branch:
    next step `"sector"` if `sectors_offered` else `"zone"`, and clears `sector_code`. New sector branch: refuse unless
    the key starts with `sector:`; store the suffix as `sector_code`; next step `"zone"`, clearing zone, area and lots.
    `settle(state, *, sectors_offered) -> DialogueState`: a state at `"sector"` with `sectors_offered` false becomes
    `"zone"`; any other state is returned unchanged. Restart unchanged.
  - `choices.py`: `sectors_offered() -> bool`; `sector_choices() -> list[ChoiceOption]`: one
    `_option(f"sector:{o.slug}", o.label_fr, o.label_ar, None)` per option, then
    `_option("sector:other", "Autre secteur", "قطاع آخر", None)`, then `restart_choice()`; `[]` when the vocabulary
    is empty. `choices_for` gains the `"sector"` branch.
  - `tests/test_contract.py`: `test_health_lists_contract_functions_only` (line 109) gains `"sector_step_active"`.
- **Tests:** `test_sector_flow.py` (pure; the vocabulary is monkeypatched on `choices.tools.incentive_sector_options`
  with invented slugs `sector_a`, `sector_b`): `test_governorate_goes_to_zone_when_no_sector_offered`,
  `test_governorate_goes_to_sector_when_offered`, `test_sector_choice_stores_code_and_goes_to_zone`,
  `test_sector_step_refuses_a_zone_key`, `test_settle_moves_a_stale_sector_state_to_zone`,
  `test_settle_keeps_other_states`, `test_sector_buttons_in_catalogue_order_then_other_then_restart`,
  `test_no_sector_buttons_when_vocabulary_empty`, `test_sector_labels_in_both_languages`,
  `test_old_state_without_sector_code_loads`, `test_state_rejects_sector_code_with_space_or_uppercase`,
  `test_sector_step_active_follows_the_vocabulary`.
- **Done when:** `cd platform && pytest modules/dalila_conversation -rs` is green (all existing tests unchanged
  except `test_contract.py`).

### U3: Conversation service, texts and voice

- **Module:** `platform/modules/dalila_conversation`
- **Depends on:** U2
- **Files:** `platform/modules/dalila_conversation/texts.py`, `platform/modules/dalila_conversation/service.py`,
  `platform/modules/dalila_conversation/README.md`, `platform/modules/dalila_conversation/tests/conversation_helpers.py`,
  `platform/modules/dalila_conversation/tests/test_sector_step.py` (new),
  `platform/modules/dalila_conversation/tests/test_sector_spoken.py` (new).
- **Change:**
  - `texts.py`: `question_sector`: "Quel est le secteur d'activité de votre projet ?" / "ما هو قطاع نشاط مشروعك ؟".
  - `service.py`: `_QUESTIONS["sector"] = "question_sector"` (`service.py:29-33`); in `_turn`
    (`service.py:214-240`), first line after the language update:
    `state = flow.settle(state, sectors_offered=choices.sectors_offered())`, and pass the same flag to
    `flow.next_state`; in `resume` (`service.py:244-259`), apply `flow.settle` before the step branches. So an old
    sector button sent to a state whose vocabulary has gone empty is answered at the zone step with its buttons,
    never at a buttonless sector step.
  - `tests/conversation_helpers.py`: `with_sectors(monkeypatch, *slugs)` patching
    `choices.tools.incentive_sector_options` with invented options; other tests keep the real, empty catalogue.
  - `README.md`: the flow line becomes `governorate -> [sector] -> zone -> area -> ranked -> done`, with the rule that
    the step appears only when the catalogue lists sectors.
- **Tests:** `test_sector_step.py`: `test_empty_vocabulary_goes_governorate_to_zone` (R3),
  `test_governorate_then_sector_question_and_buttons`, `test_sector_button_stores_code_and_asks_zone`,
  `test_other_button_stores_other`, `test_sector_key_not_offered_is_refused` (R2),
  `test_typed_text_at_sector_step_is_restate_and_state_unchanged` (R1), `test_sector_question_is_not_model_written`
  (R6), `test_restart_from_sector_step_clears_sector`,
  `test_old_sector_button_after_vocabulary_emptied_is_answered_at_zone` (the stale-POST case),
  `test_resume_of_stale_sector_state_shows_zone_buttons`. `test_sector_spoken.py`: through `spoken.match_choice`, a
  French and an Arabic utterance each pick the matching `sector:` button, "autre secteur" picks `sector:other`, an
  unrelated utterance matches nothing. Existing tests stay unchanged (the real vocabulary is empty).
- **Done when:** `cd platform && pytest modules/dalila_conversation -rs` is green.

### U4: The sector code in the search events

- **Module:** `platform/modules/dalila_conversation`
- **Depends on:** U3 (service flow and `with_sectors`)
- **Files:** `platform/modules/dalila_conversation/insight_events.py`,
  `platform/modules/dalila_conversation/tests/test_insight_events.py`,
  `platform/modules/dalila_conversation/tests/test_insight_events_sector.py` (new).
- **Change:** the search payload (`insight_events.py:46-50`, copied into `search_unmet`) gains
  `"sector": after.sector_code or SECTOR_NOT_ASKED`; docstring: the sector is a catalogue code, `other` or
  `not_asked`, never text. `turn_completed` is unchanged.
- **Tests:** `test_insight_events.py`: `SEARCH_KEYS` (line 22) gains `"sector"`. `test_insight_events_sector.py`:
  `test_search_event_carries_the_chosen_sector_code`, `test_other_is_published_as_other`,
  `test_sector_is_not_asked_when_vocabulary_empty`, `test_turn_completed_has_no_sector`,
  `test_typed_text_never_reaches_sector` (typed words at the sector step, then a button: the payload holds the code).
- **Done when:** `cd platform && pytest modules/dalila_conversation -rs` is green.

### U5: Insights projection: sector dimension and the release rule

- **Module:** `platform/modules/insights`
- **Depends on:** none (uses `open_code`; the codes `other` and `not_asked` need no import)
- **Files:** `platform/modules/insights/projection.py`, `platform/modules/insights/tests/test_dalila_projection.py`,
  `platform/modules/insights/tests/test_sector_release.py` (new).
- **Change:**
  - `_DALILA_SEARCH` (`projection.py:44-50`) gains `"sector": ("sector", "open_code")`.
  - `DIMENSIONS["dalila_conversation.search_completed"]` (`projection.py:114`) gains `"sector"` (last).
    `search_unmet` does **not** (its sector attr is stored but never summarised).
  - Constants: `SECTOR_BREAKDOWN = ("dalila_conversation.search_completed", "sector")` and
    `SECTOR_GATE_EVENTS = ("dalila_conversation.search_completed", "dalila_conversation.search_unmet",
    "dalila_conversation.turn_completed")`.
  - `visible(rows, min_sessions)` (`projection.py:188-190`) keeps its signature and per-row rule and also drops every
    row whose `(event_name, dimension)` is `SECTOR_BREAKDOWN`, whatever its counts.
  - New `release_sector(rows, min_sessions=MIN_SESSIONS) -> list[BreakdownRow]`: pure; takes raw summary rows (any
    events, any days; rows of other events are ignored) and returns the sector rows of each day that passes R5
    (a), (b) and (c), sorted by (day, value). Docstring states R5, the per-day reading and why partial release is
    refused.
- **Tests:** `test_dalila_projection.py`: `test_dimensions_are_the_planned_ones` updated; the sample search payload
  gains `sector`; new `test_sector_with_space_or_uppercase_dropped`, `test_visible_never_returns_sector_rows`.
  `test_sector_release.py`, on synthetic `BreakdownRow`s; a helper `clean_day(day)` builds a day where every
  Dalila row is at 5 sessions or more, and each test changes one thing:
  - `test_whole_clean_day_released` (sector cells 6, 5, 5 sessions adding up to the `all` events);
  - `test_every_cell_at_5_released` and `test_one_sector_cell_at_4_withholds_the_day` (boundary);
  - `test_round2_red_team_hidden_zone_withholds_the_day`: one session key, every search unmet;
    `search_completed` and `search_unmet` each with `all` 16 events / 8 sessions, governorate 16/8, zone A 9/5,
    zone B 7/4, sectors `sector_a` 8/8 and `sector_b` 8/8, turn rows at 5 or more: no sector row is released;
  - `test_round2_red_team_control_zone_at_5_releases` (same rows, zone B at 7/5: both sector rows released);
  - `test_round1_red_team_5_5_4_against_known_total_14_shows_nothing`;
  - `test_round1_overlapping_memberships_withhold` (20 sessions in `sector_a`; three sessions in both `sector_b` and
    `sector_c`, so each holds 3 while their memberships sum to 6);
  - one test per other view's data held at 4 sessions, each withholding the day: `test_held_governorate_cell_withholds`,
    `test_held_zone_cell_withholds`, `test_held_unmet_cell_withholds` (zone, governorate, area band, outcome, `all`),
    `test_held_unanswered_or_turn_total_withholds` (`turn_completed` `outcome` and `all`),
    `test_held_journey_step_withholds`, `test_held_language_or_channel_withholds`;
  - `test_incomplete_partition_withholds` (events without a sector, as before the deploy);
  - `test_missing_all_row_withholds` (fail closed);
  - `test_a_held_cell_on_another_day_does_not_withhold` (per day);
  - `test_rassed_rows_are_ignored`;
  - `test_release_does_not_depend_on_values_or_order` (relabelled or reordered cells give the same yes/no);
  - `test_search_unmet_has_no_sector_dimension`.
- **Done when:** `cd platform && pytest modules/insights/tests/test_dalila_projection.py modules/insights/tests/test_sector_release.py -rs` is green.

### U6: Journey view keeps its continuations

- **Module:** `platform/modules/insights`
- **Depends on:** U2 (`Step` gains `"sector"`)
- **Files:** `platform/modules/insights/dashboard_dalila_phase2.py`,
  `platform/modules/insights/tests/test_dashboard_dalila_journey.py`.
- **Change:** `OPTIONAL_STEPS: tuple[str, ...] = ("sector",)`; in `build_journey`, the previous step of a step is the
  nearest earlier step of `STEP_ORDER` that is not in `OPTIONAL_STEPS` (None for the first step). Docstring states R7.
- **Tests:** `test_zone_continuation_is_against_governorate_with_or_without_sector` (governorate 10, sector 8, zone 6
  sessions: zone continuation 0.6, sector continuation 0.8; same rows without sector: zone still 0.6);
  `test_sector_cell_sorted_between_governorate_and_zone`; existing tests (e.g. line 33) green unchanged.
- **Done when:** `cd platform && pytest modules/insights/tests/test_dashboard_dalila_journey.py -rs` is green.

### U7: Insights dashboard: sector view and governorate view

- **Module:** `platform/modules/insights`
- **Depends on:** U1 (`incentive_sector_options`), U2 (`sector_step_active`), U5 (`release_sector`, `visible`), U6
  (the module gate needs the journey fix once `Step` has `"sector"`)
- **Files:** `platform/modules/insights/contract.py`, `platform/modules/insights/service.py`,
  `platform/modules/insights/dashboard_dalila.py`, `platform/modules/insights/tests/test_dashboard_dalila_trends.py`,
  `platform/modules/insights/tests/test_dashboard_dalila_sector.py` (new),
  `platform/modules/insights/tests/test_dashboard_dalila_threshold.py`,
  `platform/modules/insights/tests/dalila_dashboard_helpers.py`. Seven files; the last two get one-line edits.
- **Change:**
  - `contract.py`: `class SectorLabel(BaseModel)`: `code`, `label_fr`, `label_ar`. `SectorTrends`
    (`contract.py:459-463`): `basis: Literal["sector"] = "sector"`, `sector_captured: bool = False`,
    `labels: list[SectorLabel] = []`, `cells: list[DalilaCell]`; docstring states R4 and R5. New `GovernorateTrends`:
    `basis: Literal["governorate"] = "governorate"`, `cells`. `DalilaDashboard` (`contract.py:478-486`) gains
    `governorate_trends: GovernorateTrends = Field(default_factory=lambda: GovernorateTrends(cells=[]))` (the default
    keeps `proc_drafts/tests/test_dalila_weekly_brief.py:75` valid untouched).
  - `service.py`: `sector_breakdowns(day_from, day_to, engine=None) -> list[BreakdownRow]` = `_check_window`, then
    `projection.release_sector(sql_store.read_summary(engine or get_engine(), day_from, day_to, None))` (all events
    of the window, so condition (c) sees every Dalila view's rows). `dalila_dashboard` (`service.py:115-122`) passes
    its result to `dashboard_dalila.build` as a new `sectors` argument. Not exported from the contract.
  - `dashboard_dalila.py`: `build_governorate_trends(searches)` = today's `build_trends` (`dashboard_dalila.py:100-101`);
    `build_sector_trends(sectors)` = `_cells(sectors, "sector")`, `sector_captured =
    dalila_conversation.contract.sector_step_active()`, `labels` = the current `incentive_sector_options()` (the
    reserved codes `other` and `not_asked` are labelled by the screen). A released cell whose code is no longer in
    the vocabulary is still shown. No `all` cell, no total. `build()` fills both fields. Module docstring: cells come
    only from `breakdowns` and `sector_breakdowns`, both through `projection`; R5 restated.
  - `dalila_dashboard_helpers.py`: `all_cells` (line 63) includes `governorate_trends.cells`.
- **Tests:** `test_dashboard_dalila_trends.py` rewritten: governorate cells under `governorate_trends` (today's
  expectations), `test_sector_view_keys` = `{"basis", "sector_captured", "labels", "cells"}`,
  `test_sector_not_captured_when_vocabulary_empty`. `test_dashboard_dalila_sector.py` (rows through the real
  `read_summary` stub of `use_summary`, so the real projection runs): `test_clean_day_shows_every_sector_cell`,
  `test_day_with_a_sector_cell_at_4_shows_no_sector_cell`,
  `test_round2_red_team_example_shows_no_sector_cell_through_the_dashboard` (the U5 rows; the zone and governorate
  views are unchanged), `test_round1_5_5_4_shows_nothing_through_the_dashboard`,
  `test_sector_view_has_no_total_or_all_cell`, `test_sector_n_sessions_never_summed_across_days`,
  `test_labels_follow_the_catalogue`, `test_sector_captured_true_with_fixture_vocabulary`.
  `test_dashboard_dalila_threshold.py`: `test_every_view_applies_the_threshold` adds a held `sector` row;
  `test_the_dashboard_reads_only_through_breakdowns` (line 90) also accepts exactly one `sector_breakdowns` call and
  asserts that no row returned by `breakdowns` has dimension `sector`.
- **Done when:** `cd platform && pytest modules/insights -rs` is green.

### U8: App tests follow the dashboard shape

- **Module:** `platform/app/tests`
- **Depends on:** U7
- **Files:** `platform/app/tests/test_api_dalila_dashboard.py`, `platform/app/tests/test_dalila_insights_flow.py`.
- **Change:** `TOP_KEYS` (line 22) gains `governorate_trends`; line 80 still asserts `sector_captured is False`
  (empty vocabulary). `test_dalila_insights_flow.py` (lines 94, 108): the governorate assertions read
  `governorate_trends.cells`; the flow itself is unchanged (empty vocabulary).
- **Done when:** `cd platform && pytest app/tests/test_api_dalila_dashboard.py -rs` is green;
  `test_dalila_insights_flow.py` is integration, skipped without Postgres, run by CI's image test.

### U9: Insights messages and the journey step list

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/lib/dalila-insights-phase-two.ts`.
- **Change:** `dalilaInsights` namespace only (`fr.json:383-389` `trends`, `fr.json:412-418` journey `steps`), keys
  **added** only (`trends.sectorNotCaptured` stays until U10 removes it, so nothing that reads it breaks in this
  wave): new `sectorTrends.{title: "Tendances par secteur", lede: "Recherches publiées par secteur et par jour. Une
  journée n'est montrée que si rien n'est masqué ce jour-là dans les autres vues.", notCaptured: "Secteur non encore
  demandé aux visiteurs.", empty: "Aucune journée n'est affichée sur cette période.", codes: {other: "Autre secteur",
  not_asked: "Secteur non demandé"}}`; `phaseTwo.journey.steps.sector`: "Secteur". Arabic equivalents with the same
  keys ("اتجاهات حسب القطاع", "قطاع آخر", "لم يُسأل عن القطاع", "القطاع", ...). `JOURNEY_STEPS`
  (`dalila-insights-phase-two.ts:11`) gains `"sector"` between `"governorate"` and `"zone"`, in the same unit as its
  message key, because `web/tests/dalila-insights-phase2.test.tsx:145` checks one against the other.
- **Tests:** `web/tests/dalila-insights-messages.test.ts` (fr/ar parity) and `dalila-insights-phase2.test.tsx:145`,
  both unchanged.
- **Done when:** `cd web && npm test -- dalila-insights-messages dalila-insights-phase2 && npm run typecheck` is green.

### U10: Insights screen: "Tendances par secteur"

- **Module:** `web/`
- **Depends on:** U9 (message keys). The JSON shape is fixed by this plan; fixtures, not the API, drive the tests.
- **Files:** `web/lib/dalila-insights.ts`, `web/components/dalila/insights-trends.tsx`,
  `web/components/dalila/insights-sector-trends.tsx` (new), `web/app/[locale]/(dalila)/dalila/insights/page.tsx`,
  `web/tests/dalila-insights.test.tsx`, `web/messages/fr.json`, `web/messages/ar.json` (only to remove
  `dalilaInsights.trends.sectorNotCaptured`; U9 edits these files in an earlier wave).
- **Change:**
  - `dalila-insights.ts` (line 42): `SectorTrends = { basis: "sector"; sector_captured: boolean; labels:
    SectorLabel[]; cells: DalilaCell[] }`, `SectorLabel = { code: string; label_fr: string; label_ar: string }`,
    `GovernorateTrends = { basis: "governorate"; cells: DalilaCell[] }`; `DalilaDashboard.governorate_trends`.
  - `insights-trends.tsx`: takes `GovernorateTrends`; the sector notice moves out; remove
    `trends.sectorNotCaptured` from both message files.
  - `insights-sector-trends.tsx`: same `InsightsGrid` (missing cell shows `notShown`, never 0); row label: reserved
    codes from `sectorTrends.codes`, otherwise the locale's label from `labels`, otherwise the code; when
    `!sector_captured` shows `data-testid="sector-not-captured"` with `sectorTrends.notCaptured`.
  - `page.tsx` (line 72): renders the sector view, then the governorate view.
- **Tests:** `dalila-insights.test.tsx`: fixture updated; `sector_view_renders_labels_by_locale`,
  `sector_view_labels_reserved_codes_from_messages`, `sector_view_missing_cell_is_not_shown_never_zero`,
  `sector_view_unknown_code_falls_back_to_code`, `sector_view_shows_not_captured_notice` (moved),
  `governorate_view_still_renders`, `ar_renders_rtl` updated.
- **Done when:** `cd web && npm test -- dalila-insights && npm run typecheck` is green.

### U11: Conversation step name on the web

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/lib/dalila-conversation.ts`, `web/tests/dalila-conversation.test.ts`.
- **Change:** `Step` (`dalila-conversation.ts:8`) gains `"sector"`; no rendering change (`conversation.tsx:152`
  special-cases only `area`).
- **Tests:** `dalila-conversation.test.ts`: `applyReply_accepts_sector_step`.
- **Done when:** `cd web && npm test -- dalila-conversation && npm run typecheck` is green.

### U12: Mobile accepts the sector step

- **Module:** `mobile/`
- **Depends on:** none
- **Files:** `mobile/lib/dalila.ts`, `mobile/tests/dalila.test.ts`.
- **Change:** `Step` (`mobile/lib/dalila.ts:8`) and `STEPS` (`mobile/lib/dalila.ts:21`) gain `"sector"` between
  `"governorate"` and `"zone"`. Without it `isReply` (`mobile/lib/dalila.ts:265`) rejects every reply at the sector
  step and `mobile/lib/api.ts:126` turns that into a server error, for converse, resume and spoken replies alike.
  Sector keys (`sector:<slug>`, `sector:other`) already fit `CHOICE_KEY_PATTERN` (`mobile/lib/dalila.ts:121`).
- **Tests:** `mobile/tests/dalila.test.ts`: `accepts_a_reply_at_the_sector_step` (with `sector:` choices) and
  `still_rejects_an_unknown_step` (the existing case at line 117 stays).
- **Done when:** `cd mobile && npm test -- dalila && npm run typecheck` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U5, U9, U11, U12 | No dependency; `dalila_tools`; `insights/projection.py` and its tests; the message files and `dalila-insights-phase-two.ts` (keys added only); `web/lib/dalila-conversation.ts`; `mobile/`. No shared file, and no unit's gate needs another's output |
| 2 | U2, U10 | U2 needs U1; U10 needs U9 and is the only web unit of the wave, so its typecheck sees no concurrent web edit |
| 3 | U3, U6 | U3 needs U2; U6 needs U2's `Step`. Conversation service/texts/helpers vs `dashboard_dalila_phase2.py` and the journey test |
| 4 | U4, U7 | U4 needs U3; U7 needs U1, U2, U5, U6. `insight_events.py` and its tests vs insights contract, service, `dashboard_dalila.py` and its tests |
| 5 | U8 | Needs U7's dashboard shape |

## Test strategy

- The spec (this plan's R1 to R7), the tests named per unit, and the code are three independent points. R5 is tested
  twice: at the projection (pure rows) and through the dashboard (the only public path), including both round 1
  counterexamples (overlapping memberships; 5/5/4 against a known total of 14) and the round 2 one (a hidden zone of
  7 searches / 4 sessions beside two sectors of 8/8), plus its control (the same zone at 5 sessions releases).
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

- Empty vocabulary (today): no step, payload `sector="not_asked"`, dashboard `sector_captured=False`, notice shown
  (R3). A day whose searches are all `not_asked`, at 5 sessions or more, with a whole governorate breakdown, shows a
  single "Secteur non demandé" row: it says nothing the governorate view does not already say.
- Exactly one sector: one sector button plus "Autre secteur" and restart.
- A state saved at step `sector`, then the list emptied: `flow.settle` moves it to `zone` before the turn or the
  resume, so an old sector button gets the zone question and buttons, never a buttonless sector step (U3).
- A state saved before the deploy (no `sector_code`): loads with `None`; its search event carries `not_asked`.
- Days with events from before the deploy (no `sector` attr): the sector partition is incomplete, so the day shows no
  sector cell (R5 (a)).
- A state written by the new code read by an older replica (rolling deploy): `extra="forbid"` makes it unreadable,
  `memory.py:82` gives a fresh state. Accepted, short window.
- A slug removed from the catalogue while old cells hold it: still shown, labelled by its code.
- Slug of 32 characters accepted, 33 refused at load (choice-key bound); slugs `other` and `not_asked` refused.
- Every sector cell at exactly 5 sessions: released. One cell at 4: the whole day withheld (R4, R5).
- A visitor who restarts and picks another sector the same day is in two cells. Nothing is held beside released cells,
  and each released cell clears 5 distinct sessions on its own, so the overlap cannot be used (R5).
- Any cell of the day withheld in another Dalila view (governorate, zone, unmet, unanswered, journey, language,
  channel), even when every sector cell is at 5 or more: the whole sector breakdown of that day is withheld (R5 (c)).
  The round 2 example (hidden zone 7/4 beside two sectors 8/8) is one such day.
- A withheld cell on another day of the window does not withhold this day (R5, per day).
- Utility cost, accepted by the ruling: the sector view shows only days on which nothing is hidden anywhere, so on
  thin traffic it will often be empty.
- Typed or spoken words at the sector step that match no button: `restate`, state unchanged.

## Project rules

- **Numbers from code.** Counts come from the nightly summary; the threshold and the release rule are code; the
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
- **Events.** `search_completed`, `search_unmet` gain `sector` (always a code); consumer is `insights.projection`
  only; only `search_completed` is summarised by sector.
  `turn_completed` is unchanged in shape but its `step` takes the new value `sector` (allowlisted automatically,
  `projection.py:37,97`); the journey view orders steps by `Step` and is fixed by U6 (R7); the web journey grid by
  U11.
- **Schema.** No migration: state is JSON in a key-value store; summaries are generic rows. Past events have no
  sector; `rebuild_summaries` is not needed.
- **Roles.** No new route; `GET /dashboard/dalila` keeps `dalila_admin`, `afi_agent` (`access.py:39,134-135`).
  `platform/app/tests/test_access.py` is **not** touched.
- **Jobs.** The nightly summary (`app/worker.py:49,279`) picks up the new dimension through `projection.DIMENSIONS`.
- **Readers of `breakdowns`.** `insights.contract.breakdowns` (`contract.py:639`) and `service.breakdowns`
  (`service.py:148-151`) both pass through `projection.visible`, which drops sector rows; the only path to sector
  cells is `service.sector_breakdowns` (not in the contract), used by `dalila_dashboard`. So R5 holds for every
  reader, not only the dashboard.
- **Mobile.** `mobile/lib/dalila.ts:21,265` validates the reply step against a closed list; U12 adds `sector`.
- **Screens.** Insights page (both languages) gains a section; the conversation screen (web and mobile) shows a new
  button set. The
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
  R5 releases a sector day only when nothing of that day is hidden anywhere, so it adds no path; it does not repair
  the existing views. Their weaknesses are tracked in #293.
- Non-blocking: the sector is not passed to `qualify_project` or the ranking. Assumption: out of scope.
- Open blocker issues: none (#36 closed, #209 merged).

## Verification

1. Gates from `platform/`: `lint-imports`, then the per-module pytest commands above. From `web/`: `npm test --
   dalila`, `npm run typecheck`, `npm run build`.
2. Real path, with a local fixture vocabulary written into a scratch copy of the catalogue (not committed):
   open `/fr/dalila`, pick a governorate, see the sector buttons, pick one, finish a search; repeat in `/ar/dalila`
   by voice; check the mobile app answers at the sector step. Run `rebuild_summaries` for today, open
   `/fr/dalila/insights`: on a day where every Dalila cell is at 5 sessions or more the day's sector cells show; add a
   search that leaves one zone at 4 sessions and the whole day disappears from the sector view while the other views
   are unchanged.
3. Regression signal: any change in the governorate-to-zone path with the real (empty) catalogue, or a sector cell
   under 5 sessions in a dashboard response.

## Out of scope

- Writing the sector vocabulary itself (slugs, French and Arabic labels, cited source): #287, linked to #132, per
  the scope ruling.
- Repairing the existing governorate, zone, unmet and unanswered views' cross-subtraction: #293.
- Using the sector in the ranking, the incentive qualification, or the weekly brief.
- Sector labels in English, German and Turkish (#278's languages).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, read-only, on commits 7ae9cf37 and 2935d755.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - Blocker (both reports): the old R5 ("hold the smallest released cells until the held group reaches 5") summed
    memberships, not distinct sessions, and its deterministic order leaked a 4-session cell against a known total of
    14 (cells 5/5/4). R5 is now whole-or-nothing per day: released only as a complete partition (every search carries
    a code, `not_asked` included, so the sector cells must add up to the day's `all` row), every cell at 5 distinct
    sessions or more, and only on a day whose governorate breakdown is itself complete and whole, so the sector view
    never supplies a total the screen does not already give. The coordinator suggested all-or-nothing with distinct
    sessions and a remainder check; adopted, with the remainder made zero by construction (`not_asked`) and the
    governorate condition added. Both counterexamples are now named tests in U5 and U7.
  - Red team, stale POST: an old sector button sent to a state whose vocabulary went empty would be refused before
    `_advance`, leaving a buttonless sector step. `flow.settle` now runs at the start of `_turn` and of `resume` (U2,
    U3), with a test for that exact request.
  - Both reports: mandatory labels broke existing fixtures. U1 now lists `tests/catalogue_helpers.py` (fills labels
    when a test gives `sectors`) and `tests/test_contract_vocabulary.py`.
  - Audit: `test_contract.py:109` pins the contract's function set; it is now in U2's files.
  - Audit: U5 (now U7) ran the whole insights gate while the journey fix sat in the same wave. The journey fix is now
    U6, and U7 depends on it.
  - Audit: units over the touch budget. The conversation work is split into U2 (contract, flow, buttons) and U3
    (service, texts, voice); app tests moved out of the dashboard unit into U8; the web work is split into U9
    (messages), U10 (insights screen) and U11 (step lists). U1 keeps seven files, two of them one-line fixture edits.
  - Audit: `SectorOption` must set `extra="forbid"` as well as `frozen` (`tests/test_models.py:147`); stated in U1.
  - Rebase onto `7f0795f6`: citations re-checked; `access.py` routes are now at lines 134-135 and the
    `dalilaInsights` messages at `fr.json:383-389` and `412-418`; no other cited file changed.
- **Raised and rejected:** none. (The round 1 R5 above is superseded by round 2.)
- **Could not be checked:** the reviewers could not run pytest, `lint-imports` or the web tests (no tools in the
  supplied environment), nor Postgres, Redis, CI or browser and voice QA. The planner did not run them either.

Round 2 (the last), Codex `gpt-6.1-sol` at effort `max`, read-only, on commit 07165646.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Ruling:** the dispatching session ruled on the red team blocker
  (https://github.com/hsanjebri/afi-platform/issues/232#issuecomment-7252596702): a day's sector breakdown is
  released only when no cell of that day is withheld in any other Dalila Insights view, on top of the 5-session and
  full-coverage conditions; existing views' weaknesses go to #293.
- **Raised and fixed:**
  - Red team blocker: released sector cells (16 events / 16 sessions) bounded a hidden zone of 7 searches to exactly 4
    sessions through the governorate and visible-zone totals. R5 (c) is now "nothing else of that day is withheld"
    over every summary row of `search_completed`, `search_unmet` and `turn_completed` (all the rows behind every
    other Dalila view), checked in `projection.release_sector`; `visible` drops sector rows so the generic
    `breakdowns` path can never return one; `service.sector_breakdowns` is the single way out. The red team's rows
    are a named test in U5 and in U7, with a control.
  - Both reports: U10 and U11 gated on each other. `JOURNEY_STEPS` moved into U9 with its message key; U9 adds keys
    only; U10 removes `trends.sectorNotCaptured` itself and is the only web unit of wave 2; U11 (web `Step`) has no
    dependency and runs in wave 1.
  - Audit: mobile validates the reply step against a closed list (`mobile/lib/dalila.ts:21,265`); new unit U12.
  - Audit: label boundaries; U1 now names the strip, blank-after-strip and 60/61-character tests.
  - Audit (minor): U1 and U7 keep seven files and U3 six; the extra files are one-line edits to test helpers. Kept,
    to avoid more waves for mechanical edits.
- **Raised and rejected:** none.
- **Could not be checked:** the reviewers ran 104 existing tests and the three import-linter contracts read-only
  (green); full gates, web and mobile dependencies, Postgres, Redis, CI, browser and voice were not run.
