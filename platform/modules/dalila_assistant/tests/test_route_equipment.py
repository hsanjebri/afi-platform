"""Route `equipment`: features from map_concepts, zones from zones_for, a code-written table of allowlisted fields."""
import re
from datetime import datetime, timezone

import pytest

from modules.dalila_assistant.routes import definition
from modules.dalila_assistant.routes import equipment as route
from modules.dalila_assistant.routes.base import AssistantState, RouteCall, RouteContext
from modules.dalila_ontology import contract as dalila_ontology
from modules.dalila_semantic import contract as dalila_semantic
from modules.dalila_tools import contract as dalila_tools

KIND = dalila_ontology.INDIVIDUALS + "kind/"
SERVICE = dalila_ontology.INDIVIDUALS + "service/"
ZONE = dalila_ontology.INDIVIDUALS + "zone/"
SENTINEL = "SENTINEL-not-allowlisted"


def _concept(iri: str, label: str, ar: str | None = None) -> dalila_semantic.MappedConcept:
    return dalila_semantic.MappedConcept(
        iri=iri, kind="individual", class_iri=None, class_name="Feature", label=label,
        labels={"fr": label, **({"ar": ar} if ar else {})}, how="exact", probability=None, zone_code=None,
        tool_kind=None, service_category=None, amenity_ids=[])


def _suggestion(iri: str, label: str) -> dalila_semantic.Suggestion:
    return dalila_semantic.Suggestion(iri=iri, kind="individual", class_iri=None, class_name="Feature", label=label,
                                      labels={"fr": label})


def _mapping(matched=(), suggestions=(), status="ok") -> dalila_semantic.ConceptMapping:
    return dalila_semantic.ConceptMapping(status=status, version="v1", matched=list(matched),
                                          suggestions=list(suggestions), reasons=[])


def _sheet(code: int, *, governorate_id: int | None = 11) -> dalila_tools.ZoneSheet:
    return dalila_tools.ZoneSheet(
        code=code, name_fr=f"Zone {code}", name_ar=f"منطقة {code}", governorate_id=governorate_id,
        area_total=123456, unit_price=987654, private_price=None, sanitized=True, location_status="ok",
        has_outline=True, lot_count=4, outline_ok_count=4, direct_jobs=555,
        data_version=dalila_tools.DataVersion(run_id=SENTINEL, content_digest=SENTINEL,
                                              finished_at=datetime(2026, 1, 1, tzinfo=timezone.utc)),
        config=dalila_tools.ConfigRef(file=SENTINEL, digest=SENTINEL, status="to_confirm"))


class Fakes:
    def __init__(self, mapping, zone_codes=(), truncated=False, zones_error=None, hidden=()):
        self.mapping = mapping
        self.zone_codes = list(zone_codes)
        self.truncated = truncated
        self.zones_error = zones_error
        self.hidden = set(hidden)
        self.map_calls: list[str] = []
        self.zones_calls: list[list[str]] = []
        self.sheet_calls: list[int] = []

    def map_concepts(self, text, *, variety=None):
        self.map_calls.append(text)
        if isinstance(self.mapping, Exception):
            raise self.mapping
        return self.mapping

    def zones_for(self, features):
        self.zones_calls.append(list(features))
        if self.zones_error is not None:
            raise self.zones_error
        return dalila_semantic.ZoneSelection(version="v1", features=list(features), zone_codes=self.zone_codes,
                                             truncated=self.truncated)

    def zone_sheet(self, *, zone_code):
        self.sheet_calls.append(zone_code)
        if zone_code in self.hidden:
            raise dalila_tools.SubjectNotFound("zone_hidden")
        return _sheet(zone_code)


@pytest.fixture
def install(monkeypatch):
    def _install(fakes: Fakes) -> Fakes:
        monkeypatch.setattr(dalila_semantic, "map_concepts", fakes.map_concepts)
        monkeypatch.setattr(dalila_semantic, "zones_for", fakes.zones_for)
        monkeypatch.setattr(dalila_tools, "zone_sheet", fakes.zone_sheet)
        return fakes
    return _install


def _run(text="zones avec port et gaz", language="fr", features_text=None):
    ctx = RouteContext(state=AssistantState(), language=language, script="arabic" if language == "ar" else "latin",
                       device_id="d" * 32)
    call = RouteCall(route="equipment", query=text, features_text=features_text)
    return definition("equipment").run(call, ctx)


def _all_text(result) -> str:
    parts = list(result.code_text.values())
    for block in result.blocks:
        parts.append(block.model_dump_json())
    if result.output is not None:
        parts.append(result.output.model_dump_json())
    return "\n".join(parts)


def test_definition_shape():
    found = definition("equipment")
    assert found.name == "equipment"
    assert found.model_words is True
    assert not re.search(r"\d", found.description_fr)
    assert all(not re.search(r"\d", hint) for hint in found.prompt_hint.values())
    assert set(found.prompt_hint) == {"fr", "ar", "en", "de", "tr"}


