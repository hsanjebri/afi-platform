"""agent ports: the only way the agent calls a model.

`ModelPort` is the seam; its production implementation calls `modules.inference.contract` by task
name and nothing else, inside a copy of the caller's context taken when the port is created, so the
inference runtime behaves as if it were called directly even when the graph runs in a fresh context.
"""
import contextvars
from typing import Protocol

from modules.inference import contract as inference
from modules.inference.contract import DecideRequest, Decision, GenerateRequest, GenerateResult


class ModelPort(Protocol):
    def generate(self, request: GenerateRequest) -> GenerateResult: ...

    def decide(self, request: DecideRequest) -> Decision: ...


class InferenceModels:
    """Calls `modules.inference.contract`; every call runs in the context captured at creation."""

    def __init__(self) -> None:
        self._context = contextvars.copy_context()

    def generate(self, request: GenerateRequest) -> GenerateResult:
        # a copy per call: a Context cannot be entered twice at once
        return self._context.copy().run(inference.generate, request)

    def decide(self, request: DecideRequest) -> Decision:
        return self._context.copy().run(inference.decide, request)
