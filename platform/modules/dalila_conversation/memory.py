"""dalila_conversation memory: one `DialogueState` per (device, conversation), with idle expiry.

An unknown, expired or unreadable entry gives a fresh state with a **new** conversation id, so a stale browser
can never resume someone else's state. A store failure is logged by operation and exception class only and
swallowed: the turn runs from a fresh state and is never an error to the visitor.
"""
import logging
import re
import secrets

from kernel.config import get_settings
from modules.dalila_conversation.contract import (
    CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN, DialogueState,
)
from modules.dalila_conversation.settings import get_dalila_conversation_settings
from modules.dalila_conversation.store import DialogueStore, MemoryDialogueStore, RedisDialogueStore

logger = logging.getLogger(__name__)

_memory_store: MemoryDialogueStore | None = None
_redis_store: RedisDialogueStore | None = None


def store() -> DialogueStore:
    global _memory_store, _redis_store
    settings = get_dalila_conversation_settings()
    if settings.store == "memory":
        if _memory_store is None:
            _memory_store = MemoryDialogueStore()
        return _memory_store
    if _redis_store is None:
        _redis_store = RedisDialogueStore(get_settings().redis_url, timeout_s=settings.timeout_s)
    return _redis_store


def reset() -> None:
    """Tests only: the next use starts from an empty store, whatever the previous test wrote."""
    global _memory_store, _redis_store
    _memory_store = None
    _redis_store = None


def _fresh_id() -> str:
    return secrets.token_hex(16)


def _fresh() -> tuple[DialogueState, str]:
    return DialogueState(), _fresh_id()


def key(device_id: str, conversation_id: str) -> str:
    """The store key of one dialogue; both ids are checked, a bad one raises `ValueError`."""
    if not re.fullmatch(DEVICE_ID_PATTERN, device_id):
        raise ValueError("invalid device id")
    if not re.fullmatch(CONVERSATION_ID_PATTERN, conversation_id):
        raise ValueError("invalid conversation id")
    return f"{device_id}:{conversation_id}"


def _warn(operation: str, exc: Exception) -> None:
    logger.warning("dalila conversation store %s failed: %s", operation, type(exc).__name__)


def begin(device_id: str, conversation_id: str | None) -> tuple[DialogueState, str]:
    """The state of this device and conversation, or a fresh state with a new id."""
    if conversation_id is None or not re.fullmatch(CONVERSATION_ID_PATTERN, conversation_id):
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
        return DialogueState.model_validate_json(raw), conversation_id
    except ValueError:
        logger.warning("dalila conversation store get returned an unreadable state")
        return _fresh()


def save(device_id: str, conversation_id: str, state: DialogueState) -> None:
    """Write the state under its key; a store failure is logged and swallowed."""
    try:
        full_key = key(device_id, conversation_id)
    except ValueError:
        return
    try:
        store().put(full_key, state.model_dump_json(), get_dalila_conversation_settings().ttl_s)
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
        store().delete(f"term:{full_key}")
    except Exception as exc:
        _warn("delete", exc)


def remember_term(device_id: str, conversation_id: str, term: str) -> None:
    """Hold the last typed term of this conversation until the visitor picks a button (the learning loop's evidence).

    It lives under its own `term:` key with the dialogue's idle expiry, never inside `DialogueState`, which holds
    no text. A bad id or a store failure is ignored.
    """
    try:
        full_key = key(device_id, conversation_id)
    except ValueError:
        return
    try:
        store().put(f"term:{full_key}", term, get_dalila_conversation_settings().ttl_s)
    except Exception as exc:
        _warn("put term", exc)


def take_term(device_id: str, conversation_id: str) -> str | None:
    """The pending term, removed by reading it: one typed word is evidence for one button at most."""
    try:
        full_key = f"term:{key(device_id, conversation_id)}"
    except ValueError:
        return None
    try:
        term = store().get(full_key)
        if term is not None:
            store().delete(full_key)
    except Exception as exc:
        _warn("take term", exc)
        return None
    return term
