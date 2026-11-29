"""dalila_assistant contract: the request's one-of rule, text bounds, ids, the state and the blocks."""
import pytest
from pydantic import ValidationError

from modules.dalila_assistant.contract import (
    AssistantReply, AssistantRequest, Focus, ParagraphBlock, SpokenAskRequest, TableBlock, health)
from modules.dalila_assistant.routes import ROUTE_MODULES
from modules.dalila_assistant.routes.base import AssistantState
from modules.dalila_assistant.models import RouteName
from typing import get_args

DEVICE = "d" * 20
CONVERSATION = "a" * 32


def request(**fields):
    return AssistantRequest(**{"device_id": DEVICE, **fields})


def test_exactly_one_of_text_or_choice():
    assert request(text="hello").choice is None
    assert request(choice="zone:12").text is None
    with pytest.raises(ValidationError):
        request()
    with pytest.raises(ValidationError):
        request(text="hello", choice="zone:12")


@pytest.mark.parametrize("length, accepted", [(0, False), (1, True), (500, True), (501, False)])
def test_text_length_bounds(length, accepted):
    if accepted:
        assert len(request(text="x" * length).text) == length
    else:
        with pytest.raises(ValidationError):
            request(text="x" * length)


def test_text_is_trimmed_before_the_bounds():
    assert request(text="  hi  ").text == "hi"
    with pytest.raises(ValidationError):
        request(text="   ")
    assert len(request(text=" " + "x" * 500 + " ").text) == 500


@pytest.mark.parametrize("fields", [
    {"device_id": "short", "text": "hi"},
    {"device_id": "bad id with spaces!!", "text": "hi"},
    {"conversation_id": "A" * 32, "text": "hi"},
    {"conversation_id": "a" * 31, "text": "hi"},
    {"choice": "NotAKey"},
])
def test_bad_ids_and_keys_are_refused(fields):
    with pytest.raises(ValidationError):
        AssistantRequest(**{"device_id": DEVICE, **fields})


def test_request_and_spoken_request_refuse_unknown_fields_and_bad_channel():
    with pytest.raises(ValidationError):
        request(text="hi", extra_field=1)
    with pytest.raises(ValidationError):
        request(text="hi", channel="fax")
    with pytest.raises(ValidationError):
        SpokenAskRequest(device_id=DEVICE, transcript="x" * 501)
    assert SpokenAskRequest(device_id=DEVICE, transcript="x" * 500).conversation_id is None


def test_state_refuses_an_unknown_field_and_four_focus_lots():
    assert AssistantState(focus_lot_ids=(1, 2, 3)).focus_lot_ids == (1, 2, 3)
    with pytest.raises(ValidationError):
        AssistantState(question="where is the land")
    with pytest.raises(ValidationError):
        AssistantState(focus_lot_ids=(1, 2, 3, 4))
    with pytest.raises(ValidationError):
        AssistantState(listed_lot_ids=(1, 2, 3, 4))
    with pytest.raises(ValidationError):
        Focus(lot_ids=[1, 2, 3, 4])


def test_table_row_longer_than_its_columns_is_refused():
    assert TableBlock(columns=["a", "b"], rows=[["1", "2"], ["3"]]).type == "table"
    with pytest.raises(ValidationError):
        TableBlock(columns=["a", "b"], rows=[["1", "2", "3"]])
    with pytest.raises(ValidationError):
        TableBlock(columns=["a"], rows=[["1"]] * 21)


def test_reply_blocks_are_a_discriminated_union():
    reply = AssistantReply.model_validate({
        "conversation_id": CONVERSATION, "route": "zone_facts", "outcome": "code_answer", "text": "t",
        "language": "fr", "script": "latin", "model_written": False,
        "blocks": [{"type": "paragraph", "text": "p"}, {"type": "table", "columns": ["a"], "rows": [["1"]]}],
    })
    assert isinstance(reply.blocks[0], ParagraphBlock) and reply.blocks[1].type == "table"
    with pytest.raises(ValidationError):
        AssistantReply.model_validate({**reply.model_dump(), "blocks": [{"type": "html", "text": "<b>"}]})


def test_route_modules_cover_every_route_but_off_topic_and_unclear():
    assert set(ROUTE_MODULES) == set(get_args(RouteName)) - {"off_topic", "unclear"}


def test_health_reports_no_schema():
    status = health()
    assert status.module == "dalila_assistant" and status.db_schema is None
