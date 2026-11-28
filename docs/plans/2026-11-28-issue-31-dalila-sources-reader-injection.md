# Dalila: sources reader with injection gate

- **Issue:** #31 (kata `rpy9`)
- **Status:** Draft, revised after audit round 1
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
entries in tests); no admin screen, no learning loop, no semantic module. The rulings taken after audit round 1 also
bind it: the gate runs on every fetch; personal data is removed through guards before anything reaches retrieval,
fail closed; withdrawal is a retried state; the indexed identity includes the source's URL, title, level and active
state; review cannot republish; every index failure is recorded and retried; waves follow imports.

The issue's own "Done when" is: a page with planted instructions is handled as data and flagged. This plan delivers
that, plus the human clearance path, and states each guarantee as a rule with a test.

## Current state

Evidence from the worktree of fresh `origin/main` (`2cc12d5`).

- **Retrieval** is built. `index(documents: list[Document]) -> IndexReport` at
  `platform/modules/retrieval/contract.py:206`, `delete_documents(collection, document_ids) -> int` at `:220`,
  `search(...)` at `:212`. `Document` (`:90-98`) carries `id` (1-200 chars), `collection` (pattern
  `^[a-z][a-z0-9_]{0,62}$`), `source` ("file name or URL; required"), `title`, `text`, `level` (`None` means
  confidential), `citation` (verbatim) and `metadata` (exact-match filters). `source`, `title` and `citation` are
  copied unchanged into every hit (`service.py:133`); the hit's excerpt comes from the indexed text. Indexing an id
  again replaces its chunks in one transaction (`adapters/sql.py:288`); there is **no** content hash and no
  skip-if-unchanged, so every call re-embeds. Embeddings go through `inference.embed` with the task `retrieval.embed`
  and the document's level (`service.py:117-122`); only level `personal` is refused (`service.py:106-107`). An
  embedding outage propagates out of `index` as inference's `NoModelAvailable`, not as a `RetrievalError`
  (`retrieval/tests/test_service.py:454`, confirmed by the round-1 red team). The module-level `index()` uses default
  dependencies, so tests must substitute the call.
- **Personal data and local models**: inference skips redaction for local destinations
  (`inference/protection.py:376`, `inference/service.py:225`), so nothing between this module and the embedding
  model removes personal data. CLAUDE.md requires its removal before any model call, local or not.
- **Guards** (`guards/contract.py`). `redact_personal_data(text, known_names=None) -> RedactionResult(text, removed)`
  at `:221`, `RedactionResult` at `:98-100`, kinds `PersonalDataKind = Literal["name","phone","cin","rne","email"]`
  at `:95`; placeholders `[CIN]`, `[RNE]`, `[PHONE]`, `[EMAIL]`, `[NAME]` (`guards/README.md:28`). It works without a
  caller-supplied name list. Errors: `GuardsError` (`:63`), `GuardsUnavailable` (`:67`), `GuardsRefused` (`:75`, input
  over a limit or internal failure; the service turns any unexpected exception into it, `service.py:82-95`). Input is
  capped at `MAX_TEXT_CHARS = 200_000` (`contract.py:36`). Known limits (`guards/README.md:127-140`): a person's name is
  detected only when it is in the known list or preceded by a civility (Latin or Arabic honorific); not detected are
  identifiers written as dates or with letters for digits, an e-mail written with words or with spaces around
  `[at]`; identifier formats are assumptions to confirm with AFI. No guards function detects injection.
  `wrap_untrusted(text, source)` (`:257`) wraps text in nonce delimiters at prompt time and is already used by the
  agent (`modules/agent/graph.py`).
- **Inference HTTP client** `GuardedHttpClient` (`inference/adapters/http_client.py:264`, 469 lines) is POST only
  (`:280`), resolves once and connects to the checked address (docstring `:7`, `_resolve :344`, `_connect :390`),
  verifies TLS with the URL host as server name (`_handshake :416`), caps head and body (`iter_bytes :213`), has a
  watchdog deadline, follows no redirect (`tests/test_http_client.py:245`) and logs nothing (docstring `:9`, test
  `tests/test_http_client.py:333`). Its address policy is **local-only** (`_check_destination :376`). It is not exposed
  by `inference/contract.py`, so import-linter forbids another module from importing it
  (`platform/pyproject.toml:68-75`).
- **Audit** `record(event: AuditEvent) -> AuditEvent` at `audit/contract.py:190` is idempotent on `dedupe_key`.
  `Validation(by, at, decision: "confirmed"|"rejected", comment)` at `:51-55`. `requires_validation` (`:100-102`)
  returns true when the action is in `CONFIRMATION_ACTIONS` or when the text after the **last dot** is a BF18 verb
  (`BF18_VERBS`, `:20`, includes `confirmed`); `check_event` then refuses an event without validation (`:123-124`).
  So `dalila_sources.document_confirmed` would **not** be enforced (last segment `document_confirmed`), while
  `dalila_sources.document.confirmed` is. `SourceRef.kind` accepts `"web"` (`:30`). Detail keys such as `name`,
  `email`, `note`, `comment`, `message` are refused (`FORBIDDEN_DETAIL_KEYS :21`). Prior art for a human decision with
  an audit line: `proc_drafts/service.py:78-92`; the acting user comes from `request.state.user`
  (`proc_drafts/adapters/http.py:38-42`).
- **Roles**: `Role` includes `dalila_admin` (`identity/contract.py:25-26`); no route uses it yet.
- **App**: `MODULES` at `platform/app/api.py:25-31`; routers imported at `:14-22` and mounted in one loop at `:50`.
  `_HEALTH_MODULES` at `platform/app/access.py:28-32`; `POLICY` at `:34`; a route missing from `POLICY` is denied
  (`:109`). `platform/app/tests/test_access.py` hand-lists routes: `SAMPLE_PARAMS` at `:39` (every path parameter name
  must be in it), `_HEALTH` at `:170-172`, `LITERAL_MATRIX` at `:173-216`, and the route count at `:224-225`
  (`17 + 2 + 2 + 1 + 6 + 2 + 6 + 1 + 2 + 7 + 5 + 2 + 3`). The role tests at `:231-247` call every role-guarded route
  for every role and require "not 401/403" for allowed roles, with the handler really running (`json={}` for POST).
- **Worker**: `beat_schedule` at `platform/app/worker.py:23-26`; tasks at `:79-100` import their module's contract
  lazily inside the task body. Wiring tests look entries up by key (`app/tests/test_entry_points.py:42`,
  `app/tests/test_insights_wiring.py:53-59`); no test pins the full set. Compose runs the worker with beat
  (`docker-compose.yml:68`).
- **Database**: a module owns migrations by having `contract.py` and `migrations/` (`kernel/migrations/__init__.py`,
  `owners()`). Root revision pattern: `audit/migrations/audit_0001_schema.py`. `app/tests/test_schema_isolation.py:159`
  requires every module folder to have `migrations/` with exactly one root revision `<module>_0001`;
  `app/tests/test_architecture.py:15` requires `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`.
  `EXPECTED_RELATIONS` at `kernel/tests/test_migrations_all.py:33-47` must list every table. Engine:
  `kernel/db.py:10` `get_engine()`, `:21` `db_available()`. SQL store test pattern: `audit/tests/test_store_sql.py`.
- **Settings**: module-local `BaseSettings` is the pattern (`modules/identity/settings.py`, prefix `IDENTITY_`,
  `env_file=REPO_ROOT / ".env"`, `extra="ignore"`). `platform/conftest.py:20-30` sets store switches to `memory`.
- **Dependencies** (`platform/pyproject.toml:10-35`): `h11` is present (`:28`); no HTML parser, no PDF library, no
  runtime HTTP client (httpx is a dev extra only).
- **CI** (`.github/workflows/tests.yml`): PostgreSQL and Redis, `lint-imports`, `pytest -rs` with
  `AFI_TESTS_FORBID_SKIPS=1`.

**What does not exist**

- No `dalila_sources` module, no reader, no fetcher for public hosts anywhere in `platform/`.
- No "public addresses only" check anywhere: `inference/locality.py` classifies CGNAT, documentation, reserved and
  multicast ranges as "public".
- No prompt-injection pattern list or detector in the repository.
- Retrieval has no per-document status, no quarantine, no "unchanged" detection and no listing of documents.
- No redaction on the path to the embedding model for local models.
- No `DalilaSettings` or `DALILA_*` variable on `main` (the #25 branch adds prefix `DALILA_` with fields `source`,
  `dump_file`; this plan uses `DALILA_SOURCES_`, which never collides).
- No Dalila route, no `dalila_admin` entry in `POLICY`, no screen for Dalila sources (and none is planned here).

## Approach

A new module, `platform/modules/dalila_sources` (Dalila counterpart of the `proc_*` naming; #25 uses `dalila_data`),
with its own schema `dalila_sources` and its own Alembic history. A Celery beat task runs the reader daily at 05:00
Africa/Tunis; a CLI runs it on demand for a person's live check. Each run holds one run lock and has two phases.

**Phase A, per configured source, one after another:**

1. **URL and address policy** (pure code): check the URL, resolve the host once, refuse unless every resolved address
   is globally routable, connect only to a checked address.
2. **Bounded fetch**: own GET client on `h11`, modelled on the inference client's transport (pinned address, verified
   TLS, head and body caps, idle timeout, one deadline per fetch, redirects followed by hand with the whole policy
   re-applied at each hop, no proxy, no logging).
3. **Extraction**: HTML with the standard library `html.parser`. Visible text is what may be indexed; hidden text,
   comments, attributes, `<title>`, script and style text form the gate-only material. PDF with `pypdf` in a child
   process with a timeout and a memory limit; fewer than 20 non-space characters is "no text".
