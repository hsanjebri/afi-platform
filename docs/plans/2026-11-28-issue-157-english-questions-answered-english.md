# Rassed: English questions answered in English

- **Issue:** #157
- **Status:** Draft
- **Kind / product:** features · rassed
- **Base:** **stacked** on the unmerged branch `issue-155-conversation-memory-assistants` (#155, conversation
  memory), at `4b0ef73`. The pull request targets that branch until #155 lands, then is retargeted to `main`.
- **Branch / worktree:** `issue-157-english-questions-answered-english` in
  `/home/godsliker/AFI-wt/issue-157-english-questions-answered-english`
- **Modules touched:** `platform/modules/agent`, `platform/modules/proc_conversation`,
  `platform/modules/proc_assistant`, `platform/modules/proc_legal_assistant`, `platform/modules/language`,
  `platform/app/evaluation`, `platform/app/tests`, `eval/rassed`
- **Plan item:** none (source: evaluation grid, phase 1, wave 2)
- **Date:** 2026-11-28

## Context

The evaluation grid scores multilingual understanding on French, Arabic, English, Tunisian and arabizi. Today an
English question to the DG briefing gets a French reply, because the briefing maps detected languages to `fr`, `ar`
or `aeb` only and a detected `en` falls to the French default. The legal assistant never detects the language at
all: it replies in the screen's language (`fr` or `ar`), and it parses French and Arabic only.

The decision-maker's scope rulings (issue comment, binding) set the scope. `en` becomes a reply language on both
assistants. Every code-written text gets an English version, with a test per key. The legal assistant parses English
(procedure, committee, article, tender and lot references, TND/dinar amounts). The conversation cue lexicon of #155
gets English cue words under the same amount-safety rule. The drafting model gets an English system prompt, and the
grounding checks recognise English number words, touching only the word lists. English items go into the Rassed
evaluation sets and the command prints an English line. A test scans English replies for the French fixed strings.

The intended outcome: "Which tenders are at risk?", "What procedure applies to a 350,000 TND works contract?" and
"What does article 50 say?" are answered in English, with the same route and the same facts as the French question,
the article and version cited, and nothing written by a model that holds a figure.

## Current state

Paths are relative to `platform/` unless they start with `web/` or `eval/`. All evidence was read in the worktree
at the base commit.

**Language detection already knows English.**

- `modules/language/contract.py:21`: `LanguageCode = Literal["fr","ar","en","de","tr","aeb","arq","ayl"]`.
  `Detection` carries `language`, `confidence` and `low_confidence` (`contract.py:41-45`).
- `modules/language/detection.py`: `CONFIDENT_AT = 0.6`, and `low_confidence = confidence < CONFIDENT_AT`
  (`:185`). Latin-script candidates are `fr, en, de, tr, aeb` (`:28`).
- Probed in this worktree, code only (`use_model=False`):
  - "Which tenders are at risk?", "What procedure applies to a 350,000 TND works contract?" and "What does article
    50 say?" all give `en`, confidence 1.0, not low.
  - "No, I meant tender 14" and "Show tender 12 lot 2 in English" give `fr`, confidence 0.0, low.
  - "chnowa y9oul el fasl 50" gives `aeb`/`Latn`, and `arabizi_to_arabic(refine=False)` returns mixed script
    ("شنوا y9oul ال fasl 50").

**Briefing (`modules/proc_assistant`).**

- `languages.py:12`: `_REPLY_LANGUAGE = {"fr":"fr","ar":"ar","aeb":"aeb","arq":"ar","ayl":"ar"}`. `resolve()` at
  `:25` reads `override or _REPLY_LANGUAGE.get(detection.language, "fr")` and never reads the confidence.
- `languages.py:21`: `_agent_language()` returns `"fr"` or `"ar"`. `Resolved.agent_language` is `Literal["fr","ar"]`
  (`:17`). `test_languages.py` pins `test_english_falls_back_to_french`.
- `contract.py:22`: `ReplyLanguage = Literal["fr","ar","aeb"]`, used by `BriefingRequest.language` (the override,
  `:33`) and by `BriefingReply.language` (`:63`).
- Routing is done by a model choosing among French route descriptions (`agent/graph.py:151` `route()`;
  `briefing.py` `_ROUTE_DESCRIPTIONS`). There is no keyword router. With a `topic`, the spec holds one route and no
  model is called (`briefing.py:210-219`).
- Code-written texts are `{fr, ar}` dicts:
  - `briefing.py:145` `TEXTS` (fallback_header, needs_input, unavailable, tool_failed, refused, fact_label),
    plus `TOPIC_QUESTIONS`, `_LINE_LABELS`, `REMINDER_HELP`, `DRAFT_FAILED` and `OUT_OF_SCOPE`;
  - `code_answer.py:7` `TEXTS` (fallback, no_model, rejected, data_unavailable, draft_prepared);
  - `memory.py` `NUMBER_UNCLEAR`;
  - `labels.py`: `Lang = Literal["fr","ar"]` (`:10`), `lang_of()` returns `"ar"` for ar/aeb and `"fr"` for anything
    else (`:18-20`). Its tables are STATUS, STEP, MILESTONE, ALERT_LEVEL, RULE_KIND, TO_CONFIRM, SAVE_STATUS, LEVER,
    LEVER_NAME, DATE_UNSPECIFIED, SOLVER_STATUS, SIMULATED_NOTE and SIMULATED_WORD. `localise_risk()` rewrites the
    `(simulé)` and `(constaté)` suffix for `ar` only.
- `tools.py` (461 lines): every output function branches `if lang_of(language) == "ar": … else <French>`. There are
  about 60 inline strings, the French `_plural`, and `RECOMMENDATION` at `tools.py:280`. The Arabic marker there says
  the proc_or recommendation text is in French.
- `briefing.py:202` `_system_prompt()`: `fr` gives `_PROMPT_FR`, `ar` gives `_PROMPT_AR`, and **anything else** gives
  the Tunisian prompt. An `en` value would get the Tunisian prompt today.
- `memory.py:40-41`: a second `_agent_language()` (`"fr" if language in (None,"fr") else "ar"`).
- `memory.py` `converse()`: `Named(language=request.language or cues.language)`. The reply-language override passed
  on is `res.references.language`, which is the explicit choice, either named or remembered. The state saves only
  that explicit language (`new["language"] = language`), never the detected one.

**Agent module (`modules/agent`, shared).**

- `agent/contract.py:48`: `LANGUAGE_PATTERN = r"^[a-z]{2}$"`, so `en` is a valid key everywhere.
  `AgentRequest.language` is a free code (`:425`).
- `agent/prompts.py`: `DRAFT_RULES`, `ROUTE_RULES`, `BIND_RULES`, `FEEDBACK_HEAD` and `FEEDBACK_TAIL` are French.
  `DEFAULT_TEXTS` is `{fr, ar}` per key. `pick()` (`:66`) and `fixed_text()` (`:75`) **fall back to French** when a
  language is missing.
- `agent/graph.py:269`: the draft system message is
  `f"{spec.system_prompt}\nLangue de la réponse : {request.language}.\n{DRAFT_RULES}"`. `graph.py:298` sends
  `feedback(problems)`. `graph.py:89`, `:177` and `:333` fall back to `DEFAULT_TEXTS[...]["fr"]` when a text fails
  the alphabet check.

