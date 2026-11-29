"""dalila_widget service: providers (store, limiter, conversation port) and the facade the contract delegates to.

Tests monkeypatch the providers. Logs carry only key ids, reason codes and counts: never a question, a key or an origin.
"""
import logging
import time
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from threading import Lock
from typing import Any, Literal

from kernel.health import ModuleHealth
from modules.audit import contract as audit
from modules.dalila_widget import keys
from modules.dalila_widget.models import (
    AccessRefused,
    ConversationAnswer,
    ConversationPort,
    ConversationRequest,
    IssuedKey,
    KeyStore,
    LegacyChatRequest,
    LegacyChatResponse,
    RateLimiter,
    SiteAccess,
    SiteKey,
    SpokenConversationAnswer,
    SpokenConversationPort,
    SpokenConversationRequest,
)
from modules.dalila_widget.origins import normalize_origin
from modules.dalila_widget.phrases import PROVISIONAL_PREFIX
from modules.dalila_widget.settings import get_settings
from modules.guards import contract as guards

SCHEMA = "dalila_widget"

logger = logging.getLogger(__name__)

_memory_store: Any = None
_memory_limiter: Any = None
_port: ConversationPort | None = None
_lock = Lock()


@lru_cache(maxsize=1)
def _engine() -> Any:
    from modules.dalila_widget.adapters.sql import make_engine
    return make_engine()


def store() -> KeyStore:
    """The key store: one module-global memory store, or the SQL store on the module's own engine."""
    global _memory_store
    if get_settings().store == "memory":
        with _lock:
            if _memory_store is None:
                from modules.dalila_widget.store import MemoryKeyStore
                _memory_store = MemoryKeyStore()
            return _memory_store
    from modules.dalila_widget.adapters.sql import SqlKeyStore
    return SqlKeyStore(_engine())


def limiter() -> RateLimiter:
    """The rate limiter: Redis by default, one module-global memory limiter for the memory setting."""
    global _memory_limiter
    with _lock:
        if _memory_limiter is None:
            if get_settings().limiter == "memory":
                from modules.dalila_widget.limiter import MemoryLimiter
                _memory_limiter = MemoryLimiter(time.time)
            else:
                from kernel.config import get_settings as platform_settings
                from modules.dalila_widget.limiter import RedisLimiter
                _memory_limiter = RedisLimiter(platform_settings().redis_url, time.time)
        return _memory_limiter


def _default_port() -> ConversationPort:
    from modules.dalila_widget.answerer import DeterministicAnswerer
    from modules.dalila_widget.ports import ContractReads
    return DeterministicAnswerer(ContractReads())


def conversation_port() -> ConversationPort:
    with _lock:
        port = _port
    return port if port is not None else _default_port()


def use_conversation_port(port: ConversationPort | None) -> None:
    """Plug another conversation agent in; `None` restores the deterministic answerer."""
    global _port
    with _lock:
        _port = port


def _reset_for_tests() -> None:
    global _memory_store, _memory_limiter, _port
    with _lock:
        _memory_store = None
        _memory_limiter = None
        _port = None
    get_settings.cache_clear()
    _engine.cache_clear()


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


# ---- authorization ----------------------------------------------------------------------------------------------


def authorize(*, key: str | None, origin: str | None, mode: Literal["widget", "legacy"],
              now: datetime | None = None) -> SiteAccess:
    """Key and origin (keys.resolve), then the rate limit. Raises AccessRefused; a wrong origin spends no quota."""
    try:
        access = keys.resolve(store=store(), key=key, origin=origin, mode=mode)
    except AccessRefused as refusal:
        logger.info("dalila_widget refused: reason=%s mode=%s", refusal.reason, mode)
        raise
    try:
        decision = limiter().hit(access.bucket, access.rate_limit_per_minute)
    except AccessRefused as refusal:
        logger.warning("dalila_widget limiter refused: reason=%s key_id=%s", refusal.reason, access.key_id)
        raise
    except Exception as err:  # fail closed
        logger.warning("dalila_widget limiter failed: error=%s key_id=%s", type(err).__name__, access.key_id)
        raise AccessRefused("limiter_unavailable") from err
    if not decision.allowed:
        logger.info("dalila_widget rate limited: key_id=%s retry_after=%s", access.key_id, decision.retry_after)
        raise AccessRefused("rate_limited", retry_after=decision.retry_after)
    return SiteAccess(key_id=access.key_id, site=access.site, origin=access.origin)


