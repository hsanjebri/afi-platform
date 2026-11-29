import base64
import secrets
from datetime import UTC, datetime, timedelta

import pytest

from modules.identity import passwords, service, totp
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import AuthenticatorUnavailable, ChallengeGrant, NotAuthenticated, SessionGrant, User
from modules.identity.repository import UserRecord
from modules.identity.settings import IdentitySettings
from modules.identity import secretbox

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
PASSWORD = "correct-horse-battery"  # fake test value
KEY = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")  # generated per run


def use_key(monkeypatch, key=KEY, **kw):
    s = IdentitySettings(_env_file=None, totp_key=key, **kw)
    monkeypatch.setattr(service, "get_identity_settings", lambda: s)
    return s


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    return use_key(monkeypatch)


@pytest.fixture
def repo():
    return MemoryRepository()


def add_user(repo, email="root@example.test", roles=("super_admin",), uid="root", active=True):
    user = User(id=uid, display_name="Test User", email=email, roles=list(roles), active=active)
    repo.add_user(UserRecord(user=user, password_hash=passwords.hash_password(PASSWORD), created_at=NOW))
    return user


def enrol(repo, uid="root", at=NOW) -> bytes:
    secret = totp.new_secret()
    key = base64.urlsafe_b64decode(KEY)
    rec = repo.get_user(uid)
    repo._users[uid] = rec.model_copy(update={
        "totp_secret": secretbox.encrypt(key, secret, aad=b"identity.totp:" + uid.encode()),
        "totp_enrolled_at": at,
    })
    return secret


def code_at(secret, at, offset=0):
    return totp.hotp(secret, totp.step_of(at) + offset)


def outcomes(repo):
    return [e.outcome for e in repo._events]


def test_super_admin_password_alone_never_opens_a_session(repo):
    add_user(repo)
    first = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    assert isinstance(first, ChallengeGrant) and first.step == "enrol" and not repo._sessions
    enrol(repo)
    second = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    assert isinstance(second, ChallengeGrant) and second.step == "code" and not repo._sessions
    assert outcomes(repo) == ["code_requested", "code_requested"]


