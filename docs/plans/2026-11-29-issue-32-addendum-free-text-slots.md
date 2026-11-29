# Dalila: free text in the guided conversation, the parsed area and the lot number in the reply (addendum to #32)

- **Issue:** #32 ("Dalila: website with zone map and conversation"), addendum; the main plan is
  `docs/plans/2026-11-29-issue-32-dalila-zone-map-conversation.md`
- **Status:** Draft, audit round 1 reconciled (see Design review)
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_conversation` (contract, flow, parse, match, render, tags, choices,
  spoken, spec, service, texts), `platform/app/tests` (two key sets), `web/` (conversation screen, tag chip, server
  action, messages)
- **Plan item:** D1-09 (as the main plan)
- **Base:** the PR #294 branch `issue-32-dalila-zone-map-conversation` in the worktree
  `/home/godsliker/AFI-wt/issue-32-dalila-zone-map-conversation` (no new worktree). The local branch now holds the
  merge of `origin/main` (`a1383e81`, merged locally in `a2c55820`). Every `path:line` below was re-checked against
  the worktree HEAD `f873e2b8` on 2026-11-29. Other sessions keep committing on this branch (map and web work), so
  lines may drift by a few; the function names quoted are the anchor.
- **Date:** 2026-11-29

## Context

The decision-maker ruled that #32 also covers back-end work in the guided conversation. Three things are wanted.

1. The area the code parsed from the visitor's words (« n7eb 5000 m2 » gives 5000) is shown beside the ranked
   lots, so the visitor sees what was understood.
2. Typed text is read at the governorate and zone steps as a request, not only as one exact button name. A
   governorate or zone named in French, Arabic or Arabizi inside a sentence is matched by code against the buttons
   of the step. A whole request in one sentence (« n7eb 5000 m2 f Kasserine », « je cherche 5000 m2 à Kasserine »)
   fills every slot it can, asks only what is missing, and ranks at once when nothing is missing. Nothing is guessed:
   two possible matches give a question offering those choices; no match gives today's restate answer.
3. (Ruling relayed by the coordinator.) Visitors see AFI's lot number (« 05 », « A1 »), never the database
   `lot_id`: the ranked view carries `lot_number`, and the lot buttons and the lot tags show it, falling back to the
   id only when the number is missing. The button key stays `lot:{lot_id}`. A separate UI-upgrade plan will use the
   field for the cards, the pins, the map list and the table.

The merged `main` already reads typed text at those steps, but only when the whole text equals one button label or
a published learned synonym, and it answers an ambiguity with a plain restate (`match.py`). This addendum widens
that matcher to word runs inside a sentence, keeps its "no fuzzy matching, no model" rule and its learning loop,
and adds the multi-slot fill.

Another session (afi-39, issue #297 "Dalila free-text and voice assistant") builds on the same files; "Files
changed" lists them exactly. The repository is public: every governorate, zone, lot number and sentence in the new
tests is invented.

## Current state

Evidence from the worktree HEAD (`f873e2b8`).

**The turn** (`platform/modules/dalila_conversation/service.py`)
- `service.py:261-309` `_turn(request, state, conversation_id, source="typed")`. A spoken turn first clears the
  pending term (`:273-274`). For typed text: `_language_of` (`:277`); at `ranked`/`done` restate (`:281-282`); at
  `governorate`/`zone`, `found = match.typed_choice(request.text, _safe_choices(state), learning.published_synonyms)`
  (`:283`): one button → `_advance(_cleared(flow.next_state(state, choice=found)))`; `match.Ambiguous` (`:284`) →
  cleared state and restate; none → `_pending_after_miss(state, request.text, source)` (`:292`) and restate. At
  `area`, `parse.read_area(text)` on the converted text (`:294-297`).
- Choice branch (`:298-309`): the key is resolved against `_safe_choices(state)`, moved with `flow.next_state`; a
  typed-source click records the (pending term, button) pair (`_record_pair`, `:249-258`); then
  `_advance(_cleared(moved))`.
- `service.py:225-246`: `_cleared`, and `_pending_after_miss` (keeps `learning.capture_term(text)` for a typed
  miss at governorate or zone, never for speech).
- `service.py:87-95` `_question(state, cid, outcome, *, area_unclear=False, widen=False)`;
  `service.py:196-215` `_advance`; `service.py:136,170` set `shown_lot_ids` from the ranked views.
- `service.py:311-326` `resume` and `service.py:329-343` `converse(request, *, source="typed")`: begin, turn in a
  `try` (an exception gives a fresh state and `_unavailable`), `memory.save` (`:325`, `:339`), events, a log line
  without text.

**The matcher** (`match.py`): tier 1 is equality of `learning.normalize_term(text)` with the normalised label of an
offered button in any language; tier 2 is equality with a published synonym whose concept is offered; `zone:any`,
lots and restart are never matched (`_learnable`). "No fuzzy matching and no model". It returns one option, `None`,
or the singleton `AMBIGUOUS`. `dalila_learning/contract.py:112-121` `normalize_term` (NFKC,
`language.normalize_arabic`, casefold, marks removed, apostrophes and hyphens to spaces; other punctuation kept) and
`capture_term`; `:130` `published_synonyms`; `MAX_TERM_WORDS = 4` (`:23`).

**The flow** (`flow.py:26-67`): `next_state(state, *, choice=None, area=None)`; the governorate transition clears
`zone_code`, `requested_area`, `shown_lot_ids`, `chosen_lot_ids` (`:31-35`); the zone transition clears
`requested_area` and `shown_lot_ids` (`:36-40`); the area transition needs `1 <= area <= MAX_REQUESTED_AREA`
(`:41-44`); a zone button at `ranked` clears `shown_lot_ids` (the widening path).

**Area parsing** (`parse.py`): `_NUMBER` (`:21`) groups digit runs separated by one space and exactly three digits
(« 2 500 » is one run); `_CUES` (`:24-27`); `read_area` (`:49-75`): number words to digits, a run glued to a letter
skipped, two runs, a touching sign or decimal mark, any tail other than one cue, or a value outside
`1..MAX_REQUESTED_AREA` give `unclear`. The hectare cases are refused (`tests/test_parse_area.py:43`).

**Choices, tags, rendering** (lot numbers)
- `dalila_tools/models.py:155-171` `LotFacts` already carries `lot_number: str | None` (`:160`); `RankedLot.lot`
  is a `LotFacts` (`:263-268`). No `dalila_tools` change is needed.
- `contract.py:97-108` `RankedLotView` (strict, `extra="forbid"`) has no `lot_number`; `render.py`
  `ranked_views` copies `rank`, `lot_id`, zone names, `area`, scores.
- `contract.py:89-94` `Tag(kind, ref: int | str)`; `tags.py` `for_reply` emits `LOT` and `PDF` tags with
  `ref=view.lot_id` and `CHOIX` tags with the chosen ids. `web/components/dalila/tag-chip.tsx` shows
  `{t("tags.<KIND>")} · {String(tag.ref)}`, so the database id is what the visitor reads.
- `choices.py` `lot_choices(shown_lot_ids)`: labels `Lot {id}`, `القطعة {id}`, `Lot {id}`, `Grundstück {id}`,
  `Parsel {id}`; `choices_for` uses `state.shown_lot_ids` at `ranked` and `done`, so the number must be in the
  state for the `done` step and for a resumed conversation.
- `spoken.py` `match_choice` scores a transcript window of as many words as the label (« A1 » alone cannot meet the
  two-word label « Lot A1 »); digit runs of window and label must be equal.
- `spec.py:81-89` the `rank_lots` `ToolSpec` declares no `opaque_fields`, so a string lot number reaches the model
  through masking rather than as one identifier; `gate.py` refuses any tool fact whose path starts with `ranked`
  printed in the prose (`LOT_VALUE_IN_PROSE`), which covers the lot number only if it is issued as one fact.
  `agent/contract.py:263,331` (`opaque_fields`, must name a str leaf).
- `web/components/dalila/ranked-lots.tsx:48-51` prints `lot.lot_id` on each card: the UI-upgrade plan owns the
  cards; this addendum does not touch that file.

**State and reply** (`contract.py`): `DialogueState` (`:50-69`) has `requested_area` (no step validator),
`shown_lot_ids`, `pending_term`, `pending_step`, `language: Lang`. `ConverseReply` (`:138-153`) has `language`, no
`requested_area`.

**Voice**: `converse_spoken` (contract) calls `service.converse(turn, source="speech")` with `choice=key` when
`spoken.match_choice` matched a button, else `text=transcript`. Voice goes through the same `_turn`.

**Prior art checked and not reused**: `dalila_semantic.map_concepts` calls an embedding search and a decision model;
`language.arabizi_to_arabic` leaves place names unchanged; non-contract normalisers elsewhere are not importable
(`platform/pyproject.toml:82-120`); no fuzzy library in `pyproject.toml`.

**Web**: `web/lib/dalila-conversation.ts:55-67` `Reply` (no `requested_area`), `RankedLot` (no `lot_number`),
`Tag`; `isReply` (`:173`) accepts extra fields; `buildRequest` (`:130`) refuses text and choice together.
`web/components/dalila/conversation.tsx:163` `RankedLots`, `:164` the text field only at `area`, `:174`
`ChoiceButtons`, one `<form>`. `web/app/[locale]/(dalila)/dalila/actions.ts:23,30` passes both `text` and
`choice`. `areaValue` at `fr.json:91`, `ar.json:91`, `en.json:101`, `de.json:101`, `tr.json:101`.

**Tests touching this**
- `tests/test_typed_match.py`: whole-text labels; two zones with one name → `restate` (`:52-57`); `zone:any` and
  restart not matched (`:58-61`); synonym tiers (`:69-92`); source scan for "inference"/"agent" in `match.py`
  (`:95-103`).
- `tests/test_learning_capture.py`: « Kairwan », « el mina », « KAIRWÀN-Nord », « partout » stay misses;
  `:134` parametrises « Kairwan 2026 » among texts that must restate and not be captured.
- `tests/test_language.py:29,73,82`: « نحب أرض في صفاقس » at the governorate step (governorate 20 is صفاقس).
- `tests/test_catalogues.py:15`: `len(TEXTS) == 11` (two count-specific forms included).
- `tests/test_contract.py:93` pins the `RankedLotView` field set; `tests/test_tags.py:12-13` builds views without a
  lot number; `tests/test_choices.py:49-50` asserts `Lot 1001` labels; `tests/test_spoken.py:153-166` lot labels
  « Lot 12 » and « lot 14 » unmatched.
- `platform/app/tests/test_api_dalila_conversation.py:11-13` `KEYS` and `VIEW_KEYS`.
- `tests/test_insight_events.py:97,231`: `SENTINEL-TEXT-7731` at the governorate step expects `restate`.
- Baseline: web 1282 pass; Python `dalila_conversation` plus widget wiring 308 pass, with 2 pre-existing local-env
  failures in `platform/app/tests/test_dalila_widget_wiring.py` (most likely the two
  `test_anonymous_request_with_valid_key_and_origin_answers[...]` cases); outside this work.

**What does not exist**: reading a name inside a sentence; multi-slot reading; an area read from a sentence with
words after the number; an ambiguity reply with candidates; Arabizi digit folding and Arabic article handling in the
typed matcher; `requested_area` on the reply; `lot_number` on the view, the buttons or the tags; a text field
before the area step on the web.

## Approach

**One pure reader, one flow helper, a thin service change.** At the governorate and zone steps the typed text goes
through a new pure function `match.read_slots`, which returns the governorate, zone and area it found, or the
candidates of an ambiguity. A new `flow.fill` applies those answers through `flow.next_state` in flow order and keeps
an area that arrives before the area step in `DialogueState.requested_area` (the "pending" area). `_turn` calls both
and answers through `_advance`, `_question`, `_pending_after_miss` and a new `_ambiguous`. The area, ranked and done
steps keep their reading.

**Matching stays exact (no fuzzy matching, no model).** A name matches only by equality of normal forms; what
changes is where it may sit (any run of consecutive words) and the normal form:

- Words: the original text is cut into word tokens with their character spans (a token is a maximal run of
  characters that are alphanumeric, a combining mark, or tatweel); each token's normal form is
  `learning.normalize_term(token)` with every Unicode decimal digit made ASCII. Labels are cut the same way.
- Arabizi digits: in a Latin token holding at least one letter, `3→a`, `7→h`, `9→k` (« 3in 7amra » equals « Ain
  Hamra »; « 9asbaline » equals « Kasbaline »). Nothing else is re-spelled: « Kairwan » stays a miss that the learning
  capture keeps, and a published synonym can later resolve it.
- Arabic article and proclitics: a label word loses a leading `ال` when at least three letters remain; a typed
  Arabic word is compared as written, without one leading `وال`, `بال`, `فال`, `كال`, `لل` or `ال`, and without one
  leading `و`, `ب`, `ل` or `ف` (each only when at least three letters remain).
- A label of `n` words matches a run of `n` consecutive unused tokens whose words are equal one by one, over all
  labels of the option (five languages). A partial name never matches.
- Tier 1 (labels) over every run; tier 2 (published synonyms, runs of 1 to `MAX_TERM_WORDS` tokens) only for a slot
  tier 1 left empty, and only for offered learnable buttons. `zone:any`, lots and restart are never matched.
- **Every occurrence counts.** For each hit option the reader keeps all its matching runs. Containment: an option is
  dropped only when *every* one of its runs lies strictly inside a run of another hit option. « kasbaline nord » →
  « Kasbaline Nord »; « Kasbaline Nord ou Kasbaline » and « Kasbaline ou Kasbaline Nord » → ambiguous between the two.
  One option left → the match, and all its runs are used; two or more → candidates (in button order).

Rejected: a similarity ratio (the merged matcher forbids fuzzy matching; near spellings are what the learning loop
is for); converting Arabizi to Arabic first (place names are not converted); `dalila_semantic.map_concepts`.

**Sentence order.** At the governorate step: governorate first, then the zones of that governorate on the unused
tokens, then the area. At the zone step: zones of the current governorate, then the area. A governorate typed at the
zone step is not read. Zones are read only inside a known governorate (Q2).

**Area in a sentence (`parse.find_area`).** `read_area` stays for the area step, on the converted text as today.
At the governorate and zone steps:

1. **Place words are removed first.** `read_slots` builds the area text from the *original* typed text with the
   span of every token used by a matched place (label or synonym, including its digits) replaced by `" | "`. So a
   zone digit can neither be read as the area nor be grouped with the next number (« zone du lac 2 500 m2 » with zone
   « Zone du Lac 2 » gives 500). Arabizi number words are not converted at these steps (digits and French/Arabic
   number words are read); the area step keeps today's conversion.
2. Number words become digits (`language.number_words_to_digits`).
3. Candidates are `_NUMBER` runs not glued to a letter on either side, except that a run whose next word (after
   optional spaces) is a cue of `_CUES` is a *cued* candidate (« 5000m2 », « 5000 m2 », « 5000 متر مربع »).
4. **Unit words.** If the word right after a run is in `NON_SURFACE_UNITS` (hectares, ares, kilometres, linear
   metres, dunums, in French, Arabic and English forms), the result is `unclear` (« 5 hectares à … », « 2 ha »), as
   `read_area` already refuses them.
5. Cued candidates: exactly one gives that number; two or more give `unclear`.
6. **Un-cued numbers only next to a place.** With no cued candidate, un-cued candidates are considered only when
   `allow_uncued` is true, which `read_slots` sets when the same sentence matched a place or found an ambiguity
   (ruling). Then one gives that number, two or more give `unclear`. Without a place, an un-cued number gives `None`:
   « Kairwan 2026 » and a bare « 5000 » at the governorate step stay misses (restate, learning capture unchanged);
   « 5000 m2 » alone is a pending area.
7. The chosen run passes `read_area`'s own checks on the slice from one character before the run to the end of its
   cue (or one character after the run): a touching sign or decimal mark, or a value outside `1..MAX_REQUESTED_AREA`,
   gives `unclear`.

**An unclear area never falls back.** When the sentence holds an unclear area, `flow.fill` drops any stored pending
area (`area_unclear=True`), so the flow cannot rank with an old value. If the sentence's places bring the flow to the
area step, the reply is the area question with the `restate_area` wording; otherwise the next missing place is asked,
and the area is asked plainly when the flow reaches it.

**The learning loop.** A turn where `read_slots` finds nothing (no place, no area, no ambiguity) is today's miss:
`_pending_after_miss`, then restate. A turn that finds anything clears the pending term like any transition. A
button click records the pair as today.

**Replies.** `converse` and `resume` set `reply.requested_area` from the state being saved, in one place
(`_with_area`). An ambiguity keeps the merged outcome `restate` (events unchanged), with text `TEXTS["ambiguous"]`
and the candidates as buttons, plus restart at the zone step only (the governorate step's resolver offers no restart).

**Lot numbers.** `RankedLotView.lot_number` is copied by `render.ranked_views` from `ranked.lot.lot_number`. The
state keeps `shown_lot_numbers`, parallel to `shown_lot_ids`, set by the service with it and cleared by the flow
wherever `shown_lot_ids` is cleared, so the `done` step and a resumed conversation can still label buttons and tags.
`lot_choices` labels use the number, falling back to the id. `Tag` gains `label: str | None = None`: `LOT`, `PDF`
and `CHOIX` tags carry the lot number when known; `ref` stays the id (internal). The web chip shows
`tag.label ?? String(tag.ref)`. `spoken.match_choice` also compares a lot button's bare number (« A1 », « 05 »).
The `rank_lots` tool spec marks `ranked.lot.lot_number` as an opaque field, so the gate can refuse a lot number in
the model's prose like any other lot value.

**The web screen.** `Reply.requested_area?: number | null`; `RankedLot.lot_number?: string | null` (optional, so the
many existing `RankedLot` fixtures keep compiling; the API always sends it); `Tag.label?: string | null`.
`conversation.tsx` shows `requestedArea` (« Surface demandée : 5000 ») before `RankedLots` when the area is a
positive integer, and a free-text field at the governorate and zone steps, before the buttons (Enter sends the
field). A pressed choice button wins over a filled field.

**Rules this change guarantees, each with a test that fails if it is broken:**

- RA1. *No model, no fuzzy matching.* `match.py` and `parse.find_area` call no model, no `inference`, no embedding,
  no `language.detect`, no `arabizi_to_arabic`, no `difflib`; a turn that does not reach the ranked step makes no
  agent call. Tests: `test_typed_match.py::test_typed_match_calls_no_model` (source scan unchanged),
  `test_match.py::test_no_detection_no_similarity`, `test_free_text.py::test_no_agent_call_before_ranking`.
- RA2. *Never guess.* Two or more candidates leave the slot empty, the reply asks with exactly those buttons, every
  occurrence of a name counts for containment, and the other filled slots are kept. Tests:
  `test_match.py::test_two_names_are_ambiguous`, `test_match.py::test_separately_named_shorter_place_is_ambiguous`
  (both word orders), `test_free_text.py::test_ambiguous_governorate_offers_the_candidates`,
  `test_free_text.py::test_ambiguous_zone_keeps_governorate_and_area`, updated
  `test_typed_match.py::test_word_equal_to_two_offered_zones_restates`.
- RA3. *Ask only what is missing.* Tests: `test_free_text.py::test_full_sentence_ranks_at_once`,
  `test_free_text.py::test_sentence_without_zone_asks_the_zone`.
- RA4. *A miss is today's miss.* Tests: `test_free_text.py::test_unmatched_text_restates_as_before`, the existing
  `test_learning_capture.py` unchanged (including « Kairwan 2026 »).
- RA5. *The reply shows the saved area.* Tests: `test_requested_area.py::test_reply_area_equals_saved_state_at_every_step`,
  `test_requested_area.py::test_arabizi_area_is_shown`, `test_requested_area.py::test_failure_reset_shows_no_area`.
- RA6. *A place word is never an area.* Tokens used by a matched place are removed before the area is read,
  grouping included. Tests: `test_match.py::test_zone_digit_not_grouped_into_area`,
  `test_match.py::test_governorate_words_are_not_a_zone`.
- RA7. *The area step is unchanged.* Tests: existing `test_parse_area.py`, `test_restate.py`,
  `test_language.py::test_arabizi_area_parsed_after_conversion` unchanged.
- RA8. *A pending area survives buttons, dies with restart, and an unclear area never reuses it.* Tests:
  `test_flow_fill.py::test_pending_area_survives_buttons`, `test_flow_fill.py::test_restart_clears_pending_area`,
  `test_flow_fill.py::test_unclear_area_drops_pending`, `test_free_text.py::test_unclear_new_area_never_reuses_stored`.
- RA9. *Typed text is never logged or published.* Tests: `test_free_text.py::test_typed_sentence_not_in_logs`,
  existing `test_insight_events.py::test_typed_text_never_in_payload`.
- RA10. *A pressed button wins over a filled field; Enter sends the field.* Tests:
  `dalila-conversation-actions.test.ts::test_choice_wins_over_typed_text`,
  `dalila-conversation-free-text.test.tsx::test_free_text_field_precedes_choice_buttons`.
- RA11. *Units are honoured.* A non-m² unit after the number makes the area unclear. Tests:
  `test_find_area.py::test_non_surface_unit_is_unclear`.
- RA12. *Visitors read the lot number, never the id, unless the number is missing.* Lot buttons, `LOT`/`PDF`/`CHOIX`
  tag labels and the ranked view carry the number; the key and `ref` stay the id. Tests:
  `test_lot_number.py::test_view_copies_lot_number`, `test_lot_number.py::test_lot_button_labels_use_number`,
  `test_lot_number.py::test_tags_carry_number_label`, `test_lot_numbers_shown.py::test_done_step_keeps_numbers`,
  `dalila-tag-chip.test.tsx::test_chip_shows_label_not_id`.
- RA13. *A lot number in the model's prose is refused.* Test: `test_lot_number.py::test_gate_refuses_lot_number_in_prose`.

**Voice.** `converse_spoken` is not changed; `spoken.match_choice` gains only the bare lot number as a form. A
transcript naming one button is still that button (one slot per spoken turn); a transcript naming none goes in as
text with `source="speech"` and takes the new path without a pending term (a spoken « 5000 متر مربع » becomes the
pending area). A spoken full sentence naming a governorate is matched as that button by `match_choice`, so its zone
and area are asked again; reading whole spoken sentences is left to #297 (Q1).

## Shared definitions (verbatim; units must use these exact names)

### Python, `platform/modules/dalila_conversation`

```python
# contract.py (A1)
class Tag(BaseModel):            # existing; add after `ref`
    label: str | None = Field(default=None, max_length=32)     # text the screen shows; None shows `ref`

