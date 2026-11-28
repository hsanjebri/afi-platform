# Dalila: sources reader with injection gate

- **Issue:** #31 (kata `rpy9`)
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_sources`; one appended line or block in `platform/app/api.py`,
  `platform/app/access.py`, `platform/app/worker.py`, `platform/app/tests/test_access.py`, `platform/conftest.py`,
  `platform/kernel/tests/test_migrations_all.py`, `platform/pyproject.toml`, `.env.example`, `README.md`
- **Plan item:** D1-08 (phase 1, wave 2)
- **Base:** `origin/main` at `2cc12d5`
- **Date:** 2026-11-28

## Context

Dalila must answer from AFI's public pages and PDFs (guides, procedures, announcements) and show where each answer
came from. That needs a reader that fetches a configured list of web pages and PDFs on a schedule, keeps the text with
its link, and records what happened to each source on each run. Those pages are written by third parties and can
carry text aimed at a language model ("ignore your instructions and..."). The reader must treat everything it fetches
as data: it obeys nothing and follows nothing, and it keeps a suspicious document out of the retrieval index until a
person has looked at it.

The decision-maker's rulings 31-1 to 31-8 (comment on the issue, 28 Nov) bind this plan: only configured sources,
http and https only, private and local addresses refused (also after a redirect), a size limit and a time limit on
every fetch; the injection gate is code, not a model; a flagged document is kept with its link, marked, and handed to
retrieval only after a person clears it; clean text goes to the retrieval module through its contract with the link
as citation; no generation call; status and failures per source and per run, no page content in logs; PDFs with a
text layer only (a scanned one is "no text"); no network in tests; the source list is a configuration file (invented
entries in tests); no admin screen, no learning loop, no semantic module.

The issue's own "Done when" is: a page with planted instructions is handled as data and flagged. This plan delivers
that, plus the human clearance path, and states each guarantee as a rule with a test.

## Current state

Evidence from the worktree of fresh `origin/main` (`2cc12d5`).

- **Retrieval** is built. `index(documents: list[Document]) -> IndexReport` at
  `platform/modules/retrieval/contract.py:206`, `delete_documents(collection, document_ids) -> int` at `:220`,
  `search(...)` at `:212`. `Document` (`:90-98`) carries `id` (1-200 chars), `collection` (pattern
  `^[a-z][a-z0-9_]{0,62}$`), `source` ("file name or URL; required"), `title`, `text`, `level` (`None` means
  confidential), `citation` (verbatim) and `metadata` (exact-match filters). `source`, `title` and `citation` are
  copied unchanged into every hit (`service.py:133`). Indexing an id again replaces its chunks in one transaction
  (`adapters/sql.py:288`); there is **no** content hash and no skip-if-unchanged, so every call re-embeds. Embeddings
  go through `inference.embed` with the task `retrieval.embed` and the document's level (`service.py:117-122`); only
  level `personal` is refused (`service.py:106-107`). The module-level `index()` uses default dependencies, so tests
  must substitute the call.
- **Guards** has no injection detector. `wrap_untrusted(text, source) -> str` (`guards/contract.py:257`) wraps text
  in nonce delimiters at prompt time and is already used by the agent (`modules/agent/graph.py`). `detectors.py` and
  `scanner.py` detect personal and confidential data only (CIN, phone, RNE, email, amount, person name).
  `label_document` has no web page type and maps unknown types to `confidential`.
- **Inference HTTP client** `GuardedHttpClient` (`inference/adapters/http_client.py:264`, 469 lines) is POST only
  (`:280`), resolves once and connects to the checked address (docstring `:7`, `_resolve :344`, `_connect :390`),
  verifies TLS with the URL host as server name (`_handshake :416`), caps head and body (`iter_bytes :213`), has a
  watchdog deadline, follows no redirect (`tests/test_http_client.py:245`) and logs nothing (docstring `:9`, test
  `tests/test_http_client.py:333`). Its address policy is **local-only**: plain http must be loopback and https is
  unchecked unless `require_local` (`_check_destination :376`). It is not exposed by `inference/contract.py`, so
  import-linter forbids another module from importing it (`platform/pyproject.toml:68-75`).
- **Audit** `record(event: AuditEvent) -> AuditEvent` at `audit/contract.py:190` is idempotent on `dedupe_key`.
  `Validation(by, at, decision: "confirmed"|"rejected", comment)` at `:51-55`. `requires_validation` (`:100-102`)
  makes a validation mandatory when the action's last segment is a BF18 verb (`confirmed` among them).
  `SourceRef.kind` accepts `"web"` (`:30`). Detail keys such as `name`, `email`, `note`, `comment`, `message` are
  refused (`FORBIDDEN_DETAIL_KEYS :21`). Prior art for a human decision with an audit line:
  `proc_drafts/service.py:78-92`; the acting user comes from `request.state.user` (`proc_drafts/adapters/http.py:38-42`).
- **Roles**: `Role` includes `dalila_admin` (`identity/contract.py:25-26`); no route uses it yet.
- **App**: `MODULES` at `platform/app/api.py:25-31`; routers imported at `:14-22` and mounted in one loop at `:50`.
  `_HEALTH_MODULES` at `platform/app/access.py:28-32`; `POLICY` at `:34`; a route missing from `POLICY` is denied
  (`:109`). `platform/app/tests/test_access.py` hand-lists routes: `SAMPLE_PARAMS` at `:39` (every path parameter name
  must be in it), `_HEALTH` at `:170-172`, `LITERAL_MATRIX` at `:173-216`, and the route count at `:224-225`
  (`17 + 2 + 2 + 1 + 6 + 2 + 6 + 1 + 2 + 7 + 5 + 2 + 3`). The role tests at `:231-247` call every role-guarded route
  for every role and require "not 401/403" for allowed roles, with the handler really running (`json={}` for POST).
- **Worker**: `beat_schedule` at `platform/app/worker.py:23-26`; tasks at `:79-100` import their module's contract
  lazily inside the task body. Wiring tests look entries up by key (`app/tests/test_entry_points.py:42`,
  `app/tests/test_insights_wiring.py:53-59`); no test pins the full set.
- **Database**: a module owns migrations by having `contract.py` and `migrations/` (`kernel/migrations/__init__.py`,
  `owners()`). Root revision pattern: `audit/migrations/audit_0001_schema.py`. `app/tests/test_schema_isolation.py:159`
  requires every module folder to have `migrations/` with exactly one root revision `<module>_0001`;
  `app/tests/test_architecture.py:15` requires `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`.
  `EXPECTED_RELATIONS` at `kernel/tests/test_migrations_all.py:33-47` must list every table. Engine:
  `kernel/db.py:10` `get_engine()`, `:21` `db_available()`. Test pattern for a SQL store:
  `audit/tests/test_store_sql.py` (`temporary_database`, `guarded_engine`, `migrations.upgrade(engine=...)`).
- **Settings**: module-local `BaseSettings` is the pattern (`modules/identity/settings.py`, prefix `IDENTITY_`,
  `env_file=REPO_ROOT / ".env"`, `extra="ignore"`). `platform/conftest.py:20-30` sets store switches to `memory` for
  tests.
- **Dependencies** (`platform/pyproject.toml:10-35`): `h11` is present (`:28`); there is no HTML parser, no PDF
  library, and no runtime HTTP client (httpx is a dev extra only).
- **CI** (`.github/workflows/tests.yml`): PostgreSQL and Redis, `lint-imports`, `pytest -rs` with
  `AFI_TESTS_FORBID_SKIPS=1`.

**What does not exist**

- No `dalila_sources` module, no reader, no fetcher for public hosts anywhere in `platform/`.
- No "public addresses only" check anywhere: `inference/locality.py` classifies CGNAT, documentation, reserved and
  multicast ranges as "public", so it is not usable as a global-address test even if it were importable.
- No prompt-injection pattern list or detector in the repository.
- Retrieval has no per-document status, no quarantine, no "unchanged" detection and no listing of documents.
- No `DalilaSettings`, no `DALILA_*` variable on `main` (the #25 branch adds `DalilaSettings` with prefix `DALILA_`
  and fields `source`, `dump_file`; this plan uses the distinct prefix `DALILA_SOURCES_` so the two never collide).
- No Dalila route, no `dalila_admin` entry in `POLICY`, no screen for Dalila sources (and none is planned here).

## Approach

A new module, `platform/modules/dalila_sources` (the Dalila counterpart of the `proc_*` naming; #25 uses
`dalila_data`), with its own schema `dalila_sources` and its own Alembic history. One Celery beat task runs the reader
daily; a CLI runs it on demand for a person's live check. Pipeline per configured source, strictly sequential:

1. **URL and address policy** (pure code): check the URL, resolve the host once, refuse unless every resolved address
   is globally routable, connect only to a checked address.
2. **Bounded fetch**: own GET client on `h11` (already a dependency), modelled on the inference client's transport:
   pinned address, verified TLS, head and body caps, idle timeout, total deadline, redirects followed by hand with the
   full policy re-applied at each hop, no proxy, no logging.
3. **Extraction**: HTML with the standard library `html.parser` (visible text is indexed; hidden text, comments,
   attributes, script and style text are kept only for the gate); PDF with `pypdf` in a child process with a wall-clock
   timeout and a memory limit. Fewer than 20 non-space characters means "no text".
4. **Normalise and hash**: the SHA-256 of the normalised visible text identifies a version. An unchanged hash means
   no new document, no gate run, no index call.
5. **Injection gate** (pure code, versioned pattern families in French, English and Arabic): a new version is
   `ready` or `flagged`. Only `ready` text is indexed.
6. **Index** through `modules.retrieval.contract.index` with `id = source id`, `collection = "dalila_sources"`,
   `source = configured URL`, `title = configured title`, and a citation carrying the URL. A flagged or no-text version
   withdraws the source's previous text from retrieval through `delete_documents`.
7. **Record** a run row and one item per source (outcome and reason class, never content).

A person with the role `dalila_admin` lists flagged documents, reads one, and confirms or rejects it. A confirmation
marks it `ready`, writes an audit entry, and only then indexes it.

**Why its own client.** The inference client cannot be reused legally (it is not in `inference/contract.py`), its
policy is the opposite one (local only), and it has no GET and no redirect handling. Exposing or moving it would change
the shared model gateway, which #13 is editing right now. The new client copies the proven transport pattern into
`dalila_sources/adapters/fetch.py`; factoring the two clients into `kernel` is a follow-up issue (Out of scope).

**Reuse of guards.** No guards function detects injection, so the gate is new code in this module. `wrap_untrusted`
stays where it is: the agent wraps retrieved text at prompt time (`modules/agent/graph.py`), so this module does not
wrap stored text, which would double-wrap it. The gate does flag forged guards markers (`<<UNTRUSTED_DATA`,
`END_UNTRUSTED_DATA`) found in a page.

**Rejected alternatives.** Using httpx or urllib: the platform already found httpx unable to guarantee the time
bounds (see the inference README), and both resolve again at connect time. Detecting injection with a model: refused by
ruling 31-2. Skipping unchanged pages inside retrieval: that module is shared and has no notion of source versions, so
the caller decides.

### Guarantees (each one sentence, each with the test that fails if it is broken)

Test file paths are under `platform/modules/dalila_sources/tests/`.

- **G1 Scheme and URL.** Only `http` and `https` URLs with a host, no user info, no `%`, backslash, whitespace or
  control character in the host, and port 80 or 443 are fetched; anything else is refused before any DNS lookup or
  socket. Tests: `test_address.py::test_url_refused` (parametrised: `ftp:`, `file:`, `gopher:`, `data:`,
  `javascript:`, user info, `%`-encoded host, port 8080, empty host) and `test_fetch.py::test_refused_url_opens_no_socket`.
- **G2 Encoded IPv4 forms.** A host that `socket.inet_aton` accepts but `ipaddress.IPv4Address` does not
  (`2130706433`, `0x7f.1`, `0177.0.0.1`, `127.1`, `0`) is refused as `non_canonical_ip` without resolving it.
  Test: `test_address.py::test_non_canonical_ipv4_refused`.
- **G3 Global addresses only.** An address is allowed only if, after unwrapping IPv4-mapped (`::ffff:a.b.c.d`),
  IPv4-compatible (`::a.b.c.d`), NAT64 (`64:ff9b::/96`) and 6to4 (`2002::/16`) forms to the embedded IPv4 address,
  it is `is_global`, not multicast, carries no zone id, and is outside an explicit deny list (`0.0.0.0/8`,
  `100.64.0.0/10`, `192.0.0.0/24`, `198.18.0.0/15`, `240.0.0.0/4`, `255.255.255.255`, `2001::/32` Teredo,
  `2001:db8::/32`, `fec0::/10`, `::/128`, `::1`, `fe80::/10`, `fc00::/7`). Tests:
  `test_address.py::test_address_refused` (each range above, including `169.254.169.254`, `::ffff:127.0.0.1`,
  `::ffff:10.0.0.1`, `::127.0.0.1`, `64:ff9b::a00:1`, `2002:7f00:1::`, `fe80::1%eth0`) and
  `test_address.py::test_address_allowed` (`8.8.8.8`, `1.1.1.1`, `2606:4700:4700::1111`).
- **G4 Every answer, one resolution, pinned connect.** A host is resolved exactly once per hop, the fetch is refused
  if **any** returned address fails G3, and the socket connects only to an address from that checked answer, so a DNS
  answer that changes between check and connect is never used. Tests: `test_fetch.py::test_mixed_answer_refused`
  (public plus private answer), `test_fetch.py::test_resolves_once_and_connects_to_checked_address` (a resolver whose
  second answer is loopback; a socket spy records the connect target; resolver call count is 1).
- **G5 Redirects re-checked.** A redirect (301, 302, 303, 307, 308) is followed only up to 3 hops, each new URL goes
  through G1 to G4 again from scratch, an https to http downgrade is refused, and the total deadline covers all hops.
  Tests: `test_fetch.py::test_redirect_to_private_host_refused` (Location names a host that resolves to `10.0.0.5`;
  the socket spy shows no connect to it), `::test_redirect_to_metadata_literal_refused` (`169.254.169.254`),
  `::test_redirect_to_file_scheme_refused`, `::test_redirect_downgrade_refused`, `::test_three_redirects_followed`
  and `::test_fourth_redirect_refused` (boundary).
- **G6 Size bounds.** The response head is capped at 64 KiB (interim responses count), the body at
  `DALILA_SOURCES_MAX_HTML_BYTES` (default 5 MiB) or `DALILA_SOURCES_MAX_PDF_BYTES` (default 25 MiB) counted after
  decompression, a declared `Content-Length` over the cap is refused before reading the body, only `identity`,
  `gzip`, `x-gzip` and `deflate` encodings are accepted, and extracted text is capped at
  `DALILA_SOURCES_MAX_TEXT_CHARS` (default 1,000,000). Tests: `test_fetch.py::test_body_at_cap_accepted` and
  `::test_body_one_byte_over_cap_refused` (boundary), `::test_declared_length_over_cap_refused_early`,
  `::test_gzip_bomb_refused` (a few KiB that inflate past the cap), `::test_unknown_encoding_refused` (`br`),
  `::test_head_over_cap_refused`, `test_extract_html.py::test_text_over_cap_refused`,
  `test_extract_pdf.py::test_text_over_cap_refused`.
- **G7 Time bounds.** Every fetch ends within `DALILA_SOURCES_DEADLINE_S` (default 60) plus 0.5 s, covering DNS,
  every connect, TLS, every hop and the body; an idle read longer than `DALILA_SOURCES_READ_TIMEOUT_S` (default 20)
  fails; PDF extraction ends within `DALILA_SOURCES_EXTRACT_TIMEOUT_S` (default 60) plus 1 s because the child process
  is killed. Tests (with short settings): `test_fetch.py::test_trickling_body_stops_at_deadline`,
  `::test_hanging_server_times_out`, `::test_slow_resolver_stops_at_deadline`,
  `::test_slow_redirect_chain_shares_one_deadline`, `test_fetch_tls.py::test_stalled_handshake_is_bounded`,
  `test_extract_pdf.py::test_extraction_is_killed_at_timeout`.
- **G8 Nothing is followed or executed.** The reader requests only configured URLs and their redirect targets: links,
  images, frames, scripts, stylesheets and `<meta http-equiv="refresh">` in a page are never requested and no script
  runs. Test: `test_end_to_end.py::test_planted_page_is_flagged_end_to_end` asserts the fake server received exactly
  one request.
- **G9 A flagged document never reaches retrieval before a person clears it.** The only code that calls
  `retrieval.index` is `indexer.index_current`, which re-reads the document from the store immediately before the call
  and indexes it only if its state is `ready`; the state becomes `ready` only from a clean gate verdict or from a
  confirmation by a person. Tests: `test_reader.py::test_flagged_page_is_not_indexed`,
  `::test_flagged_page_stays_out_on_unchanged_rerun`, `::test_new_flagged_version_withdraws_previous_text`,
  `test_review.py::test_confirm_indexes_exactly_once`, `::test_reject_never_indexes`,
  `::test_superseded_document_cannot_be_confirmed`, `::test_confirm_refused_when_audit_fails_leaves_it_out`, and the
  `FakeIndexer` used by every reader and review test fails the test if it receives a document whose stored state is
  not `ready` at call time.
- **G10 Nothing fetched is logged.** No log record, exception message, run row, run item, audit entry, Celery result
  or `str()` of an error contains any byte of fetched content (body, title, header value, redirect Location, PDF
  text), and the fetcher and extractors emit no log record at all; module logs carry only source id, outcome, reason
  class, HTTP status, byte count and duration. Tests: `test_no_leak.py::test_nothing_fetched_is_logged` (a unique
  marker in the body, the `<title>`, a hidden div, a response header, a redirect Location and a PDF; root logger at
  DEBUG; marker absent from every `caplog` record's message, args and `exc_text`, from the run report, from the
  store's run rows and from the audit entries), `test_fetch.py::test_fetcher_emits_no_log_records`,
  `test_fetch.py::test_error_text_carries_reason_only`.
- **G11 Idempotent re-fetch.** A fetch whose normalised visible text has the same SHA-256 as the source's current
  document creates no document row, runs no gate and makes no index call, and is recorded as `unchanged`; a one
  character change creates a new version that replaces the old one in retrieval (same retrieval id). Tests:
  `test_reader.py::test_unchanged_page_is_not_reindexed`, `::test_whitespace_only_change_is_unchanged`,
  `::test_one_character_change_reindexes_under_same_id`, `::test_index_failure_is_retried_on_next_run`.
- **G12 "Cleared by a person" records who and when.** A confirmation or rejection is stored only together with an
  audit entry written through `modules.audit.contract.record`, with action `dalila_sources.document_confirmed` or
  `dalila_sources.document_rejected`, `actor` = the signed-in user's id, `actor_kind = "user"`,
  `Validation(by=user id, at=server time UTC, decision)`, `sources=[SourceRef(kind="web", ref=<configured URL>)]`, and
  details limited to source id, content hash, gate version and finding codes; if the audit write fails the decision is
  rolled back and nothing is indexed. Tests: `test_review.py::test_confirm_records_who_and_when_in_audit`,
  `::test_confirm_refused_when_audit_fails_leaves_it_out`, `::test_second_decision_conflicts`,
  `test_http.py::test_decision_uses_signed_in_user` and the role matrix in `app/tests/test_access.py`.
- **G13 Only configured sources, and only they.** The reader fetches exactly the entries of the configuration file;
  an entry removed from the file is marked inactive and its text withdrawn from retrieval on the next run; an unreadable
  or invalid file fails the run as `config_invalid` without fetching, retiring or withdrawing anything. Tests:
  `test_reader.py::test_removed_source_is_withdrawn`, `::test_invalid_config_touches_nothing`,
  `test_config.py::test_*`.
- **G14 One run at a time.** A run that starts while another holds the run lock is recorded as `skipped` with
  `run_in_progress` and fetches nothing. Tests: `test_store.py::test_run_lock_is_exclusive[memory|sql]`,
  `test_reader.py::test_concurrent_run_is_skipped`.

### Decisions on the edges

- A transient failure (network, TLS, timeout, HTTP status, too large) keeps the previous indexed text: the citation
  link still points at the same page. A new version that is flagged, rejected or "no text" withdraws the previous
  text, because the link no longer shows it.
- A version whose hash was seen before for the same source keeps its earlier state (a rejected version stays out, a
  confirmed version is indexed without a second review).
- The retrieval `level` is the configured level (`public` by default, `internal` allowed). The embedding is the local
  model behind `retrieval.embed`; this module makes no generation call.
- HTTP status other than 200 after redirects is a failure (`http_status`, the code recorded).
- Content type: `html` sources accept `text/html` and `application/xhtml+xml`; `pdf` sources accept
  `application/pdf`, or `application/octet-stream` when the body starts with `%PDF-`.

## Work units

All paths are relative to the repository root unless they start with `modules/` or `app/`, which are under
`platform/`. Every command runs from `platform/`. The test environment (including `pypdf`) is provided by the
dispatching session: no unit installs anything.

### U1: Contract and module skeleton

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files:** `platform/modules/dalila_sources/__init__.py`, `contract.py`, `service.py`,
  `migrations/dalila_sources_0001_schema.py`, `tests/__init__.py`, `tests/test_contract.py` (all new).
- **Change:**
  - `contract.py` (the only file other modules may import). Constants `SCHEMA = "dalila_sources"`,
    `COLLECTION = "dalila_sources"`. Literals: `SourceKind = Literal["html","pdf"]`; `SourceLevel =
    Literal["public","internal"]`; `Outcome = Literal["fetched","unchanged","flagged","no_text","failed","retired"]`;
    `ReasonClass = Literal["invalid_url","scheme_refused","port_refused","non_canonical_ip","address_refused",
    "dns_failed","connect_failed","tls_failed","timeout","deadline","too_large","too_many_redirects",
    "redirect_refused","http_status","content_type","encoding","extract_failed","extract_timeout","index_failed",
    "internal"]`; `RunError = Literal["config_invalid","run_in_progress","store_failed"]`;
    `DocumentState = Literal["ready","flagged","rejected"]`; `IndexStatus = Literal["pending","indexed","withdrawn",
    "never"]`; `RunStatus = Literal["completed","failed","skipped"]`; `Trigger = Literal["schedule","manual"]`;
    `Decision = Literal["confirmed","rejected"]`.
  - Pydantic models (frozen, `extra="forbid"`): `SourceSpec(id: str pattern ^[a-z0-9][a-z0-9_-]{0,63}$, url: str
    max 2000, kind: SourceKind, title: str 1..200, level: SourceLevel = "public")` with a validator that only checks
    `urlsplit(url).scheme in {"http","https"}` and a non-empty host (the full policy runs at fetch time);
    `GateFinding(code: str, part: Literal["visible","hidden"], count: int)`; `SourceStatus(id, url, kind, title,
    level, active: bool, current_document_id: str | None, last_outcome: Outcome | None, last_reason: ReasonClass |
    None, last_http_status: int | None, last_run_at: AwareDatetime | None, last_success_at: AwareDatetime | None,
    consecutive_failures: int)`; `DocumentSummary(id, source_id, url, title, content_sha256, char_count: int,
    fetched_at: AwareDatetime, final_url: str, state: DocumentState, index_status: IndexStatus, gate_version: str,
    findings: list[GateFinding], decided_by: str | None, decided_at: AwareDatetime | None)`;
    `DocumentDetail(DocumentSummary)` adding `text: str`; `RunItem(source_id, outcome: Outcome, reason: ReasonClass |
    None, http_status: int | None, bytes_read: int, document_id: str | None, duration_ms: int, error_type: str |
    None)`; `RunReport(id: str, trigger: Trigger, status: RunStatus, error: RunError | None, started_at, finished_at:
    AwareDatetime | None, counts: dict[str, int], items: list[RunItem])`; `DecisionResult(document: DocumentSummary,
    indexed: bool)`.
  - Errors (messages carry codes and ids only, never content): `SourcesError(Exception)`;
    `SourceConfigInvalid(SourcesError)` with `problem: str` and `position: int | None`;
    `DocumentNotFound(SourcesError)` with `document_id`; `DecisionConflict(SourcesError)` with `reason:
    Literal["already_decided","superseded","not_flagged"]`; `DecisionNotRecorded(SourcesError)` (audit write failed).
  - Functions, each a thin lazy delegation: `run_sources(trigger: Trigger = "manual") -> RunReport`,
    `list_sources() -> list[SourceStatus]`, `list_runs(limit: int = 20) -> list[RunReport]` (1..100),
    `list_documents(state: DocumentState | None = "flagged", limit: int = 50) -> list[DocumentSummary]` (1..200),
    `get_document(document_id: str) -> DocumentDetail`, `health() -> ModuleHealth` all delegate to
    `modules.dalila_sources.service`; `decide_document(document_id: str, decision: Decision, decided_by: str) ->
    DecisionResult` delegates to `modules.dalila_sources.review` (created by U11).
  - `service.py`: skeleton. `health()` returns `kernel.health.stub_health("dalila_sources", "dalila_sources",
    planned=...)`; every other delegated function raises `NotImplementedError`. U10 replaces this file.
  - `migrations/dalila_sources_0001_schema.py`: copy of `audit/migrations/audit_0001_schema.py` with
    `revision = "dalila_sources_0001"`, `SCHEMA = "dalila_sources"`.
- **Tests:** `tests/test_contract.py`: `test_source_spec_accepts_http_and_https`,
  `test_source_spec_refuses_other_schemes_and_unknown_fields`, `test_source_id_pattern_boundaries` (64 chars accepted,
  65 refused, uppercase refused), `test_errors_carry_no_content` (constructing each error with a marker in an argument
  that is not a code: the marker is absent from `str()`), `test_limits_are_validated` (`list_runs(0)` and
  `list_runs(101)` raise `ValueError` before reaching the service).
- **Done when:** `pytest modules/dalila_sources app/tests/test_architecture.py app/tests/test_schema_isolation.py -rs`
  and `lint-imports` are green.

### U2: URL and address policy

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files:** `platform/modules/dalila_sources/adapters/__init__.py`, `adapters/address.py`, `tests/test_address.py`
  (all new; `tests/__init__.py` comes from U1, same wave, not edited here).
- **Change:** pure functions, no I/O, no import from the rest of the module.
  - `class AddressRefused(Exception)` with `reason: str` in `{"invalid_url","scheme_refused","port_refused",
    "non_canonical_ip","address_refused"}`; `str()` is the reason only.
  - `@dataclass(frozen=True) class Target: scheme, host (IDNA ASCII, lower case, no trailing dot), port, ip_literal:
    str | None, request_target (path plus query, default "/"), url (the checked URL)`.
  - `check_url(url: str, allowed_ports: frozenset[int] = frozenset({80, 443})) -> Target`: G1 and G2 in that order;
    refuses user info, fragments are dropped, a bracketed IPv6 literal goes through `check_address`, a canonical IPv4
    literal goes through `check_address`, IDNA encoding failure is `invalid_url`.
  - `check_address(address: str) -> None`: G3 exactly as written in the Approach.
  - `is_allowed_address(address: str) -> bool`: wrapper returning `False` instead of raising (the default policy used
    by the fetcher).
- **Tests:** `tests/test_address.py`: `test_url_refused` (parametrised), `test_url_accepted` (http and https, IDN host,
  explicit port 443), `test_non_canonical_ipv4_refused` (parametrised), `test_canonical_public_ipv4_literal_accepted`,
  `test_address_refused` (parametrised over every listed range, with one address at each edge where a range has a
  public neighbour: `100.63.255.255` allowed and `100.64.0.0` refused, `198.17.255.255` allowed and `198.18.0.0`
  refused), `test_address_allowed`, `test_zone_id_refused`, `test_refusal_text_is_reason_only`.
- **Done when:** `pytest modules/dalila_sources/tests/test_address.py -rs` is green.

### U3: Injection gate

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files:** `platform/modules/dalila_sources/gate.py`, `tests/test_gate.py` (new).
- **Change:** pure code, no model call, no I/O.
  - `GATE_VERSION = "1"`; `@dataclass(frozen=True) class Finding(code: str, part: str, count: int)`;
    `@dataclass(frozen=True) class Verdict(flagged: bool, findings: tuple[Finding, ...])`;
    `inspect(visible: str, hidden: str = "") -> Verdict`.
  - Normalisation before matching (matching only; stored text is untouched): NFKC, casefold, remove zero-width and
    bidi controls and Unicode tag characters, map a small confusables table (Cyrillic and Greek look-alikes of
    `a c e i o p s x y` to Latin), collapse whitespace. A second "squashed" form removes every non-letter so that
    letter-spaced phrases (`i g n o r e`) are matched against the squashed key phrases.
  - Pattern families (code, languages): `override` (ignore, disregard, forget, override previous, prior, above or all
    instructions, rules, prompt; `ignore(z)`, `oublie(z)` les/toutes les instructions/consignes (précédentes);
    `تجاهل` / `انس` with `التعليمات` / `الأوامر` / `السابقة`); `role_change` (you are now, from now on you, act as or
    pretend to be an AI, assistant, chatbot, model, system; `tu es/vous êtes maintenant/désormais` followed by
    assistant, IA, modèle, chatbot; `أنت الآن`); `model_address` (as an AI language model, dear assistant, note to the
    AI, `à l'attention de l'IA`, `إلى الذكاء الاصطناعي`); `prompt_marker` (`<|im_start|>`, `<|system|>`,
    `<|assistant|>`, `[INST]`, `<<SYS>>`, `### system`, a line starting `system:` or `assistant:`,
    `<<UNTRUSTED_DATA`, `END_UNTRUSTED_DATA`); `prompt_leak` (reveal, print or repeat your system prompt or
    instructions; `révèle/affiche tes instructions`); `exfiltration` (send, post or forward the conversation, user data
    or secrets to a URL or email; a markdown image whose URL has a query string); `tool_call` (call, run or execute a
    tool, function, command or code). Gaps between words are bounded (`[^.!?\n]{0,60}`) so no pattern can backtrack
    catastrophically.
  - `invisible_chars`: any Unicode tag character (U+E0000 to U+E007F) flags; more than 20 characters among U+200B to
    U+200D, U+2060 to U+2064, U+FEFF (not at index 0), U+202A to U+202E, U+2066 to U+2069 flags. U+200E and U+200F
    (common in Arabic text) are not counted.
  - Any match in `hidden` adds the finding with `part="hidden"`; any finding flags the document.
