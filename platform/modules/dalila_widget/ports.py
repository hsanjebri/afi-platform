"""dalila_widget ports: what the deterministic answerer reads. The default goes through the two Dalila contracts only."""
from typing import Protocol

from modules.dalila_data import contract as dalila_data
from modules.dalila_data.contract import Zone
from modules.dalila_tools import contract as dalila_tools
from modules.dalila_tools.contract import LotSearchResult, LotSheet, ProximityResult, ZoneSheet


class DalilaReads(Protocol):
    """Reads of the Dalila domain. Raises `SubjectNotFound` and `DataNotImported` as `dalila_tools` does."""

    def lot_sheet(self, lot_id: int) -> LotSheet: ...

    def zone_sheet(self, zone_code: int) -> ZoneSheet: ...

    def search_lots(self, zone_code: int, limit: int) -> LotSearchResult: ...

    def zone_proximity(self, zone_code: int) -> ProximityResult: ...

    def visible_zones(self) -> list[Zone]: ...


class ContractReads:
    """The default reads: `dalila_tools.contract` and `dalila_data.contract`, nothing else."""

    def lot_sheet(self, lot_id: int) -> LotSheet:
        return dalila_tools.lot_sheet(lot_id=lot_id)

    def zone_sheet(self, zone_code: int) -> ZoneSheet:
        return dalila_tools.zone_sheet(zone_code=zone_code)

    def search_lots(self, zone_code: int, limit: int) -> LotSearchResult:
        return dalila_tools.search_lots(zone_code=zone_code, limit=limit)

    def zone_proximity(self, zone_code: int) -> ProximityResult:
        return dalila_tools.zone_proximity(zone_code=zone_code)

    def visible_zones(self) -> list[Zone]:
        return dalila_data.list_zones(visible_only=True)
