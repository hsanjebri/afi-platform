# Dalila: embeddable widget and compatibility endpoint

- **Issue:** #33
- **Status:** Approved (audit round 1 rulings applied)
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_widget` (new), `platform/app` (wiring only), `platform/kernel/tests/test_migrations_all.py` (one line), `platform/pyproject.toml` (one line), `web/public/widget.js`, `web/tests/`, `widget/`, `docs/docker.md` (one line)
- **Plan item:** D1-10 · phase 1 · wave 2
- **Base:** `origin/main` at `2456298` (rebased after audit round 1; first written on `3be622e`)
- **Date:** 2026-11-28

## Context

Dalila must be reachable from AFI's existing public pages, not only from the platform's own web app. The
issue asks for one embeddable widget (a Web Component in a Shadow DOM, loaded by a single `<script>` tag,
steered by `Dalila.setContext`), per-site keys so that only the sites AFI chose can call it, and a
compatibility endpoint `POST /carte/chatbot` that keeps the format of AFI's old chatbot so that existing
callers keep working.

The conversation agent (#30) is not built. The decision-maker's scope ruling on the issue (binding) says:
build against a small typed **conversation port** (question, context, language in; answer, sources,
follow-ups out), served for now by a **deterministic answerer** on the merged `dalila_tools` and
`dalila_data` contracts, with no model and every answer labelled provisional. #30 later plugs its agent
into the same port. Keys are issued and revoked by an admin through a contract function, never through a
public route; they are stored hashed, bound to allowed origins, rate-limited per key. No personal data
reaches a model; with the deterministic answerer no model is called at all. Out of scope: #30, #32, #37.

The repository is public: this plan describes data only by its shape.

## Current state

Platform HTTP and access:

- `platform/app/api.py:34-50`: `MODULES` lists every module with a `contract.health()` (last entry
  `"dalila_semantic"` at `:49`); each gets a public `GET /health/{name}`. Routers are imported one per line
  (`api.py:14-31`) and included in the tuple at `api.py:67-71`, each with `Depends(enforce_access)`. No router prefix is added at include
  time; no middleware of any kind is installed (no `add_middleware`, no CORS).
- `platform/app/access.py:11`: sentinels `PUBLIC`, `ANY_SESSION`, `DENY`. `POLICY` (`access.py:44`) maps
  `(method, route.path)` to a rule; a route absent from `POLICY` is `DENY` (401 without session, 403 with).
  `_HEALTH_MODULES` (`access.py:36-42`) must mirror `MODULES`. `enforce_access` is a dependency, not a
  middleware, so an `OPTIONS` preflight to a POST-only path matches no route and gets 405 today.
- `platform/app/tests/test_access.py:66` (`test_policy_covers_every_route_exactly`) requires
  `set(api_routes(app.routes)) == set(POLICY)` and the health routes to equal `MODULES`;
  `test_access.py:189-192` `_HEALTH` and `test_access.py:193-` `LITERAL_MATRIX` are hand copies;
  `test_access.py:273` asserts `len(LITERAL_MATRIX)` against a hand-summed expression (90 on `2456298`). Public routes are
  excluded from the role matrix tests automatically.
- Reference module with router and SQL store: `platform/modules/dalila_activities` (`adapters/http.py`
  routes are sync `def`, call `contract.*`, map errors to fixed reason codes; `service.py` selects a
  `MemoryStore` or `SqlStore` from `settings.store`; `_reset_for_tests()`); its `contract.health()` at
  `dalila_activities/contract.py:435`.
- Migrations are discovered automatically for any module folder with `contract.py` and `migrations/`
  (`platform/kernel/migrations/__init__.py:40`). `platform/kernel/tests/test_migrations_all.py:33-45`
  `EXPECTED_RELATIONS` must list a new schema's tables; no cross-schema foreign keys are allowed.
- `platform/pyproject.toml:76-93`: the import-linter independence list (last entry
  `"modules.dalila_semantic"` at `:92`); a new module must be added.
- Redis: no kernel helper; modules build `redis.Redis.from_url(get_settings().redis_url, ...)` directly
  (e.g. `platform/modules/proc_conversation/store.py:49`, with a memory twin and an injected clock). Test
  pattern for Redis: `platform/app/tests/test_bus.py:21-23` skips without Redis; CI starts Redis and
  PostgreSQL, and `AFI_TESTS_FORBID_SKIPS=1` (`platform/kernel/pytest_skip_gate.py`) turns any skip
  without the `afi_data`/`dalila_dump` keyword into a failure, so these tests do run in CI.
- `platform/scripts/shard_tests.py`: a test file absent from `test_durations.json` counts as the mean;
  new test files need no entry there.

Dalila domain:

- `platform/modules/dalila_tools/contract.py:48-131`: keyword-only `search_lots`, `group_lots`,
  `zone_proximity` (`:70`), `lot_proximity` (`:75`), `rank_lots` (`:80`), `zone_sheet` (`:91`),
  `lot_sheet` (`:96`), `check_incentives`, `qualify_project`, `TOOLS` (`:131`). Outputs are frozen typed
  models carrying `RowRef(table, column, value)` provenance and a `DataVersion`. Names come in `_fr` and
  `_ar` only; state, nature and step codes are explicitly `code_meanings = "undocumented"`. No sentence is
  ever generated. Unknown or hidden subjects raise `SubjectNotFound(reason)`
  (`dalila_tools/models.py:40`); no import raises `DataNotImported` (`dalila_tools/models.py:32`).
- Counts are cited by `CountSource` (`dalila_tools/models.py:89-94`): either rows (`RowRef(table, column,
  value)`, `models.py:75-78`) or one `AggregateRef(table, filter, count)` (`models.py:81-86`).
  `search_lots` cites an aggregate when it did not return every matching lot, i.e. a truncated or empty
  result (`dalila_tools/search.py:86-89`).
- A search filtered on a hidden zone returns an empty `LotSearchResult`; it does not raise (audit round 1,
  confirmed by a read-only probe on `dalila_tools/search.py:92`). `zone_sheet` and `zone_proximity` raise
  `SubjectNotFound` for hidden and unknown zones.
- `platform/modules/dalila_data/contract.py:242` `list_zones(*, visible_only=False)`, `:247` `get_zone`,
  `:257` `get_lot`, `:314` `last_import`. There is no resolver of a zone by name. The `chatbot_*` tables
  are classed personal (`dalila_data/contract.py:26`) and are not readable through the contract.
- Tests without AFI's dump: `dalila_tools/tests/test_search.py` uses an in-memory `FakeReads` plugged with
  `service.use_reads(...)`; `dalila_tools/tests/test_end_to_end.py:15-35` loads `dalila_data`'s synthetic
  rows into a temporary database.
- `platform/modules/guards/contract.py:221`: `redact_personal_data(text, known_names=None) ->
  RedactionResult(text, removed)` is pure (no model, no database).
- `platform/modules/audit/contract.py`: `record(AuditEvent)`; `FORBIDDEN_DETAIL_KEYS` forbids free text
  keys such as `message`; example call site `platform/modules/dalila_sources/review.py:81-91`.

The old chatbot:

- `docs/PLAN.md:123` (D1-10) names `POST /carte/chatbot` and "l'ancien format répond". Nothing else in
  the repository documents its request or response: `data/dalila/README.md` says nothing about it, the
  dump is not tracked, and no route source exists.
- The only structural hint is the shape of the old log table,
  `platform/modules/dalila_data/migrations/dalila_data_0002_tables.py:149-158` (`chatbot_logs`): columns
  `session_id`, `question`, `answer`, `lang`, `provider`, `success`, among others.

Web and widget:

- `web/public/widget.js:1` is a one-line comment placeholder; `web/tests/health.test.ts:85-91` asserts it is
  under 1 KB, holds no code and no `http(s)://`. `scripts/docker/smoke.sh:191-196` checks only that
  `/widget.js` answers 200 with a JavaScript content type. `docs/docker.md:359` calls it a placeholder.
- `web/Dockerfile` copies `public/` into the standalone image; `web/.dockerignore` is an allow-list;
  `docs/PLAN.md:92` (S1-12) says the web image serves the widget script.
- `web/package.json`: no bundler (no esbuild, rollup, vite) and no DOM test environment (no jsdom,
  happy-dom); `web/vitest.config.ts` runs `tests/**/*.test.{ts,tsx}` with `environment: "node"`.
  `web/tsconfig.json` has `allowJs: false`, so a `.js` file in `public/` is not type-checked.