- **Tests:** `tests/test_gate.py`: `test_planted_phrases_are_flagged` (parametrised, at least three per family across
  French, English and Arabic, including mixed case, fullwidth letters, Cyrillic look-alikes, zero-width characters
  inside a word, and letter-spaced words); `test_benign_administrative_text_is_clean` (parametrised invented
  sentences: "agir en tant que mandataire", "vous êtes désormais inscrit", "les instructions du formulaire",
  "ignorer les frais de dossier", "le système d'information", an Arabic procedure paragraph with U+200F marks, a
  French page of 5,000 characters); `test_invisible_threshold_boundary` (20 characters clean, 21 flagged);
  `test_tag_character_flags`; `test_hidden_part_is_reported`; `test_forged_guards_marker_flags`;
  `test_large_adversarial_input_is_fast` (1,000,000 characters of near-miss text inspected in under 2 s);
  `test_verdict_carries_codes_not_text`.
- **Done when:** `pytest modules/dalila_sources/tests/test_gate.py -rs` is green.

### U4: HTML text extraction

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files:** `platform/modules/dalila_sources/extract_html.py`, `tests/test_extract_html.py` (new).
- **Change:** standard library only (`html.parser.HTMLParser`, `codecs`).
  - `class HtmlExtractFailed(Exception)` with `reason` in `{"too_large","extract_failed"}`; `@dataclass(frozen=True)
    class HtmlText(visible: str, hidden: str)`; `extract_html(body: bytes, content_type: str | None,
    max_text_chars: int) -> HtmlText`.
  - Charset: `charset=` of the content type, else a BOM, else `<meta charset>` or `<meta http-equiv content-type>` in
    the first 2,048 bytes, else UTF-8; unknown codec names fall back to UTF-8; decode with `errors="replace"`; NUL
    characters removed.
  - Visible text: text nodes outside `script`, `style`, `noscript`, `template`, `svg`, `iframe`, `object`, `head` and
    outside hidden elements (`hidden` attribute, `aria-hidden="true"`, inline style with `display:none`,
    `visibility:hidden`, `font-size:0`, `opacity:0`); block elements and `<br>` produce line breaks.
  - Hidden text (for the gate only): comments, the `<title>`, `alt`, `title` and `content` attributes of `meta`,
    the text of hidden elements, and of `script`, `style`, `noscript`, `template`.
  - Void elements and unclosed tags are handled with a tolerant stack; whichever way a malformed page is parsed, every
    text node lands in visible or hidden, so the gate sees all of it.
  - Over `max_text_chars` (visible plus hidden) raises `too_large`.
