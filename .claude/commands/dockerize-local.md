Build the platform image from a checkout, start the stack with Docker Compose, run the import rules and the full test suite inside the image, smoke-test the API, and report. Use when asked to "dockerize", to run the app locally in containers, or to test a branch's built image; `/implement-plan` and `/work-issue` call it before anything is shipped.

Arguments in `$ARGUMENTS`: an optional path to the checkout to build (a worktree from `/plan-issue`, default the repository root), and optional flags `--keep` (leave the stack running) and `--no-tests` (start the stack only).

The stack is the root `docker-compose.yml`: `postgres` (pgvector), `redis`, `api` and `worker`, the last two from `platform/Dockerfile`. This command changes no file in the repository. If the compose file or the Dockerfile is wrong, report it; do not edit them here.

**Run the script first.** `bash .claude/skills/implement-plan/image-tests.sh <checkout> [--keep]` performs steps 1 to 8 below and prints the evidence: commit built, project and ports, service states, smoke-test codes, the import contracts, the pass, fail and skip totals with skip reasons. Run it as a background Bash call (the build takes minutes). Exit 0 means the image tests passed, 1 means a check failed (the full log path is printed), 4 means Docker is unavailable, which is a stop. The steps are written out for reading, and for when the script itself needs fixing.

Steps:

1. **Find Docker, and stop if it is not running.** Try `docker version`. On WSL without Docker Desktop integration, the client is at `"/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe"`; use that as `DOCKER` if plain `docker` is missing. If the client cannot reach the daemon, tell the user to start Docker Desktop (and enable WSL integration for this distro), then stop. **Do not skip the tests and do not report them as passed.**

2. **Pick an isolated project name and ports**, so this stack never collides with another checkout's stack:
   - `P=afi-<folder name of the checkout>` in lowercase, for example `afi-issue-42-stored-alerts`; the root checkout uses `afi-main`.
   - Find free host ports and export them for Compose: `POSTGRES_HOST_PORT`, `REDIS_HOST_PORT`, `API_HOST_PORT` (defaults 5433, 6379, 8000). Check with `$DOCKER ps --format '{{.Names}} {{.Ports}}'` and pick the next free number when one is taken.
   - Both stacks tag the image `afi-platform:dev`. Building here retags it, so say that a stack started earlier from another checkout must be rebuilt before it is trusted again.

3. **Environment file.** Compose reads `.env` if present and works without it. A worktree has none, which is fine for tests. Never print the contents of `.env`, never copy secrets into a worktree, and never write keys into the compose file.

4. **Build from the checkout** (the first build installs OR-Tools and takes a few minutes; run it in the background and wait):
   `cd <checkout> && $DOCKER compose -p $P build` (every service that has a build section, not only `api`, so a cached image never hides a broken Dockerfile)
   The build uses only committed and uncommitted files of that checkout, and `.dockerignore` keeps AFI's data out of the image. A failed build is the result: report the last lines and stop.

5. **Start the stack:** `$DOCKER compose -p $P up -d` then `$DOCKER compose -p $P ps`. Every service must be `running`, and `postgres` healthy; none `restarting`. For one that is not, read `$DOCKER compose -p $P logs --tail=40 <service>`.

6. **Smoke-test the API** on the chosen port: `curl -s http://localhost:$API_HOST_PORT/health` must answer 200 with a JSON status per module, and `/docs` must answer 200. Report the module statuses. On a fresh database with no AFI import, the overall status is `degraded` because `proc_contracts` reports `down` and `proc_importers` reports `degraded`; that is the known baseline (verified on `main`, 27 Nov 2026), and stubs are fine. Any other module that is `down` or `degraded`, or a baseline module that changes, is a finding.

7. **Run the checks inside the image** (skip under `--no-tests`). The image holds the code and its runtime dependencies but neither the test tools nor `conftest.py`, so add them for this one container only:

   ```bash
   $DOCKER compose -p $P run --rm --user root \
     -v ./platform/conftest.py:/srv/platform/conftest.py:ro \
     api sh -c "pip install -q -e '.[dev]' && lint-imports && pytest -rs -p no:cacheprovider"
   ```

   This runs against the PostgreSQL and Redis of this stack, so tests marked `integration` run here. Report the output **verbatim**: the three import contracts, the pass, fail and skip counts, and every skip reason. Tests marked `afi_data` are skipped unless AFI's files are mounted; say how many were skipped and why, never call a run with skips "fully tested".

8. **Tear down** unless `--keep`: `$DOCKER compose -p $P down -v`. With `--keep`, tell the user how to stop it later: `docker compose -p $P stop`, `start`, `down` (keeps the database volume), `down -v` (wipes it).

9. **Report:** the checkout and commit built (`git -C <checkout> rev-parse --short HEAD`, and whether the tree was dirty), the project name and ports, the smoke-test results, the verbatim test output, and anything that failed with its log lines.

Notes:
- The image copies the code at build time; there is no live reload. Rebuild after every code change before re-running the tests.
- `web/`, `widget/` and `mobile/` are excluded from this image by `.dockerignore`. Until a web image exists, front-end checks are not covered here; say so when `web/` changed.
- Never mount `data/rassed/raw` or `data/rassed/clean` from the main checkout without the user asking for it in this conversation.
