# Move the demo-output `.gitignore` check out of the in-image suite

- **Issue:** #123 (kata `ymgv`)
- **Status:** Draft
- **Kind / product:** ops (bug) · platform
- **Modules touched:** `platform/modules/proc_importers/tests` (test only), `platform/ops_tests`,
  `platform/app/cli.py` (one literal named as a constant)
- **Plan item:** none
- **Base:** `origin/main` at `a7a771e`
- **Date:** 2026-11-28

## Context

`test_demo_output_folder_is_ignored_by_git` protects one thing: the pseudonymised demo set written by
`python -m app.cli demo-data` must never be committed. It does so by reading the repository's `.gitignore`.
The platform image is built from an allowlisted context that does not contain `.gitignore`, so when the
suite runs inside the image the test raises `FileNotFoundError: /srv/.gitignore`. In a checkout and in CI
the file is there and the test passes, which is why it went unnoticed.

The fix must keep the protection real where it can be checked (a checkout and CI), and make the in-image
suite pass with skips forbidden, without adding `.gitignore` to the image only to satisfy a test.

## Current state

- `platform/modules/proc_importers/tests/test_demo.py:112-114`: the test reads
  `resolve(Path(".gitignore"))` and asserts the exact line `data/rassed/demo/` is present. No marker, no
  fallback.
- `platform/kernel/config.py:21` `REPO_ROOT = Path(__file__).resolve().parents[2]`, `:33-35` `resolve()`
  joins a relative path to it. In the image the editable install keeps `REPO_ROOT = /srv`
  (`platform/Dockerfile:16`), so the path is `/srv/.gitignore`.
- `.gitignore:16` holds `data/rassed/demo/`.
- `platform/Dockerfile:10-22` copies only `platform/{pyproject.toml,conftest.py,app,kernel,modules,scripts}`,
  `data/rassed/rules` and `eval`. The root `.dockerignore:3-11` admits the same eight paths after `*`.
  `platform/ops_tests/test_contexts.py:37-47` pins that exact list, and `:135-147` fails on any difference.
- The writer: `platform/app/cli.py:140-141` registers `demo-data --out` with default
  `Path("data/rassed/demo")`; `platform/modules/proc_importers/demo.py:28` `DEFAULT_OUT`; `demo.py:111-118`
  refuses AFI's own data folders. The writer knows nothing about git, and git is not installed in the
  image (`python:3.12-slim`, no apt line in the Dockerfile).
- `platform/ops_tests/` is not copied into the image (no COPY line, not admitted by `.dockerignore`), yet
  CI collects it: `.github/workflows/tests.yml:18` runs from `platform/`, `:43` `pytest -rs`, with
  `platform/pyproject.toml:51` `testpaths = ["."]`. Its tests locate the repository with
  `REPO = Path(__file__).resolve().parents[2]` and read repository files directly
  (`test_contexts.py:14`, `test_commands.py:10`, `test_compose.py:11`): it is already the repository-level
  suite.
- Skips: `.github/workflows/tests.yml:15` sets `AFI_TESTS_FORBID_SKIPS: "1"`;
  `platform/kernel/pytest_skip_gate.py:41-53` fails the session on any skip without the `afi_data` keyword.
- Precedent: `platform/modules/inference/tests/test_settings.py:53-64` falls back to "same names, empty
  values" when `.env.example` is absent. That fits a test that needs the template's names as input; it
  does not fit a test whose only assertion is about the repository file itself.

**Sweep for the same defect** (every test under `platform/` that opens a file outside `platform/`,
`data/rassed/rules`, `eval/`):

