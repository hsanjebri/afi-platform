import base64
import secrets
from datetime import UTC, datetime, timedelta

import pytest

from modules.identity import passwords, secretbox, service, totp
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import (
    AuthenticatorUnavailable,
    InvalidInput,
    NotAuthenticated,
    SessionGrant,
    User,
)
from modules.identity.repository import SessionRecord, UserRecord
from modules.identity.settings import IdentitySettings

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
PASSWORD = "correct-horse-battery"  # fake test value
WRONG = "wrong-password-xx"  # fake test value
KEY = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")  # generated per run
LOCK = timedelta(minutes=15)


def use_settings(monkeypatch, **kw):
    kw.setdefault("totp_key", KEY)
    s = IdentitySettings(_env_file=None, **kw)
    monkeypatch.setattr(service, "get_identity_settings", lambda: s)
    return s


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    return use_settings(monkeypatch, lockout_minutes=15)


@pytest.fixture
def repo():
    return MemoryRepository()


def add_user(repo, email="user@example.test", roles=("finance",), uid="u1", active=True):
    user = User(id=uid, display_name="Test User", email=email, roles=list(roles), active=active)
    repo.add_user(UserRecord(user=user, password_hash=passwords.hash_password(PASSWORD), created_at=NOW))
    return user


def enrol(repo, uid="root") -> bytes:
    secret = totp.new_secret()
    rec = repo.get_user(uid)
    repo._users[uid] = rec.model_copy(update={
        "totp_secret": secretbox.encrypt(base64.urlsafe_b64decode(KEY), secret, aad=b"identity.totp:" + uid.encode()),
        "totp_enrolled_at": NOW,
    })
    return secret


def code_at(secret, at, offset=0):
    return totp.hotp(secret, totp.step_of(at) + offset)


def update(repo, uid, **fields):
    repo._users[uid] = repo.get_user(uid).model_copy(update=fields)


def fail_login(repo, n, email="user@example.test", at=NOW):
    for _ in range(n):
        with pytest.raises(NotAuthenticated):
            service.login(email, WRONG, now=at, repo=repo)


def test_fifth_failure_locks(repo):
    add_user(repo)
    fail_login(repo, 4)
    assert repo.get_user("u1").locked_until is None and repo.get_user("u1").failed_sign_ins == 4
    fail_login(repo, 1)
    rec = repo.get_user("u1")
    assert rec.locked_until == NOW + LOCK and rec.failed_sign_ins == 0
    assert [e.outcome for e in repo._events] == ["password_failed"] * 5
    assert [e.account_locked for e in repo._events] == [False] * 4 + [True]


def test_four_failures_then_success_resets(repo):
    add_user(repo)
    fail_login(repo, 4)
    assert isinstance(service.login("user@example.test", PASSWORD, now=NOW, repo=repo), SessionGrant)
    assert repo.get_user("u1").failed_sign_ins == 0
    fail_login(repo, 4)
    assert repo.get_user("u1").locked_until is None


def test_wrong_codes_count(repo):
    """3 wrong passwords + 2 wrong codes lock: a correct password alone does not reset the count."""
    add_user(repo, "root@example.test", ("super_admin",), uid="root")
    enrol(repo)
    fail_login(repo, 3, "root@example.test")
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    assert repo.get_user("root").failed_sign_ins == 3
    with pytest.raises(NotAuthenticated):
        service.verify_code(chal.token, "000000", now=NOW, repo=repo)
    assert repo.get_user("root").locked_until is None
    with pytest.raises(NotAuthenticated):
        service.verify_code(chal.token, "not a code", now=NOW, repo=repo)
    assert repo.get_user("root").locked_until == NOW + LOCK


