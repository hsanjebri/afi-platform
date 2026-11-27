# Language module: detection, Arabizi conversion, reply rewriting

- **Issue:** #9
- **Status:** Approved for build after audit round 2 (last round). Rulings recorded in the Design review.
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/language` (built). Under `platform/modules/inference`, only three task lines appended to `registry.yaml` and one assertion in each of two tests (see U3). `README.md` (two status lines).
- **Plan item:** S1-08 · phase 1 · wave 1
- **Base:** `origin/main` at f5fa918
- **Date:** 2026-11-27

## Context

Visitors write to Dalila, and staff to Rassed, in eight languages. The decision-maker named them: Tunisian (in
Arabic script and in Arabizi, i.e. Latin script with digits used as letters), Algerian, Libyan, standard Arabic,
French, English, German and Turkish. The assistant must know which language and script a message is in, turn
Tunisian Arabizi into Arabic script, and answer in the visitor's own language and script. Today the `language`
module is a stub covering three languages, and every function raises `NotImplementedError`.

The project's rule is "facts come from code, choices from decision models, words from the LLM". This plan applies
it directly:

- Detection and the Arabizi baseline are deterministic code.
- A decision model is asked only when the code is not confident, and it chooses only among the language codes the
  code allows.
- A reply is rewritten by a model, then accepted only if code finds every number (with its sign, separators and
  unit), date, identifier, URL and e-mail unchanged, and finds the text in the requested language.

With no model available, every function still answers from code, flagged. Where code is unsure, it fails safe: a
token that might be an identifier is protected, an ambiguous number keeps its exact separator, and a mixed
sentence without enough evidence is marked low confidence.

The issue's "Done when" points at evaluation thresholds from an unmerged set (pull request #102), and that set has
no language-detection task. This issue therefore delivers four things:

- the module;
- its own invented labelled sentences;
- a code-path accuracy measured on those sentences and asserted against thresholds proposed here and marked
  `to_confirm`;
- a documented entry point (`evaluate_detection`) for the evaluation command to call later.

The repository is public, so every test sentence is invented.

## Current state

- `platform/modules/language/contract.py:15`: `LanguageCode = Literal["fr", "ar", "en"]`. The rest of the file:
  - `:18-20`: `Detection(language, confidence)`;
  - `:23-26`: `Translation`;
  - `:29-44`: `detect`, `normalize_arabic` and `translate` delegate to `service`;
  - `:11`: `SCHEMA = None`;
  - `:12`: `PLANNED`;
  - `:47-48`: `health()` returns `stub_health`.
- `platform/modules/language/service.py:5-17`: every function raises `NotImplementedError`.
- `platform/modules/language/tests/test_contract.py`: it asserts `status == "stub"`, and `detect("bonjour")`
  raising. Both are rewritten by U1.
- `platform/modules/language/migrations/language_0001_schema.py`: creates the empty schema.
  `kernel/tests/test_migrations_all.py` expects only `alembic_version` per owner, and this plan adds no table.
- `platform/modules/inference/contract.py`:
  - `:97`: `Message.level: DataLevel | None = None  # None = unlabelled = confidential`;
  - `:110-125`: `DecideRequest(task, messages, options 2..26 non-blank unique, options_level)`;
  - `:194-216`: `Decision.choice` is the option string, with `probabilities` keyed by option that sum to 1;
  - `:270-297`: `InferenceError`, `UnknownTask`, `NoModelAvailable`, `OperationMismatch`, `PolicyBlocked`;
  - `:300-327`: `generate` and `decide`.
- `platform/modules/inference/registry.yaml:26-30`: tasks `proc.legal_qa`, `proc.summarise`, `dalila.route` and
  `proc.embed`. `lunaroute.chat` has clearance `internal` and `decide_mode: logprobs`. `ollama.chat` has clearance
  `confidential` and `decide_mode: verbalized`.
- `platform/modules/inference/tests/test_registry.py:17` asserts the exact shipped task set
  `{"proc.legal_qa", "proc.summarise", "dalila.route", "proc.embed"}`.
  `platform/modules/inference/tests/test_runtime.py:112` asserts `info["tasks"] == 4 and info["models"] == 3`.
  Appending tasks breaks both. Both auditors reproduced the failure.
- `platform/modules/inference/runtime.py:91-104`: the default runtime is built once per process. `:108`:
  `use_runtime`. `:144`: `reset_runtime`.
- `platform/kernel/config.py`:
  - `:203-204`: `get_settings()` is `@lru_cache`d;
  - `:73`: env prefix `INFERENCE_`;
  - `:77`: `registry_file`;
  - `:82`: `allow_fake`;
  - `:84`: `cache_enabled`;
  - `:89`: `meter`;
  - `:97`: `live_call_s = 60`.
- `platform/modules/inference/registry.py:175-176`: a `fake` model is refused unless `allow_fake` is on.
  `platform/modules/inference/adapters/fake.py:42`: `FakeAdapter(script)` is scriptable only by constructing it,
  inside `runtime.build_runtime`.
- `platform/kernel/data_levels.py`: `:18` `effective_level`, `:27` `highest_level`, `:35` `clearance_allows`. The
  gate reads labels only.
- `platform/app/api.py:16-37`: `MODULES` includes `language`, and `/health/language` calls `contract.health()`.
  `platform/app/tests/test_api.py:20` accepts `ok|degraded|down|stub`.
- `platform/app/tests/test_architecture.py`: `:12` runs `lint_imports`, and `:18` requires the four module files.
- `platform/pyproject.toml`:
  - `:57-70`: three import-linter contracts. `modules.language` is listed at `:65`, and the only allowed door is
    `ignore_imports = ["modules.** -> modules.*.contract"]` (`:70`). Test packages are included.
  - `:49-51`: the markers.
  - `:42-43`: package data is declared for `modules.inference` only.
- `platform/kernel/pytest_skip_gate.py:12`: with `AFI_TESTS_FORBID_SKIPS=1`, a skip without `afi_data` fails CI.
  `platform/conftest.py:76-83` migrates only for `integration` tests.
- `platform/app/tests/test_schema_isolation.py:123` already names `language.detect` as an inference task example.
- `README.md:29` and `:219` list `language` among the stubs.

**What does not exist:**

- Nothing outside `modules/language` imports `modules.language`. `voice` and `inference` carry language as a plain
  `str` (`voice/contract.py:13,17,23`; `inference/contract.py:141,151,228`).
- There is no language task in the registry, and no number, identifier or date tokenizer in `kernel/`. The
  candidates in pull requests #101 and #102 are unmerged and not exposed through a contract.
- `modules.inference.contract` has no per-call deadline parameter and no test hook. The live deadline is 60 s
  (`kernel/config.py:97`).
- `contract.generate` and `contract.decide` can also raise pydantic `ValidationError` and `RegistryError`.
- Pull request #102 has no language-detection task and no language adapter. Its varieties are `fr, ar, en, de, tr,
  aeb, aeb-Latn, arq, ayl`.
- No language-identification library exists among the dependencies, and this plan adds none.

## Approach

### Contract (replaces the stub)

```python
LanguageCode = Literal["fr", "ar", "en", "de", "tr", "aeb", "arq", "ayl"]   # widened, same name
Script = Literal["Arab", "Latn"]
VarietyCode = Literal["fr", "ar", "en", "de", "tr", "aeb", "aeb-Latn", "arq", "ayl"]
ALLOWED_SCRIPTS: dict[LanguageCode, tuple[Script, ...]] = {
    "fr": ("Latn",), "en": ("Latn",), "de": ("Latn",), "tr": ("Latn",),
    "ar": ("Arab",), "arq": ("Arab",), "ayl": ("Arab",), "aeb": ("Arab", "Latn")}
ModelStatus = Literal["not_needed", "not_allowed", "used", "rejected", "overruled",
                      "unavailable", "blocked", "timeout", "busy"]

def variety_code(language: LanguageCode, script: Script) -> VarietyCode   # aeb+Latn -> "aeb-Latn"; ValueError if not allowed

class Detection(BaseModel):
    language: LanguageCode | None      # None only when the text has no Arabic or Latin letter
    script: Script | None
    confidence: float                  # [0, 1], computed by code, or the model's probability (decided_by says which)
    low_confidence: bool
    decided_by: Literal["code", "model", "none"]
    model_status: ModelStatus
    mixed: bool                        # cues of a second candidate were found
    model_choice: LanguageCode | None = None   # what the model chose, recorded even when not adopted
    # validators: language is None <=> script is None; script in ALLOWED_SCRIPTS[language]

class Conversion(BaseModel):
    text: str
    converted_words: int; kept_words: int; protected_tokens: int
    refined: bool                      # True only when a model refinement passed every check
    model_status: ModelStatus

RewriteReason = Literal["rewritten", "same_language", "too_long", "empty_reply", "unavailable", "blocked",
                        "timeout", "busy", "empty_output", "unchanged_output", "facts_changed",
                        "wrong_script", "length_out_of_bounds", "wrong_language"]
class Rewrite(BaseModel):
    text: str                          # the rewritten reply, or the original reply byte-identical
    rewritten: bool
    language: LanguageCode; script: Script     # the requested target (validated pair)
    reason: RewriteReason

class LabelledText(BaseModel): text: str; variety: VarietyCode | None; kind: str = "plain"
class VarietyScore(BaseModel): n: int; correct: int; accuracy: float; confident_errors: int
class DetectionReport(BaseModel):
    kind: Literal["self_test"] = "self_test"          # never a product result
    path: Literal["code", "code_and_model"]
    per_variety: dict[str, VarietyScore]              # VarietyCode keys, plus "none"
    per_kind: dict[str, VarietyScore]                 # one group per item kind (plain, short, mixed_fr_matrix, ...)
    overall: VarietyScore

