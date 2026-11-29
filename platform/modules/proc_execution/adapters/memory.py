"""proc_execution in-memory store (the test suite and local runs without a database)."""
from __future__ import annotations

import threading

from pydantic import TypeAdapter

from modules.proc_execution.contract import POST_AWARD_PHASES, Delivery, PhaseRecord, PhaseRejected

_PHASE_RECORD = TypeAdapter(PhaseRecord)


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


class MemoryPhaseStore:
    """The seven post-award phases (#68): one list per phase, ids counted per phase like a table's identity."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: dict[str, list[str]] = {phase: [] for phase in POST_AWARD_PHASES}

    def add(self, record: PhaseRecord) -> PhaseRecord:
        with self._lock:
            rows = self._rows[record.phase]
            # the unique indexes of signed_contracts and final_settlements
            if record.phase in ("contract", "final_settlement") and any(
                    _PHASE_RECORD.validate_json(r).contract_ref == record.contract_ref for r in rows):
                raise PhaseRejected("Cette phase est déjà enregistrée pour ce marché.")
            rows.append(record.model_copy(update={"id": len(rows) + 1}).model_dump_json())
            return _PHASE_RECORD.validate_json(rows[-1])

    def history(self, phase: str, contract_ref: str) -> list[PhaseRecord]:
        with self._lock:
            records = (_PHASE_RECORD.validate_json(r) for r in self._rows[phase])
            return [r for r in records if r.contract_ref == contract_ref]

    def ping(self) -> dict:
        with self._lock:
            return {"phases": {phase: len(rows) for phase, rows in self._rows.items()}}
