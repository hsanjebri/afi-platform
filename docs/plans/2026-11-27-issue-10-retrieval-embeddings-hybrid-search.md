# Retrieval module: BGE-M3 embeddings, pgvector, hybrid search with sources

- **Issue:** #10 (kata `3hec`)
- **Status:** Ready for build after two audit rounds (the cap); rulings A1-A7 and B1-B5 of the decision-maker on #10 applied
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/retrieval`, `platform/modules/inference/registry.yaml` (append only) and the registry-pinning assertions of two inference tests (ruling A1), `platform/kernel/tests/test_migrations_all.py`, `platform/app/tests/`, `README.md`
- **Plan item:** S1-09 (phase 1, wave 1)
- **Base:** `origin/main` at `f5fa918`
- **Branch:** `issue-10-retrieval-embeddings-hybrid-search`
- **Date:** 2026-11-27

## Context

Both products need to find a passage and say where it comes from: Rassed's legal assistant
must cite the article and version of the decree, and Dalila's FAQ must link its source. The
`retrieval` module exists only as a typed stub. Nothing can index or search a document yet,
and no embedding model is registered for local use.

This issue builds the module: documents are split into chunks, embedded through the
`inference` module by task name with a local BGE-M3 served by Ollama, stored in PostgreSQL
with pgvector, and searched by a hybrid of cosine similarity and full-text search fused by
reciprocal rank fusion. Every hit carries the document's source and citation metadata. It is
done when a question returns the right passage with its source, proved on a small synthetic
corpus with a deterministic fake embedder. Retrieval quality with the real model is measured
by the evaluation sets (#18); the legal corpus itself is #48.

The decision-maker's scope ruling on #10 (comment 7224202488) binds this plan:

- **S1** embeddings go through `modules.inference.contract.embed` by task name. Add a local
  Ollama `bge-m3` model (1024 dimensions, local clearance) and a `retrieval.embed` task to
  `modules/inference/registry.yaml`, append only. No other inference file is touched (#98 is
  changing the inference pipeline concurrently).
- **S2** every document carries a data level; unlabelled means confidential; the level is
  passed as `EmbedRequest.level`; a query is embedded at the highest level of its collection.
- **S3** each chunk stores the model id and dimension; searching with a mismatched model is
  refused, never silently mixed.
- **S4** hybrid search: pgvector cosine plus PostgreSQL full-text search (`simple`
  configuration), fused by reciprocal rank fusion, deterministic for equal inputs.
- **S5** a document without `source` is refused; citation metadata is copied verbatim into
  every chunk and every `Hit`; a chunk never spans two documents.
- **S6** indexing the same document id again replaces its chunks.
- **S7** tests use a deterministic fake embedder through inference's test seam; no network, no
  model download; running Ollama with `bge-m3` is a deployment step to document.
- **S8** retrieval never calls `generate`; excerpts are returned as data.
- **S9** out of scope: the legal corpus (#48) and reranking.

## Current state

Paths are relative to `platform/` unless they start with `.`, `docs/` or `README.md`.

- `modules/retrieval/contract.py:11-12`: `SCHEMA = 'retrieval'`, `PLANNED = ['index', 'search']`.
  `Document` :15-21 has `id, collection, source, title, text, metadata: dict[str, Any]`; no
  data level, no citation field. `IndexReport` :24-27, `Hit` :30-35 (`citation: dict` with
  the comment "article, version, page..."). `index` :38, `search(query, collection, k=5,
  filters=None)` :44, `health()` :50-51 returns `stub_health(...)`.
- `modules/retrieval/service.py:5-13`: `index` and `search` raise `NotImplementedError`.
- `modules/retrieval/migrations/retrieval_0001_schema.py:1-15`: root revision, creates the
  schema only; its docstring says tables come as `retrieval_0002` and later.
- `modules/retrieval/tests/test_contract.py:6-16`: `test_health_reports_stub` and
  `test_planned_function_not_built_yet` pin the stub.
- `modules/inference/registry.yaml:12-18`: `lunaroute.embed` (external, `clearance:
  internal`, `dimensions: 1024`, `to_confirm`); :19-25 `ollama.chat` (`clearance:
  confidential`, no `embed`); :30 the only embed task is `proc.embed`. No local embed model.
- `modules/inference/contract.py:285` (and service `service.py:303`): `embed(request:
  EmbedRequest) -> EmbedResult`. `EmbedRequest` :128 has `task`, `texts` (min 1, no max),
  `level: DataLevel | None`. `EmbedResult` :219-222 has `task`, `vectors`, `usage:
  CallUsage`; `CallUsage` :159 carries `provider`, `model` (the **registry id** of the model
  that served the call), `cached`, `fallback_used`. There is no dimension field: the
  dimension is `len(vector)`, which the service checks against the registry declaration.
- Inference gating (from exploration of `gate.py`, `locality.py`): `lunaroute.embed` is
  capped at `internal` and silently dropped from the chain for a confidential call; an
  `ollama` model keeps its declared clearance only when `OLLAMA_BASE_URL` resolves to
  loopback or a host in `INFERENCE_LOCAL_HOSTS`; `personal` is above every clearance and is
  refused everywhere (`kernel/data_levels.py:12,34-39`). A confidential embed is never cached.
- `kernel/data_levels.py:11-31`: `DataLevel`, `DATA_LEVELS`, `effective_level(None) ==
  "confidential"`, `highest_level(...)`.
- Inference's test seam is `modules/inference/runtime.py:42` `build_runtime(settings, *,
  adapters=...)` and `:108` `use_runtime(rt)`; it is **not** on `contract.py`
  (`contract.py:354-369` exposes only `list_tasks`, `list_models`, `health` beside the model
  calls). `adapters/fake.py:107` `FakeAdapter.embed` is a sha256 hash, deterministic but with
  no semantic neighbourhood. `tests/helpers.py` has `write_registry` and `fake_model`.
- `pyproject.toml:58-83`: import-linter independence contract over all modules with the single
  exemption `modules.** -> modules.*.contract`. `modules.retrieval.tests` is inside the
  package, so a retrieval test may **not** import `modules.inference.runtime`.
- `app/tests/test_api_stored_alerts.py:6-8` and `app/tests/test_worker_events.py:44-46`: the
  established place for cross-module wiring tests imports module internals and module test
  helpers from `app/tests` (outside the independence contract).
- `modules/inference/tests/test_registry.py:14-17` asserts the exact list of model ids
  `["lunaroute.chat", "lunaroute.embed", "ollama.chat"]` and the exact set of task names;
  `:18-20` requires every chain model to be `to_confirm`.
  `modules/inference/tests/test_runtime.py:112` asserts `info["tasks"] == 4 and
  info["models"] == 3`. Appending to the registry breaks both (answered by ruling A1).
- Persistence prior art: `kernel/db.py` `get_engine()` (lru-cached), SQLAlchemy Core with
  `MetaData(schema=SCHEMA)` (`modules/proc_contracts/adapters/sql.py:1-20`), injectable engine
  `SqlRepository(engine=None)` (:~118), `UndefinedTable` translated to `SchemaNotMigrated`
  (:~110), delete-then-insert in one `engine.begin()` (:133-139).
- Migrations: `kernel/migrations/__init__.py` runs the kernel first then every module with a
  `migrations/` dir; `env.py` sets `search_path TO "<owner>", public` and takes an advisory
  lock. `kernel/migrations/versions/kernel_0001_extensions.py:11` creates `vector` in
  `public`. `kernel/tests/test_migrations_all.py:33-39` `EXPECTED_RELATIONS` lists every
  table per schema; a round trip and a run-twice test exist.
- SQL tests: `modules/proc_contracts/tests/test_stored_alerts_sql.py:1-30` (`integration`
  marker, `skipif(not db_available())`, `temporary_database()` + `guarded_engine(url)` +
  `migrations.upgrade(engine=eng)`); `kernel/testing.py` `configured_database(url)` repoints
  `DATABASE_URL` and the `get_engine` cache. `kernel/pytest_skip_gate.py` fails the run on any
  non-`afi_data` skip when `AFI_TESTS_FORBID_SKIPS=1`.
- CI `.github/workflows/tests.yml`: `docker compose up -d --wait postgres redis` builds
  `docker/postgres` (`FROM postgis/postgis:16-3.6` plus `postgresql-16-pgvector`,
  `docker/postgres/Dockerfile:5-8`), sets `DATABASE_URL` and `AFI_TESTS_FORBID_SKIPS: "1"`,
  runs `lint-imports` then `pytest -rs`. SQL tests therefore run in CI and pgvector exists.
- `app/api.py:18` lists `retrieval` in `MODULES`; `/health` (:36-54) calls each module's
  `health()`; `app/tests/test_api.py` asserts the aggregate `/health` is `ok` with no
  database guaranteed, so retrieval's `health()` must not open a database connection or
  report `down` without one.
- `README.md:219` lists `retrieval` among the stub modules.

- `modules/inference/contract.py:255-261`: `ModelSpec` exposes `id`, `provider`, `name`
  (provider-side), `clearance`, `operations`, `enabled`; no dimensions. `list_models()`
  (`contract.py:360`, `registry.py:125-126`) returns them sorted by id. A registry entry's
  `name` can change under the same `id` and the same dimensions (`registry.py:113-120`: only
  the cache fingerprint notices), so `usage.model` plus the dimension does not identify a
  vector space.
- `modules/inference/contract.py:51-57`: inference's `_hide_input` replaces `input` but keeps
  each error's `loc` and `msg`; a dictionary key is part of `loc`, so a key reaches
  `str(error)` and `errors()`. Copying that pattern is not enough for retrieval.
- `kernel/db.py:10-13`: the shared engine is built without `hide_parameters`, so a SQLAlchemy
  error's string carries the bound parameters (document text included). The audit module on
  `origin/main` is a stub; there is no error-sanitising store to copy.

**What does not exist**

- No consumer of `modules.retrieval` anywhere (proc_legal, Dalila, routes, worker, eval).
- No `vector` column, ANN index, `tsvector`, GIN index, `ts_rank` or `<=>` query anywhere; only
  `CREATE EXTENSION vector`.
- No `pgvector` Python package in `pyproject.toml` (and none is added: see Approach).
- No public test seam on `modules.inference.contract`; no semantic fake embedder.
- No dimension in `EmbedResult` and no dimension in `list_models()` (`ModelSpec`).
- No batching of embed texts in inference: retrieval batches itself.
- No Ollama service in `docker-compose.yml` or CI; no `ollama pull` documentation.
- No retrieval README, no doc on chunk size, table names or hybrid scoring.

## Approach

### Rulings after audit round 1 (bind this plan)

Posted on #10 under "Ruling after audit round 1":

- **A1** BLOCKING Q1 answered yes: U1 may edit exactly the registry-pinning assertions in
  `test_registry.py` and `test_runtime.py`. No external fallback on `retrieval.embed`.
- **A2 Search consistency.** Profile, candidate selection and fetch run in one read-only
  transaction at `REPEATABLE READ`; the fetch re-applies the collection, model and filter
  conditions.
- **A3 SQL errors leak nothing.** The store catches every database error and raises a
  retrieval error carrying only the operation and the exception class name, with no logged
  message or traceback. Document validation refuses NUL characters.
- **A4 Model reference** = registry id + provider-side model name + dimensions, read through
  the inference contract, compared on index and on search.
- **A5 Validation errors** expose only the top-level field name and the error type.
- **A6 Done-when test** also asserts `Hit.excerpt` equals the expected passage text.
- **A7 No transaction waits on a model call** (amends A2). Search reads the profile in a short
  read (only to choose the level), embeds the query outside any transaction, then opens the
  read-only `REPEATABLE READ` snapshot, re-reads the profile, refuses unless its full model
  reference equals the query vector's, and selects and fetches as A2 says.

Posted on #10 under "Ruling after audit round 2":

- **B1** Validation refuses any string field, dict key or string value that does not encode as
  UTF-8 (lone surrogates), besides NUL. The store wraps **every** exception raised during a
  database operation into `StoreFailure(operation, error_class)`, nothing chained.
- **B2 Stale level.** Inside the snapshot, refuse unless the collection's highest level is not
  above the level the query was embedded at.
- **B3 SQL parameter logging.** The retrieval SQL adapter uses its own engine, created with
  `hide_parameters=True` from the configured database URL and injectable in tests;
  `kernel/db.py` is not changed.
- **B4 Error rebuild** with `PydanticCustomError`: original type, fixed message, top-level
  `loc` only, input hidden.
- **B5** U5 depends on U1; waves unchanged.

### Shape

```
contract.index(documents) ─▶ service.Retrieval.index
   validate all (refuse before any model call) ─▶ chunking.chunk_text per document
   ─▶ inference.contract.embed(EmbedRequest(task="retrieval.embed", texts, level)) per level, batches of 32
   ─▶ model reference = (usage.model, list_models()[usage.model].name, len(vector)); one per call
   ─▶ check vector count, finite non-zero vectors
   ─▶ adapters/sql.SqlStore.replace(...)  (one write transaction, advisory lock on the collection)

