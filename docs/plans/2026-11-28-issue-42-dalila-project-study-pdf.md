# Dalila: project study PDF

- **Issue:** #42 (kata `62bx`)
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_study`; one-line wiring in `platform/app/api.py`,
  `platform/app/access.py`, `platform/app/tests/test_access.py`, `platform/pyproject.toml`, `.gitattributes`
- **Plan item:** D2-06 (phase 2, wave 3)
- **Base:** `origin/main` at `3be622e`
- **Branch / worktree:** `issue-42-dalila-project-study-pdf`, `../AFI-wt/issue-42-dalila-project-study-pdf`
- **Date:** 2026-11-28

## Context

Dalila's visitors (anonymous investors) need a downloadable "project study": one document that gathers what
the platform knows about a lot or a zone (its characteristics, its distances to ports, airports, stations and
services, how it ranks against the other lots for the visitor's request, and the incentives that apply). The
issue asks for it as a PDF in the visitor's language, with Arabic fully right to left.

The decision-maker's ruling on the issue (comment by the afi-b4 session, binding) fixes the shape: the study is
built by code only from the merged `dalila_tools` and `dalila_data` contracts, with no model writing any of it;
the PDF is in French, Arabic or English, Arabic shaped and in bidi order with an embedded Arabic-capable font,
and a test extracts the text to check the language and the logical order of Arabic runs; the output is
byte-deterministic (fixed metadata, no timestamp in the content); it is reached through one contract function
and one route; it carries no personal data and no AFI confidential data; results from thin or sample data are
labelled "simulé". Emailing the PDF and the website or widget buttons (#32, #33) are out of scope.

`docs/PLAN.md:138` names WeasyPrint for D2-06. This plan does not use it (see Approach): WeasyPrint needs Pango
and its system libraries, which the platform image does not have, and the ruling forbids new system packages.

## Current state

Everything below was read on a worktree of `origin/main` at `3be622e`.

**The data the study can use (all through contracts):**

- `platform/modules/dalila_tools/contract.py:91` `zone_sheet(*, zone_code) -> ZoneSheet` and `:96`
  `lot_sheet(*, lot_id) -> LotSheet`. `ZoneSheet` (`dalila_tools/models.py:301-328`) carries `name_fr`,
  `name_ar`, `governorate_id`, `area_total`, `area_to_develop`, prices (`unit_price`, `private_price`,
  `price_rate`), `created_year`, `sanitized`, `sanitation_year`, raw undocumented codes (`zone_type`,
  `regional_development`), `services: list[ServiceLine]`, `amenities: list[AmenityLine]`,
  `proximity: list[KindProximity]`, `documents`, `lot_count`, `lots_by_state`, `direct_jobs`,
  `data_version: DataVersion`, `config: ConfigRef`. `LotSheet` (`models.py:332-337`) is `lot: LotFacts`, the
  lot's `zone: ZoneSheet`, `services` measured from the lot centre, `data_version`, `config`.
- `LotFacts` (`models.py:141-158`): `lot_id`, `zone_code`, `zone_name_fr/ar`, `lot_number` (str),
  `area` (int, from the column named in `area_column`), raw codes `state_code`, `nature_code`, `step_code`,
  `valid_code`, `footprint_status`, `centroid`, `sources`.
- `ServiceLine` (`models.py:269-275`): `category` (slug), `name` (free text), `known_category`, `recorded` and
  `straight_line` as `DistanceFact`. `DistanceFact` (`models.py:195-205`): `status` known/unknown, `km`,
  `method` as_recorded/geodesic, `measured_from`. `AmenityLine` (`models.py:278-286`): `kind` slug or None,
  `label_fr/ar`, `distance`, `unit`, free-text `value`. `KindProximity` (`models.py:214-222`): `kind`
  (port/airport/station), `facilities` (with `facility_name_fr/ar`), `nearest_km`, `unknown_reason`.
- `contract.py:80-88` `rank_lots(*, zone_code, governorate_id, state_code, nature_code, min_area, max_area,
  requested_area, top)`: weighted score from `config/tools.yaml` (area_fit 0.4, port/airport/station 0.2 each),
  `top` between 1 and 20 (`ranking.py`), `requested_area` must be > 0; `RankingResult` (`models.py:256`) has
  `ranked: list[RankedLot(rank, lot, score, max_score, parts)]`, `candidates`, `config`, `data_version`.
  Proximity is recorded per zone (`ProximityResult.scope="zone"`), so lots of one zone tie on every criterion
  except area fit.
- `contract.py:101-108` `check_incentives(*, sector, investment_amount, direct_jobs, area_needed, zone_code)
  -> CatalogueResult` (`models.py:389-395`). `config/catalogue.yaml` is `status: to_confirm`, `entries: []`, so
  the result is `evaluations=[]`, `empty_reason="no_written_source"` (`catalogue.py:27`, `:269`).
- Errors: `DataNotImported` (`models.py:32`), `DataChanged` (`models.py:36`), `SubjectNotFound(LookupError)`
  with `.reason` in not_found / zone_withheld / zone_unknown / zone_hidden (`models.py:40`). A missing schema
  raises `RuntimeError("schema dalila_data is not migrated…")` from `dalila_data/adapters/imported.py:60-67`.
- `platform/modules/dalila_data/contract.py:314` `last_import() -> ImportReport | None`; `ImportReport.source_sha256`
  is `None` for the synthetic set (`contract.py:212`; the synthetic loader itself tests
  `source_sha256 IS NOT NULL` to detect a real import, `contract.py:333`).
- Config status: `dalila_tools/config/tools.yaml:2` and `config/catalogue.yaml:1` are both `status: to_confirm`.

**Document generation, routes, tests:**

- `platform/modules/proc_drafts/documents.py:22` pins `FIXED_CREATED = datetime(2026, 1, 1)` and
  `_fixed_zip_times` (`:286-297`) rewrites zip timestamps so a Word draft is byte-identical;
  `proc_drafts/tests/test_documents.py:91-93` asserts `build_docx(x) == build_docx(x)`. The helper is private to
  proc_drafts and produces no PDF.
- `platform/pyproject.toml:10-36`: no PDF writer. `pypdf>=4.3` (`:32`) is a reader only in production
  (`dalila_sources/pdf_child.py:22-24`). No font file exists anywhere in the repository.
- `platform/Dockerfile`: `python:3.12.16-slim-bookworm`, `pip install -e .` (no extras), plus
  `default-jre-headless` installed with `--no-install-recommends`. No font package, no Pango, no cairo.
- `platform/modules/proc_drafts/adapters/http.py:89-99` is the only binary route: `Response(data,
  media_type=DOCX, headers={"Content-Disposition": f'attachment; filename="{name}"'})`.
- `platform/app/api.py:15-31` imports one router per module; `:64-68` includes each with
  `dependencies=[Depends(enforce_access)]`.
- `platform/app/access.py:11-13` rules `PUBLIC`, `ANY_SESSION`, `DENY`; `POLICY` keyed by `(method, template)`;
  `enforce_access` denies any unlisted route. The only PUBLIC routes are `/`, `/health`, `/ready`,
  `/health/{module}`, `/auth/login`, `/auth/invitations/accept`: no Dalila route is public yet.
- `platform/app/tests/test_access.py:66-74` asserts the routes equal `POLICY` exactly; `:269-276`
  `test_literal_matrix_equals_policy` asserts a hand-written `LITERAL_MATRIX` equals `POLICY` and checks its
  length with a sum expression (`:273`). A new route needs one `LITERAL_MATRIX` entry and one `+ 1` there.
  PUBLIC routes are excluded from the guarded parametrised tests (`GUARDED`).
- `platform/app/tests/test_architecture.py:15-19`: every directory in `platform/modules` must have
  `__init__.py`, `contract.py`, `service.py`, `tests/__init__.py`. `:10-12` runs import-linter in pytest; the
  independence list is `platform/pyproject.toml:78-89` (a new module must be added by hand).
- `app/api.py:34-48` `MODULES` and `access.py:36-42` `_HEALTH_MODULES` are optional: `dalila_tools` is in
  neither and has no router.
- CI (`.github/workflows/tests.yml`): 4 platform shards with `AFI_TESTS_FORBID_SKIPS=1` (`:21`); PostgreSQL
  and Redis are started (`:29`), so `integration` tests run; `kernel/pytest_skip_gate.py:14` allows skips only
  for `afi_data` and `dalila_dump`. `platform/scripts/shard_tests.py` picks up new test files on its own;
  `test_durations.json` need not change. The images job runs no pytest.
- Dalila tool tests run without a database by swapping reads (`dalila_tools/service.py:21` `use_reads`, `:40`
  `use_config`); the one DB-backed test (`dalila_tools/tests/test_end_to_end.py:11-33`) builds a temporary
  database with `kernel.testing.temporary_database()`, migrates, and calls `dalila_data.contract.load_synthetic`.

**What does not exist:**

- No "project study" aggregate, function, model, table or route anywhere.
- No PDF writer, no Arabic shaping or bidi library, no font file, no PDF determinism helper.
- No fr/ar/en label table for service categories, amenity kinds, ranking criteria or section headings. The only
  multilingual text in the data is `name_fr/name_ar` of zones and facility names; English never exists in the
  data.
- No "simulé" flag or helper in any Dalila model; synthetic data is recognisable only by
  `ImportReport.source_sha256 is None`.
- No public Dalila route, no rate limit, no body-size limit.
- No test helper that extracts a PDF's text for assertions.

## Approach

**A new module `dalila_study`** that composes the study from the `dalila_tools` and `dalila_data` contracts into
a language-neutral `Study` model, then renders it into a PDF with **fpdf2**, shaping text with **uharfbuzz**,
using a vendored **DejaVu Sans** font. One contract function `study_pdf(request) -> StudyFile`, one public route
`GET /dalila/study`. Owning no table (`SCHEMA = None`), calling no model.

**Library choice (ruling point 3).** `fpdf2==2.9.0` (pure Python, released 2026-10-29, depends on fonttools and
Pillow, both wheels) and `uharfbuzz==0.57.0` (released 2026-10-23; manylinux wheels for x86_64 and aarch64 that
bundle HarfBuzz, so no system package). fpdf2 uses uharfbuzz as its documented text-shaping engine; without it
Arabic comes out unshaped and reversed. This is two pins, not one: the ruling asked for "one small addition";
the second is the shaping engine the first needs, and the alternatives (arabic-reshaper plus python-bidi) are
also two packages and produce presentation-form text that fails the logical-order test. Rejected: WeasyPrint
(Pango/cairo system libraries, not in the image), reportlab (C extension, no Arabic shaping of its own), pypdf
(writes no text layout). A spike on fpdf2 2.9.0 + uharfbuzz 0.57.0 + pypdf (7.2.0 and 4.3.1), run outside the
repository, showed: (a) two renders give identical bytes, also across processes with different
`PYTHONHASHSEED`; (b) `pypdf` `extract_text()` returns each Arabic run, lam-alef included, in logical order,
while the same text rendered without shaping comes out reversed (so the test discriminates); (c) fpdf2 writes
`CreationDate` (set explicitly) and `Producer`, no `ModDate`.

**Font.** Vendor `DejaVuSans.ttf` (DejaVu 2.37, Bitstream Vera licence plus public-domain changes, covers
Latin, French accents and the Arabic block) with its licence text, inside the module (`fonts/`), shipped by
package-data. Regular weight only: headings are set by size, so no bold file is needed. The file is copied from
the Debian package on the build host (`/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`, sha256
`ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280`) and a test pins that hash, because the
bytes of the PDF depend on the font. fpdf2 embeds only the subset of glyphs used.

**Rules (each with a test, named in the units):**

1. **Numbers from code.** Every number in the PDF is a field of a `dalila_tools` / `dalila_data` result or a
   deterministic formatting of one; `dalila_study` imports no `inference`, `agent` or `language` code.
2. **Only allowed text from the data.** The only data-borne strings that may appear in the PDF are the zone
   names (`name_fr`, `name_ar`, and the zone names of ranked lots) and lot numbers. Service names, facility names,
   amenity labels and values, document names, prices (`unit_price`, `private_price`, `price_rate`), raw codes
   (`state_code`, `step_code`, `valid_code`, `nature_code`, `zone_type`, `regional_development`,
   `governorate_id`), row citations, run ids, digests and `finished_at` never appear. Categories and kinds are
   printed through the module's own label table; an unknown category prints a generic "autre service" label,
   never the raw slug.
3. **Language.** Every sentence and heading comes from `labels.py` in the requested language (fr, ar, en).
   Zone names: `ar` prints `name_ar`, falling back to `name_fr`; `fr` and `en` print `name_fr`, falling back to
   `name_ar`; with neither, the label "Zone {code}". Numbers use Western digits in all three languages.
4. **Arabic.** An `ar` document has page direction right to left, right alignment, shaping on with
   `direction="rtl", script="arab", language="ar"`, and `/Lang (ar)` in the catalogue. Label and value are
   separate cells, so numbers never sit inside an Arabic sentence (no mixed-direction lines to reorder). Any
   cell whose text contains an Arabic letter is shaped right to left, whatever the document language.
5. **Determinism.** The same `Study` and language give the same bytes: `CreationDate` fixed at
   2026-01-01T00:00:00Z, fixed `Producer`/`Creator`/`Author`, title from the label table, no `ModDate`, no date
   or time anywhere in the content, list order fixed by code (services by label table order then km, amenity
   kinds by label table order, ranked rows by rank). Guaranteed per environment: an upgrade of fpdf2,
   uharfbuzz or fonttools may change the bytes, which is why versions are pinned and no golden hash is stored.
6. **One data version.** The study is built from one import: `last_import()` is read first, and every tool
   result's `data_version.run_id` must equal it, and all their `content_digest`s must be equal; otherwise
   `StudyUnavailable("data_changed")`. No import gives `StudyUnavailable("not_imported")`.
7. **"Simulé".** The whole document carries a "simulé" banner (title page and every page footer) when the data
   comes from the synthetic set (`last_import().source_sha256 is None`). The ranking section carries a
   "simulé — pondérations à confirmer par l'AFI" label when the data is synthetic or the tools config status is
   `to_confirm`. The label is in the document's language (fr "simulé", ar "محاكاة", en "simulated").
   `StudyFile.simulated` is true when either label is printed.
8. **Incentives said empty.** When the catalogue has no evaluation, the incentives section prints one sentence
   saying no incentive is recorded yet because the catalogue has no written source; entries presented as
   `to_confirm` are labelled "à confirmer".
9. **Not found does not leak.** Every `SubjectNotFound` reason (including `zone_hidden`, `zone_withheld`)
   becomes the same `StudyNotFound` and the same 404 body, so the public route does not reveal that a hidden
   zone exists.

**Study content.** Subject (lot or zone); zone characteristics (name, total area, area to develop, creation
year, sanitized or not and year, lot count, direct jobs); for a lot, its number and area; proximity (nearest
port, airport, station in km, or "inconnue"); services (labelled category, distance: the recorded distance if
known, else the straight-line one marked "à vol d'oiseau", else "inconnue"); amenities (which known kinds are
present: electricity, water, gas, sanitation, telephone, roads); ranking; incentives; a closing line saying the
document was produced by code from AFI's data and no language model wrote it.

**Ranking scope.** One call `rank_lots(governorate_id=<subject zone's governorate>, requested_area=<request>,
top=20)`, or `zone_code=<subject zone>` when the governorate is unknown. The PDF prints the first 5 rows (rank,
zone name, lot number, area, score / max score) and, for a lot subject, its own rank if it is in the 20, else
"hors des 20 premiers sur N lots". Scores are printed with two decimals, rounded down (the tool floors to four).
Without `requested_area`, a sentence says the area criterion was not used.

**Rejected alternatives.** Putting the study inside `dalila_tools`: that module is documented as "no table of
its own, no HTTP route" (`dalila_tools/contract.py:1`) and would grow a renderer and a font. A role-restricted
route: Dalila visitors are anonymous; the route is PUBLIC (see open question 2).

## Work units

All paths below are under `platform/` unless they start with `.` or `docs/`. Code, identifiers and comments in
English; README in French; no issue numbers in code or comments.

### U1: module skeleton, contract and dependencies

- **Module:** `platform/modules/dalila_study`
- **Depends on:** none
- **Files:** `modules/dalila_study/__init__.py`, `modules/dalila_study/contract.py`,
  `modules/dalila_study/service.py` (placeholder only), `modules/dalila_study/README.md`,
  `modules/dalila_study/tests/__init__.py`, `modules/dalila_study/tests/test_contract.py`,
  `modules/dalila_study/fonts/DejaVuSans.ttf`, `modules/dalila_study/fonts/LICENSE-DejaVu.txt`,
  `platform/pyproject.toml`, `.gitattributes`.
- **Change:**
  - `pyproject.toml` (shared file, keep the diff to these lines): add `"fpdf2==2.9.0",` and
    `"uharfbuzz==0.57.0",` with a short comment ("project study PDF, Arabic shaping; dalila_study") to
    `[project].dependencies`; add `"modules.dalila_study" = ["fonts/*.ttf", "fonts/*.txt"]` to
    `[tool.setuptools.package-data]`; add `"modules.dalila_study",` to the import-linter independence list
    (`pyproject.toml:78-89`). Nothing else.
  - `.gitattributes`: add `*.ttf binary`.
  - Fonts: `cp /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf modules/dalila_study/fonts/` and
    `cp /usr/share/doc/fonts-dejavu-core/copyright modules/dalila_study/fonts/LICENSE-DejaVu.txt`. Check the
    sha256 equals `ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280`; if the file is absent or
    differs, stop and report (do not download another version).
  - `contract.py` (models frozen, `extra="forbid"`, like `dalila_tools/models.py`):
    - `SCHEMA = None`; `StudyLanguage = Literal["fr", "ar", "en"]`; `LANGUAGES = ("fr", "ar", "en")`;
      `MAX_ID = 2_147_483_647`.
    - `StudyRequest`: `lot_id: int | None` and `zone_code: int | None` (each `ge=0, le=MAX_ID`), exactly one of
      them set (model validator); `lang: StudyLanguage`; `requested_area: int | None` (`ge=1, le=MAX_ID`).
    - Language-neutral content models: `StudyZone` (code, name_fr, name_ar, area_total, area_to_develop,
      created_year, sanitized, sanitation_year, lot_count, direct_jobs); `StudyLot` (lot_id, lot_number, area);
      `StudyDistance` (key: str, known: bool, km: Decimal | None, basis: Literal["recorded", "straight_line",
      "unknown"]); `StudyRankRow` (rank, lot_id, lot_number, zone_code, zone_name_fr, zone_name_ar, area,
      score: Decimal, max_score: Decimal); `StudyRanking` (scope: Literal["governorate", "zone"],
      requested_area, candidates, rows: list[StudyRankRow] (max 5), subject_rank: int | None,
      subject_in_top: bool | None, weights_to_confirm: bool); `StudyIncentive` (title_fr, title_ar,
      to_confirm: bool); `StudyIncentives` (entries, empty: bool); `Study` (subject: Literal["lot", "zone"],
      zone, lot: StudyLot | None, proximity: list[StudyDistance], services: list[StudyDistance],
      amenities: list[str] (known kind slugs present), ranking, incentives, synthetic_data: bool) with a
      computed property `ranking_simulated = synthetic_data or ranking.weights_to_confirm` and
      `simulated = synthetic_data or ranking_simulated`.
    - `StudyFile`: `file_name: str`, `media_type: Literal["application/pdf"]`, `content: bytes`,
      `simulated: bool`.
    - Errors: `StudyError(Exception)`; `StudyNotFound(StudyError, LookupError)`;
      `StudyUnavailable(StudyError, RuntimeError)` with `reason: Literal["not_imported", "data_changed",
      "not_migrated"]`.
    - Port: `class StudySource(Protocol)` with `last_import()`, `zone_sheet(zone_code)`, `lot_sheet(lot_id)`,
      `rank_lots(**filters)`, `check_incentives(**profile)`, returning the `dalila_tools` / `dalila_data`
      contract models.
    - Functions (lazy imports in the body, as in `dalila_activities/contract.py`):
      `compose_study(request) -> Study` calls `service.compose_study`; `render_study(study, lang) -> bytes`
      calls `render.render_study`; `study_pdf(request) -> StudyFile` composes then renders and builds
      `file_name = f"etude-projet-{subject}-{id}-{lang}.pdf"` (ASCII only); `health()` calls
      `render.health()`.
  - `service.py` placeholder: `compose_study` raising `NotImplementedError` (replaced by U2; it exists so
    `test_architecture.py:15-19` passes after wave 1).
  - `README.md` (French): purpose, the rules 1 to 9 of the Approach in one line each, the library choice and the
    font licence.
- **Tests:** `modules/dalila_study/tests/test_contract.py`:
  `test_request_needs_exactly_one_subject` (none, both, each alone), `test_request_bounds` (lot_id `-1` refused,
  `0` and `MAX_ID` accepted, `MAX_ID + 1` refused; requested_area `0` refused, `1` accepted),
  `test_request_language_closed` (`"de"` refused), `test_models_are_frozen_and_closed` (extra field refused),
  `test_simulated_flags` (synthetic only, weights only, neither), `test_font_is_the_pinned_file` (sha256 of
  `fonts/DejaVuSans.ttf`, and the licence file exists).
- **Done when:** `cd platform && pytest modules/dalila_study app/tests/test_architecture.py -rs` and
  `lint-imports` are green. The dispatching session then reinstalls the test environment
  (`pip install -e ".[dev]"`) before wave 2, since fpdf2 and uharfbuzz are new.

### U2: composing the study from the Dalila contracts

- **Module:** `platform/modules/dalila_study`
- **Depends on:** U1
- **Files:** `modules/dalila_study/service.py`, `modules/dalila_study/tests/fakes.py`,
  `modules/dalila_study/tests/test_compose.py`, `modules/dalila_study/tests/test_boundaries.py`.
- **Change:**
  - `service.py`: a default `StudySource` that calls `modules.dalila_data.contract.last_import` and
    `modules.dalila_tools.contract` (`zone_sheet`, `lot_sheet`, `rank_lots`, `check_incentives`) and nothing
    else; `use_source(source)` context manager to swap it (same pattern as `dalila_tools/service.py:21`).
    `compose_study(request) -> Study` implements, in this order: `last_import()` (None gives
    `StudyUnavailable("not_imported")`); the sheet (`lot_sheet` or `zone_sheet`); `rank_lots` with the scope of
    the Approach and `top=20`; `check_incentives(area_needed=request.requested_area, zone_code=<subject zone>)`;
    the data-version check of rule 6; the mapping into the U1 models applying rule 2 (only allowed fields copied).
    Error mapping: `SubjectNotFound` (any reason) gives `StudyNotFound`; `DataNotImported` gives
    `not_imported`; `DataChanged` gives `data_changed`; the `RuntimeError` whose message says the dalila_data
    schema is not migrated gives `not_migrated`; anything else propagates.
    Services: recorded distance if `status == "known"`, else straight-line if known, else unknown; unknown
    categories keep `known=False` and their slug is never used for display. Proximity: one `StudyDistance` per
    kind port, airport, station from the zone sheet's `proximity` (`nearest_km`). Amenities: the sorted set of
    non-None `kind` slugs that `dalila_tools.contract.amenity_kinds()` knows. Ranking:
    `weights_to_confirm = ranking.config.status == "to_confirm"`; `subject_rank` from the full 20 rows, then
    `rows` keeps the first 5. Incentives: `empty = not evaluations`; `to_confirm` from `presented_as`.
    `synthetic_data = last_import().source_sha256 is None`.
  - `tests/fakes.py`: builders of valid `dalila_tools` / `dalila_data` contract models (`ZoneSheet`,
    `LotSheet`, `LotFacts`, `ServiceLine`, `DistanceFact`, `AmenityLine`, `KindProximity`, `RankingResult`,
    `RankedLot`, `CatalogueResult`, `DataVersion`, `ConfigRef`, `ImportReport`) and a `FakeSource` class. Every
    free-text field the study must not print (service and facility names, amenity labels and values, document
    names, `RowRef` values, run ids, digests) carries a sentinel string containing `LEAK-SENTINEL`; prices and
    raw codes carry distinctive numbers (`987654`, `13579`). Zone names are fixed short French and Arabic words
    invented for the test (no AFI data). U4's route tests reuse these fakes; U3 does not (it builds `Study`
    directly).
- **Tests:** `modules/dalila_study/tests/test_compose.py`:
  `test_lot_study_copies_lot_and_zone_facts`, `test_zone_study_has_no_lot`,
  `test_not_imported` (last_import None), `test_data_changed_when_run_ids_differ`,
  `test_data_changed_when_digests_differ`, `test_every_not_found_reason_is_the_same_error` (parametrised over
  the four reasons), `test_not_migrated_maps_to_unavailable`, `test_service_distance_prefers_recorded`,
  `test_service_distance_falls_back_to_straight_line`, `test_service_distance_unknown`,
  `test_unknown_category_kept_unlabelled`, `test_ranking_scope_governorate_then_zone` (governorate None),
  `test_subject_rank_in_and_out_of_top` (rank 1, rank 20, absent), `test_rows_capped_at_five` (0, 1, 5, 6 rows),
  `test_requested_area_passed_to_ranking_and_incentives`, `test_incentives_empty_said_so`,
  `test_synthetic_flag_from_source_sha256` (None and set), `test_weights_to_confirm_from_config_status`,
  `test_no_forbidden_field_reaches_the_study` (serialise the `Study` to JSON and assert no `LEAK-SENTINEL`,
  `987654`, `13579`). `tests/test_boundaries.py`: `test_module_never_imports_a_model_path` (scan the module's
  `.py` files: no `modules.inference`, `modules.agent`, `modules.language`, `httpx`, `requests`),
  `test_only_contract_imports_across_modules` (any `modules.<other>` import ends in `.contract`).
- **Done when:** `cd platform && pytest modules/dalila_study -rs` and `lint-imports` are green.

### U3: rendering the PDF (labels, layout, shaping, determinism)

- **Module:** `platform/modules/dalila_study`
- **Depends on:** U1
- **Files:** `modules/dalila_study/render.py`, `modules/dalila_study/labels.py`,
  `modules/dalila_study/tests/pdf_text.py`, `modules/dalila_study/tests/sample_study.py`,
  `modules/dalila_study/tests/test_render.py`.
- **Change:**
  - `labels.py`: `LABELS: dict[str, dict[str, str]]` keyed by label id, each with exactly `fr`, `ar`, `en`
    (title, section headings, field names, "inconnue", "à vol d'oiseau", "simulé" banner and ranking label,
    the incentives-empty sentence, "à confirmer", "hors des 20 premiers sur {n} lots", "critère de superficie
    non utilisé", "Zone {code}", the closing line); `CATEGORY_LABELS` for the eleven
    `dalila_tools.contract.service_categories()` slugs plus `other`; `KIND_LABELS` for the eleven
    `amenity_kinds()` slugs; `format_km(Decimal | None, lang)` (one decimal, `ROUND_HALF_UP`, fr decimal comma,
    ar and en decimal point, None gives the "inconnue" label); `format_int(n)` (plain digits, no grouping
    separator); `format_score(Decimal)` (two decimals, `ROUND_DOWN`). Arabic labels are written in Modern
    Standard Arabic; the README notes they await review by an Arabic-speaking colleague.
  - `render.py`: `render_study(study: Study, lang: StudyLanguage) -> bytes` with fpdf2: A4, 20 mm margins, the
    vendored font (path resolved from the module directory), `set_text_shaping(use_shaping_engine=True, ...)`
    per rules 3 and 4, `set_lang(lang)`, `set_creation_date(2026-01-01T00:00:00Z)`, fixed producer, creator,
    author ("AFI — Dalila"), title from labels; `multi_cell(..., new_x="LMARGIN", new_y="NEXT")` for
    paragraphs, two-cell rows (label, value) for facts, mirrored for `ar`; page footer with page number and,
    when `study.simulated`, the banner. Section order: title and subject, characteristics, proximity, services,
    amenities, ranking (with its label when `ranking_simulated`), incentives, closing line.
    `health() -> ModuleHealth(module="dalila_study", status="ok" if the font file is present else "down",
    details={"renderer": "fpdf2", "font": "DejaVuSans"})`.
  - `tests/pdf_text.py`: `extract_text(pdf: bytes) -> str` (pypdf, all pages, whitespace collapsed);
    `arabic_runs(text) -> list[str]` (maximal runs of Arabic letters U+0600–U+06FF separated by single spaces);
    `arabic_share(text) -> float` (Arabic letters over all letters).
  - `tests/sample_study.py`: `sample_study(**overrides) -> Study` building a full `Study` directly from the U1
    models (zone and lot names invented, two services with one unknown, all three proximity kinds with one
    unknown, three amenity kinds, five ranked rows, empty incentives), plus a `__main__` that prints the sha256
    of `render_study(sample_study(), sys.argv[1])` (used by the subprocess test).
- **Tests:** `modules/dalila_study/tests/test_render.py`:
  - `test_same_study_same_bytes` (each language, two renders equal);
  - `test_same_bytes_across_processes` (run `python -m modules.dalila_study.tests.sample_study ar` with
    `PYTHONHASHSEED` 0 and 1, `cwd=platform`; both hashes equal the in-process one);
  - `test_fixed_metadata_no_timestamp` (`/CreationDate (D:20260101000000Z` present, no `/ModDate`, no
    `D:<today's date>`, no today's `YYYY-MM-DD`);
  - `test_language_of_each_document` (for `fr`, `en`, `ar`: every section heading of that language is in the
    extracted text, the headings of the two other languages are not; `ar` has `arabic_share >= 0.8`, `fr` and
    `en` have none outside the Arabic zone name when the sample uses a French name);
  - `test_arabic_runs_in_logical_order` (for every Arabic label printed in the `ar` document, each of its
    `arabic_runs` is a substring of the extracted text and its character-reversed form is not; includes a
    label with a lam-alef ligature);
  - `test_arabic_zone_name_in_french_document_is_shaped` (an `fr` document whose zone has only `name_ar`: the
    Arabic run comes out in logical order);
  - `test_simulated_banner` (synthetic: banner text in the document language on every page; weights only:
    only the ranking label; neither: no "simulé"/"محاكاة"/"simulated" anywhere);
  - `test_incentives_empty_sentence` (each language);
  - `test_unknown_values_print_unknown` (km None, unknown category gets the `other` label);
  - `test_format_km_boundaries` (`0`, `0.05` gives `0.1`, `0.04` gives `0.0`, `12.45` gives `12,5` in fr and
    `12.5` in en, None), `test_format_score_rounds_down` (`0.9999` gives `0.99`, `1` gives `1.00`);
  - `test_every_label_has_three_languages` (every `LABELS`, `CATEGORY_LABELS`, `KIND_LABELS` entry has exactly
    non-empty `fr`, `ar`, `en`; every `ar` value contains an Arabic letter; every slug of
    `service_categories()` and `amenity_kinds()` has a label);
  - `test_out_of_top_sentence` and `test_area_criterion_not_used_sentence`;
  - `test_health_ok`.
