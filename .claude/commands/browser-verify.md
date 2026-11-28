Drive the running local app in a real browser via claude-in-chrome to confirm a change actually works, as a step in local testing — not a replacement for `tests/e2e/` (Playwright), which is the automated/CI suite. Use this for the manual verification pass CLAUDE.md already asks for ("start the dev server and use the feature in a browser before reporting the task as complete"), now as an explicit repeatable step instead of ad hoc.

Preconditions:
- The local stack must already be running: `make run-local` (backend :8000 + frontend :5173) or the `dockerize-local` stack. If neither is up, start one first — this command does not start the app itself.
- If the mcp__claude-in-chrome__* tools are deferred, load the core set in one call: `ToolSearch("select:mcp__claude-in-chrome__tabs_context_mcp,mcp__claude-in-chrome__navigate,mcp__claude-in-chrome__computer,mcp__claude-in-chrome__read_page,mcp__claude-in-chrome__tabs_create_mcp,mcp__claude-in-chrome__get_page_text,mcp__claude-in-chrome__read_console_messages")`.

Steps:

1. **Establish a tab.** Call `tabs_context_mcp` with `createIfEmpty: true`. Create a fresh tab rather than reusing one from a prior session unless told otherwise.
2. **Navigate to the feature under test** — usually `http://localhost:5173/...`, following whatever route the changed feature lives on. Log in with test credentials if the flow requires auth.
3. **Exercise the golden path** for whatever was just changed: the specific click/form/flow the user asked about or that the diff touches. Don't re-verify the whole app — scope this to the change.
4. **Check for regressions in adjacent surfaces** the change could plausibly affect (per CLAUDE.md: "monitor for regressions in other features"), not just the happy path.
5. **Check the browser console** via `read_console_messages` for errors/warnings introduced by the change — filter with a `pattern` scoped to the relevant component/feature name to avoid noise.
6. **Screenshot the success state** as proof, the same way `tests/e2e` specs use `milestone()` — a green assertion alone isn't proof for a UI change.
7. **Report plainly**: what was checked, what passed, what didn't, and any console errors — don't just say "looks good."

Known flakiness (learned the hard way): the Chrome extension's CDP debugger connection can drop mid-session, surfacing as `Input.dispatchMouseEvent timed out` or `Debugger is not attached to the tab`. If a click/type action fails this way:
- Retry the exact action once.
- If it fails again, re-navigate the same tab (a fresh `navigate` call often reattaches the debugger) and retry.
- If it still fails after that, stop — don't loop indefinitely. Report the specific error and ask whether to keep trying or hand off, rather than burning further turns on the same failing action.

This is a manual/interactive step for local dev sessions only — it cannot run headless or be invoked from CI. If you want automated, repeatable regression coverage, that belongs in `tests/e2e/` as a Playwright spec instead.