def test_wrong_passwords_and_codes_lock_together(repo):
    add_user(repo, "root@example.test", ("super_admin",), uid="root")
    enrol(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    update(repo, "root", failed_sign_ins=3)  # three wrong passwords already counted
    for _ in range(2):
        with pytest.raises(NotAuthenticated):
            service.verify_code(chal.token, "000000", now=NOW, repo=repo)
    assert repo.get_user("root").locked_until == NOW + LOCK
    assert [e.account_locked for e in repo._events if e.outcome == "code_failed"] == [False, True]
    assert not repo._challenges  # locking deletes the challenges


def test_locked_refusal_is_uniform(repo, monkeypatch):
    add_user(repo)
    add_user(repo, "off@example.test", uid="u2", active=False)
    add_user(repo, "locked@example.test", uid="u3")
    add_user(repo, "root@example.test", ("super_admin",), uid="root")
    enrol(repo)
    update(repo, "u3", locked_until=NOW + LOCK)
    update(repo, "root", locked_until=NOW + LOCK)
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
    for email, pw in [("nobody@example.test", PASSWORD), ("user@example.test", WRONG), ("off@example.test", PASSWORD),
                      ("locked@example.test", PASSWORD), ("root@example.test", PASSWORD)]:
        calls.clear()
        with pytest.raises(NotAuthenticated) as exc:
            service.login(email, pw, now=NOW, repo=repo)
        seen.append((type(exc.value), str(exc.value)))
        assert len(calls) == 1
    assert len(set(seen)) == 1
    assert not repo._challenges and not repo._sessions
    assert [e.outcome for e in repo._events] == [
        "unknown_account", "password_failed", "inactive_account", "refused_locked", "refused_locked",
    ]


class LockingRepo:
    """Locks the account just before the named repository call, as a parallel failure would."""

    def __init__(self, inner, uid, before):
        self.inner, self.uid, self.before = inner, uid, before

    def __getattr__(self, name):
        target = getattr(self.inner, name)
        if name != self.before:
            return target

        def locked_first(*a, **k):
            update(self.inner, self.uid, locked_until=NOW + LOCK)
            return target(*a, **k)
        return locked_first


def test_lock_during_super_admin_login_gives_401(repo):
    add_user(repo, "root@example.test", ("super_admin",), uid="root")
    enrol(repo)
    with pytest.raises(NotAuthenticated) as exc:
        service.login("root@example.test", PASSWORD, now=NOW, repo=LockingRepo(repo, "root", "open_challenge"))
    assert str(exc.value) == "Identifiants invalides."
    assert not repo._challenges
    assert [e.outcome for e in repo._events] == ["refused_locked"]


def test_lock_boundary(repo):
    add_user(repo)
    update(repo, "u1", locked_until=NOW + LOCK, failed_sign_ins=0)
    with pytest.raises(NotAuthenticated):
        service.login("user@example.test", PASSWORD, now=NOW + LOCK - timedelta(microseconds=1), repo=repo)
    assert isinstance(service.login("user@example.test", PASSWORD, now=NOW + LOCK, repo=repo), SessionGrant)
    update(repo, "u1", locked_until=NOW + LOCK)
    fail_login(repo, 4, at=NOW + LOCK)
    assert repo.get_user("u1").failed_sign_ins == 4 and repo.get_user("u1").locked_until == NOW + LOCK
    fail_login(repo, 1, at=NOW + LOCK)
    assert repo.get_user("u1").locked_until == NOW + LOCK + LOCK


def test_failures_during_lock_change_nothing(repo):
    add_user(repo)
    fail_login(repo, 5)
    before = repo.get_user("u1")
    fail_login(repo, 3, at=NOW + timedelta(minutes=1))
    assert repo.get_user("u1") == before


def test_lockout_minutes_setting(repo, monkeypatch):
    use_settings(monkeypatch, lockout_minutes=3)
    add_user(repo)
    fail_login(repo, 5)
    assert repo.get_user("u1").locked_until == NOW + timedelta(minutes=3)


# one event per call

def _world(repo):
    add_user(repo, "root@example.test", ("super_admin",), uid="root")
    add_user(repo, "biz@example.test", ("finance",), uid="biz")
    add_user(repo, "off@example.test", ("finance",), uid="off", active=False)
    return enrol(repo)


def _challenge(repo, secret_enrolled=True):
    return service.login("root@example.test", PASSWORD, now=NOW, repo=repo).token


def _enrol_challenge(repo):
    token = service.login("root@example.test", PASSWORD, now=NOW, repo=repo).token
    return token, totp.from_base32(service.enrolment(token, now=NOW, repo=repo).secret)


def _lock(repo, uid):
    update(repo, uid, locked_until=NOW + LOCK)


def _four(repo, uid):
    update(repo, uid, failed_sign_ins=4)


LOGIN_CASES = {
    "unknown": ("nobody@example.test", PASSWORD, "unknown_account", False, None, None, NotAuthenticated, KEY),
    "inactive": ("off@example.test", PASSWORD, "inactive_account", False, None, None, NotAuthenticated, KEY),
    "locked_right_pw": ("biz@example.test", PASSWORD, "refused_locked", False,
                        lambda r: _lock(r, "biz"), None, NotAuthenticated, KEY),
    "wrong_pw": ("biz@example.test", WRONG, "password_failed", False, None, None, NotAuthenticated, KEY),
    "wrong_pw_locking": ("biz@example.test", WRONG, "password_failed", True,
                         lambda r: _four(r, "biz"), None, NotAuthenticated, KEY),
    "wrong_pw_already_locked": ("biz@example.test", WRONG, "refused_locked", False, None,
                                lambda r: LockingRepo(r, "biz", "record_failed_sign_in"), NotAuthenticated, KEY),
    "business_signed_in": ("biz@example.test", PASSWORD, "signed_in", False, None, None, None, KEY),
    "business_lock_meanwhile": ("biz@example.test", PASSWORD, "refused_locked", False, None,
                                lambda r: LockingRepo(r, "biz", "open_password_session"), NotAuthenticated, KEY),
    "super_admin_code_requested": ("root@example.test", PASSWORD, "code_requested", False, None, None, None, KEY),
    "super_admin_lock_meanwhile": ("root@example.test", PASSWORD, "refused_locked", False, None,
                                   lambda r: LockingRepo(r, "root", "open_challenge"), NotAuthenticated, KEY),
    "super_admin_no_key": ("root@example.test", PASSWORD, "authenticator_unavailable", False, None, None,
                           AuthenticatorUnavailable, ""),
}


@pytest.mark.parametrize("name", list(LOGIN_CASES))
def test_login_writes_one_event(repo, monkeypatch, name):
    email, pw, expected, locked, prep, wrap, raises, key = LOGIN_CASES[name]
    _world(repo)
    use_settings(monkeypatch, totp_key=key)
    if prep:
        prep(repo)
    target = wrap(repo) if wrap else repo
    before = len(repo._events)
    if raises:
        with pytest.raises(raises):
            service.login(email, pw, now=NOW, repo=target)
    else:
        service.login(email, pw, now=NOW, repo=target)
    assert len(repo._events) == before + 1
    event = repo._events[-1]
    assert event.outcome == expected and event.account_locked is locked


VERIFY_CASES = {
    "signed_in": ("signed_in", False, None),
    "wrong_code": ("code_failed", False, NotAuthenticated),
    "wrong_code_locking": ("code_failed", True, NotAuthenticated),
    "wrong_code_already_locked": ("refused_locked", False, NotAuthenticated),
    "overlong_code": ("code_failed", False, NotAuthenticated),
    "unknown_challenge": ("code_failed", False, NotAuthenticated),
    "expired_challenge": ("code_failed", False, NotAuthenticated),
    "inactive": ("inactive_account", False, NotAuthenticated),
    "locked": ("refused_locked", False, NotAuthenticated),
    "unavailable": ("authenticator_unavailable", False, AuthenticatorUnavailable),
}


@pytest.mark.parametrize("name", list(VERIFY_CASES))
def test_verify_code_writes_one_event(repo, monkeypatch, name):
    secret = _world(repo)
    token = _challenge(repo)
    code, target, at = code_at(secret, NOW), repo, NOW
    if name == "wrong_code" or name == "wrong_code_locking" or name == "wrong_code_already_locked":
        code = "000000"
    if name == "wrong_code_locking":
        _four(repo, "root")
    if name == "wrong_code_already_locked":
        target = LockingRepo(repo, "root", "record_failed_sign_in")
    if name == "overlong_code":
        code = "1" * 257
    if name == "unknown_challenge":
        token = "forged"
    if name == "expired_challenge":
        at = NOW + timedelta(minutes=5)
    if name == "inactive":
        update(repo, "root", user=repo.get_user("root").user.model_copy(update={"active": False}))
    if name == "locked":
        _lock(repo, "root")
    if name == "unavailable":
        use_settings(monkeypatch, totp_key="")
    expected, locked, raises = VERIFY_CASES[name]
    before = len(repo._events)
    if raises:
        with pytest.raises(raises):
            service.verify_code(token, code, now=at, repo=target)
    else:
        service.verify_code(token, code, now=at, repo=target)
    assert len(repo._events) == before + 1
    event = repo._events[-1]
    assert event.outcome == expected and event.account_locked is locked
    if name in ("unknown_challenge", "expired_challenge"):
        assert event.user_id is None


CONFIRM_CASES = {
    "enrolled": ("enrolled", False, None),
    "wrong_code": ("code_failed", False, NotAuthenticated),
    "wrong_code_locking": ("code_failed", True, NotAuthenticated),
    "locked": ("refused_locked", False, NotAuthenticated),
    "inactive": ("inactive_account", False, NotAuthenticated),
    "unavailable": ("authenticator_unavailable", False, AuthenticatorUnavailable),
    "unknown_challenge": ("code_failed", False, NotAuthenticated),
    "wrong_code_already_locked": ("refused_locked", False, NotAuthenticated),
}


@pytest.mark.parametrize("name", list(CONFIRM_CASES))
def test_confirm_enrolment_writes_one_event(repo, monkeypatch, name):
    _world(repo)
    update(repo, "root", totp_secret=None, totp_enrolled_at=None)
    token, secret = _enrol_challenge(repo)
    code = code_at(secret, NOW)
    if name.startswith("wrong_code"):
        code = code_at(secret, NOW, 5)
    target = repo
    if name == "wrong_code_locking":
        _four(repo, "root")
    if name == "wrong_code_already_locked":
        target = LockingRepo(repo, "root", "record_failed_sign_in")
    if name == "locked":
        _lock(repo, "root")
    if name == "inactive":
        update(repo, "root", user=repo.get_user("root").user.model_copy(update={"active": False}))
    if name == "unavailable":
        use_settings(monkeypatch, totp_key="")
    if name == "unknown_challenge":
        token = "forged"
    expected, locked, raises = CONFIRM_CASES[name]
    before = len(repo._events)
    if raises:
        with pytest.raises(raises):
            service.confirm_enrolment(token, code, now=NOW, repo=target)
    else:
        service.confirm_enrolment(token, code, now=NOW, repo=target)
    assert len(repo._events) == before + 1
    event = repo._events[-1]
    assert event.outcome == expected and event.account_locked is locked


def test_right_code_losing_the_lock_race_is_refused_like_a_wrong_one(repo):
    secret = _world(repo)
    token = _challenge(repo)
    before = len(repo._events)
    with pytest.raises(NotAuthenticated) as exc:
        service.verify_code(token, code_at(secret, NOW), now=NOW,
                            repo=LockingRepo(repo, "root", "open_code_session"))
    with pytest.raises(NotAuthenticated) as wrong:
        service.verify_code("forged", "000000", now=NOW, repo=repo)
    assert (type(exc.value), str(exc.value)) == (type(wrong.value), str(wrong.value))
    assert [e.outcome for e in repo._events[before:]] == ["refused_locked", "code_failed"]
    assert not repo._sessions
    assert repo.get_user("root").totp_last_step is None


def test_right_enrolment_code_losing_the_lock_race_is_refused(repo):
    _world(repo)
    update(repo, "root", totp_secret=None, totp_enrolled_at=None)
    token, secret = _enrol_challenge(repo)
    before = len(repo._events)
    with pytest.raises(NotAuthenticated) as exc:
        service.confirm_enrolment(token, code_at(secret, NOW), now=NOW,
                                  repo=LockingRepo(repo, "root", "open_enrolment_session"))
    assert str(exc.value) == "Code invalide ou connexion expirée."
    assert [e.outcome for e in repo._events[before:]] == ["refused_locked"]
    assert not repo._sessions
    rec = repo.get_user("root")
    assert rec.totp_secret is None and rec.totp_enrolled_at is None


def test_unknown_account_stores_nothing_typed(repo):
    typed = "typed-secret-as-address"
    with pytest.raises(NotAuthenticated):
        service.login(typed, PASSWORD, now=NOW, repo=repo)
    assert len(repo._events) == 1 and repo._events[0].user_id is None
    assert typed not in repo._events[0].model_dump_json() and PASSWORD not in repo._events[0].model_dump_json()


def test_reset_authenticator(repo):
    secret = _world(repo)
    chal = _challenge(repo)
    session = SessionRecord(
        token_hash=passwords.hash_token("s"), user_id="root", created_at=NOW, expires_at=NOW + timedelta(hours=1),
    )
    repo.add_session(session)
    update(repo, "root", failed_sign_ins=3, locked_until=NOW + LOCK, totp_last_step=7)
    assert service.reset_authenticator(" Root@Example.test ", now=NOW, repo=repo) == "reset"
    rec = repo.get_user("root")
    assert rec.totp_secret is None and rec.totp_enrolled_at is None and rec.totp_last_step is None
    assert rec.failed_sign_ins == 0 and rec.locked_until is None
    assert not repo._sessions and not repo._challenges
    assert repo._events[-1].outcome == "authenticator_reset" and repo._events[-1].user_id == "root"
    with pytest.raises(NotAuthenticated):
        service.verify_code(chal, code_at(secret, NOW), now=NOW, repo=repo)
    assert service.login("root@example.test", PASSWORD, now=NOW, repo=repo).step == "enrol"
    assert service.reset_authenticator("biz@example.test", now=NOW, repo=repo) == "not_enrolled"
    with pytest.raises(InvalidInput):
        service.reset_authenticator("ghost@example.test", now=NOW, repo=repo)
