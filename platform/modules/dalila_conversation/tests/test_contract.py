"""The contract of `dalila_conversation`: closed models, the request shape and the constants with their bounds."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.dalila_conversation.contract import (
    MAX_REQUESTED_AREA, MAX_TEXT_CHARS, RANKED_TOP, ChoiceOption, ConverseReply, ConverseRequest, DialogueState,
    RankedLotView, Tag,
)
from modules.dalila_conversation.tests.conversation_helpers import using, world
from modules.dalila_tools import contract as tools


def _request(**kw) -> ConverseRequest:
    args = {"device_id": "device-0123456789ab"}
    args.update(kw)
    return ConverseRequest(**args)


@pytest.mark.parametrize("size, accepted", [(15, False), (16, True), (64, True), (65, False)])
def test_device_id_pattern_boundaries(size, accepted):
    device = "d" * size
    if accepted:
        assert _request(choice="flow:restart", device_id=device).device_id == device
    else:
        with pytest.raises(ValidationError):
            _request(choice="flow:restart", device_id=device)


def test_exactly_one_of_text_or_choice():
    assert _request(text="5000").text == "5000"
    assert _request(choice="flow:restart").choice == "flow:restart"
    for kwargs in ({}, {"text": "5000", "choice": "flow:restart"}):
        with pytest.raises(ValidationError):
            _request(**kwargs)


@pytest.mark.parametrize("size, accepted", [(MAX_TEXT_CHARS, True), (MAX_TEXT_CHARS + 1, False)])
def test_text_max_chars(size, accepted):
    if accepted:
        assert len(_request(text="a" * size).text or "") == MAX_TEXT_CHARS
    else:
        with pytest.raises(ValidationError):
            _request(text="a" * size)


@pytest.mark.parametrize("key, accepted", [
    ("governorate:12", True), ("zone:any", True), ("lot:1001", True), ("flow:restart", True),
    ("zone:", False), ("Zone:any", False), ("zone:any:extra", False), ("", False),
])
def test_choice_key_pattern(key, accepted):
    if accepted:
        assert _request(choice=key).choice == key
    else:
        with pytest.raises(ValidationError):
            _request(choice=key)


def test_ranked_top_equals_tools_config_default_top():
    # `top=None` lets the tool use its configured default: the cards must be that many
    with using(world()):
        ranking = tools.rank_lots(zone_code=1, governorate_id=10, requested_area=5000)
    assert RANKED_TOP == 3
    assert len(ranking.ranked) == RANKED_TOP and ranking.candidates == 4


@pytest.mark.parametrize("area", [MAX_REQUESTED_AREA, MAX_REQUESTED_AREA + 1])
def test_requested_area_boundary(area):
    if area <= MAX_REQUESTED_AREA:
        assert DialogueState(requested_area=area).requested_area == area
    else:
        with pytest.raises(ValidationError):
            DialogueState(requested_area=area)


def test_state_is_frozen_and_refuses_unknown_fields():
    state = DialogueState(step="zone", governorate_id=10)
    with pytest.raises(ValidationError):
        state.step = "area"
    with pytest.raises(ValidationError):
        DialogueState(visitor_text="Ahmed")


def test_a_choice_label_is_written_in_every_language():
    five = {"fr": "Toutes", "ar": "كل", "en": "All", "de": "Alle", "tr": "Tümü"}
    assert ChoiceOption(key="zone:any", labels=five, value=None).labels["ar"] == "كل"
    refused = ({"fr": "Toutes", "ar": "كل"}, {**five, "tr": " "}, {**five, "ja": "全部"},
               {k: v for k, v in five.items() if k != "de"})
    for bad in refused:
        with pytest.raises(ValidationError):
            ChoiceOption(key="zone:any", labels=bad, value=None)


def test_ranked_view_carries_no_price_and_no_date():
    fields = set(RankedLotView.model_fields)
    assert fields == {"rank", "lot_id", "lot_number", "zone_code", "zone_name_fr", "zone_name_ar", "area", "score", "max_score"}
    assert not fields & {"price", "unit_price", "private_price", "date", "deadline"}


def test_converse_request_refuses_unknown_language():
    assert _request(choice="flow:restart", language=None).language is None
    for language in ("fr", "ar", "en", "de", "tr"):
        assert _request(choice="flow:restart", language=language).language == language
    for unknown in ("ja", "FR", "fr-FR", ""):
        with pytest.raises(ValidationError):
            _request(choice="flow:restart", language=unknown)


def test_health_lists_contract_functions_only():
    import inspect

    from modules.dalila_conversation import contract

    defined = {name for name, value in vars(contract).items()
               if inspect.isfunction(value) and value.__module__ == contract.__name__} - {"health"}
    assert defined == {"converse", "resume", "forget", "converse_spoken", "area_band", "sector_step_active",
                       "should_analyse", "analyse_turn"}
    assert set(contract.health().details["functions"]) == defined


def _reply(**kw) -> ConverseReply:
    args = {"conversation_id": "a" * 32, "step": "area", "text": "t", "language": "fr", "outcome": "question",
            "model_written": False}
    args.update(kw)
    return ConverseReply(**args)


def _view(**kw) -> RankedLotView:
    args = {"rank": 1, "lot_id": 7, "zone_code": 1, "zone_name_fr": "Z", "zone_name_ar": "ز", "area": 100,
            "score": Decimal("1"), "max_score": Decimal("2")}
    args.update(kw)
    return RankedLotView(**args)


def test_reply_requested_area_defaults_to_none():
    assert _reply().requested_area is None


def test_reply_requested_area_bounds():
    assert _reply(requested_area=1).requested_area == 1
    assert _reply(requested_area=MAX_REQUESTED_AREA).requested_area == MAX_REQUESTED_AREA
    for bad in (0, -1, MAX_REQUESTED_AREA + 1, "5000"):
        with pytest.raises(ValidationError):
            _reply(requested_area=bad)


def test_view_lot_number_optional():
    assert _view().lot_number is None
    assert _view(lot_number="A1").lot_number == "A1"


def test_tag_label_optional_and_bounded():
    assert Tag(kind="LOT", ref=1).label is None
    assert Tag(kind="LOT", ref=1, label="A" * 32).label == "A" * 32
    with pytest.raises(ValidationError):
        Tag(kind="LOT", ref=1, label="A" * 33)


def test_shown_lot_numbers_parallel():
    assert DialogueState(shown_lot_ids=(1, 2, 3)).shown_lot_numbers == ()
    assert DialogueState(shown_lot_ids=(1, 2, 3), shown_lot_numbers=("A1", None, "05")).shown_lot_numbers == (
        "A1", None, "05")
    with pytest.raises(ValidationError):
        DialogueState(shown_lot_ids=(1, 2, 3), shown_lot_numbers=("A1", "A2"))
    old = DialogueState(shown_lot_ids=(1, 2)).model_dump_json(exclude={"shown_lot_numbers"})
    assert "shown_lot_numbers" not in old
    assert DialogueState.model_validate_json(old).shown_lot_numbers == ()
