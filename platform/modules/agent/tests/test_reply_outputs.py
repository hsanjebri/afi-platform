"""`AgentReply.outputs` hands a product the exact tool output the graph saw: one call, no second run."""
from pydantic import BaseModel

from modules.agent import service
from modules.agent.contract import AgentReply, AgentRequest, AgentSpec, Route, ToolSpec, run
from modules.inference.contract import GenerateResult

from .fakes import FakeModels, make_usage


class In(BaseModel):
    zone: int


class Out(BaseModel):
    lot: int
    area: int


def ranked(zone):
    return Out(lot=1000 + zone, area=5000)


def spec() -> AgentSpec:
    tool = ToolSpec(name="rank", description="Classe les lots d'une zone.", input_model=In, output_model=Out,
                    func=ranked, level="internal", context_params=["zone"])
    return AgentSpec(name="demo", route_task="demo.route", bind_task="demo.bind", draft_task="demo.draft",
                     routes=[Route(name="rank", description="Classement des lots d'une zone.", tools=["rank"])],
                     tools=[tool], system_prompt="Tu classes des lots.")


def test_tool_output_returned_identical(monkeypatch):
    models = FakeModels(generate=[GenerateResult(task="demo.draft", text="Voici le classement.",
                                                 usage=make_usage())])
    monkeypatch.setattr(service, "InferenceModels", lambda: models)
    reply = run(spec(), AgentRequest(question="Classe les lots.", context={"zone": 7}))
    assert reply.outcome == "answered"
    output = reply.outputs["rank"]
    assert isinstance(output, Out) and output == Out(lot=1007, area=5000)
    # the facts the gate checks come from that very output, never from a second call
    assert {f.display for f in reply.facts if f.source == "tool"} == {"1007", "5000"}


def test_outputs_are_neither_repr_nor_serialised():
    reply = AgentReply(text="Rien.", outcome="answered", outputs={"rank": Out(lot=1, area=2)})
    assert "Out(" not in repr(reply)
    assert "outputs" not in reply.model_dump() and "outputs" not in reply.model_dump_json()


def test_decision_is_unused_when_the_only_tool_is_all_context(monkeypatch):
    models = FakeModels(generate=[GenerateResult(task="demo.draft", text="Voici le classement.",
                                                 usage=make_usage())])
    monkeypatch.setattr(service, "InferenceModels", lambda: models)
    reply = run(spec(), AgentRequest(question="Classe les lots.", context={"zone": 7}))
    assert models.decide_requests == []
    assert reply.tool_calls[0].arguments == {"zone": "context"}