contract.search(query, collection, k, filters, level) ─▶ service.Retrieval.search
   validate arguments
   ─▶ store.profile(collection)                           (short read, only to choose the level)
        empty: [] without any model call; two model references: refuse
   ─▶ embed the query at highest(collection levels [, caller level])   (outside any transaction)
   ─▶ query reference = (usage.model, list_models()[usage.model].name, len(vector))
   ─▶ with store.snapshot(collection) as snap:            (one read-only REPEATABLE READ transaction)
        snap.profile() again ─▶ refuse unless it holds exactly one reference, equal to the query's
        (an empty profile now gives [])
        ─▶ refuse (CollectionChanged) if its highest level is above the level the query was embedded at (B2)
        ─▶ snap.vector_candidates + snap.text_candidates ─▶ fusion.rrf ─▶ snap.fetch(keys, same conditions)
   ─▶ Hits
```

New files in `modules/retrieval`: `chunking.py` and `fusion.py` (pure), `adapters/sql.py`
(the only SQL), `service.py` (orchestration), `migrations/retrieval_0002_chunks.py`. No other
module changes except the registry append.

### Registry (S1)

Appended to `modules/inference/registry.yaml`, at the end of `models:` and at the end of
`tasks:`, nothing else edited:

```yaml
  - id: ollama.bge-m3
    provider: ollama
    name: bge-m3
    clearance: confidential       # granted only for a local destination
    operations: [embed]
    dimensions: 1024
    to_confirm: true
...
  - {task: retrieval.embed, operation: embed, priority: background, model: ollama.bge-m3}
```

**No fallback on `retrieval.embed`** (A1). A fallback is a different vector space: a query it
embeds can never be searched against BGE-M3 vectors (S3 refuses it), and documents it embeds
would bind a collection to the external model while Ollama is down. A local-only chain also
means no document text ever leaves the platform through this task. `to_confirm: true`
because the registry test requires it for every chain model (`test_registry.py:18-20`).

### Model reference (S3, A4)

A model reference is the triple `(model_id, model_name, dimensions)`:

- `model_id` = `EmbedResult.usage.model` (the registry id of the model that served the call);
- `model_name` = the `name` of the `ModelSpec` with that id in
  `modules.inference.contract.list_models()`, read once per `index`/`search` call, after the
  embed calls; an id absent from `list_models()` is refused (`EmbeddingModelMismatch`);
- `dimensions` = `len(vector)` (the same for every vector of the call, else refused).

Every chunk stores all three. Index and search compare all three. Changing a model's `name`
under the same id therefore makes every existing chunk of every collection a mismatch until it
is re-indexed or deleted.

### Data model (one table)

`retrieval.chunks`, migration `retrieval_0002_chunks` (`down_revision = "retrieval_0001"`):

| column | type | rule |
| --- | --- | --- |
| `collection` | text not null | part of PK |
| `document_id` | text not null | part of PK |
| `chunk_index` | integer not null, `>= 0` | part of PK; 0..n-1 per document |
| `source` | text not null, `btrim(source) <> ''` | verbatim from the document |
| `title` | text not null | verbatim |
| `level` | text not null, in `('public','internal','confidential')` | effective level of the document |
| `citation` | jsonb not null default `'{}'` | verbatim from the document |
| `metadata` | jsonb not null default `'{}'` | filterable, exact match |
| `excerpt` | text not null | the chunk, a verbatim slice of the document text |
| `embedding` | `public.vector` not null (no fixed dimension) | |
| `model_id` | text not null | registry id |
| `model_name` | text not null | provider-side name |
| `dimensions` | integer not null, `> 0`, `= vector_dims(embedding)` | |
| `tsv` | `tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, title \|\| ' ' \|\| excerpt)) STORED` | |

Primary key `(collection, document_id, chunk_index)`; GIN index on `tsv`; btree index on
`(collection, model_id, model_name, dimensions)`. A document is identified by
`(collection, id)`: the same id in two collections is two documents.

The vector column has no fixed dimension, so a test model of 8 or 64 dimensions and BGE-M3's
1024 use the same table, and a later model change needs no migration. The price is no ANN
index: search is an exact scan filtered by collection and model reference. That is
deterministic (an HNSW index is approximate and could return different neighbours) and fast
enough for the corpora in view (a decree's articles, an FAQ). An ANN index per model is a
later change.

No `pgvector` Python dependency: `adapters/sql.py` defines a small SQLAlchemy
`UserDefinedType` rendering `vector`; vectors are bound as the text literal
`'[x1,x2,...]'` (each value `repr(float(x))`) and cast in SQL with `CAST(:v AS vector)`. The
migration carries its own frozen copy of that type, as `proc_contracts_0002_alerts.py` does
for its definitions.

### Contract (S2, S5)

`modules/retrieval/contract.py` after this change (names are binding; bodies delegate to
`service` lazily as today):

```python
SCHEMA = "retrieval"
EMBED_TASK = "retrieval.embed"
MAX_K = 50
MAX_QUERY_CHARS = 2000
CitationValue = str | int | float | bool | None

