# Dalila: domain tools for lots, proximity, ranking, services and incentives

- **Issue:** #26
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_data` (new contract functions: lot search and distance queries),
  `platform/modules/dalila_tools` (new module: the tools), `platform/pyproject.toml` (import-linter list, package
  data)
- **Plan item:** D1-02 (`docs/PLAN.md:115`)
- **Base:** branch `issue-25-dalila-dump-import` at `739a341` (not `origin/main`): this issue extends the
  `dalila_data` module that #25 builds and is stacked on it (ruling 26-1). The pull request targets `main` once #25
  is merged, and says so.
- **Branch / worktree:** `issue-26-dalila-domain-tools-lots` at
  `/home/godsliker/AFI-wt/issue-26-dalila-domain-tools-lots`
- **Date:** 2026-11-28

## Context

Dalila, the investor advisor, must answer questions such as "which lots of about 5,000 square metres are there near
a port", "how far is this zone from the airport", "rank three lots for my project", "what services does this zone
have", and "which incentives could my project get". D1-02 asks for these as computed tools: lot search and grouping,
proximity to port, airport and station, ranking, service sheets, incentives and project qualification, each
returning computed facts tested on real cases. A later conversation (#30, through the agent skeleton
`modules.agent`) will call them; this issue builds the tools, not the conversation.

The decision-maker's rulings 26-1 to 26-9 (issue comment of 28 Nov) bind this plan: every tool is code, no language
model; each result names the rows it came from; spatial queries are new functions of `dalila_data`'s contract; a
distance comes from AFI's recorded value or a geodesic computation between valid geometries and says which, a
missing or invalid location gives "unknown", and a straight-line distance is labelled as such; ranking is a
deterministic rule whose weights live in a configuration file marked `to_confirm`, explained by its parts;
incentives and qualification come only from a catalogue whose entries are labelled and cited, and a part with no
written source is a `BLOCKING` question; holder and conversation tables are never read; tests on invented rows plus
`dalila_dump` checks on the real import (counts and shapes only); ontology, conversation and map are out.

The dump is confidential. This plan describes it by shape only: table and column names, types, and counts.

## Current state

**The data module this issue extends** (`platform/modules/dalila_data`, built by #25):

- Contract read functions, one per Protocol method: `contract.py:174-188` (`DalilaSource`), wrappers `:191-243`
  (`list_zones`, `get_zone`, `list_lots(zone_code, *, state_codes)`, `get_lot`, `lot_footprints`, `zone_outline`,
  `zone_services`, `zone_amenities`, `zone_documents`, `zone_indicators`, `last_import`), `health()` `:246`,
  `load_synthetic(engine)` `:251-267` (test helper; refuses a database holding a real import).
- Models are frozen (`contract.py:49-50`): `GeoPoint(lon, lat)` `:53`, `Zone` `:58-78` (raw `zone_type`,
  `regional_development`, `governorate_id`, prices, `visible`, `location`, `location_status`), `Lot` `:81-102` (raw
  `nature_code`, `state_code`, `step_code`, `valid_code`, three areas, `footprint_status`, `centroid`),
  `ZoneService` `:119-130` (`category: str`, `distance_km: Decimal | None`, `source`, `manual`, `location`,
  `location_status`), `ZoneAmenity` `:133-143` (`distance`, free-text `unit`), `ZoneDocument` `:146`,
  `ImportReport` `:165-171` (`run_id`, `content_sha256`, counts).
- `EXPOSED_TABLES` `contract.py:43-46` excludes `lot_holders` and the chatbot tables (`TABLE_LEVELS` `:24-41`).
- Adapter `adapters/imported.py`: every query qualifies `dalila_data.<table>` and binds values; geometry is
  returned only when its status is `ok` (`:73-79`, `:94-96`, `:150-151`); a lot's centroid comes from its one
  footprint through a LATERAL join (`:98-100`); zone-scoped lookups never return a row whose zone code was
  withheld (`:4`, `:113`). Array parameters are bound with `bindparam(..., type_=ARRAY(Integer))` (`:104-105`).
- Geometry columns are `public.geometry(<type>, 4326)` (`migrations/dalila_data_0002_tables.py:17-23`, `:220`):
  `zones.location` Point, `zone_services.location` Point, `lot_footprints.footprint` Polygon and `.centroid` Point;
  GIST indexes on those four (`:222-224`). Unique (`zone_code`, `category`) on `zone_services` (`:117`): at most one
  service row per category per zone. `zone_amenities` has no unique key.
- The centroid is computed by PostGIS at build time only for `ok` footprints
  (`build.py:462`, `public.ST_Centroid(footprint) WHERE footprint_status = 'ok'`); invalid and unparsable outlines
  have none.
- Build code calls PostGIS schema-qualified (`build.py:462` `public.ST_Centroid`); PostGIS lives in schema
  `public` (`platform/kernel/migrations/versions/kernel_0001_extensions.py:11-12`).
- Synthetic set used by `load_synthetic`: 8 zones, 12 lots; services with invented categories `school`, `hospital`,
  `port` (`synthetic.py:94-97`), amenities with unit `km` (`synthetic.py:100-103`).

**The real import, by shape** (counts only, from the table definitions and a count-only parse): 185 zones, 6,579
lots, 5,354 lot outlines, 1,628 service rows, 1,501 amenity rows; zone outlines and zone indicators are empty.
`zone_services.categorie` is `varchar(20)` with 11 distinct values and one distinct `source` value; 1,625 rows
carry a recorded `distance_km` and a point, 3 do not; 148 of 185 zones have at least one service row.
`zone_commodites` has 11 distinct amenity ids, 93 distinct French labels and 14 distinct unit strings, no reference
table and no unique key. `zones.zone_type` has 3 distinct values; lots have 13 distinct state codes, 15 nature
codes, 6 step codes, 5 validity codes. The dump has no column comment and no table that explains any code, and no
table about incentives, sectors or activities.

**Interfaces the tools must fit:**

- Agent tools (`platform/modules/agent/contract.py:253-337`): `ToolSpec(name, description, input_model,
  output_model, func, level, effect="read", ...)`. Every input field that is not a context parameter must be `int`,
  `Decimal`, `date`, `str` or Optional of one (`_bindable` `:199-205`, enforced `:315-316`): no list, bool, float or
  Literal argument. Output field names must be digit-free unless mapped in `view_names` (`:334-336`). The name may
  not contain a decision word (`FORBIDDEN_TOOL_WORDS` `:51`). The agent calls
  `tool.func(**{name: getattr(validated, name) ...})` (`platform/modules/agent/tools.py:155`): keyword arguments
  named like the input model's fields.
- No provenance model exists anywhere: `kernel/results.py` `RuleResult.source` is free text; `RuleKind`
  (`kernel/results.py:6`, legal / contractual / internal / recommendation) and `RuleStatus` (`:7`, active /
  to_confirm / inactive) are the shared vocabulary for labelled rules.
- Labelled-rule and to_confirm prior art: `data/rassed/rules/holidays_tn.yaml` (top-level `status: to_confirm`,
  `source:`), loaded with `yaml.safe_load` (`platform/modules/proc_rules/adapters/holidays.py:25`); PyYAML is a
  dependency (`platform/pyproject.toml:23`). A YAML file inside a module folder ships in the image (Dockerfile copies
  `platform/modules`, `.dockerignore` admits it) and is declared as package data like
  `"modules.inference" = ["registry.yaml"]` (`platform/pyproject.toml:46-47`); anything under `data/dalila/` never
  reaches the image.

**Module rules:**

- `platform/app/tests/test_architecture.py:15-19`: each module folder needs `__init__.py`, `contract.py`,
  `service.py`, `tests/__init__.py`. `platform/app/tests/test_schema_isolation.py` requires a `migrations/` folder
  with one root revision `<m>_0001` (a module without tables still creates its empty schema, as
  `platform/modules/agent/migrations/agent_0001_schema.py` does) and flags, in every `.py` file of another module
  (tests included), any non-f-string literal that starts with an SQL verb (`:27`) and names `dalila_data.<x>`
  (`:87`). So `dalila_tools` may import `modules.dalila_data.contract` and mention the name in prose, but never run
  SQL on that schema, not even in tests.
- `platform/kernel/tests/test_migrations_all.py:34`: `EXPECTED_RELATIONS` gives every owner `{"alembic_version"}`
  by default, so a new module without tables needs no edit there.
- Import-linter independence list: `platform/pyproject.toml:69-75` (ends with `"modules.agent",
  "modules.dalila_data",` at `:74`).
- `agent` is in that list but not in `app/api.py` `MODULES` (`:26-35`) nor `app/access.py` `_HEALTH_MODULES`
  (`:28-32`): a module may have no health route.

**Tests:**

- `platform/modules/dalila_data/tests/test_imported_source.py`: module fixture `engine` (`:83-93`,
  `temporary_database()`, `guarded_engine`, `migrations.upgrade`, then `_fill(conn)` inserting invented rows with
  SQL, `:31-80`; points as `ST_GeomFromText(:w, 4326)` under a status); `test_adapter_reads_only_exposed_tables`
  (`:250-270`) parses `adapters/imported.py` statically and calls a hardcoded method list, capturing statements and
  requiring `FROM`/`JOIN` to be followed by `dalila_data.` (`:267`); `test_every_query_is_parameterised`
  (`:283-296`) is also a hardcoded list.
- `platform/modules/dalila_data/tests/test_real_import.py:1-24`: `pytestmark = pytest.mark.dalila_dump`; a module
  fixture skips when the database is unreachable, unmigrated or never imported. The skip gate accepts
  `dalila_dump` (`platform/kernel/pytest_skip_gate.py:14`); the marker is registered at `platform/pyproject.toml:57`.
  CI runs `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` (`.github/workflows/tests.yml:15`, `:43`) and imports nothing,
  so `dalila_dump` checks skip in CI and in the image; they run on a developer's or the dispatcher's imported
  database.
- `kernel.testing.configured_database(url)` (`platform/kernel/testing.py:123`) points `kernel.db.get_engine()` at a
  temporary database, so `modules.dalila_data.contract.*` read it (used in `test_cli.py:84-88`, `:214-220`).
- Integration marking: `pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), ...)]`
  (`test_imported_source.py:18`).

**What does not exist** (and this plan builds it, or names it as a question):

- No distance code anywhere under `platform/`: no `ST_Distance`, no `geography` cast, no geodesic library.
- No lot search beyond `list_lots(zone_code, state_codes)`, no grouping, ranking, service sheet, catalogue or
  incentive code; no `dalila_tools` module; no consumer of `modules.dalila_data.contract` outside its module.
- No batch read of amenities across zones (`zone_amenities(zone_code)` reads one zone per call, and the adapter
  opens and disposes an engine per call, `adapters/imported.py:54-62`).
- No meaning for lot state, nature, step and validity codes, `zone_type` or `regional_development` anywhere in the
  repository or the dump. The amenity-id meanings are known only from the dispatcher's answer to Q1 (below).
- **No written source on investment incentives or project qualification anywhere in the repository**: no law,
  decree, article, version, guide or catalogue. Only plan lines name the feature (`docs/PLAN.md:115`, `:136`); the
  eval sets (`eval/dalila/`) hold no incentive or qualification question (Q2, ruled: entries move to #132).

**Answers from the dispatcher, who looked at the imported data (vocabulary only):**

- `zone_services` holds OpenStreetMap points of interest, not ports or airports. Its 11 categories are exactly
  `bank`, `clinique`, `college`, `ecole`, `faculte`, `hospital`, `hotel`, `lycee`, `parking`, `poste`, `restaurant`;
  `source` has the single value `osm` (OpenStreetMap); one row per category per zone on 148 zones, with a valid
  point and a `distance_km` on almost every row.
- Port, airport and station are in `zone_commodites` (`zone_amenities`), identified by `amenity_id`, with a
  recorded distance and, as label, the facility's name (not its kind). Mapping, inferred from how AFI's
  application displays these amenities (not from a data dictionary, so `to_confirm`): 1 airport, 2 port, 3 railway
  station, 4 motorway, 5 main road (GP / RN), all five with unit `km` and a distance on 132 zones; 6 electricity
  (kVA per hectare), 7 drinking water (m3 per day per hectare), 8 natural gas (bar), 10 maintenance (GMG, value
  active or not), 11 telephone network (pairs), 12 sanitation (OTC, value a status). Labels of 1 to 5 are free text
  typed by AFI with spelling variants of the same place; they are returned as recorded, trimmed, and variants are
  never merged.
- Amenities have no geometry: proximity to port, airport and station is AFI's recorded distance only. A geodesic
  distance is possible only for the OSM services, which have points.
- Every recorded distance (services and amenities) is labelled `as_recorded`: how AFI measured it is unknown, and
  it is never called a road or a straight-line distance.
- No ranking criteria anywhere: the only expectation is "trois lots classés" (`docs/PLAN.md:119`).

## Approach

**Two modules, one boundary.** `dalila_data` gains four read functions that need SQL on its schema (lot search,
amenities of many zones in one read, zone-to-service and lot-to-service distances), and nothing else. A new module
`dalila_tools` ("Outils métier", D1-02) holds every tool: it reads only through `modules.dalila_data.contract`,
applies the configuration and the catalogue, and returns typed results with their sources. `dalila_data` stays the
owner of facts and of SQL; `dalila_tools` owns choices (ranking weights, which amenity id is an airport) and their
explanation.

**Two kinds of distance, never mixed.** Port, airport and station come from amenities (ids 1, 2, 3): AFI's recorded
distance only, with the facility's name; amenities have no geometry, so no geodesic distance exists for them. The
OSM services (bank, hospital, school and the rest) carry a point: for them the tools give both AFI's recorded
distance and a geodesic straight-line distance from the zone point or the lot centroid. Every recorded value is
`as_recorded` (measurement method unknown); every computed value is `geodesic` (straight line on WGS84, not a road
distance).

### Rules the tools guarantee, each with the test that fails if broken

Test files are under `platform/modules/dalila_tools/tests/` unless they say `dalila_data`.

- **T1 Code only.** No tool calls a model; `dalila_tools` imports nothing from `modules.inference`,
  `modules.agent` (outside tests) or any network client. `test_contract.py::test_no_model_or_network_import`
  (parses every non-test `.py` file of the module with `ast`; fails on an import of `modules.inference`,
  `modules.agent`, `httpx`, `requests`, `urllib.request`).
- **T2 Every result names its rows and its data version.** Each tool result carries `data_version` (import run id,
  content digest, finished time) and every fact-bearing item carries `sources: list[RowRef]` naming the table, the
  identifying column and its value. Every count, and every fact read from the presence or absence of rows, carries
  a `CountSource` (the rows counted, or a stated aggregate citation; "Citation rule for counts and sets" below).
  Every scalar fact of a zone sheet has a `FieldCitation`. `test_provenance.py::test_count_source_rule`,
  `test_search.py::test_every_lot_cites_its_rows`, `test_search.py::test_counts_cite_their_rows`,
  `test_proximity.py::test_each_fact_cites_its_rows`, `test_ranking.py::test_each_part_cites_its_rows`,
  `test_sheets.py::test_every_line_cites_its_row`, `test_sheets.py::test_every_sheet_field_has_a_citation`.
- **T3 One data version per result.** A tool reads `last_import()` before and after its reads; if no import is
  recorded it raises `DataNotImported`; if the run id changed in between it reruns once, then raises
  `DataChanged`. `test_provenance.py::test_no_import_raises`, `::test_change_during_read_retries_once_then_raises`.
- **T4 A distance is never estimated.** Each distance fact says `method` `as_recorded` (AFI's stored value:
  `zone_services.distance_km`, or an amenity's `distance` whose trimmed unit is the configured `km`; how AFI
  measured it is unknown and it is never called road or straight-line) or `geodesic` (PostGIS distance on the
  WGS84 ellipsoid between two points whose status is `ok`; a straight line, not a road distance). No geodesic value
  is ever produced for an amenity (no geometry). Without a usable value the fact is `unknown` with a reason from a
  closed set, and `km` is None; no unit is converted. `dalila_data/tests/test_spatial.py::test_geodesic_needs_two_ok_points`,
  `test_proximity.py::test_amenity_unknown_reasons`, `test_proximity.py::test_service_unknown_reasons` (both
  parametrised per reason), `test_proximity.py::test_amenity_facts_are_never_geodesic`.
- **T5 Codes are not interpreted.** No tool maps a state, nature, step, validity, zone type or regional-development
  code to a meaning; codes are returned and filtered as the integers AFI stores, and every result that carries codes
  says `code_meanings="undocumented"`. `test_search.py::test_codes_pass_through_unchanged`.
- **T6 Only visible, known zones are served.** Tools never return a lot or a zone whose zone is hidden
  (`visible` false), absent from `zones`, or withheld (zone code NULL); searches count such lots by reason, and a
  direct request for one raises `SubjectNotFound` with that reason. `test_search.py::test_exclusions_counted`,
  `test_sheets.py::test_hidden_withheld_and_unknown_subjects_refused`.
- **T7 Ranking is deterministic, explained and bounded.** Same inputs, same configuration, same data: same order
  and same scores, computed in `Decimal`; ties broken by zone code, lot number, lot id; each score equals the sum of
  its parts' contributions exactly; an unknown criterion contributes zero and is shown as unknown, never imputed;
  `score <= max_score` always (weights have at most 4 decimal places, sub-scores are rounded down to 4, products
  and sums are exact, so no rounding can lift a score above its maximum). `test_ranking.py` (boundaries, ties,
  sum, unknown, `test_score_never_exceeds_max_score`), `test_config.py` (weight precision).
- **T8 Choices come from files marked as such.** Weights, caps, the area column, the amenity-id mapping, the
  known service categories and the plausibility box come from `config/tools.yaml`, validated at load; every result
  built from it carries a `ConfigRef` with the file's digest and status (`to_confirm` today). `test_config.py`.
- **T12 Facility names are returned as recorded.** Amenity labels are returned trimmed of surrounding whitespace
  and otherwise unchanged; two rows whose labels differ only by accents, case, spacing or a typo stay two
  facilities, each with its own row; nothing merges, normalises or deduplicates them.
  `test_proximity.py::test_label_variants_are_not_merged`, `test_sheets.py::test_amenity_labels_trimmed_only`.
- **T9 Catalogue entries are never presented beyond their source.** An entry without a full citation (text,
  article, version) cannot be `active`; a `to_confirm` entry is evaluated but presented as `to_confirm`; an
  `inactive` entry is never evaluated. `test_catalogue.py::test_entry_without_citation_cannot_be_active`,
  `::test_to_confirm_entry_is_marked`, `::test_inactive_entry_is_skipped`.
- **T10 Personal data stays out.** `dalila_tools` reads only `modules.dalila_data.contract` (whose models carry no
  holder or conversation field, #25's G8), and its result models carry none of the personal field names.
  `test_models.py::test_no_personal_field_in_any_result`.
- **T11 Agent-ready.** Each tool in `contract.TOOLS` builds a valid `modules.agent.contract.ToolSpec`
  (`level="internal"`, `effect="read"`), its function's keyword parameters equal its input model's fields, and an
  `AgentSpec` holding all nine tools, one route per tool, validates as the agent skeleton on this base defines it
  (at most `MAX_DECIDED_PARAMS` = 8 non-context parameters per route, `platform/modules/agent/contract.py:32`,
  `:405-416`). Every input model therefore has at most 8 fields. `test_models.py::test_every_input_fits_the_agent`
  (U2, with placeholder callables), `test_contract.py::test_every_tool_fits_the_agent_tool_spec`,
  `test_contract.py::test_all_tools_register_in_one_agent_spec` (U9, with the real functions).

### Additions to `dalila_data` (U1)

New contract names (in `platform/modules/dalila_data/contract.py`), each a Protocol method of `DalilaSource`, a
module-level wrapper like the existing ones, and an `ImportedSchemaSource` method:

```python
AreaColumn = Literal["area_subdivided", "area_staked", "area_sold"]
LotExclusion = Literal["zone_withheld", "zone_unknown", "zone_hidden"]

