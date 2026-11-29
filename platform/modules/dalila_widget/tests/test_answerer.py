from datetime import datetime, timezone
from decimal import Decimal

import pytest

from modules.dalila_data.contract import Zone
from modules.dalila_tools.contract import (
    AggregateRef, ConfigRef, CountSource, DataNotImported, DataVersion, KindProximity, LotFacts, LotSearchResult,
    LotSheet, ProximityResult, RowRef, SubjectNotFound, ZoneSheet,
)
from modules.dalila_widget import phrases
from modules.dalila_widget.answerer import DeterministicAnswerer
from modules.dalila_widget.models import (
    AggregateSource, ConversationRequest, PageContext, RowSource,
)

VERSION = DataVersion(run_id="run-1", content_digest="d", finished_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
CONFIG = ConfigRef(file="c.yaml", digest="x", status="to_confirm")


def _zone(code, fr, ar=None, visible=True):
    return Zone(code=code, name_fr=fr, name_ar=ar, visible=visible, sanitized=False, location_status="missing",
                has_outline=False)


def _lot_facts(lot_id, zone_code, number, area):
    return LotFacts(lot_id=lot_id, zone_code=zone_code, lot_number=number, area=area, area_column="area",
                    footprint_status="missing", sources=[RowRef(table="lots", column="lot_id", value=str(lot_id))])


def _zone_sheet(zone, lot_count=3, area_total=12345):
    row = CountSource(rows=[RowRef(table="zones", column="code", value=str(zone.code))])
    lots = CountSource(rows=[RowRef(table="lots", column="lot_id", value=str(i)) for i in (1, 2, 3)])
    citations = [{"field": "name_fr", "source": row}, {"field": "area_total", "source": row},
                 {"field": "lot_count", "source": lots}, {"field": "unit_price", "source": row}]
    return ZoneSheet(code=zone.code, name_fr=zone.name_fr, name_ar=zone.name_ar, area_total=area_total,
                     unit_price=777, sanitized=False, location_status="missing", has_outline=False,
                     lot_count=lot_count, outline_ok_count=0, citations=citations, data_version=VERSION,
                     config=CONFIG)


class FakeReads:
    def __init__(self, zones, lots=None, hidden=()):
        self.zones, self.lots, self.hidden = zones, lots or [], set(hidden)
        self.calls = []
        self.total_override = None
        self.raises = None

    def visible_zones(self):
        self.calls.append("visible_zones")
        return [z for z in self.zones if z.visible]

    def _zone(self, code):
        if self.raises:
            raise self.raises
        zone = next((z for z in self.zones if z.code == code), None)
        if zone is None or not zone.visible:
            raise SubjectNotFound("not_found")
        return zone

    def zone_sheet(self, zone_code):
        self.calls.append("zone_sheet")
        return _zone_sheet(self._zone(zone_code), lot_count=len([x for x in self.lots if x.zone_code == zone_code]))

    def lot_sheet(self, lot_id):
        self.calls.append("lot_sheet")
        if self.raises:
            raise self.raises
        lot = next((x for x in self.lots if x.lot_id == lot_id), None)
        if lot is None:
            raise SubjectNotFound("not_found")
        zone = self._zone(lot.zone_code)
        return LotSheet(lot=lot, zone=_zone_sheet(zone), data_version=VERSION, config=CONFIG)

    def search_lots(self, zone_code, limit):
        self.calls.append("search_lots")
        if self.raises:
            raise self.raises
        found = [x for x in self.lots if x.zone_code == zone_code]
        if zone_code in self.hidden or not any(z.code == zone_code and z.visible for z in self.zones):
            found = []
        shown = found[:limit]
        words = f"lots matching zone_code = {zone_code}"
        if not found or len(shown) < len(found):
            source = CountSource(aggregate=AggregateRef(table="lots", filter=words, count=len(found)))
        else:
            source = CountSource(rows=[RowRef(table="lots", column="lot_id", value=str(x.lot_id)) for x in shown])
        return LotSearchResult(lots=shown, total=len(found), total_source=source, returned=len(shown),
                               data_version=VERSION, config=CONFIG)

    def zone_proximity(self, zone_code):
        self.calls.append("zone_proximity")
        self._zone(zone_code)
        kinds = [
            KindProximity(kind="port", nearest_km=Decimal("12.5"),
                          sources=[RowRef(table="zone_amenities", column="id", value="9")]),
            KindProximity(kind="airport", unknown_reason="no_amenity",
                          absence_source=CountSource(aggregate=AggregateRef(
                              table="zone_amenities", filter="airport amenities of zone", count=0))),
            KindProximity(kind="station", nearest_km=Decimal("3")),
        ]
        return ProximityResult(subject_kind="zone", subject_id=zone_code, zone_code=zone_code, kinds=kinds,
                               data_version=VERSION, config=CONFIG)


def _req(question, language="fr", zone=None, lot=None):
    return ConversationRequest(question=question, context=PageContext(zone_code=zone, lot_id=lot, language=language),
                               channel="widget")


ZONES = [_zone(1, "Zone Gabès", "منطقة قابس"), _zone(2, "Sfax Nord", "صفاقس الشمالية"),
         _zone(3, "Hôtel Ménzel"), _zone(4, "Cachée", visible=False)]
LOTS = [_lot_facts(10, 1, "A1", 1500), _lot_facts(11, 1, "A2", None), _lot_facts(20, 2, "B1", 800)]


def _answerer(**kw):
    reads = FakeReads(ZONES, LOTS, **kw)
    return DeterministicAnswerer(reads), reads


def test_every_answer_provisional_and_named():
    answerer, _ = _answerer()
    for question in ("bonjour", "Zone Gabès", "lots de Zone Gabès", "distance Zone Gabès"):
        for language in ("fr", "ar", "en"):
            answer = answerer.answer(_req(question, language))
            assert answer.provisional is True
            assert answer.answerer == "deterministic-v1"
            assert answer.language == language


def test_lot_context_wins_over_zone_context():
    answerer, reads = _answerer()
    answer = answerer.answer(_req("lots de la zone Sfax Nord", zone=2, lot=10))
    assert reads.calls == ["lot_sheet"]
    assert "A1" in answer.text and "1 500" in answer.text and "Zone Gabès" in answer.text
    assert answer.sources == [RowSource(table="lots", column="lot_id", row="10", data_version=VERSION.finished_at.isoformat())]


def test_zone_context_wins_over_zone_named_in_question():
    answerer, reads = _answerer()
    answer = answerer.answer(_req("parle de Sfax Nord", zone=1))
    assert "Zone Gabès" in answer.text and "Sfax" not in answer.text
    assert "visible_zones" not in reads.calls


@pytest.mark.parametrize("question", ["Zone Gabès", "zone gabes", "ZONE GABÈS ?", "منطقة قابس", "مَنْطِقَةـ قابس"])
def test_zone_found_by_french_or_arabic_name_with_or_without_accents(question):
    answerer, _ = _answerer()
    answer = answerer.answer(_req(f"que sais-tu de {question}"))
    assert "Zone Gabès" in answer.text or "منطقة قابس" in answer.text
    assert answer.sources


def test_name_inside_a_longer_word_does_not_match():
    answerer, _ = _answerer()
    answer = answerer.answer(_req("Sfax Nordique"))
    assert answer.text == phrases.TEMPLATES["fr"]["help"]


def test_longest_match_wins():
    zones = [_zone(1, "Sfax"), _zone(2, "Sfax Nord")]
    answerer = DeterministicAnswerer(FakeReads(zones, []))
    answer = answerer.answer(_req("parle de Sfax Nord"))
    assert "Sfax Nord" in answer.text


def test_two_equal_length_matches_are_ambiguous_with_follow_ups():
    zones = [_zone(1, "Aaaa Bbbb", "ا"), _zone(2, "x", "ب"), _zone(3, "aaaa bbbb"), _zone(5, "aaaa bbbb"),
             _zone(6, "AAAA BBBB")]
    answerer = DeterministicAnswerer(FakeReads(zones, []))
    answer = answerer.answer(_req("aaaa bbbb ?"))
    assert answer.text == phrases.TEMPLATES["fr"]["ambiguous"]
    assert len(answer.follow_ups) == 3
    assert answer.sources == []


def test_same_zone_matching_by_both_names_is_not_ambiguous():
    zones = [_zone(1, "Nord", "Nord")]
    answer = DeterministicAnswerer(FakeReads(zones, [])).answer(_req("Nord"))
    assert answer.text != phrases.TEMPLATES["fr"]["ambiguous"]


@pytest.mark.parametrize("language,lots_q,prox_q,other_q", [
    ("fr", "quels lots", "distance du port", "parle-moi de la zone"),
    ("en", "which plots", "how near is the airport", "tell me about the zone"),
    ("ar", "ما هي المقاسم", "كم المسافة إلى الميناء", "حدثني عن المنطقة"),
])
def test_each_intent_picks_its_tool(language, lots_q, prox_q, other_q):
    for question, tool in ((lots_q, "search_lots"), (prox_q, "zone_proximity"), (other_q, "zone_sheet")):
        answerer, reads = _answerer()
        answerer.answer(_req(question, language, zone=1))
        assert reads.calls[0] == tool and "lot_sheet" not in reads.calls, (language, question)


def test_lots_answer_lists_numbers_and_areas():
    answerer, _ = _answerer()
    answer = answerer.answer(_req("lots", zone=1))
    assert "A1 (surface 1 500)" in answer.text and "A2" in answer.text
    assert [s.row for s in answer.sources] == ["10", "11"]
    assert all(isinstance(s, RowSource) for s in answer.sources)


def test_proximity_answer_lists_kinds_and_sources():
    answerer, _ = _answerer()
    answer = answerer.answer(_req("distance", "en", zone=1))
    assert "port: 12.5 km" in answer.text and "airport: not recorded" in answer.text and "station: 3 km" in answer.text
    kinds = {s.kind for s in answer.sources}
    assert kinds == {"row", "aggregate"}


def test_zone_answer_cites_only_the_facts_used():
    answerer, _ = _answerer()
    answer = answerer.answer(_req("zone", zone=1))
    assert "12 345" in answer.text
    assert [(s.table, s.row) for s in answer.sources if isinstance(s, RowSource)] == [
        ("zones", "1"), ("lots", "1"), ("lots", "2"), ("lots", "3")]


def test_no_zone_gives_help_with_three_follow_ups():
    answerer, reads = _answerer()
    for language in ("fr", "ar", "en"):
        answer = answerer.answer(_req("bonjour", language))
        assert answer.text == phrases.TEMPLATES[language]["help"]
        assert len(answer.follow_ups) == 3 and answer.sources == []
    assert "zone_sheet" not in reads.calls


def test_truncated_search_cites_aggregate():
    lots = [_lot_facts(100 + i, 1, f"L{i}", 10) for i in range(7)]
    answerer = DeterministicAnswerer(FakeReads(ZONES, lots))
    answer = answerer.answer(_req("lots", zone=1))
    assert len(answer.sources) == 1
    source = answer.sources[0]
    assert isinstance(source, AggregateSource)
    assert source.count == 7 and source.filter == "lots matching zone_code = 1"
    assert not any(isinstance(s, RowSource) for s in answer.sources)
    assert answer.text.count(";") == 4  # five lots listed


def test_empty_search_cites_aggregate():
    answerer, _ = _answerer()
    answer = answerer.answer(_req("lots", zone=3))  # visible zone, no lots
    assert answer.text == phrases.TEMPLATES["fr"]["neutral"]
    assert len(answer.sources) == 1 and isinstance(answer.sources[0], AggregateSource)
    assert answer.sources[0].count == 0


@pytest.mark.parametrize("language", ["fr", "ar", "en"])
def test_hidden_zone_and_unknown_zone_same_answer(language):
    # zone 4 exists in the data with visible=False and owns a lot; zone 999 is absent
    reads = FakeReads(ZONES, LOTS + [_lot_facts(40, 4, "H1", 900)])
    answerer = DeterministicAnswerer(reads)
    assert any(z.code == 4 and not z.visible for z in reads.zones) and not any(z.code == 999 for z in reads.zones)
    a = answerer.answer(_req("lots", language, zone=4))
    b = answerer.answer(_req("lots", language, zone=999))
    assert a.text == b.text and a.follow_ups == b.follow_ups
    # the empty search cites only a zero count, never a row; the filter words echo the code the caller sent
    for answer, code in ((a, 4), (b, 999)):
        assert len(answer.sources) == 1 and isinstance(answer.sources[0], AggregateSource)
        assert answer.sources[0].count == 0
        assert answer.sources[0].filter == f"lots matching zone_code = {code}"
        assert not any(isinstance(s, RowSource) for s in answer.sources)
    assert a.text == phrases.TEMPLATES[language]["neutral"]
    # SubjectNotFound, whatever its reason, gives the same text and no sources
    for reason in SubjectNotFound.REASONS:
        for question, kwargs in (("zone", {"zone": 4}), ("lots", {"lot": 10}), ("distance", {"zone": 1})):
            answerer, reads = _answerer()
            reads.raises = SubjectNotFound(reason)
            answer = answerer.answer(_req(question, language, **kwargs))
            assert answer.text == a.text
            assert answer.sources == []
            assert answer.follow_ups == a.follow_ups


@pytest.mark.parametrize("language", ["fr", "ar", "en"])
def test_hidden_zone_in_sheet_matches_unknown_zone_in_sheet(language):
    answerer, reads = _answerer()
    assert any(z.code == 4 and not z.visible for z in reads.zones) and not any(z.code == 999 for z in reads.zones)
    hidden = answerer.answer(_req("zone", language, zone=4))
    unknown = answerer.answer(_req("zone", language, zone=999))
    assert hidden.text == unknown.text and hidden.follow_ups == unknown.follow_ups
    assert hidden.sources == [] and unknown.sources == []
    assert hidden == unknown


def test_data_not_imported_has_no_sources():
    for question, kwargs in (("zone", {"zone": 1}), ("lots", {"zone": 1}), ("x", {"lot": 10})):
        answerer, reads = _answerer()
        reads.raises = DataNotImported()
        answer = answerer.answer(_req(question, "en", **kwargs))
        assert answer.text == phrases.TEMPLATES["en"]["not_imported"]
        assert answer.sources == [] and answer.provisional


def test_unmigrated_schema_answers_not_imported():
    answerer, reads = _answerer()
    reads.raises = RuntimeError("schema dalila_data is not migrated: run python -m kernel.migrations upgrade")
    answer = answerer.answer(_req("zone", "en", zone=1))
    assert answer.text == phrases.TEMPLATES["en"]["not_imported"]
    assert answer.sources == [] and answer.provisional


def test_other_runtime_errors_still_propagate():
    answerer, reads = _answerer()
    reads.raises = RuntimeError("connection reset")
    with pytest.raises(RuntimeError):
        answerer.answer(_req("zone", "en", zone=1))


def test_answer_never_contains_the_question_text():
    sentinel = "ZQXSENTINEL-7781"
    answerer, _ = _answerer()
    for language in ("fr", "ar", "en"):
        for extra in ("", " zone", " lots", " distance"):
            for kwargs in ({}, {"zone": 1}, {"zone": 99}, {"lot": 10}):
                answer = answerer.answer(_req(sentinel + extra, language, **kwargs))
                assert sentinel not in answer.model_dump_json()


def test_no_price_and_no_state_meaning_in_answers():
    answerer, _ = _answerer()
    for question, kwargs in (("zone", {"zone": 1}), ("lots", {"zone": 1}), ("x", {"lot": 10}), ("distance", {"zone": 1})):
        text = answerer.answer(_req(question, "en", **kwargs)).text
        assert "777" not in text
        for word in ("price", "prix", "available", "disponible", "sold", "state"):
            assert word not in text.lower()


def test_arabic_answer_uses_arabic_name_and_english_uses_french():
    answerer, _ = _answerer()
    assert "منطقة قابس" in answerer.answer(_req("zone", "ar", zone=1)).text
    assert "Zone Gabès" in answerer.answer(_req("zone", "en", zone=1)).text
