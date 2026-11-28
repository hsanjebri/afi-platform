# Rassed: English questions answered in English

- **Issue:** #157
- **Status:** Draft (round 1 and round 2 audit fixes applied; round 2 was the last audit round)
- **Kind / product:** features · rassed
- **Base:** **stacked** on the unmerged branch `issue-155-conversation-memory-assistants` (#155, conversation
  memory), at `da77b92` (rebased on current `main`). The pull request targets that branch until #155 lands, then is
  retargeted to `main`.
- **Branch / worktree:** `issue-157-english-questions-answered-english` in
  `/home/godsliker/AFI-wt/issue-157-english-questions-answered-english`
- **Modules touched:** `platform/modules/agent`, `platform/modules/proc_conversation`, `platform/modules/proc_or`
  (one additive field), `platform/modules/proc_assistant`, `platform/modules/proc_legal_assistant`,
  `platform/modules/language`, `platform/app/evaluation`, `platform/app/tests`, `eval/rassed`
- **Plan item:** none (source: evaluation grid, phase 1, wave 2)
- **Date:** 2026-11-28

## Context

The evaluation grid scores multilingual understanding on French, Arabic, English, Tunisian and arabizi. Today an
English question to the DG briefing gets a French reply: the briefing maps detected languages to `fr`, `ar` or `aeb`
only, so a detected `en` falls to the French default. The legal assistant never detects the language. It replies in
the screen's language (`fr` or `ar`) and parses French and Arabic only.

The decision-maker's scope rulings (issue comment, binding) set the scope:

- `en` becomes a reply language on both assistants.
- Every code-written text gets an English version, with a test per key.
- The legal assistant parses English: procedure, committee, article, tender and lot references, TND and dinar
  amounts.
- The conversation cue lexicon of #155 gets English cue words under the same amount-safety rule.
- The drafting model gets an English system prompt.
- The grounding checks recognise English number and quantity words.
- English items go into the Rassed evaluation sets, and the evaluation command prints an English line.
- A test scans English replies for French fixed strings.

The round 1 rulings (recorded under Design review) add four requirements:

- proc_or recommendations are chosen by key.
- English « a »/« an »/« one » quantities are grounded.
- Currency is never a reference in the legal parser.
- Citation language is the language of the source text.

The intended outcome: "Which tenders are at risk?", "What procedure applies to a 350,000 TND works contract?" and
"What does article 50 say?" are answered in English. Each gets the same route and the same facts as the French
question, the article and version are cited, and no model-written text holds a figure or a quantity.

## Current state

Paths are relative to `platform/` unless they start with `web/` or `eval/`. Evidence was read in the worktree at
`da77b92` plus this plan commit.

**Language detection already knows English.**

- `modules/language/contract.py:21`: `LanguageCode = Literal["fr","ar","en","de","tr","aeb","arq","ayl"]`.
- `Detection` (`contract.py:41-45`) carries `language`, `confidence` and `low_confidence`.
- `modules/language/detection.py`: `CONFIDENT_AT = 0.6` and `low_confidence = confidence < CONFIDENT_AT` (`:185`).
- Probed in this worktree with `use_model=False`:
  - The three Done-when questions all give `en` at confidence 1.0, not low.
  - "No, I meant tender 14" and "Show tender 12 lot 2 in English" give `fr` at confidence 0.0, low.
  - "chnowa y9oul el fasl 50" gives `aeb`/`Latn`. `arabizi_to_arabic(refine=False)` then returns mixed script
    ("شنوا y9oul ال fasl 50").

**Briefing (`modules/proc_assistant`).**

- `languages.py:12`: `_REPLY_LANGUAGE = {"fr":"fr","ar":"ar","aeb":"aeb","arq":"ar","ayl":"ar"}`. `resolve()` (`:25`)
  takes `override or map.get(detection.language, "fr")` and never reads the confidence.
- `_agent_language()` (`:21`) returns `fr` or `ar`. `Resolved.agent_language` is `Literal["fr","ar"]` (`:17`).
- `contract.py:22`: `ReplyLanguage = Literal["fr","ar","aeb"]`, used by `BriefingRequest.language` (the override,
  `:33`) and `BriefingReply.language` (`:63`).
- Routing is done by a model choosing among French route descriptions (`agent/graph.py:151`; `briefing.py`
  `_ROUTE_DESCRIPTIONS`). With a `topic`, no model routes.
- Code-written texts are `{fr, ar}` dicts:
  - `briefing.py:145` `TEXTS`, plus `TOPIC_QUESTIONS`, `_LINE_LABELS`, `REMINDER_HELP`, `DRAFT_FAILED` and
    `OUT_OF_SCOPE`;
  - `code_answer.py:7` `TEXTS`;
  - `memory.py` `NUMBER_UNCLEAR`;
  - `labels.py`: `Lang = Literal["fr","ar"]` (`:10`). `lang_of()` gives `ar` for ar and aeb, `fr` otherwise
    (`:18-20`). Its tables include RULE_KIND, TO_CONFIRM and SIMULATED_WORD. `localise_risk()` rewrites
    `(simulé)`/`(constaté)` for `ar` only.
- `tools.py`: every output function branches `ar` versus French, with about 60 inline strings. Lines `:279-302`:
  `RECOMMENDATION = {"fr": …, "ar": "… (النص بالفرنسية) : "}`, then
  `for text in result.alternatives: lines.append(f"{RECOMMENDATION[lang]}{text} ({lot})")`. The alternatives are
  proc_or's French strings.
- `briefing.py:202` `_system_prompt()`: `fr` gives FR, `ar` gives AR, anything else gives Tunisian.
- `memory.py:40-41`: a second `_agent_language()`. `converse()` passes `Named(language=request.language or
  cues.language)` and saves only the explicit language in the state.
- `service.py:88`: `grounding.grounding_problems(reply.text, reply.facts)`, with no language argument.
- `service.py:40-43`: the reminder reply copies `label=draft.label` into `DraftRef`. That value is
  `proc_drafts.contract.DRAFT_LABEL = "projet à valider"` (`modules/proc_drafts/contract.py:24`), so it is French in
  every reply language. `tests/test_reminder.py:65` and `app/tests/test_briefing_end_to_end.py:426` assert it on
  French (default-language) requests.
- `briefing.py:57-60`: `_LINE_LABELS = {"summary": {fr, ar}, "items.line": {fr, ar}}`, which feeds
  `ToolSpec.labels`. No test checks its completeness.

**proc_or save alternatives.**

- `modules/proc_or/save.py:28-32`: `ALTERNATIVES` is a list of two fixed French sentences: check offer-validity
  extension with the legal adviser (to confirm), and prepare a relaunch.
- `save.py:230` and `:259` set `alternatives=ALTERNATIVES` on `expired` and `cannot_save`.
- `modules/proc_or/contract.py:351`: `SaveResult.alternatives: list[str] = []  # French recommendations …`. There
  is no key.
- `proc_or/tests/test_save.py:111-120` asserts that the alternatives are present.
- `proc_assistant/tests/test_tools.py:367-370`, `:420` and `:618` build `SaveResult` by hand with text
  alternatives only.

**Agent module (`modules/agent`, shared).**

- `agent/contract.py:48`: `LANGUAGE_PATTERN = r"^[a-z]{2}$"`.
- `agent/prompts.py`: DRAFT_RULES, ROUTE_RULES, BIND_RULES and FEEDBACK_* are French. `DEFAULT_TEXTS` is `{fr, ar}`.
  `pick()` and `fixed_text()` fall back to French when a language is missing.
- `agent/graph.py:269`: the draft system message is `f"{spec.system_prompt}\nLangue de la réponse :
  {request.language}.\n{DRAFT_RULES}"`. `:298` sends `feedback(problems)`.
- `agent/tests/test_graph.py:426-452` uses `en` as "an unknown language" in three places: `:430` (it gets the fr
  override), `:440` (an ar-only override gives the fr default) and `:450` (fallback labels, `Valeur`).

**Grounding (`modules/proc_assistant/{grounding,numerals,lexicon}.py`).**

- `numerals.py:335-381` `word_problems()`. The French counting-article rule: an article (`un`, `une`, `one`) counts
  when one of the next two words is a counted noun or a unit, or when the left or right neighbour is a count-adjacent
  word.
- `lexicon.py:67` keeps `a`/`an` out of COUNT_ARTICLES because `a` is the French verb "avoir".
- `tests/test_numerals.py:299-306` `test_a_and_an_are_never_count_articles` pins that. It asserts "il a retard" and
  "le marché a pris du retard" give `[]`, "le lot a un retard" counts, and "a day" and "an hour" do **not** count.
- Probed on a scratch copy:
  - Adding `a an` to COUNT_ARTICLES globally breaks that test and
    `test_service.py::test_real_graph_number_in_the_draft_gives_the_code_answer` ("Il y a plusieurs lots." gains
    `count_article`).
  - Adding `one` to NUMBER_WORDS_EN breaks nothing.
  - "The result is one." passes today.

**Legal assistant (`modules/proc_legal_assistant`).**

- `models.py:185`: `AskRequest.language: Literal["fr","ar"] = "fr"`. The web sends the screen locale
  (`web/app/[locale]/(rassed)/rassed/legal/actions.ts:46`).
- `AssistantAnswer.language` (`models.py:194`) and `Citation.language` (`models.py:44`) are `Literal["fr","ar"]`.
- `service.py:52` sets `lang = request.language`. `_needs()` (`:29-32`) uses `request.language`.
- `service.py:108-113` builds `remarks`: corpus remarks, notes unavailable, nature from the conversation, and
  humans decide.
- `service.py:63`: the amount is asked for only when `required_procedure`. `memory.py:146` sets that flag only from
  a previous procedure turn, so a fresh "procedure for a works contract" with no amount goes to search.
- `texts.py:9` `LANGS = ("fr","ar")`. `TEXTS` has about 100 keys of `{fr, ar}`, and `text()` raises KeyError on a
  missing language. `fmt_amount()` uses a narrow no-break space and a decimal comma for every language.
- `facts.py:128-139` `_excerpt`: `other = "ar" if lang == "fr" else "fr"`. When both texts are missing it returns
  the **reply** language.
- `facts.py:188`: when the lookup fails, `(None, lang, None)` passes the **reply** language into `Citation.language`
  (`:195`). The same holds on the unloaded-corpus path, where `text_id is None` gives lookup None.
- `facts.py:302`: `ports.search(…, language=lang)`. `proc_legal` `Language` is `Literal["fr","ar"]`.
- `parsing.py:109-127` `parse()` strips articles, then tenders (`_TENDER`, `:36-40`), then lots, **before** reading
  amounts. "marché 5000 dinars" therefore becomes tender reference 5000 with no amount.
