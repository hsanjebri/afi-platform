"""identity: invite-only staff accounts, sessions, roles and integrator API keys.

Staff accounts are created by invitation only. Integrators authenticate with an API key carrying its own
domain, scope and rate policy, and have no account and no role. The super admin manages accounts only and
sees no business data. Keys are issued by CLI only, never by a route.

The super admin signs in in two steps: the password gives a challenge, never a session, and a 6-digit
authenticator code (or the enrolment of the authenticator) gives the session. Every account is locked for
a while after MAX_FAILED_SIGN_INS consecutive failures, wrong passwords and wrong codes alike. Each
sign-in attempt leaves one event in a sign-in log that only the super admin can read; it never holds
what was typed.
"""
import re
from datetime import datetime
from typing import TYPE_CHECKING, Literal, get_args

from fastapi import Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from kernel.health import ModuleHealth

if TYPE_CHECKING:
    from modules.identity.repository import Repository

SCHEMA = 'identity'  # PostgreSQL schema owned by this module
PLANNED: list[str] = []  # no stub left: the API key authentication is built

API_KEY_PREFIX = "dik_"
API_KEY_ID_LENGTH = 12  # hex characters, before the secret
MAX_DOMAINS = 20
MAX_RATE_PER_MINUTE = 6000
DEFAULT_SCOPES = ("conversation",)
_DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")

MIN_PASSWORD_LENGTH = 12  # inclusive, counted in characters
MAX_PASSWORD_LENGTH = 256  # inclusive
MAX_EMAIL_LENGTH = 254
MAX_DISPLAY_NAME_LENGTH = 120
SESSION_COOKIE = "afi_session"
CHALLENGE_COOKIE = "afi_challenge"
MAX_FAILED_SIGN_INS = 5  # the fifth consecutive failure locks the account
TOTP_DIGITS = 6
TOTP_PERIOD_SECONDS = 30
TOTP_DRIFT_STEPS = 1  # a code is accepted one step either side of the current one
TOTP_ISSUER = "AFI"
MAX_SIGN_IN_LOG_LIMIT = 500
MAX_CODE_INPUT_LENGTH = 256  # inclusive, counted in characters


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


def normalize_domain(value: str) -> str:
    """A host name only: lower case, no scheme, no port, no trailing dot, no wildcard, no user info."""
    if not isinstance(value, str):
        raise ValueError("domain must be a string")
    domain = value.strip().lower()
    if not domain or "*" in domain or any(c.isspace() for c in domain):
        raise ValueError("domain must be a host name without spaces or wildcard")
    if "@" in domain:
        raise ValueError("domain must not have user info")
    if "://" in domain:
        domain = domain.split("://", 1)[1]
    domain = domain.split("/", 1)[0]
    if domain.startswith("["):  # IPv6 literals are not domains of this policy
        raise ValueError("domain must be a host name")
    if ":" in domain:
        domain = domain.rsplit(":", 1)[0]
    domain = domain.rstrip(".")
    if ".." in domain or not _DOMAIN_RE.match(domain):
        raise ValueError("domain is invalid")
    return domain


