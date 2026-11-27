"""identity: invite-only staff accounts and roles (stub).

Staff accounts are created by invitation only. Integrators authenticate with API keys and have no
account and no role. The super admin manages accounts only and sees no business data.
"""
from typing import Literal, get_args

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'identity'  # PostgreSQL schema owned by this module
PLANNED = ['authenticate', 'authenticate_api_key', 'get_user', 'has_role', 'invite', 'accept_invitation']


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


def authenticate(token: str) -> User:
    """Resolve a session token to a user."""
    from modules.identity import service
    return service.authenticate(token)


def authenticate_api_key(key: str) -> ApiClient:
    """Resolve an integrator API key to its client."""
    from modules.identity import service
    return service.authenticate_api_key(key)


def get_user(user_id: str) -> User | None:
    """Look up a user."""
    from modules.identity import service
    return service.get_user(user_id)


def has_role(user: User, role: Role) -> bool:
    """Role check used by every protected action."""
    from modules.identity import service
    return service.has_role(user, role)


def invite(email: str, roles: list[Role], invited_by: str) -> Invitation:
    """Create an invitation; accounts exist only through invitations."""
    from modules.identity import service
    return service.invite(email, roles, invited_by)


def accept_invitation(token: str, display_name: str, password: str) -> User:
    """Turn a valid invitation into a staff account."""
    from modules.identity import service
    return service.accept_invitation(token, display_name, password)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