class LotFilter(_Model):
    zone_codes: list[int] | None = None        # None: no filter; []: matches nothing
    governorate_ids: list[int] | None = None
    state_codes: list[int] | None = None
    nature_codes: list[int] | None = None
    step_codes: list[int] | None = None
    area_column: AreaColumn = "area_subdivided"
    min_area: int | None = None                 # inclusive; a NULL area fails any bound
    max_area: int | None = None                 # inclusive
    with_footprint_only: bool = False           # footprint_status == 'ok'
    visible_zones_only: bool = True

class LotSearch(_Model):
    lots: list[Lot]                             # order: zone_code, lot_number, lot_id
    total: int                                  # matches before the limit
    excluded: dict[LotExclusion, int]           # see below; reasons with a zero count are omitted

class ServiceDistance(_Model):
    subject_kind: Literal["zone", "lot"]
    subject_id: int                             # zone code or lot id
    zone_code: int
    service_id: int
    category: str
    service_name: str | None = None
    recorded_km: Decimal | None = None          # zone_services.distance_km as stored
    source: str
    manual: bool
    subject_point: GeoPoint | None = None       # zone location, or the lot's footprint centroid; only when ok
    subject_point_status: GeometryStatus        # zones.location_status, or the lot's footprint_status ('missing' without outline)
    service_point: GeoPoint | None = None
    service_point_status: GeometryStatus
    geodesic_m: float | None = None             # only when both statuses are 'ok'

def search_lots(filter: LotFilter, *, limit: int | None = None) -> LotSearch: ...
def list_zone_amenities(zone_codes: Collection[int],
                        amenity_ids: Collection[int] | None = None) -> list[ZoneAmenity]: ...
def zone_service_distances(zone_codes: Collection[int],
                           categories: Collection[str] | None = None) -> list[ServiceDistance]: ...
def lot_service_distances(lot_ids: Collection[int],
                          categories: Collection[str] | None = None) -> list[ServiceDistance]: ...