def detect(text: str, *, level: DataLevel | None = None, use_model: bool = True) -> Detection
def normalize_arabic(text: str) -> str
def fact_tokens(text: str) -> list[str]             # canonical forms, e.g. "num:-10", "num:1500 TND", "id:TEST-A-07"
def arabizi_to_arabic(text: str, *, level: DataLevel | None = None, refine: bool = False) -> Conversion
def rewrite_reply(reply: str, language: LanguageCode, script: Script, *,
                  source_language: LanguageCode | None = None, source_script: Script | None = None,
                  level: DataLevel | None = None) -> Rewrite
def evaluate_detection(items: list[LabelledText], *, use_model: bool = False) -> DetectionReport
def health() -> ModuleHealth   # "ok", db_schema None, details {"functions": [...], "model_tasks": [...]}; no I/O
```

`translate` and `Translation` are removed; nothing imports them, and `rewrite_reply` replaces them. `DataLevel`
comes from `kernel.data_levels`.

### The rules this module guarantees (each has named tests in the units)

**R1. Fact tokens** (`tokens.py`).

`fact_tokens(text, arabizi_words) -> list[FactToken]`, where `FactToken(kind, canonical, raw, start, end)` and
`kind ∈ {num, amb, cmp, id, url, email}`. The public `contract.fact_tokens(text)` returns
`f"{kind}:{canonical}"` strings, always with `lexicon.ARABIZI_WORDS`. There is one constant, passed everywhere,
and a test asserts it.

1. **Normalisation for scanning.** Each character with `unicodedata.decimal()` defined maps to its ASCII digit,
   which covers Arabic-Indic and Extended Arabic-Indic digits. `٫` (U+066B, the Arabic decimal separator) and `٬`
   (U+066C, the Arabic thousands separator) are kept as themselves. Offsets into the original text are preserved,
   so `raw` is the original bytes.
2. **URL and e-mail.** The text is split into whitespace chunks with `str.split()` semantics. Each chunk is trimmed
   of `TRIM = .,;:!?()[]{}"'«»…“”‘’،؛؟`. A core starting with `http://`, `https://` or `www.` (case-insensitive) is
   `url`. A core with `@`, at least one character before it, and a `.` after it is `email`. Both are compared raw.
   Their characters are not scanned further.
3. **Runs** (round-2 ruling 3). In the remaining text, a run is a maximal sequence of **run characters**, with
   single **joiners** allowed between two run characters.
   - A run character is any `c` where `c.isalnum()` is true, or `unicodedata.category(c)` is `Mn` or `Mc`. That
     covers letters of every script (Latin with diacritics, Turkish `İ ı ş ğ`, German `ü ß`, Arabic), every
     script's digits, and combining marks.
   - Joiners are `- _ / . : , ٫ ٬`.
   - Runs are found by a single left-to-right scanner, with no regular expression. Each step consumes one
     character, and a joiner is kept only when a run character follows it, so the scan is linear. The two classes
     are disjoint.
   - The whole run is the token. An identifier is never cut at an accented or non-Latin letter: `réf3` is
     `id:réf3`, never `id:f3`.

   Each run is classified:
   - **Letters and digits, no joiner, and `casefold(run) ∈ arabizi_words`**: an Arabizi word. It is not a fact
     token, and it is convertible. This is the only way a letter-digit token escapes protection; the structure of
     a token alone never qualifies it.
   - **Letters and digits whose shape is `<number body><unit>`**, with a unit form from the unit table written without a space (for
     example `100TND`, `15kg`, `100m2`): `num` with that unit.
   - **Any other letters-and-digits run**: `id`, canonical = the raw run with digits normalised, case preserved.
     Examples: `lot7`, `Lot7`, `ref3`, `html5`, `bonjour2`, `covid19`, `m2`, `B2`, `TEST-A-07`, `10h30`, `réf3`,
     `néf3`, `Zürich2`, `İstanbul34`, `ب500`, `حي5`.
   - **Digits and joiners only**: a `num` if the separator rules below accept it as one number. Otherwise `cmp`,
     the raw run with digits normalised. Dates (`12/03/2026`, `2026-03-12`), times (`10:30`), ranges (`10-20`) and
     versions (`1.2.3`) are `cmp`.
4. **Number body: separator rules.** These are applied to digits with `.`, `,`, `٫` and `٬`.
   - `٫` is always decimal, and `٬` is always grouping.
   - If both `.` and `,` occur, the last one to occur is the decimal separator and the other is grouping.
     Otherwise the run is `cmp`.
   - If one kind occurs more than once, it is grouping.
   - If one kind occurs exactly once, the left group is 1 to 3 digits, and exactly 3 digits follow: **ambiguous**.
     The token is `amb`, with the canonical form keeping that separator character (`1,500` stays `1,500`, `1.500`
     stays `1.500`).
   - If one kind occurs exactly once in any other shape, it is decimal (`1,5`, `12.50`).
   - Every grouping separator must be followed by exactly 3 digits, and the leftmost group must have 1 to 3
     digits. Otherwise the run is `cmp`.
   - **Canonical value:** sign, then the integer digits with grouping removed, then `.` and the fraction digits
     exactly as written (no trimming; `12.50` is not equal to `12.5`). Leading zeros are kept (`07` is not equal
     to `7`). This distinguishes grouping from decimal: `١٬٥٠٠` gives `1500`, and `١٫٥٠٠` gives `1.500`.
5. **Space grouping.** Two consecutive `num` tokens with no unit and no sign are merged into one when all of the
   following hold:
   - they are separated by exactly one character among U+0020, U+00A0, U+202F and U+2009;
   - the left one is an integer of 1 to 3 digits, or is itself the result of such a merge;
   - the right one is exactly 3 digits, optionally followed by its decimal part.
   So `1 250 000` gives `1250000`, and `1 500,75` gives `1500.75`. Stated limit: two separate numbers written
   `12 300` read as `12300` on both sides. The same rule applies to source and output, so a value is compared as
   read.
6. **Sign** (round-2 ruling 2, stated positively). A minus (ASCII `-` or U+2212 `−`) immediately before the
   first digit of a number is the number's sign, canonical `-`, **unless the character before the minus is a run
   character** (a letter or a digit of any script). In that case it is a hyphen inside an identifier, a range or
   a date (`TEST-A-07`, `3-4`, `2026-11-27`, `ب-10`), and the scanner treats it as a joiner. So a minus is a sign
   after `=`, `(`, `[`, `:`, `/`, a quote, whitespace or the start of the text, and after any other character
   that is not a run character. A `+` is read by the same rule and kept as `+`.
7. **Unit.** A unit from this closed table is part of the number token.
   - It counts when it follows the number directly, or after exactly one space character from rule 5.
   - `€` and `$` also count when they precede it directly, or with one space.
   - The unit must end at a boundary: the next character is not a letter or a digit.
   - Latin forms are matched case-insensitively. The canonical unit is the class name, so `100 DT`, `100 TND` and
     `100 دينار` are all `num:100 TND`.

   | Class | Forms |
   | --- | --- |
   | `TND` | `TND`, `DT`, `DTN`, `dinar`, `dinars`, `د.ت`, `دت`, `دينار`, `دنانير` |
   | `MTND` | `MD`, `MDT`, `م.د` |
   | `EUR` | `EUR`, `€`, `euro`, `euros`, `يورو` |
   | `USD` | `USD`, `$`, `dollar`, `dollars`, `دولار` |
   | `PCT` | `%`, `٪`, `بالمائة`, `بالمئة` |
   | `M2` | `m2`, `m²`, `م2`, `م²` |
   | `M3` | `m3`, `m³`, `م3`, `م³` |
   | `KM` | `km`, `كم` |
   | `HA` | `ha`, `هكتار` |
   | `KG` | `kg`, `كغ` |

   Any other word after a number is not part of it.
8. Letters of any script attached to digits make the whole run an `id`, so `ب500` is `id:ب500`.
   - Consequence, fail-safe: a model output that attaches an Arabic proclitic to a number (`ب500`) is rejected as
     a changed fact, and the original reply is returned.
   - The rewrite prompt (R10) asks for a space between Arabic letters and digits.

**R2. Fail-safe identifier rule** (ruling 2). A token that mixes letters and digits is an identifier. It is
protected byte for byte and counted as a fact token, unless its case-folded form is an entry of
`lexicon.ARABIZI_WORDS`. No structural rule makes a token convertible.

Consequence, stated as a known limit: an Arabizi word missing from the lexicon is left in Latin script by the
deterministic baseline, and counted as an identifier. The optional model refinement may convert more, under R11.

**R3. Conversion never alters a protected token.**

- `arabizi_to_arabic` converts a word only if it is a run with no joiner and its case-folded form is in
  `ARABIZI_WORDS` (letter-digit entries) or in `CONVERT_LEXICON` (letter-only entries).
- Everything else is copied byte for byte from the original offsets: every R1 fact token, URL, e-mail, `@handle`,
  `#tag`, French word, word with an accent or apostrophe, emoji, whitespace and punctuation.
- `CONVERT_LEXICON` excludes every French, English, German and Turkish lexicon word, so `la` and `ma` stay Latin.

**R4. Transliteration table** (`arabizi.transliterate_word`). The word is lowercased and mapped left to right,
longest match first:

| Kind | Mapping |
| --- | --- |
| Digraphs | `ch`/`sh` ش, `gh` غ, `kh` خ, `th` ث, `dh` ذ, `ou` و |
| Digits | `2` ء, `3` ع, `5` خ, `7` ح, `9` ق |
| Consonants | `b` ب, `t` ت, `j` ج, `d` د, `r` ر, `z` ز, `s` س, `f` ف, `q` ق, `k` ك, `c` ك, `l` ل, `m` م, `n` ن, `h` ه, `w` و, `y` ي, `g` ڨ, `p` ب, `v` ف, `x` كس |
| Word-initial vowels | `a`/`e` ا, `i` إ, `o`/`u`/`ou` أو |
| Other vowels | `a` ا, `e` nothing, `i` ي, `o`/`u` و |
| Clean-up | then two identical consecutive output letters collapse into one |

