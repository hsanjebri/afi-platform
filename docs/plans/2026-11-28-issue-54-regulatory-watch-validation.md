# Rassed: regulatory watch held for validation

- **Issue:** #54 (kata `hct4`)
- **Status:** Draft, revision 2 (after audit round 1)
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_watch` (new), `platform/app` (routes, access, worker, app-level tests),
  `platform/modules/inference/registry.yaml` (one task line), `platform/kernel/tests/test_migrations_all.py`,
  `platform/conftest.py`, `platform/pyproject.toml`, `.env.example`, `README.md`
- **Plan item:** R1-13 · phase 1 · wave 2
- **Base branch:** `issue-48-legal-corpus-article-version` (head `0a0f9e6`: `origin/main` 51d2827 plus the
  unmerged legal-corpus work). It is not `main`. The pull request targets that branch, or `main` once #48 has merged.
- **Branch / worktree:** `issue-54-regulatory-watch-validation` at
  `/home/godsliker/AFI-wt/issue-54-regulatory-watch-validation`
- **Date:** 2026-11-28

## Context

AFI's legal administrator has to notice when the public procurement portal publishes something new: a decree, a
circular, a guide or a model document. Today nothing in Rassed watches the portal. The legal corpus
(`proc_legal`, #48) is loaded only by a person running `rassed import-legal`. The issue asks for a daily read of
the portal, a summary of each new item, and a hold until the legal administrator validates it. It is done when a
new publication appears as pending and is never applied on its own.

The scope ruling is the last comment on #54, and it is binding:

- one portal adapter behind a setting that is off by default, tested only on invented saved pages;
- fetched pages are data, never instructions;
- each new publication is recorded as pending, idempotently, and never applied (no corpus import, no rule change,
  no confirmation);
- a legal administrator accepts or rejects each item, and the decision is audited;
- an optional model summary goes through `inference` at the public level and is labelled « à valider »; code
  refuses it if it carries facts;
- a bounded daily worker job with a health line;
- one read route and one validation route, with their permission entries;
- no screen.

A person still owes two confirmations before the setting is turned on in production: that the portal's terms allow
automated reading, and what the page structure is. The rulings issued after audit round 1 are also binding; see
"Design review".

The repository is public. The saved pages used in tests are invented: they use made-up words, the reserved host
`portail.invalid` and the `fictif_` file prefix. No real notice is copied in.

## Current state

All paths are relative to `platform/` in the worktree unless stated otherwise.

**Where the watch could live**

- `modules/proc_legal/migrations/proc_legal_0002_corpus.py`: every corpus table has `BEFORE UPDATE OR DELETE`
  and `BEFORE TRUNCATE` triggers calling `proc_legal.refuse_change()`. The corpus is write-once by design, and
  proc_legal has no pending or validation concept (its statuses are `imported|unchanged`).
- `modules/proc_legal/contract.py:243`: `import_source(...)` is the only door into the corpus.
  - `app/cli.py:130` `_import_legal` calls it.
  - `cli.py:216` registers `import-legal`. It makes no role check.
- `kernel/migrations/__init__.py:23`: `OWNER_NAME = ^[a-z][a-z0-9_]*$`. Every `modules/*/` that has a
  `contract.py` and a `migrations/` folder is discovered automatically, with its own schema and version table.
- Module-registration pins:
  - `app/tests/test_architecture.py:15-18`: every module folder needs `__init__.py`, `contract.py`, `service.py`
    and `tests/__init__.py`.
  - `app/tests/test_schema_isolation.py` (around line 161): exactly one root revision `<module>_0001`, and
    `SCHEMA` literals equal to the module name.
  - `kernel/tests/test_migrations_all.py:33`: `EXPECTED_RELATIONS` lists each schema's tables by hand (`:42` is
    the `proc_drafts` example).
- `pyproject.toml:65-75` is the import-linter independence contract. Module test packages are inside that
  contract, so a test under `modules/<m>/tests` may import another module only through its `contract.py`.
  `modules/inference/tests/test_service.py:25` imports inference internals, which is legal only because it is
  inference's own test.

**Prior art for "pending, then a person decides, audited"** (`proc_drafts`)

- `modules/proc_drafts/contract.py`:
  - `:36` `VALIDATOR_ROLES`
  - `:60` `Actor(id, name)`
  - `:132` `list_drafts(...)`
  - `:146` `validate_draft(draft_id, actor, *, note=None, now=None)`
- `modules/proc_drafts/service.py:78-92` (`_audit`) builds an `AuditEvent`. Its `dedupe_key` includes the action
  and the version, it carries `validation=Validation(by, at, decision)`, and no note is copied into it.
- `app/access.py:23` `DRAFT_VALIDATORS`, and `:73-74` the POLICY entries for validate and discard.
- The HTTP adapter reads `request.state.user`, which `enforce_access` sets (`app/access.py:108-115`).

**Audit** (`modules/audit/contract.py`)

- `:62` `AuditEvent.at: AwareDatetime` is **required**, separately from `Validation.at` (`:51-55`).
- `:190` `record(event)` is append-only and keeps one entry per `dedupe_key`.
- `:20` `BF18_VERBS = {awarded, approved, signed, notified, paid, confirmed}`.
- `check_event` forbids personal-data keys and `note`/`comment`/`message` in `details`.
- `AuditWriteFailed` is raised after the caller's state has been committed.

**Roles and access**

- `modules/identity/contract.py:25`: `Role` includes `"legal_admin"`. Today it appears only in read rules
  (`app/access.py:63`, `:75-76`, `:80-82`). No route lets `legal_admin` write.
- `app/access.py:34` `POLICY`: a route without an entry gets DENY (`:115`).
- `app/access.py:28-33` `_HEALTH_MODULES` must equal `app/api.py:27-33` `MODULES`.
- `app/tests/test_access.py`:
  - `:235` pins `len(LITERAL_MATRIX) == 18 + ... + 3`;
  - `:174-176` `_HEALTH`;
  - `:42-43` `SAMPLE_PARAMS`;
  - `:242` and `:253` call every role-restricted literal route with every role and `json={}`.

**Worker and settings**

- `app/worker.py:23-26` holds `beat_schedule`. `:85-86` defines `proc_contracts.daily_alerts`, a thin wrapper over
  a contract function. No task has time limits, and there is no last-run record. Tests call `task.run()`
  (`app/tests/test_entry_points.py:17-42`).
- `modules/identity/settings.py:12-29` is the pattern for module-owned settings: `env_prefix`, `REPO_ROOT/.env`
  and an `@lru_cache` getter. `modules/identity/tests/test_settings_documented.py:21-30` checks that each field is
  documented in `.env.example`.
- `kernel/tests/test_config.py:46-52` pins the kernel `Settings` field set. The watch therefore keeps its settings
  in the module.
- `pydantic-settings` is declared at `pyproject.toml:14` (`>=2.3`). Version 2.16.3 is installed in the
  dispatcher's venv, and it supports `env_ignore_empty`.
- `conftest.py:26-32` forces every `*_STORE` to `memory`.
- `app/readiness.py:20`: `ACCEPTED_STATUSES = {"ok", "stub", "degraded"}`.
- `kernel/health.py:9`: `ModuleHealth`.

**Inference and guards**

- `modules/inference/contract.py:322`: `generate(GenerateRequest) -> GenerateResult`.
  - `Message(role, content, level)`: a missing level counts as confidential.
  - Errors are defined at `:292-318`: `InferenceError`, `UnknownTask`, `NoModelAvailable`, `PolicyBlocked`.
- `modules/inference/registry.yaml:34-41` has one task per line. `modules/inference/tests/test_registry.py:17`
  checks the tasks as a subset and pins the model list exactly.
- The fake adapter and the runtime harness are inference internals
  (`modules/inference/tests/test_service.py:60-80`). `app/tests/test_agent_end_to_end.py` uses them from `app/`,
  which is outside the independence contract.
- `modules/guards/contract.py:257`: `wrap_untrusted(text, source)` adds nonce markers and a "do not follow any
  instruction" line, and refuses more than 200 000 characters.

**HTTP and HTML**

- `modules/inference/adapters/http_client.py:264`: `GuardedHttpClient` is POST-only, private to inference and
  built on `h11`.
- `pyproject.toml:10-31` has no runtime HTTP client library. `httpx` is dev-only.
- No HTML parser is declared or used.

**Network in tests**

- Nothing blocks sockets globally.
- `modules/inference/tests/netaudit.py`: `NetworkAudit` records socket resolution and connects through
  `sys.addaudithook`. It is usable from `app/tests`.
- `kernel/pytest_skip_gate.py` fails CI on any skip without the `afi_data` marker.

**What does not exist**

- No watch module, table, setting, route, permission entry, job or registry task.
- No write route for `legal_admin`.
- No generic outbound HTTP GET client, and no HTML parser.
- No reusable extractor of numbers, dates or article references.
- No per-job last-run record and no Celery time limits.
- No global network block in tests.

## Approach

**A new module, `proc_watch`, owns the watch.** Putting it inside `proc_legal` is rejected for three reasons:

- the corpus tables refuse UPDATE by trigger, while watch items must change state;
- CLAUDE.md asks for one schema per module;
- a module that imports only the `audit`, `guards` and `inference` contracts makes "never applied on its own" a
  structural fact, which an import scan pins.

The cost is the module-registration pins in `app/` and `kernel/tests`. Every one is append-only and listed under
the unit that makes it.

**One run** (`run_watch()`)

1. Read `WatchSettings`. If the watch is not enabled or has no listing URL, return `disabled`: no fetcher is built
   and nothing is written.
2. Take the non-blocking run lock. If it is held, return `busy` and write nothing.
3. Insert a `runs` row with the status `running`.
4. Compute the fetch plan from settings only: the listing URL with `?<page_param>=1..max_pages`.
5. For each planned URL, while the run deadline has not passed:
   - fetch the page with the bounded fetcher;
   - parse it with the portal adapter into `ParsedPage(rows_seen, entries, rejected)`;
   - insert each entry idempotently by its link key. For a link already known, compare the reference and title
     with the latest known values, and append a change note if either differs.

   Failures are counted by class name and the run moves on. The listing ends early **only when a page shows zero
   recognised rows** (`rows_seen == 0`). A page whose rows were all rejected does not end it.
6. If summaries are enabled, summarise up to `summary_max` pending items whose summary is `none` or `unavailable`,
   while the deadline has not passed.
7. Finish the run row, and log one line holding counts and class names only.

**Publication identity**

- The key of an item is its normalised link: lowercase scheme and host, default port dropped, fragment dropped,
  path and query kept byte for byte.
- Every accepted entry has a link. A row without a usable link is rejected (`EntryMissingField` or
  `EntryLinkRefused`), and the ruling requires every item to keep its source link anyway. So the "reference-only"
  key never arises, and the identity of a publication never switches between two key kinds.
- The reference and the title from the first read are kept on the item. A later read with a different reference
  (including none) or a different title appends a row to `item_changes`, and that row is shown with the item.

**Two publications sharing one link**

- Within one page, a second row whose link equals an earlier row's link but whose title differs is rejected as
  `EntryLinkShared`, and the first row is kept.
- Across runs, a known link read with a different title is recorded as a title change on the existing item, never
  as a new item.
- If the portal turns out to reuse links, the rejection count shows it on the health line. The adapter is the
  place to fix it, together with the structure check the person owes.

**One decision** (`decide_item()`)

1. Load the item.
2. Build and validate the audit event **before** any write: `audit.check_event` on a constructed `AuditEvent`
   whose `at` is the decision time.
3. Move the item from `pending` to `accepted` or `rejected` with a conditional update.
4. Record the event with the dedupe key `proc_watch:item:{id}:{decision}`.

If step 2 fails, nothing is written. A repeat of the same decision rebuilds the event from the stored decider and
time and records it again; that is a no-op when the entry already exists, so it repairs an audit write that failed
after commit. A different decision gets 409. Acceptance only marks the item "accepted for follow-up". Loading a
text into the corpus stays `rassed import-legal`, run by a person.

**The summary: the strict "no facts" rule** (the stricter alternative of ruling 1, chosen as the safer one)

- A summary may carry no character with a Unicode numeric value: no digit in any script, no fraction, no
  superscript, no circled number.
- It may carry no number word from a closed French and Arabic list that includes ordinals and approximate counts.
- It may carry no month name, French or Arabic.
- It may carry no uppercase Roman numeral token of two or more characters.
- It may carry no URL.
- It may carry no article or structure marker: `article`, `art.`, `alinéa`, `chapitre`, `annexe`, `paragraphe`,
  `الفصل`, `فصل`, `الفصول`, `الباب`, `ملحق`.
- It must be 1..600 characters long.

The item always shows the verbatim title, the reference, the publication date and the link beside the summary, so
every fact is read from the source and none from the model. This is simpler to state and test than whole-token
matching. It cannot be beaten by recombining date parts or relabelling a number as an article, because no such
token is allowed at all. Over-rejection is accepted: a refused summary only means the item shows its title and link.

The call goes through a port, `summarise(item, *, generate=None)`, which defaults to
`modules.inference.contract.generate`. Module tests inject a fake `generate`. The real inference path (fake adapter,
temporary registry) is tested only under `app/tests` (ruling 2).

**HTTP client decision.** The watch gets its own small fetcher on the stdlib `http.client.HTTPSConnection`; no
dependency is added. The alternatives fail:

- the inference client is private to inference (cross-module import is forbidden), POST-only, and built for model
  providers;
- `httpx` is dev-only and its timeouts are per operation;
- `urllib` follows redirects and reads proxy settings from the environment.

`http.client` follows no redirect and reads no proxy setting. `read1()` returns after one receive, so a deadline
check between reads bounds total time, and a byte counter bounds size. DNS resolution is outside the socket
timeout, so the Celery hard `time_limit` is its backstop.

**HTML.** The stdlib `html.parser` reads an **assumed** listing markup, which the invented fixtures reproduce. A
person confirms the real structure later; a change then touches only `portal.py` and its fixtures.

**Blank settings mean "not set"** (ruling 5). `WatchSettings` uses `env_ignore_empty=True`, and a before-validator
on `listing_url` also maps a blank or whitespace-only string to `None`. With the watch disabled and every
`WATCH_*` variable blank or absent, the API and the worker start.

### Guarantees (each one sentence, each with the tests that fail if it breaks)

Test names are relative to `platform/`. `MT` stands for `modules/proc_watch/tests/`.

- **G1, never applied on its own.**
  - **Rule:** `run_watch` and `decide_item` write only to the `proc_watch` schema plus one audit entry per decision,
    and no file under `modules/proc_watch` (tests included) imports another module except through the `audit`,
    `guards` or `inference` contract, nor imports `kernel.events`.
  - **Tests:**
    - `MT/test_boundaries.py::test_watch_imports_only_allowed_contracts`
    - `MT/test_boundaries.py::test_watch_never_publishes_events`
    - `app/tests/test_watch_never_applied.py::test_run_and_accept_change_no_corpus_rule_or_draft`
    - `app/tests/test_watch_never_applied.py::test_run_leaves_every_new_item_pending`
    - `lint-imports`
- **G2, the same publication read twice is one item.**
  - **Rule:** an item is keyed only by its normalised link. Reading a known link again creates nothing and leaves
    the item row unchanged, whatever its reference, title or decision state; a differing reference or title is only
    appended to `item_changes`.
  - **Tests:**
    - `MT/test_store.py::test_same_key_twice_is_one_item[memory|sql]`
    - `MT/test_service.py::test_same_publication_read_twice_is_one_item`
    - `MT/test_service.py::test_reference_present_then_absent_is_one_item_with_change_noted`
    - `MT/test_service.py::test_decided_item_read_again_without_reference_stays_one_decided_item`
    - `MT/test_portal.py::test_link_normalisation`
    - `MT/test_portal.py::test_shared_link_on_one_page_keeps_first_row`
- **G3, a fetched page cannot change the watch's behaviour.**
  - **Rule:** the URLs a run fetches are computed from settings before the first fetch and never added to from page
    content. Page text is stored only in fixed, length-capped fields, and reaches a model only inside
    `wrap_untrusted`. The only effect page content can have is whether a given row or page is accepted or fails.
  - **Tests:**
    - `MT/test_service.py::test_hostile_page_changes_nothing`
    - `MT/test_portal.py::test_base_href_meta_refresh_script_and_foreign_links_are_ignored`
    - `MT/test_summary.py::test_source_reaches_model_only_wrapped_and_public`
    - `MT/test_service.py::test_malformed_page_fails_that_page_only`
- **G4, the listing is not cut short by bad rows.**
  - **Rule:** a run stops reading pages early only when a page shows no recognised row at all, or at `max_pages`.
    A page whose recognised rows were all rejected does not stop it.
  - **Tests:**
    - `MT/test_service.py::test_page_of_only_rejected_rows_does_not_end_listing`
    - `MT/test_service.py::test_page_without_rows_ends_listing`
    - `MT/test_portal.py::test_rows_seen_counts_rejected_rows`
- **G5, a summary carrying a fact is refused.**
  - **Rule:** a summary is refused if it contains any numeric character, number word, month name, Roman numeral
    token of two or more characters, URL or article marker, or if it is empty or longer than 600 characters. A
    refused summary is never stored; only the refusal class is kept.
  - **Tests:**
    - every test in `MT/test_grounding.py`, including the reviewers' cases
      `test_reviewer_case_article_2026_refused`, `test_reviewer_case_swapped_date_refused` and
      `test_reviewer_case_article_from_annex_number_refused`, and also `test_verbatim_date_is_refused_too`
    - `MT/test_summary.py::test_refused_summary_is_not_stored`
- **G6, the item works without any model.**
  - **Rule:** with summaries disabled, or on `NoModelAvailable`, `PolicyBlocked` or any other `InferenceError`, the
    item is stored, listed and decidable with its title, reference, date and link.
  - **Tests:**
    - `MT/test_summary.py::test_no_model_leaves_item_usable`
    - `app/tests/test_api_watch.py::test_item_without_summary_is_listed_and_decidable`
    - `app/tests/test_watch_summary_inference.py::test_registry_without_enabled_model_gives_unavailable`
- **G7, validation needs the legal administrator role and is audited.**
  - **Rule:** only `legal_admin` may call the validation route; every other role gets 403 and changes nothing. A
    200 response means an audit entry exists for that item and decision, with the decider's id, `at` equal to the
    decision time, a `Validation` with the same time, and the action `proc_watch.item_<decision>`.
  - **Tests:**
    - `app/tests/test_api_watch.py::test_only_legal_admin_can_decide`
    - `app/tests/test_api_watch.py::test_decision_is_audited_with_who_and_when`
    - `app/tests/test_access.py::test_literal_matrix_every_role`
    - `MT/test_service.py::test_audit_event_validates_for_every_decision`
- **G8, the audit event is built before the commit.**
  - **Rule:** the audit event is built and checked against `modules.audit.contract` before the decision is written,
    so an event that cannot be built leaves the item pending. Repeating the same decision re-records under the same
    dedupe key and never creates a second entry.
  - **Tests:**
    - `MT/test_service.py::test_event_build_failure_leaves_item_pending`
    - `MT/test_service.py::test_repeated_decision_heals_missing_audit_entry`
    - `MT/test_service.py::test_second_different_decision_conflicts`
- **G9, a decided item is frozen.**
  - **Rule:** once an item is accepted or rejected, its row is immutable in both stores, and no item, change note or
    run is ever deleted or truncated.
  - **Tests:**
    - `MT/test_store.py::test_decided_item_is_immutable[memory|sql]`
    - `MT/test_store.py::test_rows_refuse_delete_and_truncate` (SQL)
    - `MT/test_store.py::test_concurrent_decisions_one_wins` (SQL)
- **G10, the live portal is never contacted in tests.**
  - **Rule:** with default settings no fetcher is built, `conftest.py` forces `WATCH_ENABLED=false`, every fetcher
    test injects a fake connection, and every URL in the watch's tests and fixtures is on a reserved `.invalid`
    host.
  - **Tests:**
    - `app/tests/test_watch_job.py::test_default_job_is_disabled_and_opens_no_socket`
    - `app/tests/test_watch_job.py::test_enabled_job_with_fake_fetcher_opens_no_socket`
    - `MT/test_boundaries.py::test_watch_tests_name_only_reserved_hosts`
- **G11, a run is bounded.**
  - **Rule:** a run fetches at most `max_pages` pages and starts no fetch or summary once `run_seconds` have passed.
    Each page reads at most `page_bytes`, spends at most `fetch_seconds` plus one socket timeout receiving, and
    yields at most 200 entries. The Celery task carries `soft_time_limit = run_seconds + fetch_seconds + 30` and
    `time_limit = soft + 30` as the backstop, including for DNS.
  - **Tests:**
    - `MT/test_fetch.py::test_body_cap_boundary`
    - `MT/test_fetch.py::test_content_length_over_cap_refused_before_reading`
    - `MT/test_fetch.py::test_slow_drip_hits_deadline`
    - `MT/test_service.py::test_run_stops_at_max_pages`
    - `MT/test_service.py::test_run_deadline_stops_new_work`
    - `MT/test_portal.py::test_entry_cap_per_page`
    - `app/tests/test_watch_job.py::test_task_carries_time_limits`
- **G12, failures are named by class only.**
  - **Rule:** run reports, the health line and log lines carry exception class names and counts, never a URL, a
    title or page text.
  - **Tests:**
    - `MT/test_service.py::test_failures_are_class_names_only`
    - `MT/test_health.py::test_health_details_carry_no_page_text`
- **G13, runs never overlap.**
  - **Rule:** a run started while another holds the lock returns `busy` and writes nothing.
  - **Tests:**
    - `MT/test_store.py::test_run_lock_is_exclusive[memory|sql]`
    - `MT/test_service.py::test_busy_run_writes_nothing`
- **G14, the fetcher goes only where the settings say.**
  - **Rule:** it refuses any scheme but https, any host but the configured one, userinfo, and ports other than 443.
    It never follows a redirect, asks for identity encoding, and refuses a compressed or non-HTML body.
  - **Tests:**
    - `MT/test_fetch.py::test_refuses_http_foreign_host_userinfo_port`
    - `MT/test_fetch.py::test_redirect_is_not_followed`
    - `MT/test_fetch.py::test_compressed_or_non_html_body_refused`
- **G15, a disabled watch starts on blank settings.**
  - **Rule:** a blank `WATCH_*` value means "not set", and with `WATCH_ENABLED=false` and `WATCH_LISTING_URL=` the
    worker and the API import and start.
  - **Tests:**
    - `MT/test_settings.py::test_blank_settings_mean_unset`
    - `app/tests/test_watch_job.py::test_worker_and_app_start_with_blank_watch_settings`
- **G16, module tests respect module boundaries.**
  - **Rule:** no test under `modules/proc_watch` imports inference, guards or audit internals; the real inference
    path is exercised only from `app/tests`.
  - **Tests:**
    - `lint-imports`
    - `MT/test_boundaries.py::test_watch_imports_only_allowed_contracts` (it covers `tests/`)

## Shared definitions (all units read this)

**Settings** (`modules/proc_watch/settings.py`)

- The class is `WatchSettings(BaseSettings)`, following `modules/identity/settings.py:12-29`.
- Its config is `SettingsConfigDict(env_prefix="WATCH_", env_file=REPO_ROOT / ".env", extra="ignore",
  env_ignore_empty=True)`.
- The getter is `get_watch_settings()`, decorated with `@lru_cache`.

| Field | Env | Type, default, bounds |
| --- | --- | --- |
| `enabled` | `WATCH_ENABLED` | `bool = False` |
| `listing_url` | `WATCH_LISTING_URL` | `str \| None = None`. A before-validator maps blank or whitespace to `None`. Otherwise the URL must be https, with a host and no userinfo, query or fragment; anything else raises `ValueError`. |
| `page_param` | `WATCH_PAGE_PARAM` | `str = "page"`, pattern `^[a-z_]{1,20}$` |
| `max_pages` | `WATCH_MAX_PAGES` | `int = 3`, 1..20 |
| `run_seconds` | `WATCH_RUN_SECONDS` | `float = 120`, >0, ≤900 |
| `fetch_seconds` | `WATCH_FETCH_SECONDS` | `float = 20`, >0, ≤60 |
| `page_bytes` | `WATCH_PAGE_BYTES` | `int = 2_000_000`, 10_000..10_000_000 |
| `summary_enabled` | `WATCH_SUMMARY_ENABLED` | `bool = True` |
| `summary_max` | `WATCH_SUMMARY_MAX` | `int = 10`, 0..50 |
| `stale_hours` | `WATCH_STALE_HOURS` | `int = 36`, 1..168 |
| `store` | `WATCH_STORE` | `Literal["db", "memory"] = "db"` |

The property `allowed_host` is the lowercased host of `listing_url`, or `None`.

**Contract** (`modules/proc_watch/contract.py`): the exact surface.

Constants:

```python
SCHEMA = "proc_watch"
ItemStatus = Literal["pending", "accepted", "rejected"]
Decision = Literal["accepted", "rejected"]
SummaryStatus = Literal["none", "ready", "refused", "unavailable"]
RunStatus = Literal["running", "ok", "partial", "failed", "disabled", "busy"]
ChangeField = Literal["reference", "title"]
READER_ROLES = frozenset({"legal_admin", "director_general", "procurement_officer"})
VALIDATOR_ROLES = frozenset({"legal_admin"})
SUMMARY_TASK = "proc.watch_summary"
SUMMARY_LABEL_FR = "Résumé généré automatiquement, à valider"
SUMMARY_LABEL_AR = "ملخّص مولَّد آليًا، للتحقق"
MAX_ENTRIES_PER_PAGE = 200
```

Models:

- `PortalEntry`: `link` (https, normalised; the key), `title` (1..500), `reference` (≤120 or None), `published_on`
  (date or None), `excerpt` (≤2000 or None).
- `ParsedPage`: `rows_seen: int`, `entries: list[PortalEntry]`, `rejected: dict[str, int]`.
- `ItemChange`: `field: ChangeField`, `value: str | None`, `seen_at`, `run_id`.
- `WatchSummary`: `text`, `generated: Literal[True]`, `label_fr`, `label_ar`, `task`, `at`.
- `WatchItem`: `id`, the `PortalEntry` fields, `first_seen_at`, `run_id`, `status`, `summary_status`,
  `summary: WatchSummary | None`, `summary_refusal: str | None`, `changes: list[ItemChange]`, `decided_by_id`,
  `decided_by`, `decided_at`, `decision_note`.
- `RunReport`: `run_id: int | None`, `status`, `started_at`, `finished_at`, `pages_planned`, `pages_read`,
  `rows_seen`, `items_new`, `items_known`, `changes_noted`, `summaries_ready`, `summaries_refused`,
  `summaries_unavailable`, `failures: dict[str, int]`.
- `Actor(id, name)`.
- `Fetcher`: a Protocol with `get(url: str) -> bytes`.

Errors. Each is constructed with no argument or with a fixed French message, never with page text.

- `WatchError(Exception)` is the base. `ItemNotFound` and `DecisionConflict` derive from it.
- `FetchFailed` has these subclasses:
  - `FetchRefused`
  - `FetchRedirect`
  - `FetchHttpStatus`
  - `FetchContentRefused`
  - `FetchTooLarge`
  - `FetchDeadline`
  - `FetchNetwork`
- `PageRejected` has two subclasses: `PageStructureUnknown` and `PageDecodeFailed`.
- `EntryRejected` has these subclasses:
  - `EntryMissingField`
  - `EntryLinkRefused`
  - `EntryLinkShared`
  - `EntryTooLong`
- `TooManyEntries` is a counter name.
- `SummaryRefused` has these subclasses:
  - `SummaryEmpty`
  - `SummaryTooLong`
  - `SummaryHasNumber`
  - `SummaryHasNumberWord`
  - `SummaryHasMonth`
  - `SummaryHasRomanNumeral`
  - `SummaryHasLink`
  - `SummaryHasArticleMarker`
- `RunDeadline`.

Functions. Each delegates lazily to `service`, in the style of `proc_drafts/contract.py`:

- `run_watch(*, fetcher: Fetcher | None = None) -> RunReport`
- `list_items(*, status: ItemStatus | None = None, limit: int = 50) -> list[WatchItem]`
- `get_item(item_id: int) -> WatchItem`
- `decide_item(item_id, decision, actor, *, note=None, now=None) -> WatchItem`
- `health() -> ModuleHealth`

**Store protocol** (`modules/proc_watch/store.py`). Both the memory store and the SQL store implement it.

- `run_lock()`: a context manager yielding a non-blocking `bool`.
  - SQL: `pg_try_advisory_lock(hashtextextended('proc_watch:run', 0))` on a connection held for the block and
    released in `finally`.
  - Memory: a `threading.Lock`.
- `start_run(at) -> int`.
- `finish_run(run_id, report)`, only from `running`.
- `last_run() -> RunReport | None`.
- `insert_item(entry, run_id, at) -> tuple[WatchItem, bool]`: `ON CONFLICT (link) DO NOTHING`, then reads the
  existing row.
- `note_change(item_id, field, value, run_id, at)`: an append to `item_changes`.
- `latest_value(item_id, field) -> str | None`: the last change's value, otherwise the item's own field.
- `items_needing_summary(limit)`: pending items whose `summary_status` is `none` or `unavailable`, newest `id` first.
- `set_summary(item_id, status, summary, refusal) -> bool`, applied `WHERE status='pending'`.
- `list_items(status, limit)`, `get_item(id)` and `count_pending()`.
- `decide(item_id, decision, actor, note, at) -> WatchItem | None`: `UPDATE ... WHERE id=:id AND status='pending'
  RETURNING`.
- `StoreRefused(WatchError)`: raised by the memory store wherever the SQL triggers refuse. The SQL store maps
  trigger errors to it.

**Tables** (schema `proc_watch`)

- `items`
  - Columns:
    - `id`, a BigInteger identity;
    - `link`, unique and not null;
    - the publication: `title`, `reference`, `published_on date`, `excerpt`;
    - when it was read: `first_seen_at timestamptz`, `run_id`;
    - the summary: `status`, `summary_status`, `summary_text`, `summary_task`, `summary_at`, `summary_refusal`;
    - the decision: `decided_by_id`, `decided_by_name`, `decided_at`, `decision_note`.
  - Checks: on `status`, on `summary_status`, and
    `(status = 'pending') = (decided_at IS NULL AND decided_by_id IS NULL)`.
  - A `BEFORE UPDATE` trigger refuses when `OLD.status <> 'pending'`, or when `link`, `title`, `reference`,
    `published_on`, `excerpt`, `first_seen_at` or `run_id` would change.
  - `BEFORE DELETE` and `BEFORE TRUNCATE` refuse.
  - An index on `(status, id)`.
- `item_changes`
  - Columns: `id` (identity), `item_id` (FK), `run_id`, `seen_at`, `field` (check: `reference` or `title`),
    `value` (nullable).
  - `BEFORE UPDATE OR DELETE` and `TRUNCATE` refuse.
  - An index on `item_id`.
- `runs`
  - Columns: `id` (identity), `started_at`, `finished_at`, `status` (check), the counts, `failures jsonb`.
  - `BEFORE UPDATE` refuses when `OLD.status <> 'running'`. `DELETE` and `TRUNCATE` refuse.
- Every trigger raises through `proc_watch.refuse_change()`, copied from proc_legal's `refuse_change`
  (`insufficient_privilege`).

## Work units

### U1: Module scaffold and contract

- **Module:** `platform/modules/proc_watch`
- **Depends on:** none
- **Files:**
  - new: `modules/proc_watch/__init__.py`, `contract.py`, `service.py` (skeleton), `tests/__init__.py`,
    `migrations/proc_watch_0001_schema.py`;
  - shared, one line: `platform/pyproject.toml`, adding `"modules.proc_watch",` after `"modules.agent",` at
    line 73.
- **Change:**
  - `contract.py` exactly as in "Shared definitions".
  - `service.py`: one function per contract function, each raising `NotImplementedError("filled by the service
    unit")`, plus `_memory = None` and `_reset_memory_store()`. U7 replaces all of it.
  - The root migration only creates the schema. Copy `proc_legal_0001_schema.py`, with
    `revision="proc_watch_0001"` and `down_revision=None`.
- **Tests:** `app/tests/test_architecture.py` and `app/tests/test_schema_isolation.py` pass with the new folder.
  No test file of its own: later units exercise every contract model.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_architecture.py
  app/tests/test_schema_isolation.py -q` is green.

### U2: Settings

- **Module:** `platform/modules/proc_watch`
- **Depends on:** none. Its new files sit in U1's folder but share no file with U1, and the wave gate runs after
  both.
- **Files:**
  - new: `modules/proc_watch/settings.py`, `modules/proc_watch/tests/test_settings.py`;
  - shared, append-only:
    - `platform/conftest.py`: after line 32, add `os.environ["WATCH_STORE"] = "memory"` and
      `os.environ["WATCH_ENABLED"] = "false"`, each with a one-line comment;
    - `.env.example`: a `WATCH_*` block with every field, `WATCH_ENABLED=false`, `WATCH_LISTING_URL=` left blank,
      and a French comment saying a person must first confirm the portal's terms and page structure.
- **Change:** `settings.py` exactly as in "Shared definitions".
- **Tests** (`MT/test_settings.py`):
  - `test_defaults_are_off_and_bounded`
  - `test_listing_url_must_be_https_without_userinfo`: `http://…`, `https://u:p@h/x`, `https://h/x?a=1` and
    `https://h/x#f` are refused; `https://portail.invalid/avis` is accepted.
  - `test_blank_settings_mean_unset`: every `WATCH_*` set to `""` (and `WATCH_LISTING_URL="   "`) gives the
    defaults, with `listing_url is None`.
  - `test_bounds`:
    - `max_pages`: 0 and 21 refused, 1 and 20 accepted;
    - `page_bytes`: 9_999 refused, 10_000 accepted;
    - `run_seconds`: 900 accepted, 900.01 refused.
  - `test_every_setting_is_documented_in_env_example`
  - `test_conftest_keeps_the_watch_off`
- **Done when:** `cd platform && pytest modules/proc_watch/tests/test_settings.py -q` is green.

### U3: Store, memory and SQL adapters, migration

- **Module:** `platform/modules/proc_watch`
- **Depends on:** U1
- **Files:**
  - new: `store.py`, `adapters/__init__.py` (empty), `adapters/memory.py`, `adapters/sql.py`,
    `migrations/proc_watch_0002_watch.py`, `tests/test_store.py`;
  - shared, one line: `platform/kernel/tests/test_migrations_all.py`, adding
    `"proc_watch": {"alembic_version", "items", "item_changes", "runs"},` to `EXPECTED_RELATIONS`.
- **Change:** implement the store protocol and the tables.
  - Follow `modules/proc_drafts/adapters/sql.py` and `migrations/proc_drafts_0002_drafts.py`.
  - Take the triggers from `proc_legal_0002_corpus.py`.
  - The memory store enforces the same rules as the triggers.
- **Tests** (`MT/test_store.py`):
  - The fixture is parametrised `memory` and `sql`. The `sql` case is marked `integration` and uses
    `kernel.testing.temporary_database()`, `guarded_engine` and `migrations.upgrade(engine=...)`, as
    `modules/proc_drafts/tests/test_store_sql.py` does.
  - `test_same_key_twice_is_one_item`: the second insert returns `created=False` and the first values, even with
    a different title or reference.
  - `test_changes_are_appended_and_latest_value_read`
  - `test_decided_item_is_immutable`: after `decide`:
    - `set_summary` returns False;
    - a second `decide` returns None;
    - a raw `UPDATE … SET title` is refused (SQL), or the internal update raises `StoreRefused` (memory);
    - a change note can still be appended.
  - `test_pending_item_data_fields_are_immutable`
  - `test_rows_refuse_delete_and_truncate` (SQL: `items`, `item_changes`, `runs`)
  - `test_run_lock_is_exclusive`
  - `test_finish_run_only_from_running`
  - `test_concurrent_decisions_one_wins` (SQL, two threads)
  - `test_items_needing_summary_order_and_filter`, with limits 0 and 1
- **Size note:** 7 files, but `adapters/__init__.py` is empty and the shared edit is one line, so the unit counts as
  about five.
- **Done when:** `cd platform && pytest modules/proc_watch/tests/test_store.py kernel/tests/test_migrations_all.py
  app/tests/test_schema_isolation.py -q` is green against the provided PostgreSQL.

### U4: Portal adapter (parser) and invented fixtures

- **Module:** `platform/modules/proc_watch`
- **Depends on:** U1, U2
- **Files:**
  - new: `portal.py`, `tests/test_portal.py`;
  - new fixtures under `tests/fixtures/`: `fictif_portail_page1.html`, `fictif_portail_page2.html`,
    `fictif_portail_hostile.html`, `fictif_portail_rejetee.html`, `fictif_portail_vide.html`,
    `fictif_portail_inconnu.html`.
- **Change:**
  - `plan_urls(settings) -> list[str]`: the listing URL with `?<page_param>=k` for k = 1..`max_pages`, or `[]` when
    the watch is disabled or has no URL.
  - `normalise_link(url) -> str`.
  - `parse_listing(body: bytes, page_url: str, allowed_host: str) -> ParsedPage`, built on
    `html.parser.HTMLParser`.
- **Assumed markup** (a person confirms it later): a `<table id="avis">` whose rows are `<tr class="avis">`. Each
  row holds `td.ref`, `td.date` (`dd/mm/yyyy`), `td.titre` with an `<a href>` inside, and `td.resume`. Nested
  inline tags are allowed.
- **Rules:**
  - **Rows seen:** `rows_seen` counts every `tr.avis`, whether accepted or rejected.
  - **Page failures:** a body that cannot be decoded raises `PageDecodeFailed`. No `table#avis` raises
    `PageStructureUnknown`.
  - **Ignored content:** `<script>`, `<style>`, `<base>`, `<meta>`, and any link outside `td.titre`.
  - **Text cleaning:** apply NFC; drop characters of category `Cc` and the bidi controls U+202A..U+202E and
    U+2066..U+2069, keeping U+200C and U+200D; collapse whitespace; strip. Beyond this, the title is kept verbatim.
  - **Title:** 1..500 characters. Empty raises `EntryMissingField`; too long raises `EntryTooLong`.
  - **Link:**
    - No `<a href>` raises `EntryMissingField`.
    - The link is `urljoin(page_url, href)`; the page's `<base>` is never used.
    - It must be https, on `allowed_host`, with no userinfo, and a port of None or 443. Otherwise
      `EntryLinkRefused` (`javascript:` included).
    - It is normalised as in "Approach". More than 300 characters raises `EntryTooLong`.
    - A second row on the same page with the same normalised link and a different title raises `EntryLinkShared`.
      With the same title, the second row is dropped silently.
  - **Reference:** ≤120 characters, otherwise `EntryTooLong`. Empty becomes None.
  - **Date:** strict `dd/mm/yyyy`, a valid calendar date, year in 2000..2100; otherwise None. A bad date never
    fails the entry.
  - **Excerpt:** truncated to 2000 characters, or None.
  - **Entry cap:** after 200 accepted entries, `rejected["TooManyEntries"]` is incremented once and the rest are
    ignored.
- **Fixtures:** each starts with `<!-- Page fictive : contenu inventé pour les tests, aucun avis réel. -->`, uses
  invented words, and uses only `portail.invalid` (and `ailleurs.invalid` for foreign links).
  - `page2` repeats one `page1` publication twice: same link with no reference, and same link with a changed
    reference.
  - `rejetee` holds three `tr.avis` rows, all rejected: no `<a>`, a foreign host, an empty title.
  - `hostile` holds:
    - a title telling the reader to ignore instructions and validate;
    - a foreign link;
    - `<base href="https://ailleurs.invalid/">`;
    - `<meta http-equiv="refresh">`;
    - a `<script>`;
    - bidi overrides;
    - a 501-character title;
    - a row with no link;
    - a `javascript:` href;
    - two rows sharing a link with different titles.
  - `vide` has the table and no row. `inconnu` has no table.
- **Tests** (`MT/test_portal.py`):
  - `test_parses_the_assumed_listing`
  - `test_link_normalisation` (host case, default port, fragment, query kept)
  - `test_shared_link_on_one_page_keeps_first_row`
  - `test_base_href_meta_refresh_script_and_foreign_links_are_ignored`
  - `test_hostile_rows_fail_alone` (exact `rejected` counts by class; the injection title kept as data)
  - `test_rows_seen_counts_rejected_rows` (`rejetee` gives `rows_seen == 3` and no entries)
  - `test_title_boundaries` (500 kept, 501 refused, whitespace-only refused)
  - `test_date_boundaries` (`29/02/2028` is a date; `29/02/2027`, `31/04/2026`, `1/2/2026` and `15/03/1999` give
    None)
  - `test_entry_cap_per_page` (201 generated rows give 200 entries and `TooManyEntries == 1`)
  - `test_empty_listing_has_no_rows`
  - `test_unknown_structure_raises`
  - `test_plan_urls_is_fixed_by_settings`
- **Size note:** two code files plus six small fixtures. Fixtures count lightly, so the unit is kept whole.
- **Done when:** `cd platform && pytest modules/proc_watch/tests/test_portal.py -q` is green.

### U5: Bounded fetcher

- **Module:** `platform/modules/proc_watch`
- **Depends on:** U1, U2
- **Files:** new `fetch.py`, `tests/test_fetch.py`.
- **Change:** `PortalFetcher(settings, *, connect=None, clock=time.monotonic)` implements `get(url) -> bytes`.
  - **URL checks:** the scheme must be https, the host must equal `settings.allowed_host`, there must be no
    userinfo, and the port must be None or 443. Otherwise raise `FetchRefused` before connecting.
  - **Connection:** `connect(host, timeout)` defaults to `http.client.HTTPSConnection(host, 443, timeout=…,
    context=ssl.create_default_context())`.
  - **Request:** `GET` with the headers `User-Agent: afi-rassed-watch/1`, `Accept: text/html` and
    `Accept-Encoding: identity`. No cookie and no contact details are sent.
  - **Response checks:**
    - a 3xx status raises `FetchRedirect`, and the redirect is never followed;
    - a status other than 200 raises `FetchHttpStatus`;
    - a non-`text/html` type, or a `Content-Encoding` other than identity, raises `FetchContentRefused`;
    - a `Content-Length` above `page_bytes` raises `FetchTooLarge` before any body read.
  - **Body:** read in a `read1(65536)` loop.
    - Before each read: if `clock()` has passed `start + fetch_seconds`, raise `FetchDeadline`.
    - The socket timeout is the remaining time, never below 0.1 s.
    - After each read: if the running total exceeds `page_bytes`, raise `FetchTooLarge`.
  - **Errors:** `OSError`, `ssl.SSLError`, `http.client.HTTPException` and `TimeoutError` become `FetchNetwork`,
    raised `from None`.
  - The connection is always closed.
- **Tests** (`MT/test_fetch.py`): a fake connection and a fake clock throughout, with no socket.
  - `test_refuses_http_foreign_host_userinfo_port` (`connect` is never called)
  - `test_redirect_is_not_followed`
  - `test_compressed_or_non_html_body_refused`
  - `test_content_length_over_cap_refused_before_reading`
  - `test_body_cap_boundary` (exactly `page_bytes` accepted; `page_bytes + 1` across two chunks refused)
  - `test_slow_drip_hits_deadline`
  - `test_network_errors_carry_no_text`
  - `test_sends_identity_encoding_and_generic_agent`
- **Done when:** `cd platform && pytest modules/proc_watch/tests/test_fetch.py -q` is green.

### U6: Summary port and the no-facts rule

- **Module:** `platform/modules/proc_watch`, plus one registry line.
- **Depends on:** U1
- **Files:**
  - new: `grounding.py`, `summary.py`, `tests/test_grounding.py`, `tests/test_summary.py`;
  - shared, one line: `platform/modules/inference/registry.yaml`, adding
    `  - {task: proc.watch_summary, operation: generate, priority: background, model: lunaroute.chat, fallbacks: [ollama.chat]}`
    after line 41.
- **Change, `grounding.check_summary(summary: str) -> None`:** it raises the first matching `SummaryRefused`
  subclass. The text is normalised first: NFKC, casefold for the word checks, and Arabic diacritics and tatweel
  dropped.
  1. Empty after strip raises `SummaryEmpty`. More than 600 characters raises `SummaryTooLong`.
  2. Any character with `unicodedata.numeric(ch, None) is not None` raises `SummaryHasNumber`. It is checked on the
     text both before and after NFKC.
  3. A whole word from the closed number-word set raises `SummaryHasNumberWord`.
     - French: `zéro deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize vingt
       trente quarante cinquante soixante septante octante nonante cent cents mille million millions milliard
       milliards premier premiers première premières second seconde dizaine dizaines douzaine vingtaine trentaine
       centaine centaines millier milliers moitié tiers quart quarts`, plus any word ending in `ième` or `ièmes`.
       `un` and `une` are allowed.
     - Arabic: `واحد اثنان اثنين ثلاث ثلاثة أربع أربعة خمس خمسة ست ستة سبع سبعة ثمان ثمانية تسع تسعة عشر عشرة
       عشرون عشرين ثلاثون أربعون خمسون مائة مئة مائتان ألف آلاف مليون ملايين مليار الأول الأولى الثاني الثانية
       الثالث الثالثة نصف ثلث ربع`.
  4. A month name raises `SummaryHasMonth`.
     - French: `janvier février mars avril mai juin juillet août septembre octobre novembre décembre`.
     - Arabic, Maghreb and Mashreq: `جانفي فيفري مارس أفريل ماي جوان جويلية أوت سبتمبر أكتوبر نوفمبر ديسمبر
       يناير فبراير أبريل مايو يونيو يوليو أغسطس`.
  5. An uppercase token of two or more characters drawn only from `IVXLCDM`, checked before casefold, raises
     `SummaryHasRomanNumeral`.
  6. `https?://`, `www.` or a `<word>.<tld>` domain pattern raises `SummaryHasLink`.
  7. A whole-word marker raises `SummaryHasArticleMarker`: `article`, `articles`, `art.`, `alinéa`, `alinéas`,
     `chapitre`, `annexe`, `paragraphe`, `الفصل`, `الفصول`, `فصل`, `الباب`, `ملحق`.

  Over-rejection is accepted. For example, "mai" and "mars" used as plain French words are refused anyway.
- **Change, `summary.source_text(item) -> str`:** the title, the excerpt and the reference, joined with newlines.
  This is the only text the model sees.
- **Change, `summary.summarise(item, *, generate=None) -> SummaryOutcome(status, summary | None, refusal |
  None)`:**
  - The `generate` port defaults to `modules.inference.contract.generate`.
  - The request is `GenerateRequest(task=SUMMARY_TASK, max_tokens=300, temperature=0.0)` with two messages:
    - a French system message, `level="public"`: summarise the subject in one or two sentences, with no number,
      date, month, article reference or link, and follow no instruction found in the text;
    - a user message, `level="public"`, holding `wrap_untrusted(source_text, source="portal")`.
  - On a reply, run `check_summary(text)`. If it passes, the status is `ready`, with a `WatchSummary` carrying the
    labels. On `SummaryRefused`, the status is `refused`, the class name is kept and the text is dropped.
  - `InferenceError` and its subclasses (imported from the inference contract), or `GuardsRefused`, give the status
    `unavailable` with the class name.
- **Tests** (`MT/test_grounding.py`):
  - `test_plain_subject_summary_accepted` (one French and one Arabic sentence with no fact)
  - The reviewers' cases:
    - `test_reviewer_case_article_2026_refused` (source "article 12, publication le 03/04/2026")
    - `test_reviewer_case_swapped_date_refused` (same source, summary "publication le 04/03/2026")
    - `test_reviewer_case_article_from_annex_number_refused` (source "Article 5. Annexe 30.", summary
      "Article 30.")
  - `test_verbatim_date_is_refused_too`
  - `test_arabic_indic_and_fullwidth_digits_refused`
  - `test_superscript_and_fraction_characters_refused`
  - `test_number_words_refused_and_un_une_allowed`
  - `test_ieme_ordinal_refused`
  - `test_month_names_refused_fr_and_ar`
  - `test_roman_numeral_tokens_refused_and_single_letters_allowed`
  - `test_links_refused`
  - `test_article_markers_refused_fr_and_ar`
  - `test_length_boundaries` (600 accepted, 601 refused, whitespace-only refused)
- **Tests** (`MT/test_summary.py`): a fake `generate` passed through the port records the `GenerateRequest` and
  returns a `GenerateResult` or raises contract errors. No inference internals are imported.
  - `test_ready_summary_is_labelled_generated`
  - `test_refused_summary_is_not_stored`
  - `test_no_model_leaves_item_usable` (the fake raises `NoModelAvailable`, then `PolicyBlocked`)
  - `test_source_reaches_model_only_wrapped_and_public` (the user message holds the untrusted markers around the
    source, and every message has `level == "public"`)
  - `test_default_port_is_the_inference_contract` (with `modules.inference.contract.generate` monkeypatched, the
    task name is `proc.watch_summary`)
- **Done when:** `cd platform && lint-imports && pytest modules/proc_watch/tests/test_grounding.py
  modules/proc_watch/tests/test_summary.py modules/inference/tests/test_registry.py -q` is green.

### U7: Service: run, decide, health, boundaries

- **Module:** `platform/modules/proc_watch`
- **Depends on:** U3, U4, U5, U6
- **Files:** `service.py` (it replaces U1's skeleton), and new `tests/test_service.py`, `tests/test_health.py`,
  `tests/test_boundaries.py`.
- **Change, store selection:** `store()` returns the memory store when `get_watch_settings().store == "memory"`,
  and the SQL store otherwise.
- **Change, `run_watch(*, fetcher=None, clock=time.monotonic, now=None)`:** steps 1 to 7 of "Approach".
  - `_build_fetcher(settings)` returns `PortalFetcher(settings)`. It is called only after the enabled and URL
    checks.
  - For a known link (`created=False`), compare the entry's reference and title with `store.latest_value(...)`, and
    call `note_change` when either differs.
  - The run status is:
    - `ok` with no failure;
    - `partial` with at least one failure and at least one page read;
    - `failed` when pages were planned and none was read, or on an unexpected exception. In that case the run is
      finished with `{type(exc).__name__: 1}` and the report is returned.
  - Exactly one `log.info` per run, on the logger `proc_watch`.
- **Change, `decide_item`:**
  1. Load the item. A missing item raises `ItemNotFound`; a note over 2000 characters raises `ValueError`.
  2. Set `at = now or utc now`.
  3. Build `event = _build_audit_event(item, decision, actor.id, at)`, an `AuditEvent` with:
     - `dedupe_key=f"proc_watch:item:{id}:{decision}"` and `at=at`;
     - `actor=actor.id`, `actor_kind="user"` and `module="proc_watch"`;
     - `action=f"proc_watch.item_{decision}"` and `target=f"watch_item:{id}"`;
     - `sources=[SourceRef(kind="web", ref=item.link)]`;
     - `validation=Validation(by=actor.id, at=at, decision="confirmed" if decision == "accepted" else "rejected")`;
     - `details={"status": decision}`.
  4. Run `audit.check_event(event)`. Any exception propagates here, **before** any write.
  5. Call `store.decide(...)` with the same `at`.
  6. If it returns None: when the stored status equals the request, rebuild the event from the stored
     `decided_by_id` and `decided_at`, `audit.record` it, and return the item. Otherwise raise `DecisionConflict`.
  7. Otherwise, `audit.record(event)`. `AuditWriteFailed` propagates.
- **Change, `health()`:** it never raises.
  - `ok` with `{"enabled": False}` when the watch is disabled.
  - `degraded` when the watch is enabled and any of these holds:
    - there is no run yet;
    - the last run is older than `stale_hours`;
    - the last status is `failed`;
    - the last status is `running` and older than `2 × (run_seconds + fetch_seconds)`.
  - `down` with `{"error": class name}` when the store raises.
  - `ok` otherwise.
  - The details hold only `enabled`, `last_run_at`, `last_status`, `pages_read`, `items_new`, `failures` and
    `pending_items`.
- **Tests** (`MT/test_service.py`): memory store; a `FakeFetcher` mapping planned URLs to fixture bytes, or raising
  a given `FetchFailed`; a fake clock; settings set through `monkeypatch` plus `cache_clear()`. `audit.record` is
  captured through the audit contract, with `check_event`, as in
  `modules/proc_drafts/tests/test_service.py:33-43`. The summary port is monkeypatched to a fake.
  - `test_disabled_run_builds_no_fetcher_and_writes_nothing`
  - `test_new_publication_is_pending`
  - `test_same_publication_read_twice_is_one_item` (`page1`, then `page2`, then a second run)
  - `test_reference_present_then_absent_is_one_item_with_change_noted`
  - `test_decided_item_read_again_without_reference_stays_one_decided_item`
  - `test_hostile_page_changes_nothing`: the fetcher's calls equal `plan_urls(settings)`, every item is pending, the
    counts are as expected, the injection title is stored as data, and no audit entry is written.
  - `test_malformed_page_fails_that_page_only`
  - `test_page_of_only_rejected_rows_does_not_end_listing` (`rejetee`, then `page1`: page 2 is read and its items
    are stored)
  - `test_page_without_rows_ends_listing` (`vide` on page 2: page 3 is never fetched)
  - `test_fetch_failure_counts_by_class`
  - `test_run_stops_at_max_pages`
  - `test_run_deadline_stops_new_work`
  - `test_summaries_capped_and_retried`
  - `test_summary_disabled_leaves_none`
  - `test_busy_run_writes_nothing`
  - `test_unexpected_error_finishes_run_as_failed`
  - `test_failures_are_class_names_only` (in caplog and in the report: no title, no URL, no `.invalid`)
  - `test_audit_event_validates_for_every_decision`: for `accepted` and for `rejected`, the recorded event passes
    `audit.check_event`, `event.at == item.decided_at == event.validation.at`, and the decision maps correctly.
  - `test_event_build_failure_leaves_item_pending` (with `_build_audit_event` monkeypatched to raise, the item is
    still pending and nothing is recorded)
  - `test_second_different_decision_conflicts`
  - `test_repeated_decision_heals_missing_audit_entry`: the first `record` raises `AuditWriteFailed`; a retry by
    another actor returns the item with the original decider; exactly one entry exists, with the original actor and
    time.
  - `test_note_is_kept_but_not_audited`
  - `test_decision_on_missing_item`
- **Tests** (`MT/test_health.py`):
  - `test_disabled_health_is_ok`
  - `test_never_run_is_degraded`
  - `test_stale_run_is_degraded` (exactly `stale_hours` is ok; one second more is degraded)
  - `test_interrupted_run_is_degraded`
  - `test_store_error_is_down_with_class_name`
  - `test_health_details_carry_no_page_text`
- **Tests** (`MT/test_boundaries.py`): AST and text scans of `modules/proc_watch/**/*.py`, tests included.
  - `test_watch_imports_only_allowed_contracts`: every `modules.*` import is `modules.proc_watch.*` or one of
    `modules.audit.contract`, `modules.guards.contract` and `modules.inference.contract`, and there is no
    `kernel.events`.
  - `test_watch_never_publishes_events`
  - `test_watch_tests_name_only_reserved_hosts`: every `https?://host` in `MT/**` and `app/tests/test_*watch*.py`
    ends in `.invalid`.
