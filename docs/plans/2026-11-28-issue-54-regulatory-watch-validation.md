# Rassed: regulatory watch held for validation

- **Issue:** #54 (kata `hct4`)
- **Status:** Draft, revision 3 (after audit round 2 and the dispatcher's final ruling)
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_watch` (new), `platform/app` (routes, access, worker, app-level tests),
  `platform/kernel/tests/test_migrations_all.py`, `platform/conftest.py`, `platform/pyproject.toml`, `.env.example`,
  `README.md`
- **Plan item:** R1-13 · phase 1 · wave 2
- **Base branch:** `issue-48-legal-corpus-article-version` (head `0a0f9e6`: `origin/main` 51d2827 plus the
  unmerged legal-corpus work). It is not `main`. The pull request targets that branch, or `main` once #48 has merged.
- **Branch / worktree:** `issue-54-regulatory-watch-validation` at
  `/home/godsliker/AFI-wt/issue-54-regulatory-watch-validation`
- **Date:** 2026-11-28

## Context

AFI's legal administrator has to notice when the public procurement portal publishes something new: a decree, a
circular, a guide or a model document. Nothing in Rassed watches the portal today. The legal corpus (`proc_legal`,
#48) is loaded only by a person running `rassed import-legal`.

The issue asks for three things: a daily read of the portal, a summary of new items, and a hold until the legal
administrator validates. It is done when a new publication appears as pending and is never applied on its own.

Several comments on #54 hold binding rulings: the scope ruling and the post-audit rulings, the last of which is
final. Together they require the following:

- **The portal:** one adapter behind a setting that is off by default, tested only on invented saved pages.
- **Untrusted data:** fetched pages are data, never instructions.
- **Pending items:** each new publication is recorded as pending, idempotently, and never applied: no corpus
  import, no rule change, no confirmation.
- **Validation:** a legal administrator accepts or rejects each item, and the decision is audited.
- **The summary:** the "summary of new items" is a **digest built by code**. For each run it gives the number of
  new publications and, for each one, its verbatim title, reference, publication date and link as read. No model
  is called in this issue. Model-written summaries move to a follow-up issue (see "Follow-up issues").
- **The job:** a bounded daily worker job with a health line.
- **Routes:** one read route and one validation route, each with its permission entry. No screen.

A person still owes two confirmations before the setting is turned on in production: that the portal's terms allow
automated reading, and what its page structure is.

The repository is public. The pages used in tests are invented: they use made-up words, the reserved host
`portail.invalid`, and the `fictif_` file prefix.

## Current state

All paths are relative to `platform/` in the worktree.

**Where the watch could live**

- `modules/proc_legal/migrations/proc_legal_0002_corpus.py`: every corpus table has `BEFORE UPDATE OR DELETE` and
  `BEFORE TRUNCATE` triggers that call `proc_legal.refuse_change()`. The corpus is write-once. It has no pending or
  validation concept; its statuses are `imported|unchanged`.
- `modules/proc_legal/contract.py:243`: `import_source(...)` is the only door into the corpus. `app/cli.py:130`
  calls it from `_import_legal`, and `cli.py:216` registers `import-legal` with no role check.
- `kernel/migrations/__init__.py:23`: `OWNER_NAME = ^[a-z][a-z0-9_]*$`. Every `modules/*/` folder that holds a
  `contract.py` and a `migrations/` folder is discovered automatically, with its own schema and version table.
- Tests that pin the shape of every module:
  - `app/tests/test_architecture.py:15-18` requires `__init__.py`, `contract.py`, `service.py` and
    `tests/__init__.py`.
  - `app/tests/test_schema_isolation.py`, around line 161, requires exactly one root revision `<module>_0001` and
    `SCHEMA` literals equal to the module name.
  - `kernel/tests/test_migrations_all.py:33` keeps `EXPECTED_RELATIONS`, the list of each schema's tables; `:42`
    is the `proc_drafts` example.
- `pyproject.toml:65-75`: the import-linter independence contract covers module test packages too. A module's
  tests may import other modules only through `contract.py`.

**Prior art: pending, then a person decides, audited** (`proc_drafts`)

- `modules/proc_drafts/contract.py`:
  - `:36` `VALIDATOR_ROLES`
  - `:60` `Actor(id, name)`
  - `:132` `list_drafts(...)`
  - `:146` `validate_draft(...)`
- `modules/proc_drafts/service.py:78-92` `_audit`: an `AuditEvent` carrying a `Validation`, with no note copied in.
- `app/access.py:23` `DRAFT_VALIDATORS`, and the POLICY entries at `:73-74`.
- The adapter reads `request.state.user`, which `enforce_access` sets (`app/access.py:108-115`).

**Audit** (`modules/audit/contract.py`)

- `:62` `AuditEvent.at: AwareDatetime` is required, separately from `Validation.at` (`:51-55`).
- `:190` `record(event)` is append-only, with one entry per `dedupe_key`.
- `:20` `BF18_VERBS`.
- `check_event` forbids personal-data keys, and `note`, `comment` and `message` in `details`.
- `AuditWriteFailed` is raised after the caller's state has committed.

**Roles and access**

- `modules/identity/contract.py:25`: `Role` includes `"legal_admin"`. Today it appears only in read rules
  (`app/access.py:63`, `:75-76`, `:80-82`).
- `app/access.py:34` `POLICY`: a route without an entry gets DENY (`:115`).
- `app/access.py:28-33` `_HEALTH_MODULES` must equal `app/api.py:27-33` `MODULES`.
- `app/tests/test_access.py`:
  - `:235` pins the `LITERAL_MATRIX` length as a sum;
  - `:174-176` holds `_HEALTH`;
  - `:42-43` holds `SAMPLE_PARAMS`;
  - `:242` and `:253` call every role-restricted route with every role.

**Worker and settings**

- `app/worker.py:23-26` holds `beat_schedule`, and `:85-86` the thin task `proc_contracts.daily_alerts`. No task
  has a time limit, and there is no last-run record. Tests call `task.run()` (`app/tests/test_entry_points.py:17-42`).
- `modules/identity/settings.py:12-29` is the pattern for module-owned settings.
  `modules/identity/tests/test_settings_documented.py:21-30` checks them against `.env.example`.
- `kernel/tests/test_config.py:46-52` pins the kernel `Settings` field set, so the watch keeps its settings in its
  own module.
- `kernel/config.py:50` `rules_file` is a path relative to the repository; `:61-62` resolves it through
  `rules_path`.
- `pydantic-settings` is declared at `pyproject.toml:14` (2.16.3 is installed) and supports `env_ignore_empty`.
- `conftest.py:26-32` forces every `*_STORE` setting to `memory`.
- `app/readiness.py:20`: `ACCEPTED_STATUSES = {"ok", "stub", "degraded"}`.
- `kernel/health.py:9`: `ModuleHealth(module, status, db_schema, details)`. Module values sit inside `details`.

**HTTP and HTML**

- `modules/inference/adapters/http_client.py:264` `GuardedHttpClient` is POST-only, private to inference, and
  built on h11.
- `pyproject.toml:10-31` has no runtime HTTP library; `httpx` is dev-only. No HTML parser is declared or used.
- Python's `http.client` reads response headers inside `getresponse()` through several internal receives. A
  deadline check between `read1()` calls therefore does not bound headers or chunked metadata (found in round 2).

**Network in tests**

- Nothing blocks sockets globally.
- `modules/inference/tests/netaudit.py` `NetworkAudit` (`sys.addaudithook`) is usable from `app/tests`.
- `kernel/pytest_skip_gate.py` fails CI on any skip without `afi_data`.

**What does not exist**

- No watch module, table, setting, route, permission entry or job.
- No write route for `legal_admin`.
- No generic outbound GET client and no HTML parser.
- No per-job last-run record and no Celery time limit.
- No global network block in tests.

## Approach

**A new module, `proc_watch`.** Putting the watch inside `proc_legal` is rejected for three reasons:

- the corpus tables refuse UPDATE, while watch items change state;
- CLAUDE.md asks for one schema per module;
- a module that imports only the `audit` contract makes "never applied on its own" structural, and an import scan
  pins it.

No model is called, so the module imports neither `inference` nor `guards`. The cost is a set of append-only
registration pins in `app/` and `kernel/tests`, each listed under the unit that adds it.

**One run** (`run_watch()`)

1. Read `WatchSettings`. If the watch is not enabled or has no listing URL, return `disabled`: no fetcher is built
   and nothing is written.
2. Take the non-blocking run lock. If another run holds it, return `busy` and write nothing.
3. Insert a `runs` row with status `running`.
4. Build the fetch plan from settings only: the listing URL with `?<page_param>=1..max_pages`.
5. For each planned URL, while the run deadline has not passed:
   1. Fetch the page with the bounded fetcher.
   2. Parse it into `ParsedPage(rows_seen, entries, rejected)`.
   3. Store each entry separately. Insert it idempotently by its link key. If the link is already known, compare
      the reference, date text and title with their latest values, and append a change note when one differs.

   Errors in this step are handled as follows:
   - A storage failure on one item (any exception from the store) is counted in `items_failed` and under its
     class name in `failures`. The run moves on to the next entry.
   - A fetch or page failure is counted by class name, and the run moves on to the next page.
   - The listing ends early only on a page with zero recognised rows (`rows_seen == 0`).
6. Finish the run row with its counts and failures.
7. Log one line holding counts and class names only.

**The digest (the "summary of new items", built by code)**

- `RunDigest` holds the run id, its finish time, `new_count`, and one `DigestEntry` per item first seen in that run,
  ordered by item id.
- Each `DigestEntry` copies `item_id`, `title`, `reference`, `published_on_text` and `link` from the stored item,
  unchanged.
- The read route returns the latest finished run's digest next to the item list.
- No value in the digest is written by anything except the parser.

**Publication identity**

- The key is the normalised link:
  - scheme and host lowercased;
  - default port dropped;
  - fragment dropped;
  - path and query kept as they are.
- A row without a usable link is rejected, so the key never switches kind.
- The reference, date text and title from the first read are kept. A later read that differs only appends to
  `item_changes`.
- On one page, if two rows share a link with different titles, the second is rejected as `EntryLinkShared`.
- Across runs, a known link read with a new title produces a change note, never a new item.

**Rows that cannot be stored safely are rejected at parse time** (ruling 2)

A row is rejected and counted as `EntryControlCharacter` when any of its fields holds:

- a NUL;
- a lone surrogate;
- a bidi embedding, override or isolate control (U+202A..U+202E, U+2066..U+2069);
- any other `Cc` character.

Tab and newline are allowed only in the title and the excerpt, where they are collapsed to spaces. Before parsing,
the whole body's line endings are normalised (CRLF and CR to LF), as HTML input preprocessing does, so ordinary
pages are not rejected.

**One decision** (`decide_item()`)

1. Load the item.
2. Build the audit event and check it with `audit.check_event` **before** any write. Its `at` is the decision time.
3. Move the item from `pending` to its decision with a conditional update.
4. Record the event under the dedupe key `proc_watch:item:{id}:{decision}`.

- Repeating the same decision rebuilds the event from the stored decider and time, and records it again. That
  repairs an audit write that failed after commit, and never creates a duplicate.
- A different decision gets 409.
- Acceptance only marks the item "accepted for follow-up". Loading a text into the corpus stays
  `rassed import-legal`, run by a person.

**The fetcher** (ruling 3) puts one per-page budget over the whole exchange, using the standard library only (no
new dependency).

1. Check the URL: https, the configured host, no userinfo, port 443.
2. Resolve the host in a daemon thread joined with the remaining budget. If the budget runs out, raise
   `FetchDeadline`.
3. Start a watchdog, `threading.Timer(remaining)`. When it fires it sets `expired` and shuts down and closes the
   socket, so any blocked connect, TLS, header or body read fails at once.
4. Open TCP to the resolved address with a timeout of `min(remaining, read_seconds)`.
5. Wrap the socket in TLS with `ssl.create_default_context()` and `server_hostname=host`.
6. Attach the socket to `http.client.HTTPSConnection(host)` (`conn.sock = tls_sock`).
7. Before every phase and every `read1()`, set the socket timeout to `min(remaining, read_seconds)`.
8. Any error after `expired` is set becomes `FetchDeadline`. Other socket and TLS errors become `FetchNetwork`.

The fetcher follows no redirect, reads no proxy setting, asks for identity encoding, and caps the body at
`page_bytes`.

Alternatives rejected:

- the inference client is private and POST-only;
- `httpx` is a dev-only dependency;
- `urllib` follows redirects and proxies.

The Celery hard limit stays as a final backstop for the whole job.

**HTML.** The standard library's `html.parser` reads an **assumed** markup, which the invented fixtures reproduce.
A person confirms the real markup; changing it then touches only `portal.py` and its fixtures.

**Blank settings mean "not set".** The settings use `env_ignore_empty=True`, and a before-validator maps a blank
`listing_url` to `None`.

### Guarantees (each one sentence, each with the tests that fail if it breaks)

`MT` = `modules/proc_watch/tests/`. Paths are relative to `platform/`.

- **G1: never applied on its own, and no model.**
  - **Rule:** `run_watch` and `decide_item` write only to the `proc_watch` schema, plus one audit entry per
    decision. No file under `modules/proc_watch` (tests included) imports another module except through
    `modules.audit.contract`, and none imports `kernel.events`, `modules.inference` or `modules.guards`.
  - **Tests:**
    - `MT/test_boundaries.py::test_watch_imports_only_the_audit_contract`
    - `MT/test_boundaries.py::test_watch_never_publishes_events`
    - `app/tests/test_watch_never_applied.py::test_run_and_accept_change_no_corpus_rule_or_draft`
    - `app/tests/test_watch_never_applied.py::test_run_leaves_every_new_item_pending`
    - `lint-imports`
- **G2: the same publication read twice is one item.**
  - **Rule:** an item is keyed only by its normalised link. A known link read again creates nothing and leaves the
    item row unchanged, whatever its reference, title or decision state. A differing reference, date text or title
    is only appended to `item_changes`.
  - **Tests:**
    - `MT/test_store.py::test_same_key_twice_is_one_item[memory|sql]`
    - `MT/test_service.py::test_same_publication_read_twice_is_one_item`
    - `MT/test_service.py::test_reference_present_then_absent_is_one_item_with_change_noted`
    - `MT/test_service.py::test_decided_item_read_again_without_reference_stays_one_decided_item`
    - `MT/test_portal.py::test_link_normalisation`
    - `MT/test_portal.py::test_shared_link_on_one_page_keeps_first_row`
- **G3: a fetched page cannot change the watch's behaviour.**
  - **Rule:** the URLs a run fetches are computed from settings before the first fetch and never extended from page
    content. Page text is stored only in fixed, length-capped fields and reaches no model. The only effect page
    content can have is that a given row or page is accepted or fails.
  - **Tests:**
    - `MT/test_service.py::test_hostile_page_changes_nothing`
    - `MT/test_portal.py::test_base_href_meta_refresh_script_and_foreign_links_are_ignored`
    - `MT/test_service.py::test_malformed_page_fails_that_page_only`
- **G4: the listing is not cut short by bad rows.**
  - **Rule:** a run stops reading pages early only at a page with no recognised row at all, or at `max_pages`. A
    page whose recognised rows were all rejected does not stop it.
  - **Tests:**
    - `MT/test_service.py::test_page_of_only_rejected_rows_does_not_end_listing`
    - `MT/test_service.py::test_page_without_rows_ends_listing`
    - `MT/test_portal.py::test_rows_seen_counts_rejected_rows`
- **G5: the digest is the stored values, byte for byte.**
  - **Rule:** a run's digest lists exactly the items first seen in that run. Each digest value equals the stored
    item's `title`, `reference`, `published_on_text` and `link` byte for byte, and nothing else is in it.
  - **Tests:**
    - `MT/test_service.py::test_digest_values_equal_stored_items_byte_for_byte`
    - `MT/test_service.py::test_digest_lists_only_items_first_seen_in_that_run`
    - `app/tests/test_api_watch.py::test_listing_carries_latest_digest`
- **G6: a malformed row or one failed item never stops a run.**
  - **Rule:** a row whose link or fields hold a NUL, a lone surrogate, a bidi control or any other control
    character (tab and newline allowed only in the title and the excerpt) is rejected and counted at parse time. A
    storage failure on one item is counted in `items_failed` and under its class name, and the run continues with
    the next item.
  - **Tests:**
    - `MT/test_portal.py::test_href_with_embedded_nul_is_rejected_row`
    - `MT/test_portal.py::test_control_characters_rejected_per_field`
    - `MT/test_portal.py::test_lone_surrogate_rejected`
    - `MT/test_portal.py::test_crlf_page_is_not_rejected`
    - `MT/test_service.py::test_store_failure_on_one_of_three_items_is_isolated`
- **G7: validation needs the legal administrator role and is audited.**
  - **Rule:** only `legal_admin` may call the validation route; every other role gets 403 and changes nothing. A 200
    response means an audit entry exists for that item and decision, with the decider's id, `at` equal to the
    decision time, a `Validation` with the same time, and the action `proc_watch.item_<decision>`.
  - **Tests:**
    - `app/tests/test_api_watch.py::test_only_legal_admin_can_decide`
    - `app/tests/test_api_watch.py::test_decision_is_audited_with_who_and_when`
    - `app/tests/test_access.py::test_literal_matrix_every_role`
    - `MT/test_service.py::test_audit_event_validates_for_every_decision`
- **G8: the audit event is built before the commit.**
  - **Rule:** the event is built and checked against `modules.audit.contract` before the decision is written, so an
    event that cannot be built leaves the item pending. Repeating the same decision re-records under the same
    dedupe key and never creates a second entry.
  - **Tests:**
    - `MT/test_service.py::test_event_build_failure_leaves_item_pending`
    - `MT/test_service.py::test_repeated_decision_heals_missing_audit_entry`
    - `MT/test_service.py::test_second_different_decision_conflicts`
- **G9: a decided item is frozen.**
  - **Rule:** once an item is accepted or rejected, its row is immutable in both stores. No item, change note or run
    is ever deleted or truncated.
  - **Tests:**
    - `MT/test_store.py::test_decided_item_is_immutable[memory|sql]`
    - `MT/test_store.py::test_rows_refuse_delete_and_truncate` (SQL)
    - `MT/test_store.py::test_concurrent_decisions_one_wins` (SQL)
- **G10: the live portal is never contacted in tests.**
  - **Rule:** with default settings no fetcher is built, and `conftest.py` forces `WATCH_ENABLED=false`. The
    fetcher tests use an injected resolver pointing at a loopback server they start, and never call real DNS. Every
    URL in the watch's tests and fixtures is on a reserved `.invalid` host.
  - **Tests:**
    - `app/tests/test_watch_job.py::test_default_job_is_disabled_and_opens_no_socket`
    - `app/tests/test_watch_job.py::test_enabled_job_with_fake_fetcher_opens_no_socket`
    - `MT/test_fetch.py::test_tests_never_use_the_system_resolver`
    - `MT/test_boundaries.py::test_watch_tests_name_only_reserved_hosts`
- **G11: each page and each run is bounded in time and size.**
  - **Rule:** each page fetch ends within `fetch_seconds` plus one `read_seconds` margin, from resolution through
    connect, TLS and headers to the last body byte. Three mechanisms enforce this: a resolver thread joined with the
    remaining budget, a watchdog that closes the socket when the budget expires, and a socket timeout of
    `min(remaining, read_seconds)` before every read. Each page reads at most `page_bytes`. A run fetches at most
    `max_pages` pages, starts no fetch after `run_seconds`, and keeps at most 200 entries per page.
  - **Tests:**
    - `MT/test_fetch.py::test_slow_headers_hit_page_budget_on_loopback`
    - `MT/test_fetch.py::test_slow_body_hits_page_budget_on_loopback`
    - `MT/test_fetch.py::test_slow_resolver_hits_page_budget`
    - `MT/test_fetch.py::test_body_cap_boundary`
    - `MT/test_fetch.py::test_content_length_over_cap_refused_before_reading`
    - `MT/test_service.py::test_run_stops_at_max_pages`
    - `MT/test_service.py::test_run_deadline_stops_new_work`
    - `MT/test_portal.py::test_entry_cap_per_page`
    - `app/tests/test_watch_job.py::test_task_carries_time_limits`
- **G12: failures are named by class only.**
  - **Rule:** run reports, the health line and log lines carry exception class names and counts, never a URL, a
    title or page text.
  - **Tests:**
    - `MT/test_service.py::test_failures_are_class_names_only`
    - `MT/test_health.py::test_health_details_carry_no_page_text`
- **G13: runs never overlap.**
  - **Rule:** a run started while another holds the lock returns `busy` and writes nothing.
  - **Tests:**
    - `MT/test_store.py::test_run_lock_is_exclusive[memory|sql]`
    - `MT/test_service.py::test_busy_run_writes_nothing`
- **G14: the fetcher goes only where the settings say.**
  - **Rule:** it refuses any scheme but https, any host but the configured one, userinfo, and any port but 443. It
    follows no redirect, asks for identity encoding, and refuses a compressed or non-HTML body.
  - **Tests:**
    - `MT/test_fetch.py::test_refuses_http_foreign_host_userinfo_port`
    - `MT/test_fetch.py::test_redirect_is_not_followed`
    - `MT/test_fetch.py::test_compressed_or_non_html_body_refused`
    - `MT/test_fetch.py::test_default_transport_is_verified_tls`
- **G15: a disabled watch starts on blank settings.**
  - **Rule:** a blank `WATCH_*` value means "not set". With `WATCH_ENABLED=false` and `WATCH_LISTING_URL=` the
    worker and the API import and start, and `GET /health/proc_watch` answers with `details.enabled` false.
  - **Tests:**
    - `MT/test_settings.py::test_blank_settings_mean_unset`
    - `app/tests/test_watch_job.py::test_worker_and_app_start_with_blank_watch_settings`

## Shared definitions (all units read this)

**Settings** (`modules/proc_watch/settings.py`)

`WatchSettings(BaseSettings)` follows the pattern of `modules/identity/settings.py:12-29`:

- `SettingsConfigDict(env_prefix="WATCH_", env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True)`;
- the getter `get_watch_settings()` is wrapped in `@lru_cache`.

| Field | Env | Type, default, bounds |
| --- | --- | --- |
| `enabled` | `WATCH_ENABLED` | `bool = False` |
| `listing_url` | `WATCH_LISTING_URL` | `str \| None = None`. A before-validator maps blank or whitespace to `None`. Otherwise it must be https, with a host and with no userinfo, query or fragment; anything else raises `ValueError`. |
| `page_param` | `WATCH_PAGE_PARAM` | `str = "page"`, pattern `^[a-z_]{1,20}$` |
| `max_pages` | `WATCH_MAX_PAGES` | `int = 3`, 1..20 |
| `run_seconds` | `WATCH_RUN_SECONDS` | `float = 120`, >0, ≤900 |
| `fetch_seconds` | `WATCH_FETCH_SECONDS` | `float = 20`, >0, ≤60 |
| `read_seconds` | `WATCH_READ_SECONDS` | `float = 10`, >0, ≤60, and ≤ `fetch_seconds` (model validator) |
| `page_bytes` | `WATCH_PAGE_BYTES` | `int = 2_000_000`, 10_000..10_000_000 |
| `stale_hours` | `WATCH_STALE_HOURS` | `int = 36`, 1..168 |
| `store` | `WATCH_STORE` | `Literal["db", "memory"] = "db"` |

The property `allowed_host` is the lowercased host of `listing_url`, or `None`.

**Contract** (`modules/proc_watch/contract.py`): the exact surface.

```python
SCHEMA = "proc_watch"
ItemStatus = Literal["pending", "accepted", "rejected"]
Decision = Literal["accepted", "rejected"]
RunStatus = Literal["running", "ok", "partial", "failed", "disabled", "busy"]
ChangeField = Literal["reference", "published_on_text", "title"]
READER_ROLES = frozenset({"legal_admin", "director_general", "procurement_officer"})
VALIDATOR_ROLES = frozenset({"legal_admin"})
MAX_ENTRIES_PER_PAGE = 200
```

Models:

- `PortalEntry`
  - `link`: https, normalised; this is the key.
  - `title`: 1..500 characters.
  - `reference`: ≤120 characters, or None.
  - `published_on_text`: the cleaned date cell as read, ≤20 characters, or None.
  - `published_on`: a date parsed from that text, or None.
  - `excerpt`: ≤2000 characters, or None.
- `ParsedPage`: `rows_seen: int`, `entries: list[PortalEntry]`, `rejected: dict[str, int]`.
- `ItemChange`: `field: ChangeField`, `value: str | None`, `seen_at`, `run_id`.
- `WatchItem`: `id`, the `PortalEntry` fields, `first_seen_at`, `run_id`, `status`, `changes: list[ItemChange]`,
  `decided_by_id`, `decided_by`, `decided_at`, `decision_note`.
- `DigestEntry`: `item_id`, `title`, `reference`, `published_on_text`, `link`.
- `RunDigest`: `run_id`, `finished_at`, `new_count`, `entries: list[DigestEntry]`.
- `WatchListing`: `digest: RunDigest | None`, `items: list[WatchItem]`.
- `RunReport`: `run_id: int | None`, `status`, `started_at`, `finished_at`, the counts `pages_planned`,
  `pages_read`, `rows_seen`, `items_new`, `items_known`, `items_failed` and `changes_noted`, and
  `failures: dict[str, int]`.
- `Actor(id, name)`.
- `Fetcher`: a Protocol with `get(url: str) -> bytes`.

Errors. Each is built with no argument or with a fixed French message, never with page text. `WatchError(Exception)`
is the base of all of them.

- `ItemNotFound`, `DecisionConflict`.
- `FetchFailed`, with subclasses `FetchRefused`, `FetchRedirect`, `FetchHttpStatus`, `FetchContentRefused`,
  `FetchTooLarge`, `FetchDeadline`, `FetchNetwork`.
- `PageRejected`, with subclasses `PageStructureUnknown`, `PageDecodeFailed`.
- `EntryRejected`, with subclasses `EntryMissingField`, `EntryLinkRefused`, `EntryLinkShared`, `EntryTooLong`,
  `EntryControlCharacter`.
- `TooManyEntries`, used as a counter name.
- `RunDeadline`.

Functions (each delegates lazily to `service`):

- `run_watch(*, fetcher: Fetcher | None = None) -> RunReport`
- `list_items(*, status: ItemStatus | None = None, limit: int = 50) -> WatchListing`
- `latest_digest() -> RunDigest | None`
- `get_item(item_id: int) -> WatchItem`
- `decide_item(item_id, decision, actor, *, note=None, now=None) -> WatchItem`
- `health() -> ModuleHealth`

**Store protocol** (`modules/proc_watch/store.py`). Both the memory store and the SQL store implement it.

- `run_lock()`: a context manager yielding a non-blocking `bool`. The SQL store calls
  `pg_try_advisory_lock(hashtextextended('proc_watch:run', 0))` on a connection held for the block and released in
  `finally`. The memory store uses a `threading.Lock`.
- `start_run(at) -> int`.
- `finish_run(run_id, report)`, allowed only from `running`.
- `last_run()` and `last_finished_run()`, each returning `RunReport | None`.
- `insert_item(entry, run_id, at) -> tuple[WatchItem, bool]`: `ON CONFLICT (link) DO NOTHING`, then reads the
  existing row. Each call is its own transaction (`engine.begin()` per call), so a failure on one item leaves the
  others intact.
- `note_change(item_id, field, value, run_id, at)`, also its own transaction.
- `latest_value(item_id, field)`.
- `items_first_seen_in(run_id) -> list[WatchItem]`, ordered by `id`.
- `list_items(status, limit)`, `get_item(id)` and `count_pending()`.
- `decide(item_id, decision, actor, note, at) -> WatchItem | None`: a conditional
  `UPDATE ... WHERE status='pending' RETURNING`.
- `StoreRefused(WatchError)`: the memory store raises it wherever the SQL triggers refuse.

**Tables** (schema `proc_watch`)

- `items`
  - Columns:
    - `id`, a BigInteger identity;
    - `link`, unique and not null;
    - `title`, `reference`, `published_on_text`, `published_on date`, `excerpt`;
    - `first_seen_at timestamptz`, `run_id`, `status`;
    - `decided_by_id`, `decided_by_name`, `decided_at`, `decision_note`.
  - Checks: one on `status`, and `(status = 'pending') = (decided_at IS NULL AND decided_by_id IS NULL)`.
  - A `BEFORE UPDATE` trigger refuses the update when `OLD.status <> 'pending'`, or when it would change `link`,
    `title`, `reference`, `published_on_text`, `published_on`, `excerpt`, `first_seen_at` or `run_id`.
  - `BEFORE DELETE` and `TRUNCATE` refuse.
  - Indexes on `(status, id)` and `(run_id)`.
- `item_changes`
  - Columns: `id`, `item_id` (FK), `run_id`, `seen_at`, `field` (check), `value`.
  - UPDATE, DELETE and TRUNCATE all refuse.
- `runs`
  - Columns: `id`, `started_at`, `finished_at`, `status` (check), the count columns, `failures jsonb`.
  - A `BEFORE UPDATE` trigger refuses when `OLD.status <> 'running'`. DELETE and TRUNCATE refuse.
- Every trigger raises through `proc_watch.refuse_change()`, a copy of proc_legal's version that raises
  `insufficient_privilege`.

## Work units

### U1: Module scaffold and contract

- **Module:** `platform/modules/proc_watch`
- **Depends on:** none
- **Files:**
  - new: `modules/proc_watch/__init__.py`, `contract.py`, `service.py` (skeleton), `tests/__init__.py`,
    `migrations/proc_watch_0001_schema.py`;
  - shared, one line: `platform/pyproject.toml`, adding `"modules.proc_watch",` after `"modules.agent",` (line 73).
- **Change:**
  - `contract.py` exactly as in "Shared definitions".
  - `service.py` has one function per contract function, each raising
    `NotImplementedError("filled by the service unit")`, plus `_memory = None` and `_reset_memory_store()`. U6
    replaces all of it.
  - The root migration only creates the schema. Copy `proc_legal_0001_schema.py`, with `revision="proc_watch_0001"`
    and `down_revision=None`.
- **Tests:** `app/tests/test_architecture.py` and `app/tests/test_schema_isolation.py` pass with the new folder.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_architecture.py app/tests/test_schema_isolation.py -q`
  is green.

### U2: Settings

- **Module:** `platform/modules/proc_watch`
- **Depends on:** none (no file is shared with U1).
- **Files:**
  - new: `modules/proc_watch/settings.py`, `modules/proc_watch/tests/test_settings.py`;
  - shared, append-only:
    - `platform/conftest.py`: after line 32, add `os.environ["WATCH_STORE"] = "memory"` and
      `os.environ["WATCH_ENABLED"] = "false"`, each with a comment;
    - `.env.example`: a `WATCH_*` block with every field, `WATCH_ENABLED=false`, `WATCH_LISTING_URL=` left blank,
      and a French comment saying the person owes the terms and structure check first.
- **Change:** `settings.py` exactly as in "Shared definitions".
- **Tests** (`MT/test_settings.py`):
  - `test_defaults_are_off_and_bounded`
  - `test_listing_url_must_be_https_without_userinfo`
  - `test_blank_settings_mean_unset`: every `WATCH_*` set to `""`, and the URL to `"   "`, gives the defaults with
    `listing_url is None`.
  - `test_bounds`:
    - `max_pages` 0 and 21 are refused; 1 and 20 are accepted;
    - `page_bytes` 9_999 is refused; 10_000 is accepted;
    - `run_seconds` 900 is accepted; 900.01 is refused;
    - `read_seconds` equal to `fetch_seconds` is accepted; above it is refused.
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
- **Change:**
  - Implement the store protocol and the tables. Follow `modules/proc_drafts/adapters/sql.py` and its migration,
    and take the triggers from `proc_legal_0002_corpus.py`.
  - The memory store enforces the same rules as the triggers.
  - Each SQL write method runs in its own transaction.
- **Tests** (`MT/test_store.py`). The fixture is parametrised `memory` and `sql`. The `sql` case is marked
  `integration` and runs on `kernel.testing.temporary_database()` with `guarded_engine` and
  `migrations.upgrade(engine=...)`, as in `modules/proc_drafts/tests/test_store_sql.py`.
  - `test_same_key_twice_is_one_item`
  - `test_changes_are_appended_and_latest_value_read`
  - `test_items_first_seen_in_run`
  - `test_decided_item_is_immutable`: after `decide`, a second `decide` returns None and a raw update is refused. A
    change note can still be appended.
  - `test_pending_item_data_fields_are_immutable`
  - `test_rows_refuse_delete_and_truncate` (SQL)
  - `test_run_lock_is_exclusive`
  - `test_finish_run_only_from_running`
  - `test_concurrent_decisions_one_wins` (SQL, two threads)
  - `test_failed_insert_leaves_other_items_intact` (SQL): an insert with a NUL in the title raises, and the
    previous and next inserts are stored.
- **Size note:** 7 files, but one is empty and one is a one-line shared edit.
- **Done when:** `cd platform && pytest modules/proc_watch/tests/test_store.py kernel/tests/test_migrations_all.py app/tests/test_schema_isolation.py -q`
  is green against the provided PostgreSQL.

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
    `html.parser.HTMLParser` with `convert_charrefs=True`.
- **Assumed markup**, which a person confirms later: a `<table id="avis">` with rows `<tr class="avis">`. Each row
  holds `td.ref`, `td.date`, `td.titre` (containing an `<a href>`) and `td.resume`. Nested inline tags are allowed.
- **Rules, page level:**
  - Strip any BOM, then decode as strict UTF-8; a failure raises `PageDecodeFailed`. Normalise CRLF and CR to LF.
  - No `table#avis` raises `PageStructureUnknown`.
  - `rows_seen` counts every `tr.avis`, whether accepted or rejected.
  - Ignore `<script>`, `<style>`, `<base>`, `<meta>`, and any link outside `td.titre`.
- **Rules, control characters:**
  - A row is rejected as `EntryControlCharacter` if its raw `href`, or the raw text of any of its cells after
    character references are resolved, contains:
    - a NUL;
    - a lone surrogate (U+D800..U+DFFF);
    - a bidi control (U+202A..U+202E, U+2066..U+2069);
    - any `Cc` character.
  - Tab and LF are allowed only in the title and excerpt text, never in an attribute or another cell.
  - U+200C and U+200D are allowed.
- **Rules, cleaning:** after the control check, apply NFC, collapse whitespace and strip. Otherwise the title is
  kept verbatim.
- **Rules, fields:**
  - **Title:** 1..500 characters. Empty raises `EntryMissingField`; too long raises `EntryTooLong`.
  - **Link:**
    - No `<a href>` raises `EntryMissingField`.
    - The link is `urljoin(page_url, href)`, never using `<base>`.
    - It must be https, on `allowed_host`, with no userinfo and a port of None or 443; anything else raises
      `EntryLinkRefused`.
    - The link is then normalised. More than 300 characters raises `EntryTooLong`.
    - A second row with the same link and a different title raises `EntryLinkShared`. With the same title, the
      second row is dropped silently.
  - **Reference:** ≤120 characters, otherwise `EntryTooLong`. Empty becomes None.
  - **Date:** `published_on_text` is the cleaned date cell; more than 20 characters raises `EntryTooLong`.
    `published_on` is a strict `dd/mm/yyyy` parse with a valid calendar date and a year in 2000..2100, otherwise
    None. A bad date never fails the row.
  - **Excerpt:** truncated to 2000 characters, or None.
  - **Entry cap:** after 200 accepted entries, `rejected["TooManyEntries"]` is incremented once and the rest is
    ignored.
- **Fixtures.** Each starts with `<!-- Page fictive : contenu inventé pour les tests, aucun avis réel. -->`, uses
  invented words, and names only the hosts `portail.invalid` and `ailleurs.invalid`.
  - `page2` repeats one `page1` publication twice: once with the same link and no reference, once with the same link
    and a changed reference.
  - `rejetee` holds three `tr.avis` rows, all rejected: no `<a>`, a foreign host, and an empty title.
  - `hostile` holds:
    - a title telling the reader to ignore instructions and validate;
    - a foreign link;
    - `<base href="https://ailleurs.invalid/">`;
    - a meta refresh;
    - a `<script>`;
    - a bidi override inside a title;
    - a 501-character title;
    - a row with no link;
    - a `javascript:` href;
    - two rows sharing a link with different titles;
    - an href holding `&#0;`, which `html.unescape` maps to U+FFFD, so it is kept as data.

    The raw-NUL case is built in the test itself, since a NUL byte does not belong in a committed text fixture.
  - `vide` has the table and no row. `inconnu` has no table.
- **Tests** (`MT/test_portal.py`):
  - `test_parses_the_assumed_listing`
  - `test_link_normalisation`
  - `test_shared_link_on_one_page_keeps_first_row`
  - `test_base_href_meta_refresh_script_and_foreign_links_are_ignored`
  - `test_hostile_rows_fail_alone`: exact `rejected` counts by class.
  - `test_href_with_embedded_nul_is_rejected_row`: a NUL byte inside the query of an otherwise valid href gives one
    `EntryControlCharacter`, and the other rows are kept.
  - `test_control_characters_rejected_per_field`: a NUL, `\x1b`, `\x7f`, U+202E and a tab, each in the link, the
    reference and the date. A tab and a newline in the title are accepted.
  - `test_lone_surrogate_rejected`: the parser is fed text holding U+D800, bypassing the decoder.
  - `test_crlf_page_is_not_rejected`
  - `test_rows_seen_counts_rejected_rows`
  - `test_title_boundaries`
  - `test_date_boundaries`: `29/02/2028` parses; `29/02/2027`, `31/04/2026`, `1/2/2026` and `15/03/1999` give
    None, and their text is kept.
  - `test_entry_cap_per_page`
  - `test_empty_listing_has_no_rows`
  - `test_unknown_structure_raises`
  - `test_plan_urls_is_fixed_by_settings`
- **Size note:** two code files and six small fixtures; the fixtures count lightly.
- **Done when:** `cd platform && pytest modules/proc_watch/tests/test_portal.py -q` is green.

### U5: Bounded fetcher with a watchdog

- **Module:** `platform/modules/proc_watch`
- **Depends on:** U1, U2
- **Files:** new `fetch.py`, `tests/test_fetch.py`
- **Change:** `PortalFetcher(settings, *, resolver=None, wrap_tls=None, clock=time.monotonic)` with
  `get(url) -> bytes`, following "Approach, the fetcher".
  - **URL check.** `url` must be https, on `allowed_host`, with no userinfo and a port of None or 443. Otherwise
    raise `FetchRefused` before any resolution.
  - **Budget.** At the start of `get`, set `deadline = clock() + fetch_seconds`. `remaining()` is
    `deadline - clock()`.
  - **Resolver.** `resolver(host) -> list[tuple[str, int]]` defaults to
    `socket.getaddrinfo(host, 443, type=SOCK_STREAM)`, mapped to `(ip, port)`. It runs in a daemon thread joined
    with `remaining()`. If the thread is still alive, raise `FetchDeadline`. If it fails, raise `FetchNetwork`.
  - **Watchdog.** A `threading.Timer(remaining(), fire)`. `fire` sets `expired` and, if a socket exists, calls
    `shutdown(SHUT_RDWR)` and then `close()`. The timer is cancelled in `finally`.
  - **Connect.** `socket.create_connection(addr, timeout=min(remaining(), read_seconds))`.
  - **TLS.** `wrap_tls(sock, host)` defaults to
    `ssl.create_default_context().wrap_socket(sock, server_hostname=host)`. Tests pass a function that returns the
    plain socket, to talk to a loopback server. Settings cannot reach this seam.
  - **HTTP.**
    - `conn = http.client.HTTPSConnection(host); conn.sock = tls_sock`.
    - Send `GET path?query` with the headers `Host`, `User-Agent: afi-rassed-watch/1`, `Accept: text/html` and
      `Accept-Encoding: identity`.
    - Before `getresponse()` and before every `read1(65536)`, call
      `sock.settimeout(max(0.05, min(remaining(), read_seconds)))`.
  - **Responses.**
    - 3xx raises `FetchRedirect`, and the redirect is not followed.
    - A status other than 200 raises `FetchHttpStatus`.
    - A type other than `text/html`, or a `Content-Encoding` other than identity, raises `FetchContentRefused`.
    - A `Content-Length` above `page_bytes` raises `FetchTooLarge` before reading.
    - A running total above `page_bytes` raises `FetchTooLarge`.
  - **Errors.**
    - Any `OSError`, `ssl.SSLError`, `http.client.HTTPException` or `TimeoutError` becomes `FetchDeadline` when
      `expired` is set or `remaining() <= 0`, and `FetchNetwork` otherwise.
    - It is raised `from None`, so no peer text leaks.
    - The socket is always closed.
- **Tests** (`MT/test_fetch.py`):
  - **Setup.** Most tests use a loopback server started in the test with the standard library: a `socket`
    listening on `127.0.0.1:0` and served from a thread by a scripted handler. The fetcher gets
    `resolver=lambda host: [("127.0.0.1", port)]` and a plain `wrap_tls`. The URL is always
    `https://portail.invalid/avis?page=1`.
  - **Settings for the timing tests:** `fetch_seconds=2`, `read_seconds=0.5`.
  - `test_refuses_http_foreign_host_userinfo_port`: the resolver is never called.
  - `test_redirect_is_not_followed`: a 301 gives `FetchRedirect`, and the server sees exactly one request.
  - `test_compressed_or_non_html_body_refused`
  - `test_content_length_over_cap_refused_before_reading`
  - `test_body_cap_boundary`: exactly `page_bytes` is accepted; `page_bytes + 1` over two chunks is refused.
  - `test_slow_headers_hit_page_budget_on_loopback`: the server sends `HTTP/1.1 200 OK\r\n`, then one header byte
    every 0.4 s, just inside the per-read timeout. The fetch raises `FetchDeadline`, and the elapsed time is at most
    `fetch_seconds + 0.75`.
  - `test_slow_body_hits_page_budget_on_loopback`: the same, with the headers complete and the body dripping.
  - `test_slow_resolver_hits_page_budget`: the resolver sleeps 5 s, and `FetchDeadline` comes within
    `fetch_seconds + 0.75`.
  - `test_network_errors_carry_no_text`: the server closes mid-headers; `FetchNetwork` has no cause.
  - `test_sends_identity_encoding_and_generic_agent`: the server records the request.
  - `test_default_transport_is_verified_tls`: with `ssl.create_default_context` monkeypatched, `wrap_socket` is
    called with `server_hostname="portail.invalid"`. No network is used.
  - `test_tests_never_use_the_system_resolver`: `socket.getaddrinfo` is monkeypatched to fail the test, and a fetch
    with the injected resolver still succeeds.
- **Done when:** `cd platform && pytest modules/proc_watch/tests/test_fetch.py -q` is green, with each timing test
  under 4 s.

### U6: Service: run, digest, decide, health, boundaries

- **Module:** `platform/modules/proc_watch`
- **Depends on:** U3, U4, U5
- **Files:** `service.py` (replaces the skeleton); new `tests/test_service.py`, `tests/test_health.py`,
  `tests/test_boundaries.py`.
- **Change: store selection.** `store()` returns the memory or the SQL store, by `get_watch_settings().store`.
- **Change: `run_watch(*, fetcher=None, clock=time.monotonic, now=None)`**, following "Approach, one run".
  - `_build_fetcher(settings)` is called only after the enabled and URL checks.
  - Each `store.insert_item` and `note_change` call sits in its own `try/except Exception`. On failure,
    `items_failed += 1`, `failures[type(exc).__name__] += 1`, and the run continues.
  - The final status:
    - `ok`: no failure;
    - `partial`: a failure, and at least one page read;
    - `failed`: no page read, or an unexpected exception. The run is finished with that exception's class name, and
      the report is returned.
  - One `log.info` per run, holding counts and the failures dict only.
- **Change: `latest_digest()`.** Take `store.last_finished_run()`, then build `RunDigest` from
  `store.items_first_seen_in(run_id)` by copying `title`, `reference`, `published_on_text` and `link` field for
  field. No other text is added.
- **Change: `list_items(...)`** returns `WatchListing(digest=latest_digest(), items=...)`.
- **Change: `decide_item`.**
  1. A missing item raises `ItemNotFound`. A note over 2000 characters raises `ValueError`.
  2. `at = now or utc now`.
  3. Build the event with `_build_audit_event(item, decision, actor.id, at)`:
     - `dedupe_key=f"proc_watch:item:{id}:{decision}"`, `at=at`;
     - `actor=actor.id`, `actor_kind="user"`, `module="proc_watch"`;
     - `action=f"proc_watch.item_{decision}"`, `target=f"watch_item:{id}"`;
     - `sources=[SourceRef(kind="web", ref=item.link)]`;
     - `validation=Validation(by=actor.id, at=at, decision="confirmed" if accepted else "rejected")`;
     - `details={"status": decision}`.
  4. Check it with `audit.check_event(event)`, before any write.
  5. Call `store.decide(..., at)`.
  6. If that returns None: when the stored status equals the request, rebuild the event from the stored
     `decided_by_id` and `decided_at`, record it, and return the item. Otherwise raise `DecisionConflict`.
  7. Otherwise call `audit.record(event)`. `AuditWriteFailed` propagates.
- **Change: `health()`.** It never raises.
  - Disabled: `ok` with `details={"enabled": False}`.
  - Enabled: `degraded` when there is no run yet, when the last run is older than `stale_hours`, when the last
    status is `failed`, or when a run has been `running` for more than `2 × (run_seconds + fetch_seconds)`.
  - A store error: `down` with `details={"error": class name}`.
  - Otherwise: `ok`.
  - `details` holds only `enabled`, `last_run_at`, `last_status`, `pages_read`, `items_new`, `items_failed`,
    `failures` and `pending_items`.
- **Tests** (`MT/test_service.py`). They use the memory store; a `FakeFetcher` that maps planned URLs to fixture
  bytes or raises a given `FetchFailed`; a fake clock; and settings set through `monkeypatch` and `cache_clear()`.
  `audit.record` is captured through the audit contract with `check_event`, as in
  `modules/proc_drafts/tests/test_service.py:33-43`.
  - `test_disabled_run_builds_no_fetcher_and_writes_nothing`
  - `test_new_publication_is_pending`
  - `test_same_publication_read_twice_is_one_item`
  - `test_reference_present_then_absent_is_one_item_with_change_noted`
  - `test_decided_item_read_again_without_reference_stays_one_decided_item`
  - `test_hostile_page_changes_nothing`: the fetcher calls equal `plan_urls(settings)`; every item is pending; the
    counts are exact; the injection title is stored as data; no audit entry is written.
  - `test_malformed_page_fails_that_page_only`
  - `test_page_of_only_rejected_rows_does_not_end_listing`: `rejetee`, then `page1`; page 2's items are stored.
  - `test_page_without_rows_ends_listing`
  - `test_store_failure_on_one_of_three_items_is_isolated`: a store wrapper raises a test-defined exception on the
    second of three inserts.
    - Items 1 and 3 are stored, and `items_failed == 1`.
    - `failures` holds that class name, and the status is `partial`.
    - The log holds the class name and no title.
  - `test_fetch_failure_counts_by_class`
  - `test_run_stops_at_max_pages`
  - `test_run_deadline_stops_new_work`
  - `test_busy_run_writes_nothing`
  - `test_unexpected_error_finishes_run_as_failed`
  - `test_failures_are_class_names_only`
  - `test_digest_values_equal_stored_items_byte_for_byte`: each digest field, encoded as UTF-8, equals the stored
    item's field. The `DigestEntry` field set is exactly `{item_id, title, reference, published_on_text, link}`.
  - `test_digest_lists_only_items_first_seen_in_that_run`: after two runs, the digest holds only the second run's
    new items, and `new_count` equals their number.
  - `test_audit_event_validates_for_every_decision`
  - `test_event_build_failure_leaves_item_pending`
  - `test_second_different_decision_conflicts`
  - `test_repeated_decision_heals_missing_audit_entry`
  - `test_note_is_kept_but_not_audited`
  - `test_decision_on_missing_item`
- **Tests** (`MT/test_health.py`):
  - `test_disabled_health_is_ok`
  - `test_never_run_is_degraded`
  - `test_stale_run_is_degraded`: exactly `stale_hours` is ok; one second more is degraded.
  - `test_interrupted_run_is_degraded`
  - `test_store_error_is_down_with_class_name`
  - `test_health_details_carry_no_page_text`
- **Tests** (`MT/test_boundaries.py`). They scan `modules/proc_watch/**/*.py`, tests included.
  - `test_watch_imports_only_the_audit_contract`: the only `modules.*` imports are `modules.proc_watch.*` and
    `modules.audit.contract`; there is no `kernel.events`, `modules.inference` or `modules.guards`.
  - `test_watch_never_publishes_events`
  - `test_watch_tests_name_only_reserved_hosts`: covers `MT/**` and `app/tests/test_*watch*.py`.
- **Done when:** `cd platform && lint-imports && pytest modules/proc_watch -q` is green, and
  `grep -rn NotImplementedError modules/proc_watch --include=*.py` finds nothing.

### U7: HTTP routes, permissions and module registration

- **Module:** `platform/app` and `modules/proc_watch/adapters/http.py`
- **Depends on:** U6
- **Files:**
  - new: `modules/proc_watch/adapters/http.py`, `app/tests/test_api_watch.py`;
  - shared, small and append-only:
    - `app/api.py`: add `"proc_watch",` after `"proc_execution",` in `MODULES` (line 32), import the router next
      to line 22, and append `watch_router` to the tuple at line 51.
    - `app/access.py`:
      - append `"proc_watch",` to `_HEALTH_MODULES` (line 32);
      - add literal `WATCH_READERS` and `WATCH_VALIDATORS` near line 23;
      - after line 82, add `("GET", "/watch/items"): WATCH_READERS` and
        `("POST", "/watch/items/{item_id}/decision"): WATCH_VALIDATORS`.
    - `app/tests/test_access.py`:
      - add `"item_id": "999"` to `SAMPLE_PARAMS` (line 43);
      - append `"proc_watch"` to `_HEALTH` (line 176);
      - add the two literal entries;
      - append ` + 1 + 2  # regulatory watch: 1 health route, 2 routes` to line 235.
- **Change:** `adapters/http.py`, modelled on `modules/proc_drafts/adapters/http.py`.
  - `GET /watch/items?status=&limit=`: `limit` 1..200, default 50. It returns `WatchListing`, holding the latest
    run's digest and the items.
  - `POST /watch/items/{item_id}/decision`, with body `{decision, note ≤2000}` and `extra="forbid"`. The actor comes
    from `request.state.user`.
    - `ItemNotFound` returns 404 « Élément de veille introuvable. ».
    - `DecisionConflict` returns 409 « Cet élément est déjà décidé. ».
    - `AuditWriteFailed` returns 503 « Décision enregistrée, journal indisponible : renvoyez la même décision. ».
- **Tests** (`app/tests/test_api_watch.py`). They use `signed_in_client`, with the memory store seeded by
  `run_watch` and a fixture-backed fake fetcher.
  - `test_readers_list_pending_items`
  - `test_listing_carries_latest_digest`: `new_count` is right, and the entries equal the stored items' fields.
  - `test_only_legal_admin_can_decide`: every other role in `ROLES` gets 403, the item stays pending, and nothing
    is recorded. No session gets 401.
  - `test_decision_is_audited_with_who_and_when`
  - `test_conflicting_decision_is_409`
  - `test_unknown_item_is_404`
  - `test_bad_body_is_422`
  - `test_validation_pins_roles`
- **Size note:** two new files, plus three small shared edits that must land together.
- **Done when:** `cd platform && pytest app/tests/test_access.py app/tests/test_api.py app/tests/test_api_watch.py -q`
  is green.

### U8: Daily worker job and documentation

- **Module:** `platform/app` (worker) and the docs
- **Depends on:** U6, and U7, because its startup test calls `GET /health/proc_watch`, which U7 registers.
- **Files:**
  - new: `app/tests/test_watch_job.py`, `modules/proc_watch/README.md`;
  - shared, append-only:
    - `app/worker.py`: the beat entry
      `"rassed-daily-watch": {"task": "proc_watch.daily_run", "schedule": crontab(hour=6, minute=30)}` after
      line 25, and one task after `daily_alerts`;
    - `README.md`: a module-tree line near line 34, a status row near line 255, and the `WATCH_*` rows near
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
  - what the watch does and never does;
  - the assumed markup;
  - the steps a person owes;
  - how acceptance relates to `rassed import-legal`;
  - the digest;
  - the health line.
- **Tests** (`app/tests/test_watch_job.py`):
  - `test_beat_runs_the_watch_daily`
  - `test_task_carries_time_limits`
  - `test_default_job_is_disabled_and_opens_no_socket`: runs under `NetworkAudit()` from
    `modules.inference.tests.netaudit`, which `app/` may import.
  - `test_enabled_job_with_fake_fetcher_opens_no_socket`
  - `test_worker_and_app_start_with_blank_watch_settings`:
    - A subprocess runs `sys.executable -c` with `WATCH_ENABLED=false`, `WATCH_LISTING_URL=` and every other
      `WATCH_*` blank.
    - It imports `app.worker` and `app.api`, builds `TestClient(app.api.app)`, and prints
      `GET /health/proc_watch` as JSON.
    - The test asserts exit code 0, status 200, `body["module"] == "proc_watch"` and
      `body["details"]["enabled"] is False`.
- **Done when:** `cd platform && pytest app/tests/test_watch_job.py app/tests/test_entry_points.py -q` is green.

### U9: App-level never-applied test

- **Module:** `platform/app/tests`
- **Depends on:** U6
- **Files:** new `app/tests/test_watch_never_applied.py`
- **Change:** tests only. They may import other modules' contracts, because `app/` is outside the independence
  contract.
- **Tests:**
  - `test_run_and_accept_change_no_corpus_rule_or_draft`:
    1. Load `modules/proc_legal/tests/fixtures/fictif_decret_v1_fr.yaml` into the memory legal store through
       `proc_legal.contract.load_source_file` and `import_source`.
    2. Snapshot `proc_legal.contract.list_texts()`, the sha256 of `get_settings().rassed.rules_path` (the resolved
       accessor, `kernel/config.py:61-62`), and `proc_drafts.contract.list_drafts()`.
    3. Run the watch on the fixtures with a fake fetcher, and accept every item through `decide_item`.
    4. All three snapshots are unchanged.
  - `test_run_leaves_every_new_item_pending`
- **Done when:** `cd platform && pytest app/tests/test_watch_never_applied.py -q` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency. U1 owns the scaffold, `contract.py` and `pyproject.toml`. U2 owns `settings.py`, `test_settings.py`, `conftest.py` and `.env.example`. |
| 2 | U3, U4, U5 | Each needs only wave 1. Disjoint files: the store, adapters and migration; the portal and fixtures; the fetcher. Only U3 has a shared edit (`test_migrations_all.py`). |
| 3 | U6 | Needs all of wave 2. Owns `service.py`. |
| 4 | U7, U9 | Both need U6 only. U7 owns `api.py`, `access.py`, `test_access.py` and the HTTP adapter. U9 owns one new app test. |
| 5 | U8 | Needs U7 for the health route registration, and U6. Owns `worker.py` and the READMEs. |

## Test strategy

- **The spec.** The guarantee list is the spec. Each test is named after a rule's sentence.
- **Commands.** From `platform/`, with the dispatcher's venv, `DATABASE_URL` on port 5461 and `REDIS_URL` on port
  6391: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
- **SQL tests** use per-test temporary databases on a fresh server.
- **No AFI data** is needed, so nothing may skip.
- **Network.** Fetcher tests open loopback sockets only, to servers they start themselves, through an injected
  resolver. No test resolves a real name or contacts a non-loopback address. Job tests use the memory store under
  `NetworkAudit`.
- **Timing tests** bound the elapsed time with a margin of 0.75 s over a 2 s budget, so a loaded CI machine does not
  flake.
- **Not deterministic, so not tested here:** the real portal's markup and terms, which a person confirms.

## Edge cases

- **First run:** health is `degraded` with "never run" when the watch is enabled, and `ok` when it is disabled.
- **Page sizes:** one entry, 200 entries, 201 entries.
- **Repeated links:**
  - the same link on one page, on two pages, and across two runs;
  - a link read again after acceptance, with or without its reference;
  - a changed title;
  - a link shared by two rows on one page.
- **Rejected rows:**
  - a page of only rejected rows followed by a valid page;
  - a NUL in an href query;
  - a control character in each field;
  - a tab in the title (allowed) and a tab in the reference (rejected);
  - CRLF pages.
- **Storage:** the second of three items fails to store.
- **Dates:** `29/02` in a leap year and in a non-leap year, `31/04`, a single-digit day, and a year outside
  2000..2100. In every case the raw date text is still kept.
- **Size and time:**
  - exactly `page_bytes`, and one byte more;
  - slow headers, slow body, slow resolution;
  - exactly `stale_hours` old.
- **Decisions:**
  - two concurrent decisions;
  - the same decision repeated after an audit failure;
  - an audit event that cannot be built;
  - `legal_admin` held together with another role.
- **Settings:**
  - blank values;
  - enabled with a blank URL gives `disabled`;
  - an http URL fails at load.

## Project rules

- **Numbers from code.** The watch computes no deadline, penalty, threshold or score. The digest's values are the
  parsed source values, copied by code. No model is called.
- **Humans decide.** The run never decides.
  - Only `legal_admin` accepts or rejects, through an explicit POST.
  - Acceptance changes only the item status and writes one audit entry.
  - The action names are not BF18 verbs, and the entry still carries a `Validation`.
- **Data protection.** No data reaches any model. The decision note never reaches the audit trail.
- **Untrusted content.** Page text is checked for control characters, cleaned, capped and stored in fixed fields.
  It never selects a URL or a code path, and it is never interpreted.
- **Citations.** The watch makes no legal statement. The verbatim title, reference, date and link are always shown.
- **Languages.** Code is in English. Error messages are in French, as in the existing adapters. There is no screen.
- **Boundaries.** `proc_watch`, tests included, uses only the `audit` contract.

## Interaction surface

- **New routes:** `GET /watch/items`, `POST /watch/items/{item_id}/decision` and `GET /health/proc_watch`.
  - The access tests (`app/tests/test_access.py:53`, `:242`, `:253`) cover them once the literal entries exist.
  - `/health` and `/ready` (`app/api.py:74`, `:79`) include `proc_watch`. A `degraded` status keeps `/ready` green
    (`app/readiness.py:20`).
- **Consumers:** none. No module reads `proc_watch`, and `proc_watch` publishes no event.
- **Schema:** the new `proc_watch` schema, with `items`, `item_changes` and `runs`. `EXPECTED_RELATIONS` gets one
  line.
- **Roles:** `legal_admin` gets its first write route, the decision route only. The readers are `legal_admin`,
  `director_general` and `procurement_officer`.
- **Jobs:** one beat entry at 06:30 Africa/Tunis, plus the run lock.
- **Inference:** not touched. No registry line.
- **Shared files:** all edits are append-only or one key.

  | Unit | Shared files |
  | --- | --- |
  | U1 | `pyproject.toml` |
  | U2 | `conftest.py`, `.env.example` |
  | U3 | `kernel/tests/test_migrations_all.py` |
  | U7 | `app/api.py`, `app/access.py`, `app/tests/test_access.py` |
  | U8 | `app/worker.py`, `README.md` |

  Other branches in this lane append to the same files. Expect textual conflicts in `MODULES`, `_HEALTH_MODULES`,
  `_HEALTH` and the pinned sum at `test_access.py:235`. Resolve them by keeping every side's entries and summing
  every term.
- **Not touched:** `kernel/config.py` and its pinned test, `app/cli.py`, `proc_legal`, `inference`, `guards` and
  `web/`.

## Risks and open questions

- **BLOCKING:** none.
- **Owed by a person, not blocking:** confirm the portal's terms and its listing structure before setting
  `WATCH_ENABLED=true` in production. Until then the parser reads the assumed markup.
- **Non-blocking:** the reader roles are an assumption. Changing them means one access line plus its literal.
- **Non-blocking:** a row without a link is rejected, never keyed by its reference alone. This narrowing of the
  round-1 ruling is recorded in the Design review.
- **Accepted by the dispatcher's final ruling:** there is no third audit round. These fixes are verified by their
  named tests, by the spec audit after the build, and by the image tests.
- **Open blocker issue:** #48 is still open. Only `app/tests/test_watch_never_applied.py` reads
  `proc_legal.contract` (`:237-249`). #5 and #6 are closed.

## Follow-up issues

- **To file:** "Rassed: model-written summaries for the regulatory watch, using the shared grounding check",
  blocked by #87.
  - It would use the grounding check built for the briefing agent once that check is shared between modules. That
    check does stem-based number detection in French, Arabic and Tunisian, tested by generators.
  - This issue registers no inference task.

## Verification

1. **Gates.** From `platform/`: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
2. **Real path,** with `docker compose up`:
   - `GET /health/proc_watch` shows `details.enabled` false.
   - With `WATCH_ENABLED=true` and `WATCH_LISTING_URL=https://portail.invalid/avis` in a local session,
     `run_watch()` reports `failed` with `FetchNetwork` (the name does not resolve), within the page budget.
   - The fixture-backed API tests show the digest, and an item going from pending to accepted as `legal_admin`.
3. **Signs of regression:**
   - `/ready` red with `proc_watch: down`;
   - a decided item without an audit entry;
   - a run stuck in `running`;
   - a fetch test taking longer than its budget;
   - any socket other than loopback during tests.

## Out of scope

- Turning the watch on in production.
- Detail pages and attached PDFs.
- Importing an accepted item into the corpus.
- Model-written summaries (see the follow-up issue).
- Screens, notifications and email.
- A CLI command.

## Design review

### Round 1

Codex `gpt-6.1-sol` at effort `max`, read-only, on plan commit 02c348b.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT

**Raised and fixed in revision 2** (96e44d2):

- **Grounding.** The digit-run check accepted recombined facts. Given "article 12, publication le 03/04/2026", the
  summaries "article 2026" and "04/03/2026" passed. Given "Article 5. Annexe 30.", "Article 30." passed. Revision 2
  replaced it with a no-facts word filter, which revision 3 supersedes (below).
- **Module boundaries.** The summary tests used inference internals inside `modules/proc_watch/tests`. Revision 2
  replaced them with a port. Superseded: no model call remains.
- **Identity.** The key switched between reference and link. Now the key is the normalised link only, and changes
  go to `item_changes`.
- **Listing stop.** A page of only rejected rows ended the listing. Now the listing ends early only when
  `rows_seen == 0`.
- **Blank settings.** A blank URL broke startup. Now `env_ignore_empty` and a before-validator handle it.
- **Audit event.** `AuditEvent.at` was missing, and the event was built after the commit. Now `at` is set, and the
  event is built and checked first.
- **Unit sizes.** The scaffold and the settings were split, and the app-level tests were separated.

### Round 2

Codex `gpt-6.1-sol` at effort `max`, read-only, on plan commit 96e44d2.

- **Audit verdict:** DO NOT IMPLEMENT. Its findings:
  - the month filter admitted « févr. » and « بأكتوبر »;
  - the page deadline did not bound headers;
  - U9 depended on U8 inside the same wave;
  - the health body was checked outside `details`;
  - the rules file was read through an unresolved path.
- **Red team verdict:** DO NOT IMPLEMENT. Its findings:
  - the number filter admitted « d'un jour » and « بثلاثين »;
  - an href with an embedded NUL could end the run through a psycopg `DataError`;
  - slow headers bypassed the fetch deadline.

### Dispatcher's final ruling

The ruling is the last comment on #54. No third round runs. Revision 3 applies it as follows.

1. **Model summaries removed.**
   - Removed: the summary port, the grounding module, the registry task, the inference and guards imports, the
     `summary_*` settings, and the summary fields, columns and tests.
   - The old summary unit (revision 2's U6) and the inference-path test file are gone, and the units are renumbered
     U1..U9.
   - The "summary of new items" is now the code-built digest (G5), with a byte-for-byte test against the stored
     items.
   - The follow-up issue is recorded under "Follow-up issues".
2. **Malformed rows.**
   - Control characters, NUL, lone surrogates and bidi controls are rejected per row at parse time
     (`EntryControlCharacter`). CRLF is normalised first.
   - Each item is stored in its own transaction, and a store failure is isolated and counted (G6).
   - Named tests: `test_href_with_embedded_nul_is_rejected_row` and
     `test_store_failure_on_one_of_three_items_is_isolated`.
3. **Fetch bound.**
   - The per-page budget covers resolution, connect, TLS, headers and body.
   - It is enforced by a resolver thread joined with the remaining budget, a watchdog that closes the socket, and a
     socket timeout of `min(remaining, read_seconds)` set before every phase and every read.
   - The new setting `WATCH_READ_SECONDS` sets the per-read limit.
   - Named test: `test_slow_headers_hit_page_budget_on_loopback`, against a standard-library loopback server, with
     slow-body and slow-resolver variants (G11).
4. **Corrections.**
   - U8 (the startup test) now depends on U7 (health route registration), and the waves are re-derived into five.
   - The health assertion reads `body["details"]["enabled"]`.
   - The never-applied test reads `rassed.rules_path`.
5. **Nothing obsolete is left behind a flag.** The summary settings, the inference test unit, the summary fixtures
   and replies, the labels and the registry edit are all removed.

**Raised and rejected:** none. Every round-2 finding was valid.

**Narrowing still in force from round 1:** a row with no usable link is rejected, never keyed by its reference.

**Could not be checked before the build:**

- the real portal markup and terms, which a person owes;
- runtime SQL, concurrency and Celery behaviour, covered by the named tests;
- the absence of a third audit round, a risk the ruling accepts. The spec audit after the build and the image tests
  are the remaining checks.
