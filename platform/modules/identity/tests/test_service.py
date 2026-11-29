import base64
import logging
import secrets
from datetime import UTC, datetime, timedelta

import pytest

from kernel.mail import RecordingMailer
from modules.identity import passwords, service, totp
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import (
    MAX_DISPLAY_NAME_LENGTH,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    AccountConflict,
    InvalidInput,
    InvitationRejected,
    NotAllowed,
    NotAuthenticated,
    SeedRefused,
    ChallengeGrant,
)
from modules.identity.repository import UserRecord
from modules.identity.settings import IdentitySettings

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
PASSWORD = "correct-horse-battery"  # fake test value
ADMIN_PASSWORD = "admin-fake-password-1"  # fake test value


TOTP_KEY = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")  # generated per run


def make_settings(**kw) -> IdentitySettings:
    kw.setdefault("totp_key", TOTP_KEY)
    return IdentitySettings(_env_file=None, **kw)


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    s = make_settings(session_ttl_hours=12, invite_ttl_hours=72, invite_url="https://example.test/invitation")
    monkeypatch.setattr(service, "get_identity_settings", lambda: s)
    return s


def use_settings(monkeypatch, **kw):
    s = make_settings(**kw)
    monkeypatch.setattr(service, "get_identity_settings", lambda: s)
    return s


@pytest.fixture
def repo():
    return MemoryRepository()


def add_user(repo, email="user@example.test", roles=("finance",), password=PASSWORD, uid="u1", active=True):
    from modules.identity.contract import User
    user = User(id=uid, display_name="Test User", email=email, roles=list(roles), active=active)
    repo.add_user(UserRecord(user=user, password_hash=passwords.hash_password(password), created_at=NOW))
    return user


def add_admin(repo):
    return add_user(repo, "root@example.test", ("super_admin",), uid="root")


class Boom:
    def __getattr__(self, name):
        def fail(*a, **k):
            raise AssertionError(f"repository.{name} must not be called")
        return fail


# login / sessions

def test_login_then_authenticate(repo):
    user = add_user(repo)
    grant = service.login(" USER@Example.test ", PASSWORD, now=NOW, repo=repo)
    assert grant.user == user and grant.expires_at == NOW + timedelta(hours=12)
    assert service.authenticate(grant.token, now=NOW, repo=repo) == user
    assert service.get_user("u1", repo=repo) == user and service.get_user("zz", repo=repo) is None


def test_login_refusal_does_not_reveal_accounts(repo, monkeypatch):
    add_user(repo)
    add_user(repo, "off@example.test", uid="u2", active=False)
    calls = []

    class Counting:
        def __init__(self, inner):
            self.inner = inner

        def verify(self, h, p):
            calls.append(1)
            return self.inner.verify(h, p)

        def __getattr__(self, name):
            return getattr(self.inner, name)

    monkeypatch.setattr(passwords, "_hasher", Counting(passwords._hasher))
    seen = []
    for email, pw in [("nobody@example.test", PASSWORD), ("user@example.test", "wrong-password-xx"),
                      ("off@example.test", PASSWORD)]:
        calls.clear()
        with pytest.raises(NotAuthenticated) as exc:
            service.login(email, pw, now=NOW, repo=repo)
        seen.append((type(exc.value), str(exc.value)))
        assert len(calls) == 1
    assert len(set(seen)) == 1


def test_session_expiry_boundary(repo):
    add_user(repo)
    grant = service.login("user@example.test", PASSWORD, now=NOW, repo=repo)
    assert service.authenticate(grant.token, now=grant.expires_at - timedelta(microseconds=1), repo=repo)
    with pytest.raises(NotAuthenticated):
        service.authenticate(grant.token, now=grant.expires_at, repo=repo)


def test_inactive_user_session_is_refused(repo):
    add_user(repo)
    grant = service.login("user@example.test", PASSWORD, now=NOW, repo=repo)
    rec = repo.get_user("u1")
    repo._users["u1"] = rec.model_copy(update={"user": rec.user.model_copy(update={"active": False})})
    with pytest.raises(NotAuthenticated):
        service.authenticate(grant.token, now=NOW, repo=repo)