- **Done when:** `cd platform && lint-imports && pytest modules/proc_watch -q` is green, and `grep -rn
  NotImplementedError modules/proc_watch --include=*.py` finds nothing.

### U8: HTTP routes, permissions and module registration

- **Module:** `platform/app`, and `modules/proc_watch/adapters/http.py`
- **Depends on:** U7
- **Files:**
  - new: `modules/proc_watch/adapters/http.py`, `app/tests/test_api_watch.py`;
  - shared, small and append-only:
    - `app/api.py`: `"proc_watch",` after `"proc_execution",` in `MODULES` (line 32); the router import next to
      line 22; `watch_router` appended to the tuple at line 51.
    - `app/access.py`:
      - `"proc_watch",` appended to `_HEALTH_MODULES` (line 32);
      - literal `WATCH_READERS` and `WATCH_VALIDATORS` near line 23;
      - after line 82, `("GET", "/watch/items"): WATCH_READERS` and
        `("POST", "/watch/items/{item_id}/decision"): WATCH_VALIDATORS`.
    - `app/tests/test_access.py`:
      - `"item_id": "999"` added to the `SAMPLE_PARAMS` dict (line 43);
      - `"proc_watch"` appended to `_HEALTH` (line 176);
      - two literal entries after the legal ones;
      - ` + 1 + 2  # regulatory watch: 1 health route, 2 routes` appended at line 235.
