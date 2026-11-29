"""Wire helpers shared by the HTTP adapters: status mapping, token counts, SSE framing, multipart.

Pure functions, no I/O. An error built here carries a kind and a status only: no body, header or
key can reach an exception message.
"""
import secrets
from collections.abc import Iterator
from typing import Any

from modules.inference.adapters.base import HttpResponse, ProviderError

MAX_BODY_BYTES = 4_194_304
MAX_EVENT_BYTES = 1_048_576


def invalid(status: int | None = None) -> ProviderError:
    return ProviderError("invalid_response", status)


def status_error(status: int) -> ProviderError:
    """401/403 auth, 408 timeout, 429 rate_limited, any 5xx (529 included) server, else client."""
    if status == 401 or status == 403:
        return ProviderError("auth", status)
    if status == 408:
        return ProviderError("timeout", status)
    if status == 429:
        return ProviderError("rate_limited", status)
    if 500 <= status <= 599:
        return ProviderError("server", status)
    return ProviderError("client", status)


def token_count(usage: Any, field: str) -> int:
    """A missing count is 0; a present one must be a non-negative integer."""
    if not isinstance(usage, dict) or field not in usage:
        return 0
    value = usage[field]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise invalid()
    return value


def sse_data(response: HttpResponse, status: int) -> Iterator[str]:
    """Yield the data of each complete event (terminated by a blank line), incrementally."""
    for _, data in sse_events(response, status):
        yield data


def sse_events(response: HttpResponse, status: int) -> Iterator[tuple[str | None, str]]:
    """Yield (event name or None, data) for each complete event that carries data."""
    buffer = b""
    for chunk in response.iter_bytes():
        buffer += chunk
        buffer = buffer.replace(b"\r\n", b"\n")
        while b"\n\n" in buffer:
            raw, buffer = buffer.split(b"\n\n", 1)
            lines = []
            name: str | None = None
            for line in raw.decode("utf-8").split("\n"):
                if line.startswith("data:"):
                    value = line[5:]
                    lines.append(value[1:] if value.startswith(" ") else value)
                elif line.startswith("event:"):
                    name = line[6:].strip()
            if lines:
                yield name, "\n".join(lines)
        if len(buffer) > MAX_EVENT_BYTES:
            raise invalid(status)


def multipart(fields: dict[str, str], file_field: str, filename: str, mime: str, data: bytes) -> tuple[str, bytes]:
    """A multipart/form-data body and its content type, with a random boundary absent from the parts."""
    while True:
        boundary = "afi-" + secrets.token_hex(16)
        marker = boundary.encode()
        if marker not in data and all(marker not in v.encode() for v in fields.values()):
            break
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
                 f"Content-Type: {mime}\r\n\r\n".encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return f"multipart/form-data; boundary={boundary}", b"".join(parts)
