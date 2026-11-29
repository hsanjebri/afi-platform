# Dalila: a finished-product page next to Rassed (second addendum to #32, UI upgrade)

- **Issue:** #32 ("Dalila: website with zone map and conversation"), second addendum. Main plan:
  `docs/plans/2026-11-29-issue-32-dalila-zone-map-conversation.md`. First addendum (back end):
  `docs/plans/2026-11-29-issue-32-addendum-free-text-slots.md`.
- **Status:** Draft
- **Kind / product:** features · dalila (two shared console files touched, flagged below)
- **Modules touched:** `web/` only (Dalila components, Dalila CSS, Dalila messages, two shared console files:
  `web/components/locale-switcher.tsx`, `web/app/console.css`)
- **Plan item:** D1-09 (as the main plan)
- **Base:** the PR #294 branch `issue-32-dalila-zone-map-conversation`, worktree
  `/home/godsliker/AFI-wt/issue-32-dalila-zone-map-conversation`, no new worktree. Evidence below is read at head
  `24389ebf` (origin/main merged in `a2c55820`, #297's generic chat components in `79f24e3b`, first addendum plan
  committed in `24389ebf`).
- **Precondition (dispatcher):** the first addendum is built first, all of it: A1-A5, W1, W2, **and the lot-number
  unit the dispatcher is adding to it** (`lot_number: str | None` on `RankedLotView`, filled from `dalila_tools`'
  ranking, lot choice labels and LOT tag text using the number). See "Order with the first addendum".
- **Date:** 2026-11-29

## Context

The user wants Dalila to look and feel like a finished product next to Rassed, not a test screen. Today the
conversation is one form that replaces its content each turn, the choices are solid navy kit buttons, the ranked lots
are plain bordered boxes, the map panel has its legend at the bottom, and nothing links a lot card to its pin. The
upgrade carries over Rassed's visual language (page header and lede, section cards, AFI tokens, chat bubbles, the
composer with the voice mic, pills, notes, empty/loading/error states), links cards and pins both ways, and fixes
the defects a Chrome pass found: the four lot surfaces disagree on the lot's name, the table shows its title twice,
the map list numbers twice, the table has no height cap, and at phone width the top bar and the sidebar push the
page sideways and down.

Two rulings frame the work. First, #297 (session afi-39) owns the generic chat components
(`web/components/chat/chat-thread.tsx`, `chat-composer.tsx`, `web/lib/chat.ts`); this plan composes them and never
edits them. Every change wanted there is listed under "Requests to afi-39". #297's wave 5 mounts its assistant
inside the panel this plan creates, so the panel is a frame with named slots (`DalilaChatPanel`, Shared
definitions). Second, the lot NUMBER (the one printed on zone plans) is what a person reads on every surface; the
database id stays a key only.

No figure or text produced by the back end changes: the screen displays what the API sends. The repository is
public: every lot, zone and number in the tests is invented.

## Current state

### Page and shell

- `web/app/[locale]/(dalila)/layout.tsx`: `<ConsoleShell area="dalila" screens={<DalilaNav />}>`, the same shell as
  Rassed, so every console class under `.console .workspace` applies to Dalila. All console CSS is global:
  `web/app/[locale]/layout.tsx:8-16` imports globals, console, console-kit, console-screens, console-pages,
  console-chat, console-extra, console-tools, console-voice.
- `web/app/[locale]/(dalila)/dalila/page.tsx:41-47`: `div.register[data-testid=dalila-page] > section.register-head >
  h2 + p.register-lede`, then `<DalilaWorkspace>`. `.register-head`/`.register-lede` are the shared register header
  (`web/app/console-pages.css` ~360-382; also used by every `components/dalila/insights-*.tsx`). No Rassed page
  header component exists; headers are raw markup (`legal-bar` in `console-chat.css:101-135`, `brief-hero` in
  `console-extra.css:505-538`).
- `web/components/console-shell.tsx:115-131`: `header.topbar` holds `SidebarToggle`, the greeting `h1`, and
  `div.topbar-tools` with the date chip and `<LocaleSwitcher>` (:129).
- `web/components/locale-switcher.tsx:7-13,16-33`: five `<Link>`s with full names (`LOCALE_NAMES`: Français,
  العربية, English, Deutsch, Türkçe). `web/app/console.css:245-263` styles `.topbar .locales` with no wrap and no
  media query: at a 372 px viewport the switcher alone is about 610 px wide (Chrome finding).
- `web/app/console.css:587-649`: under 60rem the sidebar becomes a top strip (`.sidebar` row, wrap) and the topbar
  wraps, but `.sidebar-group` ("Écrans" label), `.brand-text` and the avatar stay visible, so the strip is about
  260 px tall on a phone before the page content (Chrome finding). `console-extra.css:89-93` hides the collapse
  toggle under 60rem; there is no drawer.

### Workspace and conversation

- `web/components/dalila/dalila-workspace.tsx:26`: the only state is `ranked`; `Conversation` reports it through
  `onRankedChange` and `DalilaMap` receives it. No hover or selection state exists.
- `web/components/dalila/conversation.tsx:141-197`: `div.assistant.dalila-conversation > form.panel` holds three
  hidden fields (:143-145), then either the resuming status (:148) or the Start button (:152), or the current reply
  (:158-174: text, caption, `TagChips`, `RankedLots`, the area `.field` at step `area`, `ChoiceButtons`), then
  `p.dalila-voice` with `VoiceMic` (:177-184), then two `p.ack-error[role=alert]` (:185-194); `p.dashboard-foot`
  humansDecide outside the form (:196). Each reply replaces the previous one (`applyReply`, :95-99); the visitor's
  last input is not kept (only `TurnState.text` on a refusal, :167 `defaultValue={state.text}`); `heard` keeps the
  last voice transcript (:52, :179-183). Pending shows only `aria-busy` and disabled buttons.
- The class `assistant` is there only to be counter-overridden: `web/app/console-kit.css:550-619` styles
  `.workspace .assistant > form` as the old legal form grid (no Rassed TSX renders `className="assistant"` any more),
  and `web/components/dalila/dalila-conversation.css:3-24` overrides it with
  `.workspace .assistant.dalila-conversation > form`. `tests/dalila-map-css.test.ts:61`
  (`test_conversation_form_overrides_the_legal_assistant_grid`) pins that override.
- `web/components/dalila/choice-buttons.tsx:22`: `fieldset.choice-buttons` of `button[type=submit][name=choice]
  .ack-submit`. The kit rule `console-kit.css:119` (`.console .workspace :where(... button[type="submit"]
  :not(.icon-button))`, specificity 0,2,0) paints every submit button solid navy.
- `web/components/dalila/ranked-lots.tsx:10` exports `lotName(lot, locale)`, which returns the ZONE name;
  `:48` `li.ranked-card[data-lot={lot.lot_id}]`, `:50` `span.brief-lot.ranked-rank` "Rang {rank}", `:51`
  `h4.ranked-lot` `t("lotLabel", { id: lot.lot_id })`, `:53-60` three `p.ranked-meta` (zone, area via
  `formatNumber`, "Score {score} sur {max}"). No click, hover, focus or selected state.