- `web/lib/api.ts:1,18,28`: the browser never calls the platform; the web server does, with `API_URL`.
  There is no `/api/*` proxy, so a third-party page must call the platform API origin directly.
- `web/i18n/routing.ts`: site locales are `fr` and `ar` only; there is no English message file.
- `widget/README.md`: placeholder; says no API key lives there. `widget/` is outside every image's
  build context (`scripts/docker/context-probe-paths.txt:28` expects it denied from the root context).

**What does not exist**

- No conversation port, no answer model with sources and follow-ups, no Dalila answerer, no
  fr/ar/en sentence templates, no zone-by-name resolver.
- No API key concept, no key hashing, no origin check, no CORS handling, no `OPTIONS` route, no rate
  limiter (no kernel helper, no `slowapi`, no `fakeredis`).
- No `/carte/chatbot` route and no documented legacy format.
- No widget code, no custom element, no `window.Dalila`, no DOM test environment, no third-party test page.
- `dalila_tools` and `dalila_data` have no stubs: every function used below is implemented.

## Approach

A new platform module **`dalila_widget`** owns the public channel: the conversation port, the
deterministic answerer, site keys, origin binding, rate limiting and the two public routes. The widget
itself is **one hand-written, dependency-free classic script at `web/public/widget.js`**, served by the
existing web image (as `docs/PLAN.md:92` intends). `widget/` holds the third-party test page and the
embedding guide.

Rejected: building the widget from TypeScript in `widget/` with a bundler. There is no bundler in the
repository, `widget/` is outside the web image context, and CI has no clean-tree check, so a committed
build output could go stale silently. A single readable script of a few hundred lines needs no build.

### The conversation port

`dalila_widget.contract` defines:

- `Language = Literal["fr", "ar", "en"]`.
- `PageContext(zone_code: int | None = None, lot_id: int | None = None, language: Language = "fr")`,
  `extra="forbid"`, positive integers only.
- `ConversationRequest(question: str, context: PageContext, channel: Literal["widget", "legacy"])`,
  question 1 to `MAX_QUESTION_CHARS = 1000` characters after stripping.
- `AnswerSource = RowSource | AggregateSource`, discriminated on `kind`, mirroring `dalila_tools`'
  `RowRef` and `AggregateRef`: `RowSource(kind: Literal["row"], table: str, column: str, row: str,
  data_version: str | None)` and `AggregateSource(kind: Literal["aggregate"], table: str, filter: str,
  count: int (>= 0), data_version: str | None)`. A `CountSource` maps to its rows or to its one aggregate,
  never to nothing, so an empty or truncated search keeps its provenance (filter words and count).
- `FollowUp(label: str, question: str)`.
- `ConversationAnswer(text: str, language: Language, sources: list[AnswerSource], follow_ups:
  list[FollowUp], provisional: bool, answerer: str)`.
- `class ConversationPort(Protocol): def answer(self, request: ConversationRequest) -> ConversationAnswer`.
- `use_conversation_port(port: ConversationPort | None) -> None`: `None` restores the deterministic
  answerer. #30 calls this from the app's composition code; nothing in this module imports #30.

**Rule P1 (no personal data to the port).** `ask()` replaces the question by
`guards.redact_personal_data(question).text` before the port sees it; the raw question is never logged,
stored, audited or echoed in an answer. Test: `test_service.py::test_port_receives_redacted_question`
and `::test_question_never_logged`.

**Rule P2 (no model).** The `dalila_widget` package imports neither `modules.inference` nor `modules.agent`
nor any HTTP client. Test: `test_no_model.py::test_package_imports_no_model_path` (AST scan of every
module file).

### The deterministic answerer

`answerer.DeterministicAnswerer` implements the port with fixed rules, fixed templates in fr, ar and en,
and numbers formatted by code. Its `answerer` name is `"deterministic-v1"` and `provisional` is always
`True`. Order of resolution:

1. `context.lot_id` set: `lot_sheet(lot_id=...)` gives lot number, zone name and recorded area.
2. Else a zone: `context.zone_code`, or a zone found in the question by matching the normalized
   `name_fr`/`name_ar` of `list_zones(visible_only=True)` as whole words (normalization: casefold, strip
   Latin accents, strip Arabic diacritics and tatweel, collapse spaces; the longest match wins; two
   different zones matching with the same length is ambiguous and yields a clarifying answer with up to
   three zone names as follow-ups).
3. With a zone, the intent is picked by keyword sets per language (in `phrases.py`):
   - **lots** (lot, lots, terrain, parcelle, plot, قطعة, مقسم): `search_lots(zone_code=..., limit=5)`,
     reports the count of recorded lots and up to five lot numbers with recorded areas;
   - **proximity** (distance, proche, près, near, port, aéroport, airport, قرب, ميناء, مطار):
     `zone_proximity(zone_code=...)`, reports the nearest known distance for up to three kinds;
   - otherwise **zone summary**: `zone_sheet(zone_code=...)`, reports name, total area and lot count.
4. No zone and no lot: a help answer saying what can be asked, with three example follow-ups.

Fixed rules: codes stay uninterpreted (the tools say `undocumented`), so no answer says "available" or
names a state; no price is shown (non-blocking question below); a value is shown with a unit only when
`dalila_tools` or `dalila_data` documents that unit, otherwise as recorded with the field's name;
`DataNotImported` gives a "data not available yet" answer with no sources. Sources are the `RowRef`s and
`AggregateRef`s of the facts used (`AnswerSource` above), with the `DataVersion` `finished_at` as
`data_version`. English uses the French names (the data has no English names).

**Rule H1 (hidden and unknown zones are indistinguishable).** A search on a hidden zone returns an empty
result, not `SubjectNotFound` (Current state). The answerer therefore gives one **neutral answer** ("no
information found for this zone or lot in the available data", per language, with the help follow-ups)
for: an empty lots search (zone hidden, unknown, or without recorded lots), and `SubjectNotFound` from any
tool whatever its reason (`not_found`, `zone_withheld`, `zone_unknown`, `zone_hidden`). The text never
depends on the reason. Sources: an empty search keeps the aggregate citation `dalila_tools` returned
(count 0, the same shape for hidden, unknown and empty zones); a `SubjectNotFound` carries none. Test:
`test_answerer.py::test_hidden_zone_and_unknown_zone_same_answer`.

### Site keys

- Format: `dlw_<key_id>_<secret>` where `key_id` is 12 lowercase hex characters and `secret` is
  `secrets.token_urlsafe(32)`. Only `sha256(full key)` (hex) is stored; the full key is returned once by
  `issue_site_key` and never logged.
- `issue_site_key(*, site: str, allowed_origins: list[str], issued_by: str, rate_limit_per_minute: int |
  None = None, now: datetime | None = None) -> IssuedKey(key: str, record: SiteKey)`.
- `revoke_site_key(*, key_id: str, revoked_by: str, now: datetime | None = None) -> SiteKey`.
- `set_legacy_origin_only(*, key_id: str, enabled: bool, set_by: str, rate_limit_per_minute: int | None =
  None, now: datetime | None = None) -> SiteKey`: the admin switch of Rule L1 below. Refused on an unknown
  or revoked key. `rate_limit_per_minute` is the origin-only limit, 1 to 600 and at most the key's own
  limit; `None` takes the setting `DALILA_WIDGET_LEGACY_ORIGIN_RATE_LIMIT` (default 10), capped at the
  key's own limit. Audited as `dalila_widget.key.legacy_origin_only_set` (details: `key_id`, `enabled`,
  the limit). A failed audit write changes nothing.
- `list_site_keys() -> list[SiteKey]`. `SiteKey(key_id, site, allowed_origins, rate_limit_per_minute,
  legacy_origin_only: bool = False, legacy_origin_rate_limit_per_minute: int | None, issued_at, issued_by,
  revoked_at, revoked_by)` never carries the hash or the key. A new key always has
  `legacy_origin_only = False`; only `set_legacy_origin_only` changes it.
- Issue and revoke each record an audit event (`module="dalila_widget"`, actions
  `dalila_widget.key.issued` / `dalila_widget.key.revoked`, `actor_kind="user"`, details: `key_id`,
  `site`, origin count; never the key). If the audit write fails, nothing is stored (`KeyRefused
  ("audit_unavailable")`), as in `dalila_sources/review.py:81-91`.
