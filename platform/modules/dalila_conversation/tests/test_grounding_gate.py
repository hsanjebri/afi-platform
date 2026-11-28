"""The gate on a model-written introduction: a lot value in the prose, a number in words, a unit word, a gap."""
from decimal import Decimal

import pytest

from modules.agent.contract import AgentReply, Fact
from modules.dalila_conversation import gate
from modules.dalila_conversation.contract import ConverseRequest, DialogueState, RankedLotView
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_conversation.texts import TEXTS
from modules.dalila_tools import contract as tools
from modules.dalila_tools.contract import RankingResult
from modules.language.contract import Rewrite

CONTEXT = {"zone_code": 1, "governorate_id": 10, "state_code": None, "nature_code": None, "min_area": None,
           "max_area": None, "requested_area": 5000, "top": 3}


@pytest.fixture
def ranking():
    with using(world()):
        return tools.rank_lots(**CONTEXT)


def views(ranking: RankingResult) -> list[RankedLotView]:
    from modules.dalila_conversation.render import ranked_views
    return ranked_views(ranking)


def fact(path: str, display: str, index: int) -> Fact:
    return Fact(token=f"⟦F{index}⟧", display=display, kind="number", source="tool", tool="rank_lots", path=path)


def reply(text: str, facts: list[Fact]) -> AgentReply:
    return AgentReply(text=text, outcome="answered", route="rank", facts=facts)


def test_clean_intro_with_candidate_count_passes(ranking):
    facts = [fact("candidates", "4", 1)]
    text = "4 lots correspondent à votre demande, les voici par ordre de préférence."
    assert gate.gate_problems(text, reply(text, facts), ranking, ranking) == []


def test_clean_intro_without_any_number_passes(ranking):
    text = "Voici les lots les plus proches de votre demande."
    assert gate.gate_problems(text, reply(text, []), ranking, ranking) == []


def test_lot_value_next_to_wrong_lot_refused(ranking):
    # the first ranked lot is 1002: writing another lot's id next to it is what the cards prevent
    shown = views(ranking)
    other = next(view for view in shown if view.lot_id != shown[0].lot_id)
    text = f"Le lot {shown[0].lot_id} offre {other.area}."
    facts = [fact("ranked.lot.lot_id", str(shown[0].lot_id), 1), fact("ranked.lot.area", str(other.area), 2)]
    problems = gate.gate_problems(text, reply(text, facts), ranking, ranking)
    assert gate.LOT_VALUE_IN_PROSE in problems


def test_a_score_or_a_rank_in_the_prose_is_refused(ranking):
    shown = views(ranking)
    text = f"Le premier lot a un score de {shown[0].score}."
    facts = [fact("ranked.score", format(shown[0].score, "f"), 1)]
    assert gate.LOT_VALUE_IN_PROSE in gate.gate_problems(text, reply(text, facts), ranking, ranking)


@pytest.mark.parametrize("words", ["quatre mille mètres carrés", "4 000", "5000 m2", "4,5"])
def test_number_in_words_or_unit_after_value_refused(ranking, words):
    text = f"Le lot retenu fait {words}."
    problems = gate.gate_problems(text, reply(text, []), ranking, ranking)
    assert problems and problems != [gate.LOT_VALUE_IN_PROSE]


def test_unit_word_after_value_refused(ranking):
    facts = [fact("candidates", "4", 1)]
    text = "4 lots correspondent."
    assert gate.gate_problems(text, reply(text, facts), ranking, ranking) == []
    # the same value followed by a unit word written by the model is refused
    problems = gate.gate_problems("4 points correspondent.", reply("4 points correspondent.", facts), ranking, ranking)
    assert problems == ["unit_after_value"]


def test_single_word_between_values_refused(ranking):
    facts = [fact("candidates", "4", 1), fact("candidates_source.aggregate.count", "9", 2)]
    text = "4 et 9."
    problems = gate.gate_problems(text, reply(text, facts), ranking, ranking)
    assert "word_between_values" in problems


def test_another_tool_number_is_a_count_mismatch(ranking):
    facts = [fact("candidates", "4", 1), fact("candidates_source.aggregate.count", "9", 2)]
    text = "4 lots, dont 9 en attente."
    problems = gate.gate_problems(text, reply(text, facts), ranking, ranking)
    assert gate.COUNT_MISMATCH in problems


def test_agent_ranking_missing_is_ranked_mismatch(ranking):
    text = "Voici les lots."
    assert gate.gate_problems(text, reply(text, []), ranking, None) == [gate.RANKED_MISMATCH]


def test_agent_ranking_different_is_ranked_mismatch(ranking):
    # the same three lots, the first two swapped: the agent did not see the ranking code computed
    swapped = ranking.model_copy(update={"ranked": [ranking.ranked[1], ranking.ranked[0], *ranking.ranked[2:]]})
    text = "Voici les lots."
    assert gate.gate_problems(text, reply(text, []), ranking, swapped) == [gate.RANKED_MISMATCH]


