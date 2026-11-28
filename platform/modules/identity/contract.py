"""identity: invite-only staff accounts, sessions and roles. API keys for integrators are still planned.

Staff accounts are created by invitation only. Integrators authenticate with API keys and have no
account and no role. The super admin manages accounts only and sees no business data.
"""
from datetime import datetime
from typing import Literal, get_args

from fastapi import Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from kernel.health import ModuleHealth

SCHEMA = 'identity'  # PostgreSQL schema owned by this module
PLANNED = ["authenticate_api_key"]

MIN_PASSWORD_LENGTH = 12  # inclusive, counted in characters
MAX_PASSWORD_LENGTH = 256  # inclusive
MAX_EMAIL_LENGTH = 254
MAX_DISPLAY_NAME_LENGTH = 120
SESSION_COOKIE = "afi_session"


# "director_general" and "procurement_officer" are used as strings by the alert audiences in proc_contracts.
Role = Literal[
    "super_admin", "dalila_admin", "afi_agent", "procurement_officer", "committee_secretariat",
    "evaluation_member", "technical", "finance", "director_general", "legal_admin",
]
ROLES: tuple[Role, ...] = get_args(Role)
BUSINESS_ROLES: frozenset[Role] = frozenset(ROLES) - {"super_admin"}


def _check_roles(roles: list[Role]) -> list[Role]:
    if len(set(roles)) != len(roles):
        raise ValueError("duplicate roles")
    if "super_admin" in roles and len(roles) > 1:
        raise ValueError("super_admin cannot be combined with another role")
    return roles


class User(BaseModel):
    id: str
    display_name: str
    email: str
    roles: list[Role] = Field(min_length=1)
    active: bool = True

    @field_validator("roles")
    @classmethod
    def _roles_rules(cls, roles: list[Role]) -> list[Role]:
        return _check_roles(roles)


class Invitation(BaseModel):
    id: str
    email: str
    roles: list[Role] = Field(min_length=1)
    invited_by: str
    expires_at: AwareDatetime
    used_at: AwareDatetime | None = None

    @field_validator("roles")
    @classmethod
    def _roles_rules(cls, roles: list[Role]) -> list[Role]:
        return _check_roles(roles)


class ApiClient(BaseModel):
    id: str
    name: str
    scopes: list[str] = []
    active: bool = True


class IdentityError(Exception):
    """Base of the identity errors. Messages are French and never contain a secret."""


class NotAuthenticated(IdentityError):
    """Bad credentials, unknown, expired or revoked session, inactive user."""


class NotAllowed(IdentityError):
    """Authenticated, but the role does not permit the action."""


class InvitationRejected(IdentityError):
    """Unknown, used or expired invitation token."""


class InvalidInput(IdentityError):
    """E-mail, display name, roles or password policy."""


class AccountConflict(IdentityError):
    """The e-mail already has an account."""


class SeedRefused(IdentityError):
    """Bad super-admin configuration at startup."""


class SessionGrant(BaseModel):
    token: str
    user: User
    expires_at: AwareDatetime


class IssuedInvitation(BaseModel):
    invitation: Invitation
    token: str
    link: str


SeedOutcome = Literal["created", "exists", "not_configured"]


def login(email: str, password: str, *, now: datetime | None = None) -> SessionGrant:
    """Check the credentials and open a session."""
    from modules.identity import service
    return service.login(email, password, now=now)


def authenticate(token: str, *, now: datetime | None = None) -> User:
    """Resolve a session token to a user; raises NotAuthenticated."""
    from modules.identity import service
    return service.authenticate(token, now=now)


def logout(token: str) -> None:
    """Close a session. Idempotent: an unknown token is not an error."""
    from modules.identity import service
    return service.logout(token)


def authenticate_api_key(key: str) -> ApiClient:
    """Resolve an integrator API key to its client."""
    from modules.identity import service
    return service.authenticate_api_key(key)


def get_user(user_id: str) -> User | None:
    """Look up a user."""
    from modules.identity import service
    return service.get_user(user_id)


def has_role(user: User, role: Role) -> bool:
    """Role check used by every protected action: active and holding the role."""
    from modules.identity import service
    return service.has_role(user, role)


def has_any_role(user: User, roles: frozenset[Role]) -> bool:
    """True when the user is active and holds at least one of the roles."""
    from modules.identity import service
    return service.has_any_role(user, roles)


def invite(email: str, roles: list[Role], invited_by: str, *, now: datetime | None = None) -> IssuedInvitation:
    """Create an invitation; accounts exist only through invitations."""
    from modules.identity import service
    return service.invite(email, roles, invited_by, now=now)


def accept_invitation(token: str, display_name: str, password: str, *, now: datetime | None = None) -> User:
    """Turn a valid invitation into a staff account."""
    from modules.identity import service
    return service.accept_invitation(token, display_name, password, now=now)


def ensure_super_admin(*, now: datetime | None = None) -> SeedOutcome:
    """First launch: create the super admin from the settings when none exists."""
    from modules.identity import service
    return service.ensure_super_admin(now=now)


def current_user(request: Request) -> User:
    """FastAPI dependency for other modules' routers: the signed-in user, or 401."""
    from modules.identity.adapters.http import require_user
    return require_user(request)


class SessionRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    ref: str = Field(pattern=r"^[0-9a-f]{64}$")
    key_fp: str = Field(pattern=r"^[0-9a-f]{8}$")


class SessionRefKeyMissing(RuntimeError):
    """SESSION_REF_KEY is missing or too short: no session reference can be issued."""


VISITOR_REF_DOMAIN = "dalila:"  # domain separation: a visitor reference never equals a signed-in one


def visitor_session_ref(conversation_id: str) -> SessionRef:
    """HMAC-SHA256(SESSION_REF_KEY, "dalila:" + conversation_id) with the key fingerprint, for an anonymous visitor.

    Raises ValueError for an id that is not 32 lowercase hexadecimal characters, SessionRefKeyMissing without a key.
    """
    from modules.identity import session_refs
    return session_refs.visitor_session_ref(conversation_id)


def session_ref(request: Request) -> SessionRef | None:
    """A keyed reference to the signed-in session for analytics; never the cookie token nor the stored session key.

    None when nobody is signed in. Raises SessionRefKeyMissing when someone is signed in and the key is unusable.
    """
    from modules.identity.adapters.http import session_ref as _session_ref
    return _session_ref(request)


def health() -> ModuleHealth:
    """Configuration only: no database probe, so /health does not degrade without Postgres."""
    from modules.identity.settings import get_identity_settings
    return ModuleHealth(
        module=__name__.split('.')[1], status="ok", db_schema=SCHEMA,
        details={"super_admin_configured": get_identity_settings().superadmin_configured, "planned": PLANNED},
    )