- `web/lib/dalila-conversation.ts:43-52`: `RankedLot { rank, lot_id, zone_code, zone_name_fr, zone_name_ar, area,
  score, max_score }`. **No price, rent, availability, status or coordinate field exists**; this plan adds none.
  No `lot_number` yet (the first addendum's lot-number unit brings it from the back end).

### #297's generic chat (composed, never edited)

- `web/components/chat/chat-thread.tsx`: `ChatThread<T>({ className?, turns, renderAssistant, thinking, welcome?,
  avatar?, labels: { you, assistant, thinking } })`. Each turn renders `div.chat-msg.chat-msg-you > p{turn.you}`
  unconditionally, then the assistant bubble with avatar and name; `thinking` adds a pending turn (with
  `thinking.you` as the visitor bubble); `welcome` shows only with no turns and nothing pending; it scrolls an end
  marker into view with `block: "end"` on every turn or pending change.
- `web/components/chat/chat-composer.tsx`: `ChatComposer({ className?, name, maxLength, placeholder, defaultValue?,
  hidden, tools?, voice?, actions?, labels: { send, counter?, input }, disabled, action, onSubmit?, composerRef? })`:
  a `form.chat-composer` with hidden inputs, a visually hidden label, an auto-growing textarea (Enter sends,
  Shift+Enter adds a line), the `voice` slot and a round send button. `disabled` disables only the send button
  and the Enter send, not the textarea. The counter `.chat-count` is styled `--ink-faint` (about 2.5:1 on white).
- CSS in `web/app/console-chat.css` (global): `.chat-thread` (:146, `max-width: 52rem`, centred), `.chat-msg-you`
  (:266-274, `#eaf1f8` bubble, logical corner), `.chat-avatar` (:289), `.thinking*` (:301-422), `.chat-composer`
  (:484-500), `.chat-send` (:584-600). Rassed's legal assistant (`(rassed)/rassed/legal/ask-form.tsx`) renders
  through them.
- `web/components/voice-mic.tsx`: generic `VoiceMic({ onTranscript, transport?, disabled? })`, styled under
  `.console .workspace .vmic-btn` (`console-voice.css:344-488`); its consent popover is positioned above the button
  (`inset-block-end: calc(100% + .75rem)`), so no ancestor may clip overflow.

### Map

- `web/components/dalila/map-engine.ts:34-37`: `MapEngine { render(view); destroy() }`, nothing else. `apply()`
  (:81-103) rebuilds every marker on each render: `div.dalila-rank-marker` with `data-rank`, `data-lot`
  (= `lot_id`), `role="img"` (:91), `aria-label = labels.rankMarker(pin)`, text = rank. No click, hover, focus or
  keyboard handling on pins; only the zone circle layer has a click (:156).
- `web/components/dalila/dalila-map.tsx:146`: `rankMarker: (pin) => t("rankMarker", { rank: pin.rank, lot:
  pin.lot_id })`; render order (:174-225): `h3` title, canvas or notice, `MapRankedList`, zone chips
  (`ul.wi-chips > button.wi-chip(.is-on)[aria-pressed]`, :190-218), `MapLegend` last. Selected zone: `.is-on` chip
  and a larger circle radius on the zone layer.
- `web/components/dalila/map-ranked-list.tsx:14,23`: an `<ol>` whose rows read `t("rankedItem", { rank, lot:
  row.lot_id })` ("Rang {rank} : lot {lot}"); no `list-style` rule anywhere, so the browser's marker AND "Rang N"
  both show (finding d).
- `web/components/dalila/map-legend.tsx:60,63`: `<summary>{t("dataTitle")}</summary>` and
  `<caption>{t("dataTitle")}</caption>`, the same text twice once opened (finding c); `:75-77` the row header is
  `<th scope="row">{row.lot_number ?? row.lot_id}</th>`, the only surface that shows the lot number (finding a).
- Why "05" is lighter (finding a): `web/app/console-kit.css:409-417` styles `.workspace thead th, .workspace table
  tr:first-child th` with `color: var(--ink-faint); font-size: .68rem; text-transform: uppercase`. The second
  selector also matches the row header of the FIRST BODY row, so only rank 1's lot number is faint and small. The
  same rule hits Rassed tables that use `<th scope="row">` (`(rassed)/rassed/sauver/page.tsx:131`,
  `seances/what-if-panel.tsx:220`); not fixed here (Q6).
- `web/components/dalila/dalila-map.css`: `.dalila-workspace` grid and the `@media (max-width: 959px)` single column
  (:211); `.dalila-map-data-scroll` has only `overflow-x: auto` (finding e); marker colours hard-coded hex.
- `web/lib/dalila-map-types.ts:41,46,50`: `RankPin` and `RankRow` carry `lot_id`, no number; `LotRow` carries
  `lot_number: string | null` from the zone-lots API. `web/lib/dalila-map-view.ts:208-209` copies it; `:243-262`
  builds rank rows and pins from `ranked`.
- Back end, for the record: the zone-lots route reads `lot.lot_number` straight from the lot record
  (`platform/modules/dalila_tools/map_views.py:32-34`), and the ranking holds the same field
  (`dalila_tools/models.py:160`, filled at `search.py:23`). Both surfaces therefore read one column.

### Tests

- Runner: `web/vitest.config.ts` (`environment: node`, happy-dom per file by pragma); no testing-library, no axe;
  interactive tests use `createRoot` + `act`; static ones `renderToStaticMarkup` with real catalogues in
  `NextIntlClientProvider`. CI: `npm run typecheck`, `npm test`, `npm run build` (`.github/workflows/tests.yml:83-86`).
- `tests/dalila-locales.test.ts:62-74` pins the exact `dalila.map` key list (`FR_MAP_KEYS`) and checks that every
  locale has every French key with the same ICU argument names.
- `tests/dalila-map-css.test.ts` is the only CSS-text test (tests at :19, :27, :40, :47, :61, :78, :94); no test reads
  `globals.css` or `console-*.css`; no test renders `console-shell`, the sidebar or `LocaleSwitcher`
  (`tests/sign-in-pages.test.tsx:24` mocks it; `tests/locale-edges.test.ts:22` imports `LOCALE_NAMES`).

**What does not exist:** no lot hover/selection state or pin highlight API; no keyboard access to pins; no visitor
bubble or composer in Dalila; no pill style for submit buttons; no rank badge class; no generic note class; no
PageHeader, StatChip or EmptyState component in Rassed; no loading indicator for a Dalila turn; no `lot_number` on
`RankedLot`, `RankPin`, `RankRow`; no phone layout for the switcher; no `data/charte` folder in either checkout
(gitignored `data/*`, absent): the Charte Graphique is already transcribed as tokens at `web/app/globals.css:1-45`
(navy `#17598B`, blue `#0A6FA9`, light blue `#04B4E3`, teal `#2C89AA`, green `#008D36`, orange `#CE651B`,
red-orange `#E94E1B`, yellow `#FFED00` for highlights only), and this plan uses those tokens only.

## Approach

**One frame, Rassed's pieces inside it.** A new `DalilaChatPanel` is a section card with three slots: a header
(avatar tile, title, subtitle, optional actions), a scrolling turns region, and an anchored bottom region. The
guided `Conversation` fills it with #297's `ChatThread` (turns) and `ChatComposer` (with `VoiceMic` in its voice
slot); #297's assistant will later fill the same frame with its own thread and composer. No Rassed or #297
component is copied or edited; where their CSS needs a different look inside Dalila, a rule scoped under a
`.dalila-*` class overrides it.

**Two bubbles, no history store (recommended, Q1).** The thread shows the visitor's last input and Dalila's
current reply as one `ChatTurn` (`{ id, you: lastSaid, reply }`), which `ChatThread` draws as two bubbles. `lastSaid`
is ephemeral component state set when the visitor acts: the trimmed typed text, the pressed choice's displayed
label, the Start label, or the voice transcript. It is committed only when a new reply arrives, replaced on the next
one, never stored, never sent anywhere. While a turn is pending the thread shows only the new input and the
thinking indicator (`turns = []`, `thinking = { you: pendingSaid }`). On a refusal or an outage the previous turn
stays and the error shows in the dock. A reply with no known input (a resumed conversation after reload, a test's
`initialReply`) has `you: ""`; `ChatThread` still renders an empty visitor bubble, which a scoped rule hides
(`.dalila-chat .chat-msg-you:has(> p:empty) { display: none }`) until afi-39 skips it (request R1). History stays
#297's.

**Choices are pills inside Dalila's bubble; text goes through the composer.** `ChoiceButtons` renders
`button.wi-chip.dalila-choice` submit buttons in their own small `<form action={action}>` (the same three hidden
fields) inside the assistant bubble, and reports the label it sent (`onChoose`). A rule of specificity 0,3,0
(`.workspace .dalila-choices .dalila-choice`) beats the kit's 0,2,0 navy submit rule. The composer replaces both
the area `.field` and the first addendum's free-text `.field`; its label and placeholder follow the step (area:
`areaLabel`/`areaPlaceholder`; governorate and zone: `freeTextLabel`/`freeTextPlaceholder`; otherwise
`composerLabel`/`composerPlaceholder`), and the note under it is `areaNote` or `freeTextNote`. It is enabled at
every step once a reply exists (at `ranked` and `done` the back end answers typed text by replaying that step,
`platform/modules/dalila_conversation/service.py:316-319`; Q2). Before the first reply the send button is disabled
and the welcome card holds the Start button.

**The `assistant` class goes.** Dropping it from Dalila's markup ends the legal-form grid leak at the source; the
counter-override block and its test are replaced by a scoping test: no element Dalila renders carries the class
token `assistant`, and every selector in the five Dalila CSS files contains a `.dalila-` class.

**Cards and pins are one object.** `DalilaWorkspace` holds a `LotHighlight { hovered, selected }` (lot ids) and the
source of the last selection. Cards, map-list rows and pins all report hover (mouse enter/leave, focus/blur) and
select (click, Enter, Space; selecting the selected lot clears it), and all three draw the same state: the pin gets
`data-hovered`/`data-selected` and `aria-pressed`, the card and the row get the same attributes and `aria-pressed`
on their button. The engine gains `highlight(h)`, which only flips attributes on the existing marker elements (no
rebuild, no refit) and is re-applied after every `render`, since `render` rebuilds markers. Pins become
`role="button"` with `tabindex="0"` in rank order, so the keyboard reaches them; the map-list rows are a second
keyboard path. A selection made on the map or the list scrolls its card into view (`block: "nearest"`); a selection
made on a card moves nothing. A new ranked set clears the highlight. One highlight colour means "the lot you are
pointing at" everywhere: an orange (`--afi-orange`) ring on cards, rows and pins, which keeps at least 3:1 against
white and the map canvas; the selected pin's fill becomes `--afi-blue` (white text 5.4:1).

**One name for a lot (ruled).** Every surface a person reads names a lot by its number: card title
`lotLabel` ("Lot {number}"), list row `rankedItem` with `{lot}` = number, pin `aria-label` `rankMarker` with
`{lot}` = number (the pin's visible text stays the rank, which the card's rank badge repeats in the same navy
circle), and the table's row header. The id stays in `data-lot`, React keys, and API calls. The number comes from
`RankedLot.lot_number` for the three ranked surfaces and from `LotOnMap.lot_number` for the table; both are the same
database column (Current state). A missing or blank number shows the "no number" text (`lotNoNumber`,
`rankedItemNoNumber`, `rankMarkerNoNumber`, map `lotNoNumber`), never the id. A map list row adds the zone name when
the ranked lots span more than one zone.

**Map panel as a card with a header.** `section.dalila-map` becomes a card: `header.dalila-map-head` with the
title and the compact legend key, then the canvas, the notes (`p.dalila-note[role=note]`: "N ranked lots are not on
the map: the list says why", plus the existing zone and not-drawn notes), the ranked list (no list marker, finding
d), the zone chips (`wi-chip`, unchanged behaviour), and the data table in its own component: the visible caption
is dropped to `visually-hidden` (finding c), the scroll wrapper gets `max-block-size: 20rem; overflow: auto`
(finding e), and a scoped row-header rule restores normal weight and colour (the faint "05").

**Layout.** At 960 px and wider: chat and map side by side (`minmax(0, 5fr) minmax(0, 6fr)`), the chat panel a fixed
height (`clamp(32rem, calc(100dvh - var(--topbar-height) - 9rem), 60rem)`) with an inner scroll so the composer
stays anchored, the map column sticky under the topbar. Below 960 px: one column, chat first (DOM order), the panel
at natural height with a sticky dock. Everything uses logical properties, so Arabic mirrors without extra rules.
Phone shell (shared, flagged): under 40rem the switcher shows short codes (FR, ع, EN, DE, TR) with the full name kept
for assistive tech, `.topbar-tools` wraps, the date chip hides, and the sidebar strip drops its group label, brand
text and avatar.

**Guarantees, each with a test:**

1. *Facts unchanged:* every number, name and sentence on screen is the API's value or a catalogue string; the
   conversation tests compare the rendered reply text, area, score and requested area with the fixture
   (`V8 test_reply_text_and_figures_shown_as_sent`, `V6 test_stats_show_api_values`).
2. *One lot name:* for one reply, cards, list, pins and table show the same lot number and never the id
   (`V11 test_four_surfaces_name_the_lot_by_number`, `test_four_surfaces_without_number_never_show_the_id`).
3. *Linked state:* hovering or selecting any of card, row or pin marks the other two, and only that lot
   (`V10 test_card_hover_highlights_pin_and_row`, `test_pin_select_selects_card_and_row`,
   `test_new_ranked_set_clears_highlight`).
4. *No leak:* no Dalila element carries the class token `assistant`; every Dalila CSS selector is `.dalila-` scoped
   (`V8 test_no_assistant_class_token`, `V10 test_every_dalila_selector_is_scoped`).
