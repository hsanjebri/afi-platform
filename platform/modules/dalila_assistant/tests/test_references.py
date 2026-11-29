"""References against the memory: next within the listed lots, « ce lot », and comparisons."""
import pytest
from pydantic import ValidationError

from modules.dalila_assistant import references
from modules.dalila_assistant.references import NEEDS_INPUT_TEXT, Resolution, resolve
from modules.dalila_assistant.routes.base import AssistantState, RouteCall

LISTED = (101, 102, 103)


def call(route, *lots):
    return RouteCall(route=route, lot_ids=tuple(lots), query="q")


def test_next_moves_the_cursor_forward():
    result = resolve(call("next_lot"), AssistantState(listed_lot_ids=LISTED, cursor=0))
    assert result.call.lot_ids == (102,)
    assert result.call.route == "next_lot"
    assert result.cursor == 1


def test_next_after_a_ranked_turn_without_cursor_is_the_second_listed():
    assert resolve(call("next_lot"), AssistantState(listed_lot_ids=LISTED)).call.lot_ids == (102,)


def test_next_follows_the_focus_lot_when_no_cursor():
    result = resolve(call("next_lot"), AssistantState(listed_lot_ids=LISTED, focus_lot_ids=(102,)))
    assert result.call.lot_ids == (103,)
    assert result.cursor == 2


def test_cursor_at_the_last_of_three_gives_no_next_lot():
    result = resolve(call("next_lot"), AssistantState(listed_lot_ids=LISTED, cursor=2))
    assert result.call is None
    assert result.needs_input == "no_next_lot"


@pytest.mark.parametrize("route", ["next_lot", "lot_facts", "compare_lots"])
def test_an_empty_state_gives_needs_input(route):
    result = resolve(call(route), AssistantState())
    assert result.call is None
    assert result.needs_input is not None


def test_this_lot_is_the_focus_lot_then_the_listed_lot_under_the_cursor():
    assert resolve(call("lot_facts"), AssistantState(focus_lot_ids=(55,), listed_lot_ids=LISTED,
                                                     cursor=2)).call.lot_ids == (55,)
    result = resolve(call("lot_facts"), AssistantState(listed_lot_ids=LISTED, cursor=2))
    assert result.call.lot_ids == (103,)
    assert result.cursor == 2


def test_a_numbered_lot_keeps_its_number_and_moves_the_cursor_onto_it():
    result = resolve(call("lot_facts", 101), AssistantState(listed_lot_ids=LISTED, cursor=2, focus_lot_ids=(55,)))
    assert result.call.lot_ids == (101,)
    assert result.cursor == 0


def test_compare_with_one_id_adds_the_focus_lot():
    result = resolve(call("compare_lots", 12), AssistantState(focus_lot_ids=(101,)))
    assert result.call.lot_ids == (101, 12)


def test_compare_with_only_one_known_lot_gives_needs_input():
    assert resolve(call("compare_lots", 12), AssistantState()).needs_input == "too_few_lots"
    assert resolve(call("compare_lots", 12), AssistantState(focus_lot_ids=(12,))).needs_input == "too_few_lots"
    assert resolve(call("compare_lots"), AssistantState(focus_lot_ids=(12,))).needs_input == "too_few_lots"


def test_compare_without_ids_takes_the_listed_lots():
    assert resolve(call("compare_lots"), AssistantState(listed_lot_ids=LISTED)).call.lot_ids == LISTED


def test_compare_with_two_ids_is_kept():
    assert resolve(call("compare_lots", 3, 5), AssistantState(focus_lot_ids=(101,))).call.lot_ids == (3, 5)


def test_study_without_a_number_takes_the_focus_lot_and_other_routes_pass_through():
    assert resolve(call("study"), AssistantState(focus_lot_ids=(55,))).call.lot_ids == (55,)
    assert resolve(call("study"), AssistantState()).call.lot_ids == ()
    knowledge = call("knowledge")
    result = resolve(knowledge, AssistantState(cursor=1, listed_lot_ids=LISTED))
    assert result.call == knowledge
    assert result.cursor == 1


def test_a_resolution_is_a_call_or_a_reason():
    with pytest.raises(ValidationError):
        Resolution()
    with pytest.raises(ValidationError):
        Resolution(call=call("lot_facts", 1), needs_input="no_focus_lot")


def test_needs_input_texts_cover_every_reason_and_language_without_digits():
    assert set(NEEDS_INPUT_TEXT) == set(references.ReferenceReason.__args__)
    for reason, texts in NEEDS_INPUT_TEXT.items():
        assert set(texts) == {"fr", "ar", "en", "de", "tr"}, reason
        for lang, text in texts.items():
            assert text and not any(c.isdigit() for c in text), (reason, lang)
    assert any("؀" <= c <= "ۿ" for c in NEEDS_INPUT_TEXT["no_next_lot"]["ar"])
