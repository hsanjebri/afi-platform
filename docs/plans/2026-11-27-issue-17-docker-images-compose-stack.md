# Docker images, full Compose stack and CI image builds

- **Issue:** #17 (kata `d52e`)
- **Status:** Draft
- **Kind / product:** ops · platform
- **Modules touched:** `platform/Dockerfile`, `platform/app` (two new entry files), `platform/ops_tests` (new),
  `docker/postgres`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `web/` (image, health route,
  widget placeholder, one config line), `scripts/docker/` (new), `README.md` (one new section), `docs/docker.md` (new)
- **Plan item:** S1-12 (`docs/PLAN.md:92`) · phase 1 · wave 1
- **Base:** `origin/main` at `5b2872d`
- **Date:** 2026-11-27

## Context

The issue asks for one platform image (entry points `api`, `worker`, `voice`), one `web` image that also
serves the widget script, a Compose stack with PostgreSQL (PostGIS, pgvector), Redis and Fuseki, images built
in CI, no data baked into any image, and "`docker compose up` starts both products on a clean machine and one
command loads the data". The mobile app stays outside any image.

Half of this exists: a platform image, a PostgreSQL image and a Compose file with `postgres`, `redis`,
`migrate`, `api` and `worker`. What is missing is the `web` image, `voice` and `fuseki` services, health
checks on the application services, a data command, and any image build in CI. Two defects also show up on
this machine. First, every checkout tags the same `afi-platform:dev`, so a concurrent build from another
branch overwrote the tag and a test run exercised the wrong code. Second, `api`, `worker` and `migrate` each
carry the same `build:` section, so one `compose build` builds one image three times at once and races in
Docker's snapshot store. The dispatcher's `image-tests.sh` works around both: it builds sequentially with a
retry, and it checksums the source tree inside the container. This plan fixes both at the source.

Rulings by the decision-maker, taken before planning, are binding and referenced below as R1 to R9. The most
consequential: CI workflow files cannot be pushed from here (R1), so CI image builds are delivered as a
script plus the exact workflow change for the owner. The pull request is "Part of #17".

The repository is treated as public: no AFI data, no personal data, no secret anywhere in this work.

## Current state

Evidence from a worktree of fresh `origin/main` (`5b2872d`).

**Compose and images**
- `docker-compose.yml:1-16`: the `x-platform` anchor carries `build:` (context `.`, `platform/Dockerfile`),
  `image: afi-platform:dev` (`:5`), `env_file` `.env` with `required: false` (`:6-8`), and a mount
  `./data/rassed:/srv/data/rassed:ro` (`:16`). `migrate` (`:45`), `api` (`:53`) and `worker` (`:66`) all merge
  it, so all three have a `build:` section for the same image: this is the build race.
- `docker-compose.yml:22`: `image: afi-postgres:dev`; `:28` and `:39` publish 5433 and 6379 on all host
  interfaces; `:32` the health check is `pg_isready` over the Unix socket. `:37`: `redis:7-alpine`, unpinned.
- Health checks exist only on `postgres` and `redis`. There is no `voice`, `web`, `fuseki` or data service.
- `platform/Dockerfile:5`: `FROM python:3.12-slim` (not pinned by digest). `:10-14` copy `pyproject.toml`,
  `app`, `kernel`, `modules`, `scripts`. `:16` runs `pip install -e .`, an editable install that keeps
  `kernel.config.REPO_ROOT` at `/srv` (`platform/kernel/config.py:21`, `parents[2]`). `:18` copies
  `data/rassed/rules`, `:20` copies `eval`. `:22` runs `chown -R afi /srv`, so the runtime user can rewrite the
  code. `:23` is `USER afi`. There is no `HEALTHCHECK`.
- `docker-compose.yml:16`: the mount of `./data/rassed` over `/srv/data/rassed` **shadows the rules the image
  copied at `platform/Dockerfile:18`**. In Compose the stack therefore runs the host checkout's rule
  catalogue, not the one that was built and tested into the image.
- `docker/postgres/Dockerfile:5`: `FROM postgis/postgis:16-3.6` (tag only). `:6-9` install
  `postgresql-16-pgvector` and remove the base image's PostGIS init script.
- `.dockerignore:1-16` is a denylist: raw, clean, `DATA_NOTES.md`, `data/dalila/`, `.env`, `.venv/`, `.git/`,
  caches, `web/`, `mobile/`, `widget/`. Anything new under `data/`, and any `.env.local` or `platform/.env`,
  would enter the build context.
- `.gitattributes`: `* text=auto eol=lf`, so every text file, scripts included, is checked out with LF.

**Entry points and health**
- `platform/app/api.py:63-68`: `GET /health` returns `{"status": "ok"|"degraded", "modules": {...}}`. It
  **never probes PostgreSQL or Redis** and answers HTTP 200 with the database down. The identity health says
  so explicitly at `platform/modules/identity/contract.py:184-189`. `platform/app/api.py:55-60`:
  `GET /health/{module}` for 13 modules. `platform/app/access.py:36-38`: both are public.
- `platform/app/api.py:30-34`, the lifespan: `identity.ensure_super_admin()` returns `not_configured` when
  `IDENTITY_SUPERADMIN_EMAIL` and `_PASSWORD` are both empty (`platform/modules/identity/service.py:155-179`),
  which is the `.env.example` default. A half-set pair raises `SeedRefused`.
- `platform/modules/inference/runtime.py:40-45`: the runtime is built lazily with "no I/O"; a missing provider
  key is a call-time failure, not a startup failure. Nothing downloads a model: embeddings go to Ollama over
  HTTP (`platform/modules/inference/registry.yaml:26-38`).
- `platform/app/voice.py`: a FastAPI stub on port 8001 (docstring) that serves only `/health`, plus a bus
  consumer started through `connected("voice", consume=True)`.
- `platform/app/worker.py:20`: the Celery broker and backend are `REDIS_URL`; `:21-23` hold the beat schedule
  (daily alerts at 07:00 Tunis); `:57-60` is the task `platform.ping`. Running `-B` writes `celerybeat-schedule`
  into the working directory, which must be writable.
- `platform/kernel/db.py:10-12`: `get_engine()` uses `connect_timeout: 3`; `:21` is `db_available()` (`SELECT 1`).
- `platform/kernel/migrations/__init__.py:120` is `main`; `:81` is `upgrade(database_url=None, owners_=None, *,
  engine=None)`. `platform/kernel/migrations/env.py:17` takes an advisory lock, so upgrade is idempotent and
  serialised. `platform/kernel/migrations/versions/kernel_0001_extensions.py:11-12` creates `vector` and `postgis`.

**Data loading**
- `platform/modules/proc_importers/contract.py:13-20`: `ImportReport(as_of, regenerated_from_raw,
  tender_lots, plan_items, reapplied_steps, conflicts, orphan_events)`. `:23`: `import_afi(from_raw=False)`
  reads `RASSED_DATA_DIR/clean/{tenders_2026,plan_2026}.json`. With `from_raw` it first regenerates `clean/`
  from `raw/suivi_ao_2026.xlsx` and `raw/plan_previsionnel_2026.xlsx` **by writing into `RASSED_DATA_DIR/clean`**.
  It then replaces `proc_contracts.tender_lots` and `plan_items` in one transaction
  (`platform/modules/proc_contracts/adapters/sql.py:132-140`), so it is idempotent. Human-recorded steps are
  reapplied.
- `platform/modules/proc_importers/contract.py:35`: `write_synthetic_dataset(data_dir, as_of=None)` writes
  AFI-shaped workbooks, `clean/*.json` produced by the real importer, and `SYNTHETIC.md` into an empty folder.
  It is deterministic (21 lots and 11 plan items) and refuses the repository's own `data/rassed`.
- `platform/app/cli.py:16-20` and `:120`: `rassed import-afi [--from-raw]`. There is no command that picks the
  real or the synthetic set, and nothing wires any import to Compose.
- `platform/conftest.py:32-41`: the test session generates the synthetic set into a temporary folder, sets
  `RASSED_DATA_DIR` and calls `get_settings.cache_clear()`. `platform/conftest.py:55` holds
  `afi_data_present`, which tests for the two clean JSON files.
- `platform/kernel/testing.py:160`: `temporary_database()`; `:123`: `configured_database(url)`. Both work only
  on databases this process created.
- Nothing identifies a database as "the stack's own": there is no marker, no environment name and no host
  check. `rassed import-afi` will replace the tender tables of whatever `DATABASE_URL` points at.

**Web and widget**
- `web/package.json`: Next `^16.4.6` (the lockfile resolves 16.4.6), next-intl, React 19, with
  `web/package-lock.json` and `web/.npmrc` (`legacy-peer-deps=true`). CI uses Node 22
  (`.github/workflows/tests.yml:56-64`).
- `web/next.config.ts`: only `poweredByHeader: false` inside the next-intl plugin. There is no `output: "standalone"`.
- `web/lib/api.ts:13`: `process.env.API_URL ?? "http://localhost:8000"`, read on the server (`import
  "server-only"`). There is no `NEXT_PUBLIC_*` variable anywhere, so the API URL is already a run-time setting.