- `parsing.py:58-78` `_to_decimal`:
  - one separator: a `,` or `.` tail with three digits or fewer is a decimal, except `.` with three digits, which is
    ambiguous;
  - several separators are accepted only when the final separator differs from the grouping one (`:72`), so
    "1,350,000" and "1.234.567" are `amount_ambiguous`. `tests/test_parsing.py:62` pins the second.
- `parsing.py:46-47`: `_MARK_AFTER`/`_MARK_BEFORE` are dt, tnd, dinars, ttc and the Arabic forms.
- `nature.py` `_NATURES`, `_IT` and `_NON_IT` hold French and Arabic words only.
- Tests that pin `fr`/`ar` only: `tests/test_models.py:29-33`, `app/tests/test_api_assistant.py:86`.
- `memory.py:72-78` `_amount_target(question, parsed)` is R11. It loops over `parsed.targets` only and returns True
  when a target's number `conversation.is_amount(question, value)` reports as an amount. `memory.py:117` then
  returns the base turn: stateless, no inheritance, no save. `tests/test_memory.py:137-145`
  (`test_amount_tender_is_answered_statelessly`, over "Non, le marché 5000 DT.", "marché 5000 dinars",
  "الصفقة 5000 دينار" and "el safka 5000 dt") pins this.
- The screen language decides French versus Arabic today: `tests/test_service.py:186-191` asks a French question with
  `language="ar"` and expects Arabic, and `tests/test_memory.py:82` does the same for the `target_missing` prompt.

**Conversation (`modules/proc_conversation`).**

- `contract.py:21`: `LanguageRef = Literal["fr","ar","aeb"]`.
- `Cues` (`contract.py:62-75`) holds `tenders: tuple[int, ...]`, `lot: int | None`, `days: tuple[int, ...]`,
  `articles: tuple[str, ...]`, `has_amount`, `has_bare` and `language`.
- `contract.py:111`: `is_amount(question, value) -> bool`.
- `cues.py` after the rebase:
  - TENDER_ANAPHORA (`:60`), ARTICLE_ANAPHORA (`:66`), `_CORRECTION_START` (`:71`), `_CORRECTION_ANYWHERE`
    (`:74`), `_CONTINUATION_START` (`:78`) and `_LANGUAGES` (`:83`, fr/ar/aeb);
  - `_NUMBER_WORD` (`:90`) and `_TENDER_KEYWORD` (`:95`);
  - `_AMOUNT_WORDS` (`:115-118`), now wider (euros, dollars, hors taxes, `din\w*`, `dn\w*`, and more), with
    `_CURRENCY_SIGN = "[€$£]"` (`:119`);
  - `_DAYS_AFTER` (`:122`).

  There is no `tender`, `thousand`, `days`, English anaphora, English correction or "in English".

**Evaluation.**

- `python -m app.evaluation`. Language rows come from `eval/languages.yaml`, which registers `en`
  (`runner.py:280-411`).
- `eval/rassed/legal_citation/{fr,ar}.yaml` hold 12 items each. `LegalItem.language: Literal["fr","ar"]`
  (`app/evaluation/models.py:197`).
- `test_eval_models.py:347` asserts that `en` is refused. `test_eval_committed_sets.py` pins 22 sets, 186 items, the
  legal sets fr/ar, and `checked == 20`.
- `legal_citation` is scored by `SelfTestAdapter` only.

**Tests that pin today's language set or French default, each now assigned to a unit:**

| Test | Assigned to |
| --- | --- |
| `proc_assistant/tests/test_contract.py:58` (en refused) | U7b |
| `app/tests/test_api_briefing.py:90` (en is 422) | U7a |
| `proc_assistant/tests/test_spec.py:116` (`build_spec("en")` raises) | U7b |
| `proc_assistant/tests/test_spec.py:96-112` (completeness `{"fr","ar"}`, three-language prompt test) | U7b |
| `proc_assistant/tests/test_code_answer.py:20-26` | U7b |
| `proc_assistant/tests/test_languages.py:46` (English falls back to French) | U7a |
| `proc_assistant/tests/test_numerals.py:299-306` | U3 |
| `agent/tests/test_graph.py:430, :440, :450` | U1 |
| `proc_legal_assistant/tests/test_models.py:29-33` and `test_texts_complete` (`:84-92`) | U8 |
| `app/tests/test_api_assistant.py:86` (en is 422) | U8 |
| `proc_legal_assistant/tests/test_parsing.py:62` ("1.234.567 DT" ambiguous) | U9, per ruling 5 |
| `app/evaluation/tests/test_eval_models.py:347` | U5 |
| `app/evaluation/tests/test_eval_committed_sets.py` (counts) | U5 |
| `proc_legal_assistant/tests/test_memory.py` (new currency-filtered cases; `:82` and `:137-145` unchanged) | U10a |
| `proc_legal_assistant/tests/test_service.py:186-191` | must pass unchanged (round 2 ruling 3) |
| `proc_assistant/tests/test_reminder.py:65`, `app/tests/test_briefing_end_to_end.py:426` | must pass unchanged (French default label) |

`proc_conversation/tests/test_contract.py:110` only uses `language="aeb"` and needs no change.
`app/tests/test_api_audit.py:65` is the audit module's own `lang` parameter and is out of scope.

**What does not exist** (the plan is built on these absences):

- No `en` in ReplyLanguage, LanguageRef, `Resolved.agent_language`, `labels.Lang`, `AskRequest.language`,
  `AssistantAnswer.language` or `LegalItem.language`.
- No English value in any catalogue, and no English branch in `tools.py`.
- No key on proc_or save alternatives.
- No English draft prompt or draft rules.
- No English article rule in grounding.
- No language detection in the legal assistant.
- No English parsing words.
- No currency guard on parser references.
- No thousands reading for repeated same-character groups.
- No English cue words.
- No English evaluation items.
- No five-language "same route, same facts" test.
- No French-leak scan.
- No English legal corpus, so an English answer quotes the French or Arabic excerpt.

## Approach

**One language rule per assistant, decided by code.**

- **Briefing.** The reply language is, in order:
  1. the explicit choice: `BriefingRequest.language`, an "in English" style cue, or a remembered explicit choice, as
     today;
  2. otherwise the detected language, mapped `{fr→fr, ar/arq/ayl→ar, aeb→aeb, en→en}`. **`en` is accepted only when
     `low_confidence` is false**;
  3. otherwise French.

  fr, ar and aeb keep today's behaviour exactly. Agent and tool language: `fr→fr`, `en→en`, `ar/aeb→ar`.
- **Legal assistant** (round 2 ruling 3). A new `languages.py` answers one question: is the question confidently
  English? The reply language is the first of:
  1. the explicit or remembered choice (`turn.language`, with `aeb` mapped to `ar`);
  2. `en`, when the question is confidently English;
  3. `AskRequest.language`, the screen's language, default `fr`.

  **French and Arabic keep today's rule:** a confidently French or Arabic question does not override the screen
  language. `tests/test_service.py:186-191` and `tests/test_memory.py:82` stay unchanged.

**Legal memory guard (round 2 ruling 1).** R11 must not depend on parsed targets alone, because the parser's currency
guard removes those targets. The cue lexicon gains `Cues.reference_amount`: true when a run classified as an amount
directly follows a tender or lot keyword (the `_TENDER_BEFORE`/`_LOT_BEFORE` patterns). `_amount_target(question,
parsed, cues)` is true when the old target loop is true **or** `cues.reference_amount` is true. Such a turn is
stateless exactly as today: no inheritance, no save, sections unchanged. `open_turn` reads the cues before the R11
check; reading cues is pure, so nothing else changes.

**Amounts in the legal parser, every language.**

- **Currency is never a reference.** A tender or lot match whose number `proc_conversation.contract.is_amount(question,
  value)` reports as an amount is not a target. Its text stays in place, so the amount reader sees it. This reuses the
  cue lexicon's word set, which is the single source, instead of mirroring it.
- **Repeated same-character groups of exactly three digits are thousands.** This covers "1,350,000", "1.350.000",
  "12,350,000" and "1.234.567", whenever the integer part has at most three digits and holds no space.
- **A single `,` followed by exactly three digits is a thousands separator only for a confidently English question**
  (`english_amounts=True`). Otherwise it keeps today's millimes reading.
- Every other case is unchanged: "350.000" stays ambiguous, two amounts stay ambiguous, and more than three decimals
  is still "too precise".

**English text everywhere code writes text.**

- Every catalogue gets `en`. `tools.py` and `labels.py` get a third branch, with `lang_of("en") == "en"`.
- proc_or save alternatives get a stable key: `SaveResult.alternative_keys`, one additive field aligned with
  `alternatives`. The assistant renders each alternative from its own catalogue `labels.ALTERNATIVE[key][lang]` in fr,
  ar and en. The French catalogue strings equal proc_or's sentences, so French output is unchanged. Arabic now gets an
  Arabic sentence, and the old "text in French" marker remains only for a keyless alternative.
- A keyless alternative appears only in hand-built test results. It keeps today's rendering in fr and ar. In en it is
  replaced by a fixed English sentence saying a further option exists and is to be confirmed, so French never leaks.
- The legal excerpt is quoted in its source language, French then Arabic, with the existing "excerpt in another
  language" remark. `Citation.language` is always the source text's language.

**Drafting in English.**

- `_PROMPT_EN` mirrors `_PROMPT_FR`.
- The agent gets English draft rules and English redraft feedback, used **only** when `request.language == "en"`. For
  every other language `draft_system()` returns byte-for-byte today's string.
- ROUTE_RULES, BIND_RULES, route descriptions, tool descriptions and the notes selection prompt stay French. They are
  model-facing choices, never shown to a person.

**Grounding in English.**

- English number and quantity words are added to the lists.
- `one` becomes a number word, so it is always a quantity.
- **English count words are derived, never kept as a separate list** (round 2 ruling 2). In `lexicon.py`, the
  English entries of `COUNTED_NOUNS` and `UNIT_WORDS` move into two named sets, `COUNTED_NOUNS_EN` and
  `UNIT_WORDS_EN`. A word that is also French, such as minute, lot, point, session or dinar, is kept in the French
  part too. The combined sets are the unions, so their contents do not change. Then
  `EN_COUNT_WORDS = COUNTED_NOUNS_EN | UNIT_WORDS_EN`.
