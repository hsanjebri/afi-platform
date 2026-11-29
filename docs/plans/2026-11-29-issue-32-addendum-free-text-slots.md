# Dalila: free text in the guided conversation, and the parsed area in the reply (addendum to #32)

- **Issue:** #32 ("Dalila: website with zone map and conversation"), addendum; the main plan is
  `docs/plans/2026-11-29-issue-32-dalila-zone-map-conversation.md`
- **Status:** Draft
- **Kind / product:** features · dalila
- **Modules touched:** `platform/modules/dalila_conversation` (flow, parse, match, service, texts, contract),
  `platform/app/tests` (one key set), `web/` (conversation screen, server action, messages)
- **Plan item:** D1-09 (as the main plan)
- **Base:** the PR #294 branch `issue-32-dalila-zone-map-conversation`, worktree
  `/home/godsliker/AFI-wt/issue-32-dalila-zone-map-conversation`, no new worktree. **Precondition for wave 1:** the
  worktree must hold both the local commit `7bcae1ad` ("third browser-test round") and the remote merge
  `a1383e81` ("Merge origin/main into issue-32-…", on `origin/issue-32-dalila-zone-map-conversation`). At planning
  time the local branch was 1 ahead and 63 behind its remote. Every `path:line` below is read from
  `origin/issue-32-dalila-zone-map-conversation` @ `a1383e81` (the merged tree), because the merge brought a new
  `match.py`, five languages and a learning capture that this plan builds on. `7bcae1ad` touches
  `dalila_conversation/texts.py`, `render.py`, `spec.py` and two tests, so reconciling may need a manual merge of
  `texts.py`. The dispatcher reconciles; no unit does git work.
- **Date:** 2026-11-29

## Context

The decision-maker ruled that #32 also covers back-end work in the guided conversation. Two things are wanted.
First, the area the code parsed from the visitor's words (« n7eb 5000 m2 » gives 5000) is shown on the screen
beside the ranked lots, so the visitor sees what was understood. Second, typed text is read at the governorate and
zone steps as a request, not only as one exact button name: a governorate or zone named in French, Arabic or
Arabizi inside a sentence is matched by code against the buttons of the step, and a whole request in one sentence
(« n7eb 5000 m2 f Kasserine », « je cherche 5000 m2 à Kasserine ») fills every slot it can, asks only what is
missing, and ranks at once when nothing is missing. Nothing is guessed: two possible matches give a question
offering those choices; no match gives today's restate answer.

The merged `main` already reads typed text at those steps, but only when the whole text equals one button label
or a published learned synonym, and it answers an ambiguity with a plain restate (`match.py`, see Current state).
This addendum widens that matcher to word runs inside a sentence, keeps its "no fuzzy matching, no model" rule and
its learning loop, and adds the multi-slot fill.