- `web/proxy.ts:19`, the matcher: `["/", "/(fr|ar)/:path*", "/(rassed|dalila|admin|sign-in)/:path*"]`.
  `/api/*` and `/widget.js` are not matched, so they need no session.
- `web/app/[locale]/layout.tsx:4`: `next/font/google`. Fonts are fetched **at build time** and self-hosted
  afterwards, so the build needs the network and run time does not.
- There is no web Dockerfile, no web health route (no `route.ts` at all) and nothing in `web/` references the widget.
- `widget/` and `mobile/` hold only a README placeholder each.

**CI and tests**
- `.github/workflows/tests.yml:21-23`: `docker compose up -d --wait postgres redis` on the Compose defaults
  (localhost 5433 and 6379, `:13-14`), then `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` (`:15`). Any skip other
  than `afi_data` fails the job (`platform/kernel/pytest_skip_gate.py`). There is no image job.
- `platform/pyproject.toml`: `[tool.pytest.ini_options]` sets `testpaths ["."]` and markers `integration`,
  `afi_data` and `redis`; `norecursedirs` includes `scripts`. Import-linter's root packages are `app`, `kernel`
  and `modules`; `platform/app/tests/test_architecture.py:10` runs it from pytest. PyYAML is a runtime dependency.
- No test reads `docker-compose.yml`, a Dockerfile or `.dockerignore`.

**Machine facts verified while planning (Docker Desktop client 29.2.1, Compose v5.0.2)**
- `secoresearch/fuseki:5.2.0` exists. It is a multi-arch index with digest
  `sha256:7f0529c7870e2d4119fc3a654ac3df051618fc19b3da72fa8894d3bc6b31dd37` and runs as UID 9008 with
  `FUSEKI_BASE=/fuseki-base`. `wget` is present and `curl` is not. `GET /$/ping` answered within 10 s of start.
  Its entrypoint **prints a generated admin password to the log** on first start when `ADMIN_PASSWORD` is empty
  (`echo "admin=$ADMIN_PASSWORD"`). `od` and `tr` are present. The other candidate, `stain/jena-fuseki:5.1.0`,
  is single-arch (amd64) and was rejected.
- Pinned digests read from the registry:
  - `python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`
  - `node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb`
  - `redis:7.4.12-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe`
  - `postgis/postgis:16-3.6@sha256:d07ce3f06f657b6516c7511412232e97174d7e9dcf4c9fe520109b682b44a201`
- Compose behaviour, from a throwaway project. A service with `image:` only and `pull_policy: never` starts
  from an image another service of the same `up` builds, even when the image did not exist before. `up -d
  --wait` reached healthy while a one-shot service exited 0, with no error printed (the exit code itself was
  not captured). A published host port of `0` gives an ephemeral port bound to the given address.
- **Environment variables exported in WSL do not reach the Windows `docker.exe`** unless their names are in
  `WSLENV` (checked with `cmd.exe`: `[%AFI_PROBE_VAR%]` without it, `[seen]` with it). `image-tests.sh` exports
  `POSTGRES_HOST_PORT`, `REDIS_HOST_PORT` and `API_HOST_PORT` without `WSLENV`, so Compose under `docker.exe`
  never sees them. Only `-p <project>`, a command-line argument, gets through.

**What does not exist**
- A `web` image, a `voice` service, a `fuseki` service, or any health check on `api`, `worker`, `voice` or `web`.
- A readiness signal: the api's `/health` is liveness only.
- A data command, a choice between real and synthetic data, or a guard against loading into a foreign database.
- A Dalila loader, Dalila tables or Dalila synthetic data. That work is issue #25 (open) and PLAN D1-01.
  Dalila "starts" today as screens of the shared web app (`web/app/[locale]/(dalila)`) served by the shared api.
- A widget build. `widget/` is a placeholder.
- An image build in CI, a build script, or a test of any Docker file.
- Locked Python dependencies. `pyproject.toml` uses ranges, so the platform image is not byte-reproducible.
  See Risks.

## Approach

One modular Compose stack, three images that we build (`afi-platform`, `afi-postgres`, `afi-web`) and three
pinned external images (`redis`, `fuseki`, the bases). Every guarantee below is a rule with a test that fails
if it is broken.

### Image names, project names, build once (R4)

- **One variable names every image we build:** `afi-platform:${AFI_IMAGE_TAG:-dev}`,
  `afi-postgres:${AFI_IMAGE_TAG:-dev}` and `afi-web:${AFI_IMAGE_TAG:-dev}`. The default `dev` keeps today's
  names, so nothing changes for a developer. Test: `ops_tests/test_compose.py::test_built_images_use_the_tag_variable`.
- **Each image has exactly one builder.** `api` carries the platform `build:`. `migrate`, `worker`, `voice` and
  `load` use `image:` only, with `pull_policy: never`. This removes the triple build and its snapshot race,
  verified on this machine's Compose. Test: `test_each_image_is_built_by_one_service`.
- **Per-checkout names.** `scripts/docker/checkout-env.sh [<checkout>]` prints two lines:
  `AFI_IMAGE_TAG=<slug>` and `COMPOSE_PROJECT_NAME=afi-<slug>`. Here `<slug>` is the checkout folder's basename,
  lowercased, every character outside `[a-z0-9]` replaced with `-`, cut to 40 characters, plus `-` and the
  first 8 hex characters of the SHA-256 of the checkout's physical path (`pwd -P`). Two checkouts with the same
  folder name in different places still differ, and the values are safe for word splitting (`[a-z0-9-]` only).
  Test: `ops_tests/test_build_files.py::test_checkout_env_is_stable_distinct_and_safe`.
- **Under WSL with `docker.exe`, the scripts export `WSLENV`** for every variable they pass to Compose, through
  `scripts/docker/lib.sh`. Without that, the Windows client never sees them (verified).

**How `image-tests.sh` should use it.** The dispatcher edits that script; it is outside this tree.

```bash
if [ -x "$CO/scripts/docker/checkout-env.sh" ]; then
  export $("$CO/scripts/docker/checkout-env.sh" "$CO")      # AFI_IMAGE_TAG, COMPOSE_PROJECT_NAME
  P="$COMPOSE_PROJECT_NAME"
else
  P="afi-$(basename "$CO" | ...)"                           # branches cut before this change: unchanged
fi
export POSTGRES_HOST_PORT=0 REDIS_HOST_PORT=0 API_HOST_PORT=0 WEB_HOST_PORT=0   # ephemeral, no probing
export WSLENV="${WSLENV:+$WSLENV:}AFI_IMAGE_TAG:COMPOSE_PROJECT_NAME:POSTGRES_HOST_PORT:REDIS_HOST_PORT:API_HOST_PORT:WEB_HOST_PORT:AFI_ENV_FILE"
# the API address is then "$D" compose -p "$P" port api 8000
```

`COMPOSE_PARALLEL_LIMIT=1` and the retry can go: the race is gone. Keep the tree checksum for one more cycle
as a cross-check, then drop it. The `-v ./platform/conftest.py` mount can go too, because the image now
contains `conftest.py`. `platform/ops_tests` is not copied into the image, so the in-image `pytest` neither
collects nor skips it.

### Platform image (R2, R8)

- Base `python:3.12.16-slim-bookworm@sha256:44cf…8c64`. The code is root-owned and read-only for the runtime
  user: drop `chown -R afi /srv` and use `USER 10001` (created with `useradd --uid 10001`). The only runtime
  write is Celery beat's schedule, moved to `/tmp` with `-s /tmp/celerybeat-schedule`.
- Copies `platform/conftest.py` too: a test-configuration file with no data. That makes the image test-capable
  without a mount.
- **Rule catalogue (`data/rassed/rules`): stays in the image, and the Compose mount that shadows it is removed.**
  It is code-like configuration, not data. It defines thresholds and deadlines that the `proc_rules` code
  interprets, is versioned and reviewed with that code, and is covered by unit tests run against that code
  version. It holds no AFI records. Mounting it would let the running stack interpret a different catalogue
  from the one the image was tested with, which is the same class of defect as the overwritten tag.
  A deliberate override remains possible through `RASSED_RULES_FILE`.
- **Evaluation sets (`eval/`): stay in the image.** They are invented test material (R2). They are read only
  by `python -m app.evaluation` (`platform/app/evaluation/loader.py:285`) and its tests, and both ship in the
  image. Mounting them would make the in-image test run depend on the host checkout.
- **AFI's files never enter a build context.** The root `.dockerignore` becomes an allowlist: `*`, then `!` for
  exactly `platform/pyproject.toml`, `platform/conftest.py`, `platform/app`, `platform/kernel`,
  `platform/modules`, `platform/scripts`, `data/rassed/rules` and `eval`. After those, it re-excludes caches
  and `**/.env` and `**/.env.*`. Anything not named, `data/dalila/afi.sql` included, never reaches the daemon.
  Tests: `test_dockerignore_is_an_allowlist` (static), plus `scripts/docker/check-contexts.sh` (Docker, with
  decoy files; see below).
