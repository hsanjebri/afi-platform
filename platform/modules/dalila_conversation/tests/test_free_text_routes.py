"""Each route is reached from free text at each step, by rules first; the model only places what no rule does (#297)."""
import pytest

from modules.dalila_conversation import service
from modules.dalila_conversation.route_free_text import route_free_text
from modules.dalila_conversation.tests.conversation_helpers import using
from modules.dalila_conversation.tests.free_text_helpers import STEPS, free_world, scripted_router

PHRASES = {
    "find_land": ["je cherche 5000 m2 à Kasserine", "أريد أرضا مساحتها 5000 متر مربع في القصرين",
                  "n7eb 5000 m2 f Kasserine", "I need a plot of 5000 m2 in Kasserine"],
    "activities": ["est-ce que je peux installer une activité de textile dans la zone A ?",
                   "هل يمكن نشاط النسيج في Zone A", "is a textile activity allowed in Zone A?"],
    "equipment": ["quelles zones avec un port ?", "which zones with an airport?"],
    "knowledge": ["quels documents faut-il pour un lot ?", "ما هي الوثائق المطلوبة", "which documents are required?"],
    "incentives": ["quelles incitations pour mon projet ?", "ما هي التحفيزات", "which incentives apply?"],
    "facts": ["parle-moi du lot 5002", "quelle est la superficie de Zone A", "القسط 5002"],
}


def route_of(text: str, state):
    with using(free_world()):
        return route_free_text(text, state, decide=service._decide_port())


@pytest.mark.parametrize("step", list(STEPS))
@pytest.mark.parametrize("route, phrase", [(r, p) for r, ps in PHRASES.items() for p in ps])
def test_every_route_is_reached_at_every_step(route, phrase, step):
    assert route_of(phrase, STEPS[step]).route == route


def test_study_needs_a_chosen_or_named_lot():
    assert route_of("je veux l'étude pdf du lot 5002", STEPS["ranked"]).route == "study"
    assert route_of("je veux l'étude pdf", STEPS["done"]).route == "study"
    assert route_of("je veux l'étude pdf", STEPS["governorate"]).route != "study"


def test_slots_are_read_by_code_from_the_sentence():
    intent = route_of("n7eb 5000 m2 f Kasserine", STEPS["governorate"])
    assert (intent.governorate_id, intent.area_m2, intent.zone_code, intent.lot_id) == (11, 5000, None, None)
    intent = route_of("est-ce que je peux installer une activité de textile dans la zone A ?", STEPS["zone"])
    assert (intent.zone_code, intent.activity) == (5, "textile")
    assert route_of("parle-moi du lot 5002", STEPS["ranked"]).lot_id == 5002


def test_the_next_one_and_the_comparison_are_relations_not_new_searches():
    assert route_of("et le suivant ?", STEPS["ranked"]).relation == "next"
    assert route_of("compare avec le lot 5001", STEPS["done"]).relation == "compare"


def test_a_sentence_no_rule_places_goes_to_the_closed_decision(monkeypatch):
    from modules.dalila_conversation.route_free_text import _ROUTE_DESCRIPTIONS

    seen = scripted_router(monkeypatch, f"equipment : {_ROUTE_DESCRIPTIONS['equipment']}", 0.9)
    with using(free_world()):
        intent = route_free_text("zzz", STEPS["zone"], decide=service._decide_port())
    assert intent.route == "equipment" and len(seen) == 1
    assert seen[0].task == "dalila.free_route" and seen[0].options[3].startswith("equipment : ")


@pytest.mark.parametrize("probability, route", [(0.5, "equipment"), (0.49, "restate")])
def test_decision_threshold_boundary(monkeypatch, probability, route):
    from modules.dalila_conversation import service
    from modules.dalila_conversation.route_free_text import _ROUTE_DESCRIPTIONS

    label = next(f"{key} : {text}" for key, text in _ROUTE_DESCRIPTIONS.items() if key == "equipment")
    scripted_router(monkeypatch, label, probability)
    with using(free_world()):
        assert route_free_text("zzz", STEPS["zone"], decide=service._decide_port()).route == route


def test_an_empty_or_symbol_only_sentence_is_restated_without_a_model_call(monkeypatch):
    seen = scripted_router(monkeypatch, "equipment : x")
    for text in ("   ", "?!", "..."):
        assert route_of(text, STEPS["zone"]).route == "restate"
    assert seen == []


def test_the_model_is_never_asked_a_slot(monkeypatch):
    seen = scripted_router(monkeypatch, "equipment : x")
    from modules.dalila_conversation import service

    with using(free_world()):
        route_free_text("zzz 5000", STEPS["zone"], decide=service._decide_port())
    prompt = " ".join(message.content for message in seen[0].messages)
    assert "5000" in prompt          # the visitor's sentence is the data
    assert len(seen[0].options) == 8 and seen[0].options[-1].startswith("hors sujet")
