# Docker images, full Compose stack and CI image builds

- **Issue:** #17 (kata `d52e`)
- **Status:** Draft, revised after audit round 1
- **Kind / product:** ops · platform
- **Modules touched:**
  - `platform/Dockerfile`
  - `platform/app`: three new files, one route in `api.py`, one policy line in `access.py`
  - `platform/ops_tests` (new)
  - `docker/postgres`
  - `docker-compose.yml`, `.dockerignore`, `.env.example`
  - `web/`: image, health route, widget placeholder, one config line
  - `scripts/docker/` (new)
  - `README.md` (one new section) and `docs/docker.md` (new)
- **Plan item:** S1-12 (`docs/PLAN.md:92`) · phase 1 · wave 1
- **Base:** `origin/main`. The branch was cut at `5b2872d`. Evidence below was re-checked on `origin/main`
  `26876fe`, after #108 and #109 merged; those merges touch none of this plan's files, and in `README.md` only
  the heading line numbers moved. The dispatcher rebases before the build.
- **Date:** 2026-11-27

## Context

The issue asks for:
- one platform image (entry points `api`, `worker`, `voice`);
- one `web` image that also serves the widget script;
- a Compose stack with PostgreSQL (PostGIS, pgvector), Redis and Fuseki;
- images built in CI;
- no data baked into any image.

It is done when "`docker compose up` starts both products on a clean machine and one command loads the data".
The mobile app stays outside any image.

Half of this exists: a platform image, a PostgreSQL image and a Compose file with `postgres`, `redis`,
`migrate`, `api` and `worker`. Missing are the `web` image, the `voice` and `fuseki` services, application
health checks, a data command, and any image build in CI.

Two defects also show up on this machine:
- Every checkout tags the same `afi-platform:dev`, so a concurrent build from another branch overwrote the
  tag and a test run exercised the wrong code.
- `api`, `worker` and `migrate` each carry the same `build:`, so one `compose build` builds one image three
  times at once and races in Docker's snapshot store.

The dispatcher's `image-tests.sh` works around both. This plan fixes both at the source.

The decision-maker's rulings are binding. They are referenced as R1 to R9 (before planning) and A1 to A9
(after audit round 1; see Design review). The most consequential:
- CI workflow files cannot be pushed from here (R1). CI image builds are delivered as a script plus the exact
  workflow change for the owner, and the pull request is "Part of #17".
- The data command's guard must be unforgeable from the connection string (A1).
- No build context may ever receive a real file it should not, including during its own check (A2).

The repository is treated as public: no AFI data, no personal data, no secret anywhere in this work.

## Current state

Evidence is from `origin/main` (`26876fe`).

**Compose and images**
- `docker-compose.yml:1-16`: the `x-platform` anchor carries `build:` (context `.`, `platform/Dockerfile`),
  `image: afi-platform:dev` (`:5`), `env_file` `.env` with `required: false` (`:6-8`), and a mount
  `./data/rassed:/srv/data/rassed:ro` (`:16`).
  - `migrate` (`:45`), `api` (`:53`) and `worker` (`:66`) all merge it. That gives three builds of the same
    image: the race.
- `docker-compose.yml:22`: `afi-postgres:dev`.
- `docker-compose.yml:28` and `:39`: ports are published on all host interfaces.
- `docker-compose.yml:32`: the PostgreSQL health check is `pg_isready` over the Unix socket.
- `docker-compose.yml:37`: `redis:7-alpine`, unpinned.
- Health checks exist only on `postgres` and `redis`. There is no `voice`, `web`, `fuseki` or data service.
- `platform/Dockerfile`:
  - `:5`: `FROM python:3.12-slim`, unpinned.
  - `:10-14`: copies `pyproject.toml`, `app`, `kernel`, `modules`, `scripts`.
  - `:16`: an editable install, which keeps `kernel.config.REPO_ROOT` at `/srv` (`platform/kernel/config.py:21`).
  - `:18`: copies `data/rassed/rules`. `:20`: copies `eval`.
  - `:22`: `chown -R afi /srv`, so the runtime user can rewrite the code. `:23`: `USER afi`.
  - No `HEALTHCHECK`.
- The `docker-compose.yml:16` mount **shadows the rules baked in** at `platform/Dockerfile:18`.
- `docker/postgres/Dockerfile:5`: `FROM postgis/postgis:16-3.6` (tag only). `:6-9`: installs pgvector and
  removes the base PostGIS init script. The `docker/postgres` context has **no ignore file**.
- `.dockerignore:1-16` is a denylist, and its `.env` rule covers the context root only.
- `.gitattributes`: `* text=auto eol=lf`.

**Entry points and health**
- `platform/app/api.py:23`: `MODULES` (13). `:49`: `module_health(name)`. `:60`: one `/health/<name>` route
  per module.
- `platform/app/api.py:65-70`: `/health` returns `{"status": "ok"|"degraded", "modules": {name: status}}`,
  HTTP 200 **even when a module is `down`**, and never checks the database or the migrations.
- `platform/app/access.py:28-32`: `POLICY` maps each route to a rule. `/health` and `/health/<module>` are
  `PUBLIC`. Every route needs an entry.
- `platform/kernel/db.py:21`: `db_available()` is `SELECT 1` and passes on an unmigrated database. `:12`:
  `connect_timeout` 3.
- `platform/kernel/migrations/__init__.py`:
  - `:97-107`: `current(database_url=None, owners_=None, *, engine=None) -> dict[str, str | None]`,
    read-only; `None` when an owner's version table is absent.
  - `:110-117`: `heads(owners_=None) -> dict[str, str]`, from the scripts; it raises on more than one head
    per owner.
  - `:40`: `owners()`.
- Module health with no provider key and no database, measured on an `origin/main` snapshot:
  - `ok`: inference, language, retrieval, identity, proc_rules, proc_or.
  - `stub`: voice, insights, proc_legal.
  - `degraded`: proc_importers, because there are no clean files (`platform/modules/proc_importers/service.py:83-88`).
  - `down`: guards, audit, proc_contracts. These need the database. Guards reads a digest key that its
    migration creates (`platform/modules/guards/migrations/guards_0002_mapping_and_egress.py:95`).
  - No module needs a provider to be up.
- `platform/app/worker.py:20`: `celery = Celery("afi_platform", ...)` on `REDIS_URL`, default queue. `:60-62`:
  the task `platform.ping` returns `"pong"`. `-B` writes `celerybeat-schedule` in the working directory.
- `platform/app/api.py:30-34`: `identity.ensure_super_admin()` returns `not_configured` when the super-admin
  email and password are empty (`.env.example:25-26`), and seeds the account when both are set
  (`platform/modules/identity/service.py:155-179`).
- Identity over HTTP (`platform/modules/identity/adapters/http.py`):
  - `:90`: `POST /auth/login` sets the session cookie (`:98`).
  - `:132`: `POST /admin/invitations` (super_admin) returns the invitation `token` (`:144`).
  - `:119`: `POST /auth/invitations/accept` takes `token`, `display_name` and `password`.

**Data loading**
- `platform/modules/proc_importers/contract.py:13-20`: `ImportReport(as_of, regenerated_from_raw,
  tender_lots, plan_items, ...)`.
- `platform/modules/proc_importers/contract.py:23`: `import_afi(from_raw=False)` reads
  `RASSED_DATA_DIR/clean/{tenders_2026,plan_2026}.json`.
  - With `from_raw`, it first regenerates `clean/` from `raw/suivi_ao_2026.xlsx` and
    `raw/plan_previsionnel_2026.xlsx`, **writing into `RASSED_DATA_DIR/clean`**
    (`platform/modules/proc_importers/service.py:33`).
  - It replaces `proc_contracts.tender_lots` and `plan_items` in one transaction
    (`platform/modules/proc_contracts/adapters/sql.py:132-140`).
- `platform/modules/proc_importers/contract.py:35`: `write_synthetic_dataset(data_dir, as_of=None)` writes
  workbooks, clean JSON and `SYNTHETIC.md`. It is deterministic: 21 lots, 11 plan items.
- `platform/conftest.py:32-41`: points `RASSED_DATA_DIR` at a synthetic folder and clears `get_settings`.
- `platform/kernel/testing.py:160`: `temporary_database()`. `:123`: `configured_database(url)`.
  `platform/modules/proc_importers/tests/test_importers.py:24-36` shows the migration pattern on a temporary
  database.
- Nothing identifies a database as the stack's own.

**Web and widget**
- `web/`:
  - `package.json`: Next 16.4.6 (from the lockfile).
  - Tracked top level: `.env.example`, `.gitignore`, `.npmrc`, `README.md`, `app/`, `components/`, `i18n/`,
    `lib/`, `messages/`, `next.config.ts`, `package-lock.json`, `package.json`, `proxy.ts`, `public/`,
    `tests/`, `tsconfig.json`, `vitest.config.ts`.
  - `next.config.ts`: no `output: "standalone"`.
  - `lib/api.ts:13`: `API_URL` is read server-side at run time. There is no `NEXT_PUBLIC_*`.
  - `proxy.ts:19`: the matcher covers `/`, `/(fr|ar)/...` and `/(rassed|dalila|admin|sign-in)/...`. Without a
    session cookie it redirects **before any page renders**.
- `web/lib/access.ts:14-24`: area `rassed` is for procurement roles, `dalila` for `dalila_admin`/`afi_agent`,
  and `admin` only for `super_admin`. **A super admin opens neither product.**
- `web/app/[locale]/(rassed)/rassed/page.tsx`:
  - `:23`: loads `/tenders` and `/alerts`.
  - `:42-44`: renders `dashboard.inProgress` and `dashboard.ofTotal` (total = lot count).
  - `:28`: renders `dashboard.unavailableTitle` when the API fails.
- `web/app/[locale]/(dalila)/dalila/page.tsx:4-5`: renders `pages.dalila`.
- The texts are in `web/messages/fr.json`.
- `web/app/[locale]/layout.tsx:4`: `next/font/google` fetches fonts at build time.
- There is no web Dockerfile and no web health route. `widget/` and `mobile/` are README placeholders.

**CI and tests**
- `.github/workflows/tests.yml:21-23`: `docker compose up -d --wait postgres redis`, on the defaults
  (`localhost:5433` and `:6379`, `:13-14`).