```

- **Search.** Base set: lots matching the non-zone filters (codes, area bounds on `area_column`, footprint). Then:
  a lot whose `zone_code` is NULL is excluded as `zone_withheld`; a lot whose `zone_code` is absent from `zones` as
  `zone_unknown`; a lot whose zone has `visible` false, when `visible_zones_only`, as `zone_hidden`. Zone filters
  (`zone_codes`, `governorate_ids`) then select among the rest. Exclusion counts: `zone_hidden` counts lots of
  hidden zones that also pass the zone filters; `zone_unknown` counts only when `governorate_ids` is None, and only
  lots whose code is in `zone_codes` when that is set; `zone_withheld` counts only when both zone filters are None
  (a withheld lot cannot be attributed to a zone). `ValueError` (nothing read) for `min_area > max_area`, a negative
  bound, or `limit < 1`. All values bound; lists bound as integer arrays.
- **Amenities of many zones.** `list_zone_amenities` returns the existing `ZoneAmenity` model for every amenity row
  whose `zone_code` is in `zone_codes` and, when given, whose `amenity_id` is in `amenity_ids`; order `zone_code`,
  `amenity_id`, `id` (the per-zone order of `zone_amenities`, `adapters/imported.py:161`); values exactly as stored
  (no trimming at this level); empty `zone_codes` returns `[]` without a query. One query, so ranking over thousands
  of lots reads amenities once.
- **Distances.** One row per (subject, service row of the subject's zone whose category is in `categories`, or
  every category when None). Zone subjects use `zones.location`; lot subjects use the lot's footprint centroid
  (same LATERAL choice as `_lots`, `adapters/imported.py:98-100`) and the lot's `zone_code`; a lot with a NULL
  `zone_code`, an unknown zone or an unknown id gives no row. `geodesic_m` is
  `public.ST_Distance(a::public.geography, b::public.geography)` (spheroid by default, so a geodesic on WGS84),
  computed in a `CASE` only when both statuses are `ok`. Points returned as `ST_X`/`ST_Y` only when `ok`. Order:
  `subject_id`, `category`, `service_id`. Empty `zone_codes`/`lot_ids` returns `[]` without a query.
- The adapter's SQL names only `zones`, `lots`, `lot_footprints`, `zone_services`, `zone_amenities` (all in
  `EXPOSED_TABLES`). Visibility is not applied by the amenity and distance functions (callers pass subjects they
  already filtered).

### The `dalila_tools` module (U2 to U9)

Layout: `models.py` (every input and output model, error and constant), `contract.py` (re-exports the models,
`SCHEMA = None`, `health()`, and, written last, one keyword-argument function per tool and `TOOLS`), `service.py`
(the data seam and the configuration seam), `provenance.py`, `config.py`, `config/tools.yaml`, `search.py`,
`proximity.py`, `ranking.py`, `sheets.py`, `catalogue.py` (with its own catalogue seam), `config/catalogue.yaml`,
`migrations/dalila_tools_0001_schema.py` (empty schema, as `agent_0001_schema.py`), `README.md` (French). No HTTP
route, no health route (as `agent`): that keeps `app/api.py`, `app/access.py` and `app/tests/test_access.py`
untouched, which #31 also edits. `health()` is static, as `agent`'s (`platform/modules/agent/service.py:19`):
`ModuleHealth(module="dalila_tools", status="ok", db_schema=None)`; it reads no file of a later unit.

**Build order rule.** No unit's code or tests import, even lazily, a file that a later wave writes. The models come
first (U2); configuration, provenance and the seams next (U3); the tools after (U4 to U8), each importing only
earlier files; the contract's tool functions and `TOOLS`, which import every tool file, come last (U9).

**Seams for tests.** `service.reads()` returns the object the tools read from: by default the module
`modules.dalila_data.contract`; `service.use_reads(obj)` is a context manager that substitutes any object with the
same function names (tests pass small in-memory fakes, so tool logic is tested without a database and without SQL
on `dalila_data`). `service.config()` returns the validated `ToolsConfig` loaded once from `config/tools.yaml`
(with its `ConfigRef`); `service.use_config(cfg, ref)` substitutes one. The catalogue has its own seam in
`catalogue.py` (`catalogue.current()`, `catalogue.use_catalogue(cat, ref)`), so `service.py` never imports it.

**Shared models** (`models.py`, re-exported by the contract; all frozen; no digit in any output field name, T11):

```python
TOOL_LEVEL: DataLevel = "internal"
MAX_LISTED_ROWS = 50
DistanceKind = Literal["port", "airport", "station"]
SourceTable = Literal["zones", "zone_outlines", "lots", "lot_footprints", "zone_services", "zone_amenities",
                      "zone_documents", "zone_indicators"]

class RowRef(_Model): table: SourceTable; column: str; value: str      # e.g. lots / lot_id / "12"
class AggregateRef(_Model):                 # a stated aggregate citation, used instead of listing rows
    kind: Literal["aggregate"] = "aggregate"
    table: SourceTable
    filter: str                             # plain words, e.g. "zone_code = 12 and state_code = 3"
    count: int
class CountSource(_Model):                  # the citation of a count or of a fact read from a set of rows
    rows: list[RowRef]                      # every row counted, when 1 <= count <= MAX_LISTED_ROWS
    aggregate: AggregateRef | None = None   # otherwise (0 rows, or more than MAX_LISTED_ROWS), and rows is empty
class FieldCitation(_Model): field: str; source: CountSource
class DataVersion(_Model): run_id: str; content_digest: str; finished_at: datetime
class ConfigRef(_Model): file: str; digest: str; status: Literal["to_confirm", "confirmed"]
class Citation(_Model): text: str; article: str; version: str
class CatalogueRef(_Model): entry_id: str; label: RuleKind; status: RuleStatus; citation: Citation | None
class ExcludedCount(_Model): reason: str; count: int

class DataNotImported(RuntimeError): ...
class DataChanged(RuntimeError): ...
class SubjectNotFound(LookupError):   # .reason in {"not_found", "zone_withheld", "zone_unknown", "zone_hidden"}
class ConfigError(ValueError): ...
```

Row references: a lot cites `lots/lot_id`, its zone `zones/code`, its outline `lot_footprints/lot_id` (unique: one
outline per lot by the exact pair match of #25) when the outline status is not `missing`; a service
`zone_services/id`; an amenity `zone_amenities/id`; a document `zone_documents/id`; an indicator
`zone_indicators/id`; a zone outline `zone_outlines/zone_code`. Results never carry a free-text "source" string in
place of these.

**Citation rule for counts and sets (T2).** A count, or a fact that comes from the presence or absence of rows,
cites a `CountSource`: the rows counted when there are between 1 and `MAX_LISTED_ROWS` (50) of them; otherwise a
stated aggregate citation (`AggregateRef`: table, filter in plain words, count, `kind="aggregate"`), never the
zone row alone. `CountSource` is valid only with exactly one of the two filled (model validator; `rows` length
equal to the count it stands for is asserted by the tests).

**Configuration** (`config/tools.yaml`, validated by Pydantic models with `extra="forbid"` in `config.py`; digest =
sha256 of the file bytes). Content to write, verbatim:

```yaml
# Choix de l'équipe pour les outils Dalila, à confirmer par l'AFI. Rien ici n'est une règle légale.
status: to_confirm
source: "Valeurs de départ choisies par l'équipe ; à confirmer par l'AFI."
lots:
  area_column: area_subdivided        # colonne de surface du lot ; unité non documentée dans le dump
search:
  default_limit: 20
  max_limit: 200
amenities:
  # Correspondance déduite de l'affichage de l'application de l'AFI, pas d'un dictionnaire de données.
  status: to_confirm
  kinds:                              # amenity_id -> nature de l'équipement
    1: airport
    2: port
    3: station                        # gare ferroviaire
    4: motorway
    5: main_road                      # route principale (GP / RN)
    6: electricity                    # kVA par hectare
    7: drinking_water                 # m3 par jour et par hectare
    8: natural_gas                    # bar
    10: maintenance                   # GMG ; valeur active ou non
    11: telephone                     # paires
    12: sanitation                    # OTC ; valeur = un statut
  distance_unit: km                   # seule unité acceptée pour une distance d'équipement ; aucune conversion
services:
  source_meaning: "osm = OpenStreetMap"
  categories: [bank, clinique, college, ecole, faculte, hospital, hotel, lycee, parking, poste, restaurant]
  plausibility_box: {min_lon: 7.4, max_lon: 11.7, min_lat: 30.2, max_lat: 37.6}   # Tunisie, marge comprise
ranking:
  default_top: 3
  max_top: 20
  criteria:
    area_fit: {weight: "0.4"}
    port: {weight: "0.2", max_km: "100"}
    airport: {weight: "0.2", max_km: "150"}
    station: {weight: "0.2", max_km: "50"}
```

Validation (each a `ConfigError` naming the key, never a value from the data): `status` and `amenities.status` in
{to_confirm, confirmed}; `area_column` an `AreaColumn`; `0 < default_limit <= max_limit`; amenity ids positive
integers, kinds matching `^[a-z][a-z_]*$`, no kind given to two ids (so each of port, airport, station maps to at
most one id; a missing one means `no_mapping`); `distance_unit` non-blank; `services.categories` non-empty, unique;
box bounds inside WGS84 with min < max; `0 < default_top <= max_top`; criteria exactly {area_fit, port, airport,
station}; weights parse as finite `Decimal` >= 0 with at most 4 decimal places (`-weight.as_tuple().exponent <= 4`
after parsing the string; `"0.2000006"` is refused) and a positive sum; `max_km` > 0 for distance criteria. Weights
are strings in YAML so they parse exactly as `Decimal`. The proximity kinds of the tools are `DistanceKind`
(port, airport, station); their amenity id is the id whose configured kind has that name.

**Data version (T3).** `provenance.read_consistently(fn)`: `before = reads().last_import()`; None raises
`DataNotImported("no Dalila import is recorded")`; run `fn()`; `after = reads().last_import()`; if
`after.run_id != before.run_id`, run once more the same way; a second mismatch raises `DataChanged`. Returns
`(value, DataVersion)`.

### The tools

All tools are in `contract.TOOLS` (U9) as `ToolDescriptor(name, description, input_model, output_model, func)`
with an English description (the agent's model reads it; it must pass the agent's visible-alphabet rule). `#30`
builds `ToolSpec`s from them; nothing here registers them with an agent outside tests.

Parameter budget: the agent binds at most 8 non-context parameters per route, optional ones included. Each tool's
input model has at most 8 fields: `search_lots` 8, `group_lots` 8, `rank_lots` 8, `check_incentives` and
`qualify_project` 5, proximity tools 2, sheet tools 1.

Common filter fields (all Optional, bindable): `zone_code: int`, `governorate_id: int`, `state_code: int`,
`nature_code: int`, `step_code: int`, `min_area: int`, `max_area: int`. One value per code filter (agent arguments
cannot be lists); the tool turns each into a one-item list for `LotFilter`, and always sets
`visible_zones_only=True`, `area_column` from the configuration.

`LotFacts` (one lot as tools return it): `lot_id`, `zone_code`, `zone_name_fr`, `zone_name_ar`, `lot_number`,
`area` (value of the configured column), `area_column`, `area_subdivided`, `area_staked`, `area_sold`,
`state_code`, `nature_code`, `step_code`, `valid_code`, `footprint_status`, `centroid: GeoPoint | None`, `sources`.
Built by `search.lot_facts(lot, zone, config)`, reused by ranking and sheets.

