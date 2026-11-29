"""Storage the identity service uses. Adapters: memory (unit tests) and SQL (production)."""
from datetime import datetime
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel

from modules.identity.contract import (
    ApiClient, ChallengeStep, Invitation, SignInEvent, SignInOutcome, User,
)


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
    totp_secret: str | None = None  # ciphertext only, never the clear key
    totp_enrolled_at: AwareDatetime | None = None
    totp_last_step: int | None = None
    failed_sign_ins: int = 0
    locked_until: AwareDatetime | None = None


class InvitationRecord(BaseModel):
    invitation: Invitation
    token_hash: str
    created_at: AwareDatetime


class SessionRecord(BaseModel):
    token_hash: str
    user_id: str
    created_at: AwareDatetime
    expires_at: AwareDatetime


class ChallengeRecord(BaseModel):
    token_hash: str
    user_id: str
    step: ChallengeStep
    totp_secret: str | None = None  # ciphertext of the key being enrolled (step "enrol")
    created_at: AwareDatetime
    expires_at: AwareDatetime


class SignInEventRecord(BaseModel):
    id: str
    at: AwareDatetime
    user_id: str | None
    outcome: SignInOutcome
    account_locked: bool = False


FailureResult = Literal["counted", "locked_now", "already_locked"]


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

    # Security writes. Each one is a single atomic operation under the per-user rule (SQL: one transaction that
    # starts with the user row FOR UPDATE; memory: the adapter lock) and re-checks its conditions inside it.

    def record_failed_sign_in(
        self, user_id: str, *, now: datetime, threshold: int, lock_until: datetime,
    ) -> FailureResult:
        """Locked (`locked_until > now`): change nothing, `already_locked`. Else count + 1; reaching `threshold`
        sets `locked_until = lock_until`, count 0, deletes the user's challenges, `locked_now`; else `counted`."""

    def open_password_session(self, session: SessionRecord, *, now: datetime) -> bool:
        """User active and not locked: insert the session, count 0, True. Otherwise change nothing, False."""

    def open_challenge(self, record: ChallengeRecord, *, now: datetime) -> bool:
        """User active and not locked: delete the user's other challenges, insert this one, True. Else False."""

    def get_challenge(self, token_hash: str) -> ChallengeRecord | None: ...

    def open_code_session(
        self, token_hash: str, *, user_id: str, step: int, now: datetime, session: SessionRecord,
    ) -> bool:
        """User active, not locked, enrolled, `totp_last_step` null or < step; challenge present, the user's, of
        step "code", `expires_at > now`. Then delete the challenge, set `totp_last_step`, count 0, insert the
        session, True. Otherwise change nothing, False."""

    def open_enrolment_session(
        self, token_hash: str, *, user_id: str, step: int, now: datetime, session: SessionRecord,
    ) -> bool:
        """As open_code_session with a challenge of step "enrol" and a user not yet enrolled; also copies the
        challenge's secret onto the user and sets `totp_enrolled_at = now`."""

    def reset_authenticator(self, user_id: str) -> None:
        """Clear the five authenticator and lockout fields; delete the user's sessions and challenges."""

    def add_sign_in_event(self, record: SignInEventRecord) -> None: ...

    def list_sign_in_events(self, *, user_id: str | None, limit: int) -> list[SignInEvent]:
        """Newest first, ties by ascending id; `email` from the user, None when the event has no user."""

    def add_api_key(self, record: ApiKeyRecord) -> None: ...

    def get_api_key(self, key_id: str) -> ApiKeyRecord | None: ...

    def revoke_api_key(self, key_id: str, *, now: datetime, by: str) -> ApiKeyRecord:
        """Raises UnknownApiKey for a never-issued id. Idempotent: an already revoked key is returned unchanged."""
