"""The explicit transition table of the guided request, and its refusals."""
import pytest
from pydantic import ValidationError

from modules.dalila_conversation.contract import MAX_REQUESTED_AREA, ChoiceOption, DialogueState
from modules.dalila_conversation.flow import TransitionRefused, next_state
from modules.dalila_conversation.tests.conversation_helpers import labels


def option(key: str, value: int | None = None) -> ChoiceOption:
    return ChoiceOption(key=key, labels=labels(key, key), value=value)


def test_governorate_choice_moves_to_the_zone_step():
    moved = next_state(DialogueState(), choice=option("governorate:10", 10))
    assert (moved.step, moved.governorate_id, moved.zone_code) == ("zone", 10, None)


def test_zone_choice_moves_to_the_area_step():
    state = DialogueState(step="zone", governorate_id=10)
    moved = next_state(state, choice=option("zone:3", 3))
    assert (moved.step, moved.zone_code, moved.requested_area) == ("area", 3, None)


def test_any_zone_moves_to_the_area_step_with_no_zone():
    moved = next_state(DialogueState(step="zone", governorate_id=10), choice=option("zone:any"))
    assert (moved.step, moved.zone_code) == ("area", None)


def test_area_moves_to_the_ranking_step():
    moved = next_state(DialogueState(step="area", governorate_id=10, zone_code=3), area=5000)
    assert (moved.step, moved.requested_area) == ("ranked", 5000)


def test_lot_choice_moves_to_done_and_records_the_preference():
    state = DialogueState(step="ranked", shown_lot_ids=(1001, 1002, 1003))
    moved = next_state(state, choice=option("lot:1002", 1002))
    assert (moved.step, moved.chosen_lot_ids) == ("done", (1002,))


def test_another_zone_from_ranked_widens_back_to_the_area_step():
    state = DialogueState(step="ranked", governorate_id=10, zone_code=3, requested_area=5000,
                          shown_lot_ids=(1001,))
    moved = next_state(state, choice=option("zone:2", 2))
    assert (moved.step, moved.zone_code, moved.requested_area, moved.shown_lot_ids) == ("area", 2, None, ())


@pytest.mark.parametrize("state, choice, area", [
    (DialogueState(), option("zone:3", 3), None),                     # a zone key at the governorate step
    (DialogueState(), option("lot:1", 1), None),
    (DialogueState(step="zone", governorate_id=10), option("governorate:10", 10), None),
    (DialogueState(step="area"), None, None),                          # no surface
    (DialogueState(step="area"), option("lot:1", 1), None),
    (DialogueState(step="done"), option("lot:1", 1), None),
])
def test_choice_of_wrong_step_refused(state, choice, area):
    with pytest.raises(TransitionRefused):
        next_state(state, choice=choice, area=area)


@pytest.mark.parametrize("area, accepted", [(0, False), (1, True), (MAX_REQUESTED_AREA, True),
                                            (MAX_REQUESTED_AREA + 1, False)])
def test_requested_area_boundaries(area, accepted):
    state = DialogueState(step="area")
    if accepted:
        assert next_state(state, area=area).requested_area == area
    else:
        with pytest.raises(TransitionRefused):
            next_state(state, area=area)


def test_restart_keeps_language_and_clears_the_rest():
    state = DialogueState(step="ranked", governorate_id=10, zone_code=3, requested_area=5000,
                          shown_lot_ids=(1001,), chosen_lot_ids=(1001,), language="ar", script="arabic")
    fresh = next_state(state, choice=option("flow:restart"))
    assert fresh == DialogueState(language="ar", script="arabic")


@pytest.mark.parametrize("chosen, step", [((), "ranked"), ((1,), "done"), ((1, 2), "done")])
def test_chosen_lot_ids_limit_accepts_up_to_three(chosen, step):
    # the cap is reachable: the first choice moves to `done`, the next ones stay there
    state = DialogueState(step=step, shown_lot_ids=(1, 2, 3), chosen_lot_ids=chosen)
    moved = next_state(state, choice=option("lot:3", 3))
    assert moved.chosen_lot_ids == (*chosen, 3)