def test_login_deletes_expired_sessions(repo):
    add_user(repo)
    old = service.login("user@example.test", PASSWORD, now=NOW, repo=repo)
    service.login("user@example.test", PASSWORD, now=NOW + timedelta(hours=13), repo=repo)
    assert repo.get_session(passwords.hash_token(old.token)) is None


def test_logout_ends_the_session(repo):
    add_user(repo)
    grant = service.login("user@example.test", PASSWORD, now=NOW, repo=repo)
    service.logout(grant.token, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.authenticate(grant.token, now=NOW, repo=repo)


def test_logout_unknown_token_is_quiet(repo):
    service.logout("never-issued", repo=repo)


def test_unknown_session_token_is_refused(repo):
    with pytest.raises(NotAuthenticated):
        service.authenticate("forged", now=NOW, repo=repo)


# passwords

@pytest.mark.parametrize("password,ok", [
    ("a" * 11, False), ("a" * 12, True), ("a" * 256, True), ("a" * 257, False), (" " * 12, False),
    (" " * 300, False),
])
def test_password_policy_boundaries(password, ok):
    if ok:
        passwords.check_policy(password)
    else:
        with pytest.raises(InvalidInput):
            passwords.check_policy(password)


def test_password_is_stored_as_argon2id(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance"], "root", now=NOW, repo=repo)
    service.accept_invitation(issued.token, "New", PASSWORD, now=NOW, repo=repo)
    stored = repo.find_user_by_email("new@example.test").password_hash
    assert stored.startswith("$argon2id$") and stored != PASSWORD and PASSWORD not in stored


def test_password_is_kept_as_typed(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance"], "root", now=NOW, repo=repo)
    service.accept_invitation(issued.token, "New", "  spaced password  ", now=NOW, repo=repo)
    assert service.login("new@example.test", "  spaced password  ", now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.login("new@example.test", "spaced password", now=NOW, repo=repo)


def test_verify_password_never_raises_on_bad_hash():
    assert passwords.verify_password("not-a-hash", "whatever") is False


def test_login_rehashes_an_outdated_hash(repo, monkeypatch):
    add_user(repo)
    old = repo.get_user("u1").password_hash
    monkeypatch.setattr(passwords, "needs_rehash", lambda h: h == old)
    service.login("user@example.test", PASSWORD, now=NOW, repo=repo)
    assert repo.get_user("u1").password_hash != old


# roles

def test_has_role_and_has_any_role(repo):
    user = add_user(repo, roles=("finance", "technical"))
    off = user.model_copy(update={"active": False})
    assert service.has_role(user, "finance") and not service.has_role(user, "legal_admin")
    assert service.has_any_role(user, frozenset({"technical", "legal_admin"}))
    assert not service.has_any_role(user, frozenset({"legal_admin"}))
    assert not service.has_role(off, "finance") and not service.has_any_role(off, frozenset({"finance"}))


# invitations

def test_invite_requires_active_super_admin(repo):
    add_user(repo, "biz@example.test", ("procurement_officer",), uid="biz")
    add_user(repo, "off@example.test", ("super_admin",), uid="off", active=False)
    for who in ("biz", "ghost", "off"):
        with pytest.raises(NotAllowed):
            service.invite("new@example.test", ["finance"], who, now=NOW, repo=repo)


@pytest.mark.parametrize("roles", [[], ["super_admin"], ["finance", "finance"], ["nonsense"]])
def test_invite_roles_rules(repo, roles):
    add_admin(repo)
    with pytest.raises(InvalidInput):
        service.invite("new@example.test", roles, "root", now=NOW, repo=repo)


def test_invite_email_rules(repo):
    add_admin(repo)
    add_user(repo, "taken@example.test", uid="u9")
    issued = service.invite("  New@Example.TEST ", ["finance"], "root", now=NOW, repo=repo)
    assert issued.invitation.email == "new@example.test"
    ok = "a" * (254 - len("@x.tn")) + "@x.tn"
    assert service.invite(ok, ["finance"], "root", now=NOW, repo=repo).invitation.email == ok
    for bad in ("a" * (255 - len("@x.tn")) + "@x.tn", "no-at-sign", "a@b", "a b@x.tn", ""):
        with pytest.raises(InvalidInput):
            service.invite(bad, ["finance"], "root", now=NOW, repo=repo)
    with pytest.raises(AccountConflict):
        service.invite("TAKEN@example.test", ["finance"], "root", now=NOW, repo=repo)


def test_invite_link_and_expiry(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance"], "root", now=NOW, repo=repo)
    assert issued.link == f"https://example.test/invitation#{issued.token}"
    assert issued.invitation.expires_at == NOW + timedelta(hours=72)
    assert issued.invitation.invited_by == "root"


def test_invitation_expiry_boundary(repo):
    add_admin(repo)
    a = service.invite("a@example.test", ["finance"], "root", now=NOW, repo=repo)
    b = service.invite("b@example.test", ["finance"], "root", now=NOW, repo=repo)
    exp = a.invitation.expires_at
    with pytest.raises(InvitationRejected):
        service.accept_invitation(a.token, "A", PASSWORD, now=exp, repo=repo)
    user = service.accept_invitation(b.token, "B", PASSWORD, now=exp - timedelta(microseconds=1), repo=repo)
    assert user.email == "b@example.test"


def test_accept_creates_user_with_invited_roles(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance", "technical"], "root", now=NOW, repo=repo)
    user = service.accept_invitation(issued.token, "  New Person ", PASSWORD, now=NOW, repo=repo)
    assert user.roles == ["finance", "technical"] and user.display_name == "New Person" and user.active
    assert service.login("new@example.test", PASSWORD, now=NOW, repo=repo).user == user


def test_second_accept_is_rejected(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance"], "root", now=NOW, repo=repo)
    service.accept_invitation(issued.token, "New", PASSWORD, now=NOW, repo=repo)
    with pytest.raises(InvitationRejected):
        service.accept_invitation(issued.token, "Again", PASSWORD, now=NOW, repo=repo)


def test_accept_validates_before_redeeming(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance"], "root", now=NOW, repo=repo)
    for name, pw in [("", PASSWORD), ("x" * 121, PASSWORD), ("   ", PASSWORD), ("New", "short")]:
        with pytest.raises(InvalidInput):
            service.accept_invitation(issued.token, name, pw, now=NOW, repo=repo)
    assert service.accept_invitation(issued.token, "x" * 120, PASSWORD, now=NOW, repo=repo)


def test_unknown_invitation_token_is_rejected(repo):
    with pytest.raises(InvitationRejected):
        service.accept_invitation("forged", "New", PASSWORD, now=NOW, repo=repo)


# seed

def test_seed_not_configured_touches_nothing(monkeypatch):
    use_settings(monkeypatch)
    assert service.ensure_super_admin(now=NOW, repo=Boom()) == "not_configured"


def test_seed_creates_then_exists(repo, monkeypatch):
    use_settings(monkeypatch, superadmin_email=" Root@Example.test ", superadmin_password=ADMIN_PASSWORD)
    assert service.ensure_super_admin(now=NOW, repo=repo) == "created"
    rec = repo.find_user_by_email("root@example.test")
    assert rec.user.roles == ["super_admin"] and rec.password_hash.startswith("$argon2id$")
    assert service.ensure_super_admin(now=NOW, repo=repo) == "exists"
    grant = service.login("root@example.test", ADMIN_PASSWORD, now=NOW, repo=repo)
    assert isinstance(grant, ChallengeGrant) and grant.step == "enrol"


def test_seed_is_idempotent(repo, monkeypatch):
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=ADMIN_PASSWORD)
    service.ensure_super_admin(now=NOW, repo=repo)
    before = repo.find_user_by_email("root@example.test")
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password="another-fake-password-2")
    assert service.ensure_super_admin(now=NOW, repo=repo) == "exists"
    assert repo.find_user_by_email("root@example.test") == before
    assert len(repo._users) == 1


@pytest.mark.parametrize("kw", [
    {"superadmin_email": "root@example.test"}, {"superadmin_password": ADMIN_PASSWORD},
])
def test_seed_refuses_half_configuration(repo, monkeypatch, kw):
    use_settings(monkeypatch, **kw)
    with pytest.raises(SeedRefused):
        service.ensure_super_admin(now=NOW, repo=repo)
    assert not repo._users


def test_seed_refuses_email_of_business_account(repo, monkeypatch):
    add_user(repo, "root@example.test", ("finance",))
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=ADMIN_PASSWORD)
    with pytest.raises(SeedRefused):
        service.ensure_super_admin(now=NOW, repo=repo)
    assert repo.find_user_by_email("root@example.test").user.roles == ["finance"]


INCOMPLETE = "Configuration incomplète: IDENTITY_SUPERADMIN_EMAIL et IDENTITY_SUPERADMIN_PASSWORD vont ensemble."
WEAK_MESSAGE = (
    "Configuration du super administrateur refusée: "
    f"Le mot de passe doit contenir entre {MIN_PASSWORD_LENGTH} et {MAX_PASSWORD_LENGTH} caractères."
)
BAD_EMAIL_MESSAGE = "Configuration du super administrateur refusée: Adresse e-mail invalide."
WEAK = "x" * (MIN_PASSWORD_LENGTH - 1)


def test_seed_refuses_weak_password(repo, monkeypatch):
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password="short")
    with pytest.raises(SeedRefused) as exc:
        service.ensure_super_admin(now=NOW, repo=repo)
    assert str(exc.value) == WEAK_MESSAGE
    assert "short" not in str(exc.value)
    assert not repo._users


def test_seed_ignores_configured_password_when_super_admin_exists(repo, monkeypatch):
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=ADMIN_PASSWORD)
    assert service.ensure_super_admin(now=NOW, repo=repo) == "created"
    before = repo.find_user_by_email("root@example.test")
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=WEAK)

    def fail(*a, **k):
        raise AssertionError("must not be called when a super administrator exists")

    for name in ("check_policy", "hash_password", "verify_password"):
        monkeypatch.setattr(service.passwords, name, fail)
    monkeypatch.setattr(repo, "seed_super_admin", fail)
    assert service.ensure_super_admin(now=NOW, repo=repo) == "exists"
    assert repo.find_user_by_email("root@example.test") == before
    assert len(repo._users) == 1


@pytest.mark.parametrize("length, super_admin, expected", [
    (MIN_PASSWORD_LENGTH, False, "created"),
    (MIN_PASSWORD_LENGTH - 1, False, "refused"),
    (MIN_PASSWORD_LENGTH, True, "exists"),
    (MIN_PASSWORD_LENGTH - 1, True, "exists"),
    (MAX_PASSWORD_LENGTH + 1, True, "exists"),
])
def test_seed_password_policy_boundaries(repo, monkeypatch, length, super_admin, expected):
    if super_admin:
        add_admin(repo)
        before = repo.find_user_by_email("root@example.test")
    use_settings(monkeypatch, superadmin_email="root@example.test" if not super_admin else "other@example.test",
                 superadmin_password="x" * length)
    if expected == "refused":
        with pytest.raises(SeedRefused) as exc:
            service.ensure_super_admin(now=NOW, repo=repo)
        assert str(exc.value) == WEAK_MESSAGE
        assert not repo._users
        return
    assert service.ensure_super_admin(now=NOW, repo=repo) == expected
    if super_admin:
        assert repo.find_user_by_email("root@example.test") == before
        assert len(repo._users) == 1
    else:
        assert len(repo._users) == 1


@pytest.mark.parametrize("blank", ["", "   "])
def test_seed_empty_password_with_super_admin_exists(repo, monkeypatch, blank):
    add_admin(repo)
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=blank)
    assert service.ensure_super_admin(now=NOW, repo=repo) == "exists"
    assert len(repo._users) == 1


@pytest.mark.parametrize("blank", ["", "   "])
def test_seed_empty_password_without_super_admin_is_refused(repo, monkeypatch, blank):
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=blank)
    with pytest.raises(SeedRefused) as exc:
        service.ensure_super_admin(now=NOW, repo=repo)
    assert str(exc.value) == INCOMPLETE
    assert not repo._users


