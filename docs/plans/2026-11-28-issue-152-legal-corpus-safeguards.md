# Legal corpus safeguards: audited imports, future versions refused, 503 on store failure, unstorable text refused

- **Issue:** #152
- **Status:** Audited (two rounds), revised after round 2
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_legal`, `platform/app/cli.py` (the `import-legal` command only)
- **Plan item:** follow-up to R1-07 (`docs/PLAN.md:154`) · phase 1 · wave 2
- **Base:** `origin/main` at `e12d510` (PR #131 corpus, #134 rule confirmation, #149 legal assistant with `level`)
- **Date:** 2026-11-28

## Context

The legal corpus (`proc_legal`, PR #131) stores versioned legal texts article by article and answers exact lookups
and cited searches. Four gaps were left after it merged. Imports leave no audit trail. A version with a future
effective date is accepted and becomes the "latest", so a lookup can return a rule that is not yet in force. A
database failure during lookup or listing escapes as a raw driver exception: the route answers 500 and the
exception text can carry the connection string. Text that the database cannot store, or numbers that are not finite,
are only partly refused at load, under inconsistent reasons.

This change closes the four gaps inside `proc_legal` and its one CLI command. It reuses the module's error family
(`LegalError`, `SourceRefused`, `SearchUnavailable`), the audit contract's dedupe key and the commit-then-audit
pattern already used by `proc_rules` and `proc_contracts`. No route, table, migration or dependency is added.

The repository is public: tests use the fictitious fixtures already in `modules/proc_legal/tests/fixtures/`, and
fake connection strings such as `postgresql://afi:fake-secret@db.example:5432/afi`.

## Current state

Paths are relative to `platform/`. All evidence read in the worktree at `e12d510`.

Errors and models:

- `modules/proc_legal/contract.py:42`: `LegalError(Exception)` is the module's error base. Its subclasses are
  `SourceRefused(reason, line, key)` (`:46`), `VersionConflict(reason)` (`:59`) and
  `SearchUnavailable(error_class)` (`:65`), whose message is `"Recherche indisponible : {error_class}"`.
- `contract.py:71-80`: `_check_string` refuses NUL and strings that do not encode as UTF-8 (lone surrogates), with
  `SourceRefused("unsupported_character")` and no echo. It runs as a pydantic `before` validator on every
  `SourceArticle` field (`:82-95`) and on `LegalSource.text_id/title/version/source_url` (`:113-117`).
- `contract.py:22-23`: `TEXT_ID_PATTERN` and `VERSION_PATTERN` allow at most 64 characters each.
- `contract.py:215-223`: `ImportReport(text_id, version, language, status: "imported"|"unchanged", articles,
  preamble_chars, indexed, index_error)`.
- `contract.py:244-247`: `import_source(source, preamble_chars=0) -> ImportReport` takes no actor.
- `contract.py:106`: `LegalSource.effective_date: date`.

Load:

- `modules/proc_legal/sources.py:36-38`: `Path(path).read_bytes().decode("utf-8-sig")`. Both `OSError` and
  `UnicodeDecodeError` become `SourceRefused("unreadable")`, so a non-UTF-8 file and a missing file share one reason.
- `sources.py:40-45`: `yaml.safe_load`. A raw NUL byte gives `yaml.reader.ReaderError`, which becomes
  `unsupported_character`. YAML escapes such as `"\0"`, `"\u0000"` and `"\ud800"` parse into NUL or lone
  surrogates, which are caught later by the pydantic validators.
- `sources.py:60-75`: an article key is passed through `str(raw)` and `normalize_article_key`. A key containing NUL
  is refused as `bad_key` (`_safe_key`, `:24-30`), not as `unsupported_character`.
- `sources.py:52-57`: the `body:` form is split by `split_articles`. The preamble is only counted, never validated, so
  a NUL in the preamble is accepted silently.
- No non-finite check exists. YAML `.nan`, `.inf`, `-.inf` and `1.0e+999` parse to Python floats. They are refused
  only indirectly, as `bad_key` (key `"nan"`) or `invalid_source` (a typed field), depending on where they sit.
- `sources.py:84-88`: `content_hash` calls `json.dumps` without `allow_nan=False`.

Write:

- `modules/proc_legal/service.py:111-128`: `import_source` computes the hash, then calls
  `st.write(text_id, _resolver(...))` (`:117`), reads `st.state`, syncs the index (an index failure is swallowed
  into `index_error=type(e).__name__`) and returns the report. No clock and no audit call.
- `modules/proc_legal/adapters/sql.py:149-160`: `write` runs the resolver and the insert inside
  `with self.engine.begin()`. The commit happens when `write` returns, before the service sees `"imported"`. A
  same-hash re-import returns `"unchanged"` and writes nothing.
- `service.py:78`, `:178`: "latest" is the maximum `effective_date`, so a future version becomes the default answer.

Read paths and errors:

- `sql.py:128-138`: `_guard` turns only a `DBAPIError` whose `orig` is `UndefinedTable` into
  `RuntimeError(NOT_MIGRATED)` (`:76`). Every other driver error is re-raised raw. `sqlalchemy.exc.OperationalError`
  text includes the statement and the driver message, which can name the host and the DSN.
- `sql.py:203-205`: `index_lock` evaluates `self.engine` outside `_guard` (`_guard(self.engine.connect)`), so an
  engine construction error (for example `ArgumentError` on a malformed URL, whose message quotes the URL) escapes
  unwrapped.
- `service.py:162`, `:187`, `:216`: `list_texts`, `get_article` and the store-reading half of `search` catch nothing.
- `service.py:275-303`: `health` catches `Exception` and reports `type(e).__name__` only.
- `modules/proc_legal/adapters/http.py:13-31`: `GET /legal/texts` and `GET /legal/texts/{text_id}/articles/{article}`
  have no store-error handling, so a store failure answers 500. `http.py:39-42`: `/legal/search` maps
  `SearchUnavailable` to `HTTPException(503, "Recherche juridique indisponible.")`.

CLI:

- `app/cli.py:132-151` (`_import_legal`): `SourceRefused` and `VersionConflict` print `"{path} : Refusé : {reason}"`.
  Any other exception prints `"{path} : Échec : {type(e).__name__}"`. Exit code is 2 if any file failed.
- `app/cli.py:303-306`: `import-legal paths... [--fictitious]`. There is no actor flag.

Prior art reused:

- `modules/audit/contract.py:58-71`: `AuditEvent` requires `dedupe_key` (1 to 200 characters), an aware `at`,
  `actor`, `actor_kind` (`user|agent|api_client|system`), `module`, `action` and `target`.
  `contract.py:190`: `record(event) -> AuditEvent`. A duplicate dedupe key writes nothing and returns the stored
  entry (`modules/audit/adapters/memory.py:26`, SQL `on_conflict_do_nothing`). `AuditWriteFailed(RuntimeError)`
  (`:87`) carries action, target, key and error class only. `AuditRejected(ValueError)` (`:83`) refuses BF18 verbs
  without validation and forbidden detail keys. `record` opens its own transaction, so it cannot join the corpus
  write.
- `modules/proc_contracts/audit_trail.py:122-132` and `modules/proc_rules/confirm.py:104-183`: commit first, audit
  after, `AuditWriteFailed` propagates with the row kept, and a deterministic key lets a later pass write only the
  missing entry. `app/cli.py:207-214` prints `Échec : AuditWriteFailed` with a repair hint.