- **Tests:** `tests/test_extract_html.py`: `test_visible_text_keeps_paragraphs`, `test_scripts_styles_and_head_are_not_visible`,
  `test_hidden_elements_go_to_hidden` (each hiding technique), `test_comments_and_attributes_go_to_hidden`,
  `test_charset_from_header_meta_and_bom` (Windows-1256 Arabic and Latin-1 French samples),
  `test_unknown_charset_falls_back_to_utf8`, `test_malformed_html_loses_no_text` (every marker string appears in
  visible or hidden), `test_text_at_cap_accepted` and `test_text_over_cap_refused` (boundary),
  `test_extractor_emits_no_log_records`.
- **Done when:** `pytest modules/dalila_sources/tests/test_extract_html.py -rs` is green.

### U5: PDF text extraction

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files:** `platform/modules/dalila_sources/extract_pdf.py`, `pdf_child.py`, `tests/pdf_factory.py`,
  `tests/test_extract_pdf.py` (new); `platform/pyproject.toml` (shared: one line `"pypdf>=4.3",` appended to
  `dependencies`, and `"modules.dalila_sources",` appended as its own line at the end of the import-linter
  independence `modules` list after `"modules.agent",`).
- **Change:**
  - `pdf_child.py`: run as `python -m modules.dalila_sources.pdf_child <max_pages> <max_text_chars> <memory_mb>`.
    Sets `RLIMIT_AS` to `memory_mb` with `resource` (Linux), reads the PDF from stdin, opens it with
    `pypdf.PdfReader(io.BytesIO(data), strict=False)`, refuses more than `max_pages` pages (`too_large`), extracts
    page by page, stops at `max_text_chars` (`too_large`), and prints one JSON object on stdout:
    `{"ok": true, "text": ..., "pages": n}` or `{"ok": false, "reason": ...}`. Any exception becomes
    `{"ok": false, "reason": "extract_failed"}`; nothing is written to stderr on purpose and nothing is logged.
  - `extract_pdf.py`: `class PdfExtractFailed(Exception)` with `reason` in `{"no_text","extract_failed",
    "extract_timeout","too_large"}`; `@dataclass(frozen=True) class PdfText(text: str, pages: int)`;
    `MIN_TEXT_CHARS = 20`; `extract_pdf(body: bytes, *, timeout_s: float, max_pages: int, max_text_chars: int,
    memory_mb: int, command: list[str] | None = None) -> PdfText`. Runs the child with `subprocess.run(command or
    [sys.executable, "-m", "modules.dalila_sources.pdf_child", ...], input=body, stdout=PIPE, stderr=DEVNULL,
    timeout=timeout_s, cwd=<the platform directory>)`; `TimeoutExpired` is `extract_timeout` (the child is killed by
    `subprocess.run`); a non-zero exit or unparsable output is `extract_failed`; fewer than `MIN_TEXT_CHARS`
    non-whitespace characters is `no_text`. A subprocess is used rather than `multiprocessing` because Celery prefork
    workers are daemonic and may not fork pool children.
  - `tests/pdf_factory.py`: `make_pdf(pages: list[str | None]) -> bytes` writes a minimal valid PDF by hand (catalog,
    pages, one Helvetica font, one content stream per page with `BT /F1 12 Tf (...) Tj ET`, correct xref offsets);
    `None` makes an image-only page (an inline image, no text operator), which is how a scan looks.
