"""proc_contracts implementation: picks the store (PostgreSQL or clean JSON files)."""
from typing import Protocol

from kernel.config import get_settings
from kernel.health import ModuleHealth
from modules.proc_contracts.contract import SCHEMA, PlanItem, TenderLot


class Repository(Protocol):
    def list_lots(self) -> list[TenderLot]: ...
    def list_plan(self) -> list[PlanItem]: ...


def repository() -> Repository:
    if get_settings().tender_source == "json":
        from modules.proc_contracts.adapters.json_files import JsonRepository
        return JsonRepository()
    from modules.proc_contracts.adapters.sql import SqlRepository
    return SqlRepository()


def replace_all(lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, int]:
    from modules.proc_contracts.adapters.sql import SqlRepository
    return SqlRepository().replace_all(lots, plan)


def health() -> ModuleHealth:
    source = get_settings().tender_source
    try:
        lots = repository().list_lots()
        return ModuleHealth(module="proc_contracts", status="ok", db_schema=SCHEMA,
                            details={"source": source, "tender_lots": len(lots)})
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="proc_contracts", status="down", db_schema=SCHEMA,
                            details={"source": source, "error": type(e).__name__})


def record_event(event):
    raise NotImplementedError("planned in feat/j120-alerts")


def list_alerts(as_of, levels):
    raise NotImplementedError("planned in feat/j120-alerts")
