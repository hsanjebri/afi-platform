"""The closed state: references only, bounds, dependent fields, ids."""
import re
import types
import typing
from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_conversation.contract import (
    CONVERSATION_ID_PATTERN, OWNER_ID_PATTERN, ConversationState, Named, health,
)

FORBIDDEN = (float, Decimal, date, datetime, dict, list, typing.Any)


def _leaves(annotation):
    """The plain types an annotation is made of (unions and tuples opened, Literals kept whole)."""
    origin = typing.get_origin(annotation)
    if origin is typing.Literal:
        return [annotation]
    if origin in (typing.Union, types.UnionType, tuple):
        return [leaf for arg in typing.get_args(annotation) if arg is not Ellipsis for leaf in _leaves(arg)]
    return [annotation]


def _has_pattern(field) -> bool:
    return any(getattr(meta, "pattern", None) for meta in field.metadata)


def test_state_fields_are_references_only():
    for name, field in ConversationState.model_fields.items():
        for leaf in _leaves(field.annotation):
            if typing.get_origin(leaf) is typing.Literal or leaf is type(None) or leaf is int:
                continue
            assert leaf is not str or _has_pattern(field), f"{name}: free text"
            assert leaf not in FORBIDDEN, f"{name}: {leaf} is not a reference"
            assert leaf is str, f"{name}: unexpected type {leaf}"


def test_state_fields_walker_bites():
    """The walker itself rejects what it must: an unpatterned str and a float."""
    class Bad(ConversationState):
        note: str | None = None
        amount: float | None = None
    flagged = []
    for name, field in Bad.model_fields.items():
        for leaf in _leaves(field.annotation):
            if (leaf is str and not _has_pattern(field)) or leaf in FORBIDDEN:
                flagged.append(name)
    assert sorted(set(flagged)) == ["amount", "note"]


@pytest.mark.parametrize("field", ["question", "amount", "awardee"])
def test_state_forbids_extra_fields(field):
    with pytest.raises(ValidationError):
        ConversationState(**{field: "x"})


def test_lot_requires_tender_and_category_requires_nature():
    with pytest.raises(ValidationError):
        ConversationState(lot=1)
    with pytest.raises(ValidationError):
        ConversationState(category="works")
    assert ConversationState(tender=5, lot=1).lot == 1
    assert ConversationState(nature="works", category="works").category == "works"


def test_bounds():
    for bad in (0, 10000):
        with pytest.raises(ValidationError):
            ConversationState(tender=bad)
    for good in (1, 9999):
        assert ConversationState(tender=good).tender == good
    for bad in (0, 100):
        with pytest.raises(ValidationError):
            ConversationState(tender=1, lot=bad)
    for good in (1, 99):
        assert ConversationState(tender=1, lot=good).lot == good
    for bad in (-1, 3651):
        with pytest.raises(ValidationError):
            ConversationState(evaluation_max_days=bad)
    for good in (0, 3650):
        assert ConversationState(evaluation_max_days=good).evaluation_max_days == good
    for good in ("50", "50 bis"):
        assert ConversationState(article=good).article == good
    with pytest.raises(ValidationError):
        ConversationState(article="50:x")
    with pytest.raises(ValidationError):
        ConversationState(article="1" * 33)
    with pytest.raises(ValidationError):
        ConversationState(sections=("tender", "article", "procedure", "search", "tender"))


def test_id_pattern_rejects_colon_and_bad_length():
    ok = "A" * 22
    assert re.match(CONVERSATION_ID_PATTERN, ok)
    assert re.match(CONVERSATION_ID_PATTERN, "a-_" + "9" * 19)
    for bad in ("A" * 21, "A" * 23, "A" * 21 + ":", "A" * 20 + "a:", "A" * 21 + " ", "A" * 21 + "\n", ""):
        assert not re.match(CONVERSATION_ID_PATTERN, bad), repr(bad)
    assert re.match(OWNER_ID_PATTERN, "u-1_x")
    for bad in ("", "a:b", "a" * 65, "a b"):
        assert not re.match(OWNER_ID_PATTERN, bad), repr(bad)


def test_state_round_trips_as_json():
    state = ConversationState(tender=12, lot=2, topic="what_if", sections=("tender", "procedure"),
                              evaluation_max_days=30, article="50 bis", nature="works", category="works",
                              language="aeb")
    assert ConversationState.model_validate_json(state.model_dump_json()) == state
    assert ConversationState.model_validate_json("{}") == ConversationState()


def test_named_accepts_partial_and_out_of_bounds_values():
    named = Named(tenders=(10000, 0), lot=100, days=(-1, 99999), article="not a key", article_count=2)
    assert named.tenders == (10000, 0) and named.lot == 100
    assert Named() == Named(tenders=())
    with pytest.raises(ValidationError):
        ConversationState(tender=named.tenders[0])


def test_health():
    assert health().module == "proc_conversation"