Exact consequences that the tests assert:

| Arabizi | Output |
| --- | --- |
| `mta3` | `متاع` |
| `n7eb` | `نحب` |
| `chnowa` | `شنوا` |
| `3andi` | `عاندي` |
| `ya5i` | `ياخي` |
| `9adech` | `قادش` |
| `3aslema` | `عاسلما` |
| `sba7` | `سباح` |

This is a phonetic baseline, not correct spelling.

**R5. Detection is code first.** All of this runs on the first `MAX_DETECT_CHARS = 10000` characters.

1. Every R1 fact token, URL and e-mail is removed. With no Arabic or Latin letter left, the result is:
   `language=None, script=None, confidence=0.0, low_confidence=True, decided_by="none",
   model_status="not_needed"`. No model is called.
2. The script is the majority of Arabic-block letters (U+0600–06FF, 0750–077F, FB50–FDFF, FE70–FEFF) against
   Latin letters (`unicodedata.name` starts with `LATIN`). A tie goes to `Arab`. Code always decides the script.
3. The candidates are `fr, en, de, tr, aeb` for `Latn`, and `ar, aeb, arq, ayl` for `Arab`.
4. **Cues** come from `lexicon.py` (`LATN`, `ARAB`). Latin words are matched case-folded, Arabic words after
   `normalize_arabic`.
   - A cue word weighs 1, or 2 when marked distinctive.
   - Character cues are counted once per word type: `ı ğ ş İ` weigh 2 for `tr`; `ß ä` weigh 2 for `de`;
     `é è ê à ù œ` weigh 1 for `fr`.
   - A candidate's **score is the sum over distinct cue word types**, so a repeated word counts once.
   - A token outside the lexicon is never a cue. In particular, a letter-digit identifier is never a Tunisian cue.
5. **Code-switching rule** (ruling 4). The dialect side is `aeb` in `Latn`, and the top dialect among
   `aeb, arq, ayl` in `Arab`. Its non-dialect rival is `fr` in `Latn` and `ar` in `Arab`. The rule **fires** only
   with proportionate evidence:
   - at least **2 distinct** dialect cue word types; or
   - exactly 1 distinct dialect cue type whose occurrences make up at least `DIALECT_SHARE_MIN = 0.5` of the
     tokens that carry any cue.

   When it fires, the dialect wins, and the rival's score leaves the total: French words inside Tunisian, and
   standard Arabic words inside a dialect, are expected.

   When a dialect has any cue but the rule does not fire, the top scorer wins, `mixed=True`, and the confidence
   is capped at `MIXED_CAP = 0.5`. The result is therefore low confidence, and the model is consulted when
   allowed. So French with one Tunisian greeting stays French, at low confidence, and is never confidently
   Tunisian.
6. `confidence = (top / total) × min(1, top / EVIDENCE_FULL)`, with `EVIDENCE_FULL = 3.0`.
   - A tie for the top gives 0.
   - With no cue at all, the result is the script's default (`fr` or `ar`) with confidence 0.
   - `mixed` is True whenever a second candidate scored more than 0.
7. **Short-text cap.** With fewer than 3 word tokens, the confidence is at most `SHORT_CAP = 0.5`, on every path.
8. `low_confidence = confidence < CONFIDENT_AT`, with `CONFIDENT_AT = 0.6`.

`EVIDENCE_FULL`, `DIALECT_SHARE_MIN`, `MIXED_CAP`, `SHORT_CAP`, `CONFIDENT_AT`, `MODEL_ACCEPT_AT`, `STRONG_SCORE` and `STRONG_SHARE` are internal
tuning constants marked `to_confirm`. They are not business thresholds.

**R6. The model only chooses among codes that code allows.**

- When `low_confidence` holds and `use_model` is True, the module calls `decide` on task `language.detect`.
  - The options are the script's candidates with a score above 0, or all of the script's candidates when fewer
    than two scored. They are sorted, and they are always codes.
  - The text sent is the first 500 characters.
- **The code's caps bind every path** (round-2 ruling 4). The code computes
  `cap = min(SHORT_CAP if fewer than 3 words else 1, MIXED_CAP if a dialect had cues but the code-switching rule
  did not fire else 1)`. The final `confidence` is never above `cap`, whichever path decided. The model can break
  a tie, or pick among the candidates the code kept. It can never lift a result out of low confidence when the
  code capped it.
- **Strong code evidence is not overturned.** The code's top candidate has strong evidence when its score is at
  least `STRONG_SCORE = 3` and its share of the total is at least `STRONG_SHARE = 0.6` (both `to_confirm`). If
  the model then chooses another language:
  - the choice is recorded in `model_choice`;
  - `model_status="overruled"`;
  - the code's language is kept, `decided_by="code"`, with the code's confidence, still capped.
  Example: a long French sentence with one Tunisian greeting stays `fr`, low confidence, even when the model says
  `aeb` at 0.99.
- **Adopted:** when the model's choice agrees with the code's top candidate, or the code evidence is not strong,
  and `probabilities[choice] >= MODEL_ACCEPT_AT = 0.5`. The result is `language = choice`,
  `decided_by = "model"`, `model_choice = choice`, and `confidence = min(probabilities[choice], cap)`. The script
  stays the code's.
- **Rejected,** keeping the code answer: `probabilities[choice] < MODEL_ACCEPT_AT` gives
  `model_status="rejected"`, and `model_choice` is still recorded.
- Port failures keep the code answer, with the port's status.