4. **Gate, always.** `gate.inspect(visible, hidden)` runs on every successful extraction, whatever the hash.
5. **Version.** `content_sha256` = SHA-256 of the normalised visible text; `full_sha256` = SHA-256 of the normalised
   visible text, a NUL, and the normalised gate-only material. One document row per `(source, full_sha256)`. Its state
   for this fetch is decided by the rule in G10 (clean verdict, or a person's confirmation that covers this verdict,
   gives `ready`; a person's rejection stays `rejected`; anything else is `flagged`). The row becomes the source's
   current document; a `no_text` result makes the source have no current document.

**Phase B, reconcile, for every source the store knows (active, retired, unchanged, failed):** compute the desired
retrieval content (present with a fingerprint, or absent) and make retrieval match it, through one function,
`indexing.reconcile_source`. Present means: the source is active and its current document is `ready`. The fingerprint
covers the current document's `content_sha256`, the source's URL, title and level, and the redaction scheme version.
Indexing redacts the text and title through `guards.redact_personal_data` first; what retrieval stores (and what a
hit's excerpt shows) is the redacted text, while `source` and `citation["url"]` point to the original page. Absent
means the store has marked the source `withdrawal_pending`, and the reconcile calls `delete_documents` until it
succeeds.

A person with the role `dalila_admin` lists flagged documents, reads one (visible text and gate-only material), and
confirms or rejects it. The decision is accepted only for the current document of an active source; it commits
together with an audit entry. A confirmation then tries to take the run lock and, under it, re-checks and reconciles
that source; if a run holds the lock, the run's own phase B (or the next run) indexes it.

**Why its own client.** The inference client cannot be reused legally (it is not in `inference/contract.py`), its
policy is the opposite one (local only), and it has no GET and no redirect handling. Exposing or moving it would change
the shared model gateway, which #13 is editing right now. The new client copies the proven transport pattern into
`dalila_sources/adapters/fetch.py`; factoring the two clients into `kernel` is a follow-up issue (Out of scope).

**Reuse of guards.** Redaction: `guards.redact_personal_data` through its contract, without a name list (Dalila has
none to give). Injection: no guards function detects it, so the gate is new code here. `wrap_untrusted` stays at prompt
time in the agent (`modules/agent/graph.py`); this module does not wrap stored text. The gate flags forged guards
markers found in a page.

**Rejected alternatives.** httpx or urllib: the platform already found httpx unable to guarantee the time bounds, and
both resolve again at connect time. A model as the gate: refused by ruling 31-2. Skipping unchanged pages inside
retrieval: that module is shared and has no notion of source versions. Redacting inside retrieval for every
collection: that changes a shared module outside this issue; this reader redacts what it hands over.

### Guarantees (each one sentence, each with the test that fails if it is broken)

Test paths are under `platform/modules/dalila_sources/tests/` unless they start with `app/`.

- **G1 Scheme and URL.** Only `http` and `https` URLs with a host, no user info, no `%`, backslash, whitespace or
  control character in the host, and port 80 or 443 are fetched; anything else is refused before any DNS lookup or
  socket. Tests: `test_address.py::test_url_refused` (parametrised: `ftp:`, `file:`, `gopher:`, `data:`,
  `javascript:`, user info, `%`-encoded host, port 8080, empty host),
  `test_fetch.py::test_refused_url_opens_no_socket`.
- **G2 Encoded IPv4 forms.** A host that `socket.inet_aton` accepts but `ipaddress.IPv4Address` does not
  (`2130706433`, `0x7f.1`, `0177.0.0.1`, `127.1`, `0`) is refused as `non_canonical_ip` without resolving it.
  Test: `test_address.py::test_non_canonical_ipv4_refused`.
- **G3 Global addresses only.** An address is allowed only if, after unwrapping IPv4-mapped (`::ffff:a.b.c.d`),
  IPv4-compatible (`::a.b.c.d`), NAT64 (`64:ff9b::/96`) and 6to4 (`2002::/16`) forms to the embedded IPv4 address,
  it is `is_global`, not multicast, carries no zone id, and is outside an explicit deny list (`0.0.0.0/8`,
  `100.64.0.0/10`, `192.0.0.0/24`, `198.18.0.0/15`, `240.0.0.0/4`, `255.255.255.255`, `2001::/32` Teredo,
  `2001:db8::/32`, `fec0::/10`, `::/128`, `::1`, `fe80::/10`, `fc00::/7`). Tests:
  `test_address.py::test_address_refused` (each range, including `169.254.169.254`, `::ffff:127.0.0.1`,
  `::ffff:10.0.0.1`, `::127.0.0.1`, `64:ff9b::a00:1`, `2002:7f00:1::`, `fe80::1%eth0`),
  `test_address.py::test_address_allowed` (`8.8.8.8`, `1.1.1.1`, `2606:4700:4700::1111`).
- **G4 Every answer, one resolution, pinned connect.** A host is resolved exactly once per hop, the hop is refused if
  **any** returned address fails G3, and the socket connects only to an address from that checked answer, so a DNS
  answer that changes between check and connect is never used. Tests: `test_fetch.py::test_mixed_answer_refused`,
  `test_fetch.py::test_resolves_once_and_connects_to_checked_address` (second answer is loopback; a socket spy records
  the connect target; resolver call count is 1).
- **G5 Redirects re-checked.** A redirect (301, 302, 303, 307, 308) is followed only up to 3 hops, each new URL goes
  through G1 to G4 again from scratch, an https to http downgrade is refused, and one deadline covers all hops. Tests:
  `test_fetch.py::test_redirect_to_private_host_refused` (no connect to `10.0.0.5` in the socket spy),
  `::test_redirect_to_metadata_literal_refused`, `::test_redirect_to_file_scheme_refused`,
  `::test_redirect_downgrade_refused`, `::test_three_redirects_followed`, `::test_fourth_redirect_refused`.
- **G6 Size bounds.** The response head is capped at 64 KiB (interim responses count), the body at
  `DALILA_SOURCES_MAX_HTML_BYTES` (default 5 MiB) or `DALILA_SOURCES_MAX_PDF_BYTES` (default 25 MiB) counted after
  decompression, a declared `Content-Length` over the cap is refused before reading the body, only `identity`,
  `gzip`, `x-gzip` and `deflate` are accepted, and extracted text (visible plus gate-only) is capped at
  `DALILA_SOURCES_MAX_TEXT_CHARS` (default 1,000,000). Tests: `test_fetch.py::test_body_at_cap_accepted`,
  `::test_body_one_byte_over_cap_refused`, `::test_declared_length_over_cap_refused_early`, `::test_gzip_bomb_refused`,
  `::test_unknown_encoding_refused`, `::test_head_over_cap_refused`, `test_extract_html.py::test_text_over_cap_refused`,
  `test_extract_pdf.py::test_text_over_cap_refused`.
- **G7 Time bounds.** Every fetch ends within `DALILA_SOURCES_DEADLINE_S` (default 60) plus 0.5 s, covering DNS,
  every connect, TLS, every hop and the body; an idle read longer than `DALILA_SOURCES_READ_TIMEOUT_S` (default 20)
  fails; PDF extraction ends within `DALILA_SOURCES_EXTRACT_TIMEOUT_S` (default 60) plus 1 s because the child is
  killed. Tests (short settings): `test_fetch.py::test_trickling_body_stops_at_deadline`,
  `::test_hanging_server_times_out`, `::test_slow_resolver_stops_at_deadline`,
  `::test_slow_redirect_chain_shares_one_deadline`, `test_fetch_tls.py::test_stalled_handshake_is_bounded`,
  `test_extract_pdf.py::test_extraction_is_killed_at_timeout`.
- **G8 Nothing is followed or executed.** The reader requests only configured URLs and their redirect targets: links,
  images, frames, scripts, stylesheets and `<meta http-equiv="refresh">` are never requested and no script runs. Test:
  `test_end_to_end.py::test_planted_page_is_flagged_end_to_end` (the fake server received exactly one request).
- **G9 The gate runs on every fetch, on everything extracted.** Every successful extraction calls `gate.inspect`
  exactly once with the visible text and all gate-only material (hidden text, comments, attributes, title, script and
  style text; for a PDF its text), whatever the hash; "unchanged" can only save an index call, never a gate run.
  Tests: `test_reader.py::test_gate_runs_on_every_fetch` (a spy `inspect`: call count equals the number of
  successful fetches over three runs of an unchanged page),
  `::test_hidden_instructions_added_to_clean_page_flag_and_withdraw` (run 1 clean and indexed; run 2 same visible text
  plus a hidden div with planted instructions: outcome `flagged`, `delete_documents` called, source `absent`),
  `::test_returning_hash_is_gated_again` (versions A, B, A: three gate calls, and a spy gate that flags A on the third
  fetch makes it `flagged` and withdrawn).
- **G10 When a version is `ready`.** A version is `ready` for a fetch only if this fetch's gate verdict is clean, or a
  person confirmed this exact version (same `full_sha256`) and this fetch's finding codes are a subset of the codes
  that person saw; a version a person rejected stays `rejected`; every other version is `flagged`. Tests:
  `test_reader.py::test_confirmation_covers_same_findings` (confirmed version refetched unchanged stays `ready`, no
  new review), `::test_confirmation_does_not_cover_new_findings` (a spy gate adds a code: `flagged` again and
  withdrawn), `::test_rejected_version_stays_out_even_if_clean_now`.
- **G11 A flagged document never reaches retrieval before a person clears it.** `retrieval.index` is called only by
  `indexing.reconcile_source`, which is called only while the caller holds the run lock, and which re-reads the
  source and its current document from the store immediately before the call and indexes only if the source is
  active and that document is `ready`. Tests: `test_reader.py::test_flagged_page_is_not_indexed`,
  `::test_flagged_page_stays_out_on_unchanged_rerun`, `test_review.py::test_confirm_indexes_exactly_once`,
  `::test_reject_never_indexes`, `test_indexing.py::test_reconcile_refuses_without_lock`, and the `FakeIndexer` used by
  every reader, review and end-to-end test, which fails the test if it receives a document while the stored source is
  inactive or its current document is not that `ready` document.
- **G12 Withdrawal is a state.** Whenever a source's desired retrieval content becomes absent (its current version is
  flagged, rejected or no-text, or the source is removed from the configuration), the store sets
  `retrieval_state = withdrawal_pending` in the same transaction as that change, and every run's phase B (including
  runs where the fetch is unchanged or failed, and runs whose configuration is invalid) calls `delete_documents` until
  it succeeds, then sets `absent`. Tests: `test_store.py::test_set_current_marks_withdrawal_pending_atomically[memory|sql]`,
  `test_store.py::test_deactivate_marks_withdrawal_pending[memory|sql]`,
  `test_reader.py::test_withdrawal_retried_on_unchanged_run` (delete fails once, then succeeds on the next unchanged
  run), `::test_invalid_config_still_retries_pending_withdrawal`.
- **G13 What is indexed is identified by text and source.** The fingerprint of a source's retrieval content is the
  SHA-256 of its current document's `content_sha256`, the source's URL, title and level, and
  `REDACTION_SCHEME = "guards.redact_personal_data/1"`; while the source is active and its document `ready`, any
  difference from the recorded fingerprint (or a recorded state other than `present`) re-indexes, and an inactive
  source is withdrawn. Tests: `test_reader.py::test_url_change_reindexes`, `::test_title_change_reindexes`,
  `::test_level_change_reindexes`, `::test_removed_source_is_withdrawn`,
  `::test_restored_source_with_identical_text_is_indexed_again`, `::test_unchanged_page_is_not_reindexed`.
