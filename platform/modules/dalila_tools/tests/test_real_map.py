"""The map reads on the real AFI import (marker `dalila_dump`): visibility, every visible zone, footprint accounting.

These tests print no name, no value and no identifier of a zone: only counts and statuses. They skip cleanly when the
configured database holds no import.
"""
from modules.dalila_data import contract as data
from modules.dalila_tools import contract
from modules.dalila_tools.tests.real import REAL, real_import  # noqa: F401  (fixture)

pytestmark = REAL


def test_real_zone_markers_visible_only(real_import):
    markers = contract.zone_markers()
    codes = [marker.code for marker in markers.zones]
    assert codes and codes == sorted(codes)
    for marker in markers.zones:
        zone = data.get_zone(marker.code)
        assert zone is not None and zone.visible
        assert marker.sources[0].table == "zones"


def test_real_every_visible_zone_answers(real_import):
    for marker in contract.zone_markers().zones:
        zone_map = contract.zone_map(zone_code=marker.code)
        assert zone_map.sheet.code == marker.code and zone_map.data_version == zone_map.sheet.data_version
        lots = contract.zone_lots(zone_code=marker.code)
        assert lots.zone_code == marker.code
        if lots.lots:
            detail = contract.lot_detail(lot_id=lots.lots[0].lot_id)
            assert detail.proximity.scope == "zone" and detail.data_version == detail.sheet.data_version


def test_real_lot_footprint_join_accounts_for_every_footprint(real_import):
    for marker in contract.zone_markers().zones:
        lots = contract.zone_lots(zone_code=marker.code)
        footprints = data.lot_footprints(marker.code)
        matched = sum(len(lot.footprints) for lot in lots.lots)
        assert matched + len(lots.unmatched_footprints) == len(footprints)


def test_real_centre_only_when_ok(real_import):
    for marker in contract.zone_markers().zones:
        zone = data.get_zone(marker.code)
        assert marker.centre_status == zone.location_status
        assert marker.centre == (zone.location if zone.location_status == "ok" else None)
