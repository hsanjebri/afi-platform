"""identity HTTP adapter: login, logout, current user, invitations. Bodies are JSON and never logged."""
import hashlib
import hmac
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from modules.identity import contract, service
from modules.identity.contract import (
    SESSION_COOKIE,
    AccountConflict,
    InvalidInput,
    InvitationRejected,
    NotAllowed,
    NotAuthenticated,
    Role,
    SessionRef,
    SessionRefKeyMissing,
    User,
)
from modules.identity.passwords import hash_token
from modules.identity.settings import get_session_ref_settings

router = APIRouter(tags=["identity"])

_UNSET = object()


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(_Body):
    email: str
    password: str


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
    token: str
    link: str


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
    key = get_session_ref_settings().key_bytes
    if key is None:
        raise SessionRefKeyMissing("SESSION_REF_KEY is missing or shorter than 32 characters")
    token_hash = hash_token(request.cookies[SESSION_COOKIE])
    return SessionRef(
        ref=hmac.new(key, token_hash.encode(), hashlib.sha256).hexdigest(),
        key_fp=hashlib.sha256(key).hexdigest()[:8],
    )


def require_user(request: Request) -> User:
    user = session_user(request)
    if user is None:
        raise HTTPException(401, "Session requise.")
    return user


@router.post("/auth/login", response_model=UserOut)
def login(body: LoginIn, response: Response) -> UserOut:
    try:
        grant = contract.login(body.email, body.password)
    except NotAuthenticated:
        raise HTTPException(401, "Identifiants invalides.") from None
    settings = service.get_identity_settings()
    response.set_cookie(
        SESSION_COOKIE, grant.token, max_age=settings.session_ttl_hours * 3600, path="/",
        httponly=True, samesite="lax", secure=settings.cookie_secure,
    )
    return _user_out(grant.user)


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
    return InvitationOut(
        id=inv.id, email=inv.email, roles=inv.roles, expires_at=inv.expires_at, token=issued.token, link=issued.link,
    )


async def redacted_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 listing the faulty fields only: never the submitted value, the context, or the raw body."""
    detail = [{"loc": e["loc"], "type": e["type"], "msg": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(detail)})
