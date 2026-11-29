# Dalila: project study PDF

- **Issue:** #42 (kata `62bx`)
- **Status:** Draft, reworked after audit rounds 1 and 2 (rulings on #42); rebased on `3501cb4`
- **Kind / product:** features · dalila
- **Modules touched:** new `platform/modules/dalila_study`; small edits in `platform/app/api.py`,
  `platform/app/access.py`, `platform/app/tests/test_access.py`, `platform/pyproject.toml`, `.gitattributes`,
  `scripts/docker/smoke.sh`
- **Plan item:** D2-06 (phase 2, wave 3)
- **Base:** `origin/main`, planned at `3be622e`, rebased onto `3501cb4` (after #185)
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
- `platform/app/api.py:15-31` imports one router per module; `:67-71` (after the rebase) includes each with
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
  independence list is `platform/pyproject.toml:79-95` after the rebase (a new module must be added by hand).
- `app/api.py:34-48` `MODULES` and `access.py:36-42` `_HEALTH_MODULES` are optional: `dalila_tools` is in
  neither and has no router.
- CI (`.github/workflows/tests.yml`): 4 platform shards with `AFI_TESTS_FORBID_SKIPS=1` (`:21`); PostgreSQL
  and Redis are started (`:29`), so `integration` tests run; `kernel/pytest_skip_gate.py:14` allows skips only
  for `afi_data` and `dalila_dump`. `platform/scripts/shard_tests.py` picks up new test files on its own;
  `test_durations.json` need not change. The images job runs no pytest.
- Dalila tool tests run without a database by swapping reads (`dalila_tools/service.py:21` `use_reads`, `:40`
  `use_config`); the one DB-backed test (`dalila_tools/tests/test_end_to_end.py:11-33`) builds a temporary
  database with `kernel.testing.temporary_database()`, migrates, and calls `dalila_data.contract.load_synthetic`.

**Added after audit round 1 (same worktree, same base):**

- Copied strings are not validated at import: `dalila_data/build.py:219` keeps zone names as raw text, and
  `ZoneSheet` accepts any string as `name_fr` (red-team probe). The synthetic set puts `SYNTH-SENTINEL` in both
  zone names (`dalila_data/synthetic.py:32-38`); lot numbers carry no sentinel (`synthetic.py:48`, `:82-84`).
- The guards contract detects personal data without a database: `guards/contract.py:95`
  `PersonalDataKind = Literal["name", "phone", "cin", "rne", "email"]`, `:98` `RedactionResult(text, removed)`,
  `:221` `redact_personal_data(text, known_names=None)`; errors derive from `GuardsError(RuntimeError)` (`:63`),
  `GuardsUnavailable` (`:67`). A probe outside the repository on this tree flagged an email (`email: 1`), a
  Tunisian phone with and without `+216` (`phone: 1`), and an Arabic name followed by an eight-digit identifier
  (`cin: 1`); invented zone names such as "Zone industrielle 2" and the synthetic names were not flagged.
- Read paths differ by reason inside the tools: `dalila_tools/proximity.py:125-148` reads `get_lot` then
  `get_zone` for an existing lot, `get_lot` only for a missing one. `dalila_data/contract.py:242`
  `list_zones(*, visible_only=False)`, `:247` `get_zone` (returns hidden zones too), `:257` `get_lot`;
  `Lot.zone_code` is `int | None` (`:84`).
- `fpdf2` 2.9.0 declares `fonttools>=4.34.0` unpinned; fonttools builds the embedded font subset. fonttools
  4.68.0 was released 2026-10-27 (4.69.x on 2026-11-25).
- fpdf2 ships a Unicode bidi implementation, `fpdf.bidi.BidiParagraph(text, base_direction)` with
  `get_characters_with_embedding_level()`.
- `scripts/docker/smoke.sh:220-241` is the ontology step run by the images job inside the `api` container
  (`sc exec -T api python -m modules.dalila_ontology ...`); `:243` starts the refusals step. No open pull request
  edits `smoke.sh`.

**Added after audit round 2 (rebased onto `3501cb4`, which merged #185):**

- `platform/app/tests/test_schema_isolation.py:159-175`: every module, even one with `SCHEMA = None`, needs a
  `migrations/` folder with exactly one root revision named `<module>_0001`; `dalila_tools` meets it with a
  schema-only `migrations/dalila_tools_0001_schema.py`. Migrations are discovered by folder
  (`kernel/migrations/__init__.py:36-44`), and `kernel/tests/test_migrations_all.py:34` expects
  `{"alembic_version"}` in each owner's schema, so nothing else needs registering.
- Zone codes are `BigInteger` (`dalila_data/migrations/dalila_data_0002_tables.py:52`, `:78`); lot ids are
  `Integer` (`:77`).
- The guards scanner treats a number followed by a currency word as an amount and skips identifier detection on
  it (`guards/detectors.py:122-128`); personal-data redaction drops amount findings (`guards/scanner.py:124-128`).
  The red team showed `Zone +216 71 234 567 TND` passes with `removed={}`. Bare personal names are not detected
  without `known_names`.
- After the rebase: `app/api.py:67-70` is the router tuple; `app/tests/test_access.py:273` the length
  assertion; `platform/pyproject.toml:10-37` the dependencies, `:52-57` package-data, `:79-95` the import-linter
  independence list.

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

**A new module `dalila_study`** composes the study from the `dalila_tools` and `dalila_data` contracts into
a language-neutral `Study` model, then renders it into a PDF with **fpdf2**, shaping text with **uharfbuzz** and
using a vendored **DejaVu Sans** font. It has one contract function, `study_pdf(request) -> StudyFile`, and one
public route, `GET /dalila/study`. It owns no table (`SCHEMA = None`) and calls no model.

**Library choice (ruling point 3).** Three exact pins:
- `fpdf2==2.9.0`: pure Python, released 2026-10-29.
- `uharfbuzz==0.57.0`: released 2026-10-23, with manylinux wheels for x86_64 and aarch64 that bundle HarfBuzz,
  so no system package is needed.
- `fonttools==4.68.0`: released 2026-10-27. fpdf2 uses it to subset the font, so it decides the embedded bytes.
  It is pinned because fpdf2 leaves it open (audit round 1).

fpdf2 uses uharfbuzz as its documented shaping engine. Without it, Arabic comes out unshaped and reversed. The
ruling asked for "one small addition". The two extra pins are that addition's own shaping engine and the subsetter
that fixes its bytes. The other route to Arabic, arabic-reshaper plus python-bidi, is also two packages, and it
produces presentation-form text that fails the logical-order test. Pillow comes in through fpdf2 and stays
unpinned: it is used only for images, and the study has none.

Rejected:
- WeasyPrint needs Pango and cairo system libraries, which are not in the image.
- reportlab is a C extension with no Arabic shaping of its own.
- pypdf writes no text layout.

Spikes were run outside the repository with fpdf2 2.9.0, uharfbuzz 0.57.0, fonttools 4.68.0, and pypdf 7.2.0 and
4.3.1. They showed:
- (a) identical bytes across processes with different `PYTHONHASHSEED`;
- (b) for pure Arabic text, `extract_text()` gives logical order (lam-alef included), while unshaped text
  extracts reversed;
- (c) for **mixed** Arabic, Latin, digits and punctuation in one line, fpdf2's own line rendering extracts runs
  out of order (for example "Ben Arous :12 …"). The line primitive of rule 4 fixes this. On the spike's fixtures,
  with an RTL base, it extracted the exact logical string, whitespace-collapsed, for 7 of 7 values;
- (d) fpdf2 writes no `ModDate`.

**Font.** The module vendors `DejaVuSans.ttf` with its licence text, in `fonts/`, shipped by package-data:
- Version: DejaVu 2.37, Bitstream Vera licence plus public-domain changes.
- Coverage: Latin, French accents and the Arabic block.
- Weight: regular only. Headings are set by size, so no bold file is needed.
- Source: copied from the Debian package on the build host (`/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`,
  sha256 `ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280`). A test pins that hash.

**Rules (each with a test, named in the units):**

1. **Numbers from code.** Every number in the PDF is a field of a `dalila_tools` or `dalila_data` result, or a
   deterministic formatting of one. `dalila_study` imports no `inference`, `agent` or `language` code.
2. **Only allowed text from the data, and that text is scanned (ruling 1).**
   - The only data-borne strings that may reach the PDF are zone names (`name_fr`, `name_ar`, of the subject and
     of ranked lots) and lot numbers.
   - At compose time, each of these strings goes through `modules.guards.contract.redact_personal_data` after
     Unicode bidi control characters (U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069) are removed.
   - **Publication filter (round-2 ruling 1).** A copied string is printed only if the guards scan finds
     nothing **and** it holds no run of 6 or more digits, counted ignoring spaces, dots, dashes, slashes,
     parentheses and a leading `+` between the digits (any Unicode decimal digit counts, Arabic-Indic included),
     whatever word follows the number (a currency word such as `TND`, `DT`, `د.ت` does not stop the count).
     Implemented as `publishable(value) -> bool` in `service.py`.
   - If the scan finds anything or the digit rule trips, the value is dropped. A zone's two names are dropped together, and
     the zone is printed as "Zone {code}" with the label "nom masqué" (ar and en equivalents). A lot number is
     printed as "Lot {lot_id}" with the same label. The model records this in `name_masked` / `number_masked`.
   - If guards raises, the study is refused: `StudyUnavailable("guards_unavailable")`. It never falls back to
     the raw value.
   - **Accepted residual risk:** a bare personal name with no identifier cannot be detected. Zone names are
     AFI's public designations of industrial zones; this risk is stated in the README and in the PR notes below.
   - Never printed: service names, facility names, amenity labels and values, document names, prices
     (`unit_price`, `private_price`, `price_rate`), raw codes (`state_code`, `step_code`, `valid_code`,
     `nature_code`, `zone_type`, `regional_development`, `governorate_id`), row citations, run ids, digests and
     `finished_at`.
   - Categories and kinds are printed through the module's own label table. An unknown category prints the
     generic "autre service" label, never its slug.
3. **Language.**
   - Every heading and sentence comes from `labels.py` in the requested language (fr, ar, en).
   - `fr` and `en` documents contain **no Arabic letter**. They print `name_fr` only, and print "Zone {code}"
     when `name_fr` is missing or contains an Arabic letter.
   - `ar` documents print `name_ar`, falling back to `name_fr`, then to "Zone {code}".
   - Numbers use Western digits in all three languages.
4. **Bidi, one line primitive (ruling 4).** All text goes through one function in `textline.py`, which works as
   follows:
   - It wraps logical text greedily at spaces to the cell width, breaking an over-long word by characters.
   - It computes each line's embedding levels with `fpdf.bidi.BidiParagraph(line, base_direction=RTL for ar,
     LTR otherwise)`.
   - The levels already resolve paired brackets (UAX #9 rule N0, `BidiParagraph.pair_brackets`), so in
     `المنطقة (ABC DEF) 12` both brackets take the Arabic level.
   - It cuts the line into runs of equal level, and splits whitespace into its own pieces; a whitespace piece
     takes the lower of its neighbours' levels. **Inside an odd-level run it further splits every word into
     chunks of strong right-to-left characters (bidi class `R` or `AL`) and chunks of everything else**
     (brackets, quotes, punctuation, digits glued to Arabic), each drawn as its own cell. Without this split, a
     round-2 probe extracted `المنطقة (ABC DEF) 12` as `( المنطقةABC DEF) 12`; with it, a spike over 21 fixtures
     (brackets, double brackets, an unclosed bracket, «», straight quotes, Arabic comma, semicolon and question
     mark, a trailing full stop, a slash and hyphen code, a decimal) extracted all 21 exactly.
   - It orders runs visually with UAX #9 rule L2: from the highest level down to the lowest odd level, it
     reverses every maximal sequence at that level or above.
   - It measures each piece with its own shaping direction (odd level: `rtl/arab/ar`, so HarfBuzz mirrors a
     bracket drawn at an odd level; even level and whitespace: `ltr/latn`), and gives each piece its x from the
     visual order and the alignment (right for `ar`, left otherwise).
   - It **draws the runs in logical order** at those x positions.
   - So the page looks as UBA orders it, while the content stream, and therefore the extracted text, keeps
     logical order. `ar` documents also set `/Lang (ar)`.
   - **Round-trip guard for data-borne values (round-2 ruling 2).** Zone names and lot numbers are drawn with
     `draw_value`, which first renders the value alone on a scratch page and checks that pypdf extracts it
     exactly (whitespace-normalised). If it does not, the value is drawn as an **isolated LTR cell**: its own
     line, laid out by the same primitive with base `ltr`, checked the same way. If that fails too, the value is
     not printed and the renderer prints the code with the "nom masqué" label. Labels need no runtime check:
     `test_labels.py` round-trips every Arabic label.
5. **Determinism, including across environments (ruling 3).**
   - Fixed metadata: `CreationDate` at 2026-01-01T00:00:00Z, fixed `Producer`, `Creator` and `Author`, and the
     title from the label table. There is no `ModDate`, and no date or time anywhere in the content.
   - Fixed order: services by label-table order then km, amenity kinds by label-table order, ranked rows by rank.
   - All three rendering libraries are pinned exactly, and the font hash is pinned.
   - A **golden test** pins the sha256 of the PDF rendered from one fixed sample study for each language
     (`tests/golden.py`). It runs in CI through pytest, and inside the built image through a smoke step,
     `python -m modules.dalila_study.tests.golden`. So a Docker/CI byte difference fails the build instead of
     going unnoticed.
6. **One data version.** The study is built from one import:
   - `last_import()` is read first.
   - Every tool result's `data_version.run_id` must equal that import's `run_id`, and all their
     `content_digest`s must be equal. Otherwise: `StudyUnavailable("data_changed")`.
   - No import at all gives `StudyUnavailable("not_imported")`.
7. **"Simulé" (ruling 6).**
   - The footer on every page reads "simulé" (ar "محاكاة", en "simulated") **only** when the data is synthetic
     (`last_import().source_sha256 is None`).
   - The ranking section carries "simulé — pondérations à confirmer par l'AFI" when the data is synthetic or
     the tools config status is `to_confirm`. Unconfirmed weights alone label the ranking only.
   - Model fields: `Study.footer_simulated = synthetic_data`;
     `Study.ranking_simulated = synthetic_data or weights_to_confirm`;
     `StudyFile.simulated = footer_simulated or ranking_simulated`.
8. **Incentives said empty.** When the catalogue has no evaluation, the incentives section prints one sentence:
   no incentive is recorded yet, because the catalogue has no written source. Entries presented as `to_confirm`
   are labelled "à confirmer".
9. **Not found leaks neither through the body nor the reads (ruling 2).** Visibility is decided by one lookup
   before any tool call, through the module's port:
   - **Zone subject:** `last_import()`, then `list_zones(visible_only=True)`. The subject must be in that list.
   - **Lot subject:** `last_import()`, `list_zones(visible_only=True)`, then `get_lot(lot_id)`. The lot must
     exist and have a `zone_code` in the visible list.
   - Missing, hidden, withheld and unknown-zone subjects therefore do exactly the same reads, in the same order,
     and call no tool.
   - All of them, and any `SubjectNotFound` a tool still raises (a race), become one `StudyNotFound` and one 404
     body.

**Study content.**
- The subject: a lot or a zone.
- Zone characteristics: name, total area, area to develop, creation year, sanitized or not and the year, lot
  count, direct jobs.
- For a lot: its number and its area.
- Proximity: the nearest port, airport and station in km, or "inconnue".
- Services: the labelled category and a distance. The recorded distance is used if known, else the
  straight-line one marked "à vol d'oiseau", else "inconnue".
- Amenities: which known kinds are present.
- The ranking and the incentives.
- A closing line saying the document was produced by code from AFI's data, and that no language model wrote it.

**Ranking scope.**
- One call: `rank_lots(governorate_id=<subject zone's governorate>, requested_area=<request>, top=20)`, or
  `zone_code=<subject zone>` when the governorate is unknown.
- The PDF prints the first 5 rows: rank, zone name, lot number, area, and score / max score.
- For a lot subject, it also prints the lot's own rank if it is in the 20, else "hors des 20 premiers sur N
  lots".
- Scores have two decimals, rounded down.
- Without `requested_area`, a sentence says the area criterion was not used.

**Rejected alternatives.**
- Putting the study inside `dalila_tools`: that module is documented as "no table of its own, no HTTP route"
  (`dalila_tools/contract.py:1`).
- A role-restricted route: Dalila visitors are anonymous.
- Relying on fpdf2's built-in line layout for mixed-direction text: spike (c) shows its extraction order is wrong.

## Work units

All paths are under `platform/` unless they start with `.`, `scripts/` or `docs/`. Code, identifiers and comments
are in English, the README in French, and no issue number goes in code or comments.

**Acceptance commands run only the unit's own tests and its dependencies' tests.** No unit-level command
collects the whole module while a peer in the same wave is writing to it. `lint-imports` and the full suite are
the dispatching session's gates between waves.

### U1: module skeleton, contract, dependencies, font, README

- **Module:** `platform/modules/dalila_study`
- **Depends on:** none
- **Files:**
  - `modules/dalila_study/__init__.py`
  - `modules/dalila_study/contract.py`
  - `modules/dalila_study/service.py` (placeholder)
  - `modules/dalila_study/README.md`
  - `modules/dalila_study/tests/__init__.py`
  - `modules/dalila_study/tests/test_contract.py`
  - `modules/dalila_study/migrations/dalila_study_0001_schema.py`
  - `modules/dalila_study/fonts/DejaVuSans.ttf`
  - `modules/dalila_study/fonts/LICENSE-DejaVu.txt`
  - `platform/pyproject.toml`
  - `.gitattributes`
- **Change:**
  - `pyproject.toml` is a shared file. Change only these lines:
    - add `"fpdf2==2.9.0",`, `"uharfbuzz==0.57.0",` and `"fonttools==4.68.0",` to `[project].dependencies`,
      with one comment: "project study PDF (dalila_study): renderer, Arabic shaping, font subsetting; exact
      pins keep its bytes stable";
    - add `"modules.dalila_study" = ["fonts/*.ttf", "fonts/*.txt"]` to `[tool.setuptools.package-data]`;
    - add `"modules.dalila_study",` to the import-linter independence list (`pyproject.toml:79-95`).
  - `.gitattributes`: add `*.ttf binary`.
  - Fonts:
    - Run `cp /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf modules/dalila_study/fonts/` and
      `cp /usr/share/doc/fonts-dejavu-core/copyright modules/dalila_study/fonts/LICENSE-DejaVu.txt`.
    - Check that the sha256 is `ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280`.
    - If the file is absent or the hash differs, stop and report. Do not download another version.
  - `contract.py`. Models are frozen with `extra="forbid"`, as in `dalila_tools/models.py`.
    - Constants: `SCHEMA = None`, `StudyLanguage = Literal["fr", "ar", "en"]`, `LANGUAGES = ("fr", "ar", "en")`,
      `MAX_LOT_ID = 2_147_483_647` (lot ids are `Integer`), `MAX_ZONE_CODE = 9_223_372_036_854_775_807`
      (zone codes are `BigInteger`).
    - `StudyRequest`:
      - `lot_id: int | None` (`ge=0, le=MAX_LOT_ID`) and `zone_code: int | None` (`ge=0, le=MAX_ZONE_CODE`); a
        model validator requires exactly one of them;
      - `lang: StudyLanguage`;
      - `requested_area: int | None`, `ge=1, le=MAX_LOT_ID`.
    - Language-neutral content models:
      - `StudyZone`: code, name_fr, name_ar, name_masked: bool, area_total, area_to_develop, created_year,
        sanitized, sanitation_year, lot_count, direct_jobs;
      - `StudyLot`: lot_id, lot_number, number_masked: bool, area;
      - `StudyDistance`: key: str, known: bool, km: Decimal | None, basis: Literal["recorded",
        "straight_line", "unknown"];
      - `StudyRankRow`: rank, lot_id, lot_number, number_masked, zone_code, zone_name_fr, zone_name_ar,
        zone_name_masked, area, score: Decimal, max_score: Decimal;
      - `StudyRanking`: scope: Literal["governorate", "zone"], requested_area, candidates,
        rows: list[StudyRankRow] (at most 5), subject_rank: int | None, subject_in_top: bool | None,
        weights_to_confirm: bool;
      - `StudyIncentive`: title_fr, title_ar, to_confirm: bool;
      - `StudyIncentives`: entries, empty: bool;
      - `Study`: subject: Literal["lot", "zone"], zone, lot: StudyLot | None, proximity: list[StudyDistance],
        services: list[StudyDistance], amenities: list[str] (the known kind slugs present), ranking,
        incentives, synthetic_data: bool. Computed properties `footer_simulated` and `ranking_simulated` follow
        rule 7.
    - `StudyFile`: `file_name: str`, `media_type: Literal["application/pdf"]`, `content: bytes`,
      `simulated: bool`.
    - Errors:
      - `StudyError(Exception)`;
      - `StudyNotFound(StudyError, LookupError)`;
      - `StudyUnavailable(StudyError, RuntimeError)`, with `reason: Literal["not_imported", "data_changed",
        "not_migrated", "guards_unavailable"]`.
    - Port: `class StudySource(Protocol)` with `last_import()`, `list_zones(*, visible_only)`, `get_lot(lot_id)`,
      `zone_sheet(zone_code)`, `lot_sheet(lot_id)`, `rank_lots(**filters)` and `check_incentives(**profile)`,
      returning the `dalila_tools` / `dalila_data` contract models.
    - Functions, with lazy imports in the body as in `dalila_activities/contract.py`:
      - `compose_study(request) -> Study` calls `service.compose_study`;
      - `render_study(study, lang) -> bytes` calls `render.render_study`;
      - `study_pdf(request) -> StudyFile` composes, then renders, and sets
        `file_name = f"etude-projet-{subject}-{id}-{lang}.pdf"` (ASCII only);
      - `health()` calls `render.health()`.
  - `service.py` placeholder: `compose_study` raises `NotImplementedError`. U2 replaces it. It exists so that
    `app/tests/test_architecture.py:15-19` passes after wave 1.
  - `migrations/dalila_study_0001_schema.py` (round-2 ruling 3): a schema-only root revision copied from the
    shape of `dalila_tools/migrations/dalila_tools_0001_schema.py`: `revision = "dalila_study_0001"`,
    `down_revision = None`, `SCHEMA = "dalila_study"`, `upgrade()` creates the schema if absent, `downgrade()`
    drops nothing. No table.
  - `README.md`, in French:
    - the purpose;
    - rules 1 to 9, one line each;
    - the library choice and the three pins;
    - the font and its licence;
    - **the note that the Arabic labels await review by an Arabic-speaking colleague** (ruling 8);
    - **the accepted residual risk of the publication filter**: a bare personal name without an identifier
      cannot be detected; zone names are AFI's public designations (round-2 ruling 1);
    - how to run the golden check.
- **Tests:** `modules/dalila_study/tests/test_contract.py`:
  - `test_request_needs_exactly_one_subject`: none, both, and each alone;
  - `test_request_bounds`: lot_id `-1` refused, `0` and `MAX_LOT_ID` accepted, `MAX_LOT_ID + 1` refused;
    zone_code `MAX_LOT_ID + 1` and `MAX_ZONE_CODE` accepted, `MAX_ZONE_CODE + 1` refused; requested_area `0`
    refused, `1` accepted;
  - `test_request_language_closed`: `"de"` refused;
  - `test_models_are_frozen_and_closed`: an extra field is refused;
  - `test_simulated_flags`: synthetic only gives footer and ranking; weights only gives ranking but no footer;
    neither gives nothing;
  - `test_font_is_the_pinned_file`: the sha256 matches and the licence file exists.
- **Done when:** `cd platform && pytest modules/dalila_study/tests/test_contract.py
  app/tests/test_architecture.py app/tests/test_schema_isolation.py -rs` is green. The dispatching session then reinstalls the test environment
  (`pip install -e ".[dev]"`) before wave 2, since there are three new pins.

### U2: composing the study (visibility, scan, mapping)

- **Module:** `platform/modules/dalila_study`
- **Depends on:** U1
- **Files:**
  - `modules/dalila_study/service.py`
  - `modules/dalila_study/tests/fakes.py`
  - `modules/dalila_study/tests/test_compose.py`
  - `modules/dalila_study/tests/test_visibility.py`
  - `modules/dalila_study/tests/test_name_scan.py`
- **Change:**
  - `service.py` holds a default `StudySource`, which calls only these contract functions:
    `modules.dalila_data.contract` (`last_import`, `list_zones`, `get_lot`) and `modules.dalila_tools.contract`
    (`zone_sheet`, `lot_sheet`, `rank_lots`, `check_incentives`, `amenity_kinds`). It also holds
    `use_source(source)`, a context manager on the pattern of `dalila_tools/service.py:21`.
  - `compose_study(request) -> Study` does these steps, in this order:
    1. `last_import()`. If it returns None: `StudyUnavailable("not_imported")`.
    2. The visibility lookup of rule 9. If it fails: `StudyNotFound`, with no tool called.
    3. The sheet: `lot_sheet` or `zone_sheet`.
    4. `rank_lots`, with the scope from the Approach and `top=20`.
    5. `check_incentives(area_needed=request.requested_area, zone_code=<subject zone>)`.
    6. The data-version check of rule 6.
    7. The mapping into U1's models, copying only the fields rule 2 allows.
    8. The publication filter of rule 2 (`publishable`) on every zone name and lot number that is kept: the
       subject zone, the subject lot, and every ranked row.
  - Error mapping:
    - `SubjectNotFound` (any reason) becomes `StudyNotFound`;
    - `DataNotImported` becomes `not_imported`;
    - `DataChanged` becomes `data_changed`;
    - the `RuntimeError` saying the dalila_data schema is not migrated becomes `not_migrated`;
    - `GuardsError` and its subclasses become `guards_unavailable`;
    - anything else propagates.
  - Services: use the recorded distance if `status == "known"`, else the straight-line one if known, else
    unknown. An unknown category keeps `known=False`.
  - Proximity: one `StudyDistance` for each of port, airport and station, taken from the zone sheet's
    `proximity` (`nearest_km`).
  - Amenities: the set of non-None `kind` slugs that `amenity_kinds()` knows.
  - Ranking:
    - `weights_to_confirm = config.status == "to_confirm"`;
    - `subject_rank` comes from the full 20 rows, then `rows` keeps the first 5.
  - Incentives: `empty = not evaluations`, and `to_confirm` comes from `presented_as`.
  - `synthetic_data = source_sha256 is None`.
  - `tests/fakes.py`:
    - Builders of valid `dalila_tools` / `dalila_data` contract models: `ZoneSheet`, `LotSheet`, `LotFacts`,
      `ServiceLine`, `DistanceFact`, `AmenityLine`, `KindProximity`, `RankingResult`, `RankedLot`,
      `CatalogueResult`, `DataVersion`, `ConfigRef`, `ImportReport`, `Zone`, `Lot`.
    - A `FakeSource` that records every call (method name and arguments) in `calls`.
    - Every free-text field the study must not print carries a string containing `LEAK-SENTINEL`. That covers
      service names, facility names, amenity labels and values, document names, `RowRef` values, run ids and
      digests. Prices and raw codes carry distinctive numbers (`987654`, `13579`).
    - Zone names are invented for the test. U5 reuses these fakes.
- **Tests:**
  - `tests/test_compose.py`:
    - `test_lot_study_copies_lot_and_zone_facts`, `test_zone_study_has_no_lot`;
    - `test_not_imported`, `test_data_changed_when_run_ids_differ`, `test_data_changed_when_digests_differ`,
      `test_not_migrated_maps_to_unavailable`;
    - `test_service_distance_prefers_recorded`, `test_service_distance_falls_back_to_straight_line`,
      `test_service_distance_unknown`, `test_unknown_category_kept_unlabelled`;
    - `test_ranking_scope_governorate_then_zone`;
    - `test_subject_rank_in_and_out_of_top`: rank 1, rank 20, and absent;
    - `test_rows_capped_at_five`: 0, 1, 5 and 6 rows;
    - `test_requested_area_passed_to_ranking_and_incentives`, `test_incentives_empty_said_so`;
    - `test_synthetic_flag_from_source_sha256`, `test_weights_to_confirm_from_config_status`;
    - `test_no_forbidden_field_reaches_the_study`: the `Study`'s JSON contains no `LEAK-SENTINEL`, `987654` or
      `13579`.
  - `tests/test_visibility.py` (ruling 2):
    - `test_lot_reads_are_identical_whatever_the_reason`: parametrised over a missing lot, a lot without a zone,
      a lot whose zone is unknown, and a lot whose zone is hidden. For each, `FakeSource.calls` names exactly
      `["last_import", "list_zones", "get_lot"]`, with `visible_only=True`, no tool is called, and the error is
      `StudyNotFound` with the same message.
    - `test_zone_reads_are_identical_whatever_the_reason`: missing and hidden both give exactly
      `["last_import", "list_zones"]`.
    - `test_visible_subject_starts_with_the_same_reads`: the first calls equal the lists above, then the tools
      follow.
    - `test_tool_not_found_race_is_the_same_error`.
  - `tests/test_name_scan.py` (rulings 1 of both rounds). These use the real guards contract:
    - `test_email_in_name_fr_is_masked`: name_fr is "Zone contact@example.org" (invented). Both names are
      dropped, `name_masked` is set, and the address appears nowhere in the `Study` JSON.
    - `test_phone_in_name_fr_is_masked`: "Zone +216 71 234 567".
    - `test_phone_followed_by_currency_is_masked`: "Zone +216 71 234 567 TND" (guards alone finds nothing here;
      the digit rule masks it).
    - `test_cin_with_spaces_is_masked`: "Zone 08 123 456".
    - `test_arabic_name_with_identifier_is_masked`: name_ar is an invented Arabic personal name followed by an
      eight-digit number.
    - `test_arabic_indic_digits_count`: six Arabic-Indic digits are masked.
    - `test_digit_run_boundaries`: "Zone 12345" passes, "Zone 123456" and "Zone 12.34.56" and "Zone (12) 34-56"
      are masked, "Zone 12 ABC 3456" and "Zone 2001" pass.
    - `test_lot_number_with_phone_is_masked`: `number_masked`, and the lot is shown by id.
    - `test_ranked_row_names_are_scanned`.
    - `test_clean_names_are_kept`: an invented French name, an Arabic name and a mixed-direction name pass
      unchanged.
    - `test_bidi_controls_removed_before_scan`.
    - `test_guards_error_refuses_the_study`: guards is monkeypatched to raise `GuardsUnavailable`, and the
      result is `StudyUnavailable("guards_unavailable")`.
- **Done when:** `cd platform && pytest modules/dalila_study/tests/test_contract.py
  modules/dalila_study/tests/test_compose.py modules/dalila_study/tests/test_visibility.py
  modules/dalila_study/tests/test_name_scan.py -rs` is green.

### U3: the bidi line primitive and the labels

- **Module:** `platform/modules/dalila_study`
- **Depends on:** U1 (the font and the pins)
- **Files:**
  - `modules/dalila_study/textline.py`
  - `modules/dalila_study/labels.py`
  - `modules/dalila_study/tests/pdf_text.py`
  - `modules/dalila_study/tests/test_textline.py`
  - `modules/dalila_study/tests/test_labels.py`
- **Change:**
  - `textline.py` implements rule 4 exactly:
    - `bidi_runs(text, base: Literal["ltr", "rtl"]) -> list[Run]` gives logical-order runs, each with its level,
      text and whitespace flag;
    - `visual_order(runs) -> list[int]` applies UAX #9 rule L2;
    - `wrap(pdf, text, width, base) -> list[str]` wraps greedily in logical order;
    - `draw_text(pdf, text, *, x, y, width, line_height, base, align) -> float` draws all lines and returns the
      new y. It measures and draws each run with its own `set_text_shaping` direction, and draws runs in
      logical order.
    - It strips bidi control characters.
    - `draw_value(pdf, value, ...) -> bool` applies the round-trip guard of rule 4 (`round_trips(value, base)`
      renders the value alone with the vendored font and compares `pypdf` extraction); it returns False when
      neither the base direction nor the isolated LTR cell round-trips, and then draws nothing.
    - Nothing else in the module draws text.
  - `labels.py`:
    - `LABELS: dict[str, dict[str, str]]`, keyed by label id. Every entry has exactly `fr`, `ar` and `en`. The
      ids cover: the title; the section headings; the field names; "inconnue"; "à vol d'oiseau"; the footer
      "simulé"; the ranking label; the incentives-empty sentence; "à confirmer"; "nom masqué"; "hors des 20
      premiers sur {n} lots"; "critère de superficie non utilisé"; "Zone {code}"; "Lot {lot_id}"; the closing
      line.
    - `CATEGORY_LABELS` covers the eleven `dalila_tools.contract.service_categories()` slugs plus `other`.
      `KIND_LABELS` covers the eleven `amenity_kinds()` slugs.
    - `format_km(Decimal | None, lang)`: one decimal, `ROUND_HALF_UP`, a decimal comma for fr and a decimal
      point for ar and en. None gives the "inconnue" label.
    - `format_int(n)`: plain digits.
    - `format_score(Decimal)`: two decimals, `ROUND_DOWN`.
    - The Arabic is Modern Standard Arabic. fr and en labels contain no Arabic letter.
  - `tests/pdf_text.py` provides three helpers:
    - `extract_text(pdf: bytes) -> str`: pypdf, all pages;
    - `normalise(text)`: collapses whitespace runs to one space and strips;
    - `arabic_share(text) -> float`: Arabic letters (U+0600 to U+06FF) over all letters.
- **Tests:**
  - `tests/test_textline.py`. Each test renders one value on a one-page PDF with the vendored font, then compares
    extracted text:
    - `test_mixed_values_extract_in_exact_logical_order` (ruling 4) is parametrised over invented values, with
      base `rtl`. For each, `normalise(extract_text(pdf)) == normalise(value)` exactly. The values are:
      - Arabic + digit: "منطقة صناعية 2";
      - Arabic + Latin + digits + hyphen: "منطقة الخير SYNTH-SENTINEL 1";
      - Arabic with brackets, a colon and a Latin place name: "دراسة (مشروع) رقم 12: Ben Arous";
      - Arabic + number + Arabic + superscript: "المنطقة 3500 م²";
      - Latin first: "Zone الخير 2";
      - lam-alef and punctuation: "حوافز الاستثمار: لا توجد";
      - Latin only: "Zone A-12 (lot 7)";
      - brackets around Latin (round-2 ruling 2): "المنطقة (ABC DEF) 12", "المنطقة [ABC] 12",
        "المنطقة ((ABC)) 1", an unclosed "المنطقة (ABC";
      - brackets around Arabic: "(المنطقة) ABC", "ABC (المنطقة) 12", "المنطقة؟ (الشمال)";
      - quotes: "المنطقة «الخير» 3", `المنطقة "ABC" 3`, "المنطقة 'ABC' 3";
      - punctuation: "المنطقة، الخير؛ 3!", "منطقة 12.5 كم.", "منطقة: ABC-12/3", "منطقة - الخير".
    - `test_latin_values_ltr_exact`: fr and en strings with accents, with base `ltr`.
    - `test_unshaped_control_fails`: rendering "منطقة صناعية" with a plain `cell` and shaping off does **not**
      extract equal. This shows the comparison discriminates.
    - `test_brackets_take_the_enclosing_arabic_level`: the levels of `المنطقة (ABC DEF) 12` give both brackets
      level 1 (rule N0).
    - `test_odd_level_runs_split_strong_and_neutral`: pure-function check of the chunking.
    - `test_value_falls_back_to_isolated_ltr_cell`: `round_trips` monkeypatched to fail for `rtl` only; the value
      is drawn on its own line with base `ltr` and `draw_value` returns True.
    - `test_value_not_drawn_when_nothing_round_trips`: `round_trips` always fails; `draw_value` returns False and
      the page holds no text of the value.
    - `test_visual_order_l2`: pure-function cases: levels `[1, 2, 1]`, `[0, 1, 2]`, `[2]`, `[1]`, and empty.
    - `test_whitespace_runs_take_the_lower_neighbour_level`.
    - `test_wrap_long_arabic_sentence`: wraps to at least 2 lines; the joined, normalised extraction equals the
      input.
    - `test_overlong_word_breaks`.
    - `test_bidi_controls_stripped`.
  - `tests/test_labels.py`:
    - `test_every_label_has_three_languages`: non-empty fr, ar and en; ar contains an Arabic letter; fr and en
      contain none.
    - `test_every_arabic_label_round_trips`: each `ar` label, with its placeholders filled by sample numbers, is
      drawn with `draw_text` and extracts exactly.
    - `test_every_slug_has_a_label`: every slug of `service_categories()` and `amenity_kinds()`.
    - `test_format_km_boundaries`: `0`, `0.05` gives `0.1`, `0.04` gives `0.0`, `12.45` gives `12,5` in fr and
      `12.5` in en, and None.
    - `test_format_score_rounds_down`: `0.9999` gives `0.99`, `1` gives `1.00`.
- **Done when:** `cd platform && pytest modules/dalila_study/tests/test_contract.py
  modules/dalila_study/tests/test_textline.py modules/dalila_study/tests/test_labels.py -rs` is green.

### U4: rendering the document, and the golden check

- **Module:** `platform/modules/dalila_study`, plus one step in `scripts/docker/smoke.sh`
- **Depends on:** U1, U3
- **Files:**
  - `modules/dalila_study/render.py`
  - `modules/dalila_study/tests/sample_study.py`
  - `modules/dalila_study/tests/golden.py`
  - `modules/dalila_study/tests/test_render.py`
  - `scripts/docker/smoke.sh`
- **Change:**
  - `render.py`:
    - `render_study(study: Study, lang: StudyLanguage) -> bytes`, with fpdf2: A4 and 20 mm margins.
    - It uses the vendored font, resolved from the module directory.
    - It sets `set_lang(lang)`, `set_creation_date(2026-01-01T00:00:00Z)`, and fixed producer, creator and
      author ("AFI — Dalila"). The title comes from the labels.
    - All text goes through `textline.draw_text`, with base `rtl` and right alignment for `ar`, `ltr` otherwise.
    - Facts are shown as label/value rows, mirrored for `ar`.
    - Section order: title and subject, characteristics, proximity, services, amenities, ranking (with its label
      when `ranking_simulated`), incentives, closing line.
    - The page footer shows the page number and, **only when `footer_simulated`**, the "simulé" text.
    - Zone and lot display follows rules 2 and 3, including the "nom masqué" label. Zone names and lot numbers
      go through `textline.draw_value`; when it returns False, the code and the "nom masqué" label are printed
      instead.
    - `health() -> ModuleHealth(module="dalila_study", status="ok" if the font file is present else "down",
      details={"renderer": "fpdf2", "font": "DejaVuSans"})`.
  - `tests/sample_study.py`: `sample_study(**overrides) -> Study` builds a full `Study` directly from U1's models:
    - invented zone names, the Arabic one mixed with Latin and digits;
    - two services, one of them unknown;
    - all three proximity kinds, one of them unknown;
    - three amenity kinds;
    - five ranked rows;
    - empty incentives;
    - `synthetic_data=False`, `weights_to_confirm=False` by default.
  - `tests/golden.py`:
    - `GOLDEN = {"fr": "<sha256>", "ar": "<sha256>", "en": "<sha256>"}` for `render_study(sample_study(), lang)`.
    - The implementer computes the three values once in the provided environment, after `test_render.py` is
      green.
    - `main()` exits 1, naming the language, when any hash differs, and prints `golden ok` otherwise.
    - `if __name__ == "__main__": raise SystemExit(main())`.
  - `scripts/docker/smoke.sh`: add one step after the ontology step (after `:241`, before `:243`), in the file's
    style:
    - `step "study pdf"`;
    - `sc exec -T api python -m modules.dalila_study.tests.golden >/dev/null 2>"$LOG_FILE" || { tail -n 5
      "$LOG_FILE" || true; fail "study pdf golden"; }`;
    - `pass`.
    - This runs the golden check inside the built image.
- **Tests:** `modules/dalila_study/tests/test_render.py`:
  - `test_same_study_same_bytes`: each language, rendered twice.
  - `test_same_bytes_across_processes`: run `python -m modules.dalila_study.tests.golden` with `PYTHONHASHSEED`
    0 and 1, with `cwd=platform`. Both exit 0.
  - `test_golden_hashes` (ruling 3): `golden.main() == 0`.
  - `test_fixed_metadata_no_timestamp`: `/CreationDate (D:20260101000000Z` is present, there is no `/ModDate`,
    and neither today's `D:YYYYMMDD` nor today's `YYYY-MM-DD` appears.
  - `test_facts_reach_the_pdf` (ruling 7), for each language. The extracted text contains:
    - the formatted area_total, area_to_develop, created_year, lot_count and direct_jobs;
    - for a lot study, the lot number and area;
    - each known proximity km and each known service km, formatted for that language, and the "inconnue" label
      for the unknown ones;
    - every ranked row's lot number and formatted score;
    - the out-of-top sentence when `subject_rank` is None.
  - `test_language_of_each_document`:
    - for each of fr, en and ar, every section heading of that language is in the text, and the headings of the
      other two are not;
    - `ar` has `arabic_share >= 0.8`;
    - `fr` and `en` have `arabic_share == 0`, even when the zone has only an Arabic name.
  - `test_mixed_zone_name_exact_in_arabic_document` (ruling 4): the mixed Arabic zone name of the sample is one
    extracted line, equal after `normalise` to the expected logical string.
  - `test_unrenderable_name_prints_code`: with `draw_value` forced to return False for the zone name, the
    PDF shows "Zone {code}" and "nom masqué".
  - `test_masked_names_print_code_and_label`: `name_masked` prints "Zone {code}" and "nom masqué" (in each
    language), and never the dropped name.
  - `test_footer_only_for_synthetic` (ruling 6). The footer text is checked page by page:
    - synthetic: present on every page, and the ranking label is present;
    - weights to confirm only: no footer, but the ranking label is present;
    - neither: no "simulé", "محاكاة" or "simulated" anywhere.
  - `test_incentives_empty_sentence`: each language.
  - `test_area_criterion_not_used_sentence`.
  - `test_health_ok`.
- **Done when:** `cd platform && pytest modules/dalila_study/tests/test_contract.py
  modules/dalila_study/tests/test_textline.py modules/dalila_study/tests/test_labels.py
  modules/dalila_study/tests/test_render.py -rs` is green, and `bash -n ../scripts/docker/smoke.sh` passes.

### U5: route, access, boundaries and end-to-end

- **Module:** `platform/modules/dalila_study` (adapter and boundaries) and `platform/app` (wiring)
- **Depends on:** U2 (fakes, composition), U4 (rendering)
- **Files:**
  - `modules/dalila_study/adapters/__init__.py`
  - `modules/dalila_study/adapters/http.py`
  - `modules/dalila_study/tests/test_boundaries.py`
  - `platform/app/api.py`
  - `platform/app/access.py`
  - `platform/app/tests/test_access.py`
  - `platform/app/tests/test_dalila_study_route.py`
  - `platform/app/tests/test_dalila_study_end_to_end.py`
- **Change:**
  - `adapters/http.py`:
    - `router = APIRouter(prefix="/dalila", tags=["dalila_study"])`.
    - `@router.get("/study")` takes query parameters `lang` (required, `StudyLanguage`), and optional ints
      `lot_id`, `zone_code` and `requested_area`.
    - It builds a `StudyRequest`. A `ValidationError` gives 422 with `{"reason": "invalid_request"}`.
    - It calls `contract.study_pdf` and returns `Response(file.content, media_type="application/pdf",
      headers={"Content-Disposition": f'attachment; filename="{file.file_name}"'})`.
    - Errors: `StudyNotFound` gives 404 `{"reason": "not_found"}`; `StudyUnavailable` gives 503
      `{"reason": <reason>}`.
    - It reads no session and logs no query value.
  - `app/api.py` is shared; keep it minimal. Add one import, `from modules.dalila_study.adapters.http import
    router as study_router`, and append `study_router` to the router tuple at `:67-70`. Do not touch `MODULES`.
  - `app/access.py` is shared; keep it minimal. Add one line, `("GET", "/dalila/study"): PUBLIC,`, with a short
    comment: "anonymous visitors; no personal or confidential data". Do not touch `_HEALTH_MODULES`.
  - `app/tests/test_access.py` is shared; keep it minimal:
    - one `LITERAL_MATRIX` entry, `("GET", "/dalila/study"): PUBLIC`;
    - `+ 1` in the length assertion at `:273`, with the comment "dalila study: 1 public route".
- **Tests:**
  - `modules/dalila_study/tests/test_boundaries.py`. It scans the module's `.py` files **excluding its
    `tests/` directory** (round-2 ruling 4: the unshaped control in `test_textline.py` calls `.cell()` on
    purpose), and lives in the last wave:
    - `test_module_never_imports_a_model_path`: no `modules.inference`, `modules.agent`, `modules.language`,
      `httpx` or `requests`;
    - `test_only_contract_imports_across_modules`: every `modules.<other>` import ends in `.contract`;
    - `test_only_textline_draws_text`: no `.cell(`, `.multi_cell(` or `.write(` outside `textline.py`.
  - `app/tests/test_dalila_study_route.py` uses a fake source through `modules.dalila_study.service.use_source`
    and `modules.dalila_study.tests.fakes`:
    - `test_public_without_session`: 200, `application/pdf`, a body starting with `%PDF-`, and the attachment
      file name;
    - `test_each_language`;
    - `test_same_query_same_bytes`;
    - `test_not_found_body_is_the_same_for_hidden_and_unknown`;
    - `test_unavailable_503`: each reason;
    - `test_both_or_no_subject_is_422`, `test_bad_lang_is_422`;
    - `test_id_over_max_is_422`: `lot_id=MAX_LOT_ID + 1` and `zone_code=MAX_ZONE_CODE + 1` give 422, not a 500;
    - `test_large_zone_code_is_accepted`: `zone_code=MAX_LOT_ID + 1` reaches the source (404 from the fake), not
      422;
    - `test_requested_area_zero_is_422`;
    - `test_no_leak_in_pdf`: neither the extracted text nor the raw bytes contain `LEAK-SENTINEL`, `987654` or
      `13579`;
    - `test_personal_data_in_name_not_in_pdf`: a fake whose name_fr carries an invented email gives a PDF whose
      text has "Zone {code}" and not the address;
    - `test_post_is_not_allowed`: 405.
  - `app/tests/test_dalila_study_end_to_end.py`:
    - It carries `pytest.mark.integration` and `skipif(not db_available())`, the pattern of
      `dalila_tools/tests/test_end_to_end.py:11-33`. CI starts PostgreSQL, so it runs there.
    - Setup: a temporary database, migrations, then `dalila_data.contract.load_synthetic`.
    - It calls `contract.study_pdf` for the synthetic lot and zone in the three languages. Each result is a valid
      PDF that carries the "simulé" footer.
    - **The sentinel appears only where a zone name is printed** (ruling 5). Every printed zone-name string is
      computed from `contract.compose_study` for the same request: the subject's name in that language and the
      ranked rows' names. Removing each printed occurrence from the normalised text leaves no `SYNTH-SENTINEL`,
      and the number of removed occurrences equals the number of names printed.
  - Existing: `app/tests/test_access.py::test_policy_covers_every_route_exactly` and
    `::test_literal_matrix_equals_policy` fail without the two access lines and pass with them.
- **Done when:** `cd platform && lint-imports && pytest app modules/dalila_study kernel/tests/test_migrations_all.py -rs`
  is green, then the full
  `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` against the compose PostgreSQL.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | The contract, the font and the three pins that every other unit builds on. The test environment is reinstalled after this wave. |
| 2 | U2, U3 | Both depend only on U1. U2 owns `service.py`, `tests/fakes.py`, `test_compose.py`, `test_visibility.py` and `test_name_scan.py`. U3 owns `textline.py`, `labels.py`, `tests/pdf_text.py`, `test_textline.py` and `test_labels.py`. They share no file, and neither acceptance command collects the other's tests. |
| 3 | U4 | Needs U3's primitive and labels. It alone touches `render.py`, the golden files and `scripts/docker/smoke.sh`. |
| 4 | U5 | Needs U2's fakes and composition and U4's renderer. It alone touches `app/api.py`, `app/access.py` and `app/tests/test_access.py`, and it holds the static boundary scan, which reads every module file. |

U4 does not depend on U2, so it could start as soon as U3 ends. The waves keep it after wave 2 because U3 is in
wave 2.

## Test strategy

The spec (rules 1 to 9 and the study content), the tests named in each unit, and the code are kept independent.
The tests assert on the extracted PDF text, on the bytes and on the `Study` model, never on fpdf2 calls.

- **Commands:**
  - from `platform/`: `lint-imports` and `pytest -rs`;
  - CI runs the 4 shards with `AFI_TESTS_FORBID_SKIPS=1`, and the images job runs the golden check inside the
    image;
  - no new test needs AFI's data. Unit tests use invented models, route tests use a fake source, and the
    end-to-end test uses the synthetic set in a temporary PostgreSQL that CI starts.
- **Cross-environment determinism.** The golden sha256 is checked in three places: in the implementer's
  environment, in CI's platform job, and inside the built image (smoke step). If CI and the image disagree, one of
  them fails.
- **A residual risk** outside the pins: zlib's deflate output, which fpdf2 uses for streams. Debian bookworm and
  Ubuntu ship the same classic zlib family. The golden check is what would expose a difference, and the remedy
  would be a decision, not a silent drift.
- **Logical order is proven exactly** on mixed values (`test_mixed_values_extract_in_exact_logical_order`). The
  unshaped control shows the comparison discriminates.
- **The personal-data scan** is tested with the real guards contract, on invented values.
- **What tests cannot prove:** the visual quality of the Arabic layout (joined glyphs, natural right alignment).
  That needs one manual look at the three sample PDFs (Verification step 2).

## Edge cases

- **Subjects:**
  - a hidden, withheld or unknown-zone subject does the same reads and gets the same 404 as a missing one;
  - a subject that becomes hidden between the lookup and the tool call gets the same 404.
- **Zone names:**
  - a zone name carrying an email, a phone or an identifier: masked, shown by code, labelled;
  - a lot number carrying personal data: shown by id;
  - name_fr containing Arabic letters in an fr or en document: "Zone {code}";
  - both names missing: "Zone {code}";
  - Unicode bidi controls in a name: stripped before the scan and the layout;
  - a phone or id followed by a currency word, or written with spaces, dots or Arabic-Indic digits: masked by
    the digit rule; exactly 5 digits pass, 6 are masked.
- **Text layout:**
  - mixed Arabic, Latin, digits, brackets and superscripts in one value;
  - a value longer than its cell: wrapped, and a single over-long word broken by characters;
  - brackets, quotes and punctuation next to Arabic; an unclosed bracket;
  - a value that does not round-trip: isolated LTR cell, else the code.
- **Sections:**
  - a zone with no services, no amenities and no proximity rows prints the "none recorded" label;
  - all distances unknown, one distance at exactly 0 km, and `12.45` at the rounding half.
- **Ranking:**
  - no governorate gives the zone scope;
  - 0, 5 and 6 candidates;
  - the subject at rank 1, at rank 20, or absent.
- **Requests and data:**
  - no `requested_area`; `requested_area = 1` and `MAX_LOT_ID`;
  - data that changes between reads; a schema that is not migrated; no import yet; guards unavailable;
  - a lot id beyond `Integer` or a zone code beyond `BigInteger` gives 422; a zone code above the 32-bit range is
    valid.

## Project rules

- **Numbers from code.** Every figure is copied from a `dalila_tools` or `dalila_data` result, or deterministically
  formatted from one. No model is called (`test_module_never_imports_a_model_path`). Ranking weights come from
  the tools config, and the ranking is labelled "simulé" while that config is `to_confirm`.
- **Humans decide.** The PDF is information only, and it is not emailed.
- **Data protection.**
  - No data goes to a model.
  - The PDF is public, so rule 2 limits data-borne text to zone names and lot numbers, and scans those with the
    guards contract at compose time.
  - Prices are left out.
  - Tested by `test_name_scan.py`, `test_no_forbidden_field_reaches_the_study`, `test_no_leak_in_pdf`,
    `test_personal_data_in_name_not_in_pdf`, and the end-to-end sentinel check.
- **Citations.** No legal statement is made, and the empty incentives catalogue is said to be empty.
- **Languages.** French, Arabic (right to left, shaped) and English all come from one label table.
- **Thin data labelled "simulé".** Rule 7.
- **Module boundaries.** `dalila_study` imports only `modules.dalila_tools.contract`,
  `modules.dalila_data.contract`, `modules.guards.contract` and `kernel`. It is added to the import-linter list.

## Interaction surface

- **Contracts consumed, not changed:**
  - `dalila_tools.contract`: `zone_sheet`, `lot_sheet`, `rank_lots`, `check_incentives`,
    `service_categories`, `amenity_kinds`;
  - `dalila_data.contract`: `last_import`, `list_zones`, `get_lot`;
  - `guards.contract.redact_personal_data`. It logs only counts, as an INFO line `removed={...}`, and never the
    text.
- **New consumers later:** the website (#32) and the widget (#33) will link to `GET /dalila/study`. Neither is
  touched here. No PR exists for #33 yet, but it will also edit `app/api.py`, `app/access.py` and
  `app/tests/test_access.py`.
- **Shared files:**
  - `pyproject.toml` is also edited by open PRs #185, #186 and #187;
  - `app/api.py`, `app/access.py` and `app/tests/test_access.py` are also edited by #185 and #187;
  - `scripts/docker/smoke.sh` is touched by no open PR;
  - each edit here is a few lines, so a rebase stays mechanical.
- **Schema:** none.
- **Roles:** the route is PUBLIC.
- **Health:** `contract.health()` exists. The module is not added to `MODULES` / `_HEALTH_MODULES`, the same as
  `dalila_tools`.
- **Image:** three new wheels in `pip install -e .`. The font ships inside `platform/modules`, which
  `.dockerignore` admits. There is no Dockerfile change. The smoke script gains one step.
- **Screens:** none.

## Risks and open questions

- No `BLOCKING` question is open. The round-1 rulings settled the blocker.
- Non-blocking 1: zone prices are left out of the PDF.
- Non-blocking 2: there is no rate limit on the PUBLIC route. None exists on any route.
- Non-blocking 3: three exact pins (fpdf2, uharfbuzz, fonttools) where the issue asked for one addition. The
  ruling on determinism requires the third.
- Non-blocking 4: the Arabic labels need review by an Arabic speaker. U1's README records this.
- Non-blocking 5: `rank_lots` ranks lots whatever their undocumented state.
- Non-blocking 6: the area unit is undocumented, so no unit is printed.
- Non-blocking 7: the publication filter can over-mask an innocent name that holds 6 or more digits. Accepted:
  over-masking only replaces a name with its code.
- Accepted residual risk (round-2 ruling 1): a bare personal name with no identifier passes the filter. Zone names
  are AFI's public designations of zones. Stated in the README (U1) and in the PR notes.
- Non-blocking 8: the zlib risk in the Test strategy.
- Open blocker issues: none. #26 is closed.

## Verification

1. From `platform/`: `lint-imports`, then `pytest -rs`, with `AFI_TESTS_FORBID_SKIPS=1` and PostgreSQL up.
2. Real path:
   - run `docker compose up` and import the synthetic data;
   - run `curl -o etude-ar.pdf "http://localhost:8000/dalila/study?zone_code=<code>&lang=ar"`, and the same for
     fr, for en, and for a `lot_id`;
   - open the files and check: Arabic joined and right-aligned; the mixed synthetic name read correctly; French
     accents; the footer on synthetic data; no price; no service name;
   - run the same request twice and compare `sha256sum`.
3. Image: `/dockerize-local` plus the smoke step `study pdf`, which runs the golden check in the image.
4. Signs of a regression after merge:
   - `test_access.py` length or matrix failures, meaning a rebase lost a line;
   - a golden mismatch, meaning a dependency or zlib drifted;
   - a 500 on the route, meaning an error that is not mapped.

## PR notes

To be carried into the pull request description:

- **Accepted residual risk.** The publication filter masks any zone name or lot number in which the guards contract
  finds personal data, or which holds a run of 6 or more digits. A bare personal name with no identifier cannot be
  detected and would be printed. Zone names are AFI's public designations of its zones, so this is accepted by the
  decision-maker (ruling after audit round 2 on #42). The README of `dalila_study` says the same.
- Three exact pins (fpdf2, uharfbuzz, fonttools) are added to `pyproject.toml`, a shared file.
- The route `GET /dalila/study` is the first PUBLIC Dalila route.

## Out of scope

- Emailing the PDF.
- The website and widget buttons (#32, #33).
- A rate limit on public routes.
- Prices in the study.
- Translating raw AFI codes.
- Incentive entries themselves.

## Design review

**Round 1** (Codex `gpt-6.1-sol`, effort `max`):

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT.
- The decision-maker posted rulings on #42 ("Ruling after audit round 1"). The plan was reworked to them.

**Raised and fixed:**

- **Blocker (red team), personal data in the copied strings.** Zone names and lot numbers were copied verbatim.
  Now every copied string goes through `guards.contract.redact_personal_data` at compose time. A finding masks the
  value, prints the code and marks it, and a guards error refuses the study. Tests: `test_name_scan.py` (email
  and phone in name_fr, an Arabic name with an identifier, lot number, ranked rows, guards error) and
  `test_personal_data_in_name_not_in_pdf`. This is ruling 1.
- **Timing oracle (red team).** The tools read differently for hidden and missing subjects
  (`proximity.py:125-148`). Visibility is now decided first, from `list_zones(visible_only=True)` and
  `get_lot`, with identical reads for every not-found reason and no tool call. Test: `test_visibility.py`, which
  counts calls. This is ruling 2.
- **Determinism across environments (both).** fonttools is now pinned exactly. A golden sha256 per language for a
  fixed sample study runs in pytest (CI) and inside the image (smoke step). The "per environment only" wording is
  gone. This is ruling 3.
- **Mixed-direction Arabic (both).** The separate-cells assumption was wrong: names mix scripts, and a spike
  showed fpdf2's line layout extracts mixed runs out of order. Now one bidi line primitive (rule 4) draws runs in
  logical order at UBA visual positions. Tests: exact extracted-string equality on mixed fixtures, and an
  unshaped control. fr and en documents no longer contain Arabic. This is ruling 4.
- **The synthetic sentinel assertion was impossible (both).** The end-to-end test now asserts that the sentinel
  appears only inside printed zone names. This is ruling 5.
- **The footer contradicted its test (audit).** The footer now depends on synthetic data only. Unconfirmed weights
  label only the ranking, with separate `footer_simulated` and `ranking_simulated`. This is ruling 6.
- **Facts not asserted in the output (audit).** `test_facts_reach_the_pdf` asserts characteristics, distances and
  ranked rows in the extracted text. This is ruling 7.
- **Wave-2 acceptance read a peer's files (audit).** Each acceptance command now lists only the unit's own test
  files and its dependencies' test files. The boundary scan moved to the last wave. This is ruling 8.
- **README note unassigned (audit).** U1 owns the README, including the Arabic-review note. This is ruling 8.
- **Unit sizes (audit, minor).** The renderer was split into U3 (primitive and labels) and U4 (document and
  golden). U1 and U5 keep their file counts (10 and 8); most of those files are one-line edits or copies. Ruling 8
  accepts these sizes.

**Raised and rejected:** none. Every round-1 finding was valid against the plan as written.

**Could not be checked** before implementation:

- byte equality between Docker and CI; the golden check exists to settle that;
- the visual quality of Arabic joining;
- network timing, which was not measured. The read-path equality is what is tested.

**Round 2** (Codex `gpt-6.1-sol`, effort `max`, final round):

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT.
- The decision-maker ruled on #42 ("Ruling after audit round 2"). There is no round 3; the build starts on this
  version.

**Raised and fixed:**

- **Blocker (red team): the guards scan can be bypassed.** A phone followed by a currency word is classed as an
  amount and passes (`guards/detectors.py:122-128`, `guards/scanner.py:124-128`). The plan now adds a publication
  filter, `publishable`: a copied string prints only if guards finds nothing and it holds no run of 6 or more
  digits, counted across spaces, dots, dashes, slashes, parentheses and a leading `+`, whatever word follows.
  Tests: `test_phone_followed_by_currency_is_masked`, `test_cin_with_spaces_is_masked`,
  `test_arabic_name_with_identifier_is_masked`, `test_arabic_indic_digits_count`, `test_digit_run_boundaries`,
  `test_clean_names_are_kept`. The residual risk of a bare personal name is accepted and stated in the README and
  the PR notes. This is ruling 1.
- **Major (red team): brackets next to Arabic extracted out of order.** `المنطقة (ABC DEF) 12` came out as
  `( المنطقةABC DEF) 12`. I spiked it first. fpdf2's bidi already resolves bracket pairs (N0), and the fault was
  pypdf's handling of neutral characters glued to Arabic inside one drawn cell. Rule 4 now splits odd-level runs
  into strong-RTL chunks and neutral chunks, each drawn as its own cell; HarfBuzz mirrors brackets at odd levels.
  The spike passed 21 of 21 fixtures, which the plan now lists (brackets, quotes, punctuation). As the ruling
  asks, a runtime round-trip guard (`draw_value`) draws a value that still fails as an isolated LTR cell, and
  prints the code if that fails too. Named tests: `test_value_falls_back_to_isolated_ltr_cell` and
  `test_value_not_drawn_when_nothing_round_trips`. This is ruling 2.
- **Major (audit): the migration root was missing.** U1 now creates `migrations/dalila_study_0001_schema.py`,
  schema only (`test_schema_isolation.py:159-175`). This is ruling 3.
- **Minor (audit): the boundary scan contradicted the unshaped control.** The scan now excludes `tests/`. This is
  ruling 4.
- **Minor (audit): the zone-code bound was wrong.** Zone codes are validated up to the 64-bit maximum
  (`BigInteger`); lot ids stay 32-bit. Tests are in `test_request_bounds`, `test_id_over_max_is_422` and
  `test_large_zone_code_is_accepted`. This is ruling 5.
- **Rebase.** The branch is rebased onto `origin/main` `3501cb4` (#185 merged). Line anchors in `app/api.py` and
  `pyproject.toml` are refreshed. `test_access.py:273` is unchanged in position, and its sum now ends with
  `+ 1 + 1` for #185 and the semantic module.

**Raised and rejected:** none.

**Could not be checked:**

- byte equality between Docker and CI (the golden check settles it);
- visual bracket mirroring (a manual look in Verification step 2);
- live HTTP timing.
