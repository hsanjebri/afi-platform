# Rassed: conversation memory for the assistants (references and corrections across turns)

- **Issue:** #155 (kata `ns2s`)
- **Status:** Final, revised after audit rounds 1 and 2 (round 2: both DO NOT IMPLEMENT; the decision-maker's rulings
  applied as fixes and the residual risk accepted without a third round, see "Design review")
- **Kind / product:** features · rassed
- **Modules touched:** new `platform/modules/proc_conversation`; `platform/modules/proc_assistant` (contract, new
  `memory.py`, four small edits of `service.py` after line 16, README); `platform/modules/proc_legal_assistant`
  (models, contract, service, nature, texts, new `memory.py`, HTTP adapter, README); `platform/app` (`api.py`,
  `access.py`, tests); `platform/pyproject.toml`, `platform/conftest.py`, `.env.example`; `web/` (legal screen,
  `lib/assistant.ts`, `lib/api.ts`, messages)
- **Plan item:** none in `docs/PLAN.md` (source: evaluation grid, phase 1, wave 2)
- **Base:** `origin/main` at `c8499ac`; branch `issue-155-conversation-memory-assistants`
- **Date:** 2026-11-28

## Context

The evaluation grid scores *compréhension sémantique*, *fluidité conversationnelle* and *adaptation de la réponse*.
Today each question to an assistant is answered alone: the agent skeleton has "sans point de contrôle ni mémoire
entre deux exécutions" (`platform/modules/agent/README.md`), so "et concernant ce même marché…" or "non, je voulais
dire le marché 15" cannot work. The Director General's briefing (`POST /assistant/briefing`) and the legal assistant
(`POST /assistant/ask`) both need it.

The decision-maker's scope rulings on the issue are binding: one store behind a `contract.py` used by both
assistants; Redis with an idle TTL (default 30 minutes, a setting), keyed by the signed-in user **and** a
server-generated id, with an in-memory fake for tests; an unknown, expired or foreign id starts an empty
conversation and reveals nothing; the state is a closed Pydantic schema of **references only** (tender/lot,
route/topic, duration in days, article reference, nature, reply language): free text, amounts, estimates and names
are not representable; amounts are never stored, so a follow-up that needs an amount and gives none asks for it;
reference resolution and corrections are done by code (French, Arabic, Tunisian in Arabic script, arabizi) before
routing; facts are recomputed by the tools every turn; the legal dialogue uses the references the legal assistant
handles (tender/lot, article, nature); the legal screen sends the id and gets « Nouvelle conversation »; the briefing
screen belongs to #160, which wires the id this issue returns. The rulings after audit round 1 (recorded under
"Design review") are binding too: a number is a reference only when a tender, lot, day or article cue sits next to
it; a number next to a currency or amount word is an amount even after a tender cue, and an amount is never a
reference; a digit attached to letters (arabizi) is a letter; a bare number in a follow-up makes the assistant ask;
the stored tender is the one the executed tool call used.

Parallel work constrains the file lists: #147 moves `proc_assistant/{grounding,numerals,lexicon}.py` and edits one
import near the top of `proc_assistant/service.py` (line 11); #146 edits `proc_or/*` and `proc_assistant/tools.py`;
#160 adds the briefing page, a `proc_drafts` draft kind and message keys. This plan touches none of those files
except `proc_assistant/service.py`, where its four edits are all after line 16, and the web message files, where it
only adds keys under its own sub-object. The repository is public: tests invent their tenders and amounts.

## Current state

Briefing (`proc_assistant`):

- `platform/modules/proc_assistant/adapters/http.py:20-26`: `POST /assistant/briefing` reads the user from
  `request.state.user` (set by the global access guard) and calls `contract.brief(body, actor_id=user.id,
  actor_roles=...)`.
- `platform/modules/proc_assistant/contract.py`: `BriefingRequest(question, topic, reminder_alert_id, language)` and
  `BriefingReply(text, outcome, language, route, model_written, grounding_problems, draft, trace)`, both
  `extra="forbid"`, so a new request field is a 422 until it is declared. `BriefingTopic` is the Literal
  `at_risk, tender, save_tender, save_all, schedule, what_if, alerts, portfolio`; `ReplyLanguage` is `fr, ar, aeb`.
- `platform/modules/proc_assistant/service.py:108-111`: `brief` sends a reminder request to `_reminder`, everything
  else to `_ask(request)`. `actor_id` is used only by the reminder.
- `platform/modules/proc_assistant/service.py:76-83`: `_ask` resolves the language (`languages.resolve`), builds the
  spec (`briefing.build_spec(reply_language, request.topic)`; a topic gives a one-route spec and no route model call)
  and runs the agent with `reply = agent.run(spec, agent.AgentRequest(question=..., context={"language": ...}))`
  (lines 81-83). The `AgentReply` is then reduced to a `BriefingReply` (lines 84-98), which keeps `route` and
  `outcome` but not the tool calls.
- `platform/modules/proc_assistant/languages.py:25-41`: detection by code on every question; an override wins for
  the reply language; arabizi is converted to Arabic script only when detection says `aeb`/`Latn`, which it still
  does when an override is given.
- There is **no question parser** for tender numbers in `proc_assistant`. Numbers are masked by
  `platform/modules/agent/graph.py` `mask_input` (line 140) into user facts (`Fact(token, display, source="user")`,
  `agent/contract.py:187-196`). `platform/modules/agent/tools.py:115-142` `bind` binds a tool field when exactly one
  user fact parses as its type, asks the `proc.briefing_bind` model when several do (lines 135-138), and returns
  `NeedsInput` when none does. Any integer span is a candidate, whatever word stands next to it, so "5000 DT" binds
  as a tender and, in "marché 12 … 20 jours", the model may bind 20 as the tender.
- **The executed calls are exposed:** `platform/modules/agent/contract.py:430-434` `ToolCallRecord(tool, arguments:
  dict[str, str], ok)`, where `arguments` maps each parameter to the user-fact token it was bound from (or
  `"context"`); `AgentReply.tool_calls` (`contract.py:455`) is filled at `agent/graph.py:230-249` with `ok=True` for
  the executed call. With `AgentReply.facts`, the token gives the span the tool actually used.
- `platform/modules/agent/placeholders.py:159-171`: `FactTable.issue` **deduplicates by display**: two spans with the
  same text share one token. `Fact` carries `token` and `display` but no offset (`agent/contract.py:187-196`), so a
  span is identified by its display, which is unique only if no other span has the same text.
- `platform/modules/proc_assistant/briefing.py:72`: every tool has `context_params=["language"]`; tool inputs are
  `TenderInput(tender: int)` and `WhatIfInput(evaluation_max_days: int)` (`proc_assistant/tools.py:40-52`, a file
  this plan does not touch): **every route needs at most one number**. `briefing.py:150`: the code text for
  `needs_input`. `briefing.py:22`: `TOPIC_QUESTIONS`, digit-free code questions used when only a topic is sent.

Legal assistant (`proc_legal_assistant`):

- `platform/modules/proc_legal_assistant/adapters/http.py:13-16`: `POST /assistant/ask` with
  `user: User = Depends(identity.current_user)`; only `user.roles` is read.
- `platform/modules/proc_legal_assistant/service.py:34-97`: `ask(request, *, can_read_risk, as_of, ports, runner)`.
  Line 40 is where text first becomes structured parameters: `parsed = parse(request.question,
  ports.normalize_article_key)`. Line 44: the screen's `tender`/`lot` fields are a "screen reference"; line 45
  `resolve_target` merges it with the question's references; two different references give `target_ambiguous`
  (`targets.py:46`). Line 50: nature from the tender's kind, else the question's words. Lines 57-65: sections come
  from what is present (`tender` if a target, `article` if articles, `procedure` if an amount, else `search`).
- `platform/modules/proc_legal_assistant/parsing.py:14-40`: `TargetRef(tender, lot)`, `Parsed(amount: Decimal,
  amount_problem, articles, targets)`; `_TENDER` needs one of `ao`, `marché`, `طلب العروض`, `الصفقة`, `appel
  d'offres` and a number. `parsing.py:118-127`: once references are removed, **every remaining number is an amount
  candidate**, so "Non, le 15" gives `amount=15` and no target, and "la, 9asdi el safka 15" (arabizi keyword) gives
  `amount=15` too. A lot alone gives a `TargetRef(tender=None, lot=k)`. The amount scanner (`parsing.py:44` onward)
  also reads digits inside arabizi words: "la, 9asdi el safka 15" gives `amount=None,
  amount_problem="amount_ambiguous"` (the 9 of `9asdi` and 15), which `service.py:41` turns into a clarification.
  `parsing.py:119`: `_TENDER` takes "marché 5000 DT" as tender 5000; `parsing.py:113`: `_ARTICLE` takes "l'article 50"
  as an article.
- `platform/modules/proc_legal_assistant/models.py:65-68`: `AskRequest.tender` and `.lot` are `ge=1` with no upper
  bound.
- `platform/modules/proc_legal_assistant/nature.py:30-35`: `NatureResult(nature, category, source:
  Literal["tender","question","unknown"], question_nature, tender_nature)`.
- `needs_input` reasons today: `amount_ambiguous`, `amount_too_precise`, `target_unknown`, `target_ambiguous`,
  `target_incomplete`, `nature_unknown`, `category_unknown` (texts in `texts.py` as `needs_*`).
- `platform/modules/proc_legal/contract.py:24-27`: `ARTICLE_KEY_PATTERN`, the canonical article-key regex, public.

Web (legal screen):

- `web/app/[locale]/(rassed)/rassed/legal/actions.ts:8-12`: `AskState = {answer, error, question}`; line 26 posts
  `{question, language, tender, lot}` to `/assistant/ask` through `apiPost`.
- `web/lib/api.ts:35-50`: `apiPost` returns `{ok: false, status}` on a refusal and otherwise
  `{ok: true, data: await res.json()}` (line 49): an empty 204 body would throw.
