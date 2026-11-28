import contextvars
from typing import TypedDict

import langsmith
import pytest
from langchain_core import globals as lc_globals
from langchain_core.callbacks.manager import CallbackManager
from langchain_core.tracers import context as tracer_context
from langchain_core.tracers.context import register_configure_hook, tracing_v2_enabled
from langchain_core.tracers.langchain import wait_for_all_tracers
from langgraph.graph import END, START, StateGraph

from modules.agent import isolation
from modules.agent.contract import TRACING_ENV_VARS
from modules.agent.isolation import GRAPH_CONFIG, exposure, run_isolated
from modules.agent.ports import InferenceModels
from modules.inference import contract as inference
from modules.inference.contract import GenerateRequest, GenerateResult, Message

from .fakes import FakeModels, RecordingHandler, RecordingLangSmithClient, make_usage


class State(TypedDict):
    text: str
    answer: str


def build_graph(models, seen_vars=None):
    def first(state: State) -> dict:
        return {"text": state["text"] + "!"}

    def second(state: State) -> dict:
        request = GenerateRequest(task="agent.draft", messages=[Message(role="user", content=state["text"], level="public")])
        return {"answer": models.generate(request).text}

    graph = StateGraph(State)
    graph.add_node("first", first)
    graph.add_node("second", second)
    graph.add_edge(START, "first")
    graph.add_edge("first", "second")
    graph.add_edge("second", END)
    return graph.compile()


def result():
    return GenerateResult(task="agent.draft", text="done", usage=make_usage())


def guarded(models):
    """What `run` does around the graph: pre-flight, then the graph in a fresh context. Returns (outcome, error)."""
    reason = exposure()
    if reason is not None:
        return "refused", reason
    graph = build_graph(models)
    out = run_isolated(graph.invoke, {"text": "q", "answer": ""}, config=GRAPH_CONFIG)
    assert out["answer"] == "done"
    return "ran", None


def unguarded(models, handler=None):
    """The same graph with no isolation and no pre-flight: the control that proves a test is not vacuous."""
    graph = build_graph(models)
    config = {"callbacks": [handler]} if handler else None
    return graph.invoke({"text": "q", "answer": ""}, config=config)


@pytest.fixture(autouse=True)
def clean_tracing(monkeypatch):
    for name in TRACING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)
    monkeypatch.setattr(tracer_context, "_configure_hooks", list(tracer_context._configure_hooks))
    monkeypatch.setattr(lc_globals, "_debug", False, raising=False)
    monkeypatch.setattr(lc_globals, "_verbose", False, raising=False)


