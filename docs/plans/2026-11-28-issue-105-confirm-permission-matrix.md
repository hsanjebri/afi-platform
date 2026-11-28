# Confirm the permission matrix: which role reaches which route

- **Issue:** #105
- **Status:** Completed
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

## Decision

**The matrix is confirmed as shipped.** No correction to any role or route. The table in
`platform/app/access.py` and its literal copy in `platform/app/tests/test_access.py`
(`LITERAL_MATRIX`) match the decision and require no edit.

## Matrix (confirmed)

Groups:

| Name | Roles |
|------|-------|
| `READ_TENDERS` | `procurement_officer`, `committee_secretariat`, `evaluation_member`, `technical`, `finance`, `director_general` |
| `PLANNING` | `procurement_officer`, `committee_secretariat`, `director_general` |

Route decisions confirmed by the team:

| Route(s) | Access |
|----------|--------|
| `GET /`, `GET /health`, `GET /health/{module}`, `GET /ready` | `PUBLIC` |
| `POST /auth/login`, `POST /auth/invitations/accept` | `PUBLIC` |
| `GET /auth/me`, `POST /auth/logout` | `ANY_SESSION` |
| `POST /admin/invitations` | `{super_admin}` |
| `GET /tenders`, `GET /alerts`, `GET /tenders/{n}/alerts`, `GET /alerts/stored`, `GET /alerts/{alert_id}/history`, `GET /lots/{lot_id}/events` | `READ_TENDERS` |
| `POST /lots/{lot_id}/events` | `{procurement_officer, committee_secretariat}` |
| `POST /alerts/{alert_id}/acknowledge` | `{procurement_officer, director_general}` |
| `PUT /tenders/{n}/location` | `{procurement_officer}` |
| `GET /tenders/{n}/location/history`, `GET /plan/matching`, `GET /tenders/{n}/plan-link/history` | `READ_TENDERS` |
| `PUT /tenders/{n}/plan-link` | `{procurement_officer}` |
| `GET /tenders/{n}/risk`, `POST /or/schedule`, `POST /or/what-if`, `GET /or/backtest`, `GET /tenders/{n}/save`, `GET /or/save` | `PLANNING` |
| `GET /rules/penalty` | `READ_TENDERS` ∪ `{legal_admin}` |
| `GET /audit/events`, `GET /audit/events/{event_id}` | `{director_general}` |
| `GET /drafts`, `GET /drafts/{draft_id}`, `GET /drafts/{draft_id}/document` | `READ_TENDERS` |
| `POST /drafts/reminders`, `POST /drafts/opening-checklists`, `POST /drafts/opening-minutes`, `POST /drafts/{draft_id}/edit` | `PLANNING` |
| `POST /drafts/{draft_id}/validate`, `POST /drafts/{draft_id}/discard` | `{procurement_officer, director_general}` |
| `GET /execution/penalties`, `GET /execution/exposure` | `READ_TENDERS` ∪ `{legal_admin}` |
| `GET /execution/contracts/{ref}/deliveries` | `READ_TENDERS` |
| `POST /execution/contracts/{ref}/deliveries` | `{procurement_officer, technical}` |
| `POST /execution/contracts/{ref}/penalty-letter` | `PLANNING` |
| `GET /legal/texts`, `GET /legal/texts/{text_id}/articles/{article}`, `GET /legal/search` | `READ_TENDERS` ∪ `{legal_admin}` |
| `GET /dashboard/rassed`, `POST /assistant/briefing` | `READ_TENDERS` |

Roles with no business route access: `super_admin` (invitations only), `dalila_admin`, `afi_agent`.

## Ruling on the four open points

The team was asked to rule on four points raised during the matrix review:

1. **`legal_admin` sees legal/penalty/execution routes but not tenders/alerts.** Confirmed intentional:
   `legal_admin` is a legal specialist role, not a procurement reader.
2. **`dalila_admin` and `afi_agent` have no business route access.** Confirmed: these roles operate
   on the Dalila and integration layers respectively, not on Rassed procurement data.
3. **`director_general` is in PLANNING (can create reminders and drafts).** Confirmed: the DG must
   be able to trigger synthesis drafts (see PR #172) and schedule reminders.
4. **Audit routes (`/audit/events`) reserved for `director_general` only.** Confirmed.

## Tests

No new tests are needed: `test_literal_matrix_equals_policy` already pins every entry of the
confirmed matrix against `POLICY`, and `test_literal_matrix_through_the_app` / `test_literal_matrix_every_role`
verify each row end-to-end through the real app. Both pass on the current main.

The two key tests run on this branch:

```
platform/app/tests/test_access.py::test_policy_covers_every_route_exactly  PASSED
platform/app/tests/test_access.py::test_literal_matrix_equals_policy        PASSED
```

## Done when (issue text)

> The matrix is confirmed or amended by the team, the table and its pinned test agree with the
> decision, and the decision is recorded on this issue.

All three conditions are met: matrix confirmed, table and test unchanged and in agreement,
decision recorded here and on the issue.