| Test | Reads | In the image |
| --- | --- | --- |
| `modules/proc_importers/tests/test_demo.py:112-114` | `.gitignore` | **fails** (the issue) |
| `modules/identity/tests/test_settings_documented.py:14-16, 22-26, 35-38` | `.git`, `.env.example`, `README.md` | passes (returns early when absent) |
| `modules/identity/tests/test_session_ref.py:161-163` | `.git`, `.env.example` | passes (returns early) |
| `modules/inference/tests/test_settings.py:53-57` | `.env.example` | passes (fallback branch) |
| `modules/proc_importers/tests/test_demo.py:92`, `test_synthetic.py:127-132` | `data/rassed` as a path, not read | passes (folder exists in the image) |
| `test_importers.py`, `proc_contracts/tests/test_locations_afi.py`, `test_plan_matching_afi.py`, `test_demo.py:125` | AFI's clean/raw files | skipped with `afi_data`, allowed |
| `platform/ops_tests/*` | `.dockerignore`, Compose, README, scripts | not in the image |

Only `test_demo.py:112-114` fails in the image. The sweep was by grep (no execution); the dispatcher's
in-image run is the confirmation.

**What does not exist**

- No marker, env var or conftest logic that tells a test it runs in the image; no `collect_ignore`.
- No test reproduces "module tests run with no repository files around them".
- No CI job runs the suite inside the built image; it is run by the pipeline's `image-tests.sh`, outside
  this repository's CI.
- No git awareness in the demo writer, and no git binary in the image.

## Approach

Option (a): the `.gitignore` check is a repository fact, so it moves to `platform/ops_tests/`, the suite
that holds repository-level checks, runs in CI from a checkout on every push, and is excluded from the
image by construction (the allowlist). The in-module test is deleted. Nothing is added to the image and
`test_contexts.py` does not change.

