# Dalila: website with zone map and conversation

- **Issue:** #32 ("Dalila: website with zone map and conversation")
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** `web/` only (no back-end change, no migration, no Python)
- **Plan item:** D1-09 · phase 1 · wave 2 (`docs/PLAN.md:122`)
- **Base:** `origin/main` @ `5bddd1ff` (2026-11-29); branch `issue-32-dalila-zone-map-conversation`
- **Date:** 2026-11-29

## Context

Dalila's guided conversation (`web/components/dalila/conversation.tsx`) ends with up to three lots ranked by
code, shown as cards. The platform already serves a zones-and-lots read API for a map (`GET /dalila/zones`,
`/dalila/zones/{zone_code}/lots`), but nothing in `web/` calls it, and the web app has no map at all. The
issue asks for a MapLibre map of zones and lots with their statuses beside the chat, in 8 languages with
right-to-left Arabic. Done when: the Arabizi request of the demo shows three ranked lots on the map.

The decision-maker's rulings (issue comment of 2026-11-29) are binding: build on the read API and on the
conversation as they are on `main`; MapLibre GL pinned to an exact version; no API key and no third-party tile
request by default (a locally bundled minimal style, an optional raster basemap by configuration, off by
default); statuses come from the API with a translated legend and are not shown by colour alone; the
conversation's ranked lots are highlighted (selection, fit to bounds, numbered markers 1..n) and never
re-ranked by the screen; 8 languages through next-intl with the layout mirrored in Arabic; web unit tests with
MapLibre mocked plus a scripted demo test; invented data only.

The repository is public: every fixture in this plan is invented and described by shape.

## Current state

Back end (unchanged by this plan):

- `platform/modules/dalila_tools/adapters/http.py:14`: `APIRouter(prefix="/dalila", tags=["dalila_map"])`;
  `GET /zones` → `ZoneMarkers` (`:29`), `GET /zones/{zone_code}` → `ZoneMap` (`:38`),
  `GET /zones/{zone_code}/lots` → `ZoneLots` (`:47`), `GET /lots/{lot_id}` → `LotDetail` (`:56`).
- `platform/app/access.py:35`: `DALILA_MAP_READERS = frozenset({"dalila_admin", "afi_agent"})`; `:67-70` gate
  the four routes. Errors: 404 `{"detail": {"reason": ...}}` (`zone_hidden`, `zone_unknown`, `zone_withheld`,
  `not_found`), 503 `data_not_imported` / `data_changed`, 422 on a non-integer id
  (`docs/plans/2026-11-28-issue-198-dalila-map-read-api.md`, decisions D2-D3).
- `platform/modules/dalila_tools/models.py:357` `MapShape{status, geometry: dict|None (GeoJSON, only when
  status == "ok"), sources}`; `:364` `ZoneMarker{code, name_fr, name_ar, centre: GeoPoint|None, centre_status,
  has_outline, sources}`; `:374` `ZoneMarkers{zones, data_version}`; `:385` `LotOnMap{lot_id, lot_number,
  state_code: int|None (raw, uninterpreted), code_meanings, footprint_status, footprints: list[MapShape] (0..n),
  sources}`; `:395` `ZoneLots{zone_code, lots, unmatched_footprints, data_version}`.
- `GeometryStatus = Literal["ok","invalid","missing","unparsable"]` and `GeoPoint{lon, lat}`
  (`platform/modules/dalila_data/contract.py:24,61`).
- The 198 plan, decision D6: a lot's "status" is its geometry status plus the raw `state_code`, whose meaning
  AFI has not documented; labelling it "free/sold" would be an invented fact. D7: a zone centre is AFI's stored
  location, never a computed centroid.
- `platform/modules/dalila_conversation/contract.py:86` `RankedLotView{rank>=1, lot_id>=1, zone_code: int|None,
  zone_name_fr, zone_name_ar, area, score, max_score}`: no coordinates, no status, no geometry. Up to
  `RANKED_TOP = 3` lots; outcomes `ranked`, `fewer_than_three`, `none_found`.
- Arabizi at the area step is converted by code (`platform/modules/dalila_conversation/service.py:37-52`);
  `platform/modules/dalila_conversation/tests/test_language.py:36` sends `"n7eb 5000 m2"` and reaches
  `step == "ranked"`.

Web:

- `web/package.json`: dependencies `@mdi/js`, `next ^16.4.6`, `next-intl ^4.16.2`, `react`, `react-dom`,
  `server-only`; dev `typescript`, `vitest ^4`, types. No map library, no DOM test environment.
- `web/vitest.config.ts`: `environment: "node"`, `include: ["tests/**/*.test.{ts,tsx}"]`, alias `@`, no setup
  file. Every `.tsx` test renders with `renderToStaticMarkup`, so effects never run
  (`web/tests/dalila-conversation-screen.test.tsx`, `web/tests/dalila-ranked-lots.test.tsx`).
- `web/lib/api.ts:1` is `server-only`; `apiGet<T>(path)` (`:25`) forwards the session cookie and throws
  `ApiUnavailable(message, status)`. The precedent for a page calling it with a graceful fallback is
  `web/app/[locale]/(dalila)/dalila/insights/page.tsx:22-33`.
- `web/app/[locale]/(dalila)/dalila/page.tsx`: a server component rendering a head section and
  `<Conversation locale={locale} />`. Its doc comment says "a public screen, no session needed", which is stale:
  `web/app/[locale]/(dalila)/layout.tsx` wraps it in `ConsoleShell area="dalila"`, which redirects without a
  session and checks `canOpen` (`web/components/console-shell.tsx:53-55`), and `web/lib/access.ts:23` grants the
  Dalila area to `dalila_admin` and `afi_agent`, the same roles as `DALILA_MAP_READERS`.
- `web/components/dalila/conversation.tsx`: ranked lots live only in `screen.reply.ranked`
  (`useState<ConversationState>`, applied at `:73`, `:85-92`, `:113`), rendered at `:151`; nothing exposes them
  to a sibling. `initialReply` is a test-only prop (`:31-35`). The request language is `locale === "ar" ? "ar" :
  "fr"` (`:95`).
- `web/lib/dalila-conversation.ts:277-302`: `RankedLot{rank, lot_id, zone_code: number|null, zone_name_fr,
  zone_name_ar, area: number|null, score: string, max_score: string}`; `Reply{..., step, ranked, ...}`.
- `web/components/dalila/ranked-lots.tsx`: cards with `data-lot`, exports `lotName(lot, locale)`.
- `web/components/rassed/zone-map.tsx` and `web/lib/zone-map.ts`: a CSS grid of governorate tiles, no map
  library, no GeoJSON ("Exact geography (GeoJSON) is a follow-up", `web/lib/zone-map.ts` header). Nothing to
  reuse beyond the idea of an accessible list beside the visual.
- i18n: `web/i18n/routing.ts` has `locales: ["fr", "ar"]`; `web/i18n/request.ts` imports
  `../messages/${resolved}.json` with no fallback merge; `web/messages/fr.json` and `ar.json` (1797 lines each);
  `web/lib/locale.ts:4` `direction()` is RTL for `ar` only; `web/lib/format.ts:4` `intlLocale()` maps `ar` to
  `ar-TN`, anything else to `fr-TN`; `web/components/locale-switcher.tsx:7` `NAMES: Record<locale, string>`;
  `web/proxy.ts:19` matcher `"/(fr|ar)/:path*"`, checked against `routing.locales` by `web/tests/proxy.test.ts`;
  `web/tests/i18n.test.ts:28` pins `["fr","ar"]` and checks full fr/ar key parity.
- The 8 Dalila languages are `LanguageCode = Literal["fr","ar","en","de","tr","aeb","arq","ayl"]`
  (`platform/modules/language/contract.py:21`): five written languages and three Maghrebi dialects (Tunisian,
  Algerian, Libyan), Arabizi being Tunisian in Latin script.
- 19 test files type a locale parameter as `AppLocale` and index `{fr, ar}` catalogues with it (list in U4a-U4d).
- `web/next.config.ts`: no CSP, no headers; `output: "standalone"`. No `NEXT_PUBLIC_*` anywhere; server env is
  read at run time (`web/lib/api.ts:18` `API_URL`).
- CI `.github/workflows/tests.yml`, job `web`: `npm ci`, `npm run typecheck`, `npm test`, `npm run build`.

**What does not exist**

- No map library, no map component, no GeoJSON conversion, no web types or client for the map routes.
- No lot point: `LotOnMap` carries footprint polygons only (0..n, geometry only when `ok`); zone centres can be
  `None`. No "free/sold" status: `state_code` is uninterpreted.
- No way for a sibling component to see the conversation's ranked lots.
- No split layout on the Dalila page.
- No DOM test environment (no jsdom, happy-dom or testing-library), no `vi.mock` of a browser library.
- No locale beyond `fr` and `ar` anywhere in `web/`; no message fallback.
- No basemap or tile configuration.
- Nothing raises `NotImplementedError`: every back-end piece this plan reads is implemented.

## Approach

**Web only.** The read API already gives everything the map needs; the join between a ranked lot and a map lot
is `(zone_code, lot_id)`, both integers on both sides. No back-end unit.

**Data flow.**

1. The page (server) fetches `GET /dalila/zones` with `apiGet`, validates the shape, and passes `zones`
   (or `null` when unavailable) and the basemap configuration to a client `DalilaWorkspace`.
2. `DalilaWorkspace` holds the ranked lots in state. `Conversation` gains an optional `onRankedChange`
   callback, called from an effect whenever its reply changes (with `[]` when there is no reply).