- `web/app/[locale]/(rassed)/rassed/legal/ask-form.tsx:8,27`: `INITIAL` state and one `useActionState`.
- `web/lib/assistant.ts:71-84`: the `AssistantAnswer` type; `isAnswer` at line 135.
- `web/messages/fr.json:463` and `web/messages/ar.json:463`: namespace `assistant`; `web/tests/i18n.test.ts:38`
  checks fr/ar key parity.

Platform:

- `platform/kernel/config.py:167`: `redis_url` from `REDIS_URL`. `platform/modules/inference/cache.py`: the only
  key-value Redis prior art (`MemoryCache(clock=...)`, `RedisCache(url, prefix, socket_timeout_s)` with `SET ... EX`).
- `platform/kernel/testing.py:200`: `redis_available(url=None, timeout=0.5)`; Redis tests carry
  `pytest.mark.redis` and `skipif(not redis_available())` (`modules/inference/tests/test_cache_redis.py`).
- `platform/conftest.py:26-39`: stores forced to `memory` via `os.environ`; `:107-120`: autouse store resets.
- `platform/pyproject.toml:78-81`: the import-linter `independence` list, explicit.
- `platform/app/tests/test_architecture.py:15` (module shape) and `platform/app/tests/test_schema_isolation.py:159`
  (one root migration per module).
- `platform/app/access.py:91,99`: both assistant routes are `READ_TENDERS`. `platform/app/tests/test_access.py:59`
  checks every route has a policy entry; `:249-256` `test_literal_matrix_equals_policy` checks the matrix **and its
  hard-coded length** (line 253).
- `platform/modules/identity/contract.py:178`: `current_user(request) -> User` (`User.id`, a uuid4 hex string);
  `platform/modules/identity/testing.py:37`: `signed_in_client(app, monkeypatch, roles) -> (TestClient, User)`.

**What does not exist** (from exploration):

- No conversation id, store, or Redis use in either assistant; no sliding or idle TTL anywhere.
- No anaphora or correction vocabulary; no code parser of tender numbers in `proc_assistant`; no "requested format"
  concept; no "next steps" route in the briefing (the model routes it to `tender` or `save_tender`).
- No legal `needs_input` reason for a missing tender, a missing amount or an unclear number.
- No reset route or button; no web helper for a response without a body.
- No `NotImplementedError` stubs in either assistant.

## Approach

A new module, `proc_conversation`, owns what both assistants share: the closed state schema, the store (Redis,
memory fake), the number classifier and cue lexicon, and the merge rules. Each assistant gets a small `memory.py`
that maps its own parameters to the shared references, consults the contract before its own logic, checks what was
actually used, and saves. Facts are still produced by the assistants' tools on every turn.

### The state (closed schema)

`ConversationState` (frozen, `extra="forbid"`, `strict=True`), every field optional:

| Field | Type | Meaning |
| --- | --- | --- |
| `tender` | `int`, 1 to 9999 | last tender referenced and used |
| `lot` | `int`, 1 to 99 | its lot, only together with `tender` |
| `topic` | `BriefingTopicRef` (same values as `BriefingTopic`) | last briefing route |
| `sections` | `tuple[LegalSectionRef, ...]`, at most 4 (`tender, article, procedure, search`) | last legal sections |
| `evaluation_max_days` | `int`, 0 to 3650 | last duration used |
| `article` | `str` matching `proc_legal.contract.ARTICLE_KEY_PATTERN`, max 32 | last article key |
| `nature` | `Literal["works","supplies","services","studies"]` | last nature |
| `category` | Literal of the four legal categories | last category, only together with `nature` |
| `language` | `Literal["fr","ar","aeb"]` | a reply language the person **asked for** explicitly |

No other field: nothing for text, an amount, an estimate, a name, a date or a fact. The stored value is
`state.model_dump_json()` and nothing else.

### Ids, keys, expiry

- `conversation_id`: `secrets.token_urlsafe(16)` (22 characters), `CONVERSATION_ID_PATTERN = r"^[A-Za-z0-9_-]{22}$"`.
- Key: `afi:conversation:v1:{assistant}:{owner_id}:{conversation_id}`, `assistant` in `briefing | legal`,
  `owner_id` = `User.id`, checked against `OWNER_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"`.
- `begin(assistant, owner_id, conversation_id)`: a given id whose key holds a valid state continues; anything else
  (no id, unknown, expired, another user's or assistant's, unparseable stored value) gets a **fresh** id and an empty
  state. A given id is echoed only when its state was found.
- Every turn ends with `save`, `SET key value EX ttl`: the TTL restarts at each turn (idle expiry).
  `CONVERSATION_TTL_MINUTES`, default 30, 1 to 1440.
- `forget` deletes the key. The reset route always answers 204.
- `CONVERSATION_STORE` = `redis` (default) or `memory`; Redis URL from `kernel.config.get_settings().redis_url`;
  connect and read timeouts `CONVERSATION_TIMEOUT_S`, default 0.2, max 2.

### Number classification and cues (code, before routing)

`read_cues(question) -> Cues` works on a folded copy (case folded, accents removed, Eastern Arabic digits mapped to
ASCII, tatweel and diacritics removed, Arabic proclitics `و ل ب ف` allowed before a lexicon word).

**Number runs.** A number run is digits possibly grouped by spaces, no-break spaces, dots or commas (`300 000`,
`300.000`, `1,5` are one run). **A digit attached to letters is a letter, never a number** (`9asdi`, `3la`, `7aja`,
`5dma`, `la2`, `n9sod`): a run touching a letter on either side is not a number run, except when the letters
attached after the digits are exactly one unit word of steps 1 and 6 below (`dt`, `tnd`, `k`, `md`, `mdt`, `j`,
`د`), as in `5000dt` or `20j`.

**Every number run is classified exactly once**, in this order (amount first: currency wins over every cue):

1. `amount`: a run with an amount word next to it, before or after (`dt`, `tnd`, `dinar(s)`, `د.ت`, `د`, `دينار`,
   `دنانير`, `ألف`, `الف`, `آلاف`, `مليون`, `mille`, `million(s)`, `md`, `mdt`, `k`, `alf`, `malyoun`, `ttc`, `ht`,
   `€`), or any grouped or decimal run (a thousands group or a decimal separator). **This holds even when a tender,
   lot or article cue precedes it**: "Non, le marché 5000 DT." is an amount.
2. `article`: an article keyword (`article`, `art.`, `art`, `l'article`, `الفصل`, `فصل`, `المادة`, `مادة`, `fasl`,
   `el fasl`, `l fasl`), optionally `n°|no|numéro|رقم|عدد`, then a number with an optional `bis|ter|…|مكرر`; its key is
   `proc_legal.contract.normalize_article_key(...)` (a key that does not normalise stays an article run with no key:
   never `bare`).
3. `tender`: a tender keyword (`marché`, `marche`, `ao`, `appel(s) d'offre(s)`, `الصفقة`, `صفقة`, `طلب العروض`,
   `طلب عروض`, `safka`, `safqa`, `sa9a`, `sfa9a`), optionally `n°|no|numéro|رقم|عدد`, then a plain integer 1-9999 in
   the same phrase; a `.k` or `/k` suffix gives its `lot`.
4. `lot`: `lot`, `القسط`, `قسط`, `9ist`, `qist` then an integer 1-99.
5. `days`: an integer 0-3650 followed by `jour(s)`, `j`, `يوم`, `يوما`, `أيام`, `ايام`, `nhar`, `iyem`, `ayam`.
6. `bare`: anything else.

`Cues` fields: `tender_anaphora`, `article_anaphora`, `correction`, `continuation` (booleans); `tenders:
tuple[int, ...]` (distinct tender-cued values), `lot: int | None` (the lot of the single tender, or a lone lot cue),
`lot_only: bool`, `days: tuple[int, ...]`, `articles: tuple[str, ...]` (normalised keys), `has_amount: bool`,
`has_bare: bool`; `language` (`fr|ar|aeb|None`). **No value of a run classified `amount` or `bare` ever leaves `read_cues`**: only
the two booleans do. Two contract predicates answer about any run without returning values: `mentions(question,
value) -> bool` (some number run of the question, whatever its class, equals `value`; used by the briefing's suffix
collision rule) and `is_amount(question, value) -> bool` (R11).

Lexicon (the implementer may add synonyms, never remove these; each entry gets a test):

- Tender anaphora: `ce même marché`, `même marché`, `ce marché`, `cet appel d'offres`, `cet ao`, `ce lot`,
  `celui-ci`, `celui-là`, `le même`; `نفس الصفقة`, `الصفقة نفسها`, `هذه الصفقة`, `هذا الطلب`; Tunisian `هاذي الصفقة`,
  `الصفقة هاذي`, `هاك الصفقة`; arabizi `nafs el sa9a`, `nafs el safka`, `nafs essafka`, `nafs el safqa`,
  `hedhi el safka`, `el safka hedhi`.
- Article anaphora: `cet article`, `ce même article`, `le même article`; `هذا الفصل`, `نفس الفصل`, `الفصل نفسه`;
  `nafs el fasl`, `hedha el fasl`.
- Correction: at the start `non`, `pardon`, `لا`, `la`, `la2`, `le`; anywhere `je voulais dire`, `je parlais de`,
  `plutôt`, `pas celui-là`, `قصدي`, `أقصد`, `كنت أقصد`, `بل`, `9asdi`, `n9sod`.
- Continuation: at the start `et`, `و` (alone or as proclitic of `بالنسبة`, `ماذا`, `ما`, `فيما`, `نفس`, `هذه`),
  `w`, `ou bien`, `aussi`, `ensuite`.