@pytest.mark.parametrize("password", ["", "   ", WEAK, ADMIN_PASSWORD])
@pytest.mark.parametrize("store", ["boom", "with_super_admin", "empty"])
def test_seed_invalid_email_is_refused_before_the_repository(monkeypatch, store, password):
    target = {"boom": Boom, "with_super_admin": MemoryRepository, "empty": MemoryRepository}[store]()
    if store == "with_super_admin":
        add_admin(target)
    use_settings(monkeypatch, superadmin_email="not-an-email", superadmin_password=password)
    with pytest.raises(SeedRefused) as exc:
        service.ensure_super_admin(now=NOW, repo=target)
    assert str(exc.value) == (INCOMPLETE if not password.strip() else BAD_EMAIL_MESSAGE)
    if store == "with_super_admin":
        assert set(target._users) == {"root@example.test"} or len(target._users) == 1
    if store == "empty":
        assert not target._users


@pytest.mark.parametrize("password", ["", ADMIN_PASSWORD])
def test_seed_invalid_display_name_is_refused_before_the_repository(monkeypatch, password):
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=password,
                 superadmin_name="x" * (MAX_DISPLAY_NAME_LENGTH + 1))
    with pytest.raises(SeedRefused) as exc:
        service.ensure_super_admin(now=NOW, repo=Boom())
    if password:
        assert str(exc.value).startswith("Configuration du super administrateur refusée: ")
    else:
        assert str(exc.value) == INCOMPLETE