- `.github/workflows/tests.yml:15`: `pytest -rs` runs with `AFI_TESTS_FORBID_SKIPS=1`. Any skip other than
  `afi_data` fails.
- `platform/pyproject.toml`: `testpaths ["."]`, markers `integration`/`afi_data`/`redis`, import-linter roots
  `app`/`kernel`/`modules`, PyYAML available.
- No test reads any Docker file.

**Machine facts verified while planning (Docker Desktop client 29.2.1, Compose v5.0.2)**
- `secoresearch/fuseki:5.2.0` exists:
  - index digest `sha256:7f0529c7870e2d4119fc3a654ac3df051618fc19b3da72fa8894d3bc6b31dd37`;
  - UID 9008, `FUSEKI_BASE=/fuseki-base`;
  - `wget` present, `curl` absent;
  - `/$/ping` answered within 10 s.
  - Its entrypoint prints a generated admin password when `ADMIN_PASSWORD` is empty.
- Pinned digests:
  - `python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`
  - `node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb`
  - `redis:7.4.12-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe`
  - `postgis/postgis:16-3.6@sha256:d07ce3f06f657b6516c7511412232e97174d7e9dcf4c9fe520109b682b44a201`
- Compose:
  - A service with `image:` only and `pull_policy: never` starts from an image built by another service in
    the same `up`.
  - `up -d --wait` reached healthy with a one-shot service exiting 0.
  - Host port `0` gives an ephemeral port.
- Variables exported in WSL **do not reach `docker.exe`** unless they are listed in `WSLENV`.