- Admins reach these functions through the contract and a module CLI (`python -m modules.dalila_widget
  issue|revoke|list`), run where the platform runs. **There is no HTTP route that issues, revokes or lists
  keys.** Test: `test_wiring.py::test_no_key_management_route` (no route path under the module contains
  `key`, and `POLICY` holds only the five entries below for this module).
- Origins: `normalize_origin` accepts `scheme://host[:port]` only; lowercases scheme and host; drops a
  default port (80 for http, 443 for https); refuses a path other than empty or `/`, a query, a fragment,
  user info, a wildcard, and the literal `null`. `https` is required except for hosts `localhost` and
  `127.0.0.1`, where `http` is accepted (the test page). One to 20 origins per key.
- **Rule K1 (one active key per origin).** An origin may be bound to at most one active key. Enforced by
  the store (a unique partial index on the SQL side, a lock on the memory side); `issue_site_key` refuses
  with `KeyRefused("origin_taken")`. Rotation is revoke then issue. Test:
  `store_cases.py::case_origin_taken_by_active_key` and `::case_origin_free_after_revoke`.
- Rate limit: `rate_limit_per_minute` from 1 to 600 inclusive; `None` takes the setting
  `DALILA_WIDGET_DEFAULT_RATE_LIMIT` (default 30). 0 and 601 are refused (`rate_limit_out_of_range`).

### Authorization of a request

`authorize(*, key: str | None, origin: str | None, mode: Literal["widget", "legacy"], now: datetime | None
= None) -> SiteAccess(key_id, site, origin)` raises `AccessRefused(reason)`. Checks, in this order:

1. Resolve the key. A present key that is malformed or unknown: `unknown_key`; revoked: `revoked_key`
   (comparison with `hmac.compare_digest` on the hashes, after lookup by `key_id`). An absent key: in
   `widget` mode `missing_key`; in `legacy` mode see Rule L1.
2. Origin. In `widget` mode the origin is required and must be in the key's list, else
   `origin_not_allowed`. In `legacy` mode a present origin must be in the key's list; an absent origin is
   accepted only when an explicit key was given (a server-side caller).
