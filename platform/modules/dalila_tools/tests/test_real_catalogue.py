from collections import Counter

from modules.dalila_data import contract as data
from modules.dalila_tools import catalogue
from modules.dalila_tools.models import ProjectProfileInput
from modules.dalila_tools.tests.real import REAL, real_import  # noqa: F401

pytestmark = REAL


def test_both_tools_run_on_every_visible_zone(real_import):  # noqa: F811
    zones = data.list_zones(visible_only=True)
    assert zones
    outcomes: Counter = Counter()
    for zone in zones:
        for tool in (catalogue.check_incentives, catalogue.qualify_project):
            result = tool(ProjectProfileInput(zone_code=zone.code))
            assert result.data_version is not None and result.data_version.run_id == real_import.run_id
            assert [(s.table, s.column) for s in result.sources] == [("zones", "code")]
            outcomes.update(e.outcome for e in result.evaluations)
            assert result.empty_reason == (
                "no_written_source" if not any(e.presented_as == "cited_rule" for e in result.evaluations) else None)
    print(f"zones={len(zones)} evaluations_by_outcome={dict(outcomes)}")
