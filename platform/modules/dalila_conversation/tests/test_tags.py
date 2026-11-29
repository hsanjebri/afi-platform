"""Tags are code-owned: a zone tag, a lot and a PDF tag per ranked lot, a choice tag per recorded preference."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.agent.contract import alphabet_problems
from modules.dalila_conversation import tags
from modules.dalila_conversation.contract import DialogueState, RankedLotView, Tag


def view(lot_id: int, rank: int = 1) -> RankedLotView:
    return RankedLotView(rank=rank, lot_id=lot_id, zone_code=3, zone_name_fr="Zone 3", zone_name_ar=None,
                         area=5000, score=Decimal("0.4"), max_score=Decimal(1))


def test_tags_built_by_code_for_three_lots():
    state = DialogueState(step="ranked", governorate_id=10, zone_code=3, shown_lot_ids=(1001, 1002, 1003))
    built = tags.for_reply(state, [view(1001, 1), view(1002, 2), view(1003, 3)])
    assert [(tag.kind, tag.ref) for tag in built] == [
        ("ZONE", 3),
        ("LOT", 1001), ("PDF", 1001),
        ("LOT", 1002), ("PDF", 1002),
        ("LOT", 1003), ("PDF", 1003),
    ]


def test_pdf_tag_ref_is_lot_id():
    state = DialogueState(step="ranked")
    built = tags.for_reply(state, [view(2001)])
    assert [(tag.kind, tag.ref) for tag in built] == [("LOT", 2001), ("PDF", 2001)]


def test_no_tag_for_unshown_lot():
    state = DialogueState(step="ranked", zone_code=3, shown_lot_ids=(1001,))
    built = tags.for_reply(state, [view(1001)])
    assert [tag.ref for tag in built if tag.kind == "LOT"] == [1001]
    assert 1004 not in {tag.ref for tag in built}


def test_choice_tag_records_the_preference_only():
    state = DialogueState(step="done", zone_code=3, chosen_lot_ids=(1002,))
    built = tags.for_reply(state, [])
    assert [(tag.kind, tag.ref) for tag in built] == [("ZONE", 3), ("CHOIX", 1002)]


def test_no_zone_tag_without_a_zone():
    assert tags.for_reply(DialogueState(step="governorate"), []) == []


def test_a_tag_kind_is_closed():
    assert Tag(kind="PDF", ref=1001).ref == 1001
    with pytest.raises(ValidationError):
        Tag(kind="PRICE", ref=1001)


def test_model_cannot_emit_tag_syntax():
    # the bracket rule of the agent contract is never relaxed: a draft holding a tag is refused before rendering
    assert "char_not_allowed" in alphabet_problems("Le lot [[LOT:1]] correspond.")
    with pytest.raises(ValidationError):
        DialogueState.model_validate({"step": "ranked", "tags": [{"kind": "LOT", "ref": 1}]})


def test_lot_number_longer_than_a_label_gives_no_label():
    long = view(2001).model_copy(update={"lot_number": "L" * 40})
    built = tags.for_reply(DialogueState(step="ranked"), [long])
    assert [(tag.kind, tag.ref, tag.label) for tag in built] == [("LOT", 2001, None), ("PDF", 2001, None)]
    edge = view(2002).model_copy(update={"lot_number": " " + "L" * 32 + " "})
    assert [tag.label for tag in tags.for_reply(DialogueState(step="ranked"), [edge])] == ["L" * 32] * 2
