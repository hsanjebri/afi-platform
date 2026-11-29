"""Storage the identity service uses. Adapters: memory (unit tests) and SQL (production)."""
from datetime import datetime
from typing import Protocol

from pydantic import AwareDatetime, BaseModel

from modules.identity.contract import ApiClient, Invitation, User


class ApiKeyRecord(BaseModel):
    """One integrator key as stored: the client, the policy and the SHA-256 of the secret only."""
    client: ApiClient
    secret_hash: str
    issued_by: str
    created_at: AwareDatetime
    revoked_at: AwareDatetime | None = None
    revoked_by: str | None = None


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

    def add_api_key(self, record: ApiKeyRecord) -> None: ...

    def get_api_key(self, key_id: str) -> ApiKeyRecord | None: ...

    def revoke_api_key(self, key_id: str, *, now: datetime, by: str) -> ApiKeyRecord:
        """Raises UnknownApiKey for a never-issued id. Idempotent: an already revoked key is returned unchanged."""
