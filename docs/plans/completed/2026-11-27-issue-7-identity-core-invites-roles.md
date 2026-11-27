# Identity core: seeded super admin, invites, roles, protected routes

- **Issue:** #7 (kata `hscj`)
- **Status:** Completed
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/identity`, `platform/modules/proc_contracts` (HTTP adapter only), `platform/app` (entry point), `platform/kernel/tests` (one inventory line), `platform/pyproject.toml`, `.env.example`, `README.md`
- **Plan item:** S1-06 (phase 1, wave 1)
- **Base:** `origin/main` at `141f033` for waves 1 to 3. **Waves 4 to 6 are stacked on #8:** before
  wave 4 the branch is rebased onto `issue-8-audit-module-append-only` once #8's units are built
  there, and the pull request merges after #8's (merge order ruled by the project owner, kata `hscj`).
  #8's plan read for this amendment: `AFI-wt/issue-8-audit-module-append-only`,
  `docs/plans/2026-11-27-issue-8-audit-module-append-only.md` at `f7945b5`, cited below as "#8 plan".
- **Branch / worktree:** `issue-7-identity-core-invites-roles`, `AFI-wt/issue-7-identity-core-invites-roles`
- **Date:** 2026-11-27

## Context

The platform API answers every route to anyone today. The identity module has a typed contract and a
stub service, so no route can know who is calling or check a role. Issue #7 (plan item S1-06) builds
the core: a super administrator created on first launch from the environment, single-use invitation
links, argon2 password hashes, cookie sessions, the role list, and a role check on every business
route.

**Done when** (issue text): no business route answers without a session, and a role without access
gets a refusal.

Boundaries set by the team, kept here on purpose: authenticator codes, lockout, password reset, the
sign-in log and invitation e-mails are a separate issue (kata `f9s1`); the Next.js sign-in screen and
web shell are kata `hbk1`; writing audit records is #8. Nothing in the Done-when needs any of them:
the invitation link is returned to the super admin, who hands it over by hand.

**Scope ruling (project owner, kata `hscj`, after the first draft):** #7 lands after #8. #7 owns the
switch from body-supplied names to the session user: `recorded_by` on `POST /lots/{lot_id}/events`
and `by` on `POST /alerts/{alert_id}/acknowledge` are client free text today (bug #70), and the session
user must then feed the audit actor that #8 writes. Stored alerts (#47) carry only an audience list of
role names; real recipients depend on this issue's users (recorded under Out of scope: no recipient
resolution is asked of #7).

**What waits for #8.** The identity module itself (accounts, invitations, sessions, passwords, the
seed function, its HTTP router) touches no file of #8 and is built first, on `origin/main`. The
Done-when needs the guard wired into `app/api.py`, which #8's U5 also edits, so **route protection
(the Done-when) lands in wave 5, after the rebase onto #8**; the SQL migration (whose
inventory line shares `kernel/tests/test_migrations_all.py` with #8's U4) and the settings
documentation (`.env.example`, `README.md`, both edited by #8) land in wave 4. The session-actor
switch is wave 6.

The repository is public. The super admin's e-mail and password come from `.env` only.

## Current state

All paths relative to `platform/`, read on the worktree of fresh `origin/main` (`141f033`).

- `modules/identity/contract.py:17-22`: `Role` is a `Literal` of ten roles (`super_admin`,
  `dalila_admin`, `afi_agent`, `procurement_officer`, `committee_secretariat`, `evaluation_member`,
  `technical`, `finance`, `director_general`, `legal_admin`); `ROLES`, and
  `BUSINESS_ROLES = frozenset(ROLES) - {"super_admin"}` at `:22`. The role list asked for by the issue
  already exists and is tested (`modules/identity/tests/test_contract.py`, `test_roles_are_the_architecture_roles`).
- `modules/identity/contract.py:25-30`: `_check_roles` rejects duplicates and `super_admin` combined
  with any other role; used by `User` (`:33`) and `Invitation` (`:46`).
- `modules/identity/contract.py:1-4`: "Staff accounts are created by invitation only ... The super
  admin manages accounts only and sees no business data."
- `modules/identity/contract.py:13`: `PLANNED = ['authenticate', 'authenticate_api_key', 'get_user',
  'has_role', 'invite', 'accept_invitation']`; `:67-100` thin wrappers that lazily import `service`.
  `User` has no password hash; `invite()` returns an `Invitation` with no token (`:46-57`, `:91-94`).
- `modules/identity/service.py`: every function raises `NotImplementedError` via `_planned`.
- `modules/identity/migrations/identity_0001_schema.py:13-14`: creates the schema only; its docstring
  says tables arrive as `identity_0002` and later.
- `modules/identity/tests/test_contract.py:27-31` asserts `status == "stub"` and `:34-38` asserts
  every PLANNED function raises `NotImplementedError`; both break once the service exists.
- `app/api.py:29`: `app = FastAPI(...)` with no `dependencies`; `:31-33` include the
  `proc_contracts`, `proc_or` and `proc_rules` routers with no dependency; `:47-49` `/health/{module}`,
  `:52` `/health`, `:60` `/` are registered directly on `app`; `:23-26` the lifespan only opens the
  event bus (`connected("api", consume=True)`).
- Business routes today (no auth on any; grep for `Depends|Cookie|Header(|add_middleware` finds nothing):
  - `modules/proc_contracts/adapters/http.py`: `GET /tenders` (`:16`), `GET /alerts` (`:22`),
    `GET /tenders/{n}/alerts` (`:30`), `POST /lots/{lot_id}/events` (`:44`, writes),
    `GET /lots/{lot_id}/events` (`:55`), `GET /alerts/stored` (`:61`),
    `GET /alerts/{alert_id}/history` (`:68`), `POST /alerts/{alert_id}/acknowledge` (`:81`, writes).
    `recorded_by` and `by` are free-text body fields.
  - `modules/proc_or/adapters/http.py`: `GET /tenders/{n}/risk` (`:14`), `POST /or/schedule` (`:23`,
    compute only), `POST /or/what-if` (`:29`, compute only), `GET /or/backtest` (`:34`),
    `GET /tenders/{n}/save` (`:45`), `GET /or/save` (`:55`).
  - `modules/proc_rules/adapters/http.py:7` router prefix `/rules`; `GET /rules/penalty` (`:10`).
  - `app/voice.py:24`: a separate app with `GET /health` only.
- `modules/proc_contracts/adapters/http.py:35-41`: `StepIn(step, on, recorded_by: str, confirmed,
  correction, note)`; `:44-48` `post_event` passes `**body.model_dump()` into `LifecycleEvent`, so the
  actor is whatever the client wrote. `:76-78` `AcknowledgeIn(by: str, note)`; `:84-85` refuses a
  blank `by` with 422; `:87` `acknowledge_alert(alert_id, body.by, body.note)`. Neither body model
  forbids unknown fields.
- Callers that send those fields today: `app/tests/test_api.py:113` (`"recorded_by"`),
  `app/tests/test_api_stored_alerts.py:38,42,48,50` (`"by"`; `:41` asserts the stored `by`). The CLI
  (`app/cli.py:91`, `recorded_by=args.by`) calls the contract directly, not HTTP.
- #8 (not built; plan only) and the actor: the audit entry for a recorded step takes
  `actor = rec.recorded_by`, `actor_kind = user` (#8 plan `:359`) and
  `Validation(by=rec.recorded_by, ...)` (`:365`); for an alert history row `actor = row.by`, `user`,
  or `system` when `by` is null (`:319`). `modules.audit.contract.list_events(target=None, *,
  module=None, ...)` reads entries (#8 plan `:71`, `:176`); `record` refuses `details` holding
  personal data (`:194-195`, rule 5). #8 keeps `proc_contracts/adapters/http.py` unchanged (#8 plan
  `:789-791`: "The routes `http.py:44-48,76-88` ... keep their signatures"); it edits
  `proc_contracts/service.py` and `contract.py` (#8 U6, `:626-635`).
- #8's file list that overlaps this plan: `app/api.py` (#8 U5 `:597`, `:607`, mounts
  `GET /audit/events` and `GET /audit/events/{event_id}`), `kernel/tests/test_migrations_all.py`
  (#8 U4 `:546-551`), `README.md` (#8 U4), `.env.example` (#8 U2 `:469`), root `conftest.py`
  (#8 U3 `:492`), `app/cli.py` (#8 U5), and a new `app/tests/test_api_audit.py` (#8 U5) that calls the
  audit routes with an anonymous `TestClient(app)` (`:612`).
- `modules/proc_contracts/service.py:228-229`: alert audiences use the role strings
  `procurement_officer` and `director_general`; nothing filters alerts by caller.
- Persistence prior art: `kernel/db.py:8` `get_engine()` (sync SQLAlchemy Core, psycopg 3);
  `modules/proc_contracts/service.py:28` `repository()` chooses an adapter, tests monkeypatch it
  (`app/tests/test_api_stored_alerts.py:24`); `modules/proc_contracts/adapters/sql.py:13`
  `MetaData(schema=SCHEMA)`, `:117` `_migrated()` maps `UndefinedTable` to `SchemaNotMigrated`,
  `:128` `SqlRepository(engine=None)`; migration style in
  `modules/proc_contracts/migrations/proc_contracts_0002_alerts.py` (index names
  `ix_<schema>_<table>_<col>`, `DateTime(timezone=True)`, `schema=SCHEMA` on every call).
- Migrations: `kernel/migrations/__init__.py:36` discovers owners by path (identity already
  qualifies), one linear history per owner, version table in the owner's schema. They run from the
  compose `migrate` service before `api` and `worker` start; not on app startup.
- `kernel/tests/test_migrations_all.py:32-38`: `EXPECTED_RELATIONS` is an exact per-schema inventory
  of tables and views; a migration that adds a table adds it there in the same change.
- Settings: `kernel/config.py:20` `REPO_ROOT`; `:43-44` `RassedSettings` uses
  `SettingsConfigDict(env_prefix="RASSED_", env_file=REPO_ROOT / ".env", extra="ignore")`;
  `.env.example` and the README settings table (`README.md:232` area) list every variable.
- `pyproject.toml:11-27`: no `argon2-cffi`, `itsdangerous` or `python-multipart`.
- Import rules (`pyproject.toml:53-80`): modules talk only through `modules.*.contract`; `kernel`
  imports no module and no `app`; modules never import `app`. `app/` may import any module
  (`app/api.py:11-13` already imports adapters). `app/tests/test_architecture.py:10-14` runs
  `lint-imports` from pytest.
- Tests: `app/tests/test_api.py:9`, `test_api_or_v2.py:11`, `test_api_stored_alerts.py:24` use an
  anonymous `TestClient(app)` on the full app; `test_entry_point_events.py:75,84,120` enter the
  lifespan; `test_api.py:24` `test_health_ok_with_synthetic_data` requires `/health` not degraded.
  CI (`.github/workflows/tests.yml`) runs Postgres and Redis and sets `AFI_TESTS_FORBID_SKIPS=1`, so
  integration tests really run there.

**What does not exist**

- No identity tables, no repository, no adapters directory under `modules/identity`.
- No login, logout, `me`, invitation or user route; no cookie handling; no password hashing.
- No first-launch step anywhere; no identity setting, no secret setting (`SecretStr` unused).
- No FastAPI dependency, middleware or route policy; no permission matrix (the issue-2 plan defers
  it to this issue, `docs/plans/2026-11-27-issue-2-shared-module-contracts.md:502`).
- No authenticated test client, no test that walks `app.routes`.
- `authenticate_api_key` (integrators) is a stub and stays one: not in this issue's scope.

## Approach

**Shape.** Identity owns accounts, invitations, sessions and the password rules, behind its contract
and a `Repository` protocol with two adapters (memory for unit tests, SQL for production), copying the
`proc_contracts` layering. The HTTP side has two parts: identity's own router (login, logout, me,
accept an invitation, create an invitation) in `modules/identity/adapters/http.py`, and a single
global guard in `app/access.py` that reads one declarative permission table. The guard sits in `app/`
because `kernel` may not import modules and because the policy is an entry-point decision; the
business modules' routers are not edited for protection. The only business router edit is the
session-actor switch on the two `proc_contracts` write routes (U6, below).

**The guard.** `app/api.py` attaches `Depends(enforce_access)` both on the app
(`FastAPI(dependencies=...)`, which covers the health routes registered on `app`) and on every
`include_router` call, so it runs on every route whatever the FastAPI version does with app-level
dependencies on included routers; a per-request flag makes the second run a no-op. The guard reads
the matched route from `request.scope["route"]` and looks up `(request.method, route.path)` in
`POLICY`. Each entry is `PUBLIC`, `ANY_SESSION`, or a `frozenset[Role]`. A route missing from
`POLICY`, or a request whose matched route cannot be read, is refused to everyone (401 without a
session, 403 with one). The supplied FastAPI keeps included routers as wrapper entries in
`app.routes` (audit finding), so the route inventory behind R1 is a recursive walk (`api_routes`),
checked against a literal list of the expected business routes. **Validation errors are redacted**:
the app's `RequestValidationError` handler returns only `loc`, `type` and `msg` for each error, never
the submitted value, because FastAPI's default handler echoes it (a password, a token, or the whole
raw body when it is not JSON). Non-API routes FastAPI adds itself (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`,
`/redoc`) stay public: they expose the schema, never data.