class RankedLotView(BaseModel):  # existing; add after `lot_id`
    lot_number: str | None = None                               # AFI's lot number, copied; never computed

class DialogueState(BaseModel):  # existing; add after `shown_lot_ids`
    shown_lot_numbers: tuple[str | None, ...] = Field(default=(), max_length=RANKED_TOP)
    # model validator: len(shown_lot_numbers) is 0 or len(shown_lot_ids) (0 for states saved before this field)

class ConverseReply(BaseModel):  # existing; add after `simulated`
    requested_area: int | None = Field(default=None, ge=1, le=MAX_REQUESTED_AREA)

# parse.py (A2)
NON_SURFACE_UNITS = frozenset({
    "ha", "hectare", "hectares", "are", "ares", "km", "km2", "km²", "kilometre", "kilometres", "kilomètre",
    "kilomètres", "m", "metre", "metres", "mètre", "mètres", "meter", "meters", "acre", "acres",
    "هكتار", "هكتارات", "هك", "كلم", "كم", "متر", "أمتار", "دونم",
})
def find_area(text: str, *, allow_uncued: bool) -> int | None | str:
    """The surface of a sentence (1..MAX_REQUESTED_AREA), None when it holds no usable candidate, UNCLEAR otherwise."""

# flow.py (A3)
def fill(state: DialogueState, *, governorate: ChoiceOption | None = None, zone: ChoiceOption | None = None,
         area: int | None = None, area_unclear: bool = False) -> DialogueState: ...

