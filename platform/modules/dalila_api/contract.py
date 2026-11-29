"""dalila_api contract: authorization, the four operations and the SSE envelope. Other modules use this file only.

`authorize` is the only door: key (identity), then domain, then scope, then rate. An Origin is never identity nor
a bucket. `stream` calls `converse` entire and replays the text the grounding gate validated: no raw model token
ever leaves.
"""
from collections.abc import Iterator
from typing import Literal

from kernel.health import ModuleHealth
from modules.dalila_api.models import (
    ConverseReply, ConverseRequest, ErrorBody, ResumeRequest, StreamEvent,
)
from modules.identity.contract import ApiClient

__all__ = [
    "SCHEMA", "AccessRefusal", "ApiClient", "ConverseReply", "ConverseRequest", "ErrorBody", "ResumeRequest",
    "StreamEvent", "authorize", "converse", "forget", "health", "resume", "stream",
]

SCHEMA = None  # owns no table: keys belong to identity, dialogue state to dalila_conversation

RefusalCode = Literal[
    "no_key", "bad_key", "wrong_domain", "missing_origin", "scope", "rate_limited", "limiter_unavailable",
]


class AccessRefusal(Exception):
    """A refusal that carries a fixed code; `retry_after` is computed by code, never by a model."""

    def __init__(self, code: RefusalCode, retry_after: int | None = None) -> None:
        super().__init__(code)
        self.code: RefusalCode = code
        self.retry_after = retry_after


def authorize(key: str | None, origin: str | None, *, scope: str = "conversation") -> ApiClient:
    """Resolve the key, check its domain for this Origin, its scope and its rate. Raises AccessRefusal."""
    from modules.dalila_api import service
    return service.authorize(key, origin, scope=scope)


def converse(client: ApiClient, request: ConverseRequest) -> ConverseReply:
    """One turn for this integrator, under its own device scope."""
    from modules.dalila_api import service
    return service.converse(client, request)


def resume(client: ApiClient, request: ResumeRequest) -> ConverseReply:
    """The current step of a conversation this integrator owns."""
    from modules.dalila_api import service
    return service.resume(client, request)


def forget(client: ApiClient, device_id: str, conversation_id: str) -> None:
    """Erase a conversation this integrator owns; another integrator's state is unreachable."""
    from modules.dalila_api import service
    return service.forget(client, device_id, conversation_id)


def stream(client: ApiClient, request: ConverseRequest) -> Iterator[StreamEvent]:
    """meta → delta → reply → done over the validated reply; a mid-stream failure ends with a typed error."""
    from modules.dalila_api import service
    return service.stream(client, request)


def health() -> ModuleHealth:
    """Configuration only: no key store probe, so /health does not degrade without Postgres."""
    from modules.dalila_api.settings import get_settings
    return ModuleHealth(module="dalila_api", status="ok", db_schema=SCHEMA,
                        details={"limiter": get_settings().limiter,
                                 "functions": ["authorize", "converse", "resume", "forget", "stream"]})