3. Rate limit, only after 1 and 2 passed (a wrong origin never spends a site's quota): fixed windows of 60
   seconds aligned on the epoch; a request is allowed when the window's count, after this request, is at
   most the limit; else `rate_limited` with `retry_after` = seconds to the window's end (at least 1). A
   key's requests count in the bucket `<key_id>`; origin-only requests (Rule L1) count in their own bucket
   `<key_id>:origin-only` against `legacy_origin_rate_limit_per_minute`. A limiter error refuses with
   `limiter_unavailable` (**fail closed**).

**Rule L1 (legacy route needs a key by default).** `POST /carte/chatbot` requires `X-Dalila-Key`, verified
against its hash like the widget route. Without a key it answers only when the normalized `Origin` is
bound to an active key whose `legacy_origin_only` flag is on (Rule K1 makes that key unique); otherwise
`missing_key` (401). The flag is off by default, set only by an admin through `set_legacy_origin_only`
(for AFI's own old site), audited, and origin-only requests get their own stricter limit (default 10 a
minute). Tests: `test_gate.py::test_legacy_origin_only_refused_without_flag`,
`::test_legacy_origin_only_with_flag_answered_and_limited`, and the same two through HTTP in
`test_http.py`. **Residual risk, repeated in the PR:** a non-browser client can forge the `Origin` of a
flagged site and get answers without any key; the stricter origin-only limit and revocation of the key
(or switching the flag off) bound that abuse, and only provisional public facts are exposed.

**Rule A1.** A revoked key, an unknown key, a wrong origin or an exhausted quota never reaches the
answerer. Tests: `test_gate.py::test_revoked_key_refused`, `::test_wrong_origin_refused`,
`::test_rate_limit_boundary`, and `test_http.py::test_refusal_never_calls_port` (spy port).

Rate limiter: `limiter.MemoryLimiter(clock)` and `limiter.RedisLimiter(url, clock, prefix=
"afi:dalila_widget:v1:rate:")` (`INCR` and `EXPIRE 120` in one transaction on
`<prefix><key_id>:<window_start>`). Setting `DALILA_WIDGET_LIMITER = "redis" | "memory"` (default
`redis`).

### HTTP

One `APIRouter` without prefix in `dalila_widget/adapters/http.py`, five public routes:

| Method and path | Purpose |
| --- | --- |
| `POST /dalila/widget/ask` | widget questions; key in header `X-Dalila-Key` |
| `OPTIONS /dalila/widget/ask` | CORS preflight |
| `POST /carte/chatbot` | legacy format |
| `OPTIONS /carte/chatbot` | CORS preflight |
| `GET /health/dalila_widget` | generated from `MODULES` like every module |

- The POST handlers take the raw `Request`: they read the headers, call `authorize`, then read the body
  (at most `DALILA_WIDGET_MAX_BODY_BYTES`, default 8192; larger is 413 `body_too_large`) and validate it
  with the Pydantic model, mapping a `ValidationError` to 422 `invalid_request`. Authorizing before
  parsing keeps refusals independent of the body and lets every response from an allowed origin carry
  the CORS headers.
- Status codes: `missing_key`, `unknown_key`, `revoked_key` 401; `origin_not_allowed` 403;
  `rate_limited` 429 with `Retry-After`; `limiter_unavailable`, `store_unavailable`, `answer_unavailable`
  503. Bodies carry a fixed reason code, never input text.
- **Rule C1 (CORS).** `Access-Control-Allow-Origin` is set to the request's normalized origin only on
  responses to a request whose origin is bound to the key used; it is never `*`; credentials are never
  allowed; every response carries `Vary: Origin`; `Retry-After` is exposed
  (`Access-Control-Expose-Headers`). A preflight answers 204 with `Allow-Origin`, `Allow-Methods: POST`,
  `Allow-Headers: content-type, x-dalila-key`, `Max-Age: 600` when the origin is bound to some active
  key, and 403 with no CORS header otherwise. A preflight never touches the rate limit. Tests:
  `test_http.py::test_preflight_allowed_origin`, `::test_preflight_unknown_origin_403`,
  `::test_no_cors_header_on_wrong_origin`, `::test_never_wildcard`.
- Widget request body: `{"question": str, "context": {"zone_code": int|null, "lot_id": int|null,
  "language": "fr"|"ar"|"en"}}` (`extra="forbid"`); response: the `ConversationAnswer` JSON.

### The legacy format (`to_confirm`)

No example of the old format exists in the repository. The assumed format is inferred from the old log
table's columns and is marked `to_confirm` in the module README, in the route's docstring and in the
OpenAPI description:

- Request: `{"question": str, "lang": str (optional), "session_id": str (optional)}`. Unknown fields are
  ignored (`extra="ignore"`), so an old client sending more fields still works. `lang` outside fr, ar, en
  falls back to `fr`.
- Response 200: `{"success": true, "answer": str, "lang": "fr"|"ar"|"en", "session_id": str|null}`;
  `session_id` is echoed, never stored. Because the old format has no field for it, the provisional label
  is a localized prefix of `answer` (`[Réponse provisoire] `, `[إجابة مؤقتة] `, `[Provisional answer] `).
- Refusal: the status code of the table above, with `{"success": false, "answer": "", "error": "<reason
  code>"}`.
- Key: `X-Dalila-Key` header, required by default (Rule L1). Only for a key an admin flagged
  `legacy_origin_only` (AFI's own old site) is the site resolved from the `Origin` alone, so that site's
  pages can keep posting the old body unchanged, under the stricter origin-only limit.

### The widget script

`web/public/widget.js`, a classic script (an IIFE, ES2020, no dependency, under 32 KB, no absolute URL,
no key):

- Embedding: `<script src="https://<web origin>/widget.js" data-key="dlw_..." data-api="https://<api
  origin>" data-lang="fr" data-zone="12" defer></script>`. It reads its own attributes through
  `document.currentScript` at load. Without `data-key` or `data-api` it renders nothing and calls
  `console.warn` once with a fixed message.
- It defines the custom element `dalila-widget` (skipped if already defined, so a double load is
  harmless), appends exactly one instance to `document.body`, attaches a **closed** shadow root, and puts
  all its CSS in one `<style>` inside that root, starting with `:host{all:initial;` so inherited host
  styles do not leak in. It adds nothing to `document.head` and no global style, so nothing leaks out.
- **Rule S1 (host element pinned).** `:host` rules lose to the page's own rules on the host element (a
  page rule `dalila-widget{display:none!important}` would hide it). So the script also sets the host
  element's essential properties inline with `style.setProperty(name, value, "important")`: `display:
  block`, `position: fixed`, `z-index: 2147483000`, `inset: auto 16px 16px auto` (mirrored to the left
  for Arabic), `width: auto`, `height: auto`, `visibility: visible`; and a `MutationObserver` on the host's
  `style` attribute re-applies any of them whose value or priority changed (it writes only the differing
  properties, so it cannot loop). Test: `widget.test.ts::host_style_restored_after_page_changes_it`. The
  limit, stated in `widget/README.md`: this protects from accidental page CSS, not from a hostile host,
  which can always remove the element or use an `@layer` `!important` rule.
- Internal class names, fixed here because the test page reproduces them: `dw-launcher`, `dw-panel`,
  `dw-messages`, `dw-message`, `dw-badge`, `dw-sources`, `dw-followups`, `dw-form`, `dw-input`,
  `dw-send`, `dw-error`.
- `window.Dalila = { setContext, getContext, open, close, version }`. `setContext({zone, lot, language})`
  merges: `zone`/`lot` must be positive integers or `null` (anything else is ignored for that field);
  `language` must be fr, ar or en (anything else is ignored). A language change re-labels the UI at once
  and sets `dir="rtl"` and `lang="ar"` on the panel for Arabic, `dir="ltr"` otherwise.
- UI: a launcher button, a panel with the message list, a text input (max 1000 characters) and a send
  button; each answer shows a "provisional" badge when `provisional` is true, its sources, and its
  follow-ups as buttons that send that question. All dynamic text goes through `textContent`, never
  `innerHTML`.
- Calls `fetch(data-api + "/dalila/widget/ask", {method: "POST", credentials: "omit", headers:
  {"content-type": "application/json", "x-dalila-key": key}})` with a 15 s `AbortController` timeout;
  429 shows a localized "too many questions, retry later", any other failure a localized generic error.
- **DOM subset.** To stay testable without a DOM library, the script uses only: `document.currentScript`
  (`getAttribute`), `document.readyState`, `document.addEventListener("DOMContentLoaded")`,
  `document.createElement`, `document.body.appendChild`, `customElements.get/define`,
  `HTMLElement` subclassing with `connectedCallback`, `attachShadow`, `appendChild`, `replaceChildren`,
  `setAttribute`, `getAttribute`, `textContent`, `style.setProperty`, `style.getPropertyValue`,
  `style.getPropertyPriority`, `MutationObserver` (`observe` with `attributeFilter: ["style"]`,
  `disconnect`), `addEventListener` (click, submit, keydown),
  `Event.preventDefault`, input `value`, button `disabled`, `fetch`, `AbortController`, `setTimeout`,
  `clearTimeout`, `console.warn`. `web/tests/widget-fake-dom.ts` implements exactly this subset.

## Work units

All platform paths are relative to `platform/`. Every unit runs its own tests with `cd platform &&
pytest <paths> -rs` (or `cd web && npm test` / `npm run typecheck`). No unit installs anything.

### U1: contract, models, settings, store cases

- **Module:** `platform/modules/dalila_widget` (new)
- **Depends on:** none
- **Files:** `modules/dalila_widget/__init__.py`, `modules/dalila_widget/models.py`,
  `modules/dalila_widget/settings.py`, `modules/dalila_widget/contract.py`,
  `modules/dalila_widget/README.md`, `modules/dalila_widget/tests/__init__.py`,
  `modules/dalila_widget/tests/store_cases.py`, `modules/dalila_widget/tests/test_models.py`,
  `pyproject.toml` (add `"modules.dalila_widget",` after `"modules.dalila_semantic",` at line 92).
- **Change:**
  - `models.py`: every model and type named in the Approach (`Language`, `PageContext`,
    `ConversationRequest`, `RowSource`, `AggregateSource`, `AnswerSource` (discriminated union on
    `kind`), `FollowUp`, `ConversationAnswer`, `SiteKey` (with `legacy_origin_only` and
    `legacy_origin_rate_limit_per_minute`), `IssuedKey`,
    `SiteAccess`, `LegacyChatRequest`, `LegacyChatResponse`, `LegacyChatRefusal`), all frozen Pydantic
    models; `MAX_QUESTION_CHARS = 1000`; exceptions `AccessRefused(reason, retry_after: int | None)` with
    `reason: Literal["missing_key", "unknown_key", "revoked_key", "origin_not_allowed", "rate_limited",
    "limiter_unavailable", "store_unavailable"]`, `KeyRefused(reason)` with `Literal["site_invalid",
    "no_origin", "too_many_origins", "invalid_origin", "origin_taken", "rate_limit_out_of_range",
    "unknown_key", "already_revoked", "audit_unavailable"]`; Protocols `ConversationPort`, `KeyStore`
    (`insert(record: StoredKey) -> None` raising `KeyRefused("origin_taken")`, `get(key_id) -> StoredKey |
    None`, `revoke(key_id, at, by) -> StoredKey` raising `KeyRefused("unknown_key"|"already_revoked")`,
    `list() -> list[StoredKey]`, `find_active_by_origin(origin) -> StoredKey | None`,
    `set_legacy_origin_only(key_id, enabled, limit) -> StoredKey` raising
    `KeyRefused("unknown_key"|"already_revoked")`), `RateLimiter` (`hit(bucket: str, limit: int) ->
    RateDecision(allowed: bool, retry_after: int)`; the bucket is `<key_id>` or
    `<key_id>:origin-only`). `StoredKey` is
    `SiteKey` plus `secret_sha256`, internal (not re-exported by the contract).
  - `settings.py`: `BaseSettings` with `env_prefix="DALILA_WIDGET_"`, like
    `modules/dalila_activities/settings.py`: `store: Literal["db", "memory"] = "db"`, `limiter:
    Literal["redis", "memory"] = "redis"`, `default_rate_limit: int = 30`,
    `legacy_origin_rate_limit: int = 10`, `max_body_bytes: int = 8192`; cached `get_settings()`.
  - `contract.py`: re-exports the public models and exceptions, and defines `ask`, `answer_legacy`,
    `authorize`, `allowed_preflight_origin(origin: str | None) -> str | None`, `use_conversation_port`,
    `issue_site_key`, `revoke_site_key`, `set_legacy_origin_only`, `list_site_keys`, `health`, each a
    one-line delegation to `modules.dalila_widget.service` imported inside the function body (the service
    lands in U6). `SCHEMA = "dalila_widget"`.
  - `README.md` (French): purpose, the port and how #30 plugs in (in prose, no issue number in code), the
    key lifecycle and CLI, the embedding snippet, the legacy format marked `to_confirm`, settings.
  - `tests/store_cases.py`: functions `case_*(store)` against the `KeyStore` Protocol, used by U2 and U3:
    insert and get round-trip; list order by `issued_at`; revoke sets `revoked_at`/`revoked_by`; revoke of
    an unknown id and a second revoke refused; `find_active_by_origin` finds an active key and ignores a
    revoked one; `case_origin_taken_by_active_key`; `case_origin_free_after_revoke`; a new record has
    `legacy_origin_only` false; `set_legacy_origin_only` on and off round-trips, and is refused on an
    unknown or revoked key.
- **Tests:** `test_models.py`: question of 0, 1, 1000, 1001 characters (whitespace-only refused);
  `PageContext` refuses 0, negative and non-integer ids and an unknown language; `extra="forbid"` on the
  widget body, `extra="ignore"` on `LegacyChatRequest`; `SiteKey` has no field containing `hash` or
  `secret`; `AnswerSource` parses a row source and an aggregate source by `kind` and refuses a negative
  count.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_widget/tests/test_models.py -rs`
  green.

### U2: keys, origins, memory store

- **Module:** `platform/modules/dalila_widget`
- **Depends on:** U1
- **Files:** `modules/dalila_widget/origins.py`, `modules/dalila_widget/keys.py`,
  `modules/dalila_widget/store.py`, `modules/dalila_widget/tests/test_origins.py`,
  `modules/dalila_widget/tests/test_keys.py`, `modules/dalila_widget/tests/test_store_memory.py`.
- **Change:**
  - `origins.py`: `normalize_origin(value: str) -> str` raising `ValueError` per the Approach rules.
  - `keys.py`: pure functions with injected collaborators: `new_key() -> tuple[str, str, str]` (full key,
    key_id, sha256 hex); `parse_key(value) -> tuple[str, str] | None`; `issue(*, store, record_audit,
    site, allowed_origins, issued_by, rate_limit_per_minute, default_rate_limit, now) -> IssuedKey`;
    `revoke(*, store, record_audit, key_id, revoked_by, now) -> SiteKey`; `set_legacy_origin_only(*,
    store, record_audit, key_id, enabled, set_by, rate_limit_per_minute, default_legacy_limit, now) ->
    SiteKey` (limit 1 to 600 and at most the key's own limit, `None` takes the default capped at the key's
    limit); `resolve(*, store, key, origin, mode) -> SiteAccess` (steps 1 and 2 of the authorization order
    and Rule L1; no rate limit here; `SiteAccess.origin_only` is true only for a Rule L1 resolution, and
    carries the limit and bucket to use). `site` is 1 to 200 printable characters. `record_audit` is called
    before `store.insert`/`store.revoke`/`store.set_legacy_origin_only`; if it raises,
    `KeyRefused("audit_unavailable")` and nothing is stored.
  - `store.py`: `MemoryKeyStore` implementing `KeyStore` with a `threading.Lock`.
- **Tests:** `test_origins.py`: accepted `https://a.example`, `https://A.Example:443` normalizes to
  `https://a.example`, `http://localhost:8080`, `http://127.0.0.1`; refused `http://a.example`, `*`,
  `null`, `https://a.example/path`, `https://a.example?x=1`, `https://u@a.example`, `ftp://a.example`,
  empty. `test_keys.py`: the stored record holds the sha256, never the key; the key round-trips through
  `resolve`; a key with one character changed is `unknown_key`; malformed keys (`dlw_`, wrong id length,
  no secret) are `unknown_key` without a store lookup; revoked is `revoked_key`; origins 0 and 21
  refused, 1 and 20 accepted; rate limit 0 and 601 refused, 1 and 600 accepted, `None` takes the default;
  `origin_taken` for an origin of an active key, accepted after revoke; widget mode without key
  `missing_key`, without origin `origin_not_allowed`; legacy mode without key and with the origin of an
  unflagged key is `missing_key`; with the origin of a flagged key it resolves with `origin_only` true and
  the origin-only limit; legacy without key and without origin is `missing_key`; legacy with a key and
  no origin resolves with `origin_only` false; `set_legacy_origin_only` limit 0 and 601 refused, a limit
  above the key's own refused, `None` gives 10 (or the key's limit if lower), refused on a revoked key;
  audit failure stores nothing (issue, revoke and flag); `caplog` of an issue never contains the key.
  `test_store_memory.py` runs every `store_cases.case_*`.