def test_seed_password_only_still_refused_when_super_admin_exists(repo, monkeypatch):
    add_admin(repo)
    use_settings(monkeypatch, superadmin_password=ADMIN_PASSWORD)
    with pytest.raises(SeedRefused) as exc:
        service.ensure_super_admin(now=NOW, repo=repo)
    assert str(exc.value) == INCOMPLETE


def test_seed_exists_under_another_email(repo, monkeypatch):
    add_admin(repo)
    use_settings(monkeypatch, superadmin_email="someone-else@example.test", superadmin_password=WEAK)
    assert service.ensure_super_admin(now=NOW, repo=repo) == "exists"
    assert len(repo._users) == 1
    assert repo.find_user_by_email("someone-else@example.test") is None


def test_seed_reports_exists_when_super_admin_appears_after_the_read(monkeypatch):
    class Racing(MemoryRepository):
        def __init__(self):
            super().__init__()
            self.calls = []

        def has_super_admin(self):
            self.calls.append("has_super_admin")
            return False

        def seed_super_admin(self, record):
            self.calls.append("seed_super_admin")
            return False

    racing = Racing()
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=ADMIN_PASSWORD)
    assert service.ensure_super_admin(now=NOW, repo=racing) == "exists"
    assert racing.calls == ["has_super_admin", "seed_super_admin"]


