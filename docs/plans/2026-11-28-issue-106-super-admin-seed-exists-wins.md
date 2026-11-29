# Super admin seed: "exists wins" over a weak configured password

- **Issue:** #106
- **Status:** Draft (revised after audit round 2)
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/identity`, `platform/app/tests`, `README.md`
- **Plan item:** none (follow-up of #7)
- **Base:** `origin/main` at `311ac5c`
- **Date:** 2026-11-28

## Context

At API start the identity module creates the first super administrator from
`IDENTITY_SUPERADMIN_EMAIL` and `IDENTITY_SUPERADMIN_PASSWORD`. Today the configured password is
checked against the password policy before the code learns whether a super administrator already
exists. So once the account exists, changing the configured value to one that fails the policy stops
the API from starting, although that value would never be used. The README already promises the
opposite: the password is "ignoré si le compte existe déjà".

The user ruled **"exists wins"** (issue comment, binding): the configured password is judged against
the policy only when no super administrator exists yet. Once one exists, the configured password is
not examined at all and start-up proceeds. The dispatcher's scope rulings, also binding: with no super
administrator a weak password still refuses start-up with the same message as today; with one, no
policy check, no hashing, no comparison, and no log line about the configured value or its strength;
the pinning test is replaced by its opposite; nothing else in identity changes. After audit round 1 the
dispatcher added five more rulings, applied below (see Design review): e-mail first on every path,
no mixed-role fixture, a service-level race test, a truly empty SQL store in the empty-repository
test, and database precedence accepted and documented.

This is a small change. One reader traced the code; the explorer fan-out was skipped on purpose.

## Current state

All paths are relative to the worktree root.

- `platform/modules/identity/service.py:155-179`: `ensure_super_admin`. Order today:
  - presence flags from settings (`:157-159`);
  - both empty: warning, `"not_configured"`, no repository touched (`:160-162`);
  - exactly one set: `SeedRefused("Configuration incomplète: ...")` (`:163-164`), before any
    repository call and before any e-mail validation;
  - e-mail (`_normalise_email`, `service.py:44-48`, message "Adresse e-mail invalide."), display name
    (`_check_display_name`, `service.py:51-55`) and `passwords.check_policy(password)` in one `try`, each
    failure wrapped as `SeedRefused(f"Configuration du super administrateur refusée: {exc}")` (`:165-170`);
  - only then the repository is resolved (`:171`), the record built with
    `passwords.hash_password(password)` (`:174`) and `repo.seed_super_admin(record)` called (`:176`),
    whose `False` maps to `"exists"` (`:179`) and whose `AccountConflict` maps to a `SeedRefused` (`:177-178`).
- `platform/modules/identity/passwords.py:30-36`: `check_policy` rejects a length outside
  `[MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH]`, then a whitespace-only value. Constants are inclusive,
  `platform/modules/identity/contract.py:17-18`; `MAX_DISPLAY_NAME_LENGTH` is `contract.py:20`.
  `hash_password` is `passwords.py:17`, `verify_password` `passwords.py:21`. The service reaches all
  three through the module attribute (`service.py:8` `from modules.identity import passwords`), so tests
  can monkeypatch them.
- `platform/modules/identity/contract.py:33-37`: `_check_roles` forbids `super_admin` combined with any
  other role, so no valid `User` holds both.
- `platform/modules/identity/settings.py:10-23`: e-mail is `str`, password `SecretStr`, both default to
  `""`, no validator on either. Settings load never fails because of the seed; empty and missing are the
  same thing (`""`).
- `platform/modules/identity/repository.py:39-40`: `seed_super_admin` is the **only** way to learn
  whether a super administrator exists, and it inserts when none does. Docstring: "Atomic: False if any
  user holds super_admin; AccountConflict if the e-mail is held; else insert, True."
- Existence is by **role**, regardless of e-mail or `active`, and is checked before the e-mail conflict:
  `platform/modules/identity/adapters/memory.py:39-46` (under `self._lock`) and
  `platform/modules/identity/adapters/sql.py:126-134` (under
  `pg_advisory_xact_lock(hashtext('identity.seed_super_admin'))`, then a scan of `users.c.roles`).
- `platform/modules/identity/contract.py:172-175`: the public `ensure_super_admin(*, now=None)` calls
  the service with no repository. Only production caller: the FastAPI lifespan,
  `platform/app/api.py:55-58`, which logs the outcome string only; an unhandled exception aborts start-up.
- Logging in the seed: one warning, `service.py:161`, only on "not configured". Logger name
  `modules.identity.service` (`service.py:28`).
- Tests pinning today's behaviour, `platform/modules/identity/tests/test_service.py`:
  `add_admin(repo)` helper (`:53`), `Boom` (`:57`, a repository whose every attribute raises),
  `test_seed_not_configured_touches_nothing` (`:279`), `test_seed_creates_then_exists` (`:284`),
  `test_seed_is_idempotent` (`:293`), `test_seed_refuses_half_configuration` (`:306`, empty repo),
  `test_seed_refuses_email_of_business_account` (`:313`), `test_seed_refuses_weak_password` (`:321`),
  and the test to replace, `test_seed_with_weak_password_is_refused_even_when_super_admin_exists` (`:329`).
  `test_secrets_never_logged` (`:375`) seeds a weak password on a fresh repository only.
- Repository contract tests: `platform/modules/identity/tests/repository_contract.py:44` (class
  `RepositoryContract`), seed tests `:70-80`. Subclassed by
  `platform/modules/identity/tests/test_memory_repository.py:7-10` (fixture `repo` returns an empty
  `MemoryRepository`) and `platform/modules/identity/tests/test_sql_repository.py:55-59` (fixture `repo`
  **always inserts a business user `u0`** for foreign keys, so it is never empty). Helper
  `user_record(uid, email, roles, **kw)` (`repository_contract.py:23`) forwards `**kw` to `User`, so
  `active=False` works. The SQL `engine` fixture is `test_sql_repository.py:24-25`; the repository-level
  concurrent-seed test is `test_sql_repository.py:97-101`.
- App-level start-up tests, `platform/app/tests/test_access.py`: `test_startup_seeds_super_admin`
  (`:147`, two `TestClient` starts on one `use_memory_identity` repository),
  `test_startup_without_configuration_starts` (`:160`), `test_startup_refuses_half_configuration` (`:169`).
  `use_memory_identity` (`platform/modules/identity/testing.py:15-18`) patches `service.repository`.
- `README.md:351`: "mot de passe de ce compte (12 caractères au moins) ; jamais versionné, ignoré si le
  compte existe déjà".

**What does not exist**

- No read-only "does a super administrator exist" method on `Repository`, memory or SQL.
- No empty-store fixture for the SQL repository contract, and no generic way in the contract to count
  stored users.
- No test that the policy check, hashing or verification is skipped; nothing patches `passwords.*`.
- No service-level test of the read-then-insert race.
- No app-level test of start-up with a weak configured password, in either direction.
- No test pinning "a super administrator exists under a different e-mail than the configured one".
- No other `Repository` implementation anywhere in the repo (grep for `seed_super_admin` finds only
  the protocol, the two adapters, the service and identity's own tests).

## Approach

Add one read-only repository method, `has_super_admin() -> bool`, with exactly the existence rule
`seed_super_admin` already uses, and reorder `ensure_super_admin` so that the configured password is
looked at only after the configured e-mail and display name have been validated **and** the repository
has said no super administrator exists.

New order of `ensure_super_admin` (the code is the spec; messages are today's, byte for byte):

1. Read the settings and the presence flags `has_email`, `has_password` exactly as today.
2. Both absent: today's warning, return `"not_configured"`, no repository call. Unchanged.
3. Password set, e-mail absent: raise today's `"Configuration incomplète: ..."`. Unchanged, no
   repository call (there is no e-mail to validate).
4. E-mail set, password absent (empty or whitespace-only):
   a. validate the e-mail and the display name; if either fails, raise today's
      `"Configuration incomplète: ..."` (this is today's message for this input, whatever the e-mail);
      no repository call;
   b. resolve the repository; if `has_super_admin()` return `"exists"`;
   c. otherwise raise today's `"Configuration incomplète: ..."`.
5. Both set: validate the e-mail and the display name exactly as today (same wrapping message,
   `"Configuration du super administrateur refusée: <e-mail or name error>"`); no repository call on failure.
6. Resolve the repository; if `has_super_admin()` return `"exists"`.
7. Otherwise `passwords.check_policy(password)`, wrapped exactly as today; then build the record with
   `hash_password`, call `seed_super_admin`, map `AccountConflict` to today's refusal, `True` to
   `"created"` and `False` to `"exists"`.

Why step 4a raises the "incomplète" message rather than the e-mail error: with no super administrator,
today's answer to "invalid e-mail, blank password" is "Configuration incomplète" (the half-configuration
check runs first, `service.py:163-164`); keeping it preserves R1 exactly, and the same message with a
super administrator present still refuses start-up as ruling 1 requires. Once a password is set, the
next start reports the e-mail error itself (step 5).

Rules this change guarantees, each with a test that fails if it is broken:

- **R1. When the database answers, every input with no super administrator gives today's outcome and
  today's message.** Tests: `test_seed_refuses_weak_password` (tightened to the exact message),
  `test_seed_password_policy_boundaries` (the "without" rows),
  `test_seed_empty_password_without_super_admin_is_refused`,
  `test_seed_invalid_email_is_refused_before_the_repository` (the "empty" store rows),
  `test_seed_refuses_half_configuration`, `test_seed_refuses_email_of_business_account`.
- **R2. E-mail first.** The configured e-mail and display name are validated before the repository is
  consulted on every path where an e-mail is set, blank password included; an invalid one refuses
  start-up whether or not a super administrator exists. Tests:
  `test_seed_invalid_email_is_refused_before_the_repository` (runs against `Boom()`, so any repository
  call fails the test, against a repository holding a super administrator, and against an empty one),
  `test_seed_invalid_display_name_is_refused_before_the_repository`.
- **R3. With a super administrator and a valid e-mail and name, the configured password is never
  passed to `check_policy`, `hash_password` or `verify_password`, `seed_super_admin` is not called, and
  the outcome is `"exists"`.** The only use of the password before the existence check is today's
  presence test (`bool(password.strip())`), which decides between "not configured", "half configured"
  and "configured". Test: `test_seed_ignores_configured_password_when_super_admin_exists`.
- **R4. The seed path that finds an existing super administrator emits no log record from
  `modules.identity`, and the configured value appears in no log.** Test:
  `test_seed_exists_path_logs_nothing`.
- **R5. `has_super_admin()` is read-only and agrees with `seed_super_admin`'s existence rule**
  (role-based, regardless of e-mail and `active`, for any number of super administrators) on both
  adapters. Tests: the `has_super_admin` tests in `repository_contract.py`, including a truly empty
  store whose user count is checked before and after.
- **R6. `seed_super_admin` remains the atomic authority.** If a super administrator appears between the
  read and the insert, `has_super_admin()` said `False`, `seed_super_admin` returns `False`, and the
  outcome is `"exists"` with no error. Test:
  `test_seed_reports_exists_when_super_admin_appears_after_the_read` (service level), plus the
  unchanged repository-level concurrency test `test_sql_repository.py:97-101`.
- **R7. Database precedence (accepted by the dispatcher).** Whenever an e-mail is set and the e-mail
  and name are valid, the repository is read before the password is judged. An unavailable or
  unmigrated database therefore surfaces its own error (connection error or `SchemaNotMigrated`)
  instead of the policy refusal or "Configuration incomplète". Start-up is refused in both cases.
  The service never wraps or swallows that error. Documented in the README line. Test:
  `test_seed_surfaces_database_error_before_judging_the_password`.

What "nothing else changes" means here, deliberately: e-mail and display-name validation still refuse
start-up when a super administrator exists, and password-only configuration is still refused. Only
the password's treatment moves.

Rejected: reordering without a new method (impossible: the only existence signal inserts), and
calling `seed_super_admin` with a placeholder hash (it would create an account with an unusable
password when none exists).

## Work units

### U1: Read-only `has_super_admin` on the identity repository

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `platform/modules/identity/repository.py`, `platform/modules/identity/adapters/memory.py`,
  `platform/modules/identity/adapters/sql.py`, `platform/modules/identity/tests/repository_contract.py`,
  `platform/modules/identity/tests/test_memory_repository.py`,
  `platform/modules/identity/tests/test_sql_repository.py`. Exhaustive. Six files, but the two test
  subclasses each gain only a fixture and a one-line hook.
- **Change:**
  - `repository.py`: add to the `Repository` protocol, next to `seed_super_admin`:
    `def has_super_admin(self) -> bool:` with docstring "Read only: True if any user holds super_admin,
    by the same rule as seed_super_admin (whatever the e-mail or active flag)."
  - `adapters/memory.py`: add a private `_has_super_admin(self) -> bool` returning
    `any("super_admin" in r.user.roles for r in self._users.values())`; use it inside
    `seed_super_admin` in place of the inline expression; add public `has_super_admin` that calls it
    under `self._lock`.
  - `adapters/sql.py`: add a module-level `_super_admin_exists(conn) -> bool` holding the existing scan
    (`any("super_admin" in roles for roles in conn.execute(select(users.c.roles)).scalars())`); use it in
    `seed_super_admin` (keep the advisory lock and the order there unchanged); add
    `has_super_admin(self) -> bool` as `with _migrated(), self.engine.connect() as conn: return _super_admin_exists(conn)`.
    No advisory lock on the read. No schema change, no migration.
  - `tests/repository_contract.py`:
    - Update the module docstring: subclasses provide two fixtures, `repo` (may hold setup rows) and
      `empty_repo` (a repository with no stored user at all), and implement
      `stored_user_count(self, repo) -> int`.
    - Declare `stored_user_count` on `RepositoryContract` raising `NotImplementedError`.
    - In the `# seed` section, add (users built only with `user_record`, so every stored user is one
      the domain model allows; no user combines `super_admin` with another role):
      - `test_has_super_admin_false_on_an_empty_store(self, empty_repo)`: `stored_user_count == 0`,
        `has_super_admin()` is `False`, `stored_user_count == 0` afterwards.
      - `test_has_super_admin_ignores_other_roles(self, empty_repo)`: add one `("finance",)` user and
        one `("director_general",)` user; `has_super_admin()` is `False`; `stored_user_count == 2` afterwards.
      - `test_has_super_admin_true_after_seed(self, repo)`: after `seed_super_admin(...)` is `True`,
        `has_super_admin()` is `True`.
      - `test_has_super_admin_counts_an_inactive_super_admin(self, repo)`: `add_user(user_record("s1",
        "root@example.test", ("super_admin",), active=False))`; `has_super_admin()` is `True` and
        `seed_super_admin` of another super-admin record returns `False` (same rule).
      - `test_has_super_admin_with_several_super_admins_and_emails(self, repo)`: add two
        `("super_admin",)` users under two different e-mails via `add_user`; `has_super_admin()` is
        `True`; `stored_user_count` is unchanged by the call.
  - `tests/test_memory_repository.py`: add fixture `empty_repo` returning `MemoryRepository()` and
    `stored_user_count` returning `len(repo._users)`.
  - `tests/test_sql_repository.py`, in `TestSqlRepository`: add fixture `empty_repo(self, engine)`
    returning `SqlRepository(engine)` with **no** `add_user` call, and `stored_user_count(self, repo)`
    returning `SELECT count(*) FROM identity.users` through `repo.engine`. Leave the `repo` fixture as is.