5. *Contrast:* the token pairs Dalila uses meet AA (text 4.5:1, non-text 3:1), and no Dalila CSS uses `--ink-faint`
   (`V13 test_text_pairs_meet_aa`, `test_non_text_pairs_meet_3_to_1`, `V10 test_no_faint_ink_in_dalila_css`).
6. *Keyboard:* every pin, card and row is reachable by Tab in rank order and selectable by Enter and Space
   (`V3 test_pins_are_buttons_in_rank_order`, `test_enter_and_space_select_pin`, `V6
   test_card_button_selects_on_click`, `V5 test_row_button_selects`).
7. *Rassed unchanged:* no file under `components/chat/`, `components/rassed/`, `app/[locale]/(rassed)/`, and no
   `globals.css` or `console-*.css` other than `console.css` is edited; the full suite stays green (1359 at head).

Rejected: forking `ChatThread` to skip the empty visitor bubble (ruled out; scoped CSS plus request R1); a
`<select>` locale dropdown (needs client navigation logic in the shared shell; short codes are CSS only, Q4); a
sidebar drawer (needs client state in a server component; Q5); deriving the ranked lots' numbers from the zone-lots
payload on the screen (the back end now sends `lot_number`, ruled).

## Order with the first addendum

**Recommended: run this plan after the first addendum is fully built (A1-A5, W1, W2, and its lot-number unit).**
The two web changes then merge with no conflict, file by file:

| File | First addendum | This plan |
| --- | --- | --- |
| `web/messages/*.json` | W1 adds four keys after `areaValue` in `dalila.conversation` | V1 adds keys at the END of `dalila.conversation` and `dalila.map`, and changes `lotLabel` |
| `web/lib/dalila-conversation.ts` | W2 adds `requested_area` to `Reply` | V2 adds `lot_number?: string \| null` to `RankedLot` (only if the lot-number unit did not) |
| `web/components/dalila/conversation.tsx` | W2 adds the area line and a free-text `.field` | V8 rewrites the render: keeps W2's area line markup verbatim inside the reply bubble, replaces both `.field`s by the composer, keeps W2's message keys |
| `web/tests/dalila-conversation-free-text.test.tsx` | W2 creates it | V8 rewrites its field tests for the composer; its area-line tests stay as they are |
| `web/app/[locale]/(dalila)/dalila/actions.ts` | W2: a pressed choice wins over typed text | not touched (choice forms carry no text, the composer no choice) |
| `ranked-lots.tsx` | not touched (first addendum "Not changed") | V6 |

If the lot-number unit is not built, V2 still adds the optional field and every ranked surface shows the "no
number" texts: correct, but poor. Do not ship this plan without it.

With #297 (afi-39): its later edits to `dalila-workspace.tsx`, `dalila-workspace.test.tsx` and an `assistant` block
first in `dalila` merge with V1 and V10 textually (different blocks). Its assistant renders a `DalilaChatPanel`
inside `.dalila-workspace-chat` (Shared definitions, "Slot API for #297").

## Shared definitions (verbatim; units must use these exact names)

### `web/lib/dalila-lot-name.ts` (V2, new)

```ts
/** The lot number a person reads, or null when the record has none; never the database id. */
export function lotNumberOf(value: string | null | undefined): string | null;
// trims; returns null for null, undefined, "" and whitespace-only
```

### `web/lib/dalila-highlight.ts` (V2, new)

```ts
/** The lot under the pointer or focus, and the lot picked, by lot id. */
export interface LotHighlight { hovered: number | null; selected: number | null }
export const NO_HIGHLIGHT: LotHighlight = { hovered: null, selected: null };
export type LotSelectSource = "card" | "map" | "list";
/** Selecting the selected lot clears it. */
export function toggleLot(selected: number | null, lotId: number): number | null;
/** The ranked lot ids in order, as a key that changes when the ranked set changes. */
export function rankedKey(ranked: readonly { lot_id: number }[]): string; // e.g. "901,902,903", "" when empty
```

### Types (V2)

- `web/lib/dalila-conversation.ts`, `interface RankedLot`, after `max_score`: `lot_number?: string | null;`
  (absent and null mean "no number").
- `web/lib/dalila-map-types.ts`: `RankPin` and `RankRow` each gain `lot_number: string | null` (value:
  `lotNumberOf(ranked.lot_number)`). `LotRow` is unchanged.

### Engine (V3), `web/components/dalila/map-engine.ts`

```ts
export interface MapEngine {
  render(view: MapView): void;
  highlight(h: LotHighlight): void; // flips attributes on existing markers; kept and re-applied after render
  destroy(): void;
}
interface MountOptions { /* existing */ onPinHover: (lotId: number | null) => void; onPinSelect: (lotId: number) => void }
```

Marker element: `div.dalila-rank-marker`, `role="button"`, `tabindex="0"`, `aria-label` = `labels.rankMarker(pin)`,
`aria-pressed` = `"true"` when selected else `"false"`, `data-hovered="true"` only when hovered, `data-selected="true"`
only when selected, existing `data-rank`, `data-lot`, `data-approximate`; text = rank. Events: `mouseenter` and
`focus` → `onPinHover(lot_id)`; `mouseleave` and `blur` → `onPinHover(null)`; `click` → `onPinSelect(lot_id)`;
`keydown` Enter or Space → `preventDefault()` then `onPinSelect(lot_id)`.

### Component props

```ts
// web/components/dalila/chat-panel.tsx (V4, new)
export interface DalilaChatPanelProps {
  title: string;                 // header h3
  subtitle?: string;             // header line under the title
  headerActions?: ReactNode;     // inline-end of the header (e.g. #297's mode switch)
  thread: ReactNode;             // the scrolling turns region (a ChatThread)
  composer: ReactNode;           // the anchored bottom region (a ChatComposer, notes, errors)
  footer?: ReactNode;            // under the dock, outside the scroll (humans-decide line)
  busy?: boolean;                // aria-busy on the section
  className?: string;            // added to the root, e.g. "dalila-conversation"
}
export function DalilaChatPanel(props: DalilaChatPanelProps): JSX.Element;
```

Markup: `section.dalila-chat{.className}[aria-labelledby=<useId>][aria-busy]` >
`header.dalila-chat-head` (`span.dalila-chat-avatar[aria-hidden] > ConsoleIcon name="dalila" size=20`,
`div.dalila-chat-heading > h3#id + p.dalila-chat-subtitle?`, `div.dalila-chat-actions?`) >
`div.dalila-chat-scroll[role=region][tabindex=0][aria-labelledby=id]` (thread) > `div.dalila-chat-dock` (composer) >
`footer.dalila-chat-foot?`. No ancestor rule sets `overflow: hidden` (the mic popover must not be clipped).

```ts
// ChoiceButtons (V7)
{ choices: ChoiceOption[]; language: Lang; t: Translate; disabled: boolean; onChoose?: (label: string) => void }
// markup: fieldset.dalila-choices[aria-label=choicesLabel] > button.wi-chip.dalila-choice[type=submit][name=choice]
//         [value=key][data-choice=key][disabled]; onClick calls onChoose(labelOf(option, language)); null when empty

// RankedLots (V6)
{ ranked; candidates; outcome; t; locale; highlight?: LotHighlight; onLotHover?: (lotId: number | null) => void;
  onLotSelect?: (lotId: number) => void; scrollToSelected?: boolean }

// MapRankedList (V5)
{ rows: RankRow[]; t; highlight?: LotHighlight; onLotHover?: (lotId: number | null) => void;
  onLotSelect?: (lotId: number) => void }
// MapDataTable (V5, new file map-data-table.tsx)
{ lotRows: LotRow[]; t }

// DalilaMapProps (V9) gain
highlight?: LotHighlight; onLotHover?: (lotId: number | null) => void;
onLotSelect?: (lotId: number, from: "map" | "list") => void;

// Conversation (V8) gains
highlight?: LotHighlight; onLotHover?: (lotId: number | null) => void; onLotSelect?: (lotId: number) => void;
scrollToSelected?: boolean;
```

### Slot API for #297 (tell afi-39)

`DalilaChatPanel` (`web/components/dalila/chat-panel.tsx`) is the frame. #297's assistant renders
`<DalilaChatPanel className="dalila-assistant" title={…} thread={<ChatThread … />} composer={<ChatComposer … />}
footer={…} busy={…} />` inside `div.dalila-workspace-chat` in `dalila-workspace.tsx`, either instead of or next to
`<Conversation>`; a guided/assistant switch, if wanted, goes in `headerActions`. The panel owns layout only: height,
inner scroll, anchored dock, header, card look. It holds no state and imports nothing from `lib/dalila-*`.

### Markup hooks kept for tests

`data-testid="dalila-page"`, `dalila-count`, `dalila-no-lot`, `dalila-card-head`, `dalila-requested-area` (W2),
`li[data-lot][data-rank]` on cards and on `.dalila-map-ranked` rows, `tr[data-lot][data-status]` in the table.
New: `data-testid="dalila-composer"` on `div.dalila-composer` (wraps the composer, `data-step` = reply step or
`start`), `data-testid="dalila-welcome"`.

### CSS class names (all new ones `.dalila-*`)

- Panel (V4, `dalila-chat-panel.css`): `.dalila-chat`, `.dalila-chat-head`, `.dalila-chat-avatar`,
  `.dalila-chat-heading`, `.dalila-chat-subtitle`, `.dalila-chat-actions`, `.dalila-chat-scroll`,
  `.dalila-chat-dock`, `.dalila-chat-foot`.
- Conversation (V8, `dalila-conversation.css`): `.dalila-conversation`, `.dalila-welcome`, `.dalila-reply`,
  `.dalila-choices`, `.dalila-choice`, `.dalila-composer`, `.dalila-composer-note`, `.dalila-requested-area` (W2).
- Cards (V6, new `dalila-lot-cards.css`, imported by `ranked-lots.tsx`): `.dalila-lots`, `.dalila-lots-count`,
  `.dalila-lot-list`, `.dalila-lot-card`, `.dalila-lot-head`, `.dalila-rank-badge`, `.dalila-lot-name`,
  `.dalila-lot-select`, `.dalila-lot-stats`, `.dalila-stat`.
- Map (V9, `dalila-map.css`): existing names plus `.dalila-map-head`, `.dalila-note`, `.dalila-map-ranked-row`
  (row button), `.dalila-map-ranked-zone`.
- Workspace (V10, new `dalila-workspace.css`, imported by `dalila-workspace.tsx`): `.dalila-workspace`,
  `.dalila-workspace-chat`, `.dalila-workspace-map`, `.dalila-page-head`, `.dalila-page-icon`.
