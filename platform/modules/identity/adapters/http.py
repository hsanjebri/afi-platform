"""identity HTTP adapter: login, authenticator codes, logout, current user, invitations, sign-in log. Bodies are JSON and never logged."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from modules.identity import contract, service
from modules.identity.contract import (
    CHALLENGE_COOKIE,
    MAX_CODE_INPUT_LENGTH,
    MAX_SIGN_IN_LOG_LIMIT,
    SESSION_COOKIE,
    AccountConflict,
    AuthenticatorUnavailable,
    ChallengeGrant,
    ChallengeStep,
    InvalidInput,
    InvitationDelivery,
    InvitationRejected,
    NotAllowed,
    NotAuthenticated,
    Role,
    SessionGrant,
    SessionRef,
    SignInOutcome,
    User,
)
from modules.identity.passwords import hash_token
from modules.identity.session_refs import keyed_ref

router = APIRouter(tags=["identity"])

_UNSET = object()


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(_Body):
    email: str
    password: str


class CodeIn(_Body):
    code: str = Field(min_length=1, max_length=MAX_CODE_INPUT_LENGTH)


class AcceptIn(_Body):
    token: str
    display_name: str
    password: str


class InviteIn(_Body):
    email: str
    roles: list[Role]


class UserOut(BaseModel):
    id: str
    display_name: str
    email: str
    roles: list[Role]


class InvitationOut(BaseModel):
    id: str
    email: str
    roles: list[Role]
    expires_at: datetime
    delivery: InvitationDelivery
    token: str | None = None
    link: str | None = None


class ChallengeOut(BaseModel):
    step: ChallengeStep
    expires_at: AwareDatetime


class EnrolmentOut(BaseModel):
    secret: str
    otpauth_uri: str
    account: str
    issuer: str


class SignInEventOut(BaseModel):
    id: str
    at: AwareDatetime
    user_id: str | None
    email: str | None
    outcome: SignInOutcome
    account_locked: bool


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, display_name=user.display_name, email=user.email, roles=user.roles)


def session_user(request: Request) -> User | None:
    """The signed-in user, or None. Resolved once per request."""
    cached = getattr(request.state, "identity_user", _UNSET)
    if cached is not _UNSET:
        return cached
    token = request.cookies.get(SESSION_COOKIE)
    user = None
    if token:
        try:
            user = contract.authenticate(token)
        except NotAuthenticated:
            user = None
    request.state.identity_user = user
    return user


def session_ref(request: Request) -> SessionRef | None:
    """HMAC-SHA256 of the session's stored key under SESSION_REF_KEY, with the key fingerprint. Fails closed."""
    if session_user(request) is None:
        return None
    return keyed_ref(hash_token(request.cookies[SESSION_COOKIE]))


def require_user(request: Request) -> User:
    user = session_user(request)
    if user is None:
        raise HTTPException(401, "Session requise.")
    return user


_BAD_CODE = "Code invalide ou connexion expirée."
_UNAVAILABLE = "Codes d'authentification indisponibles : configuration à vérifier."


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _set_session(response: Response, grant: SessionGrant) -> None:
    settings = service.get_identity_settings()
    response.set_cookie(
        SESSION_COOKIE, grant.token, max_age=settings.session_ttl_hours * 3600, path="/",
        httponly=True, samesite="lax", secure=settings.cookie_secure,
    )


def _finish_challenge(response: Response, grant: SessionGrant) -> UserOut:
    _set_session(response, grant)
    response.delete_cookie(CHALLENGE_COOKIE, path="/auth")
    return _user_out(grant.user)


def _unavailable() -> HTTPException:
    return HTTPException(503, _UNAVAILABLE, headers={"Cache-Control": "no-store"})


@router.post("/auth/login", response_model=UserOut, responses={202: {"model": ChallengeOut}})
def login(body: LoginIn, response: Response) -> UserOut | JSONResponse:
    _no_store(response)
    try:
        grant = contract.login(body.email, body.password)
    except NotAuthenticated:
        raise HTTPException(401, "Identifiants invalides.", headers={"Cache-Control": "no-store"}) from None
    except AuthenticatorUnavailable:
        raise _unavailable() from None
    if isinstance(grant, ChallengeGrant):
        settings = service.get_identity_settings()
        out = JSONResponse(
            status_code=202, content=jsonable_encoder(ChallengeOut(step=grant.step, expires_at=grant.expires_at)),
            headers={"Cache-Control": "no-store"},
        )
        out.set_cookie(
            CHALLENGE_COOKIE, grant.token, max_age=settings.challenge_ttl_minutes * 60, path="/auth",
            httponly=True, samesite="lax", secure=settings.cookie_secure,
        )
        return out
    _set_session(response, grant)
    return _user_out(grant.user)


