"""identity implementation: accounts by invitation, sessions, roles, first-launch seed and integrator keys."""
import hmac
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from modules.audit import contract as audit
from modules.identity import passwords
from modules.identity.contract import (
    API_KEY_ID_LENGTH,
    API_KEY_PREFIX,
    BUSINESS_ROLES,
    MAX_DISPLAY_NAME_LENGTH,
    MAX_EMAIL_LENGTH,
    AccountConflict,
    ApiClient,
    AuditUnavailable,
    IntegratorPolicy,
    InvalidInput,
    Invitation,
    IssuedApiKey,
    IssuedInvitation,
    NotAllowed,
    NotAuthenticated,
    Role,
    SeedOutcome,
    SeedRefused,
    SessionGrant,
    UnknownApiKey,
    User,
)
from modules.identity.repository import ApiKeyRecord, InvitationRecord, Repository, SessionRecord, UserRecord
from modules.identity.settings import get_identity_settings

log = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_API_KEY_RE = re.compile(r"^dik_([0-9a-f]{12})_([A-Za-z0-9_-]{32,128})$")
_BAD_CREDENTIALS = "Identifiants invalides."
_BAD_SESSION = "Session absente ou expirée."
_BAD_API_KEY = "Clé d'intégrateur invalide."
_UNKNOWN_SECRET_HASH = passwords.hash_token("identity-unknown-key")  # spends one comparison for an unknown id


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


def authenticate_api_key(key: str | None, *, repo: Repository | None = None) -> ApiClient:
    """Key id then constant-time secret check; unknown, revoked, inactive and policy-less keys share one error."""
    repo = repo or repository()
    match = _API_KEY_RE.match(key) if isinstance(key, str) else None
    key_id, secret = (match.group(1), match.group(2)) if match else (None, None)
    record = repo.get_api_key(key_id) if key_id else None
    stored = record.secret_hash if record else _UNKNOWN_SECRET_HASH
    matches = hmac.compare_digest(stored, passwords.hash_token(secret)) if secret else False
    if (record is None or not matches or record.revoked_at is not None or not record.client.active
            or record.client.policy is None):
        raise NotAuthenticated(_BAD_API_KEY)
    return record.client


def _audit_api_key(action: str, *, key_id: str, actor: str, at: datetime, details: dict) -> None:
    """Write the trail before the action; the event never holds the key or its hash."""
    try:
        audit.record(audit.AuditEvent(
            dedupe_key=f"identity:{action}:{key_id}:{uuid.uuid4().hex}", at=at, actor=actor, actor_kind="user",
            module="identity", action=action, target=f"identity:api_key:{key_id}", details=details,
        ))
    except Exception as exc:  # noqa: BLE001 - the type only: never the key or a connection string
        log.warning("identity api key audit failed: action=%s key_id=%s error=%s", action, key_id, type(exc).__name__)
        raise AuditUnavailable("Journal d'audit indisponible: l'action est refusée.") from None


def issue_api_key(name: str, policy: IntegratorPolicy, *, issued_by: str, repo: Repository | None = None,
                  now: datetime | None = None) -> IssuedApiKey:
    """Issue a key for one integrator; the secret is random, returned once, and only its SHA-256 is stored."""
    repo = repo or repository()
    name = name.strip() if isinstance(name, str) else ""
    if not 1 <= len(name) <= MAX_DISPLAY_NAME_LENGTH:
        raise InvalidInput(f"Le nom de l'intégrateur doit contenir entre 1 et {MAX_DISPLAY_NAME_LENGTH} caractères.")
    issued_by = issued_by.strip() if isinstance(issued_by, str) else ""
    if not issued_by:
        raise InvalidInput("L'identifiant de l'émetteur est requis.")
    policy = policy if isinstance(policy, IntegratorPolicy) else IntegratorPolicy.model_validate(policy)
    at = _now(now)
    client = ApiClient(id=uuid.uuid4().hex[:API_KEY_ID_LENGTH], name=name, scopes=list(policy.scopes),
                       policy=policy)
    secret = secrets.token_urlsafe(32)  # 32 random bytes
    _audit_api_key(
        "identity.api_key_issued", key_id=client.id, actor=issued_by, at=at,
        details={"client_label": name, "scopes": list(policy.scopes), "domains": list(policy.domains),
                 "allow_no_origin": policy.allow_no_origin, "rate_per_minute": policy.rate_per_minute},
    )
    repo.add_api_key(ApiKeyRecord(client=client, secret_hash=passwords.hash_token(secret), issued_by=issued_by,
                                  created_at=at))
    log.info("identity api key issued: key_id=%s scopes=%s domains=%s rate_per_minute=%s", client.id,
             ",".join(policy.scopes), len(policy.domains), policy.rate_per_minute)
    return IssuedApiKey(client=client, key=f"{API_KEY_PREFIX}{client.id}_{secret}")


def revoke_api_key(key_id: str, *, revoked_by: str, repo: Repository | None = None,
                   now: datetime | None = None) -> None:
    """Revoke right away; a second call for the same id changes nothing. An unknown id raises UnknownApiKey."""
    repo = repo or repository()
    record = repo.get_api_key(key_id)
    if record is None:
        raise UnknownApiKey("Clé d'intégrateur inconnue.")
    if record.revoked_at is not None:
        return
    at = _now(now)
    _audit_api_key("identity.api_key_revoked", key_id=key_id, actor=revoked_by, at=at,
                   details={"client_label": record.client.name})
    repo.revoke_api_key(key_id, now=at, by=revoked_by)
    log.info("identity api key revoked: key_id=%s", key_id)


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
    if has_email != has_password:
        raise SeedRefused("Configuration incomplète: IDENTITY_SUPERADMIN_EMAIL et IDENTITY_SUPERADMIN_PASSWORD vont ensemble.")
    try:
        email = _normalise_email(settings.superadmin_email)
        name = _check_display_name(settings.superadmin_name)
        passwords.check_policy(password)
    except InvalidInput as exc:
        raise SeedRefused(f"Configuration du super administrateur refusée: {exc}") from None
    repo = repo or repository()
    now = _now(now)
    user = User(id=uuid.uuid4().hex, display_name=name, email=email, roles=["super_admin"])
    record = UserRecord(user=user, password_hash=passwords.hash_password(password), created_at=now)
    try:
        created = repo.seed_super_admin(record)
    except AccountConflict:
        raise SeedRefused("L'e-mail du super administrateur appartient déjà à un autre compte.") from None
    return "created" if created else "exists"