- **The English article rule.** It has the French `un` rule's structure, an article next to a count word or a
  count-adjacent word, with an English window. `a`, `an` and `another` count when:
  - the next word is in `EN_COUNT_WORDS` ("a minute away", "a semester", "an hour", "a tender", "another week");
  - or the next word is in `EN_MODIFIERS` (whole, full, entire, further, working, business, calendar) and the word
    after it is in `EN_COUNT_WORDS` ("a whole week", "a working day");
  - or the left or right neighbour is in `EN_COUNT_ADJACENT` ("a single tender", "an extra day").

  "a couple of", "a few", "several" and "a dozen" before a unit are already quantities through VAGUE_BIGRAMS and
  VAGUE_QUANTIFIERS, and the tests assert it.
- **Why the window differs from the French one.** French puts a determiner after the verb "a" ("il a du retard", "Il
  y a plusieurs lots"). A two-word window over the English set, which contains `lots`, would therefore flag correct
  French: probed, `test_service.py::test_real_graph_number_in_the_draft_gives_the_code_answer` breaks. With the
  next-word window, plus the modifier step, French replies are judged exactly as today.
- Grounding stays language-agnostic, so `service.py:88` is untouched. A quantity a tool returned is a token, not a
  word, so this rule never rejects it.

**The reply's draft label** (round 2 ruling 5). `BriefingReply.draft.label` is taken from `labels.DRAFT_LABEL` in the
reply language: fr "projet à valider", which equals `proc_drafts.DRAFT_LABEL`; ar an Arabic label; en "draft to
validate". The stored draft keeps its French label. The edit is at `service.py:43`, away from line 11.

**Glossary** (every English text uses it):

| French | English |
| --- | --- |
| marché, AO | tender (AO n is "tender n") |
| appel d'offres | call for tenders |
| lot | lot |
| commission | committee |
| procédure simplifiée | simplified procedure |
| seuil | threshold |
| montant estimé | estimated amount |
| toutes taxes comprises | all taxes included |
| DT | TND |
| jours ouvrables | working days |
| décret | decree |
| article, version | article, version |
| à confirmer | to be confirmed |
| simulé, constaté | simulated, observed |
| projet à valider | draft to be validated |
| légal, contractuel, interne, recommandation | legal, contractual, internal, recommendation |
| Directeur Général | Director General |
| offre | offer |
| J120 | J120 |

Dates keep `dd/mm/yyyy`. English legal amounts are written like `350,000.500`: a comma for thousands, a point for
decimals, millimes only when not zero.

### Guarantees, each with the test that fails if it is broken

1. **French stays the default when detection is uncertain.** A low-confidence English question gets `fr` on the
   briefing and the screen language on the legal assistant. On the legal assistant, only a confident `en` overrides
   the screen language; a French or Arabic question keeps today's rule. Tests:
   `test_languages.py::test_low_confidence_english_falls_back_to_french`,
   `test_service_english.py::test_uncertain_question_uses_screen_language`, and
   `test_service.py:186-191` and `test_memory.py:82`, both unchanged.
2. **An explicit choice beats detection.** Tests: `test_languages.py::test_override_en_wins` and
   `test_service_english.py::test_in_english_cue_wins`.
3. **Currency is never a reference.** In cues and in the legal parser, in every language, a number next to an amount
   word is an amount and never a tender or lot target, and never stored. Tests:
   `test_cues_english.py::test_currency_number_is_amount_never_reference`,
   `test_parsing_english.py::test_currency_number_is_never_a_target` (en, fr, ar), and end to end in
   `test_service_english.py::test_currency_number_never_answers_about_a_tender`.
3b. **A currency-filtered reference still makes the conversation turn stateless** (R11). There is no inheritance, no
   save, and the sections are unchanged, even though the parser no longer returns the target. Tests:
   `test_memory.py::test_amount_tender_is_answered_statelessly` (`:137-145`, unchanged) plus the new
   `test_memory.py::test_currency_filtered_reference_is_stateless_en_fr`, and
   `test_cues_english.py::test_reference_amount_cue`.
4. **No model-written figure or quantity in any language.** These are rejected: English number words; `one`; and
   `a`, `an` or `another` before an English count word, directly or through a modifier. These are quantities too:
   "a couple of", "a few", "several" or "a dozen" before a unit. Ordinary English sentences pass, and every English
   unit word is covered. Tests in `test_grounding_english.py`: `test_generated_quantity_phrases_are_rejected`,
   `test_ordinary_sentences_pass`, `test_english_and_french_article_verdicts_match` and
   `test_every_english_unit_word_is_covered`.
5. **Every code-written text key has fr, ar and en.** One completeness test per catalogue: briefing, `_LINE_LABELS`
   included (`test_spec.py`),
   `code_answer` (`test_code_answer.py`), NUMBER_UNCLEAR (`test_languages.py`), labels including ALTERNATIVE
   (`test_labels_english.py`), legal TEXTS (`test_models.py::test_texts_complete`), NOTES
   (`test_legal_texts_english.py`) and agent (`test_prompts_english.py`).
6. **No French fixed string in an English reply, in any user-facing field.**
   - Briefing: `text` and `draft.label`.
   - Legal: sentences, notes, remarks, prompt and captions.

   The only exception is the quoted excerpt and title of an article (source text). Tests:
   `app/tests/test_english_end_to_end.py::test_no_french_fixed_string_in_english_replies` and
   `test_reminder_english.py::test_english_reply_draft_label`.
7. **fr/ar behaviour is unchanged** apart from what the rulings change. Those changes are: Arabic recommendations
   become Arabic, repeated same-character groups are thousands, and currency numbers are no longer targets. Tests:
   `test_prompts_english.py::test_french_and_arabic_draft_message_unchanged`, plus the full suite.
8. **`Citation.language` is the source text's language.** It holds even when the article is missing or the corpus is
   not loaded. Tests: `test_facts_english.py::test_missing_article_citation_in_english` and
   `::test_unloaded_corpus_citation_in_english`.
9. **The English single-comma reading applies only to confident English questions.** Tests:
   `test_parsing_english.py::test_single_comma_group_french_unchanged` and
   `test_service_english.py::test_french_question_keeps_decimal_comma`.
10. **Same route, same facts across languages.** See U11.

### Rejected alternatives

- **Rewriting English questions to French before routing.** It adds a model call and a failure path.
- **Passing the screen language as an override on the legal assistant.** English would never be detected.
- **Saving the detected reply language as the state fallback.** It changes #155's state semantics; it is listed as a
  non-blocking question.
- **Converting arabizi before legal parsing.** The converter without refinement leaves mixed script.
- **A global `a`/`an` counting article.** It breaks French "il a retard" (probed); hence the English-only word sets.
- **Mirroring the currency regex in the parser.** It would drift from the cue lexicon; `is_amount` is reused instead.

## Work units

All paths are under `platform/` unless they start with `eval/`. No unit installs anything or starts a service.
Python text must pass `agent.contract.alphabet_problems` wherever the existing fr/ar entries of the same table are
checked: no digit, no symbol, no dash outside a word. Every edited existing test keeps all of its other assertions:
only the language set or the French-default expectation changes, as each unit says.

### U0: proc_or, a stable key for save alternatives

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `modules/proc_or/save.py`, `modules/proc_or/contract.py`, `modules/proc_or/tests/test_save_keys.py`
  (new).
- **Change:** additive only, kept minimal because #146 edits proc_or in another session.
  - `contract.py`: `AlternativeKey = Literal["extend_offer_validity", "relaunch_consultation"]`, and on
    `SaveResult`, next to `alternatives`, `alternative_keys: list[AlternativeKey] = []`.
  - `save.py`: `ALTERNATIVE_KEYS = ["extend_offer_validity", "relaunch_consultation"]`, aligned with `ALTERNATIVES`.
    At `:230` and `:259`, also pass `alternative_keys=ALTERNATIVE_KEYS`. Nothing else changes.
- **Tests (`test_save_keys.py`):** for an `expired` and a `cannot_save` result (built the way `test_save.py:111-120`
  builds them), `len(alternative_keys) == len(alternatives)` and the keys are in that order. A `saved` result has
  neither.
- **Done when:** `cd platform && pytest modules/proc_or -q` is green.

### U1: agent, English texts and English draft rules

- **Module:** `platform/modules/agent`
- **Depends on:** none
- **Files:** `modules/agent/prompts.py`, `modules/agent/graph.py`, `modules/agent/tests/test_prompts_english.py`
  (new), `modules/agent/tests/test_graph.py`.
- **Change:**
  - `DEFAULT_TEXTS`: an `en` value for each of the six keys.
  - `DRAFT_RULES_EN`: a sentence-by-sentence mirror of DRAFT_RULES, with no digit. Also `FEEDBACK_HEAD_EN` and
    `FEEDBACK_TAIL_EN`.
  - `draft_system(system_prompt, language)`:
    - for any language other than `"en"`, exactly `f"{system_prompt}\nLangue de la réponse : {language}.\n{DRAFT_RULES}"`;
    - for `"en"`, `f"{system_prompt}\nReply language: English.\n{DRAFT_RULES_EN}"`.
  - `feedback(problems, language="fr")`: English head and tail for `"en"`.
  - `graph.py:269` uses `draft_system(...)`. `graph.py:298` uses `feedback(problems, request.language)`. Nothing else
    changes.
  - `test_graph.py`:
    - `:430`: the "unknown language gets the fr override" case uses `de`. Add `("en", DEFAULT_TEXTS["unavailable"]["en"])`.
    - `:440`: the ar-only-override case uses `de` and still expects the fr default. Add the same call with `en`,
      expecting the en default.
    - `:450`: add `("de", "Jours restants", "Valeur")` and change the `en` row to `("en", "Jours restants", "Value")`,
      or whatever `DEFAULT_TEXTS["fact_label"]["en"]` is.
    - `:137` is unchanged: a route reply with no `en` still falls back to `fr`.
- **Tests (`test_prompts_english.py`):** `test_french_and_arabic_draft_message_unchanged`,
  `test_english_draft_message_has_no_french_rule`, `test_default_texts_have_english` (no digit, no alphabet problem,
  and `fixed_text({}, key, "en")` returns it) and `test_feedback_english`.
- **Done when:** `cd platform && pytest modules/agent -q` is green.

### U2: proc_conversation, `en` and English cue words

- **Module:** `platform/modules/proc_conversation`
- **Depends on:** none
- **Files:** `modules/proc_conversation/contract.py`, `modules/proc_conversation/cues.py`,
  `modules/proc_conversation/tests/test_cues_english.py` (new).
- **Change:**
  - `contract.py:21`: `LanguageRef = Literal["fr","ar","aeb","en"]`.
  - `contract.py` `Cues`: add `reference_amount: bool = False`. It carries no value, only the fact that an amount run
    sits where a reference would be. The docstring rule "no amount value leaves `read_cues`" still holds.
  - `cues.py` `_runs`/`_classify`: a run classified as `amount` whose preceding text matches `_TENDER_BEFORE` or
    `_LOT_BEFORE` sets `reference_amount`. `read_cues` returns it.
  - `cues.py`, additions only:
    - TENDER_ANAPHORA: "the same tender", "same tender", "this tender", "that tender", "this call for tenders",
      "this lot", "that lot".
    - ARTICLE_ANAPHORA: "this article", "that article", "the same article".
    - `_CORRECTION_START`: `(?:no|sorry){_NOT_ALNUM_AFTER}`. `no` does not count when followed by an optional `.`
      and a digit.
    - `_CORRECTION_ANYWHERE`: "i meant", "i mean", "i was talking about", "not that one", "rather".
    - `_CONTINUATION_START`: `and`, `also`, `then`, `what\s+about`, `how\s+about`.
    - `_LANGUAGES`: append `("en", ("in english", "en anglais", "بالإنجليزية", "بالانجليزية", "bel anglais",
      "bel ingliz"))`.
    - `_NUMBER_WORD`: add `number`.
    - `_TENDER_KEYWORD` (Latin branch): add `tenders?` and `calls?\s+for\s+tenders?`.
    - `_AMOUNT_WORDS`: add `thousands?`.
    - `_DAYS_AFTER`: add `(?:calendar\s+|working\s+|business\s+)?days?`.
- **Tests (`test_cues_english.py`)**, against the real `Cues` shapes (tuples):
  - `test_currency_number_is_amount_never_reference`, parametrized over "tender 5000 dinars",
    "the tender 5,000 TND", "TND 12", "350 thousand dinars" and "tender 5000 €":
    - `has_amount is True`, `tenders == ()`, `lot is None`, `days == ()`.
    - "tender 12 for 5000 TND" gives `tenders == (12,)` and `has_amount is True`.
  - References:
    - "tender 12" gives `tenders == (12,)`;
    - "tender 12/2" gives `tenders == (12,)` and `lot == 2`;
    - "article 50" gives `articles == (<normalize_article_key("article 50")>,)`;
    - "15 days" and "15 working days" give `days == (15,)`.
  - Cues:
    - "No, I meant tender 14" gives `correction is True` and `tenders == (14,)`;
    - "No. 12 is late" gives `correction is False`;
    - "the same tender" gives `tender_anaphora is True`; "this article" gives `article_anaphora is True`;
    - "and tender 14?" and "what about lot 3" give `continuation is True` (the second with `lot == 3`);
    - "answer in English" gives `language == "en"`;
    - "in English … en français" gives `language == "fr"`.
  - `test_reference_amount_cue`:
    - "tender 5000 dinars", "Non, le marché 5000 DT.", "marché 5000 dinars", "الصفقة 5000 دينار", "el safka 5000 dt"
      and "lot 300 TND" give `reference_amount is True`;
    - "Non, 5000 DT.", "tender 12 for 5000 TND" and "tender 12" give `reference_amount is False`.
  - The existing `test_cues.py` and `test_resolution.py` stay green.
- **Done when:** `cd platform && pytest modules/proc_conversation -q -m "not redis"` is green.

### U3: grounding, English words and the English article rule

- **Module:** `platform/modules/proc_assistant` (grounding files only)
- **Depends on:** none
- **Files:** `modules/proc_assistant/lexicon.py`, `modules/proc_assistant/numerals.py`,
  `modules/proc_assistant/tests/test_grounding_english.py` (new), `modules/proc_assistant/tests/test_numerals.py`.
- **Change:**
  - `lexicon.py`, word additions:
    - `NUMBER_WORDS_EN`: one zero fourth fifth sixth seventh eighth ninth tenth fourths fifths quarter quarters
      thrice.
    - `VAGUE_QUANTIFIERS`: some both numerous multiple various.
    - `VAGUE_BIGRAMS`: "a few", "a lot", "a number", "a couple", "the majority", "the bulk".
    - `COUNTED_NOUNS`: contract contracts committee committees deadline deadlines reminder reminders offer offers
      item items procedure procedures bid bids.
    - `COUNT_ADJACENT`: another additional remaining sole couple pair.
    - `UNIT_WORDS`: working business calendar fortnight fortnights semester semesters.
    - `MEASURED_WORDS`: observed actual actually real verified proven simulated.
    - `CONFIRMED_WORDS`: confirmed.
  - `lexicon.py`, derived English sets (round 2 ruling 2):
    - Split the English entries of `COUNTED_NOUNS` out into `COUNTED_NOUNS_EN`, which includes the round 1 additions
      and the words that are also French: lot lots point points session sessions dinar dinars minute minutes.
    - Split the English entries of `UNIT_WORDS` out into `UNIT_WORDS_EN`: day days week weeks month months year years
      percent times, minute minutes hour hours, semester semesters fortnight fortnights quarter quarters, working
      business calendar, dinar dinars tnd dt.
    - Rebuild `COUNTED_NOUNS` and `UNIT_WORDS` as unions that include those sets, so their contents are unchanged
      except for the additions above.
    - `EN_COUNT_WORDS = COUNTED_NOUNS_EN | UNIT_WORDS_EN`, derived and never edited by hand.
    - `COUNT_ARTICLES_EN = _words("a an another")`.
    - `EN_MODIFIERS = _words("whole full entire further working business calendar")`.
    - `EN_COUNT_ADJACENT = _words("single only extra additional couple pair dozen handful")`.

    A comment states why the English article sets exist: `a` is also the French verb "avoir".
  - `numerals.py`: `_info` gets `article_en`, `en_count`, `en_modifier` and `en_adjacent` flags. In `word_problems`,
    next to the French article block, add one block. An `article_en` word counts (`count_article`) when:
    - the next word has `en_count`;
    - or the next word has `en_modifier` and the word after has `en_count`;
    - or the left or right neighbour has `en_adjacent`.

    Nothing else changes.
  - `test_numerals.py:299-306`: rename to `test_a_and_an_count_only_before_english_count_words`.
    - Keep the French assertions verbatim: "il a retard", "le marché a pris du retard" and "a seule" give no
      `count_article`; "le lot a un retard" counts.
    - Move "a day", "an hour", "a single file" and "an extra step" to the must-count side.
- **Tests (`test_grounding_english.py`)**, through `word_problems` and `grounding.grounding_problems`:
  - `english_quantity_phrases()` generates phrases from templates:
    - `{a|an} <w>`, `another <w>`, `a whole <w>`, `a single <w>`, `a couple of <w>`, `a few <w>`, `several <w>`,
      `a dozen <w>` and `one <w>`, for every `w` in `EN_COUNT_WORDS`;
    - the fixed phrases "Expiry is a day away.", "It expires in an hour.", "The deadline is a minute away.", "The
      extension lasts a semester.", "another week", "half a day" and "The result is one.".

    `test_generated_quantity_phrases_are_rejected`: each gives at least one problem.
  - `test_every_english_unit_word_is_covered`: the words minute, minutes, hour, hours, day, days, week, weeks, month,
    months, semester, semesters, quarter, year, years, fortnight, tender, tenders, lot, lots, session, alert, step,
    delay, contract, committee, deadline, reminder, offer, bid, dinar and dinars are all in `EN_COUNT_WORDS`.
    `EN_COUNT_WORDS` is a subset of `COUNTED_NOUNS | UNIT_WORDS`, which proves it is derived.
  - `test_ordinary_sentences_pass`: each of these gives `[]`:
    - "The tenders below need attention."
    - "This is a summary of the list."
    - "Please check the offer validity with the legal adviser."
    - "A decision belongs to the Director General."
    - "The committee meets as planned."
    - "Here is the situation of the tenders."
  - `test_english_and_french_article_verdicts_match`: "a tender is at risk" and "un marché est à risque" both
    contain `count_article`; "The tenders below need attention." and "Les marchés ci-dessous demandent attention."
    both give `[]`.
  - `test_each_new_word_is_rejected`: each word added to the lists gives its problem kind in a model-written segment.
    "confirmed" counts only within six words of "risk".
- **Done when:** `cd platform && pytest modules/proc_assistant -q` is green, including
  `test_service.py::test_real_graph_number_in_the_draft_gives_the_code_answer`, unchanged.

### U4: language detection, English domain cue words

- **Module:** `platform/modules/language`
- **Depends on:** none
- **Files:** `modules/language/lexicon.py`, `modules/language/tests/test_english_domain_cues.py` (new).
- **Change:** add procurement words that are English and not French to the English cue list (`lexicon.py:~97`):
  tender tenders meant deadline deadlines expire expires expiry status risk show. Use weight 2 for `meant` and
  `tender` only if the sentences below need it. No other language's list changes.
- **Tests:** "No, I meant tender 14", "Show the status of tender 12" and "Which tenders expire this month?" detect
  `en` with `low_confidence` false. "Quels marchés sont à risque ?" still detects `fr`. `test_accuracy.py` and
  `test_labelled_sentences.py` stay green.
- **Done when:** `cd platform && pytest modules/language -q` is green.

### U5: evaluation, English Rassed items and the English line

- **Module:** `platform/app/evaluation`, `eval/`
- **Depends on:** none
- **Files:** `eval/rassed/legal_citation/en.yaml` (new), `platform/app/evaluation/models.py`,
  `platform/app/evaluation/tests/test_eval_committed_sets.py`, `platform/app/evaluation/tests/test_eval_models.py`,
  `eval/README.md`.
- **Change:**
  - `models.py:197`: `LegalItem.language: Literal["fr","ar","en"]`.
  - `en.yaml`: `set_id: rassed.legal_citation.en`, the same target block as `fr.yaml`, and 12 items mirroring the
    French ones one for one. Each item has an English question, `language: en` and id `en.legal.<same suffix>`, with
    the same expectations and sources (`expected_version: null`, `expectation_status: to_confirm`). No AFI data, no
    8-digit run, no email or phone.
  - `test_eval_committed_sets.py`:
    - 23 sets, 198 items, 23 files;
    - legal sets `[("ar",12),("en",12),("fr",12)]`;
    - `checked == 30`;
    - new `test_rassed_english_line_printed`: `main([])` prints a `rassed | legal_citation | en` row and an `en` row
      in the per-language table.
  - `test_eval_models.py:347`: the refused-language case becomes `de`. Add a case where `en` is accepted.
  - `eval/README.md` (French): update the counts and `legal_citation/{fr,ar,en}.yaml`. Add one sentence saying the
    legal_citation lines, English included, come from the self-test scorer.
- **Done when:** `cd platform && pytest app/evaluation -q` is green and `python -m app.evaluation` prints the
  English line.

### U6: briefing labels, tool lines and recommendations in English

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U0 (`SaveResult.alternative_keys`)
- **Files:** `modules/proc_assistant/labels.py`, `modules/proc_assistant/tools.py`,
  `modules/proc_assistant/tests/test_labels_english.py` (new), `modules/proc_assistant/tests/test_tools_english.py`
  (new). Do **not** edit `tests/test_tools.py`, which #146 rewrites. Its hand-built keyless results keep today's
  fr/ar rendering.
- **Change:**
  - `labels.py`:
    - `Lang = Literal["fr","ar","en"]` and `LANGUAGES = ("fr","ar","en")`.
    - `lang_of()`: `ar` for ar and aeb, `en` for en, `fr` otherwise.
    - Add `en` to every table, using the glossary.
    - `localise_risk()` for `en` gives `(simulated)` and `(observed)`. `lot_label()` for `en` gives "tender n, lot k".
    - New `ALTERNATIVE: dict[AlternativeKey-string, dict[lang, str]]` for `extend_offer_validity` and
      `relaunch_consultation`. The `fr` values are copied verbatim from `proc_or/save.py:28-32`. Add the ar and en
      values.
    - New `ALTERNATIVE_UNKEYED = {"en": "<a further option outside the model exists, to be confirmed>"}`.
    - New `DRAFT_LABEL = {"fr": "projet à valider", "ar": "<Arabic label>", "en": "draft to validate"}`. The `fr`
      value equals `proc_drafts.contract.DRAFT_LABEL`; U7a uses this table.
    - `covered_literals()` keeps passing.
  - `tools.py`:
    - Add an `en` branch beside each `ar` branch, with the English twin of the French string, and `_plural_en`
      (singular only for 1). French and Arabic strings and the logic are unchanged.
    - At `:279-302`: `RECOMMENDATION["en"] = "Recommendation (to be confirmed): "` and `RECOMMENDATION["ar"] =
      "توصية للتأكيد : "`. Keep the old Arabic marker as `RECOMMENDATION_UNKEYED_AR` for keyless alternatives.
    - When `result.alternative_keys` has the same length as `result.alternatives`, each line is
      `RECOMMENDATION[lang] + labels.ALTERNATIVE[key][lang]`. Otherwise:
      - `fr` renders the raw text, as today;
      - `ar` renders the old marker and the raw text, as today;
      - `en` renders `ALTERNATIVE_UNKEYED["en"]`.
- **Tests:**
  - `test_labels_english.py`:
    - every table, ALTERNATIVE and DRAFT_LABEL included, has a non-empty `en` for every key;
    - `lang_of` for en and aeb;
    - `localise_risk` for `en` with both suffixes.
  - `test_tools_english.py`:
    - Every output function (lots_at_risk, tender_status, the save outputs, commission_schedule,
      what_if_evaluation, current_alerts, open_portfolio) is called with `language="en"` on the conftest synthetic
      dataset.
    - Its lines hold no fragment of a `FRENCH_TOOL_FRAGMENTS` tuple, which lists every French inline fragment of
      `tools.py`.
    - Its multiset of digit runs equals that of the French output.
    - A keyed `cannot_save` result renders the English alternatives in `en`, Arabic sentences in `ar`, and the
      proc_or French sentences in `fr`.
    - A keyless one keeps today's fr/ar text and gives `ALTERNATIVE_UNKEYED` in `en`.
    - `_plural_en` boundaries: 0, 1, 2.
- **Done when:** `cd platform && pytest modules/proc_assistant -q` is green.

### U7b: briefing contract, English texts and the English prompt

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1 (agent `en`), U3 (the English texts must pass the new grounding words), U6 (`lang_of("en")`)
- **Files:** `modules/proc_assistant/contract.py`, `modules/proc_assistant/briefing.py`,
  `modules/proc_assistant/code_answer.py`, `modules/proc_assistant/tests/test_spec.py`,
  `modules/proc_assistant/tests/test_code_answer.py`, `modules/proc_assistant/tests/test_contract.py`.
- **Change:**
  - `contract.py:22`: `ReplyLanguage = Literal["fr","ar","aeb","en"]`.
  - `briefing.py`:
    - Add `en` to TEXTS, TOPIC_QUESTIONS, `_LINE_LABELS`, REMINDER_HELP, DRAFT_FAILED and OUT_OF_SCOPE.
    - Add `_PROMPT_EN`, a sentence-by-sentence mirror of `_PROMPT_FR`. It includes: never write "a", "an" or "one"
      before a counted thing, and never words like several, all, none, each, some or many.
    - `_system_prompt` branches fr, ar, en, then aeb, and raises `ValueError` on anything else.
    - Route and tool descriptions stay French.
  - `code_answer.py`: `en` for all five keys. `draft_prepared` says "draft to be validated".
  - `test_contract.py:58`: `test_unknown_language_is_refused` uses `de`. Assert that `en` is accepted, and keep the
    `aeb` assertion.
  - `test_spec.py`:
    - `LANGUAGES` includes `en`.
    - The completeness tests (`:96-106`) require `{"fr","ar","en"}`.
    - The prompt test (`:108-112`) asserts `en` gets `_PROMPT_EN` and `aeb` the Tunisian prompt.
    - `:116`: `build_spec("de")` raises, `build_spec("en")` succeeds.
    - Add `test_english_texts_are_grounded`: every `en` text of TEXTS, OUT_OF_SCOPE, REMINDER_HELP and DRAFT_FAILED
      gives no `grounding_problems(text, [])` and no `alphabet_problems`.
    - Add `test_line_labels_cover_every_key_in_three_languages` (round 2 ruling 6): every `_LINE_LABELS` key has
      non-empty `fr`, `ar` and `en`, and the English values pass `alphabet_problems`.
  - `test_code_answer.py`:
    - the key/language set includes `en`;
    - an English "draft to be validated" assertion sits next to `:25`;
    - every `en` text is grounded.
- **Done when:** `cd platform && pytest modules/proc_assistant -q` is green.

### U7a: briefing language resolution

- **Module:** `platform/modules/proc_assistant`, `platform/app/tests`
- **Depends on:** U2 (LanguageRef `en`), U6 (`labels.DRAFT_LABEL`), U7b (ReplyLanguage `en`, English texts)
- **Files:** `modules/proc_assistant/languages.py`, `modules/proc_assistant/memory.py`,
  `modules/proc_assistant/service.py` (lines 14 and 43 only), `modules/proc_assistant/tests/test_languages.py`,
  `modules/proc_assistant/tests/test_reminder_english.py` (new), `platform/app/tests/test_api_briefing.py`.
- **Change:**
  - `languages.py`:
    - Map `en→en` only when `not detection.low_confidence`; otherwise `fr`.
    - `Resolved.agent_language: Literal["fr","ar","en"]`.
    - `_agent_language`: fr→fr, en→en, ar/aeb→ar.
  - `memory.py:40-41`: the same agent-language rule (None→fr). Add `NUMBER_UNCLEAR["en"]`.
  - `service.py:43` (round 2 ruling 5): `DraftRef(..., label=DRAFT_LABEL[lang_of(language)])` instead of
    `draft.label`. Change `service.py:14` from `from modules.proc_assistant.labels import lang_of` to
    `from modules.proc_assistant.labels import DRAFT_LABEL, lang_of`. Change nothing else in `service.py`; lines 10-11
    belong to #147. The `service.py` files list therefore means lines 14 and 43 only.
  - `test_reminder_english.py`, with the `remind()` helper pattern of `tests/test_reminder.py`:
    - `test_english_reply_draft_label`: `language="en"` gives `reply.draft.label == "draft to validate"`, and the
      English `draft_prepared` text;
    - the stored draft's label is still `"projet à valider"`;
    - `language="ar"` gives the Arabic label;
    - the default stays `"projet à valider"`, as `test_reminder.py:65` and `test_briefing_end_to_end.py:426` expect
      unchanged.
  - `test_languages.py`:
    - Replace `test_english_falls_back_to_french` with `test_english_question_replies_in_english` (the three
      Done-when questions give reply `en`, agent `en`).
    - Add `test_low_confidence_english_falls_back_to_french` (monkeypatched detection with `en` and low confidence
      gives `fr`), `test_override_en_wins` and `test_number_unclear_has_english`.
    - Add `("en","en")` to the `:59` parametrize.
  - `test_api_briefing.py:90`: the 422 body uses `language: "de"`. Add a 200 case for `language: "en"` with the same
    fixtures as the neighbouring valid-request tests.
- **Done when:** `cd platform && pytest modules/proc_assistant app/tests/test_api_briefing.py
  app/tests/test_briefing_end_to_end.py app/tests/test_briefing_conversation.py -q` is green.
  `test_reminder.py` and `test_briefing_end_to_end.py` must pass unchanged.

### U8: legal catalogue and models in English

- **Module:** `platform/modules/proc_legal_assistant`, `platform/app/tests`
- **Depends on:** none
- **Files:** `modules/proc_legal_assistant/texts.py`, `modules/proc_legal_assistant/notes.py`,
  `modules/proc_legal_assistant/models.py`, `modules/proc_legal_assistant/tests/test_models.py`,
  `modules/proc_legal_assistant/tests/test_legal_texts_english.py` (new), `platform/app/tests/test_api_assistant.py`.
- **Change:**
  - `texts.py`:
    - `LANGS = ("fr","ar","en")`.
    - Add `en` to every key, with the glossary and exactly the FIELDS placeholders. The memory keys are included.
    - Currency is "TND".
    - `remark_excerpt_other_language["en"]` says the excerpt is quoted in the language of the official text, which
      has no English version.
    - `fmt_amount(value, lang)`: for `en`, a comma for thousands and a point for decimals, millimes only when not
      zero. fr and ar are unchanged.
  - `notes.py`: `NOTES[*].text["en"]` and `NONE_TEXT["en"]`. The model-facing strings are unchanged.
  - `models.py`:
    - `AskRequest.language: Literal["fr","ar","en"] = "fr"`, commented "the screen's language, used when the
      question's language is uncertain".
    - `AssistantAnswer.language: Literal["fr","ar","en"]`.
    - `Citation.language` stays `Literal["fr","ar"]`: the source text's language.
  - `test_models.py`:
    - `:29-33`: rename to `test_language_values`. Assert the `fr` default and that `ar` and `en` are accepted; `de`
      is refused. Assert `Citation(language="en", …)` is refused.
    - `test_texts_complete`: `{"fr","ar","en"}`. The Arabic check stays for `ar`. The English value holds no Arabic
      character and keeps placeholders within FIELDS.
  - `test_api_assistant.py:86`: the 422 payload uses `language: "de"`.
- **Tests (`test_legal_texts_english.py`):**
  - `test_every_note_has_english` (NOTES and NONE_TEXT).
  - `test_fmt_amount_english`: 999, 1,000, 350,000, 350,000.500 and 0.500, with fr unchanged for the same values.
  - `test_english_texts_hold_no_french_word`: no `en` value contains "DT ", " jours", "toutes taxes", "à confirmer",
    "marché" or "commission de".
- **Done when:** `cd platform && pytest modules/proc_legal_assistant app/tests/test_api_assistant.py -q` is green.

### U9: legal parsing, English words, currency guard and grouping

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** none (`is_amount` already exists in `proc_conversation.contract`; the tests use amount words already
  in the lexicon: dinars, TND, دينار)
- **Files:** `modules/proc_legal_assistant/parsing.py`, `modules/proc_legal_assistant/nature.py`,
  `modules/proc_legal_assistant/tests/test_parsing_english.py` (new),
  `modules/proc_legal_assistant/tests/test_parsing.py`.
- **Change:**
  - `parsing.py`:
    - English keywords:
      - `_TENDER` gets `tenders?` and `calls? for tenders?`;
      - `_NUMBER_WORD` gets `number`;
      - `_MARK_BEFORE` gets `dinars?`, to mirror `_MARK_AFTER`.
    - **Currency guard:** in `parse()`, a `_TENDER` or `_LOT` match whose number satisfies
      `modules.proc_conversation.contract.is_amount(question, value)` is neither recorded as a target nor blanked out.
      Its text stays for `_amount`. Implement it by building the lists from `finditer` and blanking only the kept
      spans. Articles are unchanged.
    - **Grouping** (`_to_decimal`): before today's multi-separator rule, add a rule. When every separator is the
      same character, every group, the last included, has exactly three digits, the integer part has at most three
      digits and no space, the number is an integer with thousands groups: "1,350,000", "1.350.000", "1.234.567".
      Today's mixed-separator rule ("1,350,000.500") is unchanged.
    - **English single comma:** `parse(question, normalize_article_key, *, english_amounts: bool = False)`. With
      `True`, a single `,` followed by exactly three digits is a thousands separator, and any other single `,` tail is
      `amount_ambiguous`. With `False`, behaviour is today's.
  - `nature.py`, English words added:
    - works: `works`;
    - supplies: `supplies`, `supply`, `goods`;
    - services: `services`, plural only;
    - studies: `studies`, `study`, `consultancy`, `consulting`;
    - IT: `computer`, `software`, `telecom\w*`, `information technology`, `ict`, never bare `it`;
    - non-IT: `non[- ]it`, `non[- ]computer`.
  - `test_parsing.py:62`: per ruling 5, `"travaux de 1.234.567 DT"` now gives `(Decimal("1234567"), None)`. The
    `350.000 DT` line stays ambiguous. Change nothing else in the file.
- **Tests (`test_parsing_english.py`):**
  - `test_currency_number_is_never_a_target`, parametrized:
    - "tender 5000 dinars", "marché 5000 dinars" and "الصفقة 5000 دينار" give no target and amount 5000;
    - "tender 12 for 5000 TND" gives target 12 and amount 5000;
    - "lot 300 TND" gives no lot target and amount 300.
  - `test_repeated_groups_are_thousands`:
    - "1,350,000 TND" gives 1350000, "1.350.000 DT" gives 1350000, "12,350,000 TND" gives 12350000;
    - "1,350,00 TND" is ambiguous, "1234,567,000 TND" is ambiguous, "1,350,000.500 TND" gives 1350000.5.
  - `test_single_comma_group_french_unchanged`: "350,000 DT" without the flag gives 350.000.
  - English flag:
    - "What procedure applies to a 350,000 TND works contract?" gives 350000 and nature works;
    - "350,5 TND" is ambiguous, "350.000 TND" is ambiguous, "TND 350,000" gives 350000.
  - References: "tender number 12 lot 2" gives 12.2; "article 50" and "art. 50 bis" give their keys.
  - Natures: "supply of computer equipment" gives supplies with IT; "non-IT supplies" gives not IT; "Does it apply?"
    gives no IT signal.
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -q` is green.

### U10b: legal facts, citation language from the source

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U8 (English catalogue, `Citation.language` unchanged)
- **Files:** `modules/proc_legal_assistant/facts.py`, `modules/proc_legal_assistant/tests/test_facts_english.py`
  (new), `modules/proc_legal_assistant/README.md`.
- **Change:**
  - `facts.py`:
    - Add `_source_order(lang)`: fr gives (fr, ar), ar gives (ar, fr), en gives (fr, ar).
    - `_excerpt` picks the first available text in that order. It adds `remark_excerpt_other_language` whenever the
      chosen text's language differs from the reply language, so always for `en`. When both texts are missing, it
      returns the first of the order, never `lang`.
    - `cite()` at `:188`: when `lookup is None`, use `_source_order(lang)[0]` as the citation language, never `lang`.
      This covers the missing-article path (`text_id` known, lookup None) and the unloaded-corpus path (`text_id is
      None`).
    - Any other `"ar" if lang == "fr" else "fr"` pattern gets an explicit `en` case.
    - `search_facts` passes `language=_source_order(lang)[0]` to `ports.search`.
  - `README.md` (French): one paragraph on the reply-language rule and the source-language citation rule.
- **Tests (`test_facts_english.py`)**, with the fake lookups of `test_facts.py`:
  - `test_article_citation_in_english`: a French excerpt with `language == "fr"`, the remark present, English
    sentences.
  - `test_arabic_only_text_in_english`: the excerpt is Arabic and `language == "ar"`.
  - `test_missing_article_citation_in_english`: a known text id, lookup None. The citation `language == "fr"`, no
    validation error, the `citation_missing` conflict, English sentences.
  - `test_unloaded_corpus_citation_in_english`: no text id. The citation `language == "fr"`, `version_basis ==
    "not_loaded"`, English remark.
  - `test_search_uses_french_corpus_for_english`.
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -q` is green.

### U10a: legal language resolution and wiring

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U1, U2 (`Cues.reference_amount`, LanguageRef `en`), U8, U9, U10b
- **Files:** `modules/proc_legal_assistant/languages.py` (new), `modules/proc_legal_assistant/service.py`,
  `modules/proc_legal_assistant/memory.py`, `modules/proc_legal_assistant/tests/test_service_english.py` (new),
  `modules/proc_legal_assistant/tests/test_memory.py`.
- **Change:**
  - `languages.py` (round 2 ruling 3):
    - `question_is_english(question) -> bool` calls `modules.language.contract.detect(question,
      level="confidential", use_model=False)`. It is True only for `language == "en"` with `low_confidence` false. An
      exception gives False and is logged by type name only.
    - `reply_language(chosen, english, screen)`: `chosen`, with `aeb` mapped to `ar`, if it is not None; else `en`
      if `english`; else `screen`.
    - A confidently French or Arabic question never overrides the screen language.
  - `memory.py`:
    - `_named()` sets `language=cues.language`.
    - **R11** (round 2 ruling 1): in `open_turn`, call `conversation.read_cues(question)` **before** the R11 check.
      `_amount_target(question, parsed, cues)` returns True when the existing target loop does **or**
      `cues.reference_amount` is true. The R11 branch returns the base turn exactly as today: no inheritance, no
      save, sections unchanged. The cues already read are then reused by the rest of `open_turn`, which is not read a
      second time.
    - `LegalTurn.language` is `res.references.language` when references exist; on the R11 path and the stateless
      (`owner_id=None`) path it is `cues.language`.
    - The saved state keeps the explicit language only.
  - `service.py`:
    1. `english = question_is_english(request.question)`;
    2. `parse(..., english_amounts=english)`;
    3. `open_turn`;
    4. `lang = reply_language(turn.language, english, request.language)`.

    Every answer, including every `_needs(...)` call (it now takes `lang`) and the early `ask_reason` return, carries
    `lang`.
  - `test_memory.py`: `:82` and `:137-145` stay **unchanged**. Add `test_currency_filtered_reference_is_stateless_en_fr`,
    parametrized over "No, tender 5000 dinars.", "tender 5000 TND", "Non, le marché 5000 DT." and "lot 300 dinars",
    in the same shape as `:137-145`:
    - the answer equals the stateless (`owner=None`) answer;
    - the state is unchanged, with `tender == 12`;
    - the sections are unchanged;
    - "5000" is not in the raw state.
- **Tests (`test_service_english.py`)**, in the `default_ports()`/`Runner`/`ForbiddenRunner` pattern of
  `test_service.py`, with fake ports returning a versioned article:
  - `test_english_procedure_question`: "What procedure applies to a 350,000 TND works contract?" gives `en`, section
    procedure, a citation with article and version, "350,000" and "TND".
  - `test_english_article_question`: "What does article 50 say?" gives `en`, article 50 with its version, the French
    excerpt and the remark.
  - `test_fresh_works_question_without_amount_matches_french` (ruling 6): "What procedure applies to a works
    contract?" and "Quelle procédure pour un marché de travaux ?" give the same outcome, reason, sections and sentence
    kinds. The test asserts equality with the French answer, not a particular outcome.
  - `test_currency_number_never_answers_about_a_tender`: "What does tender 5000 dinars say?", "marché 5000 dinars"
    and "الصفقة 5000 دينار". No answer has a `tender` section, and no answer or prompt mentions a reference 5000.
    With an owner, the conversation state is unchanged.
  - `test_uncertain_question_uses_screen_language`, `test_in_english_cue_wins` and
    `test_french_question_keeps_decimal_comma` (as the French suite expects today).
  - `test_french_and_arabic_questions_keep_screen_language`: a French question with screen `ar` gives `ar`, and an
    Arabic question with screen `fr` gives `fr`, as today.
  - `test_english_question_overrides_screen`: an English question with screen `ar` gives `en`.
- **Done when:** `cd platform && pytest modules/proc_legal_assistant app/tests/test_legal_conversation.py
  app/tests/test_assistant_end_to_end.py -q` is green. `tests/test_service.py:186-191` and `tests/test_memory.py:82`
  and `:137-145` pass unchanged.

### U11: cross-language end to end and the French-leak scan

- **Module:** `platform/app/tests`
- **Depends on:** U0, U1, U2, U3, U4, U6, U7a, U7b, U8, U9, U10a, U10b
- **Files:** `platform/app/tests/test_english_end_to_end.py` (new). Import the fixtures and helpers of
  `test_briefing_end_to_end.py` and `test_assistant_end_to_end.py`. Redefine a fixture only if it cannot be imported.
- **Change:** tests only.
  - `test_briefing_same_route_same_facts`, over two questions ("which tenders are at risk", "status of tender 12"),
    each in French, Arabic, Tunisian in Arabic script, arabizi and English. The router is scripted to the same letter.
    Assert across the five:
    - equal `reply.route`;
    - equal non-context tool arguments;
    - an equal tool-fact count;
    - an equal multiset of digit runs in the fact displays;
    - `reply.language` of fr, ar, aeb, aeb and en;
    - for English, the draft system message holds "Reply language: English." and the first sentence of `_PROMPT_EN`.

    The docstring says the model chooses the route, and this proves the code around it.
  - `test_legal_same_facts`:
    - "What does article 50 say?" in fr (screen `fr`), ar and Tunisian Arabic script (screen `ar`), and en (screen
      `fr`);
    - the 350,000 works question in fr ("350 000 DT"), ar and en, with the same screen languages.

    Assert equal sections, citation (rule id, text id, article, version, version basis) tuples, and label and flag
    sequences. **`Citation.language` is excluded** from the comparison (round 2 ruling 4): it names the source text,
    which legitimately differs. Separately assert each answer's language: fr, ar, ar, en.
  - `test_done_when_questions_in_english`: the three questions are answered in English, and the legal ones carry
    article and version.
  - `test_french_alternatives_match_proc_or`: `labels.ALTERNATIVE[k]["fr"]` equals `proc_or.save.ALTERNATIVES[i]` for
    each key `ALTERNATIVE_KEYS[i]`. This app-level test may import both modules.
  - `test_no_french_fixed_string_in_english_replies`:
    - The English replies scanned are: briefing at_risk, tender status, a `cannot_save` save answer with
      recommendations, needs_input, out_of_scope, reminder_help and the no-model answer; legal procedure, article,
      missing-article and needs_input answers.
    - The reminder answer with `language="en"` is added to that list.
    - Scanned fields (round 2 ruling 5): **every user-facing string field** of the reply.
      - Briefing: `text` and `draft.label`.
      - Legal: `sentences[].text`, `notes[].text`, `remarks[]`, `prompt` and the conflict captions.

      The test walks the reply model's dumped fields and lists the excluded ones explicitly, so a new text field is
      scanned by default. The exclusions are machine fields (ids, route, outcome, status, kind, the legal `label`
      and `flags` ids, language) and the citation `excerpt` and `title` (source text). The briefing `draft.label` is
      text and is scanned.
    - The French fixed strings are every `fr` value of the briefing catalogues, `code_answer.TEXTS`, NUMBER_UNCLEAR,
      the `labels.py` tables including ALTERNATIVE, agent DEFAULT_TEXTS, legal NOTES, and legal TEXTS split at
      placeholders. Only fragments of 6 or more characters that differ from the same key's English value are kept.
      U6's `FRENCH_TOOL_FRAGMENTS` and proc_or's `ALTERNATIVES` sentences are added.
    - Nothing is excluded from a briefing reply.
- **Done when:** `cd platform && pytest app/tests/test_english_end_to_end.py -q` and the full `pytest -q` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U0, U1, U2, U3, U4, U5, U8, U9 | No dependency. Different modules, or disjoint files: U3 holds `lexicon.py`, `numerals.py`, `test_numerals.py` and a new test in `proc_assistant`. U8 holds `texts.py`, `notes.py`, `models.py`, `test_models.py`, a new test and `app/tests/test_api_assistant.py`. U9 holds `parsing.py`, `nature.py`, `test_parsing.py` and a new test |
| 2 | U6, U10b | U6 needs U0; U10b needs U8. `proc_assistant` labels and tools versus `proc_legal_assistant` facts and README |
| 3 | U7b, U10a | U7b needs U1, U3 and U6; U10a needs U1, U2, U8, U9 and U10b. No shared file |
| 4 | U7a | Needs U2, U6 (`DRAFT_LABEL`) and U7b (ReplyLanguage `en`) |
| 5 | U11 | Needs every unit |

No unit touches more than six files. U8 has six, of which one is new; U7b has six; U7a has six, of which one is new
and `service.py` is limited to lines 14 and 43; U10a has five.

## Test strategy

- **Three points of truth.** The rulings and this plan state the behaviour. The tests assert observable outputs:
  reply language, sections, citations (with language), digit runs of the facts, cue flags with their real tuple
  shapes, parsed amounts and targets, and grounding verdicts. The code is checked against both.
- **Commands**, from `platform/`:
  - environment: `DATABASE_URL=postgresql+psycopg://afi:afi@localhost:5471/mvp157` and
    `REDIS_URL=redis://localhost:6401/2`, with the venv in `$HOME/.cache/afi-venvs/issue-157-english-questions-answered-english`;
  - run `lint-imports`, `pytest -q` and `python -m app.evaluation`.
- **No live model.** The briefing uses the scripted `FakeAdapter`. The legal assistant uses `Runner`,
  `ForbiddenRunner` or no runner. Detection uses `use_model=False`.
- **No AFI data.** The synthetic dataset from `platform/conftest.py` is used, and nothing is skipped for missing AFI
  files.
- **Not deterministic:** the local router's choice for an English question. U11 proves that everything code decides
  is identical; route accuracy is checked by manual QA (Verification 2).

## Edge cases

- A short low-confidence English follow-up with no explicit language replies in French. This is the ruling's
  default; see the questions.
- "No. 12" at the start of a question is a number word, not a correction.
- "tender 12 for 5000 TND": 12 is a target and 5000 an amount, in cues and in the parser.
- A number written both as a reference and as an amount in one question ("tender 12 … 12 TND") is treated as an
  amount, so there is no target. This is the safe direction; the assistant asks or searches.
- "350,000" is millimes in French and 350000 in confident English. "1,350,000" is 1350000 in every language.
  "350.000" is ambiguous everywhere.
- An English question about an article missing in French quotes the Arabic text, with the remark.
- On the missing-article or unloaded-corpus path in English, the citation language is `fr` (the source order).
- On the legal assistant, a French question on the Arabic screen replies in Arabic, and an Arabic question on the
  French screen replies in French, as today. Only a confident English question overrides the screen. An explicit or
  remembered `aeb` uses the Arabic catalogue.
- A correction whose number is a currency amount next to a reference keyword ("No, tender 5000 dinars.") is a
  stateless turn (R11 through `Cues.reference_amount`), even though the parser returns no target.
- An English reminder reply carries the English draft label; the stored draft keeps « projet à valider ».
- `de`, `tr` and unknown languages fall to French (briefing) or to the screen language (legal).
- `_system_prompt` with an unknown value raises.
- A keyless proc_or alternative in English gives a fixed English sentence.
- English text that failed the alphabet check would make the agent fall back to French. Every English text is
  tested against `alphabet_problems`.
- French "Le marché a des lots en retard" gives no `count_article`: the English rule matches English-only words, and
  the French rule never treats the verb `a` as an article. `test_numerals.py` keeps those French guards.

## Project rules

- **Numbers from code.** The model writes words around tokens. Grounding now also rejects English number words,
  `one`, and `a`/`an` before English count words (U3). The English prompt forbids quantities (U7b). Amounts are
  parsed by code (U9), and currency numbers are never references.
- **Humans decide.** Not touched. Recommendations remain "to be confirmed", and reminder drafts remain "draft to be
  validated".
- **Data protection.** Detection runs code only, with `level="confidential"`. No new model call. Logs carry exception
  type names only.
- **Citations.** English legal answers keep the article, the version (or its basis) and the label id. The excerpt is
  quoted in the source language, and `Citation.language` names that language.
- **Languages.** English is added. French and Arabic are unchanged except where the rulings say otherwise. RTL is
  driven by the UI locale.
- **Module boundaries.** New imports: `proc_legal_assistant` imports `modules.language.contract`, and `parsing.py`
  imports `modules.proc_conversation.contract` (`is_amount`); the latter edge already exists from `memory.py`.
  `proc_assistant/tools.py` reads `SaveResult.alternative_keys` through `proc_or.contract`, as today.
  `lint-imports` stays green.
- **No issue numbers in code or comments.**

## Interaction surface

- **`BriefingReply.language` / `BriefingRequest.language`** gain `en`. The only consumer is the proc_assistant HTTP
  adapter; there is no web, widget or mobile consumer on this base. #160, on another branch, adds a DG briefing web
  screen, which must accept `en` when the two meet.
- **`AskRequest.language` / `AssistantAnswer.language`** gain `en`. The web sends `fr` or `ar`, which stay valid.
  `web/lib/assistant.ts:149-165` `isAnswer` does not check the language, so an `en` answer renders. The TypeScript
  `Language` type (`:27`) becomes inexact (follow-up).
- **`Citation.language`** is unchanged in type. It now always names the source text's language; for fr and ar
  replies the values are unchanged.
- **`SaveResult.alternative_keys`** is a new, defaulted field. Its consumers are `proc_assistant/tools.py` (U6) and
  JSON responses that serialise SaveResult, if any, which simply gain the field.
- **`LanguageRef`** gains `en`. It is stored as JSON, with no migration constraint.
- **Agent:** additive. fr/ar draft messages are byte-identical.
- **Parallel work, conflicts to expect:**
  - **#147** moves `proc_assistant/{grounding,numerals,lexicon}.py` and their tests to `modules/grounding`, and edits
    `service.py:11`. U3 edits `lexicon.py` (word lists and three new sets), `numerals.py` (one block in
    `word_problems`, flags in `_info`) and `tests/test_numerals.py` (one test), and adds
    `tests/test_grounding_english.py`. Whichever lands second re-applies these in `modules/grounding` and moves the
    new test and its imports. U7a touches `service.py` at lines 14 and 43 only, never lines 10-11, which #147
    edits. No unit touches `test_service.py`.
  - **#146** edits `proc_or/*`, `proc_assistant/tools.py` and `tests/test_tools.py`. U0's proc_or change is one field
    in `SaveResult` and two keyword arguments in `save.py`, which is additive. U6 adds branches to `tools.py`, a
    textual conflict to resolve by keeping #146's logic and adding the `en` branches. Neither unit edits
    `test_tools.py`.
  - **#159** (planned, also on #155) adds an `execution_status` briefing route with `tools.py` and text additions.
    **Keys this plan adds:**
    - an `en` value under every existing key of `briefing.TEXTS`, TOPIC_QUESTIONS, `_LINE_LABELS`, REMINDER_HELP,
      DRAFT_FAILED, OUT_OF_SCOPE, `code_answer.TEXTS`, NUMBER_UNCLEAR and every `labels.py` table;
    - new tables `labels.ALTERNATIVE` (keys `extend_offer_validity`, `relaunch_consultation`) and
      `labels.ALTERNATIVE_UNKEYED`.

    Because completeness tests now require `en`, a route #159 adds must carry `en` texts.
- **Roles, events, jobs, schema:** none.

## Risks and open questions

- No `BLOCKING` question.
- **Decision (non-blocking, default applied): arabizi on the legal assistant.** Done-when 1 is delivered in full on
  the briefing (five forms). On the legal assistant it is delivered for French, Arabic, Tunisian in Arabic script and
  English. An arabizi legal question gets the Arabic catalogue, but its references are not parsed: the legal parser
  has never read arabizi, and the converter leaves mixed script. Default: a follow-up issue.
- **Decision (ruling 5 interaction): `test_parsing.py:62` "1.234.567 DT".** It was ambiguous and becomes 1234567, as
  ruling 5 says ("« 1.350.000 » likewise"). It is the one pre-existing ambiguous case the ruling reclassifies.
  "350.000 DT" stays ambiguous.
- **Non-blocking: uncertain follow-ups.** #155 stores only an explicit language, so a short low-confidence English
  follow-up replies in French unless English was chosen explicitly. Default: unchanged.
- **Non-blocking: the English evaluation line is a self-test line,** as are the fr/ar lines of `legal_citation`.
- **Non-blocking: web.** There is no English UI locale, and the TypeScript type is fr/ar. Follow-up.
- **Open blocker issues:** #155 is open and is the base. The plan assumes its `proc_conversation` contract at
  `da77b92`: `read_cues`, `is_amount`, `resolve`, `Named.language` and `ConversationState.language`.

## Verification

1. Gates from `platform/`: `lint-imports`, `pytest -q`, and `python -m app.evaluation` (expect the
   `rassed | legal_citation | en` row and the `en` row).
2. The real path, with `docker compose up` and a local model:
   - `POST /assistant/briefing` with `{"question": "Which tenders are at risk?"}` returns `language: "en"` and English
     lines.
   - `POST /assistant/ask` with `{"question": "What does article 50 say?", "language": "fr"}` returns `language: "en"`,
     article 50 with its version, the French excerpt with `language: "fr"`, and the remark.
   - `{"question": "marché 5000 dinars"}` never answers about a tender.
   - The same question in French returns French.
3. Regression signals: a French or Arabic reply that changes outside the ruled changes; an `en` reply holding a
   French fixed string; grounding problems rising on French replies.

## Out of scope

- The English UI locale for `web/`, and the TypeScript `Language` type.
- English route descriptions, tool descriptions, ROUTE_RULES, BIND_RULES and the notes selection prompt
  (model-facing).
- English HTTP error details.
- Arabizi parsing on the legal assistant (decision above).
- Written-out multipliers as legal amount values ("350 thousand dinars"). The cues still mark them as amounts, so the
  parser's currency guard applies.
- An English legal corpus, and English ordinals in article keys.
- A product adapter for `legal_citation`.
- proc_or `assumptions` and `SaveAction.description` (French). They are not rendered by the assistant: `tools.py`
  uses `labels.save_action_text()` (`labels.py:150`) and never reads them.

## Design review

### Round 1 (Codex `gpt-6.1-sol`, effort `max`), then the decision-maker's rulings

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed:**
  - French proc_or recommendations were kept in English replies and excluded from the scan (audit blocker, red team
    major). They are code-written (`proc_or/save.py:28-32`). Ruling 1: a new U0 adds `SaveResult.alternative_keys`,
    and U6 renders fr/ar/en from `labels.ALTERNATIVE` by key. The leak scan (U11) now covers recommendations and
    legal `remarks`, and nothing is excluded from briefing replies.
  - `a`/`an` quantities passed grounding ("a day away", "an hour") (red team blocker); `one` passed as a bare number
    (audit major). Ruling 2: U3 adds `one` as a number word and an English article rule mirroring the French `un`
    rule. It uses English-only count words, because a probe showed a global `a` breaks French "il a retard". U3 adds
    a generator test of quantity phrases, an ordinary-sentence list and a French/English mirror test, and owns
    `test_numerals.py:299-306`.
  - Currency amounts became legal references ("tender 5000 dinars" was tender 5000) (red team blocker). Ruling 3: U9
    adds a currency guard to the parser via `proc_conversation.contract.is_amount`, in every language. U9 and U10a
    test it in the parser and end to end.
  - The missing-article and unloaded-corpus paths put the reply language into `Citation.language` (`facts.py:188`)
    (audit and red team major). Ruling 4: a new U10b introduces `_source_order` so the citation language is always
    the source's, with English tests on both paths.
  - "1,350,000" contradicted the unchanged multi-group rule (audit and red team major). Ruling 5: U9 adds the
    repeated-same-character-group rule for all languages, keeps the single-comma millimes reading except for
    confident English, adds boundary tests, and updates `test_parsing.py:62`.
  - The fresh "works contract" question had no needs-amount path (audit major). Ruling 6: the U10a test asserts
    equality with the French answer; no new path.
  - Existing tests pinning `fr`/`ar` were unassigned (audit major). Ruling 7: each is assigned, in the table under
    Current state.
  - U7 and U10 were too large (audit major). Ruling 8: split into U7a/U7b and U10a/U10b, with at most six files each
    and five disjoint waves.
  - U2 assumed list and int shapes (audit minor). Ruling 9: the assertions use `tenders == (12,)`, `days == (15,)` and
    `articles == (key,)`.
- **Raised and rejected:** none. Every finding was valid, or was resolved by a ruling.
- **Also changed:** the base was rebased (`da77b92`), and the `cues.py` line references were re-checked: the amount
  words are wider now and include `din\w*`, so the parser guard covers "dinars" and its spellings.
- **Could not be checked:** neither run could execute pytest (missing venv in the sandbox). The planner probed
  grounding on a scratch copy with the base venv: a global `a` broke two tests, and `one` broke none. The real-model
  English routing is not verifiable by code.

### Round 2 (Codex `gpt-6.1-sol`, effort `max`), the last round, then the decision-maker's rulings

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed, each by a binding ruling:**
  - **Parser currency filter bypassed R11** (audit blocker, red team major). `_amount_target` read only
    `parsed.targets`, so "Non, le marché 5000 DT." could inherit the stored tender. Ruling 1:
    - U2 adds `Cues.reference_amount`, an amount run right after a tender or lot keyword;
    - U10a makes R11 true on that cue as well, reading the cues before the check;
    - the turn stays stateless exactly as today;
    - `test_memory.py:137-145` is unchanged, and new English and French cases are added there (file assigned to U10a).
  - **English quantities still passed** (red team blocker): "a minute away" and "a semester" were missed by a
    hand-kept list, and "another week" by the article-only block. Ruling 2:
    - U3 derives `EN_COUNT_WORDS` from the English parts of `COUNTED_NOUNS` and `UNIT_WORDS`;
    - `another` is an English article word;
    - a modifier step covers "a whole week";
    - `test_every_english_unit_word_is_covered` asserts the coverage and the derivation;
    - the generator includes "a minute away", "a semester", "another week", "a couple of", "a few" and "several".

    The English window is the next word, plus the modifier step, rather than the French two-word window. A two-word
    window over a set containing `lots` breaks French "Il y a plusieurs lots" (probed in round 1). This is recorded in
    the Approach.
  - **Legal language precedence changed French/Arabic behaviour** (audit and red team major). Ruling 3: only a
    confident `en` overrides the screen language, and fr/ar keep today's rule. `test_service.py:186-191` and
    `test_memory.py:82` stay unchanged. The briefing keeps its rule.
  - **U11 compared `Citation.language`** (audit major). Ruling 4: it is excluded from the cross-language comparison
    and each answer language is asserted separately.
  - **The English reminder reply kept the French draft label** (audit major). Ruling 5:
    - U6 adds `labels.DRAFT_LABEL`;
    - U7a sets `DraftRef.label` from it by language at `service.py:43`, with the import at `:14`, away from line 11;
    - the stored draft keeps its French label;
    - U11 scans every user-facing reply field, `draft.label` included, with machine fields excluded by an explicit
      list.
  - **No completeness test for `_LINE_LABELS`** (audit minor). Ruling 6: U7b adds
    `test_line_labels_cover_every_key_in_three_languages`.
- **Raised and rejected:** none.
- **Units, files and waves changed:**
  - U2: same files; `Cues.reference_amount` added.
  - U3: same files; derived sets and the new rule.
  - U6: same files; `DRAFT_LABEL` added.
  - U7a: + `service.py` (lines 14 and 43) and + `tests/test_reminder_english.py` (new); now also depends on U6.
  - U7b: same files; one more test.
  - U10a: + `tests/test_memory.py`; `languages.py` now exposes `question_is_english`.
  - U11: same file; comparison and scan rules changed.

  The waves are unchanged: 1 = U0, U1, U2, U3, U4, U5, U8, U9; 2 = U6, U10b; 3 = U7b, U10a; 4 = U7a; 5 = U11. No unit
  exceeds six files.
- **Risk accepted without a third audit.** These fixes were not re-audited by Codex; round 2 was the last round. They
  are verified by:
  1. the named tests, each of which fails if its fix is missing:
     - `test_memory.py::test_currency_filtered_reference_is_stateless_en_fr`, with `:137-145` unchanged;
     - `test_cues_english.py::test_reference_amount_cue`;
     - `test_grounding_english.py::test_generated_quantity_phrases_are_rejected` and
       `::test_every_english_unit_word_is_covered`;
     - `test_service.py:186-191` and `test_memory.py:82`, unchanged;
     - `test_service_english.py::test_french_and_arabic_questions_keep_screen_language`;
     - `test_reminder_english.py::test_english_reply_draft_label`;
     - `test_spec.py::test_line_labels_cover_every_key_in_three_languages`;
     - `test_english_end_to_end.py::test_no_french_fixed_string_in_english_replies` and `::test_legal_same_facts`;
  2. the spec audit (`spec-auditor`) that `/implement-plan` runs after the gates;
  3. the image tests (`/dockerize-local`) on the built Docker image.
- **Could not be checked:** pytest was not run by either Codex run (no venv in its sandbox). Real-model English
  routing remains manual QA.