1. **`search_lots`** (`search.py`). Input `LotSearchInput` = common fields + `limit: int | None`. Limit defaults to
   `search.default_limit`; above `max_limit` it is a `ValueError` (the agent sees a tool failure, not a silent cut).
   Output `LotSearchResult(lots: list[LotFacts], total, total_source: CountSource, returned, excluded:
   list[ExcludedCount], code_meanings: Literal["undocumented"], data_version, config)`;
   `ExcludedCount(reason, count, source: CountSource)`. Excluded reasons ordered by name. `total_source` lists the
   matching lots when 1 to 50 match, else an aggregate "lots matching the filters" with the filter in words;
   an exclusion count is cited by an aggregate naming the table `lots`, the reason and the filters (the data
   module returns counts, not the excluded ids).
2. **`group_lots`** (`search.py`). Input `LotGroupInput` = common fields + `by: str` (validated in {zone,
   governorate, state_code, nature_code, step_code}; a `str` because Literal is not bindable). Uses
   `search_lots` with no limit. Output `LotGrouping(by, groups: list[LotGroup], total_lots, excluded,
   code_meanings, data_version, config)`; `LotGroup(key: int | None, zone_name_fr: str | None (by zone only),
   lot_count, area_sum: int, area_missing: int, lot_ids: list[int], source: CountSource, zone_source: RowRef |
   None)` where `area_sum` adds the configured area over lots that have one and `area_missing` counts the others;
   groups ordered by key ascending, the `None` key (code missing) last; `lot_ids` lists every lot of the group;
   `source` cites the lots counted by the citation rule; `zone_source` cites the zone row for `by=zone` (the name).
3. **`zone_proximity`** and **`lot_proximity`** (`proximity.py`). Inputs `ZoneProximityInput(zone_code: int, kind:
   str | None)`, `LotProximityInput(lot_id: int, kind: str | None)`; `kind` validated in `DistanceKind`, None means
   all three in the order port, airport, station. The subject must pass T6, else `SubjectNotFound`. Output
   `ProximityResult(subject_kind, subject_id, zone_code, scope: Literal["zone"], kinds: list[KindProximity],
   data_version, config)`; `scope` is always `zone`: the recorded distances belong to the zone, also when the
   subject is a lot (the lot's zone is cited).
   `KindProximity(kind, amenity_id: int | None, facilities: list[FacilityDistance], nearest_km: Decimal | None,
   unknown_reason: str | None, sources: list[RowRef])`;
   `FacilityDistance(amenity_id, facility_name_fr: str | None, facility_name_ar: str | None, distance:
   DistanceFact)`;
   `DistanceFact(status: Literal["known", "unknown"], km: Decimal | None, method: Literal["as_recorded",
   "geodesic"] | None, measured_from: Literal["zone_location", "lot_centroid"] | None (geodesic only),
   unknown_reason: str | None, recorded_unit: str | None (amenity unit as stored), recorded_source: str | None
   (service `source`, `osm`), recorded_manual: bool | None, sources: list[RowRef])`.
   - Rows come from `list_zone_amenities([zone], [id])` for the kind's configured amenity id (proximity never reads
     services). Every amenity row of that id for the zone becomes one `FacilityDistance` (the table has no unique
     key, so a zone may have several): `facility_name_*` = the label `strip()`ped, None when blank, never merged
     with another row (T12). Order: known distances ascending, then unknown ones, ties and unknowns by row id.
     `nearest_km` is the first known distance, or None. `KindProximity.sources` cites every row listed.
   - A facility's distance is known when `distance` is not NULL, `distance >= 0` and the unit, stripped, equals
     `amenities.distance_unit` (`km`, compared exactly); then `km = distance` as stored, `method="as_recorded"`,
     cites the amenity row. A recorded 0 is kept as AFI stored it. No geodesic fact exists for amenities.
   - Unknown reasons, closed set. On the kind (facilities empty): `no_mapping` (no amenity id configured for the
     kind), `no_amenity_row`. On a facility: `no_recorded_value`, `negative_recorded_value`, `unexpected_unit`.
   - `proximity.service_facts(row: ServiceDistance, config) -> tuple[DistanceFact, DistanceFact]` (recorded,
     straight line) is the pure function sheets use for OSM services: recorded `km = recorded_km` as stored,
     `method="as_recorded"`, `recorded_source` and `recorded_manual` from the row, unknown `no_recorded_value` or
     `negative_recorded_value`; straight line `km = Decimal(str(geodesic_m)) / 1000` quantized to `0.01` with
     `ROUND_HALF_EVEN`, `method="geodesic"`, `measured_from` `zone_location` or `lot_centroid`, cites the service
     row and the zone row or the lot and its outline; unknown `subject_location_<status>` then
     `service_location_<status>` (status missing / invalid / unparsable), then `outside_plausibility_box` (either
     point outside `services.plausibility_box`, edges inside; the computed value is dropped, not returned).
4. **`rank_lots`** (`ranking.py`). Input `RankingInput(zone_code, governorate_id, state_code, nature_code,
   min_area, max_area, requested_area: int | None, top: int | None)`: the common filters without `step_code`, the
   least useful one (step codes are uninterpreted), so the tool stays at 8 parameters; a caller needing a step
   filter uses `search_lots`. `top` defaults to `default_top`; above `max_top` or below 1 it is a `ValueError`.
   Candidates: the `search_lots` set with the same filters, no limit. Amenities for all candidate zones in one
   `list_zone_amenities(zone_codes, ids of port, airport, station)` call, through the same per-kind function as
   `zone_proximity` (`proximity.kind_proximity`). Arithmetic: every sub-score is a `Decimal` in [0, 1] rounded
   down (`ROUND_FLOOR`) to 4 decimal places; weights have at most 4 decimal places (validated at load);
   `contribution = sub_score * weight` is exact (at most 8 decimal places, never rounded); `score` and `max_score`
   are exact sums, kept as exact `Decimal`s (no rounding, no `.normalize()`). Since
   every sub-score is <= 1, every contribution is <= its weight, so `score <= max_score`. Criteria:
   - `area_fit`: requested area `A` (> 0, else `ValueError`) and lot area `L` (configured column):
     `min(A, L) / max(A, L)`; `L` None or <= 0 gives `unknown`; `A` None gives `not_requested` for every lot, and
     its weight is left out of `max_score`.
   - `port`, `airport`, `station`: distance `d` = the kind's `nearest_km` for the lot's zone (AFI's recorded
     value, `as_recorded`); `max(0, 1 - d / max_km)`, so `d = 0` gives 1 and `d >= max_km` gives 0; no known
     distance gives `unknown`. The part cites the amenity row whose distance was used.
   - `score = sum(contributions)`; `max_score = sum(weights of criteria not "not_requested")`.
   Order: score descending, then `zone_code`, `lot_number` (string order, None last), `lot_id` ascending; `rank`
   1-based. Output `RankingResult(ranked: list[RankedLot], candidates: int, candidates_source: CountSource, excluded,
   tie_break: str (the sentence above), code_meanings, data_version, config)`; `RankedLot(rank, lot: LotFacts, score: Decimal, max_score:
   Decimal, parts: list[ScorePart])`; `ScorePart(criterion, status: Literal["scored", "unknown", "not_requested"],
   raw_value: Decimal | None, distance_method: Literal["as_recorded"] | None, sub_score: Decimal, weight:
   Decimal, contribution: Decimal, sources: list[RowRef])`, parts in the order area_fit, port, airport, station.
   Price is not a criterion: the unit of `unit_price` and `private_price` is not documented (Out of scope).
