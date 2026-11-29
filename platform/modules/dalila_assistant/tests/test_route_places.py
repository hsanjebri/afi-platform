"""Place routes: only the public study PDF fields reach a visitor (R4), comparison, next lot, refusals, languages."""
import re
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.dalila_assistant.models import TableBlock
from modules.dalila_assistant.routes import definition, places
from modules.dalila_assistant.routes.base import AssistantState, RouteCall, RouteContext
from modules.dalila_tools.contract import (
    AmenityLine, ConfigRef, DataNotImported, DataVersion, DistanceFact, DocumentLine, FacilityDistance,
    KindProximity, LotFacts, LotSheet, ProximityResult, RowRef, ServiceLine, SubjectNotFound, ZoneSheet)

SENTINEL = "SENTINELXQZ"
NUMERIC_SENTINEL = 918273   # a price: never in the allowlist
LOT_IDS = (4101, 4102, 4103, 4104)   # database ids: never shown to a person
FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)
ARABIC = re.compile("[؀-ۿ]")


def _row() -> RowRef:
    return RowRef(table="zones", column=SENTINEL, value=SENTINEL)


def _version(run: str = "run-1") -> DataVersion:
    return DataVersion(run_id=run, content_digest="digest-1", finished_at=FINISHED)


def _config() -> ConfigRef:
    return ConfigRef(file=f"{SENTINEL}.yaml", digest=SENTINEL, status="confirmed")


def _known(km: str) -> DistanceFact:
    return DistanceFact(status="known", km=Decimal(km), method="as_recorded", recorded_source=SENTINEL,
                        recorded_unit=SENTINEL, sources=[_row()])


def _kind(kind: str, km: str | None) -> KindProximity:
    facility = FacilityDistance(amenity_id=1, facility_name_fr=SENTINEL, facility_name_ar=SENTINEL,
                                distance=_known(km) if km else DistanceFact(status="unknown", unknown_reason=SENTINEL))
    return KindProximity(kind=kind, facilities=[facility], nearest_km=Decimal(km) if km else None,
                         unknown_reason=None if km else SENTINEL, sources=[_row()])


def zone_sheet(code: int = 7, name_fr: str | None = "Zone Bir El Bey", name_ar: str | None = "منطقة بئر الباي",
               run: str = "run-1") -> ZoneSheet:
    """Every non-allowlisted field carries the sentinel (text) or the numeric sentinel."""
    return ZoneSheet(
        code=code, name_fr=name_fr, name_ar=name_ar, governorate_id=NUMERIC_SENTINEL, area_total=120000,
        area_to_develop=45000, unit_price=NUMERIC_SENTINEL, private_price=Decimal(NUMERIC_SENTINEL),
        price_rate=Decimal(NUMERIC_SENTINEL), created_year=1998, sanitized=True, sanitation_year=2015,
        zone_type=NUMERIC_SENTINEL, regional_development=NUMERIC_SENTINEL, location_status="ok", has_outline=True,
        services=[ServiceLine(category="bank", name=SENTINEL, known_category=True, recorded=_known("2.5"),
                              straight_line=_known("1.0"), sources=[_row()]),
                  ServiceLine(category=SENTINEL.lower(), name=SENTINEL, known_category=False,
                              recorded=DistanceFact(status="unknown", unknown_reason=SENTINEL),
                              straight_line=_known("3.25"), sources=[_row()])],
        amenities=[AmenityLine(amenity_id=1, kind="drinking_water", label_fr=SENTINEL, label_ar=SENTINEL,
                               distance=Decimal(NUMERIC_SENTINEL), unit=SENTINEL, value=SENTINEL, sources=[_row()]),
                   AmenityLine(amenity_id=2, kind=SENTINEL, label_fr=SENTINEL, value=SENTINEL)],
        proximity=[_kind("port", "10.5"), _kind("airport", None), _kind("station", "3")],
        documents=[DocumentLine(doc_type=SENTINEL, original_name=f"{SENTINEL}.pdf", sources=[_row()])],
        lot_count=14, outline_ok_count=NUMERIC_SENTINEL, direct_jobs=250, data_version=_version(run),
        config=_config())


