import pytest

from modules.dalila_study.contract import StudyNotFound, StudyRequest
from modules.dalila_study.service import compose_study, use_source
from modules.dalila_study.tests import fakes
from modules.dalila_tools.contract import SubjectNotFound

TOOLS = {"zone_sheet", "lot_sheet", "rank_lots", "check_incentives", "amenity_kinds"}


def _lot_source(case: str) -> fakes.FakeSource:
    source = fakes.FakeSource()
    if case == "missing":
        source.lots = {}
    elif case == "no_zone":
        source.lots = {101: fakes.lot(101, None)}
    elif case == "unknown_zone":
        source.lots = {101: fakes.lot(101, 999)}
    elif case == "hidden_zone":
        source.zones = [fakes.zone(7, visible=False)]
    return source


def _refusal(source: fakes.FakeSource, request: StudyRequest) -> StudyNotFound:
    with use_source(source), pytest.raises(StudyNotFound) as raised:
        compose_study(request)
    return raised.value


@pytest.mark.parametrize("case", ["missing", "no_zone", "unknown_zone", "hidden_zone"])
def test_lot_reads_are_identical_whatever_the_reason(case):
    source = _lot_source(case)
    error = _refusal(source, StudyRequest(lot_id=101, lang="fr"))
    assert source.names == ["last_import", "list_zones", "get_lot"]
    assert source.arguments("list_zones") == {"visible_only": True}
    assert not TOOLS & set(source.names)
    reference = _lot_source("missing")
    assert str(error) == str(_refusal(reference, StudyRequest(lot_id=101, lang="fr")))


@pytest.mark.parametrize("case", ["missing", "hidden"])
def test_zone_reads_are_identical_whatever_the_reason(case):
    source = fakes.FakeSource()
    source.zones = [fakes.zone(7, visible=False)] if case == "hidden" else [fakes.zone(8)]
    error = _refusal(source, StudyRequest(zone_code=7, lang="fr"))
    assert source.names == ["last_import", "list_zones"]
    assert source.arguments("list_zones") == {"visible_only": True}
    reference = fakes.FakeSource(zones=[fakes.zone(8)])
    assert str(error) == str(_refusal(reference, StudyRequest(zone_code=7, lang="fr")))


def test_visible_subject_starts_with_the_same_reads():
    lot_source = fakes.FakeSource()
    with use_source(lot_source):
        compose_study(StudyRequest(lot_id=101, lang="fr"))
    assert lot_source.names[:3] == ["last_import", "list_zones", "get_lot"]
    assert lot_source.names[3] == "lot_sheet"
    zone_source = fakes.FakeSource()
    with use_source(zone_source):
        compose_study(StudyRequest(zone_code=7, lang="fr"))
    assert zone_source.names[:2] == ["last_import", "list_zones"]
    assert zone_source.names[2] == "zone_sheet"


@pytest.mark.parametrize("reason", SubjectNotFound.REASONS)
def test_tool_not_found_race_is_the_same_error(reason):
    source = fakes.FakeSource(raises={"lot_sheet": SubjectNotFound(reason)})
    error = _refusal(source, StudyRequest(lot_id=101, lang="fr"))
    assert str(error) == str(_refusal(_lot_source("missing"), StudyRequest(lot_id=101, lang="fr")))
    assert reason not in str(error) or reason == "not_found"