- **Done when:** `cd platform && pytest modules/dalila_study -rs` and `lint-imports` are green.

### U4: route, access and end-to-end checks

- **Module:** `platform/modules/dalila_study` (adapter) and `platform/app` (wiring)
- **Depends on:** U2 (fakes, compose), U3 (render)
- **Files:** `modules/dalila_study/adapters/__init__.py`, `modules/dalila_study/adapters/http.py`,
  `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`,
  `platform/app/tests/test_dalila_study_route.py`, `platform/app/tests/test_dalila_study_end_to_end.py`.
- **Change:**
  - `adapters/http.py`: `router = APIRouter(prefix="/dalila", tags=["dalila_study"])`;
    `@router.get("/study")` with query `lang` (required, `StudyLanguage`), `lot_id`, `zone_code`,
    `requested_area` (optional ints); builds `StudyRequest` (a `ValidationError` gives 422 with a redacted
    `{"reason": "invalid_request"}`), calls `contract.study_pdf`, returns
    `Response(file.content, media_type="application/pdf", headers={"Content-Disposition":
    f'attachment; filename="{file.file_name}"'})`. `StudyNotFound` gives 404 `{"reason": "not_found"}`;
    `StudyUnavailable` gives 503 `{"reason": <reason>}`. It reads no session and logs no query value.
  - `app/api.py` (shared, minimal): one import line `from modules.dalila_study.adapters.http import router as
    study_router` and `study_router` appended to the router tuple at `:64-67`. Do not touch `MODULES`.
  - `app/access.py` (shared, minimal): one line `("GET", "/dalila/study"): PUBLIC,` with a short comment
    ("anonymous visitors; no personal or confidential data"). Do not touch `_HEALTH_MODULES`.
  - `app/tests/test_access.py` (shared, minimal): one `LITERAL_MATRIX` entry `("GET", "/dalila/study"): PUBLIC`
    and `+ 1` with a comment "dalila study: 1 public route" in the length assertion at `:273`.
