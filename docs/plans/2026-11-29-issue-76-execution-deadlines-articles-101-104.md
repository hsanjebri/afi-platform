# Rassed: execution deadlines (articles 101 to 104)

- **Issue:** #76 (kata `sc97`)
- **Status:** Draft
- **Kind / product:** features · rassed · wave-3
- **Modules touched:** `platform/modules/proc_rules`, `platform/modules/proc_contracts`,
  `platform/modules/guards` (field levels only), `platform/modules/proc_assistant` and
  `platform/modules/proc_drafts` (milestone label tables only), `web/messages`
- **Plan item:** R2-02 · phase 2 · wave 3 ("Articles 101 à 104 actifs : réception, paiement, règlement
  définitif. Chaque événement d'exécution déclenche ses échéances.")
- **Base:** `origin/main` at `8c57dc27`
- **Branch:** `issue-76-execution-deadlines-articles-101-104`
- **Date:** 2026-11-29

## Context

The rule catalogue already holds the seven deadlines of articles 101 to 104 (acceptance of a works statement,
acceptance of delivered supplies or services, notice of a payment refusal, payment order, payment by the
public accountant, drawing up the final settlement, review of the final settlement by the commission). The
contract record from #56 already records execution facts on real lots (statements, acceptances, service
orders...) and stamps each entry with the name of the catalogue trigger it starts. But nothing connects the
two: no code computes a deadline from a recorded entry, no alert warns before one runs out, and four of the
seven triggers have no recordable event at all.

