"""dalila_widget HTTP adapter: the widget route and the legacy route, with CORS bound to the key's origins.

Each POST authorizes from the headers first, then reads the body (at most DALILA_WIDGET_MAX_BODY_BYTES), so a refusal
never depends on the body. Bodies of refusals carry a fixed reason code, never input text, a key or an origin.

The legacy route follows an assumed old chatbot format (`to_confirm`): request `{"question", "lang"?,
"session_id"?}`, response `{"success": true, "answer", "lang", "session_id"}`, refusal `{"success": false,
"answer": "", "error": <reason code>}`.
"""
import json
import logging
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from modules.dalila_widget import contract
from modules.dalila_widget.models import (
    AccessRefused,
    IssuedKey,
    KeyRefused,
    SiteKey,
    ConversationRequest,
    LegacyChatRefusal,
    LegacyChatRequest,
    WidgetRequest,
)
from modules.dalila_widget.origins import normalize_origin
from modules.dalila_widget.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter()

_STATUS = {
    "missing_key": 401, "unknown_key": 401, "revoked_key": 401, "origin_not_allowed": 403, "rate_limited": 429,
    "limiter_unavailable": 503, "store_unavailable": 503,
}
# The origin was checked against the key before these refusals, so the browser may read them.
_ORIGIN_CHECKED = {"rate_limited", "limiter_unavailable"}


class _BodyTooLarge(Exception):
    pass


def _normalized(origin: str | None) -> str | None:
    if not origin:
        return None
    try:
        return normalize_origin(origin)
    except ValueError:
        return None


def _respond(shape: Literal["widget", "legacy"], status: int, reason: str | None, *, payload: Any = None,
             cors_origin: str | None = None, retry_after: int | None = None) -> JSONResponse:
    if reason is None:
        content = payload
    elif shape == "legacy":
        content = LegacyChatRefusal(error=reason).model_dump()
    else:
        content = {"error": reason}
    response = JSONResponse(content, status_code=status)
    response.headers["Vary"] = "Origin"
    if cors_origin is not None:
        response.headers["Access-Control-Allow-Origin"] = cors_origin
        response.headers["Access-Control-Expose-Headers"] = "Retry-After"
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    return response


async def _read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise _BodyTooLarge
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise _BodyTooLarge
    return bytes(body)


async def _handle(request: Request, shape: Literal["widget", "legacy"],
                  run: Callable[[Any], Any], parse: Callable[[Any], Any]) -> JSONResponse:
    origin = request.headers.get("origin")
    try:
        access = await run_in_threadpool(
            contract.authorize, key=request.headers.get("x-dalila-key"), origin=origin, mode=shape)
    except AccessRefused as refusal:
        cors = _normalized(origin) if refusal.reason in _ORIGIN_CHECKED else None
        return _respond(shape, _STATUS.get(refusal.reason, 503), refusal.reason, cors_origin=cors,
                        retry_after=refusal.retry_after if refusal.reason == "rate_limited" else None)
    except Exception as err:  # noqa: BLE001 - the type only: never the key, the origin or a connection string
        logger.warning("dalila_widget authorize failed: error=%s", type(err).__name__)
        return _respond(shape, 503, "store_unavailable")
    cors = access.origin

    try:
        raw = await _read_body(request, get_settings().max_body_bytes)
    except _BodyTooLarge:
        return _respond(shape, 413, "body_too_large", cors_origin=cors)
    try:
        model = parse(json.loads(raw))
    except (ValueError, ValidationError):
        return _respond(shape, 422, "invalid_request", cors_origin=cors)
    try:
        answer = await run_in_threadpool(run, model)
    except Exception as err:  # noqa: BLE001 - the type only: never the question or the key
        logger.warning("dalila_widget answer failed: error=%s", type(err).__name__)
        return _respond(shape, 503, "answer_unavailable", cors_origin=cors)
    return _respond(shape, 200, None, payload=answer.model_dump(mode="json"), cors_origin=cors)