def test_code_opens_the_session(repo):
    add_user(repo)
    secret = enrol(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    grant = service.verify_code(chal.token, code_at(secret, NOW), now=NOW, repo=repo)
    assert isinstance(grant, SessionGrant) and grant.user.id == "root"
    assert service.authenticate(grant.token, now=NOW, repo=repo).id == "root"
    assert repo.get_challenge(passwords.hash_token(chal.token)) is None
    assert outcomes(repo) == ["code_requested", "signed_in"]


def test_code_cannot_be_replayed(repo):
    add_user(repo)
    secret = enrol(repo)
    code = code_at(secret, NOW)
    service.verify_code(service.login("root@example.test", PASSWORD, now=NOW, repo=repo).token, code, now=NOW, repo=repo)
    again = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.verify_code(again.token, code, now=NOW, repo=repo)
    assert outcomes(repo)[-1] == "code_failed"
    # an older step inside the window is refused too, a newer one is accepted
    with pytest.raises(NotAuthenticated):
        service.verify_code(again.token, code_at(secret, NOW, -1), now=NOW, repo=repo)
    assert service.verify_code(again.token, code_at(secret, NOW, 1), now=NOW, repo=repo)


@pytest.mark.parametrize("offset,ok", [(-2, False), (-1, True), (0, True), (1, True), (2, False)])
def test_code_window(repo, offset, ok):
    add_user(repo)
    secret = enrol(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    code = code_at(secret, NOW, offset)
    if ok:
        assert service.verify_code(chal.token, code, now=NOW, repo=repo)
    else:
        with pytest.raises(NotAuthenticated):
            service.verify_code(chal.token, code, now=NOW, repo=repo)


def test_challenge_expiry_boundary(repo):
    add_user(repo)
    secret = enrol(repo)
    a = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    assert a.expires_at == NOW + timedelta(minutes=5)
    with pytest.raises(NotAuthenticated):
        service.verify_code(a.token, code_at(secret, a.expires_at), now=a.expires_at, repo=repo)
    b = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    at = b.expires_at - timedelta(microseconds=1)
    assert service.verify_code(b.token, code_at(secret, at), now=at, repo=repo)


def test_challenge_is_single_use(repo):
    add_user(repo)
    secret = enrol(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    service.verify_code(chal.token, code_at(secret, NOW), now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.verify_code(chal.token, code_at(secret, NOW, 1), now=NOW, repo=repo)
    assert repo._events[-1].user_id is None  # challenge gone: no user recorded


def test_new_challenge_replaces_old(repo):
    add_user(repo)
    secret = enrol(repo)
    old = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    new = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.verify_code(old.token, code_at(secret, NOW), now=NOW, repo=repo)
    assert service.verify_code(new.token, code_at(secret, NOW), now=NOW, repo=repo)


def test_wrong_step_or_foreign_challenge_is_refused(repo):
    add_user(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)  # enrol step
    with pytest.raises(NotAuthenticated):
        service.verify_code(chal.token, "123456", now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.enrolment("forged", now=NOW, repo=repo)
    enrol(repo)
    code_chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.enrolment(code_chal.token, now=NOW, repo=repo)
    with pytest.raises(NotAuthenticated):
        service.confirm_enrolment(code_chal.token, "123456", now=NOW, repo=repo)


def test_enrolment_flow(repo):
    add_user(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    info = service.enrolment(chal.token, now=NOW, repo=repo)
    assert len(info.secret) == 32 and info.secret in info.otpauth_uri
    assert info.account == "root@example.test" and info.issuer == "AFI"
    assert service.enrolment(chal.token, now=NOW, repo=repo).secret == info.secret
    assert outcomes(repo) == ["code_requested"]  # reading the key writes no event
    stored = repo.get_challenge(passwords.hash_token(chal.token)).totp_secret
    assert info.secret not in stored
    grant = service.confirm_enrolment(chal.token, code_at(totp.from_base32(info.secret), NOW), now=NOW, repo=repo)
    assert service.authenticate(grant.token, now=NOW, repo=repo).id == "root"
    rec = repo.get_user("root")
    assert rec.totp_enrolled_at == NOW and rec.totp_secret == stored
    assert outcomes(repo) == ["code_requested", "enrolled"]
    assert service.login("root@example.test", PASSWORD, now=NOW, repo=repo).step == "code"


def test_enrolment_rejects_wrong_code(repo):
    add_user(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    info = service.enrolment(chal.token, now=NOW, repo=repo)
    wrong = code_at(totp.from_base32(info.secret), NOW, 5)
    with pytest.raises(NotAuthenticated):
        service.confirm_enrolment(chal.token, wrong, now=NOW, repo=repo)
    assert repo.get_user("root").totp_enrolled_at is None and not repo._sessions
    assert outcomes(repo)[-1] == "code_failed"


def test_missing_key_is_unavailable(repo, monkeypatch):
    add_user(repo)
    add_user(repo, "biz@example.test", ("finance",), uid="biz")
    use_key(monkeypatch, key="")
    with pytest.raises(AuthenticatorUnavailable):
        service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    assert outcomes(repo) == ["authenticator_unavailable"] and not repo._sessions and not repo._challenges
    assert repo.get_user("root").failed_sign_ins == 0
    assert isinstance(service.login("biz@example.test", PASSWORD, now=NOW, repo=repo), SessionGrant)


def test_malformed_key_is_unavailable(repo, monkeypatch):
    add_user(repo)
    use_key(monkeypatch, key="not-a-key")
    with pytest.raises(AuthenticatorUnavailable):
        service.login("root@example.test", PASSWORD, now=NOW, repo=repo)


def test_changed_key_is_unavailable(repo, monkeypatch):
    add_user(repo)
    secret = enrol(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    use_key(monkeypatch, key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"))
    with pytest.raises(AuthenticatorUnavailable):
        service.verify_code(chal.token, code_at(secret, NOW), now=NOW, repo=repo)
    assert outcomes(repo) == ["code_requested", "authenticator_unavailable"]
    assert repo._events[-1].user_id == "root" and repo.get_user("root").failed_sign_ins == 0


def test_unenrolled_super_admin_session_is_refused(repo):
    from modules.identity.repository import SessionRecord
    add_user(repo)
    repo.add_session(SessionRecord(
        token_hash=passwords.hash_token("tok"), user_id="root", created_at=NOW, expires_at=NOW + timedelta(hours=1),
    ))
    with pytest.raises(NotAuthenticated):
        service.authenticate("tok", now=NOW, repo=repo)
    enrol(repo)
    assert service.authenticate("tok", now=NOW, repo=repo).id == "root"


def test_business_role_unchanged(repo):
    add_user(repo, "biz@example.test", ("finance",), uid="biz")
    grant = service.login("biz@example.test", PASSWORD, now=NOW, repo=repo)
    assert isinstance(grant, SessionGrant) and not repo._challenges
    assert service.authenticate(grant.token, now=NOW, repo=repo).id == "biz"


def test_logout_writes_one_event_and_is_idempotent(repo):
    add_user(repo, "biz@example.test", ("finance",), uid="biz")
    grant = service.login("biz@example.test", PASSWORD, now=NOW, repo=repo)
    service.logout(grant.token, repo=repo)
    service.logout(grant.token, repo=repo)
    service.logout("never-issued", repo=repo)
    assert outcomes(repo) == ["signed_in", "signed_out"]


def test_ciphertext_copied_to_another_account_does_not_verify(repo):
    add_user(repo)
    add_user(repo, "other@example.test", ("super_admin",), uid="other")
    secret = enrol(repo, "root")
    repo._users["other"] = repo.get_user("other").model_copy(update={
        "totp_secret": repo.get_user("root").totp_secret, "totp_enrolled_at": NOW,
    })
    chal = service.login("other@example.test", PASSWORD, now=NOW, repo=repo)
    assert chal.step == "code"
    with pytest.raises(AuthenticatorUnavailable):
        service.verify_code(chal.token, code_at(secret, NOW), now=NOW, repo=repo)
    assert not repo._sessions
    assert outcomes(repo)[-1] == "authenticator_unavailable"
    # the original owner still signs in with the same ciphertext
    own = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    assert isinstance(service.verify_code(own.token, code_at(secret, NOW), now=NOW, repo=repo), SessionGrant)


def test_stored_secret_is_sealed_and_bound_to_its_user_id(repo):
    add_user(repo)
    chal = service.login("root@example.test", PASSWORD, now=NOW, repo=repo)
    info = service.enrolment(chal.token, now=NOW, repo=repo)
    service.confirm_enrolment(chal.token, code_at(totp.from_base32(info.secret), NOW), now=NOW, repo=repo)
    stored = repo.get_user("root").totp_secret
    clear = totp.from_base32(info.secret)
    key = base64.urlsafe_b64decode(KEY)
    assert stored != info.secret and info.secret not in stored and clear not in stored.encode()
    assert secretbox.decrypt(key, stored, aad=b"identity.totp:root") == clear
    for wrong_aad in (b"identity.totp:other", b"identity.totp:", b"", b"identity.totp:root "):
        with pytest.raises(secretbox.SecretUnreadable):
            secretbox.decrypt(key, stored, aad=wrong_aad)