- **Tests:** the five tests above fail before (no method) and pass after, on both adapters.
- **Done when:** from `platform/`, with the test `DATABASE_URL` set,
  `pytest modules/identity/tests/test_memory_repository.py modules/identity/tests/test_sql_repository.py -rs`
  is green with no skip of the SQL class, and `lint-imports` passes.

### U2: Reorder `ensure_super_admin`, replace the pinning test, app-level tests, README

- **Module:** `platform/modules/identity` (service), `platform/app/tests`, `README.md`
- **Depends on:** U1 (calls `has_super_admin`)
- **Files:** `platform/modules/identity/service.py`, `platform/modules/identity/tests/test_service.py`,
  `platform/app/tests/test_access.py`, `README.md`. Exhaustive.
- **Change:**
  - `service.py`: rewrite the body of `ensure_super_admin` to the seven steps in the Approach. Keep the
    signature, the three outcomes, every message string and the `from None` on each re-raise. Name the
    repeated messages once as module constants (for example `_SEED_INCOMPLETE` and `_SEED_REFUSED_PREFIX`
    for `"Configuration du super administrateur refusée: "`) so the steps cannot drift. Resolve the
    repository with `repo = repo or repository()` at most once, and only after the e-mail and name
    checks have passed. No new log call.
  - `tests/test_service.py` (import `MIN_PASSWORD_LENGTH`, `MAX_PASSWORD_LENGTH`,
    `MAX_DISPLAY_NAME_LENGTH` from `modules.identity.contract`; "with a super administrator" always
    means `add_admin(repo)` beforehand):
    - Delete `test_seed_with_weak_password_is_refused_even_when_super_admin_exists`.
    - Tighten `test_seed_refuses_weak_password` to assert the exact message,
      `f"Configuration du super administrateur refusée: Le mot de passe doit contenir entre {MIN_PASSWORD_LENGTH} et {MAX_PASSWORD_LENGTH} caractères."`,
      built from the constants, not a copied literal number.
    - Add `test_seed_ignores_configured_password_when_super_admin_exists`: seed with `ADMIN_PASSWORD`
      ("created"), snapshot the record; switch the configured password to `"x" * (MIN_PASSWORD_LENGTH - 1)`;
      monkeypatch `service.passwords.check_policy`, `service.passwords.hash_password` and
      `service.passwords.verify_password` to raise `AssertionError`, and `repo.seed_super_admin` to raise
      `AssertionError`; assert the outcome is `"exists"`, the record (including its hash) equals the
      snapshot, and the repository holds one user.
    - Add `test_seed_password_policy_boundaries`, parametrized over `(length, super_admin, expected)`:
      `MIN_PASSWORD_LENGTH` without → `"created"`;
      `MIN_PASSWORD_LENGTH - 1` without → `SeedRefused` with the exact message above, repository empty;
      `MIN_PASSWORD_LENGTH` with → `"exists"`, admin record unchanged, one user;
      `MIN_PASSWORD_LENGTH - 1` with → `"exists"`, admin record unchanged, one user;
      `MAX_PASSWORD_LENGTH + 1` with → `"exists"`. Passwords are `"x" * length`, e-mail
      `"root@example.test"`.
    - Add `test_seed_empty_password_with_super_admin_exists`: parametrized over `""` and `"   "`, valid
      e-mail → `"exists"`, one user.
    - Add `test_seed_empty_password_without_super_admin_is_refused`: same two values, empty repository →
      `SeedRefused` whose message equals today's
      `"Configuration incomplète: IDENTITY_SUPERADMIN_EMAIL et IDENTITY_SUPERADMIN_PASSWORD vont ensemble."`,
      repository empty.
    - Add `test_seed_invalid_email_is_refused_before_the_repository`, parametrized over
      `password in ("", "   ", "x" * (MIN_PASSWORD_LENGTH - 1), ADMIN_PASSWORD)` and
      `store in ("boom", "with_super_admin", "empty")`, e-mail `"not-an-email"`:
      always `SeedRefused` (never `AssertionError` from `Boom`, never `"exists"`); the message equals
      the "Configuration incomplète" message for the two blank passwords, and equals
      `"Configuration du super administrateur refusée: Adresse e-mail invalide."` for the two nonblank
      ones; for the stores holding a repository, its contents are unchanged.
    - Add `test_seed_invalid_display_name_is_refused_before_the_repository`: e-mail valid,
      `superadmin_name="x" * (MAX_DISPLAY_NAME_LENGTH + 1)`, parametrized over password `""` and
      `ADMIN_PASSWORD`, `Boom()` repository → `SeedRefused`; message "Configuration incomplète" for the
      blank password, starting with `"Configuration du super administrateur refusée: "` for the other.
    - Add `test_seed_password_only_still_refused_when_super_admin_exists`: e-mail empty, password set,
      with a super administrator → `SeedRefused` with the "Configuration incomplète" message (unchanged rule).
    - Add `test_seed_exists_under_another_email`: with a super administrator (the `add_admin` e-mail),
      configured e-mail a different valid address, weak password → `"exists"`, no second account.
    - Add `test_seed_reports_exists_when_super_admin_appears_after_the_read`: a `MemoryRepository`
      subclass defined in the test that appends each call's name to a `calls` list, whose
      `has_super_admin()` returns `False` and whose `seed_super_admin(record)` returns `False` without
      storing; configured valid e-mail and `ADMIN_PASSWORD` → `"exists"`, no exception, and
      `calls == ["has_super_admin", "seed_super_admin"]` (the read happened exactly once, before the insert).
    - Add `test_seed_surfaces_database_error_before_judging_the_password`: a test-local exception
      `DatabaseDown(Exception)` and a stub repository (counting calls) whose `has_super_admin()` raises it
      and whose every other attribute raises `AssertionError`. Parametrized over password `""`,
      `"x" * (MIN_PASSWORD_LENGTH - 1)` and `ADMIN_PASSWORD`, with valid e-mail `"root@example.test"`:
      `pytest.raises(DatabaseDown)` (not `SeedRefused`, not `AssertionError`), `has_super_admin` called
      once. A further case in the same test (or a sibling test): e-mail `"not-an-email"` with each of the
      three passwords and the same stub → `SeedRefused`, and the stub was called zero times.
    - Add `test_seed_exists_path_logs_nothing`: `caplog.set_level(logging.DEBUG)`, with a super
      administrator, configured weak password with a recognisable fake value; assert `"exists"`, no record
      in `caplog.records` whose `name` starts with `"modules.identity"`, and the fake value not in `caplog.text`.
    - Add `test_seed_not_configured_with_super_admin_touches_nothing`: both empty, `Boom()` repository →
      `"not_configured"` (pins step 2 after the reorder).
  - `platform/app/tests/test_access.py`, next to the start-up tests (import `MIN_PASSWORD_LENGTH` from
    `modules.identity.contract`):
    - `test_startup_proceeds_with_weak_password_when_super_admin_exists`: `use_memory_identity`, start
      once with `DEFAULT_PASSWORD` (creates), then set `IDENTITY_SUPERADMIN_PASSWORD` to
      `"x" * (MIN_PASSWORD_LENGTH - 1)`, `get_identity_settings.cache_clear()`, start again: `/health`
      answers 200, sign-in with `DEFAULT_PASSWORD` still works, exactly one super administrator.
    - `test_startup_refuses_weak_password_without_super_admin`: fresh `use_memory_identity`, the same weak
      value with an e-mail, `pytest.raises(SeedRefused)` through `TestClient(app)`, the weak value not in
      the message, repository empty.
  - `README.md:351`: change the description cell to
    "mot de passe de ce compte (12 caractères au moins, vérifié seulement à la création) ; jamais
    versionné, ignoré (même sa longueur) si un compte `super_admin` existe déjà ; l'e-mail est vérifié
    d'abord, puis la base est lue avant le mot de passe : une base indisponible ou non migrée empêche le
    démarrage avec sa propre erreur". Keep the table shape; `test_settings_documented.py` only checks
    that the variable name appears.