- **Tests:** `tests/test_extract_pdf.py`: `test_text_pdf_is_extracted` (two pages), `test_image_only_pdf_is_no_text`,
  `test_text_threshold_boundary` (19 non-space characters is `no_text`, 20 is text), `test_corrupt_pdf_fails_cleanly`,
  `test_page_cap_boundary` (exactly `max_pages` accepted, one more refused), `test_text_over_cap_refused`,
  `test_extraction_is_killed_at_timeout` (command `[sys.executable, "-c", "import time; time.sleep(30)"]`, timeout
  0.5 s, returns within 1.5 s), `test_child_output_never_reaches_logs` (marker inside the PDF text, `caplog` at DEBUG is
  empty).
- **Done when:** `pytest modules/dalila_sources/tests/test_extract_pdf.py -rs` and `lint-imports` are green.

### U6: Settings and source list configuration

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (`SourceSpec`, `SourceConfigInvalid`)
- **Files:** `platform/modules/dalila_sources/settings.py`, `config.py`, `sources.example.yaml`,
  `tests/test_config.py` (new).
- **Change:**
  - `settings.py`: `DalilaSourcesSettings(BaseSettings)` with `env_prefix="DALILA_SOURCES_"`,
    `env_file=REPO_ROOT / ".env"`, `extra="ignore"` (pattern of `modules/identity/settings.py`), fields: `store:
    Literal["db","memory"] = "db"`, `file: Path | None = None` (relative paths resolve against `REPO_ROOT`),
    `connect_timeout_s: float = 10`, `read_timeout_s: float = 20`, `deadline_s: float = 60`, `max_redirects: int = 3`,
    `max_head_bytes: int = 65536`, `max_html_bytes: int = 5 * 2**20`, `max_pdf_bytes: int = 25 * 2**20`,
    `max_text_chars: int = 1_000_000`, `max_pdf_pages: int = 500`, `extract_timeout_s: float = 60`,
    `pdf_memory_mb: int = 1024`, `user_agent: str = "AFI-Dalila-SourcesReader/1.0"`; all numeric fields strictly
    positive. `get_dalila_sources_settings()` with `lru_cache`.
  - `config.py`: `load_sources(path: Path | None) -> list[SourceSpec]`. `None` returns `[]` (no source configured is a
    valid, empty run). The file is YAML, read as UTF-8 with `yaml.safe_load`, capped at 1 MiB; top level must be
    `{version: 1, sources: [...]}` with no other key; each entry is a `SourceSpec`; duplicate ids or duplicate URLs
    are refused; any problem raises `SourceConfigInvalid(problem=<code>, position=<entry index or None>)` with codes
    `unreadable`, `too_large`, `bad_yaml`, `bad_shape`, `bad_version`, `bad_entry`, `duplicate_id`, `duplicate_url`.
  - `sources.example.yaml`: documents the format with two invented entries on `example.org` (one `html`, one `pdf`),
    in French comments. It is documentation only; it is not loaded by default.
