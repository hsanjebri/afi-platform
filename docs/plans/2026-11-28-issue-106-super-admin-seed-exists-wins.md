# Super admin seed: "exists wins" over a weak configured password

- **Issue:** #106
- **Status:** Draft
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
the pinning test is replaced by its opposite; nothing else in identity changes.

This is a small change. One reader traced the code; the explorer fan-out was skipped on purpose.

## Current state

All paths are relative to the worktree root.

- `platform/modules/identity/service.py:155-179`: `ensure_super_admin`. Order today:
  - presence flags from settings (`:157-159`);
  - both empty: warning, `"not_configured"`, no repository touched (`:160-162`);
  - exactly one set: `SeedRefused("Configuration incomplète: ...")` (`:163-164`), before any repository call;
  - email, display name and `passwords.check_policy(password)` in one `try`, each failure wrapped as
    `SeedRefused(f"Configuration du super administrateur refusée: {exc}")` (`:165-170`);
  - only then the repository is resolved (`:171`), the record built with
    `passwords.hash_password(password)` (`:174`) and `repo.seed_super_admin(record)` called (`:176`),
    whose `False` maps to `"exists"` (`:179`) and whose `AccountConflict` maps to a `SeedRefused` (`:177-178`).
- `platform/modules/identity/passwords.py:30-36`: `check_policy` rejects a length outside
  `[MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH]`, then a whitespace-only value. Constants are inclusive,
  `platform/modules/identity/contract.py:17-18`. `hash_password` is `passwords.py:17`,
  `verify_password` `passwords.py:21`. The service reaches all three through the module attribute
  (`service.py:8` `from modules.identity import passwords`), so tests can monkeypatch them.
- `platform/modules/identity/settings.py:10-23`: email is `str`, password `SecretStr`, both default to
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
  `platform/app/api.py:55-58`, which logs the outcome string only; an unhandled `SeedRefused` aborts start-up.
- Logging in the seed: one warning, `service.py:161`, only on "not configured". Logger name
  `modules.identity.service` (`service.py:28`).
- Tests pinning today's behaviour, `platform/modules/identity/tests/test_service.py`:
  `test_seed_not_configured_touches_nothing` (`:279`, uses `Boom`, a repository whose every attribute
  raises), `test_seed_creates_then_exists` (`:284`), `test_seed_is_idempotent` (`:293`),
  `test_seed_refuses_half_configuration` (`:306`, empty repo), `test_seed_refuses_email_of_business_account`
  (`:313`), `test_seed_refuses_weak_password` (`:321`), and the test to replace,
  `test_seed_with_weak_password_is_refused_even_when_super_admin_exists` (`:329`).
  `test_secrets_never_logged` (`:375`) seeds a weak password on a fresh repository only.
- Repository contract tests: `platform/modules/identity/tests/repository_contract.py:70-80`, run for
  memory (`test_memory_repository.py`) and SQL (`test_sql_repository.py`, needs Postgres). Helper
  `user_record(uid, email, roles, **kw)` (`repository_contract.py:23`) forwards `**kw` to `User`, so
  `active=False` works.
- App-level start-up tests, `platform/app/tests/test_access.py`: `test_startup_seeds_super_admin`
  (`:147`, two `TestClient` starts on one `use_memory_identity` repository),
  `test_startup_without_configuration_starts` (`:160`), `test_startup_refuses_half_configuration` (`:169`).
  `use_memory_identity` (`platform/modules/identity/testing.py:15-18`) patches `service.repository`.
- `README.md:351`: "mot de passe de ce compte (12 caractères au moins) ; jamais versionné, ignoré si le
  compte existe déjà".

**What does not exist**

