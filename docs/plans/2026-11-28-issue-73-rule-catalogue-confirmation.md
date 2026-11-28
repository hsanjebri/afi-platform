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
  `MISSING_DOCUMENTS_RULE`, `_rule_item` copies `{rule_id, kind, status, source, due}`; its tests copy the held
  status: `test_opening_drafts.py:193-198`).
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
repository's convention). `proc_rules` owns rule status, and every consumer already reads status from
`proc_rules` only, so the ruling applies everywhere without touching a consumer. `proc_legal` stays ignorant of
rules: putting the check there would need `proc_legal -> proc_rules` and invert ownership. Direction after the
change: `proc_contracts`/`proc_execution`/`proc_importers`/`app` -> `proc_rules` -> `proc_legal`, `audit`;
`proc_legal` -> `retrieval`; neither imports `proc_rules`, so there is no cycle. `lint-imports` must stay green.

### What a citation is

- The **catalogue** (YAML, reviewed in git, public) holds what is cited: each legal rule gets
  `citation: {text: decree, article: "<key>"}`. `text` names a key of `source_texts`; `article` is taken from
  the existing `source` string (Art. 51 -> "51", ...), `null` where no article is known
  (`offer_validity_legal_120`). Values only the decree can settle are written as the literal `to_confirm` and
  count as **pending fields**.
- The **confirmation** (database, `proc_rules.rule_confirmations`, append-only) holds what was read and by
  whom: `rule_id`, the rule's `fingerprint`, `text_id` (the corpus id the person imported), `article`
  (normalised), `version`, `confirmed_by`, `confirmed_at`. The person's name never goes to git (public
  repository) and never to a model.
- The **fingerprint** is the SHA-256 of the canonical JSON of the rule's catalogue entry without its `status`
  key. A confirmation covers exactly the values that were read: editing any value of the rule (days, bounds,
  article, reading) voids it until a person confirms again.

### Effective status (the core rule)

`effective_status(rule)`:

- not `kind: legal` -> `normalize_status(yaml status)`, unchanged behaviour;
- legal and YAML status `inactive*` -> `inactive`;
- legal -> `active` **iff** all hold: the citation names an article; no pending field; the latest confirmation
  of the rule whose fingerprint equals the current fingerprint and whose article equals the catalogue article
  exists; and `legal.get_article(text_id, article, version=version)` returns a lookup with
  `fictitious is False`, `label == "legal"` and `rank in {"law", "decree", "order"}`;
- legal otherwise -> `to_confirm`, with the reasons listed in `CitationState.missing`.

The YAML `status: active` no longer activates a legal rule. The two unversioned active legal rules are set to
`to_confirm` in the YAML so the file says what the code does. Any exception while reading confirmations or the
corpus reads `to_confirm` with reason `citation_unverifiable` (fail closed).

Caching: with `RULES_STORE=db` the confirmation snapshot is cached in-process for 30 seconds and positive
corpus resolutions for the process lifetime (corpus versions are immutable); negative resolutions are never
cached; with `RULES_STORE=memory` (tests) nothing is cached. `confirm_rule` clears the cache of its own process;
another process (the API) sees a new confirmation within 30 seconds.

### Commands (no HTTP route, no agent tool)

- `rassed rules-status [--rule ID] [--missing-only]`: one JSON line per rule (every deadline, the article 50
  block, each committee routing rule, `late_penalty`): id, kind, catalogue status, effective status, citation,
  pending fields, latest confirmation, `missing` reasons. Read-only.
- `rassed confirm-rule RULE_ID --text-id T --version V --by "<person>" --attest`: checked against the
  catalogue and the corpus, audited, then stored. Refusals print `Refusé : <reason>` and exit 2.

### Article 50

- `article_50_check(category, estimated_ttc)` keeps its three zones strictly inside and outside the range. A
  value exactly on `min` or `max` returns the new zone `on_bound_to_confirm` (flag
  `at_boundary_inclusivity_to_confirm`, `details.zone_if_inclusive`, `details.zone_if_exclusive`) **unless**
  the article 50 rule is effectively `active` and `bounds_inclusive` is `{lower: bool, upper: bool}`, in which
  case the bound falls on the confirmed side.