3. `DalilaMap` loads the lots of a zone through a server action `loadZoneLots(zoneCode)` (which calls
   `apiGet("/dalila/zones/{code}/lots")` with the visitor's session) for every distinct non-null `zone_code` of
   the ranked lots, and for a zone the visitor picks. Results are cached per zone for the mount; a failure is
   kept as a failure (no retry loop) and retried only when the visitor picks that zone again.
4. A pure function `buildMapView(...)` turns zones, cached zone lots and ranked lots into GeoJSON feature
   collections, numbered pins, accessible rows, legend entries and the bounds to fit. A thin engine adapter
   `mountMap(lib, ...)` drives MapLibre; MapLibre itself is loaded with a dynamic `import("maplibre-gl")` inside
   an effect, so server rendering and the node tests never touch WebGL.

**Rules this change guarantees, each with a test that fails if it is broken:**

- R1. *No third-party request by default.* With no basemap configured, the MapLibre style has no source, no
  `glyphs` and no `sprite`, and contains no `http` string; nothing calls `setRTLTextPlugin` or loads a remote
  resource. Tests: `dalila-map-style.test.ts::test_default_style_requests_nothing`,
  `dalila-map-engine.test.ts::test_mount_uses_given_style_and_no_remote_plugin`.
- R2. *The basemap is opt-in and validated.* A raster basemap is used only when `DALILA_MAP_BASEMAP_URL` is an
  `https:` URL containing `{z}`, `{x}` and `{y}` and `DALILA_MAP_BASEMAP_ATTRIBUTION` is non-empty; anything
  else gives no basemap. Test: `dalila-map-style.test.ts::test_parse_basemap_*`.
- R3. *Never re-ranked.* A pin's number is the API's `rank` field; rows keep the conversation's array order;
  nothing sorts by score. Test: `dalila-map-view.test.ts::test_pins_use_api_rank_not_score`.
- R4. *Never dropped silently.* Every ranked lot appears exactly once in the accessible ranked list, either
  placed (exact or approximate) or with a reason for not being on the map; every lot of a loaded zone appears in
  the data table, drawable or not. Test: `dalila-map-view.test.ts::test_every_ranked_lot_has_one_row`.
- R5. *No computed facts.* The screen shows `state_code` as a raw code labelled "meaning not documented by
  AFI", shows only AFI's stored zone centres, and the only geometry it derives is display placement (the
  bounding-box centre of a footprint for a pin, and the bounds to fit). Test:
  `dalila-map-legend.test.tsx::test_state_code_shown_raw_with_undocumented_note`.
- R6. *Not by colour alone.* Each status class has a distinct colour **and** a distinct line dash, a text label
  in the legend, and a text value in the data table; ranked lots carry their number. Tests:
  `dalila-map-style.test.ts::test_each_state_class_has_unique_colour_and_dash`,
  `dalila-map-legend.test.tsx::test_every_entry_has_text_label`.
- R7. *The map failing never breaks the conversation.* If `/dalila/zones` fails for any reason (an HTTP error, a
  network error, a malformed or truncated JSON body, a body read error, a body of the wrong shape), a zone's lots
  fail the same ways, or MapLibre cannot start (no WebGL), the map area shows a translated notice and the lists
  stay; the conversation is unaffected. The guard sits where the page and the server action fetch (`apiGet` is not
  changed for its other callers); only Next.js control-flow errors are rethrown (`unstable_rethrow` from
  `next/navigation`). Tests: `dalila-map.test.tsx::test_engine_failure_shows_notice_and_lists`,
  `dalila-workspace.test.tsx::test_zones_unavailable_keeps_conversation`,
  `dalila-workspace.test.tsx::test_page_truncated_json_gives_null_zones`,
  `dalila-map-actions.test.ts::test_truncated_json_is_unavailable`.
- R8. *The current view is drawn as soon as the engine is ready.* The engine is React state: the render effect
  depends on both the engine and the view, so a view computed before the dynamic import resolves, and ranked
  lots whose zone loaded during the import, are drawn when the engine arrives; the engine itself queues the last
  view until MapLibre's `load`. Tests: `dalila-map.test.tsx::test_view_before_import_resolves_is_drawn`,
  `dalila-map.test.tsx::test_lots_loaded_during_import_are_drawn`,
  `dalila-map-engine.test.ts::test_render_before_load_is_applied_on_load`.
- R9. *Pins never hide each other.* Pins at the same position (approximate pins sharing a zone centre, or exact
  pins sharing a footprint centre) are fanned out with fixed pixel offsets in rank order, so every rank stays
  visible. Tests: `dalila-map-view.test.ts::test_coincident_pins_fan_out_in_rank_order`,
  `dalila-map-engine.test.ts::test_marker_offsets_applied`.