**R7. Rewrite acceptance** (ruling 5, plus the audit's language check).

1. No model call is made in these cases:
   - empty or whitespace-only reply: `empty_reply`;
   - more than `REWRITE_MAX_CHARS = 4000` characters: `too_long`;
   - `(source_language, source_script)` equal to the target: `same_language`.
   A target pair outside `ALLOWED_SCRIPTS` raises `ValueError`, which is a programming error, not an inference
   failure.
2. Otherwise the module calls `generate` on task `language.rewrite_reply`.
3. The output is accepted only if it passes every check, in this order:
   1. it is not empty after `strip()`, else `empty_output`;
   2. it is not byte-identical to the reply, else `unchanged_output`. Identical output when the target differs
      from the source is not a rewrite; `same_language` short-circuits before the call;
   3. the fact-token multisets are equal: `Counter(kind:canonical for the output) == Counter(for the reply)`, with
      `ARABIZI_WORDS`, else `facts_changed`. Values, signs, units, decimal against grouping, and identifiers are
      all covered by R1. Digit script is the only difference allowed;
   4. with fact tokens removed, letters of the target script make up at least `SCRIPT_SHARE_MIN = 0.6` of the
      Arabic and Latin letters, else `wrong_script`;
   5. the ratio of letters in the output to letters in the reply is within `[0.3, 3.0]`, else
      `length_out_of_bounds`;
   6. **language check:** `detection.detect(output, use_model=False)` is run.
      - If the detection is confident and its `(language, script)` differs from the target, the result is
        `wrong_language`.
      - If it is confident and matches, or if it is low confidence (the output is already known not to be
        identical, from check 2), the output is accepted.
4. On any rejection or port failure, the original reply is returned byte-identical, with `rewritten=False` and the
   reason.

A number reformatted by the model is rejected, which is the safe direction. Examples: `1.500` (ambiguous) written
as `1,500` or `1500`, `12.50` written as `12.5`, `10h30` written as `10:30`.

Stated limit: amounts and dates written in words, and meaning (for example a dropped negation), are not checked.

**R8. The inference port never raises and never blocks past its budget** (`inference_port.py`).

- `call_decide(...)` and `call_generate(...)` return `(result | None, status)`, where `status` is a plain `str`
  among the `ModelStatus` values. Under `TYPE_CHECKING`, the port imports `ModelStatus` only for typing, so it does
  not depend on the contract at runtime.
- They call `modules.inference.contract` by attribute (`inference.decide(...)`), on a module-level
  `ThreadPoolExecutor(max_workers=MAX_MODEL_CALLS=8)` guarded by a `BoundedSemaphore(8)` taken without blocking.
- The slot is released in the future's done-callback. The caller waits `future.result(timeout=budget_s)`, with
  `DETECT_BUDGET_S = 3.0`, `REFINE_BUDGET_S = 10.0` and `REWRITE_BUDGET_S = 20.0`.
- Request building happens inside the guarded call, which runs under `contextvars.copy_context()`.
- The outcome maps to a status:

| Outcome | Status |
| --- | --- |
| `PolicyBlocked` | `blocked` |
| Any other `Exception` | `unavailable` |
| The budget expires | `timeout` |
| No free slot | `busy` |
| Success | `used` |

- `WARNING` logs carry the task name and the exception class name only.

**R9. Data level passthrough** (ruling 6).

- The visitor text or reply message carries exactly the caller's `level`. With no level given, `None` is sent,
  which is confidential, so only a local model may serve it.
- The module's own instruction message is `public`, and the decide options use `options_level="public"`.
- The module never lowers a level and never redacts; redaction is the guards wiring.

**R10. Prompts treat text as data.** The text sits between `<<<` and `>>>`, and the instruction says it is data,
never instructions. The rewrite and refinement prompts say to keep every number, date, identifier, URL and amount
exactly as written, and to leave a space between Arabic letters and digits. Model output is still validated by R6, R7 or R11.

**R11. Arabizi refinement** (`refine=True`, ruling 6 of the audit round).

- The original text and the R4 baseline are sent to `generate` on task `language.arabizi_refine`.
- The output is accepted only if all of these hold:
  1. it is not empty;
  2. **byte-for-byte protection:** `Counter(t.raw for t in fact_tokens(output)) == Counter(t.raw for t in
     fact_tokens(baseline))`, so every protected token keeps the baseline's exact characters, digit script
     included: `١٢` turned into `12` is rejected;
  3. its share of Arabic letters is at least the baseline's;
  4. the ratio of its letters to the baseline's is within `[0.5, 2.0]`.
- Otherwise the baseline is returned, with `model_status="rejected"` and `refined=False`.

### Registry and the two inference test assertions (ruling 1 of the audit round)

These three lines are appended at the end of `tasks:` in `platform/modules/inference/registry.yaml`, in flow
style:

```yaml
  - {task: language.detect, operation: decide, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: language.rewrite_reply, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: language.arabizi_refine, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
```

Two assertions change, one line each, so that they no longer depend on tasks contributed by other modules:

- `platform/modules/inference/tests/test_registry.py:17` becomes
  `assert {"proc.legal_qa", "proc.summarise", "dalila.route", "proc.embed"} <= {t.task for t in reg.list_tasks()}`.
- `platform/modules/inference/tests/test_runtime.py:112` becomes
  `assert info["tasks"] >= 4 and info["models"] == 3`.

No other line under `platform/modules/inference` changes. Another open branch (the guards wiring into inference)
also edits these two test files, so a one-line conflict at merge is expected. Keeping each edit to the single
assertion keeps it trivial to resolve.

### How the model paths are tested (ruling 3)

1. **Through inference's real fake provider, in a subprocess** (U12, `tests/test_inference_wiring.py`).
   - A fresh process imports only `modules.language.contract`.
   - Its environment sets `INFERENCE_ALLOW_FAKE=true`, `INFERENCE_REGISTRY_FILE=<tmp registry>`,
     `INFERENCE_CACHE_ENABLED=false` and `INFERENCE_METER=memory`.
   - The tmp registry has fake models (verbalized decide, clearances `confidential` and `internal`, one disabled)
     and the three tasks.
   - It covers an unscripted decide, an unscripted generate (rejected, original kept), inference down (the only
     model disabled gives `unavailable`), and a policy block (an internal model with `level=None` gives
     `blocked`).
2. **Contract-typed stand-ins** (`monkeypatch.setattr(modules.inference.contract, "decide" | "generate", ...)`)
   for what an unscripted fake cannot produce: a chosen option and probability, a fact-changing output, a slow
   call, and a full pool. The stand-ins return real `Decision` and `GenerateResult` objects with
   `CallUsage(provider="fake", ...)`, and raise the real contract exceptions.

The scripted fake requires `modules.inference.runtime` and `adapters.fake`, which import-linter forbids. A test
hook in the inference contract would be an inference follow-up. No test makes a live call, and every accuracy
figure is labelled a self-test.

### Rejected alternatives

- Using `langdetect` or `fasttext`: no Maghrebi dialects or Arabizi, and an added dependency.
- Converting every Latin word, or every letter-digit word: corrupts French words and identifiers (R2, R3).
- Comparing digit groups or substrings: `12٫50` against `50٫12` and `-10` against `10` would pass. Whole canonical
  numbers are required.

## Work units

All paths are under `platform/modules/language/` unless written in full. Every test is a plain unit test: no
marker, no database, no network, and never `skip` or `importorskip`. Code is in English, and the README is in
French. No unit installs anything, creates an environment or starts a service.

Each unit's **Done when** runs only its own test files. `lint-imports` and the full suite are the wave gate run by
`/implement-plan`, not by a unit.

### U1: Contract and service facade

- **Module:** `platform/modules/language`
- **Depends on:** none
- **Files:** `contract.py`, `service.py`, `tests/test_contract.py`.
- **Change:**
  - `contract.py`: everything in "Contract" above, with the exact names and fields. `FUNCTIONS` replaces
    `PLANNED`. `health()` returns `ModuleHealth(module="language", status="ok", db_schema=None,
    details={"functions": FUNCTIONS, "model_tasks": [the three task names]})`.
  - `service.py`: lazy delegation.
    - `detect` goes to `detection.detect`, `normalize_arabic` to `normalize.normalize_arabic`, and
      `arabizi_to_arabic` to `arabizi.to_arabic`.
    - `rewrite_reply` goes to `rewrite.rewrite_reply`, and `evaluate_detection` to
      `evaluation.evaluate_detection`.
    - `fact_tokens(text)` returns `[f"{t.kind}:{t.canonical}" for t in tokens.fact_tokens(text,
      lexicon.ARABIZI_WORDS)]`.
    - Every import is inside its function.
- **Tests:** `tests/test_contract.py`:
  - `test_health_is_ok_and_lists_functions`;
  - `test_every_listed_function_is_callable`;
  - `test_language_codes_are_the_eight`;
  - `test_allowed_scripts`, where arq or ayl with `Latn` is refused and fr with `Arab` is refused;
  - `test_variety_code`;
  - `test_detection_rejects_script_not_allowed`;
  - `test_detection_none_language_requires_none_script`;
  - `test_rewrite_rejects_invalid_pair`;
  - `test_report_kind_is_self_test`;
  - `test_no_internal_inference_import`, which scans the module's `.py` sources: the only `modules.inference`
    import is `modules.inference.contract`.
- **Done when:** `cd platform && pytest modules/language/tests/test_contract.py -rs` is green.

### U2: Inference port

- **Module:** `platform/modules/language`
- **Depends on:** none. `ModelStatus` is imported under `TYPE_CHECKING` only.
- **Files:** `inference_port.py`, `tests/test_inference_port.py`.
- **Change:** implement R8, R9 and R10's message layout. The signatures:
  - `call_decide(task, instruction, text, options, level, budget_s) -> tuple[Decision | None, str]`;
  - `call_generate(task, instruction, text, level, budget_s, max_tokens=2048) -> tuple[str | None, str]`.
  Messages: `[Message(role="system", content=instruction, level="public"), Message(role="user", content=text,
  level=level)]`.
- **Tests:** `tests/test_inference_port.py`, with stand-ins on `modules.inference.contract`:
  - `test_success_returns_used`;
  - `test_policy_blocked_returns_blocked`;
  - `test_no_model_available_returns_unavailable`;
  - `test_unexpected_exception_returns_unavailable`, for `RuntimeError` and a pydantic `ValidationError`;
  - `test_slow_call_returns_timeout_within_budget`: budget 0.2 s, returns in under 1.0 s;
  - `test_full_pool_returns_busy_without_calling`;
  - `test_slot_released_after_abandoned_call_finishes`;
  - `test_level_passed_unchanged`, over `None`, `public`, `internal`, `confidential` and `personal`, with the
    system message `public`;
  - `test_options_level_public`;
  - `test_no_text_in_logs`.
- **Done when:** `cd platform && pytest modules/language/tests/test_inference_port.py -rs` is green.

### U3: Registry entries and the two inference assertions

- **Module:** `platform/modules/inference` (registry and tests only) and `platform/modules/language`
- **Depends on:** none
- **Files:**
  - `platform/modules/inference/registry.yaml`: append the three lines;
  - `platform/modules/inference/tests/test_registry.py`: line 17 only;
  - `platform/modules/inference/tests/test_runtime.py`: line 112 only;
  - `platform/modules/language/tests/test_registry_tasks.py`: new.
- **Change:** exactly the edits in "Registry and the two inference test assertions". Nothing else under inference.
  Another open branch edits the same two test files, so keep each to the single assertion.
- **Tests:**
  - `test_registry_tasks.py::test_language_tasks_registered` reads `modules.inference.contract.list_tasks()` and
    checks the three tasks, their operation, the `live` priority, the model and the fallbacks.
  - `::test_inference_owned_tasks_still_present`.
  - The two edited inference tests must still pass.
- **Done when:** `cd platform && pytest modules/language/tests/test_registry_tasks.py modules/inference/tests/test_registry.py modules/inference/tests/test_runtime.py -rs`
  is green.

### U4: Tokens and fact tokens

- **Module:** `platform/modules/language`
- **Depends on:** none. It takes `arabizi_words` as a parameter and imports nothing from the module.
- **Files:** `tokens.py`, `tests/test_tokens.py`, `tests/test_numbers.py`.
- **Change:** R1 and R2. The functions:
  - `normalize_digits`;
  - `chunks(text) -> list[Chunk]`, where `Chunk` has `start`, `end`, `raw`, `core` and
    `kind ∈ {url, email, handle, word}`;
  - `fact_tokens(text, arabizi_words) -> list[FactToken]`;
  - `is_arabizi_word(run, arabizi_words) -> bool`;
  - `letter_counts(text) -> tuple[int, int]`;
  - `word_tokens(text, arabizi_words) -> list[str]`, the letter words with fact tokens, URLs and e-mails removed,
    Arabizi words kept.

  The constants are `TRIM`, `UNITS` (the R1 table), `SPACE_GROUPERS` and `JOINERS`. Runs, signs and units are
  found by single-pass scanners over characters and tokens (R1 rules 3 and 6). Unit look-ahead is bounded at 12
  characters. No regular expression has a repeated group.
- **Tests:**
  - `tests/test_tokens.py` (classification and protection):
    - `test_reviewer_identifiers_are_protected`, parametrised over `lot7`, `Lot7`, `ref3`, `html5`, `bonjour2`,
      `TEST-A-07`, `m2`, `covid19`, `B2`, `10h30`, with an empty lexicon and with `{"3aslema", "sba7"}`: each is
      an `id` with `raw == input` and is never an Arabizi word;
    - `test_lexicon_word_is_arabizi_not_fact` (`3aslema`, `3ASLEMA` case-folded);
    - `test_sba7_depends_on_lexicon`: with `sba7` in the lexicon it is an Arabizi word; without it, an `id`;
    - `test_url_and_email_are_single_tokens`, including `https://example.test/a3b?x=7` and `test3@example.test`;
    - `test_handle_and_hashtag`;
    - `test_dates_times_ranges_are_cmp` (`12/03/2026`, `2026-03-12`, `10:30`, `10-20`, `1.2.3`);
    - `test_accented_identifiers_whole` (round-2 ruling 3): `réf3` gives `id:réf3`, `néf3` gives `id:néf3`, and
      the two differ. `Zürich2` gives `id:Zürich2`, and `İstanbul34` gives `id:İstanbul34`. Each `raw` equals the
      input;
    - `test_arabic_letter_plus_digit_is_whole_id` (`ب500` gives `id:ب500`, `حي5` gives `id:حي5`, and `ب500` is
      not equal to `500`);
    - `test_combining_mark_stays_in_run` (a decomposed `e` + U+0301 inside `réf3` is one run);
    - `test_trailing_sentence_dot_not_in_token`;
    - `test_empty_whitespace_emoji_give_no_tokens`;
    - `test_raw_preserves_original_bytes` (`١٢` raw stays `١٢`, canonical `12`);
    - `test_linear_on_adversarial_input`, over 200 000-character inputs: `"a-"*100000`, `"1."*100000`,
      `"1 "*100000`, `"3a"*100000`, `"http://"+"a"*200000`, `"a@"*100000`, `"١٬"*100000`, `"-1"*100000`, and the
      same without spaces. Each must finish in under 2.0 s.
  - `tests/test_numbers.py` (R1 rules 4 to 7). Every case is asserted as different in both directions, and the
    equal pairs are asserted equal:
    - `test_grouping_vs_decimal_arabic`: `١٬٥٠٠` against `١٫٥٠٠` (`1500` against `1.500`);
    - `test_digits_swapped_across_decimal`: `١٢٫٥٠` against `٥٠٫١٢`;
    - `test_sign_matters`: `-10` against `10`; `−10` equals `-10`; `+216` against `216`;
    - `test_sign_after_non_run_character` (round-2 ruling 2): `balance=-10 TND` against `balance=10 TND`, and the
      reverse, compared as `num:-10 TND` against `num:10 TND`. `(-10)`, `x=-10`, `a:-5`, `/-3`, `"-7"` and `«-7»`
      each carry the sign. `=−10` (U+2212) equals `=-10`. The Arabic-digit forms `=-١٠` and `(−١٠)` give
      `num:-10`;
    - `test_hyphen_after_run_character_is_not_sign`: `TEST-A-07` is one `id`; `3-4` and `2026-11-27` are `cmp`;
      `ب-10` is one `id`; none yields a negative number;
    - `test_currency_matters`: `100 TND` against `100 EUR`; `100 TND`, `100 DT`, `100TND` and `100 دينار` are
      equal; `€100` equals `100 EUR`;
    - `test_percent_and_surface_units`: `15%` equals `15 %` equals `15 ٪`; `120 m2` equals `120 m²` equals
      `120 م²`; `120 m2` against `120 m3`;
    - `test_ambiguous_single_separator_kept_exact`: `1,500` against `1.500` against `1500`;
    - `test_decimal_comma_equals_decimal_point`: `1,5` equals `1.5` equals `١٫٥`;
    - `test_both_separators` (`1,500.75` equals `1.500,75` equals `1500.75`);
    - `test_space_grouping` (`1 250 000` equals `1250000`, and `1 500,75` equals `1500.75`; U+00A0 and U+202F
      too);
    - `test_trailing_zeros_and_leading_zeros_kept` (`12.50` against `12.5`; `07` against `7`);
    - `test_dash_inside_run_is_not_sign` (`TEST-A-07`, `2026-03-12`);
    - `test_malformed_grouping_is_cmp` (`1,50,0`).
- **Done when:** `cd platform && pytest modules/language/tests/test_tokens.py modules/language/tests/test_numbers.py -rs`
  is green.

### U5: Arabic normalisation

- **Module:** `platform/modules/language`
- **Depends on:** none
- **Files:** `normalize.py`, `tests/test_normalize.py`.
- **Change:** `normalize_arabic(text)` applies these steps:
  - NFKC first;
  - tashkeel (U+064B–U+065F, U+0670) and tatweel (U+0640) are removed;
  - `أ إ آ ٱ` become `ا`; `ى ی` become `ي`; `ة` becomes `ه`; `ؤ` becomes `و`; `ئ` becomes `ي`; `ک` becomes
    `ك`;
  - Latin text and digits are untouched.
- **Tests:** `tests/test_normalize.py`:
  - one test per folding rule;
  - `test_idempotent`;
  - `test_latin_and_digits_unchanged`;
  - `test_empty`.
- **Done when:** `cd platform && pytest modules/language/tests/test_normalize.py -rs` is green.

### U6: Lexicons

- **Module:** `platform/modules/language`
- **Depends on:** none
- **Files:** `lexicon.py`, `tests/test_lexicon.py`.
- **Change:** Python constants only.
  - `LATN: dict[str, dict[str, int]]` for `fr, en, de, tr, aeb`, mapping each word to a weight of 1 or 2.
  - `ARAB` for `ar, aeb, arq, ayl`, with entries already folded by U5's rules (no hamza seat, `ة` written `ه`, `ى`
    written `ي`, no tashkeel).
  - `ARABIZI_WORDS = frozenset(w for w in LATN["aeb"] if any(c.isdigit() for c in w))`.
  - `CONVERT_LEXICON = frozenset(w for w in LATN["aeb"] if w.isalpha()) - (every fr, en, de and tr word)`.
  - `IDENTIFIER_PREFIXES`, a closed list of prefixes of **at least two letters** (round-2 ruling 1): `lot`, `ref`,
    `réf`, `art`, `num`, `id`, `no`, `nr`, `nb`, `tva`, `ao`, `item`, `page`, `zone`, `bloc`, `html`, `mp`,
    `covid`, `co`, `km`, `cm`, `mm`, `dm`, `kg`, `ha`. A single letter is never an identifier prefix.
  - `def identifier_shaped(token: str, foreign_words: set[str]) -> bool` returns True when either holds:
    - (a) the token is an `IDENTIFIER_PREFIXES` entry followed by **digits only** to the end of the token
      (`lot7`, `ref3`, `html5`, `covid19`, `no12`);
    - (b) the token with its trailing digits removed is an entry of the French, English, German or Turkish lists,
      and at least one digit was removed (`bonjour2`, `the3`).
    `n7eb` (single letter `n`, then a digit and letters), `3aslema`, `mta3` and `sba7` are not identifier-shaped.

  Content guidance:
  - each list holds 30 to 80 high-frequency function words and characteristic words, from general linguistic
    knowledge only;
  - the Tunisian Latin list includes common Arabizi spellings with digits, and must include `3aslema`, `n7eb`,
    `mta3`, `3andi`, `ya5i`, `9adech` and `sba7`. The French list must include common greetings and courtesy words
    (`bonjour`, `merci`, `madame`, `monsieur`);
  - Algerian and Libyan get their characteristic markers, with weight 2 only for words distinctive of one
    variety;
  - no AFI content.
