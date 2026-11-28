---
name: implement-plan
description: Build an audited plan from docs/plans/ by running its work units as parallel waves of implementer subagents in one worktree, respecting the plan's dependency edges and file lists, then run the quality gates, audit the tests against the spec, derive the blast radius, test the built Docker image with /dockerize-local, and commit. Ends by recommending /ship-work; it never pushes, opens a PR, or merges. Use after a plan has passed its Codex audit, or on /implement-plan. Pairs with /plan-issue, which produces the plan. Do NOT use to design, to plan, or to root-cause a bug.
---

# implement-plan

Executes an audited plan as fast as the plan's dependencies allow. The design is
settled before this skill runs; this skill dispatches, checks and commits.

## Usage

```
/implement-plan                                       # newest unarchived plan
/implement-plan <worktree>/docs/plans/2026-11-28-issue-42-foo.md
/implement-plan <plan> --units U2,U3                   # resume a partial build
/implement-plan <plan> --serial                        # one unit at a time
```

## Who does what

| Work | Who |
| --- | --- |
| Every work unit | one `implementer` subagent per unit (`subagent_type: "implementer"`) |
| Test audit against the spec | one `spec-auditor` |
| Blast radius lookup | one `scout` |
| Any change to the plan itself | the `issue-planner` that wrote it (Opus 5.5), never you |
| Dispatch, gates, commits, judgement on reports | you |

- **Never pass a `model` or `effort` parameter** when dispatching any of these. Each
  definition in `.claude/agents/` pins its own, and a call-level value overrides it.
- **Do not implement units yourself**, and do not redesign. If a report says the
  spec is wrong, the plan goes back to the planner (step 3).
- If an agent type is not found, stop and say so. Never substitute another agent.

## Instructions

### 1. Pre-flight

Read the plan file **in full**: it is the source of truth for everything below.

With no argument, look in the issue worktrees first, since `/plan-issue` commits the
plan there:

```bash
ROOT="$(git rev-parse --show-toplevel)"
ls -t "$(dirname "$ROOT")/$(basename "$ROOT")-wt"/issue-*/docs/plans/*.md 2>/dev/null
ls -t "$ROOT"/docs/plans/*.md 2>/dev/null
```

Take the newest that is not in `completed/`, and confirm the choice with the human
before building it, unless `/work-issue` handed you the path.

Stop before doing anything else if:

- an open question is marked **BLOCKING** and unresolved: ask it and wait;
- the **Design review** section is missing or lacks the two Codex verdicts, meaning
  the plan was never audited. Say so and offer `/plan-issue` instead;
- either verdict in it is `DO NOT IMPLEMENT`;
- the **Dispatch waves** section is missing;
- the plan's `Status` is `Completed`.

### 1a. The worktree

`/plan-issue` cut a worktree named `issue-<n>-<slug>` from fresh `main`. Find it
before creating anything:

```bash
git -C "$ROOT" worktree list | grep "issue-<n>-"
```

Work there. Only create one if none exists, in the same form as `/plan-issue` step
2b (`--no-track` is mandatory). Then bring it up to date **before dispatching
anything**:

```bash
git -C "$WT" status -sb                       # must be clean apart from the plan
git -C "$WT" fetch origin --quiet && git -C "$WT" rebase origin/main
git -C "$WT" rev-list --count HEAD..origin/main   # must be 0
```

Uncommitted work you did not make is a stop-and-ask. A rebase conflict here is a
stop: the plan was written against code that has since changed, and the planner
needs to see it.

### 1b. One shared Python environment for the worktree

Implementers need to run tests, and they must not each install packages. Build one
environment once, before the first wave, **outside the worktree**:

```bash
VENV="$HOME/.cache/afi-venvs/$(basename "$WT")"
test -x "$VENV/bin/pytest" || { python3.12 -m venv "$VENV" && "$VENV/bin/pip" install -q -e "$WT/platform[dev]"; }
cd "$WT/platform" && "$VENV/bin/lint-imports" && "$VENV/bin/pytest" -rs   # baseline, before any change (no extra -q: the project already sets it, and two hide the totals)
```

Keep it on the Linux filesystem: the same install inside a worktree on a Windows
drive (`/mnt/c/...`) took over ten minutes instead of forty seconds. `/work-issue`
builds it while the planner works, so it may already exist. If a unit adds a
dependency to `pyproject.toml`, re-run the install yourself **between waves**, never
during one. The environment is yours to provide: it is never a work unit.

Files ignored by git are absent from the worktree: `.env` and AFI's data under
`data/`. Tests marked `afi_data` or `integration` are skipped there. That is
expected; step 7 covers the integration tests in Docker. Never copy AFI data into
the worktree.

### 1c. Throwaway services, so integration tests run during the build

Tests marked `integration` need PostgreSQL and tests marked `redis` need Redis.
Without them every such test is skipped until the image stage, and implementers
build blind. Start disposable containers once, holding nothing of value, and give
their URLs to every implementer:

