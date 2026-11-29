"""The Dalila client: REST calls and a Server-Sent Events iterator. Facts come from Dalila, never from this client.

The key is read from the argument or `DALILA_API_KEY`; it is never written to disk, a log or an exception message.
Errors carry the HTTP status and Dalila's fixed reason code; a 429 becomes `RateLimited` with the code-computed
`retry_after`.
"""
import json
import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

import httpx

from .models import ConverseReply, ConverseRequest, ResumeRequest

DEFAULT_BASE_URL = "https://dalila.afi.tn"


class DalilaError(Exception):
    """A refused call: HTTP status, fixed reason code and, for a 429, the Retry-After."""

    def __init__(self, status_code: int, code: str, retry_after: int | None = None) -> None:
        super().__init__(f"{status_code} {code}")
        self.status_code = status_code
        self.code = code
        self.retry_after = retry_after


class RateLimited(DalilaError):
    """429: the integrator's quota is spent; `retry_after` is computed by Dalila's code."""


@dataclass(frozen=True)
class StreamEvent:
    """One Server-Sent Event: `event` is meta, delta, reply, done or error."""

    event: str
    data: dict


def _refusal(response: httpx.Response) -> DalilaError:
    try:
        body = response.json()
        code = str(body.get("error", "http_error"))
        retry_after = body.get("retry_after")
    except ValueError:
        code, retry_after = "http_error", None
    if response.status_code == 429:
        return RateLimited(429, code, retry_after if isinstance(retry_after, int) else None)
    return DalilaError(response.status_code, code, retry_after if isinstance(retry_after, int) else None)


def _body(request) -> dict:
    return request.model_dump(mode="json", exclude_none=True) if hasattr(request, "model_dump") else dict(request)


class DalilaClient:
    """One integrator key, one base URL. Use it as a context manager to close the HTTP pool."""

    def __init__(self, api_key: str | None = None, *, base_url: str = DEFAULT_BASE_URL,
                 origin: str | None = None, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        key = api_key or os.environ.get("DALILA_API_KEY", "")
        if not key:
            raise ValueError("an integrator key is required (argument or DALILA_API_KEY)")
        headers = {"Authorization": f"Bearer {key}"}
        if origin is not None:
            headers["Origin"] = origin
        self._http = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, headers=headers,
                                  transport=transport)

    def __enter__(self) -> "DalilaClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _checked(self, response: httpx.Response) -> httpx.Response:
        if response.status_code >= 400:
            raise _refusal(response)
        return response

    def converse(self, request: ConverseRequest | Mapping) -> ConverseReply:
        response = self._checked(self._http.post("/v1/dalila/conversation", json=_body(request)))
        return ConverseReply.model_validate(response.json())

    def resume(self, request: ResumeRequest | Mapping) -> ConverseReply:
        response = self._checked(self._http.post("/v1/dalila/conversation/resume", json=_body(request)))
        return ConverseReply.model_validate(response.json())

    def forget(self, device_id: str, conversation_id: str) -> None:
        response = self._checked(self._http.delete(
            f"/v1/dalila/conversation/{conversation_id}", headers={"X-Device-Id": device_id}))
        if response.status_code != 204:
            raise DalilaError(response.status_code, "unexpected_status")

    def stream(self, request: ConverseRequest | Mapping) -> Iterator[StreamEvent]:
        """Iterate meta → delta → reply → done. A cut connection raises the HTTP error: no done is fabricated."""
        with self._http.stream("POST", "/v1/dalila/conversation/stream", json=_body(request)) as response:
            if response.status_code >= 400:
                response.read()
                raise _refusal(response)
            name: str | None = None
            data_lines: list[str] = []
            for line in response.iter_lines():
                if line == "":
                    if name is not None:
                        yield StreamEvent(name, json.loads("".join(data_lines) or "{}"))
                    name, data_lines = None, []
                elif line.startswith("event:"):
                    name = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[len("data:"):].strip())
            if name is not None:  # a last frame without its blank line
                yield StreamEvent(name, json.loads("".join(data_lines) or "{}"))
