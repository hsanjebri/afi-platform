"""Storage the identity service uses. Adapters: memory (unit tests) and SQL (production)."""
from datetime import datetime
from typing import Protocol

from pydantic import AwareDatetime, BaseModel

from modules.identity.contract import Invitation, User


class UserRecord(BaseModel):
    user: User
    password_hash: str
    created_at: AwareDatetime


class InvitationRecord(BaseModel):
    invitation: Invitation
    token_hash: str
    created_at: AwareDatetime


class SessionRecord(BaseModel):
    token_hash: str
    user_id: str
    created_at: AwareDatetime
    expires_at: AwareDatetime


class Repository(Protocol):
    def get_user(self, user_id: str) -> UserRecord | None: ...

    def find_user_by_email(self, email: str) -> UserRecord | None: ...

    def add_user(self, record: UserRecord) -> None:
        """Raises AccountConflict when the e-mail is taken."""

    def update_password_hash(self, user_id: str, password_hash: str) -> None: ...

    def seed_super_admin(self, record: UserRecord) -> bool:
        """Atomic: False if any user holds super_admin; AccountConflict if the e-mail is held; else insert, True."""

    def has_super_admin(self) -> bool:
        """Read only: True if any user holds super_admin, by the same rule as seed_super_admin (whatever the e-mail or active flag)."""

    def add_invitation(self, record: InvitationRecord) -> None: ...

    def redeem_invitation(
        self, token_hash: str, *, now: datetime, user_id: str, display_name: str, password_hash: str,
    ) -> User:
        """One transaction: mark used only if unused and now < expires_at (else InvitationRejected), then insert
        the user with the invitation's e-mail and roles. A taken e-mail raises AccountConflict and leaves the
        invitation unused."""

    def add_session(self, record: SessionRecord) -> None: ...

    def get_session(self, token_hash: str) -> SessionRecord | None: ...

    def delete_session(self, token_hash: str) -> None: ...

    def delete_expired_sessions(self, now: datetime) -> int: ...
