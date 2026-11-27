"""Every failure source of the Outcomes table ends in a documented outcome; nothing escapes `run`."""
from datetime import date
from typing import Any, Callable, NamedTuple

import pytest
from langchain_core.callbacks.manager import CallbackManager
from pydantic import BaseModel, Field, ValidationError

from modules.agent import graph, prompts
from modules.agent.contract import MAX_FACTS, MAX_QUESTION_CHARS, MAX_VIEW_CHARS, AgentReply, AgentRequest, Route
from modules.agent.placeholders import Problem
from modules.guards.contract import GuardsRefused
from modules.inference.contract import InferenceError, PolicyBlocked

from .fakes import FakeModels
from .test_graph import (  # noqa: F401 - clean_tracing is an autouse fixture
    BAD, GOOD, OTHER_DESCRIPTION, Out, agent, clean_tracing, decision, gen, go, holds_only_displays, tool,
)

TWO_LOTS = "Les lots 7 et 9, délai ?"


class Case(NamedTuple):
    outcome: str
    error: str | None
    run: Callable[[pytest.MonkeyPatch], tuple[AgentReply, FakeModels]]


def validation_error() -> ValidationError:
    try:
        AgentRequest.model_validate({"question": ""})
    except ValidationError as exc:
        return exc
    raise AssertionError("expected a ValidationError")


def scenario(spec=None, models=None, question="Quel est le délai du lot 7 ?", **request):
    def play(mp):
        used = models if models is not None else FakeModels(generate=[gen(GOOD)])
        return go(mp, spec or agent(), used, question, **request), used
    return play


def route_raises(exc):
    return scenario(agent(two_routes=True), FakeModels(decide=[exc]))


def draft_raises(exc):
    return scenario(models=FakeModels(generate=[exc]))


def letterless_replies():
    other = Route(name="other", description=OTHER_DESCRIPTION, reply={"fr": "."})
    return agent(routes=[agent().routes[0], other])


def with_func(func, **kw):
    return agent(tools=[tool(func=func, **kw)])


class Limited(BaseModel):
    lot: int = Field(le=10)


class NonNegative(BaseModel):
    lot: int = Field(ge=0)


class NeedsToday(BaseModel):
    lot: int
    today: date


class Many(BaseModel):
    values: list[int]


class Dicty(BaseModel):
    data: dict[str, str]


class Note(BaseModel):
    note: str


def note_spec(size: int):
    return agent(tools=[tool(name="noted", output_model=Note, opaque_fields=[],
                             func=lambda lot: Note(note="a" * size))])


def raise_value_error(lot):
    raise ValueError("boom 99")


def tracing_variable(name):
    def play(mp):
        mp.setenv(name, "true")
        models = FakeModels(generate=[gen(GOOD)])
        return go(mp, agent(), models), models
    return play


def probe_raises(mp):
    def boom(*args, **kwargs):
        raise RuntimeError("probe")
    mp.setattr(CallbackManager, "configure", boom)
    models = FakeModels(generate=[gen(GOOD)])
    return go(mp, agent(), models), models


def wrap_raises(mp):
    def boom(text, source):
        raise GuardsRefused("nope")
    mp.setattr(graph, "wrap_untrusted", boom)
    models = FakeModels(generate=[gen(GOOD)])
    return go(mp, agent(), models), models


def render_check_fails(mp):
    mp.setattr(graph, "check_rendered", lambda text, spans, table: [Problem("display_mismatch")])
    models = FakeModels(generate=[gen(GOOD)])
    return go(mp, agent(), models), models


def tool_called_never(mp):
    calls = []
    spec = agent(tools=[tool(input_model=NonNegative, func=lambda lot: calls.append(lot) or Out(days_left=1, ref="x"))])
    models = FakeModels(generate=[gen(GOOD)])
    reply = go(mp, spec, models, "Quel est le délai du lot -7 ?")
    assert calls == []
    return reply, models


