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

from modules.identity.contract import (
    AccountConflict, ApiClient, IntegratorPolicy, Invitation, InvitationRejected, UnknownApiKey, User,
)
from modules.identity.repository import (
    ApiKeyRecord, ChallengeRecord, InvitationRecord, SessionRecord, SignInEventRecord, UserRecord,
)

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


def api_key_record(key_id="k1", name="Integrator", domains=("integrator.example",), *,
                   rate_per_minute=60, allow_no_origin=False, scopes=("conversation",),
                   secret="raw-api-secret") -> ApiKeyRecord:
    policy = IntegratorPolicy(domains=list(domains), allow_no_origin=allow_no_origin,
                              rate_per_minute=rate_per_minute, scopes=list(scopes))
    client = ApiClient(id=key_id, name=name, scopes=list(scopes), policy=policy)
    return ApiKeyRecord(client=client, secret_hash=sha(secret), issued_by="admin", created_at=NOW)


LOCK = timedelta(minutes=15)


def challenge_record(token="raw-challenge-token", uid="u1", step="code", secret=None, expires_at=None) -> ChallengeRecord:
    return ChallengeRecord(token_hash=sha(token), user_id=uid, step=step, totp_secret=secret, created_at=NOW,
                           expires_at=expires_at or NOW + timedelta(minutes=5))


def enrolled_record(uid="u1", email="a@example.test", roles=("super_admin",), last_step=None) -> UserRecord:
    return user_record(uid, email, roles).model_copy(
        update={"totp_secret": "v1.ciphertext", "totp_enrolled_at": NOW, "totp_last_step": last_step})


def fail(repo, *, now=NOW, uid="u1", lock_until=None):
    return repo.record_failed_sign_in(uid, now=now, threshold=5, lock_until=lock_until or now + LOCK)


def lock(repo, uid="u1", now=NOW):
    for _ in range(5):
        fail(repo, now=now, uid=uid)


