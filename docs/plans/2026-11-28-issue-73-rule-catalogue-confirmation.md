# Rule catalogue confirmation mechanism (citations checked against the legal corpus)

- **Issue:** #73 (kata `9vzj`)
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_rules`, `platform/app` (CLI, evaluation tags), `platform/kernel/config.py`, `platform/conftest.py`, `data/rassed/rules/rules_draft.yaml`, `eval/rassed/calculation/rules.yaml`
- **Plan item:** R1-04 Catalogue confirmé (`docs/PLAN.md:151`)
- **Date:** 2026-11-28
- **Base branch:** `issue-48-legal-corpus-article-version` (head `11a9141`, unmerged, issue #48 still open). Every "main" in this plan means that branch; the pull request targets it, or main once #48 has merged.
- **Worktree / branch:** `/home/godsliker/AFI-wt/issue-73-rule-catalogue-confirmation`, `issue-73-rule-catalogue-confirmation`

## Context

Issue #73 asks that every rule of the catalogue be checked against the consolidated decree, that the article 50
bounds be settled and that each case be routed to the right committee, "done when every active rule cites the
article and version that was read". The scope ruling (last comment on #73, binding) records that nobody on the
build side holds the consolidated decree: the legal corpus of #48 only holds invented texts marked fictitious.
So this run **confirms no rule and activates none**. It delivers the mechanism that makes "done when" a
property the code enforces: a structured citation per legal rule; a legal rule reads `active` only when its
citation resolves in the legal corpus to that article in a non-fictitious version, confirmed by a named
person; a listing command and a confirmation command; article 50 procedure selection as a pure function that
refuses to pick a procedure on an unconfirmed bound; committee routing that answers "undetermined" instead of
guessing. The earlier comment on #73 (moved from #45) adds the offer-validity legal reference
(`offer_validity_legal_120`): it stays hidden; the same mechanism turns it on once a person confirms its article
and version and records whether 120 days is the period itself or a ceiling.

Owed by a person afterwards, outside this run: load the consolidated texts with `rassed import-legal`, fill the
catalogue values only the decree holds (article of the offer-validity rule, the period-or-ceiling reading, the
article 50 bound inclusiveness and the procedures outside the simplified range, the committee competence rules),
then record each confirmation with `rassed confirm-rule`.

The repository is public: tests use invented wording only, never decree text and never AFI rows.

## Current state

Catalogue and its reader:

- `data/rassed/rules/rules_draft.yaml:12-21`: the article 50 block (`simplified_procedure_thresholds`): four
  categories with `min`/`max`, `status: to_confirm`, `bounds_inclusive: to_confirm`,
  `never_decide_from_title_only: true`. It names no procedure for values below `min` or above `max`.
- `rules_draft.yaml:23-107`: 13 `kind: legal` deadlines, each with a free-text `source` ("Art. 51",
  "Art. 53 (amended version)", ...) and no structured citation. Two are `status: active` with no version:
  `simplified_publicity_period` (`:32-37`, Art. 51, `days: null`) and `missing_documents_period` (`:52-57`,
  Art. 60, `days: null`). The other legal deadlines are `to_confirm`.
- `rules_draft.yaml:117-125`: `offer_validity_legal_120`, `kind: legal`, `article: null`, `version: null`,
  `status: to_confirm`. Non-legal entries: `offer_validity_j120` (contractual, active, `:110-116`),
  `evaluation_target` and `dg_authorization_if_late_evaluation` (internal, `inactive_until_afi_note`),
  `late_penalty` (`:142-150`, active, AFI note).
- `platform/modules/proc_rules/adapters/yaml_catalogue.py:11-17`: `normalize_status` is the single funnel:
  `active` -> active, `inactive*` -> inactive, anything else -> to_confirm. `:49-51`: `get_catalogue()` is
  `lru_cache`d on `settings.rules_path` (`platform/kernel/config.py:50,61`).
- `platform/modules/proc_rules/service.py`: every rule result copies `normalize_status(raw["status"])`
  (`j120_milestones:23`, `legal_offer_validity:46`, `days_left:64`, `late_penalty:102`, `article_50_check:130`,
  `evaluation_target:151`, `get_deadline:175`, `deadline_for:244` through `get_deadline`, `health:299`).
  `legal_offer_validity:42-58` computes `details["citable"] = status == "active" and article and version`
  from the YAML `article`/`version` strings: a YAML edit alone would make it citable today.
- `service.py:118-141` `article_50_check`: bounds treated as inclusive: a value equal to `min` or `max` returns
  `"simplified_range"` with flag `at_boundary_inclusivity_to_confirm` and `details["zone_if_exclusive"]`.
- `service.py:293-302` `health()`: counts to_confirm and inactive deadlines from the YAML statuses.
- `platform/modules/proc_rules/contract.py:9`: `SCHEMA = "proc_rules"  # reserved: the catalogue is YAML for now`;
  `migrations/proc_rules_0001_schema.py` only creates the schema. No table, no store, no `RULES_STORE` setting.
- `platform/modules/proc_rules/adapters/http.py`: the only route is `GET /rules/penalty` (read-only).

Consumers of a rule's `status`, `kind`, `source`, `flags` (evidence from exploration):

- Only one consumer **branches** on a rule being active: `platform/modules/proc_contracts/service.py:482-486`
  attaches the legal J120 reference (`LegalReference(... article, version, flags)`) to the J120 alert only
  `if legal.details["citable"]`. Today it is never citable. Downstream copies of that reference:
  the alert message, the audit trail `SourceRef(kind="article", version=...)`
  (`proc_contracts/audit_trail.py:48-59`), the reminder draft (`proc_drafts/service.py:232`), the web alerts page.
- Everything else copies status/kind/source/flags without branching: `proc_contracts/service.py:96`
  (`j120_milestones(...).value`), `:508-510` (art. 72 alert from `get_deadline`/`deadline_for`, fires whatever
  the status, `rule_status=rule.status`; asserted `to_confirm` at `proc_contracts/tests/test_alerts.py:42`),
  `proc_execution/service.py:108-112` (`late_penalty`), `proc_importers/adapters/tracking_xlsx.py:167,279`
  (`j120_milestones` value), `insights/projection.py:34,57-58` (allow-list of the three status values),
  `app/cli.py:112` (prints alert kind/status/source), web `alerts/page.tsx:123` (shows "à confirmer" when
  `rule_status == "to_confirm"`). `proc_or` does not read proc_rules.
- `simplified_publicity_period` has no code consumer. `missing_documents_period` is read by eval item
  `calc.deadline.04` (`eval/rassed/calculation/rules.yaml:250-256`: `value: null`, `flags_include:
  [no_uniform_period]`, no status expectation) and, on the unmerged branch
  `issue-50-opening-checklist-minutes-drafts`, by the opening checklist (`proc_drafts/service.py`
  `MISSING_DOCUMENTS_RULE`, `_rule_item` copies `{rule_id, kind, status, source, due}`). Most of its tests
  copy the held status (`test_opening_drafts.py:193-198`), but two assertions pin this rule as active against
  the real catalogue (`test_opening_drafts.py:364` asserts the status `active`, `:367` the active label): they
  fail once that branch and this one are combined (see Interaction surface, rebase step R1).
- Stored alerts are served as stored: `proc_contracts/service.py:639-644` `list_stored_alerts` returns the
  persisted `rule_status`, `flags`, `message` and `legal_reference` without asking `proc_rules` again; readers:
  the HTTP route (`proc_contracts/adapters/http.py:139-142`), the CLI (`app/cli.py:63-67`), the reminder draft
  (`proc_drafts/service.py:217-232`). The stored `message` embeds the legal date:
  `proc_contracts/service.py:455-459` (`"; 120 jours légaux, art. {article}, {version} : {date}"`), whatever the
  reading. `LegalReference` (`proc_contracts/contract.py:342-351`) has no reading field.
- `platform/kernel/tests/test_migrations_all.py:33-36`: `EXPECTED_RELATIONS` expects only `alembic_version` in
  `proc_rules`; a new table must be added there in the same change.
- `article_50_check` has **no production caller**: only `contract.py`, the evaluation adapter
  (`app/evaluation/adapters.py:103-137`), `CALC_FUNCTIONS` (`app/evaluation/models.py:257-261`, allowed values
  `("below_min", "simplified_range", "above_max")`), eval items `calc.art50.01-06`
  (`eval/rassed/calculation/rules.yaml:140-170`; `.02`, `.03`, `.05` assert `simplified_range` on a bound) and
  `proc_rules/tests/test_rules.py:196-213`. The agent module does not call it.
- `app/evaluation/tests/test_eval_committed_sets.py:88`: reads the real YAML and asserts
  `f"Art. {expected_article}" in entry["source"]` for 20 legal-citation items, so the `source` strings must not
  change. `web/tests/rule-facts.test.ts` reads the YAML by regex (`- id:` blocks, first `days:` in a block).

