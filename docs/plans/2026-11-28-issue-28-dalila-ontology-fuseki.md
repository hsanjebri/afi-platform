# Dalila: ontology in Fuseki with multilingual synonyms

- **Issue:** #28 (kata `3jrm`)
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_ontology`; `platform/modules/dalila_tools` (two read-only
  contract functions); `platform/app` (health list, access policy); `platform/conftest.py`; `platform/Dockerfile`;
  `docker-compose.yml`; `docker/dalila/rebuild.sh`; `scripts/docker/smoke.sh`; `platform/ops_tests`; CI workflow;
  `docs/docker.md`; `.env.example`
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
  the adapter opens `kernel.db.get_engine()` per call. There is no governorate, sector, incentive or procedure
  table, and no meaning for `governorate_id` (issue-26 plan, "What does not exist").
- `platform/modules/dalila_data/synthetic.py`: an invented set (8 zones with both name columns filled, 12 lots, 4
  services with categories `school`, `hospital`, `port`, 3 amenities with both label columns, every free-text value
  carrying `SYNTH-SENTINEL`).
- `platform/modules/dalila_tools/models.py:20-21`: `DISTANCE_KINDS = ("port", "airport", "station")`, exported by
  its contract. `config/tools.yaml` maps eleven amenity ids to kind slugs (`amenities.kinds`, status
  `to_confirm`) and lists eleven service category codes (`services.categories`); `config.py:185`
  `load_config(path)` returns `(ToolsConfig, ConfigRef)`. Neither mapping is reachable through the contract.
- `platform/modules/language/contract.py:21` `LanguageCode`, `:23`
  `VarietyCode = Literal["fr","ar","en","de","tr","aeb","aeb-Latn","arq","ayl"]` (Arabizi is `aeb-Latn`);
  `normalize_arabic(text)` `:112` is pure code (NFKC, tashkeel and tatweel stripped, alef/ya/ta marbuta folded).
  `lexicon.py` holds detector cue words, no land vocabulary.
- `platform/modules/retrieval/contract.py`: `index`, `search`, `delete_documents` are real; embeddings go through
  `inference.embed` with task `retrieval.embed` (`:14`). Used by #29, not here.
- `platform/app/api.py:28-37` `MODULES` (ends with `"dalila_data"`; `dalila_tools` is not listed),
  `/health` is "degraded" when any module is down or degraded (`:78-82`), `/ready` fails only on `down`
  (`app/readiness.py:20`). `app/access.py:27-38` keeps `_HEALTH_MODULES` in step, checked by
  `app/tests/test_access.py:58` and the literal tuple at `:177`.
- `platform/pyproject.toml:77-85`: the independence contract lists every module, `dalila_tools` last;
  `[tool.setuptools.package-data]` lists only `modules.inference` and `modules.voice`. `httpx` is a dev extra only;
  no RDF or OWL library is a dependency. Product code has no `httpx`/`requests` client; `app/healthcheck.py:10`
  uses `urllib.request` with a no-redirect opener.
- Tests: `.github/workflows/tests.yml:15` sets `AFI_TESTS_FORBID_SKIPS=1`, `:23` starts only `postgres redis`,
  `:43` runs `pytest -rs`. `kernel/pytest_skip_gate.py:14` allows skips only under `afi_data` and `dalila_dump`.
  `platform/conftest.py:21-35` forces stores to memory (`AUDIT_STORE`, `LEGAL_STORE`, ...). The CI images job
  runs `scripts/docker/smoke.sh --no-build`, the only place Fuseki runs in CI; smoke steps at `smoke.sh:118-309`
  ("start" `:148` already requires `fuseki` healthy, "load twice" `:206`, "products" `:242`, "logs" `:296`).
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
- No test or CI step that needs Java or Fuseki in the `platform` job.

## Approach

A new module `dalila_ontology` builds one RDF graph, checks it with HermiT, and replaces one named graph in
Fuseki with it in a single Graph Store `PUT`. It holds no PostgreSQL table.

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

**Language tags** are exactly the `VarietyCode` values of the language contract (`aeb-Latn` for Arabizi). Each of
the nine classes carries one `skos:prefLabel` in `fr`, `ar` and `en`, and at least one label in each of the nine
variety codes. Curated individuals carry a `prefLabel` in `fr`, `ar` and `en` and at least one `aeb-Latn` label.
`Lot` carries `"terrain"@fr`, `"plot"@en`, `"أرض"@ar` and `"9at3a"@aeb-Latn` among its labels.

**Mapping dump values to curated kinds is done through `dalila_tools`' contract, never by copying its config.**
U2 adds `amenity_kinds() -> dict[int, str]` and `service_categories() -> tuple[str, ...]` to that contract (both
read the already loaded `tools.yaml`). Curated individuals carry `dal:toolKind` (transport and utility kinds) or
`dal:serviceCategory`; at build time an amenity row maps to the curated individual whose `toolKind` equals
`amenity_kinds()[amenity_id]`; a service row maps by `serviceCategory == category`. Unmapped ids and categories
are counted in the report and contribute nothing.

**Normalization** (`normalize.py`, pure): NFKC, `language.contract.normalize_arabic`, `casefold`, Latin combining
marks removed, every character that is not a letter or a digit turned into a space, spaces collapsed and trimmed.
Digits are kept (Arabizi "9" and "3" are letters). A label that normalizes to the empty string is rejected
(curated) or skipped and counted (generated).

**Fuseki.** The compose service gets `ENABLE_DATA_WRITE: "true"` and `QUERY_TIMEOUT: "10000"` (SPARQL Update stays
off) and moves to a new network `semantic` (`internal: true`) that only the platform services (`x-platform`
anchor: migrate, api, worker, voice, load) also join; `web`, `postgres` and `redis` stay on `default` only. The
graph lives in the named graph `https://afi-platform.invalid/dalila/graph/ontology` of dataset `ds`; reads go to
`/ds/sparql`, the write is one `PUT /ds/data?graph=<iri>` with `application/n-triples`.