Another session (afi-39, issue #297 "Dalila free-text and voice assistant") builds on the same files; the exact
list of files this addendum changes is in "Files changed" so the dispatcher can tell it. The repository is public:
every governorate, zone and sentence in the new tests is invented.

## Current state

Evidence from the merged tree (`origin/issue-32-dalila-zone-map-conversation` @ `a1383e81`).

**The turn** (`platform/modules/dalila_conversation/service.py`)
- `service.py:261-309` `_turn(request, state, conversation_id, source="typed")`. A spoken turn first clears the
  pending term (`:273-274`). For typed text: `_language_of` (`:277`); at steps other than `area`,
  `ranked`/`done` restate (`:281-282`); at `governorate`/`zone`
  `found = match.typed_choice(request.text, _safe_choices(state), learning.published_synonyms)` (`:283`): one
  button → `_advance(_cleared(flow.next_state(state, choice=found)))` (`:286-288`); `Ambiguous` → cleared state and
  restate (`:284-285`, `:293`); none → `_pending_after_miss(state, request.text, source)` then restate
  (`:291-293`). At `area`, `parse.read_area(text)` on the converted text (`:294-297`).
- Choice branch (`:298-309`): the key is resolved against `_safe_choices(state)`, moved with `flow.next_state`, a
  typed-source click records the (pending term, button) pair (`_record_pair`, `:248-258`), then
  `_advance(_cleared(moved))`.
- `service.py:225-245`: `_cleared` drops `pending_term`/`pending_step`; `_pending_after_miss` keeps
  `learning.capture_term(text)` as the pending term for a typed miss at governorate or zone, never for speech.
- `service.py:87-95` `_question(state, cid, outcome, *, area_unclear=False, widen=False)`: the restate text is the
  step's question or `restate_area`; buttons are `_safe_choices`. `service.py:196-215` `_advance`.
- `service.py:311-326` `resume`; `service.py:329-343` `converse(request, *, source="typed")`: `memory.begin`,
  `_turn` in a `try` (an exception gives a fresh state and `_unavailable`), `memory.save`,
  `insight_events.publish_turn`, a log line of step, outcome, card count and model flag only.
- `ConverseReply` is built in seven places, each with `language=state.language`; none carries an area.

**The matcher** (`platform/modules/dalila_conversation/match.py`, 63 lines): tier 1 is equality of
`learning.normalize_term(text)` with the normalised label of an offered button in any language; tier 2, only when
tier 1 finds nothing, is equality with a published synonym whose concept is an offered button; `zone:any`, lots and
restart are never matched (`_learnable`, via `ConceptRef.from_choice_key`). The docstring states "No fuzzy matching
and no model". It returns one option, `None`, or the singleton `AMBIGUOUS` (no candidate list).
- `dalila_learning/contract.py:112-121`: `normalize_term` (NFKC, `language.normalize_arabic`, casefold, combining
  marks removed, apostrophes and hyphens to spaces, spaces collapsed; other punctuation is kept) and `capture_term`.
  `:130` `published_synonyms() -> dict[str, ConceptRef]`. `MAX_TERM_WORDS = 4` (`:23`).

**The flow** (`flow.py:26-67`, unchanged by the merge): `next_state(state, *, choice=None, area=None)`; the
governorate transition clears `zone_code`, `requested_area`, `shown_lot_ids`, `chosen_lot_ids` (`:31-35`); the zone
transition clears `requested_area` (`:36-40`); the area transition needs `1 <= area <= MAX_REQUESTED_AREA`
(`:41-44`). One answer per call.

**Area parsing** (`parse.py:49-75`, unchanged by the merge) `read_area`: number words to digits first; a digit run
glued to a letter is skipped; two runs, a touching sign or decimal mark, any tail other than one cue of `_CUES`
(`parse.py:24-27`), or a value outside `1..MAX_REQUESTED_AREA` give `unclear`. « n7eb 5000 m2 f Kasserine » is
`unclear` (tail « m2 f kasserine »).

**Choices** (`choices.py`): labels in five languages; named governorates and zones carry the recorded French name
in `en`, `de`, `tr` (`_named`); `zone_choices` appends `zone:any`; the governorate step offers no restart button,
the zone step does (`choices_for`).

**State and reply** (`contract.py`): `DialogueState` (`:50-69`) has `requested_area` (`ge=1`,
`le=MAX_REQUESTED_AREA`) with no step validator, plus `pending_term`, `pending_step`; `language: Lang` with
`Lang = Literal["fr","ar","en","de","tr"]`. `ConverseReply` (`:138-153`) is strict, `extra="forbid"`, has
`language` and no `requested_area`. `health()` lists five contract functions (`:218-221`).

**Voice** (`spoken.py`; `contract.py` `converse_spoken`): resumes or starts the conversation, runs
`match_choice(transcript, current.choices)` (similarity 0.8, margin 0.1, labels only), then calls
`service.converse(turn, source="speech")` with `choice=key` or `text=transcript`. So voice goes through the same
`_turn`; an unmatched transcript takes the typed-text path without a pending term.

**Prior art checked and not reused** (from the pre-merge tree, still true): `dalila_semantic.map_concepts`
(`dalila_semantic/contract.py:137`) calls an embedding search and a decision model after its exact-label step:
rejected. `language.arabizi_to_arabic` converts lexicon words only and leaves place names unchanged, so
converting Arabizi to Arabic does not make a place name comparable with the Arabic label. Non-contract
normalisers in `proc_contracts/plan_matching.py` and `dalila_widget` are not importable (import-linter,
`platform/pyproject.toml:82-120`). No fuzzy library in `pyproject.toml`.

**Web** (merged tree)
- `web/lib/dalila-conversation.ts:55-67` `Reply` (has `language`, no `requested_area`); `isReply` (`:173`) checks
  a subset of fields and accepts extra ones; `buildRequest` (`:130`) refuses text and choice together.
- `web/components/dalila/conversation.tsx:163` renders `RankedLots`; `:164` the text field only when
  `reply.step === "area"`; `:174` `ChoiceButtons`; all in one `<form>`. No text field before the area step.
- `web/app/[locale]/(dalila)/dalila/actions.ts:23,30`: both `text` and `choice` are read and passed, so a filled
  field plus a pressed button gives `invalid`.
- Messages: `dalila.conversation.areaValue` at `fr.json:91`, `ar.json:91`, `en.json:101`, `de.json:101`,
  `tr.json:101`; no `requestedArea`. `web/tests/dalila-locales.test.ts` requires every French key in en, de, tr with
  the same placeholders.

**Tests touching this** (merged tree)
- `tests/test_typed_match.py` (117 lines): whole-text labels in five spellings, Arabic labels, two zones with the
  same name → `restate` (`:52-57`), `zone:any` and restart not matched by typing (`:58-61`), a label of another
  step not matched (`:64-66`), synonym tiers (`:69-92`), no model call and the words "inference" and "agent" absent
  from `match.py`'s source (`:95-103`), a learning-store failure still restates (`:106-117`).
- `tests/test_learning_capture.py`: misses such as « Kairwan », « el mina », « KAIRWÀN-Nord », « partout » must stay
  misses (they are captured as pending terms). With the matcher of this plan they still match nothing.
- `tests/test_language.py:29,73,82` type « نحب أرض في صفاقس » at the governorate step of the test world, whose
  governorate 20 is labelled صفاقس: today a miss; with sentence reading it fills governorate 20.
- `tests/test_catalogues.py` pins `len(TEXTS) == 9` and five languages per text.
- `tests/test_insight_events.py:97,231` type `SENTINEL-TEXT-7731` at the governorate step and expect `restate`: no
  label inside, and its only digit run is glued to a hyphen-sign, so it stays a miss.
- `platform/app/tests/test_api_dalila_conversation.py:11-12` pins the reply `KEYS`.
- Baseline given by the dispatcher: web 1282 tests pass; Python `dalila_conversation` plus the widget wiring 308
  pass, with 2 local-env failures in `platform/app/tests/test_dalila_widget_wiring.py` that are pre-existing (most
  likely the two `test_anonymous_request_with_valid_key_and_origin_answers[...]` cases, which reach the real data
  port); not caused by this work, not to be touched.

**What does not exist**
- No reading of a name inside a sentence (only whole-text equality); no multi-slot reading; no area extraction from
  a sentence with words after the number; no candidate list on an ambiguity and no "which one?" text; no Arabizi
  digit folding in the typed matcher; no Arabic article handling beyond the label's own spelling; no
  `requested_area` on the reply (Python, web, mobile); no text field before the area step on the web screen.

## Approach

**One pure reader, one flow helper, a thin service change.** At the governorate and zone steps the typed text goes
through a new pure function `match.read_slots`, which returns the governorate, zone and area it found, or the
candidates of an ambiguity. A new `flow.fill` applies those answers through the existing `flow.next_state`
transitions in flow order, and keeps an area that arrives before the area step in `DialogueState.requested_area`
(the "pending" area). `_turn` calls both and answers through the existing `_advance`, `_question`,
`_pending_after_miss`, and a new `_ambiguous`. The area, ranked and done steps are unchanged.

**Matching stays exact (no fuzzy matching, no model).** The merged matcher's rule is kept: a name matches only by
equality of normal forms. What changes is *where* it may sit (any run of consecutive words of the sentence) and the
normal form (two code-only foldings the ruling asks for):

- Words: `learning.normalize_term(text)` (reused through its contract), then every character that is neither a
  letter nor a digit becomes a space, and every Unicode decimal digit becomes its ASCII digit. Labels get the same.
- Arabizi digits: in a Latin word that holds at least one letter, `3→a`, `7→h`, `9→k` (« 3in 7amra » equals
  « Ain Hamra », « 9asbaline » equals « Kasbaline »). A word of digits only is left as it is. Nothing else is
  re-spelled: « Kairwan » still does not equal « Kairouan », so it stays a miss that the learning capture keeps
  (as the existing learning tests require), and a published synonym can then resolve it.
- Arabic article and proclitics: a label word loses a leading `ال` when at least three letters remain; a typed
  Arabic word is compared as written, without a leading `وال`, `بال`, `فال`, `كال`, `لل` or `ال`, and without one
  leading `و`, `ب`, `ل` or `ف` (each only when at least three letters remain). « بالقصبالين », « للقصبالين »,
  « قصبالين » and « القصبالين » all equal the label « القصبالين ».
- A label of `n` words matches a run of `n` consecutive text words whose words are equal one by one, using every
  label of the option (all five languages). A partial name never matches (one word of a two-word name, a prefix).
- Tier 1 (labels) first, over every run. Tier 2 (published synonyms) only for a slot that tier 1 left empty: runs of
  1 to `MAX_TERM_WORDS` words whose `normalize_term` form is a synonym key whose concept is an offered button.
- Decision per slot: one option hit → that option. Two or more → drop each option whose run lies strictly inside
  another hit option's run (« Kasbaline Nord » beats « Kasbaline » in « kasbaline nord »); one left → that option,
  else the options left are the *candidates* (an ambiguity). `zone:any`, lots and restart are never matched (the
  merged `_learnable` rule).

Rejected: a similarity ratio (the merged matcher forbids fuzzy matching, and near spellings are what the learning
loop exists for); converting Arabizi to Arabic first (place names are not converted); `dalila_semantic.map_concepts`
(model and embedding calls).

**Sentence order.** At the governorate step: governorate first; its words are then used; then the zones of that
governorate on the unused words; then the area. At the zone step: zones of the current governorate, then the area.
A governorate typed at the zone step is not read (restart is offered there). Zones are read only inside a known
governorate (open question Q2).

**Area in a sentence (`parse.find_area`).** `read_area` and its rules stay for the area step. At the governorate
and zone steps the area is read by `find_area` on the converted text (the text `read_area` reads today):

1. Number words become digits first (`language.number_words_to_digits`).
2. Candidates are the digit runs of `parse._NUMBER` not glued to a letter on either side, except that a run directly
   followed by a cue of `_CUES` (after optional spaces, the cue ending at a non-letter or the end) is a *cued*
   candidate (« 5000m2 », « 5000 m2 », « 5000 متر مربع »).
3. At least one cued candidate: exactly one gives that number; two or more give `unclear`.
4. Otherwise, un-cued candidates whose value is a digit-only word of a matched run (a label or synonym the reader
   used) are dropped, one per occurrence (« Zone du Lac 2 5000 » gives 5000); then one left gives that number, none
   gives `None`, two or more give `unclear`.
5. The chosen run then passes `read_area`'s own checks: `find_area` calls `read_area` on the slice from one
   character before the run to the end of its cue, or to one character after the run. A sign or decimal mark
   touching it, or a value outside `1..MAX_REQUESTED_AREA`, gives `unclear`.

An `unclear` area never blocks the places: they are filled, and when the flow stops at the area step the reply uses
the `restate_area` text.

**The learning loop.** A turn where `read_slots` finds nothing (no place, no area, no ambiguity) is exactly today's
miss: `_pending_after_miss` then restate. A turn that finds anything clears the pending term like any transition.
Clicking a button keeps recording the (pending term, button) pair as today.

**The reply.** `converse` and `resume` set `reply.requested_area` from the state being saved, in one place
(`_with_area`), so the seven builders stay unchanged and the pending area shows as soon as it is understood. An
ambiguity keeps the merged outcome `restate` (insight events unchanged) but its text is `TEXTS["ambiguous"]` and its
buttons are the candidates, plus restart at the zone step only (the governorate step's button resolver offers no
restart, so a restart button there would itself be refused).

**The web screen.** `Reply.requested_area?: number | null`. `conversation.tsx` shows `requestedArea` (« Surface
demandée : 5000 ») directly before `RankedLots` whenever `reply.requested_area` is a positive integer, and renders a
free-text field at the governorate and zone steps with the area field's markup, before the choice buttons, so Enter
submits the field's own send button (the form's first submit button). The server action lets a pressed choice
button win over a filled field.