- **Tests:**
  - `app/tests/test_dalila_study_route.py` (fake source through `modules.dalila_study.service.use_source` and
    `modules.dalila_study.tests.fakes`): `test_public_without_session` (200, `application/pdf`, body starts with
    `%PDF-`, attachment file name), `test_each_language` (fr, ar, en all 200), `test_same_query_same_bytes`,
    `test_not_found_body_is_the_same_for_hidden_and_unknown`, `test_unavailable_503` (each reason),
    `test_both_or_no_subject_is_422`, `test_bad_lang_is_422`, `test_id_over_max_is_422` (MAX_ID + 1, not a
    500), `test_requested_area_zero_is_422`, `test_no_leak_in_pdf` (extracted text and raw bytes contain no
    `LEAK-SENTINEL`, `987654`, `13579`; and `modules.guards.contract.redact_personal_data(text)` removes
    nothing; if guards flags the module's own labels, report it instead of weakening the assertion),
    `test_post_is_not_allowed` (405).
  - `app/tests/test_dalila_study_end_to_end.py` (`pytest.mark.integration` plus
    `skipif(not db_available())`, the pattern of `dalila_tools/tests/test_end_to_end.py:11-33`; CI starts
    PostgreSQL so it runs there): temporary database, migrations, `dalila_data.contract.load_synthetic`; then
    `contract.study_pdf` for the synthetic lot and zone in the three languages: each is a valid PDF whose text
    carries the "simulé" banner (the set is synthetic), and the synthetic sentinel `SYNTH-SENTINEL` never
    appears in the text.
  - Existing: `app/tests/test_access.py::test_policy_covers_every_route_exactly` and
    `::test_literal_matrix_equals_policy` fail without the two access lines and pass with them.
- **Done when:** `cd platform && lint-imports && pytest app modules/dalila_study -rs` is green, then the full
  `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` against the compose PostgreSQL.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | The contract, the font and the dependency pins every other unit builds on. The test environment is reinstalled after this wave. |
| 2 | U2, U3 | Both depend only on U1's models. U2 owns `service.py` and `tests/fakes.py`, `test_compose.py`, `test_boundaries.py`; U3 owns `render.py`, `labels.py`, `tests/pdf_text.py`, `tests/sample_study.py`, `test_render.py`. No shared file. |
| 3 | U4 | Needs U2's fakes and composition and U3's renderer; it alone touches `app/api.py`, `app/access.py`, `app/tests/test_access.py`. |

## Test strategy

The spec (rules 1 to 9 and the study content above), the tests named in each unit, and the code are kept
independent: the tests assert on the extracted PDF text and bytes and on the `Study` model, not on fpdf2 calls.

- Commands: from `platform/`, `lint-imports` and `pytest -rs`; CI runs the 4 shards with
  `AFI_TESTS_FORBID_SKIPS=1`. No new test needs AFI's data: the unit tests use invented models, the route tests
  a fake source, the end-to-end test the synthetic set in a temporary PostgreSQL (CI starts it).
- The determinism guarantee is tested in-process and across two processes with different hash seeds; the
  pinned font hash ties the bytes to one font file.
- The logical-order test discriminates: the spike showed unshaped rendering extracts reversed runs, which the
  "reversed form is absent" assertion catches.
- What tests cannot prove: the visual quality of the Arabic layout (glyph joining looks right, right alignment
  reads naturally). That needs one manual look at the three sample PDFs (Verification step 2).
- The Docker image: the images job builds the image with `pip install -e .`, which pulls the two new wheels; the
  smoke script runs no pytest, so Verification step 3 asks for one request against the running image.

## Edge cases

- A lot whose zone is hidden, withheld or unknown: same 404 as an unknown lot (rule 9).
- A zone with no services, no amenities, no proximity row: the sections print the "none recorded" label, not
  an empty table.
- All distances unknown; one distance exactly 0 km; a distance that rounds at the half (`12.45`).
- A zone with no governorate: ranking falls back to the zone scope.
- A ranking with 0 candidates, exactly 5, more than 5; the subject lot ranked 1st, 20th, or absent.
- No `requested_area`: area criterion said unused; `requested_area = 1` and `MAX_ID`.
- Zone names missing in one or both languages; an Arabic-only zone name in a French or English document.
- Data that changes between two reads of the composition (run id or digest mismatch).
- Schema not migrated, or no import yet: 503 with a reason, not 500.
- Ids beyond PostgreSQL's integer range: 422, not a database error.
- The catalogue gaining entries later: entries print their title in the document's language (fr title for
  en), `to_confirm` entries labelled.

