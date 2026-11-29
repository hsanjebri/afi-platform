"""Route `study`: the study link's language, the lot it points to, and the needs-input cases. No PDF, no model."""
from types import SimpleNamespace

import pytest

from modules.dalila_assistant.models import StudyLink
from modules.dalila_assistant.routes import definition
from modules.dalila_assistant.routes.base import AssistantState, RouteCall, RouteContext
from modules.dalila_tools import contract as tools

DEVICE = "d" * 20
LANGS = ("fr", "ar", "en", "de", "tr")


@pytest.fixture
def sheets(monkeypatch):
    """`lot_sheet` over a fixed set of known lots; records each lot asked for. Database ids differ from AFI's lot
    numbers on purpose: id 7 is lot « 05 » of Zone Nord, id 12 is lot « A3 » of zone 5."""
    known = {7: (3, "05", "Zone Nord", "المنطقة الشمالية"), 12: (5, "A3", "Zone Sud", None)}
    asked: list[int] = []

    def lot_sheet(*, lot_id: int):
        asked.append(lot_id)
        if lot_id not in known:
            raise tools.SubjectNotFound("not_found")
        zone, number, fr, ar = known[lot_id]
        return SimpleNamespace(lot=SimpleNamespace(lot_id=lot_id, zone_code=zone, lot_number=number,
                                                   zone_name_fr=fr, zone_name_ar=ar, area=None))

    monkeypatch.setattr(tools, "lot_sheet", lot_sheet)
    return asked


def run(language="fr", lot_ids=(), focus_lot_ids=()):
    ctx = RouteContext(state=AssistantState(focus_lot_ids=tuple(focus_lot_ids), language=language),
                       language=language, script="arabic" if language == "ar" else "latin", device_id=DEVICE)
    return definition("study").run(RouteCall(route="study", lot_ids=tuple(lot_ids), query="étude"), ctx)


def test_lot_7_in_arabic_gives_an_arabic_study_link(sheets):
    result = run("ar", lot_ids=(7,))
    assert result.study == StudyLink(lot_id=7, lang="ar")
    assert result.outcome == "code_answer"
    assert sheets == [7]
    assert result.focus.lot_ids == [7]
    assert set(result.code_text) == set(LANGS)
    assert all("05" in text and "7" not in text for text in result.code_text.values())
    assert "Zone Nord" in result.code_text["fr"] and "المنطقة الشمالية" in result.code_text["ar"]


@pytest.mark.parametrize("language, expected", [("fr", "fr"), ("en", "en"), ("de", "fr"), ("tr", "fr")])
def test_study_language_is_the_reply_language_or_french(sheets, language, expected):
    assert run(language, lot_ids=(7,)).study == StudyLink(lot_id=7, lang=expected)


def test_focus_lot_is_used_when_the_question_names_none(sheets):
    assert run("fr", focus_lot_ids=(12, 7)).study == StudyLink(lot_id=12, lang="fr")
    assert sheets == [12]


def test_named_lot_wins_over_the_focus_lot(sheets):
    assert run("fr", lot_ids=(7,), focus_lot_ids=(12,)).study.lot_id == 7


def test_no_lot_gives_needs_input_without_a_tool_call(sheets):
    result = run("fr")
    assert result.outcome == "needs_input"
    assert result.study is None
    assert sheets == []
    assert set(result.code_text) == set(LANGS)


def test_unknown_lot_gives_needs_input_and_no_link(sheets):
    result = run("fr", lot_ids=(999,))
    assert result.outcome == "needs_input"
    assert result.study is None
    assert sheets == [999]
    assert all("999" not in text for text in result.code_text.values())


@pytest.mark.parametrize("error", [tools.DataNotImported(), tools.DataChanged()])
def test_missing_data_gives_unavailable(monkeypatch, error):
    def lot_sheet(*, lot_id: int):
        raise error
    monkeypatch.setattr(tools, "lot_sheet", lot_sheet)
    result = run("fr", lot_ids=(7,))
    assert result.outcome == "unavailable"
    assert result.study is None


def test_study_is_code_only():
    route = definition("study")
    assert route.model_words is False
    assert not any(ch.isdigit() for ch in route.description_fr)
    assert set(route.prompt_hint) == set(LANGS)


def test_arabic_text_is_in_arabic_letters(sheets):
    text = run("ar", lot_ids=(7,)).code_text["ar"]
    assert any("؀" <= ch <= "ۿ" for ch in text)