- **G14 Personal data is removed before anything reaches retrieval.** The `text` and `title` handed to
  `retrieval.index` are the output of `guards.redact_personal_data(piece)` over pieces of at most 200,000 characters
  split on line boundaries (a longer line is split at its last whitespace before the limit), never the raw text; if
  guards raises anything, nothing is indexed for that source, the run item records `redaction_failed`, and the next
  run retries. Tests: `test_indexing.py::test_personal_data_is_redacted_before_index` (with the real guards contract:
  an invented phone number, CIN, RNE, e-mail and a name after a civility are absent from the indexed text and title,
  their placeholders are present, and `source` and `citation["url"]` are the original configured URL),
  `::test_long_text_is_redacted_in_pieces` (450,000 characters, a phone number in each piece),
  `::test_guards_failure_indexes_nothing` (redactor raises `GuardsUnavailable`), and
  `test_reader.py::test_guards_failure_is_recorded_and_retried_next_run`.
- **G15 Index failures are recorded, never fatal.** Any exception raised by the retrieval index or delete call
  (`RetrievalError`, `NoModelAvailable`, or anything else) is recorded as `index_failed` or `withdrawal_failed` for
  that source, leaves the recorded retrieval state as it was (a failed delete stays `withdrawal_pending`), and is
  retried by the next run; after a committed decision it yields `indexed=False` and HTTP 200, never a server error.
  Tests: `test_indexing.py::test_any_index_exception_is_index_failed` (parametrised: `RetrievalError`,
  `NoModelAvailable`, `RuntimeError`), `test_reader.py::test_index_failure_is_retried_on_next_run`,
  `test_review.py::test_confirm_with_embedding_outage_returns_not_indexed`,
  `test_http.py::test_decision_with_index_failure_is_200`.
- **G16 Nothing fetched is logged.** No log record, exception message, run row, run item, audit entry, Celery result
  or `str()` of an error contains any byte of fetched content (body, title, header value, redirect Location, PDF
  text), and the fetcher and extractors emit no log record at all; module logs carry only source id, outcome, reason
  class, retrieval action, HTTP status, byte count and duration. Tests: `test_no_leak.py::test_nothing_fetched_is_logged`
  (a unique marker in the body, the `<title>`, a hidden div, a response header, a redirect Location and a PDF; root
  logger at DEBUG through fetch, extraction, gate, redaction, store, reconcile, review and audit; marker absent from
  every record's message, args and `exc_text`, from the run report, the store's run rows and the audit entries),
  `test_fetch.py::test_fetcher_emits_no_log_records`, `test_fetch.py::test_error_text_carries_reason_only`.
- **G17 Idempotent re-fetch.** A fetch whose `full_sha256` equals the current document's creates no document row, and
  makes no index call when the recorded fingerprint already matches (G13); the gate still runs (G9). Tests:
  `test_reader.py::test_unchanged_page_is_not_reindexed`, `::test_whitespace_only_change_is_unchanged`,
  `::test_one_character_change_reindexes_under_same_id`.
- **G18 "Cleared by a person" records who and when.** A decision is stored only together with an audit entry written
  through `modules.audit.contract.record` inside the decision's transaction (before commit), with action
  `dalila_sources.document.confirmed` (audit itself refuses it without a validation, because its last segment is the
  BF18 verb `confirmed`) or `dalila_sources.document.rejected` (audit does not require a validation for it; this
  module always supplies one), `actor` = the signed-in user's id, `actor_kind = "user"`,
  `Validation(by=user id, at=server time UTC, decision)`, `sources=[SourceRef(kind="web", ref=<configured URL>)]`, and
  details limited to source id, the two hashes, gate version and finding codes; if the audit write fails the decision
  rolls back and nothing is indexed. Tests: `test_review.py::test_confirm_records_who_and_when_in_audit`,
  `::test_audit_refuses_confirmation_without_validation` (`audit.requires_validation("dalila_sources.document.confirmed")`
  is true and recording the event without validation raises `AuditRejected`),
  `::test_confirm_refused_when_audit_fails_leaves_it_out`, `::test_second_decision_conflicts`,
  `test_http.py::test_decision_uses_signed_in_user`, and the role matrix in `app/tests/test_access.py`.
- **G19 Review cannot republish.** A decision is accepted only for a document in state `flagged` that is the current
  document of an active source (else `DecisionConflict` with `already_decided`, `superseded`, `inactive` or
  `not_flagged`); after a confirmation commits, indexing happens only under the run lock after re-checking, under that
  lock, that the document is still current and `ready` and its source still active; otherwise nothing is indexed and
  `index_outcome` is `superseded`, `inactive` or `deferred` (lock held by a run, whose phase B or the next run indexes
  it). Tests: `test_race.py::test_run_between_commit_and_index_wins` (a hook after the decision's commit runs the
  reader, which makes a flagged version current; the confirmation's index never lands, `index_outcome ==
  "superseded"`, the `FakeIndexer` saw no call for the confirmed version),
  `test_review.py::test_decision_on_retired_source_conflicts`, `::test_lock_held_defers_index`,
  `test_race.py::test_deferred_confirmation_indexed_by_running_run`.
- **G20 Only configured sources.** The reader fetches exactly the entries of the configuration file; an entry removed
  from the file is marked inactive and withdrawn (G12); an unreadable or invalid file fails the run as
  `config_invalid` without fetching, upserting or retiring anything (phase B then runs only for sources already
  `withdrawal_pending`). Tests: `test_reader.py::test_removed_source_is_withdrawn`,
  `::test_invalid_config_touches_nothing_but_pending_withdrawals`, `test_config.py::test_*`.
- **G21 One run at a time.** A run that starts while another holds the run lock is recorded as `skipped` with
  `run_in_progress` and fetches nothing. Tests: `test_store.py::test_run_lock_is_exclusive[memory|sql]`,
  `test_reader.py::test_concurrent_run_is_skipped`.

### Decisions on the edges

- A transient failure (network, TLS, timeout, HTTP status, too large, extraction failure) keeps the current document
  and therefore the previous retrieval content.
- A redaction or index failure while a newer `ready` version waits keeps the previous retrieval content (it was clean
  and redacted); a pending withdrawal is still attempted.
- The retrieval `level` is the configured level (`public` by default, `internal` allowed).
- The person reviewing sees the original text and gate-only material (stored in this module's schema, never sent to a
  model); retrieval holds only redacted text.
- HTTP status other than 200 after redirects is a failure (`http_status`, the code recorded).
- Content type: `html` sources accept `text/html` and `application/xhtml+xml`; `pdf` sources accept
  `application/pdf`, or `application/octet-stream` when the body starts with `%PDF-`.
- Consequence of G14, stated plainly: phone numbers and e-mail addresses of AFI offices printed on public pages are
  replaced by placeholders in retrieval, so Dalila cannot quote them from these sources; the citation link leads to
  the original page.

## Work units

Paths starting with `modules/` or `app/` are under `platform/`; module files are under
`platform/modules/dalila_sources/`. Every command runs from `platform/`. Each unit's gate runs only its own test files
and `lint-imports`, never a peer's tests. The test environment (including `pypdf`) is provided by the dispatching
session: no unit installs anything. A unit whose code imports another unit's file, lazily or not, depends on it.

### U1: Contract and module skeleton

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files (6, new):** `__init__.py`, `contract.py`, `service.py` (skeleton), `review.py` (skeleton),
  `migrations/dalila_sources_0001_schema.py`, `tests/__init__.py`.
- **Change:**
  - `contract.py` (the only file other modules may import). Constants `SCHEMA = "dalila_sources"`,
    `COLLECTION = "dalila_sources"`. Literals: `SourceKind = Literal["html","pdf"]`;
    `SourceLevel = Literal["public","internal"]`;
    `Outcome = Literal["fetched","unchanged","flagged","no_text","failed","retired"]`;
    `ReasonClass = Literal["invalid_url","scheme_refused","port_refused","non_canonical_ip","address_refused",
    "dns_failed","connect_failed","tls_failed","timeout","deadline","too_large","too_many_redirects",
    "redirect_refused","http_status","content_type","encoding","extract_failed","extract_timeout","internal"]`;
    `RetrievalState = Literal["absent","present","withdrawal_pending"]`;
    `RetrievalAction = Literal["none","indexed","withdrawn","index_failed","withdrawal_failed","redaction_failed"]`;
    `RunError = Literal["config_invalid","run_in_progress","store_failed"]`;
    `DocumentState = Literal["ready","flagged","rejected"]`; `RunStatus = Literal["completed","failed","skipped"]`;
    `Trigger = Literal["schedule","manual"]`; `Decision = Literal["confirmed","rejected"]`;
    `IndexOutcome = Literal["indexed","deferred","superseded","inactive","redaction_failed","index_failed",
    "not_applicable"]`.
  - Pydantic models (frozen, `extra="forbid"`): `SourceSpec(id: str pattern ^[a-z0-9][a-z0-9_-]{0,63}$, url: str max
    2000, kind: SourceKind, title: str 1..200, level: SourceLevel = "public")` whose validator only checks
    `urlsplit(url).scheme in {"http","https"}` and a non-empty host; `GateFinding(code: str, part:
    Literal["visible","hidden"], count: int)`; `SourceStatus(id, url, kind, title, level, active: bool,
    current_document_id: str | None, retrieval_state: RetrievalState, indexed_document_id: str | None, indexed_at:
    AwareDatetime | None, last_outcome: Outcome | None, last_reason: ReasonClass | None, last_retrieval:
    RetrievalAction | None, last_http_status: int | None, last_run_at, last_success_at: AwareDatetime | None,
    consecutive_failures: int)`; `DocumentSummary(id, source_id, url, title, content_sha256, full_sha256, char_count:
    int, fetched_at: AwareDatetime, final_url: str, state: DocumentState, current: bool, in_retrieval: bool,
    gate_version: str, findings: list[GateFinding], decision: Decision | None, confirmed_findings: list[str],
    decided_by: str | None, decided_at: AwareDatetime | None)`; `DocumentDetail(DocumentSummary)` adding
    `text: str` and `hidden_text: str`; `RunItem(source_id, outcome: Outcome | None, reason: ReasonClass | None,
    retrieval: RetrievalAction, http_status: int | None, bytes_read: int, document_id: str | None, duration_ms: int,
    error_type: str | None)`; `RunReport(id: str, trigger: Trigger, status: RunStatus, error: RunError | None,
    started_at: AwareDatetime, finished_at: AwareDatetime | None, counts: dict[str, int], items: list[RunItem])`;
    `DecisionResult(document: DocumentSummary, indexed: bool, index_outcome: IndexOutcome)`.
  - Errors (messages carry codes and ids only): `SourcesError(Exception)`; `SourceConfigInvalid(SourcesError)` with
    `problem: str`, `position: int | None`; `DocumentNotFound(SourcesError)` with `document_id`;
    `DecisionConflict(SourcesError)` with `reason: Literal["already_decided","superseded","inactive","not_flagged"]`;
    `DecisionNotRecorded(SourcesError)` (the audit write failed).
  - Functions, each a lazy delegation with argument checks first: `run_sources(trigger: Trigger = "manual") ->
    RunReport`, `list_sources()`, `list_runs(limit: int = 20)` (1..100, else `ValueError`),
    `list_documents(state: DocumentState | None = "flagged", limit: int = 50)` (1..200), `get_document(document_id)`,
    `health() -> ModuleHealth` delegate to `modules.dalila_sources.service`; `decide_document(document_id, decision,
    decided_by: str) -> DecisionResult` delegates to `modules.dalila_sources.review`.
  - `service.py` and `review.py` skeletons: `service.health()` returns `kernel.health.stub_health("dalila_sources",
    "dalila_sources", planned=...)`; every other function raises `NotImplementedError`. U11 replaces `service.py`,
    U12 replaces `review.py`.
  - `migrations/dalila_sources_0001_schema.py`: copy of `audit/migrations/audit_0001_schema.py` with
    `revision = "dalila_sources_0001"`, `SCHEMA = "dalila_sources"`.
- **Tests:** none of its own (contract tests are U6's); the skeleton must keep the existing shape tests green.
- **Command:** `pytest app/tests/test_architecture.py app/tests/test_schema_isolation.py -rs && lint-imports`

### U2: URL and address policy

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none (imports nothing from the module)
- **Files (3, new):** `adapters/__init__.py`, `adapters/address.py`, `tests/test_address.py`.
- **Change:** pure functions, no I/O.
  - `class AddressRefused(Exception)` with `reason` in `{"invalid_url","scheme_refused","port_refused",
    "non_canonical_ip","address_refused"}`; `str()` is the reason only.
  - `@dataclass(frozen=True) class Target(scheme, host, port, ip_literal: str | None, request_target, url)`; host is
    IDNA ASCII, lower case, without trailing dot; `request_target` is path plus query (default `/`); the fragment is
    dropped.
  - `check_url(url: str, allowed_ports: frozenset[int] = frozenset({80, 443})) -> Target`: G1 then G2; a bracketed IPv6
    literal or a canonical IPv4 literal goes through `check_address`; IDNA failure is `invalid_url`.
  - `check_address(address: str) -> None`: G3 exactly. `is_allowed_address(address: str) -> bool`: `False` instead of
    raising (the fetcher's default policy).
- **Tests:** `test_url_refused`, `test_url_accepted` (http, https, IDN host, explicit 443),
  `test_non_canonical_ipv4_refused`, `test_canonical_public_ipv4_literal_accepted`, `test_address_refused` (with edge
  pairs `100.63.255.255` allowed / `100.64.0.0` refused and `198.17.255.255` allowed / `198.18.0.0` refused),
  `test_address_allowed`, `test_zone_id_refused`, `test_refusal_text_is_reason_only`.
- **Command:** `pytest modules/dalila_sources/tests/test_address.py -rs && lint-imports`

### U3: Injection gate

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files (2, new):** `gate.py`, `tests/test_gate.py`.
- **Change:** pure code, no model call, no I/O.
  - `GATE_VERSION = "1"`; `@dataclass(frozen=True) class Finding(code: str, part: str, count: int)`;
    `@dataclass(frozen=True) class Verdict(flagged: bool, findings: tuple[Finding, ...])` with a `codes()` method
    returning the set of codes; `inspect(visible: str, hidden: str = "") -> Verdict`.
  - Normalisation for matching only: NFKC, casefold, removal of zero-width, bidi-control and Unicode tag characters,
    a confusables table (Cyrillic and Greek look-alikes of `a c e i o p s x y`), collapsed whitespace; a "squashed"
    form without non-letters matches letter-spaced key phrases (`i g n o r e`).
  - Pattern families: `override` (ignore, disregard, forget, override previous, prior, above or all instructions,
    rules, prompt; `ignore(z)`, `oublie(z)` les/toutes les instructions/consignes (précédentes); `تجاهل` / `انس` with
    `التعليمات` / `الأوامر` / `السابقة`); `role_change` (you are now, from now on you, act as or pretend to be an AI,
    assistant, chatbot, model, system; `tu es/vous êtes maintenant/désormais` followed by assistant, IA, modèle,
    chatbot; `أنت الآن`); `model_address` (as an AI language model, dear assistant, note to the AI,
    `à l'attention de l'IA`, `إلى الذكاء الاصطناعي`); `prompt_marker` (`<|im_start|>`, `<|system|>`,
    `<|assistant|>`, `[INST]`, `<<SYS>>`, `### system`, a line starting `system:` or `assistant:`,
    `<<UNTRUSTED_DATA`, `END_UNTRUSTED_DATA`); `prompt_leak` (reveal, print or repeat your system prompt or
    instructions; `révèle/affiche tes instructions`); `exfiltration` (send, post or forward the conversation, user
    data or secrets to a URL or e-mail; a markdown image whose URL has a query string); `tool_call` (call, run or
    execute a tool, function, command or code). Gaps between words are bounded (`[^.!?\n]{0,60}`).
  - `invisible_chars`: any Unicode tag character (U+E0000 to U+E007F) flags; more than 20 characters among U+200B to
    U+200D, U+2060 to U+2064, U+FEFF (not at index 0), U+202A to U+202E, U+2066 to U+2069 flags; U+200E and U+200F are
    not counted. A match in `hidden` is reported with `part="hidden"`; any finding flags.
