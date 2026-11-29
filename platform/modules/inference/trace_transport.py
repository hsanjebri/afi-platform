"""The only way the Langfuse export reaches the network (#20): one allowed origin, nothing else.

The origin comes from settings (`LANGFUSE_HOST`). A request is refused unless its path stays under
`/api/public/` on that very origin: no other host, no redirect followed, no proxy, bounded time and size.
Errors carry a kind and a status, never a body, a header or a key.
"""
import base64
import http.client
from urllib.parse import urlsplit

from pydantic import SecretStr

ALLOWED_PREFIX = "/api/public/"
MAX_RESPONSE_BYTES = 1_048_576


class TransportError(Exception):
    """A request was refused or failed. Only a kind: `refused`, `connect`, `timeout`, `response`."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


class LangfuseTransport:
    def __init__(self, host: str, public_key: SecretStr, secret_key: SecretStr, *, timeout_s: float = 10.0) -> None:
        parts = urlsplit(host)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("the Langfuse host must be an http or https origin")
        self._scheme, self._hostname, self._port = parts.scheme, parts.hostname, parts.port
        self._base = parts.path.rstrip("/")
        self._timeout_s = timeout_s
        token = base64.b64encode(f"{public_key.get_secret_value()}:{secret_key.get_secret_value()}".encode())
        self._auth = "Basic " + token.decode("ascii")

    def __repr__(self) -> str:
        return f"LangfuseTransport(host={self._hostname!r})"

    def allows(self, target: str) -> bool:
        """True when `target` is a plain path under the public API: no scheme, no authority, no dot segments."""
        parts = urlsplit(target)
        return (not parts.scheme and not parts.netloc and not parts.fragment and target.startswith(ALLOWED_PREFIX)
                and ".." not in target and "\\" not in target)

    def post_json(self, target: str, body: bytes) -> tuple[int, bytes]:
        if not self.allows(target):
            raise TransportError("refused")
        cls = http.client.HTTPSConnection if self._scheme == "https" else http.client.HTTPConnection
        conn = cls(self._hostname, self._port, timeout=self._timeout_s)
        try:
            conn.request("POST", self._base + target, body=body, headers={
                "Authorization": self._auth, "Content-Type": "application/json"})
            response = conn.getresponse()
            data = response.read(MAX_RESPONSE_BYTES + 1)
            if len(data) > MAX_RESPONSE_BYTES:
                raise TransportError("response")
            return response.status, data  # a 3xx is returned as is and never followed
        except TransportError:
            raise
        except TimeoutError:
            raise TransportError("timeout") from None
        except OSError:
            raise TransportError("connect") from None
        except http.client.HTTPException:
            raise TransportError("response") from None
        finally:
            conn.close()
