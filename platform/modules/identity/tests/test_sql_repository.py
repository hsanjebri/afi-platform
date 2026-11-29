"""Identity on PostgreSQL: the shared repository behaviour, concurrency and migrations, on a temporary database."""
import threading

import pytest
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.identity.adapters.sql import SchemaNotMigrated, SqlRepository
from modules.identity.contract import AccountConflict, InvitationRejected
from modules.identity.tests.repository_contract import (
    RepositoryContract, api_key_record, invitation_record, redeem, session_record, sha, user_record,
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