- **Health without lying.** New `platform/app/healthcheck.py`, run as `python -m app.healthcheck
  {api|voice|worker} [--url URL]`, exits 0 only when:
  - `api`: `GET http://127.0.0.1:8000/health` answers 200 within 3 s, **and** `kernel.db.db_available()` is
    true (3 s connect timeout), **and** Redis answers `PING` within 2 s.
  - `voice`: `GET http://127.0.0.1:8001/health` answers 200 within 3 s, and Redis answers.
  - `worker`: a Celery control ping to this container's own node (`celery@<socket.gethostname()>`) answers
    within 5 s, and the database is reachable.

  It prints one short line, `ok` or `unhealthy: <check name>`, and **never prints a URL, host or credential**.
  A `degraded` body with HTTP 200 counts as healthy: model providers left unconfigured is a supported state (R8).
  Tests: `platform/app/tests/test_healthcheck.py`.
- The Dockerfile declares `HEALTHCHECK … python -m app.healthcheck api` as the image default. Compose
  overrides it per service.

### Web image (R6)

- `web/next.config.ts` gains `output: "standalone"`. `web/Dockerfile` has three stages on
  `node:22.23.5-bookworm-slim@sha256:be97…ebd6eb`:
  - `deps`: `npm ci` from `package.json`, `package-lock.json` and `.npmrc`.
  - `build`: `next build`, with `NEXT_TELEMETRY_DISABLED=1`.
  - `run`: copies `.next/standalone`, `.next/static` and `public`. Everything is root-owned except a writable
    `.next/cache` owned by `node`. Runs `USER node`, `ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000`, and
    `CMD ["node","server.js"]`.
- The build context is `web/` itself, with its own `web/.dockerignore`: `node_modules`, `.next`, `.env`,
  `.env.*`, `AGENTS.md`, `.git`, `*.log`. Nothing outside `web/` can enter.
- **Configured only at run time.** `API_URL` (already server-side, `web/lib/api.ts:13`), `AUTH_MODE` and
  `API_SESSION_COOKIE` come from Compose. No `NEXT_PUBLIC_*` variable is added; no build argument exists.
- **No network at run time.** Fonts are fetched during `next build` and self-hosted; the running server calls
  only `API_URL`. The build itself needs the network for npm and Google Fonts. That is accepted and stated
  under Risks.
- New `web/app/api/health/route.ts` (`dynamic = "force-dynamic"`). `GET` returns 200
  `{"status":"ok","api":"ok"}` when `GET ${API_URL}/health` answers 200 within 2 s. Otherwise it returns 503
  `{"status":"degraded","api":"unreachable"}`. The body never contains the API URL. A web container whose API
  is gone is therefore not reported healthy. `web/Dockerfile` has a `HEALTHCHECK` that runs `node -e` with
  `fetch` against `http://127.0.0.1:3000/api/health`, and Compose repeats it.
- **Widget: placeholder.** `widget/` has no code yet, so the image serves `web/public/widget.js` at
  `/widget.js`: a comment saying the widget is not built yet, and no executable statement. When the widget
  gets a build, its bundle replaces that file. That is the widget's own work, not this issue's.

### Compose stack (R5, R8)

The whole file is specified under U5. Its rules:
- Long-running services (`postgres`, `redis`, `fuseki`, `api`, `worker`, `voice`, `web`) each have a health
  check with `test`, `interval`, `timeout`, `retries` and `start_period`. One-shot services (`migrate`, `load`)
  have `restart: "no"` and publish nothing.
- Every published port is `${AFI_BIND_ADDRESS:-127.0.0.1}:${X_HOST_PORT:-default}:port`. Loopback is the
  default, and the defaults stay those of today: `5433`, `6379` and `8000`, plus `3000` for web. CI connects to
  `localhost:5433` and `localhost:6379`, so it is unaffected. `fuseki`, `voice` and `worker` publish nothing.
- **PostgreSQL health is checked over TCP** (`pg_isready -h 127.0.0.1`). The image's temporary initdb server
  listens only on the socket, so a socket check can report ready before the real server accepts TCP. That is
  exactly when `migrate` would connect and fail.
- External images are pinned by digest: `redis:7.4.12-alpine@…`, `secoresearch/fuseki:5.2.0@…`.
- **Fuseki (R5):** pinned image, named volume `fusekidata` at `/fuseki-base`, health check `wget` on `/$/ping`,
  no host port, no data. The entrypoint is wrapped so the admin password is never printed. It is
  `FUSEKI_ADMIN_PASSWORD` when set, otherwise 16 random bytes in hex, generated at each start and never
  written to the log. No module uses Fuseki yet.
- **Secrets stay out of images and out of `web`.** Platform services read `.env` at run time through
  `env_file: path: ${AFI_ENV_FILE:-.env}, required: false`; `web` and `fuseki` get no `env_file`. No service
  has build `args`. No literal secret appears in the file: the only credential default is the local
  `POSTGRES_PASSWORD` default `afi_local`, already in use today and bound to loopback.
- Platform services pin `RASSED_TENDER_SOURCE: db`, `RASSED_DATA_DIR: data/rassed` and
  `RASSED_RULES_FILE: data/rassed/rules/rules_draft.yaml` in `environment:`, which takes precedence over
  `env_file`. A developer's `.env` holding a host path or `json` therefore cannot break the containers.
  `api`, `worker` and `voice` mount nothing.
- `docker compose up` on a clean machine, after `cp .env.example .env` and with no provider key, builds the
  three images once each and reaches healthy. Superadmin and providers left unconfigured are the
  `.env.example` defaults, and both are supported states.

### One command loads the data (R3)

`docker compose run --rm load`, documented as the single command. The `load` service is in profile `tools`,
so `up` does not start it. It runs `python -m app.load_data`, depends on `postgres` (healthy) and `migrate`
(completed), and mounts `${AFI_DATA_DIR:-./data/rassed}` read-only at `/srv/afi-data`
(`AFI_LOAD_DATA_DIR=/srv/afi-data`). New `platform/app/load_data.py`:

1. **Refuse a database that is not the stack's own.** The stack's PostgreSQL image marks its database at
   creation: an initdb script runs `ALTER DATABASE <POSTGRES_DB> SET afi.stack = 'compose'`. The loader reads
   `SELECT current_setting('afi.stack', true)` and continues only when the value is exactly `compose`.
   Otherwise it prints, in French, that the database is not the stack's, and that nothing was loaded. It exits
   2 **before any write**, and never prints the URL. A Railway database, a developer's own PostgreSQL, or a
   second database inside the stack has no marker. The constants (`STACK_SETTING = "afi.stack"`,
   `STACK_MARKER = "compose"`) live in `app/load_data.py`; an ops test checks that the initdb script uses the
   same two strings.
2. **Choose the source, with no silent fallback.** Read the mounted folder `D`:
   - `D/clean/tenders_2026.json` and `D/clean/plan_2026.json` both present: source `afi_clean`. Load them as
     they are; nothing is written to `D`.
   - Otherwise, `D/raw/suivi_ao_2026.xlsx` and `D/raw/plan_previsionnel_2026.xlsx` both present: source
     `afi_raw`. Copy the two workbooks into a fresh temporary folder, regenerate `clean/` there, load, then
     delete the temporary folder. `D` is never written.
   - Exactly one file of a pair present, and no complete pair: **refuse, exit 3**, and name the missing file.
     A half-copied AFI folder must not silently become a synthetic load.
   - No file of either pair (empty or absent folder): source `synthetic`. Generate the set with
     `write_synthetic_dataset(<fresh temp folder>, as_of=get_settings().today())` and load it.
   - If `D` holds `SYNTHETIC.md` next to a complete pair, the source is reported as `synthetic`, origin
     `mounted`: a mounted synthetic set is never labelled as AFI data.
3. **Load** with `modules.proc_importers.contract.import_afi(from_raw=…)` after pointing `RASSED_DATA_DIR` at
   the chosen folder, the same way `platform/conftest.py:37-39` does. `RASSED_DATA_DIR` and the settings cache
   are restored in a `finally`. The import replaces the tables in one transaction, so a second run leaves the
   same rows.
4. **Report.** Human lines in French: source (`données AFI (fichiers clean)`, `données AFI (classeurs bruts)`
   or `jeu synthétique (simulé), aucune donnée AFI`), reference date, `lots chargés`, `lignes du plan`. With
   `--json`, a single JSON object `{"source", "origin", "as_of", "tender_lots", "plan_items"}`. **The output
   holds counts and labels only, never a row value, an object, a path inside `D`, or a URL.**
5. Exit codes: 0 loaded, 1 error (database unreachable, schema not migrated; the message names the cause
   without the URL), 2 not the stack's database, 3 ambiguous data folder.

Existing developer volumes predate the marker, so the loader refuses them. `docs/docker.md` gives the
one-line adoption command (`docker compose exec postgres psql -U afi -d afi -c "ALTER DATABASE afi SET
afi.stack = 'compose'"`), as well as `docker compose down -v`.

