"""proc_conversation service: the conversation turn (begin, save, forget) over a store, and health.

The store holds the JSON of a `ConversationState` under `{assistant}:{owner_id}:{conversation_id}` (the Redis store
adds the `afi:conversation:v1:` prefix). A store failure never fails a question: it is logged by operation and
exception class only, `begin` starts empty and `save` and `forget` do nothing.
"""
import logging
import re
import secrets

from kernel.config import get_settings
from kernel.health import ModuleHealth
from modules.proc_conversation.contract import (
    CONVERSATION_ID_PATTERN,
    OWNER_ID_PATTERN,
    Assistant,
    ConversationState,
    Turn,
)
from modules.proc_conversation.settings import get_conversation_settings
from modules.proc_conversation.store import ConversationStore, MemoryConversationStore, RedisConversationStore

logger = logging.getLogger(__name__)

_memory_store = None
_redis_store = None


def health(db_schema: str) -> ModuleHealth:
    return ModuleHealth(module="proc_conversation", status="ok", db_schema=db_schema,
                        details={"functions": ["read_cues", "mentions", "is_amount", "resolve", "begin", "save",
                                               "forget"]})


def _reset_memory_store() -> None:
    """Tests only: the next use starts from an empty in-memory store."""
    global _memory_store, _redis_store
    _memory_store = None
    _redis_store = None


def store() -> ConversationStore:
    global _memory_store, _redis_store
    settings = get_conversation_settings()
    if settings.store == "memory":
        if _memory_store is None:
            _memory_store = MemoryConversationStore()
        return _memory_store
    if _redis_store is None:
        _redis_store = RedisConversationStore(get_settings().redis_url, timeout_s=settings.timeout_s)
    return _redis_store


def key(assistant: Assistant, owner_id: str, conversation_id: str) -> str:
    if assistant not in ("briefing", "legal"):
        raise ValueError("unknown assistant")
    if not re.fullmatch(OWNER_ID_PATTERN, owner_id):
        raise ValueError("invalid owner id")
    if not re.fullmatch(CONVERSATION_ID_PATTERN, conversation_id):
        raise ValueError("invalid conversation id")
    return f"{assistant}:{owner_id}:{conversation_id}"


def _fresh_id() -> str:
    return secrets.token_urlsafe(16)


def _fresh_turn() -> Turn:
    return Turn(conversation_id=_fresh_id(), state=ConversationState(), continued=False)


def _warn(operation: str, exc: Exception) -> None:
    logger.warning("conversation store %s failed: %s", operation, type(exc).__name__)


def begin(assistant: Assistant, owner_id: str, conversation_id: str | None) -> Turn:
    if conversation_id is None or not re.fullmatch(OWNER_ID_PATTERN, owner_id):
        return _fresh_turn()
    try:
        full_key = key(assistant, owner_id, conversation_id)
    except ValueError:
        return _fresh_turn()
    try:
        raw = store().get(full_key)
    except Exception as exc:
        _warn("get", exc)
        return _fresh_turn()
    if raw is None:
        return _fresh_turn()
    try:
        state = ConversationState.model_validate_json(raw)
    except ValueError:
        logger.warning("conversation store get returned an unreadable state")
        return _fresh_turn()
    return Turn(conversation_id=conversation_id, state=state, continued=True)


def save(assistant: Assistant, owner_id: str, conversation_id: str, state: ConversationState) -> None:
    try:
        full_key = key(assistant, owner_id, conversation_id)
    except ValueError:
        return
    try:
        ttl_s = get_conversation_settings().ttl_minutes * 60
        store().put(full_key, state.model_dump_json(), ttl_s)
    except Exception as exc:
        _warn("put", exc)


def forget(assistant: Assistant, owner_id: str, conversation_id: str) -> None:
    try:
        full_key = key(assistant, owner_id, conversation_id)
    except ValueError:
        return
    try:
        store().delete(full_key)
    except Exception as exc:
        _warn("delete", exc)