- Shell (V12, `console.css`): `.locale-name`, `.locale-code`.

### Colours (tokens only; V13 checks them)

| Use | Foreground | Background | Minimum |
| --- | --- | --- | --- |
| body text | `--ink` | `--white` | 4.5 |
| secondary text, notes, captions, counter override | `--ink-soft` | `--white` | 4.5 |
| visitor bubble text | `--ink` | `#eaf1f8` | 4.5 |
| rank badge and pin text | `--white` | `--afi-navy-deep` | 4.5 |
| selected pin text | `--white` | `--afi-blue` | 4.5 |
| selected pill text | `--white` | `--afi-navy` | 4.5 |
| highlight ring | `--afi-orange` | `--white` | 3 |
| highlight ring on map | `--afi-orange` | `#eef2f6` (canvas) | 3 |
| focus ring | `--ochre` | `--white` | 3 |
| focus ring on map | `--ochre` | `#eef2f6` | 3 |

Values are read from the CSS: `--afi-*`, `--white`, `--ochre` from `web/app/globals.css`; `--ink`, `--ink-soft`
from `web/app/console-kit.css` (it loads after `console.css` and wins).

### Message keys (V1 adds; French is the source, all five locales exact)

`dalila.conversation` (append after `voiceHeard`, except `lotLabel` which is changed in place):

| Key | fr | ar | en | de | tr |
| --- | --- | --- | --- | --- | --- |
| `lotLabel` (changed: `{id}` → `{number}`) | `Lot {number}` | `القطعة {number}` | `Lot {number}` | `Los {number}` | `Parsel {number}` |
| `lotNoNumber` | `Lot sans numéro` | `قطعة دون رقم` | `Unnumbered lot` | `Los ohne Nummer` | `Numarasız parsel` |
| `selectLotHint` | `Le montrer sur la carte` | `إظهارها على الخريطة` | `Show it on the map` | `Auf der Karte zeigen` | `Haritada göster` |
| `panelTitle` | `Conversation avec Dalila` | `محادثة مع دليلة` | `Chat with Dalila` | `Gespräch mit Dalila` | `Dalila ile sohbet` |
| `panelSubtitle` | `Gouvernorat, zone, surface : le code classe les lots.` | `الولاية، المنطقة، المساحة : النظام يرتّب القطع آليا.` | `Governorate, zone, area: code ranks the lots.` | `Gouvernorat, Zone, Fläche: Der Code reiht die Lose.` | `Vilayet, bölge, yüzölçümü: parselleri kod sıralar.` |
| `you` | `Vous` | `أنتم` | `You` | `Sie` | `Siz` |
| `assistantName` | `Dalila` | `دليلة` | `Dalila` | `Dalila` | `Dalila` |
| `thinking` | `Dalila prépare la réponse` | `دليلة تحضّر الإجابة` | `Dalila is preparing the answer` | `Dalila bereitet die Antwort vor` | `Dalila yanıtı hazırlıyor` |
| `composerLabel` | `Votre message` | `رسالتكم` | `Your message` | `Ihre Nachricht` | `Mesajınız` |
| `composerPlaceholder` | `Écrivez votre message` | `اكتبوا رسالتكم` | `Type your message` | `Schreiben Sie Ihre Nachricht` | `Mesajınızı yazın` |
| `welcomeTitle` | `Bonjour, je suis Dalila` | `مرحبا، أنا دليلة` | `Hello, I am Dalila` | `Hallo, ich bin Dalila` | `Merhaba, ben Dalila` |
| `welcomeBody` | `Je vous aide à trouver un lot dans une zone industrielle, en trois questions.` | `أساعدكم على إيجاد قطعة في منطقة صناعية، في ثلاثة أسئلة.` | `I help you find a lot in an industrial zone, in three questions.` | `Ich helfe Ihnen in drei Fragen, ein Los in einer Industriezone zu finden.` | `Üç soruda bir sanayi bölgesinde parsel bulmanıza yardım ediyorum.` |

`dalila.map` (append after `controls`; V1 adds the same four names to `FR_MAP_KEYS`):

| Key | fr | ar | en | de | tr |
| --- | --- | --- | --- | --- | --- |
| `rankedItemNoNumber` | `Rang {rank} : lot sans numéro` | `الترتيب {rank} : قطعة دون رقم` | `Rank {rank}: unnumbered lot` | `Rang {rank}: Los ohne Nummer` | `Sıra {rank}: numarasız parsel` |
| `rankMarkerNoNumber` | `Lot classé au rang {rank}, sans numéro` | `قطعة مرتّبة في المرتبة {rank}، دون رقم` | `Lot ranked {rank}, unnumbered` | `Los auf Rang {rank}, ohne Nummer` | `{rank}. sırada sıralanan numarasız parsel` |
| `lotNoNumber` | `sans numéro` | `دون رقم` | `unnumbered` | `ohne Nummer` | `numarasız` |
| `notPlacedNote` | see below | see below | see below | see below | see below |

`notPlacedNote` (ICU, argument `count`):

- fr: `{count, plural, one {# lot classé n’est pas sur la carte : la liste dit pourquoi.} other {# lots classés ne sont pas sur la carte : la liste dit pourquoi.}}`
- ar: `{count, plural, zero {كل القطع المرتّبة على الخريطة.} one {قطعة مرتّبة واحدة ليست على الخريطة : القائمة تبيّن السبب.} two {قطعتان مرتّبتان ليستا على الخريطة : القائمة تبيّن السبب.} few {# قطع مرتّبة ليست على الخريطة : القائمة تبيّن السبب.} many {# قطعة مرتّبة ليست على الخريطة : القائمة تبيّن السبب.} other {# قطعة مرتّبة ليست على الخريطة : القائمة تبيّن السبب.}}`
- en: `{count, plural, one {# ranked lot is not on the map: the list says why.} other {# ranked lots are not on the map: the list says why.}}`
- de: `{count, plural, one {# gereihtes Los ist nicht auf der Karte: Die Liste nennt den Grund.} other {# gereihte Lose sind nicht auf der Karte: Die Liste nennt den Grund.}}`
- tr: `{count, plural, one {# sıralı parsel haritada değil: nedeni listede.} other {# sıralı parsel haritada değil: nedeni listede.}}`