**Dalila** has no loader and no tables yet: its import from the dump is #25 (open). Per R3, the one command
loads what loaders exist, which is Rassed's tender tracking and annual plan. `docs/docker.md` says so, and the
command prints nothing about Dalila.

### Builds for CI, smoke, and the context check (R1, R9)

- `scripts/docker/build-images.sh` builds every image exactly as CI should, in one line:
  1. Run `check-contexts.sh`.
  2. Run `compose build` (three distinct images, one builder each).
  3. Check each built image: the user is not root for platform and web; `/srv/data` holds only
     `rassed/rules`; there is no `.env` anywhere under `/srv` or `/app`; `docker history --no-trunc` contains
     no `password|secret|token|api_key`, case-insensitive.

  Exit 0 ok, 1 failure, 4 Docker unavailable.
- `scripts/docker/check-contexts.sh` creates decoy files that must be excluded, unless a file of that name
  already exists, and records exactly which ones it created:
  - `data/rassed/raw/zz-context-probe.xlsx`
  - `data/rassed/clean/zz-context-probe.json`
  - `data/dalila/zz-context-probe.sql`
  - `platform/.env.zz-context-probe`
  - `.env.zz-context-probe`
  - `web/.env.zz-context-probe`

  It then sends each real context to BuildKit with `printf 'FROM scratch\nCOPY . /\n' | docker build -f -
  --output type=tar,dest=- <ctx> | tar -t`, for `.` (with the root `.dockerignore`) and for `web`. It fails if
  any listed path is under `data/` other than `data/rassed/rules/`, is named `.env` or `.env.*`, or is under
  `.git/`, `node_modules/` or `.next/`. The created decoys and directories are removed in an `EXIT` trap. This
  is the Docker-side truth behind the static `.dockerignore` test. It catches `data/dalila/afi.sql` too, which
  git tracks.
- `scripts/docker/smoke.sh` (Docker; the dispatcher runs it on this machine) starts a throwaway stack and
  checks it end to end. The steps are listed under U8.

**Workflow change for the repository owner (R1).** No commit of this plan touches `.github/workflows/`. The
pull request description carries this, to append under `jobs:` in `.github/workflows/tests.yml`:

```yaml
  images:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Build every image (contexts checked, no data, non-root)
        run: scripts/docker/build-images.sh
      - name: Start the stack, load the synthetic set, check it, tear down
        run: scripts/docker/smoke.sh --no-build
```

## Work units

Paths are relative to the worktree root. No unit installs anything, builds an image, or starts a service: the
dispatcher provides the Python and Node environments and Docker. Everything user-facing is in French.

### U1: Platform image and its health check

- **Module:** `platform/` (image) and `platform/app` (new entry file)
- **Depends on:** none
- **Files:** `platform/Dockerfile`, `platform/app/healthcheck.py` (new), `platform/app/tests/test_healthcheck.py` (new)
- **Change:**
  - `platform/Dockerfile`:
    - `FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`.
    - Keep the `ENV` line and add `PIP_DISABLE_PIP_VERSION_CHECK=1`.
    - Keep the same `COPY`s and add `COPY platform/conftest.py ./conftest.py`; keep `pip install -e .`.
    - Keep `COPY data/rassed/rules /srv/data/rassed/rules` and `COPY eval /srv/eval`. Replace the two comments
      with the R2 reasoning from the Approach in one line each.
    - Replace the `useradd`/`chown` line with `RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin afi`
      (no `chown`), then `USER 10001`.
    - `EXPOSE 8000 8001`.
    - `HEALTHCHECK --interval=15s --timeout=10s --start-period=30s --retries=5 CMD ["python", "-m",
      "app.healthcheck", "api"]`.
    - Keep the `CMD`.
    - Update the header comment: build from the repo root; no data baked in except the rule catalogue and the
      invented evaluation sets, with the reason for each.
  - `platform/app/healthcheck.py`: a module docstring, then:
    - `check_http(url: str, timeout: float = 3.0) -> bool`: `urllib.request`, true only on status 200.
    - `check_database() -> bool`: `kernel.db.db_available()`, catching every exception.
    - `check_redis(timeout: float = 2.0) -> bool`: `redis.Redis.from_url(get_settings().redis_url,
      socket_timeout=timeout, socket_connect_timeout=timeout).ping()`, catching every exception.
    - `check_worker(timeout: float = 5.0) -> bool`: `from app.worker import app as celery_app`;
      `celery_app.control.ping(destination=[f"celery@{socket.gethostname()}"], timeout=timeout)` is non-empty.
      Use the name Celery actually exposes in `platform/app/worker.py`; read it, do not guess.
    - `main(argv: list[str] | None = None) -> int`: argparse with a positional `mode` in
      `{api, voice, worker}` and an optional `--url`. The defaults are `http://127.0.0.1:8000/health` for api
      and `http://127.0.0.1:8001/health` for voice. Run the checks for the mode in the order the Approach
      gives, stop at the first failure, print `ok` or `unhealthy: <http|database|redis|worker>`, and return
      0 or 1. Never print a URL, host or exception text.
    - `if __name__ == "__main__": sys.exit(main())`.
    - Imports only stdlib, `kernel`, `redis`, and `app.worker` (lazily, in `check_worker`). No `modules.*` import.
- **Tests:** `platform/app/tests/test_healthcheck.py`. Use a stdlib `http.server` stub on `127.0.0.1:0` in a
  thread for HTTP.
  - `test_http_200_is_healthy`, `test_http_503_is_unhealthy`, `test_closed_port_is_unhealthy`.
  - `test_http_answer_slower_than_timeout_is_unhealthy_within_bound`: the stub sleeps 5 s; `check_http(...,
    timeout=1)` returns false and the call takes under 3 s.
  - `test_degraded_body_with_200_is_healthy`: providers unconfigured is a supported state.
  - `test_api_mode_fails_when_database_unreachable`: monkeypatch `DATABASE_URL` to a closed local port, clear
    the `get_settings` and `get_engine` caches, and restore them afterwards. `main(["api", "--url", stub])`
    returns 1 and prints `unhealthy: database`.
  - `test_api_mode_passes_with_live_database_and_redis`: marked `integration` and `redis`. CI provides both.
  - `test_worker_mode_without_a_worker_is_unhealthy`: marked `redis`; no worker is running for this hostname.
  - `test_output_never_contains_url_or_password`: with a `DATABASE_URL` holding a recognisable password and a
    closed port, the captured output contains neither the password nor the host.
  - No test may skip: integration and redis tests rely on CI's services, as existing ones do.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_healthcheck.py -rs` is green.

### U2: The data command

- **Module:** `platform/app` (new entry file)
- **Depends on:** none (uses the existing `modules.proc_importers.contract` and `kernel`)
- **Files:** `platform/app/load_data.py` (new), `platform/app/tests/test_load_data.py` (new)
- **Change:** `platform/app/load_data.py`, as specified in "One command loads the data" in the Approach:
  - Constants: `STACK_SETTING = "afi.stack"`, `STACK_MARKER = "compose"`, `CLEAN_FILES =
    ("tenders_2026.json", "plan_2026.json")`, `RAW_FILES = ("suivi_ao_2026.xlsx", "plan_previsionnel_2026.xlsx")`,
    exit codes `LOADED=0`, `FAILED=1`, `NOT_STACK_DATABASE=2`, `AMBIGUOUS_DATA=3`.
  - `is_stack_marker(value: str | None) -> bool`: true only for exactly `"compose"`.
  - `database_marker() -> str | None`: `SELECT current_setting('afi.stack', true)` on `kernel.db.get_engine()`.
  - `class AmbiguousData(Exception)` carries the missing file name only.
  - `choose_source(data_dir: Path) -> Source`: `Source` is a small frozen dataclass with
    `kind: Literal["afi_clean","afi_raw","synthetic"]` and `origin: Literal["mounted","generated"]`. It
    applies the rules of step 2 in order and raises `AmbiguousData`. A missing `data_dir` counts as empty.
  - `load(data_dir: Path) -> dict`: the marker check first, then the source, then the import in a temporary
    folder where needed (`tempfile.TemporaryDirectory`).
    - Point `RASSED_DATA_DIR` at the folder and call `kernel.config.get_settings.cache_clear()`.
    - Call `import_afi(from_raw=(kind == "afi_raw"))`.
    - Restore the previous `RASSED_DATA_DIR` value (or remove it) and clear the cache in `finally`.
    - Return `{"source", "origin", "as_of", "tender_lots", "plan_items"}`, with values from `ImportReport`.
  - `main(argv=None) -> int`: `--data-dir` (default: the env var `AFI_LOAD_DATA_DIR`, else `/srv/afi-data`) and
    `--json`. Map the outcomes to the exit codes. Print the French lines or the JSON. A raised exception whose
    class name is `SchemaNotMigrated` maps to 1 with "lancez d'abord les migrations"; any other exception
    prints its class name only.
  - `if __name__ == "__main__": sys.exit(main())`.
  - Import only `kernel.*` and `modules.proc_importers.contract`, which import-linter allows.