- `select_procedure(category, estimated_ttc)`: `simplified_range` -> the catalogue's `procedure_in_range`
  (`simplified`, the block's own name); `below_min` / `above_max` -> the catalogue's `procedure_below_min` /
  `procedure_above_max` when filled (shipped as `to_confirm`, so today: `undetermined`);
  `on_bound_to_confirm` -> `value None`, outcome `to_confirm_by_person`. The result carries the effective
  status of the article 50 rule (`to_confirm` today). Category is an explicit argument; there is no title
  argument (`never_decide_from_title_only`).

### Committee routing

`route_committee(CommitteeCase(stage, category, estimated_ttc))` over a new catalogue list
`committee_routing`, shipped **empty**: nothing in the repository holds a committee competence threshold, so
none is written. Each future entry is a legal rule (id, kind, source, citation, status, stage, routes with
`committee`, `categories`, `min_ttc`, `max_ttc`, `bounds_inclusive`) confirmed through the same mechanism.
Outcome `routed` only when every routing rule for the stage is effectively active and exactly one committee
matches; otherwise `undetermined` with a reason (`no_routing_rule_for_stage`, `routing_rule_not_confirmed`,
`no_matching_route`, `ambiguous_routes`, `on_bound_inclusivity_unconfirmed`).

### Guarantees (each one sentence, each with the test that fails if it breaks)

- **G1.** A rule of kind legal never reads `active` from any `proc_rules` function unless a recorded
  confirmation matching its current fingerprint and article resolves in the corpus to a non-fictitious legal
  version: `proc_rules/tests/test_citations.py::test_legal_rule_reads_to_confirm_unless_citation_resolves`
  (every legal rule of the shipped catalogue, YAML forced `active`) and
  `proc_rules/tests/test_rules.py::test_no_legal_result_reads_active_without_confirmation` (through
  `get_deadline`, `deadline_for`, `legal_offer_validity`, `article_50_check`).
- **G2.** A fictitious corpus version can never confirm a rule, neither at confirmation time nor at read time:
  `test_citations.py::test_fictitious_version_never_activates` (confirmation inserted directly in the store),
  `proc_rules/tests/test_confirm.py::test_confirm_refused_on_fictitious_version`,
  `app/tests/test_cli_rules.py::test_confirm_rule_refused_on_fictitious_corpus`.
- **G3.** A value exactly on an article 50 bound returns no procedure while inclusiveness is not confirmed
  (unconfirmed rule, or `bounds_inclusive` not two booleans):
  `proc_rules/tests/test_procedure.py::test_value_on_bound_returns_no_procedure_while_inclusiveness_unconfirmed`
  (4 categories x 2 bounds, plus booleans present in YAML but rule unconfirmed).
- **G4.** A confirmation is made only by a named person through the CLI, and is stored only after its audit
  event is recorded: `test_confirm.py::test_confirmation_records_named_person_and_audit_event`,
  `test_confirm.py::test_machine_identity_is_refused`, `test_confirm.py::test_audit_failure_stores_nothing`,
  `test_confirm.py::test_confirm_rule_is_called_only_from_the_cli` (static scan of `platform/`),
  `app/tests/test_cli_rules.py::test_no_http_route_confirms_a_rule`.
- **G5.** Changing any value of a confirmed rule in the catalogue voids its confirmation:
  `test_citations.py::test_changing_a_rule_value_voids_its_confirmation`.
- **G6.** An error while reading confirmations or the corpus makes a legal rule read `to_confirm`, never
  `active`: `test_citations.py::test_unverifiable_citation_reads_to_confirm`.
- **G7.** Committee routing answers `undetermined` with a reason unless every routing rule for the stage is
  confirmed and exactly one committee matches: `test_procedure.py::test_routing_is_undetermined_*` (one test
  per reason) and `test_procedure.py::test_routing_routes_only_on_confirmed_unique_match`.
- **G8.** Contractual and internal rules keep their catalogue status:
  `test_citations.py::test_non_legal_rules_keep_catalogue_status` (`offer_validity_j120` active,
  `evaluation_target` inactive, `late_penalty` active).
- **G9.** The shipped catalogue carries a citation on every legal rule and no legal rule is `active` in YAML:
  `proc_rules/tests/test_catalogue_shape.py::test_every_legal_rule_has_a_citation`,
  `::test_no_legal_rule_is_active_in_yaml`.
- **G10.** The legal J120 reference is citable only when the offer-validity rule is effectively active, and
  then carries the confirmed article and version and the reading:
  `test_rules.py::test_legal_offer_validity_citable_only_once_confirmed`.

Rejected alternatives, in one line each: confirmations in the YAML (puts a person's name in a public repository
and needs a write to the deployed data folder); an HTTP route for confirmation (opens a path for code or an
agent to confirm; the ruling asks for a command); letting the CLI write catalogue values (two sources of truth:
values are changed by a reviewed commit, the command only attests them).

## Work units

All paths below are relative to the worktree root unless absolute. Commands run from `platform/` in the venv
provided by the dispatcher (`~/.cache/afi-venvs/issue-73-rule-catalogue-confirmation`), PostgreSQL on
`localhost:5461`, Redis on `localhost:6391`. No unit installs anything or starts a service. No test uses real
decree wording or AFI data; invented corpus texts say so in their wording ("Phrase inventée pour un test").
No issue numbers in code or comments.

### U1: Confirmation store

- **Module:** `platform/modules/proc_rules` (+ two shared files, append-only)
- **Depends on:** none
- **Files:**
  - `platform/modules/proc_rules/confirmations.py` (new)
  - `platform/modules/proc_rules/adapters/confirmations_memory.py` (new)
  - `platform/modules/proc_rules/adapters/confirmations_sql.py` (new)
  - `platform/modules/proc_rules/migrations/proc_rules_0002_confirmations.py` (new)
  - `platform/modules/proc_rules/tests/test_confirmation_store.py` (new)
  - `platform/kernel/config.py` (shared: append ONE line after `legal_store` at `:168`)
  - `platform/conftest.py` (shared: append one env line after `LEGAL_STORE` and one autouse fixture)
- **Change:**
  - `confirmations.py`: `class RuleConfirmation(BaseModel)`, frozen: `id: int | None = None`;
    `rule_id: str` (`^[a-z0-9_]{1,64}$`); `fingerprint: str` (`^[0-9a-f]{64}$`); `text_id: str`
    (`^[a-z0-9][a-z0-9-]{0,63}$`, same as proc_legal); `article: str` (1-32 chars); `version: str`
    (`^[a-z0-9][a-z0-9.-]{0,63}$`); `confirmed_by: str` (stripped, 2-120 chars); `confirmed_at: AwareDatetime`.
    `class ConfirmationStore(Protocol)`: `add(c) -> RuleConfirmation` (idempotent on
    `(rule_id, fingerprint, text_id, article, version)`: returns the stored row, first confirmer kept);
    `list(rule_id: str | None = None) -> list[RuleConfirmation]` ordered by `id` ascending. `store()` selects
    by `get_settings().rules_store` (memory singleton behind a lock, else `SqlConfirmationStore()`),
    `_reset_memory_store()`, copied from `proc_drafts/service.py:20-52`. No update or delete method.
  - `adapters/confirmations_memory.py`: `MemoryConfirmationStore`, ids from 1.
  - `adapters/confirmations_sql.py` + migration `proc_rules_0002` (`down_revision = "proc_rules_0001"`, model
    `proc_drafts_0002_drafts.py`): table `proc_rules.rule_confirmations` (`id` bigint identity PK, the fields
    above as `text`/`timestamptz` NOT NULL, `recorded_at timestamptz default now()`, UNIQUE
    `(rule_id, fingerprint, text_id, article, version)`), index on `rule_id`, and a trigger refusing UPDATE and
    DELETE (copy the corpus trigger of `proc_legal`'s migration). `add` uses
    `INSERT ... ON CONFLICT DO NOTHING` then selects the row.
  - `kernel/config.py`: `rules_store: Literal["db", "memory"] = Field("db", validation_alias="RULES_STORE")`.
  - `platform/conftest.py`: `os.environ["RULES_STORE"] = "memory"` (comment "nor rule confirmations") and an
    autouse fixture calling `modules.proc_rules.confirmations._reset_memory_store()` beside the audit reset.
- **Tests** (`test_confirmation_store.py`): `test_memory_add_is_idempotent_and_ordered`,
  `test_memory_list_filters_by_rule`, `test_model_rejects_bad_fields` (blank `confirmed_by`, naive datetime,
  bad text id/version/fingerprint); integration-marked `test_sql_store_round_trip_and_idempotent` and
  `test_sql_store_refuses_update_and_delete` (unique rule ids per test, uuid suffix).
- **Done when:** `pytest modules/proc_rules/tests/test_confirmation_store.py kernel -rs` and `lint-imports` green.

### U2: Catalogue shape (citations, pending fields, fingerprint)

- **Module:** `data/rassed/rules`, `platform/modules/proc_rules/adapters`
- **Depends on:** none
- **Files:**
  - `data/rassed/rules/rules_draft.yaml`
  - `platform/modules/proc_rules/adapters/yaml_catalogue.py`
  - `platform/modules/proc_rules/tests/test_catalogue_shape.py` (new)
- **Change:**
  - YAML (keep every `source` string byte-identical: `test_eval_committed_sets.py:88` reads them; put new keys
    **after** `days:` in each block and never add a nested key named `days`: `web/tests/rule-facts.test.ts`
    reads the first `days:` of each `- id:` block):
    - every `kind: legal` deadline gets `citation: {text: decree, article: "<key>"}` from its `source`:
      51, 51, 53, 58, 60, 72, 101, 101, 102, 103, 103, 104, 104 in file order;
    - `simplified_publicity_period` and `missing_documents_period`: `status: to_confirm` with the comment
      `# a legal rule is active only through a recorded confirmation`;
    - `offer_validity_legal_120`: remove `article:` and `version:`, add `citation: {text: decree, article: null}`
      and `reading: to_confirm   # period (the decree sets 120 days) | ceiling (the decree caps what the tender documents set)`;
    - `simplified_procedure_thresholds`: add `id: article_50_thresholds`, `kind: legal`,
      `citation: {text: decree, article: "50"}`, `procedure_in_range: simplified`,
      `procedure_below_min: to_confirm`, `procedure_above_max: to_confirm`; keep `bounds_inclusive: to_confirm`
      with the comment `# once read: {lower: true|false, upper: true|false}`;
    - new top-level `committee_routing: []` preceded by a comment giving the entry shape (id, kind: legal,
      source, citation, status, stage, routes: committee, categories or null, min_ttc, max_ttc,
      bounds_inclusive {lower, upper}) and saying that no competence threshold is held yet;
    - header comment: how a rule becomes active (fill values, commit, `rassed import-legal`,
      `rassed confirm-rule`).
  - `yaml_catalogue.py` (keep `normalize_status`, `status_flags`, existing properties and `deadline()`):
    - `Catalogue.legal_rules() -> dict[str, dict]`: legal deadlines by id, the article 50 block by its `id`
      (default `"article_50_thresholds"` when absent, so in-memory test catalogues still work), each
      `committee_routing` entry by id; `ValueError` on a duplicate id. `Catalogue.rule(rule_id)` looks up any
      rule (deadline, article 50 block, routing entry, or `late_penalty`); `KeyError` if unknown.
      `Catalogue.committee_routing -> list[dict]` (empty when absent).
    - `fingerprint(entry) -> str`: SHA-256 hex of `json.dumps({k: v for k, v in entry.items() if k != "status"},
      sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)`.
    - `pending_fields(entry) -> list[str]`: dotted paths whose value is exactly the string `"to_confirm"`,
      excluding the top-level `status`, sorted.
    - `citation(entry) -> tuple[str | None, str | None]`: `(text, article)` from `citation`, both `None` when
      absent; article stripped, `None` when blank.
    - Load-time validation of the article 50 block: each category has numeric `min < max`; `bounds_inclusive`
      is `"to_confirm"` or a mapping with boolean `lower` and `upper`; otherwise `ValueError` naming the key.
- **Tests** (`test_catalogue_shape.py`, real YAML): `test_every_legal_rule_has_a_citation` (G9; text is a
  `source_texts` key; article present except `offer_validity_legal_120`),
  `test_no_legal_rule_is_active_in_yaml` (G9), `test_citation_article_matches_source_string` (for every legal
  deadline, `f"Art. {article}"` is in `source`), `test_fingerprint_ignores_status_only`,
  `test_pending_fields_lists_nested_placeholders` (`offer_validity_legal_120` -> `["reading"]`; article 50 ->
  `bounds_inclusive`, `procedure_above_max`, `procedure_below_min`), `test_duplicate_rule_id_is_refused`,
  `test_bad_bounds_inclusive_is_refused`, `test_committee_routing_ships_empty`.
- **Done when:** `pytest modules/proc_rules app/evaluation -rs` green (existing tests unchanged and passing,
  including `test_eval_committed_sets.py`) and, from `web/`, `npm test -- rule-facts` green.

### U3: Effective status through the legal corpus

- **Module:** `platform/modules/proc_rules`
- **Depends on:** U1 (store, `RuleConfirmation`), U2 (`legal_rules`, `fingerprint`, `pending_fields`, `citation`)
- **Files:**
  - `platform/modules/proc_rules/citations.py` (new)
  - `platform/modules/proc_rules/service.py`
  - `platform/modules/proc_rules/models.py`
  - `platform/modules/proc_rules/contract.py`
  - `platform/modules/proc_rules/tests/helpers.py` (new)
  - `platform/modules/proc_rules/tests/test_citations.py` (new)
  - `platform/modules/proc_rules/tests/test_rules.py`
- **Change:**
  - `citations.py`, `from modules.proc_legal import contract as legal`:
    - `Missing = Literal["citation_article_missing", "pending_fields", "not_confirmed",
      "confirmation_outdated", "not_in_corpus", "fictitious_version", "not_a_legal_text",
      "citation_unverifiable"]`.
    - `class CitationState(BaseModel)`: `rule_id`, `kind: RuleKind`, `catalogue_status: RuleStatus`,
      `status: RuleStatus` (effective), `text: str | None`, `article: str | None` (normalised with
      `legal.normalize_article_key`), `pending_fields: list[str]`, `fingerprint: str`,
      `confirmation: RuleConfirmation | None` (the one used, or the latest seen), `version: str | None` and
      `effective_date: date | None` (set only when `status == "active"`), `missing: list[Missing]`.
    - `resolve(text_id, article, version) -> tuple[Literal["ok", "not_in_corpus", "fictitious_version",
      "not_a_legal_text"], ArticleLookup | None]`: `legal.get_article(text_id, article, version=version)`;
      `None` -> not_in_corpus; `fictitious` -> fictitious_version; `label != "legal"` or
      `rank not in {"law", "decree", "order"}` -> not_a_legal_text.
    - `citation_state(rule_id, cat=None) -> CitationState` implementing "Effective status" above: among the
      rule's confirmations keep those with the current fingerprint and catalogue article, take the highest
      `id`; none but older ones exist -> `confirmation_outdated`; none at all -> `not_confirmed`. Any exception
      from the store or `legal` -> `citation_unverifiable` (log the class name only). Non-legal rules:
      `status = normalize_status`, `missing = []`.
    - `effective_status(rule_id, cat=None) -> RuleStatus`; `clear_cache()`; cache only when
      `get_settings().rules_store == "db"` (30-second snapshot of `store().list()`, positive resolutions
      memoised by `(text_id, article, version)`).
  - `service.py`: replace the status reads of rules with the effective status: a private
    `_status(rule_id, cat)` used by `j120_milestones`, `days_left`, `get_deadline` (hence `deadline_for`),
    `evaluation_target`, `article_50_check` (rule id from the block, default `article_50_thresholds`) and
    `health` (counts effective statuses; wrap so `health` never raises). `late_penalty` and `alert_policy`
    keep their current status code (not legal). `legal_offer_validity`: `citable = state.status == "active"`;
    `details.article`/`details.version` from the state (both `None` unless active); flag `citation_missing`
    whenever not citable (eval `calc.legal120.01` relies on it); add `details.reading` (the catalogue
    `reading` when not `to_confirm`, else `None`), `details.missing` (list), and when citable the flag
    `legal_reading:<period|ceiling>`. Keep `details.contractual_rule_id`.
  - `models.py`: `DeadlineRule` gains `article: str | None = None` and `version: str | None = None`, filled by
    `get_deadline` only when the rule is legal and effectively active (so a consumer that shows an active
    legal rule can cite its version). No other model changes.
  - `contract.py`: export `CitationState`, `RuleConfirmation`, `citation_state`, `effective_status`.
  - `tests/helpers.py` (test-only, imports only contracts and proc_rules internals): `invented_corpus(articles,
    *, fictitious=False, label="legal", rank="decree") -> tuple[text_id, version]` importing an invented
    `LegalSource` through `legal.import_source` with a unique text id (`reel-test-<uuid8>`) and wording
    "Phrase inventée pour un test."; `record(rule_id, cat, text_id, version, by="Agent de test")` adding a
    `RuleConfirmation` with the current fingerprint straight to `store()`; `catalogue_with(**overrides)`
    returning an in-memory `Catalogue` copied from the real YAML with one rule changed.
  - `test_rules.py`: replace the parametrised `test_citable_only_when_active_with_article_and_version` (its
    YAML `article`/`version` rows no longer apply) with G10 below; leave the article 50 tests to U5.
- **Tests:**
  - `test_citations.py`: `test_legal_rule_reads_to_confirm_unless_citation_resolves` (G1, every id of
    `legal_rules()`, YAML forced `active`, with no confirmation, with a confirmation on an unknown text, on an
    absent version, on an absent article), `test_confirmed_rule_reads_active_with_version` (filled pending
    fields via `catalogue_with`, invented non-fictitious corpus), `test_fictitious_version_never_activates`
    (G2, the `fictif-decret-achats` fixture loaded with `legal.load_source_file` + `legal.import_source`),
    `test_guide_cannot_confirm_a_legal_rule` (`label="recommendation", rank="guide"`),
    `test_changing_a_rule_value_voids_its_confirmation` (G5: `days` 20 -> 21 gives `confirmation_outdated`),
    `test_pending_field_blocks_activation` (`offer_validity_legal_120` with `reading: to_confirm`),
    `test_unverifiable_citation_reads_to_confirm` (G6: monkeypatch `legal.get_article` and the store `list` to
    raise), `test_inactive_catalogue_status_wins`, `test_non_legal_rules_keep_catalogue_status` (G8),
    `test_latest_matching_confirmation_is_used`.
  - `test_rules.py`: `test_no_legal_result_reads_active_without_confirmation` (G1 through `get_deadline`,
    `deadline_for`, `legal_offer_validity`, `article_50_check` on a catalogue with every legal status forced
    `active`), `test_legal_offer_validity_citable_only_once_confirmed` (G10: not citable and `citation_missing`
    before; after a confirmation with `article` and `reading: period` filled: citable, article, version,
    `legal_reading:period`), `test_get_deadline_carries_version_only_when_active`.
- **Done when:** `pytest modules/proc_rules modules/proc_contracts modules/proc_drafts modules/proc_execution
  modules/proc_importers app/evaluation -rs` and `lint-imports` green.

### U4: Confirmation and listing service, audited

- **Module:** `platform/modules/proc_rules`
- **Depends on:** U1, U2, U3
- **Files:**
  - `platform/modules/proc_rules/confirm.py` (new)
  - `platform/modules/proc_rules/contract.py`
  - `platform/modules/proc_rules/tests/test_confirm.py` (new)
- **Change:**
  - `confirm.py`, `from modules.audit import contract as audit`:
    - `class ConfirmationRefused(ValueError)` with `reason: str`.
    - `list_rule_states(cat=None) -> list[CitationState]`: every deadline in file order, then
      `article_50_thresholds`, each committee routing rule, then `late_penalty`.
    - `MACHINE_IDENTITIES = frozenset({"system", "agent", "model", "llm", "assistant", "claude", "rassed",
      "bot", "api", "auto", "automatic", "cron", "worker", "test"})`.
    - `confirm_rule(rule_id, text_id, version, confirmed_by, *, at: datetime | None = None, cat=None) ->
      tuple[RuleConfirmation, CitationState]`, in this order, refusing with `ConfirmationRefused(reason)`:
      `unknown_rule`; `not_a_legal_rule`; `rule_inactive`; `citation_article_missing`;
      `pending_fields:<comma list>`; `confirmer_not_a_person` (stripped `confirmed_by` shorter than 2 chars,
      or its lowercase form in `MACHINE_IDENTITIES`); then `resolve(...)` must be `ok` (reasons
      `not_in_corpus`, `fictitious_version`, `not_a_legal_text`). Then record the audit event
      **before** storing: `AuditEvent(dedupe_key="proc_rules:confirm:" + sha256 hex of
      f"{rule_id}|{fingerprint}|{text_id}|{article}|{version}" (fixed length, under the 200-character limit),
      at=at or now(UTC), actor=confirmed_by, actor_kind="user", module="proc_rules",
      action="proc_rules.rule_confirmed", target=f"rule:{rule_id}",
      sources=[SourceRef(kind="article", ref=f"{text_id} art. {article}", version=version),
      SourceRef(kind="rule", ref=rule_id)], validation=Validation(by=confirmed_by, at=..., decision="confirmed"),
      details={"fingerprint": ..., "text_id": ..., "article": ..., "version": ...})`. If `audit.record` raises,
      re-raise and store nothing. Then `store().add(...)`, `citations.clear_cache()`, and return the stored
      confirmation with the new `citation_state`.
  - `contract.py`: export `ConfirmationRefused`, `confirm_rule`, `list_rule_states`.
- **Tests** (`test_confirm.py`): `test_confirmation_records_named_person_and_audit_event` (G4: stored row has
  the name and time; `audit.list_events(target="rule:<id>")` has one `proc_rules.rule_confirmed` event with
  actor, validation, article source with version), `test_machine_identity_is_refused` (parametrised, including
  blank and `"  Claude "`), `test_audit_failure_stores_nothing` (monkeypatch `audit.record` to raise
  `AuditWriteFailed`: no row, exception surfaces), `test_confirm_refused_on_fictitious_version` (G2),
  `test_confirm_refused_*` for each other reason (unknown, not legal, inactive, article missing, pending
  fields, not in corpus, guide), `test_reconfirming_is_idempotent` (one row, one audit entry),
  `test_list_rule_states_covers_every_rule` (count = deadlines + 1 + routing rules + 1; shipped catalogue: no
  legal rule `active`, `offer_validity_j120` active), `test_confirm_rule_is_called_only_from_the_cli` (G4: scan
  `platform/**/*.py` outside `tests/` directories for the token `confirm_rule(`; the only files allowed are
  `modules/proc_rules/confirm.py` and `app/cli.py`; `app/cli.py` may not exist yet in this unit's wave, so
  the assertion is "no file outside that allow-list").
- **Done when:** `pytest modules/proc_rules modules/audit -rs` and `lint-imports` green.

### U5: Article 50 procedure selection and committee routing

- **Module:** `platform/modules/proc_rules` (+ evaluation set and its allowed tags)
- **Depends on:** U3 (effective status, `contract.py` after U3), U4 (`contract.py` edited after U4)
- **Files:**
  - `platform/modules/proc_rules/procedure.py` (new)
  - `platform/modules/proc_rules/service.py` (remove `article_50_check`)
  - `platform/modules/proc_rules/contract.py`
  - `platform/modules/proc_rules/tests/test_procedure.py` (new)
  - `platform/modules/proc_rules/tests/test_rules.py` (move the article 50 tests out)
  - `eval/rassed/calculation/rules.yaml` (items `calc.art50.02`, `.03`, `.05` only)
  - `platform/app/evaluation/models.py` (the `article_50_check` value tags at `:257-261` only)
- **Change:**
  - `procedure.py`: move `article_50_check` from `service.py:118-141` with the same signature
    (`estimated_ttc` accepts `int | Decimal | float`; compare as `Decimal(str(v))`), new zone
    `on_bound_to_confirm` as in Approach; `inclusive = (lower, upper)` only when
    `effective_status("article_50_thresholds") == "active"` and `bounds_inclusive` is two booleans.
    `select_procedure(category, estimated_ttc, cat=None) -> RuleResult` (`rule_id="article_50_thresholds"`,
    `unit="procedure"`, `kind="legal"`, status = effective status, `details={"zone", "outcome", "reason"}`,
    outcomes `procedure` / `to_confirm_by_person` / `undetermined`; a placeholder `to_confirm` or missing
    procedure gives `undetermined` with reason `procedure_<zone>_not_in_catalogue`).
    `class CommitteeCase(BaseModel)`: `stage: str` (`^[a-z_]{1,32}$`), `category: str | None`,
    `estimated_ttc: Decimal` (>= 0). `route_committee(case, cat=None) -> RuleResult`
    (`rule_id="committee_routing"`, `unit="committee"`, value committee id or `None`,
    `details={"outcome", "reason", "rules", "candidates"}`; when routed, status `active` and
    `details.article`/`details.version` of the matching rule). Route bounds: a value on a bound with
    `bounds_inclusive` not two booleans -> `on_bound_inclusivity_unconfirmed`.
  - `service.py`: delete `article_50_check`; `contract.py`: import `article_50_check`, `select_procedure`,
    `route_committee`, `CommitteeCase` from `procedure.py`, keep `__all__` complete.
  - Eval: `calc.art50.02` (works on `min`) -> `value: on_bound_to_confirm`, `details: {zone_if_exclusive:
    below_min, zone_if_inclusive: simplified_range}`; `.03` (works on `max`) -> `on_bound_to_confirm`,
    `{zone_if_exclusive: above_max, zone_if_inclusive: simplified_range}`; `.05` (other_studies on `min`) ->
    `on_bound_to_confirm`; keep their `status: to_confirm` and `flags_include`. `models.py:260`: add
    `"on_bound_to_confirm"` to the allowed values.
- **Tests** (`test_procedure.py`, in-memory catalogues; the article 50 values are read from the real YAML in
  the test, never retyped): `test_value_on_bound_returns_no_procedure_while_inclusiveness_unconfirmed` (G3),
  `test_bounds_follow_confirmed_inclusiveness` (lower exclusive / upper inclusive and the reverse, rule
  confirmed with `tests/helpers.py`), `test_strictly_inside_returns_simplified_with_rule_status`,
  `test_one_millime_inside_each_bound`, `test_outside_range_is_undetermined_until_catalogued`,
  `test_unknown_category_and_negative_value_are_refused`, `test_no_title_argument` (signature has no
  title-like parameter), `test_routing_is_undetermined_no_rule_for_stage` (shipped catalogue),
  `test_routing_is_undetermined_rule_not_confirmed`, `test_routing_is_undetermined_no_matching_route`,
  `test_routing_is_undetermined_ambiguous_routes`, `test_routing_is_undetermined_on_unconfirmed_bound`,
  `test_routing_routes_only_on_confirmed_unique_match` (invented committee ids such as `committee_a`) (G7).
  Move the still-valid assertions of `test_rules.py:157-225` into `test_procedure.py`.
- **Done when:** `pytest modules/proc_rules app/evaluation -rs` green (calculation set 45/45) and
  `lint-imports` green.

### U6: CLI commands and documentation

- **Module:** `platform/app`, docs
- **Depends on:** U4 (`confirm_rule`, `list_rule_states` on the contract)
- **Files:**
  - `platform/app/cli.py` (shared: append two handlers and two `sub.add_parser` registrations, nothing else)
  - `platform/app/tests/test_cli_rules.py` (new)
  - `platform/modules/proc_rules/README.md` (new, French)
  - `README.md` (shared: append a short paragraph in the proc_rules module section only)
- **Change:**
  - `rules-status` (`--rule ID`, `--missing-only`): prints `state.model_dump_json()` per line; exit 0;
    unknown `--rule` -> `Refusé : unknown_rule`, exit 2.
  - `confirm-rule RULE_ID --text-id T --version V --by NAME --attest` (all required; `--attest` help:
    "je confirme avoir lu cet article dans cette version"): calls `confirm_rule`; prints the confirmation JSON
    then the state JSON; `ConfirmationRefused` -> `Refusé : <reason>` exit 2; any other exception ->
    `Échec : <ClassName>` exit 2 (never the message).
  - `modules/proc_rules/README.md`: effective-status rule, fingerprint, pending fields, the person's procedure
    (fill values, commit, import corpus, confirm), the 30-second visibility delay, article 50 outcomes, routing
    outcomes, the trust limit of `--by`. Root `README.md`: two or three lines pointing to it.
- **Tests** (`test_cli_rules.py`, `main([...])` + `capsys`): `test_rules_status_lists_every_rule_without_active_legal`,
  `test_rules_status_missing_only`, `test_confirm_rule_refused_on_fictitious_corpus` (G2),
  `test_confirm_rule_records_and_audits` (shipped catalogue, rule `missing_documents_period`, which
  cites article 60 and has no pending field; an invented non-fictitious text with an article "60" imported
  through `modules.proc_legal.contract.import_source`; then `rules-status --rule missing_documents_period`
  shows `active` with the version, and `audit --target rule:missing_documents_period` shows the event), `test_confirm_rule_requires_attest_and_by` (argparse exit 2),
  `test_confirm_rule_refuses_machine_identity`, `test_no_http_route_confirms_a_rule` (G4: every route of
  `app.api.app` under `/rules` is `GET /rules/penalty`; no route path contains `confirm`).
- **Done when:** `pytest app/tests/test_cli_rules.py app/tests -rs` and `lint-imports` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; U1 owns the store files, `kernel/config.py`, `conftest.py`; U2 owns the YAML and `yaml_catalogue.py`; no shared file |
| 2 | U3 | Needs U1's model/store and U2's catalogue helpers |
| 3 | U4 | Needs U3's `citation_state`/`resolve`; edits `contract.py` after U3 |
| 4 | U5, U6 | U5 needs U3 and edits `contract.py`/`service.py`/`test_rules.py` after U3 and U4; U6 needs U4's contract; U5 touches proc_rules + eval, U6 touches `app/cli.py`, its test and READMEs: no shared file |

## Test strategy

Three points of truth: the ruling and this plan (G1-G10), the named tests, the code. Every guarantee has a test
that fails if the rule is broken, written against the behaviour (statuses read through public functions,
rows and audit events observed), not against private helpers. Boundary tests: every article 50 bound (4
categories x 2), one millime inside each bound, `min - 1`/`max + 1`, routing bounds, fingerprint change of one
value, confirmations with stale fingerprints.

Commands, from `platform/`: `lint-imports`; `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` (all modules: the status
change crosses proc_contracts, proc_drafts, proc_execution, proc_importers, insights and the evaluation sets);
from `web/`: `npm test` (rule-facts reads the YAML). SQL store tests are `integration`-marked and run against
the fresh, migrated database the conftest fixture provides. No test needs AFI data; none is skipped.

Not covered deterministically: the 30-second visibility of a confirmation in another process (documented, not
tested); the period-or-ceiling wording on the web alerts page (follow-up).

## Edge cases

- Empty corpus (`health().corpus == "empty"`) and fictitious-only corpus: every legal rule `to_confirm`.
- A confirmation whose version is later superseded by a newer imported version: the rule keeps citing the
  version that was read (explicit `version=` lookup); a person re-confirms to cite the newer one.
- The same rule confirmed twice for the same triple (idempotent, first confirmer kept) or for two versions
  (highest `id` wins).
- A catalogue article written "Art. 50" or "50 bis": normalised with `legal.normalize_article_key`; invalid ->
  `citation_article_missing`.
- A legal rule with YAML `status: inactive_until_...`: stays `inactive` even when confirmed.
- `days: null` legal rules (`simplified_publicity_period`, `missing_documents_period`): `deadline_for` still
  returns `value None` + `no_uniform_period`, now with status `to_confirm`.
- Article 50 value given as float `200000.0`, `Decimal("200000.000")` or int: all on the bound.
- Two routing rules for one stage, one confirmed and one not: `undetermined` (`routing_rule_not_confirmed`).
- DB store unreachable or `rule_confirmations` absent (unmigrated database): `citation_unverifiable`, rules
  read `to_confirm`, `health` does not raise.

## Project rules

- **Numbers from code.** Thresholds, days and bounds come from the YAML; the effective status from code; the
  confirmation is a person's attestation. No model call anywhere in this change (no `inference` import).
- **Humans decide.** Only a named person confirms, through a CLI command requiring `--by` and `--attest`;
  machine identities are refused; no HTTP route, agent tool or event handler can confirm (static test). The
  confirmation is audited with a `Validation` before it is stored.
- **Data protection.** The confirmer's name is stored in the platform database and the audit trail only,
  never in git and never sent to a model. No confidential tender data is involved.
- **Citations.** Every active legal rule now carries text, article and the version read, by construction;
  labels (`kind`) unchanged; the offer-validity rule records `reading: period | ceiling`.
- **Languages.** CLI messages in French (existing convention); no new screen text in this run.
- **Module boundaries.** `proc_rules -> proc_legal.contract`, `proc_rules -> audit.contract`; no cycle; tests
  import other modules through contracts only.

## Interaction surface

- **Status consumers** (unchanged code, changed values): `proc_contracts/service.py:482-486` (legal J120
  reference now appears only after a real confirmation), `:508-510` (art. 72 alert still fires, status
  `to_confirm`), `proc_drafts/service.py:209-245`, `proc_execution/service.py:108-112`,
  `proc_importers/adapters/tracking_xlsx.py:167,279`, `insights/projection.py:34` (no new status value),
  `app/cli.py:112`, web `alerts/page.tsx:123`. The status set stays `active | to_confirm | inactive`.
- **Behaviour change on the two unversioned active legal rules** (`simplified_publicity_period`,
  `missing_documents_period`): they now read `to_confirm`. Evidence that no user-relied behaviour changes: no
  alert is built from either (no code consumer of the first; the second only through `deadline_for`, which
  returns no date because `days: null`); eval `calc.deadline.04` has no status expectation; `health()` shows
  two more `to_confirm`. On the unmerged opening-checklist branch, the printed status of
  `missing_documents_period` becomes "à confirmer" and no date disappears (there was none); its tests copy the
  held status and keep passing. Not blocking.
- **`article_50_check`**: no production caller; eval items `.02/.03/.05` and `CALC_FUNCTIONS` tags change in U5.
- **Module boundaries:** new imports `proc_rules -> proc_legal.contract` and `-> audit.contract`, allowed by the
  independence contract (`pyproject.toml:61-75`).
- **Schema:** new table `proc_rules.rule_confirmations` (migration `proc_rules_0002`), append-only trigger.
- **Roles:** no route added, so `app/access.py` and `app/tests/test_access.py` are untouched. The CLI has no
  identity check (same as `record-step`).
- **Events and jobs:** none emitted; the daily job reads statuses through the same functions.
- **Screens:** none changed. The legal J120 date on the alerts page can appear only after a confirmation.
- **Shared files** (append-only): `platform/kernel/config.py` (U1), `platform/conftest.py` (U1),
  `platform/app/cli.py` (U6), `README.md` (U6). Not touched: `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`.

## Risks and open questions

- No `BLOCKING` question. The ruling settles scope; exploration found no user-relied behaviour that changes.
- Open blocker issue: **#48 is open** (built on the base branch, not merged). This plan assumes its contract as
  it stands at `11a9141`: `get_article(text_id, article, version=None, at=None) -> ArticleLookup | None` with
  `fictitious`, `label`, `rank`, `version`, `effective_date`; `import_source`, `load_source_file`,
  `LegalSource`, `SourceArticle`, `normalize_article_key`; `LEGAL_STORE=memory` in tests. A change to these
  before merge must be reflected in U3/U4.
- Non-blocking, owed by a person (not this run): the decree values marked `to_confirm` (offer-validity article
  and reading, article 50 inclusiveness and outside-range procedures), the committee competence rules, then the
  confirmations.
- Non-blocking: `--by` is trusted text (no CLI authentication), as for every existing CLI command; the
  attestation is as strong as shell access to the platform. Follow-up if AFI wants confirmations tied to an
  `identity` account.
- Non-blocking follow-ups (new issues): web alerts page wording for `legal_reading:ceiling` ("plafond légal");
  opening checklist (unmerged branch) to print `DeadlineRule.version` for an active legal rule instead of
  "version not held"; a listing flag when a newer corpus version than the confirmed one exists; a withdrawal
  command for a mistaken confirmation (today: correct the catalogue value, which voids it, or confirm another
  version).

## Verification

1. From `platform/`: `lint-imports`; `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`. From `web/`: `npm test`.
2. Real path (local stack, DB store): `rassed rules-status` lists every rule and no legal rule is `active`;
   `rassed confirm-rule article_50_thresholds --text-id fictif-decret-achats --version v1 --by "<a person>" --attest`
   -> `Refusé : pending_fields:...`; after `rassed import-legal --fictitious <the proc_legal fixtures>`, a
   confirmation of a rule whose article the fixtures do not hold -> `Refusé : not_in_corpus`; `rassed audit
   --target rule:<id>` shows nothing for refused attempts. The fictitious refusal itself is proven by the G2
   tests. `GET /health` reports the proc_rules counts.
3. Regression after merge: a legal rule reported `active` by `rules-status` without a confirmation row, a J120
   alert carrying a legal reference while no confirmation exists, or the calculation set below 45/45.

## Out of scope

- Confirming or activating any rule (nobody holds the consolidated decree).
- Writing committee competence thresholds or procedure names the repository does not hold.
- Web screens for rule status or confirmation; HTTP routes for rules.
- Changing consumers to display versions (follow-ups above).
- Evaluation sets beyond the three article 50 items whose expectation the ruling changes.

## Design review

To be filled after the Codex audit and red team.