def event(eid, at=NOW, uid="u1", outcome="signed_in", locked=False) -> SignInEventRecord:
    return SignInEventRecord(id=eid, at=at, user_id=uid, outcome=outcome, account_locked=locked)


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

    # lockout

    def test_failures_in_sequence_lock_once(self, repo):
        repo.add_user(user_record())
        first_lock = NOW + LOCK
        results = [fail(repo, lock_until=first_lock + timedelta(seconds=i)) for i in range(10)]
        assert results == ["counted"] * 4 + ["locked_now"] + ["already_locked"] * 5
        rec = repo.get_user("u1")
        assert rec.failed_sign_ins == 0
        assert rec.locked_until == first_lock + timedelta(seconds=4)  # the fifth call's value

    def test_failure_while_locked_changes_nothing(self, repo):
        repo.add_user(user_record())
        lock(repo)
        before = repo.get_user("u1")
        assert fail(repo, now=NOW + timedelta(minutes=1), lock_until=NOW + timedelta(days=1)) == "already_locked"
        assert repo.get_user("u1") == before

    def test_failure_after_lock_expiry_counts_from_zero(self, repo):
        repo.add_user(user_record())
        lock(repo)
        at = NOW + LOCK  # locked_until == now: open again
        assert fail(repo, now=at) == "counted"
        assert repo.get_user("u1").failed_sign_ins == 1

    def test_lock_deletes_the_users_challenges(self, repo):
        repo.add_user(user_record())
        repo.open_challenge(challenge_record(), now=NOW)
        lock(repo)
        assert repo.get_challenge(sha("raw-challenge-token")) is None

    def test_password_session_refused_while_locked(self, repo):
        repo.add_user(user_record())
        lock(repo)
        s = session_record()
        assert repo.open_password_session(s, now=NOW + timedelta(minutes=1)) is False
        assert repo.get_session(s.token_hash) is None
        assert repo.open_password_session(s, now=NOW + LOCK) is True  # boundary: open at locked_until
        assert repo.get_session(s.token_hash) == s

    def test_password_session_resets_the_count_and_needs_an_active_user(self, repo):
        repo.add_user(user_record())
        repo.add_user(user_record("u2", "c@example.test", active=False))
        for _ in range(4):
            fail(repo)
        assert repo.open_password_session(session_record(), now=NOW) is True
        assert repo.get_user("u1").failed_sign_ins == 0
        s2 = session_record("s2", uid="u2")
        assert repo.open_password_session(s2, now=NOW) is False
        assert repo.get_session(s2.token_hash) is None
        assert repo.open_password_session(session_record("s3", uid="ghost"), now=NOW) is False

    # challenges

    def test_challenge_refused_while_locked(self, repo):
        repo.add_user(user_record())
        lock(repo)
        c = challenge_record()
        assert repo.open_challenge(c, now=NOW + timedelta(minutes=1)) is False
        assert repo.get_challenge(c.token_hash) is None
        assert repo.open_challenge(c, now=NOW + LOCK) is True
        assert repo.get_challenge(c.token_hash) == c

    def test_challenge_refused_for_inactive_or_unknown_account(self, repo):
        repo.add_user(user_record(active=False))
        assert repo.open_challenge(challenge_record(), now=NOW) is False
        assert repo.open_challenge(challenge_record(uid="ghost"), now=NOW) is False
        assert repo.get_challenge(sha("raw-challenge-token")) is None

    def test_challenge_is_single_use(self, repo):
        repo.add_user(enrolled_record())
        repo.open_challenge(challenge_record(), now=NOW)
        s = session_record()
        assert repo.open_code_session(sha("raw-challenge-token"), user_id="u1", step=10, now=NOW, session=s) is True
        assert repo.get_challenge(sha("raw-challenge-token")) is None
        again = session_record("s-again")
        assert repo.open_code_session(sha("raw-challenge-token"), user_id="u1", step=11, now=NOW,
                                      session=again) is False
        assert repo.get_session(again.token_hash) is None

    def test_challenge_expiry_boundary(self, repo):
        repo.add_user(enrolled_record())
        exp = NOW + timedelta(minutes=5)
        repo.open_challenge(challenge_record(expires_at=exp), now=NOW)
        tok = sha("raw-challenge-token")
        assert repo.open_code_session(tok, user_id="u1", step=10, now=exp, session=session_record()) is False
        assert repo.get_challenge(tok) is not None
        late = exp - timedelta(microseconds=1)
        assert repo.open_code_session(tok, user_id="u1", step=10, now=late, session=session_record()) is True

    def test_new_challenge_replaces_old(self, repo):
        repo.add_user(user_record())
        repo.add_user(user_record("u2", "c@example.test"))
        repo.open_challenge(challenge_record("old"), now=NOW)
        repo.open_challenge(challenge_record("other-user", uid="u2"), now=NOW)
        repo.open_challenge(challenge_record("new"), now=NOW)
        assert repo.get_challenge(sha("old")) is None
        assert repo.get_challenge(sha("new")) is not None
        assert repo.get_challenge(sha("other-user")) is not None

    def test_challenge_must_belong_to_the_user_and_step(self, repo):
        repo.add_user(enrolled_record())
        repo.add_user(enrolled_record("u2", "c@example.test"))
        repo.add_user(user_record("u3", "d@example.test", ("super_admin",)))
        repo.open_challenge(challenge_record(), now=NOW)
        repo.open_challenge(challenge_record("enrol-tok", uid="u3", step="enrol", secret="v1.x"), now=NOW)
        tok = sha("raw-challenge-token")
        s = session_record(uid="u2")
        assert repo.open_code_session(tok, user_id="u2", step=10, now=NOW, session=s) is False  # foreign
        assert repo.open_code_session(sha("enrol-tok"), user_id="u3", step=10, now=NOW,
                                      session=session_record("s3", uid="u3")) is False  # wrong step
        assert repo.get_session(s.token_hash) is None and repo.get_challenge(tok) is not None

    def test_code_session_refuses_replayed_step(self, repo):
        repo.add_user(enrolled_record(last_step=10))
        for step in (9, 10):
            repo.open_challenge(challenge_record(), now=NOW)
            s = session_record(f"s{step}")
            assert repo.open_code_session(sha("raw-challenge-token"), user_id="u1", step=step, now=NOW,
                                          session=s) is False
            assert repo.get_session(s.token_hash) is None
        s = session_record("s11")
        assert repo.open_code_session(sha("raw-challenge-token"), user_id="u1", step=11, now=NOW, session=s)
        assert repo.get_user("u1").totp_last_step == 11

    def test_code_session_needs_an_enrolled_active_unlocked_user(self, repo):
        repo.add_user(user_record(roles=("super_admin",)))  # not enrolled
        repo.open_challenge(challenge_record(), now=NOW)
        s = session_record()
        assert repo.open_code_session(sha("raw-challenge-token"), user_id="u1", step=10, now=NOW, session=s) is False
        repo.add_user(enrolled_record("u2", "c@example.test"))
        repo.open_challenge(challenge_record("t2", uid="u2"), now=NOW)
        lock(repo, "u2")
        s2 = session_record("s2", uid="u2")
        assert repo.open_code_session(sha("t2"), user_id="u2", step=10, now=NOW, session=s2) is False
        assert repo.get_session(s.token_hash) is None and repo.get_session(s2.token_hash) is None

    def test_session_and_challenge_change_together(self, repo):
        repo.add_user(enrolled_record(last_step=10))
        for _ in range(3):
            fail(repo)
        repo.open_challenge(challenge_record(), now=NOW)
        tok = sha("raw-challenge-token")
        s = session_record()
        assert repo.open_code_session(tok, user_id="u1", step=10, now=NOW, session=s) is False  # replay
        assert repo.get_session(s.token_hash) is None
        assert repo.get_challenge(tok) is not None
        rec = repo.get_user("u1")
        assert rec.failed_sign_ins == 3 and rec.totp_last_step == 10
        assert repo.open_code_session(tok, user_id="u1", step=11, now=NOW, session=s) is True
        assert repo.get_session(s.token_hash) == s
        assert repo.get_challenge(tok) is None
        rec = repo.get_user("u1")
        assert rec.failed_sign_ins == 0 and rec.totp_last_step == 11

    # enrolment

    def test_enrolment_moves_secret_once(self, repo):
        repo.add_user(user_record(roles=("super_admin",)))
        repo.open_challenge(challenge_record(step="enrol", secret="v1.cipher"), now=NOW)
        tok = sha("raw-challenge-token")
        s = session_record()
        assert repo.open_enrolment_session(tok, user_id="u1", step=42, now=NOW, session=s) is True
        rec = repo.get_user("u1")
        assert rec.totp_secret == "v1.cipher" and rec.totp_enrolled_at == NOW and rec.totp_last_step == 42
        assert repo.get_session(s.token_hash) == s and repo.get_challenge(tok) is None
        # a second enrolment is refused, and leaves the stored secret alone
        repo.open_challenge(challenge_record("again", step="enrol", secret="v1.other"), now=NOW)
        s2 = session_record("s2")
        assert repo.open_enrolment_session(sha("again"), user_id="u1", step=43, now=NOW, session=s2) is False
        assert repo.get_user("u1").totp_secret == "v1.cipher"
        assert repo.get_session(s2.token_hash) is None

    def test_enrolment_refused_while_locked_or_expired(self, repo):
        repo.add_user(user_record(roles=("super_admin",)))
        exp = NOW + timedelta(minutes=5)
        repo.open_challenge(challenge_record(step="enrol", secret="v1.c", expires_at=exp), now=NOW)
        tok = sha("raw-challenge-token")
        assert repo.open_enrolment_session(tok, user_id="u1", step=1, now=exp, session=session_record()) is False
        assert repo.get_user("u1").totp_secret is None
        lock(repo)  # also deletes the challenge
        assert repo.open_enrolment_session(tok, user_id="u1", step=1, now=NOW, session=session_record()) is False

    def test_sealed_secret_is_carried_over_unchanged_and_not_exposed(self, repo):
        sealed = "v1.opaque-sealed-value"
        repo.add_user(user_record(roles=("super_admin",)))
        repo.open_challenge(challenge_record(step="enrol", secret=sealed), now=NOW)
        repo.open_enrolment_session(sha("raw-challenge-token"), user_id="u1", step=1, now=NOW,
                                    session=session_record())
        rec = repo.get_user("u1")
        assert rec.totp_secret == sealed  # the repository neither re-encodes nor drops what the service sealed
        assert repo.get_challenge(sha("raw-challenge-token")) is None
        assert sealed not in repr(rec.user) and sealed not in rec.user.model_dump_json()

    def test_reset_authenticator_clears_everything(self, repo):
        repo.add_user(enrolled_record(last_step=7))
        repo.add_user(enrolled_record("u2", "c@example.test"))
        lock(repo)
        repo.add_session(session_record("s1"))
        repo.add_session(session_record("s2-other", uid="u2"))
        repo.open_challenge(challenge_record("c2", uid="u2"), now=NOW)
        repo.reset_authenticator("u1")
        rec = repo.get_user("u1")
        assert (rec.totp_secret, rec.totp_enrolled_at, rec.totp_last_step) == (None, None, None)
        assert (rec.failed_sign_ins, rec.locked_until) == (0, None)
        assert rec.user == user_record(roles=("super_admin",)).user and rec.password_hash == FAKE_HASH
        assert repo.get_session(sha("s1")) is None
        assert repo.get_session(sha("s2-other")) is not None and repo.get_challenge(sha("c2")) is not None
        repo.open_challenge(challenge_record("c1"), now=NOW)  # open again after the lock cleared
        assert repo.get_challenge(sha("c1")) is not None
        repo.reset_authenticator("u1")
        assert repo.get_challenge(sha("c1")) is None
        repo.reset_authenticator("ghost")  # idempotent, no error

    # sign-in log

    def test_sign_in_events_newest_first_and_limited(self, repo):
        repo.add_user(user_record())
        repo.add_user(user_record("u2", "c@example.test"))
        repo.add_sign_in_event(event("e1", NOW, "u1", "password_failed"))
        repo.add_sign_in_event(event("e3", NOW + timedelta(minutes=2), "u1", "signed_in"))
        repo.add_sign_in_event(event("e2", NOW + timedelta(minutes=1), "u2", "code_failed", locked=True))
        repo.add_sign_in_event(event("e2b", NOW + timedelta(minutes=1), "u1", "signed_out"))
        rows = repo.list_sign_in_events(user_id=None, limit=100)
        assert [r.id for r in rows] == ["e3", "e2", "e2b", "e1"]  # ties by id
        assert rows[1].email == "c@example.test" and rows[1].account_locked is True
        assert rows[0].email == "a@example.test" and rows[0].outcome == "signed_in"
        assert [r.id for r in repo.list_sign_in_events(user_id=None, limit=2)] == ["e3", "e2"]
        assert [r.id for r in repo.list_sign_in_events(user_id="u1", limit=100)] == ["e3", "e2b", "e1"]
        assert repo.list_sign_in_events(user_id="nobody", limit=100) == []

    def test_unknown_account_event_has_no_email(self, repo):
        repo.add_sign_in_event(event("e1", uid=None, outcome="unknown_account"))
        (row,) = repo.list_sign_in_events(user_id=None, limit=10)
        assert row.user_id is None and row.email is None and row.outcome == "unknown_account"
        assert "@" not in row.model_dump_json()


    # integrator keys

    def test_api_key_add_and_get(self, repo):
        rec = api_key_record()
        repo.add_api_key(rec)
        assert repo.get_api_key("k1") == rec
        assert repo.get_api_key("never-issued") is None

    def test_api_key_revoke_sets_the_fields_once(self, repo):
        repo.add_api_key(api_key_record())
        at = NOW + timedelta(hours=1)
        revoked = repo.revoke_api_key("k1", now=at, by="admin")
        assert revoked.revoked_at == at and revoked.revoked_by == "admin"
        again = repo.revoke_api_key("k1", now=NOW + timedelta(hours=2), by="other")
        assert again == revoked

    def test_api_key_revoke_unknown_id_is_refused(self, repo):
        with pytest.raises(UnknownApiKey):
            repo.revoke_api_key("never-issued", now=NOW, by="admin")

    def test_api_key_stores_only_the_hash(self, repo):
        rec = api_key_record(secret="raw-api-secret-xyz")
        repo.add_api_key(rec)
        dump = repo.get_api_key("k1").model_dump_json()
        assert "raw-api-secret-xyz" not in dump and rec.secret_hash in dump
        assert repo.get_api_key("raw-api-secret-xyz") is None
