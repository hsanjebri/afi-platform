# Database foundation: neutral settings, one schema per module, Alembic migrations

- **Issue:** #3 (folds in #71; covers the migrations part of #70)
- **Status:** Draft, revised after audit round 1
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
  checkout) runs `docker compose build api`, `up -d` (all services), then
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
`docker/postgres/Dockerfile` builds `FROM postgis/postgis:16-3.5` (Debian, PostgreSQL 16, PGDG apt
repository already configured) and installs `postgresql-16-pgvector`. Compose builds it as
`afi-postgres:dev`. Same PostgreSQL major version as today, so an existing data volume stays readable.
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
  migrations create (PostGIS's own `public.spatial_ref_sys` is the one allowed table in `public`).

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
  - `pyproject.toml`: add `"alembic>=1.13"` to the runtime dependencies (it runs in the `migrate`
    service). Nothing else in this file changes.
  - `kernel/testing.py`: `@contextmanager def temporary_database(base_url: str | None = None) ->
    Iterator[str]`. Takes `base_url` or `get_settings().database_url`; connects with an
    `AUTOCOMMIT` engine (`NullPool`); `CREATE DATABASE "afi_test_<8 hex chars from uuid4>"`; yields the
    URL with only the database name replaced (`make_url(...).set(database=name)`, rendered with
    `render_as_string(hide_password=False)`); in `finally`, `DROP DATABASE IF EXISTS "<name>" WITH
    (FORCE)` and dispose of the engine. Pure SQLAlchemy, no pytest import. Module docstring: used by
    integration tests to get an empty database; needs a role allowed to create databases.
- **Tests** (`kernel/tests/test_testing.py`, `@pytest.mark.integration`, skip with the existing
  `if not db_available(): pytest.skip(...)` pattern):
  - `test_temporary_database_is_empty_and_dropped`: inside the context, connecting to the yielded URL
    works and `information_schema.tables` has no row outside `pg_catalog`/`information_schema`; after
    the context, `SELECT 1 FROM pg_database WHERE datname = :name` returns nothing.
  - `test_temporary_database_dropped_on_error`: an exception raised inside the context propagates and the
    database is still dropped.
- **Done when:** `pytest kernel -rs` green (integration tests skip without PostgreSQL),
  `lint-imports` passes.

### U3: Compose, PostgreSQL image with PostGIS and pgvector, docs

- **Module:** infrastructure and docs (no Python)
- **Depends on:** none
- **Files:** `docker/postgres/Dockerfile` (new), `docker-compose.yml`, `.env.example`, `README.md`
- **Change:**
  - `docker/postgres/Dockerfile`:
    ```dockerfile
    FROM postgis/postgis:16-3.5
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
      adopts the tables created by the old code. Warn explicitly: **do not delete the volume**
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
      `script_location=str(Path(__file__).parent)`, `version_locations=str(owner.versions)`,
      `attributes["owner"]=owner.name`, `attributes["connection"]=connection`.
    - `upgrade(database_url: str | None = None, owners_: list[Owner] | None = None) -> None`: one
      engine (`NullPool`) for the URL (default `get_settings().database_url`); for each owner in order,
      `with engine.begin() as conn: command.upgrade(_config(owner, conn), "head")`.
    - `downgrade(database_url=None, owners_=None)`: same, reverse order, target `"base"`.
    - `current(database_url=None, owners_=None) -> dict[str, str | None]`: owner name to the revision in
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
  - Integration (`@pytest.mark.integration`, skip without `db_available()`), all inside
    `temporary_database()` and with `owners_=[KERNEL_OWNER]` so this unit does not depend on module
    migrations written in the same wave:
    - `test_kernel_upgrade_on_empty_database`: schema `kernel` exists, `kernel.alembic_version` holds
      `kernel_0001`, `pg_extension` lists `vector` and `postgis`, both in namespace `public`.
    - `test_upgrade_is_idempotent`: a second `upgrade` changes nothing and does not fail.
    - `test_downgrade_then_upgrade`: `downgrade` leaves `current() == {"kernel": None}` and no
      `vector`/`postgis` extension; `upgrade` again restores them.
    - `test_cli_current`: `main(["current", "--database-url", url])` returns 0 and prints `kernel`.
- **Done when:** `pytest kernel -rs` green, `lint-imports` passes (kernel still imports no module).

### U5: proc_contracts baseline migration and no runtime table creation

- **Module:** `platform/modules/proc_contracts` (adapters and a new migrations folder only; `contract.py`
  and `service.py`, which PR #80 edits, are not touched)
- **Depends on:** U2 (Alembic installed; `kernel.testing`)
- **Files:** `platform/modules/proc_contracts/migrations/proc_contracts_0001_baseline.py` (new),
  `platform/modules/proc_contracts/adapters/sql.py`,
  `platform/modules/proc_contracts/tests/test_runtime_tables.py` (new)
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
  - `adapters/sql.py`: delete `SqlRepository.create()` and its three calls (`:77`, `:99`, `:112`);
    remove the `ensure_schema` import. Add `class SchemaNotMigrated(RuntimeError)` and a context
    manager `_migrated()` that converts `sqlalchemy.exc.ProgrammingError` whose `.orig` is a
    `psycopg.errors.UndefinedTable` into `SchemaNotMigrated("schema proc_contracts is not migrated: run
    python -m kernel.migrations upgrade")` (chained). Wrap the database calls of `replace_all`,
    `list_lots`, `list_plan`, `apply_event`, `list_events` in it. Behaviour on a migrated database is
    unchanged.
- **Tests** (`tests/test_runtime_tables.py`, `@pytest.mark.integration`, skip without `db_available()`,
  **no** `afi_data` marker: lots come from `tests/helpers.py`, whose `lot(n, status, ...)` requires both
  arguments, e.g. `lot(1, get_args(TenderStatus)[0], opening=-10)` with `TenderStatus` from
  `modules.proc_contracts.contract`, so the test does not hard-code a status that PR #80 might rename):
  - `test_adapter_does_not_create_tables` (the #70 regression test, fails before because `create_all`
    ran): in `temporary_database()`, `SqlRepository(create_engine(url)).replace_all([that lot], [])`
    raises `SchemaNotMigrated`; afterwards `sqlalchemy.inspect(engine).get_table_names(schema=
    "proc_contracts")` is empty and the schema itself does not exist.
  - `test_reads_on_unmigrated_database_raise_schema_not_migrated`: `list_lots()`, `list_plan()`,
    `list_events()` each raise `SchemaNotMigrated`.
  - `test_no_runtime_ddl_in_adapter` (unit, no DB): the source of `adapters/sql.py` contains neither
    `create_all` nor `ensure_schema` (cheap guard against reintroduction).
- **Done when:** `pytest modules/proc_contracts -rs` green, `lint-imports` passes.

### U6a and U6b: Root revisions for the twelve other modules

Two units with the same template, split to stay near the file budget. New files only; none of these
paths is touched by PR #80 or PR #81.

- **Module:** U6a: `audit`, `guards`, `identity`, `inference`, `insights`, `language`. U6b:
  `proc_importers`, `proc_legal`, `proc_or`, `proc_rules`, `retrieval`, `voice`.
- **Depends on:** U2 (Alembic installed). Neither depends on U5 or on the other: each writes only its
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
- **Depends on:** U1 (conftest edited there), U4 (runner), U5, U6a and U6b (module histories)
- **Files:** `platform/kernel/tests/test_migrations_all.py` (new), `platform/conftest.py`,
  `platform/modules/proc_contracts/tests/test_baseline_migration.py` (new)
- **Change:**
  - `conftest.py`: add an autouse fixture `_migrated_database(request)`: if the test has the
    `integration` marker and `kernel.db.db_available()` is true, run `kernel.migrations.upgrade()` once
    per session (module-level flag), so integration tests against the configured database (for example
    `test_sql.py`, `test_importers.py`) find their tables. Import `kernel` inside the fixture so
    collection does not need a database. Tests that use `temporary_database()` are unaffected.
  - `kernel/tests/test_migrations_all.py` (all `@pytest.mark.integration`, skip without
    `db_available()`, each inside `temporary_database()`; reads modules only through SQL and paths):
    - A module docstring stating what the runtime checks cannot catch (copied from the Approach's
      "cannot catch" paragraph): they inspect catalogue objects, so a query that reads another schema at
      runtime is invisible to them.
    - Shared helper in the file: `assert_database_matches_migrations(url)` checks (1) the set of schemas
      outside `pg_catalog`, `information_schema`, `pg_toast*` and `public` equals
      `{o.name for o in owners()}`; (2) the set of extensions in `pg_extension` equals
      `{"plpgsql", "vector", "postgis"}`; (3) every table is in an owner schema, except
      `public.spatial_ref_sys`; (4) `current(url) == heads()`.
    - `test_command_upgrades_empty_database` (the Done when, as invoked, per ruling 1): in
      `temporary_database()`, run `subprocess.run([sys.executable, "-m", "kernel.migrations",
      "upgrade"], cwd=<platform dir>, env=os.environ | {"DATABASE_URL": url}, capture_output=True,
      timeout=300)`; exit code 0; then `assert_database_matches_migrations(url)` and `proc_contracts`
      has `tender_lots`, `plan_items`, `lifecycle_events`. Then run the same command with `current`:
      exit 0 and one line per owner. Fails before (no `kernel.migrations` module).
    - `test_upgrade_builds_every_schema_on_empty_database`: the same through the `upgrade(url)` function
      (keeps the failure readable when only the subprocess wiring breaks).
    - `test_configured_database_matches_migrations`: on the configured `DATABASE_URL` itself (the compose
      database in the image test, already migrated by the `migrate` service or the conftest fixture),
      `assert_database_matches_migrations(get_settings().database_url)`. This is the check that catches
      objects the PostgreSQL image creates outside the migrations (such as `postgis_topology` and the
      `topology`/`tiger` schemas); temporary databases cannot see them because they are created from
      `template1`. It fails (it does not skip) when it finds extra objects, and the failure lists them:
      the configured database is meant to hold only migrated objects, which the README's "Base de
      données" subsection states.
    - `test_no_foreign_key_crosses_schemas`: `pg_constraint` with `contype = 'f'` joined to the
      namespaces of `conrelid` and `confrelid` returns no row with different namespaces.
    - `test_no_view_reads_another_schema`: `information_schema.view_table_usage` returns no row where
      `view_schema <> table_schema`.
    - `test_full_round_trip`: `downgrade(url)` then `upgrade(url)` succeeds and `current == heads`.
    - `test_upgrade_twice_is_a_no_op`.
  - `modules/proc_contracts/tests/test_baseline_migration.py` (all `@pytest.mark.integration`, skip
    without `db_available()`, each inside `temporary_database()`, no `afi_data`; lots from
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
- **Depends on:** U5, U6a, U6b (it scans their migration files)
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
| 2 | U4, U5, U6a, U6b | All need Alembic (U2) and U4/U5 need `kernel.testing` (U2). Disjoint files: `kernel/migrations/` + `kernel/tests/test_migrations.py`; `proc_contracts/migrations/` + `adapters/sql.py` + `proc_contracts/tests/test_runtime_tables.py`; six module `migrations/` files each for U6a and U6b. No unit's test reads another unit's output: U4's integration tests use only the kernel owner, U5's tests use only the adapter on an unmigrated database, U6a/U6b have no test of their own in this wave (their test is in U8). |
| 3 | U7, U8 | U7 needs U1 (conftest), U4, U5, U6a, U6b; U8 needs U5, U6a, U6b. Disjoint files: `kernel/tests/test_migrations_all.py` + `conftest.py` + `proc_contracts/tests/test_baseline_migration.py` versus `app/tests/test_schema_isolation.py`. |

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
| No module joins across schemas, within stated limits (ruling 2) | `test_no_module_reads_another_schema`, `test_checker_flags_cross_schema_access`, `test_checker_accepts_own_schema_and_prose`, `test_checker_known_limits` (static), `test_no_foreign_key_crosses_schemas`, `test_no_view_reads_another_schema`, `assert_database_matches_migrations` (runtime) | checker does not exist |
| Baseline adopts runtime-created tables and matches the adapter | `test_baseline_adopts_runtime_created_tables`, `test_baseline_matches_adapter_tables`, `test_round_trip_after_migration` (U7) | no baseline exists |

Commands, from `platform/`: `lint-imports`, `pytest -rs`. In GitHub CI there is no PostgreSQL, so every
`integration` test skips there (unchanged); the static checks (U1, U4 unit tests, U5's source guard,
U8) run in CI.
The integration tests run in the image-test stage, where compose (from this branch) starts the new
PostgreSQL image, the `migrate` service runs, and `DATABASE_URL` points at a superuser able to create
temporary databases and extensions. `afi_data` tests still skip without AFI files; none of the new tests
needs AFI data.

The baseline's own tests need the runner (U4) and the baseline (U5), which are written in the same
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
- **Legacy and neutral env names both set**: neutral wins, no warning (U1). Legacy only: works, warns.
  `AS_OF=""`: `None` (today).
- **Unmigrated database at runtime**: every SQL adapter method raises `SchemaNotMigrated` with the
  command to run, instead of an opaque undefined-table error or silent DDL (U5).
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
  `adapters.sql`, still exported) and `proc_importers/tests/test_importers.py:25` find their tables
  through the conftest fixture (U7).
- **Schema**: new schemas `kernel` and one per module; new `alembic_version` table in each; extensions
  `vector`, `postgis` in `public`; `proc_contracts` tables unchanged in shape.
- **Module boundaries**: no new cross-module import; `lint-imports` must pass after every wave. The
  kernel contract "depends on no module" holds because discovery is path-based.
- **Infrastructure**: `docker-compose.yml` (new `migrate` service, new postgres image, new defaults),
  the image-test script (builds `api`, `up -d` builds `afi-postgres:dev` and runs `migrate` before
  `api`), `platform/Dockerfile` (no change: everything new lives under `kernel/` and `modules/`, which it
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
- Open blocker issues: none (#3 lists no `Blocked by`).
- No `BLOCKING` question.

## Verification

1. Gates from `platform/`: `lint-imports`, `pytest -rs` after every wave.
2. Image test (`/dockerize-local`): compose builds `afi-platform:dev` and `afi-postgres:dev`; `migrate`
   exits 0; `docker compose run --rm api python -m kernel.migrations current` lists `kernel` and the 13
   module owners at their `_0001` heads; `pytest -rs` inside the image runs the integration tests of U2,
   U4, U5, U7 (not skipped), including `test_configured_database_matches_migrations` on the compose
   database, and they pass; `/health` answers as before. The image test uses its own compose project
   (`afi-<folder>`), so its volume is fresh and nobody's existing volume is touched.
3. Manual, on a fresh volume without touching an existing one: `docker compose -p afi-check up -d`
   (a separate project name gives a separate, empty volume); `psql` `\dn` shows one schema per module
   plus `kernel` and `public`, and no `topology` or `tiger`; `\dx` shows `plpgsql`, `vector`, `postgis`
   only. Then `docker compose -p afi-check down` (without `-v` is fine; removing that throwaway project's
   volume is also safe since it holds no recorded events). On the developer's own stack, with AFI data
   present, `rassed import-afi` then the API's watchlist works as before.
4. Regression signals after merge: a module adding a table without a migration (U5's adapter guard,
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
the `postgis/postgis:16-3.5` tag at build time. Both are checked by the image build and by
`test_configured_database_matches_migrations` in the image test.
