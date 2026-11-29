# Rassed: integrity alerts (split purchases, single bidder, abnormally low offers)

- **Issue:** #90
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_rules`, `platform/modules/proc_contracts`, `platform/app` (access policy), `web/`, `data/rassed/rules/rules_draft.yaml`
- **Plan item:** merged plan, "Could, if time allows" (bonus); no line in `docs/PLAN.md` names it
- **Base:** `origin/main` at `ceb4a21`
- **Branch / worktree:** `issue-90-rassed-integrity-alerts` in `AFI-wt/issue-90-rassed-integrity-alerts`
- **Date:** 2026-11-29

## Context

The issue asks for three rules in `proc_rules` that flag a possible integrity problem: purchases of the same kind
split just under an article 50 threshold, a competitive tender that received a single offer, and an offer abnormally
low against the estimate. Each flag must be an alert that shows its rule, its inputs, its threshold and its label
(legal / internal / recommendation). It is a signal for a person to review, never an accusation and never an
automatic action. Done when: each rule raises an alert on a labelled sample and none on a clean one, with the
threshold and the inputs shown.

The dispatcher asked to reuse the existing alert store, history, acknowledgement and Telegram path rather than build
a parallel one, and to keep the golden rules: thresholds are code and catalogue values, never model output; nothing
leaves AFI; no bidder is ever named; every user-visible label exists in French and Arabic.

What AFI's data actually holds decides how far each rule runs on real data today. The annual plan has one estimate
per line (tenders and consultations); the tracking table has one amount per lot once a contract exists, and nothing
about the offers themselves (number, amounts, bidders). So the split rule runs on real plan lines, the abnormally-low
rule runs on the retained amount against a person-confirmed plan estimate, and the single-offer rule runs only on
the samples until an offers store lands (#68). Each rule reports what it could not evaluate and why, instead of
staying silent.

## Current state

Alert model and store (`proc_contracts`):

- `platform/modules/proc_contracts/contract.py:358-373`: `Alert` is deadline-shaped: `lot_id`, `n`, `lot_label`,
  `milestone`, `due: date`, `days_left: int`, `level: AlertLevel`, `rule_id`, `kind` (the four labels, including
  `"recommendation"`), `rule_status`, `source`, `audience`, `message`, `flags`, `legal_reference`. No field carries
  structured inputs or a threshold.
- `contract.py:342`: `AlertLevel = Literal["reminder", "due", "overdue", "escalation"]`.
- `contract.py:397-418`: `StoredAlert`, "One row per (lot, milestone)", same fields plus `status`,
  `first_raised_at`, `last_seen_at`, `resolved_at`.
- `platform/modules/proc_contracts/adapters/sql.py:80-100`: table `alerts`; `alert_key String(64)` unique,
  `lot_id String(16)`, `milestone String(40)`; every column NOT NULL except `legal_reference` and `resolved_at`.
  Latest migration is `migrations/proc_contracts_0005_plan_links.py` (`revision = "proc_contracts_0005"`, line 11).
- `platform/modules/proc_contracts/service.py:477`: `lot_alerts(lot, as_of, policy)` is the only compute hook;
  `service.py:522` `list_alerts` and `service.py:566` `sync_alerts` both call it per lot.
- `service.py:534`: `_ALERT_FIELDS` is the list of fields copied from `Alert` to `StoredAlert` on sync; a field not
  listed there is dropped.
- `service.py:538`: `alert_key(alert)` is `f"{alert.lot_id}:{alert.milestone}"`.
- `service.py:566-640`: `sync_alerts` resolves every unresolved stored row whose key is not in today's computed set,
  and publishes `proc_contracts.alert_raised` / `alert_resolved` with `s.model_dump(mode="json")`
  (`service.py:626`, `:631`). A second alert source not fed into this computed set would be resolved every morning.
- `service.py:548`: `_resolution_note` writes the French note of a resolved row.
- `service.py:562-563`: `_alert_payload` (id, lot_id, milestone, level) is the acknowledged/resolved payload.
- `service.py:675` `list_stored_alerts`, `service.py:691` `alerts_changed_on`, `service.py:731` publishes
  `proc_contracts.alert_acknowledged`.
- `service.py:442-446`: `WHAT` (milestone labels) and `AUDIENCE` (level to roles).
- `platform/modules/proc_contracts/notify.py:77-81`: `alert_text` builds the Telegram text from structured fields
  only (tender and lot numbers, milestone, level, due date, rule kind and status); it always writes "Échéance".
  `notify.py:143` `notify_alerts` sends for every stored alert with a `raised` / `level_changed` row dated `as_of`,
  one message per audience role.
- `platform/app/worker.py:24-28`, `:89-120`: the 07:00 task `proc_contracts.daily_alerts` runs `sync_alerts`, then
  `notify_alerts`, then the morning briefing.
- HTTP: `platform/modules/proc_contracts/adapters/http.py:97` `GET /alerts`, `:138` `GET /alerts/stored`, `:145`
  `GET /alerts/{alert_id}/history`, `:159` `POST /alerts/{alert_id}/acknowledge`; policy at
  `platform/app/access.py:74-80`.

Data available for the rules:

- `contract.py:93-103`: `PlanItem` has `id` ("tender-3" / "consultation-2"), `n`, `kind` (`tender` |
  `consultation`), `object`, `estimated_cost_kdt`, `duration_days`, `method`, `procedure`, `funding`, `planned`
  (step to `YYYY-MM`). Consultations are stored (`PlanItem.from_clean`, `contract.py:106-111`).
- `contract.py:32-58`: `TenderLot` has `nature` (importer maps it to `ordinary` / `simplified` / `framework`, else the
  raw text: `platform/modules/proc_importers/adapters/tracking_xlsx.py:31`, `:135`), `amount_tnd` (column "amount",
  read at `tracking_xlsx.py:152`), `opening`, `status`, `awardee`. No offer count, no offer amounts, no estimate.
- `platform/modules/proc_contracts/plan_matching.py:40` `purchase_kind(object)` (supervision / study / works /
  supplies_services, from the title); `:52` `normalise`; `:83` `similarity`; `service.py:364` `match_plan(repo)`
  returns `PlanMatch` rows whose `status == "confirmed"` and `decided_by_person` when a person linked a tender to
  a plan line (`contract.py:270-282`).

Rules (`proc_rules`):

- `platform/modules/proc_rules/procedure.py:30`: `article_50_check(category, estimated_ttc, cat) -> RuleResult`
  returns a zone (`below_min`, `simplified_range`, `above_max`, `on_bound_to_confirm` = `ON_BOUND` at `:13`) with
  the effective status of `article_50_thresholds` (shipped `to_confirm`), `details` holding `min`, `max`,
  `bounds_inclusive`, and `article` / `version` only when active. The category must be given explicitly; an unknown
  one raises `ValueError`.
- `data/rassed/rules/rules_draft.yaml:25-40`: `simplified_procedure_thresholds` (id `article_50_thresholds`, kind
  legal, status to_confirm, `bounds_inclusive: to_confirm`, four categories with `min` / `max`,
  `never_decide_from_title_only: true`). Lines 1-3: the header says every value comes from AFI's spec or formulas.
- `platform/modules/proc_rules/adapters/yaml_catalogue.py:31`: `VALID_KINDS = ("legal", "contractual", "internal")`
  (no `recommendation`); `:187` `_entries()` enumerates `deadlines`, `simplified_procedure_thresholds` and
  `committee_routing` only; `:208` `rule(id)` resolves through `_entries`.
- `platform/modules/proc_rules/confirm.py:73`: `_rule_ids(cat)` lists the rules `list_rule_states` reports.
- `kernel/results.py`: `RuleResult(rule_id, value, unit, formula, inputs, source, kind, status, flags, simulated,
  details)`; `RuleKind` includes `"recommendation"`.
- `citations.citation_state` returns the catalogue status unchanged for a non-legal rule (explorer report,
  `platform/modules/proc_rules/citations.py:108`).

Consumers of the alert contract that must not change behaviour:

- `platform/modules/insights/dashboard_context.py:148` and `platform/modules/proc_drafts/synthesis.py:196` call
  `list_alerts`.
- `platform/modules/proc_assistant/tools.py:490-495` `current_alerts` calls `list_alerts` and `list_stored_alerts`;
  its output goes to a model.
- `platform/modules/proc_assistant/morning_briefing.py:227` reads `alerts_changed_on`; the briefing goes to a model
  and to Telegram.
- `platform/modules/insights/projection.py:48-70` projects `alert_raised` / `alert_acknowledged` /
  `alert_resolved` events through an allowlist and breaks them down by `milestone` and `level` (`:84-86`).
- `platform/app/cli.py:62-130`: `alerts`, `alerts --stored`, `ack` print stored and computed alerts.
- Web: `web/app/[locale]/(rassed)/rassed/alerts/page.tsx:40` fetches `/alerts/stored` and renders a deadline row
  (due date, days left, level gauge); `web/lib/alerts.ts:31-52` mirrors `StoredAlert` by hand.

**What does not exist**

- No integrity rule, catalogue entry, alert code or screen anywhere (grep for split, single offer, abnormally low,
  fractionnement, offre unique, anormalement basse in `platform/`, `web/`, `docs/`, `eval/`).
- No `recommendation` entry in the catalogue, and `catalogue_problems` would reject one today (`VALID_KINDS`).
- No alert field for inputs, threshold or family; no alert that is not tied to a lot.
- No offers store on `main`. Open PR #223 (issue #68) adds `bids` with an opaque `bidder_ref` and `list_bids(lot_id)`;
  open PR #231 (issue #56) adds a different bid entry. Neither has an offer count or an estimate, and both add a
  migration numbered `proc_contracts_0008`.
- No decree text in the repository; no article number for split purchases, single offers or abnormally low offers
  is held anywhere. The integrity rules therefore cite no article of their own.
- No `NotImplementedError` stub on this path.

## Approach

**Three pure detectors in `proc_rules`, wired into the existing alert path in `proc_contracts`, shown on a new
sub-page of the alerts screen.**

1. **Catalogue.** A new top-level `integrity:` list in `rules_draft.yaml` holds three entries, each
   `kind: recommendation`, `status: to_confirm`, with a `source` that says plainly that the values are a proposal of
   the Rassed team to be validated by AFI. No entry carries a `citation` (so none is a legal rule and none can be
   "confirmed" as one). Parameters:
   - `integrity_split_purchase`: `uses: article_50_thresholds`, `min_members: 2`,
     `same_nature_min_similarity: 0.4` (the plan-matching proposal floor, `plan_matching.py:30`), and
     `category_by_purchase_kind: {works: works, study: other_studies, supplies_services: other_supplies_and_services,
     supervision: null}` (null means not evaluated).
   - `integrity_single_offer`: `competitive_natures: [ordinary, simplified, framework]`, `max_offers: 1`.
   - `integrity_abnormally_low_offer`: `min_ratio_to_estimate: 0.80` (an offer below 80 % of the estimate).
   The header comment is amended: the `integrity` section is the one place whose values are team recommendations,
   labelled as such. `VALID_KINDS` stays `("legal", "contractual", "internal")`: existing tests
   (`proc_rules/tests/test_catalogue_shape.py:211-214`, `test_citations.py:275-281`, `test_confirm.py:358-362`)
   deliberately treat `recommendation` on a deadline or a cited rule as a misspelling that fails closed, and that
   stays true. Instead the `integrity` section has its own validation: `INTEGRITY_KINDS = ("internal",
   "recommendation")`, no `citation` key allowed (an integrity entry with one is a problem, never a legal rule), and
   every parameter present and numeric where the rule needs a number. `_entries()` and `_rule_ids()` include the
   section so `rule(id)`, `citation_state`, `catalogue_problems` and `rassed rules-status` see the three rules.
   These checks are enforced at run time, not only reported (G10): `_entries()` classifies an integrity entry with
   the same `is_legal_entry` as every other entry (never forced to non-legal), so one spelled `kind: legal` or
   carrying a citation goes down the legal path and can only become active through a recorded confirmation; and
   the detectors evaluate nothing for an entry that fails `integrity_entry_problems(entry)`, reporting every
   subject `rule_invalid`.

2. **Detectors** (`proc_rules/integrity.py`, exported by `proc_rules/contract.py`). Inputs are anonymous by
   construction: every input model has `model_config = ConfigDict(extra="forbid")` and no field for a bidder, an
   awardee, a title or a person.
   - `IntegrityPurchase(id, n, ref_kind: "plan_line" | "lot", category: str | None, nature_key: str,
     estimate_ttc: Decimal | None, planned_month: str | None, category_from_title: bool)`.
   - `OfferCount(lot_id, n, nature: str | None, offers_received: int | None)`.
   - `OfferAmounts(subject_id, n, ref_kind, estimate: Decimal | None, offers: list[Decimal],
     offer_source: "contract_amount" | "bids")`.
   - `IntegrityEvidence` (what an alert shows): `signal` (`split_purchase` | `single_offer` |
     `abnormally_low_offer`), `threshold_name` (`article_50_min` | `article_50_max` | `max_offers` |
     `min_ratio_to_estimate`), `threshold_value: str`, `compared_value: str`, `category: str | None`,
     `members: list[IntegrityMember(ref, ref_kind, n, amount: str | None)]`, `estimate: str | None`,
     `offer_source: str | None`, `threshold_rule_id: str | None` (`"article_50_thresholds"` for split, None
     otherwise), `article: str | None`, `version: str | None` (only when that legal rule is active), `formula: str`
     (French sentence of the comparison). Amounts are decimal strings, never floats.
   - `IntegritySignal(rule_id, kind, status, source, flags, subject_id, n, ref_kind, due_hint: date | None,
     evidence: IntegrityEvidence)`.
   - `NotEvaluated(rule_id, subject_id, reason)` with reasons `rule_inactive`, `category_unknown`,
     `no_estimate`, `offer_count_unknown`, `procedure_unknown`, `not_competitive`, `no_offer_amount`,
     `no_confirmed_estimate`, `estimate_shared`, `lot_unsuccessful`, `no_planned_month`, `rule_invalid`.
   - `IntegrityCheck(rule_id, kind, status, signals: list[IntegritySignal], not_evaluated: list[NotEvaluated])`.
   - `split_purchase_check(purchases, cat=None)`, `single_offer_check(counts, cat=None)`,
     `abnormally_low_offer_check(amounts, cat=None)`, `integrity_parameters(cat=None) -> dict`.

   Rule semantics, each one sentence and each with a test:
   - **Status.** A rule whose effective status is `inactive` evaluates nothing: no signal, every subject reported
     `rule_inactive`. `to_confirm` raises signals carrying the `to_confirm` flag.
   - **Split.** Purchases are grouped by `(category, nature_key)`. For each group and each threshold T of the
     category (max first, then min), the members are the purchases whose estimate is strictly below T; a signal is
     raised when there are at least `min_members` of them and their sum crosses T, where "crosses" is read through
     `article_50_check(category, sum)`: for min, its zone is not `below_min`; for max, its zone is `above_max`. A sum
     on a bound with `bounds_inclusive` unconfirmed (`on_bound_to_confirm`) raises the signal with
     `at_boundary_inclusivity_to_confirm`, because a missed split costs more than one extra review. A purchase
     exactly at T is not a member (it already reaches T). A min signal is dropped when a max signal of the same group
     covers all its members. The signal's status is the stricter of the integrity rule's status and
     `article_50_thresholds`' effective status; `article` / `version` are filled only when the latter is active.
     Purchases with `category` None or `estimate_ttc` None are reported `category_unknown` / `no_estimate`.
   - **Single offer.** A lot raises a signal when its `nature` is in `competitive_natures` and
     `offers_received == max_offers` (1). Zero offers raises nothing (that is an unsuccessful call, already tracked);
     `offers_received` None is `offer_count_unknown`; a nature outside the list is `not_competitive`; None is
     `procedure_unknown`.
   - **Abnormally low.** Each offer with `offer < estimate × min_ratio_to_estimate` (strict, in `Decimal`) raises one
     signal per subject (the lowest offer is the compared value; the count of offers below is an input). An offer
     exactly at the ratio raises nothing. No estimate is `no_confirmed_estimate`; no offers is `no_offer_amount`.
   - **Signal subject.** The split subject is the group's earliest member (lowest planned month, then lowest `n`);
     its `due_hint` is the first day of that member's planned month, else None.

3. **Alert model and store** (`proc_contracts`). `Alert` and `StoredAlert` gain `family: Literal["deadline",
   "integrity"] = "deadline"` and `evidence: IntegrityEvidence | None = None` (imported from the `proc_rules`
   contract). Both go into `_ALERT_FIELDS`. Migration `proc_contracts_0008_integrity_alerts` adds `family
   String(16) NOT NULL server_default 'deadline'` and `evidence JSONB NULL` to `alerts`, and widens `alerts.lot_id`
   to `String(32)` (a plan-line id such as `consultation-123` fits 16, a four-digit one does not). An integrity alert
   uses: `milestone` = `integrity_split_min` | `integrity_split_max` | `integrity_single_offer` |
   `integrity_low_offer`; `rule_id` = the integrity rule id; `kind` / `rule_status` / `source` / `flags` from the
   signal; `lot_id` = the subject id (a lot id or a plan-line id); `n` = the tender or plan-line number;
   `lot_label` = "AO n, lot i" for a lot, "Plan, ligne n" for a plan line; `due` = `due_hint` or `as_of`;
   `days_left` = `(due − as_of).days`; `level = "reminder"`; `audience = ["director_general"]`; `message` = a French
   sentence with no amount, no title and no name.

4. **Integrity run** (`proc_contracts/integrity.py`). `integrity_run(as_of, repo) -> IntegrityRun(alerts:
   list[Alert], coverage: list[IntegrityCoverage])` builds the inputs from what the store holds and calls the three
   checks:
   - split: every `PlanItem` becomes an `IntegrityPurchase` (a line with no estimate is passed with
     `estimate_ttc = None` so the detector reports it `no_estimate`; none disappears from coverage); `estimate_ttc =
     Decimal(str(estimated_cost_kdt)) * 1000` with flag `estimate_basis_to_confirm` (the plan does not say TTC);
     `category` from `category_by_purchase_kind[purchase_kind(object)]` with `category_from_title = True` and flag
     `category_from_title`; `nature_key` = the connected component of `similarity(object_a, object_b) >=
     same_nature_min_similarity` within one category (deterministic: the component's id is its lowest plan-line
     id). The whole loaded plan is one budget year. If the planned months of the loaded plan span more than one
     calendar year, the year of each line's earliest planned month joins the group key, and a line with no planned
     month is reported `no_planned_month` instead of being grouped.
   - single offer: every lot with an `opening` date becomes an `OfferCount` with `offers_received = None`, because
     no offers store exists on `main`. Every such lot is reported `offer_count_unknown`; no runtime signal is raised
     until an offers store exists (follow-up below).
   - abnormally low: for each tender whose plan link is `confirmed` by a person (`match_plan(repo)`), whose lots are
     all `signed` or `approved_waiting_signature` with an `amount_tnd`, and whose plan line is linked to no other
     tender: one `OfferAmounts(subject = the tender's first lot id, estimate = plan estimate in TND, offers = [sum of
     the lots' amounts], offer_source = "contract_amount")`, flag `amount_basis_to_confirm`. Otherwise the reason is
     recorded (`no_confirmed_estimate`, `no_offer_amount`, `lot_unsuccessful`, `estimate_shared`).
   - `IntegrityCoverage(rule_id, kind, status, evaluated: int, signals: int, not_evaluated: dict[str, int])`: counts
     only, never a subject list.

5. **Wiring.** `sync_alerts` adds `integrity_run(...).alerts` to the computed set, so integrity rows are inserted,
   updated, resolved and seen again exactly like deadline rows, with their history and acknowledgement.
   `_resolution_note` gains an integrity branch ("Signal d'intégrité plus constaté : clos."). `AlertSyncReport` gains
   `integrity_active: int = 0` and `integrity_error: str | None = None`.
   One addition the deadline path never needed: an integrity row whose level stays `reminder` can still change in
   substance (a member joins a split group, the compared value moves, article 50 becomes cited). The sync compares
   the stored `evidence` with the new one; when they differ it writes a system history row `evidence_changed`
   (16 characters, fits `alert_history.action`), puts an `acknowledged` row back to `new`, and `notify_alerts`
   treats `evidence_changed` as a trigger like `raised` (G7).
6. **Read-time citation check.** `_current_view` (`service.py:649`) re-reads, for an integrity row whose evidence
   names a `threshold_rule_id`, `rules.effective_status(threshold_rule_id)`; when it is not `active` (or the lookup
   raises), the returned view drops `evidence.article` / `evidence.version`, sets `rule_status = "to_confirm"` and
   adds the `to_confirm` flag, exactly as it already does for `legal_reference` (G8).

Guarantees, each stated as a rule with the test that breaks if it is violated:

- **G1, isolation from deadlines.** An exception in `integrity_run` never blocks the deadline sync: the deadline
  rows are synced as before, the stored integrity rows are left exactly as they were (neither updated nor
  resolved), and `integrity_error` carries the exception class name only.
  Test: `test_integrity_sync.py::test_integrity_failure_leaves_deadlines_and_integrity_rows_untouched`.
- **G2, no change for existing consumers.** `list_alerts`, `list_stored_alerts` and `alerts_changed_on` return
  deadline alerts only unless the caller passes `family="integrity"`; so the assistant tools, the morning briefing,
  the dashboard, the drafts synthesis, the CLI and `/alerts/stored` see exactly what they saw before.
  Tests: `test_integrity_store.py::test_default_reads_exclude_integrity` (one per function) and
  `test_integrity_sync.py::test_morning_briefing_inputs_unchanged_by_integrity_rows`.
- **G3, no event for integrity rows.** `sync_alerts` and `acknowledge_alert` publish no bus event for a row of
  family `integrity` (raised, level change, seen again, resolved, acknowledged); `published` counts deadline events
  only. So nothing about integrity reaches `insights` or any event consumer.
  Test: `test_integrity_store.py::test_integrity_rows_publish_no_event`.
- **G4, what Telegram may carry.** The integrity Telegram text contains only: the "Signal d'intégrité à examiner"
  title, "AO n" or "Plan, ligne n", the rule name and its label and status, the link to
  `/fr/rassed/alerts/integrite`, and the sentence "Information interne AFI : signal à examiner, pas une accusation ;
  ce message ne décide rien." Never an amount, an estimate, a ratio, a title or a name. It goes to the
  `director_general` role only.
  Test: `test_integrity_notify.py::test_integrity_text_carries_no_amount_title_or_name`.
- **G5, no bidder anywhere.** No integrity input, signal, evidence or alert has a field that can hold a bidder, an
  awardee or a title; adding one is rejected by `extra="forbid"`.
  Test: `test_integrity_rules.py::test_inputs_reject_bidder_and_title_fields`.
- **G6, no model in the path.** No integrity code calls `inference`, an agent or the network; the integrity
  route is read only. Tests: `proc_rules/tests/test_integrity_rules.py::test_integrity_module_imports_no_model`
  (static scan of `proc_rules/integrity.py`) and `proc_contracts/tests/test_integrity_run.py::
  test_integrity_builder_imports_no_model` (the same scan of `proc_contracts/integrity.py`, in the unit that creates
  it), each for `inference`, `agent`, `httpx`, `requests`.
- **G7, a changed signal is reviewed again.** When a stored integrity row's evidence changes, the sync writes one
  `evidence_changed` history row, an acknowledged row returns to `new`, and the director general gets one new
  Telegram message (G4 text, "mis à jour"); unchanged evidence writes nothing. Test:
  `test_integrity_store.py::test_changed_evidence_reopens_and_renotifies`.
- **G8, no stale citation.** A stored integrity row never shows an article or version that is not cited at read
  time. Test: `test_integrity_store.py::test_article_dropped_when_article_50_confirmation_is_void`.
- **G10, an invalid integrity entry never runs.** An `integrity` entry whose kind is not `internal` or
  `recommendation`, that carries a citation, or whose parameters are missing or out of range produces no signal
  (every subject `rule_invalid`), and an entry spelled `kind: legal` with `status: active` never reads `active`
  without a recorded confirmation. Tests: `proc_rules/tests/test_integrity_catalogue.py::
  test_legal_spelled_integrity_entry_never_reads_active` and `proc_rules/tests/test_integrity_rules.py::
  test_invalid_entry_evaluates_nothing`.
- **G9, the two-role restriction holds on every route.** The integrity rows, their evidence and their history
  (including acknowledgement notes) are readable only by `procurement_officer` and `director_general`:
  `GET /alerts/integrity` by policy, and `GET /alerts/{alert_id}/history` by a check in the handler that answers
  404 (not 403, so the row's existence is not confirmed) when the alert is of family `integrity` and the user holds
  neither role. `/alerts/stored` and `/alerts` expose no `family` parameter. Test:
  `app/tests/test_api_integrity.py::test_history_of_integrity_alert_hidden_from_other_roles`.

Exposure: a new read-only route `GET /alerts/integrity` returns `IntegrityView(alerts: list[StoredAlert],
coverage: list[IntegrityCoverage], as_of)` (stored integrity rows, unresolved first, plus the coverage computed now).
Policy: `{"procurement_officer", "director_general"}` (`INTEGRITY_READERS`, defined in the `proc_contracts`
contract so the handler can check it without importing `app`), the roles that may acknowledge; the wider
`READ_TENDERS` set (which includes evaluation members) does not see estimates compared with amounts.
Acknowledgement reuses the existing route (same two roles); history reuses the existing route with the G9 check.

Screen: a sub-page `/[locale]/rassed/alerts/integrite` (it stays under the "Alertes" tab because
`web/components/rassed-tabs.tsx` treats sub-paths as current), linked from the alerts page header. Each signal shows
the rule name, its label (`ruleKind.recommendation`), "à confirmer" when flagged, the threshold and its value, the
compared value, the members (plan line or lot number, amount), the basis flags, the sentence "Signal à examiner, pas
une accusation ; aucune action automatique", and the acknowledge form. A coverage block lists, per rule, how many
subjects were evaluated and why the others were not ("nombre d'offres non fourni", ...). Acknowledging from this
page returns to this page: the form posts a `register` field (`alerts` | `integrity`, any other value read as
`alerts`, so no open redirect), and the action redirects accordingly.

Rejected alternatives, one line each:
- A separate integrity table and notifier: the issue and the dispatcher ask to reuse the alert store; a second store
  would duplicate history, acknowledgement and Telegram.
- Returning integrity rows from the existing reads by default: they would reach the assistant and the briefing,
  which go to a model, and the insights breakdowns.
- Waiting for #68 to merge before planning: the detectors and the store do not depend on it; only one input
  provider does, and it is isolated in `proc_contracts/integrity.py`.

## Work units

### U1a: integrity section of the catalogue

- **Module:** `platform/modules/proc_rules`, plus the catalogue
- **Depends on:** none
- **Files:** `data/rassed/rules/rules_draft.yaml`, `platform/modules/proc_rules/adapters/yaml_catalogue.py`,
  `platform/modules/proc_rules/confirm.py`, `platform/modules/proc_rules/tests/test_integrity_catalogue.py` (new).
- **Change:**
  - YAML: add the `integrity:` list as in Approach 1, after `committee_routing`. Amend the header comment (lines 1-3)
    to say the `integrity` section holds team recommendations, labelled `recommendation`, to be validated by AFI.
  - `yaml_catalogue.py`: leave `VALID_KINDS` (`:31`) unchanged. Add `INTEGRITY_KINDS = ("internal",
    "recommendation")`, a property `integrity -> dict[str, dict]` (id to entry), and
    `integrity_entry_problems(entry) -> list[str]`: kind not in `INTEGRITY_KINDS` (message `"<id>: kind = ... is not
    one of internal, recommendation"`), a `citation` key (`"<id>: an integrity rule carries no citation"`), a
    missing or non-numeric parameter (`min_members` ≥ 2, `same_nature_min_similarity` and `min_ratio_to_estimate`
    in (0, 1], `max_offers` ≥ 1). `_entries()` (`:187`) also yields each `integrity` entry, classified with
    `is_legal_entry(entry)` like every other entry (G10). `catalogue_problems` (`:230`) uses
    `integrity_entry_problems` for `integrity` entries instead of the `VALID_KINDS` check.
  - `confirm.py:73` `_rule_ids`: append the integrity ids.
- **Tests** (`test_integrity_catalogue.py`): the shipped catalogue has the three rules, each `kind ==
  "recommendation"`, no `citation`, status `to_confirm`; `catalogue_problems(shipped) == []`;
  `citation_state(id).status == "to_confirm"` for each; `list_rule_states()` lists the three ids; an integrity entry
  with `kind: legal`, with a `citation`, with `min_ratio_to_estimate: 0` or `1.5`, or with `max_offers` missing is
  each reported by `catalogue_problems`; a deadline with `kind: recommendation` is still reported exactly as
  `test_catalogue_shape.py:214` expects (regression guard); `test_legal_spelled_integrity_entry_never_reads_active`
  (G10: an integrity entry with `kind: legal, status: active` and no confirmation has `citation_state(id).status !=
  "active"`, and the same with a `citation` key).
- **Done when:** from `platform/`: `pytest modules/proc_rules app/tests/test_cli_rules.py
  app/evaluation/tests/test_eval_committed_sets.py -rs` and `lint-imports` are green, with
  `test_catalogue_shape.py`, `test_citations.py` and `test_confirm.py` unchanged.

### U1b: integrity detectors in proc_rules

- **Module:** `platform/modules/proc_rules`
- **Depends on:** U1a (reads `cat.integrity`; statuses through `citation_state`)
- **Files:** `platform/modules/proc_rules/integrity.py` (new), `platform/modules/proc_rules/contract.py`,
  `platform/modules/proc_rules/README.md`, `platform/modules/proc_rules/tests/test_integrity_rules.py` (new),
  `platform/modules/proc_rules/tests/fixtures/integrity_flagged.yaml` (new),
  `platform/modules/proc_rules/tests/fixtures/integrity_clean.yaml` (new).
- **Change:**
  - `integrity.py`: the models and the three checks of Approach 2, plus `integrity_parameters(cat)`. Use
    `procedure.article_50_check` for the sum, `procedure._amount` for Decimal validation, `citations.citation_state`
    for statuses. Each check first calls `integrity_entry_problems(entry)` (from U1a) and, on any problem,
    evaluates nothing and reports every subject `rule_invalid` (G10). All formulas and French sentences are code.
    No I/O besides the catalogue.
  - `contract.py`: export `IntegrityPurchase`, `OfferCount`, `OfferAmounts`, `IntegrityMember`,
    `IntegrityEvidence`, `IntegritySignal`, `NotEvaluated`, `IntegrityCheck`, `split_purchase_check`,
    `single_offer_check`, `abnormally_low_offer_check`, `integrity_parameters`.
  - README (French): a "Signaux d'intégrité" section: what each rule compares, its label, that it is a
    recommendation and never an accusation, what degrades when data is missing, and that a split signal moves to a
    new row when its earliest member changes.
  - Fixtures: two YAML files headed "Données d'exemple (simulé), inventées : aucune donnée AFI", with
    `label: simulé` on every row. `integrity_flagged.yaml` holds one split group, one single-offer lot, one
    abnormally-low tender; `integrity_clean.yaml` holds the near misses (sum one unit below a threshold, two offers,
    offer exactly at the ratio). Categories and amounts are invented; the tests override the catalogue thresholds
    with invented round numbers through `tests/helpers.real_catalogue()` so they never depend on the shipped values.
- **Tests** (`test_integrity_rules.py`, each fails before the change):
  - `test_flagged_sample_raises_one_signal_per_rule` and `test_clean_sample_raises_none` (the Done-when, from the
    fixtures), each asserting `evidence.threshold_name`, `threshold_value`, `compared_value` and the members.
  - Split boundaries with an invented `min`: two members whose sum is `min − 1` gives nothing; sum `min + 1` gives
    a signal with `threshold_name == "article_50_min"`; sum exactly `min` with `bounds_inclusive: to_confirm` gives
    a signal flagged `at_boundary_inclusivity_to_confirm`; with `bounds_inclusive.lower: false` confirmed in a test
    catalogue (`invented_corpus` + confirmation), sum exactly `min` gives nothing; a purchase exactly at `min` is not
    a member; one member alone (`min_members` 2) gives nothing; the same for `max`; a group crossing both gives one
    max signal and no min signal when the members are the same.
  - Split grouping: different categories never group; different `nature_key` never group; `category` None gives
    `category_unknown`, `estimate_ttc` None gives `no_estimate`.
  - Split status: with `article_50_thresholds` to_confirm the signal is `to_confirm`, `threshold_rule_id ==
    "article_50_thresholds"` and `article` is None; with it confirmed through the test corpus, `article == "50"` and
    the version is filled.
  - Single offer: 1 offer on `ordinary` gives a signal; 0 and 2 give nothing; None gives `offer_count_unknown`;
    nature `"other"` gives `not_competitive`; nature None gives `procedure_unknown`.
  - Abnormally low with ratio 0.80 and estimate 1000: offer 799.999 gives a signal, 800 gives nothing, 801 gives
    nothing; two offers below give one signal with the lowest as compared value and the count as input; no estimate
    gives `no_confirmed_estimate`; empty offers gives `no_offer_amount`.
  - `test_inactive_rule_evaluates_nothing` (each rule, status `inactive_until_afi_note` in a test catalogue).
  - `test_invalid_entry_evaluates_nothing` (G10: for each rule, kind `legal`, a `citation` key, and an
    out-of-range parameter each give no signal and every subject `rule_invalid`).
  - `test_inputs_reject_bidder_and_title_fields` (G5), `test_integrity_module_imports_no_model` (G6, scans
    `proc_rules/integrity.py` only).
- **Done when:** `pytest modules/proc_rules -rs` and `lint-imports` are green.

### U2a: integrity family in the alert model and store

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U1b (imports `IntegrityEvidence` from the `proc_rules` contract)
- **Files:** `platform/modules/proc_contracts/contract.py`, `platform/modules/proc_contracts/service.py`,
  `platform/modules/proc_contracts/adapters/sql.py`,
  `platform/modules/proc_contracts/migrations/proc_contracts_0008_integrity_alerts.py` (new),
  `platform/modules/proc_contracts/tests/test_integrity_store.py` (new),
  `platform/modules/proc_contracts/tests/test_integrity_store_sql.py` (new).
- **Change:**
  - `contract.py`: `AlertFamily = Literal["deadline", "integrity"]`; `family` and `evidence` on `Alert` and
    `StoredAlert` (defaults keep every existing constructor valid); `AlertAction` gains `"evidence_changed"`;
    `AlertChange.action` gains `"evidence_changed"`; `INTEGRITY_READERS = frozenset({"procurement_officer",
    "director_general"})`; `IntegrityCoverage`, `IntegrityRun`, `IntegrityView` models as in Approach 4 and
    Exposure; `AlertSyncReport.integrity_active`, `.integrity_error`; `list_stored_alerts(..., family: AlertFamily =
    "deadline")`, `alerts_changed_on(as_of, family="deadline")`; `list_alerts` unchanged (it only ever computes
    deadlines). Update the "One row per (lot, milestone)" docstring.
  - `service.py`: add `"family", "evidence"` to `_ALERT_FIELDS` (`:534`); filter by family in
    `list_stored_alerts` (`:675`) and `alerts_changed_on` (`:691`); in `sync_alerts` (`:566`) and
    `acknowledge_alert` skip `bus.publish` for family `integrity` (G3) and count `published` for deadlines only;
    in `sync_alerts`, for a stored integrity row whose new `evidence` differs from the stored one, write a system
    `evidence_changed` history row and set an `acknowledged` row back to `new` (G7); `_resolution_note` (`:548`)
    integrity branch; `_current_view` (`:649`) integrity branch (G8, fail closed on exception); `sync_alerts` takes
    an optional `extra: Sequence[Alert] = ()` merged into the active set and an optional
    `keep_integrity: bool = False` that, when true, excludes every stored integrity row from update and resolution
    (U4a uses it for G1). With both left at their defaults, deadline behaviour is unchanged. Add
    `alert_family(alert_id, repo=None) -> AlertFamily` (raises `AlertNotFound`).
  - `adapters/sql.py:80-100`: columns `family` and `evidence`, `lot_id` String(32); read and write them
    (`evidence` through `IntegrityEvidence.model_validate` / `model_dump(mode="json")`).
  - Migration `proc_contracts_0008_integrity_alerts.py`: `revision = "proc_contracts_0008"`,
    `down_revision = "proc_contracts_0007"`; add the two columns, alter `lot_id` to String(32); downgrade reverses.
    No new table, so `kernel/tests/test_migrations_all.py` is unchanged.
- **Tests:**
  - `test_integrity_store.py` (memory repo): an integrity `Alert` passed through `sync_alerts(extra=[...])` is stored
    with family and evidence; re-sync the next day with it gone resolves it with the integrity note; it comes back as
    `seen_again`; acknowledgement works; `test_default_reads_exclude_integrity` for `list_stored_alerts` and
    `alerts_changed_on`, and `family="integrity"` returns it; `test_integrity_rows_publish_no_event` (G3, with a
    recording bus for raised, resolved, seen again and acknowledged);
    `test_changed_evidence_reopens_and_renotifies` (G7: acknowledge, re-sync with one more member: one
    `evidence_changed` row, status `new`; re-sync with identical evidence writes nothing);
    `test_article_dropped_when_article_50_confirmation_is_void` (G8: a stored row with `article == "50"` reads back
    without article and with `to_confirm` once `effective_status` is not active, and also when it raises);
    `keep_integrity=True` leaves integrity rows byte-identical; a sync with no `extra` writes exactly what it wrote
    before (compare against a deadline-only run).
  - `test_integrity_store_sql.py` (integration marker, `temporary_database` + `migrations.upgrade` as in
    `test_stored_alerts_sql.py`): the round trip keeps `family`, `evidence` (decimal strings intact), a 20-char
    `lot_id` and an `evidence_changed` history row; a row written before the migration (inserted without `family`)
    reads as `deadline`.
- **Done when:** `pytest modules/proc_contracts app/tests/test_api.py app/tests/test_entry_points.py -rs` and
  `lint-imports` are green, with the database reachable.

### U2b: Telegram text for integrity alerts

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U2a (`family`, `evidence_changed`)
- **Files:** `platform/modules/proc_contracts/notify.py`,
  `platform/modules/proc_contracts/tests/test_integrity_notify.py` (new).
- **Change:** `notify.py:25` `TRIGGERS` gains `"evidence_changed"` (no deadline row ever has it). `alert_text`
  (`:77`): when `alert.family == "integrity"`, build the G4 text instead (French map `INTEGRITY_FR` of the four
  milestones; "mis à jour" in the title when the trigger is `evidence_changed`), never reading `evidence` or
  `message`.
- **Tests** (`test_integrity_notify.py`, with `adapters/fake_notifier.py` and the memory repo): G4 (the text holds
  no amount, ratio, estimate, title or name of the fixture; contains "pas une accusation"; sent to
  `director_general` only); one message on `raised`, one more on `evidence_changed`, none on a same-day rerun;
  `alerts_changed_on(as_of, family="integrity")` returns the row with action `evidence_changed` (it reads
  `TRIGGERS` through `service.trigger_row`); a deadline alert's text is byte-identical to before.
- **Done when:** `pytest modules/proc_contracts/tests/test_integrity_notify.py modules/proc_contracts/tests/test_notify.py
  -rs` and `lint-imports` are green.

### U3: build the integrity inputs from the store

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U1b (checks and models), U2a (`Alert.family`, `evidence`, `IntegrityRun`, `IntegrityCoverage`)
- **Files:** `platform/modules/proc_contracts/integrity.py` (new),
  `platform/modules/proc_contracts/tests/test_integrity_run.py` (new).
- **Change:** `integrity_run(as_of: date, repo: Repository) -> IntegrityRun` as in Approach 4, turning each
  `IntegritySignal` into an `Alert` as in Approach 3. Reads only `repo.list_lots()`, `repo.list_plan()`,
  `service.match_plan(repo)` (imported inside the function) and `plan_matching.purchase_kind` / `similarity`.
  Writes nothing. Sorted output (milestone, n, subject id) so two runs give the same list. Every plan line is passed
  to the split check, with or without an estimate.
- **Tests** (memory repo, invented lots and plan lines built with `tests/helpers.lot` and `PlanItem(...)`):
  - three consultations of one kind with similar titles under an invented `min`, summing above it, give one
    `integrity_split_min` alert anchored on the earliest planned line, `lot_label == "Plan, ligne n"`,
    `flags` containing `category_from_title` and `estimate_basis_to_confirm`;
  - dissimilar titles (similarity below the floor) give none;
  - a `supervision` line is counted `category_unknown`; a line with no estimate is counted `no_estimate`;
  - every opened lot is counted `offer_count_unknown` and no single-offer alert is raised;
  - a tender whose plan link is confirmed and whose signed lots sum below 80 % of the plan estimate gives one
    `integrity_low_offer` alert with `offer_source == "contract_amount"`; exactly 80 % gives none; a proposed (not
    confirmed) link gives `no_confirmed_estimate`; a missing lot amount gives `no_offer_amount`; an unsuccessful lot
    gives `lot_unsuccessful`; a plan line linked to two tenders gives `estimate_shared`;
  - `test_alerts_never_carry_object_or_awardee`: no alert field or evidence value equals any lot `object`,
    `awardee` or plan `object` of the fixture;
  - `test_integrity_builder_imports_no_model` (G6 for this file);
  - coverage counts match the reasons above (the sum of evaluated and not evaluated equals the number of subjects
    passed in); two runs return equal lists.
- **Done when:** `pytest modules/proc_contracts/tests/test_integrity_run.py -rs` and `lint-imports` are green.

### U4a: sync wiring and contract function

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U2a, U3
- **Files:** `platform/modules/proc_contracts/service.py`, `platform/modules/proc_contracts/contract.py`,
  `platform/modules/proc_contracts/tests/test_integrity_sync.py` (new).
- **Change:**
  - `service.sync_alerts`: import `integrity` inside the function body (it calls `service.match_plan`), call
    `integrity.integrity_run(as_of, repo)` inside `try`; on success pass its alerts as `extra` and set
    `integrity_active`; on exception set `integrity_error = type(e).__name__`, log it, and call with
    `keep_integrity=True` (G1).
  - `service.integrity_view(as_of, repo=None) -> IntegrityView`: stored integrity rows through `_current_view`
    (unresolved first, then those resolved in the last 30 days) and the coverage from a fresh `integrity_run`.
  - `contract.py`: `integrity_alerts(as_of: date | None = None) -> IntegrityView` and `alert_family(alert_id) ->
    AlertFamily`, docstrings: read only, decides nothing, never sent to a model.
- **Tests** (`test_integrity_sync.py`, memory repo): a full `sync_alerts` on invented data stores deadline and
  integrity rows; `test_integrity_failure_leaves_deadlines_and_integrity_rows_untouched` (G1, monkeypatch
  `integrity_run` to raise on day 2: day-2 deadline changes are applied, the day-1 integrity row is still `new` and
  unchanged, `integrity_error == "RuntimeError"`); `test_morning_briefing_inputs_unchanged_by_integrity_rows` (G2:
  `alerts_changed_on(as_of)` equals the deadline-only result); `integrity_alerts` returns the rows and a coverage
  entry per rule.
- **Done when:** `pytest modules/proc_contracts -rs` and `lint-imports` are green.

### U4b: route and permission checks

- **Module:** `platform/modules/proc_contracts`, `platform/app`
- **Depends on:** U4a
- **Files:** `platform/modules/proc_contracts/adapters/http.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_integrity.py` (new).
- **Change:**
  - `adapters/http.py`: `GET /alerts/integrity` with optional `as_of`, `response_model=IntegrityView`, declared
    before any `/alerts/{alert_id}` GET route. `GET /alerts/{alert_id}/history` (`:145`) gains
    `user: User = Depends(identity.current_user)` and answers 404 when `alert_family(alert_id) == "integrity"` and
    the user holds no role of `INTEGRITY_READERS` (G9). No `family` query parameter on `/alerts/stored`.
  - `app/access.py`: `("GET", "/alerts/integrity"): frozenset({"procurement_officer", "director_general"})`.
  - `app/tests/test_access.py`: add the same entry to `LITERAL_MATRIX`, add the route to `BUSINESS_ROUTES`, and
    change the count line (`:290`) by deriving it from the current file: append `+ 1  # integrity alerts` to the sum
    as it reads in the worktree at that time (it reads `99 + 5 + 1 + 2` today; another merged PR may have moved it).
- **Tests** (`test_api_integrity.py`): `test_response_keys_match_plan` (the JSON keys of `IntegrityView`,
  `IntegrityCoverage`, `StoredAlert` and `IntegrityEvidence` equal the lists in this plan's Approach 2 to 4, which
  `web/lib/integrity.ts` mirrors); `GET /alerts/integrity` as `director_general` returns alerts with evidence
  and coverage; as `evaluation_member` it is 403; anonymous is 401;
  `test_history_of_integrity_alert_hidden_from_other_roles` (G9: `evaluation_member` gets 404 on an integrity
  alert's history and 200 on a deadline alert's history; `director_general` gets 200 on both); `GET /alerts/stored`
  still returns no integrity row and ignores a `family=integrity` query string.
- **Done when:** `pytest app/tests/test_access.py app/tests/test_api_integrity.py app/tests/test_api.py -rs` and
  `lint-imports` are green.

### U5a: web types, helpers and messages

- **Module:** `web/`
- **Depends on:** none. It codes against the JSON shapes this plan fixes (`StoredAlert.family` / `evidence`,
  `IntegrityEvidence`, `IntegrityView`, `IntegrityCoverage`, the `NotEvaluated` reasons, `evidence_changed`), and its
  tests use fixtures of those shapes without calling the API. The back end is held to the same shapes by
  `test_api_integrity.py::test_response_keys_match_plan` in U4b, so a drift fails there rather than in the browser.
- **Files:** `web/lib/integrity.ts` (new), `web/lib/alerts.ts`, `web/messages/fr.json`, `web/messages/ar.json`,
  `web/tests/integrity.test.ts` (new).
- **Change:**
  - `lib/alerts.ts`: add optional `family?: "deadline" | "integrity"` and `evidence?: IntegrityEvidence | null` to
    `StoredAlert` (optional, so the existing typed fixture at `web/tests/alerts.test.ts:29` stays valid and an
    absent field reads as a deadline); add `"evidence_changed"` to `ALERT_ACTIONS` (`:11`).
  - `lib/integrity.ts`: the `IntegrityEvidence`, `IntegrityMember`, `IntegrityCoverage`, `IntegrityView` types; pure
    helpers `signalName(milestone)`, `thresholdLabel(name)`, `reasonLabel(reason)` returning message keys,
    `formatAmount(decimalString, locale)` that never goes through `Number`, and `ackReturnHref(register, view,
    level)` returning `/rassed/alerts/integrite` for `"integrity"` and `registerHref(view, level)` for anything
    else.
  - Messages: a new `integrity` namespace in both files (title, lede, the "pas une accusation" sentence, the four
    signal names, the four threshold names, compared value, members, plan line / lot, every `NotEvaluated` reason,
    every flag shown, coverage labels, the 404/403 text "réservé à la direction générale et aux agents des
    marchés"), `alerts.integrityLink`, and `alerts.action.evidence_changed`. Arabic strings written in Arabic
    script.
- **Tests** (`web/tests/integrity.test.ts`): every signal, threshold name, reason and flag the back end can emit has
  a key in both `fr` and `ar` (lists copied from this plan's Approach); `formatAmount` keeps every digit of a decimal
  string; `ackReturnHref("integrity", ...)` is the integrity page and any other value (including `"//evil"`) is the
  register. The existing `alerts.test.ts:238` loop now also requires `alerts.action.evidence_changed` in both
  languages, and `i18n.test.ts` parity stays green.
- **Done when:** in `web/`: `npm run typecheck` and `npm test` are green.

### U5b: integrity page and acknowledgement flow

- **Module:** `web/`
- **Depends on:** U5a
- **Files:** `web/app/[locale]/(rassed)/rassed/alerts/integrite/page.tsx` (new),
  `web/app/[locale]/(rassed)/rassed/alerts/page.tsx`, `web/app/[locale]/(rassed)/rassed/alerts/actions.ts`,
  `web/app/[locale]/(rassed)/rassed/alerts/acknowledge-form.tsx`, `web/tests/integrity-page.test.tsx` (new).
- **Change:**
  - `integrite/page.tsx`: server page fetching `apiGet<IntegrityView>("/alerts/integrity")`, rendering the rows and
    the coverage block described in Approach "Screen", `ApiUnavailable` handled as the alerts page does, a 403
    rendered with the `integrity` restricted text. Uses `AcknowledgeForm` with `register="integrity"`.
  - `acknowledge-form.tsx`: optional prop `register?: "alerts" | "integrity"` (default `"alerts"`) posted as a
    hidden field.
  - `actions.ts` (`:23`): redirect to `ackReturnHref(form.get("register"), view, level)` plus `done=<id>`; the
    deadline register's redirect is unchanged.
  - `alerts/page.tsx`: one link in the header to the integrity page.
- **Tests** (`integrity-page.test.tsx`): a fixture view with one split and one low-offer signal renders their
  thresholds, compared values and members, the "pas une accusation" sentence and the coverage reasons, in `fr` and
  in `ar` (`dir="rtl"` inherited); no rendered text contains a fixture `object` or `awardee` value; the
  acknowledge form on this page posts `register=integrity`.
- **Done when:** in `web/`: `npm run typecheck`, `npm test`, `npm run build` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1a, U5a | Neither depends on anything; `data/` + `proc_rules` vs `web/`, no shared file |
| 2 | U1b, U5b | U1b needs U1a; U5b needs U5a; `proc_rules` vs `web/`, no shared file |
| 3 | U2a | Needs U1b's `IntegrityEvidence`; owns `proc_contracts` contract, service and sql |
| 4 | U2b, U3 | Both need U2a; `notify.py` + its test vs two new files; no shared file |
| 5 | U4a | Needs U2a and U3; edits `service.py` and `contract.py` after U2a |
| 6 | U4b | Needs U4a's `integrity_alerts` and `alert_family`; `http.py` and `app/` only |

## Test strategy

- The spec (this plan's rule sentences and G1 to G10), the tests and the code are kept independent: every boundary
  test uses invented thresholds injected into a copy of the catalogue, so a change of a shipped value cannot make a
  boundary test pass by accident, and the Done-when tests read two labelled sample files rather than the code's own
  constants.
- Commands: from `platform/`, each unit's `pytest ... -rs` line and `lint-imports`; from `web/`, `npm run typecheck
  && npm test && npm run build`. No unit runs the full suite (machine memory); the dispatching session runs the
  gates.
- The SQL tests need PostgreSQL and use `temporary_database()`; CI forbids skips, so they must run, not skip, where
  the database is up. No test needs AFI's files; none uses the `afi_data` marker.
- Not deterministic-testable: whether the similarity floor groups AFI's real plan lines sensibly. That is checked by
  a person on the screen with AFI's data, outside the repository, and reported by shape only.

## Edge cases

- Empty plan, empty tracking table: no signal, coverage zeros, no error.
- One purchase alone under a threshold: no split signal (`min_members`).
- A sum exactly on `min` or `max` while `bounds_inclusive` is `to_confirm`: signal with the boundary flag; once
  confirmed, the reading of the bound decides.
- A purchase exactly at a threshold: not a member.
- A group that crosses both thresholds: one max signal, no duplicate min signal for the same members.
- Plan estimate missing or zero: `no_estimate` (a zero estimate is treated as missing, never divides).
- A tender with several lots, one unsuccessful: `lot_unsuccessful`, no ratio computed on a partial sum.
- A plan line carried by two tenders (relaunch): `estimate_shared`.
- The same day's sync run twice: no new history, no second Telegram message.
- The integrity rule set to `inactive_until_afi_note` later: its stored rows resolve at the next sync with the
  integrity note, and coverage says `rule_inactive`.
- The earliest member of a split group changes (a new earlier line): the old row resolves and a new row is raised
  on the new anchor. Accepted and documented in the `proc_rules` README.
- A member joins an existing group without changing the anchor: `evidence_changed`, back to `new`, one new message
  (G7).
- The article 50 confirmation is voided between two syncs: the screen stops showing the article at once (G8).
- A rename of a plan line's title: its group may change; the evidence shows the members, a person judges.

## Project rules

- **Numbers from code.** Thresholds come from the catalogue (`article_50_thresholds`, the `integrity` section);
  sums, ratios and comparisons are `Decimal` code in `proc_rules/integrity.py`. No model is called anywhere in the
  path (G6).
- **Humans decide.** An integrity alert decides nothing: no status of a tender changes, nothing is rejected,
  awarded or notified to a bidder; acknowledgement is a person's action through the existing route. The screen and
  the Telegram text say "signal à examiner, pas une accusation".
- **Data protection.** Estimates and amounts stay in the database and on the in-app screen for two roles; they never
  go to Telegram (G4), to the bus (G3), to the assistant or the briefing (G2), or to a model (G6). No bidder or
  awardee is ever an input (G5). No personal data is involved.
- **Citations.** Each integrity rule is labelled `recommendation`; the split signal also shows the article 50
  threshold it compares with, with article and version only once that legal rule is confirmed, and "à confirmer"
  until then. No article is invented for split purchases, single offers or abnormally low offers.
- **Simulé.** The sample files are labelled "simulé"; real-data signals are not simulations and are not labelled
  so; they carry their basis flags instead (`category_from_title`, `estimate_basis_to_confirm`,
  `amount_basis_to_confirm`).
- **Languages.** Every label on the new screen exists in `fr` and `ar` (U5a and U5b tests plus `i18n.test.ts`); the
  Telegram text is French like the existing alert texts.
- **Module boundaries.** `proc_contracts` reaches `proc_rules` only through `modules.proc_rules.contract`;
  `proc_rules` imports nothing from `proc_contracts`. `lint-imports` is in every unit's Done-when.

## Interaction surface

- **Contract changes.** `Alert` / `StoredAlert` gain two defaulted fields: every constructor in `proc_contracts`,
  `proc_drafts` (`synthesis.py:196`, `service.py`, `documents.py` read `legal_reference`), `insights`
  (`dashboard_context.py:148`, `dashboard_timeline.py:86-93`) and `proc_assistant` (`tools.py:490-495`,
  `morning_briefing.py:205-227`) keeps working, and their reads stay deadline-only (G2).
  `list_stored_alerts` / `alerts_changed_on` gain a defaulted `family` argument; existing call sites pass nothing.
- **Events.** `proc_contracts.alert_raised`, `alert_resolved`, `alert_acknowledged` payloads for deadline rows gain
  `family: "deadline"` and `evidence: null` in `model_dump`; `insights/projection.py:48-70` is allowlist based and
  ignores them. Integrity rows publish nothing (G3).
- **Schema.** `proc_contracts.alerts`: two columns and a widened `lot_id`, migration `proc_contracts_0008`. Open PRs
  #223 and #231 each add their own `proc_contracts_0008`; whichever merges after another renumbers its file and
  `down_revision` (a one-line change), and `ship-work` rebases before merge.
- **Roles.** `GET /alerts/integrity`: `procurement_officer`, `director_general`; other signed-in roles get 403,
  anonymous 401. `GET /alerts/{alert_id}/history` stays `READ_TENDERS` by policy (`access.py:77`) but its handler
  answers 404 on an integrity alert for any other role (G9). Acknowledge keeps its policy (`access.py:80`), which is
  already the same two roles.
- **History actions.** `AlertAction` gains `evidence_changed`; `notify.TRIGGERS` (`notify.py:25`, read by
  `service.trigger_row` at `service.py:683-687`) gains it; the web `ALERT_ACTIONS` list (`web/lib/alerts.ts:11`) and
  its message keys gain it. No deadline row ever carries it, and `insights` never sees it (no event, G3).
- **Jobs.** The 07:00 `proc_contracts.daily_alerts` task (`worker.py:89-120`) now also computes integrity signals
  inside `sync_alerts`; `notify_alerts` sends their texts to `director_general` once per raise. No new job.
- **CLI.** `rassed alerts --stored` stays deadline-only (G2); `rassed rules-status` lists the three new rules
  (`test_cli_rules.py:80-95` iterates over whatever `list_rule_states` returns).
- **Screens.** New sub-page under the Alertes tab; one link on `alerts/page.tsx`; no change to the dashboard or the
  watchlist. The page is a list with a two-column evidence block that stacks at narrow width.
- **Open PR #223 guard.** Its `test_bids_confidential_guard.py` forbids `list_bids` in LLM-facing modules; the future
  bids provider belongs in `proc_contracts/integrity.py`, which that guard does not scan and which is not
  LLM-facing.

## Risks and open questions

- No `BLOCKING` question: every value the build needs has a stated assumption below.
- Non-blocking, to confirm with the requester or AFI (the build proceeds on the value given):
  1. Abnormally low ratio: 0.80 of the estimate (an offer more than 20 % below). Labelled recommendation and
     `to_confirm` on every alert until AFI sets it.
  2. Split grouping: same art. 50 category (deduced from the title, flagged), title similarity at least 0.4, the
     whole annual plan as the period, `supervision` lines not evaluated. Changing any of these is a catalogue edit.
  3. Audience: the Telegram message goes to `director_general` only, and the screen is readable by
     `procurement_officer` and `director_general`. If AFI has an internal-control role, it should replace or join
     them.
  4. Amount basis: the plan estimate and the tracking amount are not stated as TTC or HT; art. 50 is TTC. Both
     signals carry a basis flag until AFI answers.
- Follow-up issue to file (scope moved, not hidden): "Rassed: feed integrity checks from the offers store", once
  #68 (PR #223) or #56 (PR #231) is merged: fill `OfferCount.offers_received` from the bids of each opened lot and
  `OfferAmounts.offers` from the individual anonymous offers (`offer_source = "bids"`), so the single-offer rule
  and the per-offer abnormally-low rule run on real data. Until then the single-offer rule runs on the labelled
  samples only and the screen says "nombre d'offres non fourni" for every lot.
- Open blocker issues: none listed under `## Blocked by`; related #47 is closed.
- Risk: three open lines of work add `proc_contracts_0008` (this plan, #223, #231). Renumbering is mechanical but
  must not be forgotten; `kernel/tests/test_migrations_all.py` catches a double head.
- Risk: `alerts.lot_id` widening is an `ALTER COLUMN TYPE` on a small table; harmless at this size.

## Verification

1. Quality gates, from `platform/`: `lint-imports`; the pytest lines of U1a to U4b. From `web/`:
   `npm run typecheck && npm test && npm run build`.
2. Real path, with the local stack and AFI's data outside git: run the daily task (or `sync_alerts` from a shell),
   then open `/fr/rassed/alerts/integrite` as the director general: split signals on plan lines, abnormally-low
   signals on tenders with confirmed plan links, the coverage block saying the offer count is not provided; switch to
   `/ar/...` and check every label is Arabic and right to left; acknowledge one signal and see it in its history;
   open `/fr/rassed/alerts` and check no integrity row appears there; check the Telegram test chat received a text
   with no amount and no title.
3. Regression signs after merge: deadline alerts resolving unexpectedly (G1), integrity rows in the briefing or the
   assistant answer (G2), integrity milestones in insights breakdowns (G3).

## Out of scope

- Reading offers from #68 / #56 stores (follow-up above).
- Comparing an offer with the other offers (only the estimate comparison is asked).
- Any automatic consequence of a signal (blocking a step, changing a status, writing to a bidder).
- Integrity signals in the assistant, the morning briefing or the insights dashboard.
- Detecting splits across lots of the tracking table (only plan lines carry the estimates the rule needs).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, on commit `d712003`.

- **Audit verdict:** SOUND WITH FIXES (missing regression edits and a forward test dependency).
- **Red team verdict:** SOUND WITH FIXES (the reused alert path missed changes of evidence and the permission check
  on history).
- **Raised and fixed:**
  - Audit, major: adding `recommendation` to `VALID_KINDS` breaks `test_catalogue_shape.py:211-224`,
    `test_citations.py:275`, `test_confirm.py:358`. Fixed differently from editing those tests. They encode a real
    rule: `recommendation` on a deadline or a cited rule is a misspelling that fails closed. `VALID_KINDS` now stays
    as it is, and the `integrity` section gets its own `INTEGRITY_KINDS` plus a no-citation check (U1a), with a
    regression test that the existing message is unchanged.
  - Audit, major: U1's static scan covered `proc_contracts/integrity.py`, which U3 creates two waves later. The scan
    is split, and each half lives in the unit that creates its file (U1b, U3).
  - Audit, major: making `family` / `evidence` required in TypeScript breaks the typed fixture at
    `web/tests/alerts.test.ts:29`. They are now optional fields; an absent field reads as a deadline (U5a).
  - Audit, major: acknowledging from the integrity page redirected to the deadline register
    (`alerts/actions.ts:23`). There is now a `register` hidden field and a whitelisted `ackReturnHref`, with tests
    (U5a, U5b).
  - Audit, major: four units exceeded the size limit. They are split into U1a/U1b, U2a/U2b, U4a/U4b and U5a/U5b, and
    the waves are re-derived (six waves, no shared file inside a wave).
  - Audit, minor: `proc_contracts/README.md` does not exist. It is dropped from the plan, so U4 has no README. The
    documentation lives in the `proc_rules` README (U1b) and the contract docstrings, which avoids a clash with
    PR #223, which creates that README.
  - Red team, major: a changed split group kept its acknowledgement silently. Changed evidence now writes
    `evidence_changed`, reopens the row and triggers one new message (G7, U2a and U2b).
  - Red team, major: `GET /alerts/{alert_id}/history` exposed integrity history and notes to every `READ_TENDERS`
    role. The handler now answers 404 for an integrity alert unless the user holds a role of `INTEGRITY_READERS`
    (G9, U4b).
  - Red team, major: the article and version inside stored evidence escaped the read-time citation check.
    `_current_view` now re-checks `evidence.threshold_rule_id` and fails closed (G8, U2a).
  - Red team, minor: plan lines without an estimate were dropped before the detector. Every line is now passed, and
    a missing estimate is counted `no_estimate` (U3, with a coverage-sum test).
- **Raised and rejected:** none.
- **Could not be checked:** migration round trips, future test results, real AFI behaviour (grouping quality on the
  real plan), live Telegram and screen behaviour. No unmerged PR content was relied on.
- **Second round:** recommended, but narrow. The approach is unchanged. Three mechanisms are new since round 1 and
  were never audited: the `evidence_changed` history action and trigger (G7), the per-handler 404 on history (G9),
  and the separate kind validation for the `integrity` section. Each touches shared code (`AlertAction`,
  `notify.TRIGGERS`, `catalogue_problems`, an existing route).

Round 2 (final), Codex `gpt-6.1-sol` at effort `max`, on commit `9182000`.

- **Audit verdict:** SOUND WITH FIXES (the wave table contradicted a declared dependency). It found no further
  issue with G7, G9 or A1.
- **Red team verdict:** SOUND WITH FIXES (a gap in runtime validation).
- **Raised and fixed:**
  - Audit major and red team minor: U5a declared a dependency on U2a but ran in wave 1. U5a's honest dependency is
    the shapes this plan fixes, not U2a's code, so U5a now declares none. The contract it relied on is enforced from
    the other side: U4b's `test_response_keys_match_plan` fails if the back end's JSON keys drift from the plan.
    The wave table now agrees with every declared edge.
  - Red team major: an integrity entry was forced to non-legal in `_entries()`, and its validation was only
    diagnostic. So a mis-edited entry (`kind: legal, status: active`) could read as active without a confirmation.
    Two changes close it (G10):
    - integrity entries are now classified with `is_legal_entry` like every other entry, so a legal-looking one can
      only become active through a confirmation;
    - the detectors evaluate nothing for an entry with any `integrity_entry_problems`, and report `rule_invalid`.
    Tests are in U1a and U1b; the web reason list gains `rule_invalid`.
- **Raised and rejected:**
  - Audit minor: U1b and U2a each touch six files, one over the guideline. Rejected. U1b's six include two small
    fixture files and the README section. U2a's six are a migration, the table definition it mirrors, and their
    two tests. Splitting further would separate a migration from its table, or fixtures from the tests that read
    them. Each piece would then be untestable alone, which costs more than one extra file in a context window.
- **Could not be checked:** the same as round 1. The implementation is unbuilt, and grouping quality on AFI's real
  plan needs the confidential data.

### Decision-maker ruling before the build (2026-11-29)

- Main moved after the plan: PR #223 merged `proc_contracts_0006_bids_sessions` and `proc_contracts_0007_contract_record`.
  The branch now includes main (merge 538dc47). This plan's migration is renumbered `proc_contracts_0008_integrity_alerts`
  with `down_revision = "proc_contracts_0007"`. Line numbers cited for existing proc_contracts files may have drifted
  with that merge: implementers locate the cited code by name, not by line.
