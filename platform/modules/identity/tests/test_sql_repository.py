"""Identity on PostgreSQL: the shared repository behaviour, concurrency and migrations, on a temporary database."""
import threading
from datetime import timedelta

import pytest
from alembic import command
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.identity.adapters.sql import SchemaNotMigrated, SqlRepository
from modules.identity.contract import AccountConflict, InvitationRejected
from modules.identity.tests.repository_contract import (
    LOCK, NOW, RepositoryContract, api_key_record, challenge_record, enrolled_record, fail, invitation_record,
    lock, redeem, session_record, sha, user_record,
)

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


def identity_owners():
    return [o for o in migrations.owners() if o.name == "identity"]


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def run_together(*calls):
    """Run each callable in its own thread, released at the same moment; return (result or exception) per call."""
    barrier = threading.Barrier(len(calls))
    out = [None] * len(calls)

    def worker(i, call):
        barrier.wait()
        try:
            out[i] = call()
        except Exception as exc:  # noqa: BLE001 - the outcome is what the test inspects
            out[i] = exc

    threads = [threading.Thread(target=worker, args=(i, c)) for i, c in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return out


class TestSqlRepository(RepositoryContract):
    @pytest.fixture
    def repo(self, engine):
        repo = SqlRepository(engine)
        repo.add_user(user_record("u0", "inviter@example.test"))  # the inviter the shared helpers name (foreign key)
        return repo

    @pytest.fixture
    def empty_repo(self, engine):
        return SqlRepository(engine)

    def stored_user_count(self, repo):
        with repo.engine.connect() as conn:
            return conn.execute(text("SELECT count(*) FROM identity.users")).scalar_one()

    def test_raw_tables_hold_only_hashes(self, repo, engine):
        raw_session, raw_invite = "raw-session-token-xyz", "raw-invite-token-xyz"
        repo.add_user(user_record())
        repo.add_session(session_record(raw_session))
        repo.add_invitation(invitation_record(raw_invite))
        redeem(repo, raw_invite)
        with engine.connect() as conn:
            dumps = [str(conn.execute(text(f"SELECT t::text FROM identity.{t} t")).fetchall())
                     for t in ("users", "invitations", "sessions")]
            hashes = {conn.execute(text("SELECT token_hash FROM identity.invitations")).scalar_one(),
                      conn.execute(text("SELECT token_hash FROM identity.sessions")).scalar_one()}
        for dump in dumps:
            assert raw_session not in dump and raw_invite not in dump
        assert hashes == {sha(raw_invite), sha(raw_session)}

    def test_raw_api_key_table_holds_only_the_hash(self, repo, engine):
        rec = api_key_record(secret="raw-api-secret-xyz")
        repo.add_api_key(rec)
        with engine.connect() as conn:
            dump = str(conn.execute(text("SELECT t::text FROM identity.api_keys t")).fetchall())
            stored = conn.execute(text("SELECT secret_hash FROM identity.api_keys")).scalar_one()
        assert "raw-api-secret-xyz" not in dump and stored == rec.secret_hash

    def test_deleting_a_user_removes_the_sessions(self, repo, engine):
        repo.add_user(user_record())
        repo.add_session(session_record())
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM identity.users WHERE id = 'u1'"))
        assert repo.get_session(sha("raw-session-token")) is None


def test_concurrent_acceptance_creates_one_user(engine):
    repo = SqlRepository(engine)
    repo.add_user(user_record("u0", "inviter@example.test"))
    repo.add_invitation(invitation_record())
    out = run_together(lambda: redeem(repo, uid="u2", name="First"), lambda: redeem(repo, uid="u3", name="Second"))
    users = [o for o in out if not isinstance(o, Exception)]
    errors = [o for o in out if isinstance(o, Exception)]
    assert len(users) == 1 and len(errors) == 1 and isinstance(errors[0], InvitationRejected)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM identity.users WHERE email = 'b@example.test'")).scalar_one() == 1


def test_concurrent_seed_creates_one_super_admin(engine):
    repo = SqlRepository(engine)
    out = run_together(
        lambda: repo.seed_super_admin(user_record("s1", "root1@example.test", ("super_admin",))),
        lambda: repo.seed_super_admin(user_record("s2", "root2@example.test", ("super_admin",))),
    )
    assert sorted(out) == [False, True]
    with engine.connect() as conn:
        assert conn.execute(
            text("SELECT count(*) FROM identity.users WHERE roles @> '[\"super_admin\"]'::jsonb")).scalar_one() == 1


def test_concurrent_add_user_same_email_conflicts(engine):
    repo = SqlRepository(engine)
    out = run_together(lambda: repo.add_user(user_record("u1", "same@example.test")),
                       lambda: repo.add_user(user_record("u2", "same@example.test")))
    assert sum(isinstance(o, AccountConflict) for o in out) == 1 and out.count(None) == 1


def test_unmigrated_schema_is_reported():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            with pytest.raises(SchemaNotMigrated):
                SqlRepository(eng).find_user_by_email("a@example.test")
            with pytest.raises(SchemaNotMigrated):
                SqlRepository(eng).add_session(session_record())
        finally:
            eng.dispose()


def test_schema_without_tables_is_reported(engine):
    migrations.downgrade(owners_=identity_owners(), engine=engine)  # identity back to its schema only
    with pytest.raises(SchemaNotMigrated):
        SqlRepository(engine).get_user("u1")


def test_migration_round_trip(engine):
    repo = SqlRepository(engine)
    repo.add_user(user_record("u0", "inviter@example.test"))
    migrations.downgrade(owners_=identity_owners(), engine=engine)
    with engine.connect() as conn:
        tables = set(conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'identity'")).scalars())
    assert tables == {"alembic_version"}
    migrations.upgrade(owners_=identity_owners(), engine=engine)
    assert migrations.current(owners_=identity_owners(), engine=engine) == {"identity": "identity_0003"}
    assert repo.get_user("u0") is None
    repo.add_user(user_record("u0", "inviter@example.test"))
    assert repo.get_user("u0").user.email == "inviter@example.test"


def session_count(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM identity.sessions")).scalar_one()


def enrolled_with_challenge(engine, **hooks):
    """A repository holding an enrolled super admin with a code challenge; `hooks` go to SqlRepository."""
    repo = SqlRepository(engine, **hooks)
    repo.add_user(user_record("u0", "inviter@example.test"))
    repo.add_user(enrolled_record("u1"))
    assert repo.open_challenge(challenge_record(), now=NOW)
    return repo


def open_code(repo, step=100):
    return repo.open_code_session(sha("raw-challenge-token"), user_id="u1", step=step, now=NOW,
                                  session=session_record())


def test_concurrent_failures_lock_once(engine):
    repo = SqlRepository(engine)
    repo.add_user(user_record("u1"))
    lock_until = NOW + LOCK
    out = run_together(*[lambda: repo.record_failed_sign_in("u1", now=NOW, threshold=5, lock_until=lock_until)
                         for _ in range(10)])
    assert sorted(out) == ["already_locked"] * 5 + ["counted"] * 4 + ["locked_now"]
    rec = repo.get_user("u1")
    assert rec.failed_sign_ins == 0 and rec.locked_until == lock_until


def test_concurrent_code_sessions_once(engine):
    repo = enrolled_with_challenge(engine)
    out = run_together(lambda: open_code(repo), lambda: open_code(repo))
    assert sorted(out) == [False, True]
    assert session_count(engine) == 1


def test_code_sign_in_waits_for_reset(engine):
    holding, release = threading.Event(), threading.Event()

    def hold(operation):
        if operation == "reset_authenticator":
            holding.set()
            assert release.wait(30)

    resetter = enrolled_with_challenge(engine, after_lock=hold)
    plain = SqlRepository(engine)
    reset = threading.Thread(target=resetter.reset_authenticator, args=("u1",))
    reset.start()
    assert holding.wait(30)  # the reset holds the user row, uncommitted
    result: list = []
    sign_in = threading.Thread(target=lambda: result.append(open_code(plain)))
    sign_in.start()
    sign_in.join(timeout=1)
    assert sign_in.is_alive() and result == []  # blocked on the row lock
    release.set()
    reset.join(30)
    sign_in.join(30)
    assert result == [False]
    assert session_count(engine) == 0
    assert plain.get_challenge(sha("raw-challenge-token")) is None


def test_reset_waits_for_uncommitted_code_sign_in(engine):
    holding, release = threading.Event(), threading.Event()

    def hold(operation):
        if operation == "open_code_session":
            holding.set()
            assert release.wait(30)

    signer = enrolled_with_challenge(engine, after_lock=hold)
    plain = SqlRepository(engine)
    sign_in_result: list = []
    sign_in = threading.Thread(target=lambda: sign_in_result.append(open_code(signer)))
    sign_in.start()
    assert holding.wait(30)
    reset = threading.Thread(target=plain.reset_authenticator, args=("u1",))
    reset.start()
    reset.join(timeout=1)
    assert reset.is_alive()  # blocked on the row lock
    release.set()
    sign_in.join(30)
    reset.join(30)
    assert sign_in_result == [True]  # the sign-in committed first, then the reset deleted its session
    assert session_count(engine) == 0
    assert plain.get_user("u1").totp_enrolled_at is None


class HeldFailure:
    """A record_failed_sign_in that holds the user row, uncommitted, from its `after_lock` hook until released."""

    def __init__(self, engine, *, prior_failures: int):
        self.holding, self.release, self._armed = threading.Event(), threading.Event(), False

        def hold(operation):
            if self._armed and operation == "record_failed_sign_in":
                self.holding.set()
                assert self.release.wait(30)

        self.repo = SqlRepository(engine, after_lock=hold)
        self.repo.add_user(user_record("u1", roles=("super_admin",)))
        for _ in range(prior_failures):
            fail(self.repo)
        self.results: list = []
        self._armed = True
        self.thread = threading.Thread(target=lambda: self.results.append(fail(self.repo)))
        self.thread.start()
        assert self.holding.wait(30)

    def finish(self):
        self.release.set()
        self.thread.join(30)


def blocked_until_release(held: HeldFailure, call):
    """Run `call` in a thread, assert it blocks on the held row, release the holder, return call's result."""
    result: list = []
    waiter = threading.Thread(target=lambda: result.append(call()))
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive() and result == []  # blocked on the row lock
    held.finish()
    waiter.join(30)
    assert not waiter.is_alive()
    return result[0]


def test_challenge_waits_for_uncommitted_lock(engine):
    held = HeldFailure(engine, prior_failures=4)
    plain = SqlRepository(engine)
    opened = blocked_until_release(held, lambda: plain.open_challenge(challenge_record(), now=NOW))
    assert held.results == ["locked_now"]
    assert opened is False  # saw the committed lock
    assert plain.get_challenge(sha("raw-challenge-token")) is None


def test_password_session_waits_for_uncommitted_lock(engine):
    held = HeldFailure(engine, prior_failures=4)
    plain = SqlRepository(engine)
    opened = blocked_until_release(held, lambda: plain.open_password_session(session_record(), now=NOW))
    assert held.results == ["locked_now"]
    assert opened is False
    assert session_count(engine) == 0


def test_failed_sign_ins_waits_and_count_exactly(engine):
    held = HeldFailure(engine, prior_failures=0)
    plain = SqlRepository(engine)
    assert plain.get_user("u1").failed_sign_ins == 0  # the holder's increment is not visible yet
    outcome = blocked_until_release(held, lambda: fail(plain))
    assert held.results == ["counted"] and outcome == "counted"
    assert plain.get_user("u1").failed_sign_ins == 2


def test_lock_stops_password_session(engine):
    repo = SqlRepository(engine)
    repo.add_user(user_record("u1"))
    lock(repo)
    assert repo.open_password_session(session_record(), now=NOW) is False
    assert session_count(engine) == 0
    assert repo.open_password_session(session_record(), now=NOW + LOCK) is True


def test_lock_stops_challenge(engine):
    repo = SqlRepository(engine)
    repo.add_user(user_record("u1", roles=("super_admin",)))
    lock(repo)
    assert repo.open_challenge(challenge_record(), now=NOW) is False
    assert repo.get_challenge(sha("raw-challenge-token")) is None
    assert fail(repo) == "already_locked"


def test_migration_drops_super_admin_sessions(engine):
    owner = identity_owners()[0]
    migrations.downgrade(owners_=[owner], engine=engine)
    with engine.begin() as conn:
        command.upgrade(migrations._config(owner, conn), "identity_0002")
    assert migrations.current(owners_=[owner], engine=engine) == {"identity": "identity_0002"}
    with engine.begin() as conn:
        for uid, email, roles in (("s1", "root@example.test", '["super_admin"]'),
                                  ("b1", "biz@example.test", '["finance"]')):
            conn.execute(text(
                "INSERT INTO identity.users (id, email, display_name, roles, password_hash, created_at) "
                "VALUES (:i, :e, 'Test User', CAST(:r AS jsonb), 'x', now())"), {"i": uid, "e": email, "r": roles})
            conn.execute(text(
                "INSERT INTO identity.sessions (token_hash, user_id, created_at, expires_at) "
                "VALUES (:h, :i, now(), now() + interval '1 hour')"), {"h": "h-" + uid, "i": uid})
    migrations.upgrade(owners_=[owner], engine=engine)
    assert migrations.current(owners_=[owner], engine=engine) == {"identity": "identity_0003"}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT user_id FROM identity.sessions")).scalars().all() == ["b1"]
