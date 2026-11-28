"""Test doubles for the agent: a scripted ModelPort and recorders for LangChain and LangSmith."""
from typing import Any
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler

from modules.agent.ports import ModelPort
from modules.inference.contract import (
    CallUsage, DecideRequest, Decision, GenerateRequest, GenerateResult,
)


def make_usage(**kw: Any) -> CallUsage:
    args: dict[str, Any] = dict(provider="fake", model="fake", latency_ms=1, trace_id="t")
    args.update(kw)
    return CallUsage(**args)


class FakeModels(ModelPort):
    """Scripted per operation: each item is a result to return or an exception to raise, in order."""

    def __init__(self, generate: list[Any] | None = None, decide: list[Any] | None = None) -> None:
        self.generate_script = list(generate or [])
        self.decide_script = list(decide or [])
        self.generate_requests: list[GenerateRequest] = []
        self.decide_requests: list[DecideRequest] = []

    @property
    def calls(self) -> int:
        return len(self.generate_requests) + len(self.decide_requests)

    @staticmethod
    def _next(script: list[Any]) -> Any:
        item = script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def generate(self, request: GenerateRequest) -> GenerateResult:
        self.generate_requests.append(request)
        return self._next(self.generate_script)

    def decide(self, request: DecideRequest) -> Decision:
        self.decide_requests.append(request)
        return self._next(self.decide_script)


class RecordingHandler(BaseCallbackHandler):
    """Records every LangChain callback event it receives, by method name."""

    def __init__(self) -> None:
        self.events: list[str] = []

    def __getattribute__(self, name: str) -> Any:
        if name.startswith("on_"):
            events = object.__getattribute__(self, "events")

            def record(*args: Any, **kwargs: Any) -> None:
                events.append(name)

            return record
        return object.__getattribute__(self, name)


class RecordingLangSmithClient:
    """Stands in for a LangSmith client: records run creations and updates, never opens a connection."""

    def __init__(self) -> None:
        self.created: list[Any] = []
        self.updated: list[Any] = []
        self.other: list[str] = []
        self.tracing_queue = None
        self.info = None

    def create_run(self, *args: Any, **kwargs: Any) -> None:
        self.created.append((args, kwargs))

    def update_run(self, *args: Any, **kwargs: Any) -> None:
        self.updated.append((args, kwargs))

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args: Any, **kwargs: Any) -> None:
            self.other.append(name)

        return record

    @property
    def runs(self) -> int:
        return len(self.created) + len(self.updated) + len(self.other)