**Sessions.** Login checks the password, creates a random token (`secrets.token_urlsafe(32)`), stores
only its SHA-256, and sets cookie `afi_session` with `HttpOnly`, `SameSite=Lax`, `Path=/`,
`Max-Age` = session TTL, and `Secure` unless `IDENTITY_COOKIE_SECURE=false`. The token never appears
in a response body. Sessions have an absolute lifetime (`IDENTITY_SESSION_TTL_HOURS`, default 12);
logout deletes the row and clears the cookie. Cross-site writes are blocked by `SameSite=Lax` plus
JSON-only bodies (no form parsing, no CORS middleware); a token header is not added.

**Invitations.** Only an active `super_admin` may invite, checked by the guard and again in the
service. An invitation carries one or more roles from `BUSINESS_ROLES` (a super admin is never
invited), a normalised e-mail with no existing account, and an expiry (`IDENTITY_INVITE_TTL_HOURS`,
default 72). Its token is random, stored as SHA-256, returned once with a link
`f"{IDENTITY_INVITE_URL}#{token}"` (fragment, so it does not reach server logs or `Referer`).
Accepting marks the invitation used and creates the user in one transaction.

**First launch.** The API lifespan calls `identity.contract.ensure_super_admin()` before opening the
bus. With `IDENTITY_SUPERADMIN_EMAIL` and `IDENTITY_SUPERADMIN_PASSWORD` both empty it logs a warning
and returns `"not_configured"` without touching the database (the app starts; nobody can sign in).
With both set, under a lock, it creates the super admin if no `super_admin` account exists
(`"created"`) and otherwise does nothing (`"exists"`), so changing `.env` later never resets a
password. Only one of the two set, an e-mail held by a non-super-admin account, or a password that
fails the policy raises `SeedRefused` and the API refuses to start; the message never contains the
password.

**Rejected alternatives.** Signed stateless cookies (`itsdangerous`): no server-side logout or
revocation, and a new dependency. Per-router dependencies in each business module: the policy would be
spread across modules owned by other people, and a new router would be public by default; the global
guard is fail-closed. Seeding in a migration: migrations are frozen history and should not read
secrets.

**Session actor (wave 6, stacked on #8).** On the two write routes the actor is the signed-in user,
never the request body:

- `StepIn` loses `recorded_by`; `AcknowledgeIn` loses `by`. Both models get
  `model_config = ConfigDict(extra="forbid")`, so a body that still names an actor (`recorded_by`,
  `by`, or any unknown field) is **refused with 422 and nothing is written**. Rejecting rather than
  silently ignoring makes an old client fail loudly instead of believing its name was recorded.
- The routes take `user: User = Depends(identity.current_user)` (identity contract; it reuses the
  user the global guard already resolved, and answers 401 itself if ever mounted without the guard).
  `post_event` builds `LifecycleEvent(lot_id=..., recorded_by=user.id, **body.model_dump())`;
  `post_acknowledge` calls `acknowledge_alert(alert_id, user.id, body.note)`. The blank-`by` check
  (`http.py:84-85`) is removed: a session user id is never blank.
- **The actor value is the user's stable id** (`User.id`, 32 hex characters), not the display name or
  the e-mail: #8's audit table is append-only and can never be edited (#8 plan rule on UPDATE/DELETE
  refusal), so a personal name written there could never be corrected or erased; the id resolves to
  the person through identity. `AlertHistoryEntry.by` and `RecordedEvent.recorded_by` therefore hold
  the id from now on; screens resolve it (kata `hbk1`).
