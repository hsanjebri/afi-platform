"""agent isolation: no graph data reaches a LangChain callback or a LangSmith tracer.

The graph runs in a fresh, empty `contextvars.Context` plus the AFI carrier (request id and trace
parent, ids only), with `config={"callbacks": []}`, after a
pre-flight that asks LangChain which handlers it would attach (the function LangGraph itself uses)
and checks the tracing environment variables. The pre-flight never raises: any exception ends in
its class name, which the caller turns into a `refused` reply before any model call.
"""
import contextvars
from typing import Any, Callable

from langchain_core.callbacks.manager import CallbackManager
from langchain_core.utils.env import env_var_is_set

from kernel.telemetry import capture, restored
from modules.agent.contract import TRACING_ENV_VARS

GRAPH_CONFIG: dict[str, Any] = {"callbacks": []}

TRACING_ENABLED = "TracingEnabled"


def run_isolated(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run `fn` in a fresh empty context plus the AFI carrier (ids only): no other context variable is inherited."""
    carrier = capture()

    def call() -> Any:
        with restored(carrier):
            return fn(*args, **kwargs)

    return contextvars.Context().run(call)


def _handlers_attached() -> bool:
    manager = CallbackManager.configure(inheritable_callbacks=[], local_callbacks=None)
    return bool(manager.handlers or manager.inheritable_handlers)


def exposure() -> str | None:
    """`TracingEnabled`, the exception's class name, or None when nothing would see graph data. Never raises."""
    try:
        if any(env_var_is_set(name) for name in TRACING_ENV_VARS):
            return TRACING_ENABLED
        if run_isolated(_handlers_attached):
            return TRACING_ENABLED
        return None
    except Exception as exc:
        return type(exc).__name__
