"""Zone, governorate and directorate per tender (#51), synthetic objects and lots only.

The objects below are invented in AFI's wording ("المنطقة الصناعية ... من ولاية ..."); the zone names are
fictional. The real objects are checked by test_locations_afi.py (marked afi_data).
"""
from datetime import UTC, datetime

import pytest

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import LocationChange, LocationRejected
from modules.proc_contracts.locations import MAX_FIELD_CHARS, locate, normalise_field
from modules.proc_contracts.service import (
    LOCATION_NOTE_MAX, latest_locations, list_tenders, location_history, set_tender_location, with_location,
)
from modules.proc_contracts.tests.helpers import lot

WORKS = "أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"
SUPERVISION = "مهمة إدارة و تنسيق و مراقبة أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"
OFFICE = "اقتناء أثاث المكاتب بعنوان 2026"


# ---- what code reads from the object -------------------------------------------------
@pytest.mark.parametrize("text, zone, governorate", [
    (WORKS, "النخيل 03", "الواحة"),
    (SUPERVISION, "النخيل 03", "الواحة"),
    ("أشغال تكملة تهيئة المنطقة الصناعية الربوة 02  من ولاية السهل", "الربوة 02", "السهل"),
    # preposition "ب" removed, names that start with ب kept
    ("أشغال تهيئة المنطقة الصناعية برأس الوادي", "رأس الوادي", None),
    ("انجاز محطة بالمنطقة الصناعية بالقلعة 1 لإنتاج الطاقة", "القلعة 1", None),
    ("دراسة تهيئة المنطقة الصناعية بني زيتون (توسعة) من ولاية السهل", "بني زيتون", "السهل"),
    ("دراسة المنطقة الصناعية بن رمل", "بن رمل", None),
    # stops at "قسط", "للمرة", a bracket, a second "المنطقة"
    ("أشغال تهيئة المنطقة الصناعية الريحان قسط اول (50هك)", "الريحان", None),
    ("أشغال تكملة تهيئة المنطقة الصناعية الجبل توسعة للمرة الثالثة", "الجبل توسعة", None),
    ("أشغال بالمنطقة الصناعية الوادي الأخضر المنطقة الصناعية الوادي 2", "الوادي الأخضر", None),
    ("دراسة تهيئة المنطقة المنطقة الصناعية الساحل 5 من ولاية المدينة وبن النهر", "الساحل 5", "المدينة وبن النهر"),
    # plural form: two zones in one tender, kept together for the person to validate
    ("أشغال تركيز شبكة بالمناطق الصناعية الواحة2  و الواحة3", "الواحة2 و الواحة3", None),
    ("إنجاز أشغال بالمنطقة الصناعية الميناء من ولاية البحر للمرة الرابعة.", "الميناء", "البحر"),
    # tatweel and line breaks
    ("أشغال تهيئة المنطقـة الصناعيـة\nالسنابل 4", "السنابل 4", None),
    # no zone named: agency purchases, generic studies
    (OFFICE, None, None),
    ("دراسة تهيئة مناطق خضراء بالمناطق الصناعية", None, None),
    ("دراسة بناء محلين صناعيين بكل من الربوة والسهل", None, None),
    ("", None, None),
    (None, None, None),
])
def test_locate_reads_zone_and_governorate_from_the_object(text, zone, governorate):
    hint = locate(text)
    assert (hint.zone, hint.governorate) == (zone, governorate)


def test_locate_never_returns_more_than_four_words_of_zone():
    hint = locate("أشغال المنطقة الصناعية أ ب ج د ه و ز")
    assert hint.zone is not None and len(hint.zone.split()) == 4


def test_normalise_field_bounds():
    assert normalise_field("  الربوة   02 ") == "الربوة 02"
    assert normalise_field("   ") is None
    assert normalise_field(None) is None
    assert normalise_field("x" * MAX_FIELD_CHARS) == "x" * MAX_FIELD_CHARS
    with pytest.raises(ValueError):
        normalise_field("x" * (MAX_FIELD_CHARS + 1))


# ---- proposal vs validation ---------------------------------------------------------
def repo_with(*objects):
    return InMemoryRepository([lot(i + 1, "under_evaluation", object=o) for i, o in enumerate(objects)])


def change(n=1, **kw):
    return LocationChange(n=n, by=kw.pop("by", "u-officer"), confirmed=kw.pop("confirmed", True), **kw)


def test_unvalidated_tender_carries_the_proposal_and_no_directorate():
    repo = repo_with(WORKS, OFFICE)
    a, b = list_tenders(repo=repo)
    assert (a.zone, a.governorate, a.directorate, a.location_status) == ("النخيل 03", "الواحة", None, "proposed")
    assert (b.zone, b.governorate, b.directorate, b.location_status) == (None, None, None, "none")


def test_validation_wins_over_the_proposal_and_applies_to_every_lot():
    repo = InMemoryRepository([lot(7, "opened", lot_index=1, object=WORKS),
                               lot(7, "opened", lot_index=2, object=WORKS)])
    set_tender_location(change(7, zone="النخيل 3", governorate="الواحة", directorate="الإدارة الفنية"), repo)
    lots = list_tenders(repo=repo)
    assert [(t.id, t.zone, t.directorate, t.location_status) for t in lots] == [
        ("7.1", "النخيل 3", "الإدارة الفنية", "validated"), ("7.2", "النخيل 3", "الإدارة الفنية", "validated")]