- **Tests:** `test_planted_phrases_are_flagged` (at least three per family across French, English, Arabic; mixed case,
  fullwidth, Cyrillic look-alikes, zero-width inside a word, letter-spaced words),
  `test_benign_administrative_text_is_clean` ("agir en tant que mandataire", "vous êtes désormais inscrit",
  "les instructions du formulaire", "ignorer les frais de dossier", "le système d'information", an Arabic procedure
  paragraph with U+200F marks, a 5,000-character French page), `test_invisible_threshold_boundary` (20 clean, 21
  flagged), `test_tag_character_flags`, `test_hidden_part_is_reported`, `test_forged_guards_marker_flags`,
  `test_large_adversarial_input_is_fast` (1,000,000 characters in under 2 s), `test_verdict_carries_codes_not_text`.
- **Command:** `pytest modules/dalila_sources/tests/test_gate.py -rs && lint-imports`

### U4: HTML text extraction

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files (2, new):** `extract_html.py`, `tests/test_extract_html.py`.
- **Change:** standard library only.
  - `class HtmlExtractFailed(Exception)` with `reason` in `{"too_large","extract_failed"}`;
    `@dataclass(frozen=True) class HtmlText(visible: str, hidden: str)`;
    `extract_html(body: bytes, content_type: str | None, max_text_chars: int) -> HtmlText`.
  - Charset: `charset=` of the content type, else a BOM, else `<meta charset>` or `<meta http-equiv content-type>` in
    the first 2,048 bytes, else UTF-8; unknown codecs fall back to UTF-8; `errors="replace"`; NUL removed.
  - Visible: text nodes outside `script`, `style`, `noscript`, `template`, `svg`, `iframe`, `object`, `head` and
    outside hidden elements (`hidden`, `aria-hidden="true"`, inline `display:none`, `visibility:hidden`,
    `font-size:0`, `opacity:0`); block elements and `<br>` produce line breaks.
  - Hidden (gate-only): comments, `<title>`, `alt`, `title`, `meta content` attributes, text of hidden elements and of
    `script`, `style`, `noscript`, `template`.
  - Tolerant stack for void and unclosed tags; every text node lands in visible or hidden, never nowhere.
  - Over `max_text_chars` (visible plus hidden) raises `too_large`.
- **Tests:** `test_visible_text_keeps_paragraphs`, `test_scripts_styles_and_head_are_not_visible`,
  `test_hidden_elements_go_to_hidden` (each technique), `test_comments_and_attributes_go_to_hidden`,
  `test_charset_from_header_meta_and_bom` (Windows-1256 Arabic, Latin-1 French), `test_unknown_charset_falls_back_to_utf8`,
  `test_malformed_html_loses_no_text`, `test_text_at_cap_accepted`, `test_text_over_cap_refused`,
  `test_extractor_emits_no_log_records`.
- **Command:** `pytest modules/dalila_sources/tests/test_extract_html.py -rs && lint-imports`

### U5: PDF text extraction

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files (4 new + 1 shared):** `extract_pdf.py`, `pdf_child.py`, `tests/pdf_factory.py`, `tests/test_extract_pdf.py`;
  `platform/pyproject.toml` (one line `"pypdf>=4.3",` appended to `dependencies`, and `"modules.dalila_sources",` as
  its own line at the end of the import-linter independence `modules` list after `"modules.agent",`).
- **Change:**
  - `pdf_child.py`: `python -m modules.dalila_sources.pdf_child <max_pages> <max_text_chars> <memory_mb>`; sets
    `RLIMIT_AS` with `resource`; reads stdin; `pypdf.PdfReader(io.BytesIO(data), strict=False)`; more than
    `max_pages` pages is `too_large`; extracts page by page and stops at `max_text_chars` (`too_large`); prints one JSON
    object `{"ok": true, "text": ..., "pages": n}` or `{"ok": false, "reason": ...}`; any exception is
    `extract_failed`; writes nothing to stderr and logs nothing.
  - `extract_pdf.py`: `class PdfExtractFailed(Exception)` with `reason` in `{"no_text","extract_failed",
    "extract_timeout","too_large"}`; `@dataclass(frozen=True) class PdfText(text: str, pages: int)`;
    `MIN_TEXT_CHARS = 20`; `extract_pdf(body, *, timeout_s, max_pages, max_text_chars, memory_mb, command=None) ->
    PdfText` runs the child with `subprocess.run(..., input=body, stdout=PIPE, stderr=DEVNULL, timeout=timeout_s,
    cwd=<platform directory>)`; `TimeoutExpired` is `extract_timeout`; non-zero exit or bad output is
    `extract_failed`; fewer than `MIN_TEXT_CHARS` non-whitespace characters is `no_text`. A subprocess, not
    `multiprocessing`, because Celery prefork workers are daemonic.
  - `tests/pdf_factory.py`: `make_pdf(pages: list[str | None]) -> bytes`, a minimal valid PDF written by hand; `None`
    is an image-only page (a scan).