class DatabaseDown(Exception):
    pass


class DownRepository:
    def __init__(self):
        self.has_super_admin_calls = 0

    def has_super_admin(self):
        self.has_super_admin_calls += 1
        raise DatabaseDown("database down")

    def __getattr__(self, name):
        def fail(*a, **k):
            raise AssertionError(f"repository.{name} must not be called")
        return fail


@pytest.mark.parametrize("password", ["", WEAK, ADMIN_PASSWORD])
def test_seed_surfaces_database_error_before_judging_the_password(monkeypatch, password):
    stub = DownRepository()
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=password)
    with pytest.raises(DatabaseDown):
        service.ensure_super_admin(now=NOW, repo=stub)
    assert stub.has_super_admin_calls == 1


@pytest.mark.parametrize("password", ["", WEAK, ADMIN_PASSWORD])
def test_seed_invalid_email_never_reaches_a_down_database(monkeypatch, password):
    stub = DownRepository()
    use_settings(monkeypatch, superadmin_email="not-an-email", superadmin_password=password)
    with pytest.raises(SeedRefused):
        service.ensure_super_admin(now=NOW, repo=stub)
    assert stub.has_super_admin_calls == 0


def test_seed_exists_path_logs_nothing(repo, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    add_admin(repo)
    fake = "fake-weak-value"
    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=fake)
    assert service.ensure_super_admin(now=NOW, repo=repo) == "exists"
    assert not [r for r in caplog.records if r.name.startswith("modules.identity")]
    assert fake not in caplog.text