CASES: dict[str, Case] = {
    "answered": Case("answered", None, scenario()),
    "out_of_scope": Case("out_of_scope", None, scenario(agent(two_routes=True),
                                                      FakeModels(decide=[decision(OTHER_DESCRIPTION)]))),
    "route_policy_blocked": Case("unavailable", "PolicyBlocked",
                                 route_raises(PolicyBlocked("demo.route", "confidential", "public"))),
    "route_guards_refused": Case("unavailable", "GuardsRefused", route_raises(GuardsRefused("no"))),
    "route_validation_error": Case("unavailable", "ValidationError", route_raises(validation_error())),
    "route_runtime_error": Case("unavailable", "RuntimeError", route_raises(RuntimeError("down"))),
    "bind_decide_raises": Case("unavailable", "RuntimeError",
                               scenario(models=FakeModels(decide=[RuntimeError("down")]), question=TWO_LOTS)),
    "route_choice_matches_no_route": Case("unavailable", "InvalidChoice", scenario(
        agent(two_routes=True), FakeModels(decide=[decision("Une rubrique qui n’existe pas.")]))),
    "no_candidate": Case("needs_input", None, scenario(question="Quel est le délai ?")),
    "aucune_chosen": Case("needs_input", None,
                          scenario(models=FakeModels(decide=[decision("aucune")]), question=TWO_LOTS)),
    "bound_value_fails_input_model": Case("needs_input", "ValidationError", scenario(
        agent(tools=[tool(input_model=Limited)]), question="Quel est le délai du lot 99 ?")),
    "tool_raises_value_error": Case("tool_failed", "ValueError", scenario(with_func(raise_value_error))),
    "wrong_output_type": Case("tool_failed", "WrongOutput", scenario(with_func(lambda lot: "not an output"))),
    "missing_context": Case("tool_failed", "MissingContext", scenario(agent(tools=[tool(
        input_model=NeedsToday, func=lambda lot, today: Out(days_left=1, ref="x"), context_params=["today"])]))),
    "output_past_max_facts": Case("tool_failed", "TooManyFacts", scenario(agent(tools=[tool(
        output_model=Many, opaque_fields=[], func=lambda lot: Many(values=list(range(1000, 1000 + MAX_FACTS + 1))))]))),
    "dict_field": Case("tool_failed", "UnsupportedOutput", scenario(agent(tools=[tool(
        output_model=Dicty, opaque_fields=[], func=lambda lot: Dicty(data={"k": "v"}))]))),
    "spaced_sign_is_never_a_number": Case("needs_input", None, scenario(question="Quel est le délai du lot - 7 ?")),
    "signed_value_fails_ge_zero": Case("needs_input", "ValidationError", tool_called_never),
    "question_past_max_facts": Case("refused", "TooManyFacts", scenario(
        question=" ".join(f"n{i}" for i in range(1, MAX_FACTS + 2)))),
    "tracing_variable": Case("refused", "TracingEnabled", tracing_variable("LANGSMITH_TRACING")),
    "langchain_handler_variable": Case("refused", "TracingEnabled", tracing_variable("LANGCHAIN_HANDLER")),
    "probe_raises": Case("refused", "RuntimeError", probe_raises),
    "draft_policy_blocked": Case("fallback", "PolicyBlocked", draft_raises(PolicyBlocked("demo.draft", "personal", "public"))),
    "draft_guards_refused": Case("fallback", "GuardsRefused", draft_raises(GuardsRefused("no"))),
    "draft_runtime_error": Case("fallback", "RuntimeError", draft_raises(RuntimeError("down"))),
    "tool_string_over_guards_limit": Case("fallback", "ViewTooLong", scenario(note_spec(200_001))),
    "view_over_max_view_chars": Case("fallback", "ViewTooLong", scenario(note_spec(MAX_VIEW_CHARS - len("note: ") + 1))),
    "view_of_exactly_max_view_chars": Case("answered", None, scenario(
        note_spec(MAX_VIEW_CHARS - len("note: ")), FakeModels(generate=[gen("Voici la note demandée.")]))),
    "redraft_call_fails_after_refused_draft": Case("fallback", "RuntimeError", scenario(
        models=FakeModels(generate=[gen(BAD), RuntimeError("down")]))),
    "redraft_inference_error_after_refused_draft": Case("fallback", "InferenceError", scenario(
        models=FakeModels(generate=[gen(BAD), InferenceError("down")]))),
    "question_of_exactly_max_chars_of_numbers": Case("answered", None, scenario(
        question="7" * MAX_QUESTION_CHARS)),
    "unavailable_text_override_without_letters": Case("unavailable", "RuntimeError", scenario(
        agent(two_routes=True, texts={"unavailable": {"fr": "."}}), FakeModels(decide=[RuntimeError("down")]))),
    "reply_only_route_without_letters": Case("out_of_scope", None, scenario(
        letterless_replies(), FakeModels(decide=[decision(OTHER_DESCRIPTION)]))),
    "wrap_untrusted_raises": Case("fallback", "GuardsRefused", wrap_raises),
    "render_check_fails": Case("fallback", "RenderCheck", render_check_fails),
}


