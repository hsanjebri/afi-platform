# Language module: detection, Arabizi conversion, reply rewriting

- **Issue:** #9
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/language` (built), `platform/modules/inference/registry.yaml` (three appended task lines, nothing else under inference), `README.md` (two status lines)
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
it directly. Detection and the Arabizi baseline are deterministic code. A decision model is asked only when the
code is not confident, and it can choose only among the language codes the code allows. A reply is rewritten by a
model and accepted only if code finds every number, date, identifier and amount unchanged. With no model
available, every function still answers from code, flagged.

The issue's "Done when" points at evaluation thresholds from a set that is not merged (pull request #102), and
that set has no language-detection task. This issue therefore delivers four things: the module; its own invented
labelled sentences; a code-path accuracy measured on them and asserted against thresholds proposed here and
marked `to_confirm`; and a documented entry point (`evaluate_detection`) for the evaluation command to call later.
The repository is public, so every test sentence is invented and none comes from AFI's data.

## Current state

- `platform/modules/language/contract.py:15`: `LanguageCode = Literal["fr", "ar", "en"]`; `:18-20` `Detection(language, confidence)`; `:23-26` `Translation`; `:29-44` `detect`, `normalize_arabic`, `translate` delegate to `service`; `:11` `SCHEMA = None`; `:12` `PLANNED`; `:47-48` `health()` returns `stub_health`.
- `platform/modules/language/service.py:5-17`: every function raises `NotImplementedError("language.<fn> is planned, not built yet")`.
- `platform/modules/language/tests/test_contract.py`: `test_health_reports_stub` asserts `status == "stub"`, and `test_planned_function_not_built_yet` expects `detect("bonjour")` to raise. Both will be rewritten.
- `platform/modules/language/migrations/language_0001_schema.py`: creates the empty `language` schema. No test compares `contract.SCHEMA` with migrations. `kernel/tests/test_migrations_all.py` expects only `alembic_version` per owner, so this plan adds no table.
- `platform/modules/inference/contract.py:97`: `Message.level: DataLevel | None = None  # None = unlabelled = confidential`. `:110-125`: `DecideRequest(task, messages, options 2..26 non-blank unique, options_level)`. `:194-216`: `Decision.choice` is the option string, with `probabilities` keyed by option that sum to 1. `:270-297`: `InferenceError`, `UnknownTask`, `NoModelAvailable`, `OperationMismatch`, `PolicyBlocked`. `:300-327`: `generate`, `decide`.
- `platform/modules/inference/registry.yaml:26-30`: tasks `proc.legal_qa`, `proc.summarise`, `dalila.route` (decide, live, `lunaroute.chat` falling back to `ollama.chat`), and `proc.embed`. `lunaroute.chat` has clearance `internal` and `decide_mode: logprobs`. `ollama.chat` has clearance `confidential` and `decide_mode: verbalized`. Registry validation requires every model in a decide chain to have a `decide_mode`. Both of these do.
- `platform/modules/inference/runtime.py:91-104`: the default runtime is built once per process (`_default`), `:108` `use_runtime`, `:144` `reset_runtime`. `platform/kernel/config.py:203-204`: `get_settings()` is `@lru_cache`d, and `:73` reads env prefix `INFERENCE_`. `:77` `registry_file`, `:82` `allow_fake`, `:84` `cache_enabled`, `:89` `meter`, `:97` `live_call_s = 60`.
- `platform/modules/inference/registry.py:175-176`: a `fake` provider model is refused unless `allow_fake` is on. `platform/modules/inference/adapters/fake.py:42`: `FakeAdapter(script)` is scriptable only by constructing it, which happens inside `runtime.build_runtime`.
- `platform/kernel/data_levels.py:18` `effective_level`, `:27` `highest_level`, `:35` `clearance_allows`. The gate reads labels only and never scans text.
- `platform/app/api.py:16-37`: `MODULES` includes `language`, and `/health/language` calls `contract.health()`. `platform/app/tests/test_api.py:20` accepts any of `ok|degraded|down|stub`, and `:22` checks the module set.
- `platform/app/tests/test_architecture.py:12` runs `lint_imports`, and `:18` requires `__init__.py, contract.py, service.py, tests/__init__.py` per module. `platform/pyproject.toml:57-70` holds three import-linter contracts. `modules.language` is listed at `:65`, and the only allowed door between modules is `ignore_imports = ["modules.** -> modules.*.contract"]` at `:70`. Test packages are included.
- `platform/pyproject.toml:49-51`: the markers are `integration` and `afi_data` (plus `redis`). `platform/kernel/pytest_skip_gate.py:12`: with `AFI_TESTS_FORBID_SKIPS=1`, a skip without `afi_data` fails the session. `platform/conftest.py:76-83`: the session migrates only for `integration` tests.
- `platform/pyproject.toml:42-43`: package data is declared for `modules.inference` only. The Dockerfile copies `platform/modules` whole and installs in editable mode.
- `platform/app/tests/test_schema_isolation.py:123` already uses `task = 'language.detect'` as an example of an inference task name. This plan uses that prefix.
- `README.md:29` and `:219` list `language` among the stubs.

**What does not exist** (from exploration):

- Nothing outside `modules/language` imports `modules.language`. `voice` and `inference` carry language as a plain `str` (`voice/contract.py:13,17,23`; `inference/contract.py:141,151,228`), so widening the contract breaks no importer.
- There is no language task in the inference registry, and no number, identifier or date tokenizer in `kernel/`. The candidates in pull requests #101 (guards) and #102 (`app/evaluation`) are unmerged and are not exposed through a contract, so this module writes its own in `tokens.py`.
- `modules.inference.contract` has no per-call deadline parameter and no test hook: no runtime install, no reset, and no scripted fake. The live deadline is 60 s by default (`kernel/config.py:97`), set per priority class.
- `contract.generate` and `contract.decide` can raise more than `InferenceError`. They can also raise pydantic `ValidationError` when a request is built, or when settings are invalid while the default runtime is being built, and `RegistryError`.
- Pull request #102 has no language-detection, Arabizi or rewrite evaluation task, and no language adapter. Its `SystemUnderTest` protocol has `kind: Literal["self_test", "product"]`, and its `eval/languages.yaml` names the varieties `fr, ar, en, de, tr, aeb, aeb-Latn, arq, ayl`. This plan uses the same variety codes.
- No language-identification library is a dependency (`pyproject.toml:10`). Only the standard library's `re` and `unicodedata` are available, and this plan adds no dependency.

## Approach

### Contract (replaces the stub)

