"""The code router: route families and their precedence, lot numbers in every script mapped to database ids, the
zone from map_concepts."""
from types import SimpleNamespace

import pytest

from modules.dalila_assistant import place_names, routing
from modules.dalila_assistant.routes.base import AssistantState, RouteCall
from modules.dalila_assistant.tests.assistant_helpers import FakePlaceNames
from modules.dalila_semantic import contract as dalila_semantic
from modules.dalila_tools import contract as tools

FOCUS_ZONE = 77

# AFI lot numbers per zone, with database ids that differ from them: zone 12 holds « 12 » as id 112 and « 05 » as
# id 105; zone 31 holds « 05 » as id 205 and « A1 » as id 207; the focus zone 77 holds « 05 » as id 305.
CATALOGUE: dict[int, list[tuple[int, str | None]]] = {
    12: [(112, "12"), (105, "05"), (103, "3"), (109, "9")],
    31: [(205, "05"), (207, "A1"), (299, None)],
    77: [(305, "05"), (312, "12")],
}
LOT_ZONE = {lot_id: zone for zone, lots in CATALOGUE.items() for lot_id, _ in lots}
LOT_NUMBER = {lot_id: number for lots in CATALOGUE.values() for lot_id, number in lots}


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


class FakeTools:
    """`zone_lots` and `lot_sheet` over CATALOGUE; records every read; `failure` makes every read raise it."""
    SubjectNotFound = tools.SubjectNotFound
    DataNotImported = tools.DataNotImported
    DataChanged = tools.DataChanged
    ConfigError = tools.ConfigError

    def __init__(self):
        self.reads: list[tuple[str, int]] = []
        self.failure: Exception | None = None

    def zone_lots(self, *, zone_code: int):
        self.reads.append(("zone", zone_code))
        if self.failure:
            raise self.failure
        if zone_code not in CATALOGUE:
            raise tools.SubjectNotFound("zone")
        return SimpleNamespace(lots=[SimpleNamespace(lot_id=i, lot_number=n) for i, n in CATALOGUE[zone_code]])

    def lot_sheet(self, *, lot_id: int):
        self.reads.append(("lot", lot_id))
        if self.failure:
            raise self.failure
        if lot_id not in LOT_ZONE:
            raise tools.SubjectNotFound("lot")
        return SimpleNamespace(lot=SimpleNamespace(lot_id=lot_id, lot_number=LOT_NUMBER[lot_id],
                                                   zone_code=LOT_ZONE[lot_id]))


@pytest.fixture(autouse=True)
def catalogue(monkeypatch):
    fake = FakeTools()
    monkeypatch.setattr(routing, "tools", fake)
    return fake


@pytest.fixture(autouse=True)
def place_data(monkeypatch):
    fake = FakePlaceNames()
    monkeypatch.setattr(place_names, "tools", fake)
    place_names.reset()
    yield fake
    place_names.reset()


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


@pytest.mark.parametrize("text, numbers", [
    ("lot 12", ("12",)),
    ("Lot n° 05", ("05",)),
    ("l'lot 7", ("7",)),
    ("lot A1", ("a1",)),
    ("القطعة 12", ("12",)),
    ("القطعة رقم ١٢", ("١٢",)),
    ("9at3a 14", ("14",)),
    ("compare lots 3, 5 et 9", ("3", "5", "9")),
    ("قارن بين القطعة 3 و 5", ("3", "5")),
    ("lot 12 et lot 12", ("12",)),
    ("lot 5 et lot 05", ("5",)),
    ("lot 0", ()),
    ("lot 00", ()),
    ("lot 12 de 5000 m2", ("12",)),
    ("lots 1, 2, 3 et 4", ("1", "2", "3")),
])
def test_lot_numbers(text, numbers):
    assert routing.lot_numbers(text) == numbers


def test_a_typed_lot_number_becomes_its_database_id_in_the_named_zone(calls):
    """« lot 05 » in zone 12 is the lot whose AFI number is 05 there (id 105), not the lot with id 5."""
    assert route_of("parle-moi du lot 05").lot_ids == (105,)
    assert route_of("القطعة 05 من فضلك").lot_ids == (105,)
    assert route_of("lot 12").lot_ids == (112,)
    assert routing.classify("lot 0", None, state(), None) == "uncertain"


