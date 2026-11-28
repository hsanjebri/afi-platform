# Codex audit and red team

The plan is audited and attacked by Codex before anything is built. This file is the
single definition of that step; `/plan-issue` and `/work-issue` both follow it.

## The model is fixed

- Model: **`gpt-6.1-sol`**. Reasoning effort: **`max`**. Sandbox: **read-only**.
- These are requirements, not defaults. Pass them as explicit flags on every
  dispatch; never rely on a lane or on Codex's configured default.
- **Never substitute.** If Codex is not installed, not signed in, rejects the model,
  or times out, stop and report it. Do not fall back to another Codex model, to a
  lower effort, to a Claude subagent, or to reviewing the plan yourself.

## Preconditions

```bash
command -v codex && codex --version && codex login status
RELAY="$(ls "$(git rev-parse --show-toplevel)"/.claude/skills/codex-delegate/scripts/relay.mjs \
            "$HOME"/.claude/skills/codex-delegate/scripts/relay.mjs \
            /mnt/c/Users/*/.claude/skills/codex-delegate/scripts/relay.mjs 2>/dev/null | head -1)"
test -n "$RELAY" || echo "codex-delegate is not installed"
```

`relay.mjs` is the dispatch helper of the `codex-delegate` skill, kept in this repository under
`.claude/skills/codex-delegate/` (a user-level copy is used when that one is absent). If it is
missing, stop and say so.

## Run it with the script

`run-audit.sh`, next to this file, does everything below: it writes both briefs from
the issue (body and comments) and the plan, dispatches both runs in parallel with the
fixed model and effort, checks each `result.json`, and checks that the worktree did
not change.

```bash
bash .claude/skills/plan-issue/run-audit.sh <issue> <worktree> <plan-file> <scratchpad>/audit-<issue>-r<round> [notes-file]
```

Run it as a background Bash call; it takes several minutes. Exit 0 means both runs
are valid and the verdicts are printed; exit 3 means a run is invalid and does not
count; exit 4 means Codex or the relay is unavailable. Exit 3 or 4 stops the run.
Never edit the model or effort in the script. The optional notes file is appended to
both briefs; use it for a scope ruling. The sections below describe what the script
does, for reading and for the rare manual run.

## Two dispatches, in parallel

Codex sees only the brief: no chat history, no memory. Write each brief to a file in
the scratchpad directory, never inside the repository. Run both as background Bash
calls in one message and wait for both.

```bash
node "$RELAY" --brief <brief-file> --cd <worktree> --read-only \
  --model gpt-6.1-sol --effort max --timeout 45m --out-dir <scratchpad>/<run-name>
```

Both briefs carry:

- the absolute plan path inside the worktree, and that the worktree is fresh `main`;
- the issue's `Scope` and `Done when`, pasted in full;
- the project rules from `CLAUDE.md` that the plan touches;
- "Read-only. Change no file. Your final message is the deliverable.";
- "The repository is public. Quote no data values.";
- the report contract below.

**Brief A, audit.** Check the plan against the code. For every file, function,
contract, table, route, test and command the plan names: does it exist, where the
plan says, with the shape the plan assumes? Is every behaviour in `Done when`
covered by a work unit and by a named test that would fail without it? Are the
`Depends on` edges and file lists complete, so that the dispatch waves are safe to
run in parallel? Is any unit too large for one context window?

**Brief B, red team.** Assume the plan is wrong and find the flaw. How does it break
a project rule: a number produced by a model, a decision taken without a person, a
confidential or personal value reaching an outside model, a cross-module import
outside `contract.py`, a legal statement without its article and version? Which
input, state or ordering makes it fail: threshold boundaries, the same import run
twice, a stub module assumed to be real, two units in one wave touching the same
file or the same table? What would a hostile user or a planted document make it do?
What is missing that the plan does not know is missing?

**Report contract, both briefs:**

1. `VERDICT:` `SOUND`, `SOUND WITH FIXES` or `DO NOT IMPLEMENT`, and one line of why.
2. Findings as a flat list. Each: severity (`blocker`, `major`, `minor`), the claim
   or gap in a few words, the `path:line` checked, and what is actually true.
3. What could not be checked, and why.

No redesign: say what is true and stop. A short list of real findings beats a long
list padded with preferences.

## Read the result, do not trust the summary line

For each run, read `<out-dir>/result.json`:

- `status` must be `completed` and `exitCode` 0; `timeout` or `codex_unavailable` is
  a stop.
- `model` must be `gpt-6.1-sol`, `effort` must be `max` and `sandbox` must be
  `read-only`. Anything else is a stop: the run does not count as the audit.
- `touchedFiles` is the tree's `git status --porcelain` after the run, so it also
  lists files that were already modified. Record `git -C <worktree> status
  --porcelain` **before** dispatching and compare: any difference means a read-only
  run changed a file, which is a stop.
- `finalMessage` is the report.

## After the audit

**At most two audit rounds per issue.** This is a hard cap set by the project owner: a
round is one audit run plus one red-team run. An amendment to a plan that was already
audited counts against the same cap.

Send both reports, verbatim, to the `issue-planner` that wrote the plan
(`SendMessage` to that agent, never a new planner). It judges each finding, fixes
the plan, records the Design review section and commits.

- **Round 1.** If neither verdict is `DO NOT IMPLEMENT`, the planner applies the
  fixes and the build starts: no second round. If either verdict is
  `DO NOT IMPLEMENT`, the planner reworks the plan and round 2 runs on it.
- **Round 2 is the last.** Whatever it returns, no third round runs.
  - No `blocker` finding: the planner applies the remaining fixes and the build
    starts.
  - A `blocker` finding: the decision-maker (the human, or the dispatching session
    when the human has delegated decisions for the run) rules on each one: order a
    specific fix, change the scope, move part of it to another issue, accept a stated
    risk, or park the issue. The ruling is recorded as a comment on the GitHub issue.
    If the ruling is a fix, the planner applies it and the build starts; the spec
    audit, the unit tests named for the fixed guarantee, and the image tests are what
    verify it. If the blocker cannot be resolved by a ruling, the issue is parked.
- To spend the two rounds well: rule on scope **before** planning (see
  `/work-issue`), state guarantees as rules with a named test each, and put every
  ruling and everything outside the plan by design into the notes file, so a round is
  not spent rediscovering it.

Tell Codex in both briefs what is outside the plan by design, so it is not reported
as a gap: the test environment (provided by the dispatching session, outside the
worktree), AFI's data files (never in the repository), and any scope the issue's
comments have moved to another issue. In round 2, say that it is the final round and
that `blocker` is reserved for something that makes the plan unsafe or wrong to build
as scoped.