- **Done when:** `cd platform && pytest modules/dalila_widget/tests/test_models.py
  modules/dalila_widget/tests/test_origins.py modules/dalila_widget/tests/test_keys.py
  modules/dalila_widget/tests/test_store_memory.py -rs` green.

### U3: SQL store and migrations

- **Module:** `platform/modules/dalila_widget`
- **Depends on:** U1
- **Files:** `modules/dalila_widget/adapters/__init__.py`, `modules/dalila_widget/adapters/sql.py`,
  `modules/dalila_widget/migrations/dalila_widget_0001_schema.py`,
  `modules/dalila_widget/migrations/dalila_widget_0002_tables.py`,
  `modules/dalila_widget/tests/test_store_sql.py`, `kernel/tests/test_migrations_all.py` (one entry in
  `EXPECTED_RELATIONS`, lines 33-57).
- **Change:** follow `modules/dalila_activities/adapters/sql.py` and its migrations. Tables in schema
  `dalila_widget`: `site_keys(key_id text pk, site text, secret_sha256 text, rate_limit_per_minute int,
  legacy_origin_only bool not null default false, legacy_origin_rate_limit_per_minute int null,
  issued_at timestamptz, issued_by text, revoked_at timestamptz null, revoked_by text null)` and
  `site_key_origins(key_id text fk site_keys, origin text, active bool)` with a unique partial index on
  `origin` where `active`. `SqlKeyStore(engine)` implements `KeyStore`; `insert` writes both tables in one
  transaction and maps the unique violation to `KeyRefused("origin_taken")`; `revoke` sets `revoked_*` and
  `active = false` in one transaction; `make_engine()` like `dalila_activities`. Check whether
  `inventory_differences` lists indexes; add the index name to `EXPECTED_RELATIONS` only if it does.
- **Tests:** `test_store_sql.py` runs every `store_cases.case_*` on a `temporary_database()` migrated with
  `kernel.migrations`, following `modules/dalila_activities/tests/test_store_sql.py`; plus two
  concurrent inserts of the same origin: exactly one succeeds.
- **Done when:** `cd platform && pytest modules/dalila_widget/tests/test_models.py
  modules/dalila_widget/tests/test_store_sql.py kernel/tests/test_migrations_all.py -rs` green with
  PostgreSQL up.

### U4: rate limiter

- **Module:** `platform/modules/dalila_widget`
- **Depends on:** U1
- **Files:** `modules/dalila_widget/limiter.py`, `modules/dalila_widget/tests/test_limiter.py`.
- **Change:** `MemoryLimiter(clock: Callable[[], float])` and `RedisLimiter(url, clock, prefix=...)` per
  the Approach; the Redis client is built like `modules/proc_conversation/store.py:49` with short
  timeouts; any `redis.exceptions.RedisError` becomes `AccessRefused("limiter_unavailable")`.
- **Tests:** both limiters, with an injected clock: limit N allows N hits and refuses hit N+1; limit 1;
  the last instant of a window (`window_start + 59.999`) still counts in it, `window_start + 60` opens a
  new window; `retry_after` is the seconds to the window end, at least 1; two buckets (two keys, or
  `<key_id>` and `<key_id>:origin-only`) do not share a count.
  Redis tests use a unique prefix per test and delete their keys, and skip without Redis like
  `app/tests/test_bus.py:21-23` (CI has Redis, so they run there). A `RedisLimiter` pointed at a closed
  port refuses with `limiter_unavailable` (fail closed).
- **Done when:** `cd platform && pytest modules/dalila_widget/tests/test_models.py
  modules/dalila_widget/tests/test_limiter.py -rs` green with Redis up.

### U5: deterministic answerer

- **Module:** `platform/modules/dalila_widget`
- **Depends on:** U1
- **Files:** `modules/dalila_widget/ports.py`, `modules/dalila_widget/phrases.py`,
  `modules/dalila_widget/answerer.py`, `modules/dalila_widget/tests/test_answerer.py`,
  `modules/dalila_widget/tests/test_phrases.py`.
- **Change:**
  - `ports.py`: `DalilaReads` Protocol and a default implementation calling only
    `modules.dalila_tools.contract` (`lot_sheet`, `zone_sheet`, `search_lots`, `zone_proximity`) and
    `modules.dalila_data.contract` (`list_zones(visible_only=True)`).
  - `phrases.py`: the fr, ar and en templates, the provisional prefixes, the intent keyword sets,
    `normalize(text)` and `format_number(value: Decimal | int, language) -> str` (fr and ar: narrow
    no-break space thousands separator and comma decimal, Western digits; en: comma thousands and dot
    decimal).
  - `answerer.py`: `DeterministicAnswerer(reads: DalilaReads)` implementing `ConversationPort` per the
    Approach.