def test_the_named_zone_wins_over_the_focus_zone(calls):
    calls["result"]["value"] = mapping(matched=[concept(31, "sfax")])
    assert route_of("le lot 05 de la zone de Sfax", focus_zone_code=FOCUS_ZONE).lot_ids == (205,)
    assert route_of("lot a1 à Sfax").lot_ids == (207,)


def test_without_a_named_zone_the_focus_zone_scopes_the_number(calls):
    calls["result"]["value"] = mapping(matched=[])
    assert route_of("parle-moi du lot 05", focus_zone_code=FOCUS_ZONE).lot_ids == (305,)


def test_without_a_named_zone_the_listed_lots_scope_the_number(calls, catalogue):
    calls["result"]["value"] = mapping(matched=[])
    assert route_of("étude du lot A1", listed_lot_ids=(112, 207, 305)).lot_ids == (207,)
    assert ("lot", 207) in catalogue.reads


def test_a_number_in_two_zones_without_a_named_zone_asks_for_the_zone(calls):
    calls["result"]["value"] = mapping(matched=[])
    question = routing.classify("parle-moi du lot 05", None, state(listed_lot_ids=(105, 205)), None)
    assert isinstance(question, routing.LotQuestion)
    assert (question.reason, question.outcome, question.route) == ("ambiguous_lot", "needs_input", "lot_facts")
    assert "05" in question.code_text["fr"] and "zone" in question.code_text["fr"]
    assert "105" not in question.code_text["fr"] and "205" not in question.code_text["fr"]
    # the listed lot in one zone and the focus zone in another also make the number ambiguous
    question = routing.classify("lot 05", None, state(listed_lot_ids=(105,), focus_zone_code=FOCUS_ZONE), None)
    assert isinstance(question, routing.LotQuestion) and question.reason == "ambiguous_lot"


def test_a_number_with_no_scope_asks_for_the_zone(calls):
    calls["result"]["value"] = mapping(matched=[])
    question = routing.classify("القطعة 05", None, state(), None)
    assert isinstance(question, routing.LotQuestion)
    assert question.reason == "need_zone" and question.outcome == "needs_input"
    assert set(question.code_text) == {"fr", "ar", "en", "de", "tr"}
    assert all("05" in text for text in question.code_text.values())


def test_a_number_absent_from_the_named_zone_says_so(calls):
    question = routing.classify("lot 44", None, state(), None)
    assert isinstance(question, routing.LotQuestion)
    assert (question.reason, question.zone_code) == ("unknown_lot", 12)


@pytest.mark.parametrize("failure", [tools.DataNotImported(), tools.DataChanged()])
def test_a_data_failure_while_mapping_a_number_is_unavailable(calls, catalogue, failure):
    catalogue.failure = failure
    question = routing.classify("lot 05", None, state(), None)
    assert isinstance(question, routing.LotQuestion)
    assert (question.reason, question.outcome) == ("unavailable", "unavailable")


def test_a_comparison_maps_every_number(calls):
    assert route_of("compare le lot 3 et le lot 9").lot_ids == (103, 109)
    assert route_of("compare lot 05 et lot 5").lot_ids == (105,)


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
    for text in ("quels documents faut-il ?", "n7eb 5000 m2", "y a-t-il le gaz ?", "et le suivant ?"):
        route_of(text, focus_zone_code=FOCUS_ZONE)
    assert calls["seen"] == []


def test_a_typed_lot_number_spends_the_one_map_concepts_call(calls):
    route_of("lot 12", focus_zone_code=FOCUS_ZONE)
    assert calls["seen"] == ["lot 12"]
    calls["seen"].clear()
    route_of("lot 05 : quelles activités sont autorisées ?")
    assert len(calls["seen"]) == 1


def test_equipment_carries_its_features_text(calls):
    call = route_of("y a-t-il l'eau et le gaz ?")
    assert call.route == "equipment"
    assert call.features_text == "y a-t-il l'eau et le gaz ?"
    assert route_of("lot 12").features_text is None


