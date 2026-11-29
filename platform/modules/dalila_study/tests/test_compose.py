from decimal import Decimal

import pytest

from modules.dalila_study.contract import StudyNotFound, StudyRequest, StudyUnavailable
from modules.dalila_study.service import compose_study, use_source
from modules.dalila_study.tests import fakes
from modules.dalila_tools.contract import DataChanged, DataNotImported, SubjectNotFound

LOT = StudyRequest(lot_id=101, lang="fr")
ZONE = StudyRequest(zone_code=7, lang="fr")


def compose(source: fakes.FakeSource, request: StudyRequest = LOT):
    with use_source(source):
        return compose_study(request)


def test_lot_study_copies_lot_and_zone_facts():
    study = compose(fakes.FakeSource())
    assert study.subject == "lot"
    assert (study.lot.lot_id, study.lot.lot_number, study.lot.area, study.lot.number_masked) == (101, "A-12", 2500, False)
    zone = study.zone
    assert (zone.code, zone.name_fr, zone.name_ar, zone.name_masked) == (7, "Zone de Test", "منطقة الاختبار", False)
    assert (zone.area_total, zone.area_to_develop, zone.created_year) == (120000, 45000, 1998)
    assert (zone.sanitized, zone.sanitation_year, zone.lot_count, zone.direct_jobs) == (True, 2015, 14, 250)
    assert [(d.key, d.known, d.km) for d in study.proximity] == [
        ("port", True, Decimal("10.5")), ("airport", False, None), ("station", True, Decimal("3"))]
    assert study.amenities == ["water"]
    assert [(s.key, s.km) for s in study.services] == [("bank", Decimal("4.0"))]  # the lot's own services


def test_zone_study_has_no_lot():
    source = fakes.FakeSource()
    study = compose(source, ZONE)
    assert study.subject == "zone" and study.lot is None
    assert [(s.key, s.km) for s in study.services] == [("bank", Decimal("2.5"))]
    assert "lot_sheet" not in source.names
    assert study.ranking.subject_rank is None and study.ranking.subject_in_top is None


def test_not_imported():
    source = fakes.FakeSource(imported=None)
    with pytest.raises(StudyUnavailable) as raised:
        compose(source)
    assert raised.value.reason == "not_imported"
    assert source.names == ["last_import"]


def test_data_not_imported_error_maps_to_not_imported():
    source = fakes.FakeSource(raises={"zone_sheet": DataNotImported()})
    with pytest.raises(StudyUnavailable) as raised:
        compose(source, ZONE)
    assert raised.value.reason == "not_imported"


def test_data_changed_when_run_ids_differ():
    source = fakes.FakeSource(ranking=fakes.ranking_result(data_version_=fakes.data_version(run_id="other-run")))
    with pytest.raises(StudyUnavailable) as raised:
        compose(source)
    assert raised.value.reason == "data_changed"


def test_data_changed_when_import_run_differs_from_results():
    with pytest.raises(StudyUnavailable) as raised:
        compose(fakes.FakeSource(imported=fakes.import_report(run_id="newer-run")))
    assert raised.value.reason == "data_changed"


def test_data_changed_when_digests_differ():
    source = fakes.FakeSource(incentives=fakes.catalogue_result(data_version_=fakes.data_version(digest="other")))
    with pytest.raises(StudyUnavailable) as raised:
        compose(source)
    assert raised.value.reason == "data_changed"


def test_data_changed_error_maps_to_unavailable():
    with pytest.raises(StudyUnavailable) as raised:
        compose(fakes.FakeSource(raises={"rank_lots": DataChanged()}))
    assert raised.value.reason == "data_changed"


def test_not_migrated_maps_to_unavailable():
    source = fakes.FakeSource(raises={"last_import": RuntimeError("schema dalila_data is not migrated; run it")})
    with pytest.raises(StudyUnavailable) as raised:
        compose(source)
    assert raised.value.reason == "not_migrated"


def test_other_runtime_error_propagates():
    with pytest.raises(RuntimeError, match="boom"):
        compose(fakes.FakeSource(raises={"last_import": RuntimeError("boom")}))


def test_subject_not_found_from_a_tool_maps_to_not_found():
    with pytest.raises(StudyNotFound):
        compose(fakes.FakeSource(raises={"lot_sheet": SubjectNotFound("zone_hidden")}))


def _service_study(*lines):
    sheet = fakes.zone_sheet(services=list(lines))
    return compose(fakes.FakeSource(zone_sheets={7: sheet}), ZONE).services


