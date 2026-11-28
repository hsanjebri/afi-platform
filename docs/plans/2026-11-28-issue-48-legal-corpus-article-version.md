# Rassed: legal corpus indexed by article and version

- **Issue:** #48 (kata `j4mq`)
- **Status:** Audited (round 1: SOUND WITH FIXES from both runs; fixes applied)
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_legal` (main), `platform/app` (route mounting, permission table, CLI),
  `platform/kernel` (one settings field, migration inventory test), `platform/conftest.py`, `.env.example`, `README.md`
- **Plan item:** R1-07 (`docs/PLAN.md:154`)
- **Base:** `origin/main` at `dff4645`
- **Branch / worktree:** `issue-48-legal-corpus-article-version` in `/home/godsliker/AFI-wt/issue-48-legal-corpus-article-version`
- **Date:** 2026-11-28

## Context

Rassed must answer procurement-law questions with the article and the version it read (CLAUDE.md golden rule:
"Every legal answer cites the article and version"). That needs the decree (French and Arabic) and the ONMP guides
split by article, each article tied to an immutable version with an effective date, a rank and a label, plus a
search that returns verbatim excerpts with their citation. Three later issues build on it: #73 (each active rule in
the YAML catalogue cites an article and version that was actually read), #54 (new publications held pending) and #49
(the legal agent tool and screen).

The scope ruling (last comment on #48, binding) fixes what this issue delivers: **no legal text exists in the
repository or on the build machine**, so the issue delivers the corpus machinery, complete and tested on invented text
labelled fictitious. Loading the real consolidated texts is one command, run later by a person who holds them. Until
then lookups return nothing and `health()` says the corpus is empty. No article text is ever invented or written by a
model; there is no `generate` call anywhere in the module; no PDF, no OCR, no screen.

The repository is public: fixtures are invented French and Arabic sentences about nothing real, titled as fictitious.

## Current state

- `platform/modules/proc_legal/contract.py:11-56` is a stub: models `LegalText` (single `version` string),
  `Article` (`text_id, article, version, text, kind`), `LegalHit`; functions `list_texts()`, `get_article(article,
  version=None)`, `search(query, k=5)`; `PLANNED = [...]` and `health()` returns `stub_health(...)`. No language field,
  no rank, no effective date, and `get_article` takes no `text_id`, so the same number in two texts is ambiguous.
- `platform/modules/proc_legal/service.py:4-17`: every function raises `NotImplementedError`.
- `platform/modules/proc_legal/migrations/proc_legal_0001_schema.py:9,13-14`: revision `proc_legal_0001`, creates only
  the schema; its docstring reserves `proc_legal_0002` for tables.
- `platform/modules/proc_legal/tests/test_contract.py:7-17` pins the stub (`status == "stub"`, `search` raises
  `NotImplementedError`). Both assertions will be replaced.
- **Consumers of the proc_legal contract: none.** Only its own test imports it. Name-only mentions:
  `platform/app/api.py:25-30` (`MODULES`, health loop at `:64`), `platform/app/access.py:28-37` (`_HEALTH_MODULES`,
  public `/health/{name}`), `platform/app/tests/test_access.py` (`_HEALTH`), `platform/pyproject.toml:59-73`
  (import-linter independence list), `README.md:34,239`, `docs/PLAN.md:45,154`. `web/` and `eval/` call nothing legal
  (`eval/rassed/legal_citation/{fr,ar}.yaml` are evaluation data only). The contract can therefore be reshaped freely.
- **retrieval** (`platform/modules/retrieval/contract.py`):
  - `index(documents)` (`:206`), `search(query, collection, k=5, filters=None, level=None)` (`:212`),
    `delete_documents` (`:220`); `Document` (`:90-118`) with `id` 1..200 chars, `collection` matching
    `^[a-z][a-z0-9_]{0,62}$`, required non-blank `source` and `text`, `level` (None = confidential), `citation` and
    `metadata` dicts of scalars; `Hit` (`:135-145`) returns `citation` but **not** `metadata`; `MAX_K = 50`,
    `MAX_QUERY_CHARS = 2000` (`:17-18`).
  - Excerpts are verbatim: `chunking.py:35,40,51` (`chunk_text(max_chars=1200, overlap=150)`, a text of 1200 chars or
    fewer is exactly one chunk, `Span.text = text[s:e]`), stored as is (`service.py:186`) and returned as
    `Hit.excerpt` (`service.py:246`). The title is only prepended to the embedded string (`service.py:164`).
  - Filters are JSONB containment on `metadata` only, applied inside the SQL query (`adapters/sql.py:167`:
    `metadata @> CAST(:filters AS jsonb)`); metadata values may be `bool` (`CitationValue`, `contract.py:20`). There is
    no paging: at most `MAX_K = 50` hits per call.
  - Re-indexing the same `(collection, id)` replaces its chunks in one transaction (`adapters/sql.py:288-315`).
  - An empty collection returns `[]` without a model call (`service.py:155`), so a corpus whose indexing failed
    looks, to retrieval, exactly like an empty one; an empty batch is refused (`DocumentRefused("empty_batch")`,
    `service.py:96`).
  - `retrieval.embed` maps only to the local `ollama.bge-m3` (`modules/inference/registry.yaml:38`); a public document
    is embedded locally and the stored text is never altered by guards (`inference/service.py:227`).
  - The module functions build a fresh `Retrieval()` with `SqlStore` and the real `inference.embed` on each call
    (`service.py:112,119,272-281`): **no injection through the contract, no memory store, no env switch.**
  - Errors: `DocumentRefused`, `EmbeddingModelMismatch`, `StoreError`/`StoreNotMigrated`, `CollectionChanged`, plain
    `RetrievalError` (`contract.py:169-203`); inference errors such as `PolicyBlocked` propagate unwrapped.
  - Known limit (`retrieval/README.md:68-70`): the `simple` full-text configuration does not match Arabic prefixed
    forms; the vector side covers meaning.
- **Wiring patterns to copy:**
  - Store selection: `platform/kernel/config.py:165-167` (`audit_store`, `drafts_store`, `execution_store`:
    `Literal["db","memory"]`, env alias); `platform/conftest.py:26-30` forces each to `memory` for the suite;
    `.env.example` documents each. Store module shape: `proc_execution/service.py` (`store()`, `_use(given)`,
    `_reset_memory_store()`), `proc_execution/adapters/{memory,sql,http}.py`, `adapters/sql.py` using
    `kernel.db.get_engine` and mapping `UndefinedTable` to a "not migrated" error.
  - Migration shape: `proc_execution/migrations/proc_execution_0002_deliveries.py` (frozen copy of the table
    definitions, imports only `sqlalchemy` and `alembic`, `downgrade()` drops).
  - Routes: `platform/app/api.py:20,48-50` (router import, `include_router(..., dependencies=[Depends(enforce_access)])`);
    `proc_rules/adapters/http.py` (`APIRouter(prefix="/rules")`, `HTTPException(422)`), `proc_drafts/adapters/http.py`
    (`Query(..., ge=, le=)`, error mapping in the adapter).
  - Permission table: `platform/app/access.py:57,67` (`("GET", "/rules/penalty"): READ_TENDERS | {"legal_admin"}`);
    a route missing from `POLICY` is denied (401 without session, 403 signed in).
  - CLI: `platform/app/cli.py:15,114,120` (argparse `rassed`, handler imports the module contract lazily, prints JSON,
    returns 0; refusals print `Refusé : ...` to stderr and return 2).
- **Tests that pin shared state:**
  - `platform/kernel/tests/test_migrations_all.py:33-48` `EXPECTED_RELATIONS` (proc_legal defaults to
    `{"alembic_version"}`; tables must be listed, e.g. `:42` for proc_execution), plus round trip, no cross-schema FK.
  - `platform/kernel/tests/test_config.py:47-52` `test_shared_settings_have_no_product_prefix` pins
    `set(Settings.model_fields)`; since PR #114 (merged, `c496e7a`) the set ends with `"drafts_store",
    "execution_store"` at `:51`. The worktree is rebased onto that main before the build.
  - `platform/app/tests/test_access.py:48-53` (`test_policy_covers_every_route_exactly`), `:216-221`
    (`test_literal_matrix_equals_policy`, hard-coded count at `:218`), `:222-240` (matrix through the app for every
    role: an allowed role must get neither 401 nor 403), `SAMPLE_PARAMS` at `:38`.
  - `platform/app/tests/test_architecture.py:10-19` runs `lint-imports` and checks every module has `__init__.py`,
    `contract.py`, `service.py`, `tests/__init__.py`. Import-linter covers `modules.*.tests`, so proc_legal tests may
    not import `modules.retrieval.tests.fakes` or `modules.inference.tests.helpers`; `app/tests` may.
  - No-generation pattern: `modules/retrieval/tests/test_service.py:523-535` (AST scan for `generate`, `stream`,
    `decide`).
- **Test infrastructure:** `kernel/testing.py:117,160` (`guarded_engine`, `temporary_database`), retrieval's `engine`
  fixture (`modules/retrieval/tests/test_store_sql.py:35-43`: temporary database + `migrations.upgrade(engine=eng)`),
  `platform/conftest.py:82-96` (integration-marked tests get the configured database upgraded once), real retrieval
  through inference with a fake embedding model: `app/tests/test_retrieval_through_inference.py:14,19-20,50,62-68`
  (`fake_model`, `write_registry`, `build_runtime`/`use_runtime` at `modules/inference/runtime.py:46,115`). CI
  (`.github/workflows/tests.yml`) runs `lint-imports` and `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` on a fresh,
  unmigrated PostgreSQL with pgvector.
- `data/rassed/rules/rules_draft.yaml:118-121`: rule `offer_validity_legal_120` carries `article: null`,
  `version: null`; `proc_rules/service.py` flags `citation_missing`. Nothing links proc_rules to proc_legal (that is #73).

**What does not exist:**

- No legal text anywhere (decree, guides): not in `data/`, `docs/`, `eval/`, nor on this machine.
- No proc_legal tables, adapters, router, CLI subcommand, settings field, permission entry.
- No article-heading parser ("Article premier", "الفصل") anywhere in platform code.
- No Arabic normaliser inside proc modules; `modules/language/contract.py:112` `normalize_arabic` exists (NFKC plus a
  letter-folding table) but does not promise digit mapping; proc_legal will carry its own small heading fold (below).
- No way to inject a store or embedder through `retrieval.contract`; no memory retrieval store outside retrieval's tests.
- No local embedding model on this machine: real indexing cannot succeed here; tests use a fake embedding model.
- No "empty corpus" health convention: statuses are `ok|degraded|down|stub` (`kernel/health.py`).

## Approach

One module, `proc_legal`, owns the corpus in its own PostgreSQL tables (source of truth) and keeps a derived search
index in `retrieval` (collection `proc_legal`, level `public`). Lookup never touches retrieval; search always does
(through `retrieval.contract`) and every hit is checked back against the stored article.

**Source format.** One YAML file per text, version and language:

```yaml
text_id: fictif-decret-achats      # ^[a-z0-9][a-z0-9-]{0,63}$
title: "Décret fictif de test (texte fictif)"
rank: decree                       # law | decree | order | circular | guide
label: legal                       # legal | internal | recommendation
version: consolidated-2018         # ^[a-z0-9][a-z0-9.-]{0,63}$
effective_date: 2018-08-01
published: 2018-07-15              # optional
language: fr                       # fr | ar
source_url: null                   # optional
fictitious: true                   # required, no default
articles:                          # exactly one of `articles` or `body`
  - {key: "1", heading: "Article premier", text: "..."}