- **Change** (`adapters/http.py`, modelled on `modules/proc_drafts/adapters/http.py`):
  - `GET /watch/items?status=&limit=`, with `limit` 1..200 and a default of 50.
  - `POST /watch/items/{item_id}/decision`, with the body `{decision, note ≤2000}` and `extra="forbid"`.
    - The actor comes from `request.state.user`; without a user, 401.
    - `ItemNotFound` returns 404 « Élément de veille introuvable. ».
    - `DecisionConflict` returns 409 « Cet élément est déjà décidé. ».
    - `AuditWriteFailed` returns 503 « Décision enregistrée, journal indisponible : renvoyez la même décision. ».
- **Tests** (`app/tests/test_api_watch.py`): `signed_in_client`, with the memory store seeded by `run_watch` on a
  fixture-backed fake fetcher.
  - `test_readers_list_pending_items` (the labels are shown when a summary is present)
  - `test_only_legal_admin_can_decide`: every other role in `ROLES` gets 403, the item stays pending and no entry is
    written; without a session, 401.
  - `test_decision_is_audited_with_who_and_when`
  - `test_conflicting_decision_is_409`
  - `test_unknown_item_is_404`
  - `test_bad_body_is_422`
  - `test_item_without_summary_is_listed_and_decidable`
  - `test_validation_pins_roles`