- No read-only "does a super administrator exist" method on `Repository`, memory or SQL.
- No test that the policy check, hashing or verification is skipped; nothing patches `passwords.*`.
- No app-level test of start-up with a weak configured password, in either direction.
- No test pinning "a super administrator exists under a different e-mail than the configured one".
- No other `Repository` implementation anywhere in the repo (grep for `seed_super_admin` finds only
  the protocol, the two adapters, the service and identity's own tests).

## Approach

Add one read-only repository method, `has_super_admin() -> bool`, with exactly the existence rule
`seed_super_admin` already uses, and reorder `ensure_super_admin` so that the configured password is
looked at only after the repository has said no super administrator exists.

New order of `ensure_super_admin` (the code is the spec; messages are today's, byte for byte):

1. Read the settings and the presence flags `has_email`, `has_password` exactly as today.
2. Both absent: today's warning, return `"not_configured"`, no repository call. Unchanged.
3. Password set, e-mail absent: raise today's `"Configuration incomplète: ..."`. Unchanged, no repository call.
4. E-mail set, password absent: resolve the repository; if `has_super_admin()` return `"exists"`;
   otherwise raise today's `"Configuration incomplète: ..."`.
5. Both set: validate the e-mail and the display name exactly as today (same wrapping message).
6. Resolve the repository; if `has_super_admin()` return `"exists"`.
7. Otherwise `passwords.check_policy(password)`, wrapped exactly as today; then build the record with
   `hash_password`, call `seed_super_admin`, map `AccountConflict` and the boolean as today.

Rules this change guarantees, each with a test that fails if it is broken:

- **R1. With no super administrator, every input gives today's outcome and today's message.** Tests:
  `test_seed_refuses_weak_password` (tightened to the exact message), the boundary tests below, the
  half-configuration tests, `test_seed_refuses_email_of_business_account`.
- **R2. With a super administrator, the configured password is never passed to `check_policy`,
  `hash_password` or `verify_password`, `seed_super_admin` is not called, and the outcome is
  `"exists"`.** The only use of the password before the existence check is today's presence test
  (`bool(password.strip())`), which decides between "not configured", "half configured" and
  "configured". Test: `test_seed_ignores_configured_password_when_super_admin_exists`.
- **R3. The seed path that finds an existing super administrator emits no log record from
  `modules.identity`, and the configured value appears in no log.** Test:
  `test_seed_exists_path_logs_nothing`.
- **R4. `has_super_admin()` agrees with `seed_super_admin`'s existence rule** (role-based, regardless
  of e-mail and `active`) on both adapters. Tests in `repository_contract.py`.
- **R5. `seed_super_admin` remains the atomic authority.** `has_super_admin()` is a read before it, not
  a replacement: if a super administrator appears between the read and the insert, `seed_super_admin`
  returns `False` and the outcome is `"exists"`, as today. Covered by the unchanged
  `test_sql_repository.py:100-101` concurrency test and `test_seed_creates_then_exists`.

What "nothing else changes" means here, deliberately: e-mail and display-name validation still run
before the existence check when both values are set (an invalid e-mail refuses start-up even when a
super administrator exists, as today), and password-only configuration is still refused. Only the
password's treatment moves. See the non-blocking question below.

Rejected: reordering without a new method (impossible: the only existence signal inserts), and
calling `seed_super_admin` with a placeholder hash (it would create an account with an unusable
password when none exists).

## Work units

### U1: Read-only `has_super_admin` on the identity repository

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `platform/modules/identity/repository.py`, `platform/modules/identity/adapters/memory.py`,
  `platform/modules/identity/adapters/sql.py`, `platform/modules/identity/tests/repository_contract.py`.
  Exhaustive.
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
    `seed_super_admin` (keep the advisory lock and order there unchanged); add
    `has_super_admin(self) -> bool` as `with _migrated(), self.engine.connect() as conn: return _super_admin_exists(conn)`.
    No advisory lock on the read. No schema change, no migration.
  - `tests/repository_contract.py`, in the `# seed` section of `RepositoryContract`:
    - `test_has_super_admin_false_when_empty`: empty repository returns `False`, and the repository is
      still empty afterwards (`get_user` of any id is `None`).
    - `test_has_super_admin_ignores_other_roles`: a user with `("finance",)` only, returns `False`.
    - `test_has_super_admin_true_after_seed`: after `seed_super_admin(...)` is `True`, `has_super_admin()` is `True`.
    - `test_has_super_admin_counts_an_inactive_super_admin`: `add_user(user_record("s1", ..., ("super_admin",), active=False))`;
      `has_super_admin()` is `True` and `seed_super_admin` of another record returns `False` (same rule).
    - `test_has_super_admin_counts_a_super_admin_holding_several_roles`: roles `("finance", "super_admin")`, `True`.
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
    repeated messages once as module constants (for example `_SEED_INCOMPLETE`, and a helper or prefix
    constant for `"Configuration du super administrateur refusée: "`) so step 3 and step 4 cannot drift.
    Resolve the repository with `repo = repo or repository()` at most once. No new log call.
  - `tests/test_service.py`:
    - Delete `test_seed_with_weak_password_is_refused_even_when_super_admin_exists`.
    - Tighten `test_seed_refuses_weak_password` to assert the exact message,
      `f"Configuration du super administrateur refusée: Le mot de passe doit contenir entre {MIN_PASSWORD_LENGTH} et {MAX_PASSWORD_LENGTH} caractères."`,
      built from the constants in `modules.identity.contract` (import them), not a copied literal number.
    - Add `test_seed_ignores_configured_password_when_super_admin_exists`: seed with `ADMIN_PASSWORD`
      ("created"), snapshot the record; switch the configured password to a value one character shorter
      than `MIN_PASSWORD_LENGTH`; monkeypatch `service.passwords.check_policy`,
      `service.passwords.hash_password` and `service.passwords.verify_password` to raise
      `AssertionError`, and `repo.seed_super_admin` to raise `AssertionError`; assert the outcome is
      `"exists"`, the record (including its password hash) is equal to the snapshot and the repository
      holds one user. The app-level test below covers sign-in with the original password.
    - Add `test_seed_password_policy_boundaries`, parametrized over
      `(length, super_admin_exists, expected)`:
      `MIN_PASSWORD_LENGTH` without super admin → `"created"`;
      `MIN_PASSWORD_LENGTH - 1` without → `SeedRefused` with the exact message above, repository empty;
      `MIN_PASSWORD_LENGTH` with → `"exists"`, record unchanged;
      `MIN_PASSWORD_LENGTH - 1` with → `"exists"`, record unchanged;
      `MAX_PASSWORD_LENGTH + 1` with → `"exists"`. Build passwords as `"x" * length`. "With" means a
      super administrator added beforehand by `add_admin(repo)` (`test_service.py`, the `add_admin` helper).
    - Add `test_seed_empty_password_with_super_admin_exists`: parametrized over `""` and a
      whitespace-only value, e-mail set, `add_admin(repo)` beforehand → `"exists"`, one user.
    - Add `test_seed_empty_password_without_super_admin_is_refused`: same values, empty repository →
      `SeedRefused` whose message equals today's `"Configuration incomplète: IDENTITY_SUPERADMIN_EMAIL et IDENTITY_SUPERADMIN_PASSWORD vont ensemble."`,
      repository empty.
    - Add `test_seed_password_only_still_refused_when_super_admin_exists`: e-mail empty, password set,
      `add_admin(repo)` → `SeedRefused` with the "Configuration incomplète" message (unchanged rule).
    - Add `test_seed_invalid_email_still_refused_when_super_admin_exists`: e-mail `"not-an-email"`,
      weak password, `add_admin(repo)` → `SeedRefused` whose message starts with
      `"Configuration du super administrateur refusée: "` and contains the e-mail error, not the
      password error (unchanged rule; e-mail validation precedes the existence check).
    - Add `test_seed_exists_under_another_email`: `add_admin(repo)` (its e-mail), configured e-mail is a
      different valid address with a weak password → `"exists"`, no second account.
    - Add `test_seed_exists_path_logs_nothing`: `caplog.set_level(logging.DEBUG)`, `add_admin(repo)`,
      configured weak password with a recognisable fake value; assert `"exists"`, no record in
      `caplog.records` whose `name` starts with `"modules.identity"`, and the fake value not in `caplog.text`.
    - Add `test_seed_not_configured_with_super_admin_touches_nothing`: both empty, `Boom()` repository →
      `"not_configured"` (pins step 2 after the reorder).
  - `platform/app/tests/test_access.py`, next to the start-up tests:
    - `test_startup_proceeds_with_weak_password_when_super_admin_exists`: `use_memory_identity`, start
      once with `DEFAULT_PASSWORD` (creates), then set `IDENTITY_SUPERADMIN_PASSWORD` to
      `"x" * (MIN_PASSWORD_LENGTH - 1)`, `get_identity_settings.cache_clear()`, start again: `/health`
      answers 200, sign-in with `DEFAULT_PASSWORD` still works, exactly one super administrator.
      Import `MIN_PASSWORD_LENGTH` from `modules.identity.contract`.
    - `test_startup_refuses_weak_password_without_super_admin`: fresh `use_memory_identity`, same weak
      value with an e-mail, `pytest.raises(SeedRefused)` through `TestClient(app)`, the weak value not in
      the message, repository empty.
  - `README.md:351`: change the description cell to
    "mot de passe de ce compte (12 caractères au moins, vérifié seulement à la création) ; jamais
    versionné, ignoré (même sa longueur) si un compte `super_admin` existe déjà". Keep the table shape;
    `test_settings_documented.py` only checks that the variable name appears.
- **Tests:** every new test above fails before the change (the "with super admin" weak and empty cases
  raise `SeedRefused` today; the patched-`passwords` test reaches `check_policy`) and passes after;
  the "without super admin" and "unchanged rule" tests pass before and after, which is the point (R1).
- **Done when:** from `platform/`,
  `pytest modules/identity/tests/test_service.py app/tests/test_access.py -rs` is green, then
  `pytest modules/identity -rs` and `lint-imports`.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency |
| 2 | U2 | Calls U1's `has_super_admin`; no file shared with U1 |

## Test strategy

The spec is the user's ruling and the dispatcher's four scope rulings; the tests above transcribe each
ruling as an input/outcome pair (configured length or emptiness × super administrator present or not),
written against the observable outcome (`"exists"`, `"created"`, the exact `SeedRefused` message,
repository contents, captured logs), not against the new order of statements. The boundary pair
`MIN_PASSWORD_LENGTH` / `MIN_PASSWORD_LENGTH - 1` is tested on both sides of the existence split.

Commands, from `platform/` with the venv `$HOME/.cache/afi-venvs/issue-106-super-admin-seed-exists-wins`,
`DATABASE_URL=postgresql+psycopg://afi:afi@localhost:5471/mvp106`, `REDIS_URL=redis://localhost:6401/4`:

- `pytest modules/identity -rs` (SQL repository contract needs Postgres; it must not skip);
- `pytest app/tests/test_access.py -rs`;
- `lint-imports`;
- `pytest -rs` for the whole suite.

No test needs AFI's data. Nothing needs browser QA: there is no screen.

## Edge cases

- Password exactly `MIN_PASSWORD_LENGTH` and one short, with and without a super administrator.
- Password longer than `MAX_PASSWORD_LENGTH` with a super administrator: ignored, `"exists"`.
- Empty and whitespace-only password with an e-mail: `"exists"` with a super administrator,
  "Configuration incomplète" without.
- Password set, e-mail empty: refused in both cases (unchanged).
- Both empty: `"not_configured"` and no repository call, with or without a super administrator.
- Super administrator inactive, or holding other roles too, or under another e-mail: still counts.
- Configured e-mail held by a business account, weak password, no super administrator: policy message
  first, as today (policy precedes the insert). With a super administrator: `"exists"` (as
  `seed_super_admin` already answered before its e-mail check).
- Two API processes starting at once with no super administrator: both read `False`, both reach
  `seed_super_admin`; the advisory lock lets one insert, the other gets `False` → `"exists"` (R5).
- Behaviour shift worth knowing: with e-mail set and password empty, the seed now opens the repository
  before refusing. If the database is down, start-up fails with the database error instead of
  "Configuration incomplète". Both refuse start-up; accepted.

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
- **Citations, languages.** Not touched; messages are unchanged French strings.

## Interaction surface

- **Callers of `ensure_super_admin`**: only `platform/modules/identity/contract.py:172-175` and the
  lifespan `platform/app/api.py:55-58`. Signature and outcomes unchanged; the lifespan now logs
  `"exists"` where it used to crash on a weak configured password.
- **`Repository` protocol**: gains `has_super_admin`. Its only implementations are
  `adapters/memory.py` and `adapters/sql.py` (grep `seed_super_admin`: no other implementer, no fake in
  `app/tests`). `Boom` in `test_service.py` raises on any attribute, which is what
  `test_seed_not_configured_touches_nothing` wants.
- **Schema**: none. **Roles**: none. **Events and jobs**: none (only the API lifespan seeds; no worker
  or CLI call). **Screens**: none.
- **Docs**: `README.md:351` updated. `.env.example:37-40` and `docs/docker.md:34-36` say nothing about
  a weak or ignored password; left as is. The completed #7 plan is history; not edited.
- **Parallel work**: #20, #21, #23, #24 and #130 do not list identity files; `app/tests/test_access.py`
  receives two additive tests and could conflict textually only if another branch edits the same lines.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: should "exists wins" also cover the e-mail and display name (an invalid configured
  e-mail, or password-only configuration, while a super administrator exists)? Proceeding on scope
  ruling 4 ("nothing else in identity changes"): they still refuse start-up, pinned by
  `test_seed_invalid_email_still_refused_when_super_admin_exists` and
  `test_seed_password_only_still_refused_when_super_admin_exists`. Changing that later is a one-line
  reorder plus flipping those two tests.
- Non-blocking: ruling 3's "empty or missing configured value" is read as the password (e-mail set,
  password empty). Missing e-mail with a password set stays refused, as above.
- Open blocker issues: none (#7 is merged).

## Verification

1. Quality gates from `platform/`: `lint-imports`, `pytest -rs`.
2. Real path, with Docker Compose: start the stack with a strong configured password (super
   administrator created, log line `Super administrateur: created`); stop; set
   `IDENTITY_SUPERADMIN_PASSWORD` in `.env` to a value shorter than the minimum; start again: the API
   starts, logs `Super administrateur: exists`, and sign-in works with the original password. On an empty
   database, the same short value refuses start-up with the policy message.
3. A regression after merge would show as the API refusing to start on a weak configured password while
   the users table already holds a `super_admin`, or as an argon2 hash being computed at every start.

## Out of scope

- Rotating the super administrator's password from the environment (the environment is ignored once
  the account exists; password change goes through the app).
- Any change to e-mail or display-name validation timing (see the non-blocking question).
- `.env.example` and `docs/docker.md` wording.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before
anything is built.
