"""The agent through the real inference contract, gate and meter, with the in-process fake adapter.

No network, no real model. Only `app` may import inference's runtime, fake adapter and test helpers.
Every date and number is invented. The fake model is scripted: each call, decide or generate, takes the
next entry of its script, so the order below is the order of the calls (route, then draft, then redraft).
"""
import re
from datetime import date

import pytest
from langchain_core import globals as lc_globals
from langchain_core.tracers import context as tracer_context
from pydantic import BaseModel, Field

from kernel.config import InferenceSettings, Settings
from modules.agent.contract import TRACING_ENV_VARS, AgentRequest, AgentSpec, Route, ToolSpec, run
from modules.agent.sample import sample_agent
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, http_model, write_registry

QUESTION = "Combien de jours restent avant le 2031-04-17 ?"
CONTEXT = {"as_of": date(2031, 3, 1)}
COUNT = "47"  # 2031-03-01 to 2031-04-17
DECISION_INSTRUCTION = "Choose exactly one of the following options."
ROUTE_DELAI = "reply:A"
ROUTE_HORS_SUJET = "reply:B"
GOOD = "reply:Il reste ⟦F3⟧ jours avant le ⟦F1⟧."
EXPECTED = f"Il reste {COUNT} jours avant le 2031-04-17."
ALTERED = re.compile(r"[-−+(]\s*47|4747|47\.ALT|47[A-Za-z]")


class RecordingAdapter(FakeAdapter):
    """A FakeAdapter that keeps every message list it is asked to send."""

    def __init__(self, script=None):
        super().__init__(script)
        self.sent: list[list[str]] = []

    def chat(self, call, budget):
        self.sent.append([m.content for m in call.messages])
        return super().chat(call, budget)


@pytest.fixture(autouse=True)
def clean_tracing(monkeypatch):
    for name in TRACING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)
    monkeypatch.setattr(tracer_context, "_configure_hooks", list(tracer_context._configure_hooks))
    monkeypatch.setattr(lc_globals, "_debug", False, raising=False)
    monkeypatch.setattr(lc_globals, "_verbose", False, raising=False)


@pytest.fixture
def harness(tmp_path):
    runtimes = []

    def build(models, script=None, adapters=None):
        tasks = [
            {"task": "agent.sample_route", "operation": "decide", "priority": "live", "model": models[0]["id"]},
            {"task": "agent.sample_bind", "operation": "decide", "priority": "live", "model": models[0]["id"]},
            {"task": "agent.sample_draft", "operation": "generate", "priority": "live", "model": models[0]["id"]},
        ]
        path = write_registry(tmp_path, models, tasks)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
            live_backoff_s=0.01, background_backoff_s=0.01))
        adapter = RecordingAdapter(script)
        sink = MemorySink()
        rt = build_runtime(settings, adapters=adapters or {"fake": adapter},
                           meter=AsyncMeter(sink, flush_interval_s=0.05))
        rt.test_adapter, rt.test_sink = adapter, sink
        runtimes.append(rt)
        return rt

    yield build
    for rt in runtimes:
        shutdown(rt, timeout_s=0.5)


def scripted(harness, *entries):
    return harness([fake_model("fake.main", decide_mode="verbalized")], {"fake.main": list(entries)})


def ask(rt, spec=None, question=QUESTION, **request):
    request.setdefault("level", "internal")
    request.setdefault("context", CONTEXT)
    with use_runtime(rt):
        return run(spec or sample_agent(), AgentRequest(question=question, **request))


OPTION_LINE = re.compile(r"^\[[A-Z]\] (.*)$")


def agent_messages(rt) -> list[str]:
    """Every message the agent put in a request. Of the message inference appends to a decision, only the
    option text of each `[A] ...` line is kept: the agent wrote it (route description or token); inference's
    own instruction lines and JSON example are dropped."""
    out: list[str] = []
    for call in rt.test_adapter.sent:
        for text in call:
            if text.startswith(DECISION_INSTRUCTION):
                out += [m.group(1) for line in text.split("\n") if (m := OPTION_LINE.match(line))]
            else:
                out.append(text)
    return out


def numeric_outside_tokens(text: str) -> bool:
    outside = re.sub("⟦F[1-9][0-9]{0,2}⟧", "", text)
    return any(ch.isnumeric() or ch.isdigit() for ch in outside)


