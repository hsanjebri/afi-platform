"""Origin normalization: `scheme://host[:port]` only, https required except for local test hosts."""
import re
from urllib.parse import urlsplit

_HOST = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_LOCAL_HOSTS = ("localhost", "127.0.0.1")


def normalize_origin(value: str) -> str:
    """Return the canonical origin or raise ValueError."""
    if not isinstance(value, str) or not value or value != value.strip() or any(c.isspace() for c in value):
        raise ValueError("origin must be a non-empty string without spaces")
    if value.lower() == "null" or "*" in value:
        raise ValueError("origin must not be null or contain a wildcard")
    if "?" in value or "#" in value:
        raise ValueError("origin must not have a query or a fragment")
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise ValueError("origin scheme must be http or https")
    if parts.path not in ("", "/"):
        raise ValueError("origin must not have a path")
    if "@" in parts.netloc:
        raise ValueError("origin must not have user info")
    host = (parts.hostname or "").lower()
    if not _HOST.match(host):
        raise ValueError("origin host is invalid")
    try:
        port = parts.port
    except ValueError as err:
        raise ValueError("origin port is invalid") from err
    if scheme == "http" and host not in _LOCAL_HOSTS:
        raise ValueError("origin must use https")
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"