**Grounding (`modules/proc_assistant/{grounding,numerals,lexicon}.py`).**

- `grounding.py` is language-agnostic: it has no language parameter and runs on every reply.
- `lexicon.py:43-49`: `NUMBER_WORDS_EN` already exists, and English entries are already in VAGUE_QUANTIFIERS,
  COUNTED_NOUNS, COUNT_ADJACENT, UNIT_WORDS, SIGN_WORDS, MEASURED_WORDS (`measured`) and RISK_WORDS.
  `numerals.py:49` `_LANGUAGES` includes `en`.
- The gaps are listed under "What does not exist".

**Legal assistant (`modules/proc_legal_assistant`).**

- `models.py:185`: `AskRequest.language: Literal["fr","ar"] = "fr"`, sent by the web as the screen locale
  (`web/app/[locale]/(rassed)/rassed/legal/actions.ts:46`). `AssistantAnswer.language` (`models.py:194`) and
  `Citation.language` (the excerpt's language) are `Literal["fr","ar"]`.
- `service.py:52`: `lang = request.language`. `service.py:29-32` `_needs()` uses `request.language`. Nothing in
  this module calls `modules.language`.
- `texts.py:9`: `LANGS = ("fr","ar")`. `texts.py:11` `TEXTS` has about 100 keys, each `{fr, ar}`. `text()` indexes
  `TEXTS[key][lang]` with no fallback, so a missing `en` is a KeyError. `FIELDS` lists the placeholders per key.
  Templates carry "DT" and the days wording inline. `fmt_amount()` groups thousands with a narrow no-break space and
  writes a decimal comma whatever the language (`texts.py:~186`).
- `facts.py:128` `_excerpt`: `other = "ar" if lang == "fr" else "fr"`. The `simulé`/`constaté` suffix is swapped
  through `TEXTS["qualifier_*"][lang]`. `search_facts` passes `language=lang` to `proc_legal.search`, whose
  `Language` is `Literal["fr","ar"]` (`modules/proc_legal/contract.py:19`).
- `notes.py:52` `NOTES` (10 notes) and `NONE_TEXT` are `{fr, ar}`. The model only picks a note; the text is fixed.
  `notes.py:19` `SYSTEM_PROMPT` (selection) is French.
- `parsing.py`:
  - keywords: `_TENDER` = `ao|marché|appels? d'offres?|طلب العروض|الصفقة`; `_LOT` = `lot|قسط`; `_ARTICLE` =
    `article|art.|الفصل|فصل`; `_NUMBER_WORD` = `n°|no.|no|numéro|numero|عدد|رقم` (`parsing.py:236-247`);
  - currency marks: `_MARK_AFTER` = `dt|tnd|dinars?|ttc|د.ت|دينار|دنانير` (`:251`);
  - `_to_decimal`: one `,` separator followed by exactly 3 digits is read as a **decimal** (millimes). "350,000 TND"
    is therefore 350.000 TND, not 350 000 TND.
- `nature.py` `_NATURES`, `_IT` and `_NON_IT` hold French and Arabic words only.
- `memory.py:92` `_named()` does not set a language. The state's `language` is copied through
  (`memory.py:64`).

**Conversation (`modules/proc_conversation`).**

- `contract.py:21`: `LanguageRef = Literal["fr","ar","aeb"]` (Cues, Named, ConversationState; `extra="forbid"`).
  No migration constrains it (`migrations/proc_conversation_0001_schema.py` holds no language column check).
- `cues.py:56-121` is one flat lexicon: TENDER_ANAPHORA, ARTICLE_ANAPHORA, `_CORRECTION_START`,
  `_CORRECTION_ANYWHERE`, `_CONTINUATION_START`, `_LANGUAGES` (`:83-87`, fr/ar/aeb), `_NUMBER_WORD`,
  `_TENDER_KEYWORD`, `_LOT_KEYWORD`, `_ARTICLE_KEYWORD`, `_AMOUNT_WORDS` (`:115`) and `_DAYS_AFTER`.
  Its header (`cues.py:56`) says "synonyms may be added, none removed".
- The safety rule is applied in `_runs()`/`_classify()` (`cues.py:144-207`): an amount word before or after a run,
  or a grouped or decimal number, makes the run an amount. Amount values never leave `read_cues`.

**Evaluation.**

- `python -m app.evaluation` (`app/evaluation/__main__.py`). Per-language rows come from `eval/languages.yaml`,
  which already registers `en`, and are not hard-coded (`app/evaluation/runner.py:280-411`).
- `eval/rassed/legal_citation/{fr,ar}.yaml` hold 12 items each (10 citations, 2 abstentions).
  `app/evaluation/models.py:197` `LegalItem.language: Literal["fr","ar"]`. The loader requires the set id's last
  segment to equal the item language (`loader.py:177-184`).
- `legal_citation` has no product adapter: it is scored by `SelfTestAdapter` (`adapters.py:34-97`) and labelled
  "auto-test (simulé)". The fr and ar lines are self-test lines today.
- `app/evaluation/tests/test_eval_committed_sets.py` asserts 22 sets and 186 items (`:24-25`, `:55-57`), the legal
  sets `[("ar",12),("fr",12)]` (`:47-50`), and `checked == 20` (`:90-100`). `eval/README.md` repeats the counts.

**What does not exist** (the plan is built on these absences):

- No `en` in `ReplyLanguage`, `LanguageRef`, `Resolved.agent_language`, `labels.Lang`, `AskRequest.language`,
  `AssistantAnswer.language` or `LegalItem.language`.
- No English value in any catalogue: briefing TEXTS, TOPIC_QUESTIONS, `_LINE_LABELS`, REMINDER_HELP, DRAFT_FAILED,
  OUT_OF_SCOPE, `code_answer.TEXTS`, NUMBER_UNCLEAR, the `labels.py` tables, `agent` DEFAULT_TEXTS, legal TEXTS,
  NOTES and NONE_TEXT. No English branch in `tools.py`.
- No English draft prompt (`_PROMPT_EN`), no English DRAFT_RULES or feedback, and no per-language hook in the agent.
- No language detection in the legal assistant. No English words in `parsing.py` or `nature.py`. No English
  thousands convention ("350,000" reads as 350.000).
- No English cue words in `cues.py`: none of `tender`, `days`, `thousand`, "the same tender", "this article",
  "no, I meant", "and", or "in English".
- Grounding gaps: `CONFIRMED_WORDS` is French only. MEASURED_WORDS lacks observed, actual, real, verified and
  simulated. VAGUE lacks some, both, numerous, multiple and various. There are no English VAGUE_BIGRAMS, and no
  English ordinals beyond third.
- No English items in `eval/rassed/`. No test asks one question in five languages and compares route and facts. No
  test scans English replies for French strings. The completeness tests assert exactly `{"fr","ar"}`
  (`proc_legal_assistant/tests/test_models.py:84-92`, `proc_assistant/tests/test_code_answer.py:20-26`,
  `proc_assistant/tests/test_spec.py:96-106`).
- No English legal corpus: `proc_legal` stores French and Arabic only, so an English answer quotes the French excerpt.

## Approach

**One language rule per assistant, decided by code.**

- **Briefing.** The reply language is the explicit choice if there is one: `BriefingRequest.language`, an "in
  English" style cue, or a remembered explicit choice, all as today. Otherwise it is the detected language mapped by
  `{fr→fr, ar/arq/ayl→ar, aeb→aeb, en→en}`. **`en` is accepted only when `low_confidence` is false.** When nothing
  applies, the reply is French. fr, ar and aeb keep today's behaviour exactly; the confidence gate applies to English
  only, so short French or Arabic questions do not change. Agent and tool language: `fr→fr`, `en→en`, `ar/aeb→ar`.
- **Legal assistant.** A new `languages.py` detects the question language with the same mapping and the same
  English gate. The reply language is the first of three:
  1. the explicit or remembered choice (`turn.language`, from the cue or the state, as in the briefing);
  2. the confidently detected language;
  3. `AskRequest.language`, the screen's language, which defaults to `fr`.

  `aeb` replies use the Arabic catalogue (`ar`), because the legal assistant has no Tunisian catalogue. This keeps
  "French by default when uncertain" for API callers and gives the screen language as the fallback on the screen.
  `AskRequest.language` stays a fallback rather than an override, because the web always sends it.
- **English amount reading only for English questions.** In `parsing.py`, a `,` followed by exactly three digits is
  a thousands separator **only when the question was confidently detected as English** (`english_amounts=True`).
  French and Arabic readings are unchanged, so a French question writing "350,000" keeps today's reading.

**English text everywhere code writes text.** Every catalogue gets an `en` value. `tools.py` and `labels.py` get a
third branch: `lang_of()` returns `"en"` for `en`. The proc_or recommendation text is the one French text left in an
English reply. It is another module's data, as the Arabic branch already handles it, and it is marked "(text in
French)". The legal excerpt is quoted in its source language (French, else Arabic) with the existing "excerpt in
another language" remark, because no English text of the decree exists.

