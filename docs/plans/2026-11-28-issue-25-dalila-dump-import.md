# Dalila: reproducible import of AFI's database dump

- **Issue:** #25
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_data` (new), `platform/kernel` (skip gate, one test list),
  `platform/app` (health registration only), `docker/dalila/` (new), `docker-compose.yml`, `platform/pyproject.toml`
- **Plan item:** D1-01 (`docs/PLAN.md:114`)
- **Base:** `origin/main` at `dff4645`
- **Branch / worktree:** `issue-25-dalila-dump-import` at `/home/godsliker/AFI-wt/issue-25-dalila-dump-import`
- **Date:** 2026-11-28

## Context

Dalila (the investor advisor) needs AFI's zones and lots in our own PostgreSQL: names, areas, status codes, lot
outlines, nearby services and amenities, zone documents and indicators. AFI handed over a phpMyAdmin export of its
MariaDB 10.11 database, tracked at `data/dalila/afi.sql` and never to be modified (`data/dalila/README.md`). The
issue asks for one command that rebuilds the Dalila database from that file, PostGIS geometries, and a connector
whose source is chosen by configuration. Everything Dalila builds next reads through this module's contract:
domain tools (#26), activity rules per zone (#27), the ontology (#28), the map (D1-09), and Rassed's zone list
(`docs/PLAN.md:162`).

The decision-maker's rulings 25-1 to 25-6 (issue comment of 28 Nov) bind this plan: stage A loads the file
unmodified into a throwaway MariaDB and copies it with pgloader into a PostgreSQL staging area; stage B is our code
that builds typed tables and geometries from staging rows and is what the unit tests cover, on synthetic rows
written by code; one repeatable command, and a failed run never leaves a half-built database; conversation and
contact tables are loaded, declared `personal`, and not exposed; the connector serves zones, lots, geometries,
services, amenities, indicators and documents, with its source chosen by a setting (only the imported-schema
source is built); unparsable geometry is recorded and counted, never guessed.

The file holds visitor conversations, promoter names and administration contacts. This plan describes it by shape
only (table and column names, types, formats); no value from it appears here, in tests, or in commits.

## Current state

- `platform/modules/`: no Dalila module; `docs/PLAN.md:48` still says "Aucun module, ni Fuseki ni PostGIS dans
  Compose", which is stale for PostGIS (next lines).
- PostGIS is available: `docker/postgres/Dockerfile:5` `FROM postgis/postgis:16-3.6`, and the extension is created
  only by the kernel migration, `platform/kernel/migrations/versions/kernel_0001_extensions.py:12`
  (`CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public`). CI starts the same image
  (`.github/workflows/tests.yml:23`, `docker compose up -d --wait postgres redis`), so geometry tests run in CI.
- Migrations: `platform/kernel/migrations/__init__.py:40-46` discovers an owner for every module folder holding
  `contract.py` and `migrations/`; `platform/kernel/migrations/env.py:17-20` takes an advisory lock, creates the
  owner's schema and sets `search_path TO "<owner>", public`. Revision ids are `<module>_000N`; `0001` only creates
  the schema (`platform/modules/proc_execution/migrations/proc_execution_0001_schema.py`).
- `platform/kernel/tests/test_migrations_all.py:33-46`: `EXPECTED_RELATIONS` must list every table a migration
  adds (relkinds r, p, v, m, f only, so indexes and sequences are not listed, `:78-91`); `:47`
  `EXPECTED_EXTENSIONS = {"plpgsql", "vector", "postgis"}`; `schema_differences` (`:66-71`) fails on any schema no
  owner creates.
- `platform/app/tests/test_schema_isolation.py:49-80`: a module's SQL literals and `schema=` keywords may not name
  another module's schema; a migration's `SCHEMA` literal must equal the module name.
- `platform/app/tests/test_architecture.py:15`: every module folder needs `__init__.py`, `contract.py`,
  `service.py`, `tests/__init__.py`; `:1-12` runs `lint-imports` from pytest.
- Import-linter independence contract: `platform/pyproject.toml:63-73` (module list `:66-72`). Pytest markers:
  `platform/pyproject.toml:51-55` (`integration`, `afi_data`, `redis`).
- Skip gate: `platform/kernel/pytest_skip_gate.py:12-13` `ALLOWED_KEYWORD = "afi_data"`; `:22-26`
  `unexpected_skips(records, allowed_keyword=...)`; `:41-53` fails the session on any skip lacking that keyword when
  `AFI_TESTS_FORBID_SKIPS=1`. `platform/conftest.py:69-75` skips `afi_data` items only when Rassed's clean JSON
  files are absent, so `afi_data` cannot gate a Dalila check.
- Docker image: `.dockerignore:5` excludes `data/dalila/`; `platform/Dockerfile` copies `app`, `kernel`,
  `modules`, `scripts`, `data/rassed/rules`, `eval` only (no `docker-compose.yml`, no `docker/`). The image tests
  (`.claude/skills/implement-plan/image-tests.sh`) run `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` inside the
  `api` container, which has no MariaDB, no pgloader and no Docker CLI.
- Settings: `platform/kernel/config.py:155-170` `Settings`; `platform/kernel/tests/test_config.py:47-52` asserts the
  exact field set and is already stale on `main` (it lacks `drafts_store`, `execution_store`; open PR #114 fixes
  it). Module-local settings prior art: `platform/modules/identity/settings.py:10-11`
  (`IdentitySettings(BaseSettings)`, `env_prefix="IDENTITY_"`) with `@lru_cache get_identity_settings()` at `:26-28`.
- Source-by-setting prior art: `platform/modules/proc_drafts/service.py:33-47` (`_store_name()` then lazy adapter
  import); `RassedSettings.tender_source: Literal["db", "json"]` at `platform/kernel/config.py:48`.
- Data levels: `platform/kernel/data_levels.py:11` `DataLevel = Literal["public", "internal", "confidential",
  "personal"]`, `:15` unlabelled means confidential. No per-table level registry exists anywhere.
- Atomic replace prior art: `platform/modules/proc_contracts/adapters/sql.py:132-139` (delete then insert inside one
  `engine.begin()`). No schema-swap pattern exists.
- Health: `platform/kernel/health.py:9` `ModuleHealth`; `platform/app/api.py:25` `MODULES`, `:70-74` overall status
  is `degraded` as soon as one module is `down` or `degraded`; `platform/app/access.py:27-37` `_HEALTH_MODULES`,
  kept equal to `MODULES` by `platform/app/tests/test_access.py:52`. Prior art `health()`:
  `platform/modules/proc_execution/contract.py:133`.
- Test DB helpers: `platform/kernel/testing.py:160` `temporary_database()` (empty DB, no migrations),
  `:117` `guarded_engine(url)`; usage `platform/modules/guards/tests/test_store.py:23-31`
  (`temporary_database()` then `migrations.upgrade(engine=...)`), skip pattern `needs_db = [pytest.mark.integration,
  pytest.mark.skipif(not db_available(), ...)]`.
- CLI prior art: `platform/kernel/migrations/__main__.py` and `platform/kernel/migrations/__init__.py:120` `main()`
  (argparse, `--database-url`, prints `"{action} failed: {ExcType}: ..."`, exit 1, never prints the URL).
- Compose: `docker-compose.yml:1-16` anchor `x-platform` (image `afi-platform:dev`, mounts only `./data/rassed`),
  `:45` `migrate` one-shot, top-level `volumes:` at `:77`. No MariaDB, no pgloader service.

**The dump, by shape** (from exploration; counts left out on purpose):

- phpMyAdmin export of MariaDB 10.11: no `CREATE DATABASE`/`USE`, no triggers, views, procedures, enums, sets, JSON
  type, CHECK or FOREIGN KEY. All `CREATE TABLE` blocks first, then multi-row INSERTs, then `ALTER TABLE ... ADD
  PRIMARY KEY/UNIQUE KEY/KEY`, then `MODIFY ... AUTO_INCREMENT`. Mixed engines (two MyISAM tables) and collations.
- No native geometry column. Geometry sources are text and number columns:
  - `lots_kml.LOT_COORDINATES`: a bare KML coordinate string, whitespace-separated `lon,lat,z` tuples (Z present,
    not meaningful), one ring per row, almost all closed; a handful are not closed.
  - `zones.zone_long` / `zone_lat`: `varchar(20)` holding decimal degrees; some empty strings, some NULL, a zero.
  - `zone_services.lat` / `lng`: `decimal(10,7)`, a few NULL, a few outside the country.
  - `zone_kml.kml_content`: `longtext` meant for a KML document; the table is empty in this dump.
- Keys: `zones` has no primary key (`code_zone int` is unique in practice). `lots.LOT_ID` PK, unique
  (`ZONE_ID`,`LOT_NUM`); `lots.ZONE_ID` is `varchar(50)` (zero-padded digits, a few with a trailing letter) while
  zone codes are `int` elsewhere; `zone_indicateurs.zone_id` is `varchar(20)`, `zone_kml.zone_id` is `int unsigned`.
  `lots_kml` has no PK, unique (`ZONE_ID`,`LOT_NUM`), and its pairs do not all match `lots` exactly (formats differ);
  some lots have no outline. Some lots and amenity rows reference zone codes absent from `zones`.
- `zone_indicateurs` and `zone_kml` are empty. `promoteur_id` columns point to a table that is not in the dump.

**What does not exist** (and the plan builds it):

- No Dalila module, settings class, `DALILA_*` variable, staging concept, CLI inside a module, or per-table level.
- No geometry code (no shapely, geoalchemy2 or lxml in `platform/pyproject.toml`); this plan adds none.
- No MariaDB, pgloader, `.load` file or compose profile; no Docker job in CI; no marker for checks that need files
  kept out of the image.

## Approach

**Module.** A new module `platform/modules/dalila_data` with schema `dalila_data` ("Données AFI", D1-01). Later
Dalila modules (`dalila_tools`, ...) read it through `modules.dalila_data.contract` only.

**Stage A, outside Python (run by the one command, needs Docker).** A compose profile `dalila-import` adds three
services that `docker compose up` never starts:

1. `dalila-mariadb` (`mariadb:10.11`), data directory on `tmpfs` so every start is empty. It mounts the dump
   read-only as `/docker-entrypoint-initdb.d/afi.sql` (path from `${DALILA_DUMP_FILE:-./data/dalila/afi.sql}`) and
   `docker/dalila/zz_ready.sql` (`CREATE DATABASE dalila_ready;`) after it; `MARIADB_DATABASE=afi_dump` makes the
   entrypoint load the dump into `afi_dump` (the dump has no `USE`). The healthcheck connects over TCP
   (`-h 127.0.0.1`, disabled during the entrypoint's init phase) and requires the `dalila_ready` database, so it
   turns healthy only after the whole dump loaded. A dump that fails to load kills the container.
2. `dalila-pgloader` (pinned `dimitri/pgloader` tag) runs `pgloader /dalila/staging.load` once MariaDB is healthy,
   PostgreSQL is healthy and `migrate` completed. The load file reads `afi_dump` and writes schema
   `dalila_data_staging`; it drops that schema before loading, stops on the first error, lowercases identifiers,
   creates no indexes or foreign keys, and casts `tinyint` to `smallint` so flags keep their raw value.
3. `dalila-import` (the platform image) runs `python -m modules.dalila_data rebuild --source-file
   /srv/data/dalila/afi.sql` after pgloader completed successfully: stage B, below.

The one command is `sh docker/dalila/rebuild.sh` from the repository root. It builds the platform image, runs
`dalila-import` (compose starts its dependencies), and on exit, success or not, removes the MariaDB and pgloader
containers and runs `python -m modules.dalila_data drop-staging`. Its exit code is the import's.

pgloader stays, per ruling 25-1. Nothing seen so far makes it unworkable (MariaDB 10.11 with password auth over
TCP, a few MB of data, no exotic types). The load file cannot be exercised by an implementer, only by the
dispatcher's Docker run, so its exact syntax is the main residual risk (see Risks).

**Stage B, our code, unit tested.** `rebuild(engine, *, source_sha256=None)` in `build.py`:

1. Opens one transaction, `SET LOCAL TimeZone = 'UTC'`, takes `pg_advisory_xact_lock(hashtext('dalila_data.rebuild'))`.
2. Checks the staging layout against `STAGING_LAYOUT` (all 13 tables, every column name). A missing table or column
   aborts.
3. Reads every staging column as `::text` and parses it in Python, so stage B does not depend on pgloader's casting
   choices (a `tinyint(1)` arriving as `boolean` or `smallint` parses the same).
4. Validates hard invariants (below), then `DELETE`s every typed table of the module and inserts the new rows,
   geometries through `ST_GeomFromText(:wkt, 4326)`, then flags invalid geometries with `ST_IsValid`.
5. Replaces `import_issues`, appends one `import_runs` row with row counts, issue counts, the dump's sha256 and a
   content digest of the typed tables, and commits.

**Geometry, never guessed.** Pure parsers in `parsing.py`:

- `parse_ring(text)`: whitespace-separated tuples of 2 or 3 comma-separated numbers; Z dropped (stored 2D); every
  number finite; lon in [-180, 180], lat in [-90, 90] inclusive; at least 4 tuples; first tuple equal to the last.
  Failures give status `unparsable` with reason `bad_tuple`, `not_numeric`, `out_of_range`, `too_few_points` or
  `open_ring`; blank or NULL gives `missing`. No ring is closed, reordered or repaired.
- `parse_point(lon_text, lat_text)`: strings or decimals; blank/NULL gives `missing`; a component exactly zero gives
  `missing` with reason `zero_placeholder`; non-numeric `not_numeric`; out of WGS84 range `out_of_range`. Columns
  are read as their names say (no swap detection).
- `parse_kml(text)`: refuses any `<!DOCTYPE` or `<!ENTITY` (`unsafe_xml`) and text over 5,000,000 characters
  (`too_large`); parses with the standard library; collects every `Polygon` (namespace ignored) with its outer and
  inner rings through `parse_ring`; builds a MultiPolygon. No polygon gives `no_polygon`; a bad ring makes the whole
  value `unparsable` with that ring's reason.
- After insert, a parsed geometry that PostGIS finds invalid is kept as the source drew it, with status `invalid`
  and the reason text of `ST_IsValidReason` cut before its first `[` (so no coordinate is stored in the reason).
- Lot outlines are matched to lots by exact (`ZONE_ID`, `LOT_NUM`) string equality. Outlines without a lot are kept
  with `lot_id` NULL and counted; lots without an outline are counted. No normalisation.
- Zone references: an all-digit text becomes an integer (`int("000123") == 123`, as MariaDB compares them); any
  other text keeps `zone_code` NULL, its raw text in `zone_code_raw`, and an issue `zone_ref_not_numeric`. A numeric
  code absent from `zones` is loaded and counted as `zone_ref_unknown`. Typed tables carry no foreign key between
  them, so these rows are never dropped.

**Typed tables** (migration `dalila_data_0002_tables`; English column names; geometry in SRID 4326):

| Table | From | Columns (source column in brackets when renamed) | Level |
| --- | --- | --- | --- |
| `zones` | `zones` | `code` bigint PK [code_zone], `name_ar` [zone_libelle_arabe], `name_fr` [zone_libelle_francais], `governorate_id` [gouv_id], `area_total` [zone_sup_total], `area_to_develop` [zone_sup_amenager], `regional_development` [zone_devreg], `zone_type` smallint, `level_id` [niveau_id], `regional_directorate_id` [dirreg_id], `unit_price` [prixunitaire], `private_price` numeric(10,3) [zone_prix_prive], `price_rate` numeric(5,2) [zone_prix_taux], `created_year` smallint [datecreation], `visible` bool [zone_show], `sanitized` bool [zone_assainie], `sanitation_year` smallint [annee_assainissement], `location` Point, `location_status`, `location_issue` | internal |
| `zone_outlines` | `zone_kml` | `zone_code` bigint PK [zone_id], `outline` MultiPolygon, `outline_status`, `outline_issue` | internal |
| `lots` | `lots` | `lot_id` int PK, `zone_code_raw` text NOT NULL [ZONE_ID], `zone_code` bigint, `lot_number` text [LOT_NUM], `lot_count` [LOT_NBR], `area_subdivided` [LOT_SUP_LOTIS], `area_staked` [LOT_SUP_PIQ], `area_sold` [LOT_SUP_VENDU], `nature_code`, `initial_state_code`, `state_code`, `valid_code`, `step_code` [LOT_NATURE, LOT_ETAT_INIT, LOT_ETAT, LOT_VALID, LOT_ETAPE], `contract_date` date, `release_granted` bool [MAIN_LEVEE], `release_date` date, `investment_id` [LOT_INV_ID], `otc_number` text, `otc_area` int; unique (`zone_code_raw`, `lot_number`) | internal |
| `lot_holders` | `lots` | `lot_id` int PK, `file_ref` [LOT_DOSSIER], `contract_ref` [LOT_CONTRAT_REF], `promoter` [LOT_PROMOTEUR], `project` [LOT_PROJET] | personal |
| `lot_footprints` | `lots_kml` | `zone_code_raw`, `lot_number` (PK pair), `lot_id` int NULL, `footprint` Polygon, `centroid` Point (status `ok` only), `footprint_status`, `footprint_issue`; GIST index on `footprint` | internal |
| `zone_services` | `zone_services` | `id` bigint PK, `zone_code`, `category` [categorie], `name` [nom], `location` Point [lng, lat], `location_status`, `location_issue`, `distance_km` numeric(7,2), `source`, `manual` bool [manuel], `created_at`, `updated_at`; unique (`zone_code`, `category`) | internal |
| `zone_amenities` | `zone_commodites` | `id` int PK, `zone_code`, `amenity_id` [com_id], `label_ar`, `label_fr`, `distance` numeric(10,2) [zc_distance], `unit` [zc_unite], `value`, `created_at`, `updated_at` | internal |
| `zone_documents` | `zone_documents` | `id` bigint PK, `zone_code` [zone_id], `doc_type` [type], `file_name` [fichier], `original_name` [nom_original], `created_at`, `updated_at` | internal |
| `zone_indicators` | `zone_indicateurs` | `id` bigint PK, `zone_code_raw` text unique [zone_id], `zone_code` bigint, `direct_jobs` bigint [emplois_directs], `created_at`, `updated_at` | internal |
| `chatbot_logs`, `chatbot_needs`, `chatbot_reports`, `chatbot_knowledge` | `chatbot_logs`, `chatbot_besoins`, `chatbot_rapports`, `chatbot_connaissances` | every source column, source names kept, typed (ids bigint, flags bool, `avis` smallint, decimals numeric, timestamps timestamptz, text text) | personal |
| `chatbot_sources` | `chatbot_sources` | same rule | internal |
| `import_runs` | (ours) | `run_id` text PK, `started_at`, `finished_at` timestamptz, `source_sha256` text NULL, `content_sha256` text NOT NULL, `rows` jsonb, `issues` jsonb | internal |
| `import_issues` | (ours) | `run_id`, `seq` int (PK pair), `table_name`, `source_key` text, `kind` text | internal |

Status columns are `text NOT NULL` with a CHECK on `ok`, `invalid`, `missing`, `unparsable`. Unknown units stay as
the source states them; the meaning of state, nature and step codes is not in the dump and is not invented here.

**Contract** (`modules/dalila_data/contract.py`; read functions that #26, #27, #28 and the map build on; frozen
Pydantic models; lists sorted deterministically):

- Models: `GeoPoint(lon: float, lat: float)`; `GeometryStatus = Literal["ok", "invalid", "missing", "unparsable"]`;
  `Zone` (every `zones` column above, `location: GeoPoint | None`, `location_status`, `has_outline: bool`);
  `Lot` (every `lots` column above, `footprint_status: GeometryStatus`, `centroid: GeoPoint | None`; nothing from
  `lot_holders`); `Footprint(lot_id: int | None, zone_code_raw: str, lot_number: str, status: GeometryStatus,
  geometry: dict | None)` (GeoJSON); `ZoneOutline(zone_code: int, status: GeometryStatus, geometry: dict | None)`;
  `ZoneService`, `ZoneAmenity`, `ZoneDocument`, `ZoneIndicator` (their table's columns, `location: GeoPoint | None`
  for services); `ImportReport(run_id, finished_at, source_sha256: str | None, content_sha256: str, rows:
  dict[str, int], issues: dict[str, int])`.
- Functions: `list_zones(*, visible_only: bool = False) -> list[Zone]` (by `code`); `get_zone(code: int) -> Zone |
  None`; `list_lots(zone_code: int | None = None, *, state_codes: Collection[int] | None = None) -> list[Lot]` (by
  `zone_code`, `lot_number`, `lot_id`); `get_lot(lot_id: int) -> Lot | None`; `lot_footprints(zone_code: int) ->
  list[Footprint]` (outlines whose lot belongs to the zone, plus unmatched outlines whose `zone_code_raw` parses to
  it); `zone_outline(code: int) -> ZoneOutline | None`; `zone_services(zone_code: int) -> list[ZoneService]`;
  `zone_amenities(zone_code: int) -> list[ZoneAmenity]`; `zone_documents(zone_code: int) -> list[ZoneDocument]`;
  `zone_indicators(zone_code: int) -> ZoneIndicator | None`; `last_import() -> ImportReport | None`;
  `load_synthetic(engine) -> ImportReport` (test helper for consumers: writes the synthetic staging set into the
  given engine's database, rebuilds, drops staging); `health() -> ModuleHealth`.
- Constants: `SCHEMA = "dalila_data"`; `TABLE_LEVELS: Mapping[str, DataLevel]` (the Level column above, a
  `MappingProxyType`); `EXPOSED_TABLES: frozenset[str]` = `zones`, `zone_outlines`, `lots`, `lot_footprints`,
  `zone_services`, `zone_amenities`, `zone_documents`, `zone_indicators`.
- `DalilaSource` Protocol with one method per read function. `service.source()` picks the implementation from
  `DalilaSettings.source: Literal["imported"] = "imported"` (`DALILA_SOURCE`), importing
  `adapters/imported.py::ImportedSchemaSource` lazily, as `proc_drafts/service.py:33-47` does. A later source adds a
  Literal value and an adapter; no consumer changes.

**Settings live in the module** (`modules/dalila_data/settings.py`, `env_prefix="DALILA_"`), like
`identity/settings.py:10-28`, so `kernel/config.py` and `kernel/tests/test_config.py` are not edited at all (both
are touched by open PRs #114 and #115). Fields: `source`, `dump_file: Path = Path("data/dalila/afi.sql")`
(relative paths resolve against `REPO_ROOT`).

**Rules this plan guarantees, each with the test that fails if broken** (test files under
`platform/modules/dalila_data/tests/` unless stated):

- **G1 Atomic.** A rebuild that fails at any point leaves every typed table, `import_issues` and `import_runs`
  exactly as before. `test_build.py::test_failed_validation_keeps_previous_state`,
  `test_build.py::test_failure_mid_write_keeps_previous_state`.
- **G2 Readers keep the previous state until commit.** `test_build.py::test_readers_see_previous_state_until_commit`.
- **G3 Repeatable.** Two rebuilds from the same staging rows give identical typed tables and the same
  `content_sha256`; `import_runs` gains one row per successful run and is the only difference.
  `test_build.py::test_rebuild_twice_same_content`.
- **G4 No wipe by an empty or wrong staging.** A missing staging schema, table or column, an empty `zones` or
  `lots`, a duplicate key (`zones.code_zone`, `lots.LOT_ID`, (`ZONE_ID`,`LOT_NUM`) in `lots` or `lots_kml`,
  (`code_zone`,`categorie`) in `zone_services`) or an unparsable key aborts before any delete.
  `test_build.py::test_refuses_bad_staging` (parametrised per case).
- **G5 Staging never outlives the command.** `python -m modules.dalila_data rebuild` drops `dalila_data_staging`
  after success and after failure (unless `--keep-staging`); `rebuild.sh` also calls `drop-staging` on exit.
  `test_cli.py::test_cli_drops_staging_after_success_and_failure`, `test_stage_a_files.py::test_rebuild_script_cleans_up`.
- **G6 Counts only.** The CLI, the report, error messages raised by this module, and `import_issues` hold table
  names, column names, kinds, keys and counts, never a row's text. Database errors are printed by exception type
  only. `test_cli.py::test_cli_output_never_contains_row_values` (sentinel strings in synthetic rows, success and
  failure runs).
- **G7 Geometry never guessed.** Each failure reason yields its status and no geometry; invalid geometries are kept
  and flagged; outline matching is exact. `test_parsing.py` (all reasons and boundaries),
  `test_build.py::test_geometry_statuses_are_recorded`, `test_build.py::test_footprint_match_is_exact`.
- **G8 Personal data not exposed.** No contract model carries a column of a `personal` table, `EXPOSED_TABLES` holds
  no `personal` table, and the imported adapter's SQL names no table outside `EXPOSED_TABLES` plus `import_runs`.
  `test_contract.py::test_levels_and_exposure`, `test_imported_source.py::test_adapter_reads_only_exposed_tables`.
- **G9 The dump is read, never written.** Compose mounts it `:ro`; the CLI opens it only to hash it.
  `test_stage_a_files.py::test_dump_is_mounted_read_only`, `test_cli.py::test_source_file_is_only_hashed`.
- **G10 Source by setting.** `DALILA_SOURCE` defaults to `imported`, rejects any other value, and selects the
  adapter. `test_contract.py::test_source_setting`, `test_imported_source.py::test_service_selects_imported_source`.
- **G11 Stage A is throwaway and opt-in.** MariaDB data on tmpfs, all three services in profile `dalila-import`.
  `test_stage_a_files.py::test_stage_a_services_are_profiled_and_throwaway`.

**Rejected alternatives.** Building in a temporary schema and renaming it: the module's tables are owned by
Alembic and listed in `EXPECTED_RELATIONS`, so a swap would fight the migration inventory; one transaction with
`DELETE` already gives G1 and G2. Parsing geometry with shapely: adds a dependency for rings that a 40-line pure
parser handles and tests at its boundaries. Settings in `kernel/config.py` (its docstring suggests it): the
identity module already set the module-local precedent, and it avoids two files under open PRs.

## Work units

Paths are relative to the repository root. "Exhaustive" means the implementer touches nothing else.

### U1: Module skeleton, contract, settings, staging layout

- **Module:** `platform/modules/dalila_data`
- **Depends on:** none
- **Files:** `platform/modules/dalila_data/__init__.py` (empty), `platform/modules/dalila_data/contract.py`,
  `platform/modules/dalila_data/settings.py`, `platform/modules/dalila_data/staging.py`,
  `platform/modules/dalila_data/service.py`, `platform/modules/dalila_data/tests/__init__.py` (empty),
  `platform/modules/dalila_data/tests/test_contract.py`, `platform/pyproject.toml` (two appended lines only).
- **Change:**
  - `contract.py`: everything listed under **Contract** in the Approach (models, constants, `DalilaSource`
    Protocol, functions). Read functions delegate to `service.source().<method>(...)`; `last_import` likewise;
    `health()` delegates to `service.health()`. `load_synthetic` is added by U9, not here.
  - `settings.py`: `DalilaSettings` and `@lru_cache get_dalila_settings()`, copied in shape from
    `platform/modules/identity/settings.py`; `dump_path()` helper returning an absolute path (`REPO_ROOT /
    dump_file` when relative).
  - `staging.py`: `STAGING_SCHEMA = "dalila_data_staging"`; `StagingColumn(name: str, pg_type: str)`;
    `STAGING_LAYOUT: Mapping[str, tuple[StagingColumn, ...]]` for the 13 source tables, column names lowercased as
    pgloader writes them (`LOT_ID` becomes `lot_id`, `zone_devReg` becomes `zone_devreg`), in source order, with the
    PostgreSQL type the load file produces (int becomes `integer`, int unsigned and bigint `bigint`, bigint unsigned
    `numeric`, tinyint any width `smallint`, decimal(p,s) `numeric(p,s)`, varchar/text/mediumtext/longtext `text`,
    date `date`, timestamp `timestamp with time zone`). The column lists come from the dump's `CREATE TABLE` blocks
    (read the DDL lines only, never the INSERT lines); U10's test checks them against the file.
  - `service.py`: `_source_name()` and `source()` (lazy import of `modules.dalila_data.adapters.imported`, which U8
    writes; raise `RuntimeError` naming the setting for an unknown value); `health()`: `ModuleHealth(module=
    "dalila_data", status="ok", db_schema=SCHEMA, details={"imported": bool, "zones": n, "lots": n})` read from
    `dalila_data.import_runs` / `zones` / `lots` with `kernel.db.get_engine()`; on any exception
    `status="down", details={"error": type(e).__name__}`. A migrated database without an import is `ok` with
    `imported: False` (a `degraded` status would turn `/health` degraded, `platform/app/api.py:70-74`).
  - `platform/pyproject.toml`: append `"modules.dalila_data",` to the independence contract's `modules = [...]`
    list (`:66-72`) and append the marker line
    `"dalila_dump: needs Dalila files kept out of the Docker image (data/dalila/afi.sql, docker-compose.yml, docker/dalila/) or a database built by the import command; skips are allowed",`
    to `markers` (`:51-55`). No other edit.
- **Tests:** `test_contract.py`:
  - `test_levels_and_exposure`: `TABLE_LEVELS` keys equal the 16 typed tables of the Approach; `lot_holders` and
    the four conversation tables are `personal`; `EXPOSED_TABLES` is a subset of `TABLE_LEVELS` with no `personal`
    table; no field of `Zone`, `Lot`, `Footprint`, `ZoneService`, `ZoneAmenity`, `ZoneDocument`, `ZoneIndicator` is
    named `promoter`, `project`, `file_ref`, `contract_ref`, `session_id`, `promoteur_id`, `question`, `answer`.
  - `test_source_setting`: default `imported`; `DalilaSettings(source="mariadb")` raises `ValidationError`;
    `DALILA_SOURCE` env is read.
  - `test_staging_layout_covers_the_thirteen_tables`: exact table-name set; column names lowercase and unique per
    table; every `pg_type` from the allowed set above.
  - `test_health_down_reports_type_only`: with `get_engine` patched to raise an error whose message holds a URL,
    status `down`, details only `{"error": "<TypeName>"}`.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_data/tests/test_contract.py app/tests/test_architecture.py -rs` is green.

### U2: Schema migrations and the relation inventory

- **Module:** `platform/modules/dalila_data`, `platform/kernel/tests`
- **Depends on:** U1 (owner discovery needs `contract.py`; the test uses `TABLE_LEVELS`)
- **Files:** `platform/modules/dalila_data/migrations/dalila_data_0001_schema.py`,
  `platform/modules/dalila_data/migrations/dalila_data_0002_tables.py`,
  `platform/modules/dalila_data/tests/test_schema.py`, `platform/kernel/tests/test_migrations_all.py` (one inserted
  line).
- **Change:**
  - `0001`: `SCHEMA = "dalila_data"`, `CREATE SCHEMA IF NOT EXISTS`, copied in shape from
    `proc_execution_0001_schema.py`; downgrade drops nothing (as prior art does).
  - `0002`: the 16 typed tables of the Approach with `op.create_table(..., schema=SCHEMA)`; integer keys taken from
    the source get `autoincrement=False`; geometry columns added with `op.execute('ALTER TABLE dalila_data.<t> ADD
    COLUMN <c> public.geometry(<Polygon|MultiPolygon|Point>, 4326)')`; GIST indexes on `lot_footprints.footprint`,
    `lot_footprints.centroid`, `zones.location`, `zone_services.location`; btree indexes on `lots(zone_code)`,
    `lot_footprints(lot_id)`, `zone_services(zone_code)`, `zone_amenities(zone_code)`,
    `zone_documents(zone_code)`; CHECK constraints on every `*_status` column. Downgrade drops the tables in
    reverse order. No foreign keys.
  - `test_migrations_all.py`: insert, directly after the `"audit": ...` line of `EXPECTED_RELATIONS`, one entry
    `"dalila_data": {"alembic_version", "zones", "zone_outlines", "lots", "lot_holders", "lot_footprints",
    "zone_services", "zone_amenities", "zone_documents", "zone_indicators", "chatbot_logs", "chatbot_needs",
    "chatbot_reports", "chatbot_knowledge", "chatbot_sources", "import_runs", "import_issues"},`. No other edit
    (PR #115 edits the same dict).
- **Tests:** `test_schema.py` (integration, `needs_db` pattern from `guards/tests/test_store.py`, on
  `temporary_database()` + `migrations.upgrade(engine=...)`):
  - `test_tables_match_levels`: the tables of schema `dalila_data` minus `alembic_version` equal `TABLE_LEVELS` keys.
  - `test_geometry_columns`: `geometry_columns` view gives the type and SRID 4326 for each geometry column.
  - `test_status_check_rejects_unknown_value`: inserting `footprint_status = 'guessed'` fails.
  - `test_downgrade_then_upgrade`: owner downgrade to base and upgrade again succeed.
- **Done when:** `cd platform && pytest modules/dalila_data/tests/test_schema.py kernel/tests/test_migrations_all.py app/tests/test_schema_isolation.py -rs` is green.

### U3: Pure parsers

- **Module:** `platform/modules/dalila_data`
- **Depends on:** U1 (package exists)
- **Files:** `platform/modules/dalila_data/parsing.py`, `platform/modules/dalila_data/tests/test_parsing.py`.
- **Change:** pure functions, no database, no import from `contract.py` other than `GeometryStatus` if wanted:
  - `GeometryResult(status: GeometryStatus, reason: str | None, wkt: str | None)` (frozen dataclass).
  - `parse_ring(text: str | None) -> GeometryResult` producing `POLYGON((x y, ...))`; `parse_point(lon, lat) ->
    GeometryResult` producing `POINT(x y)`; `parse_kml(text: str | None) -> GeometryResult` producing
    `MULTIPOLYGON(...)`; all rules exactly as in the Approach. Floats rendered with `repr()` so no precision is lost.
  - `parse_int(text)`, `parse_decimal(text)`, `parse_flag(text)` (accepts `0`, `1`, `t`, `f`, `true`, `false`; other
    values return a `bad_flag` marker), `parse_year(text)` (exactly four digits, else `bad_year`; blank is None),
    `parse_date(text)`, `parse_timestamp(text)` (UTC-aware), `parse_zone_ref(text) -> tuple[int | None, str |
    None]` (all digits to int, else None plus `zone_ref_not_numeric`; blank also not numeric).
  - `ISSUE_KINDS: frozenset[str]` listing every reason and issue kind used.
- **Tests:** `test_parsing.py`, invented inputs only:
  - ring: a closed square of 5 tuples gives `ok`; exactly 4 tuples (minimum) `ok`; 3 tuples `too_few_points`;
    open ring `open_ring`; 3-component tuples with Z in e-notation `ok` and Z absent from the WKT; mixed 2 and 3
    components `ok`; a 4-component tuple `bad_tuple`; `nan`, `inf`, text `not_numeric`; lon exactly 180 and -180,
    lat exactly 90 and -90 accepted; 180.0000001 and lat 90.0000001 `out_of_range`; blank and None `missing`;
    newline and tab separators accepted; WKT round-trips the full precision of a 12-decimal input.
  - point: decimals and strings; empty string `missing`; either component exactly `0` or `0.0` gives `missing` with
    `zero_placeholder`; out of range; non-numeric.
  - KML: a namespaced document with one polygon and a hole gives a one-part MultiPolygon with two rings; two
    polygons give two parts; a `<!DOCTYPE` or `<!ENTITY` anywhere `unsafe_xml`; 5,000,000 characters accepted and
    5,000,001 `too_large`; a Point-only document `no_polygon`; one open inner ring makes the value `open_ring`;
    malformed XML `unparsable`.
  - values: `parse_zone_ref("000123") == (123, None)`, `("12a")` and `("")` not numeric; flags `"2"` is `bad_flag`;
    year `"202"` and `"20a6"` `bad_year`; timestamps `"2026-01-01 00:00:00+00"` parse to UTC.
- **Done when:** `cd platform && pytest modules/dalila_data/tests/test_parsing.py -rs` is green.

### U4: Skip gate accepts `dalila_dump`

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/pytest_skip_gate.py`, `platform/kernel/tests/test_skip_gate.py`.
- **Change:** add `ALLOWED_KEYWORDS: tuple[str, ...] = ("afi_data", "dalila_dump")`; keep `ALLOWED_KEYWORD =
  "afi_data"` for existing callers; `unexpected_skips(records, allowed_keywords: str | Collection[str] =
  ALLOWED_KEYWORDS)` treats a plain string as one keyword and flags a record only when it carries none of them; the
  session message names every allowed keyword; update the module docstring. Keep the existing tests passing
  unchanged.
- **Tests:** `test_skip_gate.py::test_gate_allows_dalila_dump_skips` (subprocess pytest run like the existing
  `test_gate_allows_afi_data_skips`, with a `dalila_dump` marker registered in the generated `pytest.ini`):
  passes with the gate on; `test_gate_still_rejects_other_markers`: a skip marked only `integration` still fails;
  `test_unexpected_skips_accepts_a_single_keyword_string`.
- **Done when:** `cd platform && pytest kernel/tests/test_skip_gate.py -rs` is green.

### U5: Stage A files (compose profile, load file, script)

- **Module:** repository root, `docker/dalila/`
- **Depends on:** U1 (tests package and the `dalila_dump` marker), U4 (the marker's skips are accepted)
- **Files:** `docker-compose.yml` (three services appended at the end of `services:`, before the top-level
  `volumes:` at `:77`), `docker/dalila/staging.load`, `docker/dalila/zz_ready.sql`, `docker/dalila/rebuild.sh`,
  `platform/modules/dalila_data/tests/test_stage_a_files.py`.
- **Change:**
  - `docker-compose.yml`, append-only:
    - `dalila-mariadb`: `image: mariadb:10.11`, `profiles: ["dalila-import"]`, env `MARIADB_ROOT_PASSWORD:
      ${DALILA_MARIADB_PASSWORD:-dalila_local}`, `MARIADB_DATABASE: afi_dump`; `tmpfs: [/var/lib/mysql]`; volumes
      `${DALILA_DUMP_FILE:-./data/dalila/afi.sql}:/docker-entrypoint-initdb.d/afi.sql:ro` and
      `./docker/dalila/zz_ready.sql:/docker-entrypoint-initdb.d/zz_ready.sql:ro`; healthcheck `mariadb -h 127.0.0.1
      -uroot -p"$$MARIADB_ROOT_PASSWORD" -N -e "SHOW DATABASES LIKE 'dalila_ready'" | grep -q dalila_ready`
      (interval 5s, retries 60, start_period 30s); no published port.
    - `dalila-pgloader`: `image: dimitri/pgloader:v3.6.7` (exact tag; the dispatcher replaces it with the nearest
      existing tag if the pull fails and records it), `profiles: ["dalila-import"]`, `depends_on` `dalila-mariadb`
      healthy, `postgres` healthy, `migrate` completed successfully; env `DALILA_SOURCE_URL:
      mysql://root:${DALILA_MARIADB_PASSWORD:-dalila_local}@dalila-mariadb:3306/afi_dump`, `DALILA_TARGET_URL:
      postgresql://${POSTGRES_USER:-afi}:${POSTGRES_PASSWORD:-afi_local}@postgres:5432/${POSTGRES_DB:-afi}`;
      volume `./docker/dalila/staging.load:/dalila/staging.load:ro`; `command: pgloader /dalila/staging.load`;
      `restart: "no"`.
    - `dalila-import`: `<<: *platform`, `profiles: ["dalila-import"]`, `volumes:
      ["${DALILA_DUMP_FILE:-./data/dalila/afi.sql}:/srv/data/dalila/afi.sql:ro"]`, `depends_on`
      `dalila-pgloader: service_completed_successfully`, `command: python -m modules.dalila_data rebuild
      --source-file /srv/data/dalila/afi.sql`, `restart: "no"`.
  - `docker/dalila/staging.load`:
    ```
    LOAD DATABASE
      FROM {{DALILA_SOURCE_URL}}
      INTO {{DALILA_TARGET_URL}}
    WITH include drop, create tables, create no indexes, no foreign keys, reset no sequences,
         downcase identifiers, on error stop, prefetch rows = 1000
    CAST type tinyint to smallint drop typemod
    ALTER SCHEMA 'afi_dump' RENAME TO 'dalila_data_staging'
    BEFORE LOAD DO $$ DROP SCHEMA IF EXISTS dalila_data_staging CASCADE; $$;
    ```
    with a header comment: the dump is loaded unmodified; this file only copies MariaDB into staging; stage B in
    `modules/dalila_data/build.py` does the rest.
  - `docker/dalila/zz_ready.sql`: `CREATE DATABASE dalila_ready;` and a comment saying it runs after `afi.sql` and
    marks the end of the load.
  - `docker/dalila/rebuild.sh` (POSIX sh, always invoked as `sh docker/dalila/rebuild.sh`): `set -eu`; `cd` to
    the repository root from the script's location; a `cleanup` function run by `trap ... EXIT` that removes
    `dalila-mariadb` and `dalila-pgloader` (`docker compose --profile dalila-import rm --stop --force -v ...`) and
    runs `docker compose --profile dalila-import run --rm --no-deps dalila-import python -m modules.dalila_data
    drop-staging`, both with `|| true`; then `docker compose --profile dalila-import build dalila-import` and
    `docker compose --profile dalila-import run --rm dalila-import`. A comment says pgloader's own log may quote a
    rejected row, so its output is never pasted into an issue.
- **Tests:** `test_stage_a_files.py`, every test marked `dalila_dump` and skipping (with that marker) when the file
  it reads is absent (the Docker image has none of them):
  - `test_stage_a_services_are_profiled_and_throwaway`: parse `docker-compose.yml` with `yaml.safe_load`; the three
    services carry only profile `dalila-import`; `dalila-mariadb` has `/var/lib/mysql` in `tmpfs` and no `ports`;
    no pre-existing service gained a profile.
  - `test_dump_is_mounted_read_only`: every volume mentioning `afi.sql` ends with `:ro`.
  - `test_import_waits_for_pgloader_and_pgloader_for_mariadb`: the `depends_on` conditions above.
  - `test_load_file_targets_staging_and_stops_on_error`: `staging.load` contains `on error stop`, the rename to
    `dalila_data_staging`, the `DROP SCHEMA IF EXISTS dalila_data_staging` before load, and the tinyint cast; it
    names `STAGING_SCHEMA` from `staging.py` (no second spelling).
  - `test_rebuild_script_cleans_up`: `rebuild.sh` has `set -eu`, a `trap` on `EXIT`, calls `drop-staging`, and
    removes both stage A containers.
- **Done when:** `cd platform && pytest modules/dalila_data/tests/test_stage_a_files.py -rs` is green and
  `sh -n ../docker/dalila/rebuild.sh` exits 0.

### U6: Real-dump layout check and documentation

- **Module:** `platform/modules/dalila_data`, repository docs
- **Depends on:** U1 (`STAGING_LAYOUT`, `dump_path()`, marker), U4 (skips accepted)
- **Files:** `platform/modules/dalila_data/tests/test_dump_layout.py`, `README.md`, `.env.example`.
- **Change:**
  - `test_dump_layout.py`, marked `dalila_dump`, skipping when `dump_path()` is absent: reads the dump line by line
    and keeps only the lines between `CREATE TABLE` and the closing `)` of each block (never an INSERT line); parses
    table and column names and MySQL types; asserts the table set equals `STAGING_LAYOUT` and, per table, the
    lowercased column names in order equal the layout, and each MySQL type maps to the layout's `pg_type` by the
    U1 mapping. On failure it reports table and column names only. A second test,
    `test_dump_is_not_modified_by_tests`, records the file's sha256 at module start and checks it again at the end.
  - `README.md`: one row for `dalila_data` in the module table and a short French section "Données Dalila"
    giving the command `sh docker/dalila/rebuild.sh`, what it needs (Docker, the dump at its path), what it
    guarantees (G1, G3, G5) and where the report is (`python -m modules.dalila_data report`). No data value.
  - `.env.example`: commented lines `# DALILA_SOURCE=imported`, `# DALILA_DUMP_FILE=./data/dalila/afi.sql`,
    `# DALILA_MARIADB_PASSWORD=dalila_local`.
- **Tests:** the two above. In CI the dump is checked out, so the layout test runs; in the image it skips under the
  allowed marker.
- **Done when:** `cd platform && pytest modules/dalila_data/tests/test_dump_layout.py -rs` is green (and not
  skipped, on a checkout that has the dump).

### U7: Stage B build and synthetic staging

- **Module:** `platform/modules/dalila_data`
- **Depends on:** U1 (layout, models), U2 (tables), U3 (parsers)
- **Files:** `platform/modules/dalila_data/build.py`, `platform/modules/dalila_data/synthetic.py`,
  `platform/modules/dalila_data/tests/conftest.py`, `platform/modules/dalila_data/tests/test_build.py`.
- **Change:**
  - `synthetic.py`: `SyntheticSet` (dict of table name to list of row dicts keyed by staging column names) and
    `default_set() -> SyntheticSet` with invented rows covering: a zone with a valid point, one with empty
    coordinate strings, one with a zero placeholder, one with non-numeric text; `zone_show` 0, 1 and 2; a
    `datecreation` of three characters; lots with a numeric zone reference, a zero-padded one, one with a trailing
    letter, one pointing to an unknown numeric zone; lot outlines that are a valid square, an open ring, a ring of 3
    tuples, an out-of-range ring, a self-intersecting bow-tie, 3D tuples with e-notation Z, one outline whose pair
    has no lot, and one lot without an outline; services with NULL coordinates and out-of-range ones; an amenity of
    an unknown zone; documents; one indicator with a text zone id; `zone_kml` with one valid polygon document, one
    holding a `<!DOCTYPE`, and one point-only document; one invented row per conversation table. Every free-text
    value contains the sentinel `SYNTH-SENTINEL` so G6 can search for it. Coordinates near (1.0, 1.0) and names like
    `Zone synthétique A`: nothing resembling AFI data. `create_staging(conn, data: SyntheticSet, schema=
    STAGING_SCHEMA)` creates the schema and tables from `STAGING_LAYOUT` (`pg_type` per column) and inserts the
    rows; a `flags_as_boolean=True` option creates the tinyint(1) columns as `boolean` instead, to prove stage B is
    indifferent to the cast.
  - `build.py`: `StagingError(Exception)` (messages: table, column, count; never a value);
    `rebuild(engine, *, source_sha256: str | None = None, _before_commit: Callable[[Connection], None] | None =
    None) -> ImportReport` doing steps 1 to 5 of the Approach; `drop_staging(engine)`; `content_digest(conn) ->
    str` (sha256 over every typed table except `import_runs` and `import_issues`, rows in primary-key order,
    geometry as `ST_AsEWKB` hex); hard invariants of G4 checked before the first `DELETE`. `_before_commit` is a
    test hook called inside the transaction after all writes.
  - `tests/conftest.py`: fixtures `migrated_engine` (temporary database, `migrations.upgrade`, `guarded_engine`) and
    `staged(migrated_engine)` (writes `default_set()` to staging and yields the engine); the `needs_db` marks.
- **Tests:** `test_build.py` (integration):
  - `test_rebuild_builds_every_table`: row counts per typed table equal the synthetic set's; `lot_holders` holds the
    holder columns and `lots` does not; the report's `rows` and `issues` match.
  - `test_geometry_statuses_are_recorded`: each synthetic outline and point gets the status and reason of the
    Approach; the bow-tie is `invalid` with geometry kept and a reason without `[`; unparsable rows have NULL
    geometry; `centroid` only for `ok`; the issue counts by kind match.
  - `test_footprint_match_is_exact`: an outline whose `LOT_NUM` differs from its lot's only by a leading zero stays
    unmatched (`lot_id` NULL) and is counted.
  - `test_zone_references`: zero-padded becomes the integer, trailing letter keeps NULL plus issue, unknown numeric
    kept and counted.
  - `test_rebuild_twice_same_content` (G3), `test_flags_cast_as_boolean_give_same_content` (same digest with
    `flags_as_boolean=True`).
  - `test_failed_validation_keeps_previous_state` (G1, G4): build once, then stage an empty `zones`, then a missing
    column, then a duplicate `LOT_ID`: each raises `StagingError`, and the digest, `import_runs` and
    `import_issues` are unchanged.
  - `test_refuses_bad_staging` (G4), parametrised over every case of G4 including a missing staging schema.
  - `test_failure_mid_write_keeps_previous_state` (G1): `_before_commit` raises; the previous digest and run count
    remain.
  - `test_readers_see_previous_state_until_commit` (G2): `_before_commit` reads `zones` through a second
    connection and sees the previous rows.
  - `test_error_messages_hold_no_values` (G6): every `StagingError` raised above has no `SYNTH-SENTINEL` and no
    synthetic key value in its message.
- **Done when:** `cd platform && pytest modules/dalila_data/tests/test_build.py -rs` is green.

### U8: Imported-schema source adapter

- **Module:** `platform/modules/dalila_data`
- **Depends on:** U1 (Protocol and models), U2 (tables)
- **Files:** `platform/modules/dalila_data/adapters/__init__.py` (empty),
  `platform/modules/dalila_data/adapters/imported.py`,
  `platform/modules/dalila_data/tests/test_imported_source.py`.
- **Change:** `ImportedSchemaSource(engine: Engine | None = None)` implementing every `DalilaSource` method with
  SQLAlchemy Core text queries on `dalila_data.<table>`; geometries returned as `ST_AsGeoJSON(...)::json` and points
  as `ST_X`/`ST_Y`; the orderings of the contract; `zone_code` filters; `state_codes` filter with `= ANY`; a
  `_migrated()` wrapper turning `UndefinedTable` into `RuntimeError("schema dalila_data is not migrated: run python
  -m kernel.migrations upgrade")`, as `proc_execution/adapters/sql.py:30`. It names no table outside
  `EXPOSED_TABLES` and `import_runs`.
- **Tests:** `test_imported_source.py` (integration; its own fixture: temporary database, upgrade, then invented
  rows inserted directly into the typed tables with SQL, independent of U7):
  - `test_list_zones_and_get_zone`: order, `visible_only`, `location` from a stored point, `None` location for
    `missing`, `has_outline`.
  - `test_list_lots_filters_and_order`: by zone, by `state_codes`, the documented order; `get_lot` unknown id gives
    None.
  - `test_lot_footprints_includes_unmatched_outlines_of_the_zone`; `test_geojson_shapes` (Polygon, MultiPolygon).
  - `test_services_amenities_documents_indicators`; `test_last_import_none_then_latest`.
  - `test_unmigrated_database_raises_clear_error`.
  - `test_adapter_reads_only_exposed_tables` (G8): parse `adapters/imported.py` with `ast`; every string literal
    naming a key of `TABLE_LEVELS` names one of `EXPOSED_TABLES` or `import_runs`.
  - `test_service_selects_imported_source` (G10): with the default setting, `service.source()` is an
    `ImportedSchemaSource`.
- **Done when:** `cd platform && pytest modules/dalila_data/tests/test_imported_source.py -rs` is green.

### U9: The command, the consumer test helper, end to end

- **Module:** `platform/modules/dalila_data`
- **Depends on:** U7 (`rebuild`, `synthetic`, fixtures), U8 (reads)
- **Files:** `platform/modules/dalila_data/__main__.py`, `platform/modules/dalila_data/contract.py` (add
  `load_synthetic` only), `platform/modules/dalila_data/tests/test_cli.py`,
  `platform/modules/dalila_data/tests/test_real_import.py`.
- **Change:**
  - `__main__.py`: `main(argv=None) -> int`, argparse, messages in English, copied in shape from
    `kernel/migrations/__init__.py:120`. Subcommands: `rebuild [--source-file PATH] [--keep-staging]
    [--database-url URL]` (hashes the file if given, calls `build.rebuild`, prints one line per table `rows <table>
    <n>` and per issue kind `issue <kind> <n>`, then `content <sha256>`; drops staging in a `finally` unless
    `--keep-staging`); `drop-staging [--database-url]`; `report [--database-url]` (prints the last run's counts).
    On failure prints `rebuild failed: <ExcType>` plus, for `StagingError` only, its message; never the URL,
    never a database error's text; exit 1. `raise SystemExit(main())` under `if __name__ == "__main__"`.
  - `contract.py`: `load_synthetic(engine) -> ImportReport`: `synthetic.create_staging(...)`, `build.rebuild(engine)`,
    `build.drop_staging(engine)`. Docstring: for tests on temporary databases.
- **Tests:**
  - `test_cli.py` (integration, temporary database passed with `--database-url`):
    `test_cli_rebuild_then_contract_reads` (synthetic staging, `main(["rebuild", ...])` returns 0, then
    `contract.list_zones()` / `list_lots()` under `kernel.testing.configured_database(url)` return the synthetic
    zones and lots); `test_cli_drops_staging_after_success_and_failure` (G5; failure by an empty staging `zones`;
    `--keep-staging` keeps it); `test_cli_output_never_contains_row_values` (G6; capture stdout and stderr of a
    success, a `StagingError` failure, and a database-level failure (a conversation-table id beyond the `bigint`
    range, whose PostgreSQL error text would quote the value); no `SYNTH-SENTINEL`, no such id, no `postgresql`
    URL);
    `test_source_file_is_only_hashed` (G9; a temporary file's bytes and mtime are unchanged and `source_sha256`
    equals its sha256); `test_report_prints_counts`; `test_load_synthetic_for_consumers`.
  - `test_real_import.py`, marked `dalila_dump`: on the configured database (read only, like
    `test_migrations_all.py::test_configured_database_matches_migrations`), skips with that marker when
    `contract.last_import()` is None; otherwise asserts the stored `content_sha256` equals `content_digest` recomputed,
    every `EXPOSED_TABLES` count in the report is present, at least one lot outline is `ok`, and prints counts per
    table and per issue kind (counts only).
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_data -rs` is green.

### U10: Health registration

- **Module:** `platform/app`
- **Depends on:** U1 (`health()`), U2 (tables the health query reads)
- **Files:** `platform/app/api.py` (append `"dalila_data"` to `MODULES` at `:25`), `platform/app/access.py` (append
  `"dalila_data"` to `_HEALTH_MODULES` at `:28`).
- **Change:** those two one-word appends; no route, no policy entry beyond the generated health one.
- **Tests:** existing `platform/app/tests/test_access.py:52` (health policy keys equal `MODULES`) and the API health
  tests.
- **Done when:** `cd platform && pytest app -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U4 | No dependency. U1 owns the new module files and `platform/pyproject.toml`; U4 owns the two skip-gate files. |
| 2 | U2, U3, U5, U6 | Each needs only U1 (and U4 for U5, U6). Files disjoint: migrations and `test_migrations_all.py`; `parsing.py`; compose, `docker/dalila/*`; `README.md`, `.env.example`; each its own test file. |
| 3 | U7, U8, U10 | U7 needs U1-U3, U8 needs U1-U2, U10 needs U1-U2. Files disjoint: `build.py`, `synthetic.py`, `tests/conftest.py`; `adapters/*`; `app/api.py`, `app/access.py`. U8's tests build their own fixture so they do not need U7's conftest. |
| 4 | U9 | Needs U7 and U8; the only second editor of `contract.py`, after U1. |

## Test strategy

- **Three points of truth.** The rulings and the G rules above are the spec; the named tests assert behaviour
  (statuses, digests, row presence, what output contains), not internal structure; the code is written from the
  Approach. The parsers are tested at every boundary named in the Approach (ranges inclusive at ±180/±90, minimum
  4 tuples, KML size cap, four-digit year, flag values).
- **What runs where.**
  - Pure tests (U1, U3, U4): everywhere.
  - Integration tests (U2, U7, U8, U9) need PostgreSQL with PostGIS: present in CI (compose image) and in the image
    tests (same image). Marked `integration` with the existing `skipif(not db_available())`, which never skips there.
  - `dalila_dump` tests (U5, U6, `test_real_import.py`): in CI the dump, compose file and `docker/dalila/` are
    checked out, so U5's and U6's tests run; `test_real_import.py` skips (no import on CI's database), which the
    gate accepts after U4. In the image tests all of them skip under the accepted marker (files kept out by
    `.dockerignore` and the Dockerfile).
- **Stage A** is not reachable by CI or the image tests (no MariaDB, no pgloader, no Docker inside the container).
  It is exercised by the dispatcher running the one command on the host (Verification 2 and 3). This is ruling
  25-1's split, stated so nobody expects CI to cover it.
- **Commands.** Per unit as written. Whole gate: `cd platform && lint-imports && AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.

## Edge cases

- First run on a migrated, empty schema: `last_import()` is None, health `ok` with `imported: False`.
- Same dump twice: identical typed tables and digest (G3); a second command run while the first holds the advisory
  lock waits for it.
- Staging left behind by a crashed run: the next pgloader run drops it before loading; `rebuild.sh` drops it on
  exit; `rebuild` refuses a staging schema that lacks a table or column.
- Empty source tables (`zone_kml`, `zone_indicateurs` today): built as empty tables, counted as 0, no error.
- A `tinyint(1)` flag holding 2: NULL plus `bad_flag`.
- `zones` with a duplicate `code_zone` (possible: no key in the source): abort, previous state kept.
- Unsigned bigint ids beyond PostgreSQL `bigint`: the insert fails, the transaction rolls back (G1).
- Points exactly on 180/-180 and 90/-90 accepted; a ring of exactly four tuples accepted.
- KML with a DOCTYPE or entity: refused without parsing.
- Lots whose zone reference has a trailing letter, and outlines whose lot number format differs: kept, counted, not
  matched.

## Project rules

- **Numbers from code.** All counts, statuses and geometries come from parsers and SQL; no model is called.
- **Humans decide.** Not touched: nothing is awarded, sent or signed; the import changes only this module's tables.
- **Data protection.** Conversation tables and lot holders are stored at level `personal`, never read by the
  contract (G8), never sent anywhere. No model call. The repository, plan, tests and commits hold no AFI value
  (G6, synthetic rows only); pgloader logs are not to be pasted into issues (comment in `rebuild.sh`).
- **Documents and pages are data.** KML text is parsed as data with DOCTYPE and entities refused and a size cap.
- **Module boundaries.** `dalila_data` imports only `kernel.*`; consumers import `modules.dalila_data.contract`
  only; registered in import-linter (U1). Its SQL names only its own schema and its staging schema.
- **No secret in the repo.** Passwords come from `${...:-local default}` like the existing compose services;
  `.env.example` lists the variables commented.
- **Citations, languages.** Not touched (no legal text, no screen).

## Interaction surface

- **Consumers of the new contract (future):** #26 domain tools (lot search, grouping, proximity, ranking, service
  cards): uses `list_lots`, `get_lot`, `Lot.centroid`, `zone_services`, `zone_amenities`, `list_zones`. Spatial
  queries in SQL (nearest port, radius search) can only run inside this module, because
  `app/tests/test_schema_isolation.py:49-80` forbids other modules' SQL on schema `dalila_data`; #26 adds those
  functions to this contract. #27 activity rules: `list_zones`, `zone_documents` (`doc_type`). #28 ontology: the
  model classes. D1-09 map: `lot_footprints`, `zone_outline` (GeoJSON). Rassed R1-15 zone list
  (`docs/PLAN.md:162`): `list_zones`. Their tests can call `load_synthetic(engine)` on a temporary database.
- **Stable for them:** model field names, function names and orderings above; status values; `EXPOSED_TABLES`.
  The meaning of lot state, nature and step codes is not in the dump: #26 needs it from AFI (non-blocking here).
- **Module boundaries:** new independence entry; no other module imports `dalila_data` yet.
- **Schema:** new schema `dalila_data` with 16 tables (U2), listed in `EXPECTED_RELATIONS`; transient schema
  `dalila_data_staging` exists only during a command run. While it exists (or if a run crashed before cleanup),
  `kernel/tests/test_migrations_all.py::test_configured_database_matches_migrations` fails on the configured
  database (`schema_differences`, `:66-71`); `rebuild.sh` cleans up, and `drop-staging` repairs by hand.
- **Shared files:** `platform/pyproject.toml` (two appended lines, U1), `platform/kernel/tests/test_migrations_all.py`
  (one line, U2; PR #115 also edits that dict), `docker-compose.yml` (three services appended, U5; #13 may append a
  service too, a trivial merge), `platform/app/api.py` and `platform/app/access.py` (one word each, U10),
  `platform/kernel/pytest_skip_gate.py` (U4). `platform/kernel/config.py` and `platform/kernel/tests/test_config.py`
  are not touched. Nothing under `platform/modules/voice`, `platform/app/voice.py` or `platform/modules/inference`.
- **Roles:** no route; `/health/dalila_data` is public like every module's health (`app/access.py:37`).
- **Events and jobs:** none. The import is a manual command, not a scheduled job.
- **Screens:** none in this issue.

## Risks and open questions

- No `BLOCKING` question. pgloader is kept (ruling 25-1) and nothing found makes it unworkable.
- Risk: the pgloader load file and the MariaDB healthcheck can only be proven by the dispatcher's Docker run. If
  the pinned pgloader tag does not exist or a WITH/CAST clause is rejected, the dispatcher fixes the tag or the
  clause in `docker/dalila/staging.load` and records it; stage B is unaffected because it reads text. If pgloader
  turns out unable to read this MariaDB at all, that becomes a `BLOCKING` question for the decision-maker, not a
  silent replacement.
- Non-blocking: data levels of the domain tables are set to `internal` (fail-safe). If Dalila must send zone and
  lot facts to an external model, the decision-maker may lower them to `public`; assumed `internal` until then.
- Non-blocking, for #26: the meaning of lot `state_code`, `nature_code`, `step_code`, `valid_code` and
  `zones.zone_type` is not in the dump; this module exposes the raw codes.
- Non-blocking: points outside the country are kept (valid WGS84). A plausibility box, if wanted, belongs to #26.
- Non-blocking: `docs/PLAN.md:48` is stale about PostGIS; not edited here.
- Open blocker issues: none (#3 is closed).

## Verification

1. Gates, from `platform/`: `lint-imports` and `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`; then the image tests
   (`/dockerize-local`), where only `dalila_dump` items may skip.
2. The one command, by the dispatcher on the host, twice: `docker compose up -d --wait postgres`, then
   `sh docker/dalila/rebuild.sh`; expect exit 0, `rows ...`, `issue ...` and `content <sha>` lines; run it again
   and expect the same `content` line. Then `docker compose run --rm --no-deps dalila-import python -m
   modules.dalila_data report`, and check no `dalila_data_staging` schema remains and no `dalila-mariadb` container
   is left (`docker compose --profile dalila-import ps -a`).
3. Failure path: `DALILA_DUMP_FILE=<an invented, deliberately broken .sql file outside the repo> sh
   docker/dalila/rebuild.sh` exits non-zero; `report` still shows the previous `content` line; no staging schema.
4. Regression signals after merge: `/health` degraded because of `dalila_data`; `test_migrations_all` failing on a
   leftover staging schema; a `dalila_dump` test failing in CI after a new dump is dropped in (layout changed).

## Out of scope

Domain tools and spatial queries (#26), activity rules and OCR (#27), ontology (#28), knowledge-base indexing of
`chatbot_sources` and `chatbot_knowledge` (#29, #31), any HTTP route or screen, a live connection to AFI's MariaDB
(`docs/PLAN.md:243`), the meaning of AFI's status codes, and repairing geometry.

## Design review

Filled in by the planner after the Codex audit and red team.
