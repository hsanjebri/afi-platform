"""AFI's lot number reaches the view, the buttons, the tags and the voice; the gate keeps it out of prose."""
from decimal import Decimal

from modules.agent.contract import AgentReply, Fact
from modules.dalila_conversation import gate, spoken, tags
from modules.dalila_conversation.choices import choices_for, lot_choices
from modules.dalila_conversation.contract import DialogueState, RankedLotView
from modules.dalila_conversation.render import ranked_views
from modules.dalila_conversation.spec import build_spec
from modules.dalila_conversation.tests.conversation_helpers import using, world
from modules.dalila_tools import contract as tools

CONTEXT = {"zone_code": 1, "governorate_id": 10, "state_code": None, "nature_code": None, "min_area": None,
           "max_area": None, "requested_area": 5000, "top": 3}


def test_view_copies_lot_number():
    with using(world()):
        ranking = tools.rank_lots(**CONTEXT)
    expected = [r.lot.lot_number for r in ranking.ranked]
    assert all(expected)
    assert [v.lot_number for v in ranked_views(ranking)] == expected
    blank = ranking.model_copy(update={"ranked": [ranking.ranked[0].model_copy(
        update={"lot": ranking.ranked[0].lot.model_copy(update={"lot_number": None})})]})
    assert ranked_views(blank)[0].lot_number is None


def test_lot_button_labels_use_number():
    options = lot_choices((1002, 1003, 1004), ("A1", None, "  "))
    first = options[0]
    assert first.labels == {"fr": "Lot A1", "ar": "القطعة A1", "en": "Lot A1", "de": "Grundstück A1",
                            "tr": "Parsel A1"}
    assert first.key == "lot:1002" and first.value == 1002
    assert options[1].labels["fr"] == "Lot 1003" and options[2].labels["de"] == "Grundstück 1004"


def test_done_buttons_keep_pairs():
    state = DialogueState(step="done", shown_lot_ids=(1002, 1003, 1004), shown_lot_numbers=("A1", "05", "B-12"),
                          chosen_lot_ids=(1003,))
    options = [o for o in choices_for(state) if o.key.startswith("lot:")]
    assert [(o.key, o.labels["fr"]) for o in options] == [("lot:1002", "Lot A1"), ("lot:1004", "Lot B-12")]


def test_ranked_buttons_carry_numbers():
    state = DialogueState(step="ranked", shown_lot_ids=(1002, 1003), shown_lot_numbers=("A1", "05"))
    assert [o.labels["en"] for o in choices_for(state) if o.key.startswith("lot:")] == ["Lot A1", "Lot 05"]


def test_old_state_without_numbers_uses_ids():
    for step, chosen in (("ranked", ()), ("done", (1003,))):
        state = DialogueState(step=step, shown_lot_ids=(1002, 1003), chosen_lot_ids=chosen)
        labels = [o.labels["fr"] for o in choices_for(state) if o.key.startswith("lot:")]
        assert labels == (["Lot 1002", "Lot 1003"] if not chosen else ["Lot 1002"])


def test_tags_carry_number_label():
    state = DialogueState(step="done", shown_lot_ids=(1002, 1003), shown_lot_numbers=("A1", "05"),
                          chosen_lot_ids=(1003,))
    view = RankedLotView(rank=1, lot_id=1002, lot_number="A1", zone_code=1, zone_name_fr=None, zone_name_ar=None,
                         area=5000, score=Decimal(1), max_score=Decimal(1))
    out = {(t.kind, t.ref): t.label for t in tags.for_reply(state, [view])}
    assert out[("LOT", 1002)] == "A1" and out[("PDF", 1002)] == "A1"
    assert out[("CHOIX", 1003)] == "05"
    old = DialogueState(step="done", shown_lot_ids=(1003,), chosen_lot_ids=(1003,))
    assert tags.for_reply(old, [])[0].label is None


def test_spoken_bare_lot_number_matches():
    options = lot_choices((11, 12), ("A1", "05"))
    assert spoken.match_choice("A1", options) == "lot:11"
    assert spoken.match_choice("lot 05", options) == "lot:12"
    assert spoken.match_choice("5", options) is None
    assert spoken.match_choice("lot 14", options) is None


def test_spec_marks_lot_number_opaque():
    spec = build_spec("fr")
    assert spec.tools[0].opaque_fields == ["ranked.lot.lot_number"]


def test_gate_refuses_lot_number_in_prose():
    with using(world()):
        ranking = tools.rank_lots(**CONTEXT)
    fact = Fact(token="⟦F1⟧", display="A1", kind="number", source="tool", tool="rank_lots",
                path="ranked.lot.lot_number")
    text = "Le lot A1 vous convient."
    reply = AgentReply(text=text, outcome="answered", route="rank", facts=[fact])
    assert gate.LOT_VALUE_IN_PROSE in gate.gate_problems(text, reply, ranking, ranking)
