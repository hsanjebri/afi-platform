"""In-memory identity store (unit tests). Same behaviour as the SQL store."""
import threading
from datetime import datetime

from modules.identity.contract import AccountConflict, InvitationRejected, User
from modules.identity.repository import InvitationRecord, SessionRecord, UserRecord


class MemoryRepository:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._users: dict[str, UserRecord] = {}
        self._invitations: dict[str, InvitationRecord] = {}  # by token hash
        self._sessions: dict[str, SessionRecord] = {}  # by token hash

    def _by_email(self, email: str) -> UserRecord | None:
        return next((r for r in self._users.values() if r.user.email == email), None)

    def _has_super_admin(self) -> bool:
        return any("super_admin" in r.user.roles for r in self._users.values())

    def get_user(self, user_id: str) -> UserRecord | None:
        with self._lock:
            return self._users.get(user_id)

    def find_user_by_email(self, email: str) -> UserRecord | None:
        with self._lock:
            return self._by_email(email)

    def add_user(self, record: UserRecord) -> None:
        with self._lock:
            if self._by_email(record.user.email) is not None:
                raise AccountConflict("Un compte existe déjà pour cet e-mail.")
            self._users[record.user.id] = record

    def update_password_hash(self, user_id: str, password_hash: str) -> None:
        with self._lock:
            rec = self._users.get(user_id)
            if rec is not None:
                self._users[user_id] = rec.model_copy(update={"password_hash": password_hash})

    def seed_super_admin(self, record: UserRecord) -> bool:
        with self._lock:
            if self._has_super_admin():
                return False
            if self._by_email(record.user.email) is not None:
                raise AccountConflict("Un compte existe déjà pour cet e-mail.")
            self._users[record.user.id] = record
            return True

    def has_super_admin(self) -> bool:
        with self._lock:
            return self._has_super_admin()

    def add_invitation(self, record: InvitationRecord) -> None:
        with self._lock:
            self._invitations[record.token_hash] = record

    def redeem_invitation(
        self, token_hash: str, *, now: datetime, user_id: str, display_name: str, password_hash: str,
    ) -> User:
        with self._lock:
            rec = self._invitations.get(token_hash)
            if rec is None or rec.invitation.used_at is not None or now >= rec.invitation.expires_at:
                raise InvitationRejected("Invitation invalide, utilisée ou expirée.")
            inv = rec.invitation
            if self._by_email(inv.email) is not None:
                raise AccountConflict("Un compte existe déjà pour cet e-mail.")
            user = User(id=user_id, display_name=display_name, email=inv.email, roles=list(inv.roles))
            self._users[user_id] = UserRecord(user=user, password_hash=password_hash, created_at=now)
            self._invitations[token_hash] = rec.model_copy(
                update={"invitation": inv.model_copy(update={"used_at": now})}
            )
            return user

    def add_session(self, record: SessionRecord) -> None:
        with self._lock:
            self._sessions[record.token_hash] = record

    def get_session(self, token_hash: str) -> SessionRecord | None:
        with self._lock:
            return self._sessions.get(token_hash)

    def delete_session(self, token_hash: str) -> None:
        with self._lock:
            self._sessions.pop(token_hash, None)

    def delete_expired_sessions(self, now: datetime) -> int:
        with self._lock:
            expired = [h for h, s in self._sessions.items() if s.expires_at <= now]
            for h in expired:
                del self._sessions[h]
            return len(expired)