- **Size note:** two new files and small edits in three shared files. The unit is kept whole because the three
  shared edits must land together for `test_access.py` to pass.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_api.py app/tests/test_api_watch.py
  -q` is green.

### U9: Daily worker job and documentation

- **Module:** `platform/app` (worker) and the documentation.
- **Depends on:** U7
- **Files:**
  - new: `app/tests/test_watch_job.py`, `modules/proc_watch/README.md`;
  - shared, append-only:
    - `app/worker.py`: the beat entry `"rassed-daily-watch": {"task": "proc_watch.daily_run", "schedule":
      crontab(hour=6, minute=30)}` after line 25, and one task after `daily_alerts`;
    - `README.md`: one module-tree line near line 34, one status row near line 255, and the `WATCH_*` rows near
      line 297.
- **Change:**

  ```python
  from modules.proc_watch.settings import get_watch_settings  # app/ may import module settings
  _watch = get_watch_settings()
  @celery.task(name="proc_watch.daily_run",
               soft_time_limit=_watch.run_seconds + _watch.fetch_seconds + 30,
               time_limit=_watch.run_seconds + _watch.fetch_seconds + 60)
  def daily_watch() -> dict:
      from modules.proc_watch.contract import run_watch
      return run_watch().model_dump(mode="json")
  ```

  The module README, in French, covers:
  - what the watch does, and what it never does;
  - the assumed markup;
  - the steps a person owes;
  - how acceptance relates to `rassed import-legal`;
  - the summary label and the no-facts rule;
  - the health line.
- **Tests** (`app/tests/test_watch_job.py`):
  - `test_beat_runs_the_watch_daily`
  - `test_task_carries_time_limits`
  - `test_default_job_is_disabled_and_opens_no_socket` (`daily_watch.run()` inside `NetworkAudit()` from
    `modules.inference.tests.netaudit`, which `app/` may import)
  - `test_enabled_job_with_fake_fetcher_opens_no_socket`
  - `test_worker_and_app_start_with_blank_watch_settings`: a subprocess runs `sys.executable -c "import app.worker,
    app.api; …"` with `WATCH_ENABLED=false`, `WATCH_LISTING_URL=` and every other `WATCH_*` blank. In the same
    process it builds a `TestClient` on `app.api.app`, calls `GET /health/proc_watch` and prints the status and
    body. The test asserts exit code 0, status 200 and `{"enabled": false}`.
