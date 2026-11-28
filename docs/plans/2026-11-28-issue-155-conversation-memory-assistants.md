# Rassed: conversation memory for the assistants (references and corrections across turns)

- **Issue:** #155 (kata `ns2s`)
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** new `platform/modules/proc_conversation`; `platform/modules/proc_assistant` (contract, new
  `memory.py`, two lines of `service.py`, README); `platform/modules/proc_legal_assistant` (models, contract, service,
  nature, texts, new `memory.py`, HTTP adapter, README); `platform/app` (`api.py`, `access.py`, tests);
  `platform/pyproject.toml`, `platform/conftest.py`, `.env.example`; `web/` (legal screen, `lib/assistant.ts`,
  messages)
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
screen belongs to #160, which wires the id this issue returns.

Parallel work constrains the file lists: #147 moves `proc_assistant/{grounding,numerals,lexicon}.py` and edits one
import near the top of `proc_assistant/service.py` (line 11); #146 edits `proc_or/*` and `proc_assistant/tools.py`;
#160 adds the briefing page, a `proc_drafts` draft kind and message keys. This plan touches none of those files
except `proc_assistant/service.py`, where it changes two lines far from line 11, and the web message files, where it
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
  and runs the LangGraph agent with `AgentRequest(question=..., context={"language": ...})`.
- `platform/modules/proc_assistant/languages.py:25-41`: detection by code on every question; an override wins for
  the reply language; arabizi is converted to Arabic script only when detection says `aeb`/`Latn`, which it still
  does when an override is given.
- There is **no question parser** for tender numbers in `proc_assistant`. Numbers are masked by
  `platform/modules/agent/graph.py` `mask_input` (line 140) into user facts, and `agent/tools.py` `bind` binds a tool
  field when exactly one user fact parses as its type, else asks the `proc.briefing_bind` model, else returns
  `needs_input` (`agent/graph.py` around line 218). The route is chosen by the `proc.briefing_route` model
  (`agent/graph.py:151`) unless the spec has one route.
- `platform/modules/proc_assistant/briefing.py:72`: every tool has `context_params=["language"]`; tool inputs are
  `TenderInput(tender: int)` and `WhatIfInput(evaluation_max_days: int)` (`proc_assistant/tools.py:40-52`, a file
  this plan does not touch). `briefing.py:150`: the code text for `needs_input` asks for "le numéro du marché ou la
  durée". `briefing.py:22`: `TOPIC_QUESTIONS` are digit-free code questions used when only a topic is sent.
- `platform/modules/agent/contract.py:450-456`: `AgentReply` carries `facts` and `tool_calls`; `BriefingReply` does
  not, so after `_ask` returns, only `route` and `outcome` are known.

Legal assistant (`proc_legal_assistant`):

- `platform/modules/proc_legal_assistant/adapters/http.py:13-16`: `POST /assistant/ask` with
  `user: User = Depends(identity.current_user)`; only `user.roles` is read.
- `platform/modules/proc_legal_assistant/service.py:34-97`: `ask(request, *, can_read_risk, as_of, ports, runner)`.
  Line 40 is where text first becomes structured parameters: `parsed = parse(request.question,
  ports.normalize_article_key)`. Line 44: the screen's `tender`/`lot` fields are a "screen reference"; line 45
  `resolve_target` merges it with the question's references, and two different references give
  `target_ambiguous`, not a replacement. Line 50: nature from the tender's kind, else the question's words. Lines
  57-65: sections come from what is present (`tender` if a target, `article` if articles, `procedure` if an amount,
  else `search`). No model chooses a section; the model only picks notes (`notes.py`).
- `platform/modules/proc_legal_assistant/parsing.py:14-40`: `TargetRef(tender, lot)`, `Parsed(amount: Decimal,
  amount_problem, articles: list[str], targets)`; `_TENDER` needs a keyword and a number; no anaphora vocabulary.
- `platform/modules/proc_legal_assistant/nature.py:30-35`: `NatureResult(nature, category, source:
  Literal["tender","question","unknown"], question_nature, tender_nature)`.
- `needs_input` reasons today: `amount_ambiguous`, `amount_too_precise`, `target_unknown`, `target_ambiguous`,
  `target_incomplete`, `nature_unknown`, `category_unknown` (texts in `texts.py` as `needs_*`). A question with no
  amount gets `search` or `article`, never a request for the amount. No duration, no format, language comes only from
  `request.language`.
- `platform/modules/proc_legal/contract.py:24-27`: `ARTICLE_KEY_PATTERN`, the canonical article-key regex, public in
  the contract.

Web (legal screen):

- `web/app/[locale]/(rassed)/rassed/legal/actions.ts:8-12`: `AskState = {answer, error, question}`; line 26 posts
  `{question, language, tender, lot}` to `/assistant/ask` through the server-only `apiPost` (`web/lib/api.ts:35`).
- `web/app/[locale]/(rassed)/rassed/legal/ask-form.tsx:8,27`: `INITIAL` state and one `useActionState`; one answer
  shown at a time; messages from `useTranslations("assistant")`.
- `web/lib/assistant.ts:71-84`: the `AssistantAnswer` type; `isAnswer` at line 135 checks the shape.
- `web/messages/fr.json:463` and `web/messages/ar.json:463`: namespace `assistant`. `web/tests/i18n.test.ts:38`
  checks that French and Arabic have the same keys.

Platform:

- `platform/kernel/config.py:167`: `redis_url` from `REDIS_URL`. `platform/modules/inference/cache.py`: the only
  key-value Redis prior art: a `Cache` protocol with `MemoryCache(clock=...)` and `RedisCache(url, prefix,
  socket_timeout_s)` using `SET ... EX`; failures fail open through `BoundedCache`.
- `platform/kernel/testing.py:200`: `redis_available(url=None, timeout=0.5)`; Redis tests carry
  `pytest.mark.redis` and a `skipif(not redis_available())` (pattern in
  `platform/modules/inference/tests/test_cache_redis.py`), with a unique `afi_test:<thing>:<uuid>:` key prefix.
- `platform/conftest.py:26-39`: stores forced to `memory` via `os.environ`; `:107-120`: autouse fixtures reset
  module memory stores.
- `platform/pyproject.toml:78-81`: the import-linter `independence` list, explicit; a new module must be added.
- `platform/app/tests/test_architecture.py:15`: every module needs `__init__.py`, `contract.py`, `service.py`,
  `tests/__init__.py`. `platform/app/tests/test_schema_isolation.py:159`: every module needs
  `migrations/<m>_0001...` as its single root revision.
