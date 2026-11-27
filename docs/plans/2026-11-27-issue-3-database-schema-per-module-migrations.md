# Database foundation: neutral settings, one schema per module, Alembic migrations

- **Issue:** #3 (folds in #71; covers the migrations part of #70)
- **Status:** Approved (after audit round 3 and the decision-maker's ordered fix)
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/kernel`, `platform/modules/*/migrations/` (new files only),
  `platform/modules/proc_contracts/adapters/sql.py`, `platform/app/tests/`, `platform/conftest.py`,
  `platform/pyproject.toml`, `docker-compose.yml`, `docker/postgres/` (new), `.env.example`, `README.md`
- **Plan item:** S1-02 (Noyau neutre)
- **Date:** 2026-11-27

## Context

Both products (Rassed and Dalila) run on one PostgreSQL database and one settings object, but the
shared settings read the `RASSED_` prefix and the default database, user and password are all named
`rassed` (#71). Tables are created by application code the first time a write happens, with no
migration history (#70), and only one module has a schema at all. Every later module issue (identity,
audit, retrieval, insights, Dalila zones, stored alerts, legal corpus, contract record) needs a place to
add its tables as versioned migrations in its own schema.

The scope ruling on #3 bounds this work to the foundation: neutral shared settings and database name
with product settings namespaced; one PostgreSQL schema per module created by migrations; the PostGIS
and pgvector extensions; Alembic with one history per module and one command that upgrades all of them
on an empty database; a baseline migration for the tables that already exist (`proc_contracts`)
replacing runtime creation; and a check that no module reads another module's schema. Entity tables of
stub modules are explicitly moved to the issues that implement those modules.

The repository is public: fixtures and tests use synthetic lots built by the existing test helpers,
never rows from `data/`.

## Current state

Settings (`platform/kernel/config.py`):

- `:18-20` one `model_config` for the whole class: `env_prefix="RASSED_"`, `env_file=REPO_ROOT / ".env"`,
  `extra="ignore"`, `populate_by_name=True`.
- `:23` `database_url` default `postgresql+psycopg://rassed:rassed_local@localhost:5433/rassed`, alias
  `AliasChoices("DATABASE_URL", "RASSED_DATABASE_URL")`; `:25` `redis_url` alias
  `AliasChoices("REDIS_URL", "RASSED_REDIS_URL")`. The legacy aliases exist but emit no warning.
- `:28` `as_of` (env `RASSED_AS_OF`), `:29` `tender_source` (`RASSED_TENDER_SOURCE`), `:30` `data_dir`
  (`RASSED_DATA_DIR`), `:31` `rules_file` (`RASSED_RULES_FILE`): Rassed-specific only through the
  class-wide prefix; there is no product namespace.
- `:33-40` validator rewrites `postgres://` and `postgresql://` to `postgresql+psycopg://`; `:42-45` empty
  `as_of` becomes `None`; `:47` `path()`, `:51` `clean_dir`, `:55` `raw_dir`, `:59` `rules_path`, `:62`
  `today()`; `:66-68` `get_settings()` is `lru_cache`d.

Readers of settings fields (none of them need to change in this plan, see Approach):

- `tender_source`: `modules/proc_contracts/service.py:23`, `:215` (file is in open PR #80).
- `today()`: `modules/proc_contracts/service.py:124`, `:206`; `modules/proc_or/service.py:70`.
- `clean_dir` / `raw_dir`: `modules/proc_contracts/adapters/json_files.py:13`;
  `modules/proc_importers/service.py:27-30`, `:38`; `conftest.py:13`;
  `modules/proc_importers/tests/test_importers.py:13`.
- `rules_path`: `modules/proc_rules/service.py:190` (file is in open PR #80);
  `modules/proc_rules/adapters/yaml_catalogue.py:51`.
- `redis_url`: `app/worker.py:11`. `database_url`: only `kernel/db.py:12`.
- Env names written by code: `conftest.py:7-8` (`RASSED_AS_OF`, `RASSED_TENDER_SOURCE` via
  `setdefault`), `app/cli.py:10-12` (`RASSED_TENDER_SOURCE=json`, then `get_settings.cache_clear()`),
  `scripts/or_demo.py:1,10` (`RASSED_AS_OF`).
- `kernel/tests/test_config.py:6` builds `Settings(as_of=..., data_dir=..., rules_file=...)`;
  `:15` monkeypatches `DATABASE_URL`, `REDIS_URL`, `RASSED_AS_OF=""`. No test covers the default URL
  or any neutral/namespaced name.

Database (`platform/kernel/db.py`):

- `:9-13` `get_engine()` (`lru_cache`, `pool_pre_ping=True`, `connect_timeout=3`); `:16-18`
  `ensure_schema(engine, name)` runs `CREATE SCHEMA IF NOT EXISTS "{name}"`; `:21-27` `db_available()`
  runs `SELECT 1` and swallows errors. No sessions.

Runtime table creation (`platform/modules/proc_contracts/adapters/sql.py`):

- `:11` `metadata = MetaData(schema=SCHEMA)`, with `SCHEMA = "proc_contracts"` at
  `modules/proc_contracts/contract.py:9`.
- `:13-65` three Core tables: `tender_lots` (PK `id` String(16), `n` Integer not null indexed, 13
  nullable `DateTime` columns from `_DATES`, 10 nullable `Text` columns from `_TEXTS`, plus
  `lot_index`, `row`, `object`, `contract_days`, `amount_tnd`, `evaluation_days`, `days_left_to_j120`,
  `dg_authorization_needed`, `board_after_j120` Boolean not null with a Python-side default);
  `plan_items` (PK `id` String(32), `n`, `kind` String(16), `object` not null, `planned`
  `JSON().with_variant(JSONB(), "postgresql")`, ...); `lifecycle_events` (PK `id` Integer autoincrement,
  `lot_id` String(16) not null indexed, `step`, `on_date` Date, `recorded_at` DateTime(timezone=True),
  `flags` JSON/JSONB, ...). No foreign keys (deliberate: a re-import deletes and reinserts
  `tender_lots`, events are append-only, comment at `:50`), no server defaults, no unique constraints.
- `:72-74` `SqlRepository.create()` = `ensure_schema(self.engine, SCHEMA)` + `metadata.create_all`.
  It is called at runtime from `replace_all` (`:77`), `apply_event` (`:99`) and `list_events`
  (`:112`), not from `list_lots` (`:87`) or `list_plan` (`:92`), which raise an undefined-table error on
  a fresh database. `__init__` (`:69-70`) takes an optional `engine`.
- Callers: `proc_contracts/service.py:22-27` `repository()` picks JSON or SQL on `tender_source`;
  `service.py:30-32` `replace_all()` always uses `SqlRepository`; `proc_importers/service.py:31` calls
  `contracts.replace_all`; `app/cli.py:15-17`, `:63-65` `import-afi` is the only path that ends up
  creating tables.

Architecture and tests:

- `pyproject.toml:50-76` import-linter: independence of the 13 modules (only `contract` imports
  allowed), kernel imports no module or app, modules never import app.
  `app/tests/test_architecture.py:10-12` runs import-linter in-process; `:15-19` checks each
  `modules/*` directory has `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`.
- `pyproject.toml:40-48` markers `integration` ("needs a running PostgreSQL") and `afi_data`; the
  `integration` marker is not enforced by any hook. Each DB test skips itself with
  `if not db_available(): pytest.skip(...)` (`proc_contracts/tests/test_sql.py:11-12`, `:33-34`;
  `proc_importers/tests/test_importers.py:27-28`). All three DB tests are also `afi_data`.
- `conftest.py:17-23` skips `afi_data` tests when `data/rassed/clean/*.json` is absent. No fixtures.
- `.github/workflows/tests.yml`: one job, `pip install -e ".[dev]"`, `lint-imports`, `pytest -rs`; no
  `services:` block, so every DB test skips in GitHub CI.
- The image-test stage (`/dockerize-local`, `.claude/skills/implement-plan/image-tests.sh` in the main
  checkout) runs `docker compose build` for every service that has a `build:` section (pipeline
  change during this plan's review; before, it built only `api`), `up -d` (all services), then
  `docker compose run --rm --user root -v ./platform/conftest.py:/srv/platform/conftest.py:ro api sh -c
  "pip install -q -e '.[dev]' && lint-imports && pytest -rs"`. The compose file comes from the
  checkout under test, so compose changes in this plan apply there.

Infrastructure:

- `platform/Dockerfile` (single stage) copies `pyproject.toml`, `app`, `kernel`, `modules`, `scripts`;
  `pip install -e .`; CMD uvicorn. Anything new under `kernel/` or `modules/` is in the image; a new
  top-level file under `platform/` would not be.
- `docker-compose.yml:1-16` `x-platform` anchor (`image: afi-platform:dev`, `env_file: .env` optional,
  `:10` `DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-rassed}:${POSTGRES_PASSWORD:-rassed_local}@postgres:5432/${POSTGRES_DB:-rassed}`,
  `:11` `REDIS_URL`, depends_on postgres healthy and redis started). `:22` postgres image
  `pgvector/pgvector:pg16` (pgvector, **no PostGIS**); `:24-26` `POSTGRES_DB/USER/PASSWORD` default
  `rassed`/`rassed`/`rassed_local`; `:32` healthcheck `pg_isready -U ${POSTGRES_USER:-rassed}`. `api`
  and `worker` merge the anchor; nothing runs migrations.
- `.env.example:5-9` `POSTGRES_DB=rassed`, `POSTGRES_USER=rassed`, `DATABASE_URL=...rassed...`;
  `:15` `RASSED_AS_OF`; `:18` `RASSED_TENDER_SOURCE`; `:21-22` `RASSED_DATA_DIR`, `RASSED_RULES_FILE`.
- `README.md:42` "PostgreSQL (pgvector) + Redis + api + worker"; `:61-68` compose commands; `:96`
  `rassed import-afi`; `:130-135` test commands; `:172-176` env table with the `rassed` default URL and
  `RASSED_AS_OF`.

**What does not exist** (confirmed by the explorers with grep over the worktree):

- No Alembic dependency, no `alembic.ini`, no `migrations/` or `versions/` directory, no migration
  command, no migration step in compose, the Dockerfile or CI.
- No `CREATE EXTENSION` anywhere; PostGIS is in no image; pgvector is only the compose image.
- No schema for any module except `proc_contracts`, and that one is created lazily at runtime.
- No neutral `AS_OF`, no product settings class, no deprecation warning for legacy names.
- No test that checks schema isolation, no empty-database integration test (all three DB tests need
  AFI data), no shared DB fixture, no temporary-database helper.
- Stub modules (service raises `NotImplementedError`): `audit`, `guards`, `identity`, `inference`,
  `insights`, `language`, `proc_legal`, `retrieval`, `voice`. Implemented: `proc_contracts` (only DB
  code), `proc_importers` (files, DB through the `proc_contracts` contract), `proc_or`, `proc_rules`.

## Approach

**Settings.** `kernel/config.py` gets two classes. `Settings` is neutral: no `env_prefix`, fields
`database_url` (`DATABASE_URL`, legacy `RASSED_DATABASE_URL`), `redis_url` (`REDIS_URL`, legacy
`RASSED_REDIS_URL`), `as_of` (`AS_OF`, legacy `RASSED_AS_OF`; the platform clock override is shared, the
kernel owns `today()`), and `rassed: RassedSettings`. `RassedSettings` has `env_prefix="RASSED_"` and
holds `tender_source`, `data_dir`, `rules_file` with `clean_dir`, `raw_dir`, `rules_path`. Their env names
(`RASSED_TENDER_SOURCE`, `RASSED_DATA_DIR`, `RASSED_RULES_FILE`) do not change: they are now the
namespaced product settings. The default database URL becomes `postgresql+psycopg://afi:afi_local@localhost:5433/afi`.
Legacy names keep working; the neutral name wins when both are set, and `get_settings()` emits a
`DeprecationWarning` (and a log warning) for each legacy name found in the environment without its
neutral one. `Settings` keeps read-only forwarding properties `tender_source`, `clean_dir`, `raw_dir`,
`rules_path` (and `path()`) that delegate to `settings.rassed`, so no module file changes in this plan:
two of the readers are in files that open PR #80 edits. Moving readers to `settings.rassed.*` and
dropping the forwarding properties is a follow-up once PR #80 has merged (see open questions).

**Migrations.** One Alembic history per owner, run by one runner in the kernel, with no `alembic.ini`:

- Owners are `kernel` (extensions) and every module directory under `platform/modules/` that has a
  `migrations/` folder. The PostgreSQL schema name equals the owner's name. Each owner's version table
  is `alembic_version` **inside its own schema**, so a module's history and its bookkeeping never touch
  another schema.
- One shared Alembic environment at `kernel/migrations/env.py`. The runner builds
  an `alembic.config.Config` per owner in code: `script_location` = `kernel/migrations`,
  `version_locations` = the owner's folder (`kernel/migrations/versions` or
  `modules/<name>/migrations`), and `config.attributes` carrying the owner name and an open
  connection. `env.py` takes a transaction-scoped advisory lock, runs
  `CREATE SCHEMA IF NOT EXISTS "<owner>"` (the version table lives there, so the schema must exist before
  Alembic reads it), sets `search_path` to `"<owner>", public` for the transaction, and configures
  Alembic with `version_table_schema=<owner>`.
- The kernel discovers module owners by path (no import of `modules`), which keeps the import-linter
  rule "kernel depends on no module".
- Command: `python -m kernel.migrations upgrade` runs Alembic `upgrade head` for `kernel` first, then
  every module owner in name order. `downgrade` runs `downgrade base` in reverse order; `current` prints
  each owner's revision. The URL comes from `DATABASE_URL` (settings) unless `--database-url` is given.
  Per the decision-maker's ruling on #3, this command is the accepted form of the Done when ("`alembic
  upgrade head` builds every schema"): it runs Alembic `upgrade head` on every history. It is tested as
  invoked, in a subprocess against an empty temporary database (U7).
- Revisions are hand-written (no `script.py.mako`, no `alembic revision` generation): a new revision
  copies the shape of the owner's latest one.
- Revision ids are `<owner>_0001`, `<owner>_0002`, ... Every module gets a `<module>_0001` root revision
  now, so the issues that add each module's tables have a known `down_revision` to append to.
- `kernel_0001` runs `CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public` and the same for
  `postgis` (explicitly in `public`, because the transaction's `search_path` starts with `kernel`).
- `proc_contracts_0001` is the baseline: a **frozen copy** of the three table definitions from
  `adapters/sql.py:13-65` in a local `MetaData(schema="proc_contracts")`, created with
  `create_all(bind, checkfirst=True)`. `checkfirst` produces exactly the DDL (types, index names) the old
  runtime code produced and adopts a database whose tables were already created at runtime, with no
  manual `alembic stamp`. Downgrade drops those three tables only.
- The SQL adapter stops creating tables: `SqlRepository.create()` and its three calls go; a missing
  table raises `SchemaNotMigrated` (a `RuntimeError` defined in `adapters/sql.py`) naming the command to
  run, for every method including `list_lots` and `list_plan`.

**PostGIS.** The compose image `pgvector/pgvector:pg16` has no PostGIS. A small image at
`docker/postgres/Dockerfile` builds `FROM postgis/postgis:16-3.6` (Debian 13 trixie, PostgreSQL 16,
PGDG apt repository configured) and installs `postgresql-16-pgvector`. Compose builds it as
`afi-postgres:dev`. Same PostgreSQL major version as today, so an existing data volume is readable,
but the C library differs from the old image (trixie, not bookworm), so text indexes on an existing
volume must be rebuilt once (README note, U3; see Build amendments).
The `postgis/postgis` image ships an init script (`/docker-entrypoint-initdb.d/10_postgis.sh`) that, on
a fresh volume, creates `template_postgis` and installs `postgis`, `postgis_topology`, `fuzzystrmatch`
and `postgis_tiger_geocoder` (schemas `topology`, `tiger`, `tiger_data`) in the configured database,
outside any migration history. Our Dockerfile deletes that script, so the image only makes the
extensions **available** and `kernel_0001` is the only thing that creates them. U7 checks the compose
database itself (not just temporary databases) for extensions and schemas outside the migrations.
Issue #17 (S1-12, full Compose stack) can take this image over; it is introduced here because the scope
ruling keeps the extensions in this issue, and deferring would leave `kernel_0001` failing on the
current image.

**Compose.** A one-shot `migrate` service (platform image, `python -m kernel.migrations upgrade`);
`api` and `worker` depend on it with `service_completed_successfully`. Database, user and password
defaults become `afi` / `afi` / `afi_local`.

**Schema isolation.** Per the decision-maker's ruling on #3, "no module joins across schemas" is
delivered as checks with stated limits, not as a proof. Two checks:

- Static (`app/tests/test_schema_isolation.py`, runs everywhere, no DB). For every module, its code and
  its non-docstring string literals may name only its own schema: `schema=` keyword literals,
  module-level `SCHEMA = "..."` literals, `ForeignKey("<schema>.<table>.<col>")` strings, imports of
  `SCHEMA` from another module's contract, and, inside string literals that read as SQL (they start,
  after whitespace, with `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `WITH`, `CREATE`, `ALTER` or `DROP`),
  any qualified name `<other>.<identifier>` or `"<other>"."<identifier>"`. Docstrings are skipped and
  prose is never matched, so the existing docstring "load AFI files into proc_contracts." at
  `modules/proc_importers/contract.py:1` is not a violation (it is a regression case in the checker's
  own tests). Every module also has a `migrations/` folder with exactly one root revision
  `<module>_0001`.
- Runtime (integration, after a full upgrade on an empty database, and on the compose database): no
  foreign key and no view crosses schemas, and no table, schema or extension exists beyond what the
  migrations create: an explicit expected inventory of relations per schema, with extension-owned
  relations (PostGIS's `spatial_ref_sys`, `geometry_columns`, `geography_columns`) excluded.
- Safety of the tests themselves: every test that migrates down, drops or deletes runs through an
  engine that reads `current_database()` on every new connection and allows it only if that exact name
  is in an in-process registry of databases this process created with a plain `CREATE DATABASE`
  (identity, never a name pattern). Temporary URLs are also rebuilt so nothing in the original URL can
  redirect them. No test runs a destructive call against the configured URL, not even to prove a
  refusal; refusal tests use a second, unregistered throwaway database (U2). The only test that reads
  the configured database is read-only.

What these checks **cannot** catch, stated here and in the test module's docstring: a schema named
through a variable or computed value (`s = "identity"; Table(..., schema=s)`), SQL assembled from
pieces (f-strings, concatenation, `text()` built at runtime), SQL in a literal that does not start with
one of the listed keywords, SQL in files outside `platform/modules/`, and any query issued at runtime
that reads another schema (a hand-written cross-schema `SELECT` creates no catalogue object for the
runtime check to find). Enforcing this in the database would take one PostgreSQL role per module with
grants on its own schema only, which the same ruling puts out of scope.

Rejected alternative: one Alembic history with a branch per module and a single shared version table.
It makes `upgrade head` fail with several heads (`heads` would be needed), puts every module's
bookkeeping in one shared table, and couples modules through one revision graph.

## Work units

Paths are relative to the repository root. All commands run from `platform/` with the test environment
the dispatching session provides; no unit installs anything.

### U1: Neutral settings with a Rassed namespace

- **Module:** `platform/kernel` (settings), plus the two places that write env names
- **Depends on:** none
- **Files:** `platform/kernel/config.py`, `platform/kernel/tests/test_config.py`,
  `platform/conftest.py`, `platform/scripts/or_demo.py`
- **Change:**
  - In `kernel/config.py`: add module-level `resolve(p: Path) -> Path` (relative paths against
    `REPO_ROOT`, the current `path()` logic).
  - `class RassedSettings(BaseSettings)`: `model_config = SettingsConfigDict(env_prefix="RASSED_",
    env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True)`; fields `tender_source:
    Literal["db", "json"] = "db"`, `data_dir: Path = Path("data/rassed")`, `rules_file: Path =
    Path("data/rassed/rules/rules_draft.yaml")`; properties `clean_dir`, `raw_dir`, `rules_path` exactly
    as today, using `resolve`.
  - `class Settings(BaseSettings)`: `model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env",
    extra="ignore", populate_by_name=True)` (no prefix). Fields:
    `database_url: str = Field("postgresql+psycopg://afi:afi_local@localhost:5433/afi",
    validation_alias=AliasChoices("DATABASE_URL", "RASSED_DATABASE_URL"))`;
    `redis_url` as today with `AliasChoices("REDIS_URL", "RASSED_REDIS_URL")`;
    `as_of: date | None = Field(None, validation_alias=AliasChoices("AS_OF", "RASSED_AS_OF"))`;
    `rassed: RassedSettings = Field(default_factory=RassedSettings)`. Keep both validators (driver
    rewrite, empty `as_of` to `None`) and `today()`. Keep `path()` as a method calling `resolve`, and
    add read-only properties `tender_source`, `clean_dir`, `raw_dir`, `rules_path` that return the
    `self.rassed` value, with a docstring saying they are kept for existing readers and that new code
    reads `settings.rassed`.
  - `LEGACY_ENV: dict[str, str] = {"RASSED_DATABASE_URL": "DATABASE_URL", "RASSED_REDIS_URL":
    "REDIS_URL", "RASSED_AS_OF": "AS_OF"}` and `legacy_env_names(environ: Mapping[str, str]) ->
    list[tuple[str, str]]` returning `(legacy, neutral)` pairs where the legacy name is set and the
    neutral one is not. `get_settings()` (still `lru_cache`d) calls it on `os.environ` and, for each pair,
    `warnings.warn(f"{legacy} is deprecated, use {neutral}", DeprecationWarning, stacklevel=2)` and logs
    the same at warning level.
  - Update the module docstring: shared settings use standard names; product settings live in a
    namespaced class (`RASSED_` prefix for Rassed; Dalila adds `DalilaSettings` with `DALILA_` when it
    has settings).
  - `conftest.py:7`: `os.environ.setdefault("AS_OF", "2026-11-27")` replaces `RASSED_AS_OF`. Keep
    `RASSED_TENDER_SOURCE` (still the correct, namespaced name). Do not add fixtures (U7 does).
  - `scripts/or_demo.py:1,10`: `RASSED_AS_OF` becomes `AS_OF` in the docstring and the `setdefault`.
- **Tests** (`kernel/tests/test_config.py`). Isolation first: `Settings(_env_file=None)` does **not**
  reach the nested `RassedSettings` built by `default_factory`, which would still read `REPO_ROOT/.env`.
  So the file defines one fixture `isolated(monkeypatch)` that (a) deletes `DATABASE_URL`, `REDIS_URL`,
  `AS_OF` and every `RASSED_*` variable from the environment (`monkeypatch.delenv(..., raising=False)`;
  `conftest.py` sets some at import), and (b) sets `env_file` to `None` in both classes' config for the
  test's duration (`monkeypatch.setitem(Settings.model_config, "env_file", None)` and the same for
  `RassedSettings.model_config`). Every test below uses it, so no test reads the developer's `.env`.
  One more test proves the isolation: `test_isolation_ignores_dotenv` points both classes' `env_file`
  at a `tmp_path` file containing `RASSED_TENDER_SOURCE=json` and `AS_OF=2000-01-01`, checks those
  values are read, then applies the isolation and checks the defaults (`"db"`, `None`) come back.
  - `test_default_database_is_neutral` (the #71 regression test, fails before): parse
    `Settings(_env_file=None).database_url` with `sqlalchemy.engine.make_url`; `database == "afi"`,
    `username == "afi"`, and `"rassed"` does not appear in the URL.
  - `test_shared_settings_have_no_product_prefix` (fails before): `Settings.model_config` has no
    `env_prefix` (or it is empty); the set of `Settings.model_fields` is exactly
    `{"database_url", "redis_url", "as_of", "rassed"}`.
  - `test_as_of_reads_the_neutral_name` (fails before): `AS_OF=2026-01-02` gives
    `as_of == date(2026, 1, 2)` and `today()` returns it; `AS_OF=""` gives `None` (boundary).
  - `test_legacy_names_still_work`: `RASSED_AS_OF`, `RASSED_DATABASE_URL`, `RASSED_REDIS_URL` alone are
    read; with both legacy and neutral set, the neutral value wins.
  - `test_legacy_names_warn`: `legacy_env_names({"RASSED_AS_OF": "x"}) == [("RASSED_AS_OF", "AS_OF")]`;
    with `{"RASSED_AS_OF": "x", "AS_OF": "y"}` it is empty; `get_settings.cache_clear()` then
    `get_settings()` under `pytest.warns(DeprecationWarning, match="AS_OF")` with only `RASSED_AS_OF`
    set; clear the cache again in a `finally`.
  - `test_product_settings_are_namespaced`: `RASSED_TENDER_SOURCE=json` gives
    `Settings(_env_file=None).rassed.tender_source == "json"` and the forwarding property agrees;
    `RassedSettings.model_config["env_prefix"] == "RASSED_"`.
  - Keep and adapt the two existing tests: `test_paths_resolve_from_repo_root` builds
    `RassedSettings(data_dir=..., rules_file=..., _env_file=None)` and asserts the same paths, and
    `Settings(as_of=...)` for `today()`; `test_shared_env_names_and_driver` uses `AS_OF=""`.
- **Done when:** `pytest kernel -rs` and `pytest -rs` are green (the whole suite still passes through
  the forwarding properties) and `lint-imports` passes.

### U2: Alembic dependency and a temporary-database helper

- **Module:** `platform/kernel` (test support), `platform/pyproject.toml`
- **Depends on:** none
- **Files:** `platform/pyproject.toml`, `platform/kernel/testing.py` (new),
  `platform/kernel/tests/test_testing.py` (new)
- **Change:**
  - `pyproject.toml`: add `"alembic>=1.16"` to the runtime dependencies (it runs in the `migrate`
    service; 1.16 is the floor because U4 relies on its `path_separator` option). Nothing else in this
    file changes.
  - `kernel/testing.py` (pure SQLAlchemy, no pytest import). Module docstring: test support for
    integration tests; the temporary database is the only database a destructive test may touch, and
    every guard below exists so a test can never reach the configured database, which holds recorded
    lifecycle events that cannot be re-imported.
    The guard is by **identity, never by name pattern** (final-round order). Contents:
    - `class NotATemporaryDatabase(RuntimeError)`.
    - `_CREATED: set[str]`, a module-level, in-process registry of the exact names of databases this
      process created, protected by a `threading.Lock`. `registered() -> frozenset[str]` returns a copy
      (for tests). Nothing outside this module adds to it.
    - `effective_database_name(url: str) -> str`: connects with the URL (`NullPool`), returns
      `SELECT current_database()`, disposes of the engine. Read-only. This is the only way the code or a
      test may learn which database a URL reaches; the URL's parsed path is never used for that,
      because `?dbname=` and similar override it.
    - `temporary_url(base_url: str, name: str) -> str` (pure function, the redirect defence): **rebuild**
      the URL from its components with `URL.create(drivername, username, password, host, port,
      database=name, query=kept)` where `kept` holds only the allow-listed query parameters `sslmode`,
      `sslrootcert`, `sslcert`, `sslkey`, `connect_timeout`, `application_name`. Every other parameter is
      dropped, in particular `dbname`, `database`, `host`, `hostaddr`, `port`, `service`,
      `servicefile`, `options`, `target_session_attrs`. Render with
      `render_as_string(hide_password=False)`. This is a convenience, not the safety: the guard below
      is.
    - `create_database(admin_engine: Engine, name: str) -> None`: runs a plain
      `CREATE DATABASE "<name>"` (never `IF NOT EXISTS`, never a reuse of an existing database) on an
      `AUTOCOMMIT` connection; only after it succeeds, adds `name` to `_CREATED`. If the database already
      exists, PostgreSQL raises (`DuplicateDatabase`), the error propagates and the registry is
      unchanged, so a registry entry always denotes a database this process created. `name` is validated
      against `^[a-z][a-z0-9_]{0,62}$`.
    - `require_temporary(connection) -> str`: runs `SELECT current_database()` on that connection and
      returns the name only if it is **in `_CREATED`**; otherwise raises `NotATemporaryDatabase` naming
      it. No prefix or pattern check exists anywhere.
    - `guarded_engine(url: str) -> Engine`: `create_engine(url, poolclass=NullPool)` plus a
      `@event.listens_for(engine, "connect")` hook that runs the same registry check on every new DBAPI
      connection (through a cursor) and raises `NotATemporaryDatabase` before the connection is handed
      out. Every destructive call in tests (downgrade, adapter `replace_all` which deletes rows, any
      `DROP`/`DELETE`/`ALTER`) runs through an engine from this function, so the check is on the very
      connection that would do the damage, whatever the URL says.
    - `@contextmanager def temporary_database(base_url: str | None = None) -> Iterator[str]`: takes
      `base_url` or `get_settings().database_url`; builds a fresh random name
      `afi_test_<32 hex chars of uuid4>` (the prefix is only for people reading `\l`; the guard ignores
      it); calls `create_database` through an `AUTOCOMMIT` `NullPool` admin engine on the base URL; yields
      `temporary_url(base_url, name)`; in `finally`, if `name` is in `_CREATED`, runs
      `DROP DATABASE "<name>" WITH (FORCE)` on the admin engine, removes it from `_CREATED`, and disposes
      of the engine. It never drops any other name.
    - `@contextmanager def unregistered_database(base_url: str | None = None) -> Iterator[str]`
      (for refusal tests only, documented as such): creates a database named
      `afi_test_<32 hex chars>` with a raw `CREATE DATABASE` that does **not** register it, yields a
      `temporary_url` to it, and drops it in `finally` with the raw admin connection (it created it, so
      dropping it is safe). It stands in for "a database we must not touch" without ever pointing a
      destructive call at the configured database.
- **Tests** (`kernel/tests/test_testing.py`). No test in this file, or anywhere in the plan, runs a
  destructive call against the configured URL, including tests that prove a refusal; the configured
  database is only ever read (`effective_database_name`) and used as the admin connection for `CREATE`
  and `DROP` of databases this process created.
  - Unit, no DB: `test_temporary_url_cannot_be_redirected`, parametrised over base URLs carrying
    `?dbname=afi`, `?database=afi`, `?host=elsewhere`, `?hostaddr=10.0.0.1`, `?port=1`,
    `?service=prod`, `?options=-csearch_path%3Dx`, and a mix of these with `sslmode=require`: the result
    of `temporary_url(base, "afi_test_x")` has `database == "afi_test_x"`, none of the dropped keys in
    `make_url(result).query`, the same host/port/user as the base, and keeps `sslmode` when given.
  - Integration (`@pytest.mark.integration`, skip with the existing
    `if not db_available(): pytest.skip(...)` pattern):
    - `test_dbname_query_parameter_does_not_redirect` (the `/afi?dbname=<other>` case): inside
      `unregistered_database()` as `other`, build base = configured URL with
      `?dbname=<other's name>`; `effective_database_name(base)` is `other` (shows the override is
      real); inside `temporary_database(base)`, `effective_database_name(yielded URL)` is the new
      temporary name, neither `other` nor the configured database's effective name.
    - `test_guard_refuses_unregistered_database_with_the_old_prefix`: inside `unregistered_database()`
      (its name starts with `afi_test_`), `guarded_engine(its url).connect()` raises
      `NotATemporaryDatabase`; `require_temporary` on a plain connection to it raises too.
    - `test_guard_reads_the_effective_name`: inside both `temporary_database()` (registered, `t`) and
      `unregistered_database()` (`u`), a URL whose **path** names `t` but whose `?dbname=` names `u`:
      `guarded_engine` on it refuses (the effective database is `u`), proving the parsed path is never
      trusted.
    - `test_guarded_destructive_calls_leave_an_unregistered_database_unchanged`: inside
      `unregistered_database()`, create one table and one row with a raw connection; a guarded
      `DROP TABLE` and a guarded `DELETE` both raise `NotATemporaryDatabase`; the table and the row are
      still there afterwards.
    - `test_second_create_of_the_same_name_fails`: inside `temporary_database()` with name `t`,
      `create_database(admin_engine, t)` raises (`ProgrammingError` wrapping `DuplicateDatabase`) and
      `registered()` is unchanged; likewise `create_database` on the name of an `unregistered_database()`
      raises and does **not** register it.
    - `test_guarded_engine_accepts_a_registered_database`: inside `temporary_database()`, a
      `guarded_engine` connects and `require_temporary` returns the name.
    - `test_temporary_database_is_empty_and_dropped`: inside the context, `information_schema.tables`
      has no row outside `pg_catalog`/`information_schema`; after the context, the name is no longer in
      `registered()` and `SELECT 1 FROM pg_database WHERE datname = :name` returns nothing.
    - `test_temporary_database_dropped_on_error`: an exception raised inside the context propagates and
      the database is still dropped and unregistered.
- **Done when:** `pytest kernel -rs` green (integration tests skip without PostgreSQL),
  `lint-imports` passes.

### U3: Compose, PostgreSQL image with PostGIS and pgvector, docs

- **Module:** infrastructure and docs (no Python)
- **Depends on:** none
- **Files:** `docker/postgres/Dockerfile` (new), `docker-compose.yml`, `.env.example`, `README.md`
- **Change:**
  - `docker/postgres/Dockerfile`:
    ```dockerfile
    FROM postgis/postgis:16-3.6
    RUN apt-get update \
     && apt-get install -y --no-install-recommends postgresql-16-pgvector \
     && rm -rf /var/lib/apt/lists/* \
     && rm -f /docker-entrypoint-initdb.d/10_postgis.sh
    ```
    with a comment: PostgreSQL 16 with PostGIS and pgvector made available; the base image's init script
    is removed because it would install `postgis`, `postgis_topology`, `fuzzystrmatch` and the tiger
    geocoder outside the migrations; `kernel_0001` creates the two extensions the platform uses.
    Leave `/usr/local/bin/update-postgis.sh` alone (it only runs when invoked).
  - `docker-compose.yml`:
    - `postgres`: replace `image: pgvector/pgvector:pg16` with `build: { context: docker/postgres }`
      and `image: afi-postgres:dev`; defaults `POSTGRES_DB: ${POSTGRES_DB:-afi}`,
      `POSTGRES_USER: ${POSTGRES_USER:-afi}`, `POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-afi_local}`;
      healthcheck `pg_isready -U ${POSTGRES_USER:-afi} -d ${POSTGRES_DB:-afi}`.
    - `x-platform` `DATABASE_URL` uses the same `afi` defaults.
    - New service `migrate`: merges `*platform`, `command: python -m kernel.migrations upgrade`,
      `restart: "no"`, no ports.
    - `api` and `worker`: `depends_on` must be written in full in each service, because the YAML merge
      key is shallow and a service-level `depends_on` replaces the anchor's: `postgres:
      {condition: service_healthy}`, `redis: {condition: service_started}`, `migrate: {condition:
      service_completed_successfully}`.
    - Run `docker compose config -q` to check the file parses (this reads the file only; it starts
      nothing).
  - `.env.example`: `POSTGRES_DB=afi`, `POSTGRES_USER=afi`, `DATABASE_URL=postgresql+psycopg://afi:change_me@localhost:5433/afi`;
    `AS_OF=2026-11-27` replaces `RASSED_AS_OF` under the shared section; the `RASSED_TENDER_SOURCE`,
    `RASSED_DATA_DIR`, `RASSED_RULES_FILE` lines move under a heading comment "Rassed (product settings,
    RASSED_ prefix)". Add a comment that `RASSED_DATABASE_URL`, `RASSED_REDIS_URL` and `RASSED_AS_OF`
    are still read but deprecated.
  - `README.md` (French):
    - line 42: "PostgreSQL (PostGIS + pgvector, image `docker/postgres`) + Redis + migrate + api + worker".
    - In the local run section, before `rassed import-afi`: `python -m kernel.migrations upgrade` (from
      `platform/`), with one line: it creates one schema per module and the extensions, and is
      re-runnable; `docker compose up` runs it through the `migrate` service. Mention
      `python -m kernel.migrations current` and `downgrade`.
    - Env table (`:172-176`): default URL `postgresql+psycopg://afi:afi_local@localhost:5433/afi`;
      `AS_OF` replaces `RASSED_AS_OF`; a note that `RASSED_DATABASE_URL`, `RASSED_REDIS_URL` and
      `RASSED_AS_OF` remain accepted but deprecated; the `RASSED_*` product rows stay.
    - A short "Base de données" subsection: one schema per module, named after the module; a module adds
      tables only as a migration in `platform/modules/<module>/migrations/` with ids `<module>_000N`; no
      module reads another module's schema (checked, within stated limits, by
      `app/tests/test_schema_isolation.py` and the integration tests); the database holds only what the
      migrations create (no hand-made tables, schemas or extensions), which an integration test checks.
    - Upgrade note for an existing local volume created with the old `rassed` defaults: keep it by
      setting `POSTGRES_DB=rassed`, `POSTGRES_USER=rassed`, `POSTGRES_PASSWORD=rassed_local` in `.env`
      (a `.env` copied from the old `.env.example` already has them). The new image reads the same
      PostgreSQL 16 volume, its init scripts do not run on a non-empty volume, and the baseline migration
      adopts the tables created by the old code. Collation note (Build amendments): the new image is
      Debian trixie, the old one bookworm, so the glibc collation version changes; after the first start
      on the new image, run the reindex and collation refresh given in Build amendments, verbatim. Warn explicitly: **do not delete the volume**
      (`docker compose down -v`) to switch names: `proc_contracts.lifecycle_events` holds the steps people
      recorded and confirmed, which exist only in the database; `rassed import-afi` restores lots and plan
      items, not those events. `down -v` appears in the README only inside this warning, never as a
      step to follow.
- **Tests:** none in pytest (no Python). Verified by `docker compose config -q` here and by the image
  test after the build (U7's integration tests run against this image).
- **Done when:** `docker compose config -q` exits 0 and the README commands match the code.

### U4: Migration runner and the kernel history

- **Module:** `platform/kernel`
- **Depends on:** U2 (Alembic installed; `kernel.testing.temporary_database`)
- **Files:** `platform/kernel/migrations/__init__.py` (new), `platform/kernel/migrations/__main__.py`
  (new), `platform/kernel/migrations/env.py` (new),
  `platform/kernel/migrations/versions/kernel_0001_extensions.py` (new),
  `platform/kernel/tests/test_migrations.py` (new). No `script.py.mako`: revisions are hand-written.
- **Change:**
  - `kernel/migrations/__init__.py`:
    - `@dataclass(frozen=True) class Owner: name: str; versions: Path`.
    - `MODULES_DIR = Path(__file__).resolve().parents[2] / "modules"`;
      `KERNEL_OWNER = Owner("kernel", Path(__file__).parent / "versions")`.
    - `owners(modules_dir: Path = MODULES_DIR) -> list[Owner]`: `KERNEL_OWNER` first, then every
      directory in `modules_dir` whose name does not start with `_` or `.`, that contains `contract.py`
      and a `migrations/` directory, sorted by name. Path-based only: never import `modules`.
    - `_config(owner, connection) -> alembic.config.Config`: `Config()` with
      `script_location=str(Path(__file__).parent)`, `path_separator="os"` (so `version_locations` is
      split only on `os.pathsep`, never on spaces or commas: a checkout under a path containing a space
      keeps its histories), `version_locations=str(owner.versions)`, `attributes["owner"]=owner.name`,
      `attributes["connection"]=connection`. Set the options with `set_main_option`; `%` in a path must
      be escaped as `%%` for Alembic's interpolation. A path containing `os.pathsep` (`:` on Linux)
      is refused with a clear `ValueError` rather than silently split.
    - Every public function takes `database_url: str | None = None, owners_: list[Owner] | None = None,
      *, engine: Engine | None = None`. With `engine` given it is used as is (tests pass a
      `kernel.testing.guarded_engine`, so every connection the runner opens is checked); otherwise one
      `NullPool` engine is built from the URL (default `get_settings().database_url`) and disposed of at
      the end.
    - `upgrade(...) -> None`: for each owner in order,
      `with engine.begin() as conn: command.upgrade(_config(owner, conn), "head")`.
    - `downgrade(...) -> None`: same, reverse order, target `"base"`. This is the operator command too, so
      it carries no test-only guard itself; tests always call it with a guarded engine.
    - `current(...) -> dict[str, str | None]`: owner name to the revision in
      `"<owner>".alembic_version`, `None` when the schema or table is absent (read with SQL, no Alembic
      command).
    - `heads(owners_=None) -> dict[str, str]`: owner to its head revision from
      `ScriptDirectory.from_config`; raises `ValueError` if an owner has more than one head.
    - `main(argv: list[str] | None = None) -> int`: `argparse` with subcommands `upgrade`, `downgrade`,
      `current` and an optional `--database-url` (default: `DATABASE_URL` through settings); prints one
      line per owner (`<owner> <revision>`); returns 0, or 1 with the error on stderr when a migration
      fails. Never print the URL (it carries a password).
  - `kernel/migrations/__main__.py`: `raise SystemExit(main())`.
  - `kernel/migrations/env.py`: reads `owner` and `connection` from `context.config.attributes`
    (offline mode is not supported: raise a clear error). On the connection: `SELECT
    pg_advisory_xact_lock(hashtext('afi_migrations'))`; `CREATE SCHEMA IF NOT EXISTS "<owner>"`;
    `SET LOCAL search_path TO "<owner>", public`; `context.configure(connection=conn,
    version_table_schema=owner, target_metadata=None, transactional_ddl=True)`; then
    `with context.begin_transaction(): context.run_migrations()`. The owner name is validated against
    `^[a-z][a-z0-9_]*$` before it is interpolated.
  - `versions/kernel_0001_extensions.py`: `revision = "kernel_0001"`, `down_revision = None`;
    upgrade: `CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public`, then the same for `postgis`;
    downgrade: `DROP EXTENSION IF EXISTS postgis` then `vector`, without `CASCADE` (a downgrade must not
    silently drop module columns that use them).
- **Tests** (`kernel/tests/test_migrations.py`):
  - Unit, no DB: `test_owners_discovery` builds a fake modules dir under `tmp_path` with `alpha/`
    (contract.py + migrations/), `beta/` (contract.py, no migrations), `_private/` (contract.py +
    migrations/), `gamma/` (migrations/ but no contract.py): result is `["kernel", "alpha"]` in that
    order. `test_owner_names_are_validated`: a name with a quote or uppercase is rejected.
    `test_kernel_history_has_one_head`: `heads([KERNEL_OWNER]) == {"kernel": "kernel_0001"}`.
    `test_owner_path_with_space`: copy `kernel_0001_extensions.py` into
    `tmp_path / "dir with space, and comma" / "versions"`; `heads([Owner("kernel", that_dir)])` finds
    `kernel_0001` (fails if the path were split on spaces or commas).
    `test_owner_path_with_pathsep_is_refused`: a versions path containing `os.pathsep` raises
    `ValueError`.
  - Integration (`@pytest.mark.integration`, skip without `db_available()`), all inside
    `temporary_database()`, all through `engine=guarded_engine(url)` (so a redirected URL would fail
    closed), and with `owners_=[KERNEL_OWNER]` so this unit does not depend on module migrations
    written in the same wave:
    - `test_kernel_upgrade_on_empty_database`: schema `kernel` exists, `kernel.alembic_version` holds
      `kernel_0001`, `pg_extension` lists `vector` and `postgis`, both in namespace `public`.
    - `test_upgrade_is_idempotent`: a second `upgrade` changes nothing and does not fail.
    - `test_downgrade_then_upgrade`: `downgrade` leaves `current() == {"kernel": None}` and no
      `vector`/`postgis` extension; `upgrade` again restores them.
    - `test_cli_current`: `main(["current", "--database-url", url])` returns 0 and prints `kernel`
      (read-only, so no guard is needed).
    - `test_guarded_downgrade_refuses_an_unregistered_database`: inside `unregistered_database()`,
      upgrade it with a **plain** engine (it is a throwaway this test created; upgrade only adds), then
      `downgrade(engine=guarded_engine(its url), owners_=[KERNEL_OWNER])` raises
      `NotATemporaryDatabase`, and afterwards `current()` still reports `kernel_0001` and both extensions
      are still installed. (No test ever points `downgrade` at the configured URL.)
- **Done when:** `pytest kernel -rs` green, `lint-imports` passes (kernel still imports no module).

### U5a: proc_contracts baseline migration

- **Module:** `platform/modules/proc_contracts` (a new migrations folder only)
- **Depends on:** U2 (Alembic installed)
- **Files:** `platform/modules/proc_contracts/migrations/proc_contracts_0001_baseline.py` (new)
- **Change:**
  - `migrations/proc_contracts_0001_baseline.py`: `revision = "proc_contracts_0001"`,
    `down_revision = None`, `SCHEMA = "proc_contracts"` (a literal, not imported: a migration is frozen
    history). Copy the three `Table` definitions from `adapters/sql.py:13-65` verbatim (same column
    names, types including `JSON().with_variant(JSONB(), "postgresql")`, nullability, `index=True`,
    primary keys, `autoincrement`) into a local `metadata = sa.MetaData(schema=SCHEMA)`. Python-side
    `default=` arguments may be dropped since they emit no DDL. `upgrade()`:
    `metadata.create_all(op.get_bind(), checkfirst=True)`. `downgrade()`:
    `metadata.drop_all(op.get_bind(), checkfirst=True)`. A docstring says the definitions are a frozen
    copy and that later changes to the adapter need a new `proc_contracts_000N` migration.
- **Tests:** the file is data for the runner. Its behaviour is tested in wave 3 by U7
  (`test_baseline_matches_adapter_tables`, `test_baseline_adopts_runtime_created_tables`) and U8
  (root revision). In-wave check: `python -m py_compile` on the file.
- **Done when:** the file compiles; `pytest -rs` and `lint-imports` still pass (nothing else changes
  in this wave for `proc_contracts`, so the existing suite is unaffected).

### U5b: No runtime table creation; SQL tests on temporary databases only

- **Module:** `platform/modules/proc_contracts` (adapters and tests only; `contract.py` and
  `service.py`, which PR #80 edits, are not touched)
- **Depends on:** U2 (`kernel.testing`), U4 (runner), U5a, U6a, U6b (every history, since the tests run
  a full `upgrade`)
- **Files:** `platform/modules/proc_contracts/adapters/sql.py`,
  `platform/modules/proc_contracts/tests/test_runtime_tables.py` (new),
  `platform/modules/proc_contracts/tests/test_sql.py`
- **Why wave 3:** removing runtime creation from the adapter breaks the existing `test_sql.py` round
  trips against an empty configured database until they migrate first. The adapter change and the
  conversion of those tests ship in the same unit, so no wave gate sees one without the other.
- **Change:**
  - `adapters/sql.py`: delete `SqlRepository.create()` and its three calls (`:77`, `:99`, `:112`);
    remove the `ensure_schema` import. Add `class SchemaNotMigrated(RuntimeError)` and a context
    manager `_migrated()` that converts `sqlalchemy.exc.ProgrammingError` whose `.orig` is a
    `psycopg.errors.UndefinedTable` into `SchemaNotMigrated("schema proc_contracts is not migrated: run
    python -m kernel.migrations upgrade")` (chained). Wrap the database calls of `replace_all`,
    `list_lots`, `list_plan`, `apply_event`, `list_events` in it. Behaviour on a migrated database is
    unchanged.
  - `tests/test_sql.py`: today both tests write to the configured database:
    `test_sql_round_trip_matches_json` replaces all lots through `SqlRepository().replace_all`, and
    `test_sql_record_event_round_trip` records an event and then deletes `lifecycle_events` rows where
    `recorded_by == "pytest"` (`:46-47`). Keep both tests, their markers (`afi_data`, `integration`),
    their `db_available()` skip and their assertions, but run each inside `temporary_database()` with
    `engine = guarded_engine(url)`, `kernel.migrations.upgrade(engine=engine)` first, and
    `SqlRepository(engine)` everywhere a repository is used. The cleanup delete now only ever runs on
    the registered temporary database (and is redundant, since that database is dropped). No call in
    the file may reach the configured database: no `SqlRepository()` without an engine, no
    `get_engine()`.
- **Tests** (`tests/test_runtime_tables.py`, `@pytest.mark.integration`, skip without `db_available()`,
  **no** `afi_data` marker: lots come from `tests/helpers.py`, whose `lot(n, status, ...)` requires both
  arguments, e.g. `lot(1, get_args(TenderStatus)[0], opening=-10)` with `TenderStatus` from
  `modules.proc_contracts.contract`, so the test does not hard-code a status that PR #80 might rename):
  - `test_adapter_does_not_create_tables` (the #70 regression test, fails before because `create_all`
    ran): in `temporary_database()`, with `engine = guarded_engine(url)` (never a plain
    `create_engine`: `replace_all` deletes rows), `SqlRepository(engine).replace_all([that lot], [])`
    raises `SchemaNotMigrated`; afterwards `sqlalchemy.inspect(engine).get_table_names(schema=
    "proc_contracts")` is empty and the schema itself does not exist.
  - `test_reads_on_unmigrated_database_raise_schema_not_migrated`: `list_lots()`, `list_plan()`,
    `list_events()` each raise `SchemaNotMigrated`.
  - `test_no_runtime_ddl_in_adapter` (unit, no DB): the source of `adapters/sql.py` contains neither
    `create_all` nor `ensure_schema` (cheap guard against reintroduction).
  - `test_sql_round_trip_matches_json`, `test_sql_record_event_round_trip` (converted, `afi_data`):
    pass in the image test with AFI data present, skip without it, as today.
- **Done when:** `pytest modules/proc_contracts -rs` green, `lint-imports` passes.

### U6a and U6b: Root revisions for the twelve other modules

Two units with the same template, split to stay near the file budget. New files only; none of these
paths is touched by PR #80 or PR #81.

- **Module:** U6a: `audit`, `guards`, `identity`, `inference`, `insights`, `language`. U6b:
  `proc_importers`, `proc_legal`, `proc_or`, `proc_rules`, `retrieval`, `voice`.
- **Depends on:** U2 (Alembic installed). Neither depends on U5a or on the other: each writes only its
  six files, and the "every module has a root revision" test lives in U8 (wave 3).
- **Files** (all new): `platform/modules/<m>/migrations/<m>_0001_schema.py` for each `<m>` of the unit.
- **Change:** each file: docstring "Root revision of the `<m>` schema; tables are added by the issue that
  implements the module, as `<m>_0002` and later."; `revision = "<m>_0001"`, `down_revision = None`,
  `branch_labels = None`, `depends_on = None`, `SCHEMA = "<m>"`; `upgrade()` runs
  `op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')` (already done by `env.py`, kept so the
  revision states what it owns); `downgrade()` does nothing (the schema holds the version table).
- **Tests:** these files are data for the runner; their behaviour is tested in wave 3 by U8
  (`test_every_module_has_one_root_revision`, static) and U7 (`test_upgrade_builds_every_schema_on_empty_database`,
  integration). In-wave check: `python -m py_compile` on each new file.
- **Done when:** the six files compile; `pytest -rs` and `lint-imports` still pass.

### U7: Full upgrade on an empty database, schema isolation at runtime, test fixture

- **Module:** `platform/kernel` tests, `platform/conftest.py`, and one new test file in
  `platform/modules/proc_contracts/tests/`
- **Depends on:** U1 (conftest edited there), U4 (runner), U5a, U6a and U6b (module histories)
- **Files:** `platform/kernel/tests/test_migrations_all.py` (new), `platform/conftest.py`,
  `platform/modules/proc_contracts/tests/test_baseline_migration.py` (new)
- **Change:**
  - `conftest.py`: add an autouse fixture `_migrated_database(request)`: if the test has the
    `integration` marker and `kernel.db.db_available()` is true, run `kernel.migrations.upgrade()` once
    per session (module-level flag), so the remaining integration test against the configured database
    (`proc_importers/tests/test_importers.py`) finds its tables. `upgrade` only adds; it never drops. Import `kernel` inside the fixture so
    collection does not need a database. Tests that use `temporary_database()` are unaffected.
  - `kernel/tests/test_migrations_all.py` (all `@pytest.mark.integration`, skip without
    `db_available()`; reads modules only through SQL and paths). Every test that migrates, downgrades or
    writes does so inside `temporary_database()` through `engine=guarded_engine(url)`; the only test
    touching the configured database (`test_configured_database_matches_migrations`) is read-only.
    - A module docstring stating what the runtime checks cannot catch (copied from the Approach's
      "cannot catch" paragraph): they inspect catalogue objects, so a query that reads another schema at
      runtime is invisible to them. It also states the safety rule: destructive calls only through a
      guarded engine on a temporary database.
    - `EXPECTED_RELATIONS: dict[str, set[str]]`, the explicit inventory the migrations must produce,
      as a literal in the test file: `"kernel": {"alembic_version"}`, `"proc_contracts":
      {"alembic_version", "tender_lots", "plan_items", "lifecycle_events"}`, every other owner from
      `owners()`: `{"alembic_version"}` (built from the owner list, so a new module needs no edit until it
      adds a table), and `"public": set()`. Relations that belong to an extension (a `pg_depend` row
      with `deptype = 'e'` on the relation: PostGIS's `spatial_ref_sys`, `geometry_columns`,
      `geography_columns`) are excluded from the inventory everywhere, because `kernel_0001` creates
      them by creating the extension. A comment says: a migration that adds a table,
      view or materialised view adds its name here in the same change. This is the spec for "no stray
      tables": an unmigrated `identity.stray` fails it.
    - Read-only check functions, each returning a list of human-readable violations (empty when clean),
      so a test can call one of them in isolation: `schema_differences(conn)` (item 1),
      `extension_differences(conn)` (item 2), `inventory_differences(conn, expected=EXPECTED_RELATIONS)`
      (item 3), `cross_schema_foreign_keys(conn)` (item 4), `cross_schema_views(conn)` (item 5),
      `revision_differences(engine)` (item 6). The shared helper
      `assert_database_matches_migrations(engine)` runs all six and fails listing every violation:
      1. the set of schemas outside `pg_catalog`, `information_schema`, `pg_toast*`, `pg_temp*` and
         `public` equals `{o.name for o in owners()}`;
      2. the set of extensions in `pg_extension` equals `{"plpgsql", "vector", "postgis"}`;
      3. for every schema in `EXPECTED_RELATIONS`, the relations of kind table, partitioned table, view,
         materialised view and foreign table (`pg_class.relkind in ('r','p','v','m','f')`), minus
         extension members, equal the expected set exactly (sequences and indexes are not inventoried:
         they belong to the tables); and no such relation exists in any other non-system schema;
      4. no foreign key crosses schemas (`pg_constraint` with `contype = 'f'`, namespaces of `conrelid`
         and `confrelid` differ: no row);
      5. no view reads another schema: from `pg_depend` / `pg_rewrite` (or
         `information_schema.view_table_usage`), no view in an owner schema or in `public` depends on a
         relation in a different owner schema or in `public`; dependencies on `pg_catalog` and
         `information_schema` are ignored, and so are extension-member views (PostGIS's catalogue views
         read `pg_catalog`, which is expected);
      6. `current(engine=engine) == heads()`.
    - Negative tests, one per check, each on its own temporary database after `upgrade`, all writes
      through the guarded engine. Each violation is built so that **only** the check under test can
      catch it, so deleting that check makes its test fail:
      - `test_inventory_check_catches_a_stray_table` (item 3): `CREATE TABLE identity.stray (id int)`;
        `inventory_differences` names `identity.stray`; the other five functions return nothing.
      - `test_foreign_key_check_catches_a_cross_schema_key` (item 4): no new relation is created. Add a
        constraint to an existing, inventoried table: `ALTER TABLE proc_contracts.lifecycle_events ADD
        CONSTRAINT stray_fk FOREIGN KEY (lot_id) REFERENCES kernel.alembic_version (version_num)` (both
        `varchar`, the referenced column is a primary key, the table is empty). Assert
        `inventory_differences(conn)` is empty (the relation set is unchanged) and
        `cross_schema_foreign_keys(conn)` names `stray_fk`.
      - `test_view_check_catches_a_cross_schema_view` (item 5): `CREATE VIEW audit.reads_contracts AS
        SELECT id FROM proc_contracts.tender_lots`; call `inventory_differences(conn, expected=
        EXPECTED_RELATIONS | {"audit": EXPECTED_RELATIONS["audit"] | {"reads_contracts"}})` and assert
        it is empty (the view is declared, so the inventory accepts it); assert
        `cross_schema_views(conn)` names `audit.reads_contracts`. A same-schema view
        (`CREATE VIEW proc_contracts.v AS SELECT id FROM proc_contracts.tender_lots`) is not reported
        (boundary).
    - `test_command_upgrades_empty_database` (the Done when, as invoked, per ruling 1): in
      `temporary_database()`, run `subprocess.run([sys.executable, "-m", "kernel.migrations",
      "upgrade"], cwd=<platform dir>, env=os.environ | {"DATABASE_URL": url}, capture_output=True,
      timeout=300)`; exit code 0; then `assert_database_matches_migrations(guarded_engine(url))`. Then
      run the same command with `current`: exit 0 and one line per owner. Fails before (no
      `kernel.migrations` module). The subprocess only upgrades (non-destructive), and `url` comes from
      `temporary_url`, so it cannot be redirected.
    - `test_upgrade_builds_every_schema_on_empty_database`: the same through the `upgrade` function
      (keeps the failure readable when only the subprocess wiring breaks).
    - `test_configured_database_matches_migrations`: on the configured `DATABASE_URL` itself (the compose
      database in the image test, already migrated by the `migrate` service or the conftest fixture),
      `assert_database_matches_migrations` with a plain engine, **read-only** (the helper issues only
      `SELECT`s; this test never calls `upgrade`, `downgrade` or any write). It covers all six items,
      foreign keys and views included, on the compose database. This is the check that catches
      objects the PostgreSQL image creates outside the migrations (such as `postgis_topology` and the
      `topology`/`tiger` schemas); temporary databases cannot see them because they are created from
      `template1`. It fails (it does not skip) when it finds extra objects, and the failure lists them:
      the configured database is meant to hold only migrated objects, which the README's "Base de
      données" subsection states.
    - `test_full_round_trip`: with `engine=guarded_engine(url)`, `downgrade` then `upgrade` succeeds
      and the helper passes.
    - `test_upgrade_twice_is_a_no_op` (guarded engine).
    (The foreign-key and view checks are items 4 and 5 of the helper, so they run on every database
    the helper sees, the compose database included.)
  - `modules/proc_contracts/tests/test_baseline_migration.py` (all `@pytest.mark.integration`, skip
    without `db_available()`, each inside `temporary_database()` and every engine from
    `guarded_engine(url)` (these tests create tables, insert, `replace_all` and downgrade), no
    `afi_data`; lots from
    `tests/helpers.py` as `lot(1, get_args(TenderStatus)[0], opening=-10)`, since `lot()` requires `n` and
    `status`):
    - `test_baseline_matches_adapter_tables`: after `kernel.migrations.upgrade(url)`, for each table in
      `adapters.sql.metadata`, the column names, **types**, nullability, primary key columns and indexed
      columns reported by `sqlalchemy.inspect` equal those declared on the adapter's `Table`, and the
      database has no extra table in `proc_contracts` besides `alembic_version`. Types are compared as
      strings compiled with the PostgreSQL dialect (`col.type.compile(dialect=postgresql.dialect())`
      on both sides, the adapter's `JSON().with_variant(JSONB(), "postgresql")` resolving to `JSONB`),
      after one documented normalisation: `FLOAT` equals `DOUBLE PRECISION` (PostgreSQL stores `float`
      as `double precision`). Lengths are compared (`VARCHAR(16)` differs from `VARCHAR(32)`), as is
      `TIMESTAMP WITH` versus `WITHOUT TIME ZONE`. Add another normalisation only for a pure dialect
      alias, with a comment, never to hide a length or timezone difference. This is the drift guard: an
      adapter change without a new migration fails it. A second case proves the guard bites: a copy of
      one adapter table with one column's `String(16)` changed to `String(32)` is reported as different
      by the same comparison function.
    - `test_baseline_adopts_runtime_created_tables`: simulate an existing deployment with
      `ensure_schema(engine, "proc_contracts")` plus `adapters.sql.metadata.create_all(engine)` (what the
      old runtime code did) and insert one synthetic lot; then `kernel.migrations.upgrade(url)` succeeds,
      `current(url)["proc_contracts"] == "proc_contracts_0001"`, and the lot is still there.
    - `test_round_trip_after_migration`: after `upgrade`, `SqlRepository(engine).replace_all([that lot],
      [])` then `list_lots()` returns that lot; `apply_event`/`list_events` round-trip one event.
- **Done when:** `pytest -rs` green; in the image test (PostgreSQL up) these tests run and pass.

### U8: Static schema-isolation check

- **Module:** `platform/app/tests` (architecture tests)
- **Depends on:** U5a, U6a, U6b (it scans their migration files)
- **Files:** `platform/app/tests/test_schema_isolation.py` (new)
- **Change:** a module docstring that states what the check cannot catch (the Approach's "cannot catch"
  paragraph, nearly verbatim: variables or computed schema names, SQL assembled from pieces, SQL
  literals not starting with a listed keyword, files outside `platform/modules/`, runtime queries), and
  a checker `schema_violations(owner: str, source: str, module_names: set[str]) -> list[str]` defined in
  the test file (it parses with `ast`, imports nothing from `modules`), applied to every `.py` file under
  each `modules/<m>/` (including `adapters/`, `migrations/`, `tests/`).
  - **Skipped:** docstrings (the first statement of a module, class or function when it is a string
    constant). Comments are invisible to `ast` already. Other string literals are inspected only by the
    rules below; plain prose never matches them.
  - **A violation is**, for `other` in `module_names - {owner}`:
    - a `schema=` keyword argument whose value is the string literal `other`;
    - a module-level assignment `SCHEMA = "<literal>"` whose literal is not `owner`;
    - a string literal argument of a call named `ForeignKey` (attribute or bare name) that starts with
      `<other>.`;
    - an `ImportFrom` of the name `SCHEMA` from `modules.<other>.contract`;
    - an SQL string literal (it matches `(?is)^\s*(select|insert|update|delete|with|create|alter|drop)\b`)
      that contains a qualified name of another schema, matched by
      `(?i)(?<![\w.])"?<other>"?\."?[a-z_][a-z0-9_]*` (so `identity.users`, `"identity"."users"`; the
      comma-join `SELECT * FROM audit.entries a, identity.users u` is flagged through `identity.users`).
- **Tests:**
  - `test_checker_flags_cross_schema_access`: one synthetic source per rule flags a violation, owner
    `audit`: `'SELECT * FROM identity.users'`; `'select a.x from audit.entries a, identity.users u where
    a.user_id = u.id'` (comma join); `'INSERT INTO "identity"."users" VALUES (1)'`;
    `Table("x", m, schema="identity")`; `SCHEMA = "identity"`; `ForeignKey("identity.users.id")` and
    `sa.ForeignKey("identity.users.id")`; `from modules.identity.contract import SCHEMA`.
  - `test_checker_accepts_own_schema_and_prose` (no false positives): the same shapes naming `audit`
    itself; the existing docstring text `"""proc_importers public contract: load AFI files into
    proc_contracts."""` checked with owner `proc_importers` (regression case for the prose finding); the
    same sentence as an ordinary non-docstring string literal (not SQL, so not matched); a French
    sentence `"Mise à jour de identity. Voir la note."`; a task name such as `"language.detect"` in a
    non-SQL literal.
  - `test_checker_known_limits` documents the stated limits as executable facts: a schema passed
    through a variable (`s = "identity"; Table("x", m, schema=s)`) and an f-string query are **not**
    flagged (asserts an empty list), so a future reader sees the boundary instead of assuming coverage.
  - `test_no_module_reads_another_schema`: run over the real tree; no violation. No module names
    another schema today, so this test passes before and after the change. It is a guard for later
    changes; the checker tests above carry the fail-before evidence. Residual false-positive risk: a
    non-docstring literal that starts with an SQL verb in prose ("Update ...") and contains
    `<other module>.<word>` would be flagged; the remedy is rewording the literal, not widening the
    checker.
  - `test_every_module_has_one_root_revision` (moved here from U6 to remove the same-wave dependency):
    for every directory under `platform/modules/` (same rule as `app/tests/test_architecture.py:15-19`),
    `migrations/` exists, exactly one file in it assigns `down_revision = None`, that file's `revision`
    is `"<m>_0001"`, and every `SCHEMA` literal in the folder equals `<m>`. Read with `ast`, no import.
    Fails before (no folders).
- **Done when:** `pytest app -rs` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3 | No dependency. Disjoint files: U1 config/conftest/or_demo, U2 pyproject + kernel/testing, U3 compose/docker/.env.example/README. U2 adds Alembic; the session reinstalls before wave 2. |
| 2 | U4, U5a, U6a, U6b | All need Alembic (U2) and U4 needs `kernel.testing` (U2). Disjoint files: `kernel/migrations/` + `kernel/tests/test_migrations.py`; `proc_contracts/migrations/proc_contracts_0001_baseline.py`; six module `migrations/` files each for U6a and U6b. No runtime code changes in this wave outside `kernel/migrations`, so every existing test behaves as before (the adapter still creates its tables until U5b). U4's integration tests use only the kernel owner; U5a, U6a, U6b have no test of their own in this wave (theirs are in U7 and U8). |
| 3 | U5b, U7, U8 | U5b needs U2, U4, U5a, U6a, U6b; U7 needs U1 (conftest), U4, U5a, U6a, U6b; U8 needs U5a, U6a, U6b. Disjoint files: `proc_contracts/adapters/sql.py` + `proc_contracts/tests/test_runtime_tables.py` + `proc_contracts/tests/test_sql.py`; `kernel/tests/test_migrations_all.py` + `conftest.py` + `proc_contracts/tests/test_baseline_migration.py`; `app/tests/test_schema_isolation.py`. The adapter stops creating tables in the same unit that moves `test_sql.py` to migrated temporary databases, and in the same wave as the conftest fixture that migrates the configured database for `test_importers.py`, so the wave-3 gate is the first to see the change and sees it whole. |

## Test strategy

The spec is this plan's Approach and the issue's Done when; each behaviour has a test written against
it, not against the implementation:

| Behaviour (spec) | Test | Fails before the change because |
| --- | --- | --- |
| Shared settings and DB have neutral names (#71) | `test_default_database_is_neutral`, `test_shared_settings_have_no_product_prefix`, `test_as_of_reads_the_neutral_name` | default URL names `rassed`; class prefix is `RASSED_`; `AS_OF` is ignored |
| Product settings namespaced, old names still work | `test_product_settings_are_namespaced`, `test_legacy_names_still_work`, `test_legacy_names_warn` | no `rassed` namespace; no warning |
| Tables are not created at runtime (#70) | `test_adapter_does_not_create_tables`, `test_reads_on_unmigrated_database_raise_schema_not_migrated` | `create_all` ran on write |
| `python -m kernel.migrations upgrade` builds every schema on an empty DB (#3 Done when, ruling 1) | `test_command_upgrades_empty_database` (subprocess, as invoked), `test_upgrade_builds_every_schema_on_empty_database` | no `kernel.migrations` module |
| Extensions present, nothing created outside migrations | `test_kernel_upgrade_on_empty_database`, `test_configured_database_matches_migrations` (compose DB) | no `CREATE EXTENSION`; the PostGIS image's init script would add `postgis_topology` and the tiger schemas |
| One history per module, each with a root revision | `test_every_module_has_one_root_revision` (U8), `test_owners_discovery`, `test_kernel_history_has_one_head` | no folders |
| No module joins across schemas, within stated limits (ruling 2) | `test_no_module_reads_another_schema`, `test_checker_flags_cross_schema_access`, `test_checker_accepts_own_schema_and_prose`, `test_checker_known_limits` (static); `assert_database_matches_migrations` items 4 and 5 on temporary and compose databases, `test_inventory_check_catches_a_stray_table` (runtime) | checker does not exist |
| No stray relations | `assert_database_matches_migrations` item 3 against `EXPECTED_RELATIONS`, `test_inventory_check_catches_a_stray_table` | no inventory |
| Tests can never touch the configured database destructively (round 2 and final rulings) | `test_temporary_url_cannot_be_redirected` (incl. `?dbname=`), `test_dbname_query_parameter_does_not_redirect` (`/afi?dbname=<other>`), `test_guard_refuses_unregistered_database_with_the_old_prefix`, `test_guard_reads_the_effective_name`, `test_guarded_destructive_calls_leave_an_unregistered_database_unchanged`, `test_second_create_of_the_same_name_fails`, `test_guarded_downgrade_refuses_an_unregistered_database` | no helper exists; `.set(database=...)` would keep `?dbname=`; a prefix guard would admit a configured database reached through `?dbname=afi_test_...` |
| Each runtime isolation check bites on its own | `test_inventory_check_catches_a_stray_table`, `test_foreign_key_check_catches_a_cross_schema_key`, `test_view_check_catches_a_cross_schema_view` | checks do not exist |
| Baseline adopts runtime-created tables and matches the adapter | `test_baseline_adopts_runtime_created_tables`, `test_baseline_matches_adapter_tables`, `test_round_trip_after_migration` (U7) | no baseline exists |

Commands, from `platform/`: `lint-imports`, `pytest -rs`. In GitHub CI there is no PostgreSQL, so every
`integration` test skips there (unchanged); the static checks (U1, U4 unit tests, U5b's source guard,
U8) run in CI.
The integration tests run in the image-test stage, where compose (from this branch) starts the new
PostgreSQL image, the `migrate` service runs, and `DATABASE_URL` points at a superuser able to create
temporary databases and extensions. `afi_data` tests still skip without AFI files; none of the new tests
needs AFI data.

The baseline's own tests need the runner (U4) and the baseline (U5a), which are written in the same
wave, so they sit in U7's `modules/proc_contracts/tests/test_baseline_migration.py`. They live under
`proc_contracts` because they import the adapter's `metadata` (a module may import the kernel; the
kernel's tests may not import a module).

What cannot be covered deterministically in pytest: that the new PostgreSQL image builds (covered by the
image-test build), and that an existing local volume upgrades cleanly (documented in README; covered in
part by the adoption test).

## Edge cases

- **Empty database**: every schema, both extensions and the three `proc_contracts` tables created by
  one command (U7).
- **Database whose tables were created by the old runtime code** (any existing deployment): baseline
  uses `checkfirst`, so no "relation already exists" error and no manual stamp (U7 adoption test).
- **Second run**: `upgrade` is idempotent (U4, U7).
- **Two processes migrating at once** (`migrate` service plus a developer, or a future second
  replica): the transaction-scoped advisory lock serialises them.
- **Owner with no `migrations/` folder or no `contract.py`, or a `_private` folder**: not an owner
  (U4 discovery test). A new module added later without a `migrations/` folder fails U8's
  `test_every_module_has_one_root_revision`, which is the intended prompt to add its root revision.
- **Fresh compose volume on the PostGIS image**: the base image's init script is deleted, so the
  configured database holds only what the migrations create (U3; checked by
  `test_configured_database_matches_migrations`). An existing volume never runs init scripts.
- **Existing volume with recorded lifecycle events**: kept, never reset; the README forbids
  `down -v` as an upgrade path because those events cannot be re-imported (U3).
- **A developer's `.env`** with product or legacy names: settings tests are isolated from it through
  both classes' `env_file` (U1, `test_isolation_ignores_dotenv`).
- **Owner name with a quote or uppercase**: rejected before interpolation into SQL (U4).
- **`DATABASE_URL` carrying `?dbname=`, `?service=`, `?host=` or similar**: the temporary URL is
  rebuilt from components with an allow-list of query parameters, so the test connects to the
  temporary database; if anything still resolved elsewhere, the guarded engine refuses the connection
  (U2).
- **A database named like a temporary one but not created by this process** (an old `afi_test_...`
  leftover, or a configured database given such a name, possibly through `?dbname=`): the guard admits
  only names in the in-process registry, which only a successful plain `CREATE DATABASE` adds to, so it
  refuses (U2). A second `CREATE` of an existing name fails instead of reusing it (U2).
- **Checkout path with a space or comma**: `path_separator="os"` keeps it whole; a path containing
  `os.pathsep` is refused with a clear error (U4).
- **A table created by hand in a module schema**: fails the inventory check on the temporary and the
  compose databases (U7).
- **Legacy and neutral env names both set**: neutral wins, no warning (U1). Legacy only: works, warns.
  `AS_OF=""`: `None` (today).
- **Unmigrated database at runtime**: every SQL adapter method raises `SchemaNotMigrated` with the
  command to run, instead of an opaque undefined-table error or silent DDL (U5b).
- **Downgrade with extensions in use**: `DROP EXTENSION` without `CASCADE` fails loudly rather than
  dropping module columns; the round-trip test downgrades every module first, so it succeeds.
- **`search_path` set to the owner schema**: extensions are created with an explicit `WITH SCHEMA
  public`, so they never land in `kernel`.
- No thresholds, deadlines or penalty caps are involved in this change.

## Project rules

- **Numbers from code.** Not touched: no deadline, penalty, threshold or risk score is computed or
  changed. The `as_of` clock override keeps its behaviour under a neutral name.
- **Humans decide.** Not touched: no action path (award, approval, signature, notification, payment)
  changes. `record-step`'s confirmation in `app/cli.py` is untouched.
- **Data protection.** No model call is added. No fixture contains AFI data: new tests use
  `tests/helpers.py` synthetic lots and empty temporary databases. Nothing goes to `inference`.
- **Citations / languages.** Not touched (no legal statement, no screen). README stays in French; code
  and identifiers in English.
- **No API key in the repo.** Only local default credentials (`afi_local`) for the compose database, as
  today with `rassed_local`; real values stay in `.env`.
- **Module boundaries.** The kernel discovers module histories by path and never imports `modules`;
  migrations import only `alembic` and `sqlalchemy`; the static check (U8) and the runtime checks (U7)
  add "no module reads another module's schema" next to the existing import-linter contracts.

## Interaction surface

- **Settings readers** (unchanged thanks to forwarding properties): `proc_contracts/service.py:23,215`
  (`tender_source`), `:124,206` and `proc_or/service.py:70` (`today()`), `json_files.py:13`,
  `proc_importers/service.py:27-30,38`, `conftest.py:13` (`clean_dir`/`raw_dir`),
  `proc_rules/service.py:190`, `yaml_catalogue.py:51` (`rules_path`), `app/worker.py:11` (`redis_url`),
  `kernel/db.py:12` (`database_url`).
- **Env name writers**: `app/cli.py:10` keeps `RASSED_TENDER_SOURCE` (still valid);
  `json_files.py:24-25` error text and `proc_contracts/contract.py:131` docstring mention
  `RASSED_TENDER_SOURCE` (still valid, not edited); `conftest.py:7` and `scripts/or_demo.py:10` move to
  `AS_OF` (U1).
- **`SqlRepository` consumers**: `proc_contracts/service.py:22-32` (`repository()`, `replace_all()`),
  `proc_importers/service.py:31` (`run_import` through the contract), `app/cli.py:15-17,63-65`
  (`import-afi`), `app/worker.py:28` (daily alerts through `list_alerts`), the API routes in
  `proc_contracts/adapters/http.py` (through the service). All now require a migrated database; compose
  guarantees it through `migrate`; locally the README adds the command before `rassed import-afi`.
- **Existing DB tests**: `proc_contracts/tests/test_sql.py` (imports `lifecycle_events` from
  `adapters.sql`, still exported) moves to migrated temporary databases (U5b).
  `proc_importers/tests/test_importers.py:25` still uses the configured database and finds its tables
  through the conftest fixture (U7); see the residual in Risks.
- **Schema**: new schemas `kernel` and one per module; new `alembic_version` table in each; extensions
  `vector`, `postgis` in `public`; `proc_contracts` tables unchanged in shape.
- **Module boundaries**: no new cross-module import; `lint-imports` must pass after every wave. The
  kernel contract "depends on no module" holds because discovery is path-based.
- **Infrastructure**: `docker-compose.yml` (new `migrate` service, new postgres image, new defaults),
  the image-test script (builds every service with a `build:` section, so both `afi-platform:dev` and
  `afi-postgres:dev` from this checkout; `up -d` then runs `migrate` before `api`), `platform/Dockerfile` (no change: everything new lives under `kernel/` and `modules/`, which it
  already copies). GitHub CI (`tests.yml`): no change; integration tests keep skipping there.
- **Open PRs**: PR #80 edits `proc_contracts/contract.py`, `service.py`, `tests/test_alerts.py` and
  `proc_rules`/`proc_importers` files: none is touched here. PR #81 edits `kernel/data_levels.py` and the
  contract/service/tests of `inference`, `guards`, `identity`, `audit`: this plan only adds new files in
  those modules' `migrations/` folders.
- **Roles, events, screens**: none. Checked: no route, event or screen reads settings names or creates
  tables; the daily job reads alerts through the contract.

## Risks and open questions

- Decided (ruling 1 on #3): the Done when is delivered as `python -m kernel.migrations upgrade`, which
  runs Alembic `upgrade head` on every history, and is tested as invoked (`test_command_upgrades_empty_database`).
- Decided (ruling 2 on #3): "no module joins across schemas" is delivered as static and runtime checks
  with stated limits (Approach, and the docstrings of both test files); per-module database roles are
  out of scope.
- Non-blocking: the deleted init script is located by its current path in the `postgis/postgis`
  image (`/docker-entrypoint-initdb.d/10_postgis.sh`). If a later base tag renames it, `rm -f` is
  silent, but `test_configured_database_matches_migrations` fails in the image test and names the extra
  extensions and schemas.
- Non-blocking: `postgis/postgis` publishes `linux/amd64` images; on arm64 machines Docker emulates it
  (slower, works). If that matters, #17 can switch to a multi-arch base.
- Non-blocking: hosting (Railway) needs a PostgreSQL with both extensions available and a role allowed
  to create them; the `migrate` step fails loudly otherwise. To be checked by #17 / the deployment
  issue.
- Non-blocking follow-up: once PR #80 has merged, move the readers to `get_settings().rassed.*` and
  remove the forwarding properties from `Settings`. Not done here to avoid editing files PR #80 changes.
- Non-blocking: GitHub CI has no PostgreSQL service, so the new integration tests run only in the image
  test. Adding a CI service with this image belongs to #17 (CI image builds).
- Non-blocking, residual from the round-2 ruling: `proc_importers/tests/test_importers.py:25`
  (`test_import_afi_into_db`, `afi_data` and `integration`) still imports into the configured
  database. It replaces lots and plan items (re-importable from AFI files) and never deletes
  `lifecycle_events`, but it does overwrite lot statuses that recorded events updated. Moving it to a
  temporary database means editing a file open PR #80 changes, so it is a follow-up once PR #80 has
  merged; the decision-maker may instead rule that this plan takes it on, which would add the file to
  U5b. The other pre-existing configured-database test, `proc_contracts/tests/test_sql.py`, is moved to
  temporary databases by U5b.
- Open blocker issues: none (#3 lists no `Blocked by`).
- No `BLOCKING` question.

## Verification

1. Gates from `platform/`: `lint-imports`, `pytest -rs` after every wave.
2. Image test (`/dockerize-local`): the script runs `docker compose build` for every service with a
   `build:` section, so `afi-platform:dev` and `afi-postgres:dev` are both built from this checkout
   (no stale cached PostgreSQL image without PostGIS); `migrate`
   exits 0; `docker compose run --rm api python -m kernel.migrations current` lists `kernel` and the 13
   module owners at their `_0001` heads; `pytest -rs` inside the image runs the integration tests of U2,
   U4, U5b, U7 (not skipped), including `test_configured_database_matches_migrations` on the compose
   database, and they pass; `/health` answers as before. The image test uses its own compose project
   (`afi-<folder>`), so its volume is fresh and nobody's existing volume is touched.
3. Manual, on a fresh volume without touching an existing one: `docker compose -p afi-check up -d`
   (a separate project name gives a separate, empty volume); `psql` `\dn` shows one schema per module
   plus `kernel` and `public`, and no `topology` or `tiger`; `\dx` shows `plpgsql`, `vector`, `postgis`
   only. Then `docker compose -p afi-check down` (without `-v` is fine; removing that throwaway project's
   volume is also safe since it holds no recorded events). On the developer's own stack, with AFI data
   present, `rassed import-afi` then the API's watchlist works as before.
4. Regression signals after merge: a module adding a table without a migration (U5b's adapter guard,
   U7's baseline-vs-adapter test), a module referencing another schema (U8), `api` failing to start
   because `migrate` failed (compose `depends_on`).

## Out of scope

- Entity tables of stub modules (identity #7, audit #8, retrieval #10, insights #14, Dalila zones/lots/
  knowledge #25, stored alerts #47, legal corpus #48, full contract record #56): each adds
  `<module>_0002+` in its own history, per the scope ruling.
- Authentication and audit writes from #70 (only its migrations part is covered here).
- Per-module database roles and grants (a stronger isolation than the checks here); worth its own issue
  if wanted.
- Renaming the `rassed` CLI (`pyproject.toml:31-32`): it is the Rassed product's command, not shared
  naming.
- GitHub CI PostgreSQL service and image builds (#17).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, plus two rulings by the decision-maker recorded on #3.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** SOUND WITH FIXES

**Raised and fixed**

- *Same-wave dependency (audit blocker, red team major):* U6's test required a root revision for
  every module, including `proc_contracts`, which U5 writes in the same wave. The test moved to U8
  (wave 3) as `test_every_module_has_one_root_revision`; U6 now has no in-wave test reading another
  unit's output, and the waves table states which outputs each wave-2 test reads.
- *Static checker flags existing prose (audit major):* the regex matched `into proc_contracts.` in the
  docstring at `modules/proc_importers/contract.py:1`. The checker now skips docstrings and applies its
  qualified-name rule only to literals that start with an SQL verb. That docstring is a regression case
  in `test_checker_accepts_own_schema_and_prose`, together with a French sentence and a dotted task
  name.
- *Cross-schema joins and variables escape the checks (audit major, red team major):* handled per
  ruling 2. The SQL rule now flags any qualified name of another schema inside an SQL literal, which
  catches the audit's comma-join example. The remaining limits (variables, assembled SQL, runtime
  queries) are stated in the Approach and in both test modules' docstrings, and pinned by
  `test_checker_known_limits`. There is no attempt at completeness, and per-module roles stay out of
  scope.
- *PostGIS image creates objects outside migrations (audit major, red team major):* the base image's
  `10_postgis.sh` installs `postgis_topology`, `fuzzystrmatch` and the tiger geocoder in the configured
  database, and its dependent extension would block `DROP EXTENSION postgis`. U3's Dockerfile deletes
  that init script. `test_configured_database_matches_migrations` checks the compose database itself
  (extensions exactly `plpgsql`, `vector`, `postgis`; schemas exactly the owners plus `public`), which
  temporary databases cannot do.
- *Acceptance command untested (audit major):* handled per ruling 1.
  `test_command_upgrades_empty_database` runs `python -m kernel.migrations upgrade` and `current` in a
  subprocess against an empty temporary database, with `DATABASE_URL` set in the environment, as an
  operator would.
- *Drift test omitted types (audit minor):* types are now compared, compiled with the PostgreSQL dialect,
  with one stated normalisation (`FLOAT` equals `DOUBLE PRECISION`), lengths and timezone included. A
  negative case (`String(16)` changed to `String(32)`) shows the comparison catches it.
- *`lot()` needs `n` and `status` (audit minor):* every call site in the plan now passes both, taking
  the status from `get_args(TenderStatus)[0]` so the test does not hard-code a value PR #80 might change.
- *Units over the file budget (audit minor):* U4 drops `script.py.mako` (revisions are hand-written),
  which brings it to five files. U6 is split into U6a and U6b with six template files each, and its test
  file moved to U8.
- *README reset loses lifecycle events (red team major):* `docker compose down -v` is no longer
  suggested anywhere. The README keeps the existing volume through `.env` values and warns that
  `lifecycle_events` cannot be re-imported. The manual verification uses a separate compose project
  instead of deleting a volume.
- *Settings tests still read `.env` through the nested class (red team minor):* `_env_file=None` does
  not reach `default_factory=RassedSettings`. The tests now null `env_file` in both classes' config
  through a fixture, and `test_isolation_ignores_dotenv` proves the isolation.

**Raised and rejected:** none. Every finding was either fixed or resolved by a ruling.

**Could not be checked:** whether the init-script path and `postgresql-16-pgvector` package hold for
the `postgis/postgis:16-3.5` tag at build time (it did not hold: see Build amendments). Both are checked by the image build and by
`test_configured_database_matches_migrations` in the image test.

### Round 2

Codex `gpt-6.1-sol` at effort `max`, plus the decision-maker's ruling on the blocker and a pipeline
change.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** DO NOT IMPLEMENT (one blocker)

**Raised and fixed**

- *Temporary-database isolation can fail (red team blocker):* `make_url(...).set(database=...)` keeps
  a `?dbname=` query parameter, which psycopg honours, so a downgrade test could have reached the
  configured database and its recorded lifecycle events. Fixed with defence in depth, per the ruling:
  - (a) `temporary_url` rebuilds the URL from its components with an allow-list of query parameters
    (`sslmode`, `sslrootcert`, `sslcert`, `sslkey`, `connect_timeout`, `application_name`). It drops
    `dbname`, `database`, `host`, `hostaddr`, `port`, `service`, `servicefile`, `options` and the rest.
  - (b) `guarded_engine` checks `SELECT current_database()` on every new connection and refuses
    anything without the `afi_test_` prefix. Every downgrade, drop, delete and `replace_all` in the
    new tests goes through such an engine, and the runner takes an `engine=` argument for this.
    `temporary_database` also refuses a configured database whose own name has the prefix.
  - (c) Tests prove both: the parametrised URL test (including `?dbname=`), a live `?dbname=` test
    on PostgreSQL, the guarded engine refusing the configured database, a guarded downgrade refusing
    it with `current()` unchanged, and the refusal of a prefixed base.
  - The ruling covers every destructive test, so the pre-existing `proc_contracts/tests/test_sql.py`,
    which wrote to the configured database and deleted event rows there, moves to a temporary
    database (new U9, wave 3).
- *Stray tables pass the runtime guard (audit major, red team major):* the helper now compares an
  explicit `EXPECTED_RELATIONS` inventory per schema. It covers tables, views, materialised views,
  partitioned and foreign tables, excluding extension members. `test_inventory_check_catches_a_stray_table`
  shows that `identity.stray`, a cross-schema foreign key and a cross-schema view each fail it.
- *Compose database lacked the foreign-key and view checks (audit minor):* both are now items of the
  shared helper. `test_configured_database_matches_migrations` therefore runs them on the compose
  database, read-only.
- *Paths with spaces break history discovery (red team major):* `_config` sets
  `path_separator="os"`, so `version_locations` is split only on `os.pathsep`. A path containing
  `os.pathsep` is refused with a clear error. `test_owner_path_with_space` uses a directory named with
  a space and a comma. The Alembic floor rises to 1.16 for that option.
- *Inventory and view rules would misfire on PostGIS's own catalogue views (found while fixing the
  above):* `geometry_columns` and `geography_columns` sit in `public` and read `pg_catalog`. Extension
  members are excluded from the inventory, and view dependencies on `pg_catalog` and
  `information_schema` are ignored.
- *Image gate need not build PostgreSQL (audit major, red team minor):* resolved by the pipeline
  change, since the image-test script now builds every service with a `build:` section. The Current
  state, Interaction surface and Verification text now say so.

**Raised and rejected:** none.

**Residual, for the decision-maker:** `proc_importers/tests/test_importers.py` (an `afi_data` test)
still imports into the configured database. It touches only re-importable lots and plan items, never
`lifecycle_events`, but it does overwrite lot statuses. Moving it means editing a file that open PR #80
changes, so the plan leaves it as a follow-up (Risks). The decision-maker may instead rule that this
plan takes it on.

**Could not be checked:** the exact name of the Alembic separator option in the installed version
(`path_separator` from 1.16, `version_path_separator` before). `test_owner_path_with_space` fails if
the wrong option is set, so the implementer sees it at once.

### Round 3 (final)

Codex `gpt-6.1-sol` at effort `max`, plus the decision-maker's ordered fix for the blocker.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** DO NOT IMPLEMENT (one blocker)

**Raised and fixed**

- *Prefix guard accepts the configured database (red team blocker).* A configured URL such as
  `/afi?dbname=afi_test_persistent` parses as `afi` but connects to `afi_test_persistent`. That
  defeated both the base-name refusal and the prefix check, and the deliberate configured-database
  downgrade test could then have run against it. The prefix guard is **replaced**, as ordered, not
  patched:
  1. **Identity.** `temporary_database` creates a fresh random name and records that exact name in an
     in-process registry (`_CREATED`). `require_temporary` and the `guarded_engine` connect hook read
     `SELECT current_database()` and admit only names in the registry. No prefix or pattern check
     remains anywhere; the `afi_test_` prefix exists only for people reading `\l`.
  2. **Creation safety.** `create_database` runs a plain `CREATE DATABASE`, never `IF NOT EXISTS` and
     never a reuse, and registers the name only after it succeeds. An existing name raises and stays
     unregistered.
  3. **Effective names.** `effective_database_name(url)` connects and reads `current_database()`. It is
     the only way any code or test learns which database a URL reaches; the URL's parsed path is never
     used for that. The old "refuse a prefixed base name" logic, which trusted the parsed path, is
     removed.
  4. **No destructive call against the configured URL, ever.** The configured-database downgrade test
     and the configured-database guard test are removed. Refusal tests use `unregistered_database()`,
     a throwaway created with a raw `CREATE DATABASE` and not registered, as the stand-in for "a
     database we must not touch". They assert that a guarded downgrade, `DROP TABLE` and `DELETE` each
     raise and leave it unchanged.
  5. **Tests:** `test_dbname_query_parameter_does_not_redirect` (`/afi?dbname=<other>`),
     `test_guard_refuses_unregistered_database_with_the_old_prefix`,
     `test_guard_reads_the_effective_name` (path names a registered database, `?dbname=` an
     unregistered one: refused), `test_guarded_destructive_calls_leave_an_unregistered_database_unchanged`,
     `test_second_create_of_the_same_name_fails`, and
     `test_guarded_downgrade_refuses_an_unregistered_database` (U4).
- *FK and view tests could pass without those checks (audit major).* The negative cases used new
  relations, which the inventory check already rejects. The helper is now split into six check
  functions, and each negative test builds a violation that only its own check can see:
  - the cross-schema foreign key is added with `ALTER TABLE` to an existing, inventoried table, and the
    test asserts the inventory check is clean;
  - the cross-schema view is declared in an augmented expected inventory, and the test asserts the
    inventory check accepts it.
  Removing the foreign-key or view check therefore fails its test.
- *Wave-2 gate needed later migration setup (red team major).* U5 removed runtime table creation in
  wave 2, while the existing `test_sql.py` round trips only migrate in wave 3. U5 is split:
  - U5a (wave 2) is only the baseline migration file.
  - U5b (wave 3) ships the adapter change together with the conversion of `test_sql.py` to migrated,
    guarded temporary databases, which absorbs the former U9. It lands in the same wave as the conftest
    fixture that migrates the configured database for `test_importers.py`.
  - No wave gate now sees the adapter change without the test changes it requires.

**Raised and rejected:** none.

**Residual (unchanged, for the decision-maker):** `proc_importers/tests/test_importers.py`, an
`afi_data` test in a file open PR #80 edits, still imports lots and plan items into the configured
database. It never deletes `lifecycle_events`. It is a follow-up after PR #80 merges unless the
decision-maker rules otherwise.

### Build amendments

Wave 1, reported by the U3 implementer and judged by the planner. No audit round follows.

- **Base image `16-3.5` replaced by `postgis/postgis:16-3.6`. Accepted.** `16-3.5` is Debian bullseye;
  its PGDG apt repository returns 404, so `apt-get update` fails, and no `16-3.5-bookworm` tag exists.
  The implementer verified `16-3.6` (Debian 13 trixie):
  - it ships the same `10_postgis.sh`, which the Dockerfile still deletes;
  - `postgresql-16-pgvector` installs;
  - a fresh volume holds only `plpgsql` and the `public` schema before migrations;
  - `CREATE EXTENSION vector` and `CREATE EXTENSION postgis` both succeed (postgis 3.6.4, vector 0.8.7).

  Nothing in the tests depends on the PostGIS minor version.
- **Collation on existing volumes. Accepted; the README needs the note (U3's file, to be amended before
  wave 2 commits).** The old image (`pgvector/pgvector:pg16`) was Debian bookworm and the new one is
  trixie, so glibc differs. PostgreSQL 16 records the collation version per database and warns
  ("collation version mismatch") when it changes. B-tree indexes on text built under the old glibc
  (`tender_lots.id`, `lifecycle_events.lot_id`, the varchar primary keys) can then be silently
  misordered. A fresh volume is not affected. Add this paragraph to the README's upgrade note for
  existing volumes, right after the "do not delete the volume" warning, verbatim:

  > **Volume existant : reconstruire les index après le changement d'image.** L'image PostgreSQL passe
  > de Debian bookworm à Debian trixie ; la bibliothèque C, et donc l'ordre de tri du texte, change.
  > Après le premier `docker compose up` avec la nouvelle image, lancez une fois :
  >
  > ```bash
  > docker compose exec postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "REINDEX DATABASE;" -c "ALTER DATABASE \"$POSTGRES_DB\" REFRESH COLLATION VERSION;"'
  > ```
  >
  > Les données ne bougent pas ; seuls les index sont reconstruits. Un volume neuf n'est pas concerné.
  > Si PostgreSQL signale aussi « collation version mismatch » pour les bases `postgres` ou
  > `template1`, lancez `ALTER DATABASE postgres REFRESH COLLATION VERSION;` et
  > `ALTER DATABASE template1 REFRESH COLLATION VERSION;`.

  `REINDEX DATABASE` without a name is valid from PostgreSQL 16 and targets the database the session is
  connected to. Each `-c` runs outside a transaction block, which `REINDEX DATABASE` requires. Single
  quotes around the `sh -c` script keep `$POSTGRES_USER` and `$POSTGRES_DB` for the container's shell,
  where the old volume's values (for example `rassed`) are set through `.env`.
- **Waves 2 and 3: no change.**
  - No unit in those waves reads the image tag or the glibc version.
  - The image test builds the PostgreSQL image from this checkout, now `16-3.6`, on a fresh volume, so
    the collation note does not apply there.
  - `test_configured_database_matches_migrations` checks the extension set, not versions.
- **U2 observations. Noted, no change.**
  - `db_available()` uses the cached engine while `temporary_database()` reads settings at entry. Both
    come from the same `get_settings()`, so they agree unless settings change mid-session, which no
    test does.
  - When PostgreSQL is unreachable, each integration test's skip costs about 3 seconds (the
    `connect_timeout`). That is a local-run cost only, and the image test has a database. Caching the
    availability probe would change `kernel/db.py`, which is outside every unit; it can be a follow-up
    if the cost bothers anyone.