**Drafting in English.** The briefing spec gets `_PROMPT_EN`, a faithful mirror of `_PROMPT_FR`. The agent gets
English draft rules and redraft feedback, used **only** when `request.language == "en"`. For every other language,
`draft_system()` returns byte-for-byte today's string, so Dalila and the fr/ar briefings are unchanged. ROUTE_RULES,
BIND_RULES, the route descriptions, the tool descriptions and the notes selection prompt stay French. They are
instructions for choosing among options and never reach a user; this is out of scope.

**Grounding unchanged in mechanism.** Grounding stays language-agnostic. Only words are added to the lists in
`lexicon.py`. Adding words can only make the check stricter, which falls back to the code answer, the safe
direction. Words that are also common French words (`plus`, `pair`, `couple`, `once`) are deliberately left out so
French replies are not made stricter. `a` and `an` stay out of COUNT_ARTICLES, for the reason given at
`lexicon.py:67`. The English prompt forbids them instead, and `one` is already caught.

**Glossary** (every English text uses it, for consistency):

| French | English |
| --- | --- |
| marché, AO | tender (AO n → "tender n") |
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

Dates keep the `dd/mm/yyyy` form in English. English amounts in legal sentences are written `350,000.500`: a comma
for thousands, a point for decimals, millimes only when not zero.

### Guarantees, each with the test that fails if it is broken

1. **French stays the default when detection is uncertain.** A low-confidence English or Latin question resolves to
   `fr` on the briefing, and to the screen language on the legal assistant.
   Tests: `proc_assistant/tests/test_languages.py::test_low_confidence_english_falls_back_to_french` and
   `proc_legal_assistant/tests/test_service_english.py::test_uncertain_question_uses_screen_language`.
2. **An explicit choice beats detection.** `BriefingRequest.language`, the "in English" cue and a remembered explicit
   choice win.
   Tests: `test_languages.py::test_override_en_wins` and `test_service_english.py::test_in_english_cue_wins`.
3. **Amount safety holds in English.** A number next to `tnd`, `dt`, `dinar(s)`, `thousand(s)` or `million(s)`, or
   written grouped, is an amount and never a tender, lot, article or days reference. It is never stored in the state.
   Tests: `proc_conversation/tests/test_cues_english.py::test_currency_number_is_amount_never_reference`, and
   `test_english_amount_turn_does_not_change_state` in `test_service_english.py`.
4. **No model-written figure in any language.** Grounding rejects each newly listed English word in a model-written
   segment. Test: `proc_assistant/tests/test_grounding_english.py::test_each_new_word_is_rejected`.
5. **Every code-written text key has fr, ar and en.** One completeness test per catalogue, so a missing key fails:
   `test_briefing_texts_english.py`, `test_labels_english.py`, `proc_legal_assistant/tests/test_models.py::
   test_texts_complete`, `test_legal_texts_english.py::test_every_note_has_english` and
   `agent/tests/test_prompts_english.py::test_default_texts_have_english`.
6. **No French fixed string in an English reply.** The excerpt and the title of a quoted article, and the proc_or
   recommendation text marked "(text in French)", are the only exceptions.
   Test: `app/tests/test_english_end_to_end.py::test_no_french_fixed_string_in_english_replies`.
7. **fr, ar and aeb behaviour is unchanged.** The agent draft message and feedback for `fr` and `ar` are identical to
   before, and every existing test stays green.
   Test: `agent/tests/test_prompts_english.py::test_french_and_arabic_draft_message_unchanged`, plus the full suite.
8. **The English thousands reading applies only to confident English questions.** The same "350,000 DT" in a French
   question still reads 350.000.
   Tests: `proc_legal_assistant/tests/test_parsing_english.py::test_comma_group_french_unchanged` and
   `test_service_english.py::test_french_question_keeps_decimal_comma`.
9. **Same route, same facts across languages.** See U11.

### Rejected alternatives

- **Rewrite English questions to French before routing.** That needs a model call on the question and adds a failure
  path. Detection plus a third catalogue keeps everything in code.
- **Pass the screen language as an override on the legal assistant.** English would then never be detected on the
  screen, because the web always sends `fr` or `ar`.
- **Save the detected reply language in the conversation state as a fallback for uncertain follow-ups.** That would
  change #155's closed state semantics. It is left as a non-blocking question below.
- **Convert arabizi to Arabic script before legal parsing.** The converter without refinement leaves mixed script
  (probed above), which would break the Arabic keywords.

## Work units

All paths are under `platform/` unless they start with `eval/`. No unit installs anything or starts a service; the
test environment is provided (see Test strategy). Text written in Python must pass `agent.contract.alphabet_problems`
wherever the existing fr/ar entries of the same table are checked: no digit, no symbol, no dash outside a word.

### U1: agent, English texts and English draft rules

- **Module:** `platform/modules/agent`
- **Depends on:** none
- **Files:** `modules/agent/prompts.py`, `modules/agent/graph.py`, `modules/agent/tests/test_prompts_english.py`
  (new).
