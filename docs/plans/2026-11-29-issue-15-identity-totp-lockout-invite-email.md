# Identity, complete: authenticator codes, lockout, reset, sign-in log, invite emails

- **Issue:** #15 (kata `f9s1`, already claimed by the dispatching session)
- **Status:** Draft (revised after audit rounds 1 and 2)
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/identity`, `platform/kernel` (new `mail.py`), `platform/app`
  (`access.py`, `cli.py`, two test files), `platform/conftest.py`, `platform/pyproject.toml`,
  `platform/ops_tests/test_smoke.py`, `web/`, `scripts/docker/` (smoke), `.env.example`, `README.md`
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

**Accepted by the decision-maker after round 1:** the reset as an operator command, no QR code, the
lockout and challenge durations as settings.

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
  `pg_advisory_xact_lock(hashtext('identity.seed_super_admin'))`; `:162-164` `add_session` opens its
  own `engine.begin()` transaction (so a session insert today can never share a transaction with
  another repository call).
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
  it is used by about 22 app test files; `super_admin` is used at `app/tests/test_access.py:99,120`,
  `test_api_briefing.py:78`, `test_api_conversation.py:73`, `test_api_voice.py:47`.
- `modules/identity/tests/test_settings_documented.py:21` `assert len(names) == 7`; every
  `IDENTITY_*` must appear in `.env.example` and `README.md`.
- `modules/identity/tests/test_service.py:375` `test_secrets_never_logged` (caplog at DEBUG, asserts no
  password or token in logs or error text).

**Guard and route matrix**

- `app/access.py:63-67`: the five identity routes in `POLICY` (`/auth/login` and
  `/auth/invitations/accept` `PUBLIC`, `/auth/me` and `/auth/logout` `ANY_SESSION`,
  `/admin/invitations` `{super_admin}`); unlisted routes are denied; `:175` `request.state.user`.
- `app/tests/test_access.py:24-27` `IDENTITY_ROUTES`; `:62` `NON_PUBLIC_NON_ADMIN`; `:119-120` and
  `:151-160` super-admin tests (`:160` reads `repo._users`); `:214-218` identity rows of
  `LITERAL_MATRIX`; `:284` `LITERAL_ROLE_ROUTES` excludes `/admin/invitations`; `:290`
  `assert len(LITERAL_MATRIX) == len(POLICY) == 99 + 5 + 1 + 2`; `:346` super admin creates an
  invitation (201).

**Smoke**

- `scripts/docker/smoke_pages.py:229-231` `_login` expects 200 and an `afi_session` cookie;
  `:240-253` the smoke signs in **as the super admin**, creates an invitation and reads `token` from the
  response; `:71` `rendered_has_marker(html, testid, texts)` checks an element by `data-testid`.
  It runs inside the `api` container (`smoke.sh` pipes it to `sc exec -T api python -`; image
  `WORKDIR /srv/platform`, `Dockerfile:8`).
- `scripts/docker/smoke.sh:266-278` writes the phase-B env; `:280-301` builds the config (texts read
  from `web/messages/*.json`); `:315` expects exactly 11 `PASS` lines; `:320-323` forbidden log patterns.
  CI's `images` job runs it.
- `ops_tests/test_smoke.py:348-371` `test_every_page_fetch_of_the_run_passes_follow_false` drives
  `smoke_pages.run` with a fake `_request`: login answered 200 with `afi_session`, invitation answered
  `{"token": "t"}`, and asserts exactly 4 web fetches; `:222` `test_smoke_pages_prints_no_secret`.

**Other**

- No e-mail sending anywhere in the repository (no `smtplib`, no `email.message` outside
  `ops_tests/test_smoke.py`).
- `proc_contracts/adapters/telegram.py:25,73,131` is the outbound-sender prior art: settings class with
  `SecretStr`, a sender object, `from_settings()` returning `None` when unconfigured, failure messages
  keeping only the exception class (`:96`); `proc_contracts/adapters/fake_notifier.py:5` the fake.
- `conftest.py:45-46` blanks `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_IDS` so tests never send.
- `kernel/tests/test_migrations_all.py:42` `"identity": {"alembic_version", "users", "invitations", "sessions"}`.
- `app/cli.py:261` argparse subcommands; no identity command.
- `pyproject.toml`: `argon2-cffi` but no `cryptography`, `pyotp` or `qrcode`; `:40` dev extra has
  `trustme`; no lock file; `Dockerfile:24` `pip install -e .`. Import-linter: identity may import
  `kernel` and other modules' `contract.py` only.
- `docker-compose.yml`: the `x-platform` anchor gives `api`, `worker`, `migrate`, `voice` the whole
  `.env` (`env_file`), so new `SMTP_*` and `IDENTITY_*` variables need no Compose edit.

**Web**

- `web/app/[locale]/sign-in/actions.ts:11` `SignInState = { error: "invalid" | "unavailable" | null }`;
  `:18-32` `signIn` calls `backend().login`; `:24` returns `{ error: result.kind }` for every non-ok
  result (so any new `LoginResult` kind breaks the type until this line changes); stores the API token
  in its own HttpOnly cookie `afi_web_session` (`web/lib/auth/cookie.ts:2`); redirects with
  `landingPath` (super admin lands on `/{locale}/admin`).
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
  (`web/tests/briefing-form.test.tsx`), fetch injected (`web/tests/auth.test.ts`). No jsdom, no QR
  library in `web/package.json`.

**What does not exist**

- No TOTP code, secret storage, enrolment, challenge (half-signed-in) state or code field, in the back
  end or the web.
- No failed-attempt counter or lock columns; no sign-in log table, model or route.
- No authenticator reset anywhere (route, contract or CLI); no user-list or user-admin route.
- No SMTP sender, settings, fake or test; `IssuedInvitation` has no delivery status.
- No web page at `/invitation` or `/{locale}/invitation` (the default `IDENTITY_INVITE_URL` 404s), no
  enrolment page, no admin screen, no admin API helper in `web/lib`.
- No at-rest encryption helper and no `cryptography` dependency.
- No repository operation that writes more than one security fact in one transaction with a row lock
  on the user.

## Approach

### Shape

Everything stays in the identity module behind its contract, plus one generic, module-free SMTP
sender in `kernel/mail.py` (kernel is shared infrastructure and later notifications can reuse it;
kernel imports no module). The web gets four small screens on the existing server-action pattern.
No new cross-module import: identity imports only `kernel`.

### Per-user serialisation (the rule the security writes rest on)

**Every write that changes an account's security state runs as one repository operation, in one
transaction that first locks the user row (`SELECT ... FROM identity.users WHERE id = :uid FOR
UPDATE`); the memory adapter does the same under its single lock.** The operations are: count a
failure, issue a challenge, open a session after a password, open a session after a code, open a
session after enrolment, and reset the authenticator. Each re-checks, inside its transaction, everything it depends
on (active, not locked, enrolled or not, challenge present and unexpired, step not replayed), and opens
the session **in the same transaction** that consumes the challenge and resets the failure count.
Consequences, each tested: a reset cannot miss a sign-in in flight (either the sign-in committed
first and the reset deletes its session, or the reset committed first and the sign-in finds its
challenge gone); a burst of parallel failures locks once; a lock that lands between a password check
and the session or challenge insert stops it (401, never a 202 or a session).

### Two-step sign-in for the super admin (ruling 15-1)

`contract.login(email, password)` now returns `SessionGrant | ChallengeGrant`:

- business role, correct password: `SessionGrant`, as today (through `open_password_session`, which
  refuses if the account was locked meanwhile);
- `super_admin`, correct password: never a session. A `ChallengeGrant(token, step, user_id, expires_at)`
  with `step = "code"` when enrolled, `"enrol"` when not. The challenge is a random token
  (`secrets.token_urlsafe(32)`), stored as SHA-256 in a new table `identity.sign_in_challenges`, valid
  `IDENTITY_CHALLENGE_TTL_MINUTES` (default 5), single use; a new challenge deletes the user's older
  ones.
- `verify_code(challenge_token, code)` → `SessionGrant` for a `code` challenge;
- `enrolment(challenge_token)` → `Enrolment(secret, otpauth_uri, account, issuer)` for an `enrol`
  challenge (the secret was generated when the challenge was created and is stored encrypted on the
  challenge row); `confirm_enrolment(challenge_token, code)` checks the code against that secret, then
  one repository operation moves the encrypted secret onto the user, marks the user enrolled, deletes
  the challenge, resets the count **and inserts the session**, in one transaction.

A separate challenge table (not a flag on `sessions`) means no code path that reads sessions can ever
mistake a half-signed-in state for a session.

HTTP: `POST /auth/login` answers **200 + `afi_session`** (unchanged body, `UserOut`) for a session, or
**202** with body `{"step": "code"|"enrol", "expires_at": ...}` and an HttpOnly cookie `afi_challenge`
(`SameSite=Lax`, `Path=/auth`, `Max-Age` = challenge TTL, `Secure` per `IDENTITY_COOKIE_SECURE`). New
routes, all `PUBLIC` in `POLICY` because the caller has no session yet (the challenge cookie is the
credential): `POST /auth/login/code` `{code}`, `GET /auth/enrolment`, `POST /auth/enrolment` `{code}`.
Success sets `afi_session` and deletes `afi_challenge`.

**What counts as a code attempt.** The body is `{"code": <string of 1 to 256 characters>}`. Any such
string reaches the service and, if it is not a valid current code, is a counted failure (spaces,
letters, wrong length included). A body that is not an object with a string `code` of at most 256
characters is a 422 and is not a code attempt (the web form caps input at 7 characters, so no person
can produce it). Tested at 256 (counted) and 257 (422).

**TOTP** (stdlib only, `modules/identity/totp.py`): RFC 4226 HOTP with HMAC-SHA1, RFC 6238 time steps
of 30 s, 6 digits, a 20-byte random secret shown as unpadded base32. A code is accepted for the current
step or one step either side (±30 s of clock drift), only if its step is **strictly greater** than the
user's last accepted step (no replay). Input is normalised: ASCII spaces removed, Arabic-Indic
(U+0660-0669) and Eastern Arabic-Indic (U+06F0-06F9) digits mapped to ASCII, then exactly `[0-9]{6}`;
comparison uses `hmac.compare_digest` over every step of the window. The enrolment screen shows the
base32 key in groups of four and an `otpauth://totp/...` link (`issuer=AFI`, `algorithm=SHA1`,
`digits=6`, `period=30`). No QR image (accepted).

**Secret at rest: AES-256-GCM with a key from `.env`, via `cryptography` (new dependency, edit to
`pyproject.toml` only).** A TOTP secret cannot be hashed (the server must compute codes from it); stored
in clear, any database dump or backup would let its holder mint codes and defeat the second factor that
exists precisely for a stolen password. The standard library has no authenticated cipher, and a
home-made construction from `hmac` is rolling our own crypto. `cryptography` is the reference Python
library, ships wheels for 3.12, and is most likely already installed in dev and CI through `trustme`
(`pyproject.toml:40`). Format: `"v1." + urlsafe_b64(nonce12 || ciphertext+tag)`, associated data
`b"identity.totp:" + user_id` (a ciphertext copied onto another account does not decrypt). Key:
`IDENTITY_TOTP_KEY`, urlsafe base64 of exactly 32 bytes (generation command in `.env.example`). A
missing or malformed key, or a secret that no longer decrypts (key changed), raises
`AuthenticatorUnavailable`: HTTP 503 "Codes d'authentification indisponibles : configuration à
vérifier." It is reachable only after a correct super-admin password, the API still starts, and
business roles are unaffected. Recovery after a key change is the reset command.

Existing super-admin sessions were opened without a code: migration `identity_0003` deletes them, and
`authenticate()` refuses a session whose user holds `super_admin` but is not enrolled (defence in depth).

### Lockout (all accounts)

`MAX_FAILED_SIGN_INS = 5` (contract constant, the issue's number). Each wrong password **and** each
wrong code is passed to `record_failed_sign_in(user_id, now, threshold, lock_until)`, which, under the
user row lock:

- if the account is locked (`locked_until > now`), changes nothing and returns `already_locked`;
- otherwise increments `failed_sign_ins`; if the new value reaches 5, sets `locked_until = lock_until`,
  sets the count back to 0, deletes the user's challenges and returns `locked_now`; else `counted`.

So a burst of parallel failures locks exactly once, failures queued behind the lock neither extend it
nor accumulate, and after the lock expires the count starts from 0. A completed sign-in resets the count
inside the session-opening operation. While `now < locked_until` every sign-in for the account is
refused, even with the right password; at `now == locked_until` it is open again. A locked account gets
**the same refusal** as a wrong password (401 "Identifiants invalides.", same argon2 cost), so the lock
reveals neither the account nor its state; the web message says "incorrect, or account temporarily
locked". The lock is temporary (`IDENTITY_LOCKOUT_MINUTES`, default 15) so nobody who knows the super
admin's address can lock out administration for good.

### Authenticator reset (operator command, accepted)

`python -m app.cli reset-authenticator --email <address>` clears the account's authenticator, failed
count and lock, and deletes its sessions and challenges, in one locked transaction; the next sign-in
enrols again. It is logged (`authenticator_reset`).

### Sign-in log

New table `identity.sign_in_events` (insert-only: the repository has no update or delete for it):
`id`, `at`, `user_id` (nullable), `outcome`, `account_locked` (true when this event caused the lock).
Outcomes (`SignInOutcome` literal in the contract): `signed_in`, `code_requested`, `password_failed`,
`code_failed`, `unknown_account`, `inactive_account`, `refused_locked`, `enrolled`,
`authenticator_unavailable`, `authenticator_reset`, `signed_out`.

**Event rule: every call of `login`, `verify_code` and `confirm_enrolment` writes exactly one event.**
`login`: `unknown_account`, `inactive_account`, `refused_locked`, `password_failed`, `signed_in`
(business role), `code_requested` (super admin) or `authenticator_unavailable` (super admin, right
password, TOTP key missing or malformed). `verify_code`: `signed_in`, `code_failed`, `refused_locked`,
`inactive_account` or `authenticator_unavailable` (stored secret does not decrypt); a missing, expired
or foreign challenge is `code_failed` with `user_id = NULL`. `confirm_enrolment`: `enrolled` (which is
also the sign-in), `code_failed`, `refused_locked`, `inactive_account` or `authenticator_unavailable`. Outside attempts: `reset_authenticator` writes one
`authenticator_reset`, `logout` of a live session one `signed_out`; `enrolment()` (reading the key)
writes none. **It never stores what was typed**: an attempt on an unknown address records
`user_id = NULL` and no address, because that field can hold a mistyped password. No IP or user agent
(the API sees the web server, not the person). `GET /admin/sign-ins?limit=&user_id=` (`{super_admin}`)
returns newest first, `limit` 1..500 (default 100), each row joined with the account's e-mail.

### Invitations by e-mail (ruling 15-2)

`kernel/mail.py`: `MailSettings` (`SMTP_HOST`, `SMTP_PORT` default 587, `SMTP_USER`, `SMTP_PASSWORD`
secret, `SMTP_FROM`, `SMTP_TLS` = `starttls` (default) | `ssl` | `none`, `SMTP_TIMEOUT_SECONDS` default
10); `SmtpMailer.send(to, subject, body)` with `smtplib` (`SMTP` +
`starttls(context=ssl.create_default_context())`, or `SMTP_SSL`), `login` only when a user is set,
`EmailMessage` (refuses CR/LF in headers); `default_mailer()` returns `None` when host or sender is
blank, **or when a user is set with `SMTP_TLS=none`** (credentials are never sent in clear);
`RecordingMailer` for tests. Every failure raises `MailFailed` whose message is only the exception
class name: smtplib errors can carry the server's reply, which may echo the recipient.

`invite()` stores the invitation **first**, then sends a plain-text French and Arabic message holding
the link and the expiry date, synchronously (bounded by the timeout). `IssuedInvitation.delivery` is
`sent`, `not_configured` or `failed`; nothing after the invitation is stored can fail the request:
building the mailer and sending both run inside one `try` (any exception → `failed`), and
`default_mailer()` itself turns malformed SMTP settings (for example a non-numeric `SMTP_PORT`) into
`None` with one warning that names the variable and not its value (→ `not_configured`). `POST /admin/invitations` returns `delivery`, and returns `token` and `link` **only when the
e-mail was not sent** (null when `sent`).

`IDENTITY_INVITE_URL` default becomes `http://localhost:3000/fr/invitation`; the web proxy also learns
`/invitation` so existing `.env` files with the old value are redirected to `/fr/invitation` by
next-intl (browsers keep the fragment across a redirect without one).

### Done-when, tested automatically

The Docker smoke (U7) now proves the whole chain except the browser's script: the phase-B stack gets
`SMTP_HOST=127.0.0.1`, `SMTP_PORT=2525`, `SMTP_TLS=none`, `SMTP_FROM=smoke@example.test`, and
`smoke_pages.py`, which runs **inside the `api` container**, starts a minimal SMTP sink on
`127.0.0.1:2525` for the duration of the run (a test fixture in the smoke script, not a Compose service:
ruling 15-2 forbids a mail catcher in Compose and none is added). The phase-B env also sets
`IDENTITY_INVITE_URL=http://web:3000/fr/invitation`, the web address seen from the `api` container
(`smoke_pages.py:16` `WEB`). The smoke then: enrols the super admin and signs in with a code; invites a
user and requires `delivery == "sent"` with no `token` or `link` in the response; reads the link **from
the captured e-mail**; requires it to start with `f"{WEB}/fr/invitation#"`; fetches **that URL** (minus
its fragment, as a browser does) and requires 200 and the invitation marker; redeems the token
taken from the e-mail's fragment; signs in as the invited user. Removing the e-mail sending, breaking the
link, or removing the page fails the smoke. The only step not automated is the browser executing the
form's hash-reading effect; its logic is a pure exported function (`tokenFromHash`) with unit tests, and
the effect is covered by browser QA.

### Web (in scope, because the Done-when and ruling 15-1 need it)

- **Sign-in** handles the challenge: the server action keeps the API's challenge token in an HttpOnly
  web cookie `afi_web_challenge` (`Max-Age` from `expires_at`) and redirects to
  `/{locale}/sign-in/code` or `/{locale}/sign-in/enrol`.
- **Code and enrolment** pages share one code form; the enrolment page also shows the base32 key in
  groups of four and an `otpauth://` link.
- **Invitation** page `/{locale}/invitation`: a client component reads `location.hash` through
  `tokenFromHash`, removes it from the address bar (`history.replaceState`), and posts token, display
  name and password (twice) through a server action; success redirects to sign-in with a notice.
- **Admin** page replaces the placeholder: invitation form showing "sent", "not sent: e-mail not
  configured" or "not sent: delivery failed" with the link as fallback, and the sign-in log table (last 50).

### Rules (each has a test that fails if it is broken)

| # | Rule | Test |
| --- | --- | --- |
| R1 | `login` never returns a `SessionGrant` for an account holding `super_admin`; a session for such an account exists only after a valid code or a confirmed enrolment. | `modules/identity/tests/test_two_step.py::test_super_admin_password_alone_never_opens_a_session`, `::test_code_opens_the_session` |
| R2 | `authenticate` refuses a session of a `super_admin` who is not enrolled; migration `identity_0003` deletes pre-existing super-admin sessions. | `test_two_step.py::test_unenrolled_super_admin_session_is_refused`, `test_sql_repository.py::test_migration_drops_super_admin_sessions` |
| R3 | TOTP matches RFC 4226 and RFC 6238 test vectors; a code is accepted for steps t-1, t, t+1 and refused for t-2 and t+2; a code whose step is not strictly greater than the last accepted step is refused (replay). | `tests/test_totp.py::test_rfc4226_vectors`, `::test_rfc6238_vectors`, `::test_window_boundaries`, `test_two_step.py::test_code_cannot_be_replayed` |
| R4 | A challenge is single use, valid strictly before `expires_at`, refused at and after it, and a new challenge invalidates the user's older ones. | `test_two_step.py::test_challenge_expiry_boundary`, `::test_new_challenge_replaces_old`, `repository_contract.py::test_challenge_is_single_use` |
| R5 | Four consecutive failures leave the account open; the fifth locks it for `IDENTITY_LOCKOUT_MINUTES`; wrong codes count like wrong passwords; a completed sign-in resets the count. | `tests/test_lockout.py::test_fifth_failure_locks`, `::test_four_failures_then_success_resets`, `::test_wrong_codes_count` |
| R6 | While locked, even the right password is refused with the same message and status as a wrong one, for business roles and for the super admin (no challenge is issued, also when the lock lands during password verification); failures during the lock return `already_locked`, change neither `locked_until` nor the count; at `locked_until` exactly the account opens with a count of 0. | `test_lockout.py::test_locked_refusal_is_uniform`, `::test_lock_boundary`, `::test_lock_during_super_admin_login_gives_401`, `repository_contract.py::test_failure_while_locked_changes_nothing`, `::test_challenge_refused_while_locked` |
| R7 | Ten parallel failures on a count of 0 give exactly one `locked_now`, four `counted` and five `already_locked`; the final count is 0 and `locked_until` is the one set by the locking call. | `test_sql_repository.py::test_concurrent_failures_lock_once`, `repository_contract.py::test_failures_in_sequence_lock_once` |
| R8 | The TOTP secret is stored only encrypted (AES-GCM, bound to the user id); a ciphertext moved to another user, a tampered ciphertext or a wrong key does not decrypt; a missing key gives `AuthenticatorUnavailable` (503), never a session and never a crash at startup. | `tests/test_secretbox.py::test_round_trip_and_tamper`, `::test_other_user_cannot_decrypt`, `repository_contract.py::test_totp_secret_never_stored_in_clear`, `test_two_step.py::test_missing_key_is_unavailable` |
| R9 | Every call of `login`, `verify_code` and `confirm_enrolment` writes exactly one sign-in event with the outcome listed in the event rule, including the exits that raise `AuthenticatorUnavailable`; an attempt on an unknown address stores no address and no typed text. | `test_lockout.py::test_every_attempt_writes_one_event` (parametrised over every outcome path of the three functions), `::test_unknown_account_stores_nothing_typed` |
| R10 | The sign-in log is readable only by an active super admin, newest first, `limit` bounded 1..500. | `test_service.py::test_list_sign_ins_requires_super_admin`, `::test_list_sign_ins_limit_bounds`, `app/tests/test_access.py` matrix rows |
| R11 | An invitation is created whether or not the e-mail goes out; `delivery` is `sent`, `not_configured` or `failed`; neither a send exception nor a mailer-construction error (including malformed SMTP settings) fails the request; `token` and `link` are returned only when not sent. | `test_service.py::test_invitation_delivery_states`, `::test_mailer_construction_error_is_failed`, `kernel/tests/test_mail.py::test_malformed_settings_mean_not_configured`, `test_http.py::test_invitation_hides_link_when_sent` |
| R12 | SMTP: STARTTLS by default, `SMTP_SSL` for `ssl`, no login without TLS (a user with `SMTP_TLS=none` means not configured); failure messages carry only the exception class. | `kernel/tests/test_mail.py::test_starttls_default`, `::test_ssl_mode`, `::test_no_credentials_without_tls`, `::test_failure_message_is_class_only` |
| R13 | No password, code, TOTP secret, challenge token, session or invitation token, SMTP password or e-mail body appears in a log line, an error message or a validation error. | `test_service.py::test_secrets_never_logged` (extended), `test_http.py::test_errors_do_not_echo_secrets` (extended to code bodies), `kernel/tests/test_mail.py::test_secrets_never_logged` |
| R14 | Responses that carry a challenge, an enrolment secret or a session are `Cache-Control: no-store`. | `test_http.py::test_sensitive_responses_are_not_cached` |
| R15 | The reset command clears the authenticator, the count and the lock, deletes sessions and challenges, and logs `authenticator_reset`. | `app/tests/test_cli_reset_authenticator.py::test_reset_forces_reenrolment` |
| R16 | Per-user serialisation: a reset and a code sign-in on the same account never leave a session behind the reset, whichever takes the row lock first (both orders forced with the row lock held by an uncommitted transaction); a lock committed before a session- or challenge-opening operation stops it; the session is inserted in the same transaction that consumes the challenge. | `test_sql_repository.py::test_code_sign_in_waits_for_reset`, `::test_reset_waits_for_uncommitted_code_sign_in`, `::test_lock_stops_password_session`, `::test_lock_stops_challenge`, `repository_contract.py::test_session_and_challenge_change_together` |
| R17 | A code body of 1..256 characters is always a counted attempt when wrong; 257 characters or a non-string is a 422 and not counted. | `test_http.py::test_code_length_boundary` |
| R18 | Done-when: an invitation e-mail is actually sent over SMTP, holds a link starting with the configured web address `/fr/invitation#`, that exact URL is served with the invitation page, and the token from the e-mail creates an account that can sign in; the API response then holds no link. | `scripts/docker/smoke_pages.py` checks "invitation e-mail received", "invitation page served", "invitation accepted", "sign-in invited user" (CI `images` job); `ops_tests/test_smoke.py::test_invitation_link_comes_from_the_email` |

## Work units

All Python paths are under `platform/`. Tests run per module (the machine is short of RAM): never the
whole suite. No unit installs anything, creates an environment or starts a service. The touch budget is
about 5 files; the two units above it say why.

### U0: identity contract additions

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `modules/identity/contract.py`, `modules/identity/tests/test_contract.py`
- **Change:**
  - Constants: `MAX_FAILED_SIGN_INS = 5`, `TOTP_DIGITS = 6`, `TOTP_PERIOD_SECONDS = 30`,
    `TOTP_DRIFT_STEPS = 1`, `TOTP_ISSUER = "AFI"`, `CHALLENGE_COOKIE = "afi_challenge"`,
    `MAX_SIGN_IN_LOG_LIMIT = 500`, `MAX_CODE_INPUT_LENGTH = 256`.
  - Types: `ChallengeStep = Literal["code", "enrol"]`;
    `ChallengeGrant(token: str, step: ChallengeStep, user_id: str, expires_at: AwareDatetime)`;
    `Enrolment(secret: str, otpauth_uri: str, account: str, issuer: str)`;
    `SignInOutcome = Literal["signed_in", "code_requested", "password_failed", "code_failed",
    "unknown_account", "inactive_account", "refused_locked", "enrolled", "authenticator_unavailable",
    "authenticator_reset", "signed_out"]` written as one `Literal[...]` the web test can parse with a regex, like `Role`;
    `SignInEvent(id: str, at: AwareDatetime, user_id: str | None, email: str | None,
    outcome: SignInOutcome, account_locked: bool = False)`;
    `InvitationDelivery = Literal["sent", "not_configured", "failed"]`;
    `IssuedInvitation` gains `delivery: InvitationDelivery = "not_configured"` (the default keeps the
    current service valid until U4); `ResetOutcome = Literal["reset", "not_enrolled"]`.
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
  `::test_new_functions_are_exposed`, `::test_lockout_constant_is_five`. Keep the existing assertions
  about `PLANNED`.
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
    upper case); `from_base32(text) -> bytes` (padding restored); `hotp(secret: bytes, counter: int,
    digits: int = 6) -> str` (RFC 4226, HMAC-SHA1, dynamic truncation, zero-padded);
    `step_of(at: datetime, period: int = 30) -> int` (`floor(at.timestamp() / period)`, `at` must be
    aware); `normalise(code: str) -> str | None` (remove ASCII spaces, map U+0660-0669 and U+06F0-06F9
    to `0-9`, return only if `re.fullmatch(r"[0-9]{6}")`); `match(secret, code, at, *, after_step:
    int | None, drift: int = 1, period: int = 30) -> int | None` (returns the matching step in
    `[t-drift, t+drift]` that is `> after_step`, comparing every candidate with `hmac.compare_digest`,
    no early exit); `provisioning_uri(secret, account, issuer) -> str`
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
  - `::test_base32_round_trip`, `::test_provisioning_uri` (parse it back: scheme, label, every
    parameter; an address with `+` is escaped).
  - `test_secretbox.py::test_round_trip_and_tamper` (flip one byte → `SecretUnreadable`),
    `::test_other_user_cannot_decrypt` (other `aad`), `::test_wrong_key`, `::test_parse_key`
    (31, 32, 33 bytes; garbage), `::test_nonce_differs`.
- **Done when:** `cd platform && pytest modules/identity/tests/test_totp.py modules/identity/tests/test_secretbox.py -rs`
  is green (needs `cryptography` in the provided environment; the dispatching session provides it).

### U2a: SMTP sender

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `kernel/mail.py` (new), `kernel/tests/test_mail.py` (new), `conftest.py` (platform root)
- **Change:**
  - `kernel/mail.py`: `MailSettings(BaseSettings)` with `env_prefix="SMTP_"`,
    `env_file=REPO_ROOT / ".env"`, `extra="ignore"`, `hide_input_in_errors=True`; fields `host: str = ""`,
    `port: int = Field(587, ge=1, le=65535)`, `user: str = ""`, `password: SecretStr = SecretStr("")`,
    `from_address: str = Field("", validation_alias="SMTP_FROM")`,
    `tls: Literal["starttls", "ssl", "none"] = "starttls"`,
    `timeout_seconds: float = Field(10, ge=1, le=60)`; `ENV_NAMES: tuple[str, ...]` listing the seven
    variable names; `get_mail_settings()` with `lru_cache`. `class Mailer(Protocol): def send(self, to:
    str, subject: str, body: str) -> None`. `class MailFailed(RuntimeError)`. `SmtpMailer(settings)`:
    builds an `EmailMessage` (From, To, Subject, plain-text UTF-8 body), connects with
    `smtplib.SMTP(host, port, timeout=...)` then `starttls(context=ssl.create_default_context())` for
    `starttls`, or `smtplib.SMTP_SSL(..., context=...)` for `ssl`, plain for `none`;
    `login(user, password)` only when `user`; `send_message`; `quit` in `finally`. Any exception becomes
    `MailFailed(type(exc).__name__)`. `default_mailer() -> Mailer | None`: catches a
    `pydantic.ValidationError` from `get_mail_settings()` (malformed value) and returns `None` with one
    warning naming the field (`err["loc"]`) and never the value; `None` when `host` or `from_address`
    is blank, or when `user` is set with `tls == "none"` (one `log.warning` naming the
    variables, never their values). `RecordingMailer(fail: bool = False)` keeping `.sent: list[tuple[str,
    str, str]]` and raising `MailFailed("RecordingMailer")` when `fail`. Kernel imports no module.
  - `conftest.py`: next to `:45-46`, `os.environ["SMTP_HOST"] = ""` and `os.environ["SMTP_USER"] = ""`
    with the same kind of comment (the suite never sends a real e-mail whatever a developer `.env` holds).
- **Tests:** `kernel/tests/test_mail.py` (monkeypatch `smtplib.SMTP` / `smtplib.SMTP_SSL` with a fake
  class recording calls; no network): `::test_not_configured_without_host_or_sender`,
  `::test_starttls_default` (starttls before login, login with the user, one message whose
  From/To/Subject match and body is UTF-8), `::test_ssl_mode`, `::test_no_login_without_user`,
  `::test_no_credentials_without_tls`, `::test_failure_message_is_class_only` (fake raises
  `SMTPRecipientsRefused` holding the recipient; `MailFailed` text is the class name only),
  `::test_header_injection_refused` (a `to` containing CR/LF raises `MailFailed`, nothing sent),
  `::test_malformed_settings_mean_not_configured` (`SMTP_PORT=invalid`, also with a blank host:
  `default_mailer()` is `None`, the warning names `port` and not the value),
  `::test_secrets_never_logged` (caplog DEBUG: password and body absent; a malformed `SMTP_PASSWORD`-adjacent
  setting never echoes the password).
- **Done when:** `cd platform && pytest kernel/tests/test_mail.py -rs` is green and `lint-imports` passes.

### U2b: identity settings and documentation

- **Module:** `platform/modules/identity` (settings), `platform/kernel` (one doc test), repo-root docs
- **Depends on:** U2a (the doc test imports `kernel.mail.ENV_NAMES`)
- **Files:** `modules/identity/settings.py`, `modules/identity/tests/test_settings_documented.py`,
  `kernel/tests/test_mail_documented.py` (new), `../.env.example`, `../README.md`
- **Change:**
  - `settings.py`: add `totp_key: SecretStr = SecretStr("")`,
    `lockout_minutes: int = Field(15, ge=1, le=1440)`,
    `challenge_ttl_minutes: int = Field(5, ge=1, le=15)`; property `totp_key_bytes -> bytes | None`
    (urlsafe base64, padding optional, exactly 32 bytes, else `None`; implemented locally with `base64`
    so this unit does not depend on U1); `invite_url` default `http://localhost:3000/fr/invitation`.
  - `test_settings_documented.py`: count 7 → 10; add `IDENTITY_TOTP_KEY` to the must-be-blank list;
    add `test_totp_key_bytes` (31, 32, 33 bytes, garbage, blank).
  - `kernel/tests/test_mail_documented.py`: each name in `ENV_NAMES` appears as `^NAME=` in
    `.env.example` and in backticks in `README.md`; `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` blank in
    `.env.example`; skip silently when the files are absent (like identity's test).
  - `../.env.example`: under the identity block, `IDENTITY_TOTP_KEY=` (French comment and the generation
    command `python -c "import base64,secrets;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`),
    `IDENTITY_LOCKOUT_MINUTES=15`, `IDENTITY_CHALLENGE_TTL_MINUTES=5`, `IDENTITY_INVITE_URL` changed to
    `http://localhost:3000/fr/invitation`; a new SMTP block with every `SMTP_*` name, blank except
    `SMTP_PORT=587`, `SMTP_TLS=starttls`, `SMTP_TIMEOUT_SECONDS=10`, commented "vide = invitations créées
    mais non envoyées".
  - `../README.md`: settings table rows for the three new `IDENTITY_*` and the seven `SMTP_*` (French),
    the invite URL default updated, the identity module status row (`:256` area) mentioning codes,
    lockout, sign-in log and e-mail invitations, and one line on `reset-authenticator`. No real host or
    address: `smtp.example.test` at most.
- **Done when:** `cd platform && pytest modules/identity/tests/test_settings_documented.py kernel/tests/test_mail_documented.py -rs`
  is green.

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
    account_locked: bool = False)`; `FailureResult = Literal["counted", "locked_now", "already_locked"]`.
  - New protocol methods. Each "locked" method is one atomic operation under the per-user rule
    (SQL: one transaction starting with the user row `FOR UPDATE`; memory: the adapter lock):
    - `record_failed_sign_in(user_id, *, now, threshold: int, lock_until: datetime) -> FailureResult`
      (locked): `locked_until > now` → `already_locked`, nothing changed; else count + 1; reaching
      `threshold` → `locked_until = lock_until`, count 0, delete the user's challenges, `locked_now`;
      else `counted`.
    - `open_password_session(session: SessionRecord, *, now) -> bool` (locked): user active and not
      locked (`locked_until` null or `<= now`) → insert the session, count 0, `True`; else `False`.
    - `open_challenge(record, *, now) -> bool` (locked): user active and not locked → deletes the user's
      other challenges, inserts this one, `True`; else changes nothing, `False`.
    - `get_challenge(token_hash) -> ChallengeRecord | None`.
    - `open_code_session(token_hash, *, user_id, step: int, now, session: SessionRecord) -> bool`
      (locked): requires the user active, not locked, enrolled, `totp_last_step` null or `< step`, and
      the challenge present, of this user, step `code`, `expires_at > now`; then deletes the challenge,
      sets `totp_last_step = step`, count 0, inserts the session, `True`; otherwise changes nothing,
      `False`.
    - `open_enrolment_session(token_hash, *, user_id, step: int, now, session: SessionRecord) -> bool`
      (locked): same with step `enrol` and the user not enrolled; copies the challenge's `totp_secret`
      onto the user, `totp_enrolled_at = now`, `totp_last_step = step`, count 0, deletes the challenge,
      inserts the session.
    - `reset_authenticator(user_id) -> None` (locked): the five new user fields back to their defaults,
      deletes the user's sessions and challenges.
    - `add_sign_in_event(record) -> None`; `list_sign_in_events(*, user_id: str | None, limit: int)
      -> list[SignInEvent]` (newest first, ties by id; `email` from the user, `None` when `user_id` is
      null).
  - `MemoryRepository`: implement each under the existing lock.
- **Tests (in `repository_contract.py`, so U3b's SQL run inherits them):**
  `test_failures_in_sequence_lock_once` (calls 1-4 `counted`, 5 `locked_now`, 6-10 `already_locked`;
  count 0; `locked_until` from call 5), `test_failure_while_locked_changes_nothing` (a later
  `lock_until` passed while locked is ignored), `test_failure_after_lock_expiry_counts_from_zero`,
  `test_password_session_refused_while_locked`, `test_challenge_refused_while_locked`,
  `test_challenge_is_single_use`,
  `test_challenge_expiry_boundary` (`now = expires_at` → `False`), `test_new_challenge_replaces_old`,
  `test_code_session_refuses_replayed_step`, `test_session_and_challenge_change_together` (after a
  refused `open_code_session` neither the session nor the challenge state changed; after an accepted
  one both did), `test_enrolment_moves_secret_once`, `test_totp_secret_never_stored_in_clear`,
  `test_reset_authenticator_clears_everything`, `test_sign_in_events_newest_first_and_limited`,
  `test_unknown_account_event_has_no_email`. `test_memory_repository.py` keeps subclassing the contract.
- **Done when:** `cd platform && pytest modules/identity/tests/test_memory_repository.py -rs` is green.

### U3b: SQL adapter and migration

- **Module:** `platform/modules/identity`, `platform/kernel` (one inventory line)
- **Depends on:** U3a
- **Files:** `modules/identity/adapters/sql.py`,
  `modules/identity/migrations/identity_0003_sign_in_security.py` (new),
  `modules/identity/tests/test_sql_repository.py`, `kernel/tests/test_migrations_all.py`
- **Change:**
  - `sql.py`: the five `users` columns (`totp_secret Text NULL`, `totp_enrolled_at timestamptz NULL`,
    `totp_last_step BigInteger NULL`, `failed_sign_ins Integer NOT NULL server_default 0`,
    `locked_until timestamptz NULL`); table `sign_in_challenges` (`token_hash String(64)` PK, `user_id`
    FK `users.id` `ON DELETE CASCADE`, `step String(8)`, `totp_secret Text NULL`, `created_at`,
    `expires_at`; index `ix_identity_sign_in_challenges_user_id`); table `sign_in_events` (`id
    String(32)` PK, `at timestamptz`, `user_id` FK `users.id` NULL, `outcome String(32)`,
    `account_locked Boolean NOT NULL server_default false`; indexes `ix_identity_sign_in_events_at`,
    `ix_identity_sign_in_events_user_id`). Map the new `UserRecord` fields.
    Every "locked" method: `with _migrated(), self.engine.begin() as conn:` then
    `SELECT ... FROM users WHERE id = :uid FOR UPDATE`, re-check the conditions in Python on that row and
    on the challenge row (`SELECT ... FROM sign_in_challenges WHERE token_hash = :h`), then the writes,
    all in that transaction (the session insert is a plain `insert(sessions)` on the same `conn`, not a
    call to `add_session`). `SqlRepository.__init__(engine=None, *, after_lock: Callable[[str], None] |
    None = None)`: a test seam called with the operation name right after the `FOR UPDATE` returns
    (default `None`, never set in production). A missing user row makes `open_*` return `False`, `record_failed_sign_in`
    return `counted` without writing, and `reset_authenticator` do nothing. `add_session` stays for
    compatibility.
  - Migration `identity_0003` (`down_revision = "identity_0002"`), frozen copy of the definitions:
    `op.add_column(..., schema="identity")` for the five columns, the two tables and three indexes, then
    `DELETE FROM identity.sessions s USING identity.users u WHERE s.user_id = u.id AND u.roles @>
    '["super_admin"]'::jsonb` (R2). Downgrade drops the tables and columns.
  - `test_migrations_all.py:42`: add `"sign_in_challenges", "sign_in_events"` to identity's set.
  - `test_sql_repository.py:143`: the head assertion `{"identity": "identity_0002"}` becomes
    `identity_0003`.
- **Tests:** the inherited contract suite, plus (integration, PostgreSQL):
  `test_sql_repository.py::test_concurrent_failures_lock_once` (10 threads, same `now` and `lock_until`:
  results are exactly 1 `locked_now`, 4 `counted`, 5 `already_locked`; final count 0),
  `::test_concurrent_code_sessions_once` (two threads on one challenge: one `True`, one session row),
  `::test_code_sign_in_waits_for_reset` (reset runs with an `after_lock` hook that blocks on an event, so
  it holds the row lock uncommitted; `open_code_session` in a second thread blocks; release; the reset
  commits, the sign-in returns `False`; no session exists),
  `::test_reset_waits_for_uncommitted_code_sign_in` (the reverse: `open_code_session` holds the lock via
  its `after_lock` hook; `reset_authenticator` in a second thread blocks; release; the sign-in commits its
  session, then the reset deletes it; no session exists and the user is not enrolled),
  `::test_lock_stops_password_session` and `::test_lock_stops_challenge` (lock committed first →
  `open_password_session` / `open_challenge` return `False`),
  `::test_migration_drops_super_admin_sessions` (upgrade to `identity_0002`, insert a super-admin and a
  business session, upgrade to head: only the business session remains). Skipped locally without
  PostgreSQL, run in CI.
- **Done when:** `cd platform && pytest modules/identity/tests/test_sql_repository.py kernel/tests/test_migrations_all.py -rs`
  is green with PostgreSQL available.

### U4: service (two-step, lockout, log, delivery) and test helpers

- **Module:** `platform/modules/identity`
- **Depends on:** U0, U1, U2a, U2b, U3a
- **Files:** `modules/identity/service.py`, `modules/identity/testing.py`,
  `modules/identity/tests/test_service.py`, `modules/identity/tests/test_two_step.py` (new),
  `modules/identity/tests/test_lockout.py` (new)
- **Change:**
  - `mailer() -> Mailer | None` factory returning `kernel.mail.default_mailer()` (monkeypatchable like
    `repository()`); `_totp_key()` raising `AuthenticatorUnavailable` when `settings.totp_key_bytes is
    None`; `_event(repo, outcome, user_id, now, locked=False)` writing a `SignInEventRecord` with a new
    `uuid4().hex` id; `_fail(repo, rec, now)` calling `record_failed_sign_in(threshold=
    MAX_FAILED_SIGN_INS, lock_until=now + lockout_minutes)` and returning the result.
  - `login(email, password, *, now, repo)`, one event per call: unknown → `verify_dummy`,
    `unknown_account`, refuse; inactive → `verify_dummy`, `inactive_account`, refuse; locked
    (`now < locked_until`) → verify the password anyway, `refused_locked`, refuse; wrong password →
    `_fail`: `already_locked` → `refused_locked`; else `password_failed` with `account_locked = (result ==
    "locked_now")`; refuse. Correct: rehash as today. Business role: `open_password_session`; `False` →
    `refused_locked`, refuse; `True` → `signed_in`, return the grant. `super_admin`: `_totp_key()`; on
    `AuthenticatorUnavailable` write `authenticator_unavailable` and re-raise (no failure counted);
    enrolled → `code` challenge; not enrolled → `totp.new_secret()` encrypted with
    `aad = b"identity.totp:" + user_id` on an `enrol` challenge; `open_challenge(record, now=now)`;
    `False` (locked or deactivated meanwhile) → `refused_locked`, refuse with the uniform 401; `True` →
    `code_requested`, return `ChallengeGrant`. Every refusal is `NotAuthenticated(_BAD_CREDENTIALS)` (unchanged text).
  - `verify_code(token, code, *, now, repo)`, one event per call: reject any `code` longer than
    `MAX_CODE_INPUT_LENGTH` as a failed attempt too (defensive; HTTP caps it). Challenge missing,
    expired or not `code` → `code_failed` with `user_id None`, `NotAuthenticated(_BAD_CODE)`
    ("Code invalide ou connexion expirée."). User inactive → `inactive_account`; locked →
    `refused_locked`. Decrypt the user's secret; on `SecretUnreadable` write one `authenticator_unavailable`
    event with the user's id, log one warning without values, do not count a failure (the person did nothing
    wrong), and raise `AuthenticatorUnavailable`.
    `normalise` then `match(after_step=totp_last_step)`; a match → `open_code_session(..., session=new
    SessionRecord)`; `True` → `signed_in`, return the grant; no match or `False` → `_fail` →
    `already_locked` gives `refused_locked`, else `code_failed` (with `account_locked`); refuse.
  - `enrolment(token, *, now, repo)`: valid `enrol` challenge → decrypt its secret →
    `Enrolment(secret=to_base32(...), otpauth_uri=provisioning_uri(secret, user.email, TOTP_ISSUER),
    account=user.email, issuer=TOTP_ISSUER)`; else `NotAuthenticated(_BAD_CODE)`. No event.
  - `confirm_enrolment(token, code, *, now, repo)`: as `verify_code` against the challenge's secret with
    `after_step=None` and `open_enrolment_session`; success writes one `enrolled` event.
  - `authenticate`: additionally refuse when the user holds `super_admin` and `totp_enrolled_at is None`.
  - `logout`: when the session resolves to a user, one `signed_out` event (still idempotent).
  - `reset_authenticator(email, *, now, repo)`: unknown address → `InvalidInput("Compte introuvable.")`;
    otherwise `repo.reset_authenticator`, one `authenticator_reset` event, return `"reset"` if the
    account was enrolled, else `"not_enrolled"` (count and lock are cleared either way).
  - `list_sign_ins(requested_by, *, user_id, limit, repo)`: `NotAllowed` unless the requester is an active
    super admin; `InvalidInput` unless `1 <= limit <= MAX_SIGN_IN_LOG_LIMIT`.
  - `invite`: after `repo.add_invitation`, one `try/except Exception` around both `m = mailer()` and
    `m.send(invitation.email, subject, body)`: `m is None` → `not_configured`; sent → `sent`; any
    exception → `failed`
    (`log.warning("Invitation %s non envoyée: %s", invitation.id, type(exc).__name__)`, nothing else).
    Subject `"Invitation à la plateforme AFI / دعوة إلى منصة AFI"`; body: a short French paragraph, the
    link alone on its line, the expiry (`expires_at` ISO, UTC), then the same in Arabic. Returns
    `IssuedInvitation(..., delivery=...)`.
  - `ensure_super_admin`: when it returns `created` or `exists` and the TOTP key is unusable, one
    `log.warning` saying the super admin cannot sign in until `IDENTITY_TOTP_KEY` is set (no value).
  - `testing.py`: `use_memory_identity` also patches `service.mailer` to return `None` and sets a per-test
    random `IDENTITY_TOTP_KEY` (monkeypatch env, `get_identity_settings.cache_clear()`); new
    `enrol_super_admin(repo, user, *, now=None) -> bytes` (stores an encrypted secret and
    `totp_enrolled_at` through the repository, returns the raw secret); new `current_code(secret,
    now=None) -> str`; `signed_in_client` for a role list containing `super_admin` enrols the account and
    goes through `contract.login` + `contract.verify_code`; `sign_in` keeps its contract for business
    roles.
- **Tests:**
  - `test_two_step.py`: `test_super_admin_password_alone_never_opens_a_session` (enrolled and not),
    `test_code_opens_the_session`, `test_code_cannot_be_replayed` (same code again after success, with a
    new challenge, refused), `test_code_window` (t±1 ok, t±2 refused), `test_challenge_expiry_boundary`,
    `test_new_challenge_replaces_old`, `test_enrolment_flow` (`login` → `enrol` → `enrolment()` gives a
    32-character base32 secret and a URI holding it → `confirm_enrolment` with a correct code → session;
    the next `login` gives a `code` challenge), `test_enrolment_rejects_wrong_code`,
    `test_missing_key_is_unavailable` (super admin → `AuthenticatorUnavailable` and one
    `authenticator_unavailable` event; a business role still signs in), `test_changed_key_is_unavailable`, `test_unenrolled_super_admin_session_is_refused`,
    `test_business_role_unchanged`.
  - `test_lockout.py`: `test_fifth_failure_locks`, `test_four_failures_then_success_resets`,
    `test_wrong_codes_count` (3 wrong passwords + 2 wrong codes lock), `test_locked_refusal_is_uniform`
    (same exception type and message for unknown, wrong password, inactive, locked-with-right-password;
    one argon2 verification each, counted by monkeypatch), `test_lock_during_super_admin_login_gives_401`
    (a repository wrapper locks the account between the password check and `open_challenge`: `login`
    raises `NotAuthenticated`, no challenge exists, event `refused_locked`), `test_lock_boundary` (`locked_until - 1 µs`
    refused, exactly `locked_until` accepted, then 4 failures do not lock), `test_every_attempt_writes_one_event`
    (parametrised over every path of `login`, `verify_code`, `confirm_enrolment` listed in the event rule:
    event count grows by exactly 1 with the expected outcome and `account_locked` only on the locking
    call), `test_unknown_account_stores_nothing_typed`, `test_reset_authenticator`.
  - `test_service.py`: `test_invitation_delivery_states` (`None` mailer → `not_configured`;
    `RecordingMailer` → `sent`, one message to the normalised address whose body holds the link and the
    expiry; `RecordingMailer(fail=True)` → `failed`, invitation still stored and redeemable),
    `test_mailer_construction_error_is_failed` (`service.mailer` raising → `failed`, invitation stored),
    `test_list_sign_ins_requires_super_admin`, `test_list_sign_ins_limit_bounds` (0 and 501 refused, 1 and
    500 accepted); extend `test_secrets_never_logged` with a TOTP code, the base32 secret, the challenge
    token, the invitation link and token, and a failing `RecordingMailer`. Update existing tests that
    assumed `login` returns a `SessionGrant` for a super admin.
- **Done when:** `cd platform && pytest modules/identity/tests/test_service.py modules/identity/tests/test_two_step.py modules/identity/tests/test_lockout.py modules/identity/tests/test_contract.py modules/identity/tests/test_memory_repository.py -rs`
  is green. (`test_http.py` and `app/tests/test_access.py` super-admin cases may be red until U5.)

### U5: HTTP routes and the access matrix

- **Module:** `platform/modules/identity` (HTTP adapter), `platform/app`
- **Depends on:** U4
- **Files:** `modules/identity/adapters/http.py`, `modules/identity/tests/test_http.py`,
  `modules/identity/testing.py`, `app/access.py`, `app/tests/test_access.py`
- **Change:**
  - `http.py`: `POST /auth/login` → `SessionGrant`: 200 `UserOut` + `afi_session` as today;
    `ChallengeGrant`: status 202, body `ChallengeOut(step, expires_at)`, cookie `afi_challenge`
    (`httponly`, `samesite="lax"`, `path="/auth"`, `max_age = challenge_ttl_minutes * 60`,
    `secure=settings.cookie_secure`). `CodeIn(_Body)` with `code: str = Field(min_length=1,
    max_length=MAX_CODE_INPUT_LENGTH)` (R17). `POST /auth/login/code` and `POST /auth/enrolment`
    (challenge from the cookie; 200 `UserOut`, set `afi_session`, delete `afi_challenge` with
    `path="/auth"`); `GET /auth/enrolment` → `EnrolmentOut(secret, otpauth_uri, account, issuer)`. A
    missing cookie or `NotAuthenticated` → 401 "Code invalide ou connexion expirée." (a missing cookie
    still calls the service with an empty token so the attempt is logged); `AuthenticatorUnavailable` →
    503 "Codes d'authentification indisponibles : configuration à vérifier." `Cache-Control: no-store` on
    every response of `/auth/login`, `/auth/login/code`, `/auth/enrolment`. `GET /admin/sign-ins`
    (`limit: int = Query(100, ge=1, le=500)`, `user_id: str | None = Query(None,
    pattern="^[0-9a-f]{32}$")`) → `list[SignInEventOut]`. `InvitationOut` gains `delivery`; `token` and
    `link` become `str | None`, set only when `delivery != "sent"`.
  - `testing.py`: add `sign_in_super_admin(client, email, password, secret)` driving the HTTP flow.
  - `access.py`: `("POST", "/auth/login/code"): PUBLIC`, `("GET", "/auth/enrolment"): PUBLIC`,
    `("POST", "/auth/enrolment"): PUBLIC`, `("GET", "/admin/sign-ins"): frozenset({"super_admin"})`.
  - `test_access.py`: the four routes in `IDENTITY_ROUTES` (`:24-27`) and `LITERAL_MATRIX` (`:214-218`
    block); exclude `/admin/sign-ins` wherever `/admin/invitations` is excluded (`:284` and similar); the
    count at `:290` becomes `... + 4` with "identity codes and sign-in log: 4" in the comment. **This line
    conflicts with other open PRs often: on rebase, keep both sides' terms.** Super-admin tests (`:99`,
    `:119-120`, `:151-160`, `:346`) use `sign_in_super_admin` or `signed_in_client`. Add
    `test_super_admin_needs_a_code_over_http`.
- **Tests (`test_http.py`):** `test_login_challenge_for_super_admin` (202, no token in body, cookie
  attributes, no `afi_session`), `test_code_route_opens_session` (and deletes the challenge cookie),
  `test_enrolment_routes`, `test_wrong_code_is_401_and_counted`, `test_code_length_boundary` (256 wrong
  characters → 401 and one more failure counted; 257 → 422, count unchanged; a number → 422),
  `test_locked_login_is_indistinguishable`, `test_missing_totp_key_is_503`,
  `test_sensitive_responses_are_not_cached`, `test_sign_in_log_route` (newest first with `email`;
  `limit=0` and `501` → 422 with redacted body), `test_invitation_hides_link_when_sent`, extend
  `test_errors_do_not_echo_secrets` with a code body and a challenge cookie.
- **Done when:** `cd platform && pytest modules/identity -rs` and
  `cd platform && pytest app/tests/test_access.py -rs` are green, `lint-imports` passes.

### U6: operator command to reset an authenticator

- **Module:** `platform/app`
- **Depends on:** U4
- **Files:** `app/cli.py`, `app/tests/test_cli_reset_authenticator.py` (new)
- **Change:** subcommand `reset-authenticator --email ADDRESS` ("clear a staff account's authenticator,
  lockout and sessions; it enrols again at next sign-in (operator action)"), calling
  `identity.contract.reset_authenticator`. Prints `"Code d'authentification réinitialisé."` or
  `"Aucun code d'authentification enregistré pour ce compte ; verrouillage levé."`; unknown address →
  stderr `"Compte introuvable."`, exit 2. Never prints the address back. Add the subparser and its
  dispatch branch only.
- **Tests:** `::test_reset_forces_reenrolment` (memory identity, enrolled super admin with a session and
  a lock → command → session gone, not locked, next `login` gives an `enrol` challenge, log has
  `authenticator_reset`), `::test_unknown_address_exit_2`, `::test_output_does_not_echo_address`.
- **Done when:** `cd platform && pytest app/tests/test_cli_reset_authenticator.py -rs` is green.

### U7: Docker smoke proves the e-mailed invite flow

- **Module:** `scripts/docker`, `platform/ops_tests`
- **Depends on:** U5 (HTTP shape), U1 (`totp`), W0 (`invitation.title` message), W3 (page marker)
- **Files:** `scripts/docker/smoke.sh`, `scripts/docker/smoke_pages.py`, `platform/ops_tests/test_smoke.py`
- **Change:**
  - `smoke.sh` phase B (`:266-278`): add to `phase-b.env` a random `IDENTITY_TOTP_KEY` (urlsafe base64 of
    32 random bytes), `IDENTITY_INVITE_URL=http://web:3000/fr/invitation` (the same base as
    `smoke_pages.py:16` `WEB`; remove the `.env.example` line first), `SMTP_HOST=127.0.0.1`, `SMTP_PORT=2525`, `SMTP_TLS=none`,
    `SMTP_FROM=smoke@example.test` (after removing any `SMTP_*` line of `.env.example` with `grep -v`, as
    done for the super-admin lines); add the key to the forbidden log patterns (`:320-323`); add
    `"invitation": [fr["invitation"]["title"]]` to the config texts (`:280-301`); the PASS count at
    `:315` becomes 13.
  - `smoke_pages.py`: a minimal SMTP sink (`socketserver.ThreadingTCPServer` on `127.0.0.1:2525`,
    answering `220`, `250` to `EHLO`/`HELO`/`MAIL`/`RCPT`, `354` then collecting until `\r\n.\r\n`,
    `221` to `QUIT`; captured messages in a list), started by `run()` before the invitation and shut down
    in `finally`. `run(config, *, inbox=None)`: `inbox` is a callable returning captured messages; when
    `None`, `run` starts the sink and uses it (the parameter lets the Docker-free test inject a fake).
    `_login_super_admin(email, password)`: `POST /auth/login` must be 202 with `afi_challenge` →
    `GET /auth/enrolment` → `POST /auth/enrolment` with
    `totp.hotp(totp.from_base32(secret), totp.step_of(now))` (import `modules.identity.totp` inside the
    function) → `afi_session`. Checks, in order (names are the PASS lines): "sign-in super admin";
    "invitation created" (201, `delivery == "sent"`, `token` and `link` null); "invitation e-mail
    received" (one message to the invited address within 10 s, holding a URL that starts with
    `f"{WEB}/fr/invitation#"` and has a non-empty fragment); "invitation page served" (`GET` of **that
    URL without its fragment**, `follow=False`, is 200 with `data-testid="invitation-page"` holding the
    title text); "invitation accepted" (the
    fragment from the e-mail redeemed at `/auth/invitations/accept`); "sign-in invited user"; then the six
    existing page checks. Nothing printed holds a password, token, cookie, secret or the message body.
  - `ops_tests/test_smoke.py`: update `test_every_page_fetch_of_the_run_passes_follow_false` (`:348-371`)
    for the new flow (fake `_request` answers 202 with `afi_challenge` for the admin login, an enrolment
    body, 200 with `afi_session` for the code, `{"delivery": "sent", "token": null, "link": null}` for the
    invitation; fake `inbox`; web fetches now 5, all `follow=False`); add
    `test_invitation_link_comes_from_the_email` (the fake invitation response holds no token and the fake
    inbox holds a link with fragment `abc`: the web fetch is that link's URL without fragment and the
    accept request body carries `abc`; with an empty inbox, or a link on another host or port, the run
    fails at "invitation e-mail received"); `test_smoke_pages_prints_no_secret` must still pass.
- **Done when:** `bash -n scripts/docker/smoke.sh`, `cd platform && pytest ops_tests/test_smoke.py -rs`
  green; the full smoke is run by the dispatching session (`/dockerize-local`).

### W1: web auth backend and sign-in actions learn the challenge (7 files, over budget)

- **Module:** `web/`
- **Depends on:** none (codes against the HTTP contract written in this plan)
- **Files:** `web/lib/auth/types.ts`, `web/lib/auth/api.ts`, `web/lib/auth/dev.ts`,
  `web/lib/auth/cookie.ts`, `web/app/[locale]/sign-in/actions.ts`, `web/tests/auth.test.ts`,
  `web/tests/sign-in-actions.test.ts` (new)
- **Why over budget:** adding a kind to `LoginResult` breaks `actions.ts:24` at type level, and adding
  methods to `AuthBackend` breaks `dev.ts`; the type change and its only consumers must land in one unit
  for `npm run typecheck` to pass at the end of the wave (audit finding). Each edit is small.
- **Change:** `LoginResult` adds `{ kind: "challenge"; step: "code" | "enrol"; challenge: string;
  expiresAt: string }`. `AuthBackend` adds `verifyCode(challenge, code): Promise<LoginResult>`,
  `enrolment(challenge): Promise<Enrolment | null>` (`Enrolment = { secret, otpauthUri, account,
  issuer }`), `confirmEnrolment(challenge, code): Promise<LoginResult>`. `apiBackend(apiUrl, cookieName,
  fetchImpl, challengeCookieName = "afi_challenge")`: `login` handles 202 (challenge from the
  `afi_challenge` Set-Cookie, `step`/`expires_at` from the body; missing cookie → unavailable);
  `verifyCode`/`confirmEnrolment` POST `{code}` with header `cookie: afi_challenge=<challenge>`, 200 +
  `afi_session` → ok, 400/401/422 → invalid, else unavailable; `enrolment` GET → 200 parsed, 401 → null,
  else throws `AuthUnavailable`. Generalise the private `tokenFrom` to take a cookie name. `cookie.ts`:
  `CHALLENGE_COOKIE = "afi_web_challenge"`. `dev.ts`: the three methods (`invalid`, `invalid`, `null`);
  dev sign-in stays one step (refused in production).
  `actions.ts`: `SignInState.error` becomes `"invalid" | "unavailable" | "codeInvalid" |
  "challengeExpired" | "authenticatorUnavailable" | null`. `signIn`: `challenge` → set cookie
  `CHALLENGE_COOKIE` (`httpOnly`, `sameSite: "lax"`, `secure` in production, `path: "/"`, `maxAge` from
  `expiresAt`, at least 1 s) and redirect to `/${locale}/sign-in/code` or `/enrol` carrying a safe
  `next`; `invalid`/`unavailable` as today. New exported actions `verifyCode(prev, form)` and
  `confirmEnrolment(prev, form)`: read the challenge cookie (missing → `challengeExpired`), call the
  backend; ok → delete the challenge cookie, set the session cookie as `signIn` does, redirect with
  `landingPath`; invalid → `codeInvalid`; unavailable → `unavailable`.
- **Tests:** `auth.test.ts`: login 202 → challenge with the cookie value; 202 without cookie →
  unavailable; `verifyCode` ok / 401 invalid / 503 unavailable, the request carries the challenge cookie
  and the code body; `enrolment` 200 / 401 null / 500 throws; `confirmEnrolment` ok.
  `sign-in-actions.test.ts` (mock `@/lib/session`, `next/headers`, `next/navigation`): challenge → cookie
  set and redirect to `/fr/sign-in/code`; enrol → `/fr/sign-in/enrol`; `verifyCode` without cookie →
  `challengeExpired`; ok → session cookie set, challenge cookie deleted, redirect to `/fr/admin`;
  invalid → `codeInvalid`.
- **Done when:** `cd web && npm test -- tests/auth.test.ts tests/sign-in-actions.test.ts` and
  `npm run typecheck` pass.

### W0: web messages (fr and ar)

- **Module:** `web/`
- **Depends on:** U0 (the i18n test parses `SignInOutcome` from `contract.py`)
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/tests/i18n.test.ts`
- **Change:** add, in both languages (every Arabic value must contain Arabic script; codes and "AFI" go
  inside an Arabic sentence):
  - `signIn`: change `invalid` to "incorrect, or account temporarily locked"; add `invited`,
    `codeTitle`, `codeIntro`, `code`, `codeSubmit`, `codeInvalid`, `challengeExpired`, `enrolTitle`,
    `enrolIntro`, `enrolKey`, `enrolOpenApp`, `authenticatorUnavailable`.
  - `invitation`: `title`, `intro`, `displayName`, `password`, `passwordConfirm`, `passwordHint`
    (12 characters minimum), `submit`, `pending`, `missingToken`, `expired`, `mismatch`, `invalidInput`,
    `exists`, `unavailable`.
  - `admin`: `inviteTitle`, `email`, `roles`, `submit`, `pending`, `sent`, `notConfigured`, `failed`,
    `linkFallback`, `invalid`, `exists`, `unavailable`, `signInsTitle`, `signInsEmpty`, `at`,
    `account`, `unknownAccount`, `outcome`, `locked`, and `outcomes.<each SignInOutcome>`.
  - `i18n.test.ts`: the sign-in code list at `:63` becomes `["invalid", "unavailable", "codeInvalid",
    "challengeExpired", "authenticatorUnavailable"]`; a new test parses `SignInOutcome = Literal[...]`
    from `contract.py` (as roles at `:70`) and checks `admin.outcomes.<outcome>` in both catalogues; a
    test that the six `invitation.*` error codes exist.
- **Done when:** `cd web && npm test -- tests/i18n.test.ts` passes.

### W2: sign-in code and enrolment screens

- **Module:** `web/`
- **Depends on:** W0, W1
- **Files:** `web/app/[locale]/sign-in/page.tsx`, `web/app/[locale]/sign-in/code-form.tsx` (new),
  `web/app/[locale]/sign-in/code/page.tsx` (new), `web/app/[locale]/sign-in/enrol/page.tsx` (new),
  `web/tests/sign-in-code-form.test.tsx` (new)
- **Change:** `code-form.tsx` (`"use client"`): `CodeForm({ locale, next, action, submitLabel })` with one
  input `name="code"`, `inputMode="numeric"`, `autoComplete="one-time-code"`, `maxLength={7}`,
  `dir="ltr"`, hidden `locale` and `next`, `.form`/`.button`/`.error` classes, errors through
  `signIn.<code>`. `code/page.tsx`: server component; no challenge cookie → redirect to
  `/${locale}/sign-in`; renders `CodeForm` with `verifyCode`. `enrol/page.tsx`: same guard; calls
  `backend().enrolment(challenge)` (null → redirect to sign-in; `AuthUnavailable` → `Notice`); shows the
  key in groups of four (`dir="ltr"`, monospace) and `<a href={otpauthUri}>{t("enrolOpenApp")}</a>`, then
  `CodeForm` with `confirmEnrolment`. `page.tsx` shows `signIn.invited` when `searchParams.invited === "1"`.
- **Tests:** `sign-in-code-form.test.tsx` (static render, fr and ar): input attributes, hidden fields,
  translated labels, the error line for `codeInvalid`.
- **Done when:** `cd web && npm test -- tests/sign-in-code-form.test.tsx` and `npm run typecheck` pass.

### W3: invitation-accept screen (6 files, over budget)

- **Module:** `web/`
- **Depends on:** W0
- **Files:** `web/app/[locale]/invitation/page.tsx` (new), `web/app/[locale]/invitation/invitation-form.tsx`
  (new), `web/app/[locale]/invitation/actions.ts` (new), `web/proxy.ts`, `web/tests/proxy.test.ts`,
  `web/tests/invitation.test.tsx` (new)
- **Why over budget:** the page, its form, its action and the proxy matcher that makes the old
  `/invitation` link reach the page are one route; splitting the matcher out would ship a route the
  default link cannot reach. Tests are merged into one file.
- **Change:** page (server component, public, no console shell, layout like sign-in) wrapping its content
  in `<main data-testid="invitation-page">` with the `invitation.title` heading (the smoke checks it).
  Form (`"use client"`): exports pure `tokenFromHash(hash: string): string | null` (drops a leading
  `#`, returns the rest only if it matches `^[A-Za-z0-9_-]{20,200}$`) and `nextToken(current: string |
  null, hash: string): string | null` (returns `current` when it is set, else `tokenFromHash(hash)`).
  The mount effect is idempotent, because React Strict Mode runs effects twice in development:
  `setToken(prev => nextToken(prev, window.location.hash))`, and only when the parsed hash gave a token
  does it call `history.replaceState(null, "", location.pathname + location.search)`; a second run with
  the hash already removed keeps the token; hidden `token`, `locale`; fields `display_name`, `password`,
  `password_confirm` (`autoComplete="new-password"`); without a token shows `invitation.missingToken` and
  disables submit. Action `accept(prev, form)`: empty token → `missingToken`; passwords differ →
  `mismatch`; `apiPost("/auth/invitations/accept", {token, display_name, password})`: 201 →
  `redirect(\`/${locale}/sign-in?invited=1\`)`; 400 → `expired`; 422 → `invalidInput`; 409 → `exists`;
  else `unavailable`. Never returns the token or password in state. `proxy.ts`: matcher gains
  `"/invitation"`; `lib/gate.ts` is not changed (it gates areas only).
- **Tests:** `invitation.test.tsx`: `tokenFromHash` (`"#abc..."` valid, empty, `"#"`, too short, bad
  characters, a second `#`); `nextToken` run twice as Strict Mode does (first with the hash, then with an
  empty hash) keeps the token, and never replaces a set token; the action (mock `@/lib/api`): each status mapping, mismatch checked before
  any call, request body has exactly three fields; static render fr/ar: fields, hidden inputs,
  `missingToken` on first render, the `data-testid`. `proxy.test.ts`: the matcher contains `/invitation`.
- **Done when:** `cd web && npm test -- tests/invitation.test.tsx tests/proxy.test.ts` and
  `npm run typecheck` pass.

### W4: admin screen (invite, sign-in log)

- **Module:** `web/`
- **Depends on:** W0
- **Files:** `web/app/[locale]/(admin)/admin/page.tsx`, `web/app/[locale]/(admin)/admin/invite-form.tsx`
  (new), `web/app/[locale]/(admin)/admin/actions.ts` (new), `web/lib/admin.ts` (new),
  `web/tests/admin.test.tsx` (new)
- **Change:** `lib/admin.ts` (server-only): types `SignInEvent` (`id, at, user_id, email, outcome,
  account_locked`), `InvitationResult` (`delivery`, `link | null`), `BUSINESS_ROLES` derived from
  `lib/roles.ts` minus `super_admin`, `listSignIns(limit = 50)` via `apiGet("/admin/sign-ins?limit=50")`. Action `invite(prev,
  form)`: address and at least one role required (else `invalid`); `apiPost("/admin/invitations",
  {email, roles})`: 201 → `{ delivery, link }`; 422 → `invalid`; 409 → `exists`; else `unavailable`.
  Form (`"use client"`, `useActionState`): address input (`dir="ltr"`), role checkboxes labelled with
  `roles.*`, result line `admin.sent` / `admin.notConfigured` / `admin.failed`, and when `link` is present
  a read-only field with `admin.linkFallback`. Page: invite form, then the sign-in log table (date in the
  locale, account e-mail or `admin.unknownAccount`, `admin.outcomes.<outcome>`, `admin.locked` badge);
  `ApiUnavailable` → `Notice`. The layout already restricts the area to `super_admin`.
- **Tests:** `admin.test.tsx`: the action (mock `@/lib/api`): each mapping, `link` only when present,
  roles from checkboxes; static render of the form and of the table with two events (fr, ar): outcome
  labels, unknown-account label, locked badge.
- **Done when:** `cd web && npm test -- tests/admin.test.tsx` and `npm run typecheck` pass.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U0, U1, U2a, W1 | No dependency. Files: U0 `contract.py`, `test_contract.py`; U1 `totp.py`, `secretbox.py`, two tests, `pyproject.toml`; U2a `kernel/mail.py`, `test_mail.py`, `conftest.py`; W1 `web/lib/auth/{types,api,dev,cookie}.ts`, `sign-in/actions.ts`, two tests. Disjoint. |
| 2 | U2b, U3a, W0 | U2b needs U2a; U3a needs U0; W0's test parses U0's literal. Files: U2b `settings.py`, `test_settings_documented.py`, `test_mail_documented.py`, `.env.example`, `README.md`; U3a `repository.py`, `memory.py`, `repository_contract.py`, `test_memory_repository.py`; W0 `messages/*.json`, `i18n.test.ts`. Disjoint. |
| 3 | U3b, U4, W2, W3, W4 | U3b needs U3a; U4 needs U0, U1, U2a, U2b, U3a; W2 needs W0, W1; W3, W4 need W0. Files: U3b `sql.py`, migration, `test_sql_repository.py`, `test_migrations_all.py`; U4 `service.py`, `testing.py`, three service tests; W2 `sign-in/page.tsx`, `sign-in/code-form.tsx`, `sign-in/code/page.tsx`, `sign-in/enrol/page.tsx`, one test; W3 `invitation/**`, `proxy.ts`, two tests; W4 `(admin)/admin/**`, `lib/admin.ts`, one test. Disjoint (W2 does not touch `sign-in/actions.ts`, which was W1's). |
| 4 | U5, U6 | Both need U4. U5 `http.py`, `test_http.py`, `testing.py`, `access.py`, `test_access.py`; U6 `cli.py` + its test. Disjoint (`testing.py` was U4's, wave 3). |
| 5 | U7 | Needs U5, U1, W0, W3. |

**Gates between waves** (module-level only; the machine is short of RAM):

- after wave 1: `cd platform && lint-imports && pytest modules/identity/tests/test_contract.py modules/identity/tests/test_totp.py modules/identity/tests/test_secretbox.py kernel/tests/test_mail.py -rs`; `cd web && npm test -- tests/auth.test.ts tests/sign-in-actions.test.ts && npm run typecheck`.
- after wave 2: `cd platform && pytest modules/identity/tests/test_memory_repository.py modules/identity/tests/test_settings_documented.py kernel/tests/test_mail_documented.py -rs`; `cd web && npm test -- tests/i18n.test.ts`.
- after wave 3: `cd platform && pytest modules/identity/tests/test_service.py modules/identity/tests/test_two_step.py modules/identity/tests/test_lockout.py modules/identity/tests/test_memory_repository.py modules/identity/tests/test_sql_repository.py kernel/tests/test_migrations_all.py -rs`; `cd web && npm test && npm run typecheck`. **Expected red until wave 4:** `modules/identity/tests/test_http.py` and the super-admin sign-in cases of `app/tests/test_access.py` (the HTTP route still assumes one step). Do not fix them in wave 3.
- after wave 4: `cd platform && lint-imports && pytest modules/identity app/tests/test_access.py app/tests/test_cli_reset_authenticator.py app/tests/test_api_briefing.py app/tests/test_api_conversation.py app/tests/test_api_voice.py -rs`.
- after wave 5: `cd platform && pytest ops_tests/test_smoke.py -rs`, then the Docker smoke (dispatching session).

## Test strategy

The plan, the tests and the code line up through the Rules table: each rule names the test that fails
when it is broken, and the TOTP tests use the RFCs' own vectors, not values computed by our code.
Lockout and expiry tests pin the boundaries (4/5 failures, `locked_until` and `expires_at` exactly,
window t±1 against t±2, code input 256/257). The per-user serialisation (R7, R16) is tested on
PostgreSQL with a second connection holding the row lock, so the interleaving is forced, not hoped for;
locally it is skipped without a database and CI runs it (`AFI_TESTS_FORBID_SKIPS=1`). The memory adapter
runs the same contract suite in sequence. No test needs AFI's data. No unit test sends e-mail:
`conftest.py` blanks `SMTP_HOST`, `use_memory_identity` patches the mailer, and `kernel/tests/test_mail.py`
replaces `smtplib` classes. The Done-when is proved end to end by the Docker smoke with an in-process SMTP
sink (R18); delivery to a real mail provider remains a manual check. Web tests are static renders and
action unit tests with mocked backends; the browser running the invitation form's effect and the
redirects are browser QA.

## Edge cases

- First launch on an existing database: the super admin exists, not enrolled, sessions deleted by the
  migration; next sign-in goes to enrolment.
- `IDENTITY_TOTP_KEY` missing, malformed (31 or 33 bytes) or changed: 503 for the super admin after
  the password; business roles unaffected; recovery with `reset-authenticator` after setting the key.
- Code typed with spaces, Arabic-Indic digits, 5 or 7 digits, letters: normalised or counted as a
  failure; 257+ characters only through a hand-made request (422, not counted).
- Same code used twice (replay), or the enrolment code reused for the next sign-in within 30 s: refused.
- Clock drift of 30 s either way: accepted; 60 s: refused.
- Two parallel logins of the super admin: the second challenge invalidates the first.
- Two parallel code submissions on one challenge: one session only.
- Reset while a code is being verified: no session survives the reset.
- Exactly 4 failures then success; exactly 5; a burst of 10 in parallel; attempts during the lock; the
  first attempt at `locked_until`; failures spread across password and code.
- Unknown address: no lock, no address stored, same refusal.
- SMTP configured but unreachable: `failed` after at most `SMTP_TIMEOUT_SECONDS`, link returned.
  `SMTP_USER` set with `SMTP_TLS=none`: treated as not configured, one warning.
- Old `.env` with `IDENTITY_INVITE_URL=http://localhost:3000/invitation`: redirected to `/fr/invitation`.
- Invitation page opened without a fragment, with an expired or used token, with an address that already
  has an account (409).
- An authenticator reset on an account that has none: clears lock and count, says so.

## Project rules

- **Numbers from code.** Lockout threshold, durations, TOTP steps and expiry are constants and settings
  evaluated by code; no model involved.
- **Humans decide.** The invitation e-mail is sent only because the super admin submitted the invite
  form; the reset is an operator command. Nothing is awarded, approved, signed or paid.
- **Data protection.** No model call anywhere in this change. E-mail addresses go only to the SMTP server
  AFI configures. The sign-in log stores no typed text, no IP and no user agent. Secrets
  (`IDENTITY_TOTP_KEY`, `SMTP_PASSWORD`) live in `.env` only, are `SecretStr`, and are blank in
  `.env.example` (tested).
- **No secret, code or token in logs or error messages; errors never echo inputs** (R13).
- **Module boundaries.** Identity imports `kernel.mail` (allowed); nothing imports identity internals;
  `lint-imports` gates waves 1 and 4.
- **Citations.** Not touched (no legal content).
- **Languages.** Code and identifiers in English; e-mail and screens in French and Arabic (RTL from the
  layout; code and key fields `dir="ltr"`); `i18n.test.ts` enforces parity and Arabic script.

## Interaction surface

- **`contract.login` return type** (now a union): callers are `adapters/http.py` (U5),
  `testing.signed_in_client` (U4), the smoke (U7). No other module calls `login`, `invite` or
  `accept_invitation` (grep of `modules.identity` across `platform/`).
- **`testing.signed_in_client`**: about 22 app test files; `super_admin` at `test_access.py:99,120`,
  `test_api_briefing.py:78`, `test_api_conversation.py:73`, `test_api_voice.py:47`; kept working by U4,
  checked in the wave-4 gate.
- **`UserRecord` fields**: defaults keep `testing.add_account` and `test_access.py:160,334` working.
- **`InvitationOut`**: `token`/`link` now nullable; readers outside identity are
  `scripts/docker/smoke_pages.py:246-253` and its Docker-free test `ops_tests/test_smoke.py:358-359`, both
  updated by U7; `test_access.py:346` by U5.
- **`web/lib/auth` types**: consumers are `sign-in/actions.ts` (W1, same unit) and `dev.ts` (W1).
- **Routes and matrix**: four new routes in `app/access.py`; `app/tests/test_access.py:290` count line
  shared with every PR that adds a route.
- **Schema**: `identity_0003` adds five columns and two tables; `kernel/tests/test_migrations_all.py:42`.
  Existing super-admin sessions deleted once.
- **Settings and docs**: `.env.example`, `README.md`, `conftest.py` are edited by many PRs; U2a/U2b only
  add lines.
- **Roles**: `/admin/sign-ins` and `/admin/invitations` super admin only; the three challenge routes
  public (credential = challenge cookie); business roles see no change except the lockout.
- **Events and jobs**: none (no event published; sending is synchronous).
- **Screens**: sign-in (fr/ar), new code/enrolment/invitation pages, admin page. Dev mode stays one-step.
- **Smoke**: phase B now needs the TOTP key and the in-process SMTP sink; PASS count 11 → 13.
- **Deployment**: Railway and every developer `.env` need `IDENTITY_TOTP_KEY` before the super admin can
  sign in, and the SMTP variables to send e-mails.

## Risks and open questions

- No `BLOCKING` question. The round-1 questions (reset as a command, no QR, durations as settings) were
  accepted by the decision-maker.
- Risk: `cryptography` must be present in the test environment and the image (`pip install -e .`
  installs it from `pyproject.toml`; the dispatching session refreshes the environment).
- Risk: the smoke's SMTP sink binds `127.0.0.1:2525` inside the `api` container (user 10001, port above
  1024); if the port is taken the check "invitation e-mail received" fails loudly.
- Risk: `test_access.py:290`, `.env.example`, `README.md` and `smoke.sh` conflict with parallel PRs;
  resolution is mechanical.
- Open blocker issues: none (#7 is closed).

## Verification

1. Gates per wave as listed; at the end `cd platform && lint-imports`, `pytest modules/identity -rs`,
   `pytest kernel/tests/test_mail.py kernel/tests/test_mail_documented.py kernel/tests/test_migrations_all.py app/tests/test_access.py app/tests/test_cli_reset_authenticator.py ops_tests/test_smoke.py -rs`;
   `cd web && npm run typecheck && npm test && npm run build`.
2. Docker smoke through `/dockerize-local` (R18: code sign-in, e-mailed invitation, page, acceptance,
   invited sign-in).
3. Browser QA on a local stack with a generated `IDENTITY_TOTP_KEY` and the SMTP settings of a test
   mailbox in `.env` (never committed): sign in as the super admin at `/fr/sign-in` → enrolment page →
   add the key to an authenticator app → code → `/fr/admin`; invite a test address → "sent"; open the
   e-mail, follow the link → `/fr/invitation` with the address bar cleaned → name and password →
   sign-in page with the notice → sign in as the new user. The admin log shows `code_requested`,
   `enrolled`, `signed_in`. Five wrong passwords on the new account → the right password refused for 15
   minutes; the log shows the lock. Without SMTP settings the admin screen says "not sent" and shows the
   fallback link.
4. Regression signals after merge: the smoke's sign-in or e-mail checks failing, any app test using
   `super_admin` failing, `test_access.py` count mismatch.

## Out of scope

- User list, deactivation, role changes and an in-app authenticator reset (reset is the accepted
  operator command).
- Password reset by e-mail ("forgot password").
- QR code on the enrolment screen (accepted).
- Retention or purge of the sign-in log; IP address capture; per-IP rate limiting.
- Resending or revoking an invitation (a new invitation to the same address works today).
- Asynchronous sending through Celery (the token would transit through Redis).
- Health details for TOTP key and SMTP configuration (startup warning covers the TOTP key).
- Codes for business roles (ruling 15-1).

## Design review

Round 1: Codex `gpt-6.1-sol`, effort `max`, read-only, on `d8248c4`.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - *Concurrent failures lock twice* (audit blocker, red team major). Correct: the specified `UPDATE`
    incremented accounts already locked, so ten failures locked at calls 5 and 10 and queued failures
    could move the deadline. `record_failed_sign_in` now runs under the user row lock, returns
    `already_locked` without any change while `locked_until > now`, and the tests require exactly one
    `locked_now` out of ten (R6, R7; sequential test in the contract suite, parallel test on PostgreSQL).
  - *Reset can miss an in-flight session* (red team blocker) and *enrolment transaction promise
    unsupported* (audit major). Correct: challenge consumption and session insert were separate
    transactions (`sql.py:162` opens its own). New per-user serialisation rule: every security write is
    one repository operation, one transaction beginning with `SELECT ... FOR UPDATE` on the user row,
    re-checking its conditions and inserting the session itself (`open_password_session`,
    `open_code_session`, `open_enrolment_session`, `reset_authenticator`, `record_failed_sign_in`). Forced
    interleaving tests in both orders (R16). This also closes the gap where a lock landing between a
    password check and the session insert did not stop the session.
  - *W1 cannot pass its typecheck gate* (both). Correct: `actions.ts:24` returns `result.kind` as the
    error. `sign-in/actions.ts` and its test moved into W1; W2 keeps only pages and the shared form.
  - *U7 omits `ops_tests/test_smoke.py`* (audit major). Correct: `:348-371` mocks the old login and
    invitation shapes. Added to U7 with the updated test and a new one.
  - *The Done-when has no failing automated test* (audit major). Correct. The smoke now runs an
    in-process SMTP sink inside the `api` container (not a Compose service, so ruling 15-2 holds), requires
    `delivery == "sent"` with no link in the response, takes the link from the captured e-mail, checks the
    page is served with its marker, and redeems the e-mailed token (R18). The form's hash parsing is a
    pure exported `tokenFromHash` with unit tests; only the browser running the effect stays manual.
  - *Event-count requirements conflict* (audit minor). Correct. One event rule now: every call of
    `login`, `verify_code`, `confirm_enrolment` writes exactly one event (an invalid challenge writes
    `code_failed` with no user; a successful enrolment writes only `enrolled`); `enrolment()` writes none;
    reset and logout write one each (R9).
  - *Malformed codes bypass counting at the 32-character cap* (red team minor). Correct. Any string of
    1..256 characters is a counted attempt; above 256 or a non-string is a 422 by contract and not an
    attempt; tested at 256/257 (R17).
  - *Units over the touch budget* (audit major). U2 split into U2a (mail, 3 files) and U2b (settings and
    docs, 5 files); W2 down to 5 files (one shared code form); W4 to 5 files (tests merged). W1 (7) and
    W3 (6) stay over, with the reason written in each unit.
- **Raised and rejected:** none.
- **Could not be checked:** PostgreSQL lock behaviour, SMTP delivery, browser and Docker flows (no
  implementation yet); they are covered by the integration tests, the smoke and browser QA named above.

Round 2 (final): Codex `gpt-6.1-sol`, effort `max`, read-only, on `328b2c9`.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *The e-mailed destination was not tested* (audit major). Correct: the smoke fetched a hard-coded
    page while the link kept port 3000 of the default. Phase B now sets `IDENTITY_INVITE_URL` to the web
    address seen from the `api` container, requires the e-mailed link to start with it, and fetches that
    exact URL (R18; the Docker-free test fails on a link to another host or port).
  - *Reset waiting behind an uncommitted sign-in was not forced* (audit major). Correct: the reverse
    order was sequential. `SqlRepository` gets an `after_lock` test seam; both orders now hold the row
    lock in an uncommitted transaction while the other operation waits (R16).
  - *Challenge creation missed the lockout re-check* (red team major). Correct. `add_challenge` became
    `open_challenge(record, now) -> bool`, which refuses a locked or inactive account under the row lock;
    `login` then answers the uniform 401 with `refused_locked` (R6, new service and repository tests).
  - *Strict Mode's second effect run lost the invitation token* (red team major). Correct. The effect
    only ever sets a token (`nextToken` keeps a set token) and clears the hash only after capturing one;
    a unit test replays the double run.
  - *SMTP configuration errors escaped the fallback* (red team major). Correct. `mailer()` and `send()`
    share one `try` (→ `failed`), and `default_mailer()` turns a settings `ValidationError` into `None`
    with a warning naming the field only (→ `not_configured`) (R11, two new tests).
  - *Missing-key exits wrote no event* (both, minor). Correct. New outcome `authenticator_unavailable`,
    written by `login` (key missing or malformed) and by `verify_code`/`confirm_enrolment` (secret does
    not decrypt) before raising; W0's i18n test picks it up from the contract literal (R9).
  - *The migration-head assertion at `test_sql_repository.py:143`* (audit minor). Correct: U3b now
    updates `identity_0002` to `identity_0003` there.
- **Raised and rejected:** none.
- **Could not be checked:** as round 1. W1 (7 files) and W3 (6) stay over the touch budget, with the
  reasons written in the units.
