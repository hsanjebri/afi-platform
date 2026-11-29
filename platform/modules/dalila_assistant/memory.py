"""dalila_assistant memory: one `AssistantState` per (device, conversation), with idle expiry.

An unknown, expired, unreadable or other-device entry gives a fresh state with a **new** conversation id, so a
stale browser can never resume someone else's state. A store failure is logged by operation and exception class
only (never a key or a value) and swallowed: the turn runs from a fresh state and is never an error to the visitor.
"""
import logging
import re
import secrets

from kernel.config import get_settings
from modules.dalila_assistant.routes.base import AssistantState
from modules.dalila_assistant.settings import get_dalila_assistant_settings
from modules.dalila_assistant.store import AssistantStore, MemoryAssistantStore, RedisAssistantStore
from modules.dalila_conversation.contract import CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN

logger = logging.getLogger(__name__)

_memory_store: MemoryAssistantStore | None = None
_redis_store: RedisAssistantStore | None = None


def store() -> AssistantStore:
    global _memory_store, _redis_store
    settings = get_dalila_assistant_settings()
    if settings.store == "memory":
        if _memory_store is None:
            _memory_store = MemoryAssistantStore()
        return _memory_store
    if _redis_store is None:
        _redis_store = RedisAssistantStore(get_settings().redis_url, timeout_s=settings.timeout_s)
    return _redis_store


def reset() -> None:
    """Tests only: the next use starts from an empty store, whatever the previous test wrote."""
    global _memory_store, _redis_store
    _memory_store = None
    _redis_store = None


def _fresh() -> tuple[AssistantState, str]:
    return AssistantState(), secrets.token_hex(16)


def key(device_id: str, conversation_id: str) -> str:
    """The store key of one conversation; both ids are checked, a bad one raises `ValueError`."""
    if not re.fullmatch(DEVICE_ID_PATTERN, device_id):
        raise ValueError("invalid device id")
    if not re.fullmatch(CONVERSATION_ID_PATTERN, conversation_id):
        raise ValueError("invalid conversation id")
    return f"{device_id}:{conversation_id}"


def _warn(operation: str, exc: Exception) -> None:
    logger.warning("dalila assistant store %s failed: %s", operation, type(exc).__name__)


def begin(device_id: str, conversation_id: str | None) -> tuple[AssistantState, str]:
    """The state of this device and conversation, or a fresh state with a new id."""
    if conversation_id is None:
        return _fresh()
    try:
        full_key = key(device_id, conversation_id)
    except ValueError:
        return _fresh()
    try:
        raw = store().get(full_key)
    except Exception as exc:
        _warn("get", exc)
        return _fresh()
    if raw is None:
        return _fresh()
    try:
        return AssistantState.model_validate_json(raw), conversation_id
    except ValueError:
        logger.warning("dalila assistant store get returned an unreadable state")
        return _fresh()


def save(device_id: str, conversation_id: str, state: AssistantState) -> None:
    """Write the state under its key with the idle TTL; a bad id or a store failure is logged and swallowed."""
    try:
        full_key = key(device_id, conversation_id)
    except ValueError:
        return
    try:
        store().put(full_key, state.model_dump_json(), get_dalila_assistant_settings().ttl_s)
    except Exception as exc:
        _warn("put", exc)


def forget(device_id: str, conversation_id: str) -> None:
    """Erase the state under its key; an unknown key or a store failure is ignored."""
    try:
        full_key = key(device_id, conversation_id)
    except ValueError:
        return
    try:
        store().delete(full_key)
    except Exception as exc:
        _warn("delete", exc)