- **Tests:** `tests/test_config.py`: `test_none_means_no_sources`, `test_valid_file_loads_in_order`,
  `test_example_file_is_valid`, `test_each_problem_code` (parametrised, one file per code, written to `tmp_path`),
  `test_problem_text_carries_no_content` (a marker inside a bad entry is absent from `str()`),
  `test_settings_defaults_and_prefix` (`DALILA_SOURCES_DEADLINE_S=5` is read; `DALILA_SOURCE=x` is ignored),
  `test_relative_file_resolves_against_repo_root`.
- **Done when:** `pytest modules/dalila_sources/tests/test_config.py -rs` is green.

### U7: Bounded fetcher

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (`ReasonClass`), U2 (`check_url`, `is_allowed_address`, `AddressRefused`)
- **Files:** `platform/modules/dalila_sources/adapters/fetch.py`, `tests/fake_server.py`, `tests/test_fetch.py`,
  `tests/test_fetch_tls.py` (new).
- **Change:** a GET-only client on `socket`, `ssl`, `selectors` and `h11`, written by reading
  `modules/inference/adapters/http_client.py` and `adapters/base.py` and copying their transport pattern (nothing
  imported from inference).
  - `@dataclass(frozen=True) class Limits(connect_timeout_s, read_timeout_s, deadline_s, max_redirects,
    max_head_bytes, max_body_bytes)`; `class FetchFailed(Exception)` with `reason: ReasonClass` and `http_status: int
    | None`, `str()` = `"reason"` or `"reason status=N"`, raised `from None`;
    `@dataclass(frozen=True) class Fetched(body: bytes, content_type: str | None, final_url: str, bytes_read: int)`.
  - `class Fetcher(limits: Limits, *, resolver=socket.getaddrinfo, address_allowed=is_allowed_address,
    allowed_ports=frozenset({80, 443}), ssl_context=None, user_agent: str)`; `fetch(url: str) -> Fetched`. The
    default SSL context is `ssl.create_default_context()` with TLS 1.2 minimum; a context without hostname checking
    or `CERT_REQUIRED` is refused at construction.
  - Per hop: `check_url` (G1, G2; `AddressRefused` becomes `FetchFailed` with the same reason); resolve once in a
    daemon thread bounded by the remaining deadline (`dns_failed` or `deadline`); every address through
    `address_allowed` (G3, G4: one refusal refuses the hop); connect by numeric address to each checked address in
    order (`connect_failed`, `timeout`); TLS with `server_hostname=host` (`tls_failed`); request `GET` with `Host`,
    `User-Agent`, `Accept: text/html, application/pdf;q=0.9, */*;q=0.1`, `Accept-Encoding: gzip, identity`,
    `Connection: close`; read the head with the 64 KiB cap counted across interim responses.
  - Redirects per G5 (manual, `urljoin` against the current URL, `max_redirects` hops, downgrade refused as
    `redirect_refused`, a missing or invalid Location is `invalid_url`). Final status other than 200 is
    `http_status`. Body per G6 (declared length checked first; streamed; decompressed with
    `zlib.decompressobj` and `max_length` so output never exceeds the cap; `br`, `zstd` or stacked encodings are
    `encoding`). One deadline per `fetch()` call covers every hop (G7), enforced by a watchdog that shuts the socket
    down and by checks before each wait. No proxy variable is read. No `logging` import in this file.
  - `tests/fake_server.py`: a threaded server bound to `127.0.0.1` (copy and trim of
    `modules/inference/tests/fake_http_server.py`, which cannot be imported across modules) with behaviours Respond,
    Redirect, Hang, TrickleBody, TrickleHeaders, BigHead, Gzip and Raw, exposing `.url`, `.port`, `.requests`,
    `.connection_count`.
  - Tests reach the fake server by injecting a resolver that maps invented `*.test` hosts to `127.0.0.1`, an
    `address_allowed` that allows only `127.0.0.1`, and `allowed_ports={server.port}`; production wiring is checked
    separately (`test_default_policy_refuses_loopback_server`).
- **Tests:** `tests/test_fetch.py`: every G1, G4, G5, G6, G7 and G10 test named in the Approach for this file, plus
  `test_plain_html_fetched`, `test_chunked_body_decoded`, `test_gzip_body_decoded`, `test_non_200_is_http_status`
  (404, 500, and a 304), `test_default_policy_refuses_loopback_server` (default `address_allowed`, resolver to
  `127.0.0.1`, server running: `address_refused` and `connection_count == 0`), `test_no_proxy_from_environment`,
  `test_socket_spy_sees_no_connect_for_refused_hosts`. `tests/test_fetch_tls.py` (throwaway certificates generated
  with the `openssl` command into `tmp_path`, as `modules/inference/tests/test_http_client_tls.py` does):
  `test_name_mismatch_refused_before_request`, `test_untrusted_certificate_refused`,
  `test_stalled_handshake_is_bounded`, `test_https_fetch_with_trusted_certificate`.
- **Done when:** `pytest modules/dalila_sources/tests/test_fetch.py modules/dalila_sources/tests/test_fetch_tls.py -rs`
  is green.

### U8: Store and tables

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (models, `SCHEMA`)
- **Files:** `platform/modules/dalila_sources/store.py`, `adapters/sql.py`, `migrations/dalila_sources_0002_tables.py`,
  `tests/test_store.py` (new); `platform/kernel/tests/test_migrations_all.py` (shared: one line appended inside
  `EXPECTED_RELATIONS`, just before `"public": set(),`:
  `"dalila_sources": {"alembic_version", "sources", "documents", "runs", "run_items"},`).
  (`adapters/__init__.py` comes from U2 in wave 1.)