- `platform/app/access.py:91,99`: policy entries for both assistant routes (`READ_TENDERS`);
  `platform/app/tests/test_access.py:59` (`test_policy_covers_every_route_exactly`) and `:249`
  (`test_literal_matrix_equals_policy`) fail if a new route has no policy entry or no matrix entry.
- `platform/modules/identity/contract.py:178`: `current_user(request) -> User` (`User.id` is a uuid4 hex string);
  `platform/modules/identity/testing.py:37`: `signed_in_client(app, monkeypatch, roles) -> (TestClient, User)`.

**What does not exist** (from exploration):

- No conversation id, conversation store, session-scoped state or Redis use in either assistant; no sliding or idle
  TTL anywhere (only fixed `SET EX`); no shared Redis client factory.
- No anaphora or correction vocabulary in any language; no code parser of tender numbers in `proc_assistant`; no
  "requested format" concept in either assistant; no "next steps" route in the briefing (the model routes such a
  question to `tender` or `save_tender`).
- No `needs_input` reason in the legal assistant for a missing tender reference or a missing amount.
- No reset button or reset route; the legal screen keeps one answer, not a history.
- No `NotImplementedError` stubs in either assistant.

## Approach

A new module, `proc_conversation`, owns everything that both assistants share: the closed state schema, the store
(Redis, memory fake), the lexicon of follow-up cues, and the merge rules. Each assistant gets a small `memory.py`
adapter that maps its own parameters to the shared references, calls the contract before its own logic, and saves
after. The assistants' existing logic stays where it is; facts are still produced by their tools every turn.

### The state (closed schema)

`ConversationState` (frozen, `extra="forbid"`, `strict=True`), every field optional:

| Field | Type | Meaning |
| --- | --- | --- |
| `tender` | `int`, 1 to 9999 | last tender referenced |
| `lot` | `int`, 1 to 99 | its lot, only together with `tender` |
| `topic` | `BriefingTopicRef` (Literal, same values as `BriefingTopic`) | last briefing route |
| `sections` | `tuple[LegalSectionRef, ...]`, at most 4 (`tender, article, procedure, search`) | last legal sections |
| `evaluation_max_days` | `int`, 0 to 3650 | last duration |
| `article` | `str` matching `proc_legal.contract.ARTICLE_KEY_PATTERN`, max 32 | last article key |
| `nature` | `Literal["works","supplies","services","studies"]` | last nature |
| `category` | Literal of the four legal categories | last category, only together with `nature` |
| `language` | `Literal["fr","ar","aeb"]` | a reply language the person **asked for** explicitly |

No other field. There is no field for text, an amount, an estimate, a name, a date or a fact. The stored value is
`state.model_dump_json()` and nothing else.

### Ids, keys, expiry

- `conversation_id`: `secrets.token_urlsafe(16)` (22 characters), `CONVERSATION_ID_PATTERN = r"^[A-Za-z0-9_-]{22}$"`.
- Key: `afi:conversation:v1:{assistant}:{owner_id}:{conversation_id}`, `assistant` in `briefing | legal`,
  `owner_id` = `User.id`, checked against `^[A-Za-z0-9_-]{1,64}$` (no `:` can reach the key).
- `begin(assistant, owner_id, conversation_id)`: a given id whose key holds a valid state continues; anything else
  (no id, unknown, expired, another user's, another assistant's, unparseable stored value) gets a **fresh** id and an
  empty state. A given id is echoed only when its state was found.
- Every turn ends with `save`, which writes the state with `SET key value EX ttl`; the TTL therefore restarts at each
  turn (idle expiry). Setting `CONVERSATION_TTL_MINUTES`, default 30, 1 to 1440.
- `forget` deletes the key. The reset route always answers 204, whether the key existed or not.
- Store choice: `CONVERSATION_STORE` = `redis` (default) or `memory`. Redis URL: `kernel.config.get_settings().redis_url`.
  Connect and read timeouts `CONVERSATION_TIMEOUT_S`, default 0.2, max 2.

### Cues and merge rules (code, before routing)

`read_cues(question) -> Cues` works on a folded copy of the question (case folded, accents removed, Eastern Arabic
digits mapped to ASCII, Arabic tatweel and diacritics removed, Arabic proclitics `و ل ب ف` allowed before a lexicon
word). `Cues` fields: `tender_anaphora`, `article_anaphora`, `correction`, `continuation` (booleans); `tender`, `lot`,
`days`, `bare_integers` (ints or count); `language` (`fr|ar|aeb|None`). Initial lexicon (the implementer may add
synonyms, never remove these; each entry gets a test):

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
- Tender reference: keyword (`marché`, `ao`, `appel d'offres`, `الصفقة`, `صفقة`, `طلب العروض`, `safka`, `sa9a`,
  `safqa`) + optional `n°|no|numéro|رقم|عدد` + integer 1-9999 + optional `.k`/`/k` or `lot k`/`القسط k` for the lot.
- Duration: integer 0-3650 followed by `jour(s)`, `j`, `يوم`, `يوما`, `أيام`, `ايام`, `nhar`, `iyem`, `ayam`.
- Language: `en arabe`, `en français`, `en francais`, `en tunisien`, `بالعربية`, `بالعربي`, `بالفرنسية`,
  `بالفرنساوي`, `بالتونسي`, `bel 3arbi`, `bil 3arbi`, `bel fransi`, `bel francais`, `bel tounsi`
  (arabe→`ar`, français→`fr`, tunisien→`aeb`).

`resolve(state, cues, named) -> Resolution(references: ConversationState, inherited: frozenset[str], reuse_route:
bool, missing_tender: bool)`, where `named` is a `ConversationState` of what the question (or the screen) names
explicitly. The rules, each with its test in `test_resolution.py`:

- **R1, explicit beats stored.** A field named in `named` is used, whatever the state holds.
- **R2, anaphora binds.** With `tender_anaphora`, a correction or a continuation, and no named tender, the stored
  `tender` (and its `lot`) is inherited. With `article_anaphora`, a correction or a continuation, and no named
  article, the stored `article` is inherited.
- **R3, a tender anaphora with nothing to bind asks.** `tender_anaphora`, no named tender and no stored tender gives
  `missing_tender=True`.
- **R4, a correction keeps the rest.** With `correction`, every stored reference the question does not name is
  inherited (tender/lot, article, duration, nature/category) and `reuse_route=True` when a topic or sections are
  stored. A continuation inherits the references but not the route.