- **Tests:** every "with a super administrator" weak or blank-password test raises `SeedRefused` today
  and passes after; the patched-`passwords` test reaches `check_policy` today. The race test fails today
  on its `calls` assertion alone: today's service returns `"exists"` through `seed_super_admin` but never
  calls `has_super_admin`. The database-error test fails today: with a blank or weak password today's
  service raises `SeedRefused` before any repository call, and with a valid password it never calls
  `has_super_admin` and reaches the stub's `seed_super_admin` (`AssertionError`). Its invalid-e-mail
  case passes before and after. The "without", "invalid e-mail"
  and "unchanged rule" tests pass before and after, which is the point (R1, R2): they fail if the
  reorder breaks today's behaviour.
- **Done when:** from `platform/`,
  `pytest modules/identity/tests/test_service.py app/tests/test_access.py -rs` is green, then
  `pytest modules/identity -rs` and `lint-imports`.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency |
| 2 | U2 | Calls U1's `has_super_admin`; no file shared with U1 |

## Test strategy

The spec is the user's ruling and the dispatcher's scope rulings; the tests above transcribe each
ruling as an input/outcome pair (configured e-mail validity × password length or blankness × super
administrator present or not), written against the observable outcome (`"exists"`, `"created"`, the
exact `SeedRefused` message, repository contents, captured logs, a repository that fails on any call),
not against the new order of statements. The boundary pair `MIN_PASSWORD_LENGTH` /
`MIN_PASSWORD_LENGTH - 1` is tested on both sides of the existence split.