def test_service_distance_prefers_recorded():
    line = fakes.service_line("bank", fakes.known("2"), fakes.known("9", "geodesic"))
    [service] = _service_study(line)
    assert (service.known, service.km, service.basis) == (True, Decimal("2"), "recorded")


def test_service_distance_falls_back_to_straight_line():
    line = fakes.service_line("bank", fakes.unknown(), fakes.known("9", "geodesic"))
    [service] = _service_study(line)
    assert (service.known, service.km, service.basis) == (True, Decimal("9"), "straight_line")


def test_service_distance_unknown():
    [service] = _service_study(fakes.service_line("bank"))
    assert (service.known, service.km, service.basis) == (False, None, "unknown")


def test_unknown_category_kept_unlabelled():
    line = fakes.service_line("strange-slug", fakes.known("2"), known_category=False)
    [service] = _service_study(line)
    assert service.key == "other" and service.known is True  # distance still printed; the slug is never copied


def test_ranking_scope_governorate_then_zone():
    source = fakes.FakeSource()
    study = compose(source, ZONE)
    assert source.arguments("rank_lots") == {"governorate_id": 11, "requested_area": None, "top": 20}
    assert study.ranking.scope == "governorate"
    source = fakes.FakeSource(zone_sheets={7: fakes.zone_sheet(governorate_id=None)})
    study = compose(source, ZONE)
    assert source.arguments("rank_lots") == {"zone_code": 7, "requested_area": None, "top": 20}
    assert study.ranking.scope == "zone"


def _ranking_for(ranks: list[int]):
    ranked = [fakes.ranked(rank) for rank in ranks]
    return fakes.FakeSource(ranking=fakes.ranking_result(ranked, candidates=40))


def test_subject_rank_in_and_out_of_top():
    for rank in (1, 20):
        ranked = [fakes.ranked(r) for r in range(1, 21)]
        ranked[rank - 1] = fakes.ranked(rank, fakes.lot_facts(lot_id=101))
        study = compose(fakes.FakeSource(ranking=fakes.ranking_result(ranked, candidates=40)))
        assert (study.ranking.subject_rank, study.ranking.subject_in_top) == (rank, True)
        assert len(study.ranking.rows) == 5
    study = compose(_ranking_for(list(range(1, 21))))
    assert (study.ranking.subject_rank, study.ranking.subject_in_top, study.ranking.candidates) == (None, False, 40)


@pytest.mark.parametrize("count", [0, 1, 5, 6])
def test_rows_capped_at_five(count):
    study = compose(_ranking_for(list(range(1, count + 1))), ZONE)
    assert [row.rank for row in study.ranking.rows] == list(range(1, min(count, 5) + 1))


def test_requested_area_passed_to_ranking_and_incentives():
    source = fakes.FakeSource()
    study = compose(source, StudyRequest(lot_id=101, lang="fr", requested_area=3000))
    assert source.arguments("rank_lots")["requested_area"] == 3000
    assert source.arguments("check_incentives") == {"area_needed": 3000, "zone_code": 7}
    assert study.ranking.requested_area == 3000


def test_incentives_empty_said_so():
    study = compose(fakes.FakeSource())
    assert study.incentives.empty is True and study.incentives.entries == []
    source = fakes.FakeSource(incentives=fakes.catalogue_result(
        [fakes.evaluation("A", "cited_rule"), fakes.evaluation("B", "to_confirm")]))
    study = compose(source)
    assert study.incentives.empty is False
    assert [(e.title_fr, e.to_confirm) for e in study.incentives.entries] == [("A", False), ("B", True)]


def test_synthetic_flag_from_source_sha256():
    assert compose(fakes.FakeSource(imported=fakes.import_report(synthetic=True))).synthetic_data is True
    assert compose(fakes.FakeSource()).synthetic_data is False


def test_weights_to_confirm_from_config_status():
    confirmed = compose(fakes.FakeSource(ranking=fakes.ranking_result(status="confirmed")))
    assert confirmed.ranking.weights_to_confirm is False and confirmed.ranking_simulated is False
    pending = compose(fakes.FakeSource(ranking=fakes.ranking_result(status="to_confirm")))
    assert pending.ranking.weights_to_confirm is True
    assert pending.ranking_simulated is True and pending.footer_simulated is False


def test_no_forbidden_field_reaches_the_study():
    source = fakes.FakeSource(
        ranking=fakes.ranking_result([fakes.ranked(1)], status="to_confirm"),
        imported=fakes.import_report(synthetic=True))
    for request in (LOT, ZONE):
        text = compose(source, request).model_dump_json()
        for forbidden in (fakes.SENTINEL, str(fakes.PRICE), str(fakes.RAW_CODE), fakes.RUN_ID):
            assert forbidden not in text