- **R5, a fresh question starts fresh.** With no cue at all, nothing is inherited except `language`.
- **R6, language is sticky.** `language` = named language, else stored language. It is a preference, not a fact.
- **R7, a lone number in a correction.** In a correction turn with exactly one bare integer (no keyword, no day
  unit) and a stored tender, that integer is the named tender ("non, le 15"). Otherwise a bare integer is never a
  reference.
- **R8, pairs stay paired.** `lot` is never kept without its `tender`; `category` never without its `nature`; a
  named tender without a lot clears the stored lot.

### Briefing turn (`proc_assistant/memory.py`)

`service.brief` changes one line: `return _ask(request)` becomes `return memory.converse(request, actor_id, _ask)`,
plus one import line `from modules.proc_assistant import memory` placed after line 16 (away from line 11). The
reminder path is unchanged and carries no conversation (`conversation_id=None`).

`converse(request, actor_id, ask)`:

1. `turn = conversation.begin("briefing", actor_id, request.conversation_id)`.
2. `cues = conversation.read_cues(request.question or "")`; `named = ConversationState(tender=cues.tender,
   lot=cues.lot, evaluation_max_days=cues.days, language=request.language or cues.language)`.
3. `res = conversation.resolve(turn.state, cues, named)`.
4. `res.missing_tender`: return at once, without calling the agent, `BriefingReply(text=briefing.TEXTS
   ["needs_input"][lang], outcome="needs_input", route=None, model_written=False, language=...)`, save the
   unchanged state, set the id.
5. Build the effective request: `topic = request.topic or (turn.state.topic if res.reuse_route else None)`;
   `language = res.references.language` (else `None`, so detection still decides); `question = request.question`
   plus a suffix ` (N)` with the digits of the inherited tender when `"tender" in res.inherited`, or of the inherited
   duration when the effective topic is `what_if` and `"evaluation_max_days" in res.inherited`. The suffix is digits
   only so that language detection and arabizi conversion are unaffected; the agent's masking turns it into a user
   fact that `bind` binds like a typed number. With a topic-only request and a suffix, the question is
   `TOPIC_QUESTIONS[topic][agent_language]` plus the suffix (built by `converse`, not by `service.py`).
6. `reply = ask(effective_request)`.
7. New state, by outcome: `answered` or `code_answer` → `res.references` with `topic = reply.route` when it is a
   briefing topic, and `tender`/`evaluation_max_days` set by the **provable-reference rule** below;
   any other outcome → the previous state with only `language` updated. Save, then return `reply` with
   `conversation_id`.

**Provable-reference rule** (a rule, with a test): the state never holds a tender or duration the code cannot prove
was the one the turn used. After an answered turn on `tender`/`save_tender`, the stored tender is the named one
(cue), else the inherited one (suffix), else the single bare integer of the question when there is exactly one; if
none of these holds, the stored tender is **cleared**. The same for `evaluation_max_days` on `what_if`. Other routes
leave them as resolved.

### Legal turn (`proc_legal_assistant/memory.py`)

`ask` gains `owner_id: str | None = None`. `None` (direct callers, existing tests) means no memory at all and
`conversation_id=None` in the answer. The route passes `owner_id=user.id`. The body of today's `ask` from line 41
moves unchanged into `_answer(request, parsed, remembered_nature, ...)`; the new `ask`:

1. parses as today (line 40);
2. `turn = memory.open_turn(request, parsed, owner_id)`: `begin("legal", ...)`, `read_cues(question)`, `named` from
   the legal parser (the single target of `parsed.targets` or the screen fields; the first of `parsed.articles`;
   nature and category from `nature.resolve(question, None)` when the question names them), `resolve(...)`;