Commands, from `platform/` with the venv `$HOME/.cache/afi-venvs/issue-106-super-admin-seed-exists-wins`,
`DATABASE_URL=postgresql+psycopg://afi:afi@localhost:5471/mvp106`, `REDIS_URL=redis://localhost:6401/4`:

- `pytest modules/identity -rs` (SQL repository contract needs Postgres; it must not skip);
- `pytest app/tests/test_access.py -rs`;
- `lint-imports`;
- `pytest -rs` for the whole suite.

No test needs AFI's data. Nothing needs browser QA: there is no screen. R7 (database precedence) is
tested at service level with a stub that raises from `has_super_admin()`; the real adapter errors
(connection failure, `SchemaNotMigrated`) are the adapter's own and covered by its existing tests.

## Edge cases

- Password exactly `MIN_PASSWORD_LENGTH` and one short, with and without a super administrator.
- Password longer than `MAX_PASSWORD_LENGTH` with a super administrator: ignored, `"exists"`.
- Empty and whitespace-only password with a valid e-mail: `"exists"` with a super administrator,
  "Configuration incomplète" without.
- Invalid e-mail (or display name) with a blank password: "Configuration incomplète", with or without a
  super administrator, repository not consulted. With a nonblank password: today's e-mail (or name)
  error, with or without a super administrator, repository not consulted.