## Project rules

- **Numbers from code.** Every figure is copied or deterministically formatted from `dalila_tools` /
  `dalila_data` results; no model is called (`test_module_never_imports_a_model_path`). Ranking weights come
  from the tools config and are labelled "simulé" while that config is `to_confirm`.
- **Humans decide.** Nothing is awarded, approved, signed, notified or paid: the PDF is information only and is
  not emailed (out of scope).
- **Data protection.** No data leaves the platform toward a model. The PDF itself is public, so rule 2 limits
  its data-borne text to zone names and lot numbers; prices are left out until AFI says they are public (open
  question 1). Personal tables (`lot_holders`, chatbot tables) are not exposed by any model the module reads.
  Tested by `test_no_forbidden_field_reaches_the_study`, `test_no_leak_in_pdf` and the end-to-end sentinel
  check.
- **Citations.** No legal statement is made; the incentives catalogue is empty and said so. When entries
  appear, only `cited_rule` entries are unlabelled; `to_confirm` ones say so.
- **Languages.** French, Arabic (right to left, shaped) and English, from one label table, each with three
  languages (`test_every_label_has_three_languages`).
- **Thin data labelled "simulé".** Rule 7, tested by `test_simulated_banner` and the end-to-end test.
- **Module boundaries.** `dalila_study` imports only `modules.dalila_tools.contract`,
  `modules.dalila_data.contract`, `modules.guards.contract` (tests only) and `kernel`; it is added to the
  import-linter independence list.