def lot_sheet(lot_id: int, number: str | None = None, zone_code: int = 7, run: str = "run-1") -> LotSheet:
    facts = LotFacts(
        lot_id=lot_id, zone_code=zone_code, zone_name_fr=SENTINEL, zone_name_ar=SENTINEL,
        lot_number=number if number is not None else f"A{lot_id % 100}", area=2500, area_column=SENTINEL,
        area_subdivided=NUMERIC_SENTINEL, area_staked=NUMERIC_SENTINEL, area_sold=NUMERIC_SENTINEL,
        state_code=NUMERIC_SENTINEL, nature_code=NUMERIC_SENTINEL, step_code=NUMERIC_SENTINEL,
        valid_code=NUMERIC_SENTINEL, footprint_status="ok", sources=[_row()])
    return LotSheet(lot=facts, zone=zone_sheet(zone_code, run=run),
                    services=[ServiceLine(category="hospital", name=SENTINEL, known_category=True,
                                          recorded=_known("4.0"), straight_line=_known("1.0"), sources=[_row()])],
                    data_version=_version(run), config=_config())


def proximity(subject: str, subject_id: int, zone_code: int = 7, run: str = "run-1") -> ProximityResult:
    return ProximityResult(subject_kind=subject, subject_id=subject_id, zone_code=zone_code,
                           kinds=[_kind("port", "10.5"), _kind("airport", None), _kind("station", "3")],
                           data_version=_version(run), config=_config())


class FakeTools:
    """The five dalila_tools reads the place routes use; unknown ids raise SubjectNotFound."""

    def __init__(self, zones=(7,), lots=LOT_IDS[:3], error: Exception | None = None, numbers=None):
        self.zones, self.lots, self.error, self.numbers = set(zones), set(lots), error, numbers or {}
        self.calls: list[str] = []

    def _check(self, name):
        self.calls.append(name)
        if self.error is not None:
            raise self.error

    def zone_sheet(self, *, zone_code):
        self._check("zone_sheet")
        if zone_code not in self.zones:
            raise SubjectNotFound("not_found")
        return zone_sheet(zone_code)

    def zone_proximity(self, *, zone_code):
        self._check("zone_proximity")
        if zone_code not in self.zones:
            raise SubjectNotFound("not_found")
        return proximity("zone", zone_code, zone_code)

    def lot_sheet(self, *, lot_id):
        self._check("lot_sheet")
        if lot_id not in self.lots:
            raise SubjectNotFound("not_found")
        return lot_sheet(lot_id, self.numbers.get(lot_id))

    def lot_proximity(self, *, lot_id):
        self._check("lot_proximity")
        if lot_id not in self.lots:
            raise SubjectNotFound("not_found")
        return proximity("lot", lot_id)

    def amenity_kinds(self):
        return {1: "drinking_water", 2: SENTINEL}


@pytest.fixture
def tools(monkeypatch):
    fake = FakeTools()
    monkeypatch.setattr(places, "_tools", fake)
    return fake


def ctx(language="fr", **state) -> RouteContext:
    return RouteContext(state=AssistantState(**state), language=language,
                        script="arabic" if language == "ar" else "latin", device_id="d" * 20)


def run(route, language="fr", state=None, **call):
    return definition(route).run(RouteCall(route=route, **call), ctx(language, **(state or {})))


def shown(result) -> str:
    """Everything a visitor or the model can receive from a route result."""
    parts = [result.model_dump_json(include={"blocks", "code_text", "focus"})]
    if result.output is not None:
        parts.append(result.output.model_dump_json())
    return "\n".join(parts)


def table(result) -> TableBlock:
    (block,) = result.blocks
    assert isinstance(block, TableBlock)
    return block


# ---- R4: the allowlist ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("route, call", [
    ("zone_facts", {"zone_code": 7}),
    ("lot_facts", {"lot_ids": (LOT_IDS[0],)}),
    ("compare_lots", {"lot_ids": LOT_IDS[:3]}),
    ("next_lot", {}),
])
@pytest.mark.parametrize("language", ["fr", "ar", "en", "de", "tr"])
def test_field_outside_allowlist_never_shown(tools, route, call, language):
    result = run(route, language, state={"listed_lot_ids": LOT_IDS[:3], "cursor": 0}, **call)
    assert result.outcome == "code_answer", result
    text = shown(result)
    assert SENTINEL not in text and SENTINEL.lower() not in text
    assert str(NUMERIC_SENTINEL) not in text
    # allowlisted facts do reach the table
    cells = " ".join(" ".join(row) for row in table(result).rows)
    assert "120000" in cells and "250" in cells