- Language: `en arabe`, `en français`, `en francais`, `en tunisien`, `بالعربية`, `بالعربي`, `بالفرنسية`,
  `بالفرنساوي`, `بالتونسي`, `bel 3arbi`, `bil 3arbi`, `bel fransi`, `bel francais`, `bel tounsi`.

A turn is **memory-assisted** when it has a tender or article anaphora, a correction or a continuation.

### Merge rules

`resolve(state, cues, named) -> Resolution`. `named` is a loose `Named` model (not a `ConversationState`), so that
partial or out-of-bounds inputs can enter: `tenders: tuple[int, ...]`, `lot: int | None`, `article: str | None`,
`article_count: int`, `nature`, `category`, `days: tuple[int, ...]`, `language`. `Resolution(references:
ConversationState | None, inherited: frozenset[str], reuse_route: bool, missing_tender: bool, unclear_number: bool,
valid: bool)`. Rules, each with a test in `test_resolution.py`:

- **R1, explicit beats stored.** A reference the question (or the screen) names is used, whatever the state holds.
- **R2, anaphora binds.** With a tender anaphora, a correction or a continuation, and **no** named tender, the stored
  tender (and its lot) is inherited. With an article anaphora, a correction or a continuation, and no named article,
  the stored article is inherited.
- **R3, a tender anaphora with nothing to bind asks** (`missing_tender`).
- **R4, a correction keeps the rest.** A correction inherits every stored reference it does not name (tender/lot,
  article, duration, nature/category) and sets `reuse_route` when a topic or sections are stored. A continuation
  inherits the references, not the route.
- **R5, a fresh question starts fresh.** With no cue, nothing is inherited except `language`.
- **R6, language is sticky.** Named language, else stored language.
- **R7, a number is a reference only with its cue.** Only `tender`, `lot`, `days` and `article` runs are references
  (an article number is never unclear). In a memory-assisted turn, a `bare` run sets `unclear_number`: nothing is
  inherited for binding and the assistant asks which tender (or duration) is meant (`needs_input`, state unchanged).
  "Non, le 15" and "Non, 5000" always ask; "que dit l'article 50 ?" never does.
- **R11, an amount is never a reference, whatever parsed it.** A value classified `amount` never enters `Named` on
  either assistant, even when the legal parser returned it as a target or the briefing binder bound it as a tender.
  Such a turn is answered as today, statelessly for that value: no inheritance, and the state is left unchanged.
  The adapters check it with the contract function `is_amount(question, value) -> bool` (true when a run of that
  value is classified `amount`) before building `Named`; `resolve` never sees such a value.
- **R8, two named tenders are never overwritten.** With two or more distinct named tenders, nothing is inherited for
  tender/lot; the assistant's own ambiguity handling stands.
- **R9, a lot alone takes the stored tender.** A named lot with no named tender inherits the stored tender (the lot
  replaces the stored lot); with no stored tender it stays lot-only (the legal assistant answers `target_incomplete`
  as today). A named tender without a lot clears the stored lot. `category` never without its `nature`.
- **R10, validated after the merge.** The merged references are validated as a `ConversationState` last; when that
  fails (a screen tender 10000, lot 100), `valid=False`, `references=None`: the assistant answers as it does today,
  without inheritance, and **writes no state** (one WARNING naming the field, never the value).

### Briefing turn (`proc_assistant/memory.py`)