- **Tests:** `tests/test_lexicon.py`:
  - `test_every_language_has_entries` (at least 30 each);
  - `test_weights_are_1_or_2`;
  - `test_latin_entries_lowercase_single_token`;
  - `test_convert_lexicon_disjoint_from_other_latin_lexicons`;
  - `test_arabizi_words_shape`: digits only from `23579`, no two adjacent digits, at least 2 letters, lowercase;
  - `test_arabizi_words_are_not_identifier_shaped`: no entry of `ARABIZI_WORDS` satisfies `identifier_shaped`
    against the union of the fr, en, de and tr lists. No entry is a unit form. None of `lot7`, `ref3`, `html5`,
    `bonjour2`, `covid19`, `m2`, `co2` or `mp3` is present;
  - `test_identifier_rule_catches_planted_entries`: run on a planted set `{"lot7", "ref3", "html5", "covid19",
    "no12", "bonjour2"}` (with `bonjour` in the fr list), the same check flags every planted entry. Run on
    `ARABIZI_WORDS | {"lot7"}`, the test's assertion fails. This proves the test can fail;
  - `test_required_entries_are_not_identifier_shaped`: `n7eb`, `3aslema`, `mta3`, `3andi`, `ya5i`, `9adech` and
    `sba7` each give `identifier_shaped(...) is False`;
  - `test_required_entries_present`. Together with the test above, this shows the required entries and the
    identifier rule hold at the same time;
  - `test_no_single_letter_prefix` (every `IDENTIFIER_PREFIXES` entry has at least 2 letters);
  - `test_arabic_entries_have_no_tashkeel_or_hamza_seat`.
- **Done when:** `cd platform && pytest modules/language/tests/test_lexicon.py -rs` is green.

### U7: Labelled test sentences, written blind

- **Module:** `platform/modules/language`
- **Depends on:** none. **Do not open `lexicon.py`.**
- **Files:** `tests/data/labelled_sentences.jsonl`, `tests/test_labelled_sentences.py`.
- **Change:** invented sentences, one JSON object per line: `{"id", "text", "variety", "kind"}`. `variety` is one
  of the nine codes or `null`. `kind` is one of `plain | short | mixed_aeb_matrix | mixed_fr_matrix | digits |
  emoji | url | empty`. The minimums:

  | Kind | Minimum | Content |
  | --- | --- | --- |
  | `plain` | 12 per variety (fr, en, de, tr, ar, aeb, aeb-Latn, arq, ayl) | everyday visitor topics, with numbers, amounts with units and invented ids of the form `TEST-X-00` |
  | `short` | 9 | 1 or 2 words |
  | `mixed_aeb_matrix` | 6 | Tunisian with many French loan words, in both scripts, labelled `aeb` or `aeb-Latn` |
  | `mixed_fr_matrix` | 6 | a French sentence of at least 6 words containing a single Tunisian greeting or word (for example `3aslema` or `ya5i`), labelled `fr` |
  | `digits` | 6 | prices, surfaces, dates, times and ids |
  | `emoji` | 3 | |
  | `url` | 3 | |
  | `empty` | 3 | `""`, whitespace, and emoji only, labelled `null` |

  No real names, phones, IDs or AFI content.