- `modules/proc_legal_assistant/service.py:17,24-25`: `TIMEZONE = "Africa/Tunis"`,
  `datetime.now(ZoneInfo(TIMEZONE)).date()`. This is private to that module.
- `kernel/config.py:177,215`: `AS_OF` feeds `Settings.today()`, server-local. The root `conftest.py:20` sets
  `AS_OF=2026-11-27` for every test, which makes an accidental `AS_OF` dependency testable.
- `modules/insights/store.py:55-60`, `modules/guards/store.py:209-221`: store errors
  `(SQLAlchemyError, psycopg.Error, OSError)` are wrapped in a module "unavailable" error, with the cause dropped.

**What does not exist**

- No audit call anywhere in `proc_legal`, no actor parameter on `import_source`, no actor flag on `import-legal`.
- No clock in `proc_legal`. No `ZoneInfo`. A future-dated import is accepted.
- No store-unavailable error. `SearchUnavailable` covers only the index and the `index_incomplete` check.
- No 503 path on the listing and lookup routes. No test makes the store fail through HTTP or the CLI.
- No non-finite number check and no `not_utf8` reason at load.
- No shared kernel clock, unavailable error or strict loader to reuse. Each module defines its own.
- No stubs: no `NotImplementedError` in `proc_legal`.

## Approach

Four rules, each pinned by named tests. All changes stay inside `proc_legal` and the `import-legal` command.

**R1. Audited imports, commit first, audit after.** `import_source` gains a keyword-only `actor: str | None = None`.
After the corpus write has committed and the index step has run, the service calls `audit.record` once, for both
`"imported"` and `"unchanged"` results, with:

- `dedupe_key = f"proc_legal.import:{text_id}:{version}:{language}"`. At most 18 + 64 + 1 + 64 + 1 + 2 = 150
  characters, under the audit limit of 200;
- `at` = the same instant used for the future check (R2), UTC-aware;
- `actor = actor`, `actor_kind = "user"` when an actor is given. Otherwise `actor = "system"`,
  `actor_kind = "system"`;
- `module = "proc_legal"`, `action = "proc_legal.version_imported"`. "imported" is not a BF18 verb, so no
  validation is needed;
- `target = f"legal:{text_id}:{version}:{language}"`;
- `sources = [SourceRef(kind="document", ref=text_id, version=version)]`;
- `details = {"articles": <int>, "preamble_chars": <int>}`. Counts only: no title, text, path or name.

The audit module's dedupe key makes the call idempotent: a re-import writes nothing new. A refused import raises
before the write, so it never reaches the audit call.

The audit write cannot share the corpus transaction (`record` opens its own), so the order is fixed: the corpus
commits first. If `record` then raises `AuditWriteFailed`, the error propagates and the version stays stored. The
store is the truth, and an audit failure never rolls data back, as in `proc_rules` and `proc_drafts`. The repair is
to re-run the same import: it returns `"unchanged"` and calls `record` again, which writes the missing entry and
nothing else. Any other failure after the commit is repaired the same way, for example a `CorpusUnavailable` on the
state read. The CLI says so in its message.

Rule: *once an import of `(text_id, version, language)` has returned without error, exactly one audit entry with
that key exists. An import that raised after the commit is completed by re-running it, which writes at most that
one entry.* Tests: `test_reimport_writes_no_new_audit_entry` and
`test_audit_failure_after_commit_keeps_version_and_rerun_completes`.

Before anything is stored, `actor` must be a non-blank string after stripping, at most 200 characters, with no NUL
and no lone surrogate. Otherwise the service raises `ValueError("invalid_actor")` with no echo. This stops an
operator name that the audit store would reject from failing only after the commit.

**R2. Future versions refused by the Tunis wall clock.** `service.py` gains `TIMEZONE = "Africa/Tunis"`,
`def _now() -> datetime: return datetime.now(UTC)`, and `_tunis_today(now)`, which returns
`now.astimezone(ZoneInfo(TIMEZONE)).date()`. `import_source` reads `now = _now()` once per call, first thing. If
`source.effective_date > _tunis_today(now)`, it raises `SourceRefused("effective_date_in_future")` before the hash,
the store and the audit. `AS_OF` and `get_settings().today()` are never consulted. The check sits in
`import_source`, the only write path, so every caller is covered. `load_source_file` stays a pure parse.

Rule: *a version is stored only if its effective date is on or before today's date in Africa/Tunis at the moment of
the import.* Tests: the boundary tests in U1.

If the time zone database were missing, `ZoneInfo` raises and the import fails closed: nothing is stored. The base
image (`platform/Dockerfile:5`, `python:3.12-slim-bookworm`) ships tzdata, and `proc_legal_assistant` already
depends on the same zone.

**R3. Store failures become the module's unavailable error.** `contract.py` gains
`CorpusUnavailable(LegalError)` with `error_class: str` and the message `"Corpus indisponible : {error_class}"`.
`SearchUnavailable` is re-parented to `CorpusUnavailable`, keeping its constructor, attribute and message. A route
can then catch the base, and existing `except SearchUnavailable` code keeps working.

In `adapters/sql.py`, `_guard` wraps `SQLAlchemyError`, `psycopg.Error` and `OSError`. It raises
`CorpusUnavailable(type(exc).__name__)` outside the `except` block, so neither `__cause__` nor `__context__` holds
the driver error.

- The `SQLAlchemyError` family includes `DBAPIError`, `IntegrityError` and `ArgumentError`.
- A missing schema is a database failure too. A `DBAPIError` whose `orig` is `UndefinedTable` becomes
  `CorpusUnavailable("StoreNotMigrated")`, so the routes answer 503 and the CLI prints `Échec : CorpusUnavailable`.
  `RuntimeError(NOT_MIGRATED)` and the `NOT_MIGRATED` constant are removed. `health` reports `StoreNotMigrated`,
  which keeps the diagnostic.
- Engine construction is guarded on its own. The `engine` property of `SqlCorpusStore` maps **any** exception
  raised while the engine is built (`get_engine()`, which reads the settings and calls `create_engine`) to
  `CorpusUnavailable(type(exc).__name__)`, raised outside the `except` block. A malformed port such as
  `postgresql+psycopg://u:p@h:not-a-port/db` makes `create_engine` raise a plain `ValueError`. That class is not in
  `_guard`'s tuple and, unmapped, would answer 500 on listing and search and 422 on lookup through its `ValueError`
  branch (`http.py:27`). Every method reaches the engine through this property, inside `run()`, and `_guard` lets
  `CorpusUnavailable` through untouched. `index_lock` calls `_guard(lambda: self.engine.connect())`.
- Exceptions raised by the resolver, such as `VersionConflict`, are not in these classes and pass through
  unchanged.

In `service.py`:

- `search` converts a `CorpusUnavailable` raised by its store reads into `SearchUnavailable(e.error_class)`. The
  assistant's `except SearchUnavailable` (`modules/proc_legal_assistant/facts.py:303`) keeps covering store failures
  during search.
- `health` reports `e.error_class` for a `CorpusUnavailable`, so the diagnostic class name does not change.

