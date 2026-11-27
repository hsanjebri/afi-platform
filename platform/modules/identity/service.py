"""identity implementation: not built yet (stub)."""


def _planned(fn: str):
    raise NotImplementedError(f"identity.{fn} is planned, not built yet")


def authenticate(token):
    _planned("authenticate")


def authenticate_api_key(key):
    _planned("authenticate_api_key")


def get_user(user_id):
    _planned("get_user")


def has_role(user, role):
    _planned("has_role")


def invite(email, roles, invited_by):
    _planned("invite")


def accept_invitation(token, display_name, password):
    _planned("accept_invitation")
