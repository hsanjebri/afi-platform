# Identity, complete: authenticator codes, lockout, reset, sign-in log, invite emails

- **Issue:** #15 (kata `f9s1`, already claimed by the dispatching session)
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/identity`, `platform/kernel` (new `mail.py`), `platform/app`
  (`access.py`, `cli.py`, two test files), `platform/conftest.py`, `platform/pyproject.toml`, `web/`,
  `scripts/docker/` (smoke), `.env.example`, `README.md`
- **Plan item:** S2-05 (phase 2, wave 3)
- **Base:** `origin/main` at `03bf735` (dispatcher's decision)
- **Branch / worktree:** `issue-15-identity-totp-lockout-invite-email`,
  `AFI-wt/issue-15-identity-totp-lockout-invite-email`
- **Date:** 2026-11-29

## Context

Identity (#7, closed) gives invite-only accounts, argon2 passwords, cookie sessions, roles and a
fail-closed route guard. Accounts can be guessed at without limit, nobody can see who signed in, the
super administrator signs in with a password alone, and an invitation reaches its recipient only if the
super admin copies a link from an API response and hands it over. Issue #15 (plan item S2-05)
completes it: 6-digit authenticator codes, lockout after 5 failed attempts, authenticator reset, a
sign-in log, and invitations sent by e-mail.

**Done when** (issue text): "The full invite flow works without copying the link from the screen."

**Rulings of the decision-maker (issue comment, 29 Nov 2026), binding on this plan:**

- **15-1.** Accounts holding `super_admin` must enrol a 6-digit RFC 6238 authenticator and give a code
  at every sign-in. Business roles keep e-mail and password.
- **15-2.** Invitations go out through a generic SMTP sender configured in `.env` only (host, port,
  user, password, sender address, TLS). No mail catcher in Compose. Without SMTP settings the
  invitation is still created and the API says it was not sent.
- **15-3.** Built through the `/work-issue` pipeline.

The repository is public: no real address, key or secret appears in this plan, the tests or the docs;
examples use `example.test` addresses and keys generated at test time.

## Current state

Paths relative to `platform/` unless they start with `web/`, `scripts/` or a repo-root file. Read on the
worktree at `03bf735`.

**Identity back end**

- `modules/identity/contract.py:15`: `PLANNED = ["authenticate_api_key"]`, the only stub
  (`service.py:103`). Everything else is implemented.
- `modules/identity/contract.py:41` `User(id, display_name, email, roles, active)`; `:103`
  `SessionGrant(token, user, expires_at)`; `:109` `IssuedInvitation(invitation, token, link)`;
  `:118` `login(email, password, *, now=None) -> SessionGrant`; `:160` `invite(...)`; `:204` `health()`.
- `modules/identity/service.py:67-84` `login`: unknown or inactive account runs
  `passwords.verify_dummy` (`:72`) and raises `NotAuthenticated(_BAD_CREDENTIALS)` (`:73`); a wrong
  password raises the same (`:75`); then `repo.add_session(...)` (`:81`). One step, no counter, no
  lock, no record of the attempt.
- `modules/identity/service.py:87-96` `authenticate`: session exists, not expired, user active.
- `modules/identity/service.py:120-139` `invite`: super-admin check, e-mail normalised, roles from
  `BUSINESS_ROLES`, invitation stored, returns `IssuedInvitation(..., link=f"{settings.invite_url}#{token}")`
  (`:139`). Nothing is sent.
- `modules/identity/service.py:155-161` `ensure_super_admin`, called from the API lifespan
  (`app/api.py:64-65`). `:28` `log = logging.getLogger(__name__)`; `:161` the only log call.
- `modules/identity/service.py:35` `repository()` builds `SqlRepository()`; tests monkeypatch it
  (`testing.py:15` `use_memory_identity`).
- `modules/identity/repository.py:10,16,22` `UserRecord`, `InvitationRecord`, `SessionRecord`;
  `:29-57` the `Repository` protocol (11 methods, none for counters, challenges or events).
- `modules/identity/adapters/sql.py:24-54` tables `users`, `invitations`, `sessions`; `:67` `_migrated()`
  maps `UndefinedTable` to `SchemaNotMigrated`; `:128` the seed takes
  `pg_advisory_xact_lock(hashtext('identity.seed_super_admin'))`; writes use `engine.begin()`.
- `modules/identity/adapters/memory.py`: `MemoryRepository`, one `threading.Lock`, dicts by id/hash.
- `modules/identity/migrations/identity_0002_accounts.py`: the three tables; next revision is
  `identity_0003`.
- `modules/identity/adapters/http.py:37` `LoginIn(email, password)` (bodies use `extra="forbid"`);
  `:60-66` `InvitationOut(..., token, link)`; `:110-121` `POST /auth/login` sets `afi_session`
  (`:117`) with `httponly`, `samesite="lax"`, `secure=settings.cookie_secure`; `:139`
  `POST /auth/invitations/accept` (201, no session opened); `:152-165` `POST /admin/invitations` returns
  `token` and `link` (`:163-164`), the "copy the link" flow; `:168` `redacted_validation_error`.
- `modules/identity/passwords.py:39` `verify_dummy`, `:47` `hash_token` (SHA-256 hex).
- `modules/identity/settings.py:12-21` `IdentitySettings`, prefix `IDENTITY_`, 7 fields;
  `:21` `invite_url = "http://localhost:3000/invitation"`.
- `modules/identity/testing.py:37-44` `signed_in_client` calls `contract.login` and sets the cookie;
  it is used by about 22 app test files, three of them parametrised with `super_admin`
  (`app/tests/test_api_briefing.py:78`, `test_api_conversation.py:73`, `test_api_voice.py:47`).
- `modules/identity/tests/test_settings_documented.py:21` `assert len(names) == 7`; every
  `IDENTITY_*` must appear in `.env.example` and `README.md`.
- `modules/identity/tests/test_service.py:375` `test_secrets_never_logged` (caplog at DEBUG, asserts no
  password or token in logs or error text).

**Guard and route matrix**

- `app/access.py:63-67`: the five identity routes in `POLICY` (`/auth/login` and
  `/auth/invitations/accept` `PUBLIC`, `/auth/me` and `/auth/logout` `ANY_SESSION`,
  `/admin/invitations` `{super_admin}`); unlisted routes are denied; `:175` `request.state.user`.
- `app/tests/test_access.py:24-27` `IDENTITY_ROUTES`; `:62` `NON_PUBLIC_NON_ADMIN`; `:214-218` identity
  rows of `LITERAL_MATRIX`; `:284` `LITERAL_ROLE_ROUTES` excludes `/admin/invitations`; `:290`
  `assert len(LITERAL_MATRIX) == len(POLICY) == 99 + 5 + 1 + 2`; `:346` super admin creates an
  invitation (201).

**Other**

- No e-mail sending anywhere in the repository (no `smtplib`, no `email.message` outside
  `ops_tests/test_smoke.py`).
- `proc_contracts/adapters/telegram.py:25,73,131` is the outbound-sender prior art: settings class with
  `SecretStr`, a sender object, `from_settings()` returning `None` when unconfigured, failure messages
  keeping only the exception class (`:96`); `proc_contracts/adapters/fake_notifier.py:5` the fake.
- `conftest.py:45-46` blanks `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_IDS` so tests never send.
- `kernel/tests/test_migrations_all.py:42` `"identity": {"alembic_version", "users", "invitations", "sessions"}`.
- `app/cli.py:261` argparse subcommands (`import-afi`, `ack`, `audit`, ...); no identity command.
- `pyproject.toml`: `argon2-cffi` but no `cryptography`, `pyotp` or `qrcode`; no lock file;
  `Dockerfile:24` `pip install -e .`. Import-linter: identity may import `kernel` and other modules'
  `contract.py` only.
- `docker-compose.yml`: the `x-platform` anchor gives `api`, `worker`, `migrate`, `voice` the whole
  `.env` (`env_file`), so new `SMTP_*` and `IDENTITY_*` variables need no Compose edit.
- `scripts/docker/smoke_pages.py:229-231` `_login` expects 200 and an `afi_session` cookie;
  `:240-253` the smoke signs in **as the super admin**, creates an invitation and reads `token` from
  the response. `scripts/docker/smoke.sh:266-278` writes the phase-B env; `:315` expects exactly 11
  `PASS` lines; `:320-323` forbidden log patterns. CI's `images` job runs it.

**Web**

- `web/app/[locale]/sign-in/actions.ts:11` `SignInState = { error: "invalid" | "unavailable" | null }`;
  `:18-32` `signIn` calls `backend().login`, stores the API token in its own HttpOnly cookie
  `afi_web_session` (`web/lib/auth/cookie.ts:2`), redirects with `landingPath` (super admin lands on
  `/{locale}/admin`).
- `web/lib/auth/types.ts:3` `LoginResult` = ok | invalid | unavailable; `:12-13` `AuthBackend`
  (login, me, logout). `web/lib/auth/api.ts:22` private `tokenFrom`, `:42-55` `login` maps
  400/401/403/422 to invalid, anything else to unavailable. `web/lib/auth/dev.ts`: dev accounts for
  `AUTH_MODE=dev`, refused in production.
- `web/lib/api.ts`: server-only `apiGet`/`apiPost`, forwards `afi_session` from the web cookie; "the
  browser never calls the API directly".
- `web/proxy.ts:19` matcher `["/", "/(fr|ar)/:path*", "/(rassed|dalila|admin|sign-in)/:path*"]`;
  `web/i18n/routing.ts` `localePrefix: "always"`, locales `fr`, `ar`.
- `web/app/[locale]/(admin)/admin/page.tsx:5` a one-line placeholder.
- `web/tests/i18n.test.ts`: fr and ar have identical keys, no empty message, every Arabic message
  contains Arabic script, `:63` sign-in error codes listed by hand, `:70` reads
  `platform/modules/identity/contract.py` to compare roles.
- Tests: vitest, `environment: "node"`, static rendering with `renderToStaticMarkup`
  (`web/tests/briefing-form.test.tsx`), fetch injected (`web/tests/auth.test.ts`). No QR library in
  `web/package.json`.

**What does not exist**

- No TOTP code, secret storage, enrolment, challenge (half-signed-in) state or code field, in the back
  end or the web.
- No failed-attempt counter or lock columns; no sign-in log table, model or route.
- No authenticator reset anywhere (route, contract or CLI); no user-list or user-admin route.
- No SMTP sender, settings, fake or test; `IssuedInvitation` has no delivery status.
- No web page at `/invitation` or `/{locale}/invitation` (the default `IDENTITY_INVITE_URL` 404s), no
  enrolment page, no admin screen, no admin API helper in `web/lib`.
- No at-rest encryption helper and no `cryptography` dependency.

## Approach

### Shape

Everything stays in the identity module behind its contract, plus one generic, module-free SMTP
sender in `kernel/mail.py` (kernel is shared infrastructure and later notifications can reuse it;
kernel imports no module). The web gets four small screens on the existing server-action pattern.
No new cross-module import: identity imports only `kernel`.

### Two-step sign-in for the super admin (ruling 15-1)

`contract.login(email, password)` now returns `SessionGrant | ChallengeGrant`:

- business role, correct password: `SessionGrant`, as today;
- `super_admin`, correct password: never a session. A `ChallengeGrant(token, step, user_id, expires_at)`
  with `step = "code"` when enrolled, `"enrol"` when not. The challenge is a random token
  (`secrets.token_urlsafe(32)`), stored as SHA-256 in a new table `identity.sign_in_challenges`,
  valid `IDENTITY_CHALLENGE_TTL_MINUTES` (default 5), single use; a new challenge deletes the user's
  older ones.
- `verify_code(challenge_token, code)` → `SessionGrant` for a `code` challenge;
- `enrolment(challenge_token)` → `Enrolment(secret, otpauth_uri, account, issuer)` for an `enrol`
  challenge (the secret was generated when the challenge was created and is stored encrypted on the
  challenge row); `confirm_enrolment(challenge_token, code)` checks the code against that secret, moves
  the encrypted secret onto the user, marks the user enrolled and opens the session, in one
  transaction.

A separate challenge table (not a flag on `sessions`) means no code path that reads sessions can ever
mistake a half-signed-in state for a session.

HTTP: `POST /auth/login` answers **200 + `afi_session`** (unchanged body, `UserOut`) for a session, or
**202** with body `{"step": "code"|"enrol", "expires_at": ...}` and an HttpOnly cookie
`afi_challenge` (`SameSite=Lax`, `Path=/auth`, `Max-Age` = challenge TTL, `Secure` per
`IDENTITY_COOKIE_SECURE`). New routes, all `PUBLIC` in `POLICY` because the caller has no session yet
(the challenge cookie is the credential): `POST /auth/login/code` `{code}`, `GET /auth/enrolment`,
`POST /auth/enrolment` `{code}`. Success sets `afi_session` and deletes `afi_challenge`.

**TOTP** (stdlib only, `modules/identity/totp.py`): RFC 4226 HOTP with HMAC-SHA1, RFC 6238 time steps
of 30 s, 6 digits, a 20-byte random secret shown as unpadded base32. A code is accepted for the current
step or one step either side (±30 s of clock drift), only if its step is **strictly greater** than the
user's last accepted step (no replay). Input is normalised: spaces removed, Arabic-Indic (U+0660-0669)
and Eastern Arabic-Indic (U+06F0-06F9) digits mapped to ASCII, then exactly `[0-9]{6}`; comparison uses
`hmac.compare_digest` over every step of the window. The enrolment screen shows the base32 key in
groups of four and an `otpauth://totp/...` link (`issuer=AFI`, `algorithm=SHA1`, `digits=6`,
`period=30`). No QR image: no QR library exists on either side and a dependency in `web/` needs a
lockfile change (setup work); manual key entry works in every authenticator app (recorded under Out
of scope).

