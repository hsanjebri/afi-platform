# Audit log: autonomous run started 27 Nov 2026

Kept by Claude while working the GitHub issues without supervision. Newest entries at
the bottom of each section. Untracked file in the main checkout; not committed.

## Standing instructions from the user

- Finish verifying the pipeline (`/work-issue`); fix it until it is usable.
- Then work the GitHub issues one at a time, in dependency order, foundations and ops first.
- Act as manager: make the decisions instead of asking.
- Models are fixed: planner on Opus 5.5 (`claude-opus-5-5`); audit and red team on Codex
  `gpt-6.1-sol` at effort `max`. Never substitute.
- Deliver this log at the end: issues solved, and the decisions made on each.

## Manager decisions that apply to every issue

| # | Decision | Why |
| --- | --- | --- |
| G1 | Push each finished branch and open a pull request; **never merge** | The repository is public and owned by a teammate; a PR is reversible, a merge to `main` is not |
| G2 | An issue that depends on unmerged work, or that edits the same shared files (settings, test fixtures, Compose), is built on a branch stacked on its predecessor's branch, and its PR targets that branch and says so | Lets dependent issues proceed without merging, and avoids conflicts between open pull requests |
| G5 | (Now obsolete: all four pull requests were merged into `main` by the repository owner.) Created and pushed `integration/open-prs`: `main` plus the branches of #80, #81 and #83 (which contains #82), merged with no conflicts. Later issues are cut from it and their pull requests target it. It is never merged into `main` by me | Later issues touch files changed by several open pull requests at once; one common base keeps their code coherent and their diffs small. Verified: the combined tree keeps the 3 import contracts and passes 425 tests (25 skipped) |
| G6 | From 12:25 on 27 Nov, at the user's request, two issues run in parallel instead of one. The second is chosen so that its files do not overlap the first's, and each planner is told what the other branch changes | Faster, as long as two branches do not edit the same files; where they must (dependency list, README, shared fixtures) the edit is kept minimal and the second pull request to merge is rebased |
| G7 | **User instruction, 27 Nov about 13:05: at most two audit rounds per issue.** Written into the pipeline as a hard cap. After round 2 no further round runs: remaining fixes are applied by the planner, a remaining blocker gets a ruling from the decision-maker, and the spec audit, the named tests and the image tests verify it | The first issues took three and four rounds (#45: 3, #3: 4, #4: 3). This supersedes G3 and decisions 45-2 and 3-5 for every later issue |
| G3 | A second `DO NOT IMPLEMENT` from Codex on the same plan parks the issue with the question recorded here | Pipeline rule; avoids looping |
| G4 | Work needing a credential, AFI data or a service not on this machine is built up to that boundary, tested with fakes, and the gap recorded | Nothing on this machine holds LunaRoute keys or AFI's files |

## Pipeline verification

| Check | Result |
| --- | --- |
| Planner pin | `issue-planner` reports `MODEL: claude-opus-5-5`, has the plan-issue skill and can dispatch readers |
| Codex flags | Real runs returned `model: gpt-6.1-sol`, `effort: max`, `sandbox: read-only`, tree unchanged |
| `/dockerize-local` on `main` | Image built, stack up, 3 import contracts kept, 125 passed and 24 skipped inside the image, torn down. Docker Desktop had to be started; WSL uses `docker.exe` |
| Finding on `main` | `/health` is `degraded` on an empty database (`proc_contracts` down, `proc_importers` degraded). Recorded as the baseline in the command |
| End to end on #45 | In progress (see below) |

## Issues

### #45 Rassed: J120 rule aligned with AFI's formula — PR #80 **merged by the repository owner**; issue still open (real-data check owed)

Chosen as the pipeline's first end-to-end run because it was small and unblocked.

| Step | Outcome |
| --- | --- |
| Plan | Opus 5.5 planner; 3 units, 2 waves |
| Audit round 1 | Both Codex runs `DO NOT IMPLEMENT`: legal date shown without article and version; test failures could expose sheet dates; header regex confused `J120` with `J120 − 45` |
| Audit round 2 | Both `DO NOT IMPLEMENT` again: with the citation gate closed, the issue's "legal 120 days shown beside it" was never delivered |
| Audit round 3 | Both `SOUND WITH FIXES`, no blocker; fixes applied by the planner |
| Build | Wave 1: U1 and U2 in parallel. Wave 2: U3. One commit per unit |
| Spec audit | Conforms; four untested edge cases added as tests |
| Gates | Local and inside the image: 3 import contracts kept, 177 passed, 25 skipped (all "AFI data absent") |
| Ship | Branch pushed, PR #80 opened as "Part of #45" |

Decisions:

| # | Decision | Why |
| --- | --- | --- |
| 45-1 | Moved "show the legal 120 days to users" out of #45 into #73; recorded as comments on both issues | Nobody has confirmed the decree article and version, and the project rule forbids an uncited legal statement. #73 is the issue that confirms the catalogue against the decree |
| 45-2 | Allowed a third audit round after ruling on the blocker | Two rounds blocked on a scope question only a decision-maker could settle; the rule in the skill was changed to match (see pipeline fixes) |
| 45-3 | Added tests for the J60/J90/J120−45 column mapping and rows without an opening; left the other audit gaps as notes in the PR | Those two guard the issue's "Done when"; the rest are low risk |
| 45-4 | PR says "Part of #45", not "Closes" | The "Done when" (our dates equal AFI's table) can only be proven on a machine holding AFI's tracking file |
| 45-5 | Left the prototype `data/rassed/scripts/import_tracking.py` hard-coding the offsets | Outside the plan; the platform adapter is the one in use. Noted in the PR |

Owed by a person: run `pytest -m afi_data` on a machine with the tracking file before closing #45.

### #2 Rewrite shared module contracts — PR #81 **merged by the repository owner**; issue closed

| Step | Outcome |
| --- | --- |
| Plan | Opus 5.5 planner; 5 units, 2 waves |
| Audit | One round, both Codex runs `SOUND WITH FIXES`, no blocker |
| Build | Wave 1: three units in parallel (kernel data levels, identity, audit). Wave 2: two in parallel (inference, guards) |
| Spec audit | Conforms; one test noted as weak |
| Gates | Local and inside the image: 3 import contracts kept, 219 passed, 24 skipped |
| Ship | PR #81 opened with `Closes #2` |

Decisions:

| # | Decision | Why |
| --- | --- | --- |
| 2-1 | Gave the planner the team's recorded summary of the architecture as the source of truth | The architecture document is not in the repository; flagged in the PR for a person to check roles and providers |
| 2-2 | Accepted the planner's handling of the audio finding: audio is controlled by its declared data level against the model's clearance, not by a scan | Audio cannot be text-scanned before transcription; unlabelled audio counts as confidential, so external engines refuse it |
| 2-3 | Did not add the extra probability-bound test the spec audit suggested | The constraint is implemented; the test weakness is minor and is listed in the PR |
| 2-4 | Skipped the separate blast-radius lookup | Contracts only; a direct search showed no caller of the removed names outside the two modules |
| 2-5 | Kept `Alert.audience` as plain strings | Typing it with `Role` would touch files PR #80 changes |

### #3 Database architecture (absorbs #71) — PR #82 **merged by the repository owner**; #3 and #71 closed

Decisions:

| # | Decision | Why |
| --- | --- | --- |
| 3-1 | Folded bug #71 (Rassed naming in the shared kernel) into #3; commented on both | Same code; #3's scope already says "neutral shared settings and database name" |
| 3-2 | Bounded #3 to the database foundation: neutral naming, one schema per module, extensions, Alembic with one history per module, a baseline migration for existing tables. Entity tables of stub modules move to the issues that implement them (#7, #8, #10, #14, #25, #47, #48, #56). Recorded on #3 before planning | Designing tables for modules nobody has built would be guesswork, and Dalila's tables depend on AFI's dump, which is not on this machine. Ruling first avoids the audit rounds #45 needed |
| 3-3 | Ruled that `python -m kernel.migrations upgrade` satisfies the issue's `alembic upgrade head`, and that "no module joins across schemas" is delivered as checks with stated limits; recorded on #3 | One Alembic configuration cannot drive a history per module; a complete static proof of isolation is not feasible, and per-module database roles are a separate piece of work |
| 3-4 | Ordered a defence-in-depth fix when the red team showed the test-database helper could be redirected to the configured database through a `?dbname=` URL parameter | A test that can destroy recorded, human-confirmed events is unacceptable at any probability |
| 3-5 | Allowed a fourth audit round after the final round still blocked on a narrower form of the same flaw; ordered the guard rebuilt on identity (a registry of databases the process itself created) instead of a name prefix. Round 4: both `SOUND` | The blocker was a specific defect with a deterministic fix, not a design dispute; parking #3 would stall every database-dependent foundation (#7, #8, #10, #14). The skill's rule was amended to allow exactly this case |
| 3-6 | Left `proc_importers/tests/test_importers.py` writing to the configured database as a follow-up | Pre-existing behaviour, skipped without AFI's data, and the file is changed by open PR #80; the re-import defect is tracked as #65 |
| 3-7 | Started a throwaway PostgreSQL container (`afi-dev-pg`, port 5460, no data of value) so implementers can run integration tests during the build | Without it every new database test would be skipped until the image stage |

| 3-8 | Sent the implementer's change of base image (`postgis/postgis:16-3.6` instead of `16-3.5`, which no longer builds) back to the planner rather than accepting it myself; the planner accepted it and ordered a README note on rebuilding indexes for existing volumes | A deviation from the spec is a plan change, and plan changes belong to the Opus planner |
| 3-9 | Had two test gaps from the spec audit closed before shipping: the adapter round trip on a migrated schema (listed in the plan but missing), and tests pinning each database check through the combined helper | The first left the event path untested without AFI's data; the second meant the compose-database check could silently lose a check |

Result: 10 units in 3 waves (3, 4 and 3 in parallel). Local and inside the images: 3 import contracts kept, 188 passed, 24 skipped. PR #82 closes #3 and #71 and is part of #70. Note for reviewers: GitHub CI has no PostgreSQL, so the new integration tests are skipped there.

Audit trail for #3: round 1 audit `DO NOT IMPLEMENT` (same-wave dependency), red team `SOUND WITH FIXES`; round 2 audit `SOUND WITH FIXES`, red team `DO NOT IMPLEMENT` (test-database redirect); round 3 audit `SOUND WITH FIXES`, red team `DO NOT IMPLEMENT` (prefix guard); round 4 both `SOUND`. Plan: 10 units, 3 waves.

### #4 Event bus over Redis (absorbs #67) — PR #83 merged into its base, then **re-landed on `main` by the repository owner as #84**; I closed #4 and #67 with that evidence

Decisions:

| # | Decision | Why |
| --- | --- | --- |
| 4-1 | Folded bug #67 (worker events never reach the API) into #4; commented on both | #67 is the defect this work removes; one pull request with a regression test closes both |
| 4-2 | Stacked the branch on #3's branch (PR #82) instead of `main`; its pull request will target that branch | Both change shared settings, test fixtures and the Compose stack; cutting from `main` would guarantee conflicts |
| 4-3 | Required **at-least-once** delivery before the audit: acknowledge after handling, reclaim unacknowledged entries on start, dead-letter stream for poison events. The planner had proposed at-most-once | Insights and audit are built on events; silently losing one on a crash is not an acceptable foundation. Ruling first saved an audit round |
| 4-4 | No outbox and no deduplication store in this issue; handlers must tolerate a repeated event id | Keeps the issue bounded; both can be raised as their own issues |
| 4-5 | Ordered that dead-lettering rely on an explicit count of real handler failures, never on Redis's delivery counter | The red team showed the counter rises when an entry is merely claimed, so a healthy event could be dead-lettered without its handler ever running |
| 4-6 | Started a throwaway Redis (`afi-dev-redis`, port 6390) for the implementers | Same reason as the throwaway PostgreSQL |

| 4-7 | Sent a wrong statement in the README (default transport described as `memory`) back to its implementer | The setting defaults to `redis`, as ruled; only the test suite forces `memory` |
| 4-8 | After the spec audit, had the reclaim path brought into conformance (claim and count cleanup in one script) and three tests added (mid-batch stop, the worker's own consumer on a real event, count cleanup after a deleted entry) | The plan's rule is that every write touching both the pending list and the count hash is one script; the implementer had left one outside. This was conformance to the spec, so it went to an implementer, not the planner |

Result: 8 units in 4 waves (3, 2, 1 and 2 in parallel). Local and inside the images: 3 import contracts kept, 279 passed, 24 skipped; all 37 Redis tests ran with zero skips. PR #83 closes #4 and #67 once #82 is merged and it is retargeted to `main`. Note for reviewers: GitHub CI has neither Redis nor PostgreSQL, so those tests are skipped there.

Audit trail for #4: round 1 audit `SOUND WITH FIXES`, red team `DO NOT IMPLEMENT` (reclaim cursor discarded, healthy events could be stranded); round 2 audit `SOUND WITH FIXES`, red team `DO NOT IMPLEMENT` (claims counted as failures); round 3 audit `SOUND`, red team `SOUND WITH FIXES`. Plan: 8 units, 4 waves.

### #72 Synthetic test data and CI services — PR #93 **merged by the repository owner** (141f033, with the CI workflow change); I closed #72 with the green CI run on `main` as evidence

Decisions:

| # | Decision | Why |
| --- | --- | --- |
| 72-1 | Ruled before planning: the data set is synthetic and generated by code from the layout the importers expect; nothing is derived from AFI's files | The repository is public, and AFI's files are not on this machine |
| 72-2 | Ruled that checks which only make sense on AFI's real files stay behind the `afi_data` marker and keep skipping; CI showing exactly those skips satisfies the issue | A comparison of our dates with AFI's own sheet cannot run on generated data |
| 72-3 | Added PostgreSQL and Redis to the CI job as part of this issue | Most of the skipped tests also need a database, so the issue's "Done when" cannot be seen in CI otherwise. It also makes the database and Redis tests of #82 and #83 run in CI |
| 72-4 | Cut the branch from `integration/open-prs` | It rewrites test files that #80, #82 and #83 change |

Audit trail for #72: one round, both `SOUND WITH FIXES` (the skip gate had no test of its own and missed collection-level skips; a "service-free" test actually connected). Plan: 8 units, 3 waves.

Incident: a network outage stalled the first audit run for 40 minutes with no output. The runs were stopped and repeated; nothing else was affected.

Further decisions and events on #72:

| # | Decision or event | Why |
| --- | --- | --- |
| 72-5 | **Push refused by GitHub**: the token has no `workflow` scope, so the change to `.github/workflows/tests.yml` cannot be pushed. I did not look for another way to push it. The branch was rebuilt without that one file change and pushed; the full version, with the CI workflow, is on the local branch `issue-72-with-ci-workflow` | A token scope is a deliberate limit. **You need to run `gh auth refresh -s workflow`, then push that branch's workflow commit**, for CI to get PostgreSQL, Redis and the skip gate |
| 72-6 | PR #93 opened as "Part of #72", not "Closes" | Without the workflow change the issue's "Done when" (CI reports no skipped test for missing data) is not met |
| 72-7 | While #72 was being built, the repository owner merged #80, #81, #82 and #84, plus their own #85 (operations research v2) and #92 (stored alerts). I rebased #72 onto the new `main` and retargeted PR #93 to `main`; `integration/open-prs` is obsolete | The base had moved; the four pull requests it combined are now in `main` |
| 72-8 | One rebase conflict, in `app/tests/test_entry_points.py`: kept the owner's rewritten daily-alerts test and dropped my conversion of the old one | The task's behaviour changed (it now stores alerts and publishes only changes); my conversion asserted the old return value |
| 72-9 | After the rebase: 540 passed, 16 skipped, no failure. 14 of the skips are new real-data tests from #85 and #92. Sent a plan amendment to the planner to convert them too | Otherwise the issue regresses the day it lands; a plan change belongs to the planner |
| 72-10 | Closed GitHub issues #4 and #67 with the merge as evidence; left #47 and #66 (stored alerts, the owner's work) for the owner to close | The first two are work from this run, merged; the other two are not mine to close |

| 72-11 | The repository owner merged #94 (the J-column header fix found by running #45's check on the real tracking file). Had the synthetic workbook changed to mirror the real sheet's column layout | A synthetic workbook that the real matcher does not exercise would test nothing. Column letters and header texts are layout, not data |
| 72-12 | Amendment audited once (both `SOUND`), then built: one generator unit, then five test units in parallel, converting the 14 new tests | Second and last audit round for this issue under the cap (G7) |
| 72-13 | One portfolio cell added (lot 113 gets a commission date) rather than reshaping the portfolio | The planner showed it leaves every already-converted expected value unchanged. A question for the owner is noted in the PR: should a lot declared unsuccessful at opening keep that status in a past snapshot? |
| 72-14 | The worktree was rebased at 13:02 by something other than my commands, most likely the other interactive Claude session open on this project (`afi-b4`). I verified with `git range-diff` that all 15 commits were unchanged, then rebased again onto the newest `main` | `main` kept moving (the owner merged #94, #95 and #96 during the build). Two sessions writing to one worktree is a collision risk; flagged to the user |
| 72-15 | Two image-test runs were lost to my own tooling: a Docker snapshot race when three services built the same image at once (fixed: one image at a time, one retry), and my editing the script while it was running | Recorded as mine. The run that counts is the last one, on the final commit |

Final state: PR #93, targeting `main` and level with it. Local and inside the images, with skips forbidden: 3 import contracts kept, **602 passed, 2 skipped** (the two real-data checks). On `main` alone the same suite skips 39. 37 tests converted in all. Still "Part of #72" until the CI workflow change is pushed.

Result before the base moved: 8 units in 3 waves (3, 1 and 4 in parallel); local and inside the images with skips forbidden: 470 passed, 2 skipped (the two real-data checks). Two implementers derived the operations-research values independently and agreed; the spec audit recomputed a sample from the portfolio table and found them correct.

### #5 Inference module — PR #99 **merged by the repository owner** (f5fa918); issue closed

Decisions:

| # | Decision | Why |
| --- | --- | --- |
| 5-1 | Picked #5 as the parallel issue | It is the foundation that unblocks the most others (language, retrieval, agent skeleton, voice), and its files (`modules/inference`) do not overlap #72's test conversions |
| 5-2 | Ruled before planning: no live provider call anywhere; the LunaRoute adapter is written against an OpenAI-compatible HTTP shape as a stated assumption and tested against a local fake server; every model id in the registry is marked `to_confirm` | This machine has no provider key, no `.env` and no provider documentation. **Someone who holds the key must confirm the request and response shape against the real service** |
| 5-3 | Bounded the issue: registry, the five stages, `generate`, `stream`, `decide`, `embed`, cache, meter. Out: speech (#13), pseudonymisation and outbound scanner (#6), other providers (#16), replay (#21), concurrency caps and costs (#23) | Each of those is its own issue; fail-closed level gate is in, using the kernel's data levels |
| 5-4 | After audit round 1 (both `DO NOT IMPLEMENT`), ruled that "local" is a property of the destination actually connected to (loopback, or a host in an allow-list that is empty by default), never of a provider's name | The red team showed a remote server configured under the "local" provider name would receive confidential calls |
| 5-5 | Ruled that metering never weakens a guarantee: a meter write can neither delay nor fail a call | The first plan wrote to the database before a refusal reached the caller |
| 5-6 | Accepted the planner's design change: the adapter uses a small HTTP client of its own (`socket`, `ssl`, `h11`) instead of httpx | The time bound and the no-leak-in-logs rule could not be guaranteed through httpx: its header loop sits between our deadline checks and its internals log raw headers. It is more code to own, and I flagged it for extra attention in round 2 |
| 5-7 | **Round 2 (the last, under G7) still returned `DO NOT IMPLEMENT` from both reviewers.** Ruled on both blockers instead of running a third round: (a) restated the metering guarantee so it can be enforced (the calling thread does no network I/O on the refusal path; the background writer to our own database is not part of the call; the refused call's row is handed over after the refusal is raised); (b) every cache operation is bounded by a limit the service itself enforces, inside the call's time bound | (a) The earlier wording could not be honoured by any background writer and protected nothing more. (b) Redis client timeouts do not cover name resolution. **Risk accepted by going ahead without a third audit: these fixes are verified only by the tests named for them, the spec audit and the image tests** |
| 5-8 | Ordered fixes for the round-2 majors: plain HTTP only to a verified loopback address; own byte count for the response-head limit; TLS handshake bounded and tested against a local TLS server, with certificate and host-name verification specified rather than deferred; a stream keeps its chance to fall back until its first complete event; validation errors never carry the input; dependency minimum versions corrected | All were valid findings with a clear fix |
| 5-9 | Recorded one known limit instead of a fix: the module cannot control third-party libraries' logging process-wide; operators must not enable DEBUG logging of the Redis client in production | Not enforceable from inside the module; confidential and personal calls never touch the cache at all |
| 5-10 | During the build, accepted the planner's amendments A1–A8 to the service unit: a decision with more than 20 options uses the verbalised path even on a log-probability model; the first generated token that holds a label decides; the instruction goes in the last message; an exhausted chain becomes `NoModelAvailable`; cache waits are capped by the time left in the call; a stream that ends early falls back before its first chunk and is reported as interrupted after it | Implementers found these mismatches between units while building waves 1 and 2 (providers cap log-probabilities at 20; the retry runner never raises). No audit round was spent on them, per the cap |
| 5-11 | After the spec audit (no missing behaviour; 26 of 33 deliberately broken behaviours caught by the tests, 7 not), ordered tests for the gaps that matter: cache time counted in the whole-call deadline, a full meter queue never blocking, the stream's own deadline check, and a meter that raises. Accepted two survivors without a test: the watchdog second line and a TLS buffer drain | The first group are stated guarantees whose tests could not fail; the second are defence in depth already covered by the checks before every wait |

| 5-12 | The first run inside the Docker image failed on one test (1 failed, 1066 passed): a settings test read the repository's `.env.example`, which the image does not ship. Changed the test to use the same variable names with empty values when the file is absent | A test defect, not a code defect; skipping it was not an option because CI now forbids skips |

Result for #5: 13 units in 5 waves, plus the spec-audit tests. Rebased on `main` 141f033. With skips forbidden: 1067 passed, 2 skipped locally and inside the Docker image; 3 import contracts kept. **PR #99** opened, not merged. Still owed by a human: confirm the LunaRoute request and response shape with a real key.

Audit trail for #5: round 1 both `DO NOT IMPLEMENT`; round 2 both `DO NOT IMPLEMENT` (blockers: metering could precede a refusal; the cache escaped the deadline). No third round, per the cap.

### #6 Data protection (the `guards` module) — PR #101 **merged by the repository owner** (ca87c40); issue closed

Decisions:

| # | Decision | Why |
| --- | --- | --- |
| 6-1 | Picked #6 for the free slot | Foundations; its files (`modules/guards`) are separate from #5's, and together they carry the project's rule on what may reach a model |
| 6-2 | Ruled before planning: #6 delivers the guards module complete and tested on its own; wiring it into the inference pipeline is split out to a new issue, **#98**, blocked by #5 and #6 | #5 is being built at the same time; without the split both would edit the same files. The end-to-end leak test through a fake provider belongs to #98 |
| 6-3 | Ruled that identifier formats (national ID, registration and tax numbers, phone numbers) are written from general knowledge and marked `to_confirm` | Nobody here holds AFI's own specification of them. **Someone at AFI must confirm the patterns** |
| 6-4 | Ruled that known names come from the caller through the contract, and that guards fails closed | Keeps guards from reading another module's tables; a scanner that cannot do its job must refuse |
| 6-5 | After audit round 1 (both `DO NOT IMPLEMENT`), ruled: identifier detection joins digit runs across separators and invisible characters; name matching folds look-alike letters across scripts; over-detection is preferred to a miss; the plan and README must say the scanner is a second line and the level gate is what keeps confidential data from an external model | The red team passed an identifier with a hyphen between Arabic-Indic digits, and a known name with one Cyrillic letter |
| 6-6 | Ordered fixes for the round-1 majors: restoration accepts only placeholders issued for the current call; `scope` hidden from representations; egress metadata restricted to its real shapes; linear email detection with an input-size cap; an honest database time bound; record the egress entry before sending (enforcement in the caller belongs to #98) | Each was reproduced by the reviewers against the plan's own rules |
| 6-7 | Accepted two narrow detection exemptions proposed by the planner: a run written exactly as a valid calendar date, and a run written as `YYYY-N` to `YYYY-NNNN` just after a legal keyword (decree, law, order, circular, and the Arabic equivalents), are not treated as identifiers | With over-detection (any run of 8 or more digits is an identifier), every ISO date and decree number would otherwise be refused, which would break the legal Q&A. An identifier written in exactly those shapes is a stated residual risk |

Audit trail for #6: round 1 both `DO NOT IMPLEMENT` (blocker: detection bypasses). One final round follows.

Audit trail for #6, final: round 2 audit `SOUND WITH FIXES`, red team `DO NOT IMPLEMENT` (blocker: two different amounts could share one placeholder and be restored wrongly). No third round, per the cap.

| # | Decision | Why |
| --- | --- | --- |
| 6-8 | Ruled on the round-2 blocker: amounts and references are keyed on their exact written form and restored byte for byte | Numbers are facts and must never be altered (project rule) |
| 6-9 | Ordered the remaining round-2 fixes: database parameters hidden from logs; every guards model hides its input in errors; `provider` is a pattern, not a closed list; overlapping findings merge and redaction re-scans or refuses; the root README is not edited by this issue | Each reproduced by the reviewers; the closed provider list was already out of date against #5 |

| 6-10 | During the build: a run of consecutive valid dates (a date range) is not an identifier; an Arabic honorific with a prefixed particle triggers person detection; a detected value whose mapping key is empty refuses the call; the egress log also rejects `TRUNCATE` | Found by implementers. Date ranges are everywhere in procurement text; the other three closed a miss, a fail-open path and a hole in append-only |

| 6-11 | The last unit's log test failed against the built code: with the database library's logger at DEBUG, the guards engine logged result rows, exposing every original behind a placeholder and the digest key. Ruled: fix the code, not the README. The guards engine now has its own logger with a filter that drops everything below INFO | A privacy boundary cannot depend on an operator never enabling DEBUG. The implementer did not weaken the test, which is how the leak was found |

| 6-12 | The spec audit (about 110 deliberately broken behaviours, plus adversarial probes) found four gaps no test caught: grouped amounts only partly replaced (`1,000,000 DT` left its leading digits in the clear); four blank-glyph characters and long whitespace runs between digit groups evaded identifier detection; `Mademoiselle` never triggered person detection; the untrusted-document wrapper could be imitated with look-alike letters. Ordered all four fixed with tests, plus tests for correct but unpinned behaviour and a time-bound test on expanding characters | Each is a leak or a miss in the privacy boundary. Left as stated limits: letters outside the look-alike table, and an email written with spaces around `[at]` |

| 6-13 | The first run inside the Docker image failed on a timing test (5.003 s against 5 s). Timed each case: one input, 40,000 small amounts in one text, took 3.7 s of processor time. Ordered the cause fixed rather than the limit raised, and the timing tests moved to processor time with a 2 s assertion | The replacement loop copied the whole text once per amount. Now 0.53 s. A privacy module that takes seconds on a crafted input is a denial-of-service lever |

| 6-14 | CI on PR #101 failed on one test (1 failed, 1470 passed): the overall health test expects `ok`, and on CI's fresh database it ran before any migration, so guards reported `down`. Locally and in the image the database was already migrated, which hid it. Marked that test as an integration test so the session fixture migrates first; reproduced the failure and the fix on a fresh database | A test-ordering defect exposed by guards now reporting on its tables, not a defect in guards. **Lesson for the pipeline: the local gate should also run once on a fresh, unmigrated database, as CI does** |

Result for #6: 9 units in 5 waves, then the spec-audit fixes, the DEBUG log leak fix and the performance fix. Rebased on `main` f5fa918. Inside the Docker image on the final commit, with skips forbidden: 1471 passed, 2 skipped. **PR #101** opened, not merged. Still owed by a human: confirm the identifier formats with AFI. After the test fix (6-14), CI on PR #101 is green.

### Incidents on 2026-11-27 afternoon

- The shared throwaway database was left at #5's newest migration revision by #5's test runs, so every other branch tested against it reported "Can't locate revision" (42 errors on the rebased #72 branch). Not a code defect. Fix: one throwaway database per issue (`afi` for #5, `afi_issue6`, `afi_main_line`), and the gate script takes `GATE_DATABASE_URL`.
- I edited the gate script while #5's gate was running, against my own rule; its summary lines were garbled. The pytest log was intact (976 passed, 38 skipped), so the result stands.
- PR #93: the CI workflow commit appeared on the branch at 14:06, pushed from the user's account by something other than this session (the token used here lacks the `workflow` scope). After `main` gained #97 I rebased the branch locally (628 passed, 2 skipped); the force-push was refused by the permission system, so the local rebase is not on GitHub. The PR remains mergeable without it.
- 15:10: another session (`afi-cc`, on the user's request) sent a coordination note: #5 and #6 must be rebased on `main` and run with skips forbidden before their pull requests, because CI now runs the database and Redis tests; #7 and #8 are being handled in other sessions (#8 lands before #7). I therefore removed #7 and #8 from this session's queue. #5 rebased: 1067 passed, 2 skipped with skips forbidden.

### #18 Evaluation sets and scoring script — PR #102 **merged by the repository owner** (39f267f); issue closed

| # | Decision | Why |
| --- | --- | --- |
| 18-1 | Picked #18 over #17 (Docker images and CI image builds) for the free slot | #17 needs a change to the CI workflow, which the token used here cannot push, and a `web` image for a web shell that is assigned to the repository owner and not built. #98 is blocked until #5 and #6 are merged or #6 is at least built. #18 is ops, unblocked, and touches none of the open branches |
| 18-2 | Ruled before planning: the issue delivers the set format, the sets, the metrics and one command; it scores a system behind an adapter, with a clearly labelled self-test adapter, and real adapters only for what exists (Rassed calculation scenarios against the real rule code) | Most of the systems to be measured are not built; printing self-test numbers as product results would mislead |
| 18-3 | Ruled: no audio recorded or committed (manifest format and word-error-rate metric only); legal items only for texts present in the repository, the rest `to_confirm`; calculation expectations computed by hand and checked exactly | Public repository; numbers never come from a model |
| 18-4 | Answered the planner's blocking question on the eight languages from the planning record: Tunisian (Arabic script and Arabizi), Algerian, Libyan, standard Arabic, French, English, German, Turkish | The list is not written in the repository or in `docs/PLAN.md`; the planner had guessed Italian, Spanish, Chinese and Moroccan. **`docs/PLAN.md` should name the eight languages** |
- 17:05: the implementer fixing #6's spec-audit gaps had produced no output for 36 minutes (no test process alive, edits present in the worktree). Stopped it and resumed the same agent with its context, with a hard time limit on every test command. No work lost.
- 16:50: #18's first gate run skipped the database tests ("PostgreSQL not reachable") because the per-issue database had not been created, and I committed wave 1 before noticing. Created the database and re-ran: 719 passed, 2 skipped with skips forbidden. The commit stands.
| 18-5 | During the build: a number glued to a letter is read whole or not at all, never as a fragment (`1.5x` no longer yields `5`); the last fact template no longer lists as a required fact the figure its own question contains, and a test forbids a required fact being given away by its question | Both would have scored a wrong or echoed answer as right |

| 18-6 | After the spec audit (60 of 70 deliberately broken behaviours caught; 24 of the 45 calculation expectations recomputed by hand, all agreeing; no path found where a wrong number or citation scores as right), ordered fixes: a no-answer item declares what is absent and a test checks it against the fictional world; an item's language must match its file, and script checks per variety; self-test failures and JSON rows carry their label; the two alert scenarios that rest on an unstated escalation delay are marked `to_confirm`; the target beside a self-test score is shown as informational | A set that passes validation but is wrong, or a self-test figure read as a product result, defeats the purpose of the sets. Left as a stated limit: fact matching accepts hedged or negated answers |

Result for #18: 12 units in 3 waves, plus the spec-audit fixes. On `main` f5fa918 with skips forbidden: 1266 passed, 2 skipped, locally and inside the Docker image. **PR #102** opened, not merged. Only the calculation row measures a real system (45 of 45); every other row is a labelled self-test. Still owed by a human: **native review of the dialect, Arabizi, German and Turkish questions** (Libyan first, then Algerian, then Arabizi spelling); legal expectations and targets are `to_confirm`.

### #98 Guards wired into the inference pipeline — planning (took the slot freed by #6)

| # | Decision | Why |
| --- | --- | --- |
| 98-1 | Started #98 stacked on the #6 branch instead of waiting for PR #101 to merge (decision G2) | #5 is merged and #6 is built and image-tested; waiting would idle a slot. The PR will target `main` once #101 is merged |
| 98-2 | Ruled before planning: every call to a non-local destination is redacted, scanned on the exact text that would leave, and recorded in the egress log before it is sent; a scan refusal or a failed record stops that destination (fallback to a local model, else refusal); local calls are not scanned and write no record | This is the project's rule on what may reach an external model; "local" keeps the meaning inference already gives it (the address connected to) |
| 98-3 | Ruled: pseudonymisation is off by default and switched on per task; a pseudonymised text never declares less than `internal`; streaming with restoration is out of scope (such a task refuses `stream`) | It changes what callers send and get back, and placeholders can be split across stream chunks; safer to add it per task than to impose it |
| 98-4 | After audit round 1 (both `DO NOT IMPLEMENT`), ruled on the blocker: for every request to a non-local destination the scan also runs on everything that request carries, joined, not only on each string alone | The red team split an identifier across two entries of an embed batch; each half passed, the whole left in one request |
| 98-5 | Ordered fixes for the round-1 majors: scan before any cache access, and the scan's level decides caching; a guards failure before the chain starts makes non-local models ineligible for that call; only a reply from a model that received pseudonymised text is restored; the local-destination test uses TLS | Each was a path where a guarantee of #5 or #6 stopped holding once the two were joined |

| 98-6 | **Round 2 (the last) still returned `DO NOT IMPLEMENT` from both reviewers.** Ruled on the blocker instead of a third round: the scan is defined on what is sent (the exact final strings on the wire, each alone and all joined), not on what the caller supplied | The joined scan missed the generated decision instruction: a known name spanning the last message and the instruction's first word passed |
| 98-7 | Ordered the round-2 majors fixed: the pre-flight check uses the level of what would be sent; decision option labels change format so they cannot be read as an honorific; a check that reports a failure code drops every non-local model for the call; the wait on guards is a fraction of the time left | 13 capitalised options produced a line starting with `M.`, read as a person; a scanner error only disabled the cache |

Audit trail for #98: round 1 both `DO NOT IMPLEMENT`; round 2 both `DO NOT IMPLEMENT` (blocker: the generated instruction was outside the joined scan). No third round, per the cap; the plan is not re-audited after the last changes, and the spec audit after the build is the remaining check.

| 98-8 | During the build: accepted that a value split across two decision options (separate labelled lines of one instruction) scans clean and is not treated as a leak; a value split across two messages or across embed entries is caught | The protection layer's author showed with the real scanner that the options case produces no finding; the plan's test for it could not work as worded |

Build progress for #98: waves 1 to 3 committed (contract and settings, decision labels, registry and gate, the protection layer, the service wiring); 633 tests passing across inference and the app with skips forbidden. A manual check through a fake provider showed a known bidder name never reaching it, and a redacted call writing exactly one egress record. Wave 4 (leak tests through the fake provider; real-store and real-Redis tests; README) in progress, then the spec audit.

### #9 Language module — planning (took the slot freed by #18)

| # | Decision | Why |
| --- | --- | --- |
| 9-1 | Picked #9 for the free slot | Foundations, wave 1, and unblocked now that #5 is merged. #17 (Docker images and CI builds) stays deferred: it needs a CI workflow change this session's token cannot push and a `web` image that is not built |
| 9-2 | Ruled before planning: detection is code first (script, lexical and orthographic cues); a decision model is asked only when the code is not confident; the module never fails because inference is down | "Facts come from code, choices from decision models, words from the LLM" |
| 9-3 | Ruled: Arabizi conversion has a deterministic table as baseline and must never alter a number, a lot id or a date; reply rewriting goes through a model and is rejected if any number, date, identifier or amount changed, in which case the original reply is returned with a flag | Numbers are facts; a silent partial translation is worse than an untranslated reply |
| 9-4 | Ruled: the "done when" thresholds come from the evaluation sets, which are in PR #102 and marked to confirm. This issue ships its own labelled sentences and a proposed threshold marked to confirm; wiring a real adapter into the evaluation command is a follow-up after #102 merges | Avoids stacking on an unmerged branch and editing its files |
| 9-5 | After audit round 1 (both `DO NOT IMPLEMENT`), ruled on the three blockers: a token mixing letters and digits is an identifier unless it is in the Tunisian word list (so the deterministic conversion is conservative); a number is one whole signed token with its separators and attached unit; the two inference tests that count shipped tasks may change their assertion minimally | The red team got `lot7` transliterated, `1,500` turned into `1.500`, and `100 TND` into `100 EUR`, all accepted. Numbers and identifiers are facts |
| 9-6 | Ordered fixes for the round-1 majors: code-switching needs two distinct cues or a share of the words; a rewrite must be detected as the language asked for; a refinement keeps protected tokens byte for byte; each unit's gate runs only its own tests | One Tunisian greeting made a French paragraph "Tunisian" with confidence; an English reply passed as a French rewrite |

| 9-7 | **Round 2 (the last) still returned `DO NOT IMPLEMENT` from both reviewers.** Ruled instead of a third round: a minus sign is part of its number unless a letter or digit precedes it; the word-list rules are narrowed so required Tunisian entries and the identifier ban no longer contradict; identifiers with accented or non-Latin letters are protected whole; the code's confidence caps apply on the model path too; the wiring unit runs after the accuracy unit | `balance=-10 TND` compared equal to `balance=10 TND`; `n7eb` was both required and forbidden; `réf3` was read as `f3`; a model answer of 0.99 overrode the mixed-text cap |

Audit trail for #9: round 1 both `DO NOT IMPLEMENT`; round 2 both `DO NOT IMPLEMENT`. No third round, per the cap; the plan is not re-audited after the last changes, and the spec audit after the build is the remaining check.
- 18:35: PRs #101 (#6) and #102 (#18) were merged by the repository owner at 18:27, with #100 (audit module, another session) and #103 (web shell, the owner's). `main` is now 794f800. The #98 branch, stacked on #101, must be rebased onto `main` before its build; #9 was cut before these merges and is rebased before its pull request.

| 9-8 | During the build: a model that disagrees with the code caps the result at low confidence, but only when the code had some evidence; with no code evidence the model's choice is adopted. Special letters (`ß`, `İ`) are read before case folding | A model answer of 0.99 for a rival language came out confident; then the first version of the cap made the model useless where the code knows nothing |
| 9-9 | **The first measurement on the 180 labelled sentences failed three checks, and I ruled to fix defects rather than thresholds.** Removed a cue that is also a place-name element (`mabrouk`); removed from the Tunisian list two words shared with Libyan or with standard Arabic (`متاع`, `فما`); fixed detection to recognise a cue word with an attached particle; made a tie between dialects report standard Arabic at zero confidence | Each is a defect on general grounds. The implementer had stopped without lowering a threshold, editing a sentence or special-casing an item |
| 9-10 | **Result recorded as measured, not fitted: Tunisian in Arabic script is 9/14 (0.643) by code alone, against a proposed target of 0.80. Target NOT MET.** Libyan is 9/14 (0.643, target 0.60). No confident error remains anywhere (it was 3). The tests keep the targets and the measured floors in two separate tables, declare the unmet target, and fail if a declared-unmet target becomes met or another target stops being met | Removing the shared words cost four Tunisian sentences their only cue; adding words to win them back would be fitting the list to the test set. The misses are all low-confidence answers, which is where the design hands over to the decision model. **A native reader and a run with a real model are needed before this target can be judged** |

Build progress for #9: all 12 units committed; 296 language tests passing, none needing a service. Spec audit in progress, then the full suite, the image run and the pull request (as "Part of #9", since one proposed target is declared not met).

### #43 Dalila: analyse de conversation — PR « Part of #43 »; le #43 reste ouvert (l'écran #40 n'existe pas encore)

Plan audité par Codex et par la revue adverse (gpt-6.1-sol, effort max) : les deux retours sont `SOUND WITH FIXES`, corrections appliquées. Plan : `docs/plans/2026-11-29-issue-43-dalila-conversation-analysis.md`.

| # | Décision | Pourquoi |
| --- | --- | --- |
| 43-0 | Le texte du visiteur n'est jamais envoyé à un modèle externe : quatre tâches `decide` en `local_only: true`, options fermées écrites en code, texte rédigé par code ; avant chaque appel, la charge utile redite doit rester identique, sinon aucun appel | Règle d'or : données personnelles retirées avant tout appel de modèle ; texte du visiteur = donnée, jamais instruction |
| 43-1 | Un seul événement codé `dalila_conversation.turn_analysed` (profil, intention, étape, sentiment, référence de session), jamais de texte ni d'identifiant de conversation ; file bornée en processus, rien vers Redis ni Celery | La vie privée d'`insights` n'admet que des codes ; une file externe ferait voyager le texte |
| 43-2 | Un choix est gardé à probabilité 0,5 ou plus, sinon `unknown` ; une panne ne produit aucun événement (jamais `unknown`) ; le seuil est une constante de code étiquetée `recommendation`, que #24 remplacera | Une panne déguisée en `unknown` serait invisible ; aucun LLM ne produit un seuil |
| 43-3 | Isolation de la réponse : priorité `background`, un seul travailleur, file bornée pleine = abandon silencieux ; le limiteur #23 réserve déjà la place `live`. Risque entre processus : #245 | La réponse ne dépend jamais de l'analyse ; l'étape de la porte « attendre une réponse en cours » n'est ajoutée que si le test d'isolation échoue sans elle |
| 43-4 | Les champs nourrissent la vue du parcours investisseur via `insights.investor_journey_signals` (cellule par jour, plancher de 5 sessions jugé par jour, jamais sommé) ; **l'écran qui les lit est le #40** | Le #43 livre l'interface, pas l'écran : la PR ne ferme donc pas le #43 |

## Queue (foundations and ops first, dependency order)

~~#2 contracts~~ → ~~#3 database architecture (absorbs #71)~~ → ~~#4 event bus (absorbs #67)~~ → ~~#72 synthetic test data~~ → ~~#5 inference~~ (merged) → ~~#6 data protection~~ (merged) → #98 guards wired into inference (planning) and ~~#18 evaluation sets~~ (merged) and #9 language module (audit), in parallel → #17 Docker images → #18 evaluation sets → then the rest of foundations and ops.

Handled in other sessions, not here: #7 identity and #8 audit (#8 lands first).
- 19:20: the full suite is now about 1,770 tests and took almost 17 minutes on this machine with three sessions testing at once, so a per-wave full run no longer fits the 10-minute command limit. From here, a wave is gated on the tests of the modules it touches plus the import rules; the full suite with skips forbidden and the image run are kept for the end of each issue, in the background.

## Pipeline fixes made during the run

| Fix | Why |
| --- | --- |
| Test environment moved to `~/.cache/afi-venvs/<worktree>`, outside the worktree, built by the dispatcher | Installing inside a worktree on the Windows drive took over 10 minutes against 41 seconds; the planner had also put the install into a work unit |
| Audit loop rule: after a second `DO NOT IMPLEMENT` the decision-maker rules on the blockers, then one final round; build only if no blocker | The original rule sent every second refusal to the human, which cannot work unattended |
| `run-audit.sh` added to the plan-issue skill | Same briefs, fixed model and effort, and automatic validity checks on every issue |
| Image tests now build every service image, not only the API (found by the #3 audit) | A cached image could hide a broken Dockerfile |
| `image-tests.sh` added to the implement-plan skill | Same Docker build, smoke test and in-image test run on every issue, with free ports chosen automatically |
| Planner told: no setup work in a unit; name undeliverable scope as BLOCKING instead of hiding it behind a flag | Both caused audit rounds on #45 |
| Gate commands no longer pass an extra `-q` to pytest | The project already sets `-q`; two hide the totals |
| `/dockerize-local` records the `degraded` health baseline of an empty database | Otherwise every run would report it as a new finding |
| Quoted two subagent descriptions (`implementer`, `scout`) | Unquoted colons broke their parsing, so neither loaded |

### #8 Audit module: who, what, sources, calculation, validation

| # | Decision | Why |
| --- | --- | --- |
| 8-1 | Ruled scope before planning (comment on #8): #7 identity not a prerequisite (actor stays an opaque id); deliver the append-only store enforced in the database, record/get/list, a read-only API route, readable one-line rendering, refusal of a confirmed action without validation; "demo scenarios" bounded to actions on `main` today (proc_contracts alert sync and acknowledgement); no personal data in `details`. Base `origin/main` | No demo-scenario document exists and no module writes audit yet; bounding now avoids audit rounds on scope |
| 8-2 | Round 1: audit SOUND WITH FIXES, red team DO NOT IMPLEMENT (blocker: action commits before the audit write, gaps permanent). Ruled before round 2: idempotent `record` with a deterministic `dedupe_key` derived from committed state, plus a repair pass run by `sync_alerts` and the daily worker; memory store deep-copies; alert entries keep kind, rule_status and flags; rendering strips Cc/Zl/Zp | A cross-module transaction is impossible under the module boundary; idempotent re-emission from committed history gives eventual completeness that a test can prove |
| 8-3 | Accepted the planner's stand-in import run id (sha256 of what the import committed); two identical imports show as one entry | main stores no import run id; an identical re-import changes nothing, so one entry is truthful |
| 8-4 | Coordination note from session afi-cc: #8 lands before #7; PR body must say entries built from `by`/`recorded_by` carry unverified names (actor_kind `user`) until #7; CI forbids skips, so the build runs with DATABASE_URL, REDIS_URL and AFI_TESTS_FORBID_SKIPS=1; keep every branch's EXPECTED_RELATIONS entry on conflict | Branch already cut from 141f033 (current main), no rebase needed |
| 8-5 | Round 2 (final): audit SOUND WITH FIXES, red team SOUND WITH FIXES, no blocker. Ordered: import digest over the lots read back after commit (test: same-day imports differing in a recorded date give two entries); `repaired=false` only when written in the same call that committed the row; failure logs carry action, target, dedupe_key and exception class only (marker test); `isolated` fixture clears AUDIT_STORE; U3's sixth file accepted | Each major was reproduced by Codex; each fix is deterministic and has a named test |
| 8-6 | Build: 3 waves (U1+U2+U6a, U3, U4+U5+U6b+U7), 7 commits. Gave the build its own database `afi_issue8` on the throwaway server, because the shared `afi` database had been migrated by another session's branch (`inference_0002`) | Not touching another session's state; non-destructive |
| 8-7 | Accepted U6b's adjusted step date in `test_old_row_closed_after_complete_file_is_marked_repaired` (the plan's date also changed the alert level) | Same claim tested; the plan's scenario was impossible as dated |
| 8-8 | After the spec audit (CONFORMS, minor gaps): writers let `AuditRejected` through unchanged, like `service.record`; added tests for the BF18-before-key order, rejected validation stored, U+2028 actor kept verbatim, whitespace note, back-fill via `sync_alerts` | Wrapping a rejection hides a code bug; the gaps were behaviours the plan named without a test |
| 8-9 | Final: head `a113691`, not pushed. Local gate 720 passed / 2 skipped (AFI data). Image tests on `a113691`: 3 import contracts kept, 720 passed / 2 skipped, `/health` shows `audit: ok`. Next: `/ship-work` (PR body must flag unverified actor names until #7) | — |
| 8-10 | Shipped: rebased on main after #99 (two append-only test-list conflicts, both sides kept), PR #100 opened, CI green, mergeable. Not merged (G1). First image run failed because issue #6's session overwrote the shared `afi-platform:dev` tag mid-run; re-ran after its stack finished and verified the image held this branch's code: 1159 passed | The image tag in docker-compose.yml is shared across sessions; image tests from two sessions must not overlap |

### #10 Retrieval module: BGE-M3 embeddings, pgvector, hybrid search with sources

| # | Decision | Why |
| --- | --- | --- |
| 10-0 | Picked #10 after #8 shipped: unclaimed, blockers (#3, #5) merged, unblocks the Rassed legal corpus (#48 → #49). #7, #98, #18 are held by other sessions; #9 is claimed; #17 edits files every open branch shares | Highest-value ready foundation not held by anyone |
| 10-1 | Scope ruled before planning (comment on #10): embeddings through `inference.embed` with a local BGE-M3 model added to the registry (append-only) and a `retrieval.embed` task; data levels passed through; vectors tied to model id; hybrid = pgvector + `simple` full-text with RRF; mandatory source and verbatim citation; idempotent re-index; fake embedder in tests, real quality in #18; no generate call | The issue's "inside the platform" and the golden rule "every model call through inference" had to be reconciled before planning; no model or key on this machine (G4) |
| 10-2 | Planner (Opus 5.5) PLAN_READY with one BLOCKING Q1: the registry append breaks two inference tests pinning its contents. Ruled yes: U1 edits exactly those assertions (test files only; #98 does not touch them). Accepted: no external fallback for `retrieval.embed` | Only way to keep CI green; another model's vectors can't be searched against BGE-M3's anyway |
| 10-3 | Round 1: audit SOUND WITH FIXES, red team DO NOT IMPLEMENT (blocker: search could fetch chunks it never ranked during a concurrent re-index). Ruled: one REPEATABLE READ read transaction, with the fetch re-applying model and filters (hook test); DBAPIError wrapped with class name only; NUL refused; model reference = id + provider name + dimensions; validation errors expose top-level field only; done-when asserts the excerpt | Each finding was reproduced by Codex; each fix is deterministic and testable |
| 10-4 | Planner revised (7f021a7), absorbing all round-1 findings. Ruled A7 before round 2: no transaction held across the query's embed call; embed first, then snapshot with a model-reference check | A database transaction must not wait on a model call's budget |
| 10-5 | Round 2 (final): audit SOUND WITH FIXES, red team DO NOT IMPLEMENT (blocker: lone surrogate leaks text via raw UnicodeEncodeError). Ruled fixes: refuse non-UTF-8 strings, the store wraps every exception; level re-check inside the snapshot; retrieval engine with hide_parameters=True; PydanticCustomError rebuild; U5 depends on U1. No round 3 | Each blocker or major has a deterministic fix with a named test, so parking is not warranted (G7) |
| 10-6 | Wave 1 built and committed (U1-U4, 4 commits; gate 1162 passed / 2 AFI-data skips). Rulings during build: U3's positional RRF ranks for duplicates accepted; non-finite floats in citation/metadata to be refused at validation (follow-up after the build); recorded limit: `simple` full-text does not match Arabic prefixed forms (و/ال), vector side covers meaning — input for #48 and #18 | Keep wave file lists intact; limits stated, not hidden |
| 8-11 | PR #100 merged by the repository owner (a15c295); verified on main by content; GitHub #8 closed by the merge; kata 65z1 closed; worktree removed | — |