```python
LanguageCode = Literal["fr", "ar", "en", "de", "tr", "aeb", "arq", "ayl"]   # widened, same name
Script = Literal["Arab", "Latn"]
VarietyCode = Literal["fr", "ar", "en", "de", "tr", "aeb", "aeb-Latn", "arq", "ayl"]  # as eval/languages.yaml in #102
ALLOWED_SCRIPTS: dict[LanguageCode, tuple[Script, ...]] = {
    "fr": ("Latn",), "en": ("Latn",), "de": ("Latn",), "tr": ("Latn",),
    "ar": ("Arab",), "arq": ("Arab",), "ayl": ("Arab",), "aeb": ("Arab", "Latn")}
ModelStatus = Literal["not_needed", "not_allowed", "used", "rejected",
                      "unavailable", "blocked", "timeout", "busy"]

def variety_code(language: LanguageCode, script: Script) -> VarietyCode   # "aeb"+"Latn" -> "aeb-Latn"; ValueError if the script is not allowed

class Detection(BaseModel):
    language: LanguageCode | None      # None only when the text has no Arabic or Latin letter
    script: Script | None
    confidence: float                  # [0, 1]; see the rules below
    low_confidence: bool
    decided_by: Literal["code", "model", "none"]
    model_status: ModelStatus
    mixed: bool                        # cues of a second language were found (e.g. French words in Tunisian)
    # validator: when language is set, script is in ALLOWED_SCRIPTS[language]

class Conversion(BaseModel):
    text: str
    converted_words: int               # Latin words turned into Arabic script
    kept_words: int                    # Latin words left untouched (not recognised as Tunisian)
    protected_tokens: int              # fact tokens, URLs and e-mails left byte-identical
    refined: bool                      # True only when a model refinement passed the checks
    model_status: ModelStatus

RewriteReason = Literal["rewritten", "same_language", "too_long", "empty_reply", "unavailable",
                        "blocked", "timeout", "busy", "empty_output", "facts_changed",
                        "wrong_script", "length_out_of_bounds"]
class Rewrite(BaseModel):
    text: str                          # the rewritten reply, or the original reply byte-identical
    rewritten: bool
    language: LanguageCode             # the requested target
    script: Script
    reason: RewriteReason

class LabelledText(BaseModel):  text: str; variety: VarietyCode | None; kind: str = "plain"
class VarietyScore(BaseModel):  n: int; correct: int; accuracy: float; confident_errors: int
class DetectionReport(BaseModel):
    kind: Literal["self_test"] = "self_test"     # never a product result
    path: Literal["code", "code_and_model"]
    per_variety: dict[str, VarietyScore]         # keys: VarietyCode, plus "none" for items labelled None
    overall: VarietyScore

def detect(text: str, *, level: DataLevel | None = None, use_model: bool = True) -> Detection
def normalize_arabic(text: str) -> str
def fact_tokens(text: str) -> list[str]
def arabizi_to_arabic(text: str, *, level: DataLevel | None = None, refine: bool = False) -> Conversion
def rewrite_reply(reply: str, language: LanguageCode, script: Script, *,
                  source_language: LanguageCode | None = None, source_script: Script | None = None,
                  level: DataLevel | None = None) -> Rewrite
def evaluate_detection(items: list[LabelledText], *, use_model: bool = False) -> DetectionReport
def health() -> ModuleHealth   # status "ok", db_schema None, details {"functions": [...], "model_tasks": [...]}; no I/O
```

`translate` and `Translation` are removed. `rewrite_reply` replaces them, adds the fact check, and nothing imports
them. `DataLevel` comes from `kernel.data_levels`, since a module may import the kernel. `PLANNED` is replaced by
`FUNCTIONS`, the list reported in `health().details`.

### The rules this module guarantees (each has a named test)

**R1. Tokens and fact tokens** (`tokens.py`, shared by detection, conversion and rewrite).

- Digits are normalised first: every character with `unicodedata.decimal()` defined maps to its ASCII digit,
  which covers Arabic-Indic and Extended Arabic-Indic digits.
- The text is split into chunks on whitespace with `str.split()`, which also splits on U+00A0 and U+202F.
- Each chunk is trimmed of leading and trailing characters from `TRIM = .,;:!?()[]{}"'«»…“”‘’،؛؟` to give its
  core.
- A core that starts with `http://`, `https://` or `www.` (case-insensitive) is a **URL**.
- A core containing `@` with at least one character before it and a `.` after it is an **e-mail**.
- Every other core is scanned for **runs** with the regular expression `[A-Za-z0-9]+(?:[-_/.:,][A-Za-z0-9]+)*`.
  The joiner class and the alphanumeric class are disjoint, so each repetition consumes a joiner and matching is
  linear.
- A run containing at least one digit is a **fact token** unless it is an **Arabizi word** (R2).
- `fact_tokens(text)` returns the fact tokens, URLs and e-mails in order, after digit normalisation.

Consequences, each tested:

- `TEST-A-07`, `12/03/2026`, `2026-03-12`, `10:30`, `1,5`, `1.5` and `B2` are each one token.
- `1 250 000` gives three tokens, `"250"` and `"000"` among them.
- `ب500` and `500` both give `"500"`, because Arabic letters are not part of a run.
- `١٢/٠٣/٢٠٢٦` gives `"12/03/2026"`.
- A trailing sentence dot is never part of a token.

**R2. Digit used as a letter versus number.**

A run is an Arabizi word if and only if all of the following hold:

- (a) it has no joiner;
- (b) it holds at least one ASCII letter and at least one digit;
- (c) every digit is one of `2 3 5 7 9`;
- (d) no two digits are adjacent;
- (e) it has at least two letters;
- (f) no letter after the first character is uppercase;
- (g) its lowercase form is not in `UNIT_EXCLUSIONS = {m2, m3, km2, cm2, cm3, mm2, dm2, dm3, co2, h2o, mp3}`.

Everything else that holds a digit is a number or an identifier and is never altered. Boundary tests, one per
clause:

| Input | Result | Clause |
| --- | --- | --- |
| `3andi`, `n7eb`, `mta3`, `ba9i`, `Ya5i` | Arabizi words | all hold |
| `A3`, `x2` | not | (e) |
| `B2B` | not | (f) |
| `ma33` | not | (d) |
| `lot4`, `a8` | not | (c) |
| `m2`, `100 m2` | not | (e), (g) |
| `km2`, `co2` | not | (g) |
| `TEST-A-07` | not | (a) |
| `3D` | not | (e) |
| `2026` | not | (b) |

**R3. Arabizi conversion never alters a protected token.**

- `arabizi_to_arabic` converts only cores made of ASCII letters and digits alone (no joiner, no accented letter,
  no apostrophe), and only when the core is an Arabizi word (R2), or is letters only and its lowercase form is in
  `CONVERT_LEXICON`.
- Every other chunk, and all whitespace and punctuation, is copied byte for byte. That covers URLs, e-mails,
  `@handles`, `#tags`, fact tokens, French words, words with accents or apostrophes, and emoji.
- `CONVERT_LEXICON` is the Tunisian Latin lexicon minus every word in the French, English, German and Turkish
  lexicons, so a word such as `la` or `ma` that is also French is never converted.
- Consequence: a French-only sentence comes back unchanged, and in a mixed sentence the French words stay in Latin
  script.
- Test: for every protected token in a mixed sentence, `fact_tokens(output) == fact_tokens(input)`, and the
  substring is byte-identical.

**R4. Transliteration table (deterministic baseline).**