def test_two_features_call_zones_for_with_both_iris(install):
    fakes = install(Fakes(_mapping([_concept(KIND + "port", "port"), _concept(SERVICE + "gas", "gaz")]),
                          zone_codes=[3, 7]))
    result = _run()
    assert fakes.zones_calls == [[KIND + "port", SERVICE + "gas"]]
    assert result.outcome == "code_answer"
    table = result.blocks[0]
    assert table.type == "table"
    assert table.rows == [["3", "Zone 3", "Kasserine"], ["7", "Zone 7", "Kasserine"]]
    assert set(result.code_text) == {"fr", "ar", "en", "de", "tr"}
    assert "port" in result.code_text["fr"] and "gaz" in result.code_text["fr"]
    assert result.output.truncated is False


def test_features_text_is_preferred_over_query(install):
    fakes = install(Fakes(_mapping([_concept(KIND + "port", "port")]), zone_codes=[3]))
    _run(text="la question entière", features_text="port")
    assert fakes.map_calls == ["port"]


def test_nine_features_are_capped_at_eight(install):
    concepts = [_concept(f"{KIND}k{i}", f"k{i}") for i in range(9)]
    fakes = install(Fakes(_mapping(concepts), zone_codes=[3]))
    _run()
    assert len(fakes.zones_calls) == 1
    assert fakes.zones_calls[0] == [f"{KIND}k{i}" for i in range(8)]
    assert len(fakes.zones_calls[0]) == dalila_semantic.MAX_FEATURES == 8


def test_non_feature_concept_is_ignored(install):
    fakes = install(Fakes(_mapping([_concept(ZONE + "12", "Zone douze"), _concept(KIND + "port", "port")]),
                          zone_codes=[3]))
    _run()
    assert fakes.zones_calls == [[KIND + "port"]]


def test_only_non_feature_concepts_give_needs_input_with_suggestions(install):
    fakes = install(Fakes(_mapping([_concept(ZONE + "12", "Zone douze")],
                                   suggestions=[_suggestion(KIND + "port", "port maritime"),
                                                _suggestion(ZONE + "9", "Zone neuf")])))
    result = _run()
    assert fakes.zones_calls == []
    assert result.outcome == "needs_input"
    assert "port maritime" in result.code_text["fr"]
    assert [b.text for b in result.blocks] == ["port maritime"]


def test_no_feature_matched_gives_needs_input(install):
    fakes = install(Fakes(_mapping([])))
    result = _run()
    assert fakes.zones_calls == []
    assert result.outcome == "needs_input"
    assert result.output is None


def test_truncated_adds_the_item(install):
    install(Fakes(_mapping([_concept(KIND + "port", "port")]), zone_codes=[3], truncated=True))
    result = _run()
    items = [b.text for b in result.blocks if b.type == "item"]
    assert items == ["Liste tronquée."]
    assert result.output.truncated is True


def test_more_zones_than_table_rows_are_cut_and_marked(install):
    fakes = install(Fakes(_mapping([_concept(KIND + "port", "port")]), zone_codes=list(range(1, 31))))
    result = _run()
    assert len(result.blocks[0].rows) == 20
    assert len(fakes.sheet_calls) == 20
    assert [b.text for b in result.blocks if b.type == "item"] == ["Liste tronquée."]


def test_zero_zones_gives_code_answer(install):
    install(Fakes(_mapping([_concept(KIND + "port", "port")]), zone_codes=[]))
    result = _run()
    assert result.outcome == "code_answer"
    assert "aucune zone enregistrée avec cet équipement" in result.code_text["fr"].lower()
    assert not [b for b in result.blocks if b.type == "table"]


@pytest.mark.parametrize("error", [dalila_semantic.SemanticUnavailable("ontology_unavailable"),
                                   dalila_semantic.InputRefused("feature")])
def test_zones_for_failure_gives_unavailable(install, error):
    install(Fakes(_mapping([_concept(KIND + "port", "port")]), zones_error=error))
    result = _run()
    assert result.outcome == "unavailable"
    assert result.blocks == []


def test_mapping_unavailable_gives_unavailable(install):
    fakes = install(Fakes(_mapping([], status="unavailable")))
    result = _run()
    assert result.outcome == "unavailable"
    assert fakes.zones_calls == []


def test_hidden_zone_is_not_shown(install):
    install(Fakes(_mapping([_concept(KIND + "port", "port")]), zone_codes=[3, 4], hidden={4}))
    result = _run()
    assert [row[0] for row in result.blocks[0].rows] == ["3"]


def test_only_allowlisted_zone_fields_reach_the_reply(install):
    install(Fakes(_mapping([_concept(KIND + "port", "port")]), zone_codes=[3]))
    result = _run()
    shown = _all_text(result)
    for leaked in (SENTINEL, "123456", "987654", "555"):
        assert leaked not in shown
    assert set(route.EquipmentZone.model_fields) == {"code", "name", "governorate"}


def test_arabic_reply_uses_arabic_names_and_labels(install):
    install(Fakes(_mapping([_concept(KIND + "port", "port", ar="ميناء")]), zone_codes=[3]))
    result = _run(text="مناطق فيها ميناء", language="ar")
    table = result.blocks[0]
    assert all(re.search(r"[؀-ۿ]", column) for column in table.columns)
    assert table.rows == [["3", "منطقة 3", "القصرين"]]
    assert result.output.features == ["ميناء"]
    assert "ميناء" in result.code_text["ar"]