**Secret at rest: AES-256-GCM with a key from `.env`, via `cryptography` (new dependency, edit to
`pyproject.toml` only).** Justification: a TOTP secret cannot be hashed (the server must compute
codes from it); stored in clear, any database dump or backup would let its holder mint codes and
defeat the second factor that exists precisely for a stolen password. The standard library has no
authenticated cipher, and a home-made construction from `hmac` is rolling our own crypto. `cryptography`
is the reference Python library, ships wheels for 3.12, and is most likely already installed in dev and
CI as a dependency of `trustme`. Format: `"v1." + urlsafe_b64(nonce12 || ciphertext+tag)`, associated
data `b"identity.totp:" + user_id` (so a ciphertext copied onto another account does not decrypt).
Key: `IDENTITY_TOTP_KEY`, urlsafe base64 of exactly 32 bytes (generation command in `.env.example`).
A missing or malformed key, or a secret that no longer decrypts (key changed), raises
`AuthenticatorUnavailable`: HTTP 503 "Codes d'authentification indisponibles : configuration à
vérifier." It is reachable only after a correct super-admin password, the API still starts, and
business roles are unaffected. Recovery after a key change is the reset command below.

Existing super-admin sessions were opened without a code: migration `identity_0003` deletes them, and
`authenticate()` refuses a session whose user holds `super_admin` but is not enrolled (defence in depth).

### Lockout (all accounts)