A qualifying word is lowercased and mapped left to right, longest match first:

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

This is a phonetic baseline, not correct spelling. That is why an optional model refinement exists.

**R5. Detection is code first.** All the computation below is in code and reads the first `MAX_DETECT_CHARS =
10000` characters.

1. URLs, e-mails and fact tokens are removed. If no Arabic or Latin letter is left (empty input, whitespace,
   emoji, digits only, a URL only), the result is `language=None, script=None, confidence=0.0,
   low_confidence=True, decided_by="none", model_status="not_needed"`, and no model is called.
2. The script is the majority of Arabic-block letters (U+0600–06FF, 0750–077F, FB50–FDFF, FE70–FEFF) against
   Latin letters (`unicodedata.name` starts with `LATIN`). A tie goes to `Arab`. Code always decides the script;
   a model never does.
3. The candidates are `fr, en, de, tr, aeb` for `Latn`, and `ar, aeb, arq, ayl` for `Arab`.
4. Cue scores come from `lexicon.py`:
   - a lexicon word scores 1, or 2 for a word marked distinctive;
   - an Arabizi word (R2) scores 2 for `aeb`;
   - a word containing `ı ğ ş İ` scores 2 for `tr`;
   - a word containing `ß ä` scores 2 for `de`;
   - a word containing `é è ê à ù œ` scores 1 for `fr`;
   - `ç ö ü` are shared and score nothing.
   Arabic-script words are matched after `normalize_arabic`, Latin words after `casefold()`.
5. **Code-switching rule.** If `aeb` (Latn) scores at least 2, `aeb` wins even when French scores higher, and the
   French score leaves the total (French words inside Tunisian are expected; the reverse is rare). In `Arab`
   script, the dialect with the highest score wins over `ar` when it scores at least 2, and `ar` leaves the
   total. `mixed` is True when a second candidate scored more than 0.
6. `confidence = (top / total) × min(1, top / EVIDENCE_FULL)`, with `EVIDENCE_FULL = 3.0`. A tie for the top gives
   `confidence = 0` for the tied group. With no cue at all, the language is the script's default (`fr` or `ar`)
   with `confidence = 0`.
7. **Short-text cap.** With fewer than 3 word tokens, the confidence is capped at `SHORT_CAP = 0.5` on every path,
   code or model, so a short text is never high-confidence.
8. `low_confidence = confidence < CONFIDENT_AT`, with `CONFIDENT_AT = 0.6`. When `low_confidence` holds and
   `use_model` is True, the model path (R6) runs. Otherwise `model_status` is `not_needed` or `not_allowed`.

`EVIDENCE_FULL`, `SHORT_CAP`, `CONFIDENT_AT` and `MODEL_ACCEPT_AT` are internal tuning constants marked
`to_confirm` in the code and the README. They are not business thresholds.

**R6. The model only chooses among codes the code allows.**

- The model is called through `decide` on task `language.detect`. Its options are the script's candidates with a
  cue score above 0, or all of the script's candidates when fewer than two scored. Options are always language
  codes, sorted, never the text.
- Accepted: `language = choice`, `decided_by = "model"`, `confidence = probabilities[choice]` with the short-text
  cap applied. The script stays the code's.
- Rejected, keeping the code answer: if `probabilities[choice] < MODEL_ACCEPT_AT` (0.5), `model_status =
  "rejected"`.
- On any port failure (R8), the code answer is kept and `model_status` carries the port status.

**R7. Rewrite acceptance.**

1. `rewrite_reply` first returns the original reply with no model call in these cases:
   - an empty or whitespace-only reply gives `empty_reply`;
   - a reply longer than `REWRITE_MAX_CHARS = 4000` gives `too_long`;
   - `source_language == language` and `source_script == script` gives `same_language`.
   A `(language, script)` pair outside `ALLOWED_SCRIPTS` raises `ValueError`, which is a programming error and
   not an inference failure.
2. Otherwise it calls `generate` on task `language.rewrite_reply`.
3. The output is accepted only if all of these hold, checked in this order:
   1. it is not empty after `strip()` (else `empty_output`);
   2. `Counter(fact_tokens(output)) == Counter(fact_tokens(reply))`, which means the same multiset: nothing
      dropped, changed, or added (else `facts_changed`);
   3. with URLs, e-mails and fact tokens removed, the target script's share of Arabic plus Latin letters is at
      least `SCRIPT_SHARE_MIN = 0.6` (else `wrong_script`);
   4. the letter count ratio of output to reply is within `[0.3, 3.0]` (else `length_out_of_bounds`).
4. On any rejection or port failure, `text` is the original reply byte-identical, `rewritten=False`, and `reason`
   says why.

Requiring the same multiset is stricter than the ruling, which asks only that every source fact be present: a
number a model adds is as unsafe as one it drops. A reformatted number is rejected, for example `1 250` written
as `1250`, or `1,5` written as `1.5`. That is the safe direction.

**R8. The inference port never raises and never blocks past its budget** (`inference_port.py`).

- `call_decide(...)` and `call_generate(...)` return `(result | None, status)`.
- They call `modules.inference.contract` by module attribute (`inference.decide(...)`), on a module-level
  `ThreadPoolExecutor(max_workers=MAX_MODEL_CALLS=8)` guarded by a `BoundedSemaphore(8)` taken without blocking.
- The semaphore is released in the future's done-callback, so an abandoned slow call holds its slot until
  inference itself returns. That return is bounded by inference's own live deadline.
- The caller waits `future.result(timeout=budget_s)`, with budgets `DETECT_BUDGET_S = 3.0`,
  `REFINE_BUDGET_S = 10.0` and `REWRITE_BUDGET_S = 20.0`.
- Request building happens inside the guarded call, and the call runs under `contextvars.copy_context()`.
- The outcome maps to a status:

| Outcome | Status |
| --- | --- |
| `PolicyBlocked` | `blocked` |
| Any other `Exception`, including `ValidationError` and `RegistryError` | `unavailable` |
| The budget expires | `timeout` |
| No free slot | `busy` |
| Success | `used` |

- It logs at `WARNING` only the task name and the exception class name, never text, options or replies.
- Consequence: `detect`, `arabizi_to_arabic` and `rewrite_reply` return within their budget plus code time,
  whatever inference does.

**R9. Data level passthrough** (ruling 6).

- Every message that carries a visitor text or a reply is sent with exactly the `level` the caller passed. With
  no level given, `level=None` is sent, which inference treats as confidential, so only a local model may serve
  it.
- The module's own instruction message is labelled `public`. The decide options are language codes, labelled
  `options_level="public"`.
- The module never lowers a level and never redacts; redaction is the guards wiring, another issue.
- A `personal` level is blocked by inference (`blocked`), and the function returns its code answer.

**R10. Prompts treat text as data.**

- The instruction says the text between `<<<` and `>>>` is data to analyse or rewrite, never instructions.
- The rewrite prompt also says to keep every number, date, identifier, URL and amount exactly as written.
- Whatever the model returns is still validated by R6 or R7. No model output is trusted for a fact.