**HermiT** runs through `owlready2` (it ships the HermiT jar and calls `java`), in a child process with a time
limit. The platform image gets `default-jre-headless`; the CI `platform` job gets `actions/setup-java@v4`.

**Rejected alternatives.** A pure-Python consistency check is not HermiT, which the issue names. Authenticating
writes with the admin password does not work: the password is random by default and never printed, and Fuseki's
`shiro.ini` cannot be changed without a bind mount that `check_host_mounts` forbids; the internal network gives
the same boundary (only containers that already hold the database credentials can write). Lot individuals are
not added: the 6,000-odd lots, their states and areas belong to `dalila_data` and `dalila_tools`, and a copy would
go stale and compete with the tools for facts.

### Rules this plan guarantees (each with its test)

- **R1 Consistent or nothing.** Nothing is written to the store unless HermiT has reported the complete graph
  (T-box, labels, generated part) consistent in this run; an inconsistent graph, a missing `java`, a crash or a
  timeout raise and leave the previously loaded graph untouched.
  `test_service.py::test_inconsistent_graph_is_never_written`, `::test_reasoner_unavailable_writes_nothing`.
- **R2 Whole-graph replace.** A rebuild writes with exactly one request that replaces the named graph; no
  delete, no partial insert, no second request. A failed write leaves the error raised and the report marked not
  loaded. `test_fuseki_store.py::test_replace_is_one_put_of_the_whole_graph`, `::test_failed_put_raises`.
- **R3 Read-only queries.** `select` accepts only SELECT and ASK queries; it refuses SPARQL Update, `SERVICE`
  (federation, an SSRF path from Fuseki), CONSTRUCT and DESCRIBE, any query over 20,000 characters, and bindings
  whose name is not a SPARQL variable name. `test_sparql_guard.py` (one case per refusal).
- **R4 Bounded calls.** Every Fuseki call has a timeout from settings (query 10 s, load 60 s, health 1 s), never
  follows a redirect, and reads at most 8 MiB of response; `select` returns at most `MAX_ROWS = 1000` rows and
  says when it truncated. The HermiT child is killed with its process group after `reasoner_timeout_s` (120 s).
  `test_fuseki_store.py::test_redirect_not_followed`, `::test_oversized_response_refused`,
  `::test_hanging_server_times_out`; `test_reasoner.py::test_timeout_kills_child`.
- **R5 No AFI words in git, no hidden zone in the graph.** Generated labels come only from `name_fr`, `name_ar` of
  visible zones and `label_fr`, `label_ar` of amenity rows of visible zones. Service `name`, document file names,
  prices, areas, distances, lots and holders never enter the graph.
  `test_abox.py::test_only_allowed_fields_reach_the_graph` (sentinel strings in every other field must not
  appear in the serialized graph), `::test_hidden_zone_absent`.
- **R6 Labels are well formed.** Curated vocabulary: at most one `prefLabel` per resource and language, no label
  both `prefLabel` and `altLabel` of one resource (SKOS S13/S14), every normalized `(language, label)` pair
  belongs to one curated resource, every coverage rule above holds; a violation fails the build of the
  vocabulary. A generated label whose normalized form equals a curated label of another resource (any curated
  label, for a zone name), or a label the target already has, is skipped and counted in `labels_skipped`. `test_vocabulary.py`, `test_graph.py::test_generated_label_conflicts_skipped`.
- **R7 Deterministic version.** The version is the SHA-256 of the sorted N-Triples of the graph without its
  version triples; two builds from the same data give the same version.
  `test_graph.py::test_same_input_same_version`, `::test_one_label_changes_version`.