- Password set, e-mail empty: refused in both cases (unchanged).
- Both empty: `"not_configured"` and no repository call, with or without a super administrator.
- Super administrator inactive, several super administrators, or one under another e-mail: still counts.
- Configured e-mail held by a business account, weak password, no super administrator: policy message
  first, as today (policy precedes the insert). With a super administrator: `"exists"` (as
  `seed_super_admin` already answered before its e-mail check).
- Two API processes starting at once with no super administrator: both read `False`, both reach
  `seed_super_admin`; the advisory lock lets one insert, the other gets `False` → `"exists"` (R6).
- Database unavailable or unmigrated with an e-mail set and valid: its own error refuses start-up,
  instead of the policy refusal or "Configuration incomplète" (R7, accepted).

## Project rules

- **Numbers from code.** The policy bounds stay the constants in `contract.py`; tests derive from them.
- **Humans decide.** Not touched: no award, approval, signature, notification or payment.
- **Data protection.** No model call. The change removes processing of a secret (no hash, no policy
  check when the account exists) and adds a test that the configured value is not logged. No personal
  data in the plan or tests (fake `example.test` addresses only).
- **Every model call through `inference`.** Not touched.
- **No cross-module import outside `contract.py`.** `has_super_admin` is internal to identity
  (protocol and adapters); `contract.py` does not change. The app test imports
  `modules.identity.contract` and `modules.identity.testing`, as its neighbours already do
  (`platform/app/tests/test_access.py:11-14`). `lint-imports` stays green.