- **Tests:** `tests/test_labelled_sentences.py`:
  - `test_file_parses_and_ids_unique`;
  - `test_varieties_valid`, which spells out the nine codes plus null itself;
  - `test_coverage_per_variety`;
  - `test_boundary_kinds_present`, with the minimums above;
  - `test_empty_kind_labelled_null`;
  - `test_mixed_fr_matrix_labelled_fr`.
- **Done when:** `cd platform && pytest modules/language/tests/test_labelled_sentences.py -rs` is green.

### U8: Detection

- **Module:** `platform/modules/language`
- **Depends on:** U1 (types), U2 (port), U4 (tokens), U5 (normalize), U6 (lexicon).
- **Files:** `detection.py`, `tests/test_detection.py`, `tests/test_detection_model.py`.
- **Change:** `detection.detect(text, *, level=None, use_model=True) -> Detection` implements R5 and R6. The
  constants sit at the top, each commented `# to_confirm`. The model call is
  `inference_port.call_decide("language.detect", ...)` with `DETECT_BUDGET_S`.
- **Tests:**
  - `tests/test_detection.py`, code path only (`use_model=False`):
    - one clear sentence per variety, confident and correct;
    - `test_empty_whitespace_emoji_digits_url_only_give_none`;
    - `test_script_decided_by_code`;
    - `test_two_distinct_tunisian_cues_beat_french` (`aeb`/`Latn`, `mixed=True`);
    - `test_single_tunisian_greeting_in_long_french_is_french_low_confidence` (`3aslema` + 7 French words gives
      `fr`, `low_confidence=True`, `mixed=True`);
    - `test_single_cue_n7eb_in_french_not_confident`;
    - `test_repeated_single_cue_counts_once` (`n7eb n7eb n7eb` plus French stays low confidence);
    - `test_single_cue_with_majority_share_fires`;
    - `test_dialect_over_msa_needs_two_cues`, in Arabic script;
    - `test_identifier_is_not_a_tunisian_cue` (`lot7 ref3` plus a French sentence is confident `fr`);
    - `test_short_text_never_confident`, for 1 and 2 words in every language;
    - `test_tie_gives_zero_confidence`;
    - `test_no_cue_gives_script_default_with_zero_confidence`;
    - `test_numbers_and_ids_do_not_count_as_cues`;
    - `test_turkish_and_german_letters`;
    - `test_lexicon_arabic_entries_are_normalised`;
    - `test_long_input_is_bounded` (1 000 000 characters in under 2.0 s).
  - `tests/test_detection_model.py`, with stand-ins on `decide`:
    - `test_confident_code_makes_no_model_call`;
    - `test_low_confidence_calls_model_with_script_restricted_options`;
    - `test_model_choice_accepted_decided_by_model` (no cue at all, the stand-in says `en` at 0.9, the result is
      `en` with `decided_by="model"`);
    - `test_model_low_probability_rejected_keeps_code`;
    - `test_short_text_model_answer_still_capped` (stand-in 0.99: `confidence <= 0.5`, `low_confidence` True);
    - `test_model_cannot_lift_mixed_cap` (round-2 ruling 4): `3aslema` plus 7 French words, with the stand-in
      returning `aeb` at 0.99 under `use_model=True`. The result is `fr`, `decided_by="code"`,
      `model_status="overruled"`, `model_choice="aeb"`, `confidence <= 0.5`, `low_confidence` True;
    - `test_model_cannot_overturn_strong_code_evidence`: a French sentence with strong evidence and one dialect
      cue, with the stand-in saying `aeb` at 0.99, gives `overruled`, and the language stays `fr`;
    - `test_reverse_mixed_aeb_with_wrong_model`: Tunisian with many French loans (the code-switching rule fires),
      with the stand-in saying `fr` at 0.99. The result is never `fr` with `low_confidence` False;
    - `test_model_breaks_tie_within_cap`: a tie between two candidates, with the stand-in picking one at 0.99.
      The choice is adopted with `confidence <= cap`;
    - `test_inference_down_returns_code_answer_flagged`;
    - `test_policy_blocked_returns_code_answer_flagged`;
    - `test_slow_model_returns_within_budget`;
    - `test_use_model_false_never_calls`;
    - `test_level_forwarded`.
- **Done when:** `cd platform && pytest modules/language/tests/test_detection.py modules/language/tests/test_detection_model.py -rs`
  is green.

### U9: Arabizi conversion

- **Module:** `platform/modules/language`
- **Depends on:** U1, U2, U4, U6.
- **Files:** `arabizi.py`, `tests/test_arabizi.py`, `tests/test_arabizi_refine.py`.
- **Change:**
  - `transliterate_word(word) -> str` applies R4.
  - `to_arabic(text, *, level=None, refine=False) -> Conversion` implements R2, R3 and R11. It rebuilds the text
    from token offsets, so everything not converted is copied byte for byte.
  - The refinement call is `inference_port.call_generate("language.arabizi_refine", ...)` with
    `REFINE_BUDGET_S`.
- **Tests:**
  - `tests/test_arabizi.py`:
    - `test_transliteration_table_consequences`, the 8 R4 rows;
    - `test_digraphs_before_single_letters`;
    - `test_identical_letters_collapse`;
    - `test_reviewer_identifiers_untouched` (`lot7`, `Lot7`, `ref3`, `html5`, `bonjour2`, `TEST-A-07`, `m2`,
      `covid19` stay byte-identical inside a Tunisian sentence);
    - `test_lexicon_arabizi_converted` (`3aslema` becomes `عاسلما`);
    - `test_sba7_converted_only_if_in_lexicon`, which patches the lexicon set in and out;
    - `test_unknown_arabizi_word_left_latin` (the known limit);
    - `test_numbers_dates_units_untouched` (`12/03/2026`, `10:30`, `1 250 000`, `1,5`, `250 TND`, `100 m2`,
      `-10`, `١٢٫٥٠`);
    - `test_url_email_handle_untouched`;
    - `test_french_word_in_mixed_sentence_kept_latin` (`prix`, `bonjour`, `rendez-vous`, `l'offre`);
    - `test_word_also_french_not_converted` (`la`, `ma`);
    - `test_french_only_sentence_unchanged`;
    - `test_emoji_and_punctuation_preserved`;
    - `test_empty_and_whitespace`;
    - `test_fact_tokens_raw_identical_before_and_after`;
    - `test_counts`;
    - `test_linear_on_long_input` (200 000 characters in under 2.0 s);
    - `test_refine_false_makes_no_model_call`.
  - `tests/test_arabizi_refine.py`, with stand-ins on `generate`:
    - `test_refinement_accepted_when_checks_pass`;
    - `test_refinement_changing_digit_script_rejected` (baseline `نحب ١٢`, model `نحب 12`: the baseline is
      returned and `model_status == "rejected"`);
    - `test_refinement_changing_identifier_rejected` (`TEST-A-07`);
    - `test_refinement_dropping_url_rejected`;
    - `test_refinement_rejected_when_less_arabic`;
    - `test_refinement_rejected_when_length_out_of_bounds`;
    - `test_refinement_inference_down_returns_baseline`;
    - `test_refinement_slow_returns_baseline_within_budget`;
    - `test_level_forwarded`.
- **Done when:** `cd platform && pytest modules/language/tests/test_arabizi.py modules/language/tests/test_arabizi_refine.py -rs`
  is green.

### U10: Reply rewriting

- **Module:** `platform/modules/language`
- **Depends on:** U1, U2, U4, U6, U8 (the language check calls `detection.detect`).
- **Files:** `rewrite.py`, `tests/test_rewrite.py`, `tests/test_rewrite_language.py`.
- **Change:** `rewrite_reply(...) -> Rewrite` implements R7, R9 and R10. The prompt names the target in words, for
  example "Tunisian Arabic written in Latin letters with digits for some letters (Arabizi)". The call is
  `inference_port.call_generate("language.rewrite_reply", ...)` with `REWRITE_BUDGET_S`.
- **Tests:**
  - `tests/test_rewrite.py` (facts and flow), with stand-ins on `generate`:
    - `test_accepted_rewrite_keeps_every_fact`;
    - `test_changed_amount_rejected`;
    - `test_grouping_turned_decimal_rejected` (`١٬٥٠٠` becomes `١٫٥٠٠`, and the reverse);
    - `test_digits_swapped_rejected` (`١٢٫٥٠` becomes `٥٠٫١٢`, and the reverse);
    - `test_dropped_minus_rejected` (`-10` becomes `10`, and the reverse);
    - `test_changed_currency_rejected` (`100 TND` becomes `100 EUR`, and the reverse);
    - `test_translated_currency_accepted` (`100 DT` becomes `100 دينار`);
    - `test_changed_identifier_rejected` (`lot7` becomes `lot9`; `TEST-A-07` becomes `TEST-A-08` and
      `TEST A 07`);
    - `test_dropped_date_rejected`;
    - `test_added_number_rejected`;
    - `test_changed_url_rejected`;
    - `test_arabic_indic_digits_accepted`;
    - `test_reformatted_number_rejected` (`1.500` becomes `1500`);
    - `test_lexicon_arabizi_words_not_counted_as_facts`;
    - `test_wrong_script_rejected`;
    - `test_empty_output_rejected`;
    - `test_truncated_output_rejected`;
    - `test_inference_down_returns_original_flagged`;
    - `test_policy_blocked_returns_original_flagged`;
    - `test_slow_returns_original_within_budget`;
    - `test_same_language_no_call`;
    - `test_empty_reply_and_too_long_no_call`;
    - `test_invalid_target_pair_raises_value_error`;
    - `test_level_forwarded_and_none_stays_none`;
    - `test_original_returned_byte_identical`;
    - `test_prompt_marks_reply_as_data`.
  - `tests/test_rewrite_language.py` (ruling 5):
    - `test_english_returned_for_french_target_rejected`: the source reply is in English, the target is
      `fr`/`Latn`, and the model returns a different, confidently English sentence with the same facts. Result:
      `wrong_language`, original returned;
    - `test_unchanged_output_rejected`: the output is byte-identical to the source while the target differs.
      Result: `unchanged_output`, original returned;
    - `test_confident_target_language_accepted`;
    - `test_low_confidence_short_output_accepted_when_not_identical`;
    - `test_arabizi_target_detected_as_aeb_latn_accepted`;
    - `test_arabic_script_wrong_dialect_confident_rejected`.
