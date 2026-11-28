---
name: ship-work
description: Take the committed work an audited plan produced and get it to a green pull request on GitHub - scope and secret gates, local gates, push, open the PR against main, rebase, wait for CI, fix a red check within a strict budget. Merges only when run with --merge. Stops hard on human review comments, semantic conflicts, security or data findings, or scope creep. Use after /implement-plan when asked to ship, land, or open a PR for finished work.
---

# ship-work

Third and last skill in the chain: `/plan-issue` designs, `/implement-plan` builds,
this gets it to a green pull request against `main`. **It does not merge unless you
were given `--merge`.** `main` is the only branch and the repository is public, so
merging is a human decision by default.

## Usage

```
/ship-work                                # infer from the newest issue worktree
/ship-work <worktree>/docs/plans/2026-11-28-issue-42-foo.md
/ship-work <plan> --dry-run               # read-only: report exactly what it would do
/ship-work <plan> --merge                 # also merge once green, then close out
```

Use `--dry-run` the first few times. It performs every read and prints the action
plan without changing anything.

Every GitHub call goes through the `gh` CLI, run from inside the checkout. Every git
command takes `git -C <worktree>`.

## Hard stops

These end the run immediately. Report what happened, what did not, and the one next
action, then stop.

1. **A human left a review comment or requested changes** on the PR. Never resolve
   another person's feedback on your own, even if the fix looks obvious.
2. **A semantic rebase conflict.** Trivial classes are resolved deterministically
   (step 6); anything in real code stops.
3. **Any secret or security finding**, including GitHub push protection firing or a
   secret-shaped string in the diff. Stop loudly, do not retry, do not rewrite
   history to hide it.
4. **Any AFI data in the diff.** The repository is public. A spreadsheet, a
   database dump, a file under `data/` other than the tracked rules, scripts and
   READMEs, or a fixture that carries real names or amounts stops the run.
5. **The diff touches files the plan never named.**
6. Two failed fix attempts on the same red check.
7. Anything that would force-push `main`, push to `main` directly, or merge without
   `--merge`.
8. The image tests from `/dockerize-local` have not passed on the commit being
   shipped.

Being stopped is a success condition for this skill. A clear halt beats a confident
merge of something half-understood.

## What CI checks

One workflow, `tests`, on every pull request and on pushes to `main`. Its `platform`
job installs the package, runs `lint-imports`, then `pytest -rs`. **Both gate.**
Tests that need AFI's data are skipped in CI, so a green run says nothing about
them: say so in the report. There is no CODEOWNERS file and no PR template; do not
request reviewers unless asked, since that notifies a teammate.

Re-read `.github/workflows/` at the start of each run rather than trusting this
section, and report any workflow it does not mention.

## Instructions

### 1. Establish what is being shipped

Read the plan named in the argument, or take the newest plan in an issue worktree
and confirm the inference out loud. You need: the issue number, the units with
their file lists, and the Design review. If the Design review lacks the two Codex
verdicts, the plan was never audited and shipping it is not this skill's call: stop.

```bash
git -C "$WT" status -sb
git -C "$WT" log --oneline origin/main..HEAD
gh pr list --head "$(git -C "$WT" branch --show-current)" --state all --json number,state,url
```

Detect and skip what is already done: an open PR, a merged branch, a commit already
on `main`. Resume from the next unfinished step.

### 2. Gate on scope, secrets and data

**Scope.** Compare the changed files with the union of the plan's file lists:

```bash
git -C "$WT" diff --name-only origin/main...HEAD
git -C "$WT" status --porcelain
```

Files outside the plan stop the run, reported one by one. The plan file itself is
expected. Uncommitted changes stop the run too: `/implement-plan` commits everything
it keeps.

**Secrets.** Scan what is about to leave the machine:

```bash
git -C "$WT" diff origin/main...HEAD -U0 | grep -nE \
  'sk-[A-Za-z0-9]{16,}|sk_live_|rk_live_|AKIA[0-9A-Z]{16}|xox[baprs]-|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
```

One known false positive: the pattern matches this file, where it is written.
Confirm a hit is a real value before treating it as a stop, and never loosen the
pattern to make a hit go away.

**AFI data.**

```bash
git -C "$WT" diff --name-only --diff-filter=A origin/main...HEAD \
  | grep -nEi '\.(xlsx?|docx?|pdf|sql|csv|dump)$|^data/|(^|/)\.env'
```

Review every hit. Allowed: `data/rassed/rules/`, `data/rassed/scripts/`, READMEs,
and synthetic test data that is labelled synthetic. Anything else is hard stop 4.

### 3. Local gates, then the image

Run them yourself rather than trusting that `/implement-plan` did, and report
verbatim output:

```bash
VENV="$HOME/.cache/afi-venvs/$(basename "$WT")"
cd "$WT/platform" && "$VENV/bin/lint-imports" && "$VENV/bin/pytest" -rs
```

Then the image tests. If `/dockerize-local` already passed on exactly this commit in
this conversation, cite that output. Otherwise run `/dockerize-local <worktree>`
now. Docker unavailable is hard stop 8, not a skip.

### 4. Push

`/implement-plan` already committed one commit per unit. Do not squash them.

```bash
git -C "$WT" push -u origin "$(git -C "$WT" branch --show-current)"
```

