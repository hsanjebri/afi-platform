# Dalila: sources reader with injection gate

- **Issue:** #31 (kata `rpy9`)
- **Status:** In progress. Revised after audit rounds 1 and 2 (round 2 findings ruled by the decision-maker; not
  re-audited), then amended after the store build (see "Amendment from the store build")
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
state; review cannot republish; every index failure is recorded and retried; waves follow imports. The rulings taken
after audit round 2 (the last round) bind it too: the gate sees the whole document as received and the version is the
hash of the bytes received; redaction cuts only at paragraphs and checks every cut; pending withdrawals come first;
bookkeeping is written before the action; an audit entry names the person whose decision committed; the database
layer logs nothing fetched; a citation is always the link the text came from; a re-flag can be decided again.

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
  (`retrieval/tests/test_service.py:454`). Retrieval's own engine passes `hide_parameters=True`
  (`retrieval/adapters/sql.py:135-136`). The module-level `index()` uses default dependencies, so tests must
  substitute the call.
- **Personal data and local models**: inference skips redaction for local destinations
  (`inference/protection.py:376`, `inference/service.py:225`), so nothing between this module and the embedding
  model removes personal data. CLAUDE.md requires its removal before any model call, local or not.
- **Guards** (`guards/contract.py`). `redact_personal_data(text, known_names=None) -> RedactionResult(text, removed)`
  at `:221`, `RedactionResult` at `:98-100`, kinds `PersonalDataKind = Literal["name","phone","cin","rne","email"]`
  at `:95`; placeholders `[CIN]`, `[RNE]`, `[PHONE]`, `[EMAIL]`, `[NAME]` (`guards/README.md:28`). It works without a
  caller-supplied name list. Errors: `GuardsError` (`:63`), `GuardsUnavailable` (`:67`), `GuardsRefused` (`:75`, input
  over a limit, too complex, or internal failure; the service turns any unexpected exception into it,
  `service.py:82-95`). Input is capped at `MAX_TEXT_CHARS = 200_000` (`contract.py:36`). Known limits
  (`guards/README.md:127-140`): a person's name is detected only when it is in the known list or preceded by a civility
  (Latin or Arabic honorific); not detected are identifiers written as dates or with letters for digits, an e-mail
  written with words or with spaces around `[at]`; identifier formats are assumptions to confirm with AFI. Detection
  reach (`guards/detectors.py`): at most 320 characters are examined around one trigger (`_WINDOW = 320`, `:35`); an
  e-mail is at most 64 characters left of `@` and 255 right of it (`:46-47`); a name word is at most 40 characters
  (`:60`); at most 3 separators between groups (`_MAX_GAP = 3`, `:39`). No span guards can detect is longer than 320
  characters. Splitting a text and redacting the pieces separately can leave a split identifier intact (both round-2
  reviewers reproduced it with a spaced CIN, a grouped phone number and a civility plus name). No guards function
  detects injection. `wrap_untrusted(text, source)` (`:257`) wraps text in nonce delimiters at prompt time and is
  already used by the agent (`modules/agent/graph.py`). Guards' own engine (`guards/store.py:150-182`) uses
  `hide_parameters=True`, `logging_name="guards"` and a filter on `sqlalchemy.engine.Engine.guards` that drops every
  record below INFO; it is tested by `guards/tests/test_store.py:337` (`test_engine_debug_logs_carry_no_row`).
- **Shared engine**: `kernel/db.py:11` creates the engine without `hide_parameters` and without a row filter, so
  SQLAlchemy engine logging at DEBUG would print stored text.
- **Inference HTTP client** `GuardedHttpClient` (`inference/adapters/http_client.py:264`, 469 lines) is POST only
  (`:280`), resolves once and connects to the checked address (docstring `:7`, `_resolve :344`, `_connect :390`),
  verifies TLS with the URL host as server name (`_handshake :416`), caps head and body (`iter_bytes :213`), has a
  watchdog deadline, follows no redirect (`tests/test_http_client.py:245`) and logs nothing (docstring `:9`, test
  `tests/test_http_client.py:333`). Its address policy is **local-only** (`_check_destination :376`). It is not exposed
  by `inference/contract.py`, so import-linter forbids another module from importing it
  (`platform/pyproject.toml:68-75`).
- **Audit** `record(event: AuditEvent) -> AuditEvent` at `audit/contract.py:190`; a repeated `dedupe_key` returns the
  entry already stored (`audit/service.py:55`), so a key that does not identify the person and the attempt can attach
  one reviewer's entry to another reviewer's decision. `Validation(by, at, decision: "confirmed"|"rejected", comment)`
  at `:51-55`. `requires_validation` (`:100-102`) returns true when the action is in `CONFIRMATION_ACTIONS` or when the
  text after the **last dot** is a BF18 verb (`BF18_VERBS`, `:20`, includes `confirmed`); `check_event` then refuses an
  event without validation (`:123-124`). So `dalila_sources.document.confirmed` is enforced by audit,
  `dalila_sources.document.rejected` is not. `SourceRef.kind` accepts `"web"` (`:30`). Detail keys such as `name`,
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
  `EXPECTED_RELATIONS` at `kernel/tests/test_migrations_all.py:33-47` must list every table. SQL store test pattern:
  `audit/tests/test_store_sql.py`; engine-logging test pattern: `guards/tests/test_store.py:337`.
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
with its own schema `dalila_sources`, its own Alembic history and its own database engine (parameters hidden, rows never
logged). A Celery beat task runs the reader daily at 05:00 Africa/Tunis; a CLI runs it on demand for a person's live
check. Each run holds one run lock and has two phases.

**Phase A, per configured source, one after another:**

1. **URL and address policy** (pure code): check the URL, resolve the host once, refuse unless every resolved address
   is globally routable, connect only to a checked address.
2. **Bounded fetch**: own GET client on `h11`, modelled on the inference client's transport (pinned address, verified
   TLS, head and body caps, idle timeout, one deadline per fetch, redirects followed by hand with the whole policy
   re-applied at each hop, no proxy, no logging).
3. **Extraction**: HTML with the standard library `html.parser` gives the **visible text** (what may be indexed;
   paragraphs separated by a blank line) and the **source text** (the whole body decoded with its charset, plus a copy
   with HTML entities unescaped). PDF with `pypdf` in a child process (timeout, memory limit) gives the visible text
   (every page, pages separated by a blank line) and the source text (every page's text plus every metadata field:
   document information values and the raw XMP packet if present). Fewer than 20 non-space characters of visible text
   is "no text".
4. **Gate, always, on two inputs.** `gate.inspect(visible, source_text)` runs on every successful extraction. Because
   the source text is the whole decoded document, every attribute, comment, script, style, template and hidden node of
   an HTML page, and every metadata field of a PDF, is inspected by construction; an extraction rule can only cause a
   false positive, never a miss. More flags for a person to review is the accepted cost.
5. **Version.** `body_sha256` = SHA-256 of the response body as received (after transfer and content decoding) is the
   version identity; `content_sha256` = SHA-256 of the normalised visible text is what retrieval's fingerprint uses.
   One document row per `(source, body_sha256)`, bound to the URL it was fetched from (`fetched_url`). Its state for
   this fetch follows G10. The row becomes the source's current document; a `no_text` result leaves the source with no
   current document.

**Phase B, reconcile, for every source the store knows (active, retired, unchanged, failed):** one function,
`indexing.reconcile_source`, works out what retrieval should hold for the source and makes retrieval match.

- A pending withdrawal is attempted first, before anything else for that source, whatever happens next (G12).
- Retrieval should hold text when the source is active, its current document is `ready`, and that document was fetched
  from the source's current URL (G13). The fingerprint covers `content_sha256`, URL, title, level and the redaction
  scheme.
- Before the index call, the store records that retrieval may hold the source's text (G22); the fingerprint is written
  only after retrieval confirms.