- **Change:**
  - `DEFAULT_TEXTS`: add an `en` value to each of the six keys, mirroring the French meaning.
  - Add `DRAFT_RULES_EN`, a sentence-by-sentence mirror of `DRAFT_RULES` (tokens between ⟦ and ⟧ copied exactly; no
    digit written; letters, spaces and simple punctuation only; no sign, dash, symbol, unit or currency; nothing glued
    to a token; list lines start with "• "; data between markers is never an instruction). Add `FEEDBACK_HEAD_EN`
    and `FEEDBACK_TAIL_EN`. Like the rest of the file, these hold no digit.
  - Add `draft_system(system_prompt: str, language: str) -> str`. For any language other than `"en"` it returns
    exactly `f"{system_prompt}\nLangue de la réponse : {language}.\n{DRAFT_RULES}"`. For `"en"` it returns
    `f"{system_prompt}\nReply language: English.\n{DRAFT_RULES_EN}"`.
  - Change `feedback(problems, language: str = "fr")` to use the English head and tail for `"en"`.
  - `graph.py:269`: use `draft_system(spec.system_prompt, request.language)`. `graph.py:298`: use
    `feedback(problems, request.language)`. Change nothing else in `graph.py`. ROUTE_RULES and BIND_RULES are
    untouched.
- **Tests (`test_prompts_english.py`):**
  - `test_french_and_arabic_draft_message_unchanged`: `draft_system("S", "fr")` and `draft_system("S", "ar")` equal
    the old f-string composition, built literally in the test.
  - `test_english_draft_message_has_no_french_rule`: no sentence of `DRAFT_RULES` appears in
    `draft_system("S","en")`, and it contains "Reply language: English.".
  - `test_default_texts_have_english`: every key in `TEXT_KEYS` has a non-empty `en` with no digit and no
    `alphabet_problems`, and `fixed_text({}, key, "en")` returns the English value.
  - `test_feedback_english`: the head and tail are English and the problem kinds are preserved.
- **Done when:** `cd platform && pytest modules/agent -q` is green.

### U2: proc_conversation, `en` language and English cue words

- **Module:** `platform/modules/proc_conversation`
- **Depends on:** none
- **Files:** `modules/proc_conversation/contract.py`, `modules/proc_conversation/cues.py`,
  `modules/proc_conversation/tests/test_cues_english.py` (new), `modules/proc_conversation/tests/test_contract.py`
  (only if it asserts the exact `LanguageRef` values: extend that assertion with `en`, nothing else).
- **Change:**
  - `contract.py:21`: `LanguageRef = Literal["fr","ar","aeb","en"]`.
  - `cues.py`, additions only (none removed):
    - TENDER_ANAPHORA: "the same tender", "same tender", "this tender", "that tender", "this call for tenders",
      "this lot", "that lot".
    - ARTICLE_ANAPHORA: "this article", "that article", "the same article".
    - `_CORRECTION_START`: add `(?:no|sorry)` with `_NOT_ALNUM_AFTER`. `no` must not count when it is followed by an
      optional `.` and a digit, so "No. 12" is a number word, not a correction.
    - `_CORRECTION_ANYWHERE`: "i meant", "i mean", "i was talking about", "not that one", "rather".
    - `_CONTINUATION_START`: `and`, `also`, `then`, `what\s+about`, `how\s+about`.
    - `_LANGUAGES`: append `("en", ("in english", "en anglais", "بالإنجليزية", "بالانجليزية", "bel anglais",
      "bel ingliz"))`.
    - `_NUMBER_WORD`: add `number`.
    - `_TENDER_KEYWORD`: add `tenders?` and `calls?\s+for\s+tenders?` (Latin branch).
    - `_AMOUNT_WORDS`: add `thousands?`.
    - `_DAYS_AFTER`: add `(?:calendar\s+|working\s+|business\s+)?days?`.
- **Tests (`test_cues_english.py`):**
  - `test_currency_number_is_amount_never_reference`, parametrized: "tender 5000 dinars", "the tender 5,000 TND",
    "TND 12", "350 thousand dinars" and "tender 12 for 5000 TND". Each gives `has_amount` true, and no amount value
    appears in `tenders`, `lot`, `days` or `articles`. The last one also gives `tenders == [12]`.
  - References: "tender 12" gives `tenders == [12]`; "tender 12/2" gives tender 12, lot 2; "article 50" gives
    article key 50; "15 days" and "15 working days" give `days == 15`.
  - Cues:
    - "No, I meant tender 14" gives a correction and `tenders == [14]`;
    - "No. 12 is late" gives no correction;
    - "the same tender" and "this article" give the anaphora flags;
    - "and tender 14?" and "what about lot 3" give continuation;
    - "answer in English" gives `language == "en"`;
    - "in English … en français" gives `fr` (the last match wins).
  - Every existing `test_cues.py` and `test_resolution.py` test stays green.
- **Done when:** `cd platform && pytest modules/proc_conversation -q -m "not redis"` is green.

### U3: grounding, English word lists

- **Module:** `platform/modules/proc_assistant` (word lists only)
- **Depends on:** none
- **Files:** `modules/proc_assistant/lexicon.py`, `modules/proc_assistant/tests/test_grounding_english.py` (new).
- **Change:** add words only, change nothing else.
  - `NUMBER_WORDS_EN`: zero fourth fifth sixth seventh eighth ninth tenth fourths fifths quarter quarters thrice.
  - `VAGUE_QUANTIFIERS`: some both numerous multiple various.
  - `VAGUE_BIGRAMS`: "a few", "a lot", "a number", "the majority", "the bulk".
  - `COUNTED_NOUNS`: contract contracts committee committees deadline deadlines reminder reminders offer offers item
    items procedure procedures.
  - `COUNT_ADJACENT`: another additional remaining sole.
  - `UNIT_WORDS` (first `_words` block): working business calendar fortnight fortnights semester semesters.
  - `MEASURED_WORDS`: observed actual actually real verified proven simulated.
  - `CONFIRMED_WORDS`: confirmed.
- **Tests (`test_grounding_english.py`)**, through `grounding.grounding_problems` and `numerals.word_problems`, the
  public functions the existing tests use:
  - `test_each_new_word_is_rejected`, parametrized over every added word, in an English model-written segment
    between two fact displays. Assert the expected problem kind (number word, vague quantity, count article,
    measured claim). "confirmed" counts only within six words of "risk".
  - `test_clean_english_sentence_passes`: "The tenders below need attention." next to a fact display gives no
    problem.
  - `test_french_regression`: three existing French clean sentences still pass.
- **Done when:** `cd platform && pytest modules/proc_assistant/tests/test_grounding_english.py
  modules/proc_assistant/tests/test_grounding.py modules/proc_assistant/tests/test_grounding_allow.py
  modules/proc_assistant/tests/test_numerals.py -q` is green.

### U4: language detection, English domain cue words

- **Module:** `platform/modules/language`
- **Depends on:** none
- **Files:** `modules/language/lexicon.py`, `modules/language/tests/test_english_domain_cues.py` (new).
- **Change:** add procurement words that are English and not French to the English cue list registered at
  `lexicon.py:~97`: tender tenders meant deadline deadlines expire expires expiry status risk show. Use the
  existing weight scheme. Give `meant` and `tender` weight 2 only if the test sentences below need it to clear
  `CONFIDENT_AT`. Touch no other language's list.