In `adapters/http.py`, all three routes catch `CorpusUnavailable` and raise
`HTTPException(503, <fixed text>) from None`. The text is `"Corpus juridique indisponible."` for listing and lookup,
and the existing `"Recherche juridique indisponible."` for search. The body never depends on the exception.

The CLI already prints the class name only for errors outside its refusal branch, so a store failure prints
`Échec : CorpusUnavailable`. This is pinned by a test.

Rule: *a store failure never puts driver text into an exception message, a cause chain, an HTTP body or CLI
output.* Tests: `test_sql_store_failure_becomes_corpus_unavailable`, `test_routes_503_without_detail`,
`test_cli_store_failure_prints_type_only`. Each carries the fake DSN `postgresql://afi:fake-secret@db.example:5432/afi`
in the injected error.

**R4. Unstorable values refused at load, before anything else.** Two steps in `sources.py`, both before the mapping
check, `_lf`, key normalisation and the body splitter.

1. **A strict loader that refuses every explicit tag.** `_StrictLoader(yaml.SafeLoader)` overrides
   `compose_node(self, parent, index)`. It peeks the next event, and if `getattr(event, "tag", None) is not None` it
   refuses, before calling `super().compose_node(...)`. In PyYAML an untagged scalar, plain or quoted, and an
   untagged mapping or sequence carry `tag=None`. Any explicit tag carries a value: `!!binary` gives
   `tag:yaml.org,2002:binary`, `! x` gives `"!"`, and `!!python/...`, `!!str`, `!!set` and custom `!foo` all carry
   one. All of them are refused, with no exception: none of the fixtures uses a tag. The refusal is raised outside
   the YAML `except` blocks, as `SourceRefused("unsupported_value")`. `load_source_file` calls
   `yaml.load(text, Loader=_StrictLoader)` in place of `yaml.safe_load(text)`. This closes the `!!binary` bypass: a
   `bytes` value would otherwise skip `_check_string`, and pydantic would turn it into a str holding NUL.
2. **A walk with a type allowlist.** `_refuse_unstorable(doc)` checks every mapping key and every value, recursively
   through dicts and lists. In order:
   - a value whose type is not one of `str`, `int`, `float`, `bool`, `None`, `date` (which includes `datetime`),
     `list` or `dict` gives `SourceRefused("unsupported_value")`. This covers `bytes`, `set` and any constructed
     object, should a future loader change let one through;
   - a `str` containing NUL, or one that does not encode as UTF-8, gives `SourceRefused("unsupported_character")`;
   - a `float` that is not finite gives `SourceRefused("non_finite_number")`.

No refusal carries a key or a value. The decode step splits its reasons: `UnicodeDecodeError` gives
`SourceRefused("not_utf8")`, and `OSError` keeps `"unreadable"`. `content_hash` passes `allow_nan=False`, which does
not change the hash of any valid source.

Sources stay YAML. A file written as JSON is read by the same parser, because PyYAML accepts JSON's syntax. So
`"\u0000"` in a JSON file is a NUL after parsing, and the walk refuses it.

**"NaN" as text stays valid.** A bare `NaN`, `Infinity` or `-Infinity` token, written in JSON style or unquoted in
YAML, is a plain YAML string, not a number. As a string it is legitimate text and loads unchanged wherever a string
is expected: an article whose text is `NaN` loads with text `"NaN"`. Only real non-finite numbers are refused: YAML
floats such as `.nan`, `.inf`, `-.inf` and `1.0e+999`. Where such a string lands in a typed field, that field's own
validation applies as today, for example `invalid_source` for an effective date of `NaN` and `bad_key` for an
article key of `NaN`. The issue's "non-finite numbers" means numbers, and a word is not one.

Rule: *`load_source_file` returns only sources parsed without any explicit tag, whose every value has an allowed
type, whose every string is storable and whose every number is finite, and it makes no store or index call.* Tests:
U2 and `test_cli_json_escaped_nul_refused_before_import`.

Rejected alternative: a second strict JSON loader with `parse_constant`. It would add a second source format the
CLI and README do not have. The walk over the parsed document covers both syntaxes with one rule.

## Work units

Every unit runs from `platform/`. Tests run memory-only (`LEGAL_STORE=memory` and `AUDIT_STORE=memory` are forced
by `conftest.py`). Nothing needs Postgres, and no test may skip: CI sets `AFI_TESTS_FORBID_SKIPS=1`
(`kernel/pytest_skip_gate.py`). The audit store is reset before each test by the autouse `_fresh_audit_store`
(`conftest.py:104`). Read entries back with `modules.audit.contract.list_events(target=...)`.

### U1: contract errors, service rules and SQL wrapping

- **Module:** `platform/modules/proc_legal`
- **Depends on:** none
- **Files:** `modules/proc_legal/contract.py`, `modules/proc_legal/service.py`, `modules/proc_legal/adapters/sql.py`,
  `modules/proc_legal/tests/test_import_safeguards.py` (new), `modules/proc_legal/tests/test_store_unavailable.py`
  (new), `modules/proc_legal/tests/test_store.py` (two existing integration tests updated). Six files: five are
  small, and the two test files are new and self-contained.
- **Change:**
  - `contract.py`:
    - add `class CorpusUnavailable(LegalError)` with `__init__(self, error_class: str)`, `self.error_class`, message
      `f"Corpus indisponible : {error_class}"`;
    - change `SearchUnavailable` to subclass `CorpusUnavailable`, keeping its `__init__(error_class)` and its message
      `"Recherche indisponible : {error_class}"`. Call `LegalError.__init__` or `Exception.__init__` with that
      message, not the parent's;
    - change `import_source(source, preamble_chars=0, *, actor: str | None = None)` and forward `actor=actor`.
      Docstring: "Raises SourceRefused (future effective date), VersionConflict, CorpusUnavailable, ValueError
      (invalid actor) before anything is stored; AuditWriteFailed after the commit (re-run the same import to
      complete the audit trail)".
  - `service.py`, all as described in R1 to R3:
    - imports: `from datetime import UTC, date, datetime`, `from zoneinfo import ZoneInfo`,
      `from modules.audit import contract as audit`;
    - add `TIMEZONE`, `_now()` and `_tunis_today(now)`;
    - add `AUDIT_KEY = "proc_legal.import:{text_id}:{version}:{language}"` and a helper
      `_import_event(source, preamble_chars, actor, now) -> audit.AuditEvent`;
    - add `_check_actor(actor)`;
    - change `import_source(source, preamble_chars=0, *, actor=None, store=None, index=None)`, in this order:
      `_check_actor`; `now = _now()`; the future check; the hash; `st.write`; `st.state`; the index step, unchanged;
      `audit.record(_import_event(...))`; return the report.
    - `search`: wrap the store reads in `try/except CorpusUnavailable as e: raise SearchUnavailable(e.error_class)
      from None`. `SearchUnavailable` itself is a `CorpusUnavailable`, so re-raise it unchanged.
    - `health`: on `CorpusUnavailable`, report `e.error_class`.
  - `adapters/sql.py`:
    - `_guard` catches `(SQLAlchemyError, psycopg.Error, OSError)`. It records a name in a local: `"StoreNotMigrated"`
      for a `DBAPIError` whose `type(exc.orig).__name__ == "UndefinedTable"`, otherwise `type(exc).__name__`. It
      raises `CorpusUnavailable(name)` after the `try` block, in the same no-cause style as the existing `missing`
      flag;
    - delete `NOT_MIGRATED` (`sql.py:76`) and the `RuntimeError` it fed (`:138`). `grep -rn NOT_MIGRATED` must
      return nothing after the change; only `test_store.py:13` imports it today;
    - the `engine` property: when `self._engine` is None, call `get_engine()` inside `try/except Exception`. Record
      `type(exc).__name__` in a local and raise `CorpusUnavailable(name)` after the block, with no cause and no
      context. An injected engine is returned as is;
    - `index_lock` uses `_guard(lambda: self.engine.connect())`;
    - import `CorpusUnavailable` from `modules.proc_legal.contract`.
  - `tests/test_store.py`, both tests carrying `@integration` and running on CI's Postgres:
    - `test_sql_store_not_migrated_message` (`:261-273`): rename it `test_sql_store_not_migrated_is_unavailable`,
      expect `CorpusUnavailable` with `error_class == "StoreNotMigrated"`, keep the `__cause__`/`__context__` assertion,
      and drop the `NOT_MIGRATED` import (`:13`);
    - `test_failed_insert_leaves_no_partial_rows` (`:117-122`, `pytest.raises(DBAPIError)` at `:121`): `pytest.raises(CorpusUnavailable)`, with
      `error_class == "IntegrityError"`. The assertion that all four tables hold 0 rows stays. Keep the
      `DBAPIError` import: `:142` and `:159` still use it on raw connections, outside the store.