**Rules this change guarantees, each with a test that fails if it is broken:**

- RA1. *No model, no fuzzy matching.* `match.py` and `parse.find_area` call no model, no `inference`, no embedding,
  no `language.detect`, no `arabizi_to_arabic`, no `difflib`; a free-text turn that does not reach the ranked step
  makes no agent call. Tests: the existing `test_typed_match.py::test_typed_match_calls_no_model` (its source scan
  stays green: `match.py` must not contain the words "inference" or "agent"),
  `test_match.py::test_no_detection_no_similarity` (`language.detect` and `language.arabizi_to_arabic`
  monkeypatched to raise; `difflib` not imported by `match`), `test_free_text.py::test_no_agent_call_before_ranking`.
- RA2. *Never guess.* Two or more candidates for a slot leave it empty; the reply text is `TEXTS["ambiguous"]` and
  the buttons are exactly the candidates in button order (plus restart at the zone step); the other slots the
  sentence filled are kept. Tests: `test_match.py::test_two_names_are_ambiguous`,
  `test_free_text.py::test_ambiguous_governorate_offers_the_candidates`,
  `test_free_text.py::test_ambiguous_zone_keeps_governorate_and_area`, and the updated
  `test_typed_match.py::test_word_equal_to_two_offered_zones_restates`.
- RA3. *Ask only what is missing.* After a fill, the reply is the question of the first missing step; when
  governorate, zone and area are known, the same turn ranks (`next_state`, then `_advance`). Tests:
  `test_free_text.py::test_full_sentence_ranks_at_once`, `test_free_text.py::test_sentence_without_zone_asks_the_zone`.