- **Citations, languages.** Not touched; messages are unchanged French strings. The README line is French.

## Interaction surface

- **Callers of `ensure_super_admin`**: only `platform/modules/identity/contract.py:172-175` and the
  lifespan `platform/app/api.py:55-58`. Signature and outcomes unchanged; the lifespan now logs
  `"exists"` where it used to crash on a weak or blank configured password with a valid e-mail.
- **`Repository` protocol**: gains `has_super_admin`. Its only implementations are
  `adapters/memory.py` and `adapters/sql.py` (grep `seed_super_admin`: no other implementer, no fake in
  `app/tests`). `Boom` in `test_service.py` raises on any attribute, which is what the "touches nothing"
  and "e-mail first" tests want.
- **Repository contract**: gains the `empty_repo` fixture and the `stored_user_count` hook; both
  subclasses (memory and SQL) are updated in U1, and there is no third subclass.
- **Schema**: none. **Roles**: none. **Events and jobs**: none (only the API lifespan seeds; no worker
  or CLI call). **Screens**: none.
- **Docs**: `README.md:351` updated. `.env.example:37-40` and `docs/docker.md:34-36` say nothing about
  a weak or ignored password; left as is. The completed #7 plan is history; not edited.
- **Parallel work**: #20, #21, #23, #24 and #130 do not list identity files; `app/tests/test_access.py`
  receives two additive tests and could conflict textually only if another branch edits the same lines.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: ruling 3's "empty or missing configured value" is read as the password (e-mail set,
  password blank). Missing e-mail with a password set stays refused.