def test_the_absence_of_the_cards_facts_in_the_prose_is_not_a_problem(ranking):
    # the cards are drawn by code: the tool facts cannot all appear in one sentence, and that is not a problem
    facts = [fact("ranked.lot.lot_id", "1002", 1), fact("ranked.lot.area", "5000", 2), fact("candidates", "4", 3)]
    text = "4 lots correspondent à votre demande."
    assert gate.gate_problems(text, reply(text, facts), ranking, ranking) == []


def test_an_empty_intro_is_not_checked(ranking):
    assert gate.gate_problems("", reply("", []), ranking, ranking) == []


# ---- the gate inside a turn -------------------------------------------------------------------------------------

ARABIC_STATE = DialogueState(step="area", governorate_id=10, zone_code=1, language="ar", script="arabic")


@pytest.fixture
def arabic_turn(monkeypatch):
    """A device whose next turn is Arabic; the ranking reads the world and the agent is stubbed."""
    from modules.dalila_conversation import memory, service
    memory.reset()
    conversation_id = "f" * 32
    memory.save(DEVICE, conversation_id, ARABIC_STATE)
    with using(world()):
        yield service, memory, conversation_id
    memory.reset()


def keep_rewrite(monkeypatch, service):
    """The rewrite is not the subject of a test: keep the text as it is."""
    monkeypatch.setattr(service.language, "rewrite_reply",
                        lambda text, language, script, **kw: Rewrite(text=text, rewritten=False, language="ar",
                                                                     script="Arab", reason="unavailable"))


def test_gate_runs_on_rewritten_text(arabic_turn, monkeypatch):
    service, _memory, conversation_id = arabic_turn
    stub_agent(monkeypatch, text="هذه هي الأقساط الأقرب إلى طلبكم.")
    monkeypatch.setattr(service.language, "rewrite_reply",
                        lambda text, language, script, **kw: Rewrite(text=f"{text} 12", rewritten=True,
                                                                     language="ar", script="Arab",
                                                                     reason="rewritten"))
    reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text="5000"))
    assert reply.outcome == "fallback" and reply.model_written is False
    assert "unmatched_digit" in reply.grounding_problems
    assert "12" not in reply.text


def test_fallback_keeps_code_ranked_cards(arabic_turn, monkeypatch):
    service, _memory, conversation_id = arabic_turn
    keep_rewrite(monkeypatch, service)
    stub_agent(monkeypatch, text="Le lot 1002 offre 5000.")
    reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text="5000"))
    assert reply.outcome == "fallback" and reply.model_written is False
    assert len(reply.ranked) == 3 and [view.rank for view in reply.ranked] == [1, 2, 3]
    assert reply.text == TEXTS["intro_fallback"]["ar"]
    assert not any(str(view.lot_id) in reply.text for view in reply.ranked)


def assert_cards_equal(shown, ranking: RankingResult) -> None:
    """Every card field equals the tool output, in order."""
    expected = views(ranking)
    assert len(shown) == len(expected) == 3
    for view, want in zip(shown, expected, strict=True):
        assert view.rank == want.rank
        assert view.lot_id == want.lot_id
        assert view.zone_code == want.zone_code
        assert view.zone_name_fr == want.zone_name_fr
        assert view.zone_name_ar == want.zone_name_ar
        assert view.area == want.area
        assert view.score == want.score
        assert view.max_score == want.max_score


def test_missing_agent_ranking_refuses_the_prose_and_keeps_code_cards(arabic_turn, monkeypatch):
    service, _memory, conversation_id = arabic_turn
    keep_rewrite(monkeypatch, service)

    def run(spec, request):
        return AgentReply(text="هذه هي الأقساط.", outcome="answered", route="rank", facts=[], outputs={})

    monkeypatch.setattr(service.agent, "run", run)
    code_ranking = tools.rank_lots(**CONTEXT)
    reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text="5000"))
    assert (reply.outcome, reply.model_written) == ("fallback", False)
    assert reply.grounding_problems == [gate.RANKED_MISMATCH]
    assert reply.text == TEXTS["intro_fallback"]["ar"]
    assert_cards_equal(reply.ranked, code_ranking)


def test_different_agent_ranking_refuses_the_prose_and_keeps_code_cards(arabic_turn, monkeypatch):
    service, _memory, conversation_id = arabic_turn
    keep_rewrite(monkeypatch, service)
    code_ranking = tools.rank_lots(**CONTEXT)
    swapped = code_ranking.model_copy(update={"ranked": [code_ranking.ranked[1], code_ranking.ranked[0],
                                                         code_ranking.ranked[2]]})

    def run(spec, request):
        return AgentReply(text="هذه هي الأقساط.", outcome="answered", route="rank", facts=[],
                          outputs={"rank_lots": swapped})

    monkeypatch.setattr(service.agent, "run", run)
    reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text="5000"))
    assert (reply.outcome, reply.model_written) == ("fallback", False)
    assert reply.grounding_problems == [gate.RANKED_MISMATCH]
    assert_cards_equal(reply.ranked, code_ranking)