This issue closes that loop. When a person records an execution event, the deadlines it starts are computed
by code from the catalogue and the deadline-counting work (#46/#79), shown on the contract record, raised as
alerts while open, and closed by the event that answers them. Nothing is decided: the record states facts
that already happened, the deadlines are information, and nothing is ordered, paid or notified.

"Active" here means computed, shown and alerted. It does not mean legally confirmed: the decree's text is
not in the repository (see Current state), so the seven rules keep `status: to_confirm`, carry no version,
and say so on every deadline and alert, exactly as the art. 72 alert already does. A person activates each
one later through the existing `rassed confirm-rule` path once the consolidated text is loaded; no code
change is needed then, because status, article and version are read from `proc_rules` at every computation.

The repository is public: the plan describes data by its shape only.

## Current state

Catalogue and deadline counting (`proc_rules`):

- `data/rassed/rules/rules_draft.yaml:90-139`: the seven rules, all `kind: legal`, `status: to_confirm`,
  `citation: {text: decree, article: "101".."104"}`, none with `day_type`. Triggers:
  `works_statement_acceptance` (`provisional_statement_received`, 8 days, art. 101, :90),
  `supplies_services_acceptance` (`delivery`, 15, art. 101, :97), `payment_refusal_notice` (`acceptance`,
  15, art. 102, :104), `payment_order` (`rights_established_or_file_regularized`, 30, `special_case_days: 45`,
  art. 103, :111), `payment_by_accountant` (`payment_order_received`, 15, art. 103, :119),
  `final_settlement_submission` (`final_acceptance`, 90, art. 104, :126), `final_settlement_review`
  (`all_documents_received_by_commission`, 20, art. 104, :133).
- `data/rassed/rules/rules_draft.yaml:6-9`: "A legal rule is active only through a recorded confirmation,
  never through this file"; `citation_texts.decree` is still `to_confirm` (no corpus text bound).
- `platform/modules/proc_rules/service.py:175`: `get_deadline(rule_id, cat=None) -> DeadlineRule`;
  `platform/modules/proc_rules/models.py:22-32`: `DeadlineRule(id, kind, source, status, trigger, days,
  day_type, rule, article, version)`, where `article` and `version` are filled "only when it reads active".
- `platform/modules/proc_rules/service.py:242`: `deadline_for(rule_id, trigger, suspensions=(),
  special_case=False, cat=None, holidays=None) -> RuleResult`. A rule without `day_type` counts calendar days
  and adds the flag `day_type_unspecified`; a `to_confirm` rule is computed, not refused, with
  `status="to_confirm"` and the `to_confirm` flag. `service.py:191` `add_days` adds `deadline_on_closed_day`
  for a calendar due date on a closed day.
- `platform/modules/proc_rules/tests/test_deadlines.py:105-111` already pins `works_statement_acceptance`
  (2026-11-20 → 2026-11-28, flag `day_type_unspecified`) and `payment_order` (2026-11-02 → 2026-12-02,
  2026-12-17 with `special_case=True`).
- `platform/modules/proc_rules/contract.py:13-24`: explicit re-export list and `__all__`.

Contract record (`proc_contracts`, from #56):

- `platform/modules/proc_contracts/contract.py:229-300`: entry kinds `bid`, `committee_session`,
  `service_order`, `payment_statement` (`statement`: advance | interim | final), `amendment`, `acceptance`
  (provisional | final), `guarantee`, `guarantee_release` (`of_entry: int`, :296). Each entry has a single
  date, `on` (`_EntryBase`, :229-239), and `label: "recorded" | "simulé"`.
- `platform/modules/proc_contracts/contract.py:346-351`: `ENTRY_TRIGGERS`, four keys:
  `(payment_statement, interim)` and `(payment_statement, final)` → `provisional_statement_received` (the
  second marked `# to_confirm`), `(acceptance, provisional)` → `acceptance`, `(acceptance, final)` →
  `final_acceptance`. Comment: "#76 plugs the deadlines in; nothing is activated here".
- `platform/modules/proc_contracts/contract.py:326-342`: `ContractRecord` (no deadline field).
- `platform/modules/proc_contracts/contract_record.py:18-24`: `PHASE_OF` by kind, `EXECUTION_KINDS`;
  `:38` `subkind_of`; `:57` `trigger_of`; `:68` `entry_payload` (no amount, no name); `:75`
  `check_entry_request`; `:106` `current_entries`; `:155` `apply_entry`; `:219` `entry_flags`; `:262`
  `stage_of`; `:284` `build_record`; phase coverage at `:296-311` counts current entries by `r.phase`
  (`covered = count > 0`).
- `platform/modules/proc_contracts/adapters/sql.py:182-240`: entries stored with `kind`, `subkind`
  (String(24)), `of_entry`, `details` JSON; `subkind_of` fills the sub-type column. Migration
  `proc_contracts_0007_contract_record.py:30-38` has no CHECK constraint on `kind` or `subkind`.
- `platform/modules/proc_contracts/service.py:328-343`: `record_entry` publishes
  `proc_contracts.entry_recorded`; no subscriber outside the audit trail. `:358` `contract_record`.
- Routes: `POST|GET /lots/{lot_id}/record/entries`, `GET /lots/{lot_id}/record`
  (`proc_contracts/adapters/http.py:190-212`); the POST body is the `RecordEntry` union and the route forces
  `label="recorded"` (`:197`).

Alerts (`proc_contracts`):

- `platform/modules/proc_contracts/service.py:605-647`: `lot_alerts(lot, as_of, policy)` returns `[]` for a
  lot whose status is in `CLOSED = ("signed", "unsuccessful", "not_launched")` (`:569`, `:606`), so a signed
  lot never gets an alert. The art. 72 block (`:633-646`) is the template: `get_deadline` → `deadline_for` →
  `alert_level` → `add(rule.id, ..., flags=[rule.status, ...])`; it fires while `to_confirm`.
- `:570` `WHAT` (milestone → French text, used by `_message` at `:584`); `:572` `AUDIENCE`.
- `:650` `list_alerts` and `:694-704` `sync_alerts` both build alerts from `lot_alerts` over
  `repo.list_lots()` only.
- `:666-668` `alert_key = f"{alert.lot_id}:{alert.milestone}"`; unique index on `alert_key`
  (`proc_contracts_0002_alerts.py:45`). Two deadlines of the same rule on one lot would collide.
- `:676-687` `_resolution_note`: a `signed` lot returns "Contrat signé : alerte close." before any milestone
  branch.
- `platform/modules/proc_contracts/contract.py:617-632`: `Alert` (`milestone: str`, comment lists the five
  current milestones at `:621`; `legal_reference` "J120 alert only" at `:632`).
- `platform/modules/proc_contracts/notify.py:29-35` `MILESTONE_FR`, looked up with `.get` (`:80`).

Milestone label tables outside `proc_contracts` (all fall back to the raw key):
`platform/modules/proc_assistant/labels.py:52` `MILESTONE` (fr/ar/en), pinned by
`proc_assistant/tests/test_tools.py:435` (`set(labels.MILESTONE) == {five keys}`);
`platform/modules/proc_drafts/synthesis.py:45` `MILESTONE_FR`, pinned equal to the French of
`labels.MILESTONE` by `platform/app/tests/test_dg_synthesis_parity.py:134`;
`platform/modules/proc_drafts/service.py:214` `MILESTONE_LABEL`;
`web/messages/fr.json:186-191` `milestone.*` (and `ar.json`), read by
`web/app/[locale]/(rassed)/rassed/alerts/page.tsx:63` with a raw-key fallback.

Field levels (`guards`): `platform/modules/guards/levels.py:65-79` (`record_entry`) and `:81-92`
(`contract_record`); `proc_contracts/tests/test_record_levels.py:15-27` fails if any model field of an
entry or of `ContractRecord` has no explicit level.

**What does not exist** (from exploration):

- No decree text for articles 101 to 104 anywhere in the repository; the only corpus fixtures are
  fictitious and carry articles 1, 2, 50 and 50 bis. No legal rule has a recorded confirmation.
- No function returns the catalogue rules for a trigger name (callers hard-code rule ids).
- No code calls `deadline_for` for any of the seven rule ids; no alert milestone for them.
- No recordable event for `delivery`, `rights_established_or_file_regularized`, `payment_order_received` or
  `all_documents_received_by_commission`, and nothing records a payment order, a payment, a refusal, or the
  commission's receipt or review of the final settlement.
- `proc_execution` has its own phase tables (#68, `proc_execution/contract.py:214-309`), keyed by a free
  `contract_ref`, with no route, no event, no trigger and no consumer; its README puts articles 101 to 104
  out of its scope. It is not used here (see Out of scope).

## Approach

**Source of facts: the contract record of `proc_contracts`.** It is the only store tied to real lots, it
already carries triggers and corrections, and the #56 plan made it the owner of execution facts (D1).

**1. One new entry kind, `execution_event`**, for the facts the record cannot hold yet. One model,
`ExecutionEvent(_EntryBase)`, `kind: Literal["execution_event"]`, `event: ExecutionEventName`,
`of_entry: int | None = None`. The event names (each at most 24 characters, the `subkind` column width):

| `event` | meaning (a fact already happened) | `of_entry` | catalogue trigger it starts |
| --- | --- | --- | --- |
| `delivery` | supplies or services delivered | must be None | `delivery` |
| `statement_accepted` | a statement checked and accepted by the buyer (rights established) | required: a `payment_statement` interim or final | `rights_established_or_file_regularized` |
| `payment_refused` | the buyer notified the holder that it refuses payment | required: a `payment_statement` interim or final, or an `acceptance` | none |
| `file_regularized` | the holder regularized a refused file | required: a `payment_statement` interim or final | `rights_established_or_file_regularized` |
| `payment_ordered` | the payment order was issued | required: a `payment_statement` interim or final | none (fallback, below) |
| `payment_order_received` | the public accountant received the payment order | required: a `payment_statement` interim or final | `payment_order_received` |
| `payment_made` | the accountant paid | required: a `payment_statement` interim or final | none |
| `settlement_received` | the commission received all documents of the final settlement | must be None | `all_documents_received_by_commission` |
| `settlement_reviewed` | the commission reviewed the final settlement | must be None | none |

`ENTRY_TRIGGERS` gains the five `execution_event` keys above and **loses**
`(payment_statement, final)`: the final statement is the final settlement that art. 104 asks for within 90
days of the final acceptance (it closes `final_settlement_submission`), so starting the art. 101 eight-day
acceptance from it contradicts the catalogue. The #56 code itself marked that key `to_confirm`. Stored
`trigger` columns of rows already written are left as they are; deadlines never read that column (rule R1).

**2. A trigger lookup in `proc_rules`**: `rules_for_trigger(trigger: str, cat=None) -> list[DeadlineRule]`,
every catalogue deadline whose `trigger` equals the name, in catalogue order, each built by `get_deadline`
(so status, article and version are the effective ones). Deadlines are therefore started by the catalogue,
not by a hard-coded list: a rule added later with one of these triggers is picked up.

**3. A pure derivation in `proc_contracts`**: new module `execution_deadlines.py`,
`execution_deadlines(lot, entries, as_of, cat=None, holidays=None) -> list[ExecutionDeadline]`. For each
current entry whose trigger (from `trigger_of`, i.e. the code mapping, never the stored column) has rules,
one deadline per rule: `due = rules.deadline_for(rule.id, entry.on).value`. Each rule then gets a closing
condition from one code table, `CLOSERS`:

| rule | obligation | closed by (a current entry) |
| --- | --- | --- |
| `works_statement_acceptance` | act | `statement_accepted` or `payment_refused` on the same root |
| `supplies_services_acceptance` | act | any `acceptance` (provisional or final) of the lot with `on >= started_on` |
| `payment_refusal_notice` | window | `payment_refused` on the same root |
| `payment_order` | act | `payment_ordered` on the same root |
| `payment_by_accountant` | act | `payment_made` on the same root |
| `final_settlement_submission` | act | the lot's `payment_statement` final with `on >= started_on` |
| `final_settlement_review` | act | the lot's `settlement_reviewed` with `on >= started_on` |

- **As of.** Only entries with `on <= as_of` exist for the derivation, the same cutoff `build_record`
  already applies (`contract_record.py:287`); supersession is then computed on that filtered set, as
  `build_record` does. A trigger or closer dated after `as_of` is invisible, so a historical read shows the
  deadline open (or overdue) as it was that day. The function applies the cutoff itself, so the alert path
  gets it too.
- **Root.** The root of a trigger entry is `resolve(of_entry)` when the entry is an `execution_event` with
  an `of_entry`, otherwise the entry's own id. `resolve(id)` (one helper, `resolve_entry_id`, added to
  `contract_record.py` in U2 and reused here) follows corrections (`superseded_by`) to the current entry that
  replaced it. A closer matches when its resolved `of_entry` equals the deadline's root. The earliest
  matching closer by `(on, id)` wins.
- **Fallback trigger.** If a root has no current `payment_order_received` event but has a `payment_ordered`
  event, the rules of `payment_order_received` start from the earliest `payment_ordered` with the flag
  `trigger_is_payment_order_date` (the art. 72 alert does the same with the submission date).
- **State.** `met` (closer on or before `due`), `met_late` (closer after `due`), `open` (no closer,
  `as_of <= due`, or `due` is None), `overdue` (no closer, `as_of > due`, obligation `act`), `lapsed` (no
  closer, `as_of > due`, obligation `window`). `days_left = (due - as_of).days` while not met, else None.
- **A rule with a matching trigger but no `CLOSERS` row** is computed with obligation `window` and the
  flag `no_closing_event_known`, so it is shown but never escalates.
- **Flags** carried on each deadline: the rule status (`to_confirm`), every flag of the `deadline_for`
  result (`day_type_unspecified`, `deadline_on_closed_day`...), `special_case_days_not_applied` when the rule
  has `special_case_days` (the special case is not identified by the catalogue), `trigger_is_payment_order_date`,
  `answered_before_trigger` (a root-matched closer dated before `started_on`; it still closes),
  `simulated_entry` when the trigger or closer entry is labelled "simulé" (and `simulated=True`).
- Suspensions are not applied: a stop order suspends the holder's execution period, not the buyer's
  payment deadlines (assumption, to confirm with the text; recorded under Risks).

`ContractRecord` gains `deadlines: list[ExecutionDeadline] = []`, filled by `build_record`. No new route:
`GET /lots/{lot_id}/record` returns them.

**4. Alerts.** `service.execution_alerts(lot, entries, as_of, policy)` turns each deadline with a `due`
into an `Alert` when `alert_level(due, as_of, policy=policy)` returns a level and the deadline is `open` or
`overdue`; a `window` deadline alerts only while `open` (levels reminder and due). `milestone = rule_id`.
`Alert` gains `trigger_entry: int | None = None`, and `alert_key` becomes
`f"{lot_id}:{milestone}:e{trigger_entry}"` when `trigger_entry` is set (unchanged otherwise, so existing
stored keys keep matching). `list_alerts` and `sync_alerts` both use one producer that concatenates
`lot_alerts` and `execution_alerts` per lot, reading `repo.list_entries()` once and grouping by `lot_id`.
Execution alerts are produced whatever the lot status (a signed lot is exactly where they live).
`legal_reference` is set only when the rule has both an article and a version (never today).
`_resolution_note` answers execution milestones before the `signed` branch:
"Échéance <label> respectée ou levée : alerte close." `_message` looks labels up with
`WHAT.get(milestone, milestone)` (today `WHAT[milestone]`, `service.py:593`), so a future catalogue rule
without a label alerts with its rule id instead of raising `KeyError`. The stored-alert reader
`_current_view` (`service.py:777-800`) keeps a stored legal reference only when `reading == "period"`
(`:785`), which is right for the J120 legal rule but would drop a valid confirmed reference of the seven
rules (they have no `reading`); for an execution milestone it accepts `reading in (None, "period")`, with
the same active / article / version checks.

`alert_key` is exported by `proc_contracts/contract.py` so that no consumer rebuilds it:
`proc_assistant/tools.py:499` builds `f"{a.lot_id}:{a.milestone}"` today and would lose the stored id of
execution alerts. The tender page keys alert rows by lot and milestone
(`web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx:249`), a duplicate React key for two statements; it adds
`trigger_entry` to the key.

**5. Labels and the "à confirmer" qualification** for the seven milestones in every table listed under
Current state, French, Arabic and English, identical across tables (text in U5a). Two outputs show an
alert without its rule status today and would present an unconfirmed legal deadline unqualified: the
morning briefing (`proc_assistant/morning_briefing.py:205-209` builds `BriefingAlert` without
`rule_status`; `_alert_sentence` at `:87-107` names the milestone) and the reminder letter draft
(`proc_drafts/service.py:238` `rule_kind` is the bare kind, rendered by `proc_drafts/documents.py:106-109`).
Both append "à confirmer" when the alert's `rule_status` is `to_confirm`. This also qualifies the art. 72
alert, which is equally unconfirmed.

### Rules this change guarantees (each has a test)

- **R1 Pure derivation.** Execution deadlines are a function of the lot, its current entries, the catalogue,
  the holiday calendar and `as_of`; nothing is stored, and the stored `trigger` column is never read.
  Correcting an entry moves its deadlines on the next read; a superseded entry starts none.
  Test: `test_execution_deadlines.py::test_correction_moves_the_deadline_and_the_old_entry_starts_none`.
- **R2 Status comes only from `proc_rules`.** `rule_status`, `article` and `version` on a deadline and on its
  alert are those of `get_deadline`; no code in `proc_contracts` writes `active`. With the shipped catalogue
  all seven read `to_confirm`, article None, version None. Tests:
  `test_shipped_rules_read_to_confirm_without_version`, `test_status_and_version_follow_proc_rules`
  (monkeypatched active rule).
- **R3 Dates from code.** Every `due` equals `rules.deadline_for(rule_id, started_on).value`. Test:
  `test_due_dates_match_deadline_for` over all seven rules.
- **R4 Nothing decided.** No new route, no function that orders, pays, notifies or approves; an
  `execution_event` needs `confirmed=True` like every entry; the audit action stays
  `proc_contracts.entry_recorded`. Test: `test_record_execution_events.py::test_unconfirmed_event_is_rejected`.
- **R5 No confidential data in deadlines.** `ExecutionDeadline` holds dates, ids, rule fields and flags
  only; its level is `internal`. Test: `test_record_levels.py` (existing parity) plus
  `test_deadline_has_no_amount_or_name` (field set assertion).
- **R6 Stable alert identity.** Two deadlines of the same rule on one lot give two alerts with distinct keys;
  keys of the five existing milestones are unchanged; every consumer gets the key from `contracts.alert_key`.
  Tests: `test_execution_alerts.py::test_two_statements_give_two_keys_and_old_keys_are_unchanged`,
  `proc_assistant/tests/test_execution_alert_labels.py::test_current_alerts_shows_the_stored_id_of_an_execution_alert`.
- **R7 History.** A read at `as_of` ignores every entry dated after `as_of`. Test:
  `test_execution_deadlines.py::test_historical_read_ignores_later_trigger_and_closer`.
- **R8 One logical answer per statement.** Uniqueness of chain events is checked on the resolved root, so a
  correction cannot open a second chain for the same statement. Test:
  `test_record_execution_events.py::test_uniqueness_follows_corrections`.
- **R9 Unconfirmed stays qualified everywhere.** Every output naming an execution alert (alert flags,
  assistant line, morning briefing, reminder letter) says "à confirmer" while `rule_status` is `to_confirm`.
  Tests: `test_execution_alert_labels.py::test_briefing_names_to_confirm`,
  `proc_drafts/tests/test_reminder_to_confirm.py::test_reminder_letter_rule_kind_says_to_confirm`.

## Work units

Tests run per module: `cd platform && python -m pytest modules/<name> -q` (the machine is short of RAM; do
not run the whole suite inside a unit). No unit installs anything.

### U1: trigger lookup in proc_rules

- **Module:** `platform/modules/proc_rules`
- **Depends on:** none
- **Files:** `platform/modules/proc_rules/service.py`, `platform/modules/proc_rules/contract.py`,
  `platform/modules/proc_rules/tests/test_rules_for_trigger.py` (new).
- **Change:** add `rules_for_trigger(trigger: str, cat: Catalogue | None = None) -> list[DeadlineRule]` in
  `service.py` next to `get_deadline` (`:175`): scan `(cat or get_catalogue()).deadlines` in catalogue order,
  keep entries whose `trigger` equals the argument, return `get_deadline(id, cat)` for each. Unknown or empty
  trigger returns `[]`. Re-export it in `contract.py` (import list `:13-15` and `__all__`). Do not edit
  `rules_draft.yaml`.
- **Tests:** `test_rules_for_trigger.py`: `test_payment_order_received_gives_payment_by_accountant`;
  `test_rights_established_gives_payment_order`; `test_each_of_the_seven_triggers_gives_its_rule` (the seven
  trigger names of `rules_draft.yaml:90-139` each return exactly their rule id); `test_unknown_trigger_gives_nothing`;
  `test_rules_keep_to_confirm_status_and_no_version` (shipped catalogue); `test_two_rules_same_trigger_keep_catalogue_order`
  (a deep-copied catalogue with a second rule on `delivery`, passed as `cat`).
- **Done when:** `cd platform && python -m pytest modules/proc_rules -q && lint-imports` is green.

### U2: `execution_event` entry kind

- **Module:** `platform/modules/proc_contracts` (+ one line group in `guards`)
- **Depends on:** none
- **Files:** `platform/modules/proc_contracts/contract.py`, `platform/modules/proc_contracts/contract_record.py`,
  `platform/modules/proc_contracts/adapters/sql.py`, `platform/modules/guards/levels.py`,
  `platform/modules/proc_contracts/tests/test_record_levels.py`,
  `platform/modules/proc_contracts/tests/test_record_triggers.py`,
  `platform/modules/proc_contracts/tests/test_record_execution_events.py` (new). Seven files, of which three
  are one-line edits (`levels.py`, `test_record_levels.py`, `test_record_triggers.py`); kept in one unit
  because they all change with the union.
- **Change:**
  - `contract.py`: `ExecutionEventName = Literal[...]` (the nine names of the Approach table);
    `ExecutionEvent(_EntryBase)` with `kind: Literal["execution_event"] = "execution_event"`,
    `event: ExecutionEventName`, `of_entry: int | None = None`, and a docstring saying it records a fact after
    it happened and orders nothing. Add it to the `RecordEntry` union (`:299`). In `ENTRY_TRIGGERS`
    (`:346`) remove `("payment_statement", "final")` and add `("execution_event", "delivery"): "delivery"`,
    `("execution_event", "statement_accepted")` and `("execution_event", "file_regularized")`:
    `"rights_established_or_file_regularized"`, `("execution_event", "payment_order_received"):
    "payment_order_received"`, `("execution_event", "settlement_received"):
    "all_documents_received_by_commission"`. Update the comment above it.
  - `contract_record.py`: `subkind_of` returns `entry.event` for an `ExecutionEvent`; `phase_of` returns
    `"payment_statements"` for every event except `delivery` (`"acceptances"`); add `execution_event` to
    `EXECUTION_KINDS` (rejected on an unsuccessful lot, flagged `before_signature`). Phase coverage
    (`:296-311`) must not count `execution_event` entries (an event never covers a phase on its own).
    Add `resolve_entry_id(entries: list[RecordedEntry], entry_id: int) -> int`: follows the supersession map
    (the one `current_entries` uses) to the current entry that replaced `entry_id`; returns `entry_id` when
    it is current or unknown. Validation, all raising `EntryRejected` with a French message and writing
    nothing: an event that needs `of_entry` lacks it; an event that must not have one has it; `of_entry` is
    not a current entry of the same lot or is not of an allowed kind/subkind (table in Approach); uniqueness
    per lot, corrections excepted, of (`statement_accepted`, root), (`payment_ordered`, root),
    (`payment_order_received`, root), (`payment_made`, root), where root is
    `resolve_entry_id(existing, of_entry)` for both the new and every existing event (R8), and of
    `settlement_received` and `settlement_reviewed`. `delivery`, `payment_refused` and `file_regularized`
    may repeat. Advisory flag (nothing blocked) in `entry_flags`: `event_before_its_entry` when `on` is
    before the referenced entry's `on` (same day is fine). `stage_of` is unchanged.
  - `adapters/sql.py`: the row → entry mapping (`:220-240`) rebuilds `ExecutionEvent(**common,
    event=row["subkind"], of_entry=row["of_entry"])`; entry → row already writes `subkind` and `of_entry`.
    No migration (no CHECK constraint, `proc_contracts_0007_contract_record.py:30-38`).
  - `guards/levels.py:65-70`: add `"event"` to the `internal` names of `record_entry`.
  - `test_record_levels.py:18`: `assert len(models) == 8` becomes `== 9` (the new model must still pass the
    field-level loop below it).
  - `test_record_triggers.py`: replace any assertion that a final statement carries
    `provisional_statement_received` by `test_final_statement_has_no_trigger`; keep
    `test_every_trigger_exists_in_the_rule_catalogue`.
- **Tests:** `test_record_execution_events.py` (in-memory repo via `record_helpers.py`):
  `test_each_event_records_with_its_trigger` (parametrized over the nine names, expected trigger or None);
  `test_event_names_fit_the_subkind_column` (every name ≤ 24 characters);
  `test_payment_ordered_without_of_entry_is_rejected`; `test_delivery_with_of_entry_is_rejected`;
  `test_of_entry_on_another_lot_is_rejected`; `test_of_entry_of_wrong_kind_is_rejected` (a guarantee);
  `test_of_entry_superseded_is_rejected`;
  `test_statement_accepted_on_an_advance_statement_is_rejected`; `test_second_payment_made_for_same_statement_is_rejected`;
  `test_uniqueness_follows_corrections` (R8: accept statement S, correct S into S′, a second
  `statement_accepted` on S′ is rejected; a correction of the first acceptance itself is accepted);
  `test_resolve_entry_id_follows_two_corrections`;
  `test_two_refusals_for_same_statement_are_accepted`; `test_event_on_unsuccessful_lot_is_rejected`;
  `test_unconfirmed_event_is_rejected`; `test_future_event_is_rejected`;
  `test_event_before_its_entry_is_flagged_same_day_is_not`; `test_event_does_not_cover_a_phase`;
  `test_event_does_not_change_the_stage`; `test_entry_recorded_payload_has_no_amount_or_name` for an event.
  SQL mapping: `test_contract_record_sql.py` needs a PostgreSQL server (`:18` skipif), so do not touch it;
  instead `test_sql_row_round_trip_keeps_event_and_of_entry` calls `adapters.sql._entry_to_row` (`:201`) and
  `_row_to_entry` (`:218`) directly on an `execution_event`. The memory and JSON adapters store
  `RecordedEntry` models as they are (`adapters/memory.py:122`, `adapters/json_files.py:89-92`) and need no
  change.
- **Done when:** `cd platform && python -m pytest modules/proc_contracts modules/guards -q && lint-imports`
  is green (`test_record_levels.py` included).

### U3: execution deadlines on the contract record

- **Module:** `platform/modules/proc_contracts` (+ one line in `guards`)
- **Depends on:** U1 (`rules_for_trigger`), U2 (`ExecutionEvent`, triggers, `resolve_entry_id`,
  `contract.py`, `levels.py`)
- **Files:** `platform/modules/proc_contracts/execution_deadlines.py` (new),
  `platform/modules/proc_contracts/contract.py`, `platform/modules/proc_contracts/contract_record.py`,
  `platform/modules/guards/levels.py`, `platform/modules/proc_contracts/tests/test_execution_deadlines.py` (new).
- **Change:**
  - `contract.py`: `ExecutionDeadlineState = Literal["open", "overdue", "lapsed", "met", "met_late"]` and
    `ExecutionDeadline(BaseModel)`: `rule_id: str`, `trigger: str`, `trigger_entry: int`,
    `about_entry: int` (the root), `started_on: date`, `due: date | None`, `days_left: int | None`,
    `state: ExecutionDeadlineState`, `closed_by: int | None = None`, `closed_on: date | None = None`,
    `obligation: Literal["act", "window"]`, `kind` and `rule_status` typed as on `Alert` (`:626-627`),
    `source: str`, `article: str | None`, `version: str | None`, `flags: list[str]`, `simulated: bool`.
    `ContractRecord` gains `deadlines: list[ExecutionDeadline] = []` (comment: computed on read, never stored).
  - `execution_deadlines.py`: `CLOSERS` table and `execution_deadlines(lot, entries, as_of, cat=None,
    holidays=None) -> list[ExecutionDeadline]` exactly as Approach §3 (as-of cutoff first, then
    supersession, root, fallback, state, flags), importing `proc_rules` only through
    `modules.proc_rules.contract`. Use `current_entries` and `resolve_entry_id` from `contract_record.py`;
    pass `cat` and `holidays` through to `rules_for_trigger` and `deadline_for`. Sort by
    `(due is None, due, rule_id, trigger_entry)`.
  - `contract_record.py`: `build_record` (`:284`) fills `deadlines=execution_deadlines(lot, entries, as_of)`
    with the already date-filtered `entries` of `:287` (the function filters again; both agree). Import the
    new module locally if a cycle appears (it imports helpers from `contract_record`).
  - `guards/levels.py:81-85`: add `"deadlines"` to the `internal` names of `contract_record` (dates, ids and
    rule fields only).
- **Tests:** `test_execution_deadlines.py`, pure calls on in-memory entries (build `RecordedEntry` values
  directly or via `record_helpers.py`), `AS_OF` from conftest:
  - `test_due_dates_match_deadline_for` (each of the seven rules, started on a fixed day);
  - `test_works_statement_8_days_boundary`: interim statement on D, `as_of = D+8` → `open`, `days_left 0`;
    `as_of = D+9` → `overdue`; `statement_accepted` on D+8 → `met`; on D+9 → `met_late`;
  - `test_historical_read_ignores_later_trigger_and_closer` (R7: statement on D, acceptance on D+5; at
    `as_of = D+3` the deadline is `open` with no closer and the `payment_order` deadline does not exist; a
    statement dated D+4 does not appear at D+3);
  - `test_supplies_closed_by_acceptance_on_or_after_delivery` (acceptance the day before delivery does not
    close it; the same day does);
  - `test_payment_chain_statement_to_payment` (statement → accepted → ordered → order received → paid:
    exactly three deadlines, `works_statement_acceptance`, `payment_order`, `payment_by_accountant`, all
    `met`, all with `about_entry` equal to the statement id; no `trigger_is_payment_order_date` flag because
    the receipt event exists);
  - `test_payment_order_received_falls_back_to_order_date_with_flag`;
  - `test_payment_order_flags_special_case_not_applied` (30 days, flag present);
  - `test_two_statements_have_independent_chains` (accepting statement 2 does not close statement 1);
  - `test_refusal_closes_statement_acceptance_and_regularization_restarts_payment_order`;
  - `test_refusal_window_lapses_without_overdue` (`payment_refusal_notice` after due → `lapsed`);
  - `test_final_acceptance_starts_90_days_closed_by_final_statement` (boundary D+90 / D+91);
  - `test_final_statement_starts_no_works_acceptance`;
  - `test_settlement_review_20_days_closed_by_settlement_reviewed`;
  - `test_correction_moves_the_deadline_and_the_old_entry_starts_none` (R1);
  - `test_event_pointing_at_a_corrected_statement_follows_the_correction`;
  - `test_shipped_rules_read_to_confirm_without_version` (R2);
  - `test_status_and_version_follow_proc_rules` (monkeypatch `rules.get_deadline` to return an active rule
    with article and version; no `active` literal anywhere in `execution_deadlines.py`);
  - `test_rule_without_closer_is_a_window_flagged_no_closing_event_known` (a `cat` copy adding a rule on
    `delivery`);
  - `test_simulated_entry_marks_the_deadline_simulated`;
  - `test_deadline_has_no_amount_or_name` (R5: `ExecutionDeadline.model_fields` has no amount, bidder,
    note or recorded_by);
  - `test_contract_record_carries_deadlines` (through `service.contract_record` on the in-memory repo,
    including a past `as_of`).
- **Done when:** `cd platform && python -m pytest modules/proc_contracts modules/guards -q && lint-imports`.

### U4: execution alerts

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U3
- **Files:** `platform/modules/proc_contracts/service.py`, `platform/modules/proc_contracts/contract.py`,
  `platform/modules/proc_contracts/notify.py`, `platform/modules/proc_contracts/README.md`,
  `platform/modules/proc_contracts/tests/test_execution_alerts.py` (new).
- **Change:**
  - `contract.py`: `Alert` gains `trigger_entry: int | None = None` (the entry that started an execution
    deadline); update the milestone comment (`:621`), the `legal_reference` comment (`:632`) and the
    `StoredAlert.alert_key` comment (`:659`). Export `def alert_key(alert: Alert) -> str` delegating to
    `service.alert_key` (consumers must not rebuild keys).
  - `service.py`:
    - `WHAT` (`:570`) gains the seven rule ids with the French labels of U5a; `_message` (`:584-600`) uses
      `WHAT.get(milestone, milestone)` in its three lookups.
    - `execution_alerts(lot, entries, as_of, policy) -> list[Alert]` per Approach §4 (message through
      `_message`, flags = deadline flags + level flags, `audience = AUDIENCE[level]`, `legal_reference` only
      when both article and version are set, `trigger_entry` set).
    - One private producer `_alerts_for(repo, as_of, policy)` used by `list_alerts` (`:650`, keep its
      filters and sort) and `sync_alerts` (`:704`), reading `repo.list_entries()` once. `lot_alerts` is
      unchanged.
    - `alert_key` (`:666`) appends `:e{trigger_entry}` only when set.
    - `_resolution_note` (`:676`) handles the seven milestones before the `signed` branch.
    - `_current_view` (`:777-800`): for a stored alert whose milestone is one of the execution rule ids
      (the `CLOSERS` keys), keep the legal reference when the state is active, article and version match and
      `state.reading in (None, "period")`; the J120 branch keeps requiring `"period"`.
  - `notify.py:29-35`: add the seven French labels to `MILESTONE_FR`.
  - `README.md`: a short French section "Délais d'exécution (art. 101 à 104)": events, the closing table,
    `to_confirm` until confirmation, no route added.
- **Tests:** `test_execution_alerts.py` (in-memory repo, `signed_lot()`):
  `test_signed_lot_with_open_statement_gets_an_alert` (level by `alert_level`, `rule_status to_confirm`,
  flag `to_confirm`, no `legal_reference`); `test_met_deadline_gives_no_alert`;
  `test_overdue_deadline_escalates_like_other_deadlines`; `test_window_alerts_only_until_due`;
  `test_two_statements_give_two_keys_and_old_keys_are_unchanged` (R6: a J120 alert key is still
  `lot:j120`; `contract.alert_key` equals `service.alert_key`); `test_sync_raises_then_resolves_when_the_closing_event_is_recorded`
  (resolution note is the execution one, not "Contrat signé"); `test_list_alerts_includes_execution_alerts_and_keeps_order`;
  `test_alert_message_has_no_amount`; `test_unlabelled_rule_alert_uses_rule_id` (a `cat` copy with an
  extra rule on `delivery` whose window is open: the message contains the rule id, no `KeyError`);
  `test_stored_execution_alert_keeps_a_confirmed_reference` (monkeypatch `rules.citation_state` /
  `effective_status` to active, matching article and version, `reading=None`: `_current_view` keeps it;
  with a mismatched version it drops it); `test_lot_alerts_unchanged_for_tender_milestones` (existing
  `test_alerts.py` and `test_stored_alerts_citation.py` stay green untouched).
- **Done when:** `cd platform && python -m pytest modules/proc_contracts -q && lint-imports`; then, still
  module-level, `python -m pytest modules/insights -q` (consumer of `list_alerts`).

### U5a: labels and "à confirmer" in proc_drafts

- **Module:** `platform/modules/proc_drafts`
- **Depends on:** none (reads only existing `StoredAlert` fields)
- **Files:** `platform/modules/proc_drafts/synthesis.py`, `platform/modules/proc_drafts/service.py`,
  `platform/modules/proc_drafts/tests/test_reminder_to_confirm.py` (new).
- **Change:** add the seven keys to `synthesis.MILESTONE_FR` (`:45`) and to `service.py` `MILESTONE_LABEL`
  (`:214`), French text from the table below, identical to U5b. In `reminder_from_alert` (`:224-250`),
  `"rule_kind"` becomes `RULE_KIND_LABEL[alert.kind] + ", à confirmer"` when `alert.rule_status ==
  "to_confirm"` (unchanged otherwise, so the existing `"contractuel"` assertions at
  `tests/test_service.py:20,201` and `tests/test_reset.py:32` still hold). Labels:

  | key | fr | ar | en |
  | --- | --- | --- | --- |
  | `works_statement_acceptance` | acceptation du décompte provisoire (art. 101) | قبول الكشف الوقتي (الفصل 101) | acceptance of the interim statement (art. 101) |
  | `supplies_services_acceptance` | réception des fournitures ou services livrés (art. 101) | استلام المواد أو الخدمات المسلّمة (الفصل 101) | acceptance of delivered supplies or services (art. 101) |
  | `payment_refusal_notice` | notification d'un refus de paiement (art. 102) | الإعلام برفض الخلاص (الفصل 102) | notice of a payment refusal (art. 102) |
  | `payment_order` | ordonnancement du paiement (art. 103) | الإذن بالدفع (الفصل 103) | payment order (art. 103) |
  | `payment_by_accountant` | paiement par le comptable public (art. 103) | الخلاص من قبل المحاسب العمومي (الفصل 103) | payment by the public accountant (art. 103) |
  | `final_settlement_submission` | établissement du décompte définitif (art. 104) | إعداد الكشف النهائي (الفصل 104) | drawing up the final settlement (art. 104) |
  | `final_settlement_review` | examen du décompte définitif par la commission (art. 104) | دراسة الكشف النهائي من قبل اللجنة (الفصل 104) | review of the final settlement by the commission (art. 104) |

- **Tests:** `test_reminder_to_confirm.py`: `test_reminder_letter_rule_kind_says_to_confirm` (a stored
  alert with `rule_status="to_confirm"`, `kind="legal"`, milestone `payment_order`, via the module's draft
  store fake: `rule_kind` ends with "à confirmer", `milestone_label` is the French label);
  `test_reminder_letter_of_an_active_rule_is_unqualified`.
- **Done when:** `cd platform && python -m pytest modules/proc_drafts -q`. (`app/tests/test_dg_synthesis_parity.py`
  goes green only once U5b lands; it is U5b's gate.)

### U5b: labels, stored id and "à confirmer" in proc_assistant

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U4 (`contracts.alert_key`, `Alert.trigger_entry`), U5a (same French text, parity test)
- **Files:** `platform/modules/proc_assistant/labels.py`, `platform/modules/proc_assistant/contract.py`,
  `platform/modules/proc_assistant/morning_briefing.py`, `platform/modules/proc_assistant/tools.py`,
  `platform/modules/proc_assistant/tests/test_tools.py`,
  `platform/modules/proc_assistant/tests/test_execution_alert_labels.py` (new).
- **Change:**
  - `labels.py:52`: add the seven keys to `MILESTONE` (fr/ar/en from U5a's table).
  - `contract.py:93-101`: `BriefingAlert` gains `rule_status: Literal["active", "to_confirm", "inactive"] =
    "active"`.
  - `morning_briefing.py`: `_alert_of` (`:205-209`) passes `rule_status=alert.rule_status`;
    `_alert_sentence` (`:98-102`) appends " (à confirmer)" to the milestone display when
    `alert.rule_status == "to_confirm"`.
  - `tools.py:499`: `stored.get(contracts.alert_key(a))` instead of rebuilding `f"{a.lot_id}:{a.milestone}"`
    (`contracts` is already the proc_contracts contract there).
  - `tests/test_tools.py:435`: the pinned set becomes the twelve keys.
- **Tests:** `test_execution_alert_labels.py`: `test_current_alerts_shows_the_stored_id_of_an_execution_alert`
  (R6: monkeypatch `contracts.list_alerts` / `list_stored_alerts` with an execution alert whose key has the
  `:e<id>` suffix; the line carries "alerte <id>"); `test_briefing_names_to_confirm` (R9: a raised change
  with `rule_status="to_confirm"` gives a sentence containing "(à confirmer)"; an active J120 change does
  not); `test_alert_line_labels_execution_milestone_in_three_languages`. Existing
  `tests/test_morning_briefing_*.py`, `tests/test_labels_english.py`, `app/tests/test_dg_synthesis_parity.py`
  and `app/tests/test_english_catalogues.py` stay green unchanged.
- **Done when:** `cd platform && python -m pytest modules/proc_assistant app/tests/test_dg_synthesis_parity.py app/tests/test_english_catalogues.py -q && lint-imports`.

### U6: milestone labels and row keys on the web

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/lib/dashboard.ts`,
  `web/app/[locale]/(rassed)/rassed/ao/[n]/page.tsx`, `web/tests/execution-milestones.test.ts` (new).
- **Change:** add `milestone.<key>` for the seven keys (next to `fr.json:186-191`), French and Arabic text
  from U5a. `web/lib/dashboard.ts:47` `Alert` type gains `trigger_entry?: number | null`. The tender page
  row key (`ao/[n]/page.tsx:249`) becomes `` `${a.lot_id}-${a.milestone}-${a.trigger_entry ?? ""}` ``. No
  other component change: `alerts/page.tsx` keys rows by stored id (`:123`) and resolves `milestone.<key>`
  (`:63`).
- **Tests:** `execution-milestones.test.ts`: both catalogues define the seven keys, non-empty, Arabic in
  Arabic script (follow `web/tests/i18n.test.ts`).
- **Done when:** `cd web && npx vitest run tests/execution-milestones.test.ts tests/i18n.test.ts` is green
  and `npx tsc --noEmit` passes.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U5a, U6 | No dependency; files disjoint (proc_rules / proc_contracts+guards / proc_drafts / web) |
| 2 | U3 | Needs U1's `rules_for_trigger` and U2's entry kind and `resolve_entry_id`; edits `contract.py`, `contract_record.py`, `levels.py` after U2 |
| 3 | U4 | Needs U3's deadlines; edits `contract.py` and `service.py` after U3 |
| 4 | U5b | Needs U4's exported `alert_key` and `Alert.trigger_entry`, and U5a's French labels for the parity test |

## Test strategy

The spec is the two tables of the Approach (events and closers) plus rules R1 to R9; tests assert those,
with boundaries at the due day (day 0 / due / due+1, met on due / due+1) for the 8, 15, 20, 30 and 90 day
rules. Every due date is checked against `deadline_for` rather than restated, and `deadline_for` itself is
already pinned by `proc_rules/tests/test_deadlines.py:105-111`. No test needs AFI's data: all use the
in-memory repository and conftest's synthetic dataset with `AS_OF=2026-11-27`, so nothing is skipped
(`AFI_TESTS_FORBID_SKIPS=1` holds). Run per module as each unit says; the dispatching session runs the full
gate once at the end. The 5% penalty cap is not touched.

## Edge cases

- A lot with no entries, or only tender-phase entries: `deadlines == []`, no execution alert.
- Due date exactly `as_of` (open, `days_left 0`, level "due"), one day after (overdue), closer on the due day
  (met), one day late (met_late).
- Two interim statements: two independent chains, two alerts with distinct keys.
- A statement corrected after events were recorded on it: events follow the correction; the old statement
  starts nothing; a second acceptance against the replacement is rejected (R8).
- A historical read (`as_of` in the past): triggers and closers dated later are invisible (R7). A
  correction whose `on` is not after `as_of` does apply to that read, as everywhere else in `build_record`.
- A closer dated before its trigger: still closes, flagged `answered_before_trigger`.
- `payment_ordered` without `payment_order_received`: payment-by-accountant counted from the order date,
  flagged.
- `payment_order`'s 45-day special case: never applied; flagged.
- A due date on a weekend or holiday (calendar days): kept, flagged `deadline_on_closed_day` by
  `proc_rules`; no roll-forward exists and none is added.
- A year outside the holiday calendar (2026-2027 only): calendar counting is unaffected.
- An entry labelled "simulé": its deadlines carry `simulated=True` and `simulated_entry`.
- The lot disappears from an import (entries kept without a foreign key, #56 D5): no lot, no alert.
- An execution event on an unsuccessful lot: rejected (existing R5 of #56).
- A future rule with one of these triggers and no closer: shown as a window, never escalated; its alert
  message falls back to the rule id.

## Project rules

- **Numbers from code.** Every due date comes from `proc_rules.deadline_for`; states and days left are
  computed; no model is called anywhere in this change.
- **Humans decide (BF18).** An event records a fact a person confirms (`confirmed=True`) after it happened.
  No route, function, event or audit action orders, pays, notifies or approves; alerts inform and their
  audience is the existing `AUDIENCE` table. Recording `payment_made` writes that the accountant paid; it
  pays nothing.
- **Data protection.** Deadlines and alerts hold no amount, bidder, note or name; `ExecutionDeadline` is
  `internal` in `guards`; the bus payload of an entry is unchanged in shape (`entry_payload`). No outside
  model call.
- **Citations.** Every deadline and alert carries `source` ("Art. 101".."Art. 104"), `kind: legal` and
  `rule_status`; article and version appear only when `proc_rules` confirms the rule. Until then every one
  says `to_confirm`. The readings this plan assumes (which event closes which deadline, art. 102 as a
  window, no suspension) are recorded under Risks as to confirm.
- **Thin data.** "simulé" entries make their deadlines `simulated`.
- **Languages.** Labels in French and Arabic (and English for the assistant's existing English table);
  messages in French as all alert messages are today.
- **Module boundaries.** `proc_contracts` reaches `proc_rules` only through `modules.proc_rules.contract`;
  no other cross-module import is added.

## Interaction surface

- **`ContractRecord`** (new `deadlines` field, default empty): returned by `GET /lots/{lot_id}/record`
  (`proc_contracts/adapters/http.py:212`), tested by `platform/app/tests/test_api_contract_record.py`; no
  web screen reads it yet. Field level added in `guards/levels.py` (parity test `test_record_levels.py:27`).
- **`RecordEntry` union** (new kind): accepted by `POST /lots/{lot_id}/record/entries`
  (`http.py:190`), stored by `adapters/sql.py:182-240` and the in-memory adapter; audit trail
  (`audit_trail.py:115-123`) unchanged; `entry_recorded` payload unchanged in shape.
- **`ENTRY_TRIGGERS`**: `test_record_triggers.py` (updated in U2). Rows already stored with a final statement
  keep `trigger = provisional_statement_received` in the column; nothing reads the column for deadlines.
- **Alerts** (new milestones, new optional `Alert.trigger_entry`, key suffix): consumers of `list_alerts`
  and stored alerts: `insights/dashboard_context.py:148` and `dashboard_timeline.py:86-93` (counts grow when
  execution alerts exist; synthetic test data has no record entries, so pinned counts do not move),
  `platform/app/worker.py:205-222` (`daily_alerts`), `proc_assistant/tools.py:477-499` (stored-id lookup
  moved to `contracts.alert_key`, U5b), `proc_assistant/morning_briefing.py:87-107,205-209` (qualified "à
  confirmer", U5b), `proc_drafts/service.py:224-250` and `proc_drafts/documents.py:106-109` (reminder letter
  draft for a person to review, labelled and qualified by U5a), `proc_drafts/synthesis.py:151`,
  `proc_contracts/notify.py:80`, `GET /alerts`, `GET /tenders/{n}/alerts`, `GET /alerts/stored`
  (`http.py:98-160`; stored view `_current_view` keeps confirmed references, U4), web alerts page
  (`alerts/page.tsx:63,123`, keyed by stored id) and tender page (`ao/[n]/page.tsx:249`, row key gains
  `trigger_entry`, U6). `web/lib/alerts.ts:37` and `web/lib/dashboard.ts:47` type `milestone: string`.
  The art. 72 alert also gains "à confirmer" in the briefing and the reminder letter, which is correct
  (it is equally unconfirmed). `insights` watchlist milestones (`insights/contract.py:38`) are computed from opening dates and
  are unaffected.
- **Schema:** no migration. `subkind` String(24) holds the event names (test in U2); alert keys stay well
  under `alert_key` String(64).
- **Roles:** unchanged. Recording stays `procurement_officer` only; reading the record stays
  `PLANNING`; alerts stay `READ_TENDERS` (`platform/app/access.py:79-89`). **No route is added, so
  `platform/app/access.py` and `platform/app/tests/test_access.py` are not touched.** `.env.example` and the
  root `README.md` are not touched either.
- **Events and jobs:** no new subscriber. `GET /alerts` is computed live, so an alert appears as soon as
  the entry is recorded; stored alerts follow at the next `daily_alerts` run (07:00).
- **Eval sets:** `eval/rassed/calculation/rules.yaml` and `eval/rassed/legal_citation/*.yaml` reference the
  rule ids, which do not change; `rules_draft.yaml` is not edited, so `test_catalogue_shape.py` is untouched.

## Risks and open questions

No `BLOCKING` question: the plan can be built without the decree text, and every reading below is labelled
`to_confirm` on the output.

- Non-blocking, legal reading (to confirm against the consolidated decree, with AFI): which event closes each
  deadline (the closers table); that art. 102's `acceptance` trigger is the provisional acceptance already
  mapped by #56 and that the 15 days are a window to refuse rather than a duty to act; that
  `rights_established_or_file_regularized` is the acceptance of a statement or the regularization of a
  refused file; that the final statement is the art. 104 final settlement. Proceeding on these as written.
- Non-blocking: `payment_order`'s 45-day special case is not identified by the catalogue; the plan never
  applies it and flags it. A later change can add a flag on the event once the case is known.
- Non-blocking: day type of the seven rules is unspecified in the catalogue, so `proc_rules` counts calendar
  days and flags `day_type_unspecified`. Not edited here (editing the YAML is the confirmation path's job).
- Non-blocking: suspensions (stop orders) are not applied to these buyer deadlines.
- Non-blocking: removing the `(payment_statement, final)` trigger changes #56 behaviour for new entries;
  existing rows keep their stored column value.
- Coordination: other open PRs often edit `platform/app/tests/test_access.py`, `.env.example` and
  `README.md`; this plan touches none of them. It does edit `guards/levels.py`, `proc_assistant/labels.py`,
  `proc_assistant/morning_briefing.py`, `proc_assistant/tools.py`, `proc_drafts/synthesis.py`,
  `proc_drafts/service.py`, `web/lib/dashboard.ts`, the tender page and `web/messages/{fr,ar}.json`, which
  other features may also edit: expect small rebase conflicts there.
- Open blocker issues: none (#56, #46, #73 and #79 are closed).

## Verification

1. Quality gates, from `platform/`: `lint-imports` and `AFI_TESTS_FORBID_SKIPS=1 python -m pytest -x -q`
   (dispatching session, once); from `web/`: the U6 test and `npm run build` if the session runs web gates.
2. Real path, `docker compose up`: as a procurement officer, `POST /lots/{lot_id}/record/entries` an
   interim statement dated today minus 7 days on a signed lot, then `GET /lots/{lot_id}/record`: one
   `works_statement_acceptance` deadline due tomorrow, `open`, `to_confirm`; `GET /alerts`: one alert for it
   with the French label. Record `statement_accepted` with `of_entry` = that statement: the deadline is `met`,
   the alert is gone, and a `payment_order` deadline due in 30 days appears.
3. Regression signs: J120 or art. 72 alert keys change (stored alerts would be raised twice), alert counts
   move on lots with no record entries, or a deadline reads `active` without a confirmation.

## Out of scope

- Legal confirmation of the seven rules (loading the decree, `rassed confirm-rule`): a person's act, no code.
- A web screen for the contract record and its deadlines (#56 D8 left the record without a screen).
- `proc_execution`'s phase tables and deliveries (sample contracts, keyed by `contract_ref`): reconciling
  the two execution stores is its own follow-up; nothing here reads or writes them.
- Penalties on real lots (R2-04), sample execution data (R2-03).
- Notifying the holder or anyone outside AFI; the existing Telegram notification of alerts is unchanged.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before anything
is built.

Round 1 (the only round: both verdicts were SOUND WITH FIXES). Every finding was checked against the code
before acting; all seven distinct findings were real.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *`test_record_levels.py:18` pins eight entry models* (audit and red team): U2 now lists that test and
    changes it to nine. U2 has seven files, three of them one-line edits; kept whole because all change
    with the union.
  - *Historical reads would see later facts* (audit and red team): Approach §3 now has an as-of cutoff
    (`on <= as_of`, then supersession, as `build_record:287` does), applied inside the function so the alert
    path gets it too; `build_record` passes its filtered entries. New rule R7 and
    `test_historical_read_ignores_later_trigger_and_closer`.
  - *Uniqueness on the raw `of_entry` can be bypassed by a correction* (red team): uniqueness is now checked
    on the resolved root through `resolve_entry_id` (U2, reused by U3). New rule R8 and
    `test_uniqueness_follows_corrections`; also `test_of_entry_superseded_is_rejected`.
  - *Alert identity consumers* (audit and red team): `alert_key` is exported by the proc_contracts contract
    (U4); `proc_assistant/tools.py:499` uses it (U5b); the tender page's React key adds `trigger_entry` and
    the TS `Alert` type gains the optional field (U6).
  - *"À confirmer" lost downstream* (audit and red team): `BriefingAlert` gains `rule_status` and the
    briefing sentence qualifies the milestone (U5b); the reminder letter's `rule_kind` adds ", à confirmer"
    (U5a). New rule R9 with a test in each module.
  - *Stored view drops a confirmed reference* (audit): `_current_view` accepts `reading in (None, "period")`
    for execution milestones (U4), with `test_stored_execution_alert_keeps_a_confirmed_reference`.
  - *`WHAT[milestone]` raises for an unlabelled future rule* (audit): `_message` uses `.get` (U4), with
    `test_unlabelled_rule_alert_uses_rule_id`.
  - *Payment-chain test expected four deadlines* (audit): corrected to three
    (`works_statement_acceptance`, `payment_order`, `payment_by_accountant`), no fallback flag.
  - Units and waves re-derived: the old U5 split into U5a (proc_drafts, wave 1) and U5b (proc_assistant,
    wave 4, after U4's `alert_key` and U5a's labels); U6 gains `web/lib/dashboard.ts` and the tender page.
- **Raised and rejected:**
  - Partly, red team: "later corrections can likewise replace the historical trigger". A correction dated
    on or before `as_of` applies to that read; this is the existing semantics of `build_record` (entries
    filtered by their fact date `on`, not by when they were recorded) and is kept for consistency. A
    recorded-at cutoff would be a change to #56's read model, out of scope. Recorded under Edge cases.
- **Could not be checked:** neither run could execute pytest, lint-imports or the web tests (no
  environment), nor PostgreSQL; the legal readings stay unverified because the decree text is absent, and
  remain `to_confirm` on every output.
