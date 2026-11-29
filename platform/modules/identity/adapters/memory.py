"""In-memory identity store (unit tests). Same behaviour as the SQL store."""
import threading
from datetime import datetime

from modules.identity.contract import AccountConflict, InvitationRejected, SignInEvent, UnknownApiKey, User
from modules.identity.repository import (
    ApiKeyRecord, ChallengeRecord, FailureResult, InvitationRecord, SessionRecord, SignInEventRecord, UserRecord,
)


class MemoryRepository:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._users: dict[str, UserRecord] = {}
        self._invitations: dict[str, InvitationRecord] = {}  # by token hash
        self._sessions: dict[str, SessionRecord] = {}  # by token hash
        self._api_keys: dict[str, ApiKeyRecord] = {}  # by key id
        self._challenges: dict[str, ChallengeRecord] = {}  # by token hash
        self._events: list[SignInEventRecord] = []

    def _open_user(self, user_id: str, now: datetime) -> UserRecord | None:
        """The user if active and not locked at `now`. Caller holds the lock."""
        rec = self._users.get(user_id)
        if rec is None or not rec.user.active:
            return None
        if rec.locked_until is not None and rec.locked_until > now:
            return None
        return rec

    def _drop_challenges(self, user_id: str) -> None:
        for h in [h for h, c in self._challenges.items() if c.user_id == user_id]:
            del self._challenges[h]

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

    def record_failed_sign_in(
        self, user_id: str, *, now: datetime, threshold: int, lock_until: datetime,
    ) -> FailureResult:
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None:
                return "counted"  # nothing to count on an unknown account
            if rec.locked_until is not None and rec.locked_until > now:
                return "already_locked"
            count = rec.failed_sign_ins + 1
            if count >= threshold:
                self._users[user_id] = rec.model_copy(update={"failed_sign_ins": 0, "locked_until": lock_until})
                self._drop_challenges(user_id)
                return "locked_now"
            self._users[user_id] = rec.model_copy(update={"failed_sign_ins": count})
            return "counted"

    def open_password_session(self, session: SessionRecord, *, now: datetime) -> bool:
        with self._lock:
            rec = self._open_user(session.user_id, now)
            if rec is None:
                return False
            self._users[rec.user.id] = rec.model_copy(update={"failed_sign_ins": 0})
            self._sessions[session.token_hash] = session
            return True

    def open_challenge(self, record: ChallengeRecord, *, now: datetime) -> bool:
        with self._lock:
            if self._open_user(record.user_id, now) is None:
                return False
            self._drop_challenges(record.user_id)
            self._challenges[record.token_hash] = record
            return True

    def get_challenge(self, token_hash: str) -> ChallengeRecord | None:
        with self._lock:
            return self._challenges.get(token_hash)

    def _open_step_session(
        self, token_hash: str, user_id: str, step: int, now: datetime, session: SessionRecord,
        kind: str, enrolling: bool,
    ) -> bool:
        rec = self._open_user(user_id, now)
        chal = self._challenges.get(token_hash)
        if rec is None or chal is None or session.user_id != user_id:
            return False
        if chal.user_id != user_id or chal.step != kind or chal.expires_at <= now:
            return False
        if (rec.totp_enrolled_at is not None) == enrolling:
            return False
        if rec.totp_last_step is not None and rec.totp_last_step >= step:
            return False
        update: dict = {"totp_last_step": step, "failed_sign_ins": 0}
        if enrolling:
            update.update(totp_secret=chal.totp_secret, totp_enrolled_at=now)
        del self._challenges[token_hash]
        self._users[user_id] = rec.model_copy(update=update)
        self._sessions[session.token_hash] = session
        return True

    def open_code_session(
        self, token_hash: str, *, user_id: str, step: int, now: datetime, session: SessionRecord,
    ) -> bool:
        with self._lock:
            return self._open_step_session(token_hash, user_id, step, now, session, "code", enrolling=False)

    def open_enrolment_session(
        self, token_hash: str, *, user_id: str, step: int, now: datetime, session: SessionRecord,
    ) -> bool:
        with self._lock:
            return self._open_step_session(token_hash, user_id, step, now, session, "enrol", enrolling=True)

    def reset_authenticator(self, user_id: str) -> None:
        with self._lock:
            rec = self._users.get(user_id)
            if rec is None:
                return
            self._users[user_id] = rec.model_copy(update={
                "totp_secret": None, "totp_enrolled_at": None, "totp_last_step": None,
                "failed_sign_ins": 0, "locked_until": None,
            })
            for h in [h for h, s in self._sessions.items() if s.user_id == user_id]:
                del self._sessions[h]
            self._drop_challenges(user_id)

    def add_sign_in_event(self, record: SignInEventRecord) -> None:
        with self._lock:
            self._events.append(record)

    def list_sign_in_events(self, *, user_id: str | None, limit: int) -> list[SignInEvent]:
        with self._lock:
            rows = [e for e in self._events if user_id is None or e.user_id == user_id]
            rows.sort(key=lambda e: e.id)
            rows.sort(key=lambda e: e.at, reverse=True)
            out = []
            for e in rows[:limit]:
                owner = self._users.get(e.user_id) if e.user_id is not None else None
                out.append(SignInEvent(
                    id=e.id, at=e.at, user_id=e.user_id, email=owner.user.email if owner else None,
                    outcome=e.outcome, account_locked=e.account_locked,
                ))
            return out

    # integrator API keys

    def add_api_key(self, record: ApiKeyRecord) -> None:
        with self._lock:
            self._api_keys[record.client.id] = record

    def get_api_key(self, key_id: str) -> ApiKeyRecord | None:
        with self._lock:
            return self._api_keys.get(key_id)

    def revoke_api_key(self, key_id: str, *, now: datetime, by: str) -> ApiKeyRecord:
        with self._lock:
            rec = self._api_keys.get(key_id)
            if rec is None:
                raise UnknownApiKey("Clé d'intégrateur inconnue.")
            if rec.revoked_at is not None:
                return rec
            revoked = rec.model_copy(update={"revoked_at": now, "revoked_by": by})
            self._api_keys[key_id] = revoked
            return revoked
