"""Behaviour every identity Repository must have. Subclass in a test_*.py file and provide two fixtures,
`repo` (may hold setup rows) and `empty_repo` (a repository with no stored user at all), and implement
`stored_user_count(self, repo) -> int`:

    class TestMemory(RepositoryContract):
        @pytest.fixture
        def repo(self): return MemoryRepository()

        @pytest.fixture
        def empty_repo(self): return MemoryRepository()

        def stored_user_count(self, repo): return len(repo._users)
"""
import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from modules.identity.contract import AccountConflict, Invitation, InvitationRejected, User
from modules.identity.repository import InvitationRecord, SessionRecord, UserRecord

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
FAKE_HASH = "$argon2id$fake-hash-for-tests"


def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def user_record(uid="u1", email="a@example.test", roles=("finance",), **kw) -> UserRecord:
    user = User(id=uid, display_name="Test User", email=email, roles=list(roles), **kw)
    return UserRecord(user=user, password_hash=FAKE_HASH, created_at=NOW)


def invitation_record(token="raw-invite-token", email="b@example.test", roles=("finance",),
                      expires_at=None, iid="i1") -> InvitationRecord:
    inv = Invitation(id=iid, email=email, roles=list(roles), invited_by="u0",
                     expires_at=expires_at or NOW + timedelta(hours=72))
    return InvitationRecord(invitation=inv, token_hash=sha(token), created_at=NOW)


def session_record(token="raw-session-token", uid="u1", expires_at=None) -> SessionRecord:
    return SessionRecord(token_hash=sha(token), user_id=uid, created_at=NOW,
                         expires_at=expires_at or NOW + timedelta(hours=12))


def redeem(repo, token="raw-invite-token", *, now=NOW, uid="u2", name="New User"):
    return repo.redeem_invitation(sha(token), now=now, user_id=uid, display_name=name, password_hash=FAKE_HASH)


