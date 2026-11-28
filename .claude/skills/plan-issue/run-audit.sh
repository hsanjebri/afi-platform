#!/usr/bin/env bash
# Codex audit and red team of a plan, as defined in codex-audit.md.
# Model and effort are fixed here on purpose: gpt-6.1-sol, max, read-only. Do not parameterise them.
#
# Usage: run-audit.sh <issue-number> <worktree> <plan-file> <out-dir> [notes-file]
#   notes-file: optional text appended to both briefs (scope rulings, what is outside the plan).
# Exit: 0 both runs valid (read the verdicts), 3 a run is invalid (wrong model, failed, or tree changed),
#       4 Codex or the relay is unavailable.
set -u
N="$1"; WT="$2"; PLAN="$3"; OUT="$4"; NOTES="${5:-}"
MODEL="gpt-6.1-sol"; EFFORT="max"

RELAY="$(ls "$(cd "$(dirname "$0")/.." && pwd)"/codex-delegate/scripts/relay.mjs \
            "$HOME"/.claude/skills/codex-delegate/scripts/relay.mjs \
            /mnt/c/Users/*/.claude/skills/codex-delegate/scripts/relay.mjs 2>/dev/null | head -1)"
command -v codex >/dev/null && [ -n "$RELAY" ] || { echo "UNAVAILABLE: codex or codex-delegate relay not found"; exit 4; }
mkdir -p "$OUT"
VENV="$HOME/.cache/afi-venvs/$(basename "$WT")"

ISSUE="$(cd "$WT" && gh issue view "$N" --json title,body,comments \
  --jq '"# " + .title + "\n\n" + .body + "\n\n## Comments\n" + ([.comments[].body] | join("\n\n---\n"))')" \
  || { echo "UNAVAILABLE: cannot read issue $N"; exit 4; }

common() { cat <<EOF
You are reviewing an implementation plan before anything is built. Read-only: change no file. Your final message is the deliverable.

Repository: the current directory is a git worktree of a Python modular monolith (platform/ with kernel/, modules/<name>/, app/). Modules may import each other only through modules/<name>/contract.py (enforced by import-linter). Read CLAUDE.md at the repository root for the project rules.

Plan to review (read it in full): $PLAN

The GitHub issue it implements, with its comments (later comments can change the scope):
---
$ISSUE
---

Project rules: deadlines, penalties, thresholds and risk scores are computed by code, never by a language model. The agent prepares and people decide: nothing is awarded, approved, signed, notified or paid without explicit human confirmation. Every legal statement cites its article and version, and each rule is labelled legal / contractual / internal / recommendation. Confidential and personal data never reach an outside model; every model call goes through the inference module by task name. No cross-module import outside contract.py. Every rule and calculation has unit tests including boundaries. No API key in the repository.

How the plan will be built: work units in the same dispatch wave are implemented at the same time by separate agents in this one directory. That is only safe if no two units of a wave share a file and every dependency of a unit is in an earlier wave.

Outside the plan by design, not gaps:
- The test environment is provided by the dispatching session outside the worktree, at $VENV (bin/pytest, bin/lint-imports). You may run them read-only from platform/ if your sandbox allows it.
- AFI's data files are never in the repository, which is public. Quote no data values.
- Scope that a comment on the issue has moved to another issue.
EOF
[ -n "$NOTES" ] && [ -f "$NOTES" ] && { echo; cat "$NOTES"; }
}
contract() { cat <<'EOF'

REPORT CONTRACT:
1. VERDICT: SOUND, SOUND WITH FIXES or DO NOT IMPLEMENT, plus one line of why.
2. Findings as a flat list. Each: severity (blocker, major, minor), the claim or flaw in a few words, the path:line you checked, and what is actually true. Use "blocker" only for something that makes the plan unsafe or wrong to build as scoped.
3. What you could not check, and why.
No redesign: say what is true and stop. A short list of real findings beats a long list padded with preferences.
EOF
}
{ common; cat <<'EOF'

YOUR TASK: AUDIT. Check the plan against the code. For every file, function, contract, table, route, test and command the plan names: does it exist, where the plan says, with the shape the plan assumes? Is every behaviour in the issue's "Done when" covered by a work unit and by a named test that would fail without it? Are the "Depends on" edges and the file lists complete, so that the dispatch waves are safe to run in parallel? Is any unit too large (more than about 15 files read or 5 touched)?
EOF
contract; } > "$OUT/brief-audit.txt"
{ common; cat <<'EOF'

YOUR TASK: RED TEAM. Assume this plan is wrong and find the flaw. How does it break a project rule? Which input, state or ordering makes it fail: values exactly on a boundary, missing or malformed input, the same operation run twice, a module assumed real that is only a stub, two units in one wave touching the same file or table, a unit that needs another unit's output without declaring it? What happens on a machine without AFI's data files, without credentials, with an empty database? What would a hostile user, a planted document or a malformed file make the new code do? What is missing that the plan does not know is missing?
EOF
contract; } > "$OUT/brief-redteam.txt"

git -C "$WT" status --porcelain > "$OUT/porcelain.before"
for kind in audit redteam; do
  node "$RELAY" --brief "$OUT/brief-$kind.txt" --cd "$WT" --read-only \
    --model "$MODEL" --effort "$EFFORT" --timeout 45m --out-dir "$OUT/$kind" > "$OUT/$kind.log" 2>&1 &
done
wait

git -C "$WT" status --porcelain > "$OUT/porcelain.after"
BAD=0
for kind in audit redteam; do
  python3 -I - "$OUT/$kind/result.json" "$kind" "$MODEL" "$EFFORT" <<'PY' || BAD=1
import json, sys
path, kind, model, effort = sys.argv[1:5]
try:
    d = json.load(open(path))
except Exception as e:
    print(f"== {kind}: INVALID, no result.json ({e})"); sys.exit(1)
ok = (d.get("status") == "completed" and d.get("exitCode") == 0 and d.get("model") == model
      and d.get("effort") == effort and d.get("sandbox") == "read-only")
print(f"== {kind}: {'VALID' if ok else 'INVALID'} status={d.get('status')} exit={d.get('exitCode')} "
      f"model={d.get('model')} effort={d.get('effort')} sandbox={d.get('sandbox')}")
print(d.get("finalMessage") or "(no final message)")
print()
sys.exit(0 if ok else 1)
PY
done
if ! diff -q "$OUT/porcelain.before" "$OUT/porcelain.after" >/dev/null; then
  echo "INVALID: the worktree changed during a read-only run"; diff "$OUT/porcelain.before" "$OUT/porcelain.after"; BAD=1
else
  echo "TREE UNCHANGED"
fi
[ "$BAD" = 0 ] || exit 3