## Interaction surface

- **Contracts consumed, not changed:** `dalila_tools.contract` (`zone_sheet`, `lot_sheet`, `rank_lots`,
  `check_incentives`, `service_categories`, `amenity_kinds`) and `dalila_data.contract.last_import`. No
  existing contract, model, table or event changes.
- **New consumers later:** the website (#32) and the widget (#33) will link to `GET /dalila/study`; neither is
  touched here. No open pull request exists for #33 at planning time; its planned files (a chatbot route,
  widget keys, CORS) do not overlap this plan's module files, but it will also edit `app/api.py`,
  `app/access.py` and `app/tests/test_access.py`.
- **Shared files and open pull requests:** `pyproject.toml` is also edited by open PRs #185, #186 and #187
  (dependencies and the import-linter list); `app/api.py`, `app/access.py` and `app/tests/test_access.py` by
  #185 and #187 (the length expression at `test_access.py:273` is the likely conflict). Each edit here is one
  or two lines so the rebase stays mechanical.
- **Schema:** none (`SCHEMA = None`).
- **Roles:** the route is PUBLIC (anonymous visitors). It returns only public-safe content (rule 2).
- **Health:** `contract.health()` exists; the module is not added to `MODULES` / `_HEALTH_MODULES` (same as
  `dalila_tools`), to keep the shared-file diff small.
