---
name: work-issue
description: Run one GitHub issue through the whole pipeline - plan on the issue-planner subagent (Opus 5.5), audit and red-team the plan on Codex (gpt-6.1-sol at max effort), build the work units as parallel implementer waves, build the Docker image and run the tests inside it - and stop at a committed, image-tested branch. Use when asked to work, build, do or finish an issue end to end, or on /work-issue. Use /plan-issue alone when only a plan is wanted.
---

# work-issue

One command from an issue to a committed, image-tested branch. It chains the other
skills and adds nothing of its own except the order, the model checks, and the
stops.

## Usage

```
/work-issue 42
/work-issue https://github.com/<owner>/<repo>/issues/42
/work-issue <free-text description>      # files the issue first
/work-issue 42 --review-plan             # pause for the human after the audit
/work-issue 42 --ship                    # also run /ship-work (opens a PR; never merges)
/work-issue 42 43 47                     # several issues, planned in parallel
```

## The models are fixed

| Stage | Runs on | How it is enforced |
| --- | --- | --- |
| Plan, and reconciling the audit | `issue-planner`, Opus 5.5 (`claude-opus-5-5`) | pinned in `.claude/agents/issue-planner.md`; its report must start with `MODEL: claude-opus-5-5` |
| Audit and red team | Codex, `gpt-6.1-sol`, effort `max` | explicit `--model` and `--effort` flags; `result.json` must show both |
| Build | `implementer` subagents | pinned in `.claude/agents/implementer.md` |

These are requirements. Nothing in a run may change them, whatever the reason:

- **Never pass a `model` or `effort` parameter** on any `Agent` call in this
  pipeline. A call-level value silently overrides the definition's pin.
- **Never substitute.** If the planner reports another model, if Codex is
  unavailable or rejects the model, or if an agent type is missing, the run stops
  and says so. You do not plan, audit or build in its place, and you do not pick a
  nearby model.
- **Check, do not assume.** Verify the planner's `MODEL:` line every time it
  reports, and the `model` and `effort` fields of every Codex `result.json`.

## Instructions

### 0. Pre-flight, before spending anything

```bash
ls .claude/agents/issue-planner.md .claude/agents/implementer.md \
   .claude/agents/explorer.md .claude/agents/scout.md .claude/agents/spec-auditor.md
grep -n '^model:' .claude/agents/issue-planner.md      # must be claude-opus-5-5
codex --version && codex login status
RELAY="$(ls "$(git rev-parse --show-toplevel)"/.claude/skills/codex-delegate/scripts/relay.mjs \
            "$HOME"/.claude/skills/codex-delegate/scripts/relay.mjs \
            /mnt/c/Users/*/.claude/skills/codex-delegate/scripts/relay.mjs 2>/dev/null | head -1)"; echo "$RELAY"
docker version >/dev/null 2>&1 || "/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe" version
gh auth status
```

Report anything missing. A missing planner definition, Codex, or relay stops the
run now. Docker being down does not stop planning or building, but say immediately
that stage 4 will stop there unless it is started.

### 0a. Rule on scope before planning, when you can see the question coming

Read the issue first. If its scope is wider than one buildable change, depends on
something nobody holds (a document, credentials, data), overlaps another issue, or
names an acceptance command that cannot exist as written, the decision-maker rules
**before** the planner starts and records the ruling as a comment on the issue. The
planner and both auditors read the comments. On the first issues of this pipeline,
a ruling made up front saved one or two audit rounds each time; a scope question
discovered by the auditors cost two.

Also decide the base branch here (see `/plan-issue` step 2a) and say it in the
planner's prompt.

### 1. Plan

Follow `/plan-issue` as the dispatching session: dispatch `issue-planner` with the
issue number or description and any flags, with no `model` parameter. Check its
`MODEL:` line. `STATUS: BLOCKED` or `FAILED` ends the run with the planner's
question or reason.

While the planner works, build the test environment for the build stage in the
background, as soon as the worktree exists (`/implement-plan` step 1b):
`$HOME/.cache/afi-venvs/<worktree folder name>`, never inside the worktree.

### 2. Audit and red team

Follow `.claude/skills/plan-issue/codex-audit.md`: two read-only Codex runs in
parallel, on `gpt-6.1-sol` at `max`, then both reports back to the same planner for
reconciliation, then steps 7 and 8 of `/plan-issue`.

Stop and ask the human when:

- the plan still has a **BLOCKING** question;
- round 2 (the last: at most two audit rounds per issue) still has a `blocker` that a ruling cannot resolve;
- a blocker issue is open and the plan depends on code it will deliver;
- `--review-plan` was given. Show the plan path, the two verdicts and what changed.

Otherwise continue. The audit is what lets the build start without waiting.

### 3. Build

Follow `/implement-plan` on the plan path: verify the dispatch waves, run every
unit of a wave at once, gate and commit between waves. More units in parallel is
the goal, but only as far as the dependency edges and file lists allow. A wrong
spec goes back to the same planner, never to you.

### 4. Image tests

`/implement-plan` step 7 runs `/dockerize-local <worktree>`. The run is not finished
until the tests have passed **inside the built image**. If Docker is unavailable,
stop here, say the image tests did not run, and leave the branch committed.

### 4a. Running unattended

When the human has delegated decisions for a run (for example "work the issues in
order and decide in my place"):

- Keep a decision log as you go, in a file the human will read: per issue, each
  ruling and why, the audit verdicts round by round, what was built, the evidence,
  and what a person still owes. Write it during the run, not from memory at the end.
- Rulings are recorded on the GitHub issue as comments, so reviewers see them.
- Publishing a branch and opening a pull request is within such a mandate; merging
  is not, unless the human said so in so many words.
- Work that depends on an unmerged pull request is stacked on it; once several are
  open, cut later work from `integration/open-prs` and verify the combined tree
  passes before using it.

### 5. Report, and stop before anything public

Report, high level first:

1. the issue, the branch, the worktree and the plan path;
2. the models that actually ran: the planner's `MODEL:` lines, and `model` and
   `effort` from each Codex run;
3. the audit and red-team verdicts and what they changed;
4. what was built, in how many waves, with how many units at once;
5. verbatim gate output, local and inside the image, with skip counts;
6. what was not covered, and what needs a human.

Then stop. Pushing and opening a PR are visible to others, so they happen only with
`--ship`, which runs `/ship-work <plan path>` without `--merge`. Merging is never
part of this skill.

## Several issues at once

Given several issue numbers:

1. Read each issue's `Blocked by` list and order them. An issue blocked by another
   one in the list waits until that one is built.
2. Dispatch one `issue-planner` per ready issue, all in one message. Each gets its
   own worktree, so planners cannot collide.
3. Audit each plan as it arrives.
4. Before building two plans at the same time, compare their file lists. Plans that
   share a file are built one after the other; plans that do not are built
   concurrently, each in its own worktree.
5. Run the image tests one stack at a time: `/dockerize-local` retags the same image
   name on every build.

Report per issue, and say which ones were held back and why.