```bash
D=docker   # on WSL without integration: "/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe"
"$D" build -q -t afi-dev-pg-img "$WT/docker/postgres" && \
"$D" run -d --name afi-dev-pg -e POSTGRES_USER=afi -e POSTGRES_PASSWORD=afi_local -e POSTGRES_DB=afi -p 5460:5432 afi-dev-pg-img
"$D" run -d --name afi-dev-redis -p 6390:6379 redis:7-alpine
# DATABASE_URL=postgresql+psycopg://afi:afi_local@localhost:5460/afi   REDIS_URL=redis://localhost:6390/0
```

Reuse them if they are already running. Never point these URLs at a database or a
Redis that holds real data. Tests must still go through `kernel.testing`: temporary
databases guarded by identity, and a unique stream per Redis test. No FLUSHDB, no
FLUSHALL, no destructive statement against the configured database.

### 1d. The base branch is not always `main`

A plan's header may say the branch is stacked on another branch (an open pull
request, or `integration/open-prs`). Then every `origin/main` in this skill means
that base: the rebase in 1a, the diffs given to the spec auditor and the scout, and
the scope check. Rebase onto the base, never onto `main`.

### 2. Check the waves before trusting them

The plan's **Dispatch waves** table says what runs together. Verify it yourself from
the units, because one wrong row means two agents editing the same file:

1. Build the dependency graph from every unit's **Depends on**. A cycle is a stop.
2. A unit may run only when all its dependencies are built **and** passed the gates.
3. Within a wave, compare the **Files** lists pairwise. Any shared file moves the
   later unit to the next wave.
4. Treat these as shared even when a plan forgot to list them: `platform/pyproject.toml`,
   `platform/app/api.py`, `platform/app/worker.py`, a module's `contract.py`,
   `data/rassed/rules/*.yaml`, migration folders, `docker-compose.yml`, `web/package.json`
   and lockfiles. Two units that both need one of these never share a wave.

Report the waves you will run, and any difference from the plan's table, before
dispatching. With `--serial`, every unit is its own wave.

### 2a. Dispatch a wave: every unit at once

Send **one message with one `Agent` call per unit of the wave**, so they run
concurrently. Do not hold units back to be cautious; the checks above are what make
it safe.

Write the rules common to every unit of the plan **once**, in a file in the
scratchpad (worktree path, plan path and the line ranges of the shared sections,
environment path, service URLs, the concurrency rules below, the house rules, the
report format), and have each prompt start by telling the implementer to read it.
Each prompt then only adds the unit's line range, its exhaustive file list, which
other units are being built at that moment, and the commands to run. Ask the
planner for the line ranges of each unit's section in its report.

Each `implementer` prompt must be self-contained, because the agent has not seen
the planning conversation and will not see the other units' reports:

- the unit's **spec verbatim** from the plan, including its tests and "done when";
- the plan's Context and the project rules it lists, in a few lines;
- the **absolute worktree path**, and that every path and command is relative to it;
- the **exact file list**, and these concurrency rules, stated plainly:
  - other agents are editing this same directory right now;
  - touch only the listed files; if another file needs a change, stop and report it;
  - no git command that changes state: no `add`, `commit`, `stash`, `checkout`,
    `restore`, `reset`, `clean`. Read-only git is fine, with `git -C <worktree>`;
  - install nothing, and do not edit `pyproject.toml` unless it is in the file list;
  - run only this unit's tests, with the shared environment:
    `cd <worktree>/platform && <VENV>/bin/pytest <the unit's test paths> -rs`
    (give the absolute `VENV` path);
  - no formatter or linter fix across the tree, only on the listed files;
  - start no server and bind no port;
- what already exists from earlier waves that this unit builds on, with paths;
- house rules: code and identifiers in English, user-facing text in French and
  Arabic, no issue number in code or comments, every rule and calculation tested at
  its boundaries, results from thin data labelled "simulé", no AFI data in tests.

### 2b. After each wave, before the next

Do all of this yourself, in order:

1. **Scope.** `git -C "$WT" status --porcelain`, compared with the union of the
   wave's file lists. A file outside them means an implementer left its lane: stop,
   name the file and the unit, and ask. Do not quietly keep or revert it.
   `bash .claude/skills/implement-plan/gate.sh "$WT"` runs steps 1 and 2 and prints
   the files changed, the import contracts, the skip reasons and the totals.
2. **Module boundaries and tests**, verbatim output:

   ```bash
   cd "$WT/platform" && "$VENV/bin/lint-imports" && "$VENV/bin/pytest" -rs
   ```

   Add the web build and tests when `web/` was touched. Baseline a failure against
   untouched `main` before blaming the wave.
3. **Fix inside the unit.** A failure that belongs to one unit goes back to an
   `implementer` with the output and that unit's spec. Two attempts per unit, then
   stop. A failure that only appears when two units meet is a plan problem: step 3.
4. **Commit the wave**, one commit per unit, so the next wave builds on committed
   work and the history shows the units:

   ```bash
   git -C "$WT" add <the unit's explicit paths>
   git -C "$WT" commit -m "<what the unit changed> (#<n>)"
   ```

   Stage **explicit paths**, never `git add -A` or `git add .`. End each commit
   message with the attribution lines this session's instructions give. Never write
   `Fixes` or `Closes` in a commit subject.