class Document(_PrivateModel):            # validation errors: top-level field and type only (R15)
    id: str                               # 1..200 chars, not blank
    collection: str                       # ^[a-z][a-z0-9_]{0,62}$
    source: str                           # required; refused when blank after strip
    title: str = ""
    text: str                             # refused when blank after strip
    level: DataLevel | None = None        # None = confidential (fail closed)
    citation: dict[str, CitationValue] = {}   # article, version, page...: copied verbatim
    metadata: dict[str, CitationValue] = {}   # filterable by exact match
    def data_level(self) -> DataLevel     # effective_level(self.level)
    # Refused in id, source, title, text, and in every key and string value of citation and
    # metadata: NUL ("\x00", PostgreSQL text cannot hold it) and any string that does not
    # encode as UTF-8 (`s.encode("utf-8")` raises, e.g. a lone surrogate "\ud800") (B1)

class ModelRef(BaseModel):
    model_id: str; model_name: str; dimensions: int

class IndexReport(BaseModel):
    collection: str; documents: int; chunks: int; replaced_chunks: int; model: ModelRef

class Hit(_PrivateModel):
    collection: str; document_id: str; chunk_index: int
    source: str; title: str; excerpt: str
    score: float                          # fused RRF score, comparable only within one result
    level: DataLevel                      # the document's effective level
    citation: dict[str, CitationValue]
    model: ModelRef

class RetrievalError(Exception)
class DocumentRefused(RetrievalError)          # carries the document id or batch position and a reason code, never content
class EmbeddingModelMismatch(RetrievalError)   # carries `expected` and `got` ModelRef(s)
class StoreError(RetrievalError)               # carries only `operation` and `error_class`
class StoreNotMigrated(StoreError)
class CollectionChanged(RetrievalError)        # carries `embedded_level` and `current_level` only (B2)

def index(documents: list[Document]) -> IndexReport
def search(query: str, collection: str, k: int = 5,
           filters: dict[str, CitationValue] | None = None,
           level: DataLevel | None = None) -> list[Hit]
