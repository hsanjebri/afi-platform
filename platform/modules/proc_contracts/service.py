"""proc_contracts implementation: picks the store (PostgreSQL or clean JSON files)."""
from typing import Protocol

from kernel.config import get_settings
from modules.proc_contracts.contract import PlanItem, TenderLot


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
