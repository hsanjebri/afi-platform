"""Binding: every `rank_lots` input comes from the context, so no typed number can bind another parameter."""
from modules.agent.contract import AgentRequest, run
from modules.dalila_conversation import spec as dalila_spec
from modules.dalila_conversation.contract import RANKED_TOP
from modules.dalila_conversation.tests.conversation_helpers import FakeModels, gen, use_models, using, world
from modules.dalila_tools import contract as tools
from modules.dalila_tools.contract import RankingResult

CONTEXT = {"zone_code": 1, "governorate_id": 10, "state_code": None, "nature_code": None, "min_area": None,
           "max_area": None, "requested_area": 5000, "top": RANKED_TOP}
INTRO = "Voici les lots les plus proches de votre demande."


def ask(monkeypatch, question: str, context: dict = CONTEXT, models: FakeModels | None = None):
    models = use_models(monkeypatch, models or FakeModels(generate=[gen(INTRO)]))
    with using(world()):
        reply = run(dalila_spec.DALILA_SPEC, AgentRequest(question=question, language="fr", level="internal",
                                                         context=context))
    return reply, models


def test_spec_decides_zero_params():
    tool = dalila_spec.DALILA_SPEC.tools[0]
    assert set(tool.context_params) == set(tool.input_model.model_fields)
    assert sorted(tool.context_params) == sorted(
        ["zone_code", "governorate_id", "state_code", "nature_code", "min_area", "max_area", "requested_area", "top"])


def test_every_tool_argument_is_the_context(monkeypatch):
    reply, models = ask(monkeypatch, "Classe les lots de cette zone pour la surface demandée.")
    assert reply.outcome == "answered"
    [record] = reply.tool_calls
    assert record.tool == "rank_lots" and record.ok is True
    assert set(record.arguments.values()) == {"context"}
    assert set(record.arguments) == set(CONTEXT)
    # no bind decision: the model never chooses a parameter
    assert models.decide_requests == []


def test_typed_area_does_not_bind_other_inputs(monkeypatch):
    reply, _models = ask(monkeypatch, "il me faut 5000 m2")
    assert reply.outcome == "answered"
    output = reply.outputs["rank_lots"]
    assert isinstance(output, RankingResult)
    # the ranking read exactly the context: the typed number did not fill another input
    assert output.candidates == 4
    assert {view.lot.zone_code for view in output.ranked} == {1}


def test_top_is_three_from_config(monkeypatch):
    reply, _models = ask(monkeypatch, "Classe les lots.")
    ranking = reply.outputs["rank_lots"]
    # the same tool call without `top` uses the configured default: both give the same number of cards
    with using(world()):
        default = tools.rank_lots(zone_code=1, governorate_id=10, requested_area=5000)
    assert RANKED_TOP == 3 and len(default.ranked) == RANKED_TOP
    assert len(ranking.ranked) == len(default.ranked)


def test_a_failing_tool_is_reported_not_raised(monkeypatch):
    # no import recorded: the tool raises DataNotImported, the skeleton answers `tool_failed`
    class Empty:
        def last_import(self):
            return None

    use_models(monkeypatch, FakeModels(generate=[gen(INTRO)]))
    with using(Empty()):
        reply = run(dalila_spec.DALILA_SPEC, AgentRequest(question="Classe les lots.", level="internal",
                                                          context=CONTEXT))
    assert reply.outcome == "tool_failed" and reply.outputs == {}
