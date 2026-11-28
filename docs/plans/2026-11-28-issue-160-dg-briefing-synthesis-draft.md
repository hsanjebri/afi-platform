# Rassed: Director General briefing screen and synthesis draft

- **Issue:** #160 (kata `5yer`)
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_drafts` (new kind, new route), `platform/app/access.py` and app
  tests (one POLICY line), `web/` (new page, new download proxy, one tab entry, message keys), `README.md` (one line)
- **Plan item:** none in `docs/PLAN.md`; evaluation grid « Assistant Direction Générale » and « Ergonomie »
- **Base:** `origin/main` at `c8499ac`; branch `issue-160-dg-briefing-synthesis-draft`
- **Date:** 2026-11-28

## Context

The DG briefing agent answers « which tenders are at risk? » through `POST /assistant/briefing`, but nothing on
screen calls it, so the jury cannot use it, and there is no one-page synthesis the Director General can take
away. This issue adds a screen `/rassed/briefing` in the Rassed console over the existing route, and a
« Préparer la synthèse DG » button that creates a new draft kind in the trust gate: a one-page Word synthesis
(critical lots ranked by risk, J120, blocking step, active alerts, recommended actions labelled
« recommandation »), filled by code, stamped « projet à valider », never sent.

The scope rulings on the issue (comment of the decision-maker, 2026-11-28) are binding: the agent is not
changed; the screen renders what the API returns; no link to the tender file screen (#53 not built); the
synthesis is created **only by the button**, never from free text (ruling 87-2); it is filled by code from the
same contract functions the dashboard uses, so the figures match; risk and blocking step come from the
`proc_or` contract on `main` (not stacked on #146); no conversation id (#155 is not on `main`). Parallel work
forbids touching `platform/modules/proc_assistant/*`, `platform/modules/proc_legal_assistant/*`,
`platform/modules/proc_or/*`, the legal screen folder and any conversation-state module; shared web files
(tabs, message files) get small additive edits only.

The repository is public: every test invents its tenders; this plan names data by shape only.

## Current state

Briefing API (`platform/modules/proc_assistant`, read-only for this issue):

- `adapters/http.py:15-32` `POST /assistant/briefing` → `contract.brief(body, actor_id, actor_roles)`; 401
  without session; 403/404/409 only on the reminder path; 422 on a bad body. It **never** returns 503: a failure
  is an HTTP 200 body with `outcome` `unavailable` or `tool_failed`.
- `contract.py:28-52` `BriefingRequest` (`extra="forbid"`): `question` (1..4000, a visible character),
  `topic: Literal["at_risk","tender","save_tender","save_all","schedule","what_if","alerts","portfolio"]`,
  `reminder_alert_id`, `language: Literal["fr","ar","aeb"]`; reminder XOR (question or topic). `{"topic":
  "at_risk"}` runs the at-risk route with no model routing.
- `contract.py:55-72` `BriefingReply`: `text`, `outcome` in `answered | code_answer | needs_input |
  out_of_scope | refused | unavailable | tool_failed | draft_prepared`, `language`, `route`, `model_written`,
  `grounding_problems`, `draft`, `trace`. **No structured lot list**: the lots are lines inside `text`; a code
  answer is `[header]\nsummary\n• line\n• line…` (`code_answer.py:29-37`).
- `service.py:53-61,99-101`: without a local model the reply is a code answer built by `tools.lots_at_risk`
  (`outcome="code_answer"`, `route="at_risk"`); if that raises, `outcome="tool_failed"`; any other exception in
  `_ask` gives `outcome="unavailable"`, `route=None`.
- `tools.py:24` `MAX_LINES = 10`, `:26` `AT_RISK_THRESHOLD = 0.5`, `:28` `OR_SETTINGS = None` (tests lower
  `n_runs`); `:213` `lots_at_risk(language)`: `open_lot_risks(OR_SETTINGS)` filtered on `OPEN_STATUSES`
  (per-tender fallback when it raises); `:178` `_is_at_risk`: `risk is not None and (risk >= 0.5 or "expired"
  in flags)`; order `(-risk, days_left or 10**9, _lot_sort_key(lot_id))` (`:74-76`); « non calculable » lots
  listed first, never cut. `:124-130` blocking step = `tender_risk(n).critical_paths[lot]
  .remaining_bottleneck_step`, else `LotRisk.current_step`. `:89` `_risk_line`: « {AO n, lot k} : risque
  {risk_display}…, étape bloquante : {step label}, J120 le YYYY-MM-DD ». `:433` `current_alerts` over
  `list_alerts()`.
- `labels.py:36-45` French/Arabic step labels `STEP`, `:46` `STEP_UNDETERMINED`, `:48` `MILESTONE`, `:142`
  `lot_label`.

Dashboard (`platform/modules/insights`):

- `adapters/http.py:17-35` `GET /dashboard/rassed` → `contract.rassed_dashboard(filters, include_risk=
  has_any_role(user, RISK_READERS))`; `contract.py:36` `RISK_READERS = {procurement_officer,
  committee_secretariat, director_general}`.
- `dashboard_context.py:141-156`: `as_of = get_settings().today()`; alerts `contracts.list_alerts(as_of=as_of)`
  filtered on the selected lots (with no filter every lot is selected, `select_lots` `:94-106`); risk `proc_or.lot_risks_for(ids, ORSettings(), lots=all_lots, as_of=as_of)`
  over dated, non-expired open lots. `dashboard_timeline.py:92-93` `Summary.alerts = len(alerts)`, `urgent`.
  `contract.py:204-224` `WatchRow` carries `lot_id`, `j120`, `risk`, `risk_display`, `risk_status`; **no blocking
  step**; watchlist capped at `WATCHLIST_SHOWN = 12` (`dashboard_timeline.py:13`), ordered by J120, no threshold.

`proc_or` (read-only): `contract.py:393` `tender_risk(n, settings)`, `:398` `open_lot_risks(settings)`, `:408`
`lot_risks_for(lot_ids, settings, lots, as_of) -> LotRiskBatch` (never raises per lot; `failed` list). Both
`open_lot_risks` and `lot_risks_for` call the same `lot_risk` with per-lot random draws
`lot_uniforms(lot, seed, n_runs)` (`risk.py:93`) over a context built from the whole portfolio
(`service.py:140-163`), so a lot's risk is the same through either call for the same settings and date.
`contract.py:378` `save_all(threshold=0.5, settings)` → `SaveResult` (`:343-351`: `options[].actions[]
.description` French, `alternatives` French). `LotRisk.risk_display` (`display.py:9`): « 37 % (simulé) »,
« 100 % (constaté) », « — ».

Trust gate (`platform/modules/proc_drafts`):

- `contract.py:28,32` `DraftKind` / `DRAFT_KINDS` (four kinds); `:37-42` `EDITABLE_FIELDS`; `:46-53`
  `REQUIRED_FIELDS`; `:33-34` `EDITOR_ROLES`, `VALIDATOR_ROLES`; `:72-86` `Draft` (`target` 1..200 chars, `label =
  "projet à valider"`).
- `service.py:108` `create_draft`: `_check_fields` (`:98`), one pending draft per (kind, target) (an existing
  one is returned unchanged, no new audit), a `draft_events` row and `_audit` (`:78-92`, `audit.record` with
  `action="proc_drafts.draft_created"`, `target="draft:<id>"`, source `record:<draft target>`, no field copied).
  `:329` `_opening_draft`: the pattern for a `DraftCalculation` plus `create_draft`. Cross-module calls are lazy
  imports of `modules.proc_contracts.contract` / `modules.proc_rules.contract` inside functions (`:216,305,317`).
- `documents.py:209-223` `build_docx` dispatches per kind through a dict (`:219`); `:20` `BANNER_PENDING`
  printed twice; `:27` `RULE_KIND_LABEL` holds « recommandation »; French only.
- `adapters/sql.py:37-38` `ck_drafts_kind` lists the four kinds; `:41` partial unique index
  `uq_drafts_one_pending`. `migrations/proc_drafts_0003_opening_kinds.py`: the pattern for replacing the check.
  `tests/test_store_sql.py` compares the database check and `sql.drafts` with `DRAFT_KINDS` (PostgreSQL).
- `adapters/http.py:21` `_Body` (`extra="forbid"`), `:42` `_actor`, `:49` `_errors` (404 not found, 409
  otherwise), `:100` `POST /drafts/opening-minutes` (201, `Draft`); static paths precede `{draft_id}` paths.
- `tests/test_opening_drafts.py:430` `test_no_model_call_in_proc_drafts` fails if any non-test source of the
  module contains « inference », « openai », « anthropic », « ollama » or « langchain ».

App: `app/access.py:22` `DRAFT_EDITORS` (= `EDITOR_ROLES`, pinned by `app/tests/test_api_drafts.py:105-108`),
`:72-80` draft routes, `:91` `("POST", "/assistant/briefing"): READ_TENDERS`. `app/tests/test_access.py:221`
`LITERAL_MATRIX` draft lines with `_PLAN`; `:253` pinned count, whose draft group is the term `9`.

Web (`web/`):

- `app/[locale]/(rassed)/layout.tsx:5-12` `ConsoleShell area="rassed"` + `RassedTabs`; `components/console-shell
  .tsx` refuses a role outside `AREA_ROLES.rassed` (`lib/access.ts:13`) with `shell.refusedTitle/Body`.
- `components/rassed-tabs.tsx:6-11` `TABS` (dashboard, alerts, sessions, legal); not role-filtered.
- `lib/api.ts` (`server-only`): `:9` private `target()` (base URL, session cookie forwarding), `:17` `apiGet`
  (throws `ApiUnavailable`), `:29,35` `apiPost` → `{ok:true,data}|{ok:false,status}` (0 = unreachable). JSON
  only; no binary helper.
- The legal screen (`rassed/legal/page.tsx`, `ask-form.tsx`, `actions.ts`, `lib/assistant.ts`) is the
  analogue: server page with a role gate `canAsk(user.roles)` and `notAllowed` text; client form with
  `useActionState`; `"use server"` action calling `apiPost`; `askError(status)` maps 400/422 → invalid, 401/403 →
  forbidden, else unavailable. **Not edited** (parallel #155).
- Tests: `vitest run`, `environment: "node"`, `tests/**/*.test.{ts,tsx}`; components rendered with
  `renderToStaticMarkup` and a `createTranslator` (`tests/watchlist.test.tsx`); page tests read the page source
  (`tests/rassed-page.test.ts`, which also requires `components/rassed/*` to have no `"use client"`); role
  tables pinned to `platform/app/access.py` by reading it (`tests/assistant.test.ts:16-24`); `tests/i18n.test.ts`
  requires identical fr/ar leaf keys, non-empty, Arabic script in every `ar` value.

**What does not exist**

- No web page, lib, component or message calls `/assistant/briefing`; no `rassedNav.briefing`.
- No `web/lib/risk.ts` and no `risk-line.tsx` on `main` (the issue's « Related » line refers to them; risk is
  rendered by `components/rassed/watchlist.tsx:24-32`). Nothing to reuse there; the briefing lines already carry
  their risk display.
- No drafts screen, no drafts call and no binary download in `web/`.
- No structured lot data in `BriefingReply`; no 503 from the briefing route.
- No portfolio-level draft target (all are `alert:`, `contract:`, `tender:`); no `dg_synthesis` kind.
- No contract function anywhere that returns "critical lots ranked, with J120 and blocking step"; the ranking
  lives in `proc_assistant/tools.py` (internal, and not editable here).
- No stub raising `NotImplementedError` in the modules involved.

## Approach

**Screen.** `/rassed/briefing` follows the legal screen's shape without touching it: a server page with a role
gate, a client form driven by `useActionState`, and a `"use server"` action calling `apiPost("/assistant/briefing",
…)`. Four suggested questions send a `topic` (code-routed, no model needed); free text sends `question`. Both send
`language` = the page locale (`fr` or `ar`). The reply is rendered from `text` alone: lines starting with `• `
become list items, other lines paragraphs, exactly in the order returned. The screen never parses, sorts, filters
or computes a figure; the « (simulé) » label is already inside each line (`risk_display`) and in the summary note.
A small caption states who wrote the reply (`model_written` true: « Rédigé par le modèle, chiffres vérifiés par
le code »; otherwise « Réponse établie par le code »).

Suggested questions (each answerable today, ruling 3; the issue's « marché 12 » example is replaced because no
such tender is guaranteed to exist):

| Key | French text | Topic |
| --- | --- | --- |
| `critical` | Quels marchés sont les plus critiques ? | `at_risk` |
| `alerts` | Quelles alertes sont en cours ? | `alerts` |
| `save` | Que faire pour sauver les marchés à risque ? | `save_all` |
| `portfolio` | Où en est le portefeuille ouvert ? | `portfolio` |

**Unavailable rule.** The screen shows the « service indisponible » panel (`role="alert"`, title and body from
messages, plus the reply `text` when there is one) exactly when: `apiPost` fails with status 0 or ≥ 500, or the
body fails the `isBriefingReply` shape guard, or `outcome` is `unavailable` or `tool_failed`. 401/403 show the
« accès refusé » message, 400/422 the « question invalide » message. A reply with an empty `text` is treated as
unavailable. **Decoding guard:** the briefing and synthesis actions wrap the whole `apiPost` call in
`try/catch`; any exception (invalid or truncated JSON in a 2xx body, a body-read failure) maps to the unavailable
state. `apiPost` itself is not changed. Tests: `tests/briefing.test.ts::briefing view is unavailable for every
failure` (one case each) and `tests/briefing-actions.test.ts::malformed 2xx body shows unavailable` (mocked
`fetch` returning `200` with a truncated JSON body, and one whose body read rejects).

**Synthesis draft.** New kind `dg_synthesis` in `proc_drafts`, built by a new file `proc_drafts/synthesis.py`
called by a new contract function `dg_synthesis(*, created_by="system", now=None) -> Draft`, exposed as
`POST /drafts/dg-syntheses` (no body fields; `DRAFT_EDITORS`). It is the only creation path; the briefing agent and
`proc_assistant` are not changed and cannot create it. `as_of = get_settings().today()`, the date the dashboard and
the briefing use. Every figure comes from `proc_or` and `proc_contracts` contract functions: risk through the
briefing's own sequence (below), blocking step through `tender_risk`, alerts through `list_alerts(as_of)` (the
dashboard's call), recommended actions through `save_all(0.5)`. A lot's risk is the same value through
`open_lot_risks`, `tender_risk` and the dashboard's `lot_risks_for` (same `lot_risk`, same per-lot draws, same
portfolio context); U3 pins that against the dashboard.

**Failure parity rule (ruling 1).** The set of computed and non-computable lots is obtained exactly as
`proc_assistant/tools.py:150-175` `_open_lots` does, reimplemented through contracts (no import of
`proc_assistant`): (1) `or_contract.open_lot_risks(OR_SETTINGS)`; on success keep `status in OPEN_STATUSES`, and a
lot with `risk is None` is non-computable; (2) if that call raises (any exception), `contracts.list_tenders()`, keep
the open lots, group them by tender `n` in first-seen order, and call `or_contract.tender_risk(n, OR_SETTINGS)` once
per tender inside its own `try`: a tender whose call raises or returns `None` makes **every** open lot of that
tender non-computable; a lot absent from `tender.lots` or with `risk is None` is non-computable; the others keep
their `LotRisk`. The `tender_risk` results got in step 2 are cached and reused for the blocking step. All calls go
through the module object (`from modules.proc_or import contract as or_contract` inside the function, then
`or_contract.<name>`), so tests can replace them. Tests: U1 `test_failure_falls_back_per_tender` and U3
`test_failure_case_lists_equal_briefing`.

Selection and order replicate the briefing's rule, with constants pinned to it by a parity test:
`CRITICAL_THRESHOLD = 0.5`; a lot is critical when `risk is not None and (risk >= 0.5 or "expired" in flags)`;
order `(-risk, days_left if not None else 10**9, (n, lot index))`. Blocking step: `remaining_bottleneck_step` of
the lot's critical path from `tender_risk(n, settings)`, else `current_step`, else « étape non déterminée »; each
`tender_risk` call in its own `try`. Step and milestone labels: French copies of `proc_assistant/labels.py`
`STEP`/`MILESTONE` French values, pinned equal by the parity test (proc_drafts may not import proc_assistant
internals, and importing `proc_assistant.contract` would close a cycle with `proc_assistant/service.py:12`).

**One-page rule (ruling 6).** The content is bounded by caps, each with its count left out: `MAX_LINES = 10`
critical lots (the briefing's cap) with « Non listés : k »; `MAX_UNCOMPUTED = 10` non-computable lot labels (in
`(n, lot index)` order, the briefing's order) followed by « + k autres »; `MAX_ALERTS = 10` alerts in `list_alerts`
order followed by « + k autres »; recommendations only for the listed critical lots (≤ 10). No rendered-pagination
test. Tests: `test_cap_ten_and_not_listed_count`, `test_uncomputed_capped_with_count`, `test_alerts_capped_with_count`.

**Alert qualification rule (ruling 2).** Each alert entry keeps: the alert's own French `message` from
`proc_contracts` (which already states, for instance, « compté depuis le dépôt, dossier complet non validé » and, for
J120, the legal article and version, `proc_contracts/service.py:455-470,504-512`); its rule label from `kind`
(légal / contractuel / interne / recommandation) with « (à confirmer) » when `rule_status == "to_confirm"`; its
`flags` rendered in words through `ALERT_FLAG_FR` (at least `complete_file_not_validated` « dossier complet non
validé », `trigger_is_commission_submission` « compté depuis le dépôt en commission », `trigger_is_complete_file`
« compté depuis la réception du dossier complet », `to_confirm` « règle à confirmer »; status flags `active` /
`inactive` add nothing); the implementer lists every flag literal the alert code of `proc_contracts` and the
`proc_rules` results it uses can emit and gives each a wording, and a flag not in the map is rendered « qualification :
<flag> » rather than dropped; and `article` + `version` from `legal_reference` when the alert carries one. Tests:
`test_alert_keeps_rule_label_flags_and_citation`, `test_every_known_alert_flag_has_words`.

**Save result rule (ruling 3).** For each listed critical lot that `save_all` returns, the entry carries `status`
and is labelled « recommandation »: `saved` → the first option's action descriptions (French, from `proc_or`) and
the option's `risk_display` (« risque après les actions : … ») ; `cannot_save` → « aucune option suffisante » with
the best attempt's `risk_display` when an attempt exists (« risque après le meilleur essai : … ») and the
`alternatives` (French, from `proc_or`), **never** the attempt's actions as a fix; `already_safe`, `expired`,
`not_open`, `missing_dates` → a fixed French wording of the status and no action. Tests:
`test_saved_lot_recommends_actions_with_resulting_risk`, `test_cannot_save_is_no_sufficient_option`,
`test_other_save_statuses_have_no_action`.

`fields` (all built by code; only `observations` editable, as for the opening kinds):

| Field | Content |
| --- | --- |
| `as_of` | ISO date |
| `open_lots` | number of open lots considered |
| `critical_total` | number of critical lots (all, before the cap) |
| `critical` | up to 10 `{lot_id, lot, risk_display, simulated, expired, j120, days_left, step}` (`lot` = « AO n, lot k », `j120` ISO or null) |
| `not_listed` | `critical_total - len(critical)` |
| `uncomputed_total`, `uncomputed` | count of non-computable lots; up to 10 lot labels |
| `alerts_total`, `alerts_urgent` | count of active alerts, of alerts whose level the dashboard counts urgent |
| `alerts` | up to 10 `{lot, milestone, due, days_left, level, kind_label, to_confirm, message, qualifications, article, version}` in `list_alerts` order (`article`, `version` null without a legal reference) |
| `recommendations` | for each listed critical lot that `save_all` returns: `{lot, status, label: "recommandation", text, risk_display, alternatives}` (save result rule) |
| `recommendations_note` | « » or « Recommandations non calculées. » when `save_all` raised |
| `observations` | `""`, editable |

No amount, estimate, awardee, bidder or personal datum is read or written: the allow-list above is the whole
content (alert messages are built by `proc_contracts` from the lot label, the milestone, dates and the rule). Title:
« Synthèse pour la Direction générale du JJ/MM/AAAA (risques simulés) ». `DraftCalculation(name="dg_synthesis",
version="1", inputs={as_of, threshold, max_lines, n_runs, seed}, output={open_lots, critical_total, alerts_total})`.

**Audit-on-retry rule (ruling 4).** A synthesis draft never ends up without its creation audit entry. After
`service.create_draft` returns (new or existing pending draft), `synthesis.dg_synthesis` always records the creation
event again through the same builder (`service._audit` on the draft with `version=1`, `status="pending"`, actor and
time of its creation): its dedupe key `proc_drafts:<id>:created:1` makes `audit.record` return the stored entry when
one exists (`audit/service.py:55-60`), so the call is idempotent. If the audit write fails, the call raises (the
draft stays stored) and the next click writes it. Test: `test_audit_failure_then_retry_one_creation_event`
(`audit.record` raising `AuditWriteFailed` once: first call raises, retry with the same figures returns the same
draft, exactly one `proc_drafts.draft_created` event stored).

**Target rule.** `target = "portfolio:<as_of>:<first 12 hex of sha256(canonical JSON of fields)>"`. Rule: the same
figures on the same day give the same pending draft (a double click creates nothing new); any changed figure gives
a new draft, so a returned draft is never stale against the data it was asked on. Tests:
`test_same_figures_same_pending_draft`, `test_changed_figures_new_draft`.

**Read restriction rule (dispatcher ruling).** A `dg_synthesis` draft holds risk scores, so only a role of
`SYNTHESIS_READER_ROLES` (a copy of `insights` `RISK_READERS`: `procurement_officer`, `committee_secretariat`,
`director_general`, pinned equal by a test) may read, list or download one; this is enforced server side, per
kind, in the drafts HTTP adapter, on top of the route's `READ_TENDERS`. `contract.KIND_READERS: dict[DraftKind,
frozenset[Role]] = {"dg_synthesis": SYNTHESIS_READER_ROLES}` (kinds absent from it keep the route's roles) and
`contract.may_read(kind, roles) -> bool`. In `adapters/http.py`: `GET /drafts/{id}` and `GET /drafts/{id}/document`
return 403 « Votre profil ne permet pas de lire ce projet. » when `may_read` is false (checked after loading the
draft, before any field or byte is returned); `GET /drafts?kind=dg_synthesis` returns 403 for such a role; `GET
/drafts` without a kind filter omits the drafts that role may not read (the `limit` applies before the filter, so
the page can be shorter). The routes that return a draft after a write (`edit`, `validate`, `discard`) are open
only to `DRAFT_EDITORS` / `DRAFT_VALIDATORS`, both pinned as subsets of `SYNTHESIS_READER_ROLES`. Tests (U2):
`test_dg_synthesis_read_refused_outside_risk_readers` and the subset tests. The briefing route's own risk
exposure predates this issue and is out of scope (filed separately by the dispatcher).

**Data unavailable rule.** If `list_tenders` or `list_alerts` raises, `dg_synthesis` raises `DraftRejected(
"Les données des marchés sont indisponibles : synthèse non préparée.")` and stores nothing (route 409). Test:
`test_no_draft_when_data_unavailable`.

**Word document.** `documents._dg_synthesis(doc, fields)`: banner twice (existing), « Situation au JJ/MM/AAAA »,
« Lots critiques » table (Lot, Risque, J120, Étape bloquante), the « Non listés » line, the « non calculable »
list with « + k autres », « Alertes en cours » lines (message, rule label, qualifications in words, « art. X, version
Y » when present) with « + k autres », « Actions recommandées » each prefixed « [recommandation] » (save result
rule), a scope note
« Risques simulés par la plateforme (Monte Carlo), ce ne sont pas des mesures. Document préparé par Rassed :
rien n'est envoyé ni signé sans validation par une personne. », then observations. French only, like every other
draft document.

**Screen side of the synthesis.** The button is shown next to a reply (ruling 4), only when the user holds a role
of `DRAFT_EDITORS` (web copy pinned to `access.py`) and a reply that is not unavailable is on screen. It posts
through a server action to `POST /drafts/dg-syntheses` and shows the draft title, its label « projet à valider »,
the note « Rien n'est envoyé ni signé : une personne doit valider ce projet. », and a link to
`/api/drafts/<id>/document`, a new route handler that forwards the session cookie to `GET /drafts/{id}/document`
and streams the bytes with the platform's `Content-Type` and `Content-Disposition` (any non-2xx status passed
through with an empty body). 409 shows « synthèse non préparée : données indisponibles », 403 « accès refusé »,
other failures « service indisponible ».

**Figures match rule.** For the same data and date, every listed lot's `risk_display`, `j120` and step label in
the synthesis equal the briefing's at-risk line for that lot, the lot order equals the briefing's, and for every
listed lot present in the dashboard watchlist with `risk_status == "computed"` the `risk_display` and `j120`
equal the row's; `alerts_total` equals the dashboard `Summary.alerts` with no filter; the non-computable lots
equal the briefing's (count, and the first 10 in order), including when the portfolio call fails and one tender
falls back. Test:
`app/tests/test_dg_synthesis_parity.py` (U3). If that test shows a difference the implementer stops and
reports; the rule is not loosened.

Rejected: putting the ranked list in a new `proc_or` or `proc_assistant` contract function shared by the
briefing and the synthesis (both modules are being edited by parallel sessions, ruling 6; follow-up once #146
lands); passing the screen's lines to the draft route (the server would trust client figures); generating the
synthesis from free text (ruling 4).

## Work units

Commands below assume, from the worktree root:
`VENV=$HOME/.cache/afi-venvs/issue-160-dg-briefing-synthesis-draft`,
`export DATABASE_URL=postgresql://afi:afi@localhost:5471/mvp160 REDIS_URL=redis://localhost:6401/1`. No unit
installs anything or starts a service. Web commands run from `web/` with the existing `node_modules`.

### U1: `dg_synthesis` draft kind, builder and Word document

- **Module:** `platform/modules/proc_drafts`
- **Depends on:** none
- **Files:** `platform/modules/proc_drafts/contract.py`, `platform/modules/proc_drafts/synthesis.py` (new),
  `platform/modules/proc_drafts/documents.py`, `platform/modules/proc_drafts/adapters/sql.py`,
  `platform/modules/proc_drafts/migrations/proc_drafts_0004_dg_synthesis.py` (new),
  `platform/modules/proc_drafts/tests/test_dg_synthesis.py` (new).
- **Change:**
  - `contract.py`: add `"dg_synthesis"` to `DraftKind` and `DRAFT_KINDS`; `EDITABLE_FIELDS["dg_synthesis"] =
    {"observations"}`; `REQUIRED_FIELDS["dg_synthesis"]` = every field of the table in the Approach except
    `observations`; `def dg_synthesis(*, created_by: str = "system", now: datetime | None = None) -> Draft` with a
    lazy `from modules.proc_drafts import synthesis`; `SYNTHESIS_READER_ROLES`, `KIND_READERS` and `may_read`
    (read restriction rule); update the module docstring's kind count.
  - `synthesis.py`: `OR_SETTINGS: ORSettings | None = None` (tests lower `n_runs`), `CRITICAL_THRESHOLD = 0.5`,
    `MAX_LINES = 10`, `MAX_UNCOMPUTED = 10`, `MAX_ALERTS = 10`, `ALERT_FLAG_FR`, `RULE_KIND_FR`,
    `SAVE_STATUS_FR`, `STEP_FR`, `STEP_UNDETERMINED_FR`, `MILESTONE_FR`, `URGENT_LEVELS = frozenset({"escalation",
    "overdue"})` (the dashboard's value, `insights/dashboard_timeline.py:16`), `build_fields(as_of) -> dict`, `fingerprint(
    fields) -> str`, `dg_synthesis(created_by, now, store=None) -> Draft` implementing the Approach (failure
    parity rule, selection, order, one-page rule, blocking step, alert qualification rule, save result rule, target
    rule, data-unavailable rule, calculation, audit-on-retry rule), then `service.create_draft("dg_synthesis", target, title, fields, created_by=…, calculation=…,
    now=…, store=…)`. Cross-module imports are lazy `modules.proc_or.contract`, `modules.proc_contracts.contract`
    and `kernel.config.get_settings` inside functions. Never write the words listed by
    `test_no_model_call_in_proc_drafts` anywhere in the file, comments included.
  - `documents.py`: `_dg_synthesis(doc, f)` as in the Approach, registered in the `build_docx` dict; reuse
    `_date_fr`, `_held`, the banner and header helpers.
  - `adapters/sql.py`: add `'dg_synthesis'` to `ck_drafts_kind`.
  - `proc_drafts_0004_dg_synthesis.py`: copy of 0003 with `down_revision = "proc_drafts_0003"`, four-kind
    `OLD_KINDS`, five-kind `NEW_KINDS`; docstring without issue number.
- **Tests** (`tests/test_dg_synthesis.py`, memory store, `audit.record` captured as in `test_opening_drafts.py`;
  `proc_or` and `proc_contracts` contract functions monkeypatched with invented lots):
  - `test_critical_lots_ranked_by_risk_then_days_left_then_lot`;
  - `test_threshold_boundary` (risk 0.4999 excluded, 0.5 included, an `expired` lot included whatever its risk);
  - `test_cap_ten_and_not_listed_count` (11 critical → 10 listed, `not_listed == 1`; exactly 10 → 0);
  - `test_uncomputed_lot_listed_never_numbered` (a lot with `risk=None` from `open_lot_risks`);
  - `test_failure_falls_back_per_tender` (`open_lot_risks` raises; tender A's `tender_risk` raises → both of its
    open lots non-computable, its healthy sibling included; tender B returns `None` → its lots non-computable;
    tender C omits one lot from `tender.lots` → that lot non-computable, the other listed with its risk);
  - `test_uncomputed_capped_with_count` (12 non-computable → 10 labels, `uncomputed_total == 12`, « + 2 autres » in
    the document; exactly 10 → no « autres »);
  - `test_blocking_step_from_critical_path_then_current_step_then_undetermined` (and a `tender_risk` that raises);
  - `test_alerts_capped_with_count` (11 alerts → 10 entries, `alerts_total == 11`, « + 1 autre »
    in the document, singular for 1 and « + k autres » above);
  - `test_alert_keeps_rule_label_flags_and_citation` (a commission alert with `complete_file_not_validated` and
    `trigger_is_commission_submission` flags and a `to_confirm` rule: message kept verbatim, « interne (à
    confirmer) » or the kind's label, both flags in words in fields and document; a J120 alert with a
    `legal_reference`: article and version in fields and document);
  - `test_every_known_alert_flag_has_words` (every flag literal listed by the implementer from the alert code maps
    to a non-empty wording; an unknown flag renders « qualification : <flag> »);
  - `test_saved_lot_recommends_actions_with_resulting_risk`, `test_cannot_save_is_no_sufficient_option` (an
    attempt whose actions exist: the document contains « aucune option suffisante » and the attempt's risk, and
    none of the attempt's action descriptions), `test_other_save_statuses_have_no_action`;
  - `test_recommendations_note_when_save_all_raises`;
  - `test_audit_failure_then_retry_one_creation_event` (audit-on-retry rule);
  - `test_no_confidential_field_in_draft` (lots carrying an awardee and an amount: neither value appears in
    `fields`, title, calculation or document text);
  - `test_stamp_audit_and_document` (label « projet à valider », status pending, `BANNER_PENDING` twice, one audit
    event `proc_drafts.draft_created` with source `record:portfolio:…`, `details` keys only);
  - `test_same_figures_same_pending_draft`, `test_changed_figures_new_draft`;
  - `test_no_draft_when_data_unavailable`;
  - `test_only_observations_editable` (editing `critical` is refused);
  - `test_may_read_by_kind` (`dg_synthesis`: true for the three reader roles, false for `finance`, `technical`,
    `evaluation_member`, `legal_admin`; every other kind: true for any role, the route decides).
  `tests/test_store_sql.py` needs no edit: it compares the database check with `DRAFT_KINDS`.
- **Done when:** `cd platform && $VENV/bin/pytest modules/proc_drafts -rs` is green, including
  `test_store_sql.py` against the given PostgreSQL, and `$VENV/bin/lint-imports` passes.

### U2: route `POST /drafts/dg-syntheses` and its role

- **Module:** `platform/modules/proc_drafts` (adapter) and `platform/app`
- **Depends on:** U1
- **Files:** `platform/modules/proc_drafts/adapters/http.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_drafts.py`, `README.md`.
- **Change:** `class SynthesisIn(_Body): pass`; `@router.post("/drafts/dg-syntheses", status_code=201,
  response_model=Draft)` declared before the `{draft_id}` routes, calling `contract.dg_synthesis(created_by=
  actor.id)` and mapping `DraftNotFound`/`DraftRejected` through `_errors`. `access.py`: `("POST",
  "/drafts/dg-syntheses"): DRAFT_EDITORS` next to the other draft lines. `test_access.py`: add the line to
  `LITERAL_MATRIX` with `_PLAN`, and change the draft term of the pinned count from `9` to `10`. `README.md`: one
  line for the route in the proc_drafts section. Read restriction rule in `adapters/http.py`: in the handlers of
  `GET /drafts`, `GET /drafts/{draft_id}` and `GET /drafts/{draft_id}/document`, read the session roles from
  `request.state.user` and apply `contract.may_read` as the Approach states (403 on a single draft or document and
  on an explicit `kind=dg_synthesis`; omit unreadable drafts from an unfiltered list). No `access.py` change for
  these routes.
- **Tests** (`test_api_drafts.py`):
  - `test_dg_synthesis_role_matrix`: 401 without session; 403 for `finance`, `technical`, `evaluation_member`,
    `legal_admin`; 201 for `procurement_officer`, `committee_secretariat`, `director_general`, with `kind ==
    "dg_synthesis"`, `label == "projet à valider"`, `status == "pending"`, `created_by == user.id`.
  - `test_dg_synthesis_rejects_extra_body_field` (422).
  - `test_dg_synthesis_data_unavailable_is_409` (`list_tenders` monkeypatched to raise).
  - `test_dg_synthesis_document_downloads` (GET document: DOCX media type, attachment file name).
  - `test_dg_synthesis_read_refused_outside_risk_readers`: a synthesis created by a DG; a `finance` user (in
    `READ_TENDERS`, not in `RISK_READERS`) gets 403 on `GET /drafts/{id}` and on `GET /drafts/{id}/document`, 403 on
    `GET /drafts?kind=dg_synthesis`, and an unfiltered `GET /drafts` without the synthesis but with a reminder
    draft created in the same test; a `director_general` gets 200 on all three. A reminder draft stays readable by
    `finance` (no regression).
  - `test_synthesis_creators_may_read_risk`: `DRAFT_EDITORS <= RISK_READERS` and `DRAFT_VALIDATORS <=
    RISK_READERS` (insights), and `SYNTHESIS_READER_ROLES == RISK_READERS`.
  - `test_briefing_route_unchanged`: `POLICY[("POST", "/assistant/briefing")] == READ_TENDERS`.
- **Done when:** `cd platform && $VENV/bin/pytest app/tests/test_access.py app/tests/test_api_drafts.py -rs` and
  `$VENV/bin/lint-imports` are green.

### U3: figures-match test across briefing, synthesis and dashboard

- **Module:** `platform/app` (tests only)
- **Depends on:** U1
- **Files:** `platform/app/tests/test_dg_synthesis_parity.py` (new).
- **Change:** on the synthetic dataset of `platform/conftest.py` (default `ORSettings()` everywhere, since the
  dashboard hard-codes it; `proc_or.contract.save_all` monkeypatched to return `[]` for speed), build the
  synthesis fields (`modules.proc_drafts.synthesis.build_fields(as_of)`), the briefing output
  (`modules.proc_assistant.tools.lots_at_risk("fr")`) and the dashboard (`modules.insights.contract
  .rassed_dashboard(DashboardFilters(), include_risk=True)`), with the same `as_of`.
- **Tests:**
  - `test_synthesis_lots_and_order_equal_briefing` (same lot labels in the same order; each briefing line contains
    the synthesis `risk_display`, step label and `J120 le <j120>`);
  - `test_synthesis_uncomputed_equal_briefing` (count and first 10 in order);
  - `test_failure_case_lists_equal_briefing` (ruling 1): add one invented tender with two open lots where one lot
    record makes the risk computation fail (the red team's case: an inconsistent status / signature date, or a
    missing opening), by monkeypatching `modules.proc_contracts.contract.list_tenders` (and `get_tender` if
    `proc_or` reads it) for every consumer; first assert that `or_contract.open_lot_risks` raises in that setup; then
    assert the briefing and the synthesis give identical critical lists (labels, order, risk, step, J120) and
    identical non-computable lists, with both lots of the invented tender non-computable. If the data-level
    injection does not make `open_lot_risks` raise, inject at contract level instead (`open_lot_risks` raising and
    `tender_risk` raising for that tender only, wrapping the real function for the others) and say so in the
    report;
  - `test_synthesis_risk_and_j120_equal_dashboard_watchlist` (for listed lots with a computed watchlist row);
  - `test_synthesis_alert_count_equals_dashboard` (`alerts_total == summary.alerts`, `alerts_urgent ==
    summary.urgent`);
  - `test_constants_equal_briefing` (`CRITICAL_THRESHOLD == tools.AT_RISK_THRESHOLD`, `MAX_LINES ==
    tools.MAX_LINES`, `STEP_FR`/`MILESTONE_FR` equal the French values of `labels.STEP`/`labels.MILESTONE`,
    `STEP_UNDETERMINED_FR == labels.STEP_UNDETERMINED["fr"]`, `URGENT_LEVELS ==
    modules.insights.dashboard_timeline.URGENT_LEVELS`).
  The test must not be skipped in CI (`AFI_TESTS_FORBID_SKIPS=1`): it uses only the synthetic dataset.
- **Done when:** `cd platform && $VENV/bin/pytest app/tests/test_dg_synthesis_parity.py -rs` is green.

### U4: briefing view helpers, reply component and messages

- **Module:** `web/`
- **Depends on:** none (the API shapes are stated in this plan)
- **Files:** `web/lib/briefing.ts` (new), `web/components/rassed/briefing-reply.tsx` (new),
  `web/messages/fr.json`, `web/messages/ar.json`, `web/tests/briefing.test.ts` (new),
  `web/tests/briefing-reply.test.tsx` (new).
- **Change:**
  - `lib/briefing.ts` (pure, no `server-only`): types `BriefingReply`, `BriefingOutcome`, `DraftSummary` (`id`,
    `kind`, `title`, `label`, `status`); `QUESTION_MAX = 4000`; `SUGGESTIONS` (key + topic, table in the Approach);
    `BRIEFING_ROLES` (= `READ_TENDERS`), `SYNTHESIS_ROLES` (= `DRAFT_EDITORS`), `canBrief(roles)`,
    `canPrepareSynthesis(roles)`; `cleanQuestion(raw)`; `isSuggestionTopic(x)`; `isBriefingReply(x)`,
    `isDraftSummary(x)` runtime guards; `briefingError(status)` (0 or ≥ 500 → `unavailable`, 401/403 →
    `forbidden`, 400/422 → `invalid`); `synthesisError(status)` (409 → `noData`, 401/403 → `forbidden`, else
    `unavailable`); `replyView(reply)` → `{kind: "answer", caption: "model" | "code", blocks: ({type:
    "paragraph" | "item", text})[]}` or `{kind: "unavailable", text}` or `{kind: "note", text}` (`needs_input`,
    `out_of_scope`, `refused`), implementing the unavailable rule; `documentHref(id)` → `/api/drafts/<id>/document`.
  - `components/rassed/briefing-reply.tsx`: server-safe (no `"use client"`, no hook), props `{view, t, locale}`;
    renders blocks in order (`<ul>` for items with `dir="auto"` per item), the caption, and for `unavailable` a
    `<section role="alert">` with `briefing.unavailableTitle/Body` and the text.
  - Messages: add a `briefing` namespace (title, lede, notAllowed, questionLabel, submit, suggestionsTitle,
    `suggestions.{critical,alerts,save,portfolio}`, `caption.{model,code}`, unavailableTitle, unavailableBody,
    `errors.{invalid,forbidden,unavailable}`, `synthesis.{prepare,preparing,ready,label,notSent,download,
    noData,forbidden,unavailable}`, humansDecide) and `rassedNav.briefing` (« Briefing DG »), French and Arabic;
    insert only, change no existing key.
- **Tests:** `tests/briefing.test.ts`: `briefing view is unavailable for every failure` (status 0, 500, 503,
  malformed body, outcome `unavailable`, outcome `tool_failed`, empty text); `code answer keeps line order and
  bullets`; `suggestions map to answerable topics` (exactly the four topics); `roles pinned to access.py`
  (reads `../platform/app/access.py`: `BRIEFING_ROLES` equals `READ_TENDERS`, `SYNTHESIS_ROLES` equals
  `DRAFT_EDITORS`, and the line for `("POST", "/assistant/briefing")` is `READ_TENDERS`); `canBrief refuses
  legal_admin and dalila_admin`; `synthesisError maps 409`; `cleanQuestion bounds` (empty, whitespace, 4000,
  4001). `tests/briefing-reply.test.tsx`: renders FR and AR (`dir="rtl"` inside an AR wrapper rendered by the
  test, Arabic captions), keeps « (simulé) » from the text verbatim, renders the unavailable panel with
  `role="alert"`. `tests/i18n.test.ts` (unchanged) covers fr/ar key parity and Arabic script.
- **Done when:** `cd web && npx vitest run tests/briefing.test.ts tests/briefing-reply.test.tsx tests/i18n.test.ts
  tests/rassed-page.test.ts` is green.

### U5: Word download proxy

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/lib/api.ts`, `web/lib/draft-download.ts` (new), `web/app/api/drafts/[id]/document/route.ts`
  (new), `web/tests/draft-download.test.ts` (new).
- **Change:** `lib/api.ts`: add (do not change existing exports) `export async function apiGetBinary(path):
  Promise<{ok: true, body: ArrayBuffer, contentType: string, disposition: string | null} | {ok: false, status:
  number}>` reusing the private `target()`; status 0 when unreachable. `lib/draft-download.ts` (pure):
  `parseDraftId(raw: string): number | null` (digits only, 1..2^31-1), `safeDisposition(value: string | null):
  string` (keeps a `attachment; filename="<[A-Za-z0-9._-]+>"` value, else `attachment; filename="document.docx"`).
  `route.ts`: `export const dynamic = "force-dynamic"`; `GET(_, {params})`: invalid id → 404; else
  `apiGetBinary("/drafts/<id>/document")`; failure → `new Response(null, {status: status || 502})`; success →
  bytes with the content type and the safe disposition.
- **Tests:** `tests/draft-download.test.ts`: `parseDraftId` (`"1"`, `"0"`, `"-1"`, `"1e3"`, `"12a"`, `"2147483648"`,
  empty); `safeDisposition` (valid name kept; quotes, slashes, CRLF or null replaced by the default); and the
  route itself (`vi.mock("server-only", () => ({}))`, `vi.mock("next/headers", …)` returning a session cookie,
  `vi.stubGlobal("fetch", …)`): `proxy forwards the session cookie` (the upstream request carries
  `<API_SESSION_COOKIE or afi_session>=<token>`), `proxy passes the status through` (403 and 404 upstream → same
  status, empty body; fetch rejecting → 502), `proxy returns the bytes unchanged` (a byte array round-trips, content
  type kept, disposition sanitised), `invalid id never calls upstream`.
- **Done when:** `cd web && npx vitest run tests/draft-download.test.ts && npm run typecheck` is green.

### U6: the page, its actions and the tab

- **Module:** `web/`
- **Depends on:** U2 (route exists in `access.py` for the pinned test), U4, U5
- **Files:** `web/app/[locale]/(rassed)/rassed/briefing/page.tsx` (new),
  `web/app/[locale]/(rassed)/rassed/briefing/briefing-form.tsx` (new),
  `web/app/[locale]/(rassed)/rassed/briefing/actions.ts` (new), `web/components/rassed-tabs.tsx`,
  `web/tests/briefing-page.test.ts` (new), `web/tests/briefing-actions.test.ts` (new).
- **Change:**
  - `page.tsx` (server): `currentUser()`; refused (`briefing.notAllowed`, `role="status"`) unless `canBrief`;
    title, lede, `<BriefingForm locale canPrepare={canPrepareSynthesis(user.roles)} />`, footer
    `briefing.humansDecide`.
  - `actions.ts` (`"use server"`): `ask(prev, form)`: a suggestion sends `{topic, language}` (topic validated by
    `isSuggestionTopic`), else `{question: cleanQuestion(...), language}`; `language` is `ar` when the locale is
    `ar`, else `fr`; returns `{view, error, question}` through `replyView`/`briefingError`/`isBriefingReply`.
    `prepareSynthesis(prev, form)`: `apiPost("/drafts/dg-syntheses", {})`; returns `{draft, error}` through
    `isDraftSummary`/`synthesisError`. No other body field is ever sent. Both actions wrap the `apiPost` call in
    `try/catch` (decoding guard): any exception → unavailable.
  - `briefing-form.tsx` (`"use client"`): suggestion buttons (`name="topic"`), textarea (`maxLength=
    QUESTION_MAX`), submit; `<BriefingReply>`; when `canPrepare` and the view kind is `answer` or `note`, the
    « Préparer la synthèse DG » form; after success the title, label, `notSent` note and the download link
    `documentHref(draft.id)`; error texts from messages, `role="alert"`.
  - `rassed-tabs.tsx`: append `{ href: "/rassed/briefing", key: "briefing" }`.
- **Tests:** `tests/briefing-actions.test.ts` (behavioural; `vi.mock("server-only")`, `vi.mock("next/headers")`
  with a session cookie, `vi.stubGlobal("fetch")` recording each request): `a suggestion sends topic` (body
  `{topic: "at_risk", language: "fr"}`, no `question`); `free text sends question` (body `{question, language}`, no
  `topic`); `the locale reaches the request` (locale `ar` → `language: "ar"`); `an unknown topic is refused without
  a request`; `ask never creates a draft` (for every suggestion and for the free text « Prépare la synthèse DG »,
  no request goes to a `/drafts` path); `prepareSynthesis posts an empty body to /drafts/dg-syntheses`; `malformed
  2xx body shows unavailable` (truncated JSON; body read rejecting; for both actions); `409 maps to noData`.
  `tests/briefing-page.test.ts`: behavioural gate — with `@/lib/session` `currentUser` and `next-intl/server`
  mocked, `await Page({params: Promise.resolve({locale: "fr"})})` rendered with `renderToStaticMarkup` shows the
  `notAllowed` text for a `legal_admin` user and for no user, and never renders the question form; plus source
  checks (as `rassed-page.test.ts`): the page gates on `canBrief` and renders `notAllowed`; the form passes `canPrepare` from `canPrepareSynthesis`; the actions post
  to `/assistant/briefing` and `/drafts/dg-syntheses` only, and the synthesis action sends `{}`; the page does not
  link to a tender file screen (no `/rassed/tenders` or `/rassed/marches` path); the tab list holds
  `/rassed/briefing`; `access.py` holds `("POST", "/drafts/dg-syntheses"): DRAFT_EDITORS`.
- **Done when:** `cd web && npx vitest run && npm run typecheck && npm run build` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U4, U5 | No dependency; `proc_drafts` module files vs. web lib/component/messages vs. web api/proxy; no shared file |
| 2 | U2, U3 | Both need U1's kind and builder; U2 edits the drafts adapter and app access files, U3 adds one new test file |
| 3 | U6 | Needs U2 (access line), U4 (helpers, component, messages) and U5 (download route) |

## Test strategy

- Spec → tests: every rule of the Approach (selection, threshold boundary, order, cap, uncomputed, step fallback,
  target, data-unavailable, editable fields, stamp, audit, no confidential field, role matrix, unavailable screen
  rule, suggestions, figures match) has a named test above that fails before the change.
- `cd platform && $VENV/bin/lint-imports && $VENV/bin/pytest -rs` (with `DATABASE_URL` and `REDIS_URL` above):
  proves the module boundary, the migration chain (`kernel/tests/test_migrations_all.py` pins tables, not
  revisions), the check-constraint sync (`test_store_sql.py`), the access table and the parity rule.
- `cd web && npx vitest run && npm run typecheck && npm run build`.
- No test needs AFI's data: units use invented lots, U3 the synthetic dataset of `platform/conftest.py`.
- Not covered deterministically: the client form's interactive behaviour (no jsdom in the repo) and the real
  download in a browser. Browser QA: `/browser-verify` on `/fr/rassed/briefing` and `/ar/rassed/briefing`.

## Edge cases

- No open lot / no critical lot: the synthesis lists none and says so (« Aucun lot critique »); the screen shows
  the briefing's code text unchanged.
- Exactly 10 and 11 critical lots (cap); a risk of exactly 0.5; an expired lot with a low or `None` risk.
- One lot of a tender failing the risk computation: the portfolio call raises, the whole tender is non-computable
  in both the briefing and the synthesis (failure parity rule).
- More than 10 non-computable lots or alerts: capped with « + k autres ».
- A commission alert counted from the submission while the complete file is not validated: the qualification is
  kept in words; a J120 alert with a cited legal reference: article and version kept.
- `save_all` returning `cannot_save` with an attempt: « aucune option suffisante », the attempt's risk, never its
  actions.
- Audit write failing on the first click: the click fails, the draft is stored; the next click returns the same
  draft and writes the single creation entry.
- A 2xx response whose body is invalid or truncated JSON: unavailable panel.
- A lot with no opening or no J120 (the portfolio call raises, its tender falls back): « non calculable », no number.
- `tender_risk` raising for one tender: that lot's step is « étape non déterminée », the draft is still made.
- `save_all` raising: draft made, recommendations empty with the note.
- Two clicks with the same data: one draft; data changed between clicks: two drafts, each self-dated.
- Briefing reply `out_of_scope`/`needs_input`: shown as a note, the synthesis button stays available (it does
  not depend on the question).
- Arabic locale: briefing text arrives in Arabic; the Word document is French (stated on screen by the label).
- A refused role reaching `/rassed/briefing` by URL: `legal_admin` passes the area check but is refused by
  `canBrief`; `dalila_admin` is refused by the shell.
- Download link opened without a session: the proxy forwards the platform's 401.

## Project rules

- **Numbers from code.** Ranking, risk, J120, step, counts and recommendations are computed by code
  (`proc_or`, `proc_contracts`, `synthesis.py`); the screen renders text returned by the API and never computes;
  the draft is built without any model call (`test_no_model_call_in_proc_drafts` still guards the module).
- **Humans decide.** The synthesis is `pending`, labelled « projet à valider », bannered « ne pas envoyer »;
  nothing sends it; only an explicit button creates it; validation stays on the existing validate route
  (`DRAFT_VALIDATORS`).
- **Data protection.** No model call is added. The synthesis allow-list excludes amounts, estimates, awardees,
  bidders and personal data (`test_no_confidential_field_in_draft`). The briefing's own model routing is
  unchanged.
- **Citations.** No legal statement is produced; recommended actions are labelled « recommandation »; alert
  lines keep their rule kind (légal / contractuel / interne / recommandation).
- **Simulé.** Every risk carries its « (simulé) » / « (constaté) » display; the title and scope note say risks are
  simulated.
- **Cross-module imports.** `proc_drafts` imports only `proc_or.contract`, `proc_contracts.contract` and kernel;
  no reverse edge exists from `proc_or` or `proc_contracts` to `proc_drafts`. App tests read internals only in U3.
- **Languages.** Screen in French and Arabic (RTL from the layout); the document stays French like every draft.

## Interaction surface

- **`DraftKind` consumers:** `proc_assistant/service.py:12` (reminder only), `proc_execution` (penalty letter):
  a new literal value changes neither. `GET /drafts` lists the new kind; no web screen lists drafts.
- **Schema:** `proc_drafts.drafts.ck_drafts_kind` widened by `proc_drafts_0004`; downgrade fails loudly while a
  `dg_synthesis` row exists (as 0003). No table added.
- **Roles:** creation `DRAFT_EDITORS` (= `RISK_READERS` today, pinned by U2); reading, listing and downloading a
  `dg_synthesis` draft restricted to `RISK_READERS` per kind in the drafts adapter (other kinds keep
  `READ_TENDERS`); the screen uses `/assistant/briefing`'s `READ_TENDERS` and shows the button and the download
  link only to `DRAFT_EDITORS`. Consumers of `GET /drafts`: no web screen; API clients outside the reader roles
  stop seeing synthesis drafts in unfiltered lists.
- **Access tests:** `app/tests/test_access.py` (matrix and count), `web/tests/assistant.test.ts` unchanged.
- **Screens:** a fifth Rassed tab; at narrow width the tabs already wrap (no layout change). Shared files edited
  additively: `rassed-tabs.tsx` (one entry), `messages/*.json` (new keys), `lib/api.ts` (one new export).
- **Events and jobs:** none; the synthesis is computed on request.
- **Parallel work:** no file of `proc_assistant`, `proc_legal_assistant`, `proc_or`, `rassed/legal/*` or
  `lib/assistant.ts` is edited.

## Risks and open questions

- Ruled: a `dg_synthesis` draft is readable only by `RISK_READERS` (read restriction rule). The briefing
  route's own risk exposure to every `READ_TENDERS` role predates this issue; the dispatcher files it separately.
- Non-blocking: if the parity test (U3) shows the dashboard's alert count or a risk differing from the
  synthesis, the build stops and the difference goes to the decision-maker rather than changing the rule.
- Ruled: the Word document is French only, like every draft. The replaced suggested question (« marché 12 »)
  is accepted.
- Open issues, none blocking: #53 (tender file screen; no link here), #146 (batched risk call; switching the
  synthesis and the briefing to it is a follow-up), #155 (conversation id; follow-up).

## Verification

1. From `platform/`: `$VENV/bin/lint-imports` and `$VENV/bin/pytest -rs` with the database and Redis above;
   from `web/`: `npx vitest run`, `npm run typecheck`, `npm run build`.
2. User path: `docker compose up`; sign in as a DG account; open the console, click the « Briefing DG » tab; click
   « Quels marchés sont les plus critiques ? »: ranked lines with « (simulé) », J120 and step; type « Présente les
   marchés les plus critiques »; click « Préparer la synthèse DG »: « projet à valider » appears with a download
   link; open the Word file: the lots, risks, J120 and steps equal the screen and the dashboard watchlist. Switch
   to `/ar/...`: right to left. Sign in as `finance`: the button is absent; as `legal_admin`: refused. Stop the
   model and the data source: the screen says the service is unavailable.
3. Regression signals: `test_access.py` count, `test_store_sql.py` kind sync, the parity test.

## Out of scope

- Any change to the briefing agent, its tools or its response (ruling 1); structured lot data in the reply.
- Link to the tender file screen (#53); conversation id (#155); batched risk (#146).
- A drafts list or validation screen on the web; Arabic Word document.
- Creating the synthesis from a typed question.

## Design review

Round 1 of 1 (Codex `gpt-6.1-sol`, effort `max`), reconciled with the dispatcher's binding rulings.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - Failure-path parity (audit major, red team major, reproduced): the plan used `lot_risks_for` with per-lot
    isolation while the briefing falls back per tender, so a healthy sibling of a failing lot was listed by one and
    not the other. Now the failure parity rule reimplements the briefing's sequence through contracts
    (`open_lot_risks`, then `tender_risk` per tender), U1 `test_failure_falls_back_per_tender`, and U3
    `test_failure_case_lists_equal_briefing` injects the reproduced case and asserts identical lists.
  - Alert qualifications discarded (both, major): alert entries now keep the alert's own message, rule label and
    « à confirmer », flags in words (including the unvalidated complete-file qualification), and article + version
    when cited (alert qualification rule; two tests).
  - Failed rescue attempts shown as recommendations (red team major, reproduced): `cannot_save` is now carried and
    rendered « aucune option suffisante » with the attempt's resulting risk and the alternatives, never the attempt's
    actions; `saved` shows the resulting risk (save result rule; three tests).
  - Creation left unaudited after an audit failure and a retry (red team major, reproduced): the audit-on-retry rule
    re-records the creation event idempotently through its dedupe key after every `create_draft`, scoped to the
    synthesis (no change to the shared `create_draft` for other kinds); test with a failing then succeeding audit.
  - Invalid or truncated JSON bypassing the unavailable panel (both, major): both actions now wrap the whole
    `apiPost` call; `apiPost` is unchanged for its other callers; named behavioural test.
  - Acceptance paths only checked by source strings (audit major): U5 and U6 now hold behavioural tests with a
    mocked `fetch` (topic vs question, locale in the body, synthesis only from the button's action, the page's role
    gate rendered, the proxy forwarding cookie, status and bytes).
  - One-page output unbounded (audit major, red team minor): the one-page rule caps the critical list (10, the
    briefing's cap), the non-computable list and the alerts (10 each, « + k autres »), with tests on the caps; no
    rendered-pagination test (ruling 6).
- **Raised and rejected:**
  - U1 and U4 touching six files each (audit minor): accepted by the dispatcher (ruling 8); both stay within one
    module and one context window. U6 also lists six files after the new behavioural test file.
- **Could not be checked:** browser behaviour, rendered Word pagination and the new tests' results (nothing is
  implemented yet); `web/node_modules` was absent for the auditors, so the web commands were not run. Whether the
  red team's data-level failure case reproduces on the synthetic dataset is checked by U3's first assertion, with a
  contract-level fallback.