- **Tests:** `platform/app/tests/test_load_data.py`.
  - Unit tests, no database:
    - `test_choose_source_empty_or_missing_dir_is_synthetic`
    - `test_choose_source_clean_pair_is_afi_clean`
    - `test_choose_source_clean_pair_wins_over_raw`
    - `test_choose_source_raw_pair_without_clean_is_afi_raw`
    - `test_choose_source_single_clean_file_is_ambiguous` (each of the two files alone)
    - `test_choose_source_single_raw_file_is_ambiguous`
    - `test_choose_source_mounted_synthetic_set_is_labelled_synthetic`
    - `test_marker_accepts_only_exact_value`: `None`, `""`, `"Compose"`, `" compose"`, `"compose "` and
      `"compose2"` are refused; `"compose"` is accepted.

    Build the folders by calling `write_synthetic_dataset` into `tmp_path` and deleting files, so the files
    have the real shape.
  - `integration` tests: `temporary_database()`, then migrate it exactly as
    `platform/modules/proc_importers/tests/test_importers.py:24-36` does (`upgrade(engine=guarded_engine(url))`), then
    `ALTER DATABASE <name> SET afi.stack = 'compose'` on an AUTOCOMMIT connection (skipped only in the refusal
    test), then `configured_database(url)`.
    - `test_refuses_database_without_marker_and_writes_nothing`: exit 2; `proc_contracts.tender_lots` count
      is 0; the output contains no part of the URL.
    - `test_loads_synthetic_when_folder_empty`: exit 0; `source == "synthetic"`; 21 lots and 11 plan items; the
      human output contains `simulé`.
    - `test_second_run_is_idempotent`: two runs, the same counts, and the table still holds 21 rows.
    - `test_mounted_clean_files_load_as_afi_data_and_folder_untouched`: synthetic set minus `SYNTHETIC.md`;
      `source == "afi_clean"`; the folder's file list and mtimes are unchanged.
    - `test_raw_only_never_writes_into_mounted_folder`: no `clean/` appears in the folder.
    - `test_ambiguous_folder_exits_3_and_writes_nothing`.
    - `test_output_holds_counts_and_labels_only`: the output contains no `Objet fictif` and no lot reference
      string from the synthetic set.
    - `test_settings_restored_after_run`: `RASSED_DATA_DIR` equals its value before the run (conftest's
      synthetic folder).
  - No test may skip.
- **Done when:** `cd platform && lint-imports && pytest app/tests/test_load_data.py -rs` is green with
  PostgreSQL up.

### U3: Web image, health route, widget placeholder

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/Dockerfile` (new), `web/.dockerignore` (new), `web/next.config.ts`,
  `web/app/api/health/route.ts` (new), `web/public/widget.js` (new), `web/tests/container.test.ts` (new)
- **Change:**
  - `next.config.ts`: add `output: "standalone"` next to `poweredByHeader: false`. Change nothing else.
  - `Dockerfile`: as described in the Approach.
    - Three stages, all `FROM node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb`.
    - `deps` stage: `COPY package.json package-lock.json .npmrc ./`, then `RUN npm ci`.
    - `build` stage: `COPY --from=deps /app/node_modules ./node_modules`, `COPY . .`, and
      `NEXT_TELEMETRY_DISABLED=1`, then `RUN npm run build`.
    - `run` stage: `NODE_ENV=production`, `NEXT_TELEMETRY_DISABLED=1`, `HOSTNAME=0.0.0.0`, `PORT=3000`.
      Copy `.next/standalone` to `./`, `.next/static` to `./.next/static`, and `public` to `./public`.
      `RUN mkdir -p .next/cache && chown node:node .next/cache`. `USER node`, `EXPOSE 3000`.
    - `HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 CMD ["node", "-e",
      "fetch('http://127.0.0.1:3000/api/health').then(r=>process.exit(r.status===200?0:1)).catch(()=>process.exit(1))"]`.
    - `CMD ["node", "server.js"]`.
    - No `ARG`, and no `ENV` holding anything secret-like.
  - `.dockerignore`: `node_modules`, `.next`, `.env`, `.env.*`, `AGENTS.md`, `.git`, `*.log`, `next-env.d.ts`.
  - `app/api/health/route.ts`:
    - `export const dynamic = "force-dynamic"`.
    - `GET` reads `process.env.API_URL ?? "http://localhost:8000"`.
    - It fetches `${base}/health` with `cache: "no-store"` and `signal: AbortSignal.timeout(2000)`.
    - It returns `Response.json({status:"ok", api:"ok"})` on 200, and `Response.json({status:"degraded",
      api:"unreachable"}, {status: 503})` otherwise, rejection and timeout included.
    - The body never contains the base URL.
  - `public/widget.js`: a block comment in French ("Emplacement du widget : le widget n'est pas encore
    construit…"), under 1 KB. No statement, no URL.
- **Tests:** `web/tests/container.test.ts` (vitest, node environment, `fetch` mocked):
  - `health returns 200 when the API answers 200`.
  - `health returns 503 when the API answers 500`.
  - `health returns 503 when fetch rejects`.
  - `health returns 503 when the API is slower than 2 s`: a mocked fetch that honours the abort signal; fake
    timers if needed.
  - `health body never contains API_URL`: set it to `http://hidden-host:1234`.
  - `health calls the default URL when API_URL is unset`.
  - `next config uses standalone output`: import the default export of `next.config.ts` and check `output`.
  - `widget placeholder exists, is small and holds no URL or code`: under 1 KB; no `http`, no `fetch`, no `(`
    outside the comment.
- **Done when:** `cd web && npm run typecheck && npm test && npm run build` is green.

### U4: PostgreSQL image, pinned and marked

- **Module:** `docker/postgres`
- **Depends on:** none
- **Files:** `docker/postgres/Dockerfile`, `docker/postgres/initdb/20-afi-stack-marker.sh` (new)
- **Change:**
  - `Dockerfile`:
    - `FROM postgis/postgis:16-3.6@sha256:d07ce3f06f657b6516c7511412232e97174d7e9dcf4c9fe520109b682b44a201`.
    - Keep the pgvector install and the removal of `10_postgis.sh`.
    - Add `COPY initdb/20-afi-stack-marker.sh /docker-entrypoint-initdb.d/20-afi-stack-marker.sh`.
    - Add a comment that the server process runs as `postgres`: the base entrypoint drops root before
      starting it, and setting `user:` in Compose would break volume initialisation on Docker Desktop.
  - `20-afi-stack-marker.sh` (LF, POSIX sh; the base entrypoint sources it, so it needs no exec bit), exactly:

    ```sh
    #!/bin/sh
    # Marks this database as the Compose stack's own: the data command (python -m app.load_data)
    # refuses any database without this setting. Runs once, when the data volume is created.
    set -eu
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
    SELECT format('ALTER DATABASE %I SET afi.stack = %L', current_database(), 'compose') \gexec
    SQL
    ```
- **Tests:** static checks in U6 (`test_initdb_marker_matches_loader`, `test_every_from_is_pinned`,
  `test_shell_files_are_lf_and_parse`). Behaviour is covered by U2's integration tests, which set the same
  setting, and by U8's smoke, which loads into the marked database and is refused on an unmarked one.
- **Done when:** the U6 tests pass. The image itself is built by the dispatcher through `build-images.sh`.

### U5: Compose file, root build context, environment example

- **Module:** repository root
- **Depends on:** none (names fixed by this plan: `app.healthcheck`, `app.load_data`, `web/Dockerfile`,
  `docker/postgres/initdb`)