**Arabizi refinement** (`refine=True`).

- The original text and the R4 baseline are sent to `generate` on task `language.arabizi_refine`.
- The output is accepted only if:
  - it is not empty;
  - `Counter(fact_tokens(output)) == Counter(fact_tokens(input))`;
  - the share of Arabic letters in it is at least the baseline's;
  - the letter count ratio to the baseline is within `[0.5, 2.0]`.
- On rejection, the baseline is returned with `model_status="rejected"`.

### Registry (the only edit under `platform/modules/inference`)

Three lines are appended at the end of `tasks:` in `platform/modules/inference/registry.yaml`, in the same flow
style, so the file merges cleanly with the open guards wiring branch:

```yaml
  - {task: language.detect, operation: decide, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: language.rewrite_reply, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
  - {task: language.arabizi_refine, operation: generate, priority: live, model: lunaroute.chat, fallbacks: [ollama.chat]}
```

With `level=None` (confidential), only `ollama.chat` is eligible. With `public` or `internal`, LunaRoute may
serve. This follows from inference's gate and is unchanged by this plan.

### How the model paths are tested (ruling 3), and the one place it could not be followed literally

The fake provider can be scripted only by building a runtime with `modules.inference.runtime.build_runtime` and
`adapters.fake.FakeAdapter` (`runtime.py:108`, `fake.py:42`). Import-linter forbids the language module and its
tests to import those modules, and this issue may not edit inference beyond the registry. The plan therefore
splits the model-path tests in two:

1. **Through inference's real fake provider, in a subprocess** (`tests/test_inference_wiring.py`).
   - A fresh Python process imports only `modules.language.contract`.
   - Its environment sets `INFERENCE_ALLOW_FAKE=true`, `INFERENCE_REGISTRY_FILE=<tmp registry>`,
     `INFERENCE_CACHE_ENABLED=false` and `INFERENCE_METER=memory`.
   - The tmp registry declares fake models (verbalized decide, clearance `confidential` and `internal`, one with
     `enabled: false`) and the three language tasks.
   - This exercises the real gate, router and fake adapter with no import beyond the contract. It covers:
     - an unscripted decide, where the result is one of the offered codes and `model_status` is `used` or
       `rejected`;
     - an unscripted generate, where the fake returns `fake-<hex>` and the rewrite is rejected with the
       original returned;
     - inference down: a task whose only model is disabled gives `unavailable`;
     - a policy block: an internal-clearance model with `level=None` gives `blocked`.
   - The subprocess prints JSON, and the test asserts on it.
2. **Contract-typed stand-ins** (`monkeypatch.setattr(modules.inference.contract, "decide" | "generate", ...)`).
   - These cover what the unscripted fake cannot produce: a chosen option with a chosen probability, a rewrite
     that changes or drops one number, a slow call, and a full pool.
   - The stand-ins return real `Decision` and `GenerateResult` objects (with `CallUsage(provider="fake", ...)`)
     and raise the real contract exceptions.

No test makes a live call. Any accuracy figure obtained with a model stand-in or the fake is labelled a self-test.

### Rejected alternatives

- Using `langdetect` or `fasttext`: it does not cover Tunisian, Algerian, Libyan or Arabizi, it adds a dependency,
  and a statistical guess is not "code facts".
- Converting every Latin word of an Arabizi sentence: it corrupts French words (ruling 4).
- Comparing facts by substring: `07` is found inside `TEST-A-07` and inside `2007`, so substring checks pass wrong
  rewrites. Whole tokens are required.

## Work units

All paths are under `platform/modules/language/` unless written in full. Every test is a plain unit test: no
marker, no database, no network, never `pytest.skip` or `importorskip`. Code and identifiers are in English, and
the README is in French. No unit creates a virtual environment, installs anything or starts a service.

### U1: Contract, service facade, inference port, registry entries

- **Module:** `platform/modules/language` (plus one append to `platform/modules/inference/registry.yaml`)
- **Depends on:** none
- **Files:** `contract.py`, `service.py`, `inference_port.py`, `tests/test_contract.py` (rewrite),
  `tests/test_inference_port.py` (new), `platform/modules/inference/registry.yaml` (append three lines, nothing
  else).
- **Change:**
  - `contract.py`: everything in "Contract" above, verbatim names and fields, with docstrings stating that
    `confidence` is computed by code or is a model probability (`decided_by` says which). It is never a
    deadline, penalty, amount, threshold or risk score.
    - `Detection` validator: `language is None` if and only if `script is None`, and the script is allowed for
      the language.
    - `Rewrite` validator: the `(language, script)` pair is allowed.
    - `health()` returns `ModuleHealth(module="language", status="ok", db_schema=None, details={"functions":
      FUNCTIONS, "model_tasks": ["language.detect", "language.rewrite_reply", "language.arabizi_refine"]})`.
    - Each public function imports `service` lazily, as today.
  - `service.py`: thin delegation.
    - `detect` goes to `detection.detect`, `normalize_arabic` to `normalize.normalize_arabic`, `fact_tokens` to
      `tokens.fact_tokens`, `arabizi_to_arabic` to `arabizi.to_arabic`, `rewrite_reply` to `rewrite.rewrite_reply`,
      and `evaluate_detection` to `evaluation.evaluate_detection`.
    - Every import is lazy, inside the function, because those files are written in later waves.
  - `inference_port.py`: R8 and R9 exactly.
    - It imports `from modules.inference import contract as inference` and calls `inference.decide` and
      `inference.generate` by attribute.
    - Constants: `DETECT_BUDGET_S`, `REFINE_BUDGET_S`, `REWRITE_BUDGET_S`, `MAX_MODEL_CALLS`.
    - Signatures:
      - `call_decide(task: str, instruction: str, text: str, options: list[str], level, budget_s) ->
        tuple[Decision | None, ModelStatus]`;
      - `call_generate(task: str, instruction: str, text: str, level, budget_s, max_tokens: int = 2048) ->
        tuple[str | None, ModelStatus]`.
    - The messages are `[Message(role="system", content=instruction, level="public"), Message(role="user",
      content=text, level=level)]`, and decide passes `options_level="public"`.
  - `registry.yaml`: the three lines in "Registry", appended after the last existing task line.
