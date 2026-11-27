"""inference: every AI model call goes through here, by task name (stub).

Callers name a task (`dalila.route`, `proc.legal_qa`), never a model. Every call crosses five
stages: a policy gate, a cache, a router reading a registry, resilience (retry and fallback) and a
meter (trace, tokens, cost, latency per task and model).

Data has four levels (public, internal, confidential, personal). Unlabelled data counts as
confidential, and the gate blocks a call whose highest level exceeds the model's clearance; it
fails closed. Personal data is removed by `guards` before any call. LunaRoute models start at
clearance "internal", and no external provider is ever cleared above "internal": confidential data
never goes to an external model. Audio cannot be text-scanned, so a transcription call is governed
by the level its caller declares and the model's clearance (unlabelled audio is confidential and
therefore blocked at every external engine). Anthropic and OpenAI adapters are planned and off.
"""
from collections.abc import Iterator
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from kernel.data_levels import (  # noqa: F401  (re-exported for callers)
    DATA_LEVELS,
    DataLevel,
    ModelClearance,
    clearance_allows,
    effective_level,
    highest_level,
)
from kernel.health import ModuleHealth, stub_health

SCHEMA = 'inference'  # PostgreSQL schema owned by this module
PLANNED = ['generate', 'stream', 'decide', 'embed', 'transcribe', 'speak', 'list_tasks', 'list_models']

Operation = Literal["generate", "stream", "decide", "embed", "transcribe", "speak"]
Priority = Literal["live", "background"]
# Azure Speech and Cohere Transcribe are the planned speech-to-text engines.
Provider = Literal["lunaroute", "ollama", "anthropic", "openai", "azure", "cohere"]

LOCAL_PROVIDERS: frozenset[Provider] = frozenset({"ollama"})  # runs inside AFI; every other provider is external
EXTERNAL_MAX_CLEARANCE: ModelClearance = "internal"

TASK_NAME_PATTERN = r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$"
TaskName = Annotated[str, Field(pattern=TASK_NAME_PATTERN)]  # <product>.<task>, e.g. proc.legal_qa


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str
    level: DataLevel | None = None  # None = unlabelled = confidential


class GenerateRequest(BaseModel):
    task: TaskName
    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(1024, ge=1)
    temperature: float = Field(0.0, ge=0.0, le=2.0)

    def data_level(self) -> DataLevel:
        return highest_level(m.level for m in self.messages)


class DecideRequest(BaseModel):
    task: TaskName
    messages: list[Message] = Field(min_length=1)
    options: list[str] = Field(min_length=2)

    @model_validator(mode="after")
    def _options_rules(self):
        if any(not o.strip() for o in self.options):
            raise ValueError("options cannot be blank")
        if len(set(self.options)) != len(self.options):
            raise ValueError("duplicate options")
        return self

    def data_level(self) -> DataLevel:
        return highest_level(m.level for m in self.messages)


class EmbedRequest(BaseModel):
    task: TaskName
    texts: list[str] = Field(min_length=1)
    level: DataLevel | None = None

    def data_level(self) -> DataLevel:
        return effective_level(self.level)


class TranscribeRequest(BaseModel):
    task: TaskName
    audio: bytes = Field(min_length=1)
    mime_type: str
    language: str | None = None
    level: DataLevel | None = None  # declared by the caller: audio is not scanned

    def data_level(self) -> DataLevel:
        return effective_level(self.level)


class SpeakRequest(BaseModel):
    task: TaskName
    text: str = Field(min_length=1)
    language: str
    voice: str | None = None
    level: DataLevel | None = None

    def data_level(self) -> DataLevel:
        return effective_level(self.level)


class CallUsage(BaseModel):
    provider: Provider
    model: str
    input_tokens: int = Field(0, ge=0)
    output_tokens: int = Field(0, ge=0)
    cost_usd: float = Field(0.0, ge=0.0)
    latency_ms: int = Field(ge=0)
    cached: bool = False
    fallback_used: bool = False
    trace_id: str


class GenerateResult(BaseModel):
    task: TaskName
    text: str
    usage: CallUsage


class StreamChunk(BaseModel):
    task: TaskName
    index: int = Field(ge=0)
    text: str
    done: bool = False
    usage: CallUsage | None = None  # set on the last chunk only

    @model_validator(mode="after")
    def _usage_on_last_chunk(self):
        if self.usage is not None and not self.done:
            raise ValueError("usage is only set on the last chunk")
        return self


