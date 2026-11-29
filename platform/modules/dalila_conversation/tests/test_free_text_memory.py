"""The conversation remembers the lots shown: « et le suivant ? », « compare avec le lot N » (#297)."""
from modules.dalila_conversation.contract import DialogueState
from modules.dalila_conversation.tests.free_text_helpers import ask

SHOWN = DialogueState(step="ranked", governorate_id=11, zone_code=5, requested_area=5000,
                      shown_lot_ids=(5001, 5002, 5003), focus_lot_id=5001)


def test_the_next_lot_follows_the_focus():
    reply, state = ask("et le suivant ?", state=SHOWN, language="fr")
    assert (reply.outcome, reply.route) == ("answered", "facts")
    assert state.focus_lot_id == 5002
    assert "5002" in reply.text and [t.ref for t in reply.tags if t.kind == "LOT"] == [5002]


def test_the_next_lot_after_the_last_says_there_is_none():
    last = SHOWN.model_copy(update={"focus_lot_id": 5003})
    reply, state = ask("et le suivant ?", state=last, language="fr")
    assert reply.outcome == "refused" and "suivant" in reply.text
    assert state.focus_lot_id == 5003


def test_compare_adds_a_shown_lot_to_the_chosen_ones():
    reply, state = ask("compare avec le lot 5003", state=SHOWN, language="fr")
    assert reply.outcome == "answered" and state.chosen_lot_ids == (5003,)
    assert {t.ref for t in reply.tags if t.kind == "LOT"} == {5001, 5003}
    assert [t.ref for t in reply.tags if t.kind == "CHOIX"] == [5003]


def test_compare_refuses_a_lot_that_was_not_shown():
    reply, state = ask("compare avec le lot 6001", state=SHOWN, language="fr")
    assert reply.outcome == "refused" and state.chosen_lot_ids == ()


def test_compare_stops_at_three_chosen_lots():
    full = SHOWN.model_copy(update={"chosen_lot_ids": (5001, 5002, 5003)})
    # a fourth lot cannot be shown (the list holds three), so the limit is reached with one more shown lot
    reply, state = ask("compare avec le lot 5003", state=full.model_copy(update={"chosen_lot_ids": (1, 2, 3)}),
                       language="fr")
    assert reply.outcome == "refused" and state.chosen_lot_ids == (1, 2, 3)