After every push, and after every later force-push, **verify by content**:

```bash
B="$(git -C "$WT" branch --show-current)"
git -C "$WT" fetch origin "$B" --quiet
git -C "$WT" diff --stat HEAD "origin/$B"    # must be empty
```

If push protection rejects the push, that is hard stop 3.

### 5. Open the PR

```bash
gh pr create --base main --head "$B" --title "<what changed> (#<n>)" --body-file <file>
```

The body, in this order:

- what changed and why, in two or three lines;
- the work units it covers;
- verbatim test evidence: local gates, and the run inside the image, with the skip
  counts and reasons;
- the QA plan from `/implement-plan`, including what was **not** covered;
- the plan path;
- `Closes #<n>` when, once this PR is merged, the issue's whole `Done when` is
  delivered, counting what earlier PRs already merged: the last PR of a series
  says `Closes`, not `Part of`. `Part of #<n>` only when something still remains
  after this PR; name what remains. GitHub closes an issue only for `Closes`,
  `Fixes` or `Resolves` in the body of a PR merged into `main`: `Refs`, `Part of`,
  a number in the title, or a PR into another branch close nothing;
- the attribution line this session's instructions give for pull requests.

Write `@login` only for a real GitHub login you mean to notify; put every other
`@word` in backticks. Put no AFI data in the body.

### 6. Rebase, and keep rebasing

Rebase locally rather than merging `main` into the branch:

```bash
git -C "$WT" fetch origin main --quiet
git -C "$WT" rebase origin/main
git -C "$WT" push --force-with-lease
```

Then verify by content as in step 4. Never force-push while a merge is in flight.

**Resolve deterministically or stop.** Only these may be resolved automatically, and
each gets a line in the final report:

- lockfiles: take theirs and regenerate with the real tool, never hand-merge;
- import ordering and formatter-only churn;
- append-only lists where both sides added a distinct line.

Everything else is a semantic conflict and hard stop 2. With several issues being
built in parallel, a conflict in a shared file (`platform/app/api.py`,
`platform/pyproject.toml`, a `contract.py`, the rule catalogue) is the expected
case, and it is still a stop: two plans changed the same thing.

### 7. Wait for CI, then classify what comes back

```bash
gh pr checks <pr> --watch --interval 30        # run in the background
gh pr view <pr> --json reviewDecision,reviews,comments,mergeable,mergeStateStatus
```

Classify before reacting:

- **Pre-existing on `main`.** Check the same job on `main`'s latest run
  (`gh run list --branch main --workflow tests --limit 1`). If `main` is red too,
  this is not yours: report it and stop.
- **Infrastructure or flake.** One re-run (`gh run rerun <id> --failed`), then stop.
- **A real failure inside the diff.** Hand the failing log
  (`gh run view <id> --log-failed`) and the unit's spec to an `implementer`
  (`subagent_type: "implementer"`, no `model` parameter). **Two attempts total, then
  stop.** After a fix, re-run steps 2 and 3 before pushing.

Check for human activity on every poll. Any review comment or requested change is
hard stop 1, immediately, even mid-fix.

Without `--merge`, **stop here** once the PR is green and mergeable, and report the
PR URL.

### 8. Merge, only with `--merge`

Only when the PR is green, has no unresolved human comment, and is mergeable.

First archive the plan as the last commit of the branch:

```bash
mkdir -p "$WT/docs/plans/completed"
git -C "$WT" mv docs/plans/<plan>.md docs/plans/completed/<plan>.md
# set "Status: Completed" in the file, then
git -C "$WT" commit -am "Archive plan (#<n>)" && git -C "$WT" push
```

Wait for CI on that commit, then:

```bash
gh pr merge <pr> --merge
```

A merge commit matches the existing history on `main`. **Verify by content, not by
the command's word:**

```bash
git -C "$WT" fetch origin main --quiet
git -C "$WT" show origin/main:<a-file-the-change-touched> | grep <a-signature-line>
```

### 9. Close out

- **GitHub.** Comment the PR URL on the issue. After a merge, read the issue's state
  back with `gh issue view <n> --json state`. If it is still open and its whole
  `Done when` is now on `main`, close it yourself, naming the PRs:
  `gh issue close <n> --reason completed --comment "<Done when, met by #a, #b>"`.
  If something remains, comment what remains and leave it open.
- **Kata.** The mirror follows GitHub: when the GitHub issue is closed, close the
  mirrored issue with the PR as evidence:
  `kata close <ref> --done --message "<what changed and how it was verified>" --pr <url> --agent`.
  When the GitHub issue stays open, comment the PR URL and what remains, and leave
  the mirror open.
- **Drift.** Other people's PRs close GitHub issues without touching kata. Before
  picking the next issue, compare each open kata issue's `metadata.github` number
  with `gh issue list --state closed` and close the mirrors that fell behind.
- **Worktree.** After a merge only: `git -C "$ROOT" worktree remove "$WT"` and
  `git -C "$ROOT" branch -d <branch>`. Never `--force`, never `-D`; if either
  refuses, report why and leave it.
- **Final report:** the PR URL, what CI verified and what it skipped, every conflict
  resolved automatically, every fix attempt spent, whether it merged, and what
  remains for a human. If anything stopped the run, lead with that.