def delete_documents(collection: str, document_ids: list[str]) -> int   # chunks removed
def health() -> ModuleHealth
```

`_PrivateModel` is retrieval's own base (not imported from inference). On a
`ValidationError` it builds a new one, outside the `except` block (so no `__context__`
reaches it), with `ValidationError.from_exception_data(<model name>, lines, hide_input=True)`
where every line is `{"type": PydanticCustomError(<original type string>, "invalid value"),
"loc": (<top-level field name>,) or (), "input": "<hidden>"}` (B4). Built-in error types are
never re-used directly (they need their context, e.g. `value_error` needs `error` and
`greater_than_equal` needs `ge`, and rebuilding them without it raises `TypeError`); the
custom error keeps the original type string, a fixed message, no context, no value, no nested
key. `search` validates its arguments through a private `_SearchArgs(_PrivateModel)` (query,
collection, `k` with `ge=1, le=MAX_K`, filters, level), with the same NUL and UTF-8 refusals
on the query and on filter keys and string values, so a filter key gets the same treatment;
argument errors are therefore `ValidationError`s with the same redaction.

`DataLevel` and `effective_level` come from `kernel.data_levels`; `EmbedRequest`,
`EmbedResult`, `embed`, `list_models`, `list_tasks` from `modules.inference.contract` only.

`delete_documents` is added because S3 needs a way out: after a model change, a collection
whose documents cannot all be re-indexed in one call must be emptied before it can be
searched again.

### Rules (each is a guarantee later work relies on, with the test that breaks if it fails)

- **R1 Refusal before any model call.** `index` validates the whole batch (non-empty list,
  one collection, unique ids, no `personal` level; field validation already done by
  `Document`) before the first `embed` call; a refused batch makes no model call and writes
  nothing. `test_service.py::test_refusal_happens_before_any_embed_call`.
- **R2 Level of a document.** Each chunk is embedded with `EmbedRequest.level =
  document.data_level()`; one `EmbedRequest` never mixes levels; unlabelled is
  `confidential`. `personal` documents are refused by retrieval (`DocumentRefused`): personal
  data must be removed before indexing. `test_service.py::test_unlabelled_document_embedded_as_confidential`,
  `::test_one_request_never_mixes_levels`, `::test_personal_document_refused`.
- **R3 Level of a query.** The query is embedded at `highest_level(levels in the collection)`;
  when the caller passes `level`, at `highest_level(collection levels + [level])` (the
  caller can only raise it). An empty collection returns `[]` with no model call.
  `test_service.py::test_query_level_is_collection_highest`,
  `::test_caller_level_only_raises`, `::test_empty_collection_makes_no_model_call`.
- **R4 One model reference per collection.** All vectors of one `index` call must resolve to
  the same model reference, else `EmbeddingModelMismatch` and nothing is written. Inside the
  write transaction, after deleting the chunks being replaced, if the collection still holds
  chunks of another reference, the transaction rolls back with `EmbeddingModelMismatch`.
  `search` refuses when the collection holds more than one reference, or when the query's
  reference differs from it. Candidate and fetch queries also filter on the full reference.
  `test_service.py::test_two_models_in_one_index_call_refused`,
  `::test_search_refused_on_model_id_mismatch`, `::test_search_refused_on_dimension_mismatch`,
  `::test_same_id_with_changed_name_is_refused` (A4, on index and on search),
  `::test_unknown_model_id_is_refused`,
  `test_hybrid_sql.py::test_second_model_refused_and_collection_unchanged`,
  `::test_reindexing_every_document_switches_model`.
- **R5 Vectors are valid.** `len(vectors) == len(texts)` for every call; every value is
  finite; no vector has zero norm (cosine of a zero vector is undefined). Otherwise
  `RetrievalError`, nothing written. `test_service.py::test_invalid_vectors_refused`.
- **R6 Citations verbatim.** `source`, `title` and `citation` are stored and returned exactly
  as given, for every chunk and every hit (JSON scalar values only, so the JSONB round trip
  is exact). `test_hybrid_sql.py::test_citation_copied_verbatim_into_every_chunk_and_hit`.
- **R7 A chunk never spans two documents.** Chunking is per document; every excerpt is
  `document.text[start:end]` of its own document. `test_chunking.py` properties and
  `test_hybrid_sql.py::test_chunk_never_spans_documents`.
- **R8 Re-index replaces.** Indexing `(collection, id)` again deletes all its previous chunks
  and inserts the new ones in one transaction; a failure (embedding or SQL) leaves the
  previous chunks untouched because embedding happens before the write transaction opens.
  `test_hybrid_sql.py::test_reindex_replaces_chunks`, `::test_reindex_twice_is_idempotent`,
  `::test_failed_reindex_keeps_previous_chunks`.
- **R9 Deterministic search.** For equal inputs and equal table contents the result list is
  identical: each candidate list is ordered by its score then `(document_id, chunk_index)`;
  fusion sorts by `(-score, document_id, chunk_index)`. `test_fusion.py::test_ties_broken_by_key`,
  `test_hybrid_sql.py::test_search_is_deterministic`.
- **R10 No generation.** No module file in `modules/retrieval` references `generate`,
  `stream` or `decide` of the inference contract. `test_service.py::test_retrieval_never_calls_generation`
  (AST scan of the package sources).
- **R11 No text in errors or logs.** Every error raised by retrieval (`DocumentRefused`,
  `EmbeddingModelMismatch`, `CollectionChanged`, `StoreError`, `RetrievalError`, `ValueError`) carries ids, model
  references, positions, counts, operation names and exception class names only: never
  document text, titles, sources, citation or metadata keys or values, excerpts, the query
  or filter keys. Retrieval logs nothing about content. `test_service.py::test_errors_never_carry_text`.
- **R12 No transaction waits on a model call (A7).** All `embed` calls of `index` complete
  before `SqlStore.replace` opens its transaction. In `search`, the first profile read is a
  short read that is closed before the query is embedded, and the snapshot (R13) opens only
  after the embed call has returned. `test_service.py::test_no_transaction_open_during_query_embedding`
  (the stub store records open/close; the fake embedder asserts no read or snapshot is open
  when it is called).
- **R13 Search reads one snapshot (A2, A7).** After the query is embedded, `search` re-reads
  the profile, refuses with `EmbeddingModelMismatch` unless it holds exactly one model
  reference equal to the query vector's (id, provider name, dimensions), then reads both
  candidate lists and the passages, all inside one read-only `REPEATABLE READ` transaction
  (`SqlStore.snapshot`). A re-index committed between the query embedding and the snapshot
  under another reference is therefore refused, not mixed:
  `test_hybrid_sql.py::test_reindex_committed_between_embedding_and_snapshot_is_refused` (named
  by ruling A7: the fake embedder, before returning, re-indexes every document of the
  collection on another connection under a different model reference and commits; `search`
  raises `EmbeddingModelMismatch` and returns no hit). Inside the same snapshot, `search` also
  refuses with `CollectionChanged` unless the re-read profile's highest level is not above the
  level the query was embedded at (B2), so a query is never run against a collection more
  sensitive than its embedding call was cleared for:
  `test_hybrid_sql.py::test_confidential_reindex_between_profile_and_snapshot_is_refused`
  (named by ruling B2: public collection; the fake embedder, before returning, re-indexes one
  document as `confidential` under the same model reference and commits; `search` raises
  `CollectionChanged` and returns no hit) and `test_service.py::test_stale_level_refused`. The
  fetch re-applies `collection`, the full model reference and the filters, so a returned
  passage always meets the conditions it was ranked under; a key the fetch does not return is
  dropped, never replaced. `test_store_sql.py::test_snapshot_ignores_commit_between_candidates_and_fetch`,
  `test_hybrid_sql.py::test_reindex_committed_between_candidates_and_fetch_changes_nothing`
  (named by ruling A2: a hook runs between candidate selection and fetch, re-indexes a ranked
  document on another connection with another model and with metadata that fails the
  filters, and commits; the returned hits equal those of the same search without the hook, and
  none carries another model reference or fails the filters).
- **R14 Store errors and SQL logs leak nothing (A3, B1, B3).** **Every** exception
  (`Exception`, not only `SQLAlchemyError`: psycopg's parameter encoding raises a bare
  `UnicodeEncodeError` carrying the text) raised during a database operation inside
  `SqlStore` (and its `Snapshot`) is caught, reduced to `(operation, class name of the driver
  exception when there is one, else of the exception)`, and re-raised as `StoreFailure`
  **after** leaving the `except` block, so the new exception has neither `__cause__` nor
  `__context__`; nothing is logged. `UndefinedTable` becomes `TablesMissing`; `ModelConflict`
  (raised by the store itself) passes through unchanged. The service maps them to `StoreError`
  / `StoreNotMigrated` the same way. The store's default engine is its own, created with
  `hide_parameters=True` (B3), so SQLAlchemy's own statement logging never prints parameters.
  Tests: `test_store_sql.py::test_sql_error_carries_no_parameter` (an excerpt with a NUL and a
  marker inserted directly through the store: the error's `str`, `repr`, `args`, `__cause__`,
  `__context__` contain no marker), `test_store_sql.py::test_unicode_encode_error_carries_no_marker_or_cause`
  (named by ruling B1: a record whose source holds `"\ud800"` and a marker, inserted directly
  through the store, forces a `UnicodeEncodeError`; the `StoreFailure` has no marker in `str`,
  `repr` or `args` and `__cause__`/`__context__` are `None`),
  `test_store_sql.py::test_sql_parameters_never_logged` (named by ruling B3: with
  `caplog.set_level(logging.INFO, logger="sqlalchemy.engine")`, an insert and a search through
  a store on `make_engine(url)` leave no marker in the captured logs; a control engine built
  without `hide_parameters` on the same calls does show the marker, proving the capture works),
  `test_hybrid_sql.py::test_marker_never_reaches_error_or_logs` (named by ruling A3, through
  `Retrieval.index` with a store whose engine is pointed at a database without the table, and
  with a NUL-bearing document refused at validation: the marker is in no error and no log).
- **R15 Validation errors leak nothing (A5).** A `ValidationError` from `Document` or
  `_SearchArgs` exposes only the top-level field name and the error type.
  `test_contract.py::test_citation_key_marker_never_in_validation_error` (named by ruling A5:
  a citation `{marker: []}` is refused and the marker appears neither in `str(error)`, nor in
  `repr(error)`, nor in `error.errors()`, nor in `error.json()`), plus the same for a
  metadata key, a filter key and a text value. The rebuild itself (B4):
  `test_contract.py::test_sanitized_errors_keep_type_and_drop_everything_else` (named by ruling
  B4: a blank `source` gives type `value_error`, `k=0` gives `greater_than_equal`, a citation
  `{marker: []}` gives the nested-key case; each rebuilt error constructs without `TypeError`,
  keeps its original type, has `loc` of exactly one top-level field, the fixed message, no
  `ctx`, and input hidden). `test_contract.py::test_lone_surrogate_in_source_is_refused` (named
  by ruling B1: a `source` of a marker plus `"\ud800"` is refused at validation, and the marker
  is in neither the error's `str` nor `errors()`).

### Chunking (`chunking.py`, pure)

`chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[Span]` with
`Span(index, start, end, text)`:

- `len(text) <= max_chars`: one span `[0, len)`.
- Otherwise windows of at most `max_chars`. A window ends at the last whitespace in its
  second half when there is one, else exactly at `max_chars` (a long token is cut). The next
  window starts `overlap` characters before the previous end, moved forward to just after a
  whitespace when one exists within the overlap, and always strictly after the previous
  start (guaranteed progress).
- Spans whose text is blank after strip are dropped; indexes are renumbered 0..n-1.
- The text embedded for a span is `title + "\n\n" + span.text` when the title is not blank,
  else `span.text`. The stored `excerpt` is `span.text` only.

### Full-text (S4)

- `tsv` uses `simple`, so no stemming and no stop words: French and Arabic both tokenise.
- Query: inside the snapshot, the store obtains the query's lexemes with `SELECT
  unnest(tsvector_to_array(to_tsvector('simple', :q)))`, sorts them, and builds an OR query in
  Python: `" | ".join("'" + l.replace("\\", "\\\\").replace("'", "''") + "'" for l in
  lexemes)`, passed to `to_tsquery('simple', :tsq)`. A query with no lexeme yields no
  full-text candidate and does not raise. Rank `ts_rank_cd(tsv, tsq)`.
- Vector candidates: `embedding <=> CAST(:v AS vector)` ascending.
- Candidate queries and the fetch all filter `collection = :c AND model_id = :mid AND
  model_name = :mname AND dimensions = :d AND metadata @> CAST(:filters AS jsonb)` (filters
  `json.dumps(..., sort_keys=True)`, `{}` when none). Candidates take `limit = max(4 * k, 20)`
  rows.

### Fusion (`fusion.py`, pure)

`rrf(ranked_lists: Sequence[Sequence[Key]], k_const: int = 60) -> list[tuple[Key, float]]`,
`Key = tuple[str, int]` (document id, chunk index). Score = sum over lists of
`1 / (k_const + rank)`, rank starting at 1; a key repeated in one list counts once, at its
first rank. Sorted by `(-score, key)`. `search` fetches the first `k` keys.

### Store API (`adapters/sql.py`)

- `make_engine(url: str) -> Engine`: `create_engine(url, pool_pre_ping=True,
  connect_args={"connect_timeout": 3}, hide_parameters=True)` (B3). `default_engine()`
  returns `make_engine(get_settings().database_url)`, cached per URL (an `lru_cache` keyed on
  the URL string), so `kernel.testing.configured_database` repoints it. `kernel/db.py` is not
  changed.
- `SqlStore(engine: Engine | None = None)`; engine defaults to `default_engine()`; tests
  inject theirs.
- `replace(collection, document_ids, records, ref) -> tuple[int, int]` (replaced, inserted):
  one `engine.begin()`; `SELECT pg_advisory_xact_lock(hashtext('retrieval:' ||
  :collection))`; delete chunks of `(collection, document_id IN ids)`; if any remaining chunk
  of the collection has another reference raise `ModelConflict(existing)` (rollback); bulk
  insert.
- `delete(collection, document_ids) -> int`.
- `profile(collection) -> CollectionProfile`: a short read on its own connection, closed on
  return (used by `search` only to choose the query's level, A7).
- `snapshot(collection, *, after_candidates: Callable[[], None] | None = None)`: a context
  manager over `engine.connect().execution_options(isolation_level="REPEATABLE READ")`, which
  begins a transaction and issues `SET TRANSACTION READ ONLY` first. It yields a `Snapshot`
  with `profile() -> CollectionProfile`, `vector_candidates(vector, ref, filters, limit)`,
  `text_candidates(query, ref, filters, limit)`, and `fetch(keys, ref, filters) ->
  dict[Key, ChunkRecord]`. `after_candidates` is a test hook called by `Snapshot.fetch` before
  its query (default `None`); the service passes it through from `Retrieval(...,
  _after_candidates=None)`.
- `ref` is a `(model_id, model_name, dimensions)` tuple (the store does not import the
  contract). `CollectionProfile(levels: frozenset[str], refs: frozenset[tuple[str, str,
  int]], chunks: int)`. `Candidate(document_id, chunk_index, value: float)`.
- Errors: `ModelConflict(existing)`, `StoreFailure(operation, error_class)`,
  `TablesMissing(StoreFailure)`, all raised per R14. Non-finite vector values are refused
  before binding (`ValueError` carrying no value).

### Health

`service.health()` never opens a database connection (`/health` must stay `ok` without a
database, `app/tests/test_api.py`). It calls `inference.contract.list_tasks()`: `ok` with
`details={"embed_task": "retrieval.embed", "embed_task_registered": True}` when the task
exists; `degraded` with `embed_task_registered: False` when it does not; `down` with
`{"error": <exception class name>}` when `list_tasks` raises. Never `stub`.

### Seams for tests (S7)

- **Retrieval's own seam**, used by the module's tests: `service.Retrieval(store=None,
  embed=None, list_models=None, list_tasks=None, _after_candidates=None)`; `None` means
  `SqlStore()` on `adapters/sql.default_engine()` at call time, and the functions of
  `modules.inference.contract`. The injected `embed` has exactly the inference contract's
  signature (`EmbedRequest -> EmbedResult`) and `list_models` returns inference `ModelSpec`s,
  so fakes are typed against the inference contract. The contract functions use `Retrieval()`
  per call, so `configured_database` repoints them.
- **Inference's seam**, used by the wiring test in `app/tests` (the composition root, which
  the independence contract does not cover, per the precedent at
  `app/tests/test_api_stored_alerts.py:6-8`): `build_runtime(..., adapters={"fake":
  BowAdapter()})` and `use_runtime(rt)`, with a test registry whose `retrieval.embed` task
  points at a `fake` model. This proves the real path `retrieval -> inference.contract.embed
  -> gate -> adapter`, and the model reference read through `inference.contract.list_models`,
  with no network.
- **Fake embedders** (`modules/retrieval/tests/fakes.py`): `bow_vector(text, dims)` hashes each
  lower-cased `\w+` token (sha256) to a bucket and L2-normalises the counts; a text with no
  token sets bucket 0 to 1.0 (never a zero vector). `concept_vector(text, dims, concepts)`
  maps words to concept buckets first, so two different words can be neighbours (simulates a
  semantic match that full-text cannot see). `FakeEmbedder(model_id="fake.bow", dims=64,
  vector=bow_vector)` is a callable `EmbedRequest -> EmbedResult` that records every request
  (task, level, texts) and builds `CallUsage(provider="fake", model=self.model_id, ...)`.
  `fake_models(model_id="fake.bow", name="bow-v1")` returns the matching `[ModelSpec(...)]`
  for the `list_models` seam.

Rejected: changing `modules/inference/contract.py` to expose a seam (forbidden by S1); adding
an import-linter exemption for retrieval tests (weakens the boundary for a test
convenience); environment variables plus `reset_runtime` (needs an inference import anyway,
and is order-dependent because the default runtime is built once per process).

## Work units

Paths are relative to `platform/` unless they start with `README.md`.

### U1: register the local BGE-M3 model and the `retrieval.embed` task

- **Module:** `modules/inference` (registry data only)
- **Depends on:** none (Q1 answered yes, A1)
- **Files:** `modules/inference/registry.yaml`, `modules/inference/tests/test_registry.py`,
  `modules/inference/tests/test_runtime.py`.
- **Change:** append the `ollama.bge-m3` model at the end of `models:` and the
  `retrieval.embed` task at the end of `tasks:`, exactly as in Approach > Registry, editing no
  existing line. In `test_registry.py:16` the expected id list becomes `["lunaroute.chat",
  "lunaroute.embed", "ollama.bge-m3", "ollama.chat"]` (sorted by id) and `:17` gains
  `"retrieval.embed"`; add one assertion that `[m.id for m in reg.chain("retrieval.embed")]
  == ["ollama.bge-m3"]` and that the model has `dimensions == 1024`, `clearance ==
  "confidential"` and `name == "bge-m3"`. In `test_runtime.py:112` the counts become `tasks ==
  5 and models == 4`. No other line of these files changes.
- **Tests:** `modules/inference/tests/test_registry.py::test_shipped_registry_loads_and_every_model_is_to_confirm`
  (fails before the YAML change with the new expectations, passes after).
- **Done when:** `cd platform && pytest modules/inference -rs` is green.

### U2: retrieval contract

- **Module:** `modules/retrieval`
- **Depends on:** none
- **Files:** `modules/retrieval/contract.py`, `modules/retrieval/service.py` (stub signatures
  only), `modules/retrieval/tests/test_contract.py`.
- **Change:** write the contract exactly as in Approach > Contract: constants,
  `CitationValue`, retrieval's own `_PrivateModel` with the R15 redaction, `_SearchArgs`,
  `Document` with its validators (refusing NUL and any non-UTF-8-encodable string in every
  string field, key and string value, B1), `ModelRef`, `IndexReport`, `Hit`, the six
  exceptions (`StoreError` with `operation` and `error_class` attributes,
  `EmbeddingModelMismatch` with `expected` and `got`, `CollectionChanged` with
  `embedded_level` and `current_level`), and `index`, `search`, `delete_documents` delegating lazily to `service`
  (`service.index(documents)`, `service.search(query, collection, k, filters, level)`,
  `service.delete_documents(collection, document_ids)`). `search` validates through
  `_SearchArgs` before delegating. Leave `health()` returning `stub_health(...)` with
  `PLANNED = ['index', 'search', 'delete_documents']`; U5 replaces it. In `service.py`, only
  update the stub signatures to match and add a `delete_documents` stub that raises
  `NotImplementedError`. Keep the two existing stub tests passing.
- **Tests (in `test_contract.py`):** `test_document_without_source_is_refused`,
  `test_blank_source_is_refused` (`""`, `"  "`), `test_blank_text_is_refused`,
  `test_nul_is_refused_everywhere` (in id, source, title, text, a citation key, a citation
  value, a metadata key, a metadata value), `test_bad_collection_name_is_refused` (uppercase,
  leading digit, 64 chars refused; 63 accepted), `test_unknown_level_is_refused`,
  `test_unlabelled_document_is_confidential` (`Document(...).data_level() == "confidential"`),
  `test_citation_values_must_be_json_scalars` (a list or dict value refused; str, int, float,
  bool, None accepted), `test_citation_key_marker_never_in_validation_error` (A5: marker
  absent from `str`, `repr`, `errors()`, `json()`; each error's `loc` has at most one element
  and it is a top-level field name), `test_metadata_key_marker_never_in_validation_error`,
  `test_text_marker_never_in_validation_error`, `test_filter_key_marker_never_in_search_error`
  (`contract.search` with a filter `{marker: []}` raises before reaching the service; marker
  absent), `test_validation_error_has_no_context` (`__cause__` and `__context__` are `None`),
  `test_lone_surrogate_in_source_is_refused` (B1, as described in R15),
  `test_non_utf8_refused_everywhere` (a lone surrogate in each string field, a citation key and
  value, a metadata key and value, the query and a filter key),
  `test_sanitized_errors_keep_type_and_drop_everything_else` (B4, as described in R15),
  `test_search_argument_bounds` (`k` 0 and 51 refused, 1 and 50 pass validation; a query of
  2000 characters passes, 2001 refused; blank query refused), `test_hit_carries_level_citation_and_model`.
  Tests that must reach the service patch it; the stub raises `NotImplementedError` after
  validation.
- **Done when:** `cd platform && pytest modules/retrieval -rs && lint-imports` is green.

### U3: chunking and fusion (pure functions)

- **Module:** `modules/retrieval`
- **Depends on:** none
- **Files:** `modules/retrieval/chunking.py`, `modules/retrieval/fusion.py`,
  `modules/retrieval/tests/test_chunking.py`, `modules/retrieval/tests/test_fusion.py`.
- **Change:** implement `chunk_text` and `Span`, and `rrf`, exactly as in Approach > Chunking
  and > Fusion. No import from any other module; standard library only.
- **Tests:**
  - `test_chunking.py`: `test_text_of_exactly_max_chars_is_one_chunk`,
    `test_one_char_over_max_gives_two_chunks`, `test_every_chunk_at_most_max_chars`,
    `test_chunks_cover_the_whole_text` (union of spans is `[0, len)`),
    `test_chunk_text_is_a_verbatim_slice` (`span.text == text[span.start:span.end]`),
    `test_overlap_never_exceeds_setting`, `test_long_token_is_cut_at_max`,
    `test_progress_is_guaranteed` (overlap `>= max_chars - 1` still terminates),
    `test_blank_spans_dropped_and_renumbered`, `test_arabic_text_splits_on_whitespace`,
    `test_same_input_same_spans`.
  - `test_fusion.py`: `test_single_list_keeps_order`,
    `test_key_in_both_lists_beats_key_in_one`, `test_exact_score_value` (rank 1 in two lists
    with `k_const=60` gives `2/61`), `test_duplicate_in_one_list_counts_once`,
    `test_ties_broken_by_key`, `test_empty_lists_give_empty_result`,
    `test_result_independent_of_list_order` (swapping the two lists gives the same output).
- **Done when:** `cd platform && pytest modules/retrieval -rs` is green.

### U4: chunk table and SQL store

- **Module:** `modules/retrieval` (plus the migration inventory in `kernel/tests`)
- **Depends on:** none (imports only `kernel`; must not import `modules.retrieval.contract`)
- **Files:** `modules/retrieval/migrations/retrieval_0002_chunks.py`,
  `modules/retrieval/adapters/__init__.py`, `modules/retrieval/adapters/sql.py`,
  `modules/retrieval/tests/test_store_sql.py`, `kernel/tests/test_migrations_all.py`.
- **Change:**
  - Migration as in Approach > Data model; `revision = "retrieval_0002"`, `down_revision =
    "retrieval_0001"`, `depends_on = None`; type qualified as `public.vector`; downgrade drops
    the table. Frozen copy of the vector type inside the migration file.
  - `adapters/sql.py`: `metadata = MetaData(schema="retrieval")`, the `chunks` `Table`
    (matching the migration), the `Vector` `UserDefinedType`, frozen dataclasses
    `ChunkRecord` (all table columns except `tsv`), `CollectionProfile`, `Candidate`, and
    `make_engine`, `default_engine`, and `SqlStore` with `replace`, `delete`, `profile`,
    `snapshot` and the `Snapshot` methods, exactly as in Approach > Store API, Full-text, R13
    and R14. Every public method wraps its database work in the R14 pattern, catching
    `Exception` (B1), through one helper (for example a context manager that records the
    failure and a `raise` after the `with` block); `ModelConflict` is re-raised as is.
  - `kernel/tests/test_migrations_all.py`: add `"retrieval": {"alembic_version", "chunks"}` to
    `EXPECTED_RELATIONS`. No other change.
- **Tests (`test_store_sql.py`, `integration` marker, `skipif(not db_available())`, a
  `temporary_database()` + `guarded_engine` + `migrations.upgrade(engine=eng)` fixture as in
  `modules/proc_contracts/tests/test_stored_alerts_sql.py:1-30`):**
  `test_table_matches_migration` (column names, types and nullability of the `Table` equal the
  migrated table), `test_vector_round_trip` (`vector_dims` equals dims; distance of a vector to
  itself is 0), `test_dimension_check_rejects_mismatch`, `test_level_check_rejects_personal`,
  `test_blank_source_rejected_by_check`, `test_replace_deletes_previous_chunks`,
  `test_model_conflict_rolls_back` (rows before == rows after; a reference differing only by
  `model_name` conflicts), `test_replace_of_every_document_allows_new_model`,
  `test_vector_candidates_order_and_tie_break`, `test_text_candidates_rank_and_tie_break`,
  `test_text_query_special_characters_do_not_raise` (each of `'`, `\`, `:`, `&`, `|`, `!`,
  `(`, `)`, `*`, a digits-only query, an empty-after-parsing query like `"?!"`),
  `test_arabic_full_text_match`, `test_filters_exact_match`,
  `test_candidates_and_fetch_ignore_other_reference_rows` (same `model_id`, other
  `model_name`), `test_fetch_reapplies_filters`, `test_collections_are_isolated`,
  `test_snapshot_is_read_only_repeatable_read` (`SHOW transaction_isolation` and
  `SHOW transaction_read_only` inside the snapshot; a write attempted inside it fails),
  `test_snapshot_ignores_commit_between_candidates_and_fetch` (the `after_candidates` hook
  replaces a candidate document on another connection and commits; `fetch` returns the
  pre-commit rows), `test_missing_table_raises_tables_missing` (a temporary database not
  upgraded), `test_sql_error_carries_no_parameter` (R14: a record whose excerpt holds a NUL and
  a marker), `test_unicode_encode_error_carries_no_marker_or_cause` (B1, as described in R14),
  `test_sql_parameters_never_logged` (B3, as described in R14, with its control engine),
  `test_default_engine_hides_parameters` (`default_engine().hide_parameters is True`, and it
  follows the URL set by `configured_database`).