- **Files:** `docker-compose.yml`, `.dockerignore`, `.env.example`
- **Change:**
  - `docker-compose.yml`, in this shape. Keep comments short and in English like the current file.

    ```yaml
    x-platform: &platform
      image: afi-platform:${AFI_IMAGE_TAG:-dev}
      pull_policy: never            # built once, by the api service
      env_file:
        - path: ${AFI_ENV_FILE:-.env}
          required: false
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
      postgres:            # build docker/postgres, image afi-postgres:${AFI_IMAGE_TAG:-dev}, same env as today
        ports: ["${AFI_BIND_ADDRESS:-127.0.0.1}:${POSTGRES_HOST_PORT:-5433}:5432"]
        healthcheck: pg_isready -h 127.0.0.1 -U ... -d ...; interval 5s, timeout 5s, retries 12, start_period 30s
      redis:               # redis:7.4.12-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
        ports: ["${AFI_BIND_ADDRESS:-127.0.0.1}:${REDIS_HOST_PORT:-6379}:6379"]
        healthcheck: redis-cli ping; interval 5s, timeout 3s, retries 10, start_period 10s
      fuseki:              # secoresearch/fuseki:5.2.0@sha256:7f0529c7870e2d4119fc3a654ac3df051618fc19b3da72fa8894d3bc6b31dd37
        entrypoint: ["sh", "-c", "export ADMIN_PASSWORD=\"$${FUSEKI_ADMIN_PASSWORD:-$$(od -An -tx1 -N16 /dev/urandom | tr -d ' \\n')}\"; exec /docker-entrypoint.sh \"$$@\"", "fuseki"]
        command: ["java", "-cp", "*:/javalibs/*", "org.apache.jena.fuseki.cmd.FusekiCmd"]
        environment: {FUSEKI_ADMIN_PASSWORD: "${FUSEKI_ADMIN_PASSWORD:-}"}
        volumes: [fusekidata:/fuseki-base]
        healthcheck: ["CMD-SHELL", "wget -qO- http://127.0.0.1:3030/$$/ping >/dev/null || exit 1"]; interval 10s, timeout 5s, retries 10, start_period 30s
        # no ports: no module uses Fuseki yet
      migrate:  {<<: *platform, command: [python, -m, kernel.migrations, upgrade], restart: "no", depends_on: postgres healthy}
      api:
        <<: *platform
        build: {context: ., dockerfile: platform/Dockerfile}
        pull_policy: missing
        command: [uvicorn, app.api:app, --host, 0.0.0.0, --port, "8000"]
        depends_on: postgres healthy, redis healthy, migrate completed_successfully
        ports: ["${AFI_BIND_ADDRESS:-127.0.0.1}:${API_HOST_PORT:-8000}:8000"]
        healthcheck: [CMD, python, -m, app.healthcheck, api]; interval 15s, timeout 10s, retries 5, start_period 30s
      worker:
        <<: *platform
        command: [celery, -A, app.worker, worker, -B, -s, /tmp/celerybeat-schedule, --loglevel=info]   # -B: daily alert schedule (07:00 Tunis)
        depends_on: same as api
        healthcheck: [CMD, python, -m, app.healthcheck, worker]; interval 30s, timeout 20s, retries 3, start_period 60s
      voice:
        <<: *platform
        command: [uvicorn, app.voice:app, --host, 0.0.0.0, --port, "8001"]
        depends_on: redis healthy, migrate completed_successfully
        healthcheck: [CMD, python, -m, app.healthcheck, voice]; interval 15s, timeout 10s, retries 5, start_period 30s
      web:
        build: {context: web}
        image: afi-web:${AFI_IMAGE_TAG:-dev}
        environment: {API_URL: "http://api:8000", AUTH_MODE: api, API_SESSION_COOKIE: "${API_SESSION_COOKIE:-afi_session}", HOSTNAME: 0.0.0.0, PORT: "3000"}
        depends_on: api healthy
        ports: ["${AFI_BIND_ADDRESS:-127.0.0.1}:${WEB_HOST_PORT:-3000}:3000"]
        healthcheck: the node fetch command of web/Dockerfile; interval 15s, timeout 5s, retries 5, start_period 20s
      load:
        <<: *platform
        profiles: [tools]
        command: [python, -m, app.load_data]
        restart: "no"
        environment: {<<: *platform-env, AFI_LOAD_DATA_DIR: /srv/afi-data}
        volumes: ["${AFI_DATA_DIR:-./data/rassed}:/srv/afi-data:ro"]
        depends_on: postgres healthy, migrate completed_successfully

    volumes: {pgdata: {}, fusekidata: {}}
    ```

    Write it out in normal block YAML. The inline shorthand above is for the plan only. Run
    `python -c "import yaml,sys; yaml.safe_load(open('docker-compose.yml'))"` to confirm it parses. Do not run Docker.
  - `.dockerignore`: the allowlist given in the Approach, with a header comment saying that the build context
    holds only what the platform image copies and that AFI's data never reaches the daemon. The
    `docker/postgres` and `web` contexts are separate.
  - `.env.example`: append a section `# Pile Docker (docker compose)` with:
    - `AFI_IMAGE_TAG=dev`
    - `AFI_BIND_ADDRESS=127.0.0.1`
    - `API_HOST_PORT=8000`
    - `REDIS_HOST_PORT=6379`
    - `WEB_HOST_PORT=3000`
    - `AFI_DATA_DIR=./data/rassed`
    - `FUSEKI_ADMIN_PASSWORD=`

    Give each a one-line French comment. Say that `FUSEKI_ADMIN_PASSWORD` stays empty here (a random one is
    generated at each start) and, when set, holds letters and digits only. Do not change existing lines.
- **Tests:** U6.
- **Done when:** the file parses as YAML. The U6 tests check the rest.

### U6: Ops tests, run in CI without Docker

- **Module:** `platform/ops_tests` (new test package; not an import-linter root package and not copied into any image)
- **Depends on:** U1, U2, U3, U4, U5, U7
- **Files:** `platform/ops_tests/__init__.py` (new, empty), `platform/ops_tests/test_compose.py` (new),
  `platform/ops_tests/test_build_files.py` (new)
- **Change:** each checker is a small function that takes parsed content and returns a list of violations.
  Each checker is tested once against a deliberately bad fixture, so a broken checker fails, and once against
  the real file. `REPO = Path(__file__).resolve().parents[2]`. Use PyYAML `safe_load`, which resolves `<<`
  merges.
- **Tests:**
  - `test_compose.py`:
    - `test_long_running_services_have_full_healthchecks`
    - `test_one_shot_services_are_migrate_and_load_only`: `restart: "no"`, no ports.
    - `test_built_images_use_the_tag_variable`: each matches `^afi-[a-z]+:\$\{AFI_IMAGE_TAG:-dev\}$`.
    - `test_each_image_is_built_by_one_service`: services sharing an image without `build` have
      `pull_policy: never`.
    - `test_external_images_pinned_by_digest`: `@sha256:[0-9a-f]{64}$`.
    - `test_published_ports_bind_the_variable_address`, and fuseki, worker and voice publish none.
    - `test_no_literal_secret_in_environment`: keys matching `(?i)password|secret|token|key` must be
      interpolations. The only literal default allowed is `afi_local`, inside `${POSTGRES_PASSWORD:-afi_local}`.
      The bad fixture has `LUNAROUTE_API_KEY: abc`.
    - `test_no_build_args`
    - `test_only_load_mounts_a_host_path_and_read_only`: target `/srv/afi-data`; no mount of `.env`,
      `data/dalila`, `raw` or `clean`.
    - `test_web_and_fuseki_get_no_env_file`
    - `test_platform_env_file_is_optional_and_variable`
    - `test_postgres_health_is_tcp`
    - `test_fuseki_password_never_literal_and_volume_named`
    - `test_load_is_in_tools_profile`
    - `test_ci_defaults_kept`: postgres host-port default 5433, redis 6379, api 8000. CI depends on them
      (`.github/workflows/tests.yml:13-14`).
  - `test_build_files.py`:
    - `test_every_from_is_pinned`: all three Dockerfiles.
    - `test_final_user_is_not_root`: platform and web.
    - `test_no_secret_like_arg_or_env`
    - `test_platform_copies_only_allowed_sources`: `platform/*`, `data/rassed/rules`, `eval`. The bad fixture
      is `COPY data/rassed/clean …`.
    - `test_platform_and_web_declare_healthcheck`
    - `test_dockerignore_is_an_allowlist`: the first rule is `*`; the `!` rules are exactly the expected set;
      `**/.env` and `**/.env.*` come after the last `!`. The bad fixture is a denylist.
    - `test_web_dockerignore_excludes_local_state`
    - `test_web_npmrc_holds_no_token`
    - `test_env_example_has_no_secret_values`: names matching the secret pattern are empty or `change_me`.
      The bad fixture is `LUNAROUTE_API_KEY=x`.
    - `test_env_example_documents_stack_variables_with_compose_defaults`
    - `test_initdb_marker_matches_loader`: imports `app.load_data` constants.
    - `test_shell_files_are_lf_and_parse`: every `scripts/docker/*.sh` and `docker/postgres/initdb/*.sh` has
      no `\r`, starts with a shebang, and passes `bash -n` (`sh -n` for the initdb script).
    - `test_scripts_are_executable_in_git`: `git ls-files -s scripts/docker` mode `100755`.
    - `test_checkout_env_is_stable_distinct_and_safe`: run `scripts/docker/checkout-env.sh` on two `tmp_path`
      folders with the same basename. The values differ, repeat runs on one folder agree, the values match
      `^[a-z0-9-]+$`, and a 100-character basename gives a tag of at most 49 characters.
  - No test may skip, and none needs Docker. R1 (no change under `.github/workflows/`) is a gate in
    Verification, not a test: CI's shallow checkout has no `origin/main` to diff against.
- **Done when:** `cd platform && pytest ops_tests -rs` and the full `pytest -rs` are green.

### U7: Build scripts

- **Module:** `scripts/docker` (new)
- **Depends on:** none
- **Files:** `scripts/docker/lib.sh`, `scripts/docker/checkout-env.sh`, `scripts/docker/check-contexts.sh`,
  `scripts/docker/build-images.sh` (all new, `#!/usr/bin/env bash`, `set -euo pipefail`, LF, and
  `git update-index --chmod=+x` on the three executables)