class Decision(BaseModel):
    task: TaskName
    choice: str
    probabilities: dict[str, float]  # that the keys equal the request's options is the service's job
    usage: CallUsage

    @model_validator(mode="after")
    def _distribution_rules(self):
        if self.choice not in self.probabilities:
            raise ValueError("choice is not in the distribution")
        if any(not 0.0 <= p <= 1.0 for p in self.probabilities.values()):
            raise ValueError("probabilities must be in [0, 1]")
        if abs(sum(self.probabilities.values()) - 1.0) > 1e-6:
            raise ValueError("probabilities must sum to 1")
        return self


class EmbedResult(BaseModel):
    task: TaskName
    vectors: list[list[float]]
    usage: CallUsage


class Transcription(BaseModel):
    task: TaskName
    text: str
    language: str | None
    usage: CallUsage


class Speech(BaseModel):
    task: TaskName
    audio: bytes
    mime_type: str
    usage: CallUsage


class TaskSpec(BaseModel):
    task: TaskName
    operation: Operation
    priority: Priority
    model: str
    fallbacks: list[str] = []

    @model_validator(mode="after")
    def _fallback_rules(self):
        if self.model in self.fallbacks:
            raise ValueError("the primary model cannot be its own fallback")
        if len(set(self.fallbacks)) != len(self.fallbacks):
            raise ValueError("duplicate fallbacks")
        return self


class ModelSpec(BaseModel):
    id: str
    provider: Provider
    name: str
    clearance: ModelClearance
    operations: list[Operation] = Field(min_length=1)
    enabled: bool = True

    @model_validator(mode="after")
    def _external_clearance_cap(self):
        if self.provider not in LOCAL_PROVIDERS and not clearance_allows(EXTERNAL_MAX_CLEARANCE, self.clearance):
            raise ValueError(f"an external provider cannot be cleared above {EXTERNAL_MAX_CLEARANCE!r}")
        return self


class InferenceError(RuntimeError):
    """Base class for inference failures."""


class UnknownTask(InferenceError):
    """The task name is not in the registry."""


class NoModelAvailable(InferenceError):
    """No enabled model, primary or fallback, can serve the task."""


class PolicyBlocked(InferenceError):
    """The call's data level exceeds the clearance of the model that would serve it."""

    def __init__(self, task: str, level: DataLevel, clearance: ModelClearance):
        super().__init__(f"task {task!r}: data level {level!r} exceeds model clearance {clearance!r}")
        self.task = task
        self.level = level
        self.clearance = clearance


def generate(request: GenerateRequest) -> GenerateResult:
    """Generate text for a task. Raises UnknownTask, PolicyBlocked, NoModelAvailable."""
    from modules.inference import service
    return service.generate(request)


def stream(request: GenerateRequest) -> Iterator[StreamChunk]:
    """Stream text for a task. Raises UnknownTask, PolicyBlocked, NoModelAvailable on the call itself."""
    from modules.inference import service
    return service.stream(request)


def decide(request: DecideRequest) -> Decision:
    """Pick one of the allowed options, with a probability per option.

    Raises UnknownTask, PolicyBlocked, NoModelAvailable.
    """
    from modules.inference import service
    return service.decide(request)


def embed(request: EmbedRequest) -> EmbedResult:
    """Embed texts for a task. Raises UnknownTask, PolicyBlocked, NoModelAvailable."""
    from modules.inference import service
    return service.embed(request)


def transcribe(request: TranscribeRequest) -> Transcription:
    """Transcribe audio for a task. Raises UnknownTask, PolicyBlocked, NoModelAvailable.

    Audio is not scanned: the gate uses the request's declared `level` against the model's
    clearance. Callers label audio by channel: consented public visitor voice may be `public`;
    staff voice that can name a tender is at least `internal`. Unlabelled audio is confidential
    and is blocked at every external engine.
    """
    from modules.inference import service
    return service.transcribe(request)


def speak(request: SpeakRequest) -> Speech:
    """Synthesise speech for a task. Raises UnknownTask, PolicyBlocked, NoModelAvailable."""
    from modules.inference import service
    return service.speak(request)


def list_tasks() -> list[TaskSpec]:
    """The task registry: operation, priority class, model and fallbacks per task."""
    from modules.inference import service
    return service.list_tasks()


def list_models() -> list[ModelSpec]:
    """The model registry: provider, clearance and operations per model."""
    from modules.inference import service
    return service.list_models()


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
