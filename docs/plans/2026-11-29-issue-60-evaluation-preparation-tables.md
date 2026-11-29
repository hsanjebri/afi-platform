# Rassed: evaluation preparation tables (R2-06)

- **Issue:** #60 (kata `mxxa`)
- **Status:** Draft
- **Kind / product:** features · rassed · wave-3
- **Modules touched:** new `platform/modules/proc_evaluation`; `platform/modules/proc_rules` (one catalogue
  section and its accessor); `platform/modules/guards` (field levels); `platform/app` (router, access policy,
  tests); `web/` (one screen, one lib, messages); `data/rassed/rules/rules_draft.yaml` (the catalogue)
- **Plan item:** R2-06 · phase 2 · wave 3 ("Tableaux comparatifs et signalement d'anomalies, sans jamais désigner
  un attributaire" / "Le comité reçoit un tableau, la décision reste la sienne")
- **Base:** `origin/main` at `6ec6408b`
- **Branch:** `issue-60-evaluation-preparation-tables`
- **Date:** 2026-11-29

## Context

The evaluation committee opens the offers of a lot and must compare them. Today Rassed records the offers
received and the committee sessions in the nine-phase contract record (#56), but nothing puts those offers side
by side, and nothing points out what deserves a second look (an offer far below the others, two offers with the
same amount, a bidder recorded twice, an offer received after the opening).

This issue builds that table, computed by code, with anomaly flags, for the committee only. The table must never
name, rank, order by price or recommend a winner: the committee decides and Rassed prepares. Offers, amounts and
bidder names during evaluation are confidential, so no model is called anywhere in this feature.

AFI provided no offer data. Offers exist only once an officer records them through the existing record form
(`POST /lots/{lot_id}/record/entries`). Tests use synthetic, fictitious offers built in code; no demo data is
seeded on real lots (decision D9 of the #56 plan).

## Current state

Evidence below was read in the worktree of fresh `origin/main`.

- `platform/modules/proc_contracts/contract.py:245`: `BidReceived(_EntryBase)`, `kind="bid"`, fields `bidder: str`
  (free text) and `amount_excl_vat: Money = Field(gt=0)` (`Decimal`, 18 digits, 3 decimals), plus the base
  fields `lot_id`, `on` (date received), `recorded_by`, `confirmed`, `correction`, `corrects`, `note`,
  `label: Literal["recorded", "simulé"]`.
- `platform/modules/proc_contracts/contract.py:251`: `CommitteeSessionEntry`, `kind="committee_session"`,
  `body` in `opening | evaluation | purchasing_commission | markets_commission | board`, `number: str | None`,
  `opinion: favourable | unfavourable | reserved | None`.
- `platform/modules/proc_contracts/contract.py:301`: `RecordedEntry` wraps an entry with `id`, `n`, `lot_label`,
  `phase`, `trigger`, `recorded_at`, `superseded_by` (filled on read) and `flags: list[str]` (computed at write).
- `platform/modules/proc_contracts/contract.py:362`: `list_entries(lot_id=None) -> list[RecordedEntry]`, oldest
  first, corrected entries included, `superseded_by` filled. This is the only public reader of entries.
- `platform/modules/proc_contracts/contract_record.py:97` and `:106`: `superseded_ids` / `current_entries` resolve
  corrections, but they are not exported by `contract.py`, so another module filters `list_entries` on
  `superseded_by is None` itself.
- `platform/modules/proc_contracts/contract_record.py:219`: `entry_flags` sets `bid_after_opening` on a bid dated
  after `lot.opening`; flags never block.
- `platform/modules/proc_contracts/contract.py:119`: `list_tenders(...)` lists every lot; `TenderLot` carries
  `id`, `n`, `lot`, `opening`, `sent_for_evaluation`, `evaluation_report`, `j120`, `evaluation_days`, `status`,
  and also `awardee` (`:59`) and `amount_tnd`, which this feature must not surface.
- `platform/modules/proc_contracts/contract.py:487`: a second, older offer store (`list_bids`, `BidRecord` with an
  opaque `bidder_ref`) has no HTTP route. It is not read here (see Risks).
- `platform/modules/proc_contracts/adapters/http.py:190-221`: the record routes; `platform/app/access.py:96-99`
  gives them to `PLANNING` (`:20`: procurement officer, committee secretariat, director general). The
  `evaluation_member` role is in `READ_TENDERS` (`:17`) but not in `PLANNING`, so the committee's own members
  cannot read offers today.
- `platform/modules/guards/levels.py:65-78`: the `record_entry` field map marks `bidder`, `amount_excl_vat`,
  `opinion`, `note` confidential and `recorded_by` personal; `label_field` (`:101`) fails closed to
  confidential for any unknown record type or field; `known_fields` (`:114`) is exported by
  `platform/modules/guards/contract.py:215`.
- `data/rassed/rules/rules_draft.yaml:158-168`: `evaluation_target` (internal, 15 days) and
  `dg_authorization_if_late_evaluation` are `inactive_until_afi_note`. `rules_draft.yaml:200` shows the shape of
  a non-deadline section (`preparation_documents`: `kind: recommendation`, `status: to_confirm`, each item with
  `citation: {text: decree, article: null}`).
- `platform/modules/proc_rules/service.py:146`: `evaluation_target(sent_for_evaluation, as_of,
  evaluation_report=None, cat=None) -> RuleResult`, details `{"evaluation_days", "over_target"}`, status from the
  catalogue (inactive). `service.py:310-332`: `preparation_documents` is the pattern for reading a recommendation
  section with "to_confirm unless active and article and version are set".
- `platform/modules/proc_rules/adapters/yaml_catalogue.py:186` (`preparation_documents` property) and `:263`
  (`catalogue_problems`, which validates sections and never raises).
- `platform/kernel/config.py:244`: `get_settings().today()` is the clock (`AS_OF` override), used by
  `proc_contracts/service.py:359`.
- `platform/app/tests/test_access.py:82`: every app route must have exactly one `POLICY` row; `:250`
  `LITERAL_MATRIX` and `:358` `assert len(LITERAL_MATRIX) == len(POLICY)`; `:25` `BUSINESS_ROUTES` (super admin
  gets 403); `:71` `SAMPLE_PARAMS` already holds `lot_id`.
- `platform/app/tests/test_architecture.py`: `test_every_module_has_the_standard_shape` (each module needs
  `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`) and `test_import_contracts_kept` (runs
  `lint-imports`); `platform/pyproject.toml:88-107` lists the modules under the independence contract (`:98` has
  `proc_preparation`).
- `platform/modules/proc_preparation/tests/test_bf18_wording.py`: the BF18 precedent (no function named
  launch/publish/award/notify/send/sign/approve; no text offering an action).
- `platform/modules/proc_contracts/tests/test_bids_confidential_guard.py:7`: a regex keeps the LLM-facing modules
  (`agent`, `proc_assistant`, `insights`, `proc_conversation`, `proc_legal_assistant`, `inference`) from reading
  the older bid store.
- `platform/modules/proc_contracts/tests/record_helpers.py:24,33,47,51,79`: `signed_lot`, `repo_with`, `bid`,
  `session`, `record`; `platform/app/tests/test_api_contract_record.py` shows the API test pattern
  (`signed_in_client`, `monkeypatch.setattr(service, "repository", lambda: r)`).
- `web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx:77`: the tender page loads `/tenders` to find the lots of `n`;
  `:94-100` fetches the record per lot only when `canReadRecord(roles)` (`web/lib/contract-record.ts:162`).
  `web/tests/i18n.test.ts` checks fr/ar key parity, no empty message, and Arabic script in every Arabic value.

**What does not exist**

- No comparison, ranking, scoring, abnormally-low or anomaly code anywhere in `platform/` (grep for anormal,
  abnormal, winner, attributaire, rank, compar returned nothing relevant). No stubs raising
  `NotImplementedError` in proc_contracts, proc_rules, proc_preparation or proc_execution.
- No rule on abnormally low offers in the catalogue: not under `deadlines`, not as a section. The legal corpus
  holds only fictitious fixtures (`platform/modules/proc_legal/tests/fixtures/fictif_*.yaml`); no article on
  "offre anormalement basse" or "évaluation des offres" is in the repository, and
  `platform/modules/proc_legal_assistant/tests/test_service.py:42` asserts that a question about abnormally low
  offers finds nothing. `citation_texts.decree` is `to_confirm`.
- No estimate on a lot: `TenderLot` has none; `PlanItem.estimated_cost_kdt` is a plan-line figure in thousands,
  linked to lots only through plan matching. No comparison to the estimate is possible from stored data.
- No technical score, conformity flag, withdrawn status, offer validity or per-criterion data on a bid.
- No sample or simulated offer data in the repository (`proc_execution/sample_contracts.yaml` has contracts and
  payments only).
- No evaluation screen, no `evaluation` message namespace, no route or policy row for it.

## Approach

A new module, `proc_evaluation`, reads the current offers and sessions of one lot through
`proc_contracts.contract.list_entries` and `list_tenders`, reads its screening parameters from the rule catalogue
through `proc_rules.contract`, and returns an `EvaluationTable` computed entirely in code. One read-only route,
`GET /lots/{lot_id}/evaluation`, serves it to the committee, and one screen renders it in French and Arabic.
A new module rather than more code in `proc_contracts` keeps the decision-free comparison logic apart from the
record, and avoids editing `proc_contracts` files that other branches touch.

**The rules this feature guarantees** (each has a named test):

1. **No winner.** Offer rows are in order of receipt (`received_on`, then `entry_id`), never by amount. No model
   of the module has a field whose name matches `rank|best|winner|award|recommend|lowest|cheapest|score|selected|preferred`,
   and the lot's `awardee` and `amount_tnd` are never in the response. No function of the module matches
   `launch|publish|award|notify|send|sign|approve`. (`test_bf18.py`)
2. **No model, no egress.** `proc_evaluation` imports no `inference`, `agent`, `retrieval`, `grounding` or
   `proc_assistant` module, writes nothing (no table, no audit, no event, no log of field values), and the
   LLM-facing modules may not read `evaluation_table` or `EvaluationTable`. (`test_bf18.py::test_no_model_reachable`,
   extended `test_bids_confidential_guard.py`)
3. **Facts from code, in `Decimal`.** Every number is computed with `Decimal`, never `float`; ratios are compared
   exactly; percentages are quantized to 0.1 with `ROUND_HALF_UP`. (`test_screening.py`)
4. **Every flag says what it rests on.** Each flag carries its `kind` (legal / contractual / internal /
   recommendation), its `rule_id` when it comes from the catalogue, the rule's `status`, and `article` and
   `version` only when the rule is active with both set; otherwise its `flags` hold `to_confirm` or `inactive`.
   No flag is presented as legal. (`test_screening.py::test_flag_citations`)
5. **Thin data is not screened.** The two statistical screens run only with at least `min_offers` current offers
   (catalogue, 3); below that the table carries `screening_not_run` and no screen flag. Anything built on an entry
   labelled `simulé` makes the table `simulated: true`, `label: "simulé"`. (`test_screening.py`)
6. **Only current entries count.** A superseded entry is excluded; its correction is used.
   (`test_screening.py::test_corrected_offer_uses_the_correction`)
7. **Committee-only read.** The route is open to `procurement_officer`, `committee_secretariat`,
   `director_general` and `evaluation_member`; every other role, and super admin, is refused.
   (`test_access.py` literal matrix, `test_api_evaluation.py`)

**The table** (`proc_evaluation/models.py`, all `extra="forbid"`):

- `EvaluationFlag`: `code`, `kind: Literal["legal","contractual","internal","recommendation"]`,
  `rule_id: str | None`, `status: Literal["active","to_confirm","inactive"] | None` (None for a data check that
  rests on no rule), `article: str | None`, `version: str | None`, `flags: list[str]`.
- `OfferRow`: `position` (1-based order of receipt), `entry_id`, `bidder`, `received_on`, `amount_excl_vat`
  (`Decimal`, 3 places), `deviation_from_others_pct: Decimal | None` (signed, vs the median of the other current
  offers; None when the lot has one offer), `label`, `flags: list[EvaluationFlag]`.
- `SessionRow`: `entry_id`, `body`, `number`, `held_on`, `opinion`, `label`; ordered by `held_on`, then `entry_id`.
- `OfferStatistics`: `count`, `minimum`, `maximum`, `median`, `spread_pct` (`(max - min) / median`); None when
  there is no offer.
- `EvaluationTable`: `lot_id`, `n`, `lot_label`, `as_of`, `opening`, `j120`, `days_to_j120` (signed, None when
  `j120` is None), `evaluation_days`, `offers`, `sessions`, `statistics`, `flags` (table level), `simulated`,
  `label: Literal["recorded","simulé"]`, `level: Literal["confidential"] = "confidential"`.

**The flags** (codes are stable identifiers; the screen translates them):

| Code | Level | Condition (strict inequalities) | Kind / rule |
| --- | --- | --- | --- |
| `abnormally_low_screen` | row | `count >= min_offers` and `amount < low_ratio × median(others)` | recommendation, `evaluation_screening`, to_confirm |
| `far_above_screen` | row | `count >= min_offers` and `amount > high_ratio × median(others)` | recommendation, `evaluation_screening`, to_confirm |
| `identical_amount` | row | another current offer from a different (normalized) bidder has exactly the same amount | recommendation, no rule |
| `duplicate_bidder` | row | another current offer on the lot has the same normalized bidder (casefold, trimmed, inner spaces collapsed); takes precedence over `identical_amount` for that pair | recommendation, no rule |
| `bid_after_opening` | row | carried from the entry's own `flags` (proc_contracts) | recommendation, no rule |
| `no_offers` / `single_offer` | table | 0 / 1 current offer | recommendation, no rule |
| `screening_not_run` | table | `1 < count < min_offers` | recommendation, `evaluation_screening` |
| `evaluation_over_target` | table | `rules.evaluation_target(...)` says `over_target` (needs `sent_for_evaluation`) | internal, `evaluation_target`, inactive |
| `simulated_entries` | table | any current offer or session labelled `simulé` | recommendation, no rule |

The catalogue gets one new section, `evaluation_screening` (kind `recommendation`, status `to_confirm`,
`citation: {text: decree, article: null}`, `low_ratio: "0.80"`, `high_ratio: "1.20"`, `min_offers: 3`, and a
`source` line saying these are placeholder screening ratios to be confirmed by AFI, not a legal threshold). The
legal notion of an abnormally low offer exists in public procurement law, but neither the article nor any
threshold is in the repository, so the flag is a screening aid labelled to_confirm and never cites an article
until a person fills and confirms one. The screen words it as "à examiner", never "anormalement basse" as a
finding.

Rejected: ranking by price with a "no decision" disclaimer (a sorted list with the lowest first is a
recommendation in all but name under lowest-price award); comparing to the estimate (no stored estimate); asking a
model to summarize the offers (confidential data, and nothing a model adds that code cannot compute).

## Work units

### U1: catalogue section and accessor for evaluation screening

- **Module:** `platform/modules/proc_rules`
- **Depends on:** none
- **Files:** `data/rassed/rules/rules_draft.yaml`, `platform/modules/proc_rules/models.py`,
  `platform/modules/proc_rules/service.py`, `platform/modules/proc_rules/contract.py`,
  `platform/modules/proc_rules/adapters/yaml_catalogue.py`,
  `platform/modules/proc_rules/tests/test_evaluation_screening.py` (new).
- **Change:**
  - Add the top-level section `evaluation_screening` to `rules_draft.yaml` after `preparation_documents`, with
    `id: evaluation_screening`, `kind: recommendation`, `status: to_confirm`, `source:` (placeholder ratios, AFI to
    confirm, not a legal threshold), `citation: {text: decree, article: null}`, `low_ratio: "0.80"`,
    `high_ratio: "1.20"`, `min_offers: 3`. Do not touch any other rule.
  - `yaml_catalogue.py`: a `Catalogue.evaluation_screening` property returning the section dict or `{}`
    (copy the `preparation_documents` property at `:186`), and `screening_problems(section)` reporting: ratios
    not parseable as `Decimal`, `low_ratio` not in `(0, 1)`, `high_ratio` not `> 1`, `min_offers` not an int
    `>= 3`, kind not in the valid kinds, a `legal` kind without an article. Call it from `catalogue_problems`
    (`:263`) the way `document_problems` is called. Do not add the section to `_entries()` (it is not a deadline).
  - `models.py`: `EvaluationScreening(BaseModel)`: `rule_id: str`, `low_ratio: Decimal`, `high_ratio: Decimal`,
    `min_offers: int`, `kind: RuleKind`, `status: RuleStatus`, `article: str | None`, `version: str | None`,
    `flags: list[str]`.
  - `service.py`: `evaluation_screening(cat: Catalogue | None = None) -> EvaluationScreening`. Ratios parsed with
    `Decimal(str(value))`; status via `normalize_status`; `article`/`version` read like
    `preparation_documents` (`service.py:323-327`) and returned only when status is `active` and both are set,
    else None with `flags=["to_confirm"]` (plus `"inactive"` when inactive). Raise `ValueError` when the section is
    missing or invalid (`screening_problems` non-empty): the consumer must not run on invented defaults.
  - `contract.py`: export `EvaluationScreening` and `evaluation_screening` (imports and `__all__`).
- **Tests** (`test_evaluation_screening.py`, all pure, use the shipped catalogue and small in-memory `Catalogue`
  objects built the way `tests/test_preparation_documents.py` builds them):
  `test_shipped_section_is_to_confirm_recommendation` (kind recommendation, status to_confirm, article None,
  flags `["to_confirm"]`, ratios `Decimal("0.80")` / `Decimal("1.20")`, min_offers 3);
  `test_ratios_are_decimal_not_float`; `test_active_with_article_and_version_is_cited`;
  `test_active_without_version_stays_to_confirm`; `test_missing_section_raises`;
  `test_screening_problems` (low_ratio `1`, `0`, `"x"`; high_ratio `1`; min_offers `2` and `"3"`; legal kind
  without article) and `test_shipped_catalogue_has_no_problems` (`catalogue_problems(get_catalogue()) == []`).
- **Done when:** `cd platform && pytest modules/proc_rules -rs` is green.

### U2: proc_evaluation module (models, pure screening, service)

- **Module:** `platform/modules/proc_evaluation` (new)
- **Depends on:** U1 (`rules.evaluation_screening`, `EvaluationScreening`)
- **Files:** `platform/modules/proc_evaluation/__init__.py`, `models.py`, `screening.py`, `service.py`,
  `contract.py`, `README.md`, `tests/__init__.py`, `tests/helpers.py`, `tests/test_screening.py`,
  `tests/test_service.py`, `tests/test_bf18.py` (all new), and `platform/pyproject.toml` (add
  `"modules.proc_evaluation"` to the independence contract's `modules` list next to `proc_preparation`, `:98`).
  Many files, but all new and small; it stays one unit because `test_every_module_has_the_standard_shape`
  needs `contract.py` and `service.py` to exist from the first gate.
- **Change:**
  - `models.py`: the models of the Approach, exactly those fields. `Decimal` fields serialize as strings.
  - `screening.py`: `build_table(lot: TenderLot, entries: list[RecordedEntry], screening: EvaluationScreening,
    target: RuleResult | None, as_of: date) -> EvaluationTable`, pure. Steps: keep entries with
    `superseded_by is None` and `entry.kind` in `{"bid", "committee_session"}`; order offers by
    `(entry.on, id)` and number them; compute per offer the median of the other current offers (even count:
    mean of the two middle values, exact `Decimal`), the deviation `(amount - median_others) / median_others ×
    100` quantized to `Decimal("0.1")` `ROUND_HALF_UP`; statistics over all current offers; the flags of the
    table above, with strict comparisons; `days_to_j120 = (lot.j120 - as_of).days` (use `.date()` if the field
    is a datetime). Screen flags copy `rule_id`, `kind`, `status`, `article`, `version`, `flags` from
    `screening`; `evaluation_over_target` copies them from `target`. Never read `lot.awardee` or
    `lot.amount_tnd`.
  - `service.py`: `class LotUnknown(LookupError)`; `evaluation_table(lot_id: str, as_of: date | None = None) ->
    EvaluationTable`: `as_of = as_of or get_settings().today()` (`kernel.config`); the lot is the
    `contracts.list_tenders()` item whose `id == lot_id`, else `LotUnknown`; entries from
    `contracts.list_entries(lot_id)`; screening from `rules.evaluation_screening()`; target from
    `rules.evaluation_target(lot.sent_for_evaluation, as_of, lot.evaluation_report)` when
    `sent_for_evaluation` is set, else None. Import style: `from modules.proc_contracts import contract as
    contracts`, `from modules.proc_rules import contract as rules`. No logging of field values, no audit, no
    event, no write.
  - `contract.py`: re-export the models, `LotUnknown`, `evaluation_table`, `build_table`; `SCHEMA` is not needed
    (no table, no migrations directory).
  - `README.md` (French): what the module does, the guarantees 1 to 7, the flags table, "aucun modèle n'est
    appelé", "données d'exemple : aucune ; les offres viennent du dossier du marché".
  - `tests/helpers.py`: builders for `TenderLot` (fictitious lot with an opening date and `j120`) and
    `RecordedEntry` around `BidReceived` / `CommitteeSessionEntry` imported from `modules.proc_contracts.contract`
    (do not import `proc_contracts/tests/*`: import-linter forbids it). Fictitious bidders only ("Soumissionnaire
    A", "B", "C"); round amounts.
- **Tests:**
  - `test_screening.py`: `test_rows_follow_receipt_order_not_amount` (amounts given descending and ascending
    yield the same order); `test_abnormally_low_boundary` (others' median `100000.000`, low_ratio 0.80:
    `80000.000` unflagged, `79999.999` flagged); `test_far_above_boundary` (`120000.000` unflagged,
    `120000.001` flagged); `test_screen_needs_min_offers` (2 offers: `screening_not_run`, no screen flag even for
    a large gap, deviations present; 3 offers: screen runs); `test_no_offers` (`no_offers`, statistics None);
    `test_single_offer` (`single_offer`, deviation None); `test_even_median_is_exact`;
    `test_deviation_rounding_half_up` (a value ending in .x5 rounds up); `test_identical_amount_two_bidders`;
    `test_duplicate_bidder_normalized` (case, outer and inner spaces) and that the pair gets `duplicate_bidder`,
    not `identical_amount`; `test_bid_after_opening_carried`; `test_corrected_offer_uses_the_correction`;
    `test_sessions_listed_in_date_order`; `test_simulated_entry_labels_table`; `test_flag_citations`
    (to_confirm screening: article None, `to_confirm` in flags; an active screening with article and version is
    cited; `evaluation_over_target` is `internal` and `inactive`); `test_days_to_j120_signed` (before, on, after
    J120: positive, 0, negative); `test_no_float_in_output` (walk the dumped model: no `float`).
  - `test_service.py`: monkeypatch `contracts.list_tenders` / `contracts.list_entries` and
    `rules.evaluation_screening` on the imported modules; `test_unknown_lot_raises`;
    `test_uses_settings_today_when_no_as_of`; `test_screening_problem_propagates` (ValueError surfaces, no table
    built on defaults); `test_no_target_without_sent_for_evaluation`.
  - `test_bf18.py`: `test_no_field_names_a_winner` (every model in `models.py`, recursively, against the regex
    of guarantee 1); `test_response_never_carries_awardee` (a lot with `awardee` and `amount_tnd` set: neither
    value appears anywhere in `model_dump_json()`); `test_the_module_exposes_no_action_function` (callables owned
    by `contract`, `service`, `screening` against
    `launch|publish|award|notify|send|sign|approve`); `test_no_model_reachable` (static scan of the module's
    non-test `.py` files: no import of `modules.inference`, `modules.agent`, `modules.retrieval`,
    `modules.grounding`, `modules.proc_assistant`, and no `logging`/`print` of row fields).
- **Done when:** `cd platform && pytest modules/proc_evaluation app/tests/test_architecture.py -rs` and
  `lint-imports` are green.

### U3: data levels and the LLM-facing guard

- **Module:** `platform/modules/guards`, plus one test in `proc_contracts` and one in `proc_evaluation`
- **Depends on:** U2 (the models)
- **Files:** `platform/modules/guards/levels.py`, `platform/modules/proc_evaluation/tests/test_levels.py` (new),
  `platform/modules/proc_contracts/tests/test_bids_confidential_guard.py`.
- **Change:**
  - `levels.py`: add record types `evaluation_table`, `evaluation_offer`, `evaluation_session`,
    `evaluation_flag`, `evaluation_statistics` next to `record_entry` (`:65`). Confidential (law: offers,
    amounts, bidder names, commission opinion): `bidder`, `amount_excl_vat`, `deviation_from_others_pct`,
    `opinion`, every `evaluation_statistics` field, and on the table `offers`, `statistics`. Internal: the rest
    (ids, dates, `position`, `body`, `number`, `label`, `flags`, `code`, `kind`, `rule_id`, `status`, `article`,
    `version`, `simulated`, `level`, `j120`, `days_to_j120`, `evaluation_days`, `lot_label`, `n`, `lot_id`,
    `as_of`, `opening`). Comment each confidential line with "law: ...".
  - `test_levels.py`: for each model, `set(model.model_fields) - known_fields(<record type>) == set()`, and the
    confidential set is exactly the list above (follow `proc_contracts/tests/test_record_levels.py`).
  - `test_bids_confidential_guard.py`: extend the `READS_BIDS` regex (`:7`) with
    `\bevaluation_table\b|\bEvaluationTable\b|\bproc_evaluation\b`, so no LLM-facing module may read the table.
    Keep the test's name; update its docstring in one line.
- **Tests:** the two test files above; the guard must still pass on the current tree.
- **Done when:** `cd platform && pytest modules/guards modules/proc_evaluation modules/proc_contracts/tests/test_bids_confidential_guard.py -rs` is green.

### U4: route and access policy

- **Module:** `platform/modules/proc_evaluation` (adapter) and `platform/app`
- **Depends on:** U2
- **Files:** `platform/modules/proc_evaluation/adapters/__init__.py` (new),
  `platform/modules/proc_evaluation/adapters/http.py` (new), `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_evaluation.py` (new).
- **Change:**
  - `adapters/http.py`: `router = APIRouter(tags=["evaluation"])`; `GET /lots/{lot_id}/evaluation`,
    `response_model=EvaluationTable`, optional query `as_of: date | None`; 401 when `request.state.user` is None
    (copy proc_preparation's adapter); `LotUnknown` → 404; `ValueError` from the catalogue → 503 with a
    French detail ("paramètres de dépistage du catalogue invalides"). Module docstring: read-only, nothing
    decided or written (BF18). No body, no other method.
  - `app/api.py`: import the router and add it to the `include_router` loop (the one using
    `dependencies=[Depends(enforce_access)]`). Do not add it to `MODULES` (no health route; same as
    proc_preparation).
  - `app/access.py`: `EVALUATION_READERS: frozenset[Role] = PLANNING | frozenset({"evaluation_member"})` with a
    comment ("the committee compares offers (confidential); technical and finance do not"), and the row
    `("GET", "/lots/{lot_id}/evaluation"): EVALUATION_READERS` after the record rows (`:99`).
  - `app/tests/test_access.py`: one `LITERAL_MATRIX` row written as a literal
    `frozenset({"procurement_officer", "committee_secretariat", "director_general", "evaluation_member"})`, and
    the route in `BUSINESS_ROUTES`. Other branches edit this file and `access.py` often: on a rebase conflict
    keep both sides' rows; `len(LITERAL_MATRIX) == len(POLICY)` must still hold.
  - `test_api_evaluation.py`: fixture like `test_api_contract_record.py` (`repo_with(signed_lot())`
    monkeypatched into `modules.proc_contracts.service.repository`; offers recorded with
    `record_helpers.record`; importing `modules.proc_contracts.tests.record_helpers` is allowed from `app`).
- **Tests:** `test_api_evaluation.py::test_committee_member_reads_the_table` (`evaluation_member` gets 200, rows
  in receipt order, amounts as strings); `test_unknown_lot_404`; `test_technical_and_finance_refused` (403);
  `test_no_session_401`; `test_response_has_no_awardee` (lot with `awardee` set: absent from the JSON);
  `test_policy_row` (`POLICY[("GET", "/lots/{lot_id}/evaluation")] == EVALUATION_READERS`). The existing
  parametrised matrix tests in `test_access.py` then cover every role.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_api_evaluation.py app/tests/test_architecture.py -rs` is green.

### U5: evaluation screen

- **Module:** `web/`
- **Depends on:** U2 (JSON shape of `EvaluationTable` as specified above; the route path is fixed by this plan)
- **Files:** `web/lib/evaluation.ts` (new), `web/tests/evaluation.test.ts` (new),
  `web/app/[locale]/(rassed)/rassed/ao/[n]/evaluation/page.tsx` (new),
  `web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx`, `web/messages/fr.json`, `web/messages/ar.json`.
- **Change:**
  - `lib/evaluation.ts`: TypeScript types mirroring the models (amounts and percentages as `string`);
    `EVALUATION_READERS` (same four roles) and `canReadEvaluation(roles)`; `flagMessageKey(code)` mapping each
    flag code to `evaluation.flag.<code>`; `ruleBasisKey(flag)` returning `evaluation.basis.to_confirm`,
    `.inactive` or `.cited`. No sorting helper: rows are rendered in the order received.
  - `evaluation/page.tsx`: server component. Load `/tenders` as `ao/[n]/page.tsx:77` does, keep the lots of `n`,
    fetch `/lots/{id}/evaluation` per lot with a local `optional<T>` (null on 403 or failure). Per lot: a heading,
    J120 and days left, a plain `<table>` with a `<caption>` (columns: ordre de réception, soumissionnaire, date
    de dépôt, montant HT, écart à la médiane des autres offres, signalements), the statistics line, table flags,
    the sessions list, a "simulé" badge when `simulated`, and always the notice
    `evaluation.notice` ("Rassed prépare ce tableau. Aucune offre n'est classée ni proposée : la décision
    appartient à la commission."). Flags show their basis ("seuil à confirmer", "règle interne inactive"). No
    column sorting, no highlight of any row by amount. `dir` follows the locale (Arabic RTL, as the other
    Rassed pages do).
  - `ao/[n]/page.tsx`: a link to `./evaluation` shown only when `canReadEvaluation(roles)`; nothing else changes.
  - `messages/fr.json`, `messages/ar.json`: a new top-level `evaluation` namespace with the same keys in both
    (title, notice, column headers, statistics labels, one key per flag code, basis labels, empty state "aucune
    offre enregistrée", simulated badge, access refused). Every Arabic value in Arabic script. Other branches
    edit these files often: add the namespace as one block, keep both sides on conflict.
- **Tests:** `evaluation.test.ts`: `canReadEvaluation` (four roles true; `technical`, `finance`, `super_admin`
  false); every flag code of the plan has a message key in fr and ar; `ruleBasisKey` for to_confirm, inactive,
  cited; a rendering-free check that the page module exports no sort of rows (or, if a render test is used,
  rows keep input order with amounts descending). The existing `web/tests/i18n.test.ts` checks parity and Arabic
  script.
- **Done when:** `cd web && npx vitest run tests/evaluation.test.ts tests/i18n.test.ts && npm run typecheck` is
  green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency; proc_rules and the catalogue only |
| 2 | U2 | Needs U1's accessor; new module plus `pyproject.toml` |
| 3 | U3, U4, U5 | All need U2's models only; U3 owns `guards/levels.py` and two test files, U4 owns the adapter and `app/` files, U5 owns `web/`; no shared file |

## Test strategy

The plan states the behaviour, the tests in each unit assert it from the outside (inputs of fictitious offers,
outputs read from the dumped model or the JSON), and the code is the third point. Boundary tests sit on every
threshold: the two ratios (exactly on the line and 0.001 past it), `min_offers` (2 and 3 offers), the J120 day
(before, on, after), the even-count median and the half-up rounding.

No test needs AFI's data: every offer is synthetic. No test needs PostgreSQL (the module has no table; the API
test uses the in-memory proc_contracts repository). The machine is short of RAM, so run module-level suites:

- `cd platform && pytest modules/proc_rules -rs`
- `cd platform && pytest modules/proc_evaluation modules/guards modules/proc_contracts/tests/test_bids_confidential_guard.py -rs`
- `cd platform && pytest app/tests/test_access.py app/tests/test_api_evaluation.py app/tests/test_architecture.py -rs`
- `cd platform && lint-imports`
- `cd web && npx vitest run tests/evaluation.test.ts tests/i18n.test.ts && npm run typecheck`

CI runs the whole tree and the image test; that is the full check. The screen's layout in Arabic at a narrow
width needs a browser look (`/browser-verify`), not a unit test.

## Edge cases

- No offer, one offer, two offers (deviation but no screen), exactly `min_offers`.
- Value exactly on `low_ratio × median` or `high_ratio × median`: not flagged.
- All offers identical: every pair `identical_amount`, deviations 0.0, no screen flag.
- Two entries for the same bidder spelled with different case or spacing: `duplicate_bidder`.
- A corrected offer: only the correction counts; a correction of a correction follows the chain through
  `superseded_by`.
- An offer received after the opening: `bid_after_opening` carried, not recomputed.
- A lot with no opening date or no `j120`: `days_to_j120` None, no crash.
- `sent_for_evaluation` absent: no evaluation target flag. Present with `evaluation_report`: the rule decides
  `over_target` (inactive status shown).
- A lot whose status is already awarded or signed: the table still never shows `awardee` or `amount_tnd`.
- Catalogue section missing or invalid: the route answers 503, never a table built on invented ratios.
- JSON store (`RASSED_TENDER_SOURCE=json`): `list_entries` reads (writes are refused there); empty table.
- Lot ids with a dot (`11.2`) in the URL: encoded by the screen, matched exactly by the service.

## Project rules

- **Numbers from code.** Medians, deviations, statistics, thresholds, J120 days and every flag are computed in
  `Decimal` by `screening.py`; ratios come from the catalogue; no model is involved.
- **Humans decide (BF18).** No ranking, no order by amount, no winner field, no recommendation, no action
  function; the screen always shows the notice that the decision belongs to the committee. The feature is
  read-only: it records, approves, notifies nothing. Guarded by `test_bf18.py`.
- **Data protection.** Offers, amounts, bidder names and opinions stay inside the platform: no model call, no
  `inference` import, no audit or log of values, levels declared confidential in guards, and the LLM-facing
  modules are forbidden to read the table. Access is limited to the four committee roles.
- **Citations.** The abnormally-low screen is labelled recommendation, rule `evaluation_screening`, status
  to_confirm, no article: the legal rule is not in the catalogue and no article is in the corpus. The evaluation
  target flag is labelled internal and inactive. Nothing is presented as legal.
- **Simulé.** Entries labelled `simulé` mark the table simulated; thin data (fewer than `min_offers`) is not
  screened rather than screened and labelled.
- **Module boundaries.** `proc_evaluation` imports only `proc_contracts.contract`, `proc_rules.contract`,
  `kernel`; it is added to the import-linter independence list.
- **Languages.** Code in English; screen text in French and Arabic (RTL); module README in French.
- **Secrets.** None added; `.env.example` and the root `README.md` are not touched.

## Interaction surface

- **Consumers of what changes.** No platform module consumes `list_entries` or the entry models outside
  proc_contracts today (grep over `platform/` and `web/`); this feature is the first reader, through the
  contract only. `rules_draft.yaml` and `catalogue_problems` are read by every proc_rules consumer: the new
  section is outside `_entries()`, so deadline lookups, `list_rule_states` and `rule()` are unaffected; U1's
  `test_shipped_catalogue_has_no_problems` guards the validator.
- **Module boundaries.** New edges: `proc_evaluation -> proc_contracts.contract`, `proc_evaluation ->
  proc_rules.contract`. `lint-imports` (also run by `app/tests/test_architecture.py`) must pass.
- **Schema.** None: no table, no migration, no `migrations/` directory.
- **Roles.** `procurement_officer`, `committee_secretariat`, `director_general`, `evaluation_member` read; all
  others 403, no session 401, super admin 403. This widens offer visibility to `evaluation_member`, which the
  record routes do not have (see Risks).
- **Events and jobs.** None published or consumed; the daily job is unaffected.
- **Screens.** A new page under the tender page and one link on `ao/[n]/page.tsx`, in French and Arabic.
- **Files other branches edit often:** `platform/app/access.py`, `platform/app/tests/test_access.py` (the literal
  matrix count), `platform/app/api.py`, `platform/pyproject.toml`, `platform/modules/guards/levels.py`,
  `data/rassed/rules/rules_draft.yaml`, the proc_rules `contract.py`/`service.py`/`models.py`,
  `web/messages/fr.json`, `web/messages/ar.json`, `web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx`. Each edit
  is an additive block; on conflict keep both sides. `.env.example` and the root `README.md` are not touched.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: **screening ratios.** `0.80` and `1.20` with `min_offers: 3` are placeholders labelled
  recommendation / to_confirm. AFI (or the team's legal reader) should give the article on abnormally low offers
  and the ratio they use; until then the flag says "seuil à confirmer". Assumption if unanswered: ship as is.
- Non-blocking: **`evaluation_member` reads offers.** The committee is the audience of the issue, so the route
  admits `evaluation_member`, while the record routes keep `PLANNING`. If the decision-maker prefers the record's
  role set, drop that role from `EVALUATION_READERS` and the literal matrix row (one line each).
- Non-blocking: **two offer stores.** `proc_contracts` holds offers both in `record_entries` (with a route and a
  form) and in the older `bids` table (no route). This feature reads `record_entries` only, the store #56
  delivered; reconciling or retiring the older store belongs to proc_contracts, not here.
- Non-blocking: **reads are not audited.** The existing record GET routes do not audit reads either; an access
  log of who opened a confidential table could be a follow-up.
- Open blocker issues: none (#56 and #6 are closed).

## Verification

1. Gates, from `platform/`: the module-level suites and `lint-imports` listed under Test strategy; from `web/`:
   the vitest files and `npm run typecheck`. CI runs the full tree, the web build and the Docker image test.
2. Real path: `docker compose up`; sign in as a procurement officer; on a tender page, record three or four
   fictitious offers on a lot through the record form (one far below the others, two with the same amount);
   sign in as an evaluation member; open the tender's evaluation page: rows in the order recorded, the low offer
   flagged "à examiner, seuil à confirmer", the identical amounts flagged, the notice present, nothing
   highlighted as best; switch to Arabic and check RTL; sign in as `technical`: the link is absent and the route
   answers 403.
3. Regressions to watch after merge: `test_access.py` count mismatch after another branch adds routes; a
   catalogue edit that breaks `screening_problems`; any later change that sorts rows by amount (caught by
   `test_rows_follow_receipt_order_not_amount`).

## Out of scope

- Comparison to the administrative estimate (no stored estimate; would need a confidential estimate field on the
  lot): follow-up.
- Technical evaluation, conformity, per-criterion scoring, and any weighting of offers.
- Writing an evaluation report or minutes (a draft through `proc_drafts` could come later, still without an
  awardee).
- An assistant tool reading the table (forbidden by design here; would need its own data-protection review).
- Demo seeding of simulated offers on real lots (refused by the #56 decisions); reconciling the older `bids`
  store.
- The legal article on abnormally low offers: needs the decree imported and confirmed (`rassed confirm-rule`).

## Design review

Filled in after the Codex audit and red team.