Then dispatch the next wave. Committing is local and reversible, so do not ask for
approval to do it.

### 3. A wrong spec goes back to the planner

Read each report as it comes back. Trust a quoted passing test; do not re-read every
changed file to double-check it.

When a report says the spec is wrong, a contract does not exist, a stub was assumed
to be real, or the change does not fit: **stop the units that depend on it** and let
the unaffected units of the wave finish. Then send the finding to the
`issue-planner` that wrote the plan (`SendMessage`, never a new planner, never a
`model` parameter) and check its `MODEL: claude-opus-5-5` line. It amends the plan
and its Design review, and re-derives the waves. If no planner is reachable, ask the
human. Do not amend the design yourself, and do not let an implementer improvise
around it.

### 4. Audit the tests against the spec

Green tests and an implemented spec are two different claims. Dispatch one
`spec-auditor` with the plan's behaviour list, the test files, and:

```bash
git -C "$WT" diff origin/main...HEAD
```

For each behaviour it answers: is it implemented, and **would a test fail if it were
removed?** Act on the verdict:

- `MISSING` or `PARTIAL`, inside the plan's scope: back to an `implementer` with the
  specific behaviour and the missing test.
- **Code that departs from the spec** (the plan says one thing, the implementation
  does another): back to an `implementer` to conform. That is not a plan change. A
  finding that the spec itself is wrong goes to the planner (step 3).
- `TAUTOLOGICAL`: the test is rewritten to assert the rule the spec stated.
- `UNVERIFIABLE`: it goes into the QA plan's "needs a human" section with the reason.
- **Behaviours the spec never asked for**: surface them. Unrequested scope is the
  human's call, and `/ship-work` stops on it anyway.

Do not skip this because the tests are green. Green is its input.

### 5. Derive the blast radius

Dispatch one `scout` with `git -C "$WT" diff --stat origin/main...HEAD` and ask, for
every contract function, model, route, event, table and rule the diff touched, for
**every other consumer** with `path:line`. Anything on that list the tests do not
cover gets exercised in step 7.

Then check the change against the failure classes this project cares about:

- **A number written by a model.** Deadlines, penalties, thresholds, risk scores and
  chart headings come from code. Find any path where generated text could carry one.
- **A decision without a person.** Anything that awards, approves, signs, notifies
  or pays must wait for explicit confirmation.
- **Data leaving.** Confidential or personal values reaching `inference`, a log, an
  error message, a test fixture, or a commit. The repository is public.
- **Module boundaries.** A new import that bypasses `contract.py`.
- **Stubs.** Code that calls a module whose service still raises
  `NotImplementedError`.
- **Thresholds and thin data.** Values exactly on a bound; a step with fewer than
  five cases; a lot with missing or out-of-order dates.
- **Twice.** The same import or the same event applied twice.
- **Roles and languages.** A role without access; Arabic right to left.

### 6. Browser QA, when `web/` changed

Run `/browser-verify` against the stack from step 7 and capture screenshots named
`qa-issue-<n>-NN-<what>.png` in the scratchpad, never in the repository. Assert what
a click cannot: the element is visible, the page does not scroll sideways, the state
after the interaction is what the plan promised, and the neighbours the scout listed
still work. Anything found here that a test could have caught becomes a test.

### 7. Test the built image

Run `/dockerize-local <worktree>` and follow it to the end. It builds the image from
the worktree's committed code, starts the stack, runs `lint-imports` and the full
test suite **inside the image** with PostgreSQL and Redis available, and smoke-tests
the API. Report its output verbatim.

If Docker is not available, that is a stop, not a skip: say that the image tests did
not run. Never report them as passed, and never substitute the local test run for
them.

A failure here goes back through step 2b's fix rule, then the image is rebuilt and
the tests run again.

The image tests must cover the **final** commit. If anything was committed after the
image run started (a fix from the spec audit, an added test), run them again.

### 8. Write the QA plan

1. **Verified here**, with the evidence: what was run, and the result.
2. **Needs a human**, and why it could not be reached: tests skipped without AFI's
   data, a service with no local credentials, a job that has not fired.
3. **Interaction cases from the blast radius**, named individually.
4. **The edge cases from the plan**, plus any the QA pass added.

State plainly what was **not** covered.

### 9. Report and hand off

Report, high level first:

1. What was built, per unit and per wave, and how many units ran concurrently.
2. Verbatim gate output: local, and inside the image.
3. The spec audit verdict and what was done about it.
4. The QA plan.
5. **Anything not implemented, and precisely why.**

**Never push. Never open or update a PR, never merge, never archive the plan, never
close the issue.** Everything past the commit belongs to `/ship-work`.

End every run with the next command, with the plan path filled in:

> Implementation is committed on `<branch>` in `<worktree>` and the image tests
> passed. Nothing has been pushed. Run `/ship-work <plan path>` to open the PR.

Say it even when the run stopped early, adjusted for what is actually left. Comment
the same summary on the kata issue; leave it open.
