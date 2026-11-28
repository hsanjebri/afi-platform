import pytest

from modules.dalila_data import contract as data
from modules.dalila_tools import search
from modules.dalila_tools.models import GROUP_BY_VALUES, LotGroupInput, LotSearchInput
from modules.dalila_tools.tests.real import REAL, real_import  # noqa: F401  (fixture)

pytestmark = REAL


def test_search_on_the_real_import(real_import):
    result = search.search_lots(LotSearchInput(limit=200))
    excluded = sum(e.count for e in result.excluded)
    assert result.total + excluded <= real_import.rows["lots"]
    assert result.returned == len(result.lots) <= 200
    for lot in result.lots:
        assert ("lots", "lot_id", str(lot.lot_id)) in {(r.table, r.column, r.value) for r in lot.sources}
    assert result.data_version.run_id == real_import.run_id
    assert result.code_meanings == "undocumented"
    print(f"search: total={result.total} returned={result.returned} "
          f"excluded={ {e.reason: e.count for e in result.excluded} }")


@pytest.mark.parametrize("by", GROUP_BY_VALUES)
def test_grouping_on_the_real_import(real_import, by):
    grouping = search.group_lots(LotGroupInput(by=by))
    assert sum(g.lot_count for g in grouping.groups) == grouping.total_lots
    assert sum(len(g.lot_ids) for g in grouping.groups) == grouping.total_lots
    total = search.search_lots(LotSearchInput(limit=1)).total
    assert grouping.total_lots == total
    keys = [g.key for g in grouping.groups]
    assert keys == sorted(k for k in keys if k is not None) + ([None] if None in keys else [])
    print(f"group by {by}: total_lots={grouping.total_lots} groups={len(grouping.groups)} "
          f"excluded={ {e.reason: e.count for e in grouping.excluded} }")


def test_real_zone_grouping_names_only_visible_zones(real_import):
    grouping = search.group_lots(LotGroupInput(by="zone"))
    visible = {z.code for z in data.list_zones(visible_only=True)}
    assert {g.key for g in grouping.groups} <= visible