- **Tests,** all failing before the change. `test_import_safeguards.py` uses `MemoryCorpusStore` and a recording
  index, as `test_service.py:77-91` does. It builds sources in code like `versions_source` (`test_service.py:91`),
  and pins the clock with `monkeypatch.setattr(service, "_now", lambda: <aware UTC datetime>)`:
  - `test_version_effective_today_in_tunis_is_accepted`: now 2026-11-28T10:00Z, effective 2026-11-28, imported.
  - `test_version_effective_tomorrow_is_refused_before_store`: effective 2026-11-29 gives
    `SourceRefused("effective_date_in_future")`. A spy store's `write` is never called, `list_texts()` is empty, and
    `audit.list_events()` is empty.
  - `test_tunis_midnight_boundary`, parametrised:
    - (2026-11-28T22:59:59Z, effective 11-29): refused. That instant is 23:59:59 in Tunis;
    - (2026-11-28T23:00:00Z, effective 11-29): accepted. The UTC date is still 11-28, which proves the Tunis date
      is used, not the UTC or server date;
    - (2026-11-28T23:00:00Z, effective 11-30): refused.
  - `test_future_check_ignores_as_of`:
    - with conftest's `AS_OF=2026-11-27` and now 2026-12-15T10:00Z, effective 2026-12-10 is accepted;
    - with `monkeypatch.setenv("AS_OF", "2030-01-01")` plus `get_settings.cache_clear()` before and after, and now
      2026-11-28T10:00Z, effective 2027-01-01 is refused.
  - `test_future_refusal_keeps_latest_in_force`: v1 effective 2020 imported, v2 effective tomorrow refused.
    `get_article` without a version returns v1.
  - `test_clock_read_at_each_import`: the same future source is refused, then accepted after `_now` moves past its
    date.
  - `test_import_writes_one_audit_entry`: exactly one entry for target `legal:<text_id>:<version>:<language>`, with
    the key `proc_legal.import:<text_id>:<version>:<language>`, `actor == actor_kind == "system"`,
    `module == "proc_legal"`, `action == "proc_legal.version_imported"`, `at` equal to the pinned instant, and
    `details == {"articles": n, "preamble_chars": p}` with both values `int`.
  - `test_import_by_operator_records_operator`: `actor="operateur-test"` gives `actor_kind == "user"`.
  - `test_reimport_writes_no_new_audit_entry`: two identical imports, the second `"unchanged"`. One entry, with the
    same `id` before and after. A second actor on the re-import does not replace the first.
  - `test_each_language_has_its_own_entry`: fr and ar of one version give two entries with distinct keys.
  - `test_refused_imports_write_no_audit_entry`, parametrised: a future date, `VersionConflict("content_differs")`,
    and a store whose `write` raises `CorpusUnavailable("OperationalError")`. The audit list is empty after each.
  - `test_audit_failure_after_commit_keeps_version_and_rerun_completes`: patch `service.audit.record` to raise
    `AuditWriteFailed(...)`. `import_source` raises `AuditWriteFailed`, and the version is in `list_texts()`. Restore
    the patch; the re-run returns `"unchanged"` and exactly one entry exists.
  - `test_invalid_actor_refused_before_store`, parametrised over `""`, `"   "`, `"a\x00b"`, `"\ud800"` and 201
    characters: `ValueError`, `write` never called, the message does not echo the actor.
  - `test_dedupe_key_fits_audit_limit`: a 64-character `text_id` and a 64-character version import and record.

  `test_store_unavailable.py` needs no database. It uses a `FakeEngine` whose `begin()` and `connect()` raise the
  error under test:
  - `test_sql_store_failure_becomes_corpus_unavailable`, parametrised over:
    - errors: `sqlalchemy.exc.OperationalError("SELECT * FROM proc_legal.texts", {}, Exception(FAKE_DSN_MESSAGE))`,
      `psycopg.OperationalError(FAKE_DSN_MESSAGE)` and `ConnectionRefusedError(FAKE_DSN_MESSAGE)`;
    - methods: `states`, `state`, `articles`, `version_articles`, `write`, `mark_indexed`, `ping`, and entering
      `index_lock`.

    Assert `CorpusUnavailable`, `error_class` equal to the class name, `"fake-secret"`, `"db.example"`,
    `"postgresql"` and `"SELECT"` absent from `str(e)` and `repr(e)`, and `e.__cause__ is None and e.__context__ is
    None`.
  - `test_engine_construction_error_is_wrapped`: patch `modules.proc_legal.adapters.sql.get_engine` to raise
    `sqlalchemy.exc.ArgumentError("Could not parse SQLAlchemy URL from string '<fake DSN>'")`. Every method above,
    `index_lock` included, raises `CorpusUnavailable("ArgumentError")` with no DSN.
  - `test_malformed_database_port_is_corpus_unavailable`: patch `modules.proc_legal.adapters.sql.get_engine` with
    `lambda: sqlalchemy.create_engine("postgresql+psycopg://u:p@h:not-a-port/db")`. The real `create_engine`
    raises its real `ValueError`; no connection is attempted. Then patch `service.store` with
    `lambda: SqlCorpusStore()`:
    - `list_texts()` raises `CorpusUnavailable` with `error_class == "ValueError"`;
    - `search("q")` raises `SearchUnavailable`, which is a `CorpusUnavailable`;
    - `get_article("t", "1")` raises `CorpusUnavailable`, not `ValueError`, so the route's 422 branch can never
      catch it.

    `"u:p@h"` and `"not-a-port"` are absent from each message, and `__cause__` and `__context__` are None. This
    fails before the change: today a `ValueError` escapes.
  - `test_missing_schema_is_corpus_unavailable`: the fake engine raises
    `sqlalchemy.exc.ProgrammingError("SELECT ...", {}, psycopg.errors.UndefinedTable('relation "proc_legal.texts"
    does not exist'))`. Every method above raises `CorpusUnavailable("StoreNotMigrated")`, with no cause, no context
    and no `proc_legal.texts` in the message. `health().details["error"] == "StoreNotMigrated"`.
  - `test_guard_passes_resolver_errors_through`: `_guard` re-raises `VersionConflict` and `ValueError` unchanged.
  - `test_service_reads_raise_corpus_unavailable`: with `monkeypatch.setattr(service, "store", lambda:
    SqlCorpusStore(engine=FakeEngine(err)))`, `list_texts()` and `get_article(...)` raise `CorpusUnavailable`.
  - `test_search_store_failure_is_search_unavailable`: `search(...)` raises `SearchUnavailable` (also
    `isinstance(..., CorpusUnavailable)`), and the index's `search` is never called.
  - `test_health_reports_store_failure_class`: `health().status == "down"` and
    `details["error"] == "OperationalError"`, with no DSN anywhere in the details.
  - `test_search_unavailable_message_unchanged`: `str(SearchUnavailable("X")) == "Recherche indisponible : X"`.
