"""`flow.fill`: several answers of one sentence applied through the transition table, and the pending area."""
import pytest

from modules.dalila_conversation.contract import MAX_REQUESTED_AREA, RESTART_KEY, ChoiceOption, DialogueState
from modules.dalila_conversation.flow import TransitionRefused, fill, next_state
from modules.dalila_conversation.tests.conversation_helpers import labels

GOV = ChoiceOption(key="governorate:41", labels=labels("Gouv", "Gouv"), value=41)
ZONE = ChoiceOption(key="zone:7", labels=labels("Zone", "Zone"), value=7)
ANY_ZONE = ChoiceOption(key="zone:any", labels=labels("Toutes", "Toutes"), value=None)
RESTART = ChoiceOption(key=RESTART_KEY, labels=labels("Recommencer", "Recommencer"), value=None)


def test_governorate_only_moves_to_zone():
    moved = fill(DialogueState(), governorate=GOV)
    assert (moved.step, moved.governorate_id, moved.requested_area) == ("zone", 41, None)


def test_governorate_and_zone_move_to_area():
    moved = fill(DialogueState(), governorate=GOV, zone=ZONE)
    assert (moved.step, moved.governorate_id, moved.zone_code, moved.requested_area) == ("area", 41, 7, None)


def test_all_three_move_to_ranked():
    moved = fill(DialogueState(), governorate=GOV, zone=ZONE, area=5000)
    assert (moved.step, moved.governorate_id, moved.zone_code, moved.requested_area) == ("ranked", 41, 7, 5000)


def test_area_only_is_kept_pending_at_governorate():
    moved = fill(DialogueState(), area=5000)
    assert (moved.step, moved.requested_area) == ("governorate", 5000)


def test_pending_area_survives_buttons():
    state = fill(DialogueState(), area=5000)
    state = fill(state, governorate=GOV)
    assert (state.step, state.requested_area) == ("zone", 5000)
    state = fill(state, zone=ZONE)
    assert (state.step, state.zone_code, state.requested_area) == ("ranked", 7, 5000)


def test_new_area_replaces_pending():
    state = fill(DialogueState(), area=5000)
    moved = fill(state, governorate=GOV, area=800)
    assert (moved.step, moved.requested_area) == ("zone", 800)


def test_unclear_area_drops_pending():
    state = DialogueState(step="zone", governorate_id=41, requested_area=5000)
    moved = fill(state, zone=ZONE, area_unclear=True)
    assert (moved.step, moved.requested_area) == ("area", None)


def test_unclear_area_drops_pending_without_a_place():
    moved = fill(DialogueState(requested_area=5000), area_unclear=True)
    assert (moved.step, moved.requested_area) == ("governorate", None)


def test_any_zone_with_pending_area_ranks():
    state = DialogueState(step="zone", governorate_id=41, requested_area=5000)
    moved = fill(state, zone=ANY_ZONE)
    assert (moved.step, moved.zone_code, moved.requested_area) == ("ranked", None, 5000)


def test_zone_ignored_without_governorate():
    moved = fill(DialogueState(), zone=ZONE)
    assert (moved.step, moved.zone_code, moved.governorate_id) == ("governorate", None, None)


def test_governorate_ignored_at_zone_step():
    state = DialogueState(step="zone", governorate_id=41)
    other = ChoiceOption(key="governorate:42", labels=labels("G2", "G2"), value=42)
    assert fill(state, governorate=other).governorate_id == 41


@pytest.mark.parametrize("step", ["area", "ranked", "done"])
def test_refused_outside_governorate_and_zone(step):
    with pytest.raises(TransitionRefused):
        fill(DialogueState(step=step, governorate_id=41), area=5000)


def test_restart_option_refused():
    with pytest.raises(TransitionRefused):
        fill(DialogueState(requested_area=5000), governorate=RESTART)
    with pytest.raises(TransitionRefused):
        fill(DialogueState(step="zone", governorate_id=41), zone=RESTART)


def test_restart_clears_pending_area():
    pending = fill(DialogueState(), area=5000)
    assert next_state(pending, choice=RESTART).requested_area is None


def test_wrong_kind_of_button_refused():
    with pytest.raises(TransitionRefused):
        fill(DialogueState(), governorate=ZONE)
    with pytest.raises(TransitionRefused):
        fill(DialogueState(step="zone", governorate_id=41), zone=GOV)


def test_out_of_range_area_refused():
    state = DialogueState(step="zone", governorate_id=41)
    with pytest.raises(TransitionRefused):
        fill(state, zone=ZONE, area=MAX_REQUESTED_AREA + 1)


def test_widening_clears_shown_lot_numbers():
    state = DialogueState(step="ranked", governorate_id=41, zone_code=7, requested_area=5000,
                          shown_lot_ids=(1, 2), shown_lot_numbers=("A1", None))
    moved = next_state(state, choice=ZONE)
    assert (moved.shown_lot_ids, moved.shown_lot_numbers) == ((), ())


def test_governorate_and_zone_choices_clear_shown_lot_numbers():
    state = DialogueState(step="zone", governorate_id=41, shown_lot_ids=(1,), shown_lot_numbers=("A1",))
    assert next_state(state, choice=ZONE).shown_lot_numbers == ()
    state = DialogueState(step="governorate", shown_lot_ids=(1,), shown_lot_numbers=("A1",))
    assert next_state(state, choice=GOV).shown_lot_numbers == ()


# --- the sector step (#232) met by a typed sentence (#32) ---------------------------------------------------------

def test_governorate_only_stops_at_the_sector_step_when_sectors_are_offered():
    moved = fill(DialogueState(), governorate=GOV, sectors_offered=True)
    assert (moved.step, moved.governorate_id, moved.sector_code) == ("sector", 41, None)


def test_a_named_zone_skips_the_sector_step_without_assuming_a_sector():
    moved = fill(DialogueState(), governorate=GOV, zone=ZONE, area=5000, sectors_offered=True)
    assert (moved.step, moved.governorate_id, moved.sector_code, moved.zone_code, moved.requested_area) == \
        ("ranked", 41, None, 7, 5000)


def test_a_sentence_at_the_sector_step_keeps_the_pending_area_and_takes_a_zone():
    state = fill(DialogueState(), governorate=GOV, area=3000, sectors_offered=True)
    assert (state.step, state.requested_area) == ("sector", 3000)
    moved = fill(state, zone=ZONE, sectors_offered=True)
    assert (moved.step, moved.zone_code, moved.requested_area) == ("ranked", 7, 3000)


def test_a_new_governorate_clears_the_shown_lot_numbers():
    state = DialogueState(step="ranked", governorate_id=41, zone_code=7, requested_area=500,
                          shown_lot_ids=(1, 2), shown_lot_numbers=("A1", "A2"))
    moved = next_state(state.model_copy(update={"step": "governorate"}), choice=GOV, sectors_offered=True)
    assert (moved.shown_lot_ids, moved.shown_lot_numbers) == ((), ())
