"""Test support for integration tests that need a throwaway PostgreSQL database.

The temporary database is the only database a destructive test may touch. Every guard below exists so
that a test can never reach the configured database, which holds recorded lifecycle events that cannot
be re-imported.

The guard works by identity, never by name pattern. `temporary_database` creates a database with a
fresh random name using a plain CREATE DATABASE and records that exact name in an in-process registry
only after the creation succeeded. A destructive operation is allowed only when `SELECT
current_database()` on the actual connection returns a registered name. The effective database of a URL
is learned by connecting and reading `current_database()`, never from the URL's parsed path, because
query parameters such as `?dbname=` override the path.
"""
import os
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.pool import NullPool

import redis
from kernel.config import get_settings
from kernel.db import get_engine

_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_KEPT_QUERY = ("sslmode", "sslrootcert", "sslcert", "sslkey", "connect_timeout", "application_name")

_CREATED: set[str] = set()  # exact names of databases this process created
_LOCK = threading.Lock()


class NotATemporaryDatabase(RuntimeError):
    """A destructive operation was about to reach a database this process did not create."""


def registered() -> frozenset[str]:
    with _LOCK:
        return frozenset(_CREATED)


def _is_registered(name: str) -> bool:
    with _LOCK:
        return name in _CREATED


def effective_database_name(url: str) -> str:
    """The database a URL really reaches (read-only). The URL's parsed path is never used for this."""
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            return conn.execute(text("SELECT current_database()")).scalar_one()
    finally:
        engine.dispose()


def temporary_url(base_url: str, name: str) -> str:
    """Rebuild `base_url` pointing at `name`, keeping only allow-listed query parameters.

    Convenience, not the safety: the registry check on the connection is.
    """
    base = make_url(base_url)
    kept = {k: v for k, v in base.query.items() if k in _KEPT_QUERY}
    url = URL.create(
        base.drivername, username=base.username, password=base.password,
        host=base.host, port=base.port, database=name, query=kept,
    )
    return url.render_as_string(hide_password=False)


def create_database(admin_engine: Engine, name: str) -> None:
    """Plain CREATE DATABASE (never IF NOT EXISTS, never a reuse); registers `name` only on success."""
    if not _NAME.match(name):
        raise ValueError(f"invalid database name: {name!r}")
    with admin_engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT").execute(text(f'CREATE DATABASE "{name}"'))
    with _LOCK:
        _CREATED.add(name)


def _current_database(connection) -> str:
    return connection.execute(text("SELECT current_database()")).scalar_one()


def require_temporary(connection) -> str:
    """Return the connection's database name if this process created it, else raise."""
    name = _current_database(connection)
    if not _is_registered(name):
        raise NotATemporaryDatabase(f"refusing to touch database {name!r}: not created by this process")
    return name


def _attach_guard(engine: Engine) -> Engine:
    """Check every new connection of `engine` against the registry before it is handed out."""

    @event.listens_for(engine, "connect")
    def _check(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SELECT current_database()")
            name = cursor.fetchone()[0]
        finally:
            cursor.close()
        if not _is_registered(name):
            dbapi_connection.close()
            raise NotATemporaryDatabase(
                f"refusing to connect to database {name!r}: not created by this process"
            )
        dbapi_connection.rollback()

    return engine


def guarded_engine(url: str) -> Engine:
    """Engine whose every new connection is checked against the registry before it is handed out."""
    return _attach_guard(create_engine(url, poolclass=NullPool))


@contextmanager
def configured_database(url: str) -> Iterator[None]:
    """Point the configured settings and engine at `url`, which must be a database this process created.

    The identity is read by connecting (`effective_database_name`), so a reachable server is needed.
    The engine `get_engine()` builds carries the same guard as `guarded_engine`. Everything is restored on exit.
    """
    name = effective_database_name(url)
    if not _is_registered(name):
        raise NotATemporaryDatabase(f"refusing to configure database {name!r}: not created by this process")
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    get_settings.cache_clear()
    get_engine.cache_clear()
    try:
        _attach_guard(get_engine())
        yield
    finally:
        try:
            get_engine().dispose()
        finally:
            if previous is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous
            get_settings.cache_clear()
            get_engine.cache_clear()


def _admin_engine(base_url: str) -> Engine:
    return create_engine(base_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")


def _fresh_name() -> str:
    return f"afi_test_{uuid.uuid4().hex}"  # the prefix is for people reading \l; the guard ignores it


@contextmanager
def temporary_database(base_url: str | None = None) -> Iterator[str]:
    """Create an empty, registered database, yield its URL, drop it afterwards."""
    base_url = base_url or get_settings().database_url
    name = _fresh_name()
    admin = _admin_engine(base_url)
    try:
        create_database(admin, name)
        yield temporary_url(base_url, name)
    finally:
        try:
            if _is_registered(name):
                with admin.connect() as conn:
                    conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
                with _LOCK:
                    _CREATED.discard(name)
        finally:
            admin.dispose()


@contextmanager
def unregistered_database(base_url: str | None = None) -> Iterator[str]:
    """For refusal tests only: a throwaway database this module does NOT register.

    Stands in for "a database we must not touch" without pointing anything at the configured one.
    """
    base_url = base_url or get_settings().database_url
    name = _fresh_name()
    admin = _admin_engine(base_url)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
        try:
            yield temporary_url(base_url, name)
        finally:
            with admin.connect() as conn:
                conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


def redis_available(url: str | None = None, timeout: float = 0.5) -> bool:
    """True when a PING to Redis succeeds within `timeout` seconds; False on any failure."""
    client = None
    try:
        client = redis.Redis.from_url(
            url or get_settings().redis_url, socket_connect_timeout=timeout, socket_timeout=timeout
        )
        return bool(client.ping())
    except Exception:
        return False
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


@contextmanager
def temporary_stream(url: str | None = None) -> Iterator[str]:
    """Yield a unique stream key; on exit delete exactly that key, its dead-letter key and its failure hash."""
    name = f"afi_test:events:{uuid.uuid4().hex}"
    try:
        yield name
    finally:
        client = redis.Redis.from_url(
            url or get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2
        )
        try:
            client.delete(name, f"{name}:dead", f"{name}:failures")
        except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError):
            pass  # Redis unreachable: the body could not have created the keys either
        finally:
            client.close()