- **Done when:** `pytest modules/proc_legal -rs` and `lint-imports` are green, with `DATABASE_URL` set so that the
  updated integration tests in `test_store.py` run. The existing `test_service.py:512` health test still sees
  `"ConnectionError"`, and `test_sql_concurrent_conflicting_imports` still sees `VersionConflict`.

### U2: unstorable values refused at load

- **Module:** `platform/modules/proc_legal`
- **Depends on:** none. It uses the existing `SourceRefused`.
- **Files:** `modules/proc_legal/sources.py`, `modules/proc_legal/tests/test_sources.py`.
- **Change:**
  - add `_StrictLoader(yaml.SafeLoader)`, as in R4 step 1. Replace `yaml.safe_load(text)` with
    `yaml.load(text, Loader=_StrictLoader)`. An explicit tag sets a local flag that is raised as
    `SourceRefused("unsupported_value")` after the `try`, so no YAML error is chained. The existing `ReaderError` and
    `YAMLError` branches are kept, and the flag check runs first;
  - add `_refuse_unstorable(value)`, as in R4 step 2: the type allowlist first, then strings, then floats. Call it
    immediately after the load succeeds, before `isinstance(doc, dict)`;
  - in the decode step, catch `UnicodeDecodeError` as `SourceRefused("not_utf8")`, and keep `OSError` as
    `SourceRefused("unreadable")`;
  - `content_hash`: `allow_nan=False`. Keep `sort_keys`, `ensure_ascii=False` and `separators` unchanged.
  - Update the module docstring line on refusals.
- **Tests** in `test_sources.py`, using its `write(tmp_path, text)` helper and `HEADER`:
  - `test_json_escaped_nul_refused`: the source is written as JSON text with `json.dumps(doc)`, where an article
    `text` holds `"a\x00b"`. Assert the file bytes contain the six characters `\u0000` and no NUL byte. Then
    `load_source_file` raises `SourceRefused` with reason `unsupported_character`, and `"\x00"` is not in
    `str(error)`.
  - `test_json_escaped_lone_surrogate_refused`: the same with `"\ud800"`.
  - `test_unstorable_string_anywhere_refused`, parametrised over a NUL escape in: a mapping key, an article key
    (previously `bad_key`), an article heading, the preamble of a `body:` source, the title, and an unknown extra
    field's value. All give `unsupported_character`, with `key is None`.
  - `test_non_finite_numbers_refused`, parametrised over the values `.nan`, `.NaN`, `.inf`, `-.inf`, `+.inf` and
    `1.0e+999`, placed as an article key, as the title, in an extra field and inside a list. All give
    `non_finite_number`.
  - `test_binary_tag_refused`, parametrised over a `!!binary YQBi` value (bytes `a\x00b`) placed as the title, as an
    article heading and as an article text. All give `unsupported_value`, with `key is None` and no `\x00` in
    `str(error)`. Fails before the change: loading succeeds today.
  - `test_every_explicit_tag_refused`, parametrised over `!!str x`, `! x`, `!!set {a}`, `!!python/tuple [1]`,
    `!foo x`, and a tagged mapping and sequence. All give `unsupported_value`.
  - `test_walk_refuses_disallowed_types`: a direct unit test of `sources._refuse_unstorable`. `b"x"`, `{1, 2}`, a
    `bytearray`, an `object()`, and each of them nested in a dict and a list, give `unsupported_value`. `str`, `int`,
    `float(1.5)`, `True`, `None`, `date`, `datetime`, `list` and `dict` values pass.
  - `test_nan_word_as_text_loads`: an article whose text is a bare `NaN` (unquoted YAML) loads with text `"NaN"`.
    So do `Infinity` and `-Infinity`, and a JSON-written source with `"text": "NaN"`.
  - `test_json_bare_nan_token_is_not_a_number`: JSON `"effective_date": NaN` gives `invalid_source`, and
    `"key": NaN` inside an article gives `bad_key`. These are the typed fields' own rules, unchanged.
  - `test_non_utf8_bytes_refused`, parametrised over a latin-1 `é`, encoded surrogate bytes `b"\xed\xa0\x80"`, a
    UTF-16 BOM file, and a truncated `b"\xc3"`. All give `not_utf8`.
  - Update `test_invalid_yaml_and_unreadable_file` (`test_sources.py:128-132`): the latin-1 case now expects
    `not_utf8`, and the missing-file case (`:135`) still expects `unreadable`.
  - Update `test_yaml_escaped_nul_and_surrogate_refused` (`test_sources.py:100-113`): the last assertion,
    `error.value.key == "1"` (`:113`), becomes `error.value.key is None`. The walk now refuses before any article
    context exists, and R4 says no refusal carries a key. The reason assertions stay `unsupported_character`.
  - `test_numeric_yaml_key_is_accepted`, `test_utf8_bom_is_accepted_and_removed`, `test_each_fixture_loads` and
    `test_hash_stable_and_sensitive` must pass unchanged. The last proves that `allow_nan=False` does not move any
    hash.
- **Done when:** `pytest modules/proc_legal/tests/test_sources.py modules/proc_legal/tests/test_contract.py -rs` is
  green.

### U3: routes answer 503 without detail

- **Module:** `platform/modules/proc_legal` (HTTP adapter)
- **Depends on:** U1 (`CorpusUnavailable`, and the SQL wrapping the test drives through)
- **Files:** `modules/proc_legal/adapters/http.py`, `app/tests/test_api_legal_unavailable.py` (new).
- **Change:**
  - import `CorpusUnavailable`;
  - `get_texts`: `try: return contract.list_texts()` /
    `except CorpusUnavailable: raise HTTPException(503, "Corpus juridique indisponible.") from None`;
  - `get_article`: the same around `contract.get_article`, next to the existing `ValueError` branch;
  - `get_search`: catch `CorpusUnavailable` (the base). The detail is unchanged: `"Recherche juridique
    indisponible."`.
  - Update the module docstring to say store failures answer 503 with a fixed body.
