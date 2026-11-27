"""inference: Every AI model call goes through here, by task name (stub).

Callers name a task ("legal_answer", "summarize_tender"...); the module picks provider and
model: LunaRoute first, Ollama as local fallback. Confidential payloads only go to local
models, and personal data is removed by `guards` before any call.
"""
from typing import Literal

from pydantic import BaseModel

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'inference'  # PostgreSQL schema owned by this module
PLANNED = ['complete', 'embed', 'list_tasks']


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class CompletionRequest(BaseModel):
    task: str                       # task name, never a model name
    messages: list[Message]
    max_tokens: int = 1024
    temperature: float = 0.0
    confidential: bool = False      # True -> local model only


class CompletionResult(BaseModel):
    task: str
    text: str
    provider: Literal["lunaroute", "ollama"]
    model: str
    input_tokens: int
    output_tokens: int


class EmbeddingRequest(BaseModel):
    task: str
    texts: list[str]
    confidential: bool = False


class EmbeddingResult(BaseModel):
    task: str
    vectors: list[list[float]]
    provider: Literal["lunaroute", "ollama"]
    model: str


class TaskRoute(BaseModel):
    task: str
    provider: Literal["lunaroute", "ollama"]
    model: str
    allow_external: bool


def complete(request: CompletionRequest) -> CompletionResult:
    """Run a completion for a named task."""
    from modules.inference import service
    return service.complete(request)


def embed(request: EmbeddingRequest) -> EmbeddingResult:
    """Embed texts for a named task."""
    from modules.inference import service
    return service.embed(request)


def list_tasks() -> list[TaskRoute]:
    """Configured task -> provider/model routes."""
    from modules.inference import service
    return service.list_tasks()


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