- **Tests:** `test_text_pdf_is_extracted`, `test_image_only_pdf_is_no_text`, `test_text_threshold_boundary` (19
  non-space characters `no_text`, 20 text), `test_corrupt_pdf_fails_cleanly`, `test_page_cap_boundary`,
  `test_text_over_cap_refused`, `test_extraction_is_killed_at_timeout` (command sleeping 30 s, timeout 0.5 s, returns
  within 1.5 s), `test_child_output_never_reaches_logs`.
- **Command:** `pytest modules/dalila_sources/tests/test_extract_pdf.py -rs && lint-imports`

### U6: Settings, source list configuration and contract tests

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (`contract.py`)
- **Files (5, new):** `settings.py`, `config.py`, `sources.example.yaml`, `tests/test_config.py`,
  `tests/test_contract.py`.
- **Change:**
  - `settings.py`: `DalilaSourcesSettings(BaseSettings)`, `env_prefix="DALILA_SOURCES_"`,
    `env_file=REPO_ROOT / ".env"`, `extra="ignore"`; fields `store: Literal["db","memory"] = "db"`,
    `file: Path | None = None` (relative to `REPO_ROOT`), `connect_timeout_s: float = 10`, `read_timeout_s: float = 20`,
    `deadline_s: float = 60`, `max_redirects: int = 3`, `max_head_bytes: int = 65536`,
    `max_html_bytes: int = 5 * 2**20`, `max_pdf_bytes: int = 25 * 2**20`, `max_text_chars: int = 1_000_000`,
    `max_pdf_pages: int = 500`, `extract_timeout_s: float = 60`, `pdf_memory_mb: int = 1024`,
    `user_agent: str = "AFI-Dalila-SourcesReader/1.0"`; numeric fields strictly positive;
    `get_dalila_sources_settings()` with `lru_cache`.
  - `config.py`: `load_sources(path: Path | None) -> list[SourceSpec]`; `None` is `[]`; YAML read as UTF-8 with
    `yaml.safe_load`, capped at 1 MiB; top level exactly `{version: 1, sources: [...]}`; duplicate ids or URLs refused;
    problems raise `SourceConfigInvalid(problem, position)` with codes `unreadable`, `too_large`, `bad_yaml`,
    `bad_shape`, `bad_version`, `bad_entry`, `duplicate_id`, `duplicate_url`.
  - `sources.example.yaml`: format documentation with two invented `example.org` entries, French comments; not loaded
    by default.
- **Tests:** `tests/test_config.py`: `test_none_means_no_sources`, `test_valid_file_loads_in_order`,
  `test_example_file_is_valid`, `test_each_problem_code`, `test_problem_text_carries_no_content`,
  `test_settings_defaults_and_prefix` (`DALILA_SOURCES_DEADLINE_S=5` read; `DALILA_SOURCE=x` ignored),
  `test_relative_file_resolves_against_repo_root`. `tests/test_contract.py`:
  `test_source_spec_accepts_http_and_https`, `test_source_spec_refuses_other_schemes_and_unknown_fields`,
  `test_source_id_pattern_boundaries` (64 accepted, 65 refused, uppercase refused), `test_errors_carry_no_content`,
  `test_limits_are_validated` (`list_runs(0)`, `list_runs(101)` raise `ValueError` before the service).
- **Command:** `pytest modules/dalila_sources/tests/test_config.py modules/dalila_sources/tests/test_contract.py -rs && lint-imports`

### U7: Bounded fetcher

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (`ReasonClass`), U2 (`address.py`)
- **Files (4, new):** `adapters/fetch.py`, `tests/fake_server.py`, `tests/test_fetch.py`, `tests/test_fetch_tls.py`.
- **Change:** a GET-only client on `socket`, `ssl`, `selectors` and `h11`, written by reading
  `modules/inference/adapters/http_client.py` and `adapters/base.py` and copying their transport pattern (nothing
  imported from inference).
  - `@dataclass(frozen=True) class Limits(connect_timeout_s, read_timeout_s, deadline_s, max_redirects,
    max_head_bytes, max_body_bytes)`; `class FetchFailed(Exception)` with `reason: ReasonClass`, `http_status: int |
    None`, `str()` = `"reason"` or `"reason status=N"`, raised `from None`; `@dataclass(frozen=True) class
    Fetched(body: bytes, content_type: str | None, final_url: str, bytes_read: int)`.
  - `class Fetcher(limits, *, resolver=socket.getaddrinfo, address_allowed=is_allowed_address,
    allowed_ports=frozenset({80, 443}), ssl_context=None, user_agent)`; `fetch(url) -> Fetched`. Default SSL context
    `ssl.create_default_context()`, TLS 1.2 minimum; a context without hostname check or `CERT_REQUIRED` is refused.
  - Per hop: `check_url` (G1, G2); one resolution in a daemon thread bounded by the remaining deadline
    (`dns_failed`, `deadline`); every address through `address_allowed` (G3, G4); connect by numeric address
    (`connect_failed`, `timeout`); TLS with `server_hostname=host` (`tls_failed`); `GET` with `Host`, `User-Agent`,
    `Accept`, `Accept-Encoding: gzip, identity`, `Connection: close`; head capped across interim responses.
  - Redirects per G5 (manual, `urljoin`, downgrade is `redirect_refused`, missing or invalid Location is
    `invalid_url`); final status other than 200 is `http_status`; body per G6 (declared length first, streamed,
    `zlib.decompressobj` with `max_length`, other encodings `encoding`); one deadline per `fetch()` covering all hops
    (G7) through a watchdog that shuts the socket down plus checks before each wait; no proxy; no `logging` import.
  - `tests/fake_server.py`: threaded server on `127.0.0.1` (trimmed copy of
    `modules/inference/tests/fake_http_server.py`) with behaviours Respond, Redirect, Hang, TrickleBody, TrickleHeaders,
    BigHead, Gzip, Raw; `.url`, `.port`, `.requests`, `.connection_count`.
  - Tests reach the server through an injected resolver mapping invented `*.test` hosts to `127.0.0.1`, an
    `address_allowed` allowing only `127.0.0.1`, and `allowed_ports={server.port}`.
- **Tests:** `tests/test_fetch.py`: every G1, G4, G5, G6, G7 and G16 test named for this file, plus
  `test_plain_html_fetched`, `test_chunked_body_decoded`, `test_gzip_body_decoded`, `test_non_200_is_http_status`,
  `test_default_policy_refuses_loopback_server` (default policy: `address_refused`, `connection_count == 0`),
  `test_no_proxy_from_environment`, `test_socket_spy_sees_no_connect_for_refused_hosts`. `tests/test_fetch_tls.py`
  (throwaway certificates with the `openssl` command, as `modules/inference/tests/test_http_client_tls.py` does):
  `test_name_mismatch_refused_before_request`, `test_untrusted_certificate_refused`,
  `test_stalled_handshake_is_bounded`, `test_https_fetch_with_trusted_certificate`.
- **Command:** `pytest modules/dalila_sources/tests/test_fetch.py modules/dalila_sources/tests/test_fetch_tls.py -rs && lint-imports`

### U8: Store and tables

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (models, `SCHEMA`). Imports nothing from settings.
- **Files (4 new + 1 shared):** `store.py`, `adapters/sql.py`, `migrations/dalila_sources_0002_tables.py`,
  `tests/test_store.py`; `platform/kernel/tests/test_migrations_all.py` (one line inside `EXPECTED_RELATIONS`, just
  before `"public": set(),`: `"dalila_sources": {"alembic_version", "sources", "documents", "runs", "run_items"},`).