- **Tests,** using the full app as `app/tests/test_api_legal.py` does: `from app.api import app`, `signed_in_client(app,
  monkeypatch, ["procurement_officer"])`, and `service._reset_memory()` autouse:
  - `test_routes_503_without_detail`, parametrised over the three routes and the three error classes. Inject
    `monkeypatch.setattr(service, "store", lambda: SqlCorpusStore(engine=FakeEngine(err)))`, where the error carries
    the fake DSN and a SQL statement. Assert status 503, `r.json() == {"detail": <the fixed text for that route>}`,
    and `"fake-secret"`, `"db.example"`, `"postgresql"`, `"SELECT"`, `"OperationalError"` and `"ArgumentError"`
    absent from `r.text`.
  - `test_routes_503_on_malformed_database_port`, parametrised over the three routes. `get_engine` in the SQL
    adapter is patched to build `postgresql+psycopg://u:p@h:not-a-port/db` with the real `create_engine`, and
    `service.store` returns `SqlCorpusStore()`. Each route answers 503 with its fixed body; lookup answers 503, not
    422. `"not-a-port"`, `"u:p@h"` and `"ValueError"` are absent from `r.text`.
  - `test_routes_503_when_schema_missing`, parametrised over the three routes. The fake engine raises
    `ProgrammingError` wrapping `psycopg.errors.UndefinedTable('relation "proc_legal.texts" does not exist')`. Each
    route answers 503 with exactly the route's fixed body, with no `proc_legal.texts`, `UndefinedTable` or
    `StoreNotMigrated` in `r.text`. Before the change these answered 500.
  - `test_routes_unchanged_when_store_works`: after importing a fixture, `/legal/texts` and one article answer 200.
- **Done when:** `pytest app/tests/test_api_legal.py app/tests/test_api_legal_unavailable.py -rs` is green. The
  existing `test_api_legal.py` 503 test (`:92`) is unchanged.

### U4: `import-legal` records the operator and reports safeguards

- **Module:** `platform/app` (the `import-legal` command only)
- **Depends on:** U1 (`actor`, `CorpusUnavailable`, audit) and U2 (load refusals)
- **Files:** `app/cli.py`, `app/tests/test_cli_import_legal.py`, `app/tests/test_cli_import_legal_safeguards.py`
  (new).
- **Change** in `_import_legal` (`app/cli.py:132-151`) and its parser (`:303-306`):
  - add `p.add_argument("--by", default=None, help="the person running the import (audit); system when omitted")`;
  - call `legal.import_source(source, preamble_chars, actor=args.by)`;
  - add a branch before the generic one:
    `except AuditWriteFailed as e: print(f"{path} : Échec : {type(e).__name__} ; texte enregistré, relancer la même
    commande pour compléter le journal", file=sys.stderr); failed += 1`. Import `AuditWriteFailed` from
    `modules.audit.contract` inside the function, as the module does for `legal`.
  - The generic `except Exception` branch stays as is and prints the class name only. Nothing else in `cli.py`
    changes.
  - In `test_cli_import_legal.py`, the one existing fake `failing(source, preamble_chars=0)` (`:76-85`) gets
    `**_kwargs`, so the new `actor=` keyword does not turn its `RuntimeError` into a `TypeError`. No assertion
    changes.
- **Tests** in `test_cli_import_legal_safeguards.py`: in-process `main([...])` with `capsys`, as in
  `test_cli_import_legal.py`, with the autouse `service._reset_memory()`:
  - `test_import_without_by_audits_as_system` and `test_import_by_records_operator`: one entry each, with
    `actor`/`actor_kind` equal to `system`/`system` and `operateur-test`/`user` respectively.
  - `test_second_run_writes_no_new_audit_entry`: two runs give one entry.
  - `test_cli_future_version_refused`: `_now` is patched to the day before the fixture's effective date. Exit code 2,
    `Refusé : effective_date_in_future` on stderr, no text stored, no audit entry.
  - `test_cli_json_escaped_nul_refused_before_import`: a JSON-written source with `\u0000`, and
    `legal.import_source` replaced by a spy. Exit code 2, `Refusé : unsupported_character`, the spy is never
    called, no audit entry.
  - `test_cli_store_failure_prints_type_only`: the store is the fake SQL store raising `OperationalError` with the
    fake DSN. Exit code 2, `Échec : CorpusUnavailable` on stderr, and `"fake-secret"`, `"db.example"`,
    `"postgresql"` and `"SELECT"` absent from stdout and stderr.
  - `test_cli_malformed_database_port_prints_type_only`: the same `get_engine` patch as U1's malformed-port test,
    with `service.store` returning `SqlCorpusStore()`. Exit code 2, `Échec : CorpusUnavailable` on stderr, and
    `"not-a-port"`, `"u:p@h"` and `"ValueError"` absent from stdout and stderr.
  - `test_cli_missing_schema_prints_type_only`: the fake SQL store raises `ProgrammingError` wrapping
    `psycopg.errors.UndefinedTable`. Exit code 2, `Échec : CorpusUnavailable`, with no `proc_legal.texts` or
    `UndefinedTable` in the output.
  - `test_cli_tagged_source_refused_before_import`: a source whose title is `!!binary YQBi`, with
    `legal.import_source` replaced by a spy. Exit code 2, `Refusé : unsupported_value`, the spy is never called.
  - `test_cli_audit_failure_keeps_text_and_rerun_completes`: `audit.record` is patched to raise `AuditWriteFailed`,
    as in `app/tests/test_cli_rules.py:153-164`. Exit code 2, stderr holds `AuditWriteFailed` and
    `relancer la même commande`, and the text is stored. Restore; the second run exits 0 with status `unchanged`,
    and exactly one entry exists.
- **Done when:** `pytest app/tests/test_cli_import_legal.py app/tests/test_cli_import_legal_safeguards.py -rs` is
  green.

### U5: module README

- **Module:** `platform/modules/proc_legal`
- **Depends on:** U1, U2 (it documents their behaviour)
- **Files:** `modules/proc_legal/README.md`.
- **Change**, in French, without inventing data:
  - "Charger le corpus" (`README.md:17`): `--by`; the audit entry (key, counts only, written after the commit,
    re-run to complete); the refusal of a version effective after today in Tunis; the new reasons `not_utf8`,
    `unsupported_value` (any explicit YAML tag, or a value of a type other than text, number, boolean, null, date,
    list or mapping), `non_finite_number` (`.nan`, `.inf`; the word `NaN` as text stays valid) and
    `effective_date_in_future`.
  - "Versions immuables" (`:81`): "latest" is always a version in force when it was imported. Versions stored
    before this change are not re-checked.
  - "Routes (lecture seule) et rôles" (`:124`): 503 with a fixed message when the store fails or the schema is not
    migrated.
  - "Tests" (`:134`): the new test files.
- **Done when:** the README states the four rules and no test changes.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency between them. U1 owns `contract.py`, `service.py`, `adapters/sql.py`, `tests/test_store.py` and two new tests; U2 owns `sources.py` and `tests/test_sources.py`. No shared file. |
| 2 | U3, U4, U5 | All depend only on wave 1. U3 owns `adapters/http.py` and one new app test; U4 owns `app/cli.py` and two CLI test files; U5 owns `README.md`. No shared file. |

None of the shared, often-conflicting files is touched: `app/access.py`, `app/tests/test_access.py`, `app/api.py`
and `pyproject.toml` stay unchanged. No route, dependency or import-linter contract is added.

## Test strategy

- The three points of truth: the four rules in Approach, the named tests above, and the code. The boundary tests
  (Tunis midnight, today and tomorrow, `AS_OF` in both directions, the 64-character IDs against the 200-character
  key limit) are written from the rules, not from the implementation.
