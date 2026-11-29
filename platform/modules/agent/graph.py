"""agent graph: one compiled LangGraph per run, eight nodes, every failure ends in a documented outcome.

The model only writes words: it picks among code-extracted options and drafts text made of plain
words and tokens. Code binds the arguments, calls the tools, validates the draft, puts the displays
back and checks the result. A step log holds names, token ids, problem kinds and timings only.
"""
import operator
import re
import time
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from kernel.data_levels import highest_level
from kernel.telemetry import get_logger
from modules.agent.contract import (
    MAX_DECIDED_PARAMS, MAX_VIEW_CHARS, NONE_OPTION, TOKEN_PATTERN, AgentError, AgentReply, AgentRequest,
    AgentSpec, Route, Step, ToolCallRecord, ToolSpec,
)
from modules.agent.placeholders import (
    FactTable, check_rendered, is_invisible_char, is_numeric_char, mask_text, normalise_draft, render, validate,
    view_of,
)
from modules.agent.ports import ModelPort
from modules.agent.prompts import (
    BIND_RULES, DEFAULT_TEXTS, ROUTE_RULES, draft_system, feedback, fixed_text, pick,
)
from modules.agent.tools import Binding, NeedsInput, ToolFailure, bind, invoke
from modules.guards.contract import wrap_untrusted
from modules.inference.contract import (
    DecideRequest, Decision, GenerateRequest, Message, applicable_threshold, meets,
)

_log = get_logger("agent")
_TOKEN_RE = re.compile(TOKEN_PATTERN)


class _ModelFailed(Exception):
    """A model call failed while binding; carries the exception class name only."""

    def __init__(self, error: str) -> None:
        super().__init__(error)
        self.error = error


class State(TypedDict, total=False):
    request: AgentRequest
    table: FactTable
    masked: str
    route: str | None
    bindings: list[tuple[ToolSpec, Binding]]
    views: list[tuple[ToolSpec, str]]
    tool_calls: list[ToolCallRecord]
    outputs: dict[str, Any]
    base: list[Message]
    retry: list[Message]
    draft: str
    redrafts: int
    problems: list[tuple[str, str | None]]
    error: str | None
    outcome: str | None
    text: str | None
    next: str
    trace: Annotated[list[Step], operator.add]


def recursion_limit(spec: AgentSpec) -> int:
    """Supersteps a run can take: the four first nodes, draft and validate per attempt, render, fallback, bind slack."""
    return 4 + 2 * (1 + spec.max_redrafts) + 2 + MAX_DECIDED_PARAMS


def _error_name(exc: BaseException) -> str:
    return str(exc) if isinstance(exc, AgentError) else type(exc).__name__


def _step(node: str, started: float, **fields: Any) -> Step:
    step = Step(node=node, ms=(time.perf_counter() - started) * 1000, **fields)
    _log.info(
        "step node=%s outcome=%s ms=%.1f task=%s tool=%s tokens=%s problems=%s error=%s count=%s",
        step.node, step.outcome, step.ms, step.task, step.tool, step.tokens, step.problems, step.error, step.count,
    )
    return step


def _text_ok(text: str, table: FactTable) -> bool:
    """A text without tokens passes the same validator and structural check as a draft."""
    return validate(text, table).ok and not check_rendered(text, [], table)


def _fixed(spec: AgentSpec, request: AgentRequest, table: FactTable, key: str) -> str:
    text = fixed_text(spec.texts, key, request.language)
    return text if _text_ok(text, table) else DEFAULT_TEXTS[key]["fr"]


def refused_reply(spec: AgentSpec, request: AgentRequest, error: str) -> AgentReply:
    """The reply of a run refused before the graph starts (tracing pre-flight)."""
    started = time.perf_counter()
    table = FactTable()
    step = _step("preflight", started, outcome="refused", error=error)
    return AgentReply(text=_fixed(spec, request, table, "refused"), outcome="refused", trace=[step])


def reply_of(state: State) -> AgentReply:
    table = state.get("table")
    return AgentReply(
        text=state["text"], outcome=state["outcome"], route=state.get("route"),
        facts=table.facts if table is not None else [], tool_calls=state.get("tool_calls", []),
        trace=state.get("trace", []), outputs=state.get("outputs", {}),
    )


def _without_values(text: str) -> str:
    """A draft for the redraft message: no numeric or invisible character outside a token."""
    out: list[str] = []
    last = 0
    for match in _TOKEN_RE.finditer(text):
        out.append("".join(ch for ch in text[last:match.start()] if not (is_numeric_char(ch) or is_invisible_char(ch))))
        out.append(match.group(0))
        last = match.end()
    out.append("".join(ch for ch in text[last:] if not (is_numeric_char(ch) or is_invisible_char(ch))))
    return "".join(out).strip() or "…"