# match.py (A4): `typed_choice`, `Ambiguous`, `AMBIGUOUS` are removed (only service.py used them)
ARABIZI_DIGITS = {"3": "a", "7": "h", "9": "k"}
ARABIC_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال")
ARABIC_LETTER_PREFIXES = ("و", "ب", "ل", "ف")

@dataclass(frozen=True)
class Token:
    word: str                    # normal form
    start: int                   # span in the original text
    end: int

def tokens_of(text: str) -> list[Token]: ...

@dataclass(frozen=True)
class PlaceMatch:
    option: ChoiceOption | None = None
    candidates: tuple[ChoiceOption, ...] = ()
    used: frozenset[int] = frozenset()       # token indexes of every run of `option` (or of all candidates)

def match_place(tokens: Sequence[Token], offered: Sequence[ChoiceOption],
                synonyms: Mapping[str, ConceptRef], *, used: frozenset[int] = frozenset()) -> PlaceMatch: ...

@dataclass(frozen=True)
class SlotReading:
    governorate: ChoiceOption | None = None
    zone: ChoiceOption | None = None
    area: int | None = None
    area_unclear: bool = False
    ambiguous: tuple[ChoiceOption, ...] = ()
    @property
    def found(self) -> bool: ...   # governorate, zone, area or ambiguous present (area_unclear alone is not found)

def read_slots(text: str, *, step: Literal["governorate", "zone"], offered: Sequence[ChoiceOption],
               zones_of: Callable[[int], Sequence[ChoiceOption]],
               synonyms: Callable[[], Mapping[str, ConceptRef]]) -> SlotReading: ...