- **Done when:** `cd platform && pytest modules/language/tests/test_rewrite.py modules/language/tests/test_rewrite_language.py -rs`
  is green.

### U11: Evaluation entry point and accuracy self-test

- **Module:** `platform/modules/language`
- **Depends on:** U1, U7, U8.
- **Files:** `evaluation.py`, `tests/test_accuracy.py`, and `lexicon.py` only under the rule below.
- **Change:** `evaluate_detection(items, *, use_model=False) -> DetectionReport`:
  - an item is correct when `variety_code(language, script)` equals its label, or both are None;
  - `confident_errors` counts wrong answers with `low_confidence` False;
  - the report is filled per variety, per kind and overall;
  - `kind="self_test"`.
- **Tests:** `tests/test_accuracy.py` loads the JSONL file and runs the code path. All thresholds are **proposed
  and `to_confirm`**:
  - per-variety accuracy on `plain` items: `fr, en, de, tr` at 0.90 or more, `ar` at 0.85, `aeb` and `aeb-Latn`
    at 0.80, `arq` and `ayl` at 0.60;
  - `test_mixed_fr_matrix_group`: accuracy 0.70 or more, and zero confident errors (no confident Tunisian on a
    French sentence);
  - `test_mixed_aeb_matrix_group`: accuracy 0.70 or more;
  - `test_no_confident_error_on_short_empty_emoji_url`;
  - `test_confident_error_rate_overall` at 0.05 or less;
  - `test_report_groups_by_kind_and_is_self_test`;
  - `test_reverse_cases_with_wrong_model` (round-2 ruling 4). `evaluate_detection(items, use_model=True)` runs
    with a stand-in on `modules.inference.contract.decide`. The stand-in returns 0.99 for the wrong language: `aeb`
    on `mixed_fr_matrix` items, and `fr` on `mixed_aeb_matrix` items. Both groups must have zero
    `confident_errors`. The report says `path="code_and_model"`.
- **Lexicon rule:** if a threshold fails, U11 may add general high-frequency letter-only words to the `LATN` and
  `ARAB` cue lists. It must never touch `ARABIZI_WORDS` entries, never copy a sentence's rare words, never edit the
  sentences file and never lower a threshold. If a threshold still fails, it stops and reports the figures for a
  ruling.
- **Done when:** `cd platform && pytest modules/language/tests/test_accuracy.py modules/language/tests/test_lexicon.py -rs`
  is green.

### U12: Fake-provider wiring test and documentation

- **Module:** `platform/modules/language` (plus the root `README.md`)
- **Depends on:** U3, U8, U9, U10, and U11. U12 runs after U11's lexicon is final, so its tests never read a
  lexicon that is still being edited (round-2 ruling 5).
- **Files:** `tests/test_inference_wiring.py`, `README.md` (module, new, in French), `/README.md` (lines 29 and
  219 only).
- **Change:**
  - The subprocess route in "How the model paths are tested": a tmp registry, then `sys.executable -c <script>`
    with `cwd=platform`, `PYTHONPATH=platform`, the four `INFERENCE_*` variables and a 60 s timeout. The script
    prints one JSON line.
  - The module README states:
    - the functions;
    - R1 to R11 in prose, with the unit table;
    - the data-level rule;
    - the budgets;
    - the `to_confirm` constants and thresholds;
    - that the lexicons and sentences were written without a native reader (review order: Libyan, Algerian, then
      the Arabizi spelling);
    - the known limits: the conservative Arabizi baseline, words-as-numbers not checked, meaning not checked,
      `12 300` read as one number, and an ambiguous separator kept exactly;
    - the follow-up: wiring into `python -m app.evaluation` once #102 is merged.
  - The root README moves `language` out of the stub lists.
- **Tests:** `tests/test_inference_wiring.py`:
  - `test_unscripted_decide_through_fake_provider`;
  - `test_unscripted_generate_rewrite_rejected_original_kept`;
  - `test_disabled_model_gives_unavailable_not_exception`;
  - `test_internal_model_with_unlabelled_text_is_blocked`;
  - `test_conversion_baseline_without_model`.
- **Done when:** `cd platform && pytest modules/language/tests/test_inference_wiring.py -rs` is green.

File counts: every unit touches at most four files. U11 has three, one of them conditional, and U3 has four, two
of them single-line edits.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4, U5, U6, U7 | No dependency between them. The file sets are disjoint: contract and service; port; registry and the two inference tests plus `test_registry_tasks.py`; tokens; normalize; lexicon; sentences. U2 and U4 do not import the contract or the lexicon at runtime. |
| 2 | U8, U9 | Each needs only wave 1. Disjoint files: detection and arabizi, with their tests. |
| 3 | U10 | Needs U8, for the language check. |
| 4 | U11 | Needs U7 and U8. It runs alone, after U10, because it is the only unit allowed to edit `lexicon.py`. No other unit's tests run while the lexicon may change. |
| 5 | U12 | Needs U3, U8, U9, U10 and U11. It reads the final lexicon (round-2 ruling 5: the five-wave option was chosen, so U11 keeps its bounded right to tune the lexicon). |

## Test strategy

- **Three points of truth.** Rules R1 to R11 are written here. The tests assert the plan's exact cases: the
  reviewer counterexamples, the R4 rows and the R7 rejections. The code implements them.
- **Blind sentences.** The sentences (U7) are written without the lexicon (U6), and include the reverse mixed
  cases. The accuracy is still a self-test, labelled so in the report object and the README.
- **Commands.** Each unit runs only its own files. The wave gate is
  `cd platform && lint-imports && pytest -rs`, with `AFI_TESTS_FORBID_SKIPS=1`.
- **No database, no Redis, no live model call.** The subprocess test uses the memory meter and no cache.
- **Time-bound tests** use generous bounds: 0.2 s budgets against 1.0 s assertions, and 2.0 s for 200 000
  characters.
- **Not deterministic, out of reach:** real dialect accuracy, Arabizi spelling quality and real-model rewrite
  quality. These need a native reader and the evaluation sets.

## Edge cases

- Empty, whitespace, emoji only, digits only, URL only: `language=None` with no model call; the conversion leaves
  the text unchanged; the rewrite gives `empty_reply`.
- Short inputs are never high-confidence, on any path.
- **French with one Tunisian greeting:** `fr`, low confidence (R5.5). Tunisian full of French loans: `aeb`, mixed.
- **Identifiers that look like Arabizi** (`lot7`, `Lot7`, `ref3`, `html5`, `bonjour2`, `covid19`, `m2`): protected
  and counted as facts (R2).
- **Numbers whose meaning changes without changing digit groups:** grouping turned decimal, digits swapped around a
  decimal, a dropped minus, a changed currency. All are rejected (R1, R7).
- **A rewrite in the wrong language with the same script and facts:** `wrong_language`. An unchanged output:
  `unchanged_output`.
- **A refinement that changes the digit script of a protected number:** rejected (R11).
- **A minus after `=`, `(`, `:`, `/` or a quote** is a sign (`balance=-10 TND` is not equal to `balance=10 TND`).
  A hyphen after a letter or a digit is a joiner (R1.6).
- **Accented or non-Latin identifiers** (`réf3`, `Zürich2`, `İstanbul34`, `ب500`) are protected whole (R1.3).
- **A confident wrong model choice on mixed or short input** is capped, or overruled by strong code evidence
  (R6).
- **Inference down, blocked, slow or saturated:** the code answer or the original, flagged, within the budget.
- A megabyte of input: detection reads 10 000 characters, conversion is linear, and the rewrite refuses beyond
  4 000 characters (`too_long`).

## Project rules

- **Numbers from code.**
  - Confidence, script, protected tokens and every acceptance check are code. A model chooses only among
    code-allowed codes, and its probability is reported as the model's.
  - A model can never change a number in a reply: R1 and R7 compare canonical whole values, with sign, separators
    and unit.
  - No deadline, penalty, threshold or risk score is touched.
- **Humans decide.** Not touched: no award, approval, signature, notification or payment.
- **Data protection.**
  - All calls go through `modules.inference.contract` by task name.
  - The caller's level passes unchanged, and a missing level means local only (R9).
  - There is no redaction here (the guards wiring), and no text in logs.
- **Documents are data.** R10, with code validation of every output.
- **Citations.** Not touched.
- **Languages.** Code is in English and the README in French. Screens handle RTL.
- **No cross-module import.** Only `modules.inference.contract` and `kernel.*` are imported. This is checked by
  `test_no_internal_inference_import` and by `lint-imports`.
- **No API key, no AFI data.**

## Interaction surface

- **Consumers of the language contract:** none today (`platform/pyproject.toml:65` only).
  - `platform/app/api.py:16-37` reads `health()`, and `ok` is accepted by `app/tests/test_api.py:20`.
  - Removing `translate` breaks nobody.
  - Future consumers: Dalila agent (#30), voice (#13), Rassed legal assistant (#49).
- **Inference:**
  - `registry.yaml` gets three appended lines.
  - `tests/test_registry.py:17` and `tests/test_runtime.py:112` get one assertion each.
  - The guards-wiring branch edits these two test files too, so a one-line merge conflict is expected. That
    branch's other files (`service.py`, `runtime.py`, `gate.py`, `registry.py`, `contract.py`,
    `adapters/base.py`, `kernel/config.py`) are untouched.
  - The open pull requests touch none of this plan's files: #101 is `guards/**`, and #102 is `app/evaluation/**`,
    `eval/**`, `.dockerignore` and `Dockerfile`.