- **Change:**
  - `lib.sh`, sourced and not executable:
    - `docker_client`: sets `D` to `$DOCKER` if set, else `docker` if `docker version` succeeds, else
      `/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe` if that succeeds. Otherwise it prints
      `UNAVAILABLE: Docker is not running` and exits 4.
    - `pass_env NAME...`: exports each name and, when `D` ends in `.exe`, appends the names to `WSLENV` without
      duplicates.
    - `repo_root`: the root of the checkout that contains the script.
  - `checkout-env.sh [checkout]`: prints the two lines specified in the Approach and nothing else.
  - `check-contexts.sh`: as specified in the Approach. Decoys are created only when absent, tracked, and
    removed in an `EXIT` trap together with any directory the script created. It prints the number of paths
    checked per context and every forbidden path found. Exit 0, 1 or 4.
  - `build-images.sh [--tag TAG]`:
    1. The tag defaults to `$AFI_IMAGE_TAG`, else `dev`, and must match `^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$`.
       `pass_env AFI_IMAGE_TAG`.
    2. Run `check-contexts.sh`.
    3. Run `"$D" compose build --progress plain` from the repo root, logging to a temp file and printing the
       last 40 lines on failure.
    4. Inspect the images as the Approach lists: `"$D" image inspect -f '{{.Config.User}}'`, then
       `"$D" run --rm --entrypoint sh <image> -c '<checks>'` for the paths, then `"$D" history --no-trunc`
       grep. The checks run against `afi-platform:$TAG` and `afi-web:$TAG`, and the history grep also against
       `afi-postgres:$TAG`.
    5. Print `IMAGES BUILT: <ref> <id>` lines.

    Exit 0, 1 or 4.
- **Tests:** static checks in U6. The dispatcher runs `scripts/docker/build-images.sh` on this machine. Its
  "Docker" checks are part of the smoke (U8).
- **Done when:** `bash -n` passes on each file. U6 covers the rest.

### U8: Smoke script

- **Module:** `scripts/docker`
- **Depends on:** U1, U2, U3, U4, U5, U7
- **Files:** `scripts/docker/smoke.sh` (new, executable)
- **Change:** `smoke.sh [--no-build] [--keep]`. Source `lib.sh`.
  - **Setup.**
    - `TAG` is `$AFI_IMAGE_TAG` if set, else `smoke-<slug>` from `checkout-env.sh`.
    - The project is `afi-smoke-<slug>`.
    - Use `AFI_ENV_FILE=.env.example` and `--env-file .env.example`, so the run reproduces a clean machine
      whatever the developer's `.env` holds.
    - All host ports are `0`.
    - `pass_env` every one of these variables.
  - **Steps.** Each prints `PASS <step>` or `FAIL <step>: <reason>`. The trap always tears down unless `--keep`.
    1. Unless `--no-build`, run `build-images.sh --tag "$TAG"`.
    2. `compose up -d --wait --wait-timeout 420`. Then every long-running service is `healthy`, and `migrate`
       exited 0.
    3. In the network, `compose exec -T api python -m app.healthcheck api`, then the same for `voice` and
       `worker`. In `web`, `node -e` fetches: `/api/health` gives 200; `/widget.js` gives 200 with
       content-type `javascript`; `/fr/rassed` and `/fr/dalila` without a session give a 3xx to the sign-in
       page (`redirect: "manual"`), showing both products are served; `/fr/sign-in` gives 200.
    4. `compose port api 8000` and `compose port web 3000` each report a `127.0.0.1:` address.
    5. Read `GET /health/proc_contracts` from inside `api`. Read
       `platform/modules/proc_contracts/service.py` `health()` for where the lot count sits. The count is 0.
    6. `compose run --rm load --json`: source `synthetic` and 21 lots. Run it again: the same counts.
       `/health/proc_contracts` now reports 21 lots.
    7. Refusal: create a second database `afi_not_stack` with `compose exec -T postgres createdb`. Run
       `compose run --rm -e DATABASE_URL=<the stack URL with that database> load`, which exits 2. Then
       `afi_not_stack` has no `proc_contracts` schema.
    8. Logs: `compose logs --no-color` for all services contains no `admin=`, no
       `Randomly generated admin password`, and not the value of `POSTGRES_PASSWORD` in effect (taken from
       `.env.example`).
    9. Tear down: `compose down -v --remove-orphans`, and when it built them, remove `afi-platform:$TAG`,
       `afi-postgres:$TAG` and `afi-web:$TAG`.

    Exit 0 when all steps pass, 1 otherwise, 4 if Docker is unavailable. Never print a URL holding a password:
    build the refusal URL in a variable and do not echo it.
- **Tests:** static checks in U6. The dispatcher runs `scripts/docker/smoke.sh` on this machine. CI runs it
  once the owner applies the workflow change.
- **Done when:** `bash -n` passes. The dispatcher's run of the script passes.

### U9: Documentation

- **Module:** `README.md`, `docs/docker.md`
- **Depends on:** U5, U7, U8 (names and commands final)
- **Files:** `README.md`, `docs/docker.md` (new)
- **Change:**
  - `README.md`: insert one new section `## Pile Docker complète` directly after the `## Démarrage` section,
    which ends before `## Bus d'événements` (`README.md:82`). Edit no other line; other branches edit this
    file. At most 15 lines:
    - `cp .env.example .env`, then `docker compose up --wait`.
    - The URLs: web on 3000, api on 8000.
    - `docker compose run --rm load`.
    - A link to `docs/docker.md`.
  - `docs/docker.md` (French):
    - Services and ports.
    - Variables: `AFI_IMAGE_TAG`, `COMPOSE_PROJECT_NAME` and `checkout-env.sh`, `AFI_BIND_ADDRESS`, the
      `*_HOST_PORT` variables, `AFI_DATA_DIR`, `AFI_ENV_FILE`, `FUSEKI_ADMIN_PASSWORD`.
    - The data rule (what is in the images and why: rules and eval; what is never in them).
    - The load command, with its sources, labels, exit codes and the stack marker, plus the adoption command
      for a volume created before the marker.
    - Fuseki (in the stack, used by no module yet, no host port).
    - The widget placeholder.
    - Dalila's data (#25).
    - Docker Desktop from WSL (`docker.exe`, `WSLENV`, keep the checkout on the Windows drive).
    - The build and smoke scripts.
    - The workflow change for the repository owner, verbatim from this plan.
- **Tests:** none beyond U6's consistency checks. A reviewer reads it.
- **Done when:** the commands written in the doc exist under those names in the code.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3, U4, U5, U7 | No dependency between them. Files are disjoint: `platform/Dockerfile` and `app/healthcheck*`; `app/load_data*`; `web/*`; `docker/postgres/*`; the root compose, `.dockerignore` and `.env.example`; `scripts/docker/{lib,checkout-env,check-contexts,build-images}.sh`. Shared names are fixed by this plan. |
| 2 | U6, U8, U9 | Each needs wave 1's files. Files are disjoint: `platform/ops_tests/*`; `scripts/docker/smoke.sh`; `README.md` and `docs/docker.md`. |

## Test strategy

- **Three points of truth.** This plan states the rules. U6's tests encode them as checkers that are proven
  to fail on a bad fixture. The files are written in other units, by other agents. Behavioural code (U1, U2,
  U3) has tests written against the Approach's rules, boundary values included: the exact marker string, a
  half pair of files, a timeout just past its bound, a degraded 200.
- **CI without Docker** (`cd platform && pytest -rs`, with `AFI_TESTS_FORBID_SKIPS=1`): U1, U2 and U6 tests
  run. U2's integration tests use CI's fresh PostgreSQL through `kernel.testing`. Nothing skips: no test
  depends on AFI's files or on Docker. The web job (`npm test`, `npm run build`) runs U3's tests and proves the
  standalone build.
- **With Docker, on this machine** (the dispatcher):
  1. `scripts/docker/build-images.sh`: contexts checked with decoys, images inspected.
  2. `scripts/docker/smoke.sh`: the clean-machine path, health, both products served, the load command
     (synthetic, idempotent, refusal), and the logs.
  3. `image-tests.sh`, updated as described in the Approach, for the in-image `lint-imports` and `pytest`.
- **Needs AFI's files:** nothing in CI. The `afi_clean` path is exercised with a synthetic set stripped of its
  marker, so it has the same shape. A real load is a manual check on a machine that holds the files:
  `docker compose run --rm load` should print `données AFI (fichiers clean)` and the real counts.
- **Not deterministic or not automatable:** whether a fresh `next build` reaches Google Fonts, and the first
  pull of base images. The smoke reports them as build failures, never as passes.

## Edge cases

- **The stack's database:** a volume created before this change has no marker, so the loader refuses with
  exit 2 and the doc gives the adoption command. A second database inside the stack is refused. A marker
  value differing only in case or whitespace is refused.