`MAX_FAILED_SIGN_INS = 5` (contract constant, the issue's number). Each wrong password **and** each
wrong code increments the account's `failed_sign_ins`; a completed sign-in (session issued) resets it to
0. The failure that brings the count to 5 sets `locked_until = now + IDENTITY_LOCKOUT_MINUTES`
(default 15) and resets the count to 0, in one atomic statement (SQL `UPDATE ... SET ... CASE ...
RETURNING`, memory under its lock). Locking also deletes the user's challenges. While
`now < locked_until`, every sign-in for that account is refused, even with the right password, and does
not extend the lock; at `now == locked_until` it is open again. A locked account gets **the same
refusal** as a wrong password (401 "Identifiants invalides.", same argon2 cost), so the lock reveals
neither the account nor its state; the web message says "incorrect, or account temporarily locked".
The lock is temporary on purpose: a permanent lock would let anyone who knows the super admin's address
lock out the only account that can administer.

### Authenticator reset

Under 15-1 the only accounts holding an authenticator are super admins, and the seed creates exactly
one. "The super admin resets an authenticator" therefore has no other account to act on in the app, and
a super admin who lost the device cannot sign in to press a button. The reset ships as an **operator
command**: `python -m app.cli reset-authenticator --email <address>` (whoever can run it already
holds the server and its `.env`). It clears the account's authenticator, failed count and lock, and
deletes its sessions and challenges; the next sign-in enrols again. It is logged in the sign-in log
(`authenticator_reset`). An in-app button is a non-blocking question below.

### Sign-in log

New table `identity.sign_in_events` (insert-only: the repository has no update or delete for it):
`id`, `at`, `user_id` (nullable), `outcome`, `account_locked` (true when this event caused the lock).
Outcomes (`SignInOutcome` literal in the contract): `signed_in`, `code_requested`, `password_failed`,
`code_failed`, `unknown_account`, `inactive_account`, `refused_locked`, `enrolled`,
`authenticator_reset`, `signed_out`. **It never stores what was typed**: an attempt on an unknown
address records `user_id = NULL` and no address at all, because that field can hold a mistyped
password. No IP or user agent either (the API sees the web server, not the person; personal data with no
use yet). `GET /admin/sign-ins?limit=&user_id=` (`{super_admin}`) returns newest first, `limit` 1..500
(default 100), each row joined with the account's e-mail for display.

### Invitations by e-mail (ruling 15-2)

`kernel/mail.py`: `MailSettings` (`SMTP_HOST`, `SMTP_PORT` default 587, `SMTP_USER`,
`SMTP_PASSWORD` secret, `SMTP_FROM`, `SMTP_TLS` = `starttls` (default) | `ssl` | `none`,
`SMTP_TIMEOUT_SECONDS` default 10); `SmtpMailer.send(to, subject, body)` with `smtplib`
(`SMTP` + `starttls(context=ssl.create_default_context())`, or `SMTP_SSL`), `login` only when a user is
set, `EmailMessage` (refuses CR/LF in headers); `default_mailer()` returns `None` when host or sender
is blank, **or when a user is set with `SMTP_TLS=none`** (credentials are never sent in clear);
`RecordingMailer` for tests. Every failure raises `MailFailed` whose message is only the exception class
name: smtplib errors can carry the server's reply, which may echo the recipient.

`invite()` stores the invitation **first**, then sends a plain-text French and Arabic message holding
the link and the expiry date, synchronously (bounded by the timeout). `IssuedInvitation.delivery` is
`sent`, `not_configured` or `failed`; a send failure never fails the request and never rolls back the
invitation. `POST /admin/invitations` returns `delivery`, and returns `token` and `link` **only when
the e-mail was not sent** (null when `sent`), so the link leaves the server only by e-mail when e-mail
works, and the super admin still has a fallback when it does not.

`IDENTITY_INVITE_URL` default becomes `http://localhost:3000/fr/invitation`; the web proxy also learns
`/invitation` so existing `.env` files with the old value are redirected to `/fr/invitation` by
next-intl (browsers keep the fragment across a redirect without one).

### Web (in scope, because the Done-when and ruling 15-1 need it)

- **Sign-in** handles the challenge: the server action keeps the API's challenge token in an HttpOnly
  web cookie `afi_web_challenge` (`Max-Age` from `expires_at`) and redirects to
  `/{locale}/sign-in/code` or `/{locale}/sign-in/enrol`. Without this the super admin cannot sign in to
  the web at all once 15-1 lands.
- **Enrolment** page: base32 key in groups of four, `otpauth://` link, code field.
- **Invitation** page `/{locale}/invitation`: a client component reads `location.hash`, removes it from
  the address bar (`history.replaceState`), and posts token, display name and password (twice) through a
  server action; success redirects to sign-in with a notice.
- **Admin** page replaces the placeholder: invitation form (address, business-role checkboxes) showing
  "sent", "not sent: e-mail not configured" or "not sent: delivery failed" with the link as fallback,
  and the sign-in log table (last 50).

Moved out, with reasons, under **Out of scope**: user list, deactivation and role editing; an in-app
reset button; QR code; password reset by e-mail.

### Rules (each has a test that fails if it is broken)

| # | Rule | Test |
| --- | --- | --- |
| R1 | `login` never returns a `SessionGrant` for an account holding `super_admin`; a session for such an account exists only after a valid code or a confirmed enrolment. | `modules/identity/tests/test_two_step.py::test_super_admin_password_alone_never_opens_a_session`, `::test_code_opens_the_session` |
| R2 | `authenticate` refuses a session of a `super_admin` who is not enrolled; migration `identity_0003` deletes pre-existing super-admin sessions. | `test_two_step.py::test_unenrolled_super_admin_session_is_refused`, `test_sql_repository.py::test_migration_drops_super_admin_sessions` |
| R3 | TOTP matches RFC 4226 and RFC 6238 test vectors; a code is accepted for steps t-1, t, t+1 and refused for t-2 and t+2; a code whose step is not strictly greater than the last accepted step is refused (replay). | `tests/test_totp.py::test_rfc4226_vectors`, `::test_rfc6238_vectors`, `::test_window_boundaries`, `test_two_step.py::test_code_cannot_be_replayed` |
| R4 | A challenge is single use, valid strictly before `expires_at`, refused at and after it, and a new challenge invalidates the user's older ones. | `test_two_step.py::test_challenge_expiry_boundary`, `::test_new_challenge_replaces_old`, `repository_contract.py::test_challenge_is_single_use` |
| R5 | Four consecutive failures leave the account open; the fifth locks it for `IDENTITY_LOCKOUT_MINUTES`; wrong codes count like wrong passwords; a completed sign-in resets the count. | `tests/test_lockout.py::test_fifth_failure_locks`, `::test_four_failures_then_success_resets`, `::test_wrong_codes_count` |
| R6 | While locked, even the right password is refused with the same message and status as a wrong one, and does not extend the lock; at `locked_until` exactly the account opens. | `test_lockout.py::test_locked_refusal_is_uniform`, `::test_lock_boundary` |
| R7 | Under concurrent wrong attempts the count never skips the lock: N parallel failures on a 0 count lock the account exactly once. | `test_sql_repository.py::test_concurrent_failures_lock_once` |
| R8 | The TOTP secret is stored only encrypted (AES-GCM, bound to the user id); a ciphertext moved to another user, a tampered ciphertext or a wrong key does not decrypt; a missing key gives `AuthenticatorUnavailable` (503), never a session and never a crash at startup. | `tests/test_secretbox.py::test_round_trip_and_tamper`, `::test_other_user_cannot_decrypt`, `repository_contract.py::test_totp_secret_never_stored_in_clear`, `test_two_step.py::test_missing_key_is_unavailable` |
| R9 | Every sign-in attempt that reaches the service writes exactly one sign-in event with the right outcome; an attempt on an unknown address stores no address and no typed text. | `test_lockout.py::test_every_attempt_is_logged` (parametrised over outcomes), `::test_unknown_account_stores_nothing_typed` |
| R10 | The sign-in log is readable only by an active super admin, newest first, `limit` bounded 1..500. | `test_service.py::test_list_sign_ins_requires_super_admin`, `app/tests/test_access.py` matrix rows |
| R11 | An invitation is created whether or not the e-mail goes out; `delivery` is `sent`, `not_configured` or `failed`; a send exception never fails the request; `token` and `link` are returned only when not sent. | `test_service.py::test_invitation_delivery_states`, `test_http.py::test_invitation_hides_link_when_sent` |
| R12 | SMTP: STARTTLS by default, `SMTP_SSL` for `ssl`, no login without TLS (a user with `SMTP_TLS=none` means not configured); failure messages carry only the exception class. | `kernel/tests/test_mail.py::test_starttls_default`, `::test_ssl_mode`, `::test_no_credentials_without_tls`, `::test_failure_message_is_class_only` |
| R13 | No password, code, TOTP secret, challenge token, session or invitation token, SMTP password or e-mail body appears in a log line, an error message or a validation error. | `test_service.py::test_secrets_never_logged` (extended), `test_http.py::test_errors_do_not_echo_secrets` (extended to code bodies), `kernel/tests/test_mail.py::test_secrets_never_logged` |
| R14 | Responses that carry a challenge, an enrolment secret or a session are `Cache-Control: no-store`. | `test_http.py::test_sensitive_responses_are_not_cached` |
| R15 | The reset command clears the authenticator, the count and the lock, deletes sessions and challenges, and logs `authenticator_reset`. | `app/tests/test_cli_reset_authenticator.py::test_reset_forces_reenrolment` |

## Work units

All Python paths are under `platform/`. Tests run per module (the machine is short of RAM): never the
whole suite. No unit installs anything, creates an environment or starts a service.

### U0: identity contract additions

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `modules/identity/contract.py`, `modules/identity/tests/test_contract.py`
- **Change:**
  - Constants: `MAX_FAILED_SIGN_INS = 5`, `TOTP_DIGITS = 6`, `TOTP_PERIOD_SECONDS = 30`,
    `TOTP_DRIFT_STEPS = 1`, `TOTP_ISSUER = "AFI"`, `CHALLENGE_COOKIE = "afi_challenge"`,
    `MAX_SIGN_IN_LOG_LIMIT = 500`.
  - Types: `ChallengeStep = Literal["code", "enrol"]`;
    `ChallengeGrant(token: str, step: ChallengeStep, user_id: str, expires_at: AwareDatetime)`;
    `Enrolment(secret: str, otpauth_uri: str, account: str, issuer: str)`;
    `SignInOutcome = Literal["signed_in", "code_requested", "password_failed", "code_failed",
    "unknown_account", "inactive_account", "refused_locked", "enrolled", "authenticator_reset",
    "signed_out"]` (one literal per line or on one line, but as a single `Literal[...]` the web test can
    parse with a regex, like `Role`);
    `SignInEvent(id: str, at: AwareDatetime, user_id: str | None, email: str | None,
    outcome: SignInOutcome, account_locked: bool = False)`;
    `InvitationDelivery = Literal["sent", "not_configured", "failed"]`;
    `IssuedInvitation` gains `delivery: InvitationDelivery = "not_configured"` (default keeps the current
    service valid until U4); `ResetOutcome = Literal["reset", "not_enrolled"]`.
  - Error: `AuthenticatorUnavailable(IdentityError)` ("TOTP key missing or secret unreadable").
  - `login` return annotation becomes `SessionGrant | ChallengeGrant`, docstring states R1.
  - New thin wrappers (lazy `from modules.identity import service`, same style as `:118`):
    `verify_code(challenge_token: str, code: str, *, now=None) -> SessionGrant`,
    `enrolment(challenge_token: str, *, now=None) -> Enrolment`,
    `confirm_enrolment(challenge_token: str, code: str, *, now=None) -> SessionGrant`,
    `reset_authenticator(email: str, *, now=None) -> ResetOutcome`,
    `list_sign_ins(requested_by: str, *, user_id: str | None = None, limit: int = 100) -> list[SignInEvent]`.
  - Update the module docstring (two-step sign-in for super admins, lockout, sign-in log).
- **Tests:** `test_contract.py::test_sign_in_models` (`SignInEvent` refuses an unknown outcome;
  `ChallengeGrant` refuses an unknown step; `IssuedInvitation` defaults to `not_configured`),
  `::test_new_functions_are_exposed` (the five names exist and are callable), `::test_lockout_constant_is_five`.
  Keep the existing assertions about `PLANNED`.
- **Done when:** `cd platform && pytest modules/identity/tests/test_contract.py -rs` is green.

### U1: TOTP and secret box (pure functions)

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `modules/identity/totp.py` (new), `modules/identity/secretbox.py` (new),
  `modules/identity/tests/test_totp.py` (new), `modules/identity/tests/test_secretbox.py` (new),
  `pyproject.toml` (add `"cryptography>=42"` to `[project].dependencies`, nothing else)
- **Change:**
  - `totp.py` (stdlib only, no import from the rest of identity):
    `new_secret() -> bytes` (20 bytes, `secrets.token_bytes`); `to_base32(secret) -> str` (unpadded,
    upper case); `hotp(secret: bytes, counter: int, digits: int = 6) -> str` (RFC 4226, HMAC-SHA1,
    dynamic truncation, zero-padded); `step_of(at: datetime, period: int = 30) -> int`
    (`floor(at.timestamp() / period)`, `at` must be aware); `normalise(code: str) -> str | None`
    (remove ASCII spaces, map U+0660-0669 and U+06F0-06F9 to `0-9`, return only if
    `re.fullmatch(r"[0-9]{6}")`); `match(secret, code, at, *, after_step: int | None, drift: int = 1,
    period: int = 30) -> int | None` (returns the matching step in `[t-drift, t+drift]` that is
    `> after_step`, comparing every candidate with `hmac.compare_digest`, no early exit);
    `provisioning_uri(secret, account, issuer) -> str`
    (`otpauth://totp/{quote(issuer)}:{quote(account)}?secret=...&issuer=...&algorithm=SHA1&digits=6&period=30`).
  - `secretbox.py`: `parse_key(value: str) -> bytes | None` (urlsafe base64, padding optional,
    exactly 32 bytes, else `None`); `encrypt(key: bytes, plaintext: bytes, *, aad: bytes) -> str`
    (`AESGCM`, 12-byte random nonce, `"v1." + urlsafe_b64(nonce + ct)`); `decrypt(key, token, *, aad)
    -> bytes` raising `SecretUnreadable(ValueError)` with a constant message on any failure (bad prefix,
    bad base64, `InvalidTag`). Never logs.
- **Tests:**
  - `test_totp.py::test_rfc4226_vectors`: secret `b"12345678901234567890"`, counters 0..9 give
    `755224 287082 359152 969429 338314 254676 287922 162583 399871 520489`.
  - `::test_rfc6238_vectors`: same secret, `digits=8`, T=59 → `94287082`, 1111111109 → `07081804`,
    1111111111 → `14050471`, 1234567890 → `89005924`, 2000000000 → `69279037`,
    20000000000 → `65353130`.
  - `::test_step_boundaries`: 29.999 s → step 0, 30 s → 1.
  - `::test_window_boundaries`: codes of t-1, t, t+1 match; t-2, t+2 do not; `after_step = t` refuses
    t and t-1 and accepts t+1.
  - `::test_normalise`: accepts `"123 456"`, Arabic-Indic and Eastern Arabic-Indic six-digit strings;
    refuses 5 and 7 digits, letters, empty, and other Unicode digits (e.g. full-width).
  - `::test_provisioning_uri` (parse it back: scheme, label, every parameter; an address with `+` is
    escaped).
  - `test_secretbox.py::test_round_trip_and_tamper` (flip one byte → `SecretUnreadable`),
    `::test_other_user_cannot_decrypt` (other `aad`), `::test_wrong_key`, `::test_parse_key`
    (31, 32, 33 bytes; garbage), `::test_nonce_differs` (two encryptions of the same plaintext differ).
- **Done when:** `cd platform && pytest modules/identity/tests/test_totp.py modules/identity/tests/test_secretbox.py -rs`
  is green (needs `cryptography` in the provided environment; if absent the dispatching session
  installs it, the unit does not).

### U2: SMTP sender, identity settings, documentation

- **Module:** `platform/kernel`, `platform/modules/identity` (settings only), repo-root docs
- **Depends on:** none
- **Files:** `kernel/mail.py` (new), `kernel/tests/test_mail.py` (new),
  `modules/identity/settings.py`, `modules/identity/tests/test_settings_documented.py`,
  `conftest.py` (platform root), `../.env.example`, `../README.md`
- **Change:**
  - `kernel/mail.py`: `MailSettings(BaseSettings)` with `env_prefix="SMTP_"`,
    `env_file=REPO_ROOT / ".env"`, `extra="ignore"`, `hide_input_in_errors=True`; fields `host: str = ""`,
    `port: int = Field(587, ge=1, le=65535)`, `user: str = ""`, `password: SecretStr = SecretStr("")`,
    `from_address: str = Field("", validation_alias="SMTP_FROM")`,
    `tls: Literal["starttls", "ssl", "none"] = "starttls"`,
    `timeout_seconds: float = Field(10, ge=1, le=60)`; `get_mail_settings()` with `lru_cache`.
    `class Mailer(Protocol): def send(self, to: str, subject: str, body: str) -> None`.
    `class MailFailed(RuntimeError)`. `SmtpMailer(settings)`: builds an `EmailMessage` (From, To,
    Subject, plain-text UTF-8 body), connects with `smtplib.SMTP(host, port, timeout=...)` then
    `starttls(context=ssl.create_default_context())` for `starttls`, or `smtplib.SMTP_SSL(..., context=...)`
    for `ssl`, plain for `none`; `login(user, password)` only when `user`; `send_message`; `quit`
    in `finally`. Any exception (including `smtplib.SMTPException`, `OSError`, `ssl.SSLError`) becomes
    `MailFailed(type(exc).__name__)`. `default_mailer() -> Mailer | None`: `None` when `host` or
    `from_address` is blank, or when `user` is set with `tls == "none"` (one `log.warning` naming the
    variables, never their values). `RecordingMailer(fail: bool = False)` keeping `.sent: list[tuple[str,
    str, str]]` and raising `MailFailed("RecordingMailer")` when `fail`. Kernel imports no module.
  - `modules/identity/settings.py`: add `totp_key: SecretStr = SecretStr("")`,
    `lockout_minutes: int = Field(15, ge=1, le=1440)`,
    `challenge_ttl_minutes: int = Field(5, ge=1, le=15)`; property `totp_key_bytes -> bytes | None`
    (the key decoded exactly as `secretbox.parse_key` does: urlsafe base64, 32 bytes; implement it
    locally with `base64` so this unit does not depend on U1); change the `invite_url` default to
    `http://localhost:3000/fr/invitation`.
  - `test_settings_documented.py`: count 7 → 10; add `IDENTITY_TOTP_KEY` to the list that must be blank
    in `.env.example`.
  - `conftest.py`: next to `:45-46`, `os.environ["SMTP_HOST"] = ""` and `os.environ["SMTP_USER"] = ""`
    with the same kind of comment (the suite never sends a real e-mail whatever a developer `.env`
    holds).
  - `../.env.example`: under the identity block, `IDENTITY_TOTP_KEY=` (with a French comment and the
    generation command `python -c "import base64,secrets;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`),
    `IDENTITY_LOCKOUT_MINUTES=15`, `IDENTITY_CHALLENGE_TTL_MINUTES=5`, `IDENTITY_INVITE_URL` changed to
    `http://localhost:3000/fr/invitation`; a new SMTP block with every `SMTP_*` name, all blank except
    `SMTP_PORT=587`, `SMTP_TLS=starttls`, `SMTP_TIMEOUT_SECONDS=10`, and a comment "vide = invitations
    créées mais non envoyées".
  - `../README.md`: settings table rows for the three new `IDENTITY_*` and the seven `SMTP_*` (French),
    the invite URL default updated, and the identity module status row (`:256` area) mentioning codes,
    lockout, sign-in log and e-mail invitations. No real host or address anywhere: `smtp.example.test`
    at most.
- **Tests:** `kernel/tests/test_mail.py` (monkeypatch `smtplib.SMTP` / `smtplib.SMTP_SSL` with a fake
  class recording calls; no network):
  `::test_not_configured_without_host_or_sender`, `::test_starttls_default` (starttls before login,
  login with the user, one message whose From/To/Subject match and body is UTF-8),
  `::test_ssl_mode` (uses `SMTP_SSL`, no `starttls`), `::test_no_login_without_user`,
  `::test_no_credentials_without_tls` (`default_mailer()` is `None`),
  `::test_failure_message_is_class_only` (fake raises `SMTPRecipientsRefused` holding the recipient;
  `MailFailed` text is the class name only), `::test_header_injection_refused` (a `to` containing CR/LF
  raises `MailFailed`, nothing sent), `::test_secrets_never_logged` (caplog DEBUG: password and body
  absent), `::test_every_mail_setting_is_documented` (same mechanism as identity's: each `SMTP_*`
  appears as `^NAME=` in `.env.example` and in backticks in `README.md`, `SMTP_PASSWORD`, `SMTP_USER`
  and `SMTP_HOST` blank; skip silently when the files are absent, like identity's test).
- **Done when:** `cd platform && pytest kernel/tests/test_mail.py modules/identity/tests/test_settings_documented.py -rs`
  is green and `lint-imports` passes.

### U3a: repository protocol and memory adapter

- **Module:** `platform/modules/identity`
- **Depends on:** U0 (imports `SignInEvent`, `SignInOutcome`, `ChallengeStep`)
- **Files:** `modules/identity/repository.py`, `modules/identity/adapters/memory.py`,
  `modules/identity/tests/repository_contract.py`, `modules/identity/tests/test_memory_repository.py`
- **Change:**
  - `UserRecord` gains, all with defaults so `testing.add_account` keeps working:
    `totp_secret: str | None = None` (ciphertext only), `totp_enrolled_at: AwareDatetime | None = None`,
    `totp_last_step: int | None = None`, `failed_sign_ins: int = 0`,
    `locked_until: AwareDatetime | None = None`.
  - New records: `ChallengeRecord(token_hash, user_id, step: ChallengeStep, totp_secret: str | None,
    created_at, expires_at)`; `SignInEventRecord(id, at, user_id: str | None, outcome: SignInOutcome,
    account_locked: bool = False)`.
  - New protocol methods (docstring each):
    - `record_failed_sign_in(user_id, *, threshold: int, lock_until: datetime) -> bool`: atomically
      `count + 1`; if it reaches `threshold`, set `locked_until = lock_until`, count back to 0, delete
      the user's challenges, return `True`; else `False`.
    - `clear_failed_sign_ins(user_id) -> None`.
    - `add_challenge(record) -> None`: deletes the user's other challenges in the same operation.
    - `get_challenge(token_hash) -> ChallengeRecord | None`.
    - `consume_code_challenge(token_hash, *, user_id, step: int, now) -> bool`: in one operation, the
      challenge must exist, belong to `user_id`, have step `code` and `expires_at > now`, and the user's
      `totp_last_step` must be null or `< step`; then delete the challenge and set `totp_last_step = step`;
      otherwise change nothing and return `False`.
    - `complete_enrolment(token_hash, *, user_id, step: int, now) -> bool`: same conditions with step
      `enrol` and the user not already enrolled; copies the challenge's `totp_secret` onto the user,
      sets `totp_enrolled_at = now`, `totp_last_step = step`, deletes the challenge.
    - `reset_authenticator(user_id) -> None`: clears the five new user fields to their defaults,
      deletes the user's sessions and challenges.
    - `add_sign_in_event(record) -> None`; `list_sign_in_events(*, user_id: str | None, limit: int)
      -> list[SignInEvent]` (newest first, ties broken by id; `email` filled from the user, `None` when
      `user_id` is null).
  - `MemoryRepository`: implement each under the existing lock.
- **Tests (in `repository_contract.py`, so U3b's SQL run inherits them):**
  `test_failed_sign_ins_lock_at_threshold` (4 → False, 5th → True, count 0, `locked_until` set,
  challenges gone), `test_clear_failed_sign_ins`, `test_challenge_is_single_use`
  (second consume → False), `test_challenge_expiry_boundary` (`now = expires_at` → False),
  `test_new_challenge_replaces_old`, `test_code_challenge_refuses_replayed_step`
  (`step == totp_last_step` → False, nothing deleted), `test_enrolment_moves_secret_once`,
  `test_totp_secret_never_stored_in_clear` (a record built with a ciphertext stores exactly that string;
  the repository never decodes it), `test_reset_authenticator_clears_everything`,
  `test_sign_in_events_newest_first_and_limited`, `test_unknown_account_event_has_no_email`.
  `test_memory_repository.py` keeps subclassing the contract (edit only if needed).
- **Done when:** `cd platform && pytest modules/identity/tests/test_memory_repository.py -rs` is green.

### U3b: SQL adapter and migration

- **Module:** `platform/modules/identity`, `platform/kernel` (one inventory line)
- **Depends on:** U3a
- **Files:** `modules/identity/adapters/sql.py`,
  `modules/identity/migrations/identity_0003_sign_in_security.py` (new),
  `modules/identity/tests/test_sql_repository.py`, `kernel/tests/test_migrations_all.py`
- **Change:**
  - `sql.py`: add the five `users` columns (`totp_secret Text NULL`, `totp_enrolled_at timestamptz NULL`,
    `totp_last_step BigInteger NULL`, `failed_sign_ins Integer NOT NULL server_default 0`,
    `locked_until timestamptz NULL`) and tables `sign_in_challenges` (`token_hash String(64)` PK,
    `user_id` FK `users.id` `ON DELETE CASCADE`, `step String(8)`, `totp_secret Text NULL`, `created_at`,
    `expires_at`; index `ix_identity_sign_in_challenges_user_id`) and `sign_in_events` (`id String(32)`
    PK, `at timestamptz`, `user_id` FK `users.id` NULL, `outcome String(32)`, `account_locked Boolean
    NOT NULL server_default false`; indexes `ix_identity_sign_in_events_at`,
    `ix_identity_sign_in_events_user_id`). Map/unmap the new `UserRecord` fields.
    `record_failed_sign_in` is one `UPDATE users SET failed_sign_ins = CASE WHEN failed_sign_ins + 1 >=
    :threshold THEN 0 ELSE failed_sign_ins + 1 END, locked_until = CASE WHEN failed_sign_ins + 1 >=
    :threshold THEN :lock_until ELSE locked_until END WHERE id = :id RETURNING (failed_sign_ins = 0 AND
    locked_until = :lock_until)` (or an equivalent single atomic statement), then the challenge delete in
    the same transaction. `consume_code_challenge` and `complete_enrolment`: one `engine.begin()`
    transaction with a conditional `UPDATE users ... WHERE id = :uid AND (totp_last_step IS NULL OR
    totp_last_step < :step)` and `DELETE FROM sign_in_challenges WHERE token_hash = :h AND user_id = :uid
    AND step = ... AND expires_at > :now RETURNING totp_secret`; either affecting zero rows rolls the
    transaction back and returns `False`. Every method wrapped in `_migrated()`.
  - Migration `identity_0003` (`down_revision = "identity_0002"`), a frozen copy of the definitions:
    `op.add_column(..., schema="identity")` for the five columns, the two tables and three indexes, then
    `DELETE FROM identity.sessions s USING identity.users u WHERE s.user_id = u.id AND u.roles @>
    '["super_admin"]'::jsonb` (R2). Downgrade drops the tables and columns.
  - `test_migrations_all.py:42`: add `"sign_in_challenges", "sign_in_events"` to identity's set.
- **Tests:** the inherited contract suite; `test_sql_repository.py::test_concurrent_failures_lock_once`
  (threads issue `threshold * 2` failures on a fresh account: exactly one call returns `True`),
  `::test_concurrent_code_consumption_once` (two threads consume the same challenge: one `True`),
  `::test_migration_drops_super_admin_sessions` (upgrade to `identity_0002`, insert a super-admin and a
  business session, upgrade to head: only the business session remains). Integration tests, skipped
  locally without PostgreSQL, run in CI.
- **Done when:** `cd platform && pytest modules/identity/tests/test_sql_repository.py kernel/tests/test_migrations_all.py -rs`
  is green with PostgreSQL available.

### U4: service (two-step, lockout, log, delivery) and test helpers

- **Module:** `platform/modules/identity`
- **Depends on:** U0, U1, U2, U3a
- **Files:** `modules/identity/service.py`, `modules/identity/testing.py`,
  `modules/identity/tests/test_service.py`, `modules/identity/tests/test_two_step.py` (new),
  `modules/identity/tests/test_lockout.py` (new)
- **Change:**
  - `mailer() -> Mailer | None` factory returning `kernel.mail.default_mailer()` (monkeypatchable like
    `repository()`); `_totp_key()` raising `AuthenticatorUnavailable` when
    `settings.totp_key_bytes is None`; `_event(repo, outcome, user_id, now, locked=False)` writing a
    `SignInEventRecord` with a new `uuid4().hex` id.
  - `login(email, password, *, now, repo)` in this order: find by normalised address → unknown:
    `verify_dummy`, event `unknown_account`, refuse; inactive: `verify_dummy`, event `inactive_account`,
    refuse; `locked_until` and `now < locked_until`: verify the password anyway (same cost), event
    `refused_locked`, refuse, no increment; wrong password: `record_failed_sign_in(threshold=
    MAX_FAILED_SIGN_INS, lock_until=now + lockout_minutes)`, event `password_failed` with
    `account_locked` = result, refuse; correct: rehash as today; business role: issue the session
    (existing code), `clear_failed_sign_ins`, event `signed_in`; `super_admin`: `_totp_key()` (raises
    `AuthenticatorUnavailable`), if enrolled decrypt-check nothing yet and create a `code` challenge,
    else generate `totp.new_secret()`, encrypt with `aad = b"identity.totp:" + user_id` and create an
    `enrol` challenge; event `code_requested`; return `ChallengeGrant`. Every refusal is
    `NotAuthenticated(_BAD_CREDENTIALS)` (unchanged text).
  - `verify_code(token, code, *, now, repo)`: challenge missing, expired or not `code` →
    `NotAuthenticated(_BAD_CODE)` ("Code invalide ou connexion expirée."), no event (no account known);
    user inactive or locked → refuse, event `refused_locked`/`inactive_account`; decrypt the user's
    secret (`SecretUnreadable` → `AuthenticatorUnavailable`, one warning log without values); `normalise`
    then `match(after_step=totp_last_step)`; a match → `consume_code_challenge`; `True` → session,
    `clear_failed_sign_ins`, event `signed_in`; no match or `False` → `record_failed_sign_in`, event
    `code_failed` (with `account_locked`), refuse.
  - `enrolment(token, *, now, repo)`: valid `enrol` challenge → decrypt its secret →
    `Enrolment(secret=to_base32, otpauth_uri=provisioning_uri(secret, user.email, TOTP_ISSUER), account=
    user.email, issuer=TOTP_ISSUER)`; else `NotAuthenticated(_BAD_CODE)`.
  - `confirm_enrolment(token, code, *, now, repo)`: like `verify_code` against the challenge's secret with
    `after_step=None`, then `complete_enrolment`; success → events `enrolled` then `signed_in`, session.
  - `authenticate`: additionally refuse when the user holds `super_admin` and `totp_enrolled_at is None`
    (needs the `UserRecord`, not only the `User`).
  - `logout`: when the session resolves to a user, event `signed_out` (still idempotent).
  - `reset_authenticator(email, *, now, repo)`: unknown address → `InvalidInput("Compte introuvable.")`;
    not enrolled and not locked → `"not_enrolled"` (still clears count/lock harmlessly); else
    `repo.reset_authenticator`, event `authenticator_reset`, `"reset"`.
  - `list_sign_ins(requested_by, *, user_id, limit, repo)`: `NotAllowed` unless the requester is an active
    super admin; `InvalidInput` unless `1 <= limit <= MAX_SIGN_IN_LOG_LIMIT`.
  - `invite`: after `repo.add_invitation`, `m = mailer()`; `None` → `not_configured`; else
    `m.send(invitation.email, subject, body)` inside `try/except Exception` → `sent` or `failed`
    (`log.warning("Invitation %s non envoyée: %s", invitation.id, type(exc).__name__)`, nothing else).
    Subject `"Invitation à la plateforme AFI / دعوة إلى منصة AFI"`; body: a short French paragraph, the
    link, the expiry (`expires_at` ISO, UTC), then the same in Arabic. Returns
    `IssuedInvitation(..., delivery=...)`.
  - `ensure_super_admin`: when it returns `created` or `exists` and the TOTP key is unusable, one
    `log.warning` saying the super admin cannot sign in until `IDENTITY_TOTP_KEY` is set (no value).
  - `testing.py`: `use_memory_identity` also patches `service.mailer` to return `None` and sets a
    per-test random `IDENTITY_TOTP_KEY` (monkeypatch env, `get_identity_settings.cache_clear()`);
    new `enrol_super_admin(repo, user, *, now=None) -> bytes` storing an encrypted secret and
    `totp_enrolled_at` directly through the repository and returning the raw secret; new
    `current_code(secret, now=None) -> str`; `signed_in_client` for a role list containing
    `super_admin` enrols the account and goes through `contract.login` + `contract.verify_code` (so the
    three parametrised app tests keep working); `sign_in` keeps its contract for business roles.
- **Tests:**
  - `test_two_step.py`: `test_super_admin_password_alone_never_opens_a_session` (enrolled and not),
    `test_code_opens_the_session`, `test_code_cannot_be_replayed` (same code again after success, even
    with a new challenge, refused), `test_code_window` (t±1 ok, t±2 refused, through the service),
    `test_challenge_expiry_boundary`, `test_new_challenge_replaces_old`, `test_enrolment_flow`
    (`login` → `enrol` challenge → `enrolment()` gives a 32-character base32 secret and a URI holding it →
    `confirm_enrolment` with a correct code → session; the user is now enrolled; the next `login` gives a
    `code` challenge), `test_enrolment_rejects_wrong_code`, `test_missing_key_is_unavailable`
    (no key → `AuthenticatorUnavailable` at `login` for the super admin; a business role still signs in),
    `test_changed_key_is_unavailable`, `test_unenrolled_super_admin_session_is_refused`,
    `test_business_role_unchanged` (no challenge, a session, as before).
  - `test_lockout.py`: `test_fifth_failure_locks`, `test_four_failures_then_success_resets`,
    `test_wrong_codes_count` (3 wrong passwords + 2 wrong codes lock), `test_locked_refusal_is_uniform`
    (same exception type and message for unknown, wrong password, inactive, locked-with-right-password;
    `verify_dummy`/`verify_password` called once each time, by monkeypatch counter),
    `test_lock_boundary` (`locked_until - 1 µs` refused, `locked_until` exact accepted, and the count
    restarted: 4 more failures do not lock), `test_locked_attempt_does_not_extend`,
    `test_every_attempt_is_logged` (parametrised: one event per attempt with the expected outcome and
    `account_locked` only on the locking one), `test_unknown_account_stores_nothing_typed` (the event has
    `user_id` None and no field holds the typed address or password), `test_reset_authenticator`.
  - `test_service.py`: `test_invitation_delivery_states` (`None` mailer → `not_configured`;
    `RecordingMailer` → `sent`, one message to the normalised address whose body holds the link and the
    expiry; `RecordingMailer(fail=True)` → `failed` and the invitation is still stored and redeemable),
    `test_list_sign_ins_requires_super_admin`, `test_list_sign_ins_limit_bounds` (0 and 501 refused, 1
    and 500 accepted); extend `test_secrets_never_logged` with: a TOTP code, the base32 secret, the
    challenge token, the invitation link and token, and a failing `RecordingMailer` path. Update existing
    tests that assumed `login` always returns a `SessionGrant` for a super admin.
- **Done when:** `cd platform && pytest modules/identity/tests/test_service.py modules/identity/tests/test_two_step.py modules/identity/tests/test_lockout.py modules/identity/tests/test_contract.py modules/identity/tests/test_memory_repository.py -rs`
  is green. (`test_http.py` and `app/tests/test_access.py` may be red for super-admin sign-in until U5;
  see Dispatch waves.)

### U5: HTTP routes and the access matrix

- **Module:** `platform/modules/identity` (HTTP adapter), `platform/app`
- **Depends on:** U4
- **Files:** `modules/identity/adapters/http.py`, `modules/identity/tests/test_http.py`,
  `modules/identity/testing.py`, `app/access.py`, `app/tests/test_access.py`
- **Change:**
  - `http.py`: `POST /auth/login` → `SessionGrant`: 200 `UserOut` + `afi_session` as today;
    `ChallengeGrant`: status 202, body `ChallengeOut(step, expires_at)`, cookie `afi_challenge`
    (`httponly`, `samesite="lax"`, `path="/auth"`, `max_age = challenge_ttl_minutes * 60`,
    `secure=settings.cookie_secure`). New `CodeIn(_Body)` with `code: str = Field(max_length=32)` (the
    service normalises; a malformed code is a failed attempt, not a 422).
    `POST /auth/login/code` and `POST /auth/enrolment` (`CodeIn`, challenge from the cookie; 200
    `UserOut`, set `afi_session`, delete `afi_challenge` with `path="/auth"`); `GET /auth/enrolment` →
    `EnrolmentOut(secret, otpauth_uri, account, issuer)`. A missing cookie or `NotAuthenticated` → 401
    "Code invalide ou connexion expirée."; `AuthenticatorUnavailable` → 503 "Codes d'authentification
    indisponibles : configuration à vérifier." on all four routes. `Cache-Control: no-store` on every
    response of `/auth/login`, `/auth/login/code`, `/auth/enrolment` (both methods). `GET /admin/sign-ins`
    (`limit: int = Query(100, ge=1, le=500)`, `user_id: str | None = Query(None, pattern="^[0-9a-f]{32}$")`)
    → `list[SignInEventOut]` via `contract.list_sign_ins(user.id, ...)`. `InvitationOut` gains
    `delivery`; `token` and `link` become `str | None`, set only when `delivery != "sent"`.
  - `testing.py`: add `sign_in_super_admin(client, email, password, secret)` driving the HTTP flow
    (login → 202 → `/auth/login/code` with `current_code(secret)`), used by `test_access.py`.
  - `access.py`: add `("POST", "/auth/login/code"): PUBLIC`, `("GET", "/auth/enrolment"): PUBLIC`,
    `("POST", "/auth/enrolment"): PUBLIC`, `("GET", "/admin/sign-ins"): frozenset({"super_admin"})`.
  - `test_access.py`: the four routes in `IDENTITY_ROUTES` (`:24-27`) and in `LITERAL_MATRIX`
    (`:214-218` block); exclude `/admin/sign-ins` wherever `/admin/invitations` is excluded (`:284` and
    any similar list); the count at `:290` becomes `... + 4` with the comment naming "identity codes and
    sign-in log: 4". **This line conflicts with other open PRs often: on rebase, keep both sides' terms.**
    Super-admin tests (`:119-120`, `:151-160`, `:346`) use `sign_in_super_admin` or `signed_in_client`. Add
    `test_super_admin_needs_a_code_over_http` (login → 202, no `afi_session`; `/auth/me` 401 with only the
    challenge cookie).
- **Tests (`test_http.py`):** `test_login_challenge_for_super_admin` (202, body has no token, cookie
  attributes as specified, no `afi_session`), `test_code_route_opens_session` (and deletes the
  challenge cookie), `test_enrolment_routes` (GET gives secret and URI; POST with the right code gives a
  session; POST without cookie 401), `test_wrong_code_is_401_and_counted` (five wrong codes then the
  right one → 401), `test_locked_login_is_indistinguishable` (status and body identical to a wrong
  password), `test_missing_totp_key_is_503`, `test_sensitive_responses_are_not_cached`,
  `test_sign_in_log_route` (super admin gets newest-first rows with `email`; `limit=0` and `501` → 422
  with redacted body), `test_invitation_hides_link_when_sent` (patched `RecordingMailer`: `delivery
  "sent"`, `token` and `link` null; no mailer: `not_configured` with both present), extend
  `test_errors_do_not_echo_secrets` with a code body and a challenge cookie.
- **Done when:** `cd platform && pytest modules/identity -rs` and
  `cd platform && pytest app/tests/test_access.py -rs` are green, `lint-imports` passes.

### U6: operator command to reset an authenticator

- **Module:** `platform/app`
- **Depends on:** U4
- **Files:** `app/cli.py`, `app/tests/test_cli_reset_authenticator.py` (new)
- **Change:** subcommand `reset-authenticator --email ADDRESS` (help: "clear a staff account's
  authenticator, lockout and sessions; it enrols again at next sign-in (operator action)"), calling
  `identity.contract.reset_authenticator`. Prints `"Code d'authentification réinitialisé."` or
  `"Aucun code d'authentification enregistré pour ce compte ; verrouillage levé."`; unknown address →
  stderr `"Compte introuvable."`, exit 2. Never prints the address back. `app/cli.py` is shared:
  add the subparser next to the others and its dispatch branch, nothing else.
- **Tests:** `test_cli_reset_authenticator.py::test_reset_forces_reenrolment` (memory identity, enrolled
  super admin with a session and a lock → command → session gone, not locked, next `login` gives an
  `enrol` challenge, sign-in log has `authenticator_reset`), `::test_unknown_address_exit_2`,
  `::test_output_does_not_echo_address`.
- **Done when:** `cd platform && pytest app/tests/test_cli_reset_authenticator.py -rs` is green.

### U7: Docker smoke test signs in with a code

- **Module:** `scripts/docker`
- **Depends on:** U5 (HTTP shape), U1 (`totp` module)
- **Files:** `scripts/docker/smoke.sh`, `scripts/docker/smoke_pages.py`
- **Change:** `smoke.sh` phase B (`:266-278`): generate a random `IDENTITY_TOTP_KEY` (urlsafe base64 of
  32 random bytes, from `/dev/urandom` with `od`/`base64` or `python3 -I -c`), write it to
  `phase-b.env`, and add it to the forbidden log patterns (`:320-323`). `smoke_pages.py` (it runs inside
  the `api` container, so `modules.identity.totp` is importable): `_login_super_admin(email, password)`
  → `POST /auth/login` expects 202 and an `afi_challenge` cookie → `GET /auth/enrolment` → secret →
  `POST /auth/enrolment` with `totp.hotp(base32-decoded secret, totp.step_of(now))` → `afi_session`.
  Keep the check name `"sign-in super admin"` and the total of 11 `PASS` lines (`smoke.sh:315`), so no
  count changes. The invitation step keeps reading `token` (no SMTP in the smoke: `delivery` is
  `not_configured`); add `delivery == "not_configured"` to that same check's condition.
- **Tests:** the smoke itself, run by CI's `images` job (and by `/dockerize-local`). Not run by the unit.
- **Done when:** `bash -n scripts/docker/smoke.sh` and `python3 -I -m py_compile scripts/docker/smoke_pages.py`
  pass; the full smoke is run by the dispatching session.

### W1: web auth backend learns the challenge

- **Module:** `web/`
- **Depends on:** none (codes against the HTTP contract written in this plan)
- **Files:** `web/lib/auth/types.ts`, `web/lib/auth/api.ts`, `web/lib/auth/dev.ts`,
  `web/lib/auth/cookie.ts`, `web/lib/auth/index.ts`, `web/tests/auth.test.ts`
- **Change:** `LoginResult` adds `{ kind: "challenge"; step: "code" | "enrol"; challenge: string;
  expiresAt: string }`. `AuthBackend` adds `verifyCode(challenge, code): Promise<LoginResult>`,
  `enrolment(challenge): Promise<Enrolment | null>` (`Enrolment = { secret, otpauthUri, account,
  issuer }`), `confirmEnrolment(challenge, code): Promise<LoginResult>`. `apiBackend(apiUrl, cookieName,
  fetchImpl, challengeCookieName = "afi_challenge")`: `login` handles 202 (challenge from the
  `afi_challenge` Set-Cookie, `step`/`expires_at` from the body; missing cookie → unavailable);
  `verifyCode`/`confirmEnrolment` POST `{code}` with header `cookie: afi_challenge=<challenge>`, 200 +
  `afi_session` → ok (user parsed as in `login`), 400/401/422 → invalid, else unavailable;
  `enrolment` GET → 200 parsed, 401 → null, else throws `AuthUnavailable`. Generalise the private
  `tokenFrom` to take a cookie name. `cookie.ts`: `CHALLENGE_COOKIE = "afi_web_challenge"`. `index.ts`:
  pass `API_CHALLENGE_COOKIE` env (default `afi_challenge`) if the factory reads env. `dev.ts`: the dev
  backend implements the three methods (`verifyCode`/`confirmEnrolment` → invalid, `enrolment` → null);
  dev sign-in stays one step (dev mode is refused in production).
- **Tests:** `auth.test.ts`: login 202 → challenge result with the cookie value; 202 without cookie →
  unavailable; `verifyCode` ok / 401 invalid / 503 unavailable, and the request carries the challenge
  cookie and the code body; `enrolment` 200 / 401 null / 500 throws; `confirmEnrolment` ok.
- **Done when:** `cd web && npm test -- tests/auth.test.ts` and `npm run typecheck` pass.

### W0: web messages (fr and ar)

- **Module:** `web/`
- **Depends on:** U0 (the i18n test parses `SignInOutcome` from `contract.py`)
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/tests/i18n.test.ts`
- **Change:** add, in both languages (every Arabic value must contain Arabic script; codes and the
  word "AFI" go inside an Arabic sentence):
  - `signIn`: change `invalid` to "incorrect, or account temporarily locked" wording; add `invited`,
    `codeTitle`, `codeIntro`, `code`, `codeSubmit`, `codeInvalid`, `challengeExpired`, `enrolTitle`,
    `enrolIntro`, `enrolKey`, `enrolOpenApp`, `enrolSubmit`, `authenticatorUnavailable`.
  - `invitation`: `title`, `intro`, `displayName`, `password`, `passwordConfirm`, `passwordHint`
    (12 characters minimum), `submit`, `pending`, `missingToken`, `expired`, `mismatch`, `invalidInput`,
    `exists`, `unavailable`.
  - `admin`: `inviteTitle`, `email`, `roles`, `submit`, `pending`, `sent`, `notConfigured`, `failed`,
    `linkFallback`, `invalid`, `exists`, `unavailable`, `signInsTitle`, `signInsEmpty`, `at`,
    `account`, `unknownAccount`, `outcome`, `locked`, and `outcomes.<each SignInOutcome>`.
  - `i18n.test.ts`: the sign-in code list at `:63` becomes `["invalid", "unavailable", "codeInvalid",
    "challengeExpired", "authenticatorUnavailable"]`; a new test parses `SignInOutcome = Literal[...]`
    from `contract.py` (same mechanism as roles at `:70`) and checks `admin.outcomes.<outcome>` exists in
    both catalogues; a test that every `invitation.*` error code used by W3 (`missingToken`, `expired`,
    `mismatch`, `invalidInput`, `exists`, `unavailable`) exists.
- **Tests:** the i18n suite above.
- **Done when:** `cd web && npm test -- tests/i18n.test.ts` passes.

### W2: sign-in code and enrolment screens

- **Module:** `web/`
- **Depends on:** W0, W1
- **Files:** `web/app/[locale]/sign-in/actions.ts`, `web/app/[locale]/sign-in/page.tsx`,
  `web/app/[locale]/sign-in/code/page.tsx` (new), `web/app/[locale]/sign-in/code/code-form.tsx` (new),
  `web/app/[locale]/sign-in/enrol/page.tsx` (new), `web/app/[locale]/sign-in/enrol/enrol-form.tsx` (new),
  `web/tests/sign-in-actions.test.ts` (new), `web/tests/sign-in-code-form.test.tsx` (new)
- **Change:** `SignInState.error` adds `"codeInvalid" | "challengeExpired" | "authenticatorUnavailable"`.
  `signIn`: on `challenge`, set cookie `CHALLENGE_COOKIE` (`httpOnly`, `sameSite: "lax"`, `secure` in
  production, `path: "/"`, `maxAge` from `expiresAt`, at least 1 s) and redirect to
  `/${locale}/sign-in/code` or `/enrol`, carrying a safe `next`. New actions `verifyCode(prev, form)` and
  `confirmEnrolment(prev, form)`: read the challenge cookie (missing → `challengeExpired`), call the
  backend, on ok delete the challenge cookie, set the session cookie exactly as `signIn` does and
  redirect with `landingPath`; invalid → `codeInvalid`; unavailable → `unavailable`. Code pages: server
  components, redirect to `/${locale}/sign-in` when no challenge cookie; the enrol page calls
  `backend().enrolment(challenge)` (null → redirect to sign-in; `AuthUnavailable` → `Notice`) and shows
  the key in groups of four (`dir="ltr"`, monospace) and an `<a href={otpauthUri}>`. Forms: one input
  `name="code"`, `inputMode="numeric"`, `autoComplete="one-time-code"`, `maxLength={7}`, `dir="ltr"`,
  hidden `locale` and `next`, the `.form`/`.button`/`.error` classes. `page.tsx` shows `signIn.invited`
  when `searchParams.invited === "1"`.
- **Tests:** `sign-in-actions.test.ts` (mock `@/lib/session` `backend()` and `next/headers` cookies,
  `next/navigation` redirect): challenge → challenge cookie set and redirect to `/fr/sign-in/code`;
  enrol step → `/fr/sign-in/enrol`; `verifyCode` without cookie → `challengeExpired`; ok → session cookie
  set, challenge cookie deleted, redirect to `/fr/admin`; invalid → `codeInvalid`.
  `sign-in-code-form.test.tsx` (static render in fr and ar): the code input attributes, hidden fields,
  translated labels.
- **Done when:** `cd web && npm test -- tests/sign-in-actions.test.ts tests/sign-in-code-form.test.tsx`
  and `npm run typecheck` pass.

### W3: invitation-accept screen

- **Module:** `web/`
- **Depends on:** W0
- **Files:** `web/app/[locale]/invitation/page.tsx` (new), `web/app/[locale]/invitation/invitation-form.tsx`
  (new), `web/app/[locale]/invitation/actions.ts` (new), `web/proxy.ts`, `web/tests/proxy.test.ts`,
  `web/tests/invitation-actions.test.ts` (new), `web/tests/invitation-form.test.tsx` (new)
- **Change:** page (server component, public, no console shell, layout like sign-in). Form (`"use
  client"`): on mount reads `window.location.hash.slice(1)` into state, then
  `history.replaceState(null, "", location.pathname + location.search)`; hidden `token`, `locale`;
  fields `display_name`, `password`, `password_confirm` (`autoComplete="new-password"`); with no token
  shows `invitation.missingToken` and disables submit. Action `accept(prev, form)`: empty token →
  `missingToken`; passwords differ → `mismatch`; `apiPost("/auth/invitations/accept", {token,
  display_name, password})`: 201 → `redirect(\`/${locale}/sign-in?invited=1\`)`; 400 → `expired`;
  422 → `invalidInput`; 409 → `exists`; else → `unavailable`. Never returns the token or password in
  state. `proxy.ts`: matcher gains `"/invitation"` (next-intl then redirects to `/fr/invitation`); the
  page is not gated (`lib/gate.ts` gates areas only; do not change it).
- **Tests:** `invitation-actions.test.ts` (mock `@/lib/api` `apiPost`): each status mapping, mismatch
  checked before any call, the request body has exactly the three fields. `invitation-form.test.tsx`
  (static render fr/ar): fields, hidden inputs, `missingToken` shown on first render (no `window`).
  `proxy.test.ts`: the matcher contains `/invitation`.
- **Done when:** `cd web && npm test -- tests/invitation-actions.test.ts tests/invitation-form.test.tsx tests/proxy.test.ts`
  and `npm run typecheck` pass.

### W4: admin screen (invite, sign-in log)

- **Module:** `web/`
- **Depends on:** W0
- **Files:** `web/app/[locale]/(admin)/admin/page.tsx`, `web/app/[locale]/(admin)/admin/invite-form.tsx`
  (new), `web/app/[locale]/(admin)/admin/actions.ts` (new), `web/lib/admin.ts` (new),
  `web/tests/admin-actions.test.ts` (new), `web/tests/admin-page.test.tsx` (new)
- **Change:** `lib/admin.ts` (server-only): types `SignInEvent` (`id, at, user_id, email, outcome,
  account_locked`), `InvitationResult` (`delivery`, `link | null`), `BUSINESS_ROLES` derived from
  `lib/roles.ts` minus `super_admin`, `listSignIns(limit = 50)` via `apiGet("/admin/sign-ins?limit=50")`.
  Action `invite(prev, form)`: address and at least one role required (else `invalid`);
  `apiPost("/admin/invitations", {email, roles})`: 201 → `{ delivery, link }`; 422 → `invalid`;
  409 → `exists`; else `unavailable`. Form (`"use client"`, `useActionState`): address input
  (`dir="ltr"`), role checkboxes labelled with `roles.*`, result line `admin.sent` /
  `admin.notConfigured` / `admin.failed`, and when `link` is present a read-only field with
  `admin.linkFallback`. Page: invite form, then the sign-in log table (date formatted with the locale,
  account e-mail or `admin.unknownAccount`, `admin.outcomes.<outcome>`, `admin.locked` badge);
  `ApiUnavailable` → `Notice`. Layout already restricts the area to `super_admin`.
- **Tests:** `admin-actions.test.ts` (mock `@/lib/api`): each mapping, `link` passed through only when
  present, roles from checkboxes. `admin-page.test.tsx` (static render of the form and of a table
  component fed with two events, fr and ar): outcome labels, unknown-account label, locked badge.
- **Done when:** `cd web && npm test -- tests/admin-actions.test.ts tests/admin-page.test.tsx` and
  `npm run typecheck` pass.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U0, U1, U2, W1 | No dependency. Files: U0 `contract.py` + `test_contract.py`; U1 two new modules, two new tests, `pyproject.toml`; U2 `kernel/mail.py`, its test, `settings.py`, `test_settings_documented.py`, `conftest.py`, `.env.example`, `README.md`; W1 `web/lib/auth/*`, `web/tests/auth.test.ts`. Disjoint. |
| 2 | U3a, W0 | U3a needs U0's types; W0's test parses U0's `SignInOutcome`. Files disjoint (identity repository/memory vs web messages). |
| 3 | U3b, U4, W2, W3, W4 | U3b needs U3a; U4 needs U0, U1, U2, U3a; W2 needs W0, W1; W3, W4 need W0. Files disjoint: U3b `sql.py`, migration, SQL test, migrations inventory; U4 `service.py`, `testing.py`, three service tests; W2 `sign-in/**` + two tests; W3 `invitation/**`, `proxy.ts`, three tests; W4 `(admin)/admin/**`, `lib/admin.ts`, two tests. |
| 4 | U5, U6 | Both need U4. U5 `http.py`, `test_http.py`, `testing.py`, `access.py`, `test_access.py`; U6 `cli.py` + its new test. Disjoint. (`testing.py` is also U4's, but U4 is in wave 3.) |
| 5 | U7 | Needs U5's HTTP shape and U1's `totp`. |

**Gates between waves** (module-level only; the machine is short of RAM):

- after wave 1: `cd platform && lint-imports && pytest modules/identity/tests/test_contract.py modules/identity/tests/test_totp.py modules/identity/tests/test_secretbox.py modules/identity/tests/test_settings_documented.py kernel/tests/test_mail.py -rs`; `cd web && npm test -- tests/auth.test.ts`.
- after wave 2: `cd platform && pytest modules/identity/tests/test_memory_repository.py -rs`; `cd web && npm test -- tests/i18n.test.ts`.
- after wave 3: `cd platform && pytest modules/identity/tests/test_service.py modules/identity/tests/test_two_step.py modules/identity/tests/test_lockout.py modules/identity/tests/test_memory_repository.py modules/identity/tests/test_sql_repository.py kernel/tests/test_migrations_all.py -rs`; `cd web && npm test && npm run typecheck`. **Expected red until wave 4:** `modules/identity/tests/test_http.py` and `app/tests/test_access.py` super-admin sign-in cases (the HTTP route still assumes one step). Do not fix them in wave 3.
- after wave 4: `cd platform && lint-imports && pytest modules/identity app/tests/test_access.py app/tests/test_cli_reset_authenticator.py app/tests/test_api_briefing.py app/tests/test_api_conversation.py app/tests/test_api_voice.py -rs`.
- after wave 5: the Docker smoke (dispatching session).

## Test strategy

The plan, the tests and the code line up through the Rules table: each rule names the test that fails
when it is broken, and the TOTP tests use the RFC's own vectors, not values computed by our code.
Lockout and expiry tests pin the boundaries (4/5 failures, `locked_until` and `expires_at` exactly,
window t±1 against t±2). Concurrency (R7, single-use challenge) runs on PostgreSQL in
`test_sql_repository.py`; locally it is skipped without a database and CI runs it
(`AFI_TESTS_FORBID_SKIPS=1`). No test needs AFI's data. No test sends e-mail: `conftest.py` blanks
`SMTP_HOST`, `use_memory_identity` patches the mailer, and `kernel/tests/test_mail.py` replaces
`smtplib` classes. Real SMTP delivery cannot be tested deterministically and is a manual check
(Verification step 3). Web tests are static renders and action unit tests with mocked backends; the
hash-reading and redirects are browser QA.

## Edge cases

- First launch on an existing database: the super admin exists, not enrolled, sessions deleted by the
  migration; next sign-in goes to enrolment.
- `IDENTITY_TOTP_KEY` missing, malformed (31 or 33 bytes) or changed: 503 for the super admin after
  the password; business roles unaffected; recovery with `reset-authenticator` after setting the key.
- Code typed with spaces, with Arabic-Indic digits, 5 or 7 digits, letters: normalised or counted as a
  failure; never a 422 that would skip the counter.
- Same code used twice (replay), or the enrolment code reused for the next sign-in within 30 s: refused.
- Clock drift of 30 s either way: accepted; 60 s: refused.
- Two parallel logins of the super admin: the second challenge invalidates the first.
- Two parallel enrolment confirmations or code submissions on one challenge: one session only.
- Exactly 4 failures then success; exactly 5; attempts during the lock; the first attempt at
  `locked_until`; failures spread across password and code.
- Unknown address: no lock, no address stored, same refusal.
- SMTP configured but unreachable: `failed` after at most `SMTP_TIMEOUT_SECONDS`, link returned.
  `SMTP_USER` set with `SMTP_TLS=none`: treated as not configured, one warning.
- Old `.env` with `IDENTITY_INVITE_URL=http://localhost:3000/invitation`: redirected to
  `/fr/invitation` with the fragment kept by the browser.
- Invitation page opened without a fragment, with an expired or used token, with an address that
  already has an account (409).
- An authenticator reset on an account that has none: clears lock and count, says so.

## Project rules

- **Numbers from code.** Lockout threshold, durations, TOTP steps and expiry are constants and
  settings evaluated by code; no model involved.
- **Humans decide.** The invitation e-mail is sent only because the super admin submitted the invite
  form (an explicit act); the reset is an operator command. Nothing is awarded, approved, signed or
  paid.
- **Data protection.** No model call anywhere in this change. E-mail addresses go only to the SMTP
  server AFI configures. The sign-in log stores no typed text, no IP and no user agent. Secrets
  (`IDENTITY_TOTP_KEY`, `SMTP_PASSWORD`) live in `.env` only, are `SecretStr`, and are blank in
  `.env.example` (tested).
- **No secret, code or token in logs or error messages; errors never echo inputs** (R13): constant
  French messages, `MailFailed` carries the class name only, validation errors stay redacted by the
  existing handler.
- **Module boundaries.** Identity imports `kernel.mail` (allowed); nothing imports identity internals;
  `lint-imports` gates waves 1 and 4.
- **Citations.** Not touched (no legal content).
- **Languages.** Code and identifiers in English; e-mail and screens in French and Arabic (RTL from the
  layout; code and key fields `dir="ltr"`); `i18n.test.ts` enforces parity and Arabic script.

## Interaction surface

- **`contract.login` return type** (now a union): callers are `adapters/http.py` (U5),
  `testing.signed_in_client` (U4), the smoke (U7). No other module calls `login`, `invite` or
  `accept_invitation` (checked by grep of `modules.identity` across `platform/`).
- **`testing.signed_in_client`**: about 22 app test files; three parametrise `super_admin`
  (`test_api_briefing.py:78`, `test_api_conversation.py:73`, `test_api_voice.py:47`); kept working by U4
  and checked in the wave-4 gate.
- **`UserRecord` fields**: defaults keep `testing.add_account` and `test_access.py:160`
  (`repo._users`) working.
- **`InvitationOut`**: `token`/`link` now nullable; the only reader outside identity is
  `scripts/docker/smoke_pages.py:246-253` (no SMTP there, so both stay present); `test_access.py:346`.
- **Routes and matrix**: four new routes in `app/access.py` and `app/tests/test_access.py:290`
  (count line shared with every PR that adds a route: merge both sides' terms on rebase).
- **Schema**: `identity_0003` adds five columns and two tables;
  `kernel/tests/test_migrations_all.py:42`. Existing super-admin sessions deleted once.
- **Settings and docs**: `.env.example`, `README.md` and `conftest.py` are edited by many PRs; U2 only
  appends lines in the identity block, a new SMTP block, and table rows.
- **Roles**: `/admin/sign-ins` and `/admin/invitations` super admin only; the three challenge routes
  public (credential = challenge cookie); business roles see no change except the lockout.
- **Events and jobs**: none (no event published; sending is synchronous, not a Celery job).
- **Screens**: sign-in (fr/ar), new code/enrolment/invitation pages, admin page. `web/lib/auth/dev.ts`
  dev mode stays one-step.
- **Smoke**: `scripts/docker/smoke.sh` signs in as the super admin; U7 keeps it green and its PASS count
  at 11.
- **Deployment**: Railway and every developer `.env` need `IDENTITY_TOTP_KEY` before the super admin
  can sign in; SMTP variables to send e-mails.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking, for the decision-maker: **in-app authenticator reset.** Under 15-1 the only
  authenticator holder is the single super admin, so the plan ships the reset as an operator command
  (`reset-authenticator`). Assumption if unanswered: no in-app button. If one is wanted (for example
  "change my authenticator" for the super admin, or a second super admin later), it is a follow-up
  issue.
- Non-blocking: **no QR code** on the enrolment screen (key and `otpauth://` link instead). Assumption:
  acceptable for one account; a QR image is a follow-up that adds a web dependency.
- Non-blocking: lockout duration 15 minutes and challenge TTL 5 minutes are defaults chosen here
  (settings); the threshold 5 is the issue's.
- Risk: `cryptography` must be present in the test environment and the image (`pip install -e .`
  installs it from `pyproject.toml`; the dispatching session refreshes the environment).
- Risk: the `test_access.py:290` count and `.env.example`/`README.md` conflict with parallel PRs;
  resolution is mechanical.
- Open blocker issues: none (#7 is closed).

## Verification

1. Gates per wave as listed; at the end `cd platform && lint-imports`, `pytest modules/identity -rs`,
   `pytest kernel/tests/test_mail.py kernel/tests/test_migrations_all.py app/tests/test_access.py app/tests/test_cli_reset_authenticator.py -rs`;
   `cd web && npm run typecheck && npm test && npm run build`.
2. Docker smoke through `/dockerize-local` (U7 path: super admin enrols and signs in with a code,
   invitation created with `delivery: not_configured`, invited user signs in).
3. Real user path, local stack with a generated `IDENTITY_TOTP_KEY` and the SMTP settings of a test
   mailbox in `.env` (never committed): sign in as the super admin at `/fr/sign-in` → enrolment page →
   add the key to an authenticator app → code → `/fr/admin`; invite a test address with one role →
   "sent"; open the e-mail, follow the link → `/fr/invitation` with the address bar cleaned → choose a
   name and password → sign-in page with the notice → sign in as the new user. The admin sign-in log
   shows `code_requested`, `enrolled`, `signed_in`. Then five wrong passwords on the new account → the
   right password is refused for 15 minutes; the log shows the lock. Without SMTP settings, the admin
   screen says "not sent" and shows the fallback link.
4. Regression signals after merge: the smoke's "sign-in super admin" check failing, any app test
   parametrised with `super_admin` failing, `test_access.py` count mismatch.

## Out of scope

- User list, deactivation, role changes and an in-app authenticator reset (not asked; reset handled by
  the operator command; see open question).
- Password reset by e-mail ("forgot password"): not in the issue's scope; follow-up.
- QR code on the enrolment screen.
- Retention or purge of the sign-in log; IP address capture; per-IP rate limiting.
- Resending or revoking an invitation (a new invitation to the same address works today).
- Asynchronous sending through Celery (the token would transit through Redis; synchronous with a
  timeout is enough for one invitation at a time).
- Health details for TOTP key and SMTP configuration (would need `contract.health()` to read the new
  settings; startup warning covers the TOTP key).
- Codes for business roles (ruling 15-1).

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before
anything is built.

- **Audit verdict:** pending
- **Red team verdict:** pending
- **Raised and fixed:**
- **Raised and rejected:**
- **Could not be checked:**