- **Done when:** with `DATABASE_URL` set: `cd platform && pytest modules/retrieval
  kernel/tests/test_migrations_all.py -rs` is green with no skip.

### U5: retrieval service and health

- **Module:** `modules/retrieval`
- **Depends on:** U1 (its health test needs `retrieval.embed` registered, B5), U2 (contract),
  U3 (chunking, fusion), U4 (store)
- **Files:** `modules/retrieval/service.py`, `modules/retrieval/contract.py` (only `health()`
  and the removal of `PLANNED`), `modules/retrieval/tests/test_contract.py` (only the removal
  of the two stub tests), `modules/retrieval/tests/fakes.py`,
  `modules/retrieval/tests/test_service.py`.
- **Change:** implement `service.Retrieval` and module-level `index`, `search`,
  `delete_documents`, `health` as in Approach (Shape, Model reference, Rules R1-R15, Health,
  Seams). Embed batches: chunks grouped by level in `DATA_LEVELS` order, documents in input
  order, chunks in index order, at most 32 texts per `EmbedRequest`, `task=EMBED_TASK`. The
  model reference is resolved with the injected `list_models` after the embed calls. `search`
  follows the A7 order of Approach > Shape: `store.profile`, the embed call outside any
  transaction, then `store.snapshot(collection, after_candidates=self._after_candidates)` for
  the second profile read, the reference check, the level check (B2), the candidates and the
  fetch.
  Map `ModelConflict` to `EmbeddingModelMismatch`, `TablesMissing` to `StoreNotMigrated` and
  `StoreFailure` to `StoreError`, each raised outside the `except` block (no chained context);
  let inference errors (`PolicyBlocked`, `NoModelAvailable`, `UnknownTask`) propagate
  unchanged. `contract.health()` delegates to `service.health()`. `fakes.py` as in Approach >
  Seams.