- Open blocker issues: none (#7 is closed).

## Verification

1. Quality gates from `platform/`: `lint-imports`, `pytest -rs`.
2. Real path, with Docker Compose: start the stack with a strong configured password (super
   administrator created, log line `Super administrateur: created`); stop; set
   `IDENTITY_SUPERADMIN_PASSWORD` in `.env` to a value shorter than the minimum; start again: the API
   starts, logs `Super administrateur: exists`, and sign-in works with the original password. Set the
   e-mail to an invalid value: start-up is refused. On an empty database, the short password refuses
   start-up with the policy message.
3. A regression after merge would show as the API refusing to start on a weak configured password while
   the users table already holds a `super_admin`, as an invalid configured e-mail being accepted, or as
   an argon2 hash being computed at every start.

## Out of scope

- Rotating the super administrator's password from the environment (the environment is ignored once
  the account exists; password change goes through the app).
- Any change to e-mail or display-name validation itself.
- `.env.example` and `docs/docker.md` wording.

## Design review

Round 1, both on Codex `gpt-6.1-sol`, effort `max`.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** SOUND WITH FIXES.
- **Raised and fixed:**
  - Both reports: invalid e-mail bypass. The first plan's step 4 returned `"exists"` before validating
    the e-mail when the password was blank, so an invalid e-mail with a super administrator present
    started the API; the invalid-e-mail test used a nonblank password and missed it. Now (dispatcher
    ruling 1): e-mail and display name are validated before the existence check on every path where an
    e-mail is set (step 4a, step 5); new rule R2; `test_seed_invalid_email_is_refused_before_the_repository`
    covers blank, whitespace, weak and valid passwords against `Boom()`, a store with a super
    administrator and an empty store, and a display-name twin covers the name. To keep R1 exact, the
    blank-password path raises today's "Configuration incomplète" message on an invalid e-mail.
  - Both reports: the mixed-role fixture `("finance", "super_admin")` cannot be built,
    `contract.py:33-37` forbids it. Removed (ruling 2); replaced by several super administrators under
    different e-mails, an inactive one, and other roles only.
  - Audit: the claimed race coverage did not exercise the service. Added
    `test_seed_reports_exists_when_super_admin_appears_after_the_read` (ruling 3); R6 cites it.
  - Audit: the SQL `repo` fixture always inserts a business user (`test_sql_repository.py:55-59`), so
    the "empty repository" test was not empty and the no-write check was a lookup of an unknown id.
    Added an `empty_repo` fixture and a `stored_user_count` hook to both contract subclasses (ruling 4),
    which adds `test_memory_repository.py` and `test_sql_repository.py` to U1's file list.
  - Red team: with both values set and a weak password, the new database read also precedes the policy
    check, so R1's unconditional "same message" was wrong for a down or unmigrated database. Accepted by
    the dispatcher (ruling 5): R1 now reads "when the database answers", the precedence is stated as R7,
    and the README line documents it.
