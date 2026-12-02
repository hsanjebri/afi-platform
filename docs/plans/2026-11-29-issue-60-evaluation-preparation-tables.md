# Rassed: evaluation preparation tables (R2-06)

- **Issue:** #60 (kata `mxxa`)
- **Status:** Draft (audited, round 1 reconciled)
- **Kind / product:** features · rassed · wave-3
- **Modules touched:** new `platform/modules/proc_evaluation`; `platform/modules/proc_rules` (one catalogue
  section and its accessor); `platform/modules/guards` (field levels); `platform/app` (router, access policy,
  tests); `web/` (one screen, one component, one lib, messages); `data/rassed/rules/rules_draft.yaml` (the
  catalogue)
- **Plan item:** R2-06 · phase 2 · wave 3 ("Tableaux comparatifs et signalement d'anomalies, sans jamais désigner
  un attributaire" / "Le comité reçoit un tableau, la décision reste la sienne")
- **Base:** `origin/main`. Planned on `6ec6408b`; the worktree was rebased on `938c09a2` (with #15 and #76) and
  every citation below was re-checked on that tree.
- **Branch:** `issue-60-evaluation-preparation-tables`
- **Date:** 2026-11-29

## Context

The evaluation committee opens the offers of a lot and must compare them. Today Rassed records the offers
received and the committee sessions in the nine-phase contract record (#56), but nothing puts those offers side
by side, and nothing points out what deserves a second look: an offer far below the others, two offers with the
same amount, a bidder recorded twice, or an offer received after the opening.

This issue builds that table, computed by code, with anomaly flags, for the committee only. The table must never
name, rank, order by price or recommend a winner: the committee decides and Rassed prepares. Offers, amounts and
bidder names during evaluation are confidential, so no model is called anywhere in this feature.

AFI provided no offer data. Offers exist only once an officer records them through the existing record form
(`POST /lots/{lot_id}/record/entries`). Tests use synthetic, fictitious offers built in code. No demo data is
seeded on real lots (decision D9 of the #56 plan).

## Current state

Evidence below was read in the worktree, rebased on `938c09a2`.

- `platform/modules/proc_contracts/contract.py:245`: `BidReceived(_EntryBase)`, `kind="bid"`.
  - Its own fields: `bidder: str` (free text) and `amount_excl_vat: Money = Field(gt=0)` (`Decimal`, 18 digits,
    3 decimals).
  - Base fields: `lot_id`, `on` (date received), `recorded_by`, `confirmed`, `correction`, `corrects`, `note`,
    `label: Literal["recorded", "simulé"]`.
- `platform/modules/proc_contracts/contract.py:251`: `CommitteeSessionEntry`, `kind="committee_session"`.
  - `body` is one of `opening | evaluation | purchasing_commission | markets_commission | board`.
  - `number: str | None`.
  - `opinion: favourable | unfavourable | reserved | None`.
- `platform/modules/proc_contracts/contract.py:315`: `RecordedEntry` wraps an entry. It adds `id`, `n`,
  `lot_label`, `phase`, `trigger`, `recorded_at`, `superseded_by` (filled on read) and `flags: list[str]`
  (computed when the entry is written, never recomputed).
- `platform/modules/proc_contracts/contract.py:408`: `list_entries(lot_id=None) -> list[RecordedEntry]`.
  - Entries come oldest first, with corrected entries included and `superseded_by` filled.
  - It is the only public reader of entries.
- `platform/modules/proc_contracts/contract_record.py:112` and `:132`: `superseded_ids` and `current_entries`
  resolve corrections. They are not exported by `contract.py`, so another module filters `list_entries` on
  `superseded_by is None` itself.
- `platform/modules/proc_contracts/contract_record.py:274-277`: `entry_flags` sets `bid_after_opening` when
  `lot.opening is not None and entry.on > lot.opening.date()`.
  - It runs at write time, against the lot as it stood then.
  - Recording or correcting the opening later leaves the stored flag stale. The red team confirmed both
    directions with read-only probes.
- `platform/modules/proc_contracts/contract.py:119`: `list_tenders(...)` lists every lot.
  - `TenderLot` carries `id`, `n`, `lot`, `opening`, `sent_for_evaluation`, `evaluation_report`, `j120`,
    `evaluation_days` and `status`.
  - It also carries `awardee` (`:59`) and `amount_tnd`, which this feature must not surface.
- `platform/modules/proc_contracts/contract.py:533`: a second, older offer store exists (`list_bids`, `BidRecord`
  with an opaque `bidder_ref`). It has no HTTP route and is not read here (see Risks).
- `platform/modules/proc_contracts/service.py:358-359`: `contract_record` defaults `as_of` to
  `get_settings().today()`. `platform/kernel/config.py:244` defines that clock (`AS_OF` override).
- Record routes and access:
  - `platform/modules/proc_contracts/adapters/http.py:190-221` holds the record routes.
  - `platform/app/access.py:96-99` gives them to `PLANNING`. `:20` defines `PLANNING` as the procurement officer,
    the committee secretariat and the director general.
  - The `evaluation_member` role is in `READ_TENDERS` (`:17`) but not in `PLANNING`, so the committee's own
    members cannot read offers today.
- Data levels in guards:
  - `platform/modules/guards/levels.py:65-78`: the `record_entry` field map marks `bidder`, `amount_excl_vat`,
    `opinion` and `note` confidential, and `recorded_by` personal.
  - `label_field` (`:101`) and `label_fields` (`:109`) look up a field's name only, never its nested contents.
    They fail closed to confidential for an unknown record type or field. A container field must therefore be
    labelled at the level of the most sensitive thing it holds.
  - `known_fields` (`:114`) is exported by `platform/modules/guards/contract.py`.
- The rule catalogue:
  - `data/rassed/rules/rules_draft.yaml:158-168`: `evaluation_target` (internal, 15 days) and
    `dg_authorization_if_late_evaluation` are `inactive_until_afi_note`.
  - `rules_draft.yaml:200` shows the shape of a non-deadline section: `preparation_documents` has
    `kind: recommendation`, `status: to_confirm`, and each item has `citation: {text: decree, article: null}`.
- proc_rules:
  - `platform/modules/proc_rules/service.py:146-162`: `evaluation_target(sent_for_evaluation, as_of,
    evaluation_report=None, cat=None) -> RuleResult`, with details `{"evaluation_days", "over_target"}` and the
    status from the catalogue (inactive).
  - `platform/kernel/results.py:13-24`: `RuleResult` has `rule_id`, `kind`, `status`, `flags`, `source`, `details`
    and others, but **no `article` or `version`**.
  - `service.py:318-340`: `preparation_documents` is the pattern for reading a recommendation section. Lines
    `331-335` give an item "to_confirm unless it is active and both article and version are set".
  - `platform/modules/proc_rules/adapters/yaml_catalogue.py:186` is the `preparation_documents` property, and
    `:263` is `catalogue_problems`, which validates sections and never raises.
- Access tests in `platform/app/tests/test_access.py`:
  - `:83`: every app route must have exactly one `POLICY` row.
  - `:251` holds `LITERAL_MATRIX`, and `:362` asserts `len(LITERAL_MATRIX) == len(POLICY)`.
  - `:25` lists `BUSINESS_ROUTES`, for which super admin gets 403.
  - `:72` `SAMPLE_PARAMS` already holds `lot_id`.
- Architecture checks:
  - `platform/app/tests/test_architecture.py` has `test_every_module_has_the_standard_shape` (each module needs
    `__init__.py`, `contract.py`, `service.py` and `tests/__init__.py`) and `test_import_contracts_kept` (runs
    `lint-imports`).
  - `platform/pyproject.toml:88-107` lists the modules under the independence contract; `:98` has
    `proc_preparation`.
- `platform/modules/proc_preparation/tests/test_bf18_wording.py` is the BF18 precedent: no function named
  launch/publish/award/notify/send/sign/approve, and no text offering an action.
- `platform/modules/proc_contracts/tests/test_bids_confidential_guard.py:7`: a regex keeps the LLM-facing modules
  (`agent`, `proc_assistant`, `insights`, `proc_conversation`, `proc_legal_assistant`, `inference`) from reading
  the older bid store.
- Test helpers:
  - `platform/modules/proc_contracts/tests/record_helpers.py` provides `signed_lot`, `repo_with`, `bid`, `session`
    and `record`.
  - `platform/app/tests/test_api_contract_record.py` shows the API test pattern: `signed_in_client`, and
    `monkeypatch.setattr(service, "repository", lambda: r)`.
- The tender page, `web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx`:
  - It loads `/tenders` to find the lots of `n`.
  - It fetches the record per lot only when `canReadRecord(roles)` (`web/lib/contract-record.ts:162`).
  - Its links are absolute and locale-less through the next-intl `Link`, for example
    `` <Link href={`/rassed/sauver/${n}`}> ``.
  - `web/next.config.ts` sets no `trailingSlash`, so a relative `./evaluation` from `/fr/rassed/ao/11` would
    resolve to `/fr/rassed/ao/evaluation`.
- Web tests:
  - `web/tests/admin.test.tsx` renders components with `renderToStaticMarkup`.
  - `web/tests/i18n.test.ts` checks that fr and ar have the same keys, that no message is empty, and that every
    Arabic value is in Arabic script.

**What does not exist**

- No comparison, ranking, scoring, abnormally-low or anomaly code anywhere in `platform/`.
  - A grep for anormal, abnormal, winner, attributaire, rank and compar found nothing relevant.
  - No stubs raise `NotImplementedError` in proc_contracts, proc_rules, proc_preparation or proc_execution.
- No rule on abnormally low offers in the catalogue, neither under `deadlines` nor as a section.
  - The legal corpus holds only fictitious fixtures (`platform/modules/proc_legal/tests/fixtures/fictif_*.yaml`).
  - No article on "offre anormalement basse" or "évaluation des offres" is in the repository.
  - `platform/modules/proc_legal_assistant/tests/test_service.py:42` asserts that a question about abnormally low
    offers finds nothing.
  - `citation_texts.decree` is `to_confirm`.
- No estimate on a lot.
  - `TenderLot` has none.
  - `PlanItem.estimated_cost_kdt` is a plan-line figure in thousands, linked to lots only through plan matching.
  - So no comparison to the estimate is possible from stored data.
- No technical score, conformity flag, withdrawn status, offer validity or per-criterion data on a bid.
- No sample or simulated offer data in the repository. `proc_execution/sample_contracts.yaml` has contracts and
  payments only.
- No evaluation screen, no `evaluation` message namespace, and no route or policy row for it.

## Approach

A new module, `proc_evaluation`, builds an `EvaluationTable` for one lot, computed entirely in code:

- It reads the lot's current offers and sessions through `proc_contracts.contract.list_entries` and
  `list_tenders`.
- It reads its screening parameters from the rule catalogue through `proc_rules.contract`.
- One read-only route, `GET /lots/{lot_id}/evaluation`, serves the table to the committee.
- One screen renders it in French and Arabic.

A new module, rather than more code in `proc_contracts`, keeps the comparison logic apart from the record. It also
avoids editing `proc_contracts` files that other branches touch.

**The rules this feature guarantees** (each has a named test):

1. **No winner.**
   - Offer rows are in order of receipt (`received_on`, then `entry_id`), never by amount.
   - No model of the module has a field whose name matches
     `rank|best|winner|award|recommend|lowest|cheapest|score|selected|preferred`.
   - The lot's `awardee` and `amount_tnd` are never in the response.
   - No function of the module matches `launch|publish|award|notify|send|sign|approve`.
   - The screen renders rows in the order it receives them, highlights no row, and always shows the notice that
     the decision belongs to the committee.
   - Tests: `test_bf18.py`, and `evaluation-table.test.tsx` for the screen.
2. **No model, no egress.**
   - `proc_evaluation` imports no `inference`, `agent`, `retrieval`, `grounding` or `proc_assistant` module.
   - It writes nothing: no table, no audit, no event, and no log of field values.
   - The LLM-facing modules may not read `evaluation_table` or `EvaluationTable`.
   - Tests: `test_bf18.py::test_no_model_reachable` and the extended `test_bids_confidential_guard.py`.
3. **Facts from code, in `Decimal`.**
   - Every number is computed with `Decimal`, never `float`, and ratios are compared exactly.
   - Percentages are expressed in percent (× 100) and quantized to 0.1 with `ROUND_HALF_UP`.
   - Test: `test_build_table.py`.
4. **Every flag says what it rests on.**
   - Each flag carries its `kind` (legal / contractual / internal / recommendation), its `rule_id` when it comes
     from the catalogue, and the rule's `status`.
   - It carries `article` and `version` only when the catalogue gives them and the rule is active with both set.
     Otherwise both are None and its `flags` hold `to_confirm` or `inactive`.
   - A flag built on a `RuleResult` has no article or version, since `RuleResult` carries none.
   - No flag is presented as legal.
   - Test: `test_build_table.py::test_flag_citations`.
5. **Thin data is not screened.**
   - The two statistical screens run only when there are at least `min_offers` current offers (3 in the
     catalogue).
   - Below that, the table carries `screening_not_run` and no screen flag.
   - If any entry is labelled `simulé`, the table is `simulated: true` and `label: "simulé"`.
   - Test: `test_build_table.py`.
6. **Only current entries count, against the current lot.**
   - A superseded entry is excluded and its correction is used.
   - `bid_after_opening` is recomputed from the lot's current `opening`. The flag stored on the entry at write
     time is ignored.
   - Tests: `test_build_table.py::test_corrected_offer_uses_the_correction` and `::test_bid_after_opening_uses_current_opening`.
7. **Committee-only read, labelled by its most sensitive content.**
   - The route is open to `procurement_officer`, `committee_secretariat`, `director_general` and
     `evaluation_member`. Every other role, and super admin, is refused.
   - Every field that holds a confidential value, directly or nested, is labelled confidential in guards.
   - Tests: the `test_access.py` literal matrix, `test_api_evaluation.py` and `test_levels.py`.

**The table** (`proc_evaluation/models.py`, every model `extra="forbid"`):

- `ScreeningParams`: the module's own copy of the screening parameters. Fields: `rule_id`, `low_ratio: Decimal`,
  `high_ratio: Decimal`, `min_offers: int`, `kind`, `status`, `article: str | None`, `version: str | None`,
  `flags: list[str]`. The service maps the proc_rules model onto it, so the pure core does not wait for proc_rules.
- `EvaluationFlag`:
  - `code`;
  - `kind: Literal["legal","contractual","internal","recommendation"]`;
  - `rule_id: str | None`;
  - `status: Literal["active","to_confirm","inactive"] | None`, None for a data check that rests on no rule;
  - `article: str | None` and `version: str | None`;
  - `flags: list[str]`.
- `OfferRow`:
  - `position`: 1-based order of receipt;
  - `entry_id`, `bidder`, `received_on`;
  - `amount_excl_vat`: `Decimal`, 3 places;
  - `deviation_from_others_pct: Decimal | None`: signed, in percent, against the median of the other current
    offers; None when the lot has one offer;
  - `label`, `flags: list[EvaluationFlag]`.
- `SessionRow`: `entry_id`, `body`, `number`, `held_on`, `opinion`, `label`. Ordered by `held_on`, then `entry_id`.
- `OfferStatistics`:
  - `count`, `minimum`, `maximum`, `median`;
  - `spread_pct = (maximum - minimum) / median × 100`, quantized to 0.1 half-up. For example, offers of
    90 000 and 110 000 with a median of 100 000 give `20.0`.
  - The whole object is None when there is no offer.
- `EvaluationTable`:
  - `lot_id`, `n`, `lot_label`, `as_of`, `opening`, `j120`;
  - `days_to_j120`: signed, None when `j120` is None;
  - `evaluation_days`;
  - `offers`, `sessions`, `statistics`, and `flags` (table level);
  - `simulated`, `label: Literal["recorded","simulé"]`, `level: Literal["confidential"] = "confidential"`.

**The flags** (codes are stable identifiers; the screen translates them):

| Code | Level | Condition (strict inequalities) | Kind / rule |
| --- | --- | --- | --- |
| `abnormally_low_screen` | row | `count >= min_offers` and `amount < low_ratio × median(others)` | recommendation, `evaluation_screening`, to_confirm |
| `far_above_screen` | row | `count >= min_offers` and `amount > high_ratio × median(others)` | recommendation, `evaluation_screening`, to_confirm |
| `identical_amount` | row | another current offer from a different (normalized) bidder has exactly the same amount | recommendation, no rule |
| `duplicate_bidder` | row | another current offer on the lot has the same normalized bidder (casefold, trimmed, inner spaces collapsed); it takes precedence over `identical_amount` for that pair | recommendation, no rule |
| `bid_after_opening` | row | `lot.opening is not None and received_on > lot.opening.date()`, recomputed from the current lot (same rule as `contract_record.py:276`) | recommendation, no rule |
| `no_offers` / `single_offer` | table | 0 or 1 current offer | recommendation, no rule |
| `screening_not_run` | table | `1 < count < min_offers` | recommendation, `evaluation_screening` |
| `evaluation_over_target` | table | `rules.evaluation_target(...)` says `over_target` (needs `sent_for_evaluation`) | internal, `evaluation_target`, inactive; `rule_id`, `kind`, `status`, `flags` taken from the `RuleResult`, `article` and `version` None |
| `simulated_entries` | table | any current offer or session labelled `simulé` | recommendation, no rule |

**The catalogue section.** The catalogue gets one new section, `evaluation_screening`:

- `kind: recommendation`, `status: to_confirm`, `citation: {text: decree, article: null}`;
- `low_ratio: "0.80"`, `high_ratio: "1.20"`, `min_offers: 3`;
- a `source` line saying these are placeholder screening ratios to be confirmed by AFI, not a legal threshold.

The legal notion of an abnormally low offer exists in public procurement law, but neither the article nor any
threshold is in the repository. So the flag is a screening aid labelled to_confirm, and it never cites an article
until a person fills and confirms one. The screen words it as "à examiner", never "anormalement basse" as a
finding.

**Rejected:**

- Ranking by price with a "no decision" disclaimer: under lowest-price award, a list sorted with the lowest
  first is a recommendation in all but name.
- Comparing to the estimate: no estimate is stored.
- Asking a model to summarize the offers: the data is confidential, and a model adds nothing that code cannot
  compute.

## Work units

### U1: catalogue section and accessor for evaluation screening

- **Module:** `platform/modules/proc_rules`
- **Depends on:** none
- **Files:** `data/rassed/rules/rules_draft.yaml`, `platform/modules/proc_rules/models.py`,
  `platform/modules/proc_rules/service.py`, `platform/modules/proc_rules/contract.py`,
  `platform/modules/proc_rules/adapters/yaml_catalogue.py`,
  `platform/modules/proc_rules/tests/test_evaluation_screening.py` (new).
  - Six files: five are one-block edits and one is a new test. The unit is kept whole because the accessor, its
    validation and its catalogue entry are one change.
- **Change:**
  - `rules_draft.yaml`: add the top-level section `evaluation_screening` after `preparation_documents`.
    - Its keys: `id: evaluation_screening`, `kind: recommendation`, `status: to_confirm`, `citation: {text: decree,
      article: null}`, `low_ratio: "0.80"`, `high_ratio: "1.20"`, `min_offers: 3`.
    - Its `source:` says the ratios are placeholders for AFI to confirm, not a legal threshold.
    - Do not touch any other rule.
  - `yaml_catalogue.py`:
    - Add a `Catalogue.evaluation_screening` property that returns the section dict or `{}` (copy the
      `preparation_documents` property at `:186`).
    - Add `screening_problems(section)`. It reports ratios that do not parse as `Decimal`, a `low_ratio` outside
      `(0, 1)`, a `high_ratio` not `> 1`, a `min_offers` that is not an int `>= 3`, a kind outside the valid
      kinds, and a `legal` kind without an article.
    - Call it from `catalogue_problems` (`:263`) the way `document_problems` is called.
    - Do not add the section to `_entries()`: it is not a deadline.
  - `models.py`: add `EvaluationScreening(BaseModel)` with `rule_id: str`, `low_ratio: Decimal`,
    `high_ratio: Decimal`, `min_offers: int`, `kind: RuleKind`, `status: RuleStatus`, `article: str | None`,
    `version: str | None`, `flags: list[str]`.
  - `service.py`: add `evaluation_screening(cat: Catalogue | None = None) -> EvaluationScreening`.
    - Parse ratios with `Decimal(str(value))`.
    - Get the status from `normalize_status`.
    - Read `article` and `version` as `preparation_documents` does (`service.py:331-335`). Return them only when
      the status is `active` and both are set. Otherwise return None with `flags=["to_confirm"]`, plus
      `"inactive"` when the rule is inactive.
    - Raise `ValueError` when the section is missing or invalid (`screening_problems` non-empty): the consumer
      must not run on invented defaults.
  - `contract.py`: export `EvaluationScreening` and `evaluation_screening`, in the imports and in `__all__`.
    #76 just added `rules_for_trigger` to the same import and `__all__`; keep it.
- **Tests:** `test_evaluation_screening.py`. All are pure; they use the shipped catalogue and small in-memory
  `Catalogue` objects built the way `tests/test_preparation_documents.py` builds them.
  - `test_shipped_section_is_to_confirm_recommendation`: kind recommendation, status to_confirm, article None,
    flags `["to_confirm"]`, ratios `Decimal("0.80")` and `Decimal("1.20")`, min_offers 3.
  - `test_ratios_are_decimal_not_float`.
  - `test_active_with_article_and_version_is_cited`.
  - `test_active_without_version_stays_to_confirm`.
  - `test_missing_section_raises`.
  - `test_screening_problems`: low_ratio `1`, `0` and `"x"`; high_ratio `1`; min_offers `2` and `"3"`; a legal
    kind without an article.
  - `test_shipped_catalogue_has_no_problems`: `catalogue_problems(get_catalogue()) == []`.
- **Done when:** `cd platform && pytest modules/proc_rules -rs` is green.

### U2: proc_evaluation core (models and the pure table builder)

- **Module:** `platform/modules/proc_evaluation` (new)
- **Depends on:** none. It uses its own `ScreeningParams` and `kernel.results.RuleResult`, not U1's model.
- **Files:**
  - Two empty package markers: `platform/modules/proc_evaluation/__init__.py` and `tests/__init__.py`.
  - Five substantive files: `models.py`, `service.py`, `contract.py`, `tests/helpers.py`,
    `tests/test_build_table.py`.
  - All are new. `service.py` and `contract.py` must exist from the first gate, because
    `test_every_module_has_the_standard_shape` checks for them.
- **Change:**
  - `models.py`: the models of the Approach, exactly those fields. `Decimal` fields serialize as strings.
  - `service.py`: `build_table(lot: TenderLot, entries: list[RecordedEntry], screening: ScreeningParams, target:
    RuleResult | None, as_of: date) -> EvaluationTable`, pure, with its private helpers (median,
    bidder normalization). It works in this order:
    1. Keep the entries with `superseded_by is None` and `entry.kind` in `{"bid", "committee_session"}`.
    2. Order the offers by `(entry.on, id)` and number them.
    3. For each offer, compute the median of the other current offers. With an even count, use the mean of the
       two middle values, in exact `Decimal`.
    4. Compute the deviation `(amount - median_others) / median_others × 100`, quantized to `Decimal("0.1")`
       `ROUND_HALF_UP`.
    5. Compute the statistics over all current offers, `spread_pct` in percent as defined above.
    6. Compute the flags of the table above, with strict comparisons. `bid_after_opening` comes from
       `lot.opening`; never read `RecordedEntry.flags`.
    7. Compute `days_to_j120 = (lot.j120 - as_of).days`, using `.date()` when the field is a datetime.
    - Screen flags copy `rule_id`, `kind`, `status`, `article`, `version` and `flags` from `screening`.
    - `evaluation_over_target` copies `rule_id`, `kind`, `status` and `flags` from `target` and sets `article`
      and `version` to None.
    - Never read `lot.awardee` or `lot.amount_tnd`.
  - `contract.py`: re-export the models and `build_table`. No `SCHEMA` and no migrations directory, since the
    module has no table.
  - `tests/helpers.py`: builders for a `TenderLot` (a fictitious lot with an opening date and `j120`) and for a
    `RecordedEntry` around a `BidReceived` or `CommitteeSessionEntry`.
    - Import those models from `modules.proc_contracts.contract`. Do not import `proc_contracts/tests/*`:
      import-linter forbids it.
    - Fictitious bidders only ("Soumissionnaire A", "B", "C"), with round amounts.
- **Tests** (`test_build_table.py`):
  - `test_rows_follow_receipt_order_not_amount`: amounts given descending and ascending yield the same order.
  - `test_abnormally_low_boundary`: with a median of the others at `100000.000` and low_ratio 0.80,
    `80000.000` is unflagged and `79999.999` is flagged.
  - `test_far_above_boundary`: `120000.000` is unflagged and `120000.001` is flagged.
  - `test_screen_needs_min_offers`:
    - With 2 offers: `screening_not_run`, no screen flag even for a large gap, deviations present.
    - With 3 offers: the screen runs.
  - `test_no_offers`: `no_offers`, statistics None.
  - `test_single_offer`: `single_offer`, deviation None.
  - `test_even_median_is_exact`.
  - `test_deviation_rounding_half_up`: a value ending in .x5 rounds up.
  - `test_spread_pct_is_percent`: 90 000 / 100 000 / 110 000 gives `Decimal("20.0")`, not `0.2`.
  - `test_identical_amount_two_bidders`.
  - `test_duplicate_bidder_normalized`: differences of case, outer spaces and inner spaces. The pair gets
    `duplicate_bidder`, not `identical_amount`.
  - `test_bid_after_opening_uses_current_opening`:
    - An entry whose stored flags hold `bid_after_opening`, on a lot whose current opening is after it: no flag.
    - An entry with no stored flag, on a lot whose current opening is before it: flagged.
    - Received on the opening day: not flagged.
  - `test_corrected_offer_uses_the_correction`.
  - `test_sessions_listed_in_date_order`.
  - `test_simulated_entry_labels_table`.
  - `test_flag_citations`:
    - A to_confirm screening gives article None and `to_confirm` in flags.
    - An active screening with article and version is cited.
    - `evaluation_over_target`, built from a real `RuleResult`, is `internal` and `inactive`, with article and
      version None.
  - `test_days_to_j120_signed`: before, on and after J120 give positive, 0 and negative.
  - `test_no_float_in_output`: walk the dumped model and find no `float`.
- **Done when:** `cd platform && pytest modules/proc_evaluation app/tests/test_architecture.py -rs` is green.

### U3: proc_evaluation service and its guarantees

- **Module:** `platform/modules/proc_evaluation`
- **Depends on:** U1 (`rules.evaluation_screening`, `EvaluationScreening`) and U2 (`build_table`, models,
  `service.py`, `contract.py`).
- **Files:** `platform/modules/proc_evaluation/service.py`, `contract.py`, `README.md` (new),
  `tests/test_service.py` (new), `tests/test_bf18.py` (new), and `platform/pyproject.toml`.
- **Change:**
  - `service.py`: add `class LotUnknown(LookupError)` and `evaluation_table(lot_id: str, as_of: date | None = None)
    -> EvaluationTable`.
    - `as_of = as_of or get_settings().today()`, from `kernel.config`.
    - The lot is the item of `contracts.list_tenders()` whose `id == lot_id`; otherwise raise `LotUnknown`.
    - The entries come from `contracts.list_entries(lot_id)`.
    - The screening comes from `rules.evaluation_screening()`, mapped field by field onto `ScreeningParams`.
    - The target is `rules.evaluation_target(lot.sent_for_evaluation, as_of, lot.evaluation_report)` when
      `sent_for_evaluation` is set, else None.
    - Return `build_table(...)`.
    - Import style: `from modules.proc_contracts import contract as contracts` and
      `from modules.proc_rules import contract as rules`.
    - No logging of field values, no audit, no event, no write.
  - `contract.py`: also export `LotUnknown` and `evaluation_table`.
  - `README.md`, in French: what the module does, the guarantees 1 to 7, the flags table, "aucun modèle n'est
    appelé", and "données d'exemple : aucune ; les offres viennent du dossier du marché".
  - `pyproject.toml`: add `"modules.proc_evaluation"` to the independence contract's `modules` list, next to
    `proc_preparation` (`:98`).
- **Tests:**
  - `test_service.py` monkeypatches `contracts.list_tenders`, `contracts.list_entries` and
    `rules.evaluation_screening` on the imported modules.
    - `test_unknown_lot_raises`.
    - `test_uses_settings_today_when_no_as_of`.
    - `test_screening_problem_propagates`: the ValueError surfaces, and no table is built on defaults.
    - `test_no_target_without_sent_for_evaluation`.
    - `test_screening_mapping_keeps_citation`: the proc_rules model's article, version and flags reach the flags.
  - `test_bf18.py`:
    - `test_no_field_names_a_winner`: every model in `models.py`, checked recursively against the regex of
      guarantee 1.
    - `test_response_never_carries_awardee`: on a lot with `awardee` and `amount_tnd` set, neither value appears
      anywhere in `model_dump_json()`.
    - `test_the_module_exposes_no_action_function`: the callables owned by `contract` and `service`, checked
      against `launch|publish|award|notify|send|sign|approve`.
    - `test_no_model_reachable`: a static scan of the module's non-test `.py` files finds no import of
      `modules.inference`, `modules.agent`, `modules.retrieval`, `modules.grounding` or `modules.proc_assistant`,
      and no `logging` or `print` of row fields.
- **Done when:** `cd platform && pytest modules/proc_evaluation app/tests/test_architecture.py -rs` and
  `lint-imports` are green.

### U4: data levels and the LLM-facing guard

- **Module:** `platform/modules/guards`, plus one test in `proc_contracts` and one in `proc_evaluation`
- **Depends on:** U2 (the models)
- **Files:** `platform/modules/guards/levels.py`, `platform/modules/proc_evaluation/tests/test_levels.py` (new),
  `platform/modules/proc_contracts/tests/test_bids_confidential_guard.py`.
- **Change:**
  - `levels.py`: add the record types `evaluation_table`, `evaluation_offer`, `evaluation_session`,
    `evaluation_flag` and `evaluation_statistics`, next to `record_entry` (`:65`).
    - **Confidential** (law: offers, amounts, bidder names, commission opinion):
      - `evaluation_offer`: `bidder`, `amount_excl_vat`, `deviation_from_others_pct`;
      - `evaluation_session`: `opinion`;
      - every field of `evaluation_statistics`;
      - `evaluation_table`: the containers `offers`, `sessions` and `statistics`. Labels are looked up by name
        only, so a container takes the level of its most sensitive child.
    - **Internal**: everything else (ids, dates, `position`, `body`, `number`, `label`, `flags`, `code`, `kind`,
      `rule_id`, `status`, `article`, `version`, `simulated`, `level`, `j120`, `days_to_j120`,
      `evaluation_days`, `lot_label`, `n`, `lot_id`, `as_of`, `opening`).
    - Comment each confidential line with "law: ...".
  - `test_levels.py`:
    - For each model, `set(model.model_fields) - known_fields(<record type>) == set()`.
    - The confidential set of each record type is exactly the list above. Follow
      `proc_contracts/tests/test_record_levels.py`.
    - `test_containers_take_the_level_of_their_children`: for every `EvaluationTable` field whose annotation holds
      one of the module's models (directly, or in a list or optional), if that child record type has any
      confidential field, then `label_field("evaluation_table", field) == "confidential"`. This test fails on the
      round-1 draft, where `sessions` was internal.
  - `test_bids_confidential_guard.py`: extend the `READS_BIDS` regex (`:7`) with
    `\bevaluation_table\b|\bEvaluationTable\b|\bproc_evaluation\b`, so no LLM-facing module may read the table.
    Keep the test's name and update its docstring in one line.
- **Tests:** the two test files above. The guard must still pass on the current tree.
- **Done when:** `cd platform && pytest modules/guards modules/proc_evaluation/tests/test_levels.py modules/proc_contracts/tests/test_bids_confidential_guard.py -rs` is green.

### U5: route and access policy

- **Module:** `platform/modules/proc_evaluation` (adapter) and `platform/app`
- **Depends on:** U3 (`evaluation_table`, `LotUnknown`)
- **Files:** `platform/modules/proc_evaluation/adapters/__init__.py` (new, empty),
  `platform/modules/proc_evaluation/adapters/http.py` (new), `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_evaluation.py` (new).
- **Change:**
  - `adapters/http.py`:
    - `router = APIRouter(tags=["evaluation"])`, with `GET /lots/{lot_id}/evaluation`,
      `response_model=EvaluationTable`, and an optional query `as_of: date | None`.
    - 401 when `request.state.user` is None; copy proc_preparation's adapter.
    - `LotUnknown` gives 404.
    - A `ValueError` from the catalogue gives 503, with a French detail ("paramètres de dépistage du catalogue
      invalides").
    - The module docstring says it is read-only and nothing is decided or written (BF18).
    - No body and no other method.
  - `app/api.py`: import the router and add it to the `include_router` loop (the one using
    `dependencies=[Depends(enforce_access)]`). Do not add it to `MODULES`: there is no health route, as with
    proc_preparation.
  - `app/access.py`:
    - Add `EVALUATION_READERS: frozenset[Role] = PLANNING | frozenset({"evaluation_member"})`, with the comment
      "the committee compares offers (confidential); technical and finance do not".
    - Add the row `("GET", "/lots/{lot_id}/evaluation"): EVALUATION_READERS` after the record rows (`:99`).
  - `app/tests/test_access.py`:
    - Add one `LITERAL_MATRIX` row, written as the literal `frozenset({"procurement_officer",
      "committee_secretariat", "director_general", "evaluation_member"})`.
    - Add the route to `BUSINESS_ROUTES`.
    - Other branches edit this file and `access.py` often (#63 just added three `/or/*` rows to both). On a rebase
      conflict, keep both sides' rows; `len(LITERAL_MATRIX) == len(POLICY)` must still hold.
  - `test_api_evaluation.py`:
    - Build the fixture like `test_api_contract_record.py`: `repo_with(signed_lot())`, monkeypatched into
      `modules.proc_contracts.service.repository`.
    - Record the offers with `record_helpers.record`. Importing `modules.proc_contracts.tests.record_helpers` is
      allowed from `app`.
- **Tests** (in `test_api_evaluation.py`):
  - `test_committee_member_reads_the_table`: `evaluation_member` gets 200, rows in receipt order, amounts as
    strings.
  - `test_unknown_lot_404`.
  - `test_technical_and_finance_refused`: 403.
  - `test_no_session_401`.
  - `test_response_has_no_awardee`: on a lot with `awardee` set, the value is absent from the JSON.
  - `test_policy_row`: `POLICY[("GET", "/lots/{lot_id}/evaluation")] == EVALUATION_READERS`.
  - The existing parametrised matrix tests in `test_access.py` then cover every role.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_api_evaluation.py app/tests/test_architecture.py -rs` is green.

### U6: evaluation screen

- **Module:** `web/`
- **Depends on:** U2. It needs the JSON shape of `EvaluationTable` as specified above; this plan fixes the route
  path.
- **Files:**
  - New: `web/lib/evaluation.ts`, `web/components/rassed/evaluation-table.tsx`,
    `web/app/[locale]/(rassed)/rassed/ao/[n]/evaluation/page.tsx`, `web/tests/evaluation-table.test.tsx`.
  - Edited: `web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx`, `web/messages/fr.json`, `web/messages/ar.json`.
  - Seven files: four new and small, three one-block edits. The messages must land with the component that uses
    them, or `i18n.test.ts` and the typecheck break between waves.
- **Change:**
  - `lib/evaluation.ts`:
    - TypeScript types mirroring the models, with amounts and percentages as `string`.
    - `EVALUATION_READERS` (the same four roles) and `canReadEvaluation(roles)`.
    - `FLAG_CODES` (every code in the plan's table), and `flagMessageKey(code)` returning `evaluation.flag.<code>`.
    - `ruleBasisKey(flag)` returning `evaluation.basis.to_confirm`, `.inactive` or `.cited`.
    - `evaluationPath(n)` returning `` `/rassed/ao/${n}/evaluation` ``.
    - No sorting helper.
  - `components/rassed/evaluation-table.tsx`: a presentational component `EvaluationTableView({ table, t })`,
    where `t` is a translator function; no data fetching. It renders, per lot:
    - a heading, J120 and the days left;
    - a `<table>` with a `<caption>`, whose columns are ordre de réception, soumissionnaire, date de dépôt,
      montant HT, écart à la médiane des autres offres and signalements;
    - the rows **in the array order received**, with no sort and no row styled differently by amount;
    - each flag with its label and its basis ("seuil à confirmer", "règle interne inactive");
    - the statistics line, the table flags, and the sessions list;
    - a "simulé" badge when `simulated`;
    - an empty state when there is no offer;
    - always the notice `evaluation.notice`: "Rassed prépare ce tableau. Aucune offre n'est classée ni proposée :
      la décision appartient à la commission."
  - `evaluation/page.tsx`: a server component.
    - Load `/tenders` as `ao/[n]/page.tsx` does and keep the lots of `n`.
    - Fetch `` `/lots/${encodeURIComponent(id)}/evaluation` `` per lot, with a local `optional<T>` that returns
      null on 403 or failure.
    - Render `EvaluationTableView` per lot, with a "back to the tender" link to `` `/rassed/ao/${n}` ``.
    - `dir` follows the locale (Arabic RTL), as on the other Rassed pages.
  - `ao/[n]/page.tsx`: add a next-intl `<Link href={evaluationPath(n)}>`, shown only when
    `canReadEvaluation(roles)`. The path is absolute and locale-less, like `` `/rassed/sauver/${n}` ``, never a
    relative `./evaluation`. Nothing else changes.
  - `messages/fr.json` and `messages/ar.json`: add a new top-level `evaluation` namespace with the same keys in
    both files.
    - The keys: title, notice, column headers, statistics labels, one key per flag code, basis labels, the empty
      state "aucune offre enregistrée", the simulated badge, access refused and the link label.
    - Every Arabic value is in Arabic script.
    - Other branches edit these files often: add the namespace as one block, and keep both sides on a conflict.
- **Tests** (`evaluation-table.test.tsx`, rendering with `renderToStaticMarkup` as `web/tests/admin.test.tsx`
  does, with a translator built from `messages/fr.json`):
  - `canReadEvaluation`: true for the four roles; false for `technical`, `finance` and `super_admin`.
  - `evaluationPath("11")` is `/rassed/ao/11/evaluation`.
  - Every code in `FLAG_CODES` has a message in fr and ar.
  - `ruleBasisKey` handles to_confirm, inactive and cited.
  - `renders_rows_in_received_order`: rows given with amounts descending render in that order, and with amounts
    ascending in that order. Assert on the bidder order in the markup.
  - `renders_flags_and_basis`: a row with `abnormally_low_screen` (to_confirm) shows the flag label and "seuil à
    confirmer".
  - `always_renders_the_committee_notice`: with offers, with no offer, and with a simulated table.
  - `no_row_is_singled_out`: every `<tr>` of the body carries the same class attribute.
  - `renders_simulated_badge`.
  - The existing `web/tests/i18n.test.ts` checks parity and Arabic script.
- **Done when:** `cd web && npx vitest run tests/evaluation-table.test.tsx tests/i18n.test.ts && npm run typecheck` is
  green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency. U1 owns proc_rules and the catalogue; U2 creates the new module's core files. No shared file. |
| 2 | U3, U4, U6 | U3 needs U1 and U2. U4 and U6 need U2's models only. U3 owns `proc_evaluation/service.py`, `contract.py`, `README.md`, `test_service.py`, `test_bf18.py` and `pyproject.toml`. U4 owns `guards/levels.py`, `proc_evaluation/tests/test_levels.py` and the proc_contracts guard test. U6 owns `web/`. No shared file. |
| 3 | U5 | Needs U3's `evaluation_table`; it owns the adapter and the `app/` files. |

## Test strategy

The plan states the behaviour, and the tests in each unit assert it from the outside: inputs are fictitious
offers, and outputs are read from the dumped model, the JSON or the rendered markup. The code is the third point
of truth.

Boundary tests sit on every threshold:

- the two ratios, exactly on the line and 0.001 past it;
- `min_offers`, with 2 and 3 offers;
- the J120 day: before, on and after;
- the opening day for `bid_after_opening`;
- the even-count median;
- the half-up rounding and the percent unit of `spread_pct`.

No test needs AFI's data, since every offer is synthetic. No test needs PostgreSQL: the module has no table, and
the API test uses the in-memory proc_contracts repository. The machine is short of RAM, so run the suites per
module:

- `cd platform && pytest modules/proc_rules -rs`
- `cd platform && pytest modules/proc_evaluation modules/guards modules/proc_contracts/tests/test_bids_confidential_guard.py -rs`
- `cd platform && pytest app/tests/test_access.py app/tests/test_api_evaluation.py app/tests/test_architecture.py -rs`
- `cd platform && lint-imports`
- `cd web && npx vitest run tests/evaluation-table.test.tsx tests/i18n.test.ts && npm run typecheck`

CI runs the whole tree and the image test, and that is the full check. The screen's layout in Arabic at a narrow
width needs a browser look (`/browser-verify`), not a unit test.

## Edge cases

- No offer, one offer, two offers (a deviation but no screen), and exactly `min_offers`.
- A value exactly on `low_ratio × median` or `high_ratio × median`: not flagged.
- All offers identical: every pair gets `identical_amount`, every deviation is 0.0, and no screen flag is raised.
- Two entries for the same bidder spelled with different case or spacing: `duplicate_bidder`.
- A corrected offer: only the correction counts. A correction of a correction leaves only the last one with
  `superseded_by is None`.
- An offer received after the opening: computed from the lot's current opening. A stale stored flag is ignored
  either way.
- An opening recorded or corrected after the offers: the next read reflects it.
- A lot with no opening date or no `j120`: `days_to_j120` is None and nothing crashes.
- `sent_for_evaluation` absent: no evaluation target flag. When present with `evaluation_report`, the rule decides
  `over_target`, and the inactive status is shown.
- A lot whose status is already awarded or signed: the table still never shows `awardee` or `amount_tnd`.
- The catalogue section missing or invalid: the route answers 503, never a table built on invented ratios.
- The JSON store (`RASSED_TENDER_SOURCE=json`): `list_entries` reads (writes are refused there), so the table is
  empty.
- Lot ids with a dot (`11.2`) in the URL: the screen encodes them, and the service matches them exactly.

## Project rules

- **Numbers from code.** `service.py` computes medians, deviations, statistics, thresholds, J120 days and every
  flag in `Decimal`. The ratios come from the catalogue. No model is involved.
- **Humans decide (BF18).**
  - No ranking, no order by amount, no winner field, no recommendation and no action function.
  - The screen always shows the notice that the decision belongs to the committee.
  - The feature is read-only: it records, approves and notifies nothing.
  - Guarded by `test_bf18.py` and `evaluation-table.test.tsx`.
- **Data protection.**
  - Offers, amounts, bidder names and opinions stay inside the platform: no model call, no `inference` import, no
    audit or log of values.
  - Their levels are declared confidential in guards, containers included.
  - The LLM-facing modules are forbidden to read the table.
  - Access is limited to the four committee roles.
- **Citations.**
  - The abnormally-low screen is labelled recommendation, rule `evaluation_screening`, status to_confirm, with no
    article: the legal rule is not in the catalogue and no article is in the corpus.
  - The evaluation target flag is labelled internal and inactive, with no article.
  - Nothing is presented as legal.
- **Simulé.** Entries labelled `simulé` mark the table simulated. Thin data (fewer than `min_offers` offers) is
  not screened, rather than screened and labelled.
- **Module boundaries.** `proc_evaluation` imports only `proc_contracts.contract`, `proc_rules.contract` and
  `kernel`, and it is added to the import-linter independence list.
- **Languages.** Code is in English, screen text in French and Arabic (RTL), and the module README in French.
- **Secrets.** None added. `.env.example` and the root `README.md` are not touched.

## Interaction surface

- **Consumers of what changes.**
  - No platform module consumes `list_entries` or the entry models outside proc_contracts today (grep over
    `platform/` and `web/`). This feature is the first reader, and it reads through the contract only.
  - `rules_draft.yaml` and `catalogue_problems` are read by every proc_rules consumer. The new section is outside
    `_entries()`, so `rules_for_trigger` (#76), deadline lookups, `list_rule_states` and `rule()` are unaffected.
    U1's `test_shipped_catalogue_has_no_problems` guards the validator.
- **Module boundaries.** The new edges are `proc_evaluation -> proc_contracts.contract` and `proc_evaluation ->
  proc_rules.contract`. `lint-imports` must pass; `app/tests/test_architecture.py` also runs it.
- **Schema.** None: no table, no migration, and no `migrations/` directory.
- **Roles.**
  - `procurement_officer`, `committee_secretariat`, `director_general` and `evaluation_member` can read.
  - All other roles get 403, a request with no session gets 401, and super admin gets 403.
  - This widens offer visibility to `evaluation_member`, which the record routes do not include (see Risks).
- **Events and jobs.** None published or consumed. The daily job is unaffected.
- **Screens.** A new page under the tender page and one link on `ao/[n]/page.tsx`, in French and Arabic.
- **Files other branches edit often:**
  - `platform/app/access.py`, `platform/app/tests/test_access.py` (the literal matrix count),
    `platform/app/api.py` and `platform/pyproject.toml`;
  - `platform/modules/guards/levels.py`;
  - `data/rassed/rules/rules_draft.yaml`, and the proc_rules `contract.py`, `service.py` and `models.py`;
  - `web/messages/fr.json`, `web/messages/ar.json` and `web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx`.

  Each edit is an additive block; on a conflict, keep both sides. Main has moved again since the rebase. It
  touches the guards `contract.py` and `service.py`, which this plan does not edit, and none of the files above.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: **screening ratios.**
  - `0.80` and `1.20` with `min_offers: 3` are placeholders, labelled recommendation and to_confirm.
  - AFI, or the team's legal reader, should give the article on abnormally low offers and the ratio they use.
    Until then the flag says "seuil à confirmer".
  - Assumption if unanswered: ship as is.
- Non-blocking: **`evaluation_member` reads offers.**
  - The committee is the audience of the issue, so the route admits `evaluation_member`, while the record routes
    keep `PLANNING`.
  - If the decision-maker prefers the record's role set, drop that role from `EVALUATION_READERS` and from the
    literal matrix row (one line each).
- Non-blocking: **two offer stores.**
  - `proc_contracts` holds offers both in `record_entries`, which has a route and a form, and in the older `bids`
    table, which has no route.
  - This feature reads `record_entries` only, the store #56 delivered.
  - Reconciling or retiring the older store belongs to proc_contracts, not here.
- Non-blocking: **reads are not audited.** The existing record GET routes do not audit reads either. A log of who
  opened a confidential table could be a follow-up.
- Non-blocking: **stale `bid_after_opening` on the record itself.** This plan recomputes the flag for the table.
  The record's stored flag (`contract_record.py:274`) can still go stale on the record screen. That defect
  belongs to proc_contracts and could get its own issue.
- Open blocker issues: none (#56 and #6 are closed).

## Verification

1. Gates:
   - From `platform/`: the per-module suites and `lint-imports` listed under Test strategy.
   - From `web/`: the vitest files and `npm run typecheck`.
   - CI runs the full tree, the web build and the Docker image test.
2. The real path:
   1. Run `docker compose up`.
   2. Sign in as a procurement officer. On a tender page, record three or four fictitious offers on a lot through
      the record form: one far below the others, and two with the same amount.
   3. Sign in as an evaluation member and follow the tender page's evaluation link. The URL is
      `/<locale>/rassed/ao/<n>/evaluation`. Check that:
      - the rows are in the order recorded;
      - the low offer is flagged "à examiner, seuil à confirmer";
      - the identical amounts are flagged;
      - the notice is present;
      - nothing is highlighted as best.
   4. Switch to Arabic and check RTL.
   5. Sign in as `technical`: the link is absent and the route answers 403.
3. Regressions to watch after merge:
   - a `test_access.py` count mismatch after another branch adds routes;
   - a catalogue edit that breaks `screening_problems`;
   - any later change that sorts rows by amount, which `test_rows_follow_receipt_order_not_amount` and
     `renders_rows_in_received_order` catch.

## Out of scope

- Comparison to the administrative estimate. There is no stored estimate, and it would need a confidential
  estimate field on the lot: follow-up.
- Technical evaluation, conformity, per-criterion scoring, and any weighting of offers.
- Writing an evaluation report or minutes. A draft through `proc_drafts` could come later, still without an
  awardee.
- An assistant tool reading the table. It is forbidden by design here and would need its own data-protection
  review.
- Demo seeding of simulated offers on real lots, which the #56 decisions refuse, and reconciling the older `bids`
  store.
- The legal article on abnormally low offers: it needs the decree imported and confirmed (`rassed confirm-rule`).

## Design review

Round 1: Codex `gpt-6.1-sol`, effort `max`, read-only, on plan commit `13961483`. The dispatcher then rebased the
worktree on `938c09a2` (#15 and #76), and every citation was re-checked on that tree.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *Session container underclassified* (raised by both the audit and the red team). `EvaluationTable.sessions`
    was internal while it holds confidential opinions, and `label_field` does not look inside containers.
    - U4 now labels `offers`, `sessions` and `statistics` confidential.
    - A new test, `test_containers_take_the_level_of_their_children`, fails on the old draft.
    - Guarantee 7 states the rule.
  - *Evaluation link loses the tender number* (audit). The link was a relative `./evaluation`, which resolves to
    `/rassed/ao/evaluation` without a trailing slash.
    - U6 now uses an absolute, locale-less `evaluationPath(n)` = `/rassed/ao/${n}/evaluation`, like the page's
      existing `/rassed/sauver/${n}` link.
    - A test asserts the path.
  - *Target citation fields do not exist* (audit). `RuleResult` has no `article` or `version`.
    - `evaluation_over_target` now copies `rule_id`, `kind`, `status` and `flags` and sets `article` and
      `version` to None.
    - `test_flag_citations` builds it from a real `RuleResult`.
  - *Screen acceptance is not tested* (audit). The table is now a presentational component,
    `evaluation-table.tsx`, rendered with `renderToStaticMarkup`. The tests assert:
    - the rows in input order, with amounts both ascending and descending;
    - the flag labels and their basis;
    - the notice in every state;
    - that no row is styled differently.

    The "page exports no sort function" check is gone.
  - *U2 exceeds the work-unit limit* (audit). The module is split:
    - U2 is the pure core, in wave 1 with no dependency. It uses its own `ScreeningParams` and
      `kernel.results.RuleResult`.
    - U3 is the reader service, its guarantees, the README and `pyproject.toml`.
    - The waves are re-derived: W1 U1+U2, W2 U3+U4+U6, W3 U5. That is three waves, as before, with more
      parallelism.
    - U1 (six files: five one-block edits and one new test) and U6 (seven files: four new and small, three
      one-block edits) stay whole for the reasons given in their file lists.
  - *Late-bid flags depend on recording order* (red team). Copying the stored flag inherited the write-time
    snapshot.
    - The table now recomputes `bid_after_opening` from the current `lot.opening`, with the same predicate as
      `contract_record.py:276`, and ignores `RecordedEntry.flags`.
    - `test_bid_after_opening_uses_current_opening` covers both stale directions and the opening day.
    - The record's own stale flag is noted under Risks for proc_contracts.
  - *Spread uses the wrong unit* (red team). `spread_pct` is now `(max - min) / median × 100`, quantized to 0.1.
    `test_spread_pct_is_percent` asserts that 90k/100k/110k gives `20.0`.
- **Citations re-checked after the rebase:**
  - In `proc_contracts/contract.py`, `RecordedEntry` moved to `:315`, `list_entries` to `:408` and `list_bids` to
    `:533`.
  - In `contract_record.py`, `superseded_ids` moved to `:112`, `current_entries` to `:132` and `entry_flags` to
    `:274`.
  - In `proc_rules/service.py`, `preparation_documents` moved to `:318`, with the citation read at `:331-335`.
    `rules_for_trigger` is new in `proc_rules/contract.py` (#76) and must be kept in U1's edit.
  - In `test_access.py`, the lines are now `:72`, `:83`, `:251` and `:362`. #63 added three `/or/*` rows to
    `POLICY`, `LITERAL_MATRIX` and `BUSINESS_ROUTES`.
  - `access.py:96-99` and `guards/levels.py:65`, `:101`, `:109` and `:114` are unchanged in position. The
    `record_entry` map gained `event`, and `contract_record` gained `deadlines`.
- **Raised and rejected:** none. Every finding was correct against the code.
- **Could not be checked:** runtime, browser and CI behaviour. The feature is unbuilt, and neither Codex run had a
  usable virtualenv or `web/node_modules`.