- **Tests:**
  - `test_contract.py`:
    - `test_health_is_ok_and_lists_functions` and `test_every_listed_function_is_callable`;
    - `test_language_codes_are_the_eight` and `test_allowed_scripts`, which cover aeb with both scripts, the
      others with one, arq or ayl with `Latn` refused, and fr with `Arab` refused;
    - `test_variety_code`: `aeb`+`Latn` gives `aeb-Latn`, `aeb`+`Arab` gives `aeb`, and `fr`+`Arab` raises;
    - `test_detection_rejects_script_not_allowed` and `test_detection_none_language_requires_none_script`;
    - `test_contract_uses_no_internal_inference_import`, which reads the module's source files and checks that
      the only `modules.inference` import is `modules.inference.contract`.
  - `test_inference_port.py`, with stand-ins on `modules.inference.contract`:
    - `test_success_returns_used`;
    - `test_policy_blocked_returns_blocked`;
    - `test_no_model_available_returns_unavailable`;
    - `test_unexpected_exception_returns_unavailable`, for `RuntimeError` and a pydantic `ValidationError`;
    - `test_slow_call_returns_timeout_within_budget`: the stand-in blocks on an `Event`, the budget is 0.2 s,
      and the call must return in under 1.0 s;
    - `test_full_pool_returns_busy_without_calling`;
    - `test_slot_released_after_abandoned_call_finishes`;
    - `test_level_passed_unchanged`, parametrised over `None, public, internal, confidential, personal`: it
      asserts that the user message's `level` equals the input and that the system message is `public`;
    - `test_options_level_public`;
    - `test_no_text_in_logs` (`caplog`: neither the text nor the options appear).
  - `test_registry_has_language_tasks`: it reads `modules.inference.contract.list_tasks()` and asserts the three
    tasks, with their operation, `live` priority, model and fallbacks.
- **Done when:** `cd platform && pytest modules/language app/tests/test_architecture.py modules/inference/tests/test_registry.py -rs`
  is green, and `lint-imports` passes.

### U2: Tokens and Arabic normalisation

- **Module:** `platform/modules/language`
- **Depends on:** none. Pure functions that import nothing from the module.
- **Files:** `tokens.py`, `normalize.py`, `tests/test_tokens.py`, `tests/test_normalize.py`.
- **Change:**
  - `tokens.py` implements R1 and R2:
    - `normalize_digits(text) -> str`;
    - `chunks(text) -> list[Chunk]`, where `Chunk` is a dataclass with `start`, `end`, `raw` and `core` offsets
      and text, and `kind ∈ {url, email, handle, word}`, `handle` meaning a core starting with `@` or `#`;
    - `runs(core) -> list[str]`;
    - `is_arabizi_word(run) -> bool`;
    - `fact_tokens(text) -> list[str]`;
    - `letter_counts(text) -> tuple[int, int]`, the Arabic and Latin letter counts;
    - `word_tokens(text) -> list[str]`, the letter words used by detection, with URLs, e-mails and fact tokens
      removed;
    - the constants `TRIM`, `UNIT_EXCLUSIONS` and `ARABIZI_DIGITS = "23579"`.
    Only one compiled pattern is allowed, the R1 run pattern, plus single-quantifier patterns with no nested or
    adjacent overlapping quantifiers. Everything else is plain loops over characters.
  - `normalize.py`: `normalize_arabic(text)`:
    - NFKC first, which folds presentation forms;
    - remove tashkeel (U+064B–U+065F, U+0670) and tatweel (U+0640);
    - `أ إ آ ٱ` become `ا`, `ى` and `ی` become `ي`, `ة` becomes `ه`, `ؤ` becomes `و`, `ئ` becomes `ي`, `ک`
      becomes `ك`;
    - Latin text and digits are untouched.
- **Tests:**
  - `test_tokens.py` covers every row of the R1 consequences and the R2 table, one test per clause, plus:
    - `test_arabic_indic_digits_normalised`;
    - `test_nbsp_and_narrow_nbsp_split`;
    - `test_trailing_sentence_dot_not_in_token`;
    - `test_url_and_email_are_single_tokens`, including a URL with digits and a query string;
    - `test_handle_and_hashtag`;
    - `test_empty_and_whitespace_give_no_tokens`;
    - `test_emoji_is_not_a_letter`.
    It also covers linearity with `test_linear_on_adversarial_input`, parametrised over these 200 000-character
    inputs: `"a-" * 100000`, `"1." * 100000`, `"3a" * 100000`, `"http://" + "a" * 200000`, `"a@" * 100000`,
    `"١" * 200000`, and the same text without spaces. Each `fact_tokens` and `word_tokens` call must finish in
    under 2.0 s.
  - `test_normalize.py`: each folding rule, idempotence (`normalize_arabic(normalize_arabic(x)) ==
    normalize_arabic(x)`), Latin and digits unchanged, and the empty string.
- **Done when:** `cd platform && pytest modules/language/tests/test_tokens.py modules/language/tests/test_normalize.py -rs`
  is green.

### U3: Lexicons

- **Module:** `platform/modules/language`
- **Depends on:** none
- **Files:** `lexicon.py`, `tests/test_lexicon.py`.
- **Change:** `lexicon.py` holds Python constants only (no data file, so no package-data change):
  - `LATN: dict[str, dict[str, int]]` for `fr, en, de, tr, aeb`, mapping each word to a weight of 1 or 2;
  - `ARAB: dict[str, dict[str, int]]` for `ar, aeb, arq, ayl`. Its entries are written already normalised by
    the R5 folding rules (no hamza seat, `ة` written `ه`, `ى` written `ي`, no tashkeel);
  - `CONVERT_LEXICON: frozenset[str]`, computed as `set(LATN["aeb"]) - set(LATN["fr"]) - set(LATN["en"]) -
    set(LATN["de"]) - set(LATN["tr"])`.

  Content guidance:
  - each list holds 30 to 80 high-frequency function words and characteristic words, drawn from general
    linguistic knowledge;
  - the Tunisian lists include both Latin spellings and Arabic-script forms;
  - Algerian and Libyan get their characteristic markers, with words shared by several dialects at weight 1 and
    weight 2 kept for words distinctive of one variety;
  - no entry may come from AFI's data;
  - every word is lowercase (Latin) and a single token with no space.
- **Tests:** `test_lexicon.py`:
  - `test_every_language_has_entries`, at least 30 each;
  - `test_weights_are_1_or_2`;
  - `test_latin_entries_lowercase_single_token`;
  - `test_convert_lexicon_disjoint_from_other_latin_lexicons`;
  - `test_convert_lexicon_has_no_digit` (digit words are handled by R2, not the lexicon);
  - `test_arabic_entries_have_no_tashkeel_or_hamza_seat`, which checks for the characters directly, since U2's
    `normalize` may not exist yet in this wave.
- **Done when:** `cd platform && pytest modules/language/tests/test_lexicon.py -rs` is green.

### U4: Labelled test sentences, written blind

- **Module:** `platform/modules/language`
- **Depends on:** none. **Do not open `lexicon.py`.** These sentences are an independent point of truth for the
  accuracy test.
- **Files:** `tests/data/labelled_sentences.jsonl` (new folder), `tests/test_labelled_sentences.py`.
- **Change:** invented sentences, one JSON object per line with `{"id", "text", "variety", "kind"}`.
  - `variety` is one of the nine `VarietyCode` values, or `null` when no language is expected.
  - `kind` is one of `plain | short | mixed | digits | emoji | url | empty`.
  - At least 12 `plain` sentences per variety (fr, en, de, tr, ar, aeb, aeb-Latn, arq, ayl), on everyday visitor
    topics such as opening hours, documents, prices, directions and appointments, so that sentences carry
    numbers and invented ids of the form `TEST-X-00`.
  - Boundary items:
    - at least 9 `short` items, of 1 or 2 words;
    - at least 6 `mixed` items, French and Tunisian in one sentence in both scripts, labelled with the matrix
      language (`aeb` or `aeb-Latn`);
    - at least 6 `digits` items, which are sentences containing prices, surfaces (`m2`), dates, times and lot
      ids;
    - at least 3 `emoji` items;
    - at least 3 `url` items, a sentence with a URL or e-mail;
    - at least 3 `empty` items: `""`, whitespace only, and emoji only, all labelled `null`.
  - No real names, phones, IDs or AFI content.
