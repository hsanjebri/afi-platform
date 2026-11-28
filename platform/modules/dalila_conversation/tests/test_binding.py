"""Binding: every `rank_lots` input comes from the context, so no typed number can bind another parameter."""
from modules.agent import service as agent_service
from modules.agent.contract import AgentRequest, run
from modules.dalila_conversation import spec as dalila_spec
from modules.dalila_conversation.contract import RANKED_TOP
from modules.dalila_conversation.tests.conversation_helpers import using, world
from modules.dalila_tools import service as tools_service
from modules.dalila_tools.models import RankingResult
from modules.inference.contract import GenerateResult

from modules.agent.tests.fakes import FakeModels, make_usage

CONTEXT = {"zone_code": 1, "governorate_id": 10, "state_code": None, "nature_code": None, "min_area": None,
           "max_area": None, "requested_area": 5000, "top": RANKED_TOP}
INTRO = "Voici les lots les plus proches de votre demande."


def gen(text: str = INTRO) -> GenerateResult:
    return GenerateResult(task="dalila.draft", text=text, usage=make_usage())


def ask(monkeypatch, question: str, context: dict = CONTEXT, models: FakeModels | None = None):
    models = models or FakeModels(generate=[gen()])
    monkeypatch.setattr(agent_service, "InferenceModels", lambda: models)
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
    config, _reference = tools_service.config()
    reply, _models = ask(monkeypatch, "Classe les lots.")
    ranking = reply.outputs["rank_lots"]
    assert config.ranking.default_top == RANKED_TOP == 3
    assert len(ranking.ranked) == 3


def test_a_failing_tool_is_reported_not_raised(monkeypatch):
    # no import recorded: the tool raises DataNotImported, the skeleton answers `tool_failed`
    class Empty:
        def last_import(self):
            return None

    monkeypatch.setattr(agent_service, "InferenceModels", lambda: FakeModels(generate=[gen()]))
    with using(Empty()):
        reply = run(dalila_spec.DALILA_SPEC, AgentRequest(question="Classe les lots.", level="internal",
                                                          context=CONTEXT))
    assert reply.outcome == "tool_failed" and reply.outputs == {}
