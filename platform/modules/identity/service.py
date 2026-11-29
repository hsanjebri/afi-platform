"""identity implementation: accounts by invitation, sessions, roles, first-launch seed and integrator keys."""
import hmac
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from kernel.mail import Mailer, default_mailer
from modules.audit import contract as audit
from modules.identity import passwords, secretbox, totp
from modules.identity.contract import (
    API_KEY_ID_LENGTH,
    API_KEY_PREFIX,
    BUSINESS_ROLES,
    MAX_CODE_INPUT_LENGTH,
    MAX_DISPLAY_NAME_LENGTH,
    MAX_EMAIL_LENGTH,
    MAX_FAILED_SIGN_INS,
    MAX_SIGN_IN_LOG_LIMIT,
    TOTP_ISSUER,
    AccountConflict,
    ApiClient,
    AuditUnavailable,
    AuthenticatorUnavailable,
    ChallengeGrant,
    ChallengeStep,
    Enrolment,
    IntegratorPolicy,
    InvalidInput,
    Invitation,
    InvitationDelivery,
    IssuedApiKey,
    IssuedInvitation,
    NotAllowed,
    NotAuthenticated,
    ResetOutcome,
    Role,
    SeedOutcome,
    SeedRefused,
    SessionGrant,
    SignInEvent,
    SignInOutcome,
    UnknownApiKey,
    User,
)
from modules.identity.repository import (
    ApiKeyRecord,
    ChallengeRecord,
    FailureResult,
    InvitationRecord,
    Repository,
    SessionRecord,
    SignInEventRecord,
    UserRecord,
)
from modules.identity.settings import get_identity_settings

log = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_API_KEY_RE = re.compile(r"^dik_([0-9a-f]{12})_([A-Za-z0-9_-]{32,128})$")
_BAD_CREDENTIALS = "Identifiants invalides."
_BAD_SESSION = "Session absente ou expirée."
_BAD_API_KEY = "Clé d'intégrateur invalide."
_UNKNOWN_SECRET_HASH = passwords.hash_token("identity-unknown-key")  # spends one comparison for an unknown id
_SEED_INCOMPLETE = "Configuration incomplète: IDENTITY_SUPERADMIN_EMAIL et IDENTITY_SUPERADMIN_PASSWORD vont ensemble."
_SEED_REFUSED_PREFIX = "Configuration du super administrateur refusée: "
_BAD_CODE = "Code invalide ou connexion expirée."
_INVITE_SUBJECT = "Invitation à la plateforme AFI / دعوة إلى منصة AFI"


def repository() -> Repository:
    from modules.identity.adapters.sql import SqlRepository
    return SqlRepository()


def mailer() -> Mailer | None:
    return default_mailer()


def _totp_key() -> bytes:
    key = get_identity_settings().totp_key_bytes
    if key is None:
        raise AuthenticatorUnavailable("Codes d'authentification indisponibles : configuration à vérifier.")
    return key


def _aad(user_id: str) -> bytes:
    return b"identity.totp:" + user_id.encode("utf-8")


def _event(repo: Repository, outcome: SignInOutcome, user_id: str | None, now: datetime, locked: bool = False) -> None:
    repo.add_sign_in_event(SignInEventRecord(
        id=uuid.uuid4().hex, at=now, user_id=user_id, outcome=outcome, account_locked=locked,
    ))


def _fail(repo: Repository, rec: UserRecord, now: datetime) -> FailureResult:
    lock_until = now + timedelta(minutes=get_identity_settings().lockout_minutes)
    return repo.record_failed_sign_in(
        rec.user.id, now=now, threshold=MAX_FAILED_SIGN_INS, lock_until=lock_until,
    )


def _is_locked(rec: UserRecord, now: datetime) -> bool:
    return rec.locked_until is not None and now < rec.locked_until


def _new_session(user_id: str, now: datetime) -> tuple[str, SessionRecord]:
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(hours=get_identity_settings().session_ttl_hours)
    return token, SessionRecord(
        token_hash=passwords.hash_token(token), user_id=user_id, created_at=now, expires_at=expires_at,
    )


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