def test_query_is_the_text_given(calls):
    assert route_of("quels documents faut-il ?").query == "quels documents faut-il ?"


# --- zones named by place name when the ontology maps nothing ------------------------------------------------------

@pytest.fixture
def no_ontology(calls):
    calls["result"]["value"] = mapping(status="unavailable", matched=[])
    return calls


def test_a_zone_named_by_its_own_name_is_found_without_the_ontology(no_ontology):
    call = route_of("Quels lots dans la zone Ghannouch ?")
    assert (call.route, call.zone_code) == ("zone_facts", 71)
    assert route_of("Quels lots dans la Zone synthétique A ?").zone_code == 1
    assert route_of("ما هي القطع في منطقة C SYNTH-SENTINEL").zone_code == 3


def test_a_zone_named_when_the_ontology_matches_no_zone(calls):
    calls["result"]["value"] = mapping(matched=[concept(None, "textile")])
    assert route_of("Quels lots dans la zone Ghannouch ?").zone_code == 71


def test_the_ontology_zone_still_wins_when_it_has_one(calls):
    assert route_of("Quels lots dans la zone Ghannouch ?").zone_code == 12


def test_a_governorate_with_one_zone_is_that_zone(no_ontology):
    assert route_of("Quels lots dans la zone de Gabès ?").zone_code == 71


def test_a_governorate_with_several_zones_asks_which(no_ontology):
    question = routing.classify("Quels lots dans la zone de Kasserine ?", None, state(), None)
    assert isinstance(question, routing.ZoneQuestion)
    assert (question.reason, question.outcome) == ("choose_zone", "needs_input")
    assert [zone.code for zone in question.zones] == [61, 62]
    assert "Kasserine" in question.code_text["fr"] and "القصرين" in question.code_text["ar"]
    assert "61" not in question.code_text["fr"]


def test_arabic_and_arabizi_governorates_ask_which_zone(no_ontology):
    arabic = routing.classify("ما هي القطع في منطقة القصرين", None, state(), None)
    assert isinstance(arabic, routing.ZoneQuestion) and [z.code for z in arabic.zones] == [61, 62]
    arabizi = routing.classify("chnowa fama fi mante9a 9asrine", "شنوا فاما fi mante9a 9asrine", state(), None)
    assert isinstance(arabizi, routing.ZoneQuestion) and [z.code for z in arabizi.zones] == [61, 62]


def test_a_governorate_without_a_zone_says_so(no_ontology):
    question = routing.classify("Quels lots dans la zone du Kef ?", None, state(), None)
    assert isinstance(question, routing.ZoneQuestion) and question.reason == "no_zone" and question.zones == ()


def test_an_unknown_name_is_no_named_zone(no_ontology):
    assert route_of("parle-moi de la zone de Narnia").zone_code is None
    assert route_of("parle-moi de la zone de Narnia", focus_zone_code=FOCUS_ZONE).zone_code == FOCUS_ZONE


def test_a_governorate_is_not_a_zone_for_routes_without_one(no_ontology):
    assert route_of("n7eb 5000 m2 f Kasserine").route == "find_land"


# --- a pending guided step takes what is typed as its answer ---------------------------------------------------------

@pytest.mark.parametrize("text", ["1000", "Kasserine", "mille mètres", "غدا"])
def test_a_pending_guided_step_takes_the_typed_answer(calls, text):
    call = route_of(text, guided_step="area", guided_conversation_id="a" * 32, focus_zone_code=FOCUS_ZONE)
    assert call.route == "find_land" and call.query == text and call.zone_code == FOCUS_ZONE
    assert calls["seen"] == []


@pytest.mark.parametrize("step", [None, "ranked", "done"])
def test_without_a_pending_step_the_same_text_stays_uncertain(calls, step):
    assert routing.classify("1000", None, state(guided_step=step), None) == "uncertain"


def test_an_activity_question_mid_step_keeps_its_own_route(calls):
    call = route_of("est-ce que je peux installer une activité de textile dans la zone A ?",
                    guided_step="area", guided_conversation_id="a" * 32)
    assert call.route == "activity"