def test_done_accepts_a_second_and_third_shown_lot():
    first = DialogueState(step="done", shown_lot_ids=(1, 2, 3), chosen_lot_ids=(1,))
    second = next_state(first, choice=option("lot:2", 2))
    third = next_state(second, choice=option("lot:3", 3))
    assert (second.chosen_lot_ids, second.step) == ((1, 2), "done")
    assert (third.chosen_lot_ids, third.step) == ((1, 2, 3), "done")


def test_done_refuses_a_fourth_lot_at_the_cap():
    state = DialogueState(step="done", shown_lot_ids=(1, 2, 3), chosen_lot_ids=(1, 2, 3))
    with pytest.raises(TransitionRefused):
        next_state(state, choice=option("lot:2", 2))


def test_done_refuses_a_lot_chosen_twice():
    state = DialogueState(step="done", shown_lot_ids=(1, 2, 3), chosen_lot_ids=(1,))
    with pytest.raises(TransitionRefused):
        next_state(state, choice=option("lot:1", 1))


def test_done_refuses_a_lot_not_shown():
    state = DialogueState(step="done", shown_lot_ids=(1, 2, 3), chosen_lot_ids=(1,))
    with pytest.raises(TransitionRefused):
        next_state(state, choice=option("lot:4004", 4004))


def test_lot_choice_must_be_a_shown_lot():
    state = DialogueState(step="ranked", shown_lot_ids=(1001, 1002, 1003))
    with pytest.raises(TransitionRefused):
        next_state(state, choice=option("lot:4004", 4004))


def test_the_state_refuses_more_shown_lots_than_the_ranking_shows():
    with pytest.raises(ValidationError):
        DialogueState(step="ranked", shown_lot_ids=(1, 2, 3, 4))


def test_state_new_fields_are_codes_only():
    assert {"last_route", "focus_lot_id"} <= set(DialogueState.model_fields)
    assert DialogueState().last_route is None and DialogueState().focus_lot_id is None
    with pytest.raises(ValidationError):
        DialogueState(last_route="chitchat")
    with pytest.raises(ValidationError):
        DialogueState(focus_lot_id=0)
    assert DialogueState(last_route="knowledge", focus_lot_id=1).focus_lot_id == 1


def test_restart_clears_the_route_and_the_focus():
    from modules.dalila_conversation.flow import restart

    state = DialogueState(step="done", last_route="facts", focus_lot_id=1002, language="ar", script="arabic")
    fresh = restart(state)
    assert (fresh.last_route, fresh.focus_lot_id, fresh.language) == (None, None, "ar")


def test_forget_erases_the_route_and_the_focus():
    from modules.dalila_conversation import memory

    memory.reset()
    device = "device-0123456789ab"
    conversation = "c" * 32
    memory.save(device, conversation, DialogueState(last_route="facts", focus_lot_id=7))
    assert memory.begin(device, conversation)[0].focus_lot_id == 7
    memory.forget(device, conversation)
    state, new_id = memory.begin(device, conversation)
    assert new_id != conversation and (state.last_route, state.focus_lot_id) == (None, None)


@pytest.mark.parametrize("size, accepted", [(0, False), (500, True), (501, False)])
def test_typed_text_bounds_of_a_free_turn(size, accepted):
    from modules.dalila_conversation.contract import MAX_TEXT_CHARS, ConverseRequest

    assert MAX_TEXT_CHARS == 500
    if accepted:
        assert ConverseRequest(device_id="device-0123456789ab", text="a" * size).text == "a" * size
    else:
        with pytest.raises(ValidationError):
            ConverseRequest(device_id="device-0123456789ab", text="a" * size)