class RepositoryContract:
    def stored_user_count(self, repo) -> int:
        raise NotImplementedError

    # users

    def test_add_find_and_get_user(self, repo):
        rec = user_record()
        repo.add_user(rec)
        assert repo.get_user("u1") == rec
        assert repo.find_user_by_email("a@example.test") == rec

    def test_unknown_user_is_none(self, repo):
        assert repo.get_user("nope") is None
        assert repo.find_user_by_email("nobody@example.test") is None

    def test_email_is_unique(self, repo):
        repo.add_user(user_record("u1", "a@example.test"))
        with pytest.raises(AccountConflict):
            repo.add_user(user_record("u2", "a@example.test"))
        assert repo.get_user("u2") is None

    def test_update_password_hash(self, repo):
        repo.add_user(user_record())
        repo.update_password_hash("u1", "$argon2id$other")
        assert repo.get_user("u1").password_hash == "$argon2id$other"

    # seed

    def test_seed_returns_true_then_false(self, repo):
        assert repo.seed_super_admin(user_record("s1", "root@example.test", ("super_admin",))) is True
        assert repo.seed_super_admin(user_record("s2", "root2@example.test", ("super_admin",))) is False
        assert repo.get_user("s2") is None
        assert repo.get_user("s1").user.roles == ["super_admin"]

    def test_seed_refuses_an_email_held_by_another_account(self, repo):
        repo.add_user(user_record("u1", "a@example.test", ("finance",)))
        with pytest.raises(AccountConflict):
            repo.seed_super_admin(user_record("s1", "a@example.test", ("super_admin",)))
        assert repo.get_user("s1") is None

    def test_has_super_admin_false_on_an_empty_store(self, empty_repo):
        assert self.stored_user_count(empty_repo) == 0
        assert empty_repo.has_super_admin() is False
        assert self.stored_user_count(empty_repo) == 0

    def test_has_super_admin_ignores_other_roles(self, empty_repo):
        empty_repo.add_user(user_record("f1", "fin@example.test", ("finance",)))
        empty_repo.add_user(user_record("d1", "dg@example.test", ("director_general",)))
        assert empty_repo.has_super_admin() is False
        assert self.stored_user_count(empty_repo) == 2

    def test_has_super_admin_true_after_seed(self, repo):
        assert repo.seed_super_admin(user_record("s1", "root@example.test", ("super_admin",))) is True
        assert repo.has_super_admin() is True

    def test_has_super_admin_counts_an_inactive_super_admin(self, repo):
        repo.add_user(user_record("s1", "root@example.test", ("super_admin",), active=False))
        assert repo.has_super_admin() is True
        assert repo.seed_super_admin(user_record("s2", "root2@example.test", ("super_admin",))) is False

    def test_has_super_admin_with_several_super_admins_and_emails(self, repo):
        repo.add_user(user_record("s1", "root1@example.test", ("super_admin",)))
        repo.add_user(user_record("s2", "root2@example.test", ("super_admin",)))
        before = self.stored_user_count(repo)
        assert repo.has_super_admin() is True
        assert self.stored_user_count(repo) == before

    # invitations

    def test_redeem_creates_the_user_from_the_invitation(self, repo):
        repo.add_invitation(invitation_record(email="b@example.test", roles=("finance", "technical")))
        user = redeem(repo)
        assert user.id == "u2" and user.display_name == "New User"
        assert user.email == "b@example.test" and user.roles == ["finance", "technical"] and user.active
        stored = repo.find_user_by_email("b@example.test")
        assert stored.user == user and stored.password_hash == FAKE_HASH

    def test_invitation_is_single_use(self, repo):
        repo.add_invitation(invitation_record())
        redeem(repo)
        with pytest.raises(InvitationRejected):
            redeem(repo, uid="u3")
        assert repo.get_user("u3") is None

    def test_unknown_invitation_is_rejected(self, repo):
        with pytest.raises(InvitationRejected):
            redeem(repo, token="never-issued")

    def test_invitation_expiry_boundary(self, repo):
        exp = NOW + timedelta(hours=1)
        repo.add_invitation(invitation_record("t-at", "at@example.test", expires_at=exp, iid="i-at"))
        repo.add_invitation(invitation_record("t-before", "before@example.test", expires_at=exp, iid="i-before"))
        with pytest.raises(InvitationRejected):
            redeem(repo, "t-at", now=exp, uid="u-at")
        assert repo.get_user("u-at") is None
        assert redeem(repo, "t-before", now=exp - timedelta(microseconds=1), uid="u-before").id == "u-before"

    def test_failed_redemption_on_a_taken_email_leaves_the_invitation_unused(self, repo):
        repo.add_user(user_record("u1", "b@example.test"))
        repo.add_invitation(invitation_record(email="b@example.test"))
        with pytest.raises(AccountConflict):
            redeem(repo)
        # still unused: a second attempt hits the e-mail conflict again, not "already used"
        with pytest.raises(AccountConflict):
            redeem(repo, uid="u3")
        assert repo.get_user("u2") is None and repo.get_user("u3") is None

    # sessions

    def test_session_add_get_delete(self, repo):
        repo.add_user(user_record())
        rec = session_record()
        repo.add_session(rec)
        assert repo.get_session(rec.token_hash) == rec
        repo.delete_session(rec.token_hash)
        assert repo.get_session(rec.token_hash) is None
        repo.delete_session(rec.token_hash)  # idempotent
        repo.delete_session("never-existed")

    def test_delete_expired_sessions_boundary(self, repo):
        repo.add_user(user_record())
        exp = NOW + timedelta(hours=1)
        repo.add_session(session_record("s-old", expires_at=exp - timedelta(seconds=1)))
        repo.add_session(session_record("s-edge", expires_at=exp))
        repo.add_session(session_record("s-live", expires_at=exp + timedelta(seconds=1)))
        assert repo.delete_expired_sessions(exp) == 2  # expires_at <= now is expired
        assert repo.get_session(sha("s-old")) is None
        assert repo.get_session(sha("s-edge")) is None
        assert repo.get_session(sha("s-live")) is not None
        assert repo.delete_expired_sessions(exp) == 0

    # secrets

    def test_only_hashes_are_stored(self, repo):
        raw_session, raw_invite = "raw-session-token-xyz", "raw-invite-token-xyz"
        repo.add_user(user_record())
        repo.add_session(session_record(raw_session))
        repo.add_invitation(invitation_record(raw_invite))
        stored = [repo.get_session(sha(raw_session)), repo.find_user_by_email("a@example.test")]
        stored.append(repo.find_user_by_email(redeem(repo, raw_invite).email))
        assert repo.get_session(raw_session) is None  # the raw token is not a key
        for rec in stored:
            dump = rec.model_dump_json()
            assert raw_session not in dump and raw_invite not in dump
        assert stored[0].token_hash == sha(raw_session)