@pytest.mark.parametrize("name", TRACING_ENV_VARS)
@pytest.mark.parametrize("value", ["true", "1", "yes", "FALSE"])
def test_env_var_tracing_is_refused(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    models = FakeModels(generate=[result()])
    assert guarded(models) == ("refused", "TracingEnabled")
    assert models.calls == 0


@pytest.mark.parametrize("name", TRACING_ENV_VARS)
@pytest.mark.parametrize("value", [None, "", "0", "false", "False"])
def test_env_var_tracing_unset_or_off_is_accepted(monkeypatch, name, value):
    if value is not None:
        monkeypatch.setenv(name, value)
    models = FakeModels(generate=[result()])
    assert guarded(models) == ("ran", None)
    assert models.calls == 1


def test_langchain_handler_variable_is_refused(monkeypatch):
    monkeypatch.setenv("LANGCHAIN_HANDLER", "true")
    # the control: LangChain itself raises on this setting, so the pre-flight must not let it escape
    with pytest.raises(RuntimeError):
        run_isolated(lambda: CallbackManager.configure(inheritable_callbacks=[], local_callbacks=None))
    models = FakeModels(generate=[result()])
    assert guarded(models) == ("refused", "TracingEnabled")
    assert models.calls == 0


def test_probe_exception_is_refused(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("probe failed")

    monkeypatch.setattr(CallbackManager, "configure", boom)
    models = FakeModels(generate=[result()])
    assert exposure() == "RuntimeError"
    assert guarded(models) == ("refused", "RuntimeError")
    assert models.calls == 0


def test_langsmith_global_switch_is_refused(monkeypatch):
    import langsmith._internal._context as ls_context

    monkeypatch.setattr(ls_context, "_GLOBAL_TRACING_ENABLED", None)  # restored by monkeypatch
    # configure also sets a context variable: do it in a throwaway context so it cannot leak into other tests
    contextvars.copy_context().run(langsmith.configure, enabled=True)
    assert ls_context._GLOBAL_TRACING_ENABLED is True
    # a fresh context does not clear it, which is why the probe exists
    assert run_isolated(lambda: ls_context._GLOBAL_TRACING_ENABLED) is True
    models = FakeModels(generate=[result()])
    assert guarded(models) == ("refused", "TracingEnabled")
    assert models.calls == 0


def test_tracing_v2_enabled_context_receives_nothing():
    client = RecordingLangSmithClient()
    models = FakeModels(generate=[result(), result()])
    with tracing_v2_enabled(client=client):
        assert guarded(models) == ("ran", None)  # the caller's context variable is not inherited
        wait_for_all_tracers()
        assert client.runs == 0
        # control: without isolation the same graph reaches the tracer
        unguarded(models)
        wait_for_all_tracers()
        assert client.runs > 0


def test_langsmith_tracing_context_receives_nothing():
    client = RecordingLangSmithClient()
    models = FakeModels(generate=[result(), result()])
    with langsmith.tracing_context(enabled=True, client=client):
        assert guarded(models) == ("ran", None)
        wait_for_all_tracers()
        assert client.runs == 0
        unguarded(models)
        wait_for_all_tracers()
        assert client.runs > 0


def test_context_var_configure_hook_receives_nothing():
    handler = RecordingHandler()
    var = contextvars.ContextVar("hook_handler", default=None)
    register_configure_hook(var, True)
    var.set(handler)
    models = FakeModels(generate=[result(), result()])
    assert guarded(models) == ("ran", None)
    assert handler.events == []
    unguarded(models)  # control: the hook is live outside the isolated context
    assert handler.events


def test_env_var_configure_hook_is_refused(monkeypatch):
    created = []

    class EnvHandler(RecordingHandler):
        def __init__(self):
            super().__init__()
            created.append(self)

    var = contextvars.ContextVar("env_hook_handler", default=None)
    register_configure_hook(var, True, EnvHandler, "AFI_TEST_HOOK_ENV")
    monkeypatch.setenv("AFI_TEST_HOOK_ENV", "true")
    models = FakeModels(generate=[result()])
    created.clear()
    assert guarded(models) == ("refused", "TracingEnabled")
    assert models.calls == 0
    assert all(h.events == [] for h in created)
    monkeypatch.delenv("AFI_TEST_HOOK_ENV")
    assert exposure() is None  # control: the refusal came from the variable


def test_global_debug_is_refused():
    lc_globals.set_debug(True)
    try:
        models = FakeModels(generate=[result()])
        assert guarded(models) == ("refused", "TracingEnabled")
        assert models.calls == 0
    finally:
        lc_globals.set_debug(False)
    assert exposure() is None


def test_global_verbose_is_refused_or_receives_nothing(capsys):
    lc_globals.set_verbose(True)
    try:
        models = FakeModels(generate=[result()])
        outcome, error = guarded(models)
        assert (outcome, error) == ("refused", "TracingEnabled") or outcome == "ran"
        assert models.calls == (0 if outcome == "refused" else 1)
        assert "Entering new" not in capsys.readouterr().out
    finally:
        lc_globals.set_verbose(False)
    assert exposure() is None


def test_recording_handler_is_not_inert():
    handler = RecordingHandler()
    unguarded(FakeModels(generate=[result()]), handler)
    assert handler.events


def test_inference_call_sees_caller_context(monkeypatch):
    var = contextvars.ContextVar("request_scope", default="unset")
    observed = []

    def fake_generate(request):
        observed.append(var.get())
        return result()

    monkeypatch.setattr(inference, "generate", fake_generate)
    var.set("caller")
    models = InferenceModels()
    assert guarded(models) == ("ran", None)
    assert observed == ["caller"]


def test_exposure_never_raises(monkeypatch):
    def boom(name):
        raise ValueError("x")

    monkeypatch.setattr(isolation, "env_var_is_set", boom)
    assert exposure() == "ValueError"


def test_graph_config_carries_no_callbacks():
    # The fresh empty context is what isolates a run; the empty callbacks list is the second barrier,
    # so that nothing is attached through the configuration either.
    assert GRAPH_CONFIG["callbacks"] == []
