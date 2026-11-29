import pytest

from modules.dalila_study import service
from modules.dalila_study.contract import StudyRequest, StudyUnavailable
from modules.dalila_study.service import compose_study, publishable, use_source
from modules.dalila_study.tests import fakes
from modules.guards.contract import GuardsUnavailable

ZONE = StudyRequest(zone_code=7, lang="fr")
LOT = StudyRequest(lot_id=101, lang="fr")
AR_NAME = "منطقة الاختبار"
AR_PERSON = "محمد بن علي"  # invented


def zone_study(name_fr: str | None, name_ar: str | None = AR_NAME):
    source = fakes.FakeSource(zone_sheets={7: fakes.zone_sheet(name_fr=name_fr, name_ar=name_ar)})
    with use_source(source):
        return compose_study(ZONE)


def assert_masked(study, *leaks: str):
    assert study.zone.name_masked is True
    assert study.zone.name_fr is None and study.zone.name_ar is None
    text = study.model_dump_json()
    for leak in leaks:
        assert leak not in text


def test_email_in_name_fr_is_masked():
    assert_masked(zone_study("Zone contact@example.org"), "contact@example.org", "example.org")


def test_phone_in_name_fr_is_masked():
    assert_masked(zone_study("Zone +216 71 234 567"), "234 567", "71 234")


def test_phone_followed_by_currency_is_masked():
    assert_masked(zone_study("Zone +216 71 234 567 TND"), "234 567", "216")


def test_cin_with_spaces_is_masked():
    assert_masked(zone_study("Zone 08 123 456"), "08 123 456", "123 456")


def test_arabic_name_with_identifier_is_masked():
    study = zone_study("Zone de Test", f"{AR_PERSON} 12345678")
    assert_masked(study, "12345678", AR_PERSON)
    assert study.zone.name_fr is None  # both names are dropped together, the clean one too


def test_arabic_indic_digits_count():
    assert_masked(zone_study("Zone ١٢٣٤٥٦"), "١٢٣٤٥٦")
    assert zone_study("Zone ١٢٣٤٥").zone.name_masked is False


@pytest.mark.parametrize("name,kept", [
    ("Zone 12345", True), ("Zone 123456", False), ("Zone 12.34.56", False), ("Zone (12) 34-56", False),
    ("Zone 12 ABC 3456", True), ("Zone 2001", True),
])
def test_digit_run_boundaries(name, kept):
    assert publishable(name) is kept
    assert zone_study(name).zone.name_masked is (not kept)


def test_leading_plus_and_slash_do_not_break_a_run():
    assert publishable("Zone +12345 6") is False
    assert publishable("Zone 123/456") is False
    assert publishable("Zone 12+3456") is True  # a plus inside the digits is not a separator


def test_lot_number_with_phone_is_masked():
    source = fakes.FakeSource(lot_sheets={101: fakes.lot_sheet(lot=fakes.lot_facts(lot_number="+216 71 234 567"))})
    with use_source(source):
        study = compose_study(LOT)
    assert study.lot.number_masked is True and study.lot.lot_number is None and study.lot.lot_id == 101
    assert "234 567" not in study.model_dump_json()


def test_ranked_row_names_are_scanned():
    leaky = fakes.lot_facts(
        lot_id=2001, lot_number="B-1", zone_name_fr="Zone contact@example.org", zone_name_ar=AR_NAME)
    number = fakes.lot_facts(lot_id=2002, lot_number="08 123 456")
    ranking = fakes.ranking_result([fakes.ranked(1, leaky), fakes.ranked(2, number), fakes.ranked(3)])
    with use_source(fakes.FakeSource(ranking=ranking)):
        study = compose_study(ZONE)
    first, second, third = study.ranking.rows
    assert first.zone_name_masked and first.zone_name_fr is None and first.zone_name_ar is None
    assert first.lot_number == "B-1"
    assert second.number_masked and second.lot_number is None and second.lot_id == 2002
    assert not (third.zone_name_masked or third.number_masked) and third.zone_name_fr == "Zone de Test"
    assert "example.org" not in study.model_dump_json() and "123 456" not in study.model_dump_json()


def test_clean_names_are_kept():
    for fr, ar in [
        ("Zone industrielle de Ben Arous", "المنطقة الصناعية ببن عروس"),
        ("Zone industrielle 2", AR_NAME),
        ("Zone Sfax (Nord) 12", "منطقة (ABC DEF) 12"),
    ]:
        zone = zone_study(fr, ar).zone
        assert (zone.name_fr, zone.name_ar, zone.name_masked) == (fr, ar, False)


def test_bidi_controls_removed_before_scan():
    zone = zone_study("Zone‪ Nord‬", "‏منطقة الاختبار‏").zone
    assert (zone.name_fr, zone.name_ar, zone.name_masked) == ("Zone Nord", AR_NAME, False)
    # a control character between digits does not hide a long run
    assert_masked(zone_study("Zone 123‎456"), "123", "456")


def test_guards_error_refuses_the_study(monkeypatch):
    def refuse(text, known_names=None):
        raise GuardsUnavailable("down")

    monkeypatch.setattr(service, "redact_personal_data", refuse)
    with pytest.raises(StudyUnavailable) as raised:
        zone_study("Zone de Test")
    assert raised.value.reason == "guards_unavailable"


def test_incentive_titles_are_scanned():
    leaky_phone = fakes.evaluation(title_fr="Prime +216 71 234 567")
    leaky_mail = fakes.evaluation(title_fr="Prime contact@example.org", presented_as="to_confirm")
    clean = fakes.evaluation(title_fr="Prime d'investissement")
    source = fakes.FakeSource(incentives=fakes.catalogue_result([leaky_phone, leaky_mail, clean]))
    with use_source(source):
        study = compose_study(ZONE)
    phone, mail, kept = study.incentives.entries
    for entry in (phone, mail):
        assert entry.title_masked is True and entry.title_fr is None and entry.title_ar is None
    assert mail.to_confirm is True
    assert (kept.title_masked, kept.title_fr, kept.title_ar) == (False, "Prime d'investissement", "حافز")
    text = study.model_dump_json()
    for leak in ("234 567", "example.org"):
        assert leak not in text