- Commands from `platform/`: `lint-imports`, then `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`. Every new test is
  memory-only or uses the fake engine, so none is skipped and none needs Postgres or AFI data.
- The existing integration tests in `test_store.py`, which run on CI's Postgres, check that the wrapping changes
  nothing on a healthy database: `test_sql_reimport_writes_nothing` and `test_sql_concurrent_conflicting_imports`
  (it still sees `VersionConflict`). Two are updated by U1 to pin the new rule on a real database:
  `test_sql_store_not_migrated_is_unavailable` (a missing schema gives `CorpusUnavailable("StoreNotMigrated")`) and
  `test_failed_insert_leaves_no_partial_rows` (`CorpusUnavailable("IntegrityError")`, with zero rows in all four
  tables).
- The time-zone behaviour is tested through the injected `_now` only. No test depends on the real date, so the
  suite does not rot as time passes. The fixtures are dated 2019 and 2020.
- Not covered deterministically: a real Postgres outage. The fake engine raises the same exception classes, and the
  `/dockerize-local` run covers the healthy path in the built image.

## Edge cases

- The same import twice: `"unchanged"`, and one audit entry with its first actor and time.
- A version stored before this change, re-imported: `"unchanged"`, and its first audit entry is written by that run,
  with that run's actor and time. This is documented in the README.
- A French version, then the Arabic version of the same version: two entries, one per language.
- An effective date equal to today in Tunis: accepted. Tomorrow: refused. 23:30 UTC on the 28th is the 29th in
  Tunis, so a version effective on the 29th is accepted then.
- `AS_OF` set to the past or the future: no effect on the import check.
- An audit store failure after the commit: the version is stored, `AuditWriteFailed` is raised, the CLI says to
  re-run, and the re-run writes the one missing entry.
- Two operators importing the same version at once: the corpus advisory lock serialises the write, and the audit
  dedupe keeps the first entry.
- A store failure during `write`: the transaction rolls back, nothing is stored, no audit entry is written, and the
  CLI prints `Échec : CorpusUnavailable`.
- A malformed `DATABASE_URL`: any exception raised while the engine is built is wrapped. That covers
  `ArgumentError` for an unparseable URL and a plain `ValueError` for a non-numeric port. The URL never reaches a
  message, lookup answers 503 and never 422, and the CLI prints `Échec : CorpusUnavailable`.
- A non-migrated schema: `CorpusUnavailable("StoreNotMigrated")`. Routes answer 503 with the fixed body, the CLI
  prints `Échec : CorpusUnavailable`, and health reports `StoreNotMigrated`.
- A failing insert (an integrity error): `CorpusUnavailable("IntegrityError")`, with the transaction rolled back.
- A NUL inside a YAML mapping key, a preamble or an article key: `unsupported_character` (previously silent or
  `bad_key`). The refusal carries no key, so the existing `key == "1"` assertion becomes `key is None` (U2).
- `!!binary` anywhere, or any other explicit tag, `!!str` included: `unsupported_value`. Previously a `!!binary`
  holding NUL loaded.
- `.nan` as an article key: `non_finite_number` (previously `bad_key`). An integer key such as `50` stays accepted.
- The word `NaN`, `Infinity` or `-Infinity` as article text, unquoted or quoted: valid text, loaded unchanged.
- A blank or NUL-bearing `--by`: `ValueError` before any write. The CLI prints `Échec : ValueError` for that file.

## Project rules

- **Numbers from code.** The date comparison and the counts in the audit details are computed by code. No model is
  involved.
- **Humans decide.** An import is run by a person on files a person wrote. The audit now records who ran it, or
  `system` when the operator gives no name. Nothing is awarded, approved, signed, notified or paid.
- **Data protection.** Legal texts are public. No model call is added, and `inference` is not imported. Audit
  details hold two integers. Driver messages, which can hold connection strings, never reach a message, an HTTP body
  or CLI output.
- **Citations.** Unchanged. Refusing future versions makes the default citation a version that was in force at
  import.
- **Module boundaries.** `proc_legal` imports `modules.audit.contract` only. This is allowed by the independence
  contract's `modules.** -> modules.*.contract` exception in `pyproject.toml:66-95`, with the same precedent in
  `proc_rules/confirm.py:11`. `app/cli.py` imports `modules.audit.contract`, as it already does at `:79` and
  `:207-214`.
- **Languages.** New user-facing text is French: two route messages and the CLI hint. Refusal reasons stay codes, as
  today. No screen is affected.

## Interaction surface

- `import_source` callers. The new parameter is optional and keyword-only, so positional callers are unaffected:
  `modules/proc_rules/tests/helpers.py:46`, `modules/proc_rules/tests/test_citations.py:77-78`,
  `modules/proc_contracts/tests/test_stored_alerts_citation.py:29,231`, `app/tests/test_cli_rules.py:62`,
  `app/tests/test_assistant_end_to_end.py:81-82,223` and `app/tests/test_legal_through_retrieval.py:99-103,175`.
  Each of these imports now also writes one audit entry into the per-test memory audit store, which none of them
  asserts against. The monkeypatched fake in `app/tests/test_cli_import_legal.py:76-85` is updated by U4.
- Future-date check against existing callers: every fixture and in-code source in those tests uses dates up to 2020
  (checked by grep for dates after 2026-11 across these paths). None is refused.
- `get_article` and `list_texts` consumers:
  - `modules/proc_rules/citations.py:13,163` catches `Exception` and fails closed. A store failure is now a
    `CorpusUnavailable` instead of a raw driver error, with the same control flow.
  - The legal assistant's own corpus calls are **not** covered by a handler.
    `modules/proc_legal_assistant/facts.py:147,152` (`list_texts`) and `:175,177,280` (`get_article`) run outside
    any `try`. The handlers at `service.py:87` and `notes.py:127` only wrap note selection and the note rounds. A
    store failure there propagates out of the assistant, as the raw driver error did before. The difference is that
    it now arrives as `CorpusUnavailable`, which carries a class name only. Turning it into an "unavailable" answer is
    an out-of-scope follow-up (see Out of scope). This change makes that path neither better nor worse in control
    flow.
- `search` consumers: `modules/proc_legal_assistant/facts.py:303` catches `SearchUnavailable`. A store failure
  during search is now converted to `SearchUnavailable`, so the assistant answers "search unavailable" instead of
  failing.
- `modules/proc_legal_assistant/tests/test_boundaries.py:12` forbids `import_source` in the assistant. Unaffected.
- Routes: same paths, same roles (`app/access.py:83-85`), no new route. The access matrix and its test are
  unchanged.
- Screens: no `web/` screen calls `/legal/*`. `web/lib/assistant.ts:122` maps any 5xx to "unavailable".
- Schema and events: none. No migration, no event, no job.
- Health and readiness: `proc_legal` health on a missing schema now reports `error: "StoreNotMigrated"` (was
  `RuntimeError`). `app/tests/test_readiness.py:147` only asserts that no class name or DSN leaks from the readiness
  body, so it is unaffected.
- Source authors: any explicit YAML tag is now refused. No fixture under `modules/proc_legal/tests/fixtures/` and no
  YAML written by a test in `modules/proc_legal/tests/` or `app/tests/test_cli_import_legal.py` uses one (checked by
  grep for `!!`).
