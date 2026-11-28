# Dalila: ontology in Fuseki with multilingual synonyms

- **Issue:** #28 (kata `3jrm`)
- **Status:** Draft (revised after audit round 1)
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_ontology`; `platform/modules/dalila_tools` (two read-only
  contract functions); `platform/app` (health list, access policy, two existing tests); `platform/conftest.py`;
  `platform/Dockerfile`; `docker-compose.yml`; `docker/dalila/rebuild.sh`; `scripts/docker/smoke.sh`;
  `platform/ops_tests`; `docs/docker.md`; `.env.example`. Nothing under `.github/workflows` (ruling 28-B1).
- **Plan item:** D1-04 · phase 1 · wave 2
- **Base:** `origin/main` at `b635c6d` (includes #141, `dalila_tools`)
- **Date:** 2026-11-28

## Context

Dalila must understand an investor who writes "9at3a", "terrain", "plot" or "أرض" and know these are one thing:
a lot. D1-04 (`docs/PLAN.md:117`) asks for nine classes, key properties, `skos:altLabel` synonyms in every
language and dialect, loaded into Fuseki and checked for consistency with HermiT. Done when one SPARQL query links
the Arabizi, French, English and Arabic words for a plot to the same concept.

This issue is on the critical path #28 -> #29 (semantic module: shortlist concepts with BGE-M3, decide, run
SPARQL) -> #30 (guided conversation agent). The contract designed here is what #29 consumes: the list of
concepts with all their labels (to embed), an exact normalized label lookup, a guarded read-only SPARQL call, and
the loaded version (to invalidate #29's embeddings).

The repository is public. The committed vocabulary holds only generic words of the languages (what "lot",
"port" or "electricity" are called). Every word that comes from AFI's dump (zone names, amenity labels) enters
the graph at build time, from the imported database, and is never committed. The team's architecture document
that D1-04 and D1-05 refer to is not in the repository and could not be fetched; the nine classes below are this
plan's choice (see Risks).

## Current state

- `docker-compose.yml:49-64`: a bare `fuseki` service, `secoresearch/fuseki:5.2.0` pinned by digest, entrypoint
  wrapper exporting `ADMIN_PASSWORD` from `FUSEKI_ADMIN_PASSWORD` or 16 random bytes, volume
  `fusekidata:/fuseki-base`, no ports (`:58` "# no ports: no module uses Fuseki yet"), health check `wget` on
  `/$/ping`. No service depends on it; no `networks` is declared anywhere, so every service shares the default
  network. `docs/docker.md:242-246` and `:331` say no module uses Fuseki.
- Inside that image (inspected with `docker run --rm --entrypoint sh`, nothing started):
  `/fuseki-base/configuration/assembler.ttl` defines dataset `ds` with `fuseki:serviceQuery "sparql"`
  (`/ds/sparql`), a read-only Graph Store endpoint `/ds/data` (`serviceReadWriteGraphStore` and `serviceUpdate`
  are commented out), a TDB1 store with `tdb:unionDefaultGraph true`, and a Lucene text index over
  `skos:prefLabel`, `skos:altLabel`, `skos:hiddenLabel` and `rdfs:label`. `/docker-entrypoint.sh` turns on the
  read-write Graph Store when `ENABLE_DATA_WRITE=true`, SPARQL Update when `ENABLE_UPDATE=true`, and rewrites the
  query timeout from `QUERY_TIMEOUT` (ms). Its `shiro.ini` protects only `/$/**` with the admin password;
  `/**=anon`, so dataset endpoints, write endpoints included, need no credentials. Java in the image is Temurin 21;
  the platform image has none.
- `platform/modules/dalila_data/contract.py`: `Zone` `:58` with `name_ar` `:60`, `name_fr` `:61` (no English
  column), `code: int`, raw integer `governorate_id`, `visible: bool` `:73`; `ZoneService` `:119` (`category: str`,
  one-language `name`); `ZoneAmenity` `:133` (`amenity_id: int`, `label_ar` `:137`, `label_fr` `:138`);
  `list_zones(*, visible_only=False)` `:242`, `zone_services(zone_code)` `:272`, `zone_amenities(zone_code)`
  `:277`, `last_import()` `:314` returning `ImportReport` `:209` (`run_id: str`, `content_sha256`), and
  `load_synthetic(engine)` `:324` (tests only, refuses a database holding a real import). Callers pass no engine;
  the adapter opens one connection per call (`adapters/imported.py:74-89`). Its import lock name is in
  `build.py:26`, outside the contract, so a reader cannot take that lock. There is no governorate, sector,
  incentive or procedure table, and no meaning for `governorate_id` (issue-26 plan, "What does not exist").
- `platform/modules/dalila_data/synthetic.py`: an invented set (8 zones with both name columns filled, 12 lots, 4
  services with categories `school`, `hospital`, `port`, 3 amenities with both label columns, every free-text value
  carrying `SYNTH-SENTINEL`).
- `platform/modules/dalila_tools/models.py:20-21`: `DISTANCE_KINDS = ("port", "airport", "station")`, exported by
  its contract. `config/tools.yaml` maps eleven amenity ids to kind slugs (`amenities.kinds`, status
  `to_confirm`) and lists eleven service category codes (`services.categories`); `config.py:185`
  `load_config(path)` returns `(ToolsConfig, ConfigRef)`. Neither mapping is reachable through the contract.
  The module ships `migrations/dalila_tools_0001_schema.py`, which only creates its schema although
  `SCHEMA = None` in its contract.
- `platform/modules/language/contract.py:21` `LanguageCode`, `:23`
  `VarietyCode = Literal["fr","ar","en","de","tr","aeb","aeb-Latn","arq","ayl"]` (Arabizi is `aeb-Latn`);
  `normalize_arabic(text)` `:112` is pure code (NFKC, tashkeel and tatweel stripped, alef/ya/ta marbuta folded).
  `lexicon.py` holds detector cue words, no land vocabulary.
- `platform/modules/retrieval/contract.py`: `index`, `search`, `delete_documents` are real; embeddings go through
  `inference.embed` with task `retrieval.embed` (`:14`). Used by #29, not here.
- `platform/app/api.py:28-37` `MODULES` (ends with `"dalila_data"`; `dalila_tools` is not listed),
  `/health` is "degraded" when any module is down or degraded (`:78-82`), `/ready` fails only on `down`
  (`app/readiness.py:20`). `app/access.py:27-38` keeps `_HEALTH_MODULES` in step, checked by
  `app/tests/test_access.py:58`, the literal tuple at `:177`, and the literal route count at `:238`
  ("20 public: ... 17 modules"). `app/tests/test_api.py:29` (`test_health_ok_with_synthetic_data`,
  `integration`) expects the overall `/health` to be `ok`.
- `platform/app/tests/test_schema_isolation.py:157-169`: every module directory must hold `migrations/` with
  exactly one root revision named `<module>_0001`; `kernel/tests/test_migrations_all.py:34` expects
  `{"alembic_version"}` in each owner's schema, generically.
- `platform/pyproject.toml:77-85`: the independence contract lists every module, `dalila_tools` last;
  `[tool.setuptools.package-data]` lists only `modules.inference` and `modules.voice`. No RDF or OWL library is a
  dependency. Product code has no `httpx`/`requests` client; `app/healthcheck.py:10` uses `urllib.request` with a
  no-redirect opener.
- Tests: `.github/workflows/tests.yml:15` sets `AFI_TESTS_FORBID_SKIPS=1`, `:23` starts only `postgres redis`,
  `:43` runs `pytest -rs`; the runner has no Java this plan may rely on. `kernel/pytest_skip_gate.py:14` allows
  skips only under `afi_data` and `dalila_dump`. A workflow edit is rejected by
  `platform/ops_tests/test_commands.py:247`. `platform/conftest.py:21-35` forces stores to memory. The CI
  `images` job (`tests.yml:66-73`) runs `scripts/docker/smoke.sh --no-build` on the built images: the only place
  Fuseki, and after U9 Java, run in CI. Smoke steps at `smoke.sh:118-309` ("start" `:148` already requires
  `fuseki` healthy, "load twice" `:206`, "products" `:242`, "logs" `:296`); the script uses bash process
  substitution.
- `platform/ops_tests/test_compose.py`: `LONG_RUNNING`/`ONE_SHOT` `:14-15` are the exact service set;
  `check_ports` `:130` forbids a Fuseki port; `check_host_mounts` `:142` forbids bind mounts outside `load`;
  `check_fuseki` `:220` pins the password variable and the `fusekidata` volume. Nothing checks networks yet.
- `platform/Dockerfile:5` slim-bookworm base, no apt step, `:17` `pip install -e .`, `:25-26` non-root user 10001.
- `docker/dalila/rebuild.sh:84-91`: runs `dc run --rm dalila-import`, keeps `IMPORT_STATUS`, the trap cleans up
  and exits with it. `modules/dalila_data/README.md:32-40` documents exit codes 0, 1, 3 and promises that after
  the commit nothing makes the command fail.

**What does not exist**

- No ontology, RDF or OWL file; no `rdflib` or `owlready2`; no Java outside the Fuseki image; no SPARQL or Fuseki
  client; no `FUSEKI_URL`-style setting; no module named semantic or ontology; nothing reserved for #29 or #30.
- No English zone name, no Arabizi anywhere in the data; no name table for governorates; no sector, incentive or
  procedure data (incentives are #132, activity rules per zone are #27).
- No write access to Fuseki today: the dataset is read-only until `ENABLE_DATA_WRITE` is set.
- No way to read `dalila_tools`' amenity-kind mapping or service categories through its contract.
- No Java on the CI `platform` runner or on the developer machine this plan may count on (ruling 28-B1).

## Approach

A new module `dalila_ontology` builds one RDF graph, checks it with HermiT, and replaces one named graph in
Fuseki with it in a single Graph Store `PUT`. It holds no PostgreSQL table; it ships only the root migration that
every module needs (creates its empty schema, as `dalila_tools` does).

**The graph** has four parts, assembled by code:

1. `vocabulary/tbox.ttl` (committed): the ontology header, the nine classes, the properties, `owl:AllDisjointClasses`
   over the nine classes, domains and ranges, and the SKOS label properties declared as `owl:AnnotationProperty`
   so the graph stays OWL 2 DL.
2. `vocabulary/labels.yaml` (committed, generic words only): labels for the nine classes, for the properties, and
   for curated individuals: the transport kinds (`port`, `airport`, `station`, `motorway`, `main_road`), the
   utility kinds (`electricity`, `drinking_water`, `natural_gas`, `sanitation`, `telephone`, `maintenance`) and one
   Service individual per service category code of `dalila_tools`.
3. Generated at build time from `dalila_data` (never committed): one `Zone` individual per **visible** zone, with
   `dal:zoneCode`, `skos:prefLabel` from `name_fr`@fr and `name_ar`@ar; the French and Arabic amenity labels of
   each mapped amenity id as `skos:altLabel` of the matching curated kind; links from a zone to the kinds for
   which the import holds at least one row (`dal:hasInfrastructureInfo`, `dal:hasUtilityInfo`,
   `dal:hasServiceInfo`).
4. `skos:hiddenLabel` with the normalized form of every label (pure code), and the version triples.

**The nine classes** (namespace `https://afi-platform.invalid/dalila/ontology#`, prefix `dal:`): `Zone`, `Lot`,
`Governorate`, `Infrastructure` (transport: port, airport, station, motorway, main road), `Utility` (networks
inside a zone: electricity, drinking water, gas, sanitation, telephone, maintenance), `Service` (services near a
zone: bank, school, hospital, ...), `ActivitySector`, `Incentive`, `Procedure`. They follow the AFI use case:
choosing a lot (location, surface, infrastructure), incentives, procedures.

**Properties.** Object: `dal:inZone` (Lot -> Zone, functional), `dal:inGovernorate` (Zone -> Governorate,
functional), `dal:hasInfrastructureInfo` (Zone -> Infrastructure), `dal:hasUtilityInfo` (Zone -> Utility),
`dal:hasServiceInfo` (Zone -> Service), `dal:allowsSector` (Zone -> ActivitySector), `dal:appliesToSector`
(Incentive -> ActivitySector), `dal:requiredFor` (Procedure -> Lot). Data: `dal:zoneCode` (Zone, `xsd:integer`,
functional), `dal:toolKind` (Infrastructure or Utility, `xsd:string`, functional), `dal:amenityId`
(Infrastructure or Utility, `xsd:integer`), `dal:serviceCategory` (Service, `xsd:string`, functional). The
`...Info` properties mean "the imported data holds a row for this zone and this kind"; values and distances stay
in `dalila_tools`. `Lot`, `Governorate`, `ActivitySector`, `Incentive` and `Procedure` get labels but no
individuals in this issue: no source holds them (see Out of scope).

**Language tags and synonym coverage.** Tags are exactly the `VarietyCode` values of the language contract
(`aeb-Latn` for Arabizi). Every one of the nine classes carries, **in each of the nine varieties, one
`skos:prefLabel` and at least one `skos:altLabel`** (the synonyms the issue asks for). Every curated individual
carries a `skos:prefLabel` in each of the nine varieties and at least one `skos:altLabel` in `fr`, `ar`, `en` and
`aeb-Latn`. `Lot` carries `"terrain"@fr`, `"plot"@en`, `"أرض"@ar` and `"9at3a"@aeb-Latn` among its labels.

**Mapping dump values to curated kinds is done through `dalila_tools`' contract, never by copying its config.**
U2 adds `amenity_kinds() -> dict[int, str]` and `service_categories() -> tuple[str, ...]` to that contract (both
read the already loaded `tools.yaml`). Curated individuals carry `dal:toolKind` (transport and utility kinds) or
`dal:serviceCategory`; at build time an amenity row maps to the curated individual whose `toolKind` equals
`amenity_kinds()[amenity_id]`; a service row maps by `serviceCategory == category`. Unmapped ids and categories
are counted in the report and contribute nothing.

**Normalization** (`normalize.py`, pure), in this order: NFKC; `language.contract.normalize_arabic`; `casefold`;
**NFKD**, then every combining mark (Unicode category `Mn`) removed, so precomposed `é` loses its accent and
`أ` becomes `ا`; NFC; every character that is not a letter or a digit turned into a space; spaces collapsed and
trimmed. Digits are kept (Arabizi "9" and "3" are letters). A label that normalizes to the empty string is
rejected (curated) or skipped and counted (generated).

**Fuseki.** The compose service gets `ENABLE_DATA_WRITE: "true"` and `QUERY_TIMEOUT: "10000"` (SPARQL Update stays
off) and moves to a new network `semantic` (`internal: true`) that only the platform services (`x-platform`
anchor: migrate, api, worker, voice, load) also join; `web`, `postgres` and `redis` stay on `default` only. The
graph lives in the named graph `https://afi-platform.invalid/dalila/graph/ontology` of dataset `ds`; reads go to
`/ds/sparql`, the write is one `PUT /ds/data?graph=<iri>` with `application/n-triples`.

**HermiT** runs through `owlready2` (it ships the HermiT jar and calls `java`), in a child process with a time
limit. **Java exists only in the platform image** (U9 adds `default-jre-headless`). Every pytest path replaces
the child process or the reasoner with a fake, so `pytest` passes with no Java and no skip. The real HermiT runs
inside the image in the smoke step (U10b), which the unchanged CI `images` job already runs: it checks the
shipped graph (`rebuild`, consistent) and runs `reasoner-selftest`, which must report a committed consistent
probe graph consistent **and** a committed inconsistent probe graph (one individual typed in two disjoint
classes) inconsistent, so a reasoner that silently answers "consistent" is caught.

**Rejected alternatives.** A pure-Python consistency check is not HermiT, which the issue names. Authenticating
writes with the admin password does not work: the password is random by default and never printed, and Fuseki's
`shiro.ini` cannot be changed without a bind mount that `check_host_mounts` forbids; the internal network gives
the same boundary (only containers that already hold the database credentials can write). Lot individuals are
not added: the 6,000-odd lots, their states and areas belong to `dalila_data` and `dalila_tools`, and a copy would
go stale and compete with the tools for facts. Taking `dalila_data`'s import lock is not possible through its
contract; R9 detects a concurrent import instead.

### Rules this plan guarantees (each with its test)

- **R1 Consistent or nothing.** Nothing is written to the store unless the reasoner has reported the complete graph
  (T-box, labels, generated part) consistent in this run; an inconsistent graph, a missing `java`, a crash or a
  timeout raise and leave the previously loaded graph untouched.
  `test_service.py::test_inconsistent_graph_is_never_written`, `::test_reasoner_unavailable_writes_nothing`;
  the real HermiT path: smoke `reasoner-selftest`.
- **R2 Whole-graph replace.** A rebuild writes with exactly one request that replaces the named graph; no
  delete, no partial insert, no second request. A failed write leaves the error raised and the report marked not
  loaded. `test_fuseki_store.py::test_replace_is_one_put_of_the_whole_graph`, `::test_failed_put_raises`.
- **R3 Read-only, closed queries.** `select` accepts only SELECT and ASK queries; it refuses SPARQL Update,
  `SERVICE` anywhere (federation, an SSRF path from Fuseki), any dataset clause (`FROM`, `FROM NAMED`), CONSTRUCT
  and DESCRIBE, any query over 20,000 characters, and bindings whose name is not a SPARQL variable name. The
  memory store also sets `rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS = False` so rdflib never fetches a graph named
  in a query. `test_sparql_guard.py` (one case per refusal), `test_memory_store.py::test_never_loads_remote_graphs`.
- **R4 Bounded calls.** Every Fuseki call has a timeout from settings (query 10 s, load 60 s, health 1 s), never
  follows a redirect, and reads at most 8 MiB of response; `select` returns at most `MAX_ROWS = 1000` rows and
  says when it truncated. The reasoner child is killed with its process group after `reasoner_timeout_s` (120 s).
  `test_fuseki_store.py::test_redirect_not_followed`, `::test_oversized_response_refused`,
  `::test_hanging_server_times_out`; `test_reasoner.py::test_timeout_kills_child` (fake child that sleeps).
- **R5 No AFI words in git, no hidden zone in the graph.** Generated labels come only from `name_fr`, `name_ar` of
  visible zones and `label_fr`, `label_ar` of amenity rows of visible zones. Service `name`, document file names,
  prices, areas, distances, lots and holders never enter the graph.
  `test_abox.py::test_only_allowed_fields_reach_the_graph` (sentinel strings in every other field must not
  appear in the serialized graph), `::test_hidden_zone_absent`.
- **R6 Labels are well formed.** Curated vocabulary: at most one `prefLabel` per resource and language, no label
  both `prefLabel` and `altLabel` of one resource (SKOS S13/S14), every normalized `(language, label)` pair
  belongs to one curated resource, and the coverage rules above hold; a violation fails the vocabulary load. A
  generated label whose normalized form equals a curated label of another resource (any curated label, for a zone
  name), or a label the target already has, is skipped and counted in `labels_skipped`. `test_vocabulary.py`,
  `test_graph.py::test_generated_label_conflicts_skipped`.
- **R7 Deterministic version.** The version is the SHA-256 of the sorted N-Triples of
  `rdflib.compare.to_canonical_graph(graph)` without the version triples, so blank nodes (the disjointness list,
  union domains) do not change it; two builds from the same data, even with the T-box parsed twice, give the same
  version. `test_graph.py::test_same_input_same_version`, `::test_reparsed_tbox_same_version`,
  `::test_one_label_changes_version`.
- **R8 No model call, no text in logs.** The module imports neither `inference` nor any name of
  `language.contract` other than `normalize_arabic` and `VarietyCode`; logs and error messages carry exception
  types, reason codes and counts, never a label or a query text.
  `test_service.py::test_logs_never_carry_label_or_query_text`; `test_contract.py::test_no_inference_import`.
- **R9 One import per graph.** The facts are read between two `dalila_data.last_import()` calls; if the `run_id`
  differs (an import committed while reading), the read is retried once, and a second difference raises
  `ImportChanged` and writes nothing. The graph's `dal:sourceImportRun` is that unchanged `run_id`.
  `test_abox.py::test_import_committed_during_read_retries_then_refuses`, `::test_stable_import_read_once`.
- **R10 Complete enumeration.** `concepts()` never truncates: it pages concept IRIs (`ORDER BY`, `LIMIT 500`,
  `OFFSET`) until a short page, then fetches labels per page with `VALUES`; each response stays under the 8 MiB
  cap. `test_service.py::test_concepts_complete_past_page_and_row_cap` (1,201 individuals).

### Contract for #29 (`modules/dalila_ontology/contract.py`)

```python
NAMESPACE = "https://afi-platform.invalid/dalila/ontology#"
INDIVIDUALS = "https://afi-platform.invalid/dalila/id/"          # zone/<code>, kind/<slug>, service/<code>
GRAPH_IRI = "https://afi-platform.invalid/dalila/graph/ontology"
CLASSES: tuple[str, ...]          # the nine class IRIs, in the order listed above
VARIETIES: tuple[str, ...]        # typing.get_args(language.contract.VarietyCode)
MAX_ROWS = 1000

class Label(BaseModel):  text: str; lang: str | None
class Concept(BaseModel):
    iri: str; kind: Literal["class", "individual"]; class_iri: str | None   # class of an individual
    pref_labels: dict[str, str]; alt_labels: list[Label]
    zone_code: int | None; tool_kind: str | None; service_category: str | None; amenity_ids: list[int]
class ConceptMatch(BaseModel):  iri: str; kind: Literal["class", "individual"]; class_iri: str | None
class Term(BaseModel):  kind: Literal["iri", "literal", "bnode"]; value: str; lang: str | None; datatype: str | None
class SelectResult(BaseModel):  variables: list[str]; rows: list[dict[str, Term]]; truncated: bool
class AskResult(BaseModel):  value: bool
class OntologyVersion(BaseModel):  sha256: str; source_import_run: str | None
class ConsistencyReport(BaseModel):  consistent: bool; reasoner: Literal["hermit"]; seconds: float
class LoadReport(BaseModel):
    version: str; triples: int; zones: int; zones_unnamed: int; labels_generated: int
    labels_skipped: int; amenity_ids_unmapped: int; service_categories_unmapped: int
    consistency: ConsistencyReport; loaded: bool

class OntologyError(Exception)                # base; carries a reason code, never text from data or queries
class OntologyInconsistent(OntologyError)     # HermiT says inconsistent
class ReasonerUnavailable(OntologyError)      # no java, crash, timeout
class StoreUnavailable(OntologyError)         # Fuseki unreachable, non-2xx, oversized, timeout
class QueryRefused(OntologyError)             # R3
class ImportChanged(OntologyError)            # R9

def rebuild() -> LoadReport                   # build, HermiT, one PUT (R1, R2, R9)
def check() -> ConsistencyReport              # build and HermiT, no write
def version() -> OntologyVersion | None       # None when nothing is loaded
def concepts() -> list[Concept]               # the nine classes and every individual, complete (R10)
def match_label(text: str) -> list[ConceptMatch]   # normalized exact match on hiddenLabel, sorted by IRI
def select(query: str, bindings: dict[str, str | int] | None = None) -> SelectResult | AskResult
def health() -> ModuleHealth
```

Each contract function forwards **all its arguments** unchanged to the same-named `service` function (lazy
import) and returns its result. Bindings are appended as a trailing SPARQL `VALUES` clause (rendered with
rdflib's `n3()`; a `str` that starts with `NAMESPACE` or `INDIVIDUALS` binds as an IRI, any other `str` as a plain
literal, an `int` as `xsd:integer`), then the whole query is parsed and checked again before it is sent.
`health()` returns `ok` when the store answers, loaded or not, with `details = {"store", "loaded", "version"}`
(`version` is the first 12 hex characters or None), and `degraded` (never `down`, so `/ready` does not fail on the
semantic store) when it does not answer; it catches every `OntologyError`. So an empty store keeps the overall
`/health` at `ok` (`app/tests/test_api.py:29`), and "not loaded yet" is visible in the details.
`version().source_import_run` is the `run_id` of R9, or None when nothing was imported.

## Work units

Every path below is relative to the repository root. `O` = `platform/modules/dalila_ontology`. Each unit's
"Done when" runs only that unit's own test files, because peers in the same wave are creating files in the same
folder.

### U1a: module registration

- **Module:** `dalila_ontology`
- **Depends on:** none
- **Files:** `platform/pyproject.toml`, `O/__init__.py`, `O/migrations/dalila_ontology_0001_schema.py`,
  `O/tests/__init__.py`.
- **Change:**
  - `pyproject.toml`: dependencies `"rdflib>=7.1,<8"` and `"owlready2>=0.47,<1"` (comment: "HermiT; needs Java,
    present only in the platform image"); append `"modules.dalila_ontology"` to the independence contract list;
    package-data `"modules.dalila_ontology" = ["vocabulary/*.ttl", "vocabulary/*.yaml", "queries/*.rq",
    "probes/*.ttl"]`.
  - Migration: a copy of `modules/dalila_tools/migrations/dalila_tools_0001_schema.py` with `revision =
    "dalila_ontology_0001"`, `down_revision = None`, `SCHEMA = "dalila_ontology"`, docstring "Root revision of the
    `dalila_ontology` schema; the module keeps its graph in Fuseki and has no table."
  - `__init__.py` files: one-line docstrings.
- **Tests:** the existing `app/tests/test_schema_isolation.py::test_every_module_has_one_root_revision` and
  `kernel/tests/test_migrations_all.py` cover the migration.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_schema_isolation.py
  kernel/tests/test_migrations_all.py -rs` is green.

### U1b: contract and settings

- **Module:** `dalila_ontology`
- **Depends on:** U1a
- **Files:** `O/contract.py`, `O/settings.py`, `O/tests/test_contract.py`, `O/tests/test_settings.py`.
- **Change:**
  - `contract.py` exactly as in "Contract for #29": constants, models (frozen, `extra="forbid"`), errors (each
    with a `reason: str` attribute), and the seven functions, each `from modules.dalila_ontology import service`
    inside the body, then `return service.<same name>(<every argument, same names>)`. `SCHEMA = None`.
    `VARIETIES = typing.get_args(VarietyCode)`.
  - `settings.py`: `DalilaOntologySettings(BaseSettings)`, `env_prefix="DALILA_ONTOLOGY_"`,
    `env_file=REPO_ROOT/".env"`, `extra="ignore"`, fields `store: Literal["fuseki","memory"] = "fuseki"`,
    `fuseki_url: str = "http://fuseki:3030/ds"` (validator: scheme http or https, a host, no userinfo, query or
    fragment, trailing slash removed), `query_timeout_s: float = 10`, `load_timeout_s: float = 60`,
    `health_timeout_s: float = 1`, `reasoner_timeout_s: float = 120`, `reasoner_memory_mb: int = 1024`, all
    `> 0`; `@lru_cache get_ontology_settings()`. Follow `modules/dalila_data/settings.py`.
- **Tests:** `test_contract.py::test_nine_classes_in_namespace`, `::test_varieties_match_language_contract`,
  `::test_models_reject_extra_fields`, `::test_contract_forwards_arguments` (a fake `service` module injected with
  `monkeypatch.setitem(sys.modules, ...)` records the call; `match_label("x")` and `select("q", {"a": 1})` reach
  it with those exact arguments and the return value comes back unchanged; the five argument-less functions too),
  `::test_no_inference_import` (AST scan of every `.py` under `O/` except `tests/`: no `modules.inference`, and
  from `modules.language.contract` only `normalize_arabic` and `VarietyCode`).
  `test_settings.py::test_rejects_url_with_credentials_query_or_fragment` (parametrised, plus a valid URL and the
  trailing slash case), `::test_rejects_non_positive_timeouts`, `::test_defaults`.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_contract.py
  modules/dalila_ontology/tests/test_settings.py -rs && lint-imports` is green.

### U2: two vocabulary readers on `dalila_tools`' contract

- **Module:** `dalila_tools`
- **Depends on:** none
- **Files:** `platform/modules/dalila_tools/contract.py`, `platform/modules/dalila_tools/tests/test_contract_vocabulary.py`
  (new), `platform/modules/dalila_tools/tests/test_contract.py` (only if it pins `__all__` or the function list).
- **Change:** add `amenity_kinds() -> dict[int, str]` (a copy of `amenities.kinds` from the loaded config) and
  `service_categories() -> tuple[str, ...]` (`services.categories`, in file order), both through
  `config.load_config()` the way the other tools load it; add both to `__all__`. No new config, no DB access.
- **Tests:** `test_contract_vocabulary.py::test_amenity_kinds_match_config_file` (keys positive, values match
  `^[a-z][a-z_]*$`, equal to what `load_config()` returns), `::test_service_categories_unique_and_ordered`,
  `::test_returned_values_are_copies` (mutating the result does not change the next call).
- **Done when:** `cd platform && pytest modules/dalila_tools -rs` is green.

### U3a: label normalization

- **Module:** `dalila_ontology`
- **Depends on:** U1a
- **Files:** `O/normalize.py`, `O/tests/test_normalize.py`.
- **Change:** `normalize_label(text: str) -> str` exactly as in the Approach (order matters: NFKD after
  `casefold`).
- **Tests:** `"أرض"`, `"ارض"`, `"إرض"` and `"آرض"` equal; tashkeel stripped; `"Électricité"` and
  `"ÉLECTRICITÉ"` give `"electricite"` (precomposed input, the NFKC-only trap); `"9at3a"` unchanged and `"9AT3A"`
  folds to it; `"l'aéroport"` gives `"l aeroport"`; tabs and repeated spaces collapse; `""`, `"   "` and `"'-."`
  give `""`.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_normalize.py -rs` is green.

### U3b: curated vocabulary

- **Module:** `dalila_ontology`
- **Depends on:** U1b (constants), U2 (`amenity_kinds`, `service_categories`), U3a (`normalize_label`)
- **Files:** `O/vocabulary/tbox.ttl`, `O/vocabulary/labels.yaml`, `O/vocabulary.py`, `O/tests/test_vocabulary.py`.
- **Change:**
  - `tbox.ttl`: ontology header `<https://afi-platform.invalid/dalila/ontology>` `a owl:Ontology`; the nine classes
    (`owl:Class`); `owl:AllDisjointClasses` over them; the properties of the Approach with `rdfs:domain`,
    `rdfs:range`, `owl:FunctionalProperty` where stated (`toolKind` and `amenityId` take the union
    `Infrastructure or Utility` as domain); `skos:prefLabel`, `skos:altLabel`, `skos:hiddenLabel` declared
    `owl:AnnotationProperty`; `owl:versionInfo` used as annotation. No individual.
  - `labels.yaml`: `classes:` and `properties:` keyed by local name, `individuals:` keyed by slug with `class`, and
    `tool_kind` or `service_category`; each entry `pref: {<variety>: str}` and `alt: {<variety>: [str, ...]}`.
    Generic words only, never a zone name or a label copied from data. Content per the coverage rules of the
    Approach; `Lot` has `"terrain"` (fr), `"plot"` (en), `"أرض"` (ar) and `"9at3a"` (aeb-Latn) among its labels;
    one curated individual per value of `dalila_tools.contract.amenity_kinds()` and per code of
    `service_categories()`. A header comment says the dialect, German and Turkish labels await review by native
    speakers.
  - `vocabulary.py`: `load_vocabulary() -> Vocabulary` (Pydantic, `extra="forbid"`) reading both files with
    `Path(__file__).with_name("vocabulary")`; validates R6 and the coverage rules and raises `VocabularyError`
    naming the entry key and the rule (never the label text); `tbox_graph() -> rdflib.Graph`.
- **Tests:** `test_shipped_vocabulary_loads`, `test_every_class_has_pref_and_alt_in_every_variety`,
  `test_every_individual_has_pref_in_every_variety_and_alt_in_fr_ar_en_arabizi`,
  `test_plot_words_are_labels_of_lot` (the four words, with tags `aeb-Latn`, `fr`, `en`, `ar`),
  `test_one_curated_individual_per_tool_kind` (against U2), `test_one_service_individual_per_category`,
  `test_distance_kinds_are_infrastructure` (every `DISTANCE_KINDS` value is an Infrastructure individual),
  `test_class_missing_alt_in_one_variety_rejected`, `test_two_pref_labels_same_language_rejected`,
  `test_pref_and_alt_same_label_rejected`, `test_same_normalized_label_on_two_resources_rejected`,
  `test_unknown_variety_rejected`, `test_label_empty_after_normalization_rejected`,
  `test_tbox_parses_and_declares_nine_disjoint_classes`. The rejection tests use small YAML written to `tmp_path`.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_vocabulary.py -rs` is green.

### U4a: SPARQL guard and memory store

- **Module:** `dalila_ontology`
- **Depends on:** U1b (models, errors)
- **Files:** `O/sparql.py`, `O/adapters/__init__.py`, `O/adapters/memory.py`, `O/tests/test_sparql_guard.py`,
  `O/tests/test_memory_store.py`.
- **Change:**
  - `sparql.py`: `prepare(query, bindings) -> PreparedQuery(text, form: "select"|"ask")` implementing R3: length
    cap; `rdflib.plugins.sparql.prepareQuery` (an Update does not parse as a query and is refused); form check;
    refusal of any dataset clause (`FROM`, `FROM NAMED`) read from the parsed query; refusal of any
    `ServiceGraphPattern` anywhere in the algebra; binding names `^[A-Za-z_][A-Za-z0-9_]*$`; values rendered as in
    the contract section; the whole check run again on the text with `VALUES` appended. `QueryRefused.reason`
    is one of `too_long`, `not_a_query`, `form`, `dataset_clause`, `service`, `binding_name`, `binding_value`.
  - `adapters/__init__.py`: `TripleStore` Protocol: `replace_graph(graph_iri: str, ntriples: bytes) -> None`,
    `query(prepared, *, max_rows: int) -> SelectResult | AskResult`, `ping() -> bool`.
  - `adapters/memory.py`: sets `rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS = False` at import; `MemoryStore` on an
    `rdflib.Dataset(default_union=True)`; `replace_graph` under a `threading.Lock` (parse into a new graph first,
    swap after); `query` runs only a `PreparedQuery` and truncates at `max_rows` with `truncated=True`.
- **Tests:** `test_sparql_guard.py`: refuses `INSERT DATA`, `DELETE WHERE`, `LOAD`, `CLEAR`; a `SERVICE` clause at
  top level and nested in `OPTIONAL`; `SELECT * FROM <https://example.invalid/probe> WHERE {?s ?p ?o}`; `FROM
  NAMED`; `CONSTRUCT`; `DESCRIBE`; 20,001 characters (and accepts 20,000); a binding named `x y`; a literal binding
  carrying `"} ; DROP` (it stays one literal and the query still parses as one SELECT); accepts SELECT and ASK
  with and without `VALUES`. `test_memory_store.py`: replace then select; a second replace removes old triples;
  1,001 matching rows with `max_rows=1000` give 1,000 and `truncated`, 1,000 give `truncated=False`; a concurrent
  reader sees the old or the new graph, never a mix; `test_never_loads_remote_graphs` (flag is False after
  import, and a hand-built prepared query naming a `FROM` graph returns no row and opens no URL: `urllib`
  patched to fail the test if called).
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_sparql_guard.py
  modules/dalila_ontology/tests/test_memory_store.py -rs` is green.

### U4b: Fuseki store

- **Module:** `dalila_ontology`
- **Depends on:** U4a (Protocol, `PreparedQuery`), U1b (settings)
- **Files:** `O/adapters/fuseki.py`, `O/tests/fake_fuseki.py`, `O/tests/test_fuseki_store.py`.
- **Change:**
  - `adapters/fuseki.py`: `FusekiStore(base_url, query_timeout_s, load_timeout_s, health_timeout_s)` on
    `urllib.request` with an opener whose redirect handler refuses redirects (as `app/healthcheck.py:10`).
    `query`: `POST {base}/sparql`, form `query=`, `Accept: application/sparql-results+json`, parse JSON into
    `Term` rows, truncate at `max_rows`. `replace_graph`: one `PUT {base}/data?graph=<urlencoded iri>`,
    `Content-Type: application/n-triples; charset=utf-8`; 200, 201 and 204 succeed. `ping`: `ASK {}` with the
    health timeout. Response bodies read with a hard cap of 8 MiB. Any `URLError`, socket timeout, non-2xx or
    cap breach raises `StoreUnavailable(reason)`; the response body is never put in the message.
  - `tests/fake_fuseki.py`: a `ThreadingHTTPServer` on `127.0.0.1:0` in a thread, recording method, path, query
    string, headers and body, with scripted replies (status, body, delay, redirect). Do not import the inference
    module's fake server (module boundary).
- **Tests:** `test_replace_is_one_put_of_the_whole_graph`, `test_failed_put_raises`,
  `test_select_parses_iri_literal_lang_and_datatype`, `test_ask_result`, `test_redirect_not_followed`,
  `test_oversized_response_refused`, `test_hanging_server_times_out` (timeout 0.2 s, fake delays 2 s),
  `test_unreachable_raises_store_unavailable`, `test_error_message_has_no_body_text`.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_fuseki_store.py -rs` is green.

### U5: reasoner wrapper and HermiT child

- **Module:** `dalila_ontology`
- **Depends on:** U1b (`ConsistencyReport`, `ReasonerUnavailable`, settings)
- **Files:** `O/reasoner.py`, `O/reasoner_child.py`, `O/tests/test_reasoner.py`, `O/tests/test_reasoner_child.py`.
- **Change:**
  - `reasoner.py`: `check_consistency(graph, *, timeout_s, memory_mb, child_argv=None) -> ConsistencyReport`.
    Raises `ReasonerUnavailable("java_missing")` when `shutil.which("java")` is None, before starting anything
    (skipped only when a test passes `child_argv`). Writes the graph as N-Triples to a
    `tempfile.TemporaryDirectory`, runs `child_argv or [sys.executable, "-m",
    "modules.dalila_ontology.reasoner_child"]` plus `[<file>, str(memory_mb)]` with `start_new_session=True`,
    captured output and the timeout; on timeout `os.killpg` the group and raise `ReasonerUnavailable("timeout")`;
    a non-zero exit or output that is not exactly `{"consistent": true}` or `{"consistent": false}` raises
    `ReasonerUnavailable("crashed")`. Child output is never logged.
  - `reasoner_child.py`: `main(argv) -> int`: `owlready2.World()`, load the file (`format="ntriples"`), set
    `owlready2.reasoning.JAVA_MEMORY = memory_mb`, `sync_reasoner_hermit(world, infer_property_values=False,
    debug=0)`; print `{"consistent": true}`, or `{"consistent": false}` on `OwlReadyInconsistentOntologyError`;
    exit 3 on any other error, printing nothing.
- **Tests (no Java anywhere):** `test_reasoner.py` with fake children written to `tmp_path` and run by
  `sys.executable`: `test_consistent_child`, `test_inconsistent_child`, `test_garbage_output_is_crashed`,
  `test_non_zero_exit_is_crashed`, `test_missing_java_raises_before_starting` (`shutil.which` patched to None, no
  child started), `test_timeout_kills_child` (child sleeps 30 s and spawns a grandchild; `timeout_s=0.5`; afterwards
  neither process is alive), `test_child_receives_ntriples_file_and_memory`. `test_reasoner_child.py`: calls
  `reasoner_child.main` in-process with `owlready2.sync_reasoner_hermit` monkeypatched: returns normally ->
  prints true, exit 0; raises `OwlReadyInconsistentOntologyError` -> prints false, exit 0; raises `OSError`
  (what a missing `java` gives) -> exit 3, nothing printed; and checks `JAVA_MEMORY` was set.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_reasoner.py
  modules/dalila_ontology/tests/test_reasoner_child.py -rs` is green on a machine without Java.

### U6: graph assembly from the imported data

- **Module:** `dalila_ontology`
- **Depends on:** U1b, U2, U3a, U3b
- **Files:** `O/abox.py`, `O/graph.py`, `O/tests/test_abox.py`, `O/tests/test_graph.py`,
  `O/tests/test_abox_synthetic.py`.
- **Change:**
  - `abox.py`: `ZoneFacts` (code, name_fr, name_ar, amenity rows `(amenity_id, label_fr, label_ar)`, service
    categories) and `read_facts(reader=None) -> ImportFacts(zones, source_import_run)`. The default reader is a
    small object over `dalila_data.contract`: `last_import()`, `list_zones(visible_only=True)`, then
    `zone_amenities` and `zone_services` per zone. R9: read `last_import()` before and after; on a different
    `run_id` retry once; a second difference raises `ImportChanged("import_changed")`. Only the fields named in R5
    are kept.
  - `graph.py`: `build_graph(vocabulary, facts, amenity_kinds, service_categories) -> BuiltGraph(graph, version,
    counts)`: T-box, curated labels with `owl:NamedIndividual` and their class, zone individuals
    (`INDIVIDUALS + "zone/<code>"`), mapped links and generated labels under R6 (skip and count conflicts and
    empties; strip whitespace; drop duplicates after normalization), one `skos:hiddenLabel` per distinct
    normalized label with the source label's tag, then the version triples on the ontology header
    (`owl:versionInfo "<sha256>"`, `dal:sourceImportRun "<run_id>"` when known), the version computed as R7.
    Pure: no I/O.
- **Tests:** `test_abox.py` (fake readers): `test_hidden_zone_absent` (the default reader asks
  `visible_only=True`), `test_only_allowed_fields_reach_the_graph` (sentinels in service `name`, prices, areas,
  distances, document names never appear in the N-Triples), `test_import_committed_during_read_retries_then_refuses`,
  `test_stable_import_read_once`, `test_unmapped_amenity_and_category_counted`. `test_graph.py`:
  `test_zone_gets_code_and_fr_ar_labels`, `test_unnamed_zone_counted_and_kept`,
  `test_amenity_label_becomes_alt_label_of_kind`, `test_same_input_same_version`,
  `test_reparsed_tbox_same_version` (the T-box parsed twice gives different blank node ids and the same version),
  `test_one_label_changes_version`, `test_generated_label_conflicts_skipped` (three cases, each counted in
  `labels_skipped`: a zone name that normalizes like any curated label; an amenity label that normalizes like a
  curated label of a different resource; an amenity label the target kind already has),
  `test_empty_import_builds_tbox_and_curated_only`, `test_hidden_labels_are_normalized_forms`.
  `test_abox_synthetic.py` (`integration`, with the same `skipif(not db_available())` as
  `dalila_data/tests/test_imported_source.py:18`; CI has the database so it runs): temporary database from
  `kernel.testing.temporary_database`, migrate, `load_synthetic`, point `DATABASE_URL` at it with
  `monkeypatch.setenv` and clear the `kernel.config.get_settings` and `kernel.db.get_engine` caches before and
  after; then `read_facts()`: only visible zones, both name tags present, `school` and `hospital` mapped when
  `service_categories()` contains them and counted otherwise.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_abox.py
  modules/dalila_ontology/tests/test_graph.py modules/dalila_ontology/tests/test_abox_synthetic.py -rs` is green.

### U7a: service and the Done-when

- **Module:** `dalila_ontology`
- **Depends on:** U3b, U4a, U4b, U5, U6
- **Files:** `O/service.py`, `O/queries/same_concept.rq`, `O/tests/test_service.py`, `O/tests/test_done_when.py`,
  `O/tests/test_real_ontology.py`.
- **Change:**
  - `service.py`: `store()` returns a process-wide `MemoryStore` when `settings.store == "memory"`, else a
    `FusekiStore` from settings. The seven contract functions, with the contract's positional and keyword
    arguments plus keyword-only test seams (`store=None`, `reader=None`, `reasoner=None`). `rebuild`: `read_facts`
    -> `build_graph` -> reasoner (raise `OntologyInconsistent` when false) -> `store.replace_graph(GRAPH_IRI, ...)`
    -> `LoadReport(loaded=True)`. `check`: the same without the write. `version`, `match_label`: fixed SELECT
    queries through `sparql.prepare` (`match_label` normalizes with `normalize_label` and returns `[]` for an empty
    result without querying). `concepts`: R10 paging. `select`: `prepare` then `store.query(max_rows=MAX_ROWS)`.
    `health`: `ping` then `version()`, mapped as in the contract section. `verify_same_concept() -> bool`: runs
    `queries/same_concept.rq`; true only when there is exactly one row, its concept is `dal:Lot` and `?words` is 4.
    Log lines: event name, reason codes and counts only.
  - `queries/same_concept.rq`: the Done-when query:

    ```sparql
    PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
    SELECT ?concept (COUNT(DISTINCT ?word) AS ?words) WHERE {
      VALUES ?word { "9at3a" "terrain" "plot" "أرض" }
      ?concept skos:prefLabel|skos:altLabel ?label .
      FILTER(STR(?label) = ?word)
    } GROUP BY ?concept
    ```

- **Tests (fake reasoner everywhere; no Java):** `test_done_when.py::test_one_query_links_the_four_words_to_lot`
  (`MemoryStore`, fake reader with two synthetic-shaped zones, fake consistent reasoner; `rebuild`, then the query
  through `select`: one row, `dal:Lot`, 4 words, and the tags `aeb-Latn`, `fr`, `en`, `ar` on those labels;
  `verify_same_concept()` is true), `::test_verify_false_when_a_word_is_missing`. `test_service.py`:
  `test_inconsistent_graph_is_never_written` (the store still holds the previous graph),
  `test_reasoner_unavailable_writes_nothing`, `test_import_changed_writes_nothing`,
  `test_store_failure_reports_not_loaded`, `test_rebuild_twice_same_version`, `test_match_label_variants`
  (`"9at3a"`, `"9AT3A"`, `"ارض"`, `"أرض"`, `"Terrain"` all give `dal:Lot`; `""` gives `[]`),
  `test_concepts_lists_nine_classes_and_individuals`, `test_concepts_complete_past_page_and_row_cap`,
  `test_select_refuses_update_and_from`, `test_health_ok_loaded_and_empty_degraded_unreachable`,
  `test_logs_never_carry_label_or_query_text` (caplog with sentinel words). `test_real_ontology.py`
  (`dalila_dump`, skips allowed; fake consistent reasoner): on a database built by the import command, `check()`
  completes, `zones` equals the number of visible zones, and unmapped plus mapped amenity ids equal the distinct
  ids read; counts only, nothing printed.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_service.py
  modules/dalila_ontology/tests/test_done_when.py modules/dalila_ontology/tests/test_real_ontology.py -rs` is
  green on a machine without Java.

### U7b: command line, reasoner self-test and README

- **Module:** `dalila_ontology`
- **Depends on:** U7a, U5
- **Files:** `O/__main__.py`, `O/probes/consistent.ttl`, `O/probes/inconsistent.ttl`, `O/README.md`,
  `O/tests/test_cli.py`.
- **Change:**
  - `__main__.py` (argparse, `prog="python -m modules.dalila_ontology"`, `main(argv=None) -> int`):
    `rebuild [--json]`, `check [--json]`, `verify` (exit 0 when `verify_same_concept()` is true),
    `reasoner-selftest` (runs the real reasoner on both probes; exit 0 only when `consistent.ttl` is consistent and
    `inconsistent.ttl` is inconsistent). Exit codes 0 ok, 1 failure, 2 usage. Errors print the exception class
    and reason code only.
  - `probes/consistent.ttl`: two disjoint classes, one individual in one of them, a labelled class.
    `probes/inconsistent.ttl`: the same plus that individual typed in the second class. Invented names only.
  - `README.md` (French, as `dalila_data/README.md`): what the graph holds, the nine classes, the commands, exit
    codes, rules R1 to R10, that HermiT runs only inside the platform image (smoke step "ontology"), and that the
    dialect labels await review.
- **Tests:** `test_cli.py` (service and reasoner monkeypatched; no Java): exit codes for `rebuild`, `check`,
  `verify` true and false, `reasoner-selftest` with a fake reasoner that answers correctly (0), always
  "consistent" (1) and raises `ReasonerUnavailable` (1); usage error (2); `--json` output parses and holds no
  label text; both probe files parse with rdflib.
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_cli.py -rs` is green, and the whole
  `cd platform && pytest modules/dalila_ontology -rs && lint-imports` is green without Java.

### U8: app wiring

- **Module:** `platform/app`
- **Depends on:** U7a (`health()` must work)
- **Files:** `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`,
  `platform/conftest.py`.
- **Change:** add `"dalila_ontology"` after `"dalila_data"` in `MODULES`, in `_HEALTH_MODULES`, and in the tuple
  at `test_access.py:177`; at `test_access.py:238` change the public count from 20 to 21 and the comment to
  "18 modules"; in `conftest.py`, next to the other store lines, `os.environ["DALILA_ONTOLOGY_STORE"] = "memory"`
  with the comment "the suite never writes to a shared Fuseki". No workflow file changes.
- **Tests:** existing `app/tests/test_api.py` (the new route answers; `test_health_ok_with_synthetic_data` stays
  `ok` because an empty memory store is `ok`) and `test_access.py`.
- **Done when:** `cd platform && pytest app -rs && lint-imports` is green.

### U9: Compose, image and compose checks

- **Module:** ops
- **Depends on:** none (names fixed by this plan)
- **Files:** `docker-compose.yml`, `platform/Dockerfile`, `platform/ops_tests/test_compose.py`, `.env.example`.
- **Change:**
  - Compose: `fuseki` gets `ENABLE_DATA_WRITE: "true"` and `QUERY_TIMEOUT: "10000"`, `networks: [semantic]`, and
    the comment at `:58` becomes "no ports: only the platform services reach it, on the internal network
    semantic". The `x-platform` anchor gets `networks: [default, semantic]`. Top level:
    `networks: {default: {}, semantic: {internal: true}}`. Nothing else changes (no port, no bind mount, the
    password line and the volume stay as `check_fuseki` requires).
  - Dockerfile: before the `useradd` line, `RUN apt-get update && apt-get install -y --no-install-recommends
    default-jre-headless && rm -rf /var/lib/apt/lists/*` with the comment "HermiT (dalila_ontology) runs on Java,
    only inside this image".
  - `test_compose.py`: `check_networks(compose)`: `fuseki` is on `semantic` only; `semantic` is `internal: true`;
    `web`, `postgres`, `redis` are not on `semantic`; every `x-platform` service is on `default` and `semantic`;
    fuseki's environment does not set `ENABLE_UPDATE`. Add `test_networks_isolate_fuseki` and a mutation case per
    rule in the style of `test_fuseki_and_postgres_and_ci_checkers_reject_violations`.
  - `.env.example`: a commented block `# Dalila ontologie (module dalila_ontology, préfixe DALILA_ONTOLOGY_)` with
    `# DALILA_ONTOLOGY_STORE=fuseki`, `# DALILA_ONTOLOGY_FUSEKI_URL=http://fuseki:3030/ds` and the timeouts.
- **Tests:** `test_compose.py::test_networks_isolate_fuseki` and its mutations; all of `platform/ops_tests` stays
  green.
- **Done when:** `cd platform && pytest ops_tests -rs` is green.

### U10a: rebuild chain and smoke step

- **Module:** ops
- **Depends on:** U7b (the commands it calls), U9 (network, Java in the image)
- **Files:** `docker/dalila/rebuild.sh`, `scripts/docker/smoke.sh`, and `platform/ops_tests/test_docker_scripts.py`
  / `platform/ops_tests/test_smoke.py` only where their existing assertions pin the edited lines.
- **Change:**
  - `rebuild.sh`: after `IMPORT_STATUS=$?`, when it is 0: `dc up -d --wait fuseki`, then
    `dc run --rm --no-deps -T api python -m modules.dalila_ontology rebuild`; on failure print one French warning
    ("import validé ; ontologie non chargée : relancer docker compose run --rm api python -m
    modules.dalila_ontology rebuild") and keep `IMPORT_STATUS` unchanged, which keeps the promise of
    `dalila_data/README.md:40`. The lock is still held during this step.
  - `smoke.sh`: a new `step "ontology"` after "load twice": `sc exec -T api python -m modules.dalila_ontology
    reasoner-selftest` exits 0 (the real HermiT on Java inside the image); `rebuild --json` twice (both `loaded:
    true`, `consistent: true`, same `version`); `verify` exits 0. This is the only place the real HermiT and the
    real Fuseki run in CI (the unchanged `images` job).
- **Tests:** `cd platform && pytest ops_tests -rs`; `bash -n docker/dalila/rebuild.sh scripts/docker/smoke.sh`.
- **Done when:** both are green; `/dockerize-local` runs the smoke with the new step.

### U10b: documentation

- **Module:** docs
- **Depends on:** U9
- **Files:** `docs/docker.md`, `platform/modules/dalila_data/README.md`.
- **Change:**
  - `docs/docker.md`: the services table row and `## Fuseki` (dataset `ds`, named graph, writes on, Update off,
    network `semantic`, who can reach it), the variables table (`DALILA_ONTOLOGY_*`), the smoke step "ontology"
    in the step list, the Java line in the image section (Java is in the platform image only, for HermiT), and
    remove "aucun module ne l'utilise" (`:244`, `:331`).
  - `dalila_data/README.md`: one line under "Une seule commande" that a successful import ends by loading the
    ontology, and that its failure is a warning, not an exit code.
- **Tests:** none beyond review (documentation).
- **Done when:** the two files describe the behaviour of U9 and U10a.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1a, U2, U9 | No dependency; registration, `dalila_tools`, ops files; no shared file |
| 2 | U1b, U3a, U10b | U1b and U3a need U1a; U10b needs U9; disjoint files |
| 3 | U3b, U4a, U5 | U3b needs U1b, U2, U3a; U4a and U5 need U1b; disjoint files |
| 4 | U4b, U6 | U4b needs U4a; U6 needs U3b; disjoint files |
| 5 | U7a | Needs U3b, U4a, U4b, U5, U6 |
| 6 | U7b, U8 | U7b needs U7a and U5; U8 needs U7a; disjoint files |
| 7 | U10a | Needs U7b and U9 |

`platform/pyproject.toml` is touched only by U1a; `platform/conftest.py` only by U8; `docker-compose.yml` only by
U9; no two units share a file.

## Test strategy

- **Spec, tests, code.** Each rule R1 to R10 names its failing test above; the Done-when has its own test
  (`test_done_when.py`) on the in-memory store, and the same query runs against the real Fuseki in the CI images
  job (`smoke.sh` step "ontology", `verify`).
- **No Java, no skip in pytest (ruling 28-B1).** No pytest path starts Java: the reasoner wrapper is tested with
  fake child processes, the child with a monkeypatched `sync_reasoner_hermit`, and every service and CLI test with
  a fake reasoner. `owlready2` and `rdflib` are ordinary Python dependencies, importable without Java. Nothing
  under `.github/workflows` changes.
- **Real HermiT and real Fuseki** run only inside the platform image, in the smoke step "ontology" (U10a), which
  the unchanged CI `images` job runs: `reasoner-selftest` proves HermiT tells a consistent probe from an
  inconsistent one, `rebuild` checks the shipped graph and writes it with the real `PUT`, `verify` runs the
  Done-when query on Jena, so a difference between rdflib and Jena shows there.
- **Real data.** Only `test_real_ontology.py` needs AFI's import (`dalila_dump`, skips allowed), counts only. All
  other tests use hand-made facts or the `dalila_data` synthetic set.
- **Environment for the build:** the test venv needs `rdflib` and `owlready2` installed (from `pyproject.toml`);
  no unit installs anything, and no JRE is needed on the host.
- **Commands.** From `platform/`: `lint-imports`, `pytest -rs`, `pytest ops_tests -rs`; `bash -n` on the two
  scripts; `/dockerize-local` for the image and the smoke.

## Edge cases

- No Dalila import yet (empty tables): the graph holds the T-box and curated vocabulary, is consistent, loads,
  and the Done-when holds (`test_empty_import_builds_tbox_and_curated_only`, smoke on an empty database).
- Nothing loaded in Fuseki yet: `version()` is None, `concepts()` is `[]`, `health` is `ok` with `loaded: false`.
- Fuseki down: `rebuild` raises `StoreUnavailable` after HermiT, nothing half-written; `health` is `degraded`;
  `/ready` stays green.
- An import commits while the facts are read: one retry, then `ImportChanged`, nothing written (R9).
- A zone with no name, or a name that normalizes to empty: the individual keeps its code, no label, counted.
- Two zones with the same name: both keep it; `match_label` returns both, sorted by IRI.
- A zone name equal (after normalization) to any curated label, or an amenity label equal to a curated label of
  another resource: skipped and counted, so the curated words stay unambiguous; an amenity label the target kind
  already has: dropped as a duplicate and counted. The zone keeps its code either way.
- An amenity id absent from `amenity_kinds()`, a service category absent from `service_categories()`: counted.
- The same rebuild twice: same version (R7, canonical blank nodes); a concurrent reader sees the old or the new
  graph (R2, Fuseki transaction; memory store lock).
- Query exactly at 20,000 characters accepted, 20,001 refused; exactly 1,000 rows not truncated, 1,001 truncated;
  `concepts()` with 1,201 individuals returns all of them (R10).
- The reasoner on the boundary of its time limit: a timeout is `ReasonerUnavailable`, never "consistent".
- An old `fusekidata` volume created before this change: the entrypoint re-applies `ENABLE_DATA_WRITE` to the
  volume's assembler at each start, so no manual step is needed (checked by the smoke step on a fresh volume
  and by `/dockerize-local` on an existing one).

## Project rules

- **Numbers from code.** The graph holds no price, area, distance, date or score; tools stay the only source of
  numbers (R5). Codes in the graph (`zoneCode`, `amenityId`) are identifiers copied by code.
- **Humans decide.** Not touched: nothing is awarded, approved, signed, notified or paid.
- **Data protection.** No model call in this module (R8). The graph holds zone names and amenity labels of visible
  zones only; no personal field, no holder, no document name (R5). Fuseki is reachable only from platform
  containers (U9).
- **Every model call through `inference`.** Not touched (no call).
- **Module boundaries.** `dalila_ontology` reads `dalila_data`, `dalila_tools` and `language` through their
  `contract.py` only; it is added to the independence contract (U1a).
- **Citations.** Not touched (no legal statement).
- **Languages.** Labels and synonyms in the nine variety codes of the language module, Arabic in Arabic script;
  no screen.
- **No AFI data in git.** The committed vocabulary and probes hold generic or invented words; zone names and
  amenity labels enter at build time (R5); tests use the synthetic set and sentinels.

## Interaction surface

- **Future consumers:** #29 uses `concepts`, `match_label`, `select`, `version`, the constants and models above;
  #30 reaches the ontology only through #29. The Lucene text index of the image (labels) is available to #29 via
  `text:query` in `select` on Fuseki only (not in the memory store).
- **`dalila_tools` contract:** two new read-only functions (U2); no existing function changes.
  `dalila_tools.contract.DISTANCE_KINDS` (`models.py:21`) is matched by the curated Infrastructure individuals.
- **`dalila_data` contract:** read only (`last_import` twice, `list_zones`, `zone_amenities`, `zone_services`);
  about 2 x visible-zone-count + 3 calls per rebuild, each opening a connection (`adapters/imported.py`);
  acceptable for a command run after an import.
- **Module boundaries:** new independence entry; `lint-imports` passes.
- **Schema:** a root migration creating the empty schema `dalila_ontology` (required by
  `app/tests/test_schema_isolation.py:157-169`); no table.
- **Health:** new `/health/dalila_ontology` (public, as every module); `ok` while the store answers, so the overall
  `/health` and `test_api.py:29` keep `ok`; `degraded` only when Fuseki does not answer; `/ready` unaffected.
  `test_access.py:238` count updated (U8).
- **Compose:** new network `semantic`; platform services now on two networks; `web` loses no path it uses (it
  talks to `api` on `default`). `docker/dalila/import.compose.yml` services stay on `default` (the ontology step
  runs in `api`).
- **Image:** about 200 MB more for the JRE; `build-images.sh` checks (non-root, `/srv/data`, secrets) unaffected.
- **CI:** no workflow change; the `platform` job runs the new tests without Java; the `images` job runs the new
  smoke step.
- **Open pull requests:** #140 (`dalila_sources`) also edits `platform/pyproject.toml`, `platform/conftest.py`,
  `platform/app/access.py`, `.env.example` and `README.md`, and adds a module (so the literal counts in
  `test_access.py` will need a merge fix): line conflicts, no semantic overlap. #142 does not touch these files.
- **Screens, roles, events, jobs:** none. No Celery task in this issue.

## Risks and open questions

- Non-blocking: **the nine classes.** The architecture document D1-04 refers to is not in the repository. This
  plan assumes Zone, Lot, Governorate, Infrastructure, Utility, Service, ActivitySector, Incentive, Procedure. If
  the document lists others, renaming is a change to `tbox.ttl`, `labels.yaml` and `CLASSES`, cheap before #29
  starts and costly after.
- Non-blocking: **dialect, German and Turkish labels** are written by the team, not by native speakers of every
  variety; the YAML says so and they wait for review. The four Done-when words are fixed by the plan item.
- Non-blocking: **governorate links.** `Zone.governorate_id` has no meaning in the dump, so no Governorate
  individual and no `dal:inGovernorate` link is generated; a follow-up issue needs AFI's id-to-name list.
- Non-blocking: **`owlready2` in the slim image.** If its optional C extension cannot build without a compiler,
  it falls back to pure Python; `/dockerize-local` will show whether the install succeeds.
- Non-blocking: **write access to Fuseki** is unauthenticated on an internal network shared by the platform
  containers. Anyone able to run code in those containers already holds the database credentials; `web` cannot
  reach Fuseki.
- Accepted limit of ruling 28-B1: a HermiT regression shows only in the `images` job, not in the `platform` job.
- Open blocker issues: none (#17 and #25 are closed).

## Verification

1. From `platform/`, on a machine without Java: `lint-imports`, `pytest -rs`, `pytest ops_tests -rs`;
   `bash -n docker/dalila/rebuild.sh scripts/docker/smoke.sh`.
2. `/dockerize-local`: build the images, `docker compose up -d --wait`, then inside the image
   `docker compose exec api python -m modules.dalila_ontology reasoner-selftest` (exit 0),
   `... rebuild --json` (consistent, loaded) and `... verify` (exit 0); the smoke step "ontology" does the same in
   CI. On a machine with AFI's dump, `sh docker/dalila/rebuild.sh` ends by loading the ontology, and
   `pytest -m dalila_dump modules/dalila_ontology -rs` passes.
3. Regression signals: `/health/dalila_ontology` with `loaded: false` after a rebuild; the smoke step "ontology"
   red; `rebuild.sh` printing the ontology warning.

## Out of scope

- Concept shortlisting with embeddings, the decision model, query templates and knowledge-base search (#29).
- Governorate, activity-sector, incentive and procedure individuals (no source in the repository: AFI's
  governorate list, #27 activity rules, #132 incentive catalogue).
- Lot individuals, prices, areas, distances (owned by `dalila_data` and `dalila_tools`).
- The learning loop that adds synonyms overnight (D1-12) and ontology editing in the console (D2-03).
- A Celery task or schedule for rebuilds; authentication on Fuseki writes; any CI workflow change.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, on the plan as committed in `57d9065`.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Shared blocker, ruled by the decision-maker (28-B1):** the plan edited `.github/workflows/tests.yml` (rejected by
  `ops_tests/test_commands.py:247`) and made pytest need host Java, which fails or skips on a runner without it.
  Fixed: no workflow edit; every pytest path uses fake child processes or a fake reasoner; the real HermiT runs
  only in the platform image (JRE in U9) through the smoke step (U10a), with a `reasoner-selftest` that must tell
  a consistent probe from an inconsistent one. Removed every host-Java requirement from units, strategy,
  verification and README.
- **Raised and fixed (audit):**
  - Missing root migration required by `test_schema_isolation.py:157-169`: U1a adds
    `migrations/dalila_ontology_0001_schema.py`, as `dalila_tools` does.
  - U8 would leave `test_api.py:29` and `test_access.py:238` failing: `health` is now `ok` whenever the store answers
    (loaded or not, shown in details), `degraded` only when unreachable; U8 updates the literal count.
  - Contract wrappers discarded arguments: they now forward every argument; `test_contract_forwards_arguments`.
  - Unstable version with blank nodes: R7 hashes `rdflib.compare.to_canonical_graph`; `test_reparsed_tbox_same_version`.
  - Synonym coverage weaker than the scope: every class needs a prefLabel and at least one altLabel in each of
    the nine varieties; individuals a prefLabel in each and altLabels in fr, ar, en, aeb-Latn; tests for both.
  - U10 ran before the CLI existed: U10a now depends on U7b (wave 7). Done-when commands now run only each unit's
    own test files.
  - Units over five files: U1, U3, U4, U7 and U10 split into U1a/U1b, U3a/U3b, U4a/U4b, U7a/U7b, U10a/U10b; waves
    re-derived.
  - `sh -n` on a bash script: now `bash -n`.
- **Raised and fixed (red team):**
  - `FROM` bypassed the guard and rdflib could fetch remote graphs: R3 refuses any dataset clause, and the memory
    store sets `SPARQL_LOAD_GRAPHS = False`; tests for both.
  - Import reads could mix two imports: R9 reads `last_import()` before and after, retries once, then refuses
    (the import lock is not reachable through `dalila_data`'s contract).
  - `concepts()` could truncate silently at the row cap: R10 pages concept IRIs until a short page; test with
    1,201 individuals.
  - NFKC kept precomposed accents: normalization now applies NFKD after `casefold` and removes combining marks;
    test with precomposed `"Électricité"`.
  - Existing health test and late U10: same fixes as the audit's.
- **Raised and rejected:** none.
- **Could not be checked:** whether `owlready2` installs in the slim image and whether Jena and rdflib agree on
  the Done-when query; both are exercised by `/dockerize-local` and the smoke step.

### Decision-maker rulings after audit round 2 (final; these win over older text)

- **R2-1 (both, major): `concepts()` enumeration.** Do not page with `VALUES` lists of IRIs (500 IRIs exceed the 20,000-character guard). Page over *rows* instead: one internal query returning `(iri, class, label, lang, kind)` with `ORDER BY ?iri ?kind ?lang ?label`, `LIMIT page OFFSET k`, until a short page, through the store's internal read path (same timeout and response-size limits, not the public `select` row cap). Bracket the whole enumeration with `version()` before and after: if it changed, retry once, then raise `OntologyChanged`; never return a mix. Tests: 1,201 individuals return every concept with every label (counts and full label sets compared with the source graph); a version change between pages triggers one retry and then `OntologyChanged`.
- **R2-2 (both, major): health never outlasts readiness.** `health()` makes at most one bounded round trip with its own timeout `health_timeout_s` (default 2 s, settings field), covering ping and version together, so `/ready`'s 5-second budget is never exceeded; on timeout it returns `degraded` (noncritical). Test: a fake Fuseki that answers ping and stalls the version query gives `degraded` in under the health timeout.
- **R2-3 (red team, major): the real reasoner must see the generated graph.** Move the synthetic A-box input used by `test_abox_synthetic.py` into package data (`O/probes/synthetic_abox.json`, synthetic values only). `reasoner-selftest` (U7b) also assembles the full graph from that input through the real `graph.py` assembly path and requires HermiT to find it consistent. The smoke step therefore runs real HermiT on a generated T-box plus A-box, so a domain or disjointness regression fails the images job. U6 owns the JSON file and switches its test to read it; U7b wires it into the self-test.
- **R2-4 (audit, minor):** `bash -n docker/dalila/rebuild.sh scripts/docker/smoke.sh` runs from the repository root, not from `platform/`.
