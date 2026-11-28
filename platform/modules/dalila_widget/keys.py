"""Site keys: generation, hashing, issue, revoke, legacy switch and resolution. Pure functions with injected
collaborators (the store and the audit writer); no rate limit here.

`record_audit(action, details)` is called before the store changes; if it raises, nothing is stored.
"""
import hashlib
import hmac
import re
import secrets
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from modules.dalila_widget.models import (
    AccessRefused,
    IssuedKey,
    KeyRefused,
    KeyStore,
    SiteAccess,
    SiteKey,
    StoredKey,
)
from modules.dalila_widget.origins import normalize_origin

KEY_PREFIX = "dlw"
MIN_RATE, MAX_RATE = 1, 600
MAX_ORIGINS = 20
MAX_SITE_CHARS = 200

_KEY_ID = re.compile(r"^[0-9a-f]{12}$")
_SECRET = re.compile(r"^[A-Za-z0-9_-]+$")

AuditWriter = Callable[[str, dict], None]


class ResolvedAccess(SiteAccess):
    """A SiteAccess plus what the rate limit step needs: the limit and the bucket to count in."""
    origin_only: bool = False
    rate_limit_per_minute: int
    bucket: str


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> tuple[str, str, str]:
    """(full key, key_id, sha256 hex of the full key)."""
    key_id = secrets.token_hex(6)
    key = f"{KEY_PREFIX}_{key_id}_{secrets.token_urlsafe(32)}"
    return key, key_id, hash_key(key)


def parse_key(value: str | None) -> tuple[str, str] | None:
    """(key_id, secret) of a well-formed key, else None."""
    if not isinstance(value, str):
        return None
    parts = value.split("_", 2)  # the secret may itself contain underscores
    if len(parts) != 3 or parts[0] != KEY_PREFIX or not _KEY_ID.match(parts[1]) or not _SECRET.match(parts[2]):
        return None
    return parts[1], parts[2]


def _audit(record_audit: AuditWriter, action: str, details: dict) -> None:
    try:
        record_audit(action, details)
    except Exception as err:
        raise KeyRefused("audit_unavailable") from err


def _check_rate(value: int) -> None:
    if isinstance(value, bool) or not MIN_RATE <= value <= MAX_RATE:
        raise KeyRefused("rate_limit_out_of_range")


def issue(*, store: KeyStore, record_audit: AuditWriter, site: str, allowed_origins: list[str], issued_by: str,
          rate_limit_per_minute: int | None, default_rate_limit: int, now: datetime) -> IssuedKey:
    if not isinstance(site, str) or not 1 <= len(site) <= MAX_SITE_CHARS or not site.isprintable() \
            or not site.strip():
        raise KeyRefused("site_invalid")
    if len(allowed_origins) == 0:
        raise KeyRefused("no_origin")
    if len(allowed_origins) > MAX_ORIGINS:
        raise KeyRefused("too_many_origins")
    origins: list[str] = []
    for raw in allowed_origins:
        try:
            origin = normalize_origin(raw)
        except ValueError as err:
            raise KeyRefused("invalid_origin") from err
        if origin not in origins:
            origins.append(origin)
    limit = default_rate_limit if rate_limit_per_minute is None else rate_limit_per_minute
    _check_rate(limit)
    for origin in origins:  # early refusal so no audit event is written for a doomed issue
        if store.find_active_by_origin(origin) is not None:
            raise KeyRefused("origin_taken")
    key, key_id, digest = new_key()
    _audit(record_audit, "dalila_widget.key.issued", {"key_id": key_id, "site": site, "origins": len(origins)})
    record = StoredKey(
        key_id=key_id, site=site, allowed_origins=origins, rate_limit_per_minute=limit,
        issued_at=now, issued_by=issued_by, secret_sha256=digest,
    )
    store.insert(record)  # the store stays the authority on Rule K1
    return IssuedKey(key=key, record=SiteKey.model_validate(record.model_dump(exclude={"secret_sha256"})))


def _public(record: StoredKey) -> SiteKey:
    return SiteKey.model_validate(record.model_dump(exclude={"secret_sha256"}))


def _active(store: KeyStore, key_id: str) -> StoredKey:
    record = store.get(key_id)
    if record is None:
        raise KeyRefused("unknown_key")
    if record.revoked_at is not None:
        raise KeyRefused("already_revoked")
    return record


def revoke(*, store: KeyStore, record_audit: AuditWriter, key_id: str, revoked_by: str, now: datetime) -> SiteKey:
    record = _active(store, key_id)
    _audit(record_audit, "dalila_widget.key.revoked",
           {"key_id": key_id, "site": record.site, "origins": len(record.allowed_origins)})
    return _public(store.revoke(key_id, now, revoked_by))


def set_legacy_origin_only(*, store: KeyStore, record_audit: AuditWriter, key_id: str, enabled: bool, set_by: str,
                           rate_limit_per_minute: int | None, default_legacy_limit: int, now: datetime) -> SiteKey:
    record = _active(store, key_id)
    if rate_limit_per_minute is None:
        limit = min(default_legacy_limit, record.rate_limit_per_minute)
    else:
        _check_rate(rate_limit_per_minute)
        if rate_limit_per_minute > record.rate_limit_per_minute:
            raise KeyRefused("rate_limit_out_of_range")
        limit = rate_limit_per_minute
    stored_limit = limit if enabled else None
    _audit(record_audit, "dalila_widget.key.legacy_origin_only_set",
           {"key_id": key_id, "enabled": enabled, "limit": stored_limit})
    return _public(store.set_legacy_origin_only(key_id, enabled, stored_limit))


def _origin_or_none(origin: str | None) -> str | None:
    if origin is None:
        return None
    try:
        return normalize_origin(origin)
    except ValueError:
        return ""  # present but unusable: never matches a key


def resolve(*, store: KeyStore, key: str | None, origin: str | None,
            mode: Literal["widget", "legacy"]) -> ResolvedAccess:
    """Steps 1 and 2 of the authorization order, with Rule L1. Raises AccessRefused."""
    norm = _origin_or_none(origin)
    try:
        if key is None:
            return _resolve_without_key(store, norm, mode)
        parsed = parse_key(key)
        if parsed is None:
            raise AccessRefused("unknown_key")
        record = store.get(parsed[0])
    except AccessRefused:
        raise
    except Exception as err:
        raise AccessRefused("store_unavailable") from err
    if record is None or not hmac.compare_digest(hash_key(key), record.secret_sha256):
        raise AccessRefused("unknown_key")
    if record.revoked_at is not None:
        raise AccessRefused("revoked_key")
    if norm is None:
        if mode == "widget":
            raise AccessRefused("origin_not_allowed")
    elif norm not in record.allowed_origins:
        raise AccessRefused("origin_not_allowed")
    return ResolvedAccess(
        key_id=record.key_id, site=record.site, origin=norm or None,
        rate_limit_per_minute=record.rate_limit_per_minute, bucket=record.key_id,
    )


def _resolve_without_key(store: KeyStore, norm: str | None, mode: str) -> ResolvedAccess:
    if mode == "widget" or not norm:
        raise AccessRefused("missing_key")
    record = store.find_active_by_origin(norm)
    if record is None or not record.legacy_origin_only:
        raise AccessRefused("missing_key")
    return ResolvedAccess(
        key_id=record.key_id, site=record.site, origin=norm, origin_only=True,
        rate_limit_per_minute=record.legacy_origin_rate_limit_per_minute or record.rate_limit_per_minute,
        bucket=f"{record.key_id}:origin-only",
    )
