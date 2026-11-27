"""audit implementation: store choice, rules of the trail, health."""
from __future__ import annotations

import logging
import re
import threading
from typing import Protocol

from kernel.config import get_settings
from kernel.health import ModuleHealth
from modules.audit.contract import MAX_LIMIT, SCHEMA, AuditEvent, AuditRejected, AuditWriteFailed, check_event

logger = logging.getLogger(__name__)

_ID = re.compile(r"^[1-9][0-9]{0,18}$")
_MAX_ID = 2**63 - 1
_memory = None
_memory_lock = threading.Lock()


class AuditStore(Protocol):
    def append(self, event: AuditEvent) -> AuditEvent: ...
    def get(self, event_id: int) -> AuditEvent | None: ...
    def list(self, target: str | None, module: str | None, limit: int) -> list[AuditEvent]: ...
    def existing(self, keys: list[str]) -> set[str]: ...
    def ping(self) -> dict: ...


def _store_name() -> str:
    return get_settings().audit_store


def store() -> AuditStore:
    global _memory
    if _store_name() == "memory":
        with _memory_lock:
            if _memory is None:
                from modules.audit.adapters.memory import MemoryAuditStore
                _memory = MemoryAuditStore()
            return _memory
    from modules.audit.adapters.sql import SqlAuditStore
    return SqlAuditStore()


def _use(given: "AuditStore | None") -> AuditStore:
    return given if given is not None else store()


def _reset_memory_store() -> None:
    global _memory
    with _memory_lock:
        _memory = None


def record(event: AuditEvent, store: AuditStore | None = None) -> AuditEvent:
    """Append one event (BF18 and personal-data checks first); the stored entry if the key is already taken."""
    check_event(event)
    target_store = _use(store)
    try:
        return target_store.append(event)
    except AuditRejected:
        raise
    except Exception as e:  # the message can carry statement parameters: log the class name only
        error_type = type(e).__name__
        logger.warning("audit write failed: action=%s target=%s dedupe_key=%s error=%s",
                       event.action, event.target, event.dedupe_key, error_type)
        raise AuditWriteFailed(event.action, event.target, event.dedupe_key, error_type) from None


def get_event(event_id: str, store: AuditStore | None = None) -> AuditEvent | None:
    if not isinstance(event_id, str) or not _ID.match(event_id) or int(event_id) > _MAX_ID:
        return None
    target_store = _use(store)
    return target_store.get(int(event_id))


def list_events(target: str | None = None, *, module: str | None = None, limit: int = 100,
                store: AuditStore | None = None) -> list[AuditEvent]:
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    target_store = _use(store)
    return target_store.list(target, module, limit)


def existing_keys(keys: list[str], store: AuditStore | None = None) -> set[str]:
    if not keys:
        return set()
    target_store = _use(store)
    return target_store.existing(keys)


def health(store: AuditStore | None = None) -> ModuleHealth:
    name = _store_name()
    try:
        details = {"store": name, **{k: v for k, v in _use(store).ping().items() if k != "store"}}
        return ModuleHealth(module="audit", status="ok", db_schema=SCHEMA, details=details)
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="audit", status="down", db_schema=SCHEMA,
                            details={"store": name, "error": type(e).__name__})