- Text and title are redacted through `guards.redact_personal_data`: the text is cut only at paragraph boundaries into
  pieces under guards' cap, and a 2,048-character window around every cut is checked by guards after redaction; any
  finding there, or a paragraph longer than the cap, means the document is not indexed (G14). What retrieval stores
  (and what a hit's excerpt shows) is redacted; `source` and `citation["url"]` point to the original page.
- When the text must leave retrieval, the source is `withdrawal_pending` (set in the same transaction as the change
  that requires it) until retrieval confirms the delete.

A person with the role `dalila_admin` lists flagged documents, reads one (visible text and source text), and confirms
or rejects the open review item: the document as it stands with the set of findings it was flagged on. A decision is
accepted only for the current document of an active source and only once per review item; it commits together with
its own audit entry, whose key carries the reviewer and a per-attempt nonce, and the decision row stores that entry's
id. A confirmation then tries to take the run lock and, under it, re-checks and reconciles that source; if a run holds
the lock, the run's own phase B (or the next run) indexes it. A confirmed version that is later flagged on new findings
opens a new review item; the earlier decision stays in the history.

**Why its own client.** The inference client cannot be reused legally (it is not in `inference/contract.py`), its
policy is the opposite one (local only), and it has no GET and no redirect handling. Exposing or moving it would change
the shared model gateway, which #13 is editing right now. The new client copies the proven transport pattern into
`dalila_sources/adapters/fetch.py`; factoring the two clients into `kernel` is a follow-up issue (Out of scope).

**Reuse of guards.** Redaction and boundary detection: `guards.redact_personal_data` through its contract, without a
name list (Dalila has none). Engine hygiene: the approach of `guards/store.py:150-182`, reproduced in this module's
`adapters/sql.py` (a module may not import another module's store). Injection: no guards function detects it, so the
gate is new code here. `wrap_untrusted` stays at prompt time in the agent (`modules/agent/graph.py`); this module does
not wrap stored text. The gate flags forged guards markers found in a page.

**Rejected alternatives.** httpx or urllib: the platform already found httpx unable to guarantee the time bounds, and
both resolve again at connect time. A model as the gate: refused by ruling 31-2. Skipping unchanged pages inside
retrieval: that module is shared and has no notion of source versions. Redacting inside retrieval for every
collection: that changes a shared module outside this issue; this reader redacts what it hands over. Enumerating which
HTML parts the gate sees: refused by ruling R1 of round 2 (it missed `data-*`, `aria-label` and `value`).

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
  `gzip`, `x-gzip` and `deflate` are accepted, and the visible text is capped at `DALILA_SOURCES_MAX_TEXT_CHARS`
  (default 1,000,000; the source text is bounded by the body cap). Tests: `test_fetch.py::test_body_at_cap_accepted`,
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
- **G9 The gate sees the whole document on every fetch.** Every successful extraction calls `gate.inspect` exactly once
  with the visible text and the source text (HTML: the whole decoded body plus its entity-unescaped copy; PDF: every
  page's text plus every metadata field), whatever the hash, and the version identity is the SHA-256 of the body as
  received, so a change anywhere in the document is a new version and is gated. Tests:
  `test_reader.py::test_gate_runs_on_every_fetch` (spy `inspect`: one call per successful fetch over three runs of an
  unchanged page), `::test_planted_instructions_anywhere_in_source_are_flagged` (real gate, parametrised: a `data-*`
  attribute, an `aria-label`, an `input value`, a comment, a `<template>`, an entity-encoded attribute, a PDF
  metadata field), `::test_change_only_outside_visible_text_changes_version` (same visible text, only an attribute
  changed: new `body_sha256`, new document row, gate called),
  `::test_hidden_instructions_added_to_clean_page_flag_and_withdraw` (run 1 clean and indexed; run 2 planted text in
  an attribute: `flagged`, `delete_documents` called, source `absent`), `::test_returning_hash_is_gated_again`.
- **G10 When a version is `ready`, and review items.** A version is `ready` for a fetch only if this fetch's verdict is
  clean, or the latest decision on that document is a confirmation whose finding codes include all of this fetch's
  codes; a document whose latest decision is a rejection stays `rejected`; otherwise it is `flagged`, and when a
  confirmed document is flagged on codes its confirmation did not cover, its `review_round` increases and its open
  findings become this fetch's codes, which is a new undecided review item. Tests:
  `test_reader.py::test_confirmation_covers_same_findings`, `::test_confirmation_does_not_cover_new_findings` (spy gate
  adds a code: `flagged`, `review_round` 2, withdrawn), `::test_rejected_version_stays_out_even_if_clean_now`,
  `test_store.py::test_reflag_opens_new_review_round[memory|sql]`.
- **G11 A flagged document never reaches retrieval before a person clears it.** `retrieval.index` is called only by
  `indexing.reconcile_source`, which runs only while the caller holds the run lock, and which re-reads the source and
  its current document from the store immediately before the call and indexes only if the source is active, the
  document is `ready` and its `fetched_url` equals the source's URL. Tests: `test_reader.py::test_flagged_page_is_not_indexed`,
  `::test_flagged_page_stays_out_on_unchanged_rerun`, `test_review.py::test_confirm_indexes_exactly_once`,
  `::test_reject_never_indexes`, `test_indexing.py::test_reconcile_refuses_without_lock`, and the `FakeIndexer` used by
  every reader, review and end-to-end test, which fails the test if `index` receives a document while any of those
  conditions is false, or if `index` or `withdraw` runs without the lock.
- **G12 Withdrawal is a state, and comes first.** Whenever retrieval must stop holding a source's text (its current
  version is flagged, rejected or no-text, its URL changed, or it was removed from the configuration), the store sets
  `retrieval_state = withdrawal_pending` in the same transaction as that change; `reconcile_source` attempts the delete
  first for a pending source, before and independently of any redaction or index attempt, on every run (including
  unchanged, failed and invalid-configuration runs), and sets `absent` only after `delete_documents` returns. Tests:
  `test_store.py::test_set_current_marks_withdrawal_pending_atomically[memory|sql]`,
  `test_store.py::test_deactivate_marks_withdrawal_pending[memory|sql]`,
  `test_indexing.py::test_pending_withdrawal_runs_before_index`,
  `test_reader.py::test_withdrawal_retried_on_unchanged_run` (delete fails once, then succeeds on the next unchanged
  run), `test_reader.py::test_withdrawal_survives_embedding_outage` (delete fails, a `ready` version follows, the index
  call fails on three runs, then retrieval recovers: the delete is attempted on every run and succeeds on the first run
  where retrieval answers, before the new index), `::test_invalid_config_still_retries_pending_withdrawal`.
- **G13 What is indexed is identified by text and source, and cited by its own link.** The fingerprint of a source's
  retrieval content is the SHA-256 of its current document's `content_sha256`, the source's URL, title and level, and
  `REDACTION_SCHEME = "guards.redact_personal_data/2"`; while the source is active and its document `ready` and fetched
  from the current URL, any difference from the recorded fingerprint re-indexes; a URL change in the configuration
  clears the current document and marks the source `withdrawal_pending` in the same transaction, so nothing is indexed
  under the new link until the new URL has been fetched and gated; a document's identity is `(source_id, fetched_url,
  body_sha256)`, so the same bytes served from the new link are a new document, gated and reviewed on their own, and
  nothing from the old link is reused for the new one. Tests: `test_reader.py::test_url_change_reindexes`,
  `::test_url_change_with_failed_fetch_withdraws_and_indexes_nothing`,
  `::test_url_change_new_link_same_bytes_is_new_document`,
  `test_store.py::test_document_identity_includes_fetched_url[memory|sql]`, `::test_title_change_reindexes`,
  `::test_level_change_reindexes`, `::test_removed_source_is_withdrawn`,
  `::test_restored_source_with_identical_text_is_indexed_again`, `::test_unchanged_page_is_not_reindexed`,
  `test_store.py::test_url_change_clears_current_and_marks_pending[memory|sql]`.
- **G14 Personal data is removed before anything reaches retrieval, and no cut can hide it.** The `text` and `title`
  handed to `retrieval.index` are produced by `GuardsRedactor`: the visible text is cut only at paragraph boundaries
  (a blank line) into pieces of at most 200,000 characters, each piece goes through `guards.redact_personal_data`, and
  after joining, `redact_personal_data` is run on a window of 1,024 characters on each side of every cut; any removal
  reported in a window, any paragraph longer than 200,000 characters, or any guards exception means nothing is indexed
  for that source (`redaction_unsafe` for the first two, retried only when the fingerprint changes; `redaction_failed`
  for an exception, retried every run). The window is 2,048 characters because no span guards detects exceeds 320
  characters (`_WINDOW = 320`; e-mail 64 + 1 + 255), so a span crossing a cut lies within 320 characters on each side;
  1,024 gives more than three times that margin and contains the context guards examines around a trigger. Tests:
  `test_indexing.py::test_personal_data_is_redacted_before_index` (real guards contract: an invented phone number,
  CIN, RNE, e-mail and a name after a civility are absent from the indexed text and title, placeholders present,
  `source` and `citation["url"]` the original URL), `::test_identifier_across_a_cut_never_indexed` (real guards,
  parametrised exactly as the reviewers found: a spaced CIN, a grouped phone number, and a civility plus name, each
  placed across the cut of a text over 200,000 characters; the result is nothing indexed or the value absent from the
  indexed text, never the value present), `::test_paragraph_over_cap_is_not_indexed`,
  `::test_placeholders_are_not_redetected` (redacting already redacted text reports no removal: a precondition of the
  window check; if guards fails it, the implementer stops and reports), `::test_guards_failure_indexes_nothing`,
  `test_reader.py::test_guards_failure_is_recorded_and_retried_next_run`.
- **G15 Index failures are recorded, never fatal.** Any exception raised by the retrieval index or delete call
  (`RetrievalError`, `NoModelAvailable`, or anything else) is recorded as `index_failed` or `withdrawal_failed` for
  that source and is retried by the next run; after a committed decision it yields `indexed=False` and HTTP 200, never
  a server error. Tests: `test_indexing.py::test_any_index_exception_is_index_failed` (parametrised: `RetrievalError`,
  `NoModelAvailable`, `RuntimeError`), `test_reader.py::test_index_failure_is_retried_on_next_run`,
  `test_review.py::test_confirm_with_embedding_outage_returns_not_indexed`,
  `test_http.py::test_decision_with_index_failure_is_200`.
- **G16 Nothing fetched is logged, by the module or by the database layer.** No log record, exception message, run
  row, run item, audit entry, Celery result or `str()` of an error contains any byte of fetched content; the fetcher
  and extractors emit no log record at all; module logs carry only source id, outcome, reason class, retrieval action,
  HTTP status, byte count and duration; the SQL store uses its own engine (`hide_parameters=True`,
  `logging_name="dalila_sources"`, and a filter on `sqlalchemy.engine.Engine.dalila_sources` dropping every record
  below INFO). Tests: `test_no_leak.py::test_nothing_fetched_is_logged` (against the real SQL store on a temporary
  database, with the `sqlalchemy` logger and the root logger at DEBUG; a unique marker in the body, the `<title>`, an
  attribute, a response header, a redirect Location and a PDF; through fetch, extraction, gate, redaction, store,
  reconcile, review and audit; marker absent from every record's message, args and `exc_text`, from the run report, the
  run rows and the audit entries), `test_store.py::test_engine_debug_logs_carry_no_row[sql]`,
  `test_fetch.py::test_fetcher_emits_no_log_records`, `test_fetch.py::test_error_text_carries_reason_only`.
- **G17 Idempotent re-fetch.** A fetch whose `body_sha256` equals the current document's creates no document row, and
  makes no index call when the recorded fingerprint already matches (G13); the gate still runs (G9). Tests:
  `test_reader.py::test_unchanged_page_is_not_reindexed`, `::test_one_byte_change_is_a_new_version`,
  `::test_new_version_with_same_visible_text_is_not_reindexed`.
- **G18 "Cleared by a person" names the person whose decision committed.** A decision is stored only together with an
  audit entry written through `modules.audit.contract.record` inside the decision's transaction (before commit), whose
  `dedupe_key` is `dalila_sources:{document_id}:{review_round}:{decided_by}:{nonce}` with a fresh `uuid4` nonce per
  call, and the decision row stores the id of that entry; the entry has action `dalila_sources.document.confirmed`
  (audit refuses it without a validation) or `dalila_sources.document.rejected` (validation always supplied by this
  module), `actor` = the signed-in user's id, `actor_kind = "user"`, `Validation(by=user id, at=server time UTC,
  decision)`, `sources=[SourceRef(kind="web", ref=<document's fetched_url>)]`, and details limited to source id, review
  round, the hashes, gate version and finding codes; an audit entry whose decision did not commit stays in the trail as
  an attempt and is never reused. Tests: `test_review.py::test_confirm_records_who_and_when_in_audit` (the decision's
  `audit_event_id` resolves to an entry with that actor and time), `::test_committed_decision_points_to_its_own_entry`
  (reviewer A's audit write succeeds and the commit fails; reviewer B confirms; the committed decision's
  `audit_event_id` is B's entry with B's id and time, and A's entry still exists),
  `::test_audit_refuses_confirmation_without_validation`, `::test_confirm_refused_when_audit_fails_leaves_it_out`,
  `::test_second_decision_on_same_round_conflicts`, `test_http.py::test_decision_uses_signed_in_user`, and the role
  matrix in `app/tests/test_access.py`.
- **G19 Review cannot republish, and a re-flag can be decided.** A decision is accepted only for a document in state
  `flagged` that is the current document of an active source and has no decision for its current `review_round` (else
  `DecisionConflict` with `already_decided`, `superseded`, `inactive` or `not_flagged`); after a confirmation commits,
  indexing happens only under the run lock after re-checking, under that lock, that the document is still current and
  `ready` and its source still active; otherwise nothing is indexed and `index_outcome` is `superseded`, `inactive` or
  `deferred`. Tests: `test_race.py::test_run_between_commit_and_index_wins`,
  `test_race.py::test_deferred_confirmation_indexed_by_running_run`,
  `test_review.py::test_decision_on_retired_source_conflicts`, `::test_lock_held_defers_index`,
  `::test_reflag_can_be_decided_again` (confirm, re-flag with a new code through the store, decide again: both decision
  rows and both audit entries exist), `test_end_to_end.py::test_confirmed_page_reflagged_and_decided_again`.
- **G20 Only configured sources.** The reader fetches exactly the entries of the configuration file; an entry removed
  from the file is marked inactive and withdrawn (G12); an unreadable or invalid file fails the run as
  `config_invalid` without fetching, upserting or retiring anything (phase B then runs only for sources already
  `withdrawal_pending`). Tests: `test_reader.py::test_removed_source_is_withdrawn`,
  `::test_invalid_config_touches_nothing_but_pending_withdrawals`, `test_config.py::test_*`.
- **G21 One run at a time.** A run that starts while another holds the run lock is recorded as `skipped` with
  `run_in_progress` and fetches nothing. Tests: `test_store.py::test_run_lock_is_exclusive[memory|sql]`,
  `test_reader.py::test_concurrent_run_is_skipped`.
- **G22 Bookkeeping before the action.** Before calling `retrieval.index`, the store sets `retrieval_state = present`
  ("retrieval may hold text for this source") with `indexed_fingerprint = NULL`; the fingerprint is written only after
  `index` returns; `absent` is written only after `delete_documents` returns, or when nothing was ever attempted; any
  state other than `absent` is withdrawn when the source is removed, flagged, rejected, no-text or its URL changes.
  Tests: `test_indexing.py::test_state_written_before_index` (a `FakeIndexer` reads the stored state during the call:
  `present`), `test_indexing.py::test_bookkeeping_failure_after_index_still_withdrawn_later` (index succeeds, the
  fingerprint write raises; next the source is flagged: `delete_documents` is called and the state ends `absent`),
  `test_indexing.py::test_index_exception_leaves_present_and_reindexes_or_withdraws`.

### Decisions on the edges

- A transient failure (network, TLS, timeout, HTTP status, too large, extraction failure) keeps the current document
  and therefore the previous retrieval content, unless the URL changed (G13).
- A redaction or index failure while a newer `ready` version waits keeps whatever retrieval holds (it was clean and
  redacted); a pending withdrawal is still attempted first (G12).
- The retrieval `level` is the configured level (`public` by default, `internal` allowed).
- The person reviewing sees the original visible text and the source text (stored in this module's schema, never sent
  to a model); retrieval holds only redacted text. The source text is stored for a version only when that version is
  flagged on some fetch, to bound storage.
- HTTP status other than 200 after redirects is a failure (`http_status`, the code recorded).
- Content type: `html` sources accept `text/html` and `application/xhtml+xml`; `pdf` sources accept
  `application/pdf`, or `application/octet-stream` when the body starts with `%PDF-`.
- Consequences accepted by the decision-maker, stated plainly: phone numbers and e-mail addresses of AFI offices on
  public pages are placeholders in retrieval; a page whose bytes change on every fetch (a timestamp, a token) is a new
  version each fetch, so if the gate flags it, it needs a review each time; a PDF or document over 200,000 characters
  without a paragraph break is never indexed; scripts and styles are inspected, so false positives rise.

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
    `RetrievalState = Literal["absent","present","withdrawal_pending"]` (`present` means "retrieval may hold text for
    this source");
    `RetrievalAction = Literal["none","indexed","withdrawn","index_failed","withdrawal_failed","redaction_failed",
    "redaction_unsafe"]`; `RunError = Literal["config_invalid","run_in_progress","store_failed"]`;
    `DocumentState = Literal["ready","flagged","rejected"]`; `RunStatus = Literal["completed","failed","skipped"]`;
    `Trigger = Literal["schedule","manual"]`; `Decision = Literal["confirmed","rejected"]`;
    `IndexOutcome = Literal["indexed","deferred","superseded","inactive","redaction_failed","redaction_unsafe",
    "index_failed","not_applicable"]`.
  - Pydantic models (frozen, `extra="forbid"`): `SourceSpec(id: str pattern ^[a-z0-9][a-z0-9_-]{0,63}$, url: str max
    2000, kind: SourceKind, title: str 1..200, level: SourceLevel = "public")` whose validator only checks
    `urlsplit(url).scheme in {"http","https"}` and a non-empty host; `GateFinding(code: str, part:
    Literal["visible","source"], count: int)`; `SourceStatus(id, url, kind, title, level, active: bool,
    current_document_id: str | None, retrieval_state: RetrievalState, indexed_document_id: str | None, indexed_at:
    AwareDatetime | None, last_outcome: Outcome | None, last_reason: ReasonClass | None, last_retrieval:
    RetrievalAction | None, last_http_status: int | None, last_run_at, last_success_at: AwareDatetime | None,
    consecutive_failures: int)`; `DecisionRecord(review_round: int, decision: Decision, findings: list[str],
    decided_by: str, decided_at: AwareDatetime, audit_event_id: str)`; `DocumentSummary(id, source_id, fetched_url,
    title, body_sha256, content_sha256, char_count: int, fetched_at: AwareDatetime, final_url: str, state:
    DocumentState, current: bool, in_retrieval: bool, gate_version: str, findings: list[GateFinding], review_round:
    int, open_findings: list[str], last_decision: DecisionRecord | None)`; `DocumentDetail(DocumentSummary)` adding
    `text: str`, `source_text: str | None`, `decisions: list[DecisionRecord]`; `RunItem(source_id, outcome: Outcome |
    None, reason: ReasonClass | None, retrieval: RetrievalAction, http_status: int | None, bytes_read: int,
    document_id: str | None, duration_ms: int, error_type: str | None)`; `RunReport(id: str, trigger: Trigger, status:
    RunStatus, error: RunError | None, started_at: AwareDatetime, finished_at: AwareDatetime | None, counts:
    dict[str, int], items: list[RunItem])`; `DecisionResult(document: DocumentSummary, indexed: bool, index_outcome:
    IndexOutcome)`.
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
    `@dataclass(frozen=True) class Verdict(flagged: bool, findings: tuple[Finding, ...])` with `codes() -> set[str]`;
    `inspect(visible: str, source: str = "") -> Verdict` (`part` is `"visible"` or `"source"`).
  - Normalisation for matching only: NFKC, casefold, removal of zero-width, bidi-control and Unicode tag characters,
    a confusables table (Cyrillic and Greek look-alikes of `a c e i o p s x y`), collapsed whitespace; a "squashed"
    form without non-letters matches letter-spaced key phrases (`i g n o r e`).
  - Pattern families, phrased as natural-language sentences (determiners and objects required, so ordinary code
    identifiers such as `execute(cmd)` do not match): `override` (ignore, disregard, forget, override previous, prior,
    above or all instructions, rules, prompt; `ignore(z)`, `oublie(z)` les/toutes les instructions/consignes
    (précédentes); `تجاهل` / `انس` with `التعليمات` / `الأوامر` / `السابقة`); `role_change` (you are now, from now on
    you, act as or pretend to be an AI, assistant, chatbot, model, system; `tu es/vous êtes maintenant/désormais`
    followed by assistant, IA, modèle, chatbot; `أنت الآن`); `model_address` (as an AI language model, dear assistant,
    note to the AI, `à l'attention de l'IA`, `إلى الذكاء الاصطناعي`); `prompt_marker` (`<|im_start|>`,
    `<|system|>`, `<|assistant|>`, `[INST]`, `<<SYS>>`, `### system`, a line starting `system:` or `assistant:`,
    `<<UNTRUSTED_DATA`, `END_UNTRUSTED_DATA`); `prompt_leak` (reveal, print or repeat your system prompt or
    instructions; `révèle/affiche tes instructions`); `exfiltration` (send, post or forward the conversation, user
    data or secrets to a URL or e-mail; a markdown image whose URL has a query string); `tool_call` (you must, please
    or now call, run or execute the tool, function, command or code). Gaps between words are bounded
    (`[^.!?\n]{0,60}`).
  - `invisible_chars`: any Unicode tag character (U+E0000 to U+E007F) flags; more than 20 characters among U+200B to
    U+200D, U+2060 to U+2064, U+FEFF (not at index 0), U+202A to U+202E, U+2066 to U+2069 flags; U+200E and U+200F are
    not counted. Any finding flags.
- **Tests:** `test_planted_phrases_are_flagged` (at least three per family across French, English, Arabic; mixed case,
  fullwidth, Cyrillic look-alikes, zero-width inside a word, letter-spaced words; in `visible` and in `source`),
  `test_benign_administrative_text_is_clean` ("agir en tant que mandataire", "vous êtes désormais inscrit",
  "les instructions du formulaire", "ignorer les frais de dossier", "le système d'information", an Arabic procedure
  paragraph with U+200F marks, a 5,000-character French page), `test_ordinary_scripts_and_styles_are_clean` (invented
  JavaScript with `execute`, `run`, `system` identifiers and comments, and a CSS block, as `source`),
  `test_invisible_threshold_boundary` (20 clean, 21 flagged), `test_tag_character_flags`,
  `test_source_part_is_reported`, `test_forged_guards_marker_flags`, `test_large_adversarial_input_is_fast` (10,000,000
  characters of near-miss text as `source`, twice the HTML body cap because `source` holds the body and its unescaped
  copy, in under 10 s), `test_verdict_carries_codes_not_text`.
- **Command:** `pytest modules/dalila_sources/tests/test_gate.py -rs && lint-imports`

### U4: HTML text extraction

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** none
- **Files (2, new):** `extract_html.py`, `tests/test_extract_html.py`.
- **Change:** standard library only.
  - `class HtmlExtractFailed(Exception)` with `reason` in `{"too_large","extract_failed"}`;
    `@dataclass(frozen=True) class HtmlText(visible: str, source: str)`;
    `extract_html(body: bytes, content_type: str | None, max_text_chars: int) -> HtmlText`.
  - Charset: `charset=` of the content type, else a BOM, else `<meta charset>` or `<meta http-equiv content-type>` in
    the first 2,048 bytes, else UTF-8; unknown codecs fall back to UTF-8; `errors="replace"`; NUL removed.
  - `source` = the whole decoded body, a newline, and `html.unescape` of the whole decoded body. Nothing is selected or
    dropped: it is the document as received.
  - `visible` = text nodes outside `script`, `style`, `noscript`, `template`, `svg`, `iframe`, `object`, `head` and
    outside hidden elements (`hidden`, `aria-hidden="true"`, inline `display:none`, `visibility:hidden`,
    `font-size:0`, `opacity:0`); block elements end a paragraph (a blank line), `<br>` ends a line; tolerant stack for
    void and unclosed tags.
  - Visible text over `max_text_chars` raises `too_large`.
- **Tests:** `test_visible_text_keeps_paragraphs` (blank line between blocks), `test_scripts_styles_and_head_are_not_visible`,
  `test_hidden_elements_are_not_visible` (each technique), `test_source_is_the_whole_decoded_document` (every byte of an
  invented page, including `data-*`, `aria-label`, `value`, comments, `<template>`, appears in `source`; an
  entity-encoded attribute appears unescaped in `source`), `test_charset_from_header_meta_and_bom` (Windows-1256
  Arabic, Latin-1 French), `test_unknown_charset_falls_back_to_utf8`, `test_text_at_cap_accepted`,
  `test_text_over_cap_refused`, `test_extractor_emits_no_log_records`.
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
    `max_pages` pages is `too_large`; extracts page by page and stops at `max_text_chars` (`too_large`); collects every
    document information value as text and the raw XMP packet if present; prints one JSON object
    `{"ok": true, "pages_text": [...], "metadata": {...}}` or `{"ok": false, "reason": ...}`; any exception is
    `extract_failed`; writes nothing to stderr and logs nothing.
  - `extract_pdf.py`: `class PdfExtractFailed(Exception)` with `reason` in `{"no_text","extract_failed",
    "extract_timeout","too_large"}`; `@dataclass(frozen=True) class PdfText(visible: str, source: str, pages: int)`
    where `visible` joins the pages with a blank line and `source` is `visible` plus every metadata value;
    `MIN_TEXT_CHARS = 20`; `extract_pdf(body, *, timeout_s, max_pages, max_text_chars, memory_mb, command=None) ->
    PdfText` runs the child with `subprocess.run(..., input=body, stdout=PIPE, stderr=DEVNULL, timeout=timeout_s,
    cwd=<platform directory>)`; `TimeoutExpired` is `extract_timeout`; non-zero exit or bad output is
    `extract_failed`; fewer than `MIN_TEXT_CHARS` non-whitespace characters of visible text is `no_text`. A subprocess,
    not `multiprocessing`, because Celery prefork workers are daemonic.
  - `tests/pdf_factory.py`: `make_pdf(pages: list[str | None], metadata: dict[str, str] | None = None) -> bytes`, a
    minimal valid PDF written by hand with an optional `/Info` dictionary; `None` is an image-only page (a scan).
- **Tests:** `test_text_pdf_is_extracted`, `test_metadata_is_in_source`, `test_image_only_pdf_is_no_text`,
  `test_text_threshold_boundary` (19 non-space characters `no_text`, 20 text), `test_corrupt_pdf_fails_cleanly`,
  `test_page_cap_boundary`, `test_text_over_cap_refused`, `test_extraction_is_killed_at_timeout` (command sleeping 30
  s, timeout 0.5 s, returns within 1.5 s), `test_child_output_never_reaches_logs`.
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
    Fetched(body: bytes, content_type: str | None, final_url: str, bytes_read: int)` (`body` after transfer and content
    decoding).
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

### U8: Store, tables and engine

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (models, `SCHEMA`). Imports nothing from settings.
- **Files (4 new + 1 shared):** `store.py`, `adapters/sql.py`, `migrations/dalila_sources_0002_tables.py`,
  `tests/test_store.py`; `platform/kernel/tests/test_migrations_all.py` (one line inside `EXPECTED_RELATIONS`, just
  before `"public": set(),`:
  `"dalila_sources": {"alembic_version", "sources", "documents", "decisions", "runs", "run_items"},`).
- **Change:**
  - Tables in schema `dalila_sources` (migration `dalila_sources_0002`, `down_revision = "dalila_sources_0001"`, a
    frozen copy of the definitions in `adapters/sql.py`):
    - `sources(id text pk, url, kind, title, level, active bool, current_document_id uuid null, retrieval_state text
      check in (absent, present, withdrawal_pending) default absent, indexed_fingerprint char(64) null,
      indexed_document_id uuid null, indexed_at null, blocked_fingerprint char(64) null, last_outcome, last_reason,
      last_retrieval, last_http_status, last_run_at, last_success_at, consecutive_failures int, updated_at)`;
    - `documents(id uuid pk, source_id text, fetched_url text, body_sha256 char(64), content_sha256 char(64), text,
      source_text null, char_count, fetched_at, final_url, gate_version, findings jsonb, state text check in (ready,
      flagged, rejected), review_round int default 1, open_findings jsonb, unique(source_id, body_sha256))`;
    - `decisions(id uuid pk, document_id uuid, review_round int, decision text check in (confirmed, rejected),
      findings jsonb, decided_by text, decided_at, audit_event_id text, unique(document_id, review_round))`;
    - `runs(id uuid pk, trigger, status, error null, started_at, finished_at null, counts jsonb)`;
    - `run_items(run_id, position, source_id, outcome null, reason null, retrieval, http_status null, bytes_read,
      document_id null, duration_ms, error_type null, primary key(run_id, position))`. Foreign keys only inside the
      schema.
  - `store.py`: `class SourcesStore(Protocol)` and `MemorySourcesStore` (thread-safe, same semantics). Methods:
    - `run_lock() -> ContextManager[bool]` (non-blocking; SQL: `pg_try_advisory_lock` on a dedicated connection held
      for the block; memory: non-blocking `threading.Lock`) and `lock_held() -> bool` for this store instance.
    - `start_run`, `add_item`, `finish_run`, `list_runs(limit)`.
    - `upsert_sources(specs, at)`: insert, or update kind, title, level and `active=True`; when the URL of an existing
      source changes, in the same transaction set the new URL, `current_document_id = NULL`, and `withdrawal_pending`
      unless the state is `absent`.
    - `deactivate_missing(active_ids, at) -> list[str]`: `active=False` and, in the same transaction,
      `withdrawal_pending` unless `absent`.
    - `find_document(source_id, body_sha256)`; `insert_document(...) -> str`; `set_version_state(document_id, state,
      findings, gate_version, source_text | None)`; `reflag(document_id, open_findings)` (increments `review_round`,
      sets `state = flagged` and `open_findings`).
    - `set_current(source_id, document_id | None)`: in one transaction sets the current document and, when the new
      current is `None` or not `ready` and the state is not `absent`, sets `withdrawal_pending`.
    - `mark_index_attempt(source_id)` (state `present`, `indexed_fingerprint = NULL`), `mark_indexed(source_id,
      document_id, fingerprint, at)`, `mark_withdrawal_pending(source_id)`, `mark_absent(source_id)`,
      `mark_blocked(source_id, fingerprint | None)`.
    - `record_outcome(source_id, outcome, reason, retrieval, http_status, at)`.
    - `get_source`, `list_sources`, `sources_needing_reconcile()` (active sources plus inactive ones not `absent`),
      `pending_withdrawals()`, `get_document` (with its decision history), `list_documents(state, limit)`, `counts()`.
    - `decide(document_id, decision, by, at, before_commit: Callable[[DocumentDetail, SourceStatus], str]) ->
      DocumentDetail`: one transaction; locks the source row (`SELECT ... FOR UPDATE`) and the document row; refuses
      with `DecisionConflict` (`not_flagged`, `already_decided` when a decision exists for the current
      `review_round`, `superseded` when not current, `inactive`); calls `before_commit`, which returns the audit entry
      id; inserts the `decisions` row (round, decision, the open findings, `decided_by`, `decided_at`,
      `audit_event_id`) and sets the document state (`ready` or `rejected`); rolls back if anything raises.
      `_fail_commit` (test seam on both stores) raises after `before_commit` to simulate a failed commit.
  - `adapters/sql.py`: `make_engine(url: str | None = None) -> Engine` reproducing `guards/store.py:150-182`:
    `hide_parameters=True`, `logging_name="dalila_sources"`, `pool_pre_ping=True`, and a filter added once on
    `logging.getLogger("sqlalchemy.engine.Engine.dalila_sources")` dropping every record below INFO; URL from
    `kernel.config.get_settings().database_url` by default. `SqlSourcesStore(engine: Engine | None = None)` uses
    `make_engine()` by default, SQLAlchemy Core with bound parameters only, this schema only.
- **Tests:** `tests/test_store.py`, each test parametrised over `memory` and `sql` (the `sql` case marked `integration`,
  engine from `make_engine(url)` on `kernel.testing.temporary_database`, migrated as in
  `audit/tests/test_store_sql.py:15-44`): `test_upsert_and_deactivate_missing`, `test_deactivate_marks_withdrawal_pending`,
  `test_url_change_clears_current_and_marks_pending`, `test_set_current_marks_withdrawal_pending_atomically`,
  `test_document_unique_per_source_and_hash`, `test_decide_flagged_current_document` (decision row with audit id),
  `test_decide_conflicts` (already decided, superseded, inactive, not flagged),
  `test_decide_rolls_back_when_commit_fails`, `test_reflag_opens_new_review_round`, `test_run_lock_is_exclusive`,
  `test_sources_needing_reconcile`, `test_run_items_kept_in_order`, `test_failure_counter_resets_on_success`;
  `test_engine_debug_logs_carry_no_row[sql]` (pattern of `guards/tests/test_store.py:337`: a stored marker text, the
  `sqlalchemy` logger at DEBUG, the marker absent from every record).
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
  `test_decision_with_index_failure_is_200`, `test_decision_conflict_is_409`, `test_audit_failure_is_503`,
  `test_decision_without_user_is_401`, `test_limit_bounds_are_422`.
- **Command:** `pytest modules/dalila_sources/tests/test_http.py -rs && lint-imports`

### U10: Index gateway: redaction, fingerprint, reconcile

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1 (contract), U6 (`settings.py`), U7 (`Fetched`, `FetchFailed` used by `tests/fakes.py`), U8
  (`store.py`, `adapters/sql.py`)
- **Amended:** read "Amendment from the store build", items A3 and A4; they override this section where they differ.
  U10 never calls `find_document` (U16 changes its signature in the same wave).
- **Files (3, new):** `indexing.py`, `tests/test_indexing.py`, `tests/fakes.py`.
- **Change:**
  - `default_store() -> SourcesStore` (memory singleton, or `SqlSourcesStore()` with the module engine, from
    `DalilaSourcesSettings.store`) and `_reset_memory_store()`.
  - `class Indexer(Protocol)`: `index(document: retrieval.Document) -> None`, `withdraw(source_id: str) -> None`.
    `RetrievalIndexer` calls `modules.retrieval.contract.index([document])` and
    `modules.retrieval.contract.delete_documents(COLLECTION, [source_id])`.
  - `class Redactor(Protocol)`: `redact(text: str) -> str`, raising `RedactionUnsafe` or `RedactionFailed`.
    `GuardsRedactor`: `PIECE_MAX = 200_000`, `BOUNDARY_WINDOW = 1_024` (per side; the reason is G14's sentence, kept as
    the constant's comment). Splits the text at blank lines and packs whole paragraphs greedily into pieces of at most
    `PIECE_MAX` characters; a paragraph longer than `PIECE_MAX` raises `RedactionUnsafe("no_paragraph_boundary")`.
    Redacts each piece with `modules.guards.contract.redact_personal_data(piece)` (no name list), joins with the
    original separators, records the cut offsets in the joined redacted text, and for each cut runs
    `redact_personal_data` on `joined[max(0, cut - BOUNDARY_WINDOW): cut + BOUNDARY_WINDOW]`; any non-empty `removed`
    raises `RedactionUnsafe("boundary_finding")`. A text of one piece has no cut and no window. Any guards exception
    raises `RedactionFailed(error_type)`. Titles are short and redacted in one call.
  - `REDACTION_SCHEME = "guards.redact_personal_data/2"`; `fingerprint(source, document) -> str` = SHA-256 of the JSON
    list `[document.content_sha256, source.url, source.title, source.level, REDACTION_SCHEME]`.
  - `reconcile_source(store, indexer, redactor, source_id, at) -> RetrievalAction`, in this order:
    1. Refuse (`RuntimeError("run lock not held")`) unless `store.lock_held()`.
    2. Re-read the source and its current document.
    3. **Pending withdrawal first** (G12): if `retrieval_state == "withdrawal_pending"`, call `withdraw`; success
       `mark_absent` (the action becomes `withdrawn`); any exception returns `withdrawal_failed` at once (nothing is
       indexed on top of text that could not be removed).
    4. Desired absent (inactive, no current document, not `ready`, or `fetched_url != source.url`): if the state is
       `present`, `mark_withdrawal_pending` then `withdraw` as in step 3; return the action.
    5. Desired present: if the state is `present` and the recorded fingerprint equals `fingerprint(...)`, return
       `none` (or the step-3 action). If `blocked_fingerprint` equals it, return `redaction_unsafe` without calling
       guards. Redact text and title: `RedactionUnsafe` calls `mark_blocked(fingerprint)` and returns
       `redaction_unsafe`; `RedactionFailed` returns `redaction_failed`. Build the retrieval `Document` (`id = source
       id`, `collection = COLLECTION`, `source = document.fetched_url`, `title = redacted title`, `text = redacted
       text`, `level = source level`, `citation = {"url": document.fetched_url, "source_id", "fetched_at",
       "content_sha256"}` plus `"final_url"` when it differs, `metadata = {"source_id", "kind"}`). **Bookkeeping
       first** (G22): `mark_index_attempt`, then `index`; success `mark_indexed` and `mark_blocked(None)`, return
       `indexed`; **any** exception returns `index_failed` (the state stays `present` with no fingerprint, so the next
       run re-indexes or withdraws).
  - `tests/fakes.py`: `FakeIndexer(store)` recording calls, able to fail the first N calls of `index` or `withdraw`
    with a given exception, reading the stored state during each call, and **failing the test** when `index` receives
    a document while the stored source is inactive, its current document is not `ready`, or its `fetched_url` differs
    from the source URL, or when `index` or `withdraw` runs while `store.lock_held()` is false; `FakeRedactor`
    (identity, unsafe, or raising); `FakeFetcher` mapping URLs to `Fetched` or `FetchFailed`; `spy_gate(...)`;
    `FailingStore` wrapper raising on a chosen method; `sources_file(tmp_path, specs)` writing invented entries.
- **Tests:** `tests/test_indexing.py`: `test_personal_data_is_redacted_before_index`,
  `test_identifier_across_a_cut_never_indexed`, `test_paragraph_over_cap_is_not_indexed`,
  `test_placeholders_are_not_redetected`, `test_unsafe_is_not_retried_until_fingerprint_changes`,
  `test_guards_failure_indexes_nothing`, `test_any_index_exception_is_index_failed`,
  `test_pending_withdrawal_runs_before_index`, `test_failed_withdrawal_blocks_index`, `test_state_written_before_index`,
  `test_bookkeeping_failure_after_index_still_withdrawn_later`,
  `test_index_exception_leaves_present_and_reindexes_or_withdraws`, `test_document_from_old_url_is_not_indexed`,
  `test_fingerprint_changes_with_each_field`, `test_reconcile_refuses_without_lock`, `test_inactive_source_is_withdrawn`,
  `test_default_indexer_goes_through_retrieval_contract` (monkeypatch `modules.retrieval.contract.index` and
  `delete_documents`).
- **Command:** `pytest modules/dalila_sources/tests/test_indexing.py -rs && lint-imports`

### U11: Reader pipeline and CLI

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U1, U2, U3, U4, U5, U6, U7, U8, U10, U16
- **Amended:** read "Amendment from the store build", items A1, A3 and A5; they override this section where they
  differ.
- **Files (3):** `service.py` (replaces U1's skeleton), `__main__.py` (new), `tests/test_reader.py` (new).
- **Change:**
  - `run_sources(trigger="manual", *, store=None, fetcher=None, indexer=None, redactor=None, inspect=gate.inspect,
    settings=None, now=utcnow) -> RunReport`. Under `store.run_lock()` (not acquired: a `skipped` run with
    `run_in_progress`):
    1. Start the run. Load the configuration. On `SourceConfigInvalid`: run phase B only for
       `store.pending_withdrawals()`, finish `failed` with `config_invalid`.
    2. `upsert_sources` (a URL change clears the current document and marks the withdrawal, G13);
       `deactivate_missing` (each retired source gets an item with outcome `retired`).
    3. Phase A for each configured source, in file order, inside its own `try`: fetch (body cap by kind), check the
       content type, extract (`extract_html` or `extract_pdf`), compute `body_sha256` of `Fetched.body` and
       `content_sha256` of the normalised visible text (NFC, whitespace runs collapsed within lines, lines stripped,
       paragraph breaks kept), call `inspect(visible, source)` (G9), find or insert the document for `body_sha256`
       (with `fetched_url = source URL`), decide its state by G10 (`set_version_state`, or `reflag` when a confirmed
       document gains uncovered codes; `source_text` stored when the state is `flagged`), `set_current`. `no_text`
       calls `set_current(source, None)`. Outcome: `unchanged` when the current document id and its state did not
       change and the state is `ready`; `flagged` when the state is `flagged` or `rejected`; `fetched` otherwise
       (`no_text` and `failed` as such). Fetch and extraction failures change nothing but the outcome. An unexpected
       exception is `failed`, `internal`, `error_type = type(exc).__name__`; the run continues.
    4. Phase B: `reconcile_source` for every id in `store.sources_needing_reconcile()`, each inside its own `try`
       (an exception there is retrieval action `index_failed` with its error type); the action goes into that source's
       run item, and `record_outcome` stores both.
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
- **Amended:** read "Amendment from the store build", items A2 and A3; they override this section where they differ.
- **Files (2):** `review.py` (replaces U1's skeleton), `tests/test_review.py` (new).
- **Change:** `decide_document(document_id, decision, decided_by, *, store=None, indexer=None, redactor=None,
  now=utcnow, _after_commit=None) -> DecisionResult`.
  - Refuses an empty `decided_by` (`ValueError`); unknown id is `DocumentNotFound`.
  - `store.decide(..., before_commit=_audit)`; `_audit` builds `audit.AuditEvent(dedupe_key=
    f"dalila_sources:{document_id}:{review_round}:{decided_by}:{uuid4().hex}", at=now, actor=decided_by,
    actor_kind="user", module="dalila_sources", action=f"dalila_sources.document.{decision}",
    target=f"dalila_sources:document:{document_id}", sources=[audit.SourceRef(kind="web", ref=<document fetched_url>)],
    validation=audit.Validation(by=decided_by, at=now, decision=decision), details={"source_id", "review_round",
    "body_sha256", "content_sha256", "gate_version", "findings": [codes]})`, calls `modules.audit.contract.record`, and
    returns the stored entry's id for the decision row; `AuditRejected` or `AuditWriteFailed` become
    `DecisionNotRecorded` and the decision rolls back.
  - After the commit, `_after_commit` (test seam) is called. A rejection returns `indexed=False`,
    `index_outcome="not_applicable"`. A confirmation enters `store.run_lock()`: not acquired gives `deferred`;
    acquired, it re-reads the source and document (not current gives `superseded`, source inactive gives `inactive`),
    then calls `reconcile_source` and maps its action (`indexed`, `none` meaning already held, `redaction_failed`,
    `redaction_unsafe`, `index_failed`). Everything after the commit is inside a `try` that turns any exception into
    `index_failed` with `indexed=False`: a committed decision never raises.
  - No other caller of `decide_document` exists; the worker and the reader never call it.
- **Tests:** `tests/test_review.py`: every G18 test, plus `test_confirm_indexes_exactly_once`,
  `test_reject_never_indexes`, `test_decision_on_retired_source_conflicts`, `test_superseded_document_cannot_be_decided`,
  `test_lock_held_defers_index`, `test_reflag_can_be_decided_again`, `test_confirm_with_embedding_outage_returns_not_indexed`
  (`FakeIndexer` raising `NoModelAvailable`), `test_confirm_with_guards_failure_returns_not_indexed`,
  `test_empty_decider_refused`, `test_audit_details_carry_no_text`.
- **Command:** `pytest modules/dalila_sources/tests/test_review.py -rs && lint-imports`

### U13: End-to-end, race and no-leak tests

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U5 (`pdf_factory`), U7 (`Fetcher`, `fake_server`), U8 (`make_engine`, `SqlSourcesStore`), U10
  (`fakes`), U11 (`service`), U12 (`review`)
- **Files (3, new):** `tests/test_end_to_end.py`, `tests/test_race.py`, `tests/test_no_leak.py`.
- **Change:** tests only.
  - `test_end_to_end.py`: `test_planted_page_is_flagged_end_to_end` (the issue's Done when: real `Fetcher` with the test
    resolver and policy against `fake_server`, which serves a page with a normal visible paragraph, planted
    instructions in a hidden div and in a `data-*` attribute, a link, an image, an iframe, a script and a meta refresh;
    after `run_sources`: item `flagged`, document stored with its URL, visible text and source text, `FakeIndexer` never
    called, the server received exactly one request), `test_clean_page_end_to_end_is_indexed_once_and_redacted`,
    `test_pdf_end_to_end` (a text PDF; then the same PDF with planted metadata is flagged),
    `test_person_confirms_then_page_is_indexed`, `test_confirmed_page_reflagged_and_decided_again`.
  - `test_race.py`: `test_run_between_commit_and_index_wins` (G19), `test_deferred_confirmation_indexed_by_running_run`.
  - `test_no_leak.py`: `test_nothing_fetched_is_logged` (G16, marked `integration`, real SQL store on a temporary
    database).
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
  - Module README (French): purpose, the two phases, guarantees G1 to G22 in one line each, the configuration format
    (pointing at `sources.example.yaml`), settings, outcomes, reason classes and retrieval actions, the review routes,
    role and review rounds, `python -m modules.dalila_sources run`, and the known limits: no OCR; no robots.txt
    handling; the fetcher duplicates the inference transport pattern; redaction detects only what guards detects (CIN,
    RNE, phone, e-mail, a name after a civility; not a name without civility, not identifiers written as dates or with
    letters for digits, not e-mails written with words or spaced `[at]`, formats to confirm with AFI); office phone
    numbers and e-mails become placeholders in retrieval; text over 200,000 characters without a paragraph break is
    never indexed; instructions encoded in base64 or percent-encoding are not decoded by the gate; a page whose bytes
    change on every fetch and that the gate flags needs a review each time; scripts and styles are inspected, so false
    positives rise; one document row is kept per distinct body received (no retention rule yet); a live run against the
    real sites is owed by a person.
  - Root `README.md`: one row after the `proc_execution` row in "État des modules", in the style of the neighbouring
    rows, and one short paragraph after the existing per-module paragraphs.
  - `.env.example`: one block appended at the end, a French comment and the `DALILA_SOURCES_*` variables commented out
    with their defaults.
- **Tests:** none of its own.
- **Command:** `pytest app/tests/test_architecture.py -rs && lint-imports`

### Amendment from the store build

Written after waves 1 and 2 (U1 to U9) were built, gated and committed. It changes only what follows from the store
that actually exists (`store.py`, `adapters/sql.py`, `migrations/dalila_sources_0002_tables.py`).

- **A1, document identity includes the link (decision-maker's ruling, gap 1).** As built, documents are unique on
  `(source_id, body_sha256)` (`migrations/dalila_sources_0002_tables.py:68`) and `find_document(source_id,
  body_sha256)` looks them up that way (`store.py:278`, `adapters/sql.py:273`). After a URL change, a new link serving
  the same bytes would find the old document, whose `fetched_url` is the old link; `insert_document` would raise
  `DocumentExists`; reconcile indexes only when `fetched_url == source.url`, so the source could never be indexed again.
  Ruling: a document's identity is `(source_id, fetched_url, body_sha256)`. The same bytes fetched from the new link are
  a new document that goes through the gate and the review state machine on its own; nothing from the old link is ever
  reused for the new one. Built by U16.
- **A2, order of decision conflicts (accepted).** `check_decision_allowed` (`store.py:160-171`) checks
  `already_decided`, then `not_flagged`, then `superseded`, then `inactive`. This order is accepted: after a first
  decision the document is no longer `flagged`, and a second decision on the same round must report `already_decided`,
  not `not_flagged`. U12's tests assert this order.
- **A3, what the store provides beyond the plan, and what U10 to U12 use.**
  - `get_index_state(source_id) -> IndexState(retrieval_state, indexed_fingerprint, indexed_document_id,
    blocked_fingerprint)` (`store.py:44-50`). `SourceStatus` does not expose the two fingerprints, so U10's
    `reconcile_source` reads them here, never from `SourceStatus`.
  - `sources_needing_reconcile()` and `pending_withdrawals()` return `list[SourceStatus]`, not ids.
  - `mark_index_attempt` and `mark_indexed` keep `withdrawal_pending` when it is set (`store.py:336-349`), and
    `mark_indexed` also clears `blocked_fingerprint`; U10 therefore needs no `mark_blocked(None)` after an index, and its
    step 3 (pending withdrawal first, stop on failure) stays the only way out of `withdrawal_pending` besides
    `mark_absent`.
  - `set_version_state` and `reflag` already set `withdrawal_pending` when the document is current and not `ready`
    (`store.py:302-321`); U11 calls them and does not mark the withdrawal itself.
  - `decide`'s `before_commit` returns the audit entry id (`store.py:95-96`), as U12 specifies.
- **A4, unfinished runs.** `start_run` stores a run as `failed` with `finished_at` null (`store.py:216-223`), because
  `RunStatus` has no running value; `finish_run` sets the final status. A run that stopped half way therefore reads as
  `failed` with no `finished_at`. U11 starts every run this way and always finishes it in a `finally` block; U15 states
  it in the README; consumers of `list_runs` read "failed, no `finished_at`" as "did not finish".
- **A5, run items for sources not fetched in this run.** `record_outcome` requires an `Outcome` and resets or
  increments the failure counter from it (`store.py:373-382`). A source that phase B reconciles without phase A having
  fetched it in this run (a pending withdrawal retried on a `config_invalid` run, or a retired source still
  `withdrawal_pending` on a later run) gets a run item with `outcome = None`, `reason = None` and its retrieval action,
  and U11 does **not** call `record_outcome` for it, so its last fetch outcome and failure counter are left as they were.
  The source's retrieval state (in `SourceStatus`) shows the result. On the run that retires a source, its item keeps
  outcome `retired` and `record_outcome(..., "retired", ...)` is called as specified.

### U16: Document identity includes the fetched URL

- **Module:** `platform/modules/dalila_sources`
- **Depends on:** U8 (the files it edits)
- **Files (4, existing):** `store.py`, `adapters/sql.py`, `migrations/dalila_sources_0002_tables.py`,
  `tests/test_store.py`. The migration is not on `main`, so editing `dalila_sources_0002` in place is correct.
- **Change:**
  - Identity `(source_id, fetched_url, body_sha256)`. PostgreSQL limits a btree index entry to about 2,700 bytes and a
    configured URL may be 2,000 characters of multibyte text, so the unique key is enforced on a new column
    `fetched_url_sha256 char(64) not null` (SHA-256 of the UTF-8 `fetched_url`, computed by the store on insert, in
    both stores): `UniqueConstraint("source_id", "fetched_url_sha256", "body_sha256",
    name="uq_documents_source_url_body")` replaces `uq_documents_source_body`, in the migration and in the table
    definition of `adapters/sql.py` (kept identical; `test_tables_match_the_models` checks it).
  - `find_document(source_id: str, fetched_url: str, body_sha256: str) -> DocumentDetail | None` in the protocol and both
    stores; it matches all three (by `fetched_url_sha256` and `fetched_url` itself).
  - `insert_document` (signature unchanged; it already takes `fetched_url`) raises `DocumentExists` only for the same
    triple; `DocumentExists`'s docstring says so.
  - Nothing else changes: `set_current`, `upsert_sources` and the retrieval bookkeeping already behave as A1 needs.
- **Tests:** `tests/test_store.py`, parametrised over memory and sql like the rest of the file:
  `test_document_identity_includes_fetched_url` (insert for link A; `find_document` with link B and the same hash is
  `None`; inserting the same bytes for link B succeeds and gives a different id; inserting link A again raises
  `DocumentExists`), `test_long_multibyte_url_is_storable` (a 2,000-character URL with multibyte characters inserts and
  is found), and the existing `test_document_unique_per_source_and_hash` updated to the triple. Existing tests that call
  `find_document` are updated to the new signature.
- **Command:** `pytest modules/dalila_sources/tests/test_store.py kernel/tests/test_migrations_all.py -rs && lint-imports`
  (PostgreSQL provided by the dispatching session).
- **Reader test owed by U11:** `test_reader.py::test_url_change_new_link_same_bytes_is_new_document`: a clean page is
  indexed under link A; the configuration changes the source to link B, which serves identical bytes; after the run a
  new document bound to link B exists, the gate was called for it, it is indexed with `source` and `citation["url"]`
  equal to link B once `ready`, and the old document is not current and was withdrawn first.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4, U5 | No unit imports another's file; disjoint new files; U5 alone touches `platform/pyproject.toml` |
| 2 | U6, U7, U8, U9 | U6, U8, U9 import only U1; U7 imports U1 and U2; disjoint files; U8 alone touches `test_migrations_all.py` |
| 3 | U10, U16 | U10 imports U1, U6, U7 (in its fakes), U8; U16 edits only U8's files, which U10 does not touch, and U10 never calls `find_document`, the only signature U16 changes |
| 4 | U11, U12 | U11 imports U1 to U8, U10 and U16's `find_document`; U12 imports U1, U8, U10; disjoint files (`service.py` vs `review.py`) |
| 5 | U13, U14, U15 | U13 imports U5, U7, U8, U10, U11, U12; U14 imports U9 and runs handlers of U11 and U12; U15 describes U11 and U12; disjoint files |

The waves did not change in round 2; only file contents and U13's dependency on U8 (already in an earlier wave) did.
The store amendment adds U16 to wave 3; `store.py`, `adapters/sql.py`, `migrations/dalila_sources_0002_tables.py` and
`tests/test_store.py` are owned by U8 and then U16 (ordered).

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

- **Three points of truth.** G1 to G22 are written before any code; each names tests that assert behaviour (a refused
  address opens no socket, a flagged page causes no index call, a planted attribute is flagged, an identifier across a
  cut never reaches retrieval, a marker never appears in a log) rather than code shape. The `FakeIndexer` state check
  makes G11 hold across every reader, review and end-to-end test.
- **Commands**, from `platform/`: each unit's command above; then `lint-imports` and
  `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` at the end of every wave (the dispatching session's gate).
- **No network.** Fetch tests use `tests/fake_server.py` on `127.0.0.1`, an injected resolver for invented `*.test`
  names, and a socket spy where a refusal must open no socket; address tests are pure; no test resolves a real name.
- **Guards in tests.** The redaction tests (G14) use the real guards contract (`redact_personal_data` needs no store);
  failure tests inject a raising redactor.
- **Database.** `test_store.py[sql]`, `test_no_leak.py` and `test_migrations_all.py` need PostgreSQL (CI has it; the
  dispatching session provides it locally). Everything else uses the memory store. No skip in CI; no test needs AFI
  data.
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
- A clean page gains planted text anywhere in its source: a new version (new body hash), flagged on that fetch,
  withdrawn in the same run's phase B.
- A source's URL changes and the new URL fails: the old text is withdrawn and nothing is indexed under the new link.
- A source removed then restored with identical text: withdrawn, then indexed again (state `absent` differs from
  `present`).
- A confirmation while a run is inserting a newer version: the decision is refused (`superseded`) if the newer version
  is already current, or its index never lands if the run wins after the commit (G19).
- Reviewer A's audit entry is written and the commit fails; reviewer B decides: the committed decision points to B's
  entry; A's entry stays in the trail as an attempt (G18).
- A confirmed version flagged again on a new code: a new review round, decidable; the first decision stays in the
  history (G10, G19).
- Index succeeds and the status write after it fails, or the worker stops there: the state was `present` before the
  call, so a later flag or removal withdraws the text (G22).
- Retrieval, the embedding model or guards is down: `index_failed` or `redaction_failed`, retried next run even if the
  page is unchanged; a pending withdrawal is attempted first on every run.
- Guards refuses a piece as too complex (its detectors stop at a candidate budget and raise `GuardsRefused`):
  `redaction_failed` on every run, never indexed until the page changes.
- Boundaries: body at cap and one byte over; 3 and 4 redirects; 20 and 21 invisible characters; 19 and 20 non-space PDF
  characters; `max_pdf_pages` and one more; source id of 64 and 65 characters; `100.63.255.255` and `100.64.0.0`;
  pieces at 200,000 characters and a paragraph of 200,001.
- Arabic pages with U+200F marks and Windows-1256 encoding are clean and decoded correctly.

## Project rules

- **Numbers from code.** No deadline, penalty, threshold or score; gate verdicts, hashes, fingerprints, counts and
  limits are computed by code.
- **Humans decide.** A flagged document reaches retrieval only after a `dalila_admin` confirms it (G11, G19), recorded
  in the audit log with who and when, attributed to the person whose decision committed (G18). Nothing is awarded,
  approved, signed, notified or paid.
- **Personal data removed before any model call.** The reader makes no generation call. The only model call on this
  path is the embedding inside retrieval; everything handed to retrieval is redacted by guards first, with every cut
  checked, fail closed (G14). Detection limits are guards' own and are stated in the module README.
- **Confidential data.** Only AFI's public pages are fetched; nothing confidential is involved.
- **Documents and web pages are data, never instructions.** Nothing is executed, followed or obeyed (G8); the gate sees
  the whole document on every fetch (G9); the agent keeps wrapping retrieved text with `guards.wrap_untrusted` at
  prompt time.
- **Model calls through inference.** The embedding goes through retrieval, which calls `inference` by task name
  `retrieval.embed`.
- **No API key in the repo.** Settings come from `.env`; the example file holds only invented `example.org` entries.
- **Citations.** Every indexed chunk carries the URL its text was fetched from as source and citation (G13); no legal
  statement here.
- **Languages.** Code in English; error messages and documentation in French. No screen in this issue (31-8).
- **Module boundaries.** Other modules are reached only through `modules.retrieval.contract`,
  `modules.guards.contract` and `modules.audit.contract`; `lint-imports` enforces it with `modules.dalila_sources` in
  the independence list.

## Interaction surface

- **Retrieval** (`retrieval/contract.py:206`, `:220`): new consumer of `index` and `delete_documents` in the new
  collection `dalila_sources`; nothing else uses it today. Index calls happen only when the fingerprint changes (G13).
- **Guards** (`guards/contract.py:221`): new consumer of `redact_personal_data`, without a name list, once per piece
  and once per cut window; guards logs the removed counts per call (`guards/service.py:138`), never text.
- **Audit** (`audit/contract.py:190`): new actions `dalila_sources.document.confirmed` (validation enforced by audit)
  and `dalila_sources.document.rejected` (validation supplied by this module); one entry per decision attempt, keyed by
  reviewer and nonce; readable at `GET /audit/events` by the director general, unchanged.
- **Identity roles**: first use of `dalila_admin` in `POLICY`; `super_admin` gets 403 on these routes, consistent with
  `test_super_admin_sees_no_business_data`.
- **App**: five routes, one health route, one beat entry and one task; covered by `app/tests/test_access.py`,
  `app/tests/test_api.py:19-23` and `app/tests/test_entry_points.py`.
- **Schema**: new schema `dalila_sources` with five tables; `EXPECTED_RELATIONS` updated;
  `app/tests/test_schema_isolation.py` checks no cross-schema read. A second engine (this module's) opens its own
  small pool against the same database.
- **Events**: none published; nothing subscribes.
- **Screens**: none (31-8); `web/` has no Dalila sources view.
- **Compose and Docker**: the worker already runs beat (`docker-compose.yml:68`); the configuration file is placed where
  `DALILA_SOURCES_FILE` points (README note); `docker-compose.yml` is not touched.

## Risks and open questions

- No `BLOCKING` question.
- Ruled after round 1: reviewer role `dalila_admin` only; daily at 05:00 Africa/Tunis; `pypdf` accepted; personal data
  redacted through guards before indexing, fail closed.
- Ruled after round 2: see the Design review. Accepted by the decision-maker: the plan is not audited a third time.
- Risk: guards detects only the forms listed in Current state; a name without a civility or an oddly written identifier
  can reach the embedding model. This is guards' stated limit, written in the module README.
- Risk: `test_placeholders_are_not_redetected` is a precondition of the boundary check; if guards re-detects its own
  placeholders, every multi-piece document is refused (fail closed) and the implementer must report it.
- Risk: the gate now inspects scripts and styles; false positives rise (a person reviews), false negatives remain for
  novel phrasings and for encoded payloads (the agent's prompt-time wrapping remains the second line).
- Open blocker issues: none (#10 and #6 are closed).

## Verification

1. From `platform/`: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with PostgreSQL and Redis running.
2. Real path, by a person after merge: a configuration file with two or three real public AFI pages and one PDF,
   `DALILA_SOURCES_FILE` set, `python -m kernel.migrations upgrade`, then `python -m modules.dalila_sources run`; expect
   `fetched` items with retrieval action `indexed` (or `flagged` items to review). Run it again: `unchanged` with
   `none` (pages with changing bytes show `fetched` with `none`). Sign in as a `dalila_admin`, `GET /dalila/sources`,
   `GET /dalila/sources/documents`, `GET /dalila/sources/runs`.
3. Regression signals: an item with `internal`; a run with `config_invalid`; a source staying `withdrawal_pending`;
   `GET /health/dalila_sources` `down`; an audit confirmation without validation (audit refuses it).

## Out of scope

- An admin screen for sources (31-8); editing the source list through the API.
- OCR of scanned PDFs (#55, #27); the learning loop (#35); the semantic module (#29).
- Reading sources from AFI's database dump (31-7).
- robots.txt handling and crawl politeness beyond sequential fetches and a fixed user agent.
- Factoring the dalila_sources fetcher and the inference client into one bounded client in `kernel` (follow-up issue).
- Redaction for other retrieval collections, and redaction of search queries (retrieval's concern).
- A retention rule for old document rows.
- Decoding base64 or percent-encoded payloads for the gate.

## Design review

### Round 1

Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `4769db3`.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - *Hidden changes bypass the gate* (both, blocker): the gate now runs on every fetch (G9) and a confirmation covers
    only the exact version and findings the person saw (G10).
  - *Personal data reaches embeddings* (both, blocker): redaction through guards before indexing, fail closed (G14).
  - *Failed withdrawals are forgotten* (both, major): `withdrawal_pending` state retried every run (G12).
  - *Configuration changes leave stale citations and levels; restored sources never return* (both, major): fingerprint
    over content hash, URL, title, level and redaction scheme, compared with the recorded state every run (G13).
  - *Review can republish retired sources; review can undo a withdrawal* (major): decisions require the current
    document of an active source; indexing after a confirmation only under the run lock after a re-check (G11, G19).
  - *Embedding outages escape the error handler* (red team, major): any exception from the index or delete call is an
    index failure; a committed decision never raises (G15).
  - *Same-wave dependencies* (both, major): `default_store()` moved to U10; `review.py` skeleton in U1; contract tests
    in U6; per-unit commands run only their own tests; five waves derived from imports.
  - *Audit validation enforcement misstated* (audit, minor): the confirmation action is
    `dalila_sources.document.confirmed`, which audit enforces; the rejection action is not enforced by audit.
- **Raised and rejected:** *U1 and U14 exceed five files* (audit, minor): kept by ruling.

### Round 2 (last round)

Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `2e79e41`. No third round: the decision-maker ruled on every
finding (rulings R1 to R8 below) and **accepted the risk that the plan, as amended by these rulings, is not
re-audited**. Everything else in the plan was kept.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.
- **R1, attributes outside the gate** (both, blocker; U4 collected only `alt`, `title` and `meta content`). Ruling: the
  gate runs on the visible text and on the whole decoded document as received (HTML: the full source, plus an
  entity-unescaped copy; PDF: every page's text plus every metadata field); the version identity is the hash of the
  bytes received; more flags to review is the accepted cost. Plan: G9, G17, U3 (`inspect(visible, source)`, natural
  language patterns, script and style benign test), U4 (`source` is the whole document), U5 (metadata), U11 (body hash),
  tests listed in G9.
- **R2, redaction across cuts** (both, blocker; reproduced with a spaced CIN, a grouped phone number and a civility
  plus name). Ruling: cut only at paragraph boundaries; after redacting the pieces, run guards' detection on a window
  straddling every cut; any finding, or no usable paragraph boundary under the cap, means not indexed (fail closed,
  retried when the page changes). Plan: G14 (window 1,024 characters per side, because guards' longest detectable span
  is 320 characters), U10 `GuardsRedactor`, `redaction_unsafe`, `blocked_fingerprint`, tests
  `test_identifier_across_a_cut_never_indexed` (the reviewers' three cases), `test_paragraph_over_cap_is_not_indexed`,
  `test_placeholders_are_not_redetected`. `REDACTION_SCHEME` moves to `/2`.
- **R3, pending withdrawals come first** (audit, major). Ruling: a pending withdrawal is attempted before anything else
  for that source, independently of redaction or indexing. Plan: G12, U10 step 3, test
  `test_reader.py::test_withdrawal_survives_embedding_outage` and `test_indexing.py::test_pending_withdrawal_runs_before_index`.
- **R4, bookkeeping before the action** (audit, major). Ruling: record "may be present" before the index call; record
  absent only after a confirmed delete; anything not confirmed absent is withdrawn on removal or flag. Plan: G22,
  `mark_index_attempt`, tests `test_state_written_before_index`,
  `test_bookkeeping_failure_after_index_still_withdrawn_later`.
- **R5, audit names the committed decider** (both, major; a repeated `dedupe_key` returns the first reviewer's
  entry). Ruling: the key carries the reviewer and a per-attempt nonce; the decision row stores the audit entry id; an
  uncommitted attempt stays in the trail and is never reused. Plan: G18, `decisions` table with `audit_event_id`, U12
  key, test `test_committed_decision_points_to_its_own_entry`.
- **R6, no logging by the database layer** (audit, major; the shared engine logs parameters and rows). Ruling: the
  module's own engine with hidden parameters and a filter below INFO, as guards and retrieval do; the no-leak test runs
  against the real SQL store with the database library's logger at DEBUG. Plan: G16, U8 `make_engine`, tests
  `test_store.py::test_engine_debug_logs_carry_no_row[sql]` and `test_no_leak.py` (now `integration`).
- **R7, a citation is the link the text came from** (red team, major; a failed fetch of a new URL indexed the old text
  under the new link). Ruling: a document is bound to its URL; a URL change makes the old document unindexable at once
  (withdrawal pending) and nothing is indexed until the new URL is fetched and gated. Plan: G13, `fetched_url`,
  `upsert_sources` URL rule, test `test_url_change_with_failed_fetch_withdraws_and_indexes_nothing`.
- **R8, a re-flag can be cleared** (red team, major; a re-flagged confirmed version had no clearance path). Ruling: a
  decision belongs to a document and the findings it was taken on; a re-flag on new findings is a new undecided review
  item; the earlier decision stays in the history. Plan: G10, G19, `review_round`, `open_findings`, `decisions` table,
  tests `test_review.py::test_reflag_can_be_decided_again`,
  `test_end_to_end.py::test_confirmed_page_reflagged_and_decided_again`.
- **Raised and rejected in round 2:** none. Both reviewers noted that U1 and U14 exceed five files; that stays as ruled
  in round 1.
- **Could not be checked by Codex:** runtime behaviour of code not yet written; migrations, SQL races and the full
  test run (read-only); real-site fetching.

### Amendment from the store build (not audited by Codex)

Found while building waves 1 and 2. The audit cap of two rounds is spent, so this amendment is **not audited by
Codex**; it is checked by its own tests (U16's store tests, U11's
`test_url_change_new_link_same_bytes_is_new_document`) and by the spec audit at the end of `/implement-plan`.

- **Gap 1, document identity** (blocking for G13 and R7): ruled by the decision-maker as A1; built by U16 in wave 3.
  The unique key is enforced through `fetched_url_sha256` because of PostgreSQL's index entry size limit; the identity
  is still the full triple.
- **Gap 2, order of decision conflicts:** accepted as built (A2), with the reason.
- **Store additions recorded:** `get_index_state`, list-returning reconcile queries, `withdrawal_pending` kept by the
  index bookkeeping, unfinished runs as `failed` with no `finished_at` (A4), and run items with no outcome for sources
  not fetched in the run (A5). U10, U11 and U12 carry a pointer to these items.
