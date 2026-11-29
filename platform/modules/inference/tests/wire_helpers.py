"""Stand-ins for the guarded HTTP client, shared by the provider adapter tests (no network)."""
import time
from collections.abc import Iterator

from modules.inference.adapters.base import Budget, ChatCall, ChatMessage

KEY = "sk-fake-test-key-0123456789"
BODY_MARKER = "BODY-MARKER-do-not-leak"
PROMPT_MARKER = "PROMPT-MARKER-do-not-leak"


class ScriptedResponse:
    def __init__(self, status: int = 200, body: bytes = b"", chunks: list[bytes] | None = None,
                 events: list[str] | None = None):
        self.status = status
        self.content_type = "application/json"
        self._body = body
        self._chunks = chunks if chunks is not None else []
        self.events = events if events is not None else []
        self.closed = False
        self.extensions: list[float] = []

    def header(self, name: str) -> str | None:
        return None

    def iter_bytes(self) -> Iterator[bytes]:
        for index, chunk in enumerate(self._chunks):
            self.events.append(f"chunk{index}")
            yield chunk

    def read(self, max_bytes: int) -> bytes:
        return self._body[:max_bytes]

    def extend_deadline(self, deadline: float) -> None:
        self.extensions.append(deadline)
        self.events.append("extend")

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> "ScriptedResponse":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class ScriptedHttp:
    def __init__(self, *responses: ScriptedResponse):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def post(self, url, headers, body, budget, *, require_local, read_headers=frozenset()):
        self.calls.append({"url": url, "headers": headers, "body": body, "budget": budget,
                           "require_local": require_local})
        return self.responses.pop(0)


def budget() -> Budget:
    return Budget(connect_s=1.0, read_s=1.0, deadline=time.monotonic() + 30)


def chat_call(**kw) -> ChatCall:
    base = dict(model_name="model-x", messages=[ChatMessage(role="user", content=PROMPT_MARKER)],
                max_tokens=50, temperature=0.0, priority="live")
    base.update(kw)
    return ChatCall(**base)


# every status boundary the adapters map: (status, expected kind, None = success)
STATUS_BOUNDARIES: list[tuple[int, str | None]] = [
    (299, None), (300, "client"), (399, "client"), (400, "client"), (401, "auth"), (403, "auth"),
    (408, "timeout"), (429, "rate_limited"), (499, "client"), (500, "server"), (503, "server"),
    (529, "server"), (599, "server"), (600, "client"),
]