PROBE_TEXT = "question du visiteur"
PROBE_PARAMETER = "parametre"
MIN_DECISION_PROBABILITY = 0.5  # to_confirm: provisional floor until the registry holds a measured threshold


def route_request(spec: AgentSpec, masked: str, level) -> DecideRequest:
    """The route `decide` request: the graph sends it and the decision benchmark builds it the same way."""
    return DecideRequest(
        task=spec.route_task,
        messages=[
            Message(role="system", content=f"{spec.system_prompt}\n{ROUTE_RULES}", level="public"),
            Message(role="user", content=masked, level=level),
        ],
        options=[r.description for r in spec.routes],
        options_level="public",
    )


def bind_request(spec: AgentSpec, tool: ToolSpec, parameter: str, options: list[str], masked: str,
                 level) -> DecideRequest:
    """The bind `decide` request for one parameter of one tool."""
    return DecideRequest(
        task=spec.bind_task,
        messages=[
            Message(role="system", content=f"{spec.system_prompt}\n{BIND_RULES}", level="public"),
            Message(role="user", content=masked, level=level),
            Message(role="user", content=f"Outil : {tool.name}. {tool.description}\nParamètre : {parameter}",
                    level="public"),
        ],
        options=options,
        options_level="public",
    )


def probe_route_request(spec: AgentSpec) -> DecideRequest:
    """The route request on a fixed probe, at a declared `public` level: its fingerprint ties a threshold
    to this spec's route prompt and route descriptions."""
    return route_request(spec, PROBE_TEXT, "public")


def probe_bind_request(spec: AgentSpec) -> DecideRequest | None:
    """The bind request on a fixed probe (first tool of the spec, fixed parameter and options, `public`): its
    fingerprint ties a bind threshold to this spec's bind prompt and tool. None when the spec has no tool."""
    if not spec.tools:
        return None
    return bind_request(spec, spec.tools[0], PROBE_PARAMETER, ["jeton", NONE_OPTION], PROBE_TEXT, "public")


def accepts(probe: DecideRequest | None, decision: Decision) -> bool:
    """Whether the pick is probable enough. An applicable registry threshold (measured, same model, same
    prompt) decides; otherwise the provisional floor does. Equality is accepted; a failed lookup is no error."""
    probabilities = getattr(decision, "probabilities", None)
    if probabilities is None:  # a real Decision always carries them; with none there is nothing to judge
        return True
    try:
        found = applicable_threshold(probe, decision) if probe is not None else None
    except Exception:  # noqa: BLE001 - no usable threshold: the provisional floor decides
        found = None
    if found is not None:
        return meets(decision, found)
    return probabilities.get(decision.choice, 0.0) >= MIN_DECISION_PROBABILITY