5. **`zone_sheet`** and **`lot_sheet`** (`sheets.py`). Inputs `ZoneSheetInput(zone_code: int)`,
   `LotSheetInput(lot_id: int)`; T6 applies. `ZoneSheet`: the zone's fields as stored (`code`, `name_fr`,
   `name_ar`, `governorate_id`, `area_total`, `area_to_develop`, `unit_price`, `private_price`, `price_rate`,
   `created_year`, `sanitized`, `sanitation_year`, `zone_type`, `regional_development`, `location_status`,
   `has_outline`), `services: list[ServiceLine]` (one per OSM service row, ordered by category then id:
   `category` and `name` as stored, `known_category: bool` (category is in `services.categories`), `recorded` and
   `straight_line` `DistanceFact`s from `proximity.service_facts` measured from the zone location, `sources`),
   `amenities: list[AmenityLine]` (one per amenity row, ordered by amenity id then id: `amenity_id`, `kind: str |
   None` (the configured kind of that id, or None), `label_fr` and `label_ar` stripped (T12), `distance`, `unit`,
   `value` exactly as stored, no unit converted, `sources`), `proximity: list[KindProximity]` (port, airport,
   station, as `zone_proximity`), `documents: list[DocumentLine]` (`doc_type`, `original_name`, `sources`),
   `lot_count`, `lots_by_state: list[CodeCount(code: int | None, count, source: CountSource)]` (code ascending,
   None last), `outline_ok_count`, `direct_jobs: int | None` (empty table today), `code_meanings`,
   `citations: list[FieldCitation]`, `data_version`, `config`.
   `citations` holds exactly one entry per scalar fact field of `ZoneSheet` (every field except `services`,
   `amenities`, `proximity`, `documents`, `lots_by_state`, `code_meanings`, `citations`, `data_version`, `config`,
   whose items carry their own sources): the zone's stored fields and `location_status` cite the zone row
   (`zones/code`); `has_outline` (true only for an `ok` outline) cites the `zone_outlines/zone_code` row when
   `reads().zone_outline(code)` returns one, whatever its status, else an aggregate ("zone_outlines with
   zone_code = Z", count 0); `lot_count` cites the zone's lots (`lots/lot_id`) by
   the citation rule; `outline_ok_count` cites the counted outlines (`lot_footprints/lot_id`) by the citation rule;
   `direct_jobs` cites the `zone_indicators/id` row when there is one, else an aggregate with count 0. Each
   `CodeCount` cites its lots by the citation rule.
   `LotSheet`: `lot: LotFacts`, `zone: ZoneSheet`, `services: list[ServiceLine]` (the zone's OSM services with the
   straight line measured from the lot centroid, from `lot_service_distances([lot])`), `data_version`, `config`.
   `file_name` (an internal storage path) is not exposed.
6. **`check_incentives`** and **`qualify_project`** (`catalogue.py`). Input `ProjectProfileInput(sector: str |
   None, investment_amount: Decimal | None, direct_jobs: int | None, area_needed: int | None, zone_code: int |
   None)`; a zone, when given, must pass T6. Catalogue `config/catalogue.yaml`:

   ```yaml
   status: to_confirm
   entries: []     # aucune source écrite dans le dépôt ; les entrées viendront de textes cités (voir README)
   ```

   Shipped empty by ruling on Q2: both tools answer `empty_reason="no_written_source"`. The entries are issue #132
   ("Dalila: incentive and qualification catalogue from cited texts"), named in the module README (not in code or
   YAML).

   Entry schema (validated, `extra="forbid"`): `id` (unique, `^[a-z][a-z0-9_-]*$`), `kind` (incentive |
   qualification), `label` (`RuleKind`), `status` (`RuleStatus`), `citation` (`Citation` or null), `title_fr`,
   `title_ar`, `benefit_fr` and `benefit_ar` (text quoted from the source, incentive only, may be null),
   `conditions: list[Condition]`. `Condition(field, op, value)`: `field` in {`project.sector` (str),
   `project.investment_amount` (Decimal), `project.direct_jobs` (int), `project.area_needed` (int),
   `zone.regional_development` (int), `zone.governorate_id` (int), `zone.zone_type` (int)}; `op` in {eq, ne, in,
   not_in, gte, gt, lte, lt}, ordering ops only on numeric fields, `in`/`not_in` need a non-empty list; `value`
   parsed to the field's type. An `active` entry without a citation, or with a blank text, article or version, is a
   `ConfigError`.
   Evaluation: `inactive` entries are skipped; each condition is `met`, `not_met`, or `unknown` when the profile
   or zone value is None (never assumed); entry outcome `does_not_apply` if any `not_met`, else `undetermined` if
   any `unknown`, else `applies`. Output `CatalogueResult(kind, evaluations: list[EntryEvaluation] (by id),
   empty_reason: str | None ("no_written_source" when the catalogue has no entry of that kind), catalogue:
   ConfigRef, data_version: DataVersion | None (set when a zone was read), sources (the zone row, if any))`;
   `EntryEvaluation(entry: CatalogueRef, title_fr, title_ar, benefit_fr, benefit_ar, outcome, presented_as:
   Literal["cited_rule", "to_confirm"], checks: list[ConditionCheck(field, op, expected: str, actual: str | None,
   outcome)])`. `presented_as` is `cited_rule` only for an `active` entry with a citation.
   Activity admissibility per zone (cahiers des charges) is #27, not here.

**Rejected alternatives.** All tools inside `dalila_data`: mixes the import's owner with choices that will change
often (weights, mapping) and grows one contract file for every later consumer. A geodesic distance to a port,
airport or station by geocoding the facility name: it would turn free text into an estimated location; amenities
have no geometry, so only AFI's recorded value is given. Picking one row when a zone has several rows of the same
amenity id: all are listed and only the ranking uses the nearest known, by a stated rule. Geodesic in Python (new dependency) instead of
PostGIS: PostGIS is already there and its spheroid distance is the reference. Renormalising weights over known
criteria: it would rank a lot with missing data above a lot with a known poor value.

## Work units

Every command runs from `platform/`. No unit installs anything, starts a service or runs Docker; the database
used by integration tests is provided by the dispatcher.

### U1: `dalila_data` lot search and distance queries

- **Module:** `platform/modules/dalila_data`
- **Depends on:** none
- **Files:** `platform/modules/dalila_data/contract.py`, `platform/modules/dalila_data/adapters/imported.py`,
  `platform/modules/dalila_data/tests/test_spatial.py` (new),
  `platform/modules/dalila_data/tests/test_imported_source.py`, `platform/modules/dalila_data/README.md`.
- **Change:** add `AreaColumn`, `LotExclusion`, `LotFilter`, `LotSearch`, `ServiceDistance`, and the four
  functions (`search_lots`, `list_zone_amenities`, `zone_service_distances`, `lot_service_distances`) exactly as in
  the Approach ("Additions to `dalila_data`"): Protocol methods, module wrappers (lazy
  `service` import like `:191-243`), `ImportedSchemaSource` methods. Text SQL only, every table qualified
  `{SCHEMA}.<table>` after `FROM`/`JOIN`, every value bound, arrays with `bindparam(..., type_=ARRAY(Integer))` or
  `ARRAY(Text)` for categories, PostGIS calls qualified `public.` with `::public.geography` casts. Keep
  `adapters/imported.py` free of any name outside `EXPOSED_TABLES` and `import_runs`. README (French): a
  "Recherche et distances" section stating the exclusion reasons, that a service distance is either AFI's recorded
  value or a geodesic on WGS84 between two `ok` points, that amenities have no geometry, and that codes are raw.
- **Tests:** `test_spatial.py` (integration marker and `skipif(not db_available())` as `test_imported_source.py:18`;
  own module fixture copying the pattern of `test_imported_source.py:83-93` with its own invented rows):
  - `test_search_filters_each_criterion` (parametrised: state, nature, step, zone, governorate, footprint only).
  - `test_search_area_bounds_inclusive`: a lot whose area equals `min_area` and one equal to `max_area` are in; one
    unit outside is out; a NULL area fails a bound and passes when no bound is set; `area_column` switches the
    column.
  - `test_search_empty_list_matches_nothing_and_none_means_all`.
  - `test_search_exclusions`: a withheld lot, a lot of an unknown zone, a lot of a hidden zone; counts with no zone
    filter, with `zone_codes` (withheld not counted, unknown counted only if its code is listed), with
    `governorate_ids` (unknown not counted); `visible_zones_only=False` returns the hidden zone's lot.
  - `test_search_order_total_and_limit`; `test_search_rejects_bad_filter` (min > max, negative, limit 0).
  - `test_geodesic_distance_on_the_ellipsoid`: zone point (10 0) and service point (11 0) give `geodesic_m`
    within 0.5 of 111319.49; zone (10 0) and service (10 1) within 0.5 of 110574.39; identical points give 0.
  - `test_geodesic_needs_two_ok_points` (T4): a zone whose status is `invalid` with a stored point, a service
    `missing`, a lot with an `invalid` outline and a lot with no outline each give `geodesic_m` None while
    `recorded_km` is still returned; statuses are reported.
  - `test_lot_distances_use_the_centroid`, `test_lot_distances_skip_withheld_unknown_and_missing_lots`,
    `test_categories_filter_none_means_all_and_order`, `test_empty_subject_list_returns_nothing`.
  - `test_zone_amenities_batch`: rows of two zones in one call, `amenity_ids` filter, `None` means all ids, order
    `zone_code`, `amenity_id`, `id`, two rows with the same zone and amenity id both returned, labels with surrounding
    spaces returned unchanged, empty `zone_codes` returns `[]`, an unknown zone returns nothing.
  - In `test_imported_source.py`: add `search_lots(LotFilter())`, `list_zone_amenities([1])`,
    `zone_service_distances([1])` and `lot_service_distances([11])` to the call lists of `test_adapter_reads_only_exposed_tables` and
    `test_every_query_is_parameterised`, and to `test_no_holder_field_in_any_returned_model`.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_data -rs` is green.

### U2: `dalila_tools` models and module shape

- **Module:** `platform/modules/dalila_tools` (new), `platform/pyproject.toml`
- **Depends on:** none (it uses only names of `modules.dalila_data.contract` that exist before U1: `GeoPoint`,
  `GeometryStatus`; and `kernel.results.RuleKind`, `RuleStatus`, `kernel.data_levels.DataLevel`)
- **Files:** `platform/modules/dalila_tools/__init__.py` (empty), `platform/modules/dalila_tools/models.py`,
  `platform/modules/dalila_tools/contract.py`, `platform/modules/dalila_tools/migrations/dalila_tools_0001_schema.py`,
  `platform/modules/dalila_tools/tests/__init__.py` (empty), `platform/modules/dalila_tools/tests/test_models.py`,
  `platform/pyproject.toml`.
- **Change:**
  - `models.py`: every model, error and constant of "The `dalila_tools` module" and "The tools": the shared models
    (`RowRef`, `AggregateRef`, `CountSource` with its exactly-one validator, `FieldCitation`, `DataVersion`,
    `ConfigRef`, `Citation`, `CatalogueRef`, `ExcludedCount`), errors, `TOOL_LEVEL`, `MAX_LISTED_ROWS`,
    `DistanceKind`, `SourceTable`; the nine input models with their static validators (`kind`, `by`, `top >= 1`,
    `limit >= 1`, `requested_area > 0`) and at most 8 fields each; the outputs (`LotFacts`, `LotSearchResult`,
    `LotGrouping`, `LotGroup`, `DistanceFact`, `FacilityDistance`, `KindProximity`, `ProximityResult`,
    `ScorePart`, `RankedLot`, `RankingResult`, `ZoneSheet`, `LotSheet`, `ServiceLine`, `AmenityLine`,
    `DocumentLine`, `CodeCount`, the catalogue models `Condition`, `CatalogueEntry`, `ConditionCheck`,
    `EntryEvaluation`, `CatalogueResult`); `ToolDescriptor(name, description, input_model, output_model, func)`.
    Frozen models; no digit in an output field name.
  - `contract.py`: module docstring, `SCHEMA = None  # owns no tables`, explicit re-export of every public name of
    `models.py`, static `health()` (`ModuleHealth(module="dalila_tools", status="ok", db_schema=None)`). No tool
    function yet (U9).
  - `migrations/dalila_tools_0001_schema.py`: copy of `platform/modules/agent/migrations/agent_0001_schema.py` with
    `revision = "dalila_tools_0001"`, `SCHEMA = "dalila_tools"`.
  - `platform/pyproject.toml`: append `"modules.dalila_tools",` to the independence list (`:69-75`) on its own line
    after the `"modules.proc_execution", "modules.agent", "modules.dalila_data",` line; add
    `"modules.dalila_tools" = ["config/*.yaml"]` under `[tool.setuptools.package-data]` (`:46-47`).
- **Tests:** `test_models.py`:
  - `test_every_input_fits_the_agent` (T11, early check): a table in the test pairs each of the nine tool names
    with its input and output model; for each, a placeholder function is built whose keyword-only parameters are
    the input model's fields; `ToolSpec(name, description, input_model, output_model, func, level=TOOL_LEVEL)`
    validates; then one `AgentSpec(name="dalila_tools_check", route_task="dalila.tools_route",
    bind_task="dalila.tools_bind", draft_task="dalila.tools_draft", routes=[one Route per tool, distinct French
    descriptions], tools=[the nine specs], system_prompt=...)` validates.
  - `test_input_field_budget` (every input model has at most `MAX_DECIDED_PARAMS` fields, imported from
    `modules.agent.contract`).
  - `test_no_personal_field_in_any_result` (T10: walk every output model recursively; no field named `promoter`,
    `project`, `file_ref`, `contract_ref`, `session_id`, `promoteur_id`, `question`, `answer`, `file_name`).
  - `test_models_are_frozen`; `test_input_validation` (bad `kind`, bad `by`, `top` 0, `limit` 0, `requested_area`
    0 raise `ValidationError`); `test_count_source_needs_exactly_one` (both empty, both filled: `ValidationError`);
    `test_source_tables` (`SourceTable` holds the eight tables, all in `dalila_data`'s `EXPOSED_TABLES`);
    `test_health_is_static`.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools app/tests/test_architecture.py
  app/tests/test_schema_isolation.py kernel/tests/test_migrations_all.py -rs` is green.

### U3: configuration, provenance and seams

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** U2 (models and errors)
- **Files:** `platform/modules/dalila_tools/service.py`, `platform/modules/dalila_tools/config.py`,
  `platform/modules/dalila_tools/config/tools.yaml`, `platform/modules/dalila_tools/provenance.py`,
  `platform/modules/dalila_tools/tests/real.py`, `platform/modules/dalila_tools/tests/test_config.py`,
  `platform/modules/dalila_tools/tests/test_provenance.py`.
- **Change:**
  - `service.py`: `reads()`, `use_reads(obj)`, `config()` (returns `(ToolsConfig, ConfigRef)`, loaded once),
    `use_config(cfg, ref)`; both context managers restore the previous value on exit, also on an exception.
  - `config.py`: Pydantic models for `tools.yaml`, `load_config(path=DEFAULT_PATH) -> tuple[ToolsConfig,
    ConfigRef]` with every validation of the Approach (weights at most 4 decimal places included); `yaml.safe_load`.
  - `config/tools.yaml`: the content in the Approach, verbatim.
  - `provenance.py`: `read_consistently(fn)` (T3); `row_ref(table, column, value)`; `count_source(table, column,
    values, filter_words) -> CountSource` (the citation rule: rows for 1 to `MAX_LISTED_ROWS` values, else
    `AggregateRef(table, filter_words, len(values))`); `aggregate(table, filter_words, count) -> CountSource` for
    counts whose rows the data module does not return.
  - `tests/real.py` (not a test file; the helper of the `dalila_dump` checks of U4 to U9):
    `require_real_import() -> ImportReport` skips with a reason when `kernel.db.db_available()` is false, when
    `modules.dalila_data.contract.last_import()` raises `RuntimeError` (unmigrated), or returns None; it never runs
    SQL itself (a literal naming `dalila_data.<table>` here would fail `app/tests/test_schema_isolation.py`).
- **Tests:**
  - `test_config.py` (T8): the shipped file loads, `status` and `amenities.status` are `to_confirm`, digest equals
    the sha256 of the file, ids 1, 2, 3 map to airport, port, station and the eleven service categories are listed;
    each validation rule of the Approach rejects a broken copy written to `tmp_path` (parametrised: unknown key,
    one kind given to two amenity ids, amenity id 0 or negative, kind with a capital or a digit, blank
    `distance_unit`, empty or duplicated service categories, weight negative, weights summing to zero, weight not a
    number, weight `"0.2000006"` (5th decimal place and beyond), `max_km` 0, criteria set different from the four,
    box min >= max, box outside WGS84, `default_top > max_top`, `default_limit > max_limit`), and the error message
    names the key; `test_weight_precision_accepted` (`"0.0001"`, `"1"`, `"0.25"` load);
    `test_missing_kind_mapping_is_allowed` (a copy without id 3 loads; station then has no amenity id).
  - `test_provenance.py` (fake `reads` via `service.use_reads`): `test_no_import_raises`,
    `test_stable_version_is_returned`, `test_change_during_read_retries_once_then_raises` (run ids a, b, b, b: one
    retry then success; a, b, c, d: `DataChanged`), `test_count_source_rule` (0 values: aggregate with count 0;
    1: one row; 50: 50 rows; 51: aggregate with count 51, rows empty), `test_seams_restore_on_exit` (also after an
    exception).
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools -rs` is green.

### U4: lot search and grouping tools

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** U1 (`LotFilter`, `search_lots`), U2, U3
- **Files:** `platform/modules/dalila_tools/search.py`, `platform/modules/dalila_tools/tests/test_search.py`,
  `platform/modules/dalila_tools/tests/test_real_search.py`.
- **Change:** `search.lot_facts(lot, zone, config) -> LotFacts` (sources as in the Approach), `search.candidates(
  query, config, *, limit) -> (list[(Lot, Zone)], total, excluded)` (calls `reads().search_lots(LotFilter(...))`
  and `reads().list_zones(visible_only=True)` once for names and governorates; accepts `RankingInput` too, where
  `step_code` is absent), `search.search_lots(query)`, `search.group_lots(query)`, both wrapped in
  `provenance.read_consistently`. Exclusions converted to `ExcludedCount` ordered by reason, each with its
  aggregate citation; `total_source` and each group's `source` by `provenance.count_source`.
- **Tests:** `test_search.py` (fakes through `service.use_reads`, invented `Lot` and `Zone` models; no database):
  `test_filter_passed_to_data_module` (one-item lists, `visible_zones_only=True`, configured `area_column`, limit
  default and explicit), `test_limit_above_max_rejected`, `test_every_lot_cites_its_rows` (T2: lots, zones, and
  `lot_footprints` only when the outline status is not missing), `test_counts_cite_their_rows` (T2: a total of 3
  lists 3 lot rows; a total of 51 gives an aggregate with count 51; a group of 2 lists its 2 lots; an exclusion is
  an aggregate on `lots` with its count), `test_codes_pass_through_unchanged` (T5), `test_exclusions_counted` (T6),
  `test_group_by_each_key` (parametrised over the five keys: counts, `area_sum`, `area_missing`, `lot_ids`, None key
  last, zone names and `zone_source` only for `by=zone`), `test_group_sums_only_known_areas`,
  `test_results_carry_data_version_and_config`.
  `test_real_search.py` (`pytestmark = pytest.mark.dalila_dump`, `require_real_import()` in a module fixture):
  search with no filter returns `total + sum(excluded) <= report.rows["lots"]`, every lot cites its `lots` row;
  grouping by zone sums to `total_lots`; prints counts only (total, excluded by reason, groups).
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools/tests/test_search.py
  modules/dalila_tools/tests/test_real_search.py -rs` is green (the second skips without an import).

### U5: proximity tools

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** U1 (`list_zone_amenities`, `ServiceDistance`), U2, U3
- **Files:** `platform/modules/dalila_tools/proximity.py`, `platform/modules/dalila_tools/tests/test_proximity.py`,
  `platform/modules/dalila_tools/tests/test_real_proximity.py`.
- **Change:** `proximity.kind_proximity(rows: list[ZoneAmenity], kind, config) -> KindProximity` (pure: facility
  list, trimming, order, `nearest_km`, unit check, unknown reasons of the Approach),
  `proximity.service_facts(row: ServiceDistance, config) -> tuple[DistanceFact, DistanceFact]` (pure: recorded and
  geodesic facts, rounding, box check, reasons), `proximity.subject_zone(zone_code)` and
  `proximity.subject_lot(lot_id)` (T6 checks through `reads().get_zone` / `reads().get_lot`, raising
  `SubjectNotFound` with the reason), `proximity.zone_proximity(query)`, `proximity.lot_proximity(query)` (one
  `list_zone_amenities([zone], ids)` call; never reads services).
- **Tests:** `test_proximity.py` (pure on invented `ZoneAmenity` and `ServiceDistance` rows plus fakes):
  - amenities: `test_recorded_distance_with_facility_name` (km as stored, `method == "as_recorded"`, cites the
    amenity row), `test_amenity_facts_are_never_geodesic` (every facility fact has `method` `as_recorded` or None
    and `measured_from` None), `test_amenity_unknown_reasons` (parametrised: `no_mapping`, `no_amenity_row`,
    `no_recorded_value`, `negative_recorded_value`, `unexpected_unit` for `m`, for `KM` (compared exactly) and for a
    blank unit; `" km "` with surrounding spaces is accepted), `test_zero_recorded_is_kept`,
    `test_label_variants_are_not_merged` (T12: two rows of one id whose labels differ by an accent and a trailing
    space give two facilities, labels stripped only), `test_several_rows_ordered_nearest_first` (known ascending,
    unknown last, ties by id; `nearest_km` the first known), `test_lot_uses_its_zone_amenities_scope_zone`;
  - services: `test_service_recorded_and_straight_line`, `test_geodesic_rounding` (111319.49 m gives 111.32;
    1234.5 m gives 1.23; 1235.0 m gives 1.24 half-even; 0 gives 0.00), `test_service_unknown_reasons`
    (parametrised over the subject and service statuses and the box), `test_outside_box_drops_the_value` (a point
    exactly on a box edge is inside; one 0.0001 degree outside is not), `test_negative_recorded_is_unknown`;
  - common: `test_each_fact_cites_its_rows` (T2), `test_subject_refused` (unknown, hidden, withheld, unknown zone;
    T6), `test_kind_none_returns_three_in_order`.
  `test_real_proximity.py` (`dalila_dump`): `zone_proximity` for every visible zone and `lot_proximity` for the
  first lot (by `lot_id`) of each visible zone that has lots; prints, per kind, the number of zones with a known
  distance, with several facilities, and with each unknown reason, and the number of lots checked; asserts every
  known fact has `km >= 0`, `method == "as_recorded"` and cites a `zone_amenities` row, and that each lot's result
  equals its zone's `kinds`.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools/tests/test_proximity.py
  modules/dalila_tools/tests/test_real_proximity.py -rs` is green.

### U6: incentive and qualification catalogue

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** U2, U3
- **Files:** `platform/modules/dalila_tools/catalogue.py`, `platform/modules/dalila_tools/config/catalogue.yaml`,
  `platform/modules/dalila_tools/tests/test_catalogue.py`,
  `platform/modules/dalila_tools/tests/test_real_catalogue.py`.
- **Change:** `catalogue.load_catalogue(path=DEFAULT_PATH) -> tuple[Catalogue, ConfigRef]` (schema and
  validation of the Approach), `catalogue.current()` and `catalogue.use_catalogue(cat, ref)` (the catalogue seam,
  loaded once), `catalogue.evaluate(profile, kind, catalogue)` (pure), `catalogue.check_incentives(query)`,
  `catalogue.qualify_project(query)` (zone read through `reads().get_zone` inside `read_consistently` only when
  `zone_code` is given; T6). `config/catalogue.yaml` as in the Approach (empty, ruling on Q2).
- **Tests:** `test_catalogue.py` (an invented catalogue written to `tmp_path`, entries citing an invented text):
  `test_shipped_catalogue_loads_empty` (results say `empty_reason == "no_written_source"`),
  `test_entry_without_citation_cannot_be_active` (T9; also blank article or version), `test_to_confirm_entry_is_marked`
  (T9: `presented_as == "to_confirm"`), `test_inactive_entry_is_skipped`, `test_operator_boundaries` (parametrised:
  `gte` at equality met, `gt` at equality not met, `lte`/`lt` likewise, Decimal amounts compared exactly, `in` and
  `not_in`), `test_missing_value_is_unknown_never_assumed`, `test_outcome_combination` (any not_met wins over
  unknown), `test_bad_entries_rejected` (duplicate id, unknown field, ordering op on `project.sector`, empty `in`
  list, value of the wrong type), `test_zone_conditions_read_the_zone_and_cite_it`, `test_hidden_zone_refused`.
  `test_real_catalogue.py` (`dalila_dump`): for every visible zone, `check_incentives(zone_code=...)` and
  `qualify_project(zone_code=...)` run; prints the number of evaluations by outcome (zero today).
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools/tests/test_catalogue.py
  modules/dalila_tools/tests/test_real_catalogue.py -rs` is green.

### U7: ranking tool

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** U4 (`candidates`, `lot_facts`), U5 (`kind_proximity`), U1 (`list_zone_amenities`), U2, U3
- **Files:** `platform/modules/dalila_tools/ranking.py`, `platform/modules/dalila_tools/tests/test_ranking.py`,
  `platform/modules/dalila_tools/tests/test_real_ranking.py`.
- **Change:** `ranking.score(lot_facts, kinds: dict[str, KindProximity], requested_area, config) -> (score,
  max_score, parts)` (pure, the formulas and arithmetic of the Approach), `ranking.rank_lots(query)` (candidates
  from `search.candidates` with no limit, one `list_zone_amenities` call over the candidates' distinct zone codes
  and the configured ids of port, airport and station, `kind_proximity` once per zone and kind, sort, cut to `top`;
  `candidates_source` by `count_source`), inside `read_consistently`.
- **Tests:** `test_ranking.py` (pure and with fakes): `test_area_fit_boundaries` (L = A gives 1; L = 2A gives 0.5;
  L = A/2 gives 0.5; L = 3A gives 0.3333 (rounded down); L None and L 0 unknown; A None `not_requested` and out of
  `max_score`), `test_distance_boundaries` (d 0 gives 1; d = max_km gives 0; d > max_km gives 0; d = max_km/4 gives
  0.75; d = max_km/3 gives 0.6666, rounded down), `test_nearest_known_facility_is_used` (a zone with two airport
  rows uses the smaller known distance, the part cites that row and says `as_recorded`; a zone whose only row has an
  unexpected unit gives `unknown`), `test_amenities_read_once_for_all_candidates` (the fake counts one
  `list_zone_amenities` call), `test_unknown_contributes_zero`, `test_score_is_sum_of_contributions` (exact
  `Decimal`, no rounding of contributions), `test_score_never_exceeds_max_score` (weights `"0.3333"`, `"0.3333"`,
  `"0.3333"`, `"0.0001"` with every sub-score 1 give `score == max_score == 1.0000`; the same weights with sub-scores
  0.9999 give `score < max_score`; a parametrised grid of sub-scores in {0, 0.3333, 0.6666, 0.9999, 1} and the
  shipped weights never gives `score > max_score`), `test_ties_broken_by_zone_lot_number_lot_id` (three lots with
  equal scores, one with lot number None), `test_same_input_same_output` (two runs equal),
  `test_top_default_max_and_bounds`, `test_each_part_cites_its_rows` (T2), `test_candidates_cite_their_rows`,
  `test_config_ref_marks_to_confirm`.
  `test_real_ranking.py` (`dalila_dump`): `rank_lots()` with no filter and `rank_lots(requested_area=...)` for one
  invented area return at most `default_top` lots, ranks 1..n, scores non-increasing, each score equals the sum of
  its parts and is <= `max_score`; prints counts only (candidates, unknown parts by criterion).
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools/tests/test_ranking.py
  modules/dalila_tools/tests/test_real_ranking.py -rs` is green.

### U8: service sheets

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** U4 (`lot_facts`), U5 (`kind_proximity`, `service_facts`, subject checks), U1, U2, U3
- **Files:** `platform/modules/dalila_tools/sheets.py`, `platform/modules/dalila_tools/tests/test_sheets.py`,
  `platform/modules/dalila_tools/tests/test_real_sheets.py`.
- **Change:** `sheets.zone_sheet(query)` (reads `get_zone`, `zone_outline`, `zone_amenities`, `zone_documents`,
  `zone_indicators`, `list_lots(zone_code)`, `zone_service_distances([zone], None)` (one row per service, so
  `zone_services` is not read separately); service lines from `proximity.service_facts`, `known_category` from
  `services.categories`; amenity lines with `kind` from `amenities.kinds` and labels stripped; `proximity` from
  `proximity.kind_proximity` on the same amenity rows; `citations` and each `CodeCount.source` by the citation rule
  of the Approach), `sheets.lot_sheet(query)` (lot facts, the zone sheet, and service lines from
  `lot_service_distances([lot], None)` measured from the lot centroid), both inside `read_consistently`, T6 through
  `proximity.subject_zone` / `subject_lot`.
- **Tests:** `test_sheets.py` (fakes): `test_zone_sheet_fields_as_stored`,
  `test_every_sheet_field_has_a_citation` (the set of `citations[].field` equals the scalar fact fields of
  `ZoneSheet` computed from the model, each citation non-empty; `has_outline` cites the outline row when one
  exists and an aggregate with count 0 when none; `direct_jobs` cites the indicator row or an aggregate with count
  0; `lot_count` lists the lot rows for a zone of 3 lots and is an aggregate for a zone of 51; `outline_ok_count`
  cites exactly the counted outlines), `test_code_counts_cite_their_lots`,
  `test_services_with_recorded_and_geodesic_distances` (`known_category` true for a listed category, false for an
  invented one), `test_amenities_kind_units_and_values_as_stored` (ids 6 to 12: unit and value strings unchanged; an
  unmapped id has `kind` None), `test_amenity_labels_trimmed_only` (T12), `test_sheet_proximity_matches_zone_proximity`,
  `test_documents_hide_the_storage_file_name`, `test_lots_by_state_counts_and_none_last`,
  `test_every_line_cites_its_row` (T2), `test_hidden_withheld_and_unknown_subjects_refused` (T6),
  `test_lot_sheet_measures_services_from_the_lot_centroid`.
  `test_real_sheets.py` (`dalila_dump`): `zone_sheet` for every visible zone and `lot_sheet` for the first lot of
  each visible zone run; asserts every service category is in `services.categories`, every amenity id is in
  `amenities.kinds` (a new value after a new dump fails here) and every sheet field has a non-empty citation;
  prints counts only (services, amenities, documents, lots per sheet: min, max, total; known geodesic facts;
  unknown reasons; aggregate citations used).
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools/tests/test_sheets.py
  modules/dalila_tools/tests/test_real_sheets.py -rs` is green.

### U9: the contract's tools, agent fit, end-to-end and every-tool real check

- **Module:** `platform/modules/dalila_tools`
- **Depends on:** U1 to U8 (it imports every tool file)
- **Files:** `platform/modules/dalila_tools/contract.py` (second editor, after U2),
  `platform/modules/dalila_tools/tests/test_contract.py`, `platform/modules/dalila_tools/tests/test_end_to_end.py`,
  `platform/modules/dalila_tools/tests/test_real_tools.py`, `platform/modules/dalila_tools/README.md`.
- **Change:**
  - `contract.py`: one function per tool (`search_lots`, `group_lots`, `zone_proximity`, `lot_proximity`,
    `rank_lots`, `zone_sheet`, `lot_sheet`, `check_incentives`, `qualify_project`) taking keyword-only arguments
    named exactly like its input model's fields, building the input model (validation), and calling the
    implementation (`search.search_lots(query)`, and so on); `TOOLS: tuple[ToolDescriptor, ...]` with the nine
    tools and English descriptions. Keep U2's re-exports and `health()`.
  - `README.md` (French): purpose, the nine tools, T1 to T12 in one line each, the two kinds of distance (port,
    airport, station from amenities, recorded only; OSM services, recorded and geodesic), the citation rule for
    counts, the configuration and its `to_confirm` status (the amenity-id mapping is inferred from AFI's application
    display, not from a data dictionary), the catalogue shipped empty with its entries in issue #132 ("Dalila:
    incentive and qualification catalogue from cited texts"), how to run the `dalila_dump` checks on an imported
    database.
- **Tests:**
  - `test_contract.py`: `test_every_tool_fits_the_agent_tool_spec` (T11: for each `TOOLS` item, build
    `ToolSpec(..., func=item.func, level=TOOL_LEVEL)`; `inspect.signature(func)` keyword names equal the input
    model's fields); `test_all_tools_register_in_one_agent_spec` (T11: the `AgentSpec` of U2's test, built from
    `TOOLS` with the real functions, one route per tool, validates); `test_tool_names_and_count` (the nine names,
    unique); `test_no_model_or_network_import` (T1: parses every non-test `.py` file of the module with `ast`;
    fails on an import of `modules.inference`, `modules.agent`, `httpx`, `requests`, `urllib.request`);
    `test_contract_function_validates_arguments` (a bad `kind` raises `ValidationError` before any read).
  - `test_end_to_end.py` (integration marker and `skipif(not db_available())`; temporary database,
    `migrations.upgrade`, `modules.dalila_data.contract.load_synthetic(engine)`, then under
    `kernel.testing.configured_database(url)` and `service.use_config` with a copy of the shipped config whose
    `services.plausibility_box` covers the synthetic coordinates near (1, 1) and whose service categories include
    the synthetic `school`, `hospital`, `port`): every tool in `TOOLS` is called through its contract function with
    valid arguments on the synthetic data and returns its output model with a `data_version` equal to
    `last_import()`; `zone_proximity` for the synthetic zone that holds amenity rows of ids 1 and 3 (zone 1,
    `synthetic.py:100-103`; id 2 points at an unknown zone) gives known `as_recorded` distances for airport and
    station and `no_amenity_row` for port; `zone_sheet` for a synthetic zone with an `ok` point and an `ok` service
    point gives a known geodesic fact; no SQL literal in the file.
  - `test_real_tools.py` (`dalila_dump`): every tool in `TOOLS`, `lot_proximity` included, is called once through
    its contract function on the real import (the first visible zone by code that has lots, its first lot by id,
    no other argument for the search, grouping and ranking tools, `by="zone"` for grouping); each returns its
    output model with `data_version.run_id == last_import().run_id`; prints the tool name and the number of items
    it returned, nothing else.
- **Done when:** `cd platform && lint-imports && pytest modules/dalila_tools -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency between them. U1 owns five `dalila_data` files; U2 owns `models.py`, the first `contract.py`, the migration, `test_models.py` and `platform/pyproject.toml`. U2 uses only `dalila_data` names that exist before U1. |
| 2 | U3 | Needs U2's models. Owns `service.py`, `config.py`, `config/tools.yaml`, `provenance.py`, `tests/real.py` and two tests. |
| 3 | U4, U5, U6 | Each needs U2 and U3 (U4, U5 also U1). Files disjoint: `search.py` and its two tests; `proximity.py` and its two tests; `catalogue.py`, `config/catalogue.yaml` and its two tests. |
| 4 | U7, U8 | U7 needs U4 and U5; U8 needs U4 and U5. Files disjoint: `ranking.py` and its two tests; `sheets.py` and its two tests. |
| 5 | U9 | Needs every earlier unit: the contract's tool functions import every tool file. Second editor of `contract.py`, after U2. |

Build-order check: no file of a unit imports a file written in a later wave, lazily or not. `contract.py` imports
only `models.py` until U9; `service.py` never imports `catalogue.py`; `health()` is static.

## Test strategy

- **Three points of truth.** The rulings, the dispatcher's answers and T1 to T12 are the spec; the named tests assert behaviour (which rows
  come back, which reason, which number at which boundary, which order), not structure; the code follows the
  Approach. Every formula has its boundaries tested: inclusive area bounds, `d = max_km`, `d = 0`, `L = A`, box
  edges, half-even rounding of geodesic kilometres, rounding down of sub-scores with `score <= max_score`, weight
  precision, the 50-row citation threshold, operator equality, tie order.
- **Where each part runs.**
  - Pure tool tests (U2 to U9, with fakes through `service.use_reads`): everywhere, no database.
  - Integration tests (`dalila_data/tests/test_spatial.py`, `dalila_tools/tests/test_end_to_end.py`): need
    PostgreSQL with PostGIS, present in CI and in the image tests; marked `integration` with the existing
    `skipif(not db_available())`, which never skips there. The geodesic numbers are proven only here, by PostGIS.
  - `dalila_dump` checks (`test_real_*.py`): skip in CI and in the image (no import there), allowed by the gate.
    They run on the dispatcher's imported database and print counts only. Every tool has one:
    `test_real_tools.py` (U9) calls all nine through the contract, `lot_proximity` included, and each tool unit
    adds its own deeper check (`lot_proximity` also in `test_real_proximity.py`). Ruling 26-8 adds a person checking a
    handful of answers by hand against AFI's data before the issue is closed; that is outside the automated gate.
- **Commands.** Per unit as written. Whole gate: `cd platform && lint-imports && AFI_TESTS_FORBID_SKIPS=1 pytest
  -rs`. Real-import checks on an imported database: `cd platform && pytest -m dalila_dump modules/dalila_tools
  modules/dalila_data -rs -s`.

## Edge cases

- No import recorded: every tool raises `DataNotImported`; a re-import during a call: one rerun, then
  `DataChanged` (T3).
- A zone with no airport, port or station row (port, airport, station and the two roads have a distance on 132 of
  185 zones today): `no_amenity_row`, ranking parts unknown.
- A kind whose amenity id is removed from the configuration: `no_mapping` everywhere, never an estimate.
- Several amenity rows of one id for a zone, or the same place spelled differently: every row listed, names
  stripped only, never merged (T12); ranking uses the nearest known.
- An amenity distance whose unit is not `km` once stripped: `unexpected_unit`, never converted.
- A zone with no OSM service row (37 of 185): an empty services list on its sheet.
- The 3 service rows without point or distance: unknown with the matching reasons.
- Service or subject point outside the country box (swapped coordinates): straight line unknown
  `outside_plausibility_box`; the recorded value is still shown.
- A lot with an invalid or missing outline: no centroid; on its sheet the straight-line service facts are unknown,
  the recorded values still known; its port, airport and station distances are the zone's (unaffected).
- Lots with a withheld zone code (collisions, letters) or an unknown zone: never returned, counted (T6).
- A recorded distance of exactly 0: kept as stored; negative: unknown.
- A requested area of 0 or negative: `ValueError`. A lot area of 0: `unknown`.
- Equal scores: zone code, lot number (None last), lot id.
- Empty catalogue (today): `empty_reason="no_written_source"`, no evaluation.
- A code filter whose code exists nowhere: empty result, not an error.

## Project rules

- **Facts from code, choices from decision models, words from the LLM.** Every number (distances, scores, counts,
  sums) is computed by SQL or Python; ranking is a stated deterministic rule; no tool calls a model (T1).
- **Humans decide.** Not touched: the tools only read; no tool awards, approves, signs, notifies or pays (the
  agent's forbidden-word check passes on every name, T11).
- **Citations and labels.** Catalogue entries carry `RuleKind`, `RuleStatus` and a citation (text, article,
  version); an entry without a source is never presented as a rule (T9). No entry exists today because no source
  exists (Q2, ruled: entries in #132). Configuration values, including the amenity-id mapping inferred from AFI's
  application, are marked `to_confirm` and every result says so (T8).
- **Data protection.** The tools read only `dalila_data`'s contract, which exposes no holder or conversation table;
  result models carry no personal field (T10). Results are level `internal` (`TOOL_LEVEL`); whether they may reach
  an external model is decided where the agent is wired (#30), through `guards` and `inference`. Tests use invented
  rows; `dalila_dump` checks print counts only; nothing from the dump enters the repository except vocabulary the
  dispatcher cleared (the eleven OSM category strings and the amenity-id kinds in `config/tools.yaml`; no facility
  name, no distance, no zone).
- **Documents and pages are data.** Not touched (no document or page is read).
- **Module boundaries.** `dalila_tools` imports `modules.dalila_data.contract` and `kernel.*` only, plus
  `modules.agent.contract` in two tests (`test_models.py`, `test_contract.py`); it runs no SQL on `dalila_data` (schema-isolation test). New entry in the
  import-linter list.
- **Languages.** Tool descriptions are English (read by the agent's model); titles of catalogue entries carry
  French and Arabic; READMEs in French. No screen.
- **No secret.** Not touched.

## Interaction surface

- **`dalila_data` contract:** four new functions, five new models and two type aliases, four Protocol methods. No existing function,
  model, ordering or table changes. `DalilaSource` gains methods, so any other implementation must add them; the
  only one is `ImportedSchemaSource` (`service.py:20-25`). No consumer outside the module exists today (checked:
  grep of `modules.dalila_data` under `platform/`).
- **Future consumers of `dalila_tools`:** #30 (conversation, through `modules.agent`) builds `ToolSpec`s from
  `contract.TOOLS`; D1-09 map may use `search_lots` and `lot_sheet`; #27 (activity rules) may add catalogue fields
  later. #31 (`dalila_sources`, unmerged) neither imports nor expects these modules.
- **Shared files:** `platform/pyproject.toml` (one line in the independence list, one package-data line). #31 adds
  `"modules.dalila_sources",` to the same list and a dependency line: a trivial textual merge, which is why
  `dalila_tools` goes on its own line. `app/api.py`, `app/access.py`, `app/tests/test_access.py` are not touched
  (no health route, as `agent`), so no conflict with #31 there.
- **Schema:** one new empty schema `dalila_tools` (version table only), covered by
  `EXPECTED_RELATIONS` defaults (`kernel/tests/test_migrations_all.py:34`). No table added to `dalila_data`.
- **Roles, events, jobs, screens:** none. No route; nothing scheduled; no screen.

## Risks and open questions

No `BLOCKING` question remains. The questions raised by the first version of this plan, with their answers:

- **Q1 (data), answered by the dispatcher.** Port, airport and station are not `zone_services` categories; they
  are amenity ids 1 (airport), 2 (port), 3 (railway station) of `zone_amenities`, with a recorded distance in km and
  the facility's name as label; the full id mapping (1 to 8, 10 to 12) and the eleven OSM categories go into
  `config/tools.yaml`, marked `to_confirm` because the mapping is inferred from AFI's application display. The plan
  now reads amenities for proximity and ranking (recorded only, no geodesic: amenities have no geometry), keeps the
  recorded-plus-geodesic pair for OSM services on the sheets, and adds `list_zone_amenities` to U1.
- **Q2 (decision), ruled as proposed.** U6 builds the engine and ships `config/catalogue.yaml` empty; both tools
  answer `no_written_source`. The entries are issue #132 "Dalila: incentive and qualification catalogue from cited
  texts", named in the module README. Activity admissibility per zone stays with #27.
- **Q3, answered.** `source = osm` means OpenStreetMap. Every recorded distance, services and amenities, is
  `as_recorded`, method unknown, never called road or straight-line.
- **Q4, confirmed.** Codes stay raw (T5); no tool says "available". The unit and value strings of amenities 6 to 12
  are returned as recorded.
- **Q5, confirmed as assumed.** `area_subdivided` is the area column, `to_confirm`, unit not stated; the box, the
  weights and caps are `to_confirm` too.
- **Q6, confirmed.** Hidden zones are never served (T6).
- Non-blocking: the amenity-id mapping is inferred, not documented. If AFI's data dictionary later disagrees, only
  `config/tools.yaml` changes; `test_real_sheets.py` fails if an unmapped amenity id or an unlisted service category
  appears after a new dump.
- Risk: PostGIS `geography` casts must resolve: the adapter qualifies them `public.` as `build.py:462` does.
- Open blocker issues: #25 is open (its branch is this plan's base); the contract assumed is the one in its
  worktree at `739a341`, quoted above.

## Verification

1. Gates from `platform/`: `lint-imports` and `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`; image tests by the
   dispatcher (only `afi_data` and `dalila_dump` items may skip).
2. On the dispatcher's imported database (after `sh docker/dalila/rebuild.sh`): `cd platform && pytest -m
   dalila_dump modules/dalila_data modules/dalila_tools -rs -s`; expect every check to pass and print counts only.
3. By hand (ruling 26-8): a person calls `zone_sheet`, `zone_proximity` and `rank_lots(requested_area=...)` for a
   handful of zones from a Python shell (`from modules.dalila_tools import contract`) and compares the recorded
   distances, service lists and lot areas with AFI's data.
4. Regression signals: a `test_real_*` check failing after a new dump (shape changed); `test_spatial.py` geodesic
   values drifting (PostGIS version change).

## Out of scope

Ontology and SPARQL (#28, #29), the conversation and agent wiring (#30), the map (#32, D1-09), activity rules per
zone (#27), incentive and qualification entries (#132), meanings of AFI's codes (Q4), price as a ranking criterion
(unit undocumented), unit conversion of amenity distances or values, geodesic distances to port, airport or station
(no geometry; no geocoding of facility names), merging spelling variants of facility names, motorway and main road
as ranking criteria or proximity kinds (shown on the sheet only), road distances, nearest service across zones,
HTTP routes and a health route for `dalila_tools`, any screen.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `6d16661`. Rulings 1 to 5 of the decision-maker
on these findings were applied as stated.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *Sheet provenance incomplete* (audit and red team, major). `SourceTable` lacked `zone_indicators` and
    `zone_outlines`, and sheet counts cited only the zone row. Now: both tables are in `SourceTable`; a citation
    rule for counts and sets (`CountSource`: the rows counted when 1 to 50, otherwise a stated `AggregateRef` with
    table, filter in words and count, never the zone row alone); `ZoneSheet.citations` has one `FieldCitation` per
    scalar fact field (`has_outline` from the outline row or a zero aggregate, `direct_jobs` from the indicator row or
    a zero aggregate, `lot_count` and `outline_ok_count` from the rows counted), each `CodeCount` cites its lots.
    The same rule now covers search totals, exclusions, groups and ranking candidates. Tests:
    `test_sheets.py::test_every_sheet_field_has_a_citation`, `test_provenance.py::test_count_source_rule`,
    `test_search.py::test_counts_cite_their_rows`.
  - *Ranking over the agent's parameter limit* (audit, major). `AgentSpec` allows 8 non-context parameters per route
    (`platform/modules/agent/contract.py:32`, `:405-416`); `rank_lots` had 9. Now `rank_lots` drops `step_code` (8
    fields; step filtering stays in `search_lots`), every input model is capped at 8 fields, and two tests build an
    `AgentSpec` holding all nine tools, one route per tool: early in U2 with placeholder functions, finally in U9
    with the real ones (`test_all_tools_register_in_one_agent_spec`).
  - *No real-import check for `lot_proximity`* (both, major). `test_real_proximity.py` now runs `lot_proximity` for
    the first lot of each visible zone, and the new `test_real_tools.py` (U9) calls every tool once on the real
    import.
  - *U2 too large* (audit, major) and *U2 relying on a later wave* (red team, major). U2 is split along the seam
    between types and behaviour: U2 holds `models.py`, a first `contract.py` that only re-exports the models with a
    static `health()` (as `agent`), the migration and `pyproject.toml`; U3 holds configuration, provenance and the
    seams; the catalogue seam moved into `catalogue.py` (U6), so `service.py` never imports it; the contract's tool
    functions and `TOOLS`, which import every tool file, moved to a last unit U9. A build-order rule now forbids any
    import, lazy or not, of a file written in a later wave. Units renumbered: U4 search, U5 proximity, U6
    catalogue, U7 ranking, U8 sheets, U9 contract tools and end-to-end; five waves instead of four.
  - *Rounded score above its maximum* (red team, minor). Weights are validated at load to at most 4 decimal
    places (`"0.2000006"` refused); sub-scores are rounded down to 4 places; contributions and both sums are exact,
    so `score <= max_score` holds by construction. Test: `test_ranking.py::test_score_never_exceeds_max_score`
    with the 0.3333 / 0.0001 weights at sub-score 1 and a grid of sub-scores.
- **Raised and rejected:** none.
- **Could not be checked:** the runtime behaviour of the unbuilt tools, real-import counts and shapes, Docker and
  image gates, and the manual comparison with AFI's data (ruling 26-8); both reviewers said so. The approach did not
  change (same two modules, same tools, same distance rules), so no second round is planned.
