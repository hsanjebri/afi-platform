"""All nine tools on the real import: counts and shapes only, no name or value is printed."""
from modules.dalila_data import contract as data
from modules.dalila_tools import contract
from modules.dalila_tools.tests.real import REAL, real_import  # noqa: F401  (fixture)

pytestmark = REAL


def _first_zone_and_lot():
    for zone in data.list_zones(visible_only=True):
        lots = data.list_lots(zone.code)
        if lots:
            return zone.code, min(lots, key=lambda lot: lot.lot_id).lot_id
    return None


def _size(result) -> int:
    for field in ("lots", "groups", "kinds", "ranked", "evaluations", "services"):
        if hasattr(result, field):
            return len(getattr(result, field))
    return 1


def test_real_all_tools(real_import):
    found = _first_zone_and_lot()
    assert found is not None, "the import holds no visible zone with a lot"
    zone_code, lot_id = found
    calls = {
        "search_lots": lambda: contract.search_lots(),
        "group_lots": lambda: contract.group_lots(by="zone"),
        "zone_proximity": lambda: contract.zone_proximity(zone_code=zone_code),
        "lot_proximity": lambda: contract.lot_proximity(lot_id=lot_id),
        "rank_lots": lambda: contract.rank_lots(),
        "zone_sheet": lambda: contract.zone_sheet(zone_code=zone_code),
        "lot_sheet": lambda: contract.lot_sheet(lot_id=lot_id),
        "check_incentives": lambda: contract.check_incentives(zone_code=zone_code),
        "qualify_project": lambda: contract.qualify_project(zone_code=zone_code),
    }
    assert set(calls) == {t.name for t in contract.TOOLS}
    for tool in contract.TOOLS:
        result = calls[tool.name]()
        assert isinstance(result, tool.output_model), tool.name
        assert result.data_version.run_id == real_import.run_id, tool.name
        print(f"{tool.name}: {_size(result)} item(s)")
