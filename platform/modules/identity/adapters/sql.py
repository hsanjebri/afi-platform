"""PostgreSQL storage for identity (schema identity): users, invitations, sessions. Only hashes of tokens."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

import psycopg.errors
from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, DateTime, Engine, ForeignKey, Index, Integer, MetaData, String, Table, Text,
    delete, false, insert, select, text, true, update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError, ProgrammingError

from kernel.db import get_engine
from modules.identity.contract import (
    SCHEMA, AccountConflict, ApiClient, IntegratorPolicy, Invitation, InvitationRejected, SignInEvent,
    UnknownApiKey, User,
)
from modules.identity.repository import (
    ApiKeyRecord, ChallengeRecord, FailureResult, InvitationRecord, SessionRecord, SignInEventRecord, UserRecord,
)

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
    Column("totp_secret", Text),
    Column("totp_enrolled_at", DateTime(timezone=True)),
    Column("totp_last_step", BigInteger),
    Column("failed_sign_ins", Integer, nullable=False, server_default="0"),
    Column("locked_until", DateTime(timezone=True)),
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

api_keys = Table(
    "api_keys", metadata,
    Column("id", String(12), primary_key=True),
    Column("name", String(120), nullable=False),
    Column("scopes", _JSON, nullable=False),
    Column("domains", _JSON, nullable=False),
    Column("allow_no_origin", Boolean, nullable=False, server_default=false()),
    Column("rate_per_minute", Integer, nullable=False),
    Column("secret_hash", String(64), nullable=False),
    Column("active", Boolean, nullable=False, server_default=true()),
    Column("issued_by", String(120), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    Column("revoked_by", String(120)),
)

sign_in_challenges = Table(
    "sign_in_challenges", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", String(32), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("step", String(8), nullable=False),
    Column("totp_secret", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Index("ix_identity_sign_in_challenges_user_id", "user_id"),
)

sign_in_events = Table(
    "sign_in_events", metadata,
    Column("id", String(32), primary_key=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("user_id", String(32), ForeignKey(f"{SCHEMA}.users.id")),
    Column("outcome", String(32), nullable=False),
    Column("account_locked", Boolean, nullable=False, server_default=false()),
    Index("ix_identity_sign_in_events_at", "at"),
    Index("ix_identity_sign_in_events_user_id", "user_id"),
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
            "password_hash": rec.password_hash, "active": u.active, "created_at": rec.created_at,
            "totp_secret": rec.totp_secret, "totp_enrolled_at": rec.totp_enrolled_at,
            "totp_last_step": rec.totp_last_step, "failed_sign_ins": rec.failed_sign_ins,
            "locked_until": rec.locked_until}


def _to_user_record(row) -> UserRecord:
    user = User(id=row.id, display_name=row.display_name, email=row.email, roles=list(row.roles),
                active=row.active)
    return UserRecord(
        user=user, password_hash=row.password_hash, created_at=row.created_at, totp_secret=row.totp_secret,
        totp_enrolled_at=row.totp_enrolled_at, totp_last_step=row.totp_last_step,
        failed_sign_ins=row.failed_sign_ins, locked_until=row.locked_until)


def _to_api_key_record(row) -> ApiKeyRecord:
    policy = IntegratorPolicy(domains=list(row.domains), allow_no_origin=row.allow_no_origin,
                              rate_per_minute=row.rate_per_minute, scopes=list(row.scopes))
    client = ApiClient(id=row.id, name=row.name, scopes=list(row.scopes), active=row.active, policy=policy)
    return ApiKeyRecord(client=client, secret_hash=row.secret_hash, issued_by=row.issued_by,
                        created_at=row.created_at, revoked_at=row.revoked_at, revoked_by=row.revoked_by)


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
    def __init__(self, engine: Engine | None = None, *, after_lock: Callable[[str], None] | None = None):
        self.engine = engine or get_engine()
        self._after_lock = after_lock  # test seam: called with the operation name once the user row is locked

    def _lock_user(self, conn, user_id: str, operation: str):
        """The user row, locked FOR UPDATE until the transaction ends; None when there is no such user."""
        row = conn.execute(select(users).where(users.c.id == user_id).with_for_update()).first()
        if row is not None and self._after_lock is not None:
            self._after_lock(operation)
        return row

    @staticmethod
    def _unlocked(row, now: datetime) -> bool:
        return row.active and not (row.locked_until is not None and row.locked_until > now)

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

    def record_failed_sign_in(
        self, user_id: str, *, now: datetime, threshold: int, lock_until: datetime,
    ) -> FailureResult:
        with _migrated(), self.engine.begin() as conn:
            row = self._lock_user(conn, user_id, "record_failed_sign_in")
            if row is None:
                return "counted"  # nothing to count on an unknown account
            if row.locked_until is not None and row.locked_until > now:
                return "already_locked"
            count = row.failed_sign_ins + 1
            if count >= threshold:
                conn.execute(update(users).where(users.c.id == user_id).values(
                    failed_sign_ins=0, locked_until=lock_until))
                conn.execute(delete(sign_in_challenges).where(sign_in_challenges.c.user_id == user_id))
                return "locked_now"
            conn.execute(update(users).where(users.c.id == user_id).values(failed_sign_ins=count))
            return "counted"

    def open_password_session(self, session: SessionRecord, *, now: datetime) -> bool:
        with _migrated(), self.engine.begin() as conn:
            row = self._lock_user(conn, session.user_id, "open_password_session")
            if row is None or not self._unlocked(row, now):
                return False
            conn.execute(update(users).where(users.c.id == session.user_id).values(failed_sign_ins=0))
            conn.execute(insert(sessions), session.model_dump())
            return True

    def open_challenge(self, record: ChallengeRecord, *, now: datetime) -> bool:
        with _migrated(), self.engine.begin() as conn:
            row = self._lock_user(conn, record.user_id, "open_challenge")
            if row is None or not self._unlocked(row, now):
                return False
            conn.execute(delete(sign_in_challenges).where(sign_in_challenges.c.user_id == record.user_id))
            conn.execute(insert(sign_in_challenges), record.model_dump())
            return True

    def get_challenge(self, token_hash: str) -> ChallengeRecord | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(
                select(sign_in_challenges).where(sign_in_challenges.c.token_hash == token_hash)).first()
            return ChallengeRecord(**row._mapping) if row else None

    def _open_step_session(
        self, operation: str, token_hash: str, user_id: str, step: int, now: datetime, session: SessionRecord,
        kind: str, enrolling: bool,
    ) -> bool:
        if session.user_id != user_id:
            return False
        with _migrated(), self.engine.begin() as conn:
            row = self._lock_user(conn, user_id, operation)
            if row is None or not self._unlocked(row, now):
                return False
            chal = conn.execute(
                select(sign_in_challenges).where(sign_in_challenges.c.token_hash == token_hash)).first()
            if chal is None or chal.user_id != user_id or chal.step != kind or chal.expires_at <= now:
                return False
            if (row.totp_enrolled_at is not None) == enrolling:
                return False
            if row.totp_last_step is not None and row.totp_last_step >= step:
                return False
            values: dict = {"totp_last_step": step, "failed_sign_ins": 0}
            if enrolling:
                values.update(totp_secret=chal.totp_secret, totp_enrolled_at=now)
            conn.execute(delete(sign_in_challenges).where(sign_in_challenges.c.token_hash == token_hash))
            conn.execute(update(users).where(users.c.id == user_id).values(**values))
            conn.execute(insert(sessions), session.model_dump())
            return True

    def open_code_session(
        self, token_hash: str, *, user_id: str, step: int, now: datetime, session: SessionRecord,
    ) -> bool:
        return self._open_step_session(
            "open_code_session", token_hash, user_id, step, now, session, "code", enrolling=False)

    def open_enrolment_session(
        self, token_hash: str, *, user_id: str, step: int, now: datetime, session: SessionRecord,
    ) -> bool:
        return self._open_step_session(
            "open_enrolment_session", token_hash, user_id, step, now, session, "enrol", enrolling=True)

    def reset_authenticator(self, user_id: str) -> None:
        with _migrated(), self.engine.begin() as conn:
            if self._lock_user(conn, user_id, "reset_authenticator") is None:
                return
            conn.execute(update(users).where(users.c.id == user_id).values(
                totp_secret=None, totp_enrolled_at=None, totp_last_step=None, failed_sign_ins=0,
                locked_until=None))
            conn.execute(delete(sessions).where(sessions.c.user_id == user_id))
            conn.execute(delete(sign_in_challenges).where(sign_in_challenges.c.user_id == user_id))

    def add_sign_in_event(self, record: SignInEventRecord) -> None:
        with _migrated(), self.engine.begin() as conn:
            conn.execute(insert(sign_in_events), record.model_dump())

    def list_sign_in_events(self, *, user_id: str | None, limit: int) -> list[SignInEvent]:
        query = (select(sign_in_events, users.c.email)
                 .select_from(sign_in_events.outerjoin(users, users.c.id == sign_in_events.c.user_id))
                 .order_by(sign_in_events.c.at.desc(), sign_in_events.c.id.asc()).limit(limit))
        if user_id is not None:
            query = query.where(sign_in_events.c.user_id == user_id)
        with _migrated(), self.engine.connect() as conn:
            return [SignInEvent(**row._mapping) for row in conn.execute(query)]

    # integrator API keys

    def add_api_key(self, record: ApiKeyRecord) -> None:
        policy = record.client.policy
        if policy is None:
            raise ValueError("an API key is stored with its policy")
        client = record.client
        with _migrated(), self.engine.begin() as conn:
            conn.execute(insert(api_keys), {
                "id": client.id, "name": client.name, "scopes": list(client.scopes),
                "domains": list(policy.domains), "allow_no_origin": policy.allow_no_origin,
                "rate_per_minute": policy.rate_per_minute, "secret_hash": record.secret_hash,
                "active": client.active, "issued_by": record.issued_by, "created_at": record.created_at,
                "revoked_at": record.revoked_at, "revoked_by": record.revoked_by,
            })

    def get_api_key(self, key_id: str) -> ApiKeyRecord | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(api_keys).where(api_keys.c.id == key_id)).first()
            return _to_api_key_record(row) if row else None

    def revoke_api_key(self, key_id: str, *, now: datetime, by: str) -> ApiKeyRecord:
        with _migrated(), self.engine.begin() as conn:
            row = conn.execute(
                update(api_keys)
                .where(api_keys.c.id == key_id, api_keys.c.revoked_at.is_(None))
                .values(revoked_at=now, revoked_by=by)
                .returning(api_keys)
            ).first()
            if row is None:
                row = conn.execute(select(api_keys).where(api_keys.c.id == key_id)).first()
            if row is None:
                raise UnknownApiKey("Clé d'intégrateur inconnue.")
            return _to_api_key_record(row)