- **Raised and rejected:** none.
- **Could not be checked:** Codex did not run the proposed tests (not yet written), the SQL integration
  tests, the full suite or Docker. It ran the existing identity tests and `lint-imports`, all green.

Round 2 (final), both on Codex `gpt-6.1-sol`, effort `max`.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** SOUND WITH FIXES. No blocker in either.
- **Raised and fixed:**
  - Both reports: R7 had no service test, so a change that wrapped a database error into `SeedRefused`
    would pass every listed test. Added `test_seed_surfaces_database_error_before_judging_the_password`
    (dispatcher ruling 1): a stub whose `has_super_admin()` raises a test-local `DatabaseDown`; with a
    valid e-mail and a blank, weak or valid password, that error surfaces unchanged; with an invalid
    e-mail, `SeedRefused` is raised and the stub is never called. R7 and the test strategy now cite it.
  - Both reports: the race test's "fails today" claim was false; Codex reproduced it passing on today's
    code with zero `has_super_admin` calls. The test now records calls and asserts
    `["has_super_admin", "seed_super_admin"]` (ruling 2), which fails today, and the U2 Tests paragraph
    says why.
- **Raised and accepted as is:** audit, U1 lists six files against the five-file guideline; two are a
  fixture and a hook each. Accepted by the dispatcher (ruling 3).
- **Raised and rejected:** none.
- **Could not be checked:** as in round 1. Codex ran the existing identity tests and the three import
  contracts read-only, all green; it could not run unwritten tests, SQL integration, the full suite or Docker.