# choices.py (L1)
def lot_choices(shown_lot_ids: tuple[int, ...], shown_lot_numbers: tuple[str | None, ...] = ()) -> list[ChoiceOption]: ...
# label shown = the lot number when present and non-blank, else str(lot_id): "Lot {shown}", "القطعة {shown}",
# "Lot {shown}", "Grundstück {shown}", "Parsel {shown}"; key stays f"lot:{lot_id}", value stays lot_id

# texts.py (A5): a twelfth TEXTS key
TEXTS["ambiguous"] = {
    "fr": "Plusieurs choix correspondent à votre message. Lequel voulez-vous ?",
    "ar": "أكثر من اختيار يوافق رسالتك. أيّها تقصد؟",
    "en": "Several choices match your message. Which one do you mean?",
    "de": "Mehrere Auswahlmöglichkeiten passen zu Ihrer Nachricht. Welche meinen Sie?",
    "tr": "Mesajınıza birden fazla seçenek uyuyor. Hangisini kastediyorsunuz?",
}
```

`read_slots` semantics: `offered` is `_safe_choices(state)` (governorate buttons at `governorate`, zone buttons of
the current governorate at `zone`); `zones_of` is used only after a governorate matched at the governorate step;
`synonyms` is called at most once per turn, an exception giving `{}`.

### Web

```ts
// web/lib/dalila-conversation.ts (W2)
// in interface Reply, after `simulated`:
requested_area?: number | null;
// in interface RankedLot, after `lot_id`:
lot_number?: string | null;
// in interface Tag, after `ref`:
label?: string | null;
```

Message keys in `dalila.conversation` (W1, all five catalogues, right after `areaValue`):

| Key | fr | ar | en | de | tr |
| --- | --- | --- | --- | --- | --- |
| `requestedArea` | `Surface demandée : {area}` | `المساحة المطلوبة: {area}` | `Requested area: {area}` | `Gewünschte Fläche: {area}` | `İstenen alan: {area}` |
| `freeTextLabel` | `Ou écrivez votre demande` | `أو اكتب طلبك` | `Or type your request` | `Oder schreiben Sie Ihre Anfrage` | `Veya talebinizi yazın` |
| `freeTextPlaceholder` | `ex. « je cherche 5000 m2 à … »` | `مثال: « نحب 5000 م2 في … »` | `e.g. "I need 5000 m2 in …"` | `z. B. „ich suche 5000 m2 in …“` | `örn. "… içinde 5000 m2 arıyorum"` |
| `freeTextNote` | `Gouvernorat, zone et surface peuvent tenir en une phrase.` | `يمكن كتابة الولاية والمنطقة والمساحة في جملة واحدة.` | `Governorate, zone and area can go in one sentence.` | `Gouvernorat, Zone und Fläche passen in einen Satz.` | `Vilayet, bölge ve alan tek cümlede yazılabilir.` |

`{area}` receives `String(reply.requested_area)` (raw integer, Q3). Markup: the area line is
`<p className="dalila-requested-area" data-testid="dalila-requested-area">`; the free-text field is
`<p className="field" data-testid="dalila-free-text">` with a `<label>`, `<input name="text">` (id from `useId`,
`maxLength={TEXT_MAX}`, `defaultValue={state.text}`), `<span className="field-note">` and
`<button type="submit" className="ack-submit">` labelled `send`. No CSS rule added.

## Work units

### A1: Contract fields (area, lot number, tag label)

- **Module:** `platform/modules/dalila_conversation` (contract)
- **Depends on:** none
- **Files:** `platform/modules/dalila_conversation/contract.py`,
  `platform/modules/dalila_conversation/tests/test_contract.py`,
  `platform/app/tests/test_api_dalila_conversation.py`.
- **Change:** the four additions of Shared definitions, with one-line comments, and the `DialogueState` validator.
  Add `"requested_area"` to `KEYS` and `"lot_number"` to `VIEW_KEYS` (`test_api_dalila_conversation.py:11-13`);
  add `lot_number` to the field set pinned at `test_contract.py:93`. No new contract function.
- **Tests** (`test_contract.py`): `test_reply_requested_area_defaults_to_none`,
  `test_reply_requested_area_bounds` (1 and `MAX_REQUESTED_AREA` accepted; 0, -1, `MAX + 1` and `"5000"` refused),
  `test_view_lot_number_optional` (absent → `None`; « A1 » kept as is), `test_tag_label_optional_and_bounded`
  (default `None`; 33 characters refused), `test_shown_lot_numbers_parallel` (`()` with three ids accepted; three
  numbers with three ids accepted; two numbers with three ids refused; an old stored JSON without the field loads
  with `()`). `test_reply_shape_matches_contract` fails before A1 with the widened sets and passes after.
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_contract.py app/tests/test_api_dalila_conversation.py`
  is green.

### A2: Area in a sentence

- **Module:** `platform/modules/dalila_conversation` (parse)
- **Depends on:** none
- **Files:** `platform/modules/dalila_conversation/parse.py`,
  `platform/modules/dalila_conversation/tests/test_find_area.py` (new).
