import pytest
from pydantic import TypeAdapter, ValidationError

from modules.dalila_widget import contract
from modules.dalila_widget.models import (
    AggregateSource,
    AnswerSource,
    ConversationRequest,
    LegacyChatRequest,
    PageContext,
    RowSource,
    SiteKey,
    WidgetRequest,
)


@pytest.mark.parametrize("text, ok", [("", False), ("   \n", False), ("a", True), ("a" * 1000, True),
                                      ("a" * 1001, False), (" " + "a" * 1000 + " ", True)])
def test_question_length_boundaries(text, ok):
    if ok:
        assert ConversationRequest(question=text, context=PageContext(), channel="widget").question
    else:
        with pytest.raises(ValidationError):
            ConversationRequest(question=text, context=PageContext(), channel="widget")


def test_question_is_stripped():
    assert WidgetRequest(question="  bonjour  ").question == "bonjour"


@pytest.mark.parametrize("field", ["zone_code", "lot_id"])
@pytest.mark.parametrize("value", [0, -1, 1.5, "3", True])
def test_context_refuses_bad_ids(field, value):
    with pytest.raises(ValidationError):
        PageContext(**{field: value})


def test_context_accepts_positive_ids_and_none():
    assert PageContext(zone_code=1, lot_id=2).lot_id == 2
    assert PageContext().zone_code is None and PageContext().language == "fr"


def test_context_refuses_unknown_language_and_extra():
    with pytest.raises(ValidationError):
        PageContext(language="de")
    with pytest.raises(ValidationError):
        PageContext(extra=1)


def test_widget_body_forbids_extra_fields():
    with pytest.raises(ValidationError):
        WidgetRequest.model_validate({"question": "q", "context": {}, "other": 1})


def test_legacy_request_ignores_extra_fields():
    req = LegacyChatRequest.model_validate({"question": "q", "lang": "ar", "session_id": "s", "old_field": 1})
    assert (req.question, req.lang, req.session_id) == ("q", "ar", "s")


@pytest.mark.parametrize("lang", ["de", "", None, 3])
def test_legacy_lang_falls_back_to_french(lang):
    assert LegacyChatRequest.model_validate({"question": "q", "lang": lang}).lang == "fr"


def test_legacy_lang_optional_and_question_still_bounded():
    assert LegacyChatRequest.model_validate({"question": "q"}).lang == "fr"
    with pytest.raises(ValidationError):
        LegacyChatRequest.model_validate({"question": "a" * 1001})


def test_site_key_has_no_hash_or_secret_field():
    assert not [n for n in SiteKey.model_fields if "hash" in n or "secret" in n]
    assert "secret_sha256" not in contract.__dict__


def test_answer_source_parses_by_kind():
    adapter = TypeAdapter(AnswerSource)
    row = adapter.validate_python({"kind": "row", "table": "t", "column": "c", "row": "1"})
    agg = adapter.validate_python({"kind": "aggregate", "table": "t", "filter": "zone=1", "count": 0})
    assert isinstance(row, RowSource) and isinstance(agg, AggregateSource)
    assert agg.count == 0 and agg.data_version is None


def test_answer_source_refuses_negative_count_and_unknown_kind():
    adapter = TypeAdapter(AnswerSource)
    with pytest.raises(ValidationError):
        adapter.validate_python({"kind": "aggregate", "table": "t", "filter": "f", "count": -1})
    with pytest.raises(ValidationError):
        adapter.validate_python({"kind": "other", "table": "t"})


def test_models_are_frozen():
    with pytest.raises(ValidationError):
        PageContext().language = "ar"