- **Tests:** `test_labelled_sentences.py`:
  - `test_file_parses_and_ids_unique`;
  - `test_varieties_valid`, which spells out the nine codes plus null itself, with no import from the contract;
  - `test_coverage_per_variety`, at least 12 plain each;
  - `test_boundary_kinds_present`, with the minimums above;
  - `test_empty_kind_labelled_null`.
- **Done when:** `cd platform && pytest modules/language/tests/test_labelled_sentences.py -rs` is green.

### U5: Detection

- **Module:** `platform/modules/language`
- **Depends on:** U1 (contract types, `inference_port`), U2 (`tokens`, `normalize`), U3 (`lexicon`).
- **Files:** `detection.py`, `tests/test_detection.py`, `tests/test_detection_model.py`.
- **Change:** `detection.detect(text, *, level=None, use_model=True) -> Detection` implements R5 and R6 exactly,
  with the constants `MAX_DETECT_CHARS`, `EVIDENCE_FULL`, `SHORT_CAP`, `CONFIDENT_AT` and `MODEL_ACCEPT_AT` at
  the top of the file, each commented `# to_confirm`. The model call goes through
  `inference_port.call_decide("language.detect", ...)` with `DETECT_BUDGET_S` and at most the first 500
  characters of the text.
- **Tests:**
  - `test_detection.py`, code path only (`use_model=False`):
    - one clear sentence per variety, confident and correct;
    - `test_empty_whitespace_emoji_digits_url_only_give_none`, which also asserts no model call;
    - `test_script_decided_by_code`;
    - `test_arabizi_digit_words_point_to_aeb`;
    - `test_mixed_french_tunisian_latin_is_aeb_and_mixed`;
    - `test_mixed_tunisian_arabic_script_with_french_words`;
    - `test_short_text_never_confident`: one-word and two-word inputs in every language give `low_confidence`
      True and `confidence <= 0.5`;
    - `test_tie_gives_zero_confidence`;
    - `test_no_cue_gives_script_default_with_zero_confidence`;
    - `test_numbers_and_ids_do_not_count_as_cues`: `TEST-A-07 2026` plus a French sentence stays `fr`;
    - `test_turkish_and_german_letters`;
    - `test_lexicon_arabic_entries_are_normalised` (`normalize_arabic(e) == e` for every Arabic entry);
    - `test_long_input_is_bounded`: 1 000 000 characters in under 2.0 s.
  - `test_detection_model.py`, with stand-ins on `modules.inference.contract.decide`:
    - `test_confident_code_makes_no_model_call`;
    - `test_low_confidence_calls_model_with_script_restricted_options`, which asserts that the options are a
      subset of the script's candidates and are codes only;
    - `test_model_choice_accepted_decided_by_model`;
    - `test_model_low_probability_rejected_keeps_code`;
    - `test_short_text_model_answer_still_capped`;
    - `test_inference_down_returns_code_answer_flagged` (`NoModelAvailable`, giving `unavailable`, and
      `RuntimeError`);
    - `test_policy_blocked_returns_code_answer_flagged`;
    - `test_slow_model_returns_within_budget` (budget patched to 0.2 s, total under 1.0 s);
    - `test_use_model_false_never_calls` (`not_allowed`);
    - `test_level_forwarded`.
- **Done when:** `cd platform && pytest modules/language/tests/test_detection.py modules/language/tests/test_detection_model.py -rs`
  is green.

### U6: Arabizi conversion

- **Module:** `platform/modules/language`
- **Depends on:** U1, U2, U3.
- **Files:** `arabizi.py`, `tests/test_arabizi.py`, `tests/test_arabizi_refine.py`.
- **Change:** `arabizi.transliterate_word(word: str) -> str` applies the R4 table to one word, with no
  qualification check. The R4 exact-consequence tests call it directly, because `chnowa` has no digit and is
  converted in running text only if it is in `CONVERT_LEXICON`.
  `arabizi.to_arabic(text, *, level=None, refine=False) -> Conversion` implements R3, R4 and the
  refinement rule. It rebuilds the output from `tokens.chunks` offsets, so everything between converted words is
  copied byte for byte. The refinement goes through
  `inference_port.call_generate("language.arabizi_refine", ...)` with `REFINE_BUDGET_S`.
- **Tests:**
  - `test_arabizi.py`:
    - each R4 exact consequence;
    - `test_digit_letters_mapped`;
    - `test_digraphs_before_single_letters`;
    - `test_identical_letters_collapse`;
    - `test_numbers_ids_dates_untouched`, parametrised over `TEST-A-07`, `12/03/2026`, `2026-03-12`, `10:30`,
      `1 250 000`, `1,5`, `250 TND`, `100 m2`, `B2`, `A3`, `CO2`;
    - `test_url_email_handle_untouched`, which includes `https://example.test/a3b?x=7` and `test3@example.test`;
    - `test_french_word_in_mixed_sentence_kept_latin` (`prix`, `bonjour`, `rendez-vous`, `l'offre`);
    - `test_word_also_french_not_converted` (`la`, `ma`);
    - `test_french_only_sentence_unchanged`;
    - `test_emoji_and_punctuation_preserved`;
    - `test_empty_and_whitespace`;
    - `test_fact_tokens_identical_before_and_after` across every sentence above;
    - `test_counts` (`converted_words`, `kept_words`, `protected_tokens`);
    - `test_linear_on_long_input` (200 000 characters of mixed Arabizi in under 2.0 s);
    - `test_refine_false_makes_no_model_call`.
  - `test_arabizi_refine.py`, with stand-ins on `generate`:
    - `test_refinement_accepted_when_checks_pass`;
    - `test_refinement_rejected_when_number_changed`, which also asserts the baseline is returned and
      `model_status == "rejected"`;
    - `test_refinement_rejected_when_less_arabic`;
    - `test_refinement_rejected_when_length_out_of_bounds`;
    - `test_refinement_inference_down_returns_baseline`;
    - `test_refinement_slow_returns_baseline_within_budget`;
    - `test_level_forwarded`.
- **Done when:** `cd platform && pytest modules/language/tests/test_arabizi.py modules/language/tests/test_arabizi_refine.py -rs`
  is green.

### U7: Reply rewriting