- **Change:** add `NON_SURFACE_UNITS` and `find_area` implementing area rules 2 to 7 of the Approach (rule 1 is the
  caller's), reusing `_NUMBER`, `_CUES`, `_words`, `_value`, and `read_area` on the slice. The "next word" after a
  run is the text after it, spaces folded and casefolded, up to the next space or non-letter-non-digit character; a
  cue may be two words (« متر مربع », « mètres carrés »), checked before the unit list. `read_area` is unchanged.
- **Tests** (`test_find_area.py`): `test_single_cued_number` (« je cherche 5000 m2 à | », « 5000m2 »,
  « نحب ٥٠٠٠ متر مربع في | » → 5000, `allow_uncued=False`); `test_cued_alone_is_read_without_place`
  (« 5000 m2 », `allow_uncued=False` → 5000); `test_uncued_needs_a_place` (« Kairwan 2026 » and « 5000 » with
  `allow_uncued=False` → `None`; « 5000 » with `allow_uncued=True` → 5000); `test_cued_wins_over_uncued`
  (« 2 lots de 5000 m2 » → 5000); `test_two_cued_numbers_unclear`; `test_two_uncued_numbers_unclear`
  (`allow_uncued=True`); `test_non_surface_unit_is_unclear` (« 5 hectares à | », « 2 ha », « 3 km », « 5000 mètres »,
  « 2 هكتار » → `UNCLEAR`); `test_read_area_checks_apply` (« -5000 m2 », « 5,5 m2 », « 0 m2 », `MAX` and `MAX + 1`,
  « 50 000 000 m2 »); `test_thousand_separator` (« 5 000 m2 » → 5000); `test_separator_mark_breaks_grouping`
  (« | 2 500 m2 » → 2500 only when no place removed the 2; « 2 | 500 m2 » → 500); `test_number_words`
  (« deux mille m2 » → 2000); `test_number_glued_to_letters_skipped` (« 5000dt », « 3eme », « n7eb » → `None` with
  `allow_uncued=True`); `test_no_number`; `test_read_area_unchanged` (`read_area("n7eb 5000 m2 f X")` is `UNCLEAR`).
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_find_area.py modules/dalila_conversation/tests/test_parse_area.py`
  is green.

### A3: Several answers in one turn, through the flow

- **Module:** `platform/modules/dalila_conversation` (flow)
- **Depends on:** A1 (`shown_lot_numbers`)
- **Files:** `platform/modules/dalila_conversation/flow.py`,
  `platform/modules/dalila_conversation/tests/test_flow_fill.py` (new).
- **Change:**
  - Wherever `next_state` clears `shown_lot_ids`, also clear `shown_lot_numbers` (governorate, zone, ranked→zone).
  - Add `fill`:
    1. `state.step` not in `("governorate", "zone")`, or a restart option passed, raises `TransitionRefused`.
    2. `pending = None if area_unclear else (area if area is not None else state.requested_area)`.
    3. At `governorate` with `governorate`: `state = next_state(state, choice=governorate)`.
    4. Then at `zone` with `zone`: `state = next_state(state, choice=zone)`. A `zone` given at `governorate` is
       ignored.
    5. `pending` not `None`: at `area` return `next_state(state, area=pending)`, else return
       `state.model_copy(update={"requested_area": pending})`.
    6. `pending` is `None`: return `state.model_copy(update={"requested_area": None})` (an unclear area drops a
       stored one; at `area` the field is already `None`).
  - `pending_term` is not touched (the service clears it). Two docstring lines.
- **Tests** (`test_flow_fill.py`, five-language options, invented codes): `test_governorate_only_moves_to_zone`,
  `test_governorate_and_zone_move_to_area`, `test_all_three_move_to_ranked`,
  `test_area_only_is_kept_pending_at_governorate`, `test_pending_area_survives_buttons`,
  `test_new_area_replaces_pending`, `test_unclear_area_drops_pending` (pending 5000 at `zone`, `fill(zone=…,
  area_unclear=True)` → step `area`, `requested_area is None`), `test_any_zone_with_pending_area_ranks`,
  `test_zone_ignored_without_governorate`, `test_refused_outside_governorate_and_zone`,
  `test_restart_option_refused`, `test_restart_clears_pending_area`, `test_wrong_kind_of_button_refused`,
  `test_widening_clears_shown_lot_numbers` (a `ranked` state with ids and numbers, zone button → both empty).
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_flow_fill.py modules/dalila_conversation/tests/test_dialogue_state.py`
  is green.

### A4: The sentence matcher and the slot reader

- **Module:** `platform/modules/dalila_conversation` (match)
- **Depends on:** A2
- **Files:** `platform/modules/dalila_conversation/match.py`,
  `platform/modules/dalila_conversation/tests/test_match.py` (new).
- **Change:** rewrite `match.py` around Shared definitions; keep `_learnable` and `_published`; remove
  `typed_choice`, `Ambiguous`, `AMBIGUOUS`. Imports: `re`, `unicodedata`, `dataclasses`, `typing`/`collections.abc`,
  `logging`, `modules.dalila_learning.contract`, `modules.dalila_conversation.contract`,
  `modules.dalila_conversation.parse`. The source must not contain the words "inference" or "agent". No text logged.
  Rules:
  - `tokens_of`: scan the original text; a token is a maximal run of characters `c` with `c.isalnum()`, or
    `unicodedata.category(c).startswith("M")`, or `c == "ـ"`; `word = learning.normalize_term(token)` with digits
    made ASCII; tokens whose word is empty are dropped.
  - Canonical label word and typed variants: as the Approach (Arabizi digits on Latin words with a letter; label
    loses a leading `ال`; typed Arabic word without one prefix of `ARABIC_PREFIXES`, or one letter of
    `ARABIC_LETTER_PREFIXES`, each when three letters remain).
  - Tier 1: each option of `_learnable(offered)`, each distinct label: canonical words `f1..fn` match tokens
    `i..i+n-1` (none in `used`) when each `fk` is in token `i+k-1`'s variants. Keep **every** matching run.
  - Tier 2, only when tier 1 hit nothing: runs of 1 to `MAX_TERM_WORDS` unused tokens, words joined with one space,
    looked up in `synonyms`; keep every run whose concept key is an offered learnable option.
  - Decision: drop an option only when every one of its runs lies strictly inside a run of another hit option; one
    option left → `option` with `used` = all its runs' indexes; two or more → `candidates` in `offered` order, `used`
    = all their runs' indexes.
  - `read_slots`: `tokens = tokens_of(text)`; `published = _published(synonyms)`. At `governorate`: match
    `offered`; single → `governorate`, then match `zones_of(value)` with `used`; ambiguous → no zone. At `zone`:
    match `offered`. `place = any match or ambiguity`. Build the area text: `text` with every used token's span
    replaced by `" | "` (from the end backwards). `parse.find_area(area_text, allow_uncued=place)`: int → `area`,
    `UNCLEAR` → `area_unclear=True`, `None` → neither.
- **Tests** (`test_match.py`; five-language invented options: governorates `governorate:31` « Kasbaline » /
  « القصبالين », `governorate:32` « Ain Hamra » / « عين الحمراء », `governorate:33` « Kasbaline Nord » / « القصبالين
  الشمالية », `governorate:35` « Le Morne » / « المرن »; zones of 31: `zone:301` « Zone du Lac » / « منطقة البحيرة »,
  `zone:302` « Zone du Lac 2 » / « منطقة البحيرة 2 », `zone:303` « Kasbaline » / « القصبالين », `zone:304` « Medina »
  / « المدينة », `zone:305` « MÉDINA » / « المدينة », plus `zone:any`):
  - `test_exact_label`, `test_case_accents_punctuation` (« KASBALINE », « Kasbalîne », « kasbaline? » → 31),
  - `test_arabic_article_and_proclitics` (« القصبالين », « قصبالين », « بالقصبالين », « في القصبالين »,
    « للقصبالين », « والقصبالين » → 31), `test_harakat_inside_word` (an Arabic name written with a fatha → 31),
  - `test_arabizi_digits` (« 9asbaline » → 31; « 3in 7amra » → 32; « 7 » alone → nothing),
    `test_arabizi_digit_only_inside_letters` (« 9 asbaline » → nothing),
  - `test_near_spelling_is_a_miss` (« kasbalin », « kasbalyne » → nothing),
  - `test_partial_name_does_not_match` (« kasba », « ain », « hamra », « morne » → nothing; « le morne » → 35),
  - `test_extra_words` (« je cherche un terrain à Kasbaline svp » → 31),
  - `test_two_names_are_ambiguous` (« Kasbaline ou Ain Hamra » → 31, 32),
  - `test_separately_named_shorter_place_is_ambiguous` (« Kasbaline Nord ou Kasbaline » and « Kasbaline ou
    Kasbaline Nord » → candidates 31, 33), `test_longer_name_wins_by_containment` (« kasbaline nord » → 33),
  - `test_same_name_twice_is_ambiguous` (zones: « medina » → 304, 305),
  - `test_label_digits_must_be_equal` (zones: « zone du lac 2 » → 302; « zone du lac 3 » → 301),
  - `test_any_zone_and_restart_never_matched`, `test_label_beats_synonym`, `test_synonym_in_a_sentence`
    (`{"qayrawan": ConceptRef(kind="governorate", code=31)}`), `test_synonym_of_unoffered_code_ignored`,
    `test_synonyms_failure_is_empty`,
  - `test_governorate_words_are_not_a_zone` (« n7eb 5000 m2 f Kasbaline » at `governorate` → 31, zone `None`
    although zone 303 is « Kasbaline », area 5000),
  - `test_full_sentence_slots` (« je cherche 5000 m2 à Kasbaline zone du lac » → 31, 301, 5000),
  - `test_zone_digit_not_grouped_into_area` (at `zone` of 31: « zone du lac 2 500 m2 » → 302 and 500; « zone du lac
    2 5000 » → 302 and 5000; offered without 302: « zone du lac 2 500 m2 » → 301 and 2500, the documented grouping),
  - `test_cued_area_alone` (« 5000 m2 » → area only), `test_uncued_alone_is_nothing` (« 5000 », « Kairwan 2026 » →
    `found` false), `test_uncued_next_to_place` (« Kasbaline 5000 » → 31, 5000; Q5: « zone du lac 3 » at `zone` →
    301, area 3),
  - `test_unit_word_makes_area_unclear` (« 5 hectares à Kasbaline zone du lac » → 31, 301, `area_unclear`),
  - `test_area_out_of_range_with_place` (« 50 000 000 m2 à Kasbaline » → 31, `area_unclear`),
  - `test_zone_step_reads_zones_only` (offered = zones of 31: « Ain Hamra » → nothing),
  - `test_ambiguous_governorate_reads_no_zone` (« Kasbaline ou Ain Hamra zone du lac 5000 » → ambiguous 31, 32,
    zone `None`, area 5000),
  - `test_nothing_found` (« bonjour », « ?! »), `test_no_detection_no_similarity` (RA1).
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_match.py` and
  `cd platform && lint-imports` are green.

### L1: Lot numbers on the view, the buttons, the tags, the voice and the gate

- **Module:** `platform/modules/dalila_conversation` (render, choices, tags, spoken, spec)
- **Depends on:** A1
- **Files:** `platform/modules/dalila_conversation/render.py`, `platform/modules/dalila_conversation/choices.py`,
  `platform/modules/dalila_conversation/tags.py`, `platform/modules/dalila_conversation/spoken.py`,
  `platform/modules/dalila_conversation/spec.py`, `platform/modules/dalila_conversation/tests/test_lot_number.py`
  (new).
- **Change:**
  - `render.ranked_views`: copy `lot_number=ranked.lot.lot_number`.
  - `choices.lot_choices(shown_lot_ids, shown_lot_numbers=())` as Shared definitions; `choices_for` passes
    `state.shown_lot_numbers` at `ranked`, and at `done` keeps each remaining id with its own number (pairs filtered
    together; numbers empty → ids).
  - `tags.for_reply(state, ranked)`: `LOT` and `PDF` tags get `label=view.lot_number`; `CHOIX` tags get the number of
    that id from `zip(state.shown_lot_ids, state.shown_lot_numbers)` when known, else `None`. `ref` stays the id.
  - `spoken.match_choice`: for an option whose key starts with `lot:`, also score each label's last word as a form
    (so « A1 » or « 05 » alone meets « Lot A1 », « Lot 05 »); the digit rule and the threshold are unchanged. The
    module docstring gains one sentence.
  - `spec.py`: the `rank_lots` `ToolSpec` gets `opaque_fields=["ranked.lot.lot_number"]` (the agent's validator,
    `agent/contract.py:319-333`, checks the path names a str leaf when the spec is built).
- **Tests** (`test_lot_number.py`, invented lot numbers « A1 », « 05 », « B-12 », and `None`):
  `test_view_copies_lot_number` (a `RankingResult` built in the test → views carry the numbers, `None` kept);
  `test_lot_button_labels_use_number` (« Lot A1 », « القطعة A1 », « Grundstück A1 », « Parsel A1 »; key `lot:1002`,
  value 1002; a `None` or blank number → « Lot 1002 »); `test_done_buttons_keep_pairs` (state at `done` with ids,
  numbers and one chosen id → the remaining buttons carry their own numbers); `test_old_state_without_numbers_uses_ids`;
  `test_tags_carry_number_label` (`LOT`/`PDF` labels from views, `CHOIX` label from the state, `ref` is the id);
  `test_spoken_bare_lot_number_matches` (offered « Lot A1 », « Lot 05 »: « A1 » → `lot:<id of A1>`, « lot 05 » →
  `lot:<id of 05>`, « 5 » → `None`, « lot 14 » → `None`); `test_spec_marks_lot_number_opaque` (`build_spec("fr")`
  builds and lists the path); `test_gate_refuses_lot_number_in_prose` (`gate.gate_problems` on a prose containing
  « A1 » with a tool fact of path `ranked.lot.lot_number` and display « A1 » → `LOT_VALUE_IN_PROSE`). Existing
  `test_choices.py`, `test_tags.py`, `test_spoken.py`, `test_grounding_gate.py`, `test_spec_languages.py` pass
  unchanged.
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_lot_number.py modules/dalila_conversation/tests/test_choices.py modules/dalila_conversation/tests/test_tags.py modules/dalila_conversation/tests/test_spoken.py modules/dalila_conversation/tests/test_grounding_gate.py`
  and `lint-imports` are green.

### A5: The turn reads free text before the area step

- **Module:** `platform/modules/dalila_conversation` (service, texts, docs)
- **Depends on:** A1, A3, A4, L1
- **Files:** `platform/modules/dalila_conversation/service.py`, `platform/modules/dalila_conversation/texts.py`,
  `platform/modules/dalila_conversation/README.md`, `platform/modules/dalila_conversation/tests/test_free_text.py`
  (new), `platform/modules/dalila_conversation/tests/test_requested_area.py` (new),
  `platform/modules/dalila_conversation/tests/test_lot_numbers_shown.py` (new),
  `platform/modules/dalila_conversation/tests/test_typed_match.py`,
  `platform/modules/dalila_conversation/tests/test_language.py`,
  `platform/modules/dalila_conversation/tests/test_catalogues.py`.
- **Change:**
  - `texts.py`: add `TEXTS["ambiguous"]`.
  - `service.py`:
    - `_zones_of(governorate_id) -> list`: `choices.zone_choices(governorate_id)` in a `try` (type-only log, `[]`).
    - `_ambiguous(state, conversation_id, options) -> ConverseReply`: `language=state.language`, step `state.step`,
      text `TEXTS["ambiguous"][state.language]`, tags `tags.for_reply(state, [])`, choices `[*options]` plus
      `choices.restart_choice()` only at `zone`, outcome `"restate"`, `model_written=False`.
    - `_with_area(reply, state)`: `reply.model_copy(update={"requested_area": state.requested_area})`.
    - Where `shown_lot_ids` is set from views (`:136`, `:170`), also set
      `shown_lot_numbers=tuple(view.lot_number for view in ranked)`.
    - `_turn`, text branch at `governorate`/`zone` (replaces `:283-293`):
      `reading = match.read_slots(request.text, step=state.step, offered=_safe_choices(state), zones_of=_zones_of, synonyms=learning.published_synonyms)`.
      Not `reading.found` → today's `_pending_after_miss` and restate. Else
      `moved = flow.fill(_cleared(state), governorate=reading.governorate, zone=reading.zone, area=reading.area, area_unclear=reading.area_unclear)`
      (`TransitionRefused` → `_cleared(state)` and restate); `reading.ambiguous` →
      `return moved, _ambiguous(moved, conversation_id, list(reading.ambiguous))`; `moved.step == "area"` and
      `reading.area_unclear` → `return moved, _question(moved, conversation_id, "question", area_unclear=True)`; else
      `return _advance(moved, conversation_id)`. `_language_of` still runs first (language detection and the area
      step's conversion are unchanged).
    - `_turn`, choice branch: at `governorate`/`zone`, a picked key other than restart moves with
      `flow.fill(state, governorate=picked)` or `flow.fill(state, zone=picked)`; `_record_pair` and
      `_advance(_cleared(moved))` unchanged; other cases keep `next_state`.
    - `converse` and `resume`: `reply = _with_area(reply, state)` right before `memory.save` (after the exception
      reset too).
    - `_turn` docstring updated. Nothing logs `request.text` or a label.
  - `README.md` (French): the sentence reading, the area rules (place words removed first, units, un-cued only next
    to a place, an unclear area never reuses a stored one), the pending area, `requested_area`, the lot number shown
    instead of the id, the voice behaviour, the unchanged learning capture on a miss.
  - `test_typed_match.py`: the same-name-twice test also asserts text `TEXTS["ambiguous"]["fr"]` and keys
    `["zone:1", "zone:2", "flow:restart"]`; the two synonym tests that type « El-Kairouan » / « El Kairouan » use the
    term `qayrawan` (map key and typed text), since « El Kairouan » now contains the label word « Kairouan ».
  - `test_language.py`: the three « نحب أرض في صفاقس » tests assert `reply.step == "zone"`,
    `reply.text == TEXTS["question_zone"][<same language as before>]` and stored `governorate_id == 20`; language and
    script asserts kept.
  - `test_catalogues.py:15`: `len(TEXTS)` 11 → 12 (the test name's count follows).
- **Tests** (invented world: `governorate_names` monkeypatched to 31 « Kasbaline » / « القصبالين » and 32 « Ain
  Hamra » / « عين الحمراء » via `tools.GovernorateName`; a `FakeReads` with `Zone` objects built directly (31:
  « Zone du Lac » with four lots numbered « A1 », « A2 », « 05 », `None`; « Zone du Lac 2 », « Kasbaline », « Medina »,
  « MÉDINA » with one lot each; 32: « Zone Ennour » with three); `stub_agent`; synonyms `{}`; `record_evidence`
  recorded):
  - `test_free_text.py`: `test_full_sentence_ranks_at_once`; `test_arabizi_sentence_fills_governorate_and_area`;
    `test_arabic_sentence` (`language="ar"`); `test_sentence_without_zone_asks_the_zone`;
    `test_cued_area_first_then_buttons_rank` (« 5000 m2 » at `governorate` → question_governorate, pending 5000;
    `governorate:31`, `zone:301` → `ranked` without an area question); `test_bare_number_at_governorate_restates`
    (« 5000 » → outcome `restate`, nothing stored); `test_governorate_and_zone_then_area_asked`;
    `test_unclear_area_with_place_asks_area_later` (text `restate_area`, outcome `question`);
    `test_unclear_new_area_never_reuses_stored` (state at `zone` of 31 with pending 5000: « zone du lac 6000 m2 ou
    7000 m2 » → step `area`, `restate_area`, `requested_area is None`, no agent call);
    `test_hectares_never_rank` (« 5 hectares à Kasbaline zone du lac » → step `area`, `restate_area`);
    `test_ambiguous_governorate_offers_the_candidates` (« Kasbaline ou Ain Hamra 5000 » → keys exactly
    `["governorate:31", "governorate:32"]`, pending 5000; `governorate:32` accepted);
    `test_ambiguous_zone_keeps_governorate_and_area` (« medina 5000 m2 » at `zone` of 31 → the two Medina keys plus
    restart, pending 5000); `test_zone_step_free_text`; `test_unmatched_text_restates_as_before` (« bonjour »: outcome
    `restate`, step question and buttons, pending term captured); `test_found_text_clears_pending_term`;
    `test_spoken_sentence_holds_no_term`; `test_text_at_ranked_still_restates`; `test_no_agent_call_before_ranking`;
    `test_typed_sentence_not_in_logs` (caplog at DEBUG over « SENTINEL-WORD-4417 5000 m2 à Kasbaline »);
    `test_restart_after_pending_area_clears_it`.
  - `test_requested_area.py`: `test_arabizi_area_is_shown` (state at `area`, « n7eb 5000 m2 » → 5000);
    `test_reply_area_equals_saved_state_at_every_step`; `test_resume_shows_area`; `test_failure_reset_shows_no_area`;
    `test_spoken_reply_carries_area` (`voice.synthesize` stubbed to `None`, « 5000 » at `area`).
  - `test_lot_numbers_shown.py`: `test_ranked_reply_shows_numbers` (views carry « A1 »…, lot buttons « Lot A1 »,
    `LOT` tag labels; the lot with no number shows its id); `test_done_step_keeps_numbers` (choose `lot:<A1 id>` →
    remaining buttons keep their numbers, the `CHOIX` tag label is « A1 »); `test_resume_keeps_numbers`;
    `test_reply_text_never_prints_lot_id` (with the agent stubbed to a compliant introduction, and with the code
    fallbacks, no lot id appears in `reply.text`).
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`
  and `lint-imports` are green; `test_learning_capture.py`, `test_insight_events.py`, `test_restate.py`,
  `test_parse_area.py`, `test_spoken.py`, `test_spoken_languages.py`, `test_language_en_de_tr.py` pass unchanged.

### W1: Messages for the area line and the free-text field

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/messages/en.json`, `web/messages/de.json`,
  `web/messages/tr.json`.
- **Change:** the four keys of Shared definitions, right after `areaValue`, exact texts.
- **Tests:** existing `web/tests/dalila-locales.test.ts`, `web/tests/i18n-messages.test.ts`.
- **Done when:** `cd web && npx vitest run tests/dalila-locales.test.ts tests/i18n-messages.test.ts` is green.

### W2: The screen shows the area, takes free text, and knows the lot number

- **Module:** `web/`
- **Depends on:** W1
- **Files:** `web/lib/dalila-conversation.ts`, `web/components/dalila/conversation.tsx`,
  `web/app/[locale]/(dalila)/dalila/actions.ts`, `web/tests/dalila-conversation-free-text.test.tsx` (new),
  `web/tests/dalila-conversation-actions.test.ts` (new).
- **Change:**
  - `dalila-conversation.ts`: the three optional fields of Shared definitions. `isReply` unchanged.
  - `conversation.tsx`: before `<RankedLots …/>` (`:163`) the area line when
    `Number.isInteger(reply.requested_area) && (reply.requested_area as number) > 0`; after `RankedLots`, at
    `governorate`/`zone`, the free-text field, before `ChoiceButtons`. The area field (`:164-173`) unchanged.
  - `actions.ts` `converse`: a non-empty `choice` makes `text: null` for `buildRequest`.
- **Tests:** `dalila-conversation-free-text.test.tsx` (static render, real catalogues, invented replies with
  `language`): `test_requested_area_shown_before_ranked_lots`, `test_requested_area_shown_while_pending`,
  `test_no_area_line_without_area` (`null`, absent, `0`, `1.5`), `test_arabic_area_line`,
  `test_free_text_field_at_governorate_and_zone`, `test_area_step_keeps_area_field`,
  `test_no_text_field_at_ranked_and_done`, `test_free_text_field_precedes_choice_buttons`.
  `dalila-conversation-actions.test.ts` (mocks as `tests/dalila-map-actions.test.ts`):
  `test_choice_wins_over_typed_text`, `test_text_alone_is_sent`, `test_neither_is_invalid`. Existing screen, ranked,
  workspace and map-demo tests pass unchanged.
- **Done when:** `cd web && npm run typecheck && npx vitest run` is green.

### W3: The lot tag chip shows the lot number

- **Module:** `web/`
- **Depends on:** W2 (`Tag.label`)
- **Files:** `web/components/dalila/tag-chip.tsx`, `web/tests/dalila-tag-chip.test.tsx` (new).
- **Change:** the chip text is ``{t(`tags.${tag.kind}`)} · {tag.label ?? String(tag.ref)}`` (a blank label counts as
  absent); the React `key` stays on `ref`.
- **Tests:** `test_chip_shows_label_not_id` (`{kind: "LOT", ref: 1002, label: "A1"}` → « Lot · A1 », no « 1002 »),
  `test_chip_without_label_shows_ref`, `test_pdf_chip_keeps_soon_note`.
- **Done when:** `cd web && npm run typecheck && npx vitest run tests/dalila-tag-chip.test.tsx` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | A1, A2, W1 | No dependency; disjoint files (contract and two key-set tests; parse and a new test; five message files) |
| 2 | A3, A4, L1, W2 | A3 and L1 need A1; A4 needs A2; W2 needs W1; disjoint files (flow; match; render, choices, tags, spoken, spec; web lib, conversation, action) |
| 3 | A5, W3 | A5 needs A1, A3, A4, L1; W3 needs W2; disjoint files (service, texts, README, six test files; tag chip) |

Gates: after wave 1, from `platform/`, `lint-imports` and
`pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`. After wave 2 the module suite is
red by design (`service.py` still calls the removed `match.typed_choice`), so the Python gate is
`pytest -rs modules/dalila_conversation/tests/test_match.py modules/dalila_conversation/tests/test_find_area.py modules/dalila_conversation/tests/test_flow_fill.py modules/dalila_conversation/tests/test_lot_number.py modules/dalila_conversation/tests/test_choices.py modules/dalila_conversation/tests/test_tags.py modules/dalila_conversation/tests/test_spoken.py`
plus `lint-imports`; the full module gate runs after wave 3. Web: `npm run typecheck` and `npx vitest run` after
each wave, `npm run build` after wave 3.

## Files changed (for afi-39, #297, and the UI-upgrade plan)

Modified:
- `platform/modules/dalila_conversation/contract.py` (`ConverseReply.requested_area`, `RankedLotView.lot_number`,
  `DialogueState.shown_lot_numbers` and its validator, `Tag.label`)
- `platform/modules/dalila_conversation/parse.py` (`NON_SURFACE_UNITS`, `find_area`; `read_area` unchanged)
- `platform/modules/dalila_conversation/flow.py` (`fill`; `next_state` also clears `shown_lot_numbers`)
- `platform/modules/dalila_conversation/match.py` (sentence matcher, `read_slots`; `typed_choice`, `Ambiguous`,
  `AMBIGUOUS` removed)
- `platform/modules/dalila_conversation/render.py`, `choices.py`, `tags.py`, `spoken.py`, `spec.py` (lot numbers)
- `platform/modules/dalila_conversation/service.py`, `texts.py`, `README.md`
- `platform/modules/dalila_conversation/tests/test_contract.py`, `test_typed_match.py`, `test_language.py`,
  `test_catalogues.py`
- `platform/app/tests/test_api_dalila_conversation.py` (`KEYS`, `VIEW_KEYS`)
- `web/lib/dalila-conversation.ts`, `web/components/dalila/conversation.tsx`, `web/components/dalila/tag-chip.tsx`,
  `web/app/[locale]/(dalila)/dalila/actions.ts`
- `web/messages/fr.json`, `ar.json`, `en.json`, `de.json`, `tr.json`

New:
- `platform/modules/dalila_conversation/tests/test_find_area.py`, `test_flow_fill.py`, `test_match.py`,
  `test_lot_number.py`, `test_free_text.py`, `test_requested_area.py`, `test_lot_numbers_shown.py`
- `web/tests/dalila-conversation-free-text.test.tsx`, `web/tests/dalila-conversation-actions.test.ts`,
  `web/tests/dalila-tag-chip.test.tsx`

Not changed: `gate.py` (already refuses any `ranked…` fact; L1 makes the lot number one), `memory.py`,
`insight_events.py`, `dalila_learning`, `dalila_tools`, `ranked-lots.tsx` (cards: UI-upgrade plan), map files,
`mobile/`.

## Test strategy

- Three points of truth: rules RA1 to RA13 and the matching, area and lot-number rules; tests written from spec
  examples; the code. The matcher is exact, so every boundary is a concrete equal / not-equal pair.
- Boundaries: accents, case, punctuation, harakat, ال and proclitics, « في » apart, Arabizi 3/7/9 inside a word and
  not alone, near spellings (misses), extra words, partial names, a label's own Latin article, two names, the same
  name twice, a shorter name also named on its own (both orders), containment, label digits and grouping across a
  removed place word, `zone:any` and restart, synonyms and their failure, cued and bare numbers with and without a
  place, non-m² units, an unclear area over a stored one, out of range (0, `MAX + 1`, 50 000 000), signs and
  decimals, lot number present, blank, `None`, old states without numbers, a lot number in prose.
- Commands: from `platform/`, `pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`,
  `lint-imports`, then `pytest -rs` at the end; from `web/`, `npm run typecheck`, `npx vitest run`, `npm run build`.
- No test needs AFI's data. The 2 pre-existing local-env failures in `test_dalila_widget_wiring.py` stay outside
  this work.
- Not covered by unit tests: real visitors' spellings of real names and the browser feel; browser QA covers the demo.

## Edge cases

- Fresh conversation: « 5000 m2 » → pending area and the line; « 5000 » alone → restate (no unit, no place).
- A sentence naming a governorate whose zone has the same name: the zone is not filled; the zone is asked.
- A governorate with no lot has no button (miss). A governorate whose zones fail to load: filled, zones unread,
  `_advance`'s `none_found` widen path answers.
- Ambiguity at the governorate step offers only the candidates (no restart button exists there).
- Near spellings: misses captured as pending terms; a published synonym resolves them later, also in a sentence.
- « zone du lac 3 » with no « Zone du Lac 3 »: zone « Zone du Lac », pending area 3, visible on the line (Q5).
- « zone du lac 2 500 m2 » with no zone carrying 2: area 2500 (the existing grouping rule).
- An unclear area (two numbers, a unit, out of range) with a stored pending area: the stored one is dropped; never
  ranked on it.
- A lot with no number: its id is shown (fallback); an old stored state without `shown_lot_numbers`: ids shown until
  the next ranking refreshes it.
- Until the UI-upgrade plan lands, the ranked cards (`ranked-lots.tsx`) still print `lot_id`; the buttons and tags
  show the number from this addendum on.
- Text at `ranked`/`done`: restate as today.

## Project rules

- **Numbers from code.** Area by `find_area`/`read_area`; places by exact normal forms; ranks by the tool; lot numbers
  copied from the tool output; no model sees or produces a slot (RA1), and a lot number in prose is refused (RA13).
- **Humans decide.** A match only fills a search slot; lots are chosen by a button; nothing is reserved.
- **Data protection.** No model call added; typed text never logged or published (RA9); the only typed text kept is
  the merged pending term, on a miss, under its capture rules. The state keeps codes, the area and lot numbers
  (AFI's own lot labels, already shown on screen), no visitor text.
- **Inference by task name.** Not touched.
- **Cross-module imports.** `match.py` imports `modules.dalila_learning.contract`; tests import
  `modules.dalila_tools.contract`, `modules.dalila_data.contract`; `lint-imports` gates A4, L1, A5.
- **Citations.** Not touched.
- **Languages.** `TEXTS["ambiguous"]` in the five reply languages; screen texts in fr, ar, en, de, tr; Arabic RTL.
- **No API key.** None needed.

## Interaction surface

- `ConverseReply` / `RankedLotView` / `Tag` consumers: the HTTP adapter (`response_model`), `spoken.py`
  (`SpokenReply.reply`), `insight_events.publish_turn` (step, outcome, candidates; no lot number or area value
  published), `gate.py` (compares `ranked_views` of the agent and the code: both carry `lot_number`, still equal),
  `web/lib/dalila-conversation.ts`, `actions.ts`, `tag-chip.tsx`, `ranked-lots.tsx` (unchanged here),
  `mobile/lib/dalila.ts` (its `isReply` ignores extra fields), `platform/app/tests/test_api_dalila_conversation.py`.
- `match.typed_choice` had one caller (`service.py:283`); afi-39 must use `read_slots`/`match_place`.
- `DialogueState.shown_lot_numbers` is optional with a default, so stored conversations stay valid; the validator
  only refuses a length mismatch, which no old state has.
- Insight events: a turn from `governorate` to `ranked` counts as a search, codes and band from the saved state.
- The UI-upgrade plan consumes `RankedLot.lot_number` (optional in TypeScript: read it as `lot.lot_number ?? null`).
- Schema, migrations, jobs: none.

## Risks and open questions

- Q1 (non-blocking, default: leave as is). A spoken full sentence naming a governorate is taken as that button by
  `spoken.match_choice`; reading whole spoken sentences belongs to #297.
- Q2 (non-blocking, default: no). A zone named without its governorate at the first step is not matched.
- Q3 (non-blocking, default as written by the user). The line shows the raw integer (« Surface demandée : 5000 »).
- Q4 (non-blocking). Mobile shows neither the area nor the lot number; a mobile issue can.
- Q5 (non-blocking, default: keep). Next to a place, a leftover un-cued number is the area (« Kasbaline 5000 »); the
  cost is « zone du lac 3 » read as area 3 when no zone carries 3.
- Q6 (non-blocking, default: exact). Near spellings are misses resolved by the learning loop; fuzzy matching would
  be a separate ruling.
- Q7 (non-blocking, default: optional). `RankedLot.lot_number` is optional in TypeScript (`?: string | null`)
  rather than required as relayed, so the existing `RankedLot` fixtures in map and card tests keep compiling without
  edits in files other units or the UI plan own; the API always sends the key.
- Risk: other sessions commit on this branch while units run; units touch only their listed files.
- Open blocker issues: none. No `BLOCKING` question.

## Verification

1. Gates: from `platform/`, `lint-imports`, `pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`,
   then `pytest -rs`; from `web/`, `npm run typecheck`, `npx vitest run`, `npm run build`.
2. Real path (demo stack, synthetic data, governorate 11): type « n7eb 5000 m2 f » and the governorate name on its
   button: the zone question comes back with the line « Surface demandée : 5000 »; pick a zone: three ranked lots
   without an area question; the lot buttons and lot tags read the AFI lot numbers. Repeat in Arabic with « بال »
   glued; type « 5 hectares à » and the names: the area is asked again; type a nonsense word: restate with the
   buttons; type a number then press a governorate button: the button wins. Say « A1 » at the ranked step by voice:
   that lot is chosen. Check `/ar/dalila` right to left.

## Out of scope

- Voice sentence reading (Q1), cross-governorate zone lookup (Q2), mobile (Q4), fuzzy matching (Q6), the ranked
  cards, pins, map list and table (UI-upgrade plan).
- Free text at the ranked and done steps; aliases added to `config/governorates.yaml` or zone data.
- Any change to `read_area`, `dalila_learning`, `dalila_tools`, the ranking or the map.

## Design review

Round 1 (Codex audit and red team, both `SOUND WITH FIXES`), with the coordinator's rulings:

| # | Raised by | Finding | Verdict | Change |
| --- | --- | --- | --- | --- |
| 1 | audit, red team | Containment kept one run per option, so « Kasbaline Nord ou Kasbaline » picked Nord | Accepted | Every run is kept; an option is dropped only when every run lies inside another option's run; `test_separately_named_shorter_place_is_ambiguous` in both orders |
| 2 | audit, red team | A zone digit was grouped into the area (« zone du lac 2 500 m2 » → 2500); the plan's « zone 2 5000 » example was wrong | Accepted | Tokens carry spans; used place tokens are replaced by `" | "` in the original text before `find_area`; `label_numbers` removed; `test_zone_digit_not_grouped_into_area`, `test_separator_mark_breaks_grouping`; the wrong example replaced |
| 3 | audit, red team | Slicing dropped an unsupported unit (« 5 hectares » → 5) | Accepted | `NON_SURFACE_UNITS`: the word after the number is checked, a non-m² unit gives `unclear`; `test_non_surface_unit_is_unclear`, `test_unit_word_makes_area_unclear`, `test_hectares_never_rank` |
| 4 | red team | An unclear new area silently reused the stored pending area and ranked | Accepted | `fill(..., area_unclear=True)` drops the stored area; `test_unclear_area_drops_pending`, `test_unclear_new_area_never_reuses_stored` |
| 5 | audit, red team | `len(TEXTS)` baseline is 11, not 9 | Accepted | `test_catalogues.py` goes 11 → 12 |
| 6 | audit | « Kairwan 2026 » (`test_learning_capture.py:134`) would read area 2026 | Accepted, ruled | Un-cued numbers count only next to a matched place or an ambiguity (`allow_uncued`); a bare « 5000 » at the governorate step now restates; `test_learning_capture.py` stays unchanged |
| 7 | audit (minor) | A5 size, and its file count stated as nine for eight files | Accepted in part | A4 and A5 stay separate (ruled); A5 now lists nine files exactly (one new lot-number test file added); the wave-2 gate is the new and directly affected test files plus `lint-imports` |
| — | coordinator (user ruling) | Visitors must see the lot number, not `lot_id` | Added | `RankedLotView.lot_number`, `Tag.label`, `DialogueState.shown_lot_numbers` in A1; new unit L1 (render, choices, tags, spoken, spec); service wiring and end-to-end tests in A5; web types in W2; new unit W3 (tag chip). `dalila_tools` already carries `LotFacts.lot_number`, so no ranking-contract change. `RankedLot.lot_number` made optional in TypeScript (Q7) |

Nothing was rejected. Neither reviewer could run the executable gates (no Python environment); they run in
`/implement-plan`.