@pytest.mark.parametrize("route, call, focus", [
    ("lot_facts", {"lot_ids": (LOT_IDS[0],)}, [LOT_IDS[0]]),
    ("compare_lots", {"lot_ids": LOT_IDS[:3]}, list(LOT_IDS[:3])),
    ("next_lot", {}, [LOT_IDS[1]]),
])
@pytest.mark.parametrize("language", ["fr", "ar", "en", "de", "tr"])
def test_database_lot_id_is_never_shown_to_a_person(tools, route, call, focus, language):
    result = run(route, language, state={"listed_lot_ids": LOT_IDS[:3]}, **call)
    people = result.model_dump_json(include={"blocks", "code_text"}) + result.output.model_dump_json()
    for lot_id in LOT_IDS:
        assert str(lot_id) not in people
    assert result.focus.lot_ids == focus   # the id stays in focus only


@pytest.mark.parametrize("route, call", [
    ("lot_facts", {"lot_ids": (12,)}),
    ("compare_lots", {"lot_ids": (12, 9)}),
    ("next_lot", {}),
])
@pytest.mark.parametrize("language", ["fr", "ar", "en", "de", "tr"])
def test_id_12_is_shown_as_its_number_05(monkeypatch, route, call, language):
    """Database id 12 is AFI's lot « 05 » (id 9 is « B7 »): people read 05 and B7, never 12 or 9."""
    fake = FakeTools(lots=(9, 12), numbers={12: "05", 9: "B7"})
    monkeypatch.setattr(places, "_tools", fake)
    result = run(route, language, state={"listed_lot_ids": (9, 12)}, **call)
    assert result.outcome == "code_answer", result
    people = [*result.code_text.values(), *(cell for row in table(result).rows for cell in row),
              *table(result).columns, result.output.model_dump_json()]
    assert any("05" in text for text in people)
    for text in people:
        assert not re.search(r"(?<!\d)(12|9)(?!\d)", text.replace("B7", "")), text
    assert 12 in result.focus.lot_ids   # the id stays in focus only


def test_name_failing_the_publication_filter_is_withheld(monkeypatch):
    fake = FakeTools()
    monkeypatch.setattr(places, "_tools", fake)
    monkeypatch.setattr(fake, "zone_sheet", lambda *, zone_code: zone_sheet(zone_code, name_fr="Zone 98765432"))
    result = run("zone_facts", zone_code=7)
    assert "98765432" not in shown(result)
    assert result.output.zone.name_masked is True and result.output.zone.name_ar is None


def test_output_models_are_exactly_the_allowlist():
    from modules.dalila_assistant.routes import place_fields as pf
    assert set(pf.PlaceZone.model_fields) == set(pf.ZONE_FIELDS) | {"name_masked"}
    assert set(pf.PlaceLot.model_fields) == set(pf.LOT_FIELDS) | {"number_masked"}
    assert set(pf.PlaceDistance.model_fields) == {"key", "km", "basis"}


# ---- shapes -----------------------------------------------------------------------------------------------------

def test_zone_facts_table_and_focus(tools):
    result = run("zone_facts", zone_code=7)
    block = table(result)
    assert len(block.columns) == 2
    rows = dict((row[0], row[1]) for row in block.rows)
    assert rows["Port"] == "10,5 km" and rows["Aéroport"] == "inconnue"
    assert rows["Autre service"] == "3,3 km (à vol d'oiseau)"
    assert rows["Équipements de la zone"] == "Eau potable"
    assert result.focus.zone_code == 7 and result.focus.lot_ids == []
    assert "Zone Bir El Bey" in result.code_text["fr"]
    assert set(result.code_text) == {"fr", "ar", "en", "de", "tr"}
    assert result.model_words is True


def test_zone_falls_back_to_focus_zone(tools):
    assert run("zone_facts", state={"focus_zone_code": 7}).focus.zone_code == 7


def test_comparing_three_lots_gives_three_columns(tools):
    result = run("compare_lots", lot_ids=LOT_IDS[:3])
    block = table(result)
    assert len(block.columns) == 4   # the field label column plus one per lot
    assert all(len(row) == 4 for row in block.rows)
    assert block.columns[1:] == ["Lot A1", "Lot A2", "Lot A3"]
    assert result.focus.zone_code == 7


def test_same_lot_number_in_two_zones_names_the_zone(monkeypatch):
    fake = FakeTools(numbers={LOT_IDS[0]: "05", LOT_IDS[1]: "05"})
    monkeypatch.setattr(places, "_tools", fake)
    result = run("compare_lots", lot_ids=LOT_IDS[:2])
    columns = table(result).columns
    assert columns[1] == columns[2] == "Lot 05 — Zone Bir El Bey"
    assert "Lot 05 — Zone Bir El Bey" in result.code_text["fr"]   # the sentence names the zone too


