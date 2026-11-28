"""Both proximity tools on the real import: counts and shapes only, no name or value is printed."""
from collections import Counter

from modules.dalila_data import contract as data
from modules.dalila_tools import proximity
from modules.dalila_tools.models import DISTANCE_KINDS, LotProximityInput, ZoneProximityInput
from modules.dalila_tools.tests.real import REAL, real_import  # noqa: F401  (fixture)

pytestmark = REAL


def test_real_proximity_both_tools(real_import):
    zones = data.list_zones(visible_only=True)
    known = Counter()
    several = Counter()
    reasons: dict[str, Counter] = {kind: Counter() for kind in DISTANCE_KINDS}
    lots_checked = 0
    for zone in zones:
        result = proximity.zone_proximity(ZoneProximityInput(zone_code=zone.code))
        assert result.scope == "zone" and result.zone_code == zone.code
        assert [k.kind for k in result.kinds] == list(DISTANCE_KINDS)
        for kind in result.kinds:
            if kind.nearest_km is not None:
                known[kind.kind] += 1
            if len(kind.facilities) > 1:
                several[kind.kind] += 1
            if kind.unknown_reason:
                reasons[kind.kind][kind.unknown_reason] += 1
            for facility in kind.facilities:
                fact = facility.distance
                if fact.status == "known":
                    assert fact.km is not None and fact.km >= 0 and fact.method == "as_recorded"
                    assert fact.sources and all(s.table == "zone_amenities" for s in fact.sources)
                else:
                    reasons[kind.kind][fact.unknown_reason] += 1
                assert fact.measured_from is None
        lots = sorted(data.list_lots(zone.code), key=lambda lot: lot.lot_id)
        if lots:
            by_lot = proximity.lot_proximity(LotProximityInput(lot_id=lots[0].lot_id))
            lots_checked += 1
            assert by_lot.scope == "zone" and by_lot.subject_kind == "lot" and by_lot.zone_code == zone.code
            assert by_lot.kinds == result.kinds
    print(f"proximity: {len(zones)} visible zones, {lots_checked} lots checked")
    for kind in DISTANCE_KINDS:
        print(f"proximity {kind}: known={known[kind]} several_facilities={several[kind]} "
              f"reasons={dict(sorted(reasons[kind].items()))}")
    assert lots_checked <= len(zones)