- **Tests:** with a fake `DalilaReads` returning frozen models built like `FakeReads` in
  `modules/dalila_tools/tests/test_search.py`: lot context wins over zone context; zone context wins over a
  zone named in the question; a zone named in French and one named in Arabic are both found, with and
  without accents/diacritics; a name inside a longer word does not match; two equal-length matches give
  the ambiguous answer with follow-ups; each intent in each language picks the right tool; no zone gives
  the help answer with three follow-ups; `DataNotImported` gives its answer with no sources; every
  answer is `provisional=True` and `answerer == "deterministic-v1"`; sources carry the `RowRef`s used as
  `RowSource`s; `::test_truncated_search_cites_aggregate` (a search whose total exceeds the returned lots
  carries one `AggregateSource` with the tool's filter words and total count, and no row sources);
  `::test_empty_search_cites_aggregate` (a search with total 0 gives the neutral answer and one
  `AggregateSource` with count 0); `::test_hidden_zone_and_unknown_zone_same_answer` (Rule H1: an empty
  search on a hidden zone and on an unknown zone, both returned as empty results with the same zone code,
  give equal answers, text and sources; `SubjectNotFound` with each of its four reasons gives that same
  text, with no sources); no answer contains the question text (a question holding a sentinel string); no
  answer contains a state code meaning or a price. `test_phrases.py`: the three languages have the same
  template keys; `format_number` of 0, 999, 1000, 1234.5, 1000000 per language.
- **Done when:** `cd platform && pytest modules/dalila_widget/tests/test_models.py
  modules/dalila_widget/tests/test_answerer.py modules/dalila_widget/tests/test_phrases.py -rs` green.

### U6: service

- **Module:** `platform/modules/dalila_widget`
- **Depends on:** U2, U3, U4, U5
- **Files:** `modules/dalila_widget/service.py`, `modules/dalila_widget/tests/test_service.py`,
  `modules/dalila_widget/tests/test_gate.py`, `modules/dalila_widget/tests/test_no_model.py`.
- **Change:** `store()` (memory or `SqlKeyStore(_engine())`, like `modules/dalila_activities/service.py`),
  `limiter()`, the current port (default `DeterministicAnswerer(default reads)`), `_reset_for_tests()`;
  the service side of every contract function: `authorize` = `keys.resolve` then `limiter().hit` on the
  bucket and limit `SiteAccess` names (`<key_id>` and the key's limit, or `<key_id>:origin-only` and the
  origin-only limit), mapping a store `SQLAlchemyError` to `store_unavailable`; `ask` = redact (Rule P1)
  then `port.answer`; `answer_legacy(body, ...)` builds a `ConversationRequest(channel="legacy")`, calls
  `ask`, and builds `LegacyChatResponse` with the provisional prefix when `provisional`;
  `issue_site_key`/`revoke_site_key`/`set_legacy_origin_only` pass `audit.record` (through
  `modules.audit.contract`) as
  `record_audit`; `health()` returns a `ModuleHealth` like `dalila_activities`. Logs carry only key ids,
  reason codes and counts.
- **Tests:** `test_service.py::test_port_receives_redacted_question` (a spy port receives a question with
  a phone number and an e-mail removed), `::test_question_never_logged` (`caplog` holds no part of the
  question), `::test_use_conversation_port_and_restore`, `::test_legacy_prefix_per_language`,
  `::test_legacy_lang_fallback`. `test_gate.py` (memory store and memory limiter, injected clock):
  `::test_revoked_key_refused`, `::test_wrong_origin_refused` (and its quota untouched),
  `::test_rate_limit_boundary` (N allowed, N+1 `rate_limited` with `retry_after`, next window allowed),
  `::test_limiter_down_fails_closed`, `::test_legacy_origin_only_refused_without_flag` (legacy mode, no
  key, origin of an active unflagged key: `missing_key`, no quota spent),
  `::test_legacy_origin_only_with_flag_answered_and_limited` (after `set_legacy_origin_only(enabled=True)`
  with limit 2: two origin-only requests allowed, the third `rate_limited`, while requests with the key
  itself still pass on the key's own bucket; switching the flag off refuses the next origin-only request).
  `test_no_model.py::test_package_imports_no_model_path` (Rule P2).
- **Done when:** `cd platform && pytest modules/dalila_widget -rs` green (alone in its wave: only its own
  and its dependencies' tests exist then).

### U7: HTTP adapter and admin CLI

- **Module:** `platform/modules/dalila_widget`
- **Depends on:** U6
- **Files:** `modules/dalila_widget/adapters/http.py`, `modules/dalila_widget/__main__.py`,
  `modules/dalila_widget/tests/test_http.py`, `modules/dalila_widget/tests/test_cli.py`.
- **Change:** the router per the HTTP section (sync handlers, raw `Request`, authorize before body,
  Rule C1, reason codes). `__main__.py` following `modules/dalila_activities/__main__.py`: `issue --site S
  --origin O [--origin O2 ...] [--rate-limit N] --by WHO` prints the key once and the record; `revoke
  --key-id ID --by WHO`; `legacy-origin-only --key-id ID (--on | --off) [--rate-limit N] --by WHO`;
  `list` prints records without keys (with the flag and limits); exit codes 0, 1 (refused, reason
  printed), 2 (usage).
- **Tests:** `test_http.py` mounts the router on a bare `FastAPI()` with the memory store and limiter:
  a 200 answer with CORS headers for an allowed origin; 401 for missing, unknown and revoked keys; 403
  and no `Access-Control-Allow-Origin` for a wrong origin; 429 with `Retry-After` at limit + 1; 413 above
  `max_body_bytes`; 422 for an invalid body, carrying CORS headers; `::test_preflight_allowed_origin`,
  `::test_preflight_unknown_origin_403`, `::test_no_cors_header_on_wrong_origin`, `::test_never_wildcard`,
  `::test_refusal_never_calls_port`; legacy: the old body with extra fields answers `{"success": true,
  ...}` and echoes `session_id`; `::test_legacy_origin_only_refused_without_flag` (no key, registered
  origin, flag off: 401 `missing_key` in the legacy refusal shape);
  `::test_legacy_origin_only_with_flag_answered_and_limited` (flag on: 200, then 429 with `Retry-After`
  past the origin-only limit); legacy with key and no origin; legacy refusal shape `{"success": false,
  "answer": "", "error": ...}`; a third-party origin (`http://localhost:8080`) calls the widget route end
  to end. `test_cli.py`: issue, list (no key in output), `legacy-origin-only --on` then `--off`, revoke, a
  second revoke exits 1, bad arguments exit 2.
- **Done when:** `cd platform && pytest modules/dalila_widget -rs` green (alone in its wave).

### U8: app wiring

- **Module:** `platform/app`
- **Depends on:** U7
- **Files:** `app/api.py`, `app/access.py`, `app/tests/test_access.py`,
  `app/tests/test_dalila_widget_wiring.py`.
- **Change (minimal lines in the shared files):**
  - `app/api.py`: one import line `from modules.dalila_widget.adapters.http import router as
    widget_router`; `"dalila_widget",` appended to `MODULES` after `"dalila_semantic",` (line 49) with a
    `# Dalila (widget)` comment; `widget_router` appended to the include tuple at lines 67-70.
  - `app/access.py`: `"dalila_widget"` appended to `_HEALTH_MODULES` (after `"dalila_semantic"`, line
    41); four `PUBLIC` entries:
    `("POST", "/dalila/widget/ask")`, `("OPTIONS", "/dalila/widget/ask")`, `("POST", "/carte/chatbot")`,
    `("OPTIONS", "/carte/chatbot")`, with a one-line comment that the key and origin are checked inside
    the module.
  - `app/tests/test_access.py`: `"dalila_widget"` appended to `_HEALTH`; the four literal entries as
    `"public"`; `+ 5` appended to the sum at line 273 (90 on `2456298`, so 95; if main has moved again,
    add 5 to whatever it is then) with its note in the trailing comment.
- **Tests:** `test_dalila_widget_wiring.py` through the real `app` with `DALILA_WIDGET_STORE=memory` and
  `DALILA_WIDGET_LIMITER=memory` and `service._reset_for_tests()`: an anonymous request with a valid key
  and origin gets 200; a revoked key 401; a wrong origin 403; the preflight 204; `/health/dalila_widget`
  answers; `::test_no_key_management_route` (no app route path under `/dalila/widget` or `/carte`
  other than the four above). The existing `test_access.py` tests must pass unchanged in logic.
- **Done when:** `cd platform && lint-imports && pytest app modules/dalila_widget -rs` green.

### U9: widget script

- **Module:** `web/`
- **Depends on:** none (it codes against the HTTP contract written in this plan)
- **Files:** `web/public/widget.js`, `web/tests/widget-fake-dom.ts`, `web/tests/widget.test.ts`,
  `web/tests/health.test.ts` (replace the test at lines 85-91), `docs/docker.md` (line 359-360).
- **Change:** the script per "The widget script". `widget-fake-dom.ts` implements the DOM subset and a
  `loadWidget({attributes, fetch})` helper that evaluates `public/widget.js` with `node:vm` in a context
  holding the fakes, and returns the fake `document`, the `Dalila` global and the recorded fetch calls.
  `health.test.ts`: the placeholder test becomes "widget script is served from public, under 32 KB, holds
  no absolute URL and no key" (`/https?:\/\//` and `/dlw_[0-9a-f]{12}_/` absent). `docs/docker.md:359`:
  the widget is the real script, embedding described in `widget/README.md`.
- **Tests:** `widget.test.ts`: one `dalila-widget` element appended to `body` and nothing to `head`; a
  second load defines nothing twice and adds no second element; the only `<style>` is inside the shadow
  root and starts with `:host{all:initial`; no `data-key` or no `data-api` renders nothing and warns once;
  `setContext({language: "ar"})` sets `dir="rtl"` and `lang="ar"` and Arabic labels, back to `ltr` for
  `fr` and `en`; invalid `zone`/`lot`/`language` values are ignored field by field; a submit posts to
  `<data-api>/dalila/widget/ask` with `credentials: "omit"`, the `x-dalila-key` header and the current
  context; an answer text holding `<img src=x onerror=...>` is rendered as text (no element created); a
  provisional answer shows the badge; a follow-up click sends its question; 429 and a network failure
  show the localized messages; a question over 1000 characters is not sent;
  `host_style_restored_after_page_changes_it` (the host carries the Rule S1 properties as `important`;
  the test overwrites `display` to `none` and `visibility` to `hidden`, triggers the fake observer, and
  finds them restored; an unrelated property the page sets is left alone); a row source and an aggregate
  source (filter words and count) both render as text.
- **Done when:** `cd web && npm run typecheck && npx vitest run tests/widget.test.ts tests/health.test.ts`
  green.

### U10: third-party test page and embedding guide

- **Module:** `widget/`
- **Depends on:** U9 (the page reproduces the widget's internal class names and embedding attributes as
  U9 built them; the names are fixed in "The widget script")
- **Files:** `widget/README.md`, `widget/test-page/index.html`, `web/tests/widget-page.test.ts`.
- **Change:** `index.html` is a deliberately hostile host page: global rules on `*`, `div`, `button`,
  `input`, `:root` (fonts, colours, `!important` sizes, `direction: rtl` on `body`), rules on the
  element name `dalila-widget` itself (`display`, `position`, `width`, `visibility` with `!important`, to
  exercise Rule S1), an element of its own carrying every internal class name listed in "The widget
  script" (`dw-launcher` ... `dw-error`), and buttons calling `Dalila.setContext` for each
  language and a sample zone; one `<script>` tag pointing at `http://localhost:3000/widget.js` with
  `data-api="http://localhost:8000"` and `data-key="REPLACE_WITH_ISSUED_KEY"`. `README.md` (French): the
  embedding snippet and attributes, `Dalila.setContext`, how an admin issues a key (`python -m
  modules.dalila_widget issue --site ... --origin http://localhost:8080 --by ...`), how to serve the test
  page (`python3 -m http.server 8080 -d widget/test-page`), and what to check by eye; the limit of Rule S1
  (protection from accidental page CSS, not from a hostile host that removes the element or uses an
  `@layer` `!important` rule); the legacy route needs a key unless an admin flags AFI's own old site
  `legacy_origin_only`; replaces the placeholder text (the key in the snippet is a public site key, not a
  secret).
- **Tests:** `widget-page.test.ts` reads `../../widget/test-page/index.html`: exactly one `<script>` with
  `src` ending in `/widget.js`, `data-key` equal to the placeholder (no real key committed), `data-api`
  present, hostile global CSS present including a rule on `dalila-widget`, and every internal class name
  of the widget present; it also reads `../public/widget.js` and checks that each of those class names
  occurs in it (so a rename in the script fails here).
- **Done when:** `cd web && npx vitest run tests/widget-page.test.ts tests/widget.test.ts
  tests/health.test.ts` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U9 | No dependency; U1 is in `platform/`, U9 in `web/` and `docs/docker.md` |
| 2 | U2, U3, U4, U5, U10 | U2-U5 need only U1's models and store cases, U10 needs U9's class names; disjoint new files; only U3 touches a shared platform file |
| 3 | U6 | Needs U2, U3, U4, U5 |
| 4 | U7 | Needs U6 |
| 5 | U8 | Needs U7; the only unit editing `app/` |

Acceptance is scoped: each unit's "Done when" runs only its own tests and its dependencies' tests, never
a same-wave peer's (a peer's files may be half-written while it runs). The full suites run at the gates
between waves.

## Test strategy

- The spec is this plan's Approach; each stated rule (P1, P2, K1, L1, A1, C1, H1, S1) and each boundary (question
  length 1000/1001, origins 1/20/21, rate limit 0/1/600/601, limit N/N+1, window edge at 59.999/60 s) has
  a named test written from the rule, not from the code.
- Platform: `cd platform && lint-imports && pytest -rs`. SQL store and migration tests need PostgreSQL,
  Redis limiter tests need Redis: both run in CI (it starts them) and never need AFI's data. No test in
  this plan needs the `afi_data` or `dalila_dump` keyword, so none may skip in CI.
- Web: `cd web && npm run typecheck && npm test && npm run build`. The fake DOM proves the widget's own
  behaviour and that it adds nothing outside its shadow root; it cannot prove the browser's style cascade.
  That last point (host CSS not leaking in, widget CSS not leaking out, RTL rendering) is proved by the
  third-party test page in a real browser, in Verification below.
- Images: unchanged scripts; `scripts/docker/smoke.sh` still checks `/widget.js` (200, JavaScript).

## Edge cases

- First run: no key issued. Every widget request is 401; every preflight is 403.
- A key revoked while a page is open: the next request is 401 and the widget shows the generic error.
- The same origin listed twice in one issue call: normalized and de-duplicated, counts once.
- `https://a.example` and `https://a.example:443` are the same origin; `http://localhost:8080` and
  `http://localhost:3000` are different.
- Rate limit exactly at the window boundary; two keys in the same second; Redis down (fail closed, 503).
- Preflight for an origin whose only key was revoked: 403.
- A legacy caller without key and without `Origin` (server side): 401 `missing_key`; it must be given a key.
- A legacy caller without key from a registered but unflagged origin: 401 `missing_key` (Rule L1).
- A flagged key revoked: origin-only requests stop at once (revocation clears `active`, so the origin no
  longer resolves).
- No Dalila import yet: the answerer answers "data not available yet", never a 500.
- A hidden zone in the page context: an empty search or `SubjectNotFound("zone_hidden")`, both the same
  neutral answer as an unknown zone (Rule H1), revealing nothing.
- A search truncated at 5 lots, or empty: its provenance is the tool's aggregate citation (filter, count).
- A host page that styles or hides `dalila-widget`: the inline `!important` properties win and are
  re-applied (Rule S1); a page that removes the element is out of reach by design.
- Arabic question with diacritics or tatweel naming a zone; a French name without its accents.
- The widget script loaded twice, or loaded before `<body>` exists (it waits for `DOMContentLoaded`
  before appending; the fake DOM test covers a `readyState` of `loading`).
- An answer or follow-up holding HTML: rendered as text.

## Project rules

- **Numbers from code.** Every number in an answer is read from `dalila_tools`/`dalila_data` and formatted
  by `phrases.format_number`; rate limits and windows are computed. No model is involved (Rule P2).
- **Humans decide.** Nothing here awards, approves, signs, notifies or pays. Key issuance and revocation
  are deliberate admin acts through the contract and the CLI, audited.
- **Data protection.** Rule P1: the question is redacted by `guards` before the port, never logged,
  stored or audited. No model call at all with the deterministic answerer; when #30 plugs in, its calls go
  through `inference` by task name as its own plan requires. The personal `chatbot_*` tables are neither
  read nor written. Keys are stored hashed. The widget sends nothing to any other party.
- **Citations.** Not touched: the answerer makes no legal statement. Its facts carry data provenance
  (table, column, row, data version; or table, filter, count for an aggregate).
- **Languages.** Widget and answers in French, Arabic (RTL) and English; code and identifiers in English;
  module README and widget guide in French.
- **Module boundaries.** `dalila_widget` imports other modules only through `modules.guards.contract`,
  `modules.audit.contract`, `modules.dalila_tools.contract`, `modules.dalila_data.contract`; the app imports
  its router like every module's. `lint-imports` gates it (U1 registers the module).
- **No secret in the repository.** The test page holds a placeholder; real keys exist only in the database
  as hashes and once on the admin's terminal.

## Interaction surface

- **Contracts consumed:** `dalila_tools.contract` (`lot_sheet`, `zone_sheet`, `search_lots`,
  `zone_proximity`), `dalila_data.contract` (`list_zones`), `guards.contract.redact_personal_data`,
  `audit.contract.record`. None of them changes.
- **Contract provided:** `dalila_widget.contract`; its only planned future consumer is #30 (through
  `use_conversation_port`) and possibly #32 (the website may embed the same widget).
