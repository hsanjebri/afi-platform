"""Both sheet tools on the real import: counts and shapes only, no name or value is printed."""
from collections import Counter

from modules.dalila_data import contract as data
from modules.dalila_tools import service, sheets
from modules.dalila_tools.models import LotSheetInput, ZoneSheet, ZoneSheetInput
from modules.dalila_tools.tests.real import REAL, real_import  # noqa: F401  (fixture)

pytestmark = REAL


def _spread(values):
    return f"min={min(values)} max={max(values)} total={sum(values)}" if values else "none"


def test_real_sheets_both_tools(real_import):
    config, _ = service.config()
    expected_fields = {n for n in ZoneSheet.model_fields if n not in sheets.NON_SCALAR_FIELDS}
    zones = data.list_zones(visible_only=True)
    counts: dict[str, list[int]] = {"services": [], "amenities": [], "documents": [], "lots": []}
    geodesic_known = 0
    reasons: Counter = Counter()
    aggregates = 0
    new_categories: set[str] = set()
    new_amenity_ids: set[int] = set()
    lot_sheets = 0
    for zone in zones:
        sheet = sheets.zone_sheet(ZoneSheetInput(zone_code=zone.code))
        assert sheet.code == zone.code and sheet.code_meanings == "undocumented"
        assert {c.field for c in sheet.citations} == expected_fields
        for item in sheet.citations:
            assert item.source.rows or item.source.aggregate is not None
            aggregates += item.source.aggregate is not None
        for count in sheet.lots_by_state:
            assert count.source.rows or count.source.aggregate is not None
            aggregates += count.source.aggregate is not None
        assert sum(c.count for c in sheet.lots_by_state) == sheet.lot_count
        counts["services"].append(len(sheet.services))
        counts["amenities"].append(len(sheet.amenities))
        counts["documents"].append(len(sheet.documents))
        counts["lots"].append(sheet.lot_count)
        new_categories |= {s.category for s in sheet.services if not s.known_category}
        new_amenity_ids |= {a.amenity_id for a in sheet.amenities if a.kind is None}
        for line in sheet.services:
            geodesic_known += line.straight_line.status == "known"
            reasons[line.straight_line.unknown_reason or "known"] += 1
        lots = sorted(data.list_lots(zone.code), key=lambda lot: lot.lot_id)
        if lots:
            by_lot = sheets.lot_sheet(LotSheetInput(lot_id=lots[0].lot_id))
            lot_sheets += 1
            assert by_lot.lot.lot_id == lots[0].lot_id and by_lot.zone == sheet.model_copy(
                update={"data_version": by_lot.zone.data_version})
            assert {s.sources[0].value for s in by_lot.services} == {s.sources[0].value for s in sheet.services}
            for line in by_lot.services:
                geodesic_known += line.straight_line.status == "known"
                reasons["lot:" + (line.straight_line.unknown_reason or "known")] += 1
    for name, values in counts.items():
        print(f"sheets {name} per zone: {_spread(values)}")
    print(f"sheets: {len(zones)} zone sheets, {lot_sheets} lot sheets, known geodesic facts={geodesic_known}, "
          f"aggregate citations={aggregates}, straight-line reasons={dict(sorted(reasons.items()))}")
    assert not new_categories, f"{len(new_categories)} service categories are not in services.categories"
    assert not new_amenity_ids, f"{len(new_amenity_ids)} amenity ids are not in amenities.kinds"
    assert set(config.amenities.kinds)  # the mapping is configured