@pytest.mark.parametrize("name", list(CASES))
def test_every_failure_source_ends_in_documented_outcome(monkeypatch, name):
    case = CASES[name]
    reply, models = case.run(monkeypatch)
    assert reply.outcome == case.outcome
    errors = [s.error for s in reply.trace if s.error]
    if case.error is None:
        assert errors == []
    else:
        assert case.error in errors
    assert reply.text.strip()
    assert holds_only_displays(reply)
    # no value, no exception message, no model text leaks into the trace
    dump = " ".join(s.model_dump_json() for s in reply.trace)
    assert "boom" not in dump and "probe" not in dump and "down" not in dump
    if case.outcome == "refused":
        assert models.calls == 0
    if case.outcome in ("tool_failed", "needs_input", "unavailable"):
        assert models.generate_requests == []
    if case.outcome == "unavailable":
        assert reply.text == prompts.DEFAULT_TEXTS["unavailable"]["fr"]
    if name == "view_of_exactly_max_view_chars":
        assert reply.text == "Voici la note demandée."
    if name == "route_choice_matches_no_route":
        assert models.calls == 1 and [s.node for s in reply.trace] == ["mask_input", "route"]
        assert reply.route is None and reply.tool_calls == []
    if name.startswith("redraft_"):
        assert models.calls == 2 and reply.trace[-1].node == "fallback"
        assert BAD not in reply.text and "12 jours" not in reply.text
        assert reply.text == f"{prompts.DEFAULT_TEXTS['fallback_header']['fr']}\n• Valeur : 12\n• Valeur : AFI-ALPHA"
    if name == "question_of_exactly_max_chars_of_numbers":
        assert reply.facts[0].display == "7" * MAX_QUESTION_CHARS
    if name == "reply_only_route_without_letters":
        assert reply.text == prompts.DEFAULT_TEXTS["refused"]["fr"] != "."
    if name == "render_check_fails":
        assert reply.text == prompts.DEFAULT_TEXTS["fallback_header"]["fr"]


def test_unavailable_override_without_letters_is_replaced_by_default(monkeypatch):
    reply, _ = CASES["unavailable_text_override_without_letters"].run(monkeypatch)
    assert reply.text == prompts.DEFAULT_TEXTS["unavailable"]["fr"] != "."


def test_reply_without_letters_in_request_language_uses_the_fr_reply(monkeypatch):
    other = Route(name="other", description=OTHER_DESCRIPTION, reply={"fr": "Hors périmètre.", "ar": "."})
    spec = agent(routes=[agent().routes[0], other])
    reply = go(monkeypatch, spec, FakeModels(decide=[decision(OTHER_DESCRIPTION)]), language="ar")
    assert (reply.outcome, reply.text) == ("out_of_scope", "Hors périmètre.")


def test_question_past_max_chars_is_refused_by_the_request_model():
    AgentRequest(question="7" * MAX_QUESTION_CHARS)
    with pytest.raises(ValidationError):
        AgentRequest(question="7" * (MAX_QUESTION_CHARS + 1))


def test_parametrized_cases_cover_every_outcome():
    assert {c.outcome for c in CASES.values()} == {
        "answered", "out_of_scope", "needs_input", "refused", "unavailable", "tool_failed", "fallback"}