`service.py` gets four small edits, all after line 16 (line 11 is #147's):

- a new line `from modules.proc_assistant import memory` directly after line 16;
- line 76: `def _ask(request: BriefingRequest) -> BriefingReply:` becomes `def _ask(request: BriefingRequest,
  on_reply=None) -> BriefingReply:`;
- after line 83: `if on_reply is not None: on_reply(reply)` (hands the `AgentReply` to the caller);
- line 111: `return _ask(request)` becomes `return memory.converse(request, actor_id, _ask)`.

The reminder path is unchanged and carries no conversation (`conversation_id=None`).

`converse(request, actor_id, ask)`:

1. `turn = begin("briefing", actor_id, request.conversation_id)`; `cues = read_cues(request.question or "")`;
   `named = Named(tenders=cues.tenders, lot=cues.lot, days=cues.days, language=request.language or cues.language)`;
   `res = resolve(turn.state, cues, named)`.
2. **Ask at once, without the agent**, saving the unchanged state:
   - `res.missing_tender` → the briefing's `needs_input` text;
   - `res.unclear_number`, or a memory-assisted turn with `cues.has_amount` (the briefing has no amount: an amount in
     a follow-up can only be misread) → `needs_input` with the code text `number_unclear` (fr: « Précisez de quoi il
     s'agit, par exemple « le marché 15 » ou « 20 jours ». », ar: « وضّح المقصود، مثلا « الصفقة 15 » أو « 20
     يوما ». »), kept in `memory.py`.
3. Effective request: `topic = request.topic or (turn.state.topic if res.reuse_route else None)`; `language =
   res.references.language` (else `None`, so detection decides). **At most one inherited number per turn**, chosen by
   the effective topic: `what_if` → the inherited duration only; `tender`/`save_tender` → the inherited tender only;
   no topic → the inherited tender only; never both, never a duration on a model-routed turn. It is appended to the
   question as ` (N)` (digits only, so language detection and arabizi conversion are unaffected). **Collision rule:**
   when `mentions(question, N)` is true (the question already holds a run of that value, in any digits or class), no
   suffix is appended; that number then binds only if it carries its own cue (step 5). For a topic-only request, the
   question is `TOPIC_QUESTIONS[topic][agent_language]` plus the suffix, built in `memory.py`.
4. `reply = ask(effective_request, on_reply=captured.append)`.
5. **Binding guard** (memory-assisted turns only): for the executed call (`ok=True`) in the captured
   `AgentReply.tool_calls`, each numeric argument's token is looked up in `AgentReply.facts`; its display gives an
   integer (`_int_of_display`: Eastern digits mapped, trailing `.,:;` stripped, then `^[0-9]{1,4}$`, else `None`).
   **The suffix token is identified by its span, never by fact order:** it is the token of the fact whose display is
   exactly the appended digits. Facts carry no offset and are deduplicated by display (`placeholders.py:159-171`),
   so the collision rule of step 3 is what makes that display, and therefore the suffix span, unique; no fact is
   ever taken to be the suffix because it is the last one. Allowed sources: `tender` ← a value in `cues.tenders`
   that is not an amount (`is_amount` false), or the suffix token when the suffix is the inherited tender;
   `evaluation_max_days` ← a value in `cues.days`, or the suffix token when the suffix is the inherited duration. Any
   other binding (an inherited tender bound as a duration, a bare, amount or article number, an unparseable display)
   replaces the reply by the `number_unclear` `needs_input`, and the state is left unchanged. No such reply is ever
   delivered.
6. **Provable references** (all turns): after an `answered` or `code_answer` reply, `topic = reply.route` when it is
   a briefing topic. On a `tender`/`save_tender` route, the stored tender is the value the executed call used when
   that value is tender-cued in the question or is the inherited tender; when the value used is an amount run
   (`is_amount`, R11: "Quel est l'état du marché 5000 DT ?" in a fresh turn) the **whole state is left unchanged**;
   otherwise (an uncued value) the stored tender is **cleared**. On a `what_if` route, the same for
   `evaluation_max_days` with day cues. Other routes leave tender and duration as they were. Any other outcome, or no
   captured reply, leaves the previous state with only `language` updated.
7. Save (unless `res.valid` is false), return the reply with `conversation_id`.

### Legal turn (`proc_legal_assistant/memory.py`)

`ask` gains `owner_id: str | None = None`; `None` (direct callers, existing tests) means no memory and
`conversation_id=None`. The route passes `owner_id=user.id`. Today's body from line 41 moves into
`_answer(request, parsed, remembered_nature, ...)`; the new `ask`:

1. parses as today (line 40); `turn = memory.open_turn(request, parsed, owner_id)` reads the cues.
   **R11 first:** when a tender or lot value of `parsed.targets` is an amount run (`is_amount(question, value)`:
   "Non, le marché 5000 DT.", "marché 5000 dinars", « الصفقة 5000 دينار », "el safka 5000 dt"), the turn is answered
   by `_answer(request, parsed, None, ...)` exactly as today, with no inheritance and no save. Otherwise `named` is
   built: the distinct tenders of `parsed.targets` plus the screen's tender, plus tender-cued values the legal parser
   missed (arabizi keyword, `صفقة` without article); the lot of a single target or a lone lot; the articles
   (`article` when exactly one, `article_count`); nature and category from `nature.resolve(question, None)` when the
   question names them. Article runs are references, never unclear (R7).
2. **The parser's amount is repaired from the cues:** when a tender- or lot-cued value was taken by the legal parser
   as the amount (`parsed.amount == value`), `parsed.amount` is cleared and the value enters as a target; and when
   `read_cues` reports **no amount and no bare run** (`not has_amount and not has_bare`), any `parsed.amount` and
   `parsed.amount_problem` can only come from digits inside words (arabizi `9asdi`) or from a cued reference the
   parser missed, so both are cleared. "la, 9asdi el safka 15" thus gives tender 15 and no amount problem. A run
   classified `amount` stays the amount, used for this turn only and never stored.
3. `res = resolve(...)`; `res.valid` false → `_answer(request, parsed, None, ...)` exactly as today, no save.
4. Ask at once: `missing_tender` → `needs_input` `target_missing` (« Indiquez le numéro du marché concerné. »);
   `unclear_number` → `needs_input` `number_unclear` (« Précisez s'il s'agit d'un marché (« marché 15 ») ou d'un
   montant (« 15 000 DT »). »). Both leave the state unchanged.
5. Inheritance into `parsed`, never overwriting: an inherited tender becomes `parsed.targets = [TargetRef(tender,
   lot)]` **only when `parsed.targets` is empty**; a lot-only reference with a stored tender becomes
   `[TargetRef(stored tender, named lot)]`; two named targets stay as parsed (`target_ambiguous` as today). An
   inherited article becomes `parsed.articles = [article]` only when `parsed.articles` is empty. `resolve_target`
   still checks existence (`target_unknown` for a tender that has gone).
6. **Stored sections are kept.** On a correction, the required sections are the stored sections plus those derived
   by today's rules; on a continuation that names no tender and no article (it names a nature, or nothing new), a
   stored `procedure` stays required. A required `procedure` with no amount this turn gives `needs_input`
   `amount_missing` (« Indiquez le montant estimé du marché, toutes taxes comprises. »). So after `[tender,
   procedure]`, correcting the tender asks for the amount; after `[article, procedure]`, correcting the nature asks
   for the amount.
7. `remembered_nature`: when an amount is present, the question names no nature and there is no tender target, the
   inherited nature (with its category, or `category_of(nature, detect_it(question))` when the question gives only
   the IT marker) is used as `NatureResult(..., source="conversation")`, with the code remark
   `remark_nature_from_conversation` (fr/ar).
8. `_answer(...)`, then `turn.close(answer)`:
   - `answered` → the merged references with `sections = answer.sections`; tender = the tender `resolve_target`
     used and lot = the named or inherited lot (never the lot the code picked on its own), only when `tender` is in
     the sections; article only when `article` is in the sections and exactly one was used;
   - `amount_missing` → the merged references (a corrected nature or category **is stored**: it is not confidential)
     with the stored sections kept, so "Et pour 90 000 DT ?" next computes with the corrected nature;
   - any other `needs_input` → previous state unchanged.
   Save, return the answer with `conversation_id`. The amount is never stored and never inherited.

### Reset

`POST /assistant/conversations/reset`, body `ResetRequest(assistant: Literal["briefing","legal"], conversation_id:
str pattern)`, user from `identity.current_user`, calls `forget(assistant, user.id, id)`, answers 204 with no body.
Policy `READ_TENDERS`. The legal screen calls it through a new `apiPostNoContent` helper (additive; `apiPost` is
unchanged for its other callers); #160 calls it with `assistant="briefing"`.

### Guarantees, each with the test that fails if it is broken

- **G1 References only.** `proc_conversation/tests/test_contract.py::test_state_fields_are_references_only` walks
  `model_fields` and fails on any `str` without a pattern, `float`, `Decimal`, `date`, `datetime`, `dict`, `list` or
  `Any`; `::test_state_forbids_extra_fields`.
- **G2 No confidential text is stored.** `app/tests/test_legal_conversation.py::test_stored_state_holds_no_text_or_amount`
  and `app/tests/test_briefing_conversation.py::test_stored_state_holds_no_text`: questions with an invented amount,
  company name and estimate; the raw stored string parses as `ConversationState` and contains none of their
  fragments.
- **G3 An amount is never a reference.** `proc_conversation/tests/test_cues.py::test_amount_forms_are_never_references`,
  generated over amount forms (values 1, 15, 500, 5000, 9999, 12500, 300000; written plain, grouped by space, no-break
  space and dot, decimal comma; with `DT`, `TND`, `dinars`, `د.ت`, `دينار`, `ألف`, `mille`, `alf`, `malyoun`; before
  and after the word; FR, AR, arabizi; with Eastern digits; **and each form also preceded by a tender, lot and article
  cue**, e.g. "marché 5000 DT", "lot 5000 dinars", « الصفقة 5000 دينار », "el safka 5000 dt", "5000dt"): `tenders`,
  `lot`, `days` and `articles` stay empty and `is_amount` is true.
  `test_briefing_conversation.py::test_amount_correction_never_binds` and
  `test_legal_conversation.py::test_amount_correction_never_becomes_tender`: with tender 12 stored, "Non, 5000 DT.",
  "Non, 5000", "Non, le marché 5000 DT." and "marché 5000 dinars" leave the stored tender 12, the raw state contains no
  `5000`, and no tool or port is called with 5000 as a **stored or inherited** tender (the legal turn on "marché 5000
  dinars" is answered as today, statelessly).
- **G13 Article numbers are references, never unclear.** `test_cues.py::test_article_numbers_are_references`
  ("l'article 50", "art. 50 bis", "article n° 12", « الفصل 50 », « المادة 50 », « الفصل 50 مكرر », "el fasl 50"):
  `articles` holds the key and `has_bare` is false; the three-turn legal dialogues (U8) pass.
- **G14 Arabizi digits are letters.** `test_cues.py::test_digits_inside_words_are_letters` (`9asdi`, `3la`, `7aja`,
  `5dma`, `la2`, `n9sod`: no number run; `5000dt`, `20j`: number runs with their unit);
  `proc_legal_assistant/tests/test_memory.py::test_arabizi_correction_has_no_amount_problem`.
- **G4 Isolation.** `test_store.py::test_owner_and_assistant_are_part_of_the_key`;
  `test_legal_conversation.py::test_other_users_id_starts_empty` (two signed-in users over HTTP).
- **G5 Idle expiry.** `test_store.py::test_state_expires_after_ttl_of_inactivity` (injected clock: alive at `ttl-1`
  s, gone at `ttl`, a save restarts the count); `test_store_redis.py::test_save_sets_ttl_and_refreshes_it`.
- **G6 Server-generated ids.** `test_store.py::test_unknown_id_is_never_echoed`;
  `test_contract.py::test_id_pattern_rejects_colon_and_bad_length`; malformed ids are 422 at both routes.
- **G7 A store failure never fails a question.** `test_store.py::test_failing_store_starts_empty_and_swallows_writes`;
  `test_store_redis.py::test_unreachable_redis_answers_within_bound` (closed local port, timeouts 0.2 s: `begin` +
  `save` under 1 s).
- **G8 Facts every turn.** `test_briefing_conversation.py::test_follow_up_calls_the_tool_again`,
  `test_legal_conversation.py::test_follow_up_recomputes_tender_facts`.
- **G9 Nothing is logged but outcomes.** `test_store.py::test_logs_hold_no_reference`.
- **G10 Stored = used.** `proc_assistant/tests/test_memory.py::test_stored_tender_is_the_one_the_tool_used`
  ("Non, marché 15, pour 20 jours" with the bind model choosing 20 for `tender`: tender cleared, never 20; choosing
  15: 15 stored) and `::test_tender_and_duration_in_one_question` ("Quel est l'état du marché 12 dans 20 jours ?":
  stored 12 only when the call used 12).
- **G11 Inherited values reach the tool as stored.** `test_memory.py::test_correction_on_what_if_keeps_duration`
  (state `{tender 12, days 30, topic what_if}` + "Non": the call uses 30, never 12) and
  `::test_inherited_tender_bound_as_duration_is_refused` (model routes to `what_if` with the tender suffix: the reply
  is `needs_input`, no simulation text is delivered, state unchanged) and `::test_suffix_collision_never_misbinds`
  (stored tender 12, "Et concernant ce marché, après 12 jours ou 20 jours ?": no suffix is appended; with the bind
  model choosing either token for `tender`, the reply is refused and tender 20 is never bound or stored; a `what_if`
  call with 12 is admitted only because "12 jours" carries its own day cue, never from the stored tender) and
  `::test_suffix_token_found_by_display_not_order` (scripted facts where the suffix fact is not the last one: the
  guard still identifies it).
- **G12 No model sees the state** beyond the masked digit suffix:
  `test_briefing_conversation.py::test_prompts_carry_no_inherited_digit`.

### Rejected alternatives

- Passing the stored tender through `AgentRequest.context`: needs `context_params` on every tool and makes `bind`
  fail with `MissingContext` when nothing is stored; the digit suffix plus the binding guard uses the tested path and
  proves what was bound.
- Echoing a client-supplied unknown id: ids are server-generated.
- One store per assistant: the ruling asks for one implementation.
- A "requested format" field: no producer and no reader (open questions).

## Work units

Common to every unit. Commands run from `platform/` with the dispatcher's virtualenv:
`VENV=$HOME/.cache/afi-venvs/issue-155-conversation-memory-assistants`; environment
`DATABASE_URL=postgresql://afi:afi@localhost:5471/mvp155 REDIS_URL=redis://localhost:6401/0`. Never another port.
No unit installs anything or starts a service. **Each unit's gate runs only its own test files plus files committed
before its wave**, never a peer's. User-facing text in French and Arabic; identifiers in English; module READMEs in
French; no issue number in code or comments. Unit sizes of 6-8 small files are accepted by the decision-maker.

### U1: `proc_conversation` contract, skeleton and test wiring

- **Module:** `platform/modules/proc_conversation` (new), `platform/conftest.py`, `platform/pyproject.toml`
- **Depends on:** none
- **Files:** `platform/modules/proc_conversation/__init__.py`, `.../contract.py`, `.../service.py`,
  `.../migrations/proc_conversation_0001_schema.py`, `.../tests/__init__.py`, `.../tests/test_contract.py`,
  `platform/conftest.py`, `platform/pyproject.toml`.
- **Change:**
  - `contract.py`: `SCHEMA = "proc_conversation"` (reserved, no table); Literals `Assistant`, `BriefingTopicRef`,
    `LegalSectionRef`, `NatureRef`, `CategoryRef` (values of `proc_legal_assistant.models.Category`), `LanguageRef`;
    `CONVERSATION_ID_PATTERN`, `OWNER_ID_PATTERN`; models `ConversationState` (table above; frozen, `extra="forbid"`,
    `strict=True`; validator: `lot` needs `tender`, `category` needs `nature`), `Named`, `Cues`, `Resolution`,
    `Turn(conversation_id, state, continued: bool)`, `ResetRequest`, all with the fields given in Approach;
    functions `read_cues`, `mentions`, `is_amount`, `resolve`, `begin`, `save`, `forget`, `health`, each importing
    its implementation lazily
    (`cues`, `resolution`, `service`). `article` uses `ARTICLE_KEY_PATTERN` from `modules.proc_legal.contract`.
  - `service.py`: `health()`; the memory-store holder `_memory_store = None` and `_reset_memory_store()` (sets it
    back to `None`). U2 adds the store logic using this holder.
  - Root migration creating only the schema, shaped like `modules/language/migrations/language_0001_schema.py`.
  - `conftest.py`: `os.environ["CONVERSATION_STORE"] = "memory"` next to the other stores, and an autouse fixture
    `_fresh_conversation_store` calling `modules.proc_conversation.service._reset_memory_store()`.
  - `pyproject.toml`: `"modules.proc_conversation",` in the independence list on the line after
    `"modules.proc_assistant"`'s line (not at the end, where #147 appends).
- **Tests:** `tests/test_contract.py::test_state_fields_are_references_only`, `::test_state_forbids_extra_fields`
  (`question=`, `amount=`, `awardee=` raise), `::test_lot_requires_tender_and_category_requires_nature`,
  `::test_bounds` (tender 0/10000 rejected, 1/9999 accepted; lot 0/100 rejected; days -1/3651 rejected, 0/3650
  accepted; article `50` and `50 bis` accepted, `50:x` rejected), `::test_id_pattern_rejects_colon_and_bad_length`,
  `::test_state_round_trips_as_json`, `::test_named_accepts_partial_and_out_of_bounds_values`.
- **Done when:** `$VENV/bin/pytest modules/proc_conversation/tests/test_contract.py app/tests/test_architecture.py
  app/tests/test_schema_isolation.py -rs` and `$VENV/bin/lint-imports` are green.

### U7: legal screen: conversation id and « Nouvelle conversation »

- **Module:** `web/`
- **Depends on:** none (codes against the API fixed in this plan: `AskRequest.conversation_id`,
  `AssistantAnswer.conversation_id`, `POST /assistant/conversations/reset` answering 204)
- **Files:** `web/lib/api.ts`, `web/lib/assistant.ts`, `web/app/[locale]/(rassed)/rassed/legal/actions.ts`,
  `web/app/[locale]/(rassed)/rassed/legal/ask-form.tsx`, `web/messages/fr.json`, `web/messages/ar.json`,
  `web/tests/assistant-conversation.test.ts`.
- **Change:**
  - `lib/api.ts`: add `apiPostNoContent(path, body): Promise<{ok: true} | {ok: false; status: number}>`, same
    target, headers and error handling as `apiPost`, never reading the body. `apiPost` is not changed.
  - `lib/assistant.ts`: `conversation_id?: string | null` on `AssistantAnswer`; `CONVERSATION_ID_PATTERN =
    /^[A-Za-z0-9_-]{22}$/`; `conversationIdOf(raw: unknown): string | null`; `nextConversationId(previous, answer)`.
  - `actions.ts`: `AskState` gains `conversationId: string | null`. When `form.get("intent") === "new"`, call
    `apiPostNoContent("/assistant/conversations/reset", {assistant: "legal", conversation_id})` when a valid id is
    held, whatever its result, and return the initial state. Otherwise send `conversation_id` (omitted when null)
    with the question and keep the id with `nextConversationId`; an API error keeps the previous id.
  - `ask-form.tsx`: `INITIAL` gains `conversationId: null`; hidden input `conversation_id`; when an id is held, a
    submit button `name="intent" value="new"` labelled `t("conversation.new")` and the line `t("conversation.active")`.
  - Messages, additive only, a new sub-object `assistant.conversation` in both files: `new` = « Nouvelle
    conversation » / « محادثة جديدة »; `active` = « Conversation en cours : vous pouvez dire « ce marché » ou « cet
    article ». » / « محادثة جارية: يمكنك أن تقول « هذه الصفقة » أو « هذا الفصل ». ». No other key changes.
- **Tests:** `web/tests/assistant-conversation.test.ts`: `conversationIdOf` (22 characters accepted; 21, 23, a colon,
  a number, null rejected); `nextConversationId`; `apiPostNoContent` with a mocked `fetch` answering
  `new Response(null, {status: 204})` returns `{ok: true}` and a 403 returns `{ok: false, status: 403}` (mock
  `next/headers` or whatever `target()` needs); the `ask` action end to end with `@/lib/api` mocked by `vi.mock`:
  with `intent=new` and a held id it calls `apiPostNoContent` once with the reset path and body and returns the
  initial state; with a question it posts the id and keeps the returned one; both message files hold the two keys.
- **Done when:** from `web/`: `npm test` and `npm run build` are green.

### U2: the store

- **Module:** `platform/modules/proc_conversation`
- **Depends on:** U1
- **Files:** `platform/modules/proc_conversation/settings.py`, `.../store.py`, `.../service.py`,
  `.../tests/test_store.py`, `.../tests/test_store_redis.py`, `.env.example`.
- **Change:**
  - `settings.py`: `ConversationSettings(BaseSettings)`, `env_prefix="CONVERSATION_"`, `env_file=REPO_ROOT /
    ".env"`, `extra="ignore"`: `store: Literal["redis","memory"] = "redis"`, `ttl_minutes: int = Field(30, ge=1,
    le=1440)`, `timeout_s: float = Field(0.2, gt=0, le=2)`; `get_conversation_settings()` (`lru_cache`).
  - `store.py`: `ConversationStore` Protocol (`get`, `put(key, value, ttl_s)`, `delete`);
    `MemoryConversationStore(clock=time.monotonic)` (an entry is gone when `clock() >= expires_at`);
    `RedisConversationStore(url, *, prefix="afi:conversation:v1:", timeout_s)` (`redis.Redis.from_url(url,
    decode_responses=True, socket_timeout=..., socket_connect_timeout=...)`, `set(..., ex=ttl_s)`, `delete`).
  - `service.py`: `store()` (the memory singleton in U1's `_memory_store` when `store == "memory"`, else a lazily
    built Redis store); `key(...)` validating both patterns; `begin`, `save`, `forget` as in Approach. Every store
    call is wrapped: an exception logs one WARNING with the operation and the exception class name, never a key or
    value; `begin` falls back to a fresh empty turn, `save`/`forget` to no-ops. An invalid `owner_id` gives a fresh
    turn that is never saved.
  - `.env.example`: `CONVERSATION_STORE=redis`, `CONVERSATION_TTL_MINUTES=30`, `CONVERSATION_TIMEOUT_S=0.2`, with a
    one-line French comment.
- **Tests:** `tests/test_store.py` (memory, injected clock): `test_new_conversation_gets_a_fresh_id_and_empty_state`,
  `test_saved_state_is_found_again`, `test_unknown_id_is_never_echoed`, `test_owner_and_assistant_are_part_of_the_key`,
  `test_state_expires_after_ttl_of_inactivity`, `test_forget_empties_the_conversation`,
  `test_unparseable_stored_value_starts_empty`, `test_failing_store_starts_empty_and_swallows_writes`,
  `test_logs_hold_no_reference`, `test_ttl_setting_bounds` (0 and 1441 rejected, 1 and 1440 accepted).
  `tests/test_store_redis.py` (`pytest.mark.redis`, `skipif(not redis_available())`, prefix
  `afi_test:conversation:<uuid>:`, keys deleted in a `finally`): `test_round_trip_through_redis`,
  `test_save_sets_ttl_and_refreshes_it`, `test_forget_deletes_the_key`, `test_unreachable_redis_answers_within_bound`.
- **Done when:** `$VENV/bin/pytest modules/proc_conversation/tests/test_store.py
  modules/proc_conversation/tests/test_store_redis.py modules/proc_conversation/tests/test_contract.py
  app/tests/test_env_template.py -rs` green, the Redis tests **run, not skipped**.

### U3: number classification, cues and merge rules

- **Module:** `platform/modules/proc_conversation`
- **Depends on:** U1
- **Files:** `platform/modules/proc_conversation/cues.py`, `.../resolution.py`, `.../tests/test_cues.py`,
  `.../tests/test_resolution.py`.
- **Change:** `cues.py`: folding, the number-run rule (digits attached to letters are letters), the six-step
  classification in its order (amount first, then article, tender, lot, days, bare) and the lexicon of the Approach;
  `read_cues(question) -> Cues`, `mentions(question, value) -> bool`, `is_amount(question, value) -> bool`; pure, no
  I/O, no model, no amount or bare value in any output. Article keys through `modules.proc_legal.contract.
  normalize_article_key`. `resolution.py`: `resolve(state, cues, named) -> Resolution` implementing R1-R10 exactly as
  written (R11 is applied by the adapters before `resolve`).
- **Tests:** `test_cues.py`, parametrised, at least one case per lexicon entry in French, Arabic, Tunisian Arabic
  script and arabizi: anaphora with proclitics (`لنفس الصفقة`, `وهذه الصفقة`); look-alikes that must not trigger
  (`marché public`, `le mémoire`, `la procédure` is not a correction; `لا` at the start always is: documented);
  each classification step (`marché 12`, `marché n° 12`, `AO 12.2`, `12/2`, `lot 2`, `القسط 2`, `safka 15`, `sa9a 15`,
  `صفقة ١٥`, `20 jours`, `٢٠ يوما`, `30 nhar`); `test_amount_forms_are_never_references` (generator of G3);
  `test_currency_wins_over_tender_cue` ("Non, le marché 5000 DT.", "marché 5000 dinars", « الصفقة 5000 دينار »,
  "el safka 5000 dt": amount, no tender); `test_article_numbers_are_references` (G13);
  `test_digits_inside_words_are_letters` (G14); `test_mentions_any_class` (`mentions` true for a day, bare, amount or
  Eastern-digit run of the value, false otherwise); `test_bare_numbers_are_flagged_not_returned`;
  `test_issue_turns_fr_ar` (including "Et pour ce même marché, que dit l'article 50 ?" and its Arabic form: anaphora,
  article 50, no bare). `test_resolution.py`: `test_r1_...` to
  `test_r10_...`, `test_issue_dialogue_fr`, `test_issue_dialogue_ar`, `test_fresh_question_inherits_nothing_but_language`,
  `test_correction_of_duration` (`plutôt 20 jours` replaces 30, keeps the tender), `test_bare_correction_is_unclear`
  ("Non, le 15", "Non, 5000"), `test_amount_correction_keeps_tender` ("Non, 5000 DT." with tender 12: tender 12
  inherited, no number in the references), `test_two_named_tenders_inherit_nothing`, `test_lot_only_takes_stored_tender`,
  `test_out_of_bounds_named_is_invalid`.
- **Done when:** `$VENV/bin/pytest modules/proc_conversation/tests/test_cues.py
  modules/proc_conversation/tests/test_resolution.py modules/proc_conversation/tests/test_contract.py -rs` green.

### U4: reset route and access

- **Module:** `platform/modules/proc_conversation`, `platform/app`
- **Depends on:** U2
- **Files:** `platform/modules/proc_conversation/adapters/__init__.py`, `.../adapters/http.py`,
  `platform/modules/proc_conversation/README.md`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_conversation.py`.
- **Change:** `adapters/http.py`: `router = APIRouter(prefix="/assistant", tags=["assistant"])`,
  `@router.post("/conversations/reset", status_code=204)` taking `ResetRequest` and `user: User =
  Depends(identity.current_user)`, calling `contract.forget(...)`, returning `Response(status_code=204)`. `api.py`:
  import the router and append it to the include tuple at lines 59-61. `access.py`: `("POST",
  "/assistant/conversations/reset"): READ_TENDERS`. `test_access.py`: the matching `LITERAL_MATRIX` entry **and**
  the hard-coded length assertion of `test_literal_matrix_equals_policy` (line 253) raised by one, with its comment
  extended ("conversation reset: 1"). `README.md` (French): purpose, the state table, number classification, R1-R10,
  settings, guarantees, that the module never calls a model and never stores text.
- **Tests:** `app/tests/test_api_conversation.py`: `test_reset_answers_204_and_forgets`,
  `test_reset_of_unknown_or_foreign_id_is_204_and_harmless`, `test_reset_rejects_bad_id_with_422`,
  `test_reset_needs_a_session` (401), `test_reset_forbidden_without_read_role` (403, e.g. `legal_admin`).
- **Done when:** `$VENV/bin/pytest app/tests/test_access.py app/tests/test_api_conversation.py
  modules/proc_conversation/tests/test_contract.py modules/proc_conversation/tests/test_store.py -rs` and
  `$VENV/bin/lint-imports` green.

### U5: briefing remembers

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U2, U3
- **Files:** `platform/modules/proc_assistant/contract.py`, `.../memory.py` (new), `.../service.py`,
  `.../README.md`, `.../tests/test_memory.py`, `platform/app/tests/test_briefing_conversation.py`.
- **Change:**
  - `contract.py`: `BriefingRequest.conversation_id: str | None = Field(None, pattern=CONVERSATION_ID_PATTERN)`;
    `BriefingReply.conversation_id: str | None = None`; the pattern imported from `modules.proc_conversation.contract`.
  - `memory.py`: `converse(request, actor_id, ask) -> BriefingReply` exactly as "Briefing turn" steps 1-7, with the
    `number_unclear` fr/ar text, the suffix, the binding guard, `_int_of_display` and the provable-reference rule.
    It never calls a model.
  - `service.py`: **only the four edits** listed in "Briefing turn". Nothing at or above line 16 changes except the
    one new import line inserted after it; line 11 is untouched.
  - `README.md` (French): a "Mémoire de conversation" section.
- **Tests:**
  - `tests/test_memory.py`, with a stub `ask(request, on_reply)` that records the effective request and hands back a
    scripted `AgentReply` (tool calls, facts) through `on_reply`: `test_inherited_tender_is_appended_as_digits`,
    `test_correction_reuses_topic`, `test_explicit_topic_beats_stored_topic`, `test_missing_tender_asks_without_agent`,
    `test_bare_correction_asks_without_agent` ("Non, le 15", "Non, 5000": stub not called, state unchanged),
    `test_amount_in_follow_up_asks_without_agent` ("Non, 5000 DT.", "Non, le marché 5000 DT."),
    `test_fresh_amount_tender_leaves_state_unchanged` ("Quel est l'état du marché 5000 DT ?" with tender 12 stored and
    a call that used 5000: state still tender 12), `test_article_number_is_not_unclear` ("Et pour ce même marché, que
    dit l'article 50 ?": the agent is called, no `number_unclear`), `test_suffix_collision_never_misbinds`,
    `test_suffix_token_found_by_display_not_order`, `test_stored_tender_is_the_one_the_tool_used`,
    `test_tender_and_duration_in_one_question`, `test_uncued_number_is_not_stored` ("état du 12": answered, tender
    not stored), `test_correction_on_what_if_keeps_duration`, `test_inherited_tender_bound_as_duration_is_refused`,
    `test_one_inherited_number_per_turn`, `test_failed_outcome_keeps_previous_state`, `test_language_request_is_sticky`,
    `test_reminder_path_has_no_conversation`, `test_topic_literals_match_conversation_refs`.
  - `app/tests/test_briefing_conversation.py`, reusing `harness`, `world`, `scripted`, `ask`, `clean_tracing`,
    `agent_messages` from `app.tests.test_briefing_end_to_end` (imported; the invented world extended with tenders 12
    and 15): `test_three_turn_dialogue_fr` ("Quel est l'état du marché 12 ?" → tool called with 12; "Et concernant
    ce même marché, quelles sont les prochaines étapes ?" → tool called with 12, no `needs_input`; "Non, je voulais
    dire le marché 15." → same route, tool called with 15), `test_three_turn_dialogue_ar` (« ما هي وضعية الصفقة 12
    ؟ », « وبالنسبة لنفس الصفقة، ما هي الخطوات القادمة ؟ », « لا، قصدي الصفقة 15. »),
    `test_follow_up_without_stored_tender_asks`, `test_new_conversation_starts_empty`,
    `test_expired_conversation_behaves_like_new`, `test_follow_up_calls_the_tool_again`,
    `test_amount_correction_never_binds`, `test_stored_state_holds_no_text`, `test_prompts_carry_no_inherited_digit`,
    `test_route_returns_and_accepts_conversation_id` (HTTP with `signed_in_client`; a malformed id is 422).
- **Done when:** `$VENV/bin/pytest modules/proc_assistant app/tests/test_briefing_end_to_end.py
  app/tests/test_api_briefing.py app/tests/test_briefing_conversation.py -rs` and `$VENV/bin/lint-imports` green.

### U6: legal assistant remembers (core)

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U2, U3
- **Files:** `platform/modules/proc_legal_assistant/models.py`, `.../contract.py`, `.../service.py`, `.../memory.py`
  (new), `.../nature.py`, `.../texts.py`, `.../tests/test_memory.py`.
- **Change:**
  - `models.py`: `AskRequest.conversation_id: str | None = Field(None, pattern=CONVERSATION_ID_PATTERN)`;
    `AssistantAnswer.conversation_id: str | None = None`. The existing `tender`/`lot` bounds stay as they are.
  - `nature.py`: `NatureResult.source` gains `"conversation"`.
  - `texts.py`: fr/ar `needs_target_missing`, `needs_number_unclear`, `needs_amount_missing`,
    `remark_nature_from_conversation` (texts in "Legal turn"), plus required-field table entries if any apply.
  - `memory.py`: `open_turn(request, parsed, owner_id) -> LegalTurn` and `LegalTurn.close(answer)`, steps 1-8 of
    "Legal turn"; `owner_id=None` changes nothing and saves nothing; an invalid merge logs one WARNING and saves
    nothing.
  - `service.py`: the new `ask(..., owner_id=None, ...)` and `_answer(...)`; `_answer` is today's lines 41-97 with
    the required-sections check (step 6) and the `remembered_nature` fallback (step 7) added.
  - `contract.py`: `ask` gains and forwards `owner_id`.
- **Tests:** `tests/test_memory.py` (calls `service.ask` with `make_ports`-style ports and a stub runner, as
  `tests/test_service.py` does): `test_no_owner_means_no_memory`, `test_tender_anaphora_binds_stored_tender`,
  `test_tender_anaphora_without_state_asks_target_missing`, `test_correction_replaces_tender_and_keeps_article`,
  `test_article_anaphora_binds_stored_article`, `test_inherited_tender_that_no_longer_exists_is_target_unknown`,
  `test_screen_fields_beat_stored_tender`, `test_bare_correction_asks_number_unclear` ("Non, le 15", "Non, 5000":
  no procedure, state unchanged), `test_amount_correction_keeps_tender_and_stores_no_amount` ("Non, 5000 DT." with
  tender 12: tender 12 kept, no `5000` in the raw state), `test_amount_tender_is_answered_statelessly` ("Non, le
  marché 5000 DT.", "marché 5000 dinars", « الصفقة 5000 دينار », "el safka 5000 dt" with tender 12 stored: answered
  exactly as with `owner_id=None`, state still tender 12, no `5000` stored), `test_arabizi_correction_has_no_amount_problem`
  ("la, 9asdi el safka 15" with tender 12 stored: tender 15, `amount_problem` cleared, no `procedure` section, no
  `amount_ambiguous`), `test_in_word_digits_do_not_clear_a_real_amount` ("9asdi 300 000 dt": the amount stays),
  `test_article_follow_up_is_not_unclear` ("Et pour ce même marché, que dit l'article 50 ?" → `[tender, article]`),
  `test_two_named_targets_stay_ambiguous` (tender
  20 stored, "Non, marché 12 et marché 15" → `target_ambiguous`, state unchanged), `test_lot_only_takes_stored_tender`
  ("Et pour le lot 2 ?" → tender kept, lot 2), `test_out_of_bounds_screen_values_answer_and_store_nothing` (tender
  10000 / lot 100: answered as today, nothing saved, one WARNING without the value),
  `test_nature_is_inherited_for_a_new_amount`, `test_follow_up_without_amount_asks_amount_missing`,
  `test_corrected_nature_is_stored_when_amount_is_asked` (works procedure, then "Et pour des fournitures non
  informatiques ?" → `amount_missing`, then "Et pour 90 000 DT ?" → procedure computed with supplies, non-IT),
  `test_tender_correction_keeps_procedure_section` (`[tender, procedure]`, "Non, le marché 15." → `amount_missing`),
  `test_nature_correction_keeps_article_and_procedure` (`[article, procedure]`, "Non, des travaux." →
  `amount_missing`), `test_amount_is_never_stored`, `test_needs_input_keeps_previous_state`,
  `test_section_literals_match_conversation_refs`.
- **Done when:** `$VENV/bin/pytest modules/proc_legal_assistant -rs` green (existing tests unchanged and green).

### U8: legal route and end-to-end dialogue

- **Module:** `platform/modules/proc_legal_assistant`, `platform/app/tests`
- **Depends on:** U4 (reset route), U6
- **Files:** `platform/modules/proc_legal_assistant/adapters/http.py`, `platform/modules/proc_legal_assistant/README.md`,
  `platform/app/tests/test_legal_conversation.py`.
- **Change:** the route passes `owner_id=user.id`. README (French): "the assistant writes nothing; the conversation
  module keeps references only", and a "Mémoire de conversation" section.
- **Tests:** `app/tests/test_legal_conversation.py`, HTTP through `signed_in_client` with ports patched as in
  `app/tests/test_api_assistant.py` (invented tenders 12 and 15, an invented article 50):
  `test_three_turn_dialogue_fr` ("Où en est le marché 12 ?" → `[tender]`, 12; "Et pour ce même marché, que dit
  l'article 50 ?" → `[tender, article]`, 12; "Non, je voulais dire le marché 15." → `[tender, article]`, 15, article
  kept), `test_three_turn_dialogue_ar` (« أين وصلت الصفقة 12 ؟ », « وبالنسبة لنفس الصفقة، ماذا يقول الفصل 50 ؟ »,
  « لا، قصدي الصفقة 15. »), `test_nature_dialogue_fr` (works and an invented amount → procedure; "Et pour 90 000 DT
  ?" → procedure, works inherited; "Et pour des fournitures ?" → `amount_missing`),
  `test_follow_up_without_stored_tender_asks`, `test_other_users_id_starts_empty`, `test_reset_then_follow_up_asks`,
  `test_expired_conversation_behaves_like_new`, `test_follow_up_recomputes_tender_facts`,
  `test_amount_correction_never_becomes_tender`, `test_stored_state_holds_no_text_or_amount`.
- **Done when:** `$VENV/bin/pytest app/tests/test_api_assistant.py app/tests/test_assistant_end_to_end.py
  app/tests/test_legal_conversation.py modules/proc_legal_assistant -rs` and `$VENV/bin/lint-imports` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U7 | No dependency. U1: `proc_conversation` skeleton, `conftest.py`, `pyproject.toml`; U7: `web/` only. |
| 2 | U2, U3 | Both need only U1 (contract, store holder, autouse fixture, all committed in wave 1). U2: `settings.py`, `store.py`, `service.py`, store tests, `.env.example`; U3: `cues.py`, `resolution.py`, their tests. No shared file; neither gate runs the other's tests. |
| 3 | U4, U5, U6 | U4 needs U2; U5 and U6 need U2 and U3. U4: `proc_conversation/adapters`, its README, `app/api.py`, `app/access.py`, `test_access.py`, `test_api_conversation.py`; U5: `proc_assistant` files listed and `test_briefing_conversation.py`; U6: `proc_legal_assistant` core files. No shared file; gates run only own and committed tests. |
| 4 | U8 | Needs U4 and U6. |

## Test strategy

The plan states the behaviour (classification, R1-R11, the briefing and legal turn steps, G1-G14, the issue's
dialogue); tests are named after rules and dialogues; end-to-end tests assert which tender the **tool or port** was
called with, not what the memory module returned, so the three points of truth stay separate.

Commands, from `platform/` with the environment above:

1. `$VENV/bin/lint-imports`
2. `$VENV/bin/pytest modules/proc_conversation modules/proc_assistant modules/proc_legal_assistant app/tests -rs`
3. `$VENV/bin/pytest -m redis modules/proc_conversation -rs`: the Redis tests must run (CI sets
   `AFI_TESTS_FORBID_SKIPS=1`).
4. `AFI_TESTS_FORBID_SKIPS=1 $VENV/bin/pytest -rs` (full suite).
5. From `web/`: `npm test`, `npm run build`.

No test needs AFI's data. The quality of a real local model's follow-up wording is not testable here (manual QA);
the click path of the legal screen goes to browser QA beyond the mocked action test.

## Edge cases

- First turn, no id: fresh conversation; a tender anaphora with nothing stored asks.
- Another user's, another assistant's, an expired or a well-formed unknown id: fresh id, empty state. A malformed id:
  422.
- Exactly at the TTL: expired; one second before: alive.
- "Non" alone with a stored route: same route, stored references, one inherited number at most.
- "Non, le 15", "Non, 5000", "la, 15": ask (`number_unclear`), state unchanged.
- "Non, 5000 DT.": briefing asks; legal treats 5000 DT as this turn's amount only (procedure section), keeps tender
  12, stores no amount.
- "marché 12 … dans 20 jours": the briefing stores 12 only if the executed call used 12.
- State `{tender 12, days 30, what_if}` + "Non": simulation with 30; a model route to `what_if` that binds the tender
  suffix is refused.
- Two named tenders: legal `target_ambiguous`, state unchanged; briefing stores a tender only if the call used a
  cued one.
- A lot alone: takes the stored tender; with none, legal `target_incomplete`.
- Screen tender 10000 or lot 100: answered as today, no state written.
- A stored tender that has gone: legal `target_unknown`; briefing as for any unknown tender.
- Redis down: answered as a first turn, fresh id, nothing remembered; at most the configured timeouts per call.
- Two concurrent turns on one conversation: last save wins (accepted).
- "Non, le marché 5000 DT.": currency wins; briefing asks; legal answers as today, statelessly; nothing stored.
- "que dit l'article 50 ?" in a follow-up: an article reference, never `number_unclear`.
- "la, 9asdi el safka 15": `9asdi` holds no number; tender 15; the parser's spurious `amount_ambiguous` is cleared.
- Stored tender 12 and "Et concernant ce marché, après 12 jours ou 20 jours ?": no suffix (collision); a tender
  binding is refused; 12 can reach `what_if` only as "12 jours".

## Project rules

- **Numbers from code.** Tender facts, deadlines, thresholds and risks still come from tools and ports on every turn
  (G8). The state holds references, never a computed figure; a number becomes a reference only by code (G3).
- **Humans decide.** No write besides the reference state; nothing is awarded, approved, signed, notified or paid.
  The reminder path is untouched.
- **Data protection.** The state cannot hold text, amounts, estimates or names (G1, G2, G3); it lives in the
  platform's Redis, never reaches a model beyond a masked digit (G12), and logs carry outcomes only (G9). Every model
  call still goes through `inference` by task name via the skeleton; no new task name.
- **Citations.** An inherited article is looked up again, with its version, by the existing facts code.
- **Languages.** New user-facing texts (legal `needs_*` and remark, briefing `number_unclear`, two screen keys) in
  French and Arabic; the Arabic screen text renders right to left.
- **Module boundaries.** `proc_assistant` and `proc_legal_assistant` import only `modules.proc_conversation.contract`;
  `proc_conversation` imports only `modules.proc_legal.contract` and `kernel`. `lint-imports` gates U1, U4, U5, U8.

## Interaction surface

- **`BriefingRequest` / `BriefingReply`**: one optional field each. Consumers: `proc_assistant/adapters/http.py:20`,
  `app/tests/test_api_briefing.py`, `app/tests/test_briefing_end_to_end.py`; #160's screen will send and read
  `conversation_id` and call the reset route with `assistant="briefing"`. `_ask` gains an optional `on_reply`
  keyword; no caller outside `service.py`.
- **`AskRequest` / `AssistantAnswer` / `ask`**: one optional field or keyword each. Consumers:
  `proc_legal_assistant/adapters/http.py:13`, `app/tests/test_api_assistant.py`,
  `app/tests/test_assistant_end_to_end.py`, `web/lib/assistant.ts`, the legal `actions.ts`.
  `web/tests/assistant.test.ts` greps `access.py` for the `/assistant/ask` line, which is unchanged.
- **`web/lib/api.ts`**: one new export; `apiPost` and `apiGet` unchanged for their callers.
- **Routes:** `POST /assistant/conversations/reset`; `access.py`, `test_access.py` (entry and length), `app/api.py`.
  The module is not in `MODULES` (no health route, like `proc_legal_assistant`).
- **Schema:** no table; a root migration creates an empty `proc_conversation` schema.
- **Settings:** three `CONVERSATION_*` variables in `.env.example`; `conftest.py` forces `memory`. Railway needs no
  new variable.
- **Roles:** reset and both assistant routes are `READ_TENDERS`.
- **Events and jobs:** none; no worker or voice entry point uses the assistants' contracts.
- **Screens:** the legal screen only (fr and ar). The briefing screen is #160's.
- **Parallel branches:** `proc_assistant/service.py` (#147 edits line 11; this plan edits only after line 16),
  `platform/pyproject.toml` (insert after `proc_assistant`, #147 appends at the end), `web/messages/*.json` (#160 adds
  keys elsewhere; this plan adds `assistant.conversation` only). `proc_assistant/tools.py`, `grounding.py`,
  `numerals.py`, `lexicon.py`, `proc_or/*` and `proc_drafts/*` are not touched.

## Risks and open questions

- Non-blocking: **"requested format"** is in the issue and the rulings but neither assistant has a format concept,
  so the field would have no producer and no reader. Assumption: left out; adding it is one Literal field.
- Non-blocking: "prochaines étapes" has no route; the briefing model routes it. The end-to-end test scripts the
  route and proves the tender by the tool argument.
- Non-blocking: the legal assistant takes its reply language from the screen locale; text language cues apply to
  the briefing only.
- Non-blocking: lexicon recall and over-asking. A follow-up outside the lexicon is a fresh question; a number
  without its cue in a follow-up makes the assistant ask. Asking is preferred to binding a wrong tender (ruling).
- Non-blocking: a fresh briefing question with an uncued number ("état du 12") is answered as today but its tender
  is not remembered, so a following "ce marché" asks for the number.
- Open blocker issues: none. #12, #49, #87 are closed; #30 has no conversation store to reuse.

## Verification

1. Quality gates (Test strategy 1 to 5).
2. Real path: `docker compose up`, sign in as a `procurement_officer`, open the legal screen, ask "Où en est le
   marché N ?" for a loaded tender, then "Et pour ce même marché, que dit l'article 50 ?", then "Non, je voulais dire
   le marché M."; the second answer shows tender N with the article, the third tender M with the article; then
   "Non, 5000" asks to clarify; « Nouvelle conversation » empties the form, and "ce marché" asks for the number. The
   same in Arabic. Briefing: `curl` three turns on `POST /assistant/briefing` passing back `conversation_id`.
   `redis-cli --scan --pattern 'afi:conversation:*'` shows small JSON values of references with `TTL` near 1800.
3. Regression signs: a single-question answer that changes; `needs_input` on a fresh question that names its tender
   with its keyword; keys without TTL; a stored value holding text or an amount.

## Out of scope

- The briefing screen and its id handling (#160).
- A chat history on the legal screen.
- Conversation memory for Dalila (#30) or voice.
- Model-based reference resolution; storage of message text.
- A "requested format" (open questions).

## Design review

### Round 1 (Codex `gpt-6.1-sol`, effort `max`), then the decision-maker's rulings

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** DO NOT IMPLEMENT (one blocker)

**Raised and fixed:**

- *Blocker (red team): an amount could become a tender.* Old R7 took a lone integer in a correction as the tender,
  so "Non, 5000 DT." would bind and store 5000. Now every number is classified once (tender, lot, days, amount,
  bare) and only tender, lot and day runs are references; amount and bare values never leave `read_cues`; a bare
  number in a follow-up asks (`number_unclear`), and the briefing also asks on an amount in a follow-up. New R7,
  briefing steps 2 and 5, legal step 4; G3 with generator tests over amount forms in FR, AR and arabizi; dialogue
  tests "Non, 5000 DT." and "Non, 5000" with tender 12 stored (ruling 1).
- *Provable references not proven (both).* The plan stored the cued tender even when the binder chose another
  number. Verified that the skeleton exposes executed calls (`agent/contract.py:430-455`, `agent/graph.py:230-249`);
  `_ask` now hands the `AgentReply` to `memory.converse` through an `on_reply` keyword (two small edits after line
  16), and the stored tender is the value the executed call used, only when it is tender-cued or inherited, else
  cleared. G10 tests "Non, marché 15, pour 20 jours" and "marché 12 … 20 jours" (ruling 2).
- *Tender suffix can become a duration (audit).* At most one inherited number per turn, chosen by the effective
  topic (`what_if` → duration only), and a binding guard that refuses any executed binding not from a cue or the
  matching suffix. G11: `{tender 12, days 30, what_if}` + "Non" simulates 30, never 12; a model route to `what_if`
  binding the tender suffix is refused. Every briefing route needs at most one number, so "route needs two" cannot
  arise (ruling 3).
- *Legal: reinterpreted numbers stayed amounts; ambiguity overwritten; lot-only and out-of-bounds inputs could not
  build `named` (both).* `named` is now a loose `Named` model; a cued value the legal parser took as the amount
  clears `parsed.amount`; inheritance never replaces a non-empty `parsed.targets`, so two named targets stay
  `target_ambiguous` (R8); a lot alone takes the stored tender (R9); validation happens after the merge and an
  invalid merge answers as today and stores nothing, logged (R10). Tests named in U6 (ruling 4).
- *Corrected nature lost when the amount is asked (red team).* An `amount_missing` answer now stores the merged
  references, so the corrected nature and category are kept and the next amount uses them; the amount is still never
  stored. `test_corrected_nature_is_stored_when_amount_is_asked` (ruling 5).
- *Mixed sections dropped (both).* Stored sections are kept on a correction (and `procedure` on a continuation that
  names no tender or article): after `[tender, procedure]` or `[article, procedure]` a correction without an amount
  asks `amount_missing`. Two tests in U6 (ruling 6).
- *Reset 204 throws in `apiPost` (both).* New additive `apiPostNoContent` in `web/lib/api.ts`; `apiPost` unchanged;
  the reset action tested with a mocked 204 and `vi.mock("@/lib/api")` (ruling 7).
- *Wave 2 gates depended on each other (audit).* Each unit's gate now lists only its own and already committed test
  files; the `conftest.py` env var and autouse reset fixture moved to U1, with the store holder in U1's `service.py`
  (ruling 8).
- *`LITERAL_MATRIX` length (audit).* U4 now raises the hard-coded length at `test_access.py:253` (ruling 9).

**Raised and accepted as is:** unit size of 6-8 small files (audit, minor): accepted by the decision-maker
(ruling 10).

**Raised and rejected:** none.

**Interpretation recorded:** ruling 1's "leave the state unchanged" for "Non, 5000 DT." is read, on the legal
assistant, as: the tender and lot stay as stored and no field holds 5000; the turn may still answer the procedure
for that amount (a legitimate amount correction), and its sections may record `procedure`. On the briefing, the turn
asks and the state is fully unchanged.

**Could not be checked:** the future implementation, browser behaviour, and pending edits on the parallel branches.

### Round 2 (Codex `gpt-6.1-sol`, effort `max`), the last round, then the decision-maker's rulings

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT

Both reports raised the same four findings, confirmed by read-only probes of the parser and binder. The decision-maker
ruled on each; the rulings are applied below as fixes. **No third audit round runs:** the residual risk is accepted
by the decision-maker, to be verified by the named tests, the spec audit of `/implement-plan` and the image tests.

**Raised and fixed:**

- *Blocker (both): currency lost to the tender cue.* Tender and lot were classified before amounts, so "Non, le
  marché 5000 DT." became tender 5000 (the binder and `parsing.py:119` agree), and the cue-based storage accepted it.
  Ruling 1: classification order is now **amount first**; a run next to a currency or amount word is an amount even
  after a tender, lot or article cue. New R11: an amount value never enters `Named` on either assistant, even when
  the legal parser returned it as a target or the binder bound it; the turn is answered as today, statelessly for that
  value, state unchanged (legal step 1; briefing steps 2, 5 and 6 through the contract predicate `is_amount`). G3's
  generator now also prefixes every amount form with tender, lot and article cues; named tests on both assistants for
  "Non, le marché 5000 DT.", "marché 5000 dinars", and Arabic and arabizi forms.
- *Blocker (audit), major (red team): article follow-ups asked for clarification.* The classifier had no article
  class, so "que dit l'article 50 ?" was `bare` and returned `number_unclear`, breaking the planned dialogues.
  Ruling 2: an `article` class (`article`, `art.`, `l'article`, `الفصل`, `المادة`, `fasl`, `el fasl`, …) before
  `bare`, keyed by `proc_legal.contract.normalize_article_key`; an article number is a reference, never unclear (R7,
  G13); cue tests and both three-turn dialogues cover it.
- *Major (both): the arabizi repair missed the parser's error.* "la, 9asdi el safka 15" gives `amount_problem=
  "amount_ambiguous"` (the 9 of `9asdi`, `parsing.py:44`), which the round-1 repair did not clear. Ruling 3: in
  `read_cues`, a digit attached to letters is a letter (except an exact unit such as `5000dt`, `20j`); in the legal
  adapter, when `read_cues` reports no amount and no bare run, the parser's `amount` and `amount_problem` are cleared
  (legal step 2). Tests `test_arabizi_correction_has_no_amount_problem` (tender 15, no amount problem),
  `test_in_word_digits_do_not_clear_a_real_amount`, `test_digits_inside_words_are_letters`.
- *Major (audit): suffix identified by fact order.* `FactTable.issue` deduplicates by display
  (`placeholders.py:159-171`), so "… après 12 jours ou 20 jours ? (12)" reuses the first token and "the last fact"
  was 20. Ruling 4: the suffix token is found by its span, the fact whose display is exactly the appended digits,
  never by order. Facts carry no offset (`agent/contract.py:187-196`), so the span is made unique by a collision
  rule: when the question already mentions the inherited value (`mentions`), no suffix is appended and that number
  must carry its own cue. Tests `test_suffix_collision_never_misbinds` (the audit's case: tender 20 never bound or
  stored, no 12-day simulation from the tender) and `test_suffix_token_found_by_display_not_order`.

**Raised and rejected:** none.

**What changed in the units:** U1 contract gains `mentions` and `is_amount` (signatures) and the `articles` field of
`Cues`; U3 implements the new classification, the letter rule and both predicates, with the new cue tests; U5 adds
the collision rule, span identification of the suffix, the amount-used rule and five tests; U6 adds R11, the
in-word-digit repair and five tests; U8's amount test covers the new forms. No file moved between units; the waves
are unchanged.

**Could not be checked:** the future implementation and its probes against the real binder, browser behaviour, and
pending edits on the parallel branches.
