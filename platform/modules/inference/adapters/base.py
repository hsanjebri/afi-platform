"""The adapter port: what a provider adapter and its HTTP client look like to the service.

Errors carry a kind and an optional status, never free text: no prompt, reply or key can leak
through an exception message.
"""
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from types import TracebackType
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from modules.inference.contract import Priority, _PrivateModel

ErrorKind = Literal[
    "not_configured", "not_local", "tls", "connect", "timeout", "deadline", "rate_limited",
    "server", "auth", "client", "quota", "invalid_response", "unexpected",
    "scan_refused", "guard_refused", "guard_unavailable", "guard_skipped", "unsupported",
    "busy", "preempted",
]
# `busy` (queue wait over, no slot) is not retryable: the next model. `preempted` is handled by the
# backend limiter (the call is queued again, no attempt used), never by RETRYABLE.
RETRYABLE: frozenset[str] = frozenset({"connect", "timeout", "rate_limited", "server"})


class ProviderError(Exception):
    """A provider call failed. Only a kind and a status: no free-text message.

    `retry_after_s` is the delay a 429 asked for; it never appears in the text or the args.
    `cost_tnd` and `balance_tnd` carry what the provider charged and what it left on the account when
    it billed the request but the reply could not be used; they never appear in the text either."""

    def __init__(self, kind: ErrorKind, status: int | None = None, *, retry_after_s: float | None = None,
                 cost_tnd: Decimal | None = None, balance_tnd: Decimal | None = None):
        super().__init__(kind, status)
        self.kind = kind
        self.status = status
        self.retry_after_s = retry_after_s
        self.cost_tnd = cost_tnd
        self.balance_tnd = balance_tnd

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE

    def __str__(self) -> str:
        return self.kind if self.status is None else f"{self.kind} status={self.status}"


@dataclass(frozen=True)
class Budget:
    """Time allowed to one attempt: connect and read limits, and an absolute monotonic deadline."""

    connect_s: float
    read_s: float
    deadline: float
    abort: threading.Event | None = None  # set by the backend limiter to take the slot back (live call waiting)

    def remaining(self, now: float | None = None) -> float:
        return max(0.0, self.deadline - (time.monotonic() if now is None else now))

    def expired(self, now: float | None = None) -> bool:
        return self.remaining(now) <= 0.0


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCall(BaseModel):
    model_name: str
    messages: list[ChatMessage]
    max_tokens: int
    temperature: float
    top_logprobs: int | None = None
    priority: Priority
    require_local: bool = True
    request_options: dict[str, Any] = Field(default_factory=dict)  # merged without overriding reserved fields


class ChatReply(BaseModel):
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    top_logprobs: list[dict[str, float]] | None = None  # per generated token: token -> logprob


class StreamEvent(BaseModel):
    text: str = ""
    done: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None


class EmbedCall(BaseModel):
    model_name: str
    texts: list[str]
    dimensions: int
    priority: Priority
    require_local: bool = True


class EmbedReply(BaseModel):
    vectors: list[list[float]]
    input_tokens: int = Field(0, ge=0)


class HttpResponse(Protocol):
    status: int
    content_type: str | None

    def header(self, name: str) -> str | None:
        """A header the caller asked for in `read_headers`; None otherwise. Never logged."""

    def iter_bytes(self) -> Iterator[bytes]: ...

    def read(self, max_bytes: int) -> bytes: ...

    def extend_deadline(self, deadline: float) -> None:
        """Move the response's deadline later, never earlier."""

    def close(self) -> None: ...

    def __enter__(self) -> "HttpResponse": ...

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None: ...


class HttpClient(Protocol):
    def post(self, url: str, headers: dict[str, str], body: bytes, budget: Budget, *,
             require_local: bool, read_headers: frozenset[str] = frozenset()) -> HttpResponse: ...


class Adapter(Protocol):
    def chat(self, call: ChatCall, budget: Budget) -> ChatReply: ...

    def chat_stream(self, call: ChatCall, budget: Budget, *, stream_deadline: float) -> Iterator[StreamEvent]: ...

    def embed(self, call: EmbedCall, budget: Budget) -> EmbedReply: ...

    def close(self) -> None: ...


class TranscribeCall(BaseModel):
    model_name: str
    audio: bytes = Field(repr=False)
    mime_type: str
    language: str | None = None
    priority: Priority
    require_local: bool = True


class TranscribeReply(BaseModel):
    text: str = Field(repr=False)
    language: str | None = None
    audio_ms: int = 0


class SpeakCall(BaseModel):
    model_name: str
    text: str = Field(repr=False)
    language: str
    voice: str | None = None
    priority: Priority
    require_local: bool = True


class SpeakReply(BaseModel):
    audio: bytes = Field(repr=False)
    mime_type: str
    cost_tnd: Decimal | None = Field(None, ge=0)      # parsed from the provider's cost header
    balance_tnd: Decimal | None = Field(None, ge=0)   # parsed from the provider's balance header


class SpeechAdapter(Protocol):
    def check_speak(self, language: str, voice: str | None) -> None:
        """Refuse a locale or a voice this provider cannot speak, with `client`, before any I/O."""

    def transcribe(self, call: TranscribeCall, budget: Budget) -> TranscribeReply: ...

    def speak(self, call: SpeakCall, budget: Budget) -> SpeakReply: ...

    def close(self) -> None: ...


class ImageCall(_PrivateModel):
    model_name: str
    image: bytes = Field(repr=False)
    image_sha256: str
    mime_type: str
    instruction: str
    max_tokens: int
    priority: Priority
    require_local: bool = True
    request_options: dict[str, Any] = Field(default_factory=dict)


class ImageReply(_PrivateModel):
    text: str = Field(repr=False)
    input_tokens: int = Field(0, ge=0)
    output_tokens: int = Field(0, ge=0)


class VisionAdapter(Protocol):
    def read_image(self, call: ImageCall, budget: Budget) -> ImageReply: ...

    def close(self) -> None: ...
