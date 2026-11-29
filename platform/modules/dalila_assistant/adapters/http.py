"""dalila_assistant HTTP adapter: one free-text turn, one spoken turn and one forget, for a visitor not signed in.

The routes only translate HTTP to `contract.py` calls. A bad body gives 422 (Pydantic, values redacted by the app);
more than `ASSISTANT_CALLS_PER_MINUTE` turns from one device in a minute gives 429; a spoken turn without the voice
notice version in force gives 428; an unexpected failure gives 503, never 500.
"""
import logging
import threading
import time
from collections import deque

from fastapi import APIRouter, Header, Path, Response
from fastapi.responses import JSONResponse

from modules.dalila_assistant import contract
from modules.dalila_assistant.models import AssistantReply, AssistantRequest, SpokenAskRequest, SpokenAssistantReply
from modules.dalila_assistant.spoken import ConsentRequired
from modules.dalila_conversation.contract import CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN

log = logging.getLogger(__name__)

router = APIRouter(prefix="/dalila/assistant", tags=["dalila_assistant"])

ASSISTANT_CALLS_PER_MINUTE = 20


class _PerDevice:
    """A sliding one-minute window per device, in this process. The device id is chosen by the browser, so this is
    not a defence against a determined client: it keeps one page from spending the model quota in a loop."""

    def __init__(self, limit: int, window_s: float = 60.0, clock=time.monotonic):
        self.limit, self.window_s, self.clock = limit, window_s, clock
        self._calls: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            calls = self._calls.setdefault(key, deque())
            while calls and now - calls[0] >= self.window_s:
                calls.popleft()
            if len(calls) >= self.limit:
                return False
            calls.append(now)
            if len(self._calls) > 10_000:  # forget idle devices
                for idle in [k for k, v in self._calls.items() if not v]:
                    del self._calls[idle]
            return True

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()


DEVICE_LIMIT = _PerDevice(ASSISTANT_CALLS_PER_MINUTE)


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code})


def _failed(route: str, exc: Exception) -> JSONResponse:
    log.error("dalila_assistant %s failed: %s", route, type(exc).__name__)  # the type only: never the visitor's text
    return _error(503, "unavailable")


@router.post("", response_model=AssistantReply)
def ask(request: AssistantRequest):
    """One turn of Dalila's free-text assistant (public: the visitor has no session)."""
    if not DEVICE_LIMIT.allow(request.device_id):
        return _error(429, "rate_limited")
    try:
        return contract.ask(request)
    except Exception as exc:
        return _failed("ask", exc)


@router.post("/spoken", response_model=SpokenAssistantReply)
def ask_spoken(request: SpokenAskRequest, x_voice_consent: str | None = Header(None)):
    """One spoken turn (public): the transcript the screen showed, answered as typed text, then the same checked
    text spoken when a voice allows it. The consent header must name the voice notice version in force."""
    if not DEVICE_LIMIT.allow(request.device_id):
        return _error(429, "rate_limited")
    try:
        return contract.ask_spoken(request, consent_version=x_voice_consent)
    except ConsentRequired:
        return _error(428, "consent_required")
    except Exception as exc:
        return _failed("ask_spoken", exc)


@router.delete("/{conversation_id}", status_code=204)
def forget(conversation_id: str = Path(pattern=CONVERSATION_ID_PATTERN),
           x_device_id: str = Header(pattern=DEVICE_ID_PATTERN)) -> Response:
    """Erase the assistant state of a device and the guided state it points to; the header names the device."""
    try:
        contract.forget(x_device_id, conversation_id)
    except Exception as exc:
        return _failed("forget", exc)
    return Response(status_code=204)
