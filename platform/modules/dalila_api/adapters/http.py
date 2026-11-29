"""dalila_api HTTP adapter: REST and Server-Sent Events under /v1/dalila. The route only translates HTTP.

The key is read from `Authorization: Bearer`, the domain from the browser `Origin`; both go through
`contract.authorize`. Refusals carry a fixed code and, for a 429, the Retry-After the code computed. A model or
tool failure never gives a 500: the contract answers with a code-written reply, or the stream ends with `error`.
"""
import json
import logging
from collections.abc import Iterator

from fastapi import APIRouter, Depends, Header, Path, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from modules.dalila_api import contract
from modules.dalila_api.contract import AccessRefusal, ErrorBody, StreamEvent
from modules.dalila_api.models import ConverseReply, ConverseRequest, ResumeRequest
from modules.dalila_conversation.contract import CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/dalila/conversation", tags=["dalila_api"])

bearer = HTTPBearer(auto_error=False, description="Integrator key: `Bearer dik_<id>_<secret>`.")

_STATUS = {
    "no_key": 401, "bad_key": 401, "wrong_domain": 403, "missing_origin": 403, "scope": 403,
    "rate_limited": 429, "limiter_unavailable": 503,
}

_REFUSALS = {
    401: {"model": ErrorBody, "description": "no_key or bad_key"},
    403: {"model": ErrorBody, "description": "wrong_domain, missing_origin or scope"},
    429: {"model": ErrorBody, "description": "rate_limited with the code-computed Retry-After",
          "headers": {"Retry-After": {"schema": {"type": "integer"}}}},
    503: {"model": ErrorBody, "description": "limiter unavailable, or the answer could not be produced"},
}


def _key(credentials: HTTPAuthorizationCredentials | None) -> str | None:
    if credentials is None or credentials.scheme.lower() != "bearer":
        return None
    return credentials.credentials


def _refused(refusal: AccessRefusal) -> JSONResponse:
    body = ErrorBody(error=refusal.code, retry_after=refusal.retry_after)
    headers = {}
    if refusal.code in ("no_key", "bad_key"):
        headers["WWW-Authenticate"] = "Bearer"
    if refusal.code == "rate_limited" and refusal.retry_after is not None:
        headers["Retry-After"] = str(refusal.retry_after)
    return JSONResponse(body.model_dump(exclude_none=True), status_code=_STATUS.get(refusal.code, 403),
                        headers=headers)


def _authorize(request: Request, credentials: HTTPAuthorizationCredentials | None, *, scope: str = "conversation"):
    try:
        return contract.authorize(_key(credentials), request.headers.get("origin"), scope=scope)
    except AccessRefusal as refusal:
        log.info("dalila_api refused: code=%s path=%s", refusal.code, request.url.path)
        return _refused(refusal)


def _unavailable(error: str = "answer_unavailable") -> JSONResponse:
    return JSONResponse(ErrorBody(error=error).model_dump(exclude_none=True), status_code=503)


@router.post("", response_model=ConverseReply, responses=_REFUSALS)
def converse(request: Request, body: ConverseRequest,
             credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """One turn for an integrator key."""
    client = _authorize(request, credentials)
    if isinstance(client, JSONResponse):
        return client
    try:
        return contract.converse(client, body)
    except Exception as exc:  # noqa: BLE001 - the type only: never the text or the key
        log.warning("dalila_api converse failed: error=%s", type(exc).__name__)
        return _unavailable()


@router.post("/resume", response_model=ConverseReply, responses=_REFUSALS)
def resume(request: Request, body: ResumeRequest,
           credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """The current step of a conversation this integrator owns; never calls the model."""
    client = _authorize(request, credentials)
    if isinstance(client, JSONResponse):
        return client
    try:
        return contract.resume(client, body)
    except Exception as exc:  # noqa: BLE001
        log.warning("dalila_api resume failed: error=%s", type(exc).__name__)
        return _unavailable()


@router.delete("/{conversation_id}", status_code=204, responses=_REFUSALS)
def forget(request: Request, conversation_id: str = Path(pattern=CONVERSATION_ID_PATTERN),
           x_device_id: str = Header(pattern=DEVICE_ID_PATTERN),
           credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """Erase a conversation this integrator owns; another integrator's state is unreachable."""
    client = _authorize(request, credentials)
    if isinstance(client, JSONResponse):
        return client
    try:
        contract.forget(client, x_device_id, conversation_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("dalila_api forget failed: error=%s", type(exc).__name__)
        return _unavailable()
    return Response(status_code=204)


def _frames(events: Iterator[StreamEvent]) -> Iterator[str]:
    for event in events:
        yield f"event: {event.event}\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"


@router.post("/stream", response_class=StreamingResponse, responses={
    **_REFUSALS,
    200: {"content": {"text/event-stream": {}}, "description": "meta, delta, reply, done (or error)"},
})
def stream(request: Request, body: ConverseRequest,
           credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """The validated turn replayed as Server-Sent Events; `Cache-Control: no-store`."""
    client = _authorize(request, credentials)
    if isinstance(client, JSONResponse):
        return client
    try:
        events = contract.stream(client, body)
    except Exception as exc:  # noqa: BLE001
        log.warning("dalila_api stream setup failed: error=%s", type(exc).__name__)
        return _unavailable("stream_unavailable")
    return StreamingResponse(_frames(events), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