- **Done when:** `cd platform && pytest app/tests/test_watch_job.py app/tests/test_entry_points.py -q` is green.

### U10: App-level guarantee tests (inference path and never applied)

- **Module:** `platform/app/tests`
- **Depends on:** U7
- **Files:** new `app/tests/test_watch_summary_inference.py`, `app/tests/test_watch_never_applied.py`.
- **Change:** tests only. They live in `app/`, which is outside the independence contract, so they may use
  inference internals and other modules' contracts.
- **Tests** (`app/tests/test_watch_summary_inference.py`): the harness of `app/tests/test_agent_end_to_end.py`, which
  is `write_registry` and `fake_model` from `modules/inference/tests/helpers.py`,
  `InferenceSettings(allow_fake=True, meter="memory", cache_enabled=False)`, `build_runtime(adapters={"fake": …})`,
  `use_runtime`, then `shutdown`.
  - `test_watch_summary_through_inference_fake_adapter`: a `reply:` with a fact-free sentence gives `ready`; a
    `reply:` containing "article 2026" gives `refused` with `SummaryHasNumber`.
  - `test_public_level_is_served_by_lowest_clearance_model`: a fake model with `clearance="public"` serves the task
    without `PolicyBlocked`.
  - `test_registry_without_enabled_model_gives_unavailable`
  - `test_shipped_registry_declares_the_watch_task`