def build_graph(spec: AgentSpec, models: ModelPort):
    """Compile the graph of one run; no checkpointer, no memory between runs."""
    tools = {t.name: t for t in spec.tools}
    routes = {r.name: r for r in spec.routes}

    def end(node: str, started: float, state: State, outcome: str, key: str, *, error: str | None = None,
            task: str | None = None, tool: str | None = None, count: int | None = None, **extra: Any) -> dict:
        request = state["request"]
        table = extra.pop("table", state.get("table")) or FactTable()
        text = extra.pop("text", None) or _fixed(spec, request, table, key)
        step = _step(node, started, outcome=outcome, error=error, task=task, tool=tool, count=count)
        return {"table": table, "outcome": outcome, "text": text, "next": "end", "trace": [step], **extra}

    def to_fallback(node: str, started: float, error: str | None, problems: list[tuple[str, str | None]] | None = None,
                    task: str | None = None, **extra: Any) -> dict:
        kinds = list(dict.fromkeys(kind for kind, _ in problems or []))
        step = _step(node, started, outcome="fallback", error=error, problems=kinds, task=task)
        return {"next": "fallback", "error": error, "problems": problems or [], "trace": [step], **extra}

    def mask_input(state: State) -> dict:
        started = time.perf_counter()
        request = state["request"]
        table = FactTable()
        try:
            masked = mask_text(request.question, table, "user")
        except AgentError as exc:
            return end("mask_input", started, state, "refused", "refused", error=_error_name(exc), table=table)
        step = _step("mask_input", started, tokens=[f.token for f in table.facts], count=len(table))
        return {"table": table, "masked": masked, "next": "route", "trace": [step]}

    def route(state: State) -> dict:
        started = time.perf_counter()
        request = state["request"]
        task = None
        if len(spec.routes) == 1:
            chosen: Route | None = spec.routes[0]
        else:
            task = spec.route_task
            try:
                decision = models.decide(route_request(spec, state["masked"], request.level))
            except Exception as exc:
                return end("route", started, state, "unavailable", "unavailable", error=type(exc).__name__, task=task)
            chosen = next((r for r in spec.routes if r.description == decision.choice), None)
            if chosen is None:
                return end("route", started, state, "unavailable", "unavailable", error="InvalidChoice", task=task)
            if not accepts(probe_route_request(spec), decision):  # never route on a doubtful pick: ask instead
                return end("route", started, state, "needs_input", "needs_input", error="LowConfidence", task=task)
        if chosen.reply is not None:
            text = pick(chosen.reply, request.language)
            if text is None or not _text_ok(text, state["table"]):
                text = chosen.reply["fr"] if _text_ok(chosen.reply["fr"], state["table"]) else DEFAULT_TEXTS["refused"]["fr"]
            return end("route", started, state, "out_of_scope", "refused", task=task, text=text, route=chosen.name)
        step = _step("route", started, task=task)
        return {"route": chosen.name, "next": "bind", "trace": [step]}

    def bind_node(state: State) -> dict:
        started = time.perf_counter()
        request = state["request"]
        table = state["table"]
        route_spec = routes[state["route"]]
        user_facts = [f for f in table.facts if f.source == "user"]
        decided = 0
        bindings: list[tuple[ToolSpec, Binding]] = []
        for name in route_spec.tools:
            tool = tools[name]

            def choose(parameter: str, options: list[str], tool: ToolSpec = tool) -> str:
                nonlocal decided
                decided += 1
                try:
                    decision = models.decide(bind_request(spec, tool, parameter, options, state["masked"],
                                                          request.level))
                except Exception as exc:
                    raise _ModelFailed(type(exc).__name__) from None
                if not accepts(probe_bind_request(spec), decision):
                    return NONE_OPTION  # a doubtful pick binds nothing: code asks for the missing value
                return decision.choice

            try:
                bound = bind(tool, user_facts, request.context, choose)
            except _ModelFailed as exc:
                return end("bind", started, state, "unavailable", "unavailable", error=exc.error,
                           task=spec.bind_task, tool=tool.name, count=decided)
            if isinstance(bound, NeedsInput):
                return end("bind", started, state, "needs_input", "needs_input", error=bound.error,
                           task=spec.bind_task if decided else None, tool=tool.name, count=decided)
            if isinstance(bound, ToolFailure):
                return end("bind", started, state, "tool_failed", "tool_failed", error=bound.error,
                           task=spec.bind_task if decided else None, tool=tool.name, count=decided)
            bindings.append((tool, bound))
        step = _step("bind", started, task=spec.bind_task if decided else None, count=decided)
        return {"bindings": bindings, "next": "call_tools", "trace": [step]}

    def call_tools(state: State) -> dict:
        started = time.perf_counter()
        table = state["table"]
        records: list[ToolCallRecord] = []
        views: list[tuple[ToolSpec, str]] = []
        outputs: dict[str, Any] = {}
        for tool, binding in state["bindings"]:
            result = invoke(tool, binding.arguments)
            if isinstance(result, NeedsInput):
                records.append(ToolCallRecord(tool=tool.name, arguments=binding.tokens, ok=False, error=result.error))
                return end("call_tools", started, state, "needs_input", "needs_input", error=result.error,
                           tool=tool.name, tool_calls=records)
            if isinstance(result, ToolFailure):
                records.append(ToolCallRecord(tool=tool.name, arguments=binding.tokens, ok=False, error=result.error))
                return end("call_tools", started, state, "tool_failed", "tool_failed", error=result.error,
                           tool=tool.name, tool_calls=records)
            try:
                view = view_of(result, tool, table)
            except Exception as exc:
                error = _error_name(exc)
                records.append(ToolCallRecord(tool=tool.name, arguments=binding.tokens, ok=False, error=error))
                return end("call_tools", started, state, "tool_failed", "tool_failed", error=error,
                           tool=tool.name, tool_calls=records)
            records.append(ToolCallRecord(tool=tool.name, arguments=binding.tokens, ok=True))
            views.append((tool, view))
            outputs[tool.name] = result
        step = _step("call_tools", started, count=len(records))
        return {"views": views, "tool_calls": records, "outputs": outputs, "next": "draft", "trace": [step]}

    def draft(state: State) -> dict:
        started = time.perf_counter()
        request = state["request"]
        task = spec.draft_task
        base = state.get("base")
        if base is None:
            data: list[Message] = []
            try:
                for tool, view in state["views"]:
                    if len(view) > MAX_VIEW_CHARS:
                        return to_fallback("draft", started, "ViewTooLong")
                    data.append(Message(role="user", content=wrap_untrusted(view, source=f"tool:{tool.name}"),
                                        level=tool.level))
                base = [
                    Message(role="system", level="public",
                            content=draft_system(spec.system_prompt, request.language)),
                    Message(role="user", content=state["masked"], level=request.level),
                    *data,
                ]
            except Exception as exc:
                return to_fallback("draft", started, type(exc).__name__)
        try:
            result = models.generate(GenerateRequest(task=task, messages=[*base, *state.get("retry", [])]))
        except Exception as exc:
            return to_fallback("draft", started, type(exc).__name__, task=task)
        step = _step("draft", started, task=task, count=state.get("redrafts", 0))
        return {"base": base, "draft": result.text, "next": "validate", "trace": [step]}

    def validate_node(state: State) -> dict:
        started = time.perf_counter()
        table = state["table"]
        text = state["draft"]
        required = [f.token for f in table.facts if f.required]
        verdict = validate(text, table, required)
        problems = [(p.kind, p.token) for p in verdict.problems]
        if verdict.ok:
            step = _step("validate", started, outcome="valid")
            return {"next": "render", "trace": [step]}
        redrafts = state.get("redrafts", 0)
        if redrafts >= spec.max_redrafts:
            return to_fallback("validate", started, None, problems)
        level = highest_level(m.level for m in state["base"])
        retry = [
            Message(role="assistant", content=_without_values(text), level=level),
            Message(role="user", content=feedback(problems, state["request"].language), level="public"),
        ]
        step = _step("validate", started, outcome="invalid", problems=verdict.kinds)
        return {"retry": retry, "redrafts": redrafts + 1, "next": "draft", "trace": [step]}

    def render_node(state: State) -> dict:
        started = time.perf_counter()
        table = state["table"]
        try:
            rendered = render(state["draft"], table)
            problems = check_rendered(rendered.text, rendered.spans, table)
        except AgentError:
            return to_fallback("render", started, "RenderCheck")
        if problems:
            return to_fallback("render", started, "RenderCheck", [(p.kind, p.token) for p in problems])
        step = _step("render", started, outcome="answered")
        return {"outcome": "answered", "text": rendered.text, "next": "end", "trace": [step]}

    def fallback(state: State) -> dict:
        started = time.perf_counter()
        request = state["request"]
        table = state["table"]
        language = request.language
        header = fixed_text(spec.texts, "fallback_header", language)
        default_label = fixed_text(spec.texts, "fact_label", language)
        lines: list[str] = []
        seen: set[tuple[str, str | None, str | None]] = set()
        for occurrence in table.occurrences:
            key = (occurrence.token, occurrence.tool, occurrence.path)
            if occurrence.source != "tool" or key in seen:
                continue
            seen.add(key)
            tool = tools.get(occurrence.tool or "")
            label = pick(tool.labels.get(occurrence.path or ""), language) if tool is not None else None
            lines.append(f"• {label or default_label} : {occurrence.token}")
        text = DEFAULT_TEXTS["fallback_header"]["fr"]  # last resort, known to pass
        for candidate in ("\n".join([header, *lines]), header):
            rendered = render(candidate, table)
            if validate(candidate, table).ok and not check_rendered(rendered.text, rendered.spans, table):
                text = rendered.text
                break
        kinds = list(dict.fromkeys(kind for kind, _ in state.get("problems", [])))
        step = _step("fallback", started, outcome="fallback", problems=kinds, error=state.get("error"),
                     count=len(lines))
        return {"outcome": "fallback", "text": text, "next": "end", "trace": [step]}

    graph = StateGraph(State)
    nodes = {"mask_input": mask_input, "route": route, "bind": bind_node, "call_tools": call_tools, "draft": draft,
             "validate": validate_node, "render": render_node, "fallback": fallback}
    for name, fn in nodes.items():
        graph.add_node(name, fn)
    targets = {name: name for name in nodes} | {"end": END}
    graph.add_edge(START, "mask_input")
    for name in nodes:
        if name == "fallback":
            graph.add_edge(name, END)
        else:
            graph.add_conditional_edges(name, lambda state: state["next"], targets)
    return graph.compile()