Legal corpus (#48, consumed only through `modules/proc_legal/contract.py`):

- `get_article(text_id, article, version=None, at=None) -> ArticleLookup | None` (`contract.py:255`,
  `service.py:186-211`): `None` for an unknown text, an invalid key, an absent version (no fallback when a
  version is given) or an absent article. `ArticleLookup` carries `version`, `effective_date`, `rank`, `label`,
  `fictitious` (per version), `fr`, `ar`, `missing_languages`. Store chosen by `LEGAL_STORE`
  (`kernel/config.py:168`; `platform/conftest.py` sets `memory`). No cache. Versions are immutable (triggers
  refuse UPDATE/DELETE, `modules/proc_legal/README.md` "Versions immuables").
- `import_source(source, preamble_chars=0)`, `load_source_file(path)`, `LegalSource`, `SourceArticle`,
  `normalize_article_key` are on the contract. Neither the contract nor the service refuses `fictitious=False`
  (only the CLI does without `--fictitious`); `proc_legal/tests/test_service.py:377` imports an invented
  non-fictitious version in memory.
- Fixtures `modules/proc_legal/tests/fixtures/`: `fictif-decret-achats` v1 (fr, ar) and v2 (fr), rank
  decree, label legal, keys "1", "2", "50", "50 bis", all `fictitious: true`; `fictif-guide-achats` (guide,
  recommendation).
- Neither `proc_legal` nor `retrieval` imports `proc_rules` (grep empty), so `proc_rules -> proc_legal.contract`
  creates no cycle.

Platform patterns to reuse:

- Import-linter (`platform/pyproject.toml:61-87`): independence contract, the only door between modules is
  `modules.** -> modules.*.contract`; no layers contract. Top-level `from modules.X import contract as x` is the
  convention (`proc_drafts/service.py:11`, `proc_contracts/service.py:15`). proc_rules tests are inside the
  `modules.proc_rules` package, so they too may import `proc_legal` and `audit` through their contracts only.
- Audit (`modules/audit/contract.py:166` `record(event)`): `AuditEvent(dedupe_key, at, actor, actor_kind,
  module, action, target, sources, validation, details)`; an action whose last segment is `confirmed` requires
  a `Validation(by, at, decision)`; `details` keys such as `name`, `note`, `comment` are refused; same
  `dedupe_key` returns the stored entry; `AuditWriteFailed` on store failure. Call-site model:
  `proc_drafts/service.py:82-92`.
- Store with memory variant: `proc_drafts/service.py:20-52` (protocol, `store()`, `_reset_memory_store()`),
  `adapters/memory.py`, `adapters/sql.py`, migration `proc_drafts_0002_drafts.py`; settings
  `kernel/config.py:165-168`; env lines and autouse resets in `platform/conftest.py:20-32`.
- CLI (`platform/app/cli.py`, argparse, `[project.scripts] rassed = "app.cli:main"`): handlers
  `def _x(args) -> int`, lazy `from modules.X.contract import ...`, refusals `Refusé : <reason>` on stderr with
  exit 2, other failures `Échec : <ClassName>`; `--by` is a required free string (`record-step`, `ack`).
  Tests call `main([...])` with `capsys` (`app/tests/test_cli_import_legal.py`).
- Tests: `platform/conftest.py` autouse resets the audit memory store; integration tests (marker
  `integration`) get a migrated database from the `_migrated_database` fixture on a fresh DB; CI sets
  `AFI_TESTS_FORBID_SKIPS=1` (`kernel/pytest_skip_gate.py`).

**What does not exist:**

- No structured citation on any rule (only `source` strings, and `article: null`/`version: null` on one rule).
- No confirmation record, table, store, setting, or audit action for rules; no rules CLI command.
- No link from `proc_rules` to `proc_legal`; no "effective status".
- No procedure-selection function: `article_50_check` returns a zone; nothing in the repository names the
  procedure below `min` or above `max` (only the AFI data mapping `ordinary`/`simplified`/`framework` at
  `tracking_xlsx.py:31`, which is data about tenders, not a rule).
- No committee thresholds, no evaluation-commission rule, no routing function: the catalogue only holds
  committee **deadlines** (Art. 51, 58, 60, 72, 104). The "350 000 dinars" demo answer (`docs/PLAN.md:155`)
  is specified nowhere beyond "procedure, commission, article and version".
- No AFI spec copy and no `DATA_NOTES.md` in the worktree.

## Approach

### Where the check lives, and why

The resolution check lives in **`proc_rules`**, in a new `citations.py`, calling
`modules.proc_legal.contract.get_article` (top-level `from modules.proc_legal import contract as legal`, the
repository's convention). `proc_rules` owns rule status, so every consumer that asks `proc_rules` gets the
ruling applied. `proc_legal` stays ignorant of rules: putting the check there would need
`proc_legal -> proc_rules` and invert ownership. Direction after the change:
`proc_contracts`/`proc_execution`/`proc_importers`/`app` -> `proc_rules` -> `proc_legal`, `audit`;
`proc_legal` -> `retrieval`; neither imports `proc_rules`, so there is no cycle. `lint-imports` stays green.
The one consumer that serves rule facts from its own storage, stored alerts in `proc_contracts`, re-asks
`proc_rules` at read time (ruling 1, unit U8).

### What a citation is

- The **catalogue** (YAML, reviewed in git, public) holds what is cited: each legal rule gets
  `citation: {text: decree, article: "<key>"}`. `text` names a key of `source_texts`; `article` is taken from
  the existing `source` string (Art. 51 -> "51", ...), `null` where no article is known
  (`offer_validity_legal_120`).
- **Decree fields** are catalogue values only the decree can settle. Each has a closed set of valid values; any
  other value, including the placeholder `to_confirm`, `null` or a misspelling, makes the field **pending**:
  - `reading` (offer-validity rule): `period` | `ceiling` (placeholder `to_confirm`);
  - `bounds_inclusive` (article 50 block, and each committee route): `{lower: bool, upper: bool}`;
  - `procedure_below_min`, `procedure_above_max`, `procedure_in_range` (article 50 block): an identifier
    `^[a-z][a-z0-9_]{0,63}$`;
  - any other field whose value is the string `to_confirm` (except the top-level `status`).
  `catalogue_problems(cat)` reports every pending field whose value is neither valid nor the placeholder
  `to_confirm` (`reading: null`, `reading: periode`): the shipped catalogue must have none (test), and wherever
  the catalogue is read such a rule fails closed (pending, so `to_confirm`).
- The **confirmation** (database, `proc_rules.rule_confirmations`, append-only) is the committed fact of what
  was read and by whom: `id`, `rule_id`, the rule's `fingerprint`, `text_id` (the corpus id the person
  imported), `article` (normalised), `version`, `confirmed_by`, `confirmed_at`. The person's name never goes
  to git (public repository) and never to a model.
- The **fingerprint** is the SHA-256 of the canonical JSON of the rule's catalogue entry without its `status`
  key. A confirmation covers exactly the values that were read: editing any value of the rule (days, bounds,
  article, reading) voids it until a person confirms again. `get_catalogue()` reloads when the catalogue
  file's path, modification time or size changes, so an edit takes effect in a running process.

### Effective status (the core rule)

`citation_state(rule)` / `effective_status(rule)`:

- not `kind: legal` -> `normalize_status(yaml status)`, unchanged behaviour;
- legal and YAML status `inactive*` -> `inactive`;
- legal -> `active` **iff** all hold: the citation names an article; no pending field; among the rule's
  confirmations whose fingerprint equals the current fingerprint and whose article equals the catalogue
  article, the one with the highest `id` exists; and `legal.get_article(text_id, article, version=version)`
  returns a lookup with `fictitious is False`, `label == "legal"` and `rank in {"law", "decree", "order"}`;
- legal otherwise -> `to_confirm`, with the reasons in `CitationState.missing`.

The YAML `status: active` no longer activates a legal rule. The two unversioned active legal rules are set to
`to_confirm` in the YAML so the file says what the code does. Any exception while reading confirmations or the
corpus reads `to_confirm` with reason `citation_unverifiable` (fail closed).

Caching: with `RULES_STORE=db` the confirmation snapshot is cached in-process for 30 seconds and positive
corpus resolutions for the process lifetime (corpus versions are immutable); negative resolutions are never
cached; with `RULES_STORE=memory` (tests) nothing is cached. `confirm_rule` clears the cache of its own
process; another process (the API) sees a new confirmation within 30 seconds.

### Citation in every result (ruling 2)

Every result built from a legal rule carries `details.article` and `details.version` (and `DeadlineRule`
carries `article` and `version`): the confirmed article and the version read when the rule reads `active`,
both `None` and status `to_confirm` (or `inactive`) otherwise. Functions: `get_deadline`, `deadline_for`,
`days_left` (for a legal `rule_id`), `legal_offer_validity`, `article_50_check`, `select_procedure`,
`route_committee` (the routing rule that matched). Results of contractual and internal rules are unchanged
(their exact `details` are pinned by existing tests, e.g. `test_rules.py:228`).

### Period or ceiling (ruling 3)

Only the `period` reading can turn on the "legal date beside J120". `legal_offer_validity`: `citable` is true
only when the rule reads `active` **and** `reading == "period"`. A rule confirmed with `reading: ceiling` reads
`active` and is cited (article, version, flag `legal_reading:ceiling`), but its result has `value None` (no
legal date), `citable False`, and a formula that does not state a period. Generally, `deadline_for` on any legal
rule whose `reading` is `ceiling` returns `value None` with flag `legal_ceiling_no_date`. Because
`proc_contracts` attaches the legal reference only when `citable`, no alert carries "120 jours légaux" for a
ceiling. The web wording for a ceiling is a follow-up; no web file is edited by this issue.

### Confirmation and its audit entry (ruling 4)

The stored confirmation row is the committed fact; the audit entry is derived from it:

1. `confirm_rule` checks the rule, the person and the corpus, then stores the row. If storing fails, nothing
   is stored and nothing is audited.
2. It then runs `repair_confirmation_audit()`, which emits, for every stored row whose audit key is missing,
   one event built only from that row: `dedupe_key = f"proc_rules:rule_confirmation:{row.id}"`,
   `actor = row.confirmed_by`, `at = row.confirmed_at`,
   `validation = Validation(by=row.confirmed_by, at=row.confirmed_at, decision="confirmed")`. If the audit
   write fails, the row stays, the command reports the failure, and the next `confirm-rule` or
   `rassed rules-audit-repair` completes the entry with the same person and time.
3. Rows are unique on `(rule_id, fingerprint, text_id, article, version, confirmed_by)`: a retry by the same
   person returns the existing row (its entry is repaired if missing); another person's confirmation is a
   different row with a different audit entry. The effective confirmation is the matching row with the highest
   `id`.

BF18: the audit contract requires a `Validation` on any action ending in `confirmed`
(`modules/audit/contract.py` `requires_validation`, `check_event`); it does not order the validation before
the action. Here the person's attested command (`--by`, `--attest`) is the validation, the row records it
(`confirmed_by`, `confirmed_at`), and every audit entry carries it as `Validation`, so row-first satisfies it.

### Stored alerts re-checked at read time (ruling 1)

`proc_contracts.list_stored_alerts` (and the alert returned by `acknowledge_alert`) re-checks each stored
alert through `proc_rules.contract` before returning it:

- a stored `legal_reference` is kept only if `citation_state(ref.rule_id)` reads `active`, its article and
  version equal the stored ones and its reading is `period`; otherwise it is dropped and the `message` is
  rebuilt without it (same `_message` call, no legal part);
- an alert of `kind: legal` gets `rule_status = effective_status(rule_id)`, and the status word in its `flags`
  is replaced by the current one.

Nothing is written on read; the next `sync_alerts` stores the same view. Audit entries already written keep
what was true when they were written.

### Commands (no HTTP route, no agent tool)

- `rassed rules-status [--rule ID] [--missing-only]`: one JSON line per rule (every deadline, the article 50
  block, each committee routing rule, `late_penalty`): id, kind, catalogue status, effective status, citation,
  pending fields, latest confirmation, `missing` reasons; then one line per catalogue problem. Read-only.
- `rassed confirm-rule RULE_ID --text-id T --version V --by "<person>" --attest`.
- `rassed rules-audit-repair`: re-emits missing audit entries from stored confirmations.

### Article 50

- `article_50_check(category, estimated_ttc)` keeps its three zones strictly inside and outside the range. A
  value exactly on `min` or `max` returns the new zone `on_bound_to_confirm` (flag
  `at_boundary_inclusivity_to_confirm`, `details.zone_if_inclusive`, `details.zone_if_exclusive`) **unless**
  the article 50 rule reads `active` (which implies `bounds_inclusive` is two booleans), in which case the
  bound falls on the confirmed side.
- `select_procedure(category, estimated_ttc)`: `simplified_range` -> the catalogue's `procedure_in_range`
  (`simplified`, the block's own name); `below_min` / `above_max` -> `procedure_below_min` /
  `procedure_above_max` when valid (shipped as `to_confirm`, so today `undetermined`);
  `on_bound_to_confirm` -> `value None`, outcome `to_confirm_by_person`. The result carries the effective
  status of the article 50 rule (`to_confirm` today) and its citation. Category is an explicit argument; there
  is no title argument (`never_decide_from_title_only`).

### Committee routing

`route_committee(CommitteeCase(stage, category, estimated_ttc))` over a new catalogue list
`committee_routing`, shipped **empty**: nothing in the repository holds a committee competence threshold, so
none is written. Each future entry is a legal rule (id, kind, source, citation, status, stage, routes with
`committee`, `categories`, `min_ttc`, `max_ttc`, `bounds_inclusive`) confirmed through the same mechanism.
Outcome `routed` only when every routing rule for the stage reads `active` and exactly one committee matches;
otherwise `undetermined` with a reason (`no_routing_rule_for_stage`, `routing_rule_not_confirmed`,
`no_matching_route`, `ambiguous_routes`).

### Guarantees (each one sentence, each with the test that fails if it breaks)

- **G1.** A rule of kind legal never reads `active` from any `proc_rules` function unless a recorded
  confirmation matching its current fingerprint and article resolves in the corpus to a non-fictitious legal
  version: `proc_rules/tests/test_citations.py::test_legal_rule_reads_to_confirm_unless_citation_resolves`
  (every legal rule of the shipped catalogue, YAML forced `active`) and
  `proc_rules/tests/test_citation_in_results.py::test_no_legal_result_reads_active_without_confirmation`.
- **G2.** A fictitious corpus version can never confirm a rule, neither at confirmation time nor at read time:
  `test_citations.py::test_fictitious_version_never_activates` (row inserted directly in the store),
  `proc_rules/tests/test_confirm.py::test_confirm_refused_on_fictitious_version`,
  `app/tests/test_cli_rules.py::test_confirm_rule_refused_on_fictitious_corpus`.
- **G3.** A value exactly on an article 50 bound returns no procedure while inclusiveness is not confirmed:
  `proc_rules/tests/test_procedure.py::test_value_on_bound_returns_no_procedure_while_inclusiveness_unconfirmed`
  (4 categories x 2 bounds, plus booleans present in the YAML but rule unconfirmed).
- **G4.** A confirmation is made only by a named person through the CLI: `test_confirm.py::test_machine_identity_is_refused`,
  `test_confirm.py::test_confirm_rule_is_called_only_from_the_cli` (static scan of `platform/`),
  `app/tests/test_cli_rules.py::test_no_http_route_confirms_a_rule`,
  `app/tests/test_cli_rules.py::test_confirm_rule_requires_attest_and_by`.
- **G5.** Changing any value of a confirmed rule in the catalogue voids its confirmation:
  `test_citations.py::test_changing_a_rule_value_voids_its_confirmation`.
- **G6.** An error while reading confirmations or the corpus makes a legal rule read `to_confirm`:
  `test_citations.py::test_unverifiable_citation_reads_to_confirm`.
- **G7.** Committee routing answers `undetermined` with a reason unless every routing rule for the stage is
  confirmed and exactly one committee matches: `proc_rules/tests/test_routing.py::test_routing_is_undetermined_*`
  (one per reason) and `::test_routing_routes_only_on_confirmed_unique_match`.
- **G8.** Contractual and internal rules keep their catalogue status:
  `test_citations.py::test_non_legal_rules_keep_catalogue_status`.
- **G9.** The shipped catalogue carries a citation on every legal rule, no legal rule is `active` in the YAML,
  and it has no catalogue problem: `proc_rules/tests/test_catalogue_shape.py::test_every_legal_rule_has_a_citation`,
  `::test_no_legal_rule_is_active_in_yaml`, `::test_shipped_catalogue_has_no_problem`.
- **G10.** Every result that states an active legal rule carries the article and version read, and a result
  of a rule that is not active carries no version and reads `to_confirm`: one test per function in
  `test_citation_in_results.py` (`get_deadline`, `deadline_for`, `days_left`, `legal_offer_validity`,
  `article_50_check`) and in `test_procedure.py::test_select_procedure_cites_*`,
  `test_routing.py::test_routed_result_cites_*`.
- **G11.** A confirmed `ceiling` never produces a legal date nor the period wording:
  `test_citation_in_results.py::test_ceiling_reading_gives_no_legal_date` and
  `proc_contracts/tests/test_stored_alerts_citation.py::test_confirmed_ceiling_shows_no_legal_date`.
- **G12.** `reading` accepts only `period`, `ceiling` or `to_confirm`; `null` or a misspelling is a catalogue
  problem, reads `to_confirm`, and refuses confirmation:
  `test_catalogue_shape.py::test_reading_null_is_a_problem`, `::test_reading_misspelt_is_a_problem`,
  `test_citations.py::test_invalid_reading_reads_to_confirm`, `test_confirm.py::test_confirm_refused_on_invalid_reading`.
- **G13.** The audit entry of a confirmation is derived from the stored row and can never name another person
  or time: `test_confirm.py::test_audit_failure_then_repair_completes_with_same_person_and_time`,
  `::test_storage_failure_stores_and_audits_nothing`,
  `::test_two_people_confirming_concurrently_give_two_rows_and_two_matching_entries`.
- **G14.** A stored alert never shows a legal reference or an `active` legal status that the rule no longer
  has at read time: `proc_contracts/tests/test_stored_alerts_citation.py::test_voided_confirmation_drops_stored_legal_reference`,
  `::test_voided_confirmation_demotes_stored_legal_status`.

Rejected alternatives, in one line each: confirmations in the YAML (puts a person's name in a public
repository and needs a write to the deployed data folder); an HTTP route for confirmation (opens a path for code
or an agent to confirm; the ruling asks for a command); letting the CLI write catalogue values (two sources of
truth: values change by a reviewed commit, the command only attests them); audit first, row second (a retry can
leave the audit naming another person than the row: the audit's finding).

## Work units

All paths are relative to the worktree root. Commands run from `platform/` in the venv provided by the
dispatcher (`~/.cache/afi-venvs/issue-73-rule-catalogue-confirmation`), PostgreSQL on `localhost:5461`, Redis
on `localhost:6391`. No unit installs anything or starts a service. No test uses real decree wording or AFI
data; invented corpus texts say so ("Phrase inventée pour un test."). No issue numbers in code or comments.
A test that points the catalogue at a temporary copy sets `RASSED_RULES_FILE` with `monkeypatch.setenv`,
calls `kernel.config.get_settings.cache_clear()`, and bumps the file's modification time with `os.utime`
after each rewrite.

### U1: Confirmation model and memory store

- **Module:** `platform/modules/proc_rules` (+ two shared files, append-only)
- **Depends on:** none
- **Files:**
  - `platform/modules/proc_rules/confirmations.py` (new)
  - `platform/modules/proc_rules/adapters/confirmations_memory.py` (new)
  - `platform/modules/proc_rules/tests/test_confirmation_store.py` (new)
  - `platform/kernel/config.py` (shared: append ONE line after `legal_store`, `:168`)
  - `platform/conftest.py` (shared: one env line after `LEGAL_STORE`, one autouse fixture beside the audit reset)
- **Change:**
  - `confirmations.py`: `class RuleConfirmation(BaseModel)`, frozen: `id: int | None = None`; `rule_id: str`
    (`^[a-z0-9_]{1,64}$`); `fingerprint: str` (`^[0-9a-f]{64}$`); `text_id: str` (`^[a-z0-9][a-z0-9-]{0,63}$`);
    `article: str` (1-32 chars); `version: str` (`^[a-z0-9][a-z0-9.-]{0,63}$`); `confirmed_by: str`
    (stripped, 2-120 chars); `confirmed_at: AwareDatetime`. `class ConfirmationStore(Protocol)`:
    `add(c) -> RuleConfirmation` (idempotent on `(rule_id, fingerprint, text_id, article, version,
    confirmed_by)`: returns the stored row); `list(rule_id: str | None = None) -> list[RuleConfirmation]`
    ordered by `id`. `store()` selects by `get_settings().rules_store`: memory singleton behind a lock, else a
    lazy import of `SqlConfirmationStore` from `adapters/confirmations_sql.py` (written by U3); plus
    `_reset_memory_store()`. Model: `proc_drafts/service.py:20-52`. No update or delete method.
  - `adapters/confirmations_memory.py`: `MemoryConfirmationStore`, ids from 1, a lock around `add`.
  - `kernel/config.py`: `rules_store: Literal["db", "memory"] = Field("db", validation_alias="RULES_STORE")`.
  - `platform/conftest.py`: `os.environ["RULES_STORE"] = "memory"` (comment "nor rule confirmations") and an
    autouse fixture calling `modules.proc_rules.confirmations._reset_memory_store()`.
- **Tests** (`test_confirmation_store.py`): `test_add_is_idempotent_for_the_same_person`,
  `test_two_people_give_two_rows`, `test_list_is_ordered_and_filters_by_rule`,
  `test_concurrent_adds_keep_distinct_ids` (two threads, barrier), `test_model_rejects_bad_fields` (blank
  `confirmed_by`, naive datetime, bad text id, version, fingerprint).
- **Done when:** `pytest modules/proc_rules/tests/test_confirmation_store.py kernel -rs` and `lint-imports` green.

### U2: Catalogue shape (citations, decree fields, fingerprint, reload)

- **Module:** `data/rassed/rules`, `platform/modules/proc_rules/adapters`
- **Depends on:** none
- **Files:**
  - `data/rassed/rules/rules_draft.yaml`
  - `platform/modules/proc_rules/adapters/yaml_catalogue.py`
  - `platform/modules/proc_rules/tests/test_catalogue_shape.py` (new)
- **Change:**
  - YAML. Keep every `source` string byte-identical (`test_eval_committed_sets.py:88` reads them). Put new keys
    **after** `days:` in each block and never add a nested key named `days` (`web/tests/rule-facts.test.ts`
    reads the first `days:` of each `- id:` block).
    - every `kind: legal` deadline gets `citation: {text: decree, article: "<key>"}` from its `source`: 51, 51,
      53, 58, 60, 72, 101, 101, 102, 103, 103, 104, 104 in file order;
    - `simplified_publicity_period`, `missing_documents_period`: `status: to_confirm`, comment
      `# a legal rule is active only through a recorded confirmation`;
    - `offer_validity_legal_120`: remove `article:` and `version:`; add `citation: {text: decree, article: null}`
      and `reading: to_confirm   # period (the decree sets 120 days) | ceiling (the decree caps what the tender documents set)`;
    - `simplified_procedure_thresholds`: add `id: article_50_thresholds`, `kind: legal`,
      `citation: {text: decree, article: "50"}`, `procedure_in_range: simplified`,
      `procedure_below_min: to_confirm`, `procedure_above_max: to_confirm`; keep `bounds_inclusive: to_confirm`
      with the comment `# once read: {lower: true|false, upper: true|false}`;
    - new top-level `committee_routing: []` with a comment giving the entry shape and saying that no competence
      threshold is held yet;
    - header comment: how a rule becomes active (fill values, commit, `rassed import-legal`,
      `rassed confirm-rule`).
  - `yaml_catalogue.py` (keep `normalize_status`, `status_flags`, existing properties, `deadline()`):
    - `get_catalogue()`: cached on `(rules_path, st_mtime_ns, st_size)` instead of a bare `lru_cache`, so an
      edited or re-pointed catalogue is reloaded.
    - `Catalogue.legal_rules() -> dict[str, dict]`: legal deadlines by id, the article 50 block by its `id`
      (default `"article_50_thresholds"` when absent, so in-memory test catalogues still work), each
      `committee_routing` entry by id; `ValueError` on a duplicate id. `Catalogue.rule(rule_id)`: any rule
      (deadline, article 50 block, routing entry, `late_penalty`), `KeyError` if unknown.
      `Catalogue.committee_routing -> list[dict]` (empty when absent).
    - `fingerprint(entry) -> str`: SHA-256 hex of `json.dumps({k: v for k, v in entry.items() if k != "status"},
      sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)`.
    - `pending_fields(entry) -> list[str]`: sorted dotted paths of decree fields (Approach, "What a citation
      is") whose value is not valid, plus any field whose value is the string `to_confirm`, excluding the
      top-level `status`; routes are checked as `routes.<i>.bounds_inclusive`.
    - `catalogue_problems(cat) -> list[str]`: `"<rule_id>: <path> = <value!r> is not valid"` for each pending
      decree field whose value is not the placeholder `to_confirm`; also `min >= max` in an article 50
      category or a route. It never raises.
    - `citation(entry) -> tuple[str | None, str | None]`: `(text, article)`; article stripped, `None` when blank.
- **Tests** (`test_catalogue_shape.py`): `test_every_legal_rule_has_a_citation`,
  `test_no_legal_rule_is_active_in_yaml`, `test_shipped_catalogue_has_no_problem` (G9),
  `test_citation_article_matches_source_string`, `test_fingerprint_ignores_status_only`,
  `test_pending_fields_of_shipped_rules` (`offer_validity_legal_120` -> `["reading"]`, its `null` article being
  reported by `citation`, not as a pending field; article 50 ->
  `["bounds_inclusive", "procedure_above_max", "procedure_below_min"]`),
  `test_reading_null_is_a_problem`, `test_reading_misspelt_is_a_problem` (G12; both also pending),
  `test_valid_reading_and_bounds_are_not_pending`, `test_duplicate_rule_id_is_refused`,
  `test_catalogue_reloads_when_the_file_changes`, `test_committee_routing_ships_empty`.
- **Done when:** `pytest modules/proc_rules app/evaluation -rs` green (existing tests pass unchanged, including
  `test_eval_committed_sets.py`) and, from `web/`, `npm test -- rule-facts` green.

### U3: SQL confirmation store and migration

- **Module:** `platform/modules/proc_rules` (+ the migration inventory)
- **Depends on:** U1 (model and protocol)
- **Files:**
  - `platform/modules/proc_rules/adapters/confirmations_sql.py` (new)
  - `platform/modules/proc_rules/migrations/proc_rules_0002_confirmations.py` (new)
  - `platform/modules/proc_rules/tests/test_confirmation_store_sql.py` (new)
  - `platform/kernel/tests/test_migrations_all.py` (add `"proc_rules": {"alembic_version", "rule_confirmations"}` to `EXPECTED_RELATIONS`, `:33-46`)
- **Change:** migration `proc_rules_0002` (`down_revision = "proc_rules_0001"`, model
  `proc_drafts_0002_drafts.py`): table `proc_rules.rule_confirmations` (`id` bigint identity PK; the model's
  fields as `text`/`timestamptz` NOT NULL; `recorded_at timestamptz default now()`; UNIQUE
  `(rule_id, fingerprint, text_id, article, version, confirmed_by)`; index on `rule_id`) and a trigger refusing
  UPDATE and DELETE (copy the corpus trigger of the `proc_legal` migration). `SqlConfirmationStore.add`:
  `INSERT ... ON CONFLICT DO NOTHING`, then select the row by the unique key.
- **Tests** (all `integration`-marked, unique rule ids per test): `test_sql_round_trip_and_idempotent`,
  `test_sql_two_people_give_two_rows`, `test_sql_refuses_update_and_delete`.
- **Done when:** `pytest modules/proc_rules/tests/test_confirmation_store_sql.py kernel/tests/test_migrations_all.py -rs`
  green against the provided PostgreSQL, and `lint-imports` green.

### U4: Citation state through the legal corpus

- **Module:** `platform/modules/proc_rules`
- **Depends on:** U1, U2
- **Files:**
  - `platform/modules/proc_rules/citations.py` (new)
  - `platform/modules/proc_rules/contract.py`
  - `platform/modules/proc_rules/tests/helpers.py` (new)
  - `platform/modules/proc_rules/tests/test_citations.py` (new)
- **Change:**
  - `citations.py`, `from modules.proc_legal import contract as legal`:
    - `Missing = Literal["citation_article_missing", "pending_fields", "not_confirmed",
      "confirmation_outdated", "not_in_corpus", "fictitious_version", "not_a_legal_text",
      "citation_unverifiable"]`.
    - `class CitationState(BaseModel)`: `rule_id`, `kind: RuleKind`, `catalogue_status: RuleStatus`,
      `status: RuleStatus` (effective), `text: str | None`, `article: str | None` (normalised with
      `legal.normalize_article_key`; invalid -> `None`), `reading: str | None` (`period`/`ceiling` when valid,
      else `None`), `pending_fields: list[str]`, `fingerprint: str`, `confirmation: RuleConfirmation | None`
      (the one used, else the latest seen), `version: str | None` and `effective_date: date | None` (set only
      when `status == "active"`), `missing: list[Missing]`.
    - `resolve(text_id, article, version) -> tuple[Literal["ok", "not_in_corpus", "fictitious_version",
      "not_a_legal_text"], ArticleLookup | None]` (rules in Approach).
    - `citation_state(rule_id, cat=None) -> CitationState` implementing "Effective status"; any exception from
      the store or `legal` -> `citation_unverifiable` (log the class name only). Non-legal rules:
      `status = normalize_status`, `missing = []`, `version = None`.
    - `effective_status(rule_id, cat=None) -> RuleStatus`; `clear_cache()`; caching as in Approach, only when
      `get_settings().rules_store == "db"`.
  - `contract.py`: export `CitationState`, `RuleConfirmation`, `citation_state`, `effective_status`.
  - `tests/helpers.py` (test-only; imports contracts and proc_rules internals only):
    `invented_corpus(articles, *, fictitious=False, label="legal", rank="decree") -> tuple[str, str]` importing
    an invented `LegalSource` through `legal.import_source` under a unique text id (`reel-test-<uuid8>`);
    `record(rule_id, cat, text_id, version, by="Agent de test")` adding a row with the current fingerprint to
    `store()`; `catalogue_with(rule_id, **changes)` returning an in-memory `Catalogue` copied from the real YAML
    with one rule changed; `write_catalogue(tmp_path, monkeypatch, data)` for tests that need the real loader.
- **Tests** (`test_citations.py`): `test_legal_rule_reads_to_confirm_unless_citation_resolves` (G1: every id of
  `legal_rules()`, YAML forced `active`; no row; row on an unknown text; on an absent version; on an absent
  article), `test_confirmed_rule_reads_active_with_version`, `test_fictitious_version_never_activates` (G2: the
  `fictif-decret-achats` fixture loaded with `legal.load_source_file` + `legal.import_source`),
  `test_guide_cannot_confirm_a_legal_rule`, `test_changing_a_rule_value_voids_its_confirmation` (G5),
  `test_pending_field_blocks_activation`, `test_invalid_reading_reads_to_confirm` (G12: `null` and a
  misspelling), `test_unverifiable_citation_reads_to_confirm` (G6), `test_inactive_catalogue_status_wins`,
  `test_non_legal_rules_keep_catalogue_status` (G8), `test_latest_matching_confirmation_is_used`.
- **Done when:** `pytest modules/proc_rules -rs` and `lint-imports` green.

### U5: Citation in every rule result, period or ceiling

- **Module:** `platform/modules/proc_rules`
- **Depends on:** U4
- **Files:**
  - `platform/modules/proc_rules/service.py`
  - `platform/modules/proc_rules/models.py`
  - `platform/modules/proc_rules/tests/test_rules.py`
  - `platform/modules/proc_rules/tests/test_citation_in_results.py` (new)
- **Change:**
  - `service.py`: a private `_state(rule_id, cat)` (from `citations.citation_state`) replaces the status reads
    of `j120_milestones`, `days_left`, `get_deadline` (hence `deadline_for`), `evaluation_target`,
    `article_50_check` (rule id from the block, default `article_50_thresholds`) and `health` (counts effective
    statuses; never raises). `late_penalty` and `alert_policy` keep their current code. For a legal rule, add
    `details["article"]` and `details["version"]` (from the state; both `None` unless `active`) to the results
    of `deadline_for`, `days_left`, `legal_offer_validity`, `article_50_check`; non-legal results are
    unchanged. `deadline_for` on a legal rule whose `reading` is `ceiling`: `value None`, flag
    `legal_ceiling_no_date`, formula without a period. `legal_offer_validity`: `citable = state.status ==
    "active" and state.reading == "period"`; flag `citation_missing` whenever not active (eval `calc.legal120.01`
    relies on it); when active with `period`: value = opening + days, flag `legal_reading:period`; when active
    with `ceiling`: `value None`, flag `legal_reading:ceiling`, `citable False`, formula "ceiling on the
    validity set by the tender documents; no legal date"; `details.reading`, `details.missing`; keep
    `details.contractual_rule_id`.
  - `models.py`: `DeadlineRule` gains `article: str | None = None`, `version: str | None = None`, filled by
    `get_deadline` only when the rule is legal and `active`.
  - `test_rules.py`: replace the parametrised `test_citable_only_when_active_with_article_and_version` (its YAML
    `article`/`version` rows no longer exist) by the tests below; leave the article 50 tests to U7.
- **Tests** (`test_citation_in_results.py`, confirmations made with `tests/helpers.py`):
  `test_no_legal_result_reads_active_without_confirmation` (G1, every legal status forced `active`),
  `test_get_deadline_cites_article_and_version_when_active`, `test_deadline_for_cites_*`, `test_days_left_cites_*`,
  `test_legal_offer_validity_cites_*`, `test_article_50_check_cites_*` (G10; each with its pair
  `..._carries_no_version_when_not_active`), `test_legal_offer_validity_citable_only_with_period`,
  `test_ceiling_reading_gives_no_legal_date` (G11: `legal_offer_validity` and `deadline_for` give `value None`,
  no `citable`, no "120" period wording in the formula), `test_non_legal_results_unchanged`.
- **Done when:** `pytest modules/proc_rules modules/proc_contracts modules/proc_drafts modules/proc_execution
  modules/proc_importers app/evaluation -rs` and `lint-imports` green.

### U6: Confirmation service, row first, audit derived and repaired

- **Module:** `platform/modules/proc_rules`
- **Depends on:** U1, U2, U4
- **Files:**
  - `platform/modules/proc_rules/confirm.py` (new)
  - `platform/modules/proc_rules/contract.py`
  - `platform/modules/proc_rules/tests/test_confirm.py` (new)
- **Change:** `confirm.py`, `from modules.audit import contract as audit`:
  - `class ConfirmationRefused(ValueError)` with `reason: str`.
  - `list_rule_states(cat=None) -> list[CitationState]`: every deadline in file order, then
    `article_50_thresholds`, each committee routing rule, then `late_penalty`.
  - `MACHINE_IDENTITIES = frozenset({"system", "agent", "model", "llm", "assistant", "claude", "rassed", "bot",
    "api", "auto", "automatic", "cron", "worker", "test"})`.
  - `confirm_rule(rule_id, text_id, version, confirmed_by, *, at=None, cat=None) -> tuple[RuleConfirmation,
    CitationState]`. Refusals, in order, as `ConfirmationRefused(reason)`: `unknown_rule`; `not_a_legal_rule`;
    `rule_inactive`; `citation_article_missing`; `pending_fields:<comma list>` (covers `reading` still
    `to_confirm`, `null` or misspelt); `confirmer_not_a_person` (stripped name shorter than 2 characters, or
    its lowercase form in `MACHINE_IDENTITIES`); then `resolve(...)` must be `ok` (`not_in_corpus`,
    `fictitious_version`, `not_a_legal_text`). Then: `row = store().add(...)` (an exception propagates; nothing
    stored, nothing audited); `citations.clear_cache()`; `repair_confirmation_audit(fresh_ids={row.id})` (an
    `audit` exception propagates; the row stays); return the row and the new `citation_state`.
  - `confirmation_event(row, repaired: bool) -> audit.AuditEvent` (rules in Approach, ruling 4;
    `sources=[SourceRef(kind="article", ref=f"{row.text_id} art. {row.article}", version=row.version),
    SourceRef(kind="rule", ref=row.rule_id)]`, `target=f"rule:{row.rule_id}"`, `module="proc_rules"`,
    `action="proc_rules.rule_confirmed"`, `actor_kind="user"`, `details={"confirmation_id", "fingerprint",
    "text_id", "article", "version", "repaired"}`, never a `name`/`note`/`comment` key).
  - `repair_confirmation_audit(fresh_ids=frozenset()) -> int`: for every stored row, in `id` order, whose key is
    not in `audit.existing_keys(keys)`, `audit.record(confirmation_event(row, repaired=row.id not in fresh_ids))`;
    returns the number written. Same pattern as `proc_contracts.service.repair_audit_trail` (`:679-700`).
  - `contract.py`: export `ConfirmationRefused`, `confirm_rule`, `list_rule_states`, `repair_confirmation_audit`.
- **Tests** (`test_confirm.py`): `test_confirmation_records_named_person_and_audit_event`,
  `test_machine_identity_is_refused` (parametrised, including blank and `"  Claude "`) (G4),
  `test_audit_failure_then_repair_completes_with_same_person_and_time` (G13: `audit.record` patched to raise
  `AuditWriteFailed` once; the row exists, no entry; after `repair_confirmation_audit()` one entry whose actor,
  `validation.by`, `validation.at` and `at` equal the row's, `details.repaired` true),
  `test_storage_failure_stores_and_audits_nothing` (G13: `store().add` patched to raise),
  `test_two_people_confirming_concurrently_give_two_rows_and_two_matching_entries` (G13: two threads behind a
  barrier, two persons; two rows, two entries, each entry's actor and time equal to its row; `citation_state`
  uses the higher id), `test_retry_by_the_same_person_is_one_row_one_entry`,
  `test_confirm_refused_on_fictitious_version` (G2), `test_confirm_refused_on_invalid_reading` (G12, `null` and
  misspelt), one `test_confirm_refused_<reason>` per other reason, `test_list_rule_states_covers_every_rule`
  (shipped catalogue: no legal rule `active`, `offer_validity_j120` active),
  `test_confirm_rule_is_called_only_from_the_cli` (G4: scan `platform/**/*.py` outside `tests/` directories for
  `confirm_rule(`; allowed files: `modules/proc_rules/confirm.py`, `app/cli.py`).
- **Done when:** `pytest modules/proc_rules modules/audit -rs` and `lint-imports` green.

### U7: Article 50 procedure selection

- **Module:** `platform/modules/proc_rules` (+ the evaluation set and its allowed tags)
- **Depends on:** U4; U5 (edits `service.py` and `test_rules.py` before); U6 (edits `contract.py` before)
- **Files:**
  - `platform/modules/proc_rules/procedure.py` (new)
  - `platform/modules/proc_rules/service.py` (delete `article_50_check` only)
  - `platform/modules/proc_rules/contract.py` (imports only)
  - `platform/modules/proc_rules/tests/test_procedure.py` (new)
  - `platform/modules/proc_rules/tests/test_rules.py` (delete the article 50 tests only)
  - `eval/rassed/calculation/rules.yaml` (items `calc.art50.02`, `.03`, `.05` only)
  - `platform/app/evaluation/models.py` (the `article_50_check` value tags, `:257-261`, only)
- **Change:**
  - `procedure.py`: move `article_50_check` (as U5 left it, with its citation details) from `service.py`;
    `estimated_ttc` accepts `int | Decimal | float`, compared as `Decimal(str(v))`; new zone
    `on_bound_to_confirm` as in Approach; the bound side follows `bounds_inclusive` only when
    `citation_state("article_50_thresholds")` reads `active`. `select_procedure(category, estimated_ttc,
    cat=None) -> RuleResult` (`rule_id="article_50_thresholds"`, `unit="procedure"`, `kind="legal"`, status =
    effective status, `details={"zone", "outcome", "reason", "article", "version"}`; outcomes `procedure` /
    `to_confirm_by_person` / `undetermined`; an invalid or placeholder procedure gives `undetermined` with
    reason `procedure_<zone>_not_in_catalogue`).
  - `contract.py`: import `article_50_check`, `select_procedure` from `procedure.py`; keep `__all__` complete.
  - Eval: `calc.art50.02` (works on `min`) -> `value: on_bound_to_confirm`, `details: {zone_if_exclusive:
    below_min, zone_if_inclusive: simplified_range}`; `.03` (works on `max`) -> `on_bound_to_confirm`,
    `{zone_if_exclusive: above_max, zone_if_inclusive: simplified_range}`; `.05` -> `on_bound_to_confirm`; keep
    `status: to_confirm` and `flags_include`. `models.py`: add `"on_bound_to_confirm"` to the allowed values.
- **Tests** (`test_procedure.py`; article 50 values read from the real YAML in the test, never retyped):
  `test_value_on_bound_returns_no_procedure_while_inclusiveness_unconfirmed` (G3),
  `test_bounds_follow_confirmed_inclusiveness` (lower exclusive/upper inclusive and the reverse),
  `test_strictly_inside_returns_simplified_with_rule_status`, `test_one_millime_inside_each_bound`,
  `test_min_minus_one_and_max_plus_one`, `test_outside_range_is_undetermined_until_catalogued`,
  `test_unknown_category_and_negative_value_are_refused`, `test_no_title_argument`,
  `test_select_procedure_cites_article_and_version_when_active`,
  `test_select_procedure_carries_no_version_when_not_active` (G10); the still-valid assertions of
  `test_rules.py:157-225` move here.
- **Done when:** `pytest modules/proc_rules app/evaluation -rs` green (calculation set 45/45) and
  `lint-imports` green.
- **Size:** seven files, kept as one unit: three of them are deletions or one-line edits (`service.py`,
  `test_rules.py`, `models.py`) and the eval edit is three items; the new logic is one file and its test.

### U8: Stored alerts re-checked at read time

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U2 (catalogue reload), U4 (`citation_state`, `effective_status`), U5 (`citable` needs
  `period`), U6 (`confirm_rule` in the tests)
- **Files:**
  - `platform/modules/proc_contracts/service.py`
  - `platform/modules/proc_contracts/tests/test_stored_alerts_citation.py` (new)
- **Change:** in `service.py`, a private `_current_view(alert: StoredAlert) -> StoredAlert` applied by
  `list_stored_alerts` (`:639-644`) to every alert and by `acknowledge_alert` to the alert it returns (rules in
  Approach, ruling 1). When the reference is dropped, rebuild `message` with
  `_message(alert.lot_label, alert.milestone, alert.level, alert.days_left, alert.due)` (a J120 alert has no
  note). Status words in `flags` are `active`, `to_confirm`, `inactive`. Nothing is written.
- **Tests** (`test_stored_alerts_citation.py`, in-memory repository, synthetic lots from `tests/helpers.py`,
  temporary catalogue as in the Work units preamble, invented non-fictitious corpus through
  `modules.proc_legal.contract.import_source`, confirmations through `modules.proc_rules.contract.confirm_rule`):
  `test_voided_confirmation_drops_stored_legal_reference` (G14: fill `citation.article` and `reading: period`
  for `offer_validity_legal_120`; confirm; `sync_alerts`; the stored J120 alert has the reference; change
  `days` in the catalogue; `list_stored_alerts` without syncing: no reference, no "jours légaux" in the
  message), `test_voided_confirmation_demotes_stored_legal_status` (G14: same with
  `control_commission_opinion` and an art. 72 alert: `rule_status` and flags go from `active` to `to_confirm`),
  `test_confirmed_ceiling_shows_no_legal_date` (G11: `reading: ceiling`, confirmed; after `sync_alerts`, no
  stored or listed alert carries a legal reference or "120 jours légaux"),
  `test_valid_confirmation_keeps_the_reference`.
- **Done when:** `pytest modules/proc_contracts modules/proc_drafts -rs` and `lint-imports` green.

### U9: CLI commands and documentation

- **Module:** `platform/app`, docs
- **Depends on:** U6
- **Files:**
  - `platform/app/cli.py` (shared: append three handlers and three `sub.add_parser` registrations only)
  - `platform/app/tests/test_cli_rules.py` (new)
  - `platform/modules/proc_rules/README.md` (new, French)
  - `README.md` (shared: append a short paragraph in the proc_rules module section only)
- **Change:**
  - `rules-status` (`--rule ID`, `--missing-only`): `state.model_dump_json()` per line, then one
    `{"problem": ...}` line per catalogue problem; exit 0; unknown `--rule` -> `Refusé : unknown_rule`, exit 2.
  - `confirm-rule RULE_ID --text-id T --version V --by NAME --attest` (all required; `--attest` help: "je
    confirme avoir lu cet article dans cette version"): prints the row JSON then the state JSON;
    `ConfirmationRefused` -> `Refusé : <reason>`, exit 2; an audit failure after the row is stored ->
    `Échec : <ClassName> ; confirmation enregistrée, lancer « rassed rules-audit-repair »`, exit 2; any other
    exception -> `Échec : <ClassName>`, exit 2 (never the message).
  - `rules-audit-repair`: prints `{"written": n}`, exit 0.
  - `modules/proc_rules/README.md`: effective-status rule, decree fields and their valid values, fingerprint and
    reload, the person's procedure (fill values, commit, import the corpus, confirm), row-first audit and
    repair, the 30-second visibility delay, period versus ceiling, article 50 and routing outcomes, the trust
    limit of `--by`. Root `README.md`: two or three lines pointing to it.
- **Tests** (`test_cli_rules.py`, `main([...])` + `capsys`): `test_rules_status_lists_every_rule_without_active_legal`,
  `test_rules_status_missing_only`, `test_confirm_rule_refused_on_fictitious_corpus` (G2),
  `test_confirm_rule_records_and_audits` (shipped catalogue, `missing_documents_period`, which cites article 60
  and has no pending field; an invented non-fictitious text with an article "60"; then `rules-status --rule
  missing_documents_period` shows `active` with the version, and `audit --target rule:missing_documents_period`
  shows the entry), `test_confirm_rule_requires_attest_and_by`, `test_confirm_rule_refuses_machine_identity`,
  `test_rules_audit_repair_writes_missing_entries`, `test_no_http_route_confirms_a_rule` (G4: every route of
  `app.api.app` under `/rules` is `GET /rules/penalty`; no path contains `confirm`).
- **Done when:** `pytest app/tests -rs` and `lint-imports` green.

### U10: Committee routing

- **Module:** `platform/modules/proc_rules`
- **Depends on:** U4; U7 (edits `contract.py` before)
- **Files:**
  - `platform/modules/proc_rules/routing.py` (new)
  - `platform/modules/proc_rules/contract.py` (imports only)
  - `platform/modules/proc_rules/tests/test_routing.py` (new)
- **Change:** `class CommitteeCase(BaseModel)`: `stage: str` (`^[a-z_]{1,32}$`), `category: str | None`,
  `estimated_ttc: Decimal` (>= 0). `route_committee(case, cat=None) -> RuleResult`
  (`rule_id="committee_routing"`, `unit="committee"`, `kind="legal"`, value committee id or `None`,
  `details={"outcome", "reason", "rules", "candidates", "article", "version"}`; when routed, status `active`
  and the article and version of the matching rule; otherwise status `to_confirm`, no version). A route
  matches when its `categories` is `null` or holds the category, and the value is inside its bounds on the
  sides given by its `bounds_inclusive` (valid by construction: an active rule has no pending field).
  `contract.py`: export `CommitteeCase`, `route_committee`.
- **Tests** (`test_routing.py`, in-memory catalogues, invented committee ids such as `committee_a`):
  `test_routing_is_undetermined_no_rule_for_stage` (shipped catalogue),
  `test_routing_is_undetermined_rule_not_confirmed`, `test_routing_is_undetermined_no_matching_route`,
  `test_routing_is_undetermined_ambiguous_routes`, `test_routing_is_undetermined_when_one_rule_of_the_stage_is_unconfirmed`,
  `test_routing_routes_only_on_confirmed_unique_match`, `test_routing_bounds_follow_inclusiveness`
  (each bound, both sides), `test_routed_result_cites_article_and_version` (G10).
- **Done when:** `pytest modules/proc_rules -rs` and `lint-imports` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency. U1: store files, `kernel/config.py`, `conftest.py`. U2: YAML, `yaml_catalogue.py`. No shared file |
| 2 | U3, U4 | U3 needs U1; U4 needs U1, U2. U3: SQL adapter, migration, `test_migrations_all.py`. U4: `citations.py`, `contract.py`, test helpers. No shared file |
| 3 | U5, U6 | Both need U4. U5: `service.py`, `models.py`, `test_rules.py`. U6: `confirm.py`, `contract.py`. No shared file |
| 4 | U7, U8, U9 | U7 needs U4-U6 (`service.py`, `contract.py`, `test_rules.py` after them); U8 needs U2, U4-U6, touches `proc_contracts` only; U9 needs U6, touches `app/` and READMEs. No shared file |
| 5 | U10 | Needs U4; edits `contract.py` after U7 |

## Rebase step R1 (dispatcher, after #50 reaches main)

The opening-checklist branch (#50) is about to be its own pull request. Once it is on main and this branch is
rebased onto it, the dispatcher sends one implementer to change the two assertions of
`platform/modules/proc_drafts/tests/test_opening_drafts.py` that pin `missing_documents_period` as active
against the real catalogue (`:364` status `active`, `:367` the active label on that branch) to the status the
catalogue then gives (`to_confirm`, and its label), and nothing else; gate: `pytest modules/proc_drafts -rs`.
The pull request of this issue states this step. No unit can do it now: the file is not in this base.

## Test strategy

Three points of truth: the ruling and this plan (G1-G14), the named tests, the code. Every guarantee has a test
that fails if the rule is broken, written against behaviour (statuses read through public functions, rows and
audit entries observed, stored alerts read through `list_stored_alerts`), not against private helpers.
Boundary tests: every article 50 bound (4 categories x 2), one millime inside each bound, `min - 1`/`max + 1`,
each routing bound on both sides, a one-value catalogue change, a stale fingerprint, `reading` `null` and
misspelt, two concurrent confirmers.

Commands, from `platform/`: `lint-imports`; `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` (the status change crosses
proc_contracts, proc_drafts, proc_execution, proc_importers, insights and the evaluation sets); from `web/`:
`npm test` (rule-facts reads the YAML). SQL tests are `integration`-marked and run on the fresh database the
conftest migrates. No test needs AFI data; none is skipped.

Not covered deterministically: the 30-second visibility of a confirmation in another process (documented).

## Edge cases

- Empty corpus and fictitious-only corpus: every legal rule `to_confirm`.
- A confirmation whose version is later superseded by a newer imported version: the rule keeps citing the
  version read (explicit `version=` lookup); a person re-confirms to cite the newer one.
- Same person retrying: one row, one entry. Two persons: two rows, two entries; the higher `id` is effective.
- Row stored, audit write failed: the rule reads `active` (the row is the fact) and the entry is completed by
  the next `confirm-rule` or `rules-audit-repair`, with the row's person and time.
- A catalogue article written "Art. 50" or "50 bis": normalised with `legal.normalize_article_key`; invalid ->
  `citation_article_missing`.
- A legal rule with YAML `status: inactive_until_...`: stays `inactive` even when confirmed.
- `days: null` legal rules: `deadline_for` still returns `value None` + `no_uniform_period`, status `to_confirm`.
- `reading: ceiling` confirmed: active, cited, no date; `reading` `null` or misspelt: pending, a catalogue
  problem, confirmation refused.
- Article 50 value given as float `200000.0`, `Decimal("200000.000")` or int: all on the bound.
- Two routing rules for one stage, one confirmed and one not: `undetermined` (`routing_rule_not_confirmed`).
- A stored J120 alert written while the rule was active, read after the catalogue changed: no legal reference.
- DB store unreachable or `rule_confirmations` absent (unmigrated database): `citation_unverifiable`, rules
  read `to_confirm`, `health` does not raise.

## Project rules

- **Numbers from code.** Thresholds, days and bounds come from the YAML; effective status from code; the
  confirmation is a person's attestation. No model call anywhere in this change (no `inference` import).
- **Humans decide.** Only a named person confirms, through a CLI command requiring `--by` and `--attest`;
  machine identities are refused; no HTTP route, agent tool or event handler calls `confirm_rule` (static
  test). Each confirmation's audit entry carries the person as `Validation` (BF18), derived from the row.
- **Data protection.** The confirmer's name is stored in the platform database and the audit trail only,
  never in git and never sent to a model. No confidential tender data is involved.
- **Citations.** Every result stating an active legal rule carries the article and the version read (G10);
  labels (`kind`) unchanged; the offer-validity rule records `reading: period | ceiling`, and a ceiling is
  never shown as a period (G11).
- **Languages.** CLI messages in French (existing convention); no new screen text in this run.
- **Module boundaries.** `proc_rules -> proc_legal.contract`, `proc_rules -> audit.contract`,
  `proc_contracts -> proc_rules.contract` (existing); no cycle; tests import other modules through contracts.

## Interaction surface

- **Status consumers that ask `proc_rules` each time** (unchanged code, changed values):
  `proc_contracts/service.py:482-486` (legal J120 reference only after a real confirmation with `period`),
  `:508-510` (art. 72 alert still fires, status `to_confirm`), `proc_drafts/service.py:209-245`,
  `proc_execution/service.py:108-112`, `proc_importers/adapters/tracking_xlsx.py:167,279`,
  `insights/projection.py:34` (no new status value), `app/cli.py:112`, web `alerts/page.tsx:123`. The status
  set stays `active | to_confirm | inactive`.
- **Stored alerts** (`proc_contracts/service.py:639-644`, served by `adapters/http.py:139-142`, `app/cli.py:63-67`,
  `proc_drafts/service.py:217-232`): re-checked at read time by U8. Audit entries already written for alert
  history keep what was true when written.
- **The two unversioned active legal rules** (`simplified_publicity_period`, `missing_documents_period`) now
  read `to_confirm`. No alert is built from either and no date disappears (`days: null`); eval
  `calc.deadline.04` has no status expectation; `health()` shows two more `to_confirm`. On the
  opening-checklist branch (#50, unmerged), the printed status of `missing_documents_period` becomes
  "à confirmer" and two assertions of `test_opening_drafts.py` (`:364`, `:367`) that pin it as active **fail**
  once combined with this branch: rebase step R1.
- **`article_50_check`**: no production caller; eval items `.02/.03/.05` and the allowed tags change in U7.
- **`legal_offer_validity`**: `value` is `None` for a confirmed ceiling; its only caller builds the reference
  only when `citable` (`proc_contracts/service.py:482-486`), so `None` never reaches a `LegalReference.due`.
- **Module boundaries:** new imports `proc_rules -> proc_legal.contract` and `-> audit.contract`, allowed by
  the independence contract (`pyproject.toml:61-75`).
- **Schema:** new table `proc_rules.rule_confirmations` (`proc_rules_0002`), append-only trigger, inventory in
  `kernel/tests/test_migrations_all.py`.
- **Roles:** no route added; `app/access.py`, `app/api.py`, `app/tests/test_access.py` untouched. The CLI has
  no identity check (as `record-step`).
- **Events and jobs:** none emitted; the daily alert sync reads statuses through the same functions.
- **Screens:** no web file edited. The legal J120 date can appear on the alerts page only after a confirmation
  with `period`.
- **Shared files** (append-only): `platform/kernel/config.py` (U1), `platform/conftest.py` (U1),
  `platform/kernel/tests/test_migrations_all.py` (U3, one entry), `platform/app/cli.py` (U9), `README.md` (U9).

## Risks and open questions

- No `BLOCKING` question. The ruling settles scope; the decision-maker's rulings 1-8 after the audit are
  applied here.
- Open blocker issue: **#48 is open** (built on the base branch, not merged). This plan assumes its contract as
  at `11a9141`: `get_article(text_id, article, version=None, at=None) -> ArticleLookup | None` with
  `fictitious`, `label`, `rank`, `version`, `effective_date`; `import_source`, `load_source_file`,
  `LegalSource`, `SourceArticle`, `normalize_article_key`; `LEGAL_STORE=memory` in tests.
- **#50 (opening checklist) merge order:** rebase step R1 is owed by the dispatcher once #50 is on main; the
  pull request says so.
- Non-blocking, owed by a person (not this run): the decree fields (offer-validity article and reading, article
  50 inclusiveness and outside-range procedures), the committee competence rules, then the confirmations.
- Non-blocking: `--by` is trusted text (no CLI authentication), as for every existing CLI command.
- Non-blocking follow-ups (new issues): web wording for a confirmed ceiling ("plafond légal", ruling 3); the
  opening checklist printing `DeadlineRule.version` for an active legal rule instead of "version not held"; a
  listing flag when a newer corpus version than the confirmed one exists; a withdrawal command for a mistaken
  confirmation (today: change the catalogue value, which voids it, or confirm another version).

## Verification

1. From `platform/`: `lint-imports`; `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`. From `web/`: `npm test`.
2. Real path (local stack, DB store): `rassed rules-status` lists every rule and no legal rule is `active`;
   `rassed confirm-rule article_50_thresholds --text-id fictif-decret-achats --version v1 --by "<a person>" --attest`
   -> `Refusé : pending_fields:...`; after `rassed import-legal --fictitious <the proc_legal fixtures>`, a
   confirmation of a rule whose article the fixtures do not hold -> `Refusé : not_in_corpus`; `rassed audit
   --target rule:<id>` shows nothing for refused attempts; `rassed rules-audit-repair` prints `{"written": 0}`.
   The fictitious refusal is proven by the G2 tests. `GET /health` reports the proc_rules counts.
3. Regression after merge: a legal rule reported `active` without a confirmation row; a J120 alert (computed or
   stored) carrying a legal reference while no valid `period` confirmation exists; a confirmation row without
   an audit entry after `rules-audit-repair`; the calculation set below 45/45.

## Out of scope

- Confirming or activating any rule (nobody holds the consolidated decree).
- Writing committee competence thresholds or procedure names the repository does not hold.
- Web screens or wording (ceiling label is a follow-up); HTTP routes for rules.
- Changing other consumers to display versions (follow-ups above).
- Evaluation sets beyond the three article 50 items whose expectation the ruling changes.

## Design review

Round 1 on Codex (`gpt-6.1-sol`, effort `max`), read-only, on commit `419c327`. No second round (both verdicts
SOUND WITH FIXES). Rulings 1-8 from the decision-maker are binding and applied.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - Stored alerts bypass effective status (audit and red team, major): `list_stored_alerts` served the stored
    reference and status. New unit U8 re-checks at read time and rebuilds the message; G14 with two named tests
    (ruling 1). Catalogue reload on file change added to U2 so a voided confirmation shows without a restart.
  - Active results lose their citation (both, major): `deadline_for`, `days_left`, `select_procedure` did not
    carry the version. Approach "Citation in every result", U5 (per-function tests), U7, U10; G10 (ruling 2).
  - Ceiling shown as a period (both, major): `citable` now requires `reading == "period"`; a ceiling gives no
    date anywhere (`legal_offer_validity`, `deadline_for`); G11 tested in `proc_rules` and `proc_contracts`;
    web wording named as a follow-up, no web file edited (ruling 3).
  - Audit and confirmation can disagree after a retry (both, major): order reversed to row first, audit entry
    derived from the row with a key from the row's id, repair from stored rows, uniqueness includes the
    confirmer; G13 with the three named tests; BF18 reasoning recorded in Approach (ruling 4).
  - Migration inventory missing (audit, major): `kernel/tests/test_migrations_all.py` joins U3, the unit that
    adds the migration (ruling 5).
  - Null or misspelt `reading` (red team, major): decree fields have closed value sets; invalid values are
    catalogue problems, pending at read time, refused at confirmation; G12 with named tests for `null` and a
    misspelling (ruling 6).
  - Opening-checklist claim wrong (audit, minor): Current state and Interaction surface corrected; rebase step
    R1 added for the dispatcher (ruling 7).
  - Unit sizes (audit, major): old U1 split into U1 (model, memory store) and U3 (SQL, migration); old U3 split
    into U4 (citation state) and U5 (results); routing moved out of article 50 into U10. U7 keeps seven files,
    justified in its Size line (three trivial edits). Waves re-derived: five waves (ruling 8).
- **Raised and rejected:** none.
- **Could not be checked:** Codex could not run the unbuilt units, the migration or the full suites; it ran
  `lint-imports` (green) and in-memory probes of the existing readers.