# body: |                          # plain text, split by the article splitter
```

Rank and label must agree: `law`, `decree`, `order` require `legal`; `guide` requires `recommendation`; `circular`
takes `legal` or `recommendation` (explicit). `contractual` is not a corpus label. The file is read with
`yaml.safe_load`, `\r\n` becomes `\n`, and nothing else in article text is changed.

Malformed input is refused at validation, before any fingerprint, store or index call, and no refusal echoes text:

- any string anywhere in the source (header or article) that contains NUL (U+0000) or does not encode as UTF-8 (a
  lone surrogate, which YAML's `"\ud800"` escape can produce) → `SourceRefused("unsupported_character", key=<article
  key or None>)`;
- a YAML syntax error → `SourceRefused("invalid_yaml", line=n)`;
- an unreadable or non-UTF-8 file → `SourceRefused("unreadable")`;
- a schema violation → `SourceRefused("invalid_source")`.

A YAML number given as an article key is converted with `str()` before normalisation.

**Article splitter** (`split_articles(body, language)`), on headings at the start of a line:

- French: `Article` or `Art.` (any case), then `premier`, `1er` or 1 to 4 digits, optional suffix
  (`bis, ter, quater, quinquies, sexies, septies, octies, nonies, decies`), optional parenthesised marker
  (`nouveau`, `nouvelle rédaction`, `ajouté`, `abrogé`), then end of line or a separator (`-`, `–`, `—`, `.`, `:`)
  followed by the first body line.
- Arabic: `الفصل`, then `الأول`/`الاول` or digits (ASCII, Arabic-Indic `٠-٩`, Eastern `۰-۹`), optional suffix
  (`مكرر` = bis, `ثالثا` = ter, `رابعا` = quater), optional marker (`جديد`, `جديدة`, `مضاف`, `ملغى`), then end of line or a
  separator.
- Detection runs on a folded copy of the line (NFKC, tatweel U+0640 and harakat U+064B–U+065F, U+0670 removed, every
  Unicode decimal digit mapped to ASCII); the stored `heading` and body come from the original line, verbatim.
- A heading followed by anything other than end of line or a separator is not a heading ("Article 50 du présent
  décret ..." at the start of a wrapped line). Such a line, or any line whose folded form starts with `Article`,
  `Art.` or `الفصل` followed by a number or an ordinal and fails the full pattern, makes the split **refused**
  (`SourceRefused("ambiguous_heading", line=n)`): a person then supplies the structured `articles` form. Silent
  merging of two articles is the failure this prevents.
- Text before the first heading (title, visas) is not an article; its character count is reported.
- Refused: no heading at all (`no_article`), the same key twice (`duplicate_article`), an empty body unless the heading
  carries the abrogated marker (`empty_article`).

**Article keys.** `normalize_article_key(raw) -> str | None` is the single normaliser, applied on import and on every
lookup: fold as above, casefold, strip a leading `article`/`art.`/`art`/`الفصل`, map `premier`/`1er`/`الأول`/`الاول` to
`1`, map Arabic suffixes to the Latin ones, separate a glued suffix (`50bis` → `50 bis`), drop leading zeros. The
result must match `^[1-9][0-9]{0,3}(\.[0-9]{1,3}){0,3}( (bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies))?$`
(dotted keys serve guide sections); anything else returns `None`.

**Versions are immutable.** Identity is `(text_id, version)`; each language of a version is imported separately and
fingerprinted by a SHA-256 over the canonical JSON of the parsed source (header fields and ordered
`key, heading, text`). Under one per-text lock (PostgreSQL `pg_advisory_xact_lock`, a `threading.Lock` in memory), the
import decides:

- new `(text_id, version, language)` → inserted (`imported`);
- same fingerprint as stored → nothing written (`unchanged`);
- different fingerprint → `VersionConflict("content_differs")`;
- a second language whose version fields (`effective_date`, `label`, `fictitious`, `published`) differ from the
  stored version → `VersionConflict("version_fields_differ")`;
- a rank different from the text's stored rank → `VersionConflict("rank_differs")`;
- a new version label with an `effective_date` already taken by another version of the same text →
  `VersionConflict("effective_date_taken")`.

In PostgreSQL, triggers refuse `UPDATE` and `DELETE` on `texts`, `versions` and `articles`, and refuse an `UPDATE` of
`version_languages` that changes anything but the indexing columns.

**Lookup.** `get_article(text_id, article, version=None, at=None) -> ArticleLookup | None`. The version is the one
asked for, or the one with the greatest `effective_date <= at`, or (neither given) the one with the greatest
`effective_date`. Giving both is a `ValueError`. The result carries both languages; a language absent from that
version, or whose version lacks that article, is `None` and listed in `missing_languages`. Nothing is translated.

**Current version.** For each `(text_id, language)`, the current version is the stored version with the greatest
`effective_date` that exists in that language. A French-only amendment therefore does not hide the Arabic text of the
previous version.

**Search.** `search(query, k=5, language=None, text_id=None, all_versions=False) -> list[LegalHit]`, in this order:

1. **Coverage.** The covered set is every stored `(text_id, version, language)` that passes the `text_id` and
   `language` arguments. Unless `all_versions` is set, it is restricted to the current version of each
   `(text_id, language)`. An empty covered set (empty corpus, unknown text, a language never imported) returns `[]`
   without calling the index.
2. **Completeness.** If any member of the covered set is not indexed (`indexed_at` is null), search raises
   `SearchUnavailable("index_incomplete")` (503 on the route). proc_legal decides this from its own state before any
   index call. It does not wait for retrieval to fail: retrieval answers `[]` for an empty collection
   (`retrieval/service.py:155`). A populated corpus never gives a silently incomplete answer.
3. **Filter inside the query.** The index is queried with metadata filters that retrieval applies inside its SQL
   query (`retrieval/adapters/sql.py:167`):
   - `language` and `text_id` when given;
   - `{"current": true}` unless `all_versions` is set.
   Historical versions therefore never enter the candidate list of a default search, whatever `k` is.
4. **Check.** A hit is kept only if:
   - it names a member of the covered set;
   - it matches a stored article of exactly that `text_id, version, language, key`;
   - its excerpt is a substring of that article's stored text.
   Duplicate articles keep the first, best-ranked hit.
5. **Fetch size.** The first request asks for `min(50, 4k)`. If fewer than `k` hits survive and retrieval returned as
   many as asked, search asks once more with `k = 50` (`MAX_K`). Retrieval has no paging, so 50 is the ceiling. At
   most `k` hits are returned.

Retrieval and inference failures become `SearchUnavailable(<class name>)`, which carries no content.

**Indexing** rebuilds one `(text_id, language)` at a time, the unit in which "current" is defined.
`sync_index(text_id, language)`:

1. takes a per-text index lock and reads the store state only after taking it, so the last sync to run sees every
   committed version:
   - PostgreSQL: a session-level `pg_advisory_lock(hashtextextended('proc_legal:index:' || text_id, 0))` on a
     connection of its own, released in `finally`;
   - memory: one `threading.Lock` per text;
2. builds one retrieval `Document` per non-empty article of **every** version of that text in that language:
   - `id = f"{text_id}/{version}/{language}/{key}"`, `collection = "proc_legal"`, `level = "public"`;
   - `source = source_url or f"{text_id}@{version}"`, `title = f"{title} — {heading}"`, `text = article text`;
   - `citation = {text_id, version, language, article, label, rank, effective_date (ISO), fictitious}`;
   - `metadata = {text_id, version, language, current}`, where `current` is true only for that language's current
     version;
3. sends them in one `retrieval.index` call. That call replaces the chunks of those ids in one transaction
   (`retrieval/adapters/sql.py:288-315`), so `current` moves from the old version to the new one atomically;
4. makes no retrieval call when there is no non-empty article at all (retrieval refuses an empty batch,
   `retrieval/service.py:96`);
5. then marks every version of that `(text_id, language)` as indexed, with the model id, or `none` when nothing was
   sent. A version made only of empty or abrogated articles is therefore indexed and never retried.

`import_source` calls `sync_index` after the storage transaction commits, for the imported `(text_id, language)`. It
calls it also on an `unchanged` re-import when any version of that `(text_id, language)` is unindexed. A failure (no
local embedding model, `PolicyBlocked`, store not migrated):

- leaves the version stored and readable by lookup;
- sets `indexed=False` and `index_error=<class name>` on the report;
- makes searches covering it raise `index_incomplete`.

The next import of any version of that text and language retries the rebuild. Storage is the truth; the index is
rebuilt from it.

**Fictitious guard.** `fictitious` is required in every source and is returned on every lookup, hit and listing. The
CLI refuses a fictitious source unless `--fictitious` is passed, so test fixtures cannot be loaded into a real
database by accident.

**Store selection.** A new setting `legal_store: Literal["db","memory"] = "db"` (`LEGAL_STORE`), forced to `memory` in
`platform/conftest.py` like the other stores. `memory` selects an in-memory corpus store and a deterministic in-memory
index (token overlap, excerpt = the whole article text, tests only). `db` selects the SQL store and the retrieval
index.

**Health.** Status `ok` with `details = {store, texts, versions, articles, unindexed, fictitious_versions, corpus}`,
where `corpus` is `"empty"`, `"fictitious_only"` or `"loaded"`. Any store exception gives `down` with
`details = {store, error: <class name>}`. An empty corpus is not `degraded`: that would turn `/health` degraded in every
environment until a person loads the texts, while the empty state is reported explicitly.

**HTTP** (read only, `READ_TENDERS | {"legal_admin"}`, the precedent of `/rules/penalty`):

- `GET /legal/texts` → `list[LegalText]`;
- `GET /legal/texts/{text_id}/articles/{article}?version=&at=` → `ArticleLookup`. An unknown text, version or article
  gives 404. An unparseable key, or `version` and `at` together, gives 422;
- `GET /legal/search?q=&k=&language=&text_id=&all_versions=` → `list[LegalHit]`, with `q` of 1 to 2000 characters and
  `k` from 1 to 20. `SearchUnavailable` gives 503 with a generic French message.

**Import command.** `rassed import-legal FILE [FILE ...] [--fictitious]`. Each file is loaded and imported on its own:

- success prints one `ImportReport` JSON line;
- `SourceRefused` or `VersionConflict` prints `Refusé : <reason>` to stderr;
- any other exception prints `Échec : <class name>` to stderr, never its message.

In every case the command continues with the next file. It exits 2 at the end if any file failed, otherwise 0.

Rejected alternative: lookup through retrieval. Retrieval is ranked and approximate; an exact citation must come from
an exact table read. Rejected: `degraded` for an empty corpus (see Health).

### Guarantees (one rule, one test each)

| # | Rule | Test |
| --- | --- | --- |
| G1 | Importing the same file twice writes nothing the second time and reports `unchanged`. | `modules/proc_legal/tests/test_service.py::test_reimport_same_version_is_unchanged` and `modules/proc_legal/tests/test_store.py::test_sql_reimport_writes_nothing` |
| G2 | Different content under an existing `(text_id, version, language)` is refused and the stored text stays byte-identical. | `test_service.py::test_changed_text_under_same_version_is_refused` |
| G3 | Stored articles cannot be updated or deleted in PostgreSQL. | `test_store.py::test_sql_articles_refuse_update_and_delete` |
| G4 | Two concurrent imports of different content for the same version leave exactly one stored and refuse the other. | `test_store.py::test_sql_concurrent_conflicting_imports` |
| G5 | `get_article` returns the stored text of exactly the resolved version, both languages, and lists a missing language instead of filling it. | `test_service.py::test_lookup_returns_both_languages`, `::test_missing_language_is_reported_not_translated` |
| G6 | With `at`, the version is the one with the greatest effective date on or before `at`; on the effective date itself the new version applies; before the first, `None`. | `test_service.py::test_version_in_force_at_date_boundaries` |
| G7 | Every search hit's excerpt is a substring of the stored text of the article its citation names; any other hit is dropped. | `test_service.py::test_search_drops_hit_not_matching_stored_article` (fake index), `app/tests/test_legal_through_retrieval.py::test_hits_are_verbatim_and_cited` (real retrieval) |
| G8 | Search on an empty corpus returns `[]` and makes no retrieval call. | `test_service.py::test_search_empty_corpus_makes_no_index_call` |
| G9 | Every document sent to retrieval has level `public`, collection `proc_legal`, and the full citation. | `modules/proc_legal/tests/test_search_index.py::test_documents_are_public_and_cited` |
| G10 | No proc_legal production file imports `modules.inference` or names `generate`, `stream` or `decide`. | `test_service.py::test_proc_legal_never_calls_generation` |
| G11 | An indexing failure leaves the version stored and readable, reports `indexed=False` with only an error class name, and a re-import retries indexing. | `test_service.py::test_index_failure_keeps_version_and_retry_indexes` |
| G12 | A split never merges two articles: a line that looks like a heading but does not parse refuses the whole source. | `modules/proc_legal/tests/test_articles.py::test_ambiguous_heading_refuses_split` |
| G13 | Every lookup, hit and listing carries `fictitious`; the CLI refuses a fictitious source without `--fictitious`. | `test_service.py::test_fictitious_flag_carried_everywhere`, `app/tests/test_cli_import_legal.py::test_fictitious_source_needs_flag` |
| G14 | `health()` reports `corpus: "empty"` on an empty store and never raises. | `test_service.py::test_health_reports_empty_corpus`, `::test_health_down_reports_class_only` |
| G15 | By default, search covers per text and language only the current version (latest that exists in that language). | `test_service.py::test_search_defaults_to_latest_version` |
| G16 | A search whose covered set holds a stored but unindexed version raises `SearchUnavailable("index_incomplete")` before any index call. A search whose covered set is empty returns `[]` (G8). | `test_service.py::test_search_unindexed_covered_version_raises`, `app/tests/test_legal_through_retrieval.py::test_no_embedder_keeps_version_unindexed`, `app/tests/test_api_legal.py::test_search_route_503_when_index_incomplete` |
| G17 | Older versions never crowd out the current one: with five versions of identical article text and `k=1`, the hit returned is the current version's. | `app/tests/test_legal_through_retrieval.py::test_current_version_not_crowded_out_by_history` (real retrieval), `test_service.py::test_search_current_version_not_crowded_out` (memory index) |
| G18 | A source containing NUL or a lone surrogate in any string is refused with `SourceRefused("unsupported_character")`, and the message does not echo the text. | `modules/proc_legal/tests/test_contract.py::test_source_refuses_nul_and_lone_surrogate`, `modules/proc_legal/tests/test_sources.py::test_yaml_escaped_nul_and_surrogate_refused` |
| G19 | One failing file does not stop the others: the CLI prints only a reason or a class name for it, imports the rest, and exits 2. | `app/tests/test_cli_import_legal.py::test_one_bad_file_does_not_stop_the_others` |
| G20 | A `(text_id, language)` with no indexable article is marked indexed without a retrieval call. | `test_service.py::test_blank_only_version_marked_indexed_without_index_call`, `test_search_index.py::test_empty_batch_makes_no_retrieval_call` |
| G21 | After a new version is imported, exactly one version per `(text_id, language)` is marked `current` in the index, and the rebuild runs under the per-text index lock. | `test_service.py::test_sync_rebuild_flips_current`, `test_store.py::test_sql_index_lock_is_exclusive` |

### Stable contract for later issues

These are promised to #73, #54 and #49; changing one needs a new issue.

- `normalize_article_key(raw) -> str | None`. Deterministic and idempotent:
  `normalize_article_key(normalize_article_key(x)) == normalize_article_key(x)`. #73 normalises a rule's cited article
  with it.
- `get_article(text_id, article, version=...)` returns non-`None` if and only if that version holds that article in at
  least one language. The returned text never changes for a given `(text_id, version, language, key)` (G2, G3). #73
  checks a rule's `(article, version)` against it.
- `list_texts()` lists every stored version with its effective date, label, rank, languages, article counts, `indexed`
  and `fictitious`. #73 and #49 use it to say which version is current.
- `import_source(source)` is the only write path. Nothing in proc_legal fetches, watches or imports by itself. A new
  publication becomes a new version label and never replaces one. #54 must hold publications outside the corpus until
  a person validates them, then import them through this function.
- `search(...)` returns only verbatim, cited, checked hits (G7) of the current versions unless `all_versions` (G15,
  G17). It raises `SearchUnavailable` rather than answer from an incomplete index (G16), and makes no model generation
  call (G10). #49's agent tool wraps it as is and tells the user when the search is unavailable.
- Errors: `SourceRefused(reason, line=None, key=None)`, `VersionConflict(reason)`, `SearchUnavailable(error_class)`,
  all subclasses of `LegalError`. Their messages carry reasons, line numbers, keys and class names, never article text.

## Work units

Paths below are relative to `platform/` unless they start with `/` or a top-level folder name (`README.md`,
`.env.example`). Each unit's **Files** list is exhaustive.

### U1: contract and internal types

- **Module:** `platform/modules/proc_legal`
- **Depends on:** none
- **Files:** `modules/proc_legal/contract.py`, `modules/proc_legal/types.py` (new),
  `modules/proc_legal/tests/test_contract.py`
- **Change:**
  - Rewrite `contract.py`:
    - drop `PLANNED` and `stub_health`;
    - `Rank = Literal["law","decree","order","circular","guide"]`, `Label = Literal["legal","internal","recommendation"]`,
      `Language = Literal["fr","ar"]`, `COLLECTION = "proc_legal"`, `LANGUAGES = ("fr","ar")`;
    - models `SourceArticle(key, heading, text)`, `LegalSource` (header fields of the Approach plus
      `articles: list[SourceArticle]`, with validators for the `text_id`/`version` patterns, the rank/label table,
      at least one article, every `key` already canonical, no duplicate keys, and every string of the header and of
      each article free of NUL and encodable as UTF-8, else `SourceRefused("unsupported_character", key=...)` raised
      from the validator without the value), `ArticleText(language, title, heading,
      text, source_url)`, `ArticleLookup(text_id, article, version, effective_date, rank, label, fictitious,
      fr: ArticleText | None, ar: ArticleText | None, missing_languages: list[Language])`,
      `VersionLanguage(title, articles: int, indexed: bool)`, `LegalVersion(version, effective_date, published, label,
      fictitious, languages: dict[Language, VersionLanguage])`, `LegalText(text_id, rank, versions: list[LegalVersion])`
      (versions sorted by `effective_date`), `LegalHit(text_id, article, version, language, label, rank,
      effective_date, fictitious, heading, excerpt, score)`, `ImportReport(text_id, version, language,
      status: Literal["imported","unchanged"], articles: int, preamble_chars: int = 0, indexed: bool,
      index_error: str | None)`;
    - errors `LegalError`, `SourceRefused`, `VersionConflict`, `SearchUnavailable`, as in the stable-contract list;
    - thin functions, each importing `service` or `articles`/`sources` lazily: `normalize_article_key`,
      `split_articles(body, language) -> tuple[list[SourceArticle], int]` (articles and preamble character count),
      `load_source_file(path) -> tuple[LegalSource, int]`, `import_source(source, preamble_chars=0) -> ImportReport`,
      `list_texts()`, `get_article(text_id, article, version=None, at=None)`,
      `search(query, k=5, language=None, text_id=None, all_versions=False)`, and `health()` delegating to
      `service.health()`.
  - `types.py` (internal, not imported by other modules): frozen dataclasses `StoredArticle(text_id, version,
    language, key, position, heading, text)`, `LanguageState(title, source_url, content_hash, articles, indexed_at)`,
    `VersionState(version, effective_date, published, label, fictitious, languages: dict[str, LanguageState])`,
    `TextState(text_id, rank, versions: dict[str, VersionState])`, `NewRows(text_is_new: bool, version_is_new: bool,
    source: LegalSource, content_hash: str)`, `IndexHit(text_id, version, language, key, excerpt, score)`,
    `DocMeta(title, source_url, label, rank, effective_date, fictitious, current: bool)`.
- **Tests:** rewrite `tests/test_contract.py`:
  - `test_source_rank_label_table` (every rank/label pair, accepted and refused);
  - `test_source_ids_pattern_boundaries` (64 characters accepted, 65 refused, uppercase refused, leading hyphen refused);
  - `test_source_requires_fictitious_and_one_article`;
  - `test_source_refuses_duplicate_or_noncanonical_keys`;
  - `test_errors_carry_no_text` (`str(SourceRefused(...))` holds only the reason, line and key);
  - `test_source_refuses_nul_and_lone_surrogate` (G18: parametrised over `title`, `source_url`, an article `heading`,
    an article `text`, and both characters `"\x00"` and `"\ud800"`; the error is `SourceRefused("unsupported_character")`
    and neither `str(err)` nor `repr(err)` contains the surrounding text).
  These fail on the stub (the models do not exist).
- **Done when:** `cd platform && pytest modules/proc_legal/tests/test_contract.py -rs` is green.

### U2: article splitter, key normaliser, source files, fixtures

- **Module:** `platform/modules/proc_legal`
- **Depends on:** U1
- **Files:**
  - `modules/proc_legal/articles.py` (new): `fold_line`, `normalize_article_key`, `split_articles`;
  - `modules/proc_legal/sources.py` (new): `load_source_file`, `content_hash`;
  - `modules/proc_legal/tests/test_articles.py` (new);
  - `modules/proc_legal/tests/test_sources.py` (new);
  - `modules/proc_legal/tests/fixtures/` (new): `fictif_decret_v1_fr.yaml` (structured `articles`),
    `fictif_decret_v1_ar.yaml` (`body` form with `الفصل الأول`, Arabic-Indic digits, `مكرر`, tatweel in one heading),
    `fictif_decret_v2_fr.yaml` (a later version that changes the text of one article), `fictif_guide_fr.yaml`
    (`rank: guide`, `label: recommendation`, dotted keys).
- **Change:** implement the splitter, key normaliser and source format exactly as in the Approach.
  - `load_source_file` reads UTF-8 with `yaml.safe_load`, converts `\r\n`/`\r` to `\n` in every string, accepts
    exactly one of `articles`/`body`, normalises each `articles[].key` with `normalize_article_key` (unparseable →
    `SourceRefused("bad_key", key=...)`), splits `body` with `split_articles`, and returns `(LegalSource, preamble_chars)`.
  - Errors as in Approach § Source format: `invalid_yaml` (with the line from the YAML error mark), `unreadable`
    (`OSError`, `UnicodeDecodeError`), `unsupported_character`, and `invalid_source` for any other validation error.
    None carries a field value. YAML numbers given as keys are converted with `str()` first.
  - `content_hash(source)` is SHA-256 hex of `json.dumps(source.model_dump(mode="json"), sort_keys=True,
    ensure_ascii=False, separators=(",", ":")).encode("utf-8")`.
  - Every fixture has `fictitious: true` and a title containing "texte fictif" or "نص وهمي"; every sentence is
    invented. The decree fixtures use `text_id: fictif-decret-achats`, `rank: decree`, `label: legal`, version
    `v1` effective `2018-08-01` (both languages, articles `1`, `2`, `50`, `50 bis`) and version `v2` effective
    `2020-01-01` (French only, article `50` text changed). The guide uses `text_id: fictif-guide-achats`, version
    `v1` effective `2019-03-01`, keys `1`, `3.2`. Each French and Arabic article of `v1` contains one distinctive
    invented word, so search tests can target it.
- **Tests** (`test_articles.py`):
  - `test_key_normalisation_table` (parametrised: `"Article premier"`, `"1er"`, `"الفصل الأول"`, `"٥٠"`, `"۵۰"`,
    `"50bis"`, `"50 BIS"`, `"الفصل 50 مكرر"`, `"050"`, `"3.2"` give the canonical keys; `"0"`, `"10000"`, `""`, `"abc"`,
    `"50 sexdecies"` give `None`; idempotence on every valid output);
  - `test_split_french_headings` (heading-only lines, `-`/`—`/`.`/`:` separators, `(nouveau)`, `Art.`);
  - `test_split_arabic_headings` (Arabic-Indic digits, tatweel, `(جديد)`);
  - `test_body_is_verbatim` (multi-line body, inner blank lines and punctuation kept, surrounding whitespace trimmed);
  - `test_heading_must_end_or_separate` ("Article 50 du présent décret" at a line start → refused `ambiguous_heading`
    with its line number);
  - `test_ambiguous_heading_refuses_split` (G12);
  - `test_reference_inside_line_is_not_a_heading` ("... conformément à l'article 5 ..." mid-line → no split);
  - `test_preamble_is_counted_not_kept`;
  - `test_duplicate_key_refused`, `test_no_heading_refused`;
  - `test_empty_body_only_when_abrogated` (empty body with `(abrogé)` accepted, without it refused);
  - `test_articles_plural_is_not_a_heading` ("Articles 5 et 6 ...").
- **Tests** (`test_sources.py`):
  - `test_each_fixture_loads` (counts and canonical keys);
  - `test_crlf_becomes_lf`;
  - `test_exactly_one_of_articles_or_body`;
  - `test_hash_stable_and_sensitive` (same source → same hash; one character of one article changed → different hash);
  - `test_invalid_source_error_has_no_value`;
  - `test_yaml_escaped_nul_and_surrogate_refused` (G18: a source written with YAML escapes `"\0"` in an article text
    and `"\ud800"` in a heading, each refused `unsupported_character`; nothing hashed or stored);
  - `test_invalid_yaml_and_unreadable_file` (bad indentation → `invalid_yaml` with a line; Latin-1 bytes →
    `unreadable`);
  - `test_numeric_yaml_key_is_accepted` (`key: 50` → `"50"`).
- **Done when:** `cd platform && pytest modules/proc_legal/tests/test_articles.py modules/proc_legal/tests/test_sources.py -rs`
  is green.

### U3: corpus store, migration, inventory

- **Module:** `platform/modules/proc_legal`
- **Depends on:** U1
- **Files:**
  - `modules/proc_legal/store.py` (new): `CorpusStore` Protocol and `Resolve` callable type;
  - `modules/proc_legal/adapters/__init__.py` (new);
  - `modules/proc_legal/adapters/memory.py` (new): `MemoryCorpusStore`;
  - `modules/proc_legal/adapters/sql.py` (new): `SqlCorpusStore`;
  - `modules/proc_legal/migrations/proc_legal_0002_corpus.py` (new);
  - `modules/proc_legal/tests/test_store.py` (new);
  - `kernel/tests/test_migrations_all.py` (shared: one added line in `EXPECTED_RELATIONS`).
- **Change:**
  - `CorpusStore` methods:
    - `write(text_id, resolve: Callable[[TextState | None], NewRows | None]) -> Literal["imported","unchanged"]`:
      runs `resolve` under the per-text lock, inside the write transaction for SQL, and inserts the returned rows (text
      if new, version if new, language row, articles with `position` = list order). `None` → `unchanged`. An exception
      from `resolve` aborts without writing. (The callback is named `resolve`, never `decide`: G10 bans that name.);
    - `states() -> list[TextState]`;
    - `state(text_id) -> TextState | None`;
    - `articles(text_id, version, key) -> dict[str, StoredArticle]` (by language);
    - `version_articles(text_id, version, language) -> list[StoredArticle]` (by position);
    - `mark_indexed(text_id, language, versions: list[str], model: str) -> None` (sets `indexed_at = now()` and
      `index_model` for those rows);
    - `index_lock(text_id)`: a context manager. In SQL it is a session-level `pg_advisory_lock` on the key
      `'proc_legal:index:' || text_id`, on a connection of its own, unlocked in `finally`. In memory it is one
      `threading.Lock` per text. Callers read the state only inside it;
    - `ping() -> dict`.
  - Migration `proc_legal_0002` (`down_revision = "proc_legal_0001"`), a frozen copy of the definitions in
    `adapters/sql.py`, importing only `sqlalchemy` and `alembic`:
    - `texts(text_id text PK, rank text CHECK in ranks)`;
    - `versions(text_id FK→texts, version text, effective_date date NOT NULL, published date NULL, label text CHECK,
      fictitious bool NOT NULL, PK(text_id, version), UNIQUE(text_id, effective_date))`;
    - `version_languages(text_id, version, language text CHECK in ('fr','ar'), title text, source_url text NULL,
      content_hash text NOT NULL, imported_at timestamptz NOT NULL default now(), indexed_at timestamptz NULL,
      index_model text NULL, PK(text_id, version, language), FK→versions)`;
    - `articles(text_id, version, language, key text, position int, heading text, body text NOT NULL,
      PK(text_id, version, language, key), UNIQUE(text_id, version, language, position), FK→version_languages)`;
    - one PL/pgSQL function `proc_legal.refuse_change()` and triggers: `BEFORE UPDATE OR DELETE` on `texts`,
      `versions`, `articles` raise; `BEFORE UPDATE` on `version_languages` raises when any column other than
      `indexed_at`/`index_model` changes;
    - `downgrade()` drops the triggers, the function and the four tables.
  - SQL store: SQLAlchemy Core with `MetaData(schema="proc_legal")`, `kernel.db.get_engine`. `write` runs in
    `engine.begin()` and first executes `SELECT pg_advisory_xact_lock(hashtextextended('proc_legal:' || :text_id, 0))`.
    `UndefinedTable` becomes `RuntimeError("schema proc_legal is not migrated: run python -m kernel.migrations
    upgrade")`. No SQL parameter is logged.
  - Memory store: dicts under one `threading.Lock`; `write` holds the lock across `resolve` and the insert.
  - `EXPECTED_RELATIONS`: add `"proc_legal": {"alembic_version", "texts", "versions", "version_languages", "articles"}`.
- **Tests** (`test_store.py`; the SQL tests use a local `engine` fixture copied from
  `modules/retrieval/tests/test_store_sql.py:35-43`, marked `integration`, and must not skip in CI):
  - `test_memory_and_sql_write_then_read` (parametrised over both stores: states, articles by language, order);
  - `test_sql_reimport_writes_nothing` (G1 at store level: `resolve` returns `None`, row counts and `imported_at`
    unchanged);
  - `test_resolve_exception_writes_nothing` (both stores);
  - `test_sql_articles_refuse_update_and_delete` (G3: raw `UPDATE`/`DELETE` on `articles`, `versions`, `texts` raise;
    an `UPDATE` of `version_languages.content_hash` raises; `mark_indexed` works);
  - `test_sql_concurrent_conflicting_imports` (G4: two threads, each `resolve` sleeps briefly then inserts different
    content for the same new version; one returns `imported`, the other sees the first's state and raises
    `VersionConflict`; the stored hash is the winner's);
  - `test_sql_store_not_migrated_message` (fresh temporary database without upgrade → the RuntimeError);
  - `test_sql_index_lock_is_exclusive` (G21: while one thread holds `index_lock("t")`, a second thread's
    `index_lock("t")` does not enter until the first exits, measured with events and a timeout; `index_lock("u")`
    enters at once);
  - `test_mark_indexed_sets_every_listed_version` (both stores).
  `kernel/tests/test_migrations_all.py` existing round-trip and inventory tests cover the migration.
- **Done when:** `cd platform && pytest modules/proc_legal/tests/test_store.py kernel/tests/test_migrations_all.py -rs`
  is green against the provided PostgreSQL.

### U4: search index adapters

- **Module:** `platform/modules/proc_legal`
- **Depends on:** U1
- **Files:** `modules/proc_legal/search_index.py` (new: `SearchIndex` Protocol, `to_documents`, `RetrievalIndex`,
  `MemoryIndex`), `modules/proc_legal/tests/test_search_index.py` (new)
- **Change:**
  - `SearchIndex` Protocol:
    - `index(entries: list[tuple[StoredArticle, DocMeta]]) -> str | None` returns the model id, or `None` when no
      document was sent;
    - `search(query, k, language, text_id, current_only: bool) -> list[IndexHit]`.
  - `to_documents(entries)` builds retrieval `Document`s exactly as in Approach § Indexing, skipping articles with a
    blank text. `DocMeta.current` goes into `metadata["current"]`.
  - `RetrievalIndex.index` returns `None` without calling retrieval when `to_documents` yields nothing (G20).
    Otherwise it makes one `retrieval.contract.index` call with all the documents and returns
    `report.model.model_id`.
  - `RetrievalIndex` calls only `modules.retrieval.contract.index` and `.search`:
    - search uses `collection="proc_legal"`, the `k` the service passes, and `level=None`. Its filters are built from
      `language` and `text_id` when given and `"current": True` when `current_only`, or `None` when none applies;
    - each `Hit` becomes an `IndexHit` from `hit.citation`; a hit whose citation lacks a key or has a wrong type is
      dropped;
    - any `RetrievalError` or exception from the inference contract becomes `SearchUnavailable(type(e).__name__)`.
  - `MemoryIndex` (tests only, documented as such): in-process list of documents. It tokenises with its own
    `re.findall(r"\w+", text.casefold())` (it does not import `articles.py`, so U2 and U4 stay independent). The score
    is the count of shared query tokens; documents with score 0 are not returned; ties break by document id. The
    excerpt is the whole article text. It stores each document's metadata and applies the same `language`, `text_id`
    and `current` filters. Indexing an existing id replaces it.
- **Tests:**
  - `test_documents_are_public_and_cited` (G9: level `public`, collection, id format, citation keys and values,
    metadata, `source` fallback);
  - `test_blank_article_not_sent`;
  - `test_retrieval_index_maps_hits_and_drops_malformed` (monkeypatch `modules.retrieval.contract.search` to return
    crafted `Hit`s);
  - `test_retrieval_errors_become_search_unavailable` (`StoreNotMigrated`, `EmbeddingModelMismatch`, a generic
    `RuntimeError` from embedding → `SearchUnavailable` whose message holds only the class name);
  - `test_retrieval_index_calls_index_once_with_all_articles` (monkeypatched `index` recorder);
  - `test_empty_batch_makes_no_retrieval_call` (G20: only blank articles → returns `None`, recorder untouched);
  - `test_retrieval_search_passes_current_filter` (`current_only=True` puts `"current": True` in the filters; `False`
    omits it);
  - `test_memory_index_deterministic_and_filtered` (including `current`, and replacement of an indexed id).
- **Done when:** `cd platform && pytest modules/proc_legal/tests/test_search_index.py -rs` is green.

### U5: service, settings switch

- **Module:** `platform/modules/proc_legal` and `platform/kernel`
- **Depends on:** U1, U2, U3, U4
- **Files:**
  - `modules/proc_legal/service.py` (rewrite);
  - `modules/proc_legal/tests/test_service.py` (new);
  - shared, append-only: `kernel/config.py` (one field after `execution_store`), `kernel/tests/test_config.py` (add
    `"legal_store"` to the pinned set, plus one test function at the end of the file), `conftest.py` (one
    `os.environ["LEGAL_STORE"] = "memory"` line beside the others, same comment style), `/.env.example` (one
    `LEGAL_STORE=db` entry with a French comment in the style of `EXECUTION_STORE`).
- **Change:**
  - Settings field: `legal_store: Literal["db", "memory"] = Field("db", validation_alias="LEGAL_STORE")`.
  - `service.py`:
    - `store()` and `index()` select by `get_settings().legal_store`, with cached memory singletons under a lock and
      `_reset_memory()` for tests; `_use_store(given)` and `_use_index(given)` allow injection;
    - `import_source(source, preamble_chars=0, *, store=None, index=None)`:
      - computes `content_hash`;
      - calls `store.write` with a `resolve` callback that applies the decision table of Approach § Versions;
      - then, when the status is `imported` or any version of that `(text_id, language)` is unindexed, calls
        `sync_index(text_id, language)`. An exception there is caught and recorded as `indexed=False,
        index_error=type(e).__name__` (G11);
      - returns `ImportReport`;
    - `sync_index(text_id, language, *, store=None, index=None)` follows Approach § Indexing. Under
      `store.index_lock(text_id)` it reads the state, computes the current version, builds the
      `(StoredArticle, DocMeta)` entries for every version in that language, calls `index.index(entries)`, and then
      `store.mark_indexed(text_id, language, all versions in that language, model_id or "none")`;
    - `list_texts`, `get_article` (resolution rules of Approach § Lookup; `normalize_article_key` on input; unknown key
      → `None`; both `version` and `at` → `ValueError`), `search` (the five steps of Approach § Search, in order),
      `health` (Approach § Health; catches every exception, returns the class name only).
  - No import of `modules.inference`; no attribute, name or imported name `generate`, `stream` or `decide`.
- **Tests** (`test_service.py`, memory store and `MemoryIndex` or a recording fake index injected; fixtures from U2):
  - G1: `test_reimport_same_version_is_unchanged`;
  - G2: `test_changed_text_under_same_version_is_refused`;
  - `test_second_language_with_different_version_fields_refused`;
  - `test_rank_change_refused`;
  - `test_effective_date_taken_refused`;
  - G5: `test_lookup_returns_both_languages`, `test_missing_language_is_reported_not_translated`;
  - `test_lookup_latest_by_default`;
  - `test_lookup_explicit_version`;
  - G6: `test_version_in_force_at_date_boundaries` (day before v2 → v1, v2's effective date → v2, day before v1 →
    `None`);
  - `test_version_and_at_together_is_value_error`;
  - `test_lookup_accepts_any_key_spelling` (`"٥٠"`, `"Art. 50"`);
  - `test_unknown_text_version_or_article_is_none`;
  - G7: `test_search_drops_hit_not_matching_stored_article` (fake index returns a tampered excerpt, a wrong version,
    a nonexistent key);
  - G8: `test_search_empty_corpus_makes_no_index_call`;
  - G15: `test_search_defaults_to_latest_version` (French hits only from `v2`, Arabic hits from `v1`, since `v2` has
    no Arabic), plus `all_versions=True` returning both versions;
  - `test_search_dedupes_and_caps_at_k`;
  - `test_search_refetches_with_max_k_when_short` (a recording fake index returns `min(50,4k)` hits of which too few
    survive the check → a second call with `k=50`; when the first call returns fewer than asked, there is no second
    call);
  - G16: `test_search_unindexed_covered_version_raises` (corpus imported with an index that raises → `search` raises
    `SearchUnavailable("index_incomplete")` and the index's `search` is never called; with `text_id` of another, fully
    indexed text, search works);
  - G17: `test_search_current_version_not_crowded_out` (five versions of one text, same article text, dates in
    increasing order, built as `LegalSource` objects in the test; `MemoryIndex`; `k=1` → the hit's version is the
    latest);
  - G20: `test_blank_only_version_marked_indexed_without_index_call` (a source whose only article is abrogated and
    empty → `indexed=True`, recording index never called);
  - G21: `test_sync_rebuild_flips_current` (import `v1` then `v2` in French → the `MemoryIndex` holds `v1` documents
    with `current=False` and `v2` with `current=True`; Arabic `v1` stays `current=True`);
  - `test_unchanged_reimport_retries_unindexed` (first import with a failing index, second identical import with a
    working one → `unchanged`, `indexed=True`);
  - G11: `test_index_failure_keeps_version_and_retry_indexes` (index raising `RuntimeError` first, succeeding
    second);
  - G13: `test_fictitious_flag_carried_everywhere`;
  - G14: `test_health_reports_empty_corpus`, `test_health_down_reports_class_only`;
  - `test_health_counts_after_import`;
  - G10: `test_proc_legal_never_calls_generation` (AST scan of every non-test `.py` under the module, as
    `modules/retrieval/tests/test_service.py:523-535`, plus: no `Import`/`ImportFrom` of `modules.inference`).
  - In `kernel/tests/test_config.py`: `test_legal_store_default_env_and_invalid` (default `db`, env `memory`, invalid
    refused; same shape as `test_audit_store_default_env_and_invalid`).
- **Done when:** `cd platform && pytest modules/proc_legal kernel/tests/test_config.py -rs` is green. PR #114 is merged,
  and the pinned set at `kernel/tests/test_config.py:49-52` gains `"legal_store"` after `"execution_store"`.

### U6: read-only HTTP routes and permission entries

- **Module:** `platform/modules/proc_legal`, `platform/app`
- **Depends on:** U5
- **Files:**
  - `modules/proc_legal/adapters/http.py` (new);
  - `app/tests/test_api_legal.py` (new; in `app/tests` because `signed_in_client` lives in
    `modules/identity/testing.py:37`, which proc_legal's own tests may not import under import-linter);
  - shared, append-only:
    - `app/api.py`: one router import line, and `legal_router` appended to the `include_router` tuple at `:48-49`;
    - `app/access.py`: three `POLICY` entries;
    - `app/tests/test_access.py`: a `LEGAL_ROUTES` list, its addition to the subset assertion at `:51`, three
      `LITERAL_MATRIX` entries, `+ 3` appended to the count at `:218` with a comment, and `"text_id": "fictif-x"`,
      `"article": "1"` in `SAMPLE_PARAMS` at `:38`. The concurrent #50 branch appends two matrix entries and `+ 2` on
      the same count line. Whichever merges second keeps both additions.
- **Change:**
  - `router = APIRouter(prefix="/legal", tags=["legal"])` with the three GET routes of Approach § HTTP; the adapter
    imports only `modules.proc_legal.contract`.
  - Error mapping: `None` → 404 `"Article introuvable."`; `ValueError` or an unparseable key → 422; `SearchUnavailable`
    → 503 `"Recherche juridique indisponible."`. No error body carries article text or the query.
  - `POLICY`: `("GET", "/legal/texts")`, `("GET", "/legal/texts/{text_id}/articles/{article}")` and
    `("GET", "/legal/search")`, each `READ_TENDERS | {"legal_admin"}`.
- **Tests** (`app/tests/test_api_legal.py`, shaped like `app/tests/test_api_execution.py`, with
  `signed_in_client(app, monkeypatch, roles)`; the memory store is reset before each test):
  - `test_lookup_route_returns_both_languages` (memory store loaded with the U2 fixtures through
    `contract.import_source`);
  - `test_lookup_route_404_and_422`;
  - `test_search_route_returns_cited_hits`;
  - `test_search_route_503_without_content` (an injected index raising `SearchUnavailable`);
  - `test_search_route_503_when_index_incomplete` (G16: fixtures imported with a failing index → 503, generic body);
  - `test_search_query_bounds` (`q` empty → 422, 2001 characters → 422, `k=0` and `k=21` → 422);
  - `test_legal_admin_reads_and_role_without_access_is_403`.
  The existing `test_policy_covers_every_route_exactly`, `test_literal_matrix_equals_policy`,
  `test_literal_matrix_through_the_app` and `test_literal_matrix_every_role` cover the permission table.
- **Done when:** `cd platform && pytest app/tests/test_api_legal.py app/tests/test_access.py -rs && lint-imports` is green.

### U7: import command, real-retrieval integration test, documentation

- **Module:** `platform/app`, `platform/modules/proc_legal`, docs
- **Depends on:** U5
- **Files:**
  - `app/cli.py` (shared, append-only: one handler `_import_legal` and one `add_parser("import-legal", ...)` block);
  - `app/tests/test_cli_import_legal.py` (new);
  - `app/tests/test_legal_through_retrieval.py` (new);
  - `modules/proc_legal/README.md` (new, French);
  - `/README.md` (shared: replace the two proc_legal lines at `:34` and `:239` that say "ébauche"/stub, nothing else).
- **Change:**
  - CLI as in Approach § Import command: `nargs="+"` paths and `--fictitious`. The handler imports
    `modules.proc_legal.contract` lazily. For each file, inside its own `try`, it calls `load_source_file`, checks the
    fictitious flag, calls `import_source`, and prints `report.model_dump_json()`. Failures:
    - `SourceRefused` or `VersionConflict` → `Refusé : <reason>`;
    - a fictitious source without the flag → `Refusé : texte fictif, ajouter --fictitious`;
    - any other `Exception` → `Échec : <class name>`, never `str(e)`.
    The loop always continues; the return code is 2 if any file failed.
  - README (module): purpose, source format with an invented example, splitter rules and their limits, immutability,
    lookup and search rules, the `indexed=False` state and how to retry, the Arabic full-text limit inherited from
    retrieval, store setting, routes and roles, and the person-owed step: obtain the consolidated decree in French and
    Arabic and the ONMP guides, write one YAML per text/version/language, run `rassed import-legal`.
- **Tests:**
  - `test_cli_import_legal.py` (memory store via conftest; reset the memory singletons between tests):
    - `test_import_prints_one_report_per_file`;
    - `test_fictitious_source_needs_flag` (G13);
    - `test_refused_file_exit_code_2_others_imported`;
    - `test_one_bad_file_does_not_stop_the_others` (G19: three files: one with a YAML `"\0"` escape, one valid
      fixture, one for which `import_source` is monkeypatched to raise `RuntimeError("secret text")`. The valid one is
      imported. stderr shows `Refusé : unsupported_character` and `Échec : RuntimeError`, and not `secret text`. Exit
      code 2);
    - `test_second_run_reports_unchanged`.
  - `test_legal_through_retrieval.py` (marked `integration`, no skip in CI): copy the pattern of
    `app/tests/test_retrieval_through_inference.py:50-68` (temporary database, `migrations.upgrade`, `write_registry`
    with `fake_model(..., operations=("embed",))` bound to `retrieval.embed`, `use_runtime`), and set `LEGAL_STORE=db`
    inside `configured_database(url)` (`kernel/testing.py:123`, which clears the cached `get_settings` and
    `get_engine`). Set `monkeypatch.setenv("LEGAL_STORE", "db")` before entering it, so the cleared settings read
    `db`, and clear `get_settings` again on exit:
    - `test_hits_are_verbatim_and_cited` (G7 end to end: import the U2 fixtures, search a word of one article in each
      language, every hit's excerpt is a substring of `get_article(...)` text for the cited language);
    - `test_reimport_does_not_duplicate_chunks` (chunk count through `retrieval.contract.search` stable over two
      imports);
    - `test_no_embedder_keeps_version_unindexed` (G16: registry with no embedding model → `indexed=False`,
      `get_article` still works, `search` raises `SearchUnavailable("index_incomplete")`. Then, with an embedder, an
      identical re-import reports `unchanged`, `indexed=True`, and search works);
    - `test_new_version_search_defaults_to_latest`;
    - `test_current_version_not_crowded_out_by_history` (G17: five fictitious versions of one text built in the test,
      the same article text, increasing effective dates; `search(k=1)` through real retrieval returns the latest
      version's hit; `all_versions=True, k=5` returns five versions).
- **Done when:** `cd platform && pytest app/tests/test_cli_import_legal.py app/tests/test_legal_through_retrieval.py -rs`
  is green against the provided PostgreSQL, with no skip.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | The contract and internal types every other unit imports |
| 2 | U2, U3, U4 | Each needs only U1. Their files are disjoint (`articles.py`/`sources.py`/fixtures; `store.py`/`adapters/{memory,sql}.py`/migration/inventory test; `search_index.py`) |
| 3 | U5 | Needs U2's parser, U3's stores and U4's indexes |
| 4 | U6, U7 | Both need only U5. Their files are disjoint (`adapters/http.py`, `api.py`, `access.py`, `test_access.py`, `test_api_legal.py`; `cli.py`, two other new app tests, the READMEs) |

Note for U3 and U5: the store callback is named `resolve` (not `decide`), because G10 bans the name `decide`.

## Test strategy

- Spec, tests and code stay independent. Every Guarantee row names its test. The splitter and key tests are
  table-driven from the rules in this plan, not from the code. Boundaries are tested explicitly: 4-digit keys,
  64-character ids, the effective-date day itself, the query limits 1/2000 and `k` 1/20, the abrogated empty body.
- Commands, from `platform/`: `lint-imports`, `pytest -rs`.
  - Memory-store unit tests need no services.
  - `test_store.py` SQL tests, `kernel/tests/test_migrations_all.py` and `app/tests/test_legal_through_retrieval.py`
    need the provided PostgreSQL on `localhost:5461`. They are marked `integration` and must not skip
    (`AFI_TESTS_FORBID_SKIPS=1`).
- No AFI data is used, so nothing is skipped for missing data.
- What a pass does not prove:
  - the quality of search on real texts with the real `bge-m3` (absent here; evaluation sets under `eval/` belong to
    ops);
  - that the real consolidated decree splits cleanly. The person loading it sees any `ambiguous_heading` refusal with
    its line number and switches that file to the structured form.

## Edge cases

- Empty corpus: lookup `None`, search `[]` with no retrieval call, health `corpus: "empty"`, `/legal/texts` `[]`.
- One version in one language only: lookup lists the other language as missing.
- The same import twice, or the same file under a renamed path: `unchanged`. One changed character: `VersionConflict`.
- The effective date equal to `at`: the new version. `at` before every version: `None`.
- Two versions with the same effective date: refused at import.
- Future effective date: it is the "latest" by the ruling's definition. The response carries `effective_date` so the
  caller can see it. A version-in-force-today default is not added, because the ruling says "latest unless asked".
- An abrogated article with an empty body: stored, never sent to retrieval (it refuses blank text), returned by lookup
  with an empty text. A version made only of such articles is marked indexed without a retrieval call (G20).
- A historical version imported after a newer one (backfill): the rebuild of that `(text_id, language)` keeps
  `current` on the newer one.
- A file with NUL or a lone surrogate, or one that raises anything unexpected: that file fails, the others are
  imported (G18, G19).
- An article longer than 1200 characters gives several retrieval chunks. Hits are deduplicated per article, so the
  result can hold fewer than `k`.
- A later version imported in French only: the default lookup resolves that version and lists Arabic as missing
  (never substituting the older Arabic text); search in Arabic still finds the latest Arabic version (G15). A person
  asks for the older version explicitly with `version=`.
- Articles present in French but not in Arabic for one version: no refusal. `list_texts` shows the counts per language.
- Arabic full-text matching of prefixed forms fails (`retrieval/README.md:68-70`). Search still works through vectors.
  Documented, not fixed here.
- Indexing failure: covered by G11 and G16. A model change in retrieval (`EmbeddingModelMismatch`) surfaces as
  `SearchUnavailable` until a person re-imports. A re-import retries the rebuild for any `(text_id, language)` with an
  unindexed version. A full
  re-index command after a model change is out of scope and noted in the module README.

## Project rules

- **Numbers from code.** Effective-date resolution, version choice and fingerprints are code. No deadline, penalty or
  threshold is computed here.
- **Humans decide.** The only write is a command a person runs on files a person wrote. Nothing is fetched, applied or
  published automatically. Nothing is awarded, signed, notified or paid.
- **Data protection.** Legal texts are public. Documents go to retrieval at level `public`, and `retrieval.embed` has
  only the local model (`registry.yaml:38`). proc_legal makes no model call of its own and imports no `inference` (G10).
  Errors and logs carry reasons, keys, line numbers and class names, never article text or queries.
- **Through `inference` by task name.** Embedding happens inside retrieval under `retrieval.embed`. proc_legal never
  calls a model.
- **Citations.** Every lookup and hit carries `text_id`, article, version, effective date, rank, label (`legal` or
  `recommendation`, or `internal`) and `fictitious`. Excerpts are verbatim (G7).
- **Documents are data.** Article text is stored and returned, never executed or interpreted. YAML is read with
  `safe_load`.
- **Module boundaries.** proc_legal imports only `modules.retrieval.contract` and `kernel.*`. The app imports
  `modules.proc_legal.contract` and `modules.proc_legal.adapters.http` (the existing router pattern). `lint-imports`
  must pass.
- **Languages.** Error messages in French. The API returns both languages as data. No screen (#49).
- **No API key, no data in the public repository.** Fixtures are invented and titled fictitious.

## Interaction surface

- **Contract consumers:** none today (see Current state). Future: #73 (`normalize_article_key`, `get_article`,
  `list_texts`), #54 (`import_source`), #49 (`search`, `get_article`).
- **retrieval:** first consumer of `retrieval.contract.index/search` (no other consumer: `app/tests/
  test_retrieval_through_inference.py` is a test). It uses collection `proc_legal`, which no one else uses. The rebuild
  per `(text_id, language)` re-embeds that text's articles in every version; on the real corpus that is a few hundred
  short documents per import, run by a person, with the local model.
- **Schema:** `proc_legal_0002` adds four tables, one function and triggers in schema `proc_legal`. There is no
  cross-schema foreign key. `kernel/tests/test_migrations_all.py` `EXPECTED_RELATIONS` gets one line.
- **Roles:** `READ_TENDERS | {"legal_admin"}` reads. `afi_agent`, `dalila_admin` and `super_admin` get 403, and no
  session gets 401.
- **Shared files** (each append-only, listed in its unit; a concurrent proc_drafts plan may edit `app/api.py`,
  `app/access.py` and `app/tests/test_access.py`, so expect a textual merge at the `include_router` tuple and the
  `LITERAL_MATRIX` count line `:218`):
  - `app/api.py`, `app/access.py`, `app/tests/test_access.py` (U6);
  - `app/cli.py`, `README.md` (U7);
  - `kernel/config.py`, `kernel/tests/test_config.py`, `conftest.py`, `.env.example` (U5);
  - `kernel/tests/test_migrations_all.py` (U3).
- **PR #114** is merged (`c496e7a`). U5 appends `"legal_store"` to the pinned set it fixed.
- **Concurrent #50 branch:**
  - It adds two `LITERAL_MATRIX` entries and `+ 2` on the count line of `app/tests/test_access.py`, two lines in
    `app/access.py`, and route rows in `README.md`.
  - It does not touch `app/api.py`, `kernel/config.py` or `kernel/tests/test_migrations_all.py`.
  - Merge order is free. The second branch keeps both sets of additions.
- **Events and jobs:** none. No Celery job, no event published.
- **Screens:** none (#49). `web/` does not call `/legal` (checked: no fetch, no type).

## Risks and open questions

- **BLOCKING:** none. The scope ruling settles every design question that needs the requester.
- Non-blocking: should `circular` admit `internal`? Assumed no (`legal` or `recommendation`), since `internal` in this
  project means AFI's own rules.
- Non-blocking: route roles. Assumed `READ_TENDERS | {"legal_admin"}`, the precedent of `/rules/penalty`. Legal text
  is public, so a wider set is harmless if the product owner asks.
- Non-blocking: a full re-index command after an embedding-model change. Assumed later (README notes it).
- Open blocker issues: #10 is closed (retrieval merged in PR #107). No open blocker.
- Owed by a person afterwards (not a blocker to this issue's Done when, per the ruling): the consolidated decree in
  French and Arabic and the ONMP guides, converted to the source format and imported. Until then, the issue's
  "Done when" ("looking up an article returns its text and version in both languages") is proven on fictitious text
  only.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` with the provided PostgreSQL and Redis, with no skip.
2. Real path, with `LEGAL_STORE=db` and a migrated database:
   - `python -m kernel.migrations upgrade`;
   - `rassed import-legal modules/proc_legal/tests/fixtures/*.yaml --fictitious` prints one report per file
     (`indexed=false` on this machine, since there is no local `bge-m3`);
   - rerun it: every status is `unchanged`;
   - `curl` with a `legal_admin` session `GET /legal/texts/fictif-decret-achats/articles/50?version=v1` returns both
     `fr` and `ar` text, version `v1`, effective date and `fictitious: true`;
   - separately, `GET /legal/texts/fictif-decret-achats/articles/50` (no version) resolves `v2`, returns the French
     text and lists `ar` in `missing_languages`;
   - `GET /legal/search?q=...` returns 503 (`index_incomplete`) on this machine without an embedder, or verbatim cited
     hits of the current versions with one;
   - `GET /health/proc_legal` shows `corpus: "fictitious_only"`.
3. Regressions to watch after merge: `/health` turning degraded (a store failure, never an empty corpus), and the
   access matrix count.

## Out of scope

- The agent, the legal screen and any generated answer (#49).
- Confirming the rule catalogue's articles and versions (#73).
- Regulatory watch and pending publications (#54).
- Amendment links between versions, internal notes and rule validation (#62).
- PDF reading and OCR (#55).
- A bulk re-index command after an embedding-model change.
- Loading the real texts (a person's task, see Risks).

## Design review

Round 1 (the only round), Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `e0a8b5f`. The decision-maker
ruled on the findings; the rulings are applied as written.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** SOUND WITH FIXES.

**Raised and fixed**

1. **A populated but unindexed corpus would answer `[]`, not 503** (audit major, red team major).
   - What was wrong: retrieval returns `[]` for an empty collection (`retrieval/service.py:155`), so the old wrapper
     could never raise, and `test_no_embedder_keeps_version_unindexed` contradicted the code.
   - The plan now says: search computes its covered set and raises `SearchUnavailable("index_incomplete")` from
     proc_legal's own `indexed_at` state before any index call. An empty covered set still returns `[]`.
   - Where: Approach § Search steps 1 and 2; G16 with three tests (service, real retrieval, route).
2. **Older versions could crowd out the current one** (red team major).
   - What was wrong: the version filter ran after the candidate cap.
   - Evidence that retrieval can filter inside its query: `metadata @> CAST(:filters AS jsonb)` at
     `retrieval/adapters/sql.py:167`, and `bool` metadata at `retrieval/contract.py:20`.
   - The plan now says:
     - every indexed document carries `metadata.current`;
     - indexing rebuilds a whole `(text_id, language)` in one `retrieval.index` call, so `current` moves atomically
       (`adapters/sql.py:288-315`);
     - a default search filters `current=true` inside retrieval;
     - the rebuild runs under a per-text index lock and reads state after taking it, so concurrent imports converge;
     - if too few hits survive the check, one refetch at `MAX_K`.
   - Where: G17 (five identical versions, `k=1`, current hit returned) with a real-retrieval test and a memory test;
     G21 for the flip and the lock.
3. **NUL and lone surrogates escaped validation and could abort the CLI loop** (red team major).
   - The plan now says:
     - every string of a source is checked in the `LegalSource`/`SourceArticle` validators →
       `SourceRefused("unsupported_character")`, which does not echo text;
     - the loader maps YAML errors and unreadable files to typed refusals;
     - the CLI wraps each file in its own `try`, prints a class name only for an unexpected exception, continues, and
       exits 2.
   - Where: G18 and G19, with tests in `test_contract.py`, `test_sources.py` and `test_cli_import_legal.py`.
4. **A version with no indexable article stayed unindexed forever** (red team minor).
   - What was wrong: retrieval refuses `index([])` (`retrieval/service.py:96`).
   - The plan now says: `RetrievalIndex.index` returns `None` without a call, and the rebuild marks the versions
     indexed with model `none`.
   - Where: G20.
5. **The smoke check could not show both languages** (audit minor). Verification now looks up article `50` at
   `version=v1` (both languages), and separately checks that the default lookup resolves the French-only `v2` and
   lists Arabic as missing.
6. **Stale evidence.** The empty-collection line was cited as `retrieval/service.py:205-207`; it is `:155`. The
   `test_config.py` note is updated for merged PR #114. The concurrent #50 edits to `test_access.py`, `access.py` and
   `README.md` are recorded under Interaction surface.

**Raised and rejected**

- **Unit sizes** (audit minor: U2 lists 8 files, U3 7, U5 6). Kept as they are, per the decision-maker's ruling 6:
  - U2's extra files are four small YAML fixtures;
  - U3's extra file is a one-line edit to `test_migrations_all.py`;
  - U5's extras are one-line, append-only edits to `kernel/config.py`, `test_config.py`, `conftest.py` and
    `.env.example`.
  Each unit still reads well under fifteen files. Splitting them would add a wave and shared-file edges without making
  any unit easier to hold in one context.

**Could not be checked**

- Both runs could not execute the proposed migrations, SQL concurrency, routes or tests, because none of them exist
  yet.
- The audit ran `lint-imports --no-cache` on the current tree: all three contracts passed.
