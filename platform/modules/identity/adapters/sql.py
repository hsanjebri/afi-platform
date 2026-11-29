"""PostgreSQL storage for identity (schema identity): users, invitations, sessions. Only hashes of tokens."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import psycopg.errors
from sqlalchemy import (
    JSON, Boolean, Column, DateTime, Engine, ForeignKey, Index, MetaData, String, Table, Text, delete, insert,
    select, text, true, update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError, ProgrammingError

from kernel.db import get_engine
from modules.identity.contract import SCHEMA, AccountConflict, Invitation, InvitationRejected, User
from modules.identity.repository import InvitationRecord, SessionRecord, UserRecord

metadata = MetaData(schema=SCHEMA)

_JSON = JSON().with_variant(JSONB(), "postgresql")

users = Table(
    "users", metadata,
    Column("id", String(32), primary_key=True),
    Column("email", String(254), nullable=False),
    Column("display_name", String(120), nullable=False),
    Column("roles", _JSON, nullable=False),
    Column("password_hash", Text, nullable=False),
    Column("active", Boolean, nullable=False, server_default=true()),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_identity_users_email", "email", unique=True),
)

invitations = Table(
    "invitations", metadata,
    Column("id", String(32), primary_key=True),
    Column("email", String(254), nullable=False),
    Column("roles", _JSON, nullable=False),
    Column("invited_by", String(32), ForeignKey(f"{SCHEMA}.users.id"), nullable=False),
    Column("token_hash", String(64), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("used_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_identity_invitations_token_hash", "token_hash", unique=True),
)

sessions = Table(
    "sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", String(32), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Index("ix_identity_sessions_user_id", "user_id"),
)

_EMAIL_INDEX = "ix_identity_users_email"
_TAKEN = "Un compte existe déjà pour cet e-mail."


class SchemaNotMigrated(RuntimeError):
    """The identity tables do not exist: the migrations were not run."""


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise SchemaNotMigrated(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade"
            ) from exc
        raise


def _email_taken(exc: IntegrityError) -> bool:
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == _EMAIL_INDEX


def _user_values(rec: UserRecord) -> dict:
    u = rec.user
    return {"id": u.id, "email": u.email, "display_name": u.display_name, "roles": list(u.roles),
            "password_hash": rec.password_hash, "active": u.active, "created_at": rec.created_at}


def _to_user_record(row) -> UserRecord:
    user = User(id=row.id, display_name=row.display_name, email=row.email, roles=list(row.roles),
                active=row.active)
    return UserRecord(user=user, password_hash=row.password_hash, created_at=row.created_at)


def _insert_user(conn, rec: UserRecord) -> None:
    try:
        with conn.begin_nested():
            conn.execute(insert(users), _user_values(rec))
    except IntegrityError as exc:
        if _email_taken(exc):
            raise AccountConflict(_TAKEN) from exc
        raise


def _super_admin_exists(conn) -> bool:
    return any("super_admin" in roles for roles in conn.execute(select(users.c.roles)).scalars())


class SqlRepository:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def get_user(self, user_id: str) -> UserRecord | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(users).where(users.c.id == user_id)).first()
            return _to_user_record(row) if row else None

    def find_user_by_email(self, email: str) -> UserRecord | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(users).where(users.c.email == email)).first()
            return _to_user_record(row) if row else None

    def add_user(self, record: UserRecord) -> None:
        with _migrated(), self.engine.begin() as conn:
            _insert_user(conn, record)

    def update_password_hash(self, user_id: str, password_hash: str) -> None:
        with _migrated(), self.engine.begin() as conn:
            conn.execute(update(users).where(users.c.id == user_id).values(password_hash=password_hash))

    def seed_super_admin(self, record: UserRecord) -> bool:
        with _migrated(), self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('identity.seed_super_admin'))"))
            if _super_admin_exists(conn):
                return False
            if conn.execute(select(users.c.id).where(users.c.email == record.user.email)).first():
                raise AccountConflict(_TAKEN)
            _insert_user(conn, record)
            return True

    def has_super_admin(self) -> bool:
        with _migrated(), self.engine.connect() as conn:
            return _super_admin_exists(conn)

    def add_invitation(self, record: InvitationRecord) -> None:
        inv = record.invitation
        with _migrated(), self.engine.begin() as conn:
            conn.execute(insert(invitations), {
                "id": inv.id, "email": inv.email, "roles": list(inv.roles), "invited_by": inv.invited_by,
                "token_hash": record.token_hash, "expires_at": inv.expires_at, "used_at": inv.used_at,
                "created_at": record.created_at})

    def redeem_invitation(
        self, token_hash: str, *, now: datetime, user_id: str, display_name: str, password_hash: str,
    ) -> User:
        with _migrated(), self.engine.begin() as conn:
            row = conn.execute(
                update(invitations)
                .where(invitations.c.token_hash == token_hash, invitations.c.used_at.is_(None),
                       invitations.c.expires_at > now)
                .values(used_at=now)
                .returning(invitations.c.email, invitations.c.roles)
            ).first()
            if row is None:
                raise InvitationRejected("Invitation invalide, utilisée ou expirée.")
            user = User(id=user_id, display_name=display_name, email=row.email, roles=list(row.roles))
            # a taken e-mail raises here and the transaction rolls back: the invitation stays unused
            _insert_user(conn, UserRecord(user=user, password_hash=password_hash, created_at=now))
            return user

    def add_session(self, record: SessionRecord) -> None:
        with _migrated(), self.engine.begin() as conn:
            conn.execute(insert(sessions), record.model_dump())

    def get_session(self, token_hash: str) -> SessionRecord | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(sessions).where(sessions.c.token_hash == token_hash)).first()
            return SessionRecord(**row._mapping) if row else None

    def delete_session(self, token_hash: str) -> None:
        with _migrated(), self.engine.begin() as conn:
            conn.execute(delete(sessions).where(sessions.c.token_hash == token_hash))

    def delete_expired_sessions(self, now: datetime) -> int:
        with _migrated(), self.engine.begin() as conn:
            return conn.execute(delete(sessions).where(sessions.c.expires_at <= now)).rowcount