- **R8 No model call, no text in logs.** The module imports neither `inference` nor any function of `language`
  other than `normalize_arabic`; logs and error messages carry exception types and counts, never a label or a
  query text. `test_service.py::test_logs_never_carry_label_or_query_text`; the import rule by
  `test_contract.py::test_no_inference_import` (AST scan of the module's files).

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

class OntologyError(Exception)                # base
class OntologyInconsistent(OntologyError)     # HermiT says inconsistent
class ReasonerUnavailable(OntologyError)      # no java, crash, timeout
class StoreUnavailable(OntologyError)         # Fuseki unreachable, non-2xx, oversized, timeout
class QueryRefused(OntologyError)             # R3

def rebuild() -> LoadReport                   # build, HermiT, one PUT (R1, R2)
def check() -> ConsistencyReport              # build and HermiT, no write
def version() -> OntologyVersion | None       # None when nothing is loaded
def concepts() -> list[Concept]               # the nine classes and every individual, from the store
def match_label(text: str) -> list[ConceptMatch]   # normalized exact match on hiddenLabel, sorted by IRI
def select(query: str, bindings: dict[str, str | int] | None = None) -> SelectResult | AskResult
def health() -> ModuleHealth
```

Bindings are appended as a trailing SPARQL `VALUES` clause (rendered with rdflib's `n3()`; a `str` that starts
with `NAMESPACE` or `INDIVIDUALS` binds as an IRI, any other `str` as a plain literal, an `int` as
`xsd:integer`), then the whole query is parsed again before it is sent. `health()` returns `ok` when the store
answers and a version is loaded, `degraded` (never `down`, so `/ready` does not fail on the semantic store) when
it is unreachable or empty, with `details = {"store", "loaded", "version"}`; it answers within 2 s.
`version().source_import_run` is the `run_id` of `dalila_data.last_import()` at build time, or None when nothing
was imported.

## Work units

Every path below is relative to the repository root. `O` = `platform/modules/dalila_ontology`.

### U1: contract, settings and module registration

- **Module:** `dalila_ontology`
- **Depends on:** none
- **Files:** `O/__init__.py`, `O/contract.py`, `O/settings.py`, `O/tests/__init__.py`, `O/tests/test_contract.py`,
  `platform/pyproject.toml`.
- **Change:**
  - `contract.py` exactly as in "Contract for #29": constants, models (frozen, `extra="forbid"`), errors, and
    the seven functions, each a lazy `from modules.dalila_ontology import service` then a call to the
    same-named service function with no argument (U7 writes `service.py`). Docstring in English; `SCHEMA = None`.
    `VARIETIES = typing.get_args(VarietyCode)` from `modules.language.contract`.
  - `settings.py`: `DalilaOntologySettings(BaseSettings)`, `env_prefix="DALILA_ONTOLOGY_"`,
    `env_file=REPO_ROOT/".env"`, `extra="ignore"`, fields `store: Literal["fuseki","memory"] = "fuseki"`,
    `fuseki_url: str = "http://fuseki:3030/ds"` (validator: scheme http or https, a host, no userinfo, query or
    fragment, trailing slash removed), `query_timeout_s: float = 10`, `load_timeout_s: float = 60`,
    `health_timeout_s: float = 1`, `reasoner_timeout_s: float = 120`, `reasoner_memory_mb: int = 1024`, all
    timeouts `> 0`; `@lru_cache get_ontology_settings()`. Follow `modules/dalila_data/settings.py`.
  - `pyproject.toml`: dependencies `"rdflib>=7.1,<8"` and `"owlready2>=0.47,<1"` (HermiT through Java; comment
    says so); append `"modules.dalila_ontology"` to the independence contract list; package-data
    `"modules.dalila_ontology" = ["vocabulary/*.ttl", "vocabulary/*.yaml", "queries/*.rq"]`.
- **Tests:** `test_contract.py::test_nine_classes_in_namespace`, `::test_varieties_match_language_contract`,
  `::test_models_reject_extra_fields`, `::test_settings_reject_url_with_credentials_query_or_fragment`
  (parametrised, plus a valid URL), `::test_settings_reject_non_positive_timeouts`, `::test_no_inference_import`
  (AST scan of every `.py` under `O/` except tests: no `modules.inference`, and from `modules.language.contract`
  only `normalize_arabic` and `VarietyCode`).
- **Done when:** `cd platform && pytest modules/dalila_ontology -rs && lint-imports` is green.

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

### U3: curated vocabulary and normalization

- **Module:** `dalila_ontology`
- **Depends on:** U1 (constants), U2 (`amenity_kinds`, `service_categories`)
- **Files:** `O/vocabulary/tbox.ttl`, `O/vocabulary/labels.yaml`, `O/vocabulary.py`, `O/normalize.py`,
  `O/tests/test_vocabulary.py`, `O/tests/test_normalize.py`.
- **Change:**
  - `tbox.ttl`: ontology header `<https://afi-platform.invalid/dalila/ontology>` `a owl:Ontology`; the nine classes
    (`owl:Class`); `owl:AllDisjointClasses` over them; the properties of the Approach with `rdfs:domain`,
    `rdfs:range`, `owl:FunctionalProperty` where stated (`toolKind` and `amenityId` take the union
    `Infrastructure or Utility` as domain); `skos:prefLabel`, `skos:altLabel`, `skos:hiddenLabel` declared
    `owl:AnnotationProperty`; `owl:versionInfo` used as annotation. No individual.
  - `labels.yaml`: `classes:` and `properties:` keyed by local name, `individuals:` keyed by slug with `class`, and
    `tool_kind` or `service_category`; each entry `pref: {fr, ar, en}` and `alt: {<variety>: [..]}`. Write generic
    words only, never a zone name or a label copied from data. Required content: every class has a label in each
    of the nine varieties; `Lot` has `pref.fr: "lot"` or `"terrain"` and `"terrain"` among its French labels,
    `"plot"` in English, `"أرض"` in Arabic, `"9at3a"` in `aeb-Latn`; the curated individuals of the Approach,
    one per `tool_kind` in `dalila_tools.contract.amenity_kinds().values()` and one per code in
    `service_categories()`, each `prefLabel` in fr, ar, en and at least one `aeb-Latn` label. A YAML header comment
    says the dialect labels await review by a native speaker.
  - `normalize.py`: `normalize_label(text: str) -> str` as described in the Approach.
  - `vocabulary.py`: `load_vocabulary() -> Vocabulary` (Pydantic, `extra="forbid"`) reading both files with
    `Path(__file__).with_name("vocabulary")`; validates R6 and coverage and raises `VocabularyError` naming the
    entry key (never the label text); `tbox_graph() -> rdflib.Graph`.
- **Tests:** `test_vocabulary.py::test_shipped_vocabulary_loads`, `::test_every_class_covers_every_variety`,
  `::test_plot_words_are_labels_of_lot` (the four words, with tags `aeb-Latn`, `fr`, `en`, `ar`),
  `::test_one_curated_individual_per_tool_kind` (against U2), `::test_one_service_individual_per_category`,
  `::test_distance_kinds_are_infrastructure` (every `DISTANCE_KINDS` value is an Infrastructure individual),
  `::test_two_pref_labels_same_language_rejected`, `::test_pref_and_alt_same_label_rejected`,
  `::test_same_normalized_label_on_two_resources_rejected`, `::test_unknown_variety_rejected`,
  `::test_label_empty_after_normalization_rejected`, `::test_tbox_parses_and_declares_nine_disjoint_classes`.
  `test_normalize.py`: Arabic alef forms fold (`"أرض"` and `"ارض"` equal), tashkeel stripped, French accents and
  case fold (`"Électricité"` = `"electricite"`), Arabizi digits kept (`"9at3a"` unchanged, `"9AT3A"` folds to
  it), punctuation and apostrophes become one space, empty and whitespace-only input gives `""`.
- **Done when:** `cd platform && pytest modules/dalila_ontology -rs` is green.

### U4: SPARQL guard and the two stores

- **Module:** `dalila_ontology`
- **Depends on:** U1 (models, errors, settings)
- **Files:** `O/sparql.py`, `O/adapters/__init__.py`, `O/adapters/memory.py`, `O/adapters/fuseki.py`,
  `O/tests/fake_fuseki.py`, `O/tests/test_sparql_guard.py`, `O/tests/test_memory_store.py`,
  `O/tests/test_fuseki_store.py`.
- **Change:**
  - `sparql.py`: `prepare(query, bindings) -> PreparedQuery(text, form: "select"|"ask")` implementing R3: length
    cap, `rdflib.plugins.sparql.prepareQuery` (an Update does not parse as a query and is refused), form check on
    the parsed algebra, refusal of any `ServiceGraphPattern` anywhere in the algebra, binding names
    `^[A-Za-z_][A-Za-z0-9_]*$`, values rendered as in the contract section, re-parse after appending `VALUES`.
    `QueryRefused` messages name the reason code, never the query.
  - `adapters/__init__.py`: `TripleStore` Protocol: `replace_graph(graph_iri: str, ntriples: bytes) -> None`,
    `query(prepared) -> SelectResult | AskResult`, `ping() -> bool`.
  - `adapters/memory.py`: `MemoryStore` on an `rdflib.Dataset(default_union=True)`, `replace_graph` under a
    `threading.Lock` (parse into a new graph first, swap after), results truncated at `MAX_ROWS` with
    `truncated=True`.
  - `adapters/fuseki.py`: `FusekiStore(base_url, query_timeout_s, load_timeout_s, health_timeout_s)` on
    `urllib.request` with an opener whose redirect handler refuses redirects (as `app/healthcheck.py:10`).
    `query`: `POST {base}/sparql`, form `query=`, `Accept: application/sparql-results+json`, parse JSON into
    `Term` rows, truncate at `MAX_ROWS`. `replace_graph`: one `PUT {base}/data?graph=<urlencoded iri>`,
    `Content-Type: application/n-triples; charset=utf-8`; 200, 201 and 204 succeed. `ping`: `ASK {}` with the
    health timeout. Response bodies read with a hard cap of 8 MiB. Any `URLError`, socket timeout, non-2xx or
    cap breach raises `StoreUnavailable(reason_code)`; the response body is never put in the message.
  - `tests/fake_fuseki.py`: a `ThreadingHTTPServer` on `127.0.0.1:0` in a thread, recording method, path, query
    string, headers and body, with scripted replies (status, body, delay, redirect). Do not import the inference
    module's fake server (module boundary).
- **Tests:** `test_sparql_guard.py`: refuses `INSERT DATA`, `DELETE WHERE`, `LOAD`, `CLEAR`, a `SERVICE` clause at
  top level and nested in `OPTIONAL`, `CONSTRUCT`, `DESCRIBE`, 20,001 characters (and accepts 20,000), a binding
  named `x y`, a literal binding carrying `"} ; DROP` (it must stay one literal); accepts SELECT and ASK with
  and without `VALUES`. `test_memory_store.py`: replace then select; a second replace removes old triples;
  1,001 matching rows give 1,000 and `truncated`, 1,000 give `truncated=False`; a concurrent reader sees the old
  or the new graph, never a mix. `test_fuseki_store.py` (against the fake): `test_replace_is_one_put_of_the_whole_graph`,
  `test_failed_put_raises`, `test_select_parses_iri_literal_lang_and_datatype`, `test_ask_result`,
  `test_redirect_not_followed`, `test_oversized_response_refused`, `test_hanging_server_times_out` (timeout
  0.2 s, fake delays 2 s), `test_unreachable_raises_store_unavailable`, `test_error_message_has_no_body_text`.
- **Done when:** `cd platform && pytest modules/dalila_ontology -rs` is green.

### U5: HermiT consistency check

- **Module:** `dalila_ontology`
- **Depends on:** U1 (`ConsistencyReport`, `ReasonerUnavailable`, settings)
- **Files:** `O/reasoner.py`, `O/reasoner_child.py`, `O/tests/test_reasoner.py`.
- **Change:**
  - `reasoner.py`: `check_consistency(graph: rdflib.Graph, *, timeout_s, memory_mb) -> ConsistencyReport`.
    Raises `ReasonerUnavailable("java_missing")` when `shutil.which("java")` is None, before starting anything.
    Writes the graph as N-Triples to a `tempfile.TemporaryDirectory`, runs
    `[sys.executable, "-m", "modules.dalila_ontology.reasoner_child", <file>, str(memory_mb)]` with
    `start_new_session=True`, captured output, and the timeout; on timeout `os.killpg` the group and raise
    `ReasonerUnavailable("timeout")`; a non-zero exit raises `ReasonerUnavailable("crashed")`. Child output is
    never logged.
  - `reasoner_child.py`: `owlready2.World()`, load the file (`format="ntriples"`), set
    `owlready2.reasoning.JAVA_MEMORY = memory_mb`, `sync_reasoner_hermit(world, infer_property_values=False,
    debug=0)`; print `{"consistent": true}` on success, `{"consistent": false}` on
    `OwlReadyInconsistentOntologyError`, exit 3 on any other error.
- **Tests (need `java` on PATH; they fail, never skip, without it), on small inline graphs only (the committed
  vocabulary is checked in U7):** `test_consistent_graph_is_consistent` (two disjoint classes, labels as
  annotations, one individual),
  `test_individual_in_two_disjoint_classes_is_inconsistent`, `test_two_codes_on_functional_property_is_inconsistent`,
  `test_wrong_datatype_is_inconsistent` (a string on an `xsd:integer`-range property),
  `test_missing_java_raises_before_starting` (PATH emptied with `monkeypatch`), `test_timeout_kills_child`
  (`timeout_s=0.01`; afterwards no child process of the group is left).
- **Done when:** `cd platform && pytest modules/dalila_ontology/tests/test_reasoner.py -rs` is green with Java.

### U6: graph assembly from the imported data

- **Module:** `dalila_ontology`
- **Depends on:** U1, U2, U3
- **Files:** `O/abox.py`, `O/graph.py`, `O/tests/test_abox.py`, `O/tests/test_graph.py`,
  `O/tests/test_abox_synthetic.py`.
- **Change:**
  - `abox.py`: `ZoneFacts` (code, name_fr, name_ar, amenity rows `(amenity_id, label_fr, label_ar)`, service
    categories) and `read_facts(reader=dalila_reader) -> ImportFacts(zones, source_import_run)`, where the default
    reader calls `dalila_data.contract.list_zones(visible_only=True)`, then `zone_amenities` and `zone_services` for
    each zone, and `last_import()`. The reader keeps only the fields named in R5.
  - `graph.py`: `build_graph(vocabulary, facts, amenity_kinds, service_categories) -> BuiltGraph(graph, version,
    counts)`: T-box, curated labels with `owl:NamedIndividual` and their class, zone individuals
    (`INDIVIDUALS + "zone/<code>"`), mapped links and generated labels under R6 (skip and count conflicts and
    empties; strip whitespace; drop duplicates after normalization), one `skos:hiddenLabel` per distinct
    normalized label with the source label's tag, then the version triples on the ontology header
    (`owl:versionInfo "<sha256>"`, `dal:sourceImportRun "<run_id>"` when known). Pure: no I/O.
- **Tests:** `test_abox.py` (pure, hand-made `ZoneFacts` and fake reader): `test_zone_gets_code_and_fr_ar_labels`,
  `test_unnamed_zone_counted_and_kept`, `test_hidden_zone_absent` (fake reader gets `visible_only=True` and the
  default reader passes it), `test_only_allowed_fields_reach_the_graph` (sentinels in service `name`, prices,
  areas, distances, document names never appear in the N-Triples), `test_amenity_label_becomes_alt_label_of_kind`,
  `test_unmapped_amenity_and_category_counted`. `test_graph.py`: `test_same_input_same_version`,
  `test_one_label_changes_version`, `test_generated_label_conflicts_skipped` (three cases, each skipped and
  counted in `labels_skipped`: a zone name that normalizes like a curated label of any curated resource; an
  amenity label that normalizes like a curated label of a different curated resource; an amenity label that
  normalizes like a label the target kind already has, which is dropped as a duplicate),
  `test_empty_import_builds_tbox_and_curated_only`,
  `test_hidden_labels_are_normalized_forms`. `test_abox_synthetic.py` (`integration`, skip only when no database
  as `dalila_data/tests/test_imported_source.py:18` does): temporary database from `kernel.testing`, migrate,
  `load_synthetic`, point `DATABASE_URL` at it with `monkeypatch.setenv` and clear `kernel.config.get_settings`
  and `kernel.db.get_engine` caches (restore after), then `read_facts()`: 8 or fewer zones (only visible ones),
  both name tags present, synthetic `school` and `hospital` categories mapped when `service_categories()`
  contains them, else counted.
- **Done when:** `cd platform && pytest modules/dalila_ontology -rs` is green.

### U7: service, CLI, Done-when and README

- **Module:** `dalila_ontology`
- **Depends on:** U3, U4, U5, U6
- **Files:** `O/service.py`, `O/__main__.py`, `O/queries/same_concept.rq`, `O/README.md`, `O/tests/test_service.py`,
  `O/tests/test_cli.py`, `O/tests/test_done_when.py`, `O/tests/test_real_ontology.py`.
- **Change:**
  - `service.py`: `store()` returns a process-wide `MemoryStore` when `settings.store == "memory"`, else a
    `FusekiStore` from settings. Each public function takes keyword-only test seams (`store=None`,
    `reader=None`, `reasoner=None`) and the contract calls them without. `rebuild`: `read_facts` -> `build_graph`
    -> `check_consistency` (raise `OntologyInconsistent` when false) -> `store.replace_graph(GRAPH_IRI, ...)` ->
    `LoadReport(loaded=True)`. `check`: the same without the write. `version`, `concepts`, `match_label`: fixed
    SELECT queries through `sparql.prepare` and the store (`match_label` normalizes the input with
    `normalize_label` and returns `[]` for an empty result without querying). `select`: `prepare` then
    `store.query`. `health`: `ping` then `version()`, both under `health_timeout_s`, mapped as in the contract
    section, catching every `OntologyError`. Log lines: event name and counts only.
  - `queries/same_concept.rq`: the Done-when query:

    ```sparql
    PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
    SELECT ?concept (COUNT(DISTINCT ?word) AS ?words) WHERE {
      VALUES ?word { "9at3a" "terrain" "plot" "أرض" }
      ?concept skos:prefLabel|skos:altLabel ?label .
      FILTER(STR(?label) = ?word)
    } GROUP BY ?concept
    ```

  - `__main__.py` (argparse, `prog="python -m modules.dalila_ontology"`, `main(argv=None) -> int`):
    `rebuild [--json]`, `check [--json]`, `verify` (runs `same_concept.rq`; exit 0 only when there is exactly one
    row, its concept is `dal:Lot` and `?words` is 4). Exit codes 0 ok, 1 failure (inconsistent, reasoner, store,
    verify false), 2 usage. Errors print the exception class and reason code only.
  - `README.md` (French, as `dalila_data/README.md`): what the graph holds, the nine classes, the one command,
    exit codes, guarantees R1 to R8, how to run the Java-dependent tests, and that the dialect labels await review.
- **Tests:** `test_done_when.py::test_one_query_links_the_four_words_to_lot` (real HermiT, `MemoryStore`, fake
  reader with two synthetic-shaped zones; runs `same_concept.rq` through `select`; asserts one row, `dal:Lot`, 4
  words, and the tags `aeb-Latn`, `fr`, `en`, `ar` on those labels),
  `::test_shipped_vocabulary_is_consistent` (HermiT on the committed T-box and curated labels with an empty
  import). `test_service.py`:
  `test_inconsistent_graph_is_never_written` (fake reasoner returns inconsistent; the store still holds the
  previous graph), `test_reasoner_unavailable_writes_nothing`, `test_store_failure_reports_not_loaded`,
  `test_rebuild_twice_same_version`, `test_match_label_variants` (`"9at3a"`, `"9AT3A"`, `"ارض"`, `"أرض"`,
  `"Terrain"` all give `dal:Lot`; `""` gives `[]`), `test_concepts_lists_nine_classes_and_individuals`,
  `test_select_refuses_update`, `test_health_ok_degraded_unreachable_and_empty`,
  `test_logs_never_carry_label_or_query_text` (caplog with sentinel words). `test_cli.py`: exit codes for
  `rebuild`, `check`, `verify` true and false, usage error. `test_real_ontology.py` (`dalila_dump`, skips allowed):
  on a database built by the import command, `check()` is consistent, `zones` equals the number of visible zones,
  and `amenity_ids_unmapped + mapped ids` equals the distinct amenity ids read; counts only, no value printed.
- **Done when:** `cd platform && pytest modules/dalila_ontology -rs && lint-imports` is green with Java.

### U8: app wiring and CI

- **Module:** `platform/app`, CI
- **Depends on:** U7 (`health()` must work)
- **Files:** `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`,
  `platform/conftest.py`, `.github/workflows/tests.yml`.
- **Change:** add `"dalila_ontology"` after `"dalila_data"` in `MODULES`, in `_HEALTH_MODULES`, and in the tuple
  of `test_access.py:177`; in `conftest.py`, next to the other store lines, `os.environ["DALILA_ONTOLOGY_STORE"]
  = "memory"` with the comment "the suite never writes to a shared Fuseki"; in `tests.yml`, before
  `pip install`, a step `uses: actions/setup-java@v4` with `distribution: temurin`, `java-version: "17"` and a
  comment that HermiT needs it.
- **Tests:** existing `app/tests/test_api.py` and `test_access.py` cover the new health route; run them.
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
    default-jre-headless && rm -rf /var/lib/apt/lists/*` with the comment "HermiT (dalila_ontology) runs on Java".
  - `test_compose.py`: `check_networks(compose)`: `fuseki` is on `semantic` only; `semantic` is `internal: true`;
    `web`, `postgres`, `redis` are not on `semantic`; every `x-platform` service is on `default` and `semantic`;
    fuseki's environment does not enable `ENABLE_UPDATE`. Add `test_networks_isolate_fuseki` and a mutation case
    for each rule in the style of `test_fuseki_and_postgres_and_ci_checkers_reject_violations`.
  - `.env.example`: a commented block `# Dalila ontologie (module dalila_ontology, préfixe DALILA_ONTOLOGY_)` with
    `# DALILA_ONTOLOGY_STORE=fuseki`, `# DALILA_ONTOLOGY_FUSEKI_URL=http://fuseki:3030/ds` and the timeouts.
- **Tests:** `test_compose.py::test_networks_isolate_fuseki` and its mutations; all of `platform/ops_tests` stays
  green.
- **Done when:** `cd platform && pytest ops_tests -rs` is green.

### U10: rebuild chain, smoke step and documentation

- **Module:** ops, docs
- **Depends on:** U9 (network and image facts it documents)
- **Files:** `docker/dalila/rebuild.sh`, `scripts/docker/smoke.sh`, `docs/docker.md`,
  `platform/modules/dalila_data/README.md`, and `platform/ops_tests/test_docker_scripts.py` /
  `platform/ops_tests/test_smoke.py` only where their existing assertions pin the edited lines.
- **Change:**
  - `rebuild.sh`: after `IMPORT_STATUS=$?`, when it is 0: `dc up -d --wait fuseki`, then
    `dc run --rm --no-deps -T api python -m modules.dalila_ontology rebuild`; on failure print one French warning
    ("import validé ; ontologie non chargée : relancer docker compose run --rm api python -m
    modules.dalila_ontology rebuild") and keep `IMPORT_STATUS` unchanged, which keeps the promise of
    `dalila_data/README.md:40`. The lock is still held during this step.
  - `smoke.sh`: a new `step "ontology"` after "load twice": `sc exec -T api python -m modules.dalila_ontology
    rebuild --json` twice (both `loaded: true`, same `version`), then `sc exec -T api python -m
    modules.dalila_ontology verify` exits 0. This is the CI run against the real Fuseki.
  - `docs/docker.md`: the services table row and `## Fuseki` (dataset `ds`, named graph, writes on, Update off,
    network `semantic`, who can reach it), the variables table (`DALILA_ONTOLOGY_*`), the smoke step list, the
    Java line in the image section, and remove "aucun module ne l'utilise" (`:244`, `:331`).
  - `dalila_data/README.md`: one line under "Une seule commande" that a successful import ends by loading the
    ontology, and that its failure is a warning, not an exit code.
- **Tests:** `cd platform && pytest ops_tests -rs`; `sh -n` on both scripts.
- **Done when:** both are green; `/dockerize-local` runs the smoke with the new step.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U9 | No dependency; `dalila_ontology` skeleton, `dalila_tools`, ops files; no shared file |
| 2 | U3, U4, U5, U10 | U3 needs U1 and U2; U4 and U5 need U1; U10 needs U9; disjoint files |
| 3 | U6 | Needs U1, U2, U3 |
| 4 | U7 | Needs U3, U4, U5, U6 |
| 5 | U8 | Needs U7's `health()` |

`platform/pyproject.toml` is touched only by U1; `platform/conftest.py` only by U8; `docker-compose.yml` only by
U9; no two units share a file.

## Test strategy

- **Spec, tests, code.** Each rule R1 to R8 names its failing test above; the Done-when has its own test
  (`test_done_when.py`) on the in-memory store with the real HermiT, and the same query runs against the real
  Fuseki in the CI images job (`smoke.sh` step "ontology", `verify`).
- **Fuseki.** `pytest` never needs Fuseki: the HTTP adapter is tested against an in-process fake server
  (`tests/fake_fuseki.py`), the queries against `rdflib` in memory. The real Fuseki path (write enabled, one
  `PUT`, SPARQL over the union graph, the Done-when query) runs in the CI `images` job through `smoke.sh`, so a
  difference between rdflib and Jena shows there.
- **Java.** HermiT tests need `java` and run in the CI `platform` job (setup-java, U8). They fail, never skip,
  without Java. **The local test environment must have a JRE (17 or later) on PATH and `rdflib` and `owlready2`
  installed** before U5 and U7 run; no unit installs anything.
- **Real data.** Only `test_real_ontology.py` needs AFI's import (`dalila_dump`, skips allowed), counts only. All
  other tests use hand-made facts or the `dalila_data` synthetic set.
- **Commands.** From `platform/`: `lint-imports`, `pytest -rs`; `pytest ops_tests -rs`; `/dockerize-local` for the
  image and smoke.

## Edge cases

- No Dalila import yet (empty tables): the graph holds the T-box and curated vocabulary, is consistent, loads,
  and the Done-when holds (`test_empty_import_builds_tbox_and_curated_only`, smoke on an empty database).
- Nothing loaded in Fuseki yet: `version()` is None, `concepts()` is `[]`, `health` is `degraded`.
- Fuseki down: `rebuild` raises `StoreUnavailable` after HermiT, nothing half-written; `health` is `degraded`
  within 2 s; `/ready` stays green.
- A zone with no name, or a name that normalizes to empty: the individual keeps its code, no label, counted.
- Two zones with the same name: both keep it; `match_label` returns both, sorted by IRI.
- A zone name equal (after normalization) to any curated label, or an amenity label equal to a curated label of
  another resource: skipped and counted, so the curated words stay unambiguous; an amenity label the target kind
  already has: dropped as a duplicate and counted. The zone keeps its code either way.
- An amenity id absent from `amenity_kinds()`, a service category absent from `service_categories()`: counted.
- The same rebuild twice: same version (R7); a concurrent reader sees the old or the new graph (R2, Fuseki
  transaction; memory store lock).
- Query exactly at 20,000 characters accepted, 20,001 refused; exactly 1,000 rows not truncated, 1,001 truncated.
- HermiT on the boundary of its time limit: a timeout is `ReasonerUnavailable`, never "consistent".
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
  `contract.py` only; it is added to the independence contract (U1).
- **Citations.** Not touched (no legal statement).
- **Languages.** Labels in the nine variety codes of the language module, Arabic in Arabic script; no screen.
- **No AFI data in git.** The committed vocabulary holds generic words; zone names and amenity labels enter at
  build time (R5); tests use the synthetic set and sentinels.

## Interaction surface

- **Future consumers:** #29 uses `concepts`, `match_label`, `select`, `version`, the constants and models above;
  #30 reaches the ontology only through #29. The Lucene text index of the image (labels) is available to #29 via
  `text:query` in `select` on Fuseki only (not in the memory store).
- **`dalila_tools` contract:** two new read-only functions (U2); no existing function changes.
  `dalila_tools.contract.DISTANCE_KINDS` (`models.py:21`) is matched by the curated Infrastructure individuals.
- **`dalila_data` contract:** read only (`list_zones`, `zone_amenities`, `zone_services`, `last_import`); about
  2 x visible-zone-count + 2 calls per rebuild, each opening an engine (`adapters/imported.py`); acceptable for a
  command run after an import.
- **Module boundaries:** new independence entry; `lint-imports` passes.
- **Schema:** none (no table, no migration); `kernel/tests/test_migrations_all.py` and
  `app/tests/test_schema_isolation.py` unaffected.
- **Health:** new `/health/dalila_ontology` (public, as every module); `/health` overall becomes `degraded` while
  the ontology is not loaded, by design; `/ready` unaffected (`degraded` accepted).
- **Compose:** new network `semantic`; platform services now on two networks; `web` loses no path it uses (it
  talks to `api` on `default`). `docker/dalila/import.compose.yml` services stay on `default` (the ontology step
  runs in `api`).
- **Image:** about 200 MB more for the JRE; `build-images.sh` checks (non-root, `/srv/data`, secrets) unaffected.
- **Open pull requests:** #140 (`dalila_sources`) also edits `platform/pyproject.toml`, `platform/conftest.py`,
  `platform/app/access.py`, `.env.example` and `README.md`: expect line conflicts, no semantic overlap. #142 does
  not touch these files.
- **Screens, roles, events, jobs:** none. No Celery task in this issue.

## Risks and open questions

- Non-blocking: **the nine classes.** The architecture document D1-04 refers to is not in the repository. This
  plan assumes Zone, Lot, Governorate, Infrastructure, Utility, Service, ActivitySector, Incentive, Procedure. If
  the document lists others, renaming is a change to `tbox.ttl`, `labels.yaml` and `CLASSES`, cheap before #29
  starts and costly after.
- Non-blocking: **dialect and German/Turkish labels** are written by the team, not by native speakers of every
  variety; the YAML says so and they wait for review. The four Done-when words are fixed by the plan item.
- Non-blocking: **governorate links.** `Zone.governorate_id` has no meaning in the dump, so no Governorate
  individual and no `dal:inGovernorate` link is generated; a follow-up issue needs AFI's id-to-name list.
- Non-blocking: **`owlready2` in the slim image.** If its optional C extension cannot build without a compiler,
  it falls back to pure Python; `/dockerize-local` will show whether the install succeeds.
- Non-blocking: **write access to Fuseki** is unauthenticated on an internal network shared by the platform
  containers. Anyone able to run code in those containers already holds the database credentials; `web` cannot
  reach Fuseki.
- Open blocker issues: none (#17 and #25 are closed).

## Verification

1. From `platform/`: `lint-imports`, `pytest -rs` (with Java on PATH), `pytest ops_tests -rs`.
2. `/dockerize-local`: build the images, `docker compose up -d --wait`, then
   `docker compose exec api python -m modules.dalila_ontology rebuild --json` (consistent, loaded) and
   `docker compose exec api python -m modules.dalila_ontology verify` (exit 0); the smoke step "ontology" does the
   same in CI. On a machine with AFI's dump, `sh docker/dalila/rebuild.sh` ends by loading the ontology, and
   `pytest -m dalila_dump modules/dalila_ontology -rs` passes.
3. Regression signals: `/health/dalila_ontology` `degraded` with `loaded: false` after a rebuild; the smoke step
   "ontology" red; `rebuild.sh` printing the ontology warning.

## Out of scope

- Concept shortlisting with embeddings, the decision model, query templates and knowledge-base search (#29).
- Governorate, activity-sector, incentive and procedure individuals (no source in the repository: AFI's
  governorate list, #27 activity rules, #132 incentive catalogue).
- Lot individuals, prices, areas, distances (owned by `dalila_data` and `dalila_tools`).
- The learning loop that adds synonyms overnight (D1-12) and ontology editing in the console (D2-03).
- A Celery task or schedule for rebuilds; authentication on Fuseki writes.

## Design review

To be filled in after the Codex audit and red team.
