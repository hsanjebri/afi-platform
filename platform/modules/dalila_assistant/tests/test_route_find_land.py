"""Routes find_land and guided_choice: the guided flow is reached through its contract and passed through as is."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from modules.dalila_assistant.models import TableBlock
from modules.dalila_assistant.routes import definition
from modules.dalila_assistant.routes.base import AssistantState, RouteCall, RouteContext
from modules.dalila_assistant.routes.find_land import DEFINITIONS, RANKED_TEXT, UNAVAILABLE_TEXT, updated_state
from modules.dalila_conversation import contract as conversation
from modules.dalila_conversation.contract import RESTART_KEY, ChoiceOption, ConverseReply, RankedLotView
from modules.dalila_tools import contract as tools

DEVICE = "device_find_land_01"
GUIDED_ID = "b" * 32
RESTARTED_ID = "c" * 32
# AFI lot numbers of the database ids used below: they differ from the ids on purpose (8 has no number)
LOT_NUMBERS: dict[int, str | None] = {31: "05", 12: "A1", 8: None, 40: "05"}
LOT_ZONES = {31: ("Zone Nord", "المنطقة الشمالية"), 12: ("Zone Nord", "المنطقة الشمالية"), 8: ("Zone Nord", None),
             40: ("Zone Sud", "المنطقة الجنوبية")}


@pytest.fixture(autouse=True)
def lot_sheets(monkeypatch):
    """`lot_sheet` over LOT_NUMBERS; an unknown id raises SubjectNotFound."""
    def lot_sheet(*, lot_id: int):
        if lot_id not in LOT_NUMBERS:
            raise tools.SubjectNotFound("lot")
        fr, ar = LOT_ZONES[lot_id]
        return SimpleNamespace(lot=SimpleNamespace(lot_id=lot_id, lot_number=LOT_NUMBERS[lot_id], zone_code=7,
                                                   zone_name_fr=fr, zone_name_ar=ar, area=5000))
    monkeypatch.setattr(tools, "lot_sheet", lot_sheet)


def lot(rank, lot_id, *, area=5000, zone_fr="Zone Nord", zone_ar="المنطقة الشمالية"):
    return RankedLotView(rank=rank, lot_id=lot_id, zone_code=7, zone_name_fr=zone_fr, zone_name_ar=zone_ar,
                         area=area, score=Decimal("7.50"), max_score=Decimal("10"))


def guided_reply(*, step="governorate", ranked=(), cid=GUIDED_ID, text="Dans quel gouvernorat ?", simulated=False,
                 model_written=False, problems=(), choices=()):
    return ConverseReply(conversation_id=cid, step=step, text=text, language="fr", ranked=list(ranked),
                         outcome="ranked" if ranked else "question", model_written=model_written,
                         grounding_problems=list(problems), simulated=simulated, choices=list(choices))


def lot_button(lot_id):
    """A lot button as the guided flow writes it today: its label carries the database id."""
    return ChoiceOption(key=f"lot:{lot_id}", value=lot_id,
                        labels={lang: f"Lot {lot_id}" for lang in ("fr", "ar", "en", "de", "tr")})


class Recorder:
    def __init__(self, *replies):
        self.requests = []
        self.replies = list(replies)

    def __call__(self, request):
        self.requests.append(request)
        return self.replies.pop(0)


@pytest.fixture
def record(monkeypatch):
    def install(*replies):
        recorder = Recorder(*replies)
        monkeypatch.setattr(conversation, "converse", recorder)
        return recorder
    return install


def ctx(state=None, language="fr"):
    return RouteContext(state=state or AssistantState(), language=language, script="latin", device_id=DEVICE,
                        channel="web")


def run(route, query, context):
    return definition(route).run(RouteCall(route=route, query=query), context)


def test_both_routes_are_defined_without_model_words():
    assert set(DEFINITIONS) == {"find_land", "guided_choice"}
    for name, route in DEFINITIONS.items():
        assert route.name == name and route.model_words is False
        assert not any(ch.isdigit() for ch in route.description_fr)


def test_text_at_the_governorate_step_is_sent_as_text(record):
    recorder = record(guided_reply())
    state = AssistantState(guided_conversation_id=GUIDED_ID, guided_step="governorate")
    result = run("find_land", "n7eb 5000 m2 f Kasserine", ctx(state))
    [sent] = recorder.requests
    assert (sent.text, sent.choice, sent.conversation_id) == ("n7eb 5000 m2 f Kasserine", None, GUIDED_ID)
    assert (sent.device_id, sent.language, sent.channel) == (DEVICE, "fr", "web")
    assert result.outcome == "guided" and result.guided.text == "Dans quel gouvernorat ?"
    assert set(result.code_text.values()) == {"Dans quel gouvernorat ?"}


@pytest.mark.parametrize("step", ["ranked", "done"])
def test_a_new_search_after_ranking_restarts_first(record, step):
    recorder = record(guided_reply(cid=RESTARTED_ID), guided_reply(cid=RESTARTED_ID))
    state = AssistantState(guided_conversation_id=GUIDED_ID, guided_step=step, listed_lot_ids=(4, 5, 6))
    run("find_land", "je cherche 2000 m2 à Sfax", ctx(state))
    restart, search = recorder.requests
    assert (restart.choice, restart.text, restart.conversation_id) == (RESTART_KEY, None, GUIDED_ID)
    assert (search.text, search.choice, search.conversation_id) == ("je cherche 2000 m2 à Sfax", None, RESTARTED_ID)


def test_a_first_search_sends_no_restart(record):
    recorder = record(guided_reply())
    run("find_land", "je cherche un terrain", ctx())
    [sent] = recorder.requests
    assert sent.conversation_id is None and sent.text == "je cherche un terrain"


def test_a_choice_is_passed_through_without_restart(record):
    recorder = record(guided_reply(step="done"))
    state = AssistantState(guided_conversation_id=GUIDED_ID, guided_step="ranked")
    run("guided_choice", "lot:12", ctx(state))
    [sent] = recorder.requests
    assert (sent.choice, sent.text, sent.conversation_id) == ("lot:12", None, GUIDED_ID)


def test_ranked_rows_equal_ranked_in_order(record):
    ranked = [lot(1, 31), lot(2, 12, area=None), lot(3, 8, zone_fr=None)]
    reply = guided_reply(step="ranked", ranked=ranked, simulated=True, model_written=True, problems=("x",))
    record(reply)
    result = run("find_land", "5000 m2", ctx())
    [table] = result.blocks
    assert isinstance(table, TableBlock)
    assert table.columns == ["Rang", "Lot", "Zone", "Surface", "Score"]
    assert table.rows == [["1", "05", "Zone Nord", "5000 m²", "7.5 / 10"],
                          ["2", "A1", "Zone Nord", "surface non renseignée", "7.5 / 10"],
                          ["3", "Lot sans numéro", "المنطقة الشمالية", "5000 m²", "7.5 / 10"]]
    assert result.focus.lot_ids == [31, 12, 8]
    assert result.guided == reply and result.simulated is True
    assert result.guided.model_written is True and result.guided.grounding_problems == ["x"]


def test_zone_names_follow_the_reply_language(record):
    record(guided_reply(step="ranked", ranked=[lot(1, 31, area=None)]))
    [table] = run("find_land", "أبحث عن أرض", ctx(language="ar")).blocks
    assert table.rows == [["1", "05", "المنطقة الشمالية", "المساحة غير محددة", "7.5 / 10"]]


def test_an_empty_ranked_list_gives_no_table(record):
    record(guided_reply(step="ranked", ranked=[]))
    result = run("find_land", "5000 m2", ctx())
    assert result.blocks == [] and result.focus.lot_ids == []


def test_the_guided_conversation_id_is_kept_in_the_state(record):
    record(guided_reply(step="ranked", ranked=[lot(1, 31), lot(2, 12)]))
    state = AssistantState(focus_zone_code=7, language="ar")
    result = run("find_land", "5000 m2", ctx(state))
    new = updated_state(state, result)
    assert (new.guided_conversation_id, new.guided_step) == (GUIDED_ID, "ranked")
    assert new.listed_lot_ids == (31, 12) and new.focus_lot_ids == (31, 12)
    assert (new.focus_zone_code, new.language) == (7, "ar")


def test_a_restarted_search_clears_the_listed_lots(record):
    record(guided_reply(cid=RESTARTED_ID), guided_reply(cid=RESTARTED_ID, step="area"))
    state = AssistantState(guided_conversation_id=GUIDED_ID, guided_step="ranked", listed_lot_ids=(4, 5, 6),
                           cursor=1)
    new = updated_state(state, run("find_land", "à Sfax", ctx(state)))
    assert (new.guided_conversation_id, new.guided_step, new.listed_lot_ids, new.cursor) == (
        RESTARTED_ID, "area", (), None)


@pytest.mark.parametrize("route, query", [("find_land", "5000 m2"), ("guided_choice", "zone:3")])
def test_an_error_from_converse_gives_unavailable_with_the_code_text(monkeypatch, route, query):
    def broken(request):
        raise RuntimeError("store down")
    monkeypatch.setattr(conversation, "converse", broken)
    state = AssistantState(guided_conversation_id=GUIDED_ID, guided_step="zone")
    result = run(route, query, ctx(state))
    assert result.outcome == "unavailable" and result.guided is None and result.blocks == []
    assert result.code_text == UNAVAILABLE_TEXT and set(result.code_text) == {"fr", "ar", "en", "de", "tr"}
    assert updated_state(state, result) == state


def test_lot_buttons_show_the_lot_number_and_keep_the_database_id(record):
    ranked = [lot(1, 31), lot(2, 12)]
    record(guided_reply(step="ranked", ranked=ranked, text="Voici les lots.", choices=[lot_button(31), lot_button(12)]))
    result = run("find_land", "5000 m2", ctx())
    first, second = result.guided.choices
    assert (first.key, first.value, second.key, second.value) == ("lot:31", 31, "lot:12", 12)
    assert first.labels["fr"] == "Lot 05" and first.labels["ar"] == "القطعة 05"
    assert second.labels["en"] == "Plot A1"


def test_two_shown_lots_with_one_number_get_their_zone(record):
    ranked = [lot(1, 31), lot(2, 40, zone_fr="Zone Sud")]
    record(guided_reply(step="ranked", ranked=ranked, text="Voici les lots.", choices=[lot_button(31), lot_button(40)]))
    labels = [choice.labels["fr"] for choice in run("find_land", "5000 m2", ctx()).guided.choices]
    assert labels == ["Lot 05 — Zone Nord", "Lot 05 — Zone Sud"]


def test_a_guided_text_with_a_database_id_is_replaced_by_the_code_text(record):
    ranked = [lot(1, 31), lot(2, 12)]
    record(guided_reply(step="ranked", ranked=ranked, text="Le lot 31 est le meilleur choix.", model_written=True))
    result = run("find_land", "5000 m2", ctx())
    assert result.guided.text == RANKED_TEXT["fr"] and result.guided.model_written is False
    assert set(result.code_text.values()) == {RANKED_TEXT["fr"]}


def test_an_unreadable_lot_shows_no_number_and_no_id(record):
    record(guided_reply(step="ranked", ranked=[lot(1, 999)], text="Voici les lots.", choices=[lot_button(999)]))
    result = run("find_land", "5000 m2", ctx())
    [table] = result.blocks
    assert table.rows[0][1] == "numéro indisponible"
    assert "999" not in result.guided.choices[0].labels["fr"]
    assert result.focus.lot_ids == [999]