def test_a_fourth_lot_is_refused(tools):
    with pytest.raises(ValidationError):
        RouteCall(route="compare_lots", lot_ids=LOT_IDS)
    call = RouteCall.model_construct(route="compare_lots", lot_ids=LOT_IDS, zone_code=None, query="",
                                     features_text=None)
    result = definition("compare_lots").run(call, ctx())
    assert result.outcome == "needs_input" and result.output.reason == "too_many_lots"
    assert tools.calls == []


def test_compare_needs_two_lots(tools):
    result = run("compare_lots", lot_ids=(LOT_IDS[0],))
    assert result.outcome == "needs_input" and result.output.reason == "need_two_lots"


def test_unknown_lot_gives_needs_input(tools):
    result = run("lot_facts", lot_ids=(999,))
    assert result.outcome == "needs_input" and result.output.reason == "unknown_lot"
    assert result.blocks == [] and result.model_words is False
    assert all(result.code_text[lang] for lang in ("fr", "ar", "en", "de", "tr"))


def test_unknown_zone_gives_needs_input(tools):
    result = run("zone_facts", zone_code=99)
    assert result.outcome == "needs_input" and result.output.reason == "unknown_zone"


def test_no_zone_asks_for_the_zone(tools):
    result = run("zone_facts")
    assert result.outcome == "needs_input" and result.output.reason == "no_zone"
    assert "zone" in result.code_text["fr"] and tools.calls == []


@pytest.mark.parametrize("error, reason", [(DataNotImported("x"), "not_imported")])
def test_data_not_imported_is_unavailable(monkeypatch, error, reason):
    monkeypatch.setattr(places, "_tools", FakeTools(error=error))
    result = run("zone_facts", zone_code=7)
    assert result.outcome == "unavailable" and result.output.reason == reason and result.model_words is False


def test_sheets_from_two_imports_are_unavailable(monkeypatch):
    fake = FakeTools()
    monkeypatch.setattr(places, "_tools", fake)
    monkeypatch.setattr(fake, "zone_proximity", lambda *, zone_code: proximity("zone", zone_code, run="run-2"))
    result = run("zone_facts", zone_code=7)
    assert result.outcome == "unavailable" and result.output.reason == "data_changed"


# ---- next lot ---------------------------------------------------------------------------------------------------

def test_next_lot_after_a_ranked_turn_is_the_second_listed(tools):
    result = run("next_lot", state={"listed_lot_ids": LOT_IDS[:3]})
    assert result.focus.lot_ids == [LOT_IDS[1]] and result.outcome == "code_answer"


def test_next_lot_at_the_end_gives_needs_input(tools):
    result = run("next_lot", state={"listed_lot_ids": LOT_IDS[:3], "cursor": 2})
    assert result.outcome == "needs_input" and result.output.reason == "no_next_lot"
    assert tools.calls == []


def test_next_lot_without_ranked_list_gives_needs_input(tools):
    result = run("next_lot")
    assert result.outcome == "needs_input" and result.output.reason == "no_ranked_list"


def test_next_lot_stays_within_the_ranked_lots(tools):
    result = run("next_lot", state={"listed_lot_ids": LOT_IDS[:2]}, lot_ids=(LOT_IDS[2],))
    assert result.outcome == "needs_input" and result.output.reason == "no_next_lot"


# ---- languages and definitions ----------------------------------------------------------------------------------

def test_arabic_labels_contain_arabic_letters(tools):
    result = run("lot_facts", "ar", lot_ids=(LOT_IDS[0],))
    block = table(result)
    assert all(ARABIC.search(column) for column in block.columns)
    assert all(ARABIC.search(row[0]) for row in block.rows)
    assert ARABIC.search(result.code_text["ar"])


def test_definitions_are_model_worded_with_names_opaque():
    for route in ("zone_facts", "lot_facts", "compare_lots", "next_lot"):
        spec = definition(route)
        assert spec.name == route and spec.model_words is True
        assert not any(ch.isdigit() for ch in spec.description_fr)
        assert set(spec.prompt_hint) == {"fr", "ar", "en", "de", "tr"}
        assert any(path.endswith("name_fr") for path in spec.opaque_fields)