- **How it feeds the audit actor.** No proc_contracts service or contract change is needed: #8's
  writers already take `actor = rec.recorded_by` / `actor_kind = user` for a step and
  `actor = row.by` for an acknowledgement (#8 plan `:359`, `:319`), and the validation of a step
  `Validation(by=rec.recorded_by, ...)` (`:365`). Passing `user.id` at the HTTP boundary makes the
  audit actor, the validation's `by` and the stored history agree. This plan assumes those three
  #8 mappings and `modules.audit.contract.list_events(target=None, *, module=None, limit=100)`
  (#8 plan `:71-72`) exactly as written; if #8 is built differently, wave 4 stops and reports.
- The CLI (`app/cli.py:62-70,88-97`) keeps `--by`: it is a local operator command with no session,
  and #8 edits that file. Recorded under Out of scope.

### Rules (each has a test that fails if it is broken)

| # | Rule | Test |
| --- | --- | --- |
| R1 | Every `APIRoute` of `app.api:app`, found by walking included routers recursively, has exactly one `POLICY` entry, and every `POLICY` entry matches a route. | `app/tests/test_access.py::test_policy_covers_every_route_exactly` |
| R2 | A route absent from `POLICY` is refused: 401 without a session, 403 with any role. | `test_access.py::test_unlisted_route_is_refused` |
| R3 | Every non-`PUBLIC` route answers 401 without a session, with an expired session, with a logged-out session, and with a forged cookie. | `test_access.py::test_business_routes_refuse_without_session` (parametrised over every route) |
| R4 | `super_admin` gets 403 on every business route. | `test_access.py::test_super_admin_sees_no_business_data` |
| R5 | A role outside a route's set gets 403; a role inside it gets neither 401 nor 403. | `test_access.py::test_matrix_refuses_and_allows` (parametrised over every (route, role)) |
| R6 | An invitation is accepted at most once, also under concurrent attempts. | `modules/identity/tests/repository_contract.py::test_invitation_is_single_use`, `test_sql_repository.py::test_concurrent_acceptance_creates_one_user` |
| R7 | Invitations and sessions are valid strictly before `expires_at`, refused at and after it. | `test_service.py::test_invitation_expiry_boundary`, `test_service.py::test_session_expiry_boundary` |
| R8 | No raw invitation or session token and no plain password is ever stored; passwords are stored as argon2id. | `repository_contract.py::test_only_hashes_are_stored`, `test_service.py::test_password_is_stored_as_argon2id` |
| R9 | The seed is idempotent and creates at most one super admin, also when two API processes start together. | `test_service.py::test_seed_is_idempotent`, `test_sql_repository.py::test_concurrent_seed_creates_one_super_admin` |
| R10 | Login gives the same refusal for an unknown e-mail, a wrong password and an inactive account, and runs one argon2 verification in each case. | `test_service.py::test_login_refusal_does_not_reveal_accounts` |
| R11 | Passwords and tokens never appear in logs or error messages, including request-validation errors (no error item carries `input`; a non-JSON body is never echoed). | `test_service.py::test_secrets_never_logged`, `test_http.py::test_errors_do_not_echo_secrets`, `test_access.py::test_validation_errors_are_redacted_on_the_app` |
| R12 | The session cookie is `HttpOnly`, `SameSite=Lax`, `Secure` by default, `Path=/`, `Max-Age` = TTL, and the token is not in the body. | `test_http.py::test_login_sets_a_safe_cookie` |
| R13 | On `POST /lots/{lot_id}/events` and `POST /alerts/{alert_id}/acknowledge` the stored actor (`recorded_by`, history `by`) is the session user's id, whoever the request claims to be. | `app/tests/test_session_actor.py::test_step_actor_is_the_session_user`, `::test_acknowledge_actor_is_the_session_user` |
| R14 | A body naming an actor (`recorded_by`, `by`) or carrying any unknown field on those two routes is refused with 422 and changes nothing (no event, no history row, no audit entry). | `test_session_actor.py::test_body_actor_is_refused` (parametrised over both routes and both field names, plus an unknown field) |
| R15 | The audit entry #8 writes for those two actions has `actor` = the session user's id and `actor_kind = "user"`; a step's `validation.by` is the same id; no display name or e-mail appears anywhere in the entry. | `test_session_actor.py::test_audit_actor_is_the_session_user` |

### Permission matrix (the default this plan ships)

The team has not written a matrix; this is a least-privilege default in one table (`app/access.py`),
recorded as a non-blocking question below. Groups:

- `READ_TENDERS` = `procurement_officer`, `committee_secretariat`, `evaluation_member`, `technical`,
  `finance`, `director_general`.
- `PLANNING` = `procurement_officer`, `committee_secretariat`, `director_general`.

| Route | Access |
| --- | --- |
| `GET /`, `GET /health`, `GET /health/{module}` (13 routes) | `PUBLIC` (no business data; the compose health checks need them) |
| `POST /auth/login`, `POST /auth/invitations/accept` | `PUBLIC` |
| `GET /auth/me`, `POST /auth/logout` | `ANY_SESSION` (every role, including `super_admin`) |
| `POST /admin/invitations` | `{super_admin}` |
| `GET /tenders`, `GET /alerts`, `GET /tenders/{n}/alerts`, `GET /alerts/stored`, `GET /alerts/{alert_id}/history`, `GET /lots/{lot_id}/events` | `READ_TENDERS` |
| `POST /lots/{lot_id}/events` | `{procurement_officer, committee_secretariat}` |
| `POST /alerts/{alert_id}/acknowledge` | `{procurement_officer, director_general}` |
| `GET /tenders/{n}/risk`, `POST /or/schedule`, `POST /or/what-if`, `GET /or/backtest`, `GET /tenders/{n}/save`, `GET /or/save` | `PLANNING` |
| `GET /rules/penalty` | `READ_TENDERS` plus `legal_admin` |
| `GET /audit/events`, `GET /audit/events/{event_id}` (added by #8; present after the rebase) | `{director_general}` |

`super_admin`, `dalila_admin` and `afi_agent` reach no Rassed route. `procurement_officer` reaches
every business route, which is what the existing API tests use.

### Contract after this issue (`modules/identity/contract.py`)

Kept unchanged: `SCHEMA`, `Role`, `ROLES`, `BUSINESS_ROLES`, `_check_roles`, `User`, `Invitation`,
`ApiClient`, `authenticate_api_key` (still a stub), `get_user`, `has_role`.

Added or changed (all functions keep the lazy `from modules.identity import service` pattern; every
`now` is keyword-only, `AwareDatetime | None`, default `datetime.now(UTC)` inside the service):

```python
MIN_PASSWORD_LENGTH = 12          # inclusive, counted in characters
MAX_PASSWORD_LENGTH = 256         # inclusive
MAX_EMAIL_LENGTH = 254
MAX_DISPLAY_NAME_LENGTH = 120
SESSION_COOKIE = "afi_session"
PLANNED = ["authenticate_api_key"]

class IdentityError(Exception): ...          # base; messages are French, never contain secrets
class NotAuthenticated(IdentityError): ...   # bad credentials, unknown/expired/revoked session, inactive user
class NotAllowed(IdentityError): ...         # authenticated but the role does not permit it
class InvitationRejected(IdentityError): ... # unknown, used or expired invitation token
class InvalidInput(IdentityError): ...       # e-mail, display name, roles, password policy
class AccountConflict(IdentityError): ...    # the e-mail already has an account
class SeedRefused(IdentityError): ...        # bad super-admin configuration at startup

class SessionGrant(BaseModel):   token: str; user: User; expires_at: AwareDatetime
class IssuedInvitation(BaseModel): invitation: Invitation; token: str; link: str
SeedOutcome = Literal["created", "exists", "not_configured"]

def login(email: str, password: str, *, now=None) -> SessionGrant
def authenticate(token: str, *, now=None) -> User            # raises NotAuthenticated
def logout(token: str) -> None                               # idempotent, never raises for an unknown token
def invite(email: str, roles: list[Role], invited_by: str, *, now=None) -> IssuedInvitation
def accept_invitation(token: str, display_name: str, password: str, *, now=None) -> User
def ensure_super_admin(*, now=None) -> SeedOutcome
def has_any_role(user: User, roles: frozenset[Role]) -> bool  # active and roles intersect
def current_user(request: Request) -> User   # FastAPI dependency for other modules' routers:
                                             # delegates lazily to adapters.http.require_user (401 if none)
def health() -> ModuleHealth
```

`has_role(user, role)` returns `user.active and role in user.roles`. `health()` returns
`status="ok"`, `db_schema="identity"`, `details={"super_admin_configured": bool, "planned":
PLANNED}` and does not probe the database (a probe would turn `/health` degraded in every test run
without Postgres; the database check belongs to `proc_contracts`' health and the compose health
check).

Normalisation and validation (service, raising `InvalidInput`): e-mail is `strip().lower()`, at most
254 characters, matches `^[^@\s]+@[^@\s]+\.[^@\s]+$`; display name is stripped, 1 to 120 characters;
password length 12 to 256 characters inclusive and not only whitespace, never stripped; invitation
roles non-empty, no duplicates, all in `BUSINESS_ROLES`.

## Work units

Paths relative to the repository root. Every unit's tests run with
`cd platform && pytest <paths> -rs` and `lint-imports`. No unit installs anything or starts a
service; the test environment is provided by the dispatching session.

**Gates.** Each unit's done-when runs only that unit's own tests. `lint-imports` and the whole
suite (`AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with Postgres and Redis up) are the dispatching
session's gate after every wave, so no unit's gate depends on a sibling in the same wave.

**Two groups.** U1, U2 and U4 touch no file in #8's list and are built now on `origin/main`.
U3, U5, U6, U7 and U8 are **held until #8's branch is built; rebase onto it first**: before wave 4 the
dispatching session rebases `issue-7-identity-core-invites-roles` onto
`issue-8-audit-module-append-only` (after #8's waves are committed there), runs `lint-imports` and
`pytest -rs`, and only then dispatches wave 4. If #8's built code differs from the #8 plan facts cited
in "Current state" (the audit routes, the actor mappings, `list_events`), wave 4 stops and reports.

**Skip gate.** CI starts PostgreSQL and Redis and sets `AFI_TESTS_FORBID_SKIPS=1`
(`.github/workflows/tests.yml`, `kernel/pytest_skip_gate.py`): any skip whose test lacks the
`afi_data` marker fails the run. No test in this plan needs AFI data, so none carries `afi_data` and
none may skip in CI. The only skip allowed is the database one in U3, written exactly as
`modules/proc_contracts/tests/test_stored_alerts_sql.py` writes it; in CI it never fires (the
database is up), and if it did the gate would fail the run, which is the intended signal. No test
skips on a missing library: `argon2-cffi` is a declared dependency.

### U1: Identity contract, settings, repository protocol, shared repository tests

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `platform/modules/identity/contract.py`, `platform/modules/identity/settings.py` (new),
  `platform/modules/identity/repository.py` (new), `platform/modules/identity/adapters/__init__.py`
  (new, empty), `platform/modules/identity/tests/test_contract.py`,
  `platform/modules/identity/tests/repository_contract.py` (new), `platform/pyproject.toml`.
  (`.env.example` and `README.md` are in U8: #8 edits both.)
- **Change:**
  - `contract.py`: everything under "Contract after this issue". Update the module docstring (no
    longer a stub; API keys still planned). `health()` is implemented in `contract.py` itself from
    `settings.py` (no service call). `current_user(request: Request) -> User` (with
    `from fastapi import Request`) lazily imports `modules.identity.adapters.http.require_user` and
    returns `require_user(request)`; that module arrives in U4, and nothing calls `current_user`
    before then.
  - `settings.py`: `IdentitySettings(BaseSettings)` with
    `SettingsConfigDict(env_prefix="IDENTITY_", env_file=REPO_ROOT / ".env", extra="ignore")`
    (`from kernel.config import REPO_ROOT`). Fields: `superadmin_email: str = ""`,
    `superadmin_password: SecretStr = SecretStr("")`, `superadmin_name: str = "Super administrateur"`,
    `session_ttl_hours: int = Field(12, ge=1, le=168)`, `invite_ttl_hours: int = Field(72, ge=1, le=720)`,
    `cookie_secure: bool = True`, `invite_url: str = "http://localhost:3000/invitation"`.
    `@lru_cache get_identity_settings()`. A property `superadmin_configured` is true when both e-mail
    and password are non-empty after `strip()`.
  - `repository.py`: records and the protocol the service uses.
    `UserRecord(user: User, password_hash: str, created_at: AwareDatetime)`,
    `InvitationRecord(invitation: Invitation, token_hash: str, created_at: AwareDatetime)`,
    `SessionRecord(token_hash: str, user_id: str, created_at: AwareDatetime, expires_at: AwareDatetime)`.
    `class Repository(Protocol)`: `get_user(user_id) -> UserRecord | None`;
    `find_user_by_email(email) -> UserRecord | None`; `add_user(record) -> None` (raises
    `AccountConflict` on a taken e-mail); `update_password_hash(user_id, password_hash) -> None`;
    `seed_super_admin(record) -> bool` (atomically: `False` if any user holds `super_admin`;
    `AccountConflict` if the e-mail is held; else insert and `True`); `add_invitation(record) -> None`;
    `redeem_invitation(token_hash, *, now, user_id, display_name, password_hash) -> User` (one
    transaction: mark used only if `used_at` is null and `now < expires_at`, else
    `InvitationRejected`; then insert the user with the invitation's e-mail and roles; on a taken
    e-mail raise `AccountConflict` and leave the invitation unused); `add_session(record) -> None`;
    `get_session(token_hash) -> SessionRecord | None`; `delete_session(token_hash) -> None`;
    `delete_expired_sessions(now) -> int`.
  - `tests/repository_contract.py`: a class `RepositoryContract` (not collected by itself) whose
    methods test the protocol through a `repo` fixture that subclasses provide: add/find/get, e-mail
    uniqueness, `test_invitation_is_single_use`, a failed redemption on a taken e-mail leaves the
    invitation usable for nothing else and unused, expiry at exactly `expires_at` refused and one
    microsecond before accepted, seed returns `True` then `False`, seed `AccountConflict`,
    session add/get/delete, `delete_expired_sessions` boundary, `test_only_hashes_are_stored` (records
    read back never contain the raw token used to derive the hash).
  - `tests/test_contract.py`: keep the role and model tests; replace `test_health_reports_stub` with a
    test of the new health; restrict the `NotImplementedError` test to `authenticate_api_key`; add
    tests for `SessionGrant`, `IssuedInvitation`, the constants, and `IdentitySettings` bounds
    (`session_ttl_hours` 0 and 169 rejected, 1 and 168 accepted; `superadmin_configured` false when
    only one of the two is set).
  - `pyproject.toml`: add `"argon2-cffi>=23.1"` to `dependencies`. Nothing else. (#8 does not list
    this file.)
- **Tests:** `modules/identity/tests/test_contract.py` (all green at the end of the wave).
- **Done when:** `pytest modules/identity/tests/test_contract.py -rs` green.

### U2: Service, passwords, memory adapter

- **Module:** `platform/modules/identity`
- **Depends on:** U1
- **Files:** `platform/modules/identity/service.py`, `platform/modules/identity/passwords.py` (new),
  `platform/modules/identity/adapters/memory.py` (new),
  `platform/modules/identity/tests/test_service.py` (new),
  `platform/modules/identity/tests/test_memory_repository.py` (new).
- **Change:**
  - `passwords.py`: one module-level `argon2.PasswordHasher()` (library defaults, argon2id);
    `hash_password(p) -> str`, `verify_password(hash, p) -> bool` (returns `False` on mismatch or an
    invalid hash, never raises for those), `needs_rehash(hash) -> bool`, `check_policy(p)` raising
    `InvalidInput`, and `verify_dummy(p) -> None` which verifies against a lazily computed, cached
    hash of a random string (for R10). `hash_token(t) -> str` = SHA-256 hex.
  - `adapters/memory.py`: `MemoryRepository` implementing the protocol with dicts and one
    `threading.Lock` around every method, so `redeem_invitation` and `seed_super_admin` are atomic.
  - `service.py`: `repository() -> Repository` returns `SqlRepository()` via a lazy import of
    `modules.identity.adapters.sql` (built by U3); tests always monkeypatch it. Every public function
    takes `repo: Repository | None = None`. Implement `login` (normalise e-mail; unknown or inactive
    account: `verify_dummy` then `NotAuthenticated("Identifiants invalides.")`; wrong password: the
    same; on success rehash if needed, `delete_expired_sessions(now)`, add a session, return
    `SessionGrant`), `authenticate` (hash token, unknown or `now >= expires_at` or inactive user:
    `NotAuthenticated("Session absente ou expirée.")`), `logout`, `get_user`, `has_role`,
    `has_any_role`, `invite` (the inviter must be an active `super_admin`, else `NotAllowed`; validate;
    `AccountConflict` if the e-mail has an account; expiry `now + invite_ttl_hours`; link built from
    `invite_url`), `accept_invitation` (validate display name and password first, hash the password,
    then `redeem_invitation`), `ensure_super_admin` (as in Approach; uses `logging.getLogger(__name__)`
    with no secret in any message). `authenticate_api_key` stays the stub. Remove `_planned` uses for
    everything else.
- **Tests:** `tests/test_memory_repository.py`: `class TestMemoryRepository(RepositoryContract)` with
  the `repo` fixture. `tests/test_service.py` (memory repository injected), at least:
  `test_login_then_authenticate`, `test_login_refusal_does_not_reveal_accounts` (same exception type
  and message for unknown e-mail, wrong password, inactive account; count calls to the argon2 verify
  via monkeypatch: exactly one per attempt), `test_session_expiry_boundary`,
  `test_logout_ends_the_session` and `test_logout_unknown_token_is_quiet`,
  `test_password_policy_boundaries` (11 and 257 characters rejected, 12 and 256 accepted, 12 spaces
  rejected), `test_password_is_stored_as_argon2id` (`$argon2id$` prefix, not equal to the password),
  `test_invite_requires_active_super_admin` (a business role and an unknown inviter get `NotAllowed`),
  `test_invite_roles_rules` (empty, `super_admin`, duplicate, unknown rejected),
  `test_invite_email_rules` (normalised; 254 accepted, 255 rejected; existing account `AccountConflict`),
  `test_invitation_expiry_boundary`, `test_accept_creates_user_with_invited_roles`,
  `test_second_accept_is_rejected`, `test_seed_not_configured_touches_nothing` (a repository whose
  every method raises proves no call), `test_seed_creates_then_exists`, `test_seed_is_idempotent`
  (a changed password in settings after creation does not change the stored hash),
  `test_seed_refuses_half_configuration`, `test_seed_refuses_email_of_business_account`,
  `test_seed_refuses_weak_password`, `test_secrets_never_logged` (`caplog` at DEBUG over login
  failures, seeding and invitation: neither the password nor any token appears; `str()` of each
  raised exception does not contain them).
- **Done when:** `pytest modules/identity/tests/test_service.py modules/identity/tests/test_memory_repository.py -rs` green.

### U3: SQL adapter and migration (held for #8)

- **Held until #8's branch is built; rebase onto it first.** It shares
  `kernel/tests/test_migrations_all.py` with #8 U4.
  The migration cannot land without its inventory line: with tables and no line, the inventory test
  fails in CI.
- **Module:** `platform/modules/identity` (plus one shared test file)
- **Depends on:** U1 (protocol, shared repository tests); the rebase onto #8
- **Files:** `platform/modules/identity/adapters/sql.py` (new),
  `platform/modules/identity/migrations/identity_0002_accounts.py` (new),
  `platform/modules/identity/tests/test_sql_repository.py` (new),
  `platform/kernel/tests/test_migrations_all.py`.
- **Change:**
  - Migration `identity_0002` (`down_revision = "identity_0001"`), docstring "Frozen copy of the
    definitions in adapters/sql.py at the time of this revision". Tables in schema `identity`:
    `users` (`id String(32)` PK, `email String(254)` not null, `display_name String(120)` not null,
    `roles` JSON/JSONB not null, `password_hash Text` not null, `active Boolean` not null default
    true, `created_at DateTime(tz)` not null; unique index `ix_identity_users_email`);
    `invitations` (`id String(32)` PK, `email`, `roles`, `invited_by String(32)` FK `identity.users.id`,
    `token_hash String(64)` not null, `expires_at`, `used_at` nullable, `created_at`; unique index
    `ix_identity_invitations_token_hash`); `sessions` (`token_hash String(64)` PK,
    `user_id String(32)` FK `identity.users.id` `ON DELETE CASCADE`, `created_at`, `expires_at`;
    index `ix_identity_sessions_user_id`). Downgrade drops `sessions`, `invitations`, `users`.
  - `adapters/sql.py`: `metadata = MetaData(schema=SCHEMA)` with the same tables;
    `SqlRepository(engine: Engine | None = None)` using `engine or get_engine()`, a `_migrated()`
    wrapper like `proc_contracts/adapters/sql.py:117`. `redeem_invitation`: in one `engine.begin()`,
    `UPDATE invitations SET used_at=:now WHERE token_hash=:h AND used_at IS NULL AND expires_at > :now
    RETURNING email, roles`; no row: `InvitationRejected`; insert the user; `IntegrityError` on the
    e-mail index: raise `AccountConflict` (the transaction rolls back, the invitation stays unused).
    `seed_super_admin`: in one `engine.begin()`, `SELECT pg_advisory_xact_lock(hashtext('identity.seed_super_admin'))`,
    then read `roles` of all users and return `False` if any holds `super_admin`; e-mail taken:
    `AccountConflict`; else insert and `True`. `add_user` maps the unique violation to
    `AccountConflict`.
  - `kernel/tests/test_migrations_all.py`: add `"identity": {"alembic_version", "users",
    "invitations", "sessions"}` to `EXPECTED_RELATIONS`, next to #8's `audit` entry. Nothing else in
    that file.
- **Tests:** `tests/test_sql_repository.py`, with module-level
  `pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason=...)]` and
  the fixture of `modules/proc_contracts/tests/test_stored_alerts_sql.py` (`temporary_database()` +
  `guarded_engine` + `migrations.upgrade(engine=eng)`); no other skip, no `afi_data` marker (see
  "Skip gate"):
  `class TestSqlRepository(RepositoryContract)`; `test_concurrent_acceptance_creates_one_user` (two
  threads redeem the same token with a `threading.Barrier`: one `User`, one `InvitationRejected`, one
  row in `users`); `test_concurrent_seed_creates_one_super_admin` (two threads, two different e-mails:
  one `True`, one `False`, exactly one super admin); `test_unmigrated_schema_is_reported`
  (`SchemaNotMigrated` on a database migrated only to `identity_0001`, or on an empty temporary
  database); `test_migration_round_trip` (upgrade, downgrade of identity to `identity_0001`, upgrade).
- **Done when:** `AFI_TESTS_FORBID_SKIPS=1 pytest modules/identity/tests/test_sql_repository.py
  kernel/tests/test_migrations_all.py -rs` green, with Postgres available (no skip reported).

### U4: Identity HTTP router, error redaction, test helpers

- **Module:** `platform/modules/identity`
- **Depends on:** U2 (calls the service). Not U3 (tests use memory).
- **Files:** `platform/modules/identity/adapters/http.py` (new),
  `platform/modules/identity/testing.py` (new), `platform/modules/identity/tests/test_http.py` (new).
- **Change:**
  - `adapters/http.py`: `router = APIRouter(tags=["identity"])`. Dependencies:
    `session_user(request) -> User | None` reads cookie `SESSION_COOKIE`, calls
    `contract.authenticate`, returns `None` on `NotAuthenticated`, caches the result in
    `request.state.identity_user` so a second call in the same request does not query again;
    `require_user(request) -> User` raises `HTTPException(401, "Session requise.")` on `None`
    (this is what `contract.current_user` delegates to).
    Routes (JSON bodies, Pydantic `extra="forbid"` models): `POST /auth/login` `{email, password}` →
    200 `UserOut(id, display_name, email, roles)` and the cookie (attributes in R12; `Max-Age` from
    `session_ttl_hours`); 401 `"Identifiants invalides."`. `POST /auth/logout` → 204, deletes the
    session if any and the cookie. `GET /auth/me` → `UserOut`. `POST /auth/invitations/accept`
    `{token, display_name, password}` → 201 `UserOut`; `InvitationRejected` → 400
    `"Invitation invalide ou expirée."`; `InvalidInput` → 422 with the service message;
    `AccountConflict` → 409. `POST /admin/invitations` `{email, roles}` → 201
    `{id, email, roles, expires_at, token, link}`; `NotAllowed` → 403; `InvalidInput` → 422;
    `AccountConflict` → 409. No route logs a body.
  - Same file: `async def redacted_validation_error(request, exc: RequestValidationError) ->
    JSONResponse`, an exception handler returning 422 with
    `{"detail": [{"loc": e["loc"], "type": e["type"], "msg": e["msg"]} for e in exc.errors()]}`.
    It never returns `input`, `ctx` or `url`, and it never includes the request body (FastAPI's
    default handler echoes the submitted value as `input`, which for a malformed login or acceptance
    body is the password or the token, and the whole raw body when the content type is not JSON).
    An APIRouter cannot carry an exception handler: the handler is registered on the app (U5 for
    `app.api:app`; the test app here).
  - `testing.py` (test support, imported only by tests; it takes the app as an argument and never
    imports `app`): `use_memory_identity(monkeypatch) -> MemoryRepository` (patches
    `modules.identity.service.repository`); `add_account(repo, roles, *, email=None, password=None,
    active=True) -> tuple[User, str]` (creates a user directly through the repository with an argon2
    hash, returns the user and the password); `sign_in(client, email, password) -> None` (posts
    `/auth/login` and asserts 200); `signed_in_client(app, monkeypatch, roles) -> tuple[TestClient,
    User]` (memory identity, `add_account`, `contract.login` called directly, then
    `client.cookies.set(SESSION_COOKIE, grant.token)` on a `TestClient(app,
    base_url="https://testserver")`; it does not need the identity router to be mounted).
- **Tests:** `tests/test_http.py`, mounting `router` on a bare `FastAPI()` that registers
  `redacted_validation_error` for `RequestValidationError`, with
  `TestClient(app, base_url="https://testserver")` and the memory repository:
  `test_login_sets_a_safe_cookie` (R12: parse `set-cookie`), `test_login_refusal_is_generic`,
  `test_me_requires_session`, `test_logout_clears_cookie_and_session` (the old cookie then gets 401),
  `test_invitation_flow` (super admin invites, the link ends with `#<token>`, accept, sign in with the
  new account, `me` shows the invited roles), `test_invitation_single_use_over_http` (second accept
  400), `test_business_role_cannot_invite` (403), `test_invite_super_admin_role_rejected` (422),
  `test_accept_weak_password_rejected` (422, invitation still usable afterwards),
  `test_unknown_fields_rejected` (422), `test_errors_do_not_echo_secrets` (R11; parametrised over:
  login without `email`; login with a non-string `email`; the login JSON sent as `text/plain`;
  acceptance without `display_name`; acceptance with an extra field; acceptance with a weak password;
  an unknown invitation token. In each response body neither the password nor the token appears, and
  no error item has an `input` key), `test_signed_in_client_helper` (the helper's client reaches
  `GET /auth/me` as the created user), `test_current_user_dependency` (a throwaway route using
  `Depends(contract.current_user)`: 401 without a cookie, the user with one, and a single
  `authenticate` call when `session_user` already ran in the same request).
- **Done when:** `pytest modules/identity/tests/test_http.py -rs` green.

### U7: Sign in the existing API tests (held for #8)

- **Held until #8's branch is built; rebase onto it first.** It edits #8's new
  `app/tests/test_api_audit.py`.
- **Module:** `platform/app/tests`
- **Depends on:** U4 (`signed_in_client`); the rebase onto #8.
- **Files:** `platform/app/tests/test_api.py`, `platform/app/tests/test_api_or_v2.py`,
  `platform/app/tests/test_api_stored_alerts.py`, `platform/app/tests/test_api_audit.py` (created by
  #8).
- **Change:** each file's `client` fixture becomes function-scoped and returns the client from
  `signed_in_client(app, monkeypatch, ["procurement_officer"])` (`director_general` in
  `test_api_audit.py`, the only role allowed on the audit routes). Assertions and request bodies are
  unchanged; the bodies that still carry `by` / `recorded_by` change in U6. Before U5 lands the
  routes are not protected, so these tests pass with or without the guard; after U5 they pass because
  the role is allowed on every route they call.
- **Tests:** the four files themselves.
- **Done when:** `pytest app/tests/test_api.py app/tests/test_api_or_v2.py
  app/tests/test_api_stored_alerts.py app/tests/test_api_audit.py -rs` green.

### U8: Identity settings documentation (held for #8)

- **Held until #8's branch is built; rebase onto it first.** #8 edits both files (U2, U4).
- **Module:** repository docs, plus one identity test
- **Depends on:** U1 (the `IdentitySettings` fields); the rebase onto #8.
- **Files:** `.env.example`, `README.md`,
  `platform/modules/identity/tests/test_settings_documented.py` (new).
- **Change:** `.env.example`: an "Identité" block with the seven `IDENTITY_*` names, e-mail and
  password left empty, a comment that the password is never committed. `README.md`: rows for the
  seven variables in the settings table (French), and identity's line in the module status table.
- **Tests:** `test_settings_documented.py::test_every_identity_setting_is_documented`: for every field
  of `IdentitySettings`, `IDENTITY_<FIELD>` (upper case) appears in `REPO_ROOT/.env.example` and in
  `REPO_ROOT/README.md`; and the `.env.example` lines for the e-mail and the password have an empty
  value.
- **Done when:** `pytest modules/identity/tests/test_settings_documented.py -rs` green.

### U5: Protect the API: permission table, global guard, redaction, first-launch seed (held for #8)

- **Held until #8's branch is built; rebase onto it first.** `app/api.py` is edited by #8 U5 (audit
  router). **This unit delivers the issue's Done-when.**
- **Module:** `platform/app`
- **Depends on:** U4 (router, `session_user`, `redacted_validation_error`, test helpers), U2 (seed),
  U7 (the existing API tests already sign in, so protecting the routes does not break them); the
  rebase onto #8.
- **Files:** `platform/app/access.py` (new), `platform/app/api.py`, `platform/app/tests/conftest.py`
  (new), `platform/app/tests/test_access.py` (new).
- **Change:**
  - `app/access.py`:
    - `PUBLIC`, `ANY_SESSION` and `DENY` sentinels, `READ_TENDERS`, `PLANNING`, and
      `POLICY: dict[tuple[str, str], ...]` exactly as the permission matrix above, keyed by
      `(method, full path template)` (`/tenders/{n}/risk`, `/rules/penalty`; the 13
      `/health/{module}` paths written out from `app.api.MODULES`' names).
    - `api_routes(routes) -> list[tuple[str, str]]`: flattens a route list into `(method, path)`
      pairs. It yields every `APIRoute`, and **recurses into any entry that is not an `APIRoute` but
      holds routes** (an `APIRouter`, a `Mount`, or the wrapper the supplied FastAPI uses for an
      included router: recurse into `entry.routes` when present, else `entry.router.routes`). The
      audit found that the supplied FastAPI keeps included routers as wrapper entries in
      `app.routes`, so a flat walk misses every business route. `include_router` calls never pass
      `prefix=` (none does today), so an inner `APIRoute.path` is already the full path.
    - `enforce_access(request: Request) -> None`: returns at once if
      `request.state.access_checked` is set, then sets it. Route = `request.scope.get("route")`;
      if it is missing or has no `path`, the rule is `DENY` (fail closed). Rule =
      `POLICY.get((request.method, route.path), DENY)`. `PUBLIC` returns; otherwise
      `session_user(request)`; `None` → 401 `"Session requise."`; `ANY_SESSION` returns; `DENY` or no
      role in the set → 403 `"Accès refusé pour votre rôle."`. Sets `request.state.user`.
  - `app/api.py` (as #8 left it, audit router included): the guard is attached at both levels so it
    runs whatever the FastAPI version does with app-level dependencies on included routers:
    `FastAPI(..., dependencies=[Depends(enforce_access)])` and
    `dependencies=[Depends(enforce_access)]` on every `include_router` call (the three business
    routers, #8's audit router, and `modules.identity.adapters.http.router`, newly included). The
    `access_checked` flag makes the second run a no-op. Register
    `app.add_exception_handler(RequestValidationError, redacted_validation_error)`. In `lifespan`,
    call `identity.ensure_super_admin()` before `connected(...)` and log the outcome (`SeedRefused`
    propagates and stops startup). Keep the rest.
  - `app/tests/conftest.py`: an autouse fixture that sets `IDENTITY_SUPERADMIN_EMAIL` and
    `IDENTITY_SUPERADMIN_PASSWORD` to empty strings and clears `get_identity_settings`'s cache before
    and after, so no test seeds the configured database from a developer's `.env`. Fixture names must
    not clash with #8's root `conftest.py` (audit store reset).
- **Tests:** `app/tests/test_access.py`:
  - R1 `test_policy_covers_every_route_exactly`: `set(api_routes(app.routes))` equals the `POLICY`
    keys; and, so that a flattening bug cannot hide a route, a literal list in the test of the 15
    business routes, the 5 identity routes and #8's 2 audit routes is a subset of
    `api_routes(app.routes)`. Every non-`APIRoute` leaf found by the same walk is one of
    `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`.
  - R2 `test_unlisted_route_is_refused`: a throwaway `FastAPI(dependencies=[Depends(enforce_access)])`
    with one extra route not in `POLICY`: 401 anonymous, 403 for `procurement_officer` and
    `super_admin`.
  - R3 `test_business_routes_refuse_without_session`: every non-public `POLICY` entry, called on
    `app.api:app` with sample path parameters and a minimal JSON body: anonymous, a forged cookie, a
    logged-out cookie and an expired session all get 401.
  - R4 `test_super_admin_sees_no_business_data`: 403 on every business route.
  - R5 `test_matrix_refuses_and_allows`: for each business route and each of the ten roles, 403 when
    outside the set, neither 401 nor 403 when inside. The "inside" cases prove the guard found the
    route's entry (a lookup failure would give 403).
  - R11 `test_validation_errors_are_redacted_on_the_app`: on `app.api:app`, a login without `email`
    and a login body sent as `text/plain` give 422 with no password and no `input` key.
  - `test_public_routes_answer_anonymously` (`/health`, one `/health/{module}`, `/`, `/docs`).
  - `test_startup_seeds_super_admin` (settings with both values, memory identity,
    `with TestClient(app)`: then the super admin signs in, and a second startup leaves one super
    admin); `test_startup_without_configuration_starts` (warning logged, no repository call);
    `test_startup_refuses_half_configuration` (entering the lifespan raises `SeedRefused`).
- **Done when:** `pytest app/tests/test_access.py -rs` green.

### U6: Session actor on the two write routes (held for #8)

- **Held until #8's branch is built; rebase onto it first** (done before wave 4). Merge order is a
  ruling; R15 reads #8's audit entries.
- **Module:** `platform/modules/proc_contracts` (HTTP adapter only) and `platform/app/tests`
- **Depends on:** U5 (the guard), U7 (the same two test files, signed in), U4 (`require_user` behind
  `identity.current_user`, `signed_in_client`), #8 built (audit writers, `list_events`).
- **Files:** `platform/modules/proc_contracts/adapters/http.py`,
  `platform/app/tests/test_session_actor.py` (new), `platform/app/tests/test_api.py`,
  `platform/app/tests/test_api_stored_alerts.py`.
- **Change:**
  - `http.py`: `from modules.identity import contract as identity` (the allowed door; no other
    identity import). `StepIn` drops `recorded_by`; `AcknowledgeIn` drops `by`; both get
    `model_config = ConfigDict(extra="forbid")`. `post_event(lot_id, body, user: User =
    Depends(identity.current_user))` builds `LifecycleEvent(lot_id=lot_id, recorded_by=user.id,
    **body.model_dump())`. `post_acknowledge(alert_id, body, user = Depends(identity.current_user))`
    calls `acknowledge_alert(alert_id, user.id, body.note)`; remove the blank-`by` check
    (`:84-85`). Error mapping (422, 409, 404) unchanged. No change to `service.py` or `contract.py`
    (both #8's). With `note` optional, `{}` is a valid acknowledgement; a request with no body at all
    is still 422 (the body parameter is required).
  - `test_api.py:113`: drop `recorded_by` from the body; the expected status stays.
  - `test_api_stored_alerts.py`: `:38` and `:42` drop `by`; `:41` expects the signed-in user's id
    instead of the old literal; `:48` becomes `{"by": "x"}`, refused with 422 (R14); `:49`
    (`json={}` expected 422, obsolete once `by` is gone) becomes a POST with no body, expected 422;
    `:50` drops `by` (still 404).
- **Tests:** `app/tests/test_session_actor.py`, with `signed_in_client` per role and a writable
  proc_contracts store (`InMemoryRepository` via
  `monkeypatch.setattr(modules.proc_contracts.service, "repository", ...)`, as
  `test_api_stored_alerts.py:24` does): R13 `test_step_actor_is_the_session_user`
  (`committee_secretariat` posts a confirmed step: the stored event's `recorded_by` equals that
  user's id) and `test_acknowledge_actor_is_the_session_user` (`director_general` posts `{}`: 200,
  the history row's `by` equals that user's id); R14 `test_body_actor_is_refused` (parametrised: each
  route with `recorded_by`, with `by`, and with an unknown field; 422, and the event list, the alert's
  history and `list_events` are unchanged); R15 `test_audit_actor_is_the_session_user` (after each
  action, `modules.audit.contract.list_events(target=...)` with `lot:{lot_id}` / `alert:{alert_id}`
  returns one entry with `actor == user.id` and `actor_kind == "user"`; the step's
  `validation.by == user.id`; the user's e-mail and display name are absent from
  `model_dump_json()`).
- **Done when:** `pytest app/tests/test_session_actor.py app/tests/test_api.py
  app/tests/test_api_stored_alerts.py -rs` green.

## Dispatch waves

| Wave | Units | Base | Why these can run together |
| --- | --- | --- | --- |
| 1 | U1 | `origin/main` | The contract, settings, protocol and shared repository tests everything else consumes |
| 2 | U2 | `origin/main` | Needs U1 |
| 3 | U4 | `origin/main` | Needs the service from U2 |
| — | rebase | — | **Held point.** Wait for #8's branch to be built; rebase onto `issue-8-audit-module-append-only`; the gate (`lint-imports`, `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`) green before going on |
| 4 | U3, U7, U8 | stacked on #8 | **Held for #8.** Each needs only waves 1 to 3 and the rebase. Files disjoint (identity SQL, migration, its test, the inventory / four app API test files / `.env.example`, `README.md`, one identity test). No unit's own tests import another's files: U3's tests do not import `app`; U7's tests use the memory repository and never reach U3's SQL code; U8 reads two text files |
| 5 | U5 | stacked on #8 | **Held for #8.** Needs U7 (existing tests already signed in). Delivers the Done-when |
| 6 | U6 | stacked on #8 | **Held for #8.** Needs U5's guard and edits two of U7's files |

After wave 3 the identity module is complete and tested on the memory repository, with its router
built but not mounted: nothing is protected yet. The Done-when is met at the end of wave 5.
`lint-imports` and the whole suite run as the dispatching session's gate after every wave, not in
any unit's done-when, so no unit's gate depends on a same-wave sibling.

## Test strategy

The spec is the issue's Done-when, the scope ruling on the session actor, and rules R1 to R15; each
rule names its test above, written against the rule, not the code. R13 to R15 test the ruling: the
actor comes from the session, a body that names one is refused, and #8's audit entry carries the
session user's id. The decisive tests for the Done-when are R1 to R5 in
`app/tests/test_access.py`: they walk the real `app.api:app` routes, so a route added later without a
policy entry, or a guard bypassed, fails the suite. Boundaries covered: password length 11/12 and
256/257, e-mail 254/255, TTL settings 0/1 and 168/169, expiry at `expires_at` minus one microsecond
and at `expires_at` for both sessions and invitations.

Commands: `cd platform && lint-imports && pytest -rs`; for waves 4 to 6 also
`AFI_TESTS_FORBID_SKIPS=1 pytest -rs` with Postgres and Redis up, as CI runs it. Unit tests use the
memory repository and need nothing. `test_sql_repository.py` and the migration inventory need
Postgres: skipped locally without it, never skipped in CI (a skip there fails the run, see "Skip
gate"). No test needs AFI data, so no test carries `afi_data`. The cookie's behaviour in a real
browser (Secure on `http://localhost`) is a manual check for the web shell issue (`hbk1`).

## Edge cases

- First launch with no configuration: the API starts, every business route refuses, a warning says
  how to configure. Only one of e-mail/password set: startup refused.
- `.env` password changed after first launch: ignored (no reset path in this issue).
- Two API replicas starting together: one super admin (advisory lock, R9).
- The super admin's e-mail already used by a business account: startup refused.
- Invitation for an e-mail that already has an account: 409 at creation; an account created by a
  parallel invitation between creation and acceptance: 409 at acceptance, nothing written.
- Two pending invitations for one e-mail: the first accepted wins; the second gets 409.
- Inactive user with a live session: 401 on the next request.
- E-mail case and surrounding spaces: normalised everywhere, so `A@x.tn ` and `a@x.tn` are one account.
- Password with leading or trailing spaces: kept as typed.
- `HEAD` requests: FastAPI declares no `HEAD` on these routes, so they get 405 before the guard.
- Unknown path: 404 without a session (no data).
- A client still sending `by` or `recorded_by` after wave 6: 422, nothing written (R14). A blank or
  whitespace `by` is refused the same way, so the old "by est obligatoire" case keeps a 422. An empty body `{}`
  on the acknowledge route is a valid acknowledgement (`note` is optional); no body at all is 422.
- A malformed login or acceptance body (missing field, wrong type, not JSON): 422 listing the
  faulty fields without their values (R11).
- A session user deactivated between the guard and the write: impossible within one request (one
  lookup, cached on `request.state`); the next request gets 401.
- The super admin cannot record a step or acknowledge an alert (R4), so no audit entry ever has the
  super admin as actor of a business action.

## Project rules

- **Numbers from code.** No deadline, penalty, threshold or score is touched. Not otherwise touched.
- **Humans decide (BF18).** The guard only restricts who may call the existing write routes
  (record a step, acknowledge an alert); it decides nothing. The two write routes still require their
  existing explicit confirmation fields (`confirmed: true` for a step). After wave 6 the person who
  confirmed is the authenticated session user, not a name typed in the body, so #8's
  `Validation(by=...)` names a real account.
- **Data protection.** No model call is made by identity. Personal data (e-mails, names) stays in the
  `identity` schema; the actor written to proc_contracts and to #8's append-only trail is the opaque
  user id, never a name or e-mail (R15); passwords only as argon2id; tokens only as SHA-256; nothing secret is logged
  (R8, R11). The super admin is kept away from business data by the matrix (R4), matching the
  contract's docstring.
- **No secrets in the repo.** Super-admin credentials only from `.env`; `.env.example` holds empty
  values.
- **Module boundaries.** `app/` imports `modules.identity.adapters.http` and `modules.identity.contract`
  (allowed). `modules/proc_contracts/adapters/http.py` imports `modules.identity.contract` only (the
  allowed door, U6). `kernel` untouched except one test file. The `proc_or` and `proc_rules` routers
  are not edited.
- **Citations.** Not touched.
- **Languages.** Error messages are French, like the CLI's "Refusé". Arabic belongs to the screens
  (`hbk1`).

## Interaction surface

- **Every HTTP consumer.** All 15 business routes, and #8's two audit routes, now need a session.
  Consumers: the three app test files and #8's `test_api_audit.py` (signed in by U7); the future web shell (`hbk1`) must sign in and send the cookie; any script or
  demo calling the API anonymously. The CLI (`app/cli.py`) and the worker (`app/worker.py:71`) call
  module contracts directly and are unaffected.
- **Validation-error shape on every route (U5).** The app-wide handler drops `input`, `ctx` and
  `url` from 422 validation errors on all routes, business ones included; `loc`, `type` and `msg`
  stay. No existing test reads `input` or `ctx` (grep of `app/tests` and `modules/*/tests`). Errors
  raised by the routes themselves (`HTTPException(422, ...)`) are unchanged.
- **The two write routes' request bodies (U6).** `StepIn` loses `recorded_by`, `AcknowledgeIn` loses
  `by`, both refuse unknown fields: a breaking change for any HTTP client (none outside the tests
  today; the web shell `hbk1` is not built). `AlertHistoryEntry.by` and `RecordedEvent.recorded_by`
  now hold a user id; the CLI still writes its `--by` text there. The proc_contracts service and
  contract signatures are unchanged.
- **#8 (stacked).** Waves 4 to 6 run on top of #8's branch. Files both plans edit, now in order
  rather than in conflict: `app/api.py`, `kernel/tests/test_migrations_all.py`, `README.md`,
  `.env.example`; `app/tests/test_api_audit.py` (#8 creates, U7 signs in). #8's
  `proc_contracts/service.py`, `contract.py` and `app/cli.py` are not edited here. #8's root
  `conftest.py` is not edited; `app/tests/conftest.py` is new and uses distinct fixture names.
- **Routes added by other parallel work.** Sessions building #5 (inference) and #6 (guards) may add
  routes to `app/api.py`. After this merges, any route without a `POLICY` entry is refused and fails
  R1: whoever merges second adds the entry. This is the intended fail-closed behaviour; say so in the
  pull request.
- **Shared files likely touched by #5 and #6** (textual merge risk): `platform/app/api.py`,
  `platform/pyproject.toml` (dependencies; edited in wave 1), `.env.example` and the README settings
  table. Alembic heads do not conflict: each module has its own history and identity's is touched
  only here.
- **Schema.** New tables `identity.users`, `identity.invitations`, `identity.sessions`
  (`identity_0002`). No cross-schema key. `app/tests/test_schema_isolation.py` is satisfied because
  only identity's own files name the schema.
- **Roles.** The matrix above. Alert audiences (`modules/proc_contracts/service.py:228-229`) keep
  their role strings; turning an audience into recipient users is not asked of #7 (see Out of scope).
- **Events and jobs.** No event published or consumed. The daily job is unaffected.
- **Health.** `/health/identity` changes from `stub` to `ok`; `/health` stays `ok` in tests.
- **Voice.** `app/voice.py` serves only `/health`; when it hosts WebSockets it must reuse
  `session_user`. Not changed here.
- **Screens.** None in this issue.

## Risks and open questions

- No `BLOCKING` question. The Done-when does not need `f9s1` or `hbk1`; it needs #8's branch only
  because of the ruled merge order and the shared `app/api.py` (wave 5). The ruling's actor switch is
  delivered in wave 6 with no decision left open: reject the body fields, write the user id.
- Dependency risk: waves 4 to 6 assume #8 is built as its plan says (audit routes, actor mappings
  `:319`, `:359`, `:365`, `list_events` `:71-72`). If #8's audit round changes those, re-read #8's
  final plan before wave 4; R15 is the test that will show a mismatch.
- Non-blocking: **the permission matrix** is this plan's least-privilege default, not a team decision.
  Proceeding with the table above; it is one dictionary in `app/access.py` to change.
- Non-blocking: screens showing `by` / `recorded_by` will see a user id; resolving it to a name for
  business roles needs a lookup the web shell (`hbk1`) can call. Proceeding: no lookup route here.
- Non-blocking: the audit routes' access (`director_general` only) is part of the default matrix.
- Non-blocking: no brute-force protection on `/auth/login` until `f9s1` (lockout). Argon2 cost slows
  guessing; accepted for the MVP behind AFI's network.
- Non-blocking: no route to list, deactivate or change the roles of users. `active` exists and is
  enforced, but nothing sets it to false yet. Proposed as a follow-up (or part of `f9s1`).
- Non-blocking: `/docs` and `/openapi.json` stay public (schema only).
- Open blocker issues: none (#2 and #3 are closed and merged).

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs`, with Postgres and Redis up for the integration
   tests (`docker compose up -d postgres redis`).
2. Real path: set `IDENTITY_SUPERADMIN_EMAIL` and `IDENTITY_SUPERADMIN_PASSWORD` in `.env`, run
   `docker compose up`. Then with `curl -c jar -b jar`: `GET /tenders` → 401; `POST /auth/login` as the
   super admin → 200 and a cookie; `GET /tenders` → 403; `POST /admin/invitations`
   `{"email": "...", "roles": ["procurement_officer"]}` → 201 with a link; a fresh jar:
   `POST /auth/invitations/accept` with the token → 201; the same token again → 400; log in as the new
   user; `GET /tenders` → 200; with a writable store, `POST /lots/{lot_id}/events` with a confirmed
   step and no `recorded_by` → 201 and `recorded_by` is the user's id; the same with
   `"recorded_by": "x"` → 422; `GET /audit/events?target=lot:<id>` as a `director_general` shows the
   user's id as actor; `POST /auth/logout`; `GET /tenders` → 401. Restart the stack: the log says the
   super admin exists, nothing is created.
3. Regression signals after merge: any 401 in a consumer that used to call anonymously; R1 failing
   after another branch adds a route.

## Out of scope

- Authenticator codes, lockout, password reset, sign-in log, invitation e-mails: kata `f9s1`.
- Sign-in screen and web shell: kata `hbk1`.
- Audit records for login, invitation, acceptance and seeding: #8 (the service functions are the
  places to call it from).
- Integrator API keys (`authenticate_api_key` stays planned) and scopes.
- User administration (list, deactivate, change roles).
- Recipients for stored alerts: the ruling notes that real recipients depend on this issue's users,
  but asks nothing of #7; a later issue can add `identity` users-by-role to the contract.
- Protecting the CLI and the worker (local operator processes, not network-facing). The CLI keeps
  `--by` as its free-text actor (`app/cli.py`, edited by #8); binding it to an account needs a CLI
  sign-in, which no issue asks for yet.

## Design review

Round 1 (the only round): Codex `gpt-6.1-sol`, effort `max`, read-only, on the plan as committed in
`03ea367`. The ruling amendment (session actor, stacking on #8) was made before the audit ran and is
included in what was reviewed.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *Route inventory misses included routers* (audit, major). With the supplied FastAPI,
    `app.routes` holds wrapper entries for included routers, so a flat walk over `APIRoute`s sees only
    the health and root routes and R1 would pass while missing every business route. Fixed: U5's
    `api_routes` walks included routers recursively; R1 also checks a literal list of the 15 business,
    5 identity and 2 audit routes against the walk, so a flattening bug cannot hide a route; the
    non-API assertion applies to leaves of the same walk. Because the same version question applies to
    whether app-level dependencies reach included routers, the guard is now attached both on the app
    and on every `include_router`, made idempotent per request, and fails closed when the matched route
    cannot be read; R5's "allowed" cases prove the lookup works (a failed lookup gives 403).
  - *Validation errors echo secrets* (audit and red team, major; both reproduced it: a login without
    `email`, or sent as `text/plain`, returns the password; an acceptance without `display_name`
    returns the token and the password). Fixed: U4 adds `redacted_validation_error` (only `loc`,
    `type`, `msg`), registered on the app by U5 and on U4's test app; R11 now names request-validation
    errors, and `test_errors_do_not_echo_secrets` is parametrised over those exact cases, plus an
    app-level test in U5.
  - *Obsolete empty-acknowledgement assertion* (audit major, red team minor).
    `app/tests/test_api_stored_alerts.py:49` expects `{}` to give 422; once `by` is gone `{}` is a valid
    acknowledgement. Fixed: U6 turns `:49` into a POST with no body (still 422), states that `{}` is
    valid, and R13's acknowledge test posts `{}`. `:50` drops `by` as well.
  - *Same-wave verification dependency* (audit and red team, major). U5's done-when ran the whole
    suite while U3 changed the migration and the inventory in the same wave. Fixed: every unit's
    done-when now runs only its own tests; `lint-imports` and the whole suite are the dispatching
    session's gate after each wave (stated in the Work units preamble and under Dispatch waves).
  - *Oversized units* (audit, minor), partly fixed: U5 (eight files) is split into U5, the guard, with
    4 files, and U7, which signs in the four existing API test files. U7 runs first, using a new
    `signed_in_client` helper in U4 that creates the session through the contract, so it needs neither
    the guard nor the mounted identity router. U3 (six files) is split into U3 (SQL and migration, 4
    files) and U8 (`.env.example`, `README.md`, and a new test that every `IdentitySettings` field is
    documented). Waves re-derived: 4 = U3, U7, U8; 5 = U5; 6 = U6. The Done-when now lands at the end
    of wave 5.
- **Raised and rejected:**
  - *U1 has seven files* (audit, minor). Kept as one unit: one file is an empty `__init__.py` and
    `pyproject.toml` gets one dependency line, so five files carry content, and they are one cohesive
    contract. Splitting it would add a wave on the critical path for no gain in safety.
- **Could not be checked:** the proposed tests, the SQL concurrency (advisory lock, single-use
  redemption), migration execution and browser cookie behaviour, since none is built yet. #8's runtime
  is not built either; both reviewers confirmed that #8's planned actor mappings and `list_events`
  contract match this plan. That remains a dependency risk, and R15 is the test that will catch a
  mismatch.