- **Tests (`test_english_domain_cues.py`):** "No, I meant tender 14", "Show the status of tender 12" and "Which
  tenders expire this month?" detect `en` with `low_confidence` false (`use_model=False`). "Quels marchés sont à
  risque ?" still detects `fr`. The existing `test_accuracy.py` and `test_labelled_sentences.py` stay green.
- **Done when:** `cd platform && pytest modules/language -q` is green.

### U5: evaluation, English Rassed items and the English line

- **Module:** `platform/app/evaluation`, `eval/`
- **Depends on:** none
- **Files:** `eval/rassed/legal_citation/en.yaml` (new), `platform/app/evaluation/models.py`,
  `platform/app/evaluation/tests/test_eval_committed_sets.py`, `eval/README.md`.
- **Change:**
  - `models.py:197`: `LegalItem.language: Literal["fr","ar","en"]`.
  - `en.yaml`: `set_id: rassed.legal_citation.en`, the same target block as `fr.yaml`, and 12 items mirroring the 12
    French items one for one. Each has an English question, `language: en` and an id `en.legal.<same suffix>`, with
    the same `expect`, `expected_text_id`, `expected_article`, `expected_version: null`,
    `expectation_status: to_confirm`, `source_path` and `source_ref`. No AFI data, no digit run of 8 or more, no
    email or phone (the loader refuses them).
  - `test_eval_committed_sets.py`: 23 sets, 198 items and 23 files; legal sets `[("ar",12),("en",12),("fr",12)]`;
    `checked == 30`. Add `test_rassed_english_line_printed`: `main([])` output holds a `rassed | legal_citation | en`
    row and an `en` row in the per-language table.
  - `eval/README.md`: update the counts (23 files, 198 items, `legal_citation/{fr,ar,en}.yaml`), in French. Add one
    sentence saying the legal_citation lines, English included, come from the self-test scorer, as before.
- **Done when:** `cd platform && pytest app/evaluation -q` is green and `python -m app.evaluation` prints the
  English line.

### U6: briefing labels and tool lines in English

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** none
- **Files:** `modules/proc_assistant/labels.py`, `modules/proc_assistant/tools.py`,
  `modules/proc_assistant/tests/test_labels_english.py` (new), `modules/proc_assistant/tests/test_tools_english.py`
  (new). Do **not** edit `tests/test_tools.py`; #146 rewrites it.
- **Change:**
  - `labels.py`: `Lang = Literal["fr","ar","en"]`, `LANGUAGES = ("fr","ar","en")`. `lang_of()` returns `"ar"` for
    ar/aeb, `"en"` for en, `"fr"` otherwise. Add `en` to every table, using the glossary: RULE_KIND "legal rule",
    "contractual rule", "internal rule", "recommendation"; SIMULATED_WORD "simulated"; TO_CONFIRM "to be
    confirmed". `localise_risk()` rewrites `(simulé)` to `(simulated)` and `(constaté)` to `(observed)` for `en`.
    `lot_label()` gives "tender n, lot k" for `en`. `covered_literals()` keeps passing.
  - `tools.py`: in every function that branches on `lang_of(language) == "ar"`, add an `en` branch with the English
    twin of the French string. Add `_plural_en(k, one, many)` (singular only for 1). Add `RECOMMENDATION["en"] =
    "Recommendation (to be confirmed, text in French): "`. Change no French or Arabic string and no logic. The diff
    adds branches only.
- **Tests:**
  - `test_labels_english.py`: every table has a non-empty `en` for every key; `lang_of("en") == "en"` and
    `lang_of("aeb") == "ar"`; `localise_risk` for `en` with both suffixes.
  - `test_tools_english.py`: every output function (lots_at_risk, tender_status, the save outputs,
    commission_schedule, what_if_evaluation, current_alerts, open_portfolio), called with `language="en"` on the
    synthetic dataset of `platform/conftest.py`, returns lines that hold no French fragment from a
    `FRENCH_TOOL_FRAGMENTS` tuple. The tuple lists every French inline fragment of `tools.py`, extracted by the
    implementer. Also, the numbers and dates in those lines equal the ones in the French output for the same call:
    compare the multiset of digit runs. `_plural_en` boundaries are 0, 1 and 2.
- **Done when:** `cd platform && pytest modules/proc_assistant -q` is green.

### U7: briefing language resolution, English texts and the English prompt

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U1 (English agent texts and draft rules), U2 (`LanguageRef` accepts `en`, used by `memory.py`
  through `Named`), U6 (`lang_of("en")`)
- **Files:** `modules/proc_assistant/languages.py`, `modules/proc_assistant/briefing.py`,
  `modules/proc_assistant/code_answer.py`, `modules/proc_assistant/memory.py`,
  `modules/proc_assistant/contract.py`, `modules/proc_assistant/tests/test_languages.py`,
  `modules/proc_assistant/tests/test_spec.py`, `modules/proc_assistant/tests/test_code_answer.py`,
  `modules/proc_assistant/tests/test_briefing_texts_english.py` (new). Do **not** edit `service.py` or
  `tests/test_service.py`; #147 edits them.
- **Change:**
  - `contract.py:22`: `ReplyLanguage = Literal["fr","ar","aeb","en"]`.
  - `languages.py`: add `"en": "en"` to the map, but take `en` only when `not detection.low_confidence`; otherwise
    the reply is `fr`. `Resolved.agent_language: Literal["fr","ar","en"]`. `_agent_language`: fr→fr, en→en,
    ar/aeb→ar. Arabizi handling is unchanged.
  - `memory.py:40-41` `_agent_language`: same rule (None→fr). `NUMBER_UNCLEAR["en"]`.
  - `briefing.py`: add `en` to TEXTS, TOPIC_QUESTIONS, `_LINE_LABELS`, REMINDER_HELP, DRAFT_FAILED and OUT_OF_SCOPE.
    Add `_PROMPT_EN`, mirroring `_PROMPT_FR` sentence by sentence: tokens only, each placed once; never write a
    number, a count, a unit or a quantity in words; never write "a", "an" or "one" before a counted thing; never
    write words like several, all, none, each, some or many; never a word between two tokens; counts are in the
    summary token; risks are simulated, never measured or observed; you prepare, a person decides. `_system_prompt`
    branches explicitly: fr, ar, en, then aeb (Tunisian). An unknown value raises `ValueError` rather than falling to
    Tunisian. Route descriptions and tool descriptions stay French.
  - `code_answer.py`: `TEXTS[...]["en"]` for all five keys. `draft_prepared` says "draft to be validated".
  - `test_languages.py`: replace `test_english_falls_back_to_french` with `test_english_question_replies_in_english`
    (the three Done-when questions give reply `en`, agent `en`) and
    `test_low_confidence_english_falls_back_to_french` (monkeypatch `language.detect` to return `en` with
    `low_confidence=True`; expect `fr`). Add `test_override_en_wins` (a French question with override `en` gives
    `en`). Add `en` to the override parametrize at `:59` as `("en","en")`.
  - `test_spec.py`: include `en` in `LANGUAGES`. The completeness tests at `:96-106` require `{"fr","ar","en"}`.
    `test_prompt_follows_the_language_…` (`:108-112`) asserts `en` gets `_PROMPT_EN` and `aeb` still gets the
    Tunisian prompt.
  - `test_code_answer.py`: the language set includes `en`. Add the English "draft to be validated" assertion next to
    the French one at `:25`.
  - `test_briefing_texts_english.py`:
    - every `en` text of TEXTS, OUT_OF_SCOPE, REMINDER_HELP, DRAFT_FAILED, NUMBER_UNCLEAR and `code_answer.TEXTS`
      passes `grounding.grounding_problems(text, [])` with no problem and `alphabet_problems` with none;
    - `build_spec("en")` succeeds;
    - `build_spec("xx")` raises.
