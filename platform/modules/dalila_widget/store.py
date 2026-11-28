"""In-memory KeyStore: the twin of the SQL store, used by tests and the memory setting."""
import threading

from pydantic import AwareDatetime

from modules.dalila_widget.models import KeyRefused, StoredKey


class MemoryKeyStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys: dict[str, StoredKey] = {}

    def _active_holder(self, origin: str) -> StoredKey | None:
        for rec in self._keys.values():
            if rec.revoked_at is None and origin in rec.allowed_origins:
                return rec
        return None

    def insert(self, record: StoredKey) -> None:
        with self._lock:
            if record.key_id in self._keys:
                raise ValueError("key_id already stored")
            if record.revoked_at is None:
                for origin in record.allowed_origins:
                    if self._active_holder(origin) is not None:
                        raise KeyRefused("origin_taken")
            self._keys[record.key_id] = record

    def get(self, key_id: str) -> StoredKey | None:
        with self._lock:
            return self._keys.get(key_id)

    def _active_or_refuse(self, key_id: str) -> StoredKey:
        rec = self._keys.get(key_id)
        if rec is None:
            raise KeyRefused("unknown_key")
        if rec.revoked_at is not None:
            raise KeyRefused("already_revoked")
        return rec

    def revoke(self, key_id: str, at: AwareDatetime, by: str) -> StoredKey:
        with self._lock:
            rec = self._active_or_refuse(key_id)
            updated = rec.model_copy(update={"revoked_at": at, "revoked_by": by})
            self._keys[key_id] = updated
            return updated

    def list(self) -> list[StoredKey]:
        with self._lock:
            return sorted(self._keys.values(), key=lambda rec: rec.issued_at)

    def find_active_by_origin(self, origin: str) -> StoredKey | None:
        with self._lock:
            return self._active_holder(origin)

    def set_legacy_origin_only(self, key_id: str, enabled: bool, limit: int | None) -> StoredKey:
        with self._lock:
            rec = self._active_or_refuse(key_id)
            updated = rec.model_copy(
                update={"legacy_origin_only": enabled, "legacy_origin_rate_limit_per_minute": limit}
            )
            self._keys[key_id] = updated
            return updated