def test_seed_not_configured_with_super_admin_touches_nothing(monkeypatch):
    use_settings(monkeypatch)
    assert service.ensure_super_admin(now=NOW, repo=Boom()) == "not_configured"


# tokens are stored as hashes

def test_session_is_stored_under_the_token_hash_only(repo):
    add_user(repo)
    grant = service.login("user@example.test", PASSWORD, now=NOW, repo=repo)
    assert repo.get_session(passwords.hash_token(grant.token)) is not None
    assert repo.get_session(grant.token) is None
    assert repo._sessions and grant.token not in repo._sessions
    for key, record in repo._sessions.items():
        assert grant.token not in key and grant.token not in record.model_dump_json()


def test_invitation_is_stored_under_the_token_hash_only(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance"], "root", now=NOW, repo=repo)
    assert repo._invitations and issued.token not in repo._invitations
    for key, record in repo._invitations.items():
        assert issued.token not in key and issued.token not in record.model_dump_json()
    assert passwords.hash_token(issued.token) in repo._invitations
    user = service.accept_invitation(issued.token, "New", PASSWORD, now=NOW, repo=repo)
    assert user.email == "new@example.test"


def test_accept_after_email_taken_meanwhile_conflicts(repo):
    add_admin(repo)
    issued = service.invite("new@example.test", ["finance"], "root", now=NOW, repo=repo)
    add_user(repo, "new@example.test", ("technical",), uid="early")
    with pytest.raises(AccountConflict):
        service.accept_invitation(issued.token, "New", PASSWORD, now=NOW, repo=repo)
    assert {r.user.id for r in repo._users.values()} == {"root", "early"}


# secrets

def test_secrets_never_logged(repo, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    secrets_seen = [PASSWORD, ADMIN_PASSWORD, "wrong-password-xx", "weak-pw"]
    errors = []

    def attempt(fn, *a, **k):
        try:
            fn(*a, **k)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    use_settings(monkeypatch, superadmin_email="root@example.test", superadmin_password=ADMIN_PASSWORD)
    service.ensure_super_admin(now=NOW, repo=repo)
    root = repo.find_user_by_email("root@example.test").user
    use_settings(monkeypatch, superadmin_email="r2@example.test", superadmin_password="weak-pw")
    attempt(service.ensure_super_admin, now=NOW, repo=MemoryRepository())
    use_settings(monkeypatch)
    attempt(service.login, "root@example.test", "wrong-password-xx", now=NOW, repo=repo)
    attempt(service.login, "nobody@example.test", PASSWORD, now=NOW, repo=repo)
    issued = service.invite("new@example.test", ["finance"], root.id, now=NOW, repo=repo)
    attempt(service.invite, "new@example.test", ["finance"], "ghost", now=NOW, repo=repo)
    attempt(service.accept_invitation, issued.token, "New", "weak-pw", now=NOW, repo=repo)
    service.accept_invitation(issued.token, "New", PASSWORD, now=NOW, repo=repo)
    attempt(service.accept_invitation, issued.token, "New", PASSWORD, now=NOW, repo=repo)
    challenge = service.login("root@example.test", ADMIN_PASSWORD, now=NOW, repo=repo)
    attempt(service.authenticate, "forged", now=NOW, repo=repo)
    enrol = service.enrolment(challenge.token, now=NOW, repo=repo)
    secret = totp.from_base32(enrol.secret)
    attempt(service.confirm_enrolment, challenge.token, "123456", now=NOW, repo=repo)
    grant = service.confirm_enrolment(challenge.token, totp.hotp(secret, totp.step_of(NOW)), now=NOW, repo=repo)
    code = totp.hotp(secret, totp.step_of(NOW) + 1)
    again = service.login("root@example.test", ADMIN_PASSWORD, now=NOW, repo=repo)
    attempt(service.verify_code, again.token, "000000", now=NOW, repo=repo)
    attempt(service.verify_code, again.token, code, now=NOW + timedelta(seconds=30), repo=repo)
    monkeypatch.setattr(service, "mailer", lambda: RecordingMailer(fail=True))
    failing = service.invite("late@example.test", ["finance"], root.id, now=NOW, repo=repo)
    assert failing.delivery == "failed"

    tokens = [issued.token, grant.token, challenge.token, again.token, failing.token, failing.link, issued.link]
    secrets_seen += [enrol.secret, enrol.otpauth_uri, code, "123456", "000000"]
    assert errors
    for text in [caplog.text, *errors]:
        for secret_text in secrets_seen + tokens:
            assert secret_text not in text


# delivery

def _admin_with_settings(repo, monkeypatch):
    add_admin(repo)
    use_settings(monkeypatch, invite_url="https://example.test/invitation")


def test_invitation_delivery_states(repo, monkeypatch):
    _admin_with_settings(repo, monkeypatch)
    monkeypatch.setattr(service, "mailer", lambda: None)
    assert service.invite("a@example.test", ["finance"], "root", now=NOW, repo=repo).delivery == "not_configured"
    rec = RecordingMailer()
    monkeypatch.setattr(service, "mailer", lambda: rec)
    issued = service.invite("  B@Example.TEST ", ["finance"], "root", now=NOW, repo=repo)
    assert issued.delivery == "sent" and len(rec.sent) == 1
    to, subject, body = rec.sent[0]
    assert to == "b@example.test" and subject
    assert issued.link in body and issued.invitation.expires_at.isoformat() in body
    assert any(ch in body for ch in "مرحبا")
    failing = RecordingMailer(fail=True)
    monkeypatch.setattr(service, "mailer", lambda: failing)
    late = service.invite("c@example.test", ["finance"], "root", now=NOW, repo=repo)
    assert late.delivery == "failed"
    assert service.accept_invitation(late.token, "C", PASSWORD, now=NOW, repo=repo).email == "c@example.test"


def test_mailer_construction_error_is_failed(repo, monkeypatch):
    _admin_with_settings(repo, monkeypatch)

    def broken():
        raise ValueError("bad settings")

    monkeypatch.setattr(service, "mailer", broken)
    issued = service.invite("a@example.test", ["finance"], "root", now=NOW, repo=repo)
    assert issued.delivery == "failed"
    assert service.accept_invitation(issued.token, "A", PASSWORD, now=NOW, repo=repo).email == "a@example.test"


# sign-in log

def test_list_sign_ins_requires_super_admin(repo):
    add_admin(repo)
    add_user(repo, "biz@example.test", ("finance",), uid="biz")
    add_user(repo, "off@example.test", ("super_admin",), uid="off", active=False)
    assert service.list_sign_ins("root", repo=repo) == []
    for who in ("biz", "ghost", "off"):
        with pytest.raises(NotAllowed):
            service.list_sign_ins(who, repo=repo)


def test_list_sign_ins_limit_bounds(repo):
    add_admin(repo)
    for limit in (0, 501, -1):
        with pytest.raises(InvalidInput):
            service.list_sign_ins("root", limit=limit, repo=repo)
    for limit in (1, 500):
        service.list_sign_ins("root", limit=limit, repo=repo)


def test_list_sign_ins_newest_first_with_email(repo):
    add_admin(repo)
    add_user(repo)
    service.login("user@example.test", PASSWORD, now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.login("user@example.test", "wrong-password-xx", now=NOW + timedelta(seconds=1), repo=repo)
    rows = service.list_sign_ins("root", repo=repo)
    assert [r.outcome for r in rows] == ["password_failed", "signed_in"]
    assert rows[0].email == "user@example.test"
    assert [r.outcome for r in service.list_sign_ins("root", limit=1, repo=repo)] == ["password_failed"]
    assert service.list_sign_ins("root", user_id="nobody", repo=repo) == []