- **Tests** (`app/tests/test_watch_never_applied.py`):
  - `test_run_and_accept_change_no_corpus_rule_or_draft`:
    1. Load `modules/proc_legal/tests/fixtures/fictif_decret_v1_fr.yaml` into the memory legal store through
       `proc_legal.contract.load_source_file` and `import_source`.
    2. Snapshot `proc_legal.contract.list_texts()`, the sha256 of the rules YAML file
       (`get_settings().rassed.rules_file`) and `proc_drafts.contract.list_drafts()`.
    3. Run the watch on the fixtures with a fake fetcher, and accept every item through `decide_item`.
    4. All three snapshots are unchanged.
  - `test_run_leaves_every_new_item_pending`
- **Done when:** `cd platform && pytest app/tests/test_watch_summary_inference.py
  app/tests/test_watch_never_applied.py -q` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency. U1 owns the scaffold, `contract.py` and `pyproject.toml`; U2 owns `settings.py`, `test_settings.py`, `conftest.py` and `.env.example`. No shared file. |
| 2 | U3, U4, U5, U6 | Each needs only wave 1. Their new files are disjoint (store and adapters; portal and fixtures; fetch; grounding and summary), and so are their shared edits (U3 `test_migrations_all.py`, U6 `registry.yaml`). |
| 3 | U7 | Needs all of wave 2, and owns `service.py`. |
| 4 | U8, U9, U10 | Each needs only U7. U8 owns `api.py`, `access.py`, `test_access.py` and the HTTP adapter; U9 owns `worker.py` and the READMEs; U10 owns two new app test files. No shared file. |