@router.post("/auth/login/code", response_model=UserOut)
def login_code(body: CodeIn, request: Request, response: Response) -> UserOut:
    _no_store(response)
    try:
        grant = contract.verify_code(request.cookies.get(CHALLENGE_COOKIE, ""), body.code)
    except NotAuthenticated:
        raise HTTPException(401, _BAD_CODE, headers={"Cache-Control": "no-store"}) from None
    except AuthenticatorUnavailable:
        raise _unavailable() from None
    return _finish_challenge(response, grant)


@router.get("/auth/enrolment", response_model=EnrolmentOut)
def get_enrolment(request: Request, response: Response) -> EnrolmentOut:
    _no_store(response)
    try:
        enrolment = contract.enrolment(request.cookies.get(CHALLENGE_COOKIE, ""))
    except NotAuthenticated:
        raise HTTPException(401, _BAD_CODE, headers={"Cache-Control": "no-store"}) from None
    except AuthenticatorUnavailable:
        raise _unavailable() from None
    return EnrolmentOut(
        secret=enrolment.secret, otpauth_uri=enrolment.otpauth_uri, account=enrolment.account, issuer=enrolment.issuer,
    )


@router.post("/auth/enrolment", response_model=UserOut)
def confirm_enrolment(body: CodeIn, request: Request, response: Response) -> UserOut:
    _no_store(response)
    try:
        grant = contract.confirm_enrolment(request.cookies.get(CHALLENGE_COOKIE, ""), body.code)
    except NotAuthenticated:
        raise HTTPException(401, _BAD_CODE, headers={"Cache-Control": "no-store"}) from None
    except AuthenticatorUnavailable:
        raise _unavailable() from None
    return _finish_challenge(response, grant)


@router.post("/auth/logout", status_code=204)
def logout(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        contract.logout(token)
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(require_user)) -> UserOut:
    return _user_out(user)


@router.post("/auth/invitations/accept", status_code=201, response_model=UserOut)
def accept_invitation(body: AcceptIn) -> UserOut:
    try:
        user = contract.accept_invitation(body.token, body.display_name, body.password)
    except InvitationRejected:
        raise HTTPException(400, "Invitation invalide ou expirée.") from None
    except InvalidInput as exc:
        raise HTTPException(422, str(exc)) from None
    except AccountConflict as exc:
        raise HTTPException(409, str(exc)) from None
    return _user_out(user)


@router.post("/admin/invitations", status_code=201, response_model=InvitationOut)
def create_invitation(body: InviteIn, user: User = Depends(require_user)) -> InvitationOut:
    try:
        issued = contract.invite(body.email, body.roles, user.id)
    except NotAllowed as exc:
        raise HTTPException(403, str(exc)) from None
    except InvalidInput as exc:
        raise HTTPException(422, str(exc)) from None
    except AccountConflict as exc:
        raise HTTPException(409, str(exc)) from None
    inv = issued.invitation
    sent = issued.delivery == "sent"
    return InvitationOut(
        id=inv.id, email=inv.email, roles=inv.roles, expires_at=inv.expires_at, delivery=issued.delivery,
        token=None if sent else issued.token, link=None if sent else issued.link,
    )


@router.get("/admin/sign-ins", response_model=list[SignInEventOut])
def sign_in_log(
    limit: int = Query(100, ge=1, le=MAX_SIGN_IN_LOG_LIMIT),
    user_id: str | None = Query(None, pattern="^[0-9a-f]{32}$"),
    user: User = Depends(require_user),
) -> list[SignInEventOut]:
    try:
        events = contract.list_sign_ins(user.id, user_id=user_id, limit=limit)
    except NotAllowed as exc:
        raise HTTPException(403, str(exc)) from None
    return [SignInEventOut(**e.model_dump()) for e in events]


async def redacted_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 listing the faulty fields only: never the submitted value, the context, or the raw body."""
    detail = [{"loc": e["loc"], "type": e["type"], "msg": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(detail)})
