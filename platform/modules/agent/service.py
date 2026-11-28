"""agent implementation: `run` checks the tracing exposure, then runs the graph in a fresh context."""
from kernel.health import ModuleHealth
from modules.agent import isolation
from modules.agent.contract import AgentReply, AgentRequest, AgentSpec
from modules.agent.graph import build_graph, recursion_limit, refused_reply, reply_of
from modules.agent.ports import InferenceModels


def run(spec: AgentSpec, request: AgentRequest) -> AgentReply:
    reason = isolation.exposure()
    if reason is not None:
        return refused_reply(spec, request, reason)
    graph = build_graph(spec, InferenceModels())
    config = isolation.GRAPH_CONFIG | {"recursion_limit": recursion_limit(spec)}
    state = isolation.run_isolated(graph.invoke, {"request": request, "trace": []}, config=config)
    return reply_of(state)


def health() -> ModuleHealth:
    return ModuleHealth(module="agent", status="ok", db_schema=None)