The moved check asks git itself instead of matching strings. It takes the folder from the code (the
CLI's default, extracted into the named constant `DEMO_DATA_OUT` in `platform/app/cli.py`). It then runs
`git check-ignore -v --no-index` on each file the writer produces inside that folder: `clean/tenders_2026.json`
and `clean/plan_2026.json` (from `demo.py:122-143`), plus `DEMO.md` at the folder root. The check runs in
the repository the test lives in. Each path must come back ignored (exit 0), and the deciding rule
reported by `-v` must not be a negation. If git is missing or there is no work tree (exit 128), the test
fails with a clear message and does not skip. `ops_tests` runs only in a checkout and in CI, and both
have git. A probe of git's behaviour on main's `.gitignore` confirms this: with `!/data/rassed/demo/`,
`!data/rassed/*` or `!**/demo/` appended, `check-ignore` returns exit 1 for a file in the folder; without
them it returns exit 0 and reports `.gitignore:16:data/rassed/demo/`.

A regression test, also in `ops_tests`, reproduces the defect without Docker: it copies the admitted
paths of the root `.dockerignore` into a temporary folder (the same layout as `/srv`), checks that
`kernel.config.REPO_ROOT` resolves to that folder in a subprocess, and runs
`modules/proc_importers/tests/test_demo.py` there. Before the fix it fails with the `FileNotFoundError`;
after it passes.

**Rules:**

1. Git ignores every file the demo writer produces under the CLI's default output folder, checked on
   every CI run. `ops_tests/test_gitignore.py::test_demo_output_folder_is_ignored_by_git` fails if git
   does not ignore one of them. `::test_check_rejects_reincluding_rules` proves the check bites on
   re-including rules. `::test_check_follows_the_cli_default` proves the folder comes from the code.
2. `proc_importers`' demo tests need no repository file the image does not ship:
   `ops_tests/test_image_tree.py` fails if any of them errors or skips in an image-shaped tree.
3. The regression test is never vacuous: it fails if the copied code resolves `REPO_ROOT` anywhere other
   than the temporary tree.

Rejected: (b) an in-place "no repository here" branch. The only true thing to assert in the image would
be about the writer's git behaviour, and the writer has none (`demo.py`, `cli.py:23-35`); adding a git
check to the writer is a feature change for a test bug, and git is absent from the image anyway. Adding
`.gitignore` to the image has no reason of its own. A skip is forbidden by CI.

## Work units

### U1: move the check to ops_tests, add the image-tree regression test

- **Module:** `platform/ops_tests` and `platform/modules/proc_importers/tests`
- **Depends on:** none
- **Files:** `platform/ops_tests/test_image_tree.py` (new), `platform/ops_tests/test_gitignore.py` (new),
  `platform/modules/proc_importers/tests/test_demo.py`, `platform/app/cli.py` (one constant). Nothing else.
- **Change, in this order:**
  1. Write `platform/ops_tests/test_image_tree.py`, with a module docstring saying it rebuilds the image's
     file layout without Docker.
     - `REPO = Path(__file__).resolve().parents[2]`, the same as the other `ops_tests` files.
     - Read the admitted paths from `REPO / ".dockerignore"`: the non-comment lines starting with `!`,
       with the `!` stripped, as `test_contexts.py:142` does. Assert the list contains `platform/modules`
       and `platform/kernel`, so a renamed file cannot make the test vacuous.
     - Copy each admitted path into `tmp_path` at the same relative path, with `shutil.copytree` for
       folders (ignore `__pycache__`, `*.egg-info`, `.pytest_cache`) and `shutil.copy2` for files.
     - Assert `(tmp_path / ".gitignore")` does not exist.
     - Run `subprocess.run([sys.executable, "-c", SCRIPT, str(tmp_path)], cwd=tmp_path / "platform",
       env={**os.environ, "PYTHONPATH": str(tmp_path / "platform")}, capture_output=True, text=True,
       timeout=300)`. `SCRIPT`:
       - imports `kernel.config`;
       - exits with code 3 and a message if `kernel.config.REPO_ROOT.resolve() != Path(sys.argv[1]).resolve()`;
       - otherwise exits with `pytest.main(["-p", "no:cacheprovider", "-rs", "-m", "not afi_data",
         "modules/proc_importers/tests/test_demo.py"])`.
     - Assert `returncode == 0`, with stdout and stderr in the message, and assert `"skipped"` is not in
       stdout.
     - Name the test `test_demo_tests_pass_without_repository_files`.
  2. Run it against the unchanged `test_demo.py` and record in the report that it fails with
     `FileNotFoundError` on `.gitignore`. This is the regression evidence the issue asks for.
  3. In `platform/app/cli.py`, add the module constant `DEMO_DATA_OUT = Path("data/rassed/demo")` above
     `main`. Use it as the `default=` of `demo-data --out` (today the inline literal at `cli.py:141`).
     Change nothing else; the help text stays as it is.
  4. Write `platform/ops_tests/test_gitignore.py`, with a module docstring saying it holds
     repository-level ignore checks that need a git checkout. They never skip and never run in the image.
     - `REPO = Path(__file__).resolve().parents[2]`.
     - `DEMO_FILES = ("clean/tenders_2026.json", "clean/plan_2026.json", "DEMO.md")`.
     - Add a helper `ignore_problems(repo: Path) -> list[str]`.
       - It reads `app.cli.DEMO_DATA_OUT` at call time (`import app.cli` at module top, attribute access
         inside), so a monkeypatch takes effect.
       - For each file it runs `["git", "-C", str(repo), "check-ignore", "-v", "--no-index", "--",
         f"{out.as_posix()}/{name}"]` with `capture_output=True, text=True`.
       - `FileNotFoundError` (no git) calls `pytest.fail("git is required for repository checks ...")`.
       - Exit 128 calls `pytest.fail` with git's stderr ("not a git work tree").
       - Exit 1 records "<path> is not ignored".
       - Exit 0 parses the pattern between the second `:` and the tab of the `-v` output. A pattern
         starting with `!` records "<path> decided by negation <rule>".
     - `test_demo_output_folder_is_ignored_by_git`: `assert ignore_problems(REPO) == []`.
     - Add a fixture `scratch_repo(tmp_path)` that runs `git init -q` in `tmp_path` and copies the real
       `REPO / ".gitignore"` there. No commit is made, so no git identity is needed.
     - `test_check_rejects_reincluding_rules`: parametrized over `"!/data/rassed/demo/"`,
       `"!data/rassed/*"` and `"!**/demo/"`. Append the rule to the scratch `.gitignore` and assert
       `ignore_problems(scratch)` is non-empty.
     - `test_check_passes_on_the_real_rules_in_a_scratch_repo`: the unparametrized control. The scratch
       repo with the unchanged copy gives `[]`, so the counter-examples fail because of the rule and not
       the setup.
     - `test_check_follows_the_cli_default`: `monkeypatch.setattr(app.cli, "DEMO_DATA_OUT",
       Path("data/rassed/public-demo"))`, then assert `ignore_problems(scratch)` is non-empty, using the
       scratch repo with the unchanged `.gitignore`.
     - Add a one-line comment naming the writer (`python -m app.cli demo-data`).
  5. Delete `test_demo_output_folder_is_ignored_by_git` from `test_demo.py`. Keep its imports, since
     `Path` and `resolve` are still used at `:92`.
  6. Re-run `test_image_tree.py`. It now passes.
- **Tests:**
  - `ops_tests/test_image_tree.py::test_demo_tests_pass_without_repository_files` fails before step 5 and
    passes after.
  - In `ops_tests/test_gitignore.py`:
    - `::test_demo_output_folder_is_ignored_by_git` passes on main.
    - `::test_check_rejects_reincluding_rules[...]` covers 3 cases, each failing the check.
    - `::test_check_passes_on_the_real_rules_in_a_scratch_repo` is the control.
    - `::test_check_follows_the_cli_default` covers a patched default that is not ignored.
    - None of them edits the real `.gitignore`.
  - `app/tests/test_cli_demo_data.py` stays green, since the default value is unchanged.
- **Done when:** `cd platform && pytest -rs ops_tests modules/proc_importers app/tests/test_cli_demo_data.py`
  and `lint-imports` are green, `git diff --stat` touches only the four files, and `.gitignore` is
  unchanged.

## Dispatch waves

| Wave | Units | Why |
| --- | --- | --- |
| 1 | U1 | Single unit |

## Test strategy

- Spec: the issue's "Done when" asks for two things. The in-image suite must pass with skips forbidden
  (the dispatcher's in-image run, plus `test_image_tree.py` reproducing it in CI without Docker). The
  demo folder must stay protected from being committed (`test_gitignore.py`, collected by CI's
  `pytest -rs` from `platform/`).
- CI still runs the moved check: `.github/workflows/tests.yml:18` sets `working-directory: platform` and
  `:43` runs `pytest -rs`, with `testpaths = ["."]` (`platform/pyproject.toml:51`). `ops_tests/` is
  collected today: `test_contexts.py` and the other files run there.
- The subprocess run inherits CI's environment, including `AFI_TESTS_FORBID_SKIPS` and the database and
  Redis URLs. `-m "not afi_data"` plus the `"skipped"` assertion keeps the result independent of whether
  AFI's files are present.
- Commands: `cd platform && lint-imports && pytest -rs`, then the dispatcher's full in-image run with
  `AFI_TESTS_FORBID_SKIPS=1`.

## Edge cases

- The editable install resolving `kernel` to the real checkout instead of the copy would make the
  regression vacuous. The `REPO_ROOT` probe exits 3, so the test fails instead of passing.
- Any later rule that re-includes the folder (anchored, wildcard or `**`) is judged by git itself. Exit 1
  and a deciding `!` rule both fail the check. A negation git cannot honour (a file under an excluded
  folder) may still be reported as the deciding rule. That makes the check fail in the safe direction.
- `git check-ignore` without `--no-index` reports nothing for tracked files. `--no-index` makes the
  answer depend on the rules only.
- A local run where the developer holds AFI's files still deselects the `afi_data` test, so the result
  does not depend on the machine.
- Windows checkouts: `Path` comparisons use `resolve()`. CI is Linux.

## Project rules

- **Numbers from code, humans decide, citations, languages:** not touched. The change is to tests, plus one constant that keeps the CLI default's value.
- **Data protection:** the copied tree contains only the image allowlist (no `data/rassed/raw|clean`).
  The subprocess reads nothing under `data/` beyond `rules`, and the synthetic set comes from
  `platform/conftest.py`. No model call.
- **No API key in the repo:** none is added.
- **Module boundaries:** `ops_tests` is outside import-linter's root packages, and `test_demo.py` loses a
  test and gains no import. `lint-imports` is unchanged.

## Interaction surface

- `platform/ops_tests/test_contexts.py:37-47`: the allowlist pins are unchanged, because the image
  context is not modified. The new test reads the same `.dockerignore`, read-only.
- The image, `docker-compose.yml` and `.github/workflows/`: not touched. The token cannot push workflows,
  and none is needed.
- `platform/app/cli.py:141`: the inline default becomes the constant `DEMO_DATA_OUT`, with the same value
  and behaviour. `app/tests/test_cli_demo_data.py` passes `--out` explicitly and is unaffected. Nothing
  else reads the literal. `demo.py:28` `DEFAULT_OUT` is a separate constant the CLI does not use, and it
  is left alone.
- `ops_tests` imports `app.cli`, whose top-level imports are the standard library only (`cli.py:1-6`).
  `ops_tests` is outside import-linter's root packages.
- Checked and unaffected: no other consumer of `test_demo_output_folder_is_ignored_by_git`.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: the identity tests (`test_settings_documented.py:22-26, 35-38`, `test_session_ref.py:161-163`)
  return early when `.env.example` or `README.md` is absent. They pass in the image but check nothing
  there, the "vacuous" pattern the ruling discourages. They are not broken, so they are out of scope.
  Suggested follow-up: move their repository assertions to `ops_tests` the same way.
- Non-blocking: the in-image run lives outside this repository's CI. A CI job that runs the suite in the
  built image would catch this class of defect directly, but it needs a workflow change the token cannot
  push. Suggested follow-up issue.
- Open blocker issues: none.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` green, with `AFI_TESTS_FORBID_SKIPS=1` and the
   services up.
2. The full suite inside the built image with `AFI_TESTS_FORBID_SKIPS=1`: no `FileNotFoundError`, no
   unexpected skip.
3. Regression after merge: `ops_tests/test_image_tree.py` failing means a demo test started reading a
   file the image does not ship. `ops_tests/test_gitignore.py` failing means the demo folder is no longer
   ignored.

## Out of scope

- Changing the image allowlist or adding `.gitignore` to it.
- Teaching the demo writer about git.
- Running the whole in-image suite in the image-shaped tree in CI. It would double CI time and share the
  database with the main run, so the regression is scoped to the defect.
- The vacuous identity checks and an in-image CI job (follow-ups above).

## Design review

Round 1, `gpt-6.1-sol` at effort `max`.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** SOUND WITH FIXES.
- **Raised and fixed, both by both reviewers:**
  1. *Effective negations escape the string check.* `!/data/rassed/demo/`, `!data/rassed/*` and
     `!**/demo/` re-include the folder and passed the prefix test. Now git judges:
     `check-ignore -v --no-index` on the writer's files, which must be ignored with no deciding negation.
     The test fails if git or the work tree is missing.
     `test_check_rejects_reincluding_rules` runs the three counter-examples in a scratch repository with
     the real `.gitignore` copied in, beside a passing control. The planner checked git's exit 1 for each
     by hand.
  2. *Protection disconnected from the writer's default.* The default becomes `app.cli.DEMO_DATA_OUT`,
     and the check reads it at call time. `test_check_follows_the_cli_default` patches it to an unignored
     folder and expects failure.
- **Raised and rejected:** none.
- **Could not be checked:** the reviewers could not run the proposed tests or the in-image suite (the
  sandbox was read-only). The dispatcher's in-image run covers this.