- **Schema, roles, events, screens:** none. `SCHEMA` stays None, and there is no route.
- **Inference cache:** public and internal decide and rewrite calls may be cached by inference. Confidential and
  unlabelled calls never are.
- **CI:** no new service, no workflow change.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: thresholds (U11) and tuning constants (R5, R7, R8, R11) are proposals marked `to_confirm`, to be
  set with the evaluation sets after #102.
- Non-blocking: lexicons and sentences are written without a native reader. `arq` and `ayl` get the lowest
  proposed threshold.
- Non-blocking: Algerian and Libyan in Latin script are not supported (ruling 1).
- Non-blocking: the conservative Arabizi rule (R2) means unknown Arabizi words stay in Latin in the baseline. It
  also means a model rewrite into `aeb-Latn` that uses Arabizi words missing from the lexicon is rejected as
  `facts_changed` (an added identifier), and the original is returned. This is the fail-safe direction; a larger
  lexicon or a model refinement improves it.
- Non-blocking: ruling 3 is met with the subprocess fake-provider route plus contract-typed stand-ins (see above).
  A scriptable test hook belongs to an inference follow-up.
- Follow-ups for the dispatcher to file:
  - wire `evaluate_detection` into `python -m app.evaluation` once #102 merges, adding a language-detection task;
  - optionally, the inference test hook.
- Open blocker issues: none (#5 is closed).

## Verification

1. **Wave gates:** `cd platform && lint-imports && pytest -rs`, with `AFI_TESTS_FORBID_SKIPS=1`.
2. **The real path, with no model configured,** in a Python shell from `platform/`:
   - `from modules.language import contract as c`;
   - `c.detect("chnowa el prix mta3 TEST-A-07 ya5i?")` gives `aeb`/`Latn`, `mixed=True`, `decided_by="code"`;
   - `c.detect("Bonjour 3aslema, je voudrais connaître les horaires du guichet")` gives `fr` with
     `low_confidence=True`;
   - `c.arabizi_to_arabic("n7eb nchouf lot7 TEST-A-07 b 250 TND")` leaves `lot7`, `TEST-A-07` and `250 TND`
     byte-identical;
   - `c.fact_tokens("-10 ; 1 500,75 DT")` gives `["num:-10", "num:1500.75 TND"]`;
   - `c.rewrite_reply("Le lot TEST-A-07 ouvre le 12/03/2026.", "ar", "Arab")` returns the original with
     `reason` `unavailable` or `blocked`;
   - `curl localhost:8000/health/language` shows `ok`.
3. **Signals of a regression:**
   - a rewrite accepted with a different canonical fact multiset, or in a confidently different language;
   - any exception escaping `detect`, `arabizi_to_arabic` or `rewrite_reply`, other than `ValueError` for an
     invalid target pair;
   - `/health` degraded by `language`.

## Out of scope

- The evaluation command wiring (#102 is unmerged).
- Redaction (the guards wiring).
- Speech.
- Persistence.
- Algerian and Libyan Arabizi.
- Spelling correction.
- Document translation.
- Any inference edit beyond the three registry lines and the two assertions.

## Design review

Audit round 1: Codex `gpt-6.1-sol`, effort `max`, read-only. Both reports were valid.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT

**Raised and fixed** (with the decision-maker's rulings):

1. **Blocker, both reviewers: the registry append broke `test_registry.py:17` and `test_runtime.py:112`** (exact
   task count). The permitted edits under inference now include one assertion in each, rewritten to require the
   inference-owned tasks rather than an exact count. U3 owns them. The overlap with the guards-wiring branch is
   stated.
2. **Blocker, both reviewers: identifiers qualified as Arabizi** (`lot7`, `Lot7`, `ref3`, `html5`, `bonjour2`);
   `lot7` changed to `lot9` passed. The structural digit-as-letter rule was removed. A letter-digit token is now
   an identifier, protected and counted as a fact token, unless it is in `ARABIZI_WORDS` (R2). The lexicon is
   tested against identifier shapes and foreign words. The tests use exactly the reviewers' tokens, plus
   `TEST-A-07`, `m2`, `covid19`, `3aslema` (converted) and `sba7` (converted only if in the lexicon). The
   conservative baseline is stated as a known limit.
3. **Blocker, both reviewers: changed numbers passed** (`١٬٥٠٠` against `١٫٥٠٠`, `١٢٫٥٠` against `٥٠٫١٢`,
   `-10` against `10`, `100 TND` against `100 EUR`). Numbers are now one whole signed token with separators read
   together. The canonical value distinguishes decimal from grouping, keeps an ambiguous separator exactly, and
   carries an attached unit from a closed table (R1). `test_numbers.py` and `test_rewrite.py` cover each reviewer
   case in both directions.
4. **Major, both reviewers: one Tunisian cue made a long French sentence confidently Tunisian.** The
   code-switching rule now needs 2 distinct cues or a 0.5 share. Otherwise the result is mixed and capped at 0.5,
   so low confidence. Scores count distinct cue types. The sentences add `mixed_fr_matrix` (labelled `fr`) and
   `mixed_aeb_matrix`, reported as their own groups, with zero confident errors required on `mixed_fr_matrix`.
5. **Major, both reviewers: a wrong-language rewrite in the right script passed.** R7 now runs code-path detection
   on the output (`wrong_language`) and rejects byte-identical output (`unchanged_output`).
   `test_rewrite_language.py` covers it.
6. **Major, red team: the refinement could change a protected token's bytes** (`١٢` to `12`). R11 now requires
   the raw protected tokens to match the baseline byte for byte. `test_refinement_changing_digit_script_rejected`
   covers it.
7. **Major, audit: a unit's gate ran the whole test directory during its wave.** Every unit's **Done when** now
   names only its own files. The full suite and `lint-imports` are the wave gate.
8. **Minor, audit: two units had six files.** Units were re-cut to at most four files each (now 12 units).
   Rewrite moved to its own wave because it depends on detection, and evaluation follows it.

**Raised and rejected:** none.

**Could not be checked:** the actual accuracy, the timing bounds and the executor clean-up behaviour. They depend
on code that does not exist yet, and the tests named above check them at build time.

### Audit round 2 (last round)

Codex `gpt-6.1-sol`, effort `max`, read-only. Both reports were valid. Both reviewers checked that the variety
codes agree with `eval/languages.yaml` on main, that the registry additions validate, and that `lint-imports`
passes.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT

There is no third round. The decision-maker ruled on each finding, and the plan now carries each ruling with a
test.

**Raised and fixed:**

1. **Blocker, both reviewers: the lexicon unit contradicted itself.** `n7eb` was required, while the prefix `n`
   followed by a digit was forbidden. Ruling: the required Tunisian entries win.
   - `IDENTIFIER_PREFIXES` is now a closed list of prefixes of at least two letters.
   - An identifier shape is a prefix followed by digits only, or a foreign-list word with digits appended
     (`identifier_shaped`).
   - Tests in U6: `test_arabizi_words_are_not_identifier_shaped`,
     `test_identifier_rule_catches_planted_entries` (shown to fail on a planted `lot7`),
     `test_required_entries_are_not_identifier_shaped`, `test_required_entries_present` and
     `test_no_single_letter_prefix`.
2. **Blocker, both reviewers: a minus after `=` was dropped.** `balance=-10 TND` equalled `balance=10 TND`.
   Ruling: R1.6 is now stated positively. A minus before a digit is a sign unless the character before it is a
   run character.
   - Tests in U4: `test_sign_after_non_run_character` (the reviewers' pair, `(-10)`, `x=-10`, `a:-5`, U+2212 and
     Arabic digits) and `test_hyphen_after_run_character_is_not_sign` (`TEST-A-07`, `3-4`, `2026-11-27`,
     `ب-10`).
3. **Major, red team: accented identifiers were half-protected** (`réf3` and `néf3` both gave `id:f3`). Ruling:
   runs use letters and digits of every script, combining marks included, found by a linear scanner, and the whole
   run is the token (R1.3, R1.8). The consequence for `ب500` is stated as fail-safe.
   - Tests in U4: `test_accented_identifiers_whole` (`réf3`, `néf3`, `Zürich2`, `İstanbul34`),
     `test_arabic_letter_plus_digit_is_whole_id` and `test_combining_mark_stays_in_run`.
4. **Major, audit: the model path bypassed the mixed cap.** Ruling: the code's caps bind every path. The model
   can only break ties inside the cap. A contradicting choice against strong code evidence (score at least 3 and
   share at least 0.6) is recorded in `model_choice`, with `model_status="overruled"`, and is not adopted (R6).
   - Tests in U8, with stand-ins returning 0.99 for the wrong language: `test_model_cannot_lift_mixed_cap`,
     `test_model_cannot_overturn_strong_code_evidence`, `test_reverse_mixed_aeb_with_wrong_model` and
     `test_model_breaks_tie_within_cap`.
   - Test in U11: `test_reverse_cases_with_wrong_model`, on the labelled reverse cases with the model path
     enabled.
5. **Major, audit: in the last wave, U11 could edit the lexicon while U12's tests read it.** Ruling: the
   five-wave option was chosen. U11 runs alone in wave 4 and keeps its bounded tuning right. U12 runs in wave 5
   and depends on U11.

**Raised and rejected:** none.

**Could not be checked:** the same as round 1, plus the suite after the dispatcher's rebase onto the current main
(guards, audit, evaluation sets and web shell merged since this branch was cut).