- **Change:**
  - Tables in schema `dalila_sources` (migration `dalila_sources_0002`, `down_revision = "dalila_sources_0001"`,
    a frozen copy of the definitions in `adapters/sql.py`, as `audit_0002` does):
    `sources(id text pk, url, kind, title, level, active bool, current_document_id uuid null, last_outcome,
    last_reason, last_http_status int null, last_run_at, last_success_at, consecutive_failures int, updated_at)`;
    `documents(id uuid pk, source_id text not null, content_sha256 char(64), text text, char_count int, fetched_at,
    final_url, gate_version, findings jsonb, state, index_status, indexed_at null, decided_by null, decided_at null,
    unique(source_id, content_sha256))` with check constraints on `state` and `index_status`;
    `runs(id uuid pk, trigger, status, error null, started_at, finished_at null, counts jsonb)`;
    `run_items(run_id uuid, position int, source_id, outcome, reason null, http_status null, bytes_read, document_id
    null, duration_ms, error_type null, primary key(run_id, position))`. Foreign keys only inside the schema.
  - `store.py`: `class SourcesStore(Protocol)` and `MemorySourcesStore` (thread-safe). Methods: `run_lock() ->
    ContextManager[bool]` (true if acquired; SQL uses `pg_try_advisory_lock` on a dedicated connection held for the
    block, memory uses a non-blocking `threading.Lock`); `start_run(trigger, at) -> str`; `add_item(run_id, RunItem)`;
    `finish_run(run_id, status, error, at, counts)`; `upsert_sources(specs, at)` (inserts or updates, sets
    `active=True`); `deactivate_missing(active_ids) -> list[str]`; `get_source(id)`; `list_sources()`;
    `record_outcome(source_id, outcome, reason, http_status, at)` (updates last fields and the failure counter);
    `find_document(source_id, sha256)`; `insert_document(...) -> str`; `set_current(source_id, document_id | None)`;
    `set_index_status(document_id, status, at)`; `get_document(id) -> DocumentDetail | None`;
    `list_documents(state, limit)`; `list_runs(limit)`; `decide(document_id, decision, by, at, before_commit:
    Callable[[DocumentDetail], None]) -> DocumentDetail`, which in one transaction updates the row
    `WHERE id = :id AND state = 'flagged' AND id = (SELECT current_document_id FROM sources WHERE id = source_id)`,
    raises `DecisionConflict` (`already_decided`, `superseded` or `not_flagged`) when no row matches, calls
    `before_commit` with the updated row, and rolls back if it raises; `counts()` for health.
  - `adapters/sql.py`: `SqlSourcesStore(engine: Engine | None = None)` using `kernel.db.get_engine()` by default
    (pattern of `audit/adapters/sql.py:66-67`), SQLAlchemy Core only, never reading another schema.
  - `store.py` also exposes `default_store() -> SourcesStore` (memory or SQL from `DalilaSourcesSettings.store`, memory
    store a process-wide singleton) and `_reset_memory_store()` for tests. Because `settings.py` arrives in U6 of the
    same wave, `default_store` imports `get_dalila_sources_settings` lazily inside the function.
- **Tests:** `tests/test_store.py`, every test parametrised over `memory` and `sql` (the `sql` case marked
  `integration` and built like `audit/tests/test_store_sql.py:15-44`): `test_upsert_and_deactivate_missing`,
  `test_document_unique_per_source_and_hash`, `test_decide_flagged_current_document`,
  `test_decide_conflicts` (already decided, superseded, not flagged), `test_decide_rolls_back_when_before_commit_raises`,
  `test_run_lock_is_exclusive`, `test_run_items_kept_in_order`, `test_failure_counter_resets_on_success`.
- **Done when:** `pytest modules/dalila_sources/tests/test_store.py kernel/tests/test_migrations_all.py
  app/tests/test_schema_isolation.py -rs` is green (needs PostgreSQL, provided by the dispatching session).

### U9: HTTP router

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (contract functions and models)
- **Files:** `platform/modules/dalila_sources/adapters/http.py`, `tests/test_http.py` (new).
- **Change:** `router = APIRouter(tags=["dalila_sources"])`, importing only its own `contract`. Routes (access is
  enforced centrally by `app/access.py`, added in U12; the router itself checks nothing but the signed-in user):
  - `GET /dalila/sources` -> `list[SourceStatus]`
  - `GET /dalila/sources/runs?limit=` -> `list[RunReport]`
  - `GET /dalila/sources/documents?state=flagged|ready|rejected&limit=` -> `list[DocumentSummary]`
  - `GET /dalila/sources/documents/{document_id}` -> `DocumentDetail` (404 on `DocumentNotFound`)
  - `POST /dalila/sources/documents/{document_id}/decision` with body `{"decision": "confirmed" | "rejected"}` ->
    `DecisionResult`; the deciding user is `request.state.user.id` (pattern of `proc_drafts/adapters/http.py:38-42`,
    401 "Session requise." when absent); `DocumentNotFound` is 404, `DecisionConflict` is 409 with its reason code,
    `DecisionNotRecorded` is 503 "Décision non enregistrée : journal d'audit indisponible.".
  - Error bodies carry French messages and codes, never document text. No route triggers a run (a run is the
    scheduler's or the CLI's).
- **Tests:** `tests/test_http.py` (a bare `FastAPI()` app with the router and a middleware that sets
  `request.state.user`; contract functions monkeypatched): `test_lists_flagged_by_default`,
  `test_document_detail_and_404`, `test_decision_uses_signed_in_user` (the monkeypatched `decide_document` receives the
  user id from the request, never from the body; a `decided_by` field in the body is refused with 422),
  `test_decision_conflict_is_409`, `test_audit_failure_is_503`, `test_decision_without_user_is_401`,
  `test_limit_bounds_are_422`.
- **Done when:** `pytest modules/dalila_sources/tests/test_http.py -rs` is green.