class IntegratorPolicy(BaseModel):
    """What one integrator key may do: allowed host names, rate, scopes. Frozen: a client never edits it."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    domains: list[str] = Field(min_length=1, max_length=MAX_DOMAINS)
    allow_no_origin: bool = False  # server-side SDK: no browser Origin to check
    rate_per_minute: int = Field(default=60, ge=1, le=MAX_RATE_PER_MINUTE)
    scopes: list[str] = Field(default_factory=lambda: list(DEFAULT_SCOPES), min_length=1)

    @field_validator("domains")
    @classmethod
    def _domains_rules(cls, domains: list[str]) -> list[str]:
        normalized = [normalize_domain(domain) for domain in domains]
        if len(set(normalized)) != len(normalized):
            raise ValueError("duplicate domains")
        return normalized

    @field_validator("scopes")
    @classmethod
    def _scopes_rules(cls, scopes: list[str]) -> list[str]:
        cleaned = [scope.strip() for scope in scopes]
        if any(not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", scope) for scope in cleaned):
            raise ValueError("scope is invalid")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("duplicate scopes")
        return cleaned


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
    policy: IntegratorPolicy | None = None  # None refuses access: an old client without a policy fails closed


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


class UnknownApiKey(IdentityError):
    """Revocation of a key id that was never issued."""


class AuditUnavailable(IdentityError):
    """The audit trail could not be written, so the key action is refused."""


class AuthenticatorUnavailable(IdentityError):
    """TOTP key missing or secret unreadable."""


class IssuedApiKey(BaseModel):
    """Returned once by issue_api_key: the full key is never available again and never in a repr."""
    model_config = ConfigDict(frozen=True)

    client: ApiClient
    key: str = Field(repr=False)  # a log line or an error must never replay it


class SessionGrant(BaseModel):
    token: str
    user: User
    expires_at: AwareDatetime


ChallengeStep = Literal["code", "enrol"]


class ChallengeGrant(BaseModel):
    token: str
    step: ChallengeStep
    user_id: str
    expires_at: AwareDatetime


class Enrolment(BaseModel):
    secret: str
    otpauth_uri: str
    account: str
    issuer: str


SignInOutcome = Literal[
    "signed_in", "code_requested", "password_failed", "code_failed", "unknown_account", "inactive_account",
    "refused_locked", "enrolled", "authenticator_unavailable", "authenticator_reset", "signed_out",
]


class SignInEvent(BaseModel):
    id: str
    at: AwareDatetime
    user_id: str | None
    email: str | None
    outcome: SignInOutcome
    account_locked: bool = False


InvitationDelivery = Literal["sent", "not_configured", "failed"]


class IssuedInvitation(BaseModel):
    invitation: Invitation
    token: str
    link: str
    delivery: InvitationDelivery = "not_configured"


SeedOutcome = Literal["created", "exists", "not_configured"]
ResetOutcome = Literal["reset", "not_enrolled"]


def login(email: str, password: str, *, now: datetime | None = None) -> SessionGrant | ChallengeGrant:
    """Check the credentials.

    A business role gets a session. An account holding super_admin never gets a session from the password
    alone: it gets a ChallengeGrant, to be completed by verify_code or confirm_enrolment.
    """
    from modules.identity import service
    return service.login(email, password, now=now)


def verify_code(challenge_token: str, code: str, *, now: datetime | None = None) -> SessionGrant:
    """Complete a "code" challenge with the current authenticator code and open the session."""
    from modules.identity import service
    return service.verify_code(challenge_token, code, now=now)


def enrolment(challenge_token: str, *, now: datetime | None = None) -> Enrolment:
    """The authenticator key to enrol for an "enrol" challenge."""
    from modules.identity import service
    return service.enrolment(challenge_token, now=now)


def confirm_enrolment(challenge_token: str, code: str, *, now: datetime | None = None) -> SessionGrant:
    """Check the first code, record the authenticator and open the session."""
    from modules.identity import service
    return service.confirm_enrolment(challenge_token, code, now=now)


def reset_authenticator(email: str, *, now: datetime | None = None) -> ResetOutcome:
    """Operator action: clear the account's authenticator, lock and sessions; the next sign-in enrols again."""
    from modules.identity import service
    return service.reset_authenticator(email, now=now)


def list_sign_ins(requested_by: str, *, user_id: str | None = None, limit: int = 100) -> list[SignInEvent]:
    """The sign-in log, newest first; only an active super admin may read it."""
    from modules.identity import service
    return service.list_sign_ins(requested_by, user_id=user_id, limit=limit)


def authenticate(token: str, *, now: datetime | None = None) -> User:
    """Resolve a session token to a user; raises NotAuthenticated."""
    from modules.identity import service
    return service.authenticate(token, now=now)


def logout(token: str) -> None:
    """Close a session. Idempotent: an unknown token is not an error."""
    from modules.identity import service
    return service.logout(token)


def issue_api_key(name: str, policy: IntegratorPolicy, *, issued_by: str,
                  repo: "Repository | None" = None) -> IssuedApiKey:
    """Issue one integrator key; the secret is shown once and only its hash is stored."""
    from modules.identity import service
    return service.issue_api_key(name, policy, issued_by=issued_by, repo=repo)


def authenticate_api_key(key: str | None, *, repo: "Repository | None" = None) -> ApiClient:
    """Resolve an integrator key to its client; NotAuthenticated for any bad, revoked or policy-less key."""
    from modules.identity import service
    return service.authenticate_api_key(key, repo=repo)


def revoke_api_key(key_id: str, *, revoked_by: str, repo: "Repository | None" = None) -> None:
    """Revoke a key immediately and idempotently. Raises UnknownApiKey for an id never issued."""
    from modules.identity import service
    return service.revoke_api_key(key_id, revoked_by=revoked_by, repo=repo)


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