- **Image:** two new wheels in `pip install -e .`; the font ships inside `platform/modules`, which
  `.dockerignore` admits. No Dockerfile change.
- **Screens:** none in this issue.

## Risks and open questions

- No `BLOCKING` question. The ones below proceed on the stated assumption unless the decision-maker rules
  otherwise.
- Non-blocking 1: zone prices (`unit_price`, `private_price`, `price_rate`). Nothing in the code says they are
  public; the ruling forbids AFI confidential data. Assumption: left out of the PDF. Adding them later is one
  section and one label.
- Non-blocking 2: the route is PUBLIC and renders a PDF per request with no rate limit (none exists on any
  route). Assumption: acceptable for the demo; a rate limit is platform work for its own issue.
- Non-blocking 3: two pinned packages (fpdf2 and its shaping engine uharfbuzz) where the ruling said "one small
  addition". Reason in the Approach. Assumption: accepted; the decision-maker can veto before wave 1.
- Non-blocking 4: the Arabic labels are written by the implementer in Modern Standard Arabic; they need one
  review by an Arabic-speaking colleague before the demo.
- Non-blocking 5: `rank_lots` ranks every lot whatever its state (the state codes are undocumented), so a sold
  lot may rank. Assumption: shown as the tool returns it; filtering by state waits for AFI's code meanings.