- **Tests (`test_service.py`, no database: a small in-test stub store whose `snapshot` and
  `replace` work over a dict where needed):** `test_refusal_happens_before_any_embed_call`
  (one valid and one `personal` document: `DocumentRefused`, zero embed calls, store
  untouched), `test_personal_document_refused`, `test_duplicate_ids_refused`,
  `test_mixed_collections_refused`, `test_empty_list_refused`,
  `test_unlabelled_document_embedded_as_confidential`, `test_one_request_never_mixes_levels`,
  `test_batch_of_32_is_one_call_and_33_is_two`, `test_every_request_uses_task_retrieval_embed`,
  `test_two_models_in_one_index_call_refused`, `test_unknown_model_id_is_refused`,
  `test_same_id_with_changed_name_is_refused` (A4: stored reference `("fake.bow", "bow-v1",
  64)`; `list_models` now names it `"bow-v2"`; both `search` and `index` of another document
  raise `EmbeddingModelMismatch` and nothing is written), `test_invalid_vectors_refused`
  (wrong count, NaN, infinity, zero norm), `test_query_level_is_collection_highest`,
  `test_caller_level_only_raises`, `test_empty_collection_makes_no_model_call`,
  `test_search_refused_on_model_id_mismatch`, `test_search_refused_on_dimension_mismatch`,
  `test_search_refused_when_collection_holds_two_models`,
  `test_search_reads_inside_one_snapshot` (the stub store records that profile, candidates and
  fetch were called on one snapshot object), `test_no_transaction_open_during_query_embedding`
  (R12, A7), `test_stale_level_refused` (B2: the first profile is public, the snapshot profile
  holds a confidential chunk under the same reference; `CollectionChanged`, no candidate
  query), `test_policy_blocked_propagates_and_nothing_stored`,
  `test_store_failure_becomes_store_error_without_context` (the stub raises
  `StoreFailure("replace", "DataError")`; the contract error carries exactly those two
  strings, `__cause__` and `__context__` are `None`), `test_errors_never_carry_text` (a marker
  in text, title, source, citation, query and a filter value; every error raised across the
  refusal paths, and `caplog` at DEBUG, contain no marker),
  `test_retrieval_never_calls_generation` (AST scan of every `.py` under `modules/retrieval`
  except `tests/`: no name or attribute `generate`, `stream`, `decide` imported from or
  accessed on the inference contract), `test_health_ok_when_task_registered`,
  `test_health_degraded_when_task_missing`, `test_health_down_when_registry_fails`,
  `test_health_opens_no_database_connection` (stub store, and `default_engine` and `get_engine` patched to raise).
- **Done when:** `cd platform && pytest modules/retrieval app/tests/test_api.py -rs &&
  lint-imports` is green.

### U6: hybrid search end to end on PostgreSQL

- **Module:** `modules/retrieval` (tests only)
- **Depends on:** U5
- **Files:** `modules/retrieval/tests/test_hybrid_sql.py`.
- **Change:** integration tests over a real migrated temporary database with
  `Retrieval(store=SqlStore(engine), embed=FakeEmbedder(...), list_models=...)`. The corpus is
  synthetic, written in the test (about six short invented documents, French and Arabic, each
  short enough to be one chunk, with a `source` such as `"synthetic://doc-<n>"` and a citation
  `{"article": ..., "version": ..., "page": ...}`); no text from `data/`.