**Placement of a ranked lot (display only).** If the lot is in its zone's loaded lots and has at least one `ok`
footprint whose coordinates are all drawable (finite, lon in [-180, 180], lat in [-85.0511, 85.0511], the
Web-Mercator limit: beyond it MapLibre's projection is singular), the pin sits at
the bounding-box centre of its first such footprint (exact). Else, if the zone has a stored centre, the pin sits
there flagged *approximate*. Else the lot is listed as not on the map with a reason: `no_zone` (null
`zone_code`), `zone_unavailable` (the zone's lots failed or were refused), `not_in_zone` (the lot id is not in
the zone's lots), `no_position` (no drawable footprint and no zone centre), or `loading`. Zone centres follow
the same coordinate rule. Pins whose positions are equal (to 1e-7 degrees) form a group; in rank order, member
`i` of a group of `n` gets the pixel offset `x = (i - (n - 1) / 2) * 32` (mirrored in RTL so rank 1 sits at the
inline start), `y = 0`; a lone pin gets `[0, 0]`. Out-of-range coordinates are flagged `out_of_range` and never
enter the bounds.

**Fit to bounds.** With pins: the bounds of the ranked lots' drawable footprints plus approximate pin positions.
Else with a picked zone whose lots are drawable: those lots. Else: all zone centres. Else: a constant default
view of Tunisia. The engine refits only when `fitKey` changes, so a visitor's pan is never undone by an
unrelated update.

**Statuses.** Lots of loaded zones are drawn with a style class derived from `state_code`: distinct non-null
codes sorted ascending get classes `c0`..`c4`, further codes share `other`, a null code is `none`. The legend
lists each class present with its text ("Code d'état 3", "Autres codes d'état", "Sans code d'état"), its lot
count, and the note that the meaning is undocumented. Lots without a drawable footprint are counted by footprint
status (`invalid`, `missing`, `unparsable`, `out_of_range`) and listed in the table.

**Languages.** Of the 8 languages, the five written ones become UI locales: `fr`, `ar`, `en`, `de`, `tr`
(`routing.locales` order: fr, ar, en, de, tr; default fr; only `ar` is RTL). French and Arabic stay full
catalogues. `en`, `de`, `tr` are partial catalogues covering the namespaces the Dalila area renders (`app`,
`areas`, `roles`, `signIn`, `shell`, `areaHints`, `dalilaNav`, `dalila`, `dalilaInsights`, `voice`); every other
key falls back to French through a deep merge in `i18n/request.ts`. The three dialects and Arabizi are
conversation input, already understood by code at the area step (the demo request), and are served by the
Arabic or French UI. Rejected: adding `aeb`, `arq`, `ayl` as UI locales, because UI chrome has no written
standard in those dialects and 60 branches in `web/app`, `web/components` and `web/lib` test `locale === "ar"` and treat every other locale as French, so an RTL dialect locale
would render French data names in an RTL page. The agent's own reply text stays French or Arabic as the
conversation module ships it (`ConverseRequest.language: Literal["fr","ar"]`); see Out of scope.

Server actions that forward the locale to the back end as a language (checked in `web/app` and `web/lib`): only
`web/app/[locale]/(rassed)/rassed/legal/actions.ts:42-46` forwards it verbatim, and `AskRequest.language` accepts
`fr`, `ar`, `en` only (`platform/modules/proc_legal_assistant/models.py:68`), so it must map `de` and `tr` (and any
locale it cannot send) to `fr` (U3b). The others already map to `fr`/`ar`: `dalila/actions.ts:35,61` (from the
form's `language`), `rassed/briefing/actions.ts:38`, `rassed/preparation/actions.ts:23`. The remaining actions use
the locale only to build redirect paths (`alerts`, `ao/[n]`, `ao/[n]/record-actions`, `prepare-actions`,
`projets`, `sign-in`), which is correct for every locale. The voice route handlers do not forward the locale.

**MapLibre specifics.** One exact `maplibre-gl` version, imported dynamically in the client effect, its CSS
imported from the map component. No symbol (text) layers, so no glyphs are needed: zone centres are a circle
layer, footprints a fill layer plus one line layer per style class (each with its own `line-dasharray`, filtered
by `styleClass`), ranked footprints an extra thick line layer, and the numbered pins are DOM `Marker` elements
carrying a translated `aria-label`. Map control strings come from next-intl through MapLibre's `locale` option;
controls sit top-right in LTR and top-left in RTL, attribution bottom-right / bottom-left.

**Layout.** `.dalila-workspace` is a two-column grid (conversation first in the DOM, map second) that becomes one
column under 960px; logical CSS properties only, so Arabic mirrors without extra rules.

## Shared definitions (verbatim; units must use these exact names)

### `web/lib/dalila-map-types.ts` (U2)

```ts
import type { RankedLot } from "@/lib/dalila-conversation";

export type GeometryStatus = "ok" | "invalid" | "missing" | "unparsable";
export const GEOMETRY_STATUSES: readonly GeometryStatus[] = ["ok", "invalid", "missing", "unparsable"];
export interface GeoPoint { lon: number; lat: number }
/** A GeoJSON geometry as the API serves it; only Polygon and MultiPolygon footprints are drawn. */
export interface ApiGeometry { type: string; coordinates?: unknown }
export interface MapShape { status: GeometryStatus; geometry: ApiGeometry | null; sources: unknown[] }
export interface ZoneMarker {
  code: number; name_fr: string | null; name_ar: string | null;
  centre: GeoPoint | null; centre_status: GeometryStatus; has_outline: boolean; sources: unknown[];
}
export interface ZoneMarkers { zones: ZoneMarker[]; data_version: unknown }
export interface LotOnMap {
  lot_id: number; lot_number: string | null; state_code: number | null; code_meanings: string;
  footprint_status: GeometryStatus; footprints: MapShape[]; sources: unknown[];
}
export interface ZoneLots { zone_code: number; lots: LotOnMap[]; unmatched_footprints: MapShape[]; data_version: unknown }

export type ZoneLotsResult = { ok: true; data: ZoneLots } | { ok: false; reason: "unavailable" | "not_found" | "invalid" };
/** `{ ok: null }` while loading. */
export type ZoneLotsState = ZoneLotsResult | { ok: null };

export type StyleClass = "c0" | "c1" | "c2" | "c3" | "c4" | "other" | "none";
export const STYLE_CLASSES: readonly StyleClass[] = ["c0", "c1", "c2", "c3", "c4", "other", "none"];
export type DrawStatus = GeometryStatus | "out_of_range";
export type NotOnMapReason = "no_zone" | "zone_unavailable" | "not_in_zone" | "no_position" | "loading";
/** [[west, south], [east, north]] */
export type Bounds = [[number, number], [number, number]];

export interface Feature<G, P> { type: "Feature"; geometry: G; properties: P }
export interface FeatureCollection<G, P> { type: "FeatureCollection"; features: Feature<G, P>[] }
export interface PointGeometry { type: "Point"; coordinates: [number, number] }
export interface AreaGeometry { type: "Polygon" | "MultiPolygon"; coordinates: unknown }
export interface ZoneProps { code: number; selected: boolean }
/** `rank` is 0 for a lot the conversation did not rank (MapLibre filters handle 0 better than null). */
export interface LotProps { lot_id: number; zone_code: number; styleClass: StyleClass; rank: number }

/** `offset` is the marker's pixel offset [x, y] that fans out pins sharing a position (see Approach). */
export interface RankPin {
  rank: number; lot_id: number; zone_code: number; position: GeoPoint; approximate: boolean; offset: [number, number];
}
/** Web-Mercator latitude limit: a coordinate beyond it is not drawable. */
export const MAX_MERCATOR_LAT = 85.0511;
export interface RankRow {
  rank: number; lot_id: number; zone_code: number | null; zone_name: string | null;
  placed: boolean; approximate: boolean; reason: NotOnMapReason | null;
}
export interface LotRow {
  lot_id: number; lot_number: string | null; zone_code: number; zone_name: string | null;
  state_code: number | null; styleClass: StyleClass; status: DrawStatus; rank: number | null;
}
export interface LegendEntry { styleClass: StyleClass; code: number | null; count: number }
export interface ZoneRow { code: number; name: string | null; placed: boolean; lots: ZoneLotsState | null }

export interface MapView {
  zones: FeatureCollection<PointGeometry, ZoneProps>;
  lots: FeatureCollection<AreaGeometry, LotProps>;
  pins: RankPin[];
  ranked: RankRow[];
  lotRows: LotRow[];
  zoneRows: ZoneRow[];
  legend: LegendEntry[];
  zonesNotPlaced: number;
  hasApproximate: boolean;
  fitBounds: Bounds | null;
  fitKey: string;
}

export interface BasemapConfig { url: string; attribution: string }

export type { RankedLot };

export function isZoneMarkers(value: unknown): value is ZoneMarkers; // implemented in U2
export function isZoneLots(value: unknown): value is ZoneLots;       // implemented in U2
```

### Status palette (`web/lib/dalila-map-style.ts`, U2; the CSS in U8 uses the same values)

| Class | Colour | Line dash (MapLibre units) |
| --- | --- | --- |
| `c0` | `#17598b` | solid (none) |
| `c1` | `#ce651b` | `[4, 2]` |
| `c2` | `#008d36` | `[1, 1.5]` |
| `c3` | `#2c89aa` | `[6, 2, 1, 2]` |
| `c4` | `#6b4f2a` | `[3, 1, 1, 1]` |
| `other` | `#5f6b7a` | `[1, 3]` |
| `none` | `#9aa5b1` | `[0.5, 2]` |

Fill opacity 0.35, line width 2. Ranked outline `#0f4268`, width 4. Zone circle fill `#04b4e3`, stroke
`#0f4268`, radius 7 (9 when selected). Background `#eef2f6`. `TUNISIA_BOUNDS: Bounds = [[7.4, 30.1], [11.7, 37.6]]`.
Source ids `dalila-zones`, `dalila-lots`; layer ids `dalila-background`, `dalila-basemap`, `dalila-zones-circle`,
`dalila-lots-fill`, `dalila-lots-line-<class>`, `dalila-lots-ranked`.

### CSS class names (U8 writes them; U10, U14, U15, U16 use them)

`.dalila-workspace`, `.dalila-workspace-chat`, `.dalila-workspace-map`, `.dalila-map`, `.dalila-map-canvas`,
`.dalila-map-notice`, `.dalila-map-legend`, `.dalila-legend-item`, `.dalila-legend-swatch` with
`[data-style="c0".."none"]`, `.dalila-legend-swatch-zone`, `.dalila-legend-swatch-ranked`,
`.dalila-legend-swatch-approximate`, `.dalila-map-ranked`, `.dalila-map-zones`, `.dalila-map-data`,
`.dalila-rank-marker` with `[data-approximate="true"]`.

### Message keys `dalila.map` (French text; U5 adds fr, U6 ar, U7a-c translate)

```json
"map": {
  "title": "Carte des zones et des lots",
  "label": "Carte interactive des zones et des lots",
  "unavailable": "La carte ne peut pas s’afficher pour le moment. La conversation et les listes restent utilisables.",
  "zonesTitle": "Zones",
  "zonesUnavailable": "La liste des zones n’est pas disponible pour le moment.",
  "zoneName": "Zone {code}",
  "showZoneLots": "Afficher les lots de {zone}",
  "zonesNotPlaced": "{count, plural, one {# zone sans position enregistrée par l’AFI} other {# zones sans position enregistrée par l’AFI}}",
  "loadingLots": "Chargement des lots de {zone}…",
  "zoneLotsUnavailable": "Les lots de {zone} ne sont pas disponibles.",
  "legendTitle": "Légende",
  "legendNote": "Le code d’état est celui enregistré par l’AFI ; sa signification n’est pas documentée.",
  "stateCode": "Code d’état {code}",
  "stateOther": "Autres codes d’état",
  "stateNone": "Sans code d’état",
  "legendCount": "{count, plural, one {# lot} other {# lots}}",
  "legendZone": "Zone (position enregistrée par l’AFI)",
  "legendRanked": "Lot classé par Dalila : le numéro est son rang",
  "legendApproximate": "Position approchée : centre de la zone",
  "rankedTitle": "Lots classés sur la carte",
  "rankedEmpty": "Les lots classés par la conversation apparaîtront ici et sur la carte.",
  "rankedItem": "Rang {rank} : lot {lot}",
  "rankMarker": "Lot classé au rang {rank} : lot {lot}",
  "approximate": "position approchée (centre de la zone)",
  "notOnMap": {
    "no_zone": "zone non indiquée : pas sur la carte",
    "zone_unavailable": "zone indisponible : pas sur la carte",
    "not_in_zone": "absent des lots de la zone : pas sur la carte",
    "no_position": "aucune position enregistrée : pas sur la carte",
    "loading": "chargement…"
  },
  "footprintStatus": {
    "ok": "Tracé disponible",
    "invalid": "Tracé invalide",
    "missing": "Tracé absent",
    "unparsable": "Tracé illisible",
    "out_of_range": "Coordonnées hors plage"
  },
  "notDrawnTitle": "{count, plural, one {# lot sans tracé sur la carte} other {# lots sans tracé sur la carte}}",
  "dataTitle": "Voir les lots en tableau",
  "columns": { "zone": "Zone", "lot": "Lot", "state": "Code d’état", "footprint": "Tracé", "rank": "Rang" },
  "notRanked": "—",
  "controls": {
    "zoomIn": "Zoom avant",
    "zoomOut": "Zoom arrière",
    "resetBearing": "Réorienter vers le nord",
    "toggleAttribution": "Afficher les crédits de la carte"
  }
}
```

It sits beside `conversation` inside the existing `dalila` object, so `useTranslations("dalila.map")` reads it.
Placeholders (`{code}`, `{zone}`, `{count}`, `{rank}`, `{lot}`) must be kept verbatim in every language; Arabic
plurals use the full ICU set (`zero`, `one`, `two`, `few`, `many`, `other`).

## Work units

Every web command runs from `web/`. The dispatching session runs `npm ci` before wave 1 and again after wave 1
(U1 changes the lockfile). No unit installs packages into `node_modules`, creates an environment or starts a
service. No issue number goes into code or comments. If `npm run typecheck` reports an error in a file a unit
does not list, the unit stops and reports it instead of editing that file.

### U1: Pin maplibre-gl and happy-dom

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/package.json`, `web/package-lock.json`.
- **Change:** add `maplibre-gl` to `dependencies` and `happy-dom` to `devDependencies`, each at an **exact**
  version (no caret, no tilde): the latest stable release published at least two weeks before today
  (`npm view <pkg> time --json` to check the date). `maplibre-gl` must be a 5.x release. Update the lockfile
  with `npm install --package-lock-only --save-exact --ignore-scripts maplibre-gl@<v>` and the same with
  `--save-dev` for `happy-dom@<v>`; this writes the lockfile only. Do not touch any other field. Respect the
  existing `web/.npmrc` (`legacy-peer-deps=true`).
- **Tests:** none of its own; the gate is that `npm ci` succeeds from the new lockfile (run by the dispatcher)
  and `grep -E '"(maplibre-gl|happy-dom)": "[0-9]' package.json` shows both exact.
- **Done when:** both entries are exact in `package.json`, both resolve in `package-lock.json`, nothing else in
  `package.json` changed.

### U2: Map API types, validators and the style builder

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/lib/dalila-map-types.ts` (new), `web/lib/dalila-map-style.ts` (new),
  `web/tests/dalila-map-types.test.ts` (new), `web/tests/dalila-map-style.test.ts` (new).
- **Change:**
  - `dalila-map-types.ts`: exactly the shared definitions above. `isZoneMarkers` checks an object with a
    `zones` array whose items have an integer `code`, `centre` null or `{lon: number, lat: number}`,
    `centre_status` in `GEOMETRY_STATUSES`, boolean `has_outline`, `name_fr`/`name_ar` string or null.
    `isZoneLots` checks an integer `zone_code`, a `lots` array whose items have integer `lot_id`, `state_code`
    integer or null, `lot_number` string or null, `footprint_status` in `GEOMETRY_STATUSES`, and a `footprints`
    array of `{status, geometry: object|null}`; `unmatched_footprints` an array. Extra fields are allowed (the
    API may grow). No `any`.
  - `dalila-map-style.ts`: `STATE_STYLES: Record<StyleClass, {colour: string; dash: number[] | null}>`, the
    ranked, zone and background constants, `TUNISIA_BOUNDS`, the source and layer id constants (all from the
    palette table above); `export interface MapStyle { version: 8; sources: Record<string, unknown>; layers:
    Array<Record<string, unknown>> }`; `buildStyle(basemap: BasemapConfig | null): MapStyle` returning a
    background layer only when `basemap` is null, and a raster source `dalila-basemap` (`tiles: [url]`,
    `tileSize: 256`, `attribution`) plus a `dalila-basemap` raster layer above the background otherwise; never a
    `glyphs` or `sprite` key. `parseBasemap(env: Record<string, string | undefined>): BasemapConfig | null`
    reading `DALILA_MAP_BASEMAP_URL` and `DALILA_MAP_BASEMAP_ATTRIBUTION` as rule R2 says (trimmed; URL must
    parse with `new URL` after replacing the placeholders, protocol `https:`; attribution 1 to 300 characters).
    `styleClassFor(code: number | null, codesPresent: readonly (number | null)[]): StyleClass` implementing the
    class rule of the Approach (distinct non-null codes ascending, first five get `c0`..`c4`, others `other`,
    null `none`).
- **Tests:** `dalila-map-types.test.ts`: `test_valid_zone_markers_accepted`, `test_zone_marker_with_null_centre_accepted`,
  `test_wrong_status_rejected`, `test_non_integer_code_rejected`, `test_valid_zone_lots_accepted`,
  `test_lot_without_footprints_accepted`, `test_extra_fields_allowed`, `test_non_object_rejected` (null, array,
  string). `dalila-map-style.test.ts`: `test_default_style_requests_nothing` (no sources, no `glyphs`, no
  `sprite`, `JSON.stringify` has no `http`), `test_basemap_style_adds_raster_source`,
  `test_parse_basemap_accepts_https_template`, `test_parse_basemap_rejects_http`,
  `test_parse_basemap_rejects_missing_placeholder` (each of `{z}`, `{x}`, `{y}` missing),
  `test_parse_basemap_requires_attribution` (unset, whitespace only, 301 characters),
  `test_parse_basemap_unset_gives_null`, `test_each_state_class_has_unique_colour_and_dash`,
  `test_style_class_boundaries` (no code; exactly five distinct codes all `c0`..`c4`; six distinct codes, the
  largest is `other`; null is `none`; duplicates do not consume a class; negative and zero codes sort
  numerically, not as strings: codes 10 and 9 give 9 → `c0`).
- **Done when:** `npx vitest run tests/dalila-map-types.test.ts tests/dalila-map-style.test.ts` is green and
  `npm run typecheck` reports nothing in these files.

### U3a: Five UI locales with French fallback

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/i18n/routing.ts`, `web/i18n/messages.ts` (new), `web/i18n/request.ts`, `web/tests/i18n.test.ts`,
  `web/tests/i18n-messages.test.ts` (new).
- **Change:**
  - `routing.ts`: `locales: ["fr", "ar", "en", "de", "tr"]`, default `fr`, `localePrefix: "always"` unchanged.
  - `messages.ts`: `export const FULL_LOCALES = ["fr", "ar"] as const;`
    `export const PARTIAL_NAMESPACES = ["app", "areas", "roles", "signIn", "shell", "areaHints", "dalilaNav",
    "dalila", "dalilaInsights", "voice"] as const;` and `mergeMessages(base, own)`: a deep merge returning a new
    object where every leaf of `own` overrides `base`, nested objects merge recursively, and neither input is
    mutated; a leaf in `own` whose `base` counterpart is an object (or the reverse) keeps `base`.
  - `request.ts`: for `fr` and `ar` load the file as today; for any other locale load `fr.json` and the locale's
    file and return `mergeMessages(fr, own)`.
  - `i18n.test.ts`: the pinned list becomes `["fr", "ar", "en", "de", "tr"]`; add `direction` is `ltr` for
    `en`, `de`, `tr`. The fr/ar full-parity test stays as it is.
  - `lib/locale.ts` is not changed (only `ar` is RTL among the five).
- **Tests:** `i18n-messages.test.ts`: `test_merge_overrides_leaf`, `test_merge_keeps_missing_from_base`,
  `test_merge_is_deep` (a nested key two levels down), `test_merge_does_not_mutate_inputs`,
  `test_merge_type_clash_keeps_base`.
- **Done when:** `npx vitest run tests/i18n.test.ts tests/i18n-messages.test.ts` is green. `npm run typecheck`
  can only pass once U4a-d have landed too (same wave); the gate after wave 1 checks it.

### U3b: Locale edges: formats, switcher, proxy, legal language

- **Module:** `web/`
- **Depends on:** U3a (its tests iterate the widened `routing.locales`)
- **Files:** `web/lib/format.ts`, `web/components/locale-switcher.tsx`, `web/proxy.ts`,
  `web/app/[locale]/(rassed)/rassed/legal/actions.ts`, `web/tests/locale-edges.test.ts` (new),
  `web/tests/legal-language.test.ts` (new).
- **Change:**
  - `format.ts`: `intlLocale` returns `ar-TN`, `fr-TN`, `en-TN`, `de-TN`, `tr-TN` for the five locales.
  - `locale-switcher.tsx`: `NAMES` gains `en: "English"`, `de: "Deutsch"`, `tr: "Türkçe"`.
  - `proxy.ts`: matcher `"/(fr|ar|en|de|tr)/:path*"`.
  - `legal/actions.ts`: the `language` sent to `/assistant/ask` is `ar` for `ar`, `en` for `en`, and `fr` for
    every other locale (`de`, `tr`, unknown), because `AskRequest.language` accepts only `fr`, `ar`, `en`. Export
    nothing new beyond what the test needs (a small exported `legalLanguage(locale: string): "fr" | "ar" | "en"`
    is fine). The locale used elsewhere in the action is unchanged.
- **Tests:** `locale-edges.test.ts`: `test_intl_locale_for_each_locale` (all five), `test_switcher_names_every_locale`
  (every `routing.locales` entry has a non-empty name), `tests/proxy.test.ts` (unchanged) passes.
  `legal-language.test.ts` (mocks as in `tests/assistant-conversation.test.ts:87`): `test_de_and_tr_send_fr`,
  `test_en_sends_en`, `test_ar_sends_ar`, `test_unknown_locale_sends_fr` — each asserts the `language` field of the
  mocked `apiPost` body.
- **Done when:** `npx vitest run tests/locale-edges.test.ts tests/legal-language.test.ts tests/proxy.test.ts
  tests/assistant-conversation.test.ts` is green.

### U4a-U4d: Narrow test locales to French and Arabic

Four units with the same recipe and disjoint files, run in parallel.

- **Module:** `web/` (tests only)
- **Depends on:** none
- **Files:**
  - U4a: `web/tests/penalty-chart.test.tsx`, `web/tests/phase-two-render.tsx`, `web/tests/phase-two-view.test.tsx`,
    `web/tests/signed-chart.test.tsx`, `web/tests/ledger.test.tsx`.
  - U4b: `web/tests/budget-chart.test.tsx`, `web/tests/plan-gap-chart.test.tsx`, `web/tests/durations-chart.test.tsx`,
    `web/tests/committee-load-chart.test.tsx`, `web/tests/zone-map-chart.test.tsx`.
  - U4c: `web/tests/briefing-form.test.tsx`, `web/tests/briefing-reply.test.tsx`, `web/tests/watch-blocking.test.ts`,
    `web/tests/watchlist.test.tsx`, `web/tests/offer-timeline.test.tsx`.
  - U4d: `web/tests/dalila-insights.test.tsx`, `web/tests/dalila-conversation-screen.test.tsx`,
    `web/tests/dalila-ranked-lots.test.tsx`, `web/tests/dashboard-messages.test.ts`.
- **Change:** in each file replace every `AppLocale` type annotation with the literal type `"fr" | "ar"` (a
  local `type TestLocale = "fr" | "ar";` where it is used more than once) and drop the `AppLocale` import when
  it becomes unused. No assertion, fixture or behaviour changes. This keeps these fr/ar-only tests type-correct
  once U3a widens `AppLocale` to five locales; the narrowing is valid before U3a too. If a file imports a helper
  from another unit's file (for example `phase-two-render.tsx`), only the unit owning that helper edits it.
- **Tests:** the files themselves, unchanged in behaviour.
- **Done when:** `npx vitest run` on the unit's files is green and `git diff --stat` shows only type-annotation and
  import lines changed in them.

### U5: French map messages

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/messages/fr.json`.
- **Change:** add the `dalila.map` object of "Shared definitions", verbatim, after `dalila.conversation`.
- **Tests:** covered by `tests/i18n.test.ts` (fr/ar parity, after U6) and U11.
- **Done when:** `node -e 'if (!require("./messages/fr.json").dalila.map.controls.zoomIn) process.exit(1)'` exits 0
  (the JSON parses and the new object is in place).

### U6: Arabic map messages

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/messages/ar.json`.
- **Change:** add `dalila.map` with exactly the keys of "Shared definitions", in Modern Standard Arabic, written
  for right-to-left reading; same placeholders; Arabic ICU plural categories for the three plural keys.
- **Tests:** `tests/i18n.test.ts` fr/ar parity (after U5); U11.
- **Done when:** valid JSON and the key set of `ar.dalila.map` equals the spec's.

### U7a: English catalogue · U7b: German catalogue · U7c: Turkish catalogue

Three units with the same shape, run in parallel in wave 2, so that `fr.json` and `ar.json` (edited by U5 and
U6 in wave 1) are committed and stable while they are read. Nothing edits them in wave 2.

- **Module:** `web/`
- **Depends on:** U5, U6 (read their committed result)
- **Files:** U7a `web/messages/en.json` (new); U7b `web/messages/de.json` (new); U7c `web/messages/tr.json`
  (new). Each unit touches only its own file.
- **Change:** a JSON object holding exactly the namespaces of `PARTIAL_NAMESPACES` (`app`, `areas`, `roles`,
  `signIn`, `shell`, `areaHints`, `dalilaNav`, `dalila`, `dalilaInsights`, `voice`), with the same key tree as
  `web/messages/fr.json` for those namespaces, plus `dalila.map` from "Shared definitions", translated into the
  unit's language. Read `fr.json` (and `ar.json` for meaning) only; never edit them. Keep every ICU placeholder
  and plural structure; keep product names (Dalila, Rassed, AFI) and codes untranslated; keep the caution
  sentences' meaning exact (for example that the state code's meaning is undocumented and that a person at AFI
  decides). No other namespace: the rest falls back to French.
- **Tests:** U11 checks coverage and placeholders.
- **Done when:** the file is valid JSON and its top-level keys are exactly the ten namespaces.

### U8: Workspace and map styles

- **Module:** `web/`
- **Depends on:** U2 (its test reads `STATE_STYLES`)
- **Files:** `web/components/dalila/dalila-map.css` (new), `web/tests/dalila-map-css.test.ts` (new).
- **Change:** styles for the class names of "Shared definitions": a two-column grid on `.dalila-workspace`
  (`minmax(0, 1fr) minmax(0, 1fr)`, gap from existing spacing), one column under `960px`; `.dalila-map-canvas`
  `min-block-size: 420px` (320px on one column) with a border and radius from the theme variables
  (`--plot-line`, `--radius-control`); legend swatches as small boxes whose border uses each class colour with a
  border style approximating its dash (`solid`, `dashed`, `dotted`, `double`, `groove`...) and a translucent
  fill; `.dalila-rank-marker` a round 28px badge (`#0f4268` background, white bold number, 2px white ring),
  `[data-approximate="true"]` with a dashed ring; focus-visible outlines with `--ochre`; a
  `@media (forced-colors: active)` block keeping swatch borders visible; `@media (prefers-reduced-motion:
  reduce)` drops transitions. Logical properties only: no `left`, `right`, `margin-left`, `margin-right`,
  `padding-left`, `padding-right`, `text-align: left|right`.
- **Tests:** `dalila-map-css.test.ts` reads the file as text: `test_every_style_class_has_a_swatch_rule`
  (`[data-style="<class>"]` present for all `STYLE_CLASSES`, each containing its `STATE_STYLES` colour,
  case-insensitive), `test_no_physical_direction_properties`, `test_single_column_breakpoint_exists`.
- **Done when:** `npx vitest run tests/dalila-map-css.test.ts` is green.

### U9: Map view model (pure)

- **Module:** `web/`
- **Depends on:** U2
- **Files:** `web/lib/dalila-map-view.ts` (new), `web/tests/dalila-map-view.test.ts` (new).
- **Change:** `buildMapView(input: { zones: ZoneMarker[] | null; zoneLots: ReadonlyMap<number, ZoneLotsState>;
  ranked: readonly RankedLot[]; selectedZone: number | null; locale: AppLocale }): MapView` implementing the
  Approach's placement, fit and status rules, plus exported helpers `drawable(shape: MapShape): DrawStatus`
  (`ok` only when the status is `ok`, the geometry is `Polygon` or `MultiPolygon` with well-formed rings, and
  every position is finite with lon in [-180, 180] and lat in [-`MAX_MERCATOR_LAT`, `MAX_MERCATOR_LAT`];
  `out_of_range` when a position is outside those ranges; the API status
  otherwise; a malformed `ok` geometry counts as `invalid`), `boundsOf(geometries, points): Bounds | null`, and
  `zoneName(marker | undefined, locale)` (`name_ar` for `ar`, `name_fr` otherwise, the other name when that one
  is null, else null). Details:
  - `zones` features: one Point per zone with a non-null centre in range (same coordinate rule); `zonesNotPlaced`
    counts the others;
    `selected` true for `selectedZone`.
  - `lots` features: one feature per drawable footprint of each lot of each `ok` zone in `zoneLots`, with
    `styleClass` from `styleClassFor(state_code, all state codes of all loaded lots)` and `rank` the ranked lot's
    `rank` when `(zone_code, lot_id)` matches a ranked lot, else 0. `unmatched_footprints` are not drawn (D5 of
    the read API: never attached to a lot).
  - `lotRows`: one per lot of each `ok` zone, zone order then API lot order; `status` is `ok` when at least one
    footprint is drawable, else the first non-`ok` draw status of its footprints, else the lot's
    `footprint_status`.
  - `ranked`: one `RankRow` per ranked lot in the conversation's array order; `pins` for placed ones, each with
    the fan-out `offset` of the Approach (groups by position rounded to 1e-7 degrees, members in ascending
    `rank`, x mirrored when `direction(locale)` is `rtl`).
  - `legend`: one entry per style class present among `lotRows`, in `STYLE_CLASSES` order, `code` set for
    `c0`..`c4` and null for `other`/`none`, `count` the number of lots.
  - `zoneRows`: one per zone of `zones` in API order with its cached state.
  - `fitKey`: `"ranked:" + pins.map(p => p.lot_id + (p.approximate ? "~" : "")).join(",")` when there are pins;
    `"zone:<code>:<n drawable lots>"` for a picked zone; `"zones:<n placed zones>"`; `"default"` otherwise.
  - Pure: no React, no MapLibre, no I/O, no sorting by score.
- **Tests:** (invented coordinates around lon 10, lat 36) `test_three_ranked_lots_give_three_exact_pins`,
  `test_pins_use_api_rank_not_score` (ranks 1, 2, 3 delivered with non-monotonic scores: rows keep array order,
  pin numbers equal `rank`), `test_every_ranked_lot_has_one_row` (mix of placed, approximate and each
  `NotOnMapReason`), `test_null_zone_code_is_no_zone`, `test_failed_zone_is_zone_unavailable` (each failure
  reason), `test_loading_zone_is_loading`, `test_lot_missing_from_zone_is_not_in_zone`,
  `test_no_footprint_falls_back_to_zone_centre_approximate`, `test_no_footprint_no_centre_is_no_position`,
  `test_lot_with_two_footprints_draws_both_pins_first`, `test_out_of_range_coordinates_not_drawn`
  (lon 181, NaN, Infinity), `test_mercator_latitude_limit` (lat 85.0511 and -85.0511 drawable; 85.0512 and
  -85.0512 `out_of_range` and absent from the bounds; a zone centre at 85.0512 not placed),
  `test_malformed_ok_geometry_is_invalid`,
  `test_coincident_pins_fan_out_in_rank_order` (three footprint-less ranked lots in one zone with a centre:
  three approximate pins, offsets `[-32, 0]`, `[0, 0]`, `[32, 0]` for ranks 1, 2, 3 in LTR and mirrored in RTL;
  a lone pin has `[0, 0]`; two exact pins sharing a footprint centre also fan out),
  `test_unmatched_footprints_not_drawn`, `test_fit_bounds_cover_ranked_lots`,
  `test_fit_single_point_gives_degenerate_bounds` (west == east), `test_fit_falls_back_to_zone_then_zones_then_null`,
  `test_fit_key_changes_only_with_placement`, `test_zone_name_by_locale_with_fallback` (ar, fr, en; null names),
  `test_zones_null_gives_no_zone_features`, `test_legend_counts_by_class`, `test_empty_inputs_give_empty_view`.
- **Done when:** `npx vitest run tests/dalila-map-view.test.ts` is green.

### U10: MapLibre engine adapter and fake

- **Module:** `web/`
- **Depends on:** U1 (types of `maplibre-gl`; `npm ci` after wave 1), U2
- **Files:** `web/components/dalila/map-engine.ts` (new), `web/tests/fake-maplibre.ts` (new),
  `web/tests/dalila-map-engine.test.ts` (new).
- **Change:**
  - `map-engine.ts` (no React): `type MapLib = typeof import("maplibre-gl")`;
    `interface MapLabels { mapLabel: string; zoomIn: string; zoomOut: string; resetBearing: string;
    toggleAttribution: string; rankMarker: (pin: RankPin) => string }`;
    `interface MapEngine { render(view: MapView): void; destroy(): void }`;
    `mountMap(lib: MapLib, container: HTMLElement, opts: { style: MapStyle; dir: "ltr" | "rtl"; labels:
    MapLabels; onZoneClick: (code: number) => void }): MapEngine`. It creates `new lib.Map({ container, style,
    bounds: TUNISIA_BOUNDS, attributionControl: false, locale: { "NavigationControl.ZoomIn": ..., 
    "NavigationControl.ZoomOut": ..., "NavigationControl.ResetBearing": ...,
    "AttributionControl.ToggleAttribution": ... } })` (cast the style to `StyleSpecification`), adds
    `NavigationControl` at `top-right` (LTR) or `top-left` (RTL) and a compact `AttributionControl` at
    `bottom-right` / `bottom-left`, sets the canvas container's `aria-label` to `labels.mapLabel`. On `load` it
    adds the two GeoJSON sources and the layers listed under the palette (fill colour by a `match` on
    `styleClass`; one line layer per class filtered on `styleClass` with its `line-dasharray`; the ranked layer
    filtered on `rank > 0`; the zone circle radius by `selected`), registers a click handler on
    `dalila-zones-circle` calling `onZoneClick(code)`, then applies the last view passed to `render`.
    `render(view)`: before `load`, remember it; after, `setData` both sources, replace the markers (remove old
    ones; for each pin create a `div.dalila-rank-marker` with `data-rank`, `data-lot`, `data-approximate`,
    `role="img"`, `aria-label` from `labels.rankMarker(pin)`, text the rank, and `new lib.Marker({ element,
    offset: pin.offset }).setLngLat([lon, lat]).addTo(map)`), and call `fitBounds(view.fitBounds ?? TUNISIA_BOUNDS, { padding: 48,
    maxZoom: 16 })` only when `view.fitKey` differs from the last fitted key. `destroy()` removes markers and
    calls `map.remove()`. Never calls `setRTLTextPlugin`, `addProtocol` or any network API.
  - `fake-maplibre.ts`: `createFakeMaplibre()` returning `{ lib, maps, markers }` where `lib` has `Map`,
    `Marker`, `NavigationControl`, `AttributionControl` classes recording constructor options and calls
    (`addControl(control, position)`, `addSource`, `getSource(id).setData(data)`, `addLayer`, `on(event,
    layerOrFn, fn?)`, `fitBounds(bounds, options)`, `remove()`), a `fire(event, payload?)` helper on each fake map,
    and a `setRTLTextPlugin` spy that must never be called. Reused read-only by U15 and U17.
- **Tests:** `dalila-map-engine.test.ts`, annotated `// @vitest-environment happy-dom` (containers and marker
  elements are DOM nodes): `test_mount_uses_given_style_and_no_remote_plugin`,
  `test_controls_top_right_in_ltr_top_left_in_rtl`, `test_control_strings_from_labels`,
  `test_render_before_load_is_applied_on_load`, `test_render_sets_sources_and_layers_once`,
  `test_three_pins_give_three_numbered_markers` (text `1`, `2`, `3`, `aria-label` from labels),
  `test_rerender_replaces_markers` (3 pins then 1 pin: the three old markers are removed and one new marker is
  added), `test_marker_offsets_applied` (each marker's `offset` equals its pin's), `test_fit_only_when_fit_key_changes`,
  `test_null_bounds_fit_default_view`, `test_zone_click_reports_code`, `test_destroy_removes_map_and_markers`,
  `test_one_line_layer_per_style_class_with_its_dash`.
- **Done when:** `npx vitest run tests/dalila-map-engine.test.ts` is green; typecheck clean for these files.

### U11: Locale catalogue coverage test

- **Module:** `web/` (tests only)
- **Depends on:** U3a, U5, U6, U7a, U7b, U7c
- **Files:** `web/tests/dalila-locales.test.ts` (new).
- **Change / Tests:** for each of `en`, `de`, `tr`: `test_<locale>_has_exactly_the_partial_namespaces`;
  `test_<locale>_covers_every_french_key` (every leaf of `fr` under `PARTIAL_NAMESPACES` exists and is a
  non-empty string); `test_<locale>_has_no_unknown_key` (no leaf absent from `fr`);
  `test_<locale>_keeps_placeholders` (the set of `{name}` arguments, ICU plural/select argument names included,
  equals French's for each key); `test_<locale>_merged_catalogue_has_every_french_key` (via `mergeMessages`).
  Plus `test_ar_map_keeps_placeholders` and `test_fr_map_matches_spec_keys` (the `dalila.map` key list of this
  plan, written in the test as a literal array).
- **Done when:** `npx vitest run tests/dalila-locales.test.ts` is green.

### U12: Server action for a zone's lots

- **Module:** `web/`
- **Depends on:** U2
- **Files:** `web/app/[locale]/(dalila)/dalila/map-actions.ts` (new), `web/tests/dalila-map-actions.test.ts` (new).
- **Change:** `"use server"`; `export async function loadZoneLots(zoneCode: number): Promise<ZoneLotsResult>`:
  reject anything that is not a safe integer >= 1 with `{ok: false, reason: "invalid"}` without calling the API;
  else `apiGet<unknown>(\`/dalila/zones/${zoneCode}/lots\`)`; a body failing `isZoneLots` or whose `zone_code`
  differs from the request → `invalid`; `ApiUnavailable` with status 404 → `not_found`; any other
  `ApiUnavailable` (401, 403, 503, network) → `unavailable`; any other error (a `SyntaxError` from a malformed
  or truncated JSON body, a body read error) → `unavailable`, after `unstable_rethrow(error)` from
  `next/navigation` so Next.js control-flow errors still propagate. It returns the parsed data unchanged on
  success. No logging of bodies.
- **Tests:** mock `server-only`, `next/headers` and `@/lib/api` (keep the real `ApiUnavailable` through
  `importOriginal`) as `tests/assistant-conversation.test.ts` does: `test_valid_code_returns_lots`,
  `test_invalid_codes_never_call_api` (0, -1, 1.5, NaN, `Number.MAX_SAFE_INTEGER + 1`),
  `test_not_found_maps_404`, `test_unavailable_maps_401_403_503_and_network`,
  `test_malformed_body_is_invalid`, `test_mismatched_zone_code_is_invalid`, `test_path_uses_code`,
  `test_truncated_json_is_unavailable` (the mocked `apiGet` rejects with a `SyntaxError`),
  `test_body_read_error_is_unavailable` (rejects with a `TypeError`).
- **Done when:** `npx vitest run tests/dalila-map-actions.test.ts` is green.

### U13: Conversation exposes its ranked lots

- **Module:** `web/`
- **Depends on:** U1 (happy-dom; `npm ci` after wave 1)
- **Files:** `web/components/dalila/conversation.tsx`, `web/tests/dalila-conversation-ranked.test.tsx` (new).
- **Change:** add an optional prop `onRankedChange?: (ranked: RankedLot[]) => void` and one effect
  `useEffect(() => { onRankedChange?.(screen.reply?.ranked ?? []); }, [screen.reply, onRankedChange]);`. Nothing
  else changes (no layout, no text, no request change). Import `RankedLot` as a type.
- **Tests:** `// @vitest-environment happy-dom`, React `createRoot` + `act` (set
  `globalThis.IS_REACT_ACT_ENVIRONMENT = true`), `NextIntlClientProvider` with the real `fr` catalogue, actions
  mocked as in `tests/dalila-conversation-screen.test.tsx`: `test_initial_reply_reports_its_ranked_lots` (three
  invented lots, called with the same three in order), `test_no_reply_reports_empty`,
  `test_submitted_turn_reports_new_ranked_lots` (start from a reply at `step: "area"`, type into the area field,
  submit the form; the mocked `converse` returns a reply with three ranked lots; the callback's last call holds
  them; a second submitted turn returning a different ranking produces a further call with the new lots),
  `test_without_callback_renders_as_before` (the existing screen test still passes unchanged).
- **Done when:** `npx vitest run tests/dalila-conversation-ranked.test.tsx tests/dalila-conversation-screen.test.tsx`
  is green.

### U14: Legend, ranked list and data table components

- **Module:** `web/`
- **Depends on:** U2, U5, U6
- **Files:** `web/components/dalila/map-legend.tsx` (new), `web/components/dalila/map-ranked-list.tsx` (new),
  `web/tests/dalila-map-legend.test.tsx` (new).
- **Change:** server-renderable components taking a `t` prop (`Translate`, as `ranked-lots.tsx` does) bound to
  `dalila.map`:
  - `MapLegend({ legend, lotRows, zonesNotPlaced, hasApproximate, hasRanked, t })`: a titled
    `.dalila-map-legend` list: the zone swatch, the ranked swatch when `hasRanked`, the approximate swatch when
    `hasApproximate`, then one `.dalila-legend-item` per entry with a `.dalila-legend-swatch[data-style]`
    (`aria-hidden`), its text (`stateCode` with the code, `stateOther` or `stateNone`) and `legendCount`; the
    `legendNote`; `zonesNotPlaced` when > 0; `notDrawnTitle` with the count of `lotRows` whose `status` is not
    `ok` when > 0; then a `<details class="dalila-map-data">` with summary `dataTitle` and a table (columns
    zone, lot, state, footprint, rank) of every `lotRows` entry: zone name or `zoneName`, `lot_number` or the
    lot id, the raw state code or `stateNone`, the translated `footprintStatus`, the rank or `notRanked`. Each
    row carries `data-lot` and `data-status`.
  - `MapRankedList({ rows, t })`: `.dalila-map-ranked` titled `rankedTitle`; `rankedEmpty` when empty; else an
    `<ol>` with one `<li data-rank data-lot data-placed data-approximate data-reason>` per row in the given
    order: `rankedItem`, then `approximate` or the `notOnMap.<reason>` text when applicable.
- **Tests:** `renderToStaticMarkup` with `createTranslator` on the real `fr` and `ar` catalogues:
  `test_state_code_shown_raw_with_undocumented_note`, `test_every_entry_has_text_label` (each swatch sits beside
  non-empty text), `test_other_and_none_labels`, `test_counts_use_plural`, `test_not_drawn_count_and_table_rows`
  (each `DrawStatus` translated), `test_ranked_list_keeps_given_order`, `test_ranked_list_reasons_translated`
  (each `NotOnMapReason`), `test_ranked_list_empty_state`, `test_arabic_render_has_arabic_labels` (inside a
  `dir="rtl"` wrapper, no French label present).
- **Done when:** `npx vitest run tests/dalila-map-legend.test.tsx` is green.

### U15: The map component

- **Module:** `web/`
- **Depends on:** U8, U9, U10, U12, U14
- **Files:** `web/components/dalila/dalila-map.tsx` (new), `web/tests/dalila-map.test.tsx` (new).
- **Change:** `"use client"`; imports `"maplibre-gl/dist/maplibre-gl.css"` and `"./dalila-map.css"`.
  `DalilaMap({ locale, zones, ranked, basemap, loadLots = loadZoneLots, loadMapLib = () => import("maplibre-gl"),
  initialZoneLots })` where `loadMapLib` exists so a test can control when the library arrives, and `zones:
  ZoneMarker[] | null`, `ranked: RankedLot[]`, `basemap: BasemapConfig | null`, `loadLots: (code: number) =>
  Promise<ZoneLotsResult>`, `initialZoneLots?: ReadonlyMap<number, ZoneLotsResult>` (test seed; the page leaves
  it out).
  - State: `zoneLots: Map<number, ZoneLotsState>` seeded from `initialZoneLots`; `selectedZone: number | null`;
    `engine: MapEngine | null`; `engineFailed: boolean`.
  - Loading effect: for each distinct non-null `zone_code` of `ranked`, and `selectedZone`, absent from the
    cache: set `{ok: null}`, call `loadLots(code)`, store the result (a rejected promise stores
    `{ok: false, reason: "unavailable"}`); ignore results after unmount. A failed zone is retried only through
    `pickZone(code)`.
  - `view = useMemo(() => buildMapView({ zones, zoneLots, ranked, selectedZone, locale }), [...])`.
  - Engine effect (mount once): `loadMapLib()` then `mountMap(lib.default ?? lib, container, { style:
    buildStyle(basemap), dir: direction(locale), labels, onZoneClick: pickZone })` and `setEngine(engine)`; if the
    component unmounted before the import resolved, the engine is destroyed at once and not stored. Any thrown
    error or rejected import sets `engineFailed`. Cleanup calls `destroy()`. The render effect is
    `useEffect(() => { engine?.render(view); }, [engine, view])`, so the engine becoming ready draws the current
    view (rule R8). `onZoneClick` reads the latest `pickZone` through a ref, so the mount-once engine never calls
    a stale closure.
  - Markup: `<section class="dalila-map" aria-labelledby>`: `h3` title; the canvas `div.dalila-map-canvas`
    (`ref`), replaced by a `p.dalila-map-notice role="status"` with `unavailable` when `engineFailed`;
    `zonesUnavailable` notice when `zones` is null; `MapRankedList`; a `.dalila-map-zones` list of buttons, one
    per `zoneRows` entry (`showZoneLots` with the zone name, `aria-pressed` when selected), with
    `loadingLots` / `zoneLotsUnavailable` status text under the selected one; `MapLegend`.
  - Labels from `useTranslations("dalila.map")`; `rankMarker` uses the lot id.
- **Tests:** `// @vitest-environment happy-dom`; `vi.mock("maplibre-gl", ...)` with `createFakeMaplibre` (through
  `vi.hoisted`); the server action module mocked; real `fr`/`ar` catalogues: `test_mounts_with_default_style`,
  `test_loads_lots_once_per_ranked_zone` (three ranked lots in one zone → one call; two zones → two),
  `test_three_ranked_lots_highlighted` (seeded zone lots: three markers `1..3`, three features with `rank > 0`,
  `fitBounds` called once), `test_engine_failure_shows_notice_and_lists` (the fake `Map` constructor throws:
  notice shown, ranked list still has three rows), `test_zone_button_loads_and_selects`,
  `test_failed_zone_retried_only_on_pick`, `test_rtl_controls_and_labels_in_arabic`,
  `test_unmount_destroys_engine`, `test_view_before_import_resolves_is_drawn` (`loadMapLib` returns a deferred
  promise; zones are given; resolve it, fire `load`: the zones source holds the zones without any further prop
  change), `test_lots_loaded_during_import_are_drawn` (ranked lots given and `loadLots` resolved before the
  deferred import resolves: after it resolves and `load` fires, three markers exist),
  `test_unmount_before_import_resolves_destroys_engine`.
- **Done when:** `npx vitest run tests/dalila-map.test.tsx` is green; typecheck clean.

### U16: Workspace and page

- **Module:** `web/`
- **Depends on:** U13, U15
- **Files:** `web/components/dalila/dalila-workspace.tsx` (new), `web/app/[locale]/(dalila)/dalila/page.tsx`,
  `web/tests/dalila-workspace.test.tsx` (new).
- **Change:**
  - `dalila-workspace.tsx` (`"use client"`): `DalilaWorkspace({ locale, zones, basemap, initialReply,
    initialZoneLots, loadLots, loadMapLib })` (the last four optional and forwarded; only tests set them);
    `const [ranked, setRanked] = useState<RankedLot[]>(initialReply?.ranked ?? [])`;
    renders `<div class="dalila-workspace"><div class="dalila-workspace-chat"><Conversation locale
    initialReply onRankedChange={setRanked} /></div><div class="dalila-workspace-map"><DalilaMap locale
    zones ranked basemap initialZoneLots loadLots loadMapLib /></div></div>`.
  - `page.tsx`: fix the stale doc comment (the screen needs a Dalila session; the console layout and the API both
    check it). Fetch the zones in a helper `readZones(): Promise<ZoneMarker[] | null>`: `try { const body = await
    apiGet<unknown>("/dalila/zones"); return isZoneMarkers(body) ? body.zones : null; } catch (error) {
    unstable_rethrow(error); return null; }`, so an HTTP error, a network error, a malformed or truncated JSON body
    or a body read error all give `null` (rule R7) while Next.js control-flow errors propagate. `apiGet` is not
    changed. `basemap = parseBasemap(process.env)`. Render the head section as today and `<DalilaWorkspace
    locale={locale} zones={zones} basemap={basemap} />` instead of `<Conversation />`.
- **Tests:** `dalila-workspace.test.tsx`: static render (`renderToStaticMarkup`, actions and `@/lib/api` mocked)
  of `DalilaWorkspace` in `fr` and `ar`: `test_conversation_then_map_in_dom_order`,
  `test_initial_ranked_lots_reach_the_map_list` (three rows), `test_zones_unavailable_keeps_conversation`
  (`zones={null}`: the start button and the `zonesUnavailable` notice both render); page tests with
  `next-intl/server` mocked as in `tests/dalila-insights.test.tsx`: `test_page_passes_null_zones_on_api_failure`,
  `test_page_passes_null_zones_on_malformed_body`, `test_page_truncated_json_gives_null_zones` (the mocked
  `apiGet` rejects with a `SyntaxError`; the page still renders the conversation), `test_page_read_error_gives_null_zones`
  (rejects with a `TypeError`), `test_page_reads_basemap_from_env` (set, then unset).
- **Done when:** `npx vitest run tests/dalila-workspace.test.tsx` is green.

### U17: Scripted Arabizi demo test

- **Module:** `web/` (tests only)
- **Depends on:** U16 (and through it every component), U3a, U7a
- **Files:** `web/tests/dalila-map-demo.test.tsx` (new).
- **Change / Tests:** `// @vitest-environment happy-dom`; React `createRoot` + `act`; fake MapLibre passed through
  `loadMapLib`; the conversation actions module mocked (`converse` a `vi.fn`); `loadLots` a `vi.fn` returning an
  invented world: one zone with a centre and five lots, each with one `ok` square footprint. Mount the real
  `DalilaWorkspace` (with the real `Conversation`) seeded only with an `initialReply` at `step: "area"`, no ranked
  lots, and one choice button that the second turn uses.
  - `test_arabizi_demo_request_shows_three_ranked_lots_on_map`: type the Arabizi request `n7eb 5000 m2` into the
    area field and **submit the form through the component**; `converse` asserts it received
    `text === "n7eb 5000 m2"` and returns a reply at `step: "ranked"` with three ranked lots of that zone (ranks
    1, 2, 3, scores not in rank order) and one choice. Then assert, without re-mounting: three cards in the
    conversation; `loadLots` called once with the zone code; three markers numbered 1, 2, 3 bound to the expected
    lot ids at their footprint centres; the lots source holds those three with `rank` 1..3 and the others with 0;
    `fitBounds` called with bounds containing the three footprints; the map's ranked list shows three placed rows.
  - `test_second_turn_updates_the_map`: continuing from the state above, click the reply's choice button (a
    second submitted turn); `converse` returns a different ranking (a different lot set and order in the same
    zone). Assert the markers and the lots source now follow the new ranking (old markers removed), `fitBounds`
    was called again because the placement changed, and `loadLots` was not called again (cached zone).
  - The first test also runs for `ar` (container `dir="rtl"`: controls `top-left`, Arabic marker labels) and `en`
    (English map labels from the merged catalogue).
  - There is no seeded "already ranked" shortcut: if a form submission cannot be driven under happy-dom, the unit
    fails and reports why rather than weakening the test.
- **Done when:** `npx vitest run tests/dalila-map-demo.test.tsx` is green.

### U18: Basemap configuration in Compose and docs

- **Module:** repository root and `web/`
- **Depends on:** none
- **Files:** `docker-compose.yml`, `web/.env.example`, `web/README.md`.
- **Change:**
  - `docker-compose.yml`, service `web`, `environment`: add `DALILA_MAP_BASEMAP_URL: ${DALILA_MAP_BASEMAP_URL:-}`
    and `DALILA_MAP_BASEMAP_ATTRIBUTION: ${DALILA_MAP_BASEMAP_ATTRIBUTION:-}` beside `API_URL` (empty by default,
    so the map uses no basemap). No other service changes.
  - `web/.env.example`: commented `DALILA_MAP_BASEMAP_URL=` and `DALILA_MAP_BASEMAP_ATTRIBUTION=` with one line
    each: off by default, `https` template with `{z}/{x}/{y}`, attribution required, the browser then fetches
    tiles from that host, never commit a key.
  - `web/README.md`: a short "Carte Dalila" paragraph (French, as the README is): what it shows, the two
    variables (local and Compose), the five UI locales and the French fallback for partial catalogues.
- **Tests:** `docker compose config` (when Docker is available) shows both variables empty on the `web` service;
  otherwise `grep -n DALILA_MAP_BASEMAP docker-compose.yml` shows both lines with the `:-` empty default.
- **Done when:** the check above passes and `docker compose config` (if run) reports no error.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3a, U4a, U4b, U4c, U4d, U5, U6, U18 | No dependency between them; file lists disjoint (package files; new map lib files; i18n core; four disjoint sets of existing tests; one message file each; Compose and docs). No unit reads a file another wave-1 unit edits |
| 2 | U3b, U7a, U7b, U7c, U8, U9, U10, U12, U13, U14 | Each depends only on wave-1 units (U10 and U13 need the `npm ci` after U1; U7a-c read the committed `fr.json`/`ar.json`; U3b tests the widened locales); files disjoint (locale edges and legal action; three new catalogues; CSS; view; engine and fake; server action; conversation; legend components) |
| 3 | U11, U15 | U11 needs U7a-c; U15 needs U8, U9, U10, U12, U14; disjoint files |
| 4 | U16 | Needs U13 and U15 |
| 5 | U17 | Needs U16 |

`npm ci` runs between wave 1 and wave 2. After each wave the gates are `npm run typecheck` and `npx vitest run`;
`npm run build` after waves 4 and 5. Inside wave 1, `npm run typecheck` can only pass once U3a and U4a-d have
all landed; the post-wave gate is the check.

## Test strategy

- The spec (this plan's rules R1 to R9 and the placement, fit and status rules), the tests named per unit, and
  the code are three separate points of truth: pure logic (U2, U9) is tested on inputs and outputs, MapLibre
  (U10, U15, U17) through a recording fake, and React wiring (U13, U15, U16, U17) in happy-dom, so a test can
  fail on a wrong behaviour without reproducing the implementation.
- Boundaries: coordinate edges (lon 180 and lat ±85.0511 drawable, lon 181 and lat ±85.0512 not), five versus
  six distinct state codes, coincident pins (one, three),
  zero / one / three ranked lots, single-point bounds, invalid zone codes at the action boundary,
  basemap template and attribution limits.
- Commands, from `web/`: `npm run typecheck`, `npx vitest run`, `npm run build`. CI runs the same.
- No test needs AFI's data; everything is invented. No Python test changes; the platform suite is untouched.
- Not deterministic in unit tests: real WebGL rendering, tile drawing, real fit animation and visual contrast.
  Those are covered by browser QA (Verification step 2).

## Edge cases

- No ranked lot yet (start of the conversation): zone centres only, `rankedEmpty` text, fit to zones.
- `fewer_than_three` and `none_found` outcomes: one or two pins, or none; nothing invented to fill to three.
- A ranked lot with a null `zone_code`, in a hidden or unknown zone (404), in a zone whose lots fail (503), or
  absent from its zone's lots: listed with its reason, never placed.
- A lot with 0, 1 or 2 footprints; footprints `invalid`, `missing`, `unparsable`; an `ok` footprint whose
  coordinates are out of WGS84 range (a projected CRS) or malformed.
- Zones with no centre (`missing`, `unparsable`): counted, listed in the zone buttons, not drawn.
- Three ranked lots without a footprint in one zone: three approximate pins fanned out around the zone centre,
  all ranks visible (R9).
- Coordinates beyond the Web-Mercator latitude limit: `out_of_range`, never drawn, never in the bounds.
- A malformed or truncated JSON body from either map route: the map's unavailable state, the conversation intact
  (R7).
- The map library arriving after the zones or the ranked lots: the current view is drawn when it arrives (R8).
- Rassed legal questions under `de` or `tr`: sent with language `fr` (the back end accepts fr, ar, en).
- Six or more distinct state codes; a null state code; every lot with the same code.
- A second ranked reply replacing the first: markers replaced, refit once; a late response for an older zone only
  fills the cache.
- `/dalila/zones` 401/403 (role lost), 503 `data_not_imported` or `data_changed`: map notice, conversation fine.
- No WebGL (old browser, headless): notice plus accessible lists and table.
- Arabic: mirrored grid and controls, Arabic legend and marker labels; English, German, Turkish: translated map
  and Dalila chrome, French for screens outside the Dalila area.
- Narrow width: one column, map below the conversation, minimum height kept.

## Project rules

- **Numbers from code.** Ranks, scores and candidates come from the conversation API; statuses and centres from
  the read API. The screen derives display placement only (footprint bounding-box centre, bounds to fit) and
  never ranks, scores or labels a state code (R3, R5).
- **Humans decide.** Nothing is reserved, awarded or sent; the existing `humansDecide` line stays under the
  conversation. Picking a zone only reads data.
- **Data protection.** No model call is added. No data leaves for a third party by default (R1); the optional
  basemap sends only tile coordinates to the configured host. The map routes need a Dalila role, and the page
  already requires one. Nothing is logged.
- **Inference by task name.** Not touched (no model call).
- **Cross-module imports.** Not touched: no Python change; `lint-imports` unaffected.
- **Citations.** Not touched (no legal statement).
- **Languages.** French and Arabic full, RTL for Arabic; English, German and Turkish for the Dalila area; the
  Maghrebi dialects and Arabizi as conversation input (see Approach and the open question).
- **No API key in the repo.** The default needs none; `.env.example` holds empty placeholders only.

## Interaction surface

- **`Conversation`** (`web/components/dalila/conversation.tsx`) is imported only by the Dalila page and
  `web/tests/dalila-conversation-screen.test.tsx`; the new prop is optional, so that test is unaffected.
- **`RankedLot` / `Reply`** (`web/lib/dalila-conversation.ts`) are read, not changed; other importers
  (`resume.ts`, `tag-chip.tsx`, `choice-buttons.tsx`, `actions.ts`, `lib/voice-transport.ts`) are unaffected.
- **Map routes** (`/dalila/zones`, `/dalila/zones/{code}/lots`): first web consumer; no other consumer in
  `widget/` or `mobile/` (`mobile/lib/dalila.ts` uses the conversation only). No route, model or access change.
- **Server actions forwarding the locale**: only `web/app/[locale]/(rassed)/rassed/legal/actions.ts:42-46`
  forwards it as a language; U3b maps it (see Approach for the full list checked).
- **Compose**: `docker-compose.yml` web service gains the two basemap variables, empty by default (U18).
- **Locales**: `routing.locales` drives `generateStaticParams` (`web/app/[locale]/layout.tsx:26`), `hasLocale`
  checks in 15 pages and actions, `web/lib/paths.ts:7`, the switcher and the proxy matcher. New locales render
  every non-Dalila screen in French through the merge. 19 test files are narrowed (U4a-U4d). `web/tests/proxy.test.ts`
  and `web/tests/i18n.test.ts` cover the matcher and the list.
- **Build**: `maplibre-gl` CSS is imported from a client component; the JS is loaded only in the browser through
  a dynamic import; the standalone output and `web/Dockerfile` need no change (the basemap variables are read at
  run time on the server, no build argument).
- **Roles**: the page and the map routes both require `dalila_admin` or `afi_agent`; any other role is
  redirected by the console shell before the page renders.
- **Schema, events, jobs**: none.
- **Screens**: the Dalila conversation page only (all five locales). The insights page is untouched apart from
  its strings now existing in en/de/tr.

## Risks and open questions

- Non-blocking, decision-maker to confirm: "8 languages" is delivered as five UI locales (fr, ar, en, de, tr) plus
  the three Maghrebi dialects and Arabizi understood as conversation input under the Arabic or French UI. If dialect
  UI locales are wanted, it is one routing entry and one catalogue each, plus a review of the call sites that treat
  non-`ar` as French; a follow-up issue.
- Non-blocking, follow-up issue: the agent's reply text is French or Arabic only
  (`ConverseRequest.language: Literal["fr","ar"]`); under `en`, `de`, `tr` the chrome and the map are translated
  but the agent answers in French. Extending reply languages belongs to the conversation module.
- Non-blocking: `en`, `de`, `tr` show French outside the Dalila area (Rassed, admin, landing). Rassed is
  fr/ar by design for AFI staff.
- Risk: the tile basemap, when enabled, may need a CSP if one is added later (`img-src`/`connect-src` for the tile
  host, `worker-src blob:` for MapLibre); there is none today.
- Risk: driving a React form action under happy-dom (U13, U17). There is no fallback: the demo must submit
  through the real component; if it cannot, the unit fails and reports.
- Open blocker issues: none. #11, #30 and #198 are closed.
- No `BLOCKING` question.

## Verification

1. Gates from `web/`: `npm run typecheck`, `npx vitest run`, `npm run build`. From `platform/` nothing changes,
   but `lint-imports` and `pytest -rs modules/dalila_tools modules/dalila_conversation` stay green as a sanity
   check.
2. Real path: `docker compose up`, load the synthetic Dalila data, sign in as `afi_agent`, open `/fr/dalila`:
   zone centres drawn, legend visible. Run the conversation to the area step, type `n7eb 5000 m2`: three cards and
   three numbered markers on their footprints, map fitted to them. Repeat on `/ar/dalila` (mirrored layout,
   controls on the left, Arabic legend) and `/en/dalila`. In the browser network panel, with no basemap variable
   set, no request leaves the site's origin. Set the two variables to a tile provider and confirm the basemap and
   its attribution appear (in Compose, set them in the root `.env`; U18 forwards them to `web`). Narrow the window under 960px: one column.
3. Regression signals: the conversation page fails to render when the API is down (R7 broken), any third-party
   request at load (R1 broken), a non-Dalila page missing strings in `en` (merge broken).

## Out of scope

- Any back-end change (no new route, no lot point, no "lots by ids" endpoint).
- Interpreting `state_code` (free/sold) until AFI documents it.
- Zone outlines on the map (`GET /dalila/zones/{code}` carries the full zone sheet; a follow-up can draw outlines
  of the picked zone) and the lot detail sheet on click (`GET /dalila/lots/{id}`, labelled "zone distances").
- Agent replies in English, German, Turkish or the dialects (conversation module follow-up).
- UI locales for the three dialects (see open question).
- Full English, German and Turkish catalogues for Rassed, admin and the landing page.
- A CSP for the web app.

## Design review

Round 1 (the only round), Codex `gpt-6.1-sol` at effort `max`, read-only, on commit `02e146c8`. The dispatcher's
rulings on the findings were binding and are applied as written.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - Audit, major: widening the locales breaks the Rassed legal form (`legal/actions.ts:42` forwards the locale;
    `AskRequest.language` accepts fr, ar, en). Now U3b maps `de`, `tr` and any unsendable locale to `fr`, with
    `tests/legal-language.test.ts`. Every other server action was checked and is listed in the Approach: only this
    one forwards the locale as a language.
  - Audit, major: the demo fallback could pass with live updates broken. The fallback is removed: U17 submits the
    Arabizi turn through the real conversation, then a second turn with a different ranking, and asserts the map
    updates both times; U13 gains `test_submitted_turn_reports_new_ranked_lots`.
  - Audit, major: U7a-c read `fr.json`/`ar.json` while U5/U6 edit them in wave 1. U7a-c moved to wave 2 and read
    the committed files; U11 moved to wave 3 accordingly.
  - Audit, major: U3 (eight files) and U4 (nineteen) too large. U3 split into U3a (i18n core, five files) and U3b
    (edges and legal action, six files, wave 2); U4 split into U4a-U4d (four or five files each, disjoint).
  - Audit and red team, minor: the basemap variables did not reach the Compose `web` service. New U18 forwards
    them, empty by default, and carries the `.env.example` and README changes (moved out of U16).
  - Audit, minor: U10's tests lacked a DOM environment; now annotated `happy-dom`. The marker-removal assertion
    contradicted the recipe; it now expects the three old markers removed and one added.
  - Red team, major: the first view could be lost when the dynamic import resolved after the render effect. The
    engine is now React state and the render effect depends on it (rule R8), with
    `test_view_before_import_resolves_is_drawn`, `test_lots_loaded_during_import_are_drawn` and an unmount-before-
    import test; a `loadMapLib` prop lets tests defer the import.
  - Red team, major: a truncated JSON body raised `SyntaxError` through `apiGet` and broke the page. The page's
    `readZones` and the server action now map every error except Next.js control flow (`unstable_rethrow`) to the
    unavailable state (rule R7 restated), with `test_page_truncated_json_gives_null_zones`,
    `test_truncated_json_is_unavailable` and body-read-error tests; `apiGet` is unchanged.
  - Red team, major: approximate pins at one zone centre hid each other. Coincident pins now fan out with fixed
    pixel offsets in rank order (rule R9; `RankPin.offset`), with `test_coincident_pins_fan_out_in_rank_order`
    and `test_marker_offsets_applied`.
  - Red team, minor: latitude -90 was declared drawable though Mercator is singular there. The drawable range is
    now lat within ±85.0511 (`MAX_MERCATOR_LAT`), with `test_mercator_latitude_limit` at the limit and just beyond.
- **Raised and rejected:** none.
- **Could not be checked:** the final package pins, real WebGL rendering, browser network behaviour and live
  authenticated flows (nothing built yet); left to the build gates and the browser QA in Verification.