def test_a_validated_empty_field_stays_empty():
    """The person decided the governorate is unknown: the proposal does not come back."""
    repo = repo_with(WORKS)
    set_tender_location(change(zone="النخيل 03", governorate=None), repo)
    (t,) = list_tenders(repo=repo)
    assert (t.zone, t.governorate, t.location_status) == ("النخيل 03", None, "validated")


def test_latest_validation_wins_and_history_keeps_every_row():
    repo = repo_with(WORKS)
    first = set_tender_location(change(directorate="الإدارة الفنية", note="à confirmer"), repo)
    second = set_tender_location(change(zone="النخيل 03", directorate="إدارة الدراسات", by="u-dg"), repo)
    (t,) = list_tenders(repo=repo)
    assert t.directorate == "إدارة الدراسات" and t.zone == "النخيل 03"
    history = location_history(1, repo)
    assert [h.id for h in history] == [first.id, second.id]
    assert history[0].note == "à confirmer" and history[1].validated_by == "u-dg"
    assert history[0].proposed_zone == "النخيل 03" and history[0].proposed_governorate == "الواحة"


def test_reimport_keeps_validations():
    repo = repo_with(WORKS)
    set_tender_location(change(directorate="الإدارة الفنية"), repo)
    repo.replace_all([lot(1, "opened", object=WORKS)], [])
    (t,) = list_tenders(repo=repo)
    assert t.directorate == "الإدارة الفنية" and t.location_status == "validated"


def test_latest_locations_is_by_id_not_by_list_order():
    repo = repo_with(WORKS)
    a = set_tender_location(change(directorate="أ"), repo)
    b = set_tender_location(change(directorate="ب"), repo)
    assert latest_locations([b, a])[1].directorate == "ب"


# ---- filters ------------------------------------------------------------------------
def test_filters_match_the_filled_in_values():
    repo = repo_with(WORKS, "دراسة تهيئة المنطقة الصناعية الربوة من ولاية السهل", OFFICE)
    set_tender_location(change(2, zone="الربوة", governorate="السهل", directorate="إدارة الدراسات"), repo)
    ids = lambda **kw: [t.n for t in list_tenders(repo=repo, **kw)]
    assert ids(zone="النخيل 03") == [1]
    assert ids(governorate="السهل") == [2]
    assert ids(directorate="إدارة الدراسات") == [2]
    assert ids(location_status="none") == [3]
    assert ids(location_status="proposed") == [1]
    assert ids(location_status="validated", status="under_evaluation") == [2]
    assert ids(zone="غير موجودة") == []
    assert ids() == [1, 2, 3]


# ---- rules for a person's change ----------------------------------------------------
def test_change_must_be_confirmed_by_a_named_person():
    repo = repo_with(WORKS)
    with pytest.raises(LocationRejected, match="confirmed"):
        set_tender_location(change(zone="النخيل 03", confirmed=False), repo)
    with pytest.raises(LocationRejected, match="by est obligatoire"):
        set_tender_location(change(zone="النخيل 03", by="   "), repo)
    assert repo.list_locations() == []


def test_unknown_tender_and_empty_first_validation_are_refused():
    repo = repo_with(WORKS)
    with pytest.raises(LocationRejected, match="inconnu"):
        set_tender_location(change(99, zone="X"), repo)
    with pytest.raises(LocationRejected, match="rien à valider"):
        set_tender_location(change(zone="  ", governorate=None), repo)
    assert repo.list_locations() == []


def test_clearing_a_validated_location_is_allowed_and_recorded():
    repo = repo_with(WORKS)
    set_tender_location(change(directorate="الإدارة الفنية"), repo)
    set_tender_location(change(note="erreur de saisie"), repo)       # every field empty: a deliberate clear
    (t,) = list_tenders(repo=repo)
    assert (t.zone, t.directorate, t.location_status) == (None, None, "validated")
    assert len(location_history(1, repo)) == 2


def test_length_limits():
    repo = repo_with(WORKS)
    set_tender_location(change(zone="z" * MAX_FIELD_CHARS, note="n" * LOCATION_NOTE_MAX), repo)
    with pytest.raises(LocationRejected, match="trop longue"):
        set_tender_location(change(zone="z" * (MAX_FIELD_CHARS + 1)), repo)
    with pytest.raises(LocationRejected, match="note trop longue"):
        set_tender_location(change(zone="z", note="n" * (LOCATION_NOTE_MAX + 1)), repo)
    assert len(repo.list_locations()) == 1


def test_values_are_normalised_and_the_time_is_kept():
    repo = repo_with(WORKS)
    now = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)
    saved = set_tender_location(change(zone="  النخيل   03 ", note="  vu sur plan  "), repo, now=now)
    assert (saved.zone, saved.note, saved.validated_at) == ("النخيل 03", "vu sur plan", now)


def test_with_location_is_pure():
    original = lot(1, "opened", object=WORKS)
    copy = with_location(original, None)
    assert original.location_status == "none" and copy.location_status == "proposed"