- **Tests:** `test_question_returns_right_passage_with_source` (the issue's done-when, A6: for
  each of several questions the top hit is the expected document, `hit.excerpt` is exactly the
  expected passage text, and `source` and `citation` equal the document's),
  `test_vector_only_match` (a `concept_vector` synonym absent from every text:
  `text_candidates` is empty and the right document is still first), `test_text_only_match`
  (an embedder returning one constant vector: full-text decides),
  `test_arabic_question_finds_arabic_passage`, `test_reindex_replaces_chunks` (a 3-chunk
  document re-indexed as 1 chunk: one row left, `replaced_chunks == 3`, old excerpt never
  returned), `test_reindex_twice_is_idempotent`, `test_failed_reindex_keeps_previous_chunks`
  (the embedder raises on the second call), `test_chunk_never_spans_documents`,
  `test_citation_copied_verbatim_into_every_chunk_and_hit` (str with Arabic, int, float,
  bool, None), `test_second_model_refused_and_collection_unchanged`,
  `test_reindexing_every_document_switches_model`, `test_delete_documents_then_new_model`,
  `test_reindex_committed_between_candidates_and_fetch_changes_nothing` (A2, as described in
  R13), `test_reindex_committed_between_embedding_and_snapshot_is_refused` (A7, as described
  in R13), `test_confidential_reindex_between_profile_and_snapshot_is_refused` (B2, as
  described in R13), `test_marker_never_reaches_error_or_logs` (A3, as described in R14),
  `test_search_is_deterministic` (three runs identical; two identical texts under different
  ids ordered by id), `test_filters_exact_match`, `test_hit_level_is_document_level`,
  `test_same_id_in_two_collections_is_two_documents`,
  `test_contract_functions_use_configured_database` (through `kernel.testing.configured_database`
  and `contract.index`/`contract.search` with the embedder and `list_models` patched on
  `service`).
- **Done when:** with `DATABASE_URL` set: `cd platform && pytest modules/retrieval -rs` is
  green with no skip.

### U7: wiring through inference, and documentation

- **Module:** `app/tests`, `modules/retrieval` (README), root `README.md`
- **Depends on:** U1 (registry), U5 (service)
- **Files:** `app/tests/test_retrieval_through_inference.py`,
  `modules/retrieval/README.md`, `README.md`.
- **Change:**
  - The test file builds a runtime with
    `build_runtime(Settings(_env_file=None, inference=InferenceSettings(_env_file=None,
    meter="memory", cache_enabled=False, registry_file=<tmp registry>, allow_fake=True)),
    adapters={"fake": BowAdapter(), ...})` and installs it with `use_runtime` (pattern of
    `modules/inference/tests/test_contract.py:35-44`), writing the registry with
    `modules.inference.tests.helpers.write_registry`/`fake_model`. `BowAdapter` implements the
    inference adapter protocol (`embed(call, budget) -> EmbedReply` using
    `modules.retrieval.tests.fakes.bow_vector`, records `call.require_local`; `chat`,
    `chat_stream` raise; `close` no-op). The database comes from `temporary_database()` +
    `configured_database(url)` + `migrations.upgrade(...)`. Only `modules.retrieval.contract`
    is called for indexing and search.
  - `modules/retrieval/README.md`, in French: purpose, the rules (levels, citations, model
    reference, one reference per collection, re-index, snapshot, determinism, nothing of the
    content in errors), the table, the contract, and the deployment step: install Ollama,
    `ollama pull bge-m3`, `OLLAMA_BASE_URL` with the OpenAI-compatible `/v1` prefix (e.g.
    `http://localhost:11434/v1`), and `INFERENCE_LOCAL_HOSTS=<host>` when Ollama runs under a
    Compose service name; without a local destination every confidential embed is refused by
    the inference gate. Changing the embedding model (id or name) requires re-indexing or
    `delete_documents` per collection.
  - `README.md:219`: move `retrieval` out of the stub row (and say "construit" in the same
    style as the built modules). No other line.
- **Tests (`integration` marker, `skipif(not db_available())`):**
  `test_question_returns_right_passage_through_inference` (done-when through the real
  inference path: top hit, exact `excerpt`, `source`, `citation`),
  `test_confidential_query_requires_local_destination` (a collection holding one unlabelled
  document: the query's `EmbedCall.require_local` is `True`; a public-only collection:
  `False`), `test_confidential_document_never_reaches_an_external_model` (registry whose
  `retrieval.embed` chain is a single external model cleared `internal`, with a recording
  adapter: indexing an unlabelled document raises `PolicyBlocked`, the adapter was never
  called, and the collection is empty), `test_model_reference_read_through_inference`
  (`IndexReport.model` and every hit's `model` equal `(registry id, registry name, declared
  dimensions)` of the fake model; re-registering the same id with another `name` in a second
  runtime makes `search` raise `EmbeddingModelMismatch`).
- **Done when:** with `DATABASE_URL` set: `cd platform && pytest app/tests modules/retrieval
  modules/inference -rs && lint-imports` is green with no skip.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4 | No dependency between them; disjoint files (U1 inference files; U2 `contract.py`, `service.py`, `test_contract.py`; U3 `chunking.py`, `fusion.py` and their tests; U4 migration, `adapters/`, `test_store_sql.py`, `kernel/tests/test_migrations_all.py`) |
| 2 | U5 | Needs U1's registered task (health test), U2's contract, U3's functions and U4's store; edits `service.py`, `contract.py` and `test_contract.py` after U2 |
| 3 | U6, U7 | U6 needs U5; U7 needs U1 and U5; disjoint files |

## Test strategy

- The spec is the ruling S1-S9, the round-1 rulings A1-A6 and rules R1-R15. Every rule names
  its test above; each test asserts behaviour (what was refused, what was stored, what the
  model was asked, what an error or a log contains) rather than implementation shape. The
  fakes are built from the inference contract's own models (`EmbedResult`, `CallUsage`,
  `ModelSpec`), so a change of those breaks them loudly.
- Commands, from `platform/`: `lint-imports`; `pytest -rs` with `DATABASE_URL` pointing at the
  dev PostgreSQL built from `docker/postgres` (it ships `postgresql-16-pgvector`,
  `docker/postgres/Dockerfile:5-8`); CI runs the same with `AFI_TESTS_FORBID_SKIPS=1`, so no
  SQL test may skip there. Redis is not needed (the wiring test disables the cache).
- The concurrency guarantee (R13) is tested deterministically through the
  `after_candidates` hook, not by timing.
- No test needs AFI's data files; the corpus is synthetic and written in the tests.
- Not covered deterministically: retrieval quality with the real BGE-M3 (#18), and the
  OpenAI-compatible `/embeddings` call against a real Ollama (the adapter's stated assumption
  from #5). A manual check is in Verification.

## Edge cases

- Empty index list; a single document; a document of exactly 1200 characters, and 1201.
- A text with no whitespace; a text that is only punctuation (embedded, stored, full-text
  gives no lexeme); Arabic text; mixed French and Arabic; a NUL or a lone surrogate anywhere
  (refused at validation).
- A query with tsquery operators or quotes; a query of only punctuation; a query of exactly
  2000 and 2001 characters; `k` = 0, 1, 50, 51.
- An empty collection (no model call); a collection with one public and one confidential
  document (query embedded as confidential).
- The same document indexed twice with the same and with shorter content; the same id in two
  collections; duplicate ids in one call.
- The embedding model changing in the registry, by id, by name only, or by dimension: search
  and index refuse until every document is re-indexed or deleted.
- A re-index committing while a search is between candidate selection and fetch (R13).
- A model returning the wrong number of vectors, a NaN, or a zero vector.
- Two concurrent `index` calls on one collection (serialised by the advisory lock).
- A database error during any store operation (R14); the table missing (`StoreNotMigrated`).
- A `personal` document; an unlabelled document while Ollama is not a local destination
  (`PolicyBlocked`, nothing stored).

## Project rules

- **Numbers from code.** Scores are computed by PostgreSQL and `fusion.rrf`; no model produces
  a number used for a decision. Not otherwise touched.
- **Humans decide.** Not touched: retrieval decides nothing and triggers no action.
- **Data protection.** Every embedding goes through `modules.inference.contract.embed` by the
  task name `retrieval.embed`. Unlabelled documents and queries on collections holding them are
  embedded as `confidential`, which the inference gate admits only on a local destination;
  the task has no external fallback. `personal` documents are refused. No error, validation
  error or log line carries content (R11, R14, R15). Confidential embeds are not cached
  (inference rule).
- **Documents are data.** Retrieval never calls a generating operation (R10); excerpts are
  returned as data in `Hit.excerpt`, and `Hit.level` lets a later caller pass the right level
  when it sends an excerpt to a model.
- **Citations.** Source and citation metadata are mandatory on the way in and verbatim on the
  way out (R6). Labelling a rule legal/contractual/internal/recommendation stays with
  `proc_legal` (#48), which can carry it in `citation`.
- **Module boundaries.** Retrieval imports only `kernel.*` and `modules.inference.contract`;
  the wiring test lives in `app/tests`. `lint-imports` is a gate of every unit.
- **No API key in the repo.** None added; Ollama needs no key.
- **Languages.** No user-facing text. The module README is in French.

## Interaction surface

- **Contract consumers:** none today (exploration found no import of `modules.retrieval`
  outside the module). Future: `proc_legal` (#48, one article per document, citation keys from
  `modules/proc_legal/contract.py`: `text_id`, `article`, `version`, `kind`) and Dalila's FAQ.
- **Health:** `app/api.py:18,36-54` calls `retrieval.contract.health()` on every `/health`;
  `app/tests/test_api.py` expects `ok` without a database. The new `health()` reads only the
  registry (`list_tasks`), which `/health` already loads for inference.
- **Inference:** two new registry entries; `proc.embed` and every existing task untouched.
  `test_registry.py` and `test_runtime.py` assertions change (A1). Retrieval reads
  `list_models()` (contract) for the model name. Concurrent #98 edits the pipeline, not the
  registry; a text conflict on `registry.yaml` is unlikely since the change is two appended
  entries.
- **Schema:** new table `retrieval.chunks` (migration `retrieval_0002`), inventory updated in
  `kernel/tests/test_migrations_all.py`. Uses the `vector` extension from `kernel_0001`; the
  kernel downgrade drops the extension without `CASCADE`, after the module downgrade has
  dropped the table (reverse owner order), so the round trip holds.
- **Engine:** retrieval uses its own engine (`adapters/sql.default_engine()`, built from the
  configured database URL with `hide_parameters=True`, B3); `kernel/db.py` and its shared
  engine are not modified. One more connection pool per process, small.
- **Import-linter:** `pyproject.toml:58-83` unchanged; retrieval's new imports are all through
  `modules.inference.contract` or `kernel`.
- **Roles, events, jobs, screens:** none. No HTTP route is added (a search route belongs with
  its first consumer, which will also decide who may search which collection).
- **Dependencies:** none added (`pgvector` Python package not needed).

## Risks and open questions

- No BLOCKING question remains. Q1 was answered yes (A1).
- Q2, priority of query embedding: **closed** by ruling A7. Query embedding uses the one ruled
  task, `retrieval.embed`; since no transaction is open during the call (R12), its budget holds
  no database resource. A `retrieval.embed_query` task with `priority: live` on the same model
  remains a possible later change, and R4 would refuse any model divergence.
- Non-blocking Q3, level of an unlabelled query. As ruled (S2), the query is embedded at the
  collection's highest level, so a query on a public-only collection is embedded as `public`
  even if the user's question is sensitive. Harmless while `retrieval.embed` is local-only;
  if an external fallback is ever added, callers must pass `level`. The plan adds the `level`
  parameter for that purpose (it can only raise the level).
- Risk: `vector_dims(embedding) = dimensions` as a `CHECK` requires `vector_dims` to be
  immutable (it is declared so by pgvector). If the migration refuses it, drop that `CHECK`;
  R4 still holds through the application checks and `test_vector_round_trip`.
- Risk: Arabic tokenisation by the `simple` configuration depends on the database's locale
  (the `docker/postgres` image initialises in UTF-8). `test_arabic_full_text_match` proves it
  in CI.
- Risk: the Ollama OpenAI-compatible `/embeddings` path is an untested assumption from #5;
  first real use is the manual check below and #18.
- Open blocker issues: none. #3 and #5 are closed. #98 (open) changes inference internals this
  plan does not touch; #48 and #18 are downstream.

## Verification

1. Gates from `platform/`: `lint-imports`; `pytest -rs` with `DATABASE_URL` set (no skip
   except `afi_data`).
2. Real path, manual: start the stack (`docker compose up -d postgres`, migrate), run Ollama
   locally with `ollama pull bge-m3`, set `OLLAMA_BASE_URL=http://localhost:11434/v1`, then in
   a Python shell from `platform/` index two invented documents with `source` and citation and
   search a paraphrase of one: the hit names that document's source and citation, its excerpt
   is the passage, and its `model` is `("ollama.bge-m3", "bge-m3", 1024)`. Stop Ollama and
   repeat the search: `NoModelAvailable`, no external call.
3. Regression signals after merge: `/health` showing retrieval `degraded` (task missing from
   the registry), `StoreNotMigrated` (migration not run), or `EmbeddingModelMismatch` after a
   registry edit (re-index needed).

## Out of scope

- The legal corpus and its indexing (#48); Dalila's FAQ corpus.
- Reranking (S9) and retrieval-quality evaluation with the real model (#18).
- An ANN index (HNSW) per model; an HTTP search route and its authorisation.
- An Ollama service in `docker-compose.yml` (documented as a deployment step, per S7).
- Any change to the inference pipeline (#98) or to the shared kernel engine.

## Design review

Round 1 of 2 on Codex (`gpt-6.1-sol`, effort `max`, read-only, tree unchanged), then the
decision-maker's "Ruling after audit round 1" on #10.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - *Search can return chunks it never ranked* (red team blocker, audit major). The profile,
    candidate and fetch reads had no shared snapshot and `fetch(collection, keys)` re-checked
    nothing, so a concurrent re-index could substitute passages of another model or failing
    the filters. Now: one read-only `REPEATABLE READ` snapshot (`SqlStore.snapshot`), and the
    fetch re-applies collection, full model reference and filters (R13, A2). Tests:
    `test_store_sql.py::test_snapshot_ignores_commit_between_candidates_and_fetch`,
    `test_hybrid_sql.py::test_reindex_committed_between_candidates_and_fetch_changes_nothing`,
    `test_store_sql.py::test_fetch_reapplies_filters`.
  - *Amendment A7 by the decision-maker after round 1.* The snapshot must not stay open across
    the query's embed call. Search now reads the profile briefly to choose the level, embeds
    outside any transaction, then opens the snapshot, re-reads the profile and refuses unless
    its reference equals the query's (R12, R13). New tests:
    `test_hybrid_sql.py::test_reindex_committed_between_embedding_and_snapshot_is_refused` and
    `test_service.py::test_no_transaction_open_during_query_embedding`. Q2 closed.
  - *SQL failures expose excerpts* (both). Only two error kinds were mapped and the shared
    engine does not hide parameters. Now every SQLAlchemy error in the store becomes
    `StoreFailure(operation, error_class)` raised outside the `except` block, mapped to the
    contract's new `StoreError`; nothing is logged; NUL is refused at validation (R14, A3).
    I catch `SQLAlchemyError` rather than only `DBAPIError`, because `StatementError` (a
    failing bind processor) also prints parameters. Tests: `test_sql_error_carries_no_parameter`,
    `test_marker_never_reaches_error_or_logs`, `test_nul_is_refused_everywhere`.
  - *A registry id is a mutable alias* (red team). Confirmed: `ModelSpec` has `name`
    (`contract.py:255-261`). The stored and compared reference is now `(model_id,
    model_name, dimensions)`, the name read through `list_models()` (A4); new column
    `model_name`; `Hit.model` and `IndexReport.model` are `ModelRef`. Tests:
    `test_same_id_with_changed_name_is_refused`, `test_unknown_model_id_is_refused`,
    `test_model_reference_read_through_inference`.
  - *Validation redaction keeps dictionary keys* (red team). The inference pattern keeps
    `loc` and `msg`. Retrieval's `_PrivateModel` now keeps only the top-level field and the
    error type, and `search` arguments go through it too (R15, A5). Tests:
    `test_citation_key_marker_never_in_validation_error` and its metadata, filter and text
    siblings.
  - *Done-when test does not verify the passage* (audit). Both done-when tests now assert
    `hit.excerpt` equals the expected passage (A6); the corpus documents are one chunk each so
    the expected passage is exact.
  - BLOCKING Q1 answered yes by the decision-maker (A1); U1 no longer waits.
- **Raised and rejected:** none. Every finding was confirmed against the code or by the
  reviewers' probes and is absorbed above.
- **Could not be checked:** PostgreSQL behaviour (the reviewers' connection probe failed; no
  implementation exists yet). The snapshot guarantee, the `vector_dims` `CHECK`, Arabic
  tokenisation and the error sanitising are each pinned by a named SQL test that runs in CI
  with `AFI_TESTS_FORBID_SKIPS=1`.

### Round 2 (final)

Codex round 2 (`gpt-6.1-sol`, effort `max`, read-only), then the decision-maker's amendment A7
(before round 2) and "Ruling after audit round 2" (B1-B5). No round 3.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - *Malformed Unicode escapes redaction* (red team blocker). A lone surrogate passed
    validation and psycopg's encoder raised a bare `UnicodeEncodeError` carrying the text,
    outside the `SQLAlchemyError` catch. Now validation refuses any non-UTF-8-encodable string
    (fields, keys, values, query, filter keys), and the store wraps every `Exception` of a
    database operation (B1, R14, R15). Tests: `test_lone_surrogate_in_source_is_refused`,
    `test_non_utf8_refused_everywhere`, `test_unicode_encode_error_carries_no_marker_or_cause`.
  - *Query classification can become stale* (red team). Between the short profile read and
    the snapshot, a confidential re-index under the same reference passed the reference check.
    Now the snapshot also refuses with `CollectionChanged` when the collection's highest level
    is above the level the query was embedded at (B2, R13, Shape). Tests:
    `test_confidential_reindex_between_profile_and_snapshot_is_refused`,
    `test_stale_level_refused`.
  - *Exception wrapping does not prevent SQL parameter logging* (audit). The shared engine
    logs parameters when the `sqlalchemy.engine` logger is at INFO, and the planned root-logger
    capture could not see it. Now the store has its own `hide_parameters=True` engine
    (`make_engine`, `default_engine`), `kernel/db.py` untouched (B3, R14). Tests:
    `test_sql_parameters_never_logged` (with a control engine proving the capture),
    `test_default_engine_hides_parameters`.
  - *Pydantic error reconstruction fails* (audit). Rebuilding built-in types without their
    context raises `TypeError`. Now every line is a `PydanticCustomError` with the original
    type string and a fixed message, top-level `loc`, input hidden (B4). Test:
    `test_sanitized_errors_keep_type_and_drop_everything_else` (`value_error`,
    `greater_than_equal`, nested dict key).
  - *Missing U5 dependency on U1* (audit). Added (B5); waves unchanged, since U1 was already in
    wave 1.
  - *A7, from the decision-maker before round 2*: no transaction is held across the query
    embedding (recorded in round 1's list above).
- **Raised and rejected:** none.
- **File lists:** unchanged; no new file. `CollectionChanged` lives in U2's `contract.py`;
  `make_engine`/`default_engine` in U4's `adapters/sql.py`.
- **Could not be checked:** PostgreSQL behaviour (the reviewers' database probe failed again);
  covered by the named SQL tests above, which CI runs without skips.
