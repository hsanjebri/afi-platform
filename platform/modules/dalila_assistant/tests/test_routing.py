"""The code router: route families and their precedence, lot ids in every script, the zone from map_concepts."""
import pytest

from modules.dalila_assistant import routing
from modules.dalila_assistant.routes.base import AssistantState, RouteCall
from modules.dalila_semantic import contract as dalila_semantic

FOCUS_ZONE = 77


def concept(zone_code: int | None, label: str = "zone") -> dalila_semantic.MappedConcept:
    return dalila_semantic.MappedConcept(
        iri=f"urn:afi:{label}", kind="individual", class_iri="urn:afi:Zone", class_name="Zone", label=label,
        labels={"fr": label}, how="exact", probability=None, zone_code=zone_code, tool_kind=None,
        service_category=None, amenity_ids=[])


def mapping(status="ok", matched=()) -> dalila_semantic.ConceptMapping:
    return dalila_semantic.ConceptMapping(status=status, version="v1", matched=list(matched), suggestions=[],
                                          reasons=[])


@pytest.fixture
def calls(monkeypatch):
    """map_concepts answers zone 12 by default; every call's text is recorded."""
    seen: list[str] = []
    result = {"value": mapping(matched=[concept(12)])}

    def fake(text, *, variety=None):
        seen.append(text)
        value = result["value"]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(routing.dalila_semantic, "map_concepts", fake)
    return {"seen": seen, "result": result}


def state(**fields) -> AssistantState:
    return AssistantState(**fields)


def route_of(text: str, arabic_text: str | None = None, **state_fields) -> RouteCall:
    call = routing.classify(text, arabic_text, state(**state_fields), None)
    assert isinstance(call, RouteCall), text
    return call


@pytest.mark.parametrize("text, route", [
    ("n7eb 5000 m2 f Kasserine", "find_land"),
    ("est-ce que je peux installer une activité de textile dans la zone A ?", "activity"),
    ("quels documents faut-il pour un lot ?", "knowledge"),
])
def test_the_three_done_when_questions(calls, text, route):
    assert route_of(text).route == route


# one French, one Arabic and one Arabizi example per family
FAMILY_EXAMPLES = {
    "study": ("Je veux l'étude du projet", "أريد الدراسة من فضلكم", "fama dirasa lel projet?"),
    "incentives": ("Quels avantages pour un investisseur ?", "ما هي الحوافز المتوفرة", "famma 7awafez?"),
    "activity": ("Une activité de textile est-elle possible ?", "هل هذا النشاط ممكن", "nachat textile masmou7?"),
    "equipment": ("Y a-t-il le gaz naturel ?", "هل يوجد الماء", "famma dhaw w gaz?"),
    "knowledge": ("Quelle est la procédure ?", "ما هي الإجراءات", "chnowa lwra9 lazmin?"),
    "compare_lots": ("Peux-tu comparer ces deux lots ?", "قارن بين القطعتين", "9arenli binethom"),
    "next_lot": ("et le suivant ?", "و التالي؟", "w elli ba3dou?"),
    "lot_facts": ("Parle-moi du lot 12", "أخبرني عن القطعة 12", "9at3a 12 chnowa fiha"),
    "zone_facts": ("Parle-moi de cette zone", "حدثني عن المنطقة", "chnowa fel mante9a?"),
    "find_land": ("Je cherche un terrain", "أبحث عن أرض", "n7eb ardh"),
}


@pytest.mark.parametrize("route, text", [(route, text) for route, texts in FAMILY_EXAMPLES.items()
                                         for text in texts])
def test_each_family_in_french_arabic_and_arabizi(calls, route, text):
    assert route_of(text).route == route


def test_every_family_has_the_five_languages_derja_and_arabizi():
    for route in routing.PRECEDENCE:
        assert set(routing.FAMILIES[route]) == {"fr", "ar", "en", "de", "tr", "derja", "arabizi"}, route


def test_arabizi_is_also_matched_on_its_arabic_form(calls):
    assert routing.classify("blabla", None, state(), None) == "uncertain"
    assert route_of("blabla", "الوثائق").route == "knowledge"


def test_precedence_study_wins_over_knowledge_and_lot():
    assert routing.family_of("documents pour l'étude du lot 12") == "study"