- Audit consumers: `rassed audit` (`app/cli.py:79`, `list_events`/`render_line`) now shows the import entries.

## Risks and open questions

- No `BLOCKING` question. The open blocker issue #48 is closed.
- Non-blocking, the 503 body. The issue says "503 with no detail (no DSN, no SQL)". The plan returns a fixed French
  sentence that never depends on the error, following the existing search route (`http.py:42`), the existing test
  (`app/tests/test_api_legal.py:92`), and the web, which maps any 5xx alike. If an empty body is wanted, only the
  constants in U3 change.
- Non-blocking, the gap-fill entry. An entry written by a re-run, after an audit failure or for a version stored
  before this change, carries the re-run's actor and time. It has no "repaired" flag, because the issue limits
  details to counts. Assumption: acceptable, and the README documents it.
- Non-blocking, versions already stored with a future date. They are neither removed nor hidden. The rule applies to
  imports from now on, as the issue states.
- Non-blocking, the JSON format. Sources stay YAML, and JSON text is read through the YAML parser. A dedicated
  `.json` loader is out of scope.

## Verification

1. From `platform/`: `lint-imports`, then `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`. With `DATABASE_URL` set, the
   integration tests of `test_store.py` run too.
2. The real path, in the stack started by `docker compose up`, on the fictitious fixtures:
   - `rassed import-legal --fictitious --by operateur-test <fixture>`: one JSON report, and
     `rassed audit` shows one `proc_legal.version_imported` entry. A second run gives `unchanged` and no new entry;
   - a copy of a fixture with tomorrow's effective date: `Refusé : effective_date_in_future`;
   - stop Postgres, then `GET /legal/texts`: 503 with the fixed message, and no host or DSN in the body or in the API
     logs for that request.
3. Regression signals after merge: a 500 on `/legal/*` during a database outage; any audit entry whose details hold a
   string; an `import-legal` that stores a version dated after today.

## Out of scope

- Hiding or deleting versions already stored with a future date.
- A JSON-specific source loader.
- A full re-index command, and the Arabic full-text limitation (unchanged from #48's plan).
- The legal assistant answering "corpus unavailable" when `get_article` or `list_texts` raises `CorpusUnavailable`
  in `proc_legal_assistant/facts.py` (`:147-177`, `:280`). Today the exception propagates. Follow-up issue to be
  filed in `proc_legal_assistant`.
- A shared kernel clock or a shared "unavailable" error across modules. Each module defines its own today, and
  unifying them is a separate refactor.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, both runs read-only and valid. The coordinator's rulings after the
round are posted on #152 under "Ruling after audit round 1". They are applied as written.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT.

**Raised and fixed:**

1. **`!!binary` bypassed the NUL check** (audit major, red team blocker). `text: !!binary YQBi` parses as `bytes`.
   `bytes` skip `_check_string`, and pydantic then turns them into a str holding NUL. The walk only checked `str`
   and `float`. R4 now has two steps:
   - a strict loader refuses every explicit tag, `!!binary`, `!!python/...`, `!!str`, `!` and custom tags alike,
     as `unsupported_value`. The PyYAML event model was checked: untagged scalars carry `tag=None`, and explicit
     tags never do;
   - the walk refuses any value whose type is not `str`, `int`, `float`, `bool`, `None`, `date`, `list` or `dict`,
     also as `unsupported_value`.

   Named tests: `test_binary_tag_refused` (title, heading, article text), `test_every_explicit_tag_refused`,
   `test_walk_refuses_disallowed_types` and `test_cli_tagged_source_refused_before_import`.
2. **A missing schema still answered 500** (audit major, red team major). It is a database failure, so it is now
   `CorpusUnavailable("StoreNotMigrated")`: 503 with the fixed body on routes, the error type only in the CLI, and
   `StoreNotMigrated` in health. `NOT_MIGRATED` and its `RuntimeError` are removed. The integration test that pinned
   the `RuntimeError` is renamed and updated in U1 (`test_sql_store_not_migrated_is_unavailable`). New named tests:
   `test_missing_schema_is_corpus_unavailable` (U1), `test_routes_503_when_schema_missing` (U3) and
   `test_cli_missing_schema_prints_type_only` (U4). The non-blocking risk and the out-of-scope line that kept the 500
   are deleted.
3. **`test_store.py` was not owned by any unit** (audit major, red team major).
   `test_failed_insert_leaves_no_partial_rows` expected `DBAPIError`. `tests/test_store.py` joins U1's file list.
   That test now expects `CorpusUnavailable` with `error_class == "IntegrityError"`, and still asserts zero rows in
   all four tables. The waves remain free of shared files.
4. **An existing `test_sources.py` assertion conflicted** (audit major). `test_yaml_escaped_nul_and_surrogate_refused`
   asserts `error.key == "1"`, but the walk refuses before any article context exists. U2 now updates that assertion
   to `key is None`, in line with R4's "no refusal carries a key".
5. **Bare JSON `NaN` and `Infinity` in text fields** (red team major). The red team showed that they load as strings
   in string fields; the plan had said typed fields refuse them. The coordinator ruled that such words are valid text
   and that only real non-finite numbers are refused. R4 now says so plainly, the false claim is removed, and
   `test_nan_word_as_text_loads` pins that an article whose text is `NaN` (or `Infinity`, `-Infinity`, or a JSON
   `"NaN"`) loads unchanged.

**Raised and rejected:** none. Every finding was valid against the round-1 plan.

**Could not be checked:** Codex could not run the planned tests, which do not exist yet, or the PostgreSQL and Docker
scenarios, under its read-only sandbox. Baseline `lint-imports` passed, and the 65 existing contract tests passed.
The `!!binary` bypass was reproduced in memory by both runs.

Round 2, the final round, used the same model and effort.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** SOUND WITH FIXES. No blocker.

**Raised and fixed:**

1. **A malformed database port bypassed the 503** (red team major). `create_engine` raises a plain `ValueError` for
   a non-numeric port. That class was outside `_guard`'s tuple, so listing and search would answer 500, and lookup
   422 through its `ValueError` branch. Per the ruling, the `engine` property now maps any exception raised while the
   engine is built to `CorpusUnavailable`. New named tests use the real `create_engine` on
   `postgresql+psycopg://u:p@h:not-a-port/db`:
   - `test_malformed_database_port_is_corpus_unavailable` (U1: listing, search and lookup, with lookup never a
     `ValueError`);
   - `test_routes_503_on_malformed_database_port` (U3: 503, never 422);
   - `test_cli_malformed_database_port_prints_type_only` (U4).
2. **The assistant's interaction note was inaccurate** (audit minor). The legal assistant's corpus lookup
   (`facts.py:147-177`, `:280`) runs outside the note-selection handlers, so it will see `CorpusUnavailable`. The
   interaction surface now says so, and the follow-up is recorded under Out of scope.

**Raised and accepted as is:** U1 holds six files against a guideline of five (audit minor). The ruling accepts the
sixth file: the two new test files are self-contained, and `test_store.py` is a two-test update.

**Could not be checked:** the proposed tests do not exist yet, and Codex did not run PostgreSQL or Docker under its
read-only sandbox. Both runs passed 65 contract tests and all three import-linter contracts. In-memory probes
confirmed the tag detection, the Tunis midnight boundaries and the malformed-port `ValueError`.
