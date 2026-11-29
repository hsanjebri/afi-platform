"""dalila_assistant agent spec and route decision.

`build_spec` makes a single-route agent for one turn: the route was picked by code, so there is no route call; the
one read-only tool has no decided parameter, so there is no bind call; it returns the output the route already
computed, so the model sees exactly the facts the tables show and only words them (`dalila.assistant_draft`).

`choose_route` is the tie-breaker when the code router is uncertain: `inference.decide` over the closed list of route
descriptions plus « hors sujet », with the redacted text only. Any failure gives `None`, and the caller answers with a
code-written "please rephrase".
"""
import logging
import unicodedata

from pydantic import BaseModel, ConfigDict

from modules.agent.contract import AgentSpec, Route, ToolSpec
from modules.dalila_assistant import prompts, routes
from modules.dalila_assistant.models import RouteName, Script
from modules.dalila_assistant.routes.base import RouteDefinition, RouteResult
from modules.dalila_conversation.contract import Lang
from modules.dalila_tools.contract import TOOL_LEVEL
from modules.guards import contract as guards
from modules.inference import contract as inference
from modules.inference.contract import DecideRequest, Message

ROUTE_TASK = "dalila.assistant_route"   # decide: the uncertain case only; never called by a single-route spec
BIND_TASK = "dalila.assistant_route"    # reused: every input is filled by code, so no bind call happens
DRAFT_TASK = "dalila.assistant_draft"   # generate: the wording of a model_words route
MAX_REDRAFTS = 1
SPEC_NAME = "dalila_assistant"

# Free text never comes from a guided button, so the model is never offered `guided_choice`.
DECIDABLE_ROUTES: tuple[RouteName, ...] = tuple(
    name for name in routes.ROUTE_MODULES if name != "guided_choice")  # type: ignore[misc]

log = logging.getLogger(__name__)


class NoInput(BaseModel):
    """The tool takes no parameter: the route already computed its output in code."""
    model_config = ConfigDict(frozen=True, extra="forbid")


def system_prompt(language: Lang, script: Script, prompt_hint: str | None = None, *, derja: bool = False) -> str:
    """The draft system prompt in the reply language, with the Arabizi or derja suffix and the route hint."""
    text = prompts.SYSTEM[language]
    if language == "ar" and script == "latin":
        text += prompts.ARABIZI_SUFFIX
    if language == "ar" and derja:
        text += prompts.DERJA_SUFFIX
    if prompt_hint:
        text += " " + prompt_hint
    return text


def build_spec(definition: RouteDefinition, result: RouteResult, language: Lang, script: Script, *,
               derja: bool = False) -> AgentSpec:
    """A single-route agent whose one read-only tool returns `result.output`.

    Only for a route that lets the model word its answer (`model_words`) and whose output is the declared model;
    anything else raises `ValueError`, so a code-only route (knowledge, activity, ...) can never reach a model.
    """
    if not definition.model_words or not result.model_words:
        raise ValueError("this route is code-only: its answer is never worded by a model")
    output_model = definition.output_model
    if output_model is None or not isinstance(result.output, output_model):
        raise ValueError("the route output is missing or not its declared output model")
    output = result.output
    tool = ToolSpec(
        name=definition.name,
        description=definition.description_fr,
        input_model=NoInput,
        output_model=output_model,
        func=lambda: output,
        level=TOOL_LEVEL,
        effect="read",
        context_params=[],
        opaque_fields=sorted(definition.opaque_fields),
    )
    return AgentSpec(
        name=SPEC_NAME,
        route_task=ROUTE_TASK,
        bind_task=BIND_TASK,
        draft_task=DRAFT_TASK,
        routes=[Route(name=definition.name, description=definition.description_fr, tools=[tool.name])],
        tools=[tool],
        system_prompt=system_prompt(language, script, definition.prompt_hint.get(language), derja=derja),
        max_redrafts=MAX_REDRAFTS,
    )


def _digit_free(text: str) -> bool:
    return not any(unicodedata.numeric(ch, None) is not None for ch in text)


def choose_route(text: str, language: Lang) -> RouteName | None:
    """The route the model picks for an uncertain question; `"off_topic"` on « hors sujet », `None` on any failure.

    The text is redacted again here (idempotent), so no personal data reaches the decision even if a caller forgot.
    `language` is the reply language; the options are the French route descriptions whatever the language.
    """
    try:
        redacted = guards.redact_personal_data(text).text
        by_option: dict[str, RouteName] = {}
        for name in DECIDABLE_ROUTES:
            description = routes.definition(name).description_fr
            if not _digit_free(description):
                raise ValueError("a route description holds a digit")
            by_option[description] = name
        options = [*by_option, prompts.OFF_TOPIC_OPTION]
        decision = inference.decide(DecideRequest(
            task=ROUTE_TASK,
            messages=[
                Message(role="system", content=prompts.ROUTE_SYSTEM, level="public"),
                Message(role="user", content=redacted, level=TOOL_LEVEL),
            ],
            options=options,
            options_level="public",
        ))
    except Exception as exc:  # the model, guards or a route module is down: the caller asks to rephrase
        log.warning("route decision failed: %s (language %s)", type(exc).__name__, language)
        return None
    if decision.choice == prompts.OFF_TOPIC_OPTION:
        return "off_topic"
    return by_option.get(decision.choice)
