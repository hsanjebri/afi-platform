# <Title>

- **Issue:** #<n>
- **Status:** Draft | Approved | In Progress | Completed
- **Kind / product:** foundations | ops | features · platform | dalila | rassed
- **Modules touched:** `platform/modules/<name>`, `web/`, ...
- **Plan item:** <id from docs/PLAN.md, if any>
- **Date:** YYYY-MM-DD

## Context

Why this is being done: the problem or need, what prompted it, and the intended
outcome. Two or three paragraphs, no more. Someone picking this up in three weeks
should understand the motivation without opening the issue.

The repository is public: describe data by its shape, never by its content.

## Current state

What the code does today, with evidence. Every claim gets a `path:line` so the
plan can be dry-run reviewed and so the implementer can jump straight there.

- `platform/modules/proc_contracts/service.py:112`: the alert list is computed on
  each call and never stored, which is why no status survives between two runs.
- `platform/modules/insights/service.py:8`: the function raises
  `NotImplementedError`; only the contract exists.

**What does not exist** (from exploration, and the section that keeps the
plan from being built on an assumption):

- There is no alerts table; `list_alerts` returns computed objects only.
- The `identity` contract exists but its service is a stub, so no route can check a
  role yet.

## Approach

The chosen design, stated plainly. One approach, not a survey. If a leading
alternative was rejected, one line on why, enough to stop the question being
re-litigated, not a comparison essay.

## Work units

Each unit is dispatched to a single implementation agent that has not seen the
planning conversation. It must be independently executable from what is written
here. Sized to one context window: if it needs reading more than ~15 files or
touching more than ~5, split it.

### U1: <name>

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** none
- **Files:** `contract.py`, `service.py`, `adapters/sql.py`,
  `tests/test_alerts.py`. Exhaustive: the implementer may touch nothing else, and
  no other unit in the same wave may list any of these.
- **Change:** what to do, specifically enough that there is nothing to invent.
  Name the function, the field, the return shape.
- **Tests:** `modules/proc_contracts/tests/test_alerts.py::test_alert_keeps_status_between_runs`,
  fails before, passes after. Assert the behaviour the Context section describes,
  not the shape of the implementation. Include the boundary cases.
- **Done when:** `cd platform && pytest modules/proc_contracts -rs` is green.

### U2: <name>

- **Module:** `web/`
- **Depends on:** U1 (needs the new field on the response)
- ...

## Dispatch waves

Derived from the units above. `/implement-plan` runs every unit of a wave at the
same time in one worktree, then runs the gates before the next wave. No two units in
a wave may share a file, and every dependency of a unit sits in an earlier wave.

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U3 | No dependency; different modules, no shared file |
| 2 | U2, U4 | U2 needs U1's contract, U4 needs U3's table; no shared file |

## Test strategy

How the three points of truth line up: this plan, the tests, the code. Name the
commands that will be run and what a pass actually proves. Say which tests need
AFI's data files and are therefore skipped in CI, and what covers that gap. Call
out anything that cannot be covered deterministically and will need manual or
browser QA instead.

## Edge cases

The 90% happy path is covered by the work units above. These are the cases that
break naive implementations:

- Empty or first-run state, exactly one item, and past whatever cap exists.
- A value exactly on a threshold (article 50 bounds, the 5% penalty cap, day 0 of a
  deadline).
- A rule whose status is `to_confirm` or `inactive`.
- A lot with missing or out-of-order step dates.
- The same import run twice.

## Project rules

How the change respects each rule in `CLAUDE.md` that it touches. Say "not touched"
only after checking.

- **Numbers from code.** Deadlines, penalties, thresholds and risk scores are
  computed, never written by a model.
- **Humans decide.** Nothing is awarded, approved, signed, notified or paid without
  explicit confirmation.
- **Data protection.** Confidential and personal data never reach an outside model;
  every model call goes through `inference` by task name.
- **Citations.** Every legal statement carries its article and version, labelled
  legal, contractual, internal or recommendation.
- **Languages.** User-facing text in French and Arabic, right to left for Arabic.

## Interaction surface

What else touches what this change touches. Name it here at plan time, because it
is cheaper to design for than to discover during QA, and `/implement-plan` will
derive this list from the diff anyway. From exploration, with `path:line`:

- **Other consumers** of every contract function, model, route, event or table
  being changed.
- **Module boundaries.** Which contracts the change crosses, and that `lint-imports`
  still passes. A new cross-module import outside `contract.py` fails the build.
- **Schema.** Any table or column added or changed, and its migration.
- **Roles.** Which roles may see or do this, and what a role without access gets.
- **Events and jobs.** Does an event, the daily job or a second process affect it?
- **Screens.** Which existing screen the change appears on, in both languages, and
  whether it still fits at a narrow width.

Say "none" only after checking, and say what you checked.

## Risks and open questions

- **BLOCKING**: <question that must be answered before code is written>.
  `/implement-plan` will refuse to run while this is unresolved.
- Non-blocking: <thing to decide during or after the build>, with the assumption
  being proceeded on if unanswered.
- Open blocker issues: <#n still open, and the contract this plan assumes from it>.

## Verification

How to prove this works end to end, not just that the unit tests pass:

1. Quality gates, from `platform/`: `lint-imports` and `pytest -rs`. Add the web
   build and tests when `web/` is touched.
2. The real user path: what to click, run or curl, in what order, and what should
   be seen. `docker compose up` starts the stack locally.
3. What would indicate a regression after merge.

## Out of scope

What was deliberately left out, so the reviewer knows it was a decision rather
than an oversight. Anything worth doing later gets its own follow-up issue.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort
`max`), before anything is built.

- **Audit verdict:** SOUND | SOUND WITH FIXES | DO NOT IMPLEMENT
- **Red team verdict:** SOUND | SOUND WITH FIXES | DO NOT IMPLEMENT
- **Raised and fixed:** <what was wrong, and what the plan now says instead>
- **Raised and rejected:** <finding, and the reason it does not apply>
- **Could not be checked:** <anything Codex could not verify>