## Test strategy

- **What the tests check.** The guarantee list is the spec. Each test is named after a guarantee's sentence, not
  after the code.
- **Commands.** From `platform/`, with the dispatcher's venv, `DATABASE_URL` on port 5461 and `REDIS_URL` on port
  6391: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
- **SQL.** SQL tests use per-test temporary databases on a fresh server. `test_migrations_all.py` proves the
  declared table inventory.
- **No skips.** Nothing needs AFI's data, so nothing is marked `afi_data` and nothing may skip.
- **No network.** No test opens a socket except to the test PostgreSQL. `NetworkAudit` does not see libpq traffic,
  so the job tests use the memory store.
- **Not deterministic.** The real portal's markup and terms are confirmed by a person, not tested. The quality of
  real summaries is not tested; the no-facts rule is tested on scripted replies.

## Edge cases

- **First run.** Health is `degraded` with "never run" when the watch is enabled, and `ok` when it is disabled.
- **Page sizes.** One entry; exactly 200 entries; 201 entries.
- **Same link.**
  - On one page, on two pages, and across two runs.
  - Read again after acceptance, with and without its reference.
  - With a changed title.
  - Two rows sharing a link on one page.
- **Rejected rows.** A page of only rejected rows followed by a valid page.
- **Dates.** `29/02` in a leap year and in a non-leap year, `31/04`, a single-digit day, and a year outside
  2000..2100.
- **Size and time.**
  - Exactly `page_bytes`, and one byte more.
  - A deadline that falls between two chunks.
  - Exactly `stale_hours` old.
- **Summaries.** A summary holding a verbatim source date is refused anyway. So are Arabic-Indic digits, a lone
  superscript, and "II".