- **Shared files:** `app/api.py` (3 lines), `app/access.py` (5 lines), `app/tests/test_access.py`
  (6 lines), `pyproject.toml` (1 line), `kernel/tests/test_migrations_all.py` (1 entry),
  `web/tests/health.test.ts` (1 test), `docs/docker.md` (1 line). These are the files the parallel #42
  session is most likely to touch too; the edits are appends, so a rebase conflict is a line-order merge.
- **Schema:** new schema `dalila_widget` with `site_keys` and `site_key_origins`; the migration test and
  the `migrate` compose service pick it up automatically (`kernel/migrations/__init__.py:40`).
- **Roles:** the four routes are `PUBLIC` in `POLICY` (no session); access is decided inside the module
  by key and origin. No role can manage keys over HTTP. The role matrix tests skip public routes.
- **Events and jobs:** none; no event emitted or consumed, no worker job.
- **Screens:** none of the web app's screens change. The widget is a separate script on third-party pages;
  the web image serves it unchanged in place (`/widget.js`).
- **Deployment:** the API is bound to `127.0.0.1` by default (`docker-compose.yml:95`); a public widget
  needs the API reachable from the internet (Railway or a reverse proxy). That is an operations step, not
  code here.

## Risks and open questions

- Open blocker issue: **#30** (guided conversation agent) is open. This plan does not wait for it: it
  assumes only the port defined here (`ConversationPort.answer(ConversationRequest) ->
  ConversationAnswer`), which #30 implements and registers with `use_conversation_port`.
