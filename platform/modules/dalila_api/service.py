"""dalila_api service: providers, authorization order, per-integrator device scope and the replaying SSE stream.

Logs carry key ids, refusal codes and counts only: never the key, the origin, the user's text or a model output.
"""
import hashlib
import logging
import time
from collections.abc import Iterator
from threading import Lock
from typing import Any

from kernel.health import ModuleHealth
from kernel.ratelimit import RateLimitUnavailable
from modules.dalila_api import domains
from modules.dalila_api.contract import AccessRefusal, StreamEvent
from modules.dalila_api.models import ConverseReply, ConverseRequest, ResumeRequest
from modules.dalila_api.settings import get_settings
from modules.dalila_conversation import contract as conversation
from modules.identity import contract as identity
from modules.identity.contract import ApiClient, NotAuthenticated

log = logging.getLogger(__name__)

_memory_limiter: Any = None
_lock = Lock()


def _reset_for_tests() -> None:
    """Tests only: the next use starts from an empty in-memory limiter."""
    global _memory_limiter
    with _lock:
        _memory_limiter = None
    get_settings.cache_clear()


def limiter():
    """Redis by default; one module-global memory limiter for the memory setting."""
    global _memory_limiter
    with _lock:
        if _memory_limiter is None:
            if get_settings().limiter == "memory":
                from kernel.ratelimit import MemoryLimiter
                _memory_limiter = MemoryLimiter(time.time)
            else:
                from kernel.config import get_settings as platform_settings
                from kernel.ratelimit import RedisLimiter
                _memory_limiter = RedisLimiter(platform_settings().redis_url,
                                               time.time, prefix="afi:dalila_api:v1:rate:")
        return _memory_limiter


def authorize(key: str | None, origin: str | None, *, scope: str = "conversation") -> ApiClient:
    """Fixed order: key, then domain, then scope, then rate. A refusal never spends another integrator's quota."""
    if key is None or not key.strip():
        raise AccessRefusal("no_key")
    try:
        client = identity.authenticate_api_key(key)
    except NotAuthenticated:
        raise AccessRefusal("bad_key") from None
    policy = client.policy
    if policy is None:  # identity already refuses this; keep the guard explicit for the caller
        raise AccessRefusal("bad_key")
    refusal = domains.check(policy, origin)
    if refusal is not None:
        log.info("dalila_api refused: code=%s key_id=%s", refusal, client.id)
        raise AccessRefusal(refusal)  # type: ignore[arg-type]
    if scope not in client.scopes:
        log.info("dalila_api refused: code=scope key_id=%s scope=%s", client.id, scope)
        raise AccessRefusal("scope")
    try:
        decision = limiter().hit(client.id, policy.rate_per_minute)
    except RateLimitUnavailable as exc:
        log.warning("dalila_api limiter unavailable: key_id=%s", client.id)
        raise AccessRefusal("limiter_unavailable") from exc
    except Exception as exc:  # fail closed whatever the limiter raises
        log.warning("dalila_api limiter failed: error=%s key_id=%s", type(exc).__name__, client.id)
        raise AccessRefusal("limiter_unavailable") from exc
    if not decision.allowed:
        log.info("dalila_api rate limited: key_id=%s retry_after=%s", client.id, decision.retry_after)
        raise AccessRefusal("rate_limited", retry_after=decision.retry_after)
    return client


def scoped_device_id(client: ApiClient, device_id: str) -> str:
    """A deterministic id unique to (integrator, device): one integrator cannot address another's state.

    A plain prefix would exceed the 64-character device id pattern, so the pair is hashed into 32 hex characters.
    """
    digest = hashlib.sha256(f"{client.id}:{device_id}".encode()).hexdigest()[:32]
    return f"{client.id}-{digest}"


def converse(client: ApiClient, request: ConverseRequest) -> ConverseReply:
    scoped = request.model_copy(update={"device_id": scoped_device_id(client, request.device_id)})
    reply = conversation.converse(scoped)
    log.info("dalila_api turn: key_id=%s step=%s outcome=%s", client.id, reply.step, reply.outcome)
    return reply


def resume(client: ApiClient, request: ResumeRequest) -> ConverseReply:
    scoped = request.model_copy(update={"device_id": scoped_device_id(client, request.device_id)})
    reply = conversation.resume(scoped)
    log.info("dalila_api resume: key_id=%s step=%s", client.id, reply.step)
    return reply


def forget(client: ApiClient, device_id: str, conversation_id: str) -> None:
    conversation.forget(scoped_device_id(client, device_id), conversation_id)
    log.info("dalila_api forget: key_id=%s", client.id)


def _chunks(text: str, size: int):
    for start in range(0, len(text), size):
        yield text[start:start + size]


def _events(reply: ConverseReply):
    yield StreamEvent(event="meta", data={"conversation_id": reply.conversation_id, "step": reply.step,
                                          "simulated": reply.simulated})
    for chunk in _chunks(reply.text, get_settings().stream_chunk_chars):
        yield StreamEvent(event="delta", data={"text": chunk})
    yield StreamEvent(event="reply", data=reply.model_dump(mode="json"))
    yield StreamEvent(event="done", data={"conversation_id": reply.conversation_id})


def stream(client: ApiClient, request: ConverseRequest) -> Iterator[StreamEvent]:
    """The whole validated turn, then the events. A failure after the first event ends with a typed error."""
    reply = converse(client, request)
    try:
        yield from _events(reply)
    except Exception as exc:  # noqa: BLE001 - the type only: no trace and no input text reach the client
        log.warning("dalila_api stream failed: error=%s key_id=%s", type(exc).__name__, client.id)
        yield StreamEvent(event="error", data={"code": "stream_failed"})


def health() -> ModuleHealth:
    return ModuleHealth(module="dalila_api", status="ok", db_schema=None,
                        details={"limiter": get_settings().limiter, "functions": ["authorize", "converse",
                                                                                 "resume", "forget", "stream"]})