**What does not exist**
- A `web` image, the `voice`/`fuseki` services, application health checks, or readiness.
- A data command, a real-versus-synthetic choice, or a database ownership guard.
- A Dalila loader (#25, open).
- A widget build.
- A CI image build, a build script, or tests of Docker files.
- Locked Python dependencies.

## Approach

Each guarantee is a rule with a named test that fails if it breaks. Test paths are relative to `platform/`
unless they start with `web/` or `scripts/`.

### 1. Image names, project names, one builder (R4, A7, A9)

- **Image names.** Every image we build is named by one variable: `afi-platform:${AFI_IMAGE_TAG:-dev}`,
  `afi-postgres:…` and `afi-web:…`. The default stays `dev`.
  Test: `ops_tests/test_compose.py::test_built_images_use_the_tag_variable`.
- **One builder per image.** `api` builds the platform image. `migrate`, `worker`, `voice` and `load` use
  `image:` with `pull_policy: never`. Test: `test_each_image_is_built_by_one_service`.
- **Per-checkout names.** `scripts/docker/checkout-env.sh [<checkout>]` prints
  `AFI_IMAGE_TAG=<slug>-<hash8>` and `COMPOSE_PROJECT_NAME=afi-<slug>-<hash8>`.
  - `<slug>`: the basename, lowercased; each run of characters outside `[a-z0-9]` becomes one `-`; leading and
    trailing `-` are stripped; the result is cut to 40 characters and stripped again; empty becomes
    `checkout`.
  - `<hash8>`: the first 8 hex characters of the SHA-256 of `pwd -P`.
  - Values match `^[a-z0-9][a-z0-9-]*$`.
  - Test: `ops_tests/test_build_files.py::test_checkout_env_is_stable_distinct_and_valid`. It covers the same
    basename in two places, a repeat run, `.hidden`, `---`, a non-ASCII name and a 100-character name.
- **One tag for build and smoke.** `build-images.sh` and `smoke.sh` both take the tag from `lib.sh`'s
  `resolve_tag`: `$AFI_IMAGE_TAG`, else `dev`, validated against `^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$`.
  - Both accept `--print-tag`, which prints the tag and exits before any Docker call.
  - `smoke.sh --no-build` checks that the three images exist. Otherwise it prints
    `IMAGE ABSENT: <ref>; run build-images.sh first` and exits 1.
  - Test: `test_build_and_smoke_resolve_the_same_tag`: unset, set, and invalid (both exit 1).
- **`docker.exe`.** `lib.sh` `pass_env` appends each variable name to `WSLENV` when the client is `docker.exe`.
- **How `image-tests.sh` should use this** (the dispatcher edits that script):

  ```bash
  if [ -x "$CO/scripts/docker/checkout-env.sh" ]; then
    export $("$CO/scripts/docker/checkout-env.sh" "$CO")      # AFI_IMAGE_TAG, COMPOSE_PROJECT_NAME
    P="$COMPOSE_PROJECT_NAME"
  else
    P="afi-$(basename "$CO" | ...)"                           # branches cut before this change
  fi
  export POSTGRES_HOST_PORT=0 REDIS_HOST_PORT=0 API_HOST_PORT=0 WEB_HOST_PORT=0
  export WSLENV="${WSLENV:+$WSLENV:}AFI_IMAGE_TAG:COMPOSE_PROJECT_NAME:POSTGRES_HOST_PORT:REDIS_HOST_PORT:API_HOST_PORT:WEB_HOST_PORT:AFI_ENV_FILE"
  ```

  Changes to the script:
  - Drop `COMPOSE_PARALLEL_LIMIT=1` and the retry.
  - Keep the tree checksum one more cycle.
  - Drop the `conftest.py` mount, which is now in the image.
  - `platform/ops_tests` is not in the image, so the in-image `pytest` neither collects nor skips it.

### 2. Build contexts can never carry a secret or AFI's data (R2, R8, A2)

- **Every context has an allowlist ignore file.** The contexts are `.` (platform), `web` and
  `docker/postgres`. Each ignore file:
  1. starts with `*`;
  2. admits named paths with `!`;
  3. ends with the shared **secret block**, which re-excludes nested secrets everywhere:

  ```
  **/.env
  **/.env.*
  **/*.pem
  **/*.key
  **/*.p12
  **/*.pfx
  **/id_*
  **/*.kdbx
  **/.git
  **/__pycache__
  **/*.pyc
  ```

  No tracked file in any context matches the block, except `web/.env.example`, which stays out anyway
  (checked with `git ls-tree`).
  - **Root admits:** `platform/pyproject.toml`, `platform/conftest.py`, `platform/app`, `platform/kernel`,
    `platform/modules`, `platform/scripts`, `data/rassed/rules`, `eval`.
  - **`web/.dockerignore` admits:** `package.json`, `package-lock.json`, `.npmrc`, `next.config.ts`,
    `tsconfig.json`, `proxy.ts`, `app`, `components`, `i18n`, `lib`, `messages`, `public`.
  - **`docker/postgres/.dockerignore` admits:** `Dockerfile`, `initdb/20-afi-stack-marker.sh`.
  - No Dockerfile-specific ignore file may exist, so the context-root file is always the one in force.
    Test: `test_no_dockerfile_specific_ignore_files`.
- **Dockerfiles copy named paths only.** No `COPY . .`, no `ADD`, and `COPY --from=` only from a stage of the
  same file. A layer can therefore only receive what the context admitted.
  Tests: `test_copy_sources_are_named_paths_or_own_stages`, `test_platform_copies_only_allowed_sources`,
  `test_web_copies_only_allowed_sources`.
- **One probe list, two checks.** `scripts/docker/context-probe-paths.txt` lists, per context, the paths that
  must be excluded (`deny`) and the canaries that must be included (`allow`). Deny paths include:
  - **Nested secrets the reviewers named (web context):** `app/.env.local`, `lib/.env.local`, `private.pem`,
    `app/zz/server.key`, `public/id_ed25519`.
  - **AFI's data (root context):** `data/dalila/afi.sql`, `data/dalila/zz-probe.csv`,
    `data/rassed/raw/zz-probe.xlsx`, `data/rassed/clean/zz-probe.json`, `data/rassed/DATA_NOTES.md`.
  - **Secrets at the root and nested (root context):** `.env`, `platform/.env`,
    `platform/modules/zz/.env.local`, `platform/app/private.pem`, `data/rassed/rules/.env`,
    `eval/zz/private.pem`.
  - **PostgreSQL context:** `.env`, `initdb/.env`, `initdb/key.pem`, `zz.sql`.
  - **Local state:**
    - web: `node_modules/zz/index.js`, `.next/zz`, `.env.example`, `tests/zz.test.ts`;
    - root: `.git/config`, `platform/ops_tests/zz.py`, `platform/.venv/zz`, `mobile/zz`, `widget/zz`,
      `docs/zz.md`.

  The two checks over this list:

  1. **Docker-free** (`ops_tests/test_contexts.py`, in CI). `ops_tests/dockerignore.py` reimplements Docker's
     matcher (moby `patternmatcher`) and evaluates each real ignore file against every listed path. Test ids
     carry the context and the path, for example `test_denied_path_is_excluded[web-app/.env.local]` and
     `test_denied_path_is_excluded[root-data/dalila/afi.sql]`. Matching follows Docker:
     - Lines are trimmed. Empty lines and `#` lines are skipped. A leading `!` marks an exception.
     - Each pattern is cleaned like Go `filepath.Clean`, leading `/` removed.
     - The pattern compiles to an anchored regex:
       - `**/` becomes `(.*/)?`, and a trailing `**` becomes `.*`;
       - `*` becomes `[^/]*`, and `?` becomes `[^/]`;
       - `[...]` passes through, `\` escapes, and other characters are literal.
     - A path is excluded when the **last** pattern that matches it **or any of its parent directories** is
       not an exception (`MatchesOrParentMatches`).
     - The matcher has its own tests, taken from Docker's documented examples
       (`ops_tests/test_dockerignore_matcher.py`).
  2. **With Docker, never on the real checkout** (`scripts/docker/check-contexts.sh`, run by
     `build-images.sh`). It builds a scratch **skeleton** in a fresh directory beside the checkout, on the
     same drive for `docker.exe`. Per context:
     - The skeleton holds the **real** ignore file and Dockerfile, copied, plus one decoy at every listed path,
       containing `decoy <ctx> <path>`.
     - From inside the skeleton context it runs
       `printf 'FROM scratch\nCOPY . /\n' | docker build -f - --output type=tar,dest=- .`.
     - It lists the tar. The check fails if any `deny` path is present, or any `allow` canary is absent. The
       canaries prove the check is not vacuous.
     - An `EXIT` trap removes the skeleton.
     - No real file can reach BuildKit through this check.
- **Real images are inspected** (`build-images.sh`):
  - the run-time user is not root, for platform and web;
  - `/srv/data` holds only `rassed/rules`;
  - there is no `.env*`, `*.pem` or `*.key` under `/srv` or `/app`;
  - `docker history --no-trunc` matches no `password|secret|token|api_key`.
- **What stays in the platform image** (R2, unchanged):
  - The rule catalogue: code-like configuration interpreted by `proc_rules`, versioned and tested with it.
    The shadowing mount is removed.
  - The invented evaluation sets, read by `python -m app.evaluation` and its tests, which ship in the image.
  - AFI's files never enter any context or image.

### 3. Health checks that do not lie (R8, A3)

- **API readiness: `GET /ready`.** It is public, has an entry in `POLICY`, and is backed by
  `platform/app/readiness.py`.
  - It answers 200 `{"ready": true, "failed": []}` only when all four checks pass. Otherwise it answers 503
    `{"ready": false, "failed": [...]}`, with names in this order: `database`, `migrations`, `redis`,
    `modules`.
  - The body never holds a URL, host, exception text or module detail.
  - The four checks:
    1. **database:** `SELECT 1` on `kernel.db.get_engine()` succeeds (3 s connect timeout).
    2. **migrations:** for every owner, `kernel.migrations.current(engine=...)` equals
       `kernel.migrations.heads()`. Read-only; `heads()` is cached per process. A missing version table, a
       different revision, or several heads fail. When `database` fails, `migrations` is reported failed too,
       without a query.
    3. **redis:** `PING` with 2 s socket timeouts.
    4. **modules:** every module's `health().status` is in `{"ok", "stub", "degraded"}`. `down` and any
       unknown value fail closed. `degraded` is accepted because on an empty database `proc_importers` reports
       it, and an unconfigured provider is a supported state (R8).
  - `/health` keeps its meaning: liveness plus details, always 200.
  - Tests: `app/tests/test_readiness.py` (U1).
- **The api container** runs `python -m app.healthcheck api`: `GET http://127.0.0.1:8000/ready` must answer
  200 within 8 s. The Compose `timeout` is 10 s.
- **Worker:** a task round trip. `python -m app.healthcheck worker` sends `platform.ping` on the worker's own
  default queue (`celery.conf.task_default_queue`) with `expires=5`, then awaits `"pong"` with
  `get(timeout=5)`, then calls `forget()`. The database must also be reachable.
  - A Celery control ping is **not** used: it answers even after task consumption is cancelled.
  - Test: `app/tests/test_healthcheck.py::test_round_trip_fails_after_consumer_cancelled_while_control_ping_answers`.
- **Voice:** `GET http://127.0.0.1:8001/health` returns 200, and Redis answers.
- **Web:** `/api/health` answers 200 only when `GET ${API_URL}/ready` answers 200 within 2 s, and 503
  otherwise. Tests: `web/tests/health.test.ts`.
- **PostgreSQL** is checked over TCP (`pg_isready -h 127.0.0.1`). The initdb server listens only on the socket.
- **One-shot services** (`migrate`, `load`) set `healthcheck: {disable: true}`, so they do not inherit the
  image's `HEALTHCHECK`. Test: `test_one_shot_services_are_migrate_and_load_only`.

### 4. One command loads the data (R3, A1, A4, A5)

The documented command is `docker compose run --rm load`, with optional `--json` and `--data-dir`.
- The `load` service has `entrypoint: ["python", "-m", "app.load_data"]` and `command: []`, so arguments after
  `load` append to it.
- It is in profile `tools`, depends on `postgres` (healthy) and `migrate` (completed), and mounts
  `${AFI_DATA_DIR:-./data/rassed}` read-only at `/srv/afi-data`.

The command is `platform/app/load_data.py`. Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | loaded |
| 1 | error |
| 2 | not the stack's database (no marker) |
| 3 | ambiguous data folder |
| 4 | connection options refused |

1. **Refuse connection options (A1).** Before connecting, exit 4 when:
   - the URL's query has an `options` or `service` key, in any case; or
   - the environment has a non-empty `PGOPTIONS` or `PGSERVICE`.

   Rule: no session-level setting can be injected into the connection that is checked.
   Tests: `test_url_with_options_is_refused`, `test_pgoptions_env_is_refused`.
2. **Read the marker from the catalogue, never from the session (A1).** The stack's PostgreSQL image runs
   `ALTER DATABASE <POSTGRES_DB> SET afi.stack = 'compose'` once, at volume creation, and PostgreSQL stores it
   in `pg_db_role_setting`. The command reads:

   ```sql
   SELECT s.setconfig FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase
   WHERE d.datname = current_database() AND s.setrole = 0
   ```

   - It accepts only when one element is exactly `afi.stack=compose`. Otherwise it exits 2 before any write.
   - `current_setting` is never used: a session option can set it, the catalogue it cannot.
   - The constants `STACK_SETTING = "afi.stack"` and `STACK_MARKER = "compose"` must match the initdb script
     (`test_initdb_marker_matches_loader`).
   - Tests:
     - `test_forged_session_option_is_not_a_marker`: on an unmarked database, a connection opened with
       `options=-c afi.stack=compose` sees `current_setting` as `compose`, yet `database_marker(conn)` is false.
     - `test_database_without_marker_is_refused_and_untouched`.
     - `test_developer_database_with_module_tables_but_no_marker_is_refused`: migrated, with 21 imported lots;
       exit 2, rows unchanged.
     - `test_marked_database_loads`.
     - `test_marker_parsing_boundaries`: `afi.stack=Compose`, `afi.stack=compose ` and `afi.stack=compose2`
       are refused; another setting beside the marker is ignored.
3. **Two independent facts: form and origin (A4).** `D` is the mounted folder.
   - **Form** depends on files only, checked in this order:
     1. `D/clean/tenders_2026.json` and `D/clean/plan_2026.json` both present: `clean`.
     2. Else `D/raw/suivi_ao_2026.xlsx` and `D/raw/plan_previsionnel_2026.xlsx` both present: `raw`.
     3. Else, any one of these four files present: `AmbiguousData`, exit 3, naming the missing file.
     4. Else: `generated`.
   - **Origin** depends on the label only: `synthetic` when `D/SYNTHETIC.md` exists or the set is generated,
     `afi` otherwise.
   - **The import path follows form only.**
     - `clean`: loads `D` as it is.
     - `raw`: copies the two workbooks into a fresh temporary folder, regenerates `clean/` there and loads it.
       `D` is never written.
     - `generated`: `write_synthetic_dataset(<temp>, as_of=get_settings().today())`, then loads it.
   - **The label follows origin only.**
   - Tests:
     - `test_four_combinations_origin_and_form`: afi/clean, afi/raw, synthetic/clean and synthetic/raw, all
       loading 21 lots.
     - `test_generated_when_nothing_mounted`.
     - `test_half_pair_is_ambiguous`: each of the four files alone.
     - `test_clean_wins_over_raw`.
     - `test_mounted_folder_never_written`.
4. **Load.** `import_afi(from_raw=(form == "raw"))` runs after `RASSED_DATA_DIR` is pointed at the chosen
   folder, as `platform/conftest.py:37-39` does. The previous value and the settings cache are restored in
   `finally`. The import replaces the tables in one transaction (`test_second_run_is_idempotent`).
5. **Report.**
   - Human output, in French:
     - the origin: `données AFI` or `jeu synthétique (simulé), aucune donnée AFI`;
     - the form: `fichiers clean` or `classeurs bruts`;
     - the reference date and both counts.
   - `--json` prints `{"origin", "form", "provenance", "as_of", "tender_lots", "plan_items"}`, where
     `provenance` is `mounted` or `generated`.
   - Rule: the output holds counts and labels only, never a row value, a path inside `D`, or a URL
     (`test_output_holds_counts_and_labels_only`).

A volume created before this change has no marker, so the command refuses it. `docs/docker.md` gives two ways
out:
- the adoption command, run inside the stack's own container:
  `docker compose exec postgres psql -U afi -d afi -c "ALTER DATABASE afi SET afi.stack = 'compose'"`;
- or `docker compose down -v`.

**Dalila** has no loader and no tables (#25, open). Per R3, the one command loads the loaders that exist:
Rassed's tender tracking and annual plan. The doc says so.

### 5. Web image (R6)

- `next.config.ts` gets `output: "standalone"`.
- Three stages on `node:22.23.5-bookworm-slim@sha256:be97…`. The build stage copies **named paths only**: those
  `web/.dockerignore` admits.
- The run stage holds the standalone server, `.next/static` and `public`, all root-owned, plus a writable
  `.next/cache` owned by `node`. It runs as `USER node`, with a `HEALTHCHECK` on `/api/health` and
  `CMD ["node","server.js"]`.
- It is configured at run time only: `API_URL`, `AUTH_MODE`, `API_SESSION_COOKIE`, `HOSTNAME`, `PORT`. There
  is no build argument and no `NEXT_PUBLIC_*`.
- The build needs the network (npm, Google Fonts). At run time the server calls only `API_URL`.
- The widget is a placeholder: `web/public/widget.js` is a comment with no statement, served at `/widget.js`.
  Its real bundle is the widget's own work.

### 6. Compose stack (R5, R8)

The file is specified in U5. Its rules:
- **Health checks.**
  - Long-running services (`postgres`, `redis`, `fuseki`, `api`, `worker`, `voice`, `web`) have a full health
    check: `test`, `interval`, `timeout`, `retries`, `start_period`.
  - One-shot services (`migrate`, `load`) have the health check disabled, `restart: "no"`, and no ports.
- **Ports.**
  - Every published port is `${AFI_BIND_ADDRESS:-127.0.0.1}:${X_HOST_PORT:-default}:port`.
  - The defaults are 5433, 6379, 8000 and 3000. CI's defaults are kept.
  - `fuseki`, `voice` and `worker` publish nothing.
- **Images.** External images are pinned by digest.
- **Fuseki.**
  - Named volume `fusekidata` at `/fuseki-base`, health on `/$/ping`, no host port, no data.
  - Its entrypoint is wrapped so the admin password is `FUSEKI_ADMIN_PASSWORD`, or 16 random hex bytes, and
    is never printed.
- **Configuration.**
  - Platform services read `${AFI_ENV_FILE:-.env}` at run time (`required: false`).
  - `web` and `fuseki` get no `env_file`.
  - No build `args`. The only credential default in the file is `afi_local` for the local `POSTGRES_PASSWORD`
    (as today), bound to loopback.
  - Platform services pin `RASSED_TENDER_SOURCE: db`, `RASSED_DATA_DIR: data/rassed` and
    `RASSED_RULES_FILE: data/rassed/rules/rules_draft.yaml`.
  - Only `load` mounts a host path.

### 7. Build script, smoke, workflow change (R1, R9, A5 to A7)

- **`scripts/docker/build-images.sh`** is the one line for CI: `check-contexts.sh`, then `compose build`, then
  image inspection. Exit codes: 0 ok, 1 failure, 4 Docker unavailable.
- **`scripts/docker/smoke.sh`** proves the clean-machine path and that both products render (A6), in two
  phases.
  - **Phase A: a clean configuration.** It uses `--env-file .env.example` and `AFI_ENV_FILE=.env.example`, so
    there is no super admin and no provider. Checks:
    - `up --wait` reaches healthy;
    - the in-network health and readiness checks pass;
    - `/widget.js` is served;
    - two loads both report `synthetic` and 21 lots;
    - an unmarked second database gives exit 2;
    - the forged option gives exit 4.
  - **Phase B: both products render.**
    - A temporary env file copies `.env.example` and adds `IDENTITY_SUPERADMIN_EMAIL` and a random
      32-hex-character password. `api` is recreated with it and seeds the super admin.
    - A script on stdin, run in the network (credentials never on a command line):
      1. logs in as the super admin;
      2. invites `smoke-user@example.com` with roles `procurement_officer` and `dalila_admin`;
      3. accepts the invitation with another random password and logs in as that user;
      4. requests `/fr/rassed` with the session cookie. It requires 200 plus the French texts of
         `dashboard.inProgress` and `dashboard.ofTotal` with total 21. These render only after the page read
         `/tenders`; the failure branch shows `dashboard.unavailableTitle` instead;
      5. requests `/fr/dalila` and requires 200 plus the text of `pages.dalila`;
      6. as a negative control, requests `/fr/rassed` without a cookie, which must redirect.
    - The texts are read from `web/messages/fr.json` at run time.
    - The accounts disappear with `down -v`, and the env file is deleted in the trap.
    - The logs are searched for both passwords.
- **The workflow change for the repository owner.** No commit touches `.github/workflows/`. The pull request
  description carries this, to append under `jobs:` in `.github/workflows/tests.yml`:

  ```yaml
    images:
      runs-on: ubuntu-latest
      steps:
        - uses: actions/checkout@v4
        - name: Build every image (contexts checked on a decoy skeleton, no data, non-root)
          run: scripts/docker/build-images.sh
        - name: Start the stack, load the synthetic set, sign in, check both products, tear down
          run: scripts/docker/smoke.sh --no-build
  ```

  Both steps resolve the same tag (`dev`; the variable is unset), so the smoke exercises the images just built
  and inspected.

## Work units

Paths are relative to the worktree root. No unit installs anything, builds an image or starts a service; the
dispatcher provides the Python and Node environments and Docker. User-facing text is in French; code,
identifiers and comments are in English.

### U1: API readiness

- **Module:** `platform/app`
- **Depends on:** none
- **Files:** `platform/app/readiness.py` (new), `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_readiness.py` (new)
- **Change:**
  - `readiness.py`:
    - `ACCEPTED_STATUSES = frozenset({"ok", "stub", "degraded"})`.
    - `check_database() -> bool`.
    - `check_migrations() -> bool`: `kernel.migrations.current(engine=get_engine()) == _heads()`, where
      `_heads` is an `lru_cache` wrapper of `kernel.migrations.heads()`. Any exception means false.
    - `check_redis(timeout=2.0) -> bool`.
    - `modules_acceptable(statuses: dict[str, str]) -> bool`.
    - `readiness(statuses: dict[str, str]) -> dict`: returns `{"ready": bool, "failed": [...]}` in the order
      of Approach §3. When the database fails, `migrations` is added without a query.
  - `api.py`: add, after the `/health` route (`:65-70`):

    ```python
    @app.get("/ready", tags=["health"])
    def ready() -> JSONResponse:
        result = readiness.readiness({n: module_health(n).status for n in MODULES})
        return JSONResponse(result, status_code=200 if result["ready"] else 503)
    ```

    Import `JSONResponse` from `fastapi.responses` and `from app import readiness`. Change nothing else.
  - `access.py`: add `("GET", "/ready"): PUBLIC,` beside `("GET", "/health")` (`:30`).
- **Tests** (`app/tests/test_readiness.py`). Integration tests use a temporary database, migrated as in
  `modules/proc_importers/tests/test_importers.py:24-36`, then `configured_database(url)`.
  - `test_unmigrated_database_is_not_ready`: `failed == ["migrations"]`.
  - `test_owner_behind_head_is_not_ready`: migrate, then set one owner's `alembic_version` to another value.
  - `test_migrated_database_with_redis_is_ready`: through `TestClient`, `/ready` returns 200. This is the CI
    evidence that no module is `down` on a migrated, empty database with no provider. Mark `integration` and
    `redis`.
  - `test_module_down_is_not_ready`, `test_degraded_and_stub_are_accepted`, `test_unknown_status_fails_closed`.
  - `test_unreachable_database_is_not_ready_within_bound`: closed port; under 6 s;
    `failed[:2] == ["database", "migrations"]`.
  - `test_unreachable_redis_is_not_ready`.
  - `test_ready_route_is_public_and_returns_503_without_detail`: a monkeypatched failing check, no session, no
    URL and no exception text in the body.
  - The existing `app/tests/test_access.py`, which checks that every route has a policy, stays green.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_readiness.py app/tests/test_access.py
  app/tests/test_api.py -rs` is green.

### U2: The data command

- **Module:** `platform/app`
- **Depends on:** none
- **Files:** `platform/app/load_data.py` (new), `platform/app/tests/test_load_data.py` (new)
- **Change:** as in Approach §4.
  - Constants:
    - `STACK_SETTING`, `STACK_MARKER`, `CLEAN_FILES`, `RAW_FILES`;
    - `LOADED=0`, `FAILED=1`, `NOT_STACK_DATABASE=2`, `AMBIGUOUS_DATA=3`, `CONNECTION_OPTIONS_REFUSED=4`.
  - Functions:
    - `refuse_connection_options(url: str, env: Mapping[str, str]) -> None`: raises
      `ConnectionOptionsRefused`. Parse the URL with `sqlalchemy.engine.make_url`.
    - `database_marker(conn) -> bool`: the catalogue query.
    - `marker_in(setconfig: list[str] | None) -> bool`.
    - `choose_source(data_dir: Path) -> Source`: a frozen dataclass with `origin`, `form` and `provenance`.
      Raises `AmbiguousData`.
    - `load(data_dir: Path) -> dict`.
    - `build_parser() -> argparse.ArgumentParser`: `--data-dir` (default `$AFI_LOAD_DATA_DIR` or
      `/srv/afi-data`) and `--json`.
    - `main(argv=None) -> int`.
  - Errors: a `SchemaNotMigrated` exception, matched by class name, gives exit 1 with "lancez d'abord les
    migrations". Any other exception prints its class name only.
  - Imports: `kernel.*`, `sqlalchemy`, `modules.proc_importers.contract`, nothing else.
- **Tests** (`app/tests/test_load_data.py`):
  - **Unit.** Folders are built with `write_synthetic_dataset` into `tmp_path`, then files are deleted, so
    their shape is real.
    - `test_url_with_options_is_refused`: `options`, `OPTIONS`, `service`, an empty `options=`.
    - `test_pgoptions_env_is_refused`: `PGOPTIONS` and `PGSERVICE`.
    - `test_plain_url_is_accepted`.
    - `test_marker_parsing_boundaries`.
    - `test_half_pair_is_ambiguous`: parametrised over the four files.
    - `test_clean_wins_over_raw`.
    - `test_generated_when_nothing_mounted`: missing folder and empty folder.
    - `test_origin_follows_synthetic_label_only`.
  - **Integration.** Temporary database, migrated. The marker is set where needed with an AUTOCOMMIT
    `ALTER DATABASE <name> SET afi.stack = 'compose'`.
    - `test_forged_session_option_is_not_a_marker`
    - `test_database_without_marker_is_refused_and_untouched`
    - `test_developer_database_with_module_tables_but_no_marker_is_refused`
    - `test_marked_database_loads`
    - `test_four_combinations_origin_and_form`
    - `test_second_run_is_idempotent`: 21 rows after two runs.
    - `test_mounted_folder_never_written`: the file list and mtimes are unchanged, for clean and for raw.
    - `test_output_holds_counts_and_labels_only`: no `Objet fictif`, no lot reference, no part of the URL.
    - `test_settings_restored_after_run`
  - No test may skip.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_load_data.py -rs` is green.

### U10: Health check command

- **Module:** `platform/app`
- **Depends on:** none. It calls `/ready` over HTTP, and its tests use a stub server.
- **Files:** `platform/app/healthcheck.py` (new), `platform/app/tests/test_healthcheck.py` (new)
- **Change:** `python -m app.healthcheck {api|voice|worker} [--url URL]`.
  - `check_http(url, timeout) -> bool`: true on 200 only.
  - `check_redis(timeout=2.0)` and `check_database()`.
  - `round_trip(celery_app, queue: str, timeout: float = 5.0) -> bool`:
    `celery_app.send_task("platform.ping", queue=queue, expires=timeout)`, then `.get(timeout=timeout) ==
    "pong"`, with `forget()` in `finally`. Any exception means false.
  - `main(argv=None) -> int`, per mode:
    - `api`: `check_http(url or "http://127.0.0.1:8000/ready", 8.0)`.
    - `voice`: `check_http(url or "http://127.0.0.1:8001/health", 3.0)` and `check_redis()`.
    - `worker`: `round_trip(app.worker.celery, app.worker.celery.conf.task_default_queue)` and
      `check_database()`, with `app.worker` imported lazily in this branch.
  - It prints `ok` or `unhealthy: <http|redis|database|worker>`, never a URL, host or exception text.
- **Tests** (`app/tests/test_healthcheck.py`):
  - `test_http_200_is_healthy`, `test_http_503_is_unhealthy`, `test_closed_port_is_unhealthy`.
  - `test_slow_answer_is_unhealthy_within_bound`: a stub that waits 5 s, a 1 s timeout; false in under 3 s.
  - `test_round_trip_passes_with_live_worker`: a minimal Celery app on CI's Redis with a unique queue and a
    task named `platform.ping` returning `"pong"`, served by
    `celery.contrib.testing.worker.start_worker(app, perform_ping_check=False)`. Mark `redis`.
  - `test_round_trip_fails_after_consumer_cancelled_while_control_ping_answers`: the same setup, then
    `app.control.cancel_consumer(queue, destination=[worker hostname], reply=True)`. Afterwards
    `app.control.ping(destination=[...])` is non-empty and `round_trip(...)` is false, within 8 s. Mark `redis`.
  - `test_round_trip_without_worker_is_false_within_bound`. Mark `redis`.
  - `test_output_never_contains_url_or_password`.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_healthcheck.py -rs` is green.

### U3a: Web image

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/Dockerfile` (new), `web/.dockerignore` (new), `web/next.config.ts`
- **Change:**
  - `next.config.ts`: add `output: "standalone"`. Change nothing else.
  - `.dockerignore`: the allowlist of Approach §2, then the secret block.
  - `Dockerfile`: three stages, each
    `FROM node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb`.
    - `deps` stage: `COPY package.json package-lock.json .npmrc ./`, then `RUN npm ci`.
    - `build` stage, with `NEXT_TELEMETRY_DISABLED=1`:
      - `COPY --from=deps /app/node_modules ./node_modules`;
      - `COPY package.json package-lock.json .npmrc next.config.ts tsconfig.json proxy.ts ./`;
      - one `COPY <dir> ./<dir>` each for `app`, `components`, `i18n`, `lib`, `messages` and `public`;
      - `RUN npm run build`.
    - `run` stage:
      - `ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000`;
      - copy `.next/standalone` to `./`, `.next/static` to `./.next/static`, `public` to `./public`;
      - `RUN mkdir -p .next/cache && chown node:node .next/cache`;
      - `USER node`, `EXPOSE 3000`;
      - `HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 CMD ["node","-e","fetch('http://127.0.0.1:3000/api/health').then(r=>process.exit(r.status===200?0:1)).catch(()=>process.exit(1))"]`;
      - `CMD ["node","server.js"]`.
    - No `ARG`, no `ADD`, no `COPY . .`.
- **Tests:** U6a (the web context cases); U6b (`test_web_copies_only_allowed_sources`,
  `test_next_config_is_standalone`, `test_final_user_is_not_root`). The dispatcher builds the image.
- **Done when:** `cd web && npm run typecheck && npm run build` is green.

### U3b: Web health route and widget placeholder

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/app/api/health/route.ts` (new), `web/public/widget.js` (new), `web/tests/health.test.ts` (new)
- **Change:**
  - `route.ts`:
    - `export const dynamic = "force-dynamic"`.
    - `GET` fetches `${process.env.API_URL ?? "http://localhost:8000"}/ready` with `cache: "no-store"` and
      `signal: AbortSignal.timeout(2000)`.
    - On 200 it returns `Response.json({status:"ok", api:"ready"})`.
    - In every other case it returns `Response.json({status:"unavailable", api:"not_ready"}, {status: 503})`:
      a 503 from the API, a 500, a rejection, a timeout.
    - The body never holds the URL.
  - `widget.js`: one French block comment saying the widget is not built yet. Under 1 KB, no statement, no URL.
- **Tests** (`web/tests/health.test.ts`, vitest, `fetch` mocked):
  - `200 when /ready answers 200`
  - `503 when /ready answers 503`
  - `503 when the API answers 500`
  - `503 when fetch rejects`
  - `503 when the API is slower than 2 s`: the mock honours the abort signal.
  - `calls /ready, not /health`
  - `body never contains API_URL`
  - `widget placeholder is small and has no code or URL`
- **Done when:** `cd web && npm run typecheck && npm test` is green.

### U4: Platform and PostgreSQL images

- **Module:** `platform/` (image), `docker/postgres`
- **Depends on:** none
- **Files:** `platform/Dockerfile`, `docker/postgres/Dockerfile`, `docker/postgres/.dockerignore` (new),
  `docker/postgres/initdb/20-afi-stack-marker.sh` (new)
- **Change:**
  - `platform/Dockerfile`:
    - `FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`.
    - Add `PIP_DISABLE_PIP_VERSION_CHECK=1`.
    - Keep the copies of `platform/{pyproject.toml,app,kernel,modules,scripts}`, and add
      `COPY platform/conftest.py ./conftest.py`.
    - Keep `pip install -e .`.
    - Keep the copies of `data/rassed/rules` and `eval`, with one-line reasons (Approach §2).
    - `RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin afi`, with **no** `chown`, then
      `USER 10001`.
    - `EXPOSE 8000 8001`.
    - `HEALTHCHECK --interval=15s --timeout=10s --start-period=30s --retries=5 CMD ["python","-m","app.healthcheck","api"]`.
    - `CMD` unchanged.
  - `docker/postgres/Dockerfile`:
    - `FROM postgis/postgis:16-3.6@sha256:d07ce3f06f657b6516c7511412232e97174d7e9dcf4c9fe520109b682b44a201`.
    - Keep the pgvector install and the init-script removal.
    - Add `COPY initdb/20-afi-stack-marker.sh /docker-entrypoint-initdb.d/20-afi-stack-marker.sh`.
    - Add a comment: the server runs as `postgres` (the base entrypoint drops root); do not set `user:` in
      Compose.
  - `docker/postgres/.dockerignore`: `*`, `!Dockerfile`, `!initdb/20-afi-stack-marker.sh`, then the secret
    block.
  - `20-afi-stack-marker.sh`: LF line endings, POSIX `sh`, no exec bit needed (the base entrypoint sources
    `.sh` files). Exactly:

    ```sh
    #!/bin/sh
    # Marks this database as the Compose stack's own, in the catalogue (pg_db_role_setting): the data
    # command refuses any database without it. Runs once, when the data volume is created.
    set -eu
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
    SELECT format('ALTER DATABASE %I SET afi.stack = %L', current_database(), 'compose') \gexec
    SQL
    ```
- **Tests:**
  - U6b: `test_every_from_is_pinned`, `test_final_user_is_not_root`,
    `test_platform_copies_only_allowed_sources`, `test_initdb_marker_matches_loader`,
    `test_shell_files_are_lf_and_parse`.
  - U6a: the postgres context cases.
  - Behaviour: U2's integration tests and the smoke.
- **Done when:** the U6 tests pass. The dispatcher builds the images.

### U5: Compose file, root build context, environment example

- **Module:** repository root
- **Depends on:** none. The names it uses are fixed by this plan.
- **Files:** `docker-compose.yml`, `.dockerignore`, `.env.example`
- **Change:**
  - `docker-compose.yml`. The shape is below; write it in normal block YAML, with short English comments.

    ```yaml
    x-platform: &platform
      image: afi-platform:${AFI_IMAGE_TAG:-dev}
      pull_policy: never                    # built once, by the api service
      env_file: [{path: "${AFI_ENV_FILE:-.env}", required: false}]
      environment: &platform-env
        DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-afi}:${POSTGRES_PASSWORD:-afi_local}@postgres:5432/${POSTGRES_DB:-afi}
        REDIS_URL: redis://redis:6379/0
        EVENTS_TRANSPORT: redis
        EVENTS_STREAM: ${EVENTS_STREAM:-afi:events}
        EVENTS_MAXLEN: ${EVENTS_MAXLEN:-10000}
        RASSED_TENDER_SOURCE: db
        RASSED_DATA_DIR: data/rassed
        RASSED_RULES_FILE: data/rassed/rules/rules_draft.yaml
    services:
      postgres:  # build: {context: docker/postgres}; image afi-postgres:${AFI_IMAGE_TAG:-dev}; POSTGRES_* env as today
                 # ports ["${AFI_BIND_ADDRESS:-127.0.0.1}:${POSTGRES_HOST_PORT:-5433}:5432"]; volume pgdata
                 # healthcheck CMD-SHELL "pg_isready -h 127.0.0.1 -U ${POSTGRES_USER:-afi} -d ${POSTGRES_DB:-afi}"; 5s/5s/12/30s
      redis:     # image redis:7.4.12-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
                 # ports ["${AFI_BIND_ADDRESS:-127.0.0.1}:${REDIS_HOST_PORT:-6379}:6379"]; healthcheck redis-cli ping; 5s/3s/10/10s
      fuseki:    # image secoresearch/fuseki:5.2.0@sha256:7f0529c7870e2d4119fc3a654ac3df051618fc19b3da72fa8894d3bc6b31dd37
        entrypoint: ["sh", "-c", "export ADMIN_PASSWORD=\"$${FUSEKI_ADMIN_PASSWORD:-$$(od -An -tx1 -N16 /dev/urandom | tr -d ' \\n')}\"; exec /docker-entrypoint.sh \"$$@\"", "fuseki"]
        command: ["java", "-cp", "*:/javalibs/*", "org.apache.jena.fuseki.cmd.FusekiCmd"]
        environment: {FUSEKI_ADMIN_PASSWORD: "${FUSEKI_ADMIN_PASSWORD:-}"}
        volumes: ["fusekidata:/fuseki-base"]
        healthcheck: {test: ["CMD-SHELL", "wget -qO- http://127.0.0.1:3030/$$/ping >/dev/null || exit 1"], interval: 10s, timeout: 5s, retries: 10, start_period: 30s}
                 # no ports: no module uses Fuseki yet
      migrate:   # <<: *platform; command [python, -m, kernel.migrations, upgrade]; restart "no"; healthcheck {disable: true}; depends_on postgres healthy
      api:       # <<: *platform; build {context: ., dockerfile: platform/Dockerfile}; pull_policy: missing
                 # command [uvicorn, app.api:app, --host, 0.0.0.0, --port, "8000"]
                 # depends_on postgres healthy, redis healthy, migrate completed_successfully
                 # ports ["${AFI_BIND_ADDRESS:-127.0.0.1}:${API_HOST_PORT:-8000}:8000"]
                 # healthcheck [CMD, python, -m, app.healthcheck, api]; 15s/10s/5/30s
      worker:    # <<: *platform; command [celery, -A, app.worker, worker, -B, -s, /tmp/celerybeat-schedule, --loglevel=info]
                 # depends_on as api; healthcheck [CMD, python, -m, app.healthcheck, worker]; 30s/20s/3/60s
      voice:     # <<: *platform; command [uvicorn, app.voice:app, --host, 0.0.0.0, --port, "8001"]
                 # depends_on redis healthy, migrate completed_successfully; healthcheck [CMD, python, -m, app.healthcheck, voice]; 15s/10s/5/30s
      web:       # build {context: web}; image afi-web:${AFI_IMAGE_TAG:-dev}
                 # environment API_URL http://api:8000, AUTH_MODE api, API_SESSION_COOKIE ${API_SESSION_COOKIE:-afi_session}, HOSTNAME 0.0.0.0, PORT "3000"
                 # depends_on api healthy; ports ["${AFI_BIND_ADDRESS:-127.0.0.1}:${WEB_HOST_PORT:-3000}:3000"]
                 # healthcheck: the node command of web/Dockerfile; 15s/5s/5/20s
      load:      # <<: *platform; profiles [tools]; entrypoint [python, -m, app.load_data]; command []; restart "no"
                 # healthcheck {disable: true}; environment {<<: *platform-env, AFI_LOAD_DATA_DIR: /srv/afi-data}
                 # volumes ["${AFI_DATA_DIR:-./data/rassed}:/srv/afi-data:ro"]; depends_on postgres healthy, migrate completed_successfully
    volumes: {pgdata: {}, fusekidata: {}}
    ```

    Confirm it parses with `python -c "import yaml; yaml.safe_load(open('docker-compose.yml'))"`. Do not run
    Docker.
  - `.dockerignore`: the root allowlist of Approach §2, then the secret block, under a header comment.
  - `.env.example`: append a section `# Pile Docker (docker compose)` with these lines, each with a one-line
    French comment:
    - `AFI_IMAGE_TAG=dev`
    - `AFI_BIND_ADDRESS=127.0.0.1`
    - `API_HOST_PORT=8000`
    - `REDIS_HOST_PORT=6379`
    - `WEB_HOST_PORT=3000`
    - `AFI_DATA_DIR=./data/rassed`
    - `FUSEKI_ADMIN_PASSWORD=`: it stays empty (a random one is generated at each start); when set, letters
      and digits only.

    Existing lines are unchanged.
- **Tests:** U6a and U6b.
- **Done when:** the file parses as YAML.

### U7: Build and context-check scripts

- **Module:** `scripts/docker` (new)
- **Depends on:** none
- **Files:**
  - `scripts/docker/lib.sh`: sourced; git mode `100644`.
  - `scripts/docker/checkout-env.sh`, `check-contexts.sh`, `build-images.sh`: git mode `100755` (set with
    `git update-index --chmod=+x`).
  - `scripts/docker/context-probe-paths.txt`.
  - All LF. Scripts start with `#!/usr/bin/env bash` and `set -euo pipefail`.
- **Change:**
  - `lib.sh` functions:
    - `docker_client`: `$DOCKER`, else `docker` when `docker version` succeeds, else the Docker Desktop
      `docker.exe`; if none works, print `UNAVAILABLE` and exit 4.
    - `pass_env NAME...`: export, and under `docker.exe` append to `WSLENV` once.
    - `repo_root`.
    - `resolve_tag` (Approach §1): never calls Docker.
    - `checkout_slug <dir>` (Approach §1).
    - `scratch_dir <prefix>`: `mktemp -d "$(dirname "$(repo_root)")/.<prefix>-XXXXXX"`, on the checkout's
      drive.
  - `checkout-env.sh [checkout]`: prints the two lines.
  - `context-probe-paths.txt`: lines of `<root|web|postgres> <deny|allow> <path>`, `#` comments allowed.
    - `deny` holds at least every path in Approach §2.
    - `allow` holds:
      - root: `platform/pyproject.toml`, `platform/conftest.py`, `platform/app/zz_canary.py`,
        `platform/kernel/zz_canary.py`, `platform/modules/zz/zz_canary.py`, `platform/scripts/zz_canary.py`,
        `data/rassed/rules/zz_canary.yaml`, `eval/zz_canary.yaml`;
      - web: `package.json`, `package-lock.json`, `.npmrc`, `next.config.ts`, `tsconfig.json`, `proxy.ts`,
        `app/zz_canary.ts`, `components/zz.tsx`, `i18n/zz.ts`, `lib/zz.ts`, `messages/zz.json`, `public/zz.js`;
      - postgres: `Dockerfile`, `initdb/20-afi-stack-marker.sh`.
  - `check-contexts.sh`: Approach §2, check 2.
    - The skeleton of each context is built from that context's real ignore file and Dockerfile:
      - root: `.dockerignore` and `platform/Dockerfile`;
      - web: `web/.dockerignore` and `web/Dockerfile`;
      - postgres: `docker/postgres/.dockerignore` and `docker/postgres/Dockerfile`.
    - Decoys and canaries are written only inside the skeleton.
    - It prints `context <name>: <n> paths, <d> decoys excluded, <a> canaries present`, and every violation.
    - The trap removes the skeleton. Exit 0, 1 or 4.
  - `build-images.sh [--tag TAG] [--print-tag]`:
    1. `--print-tag` prints `resolve_tag` and exits 0 before any Docker call.
    2. `pass_env AFI_IMAGE_TAG`.
    3. Run `check-contexts.sh`.
    4. Run `compose build --progress plain` from the repository root, logged to a temporary file; on failure,
       print its last 40 lines.
    5. Inspect the images (Approach §2).
    6. Print `IMAGES BUILT: <ref> <id>` lines.
    7. Exit 0, 1 or 4.
- **Tests:** U6a (the probe list drives `test_contexts.py`); U6b (modes, syntax, tag, checkout env).
- **Done when:** `bash -n` passes on each script.

### U6a: Docker-free context checks

- **Module:** `platform/ops_tests` (new test package; not an import-linter root; never copied into an image)
- **Depends on:** U3a, U4, U5, U7 (the ignore files and the probe list)
- **Files:** `platform/ops_tests/__init__.py` (new, empty), `platform/ops_tests/dockerignore.py` (new),
  `platform/ops_tests/test_dockerignore_matcher.py` (new), `platform/ops_tests/test_contexts.py` (new)
- **Change:** `dockerignore.py` provides:
  - `read_patterns(text) -> list[Pattern]`;
  - `is_excluded(path, patterns) -> bool`;
  - `CONTEXTS = {"root": ".", "web": "web", "postgres": "docker/postgres"}`.

  The semantics are those of Approach §2, check 1. Pure Python, no Docker.
- **Tests:**
  - `test_dockerignore_matcher.py`, cases from Docker's documentation:
    - `*/temp*` excludes `somedir/temporary.txt` and `somedir/temp`, but not `temp` or `a/b/temp`.
    - `*/*/temp*` excludes `somedir/subdir/temporary.txt`.
    - `temp?` excludes `tempa`, not `tempab`.
    - `**/*.go` excludes `a.go` and `x/y/z.go`.
    - `*.md` then `!README.md` keeps `README.md`.
    - `*.md`, `!README*.md`, `README-secret.md` excludes `README-secret.md`.
    - `data` excludes `data/x/y.txt` (the parent rule).
    - `*` then `!platform/app` keeps `platform/app/x.py` and excludes `platform/kernel/y.py`.
    - `/foo` equals `foo`.
    - Comments and blank lines are ignored.
    - The last matching pattern wins.
  - `test_contexts.py`:
    - `test_denied_path_is_excluded[<ctx>-<path>]` and `test_allowed_path_is_included[<ctx>-<path>]`,
      parametrised from `scripts/docker/context-probe-paths.txt` with the real ignore files.
    - `test_every_context_ignore_file_is_an_allowlist`: the first rule is `*`; the `!` rules are exactly the
      expected set per context; the secret block follows the last `!`.
    - `test_probe_list_covers_reviewed_cases`: every path named in Approach §2 is in the list.
    - `test_no_dockerfile_specific_ignore_files`.
- **Done when:** `cd platform && pytest ops_tests -rs` is green.

### U8: Smoke script

- **Module:** `scripts/docker`
- **Depends on:** U1, U2, U10, U3a, U3b, U4, U5, U7
- **Files:** `scripts/docker/smoke.sh` (new, git mode `100755`)
- **Change:** `smoke.sh [--no-build] [--keep] [--print-tag]`. It sources `lib.sh`.
  - **Setup.**
    - The tag comes from `resolve_tag`.
    - The project is `$COMPOSE_PROJECT_NAME`, else `afi-smoke-$(checkout_slug)`.
    - `AFI_ENV_FILE=.env.example`, plus `--env-file .env.example` on every `compose` call.
    - Every `*_HOST_PORT=0`.
    - Everything is passed with `pass_env`.
    - The trap runs `compose down -v --remove-orphans` (unless `--keep`) and deletes the temporary env file.
      Images are never removed.
  - **Steps.** Each prints `PASS <step>` or `FAIL <step>: <reason>`.
    1. Build or check the images.
       - `--print-tag` prints the tag and exits 0.
       - `--no-build` checks that the three images exist; otherwise `IMAGE ABSENT`, exit 1.
       - Without either, run `build-images.sh` with the same environment.
    2. Start the stack: `compose up -d --wait --wait-timeout 420` exits 0.
       - Every long-running service is `healthy`, and `migrate` exited 0.
       - On a Compose that rejects a one-shot service under `--wait`, poll `compose ps` within the same bound.
    3. Check health from inside the network:
       - `compose exec -T api python -m app.healthcheck api`, and likewise for `voice` and `worker`;
       - `GET /ready` from `api` returns 200;
       - from `web`, `/api/health` returns 200, and `/widget.js` returns 200 with a `javascript` content type.
    4. `compose port api 8000` and `compose port web 3000` report `127.0.0.1:` addresses.
    5. Run `compose run --rm load --json` twice. Each run reports `origin=synthetic`, `form=clean`,
       `provenance=generated` and `tender_lots=21`.
    6. Check the refusals:
       - Create the second database, naming the role:
         `compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" afi_not_stack'`.
       - `compose run --rm -e DATABASE_URL=<stack URL with database afi_not_stack> load` exits 2.
         `afi_not_stack` then has no `proc_contracts` schema, checked with `psql -U "$POSTGRES_USER"`.
       - `compose run --rm -e DATABASE_URL=<stack URL>?options=-c%20afi.stack%3Dcompose load` exits 4.
       - The URLs are built in variables and never echoed. The password is read from `.env.example`.
    7. Phase B (Approach §7):
       - Write the env file under `scratch_dir smoke-env`. Passwords come from
         `od -An -tx1 -N16 /dev/urandom | tr -d ' \n'`.
       - Recreate `api` with it: `AFI_ENV_FILE=<relative path> compose up -d --wait api`.
       - Read the expected texts from `web/messages/fr.json` with `python3 -c`: `dashboard.inProgress`,
         `dashboard.ofTotal` with `{total}` set to 21, and `pages.dalila`. Embed them in the stdin script.
       - Pipe the sign-in and page script to `compose exec -T web node -` on stdin.
       - The script prints only `PASS` and `FAIL` lines, never a token, password or cookie.
    8. Check the logs. `compose logs --no-color` contains none of the following:
       - `admin=`;
       - `Randomly generated admin password`;
       - the `POSTGRES_PASSWORD` in effect;
       - either phase-B password.
    9. Tear down, through the trap.
  - **Exit codes:** 0 when every step passes, 1 otherwise, 4 when Docker is unavailable.
- **Tests:** U6b (syntax, mode, tag agreement, documented commands). The dispatcher runs the script on this
  machine.
- **Done when:** `bash -n` passes and the dispatcher's run passes.

### U9: Documentation

- **Module:** `README.md`, `docs/docker.md`
- **Depends on:** U5, U7. U8's commands and options are fixed by this plan (`smoke.sh [--no-build] [--keep]
  [--print-tag]`), so U9 does not wait for U8.
- **Files:** `README.md`, `docs/docker.md` (new)
- **Change:**
  - `README.md`: one new section, `## Pile Docker complète`, inserted directly before `## Bus d'événements`
    (`README.md:83` on `origin/main`). No other line is edited. At most 15 lines:
    - `cp .env.example .env`, then `docker compose up --wait`;
    - the URLs: web on 3000, the api on 8000;
    - `docker compose run --rm load`;
    - a link to `docs/docker.md`.
  - `docs/docker.md`, in French:
    - the services, the ports and the variables: `AFI_IMAGE_TAG`, `COMPOSE_PROJECT_NAME` with
      `checkout-env.sh`, `AFI_BIND_ADDRESS`, `*_HOST_PORT`, `AFI_DATA_DIR`, `AFI_ENV_FILE`,
      `FUSEKI_ADMIN_PASSWORD`;
    - what is in each image and why, and what never is;
    - the allowlist ignore files and the probe;
    - `/health` versus `/ready`, and each service's health rule;
    - the load command: sources, origin and form, exit codes 0 to 4, the catalogue marker, the adoption
      command;
    - Fuseki, the widget placeholder, and Dalila's data (#25);
    - Docker Desktop from WSL;
    - the build and smoke scripts, and what the smoke proves;
    - the owner's workflow change, verbatim.
  - The doc uses this plan's names exactly.
- **Tests:** U6b `test_documented_commands_match_compose_and_parser`.
- **Done when:** that test passes.

### U6b: Docker-free Compose, file and command checks

- **Module:** `platform/ops_tests`
- **Depends on:** U6a (the package), U1, U2, U10, U3a, U4, U5, U7, U8, U9
- **Files:** `platform/ops_tests/test_compose.py` (new), `platform/ops_tests/test_build_files.py` (new),
  `platform/ops_tests/test_commands.py` (new)
- **Change:**
  - Each checker is a function that returns a list of violations.
  - Each checker is tested on a bad fixture, which must report a violation, and on the real file, which must
    report none.
  - `REPO = Path(__file__).resolve().parents[2]`. YAML is read with PyYAML `safe_load`, which resolves `<<`.
- **Tests:**
  - `test_compose.py`:
    - `test_long_running_services_have_full_healthchecks`
    - `test_one_shot_services_are_migrate_and_load_only`: health disabled, `restart: "no"`, no ports.
    - `test_built_images_use_the_tag_variable`
    - `test_each_image_is_built_by_one_service`
    - `test_external_images_pinned_by_digest`
    - `test_published_ports_bind_the_variable_address`: fuseki, worker and voice publish none.
    - `test_no_literal_secret_in_environment`: the bad fixture is `LUNAROUTE_API_KEY: abc`; the only literal
      default allowed is `${POSTGRES_PASSWORD:-afi_local}`.
    - `test_no_build_args`
    - `test_only_load_mounts_a_host_path_read_only`
    - `test_web_and_fuseki_get_no_env_file`
    - `test_platform_env_file_is_optional_and_variable`
    - `test_postgres_health_is_tcp`
    - `test_fuseki_password_never_literal_and_volume_named`
    - `test_load_has_loader_entrypoint_and_tools_profile`
    - `test_ci_defaults_kept`: 5433, 6379, 8000.
  - `test_build_files.py`:
    - `test_every_from_is_pinned`
    - `test_final_user_is_not_root`
    - `test_no_secret_like_arg_or_env`
    - `test_copy_sources_are_named_paths_or_own_stages`: no `ADD`, no `COPY . `, and `--from` names an own
      stage.
    - `test_platform_copies_only_allowed_sources`
    - `test_web_copies_only_allowed_sources`
    - `test_platform_and_web_declare_healthcheck`
    - `test_next_config_is_standalone`
    - `test_web_npmrc_holds_no_token`
    - `test_env_example_has_no_secret_values`: values are empty or `change_me`; the bad fixture is
      `LUNAROUTE_API_KEY=x`.
    - `test_env_example_documents_stack_variables_with_compose_defaults`
    - `test_initdb_marker_matches_loader`
    - `test_shell_files_are_lf_and_parse`: `bash -n`, or `sh -n` for the initdb script.
    - `test_script_modes_in_git`: `lib.sh` is `100644`, the other `.sh` files are `100755`.
    - `test_checkout_env_is_stable_distinct_and_valid`
    - `test_build_and_smoke_resolve_the_same_tag`
  - `test_commands.py`:
    - `test_documented_commands_match_compose_and_parser`: every `docker compose run --rm load …` in
      `README.md`, `docs/docker.md` and `scripts/docker/smoke.sh` passes only `--` options after `load`,
      `build_parser()` accepts them, and `load`'s entrypoint is `python -m app.load_data`.
    - `test_smoke_createdb_names_the_role`
    - `test_documented_scripts_exist_and_accept_their_options`: `--print-tag` works for both scripts.
  - No test skips or needs Docker. R1 (no change under `.github/workflows/`) is a Verification gate, because
    CI's shallow checkout cannot diff against `origin/main`.
- **Done when:** `cd platform && pytest ops_tests -rs` and the full `pytest -rs` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U10, U3a, U3b, U4, U5, U7 | No dependency between them, and disjoint files: `app/{readiness,api,access}` and test; `app/load_data` and test; `app/healthcheck` and test; `web/{Dockerfile,.dockerignore,next.config.ts}`; `web/{app/api/health/route.ts,public/widget.js,tests/health.test.ts}`; `platform/Dockerfile` and `docker/postgres/*`; root `docker-compose.yml`, `.dockerignore` and `.env.example`; `scripts/docker/{lib,checkout-env,check-contexts,build-images}.sh` and the probe list. |
| 2 | U6a, U8, U9 | Each depends only on wave 1, with disjoint files: `ops_tests/{__init__,dockerignore,test_dockerignore_matcher,test_contexts}.py`; `scripts/docker/smoke.sh`; `README.md` and `docs/docker.md`. U9 uses the smoke interface fixed here, not U8's file. |
| 3 | U6b | It reads `smoke.sh` (U8) and the docs (U9), and lives in U6a's package. |

## Test strategy

- **Three points of truth.** This plan states every rule. Agents other than those writing the files write the
  tests against the plan, and every checker is proven on a bad fixture. Boundaries are covered:
  - the exact marker string, and a forged session option;
  - one file of a pair;
  - a timeout just past its bound;
  - `degraded` versus `down`, and an unknown status;
  - an owner one revision off head;
  - a cancelled consumer while the control ping still answers;
  - a basename starting with a dot.
- **CI without Docker** (`pytest -rs`, `AFI_TESTS_FORBID_SKIPS=1`): U1, U2, U10 and U6 run, with their
  integration and Redis tests against CI's fresh services through `kernel.testing`. The web job runs U3b's
  tests and the standalone build. Nothing skips.
- **Docker, on this machine** (the dispatcher):
  - `scripts/docker/build-images.sh`: the skeleton context probe and the image inspection;
  - `scripts/docker/smoke.sh`: phase A on a clean configuration, phase B signed in to both products;
  - the updated `image-tests.sh`.
- **AFI's files:** no automated test needs them. The `afi/clean` and `afi/raw` paths use real-shaped
  synthetic files without their label. A real load is a manual check where the files exist.
- **Not deterministic:** Google Fonts at build time, and the first pull of the base images. Either failure is
  reported as a build failure, never as a pass.

## Edge cases

- **Database ownership.**
  - A forged `options` URL, or `PGOPTIONS` in the environment: exit 4.
  - An unmarked or second database: exit 2.
  - A developer database with tables: exit 2, rows untouched.
  - A pre-marker volume: exit 2, plus the documented adoption command.
  - A marker that differs in case or whitespace: refused.
- **Data folder.**
  - Absent or empty: synthetic is generated and labelled "simulé".
  - Half a pair: exit 3.
  - Clean plus raw: clean wins.
  - A synthetic label on clean or raw files: labelled synthetic, loaded according to its form.
  - The mount is never written.
- **Idempotence:** two runs leave the same rows. Human-recorded steps are reapplied by the importer.
- **Health.**
  - Unmigrated database, or an owner off head: not ready.
  - A module `down`: not ready. A module `degraded`: ready.
  - Redis down: api and voice unhealthy.
  - Consumer cancelled: worker unhealthy.
  - API not ready: web answers 503.
  - `pg_isready` during initdb is not fooled.
- **Clean machine:** no `.env`, or a copy of `.env.example`: no super admin, no provider, and ready.
- **A developer's `.env`** is overridden by `environment:`, and `web` never reads it.
- **Two checkouts:** distinct tags and projects. The smoke has its own project, and each image has one builder.
- **Windows:**
  - LF line endings everywhere.
  - The initdb script is copied into the image, never bind-mounted.
  - `WSLENV` is set for `docker.exe`.
  - Scratch folders sit on the checkout's drive.
  - Env-file paths are relative.
- **Fuseki:** the password is never printed. When set, it holds letters and digits only.

## Project rules

- **Numbers from code:** not touched; the counts come from the importer.
- **Humans decide:** not touched. The smoke's sign-in, invitation and acceptance happen on a throwaway stack
  run by its operator. No award, approval, signature, notification or payment path is involved.
- **Data protection:**
  - AFI's files never enter a context: allowlists, a decoy skeleton, and a Docker-free matcher.
  - They never enter an image: named `COPY`s and image inspection.
  - They reach a container only through `load`'s read-only mount, whose output holds counts.
  - No secret goes into a layer, a build argument, Compose, `.env.example`, the Fuseki log or the smoke
    output, and `web` gets no `.env`.
  - No model call is added.
- **Every model call through `inference`:** not touched.
- **No cross-module import:** the new `app/` files import `kernel`, `sqlalchemy`, `redis`, `celery` (lazily)
  and `modules.proc_importers.contract`. `lint-imports` runs in every unit gate.
- **Citations:** not touched.
- **Languages:** loader output and the docs are in French. The new route has no screen text.
- **"simulé" label:** the synthetic origin says so.
- **No API key in the repository:** U6b and the image-history grep check it.

## Interaction surface

- **CI** (`.github/workflows/tests.yml:21-23`):
  - `postgres` and `redis` keep their defaults, and the loopback bind still serves `localhost`
    (`test_ci_defaults_kept`).
  - The CI database gets the marker; temporary test databases do not, unless a test sets it.
  - The web job builds the standalone output.
- **`app/api.py`** gains one route and two imports; **`app/access.py`** one policy line. Neither file is
  touched by #108 or #109 (checked on `origin/main` `26876fe`). The agent skeleton (#12) may edit `api.py`;
  the addition is local.
- **`/health`** is unchanged. **`/ready`** is new and public (`app/tests/test_access.py`).
- **`image-tests.sh`** (outside the repository): see Approach §1. Its in-image `pytest` gains the U1, U2 and
  U10 tests, run against the stack's own services, and never sees `ops_tests`.
- **`rassed import-afi`** inside the api container no longer finds files. The path is now
  `docker compose run --rm load`.
- **The rule catalogue in Compose** now comes from the image, so a rule edit needs `docker compose up --build`.
- **`web/next.config.ts`:** with `output: "standalone"`, `next start` warns. Development uses `npm run dev`.
- **Not touched:** `platform/modules/*`, `platform/kernel/config.py`, the inference registry and
  `modules/insights` (#14). `README.md` gets one new section.
- **Schema:** no table and no migration. The marker is a database-level catalogue setting, written by the
  stack's initdb.
- **Roles:** `/ready`, `/health*`, the web `/api/health` and `/widget.js` are public and reveal only up or
  down. The smoke's accounts live in its throwaway stack.
- **Events and jobs:** the worker check enqueues `platform.ping` every 30 s with `expires=5` and forgets the
  result. The beat schedule file moves to `/tmp`.
- **Screens:** none change.

## Risks and open questions

There is no `BLOCKING` question.

- **Repository visibility (for the decision-maker, outside this issue):**
  - `gh repo view` reports **PRIVATE**; the brief says public. The public rules are applied anyway.
  - `data/dalila/afi.sql` is tracked since `8976c2e`. Every context excludes it, and both checks test that
    exact path.
- **Fuseki:** the image is third-party (`secoresearch`); no official Apache image exists. It is verified,
  pinned, and its password printing is neutralised and checked. Confirm the publisher before production.
- **The web build needs the network** (npm, Google Fonts). Follow-up: self-host the fonts.
- **Not byte-reproducible:** the Python dependency ranges and the apt `pgvector` package are not locked; the
  base images are pinned. Follow-up: a lock file for `platform/`.
- **Widget:** placeholder only. **Dalila data:** #25.
- **Loopback from WSL:** the smoke's gates run inside the network. `AFI_BIND_ADDRESS=0.0.0.0` is the escape.
- **`up --wait` with a one-shot service:** passed on Compose v5.0.2. The smoke asserts the exit code and has a
  bounded fallback.
- **The smoke's web texts** are read from `web/messages/fr.json` at run time. A key rename fails the smoke
  loudly.

## Verification

1. Gates:
   - From `platform/`: `lint-imports`, then `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`.
   - From `web/`: `npm run typecheck`, `npm test`, `npm run build`.
   - `git diff --name-only origin/main...HEAD -- .github/workflows` is empty.
2. Docker (the dispatcher): `scripts/docker/build-images.sh`, `scripts/docker/smoke.sh`, and the updated
   `image-tests.sh`.
3. Manually, in a fresh clone on the Windows drive:
   1. `cp .env.example .env`, then `docker compose up --wait`.
   2. `http://localhost:3000` shows the sign-in page.
   3. `docker compose run --rm load` prints `jeu synthétique (simulé)` and 21 lots; a rerun gives the same.
   4. `docker compose down -v`.
4. Signs of a regression:
   - CI's PostgreSQL or Redis fails to start;
   - a service stays `starting`;
   - `load` exits 2 on a fresh stack (the marker script did not run);
   - a probe lists a decoy;
   - phase B shows `dashboard.unavailableTitle`.

## Out of scope

- The mobile app (R7).
- A registry push and Railway files.
- Editing `.github/workflows/` (R1).
- The widget's code, Dalila's import (#25), and any module's use of Fuseki.
- Self-hosted fonts and a Python lock file (follow-ups).
- Changing the semantics of `/health`.

## Design review

### Round 1 (Codex `gpt-6.1-sol`, effort `max`: audit and red team)

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** DO NOT IMPLEMENT.
- **Raised and fixed** (with the decision-maker's rulings A1 to A9):
  1. **The database guard was forgeable** (blocker, both).
     - Problem: `current_setting` reads a session value, which a URL `options=-c afi.stack=compose` supplies.
     - Fix: the marker is read from the catalogue (`pg_db_role_setting` for the current database). URL
       `options`/`service` and the environment variables `PGOPTIONS`/`PGSERVICE` are refused with their own
       exit code, 4.
     - Tests: the forged option, no marker, the marker, and a developer database with tables but no marker.
       The smoke also runs the forged URL against the real stack.
     - Where: Approach §4, U2, U8 step 6.
  2. **Contexts could carry nested secrets, and the probe exposed real files** (blocker, both).
     - Fix:
       - allowlist ignore files for all three contexts, PostgreSQL included, each with a nested secret block;
       - named-path `COPY`s in the web Dockerfile;
       - no `ADD`, and `COPY --from` only from the file's own stages;
       - the Docker probe runs on a decoy skeleton, never the checkout, with canaries;
       - a Docker-free matcher (moby `patternmatcher` semantics, tested on Docker's examples) evaluates the
         same probe list in CI.
     - Named cases: `web/app/.env.local`, `web/lib/.env.local`, `web/private.pem`, `data/dalila/afi.sql`,
       `data/rassed/raw`, `data/rassed/clean`.
     - Where: Approach §2, U3a, U4, U5, U7, U6a.
  3. **Health could report healthy when it was not** (major, both).
     - Fix:
       - `/ready` requires the database, every migration owner at head (read-only `current` against
         `heads`), Redis, and no module `down`. The accepted statuses are stated: `ok`, `stub`, `degraded`;
         anything else fails closed.
       - The worker check is a task round trip on its own queue, not a control ping.
       - The web check requires the API's `/ready`.
     - Tests build each failing state: an unmigrated database, an owner off head, a module down, and a
       cancelled consumer while the control ping still answers.
     - Where: Approach §3, U1, U10, U3b.
  4. **A mounted synthetic raw pair could not load** (major, both). Fix: origin and form are independent facts.
     The import path follows form, the label follows origin, and all four combinations are tested (U2).
  5. **The smoke commands were wrong** (major, both).
     - `load` now has an entrypoint, so `run --rm load --json` appends the option.
     - `createdb -U "$POSTGRES_USER"` names the role.
     - A Docker-free test checks every documented `load` command against Compose and the parser (U8, U6b).
  6. **The product assertions proved nothing** (major, red team).
     - Chosen: a seeded sign-in.
     - The smoke seeds a super admin through the identity seed. It then invites a user holding a Rassed role
       and a Dalila role, because `web/lib/access.ts:14-24` opens neither product to a super admin.
     - It requires `/fr/rassed` to show the data-dependent dashboard texts with 21 lots, and `/fr/dalila` to
       show its page text.
     - Credentials are random per run, never on a command line, and checked absent from the logs.
     - Where: Approach §7, U8 step 7.
  7. **Build and smoke used different tags** (major, both). Fix: one `resolve_tag` for both scripts.
     `--no-build` fails loudly when an image is missing. Test: `test_build_and_smoke_resolve_the_same_tag`.
  8. **The waves violated a dependency** (major, both). Fix: three waves. U9 no longer depends on U8, and U6 is
     split into U6a (wave 2) and U6b (wave 3, after the smoke and the docs).
  9. **Minor** (audit):
     - `lib.sh` is mode `100644` by rule, and the test checks the modes exactly.
     - Dot-leading and symbol-only basenames are sanitised and tested.
     - The six-file web unit is split into U3a and U3b.
     - The health check command is its own unit (U10), and the Dockerfiles are grouped in U4, so no unit
       touches more than five files.
  10. **Found while reconciling:**
      - One-shot services would have inherited the image `HEALTHCHECK`; they now disable it.
      - `test_no_workflow_file_changed` would fail in CI's shallow checkout; the R1 rule is now a Verification
        gate.
      - The smoke no longer removes images, so it never deletes a developer's `dev` images.
- **Raised and rejected:** none.
- **Could not be checked by Codex:** image contents, digest metadata, Fuseki start-up and Compose behaviour
  (its sandbox had no Docker). These were verified here, on Docker Desktop 29.2.1 with Compose v5.0.2 (see
  Current state, machine facts). The dispatcher's build and smoke runs cover the rest.