def test_sample_tool_call_runs_end_to_end(harness):
    rt = scripted(harness, ROUTE_DELAI, GOOD)
    reply = ask(rt)
    assert reply.outcome == "answered"
    assert reply.route == "delai"
    assert reply.text == EXPECTED
    by_path = {f.path: f for f in reply.facts if f.source == "tool"}
    assert by_path["days"].value == int(COUNT) and by_path["days"].display == COUNT
    prompts = "\n".join(agent_messages(rt))
    # the option lines of the route decision are scanned too, not skipped with inference's instruction
    assert sample_agent().routes[0].description in agent_messages(rt)
    assert sample_agent().routes[1].description in agent_messages(rt)
    assert COUNT not in prompts and "2031" not in prompts
    assert not numeric_outside_tokens(prompts)
    rt.meter.flush(2.0)
    rows = rt.test_sink.rows
    assert {r.task for r in rows} == {"agent.sample_route", "agent.sample_draft"}
    assert all(r.outcome == "ok" for r in rows)


def test_changed_number_never_reaches_the_reply(harness):
    wrong = "reply:Il reste 99 jours avant le ⟦F1⟧."
    rt = scripted(harness, ROUTE_DELAI, wrong, wrong)
    reply = ask(rt)
    assert reply.outcome == "fallback"
    assert len(rt.test_adapter.sent) == 3  # route, draft, one redraft
    assert "99" not in reply.text
    assert COUNT in reply.text
    assert not numeric_outside_tokens("\n".join(agent_messages(rt)))


@pytest.mark.parametrize("first, second", [
    ("reply:Il reste -(⟦F3⟧) jours.", "reply:Il reste ⟦F3⟧⟦F3⟧ jours."),
    ("reply:Il reste (-⟦F3⟧) jours.", "reply:Il reste ⟦F3⟧.ALT jours."),
])
def test_altered_tokens_never_reach_the_reply(harness, first, second):
    rt = scripted(harness, ROUTE_DELAI, first, second)
    reply = ask(rt)
    assert reply.outcome == "fallback"
    assert len(rt.test_adapter.sent) == 3  # route, draft, one redraft
    assert reply.text.count(COUNT) == 1
    assert f"• Jours restants : {COUNT}" in reply.text.split("\n")
    assert ALTERED.search(reply.text) is None
    assert not numeric_outside_tokens("\n".join(agent_messages(rt)))


def test_negative_user_number_is_not_bound_as_positive(harness):
    class In(BaseModel):
        count: int = Field(ge=0)

    class Out(BaseModel):
        doubled: int

    calls = []

    def double(count):
        calls.append(count)
        return Out(doubled=2 * count)

    tool = ToolSpec(name="double_count", description="Double un entier positif.", input_model=In, output_model=Out,
                    func=double, level="internal")
    base = sample_agent()
    spec = AgentSpec(
        name="sample", route_task=base.route_task, bind_task=base.bind_task, draft_task=base.draft_task,
        routes=[Route(name="delai", description=base.routes[0].description, tools=["double_count"]), base.routes[1]],
        tools=[tool], system_prompt=base.system_prompt)
    rt = scripted(harness, ROUTE_DELAI)
    reply = ask(rt, spec, question="Quel est le double de -7 ?")
    assert reply.outcome == "needs_input"
    assert calls == []
    assert reply.tool_calls[-1].error == "ValidationError"


def test_confidential_run_with_external_model_sends_nothing(harness):
    external = RecordingAdapter()
    rt = harness([http_model("ext.main", clearance="internal")], adapters={"lunaroute": external})
    reply = ask(rt, level="confidential")
    assert reply.outcome == "unavailable"
    assert reply.trace[-1].error == "PolicyBlocked"
    assert external.calls == [] and external.sent == []


def test_out_of_scope_question(harness):
    rt = scripted(harness, ROUTE_HORS_SUJET)
    reply = ask(rt, question="Quelle est la capitale de la France ?")
    assert reply.outcome == "out_of_scope"
    assert reply.text == "Cette question est hors du périmètre de cet assistant."
    rt.meter.flush(2.0)
    assert {r.task for r in rt.test_sink.rows} == {"agent.sample_route"}
    assert len(rt.test_adapter.sent) == 1
