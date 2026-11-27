"""identity: Staff accounts and roles (demo accounts per role for the hackathon) (stub).
"""
from typing import Literal

from pydantic import BaseModel

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'identity'  # PostgreSQL schema owned by this module
PLANNED = ['authenticate', 'get_user', 'has_role']


Role = Literal["director_general", "procurement_officer", "commission_member", "viewer", "admin"]


class User(BaseModel):
    id: str
    display_name: str
    roles: list[Role]


def authenticate(token: str) -> User:
    """Resolve a session token to a user."""
    from modules.identity import service
    return service.authenticate(token)


def get_user(user_id: str) -> User | None:
    """Look up a user."""
    from modules.identity import service
    return service.get_user(user_id)


def has_role(user: User, role: Role) -> bool:
    """Role check used by every protected action."""
    from modules.identity import service
    return service.has_role(user, role)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