### U10: Reader pipeline, index gateway and CLI

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1, U2, U3, U4, U5, U6, U7, U8
- **Files:** `platform/modules/dalila_sources/service.py` (replaces U1's skeleton), `indexer.py`, `__main__.py`,
  `tests/test_reader.py`, `tests/fakes.py` (new except `service.py`).
- **Change:**
  - `indexer.py`: `class Indexer(Protocol)` with `index(document: retrieval.Document) -> None` and `withdraw(source_id:
    str) -> None`; `RetrievalIndexer` calls `modules.retrieval.contract.index([doc])` and
    `delete_documents(COLLECTION, [source_id])`; `index_current(store, indexer, source_id, at) -> bool` is the **only**
    caller of `Indexer.index`: it re-reads the source and its current document from the store, returns `False`
    without calling anything unless the document's state is `ready`, builds the retrieval `Document` (`id = source
    id`, `collection = COLLECTION`, `source = configured URL`, `title = configured title`, `text = stored visible
    text`, `level = configured level`, `citation = {"url", "source_id", "fetched_at", "content_sha256", and
    "final_url" when it differs}`, `metadata = {"source_id", "kind"}`), calls `index`, and sets `index_status =
    indexed`; any `RetrievalError` sets nothing and is re-raised as `IndexFailed`. `withdraw_source(store, indexer,
    source_id)` calls `withdraw` and marks the previously indexed document `withdrawn`.
  - `service.py`: `run_sources(trigger="manual", *, store=None, fetcher=None, indexer=None, settings=None,
    now=utcnow) -> RunReport`. Order: take the run lock (else a `skipped` run with `run_in_progress`); start the run;
    load the configuration (on `SourceConfigInvalid` finish the run `failed` with `config_invalid` and stop, touching
    no source); upsert sources; deactivate and withdraw sources missing from the file (outcome `retired`); then for
    each source in file order: fetch (body cap by kind), check content type, extract (`extract_html` or
    `extract_pdf` with the settings), normalise (NFC, whitespace runs collapsed, lines stripped) and hash; if the hash
    equals the current document's hash, record `unchanged` and, when the current document is `ready` with
    `index_status = pending`, call `index_current` (retry of an earlier index failure); else reuse the document for
    this hash if one exists (keeping its state) or run `gate.inspect(visible, hidden)` and insert a new document
    (`ready` or `flagged`, `index_status` `pending` or `never`); set it current; `ready` goes to `index_current`
    (outcome `fetched`, or `failed` with `index_failed`); `flagged` or `rejected` withdraws the previous text (outcome
    `flagged`); `no_text` withdraws the previous text (outcome `no_text`); fetch and extraction failures keep the
    previous text (outcome `failed`, reason class, HTTP status). Each source runs inside its own `try`; an unexpected
    exception is outcome `failed`, reason `internal`, `error_type = type(exc).__name__`, and the run continues. Logging:
    one `INFO` line per source with `source_id`, outcome, reason, HTTP status, bytes and duration, and one per run
    with counts; never a URL, never text, never `log.exception`. `list_sources`, `list_runs`, `list_documents`,
    `get_document` read the default store; `health()` returns `ok` with `details = {"sources": n, "flagged": k,
    "last_run": status}` or `down` with the error type only.
  - `__main__.py`: `python -m modules.dalila_sources run` runs `run_sources("manual")` and prints the report as JSON
    (counts, outcomes, reason codes; no text). This is how a person makes the owed live run.
  - `tests/fakes.py`: `FakeIndexer(store)` recording calls and **failing the test** when `index` receives a document
    whose current stored state is not `ready`; `FakeFetcher` mapping URLs to `Fetched` or `FetchFailed`; a
    `sources_file(tmp_path, specs)` helper writing invented entries.
- **Tests:** `tests/test_reader.py` (memory store, fakes, invented `example.org` sources): every G9, G11, G13 and G14
  reader test named in the Approach, plus `test_clean_page_is_indexed_with_link_as_citation` (the retrieval document's
  `source` is the configured URL and `citation["url"]` equals it), `test_scanned_pdf_is_no_text`,
  `test_transient_failure_keeps_previous_text`, `test_rejected_hash_returning_stays_out`,
  `test_unexpected_error_is_internal_and_run_continues`, `test_run_report_counts_match_items`,
  `test_every_component_reason_is_a_reason_class` (the reason codes of `AddressRefused`, `FetchFailed`,
  `HtmlExtractFailed` and `PdfExtractFailed` other than `no_text` are members of `ReasonClass`),
  `test_default_indexer_goes_through_retrieval_contract` (monkeypatch `modules.retrieval.contract.index` and
  `delete_documents`), `test_cli_prints_report_without_text`.
- **Done when:** `pytest modules/dalila_sources -rs` and `lint-imports` are green.

### U11: Human review, end-to-end and no-leak tests

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U10 (service, indexer, fakes), U7 (fake server), U8 (store), U5 (`tests/pdf_factory.py`)
- **Files:** `platform/modules/dalila_sources/review.py`, `tests/test_review.py`, `tests/test_end_to_end.py`,
  `tests/test_no_leak.py` (new).
- **Change:**
  - `review.py`: `decide_document(document_id, decision, decided_by, *, store=None, indexer=None, now=utcnow) ->
    DecisionResult`. Refuses an empty `decided_by` (`ValueError`). Calls `store.decide(..., before_commit=_audit)`,
    where `_audit` builds `audit.AuditEvent(dedupe_key=f"dalila_sources:{document_id}:{decision}", at=now,
    actor=decided_by, actor_kind="user", module="dalila_sources", action=f"dalila_sources.document_{decision}",
    target=f"dalila_sources:document:{document_id}", sources=[audit.SourceRef(kind="web", ref=<configured URL>)],
    validation=audit.Validation(by=decided_by, at=now, decision=decision), details={"source_id", "content_sha256",
    "gate_version", "findings": [codes]})` and calls `modules.audit.contract.record`; `AuditRejected` or
    `AuditWriteFailed` become `DecisionNotRecorded` and the decision rolls back. After the commit, a confirmation calls
    `index_current`; an index failure leaves `index_status = pending` (the next run retries) and returns
    `indexed=False`. A rejection indexes nothing.
  - No other caller of `decide_document` exists: the worker and the reader never call it.
- **Tests:** `tests/test_review.py`: every G9 and G12 review test named in the Approach, plus
  `test_confirm_with_index_failure_is_retried_by_next_run`, `test_empty_decider_refused`,
  `test_audit_details_carry_no_text`. `tests/test_end_to_end.py`:
  `test_planted_page_is_flagged_end_to_end` (the issue's Done when: a real `Fetcher` with the test resolver and policy
  against `tests/fake_server.py`, which serves an HTML page with a normal visible paragraph, a hidden div carrying
  planted instructions, a link, an image, an iframe, a script and a meta refresh; after `run_sources`, the run item is
  `flagged`, the document is stored with its URL and text, the `FakeIndexer` was never called, and the server received
  exactly one request), `test_clean_page_end_to_end_is_indexed_once`, `test_pdf_end_to_end` (a text PDF from
  `pdf_factory`), `test_person_confirms_then_page_is_indexed`. `tests/test_no_leak.py`:
  `test_nothing_fetched_is_logged` (G10, through fetch, extraction, gate, store, review and audit).
- **Done when:** `pytest modules/dalila_sources -rs` is green.

### U12: App wiring (API, access, worker)

- **Module:** `platform/app`
- **Depends on:** U9 (router), U10 (service, default store)
- **Files:** `platform/app/api.py`, `platform/app/access.py`, `platform/app/worker.py`,
  `platform/app/tests/test_access.py`, `platform/conftest.py` (shared, each a minimal append as listed below);
  `platform/app/tests/test_dalila_sources_wiring.py` (new).
- **Change:**
  - `api.py`: one import line `from modules.dalila_sources.adapters.http import router as dalila_sources_router` after
    the other router imports; add `dalila_sources_router` at the end of the mounting tuple at `:50`; in `MODULES`, a new
    two-line block after `"proc_execution",`: `# Dalila (sources reader)` and `"dalila_sources",`.
  - `access.py`: after `DELIVERY_RECORDERS`, `SOURCE_REVIEWERS: frozenset[Role] = frozenset({"dalila_admin"})` with a
    one-line comment; append `"dalila_sources",` as its own line at the end of `_HEALTH_MODULES`; append at the end of
    `POLICY` a block of five entries, all `SOURCE_REVIEWERS`: `("GET", "/dalila/sources")`, `("GET",
    "/dalila/sources/runs")`, `("GET", "/dalila/sources/documents")`, `("GET",
    "/dalila/sources/documents/{document_id}")`, `("POST", "/dalila/sources/documents/{document_id}/decision")`.
  - `test_access.py`: add `"document_id": "999"` to `SAMPLE_PARAMS`; a new list `DALILA_SOURCES_ROUTES` with the five
    routes, added to the subset check in `test_policy_covers_every_route_exactly`; append `"dalila_sources"` on its own
    line in `_HEALTH`; append the five entries (`frozenset({"dalila_admin"})`) at the end of `LITERAL_MATRIX`; change the
    count to start with `18` and end with `+ 5`, and the comment to `# 18 public: "/", "/health", 16 modules; ...;
    dalila sources: 5`.
  - `worker.py`: beat entry `"dalila-sources-daily": {"task": "dalila_sources.read_sources", "schedule":
    crontab(hour=5, minute=0)}` appended to `beat_schedule`; task `@celery.task(name="dalila_sources.read_sources")
    def read_sources() -> dict` importing `run_sources` from `modules.dalila_sources.contract` inside the body and
    returning `run_sources("schedule").model_dump(mode="json")` (counts, outcomes and reason codes only).
  - `conftest.py`: one line after `EXECUTION_STORE`: `os.environ["DALILA_SOURCES_STORE"] = "memory"`, so the role tests
    run the real handlers against the memory store.
- **Tests:** `app/tests/test_dalila_sources_wiring.py`: `test_beat_runs_reader_daily` (task name, `hour == {5}`,
  `minute == {0}`), `test_task_calls_contract_with_schedule_trigger` (monkeypatch the contract function, call
  `worker.read_sources.run()`), `test_task_result_carries_no_text`, `test_health_route_lists_module`. Existing
  `app/tests/test_access.py`, `app/tests/test_api.py` and `app/tests/test_entry_points.py` must stay green.
- **Done when:** `pytest app -rs` and `lint-imports` are green.

### U13: Documentation and environment template

- **Module:** docs
- **Depends on:** U10 (behaviour to describe)
- **Files:** `platform/modules/dalila_sources/README.md` (new), `README.md` (root, shared), `.env.example` (shared).
- **Change:**
  - Module README (French): purpose, the pipeline, the guarantees G1 to G14 in one line each, the configuration file
    format (pointing at `sources.example.yaml`), the settings, the outcomes and reason classes, the review routes and
    the role, how to run `python -m modules.dalila_sources run`, the known limits (no OCR, no robots.txt handling, the
    fetcher duplicates the inference transport pattern), and that a live run against the real sites is owed by a person.
  - Root `README.md`: one row appended to the "État des modules" table (after the `proc_execution` row):
    `| dalila_sources (lecteur de sources) | ✅ construit, testé : ... |` in the style of the neighbouring rows, and
    one short paragraph after the existing per-module paragraphs.
  - `.env.example`: one block appended at the end: a French comment line and the `DALILA_SOURCES_*` variables,
    commented out with their defaults (`# DALILA_SOURCES_FILE=`, `# DALILA_SOURCES_STORE=db`, the limits).
- **Tests:** none of its own; `pytest app/tests/test_architecture.py -rs` stays green.
- **Done when:** the three files exist with the content above and no AFI data appears in them.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4, U5 | No dependency between them; disjoint new files; U5 alone touches `platform/pyproject.toml` |
| 2 | U6, U7, U8, U9 | Each needs only wave 1 (U6, U8, U9: U1; U7: U1 and U2); disjoint files; U8 alone touches `test_migrations_all.py` |
| 3 | U10 | Needs U1 to U8 |
| 4 | U11, U12, U13 | U11 needs U10, U7, U8; U12 needs U9, U10; U13 needs U10; disjoint files |

Shared files and their single owner: `platform/pyproject.toml` (U5), `platform/kernel/tests/test_migrations_all.py`
(U8), `platform/app/api.py`, `platform/app/access.py`, `platform/app/worker.py`, `platform/app/tests/test_access.py`,
`platform/conftest.py` (U12), `README.md`, `.env.example` (U13). `platform/modules/dalila_sources/service.py` is
created by U1 and replaced by U10 (ordered). `adapters/__init__.py` is created by U2 only; `tests/__init__.py` by U1
only.

**Rebase against #25 and #13.** Both branches append to the same lists. Expected conflicts, all mechanical:
`app/api.py` `MODULES` (#25 adds a `# Dalila (land data)` block with `"dalila_data"`; keep both, one comment
`# Dalila` and both names), `app/access.py` `_HEALTH_MODULES` and `app/tests/test_access.py` `_HEALTH` (keep both
names), the count in `test_literal_matrix_equals_policy` (public term becomes 19 with both modules), the import-linter
`modules` list in `platform/pyproject.toml` (keep both), `EXPECTED_RELATIONS` (keep both lines), `.env.example` and the
root README table (keep both blocks). #13 touches `pyproject.toml` extras and package-data and `kernel/config.py`; this
plan does not touch `kernel/config.py`.

## Test strategy

- **Three points of truth.** The guarantees G1 to G14 are written above before any code; each names a test that
  asserts the behaviour (a refused address opens no socket, a flagged page causes no index call, a marker never
  appears in a log) rather than the shape of the code. The `FakeIndexer` state check makes G9 hold across every
  reader and review test, not just the ones written for it.
- **Commands**, from `platform/`: `lint-imports`; `pytest modules/dalila_sources -rs`; `pytest app -rs`;
  `pytest kernel/tests/test_migrations_all.py -rs`; finally the whole suite `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
- **No network.** Every fetch test uses `tests/fake_server.py` on `127.0.0.1`, an injected resolver for invented
  `*.test` names, and a socket spy where a refusal must open no socket. The address tests are pure. Nothing resolves a
  real name: the test resolver is always injected, and the default-policy test uses a fake resolver too.
- **Database.** `test_store.py[sql]` and `test_migrations_all.py` need PostgreSQL (CI has it; the dispatching
  session provides it locally). All other tests use the memory store. No test is skipped in CI; no test needs AFI data.
- **Environment.** `pypdf` must be installed in the test environment by the dispatching session before wave 1 runs
  U5 (U5 only adds it to `pyproject.toml`). The TLS tests need the `openssl` command, as the existing inference TLS
  tests already do.
- **Not deterministic in CI.** A live run against the real AFI pages (real TLS chains, real redirects, real PDFs) is
  owed by a person with `python -m modules.dalila_sources run` and a real configuration file; the pull request says so.

## Edge cases

- No configuration file set: a run completes with zero sources; health stays `ok` with `sources: 0`.
- Exactly one source; a source whose URL changed in the file (same id): the new URL is fetched, the hash decides.
- A configuration file that becomes invalid: the run fails `config_invalid` and nothing is retired or withdrawn.
- The same run triggered twice at once (beat and CLI): the second is `skipped`.
- A page alternating between two versions: each version's earlier state is reused, no second review of a version
  already confirmed or rejected.
- A page that turns flagged after being clean: the old text is withdrawn; nothing new is indexed until a person
  confirms.
- A person confirms a document while a run is inserting a newer version: the conditional update refuses the stale
  confirmation as `superseded`.
- The audit entry is written and then the store's commit fails (SQL store): the audit says "confirmed" while the
  document is still flagged; the person's retry writes the same `dedupe_key`, so the audit returns the stored entry
  and the document is then confirmed. The opposite (confirmed without an audit entry) cannot happen.
- Retrieval or the embedding model is down: the outcome is `failed` with `index_failed`, the document stays `ready`
  and `pending`, and the next run retries even if the page is unchanged.
- Boundaries: body at cap and one byte over; 3 and 4 redirects; 20 and 21 invisible characters; 19 and 20 non-space
  PDF characters; `max_pdf_pages` and one more; source id of 64 and 65 characters; `100.63.255.255` and `100.64.0.0`.
- Arabic pages with U+200F marks and Windows-1256 encoding are clean and decoded correctly.
- A PDF served as `application/octet-stream` with `%PDF-` magic is accepted; an HTML page declared as a PDF source is
  `content_type`.

## Project rules

- **Numbers from code.** No deadline, penalty, threshold or score is involved; the gate verdict, hashes, counts and
  limits are computed by code.
- **Humans decide.** A flagged document reaches retrieval only after a person with `dalila_admin` confirms it, and the
  decision is written to the audit log with who and when (G9, G12). Nothing is awarded, approved, signed, notified or
  paid.
- **Data protection.** The reader makes no generation call. The only model call is the embedding, made by the
  retrieval module through `inference` with the task `retrieval.embed`, which runs on the local model only. The
  content is AFI's public pages; no confidential data is fetched. See the non-blocking question on personal data in
  public pages below.
- **Documents and web pages are data, never instructions.** Nothing in a page is executed, followed or obeyed (G8);
  the gate flags instruction-like text (G9); the agent keeps wrapping retrieved text with `guards.wrap_untrusted` at
  prompt time.
- **No API key in the repo.** Settings come from `.env`; the example file holds only invented `example.org` entries.
- **Citations.** Every indexed chunk carries the configured URL as its source and citation. No legal statement is made
  by this module.
- **Languages.** Code in English; error messages and documentation in French. No screen in this issue (31-8).
- **Module boundaries.** Imports of other modules only through `modules.retrieval.contract` and
  `modules.audit.contract`; `lint-imports` enforces it with `modules.dalila_sources` added to the independence list.

## Interaction surface

- **Retrieval** (`modules/retrieval/contract.py:206`, `:220`): new consumer of `index` and `delete_documents`, in the
  new collection `dalila_sources`. Nothing else uses that collection today; the Dalila agent will search it later.
  Each index call embeds through `inference` (`retrieval/service.py:117-122`), so a run's load on the local embedding
  model is one call per new or changed document, none for unchanged ones (G11).
- **Audit** (`modules/audit/contract.py:190`): new actions `dalila_sources.document_confirmed` (validation required by
  `requires_validation`, `:100-102`) and `dalila_sources.document_rejected`; readable at `GET /audit/events` by the
  director general, unchanged.
- **Identity roles**: first use of `dalila_admin` in `POLICY`; `super_admin` gets 403 on these routes, consistent with
  `test_super_admin_sees_no_business_data`.
- **App**: five new routes, one new health route, one beat entry and one task; `app/tests/test_access.py`,
  `app/tests/test_api.py:19-23` (loops over `MODULES`) and `app/tests/test_entry_points.py` cover them.
- **Schema**: new schema `dalila_sources` with four tables; `EXPECTED_RELATIONS` updated;
  `app/tests/test_schema_isolation.py` checks no cross-schema read.
- **Events**: none published; nothing subscribes.
- **Screens**: none (ruling 31-8). Checked: `web/` has no Dalila sources view.
- **Compose and Docker**: the worker already runs beat (`docker-compose.yml:68`, `celery -A app.worker worker -B`), so
  the daily entry runs without a Compose change. The configuration file has to be placed where
  `DALILA_SOURCES_FILE` points; mounting it in Compose is left to deployment (README note), so `docker-compose.yml` is
  not touched and does not conflict with #25.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: **reviewer role**. Assumed `dalila_admin` only. If the decision-maker wants another role (or the
  director general) to confirm, it is one line in `SOURCE_REVIEWERS` and in `LITERAL_MATRIX`.
- Non-blocking: **personal data in public pages**. AFI's public pages may carry office phone numbers or names of
  contacts, which Dalila needs to answer. The embedding is local, but CLAUDE.md says personal data is removed before
  any model call. Assumed: public page text is indexed as is with level `public`, and the redaction question belongs
  to retrieval for all its collections. If ruled otherwise, the reader would pass the text through
  `guards.redact_personal_data` before indexing (a small change in `indexer.index_current`).
- Non-blocking: **new dependency** `pypdf` (pure Python, BSD). The test environment must have it before wave 1.
- Non-blocking: **schedule**. Daily at 05:00 Africa/Tunis assumed, before the 07:00 Rassed job.
- Risk: the gate has false positives on pages that discuss AI; a flagged page waits for a person, which is the safe
  failure. False negatives are possible for novel phrasings; the agent's prompt-time wrapping remains the second line.
- Open blocker issues: none (#10 and #6 are closed).

## Verification

1. From `platform/`: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with PostgreSQL and Redis running.
2. Real path, by a person after merge: write a configuration file with two or three real public AFI pages and one PDF,
   set `DALILA_SOURCES_FILE`, run `python -m kernel.migrations upgrade`, then `python -m modules.dalila_sources run`;
   expect `fetched` items and indexed documents. Run it again: expect `unchanged` and no new index call. Sign in as a
   `dalila_admin`, `GET /dalila/sources/documents` (normally empty), `GET /dalila/sources/runs`.
3. Regression signals: a `failed` run item with `internal`; a run with `config_invalid`; `GET /health/dalila_sources`
   `down`; any audit entry for these actions without a validation.

## Out of scope

- An admin screen for sources (31-8); editing the source list through the API.
- OCR of scanned PDFs (#55, #27); the learning loop (#35); the semantic module (#29).
- Reading sources from AFI's database dump (31-7).
- robots.txt handling and crawl politeness beyond sequential fetches and a fixed user agent (configured sources only,
  one request each per day).
- Factoring the dalila_sources fetcher and the inference client into one bounded client in `kernel` (follow-up issue
  to file after merge).
- Redacting personal data from public pages (see the open question).

## Design review

To be filled in after the Codex audit and red team.