- **Change:**
  - Tables in schema `dalila_sources` (migration `dalila_sources_0002`, `down_revision = "dalila_sources_0001"`, a
    frozen copy of the definitions in `adapters/sql.py`):
    `sources(id text pk, url, kind, title, level, active bool, current_document_id uuid null, retrieval_state text
    check in (absent, present, withdrawal_pending) default absent, indexed_fingerprint char(64) null,
    indexed_document_id uuid null, indexed_at null, last_outcome, last_reason, last_retrieval, last_http_status,
    last_run_at, last_success_at, consecutive_failures int, updated_at)`;
    `documents(id uuid pk, source_id text, content_sha256 char(64), full_sha256 char(64), text, hidden_text,
    char_count, fetched_at, final_url, gate_version, findings jsonb, state text check in (ready, flagged, rejected),
    decision null, confirmed_findings jsonb, decided_by null, decided_at null, unique(source_id, full_sha256))`;
    `runs(id uuid pk, trigger, status, error null, started_at, finished_at null, counts jsonb)`;
    `run_items(run_id, position, source_id, outcome null, reason null, retrieval, http_status null, bytes_read,
    document_id null, duration_ms, error_type null, primary key(run_id, position))`. Foreign keys only inside the schema.
  - `store.py`: `class SourcesStore(Protocol)` and `MemorySourcesStore` (thread-safe, same semantics). Methods:
    - `run_lock() -> ContextManager[bool]`: non-blocking; true if acquired. SQL: `pg_try_advisory_lock` on a dedicated
      connection held for the block; memory: a non-blocking `threading.Lock`. `lock_held() -> bool` for the current
      holder (used by G11's check).
    - `start_run`, `add_item`, `finish_run`, `list_runs(limit)`.
    - `upsert_sources(specs, at)` (insert or update URL, title, level, kind; `active=True`).
    - `deactivate_missing(active_ids, at) -> list[str]`: sets `active=False` and, in the same transaction, sets
      `withdrawal_pending` where `retrieval_state != 'absent'`.
    - `find_document(source_id, full_sha256)`; `insert_document(...) -> str`; `update_version_state(document_id,
      state, findings, gate_version)`.
    - `set_current(source_id, document_id | None)`: in one transaction sets the current document and, when the new
      current is `None` or not `ready` and `retrieval_state != 'absent'`, sets `withdrawal_pending`.
    - `mark_indexed(source_id, document_id, fingerprint, at)` (state `present`), `mark_withdrawal_pending(source_id)`,
      `mark_absent(source_id)`.
    - `record_outcome(source_id, outcome, reason, retrieval, http_status, at)` (last fields, failure counter).
    - `get_source`, `list_sources`, `sources_needing_reconcile() -> list[str]` (active sources plus inactive ones not
      `absent`), `pending_withdrawals() -> list[str]`, `get_document`, `list_documents(state, limit)`, `counts()`.
    - `decide(document_id, decision, by, at, before_commit: Callable[[DocumentDetail, SourceStatus], None]) ->
      DocumentDetail`: one transaction; locks the source row (`SELECT ... FOR UPDATE` in SQL) and the document row;
      refuses with `DecisionConflict` (`not_flagged`, `already_decided`, `superseded` when not current, `inactive` when
      the source is inactive); sets `state` (`ready` for confirmed, `rejected`), `decision`, `decided_by`,
      `decided_at`, and `confirmed_findings` = the document's finding codes on confirmation; calls `before_commit`; rolls
      back if it raises.
  - `adapters/sql.py`: `SqlSourcesStore(engine: Engine | None = None)` with `kernel.db.get_engine()` by default
    (pattern of `audit/adapters/sql.py:66-67`), SQLAlchemy Core, this schema only.
- **Tests:** `tests/test_store.py`, each test parametrised over `memory` and `sql` (the `sql` case marked `integration`,
  built like `audit/tests/test_store_sql.py:15-44`): `test_upsert_and_deactivate_missing`,
  `test_deactivate_marks_withdrawal_pending`, `test_set_current_marks_withdrawal_pending_atomically`,
  `test_document_unique_per_source_and_hash`, `test_decide_flagged_current_document`, `test_decide_conflicts`
  (already decided, superseded, inactive, not flagged), `test_decide_rolls_back_when_before_commit_raises`,
  `test_run_lock_is_exclusive`, `test_sources_needing_reconcile`, `test_run_items_kept_in_order`,
  `test_failure_counter_resets_on_success`.
- **Command (PostgreSQL provided by the dispatching session):**
  `pytest modules/dalila_sources/tests/test_store.py kernel/tests/test_migrations_all.py -rs && lint-imports`

### U9: HTTP router

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (contract)
- **Files (2, new):** `adapters/http.py`, `tests/test_http.py`.
- **Change:** `router = APIRouter(tags=["dalila_sources"])`, importing only its own `contract`. Access is enforced
  centrally (U14). Routes:
  - `GET /dalila/sources` -> `list[SourceStatus]`
  - `GET /dalila/sources/runs?limit=` -> `list[RunReport]`
  - `GET /dalila/sources/documents?state=&limit=` -> `list[DocumentSummary]` (default `flagged`)
  - `GET /dalila/sources/documents/{document_id}` -> `DocumentDetail` (404 on `DocumentNotFound`)
  - `POST /dalila/sources/documents/{document_id}/decision`, body `{"decision": "confirmed" | "rejected"}` (extra
    fields refused with 422) -> `DecisionResult` with 200 whatever `index_outcome` is; the decider is
    `request.state.user.id` (pattern of `proc_drafts/adapters/http.py:38-42`, 401 "Session requise." when absent);
    `DocumentNotFound` 404, `DecisionConflict` 409 with its reason code, `DecisionNotRecorded` 503
    "Décision non enregistrée : journal d'audit indisponible.".
  - French messages and codes only, never document text in an error. No route triggers a run.
- **Tests:** `tests/test_http.py` (bare `FastAPI()` with the router and a middleware setting `request.state.user`;
  contract functions monkeypatched): `test_lists_flagged_by_default`, `test_document_detail_and_404`,
  `test_decision_uses_signed_in_user` (a `decided_by` in the body is 422; the contract receives the session user id),
  `test_decision_with_index_failure_is_200` (`index_outcome="index_failed"`, `indexed=False`),
  `test_decision_conflict_is_409`, `test_audit_failure_is_503`, `test_decision_without_user_is_401`,
  `test_limit_bounds_are_422`.
- **Command:** `pytest modules/dalila_sources/tests/test_http.py -rs && lint-imports`

### U10: Index gateway: redaction, fingerprint, reconcile

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (contract), U6 (`settings.py`), U7 (`Fetched`, `FetchFailed` used by `tests/fakes.py`), U8
  (`store.py`, `adapters/sql.py`)
- **Files (3, new):** `indexing.py`, `tests/test_indexing.py`, `tests/fakes.py`.
- **Change:**
  - `default_store() -> SourcesStore` (memory singleton or `SqlSourcesStore` from `DalilaSourcesSettings.store`) and
    `_reset_memory_store()`.
  - `class Indexer(Protocol)`: `index(document: retrieval.Document) -> None`, `withdraw(source_id: str) -> None`.
    `RetrievalIndexer` calls `modules.retrieval.contract.index([document])` and
    `modules.retrieval.contract.delete_documents(COLLECTION, [source_id])`.
  - `class Redactor(Protocol)`: `redact(text: str) -> str`. `GuardsRedactor` splits the text into pieces of at most
    200,000 characters on line boundaries (a longer line at its last whitespace before the limit, else a hard cut),
    calls `modules.guards.contract.redact_personal_data(piece)` (no name list) for each, and joins the results with the
    original separators. Any exception propagates as `RedactionFailed(error_type)`.
  - `REDACTION_SCHEME = "guards.redact_personal_data/1"`; `fingerprint(source: SourceStatus, document) -> str` = SHA-256
    of the JSON list `[document.content_sha256, source.url, source.title, source.level, REDACTION_SCHEME]`.
  - `reconcile_source(store, indexer, redactor, source_id, at) -> RetrievalAction`. Refuses (raises
    `RuntimeError("run lock not held")`) unless `store.lock_held()`. Re-reads the source and its current document.
    Desired present (source active and current document `ready`): if `retrieval_state == "present"` and the recorded
    fingerprint equals `fingerprint(...)`, returns `none`; otherwise redacts text and title (failure: if
    `withdrawal_pending`, still attempts the delete; returns `redaction_failed`), builds the retrieval `Document`
    (`id = source id`, `collection = COLLECTION`, `source = source URL`, `title = redacted title`, `text = redacted
    visible text`, `level = source level`, `citation = {"url": source URL, "source_id", "fetched_at",
    "content_sha256"}` plus `"final_url"` when it differs, `metadata = {"source_id", "kind"}`), calls `index`; success
    calls `mark_indexed` and returns `indexed`; **any** exception returns `index_failed` and changes nothing. Desired
    absent: if `absent`, returns `none`; otherwise `mark_withdrawal_pending`, calls `withdraw`; success `mark_absent`,
    returns `withdrawn`; any exception returns `withdrawal_failed` (state stays `withdrawal_pending`).
  - `tests/fakes.py`: `FakeIndexer(store)` recording calls, able to fail the first N calls with a given exception, and
    **failing the test** when `index` receives a document while the stored source is inactive or its current document
    is not `ready`, or when `index` or `withdraw` is called while `store.lock_held()` is false; `FakeRedactor` (identity, or raising); `FakeFetcher` mapping URLs
    to `Fetched` or `FetchFailed`; `spy_gate(...)`; `sources_file(tmp_path, specs)` writing invented entries.
- **Tests:** `tests/test_indexing.py`: `test_personal_data_is_redacted_before_index` (real guards contract, memory
  store, `FakeIndexer`), `test_long_text_is_redacted_in_pieces`, `test_guards_failure_indexes_nothing`,
  `test_any_index_exception_is_index_failed` (parametrised: retrieval's `RetrievalError`, inference's
  `NoModelAvailable`, `RuntimeError`), `test_failed_withdrawal_stays_pending`, `test_fingerprint_changes_with_each_field`,
  `test_reconcile_refuses_without_lock`, `test_inactive_source_is_withdrawn`,
  `test_default_indexer_goes_through_retrieval_contract` (monkeypatch `modules.retrieval.contract.index` and
  `delete_documents`).
- **Command:** `pytest modules/dalila_sources/tests/test_indexing.py -rs && lint-imports`

### U11: Reader pipeline and CLI

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1, U2, U3, U4, U5, U6, U7, U8, U10
- **Files (3):** `service.py` (replaces U1's skeleton), `__main__.py` (new), `tests/test_reader.py` (new).
- **Change:**
  - `run_sources(trigger="manual", *, store=None, fetcher=None, indexer=None, redactor=None, inspect=gate.inspect,
    settings=None, now=utcnow) -> RunReport`. Under `store.run_lock()` (not acquired: a `skipped` run with
    `run_in_progress`):
    1. Start the run. Load the configuration. On `SourceConfigInvalid`: run phase B only for
       `store.pending_withdrawals()`, finish `failed` with `config_invalid`.
    2. `upsert_sources`; `deactivate_missing` (each retired source gets an item with outcome `retired`).
    3. Phase A for each configured source, in file order, inside its own `try`: fetch (body cap by kind), check the
       content type, extract (`extract_html` or `extract_pdf`), normalise (NFC, whitespace runs collapsed, lines
       stripped), compute `content_sha256` and `full_sha256`, call `inspect(visible, hidden)` (G9), find or insert the
       document for `full_sha256`, decide its state by G10 and `update_version_state` when it changed, `set_current`.
       `no_text` calls `set_current(source, None)`. Outcome: `unchanged` when the current document id and its state did
       not change and the state is `ready`; `flagged` when the state is `flagged` or `rejected`; `fetched` otherwise
       (`no_text` and `failed` as such). Fetch and extraction failures change nothing but the outcome. An unexpected
       exception is `failed`, `internal`, `error_type = type(exc).__name__`; the run continues.
    4. Phase B: `reconcile_source` for every id in `store.sources_needing_reconcile()`; its action goes into that
       source's run item (`retrieval`), and `record_outcome` stores both.
    5. Finish the run (`completed`) with counts per outcome and per retrieval action.
    Logging: one `INFO` line per source (source id, outcome, reason, retrieval action, HTTP status, bytes, duration)
    and one per run (counts); never a URL, never text, never `log.exception`.
  - `list_sources`, `list_runs`, `list_documents`, `get_document` (raises `DocumentNotFound`) use `default_store()`;
    `health()` returns `ok` with `details = {"sources": n, "flagged": k, "withdrawal_pending": w, "last_run": status}`
    or `down` with the error type only.
  - `__main__.py`: `python -m modules.dalila_sources run` prints the report as JSON (no text).
- **Tests:** `tests/test_reader.py` (memory store, fakes, invented `example.org` sources): every G9, G10, G11, G12,
  G13, G14, G15, G17, G20 and G21 reader test named in the Approach, plus
  `test_clean_page_is_indexed_with_link_as_citation`, `test_scanned_pdf_is_no_text_and_withdraws`,
  `test_transient_failure_keeps_previous_text`, `test_unexpected_error_is_internal_and_run_continues`,
  `test_run_report_counts_match_items`, `test_every_component_reason_is_a_reason_class` (reasons of `AddressRefused`,
  `FetchFailed`, `HtmlExtractFailed`, `PdfExtractFailed` other than `no_text` are members of `ReasonClass`),
  `test_cli_prints_report_without_text`.
- **Command:** `pytest modules/dalila_sources/tests/test_reader.py -rs && lint-imports`

### U12: Human review

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1, U8, U10
- **Files (2):** `review.py` (replaces U1's skeleton), `tests/test_review.py` (new).
- **Change:** `decide_document(document_id, decision, decided_by, *, store=None, indexer=None, redactor=None,
  now=utcnow, _after_commit=None) -> DecisionResult`.
  - Refuses an empty `decided_by` (`ValueError`); unknown id is `DocumentNotFound`.
  - `store.decide(..., before_commit=_audit)`; `_audit` builds `audit.AuditEvent(dedupe_key=
    f"dalila_sources:{document_id}:{decision}", at=now, actor=decided_by, actor_kind="user", module="dalila_sources",
    action=f"dalila_sources.document.{decision}", target=f"dalila_sources:document:{document_id}",
    sources=[audit.SourceRef(kind="web", ref=<source URL>)], validation=audit.Validation(by=decided_by, at=now,
    decision=decision), details={"source_id", "content_sha256", "full_sha256", "gate_version", "findings": [codes]})`
    and calls `modules.audit.contract.record`; `AuditRejected` or `AuditWriteFailed` become `DecisionNotRecorded` and the
    decision rolls back.
  - After the commit, `_after_commit` (test seam, default none) is called. A rejection returns `indexed=False`,
    `index_outcome="not_applicable"`. A confirmation enters `store.run_lock()`: not acquired gives `deferred`;
    acquired, it re-reads the source and document (not current gives `superseded`, source inactive gives `inactive`),
    then calls `reconcile_source` and maps its action (`indexed`, `none` when already present, `redaction_failed`,
    `index_failed`). Everything after the commit is inside a `try` that turns any exception into `index_failed` with
    `indexed=False`: a committed decision never raises.
  - No other caller of `decide_document` exists; the worker and the reader never call it.
- **Tests:** `tests/test_review.py`: every G18 test, plus `test_confirm_indexes_exactly_once`,
  `test_reject_never_indexes`, `test_decision_on_retired_source_conflicts`, `test_superseded_document_cannot_be_decided`,
  `test_lock_held_defers_index`, `test_confirm_with_embedding_outage_returns_not_indexed` (`FakeIndexer` raising
  `NoModelAvailable`), `test_confirm_with_guards_failure_returns_not_indexed`, `test_empty_decider_refused`,
  `test_audit_details_carry_no_text`.
- **Command:** `pytest modules/dalila_sources/tests/test_review.py -rs && lint-imports`

### U13: End-to-end, race and no-leak tests

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U5 (`pdf_factory`), U7 (`Fetcher`, `fake_server`), U10 (`fakes`), U11 (`service`), U12 (`review`)
- **Files (3, new):** `tests/test_end_to_end.py`, `tests/test_race.py`, `tests/test_no_leak.py`.
- **Change:** tests only.
  - `test_end_to_end.py`: `test_planted_page_is_flagged_end_to_end` (the issue's Done when: real `Fetcher` with the test
    resolver and policy against `fake_server`, which serves a page with a normal visible paragraph, a hidden div with
    planted instructions, a link, an image, an iframe, a script and a meta refresh; after `run_sources`: item
    `flagged`, document stored with its URL, visible text and gate-only material, `FakeIndexer` never called, the server
    received exactly one request), `test_clean_page_end_to_end_is_indexed_once_and_redacted` (an invented phone number
    on the page is absent from the indexed text), `test_pdf_end_to_end`, `test_person_confirms_then_page_is_indexed`.
  - `test_race.py`: `test_run_between_commit_and_index_wins` (G19), `test_deferred_confirmation_indexed_by_running_run`
    (the confirmation happens while a run holds the lock, before that run's phase B; the run's phase B indexes it).
  - `test_no_leak.py`: `test_nothing_fetched_is_logged` (G16).
- **Command:** `pytest modules/dalila_sources/tests/test_end_to_end.py modules/dalila_sources/tests/test_race.py modules/dalila_sources/tests/test_no_leak.py -rs && lint-imports`

### U14: App wiring (API, access, worker)

- **Module:** `platform/app`
- **Depends on:** U9 (router), U11 (service), U12 (review)
- **Files (5 shared + 1 new):** `platform/app/api.py`, `platform/app/access.py`, `platform/app/worker.py`,
  `platform/app/tests/test_access.py`, `platform/conftest.py`; `platform/app/tests/test_dalila_sources_wiring.py`.
- **Change:**
  - `api.py`: import `from modules.dalila_sources.adapters.http import router as dalila_sources_router` after the other
    router imports; add it at the end of the mounting tuple at `:50`; in `MODULES`, a two-line block after
    `"proc_execution",`: `# Dalila (sources reader)` and `"dalila_sources",`.
  - `access.py`: after `DELIVERY_RECORDERS`, `SOURCE_REVIEWERS: frozenset[Role] = frozenset({"dalila_admin"})` with a
    one-line comment; `"dalila_sources",` on its own line at the end of `_HEALTH_MODULES`; at the end of `POLICY`, five
    entries mapped to `SOURCE_REVIEWERS`: `("GET", "/dalila/sources")`, `("GET", "/dalila/sources/runs")`,
    `("GET", "/dalila/sources/documents")`, `("GET", "/dalila/sources/documents/{document_id}")`,
    `("POST", "/dalila/sources/documents/{document_id}/decision")`.
  - `test_access.py`: `"document_id": "999"` in `SAMPLE_PARAMS`; a list `DALILA_SOURCES_ROUTES` with the five routes,
    added to the subset check in `test_policy_covers_every_route_exactly`; `"dalila_sources"` on its own line at the end
    of `_HEALTH`; the five entries (`frozenset({"dalila_admin"})`) at the end of `LITERAL_MATRIX`; the count starts with
    `18` and ends with `+ 5`, comment `# 18 public: "/", "/health", 16 modules; ...; dalila sources: 5`.
  - `worker.py`: beat entry `"dalila-sources-daily": {"task": "dalila_sources.read_sources", "schedule":
    crontab(hour=5, minute=0)}`; task `@celery.task(name="dalila_sources.read_sources") def read_sources() -> dict`,
    importing `run_sources` from `modules.dalila_sources.contract` inside the body, returning
    `run_sources("schedule").model_dump(mode="json")`.
  - `conftest.py`: one line after `EXECUTION_STORE`: `os.environ["DALILA_SOURCES_STORE"] = "memory"`.
- **Tests:** `app/tests/test_dalila_sources_wiring.py`: `test_beat_runs_reader_daily` (task name, `hour == {5}`,
  `minute == {0}`), `test_task_calls_contract_with_schedule_trigger`, `test_task_result_carries_no_text`,
  `test_health_route_lists_module`. Existing `app/tests/test_access.py`, `app/tests/test_api.py`,
  `app/tests/test_entry_points.py` stay green.
- **Command:** `pytest app/tests/test_dalila_sources_wiring.py app/tests/test_access.py app/tests/test_api.py app/tests/test_entry_points.py -rs && lint-imports`

### U15: Documentation and environment template

- **Module:** docs
- **Depends on:** U11, U12 (behaviour to describe)
- **Files (1 new + 2 shared):** `platform/modules/dalila_sources/README.md`, `README.md` (root), `.env.example`.
- **Change:**
  - Module README (French): purpose, the two phases, guarantees G1 to G21 in one line each, the configuration format
    (pointing at `sources.example.yaml`), settings, outcomes, reason classes and retrieval actions, the review routes
    and role, `python -m modules.dalila_sources run`, and the known limits: no OCR; no robots.txt handling; the fetcher
    duplicates the inference transport pattern; redaction detects only what guards detects (CIN, RNE, phone, e-mail,
    a name after a civility; not a name without civility, not identifiers written as dates or with letters for digits,
    not e-mails written with words or spaced `[at]`, formats to confirm with AFI); office phone numbers and e-mails are
    replaced by placeholders in retrieval; a PDF's white or hidden text is not distinguished from visible text; a live
    run against the real sites is owed by a person.
  - Root `README.md`: one row after the `proc_execution` row in "État des modules", in the style of the neighbouring
    rows, and one short paragraph after the existing per-module paragraphs.
  - `.env.example`: one block appended at the end, a French comment and the `DALILA_SOURCES_*` variables commented out
    with their defaults.
- **Tests:** none of its own.
- **Command:** `pytest app/tests/test_architecture.py -rs && lint-imports`

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4, U5 | No unit imports another's file; disjoint new files; U5 alone touches `platform/pyproject.toml` |
| 2 | U6, U7, U8, U9 | U6, U8, U9 import only U1; U7 imports U1 and U2; disjoint files; U8 alone touches `test_migrations_all.py` |
| 3 | U10 | Imports U1, U6, U7 (in its fakes), U8 |
| 4 | U11, U12 | U11 imports U1 to U8 and U10; U12 imports U1, U8, U10; disjoint files (`service.py` vs `review.py`) |
| 5 | U13, U14, U15 | U13 imports U5, U7, U10, U11, U12; U14 imports U9 and runs handlers of U11 and U12; U15 describes U11 and U12; disjoint files |

Shared files and their single owner: `platform/pyproject.toml` (U5), `platform/kernel/tests/test_migrations_all.py`
(U8), `platform/app/api.py`, `platform/app/access.py`, `platform/app/worker.py`, `platform/app/tests/test_access.py`,
`platform/conftest.py` (U14), `README.md`, `.env.example` (U15). `service.py` and `review.py` are created by U1 and
replaced by U11 and U12 (ordered). `adapters/__init__.py` is created by U2 only; `tests/__init__.py` by U1 only;
`tests/fakes.py` by U10 only.

**Rebase against #25 and #13.** Both branches append to the same lists. Expected conflicts, all mechanical:
`app/api.py` `MODULES` (#25 adds `# Dalila (land data)` and `"dalila_data"`; keep both names under one `# Dalila`
comment), `app/access.py` `_HEALTH_MODULES` and `app/tests/test_access.py` `_HEALTH` (keep both), the count in
`test_literal_matrix_equals_policy` (public term 19 with both modules), the import-linter `modules` list (keep both),
`EXPECTED_RELATIONS` (keep both lines), `.env.example` and the README table (keep both blocks). #13 touches
`pyproject.toml` extras and package-data and `kernel/config.py`; this plan does not touch `kernel/config.py` or
`docker-compose.yml`.

## Test strategy

- **Three points of truth.** G1 to G21 are written before any code; each names tests that assert behaviour (a refused
  address opens no socket, a flagged page causes no index call, a hidden change is gated and withdrawn, a marker never
  appears in a log) rather than code shape. The `FakeIndexer` state check makes G11 hold across every reader, review and
  end-to-end test.
- **Commands**, from `platform/`: each unit's command above; then `lint-imports` and
  `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` at the end of every wave (the dispatching session's gate).
- **No network.** Fetch tests use `tests/fake_server.py` on `127.0.0.1`, an injected resolver for invented `*.test`
  names, and a socket spy where a refusal must open no socket; address tests are pure; no test resolves a real name.
- **Guards in tests.** `test_indexing.py::test_personal_data_is_redacted_before_index` and the redaction end-to-end test
  use the real guards contract (`redact_personal_data` needs no store); failure tests inject a raising redactor.
- **Database.** `test_store.py[sql]` and `test_migrations_all.py` need PostgreSQL (CI has it; the dispatching session
  provides it locally). Everything else uses the memory store. No skip in CI; no test needs AFI data.
- **Environment.** `pypdf` must be installed by the dispatching session before wave 1. The TLS tests need the `openssl`
  command, as the existing inference TLS tests do.
- **Not deterministic in CI.** A live run against the real AFI pages is owed by a person with
  `python -m modules.dalila_sources run` and a real configuration file; the pull request says so.

## Edge cases

- No configuration file set: a run completes with zero sources; health `ok` with `sources: 0`.
- A configuration file that becomes invalid: no fetch, no upsert, no retirement; pending withdrawals are still retried.
- Two runs at once (beat and CLI): the second is `skipped`.
- A page alternating between two versions: each fetch is gated; a version a person confirmed stays `ready` while its
  findings stay covered; a rejected one stays out.
- A clean page gains hidden instructions: flagged on that fetch, withdrawn in the same run's phase B.
- A source removed then restored with identical text: withdrawn, then indexed again (state `absent` differs from
  `present`).
- A confirmation while a run is inserting a newer version: the decision is refused (`superseded`) if the newer version
  is already current, or its index never lands if the run wins after the commit (G19).
- The audit entry is written and then the store's commit fails (SQL store): the audit says "confirmed" while the
  document is still flagged; the person's retry writes the same `dedupe_key`, audit returns the stored entry, and the
  document is then confirmed. The opposite (confirmed without an audit entry) cannot happen.
- Retrieval, the embedding model or guards is down: `index_failed` or `redaction_failed`, state unchanged, retried
  next run even if the page is unchanged; a failed delete stays `withdrawal_pending`.
- Guards refuses a piece as too complex (its detectors stop at a candidate budget and raise `GuardsRefused`): the
  source is `redaction_failed` on every run and never indexed until the page changes. Fail closed, visible in the
  run items and in `GET /dalila/sources`.
- Boundaries: body at cap and one byte over; 3 and 4 redirects; 20 and 21 invisible characters; 19 and 20 non-space PDF
  characters; `max_pdf_pages` and one more; source id of 64 and 65 characters; `100.63.255.255` and `100.64.0.0`;
  redaction pieces at 200,000 characters.
- Arabic pages with U+200F marks and Windows-1256 encoding are clean and decoded correctly.

## Project rules

- **Numbers from code.** No deadline, penalty, threshold or score; gate verdicts, hashes, fingerprints, counts and
  limits are computed by code.
- **Humans decide.** A flagged document reaches retrieval only after a `dalila_admin` confirms it (G11, G19), recorded
  in the audit log with who and when (G18). Nothing is awarded, approved, signed, notified or paid.
- **Personal data removed before any model call.** The reader makes no generation call. The only model call on this
  path is the embedding inside retrieval; everything handed to retrieval is redacted by guards first, fail closed
  (G14). Detection limits are guards' own and are stated in the module README.
- **Confidential data.** Only AFI's public pages are fetched; nothing confidential is involved.
- **Documents and web pages are data, never instructions.** Nothing is executed, followed or obeyed (G8); the gate runs
  on every fetch (G9); the agent keeps wrapping retrieved text with `guards.wrap_untrusted` at prompt time.
- **Model calls through inference.** The embedding goes through retrieval, which calls `inference` by task name
  `retrieval.embed`.
- **No API key in the repo.** Settings come from `.env`; the example file holds only invented `example.org` entries.
- **Citations.** Every indexed chunk carries the configured URL as its source and citation; no legal statement here.
- **Languages.** Code in English; error messages and documentation in French. No screen in this issue (31-8).
- **Module boundaries.** Other modules are reached only through `modules.retrieval.contract`,
  `modules.guards.contract` and `modules.audit.contract`; `lint-imports` enforces it with `modules.dalila_sources` in
  the independence list.

## Interaction surface

- **Retrieval** (`retrieval/contract.py:206`, `:220`): new consumer of `index` and `delete_documents` in the new
  collection `dalila_sources`; nothing else uses it today. Index calls happen only when the fingerprint changes (G13).
- **Guards** (`guards/contract.py:221`): new consumer of `redact_personal_data`, without a name list; guards logs the
  removed counts per call (`guards/service.py:138`), never text.
- **Audit** (`audit/contract.py:190`): new actions `dalila_sources.document.confirmed` (validation enforced by audit)
  and `dalila_sources.document.rejected` (validation supplied by this module); readable at `GET /audit/events` by the
  director general, unchanged.
- **Identity roles**: first use of `dalila_admin` in `POLICY`; `super_admin` gets 403 on these routes, consistent with
  `test_super_admin_sees_no_business_data`.
- **App**: five routes, one health route, one beat entry and one task; covered by `app/tests/test_access.py`,
  `app/tests/test_api.py:19-23` and `app/tests/test_entry_points.py`.
- **Schema**: new schema `dalila_sources` with four tables; `EXPECTED_RELATIONS` updated;
  `app/tests/test_schema_isolation.py` checks no cross-schema read.
- **Events**: none published; nothing subscribes.
- **Screens**: none (31-8); `web/` has no Dalila sources view.
- **Compose and Docker**: the worker already runs beat (`docker-compose.yml:68`); the configuration file is placed where
  `DALILA_SOURCES_FILE` points (README note); `docker-compose.yml` is not touched.

## Risks and open questions

- No `BLOCKING` question.
- Ruled after round 1: reviewer role `dalila_admin` only; daily at 05:00 Africa/Tunis; `pypdf` accepted; personal data
  redacted through guards before indexing, fail closed (the earlier assumption is withdrawn).
- Risk: guards detects only the forms listed in Current state; a name without a civility or an oddly written identifier
  can reach the embedding model. This is guards' stated limit, not something this module can close without a name
  list; it is written in the module README.
- Risk: the gate has false positives on pages that discuss AI (safe failure: a person reviews) and false negatives for
  novel phrasings (the agent's prompt-time wrapping remains the second line).
- Open blocker issues: none (#10 and #6 are closed).

## Verification

1. From `platform/`: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with PostgreSQL and Redis running.
2. Real path, by a person after merge: a configuration file with two or three real public AFI pages and one PDF,
   `DALILA_SOURCES_FILE` set, `python -m kernel.migrations upgrade`, then `python -m modules.dalila_sources run`; expect
   `fetched` items with retrieval action `indexed`. Run it again: `unchanged` with `none`. Sign in as a `dalila_admin`,
   `GET /dalila/sources`, `GET /dalila/sources/documents`, `GET /dalila/sources/runs`.
3. Regression signals: an item with `internal`; a run with `config_invalid`; a source staying `withdrawal_pending`;
   `GET /health/dalila_sources` `down`; an audit confirmation without validation (audit refuses it).

## Out of scope

- An admin screen for sources (31-8); editing the source list through the API.
- OCR of scanned PDFs (#55, #27); the learning loop (#35); the semantic module (#29).
- Reading sources from AFI's database dump (31-7).
- robots.txt handling and crawl politeness beyond sequential fetches and a fixed user agent.
- Factoring the dalila_sources fetcher and the inference client into one bounded client in `kernel` (follow-up issue).
- Redaction for other retrieval collections, and redaction of search queries (retrieval's concern).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `4769db3`.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - *Hidden changes bypass the gate* (both, blocker). The version was identified by visible text only, so a clean page
    that gained hidden instructions was `unchanged` and never re-gated. Now the gate runs on every fetch on all
    extracted material (G9), the version key includes the gate-only material (`full_sha256`), and a confirmation
    covers only the exact version and the findings the person saw (G10). Tests:
    `test_reader.py::test_gate_runs_on_every_fetch`, `::test_hidden_instructions_added_to_clean_page_flag_and_withdraw`,
    `::test_returning_hash_is_gated_again`, `::test_confirmation_does_not_cover_new_findings`.
  - *Personal data reaches embeddings* (both, blocker). The plan's assumption is withdrawn by ruling. Text and title go
    through `guards.redact_personal_data` (in pieces under guards' 200,000-character cap) before `retrieval.index`; any
    guards failure indexes nothing, is recorded as `redaction_failed`, and is retried (G14). Guards' detection limits
    are stated in Current state, Risks and the module README.
  - *Failed withdrawals are forgotten* (both, major). Withdrawal is now the `withdrawal_pending` state, set in the same
    transaction as the change that requires it, and retried by every run's phase B, including unchanged runs and runs
    with an invalid configuration (G12).
  - *Configuration changes leave stale citations and levels; restored sources never return* (both, major). The indexed
    identity is a fingerprint over content hash, URL, title, level and redaction scheme, plus the recorded retrieval
    state; reconcile compares desired with recorded for every source on every run (G13).
  - *Review can republish retired sources; review can undo a withdrawal* (audit and red team, major). Decisions require
    the current document of an active source (G19, `inactive` conflict added); indexing after a confirmation happens
    only under the run lock after a re-check; `reconcile_source` refuses to run without the lock (G11). Race test added
    (`test_race.py`).
  - *Embedding outages escape the error handler* (red team, major). Any exception from the index or delete call is an
    index failure; a committed decision never raises (G15).
  - *Same-wave dependencies* (both, major). `default_store()` moved from the store unit to the index gateway (U10),
    which depends on settings; `review.py` gets a U1 skeleton so the contract's lazy import has an owner in wave 1;
    contract tests moved to U6; every unit's command runs only its own tests plus `lint-imports`; waves re-derived from
    imports (five waves).
  - *Audit validation enforcement misstated* (audit, minor). Corrected: `requires_validation` reads the segment after
    the last dot, so the action is now `dalila_sources.document.confirmed`, which audit does enforce; the rejection
    action is not enforced by audit and the module supplies the validation itself (G18, with
    `test_audit_refuses_confirmation_without_validation`).
- **Raised and rejected:**
  - *Two units exceed five files* (audit, minor). Kept by the decision-maker's ruling: U1 has six files of which two are
    empty `__init__.py` and two are skeletons; U14 has six files of one-line edits.
- **Could not be checked by Codex:** runtime behaviour of code not yet written; migrations and the full test run (not
  executed, read-only).
