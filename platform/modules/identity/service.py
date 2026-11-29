"""identity implementation: accounts by invitation, sessions, roles, first-launch seed."""
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from modules.identity import passwords
from modules.identity.contract import (
    BUSINESS_ROLES,
    MAX_DISPLAY_NAME_LENGTH,
    MAX_EMAIL_LENGTH,
    AccountConflict,
    InvalidInput,
    Invitation,
    IssuedInvitation,
    NotAllowed,
    NotAuthenticated,
    Role,
    SeedOutcome,
    SeedRefused,
    SessionGrant,
    User,
)
from modules.identity.repository import InvitationRecord, Repository, SessionRecord, UserRecord
from modules.identity.settings import get_identity_settings

log = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BAD_CREDENTIALS = "Identifiants invalides."
_BAD_SESSION = "Session absente ou expirée."
_SEED_INCOMPLETE = "Configuration incomplète: IDENTITY_SUPERADMIN_EMAIL et IDENTITY_SUPERADMIN_PASSWORD vont ensemble."
_SEED_REFUSED_PREFIX = "Configuration du super administrateur refusée: "


def repository() -> Repository:
    from modules.identity.adapters.sql import SqlRepository
    return SqlRepository()


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def _normalise_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > MAX_EMAIL_LENGTH or not _EMAIL_RE.match(email):
        raise InvalidInput("Adresse e-mail invalide.")
    return email


def _check_display_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= MAX_DISPLAY_NAME_LENGTH:
        raise InvalidInput(f"Le nom doit contenir entre 1 et {MAX_DISPLAY_NAME_LENGTH} caractères.")
    return name


def _check_invitation_roles(roles: list[Role]) -> None:
    if not roles:
        raise InvalidInput("Au moins un rôle est requis.")
    if len(set(roles)) != len(roles):
        raise InvalidInput("Rôles en double.")
    if any(r not in BUSINESS_ROLES for r in roles):
        raise InvalidInput("Rôle inconnu ou non invitable.")


def login(email: str, password: str, *, now: datetime | None = None, repo: Repository | None = None) -> SessionGrant:
    repo = repo or repository()
    now = _now(now)
    rec = repo.find_user_by_email(email.strip().lower())
    if rec is None or not rec.user.active:
        passwords.verify_dummy(password)
        raise NotAuthenticated(_BAD_CREDENTIALS)
    if not passwords.verify_password(rec.password_hash, password):
        raise NotAuthenticated(_BAD_CREDENTIALS)
    if passwords.needs_rehash(rec.password_hash):
        repo.update_password_hash(rec.user.id, passwords.hash_password(password))
    repo.delete_expired_sessions(now)
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(hours=get_identity_settings().session_ttl_hours)
    repo.add_session(SessionRecord(
        token_hash=passwords.hash_token(token), user_id=rec.user.id, created_at=now, expires_at=expires_at,
    ))
    return SessionGrant(token=token, user=rec.user, expires_at=expires_at)


def authenticate(token: str, *, now: datetime | None = None, repo: Repository | None = None) -> User:
    repo = repo or repository()
    now = _now(now)
    session = repo.get_session(passwords.hash_token(token))
    if session is None or now >= session.expires_at:
        raise NotAuthenticated(_BAD_SESSION)
    rec = repo.get_user(session.user_id)
    if rec is None or not rec.user.active:
        raise NotAuthenticated(_BAD_SESSION)
    return rec.user


def logout(token: str, *, repo: Repository | None = None) -> None:
    (repo or repository()).delete_session(passwords.hash_token(token))


def authenticate_api_key(key):
    raise NotImplementedError("identity.authenticate_api_key is planned, not built yet")


def get_user(user_id: str, *, repo: Repository | None = None) -> User | None:
    rec = (repo or repository()).get_user(user_id)
    return rec.user if rec else None


def has_role(user: User, role: Role) -> bool:
    return user.active and role in user.roles


def has_any_role(user: User, roles: frozenset[Role]) -> bool:
    return user.active and any(r in roles for r in user.roles)


def invite(
    email: str, roles: list[Role], invited_by: str, *, now: datetime | None = None, repo: Repository | None = None,
) -> IssuedInvitation:
    repo = repo or repository()
    now = _now(now)
    inviter = repo.get_user(invited_by)
    if inviter is None or not has_role(inviter.user, "super_admin"):
        raise NotAllowed("Seul un super administrateur actif peut inviter.")
    email = _normalise_email(email)
    _check_invitation_roles(roles)
    if repo.find_user_by_email(email) is not None:
        raise AccountConflict("Un compte existe déjà pour cet e-mail.")
    settings = get_identity_settings()
    token = secrets.token_urlsafe(32)
    invitation = Invitation(
        id=uuid.uuid4().hex, email=email, roles=list(roles), invited_by=invited_by,
        expires_at=now + timedelta(hours=settings.invite_ttl_hours),
    )
    repo.add_invitation(InvitationRecord(invitation=invitation, token_hash=passwords.hash_token(token), created_at=now))
    return IssuedInvitation(invitation=invitation, token=token, link=f"{settings.invite_url}#{token}")


def accept_invitation(
    token: str, display_name: str, password: str, *, now: datetime | None = None, repo: Repository | None = None,
) -> User:
    repo = repo or repository()
    now = _now(now)
    display_name = _check_display_name(display_name)
    passwords.check_policy(password)
    return repo.redeem_invitation(
        passwords.hash_token(token), now=now, user_id=uuid.uuid4().hex, display_name=display_name,
        password_hash=passwords.hash_password(password),
    )


def ensure_super_admin(*, now: datetime | None = None, repo: Repository | None = None) -> SeedOutcome:
    settings = get_identity_settings()
    has_email = bool(settings.superadmin_email.strip())
    password = settings.superadmin_password.get_secret_value()
    has_password = bool(password.strip())
    if not has_email and not has_password:
        log.warning("Super administrateur non configuré: définir IDENTITY_SUPERADMIN_EMAIL et IDENTITY_SUPERADMIN_PASSWORD.")
        return "not_configured"
    if not has_email:
        raise SeedRefused(_SEED_INCOMPLETE)
    try:
        email = _normalise_email(settings.superadmin_email)
        name = _check_display_name(settings.superadmin_name)
    except InvalidInput as exc:
        if not has_password:
            raise SeedRefused(_SEED_INCOMPLETE) from None
        raise SeedRefused(f"{_SEED_REFUSED_PREFIX}{exc}") from None
    repo = repo or repository()
    if repo.has_super_admin():
        return "exists"
    if not has_password:
        raise SeedRefused(_SEED_INCOMPLETE)
    try:
        passwords.check_policy(password)
    except InvalidInput as exc:
        raise SeedRefused(f"{_SEED_REFUSED_PREFIX}{exc}") from None
    now = _now(now)
    user = User(id=uuid.uuid4().hex, display_name=name, email=email, roles=["super_admin"])
    record = UserRecord(user=user, password_hash=passwords.hash_password(password), created_at=now)
    try:
        created = repo.seed_super_admin(record)
    except AccountConflict:
        raise SeedRefused("L'e-mail du super administrateur appartient déjà à un autre compte.") from None
    return "created" if created else "exists"
