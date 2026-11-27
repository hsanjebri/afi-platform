import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.pool import NullPool

from kernel.config import get_settings
from kernel.db import db_available
from kernel.testing import (
    NotATemporaryDatabase,
    create_database,
    effective_database_name,
    guarded_engine,
    registered,
    require_temporary,
    temporary_database,
    temporary_url,
    unregistered_database,
)

BASE = "postgresql+psycopg://u:p@dbhost:5432/afi"
DROPPED = ("dbname", "database", "host", "hostaddr", "port", "service", "servicefile", "options",
           "target_session_attrs")


@pytest.mark.parametrize("query", [
    "dbname=afi", "database=afi", "host=elsewhere", "hostaddr=10.0.0.1", "port=1", "service=prod",
    "options=-csearch_path%3Dx", "sslmode=require&dbname=afi&host=elsewhere&options=-cx",
])
def test_temporary_url_cannot_be_redirected(query):
    result = make_url(temporary_url(f"{BASE}?{query}", "afi_test_x"))
    assert result.database == "afi_test_x"
    assert not set(DROPPED) & set(result.query)
    assert (result.host, result.port, result.username, result.password) == ("dbhost", 5432, "u", "p")
    assert result.query.get("sslmode") == ("require" if "sslmode" in query else None)


def _skip_without_db():
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")


def _with_query(url: str, **query) -> str:
    return make_url(url).update_query_dict(query).render_as_string(hide_password=False)


def _raw(url: str):
    return create_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT")


@pytest.mark.integration
def test_dbname_query_parameter_does_not_redirect():
    _skip_without_db()
    configured = get_settings().database_url
    with unregistered_database() as other_url:
        other = effective_database_name(other_url)
        base = _with_query(configured, dbname=other)
        assert effective_database_name(base) == other  # the override is real
        with temporary_database(base) as url:
            effective = effective_database_name(url)
            assert effective in registered()
            assert effective != other
            assert effective != effective_database_name(configured)


@pytest.mark.integration
def test_guard_refuses_unregistered_database_with_the_old_prefix():
    _skip_without_db()
    with unregistered_database() as url:
        name = effective_database_name(url)
        assert name.startswith("afi_test_")
        with pytest.raises(NotATemporaryDatabase):
            guarded_engine(url).connect()
        engine = _raw(url)
        try:
            with engine.connect() as conn, pytest.raises(NotATemporaryDatabase):
                require_temporary(conn)
        finally:
            engine.dispose()


@pytest.mark.integration
def test_guard_reads_the_effective_name():
    _skip_without_db()
    with temporary_database() as t_url, unregistered_database() as u_url:
        u = effective_database_name(u_url)
        tricky = _with_query(t_url, dbname=u)  # path names t, ?dbname= names u
        assert effective_database_name(tricky) == u
        with pytest.raises(NotATemporaryDatabase):
            guarded_engine(tricky).connect()


@pytest.mark.integration
def test_guarded_destructive_calls_leave_an_unregistered_database_unchanged():
    _skip_without_db()
    with unregistered_database() as url:
        raw = _raw(url)
        try:
            with raw.connect() as conn:
                conn.execute(text("CREATE TABLE keep (id int)"))
                conn.execute(text("INSERT INTO keep VALUES (1)"))
            guarded = guarded_engine(url)
            for sql in ("DROP TABLE keep", "DELETE FROM keep"):
                with pytest.raises(NotATemporaryDatabase):
                    with guarded.begin() as conn:
                        conn.execute(text(sql))
            with raw.connect() as conn:
                assert conn.execute(text("SELECT count(*) FROM keep")).scalar_one() == 1
        finally:
            raw.dispose()


@pytest.mark.integration
def test_second_create_of_the_same_name_fails():
    _skip_without_db()
    admin = _raw(get_settings().database_url)
    try:
        with temporary_database() as url:
            name = effective_database_name(url)
            before = registered()
            with pytest.raises(ProgrammingError):
                create_database(admin, name)
            assert registered() == before
        with unregistered_database() as u_url:
            u = effective_database_name(u_url)
            with pytest.raises(ProgrammingError):
                create_database(admin, u)
            assert u not in registered()
    finally:
        admin.dispose()


@pytest.mark.integration
def test_guarded_engine_accepts_a_registered_database():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            with engine.connect() as conn:
                assert require_temporary(conn) in registered()
        finally:
            engine.dispose()


@pytest.mark.integration
def test_temporary_database_is_empty_and_dropped():
    _skip_without_db()
    with temporary_database() as url:
        name = effective_database_name(url)
        assert name in registered()
        engine = _raw(url)
        try:
            with engine.connect() as conn:
                rows = conn.execute(text(
                    "SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema')")).all()
            assert rows == []
        finally:
            engine.dispose()
    assert name not in registered()
    _assert_gone(name)


@pytest.mark.integration
def test_temporary_database_dropped_on_error():
    _skip_without_db()
    seen = {}
    with pytest.raises(ValueError, match="boom"):
        with temporary_database() as url:
            seen["name"] = effective_database_name(url)
            raise ValueError("boom")
    assert seen["name"] not in registered()
    _assert_gone(seen["name"])


def _assert_gone(name: str) -> None:
    admin = _raw(get_settings().database_url)
    try:
        with admin.connect() as conn:
            assert conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"),
                                {"n": name}).first() is None
    finally:
        admin.dispose()