def allowed_preflight_origin(origin: str | None) -> str | None:
    """The normalized origin when it is bound to some active key, else None. Never touches the rate limit."""
    if origin is None:
        return None
    try:
        norm = normalize_origin(origin)
        return norm if store().find_active_by_origin(norm) is not None else None
    except Exception:  # invalid origin, or the store is unreachable: no CORS header
        return None


# ---- answering ------------------------------------------------------------------------------------------------


def ask(request: ConversationRequest) -> ConversationAnswer:
    """Rule P1: the port only ever sees the redacted question. The widget channel goes to the installed port; the
    legacy channel always goes to the deterministic answerer, so `/carte/chatbot` never changes behaviour."""
    redacted = guards.redact_personal_data(request.question).text
    safe = ConversationRequest(question=redacted, context=request.context, channel=request.channel,
                               conversation_id=request.conversation_id)
    port = _default_port() if request.channel == "legacy" else conversation_port()
    return port.answer(safe)


def ask_spoken(request: SpokenConversationRequest) -> SpokenConversationAnswer | None:
    """Rule P1 for a spoken turn too: the port sees the redacted transcript. None when the installed port has no
    spoken path (the deterministic answerer has none)."""
    port = conversation_port()
    if not isinstance(port, SpokenConversationPort):
        return None
    redacted = guards.redact_personal_data(request.transcript).text
    safe = SpokenConversationRequest(transcript=redacted, context=request.context,
                                     conversation_id=request.conversation_id, consent_version=request.consent_version)
    return port.answer_spoken(safe)


def answer_legacy(request: LegacyChatRequest) -> LegacyChatResponse:
    from modules.dalila_widget.models import PageContext
    answer = ask(ConversationRequest(question=request.question, context=PageContext(language=request.lang),
                                     channel="legacy"))
    text = PROVISIONAL_PREFIX[answer.language] + answer.text if answer.provisional else answer.text
    return LegacyChatResponse(answer=text, lang=answer.language, session_id=request.session_id)


# ---- key management ---------------------------------------------------------------------------------------------


def _audit_writer(*, actor: str, at: datetime, key_id: str | None = None):
    def record_audit(action: str, details: dict) -> None:
        target_id = key_id or details.get("key_id", "unknown")
        audit.record(audit.AuditEvent(
            dedupe_key=f"dalila_widget:{action}:{target_id}:{uuid.uuid4().hex}",
            at=at, actor=actor, actor_kind="user", module="dalila_widget", action=action,
            target=f"dalila_widget:key:{target_id}", details=details,
        ))
    return record_audit


def issue_site_key(*, site: str, allowed_origins: list[str], issued_by: str,
                   rate_limit_per_minute: int | None = None, now: datetime | None = None) -> IssuedKey:
    at = _now(now)
    issued = keys.issue(
        store=store(), record_audit=_audit_writer(actor=issued_by, at=at), site=site,
        allowed_origins=allowed_origins, issued_by=issued_by, rate_limit_per_minute=rate_limit_per_minute,
        default_rate_limit=get_settings().default_rate_limit, now=at,
    )
    logger.info("dalila_widget key issued: key_id=%s origins=%d", issued.record.key_id, len(issued.record.allowed_origins))
    return issued


def revoke_site_key(*, key_id: str, revoked_by: str, now: datetime | None = None) -> SiteKey:
    at = _now(now)
    record = keys.revoke(store=store(), record_audit=_audit_writer(actor=revoked_by, at=at, key_id=key_id),
                         key_id=key_id, revoked_by=revoked_by, now=at)
    logger.info("dalila_widget key revoked: key_id=%s", key_id)
    return record


def set_legacy_origin_only(*, key_id: str, enabled: bool, set_by: str, rate_limit_per_minute: int | None = None,
                           now: datetime | None = None) -> SiteKey:
    at = _now(now)
    record = keys.set_legacy_origin_only(
        store=store(), record_audit=_audit_writer(actor=set_by, at=at, key_id=key_id), key_id=key_id,
        enabled=enabled, set_by=set_by, rate_limit_per_minute=rate_limit_per_minute,
        default_legacy_limit=get_settings().legacy_origin_rate_limit, now=at,
    )
    logger.info("dalila_widget legacy origin-only set: key_id=%s enabled=%s", key_id, enabled)
    return record


def list_site_keys() -> list[SiteKey]:
    return [keys._public(record) for record in store().list()]


def health() -> ModuleHealth:
    try:
        store().get("0" * 12)  # a read that proves the store answers
        return ModuleHealth(module="dalila_widget", status="ok", db_schema=SCHEMA,
                            details={"store": get_settings().store, "limiter": get_settings().limiter})
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="dalila_widget", status="down", db_schema=SCHEMA,
                            details={"error": type(e).__name__})