- **Done when:** `cd platform && pytest modules/proc_assistant -q` is green.

### U8: legal catalogue in English

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** none
- **Files:** `modules/proc_legal_assistant/texts.py`, `modules/proc_legal_assistant/notes.py`,
  `modules/proc_legal_assistant/models.py`, `modules/proc_legal_assistant/tests/test_models.py`,
  `modules/proc_legal_assistant/tests/test_legal_texts_english.py` (new).
- **Change:**
  - `texts.py`: `LANGS = ("fr","ar","en")`. Add `en` to every TEXTS key, using the glossary and keeping exactly the
    placeholders listed in `FIELDS`. Currency is "TND" inside templates. The memory keys (`needs_number_unclear`,
    `needs_target_missing`, `needs_amount_missing`, `remark_nature_from_conversation`) are included.
    `remark_excerpt_other_language["en"]` says the excerpt is quoted in the language of the official text, because
    the decree has no English version.
  - `fmt_amount(value, lang)`: for `en`, a comma groups thousands and a point marks decimals; millimes are shown only
    when not zero, as in French. fr and ar output is unchanged.
  - `notes.py`: `NOTES[*].text["en"]` and `NONE_TEXT["en"]`. `SYSTEM_PROMPT`, `NONE_DESCRIPTION` and `description_fr`
    stay as they are (model-facing).
  - `models.py`: `AskRequest.language: Literal["fr","ar","en"] = "fr"`, with the comment "the screen's language,
    used when the question's language is uncertain". `AssistantAnswer.language: Literal["fr","ar","en"]`.
    `Citation.language` is unchanged (the excerpt's language).
- **Tests:**
  - `test_models.py::test_texts_complete` requires `set(by_lang) == {"fr","ar","en"}`. Keep the Arabic-character
    check for `ar`. Add: the English value holds no Arabic character, and its placeholders are a subset of
    `FIELDS[key]`.
  - `test_legal_texts_english.py`:
    - `test_every_note_has_english` (NOTES and NONE_TEXT);
    - `test_fmt_amount_english`: 999 → "999"; 1000 → "1,000"; 350000 → "350,000"; 350000.5 → "350,000.500";
      0.5 → "0.500"; and fr unchanged for the same values;
    - `test_english_texts_hold_no_french_fixed_word`: no `en` value contains the French fragments "DT ", " jours",
      "toutes taxes", "à confirmer", "marché" or "commission de".
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -q` is green.

### U9: legal parsing in English

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** none
- **Files:** `modules/proc_legal_assistant/parsing.py`, `modules/proc_legal_assistant/nature.py`,
  `modules/proc_legal_assistant/tests/test_parsing_english.py` (new).
- **Change:**
  - `parsing.py`:
    - `_TENDER`: add `tenders?` and `calls? for tenders?`. `_NUMBER_WORD`: add `number`. `_ARTICLE` already accepts
      `article` and `art.`; add nothing. `_MARK_BEFORE`: add `dinars?` so it mirrors `_MARK_AFTER`.
    - `parse(question, normalize_article_key, *, english_amounts: bool = False)`. With `english_amounts=True`, a
      single `,` followed by exactly three digits is a thousands separator ("350,000" gives 350000). Any other `,`
      tail is `amount_ambiguous`. A `.` tail keeps today's rule: three digits are ambiguous, one or two are a
      decimal, more than three is `amount_too_precise`. The multi-group rule is unchanged. With the default `False`,
      behaviour is byte-identical to today.
  - `nature.py`, English words added to the existing lists:
    - works: `works`;
    - supplies: `supplies`, `supply`, `goods`;
    - services: `services` (plural only, as French excludes bare "service");
    - studies: `studies`, `study`, `consultancy`, `consulting`;
    - IT: `computer`, `software`, `telecom\w*`, `information technology`, `ict` (never bare `it`);
    - non-IT: `non[- ]it`, `non[- ]computer`.
- **Tests (`test_parsing_english.py`):**
  - English amounts: "What procedure applies to a 350,000 TND works contract?" with `english_amounts=True` gives
    amount 350000 and nature works. Also: "1,350,000 TND" gives 1350000; "350,000.500 TND" gives 350000.5;
    "350,5 TND" is ambiguous; "350.000 TND" is ambiguous; "TND 350,000" gives 350000.
  - `test_comma_group_french_unchanged`: "350,000 DT" without the flag gives 350.000.
  - References: "tender 12" gives tender 12; "tender number 12 lot 2" gives 12.2; "article 50" and "art. 50 bis" give
    their article keys; "tender 12 for 5000 TND" gives tender 12 and amount 5000.
  - Natures: "supply of computer equipment" gives supplies, IT. "non-IT supplies" gives not IT. "Does it apply?"
    gives no IT signal.
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -q` is green.

### U10: legal language resolution and wiring

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U1 (agent `en` fixed replies for notes), U2 (`LanguageRef` with `en` and the English cues), U8
  (catalogue), U9 (`english_amounts`)
- **Files:** `modules/proc_legal_assistant/languages.py` (new), `modules/proc_legal_assistant/service.py`,
  `modules/proc_legal_assistant/facts.py`, `modules/proc_legal_assistant/memory.py`,
  `modules/proc_legal_assistant/tests/test_service_english.py` (new), `modules/proc_legal_assistant/README.md`.
- **Change:**
  - `languages.py`: `question_language(question: str) -> Literal["fr","ar","aeb","en"] | None`. It calls
    `modules.language.contract.detect(question, level="confidential", use_model=False)` and maps fr→fr,
    ar/arq/ayl→ar, aeb→aeb, and en→en only when `low_confidence` is false. Anything else, or an exception (logged by
    type name only), gives None. `reply_language(chosen, detected, screen) -> Literal["fr","ar","en"]` returns the
    first non-None of (chosen, detected, screen), with `aeb` mapped to `ar`. The import goes through
    `modules.language.contract` only.
  - `memory.py`:
    - `_named()` sets `language=cues.language`.
    - `LegalTurn` exposes `language: LanguageRef | None`, which is `res.references.language` when references exist.
      On the stateless path (`owner_id=None`) it is `conversation.read_cues(question).language`.
    - The saved state keeps the explicit language only, as in the briefing.
  - `service.py`:
    1. `detected = languages.question_language(request.question)`.
    2. `parsed = parse(request.question, ports.normalize_article_key, english_amounts=(detected == "en"))`.
    3. `turn = memory.open_turn(...)`.
    4. `lang = languages.reply_language(turn.language, detected, request.language)`.

    Every answer uses `lang`, including all `_needs(...)` calls (change `_needs(request, reason)` to take `lang`) and
    the early `turn.ask_reason` return.
  - `facts.py`:
    - `_excerpt`: for `en`, the source order is fr then ar, and when an excerpt is shown the
      `remark_excerpt_other_language` remark is always added.
    - `search_facts`: pass `language="fr" if lang == "en" else lang` to `ports.search`.
    - Every other `"ar" if lang == "fr" else "fr"` pattern gets an explicit `en` case.
  - `README.md` (French): one paragraph on the reply-language rule.
- **Tests (`test_service_english.py`)**, with the existing `default_ports()`, `Runner` and `ForbiddenRunner`
  pattern of `test_service.py`, and fake ports returning an article lookup with a version:
  - `test_english_procedure_question`: "What procedure applies to a 350,000 TND works contract?" gives language `en`,
    section procedure, and a citation with article and version. The sentences are the English templates, with
    "350,000" and "TND".
  - `test_english_article_question`: "What does article 50 say?" gives `en`, section article, citation article 50
    with its version, the French excerpt, and the other-language remark.
  - `test_uncertain_question_uses_screen_language`: patch detection to low confidence; `language="ar"` gives `ar`.
  - `test_in_english_cue_wins`: a French question ending "in English" gives `en`.
  - `test_french_question_keeps_decimal_comma`: "procédure pour un marché de travaux de 350,000 DT" keeps today's
    reading. Whatever the French suite expects for this case today stays expected.
  - `test_english_amount_turn_does_not_change_state`: with an owner, "tender 5000 dinars" leaves the conversation
    state as it was.
  - `test_needs_input_in_english`: "What procedure applies to a works contract?" gives `needs_input` with the English
    `needs_amount_missing` prompt.
  - `test_aeb_question_gets_arabic_catalogue`: a Tunisian Arabic-script article question gives answer language `ar`.
- **Done when:** `cd platform && pytest modules/proc_legal_assistant -q` is green.

### U11: cross-language end to end and the French-leak scan

- **Module:** `platform/app/tests`
- **Depends on:** U1, U2, U3, U4, U6, U7, U8, U9, U10
- **Files:** `platform/app/tests/test_english_end_to_end.py` (new). Reuse the fixtures and helpers of
  `app/tests/test_briefing_end_to_end.py` (`harness`, `scripted`, `ask`, `RecordingAdapter`) and
  `app/tests/test_assistant_end_to_end.py` by importing them, not by copying them. If importing a fixture is not
  possible, redefine only that fixture in the new file.
- **Change:** tests only.
  - `test_briefing_same_route_same_facts`, parametrized over two questions ("which tenders are at risk", "the status
    of tender 12") in five forms: French, Arabic, Tunisian in Arabic script, arabizi, English. The router is scripted
    to the same route letter. Assert, across the five:
    - `reply.route` is equal;
    - the tool calls' non-context arguments are equal;
    - the number of tool facts is equal;
    - the multiset of digit runs in the fact displays is equal;
    - `reply.language` is fr, ar, aeb, aeb and en respectively;
    - the draft system message for English contains "Reply language: English." and the `_PROMPT_EN` first sentence.

    State in the test docstring that the route choice itself is the model's, and this test proves the code
    around it.
  - `test_legal_same_facts`: "What does article 50 say?" in fr, ar, Tunisian Arabic script and en, and the
    350,000 works procedure question in fr (written "350 000 DT"), ar and en. Assert equal sections, citation
    (text id, article, version) tuples, sentence label and flag sequences, and per-language answer language.
  - `test_done_when_questions_in_english`: the three questions of the issue are answered in English, and both legal
    answers carry an article and a version.
  - `test_no_french_fixed_string_in_english_replies`: collect the English replies of this file. These are the
    briefing at-risk, tender status, needs_input, out_of_scope, reminder_help and no-model answers, and the legal
    procedure, article and needs_input answers. Scan the user-facing text: briefing `reply.text`; legal `sentences[].
    text`, `notes[].text`, `prompt` and the conflict captions. Citation excerpts and titles are not scanned. The
    French fixed strings are every `fr` value of the briefing catalogues, `code_answer.TEXTS`, NUMBER_UNCLEAR, the
    `labels.py` tables, agent DEFAULT_TEXTS, legal NOTES, and legal TEXTS split at `{placeholders}`. Only fragments
    of 6 or more characters that differ from the English value of the same key are kept. U6's
    `FRENCH_TOOL_FRAGMENTS` is added to them. Before scanning a briefing reply, the text after the English
    recommendation marker is removed.
- **Done when:** `cd platform && pytest app/tests/test_english_end_to_end.py -q` is green, and so is the full
  `pytest -q`.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4, U5, U6, U8, U9 | No dependency. Different modules, or disjoint files in one module: U3 is `lexicon.py` plus its own test, U6 is `labels.py`/`tools.py` plus two new tests, U8 is `texts.py`/`notes.py`/`models.py`/`test_models.py` plus a new test, U9 is `parsing.py`/`nature.py` plus a new test |
| 2 | U7, U10 | U7 needs U1, U2 and U6; U10 needs U1, U2, U8 and U9. No shared file: U7 is in `proc_assistant`, U10 in `proc_legal_assistant` |
| 3 | U11 | Needs every unit |

## Test strategy

- **Three points of truth.** The rulings and this plan state the behaviour. The tests named per unit assert that
  behaviour on observable outputs: reply language, sections, citations, facts' digit runs, cue flags and parsed
  amounts. The code is checked against both.
- **Commands**, from `platform/`, with the dispatching session's environment:
  - `DATABASE_URL=postgresql+psycopg://afi:afi@localhost:5471/mvp157 REDIS_URL=redis://localhost:6401/2`;
  - the venv in `$HOME/.cache/afi-venvs/issue-157-english-questions-answered-english`;
  - `lint-imports`, `pytest -q`, and `python -m app.evaluation`.
- **No live model.** The briefing uses the scripted `FakeAdapter`; the legal assistant uses `Runner`,
  `ForbiddenRunner` or no runner (notes unavailable). Detection runs with `use_model=False`.
- **No AFI data.** Everything runs on the synthetic dataset that `platform/conftest.py` writes. No test is skipped
  for missing AFI files.
- **Not deterministic:** whether the local router model picks the right route for an English question. U11 proves
  that everything code decides is identical. The route accuracy of the real model is for manual QA (Verification 2).

## Edge cases

- A short English follow-up with low confidence ("and tender 14?") in a conversation with no explicit language
  replies in French. This is the ruling's default. See the non-blocking question.
- "No. 12" at the start of a question is a number word, not a correction (U2).
- "tender 12 for 5000 TND": the tender is a reference and 5000 an amount, never stored (U2, U9).
- "350,000" in a French question keeps today's millime reading. In an English question it is 350000 (U9, G8).
- "350.000 TND" in English is ambiguous and the assistant asks, as in French.
- An English question about an article whose French text is missing quotes the Arabic one, with the remark (U10).
- An `aeb` reply on the legal assistant uses the Arabic catalogue (U10).
- `de`, `tr` or an unknown detected language falls to French on the briefing and to the screen language on the
  legal assistant.
- `_system_prompt` with an unknown value raises instead of silently giving the Tunisian prompt (U7).
- An English text that failed the alphabet check would make the agent fall back to French (`graph.py:89`). U1 and U7
  test every English text against `alphabet_problems`.

## Project rules

- **Numbers from code.** Unchanged and extended. The model writes words around tokens. Grounding rejects any figure
  or number word in English as in French (U3), the English prompt forbids them (U7), and amounts are parsed by code
  (U9).
- **Humans decide.** Not touched. Reminder drafts stay drafts; the English `draft_prepared` says "draft to be
  validated".
- **Data protection.** Detection runs with `use_model=False` and `level="confidential"`. No new model call; the
  existing calls still go through `inference` by task name (`proc.briefing_route`, etc.). Logs carry exception type
  names only.
- **Citations.** English legal answers keep the article, the version (or "version to be confirmed") and the label id.
  The excerpt is quoted in its source language with a remark.
- **Languages.** English is added. French and Arabic are unchanged, and Arabic stays right to left on the screen,
  which is driven by the UI locale.
- **Module boundaries.** The new imports are `proc_legal_assistant → modules.language.contract` and the existing
  `proc_legal_assistant → modules.proc_conversation.contract`. `lint-imports` must stay green.
- **No issue numbers in code or comments.**

## Interaction surface

- **`BriefingReply.language` / `BriefingRequest.language`** gain `en`. Consumers: `proc_assistant/adapters/http.py`
  only. No `web/`, `widget/` or `mobile/` consumer on this base (grep for `assistant/briefing` and `BriefingReply`).
  #160, on another branch, adds a DG briefing web screen; if it types the reply language as fr/ar/aeb, it must
  accept `en` when the two meet.
- **`AskRequest.language` / `AssistantAnswer.language`** gain `en`. The web legal screen sends the locale (`fr` or
  `ar`), which stays valid. `web/lib/assistant.ts:149-165` `isAnswer` does not check `language`, so an `en` answer
  renders. The TypeScript type `Language = "fr" | "ar"` (`web/lib/assistant.ts:27`) becomes inexact; that is a
  follow-up. Citation language is unchanged.
- **`LanguageRef`** gains `en`, which is stored in the conversation state as JSON. No migration constrains it, and
  old states still validate.
- **Agent module:** the change is additive. fr/ar draft messages are byte-identical (G7). Callers are the briefing,
  the legal notes selection and any other `agent.run` caller; none sends `en` today.
- **Evaluation:** one new set; the counts are updated in the test and in the README.
- **Parallel work, file conflicts to expect:**
  - **#147** moves `proc_assistant/{grounding,numerals,lexicon}.py` and their tests to `modules/grounding` and edits
    `proc_assistant/service.py:11`. This plan touches `lexicon.py` (word lists only, U3) and adds
    `tests/test_grounding_english.py`, which imports `modules.proc_assistant.{grounding,numerals}`. Whichever lands
    second re-applies the U3 word additions in `modules/grounding/lexicon.py` (git rename detection usually carries
    them) and moves the new test file and its imports to `modules/grounding`. This plan does not touch `service.py`
    or `test_service.py`.
  - **#146** edits `proc_assistant/tools.py` and `tests/test_tools.py`. U6 adds `en` branches to `tools.py`, which
    will conflict textually. U6 adds only branches and new test files, and never edits `test_tools.py`. Whoever
    lands second resolves `tools.py` by keeping #146's logic and adding the `en` branches to it. If #146 merges into
    this base first, U6 is built on top of it.
  - **#159** (planned, also on #155) adds an `execution_status` briefing route with additions to `proc_assistant`
    `tools.py` and texts. **Keys this plan adds:** an `en` value under every existing key of `briefing.TEXTS`,
    TOPIC_QUESTIONS, `_LINE_LABELS`, REMINDER_HELP, DRAFT_FAILED, OUT_OF_SCOPE, `code_answer.TEXTS`, NUMBER_UNCLEAR
    and every `labels.py` table. No new top-level key is added. U7 and U6 make the completeness tests require `en`,
    so a route that #159 adds must carry `en` texts when the two meet.
- **Roles, events, jobs, schema:** none. No new route, table, event or job.

## Risks and open questions

- No `BLOCKING` question.
- **Decision (non-blocking, default applied): arabizi on the legal assistant.** The legal assistant has never parsed
  arabizi (no Latin Tunisian keywords in `parsing.py`), and the converter without refinement leaves mixed script.
  Done-when 1 is delivered in full on the briefing (five forms) and on the legal assistant for French, Arabic,
  Tunisian in Arabic script and English. An arabizi question to the legal assistant gets the Arabic catalogue, but
  its references are not parsed. Default: a follow-up issue for arabizi legal parsing, kept out of this plan. The
  decision-maker may instead add it here as one more unit (in `parsing.py` and `nature.py`, after U9).
- **Non-blocking: the language of uncertain follow-ups.** #155 stores only an explicit language in the state, so a
  short low-confidence English follow-up replies in French unless the person chose English explicitly. Making the
  last reply language the fallback would change #155's state schema. Default: unchanged.
- **Non-blocking: the English evaluation line is a self-test line,** like the fr and ar lines of `legal_citation`
  today, because no product adapter scores that task. A real adapter that calls the legal assistant offline would be
  a separate ops issue.
- **Non-blocking: the web legal screen** has no English UI locale, and its TypeScript `Language` type stays fr/ar.
  The answer renders because the validator ignores the language. Follow-up.
- **Open blocker issues:** #155 is open and is this plan's base. This plan assumes its `proc_conversation` contract
  as committed at `4b0ef73` (`read_cues`, `resolve`, `Named.language`, `ConversationState.language`).

## Verification

1. Quality gates, from `platform/`: `lint-imports`, `pytest -q`, and `python -m app.evaluation`, which shows the
   `rassed | legal_citation | en` row and the `en` language row.
2. The real path, with `docker compose up` and a local model:
   - `POST /assistant/briefing` with `{"question": "Which tenders are at risk?"}` returns `language: "en"` and
     English lines;
   - `POST /assistant/ask` with `{"question": "What does article 50 say?", "language": "fr"}` returns
     `language: "en"`, citation article 50 with its version, the French excerpt, and the remark;
   - the same question in French returns French;
   - on the legal screen, typing the English question shows the English answer.
3. Regression signals after merge: a French or Arabic reply that changes; any reply with `language: "en"` that holds
   a French fixed string; a grounding problem count rising on French replies.

## Out of scope

- English UI locale for `web/` (next-intl), and widening the web TypeScript `Language` type.
- English route descriptions, tool descriptions, ROUTE_RULES, BIND_RULES and the legal notes selection prompt
  (model-facing choices, never shown).
- English HTTP error details in the adapters (403/404/409).
- Arabizi parsing on the legal assistant (see the decision above).
- Written-out multipliers in legal amounts ("350 thousand dinars" as an amount value), which are not parsed in any
  language today. The cue lexicon still treats them as an amount, which is the safety rule.
- An English legal corpus, and English ordinals in article keys ("first article").
- A product adapter for `legal_citation` in the evaluation.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before anything is built.