def _preflight(request: Request) -> Response:
    allowed = contract.allowed_preflight_origin(request.headers.get("origin"))
    if allowed is None:
        return Response(status_code=403, headers={"Vary": "Origin"})
    return Response(status_code=204, headers={
        "Vary": "Origin",
        "Access-Control-Allow-Origin": allowed,
        "Access-Control-Allow-Methods": "POST",
        "Access-Control-Allow-Headers": "content-type, x-dalila-key",
        "Access-Control-Max-Age": "600",
    })


def _widget_request(data: Any) -> ConversationRequest:
    body = WidgetRequest.model_validate(data)
    return ConversationRequest(question=body.question, context=body.context, channel="widget")


@router.post("/dalila/widget/ask")
async def widget_ask(request: Request) -> JSONResponse:
    """Widget question: key in `X-Dalila-Key`, origin bound to the key. Answers are provisional."""
    return await _handle(request, "widget", contract.ask, _widget_request)


@router.options("/dalila/widget/ask")
def widget_ask_preflight(request: Request) -> Response:
    return _preflight(request)


@router.post("/carte/chatbot", description="Legacy chatbot format. to_confirm: assumed from the old log table.")
async def legacy_chatbot(request: Request) -> JSONResponse:
    """Legacy chatbot route (format to_confirm: inferred, no example available). Key required unless an admin
    flagged the key's origin as origin-only."""
    return await _handle(request, "legacy", contract.answer_legacy, LegacyChatRequest.model_validate)


@router.options("/carte/chatbot")
def legacy_chatbot_preflight(request: Request) -> Response:
    return _preflight(request)


# ---- admin console: site keys (roles are enforced by app.access; `by` always comes from the session) -------------

_KEY_STATUS = {
    "unknown_key": 404, "already_revoked": 409, "origin_taken": 409, "audit_unavailable": 503,
    "site_invalid": 422, "no_origin": 422, "too_many_origins": 422, "invalid_origin": 422,
    "rate_limit_out_of_range": 422,
}


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IssueKeyIn(_Body):
    site: str
    allowed_origins: list[str] = Field(max_length=50)
    rate_limit_per_minute: int | None = None


class LegacyOriginOnlyIn(_Body):
    enabled: bool
    rate_limit_per_minute: int | None = None


def _admin(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return user.id


def _refused(refusal: KeyRefused) -> HTTPException:
    return HTTPException(_KEY_STATUS.get(refusal.reason, 422), {"reason": refusal.reason})


@router.get("/dalila/widget/keys", response_model=list[SiteKey])
def list_keys() -> list[SiteKey]:
    """The site keys as admins see them: never the key itself and never its hash."""
    return contract.list_site_keys()


@router.post("/dalila/widget/keys")
def issue_key(body: IssueKeyIn, request: Request) -> JSONResponse:
    """Issue a key. The full key is in this answer and nowhere else, ever again: `Cache-Control: no-store`."""
    issued_by = _admin(request)
    try:
        issued: IssuedKey = contract.issue_site_key(site=body.site, allowed_origins=body.allowed_origins,
                                                    issued_by=issued_by,
                                                    rate_limit_per_minute=body.rate_limit_per_minute)
    except KeyRefused as refusal:
        raise _refused(refusal) from None
    return JSONResponse(issued.model_dump(mode="json"), status_code=201, headers={"Cache-Control": "no-store"})


@router.post("/dalila/widget/keys/{key_id}/revoke", response_model=SiteKey)
def revoke_key(key_id: str, request: Request) -> SiteKey:
    revoked_by = _admin(request)
    try:
        return contract.revoke_site_key(key_id=key_id, revoked_by=revoked_by)
    except KeyRefused as refusal:
        raise _refused(refusal) from None


@router.post("/dalila/widget/keys/{key_id}/legacy-origin-only", response_model=SiteKey)
def set_legacy_origin_only(key_id: str, body: LegacyOriginOnlyIn, request: Request) -> SiteKey:
    set_by = _admin(request)
    try:
        return contract.set_legacy_origin_only(key_id=key_id, enabled=body.enabled, set_by=set_by,
                                               rate_limit_per_minute=body.rate_limit_per_minute)
    except KeyRefused as refusal:
        raise _refused(refusal) from None