@pytest.mark.parametrize("text, route", [
    ("quels avantages pour une activité textile ?", "incentives"),      # incentives before activity
    ("activité autorisée près du port ?", "activity"),                  # activity before equipment
    ("documents pour raccorder l'eau", "equipment"),                    # equipment before knowledge
    ("compare le lot 3 et le lot 5", "compare_lots"),                   # compare before lot facts
    ("le lot suivant", "next_lot"),                                     # next before lot facts
    ("lot 12 dans la zone industrielle", "lot_facts"),                  # a numbered lot before the zone
    ("je cherche un terrain dans la zone", "zone_facts"),               # the zone before find land
    ("lot 12 de 5000 m2", "lot_facts"),                                 # a numbered lot before an area
])
def test_precedence_order(text, route):
    assert routing.family_of(text) == route


def test_area_alone_is_find_land():
    assert routing.family_of("5 000 m² à Sfax") == "find_land"
    assert routing.family_of("3000 متر في صفاقس") == "find_land"


def test_nothing_matched_is_uncertain(calls):
    assert routing.classify("bonjour, comment allez-vous ?", None, state(), None) == "uncertain"
    assert routing.classify("", None, state(), None) == "uncertain"
    assert calls["seen"] == []


def test_a_choice_is_guided_choice_without_reading_text(calls):
    call = routing.classify("", None, state(focus_zone_code=FOCUS_ZONE), "zone:12")
    assert call.route == "guided_choice"
    assert call.zone_code == FOCUS_ZONE
    assert calls["seen"] == []


@pytest.mark.parametrize("text, ids", [
    ("lot 12", (12,)),
    ("Lot n° 12", (12,)),
    ("l'lot 7", (7,)),
    ("القطعة 12", (12,)),
    ("القطعة رقم ١٢", (12,)),
    ("9at3a 14", (14,)),
    ("compare lots 3, 5 et 9", (3, 5, 9)),
    ("قارن بين القطعة 3 و 5", (3, 5)),
    ("lot 12 et lot 12", (12,)),
    ("lot 0", ()),
    ("lot 12 de 5000 m2", (12,)),
    ("lots 1, 2, 3 et 4", (1, 2, 3)),
])
def test_lot_ids(text, ids):
    assert routing.lot_ids(text) == ids


def test_lot_12_gives_its_id_and_lot_0_none(calls):
    assert route_of("lot 12").lot_ids == (12,)
    assert routing.classify("lot 0", None, state(), None) == "uncertain"


def test_zone_from_map_concepts_with_one_call(calls):
    call = route_of("est-ce que je peux installer une activité de textile dans la zone A ?",
                    focus_zone_code=FOCUS_ZONE)
    assert call.zone_code == 12
    assert len(calls["seen"]) == 1


def test_degraded_mapping_is_still_read(calls):
    calls["result"]["value"] = mapping(status="degraded", matched=[concept(None, "textile"), concept(31)])
    assert route_of("parle-moi de la zone de Sfax").zone_code == 31


@pytest.mark.parametrize("failure", [
    mapping(status="unavailable", matched=[concept(12)]),
    dalila_semantic.SemanticUnavailable("ontology_unavailable"),
    mapping(matched=[]),
])
def test_map_concepts_unavailable_falls_back_to_the_focus_zone(calls, failure):
    calls["result"]["value"] = failure
    assert route_of("parle-moi de la zone", focus_zone_code=FOCUS_ZONE).zone_code == FOCUS_ZONE
    assert route_of("parle-moi de la zone").zone_code is None


def test_two_zones_in_one_question_take_the_first_matched(calls):
    """Chosen rule: the first concept map_concepts returns with a zone code wins; the second is ignored."""
    calls["result"]["value"] = mapping(matched=[concept(5, "sfax"), concept(9, "kasserine")])
    assert route_of("parle-moi de la zone de Sfax et de la zone de Kasserine").zone_code == 5


def test_routes_without_a_zone_tool_do_not_call_map_concepts(calls):
    for text in ("quels documents faut-il ?", "lot 12", "n7eb 5000 m2", "y a-t-il le gaz ?", "et le suivant ?"):
        route_of(text, focus_zone_code=FOCUS_ZONE)
    assert calls["seen"] == []


def test_equipment_carries_its_features_text(calls):
    call = route_of("y a-t-il l'eau et le gaz ?")
    assert call.route == "equipment"
    assert call.features_text == "y a-t-il l'eau et le gaz ?"
    assert route_of("lot 12").features_text is None


def test_query_is_the_text_given(calls):
    assert route_of("quels documents faut-il ?").query == "quels documents faut-il ?"