Unchanged keys reused with a new value passed: `dalila.map.rankedItem` and `rankMarker` receive `lot` = the lot
number; `dalila.conversation.rankLabel`, `areaValue`, `areaUnknown`, `scoreValue`, `start`, `send`, `areaLabel`,
`areaPlaceholder`, `areaNote`, `humansDecide`, `choicesLabel`, `rankedTitle`, `candidates`, `candidatesTop`,
`none`, `errors.*`, and W1's `requestedArea`, `freeTextLabel`, `freeTextPlaceholder`, `freeTextNote`.
`voiceHeard` stays in the catalogues (the transcript is now the visitor bubble; #297 may reuse the key).

## Work units

Every unit: module `web/`. Commands run from `web/`. No unit installs anything. "Fixture" means invented
synthetic data (lot ids in the 900s, numbers like `B7`, `05`, `C12`, zone names like `Zone Alpha`).

### V1: Messages and the map key list

- **Depends on:** the first addendum's W1 (same files, earlier).
- **Files:** `web/messages/fr.json`, `ar.json`, `en.json`, `de.json`, `tr.json`, `web/tests/dalila-locales.test.ts`.
- **Change:** apply the two key tables of Shared definitions exactly (append positions as stated; `lotLabel`
  changed in place in all five). Add `rankedItemNoNumber`, `rankMarkerNoNumber`, `lotNoNumber`, `notPlacedNote` to
  `FR_MAP_KEYS`.
- **Tests:** existing `tests/dalila-locales.test.ts` (placeholders, coverage, key list), `tests/i18n.test.ts`
  (fr/ar same keys, Arabic script), `tests/dalila-arabic-plurals.test.ts`. Add to `dalila-locales.test.ts`:
  `test_lot_label_takes_number_not_id` (every locale's `lotLabel` has argument `number` and not `id`).
- **Done when:** `npx vitest run tests/dalila-locales.test.ts tests/i18n.test.ts tests/i18n-messages.test.ts
  tests/dalila-arabic-plurals.test.ts` is green. (`ranked-lots.tsx` still passes `id` until V6; the static
  ranked-lots test may show `Lot {number}` text until then: expected red-by-design, see waves.)

### V2: Lot number and highlight in the view model

- **Depends on:** the first addendum's W2 (`dalila-conversation.ts`, earlier).
- **Files:** `web/lib/dalila-lot-name.ts` (new), `web/lib/dalila-highlight.ts` (new),
  `web/lib/dalila-conversation.ts`, `web/lib/dalila-map-types.ts`, `web/lib/dalila-map-view.ts`,
  `web/tests/dalila-lot-name.test.ts` (new), `web/tests/dalila-map-view.test.ts`.
- **Change:** create the two modules exactly as in Shared definitions. Add `lot_number?: string | null` to
  `RankedLot` unless already present. Add `lot_number: string | null` to `RankPin` and `RankRow`; in
  `buildMapView` (`dalila-map-view.ts:243-262`) set both to `lotNumberOf(lot.lot_number)`. Nothing else in the
  view changes (fit key, offsets, reasons).
- **Tests:** `dalila-lot-name.test.ts`: `test_number_kept_trimmed` (`" 05 "` → `"05"`), `test_leading_zero_kept`
  (`"05"` stays `"05"`, not `5`), `test_null_undefined_blank_give_null` (`null`, `undefined`, `""`, `"  "`),
  `test_toggle_selects_then_clears` (`toggleLot(null, 901)` → 901, `toggleLot(901, 901)` → null,
  `toggleLot(901, 902)` → 902), `test_ranked_key_changes_with_set` (order matters; empty → `""`).
  `dalila-map-view.test.ts`: `test_pins_and_rows_carry_lot_number`, `test_missing_lot_number_is_null_on_pins_and_rows`
  (absent, null, blank), and the existing tests updated only where they deep-equal a pin or a row.
- **Done when:** `npx vitest run tests/dalila-lot-name.test.ts tests/dalila-map-view.test.ts
  tests/dalila-map-types.test.ts tests/dalila-conversation.test.ts` is green.

### V3: Engine highlight and keyboard pins

- **Depends on:** none at run time (uses only the `LotHighlight` shape; if V2 has not landed in the same wave,
  use `import type { LotHighlight } from "@/lib/dalila-highlight"`, erased at run time; the wave-1 typecheck checks it).
- **Files:** `web/components/dalila/map-engine.ts`, `web/tests/dalila-map-engine.test.ts`,
  `web/tests/fake-maplibre.ts` (only if a test needs a helper; markers are already reachable through
  `options.element`).
- **Change:** as in Shared definitions (Engine). Store the last highlight; `apply()` re-applies it after rebuilding
  markers. `highlight()` before load or after destroy is a no-op that still stores the value. Listeners are attached
  to each marker element at creation (they die with the element on rebuild). Fixtures that build `RankPin` add
  `lot_number`.
- **Tests (happy-dom, fake maplibre):** `test_pins_are_buttons_in_rank_order` (role, tabindex 0, DOM order = rank),
  `test_highlight_marks_only_that_pin` (hovered and selected attributes, `aria-pressed`),
  `test_highlight_survives_render` (render again → same attributes, and `fitCalls` unchanged),
  `test_highlight_does_not_rebuild_markers` (marker count and element identity unchanged by `highlight`),
  `test_mouse_and_focus_report_hover` (enter/focus → id, leave/blur → null), `test_click_selects_pin`,
  `test_enter_and_space_select_pin` (and `preventDefault` called on Space), `test_other_keys_do_nothing`,
  `test_highlight_unknown_lot_is_noop`, `test_highlight_after_destroy_is_noop`. Existing engine tests stay green.
- **Done when:** `npx vitest run tests/dalila-map-engine.test.ts` is green.

### V4: The chat panel frame

- **Depends on:** none.
- **Files:** `web/components/dalila/chat-panel.tsx` (new), `web/components/dalila/dalila-chat-panel.css` (new,
  imported by `chat-panel.tsx`), `web/tests/dalila-chat-panel.test.tsx` (new),
  `web/tests/dalila-chat-panel-css.test.ts` (new).
- **Change:** `DalilaChatPanel` as in Shared definitions; mark the file "use client" (it calls `useId`). CSS, all logical properties, all selectors under `.dalila-chat`:
  card (`background: var(--white); border: 1px solid var(--line); border-radius: var(--radius-panel)`), grid rows
  `auto minmax(0, 1fr) auto auto`; header (avatar 2.5rem tile `var(--afi-navy)` with white icon, h3 `1rem/800`,
  subtitle `var(--step--1)` `var(--ink-soft)`); `@media (min-width: 960px)` fixed block size as in Approach and
  `.dalila-chat-scroll { overflow-y: auto; overscroll-behavior: contain }`; below that, `.dalila-chat-dock
  { position: sticky; inset-block-end: 0; background: var(--white) }`; scoped overrides
  `.dalila-chat .chat-thread { max-width: none; margin-inline: 0; padding: var(--space-4) }`,
  `.dalila-chat .chat-msg-you:has(> p:empty) { display: none }`, `.dalila-chat .chat-count { color: var(--ink-soft) }`;
  `.dalila-chat-scroll:focus-visible { outline: 2px solid var(--ochre); outline-offset: -2px }`. No
  `overflow: hidden` on `.dalila-chat` or `.dalila-chat-dock`.
- **Tests:** `dalila-chat-panel.test.tsx` (static): `test_slots_render_in_order` (header, scroll region with thread,
  dock with composer, footer), `test_heading_labels_section_and_scroll_region`, `test_scroll_region_is_focusable`,
  `test_optional_parts_absent` (no subtitle, actions or footer elements when not given), `test_busy_sets_aria_busy`,
  `test_class_name_added`. `dalila-chat-panel-css.test.ts`: `test_empty_visitor_bubble_hidden`,
  `test_inner_scroll_only_on_wide_screens`, `test_dock_sticky_on_narrow_screens`, `test_no_overflow_hidden_on_panel`,
  `test_counter_uses_soft_ink`, `test_logical_properties_only`.
- **Done when:** `npx vitest run tests/dalila-chat-panel.test.tsx tests/dalila-chat-panel-css.test.ts` is green.

### V5: Map list, legend and data table components

- **Depends on:** V1 (keys), V2 (`RankRow.lot_number`, `lotNumberOf`, `LotHighlight`).
- **Files:** `web/components/dalila/map-ranked-list.tsx`, `web/components/dalila/map-legend.tsx`,
  `web/components/dalila/map-data-table.tsx` (new), `web/tests/dalila-map-legend.test.tsx`,
  `web/tests/dalila-map-data-table.test.tsx` (new).
- **Change:**
  - `MapRankedList`: props as in Shared definitions. Above the list, when any row has `placed === false`,
    `p.dalila-note[role=note]` with `notPlacedNote` (`count` = number of unplaced rows). Keep `<ol>` (empty list: no
    `<ol>`, as today) with `li[data-rank][data-lot][data-placed][data-approximate][data-reason]` (attribute order
    kept) plus `data-hovered`/`data-selected` like the pins; each `li` holds
    `button.dalila-map-ranked-row[type=button][aria-pressed]` whose text is `rankedItem` (`lot` = number) or
    `rankedItemNoNumber`, then the existing approximate and reason spans, then `span.dalila-map-ranked-zone` with the
    zone name only when the rows span more than one distinct `zone_code`. Mouse enter/leave and focus/blur call
    `onLotHover`; click calls `onLotSelect`.
  - `MapLegend`: render only the key list and its notes (`p.dalila-legend-note`, `p.dalila-legend-zones`,
    `p.dalila-legend-notdrawn`, each also carrying class `dalila-note`); the `details` table moves out. Props
    unchanged.
  - `MapDataTable` (new): `details.dalila-map-data > summary{dataTitle} + div.dalila-map-data-scroll > table >
    caption.visually-hidden{dataTitle}` and the existing columns and rows (`tr[data-lot][data-status]`); the row
    header shows `lotNumberOf(row.lot_number) ?? t("lotNoNumber")`, never `lot_id`.
- **Tests:** update `dalila-map-legend.test.tsx` (list text now uses numbers; fixtures add `lot_number`; the table
  assertions move to the new file) and add `test_list_has_no_double_numbering_text` (row text starts with the
  message, and the CSS hook for `list-style: none` is checked in V9), `test_row_button_selects`,
  `test_row_hover_reports_lot`, `test_row_marks_highlight`, `test_not_placed_note_counts_unplaced`,
  `test_no_note_when_all_placed`, `test_zone_shown_only_when_zones_differ`, `test_row_without_number`.
  `dalila-map-data-table.test.tsx`: `test_caption_visually_hidden_summary_visible` (the visible text appears once),
  `test_row_header_is_lot_number`, `test_row_without_number_shows_no_number_text_not_id`,
  `test_rows_keep_data_attributes`, `test_arabic_table_rtl` (`ar` catalogue).
- **Done when:** `npx vitest run tests/dalila-map-legend.test.tsx tests/dalila-map-data-table.test.tsx` is green.

### V6: Ranked lots as cards

- **Depends on:** V1, V2.
- **Files:** `web/components/dalila/ranked-lots.tsx`, `web/components/dalila/dalila-lot-cards.css` (new, imported
  by `ranked-lots.tsx`), `web/tests/dalila-ranked-lots.test.tsx`,
  `web/tests/dalila-ranked-lots-interaction.test.tsx` (new).
- **Change:** props as in Shared definitions. Rename the exported `lotName` (zone name) to `zoneNameOf` (no other
  importer exists). Markup: empty + `none_found` → `p.panel.panel-empty[role=status][data-testid=dalila-no-lot]`
  as today; otherwise `section.dalila-lots[aria-label=rankedTitle] > p.dalila-lots-count[data-testid=dalila-count]
  + ol.dalila-lot-list > li.dalila-lot-card[data-lot][data-rank][data-hovered?][data-selected?]` holding
  `div.dalila-lot-head[data-testid=dalila-card-head]` (`span.dalila-rank-badge[aria-hidden]{rank}`,
  `span.visually-hidden{rankLabel}`, `h4.dalila-lot-name > button.dalila-lot-select[type=button][aria-pressed]
  [aria-describedby=<hint id>]{lotLabel(number) or lotNoNumber}`, `span.visually-hidden#hint{selectLotHint}`), then
  `ul.dalila-lot-stats > li.dalila-stat` ×3 (zone name via `zoneNameOf`; `areaValue`/`areaUnknown`; `scoreValue`,
  formatting exactly as today). Mouse enter/leave on the `li` and focus/blur on the button call `onLotHover`;
  click calls `onLotSelect`. When `scrollToSelected` and `highlight.selected` changes to a lot in the list, that
  card calls `scrollIntoView({ block: "nearest" })` if the method exists. CSS: card `var(--white)`, `1px solid
  var(--line)`, `var(--radius-panel)`; rank badge 1.75rem navy-deep circle with white text (same look as the pin);
  stat chips `inline-flex`, `var(--navy-tint)` ground, `var(--ink)` text, `var(--radius-pill)`; the select button
  stretched over the card (`::after { content: ""; position: absolute; inset: 0 }`, card `position: relative`);
  hovered or selected: `box-shadow: 0 0 0 2px var(--afi-orange)`; `:focus-visible` ring `var(--ochre)`;
  `prefers-reduced-motion` drops transitions; logical properties only.
- **Tests:** update `dalila-ranked-lots.test.tsx` for the new markup (count, head, `data-lot`, RTL wrapper) and add
  `test_title_is_lot_number_not_id`, `test_no_number_text_when_missing`, `test_stats_show_api_values` (zone, area
  formatted with `formatNumber`, score/max exactly as sent), `test_rank_badge_and_hidden_rank_label`,
  `test_no_price_or_availability_rendered` (none of the words for price/rent/available in the fr catalogue output
  beyond the fixture's own values). `dalila-ranked-lots-interaction.test.tsx` (happy-dom):
  `test_card_button_selects_on_click`, `test_card_hover_reports_lot` (enter/leave), `test_card_focus_reports_lot`,
  `test_highlight_marks_card`, `test_scrolls_selected_card_only_when_asked`.
- **Done when:** `npx vitest run tests/dalila-ranked-lots.test.tsx tests/dalila-ranked-lots-interaction.test.tsx`
  is green.

### V7: Choice pills

- **Depends on:** V1 (renders the catalogue in tests).
- **Files:** `web/components/dalila/choice-buttons.tsx`, `web/tests/dalila-choice-buttons.test.tsx` (new).
- **Change:** markup and props as in Shared definitions. Labels stay `labelOf(option, language)`. No CSS here
  (V8 writes the pill rules in `dalila-conversation.css`).
- **Tests:** `test_pills_are_named_submit_buttons` (`type=submit`, `name=choice`, `value=key`, classes `wi-chip
  dalila-choice`, no `ack-submit`), `test_on_choose_gets_displayed_label` (happy-dom click; Arabic label in `ar`),
  `test_disabled_pills`, `test_no_choices_renders_nothing`.
- **Done when:** `npx vitest run tests/dalila-choice-buttons.test.tsx` is green.

### V8: The conversation in the panel

- **Depends on:** V1, V4, V6, V7, and the first addendum's W2.
- **Files:** `web/components/dalila/conversation.tsx`, `web/components/dalila/dalila-conversation.css`,
  `web/tests/dalila-conversation-screen.test.tsx`, `web/tests/dalila-conversation-ranked.test.tsx`,
  `web/tests/dalila-conversation-free-text.test.tsx` (from W2), `web/tests/dalila-conversation-chat.test.tsx` (new),
  `web/tests/dalila-conversation-css.test.ts` (new).
- **Change:**
  - Root: `<DalilaChatPanel className="dalila-conversation" title={panelTitle} subtitle={panelSubtitle}
    busy={busy} thread={…} composer={…} footer={<p className="dashboard-foot">{humansDecide}</p>} />` where
    `busy = pending || speaking || resuming`. No element carries the class `assistant`.
  - State added: `lastSaid` (string, ""), a `pendingSaid` ref, a `turnId` counter incremented whenever a new reply
    is applied (typed/choice reply effect, voice reply, resume). `pendingSaid` is set by `ChatComposer.onSubmit`
    (trimmed text), `ChoiceButtons.onChoose`, the Start button (`start` label) and `onSpoken` (transcript). When a
    reply is applied from the visitor's action, `lastSaid = pendingSaid`; when it comes from resume or
    `initialReply`, `lastSaid = ""`. An error leaves `lastSaid` and the shown reply as they were.
  - Thread: `<ChatThread className="dalila-thread" turns={busy || reply === null ? [] : [{ id: turnId, you:
    lastSaid, reply }]} thinking={resuming ? { steps: t("resuming") } : pending || speaking ? { you: pendingSaid }
    : false} welcome={…} avatar={<ConsoleIcon name="dalila" size={18} />} labels={{ you, assistant:
    assistantName, thinking }} renderAssistant={…} />`. Welcome (`div.dalila-welcome[data-testid=dalila-welcome]`):
    `welcomeTitle` (h4), `welcomeBody`, and a `<form action={action}>` with the hidden fields and the existing
    Start button (`type=submit name=choice value="flow:restart" className="ack-submit" disabled={!device}`).
    `renderAssistant` (`div.dalila-reply`): `p.reply-text[data-model-written]`, `p.reply-caption`, `TagChips`,
    W2's area line unchanged, `RankedLots` (passing `highlight`, `onLotHover`, `onLotSelect`, `scrollToSelected`),
    then a `<form action={action}>` with the three hidden fields and `ChoiceButtons` (`disabled={busy}`,
    `onChoose`).
  - Composer region: `div.dalila-composer[data-testid=dalila-composer][data-step]` holding `<ChatComposer
    name="text" maxLength={TEXT_MAX} placeholder=… defaultValue={state.text} hidden={{ device_id, conversation_id,
    language }} voice={<VoiceMic transport={transport} onTranscript={onSpoken} disabled={!device || busy} />}
    labels={{ send: t("send"), input: … }} disabled={!device || busy || reply === null} action={action}
    onSubmit={…} />` (label and placeholder per step as in Approach), then `p.dalila-composer-note` (`areaNote` at
    `area`, `freeTextNote` at `governorate`/`zone`, none otherwise), then the two `p.ack-error[role=alert]` as
    today. The `p.dalila-voice` paragraph and the `heard` caption go (the transcript is the visitor bubble).
  - CSS: delete the `.workspace .assistant.dalila-conversation > form …` blocks and the `.ranked*` rules; keep and
    rescope `.dalila-conversation .reply-text`, `.reply-caption` (`var(--ink-soft)`), `.tag-list`, `.tag-chip`,
    `.dalila-requested-area`; add `.dalila-conversation .dalila-choices { display: flex; flex-wrap: wrap; gap:
    0.5rem; border: 0; padding: 0; margin: 0 }`, pills `.workspace .dalila-choices .dalila-choice` resetting the kit
    look to the `wi-chip` look with tokens (`background: var(--white)`, `color: var(--ink)`, `border: 1px solid
    #dfe3e8`, `border-radius: var(--radius-pill)`, `min-height: 2.2rem`, `padding: 0 0.9rem`, `font-size: 0.8rem`,
    `font-weight: 600`), hover (under `@media (hover: hover)`) `border-color: var(--afi-navy); background:
    var(--navy-tint)`, `:focus-visible` ring `var(--ochre)`; welcome and composer note styles; logical properties
    only.
- **Tests:**
  - `dalila-conversation-chat.test.tsx` (happy-dom, actions mocked as in `tests/dalila-conversation-ranked.test.tsx`):
    `test_welcome_with_start_before_first_reply`, `test_start_shows_visitor_and_dalila_bubbles` (visitor bubble
    "Commencer", Dalila bubble with the reply text), `test_choice_label_becomes_visitor_bubble`,
    `test_typed_text_becomes_visitor_bubble_trimmed`, `test_voice_transcript_becomes_visitor_bubble`,
    `test_only_one_turn_after_two_replies` (no history), `test_pending_shows_input_and_thinking`,
    `test_error_keeps_previous_turn_and_shows_alert`, `test_resumed_reply_has_empty_visitor_bubble`,
    `test_reply_text_and_figures_shown_as_sent`, `test_composer_label_and_placeholder_follow_step` (governorate,
    zone, area, ranked), `test_composer_note_follows_step`, `test_send_disabled_before_first_reply`,
    `test_hidden_fields_on_every_form`, `test_no_assistant_class_token` (class attribute tokens, so
    `chat-msg-assistant` does not count), `test_mic_in_composer`, `test_arabic_panel` (`ar`, RTL text present).
  - `dalila-conversation-css.test.ts`: `test_choices_wrap_with_a_gap` (replaces the old test),
    `test_pill_rule_beats_kit_submit_rule` (selector `.workspace .dalila-choices .dalila-choice` exists with
    `background: var(--white)` and `border-radius: var(--radius-pill)`), `test_no_assistant_override_left`,
    `test_logical_properties_only`.
  - Update `dalila-conversation-screen.test.tsx`, `dalila-conversation-ranked.test.tsx` (submit through
    `form.chat-composer textarea[name=text]`, cards `.dalila-lot-card`) and `dalila-conversation-free-text.test.tsx`
    (field tests become composer tests: governorate/zone composer labelled `freeTextLabel`, area labelled
    `areaLabel`; area-line tests unchanged).
- **Done when:** `npx vitest run tests/dalila-conversation-chat.test.tsx tests/dalila-conversation-css.test.ts
  tests/dalila-conversation-screen.test.tsx tests/dalila-conversation-ranked.test.tsx
  tests/dalila-conversation-free-text.test.tsx tests/dalila-conversation-actions.test.ts` is green.

### V9: The map panel

- **Depends on:** V1, V2, V3, V5.
- **Files:** `web/components/dalila/dalila-map.tsx`, `web/components/dalila/dalila-map.css`,
  `web/tests/dalila-map.test.tsx`, `web/tests/dalila-map-css.test.ts`.
- **Change:**
  - Props as in Shared definitions. `rankMarker` label: `pin.lot_number === null ? t("rankMarkerNoNumber", { rank })
    : t("rankMarker", { rank, lot: pin.lot_number })`. Mount with `onPinHover` → `onLotHover` and `onPinSelect` →
    `onLotSelect(id, "map")` through refs (the engine mounts once). `useEffect(() => engine?.highlight(highlight ??
    NO_HIGHLIGHT), [engine, highlight, view])`.
  - Render order: `section.dalila-map` > `header.dalila-map-head` (`h3` title + `MapLegend`) > canvas or notice >
    `MapRankedList` (with highlight and handlers, `from = "list"`) > zone chips (unchanged) > `MapDataTable`.
  - CSS: remove `.dalila-workspace` rules and the 959px block's workspace part (V10 owns them; keep the canvas
    `min-block-size: 320px` under 959.98px here); card look on `.dalila-map` (as the chat panel); header layout
    (title then the legend key as a wrapping row, `var(--step--1)`); `.dalila-note` (`var(--step--1)`,
    `var(--ink-soft)`, italic except `[dir="rtl"]`/`:lang(ar)` normal, like `.plan-simulated`);
    `.dalila-map-ranked ol { list-style: none; padding-inline-start: 0 }`; row button reset (`type=button`, not
    caught by the kit) with hovered/selected ring `var(--afi-orange)`; `.dalila-map-data-scroll { max-block-size:
    20rem; overflow: auto }`; row header fix `.workspace .dalila-map-data table tbody th[scope="row"] { color:
    var(--ink); font-size: inherit; font-weight: 600; text-transform: none; letter-spacing: normal; padding-block:
    0.85rem }` (specificity 0,3,3 over the kit's 0,2,3); markers: `background: var(--afi-navy-deep)`, hovered or
    selected `box-shadow: 0 0 0 3px var(--afi-orange)` and `z-index: 2`, selected `background: var(--afi-blue)`,
    `:focus-visible` ring kept; keep `forced-colors` and reduced-motion blocks; replace hard-coded marker hex by
    tokens. Swatch colours stay as the existing test requires.
- **Tests:** `dalila-map.test.tsx`: fixtures give ranked lots a `lot_number`; update the label assertions to the
  number; add `test_header_holds_title_and_legend`, `test_highlight_prop_reaches_pins`,
  `test_pin_select_calls_on_lot_select_with_map`, `test_list_select_calls_on_lot_select_with_list`,
  `test_pin_label_without_number`. `dalila-map-css.test.ts`: delete `test_single_column_breakpoint_exists`,
  `test_conversation_form_overrides_the_legal_assistant_grid` and `test_choice_buttons_wrap_with_a_gap` (moved to
  V10 and V8); change `test_collapsed_table_has_no_overflow_only_its_wrapper_scrolls` to require `overflow: auto`
  and `max-block-size` on the wrapper; add `test_ranked_list_has_no_marker`, `test_row_header_rule_beats_kit`,
  `test_canvas_shrinks_on_narrow_screens`, `test_marker_highlight_uses_tokens`.
- **Done when:** `npx vitest run tests/dalila-map.test.tsx tests/dalila-map-css.test.ts tests/dalila-map-engine.test.ts`
  is green.

### V10: Workspace, page header and linked state

- **Depends on:** V8, V9 (and transitively everything before).
- **Files:** `web/components/dalila/dalila-workspace.tsx`, `web/components/dalila/dalila-workspace.css` (new,
  imported by `dalila-workspace.tsx`), `web/app/[locale]/(dalila)/dalila/page.tsx`,
  `web/tests/dalila-workspace.test.tsx`, `web/tests/dalila-map-demo.test.tsx`, `web/tests/dalila-css-scope.test.ts`
  (new).
- **Change:**
  - Workspace state: `highlight: LotHighlight` (NO_HIGHLIGHT) and `selectedFrom: LotSelectSource | null`.
    `onLotHover(id)` sets `hovered`; card select → `selected = toggleLot(selected, id)`, `selectedFrom = "card"`;
    map/list select → same with `"map"`/`"list"`. An effect on `rankedKey(ranked)` resets both. Pass to
    `Conversation` (`highlight`, `onLotHover`, `onLotSelect`, `scrollToSelected={selectedFrom !== "card"}`) and to
    `DalilaMap` (`highlight`, `onLotHover`, `onLotSelect`). DOM order unchanged: chat column first.
  - CSS (`dalila-workspace.css`): the two-column grid `minmax(0, 5fr) minmax(0, 6fr)`, `gap: var(--space-6)`,
    `align-items: start`, `min-inline-size: 0` on both columns; `@media (min-width: 960px)` the map column
    `position: sticky; inset-block-start: calc(var(--topbar-height) + var(--space-4))`; `@media (max-width:
    959.98px) { .dalila-workspace { grid-template-columns: minmax(0, 1fr); } }`; page head icon tile.
  - `page.tsx`: keep `div.register[data-testid=dalila-page]`, `section.register-head` (add class `dalila-page-head`),
    insert `span.dalila-page-icon[aria-hidden] > ConsoleIcon name="dalila"` before the `h2`; texts unchanged.
- **Tests:** `dalila-workspace.test.tsx`: update the composer selectors (`p.field` → the composer) and card class;
  add `test_card_hover_highlights_pin_and_row`, `test_pin_select_selects_card_and_row`,
  `test_row_select_selects_card_and_pin`, `test_selecting_selected_lot_clears`, `test_new_ranked_set_clears_highlight`,
  `test_map_selection_scrolls_card_card_selection_does_not` (spy on `scrollIntoView`), `test_page_header_icon_and_texts`.
  `dalila-map-demo.test.tsx`: update the card class, the composer input and the pin labels to lot numbers.
  `dalila-css-scope.test.ts` (reads `dalila-chat-panel.css`, `dalila-conversation.css`, `dalila-lot-cards.css`,
  `dalila-map.css`, `dalila-workspace.css`): `test_every_dalila_selector_is_scoped` (each comma-separated selector,
  inside or outside `@media`, contains a class starting `dalila-`), `test_no_physical_direction_properties` (all
  five), `test_no_faint_ink_in_dalila_css`, `test_single_column_breakpoint_exists` (moved here, reading
  `dalila-workspace.css`).
- **Done when:** `npx vitest run tests/dalila-workspace.test.tsx tests/dalila-map-demo.test.tsx
  tests/dalila-css-scope.test.ts` is green, then the full gate (waves).

### V11: Four surfaces, one lot name

- **Depends on:** V5, V6, V9.
- **Files:** `web/tests/dalila-lot-identity.test.tsx` (new).
- **Change:** tests only. One fixture: three ranked lots, ids 901-903, numbers `B7`, `05`, `C12` (none equal to an
  id), one zone; the zone-lots payload for that zone carries the same three lots with the same numbers plus one
  unranked lot. Render `RankedLots` (fr), and `DalilaMap` (happy-dom, fake maplibre, `initialZoneLots`, fire
  `load`).
- **Tests:** `test_four_surfaces_name_the_lot_by_number` (card `h4` text `Lot 05` for rank 2; list row text contains
  `lot 05`; pin rank 2 `aria-label` equals the catalogue's `rankMarker` with `{rank}`=2 and `{lot}`=`05` and its
  text is `2`; table row header for lot 902 is `05`), `test_four_surfaces_without_number_never_show_the_id`
  (numbers null on both payloads: no surface text contains `901`, `902` or `903`; ids still in `data-lot`),
  `test_leading_zero_survives_everywhere` (`05`, never `5`), `test_arabic_surfaces_use_the_number` (`ar`).
- **Done when:** `npx vitest run tests/dalila-lot-identity.test.tsx` is green.

### V12: Phone shell: switcher and sidebar (shared console)

- **Depends on:** none.
- **Files:** `web/components/locale-switcher.tsx`, `web/app/console.css`, `web/tests/locale-switcher.test.tsx`
  (new), `web/tests/console-phone-css.test.ts` (new).
- **Change:** export `LOCALE_CODES = { fr: "FR", ar: "ع", en: "EN", de: "DE", tr: "TR" }`; each `Link` renders
  `<span className="locale-name">{LOCALE_NAMES[l]}</span><span className="locale-code" aria-hidden="true">
  {LOCALE_CODES[l]}</span>`; everything else unchanged (`lang`, `hrefLang`, `aria-current`). `console.css`: base
  `.locales .locale-code { display: none; }`; new block `@media (max-width: 40rem)`: `.topbar .locales .locale-name`
  visually hidden (same declarations as `.visually-hidden`, `console.css:19`), `.topbar .locales .locale-code {
  display: inline; }`, `.topbar .locales a { min-inline-size: 2.5rem; padding-inline: 0.5rem; justify-content:
  center; }`, `.topbar-tools { flex-wrap: wrap; gap: var(--space-2); }`, `.topbar .date-chip { display: none; }`,
  `.sidebar-group, .sidebar .brand-text, .sidebar-foot .avatar { display: none; }`, `.sidebar-brand {
  min-height: 3rem; }`, `.sidebar-brand .afi-logo { height: 2rem; }`. Desktop and the public `.utility-bar
  .locales` (`globals.css:698-703`) render as before (the code span is hidden outside the topbar phone block).
- **Tests:** `locale-switcher.test.tsx` (static; mock `@/i18n/navigation` `Link`/`usePathname` and `next-intl`
  `useLocale`, as `tests/sign-in-pages.test.tsx` mocks modules): `test_each_link_has_full_name_and_hidden_code`,
  `test_current_locale_marked`, `test_lang_and_hreflang_kept`. `console-phone-css.test.ts`:
  `test_code_hidden_by_default`, `test_phone_block_swaps_name_for_code`, `test_phone_block_wraps_tools_and_hides_date`,
  `test_phone_block_compacts_sidebar`, `test_desktop_rules_unchanged` (the `.topbar .locales` rules outside the
  block are byte-identical to before: compare against a copy of the current text in the test).
- **Rassed tests to run (shared files):** `tests/sign-in-pages.test.tsx`, `tests/locale-edges.test.ts`,
  `tests/briefing-page.test.ts`, `tests/rassed-page.test.ts`, then the full suite.
- **Done when:** `npx vitest run tests/locale-switcher.test.tsx tests/console-phone-css.test.ts
  tests/sign-in-pages.test.tsx tests/locale-edges.test.ts` is green.

### V13: Contrast check

- **Depends on:** none.
- **Files:** `web/lib/contrast.ts` (new), `web/tests/dalila-contrast.test.ts` (new).
- **Change:** `export function relativeLuminance(hex: string): number` (WCAG 2.x sRGB formula, `#rgb` and
  `#rrggbb`), `export function contrastRatio(a: string, b: string): number`. The test reads token values from the
  CSS files named under Colours (last `--name: #hex;` in each file).
- **Tests:** `test_known_ratios` (`#000`/`#fff` = 21, `#fff`/`#fff` = 1, `#777777`/`#fff` ≈ 4.48 to two decimals),
  `test_text_pairs_meet_aa`, `test_non_text_pairs_meet_3_to_1` (the Colours table), `test_faint_ink_fails_aa`
  (documents why it is banned in Dalila CSS).
- **Done when:** `npx vitest run tests/dalila-contrast.test.ts` is green.

## Dispatch waves

Run after the first addendum is fully built (precondition). Within each wave no two units share a file.

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | V1, V2, V3, V4, V12, V13 | No dependency between them; files disjoint (messages + locale test; lib files + two tests; engine + its test; new panel files; shell files; new contrast files) |
| 2 | V5, V6, V7 | Each needs V1 and/or V2; disjoint (map list/legend/table; cards; choice buttons) |
| 3 | V8, V9 | V8 needs V4, V6, V7; V9 needs V3, V5; disjoint (conversation files; map files) |
| 4 | V10, V11 | V10 needs V8, V9; V11 needs V5, V6, V9; V11 adds one new test file only |

Gates (from `web/`):

- After wave 1: `npx vitest run`. May be red until wave 2: `tests/dalila-ranked-lots.test.tsx` (V1 renamed the
  `lotLabel` argument to `number`; `ranked-lots.tsx` passes `id` until V6, and next-intl then prints its fallback).
  Everything else green. `npm run typecheck` may fail on test fixtures that build `RankRow` without `lot_number`
  (`dalila-map-legend.test.tsx`, fixed by V5).
- After wave 2: `npm run typecheck` green. `npx vitest run`: red by design until later waves,
  `tests/dalila-conversation-ranked.test.tsx` (selects `.ranked-card`, fixed by V8) and
  `tests/dalila-map-demo.test.tsx` (selects `.ranked-card`, fixed by V10). Everything else green.
- After wave 3: `npx vitest run`; red by design until wave 4: `tests/dalila-workspace.test.tsx` and
  `tests/dalila-map-demo.test.tsx` (they still select `p.field`, `.ranked-card` and id-based pin labels).
  `npm run typecheck` green.
- After wave 4: `npm run typecheck`, `npx vitest run` (expect the head's 1359 plus the new tests, no failure),
  `npm run build`.

## Files changed (for afi-39, #297)

Shared, outside Dalila (flagged): `web/components/locale-switcher.tsx`, `web/app/console.css` (V12). Not touched:
anything under `web/components/chat/`, `web/lib/chat.ts`, `web/components/reply-blocks.tsx`, `voice-mic.tsx`,
`voice-dock.tsx`, `console-shell.tsx`, `globals.css`, `console-kit.css`, `console-chat.css`, `console-voice.css`,
`components/rassed/*`, `app/[locale]/(rassed)/**`.

Dalila, modified: `conversation.tsx`, `choice-buttons.tsx`, `ranked-lots.tsx`, `dalila-workspace.tsx`,
`dalila-map.tsx`, `map-engine.ts`, `map-legend.tsx`, `map-ranked-list.tsx`, `dalila-conversation.css`,
`dalila-map.css`, `web/lib/dalila-conversation.ts`, `web/lib/dalila-map-types.ts`, `web/lib/dalila-map-view.ts`,
`web/app/[locale]/(dalila)/dalila/page.tsx`, `web/messages/*.json`, and the tests named in the units.
New: `chat-panel.tsx`, `dalila-chat-panel.css`, `dalila-lot-cards.css`, `dalila-workspace.css`, `map-data-table.tsx`,
`web/lib/dalila-lot-name.ts`, `web/lib/dalila-highlight.ts`, `web/lib/contrast.ts`, and the new tests.

## Requests to afi-39 (#297 owns these; this plan does not edit them)

- **R1 (ChatThread):** skip the `.chat-msg-you` bubble when `turn.you.trim()` is empty, so a reply with no known
  visitor input (a resumed conversation) shows Dalila's bubble alone. Until then Dalila hides it with
  `.dalila-chat .chat-msg-you:has(> p:empty)`.
- **R2 (ChatThread):** scroll the end marker with `block: "nearest"` (today `"end"`), so a thread inside a panel
  with its own scroll does not also scroll the page on every turn.
- **R3 (console-chat.css):** `.chat-count` uses `--ink-faint` (about 2.5:1 on white, below AA for visible text);
  `--ink-soft` (about 5:1) would pass. Dalila overrides it in scope meanwhile.
- **R4 (ChatComposer, optional):** a way to make the textarea itself read-only (today `disabled` only blocks the send
  button and Enter). Dalila does not need it: before the first reply it disables send and shows the welcome card.

None blocks this plan.

## Test strategy

The spec is the Approach's seven guarantees and the Chrome findings; each has a named test above that fails today:
the lot-name tests fail because three surfaces show the id; the linked-state tests fail because no state exists; the
caption, list-marker and scroll-cap tests fail on the current markup and CSS; the scoping test fails on the current
`.workspace .assistant` override; the bubble tests fail because there is no thread. Static tests check markup with
the real catalogues in fr and ar; interactive tests use happy-dom and the fake maplibre (no real map, no network);
CSS is checked as text (selectors and declarations), since happy-dom computes no layout. Contrast is computed from
the token values in the CSS, so a token change that breaks AA fails a test.

What vitest cannot prove, and the dispatcher checks with `browser-verify` on the running app (synthetic demo data):
the 372 px phone layout (no horizontal scroll on `/fr/dalila`, `/ar/dalila` and one Rassed page such as
`/fr/rassed`; sidebar strip under about 120 px tall), the anchored composer at desktop height, sticky map, the RTL
mirror of bubbles, pills and the map header, the mic popover not clipped, the orange ring on card and pin together,
and Tab order card → row → pin. No test needs AFI's data.

## Edge cases

- No reply yet; resuming (thinking with the resuming line); resume fails (welcome comes back).
- A reply with zero ranked lots and `none_found` (empty state card), fewer than three, exactly three.
- A ranked lot whose number is null, empty, whitespace, or has a leading zero (`05` stays `05`).
- Two ranked lots in different zones (list rows show the zone); a ranked lot not placed on the map (note with
  count, row reason, no pin, highlight of that lot is a no-op on the map but still marks card and row).
- Approximate pins stacked at one point: each still a separate focusable button in rank order.
- Selecting the selected lot (clears); hovering one lot while another is selected (both marked, distinct
  attributes); a new reply with the same lots in another order (`rankedKey` differs → reset); the same lots in the
  same order (kept).
- Highlight called before the map loads, after a render, after destroy, for a lot with no pin.
- A refusal (`invalid`) or outage (`unavailable`) after a typed text: previous turn stays, typed text kept in the box
  (`defaultValue={state.text}`), alert in the dock; a voice error likewise.
- Empty typed text: Enter does nothing (ChatComposer), send click sends empty and gets today's refusal.
- Very long reply text or many choices (pills wrap; the thread scrolls inside the panel on desktop).
- Arabic: bubbles on the mirrored side (logical corners), pills and map header mirrored, Arabic plural forms of
  `notPlacedNote`.
- Phone: map engine unavailable (notice card), zones unavailable (note), table wider than the screen (scrolls
  inside its capped wrapper).
- Forced colours: markers and swatches keep their existing forced-colors rules; the ring falls back to the outline.

## Project rules

- **Facts from code.** The screen displays the API's text, numbers, names and lot numbers; no unit formats a figure
  differently (`formatNumber` as today) or computes one. Guarantee 1 and its tests.
- **Humans decide.** The humans-decide line stays visible under the composer; nothing new is sent anywhere; the
  page only reads and selects.
- **Data protection.** No model call is added; the visitor's last input stays in component state only. The lot
  number is already public on the zone plan table; see Q7 for the masking question.
- **Languages.** Every new string is in fr, ar, en, de and tr (V1, coverage test); Arabic RTL through logical
  properties; the short locale codes are labels of languages, kept in code like `LOCALE_NAMES`.
- **No API key, no AFI data.** Synthetic fixtures only.
- Citations, penalties, `inference`, `lint-imports`: not touched (web only, no legal text, no model call).

## Interaction surface

- `DalilaWorkspace` is rendered only by `(dalila)/dalila/page.tsx`; `Conversation`, `RankedLots`, `ChoiceButtons`
  only by Dalila files (grep of importers); `MapLegend` and `MapRankedList` only by `dalila-map.tsx` and their
  test. `lotName` (Dalila) has no importer outside `ranked-lots.tsx` (Rassed's `lotName` helpers are unrelated
  local functions).
- `LocaleSwitcher` is rendered by `console-shell.tsx:129` (every console area: Rassed, Dalila, admin) and mocked in
  `tests/sign-in-pages.test.tsx:24`; `LOCALE_NAMES` is imported by `tests/locale-edges.test.ts:22`. The phone rules
  in `console.css` affect every console area under 40rem: check `/fr/rassed` at 372 px as well.
- `ChatThread`/`ChatComposer` are also used by Rassed's legal assistant; nothing here changes them or their CSS.
- The first addendum (W2) and #297 (afi-39) edit neighbouring files; see "Order with the first addendum".
- Mobile app and widget: not touched.

## Risks and open questions

- Q1 (non-blocking, default: two bubbles). Show the visitor's last input and Dalila's current reply as one turn of
  two bubbles, kept in component state only. Alternative: Dalila's bubble alone.
- Q2 (non-blocking, default: enabled). The composer stays enabled at `ranked` and `done`, where the back end replays
  the step; alternative: disable send there.
- Q3 (non-blocking, default: « Lot sans numéro »). Text for a ranked lot without a number. The id is never shown.
- Q4 (non-blocking, default: short codes). Phone locale switcher as short codes under 40rem; alternative: a native
  `<select>` dropdown (client navigation code in the shared switcher).
- Q5 (non-blocking, default: compact strip). Phone sidebar as a compact strip by CSS; a hamburger drawer needs
  client state in the server shell and is a separate issue.
- Q6 (non-blocking, default: Dalila-scoped fix only). The kit rule `.workspace table tr:first-child th`
  (`console-kit.css:409-417`) also makes the first row header faint in Rassed tables (`sauver/page.tsx:131`,
  `seances/what-if-panel.tsx:220`). Fixing it there changes Rassed's rendering; worth its own issue.
- Q7 (non-blocking, for the back-end lot-number unit's owner). `dalila_study` masks lot numbers that fail
  `publishable()` (`dalila_study/service.py:104-108`); the zone-lots route and the ranking path do not. The screen
  shows what it receives; whether the conversation should apply the same masking is a back-end decision.
- Q8 (non-blocking, default: inner scroll on desktop). Fixed-height panel with its own scroll at 960 px and wider;
  alternative: page scroll with a sticky dock, as Rassed's legal assistant does.
- Risk: `ChatThread` scrolls its end marker with `block: "end"`, which can scroll the page when the panel is not
  fully in view (R2). Tests stub `scrollIntoView` where needed.
- Risk: the red-by-design tests listed under the gates (waves 1 to 3); the full suite is green only after wave 4. If
  the dispatcher wants every wave green, it can hand the listed test updates to the unit that breaks them instead
  (V6 takes the `.ranked-card` selector updates in `dalila-conversation-ranked.test.tsx` and
  `dalila-map-demo.test.tsx`), at the cost of those files moving waves.
- Precondition, not a question: the first addendum's lot-number unit must be built first, or every ranked surface
  shows the "no number" texts.
- Open blocker issues: none. No `BLOCKING` question.

## Verification

1. Gates from `web/`: `npm run typecheck`, `npx vitest run` (1359 at head plus the new tests, zero failures),
   `npm run build`. From `platform/`: nothing changes, but run `pytest -rs modules/dalila_conversation` once to
   confirm the back-end addendum is in place.
2. Real path (demo stack, synthetic data): open `/fr/dalila` on a desktop width: page header with icon; the chat
   card with the welcome and Start; press Start: visitor bubble « Commencer », Dalila's bubble with pills; press a
   governorate pill: its label becomes the visitor bubble; type a zone sentence in the composer: it becomes the
   bubble; at the ranked step three cards show lot numbers, rank badges and stat chips; hover card 2: pin 2 and list
   row 2 get the orange ring; click pin 3: card 3 scrolls into view and is selected; Tab reaches the pins in rank
   order. Open the table: the title shows once, the first lot number is normal weight, the box scrolls inside.
   Repeat on `/ar/dalila` (mirrored). Narrow to 372 px: no sideways scroll, chat first then map, short language
   codes, compact sidebar strip; check `/fr/rassed` at 372 px too.
3. Regression signs: a Rassed page whose top bar or sidebar looks different on desktop; the legal assistant's
   composer or thread changed; any Dalila surface showing a 900-range id.

## Out of scope

- Conversation history (belongs to #297), any change to #297's generic components (requests R1-R4 instead).
- Price, rent or availability on cards: the API sends none, and none is added.
- Insights pages (`/dalila/insights`), the mobile app, the widget.
- Fixing the shared first-row `th` rule for Rassed (Q6), a sidebar drawer (Q5), lot-number masking (Q7).
- Any back-end change (the first addendum owns them).
