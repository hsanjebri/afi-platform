"""dalila_widget on PostgreSQL: the module's own engine and the SQL key store (Core, bound parameters only).

Only the sha256 of a key is stored. The engine hides bound values and drops every log record below INFO.
"""
import logging
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.exc import IntegrityError

from kernel.config import get_settings
from modules.dalila_widget.models import KeyRefused, StoredKey

SCHEMA = "dalila_widget"
ENGINE_LOGGING_NAME = "dalila_widget"
ORIGIN_INDEX = "uq_site_key_origins_one_active"
POOL_SIZE = 5
MAX_OVERFLOW = 2
POOL_TIMEOUT_S = 30
CONNECT_TIMEOUT_S = 10

metadata = sa.MetaData(schema=SCHEMA)
_TS = sa.DateTime(timezone=True)

site_keys = sa.Table(
    "site_keys", metadata,
    sa.Column("key_id", sa.Text, primary_key=True),
    sa.Column("site", sa.Text, nullable=False),
    sa.Column("secret_sha256", sa.Text, nullable=False),
    sa.Column("rate_limit_per_minute", sa.Integer, nullable=False),
    sa.Column("legacy_origin_only", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("legacy_origin_rate_limit_per_minute", sa.Integer),
    sa.Column("issued_at", _TS, nullable=False),
    sa.Column("issued_by", sa.Text, nullable=False),
    sa.Column("revoked_at", _TS),
    sa.Column("revoked_by", sa.Text),
)

site_key_origins = sa.Table(
    "site_key_origins", metadata,
    sa.Column("key_id", sa.Text, sa.ForeignKey(f"{SCHEMA}.site_keys.key_id"), nullable=False),
    sa.Column("origin", sa.Text, nullable=False),
    sa.Column("position", sa.Integer, nullable=False),
    sa.Column("active", sa.Boolean, nullable=False),
    sa.PrimaryKeyConstraint("key_id", "origin", name="pk_site_key_origins"),
    sa.Index(ORIGIN_INDEX, "origin", unique=True, postgresql_where=sa.text("active")),
)


class _InfoAndAbove(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.INFO


def _quiet_engine_logger() -> None:
    engine_logger = logging.getLogger(f"sqlalchemy.engine.Engine.{ENGINE_LOGGING_NAME}")
    if not any(isinstance(f, _InfoAndAbove) for f in engine_logger.filters):
        engine_logger.addFilter(_InfoAndAbove())


def make_engine(url: str | None = None) -> Engine:
    """The module's own engine: no bound value or result row is ever logged."""
    _quiet_engine_logger()
    return create_engine(
        url or get_settings().database_url,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT_S,
        pool_pre_ping=True,
        hide_parameters=True,
        logging_name=ENGINE_LOGGING_NAME,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
    )


def _constraint(err: IntegrityError) -> str | None:
    return getattr(getattr(err.orig, "diag", None), "constraint_name", None)


def _load(conn: Connection, where, *, lock: bool = False) -> list[StoredKey]:
    query = sa.select(site_keys).where(where).order_by(site_keys.c.issued_at, site_keys.c.key_id)
    if lock:
        query = query.with_for_update()
    rows = conn.execute(query).mappings().all()
    if not rows:
        return []
    origins: dict[str, list[str]] = {}
    ids = [r["key_id"] for r in rows]
    for key_id, origin in conn.execute(
        sa.select(site_key_origins.c.key_id, site_key_origins.c.origin)
        .where(site_key_origins.c.key_id.in_(ids)).order_by(site_key_origins.c.position)
    ):
        origins.setdefault(key_id, []).append(origin)
    return [
        StoredKey(
            key_id=r["key_id"], site=r["site"], allowed_origins=origins.get(r["key_id"], []),
            rate_limit_per_minute=r["rate_limit_per_minute"], legacy_origin_only=r["legacy_origin_only"],
            legacy_origin_rate_limit_per_minute=r["legacy_origin_rate_limit_per_minute"],
            issued_at=r["issued_at"], issued_by=r["issued_by"], revoked_at=r["revoked_at"],
            revoked_by=r["revoked_by"], secret_sha256=r["secret_sha256"],
        )
        for r in rows
    ]


class SqlKeyStore:
    """Implements `KeyStore`. Every write is one transaction."""

    def __init__(self, engine: Engine):
        self._engine = engine

    def insert(self, record: StoredKey) -> None:
        try:
            with self._engine.begin() as conn:
                conn.execute(site_keys.insert().values(
                    key_id=record.key_id, site=record.site, secret_sha256=record.secret_sha256,
                    rate_limit_per_minute=record.rate_limit_per_minute,
                    legacy_origin_only=record.legacy_origin_only,
                    legacy_origin_rate_limit_per_minute=record.legacy_origin_rate_limit_per_minute,
                    issued_at=record.issued_at, issued_by=record.issued_by,
                    revoked_at=record.revoked_at, revoked_by=record.revoked_by,
                ))
                if record.allowed_origins:
                    conn.execute(site_key_origins.insert(), [
                        {"key_id": record.key_id, "origin": origin, "position": i,
                         "active": record.revoked_at is None}
                        for i, origin in enumerate(record.allowed_origins)
                    ])
        except IntegrityError as err:
            if _constraint(err) == ORIGIN_INDEX:
                raise KeyRefused("origin_taken") from None
            raise

    def get(self, key_id: str) -> StoredKey | None:
        with self._engine.connect() as conn:
            found = _load(conn, site_keys.c.key_id == key_id)
        return found[0] if found else None

    def revoke(self, key_id: str, at: datetime, by: str) -> StoredKey:
        with self._engine.begin() as conn:
            current = self._lock(conn, key_id)
            conn.execute(site_keys.update().where(site_keys.c.key_id == key_id).values(revoked_at=at, revoked_by=by))
            conn.execute(site_key_origins.update().where(site_key_origins.c.key_id == key_id).values(active=False))
            return current.model_copy(update={"revoked_at": at, "revoked_by": by})

    def list(self) -> list[StoredKey]:
        with self._engine.connect() as conn:
            return _load(conn, sa.true())

    def find_active_by_origin(self, origin: str) -> StoredKey | None:
        with self._engine.connect() as conn:
            key_id = conn.execute(
                sa.select(site_key_origins.c.key_id)
                .where(site_key_origins.c.origin == origin, site_key_origins.c.active)
            ).scalar_one_or_none()
            if key_id is None:
                return None
            found = _load(conn, site_keys.c.key_id == key_id)
        return found[0] if found else None

    def set_legacy_origin_only(self, key_id: str, enabled: bool, limit: int | None) -> StoredKey:
        with self._engine.begin() as conn:
            current = self._lock(conn, key_id)
            conn.execute(site_keys.update().where(site_keys.c.key_id == key_id).values(
                legacy_origin_only=enabled, legacy_origin_rate_limit_per_minute=limit))
            return current.model_copy(update={
                "legacy_origin_only": enabled, "legacy_origin_rate_limit_per_minute": limit})

    @staticmethod
    def _lock(conn: Connection, key_id: str) -> StoredKey:
        """The key row locked for the rest of the transaction; refuses an unknown or revoked key."""
        found = _load(conn, site_keys.c.key_id == key_id, lock=True)
        if not found:
            raise KeyRefused("unknown_key")
        if found[0].revoked_at is not None:
            raise KeyRefused("already_revoked")
        return found[0]
