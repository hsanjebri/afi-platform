"""proc_execution in-memory store (the test suite and local runs without a database)."""
from __future__ import annotations

import threading

from modules.proc_execution.contract import Delivery


class MemoryDeliveryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: list[str] = []

    def add(self, delivery: Delivery) -> Delivery:
        with self._lock:
            stored = delivery.model_copy(update={"id": len(self._rows) + 1})
            self._rows.append(stored.model_dump_json())
            return Delivery.model_validate_json(self._rows[-1])

    def latest(self) -> dict[str, Delivery]:
        with self._lock:
            out: dict[str, Delivery] = {}
            for raw in self._rows:  # in insertion order: the last one wins
                d = Delivery.model_validate_json(raw)
                out[d.contract_ref] = d
            return out

    def history(self, ref: str) -> list[Delivery]:
        with self._lock:
            return [d for d in (Delivery.model_validate_json(r) for r in self._rows) if d.contract_ref == ref]

    def ping(self) -> dict:
        with self._lock:
            return {"store": "memory", "deliveries": len(self._rows)}