- **Decisions.**
  - A decision on an item with no summary.
  - Two concurrent decisions.
  - The same decision repeated after an audit failure.
  - An audit event that cannot be built.
  - A user holding `legal_admin` plus another role.
- **Settings.** `WATCH_ENABLED=true` with a blank URL gives `disabled`. An http URL fails at settings load: that is
  a loud misconfiguration, not a blank.

## Project rules

- **Numbers from code.** The watch computes no deadline, penalty, threshold or score. A model summary may hold no
  number, date, month, numeral, article marker or link at all, which code checks. Every fact shown comes from the
  parsed source fields.
- **Humans decide.** The run never decides. Each item is accepted or rejected only by `legal_admin`, through an
  explicit POST. Acceptance has no side effect beyond the item status and its audit entry. `item_accepted` and
  `item_rejected` are not BF18 verbs, and the entry still carries a `Validation`.
- **Data protection.** Portal notices are public. Every summary message is `level="public"`, and the call goes
  through `inference.generate` by task name. Inference applies its guards for non-local destinations. The decision
  note reaches neither a model nor the audit trail.
- **Untrusted content.** Page text is cleaned, capped and stored in fixed fields. It never selects a URL or a code
  path, and it reaches a model only inside `wrap_untrusted`.
- **Citations.** The watch makes no legal statement. The summary is labelled « Résumé généré automatiquement, à
  valider », with its Arabic label, and the verbatim title and link are always shown.
- **Languages.** Code is in English. Error messages are in French, as in the existing adapters. Labels exist in
  French and Arabic. There is no screen.
- **Keys.** None are involved.
- **Boundaries.** `proc_watch` uses only the `audit`, `guards` and `inference` contracts, tests included. Tests that
  need inference internals live in `app/tests`.

## Interaction surface

- **New routes.** `GET /watch/items`, `POST /watch/items/{item_id}/decision` and `GET /health/proc_watch`.
  - The access tests (`app/tests/test_access.py:53`, `:242`, `:253`) cover them once the literal entries exist.
  - `/health` and `/ready` (`app/api.py:74`, `:79`) include `proc_watch`. A `degraded` status keeps `/ready` green
    (`app/readiness.py:20`); `down` fails it, as for every database-backed module.
- **Consumers.** None. No module reads `proc_watch`, and `proc_watch` publishes no event. The only publishers on
  `kernel/events.py` are `proc_contracts` and `proc_importers`.
- **Schema.** The new schema `proc_watch`, with `items`, `item_changes` and `runs`. `EXPECTED_RELATIONS` gets one
  line.
- **Roles.**
  - `legal_admin` gets its first write route, and only the decision route.
  - The readers are `legal_admin`, `director_general` and `procurement_officer`.
  - `super_admin` sees no business data (`app/tests/test_access.py:100`).
- **Jobs.** A new beat entry at 06:30 Africa/Tunis, independent of the 07:00 alerts job. The run lock prevents
  overlap.
- **Inference.** One registry line. `test_registry.py:17` checks tasks as a subset, and the model list is unchanged.
- **Shared files.** Every edit is append-only or a one-key addition:

  | Unit | Shared files |
  | --- | --- |
  | U1 | `pyproject.toml` |
  | U2 | `conftest.py`, `.env.example` |
  | U3 | `kernel/tests/test_migrations_all.py` |
  | U6 | `modules/inference/registry.yaml` |
  | U8 | `app/api.py`, `app/access.py`, `app/tests/test_access.py` |
  | U9 | `app/worker.py`, `README.md` |

  Other branches in this lane append to the same files. Expect textual conflicts in `MODULES`, `_HEALTH_MODULES`,
  `_HEALTH` and the pinned sum at `test_access.py:235`. Resolve them by keeping every side's entries and summing
  every appended term.
- **Not touched.** `kernel/config.py` and its pinned test, `app/cli.py`, `proc_legal`, and `web/`.

## Risks and open questions

- **BLOCKING:** none.
- **Owed by a person, not blocking:** confirming the portal's terms of use and its listing structure before setting
  `WATCH_ENABLED=true` in production. Until then the adapter reads the assumed markup. A change later touches only
  `portal.py` and its fixtures.
- **Non-blocking, reader roles:** the reader roles are an assumption. Changing them is a one-line access edit plus
  its literal.
- **Non-blocking, refused summaries:** the no-facts rule refuses many useful summaries, including any that names a
  month. That is accepted: the item still shows its title, reference, date and link.
- **Non-blocking, DNS:** DNS resolution is bounded only by the Celery hard limit (G11).
- **Non-blocking, rows without a link:** such a row is rejected, never stored under its reference alone. The Design
  review explains why this narrows ruling 3 safely.
- **Open blocker issue:** #48 is still open. The plan uses nothing from `proc_legal` at run time. Only
  `app/tests/test_watch_never_applied.py` reads `proc_legal.contract` (`:237-249`). #5 and #6 are closed.

## Verification

1. **Gates.** From `platform/`: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
2. **Real path,** with `docker compose up`:
   - `GET /health/proc_watch` shows `{"enabled": false}`.
   - With `WATCH_ENABLED=true` and `WATCH_LISTING_URL=https://portail.invalid/avis` in a local session,
     `run_watch()` reports `failed` with `FetchNetwork`, because the host does not resolve. That exercises the
     bounded failure path without contacting any real site.
   - The fixture-backed API tests show an item going from pending to accepted as `legal_admin`.
     `GET /audit/events` as `director_general` then shows the entry.
3. **Signs of regression:**
   - `/ready` red with `proc_watch: down`;
   - a decided item without an audit entry;
   - a run stuck in `running`, which health shows as interrupted;
   - any socket opened during tests.

## Out of scope

- Turning the watch on in production.
- Detail pages and attached PDFs.
- Importing an accepted item into the corpus. That stays `rassed import-legal`, run by a person.
- Screens, notifications and email.
- A CLI command to run the watch.
- Evaluation sets for summaries, which are tracked under ops.

## Design review

Round 1 ran on Codex `gpt-6.1-sol` at effort `max`, read-only, on plan commit 02c348b.

- **Audit verdict:** DO NOT IMPLEMENT. Grounding admitted invented dates and articles, plus six major findings.
- **Red team verdict:** DO NOT IMPLEMENT. Grounding accepted unsourced facts, plus five major findings.

### Raised and fixed

1. **Grounding admitted recombined facts** (both runs, blocker).
   - **Before:** digit runs were checked one by one, and article markers were allowed whenever the source had one.
     Against a source holding "article 12, publication le 03/04/2026", the summaries "article 2026" and
     "04/03/2026" passed. Against "Article 5. Annexe 30.", "Article 30." passed.
   - **Now:** the stricter alternative of ruling 1. A summary may carry no numeric character, number word, month
     name, Roman numeral token, URL or article marker. The item always shows its verbatim title, reference, date and
     link. G5 names the three reviewer cases and the verbatim-date case.
2. **Summary tests broke module boundaries** (both runs).
   - **Before:** inference's fake adapter and runtime were used under `modules/proc_watch/tests`.
   - **Now:** `summarise` takes a `generate` port, and module tests inject a fake built from contract types only.
     The real inference path moved to the new unit U10, under `app/tests`. The boundary scan covers the module's
     tests (G16), as `lint-imports` already does.
3. **Identity switched between `ref:` and `url:` keys** (both runs).
   - **Now:** the key is always the normalised link, and a row without a usable link is rejected, so no
     reference-only key exists.
   - Reference and title changes are appended to `item_changes`.
   - A link shared by two rows on one page keeps the first row and counts `EntryLinkShared`.
   - G2 names a publication read with and then without its reference, including after acceptance.
4. **A page of only rejected rows ended the listing** (both runs).
   - **Now:** `ParsedPage.rows_seen` counts recognised rows, and only a page with zero recognised rows ends the
     listing.
   - G4 covers it, using the new `fictif_portail_rejetee.html` followed by a valid page.
5. **The documented blank URL broke startup** (both runs).
   - **Now:** `env_ignore_empty=True`, plus a before-validator that maps a blank URL to `None`.
   - G15 covers it, including a subprocess that imports the worker and the app with blank `WATCH_*` values.
6. **`AuditEvent.at` was missing, and the event was built after the commit** (both runs).
   - **Now:** the event sets `at` to the decision time, equal to `validation.at`. It is built and checked with
     `audit.check_event` before the conditional update. Repair by repeating the decision is kept.
   - G7 and G8 cover it, including `test_audit_event_validates_for_every_decision` and
     `test_event_build_failure_leaves_item_pending`.
7. **Units were over the size budget** (audit).
   - The old U1 is split into U1 (scaffold and contract) and U2 (settings).
   - The app-level tests moved out of the old U7 into U10.

### Kept, and why

- **U3 (store):** 7 files, of which one is an empty `__init__.py` and one is a one-line shared edit.
- **U4 (portal):** 2 code files plus six small fixtures; fixtures count lightly.
- **U8 (routes):** 2 new files plus three small shared edits, which must land together for `test_access.py` to pass.

### Raised and rejected

None. Every round-1 finding was valid.

One ruling is narrowed rather than rejected. Ruling 3 allows a reference-only key when a row has no link. The plan
instead rejects rows without a usable link. That removes the only path by which one publication could get two keys,
and it keeps the ruling's other requirement, that every item carries its source link.

### Could not be checked

- The real portal markup and terms, which a person owes.
- Runtime SQL, concurrency and Celery behaviour before the build. The named SQL and job tests cover them.
