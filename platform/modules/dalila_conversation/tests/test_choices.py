"""Buttons are built by code from the lots that exist: no empty governorate, no empty zone, every language."""
import pytest

from modules.dalila_conversation import choices
from modules.dalila_conversation.contract import LANGUAGES, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import labels, using, world


@pytest.fixture
def world_used():
    with using(world()) as fake:
        yield fake


def test_governorates_from_group_lots(world_used):
    keys = [option.key for option in choices.governorate_choices()]
    assert keys == ["governorate:10", "governorate:20"]
    assert [option.value for option in choices.governorate_choices()] == [10, 20]


def test_zone_choices_list_only_zones_with_lots(world_used):
    # the world holds a zone 4 without any lot: it never gets a button
    keys = [option.key for option in choices.zone_choices(20)]
    assert keys == ["zone:3", "zone:any"]


def test_zone_choices_include_any(world_used):
    last = choices.zone_choices(10)[-1]
    assert (last.key, last.value) == ("zone:any", None)


def test_labels_in_every_language(world_used):
    for option in [*choices.governorate_choices(), *choices.zone_choices(10), choices.restart_choice(),
                   *choices.lot_choices((1001, 1002))]:
        assert set(option.labels) == set(LANGUAGES)
        assert all(label.strip() for label in option.labels.values())
    zone = next(option for option in choices.zone_choices(10) if option.key == "zone:1")
    assert zone.labels["fr"] == "Zone du port"   # the recorded name, shown as data
    # no name is translated or invented: the Latin-script languages read the recorded name
    assert zone.labels["en"] == zone.labels["de"] == zone.labels["tr"] == "Zone du port"


def test_generic_labels_are_translated(world_used):
    assert choices.restart_choice().labels["en"] == "Restart"
    assert choices.restart_choice().labels["de"] == "Neu beginnen"
    any_zone = choices.zone_choices(10)[-1]
    assert (any_zone.labels["en"], any_zone.labels["de"], any_zone.labels["tr"]) == (
        "All zones", "Alle Zonen", "Tüm bölgeler")
    lot = choices.lot_choices((1001,))[0]
    assert (lot.labels["en"], lot.labels["de"], lot.labels["tr"]) == ("Lot 1001", "Grundstück 1001", "Parsel 1001")


def test_a_governorate_label_is_its_name(world_used):
    # names come from dalila_tools (#218): codes 10 and 20 of the dump are Kairouan and Sfax
    labels = [option.labels for option in choices.governorate_choices()]
    assert labels == [
        {"fr": "Kairouan", "ar": "القيروان", "en": "Kairouan", "de": "Kairouan", "tr": "Kairouan"},
        {"fr": "Sfax", "ar": "صفاقس", "en": "Sfax", "de": "Sfax", "tr": "Sfax"},
    ]


def test_a_governorate_without_a_name_keeps_its_code(world_used, monkeypatch):
    from modules.dalila_tools import contract as tools
    monkeypatch.setattr(tools, "governorate_names", lambda: {})
    first = choices.governorate_choices()[0]
    assert first.labels == {"fr": "Gouvernorat 10", "ar": "ولاية 10", "en": "Governorate 10",
                            "de": "Gouvernorat 10", "tr": "Vilayet 10"}


def test_no_zone_choice_without_a_governorate():
    with using(world()):
        assert choices.zone_choices(None) == []


def test_an_empty_ranking_offers_the_widening_path(world_used):
    state = DialogueState(step="ranked", governorate_id=10)
    keys = [option.key for option in choices.choices_for(state)]
    assert keys == ["zone:1", "zone:2", "flow:restart"]


def test_a_ranking_offers_its_lots_and_restart(world_used):
    state = DialogueState(step="ranked", governorate_id=10, shown_lot_ids=(1001, 1002, 1003))
    keys = [option.key for option in choices.choices_for(state)]
    assert keys == ["lot:1001", "lot:1002", "lot:1003", "flow:restart"]


def test_the_area_step_offers_only_the_restart(world_used):
    keys = [option.key for option in choices.choices_for(DialogueState(step="area", governorate_id=10))]
    assert keys == ["flow:restart"]


# ---- Arabic zone names (#219) ----

def _zones_world(*named):
    from modules.dalila_conversation.tests.conversation_helpers import FakeReads, lot
    from modules.dalila_data.contract import Zone
    zones = [Zone(code=code, name_fr=fr, name_ar=ar, governorate_id=10, visible=True, sanitized=False,
                  location_status="missing", has_outline=False) for code, fr, ar in named]
    return FakeReads([lot(code * 10, code) for code, _, _ in named], zones)


def test_the_arabic_label_is_the_arabic_name():
    with using(_zones_world((12, "Sidi Salem", "سيدي سالم"))):
        (zone, _any) = choices.zone_choices(10)
    assert zone.labels == labels("Sidi Salem", "سيدي سالم")


@pytest.mark.parametrize("fr,ar,labels", [
    ("Sidi Salem", None, labels("Sidi Salem", "Sidi Salem")),            # no Arabic name: the French one
    (None, "سيدي سالم", labels("سيدي سالم", "سيدي سالم")),                # no French name: the Arabic one
    (None, None, labels("Zone 12", "منطقة 12", tr="Bölge 12")),          # neither: the code label
])
def test_each_language_falls_back_to_the_other_then_to_the_code(fr, ar, labels):
    with using(_zones_world((12, fr, ar))):
        (zone, _any) = choices.zone_choices(10)
    assert zone.labels == labels