def login(
    email: str, password: str, *, now: datetime | None = None, repo: Repository | None = None,
) -> SessionGrant | ChallengeGrant:
    repo = repo or repository()
    now = _now(now)
    rec = repo.find_user_by_email(email.strip().lower())
    if rec is None:
        passwords.verify_dummy(password)
        _event(repo, "unknown_account", None, now)
        raise NotAuthenticated(_BAD_CREDENTIALS)
    if not rec.user.active:
        passwords.verify_dummy(password)
        _event(repo, "inactive_account", rec.user.id, now)
        raise NotAuthenticated(_BAD_CREDENTIALS)
    correct = passwords.verify_password(rec.password_hash, password)
    if _is_locked(rec, now):
        _event(repo, "refused_locked", rec.user.id, now)
        raise NotAuthenticated(_BAD_CREDENTIALS)
    if not correct:
        result = _fail(repo, rec, now)
        if result == "already_locked":
            _event(repo, "refused_locked", rec.user.id, now)
        else:
            _event(repo, "password_failed", rec.user.id, now, locked=result == "locked_now")
        raise NotAuthenticated(_BAD_CREDENTIALS)
    if passwords.needs_rehash(rec.password_hash):
        repo.update_password_hash(rec.user.id, passwords.hash_password(password))
    if "super_admin" not in rec.user.roles:
        repo.delete_expired_sessions(now)
        token, session = _new_session(rec.user.id, now)
        if not repo.open_password_session(session, now=now):
            _event(repo, "refused_locked", rec.user.id, now)
            raise NotAuthenticated(_BAD_CREDENTIALS)
        _event(repo, "signed_in", rec.user.id, now)
        return SessionGrant(token=token, user=rec.user, expires_at=session.expires_at)
    try:
        key = _totp_key()
    except AuthenticatorUnavailable:
        _event(repo, "authenticator_unavailable", rec.user.id, now)
        raise
    step: ChallengeStep = "code" if rec.totp_enrolled_at is not None else "enrol"
    sealed = None if step == "code" else secretbox.encrypt(key, totp.new_secret(), aad=_aad(rec.user.id))
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(minutes=get_identity_settings().challenge_ttl_minutes)
    challenge = ChallengeRecord(
        token_hash=passwords.hash_token(token), user_id=rec.user.id, step=step, totp_secret=sealed,
        created_at=now, expires_at=expires_at,
    )
    if not repo.open_challenge(challenge, now=now):
        _event(repo, "refused_locked", rec.user.id, now)
        raise NotAuthenticated(_BAD_CREDENTIALS)
    _event(repo, "code_requested", rec.user.id, now)
    return ChallengeGrant(token=token, step=step, user_id=rec.user.id, expires_at=expires_at)


def _complete_challenge(
    token: str, code: str, now: datetime, repo: Repository, kind: ChallengeStep,
) -> SessionGrant:
    """Shared by verify_code and confirm_enrolment: writes exactly one sign-in event per call."""
    success: SignInOutcome = "signed_in" if kind == "code" else "enrolled"
    chal = repo.get_challenge(passwords.hash_token(token))
    if chal is None or now >= chal.expires_at or chal.step != kind:
        _event(repo, "code_failed", None, now)
        raise NotAuthenticated(_BAD_CODE)
    rec = repo.get_user(chal.user_id)
    if rec is None:
        _event(repo, "code_failed", None, now)
        raise NotAuthenticated(_BAD_CODE)
    if not rec.user.active:
        _event(repo, "inactive_account", rec.user.id, now)
        raise NotAuthenticated(_BAD_CODE)
    if _is_locked(rec, now):
        _event(repo, "refused_locked", rec.user.id, now)
        raise NotAuthenticated(_BAD_CODE)
    sealed = chal.totp_secret if kind == "enrol" else rec.totp_secret
    if sealed is None:
        _event(repo, "code_failed", None, now)
        raise NotAuthenticated(_BAD_CODE)
    try:
        secret = secretbox.decrypt(_totp_key(), sealed, aad=_aad(rec.user.id))
    except (AuthenticatorUnavailable, secretbox.SecretUnreadable) as exc:
        _event(repo, "authenticator_unavailable", rec.user.id, now)
        if isinstance(exc, secretbox.SecretUnreadable):
            log.warning("Secret d'authentification illisible pour le compte %s.", rec.user.id)
            raise AuthenticatorUnavailable(
                "Codes d'authentification indisponibles : configuration à vérifier."
            ) from None
        raise
    after = rec.totp_last_step if kind == "code" else None
    step = None if len(code) > MAX_CODE_INPUT_LENGTH else totp.match(secret, code, now, after_step=after)
    if step is not None:
        new_token, session = _new_session(rec.user.id, now)
        repo.delete_expired_sessions(now)
        opener = repo.open_code_session if kind == "code" else repo.open_enrolment_session
        if opener(passwords.hash_token(token), user_id=rec.user.id, step=step, now=now, session=session):
            _event(repo, success, rec.user.id, now)
            return SessionGrant(token=new_token, user=rec.user, expires_at=session.expires_at)
    result = _fail(repo, rec, now)
    if result == "already_locked":
        _event(repo, "refused_locked", rec.user.id, now)
    else:
        _event(repo, "code_failed", rec.user.id, now, locked=result == "locked_now")
    raise NotAuthenticated(_BAD_CODE)


def verify_code(
    token: str, code: str, *, now: datetime | None = None, repo: Repository | None = None,
) -> SessionGrant:
    return _complete_challenge(token, code, _now(now), repo or repository(), "code")