- **The data folder:**
  - Absent or empty: synthetic, labelled "simulé".
  - Only one clean file, or only one workbook: exit 3, nothing written.
  - The clean pair plus raw: clean wins.
  - A mounted synthetic set: labelled synthetic.
  - Mounted read-only: the raw path regenerates in a temporary folder and never writes the mount.
- **Running twice:** the same counts and the same rows. Human-recorded steps are reapplied by the importer,
  and its report counts them.
- **A clean machine:** no `.env` at all (`required: false`), or a copy of `.env.example`: superadmin unset and
  providers unset are both supported states. The api reports `degraded` or `ok` with HTTP 200, and its health
  check passes.
- **A developer's `.env`:** a host path in `RASSED_DATA_DIR`, `json` in `RASSED_TENDER_SOURCE`, or
  `localhost` in `DATABASE_URL` is overridden for containers by Compose `environment:`.
- **Health:**
  - Database down after start: api and worker become unhealthy.
  - API down: web becomes unhealthy (503).
  - `pg_isready` during initdb: the TCP check is not fooled.
  - A hung health endpoint: bounded by the timeout in the check and by Compose `timeout`.
- **Two checkouts building at once:** distinct tags and projects through `checkout-env.sh`, one builder per
  image, and the smoke's own tag and project.
- **Ports in use:** loopback-only defaults can be changed with `*_HOST_PORT`; scripts use `0`.
- **Windows:** LF is enforced by `.gitattributes`. The initdb script is copied into the image, never
  bind-mounted. Scripts pass variables through `WSLENV` to `docker.exe`. Compose paths are relative.
- **Fuseki:** the first start with no password prints nothing secret. A password holding `/` would break the
  image's `sed`, so the doc says letters and digits only.

## Project rules

- **Numbers from code:** not touched. The load command reports counts computed by the importer. No model is
  involved.
- **Humans decide:** not touched. No award, approval, signature, notification or payment path changes. The
  load command replaces imported tender rows only and keeps human-recorded steps; this is the existing
  importer behaviour.
- **Data protection:**
  - AFI's files never enter a build context (allowlist, decoy check) or an image (`COPY` allowlist, image
    inspection).
  - They reach a container only through the read-only mount of the one-shot `load` service, and its output
    holds counts only.
  - No secret is in a layer, a build argument, the Compose file, `.env.example`, or the Fuseki log. `web`
    receives no `.env`.
  - No model call is added.
- **Every model call through `inference`:** not touched.
- **No cross-module import:** the two new `app/` files import `kernel` and `modules.proc_importers.contract`
  only. `lint-imports` runs in U1 and U2's gates and in `platform/app/tests/test_architecture.py:10`.
- **Citations:** not touched.
- **Languages:** loader output and docs in French. Code, identifiers and Compose comments in English. The
  widget placeholder comment is in French. No screen text changes.
- **Results from thin data labelled "simulé":** the synthetic load says so.
- **No API key in the repo:** checked by U6 (`.env.example`, Compose, Dockerfiles, `.npmrc`) and by the
  image-history grep.

## Interaction surface

- **CI** (`.github/workflows/tests.yml:21-23`) starts `postgres` and `redis` from this Compose file on the
  default ports. Defaults are kept (`test_ci_defaults_kept`). The loopback bind still serves `localhost`. The
  pinned postgres base and the marker script change no test: temporary databases are created by tests and
  carry no marker unless a test sets it. The web job's `npm run build` now produces standalone output.
- **`image-tests.sh`** (outside the repository): it should take the per-checkout tag and project, `WSLENV`,
  and port `0`, as described in the Approach. It gains `web`, `voice` and `fuseki` in `up`. Its in-image
  `pytest` gains U1 and U2 tests, which run against the stack's database through `kernel.testing`, and does
  not see `ops_tests`.
- **`rassed import-afi` inside the api container** no longer finds files, because the api mounts nothing. The
  documented path is `docker compose run --rm load`. Running `rassed import-afi` on the host is unchanged.
- **The rule catalogue in the stack** now comes from the image. A developer editing
  `data/rassed/rules/*.yaml` must rebuild (`docker compose up --build`) to see the change in Compose. Host-run
  `uvicorn` is unchanged. The doc says so.
- **`web/next.config.ts`:** `output: "standalone"` makes `next start` print a warning (web's README uses
  `npm run dev`; unchanged). Other branches touching `web/` (insights #14) may edit `next.config.ts`; the change
  is one line.
- **Files of open work this plan does not touch:**
  - `platform/modules/retrieval` (#107, merged).
  - `platform/modules/language` and the inference registry (#108).
  - `platform/modules/inference`, `platform/kernel/config.py` and the guards tests (#109).
  - `app/api.py` and `app/worker.py` (likely touched by the agent skeleton #12).
  - `modules/insights` (#14).

  `README.md` gets one new section only.
- **Schema:** no table or migration. The marker is a database-level setting, written once by the stack image's
  initdb.
- **Roles:** `/health*` stay public (`platform/app/access.py:36-38`). The web `/api/health` and `/widget.js` are
  outside the proxy matcher (`web/proxy.ts:19`), so they need no session and reveal nothing beyond up or down.
- **Events and jobs:** the worker's beat schedule file moves to `/tmp`. The daily alert job is unchanged.
- **Screens:** none change.

## Risks and open questions

No `BLOCKING` question.

- **Repository visibility (for the decision-maker, outside this issue):**
  - `gh repo view` reports the repository as **PRIVATE**, while this brief says public. This plan applies the
    public rules either way.
  - `data/dalila/afi.sql`, AFI's database dump, is tracked in git (commit `8976c2e`). `data/dalila/README.md`
    says it must leave the repository and its history before the repository goes public.
  - This plan keeps it out of every build context (allowlist, plus a decoy check that also catches the tracked
    file).
- **Fuseki image:**
  - Apache publishes no official image. `secoresearch/fuseki:5.2.0` (Jena 5.2.0, built 2024-11) is a
    third-party image, verified to exist and to answer `/$/ping`, and pinned by index digest. The verified
    entrypoint prints a generated password when none is given; the Compose wrapper prevents that, and the
    smoke checks it.
  - Confirm the choice of publisher before production use.
- **Web build needs the network:** npm and Google Fonts (`web/app/[locale]/layout.tsx:4`). Run time does not.
  Follow-up: self-host the two fonts, so the build works offline.
- **Platform image not byte-reproducible:**
  - Python dependencies are ranges and `postgresql-16-pgvector` comes from apt, unpinned. Base images are
    pinned by digest.
  - Follow-up: a lock file for `platform/`, which is a team decision since it touches every module's
    dependency changes.
- **Widget:** the placeholder is at `/widget.js`. The widget's own build and the line in `web/Dockerfile` that
  copies its bundle belong to the widget's work.
- **Dalila data:** no loader exists. That is #25 (open). Per R3 the one command loads Rassed's tender tracking
  and annual plan, and the doc says Dalila's import arrives with #25.
- **Loopback ports from WSL:** published ports bind to `127.0.0.1` on the Windows host. Whether WSL reaches
  them depends on the WSL networking mode. The smoke checks health and pages from inside the Compose network,
  so it does not depend on that. `AFI_BIND_ADDRESS=0.0.0.0` is the documented escape.
- **Compose `up --wait` with a one-shot service:** on this machine's Compose v5.0.2 it reached healthy with no
  error, but the exit code was not captured. The smoke asserts the exit code. If a CI runner's older Compose
  fails `--wait` on `migrate` exiting 0, the smoke falls back to polling `compose ps` until every long-running
  service is healthy and `migrate` exited 0, bounded at 420 s.

## Verification

1. Gates:
   - From `platform/`: `lint-imports` and `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`.
   - From `web/`: `npm run typecheck`, `npm test` and `npm run build`.
   - `git diff --name-only origin/main...HEAD -- .github/workflows` is empty.
2. With Docker (the dispatcher):
   - `scripts/docker/build-images.sh`
   - `scripts/docker/smoke.sh`
   - `image-tests.sh`, updated.
3. A manual clean-machine run, in a fresh clone on the Windows drive:
   - `cp .env.example .env`, then `docker compose up --wait`.
   - Open `http://localhost:3000`; the sign-in page shows.
   - `docker compose run --rm load` prints `jeu synthétique (simulé)` and 21 lots.
   - Run the load again; the same counts.
   - `docker compose down -v`.
4. Signs of a regression after merge:
   - CI's `postgres`/`redis` start fails.
   - A service stays `starting`.
   - `docker compose run --rm load` exits 2 on a fresh stack: the marker script did not run.
   - A context listing shows `data/`.

## Out of scope

- The mobile app (R7).
- Pushing images to a registry, and Railway deployment files.
- Editing `.github/workflows/` (R1: the owner applies the change written above).
- The widget's code. Dalila's import (#25). Any module's use of Fuseki.
- Self-hosting the web fonts, and a Python lock file (follow-ups).
- Changing the api's `/health` semantics. Readiness lives in `app/healthcheck.py`, leaving `app/api.py` to
  other branches.

## Design review

To be filled in after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).
