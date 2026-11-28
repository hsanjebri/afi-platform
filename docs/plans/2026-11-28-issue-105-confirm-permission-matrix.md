# Confirm the permission matrix: which role reaches which route
- **Issue:** #105
- **Status:** Completed (revised 2026-11-28 — see « Why this revision »)
- **Kind / product:** foundations · platform
- **Modules touched:** none — decision only; `platform/app/access.py` and `platform/app/tests/test_access.py` are unchanged
- **Plan item:** follow-up to S1-06 (#7)
- **Branch:** `feat/issue-105-confirm-permission-matrix`
- **Date:** 2026-11-28
## Context
Issue #7 (PR #104) shipped a permission table in `platform/app/access.py` as a least-privilege
default, explicitly marking it a non-blocking open question for the team (noted in the PR description
and in `docs/plans/completed/2026-11-27-issue-7-identity-core-invites-roles.md`, section
"Permission matrix"). Issue #105 tracks the team decision: confirm or correct, then record.
## Why this revision
The first version of this document (commit `1371d71`) recorded the matrix as shipped by #104 and
was closed. Meanwhile main received the regulatory watch, the Dalila sources and activities review,
the legal assistant (`/assistant/ask`), the conversation reset, the DG synthesis draft and the
execution analysis routes, each with its own access rule in `access.py`. The closed decision covered
49 of the 68 routes of the current `main`; 19 were never ruled on, and its point 2 (« dalila_admin
and afi_agent reach no business route ») no longer holds. This revision is the consolidated ruling
on the matrix **as it stands on the current main**: every route below is in `POLICY`
(`platform/app/access.py`) and pinned by `LITERAL_MATRIX` in `platform/app/tests/test_access.py`,
which already covers all 68 routes (both key tests pass on this branch's base).
## Decision
**The matrix as it stands on main is confirmed.** Every route a module has added since #104 carries
the access rule that module's issue shipped, and the team rules on them here as a consolidated
decision. No correction to any role or route in `platform/app/access.py`; the table and its pinned
test (`LITERAL_MATRIX`) are the reference and require no edit.
## Matrix (confirmed)
Groups:
| Name | Roles |
|------|-------|
| `READ_TENDERS` | `procurement_officer`, `committee_secretariat`, `evaluation_member`, `technical`, `finance`, `director_general` |
| `PLANNING` | `procurement_officer`, `committee_secretariat`, `director_general` |
| `DRAFT_EDITORS` | `procurement_officer`, `committee_secretariat`, `director_general` (same membership as `PLANNING`) |
| `DRAFT_VALIDATORS` | `procurement_officer`, `director_general` |
| `DELIVERY_RECORDERS` | `procurement_officer`, `technical` |
| `WATCH_READERS` | `legal_admin`, `director_general`, `procurement_officer` |
| `WATCH_VALIDATORS` | `legal_admin` |
| `SOURCE_REVIEWERS` | `dalila_admin` |
| `ACTIVITY_REVIEWERS` | `dalila_admin` |
| `ACTIVITY_READERS` | `dalila_admin`, `afi_agent` |
Route decisions confirmed by the team:
### Public and session routes
| Route(s) | Access |
|----------|--------|
| `GET /`, `GET /health`, `GET /health/{module}` (23 modules), `GET /ready` | `PUBLIC` |
| `POST /auth/login`, `POST /auth/invitations/accept` | `PUBLIC` |
| `GET /auth/me`, `POST /auth/logout` | `ANY_SESSION` |
| `POST /admin/invitations` | `{super_admin}` |
### Tenders, alerts, events, plan
| Route(s) | Access |
|----------|--------|
| `GET /tenders`, `GET /alerts`, `GET /tenders/{n}/alerts`, `GET /alerts/stored`, `GET /alerts/{alert_id}/history`, `GET /lots/{lot_id}/events` | `READ_TENDERS` |
| `POST /lots/{lot_id}/events` | `{procurement_officer, committee_secretariat}` |
| `POST /alerts/{alert_id}/acknowledge` | `{procurement_officer, director_general}` |
| `PUT /tenders/{n}/location` | `{procurement_officer}` |
| `GET /tenders/{n}/location/history`, `GET /plan/matching`, `GET /tenders/{n}/plan-link/history` | `READ_TENDERS` |
| `PUT /tenders/{n}/plan-link` | `{procurement_officer}` |
### Operations research
| Route(s) | Access |
|----------|--------|
| `GET /tenders/{n}/risk`, `POST /or/schedule`, `POST /or/what-if`, `GET /or/backtest`, `GET /tenders/{n}/save`, `GET /or/save` | `PLANNING` |
### Rules, audit, dashboard
| Route(s) | Access |
|----------|--------|
| `GET /rules/penalty` | `READ_TENDERS` ∪ `{legal_admin}` |
| `GET /audit/events`, `GET /audit/events/{event_id}` | `{director_general}` |
| `GET /dashboard/rassed` | `READ_TENDERS` |
### Drafts (trust gate)
| Route(s) | Access |
|----------|--------|
| `GET /drafts`, `GET /drafts/{draft_id}`, `GET /drafts/{draft_id}/document` | `READ_TENDERS` |
| `POST /drafts/reminders`, `POST /drafts/opening-checklists`, `POST /drafts/opening-minutes`, `POST /drafts/dg-syntheses`, `POST /drafts/{draft_id}/edit` | `DRAFT_EDITORS` |
| `POST /drafts/{draft_id}/validate`, `POST /drafts/{draft_id}/discard` | `DRAFT_VALIDATORS` |
### Execution
| Route(s) | Access |
|----------|--------|
| `GET /execution/penalties`, `GET /execution/exposure`, `GET /execution/contracts/{ref}/analysis`, `POST /execution/analysis` | `READ_TENDERS` ∪ `{legal_admin}` |
| `GET /execution/contracts/{ref}/deliveries` | `READ_TENDERS` |
| `POST /execution/contracts/{ref}/deliveries` | `DELIVERY_RECORDERS` |
| `POST /execution/contracts/{ref}/penalty-letter` | `DRAFT_EDITORS` |
### Legal corpus
| Route(s) | Access |
|----------|--------|
| `GET /legal/texts`, `GET /legal/texts/{text_id}/articles/{article}`, `GET /legal/search` | `READ_TENDERS` ∪ `{legal_admin}` |
### Assistant (Rassed)
| Route(s) | Access |
|----------|--------|
| `POST /assistant/briefing`, `POST /assistant/ask`, `POST /assistant/conversations/reset` | `READ_TENDERS` |
### Regulatory watch
| Route(s) | Access |
|----------|--------|
| `GET /watch/items` | `WATCH_READERS` |
| `POST /watch/items/{item_id}/decision` | `WATCH_VALIDATORS` |
### Dalila sources review
| Route(s) | Access |
|----------|--------|
| `GET /dalila/sources`, `GET /dalila/sources/runs`, `GET /dalila/sources/documents`, `GET /dalila/sources/documents/{document_id}` | `SOURCE_REVIEWERS` |
| `POST /dalila/sources/documents/{document_id}/decision` | `SOURCE_REVIEWERS` |
### Dalila activities
| Route(s) | Access |
|----------|--------|
| `GET /dalila/activities/zone`, `GET /dalila/activities/check`, `GET /dalila/activities/neighbour-check` | `ACTIVITY_READERS` |
| `POST /dalila/activities/rows`, `POST /dalila/activities/rows/edit`, `POST /dalila/activities/rows/reject`, `POST /dalila/activities/zone/confirm` | `ACTIVITY_REVIEWERS` |
Role reach, as ruled:
- `super_admin` reaches no business route (invitations only).
- `dalila_admin` reaches the Dalila sources review (read and decide) and the Dalila activities review
  (read, check, and confirm zone rules); no Rassed route.
- `afi_agent` reads the Dalila activities (zone, check, neighbour-check); no write route anywhere, no
  Rassed route.
- `legal_admin` reads the legal corpus, penalty and execution routes, reads the regulatory watch
  items and is the only validator of their decisions; no tenders/alerts route.
## Ruling on the open points (revised)
1. **`legal_admin` sees legal/penalty/execution routes but not tenders/alerts, and validates the
   regulatory watch.** Confirmed intentional: `legal_admin` is a legal specialist role, not a
   procurement reader; the watch items are legal texts, so reading and deciding them belongs to the
   legal administrator (`WATCH_VALIDATORS`), with the DG and the procurement officer able to read.
2. **`dalila_admin` and `afi_agent` operate on the Dalila side only.** Revised from the first
   version, which said they reached no business route: since then main added the Dalila sources and
   activities routes. `dalila_admin` reviews sources and activities; `afi_agent` reads activities.
   Neither reaches any Rassed route.
3. **`director_general` is in PLANNING (can create reminders and drafts).** Confirmed: the DG must
   be able to trigger synthesis drafts (see PR #172) and schedule reminders.
4. **Audit routes (`/audit/events`) reserved for `director_general` only.** Confirmed.
## Tests
No new tests are needed and no test changes: `test_policy_covers_every_route_exactly` proves every
API route of the app has exactly one `POLICY` entry, and `test_literal_matrix_equals_policy` pins
the full 68-route matrix (including the 19 routes added since #104) against `POLICY`, hand-written
independently of `app.access`. `test_literal_matrix_through_the_app` /
`test_literal_matrix_every_role` verify each row end-to-end through the real app.
Both key tests run on this branch:
```
platform/app/tests/test_access.py::test_policy_covers_every_route_exactly  PASSED
platform/app/tests/test_access.py::test_literal_matrix_equals_policy        PASSED
```
## Done when (issue text)
> The matrix is confirmed or amended by the team, the table and its pinned test agree with the
> decision, and the decision is recorded on this issue.
All three conditions are met: matrix confirmed as it stands on main (68 routes), table and test
unchanged and in agreement, decision recorded here and on the issue.