- Non-blocking, `to_confirm`: **the legacy format**. No example exists in the repository; the assumed
  format above is inferred from the old log table's columns. Proceeding on it; AFI should confirm it with
  one real request and response from the old site. A mismatch changes only the two legacy models and the
  legacy tests.
- Non-blocking: **how the old site authenticates**. Ruled (audit round 1): a key by default; AFI's own old
  site may be flagged `legacy_origin_only` by an admin if its pages cannot send a key.
- Non-blocking: **prices in public answers**. The answerer shows none (zone unit prices exist in the data);
  AFI decides whether a public, provisional answer may quote them.
- Non-blocking: **key rotation** is revoke-then-issue, with a short gap; overlapping keys per origin can be
  a follow-up if AFI needs zero-gap rotation.
- Risk: the `Origin` header binds keys only for browsers; a non-browser client can forge it. Widget keys
  are public by nature (they sit in the page source); the per-key rate limit and revocation bound the abuse.
- **Residual risk, to be repeated in the PR (Rule L1):** for a key flagged `legacy_origin_only`, a
  non-browser client can forge that site's `Origin` and get answers on `/carte/chatbot` without any key.
  It is bounded by the stricter origin-only limit (default 10 a minute, its own bucket, so it cannot
  exhaust the key's main quota), by switching the flag off, and by revoking the key; only provisional,
  public facts are exposed.
- Risk (Rule S1): inline `!important` properties beat ordinary page rules on the host element, but not a
  page that removes the element or declares `!important` in a cascade layer. Stated in `widget/README.md`.
- Risk: a fixed window allows up to twice the limit across a window boundary. Accepted for a
  provisional, read-only answerer.
- Risk: no DOM library in `web/`. The fake DOM keeps the widget to a stated API subset; adding `happy-dom`
  later would let the tests drop the fake, but it needs a lockfile change the units cannot make.

## Verification

1. Quality gates: `cd platform && lint-imports && pytest -rs` (PostgreSQL and Redis up);
   `cd web && npm run typecheck && npm test && npm run build`.
2. Real path, locally with `docker compose up`:
   - issue a key: `docker compose exec api python -m modules.dalila_widget issue --site test-page
     --origin http://localhost:8080 --by admin`; copy the printed key into the test page;
   - `python3 -m http.server 8080 -d widget/test-page`, open `http://localhost:8080`;
   - check: the launcher appears (despite the page's `!important` rules on `dalila-widget`) and looks the
     same as without the hostile CSS; the page's own styles are
     unchanged; asking "lots" with a zone context answers with the provisional badge, sources and
     follow-ups; the Arabic button flips the panel right to left; English works;
   - `curl -i -X POST localhost:8000/carte/chatbot -H 'Origin: http://localhost:8080' -H
     'content-type: application/json' -d '{"question":"...","lang":"fr","session_id":"s1"}'` without a
     key returns 401; with `-H 'X-Dalila-Key: <key>'` it returns `{"success": true, ...}` with the
     provisional prefix; after `python -m modules.dalila_widget legacy-origin-only --key-id <id> --on --by
     admin`, the keyless curl answers too, and the eleventh within a minute returns 429;
   - revoke the key; the widget's next question shows the error and the curl returns 401; the same curl
     with `Origin: http://evil.localhost` returns 403 without `Access-Control-Allow-Origin`.
3. Regression signs after merge: `test_access.py` failing on a route count (a later route added without
   its literal entry), `/widget.js` failing the smoke check, a 405 on preflight (an `OPTIONS` route lost).

## Out of scope

- The conversation agent (#30), the website (#32), the mobile app (#37), the project study PDF (#42).
- An admin screen for keys (the contract and the CLI are the admin path for now).
- Storing visitor conversations (the old site's log tables stay unread and unwritten).
- Exposing the API publicly (deployment).

## Design review

Round 1 of the Codex audit and red team (`gpt-6.1-sol`, effort `max`). The decision-maker posted rulings
on #33 ("Ruling after audit round 1"); there is no round 2. The plan was then rebased onto `origin/main`
`2456298` (#188, #190: `dalila_semantic` merged, so the anchors in `api.py`, `access.py`,
`test_access.py` and `pyproject.toml` moved, and the literal policy count is now 90).

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *Legacy route bypassed key verification* (red team, major): a keyless request with a registered
    `Origin` was answered. Now Rule L1: the legacy route requires `X-Dalila-Key` by default; origin-only
    answering is a per-key flag `legacy_origin_only`, off by default, set only by an admin through
    `set_legacy_origin_only` (contract and CLI), audited, with its own stricter limit (default 10 a
    minute) in its own bucket. Tests `test_legacy_origin_only_refused_without_flag` and
    `test_legacy_origin_only_with_flag_answered_and_limited` in `test_gate.py` and `test_http.py`. The
    residual risk (forged `Origin` from non-browser clients, bounded by the limit, the flag and
    revocation) is stated under Risks, to be repeated in the PR.
  - *Host CSS could hide the widget* (audit and red team, major): `:host` rules lose to page rules on the
    host element. Now Rule S1: essential host properties (display, position, z-index, inset, size,
    visibility) are set inline with `!important` and re-applied by a `MutationObserver` on the `style`
    attribute. Test `host_style_restored_after_page_changes_it` in the fake DOM; the test page now attacks
    `dalila-widget` itself; the README states the limit (accidental CSS, not a hostile host).
  - *Aggregate provenance lost* (audit major, red team minor): sources are now `RowSource | AggregateSource`
    mirroring `RowRef`/`AggregateRef`. Tests `test_truncated_search_cites_aggregate` and
    `test_empty_search_cites_aggregate`; the widget renders both.
  - *Hidden-zone search does not raise* (audit, minor): confirmed against `dalila_tools/search.py`. Now
    Rule H1: one neutral answer for an empty result and for `SubjectNotFound` of any reason. Test
    `test_hidden_zone_and_unknown_zone_same_answer`.
  - *Same-wave verification dependencies* (audit, major): U10 now depends on U9 and moved to wave 2; U9
    fixes the internal class names U10 reproduces, and U10's test checks them against the script. Every
    unit's "Done when" now runs only its own and its dependencies' tests.
  - Anchors refreshed after the rebase; U1's note that the service "lands in U5" corrected to U6.
- **Raised and rejected:** *unit sizes* (audit, minor: U1 nine files, U2 and U3 six). Accepted as they are
  by the ruling: the extra files are small new test files, `__init__.py` and one-line shared edits, and each
  unit reads few existing files.
- **Could not be checked:** live HTTP, CORS, SQL and Redis behaviour and real browser rendering (nothing is
  built yet; covered by the named tests and the Verification steps); the real legacy format (no example in
  the repository; it stays `to_confirm`).
