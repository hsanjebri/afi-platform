"""Domain checks: the key names the hosts; a browser `Origin` must be one of them, exactly.

The Origin is never an identity and never a rate bucket: it only narrows where a browser may call from. A key
allowed to work without an Origin is for server-side SDKs, which send no `Origin`.
"""
from urllib.parse import urlsplit

from modules.identity.contract import IntegratorPolicy


def origin_host(value: str | None) -> str | None:
    """The lower-case host of a browser Origin, or None when it is absent, `null`, opaque or malformed."""
    if not value or not isinstance(value, str):
        return None
    if value.strip().lower() == "null" or "*" in value:
        return None
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or "@" in parts.netloc:
        return None
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    return host or None


def check(policy: IntegratorPolicy, origin: str | None) -> str | None:
    """The refusal code for this Origin, or None when it is acceptable.

    No Origin is accepted only when the policy says so (`allow_no_origin`, server-side SDK). A present but
    unusable Origin (`null`, malformed, another host) is always refused, even then.
    """
    if origin is None or not origin.strip():
        return None if policy.allow_no_origin else "missing_origin"
    host = origin_host(origin)
    if host is None or host not in policy.domains:
        return "wrong_domain"
    return None