def confirm_enrolment(
    token: str, code: str, *, now: datetime | None = None, repo: Repository | None = None,
) -> SessionGrant:
    return _complete_challenge(token, code, _now(now), repo or repository(), "enrol")


def enrolment(token: str, *, now: datetime | None = None, repo: Repository | None = None) -> Enrolment:
    repo = repo or repository()
    now = _now(now)
    chal = repo.get_challenge(passwords.hash_token(token))
    if chal is None or now >= chal.expires_at or chal.step != "enrol" or chal.totp_secret is None:
        raise NotAuthenticated(_BAD_CODE)
    rec = repo.get_user(chal.user_id)
    if rec is None or not rec.user.active:
        raise NotAuthenticated(_BAD_CODE)
    try:
        secret = secretbox.decrypt(_totp_key(), chal.totp_secret, aad=_aad(rec.user.id))
    except secretbox.SecretUnreadable:
        raise AuthenticatorUnavailable("Codes d'authentification indisponibles : configuration à vérifier.") from None
    return Enrolment(
        secret=totp.to_base32(secret), otpauth_uri=totp.provisioning_uri(secret, rec.user.email, TOTP_ISSUER),
        account=rec.user.email, issuer=TOTP_ISSUER,
    )


def authenticate(token: str, *, now: datetime | None = None, repo: Repository | None = None) -> User:
    repo = repo or repository()
    now = _now(now)
    session = repo.get_session(passwords.hash_token(token))
    if session is None or now >= session.expires_at:
        raise NotAuthenticated(_BAD_SESSION)
    rec = repo.get_user(session.user_id)
    if rec is None or not rec.user.active:
        raise NotAuthenticated(_BAD_SESSION)
    if "super_admin" in rec.user.roles and rec.totp_enrolled_at is None:
        raise NotAuthenticated(_BAD_SESSION)
    return rec.user


def logout(token: str, *, now: datetime | None = None, repo: Repository | None = None) -> None:
    repo = repo or repository()
    token_hash = passwords.hash_token(token)
    session = repo.get_session(token_hash)
    repo.delete_session(token_hash)
    if session is not None and repo.get_user(session.user_id) is not None:
        _event(repo, "signed_out", session.user_id, _now(now))


def reset_authenticator(
    email: str, *, now: datetime | None = None, repo: Repository | None = None,
) -> ResetOutcome:
    repo = repo or repository()
    now = _now(now)
    rec = repo.find_user_by_email(email.strip().lower())
    if rec is None:
        raise InvalidInput("Compte introuvable.")
    repo.reset_authenticator(rec.user.id)
    _event(repo, "authenticator_reset", rec.user.id, now)
    return "reset" if rec.totp_enrolled_at is not None else "not_enrolled"


def list_sign_ins(
    requested_by: str, *, user_id: str | None = None, limit: int = 100, repo: Repository | None = None,
) -> list[SignInEvent]:
    repo = repo or repository()
    requester = repo.get_user(requested_by)
    if requester is None or not has_role(requester.user, "super_admin"):
        raise NotAllowed("Seul un super administrateur actif peut consulter le journal.")
    if not 1 <= limit <= MAX_SIGN_IN_LOG_LIMIT:
        raise InvalidInput(f"La limite doit être comprise entre 1 et {MAX_SIGN_IN_LOG_LIMIT}.")
    return repo.list_sign_in_events(user_id=user_id, limit=limit)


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
    link = f"{settings.invite_url}#{token}"
    delivery: InvitationDelivery
    try:
        m = mailer()
        if m is None:
            delivery = "not_configured"
        else:
            m.send(invitation.email, _INVITE_SUBJECT, _invite_body(link, invitation.expires_at))
            delivery = "sent"
    except Exception as exc:  # noqa: BLE001 - nothing after the invitation is stored may fail the request
        log.warning("Invitation %s non envoyée: %s", invitation.id, type(exc).__name__)
        delivery = "failed"
    return IssuedInvitation(invitation=invitation, token=token, link=link, delivery=delivery)


def _invite_body(link: str, expires_at: datetime) -> str:
    expiry = expires_at.astimezone(UTC).isoformat()
    return (
        "Bonjour,\n\n"
        "Vous êtes invité(e) à créer votre compte sur la plateforme AFI. "
        "Ouvrez le lien ci-dessous pour choisir votre mot de passe :\n\n"
        f"{link}\n\n"
        f"Ce lien expire le {expiry} (UTC).\n\n"
        "---\n\n"
        "مرحبًا،\n\n"
        "تمت دعوتك لإنشاء حسابك على منصة AFI. افتح الرابط التالي لاختيار كلمة المرور:\n\n"
        f"{link}\n\n"
        f"تنتهي صلاحية هذا الرابط في {expiry} (UTC).\n"
    )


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
    if settings.totp_key_bytes is None:
        log.warning("Le super administrateur ne pourra pas se connecter tant que IDENTITY_TOTP_KEY n'est pas défini.")
    return "created" if created else "exists"