- Non-blocking 6: the area unit of `LotFacts.area` is undocumented; the PDF prints the number with the label
  "superficie enregistrée", without asserting a unit.
- Open blocker issues: none. #26 (domain tools) is closed and merged.

## Verification

1. From `platform/`: `lint-imports`, then `pytest -rs` (with `AFI_TESTS_FORBID_SKIPS=1` and the compose
   PostgreSQL up, as CI does).
2. Real path: `docker compose up`, import the synthetic or real Dalila data, then
   `curl -o etude-ar.pdf "http://localhost:8000/dalila/study?zone_code=<code>&lang=ar"` and the same for `fr`
   and `en` and for a `lot_id`. Open the three files: Arabic joined and right-aligned, French accents, the
   "simulé" banner on synthetic data, no price, no service name. Run the same request twice and compare
   `sha256sum`.
3. Image: `/dockerize-local`, then the same curl against the image (proves the wheels and the font are in it).
4. Regression signs after merge: `test_access.py` length or matrix failures (a rebase lost the line), a changed
   hash after a dependency bump (expected; pins changed), or a 500 on the route (an unmapped error).

## Out of scope

- Emailing the PDF.
- The website and widget buttons that request it (#32, #33).
- A rate limit on public routes.
- Prices in the study (open question 1).
- Translating raw AFI codes (state, nature, step, zone type): their meanings are undocumented.
- Incentive entries themselves: the catalogue stays empty until a written source exists.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before anything is
built.

- **Audit verdict:** pending
- **Red team verdict:** pending
- **Raised and fixed:** pending
- **Raised and rejected:** pending
- **Could not be checked:** pending