- RA4. *A miss is today's miss.* When nothing is found, the reply equals today's (outcome `restate`, the step's
  question, the step's buttons) and the pending term is captured as today. Tests:
  `test_free_text.py::test_unmatched_text_restates_as_before`, the existing `test_learning_capture.py` unchanged.
- RA5. *The reply shows the saved area.* On every reply of `converse` and `resume`,
  `reply.requested_area ==` the `requested_area` of the state that call saved. Tests:
  `test_requested_area.py::test_reply_area_equals_saved_state_at_every_step`,
  `test_requested_area.py::test_arabizi_area_is_shown`, `test_requested_area.py::test_failure_reset_shows_no_area`.
- RA6. *A word serves one slot.* Words used by the governorate are not read for a zone; digit words of a matched run
  are not an area unless cued. Tests: `test_match.py::test_governorate_words_are_not_a_zone`,
  `test_find_area.py::test_label_digit_is_not_the_area`.
- RA7. *The area step is unchanged.* Tests: the existing `test_parse_area.py`, `test_restate.py`,
  `test_language.py::test_arabizi_area_parsed_after_conversion` pass unchanged.
- RA8. *A pending area survives button turns and dies with restart.* Tests:
  `test_flow_fill.py::test_pending_area_survives_buttons`, `test_flow_fill.py::test_restart_clears_pending_area`,
  `test_free_text.py::test_area_first_then_buttons_rank`.
- RA9. *Typed text is never logged or published.* Tests: `test_free_text.py::test_typed_sentence_not_in_logs`,
  the existing `test_insight_events.py::test_typed_text_never_in_payload`.
- RA10. *A pressed button wins over a filled field; Enter sends the field.* Tests:
  `dalila-conversation-actions.test.ts::test_choice_wins_over_typed_text`,
  `dalila-conversation-free-text.test.tsx::test_free_text_field_precedes_choice_buttons`.

**Voice.** `spoken.py` is not changed. A transcript naming one button of the step is still taken as that button by
`match_choice` (one slot per spoken turn); a transcript naming no button goes in as text with `source="speech"`
and takes the new path, without a pending term (a spoken « 5000 متر مربع » at the governorate step becomes the
pending area). Stated consequence: a spoken full sentence that names a governorate is matched as that governorate
button by `match_choice`, so its zone and area are asked again. Reading whole spoken sentences is a one-line change
in `converse_spoken` left to #297 (Q1). A spoken turn's reply carries `requested_area` like any other.

## Shared definitions (verbatim; units must use these exact names)

### Python, `platform/modules/dalila_conversation`

```python
# contract.py (A1), inside ConverseReply, after `simulated`
requested_area: int | None = Field(default=None, ge=1, le=MAX_REQUESTED_AREA)

# parse.py (A2)
def find_area(text: str, *, label_numbers: tuple[int, ...] = ()) -> int | None | str:
    """The surface of a sentence (1..MAX_REQUESTED_AREA), None when it holds no candidate, UNCLEAR otherwise."""

# flow.py (A3)
def fill(state: DialogueState, *, governorate: ChoiceOption | None = None, zone: ChoiceOption | None = None,
         area: int | None = None) -> DialogueState:
    """Several answers of one turn, through next_state in flow order; a surface given before the area step is
    kept in `requested_area` until it is used. Only at the governorate and zone steps."""

# match.py (A4): `typed_choice`, `Ambiguous` and `AMBIGUOUS` are removed (only service.py used them)
ARABIZI_DIGITS = {"3": "a", "7": "h", "9": "k"}
ARABIC_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال")
ARABIC_LETTER_PREFIXES = ("و", "ب", "ل", "ف")

def words_of(text: str) -> list[str]: ...      # normalize_term, then non-letter/digit to space, ASCII digits

@dataclass(frozen=True)
class PlaceMatch:
    option: ChoiceOption | None = None                 # the one match, else None
    candidates: tuple[ChoiceOption, ...] = ()          # two or more when ambiguous, else ()
    used: frozenset[int] = frozenset()                 # indexes in words_of(text) of the matched run

def match_place(words: Sequence[str], offered: Sequence[ChoiceOption],
                synonyms: Mapping[str, ConceptRef], *, used: frozenset[int] = frozenset()) -> PlaceMatch: ...

@dataclass(frozen=True)
class SlotReading:
    governorate: ChoiceOption | None = None
    zone: ChoiceOption | None = None
    area: int | None = None
    area_unclear: bool = False
    ambiguous: tuple[ChoiceOption, ...] = ()
    @property
    def found(self) -> bool: ...                       # governorate, zone, area or ambiguous present

def read_slots(text: str, area_text: str, *, step: Literal["governorate", "zone"],
               offered: Sequence[ChoiceOption],
               zones_of: Callable[[int], Sequence[ChoiceOption]],
               synonyms: Callable[[], Mapping[str, ConceptRef]]) -> SlotReading: ...

# texts.py (A5): a tenth TEXTS key, in the five languages
TEXTS["ambiguous"] = {
    "fr": "Plusieurs choix correspondent à votre message. Lequel voulez-vous ?",
    "ar": "أكثر من اختيار يوافق رسالتك. أيّها تقصد؟",
    "en": "Several choices match your message. Which one do you mean?",
    "de": "Mehrere Auswahlmöglichkeiten passen zu Ihrer Nachricht. Welche meinen Sie?",
    "tr": "Mesajınıza birden fazla seçenek uyuyor. Hangisini kastediyorsunuz?",
}
```

`read_slots` semantics: `offered` is the current step's buttons (`_safe_choices(state)`); at `governorate` they are
the governorate buttons, at `zone` the zone buttons of the current governorate (so `zones_of` is used only after a
governorate matched at the governorate step). `synonyms` is called at most once per turn, inside a `try` that turns
an exception into `{}` (as the merged `_published`).

### Web

```ts
// web/lib/dalila-conversation.ts (W2), in interface Reply, after `simulated`
requested_area?: number | null;
```

Message keys in `dalila.conversation` (W1 adds them to all five catalogues, right after `areaValue`):

| Key | fr | ar | en | de | tr |
| --- | --- | --- | --- | --- | --- |
| `requestedArea` | `Surface demandée : {area}` | `المساحة المطلوبة: {area}` | `Requested area: {area}` | `Gewünschte Fläche: {area}` | `İstenen alan: {area}` |
| `freeTextLabel` | `Ou écrivez votre demande` | `أو اكتب طلبك` | `Or type your request` | `Oder schreiben Sie Ihre Anfrage` | `Veya talebinizi yazın` |
| `freeTextPlaceholder` | `ex. « je cherche 5000 m2 à … »` | `مثال: « نحب 5000 م2 في … »` | `e.g. "I need 5000 m2 in …"` | `z. B. „ich suche 5000 m2 in …“` | `örn. "… içinde 5000 m2 arıyorum"` |
| `freeTextNote` | `Gouvernorat, zone et surface peuvent tenir en une phrase.` | `يمكن كتابة الولاية والمنطقة والمساحة في جملة واحدة.` | `Governorate, zone and area can go in one sentence.` | `Gouvernorat, Zone und Fläche passen in einen Satz.` | `Vilayet, bölge ve alan tek cümlede yazılabilir.` |

`{area}` receives `String(reply.requested_area)`: the raw integer, no grouping, no unit, in every locale (Q3).

Markup and hooks: the area line is `<p className="dalila-requested-area" data-testid="dalila-requested-area">`; the
free-text field is `<p className="field" data-testid="dalila-free-text">` holding a `<label>`, an
`<input name="text">` (id from `useId`, `maxLength={TEXT_MAX}`, `defaultValue={state.text}`), a
`<span className="field-note">` and a `<button type="submit" className="ack-submit">` labelled `send`. No CSS rule is
added (it reuses `.field`).

## Work units

### A1: The reply carries the requested area

- **Module:** `platform/modules/dalila_conversation` (contract)
- **Depends on:** none
- **Files:** `platform/modules/dalila_conversation/contract.py`,
  `platform/modules/dalila_conversation/tests/test_contract.py`,
  `platform/app/tests/test_api_dalila_conversation.py`.
- **Change:** add the field of Shared definitions to `ConverseReply` (`contract.py:138-153`) with a one-line
  comment: the surface the code read, copied from the dialogue state. Add `"requested_area"` to `KEYS`
  (`test_api_dalila_conversation.py:11-12`). No new contract function.
- **Tests:** `test_contract.py::test_reply_requested_area_defaults_to_none`,
  `test_contract.py::test_reply_requested_area_bounds` (1 and `MAX_REQUESTED_AREA` accepted; 0, -1 and
  `MAX_REQUESTED_AREA + 1` refused; the string `"5000"` refused, the model being strict).
  `test_reply_shape_matches_contract` fails before A1 with the widened `KEYS` and passes after.
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_contract.py app/tests/test_api_dalila_conversation.py`
  is green.

### A2: Area in a sentence

- **Module:** `platform/modules/dalila_conversation` (parse)
- **Depends on:** none
- **Files:** `platform/modules/dalila_conversation/parse.py`,
  `platform/modules/dalila_conversation/tests/test_find_area.py` (new).
- **Change:** add `find_area` (Shared definitions) implementing precedence rules 1 to 5, reusing `_NUMBER`,
  `_CUES`, `_words`, `_value` and `read_area` on the slice. `read_area` is not modified. Extend the module
  docstring with the sentence rules.
- **Tests** (`test_find_area.py`, spec examples, invented place words):
  - `test_single_cued_number`: « n7eb 5000 m2 f Oued Rimel », « je cherche 5000 m2 à Oued Rimel », « 5000m2 »,
    « نحب ٥٠٠٠ متر مربع في واد الريمل » → 5000.
  - `test_arabizi_digit_inside_word_is_not_a_number`: « n7eb 3and 9a3a » → `None`.
  - `test_number_only`: « 5000 » → 5000.
  - `test_cued_wins_over_uncued`: « 2 lots de 5000 m2 » → 5000.
  - `test_two_cued_numbers_unclear`: « 5000 m2 ou 6000 m2 » → `UNCLEAR`.
  - `test_two_uncued_numbers_unclear`: « 5000 ou 6000 » → `UNCLEAR`.
  - `test_label_digit_is_not_the_area`: `find_area("zone 2 5000", label_numbers=(2,))` → 5000;
    `find_area("zone 2", label_numbers=(2,))` → `None`; `find_area("zone 2 2 m2", label_numbers=(2,))` → 2.
  - `test_read_area_checks_apply`: « -5000 m2 à X » → `UNCLEAR`; « 5,5 m2 » → `UNCLEAR`; « 0 m2 » → `UNCLEAR`;
    `f"{MAX_REQUESTED_AREA} m2"` → `MAX_REQUESTED_AREA`; `f"{MAX_REQUESTED_AREA + 1} m2"` → `UNCLEAR`;
    « 50 000 000 m2 » → `UNCLEAR`.
  - `test_thousand_separator`: « 5 000 m2 à X » → 5000.
  - `test_number_words`: « deux mille m2 à X » → 2000.
  - `test_number_glued_to_other_letters_skipped`: « 5000dt » → `None`; « 3eme zone » → `None`.
  - `test_no_number`: « à Oued Rimel » → `None`.
  - `test_read_area_unchanged`: `read_area("n7eb 5000 m2 f X")` is still `UNCLEAR`.
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_find_area.py modules/dalila_conversation/tests/test_parse_area.py`
  is green.

### A3: Several answers in one turn, through the flow

- **Module:** `platform/modules/dalila_conversation` (flow)
- **Depends on:** none
- **Files:** `platform/modules/dalila_conversation/flow.py`,
  `platform/modules/dalila_conversation/tests/test_flow_fill.py` (new).
- **Change:** add `fill` (Shared definitions). Exact behaviour:
  1. `state.step` not in `("governorate", "zone")` raises `TransitionRefused`; a restart option passed as
     `governorate` or `zone` raises `TransitionRefused` (restart is `next_state`'s, never `fill`'s).
  2. `pending = area if area is not None else state.requested_area`.
  3. At `governorate` with `governorate` given: `state = next_state(state, choice=governorate)`.
  4. Then at `zone` with `zone` given: `state = next_state(state, choice=zone)`. A `zone` given while the step is
     still `governorate` is ignored.
  5. Then, if `pending` is not `None`: at `area`, return `next_state(state, area=pending)`; otherwise return
     `state.model_copy(update={"requested_area": pending})`.
  6. Else return `state`.
  `next_state` is not modified; `pending_term` is not touched (the service clears it). Two lines added to the
  module docstring.
- **Tests** (`test_flow_fill.py`, options built in the test with labels in the five languages, invented codes):
  `test_governorate_only_moves_to_zone`, `test_governorate_and_zone_move_to_area`,
  `test_all_three_move_to_ranked`, `test_area_only_is_kept_pending_at_governorate`,
  `test_pending_area_survives_buttons`, `test_new_area_replaces_pending`, `test_any_zone_with_pending_area_ranks`
  (`zone:any`, value `None`), `test_zone_ignored_without_governorate`,
  `test_refused_outside_governorate_and_zone` (`area`, `ranked`, `done`), `test_restart_option_refused`,
  `test_restart_clears_pending_area` (`next_state` with restart from a pending state → `requested_area is None`),
  `test_wrong_kind_of_button_refused`.
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_flow_fill.py modules/dalila_conversation/tests/test_dialogue_state.py`
  is green.

### A4: The sentence matcher and the slot reader

- **Module:** `platform/modules/dalila_conversation` (match)
- **Depends on:** A2 (`read_slots` calls `parse.find_area`)
- **Files:** `platform/modules/dalila_conversation/match.py`,
  `platform/modules/dalila_conversation/tests/test_match.py` (new).
- **Change:** rewrite `match.py` around Shared definitions, keeping `_learnable` and `_published` as they are and
  removing `typed_choice`, `Ambiguous`, `AMBIGUOUS` (their only caller is `service.py`, rewired in A5; A5 runs in a
  later wave, and the gate after wave 2 is the module's own tests, see Dispatch waves). Imports: `re`,
  `unicodedata`, `dataclasses`, `typing`/`collections.abc`, `logging`, `modules.dalila_learning.contract`,
  `modules.dalila_conversation.contract`, `modules.dalila_conversation.parse`. The source must not contain the words
  "inference" or "agent" (the existing source-scan test). No logging of text; exceptions logged by type only.
  Rules, exactly:
  - `words_of(text)`: `learning.normalize_term(text)`; every Unicode decimal digit to ASCII
    (`unicodedata.decimal`); every character that is neither a letter nor a digit to a space; split.
  - Canonical label word: a Latin word holding a letter maps its digits through `ARABIZI_DIGITS`; an Arabic word
    loses a leading `ال` when at least three letters remain; anything else is unchanged.
  - Text word variants: Latin → `{Arabizi-mapped word}`; Arabic → the word, plus the word without the first prefix
    of `ARABIC_PREFIXES` it starts with, plus the word without one leading letter of `ARABIC_LETTER_PREFIXES`
    (each when at least three letters remain); digit-only → the word.
  - Tier 1: for each option of `_learnable(offered)` and each distinct label (all of `LANGUAGES`), the label's
    canonical words `f1..fn` match the run `i..i+n-1` when no index is in `used` and each `fk` is in the variants of
    text word `i+k-1`. An option is *hit* with its first matching run (leftmost, then longest label).
  - Tier 2, only when tier 1 hit nothing: runs of 1 to `MAX_TERM_WORDS` unused words, each joined with single
    spaces, looked up in `synonyms`; a hit is the offered learnable option whose key equals the concept's key.
  - Decision: as the Approach (one hit; containment pruning; candidates in the order of `offered`).
  - `read_slots`: `words = words_of(text)`; `published = _published(synonyms)` once. At `governorate`:
    `g = match_place(words, offered, published)`; a single match gives `governorate`, its run becomes `used`;
    candidates give `ambiguous` and no zone is read; after a match, `z = match_place(words, zones_of(g.option.value), published, used=g.used)`.
    At `zone`: `z = match_place(words, offered, published)`. A single `z` gives `zone`; candidates give
    `ambiguous`. `label_numbers` = the integers of the digit-only words at the matched runs' indexes.
    `parse.find_area(area_text, label_numbers=...)`: int → `area`; `UNCLEAR` → `area_unclear=True`; `None` →
    neither.
- **Tests** (`test_match.py`; options built in the test with five-language labels, invented: governorates
  `governorate:31` « Kasbaline » / « القصبالين », `governorate:32` « Ain Hamra » / « عين الحمراء »,
  `governorate:33` « Kasbaline Nord » / « القصبالين الشمالية », `governorate:35` « Le Morne » / « المرن »;
  zones of 31: `zone:301` « Zone du Lac » / « منطقة البحيرة », `zone:302` « Zone du Lac 2 » / « منطقة البحيرة 2 »,
  `zone:303` « Kasbaline » / « القصبالين », `zone:304` « Medina » / « المدينة », `zone:305` « MÉDINA » /
  « المدينة » plus `zone:any`; synonyms passed as a plain dict):
  - `test_exact_label`, `test_case_and_accents` (« KASBALINE », « Kasbalîne », « kasbaline? » → 31),
  - `test_arabic_article_and_proclitics` (« القصبالين », « قصبالين », « بالقصبالين », « في القصبالين »,
    « للقصبالين », « والقصبالين » → 31),
  - `test_arabizi_digits` (« 9asbaline » → 31; « 3in 7amra » → 32; « 7 » alone → nothing),
  - `test_arabizi_digit_only_inside_letters` (« 9 asbaline » → nothing),
  - `test_near_spelling_is_a_miss` (« kasbalin », « kasbalyne », « kairwan »-style re-spellings → nothing: no
    fuzzy matching),
  - `test_partial_name_does_not_match` (« kasba » → nothing; « ain » → nothing; « hamra » → nothing; « morne » →
    nothing, the label being « Le Morne »; « le morne » → 35),
  - `test_extra_words` (« je cherche un terrain à Kasbaline svp » → 31),
  - `test_two_names_are_ambiguous` (« Kasbaline ou Ain Hamra » → candidates 31, 32 in button order),
  - `test_same_name_twice_is_ambiguous` (zones: « medina » → candidates 304, 305),
  - `test_longer_name_wins_by_containment` (« kasbaline nord » → 33; « kasbaline » → 31),
  - `test_label_digits_must_be_equal` (zones: « zone du lac 2 » → 302 by containment; « zone du lac 3 » → 301),
  - `test_any_zone_and_restart_never_matched` (« toutes les zones », « recommencer » → nothing),
  - `test_label_beats_synonym` and `test_synonym_in_a_sentence` (`{"qayrawan": ConceptRef(kind="governorate", code=31)}`:
    « je veux qayrawan » → 31; a synonym of a code not offered → nothing),
  - `test_synonyms_failure_is_empty` (a raising `synonyms` callable: labels still match),
  - `test_governorate_words_are_not_a_zone` (`read_slots("n7eb 5000 m2 f Kasbaline", ...)` at `governorate` →
    31, zone `None` although zone 303 is « Kasbaline », area 5000),
  - `test_full_sentence_slots` (« je cherche 5000 m2 à Kasbaline zone du lac » → 31, 301, 5000),
  - `test_number_only` (« 5000 » → only area 5000), `test_area_out_of_range_with_place`
    (« 50 000 000 m2 à Kasbaline » → 31, `area_unclear`),
  - `test_zone_step_reads_zones_only` (offered = zones of 31: « Ain Hamra » → nothing; « zone du lac 5000 » →
    301 and 5000), `test_label_digit_not_area` (« zone du lac 2 » → 302, area `None`),
    `test_uncued_extra_number_is_the_area` (« zone du lac 3 » → 301, area 3; see Q5),
  - `test_ambiguous_governorate_reads_no_zone` (« Kasbaline ou Ain Hamra zone du lac 5000 » → ambiguous 31, 32,
    zone `None`, area 5000),
  - `test_nothing_found` (« bonjour », « ?! », « » after strip → `found` false),
  - `test_no_detection_no_similarity` (RA1).
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation/tests/test_match.py` and
  `cd platform && lint-imports` are green.

### A5: The turn reads free text before the area step

- **Module:** `platform/modules/dalila_conversation` (service, texts, docs)
- **Depends on:** A1, A3, A4
- **Files:** `platform/modules/dalila_conversation/service.py`, `platform/modules/dalila_conversation/texts.py`,
  `platform/modules/dalila_conversation/README.md`, `platform/modules/dalila_conversation/tests/test_free_text.py`
  (new), `platform/modules/dalila_conversation/tests/test_requested_area.py` (new),
  `platform/modules/dalila_conversation/tests/test_typed_match.py`,
  `platform/modules/dalila_conversation/tests/test_language.py`,
  `platform/modules/dalila_conversation/tests/test_catalogues.py`.
  (Nine files, but the three test edits are a few lines each; splitting would put `service.py`'s callers and its
  tests in different waves.)
- **Change:**
  - `texts.py`: add `TEXTS["ambiguous"]` exactly as in Shared definitions.
  - `service.py`:
    - `_zones_of(governorate_id: int) -> list`: `choices.zone_choices(governorate_id)` in a `try` that logs the
      exception type and returns `[]`.
    - `_ambiguous(state, conversation_id, options) -> ConverseReply`: `language=state.language`, step `state.step`,
      text `TEXTS["ambiguous"][state.language]`, tags `tags.for_reply(state, [])`, choices `[*options]` plus
      `choices.restart_choice()` only when `state.step == "zone"`, outcome `"restate"`, `model_written=False`.
    - `_with_area(reply, state) -> ConverseReply`: `reply.model_copy(update={"requested_area": state.requested_area})`.
    - `_turn`, text branch at `governorate`/`zone` (replaces `service.py:283-293`):
      `reading = match.read_slots(request.text, text, step=state.step, offered=_safe_choices(state), zones_of=_zones_of, synonyms=learning.published_synonyms)`
      (`request.text` for names, the converted `text` for the area, as today). Not `reading.found` → today's code:
      `state = _pending_after_miss(state, request.text, source)` and `_question(state, conversation_id, "restate")`.
      Else `moved = flow.fill(_cleared(state), governorate=reading.governorate, zone=reading.zone, area=reading.area)`
      (a `TransitionRefused` gives `_cleared(state)` and today's restate); `reading.ambiguous` →
      `return moved, _ambiguous(moved, conversation_id, list(reading.ambiguous))`; `moved.step == "area"` and
      `reading.area_unclear` → `return moved, _question(moved, conversation_id, "question", area_unclear=True)`;
      else `return _advance(moved, conversation_id)`. Steps `area`, `ranked`, `done` keep today's code.
    - `_turn`, choice branch: at `governorate` or `zone`, for a picked key other than restart, move with
      `flow.fill(state, governorate=picked)` (governorate step) or `flow.fill(state, zone=picked)` (zone step) so a
      pending area is carried; `_record_pair` and `_advance(_cleared(moved))` stay as they are. Every other case
      keeps `flow.next_state`.
    - `converse` and `resume`: `reply = _with_area(reply, state)` right before `memory.save`, with the state being
      saved (in `converse`, after the exception reset too), so the saved state, the published event and the
      returned reply agree.
    - Update `_turn`'s docstring (`:263-272`) to the new reading. Nothing logs `request.text`, `text` or a label.
  - `README.md` (French): in « Un tour, dans l'ordre », the sentence reading at the governorate and zone steps (code
    only, exact normal forms, Arabizi digits 3/7/9, Arabic article, never a guess), the area precedence, the pending
    area, `requested_area`, the voice behaviour of the Approach, and the unchanged learning capture on a miss.
  - `test_typed_match.py`: `test_word_equal_to_two_offered_zones_restates` also asserts the reply text is
    `TEXTS["ambiguous"]["fr"]` and the choice keys are `["zone:1", "zone:2", "flow:restart"]`;
    `test_published_synonym_of_an_offered_governorate_moves_to_zone` and
    `test_synonym_of_a_governorate_not_offered_restates` use the term `qayrawan` (map key and typed text) instead of
    `el kairouan`/« El Kairouan », which now contains the label « Kairouan » as a word and is matched by tier 1. All
    other tests of the file stay unchanged and green.
  - `test_language.py`: in `test_arabic_text_gets_ar_reply_and_ar_choice_labels`,
    `test_fr_screen_keeps_french_when_arabic_is_typed` and `test_language_none_keeps_detection`, « نحب أرض في
    صفاقس » now fills governorate 20: replace the `question_governorate` asserts with `reply.step == "zone"`,
    `reply.text == TEXTS["question_zone"][<the same language as before>]` and the stored `governorate_id == 20`;
    keep every language and script assert.
  - `test_catalogues.py`: `len(TEXTS)` becomes 10 and the test name says sixteen keys.
- **Tests** (invented world: `monkeypatch.setattr(tools, "governorate_names", lambda: {31: tools.GovernorateName(code=31, name_fr="Kasbaline", name_ar="القصبالين", status="invented"), 32: tools.GovernorateName(code=32, name_fr="Ain Hamra", name_ar="عين الحمراء", status="invented")})`
  with `tools = modules.dalila_tools.contract`; a `FakeReads` from `conversation_helpers` with `Zone` objects built
  directly from `modules.dalila_data.contract.Zone` (in 31: « Zone du Lac » with four lots, « Zone du Lac 2 »
  with one, « Kasbaline » with one, « Medina » and « MÉDINA » with one each; in 32: « Zone Ennour » with three);
  `stub_agent`; `service.learning.published_synonyms` monkeypatched to `{}` and `record_evidence` to a recorder,
  as `test_learning_capture.py` does):
  - `test_free_text.py`: `test_full_sentence_ranks_at_once` (« je cherche 5000 m2 à Kasbaline zone du lac » →
    step `ranked`, `requested_area == 5000`, stored 31 and 301, `candidates == 4`);
    `test_arabizi_sentence_fills_governorate_and_area` (« n7eb 5000 m2 f Kasbaline » → step `zone`, question_zone,
    `requested_area == 5000`, zone buttons of 31); `test_arabic_sentence` (« نحب 5000 م2 في القصبالين », with
    `language="ar"` → same, Arabic text); `test_sentence_without_zone_asks_the_zone`;
    `test_area_first_then_buttons_rank` (« 5000 » at `governorate` → outcome `question`, question_governorate,
    `requested_area == 5000`; `governorate:31` → question_zone with 5000; `zone:301` → `ranked`, no area question);
    `test_governorate_and_zone_then_area_asked` (« Kasbaline zone du lac » → step `area`);
    `test_unclear_area_with_place_asks_area_later` (« 50 000 000 m2 à Kasbaline zone du lac » → step `area`, text
    `restate_area`, outcome `question`, `requested_area is None`);
    `test_ambiguous_governorate_offers_the_candidates` (« Kasbaline ou Ain Hamra 5000 » → step `governorate`, text
    `ambiguous`, keys exactly `["governorate:31", "governorate:32"]`,
    stored `requested_area == 5000`; then `governorate:32` is accepted);
    `test_ambiguous_zone_keeps_governorate_and_area` (state at `zone` of 31: « medina 5000 m2 » → keys `zone:<Medina>`,
    `zone:<MÉDINA>`, `flow:restart`; `requested_area == 5000`; a click on one of them ranks);
    `test_zone_step_free_text` (« zone du lac » → step `area`; « zone du lac 5000 m2 » → `ranked`);
    `test_number_only_at_zone_step_is_pending`; `test_unmatched_text_restates_as_before` (« bonjour » at both steps:
    outcome `restate`, the step's question, the step's buttons, stored state equal to the seeded one except the
    pending term, which is the captured « bonjour »); `test_found_text_clears_pending_term` (a miss, then « 5000 »
    → `pending_term is None`); `test_spoken_sentence_holds_no_term` (`source="speech"`, « 5000 » at
    `governorate` → pending area kept, `pending_term is None`); `test_text_at_ranked_still_restates`;
    `test_no_agent_call_before_ranking`; `test_typed_sentence_not_in_logs` (caplog at DEBUG over
    « SENTINEL-WORD-4417 5000 m2 à Kasbaline »: no record contains `SENTINEL-WORD`);
    `test_restart_after_pending_area_clears_it`.
  - `test_requested_area.py`: `test_arabizi_area_is_shown` (state at `area` of zone 1 in `world()`:
    « n7eb 5000 m2 » → `reply.requested_area == 5000`); `test_reply_area_equals_saved_state_at_every_step` (buttons
    and « 5000 » from governorate to done: at each reply `reply.requested_area == memory.begin(...)[0].requested_area`);
    `test_resume_shows_area` (`resume` at `ranked` → 5000; at `governorate` with a pending 5000 → 5000);
    `test_failure_reset_shows_no_area` (`_turn` monkeypatched to raise → `requested_area is None`);
    `test_spoken_reply_carries_area` (contract `converse_spoken` with `voice.synthesize` stubbed to `None`,
    transcript « 5000 » at `area` → `out.reply.requested_area == 5000`).
- **Done when:** `cd platform && pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`
  and `cd platform && lint-imports` are green; `test_learning_capture.py`, `test_insight_events.py`,
  `test_restate.py`, `test_parse_area.py`, `test_spoken.py`, `test_spoken_languages.py`,
  `test_language_en_de_tr.py` pass without modification.

### W1: Messages for the area line and the free-text field

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/messages/en.json`, `web/messages/de.json`,
  `web/messages/tr.json`.
- **Change:** add the four keys of Shared definitions to `dalila.conversation`, right after `areaValue`
  (`fr.json:91`, `ar.json:91`, `en.json:101`, `de.json:101`, `tr.json:101` in the merged tree), with the exact texts.
- **Tests:** the existing `web/tests/dalila-locales.test.ts` and `web/tests/i18n-messages.test.ts`.
- **Done when:** `cd web && npx vitest run tests/dalila-locales.test.ts tests/i18n-messages.test.ts` is green.

### W2: The screen shows the area and takes free text

- **Module:** `web/`
- **Depends on:** W1 (the tests render the real catalogues)
- **Files:** `web/lib/dalila-conversation.ts`, `web/components/dalila/conversation.tsx`,
  `web/app/[locale]/(dalila)/dalila/actions.ts`, `web/tests/dalila-conversation-free-text.test.tsx` (new),
  `web/tests/dalila-conversation-actions.test.ts` (new).
- **Change:**
  - `dalila-conversation.ts`: add `requested_area?: number | null;` to `Reply`. `isReply` is not changed.
  - `conversation.tsx`: directly before `<RankedLots …/>` (`:163`), render
    `<p className="dalila-requested-area" data-testid="dalila-requested-area">{t("requestedArea", { area: String(reply.requested_area) })}</p>`
    when `Number.isInteger(reply.requested_area) && (reply.requested_area as number) > 0`. After `RankedLots`, when
    `reply.step === "governorate" || reply.step === "zone"`, render the free-text field (Shared definitions markup;
    `freeTextLabel`, `freeTextPlaceholder`, `freeTextNote`, `send`), before `ChoiceButtons`. The area field
    (`:164-173`) is unchanged.
  - `actions.ts` `converse`: when `choice` is a non-empty string, pass `text: null` to `buildRequest` (a pressed
    choice button wins). `buildRequest` is unchanged.
- **Tests:**
  - `dalila-conversation-free-text.test.tsx` (static render with the real catalogues, as
    `tests/dalila-conversation-screen.test.tsx` does; invented replies carrying `language`):
    `test_requested_area_shown_before_ranked_lots` (`step: "ranked"`, three lots, `requested_area: 5000` → contains
    `Surface demandée : 5000`, and the element comes before the `.ranked` section),
    `test_requested_area_shown_while_pending` (`step: "governorate"`, 5000, no lots),
    `test_no_area_line_without_area` (`null`, absent, `0`, `1.5`), `test_arabic_area_line` (`ar` →
    `المساحة المطلوبة: 5000`), `test_free_text_field_at_governorate_and_zone`, `test_area_step_keeps_area_field`,
    `test_no_text_field_at_ranked_and_done`, `test_free_text_field_precedes_choice_buttons` (the first
    `type="submit"` button in the form is the field's send button).
  - `dalila-conversation-actions.test.ts` (mocks as `tests/dalila-map-actions.test.ts`):
    `test_choice_wins_over_typed_text`, `test_text_alone_is_sent`, `test_neither_is_invalid`.
  - Existing `dalila-conversation-screen.test.tsx`, `dalila-conversation-ranked.test.tsx`,
    `dalila-workspace.test.tsx`, `dalila-map-demo.test.tsx` pass unchanged (their text input is used at the area
    step).
- **Done when:** `cd web && npm run typecheck && npx vitest run` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | A1, A2, A3, W1 | No dependency between them; files disjoint (contract and two key-set tests; parse and a new test; flow and a new test; five message files) |
| 2 | A4, W2 | A4 needs A2's `find_area`; W2 needs W1's keys; disjoint files |
| 3 | A5 | Needs A1, A3, A4; it alone edits `service.py`, `texts.py`, `README.md` and the three existing tests |

Gates: after waves 1 and 3, from `platform/`, `lint-imports` and
`pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`; after wave 2, the module suite
is red by design between A4 and A5 (`service.py` still calls the removed `match.typed_choice`), so the wave-2
Python gate is `pytest -rs modules/dalila_conversation/tests/test_match.py modules/dalila_conversation/tests/test_find_area.py modules/dalila_conversation/tests/test_flow_fill.py`
plus `lint-imports`; the full module gate runs after wave 3. Web: `npm run typecheck` and `npx vitest run` after
waves 1 and 2, `npm run build` after wave 2. If the dispatcher prefers every wave green, run A4 and A5 as one unit
in wave 2 (eleven files; same content).

## Files changed (for afi-39, #297)

Modified:
- `platform/modules/dalila_conversation/contract.py` (one field on `ConverseReply`)
- `platform/modules/dalila_conversation/parse.py` (new `find_area`; `read_area` unchanged)
- `platform/modules/dalila_conversation/flow.py` (new `fill`; `next_state` unchanged)
- `platform/modules/dalila_conversation/match.py` (sentence matcher, `read_slots`; `typed_choice`, `Ambiguous`,
  `AMBIGUOUS` removed)
- `platform/modules/dalila_conversation/service.py` (`_turn` text and choice branches at governorate and zone; new
  `_zones_of`, `_ambiguous`, `_with_area`; `converse` and `resume` set the area)
- `platform/modules/dalila_conversation/texts.py` (`TEXTS["ambiguous"]`)
- `platform/modules/dalila_conversation/README.md`
- `platform/modules/dalila_conversation/tests/test_contract.py`, `tests/test_typed_match.py`, `tests/test_language.py`,
  `tests/test_catalogues.py`
- `platform/app/tests/test_api_dalila_conversation.py` (`KEYS`)
- `web/lib/dalila-conversation.ts`, `web/components/dalila/conversation.tsx`,
  `web/app/[locale]/(dalila)/dalila/actions.ts`
- `web/messages/fr.json`, `ar.json`, `en.json`, `de.json`, `tr.json`

New:
- `platform/modules/dalila_conversation/tests/test_find_area.py`, `test_flow_fill.py`, `test_match.py`,
  `test_free_text.py`, `test_requested_area.py`
- `web/tests/dalila-conversation-free-text.test.tsx`, `web/tests/dalila-conversation-actions.test.ts`

Not changed: `spoken.py`, `choices.py`, `render.py`, `gate.py`, `memory.py`, `insight_events.py`, `dalila_learning`,
`ranked-lots.tsx`, `mobile/`.

## Test strategy

- Three points of truth: the rules RA1 to RA10, the matching and precedence rules; tests written from spec examples
  (sentence in, slots out); the code. The matcher is exact, so every boundary is a concrete equal / not-equal pair.
- Boundaries: accents, case, punctuation next to a name, the Arabic article ال and the proclitics (و ب ل ف وال بال
  فال كال لل), « في » as a separate word, Arabizi digits 3, 7, 9 inside a word and not alone, near spellings (misses),
  extra words, partial names, a Latin article that is part of the label, two names, the same name twice,
  containment, label digits, `zone:any` and restart, synonym tier and its failure, number-only text at both steps,
  area first then governorate, area out of range (0, `MAX + 1`, 50 000 000), two cued and two un-cued numbers, signs
  and decimals, empty and punctuation-only text, the learning capture on a miss and its clearing on a find.
- Commands: from `platform/`, `pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`,
  `lint-imports`, then `pytest -rs` once at the end; from `web/`, `npm run typecheck`, `npx vitest run`,
  `npm run build`.
- No test needs AFI's data; all new names are invented (existing tests keep the yaml names they already use). The 2
  pre-existing local-env failures in `test_dalila_widget_wiring.py` are expected locally and outside this work.
- Not covered by unit tests: how real visitors spell real names (they meet either a label, an Arabizi-digit form, a
  published synonym, or a miss that feeds the learning loop) and the browser feel. Browser QA covers the demo.

## Edge cases

- Fresh conversation, number only: pending area, governorate asked, « Surface demandée : 5000 » shown.
- Zone step, number only: pending area, zone asked.
- A sentence naming a governorate whose zone has the same name: the zone is not filled (RA6); the zone is asked.
- A governorate with no lot has no button, so its name is not matched (miss). A governorate whose zones fail to load:
  the governorate is filled, zones unread, `_advance`'s existing `none_found` widen path answers.
- Two governorates named, or one name shared by two zones: ambiguity; the area in the same sentence is kept.
- Ambiguity at the governorate step offers only the candidates (no restart button exists at that step).
- Near spellings (« Kasrine » for « Kasserine »): a miss, captured as a pending term; after the click and the
  learning run, a published synonym resolves it (tier 2), also inside a sentence.
- An un-cued number that is not a digit of the matched run is the area (« zone du lac 3 » → area 3 when no zone
  carries 3); visible on the area line (Q5).
- A sign glued to a number, a decimal, hectares in a sentence: area `unclear` or `None`, places still filled.
- Text at `ranked` or `done`: restate as today. The visitor types after an ambiguity: a fresh reading at that step.
- Screen locale set: the reply language follows the screen as today. `DialogueState` is unchanged, so stored
  conversations stay valid.
- Web: an older API without `requested_area` gives no line; a filled field plus a pressed button: the button wins.

## Project rules

- **Numbers from code.** The area is read by `find_area`/`read_area`, places by `match.py` (exact equality of normal
  forms), ranks by the ranking tool; no model sees or produces a slot (RA1).
- **Humans decide.** A match only fills a search slot; lots are still chosen by a button; nothing is reserved.
- **Data protection.** No model call added; typed text is neither logged nor published (RA9); the only typed text
  kept is the merged pending term, under its existing capture rules, and only on a miss.
- **Inference by task name.** Not touched.
- **Cross-module imports.** `match.py` imports `modules.dalila_learning.contract` (as today); `parse.py` keeps
  `modules.language.contract`; tests import `modules.dalila_tools.contract` and `modules.dalila_data.contract`.
  `lint-imports` gates A4 and A5.
- **Citations.** Not touched.
- **Languages.** `TEXTS["ambiguous"]` in the five reply languages; screen texts in fr, ar, en, de, tr; Arabic right
  to left (the line and the field sit inside the existing RTL layout).
- **No API key.** None needed.

## Interaction surface

- `ConverseReply` consumers: the HTTP adapter (`adapters/http.py`, `response_model`), `spoken.py`
  (`SpokenReply.reply`), `insight_events.publish_turn` (step, outcome, candidates only; `area_band` from the
  state), `web/lib/dalila-conversation.ts`, `actions.ts`, `mobile/lib/dalila.ts` (its `isReply` ignores extra
  fields: mobile works unchanged), `platform/app/tests/test_api_dalila_conversation.py` (A1).
- `match.typed_choice` had one caller, `service.py:283`; afi-39 must use `read_slots`/`match_place` instead.
- Insight events: a turn from `governorate` straight to `ranked` counts as a search (`before.step != "ranked"`),
  with codes and area band from the saved state; an ambiguity stays a `restate` turn.
- The learning module: unchanged; it receives evidence only from a click after a miss, as today.
- Schema, migrations, jobs: none. `DialogueState` unchanged.

## Risks and open questions

- Q1 (non-blocking, default: leave as is). A spoken full sentence naming a governorate is taken as that button by
  `spoken.match_choice`, so its zone and area are asked again. Sending the transcript as text at the governorate
  and zone steps in `converse_spoken` would make voice read whole sentences, but changes `matched_choice` and
  `test_spoken.py`; recommended for #297, which owns voice.
- Q2 (non-blocking, default: no). A zone named without its governorate at the first step is not matched.
- Q3 (non-blocking, default as the user wrote it). The line shows the raw integer, no unit, no grouping
  (« Surface demandée : 5000 »); the alternative is a locale-formatted « 5 000 m² ».
- Q4 (non-blocking). Mobile does not show the area; a mobile issue can add it.
- Q5 (non-blocking, default: rule 4). A leftover un-cued number is the area (« Kasbaline 5000 » is the natural short
  request); the cost is « zone du lac 3 » read as area 3 when no zone carries that number.
- Q6 (non-blocking, default: exact). Near spellings of a name are misses, resolved over time by the learning loop,
  because the merged matcher forbids fuzzy matching. If the decision-maker wants near spellings matched at once, a
  similarity threshold is a separate ruling that also changes `test_learning_capture.py`'s examples.
- Risk: the branch reconciliation (header) may conflict in `texts.py`; it must be done before wave 1, or A5's
  `texts.py` edit and `test_catalogues.py` count will be written against the wrong file.
- Open blocker issues: none.
- No `BLOCKING` question.

## Verification

1. Gates: from `platform/`, `lint-imports`, `pytest -rs modules/dalila_conversation app/tests/test_api_dalila_conversation.py`,
   then `pytest -rs`; from `web/`, `npm run typecheck`, `npx vitest run`, `npm run build`.
2. Real path (demo stack, synthetic data, governorate 11): at the first step type « n7eb 5000 m2 f » followed by the
   governorate name shown on its button: the zone question comes back and the line shows 5000; pick a zone: three
   ranked lots with no area question. Repeat with the Arabic name and with « بال » glued to it; type a nonsense word:
   today's restate with the buttons. Type a number, then press a governorate button without clearing the field:
   the button wins. Check `/ar/dalila` for the Arabic line and field, right to left.

## Out of scope

- Voice sentence reading (Q1), cross-governorate zone lookup (Q2), mobile (Q4), fuzzy matching (Q6).
- Free text at the ranked and done steps; Arabizi or alias forms added to `config/governorates.yaml` or zone data.
- Any change to `read_area`, `next_state`, `spoken.py`, `choices.py`, `dalila_learning`, the ranking, the gate or
  the map.