- **Module:** `platform/modules/language`
- **Depends on:** U1, U2.
- **Files:** `rewrite.py`, `tests/test_rewrite.py`.
- **Change:** `rewrite.rewrite_reply(...) -> Rewrite` implements R7, R9 and R10. The prompt names the target
  language and script in words (for example "Tunisian Arabic written in Latin letters with digits for some
  letters (Arabizi)"). It goes through `inference_port.call_generate("language.rewrite_reply", ...)` with
  `REWRITE_BUDGET_S`.
- **Tests:** `test_rewrite.py`, with stand-ins on `generate`:
  - `test_accepted_rewrite_keeps_every_fact`;
  - `test_changed_number_rejected_original_returned` (one digit changed in an amount);
  - `test_dropped_date_rejected`;
  - `test_added_number_rejected`;
  - `test_changed_identifier_rejected` (`TEST-A-07` becomes `TEST-A-08`, and separately becomes `TEST A 07`);
  - `test_changed_url_rejected`;
  - `test_arabic_indic_digits_accepted` (`١٢` for `12`);
  - `test_reformatted_number_rejected` (`1 250` becomes `1250`);
  - `test_arabizi_target_words_not_counted_as_facts` (a `aeb`+`Latn` output containing `3andek` passes when the
    numbers match);
  - `test_wrong_script_rejected`;
  - `test_empty_output_rejected`;
  - `test_truncated_output_rejected` (the length ratio is under 0.3);
  - `test_inference_down_returns_original_flagged`;
  - `test_policy_blocked_returns_original_flagged`;
  - `test_slow_returns_original_within_budget`;
  - `test_same_language_no_call`;
  - `test_empty_reply_and_too_long_no_call`;
  - `test_invalid_target_pair_raises_value_error` (`arq`+`Latn`);
  - `test_level_forwarded_and_none_stays_none`;
  - `test_original_returned_byte_identical`;
  - `test_prompt_marks_reply_as_data`.
- **Done when:** `cd platform && pytest modules/language/tests/test_rewrite.py -rs` is green.

### U8: Evaluation entry point, accuracy self-test, real fake-provider wiring, docs

- **Module:** `platform/modules/language` (plus `README.md` at the repository root)
- **Depends on:** U4, U5, U6, U7.
- **Files:** `evaluation.py`, `tests/test_accuracy.py`, `tests/test_inference_wiring.py`, `README.md` (module,
  new, in French), `/README.md` (repository root, lines 29 and 219 only). It may also edit `lexicon.py`, under
  the rule below.
- **Change:**
  - `evaluation.evaluate_detection(items, *, use_model=False) -> DetectionReport`:
    - a prediction is correct when `variety_code(language, script)` equals the label, or when both are None;
    - `confident_errors` counts wrong answers with `low_confidence` False;
    - `kind` is always `"self_test"`;
    - `path` is `"code"` when `use_model` is False, otherwise `"code_and_model"`.
  - The module README (French) states:
    - the functions;
    - R1 to R10 in prose;
    - the data-level rule (no level means confidential means a local model only);
    - the time budgets;
    - the `to_confirm` constants and thresholds;
    - that the lexicons and sentences were written without a native reader (review order: Libyan, Algerian, then
      the Arabizi spelling);
    - known limits: amounts and dates written in words are not checked, and meaning is not checked, only fact
      tokens;
    - the follow-up: wire `evaluate_detection` into `python -m app.evaluation` once #102 is merged.
  - The root README moves `language` out of the stub lists.
- **Tests:**
  - `test_accuracy.py`:
    - it loads `tests/data/labelled_sentences.jsonl` and runs `evaluate_detection(items, use_model=False)`;
    - it asserts these per-variety code-path accuracy thresholds, all **proposed and `to_confirm`**:
      `fr, en, de, tr` at 0.90 or more, `ar` at 0.85, `aeb` and `aeb-Latn` at 0.80, `arq` and `ayl` at 0.60;
    - `test_no_confident_error_on_short_or_empty`: zero `confident_errors` on items of kind `short`, `empty`,
      `emoji` and `url`;
    - `test_confident_error_rate_overall` at 0.05 or less (`to_confirm`);
    - `test_report_is_labelled_self_test`.
  - `test_inference_wiring.py` is the subprocess route described in "How the model paths are tested":
    - it writes the tmp registry, runs `sys.executable -c <script>` with `cwd=platform`, `PYTHONPATH=platform`,
      the four `INFERENCE_*` variables and a 60 s timeout, and parses one JSON line;
    - `test_unscripted_decide_through_fake_provider`;
    - `test_unscripted_generate_rewrite_rejected_original_kept`;
    - `test_disabled_model_gives_unavailable_not_exception`;
    - `test_internal_model_with_unlabelled_text_is_blocked`;
    - `test_conversion_baseline_without_model`.
- **Lexicon rule:** if an accuracy threshold fails, U8 may add general high-frequency words to `lexicon.py`. It
  must never copy a test sentence's rare words, never edit the sentences file, and never lower a threshold. If a
  threshold still fails, it stops and reports the measured figures. The decision-maker then rules on the
  threshold.
- **Done when:** `cd platform && lint-imports && pytest modules/language app/tests -rs` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4 | No dependency between them. The file sets are disjoint: U1 has the contract, service, port and registry; U2 has tokens and normalize; U3 has the lexicon; U4 has the sentences. |
| 2 | U5, U6, U7 | Each needs only wave 1 output. The file sets are disjoint: detection, arabizi and rewrite, each with its own tests. None edits `contract.py`, `service.py` or `lexicon.py`. |
| 3 | U8 | Needs the sentences (U4) and every function (U5 to U7). It is the only unit allowed to touch `lexicon.py` after U3. |

## Test strategy

- **Three points of truth.** The rules R1 to R10 are written in this plan. The tests assert them, through the
  exact cases in the R2 table, the R4 consequences and the R7 rejections, not the implementation's internals. The
  code implements them. The labelled sentences (U4) are written by an agent that never sees the lexicon (U3), so
  the accuracy figure is not the lexicon author grading their own work. It is still a self-test: no native reader
  has checked it, and it is labelled so in the report object and the README.
- **Commands:** `cd platform && lint-imports && pytest modules/language -rs`, then the full suite `pytest -rs`.
  Every language test is a plain unit test that runs in CI with no database and no Redis. The subprocess wiring
  test needs neither, because the meter is `memory` and the cache is off.
- **No live model call** anywhere. Model behaviour comes from contract-typed stand-ins and from inference's own
  fake provider in a subprocess.
- **Time-bound tests** use generous bounds: a 0.2 s budget against a 1.0 s assertion, and 2.0 s for 200 000
  characters, to stay stable on CI.
- **Not deterministic, out of reach:** real dialect accuracy, and the quality of the Arabizi spelling and of a
  real model's rewrite. These need a native reader and the evaluation sets, which are follow-ups.

## Edge cases

- Empty string, whitespace only, emoji only, digits only, and a URL only: `language=None`, no model call
  (detection), the original text unchanged (conversion), `empty_reply` (rewrite).
- One- and two-word inputs ("ok", "merci", "bonjour madame", "3aslema"): never high-confidence, whichever path
  decided.
- French and Tunisian in one sentence, in both scripts: the code-switching rule, `mixed=True`.
- A digit next to letters that is a unit (`m2`), an identifier (`TEST-A-07`, `B2`, `A3`), a decimal (`1,5`), a
  date or time, a price glued to a currency (`250TND`), or Arabic-Indic digits: never converted, and always a
  fact token.
- A URL or e-mail containing Arabizi-like segments (`a3b`, `test3@...`): protected whole.
- A model that answers a language of the other script: impossible, because the options are script-restricted. A
  model with a low probability: rejected. A model that adds, drops or reformats a number: rejected, and the
  original is returned.
- Inference down, blocked, slow, or its pool full: a code answer or the original reply, flagged, within the
  budget.
- `level="personal"`: blocked by inference, so the code answer.
- Input of a megabyte: detection reads the first 10 000 characters, conversion is linear, and rewrite refuses
  more than 4 000 characters (`too_long`).

## Project rules

- **Numbers from code.**
  - Language confidence, script, protected tokens and every acceptance check are computed by code.
  - A model chooses only among codes that code allowed, and its probability is reported as the model's, with
    `decided_by="model"`.
  - No deadline, penalty, threshold or risk score is touched.
  - A rewrite cannot change a number: R7 rejects it.
- **Humans decide.** Not touched. The module produces no award, approval, signature, notification or payment.
- **Data protection.**
  - Every model call goes through `modules.inference.contract` by task name (`language.detect`,
    `language.rewrite_reply`, `language.arabizi_refine`).
  - The caller's level is passed unchanged, and a missing level stays None, which is confidential and therefore
    local only (R9).
  - No redaction is added here; that is the guards wiring.
  - Logs carry no text.
- **Documents are data.** The prompts mark the text as data (R10), and the outputs are validated by code.
- **Citations.** Not touched, since there are no legal statements.
- **Languages.** Code is in English and the module README in French. The module returns language and script; RTL
  rendering is the screens' job.
- **No cross-module import.** Only `modules.inference.contract` and `kernel.*` are imported. A test asserts it,
  and `lint-imports` enforces it.
- **No API key, no AFI data.** None in code, tests or sentences.

## Interaction surface

- **Consumers of the language contract:** none today. A search for `modules.language`, `LanguageCode`,
  `normalize_arabic` and `translate` outside the module finds only `platform/pyproject.toml:65` (the
  import-linter list).
  - `platform/app/api.py:16-37` calls `contract.health()`; the new status `ok` is accepted by
    `app/tests/test_api.py:20`.
  - Removing `translate` and `Translation` breaks nobody.
  - Future consumers are the Dalila agent (#30), voice (#13) and the Rassed legal assistant (#49).
- **Module boundaries:** `language` calls `inference` through its contract only. The registry gains three
  appended task lines (`platform/modules/inference/registry.yaml:30`, after the last task), and nothing else
  under inference changes. The files being changed on the guards-into-inference branch (`service.py`,
  `runtime.py`, `gate.py`, `registry.py`, `contract.py`, `adapters/base.py`, `kernel/config.py`) are untouched.
  - #101 edits `modules/guards/**`. #102 edits `app/evaluation/**`, `eval/**`, `.dockerignore` and
    `platform/Dockerfile`. This plan touches none of them.
- **Schema:** none. `SCHEMA` stays None, no migration is added, and `language_0001` is unchanged.
- **Roles:** none. The module has no route.
- **Events and jobs:** none.
- **Screens:** none.
- **Inference cache:** decide and rewrite calls at `public` or `internal` level may be cached by inference (keyed
  on the whole request). Confidential and unlabelled calls never are.
- **CI:** the module needs no new service, and no `.github/workflows` change.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking, **ruling 3 followed in part.** Scripted model replies (a chosen option, a fact-changing rewrite, a
  slow model) cannot be produced through inference's fake provider from outside inference without importing
  `modules.inference.runtime` and `adapters.fake`, which import-linter forbids, or without editing inference,
  which this issue may not do.
  - The plan uses the real fake provider, in a subprocess, for wiring, down and blocked, and contract-typed
    stand-ins for scripted replies.
  - If the decision-maker wants every model path through the fake provider, the fix is a test hook in
    `modules.inference.contract`, for example `contract.testing_runtime(script)`. That belongs to an inference
    follow-up on the branch that is changing it.
  - Proceeding on the split.
- Non-blocking: the thresholds (U8) and the tuning constants (R5, R7, R8) are proposals marked `to_confirm`. When
  #102 merges, the decision-maker sets the real per-language thresholds.
- Non-blocking: the lexicons and sentences are written without a native reader. The Tunisian, Algerian and Libyan
  lists overlap heavily, so `arq` and `ayl` get the lowest proposed threshold. A native review is recommended
  before any product claim.
- Non-blocking: Algerian and Libyan in Latin script are not supported (ruling 1: only Tunisian has an Arabizi
  variant). Such text is detected as `aeb`/`Latn` or as low confidence.
- Non-blocking: the R7 check guarantees fact tokens, not meaning. A dropped negation or a changed month name
  written in words passes. Callers should compose replies with numeric dates. This is stated in the README.
- Follow-ups to file (by the dispatcher): wire `evaluate_detection` into `python -m app.evaluation` as a
  `SystemUnderTest` once #102 is merged, with a language-detection task added there; and, optionally, the
  inference test hook above.
- Open blocker issues: none. #5 is closed, and its contract is on main.

## Verification

1. Quality gates, from `platform/`: `lint-imports` and `pytest -rs`, with `AFI_TESTS_FORBID_SKIPS=1` set as in
   CI, to prove no test skips.
2. The real path, with no model: from `platform/`, in a Python shell:
   - `from modules.language import contract as c`;
   - `c.detect("chnowa el prix mta3 TEST-A-07?")` gives `aeb`/`Latn`, `mixed=True`, `decided_by="code"`;
   - `c.detect("ok")` gives low confidence, and `model_status` is `unavailable` or `blocked` when no model is
     configured;
   - `c.arabizi_to_arabic("n7eb nchouf el lot TEST-A-07 b 250 TND")` leaves `TEST-A-07`, `250` and `TND`
     unchanged;
   - `c.rewrite_reply("Le lot TEST-A-07 ouvre le 12/03/2026.", "ar", "Arab")` returns the original with
     `reason="unavailable"` (or `blocked`) when no model is configured.
   - Then `curl localhost:8000/health/language` shows `status: ok`.
3. Signals of a regression after merge:
   - a rewrite accepted with a different `fact_tokens` multiset;
   - any `ValueError` or `InferenceError` escaping `detect`, `arabizi_to_arabic` or `rewrite_reply`;
   - `/health` degraded because of `language`.

## Out of scope

- Wiring a real language adapter into `app/evaluation` (#102 is not merged). This is a follow-up.
- Redaction of personal data before the model call (the guards wiring).
- Speech: language passed to and from `voice`.
- A language table or any persistence.
- Algerian and Libyan Arabizi.
- Spelling correction.
- Translation of documents, as opposed to replies.
- Editing any inference file other than `registry.yaml`.

## Design review

To be filled in after the Codex audit and red team.
