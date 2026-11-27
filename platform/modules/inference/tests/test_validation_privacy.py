import json

import pytest
from pydantic import ValidationError

from modules.inference.contract import DecideRequest, EmbedRequest, GenerateRequest, Message

SENTINEL = "SENTINEL-7f3a9c-do-not-leak"
OK_MSG = {"role": "user", "content": SENTINEL, "level": "public"}

# (model, payload): each payload is invalid and carries the sentinel in text fields.
CASES = {
    "message_no_role": (Message, {"content": SENTINEL}),
    "generate_bad_role": (GenerateRequest, {"task": "a.b", "messages": [{"role": SENTINEL, "content": SENTINEL}]}),
    "generate_no_messages": (GenerateRequest, {"task": "a.b", "messages": [], "extra": SENTINEL}),
    "decide_duplicate_options": (
        DecideRequest, {"task": "a.b", "messages": [OK_MSG], "options": [SENTINEL, SENTINEL]}),
    "decide_blank_option": (
        DecideRequest, {"task": "a.b", "messages": [OK_MSG], "options": [SENTINEL, "   "]}),
    "decide_27_options": (
        DecideRequest, {"task": "a.b", "messages": [OK_MSG], "options": [f"{SENTINEL}{i}" for i in range(27)]}),
    "embed_bad_task": (EmbedRequest, {"task": SENTINEL, "texts": [SENTINEL]}),
}


def _via_constructor(cls, payload):
    return cls(**payload)


def _via_validate(cls, payload):
    return cls.model_validate(payload)


def _via_validate_json(cls, payload):
    return cls.model_validate_json(json.dumps(payload))


PATHS = [_via_constructor, _via_validate, _via_validate_json]


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.__name__)
@pytest.mark.parametrize("case", CASES)
def test_validation_errors_never_carry_input(case, path):
    cls, payload = CASES[case]
    with pytest.raises(ValidationError) as info:
        path(cls, payload)
    e = info.value
    assert e.__cause__ is None and e.__suppress_context__
    assert e.__context__ is None
    forms = [
        str(e), repr(e), e.json(),
        json.dumps(e.errors(), default=str),
        json.dumps(e.errors(include_input=True), default=str),
    ]
    for form in forms:
        assert SENTINEL not in form
    assert e.error_count() >= 1


def test_error_locations_and_types_are_kept():
    with pytest.raises(ValidationError) as info:
        GenerateRequest(task="a.b", messages=[{"role": "nobody", "content": "x"}])
    (err,) = info.value.errors()
    assert err["loc"] == ("messages", 0, "role")
    assert err["type"] == "literal_error"
    assert info.value.title == "GenerateRequest"

    with pytest.raises(ValidationError) as info:
        Message(content="x")
    (err,) = info.value.errors()
    assert err["loc"] == ("role",) and err["type"] == "missing"

    with pytest.raises(ValidationError) as info:
        DecideRequest(task="a.b", messages=[OK_MSG], options=["a", "a"])
    (err,) = info.value.errors()
    assert "duplicate options" in err["msg"]

    with pytest.raises(ValidationError) as info:
        DecideRequest(task="a.b", messages=[OK_MSG], options=[f"o{i}" for i in range(27)])
    (err,) = info.value.errors()
    assert err["loc"] == ("options",) and err["type"] == "too_long"

    with pytest.raises(ValidationError) as info:
        EmbedRequest(task="Bad", texts=["x"])
    (err,) = info.value.errors()
    assert err["loc"] == ("task",) and err["type"] == "string_pattern_mismatch"


def test_valid_requests_still_construct():
    assert Message(role="user", content="x").level is None
    assert GenerateRequest(task="a.b", messages=[OK_MSG]).messages[0].content == SENTINEL
    assert DecideRequest.model_validate({"task": "a.b", "messages": [OK_MSG], "options": ["a", "b"]}).options == ["a", "b"]
    req = EmbedRequest.model_validate_json('{"task": "a.b", "texts": ["x"], "level": "public"}')
    assert req.data_level() == "public"