3. `res.missing_tender` → `needs_input`, reason `target_missing` (new fr/ar text: "Indiquez le numéro du marché
   concerné.");
4. an inherited tender becomes `parsed.targets = [TargetRef(tender, lot)]` (so `resolve_target` still checks that
   it exists and answers `target_unknown` if it no longer does); an inherited article becomes
   `parsed.articles = [article]`;
5. **amount rule**: a correction or continuation with no amount, no article and no target (named or inherited) while
   the stored sections contain `procedure` gives `needs_input`, reason `amount_missing` (new fr/ar text: "Indiquez le
   montant estimé du marché, toutes taxes comprises."). The amount itself is never stored, never inherited;
6. `remembered_nature`: when an amount is present, the question names no nature and there is no tender target, an
   inherited nature (and category, or `category_of(nature, detect_it(question))` when the question gives only the IT
   marker) is used as `NatureResult(..., source="conversation")`, and a code remark `remark_nature_from_conversation`
   (fr/ar) says the nature was taken from the previous question;
7. `_answer(...)`, then `turn.close(answer)`: an `answered` answer stores `res.references` with `sections =
   answer.sections`, tender/lot only when `"tender"` is in the sections, article only when `"article"` is; a
   `needs_input` answer keeps the previous state. Save and return the answer with `conversation_id`.

The screen's `tender`/`lot` fields count as named references (R1), as they already count as references today.

### Reset

`POST /assistant/conversations/reset`, body `ResetRequest(assistant: Literal["briefing","legal"], conversation_id:
str pattern)`, user from `identity.current_user`, calls `conversation.forget(assistant, user.id, id)`, answers 204
with no body. Policy `READ_TENDERS`, like both assistant routes. The legal screen calls it from « Nouvelle
conversation », then shows an empty form; #160 calls it with `assistant="briefing"`.

### Guarantees, each with the test that fails if it is broken

- **G1 References only.** `ConversationState` rejects any other field, and each field is an int with bounds, a
  Literal, a tuple of Literals or a pattern-constrained string. `proc_conversation/tests/test_contract.py::
  test_state_fields_are_references_only` walks `model_fields` and fails on any `str` without a pattern, any
  `float`, `Decimal`, `date`, `datetime`, `dict`, `list` or `Any`; `::test_state_forbids_extra_fields` (`question=`,
  `amount=`, `awardee=` raise).
- **G2 No confidential text is stored.** `app/tests/test_legal_conversation.py::test_stored_state_holds_no_text_or_amount`
  and `app/tests/test_briefing_conversation.py::test_stored_state_holds_no_text`: questions containing an invented
  amount (`300 000 DT`), an invented company name and an estimate are asked; the raw stored string, read from the
  memory store, parses with `ConversationState.model_validate_json`, and contains none of the question fragments,
  no digit run of the amount, and no letter run of the name.
- **G3 Isolation.** `test_store.py::test_owner_and_assistant_are_part_of_the_key` (user B with A's id gets a fresh
  id and an empty state; `briefing` and `legal` with the same owner and id do not share);
  `test_legal_conversation.py::test_other_users_id_starts_empty` (HTTP, two signed-in users: B sends A's id with
  "ce marché" and gets `needs_input` `target_missing` and a different id).
- **G4 Idle expiry.** `test_store.py::test_state_expires_after_ttl_of_inactivity` with an injected clock: alive at
  `ttl - 1` s, gone at `ttl` s; a save at `ttl - 1` s restarts the count. `test_store_redis.py::
  test_save_sets_ttl_and_refreshes_it` (`raw.ttl(key)` within `[ttl - 5, ttl]` after each save).
- **G5 Server-generated ids.** `test_store.py::test_unknown_id_is_never_echoed` (a well-formed unknown id returns a
  new id); `test_contract.py::test_id_pattern_rejects_colon_and_bad_length`; the request models reject an id that
  does not match the pattern (422 in the HTTP tests).
- **G6 A store failure never fails a question.** `test_store.py::test_failing_store_starts_empty_and_swallows_writes`
  (a store whose every method raises: `begin` returns a fresh empty turn, `save`/`forget` return None, one WARNING
  with the exception class name only); `test_store_redis.py::test_unreachable_redis_answers_within_bound` (URL of a
  closed local port: `begin` + `save` return in under 1 s with timeouts of 0.2 s).
- **G7 Facts every turn.** `test_briefing_conversation.py::test_follow_up_calls_the_tool_again` and
  `test_legal_conversation.py::test_follow_up_recomputes_tender_facts`: the tool / port spy is called once per turn;
  changing the invented world between turns changes the answer.
- **G8 Nothing is logged but outcomes.** `test_store.py::test_logs_hold_no_reference` (caplog over a full turn
  holds neither the tender number nor the question).
- **G9 Provable reference only.** `proc_assistant/tests/test_memory.py::test_unprovable_tender_is_cleared`.
- **G10 No model sees the state.** The state never enters an `AgentRequest` except as the digit suffix of the
  question, which is masked by the skeleton like any typed number; `test_briefing_conversation.py::
  test_prompts_carry_no_inherited_digit` asserts the model messages contain no tender digits (reuses
  `agent_messages(rt)` from `app/tests/test_briefing_end_to_end.py`).

### Rejected alternatives

- Passing the stored tender through `AgentRequest.context`: needs `context_params` on every tool and makes `bind`
  fail with `MissingContext` when nothing is stored; the digit suffix uses the existing, tested binding path.
- Echoing a client-supplied unknown id: the ruling says ids are server-generated; a fresh id costs nothing.
- One module-level store per assistant: the ruling asks for one implementation.
- A "requested format" field: neither assistant has a format concept, so the field would have no producer and no
  reader (see open questions).

## Work units

Common to every unit. Commands run from `platform/` with the virtualenv the dispatcher provides:
`VENV=$HOME/.cache/afi-venvs/issue-155-conversation-memory-assistants`; environment
`DATABASE_URL=postgresql://afi:afi@localhost:5471/mvp155 REDIS_URL=redis://localhost:6401/0`. Never use another
port. No unit installs anything or starts a service. User-facing text in French and Arabic; code and identifiers in
English; module READMEs in French; no issue number in code or comments.

### U1: `proc_conversation` contract and skeleton

- **Module:** `platform/modules/proc_conversation` (new)
- **Depends on:** none
- **Files:** `platform/modules/proc_conversation/__init__.py`, `.../contract.py`, `.../service.py`,
  `.../migrations/proc_conversation_0001_schema.py`, `.../tests/__init__.py`, `.../tests/test_contract.py`,
  `platform/pyproject.toml`.
- **Change:**
  - `contract.py`: `SCHEMA = "proc_conversation"` (reserved, no table); Literals `Assistant`, `BriefingTopicRef`,
    `LegalSectionRef`, `NatureRef`, `CategoryRef` (the four values of `proc_legal_assistant.models.Category`),
    `LanguageRef`; `CONVERSATION_ID_PATTERN`, `OWNER_ID_PATTERN`; models `ConversationState` (table in Approach,
    frozen, `extra="forbid"`, `strict=True`, model validator enforcing R8 pairs), `Cues`, `Resolution`, `Turn(
    conversation_id: str, state: ConversationState, continued: bool)`, `ResetRequest`; functions `read_cues(question:
    str) -> Cues`, `resolve(state, cues, named) -> Resolution`, `begin(assistant, owner_id, conversation_id: str |
    None) -> Turn`, `save(assistant, owner_id, conversation_id, state) -> None`, `forget(assistant, owner_id,
    conversation_id) -> None`, `health() -> ModuleHealth`. Each function imports its implementation lazily
    (`from modules.proc_conversation import cues` / `resolution` / `service`), like the other contracts.
    `article` uses `ARTICLE_KEY_PATTERN` imported from `modules.proc_legal.contract`.
  - `service.py`: `health()` only (`ModuleHealth(module="proc_conversation", status="ok", db_schema=None)`); U2 adds
    the rest.
  - Root migration that only creates the schema, same shape as `modules/language/migrations/language_0001_schema.py`.
  - `pyproject.toml`: add `"modules.proc_conversation",` to the import-linter independence list on the line after
    `"modules.proc_assistant"`'s line (not at the end of the list, where #147 also appends).
- **Tests:** `tests/test_contract.py::test_state_fields_are_references_only`, `::test_state_forbids_extra_fields`,
  `::test_lot_requires_tender_and_category_requires_nature`, `::test_bounds` (tender 0 and 10000 rejected, 1 and 9999
  accepted; days -1 and 3651 rejected, 0 and 3650 accepted; article `50` and `50 bis` accepted, `50:x` rejected),
  `::test_id_pattern_rejects_colon_and_bad_length`, `::test_state_round_trips_as_json`.
- **Done when:** `$VENV/bin/pytest modules/proc_conversation app/tests/test_architecture.py
  app/tests/test_schema_isolation.py -rs` and `$VENV/bin/lint-imports` are green.

### U7: legal screen: conversation id and « Nouvelle conversation »

- **Module:** `web/`
- **Depends on:** none (codes against the API shape fixed in this plan: `AskRequest.conversation_id`,
  `AssistantAnswer.conversation_id`, `POST /assistant/conversations/reset`)
- **Files:** `web/lib/assistant.ts`, `web/app/[locale]/(rassed)/rassed/legal/actions.ts`,
  `web/app/[locale]/(rassed)/rassed/legal/ask-form.tsx`, `web/messages/fr.json`, `web/messages/ar.json`,
  `web/tests/assistant-conversation.test.ts`.
- **Change:**
  - `lib/assistant.ts`: `conversation_id?: string | null` on `AssistantAnswer`; `CONVERSATION_ID_PATTERN =
    /^[A-Za-z0-9_-]{22}$/`; `conversationIdOf(raw: unknown): string | null` (valid id or null); `nextConversationId(
    previous: string | null, answer: AssistantAnswer | null): string | null` (the answer's id when present, else
    previous).
  - `actions.ts`: `AskState` gains `conversationId: string | null`. When `form.get("intent") === "new"`, call
    `apiPost("/assistant/conversations/reset", {assistant: "legal", conversation_id})` when an id is held, ignore
    its result, and return the initial state. Otherwise send `conversation_id: conversationIdOf(form.get(
    "conversation_id"))` with the question (omit it when null) and keep the id with `nextConversationId`. An API
    error keeps the previous id.
  - `ask-form.tsx`: `INITIAL` gains `conversationId: null`; hidden input `conversation_id`; when an id is held, a
    second submit button `name="intent" value="new"` labelled `t("conversation.new")` and a short line
    `t("conversation.active")`. The textarea starts empty after a reset.
  - Messages, **additive only**, a new sub-object `assistant.conversation` in both files: `new` = « Nouvelle
    conversation » / « محادثة جديدة »; `active` = « Conversation en cours : vous pouvez dire « ce marché » ou « cet
    article ». » / « محادثة جارية: يمكنك أن تقول « هذه الصفقة » أو « هذا الفصل ». ». Touch no other key.
- **Tests:** `web/tests/assistant-conversation.test.ts`: `conversationIdOf` accepts a 22-character id and rejects
  21, 23, a colon, a number, null; `nextConversationId` keeps the previous id on null answer and takes the new one
  otherwise; both message files hold `assistant.conversation.new` and `.active` (parity is also enforced by
  `web/tests/i18n.test.ts`).
- **Done when:** from `web/`: `npm test` and `npm run build` are green.

### U2: the store

- **Module:** `platform/modules/proc_conversation`
- **Depends on:** U1
- **Files:** `platform/modules/proc_conversation/settings.py`, `.../store.py`, `.../service.py`,
  `.../tests/test_store.py`, `.../tests/test_store_redis.py`, `platform/conftest.py`, `.env.example`.
- **Change:**
  - `settings.py`: `ConversationSettings(BaseSettings)`, `env_prefix="CONVERSATION_"`, `env_file=REPO_ROOT /
    ".env"`, `extra="ignore"`: `store: Literal["redis","memory"] = "redis"`, `ttl_minutes: int = Field(30, ge=1,
    le=1440)`, `timeout_s: float = Field(0.2, gt=0, le=2)`; `get_conversation_settings()` with `lru_cache`.
  - `store.py`: `ConversationStore` Protocol (`get(key) -> str | None`, `put(key, value, ttl_s: int)`,
    `delete(key)`); `MemoryConversationStore(clock=time.monotonic)` holding `(value, expires_at)` strings, an
    entry is gone when `clock() >= expires_at`; `RedisConversationStore(url, *, prefix="afi:conversation:v1:",
    timeout_s)` with `redis.Redis.from_url(url, decode_responses=True, socket_timeout=timeout_s,
    socket_connect_timeout=timeout_s)`, `set(prefix + key, value, ex=ttl_s)`, `delete`.
  - `service.py`: `store()` (memory singleton when `store == "memory"`, else a lazily built Redis store),
    `_reset_memory_store()`, `key(assistant, owner_id, conversation_id)` (validates both patterns, raises
    `ValueError` otherwise), `begin`, `save`, `forget` as in Approach; every store call is wrapped: an exception
    logs one WARNING with the exception class name and the operation, never a key or value, and `begin` falls back
    to a fresh empty turn, `save`/`forget` to no-ops. An invalid `owner_id` gives a fresh turn that is never saved.
  - `conftest.py`: `os.environ["CONVERSATION_STORE"] = "memory"` next to the other stores, and an autouse fixture
    `_fresh_conversation_store` calling `service._reset_memory_store()`.
  - `.env.example`: `CONVERSATION_STORE=redis`, `CONVERSATION_TTL_MINUTES=30`, `CONVERSATION_TIMEOUT_S=0.2` with a
    one-line French comment.
- **Tests:** `tests/test_store.py` (memory, injected clock): `test_new_conversation_gets_a_fresh_id_and_empty_state`,
  `test_saved_state_is_found_again`, `test_unknown_id_is_never_echoed`, `test_owner_and_assistant_are_part_of_the_key`,
  `test_state_expires_after_ttl_of_inactivity` (boundary `ttl-1` alive, `ttl` gone, save restarts),
  `test_forget_empties_the_conversation`, `test_unparseable_stored_value_starts_empty`,
  `test_failing_store_starts_empty_and_swallows_writes`, `test_logs_hold_no_reference`,
  `test_ttl_setting_bounds` (0 and 1441 rejected, 1 and 1440 accepted). `tests/test_store_redis.py`
  (`pytest.mark.redis`, `skipif(not redis_available())`, prefix `afi_test:conversation:<uuid>:`, keys deleted in a
  `finally`): `test_round_trip_through_redis`, `test_save_sets_ttl_and_refreshes_it`, `test_forget_deletes_the_key`,
  `test_unreachable_redis_answers_within_bound`.
- **Done when:** `$VENV/bin/pytest modules/proc_conversation app/tests/test_env_template.py -rs` green, with the
  Redis tests **run, not skipped** (`REDIS_URL` above).

### U3: cues and merge rules

- **Module:** `platform/modules/proc_conversation`
- **Depends on:** U1
- **Files:** `platform/modules/proc_conversation/cues.py`, `.../resolution.py`, `.../tests/test_cues.py`,
  `.../tests/test_resolution.py`.
- **Change:** `cues.py`: folding and the lexicon of the Approach, `read_cues(question) -> Cues`, pure, no I/O, no
  model. `resolution.py`: `resolve(state, cues, named) -> Resolution` implementing R1 to R8 exactly as written.
- **Tests:** `test_cues.py`, parametrised, one case per lexicon entry at least, in French, Arabic, Tunisian Arabic
  script and arabizi: anaphora detected (including with proclitics: `لنفس الصفقة`, `وهذه الصفقة`), not detected in
  look-alikes (`marché public` without demonstrative, `le mémoire`, `laboratoire` must not trigger `la`); correction
  at the start only for `non`/`la`/`لا` (`la procédure` is not a correction, `لا يوجد` at the start is a known
  false positive: assert the documented behaviour); tender reference with and without `n°`, with a lot (`12.2`,
  `12/2`, `lot 2`), Eastern Arabic digits (`١٥`); duration with each unit; language cues; the three issue turns in
  French and Arabic give the expected cues. `test_resolution.py`: one test per rule, named `test_r1_...` to
  `test_r8_...`, plus `test_issue_dialogue_fr` and `test_issue_dialogue_ar` (three turns: tender 12, inherited 12,
  corrected 15 with `reuse_route`), `test_fresh_question_inherits_nothing_but_language`,
  `test_correction_of_duration` (`plutôt 20 jours` replaces 30, keeps the tender).
- **Done when:** `$VENV/bin/pytest modules/proc_conversation -rs` green.

### U4: reset route and access

- **Module:** `platform/modules/proc_conversation`, `platform/app`
- **Depends on:** U2
- **Files:** `platform/modules/proc_conversation/adapters/__init__.py`, `.../adapters/http.py`,
  `platform/modules/proc_conversation/README.md`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_conversation.py`.
- **Change:** `adapters/http.py`: `router = APIRouter(prefix="/assistant", tags=["assistant"])`,
  `@router.post("/conversations/reset", status_code=204)` taking `ResetRequest` and `user: User =
  Depends(identity.current_user)`, calling `contract.forget(...)`, returning `Response(status_code=204)`. `api.py`:
  import the router and add it to the include loop (append to the tuple at lines 59-61). `access.py`: `("POST",
  "/assistant/conversations/reset"): READ_TENDERS`. `test_access.py`: the matching `LITERAL_MATRIX` entry.
  `README.md` (French): purpose, the state table, the rules R1-R8, the settings, the guarantees G1-G8, that the
  module never calls a model and never stores text.
- **Tests:** `app/tests/test_api_conversation.py`: `test_reset_answers_204_and_forgets` (a saved state is gone),
  `test_reset_of_unknown_or_foreign_id_is_204_and_harmless` (user B resetting A's id leaves A's state),
  `test_reset_rejects_bad_id_with_422`, `test_reset_needs_a_session` (401), `test_reset_forbidden_without_read_role`
  (403 for a role outside `READ_TENDERS`, e.g. `legal_admin`).
- **Done when:** `$VENV/bin/pytest app/tests/test_access.py app/tests/test_api_conversation.py
  modules/proc_conversation -rs` and `$VENV/bin/lint-imports` green.

### U5: briefing remembers

- **Module:** `platform/modules/proc_assistant`
- **Depends on:** U2, U3
- **Files:** `platform/modules/proc_assistant/contract.py`, `.../memory.py` (new), `.../service.py`,
  `.../README.md`, `.../tests/test_memory.py`, `platform/app/tests/test_briefing_conversation.py`.
- **Change:**
  - `contract.py`: `BriefingRequest.conversation_id: str | None = Field(None, pattern=CONVERSATION_ID_PATTERN)`;
    `BriefingReply.conversation_id: str | None = None`. Import the pattern from `modules.proc_conversation.contract`.
  - `memory.py`: `converse(request, actor_id, ask) -> BriefingReply` exactly as in "Briefing turn", with the
    provable-reference rule. It builds suffixes and the topic-only question itself; it never calls a model.
  - `service.py`: **only two edits.** Add `from modules.proc_assistant import memory` as a new line directly after
    `from modules.proc_drafts import contract as drafts` (line 16); replace `return _ask(request)` (line 111) with
    `return memory.converse(request, actor_id, _ask)`. Do not touch line 11 or any other line (#147 edits line 11).
  - `README.md` (French): a "Mémoire de conversation" section: what is kept, the rules, that facts are recomputed.
- **Tests:**
  - `tests/test_memory.py` (with a stub `ask` recording the effective request): `test_inherited_tender_is_appended_as_digits`,
    `test_correction_reuses_topic`, `test_explicit_topic_beats_stored_topic`, `test_missing_tender_asks_without_agent`
    (the stub is not called), `test_unprovable_tender_is_cleared` (two bare integers, no keyword: tender cleared),
    `test_single_bare_integer_is_stored_on_tender_route`, `test_failed_outcome_keeps_previous_state`,
    `test_language_request_is_sticky` (`réponds en arabe` then a French question: reply language `ar`),
    `test_reminder_path_has_no_conversation`, `test_topic_literals_match_conversation_refs`
    (`get_args(BriefingTopic) == get_args(BriefingTopicRef)`).
  - `app/tests/test_briefing_conversation.py`, reusing `harness`, `world`, `scripted`, `ask`, `clean_tracing`,
    `agent_messages` from `app.tests.test_briefing_end_to_end` (import them; extend the invented world with tenders
    12 and 15): `test_three_turn_dialogue_fr` ("Quel est l'état du marché 12 ?" → tool called with 12; "Et
    concernant ce même marché, quelles sont les prochaines étapes ?" → tool called with 12, no `needs_input`; "Non,
    je voulais dire le marché 15." → same route, tool called with 15), `test_three_turn_dialogue_ar` (« ما هي وضعية
    الصفقة 12 ؟ », « وبالنسبة لنفس الصفقة، ما هي الخطوات القادمة ؟ », « لا، قصدي الصفقة 15. »),
    `test_follow_up_without_stored_tender_asks` (first turn "Et concernant ce même marché…" → `needs_input`),
    `test_new_conversation_starts_empty` (no id → "ce marché" asks), `test_expired_conversation_behaves_like_new`
    (memory clock advanced by the TTL), `test_follow_up_calls_the_tool_again`, `test_stored_state_holds_no_text`,
    `test_prompts_carry_no_inherited_digit`, and an HTTP round trip `test_route_returns_and_accepts_conversation_id`
    with `signed_in_client` (the second call with the returned id continues; a malformed id is 422).
- **Done when:** `$VENV/bin/pytest modules/proc_assistant app/tests/test_briefing_end_to_end.py
  app/tests/test_api_briefing.py app/tests/test_briefing_conversation.py -rs` and `$VENV/bin/lint-imports` green.

### U6: legal assistant remembers (core)

- **Module:** `platform/modules/proc_legal_assistant`
- **Depends on:** U2, U3
- **Files:** `platform/modules/proc_legal_assistant/models.py`, `.../contract.py`, `.../service.py`, `.../memory.py`
  (new), `.../nature.py`, `.../texts.py`, `.../tests/test_memory.py`.
- **Change:**
  - `models.py`: `AskRequest.conversation_id: str | None = Field(None, pattern=CONVERSATION_ID_PATTERN)`;
    `AssistantAnswer.conversation_id: str | None = None`.
  - `nature.py`: `NatureResult.source` gains `"conversation"`.
  - `texts.py`: fr/ar texts `needs_target_missing`, `needs_amount_missing`, `remark_nature_from_conversation`, and
    their entries in the required-field table if one applies.
  - `memory.py`: `open_turn(request, parsed, owner_id) -> LegalTurn` and `LegalTurn.close(answer) -> AssistantAnswer`
    as in "Legal turn". `owner_id=None` gives a turn that changes nothing and saves nothing.
  - `service.py`: the new `ask(..., owner_id: str | None = None, ...)` and `_answer(...)` as in "Legal turn"; the
    body of `_answer` is today's lines 41-97 with the `remembered_nature` fallback added after the nature step.
  - `contract.py`: `ask` gains and forwards `owner_id`.
- **Tests:** `tests/test_memory.py` (calls `service.ask` with `make_ports`-style ports and a stub runner, as
  `tests/test_service.py` does): `test_no_owner_means_no_memory` (`conversation_id is None`, nothing stored),
  `test_tender_anaphora_binds_stored_tender`, `test_tender_anaphora_without_state_asks_target_missing`,
  `test_correction_replaces_tender_and_keeps_article`, `test_article_anaphora_binds_stored_article`,
  `test_inherited_tender_that_no_longer_exists_is_target_unknown`, `test_screen_fields_beat_stored_tender`,
  `test_nature_is_inherited_for_a_new_amount` (remark present, `source="conversation"`),
  `test_follow_up_without_amount_asks_amount_missing`, `test_amount_is_never_stored`,
  `test_needs_input_keeps_previous_state`, `test_section_literals_match_conversation_refs`.
- **Done when:** `$VENV/bin/pytest modules/proc_legal_assistant -rs` green (all existing tests unchanged and green).

### U8: legal route and end-to-end dialogue

- **Module:** `platform/modules/proc_legal_assistant`, `platform/app/tests`
- **Depends on:** U4 (reset route used in a test), U6
- **Files:** `platform/modules/proc_legal_assistant/adapters/http.py`, `platform/modules/proc_legal_assistant/README.md`,
  `platform/app/tests/test_legal_conversation.py`.
- **Change:** the route passes `owner_id=user.id`. README (French): replace "stores nothing" by "the assistant
  writes nothing; the conversation module keeps references only", and a "Mémoire de conversation" section.
- **Tests:** `app/tests/test_legal_conversation.py`, HTTP through `signed_in_client` with ports patched as in
  `app/tests/test_api_assistant.py` (invented tenders 12 and 15, `get_article` returning an invented article 50):
  `test_three_turn_dialogue_fr` ("Où en est le marché 12 ?" → sections `[tender]`, tender 12; "Et pour ce même
  marché, que dit l'article 50 ?" → `[tender, article]`, tender 12; "Non, je voulais dire le marché 15." →
  `[tender, article]`, tender 15, article 50 kept), `test_three_turn_dialogue_ar` (« أين وصلت الصفقة 12 ؟ »,
  « وبالنسبة لنفس الصفقة، ماذا يقول الفصل 50 ؟ », « لا، قصدي الصفقة 15. »), `test_nature_dialogue_fr` (works and
  an invented amount → procedure; "Et pour 90 000 DT ?" → procedure with works inherited; "Et pour des fournitures
  ?" → `needs_input` `amount_missing`), `test_follow_up_without_stored_tender_asks`, `test_other_users_id_starts_empty`,
  `test_reset_then_follow_up_asks` (reset route, then "ce marché" → `target_missing`, new id),
  `test_expired_conversation_behaves_like_new`, `test_follow_up_recomputes_tender_facts`,
  `test_stored_state_holds_no_text_or_amount`.
- **Done when:** `$VENV/bin/pytest app/tests/test_api_assistant.py app/tests/test_assistant_end_to_end.py
  app/tests/test_legal_conversation.py modules/proc_legal_assistant -rs` and `$VENV/bin/lint-imports` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U7 | No dependency. U1 is in `platform/modules/proc_conversation` and `pyproject.toml`; U7 only in `web/`. |
| 2 | U2, U3 | Both need U1's contract. U2: `settings.py`, `store.py`, `service.py`, store tests, `conftest.py`, `.env.example`; U3: `cues.py`, `resolution.py`, their tests. No shared file. |
| 3 | U4, U5, U6 | U4 needs U2; U5 and U6 need U2 and U3. U4: `proc_conversation/adapters`, its README, `app/api.py`, `app/access.py`, `test_access.py`, `test_api_conversation.py`; U5: `proc_assistant/*` files listed and `test_briefing_conversation.py`; U6: `proc_legal_assistant` core files. No shared file. |
| 4 | U8 | Needs U4 and U6. |

## Test strategy

The plan states the behaviour (rules R1-R8, guarantees G1-G10, the issue's dialogue); the tests are named after the
rules and the dialogue, not after functions; the code implements them. The three points of truth stay separate
because the cue and rule tests are written from the lexicon and rule tables above, and the end-to-end tests assert
which tender the **tool** was called with, not what the memory module returned.

Commands, from `platform/` with the environment of the Work units section:

1. `$VENV/bin/lint-imports`
2. `$VENV/bin/pytest modules/proc_conversation modules/proc_assistant modules/proc_legal_assistant app/tests -rs`
3. `REDIS_URL=redis://localhost:6401/0 $VENV/bin/pytest -m redis modules/proc_conversation -rs`: the Redis tests
   must run (CI sets `AFI_TESTS_FORBID_SKIPS=1`, so a skip there fails).
4. `AFI_TESTS_FORBID_SKIPS=1 $VENV/bin/pytest -rs` (full suite).
5. From `web/`: `npm test`, `npm run build`.

No test needs AFI's data: every tender, amount and name is invented. The Arabic and Tunisian lexicon is checked by
the cue tests; how natural a real local model's Arabic follow-up answers sound is not testable here and is left to
manual QA. The legal screen is covered by helper tests only (no component test of the form submission); the click
path goes to browser QA.

## Edge cases

- First turn, no id: fresh conversation; a follow-up cue with nothing stored asks (`needs_input`).
- An id of another user, another assistant, an expired id, a well-formed unknown id: fresh id, empty state.
- A malformed id (`:` inside, wrong length): 422 at the API.
- Exactly at the TTL: expired (`clock() >= expires_at`); one second before: alive.
- A correction that names nothing new ("non") with a stored route: the same route with the stored references.
- "Non, le 15" with no stored tender: the bare integer is not a reference (R7), the question goes on as written.
- Two tenders in one question ("marché 12 et marché 15"): the legal assistant answers `target_ambiguous` as today,
  and the state keeps the previous references (needs_input rule); the briefing stores the tender only if provable.
- A stored tender that has been deleted since: the legal assistant answers `target_unknown`; the briefing tool
  answers as it does for an unknown tender.
- The screen's tender field and a stored tender differ: the screen wins (R1).
- Redis down: the question is answered as a first turn, a fresh id is returned, nothing is remembered; at most two
  timeouts of `CONVERSATION_TIMEOUT_S` per store call.
- Two concurrent turns on one conversation: the last save wins (accepted; the state is a few references).
- `la procédure` / `le délai` at the start of a French question are not corrections; `لا` at the start of an Arabic
  question is always a correction (documented, tested).

## Project rules

- **Numbers from code.** Unchanged: tender facts, deadlines, thresholds and risks still come from the tools and
  ports on every turn (G7). The state holds references, never a figure the assistant computed.
- **Humans decide.** No new write besides the reference state; nothing is awarded, approved, signed, notified or
  paid. The reminder path is untouched and carries no conversation.
- **Data protection.** The state cannot hold text, amounts, estimates or names (G1, G2); it lives in the platform's
  own Redis, never reaches a model (G10), and logs carry outcomes only (G8). Every model call still goes through
  `inference` by task name through the agent skeleton; no new task name.
- **Citations.** Unchanged: an inherited article is looked up again with its version by the existing facts code.
- **Languages.** New user-facing texts (two `needs_*`, one remark, two screen keys) in French and Arabic; the
  Arabic screen text renders right to left like the rest of the screen.
- **Module boundaries.** `proc_assistant` and `proc_legal_assistant` import only `modules.proc_conversation.contract`;
  `proc_conversation` imports only `modules.proc_legal.contract` (`ARTICLE_KEY_PATTERN`) and `kernel`.
  `lint-imports` is a gate of U1, U4, U5, U8.

## Interaction surface

- **`BriefingRequest` / `BriefingReply`** gain an optional field each. Consumers: `proc_assistant/adapters/http.py:20`,
  `app/tests/test_api_briefing.py`, `app/tests/test_briefing_end_to_end.py`; #160's screen will send and read
  `conversation_id` and call the reset route with `assistant="briefing"`. No other module imports `proc_assistant`.
- **`AskRequest` / `AssistantAnswer` / `ask`** gain an optional field or keyword. Consumers:
  `proc_legal_assistant/adapters/http.py:13`, `app/tests/test_api_assistant.py`,
  `app/tests/test_assistant_end_to_end.py`, `web/lib/assistant.ts`, the legal `actions.ts`. `web/tests/assistant.test.ts`
  greps `access.py` for the `/assistant/ask` line, which this plan does not change.
- **Routes:** one new route `POST /assistant/conversations/reset`; `access.py` and `test_access.py` updated (U4);
  `app/api.py` include loop extended. The new module is not added to `MODULES` (it has no health endpoint, like
  `proc_legal_assistant`).
- **Schema:** no table. A root migration creates an empty `proc_conversation` schema, as every module must.
- **Settings:** `CONVERSATION_STORE`, `CONVERSATION_TTL_MINUTES`, `CONVERSATION_TIMEOUT_S` in `.env.example`;
  `platform/conftest.py` forces `memory` in tests. Railway needs no new variable (defaults; `REDIS_URL` exists).
- **Roles:** the reset route and both assistant routes use `READ_TENDERS`; a role outside it gets 403 as today.
- **Events and jobs:** none. No worker or voice entry point uses the assistants' contracts (checked by the
  explorers' greps of `platform/`, `widget/`, `mobile/`, `eval/`).
- **Screens:** the legal screen only (fr and ar), one extra button and line. The briefing screen is #160's.
- **Parallel branches:** `proc_assistant/service.py` (#147 edits line 11; this plan edits after line 16 and line
  111), `platform/pyproject.toml` (#147 likely appends a module at the end of the import-linter list; this plan
  inserts after `proc_assistant`), `web/messages/*.json` (#160 adds keys elsewhere; this plan adds
  `assistant.conversation` only). `proc_assistant/tools.py`, `grounding.py`, `numerals.py`, `lexicon.py`, `proc_or/*`
  and `proc_drafts/*` are not touched.

## Risks and open questions

- Non-blocking: **"requested format"** appears in the issue and the rulings, but neither assistant has a format
  concept, so the field would have no producer and no reader. Assumption: left out of the schema; adding it later is
  one Literal field. The decision-maker may rule otherwise, in which case U1 adds `format: Literal[...] | None` and
  nothing reads it.
- Non-blocking: "prochaines étapes" has no route of its own; the briefing model routes it (to `tender` or
  `save_tender`). The end-to-end test scripts the route; the Done-when asks that the answer be about tender 12, which
  the test proves by the tool argument.
- Non-blocking: the legal assistant takes its reply language from the screen locale; language cues in the text are
  not applied there (the briefing applies them). Assumption kept from today's behaviour.
- Non-blocking: lexicon recall. A follow-up phrased outside the lexicon is treated as a fresh question: the
  briefing then binds no tender and answers `needs_input`; the legal assistant answers by search. Over-asking is
  preferred to binding a wrong tender.
- Open blocker issues: none. #12, #49, #87 are closed; #30 (Dalila conversation) is open and is only "reuse the
  design if it fits": it has no conversation store to reuse.

## Verification

1. Quality gates (Test strategy commands 1 to 5).
2. Real path: `docker compose up`, sign in with a `procurement_officer` account, open the legal screen, ask "Où en
   est le marché N ?" for a tender of the loaded data, then "Et pour ce même marché, que dit l'article 50 ?", then
   "Non, je voulais dire le marché M." The second answer shows tender N with the article, the third tender M with the
   article; « Nouvelle conversation » empties the form, and "ce marché" then asks for the number. The same in Arabic.
   For the briefing: `curl` `POST /assistant/briefing` with the session cookie, three turns passing back
   `conversation_id`. `redis-cli --scan --pattern 'afi:conversation:*'` shows keys whose value is a small JSON of
   references, and `TTL` near 1800.
3. Regression signs after merge: a single-question briefing or legal answer that changes; `needs_input` on a
   question that names its tender; keys without TTL in Redis; a stored value with text.

## Out of scope

- The briefing screen and its id handling (#160).
- A chat history on the legal screen (the screen keeps one answer; the server keeps references).
- Conversation memory for Dalila (#30) or the voice entry point.
- Model-based resolution of references; any storage of message text.
- A "requested format" (see open questions).

## Design review

To be filled in after the Codex audit and red team.
